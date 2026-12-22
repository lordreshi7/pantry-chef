"""Exercise the SQLAlchemy ingestion path on test-only SQLite and mocked Gemini."""

from unittest.mock import Mock

import pytest

from app.recipe_repository import RecipeRepository
from app.schemas import Recipe, Source
from app.source_identity import pdf_fingerprint
from scripts import ingest_cookbook as ingest
from scripts.migrate_json_to_mysql import COOKBOOK, DIGEST, migrate


@pytest.fixture
def gemini(monkeypatch):
    create = Mock()
    monkeypatch.setattr(ingest, "get_gemini_client", create)

    def extract(block, name, client, *, metrics):
        metrics.update(calls=1, total_token_count=5)
        return Recipe(id=block["recipe_id"], name="Test recipe", source=Source(
            source_name=name, source_type="pdf", page_number=block["page_numbers"]
        ))

    fake = Mock(side_effect=extract)
    monkeypatch.setattr(ingest, "extract_recipe", fake)
    return create, fake


def test_skip_existing(sessions, gemini):
    migrate(sessions, dry_run=False)
    create, extract = gemini
    preview = ingest.ingest_cookbook(COOKBOOK, skip_existing=True, factory=sessions, dry_run=True)
    assert (preview.discovered, preview.already_stored, preview.planned_calls) == (20, 2, 18)
    create.assert_not_called()
    with pytest.raises(ValueError):
        ingest.ingest_cookbook(COOKBOOK, skip_existing=True, factory=sessions, max_calls=17)
    create.assert_not_called()
    first = ingest.ingest_cookbook(COOKBOOK, skip_existing=True, factory=sessions)
    assert first.persisted == extract.call_count == 18
    assert len(first.stored_ids) == 20
    assert first.skipped == 2
    second = ingest.ingest_cookbook(COOKBOOK, skip_existing=True, factory=sessions)
    assert second.stored_ids == first.stored_ids
    assert second.metrics == [] and second.planned_calls == 0
    create.assert_called_once()
    assert extract.call_count == 18


def test_partial_extraction_failure(sessions, gemini):
    _, extract = gemini
    success = extract.side_effect

    def fail_one(block, *args, **kwargs):
        if block["recipe_id"] == "R002":
            raise RuntimeError("Extraction unavailable")
        return success(block, *args, **kwargs)

    extract.side_effect = fail_one
    result = ingest.ingest_cookbook(COOKBOOK, 3, factory=sessions)
    assert result.persisted == 2 and result.extraction_errors == 1
    assert result.persistence_errors == 0
    assert set(result.stored_ids) == {"R001", "R003"}


def test_persistence_failure_after_flush(sessions, gemini, monkeypatch):
    save = RecipeRepository.upsert

    def fail_one(repo, recipe):
        key = save(repo, recipe)
        if recipe.id == "R002":
            raise RuntimeError("Rollback")
        return key

    monkeypatch.setattr(RecipeRepository, "upsert", fail_one)
    result = ingest.ingest_cookbook(COOKBOOK, 3, factory=sessions)
    assert result.persistence_errors == 1 and result.extraction_errors == 0
    assert set(result.stored_ids) == {"R001", "R003"}
    assert result.persisted == 2 and len(result.metrics) == 3


def test_duplicate_prevention(sessions, gemini):
    migrate(sessions, dry_run=False)
    result = ingest.ingest_cookbook(COOKBOOK, 1, factory=sessions)
    with sessions() as session:
        repo = RecipeRepository(session)
        assert len(repo.list_recipes()) == 3
        assert repo.get_by_source(DIGEST, "R001").name == "Test recipe"
        assert repo.source_ids(DIGEST) == result.stored_ids


def test_preserve_existing_recipes(sessions, gemini, tmp_path):
    migrate(sessions, dry_run=False)
    renamed = tmp_path / "renamed.pdf"
    renamed.write_bytes(COOKBOOK.read_bytes())
    result = ingest.ingest_cookbook(renamed, 3, True, factory=sessions)
    assert result.persisted == 1
    with sessions() as session:
        recipes = RecipeRepository(session).list_recipes()
        assert len(recipes) == 4
        assert {r.source.source_name for r in recipes} == {"Sample Cookbook.pdf", "Demo Cookbook"}


def test_same_filename_different_bytes(sessions, gemini, tmp_path):
    copy = tmp_path / COOKBOOK.name
    copy.write_bytes(COOKBOOK.read_bytes() + b"\n")
    assert pdf_fingerprint(copy) != DIGEST
    a = ingest.ingest_cookbook(copy, 1, True, factory=sessions)
    b = ingest.ingest_cookbook(COOKBOOK, 1, True, factory=sessions)
    assert a.stored_ids["R001"] != b.stored_ids["R001"]


def test_client_failure_is_not_an_api_call(sessions, gemini):
    create, extract = gemini
    create.side_effect = RuntimeError("Client unavailable")
    run = ingest.ingest_cookbook(COOKBOOK, 2, factory=sessions)
    assert run.extraction_errors == 2 and run.persisted == 0
    assert run.metrics[0]["calls"] == 0
    extract.assert_not_called()


def test_capped_run_disables_sdk_retries(sessions, monkeypatch):
    from app import extractor

    client = Mock()
    client.return_value.models.generate_content.side_effect = RuntimeError("Single attempt")
    monkeypatch.setattr(extractor, "validate_config", lambda: None)
    monkeypatch.setattr(extractor.genai, "Client", client)
    run = ingest.ingest_cookbook(COOKBOOK, 1, factory=sessions, max_calls=1)
    assert client.call_args.kwargs["http_options"].retry_options.attempts == 1
    assert run.metrics[0]["calls"] == 1 and run.extraction_errors == 1
    client.return_value.models.generate_content.assert_called_once()
    client.return_value.close.assert_called_once()
