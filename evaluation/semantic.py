"""Read-only benchmark. Run python -m evaluation.semantic after local indexing."""

from datetime import date
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from sqlalchemy import text

from app.import_database import import_sessions
from app.matching import match_ingredients
from app.normalization import aggregate_pantry
from app.recipe_repository import RecipeRepository
from app.retrieval import HybridWeights, retrieve
from app.schemas import UserProfile
from app.vector_store import open_index
from evaluation.evaluate import ranking_metrics, ratio
from scripts.migrate_json_to_mysql import DIGEST


LABELS = Path(__file__).with_name("semantic_cases.json")


def profile(data, pantry, fields):
    items = list(data["pantries"]["base"])
    if pantry != "base":
        items.extend(data["pantries"][pantry])
    return UserProfile(pantry=[dict(name=n, quantity=q, unit=u) for n, q, u in items], **fields)


def summarize(rows):
    totals = {}
    for key in ("precision_at_3", "p5", "recall_at_5", "ndcg_at_5", "mrr"):
        values = [r[key] for r in rows if r[key] is not None]
        totals[key] = [mean(values) if values else None, len(values)]
    totals["returned"] = n = sum(len(r["ids"]) for r in rows)
    for key in ("violations", "full"):
        total = sum(r[key] for r in rows)
        totals[key] = [total, ratio(total, n)]
    totals["correct_empty"] = sum(not r["ids"] and r["negative"] for r in rows)
    totals["negative"] = sum(r["negative"] for r in rows)
    totals["unexpected_empty"] = sum(not r["ids"] and not r["negative"] for r in rows)
    totals["latency"] = {}
    for key in ("sql", "embedding", "vector", "ranking", "total"):
        times = sorted(r["ms"][key] for r in rows if key in r["ms"])
        if times:
            totals["latency"][key] = [median(times), times[ceil(.95 * len(times)) - 1], len(times)]
    return totals


def trial(repo, store, data, case, mode, weight):
    result = retrieve(repo, DIGEST, profile(data, case["pantry"], case["profile"]), case["q"],
                      mode=mode, index=store, cook_now=case["cook"],
                      weights=HybridWeights(weight, 1 - weight))
    if result.fallback:
        raise RuntimeError("Benchmark cannot compare a fallback: " + result.fallback)
    ids = [int(hit.match.stored.recipe.id[1:]) for hit in result.hits]
    grades = {int(k): v for k, v in case["grades"].items()}
    hits = [i for i, key in enumerate(ids, 1) if grades.get(key, 0)]
    return dict(id=case["id"], ids=ids, negative=not grades,
                scores=[[h.match.internal_id, h.match.feasibility, h.semantic, h.hybrid]
                        for h in result.hits], ms=result.milliseconds,
                violations=sum(key not in data["allowed"][case["gate"]] for key in ids),
                full=sum(h.match.fully_feasible for h in result.hits),
                p5=len(hits) / 5, mrr=(1 / hits[0] if hits else 0) if grades else None,
                **ranking_metrics(ids, grades))


def benchmark(repo, data, structured_only=False):
    corpus = {r.recipe.id: r for r in repo.list_stored_recipes(identity=DIGEST)}
    if set(corpus) != {f"R{i:03}" for i in range(1, 21)}:
        raise ValueError("Unexpected evaluation corpus")
    correct = 0
    for pantry, number, name, amount, unit in data["shortfalls"]:
        stock = aggregate_pantry(profile(data, pantry, {}).pantry)
        matches = match_ingredients(corpus[f"R{number:03}"], stock)
        line = next(m for m in matches if m.name == name)
        correct += int(line.unit == unit and line.shortfall is not None
                       and abs(line.shortfall - amount) <= 1e-8)
    report = dict(date=str(date.today()), dataset=sha256(LABELS.read_bytes()).hexdigest(),
                  shortfalls=[correct, len(data["shortfalls"])], runs={})
    dev = [q for q in data["queries"] if q["split"] == "dev"]
    test = [q for q in data["queries"] if q["split"] == "test"]
    modes = ["structured"]
    store = None
    if not structured_only:
        start = perf_counter()
        store = open_index(DIGEST)
        trial(repo, store, data, dev[0], "semantic", .6)
        report["first_ms"] = (perf_counter() - start) * 1000
        modes.extend(["semantic", "hybrid"])
    for split, queries in [("dev", dev), ("test", test)]:
        for mode in modes:
            weights = [.0, .3, .6, .9, 1.] if mode == "hybrid" and split == "dev" else [.6]
            for weight in weights:
                rows = [trial(repo, store, data, q, mode, weight) for q in queries]
                report["runs"][f"{split}-{mode}-{weight}"] = dict(summary=summarize(rows), cases=rows)
    return report


if __name__ == "__main__":
    with import_sessions("pantry_chef")() as session:
        session.execute(text("START TRANSACTION READ ONLY"))
        data = json.loads(LABELS.read_text(encoding="utf8"))
        print(json.dumps(benchmark(RecipeRepository(session), data)))
