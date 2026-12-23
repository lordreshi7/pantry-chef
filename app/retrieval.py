"""User-facing retrieval always starts with fresh source-scoped SQL snapshots."""

from dataclasses import dataclass
from math import isfinite
from time import perf_counter

from app.allergens import check_constraints
from app.matching import RecipeMatch, rank_key, recommend
from app.recipe_repository import RecipeRepository
from app.schemas import UserProfile
from app.vector_store import IndexUnavailable, open_index


@dataclass(frozen=True)
class HybridWeights:
    feasibility: float = 0.60
    semantic: float = 0.40

    def __post_init__(self):
        if not all(isfinite(x) and 0 <= x <= 1 for x in (self.feasibility, self.semantic)):
            raise ValueError("Weights must be finite and between zero and one")
        if abs(self.feasibility + self.semantic - 1) > 1e-12:
            raise ValueError("Weights must sum to one")


@dataclass(frozen=True)
class Hit:
    match: RecipeMatch
    semantic: float | None
    hybrid: float | None


@dataclass
class Results:
    hits: list[Hit]
    mode: str
    fallback: str | None
    explanation: str
    milliseconds: dict[str, float]


def candidate_union(structured, semantic, k: int, overfetch: int = 3) -> list[int]:
    """Merge ranked ID prefixes without duplicates. Full retrieval uses the corpus size."""
    if k < 1 or overfetch < 1:
        raise ValueError("Candidate limits must be positive")
    limit = k * overfetch
    return list(dict.fromkeys([*structured[:limit], *semantic[:limit]]))


def retrieve(repo: RecipeRepository, source: str, user: UserProfile, query: str = "", *,
             mode: str = "hybrid", k: int = 5, cook_now: bool = False,
             weights: HybridWeights = HybridWeights(), index=None) -> Results:
    """Filters apply in all modes. Free text is a preference, never a profile update."""
    if mode not in ("structured", "semantic", "hybrid") or not source or not source.strip():
        raise ValueError("Provide a supported mode and source")
    if type(k) is not int or k < 1:
        raise ValueError("Expected a positive integer limit")
    start = perf_counter()
    rows = repo.list_stored_recipes(identity=source)
    loaded = perf_counter()
    times = {"sql": (loaded - start) * 1000}
    matches = {m.internal_id: m for m in recommend(rows, user)}
    reason = ""
    if not rows:
        reason = "No recipes found for this source."
    elif not user.pantry:
        reason = "Add pantry ingredients to find recipes with available ingredients."
    elif not matches:
        blocked = {c.name for row in rows for c in check_constraints(row, user) if c.blocks}
        reason = "No eligible recipe with a required pantry ingredient in common."
        if blocked:
            reason += " Restrictions encountered: " + ", ".join(sorted(blocked)) + "."
    scored = perf_counter()
    scores = {}
    fallback = None
    if mode != "structured" and matches:
        if not query.strip():
            fallback = "Empty query"
        else:
            try:
                store = index if index is not None else open_index(source)
                if store.source != source:
                    raise IndexUnavailable("Wrong source")
                values = store.search(rows, query, times)
                if set(values) != {r.internal_id for r in rows} or not all(
                        0 <= s <= 1 for s in values.values()):
                    raise IndexUnavailable("Incomplete or invalid semantic scores")
                scores = values
            except IndexUnavailable as exc:
                fallback = str(exc)
            except Exception as exc:
                #Isolate optional backend errors without exposing query text or paths.
                fallback = "Semantic backend unavailable (" + type(exc).__name__ + ")"
        if fallback:
            mode = "structured"
    sorting = perf_counter()
    hits = []
    for key in candidate_union(list(matches), list(scores), max(1, len(rows)), 1):
        if key not in matches:
            continue
        match = matches[key]
        value = scores.get(key)
        combined = (weights.feasibility * match.feasibility + weights.semantic * value
                    if value is not None else None)
        hits.append(Hit(match, value, combined))

    def order(hit):
        if mode == "structured":
            return rank_key(hit.match)
        score = hit.hybrid if mode == "hybrid" else hit.semantic
        return (cook_now and not hit.match.fully_feasible, -score, *rank_key(hit.match))

    hits.sort(key=order)
    end = perf_counter()
    times["ranking"] = (scored - loaded + end - sorting) * 1000
    times["total"] = (end - start) * 1000
    return Results(hits[:k], mode, fallback, reason, times)
