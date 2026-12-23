"""Recipe persistence. The caller owns the session and the entire transaction.

Use get_session_factory().begin() around a unit of work. Let exceptions escape
that block so SQLAlchemy rolls back all writes, including earlier flushes.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import ColumnElement, Select, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app import database, models
from app.recipe_mapper import RecipeMapper, source_identity, to_pydantic
from app.schemas import Recipe, StoredRecipe


class RecipeConflict(ValueError):
    """An identity, shared source or existing declaration needs review."""


#========================
#Read paths
#========================

def _validate_key(value: str, limit: int) -> None:
    if len(value) > limit:
        raise ValueError(f"Indexed value exceeds {limit} characters")


def _recipes() -> Select[tuple[models.Recipe]]:
    """Load the source and all five collections in batches."""
    row = models.Recipe
    return select(row).options(
        joinedload(row.source),
        selectinload(row.pages),
        selectinload(row.ingredients),
        selectinload(row.steps),
        selectinload(row.equipment),
        selectinload(row.allergens)
    )


def _identity(identity: str, external_id: str) -> tuple[ColumnElement[bool], ...]:
    _validate_key(identity, 64)
    _validate_key(external_id, 255)
    return (
        models.Recipe.source.has(identity=identity),
        models.Recipe.external_recipe_id == external_id
    )


def _stored(row: models.Recipe) -> StoredRecipe:
    return StoredRecipe(
        internal_id=row.id,
        recipe=to_pydantic(row),
        allergen_absence_confirmed=row.allergen_absence_confirmed
    )


class RecipeRepository:
    """Inject one session per unit of work. Writes flush but never commit."""

    def __init__(self, session: Session, *, pdf_digest: str | None = None) -> None:
        self.pdf_digest = pdf_digest
        self.session = session

    def _key(self, recipe: Recipe) -> str:
        return source_identity(recipe.source, pdf_digest=self.pdf_digest)

    def find_source(self, identity: str) -> models.Source | None:
        return self.session.scalar(select(models.Source).where(models.Source.identity == identity))

    def source_ids(self, identity: str) -> dict[str, int]:
        """Fetch only the external and internal IDs for ingestion planning."""
        query = select(models.Recipe.external_recipe_id, models.Recipe.id).where(
            models.Recipe.source.has(identity=identity)
        )
        return dict(self.session.execute(query).all())

    def get_by_id(self, recipe_id: int) -> Recipe | None:
        row = self.session.scalar(_recipes().where(models.Recipe.id == recipe_id))
        return to_pydantic(row) if row else None

    def get_by_source(self, identity: str, external_id: str) -> Recipe | None:
        row = self.session.scalar(_recipes().where(*_identity(identity, external_id)))
        return to_pydantic(row) if row else None

    def list_recipes(self) -> list[Recipe]:
        rows = self.session.scalars(_recipes().order_by(models.Recipe.id))
        return [to_pydantic(row) for row in rows]

    def get_stored_by_id(self, recipe_id: int) -> StoredRecipe | None:
        row = self.session.scalar(_recipes().where(models.Recipe.id == recipe_id))
        return _stored(row) if row else None

    def get_stored_by_source(self, identity: str, external_id: str) -> StoredRecipe | None:
        row = self.session.scalar(_recipes().where(*_identity(identity, external_id)))
        return _stored(row) if row else None

    def list_stored_recipes(self, *, identity: str | None = None) -> list[StoredRecipe]:
        """Select a single source before loading details when requested."""
        query = _recipes().order_by(models.Recipe.id)
        if identity is not None:
            _validate_key(identity, 64)
            query = query.where(models.Recipe.source.has(identity=identity))
        rows = self.session.scalars(query)
        return [_stored(row) for row in rows]

    def exists(self, identity: str, external_id: str) -> bool:
        query = select(models.Recipe.id).where(*_identity(identity, external_id))
        return self.session.scalar(query) is not None

    #========================
    #Write paths
    #========================

    def insert(self, recipe: Recipe, *, allergen_absence_confirmed: bool = False) -> int:
        """Reject an existing source and external ID pair."""
        return self._save(recipe, None, allergen_absence_confirmed, insert_only=True)

    def upsert(
        self, recipe: Recipe, *, allergen_absence_confirmed: bool | None = None
    ) -> int:
        """Keep the stored primary key and retain evidence omitted by legacy input."""
        key = _identity(self._key(recipe), recipe.id)
        row = self._locked(*key)
        return self._save(recipe, row, allergen_absence_confirmed)

    def update(
        self, recipe_id: int, recipe: Recipe, *,
        allergen_absence_confirmed: bool | None = None
    ) -> int:
        """Require a matching internal ID and immutable source identity."""
        row = self._locked(models.Recipe.id == recipe_id)
        if row is None:
            raise LookupError("Recipe does not exist")
        #A legacy projection does not carry its PDF digest. An explicit row ID
        #can still identify that edition if the stored provenance matches below.
        by_id_only = self.pdf_digest is None and recipe.source.source_type == "pdf"
        if row.external_recipe_id != recipe.id or (
            not by_id_only and row.source.identity != self._key(recipe)
        ):
            raise RecipeConflict("Recipe identity cannot change")
        return self._save(recipe, row, allergen_absence_confirmed)

    def delete(self, recipe_id: int) -> bool:
        """Delete the recipe and its owned lines. Keep sources and vocabulary."""
        row = self._locked(models.Recipe.id == recipe_id)
        if row is None:
            return False
        self.session.delete(row)
        self._flush()
        return True

    def _locked(self, *criteria: ColumnElement[bool]) -> models.Recipe | None:
        statement = _recipes().where(*criteria).with_for_update()
        return self.session.scalar(statement.execution_options(populate_existing=True))

    def _flush(self) -> None:
        try:
            self.session.flush()
        except IntegrityError as error:
            #A racing insert can win after the initial lookup. Retry only after rollback.
            original = error.orig
            if original.args[:1] == (1062,) or getattr(
                original, "sqlite_errorname", None
            ) in {"SQLITE_CONSTRAINT_UNIQUE", "SQLITE_CONSTRAINT_PRIMARYKEY"}:
                raise RecipeConflict("Duplicate key during flush") from error
            raise

    def _save(
        self, recipe: Recipe, row: models.Recipe | None, confirmed: bool | None,
        *, insert_only: bool = False
    ) -> int:
        _validate_key(recipe.id, 255)
        if insert_only and self.exists(self._key(recipe), recipe.id):
            raise RecipeConflict("Recipe already exists")

        if row is not None:
            if row.external_recipe_id != recipe.id:
                raise RecipeConflict("External ID collides under database collation")
            confirmed = _confirmation(row, recipe, confirmed)

        mapper = RecipeMapper(pdf_digest=self.pdf_digest)
        candidate = mapper.to_orm(recipe, allergen_absence_confirmed=bool(confirmed))
        source = row.source if row is not None else self.find_source(candidate.source.identity)
        if source is None and self.pdf_digest is None and recipe.source.source_type == "pdf":
            other = self.session.scalar(select(models.Source.id).where(
                models.Source.source_type == "pdf",
                models.Source.source_name == recipe.source.source_name
            ))
            if other is not None:
                raise RecipeConflict("Supply the PDF fingerprint for an existing edition")
        if source is not None:
            #Equivalent YouTube links keep the originally recorded source URL.
            if any(
                getattr(source, key) != value
                for key, value in recipe.source.model_dump(exclude={"page_number"}).items()
                if not (key == "source_url" and source.source_type.casefold() == "youtube")
            ):
                raise RecipeConflict("Conflicting source metadata")

        self._resolve(models.Ingredient, mapper.ingredients, candidate.ingredients, "ingredient")
        self._resolve(models.Equipment, mapper.equipment, candidate.equipment, "equipment")
        self._resolve(models.Allergen, mapper.allergens, candidate.allergens, "allergen")

        if row is None:
            row = candidate
            if source is not None:
                row.source = source
            self.session.add(row)
        else:
            #SQLAlchemy reconciles detail rows by their recipe and position keys.
            for field in (
                "name", "cuisine", "servings", "prep_time_mins", "cook_time_mins",
                "difficulty", "dietary_classification", "allergen_absence_confirmed",
                "pages", "ingredients", "steps", "equipment", "allergens"
            ):
                setattr(row, field, getattr(candidate, field))

        self._flush()
        return row.id

    def _resolve[T: models.NamedItem](
        self, model: type[T], items: dict[str, T], lines: list, attribute: str
    ) -> None:
        """Resolve all distinct keys for one vocabulary with a single query."""
        if not items:
            return
        for key in items:
            _validate_key(key, 255)
        query = select(model).where(model.canonical_name.in_(items.keys()))
        for stored in self.session.scalars(query):
            items[stored.canonical_name] = stored
        for line in lines:
            key = getattr(line, attribute).canonical_name
            setattr(line, attribute, items[key])


#========================
#Allergen evidence
#========================

def _confirmation(row: models.Recipe, recipe: Recipe, confirmed: bool | None) -> bool:
    """Require explicit review before removing declarations or changing confirmed food."""
    previous = to_pydantic(row)
    if confirmed is not None:
        return confirmed
    if not set(previous.allergens).issubset(recipe.allergens):
        raise RecipeConflict("Removing declared allergens requires explicit review")
    if row.allergen_absence_confirmed and (
        previous.ingredients != recipe.ingredients or previous.steps != recipe.steps
        or previous.equipment != recipe.equipment or recipe.allergens
    ):
        raise RecipeConflict("Review confirmed absence before changing the recipe")
    return row.allergen_absence_confirmed


#========================
#Application transaction boundary
#========================

@contextmanager
def recipe_transaction() -> Iterator[RecipeRepository]:
    """Open one session, commit on success and roll back on any escaping error."""
    with database.get_session_factory().begin() as session:
        yield RecipeRepository(session)
