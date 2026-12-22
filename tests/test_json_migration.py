"""Offline migration and identity checks. No MySQL server or API required."""

from unittest.mock import Mock

import pytest

from app.extractor import extract_recipe
from app.recipe_repository import RecipeConflict, RecipeRepository
from app.schemas import Source
from app.source_identity import source_identity, manual_source, youtube_id
from app.storage import RECIPE_FILE, load_recipes
from scripts.migrate_json_to_mysql import DIGEST, migrate


def test_round_trip_and_dry_run(sessions):
    original = RECIPE_FILE.read_bytes()
    assert migrate(sessions).new == 3
    with sessions() as session:
        assert not RecipeRepository(session).list_recipes()
    first = migrate(sessions, dry_run=False)
    second = migrate(sessions, dry_run=False)
    assert first.new == second.unchanged == 3
    assert first.ids == second.ids and second.new == 0
    with sessions() as session:
        repo = RecipeRepository(session)
        assert repo.list_recipes() == load_recipes()
        assert [item.allergen_status for item in repo.list_stored_recipes()] == [
            "unknown", "unknown", "declared"
        ]
    assert original == RECIPE_FILE.read_bytes()


def test_reconcile_legacy_preserves_ids(sessions):
    recipes = load_recipes()
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        keys = [repo.insert(r) for r in recipes]
    assert migrate(sessions).reconciled
    with sessions() as session:
        assert not RecipeRepository(session).source_ids(DIGEST)
    result = migrate(sessions, dry_run=False)
    assert result.reconciled and result.new == 0
    with sessions() as session:
        repo = RecipeRepository(session)
        assert repo.source_ids(DIGEST) == {"R001": keys[1], "R002": keys[2]}
        assert repo.list_recipes() == recipes
        assert repo.get_by_id(keys[0]) == recipes[0]


def test_conflicts_are_atomic(sessions):
    recipe = load_recipes()[2]
    recipe.name = "Independent edit"
    with sessions.begin() as session:
        RecipeRepository(session, pdf_digest=DIGEST).insert(recipe)
    with pytest.raises(RecipeConflict):
        migrate(sessions, dry_run=False)
    with sessions() as session:
        assert RecipeRepository(session).list_recipes() == [recipe]


def test_invalid_snapshot(sessions, tmp_path):
    path = tmp_path / "recipes.json"
    path.write_text("[]")
    with pytest.raises(RecipeConflict):
        migrate(sessions, path=path, dry_run=False)
    with pytest.raises(RecipeConflict):
        migrate(sessions, pdf=path)


def test_manual_and_video_keys():
    source = manual_source("Dinner")
    restored = Source.model_validate_json(source.model_dump_json())
    assert source_identity(source) == source_identity(restored)
    assert source_identity(source) != source_identity(manual_source("Dinner"))
    urls = ["https://youtu.be/abcdefghijk?t=3", "https://youtube.com/shorts/abcdefghijk",
            "https://www.youtube.com/watch?v=abcdefghijk&list=demo"]
    assert len({source_identity(Source(source_type="youtube", source_name="Title", source_url=u))
                for u in urls}) == 1
    for bad in ["https://evil.test/watch?v=abcdefghijk", "https://youtu.be/abcdefghijk?v=abcdefghijk"]:
        with pytest.raises(ValueError):
            youtube_id(bad)


def test_metrics_survive_invalid_response():
    client = Mock()
    response = client.models.generate_content.return_value
    response.text = ""
    response.usage_metadata.total_token_count = 13
    metrics = {}
    with pytest.raises(ValueError):
        extract_recipe({"text": "Example"}, "Example", client, metrics=metrics)
    assert metrics["total_token_count"] == 13
    assert metrics["calls"] == 1 and metrics["latency_seconds"] >= 0


def test_application_ddl_guard():
    from scripts.prepare_application import verify_empty

    connection = Mock()
    for index in range(4):
        connection.scalar.side_effect = [0] * index + [1]
        with pytest.raises(RuntimeError, match="Existing objects"):
            verify_empty(connection)
    connection.scalar.side_effect = [0] * 4
    verify_empty(connection)


def test_update_fingerprinted_recipe_by_id(sessions):
    result = migrate(sessions, dry_run=False)
    key = result.ids["Sample Cookbook.pdf/R001"]
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        recipe = repo.get_by_id(key)
        recipe.name = "New name"
        assert repo.update(key, recipe) == key
        assert repo.source_ids(DIGEST)["R001"] == key
        assert repo.get_by_id(key) == recipe


def test_video_link_reuse(sessions):
    recipe = load_recipes()[0]
    recipe.source = Source(source_name="Video", source_type="youtube",
                           source_url="https://youtu.be/abcdefghijk")
    with sessions.begin() as session:
        repo = RecipeRepository(session)
        key = repo.insert(recipe)
        recipe.source.source_url = "https://youtube.com/shorts/abcdefghijk"
        assert repo.upsert(recipe) == key
        assert repo.get_by_id(key).source.source_url == "https://youtu.be/abcdefghijk"


def test_split_legacy_identity_is_rejected(sessions):
    _, a, b = load_recipes()
    with sessions.begin() as session:
        RecipeRepository(session).insert(a)
        RecipeRepository(session, pdf_digest=DIGEST).insert(b)
    with pytest.raises(RecipeConflict):
        migrate(sessions, dry_run=False)
