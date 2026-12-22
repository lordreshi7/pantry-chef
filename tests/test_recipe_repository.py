"""Real SQLite transactions in memory. No validation of MySQL server behavior."""

from collections.abc import Iterator
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from sqlalchemy import BigInteger, Integer, MetaData, create_engine, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app import database, models
from app.recipe_mapper import source_identity
from app.recipe_repository import RecipeConflict, RecipeRepository, recipe_transaction
from app.schemas import StoredRecipe
from app.storage import load_recipes


#========================
#Isolated SQLite fixture
#========================

@pytest.fixture
def sessions() -> Iterator[sessionmaker[Session]]:
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def configure(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.create_collation("utf8mb4_bin", lambda a, b: (a > b) - (a < b))

    #SQLite allocates row IDs only for INTEGER. Adapt a copy of the metadata.
    metadata = MetaData()
    for table in models.Base.metadata.sorted_tables:
        copy = table.to_metadata(metadata)
        for column in copy.columns:
            if isinstance(column.type, BigInteger):
                column.type = Integer()
    metadata.create_all(engine)
    try:
        yield sessionmaker(engine, autoflush=False)
    finally:
        engine.dispose()


def count(session: Session, model: type[models.Base]) -> int:
    return session.scalar(select(func.count()).select_from(model))


def test_repository_import_is_lazy() -> None:
    code = """
from unittest.mock import patch
with patch('sqlalchemy.create_engine', side_effect=AssertionError):
    from app import database, recipe_repository
    assert database.get_engine.cache_info().misses == 0
    assert database.get_session_factory.cache_info().misses == 0
"""
    subprocess.run([sys.executable, "-B", "-c", code], check=True,
                   cwd=Path(__file__).resolve().parents[1])


#========================
#Persistence across sessions
#========================

def test_json_round_trip_and_batched_loading(sessions: sessionmaker[Session]) -> None:
    recipes = load_recipes()
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        ids = [repo.insert(recipe) for recipe in recipes]
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        statements = []
        event.listen(session.connection(), "before_cursor_execute", lambda *args: statements.append(args[2]))
        assert repo.list_recipes() == recipes
        assert len(statements) == 6
        for key, recipe in zip(ids, recipes, strict=True):
            identity = source_identity(recipe.source)
            assert repo.exists(identity, recipe.id)
            assert repo.get_by_id(key) == repo.get_by_source(identity, recipe.id) == recipe


def test_separate_batches_and_idempotence(sessions: sessionmaker[Session]) -> None:
    recipe = load_recipes()[1]
    recipe.allergens = ["Milk"]
    with sessions.begin() as session:
        key = RecipeRepository(session).upsert(recipe)
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        assert repo.upsert(recipe) == key
        recipe.id = "new"
        assert repo.insert(recipe) != key
    with sessions.begin() as session:
        assert count(session, models.Recipe) == 2
        assert count(session, models.Source) == count(session, models.Allergen) == 1
        assert count(session, models.Ingredient) == len({i.name for i in recipe.ingredients})
        assert count(session, models.Equipment) == len({e.name for e in recipe.equipment})


def test_update_reorders_and_trims_owned_details(sessions: sessionmaker[Session]) -> None:
    recipe = load_recipes()[1]
    recipe.allergens = ["Milk", "Soy"]
    with sessions.begin() as session:
        key = RecipeRepository(session).insert(recipe)
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        statements = []
        event.listen(session.connection(), "before_cursor_execute", lambda *args: statements.append(args[2]))
        recipe.ingredients = recipe.ingredients[::-1][1:]
        recipe.equipment.reverse()
        recipe.steps.reverse()
        recipe.source.page_number = [4, 3, 4]
        recipe.allergens.reverse()
        recipe.name = "Updated"
        assert repo.update(key, recipe) == key
        assert repo.get_by_id(key) == recipe
        recipe.steps.pop()
        assert repo.upsert(recipe) == key
        assert not any(s.startswith(("DELETE FROM recipes ", "INSERT INTO recipes ")) for s in statements)
    with sessions.begin() as session:
        assert RecipeRepository(session).get_by_id(key) == recipe


def test_delete_keeps_shared_rows(sessions: sessionmaker[Session]) -> None:
    recipe = load_recipes()[2]
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        key = repo.insert(recipe)
        recipe.id = "copy"
        other = repo.insert(recipe)
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        assert repo.delete(key)
        assert not repo.delete(key)
    with sessions.begin() as session:
        assert RecipeRepository(session).get_by_id(other) == recipe
        for model in (models.Source, models.Ingredient, models.Equipment, models.Allergen):
            assert count(session, model) > 0
        for line in (models.RecipeSourcePage, models.RecipeIngredient, models.RecipeStep,
                     models.RecipeEquipment, models.RecipeAllergen):
            assert session.scalar(select(line).where(line.recipe_id == key)) is None


def test_missing_recipe(sessions: sessionmaker[Session]) -> None:
    recipe = load_recipes()[0]
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        assert repo.get_by_id(99) is None
        assert repo.get_by_source("missing", recipe.id) is None
        assert not repo.exists("missing", recipe.id)
        assert not repo.delete(99)
        with pytest.raises(LookupError):
            repo.update(99, recipe)


#========================
#Conflicts and rollback
#========================

def test_duplicate_rolls_back_whole_unit(sessions: sessionmaker[Session]) -> None:
    recipe = load_recipes()[1]
    with pytest.raises(RecipeConflict, match="already exists"), sessions.begin() as session:
        repo = RecipeRepository(session)
        repo.insert(recipe)
        repo.insert(recipe)
    with sessions.begin() as session:
        assert count(session, models.Recipe) == count(session, models.Ingredient) == 0


def test_real_unique_failure_rolls_back(sessions: sessionmaker[Session]) -> None:
    recipe = load_recipes()[0]
    with pytest.raises(RecipeConflict, match="Duplicate key"), sessions.begin() as session:
        repo = RecipeRepository(session)
        repo.insert(recipe)
        session.add_all([models.Allergen(canonical_name="milk") for _ in range(2)])
        recipe.id = "another"
        repo.insert(recipe)
    with sessions.begin() as session:
        assert count(session, models.Recipe) == count(session, models.Allergen) == 0


def test_mock_mysql_duplicate_code() -> None:
    session = Mock(spec=Session)
    session.scalar.return_value = None
    session.flush.side_effect = IntegrityError(None, None, Exception(1062))
    with pytest.raises(RecipeConflict):
        RecipeRepository(session).insert(load_recipes()[0])
    session.commit.assert_not_called()
    session.rollback.assert_not_called()


def test_metadata_conflict_and_identity_change(sessions: sessionmaker[Session]) -> None:
    recipe = load_recipes()[0]
    recipe.source.source_url = "https://example.org/book"
    with sessions.begin() as session:
        key = RecipeRepository(session).insert(recipe)
    recipe.source.source_name = "Conflicting name"
    with pytest.raises(RecipeConflict, match="metadata"), sessions.begin() as session:
        RecipeRepository(session).upsert(recipe)
    recipe.id = "other"
    with pytest.raises(RecipeConflict, match="identity"), sessions.begin() as session:
        RecipeRepository(session).update(key, recipe)


@pytest.mark.parametrize("field", ["id", "ingredient", "equipment", "allergen"])
def test_index_limits(sessions: sessionmaker[Session], field: str) -> None:
    recipe = load_recipes()[1]
    long = "x" * 256
    if field == "id":
        recipe.id = long
    elif field == "ingredient":
        recipe.ingredients[0].name = long
    elif field == "equipment":
        recipe.equipment[0].name = long
    else:
        recipe.allergens = [long]
    with pytest.raises(ValueError, match="255"), sessions.begin() as session:
        RecipeRepository(session).insert(recipe)


#========================
#Legacy evidence protection
#========================

def test_confirmation_survives_legacy_update(sessions: sessionmaker[Session]) -> None:
    recipe = load_recipes()[1]
    with sessions.begin() as session:
        key = RecipeRepository(session).insert(recipe, allergen_absence_confirmed=True)
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        legacy = repo.get_by_id(key)
        legacy.name = "New name"
        assert repo.upsert(legacy) == key
    with sessions.begin() as session:
        assert session.get(models.Recipe, key).allergen_status == "confirmed_absent"
        legacy.ingredients.pop()
        with pytest.raises(RecipeConflict):
            RecipeRepository(session).update(key, legacy)


def test_declaration_removal_requires_review(sessions: sessionmaker[Session]) -> None:
    recipe = load_recipes()[2]
    with sessions.begin() as session:
        key = RecipeRepository(session).insert(recipe)
    recipe.allergens = []
    with pytest.raises(RecipeConflict), sessions.begin() as session:
        RecipeRepository(session).upsert(recipe)
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        assert repo.get_by_id(key).allergens == ["Milk"]
        repo.update(key, recipe, allergen_absence_confirmed=False)
    with sessions.begin() as session:
        assert session.get(models.Recipe, key).allergen_status == "unknown"


def test_transaction_wrapper_commits_and_rolls_back_updates(sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(database, "get_session_factory", lambda: sessions)
    recipe = load_recipes()[2]
    with recipe_transaction() as repo:
        key = repo.insert(recipe)
    changed = recipe.model_copy(deep=True)
    changed.allergens = []
    with pytest.raises(RuntimeError, match="interrupted"), recipe_transaction() as repo:
        repo.update(key, changed, allergen_absence_confirmed=False)
        assert repo.get_by_id(key) == changed
        raise RuntimeError("interrupted")
    with recipe_transaction() as repo:
        assert repo.get_by_id(key) == recipe


def test_non_unique_integrity_errors_propagate() -> None:
    session = Mock(spec=Session)
    session.scalar.return_value = None
    session.flush.side_effect = IntegrityError(None, None, Exception(1452))
    with pytest.raises(IntegrityError):
        RecipeRepository(session).insert(load_recipes()[0])


#========================
#Validated persistence metadata
#========================

def test_stored_projection_across_sessions(sessions: sessionmaker[Session]) -> None:
    recipes = load_recipes()
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        ids = [repo.insert(r, allergen_absence_confirmed=i == 1) for i, r in enumerate(recipes)]
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        values = repo.list_stored_recipes()
        assert [v.internal_id for v in values] == ids
        assert [v.recipe for v in values] == recipes == repo.list_recipes()
        assert [v.allergen_status for v in values[:3]] == ["unknown", "confirmed_absent", "declared"]
        assert repo.get_stored_by_id(9999) is None
        assert repo.get_stored_by_source("missing", "missing") is None
        recipe = recipes[1]
        assert repo.get_stored_by_source(source_identity(recipe.source), recipe.id) == values[1]
        recipe.name = "Revised"
        assert repo.upsert(recipe) == ids[1]
    with sessions.begin() as session:
        item = RecipeRepository(session).get_stored_by_id(ids[1])
        assert item.internal_id == ids[1] and item.recipe == recipe
        assert item.allergen_absence_confirmed is True
        assert StoredRecipe.model_validate_json(item.model_dump_json()) == item


def test_stored_projection_rejects_ambiguous_evidence() -> None:
    from pydantic import ValidationError

    recipes = load_recipes()
    for flag in (None, "false", 1):
        with pytest.raises(ValidationError):
            StoredRecipe(internal_id=1, recipe=recipes[0], allergen_absence_confirmed=flag)
    with pytest.raises(ValidationError):
        StoredRecipe(internal_id=1, recipe=recipes[2], allergen_absence_confirmed=True)
    with pytest.raises(ValidationError):
        StoredRecipe(internal_id=0, recipe=recipes[0], allergen_absence_confirmed=False)
