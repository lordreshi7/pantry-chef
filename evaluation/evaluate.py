"""Run the fixed synthetic benchmark with read-only MySQL access.

Usage: python -m evaluation.evaluate --split all --runs 30
"""

import argparse
from collections import Counter
from datetime import date
from hashlib import sha256
import json
from math import ceil, log2
from pathlib import Path
import platform
from statistics import median
from time import perf_counter_ns

from sqlalchemy import text

from app.import_database import import_sessions
from app.matching import recommend, match_ingredients, Weights
from app.normalization import aggregate_pantry
from app.recipe_repository import RecipeRepository
from app.schemas import StoredRecipe, UserProfile
from scripts.migrate_json_to_mysql import DIGEST


ROOT = Path(__file__).resolve().parent


def sample_corpus() -> list[StoredRecipe]:
    """Only the reviewed PDF fingerprint is eligible. No demo rows."""
    with import_sessions("pantry_chef")() as session:
        session.execute(text("START TRANSACTION READ ONLY"))
        rows = RecipeRepository(session).list_stored_recipes(identity=DIGEST)
        if len(rows) != 20 or {i.recipe.id for i in rows} != {f"R{i:03d}" for i in range(1, 21)}:
            raise ValueError("Unexpected cookbook corpus")
        return rows


def dcg(grades: list[int]) -> float:
    return sum((2**grade - 1) / log2(rank + 2) for rank, grade in enumerate(grades[:5]))


def ratio(numerator: float, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def ranking_metrics(ids: list[str], grades: dict[str, int]) -> dict:
    actual = [grades.get(key, 0) for key in ids]
    relevant = sum(v > 0 for v in grades.values())
    ideal = dcg(sorted(grades.values(), reverse=True))
    return {
        "precision_at_3": sum(v > 0 for v in actual[:3]) / 3,
        "recall_at_5": ratio(sum(v > 0 for v in actual[:5]), relevant),
        "ndcg_at_5": ratio(dcg(actual), ideal)
    }


def summary(rows: list[dict]) -> dict:
    counts = sum((Counter(row["counts"]) for row in rows), Counter())
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    result = {
        "cases": len(rows), "counts": {key: counts[key] for key in ("tp", "fp", "fn", "tn", "correct", "labels", "violations", "returned")},
        "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "quantity_accuracy": ratio(counts["correct"], counts["labels"]),
        "constraint_violation_rate": ratio(counts["violations"], counts["returned"])
    }
    for metric in ("precision_at_3", "recall_at_5", "ndcg_at_5"):
        values = [r[metric] for r in rows if r[metric] is not None]
        result[metric] = ratio(sum(values), len(values))
        result[metric + "_n"] = len(values)
    return result


def evaluate(corpus: list[StoredRecipe], split: str = "all", runs: int = 30) -> dict:
    """Measure only recommendation time. Score ingredient probes before filtering."""
    if runs < 1:
        raise ValueError("At least one timing repetition required")
    cases = json.loads((ROOT / "test_cases.json").read_text(encoding="utf8"))
    truth = json.loads((ROOT / "ground_truth.json").read_text(encoding="utf8"))
    by_id = {i.recipe.id: i for i in corpus}
    rows, times, first = [], [], []
    for case in cases:
        if split != "all" and case["split"] != split:
            continue
        user = UserProfile.model_validate(case["profile"])
        labels = truth[case["id"]]
        target = by_id[case["target"]]
        groups = match_ingredients(target, aggregate_pantry(user.pantry), user.servings)
        actual = {m.name: m for m in groups}
        expected = labels["status"]
        if len(actual) != len(groups) or set(actual) != set(expected):
            raise ValueError("Ingredient labels out of sync with the selected recipe")
        positive = {k for k, v in expected.items() if v != "missing"}
        predicted = {k for k, m in actual.items() if m.pantry}
        start = perf_counter_ns()
        ranked = recommend(corpus, user)
        first.append((perf_counter_ns() - start) / 1e6)
        ids = [r.stored.recipe.id for r in ranked]
        for _ in range(runs):
            start = perf_counter_ns()
            repeat = recommend(corpus, user)
            times.append((perf_counter_ns() - start) / 1e6)
            if [r.stored.recipe.id for r in repeat] != ids:
                raise RuntimeError("Ranking changed between runs")
        counts = dict(tp=len(positive & predicted), fp=len(predicted - positive),
                      fn=len(positive - predicted), tn=len(expected.keys() - positive - predicted),
                      labels=len(expected), correct=sum(actual[k].status == v for k, v in expected.items()),
                      violations=sum(key not in labels["eligible"] for key in ids), returned=len(ids))
        rows.append(dict(id=case["id"], split=case["split"], counts=counts,
                         top5=ids[:5], scores=[round(m.feasibility, 5) for m in ranked[:5]],
                         statuses={k: m.status for k, m in actual.items()},
                         **ranking_metrics(ids, labels["relevance"])))
    if not rows:
        raise ValueError("No benchmark cases")
    return dict(date=str(date.today()), source=DIGEST, python=platform.python_version(),
                hardware=platform.machine(), processor=platform.processor(), weights=Weights().model_dump(),
                dataset_hash=sha256(json.dumps([cases, truth], sort_keys=True).encode()).hexdigest(),
                corpus_hash=sha256(json.dumps([r.model_dump() for r in corpus], sort_keys=True).encode()).hexdigest(),
                summary=summary(rows), splits={s: summary([r for r in rows if r["split"] == s])
                                              for s in sorted({r["split"] for r in rows})},
                timing_ms=dict(first_case=first[0], warm_n=len(times), median=median(times),
                               p95=sorted(times)[ceil(0.95 * len(times)) - 1]), cases=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["all", "development", "holdout"], default="all")
    parser.add_argument("--runs", type=int, default=30)
    args = parser.parse_args()
    try:
        print(json.dumps(evaluate(sample_corpus(), args.split, args.runs), indent=2))
    except Exception as error:
        raise SystemExit(f"Evaluation stopped ({type(error).__name__}). Check corpus and labels.") from None
