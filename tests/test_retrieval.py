"""Local fakes by default. Real Chroma runs only on explicit opt-in."""

import os
from unittest.mock import Mock

import pytest

from app.embeddings import CONFIG, document
from app.retrieval import HybridWeights, candidate_union, retrieve
from app.schemas import StoredRecipe, UserProfile
from app.vector_store import IndexUnavailable, RecipeIndex, open_index, relevance


SOURCE = "a" * 64


def row(key=1, name="Rice", quantity=1, diet="vegan"):
    return StoredRecipe(internal_id=key, allergen_absence_confirmed=False, recipe={
        "id": str(key), "name": name, "source": {"source_type": "pdf", "source_name": "Book"},
        "dietary_classification": diet, "cook_time_mins": 0,
        "ingredients": [{"name": "rice", "quantity": quantity, "unit": "g"}],
        "steps": [{"step_number": 1, "instruction": "Stir."}]
    })


class Encoder:
    def encode(self, texts):
        return [[1.] + [0.] * 383 for _ in texts]


def fake():
    collection = Mock(metadata=dict(CONFIG, source=SOURCE),
                      configuration={"hnsw": {"space": "cosine"}})
    collection.get.return_value = dict(ids=[], metadatas=[], documents=[])
    return RecipeIndex(collection, SOURCE, Encoder())


def test_document():
    d = document(row())
    assert d.id == "1" and d.checksum == document(row()).checksum
    assert d.checksum != document(row(name="New")).checksum
    assert d.text == "Recipe: Rice\nDiet: vegan\nIngredients: rice\nCook minutes: 0\nMethod: Stir."


@pytest.mark.parametrize("key", ["model", "revision", "dimensions", "distance", "format_version", "source"])
def test_incompatible_collection(key):
    c = fake().collection
    c.metadata[key] = "other"
    with pytest.raises(IndexUnavailable):
        RecipeIndex(c, SOURCE, Encoder())


def test_incremental_changes_and_stale_protection():
    index = fake()
    rows = [row(), row(2)]
    assert index.sync(rows)["upserted"] == 2
    c = index.collection
    c.get.return_value = {k: v for k, v in c.upsert.call_args.kwargs.items() if k != "embeddings"}
    assert index.sync(rows)["skipped"] == 2
    assert c.upsert.call_count == 1
    assert index.sync([row(name="Updated"), row(2)])["upserted"] == 1
    assert c.upsert.call_args.kwargs["ids"] == ["1"]
    assert index.sync([row()])["stale"] == ["2"]
    with pytest.raises(IndexUnavailable):
        index.search([row()], "rice", {})
    with pytest.raises(ValueError):
        index.sync([row()], approved_stale=("1",))
    c.delete.assert_not_called()
    index.sync([row()], approved_stale=("2",))
    c.delete.assert_called_once_with(ids=["2"])


def test_distance_and_union():
    assert [relevance(x) for x in (0, 1, 2)] == [1, .5, 0]
    with pytest.raises(IndexUnavailable):
        relevance(float("nan"))
    assert candidate_union([1, 2, 3], [2, 4, 5], 1, 2) == [1, 2, 4]


@pytest.mark.parametrize("f,s", [(1, 1), (-1, 2), (.3, .4), (float("nan"), 0)])
def test_invalid_weights(f, s):
    with pytest.raises(ValueError):
        HybridWeights(f, s)


def run(rows, scores, *, source=SOURCE, query="rice", **options):
    repo = Mock()
    repo.list_stored_recipes.return_value = rows
    index = Mock(source=source)
    index.search.return_value = scores
    user = UserProfile(pantry=[{"name": "rice", "unit": "g", "quantity": 1}],
                       dietary_preference=["vegan"])
    result = retrieve(repo, SOURCE, user, query, index=index, **options)
    repo.list_stored_recipes.assert_called_once_with(identity=SOURCE)
    return result


def test_hybrid_and_cook_now():
    rows = [row(), row(2, quantity=2), row(3, diet="non-vegetarian")]
    scores = {1: 0., 2: .9, 3: 1.}
    result = run(rows, scores)
    assert [h.match.internal_id for h in result.hits] == [2, 1]
    assert result.hits[0].hybrid == pytest.approx(.6 * .7 + .4 * .9)
    assert result.hits[0].match.insufficient[0].shortfall == 1
    assert run(rows, scores, cook_now=True, k=1).hits[0].match.internal_id == 1
    assert len(run(rows, scores, mode="semantic").hits) == 2
    assert run([row(2), row()], {1: .2, 2: .2}).hits[0].match.internal_id == 1


def test_fallback_and_empty_results():
    for result in [run([row()], {}), run([row()], {}, query=" "), run([row()], {}, source="b"*64)]:
        assert result.fallback and result.mode == "structured"
        assert result.hits[0].semantic is result.hits[0].hybrid is None
    assert "diet" in run([row(diet="vegetarian")], {}).explanation
    assert run([], {}).explanation


@pytest.mark.skipif(os.getenv("RUN_CHROMA") != "1", reason="Opt-in temporary Chroma integration")
def test_temporary_chroma(tmp_path):
    index = open_index(SOURCE, path=tmp_path, create=True, encoder=Encoder())
    index.sync([row()])
    reopened = open_index(SOURCE, path=tmp_path, encoder=Encoder())
    assert reopened.sync([row()])["skipped"] == 1
    assert reopened.search([row()], "rice", {}) == {1: pytest.approx(1)}
    other = open_index("b" * 64, path=tmp_path, create=True, encoder=Encoder())
    assert other.collection.count() == 0
    with pytest.raises(IndexUnavailable):
        other.search([row()], "rice", {})


def test_missing_or_foreign_index(tmp_path):
    with pytest.raises(IndexUnavailable):
        open_index(SOURCE, path=tmp_path)
    assert not list(tmp_path.iterdir())
    index = fake()
    index.collection.get.return_value = dict(ids=["1"], metadatas=[dict(source="b"*64)],
                                             documents=["Other"])
    with pytest.raises(IndexUnavailable):
        index.sync([row()])
    index.collection.upsert.assert_not_called()


def test_allergy_check_precedes_embedding():
    repo = Mock()
    repo.list_stored_recipes.return_value = [row()]
    index = Mock(source=SOURCE)
    user = UserProfile(allergies=["milk"], pantry=[{"name": "rice"}])
    result = retrieve(repo, SOURCE, user, "rice", index=index)
    assert not result.hits and "allergens" in result.explanation
    index.search.assert_not_called()


def test_failure_does_not_leak_backend_details():
    repo = Mock()
    repo.list_stored_recipes.return_value = [row()]
    index = Mock(source=SOURCE)
    index.search.side_effect = OSError("private path")
    result = retrieve(repo, SOURCE, UserProfile(pantry=[{"name": "rice"}]), "rice", index=index)
    assert result.mode == "structured" and result.hits
    assert "private" not in result.fallback


@pytest.mark.skipif(os.getenv("RUN_LOCAL_MODEL") != "1", reason="Opt-in cached MiniLM integration")
def test_local_model(tmp_path):
    index = open_index(SOURCE, path=tmp_path, create=True)
    dishes = [row(), row(2, "Pasta")]
    assert index.sync(dishes)["upserted"] == 2
    assert index.sync(dishes)["skipped"] == 2
    scores = index.search(dishes, "pasta", {})
    assert scores[2] > scores[1]
    changed = [row(), row(2, "Lentil Soup")]
    with pytest.raises(IndexUnavailable):
        index.search(changed, "soup", {})
    assert index.sync(changed)["upserted"] == 1
    assert index.collection.count() == 2


def test_metrics_distinguish_zero_and_undefined():
    from evaluation.semantic import summarize

    result = summarize([dict(precision_at_3=0, p5=0, recall_at_5=None, ndcg_at_5=None,
                             mrr=None, ids=[], full=0, violations=0, negative=True, ms={})])
    assert result["mrr"] == [None, 0]
    assert result["p5"] == [0, 1]
    assert result["violations"] == [0, None]
    assert result["correct_empty"] == 1


def test_semantic_labels_are_disjoint_and_consistent():
    import json
    from evaluation.semantic import LABELS, profile

    data = json.loads(LABELS.read_text())
    cases = data["queries"]
    assert len({q["id"] for q in cases}) == len(cases) == 24
    for q in cases:
        assert q["split"] in {"dev", "test"}
        assert all(1 <= v <= 3 and int(k) in data["allowed"][q["gate"]]
                   for k, v in q["grades"].items())
        assert profile(data, q["pantry"], q["profile"]).pantry
