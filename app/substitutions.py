"""Reviewed synthetic substitutions. Only the offline evaluation path opts in."""

from itertools import combinations, islice
from math import isclose, isfinite
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.allergens import ConstraintResult, check_constraints
from app.matching import Weights, match_ingredients, score_components
from app.normalization import aggregate_pantry, canonical_name, convert_quantity, normalize_unit
from app.schemas import Ingredient, StoredRecipe, UserProfile


CATALOG_PATH = Path(__file__).resolve().parents[1] / "data" / "substitutions.json"
APPROVED_DIGEST = "05cf273ec0f8c136c98483edb7e36d22b410afc1ad0778a1d8f53ac965e11c18"


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)


class Rule(Record):
    rule_id: str = Field(pattern=r"^SUB[0-9]{3}$")
    recipe_id: str = Field(pattern=r"^R[0-9]{3}$")
    original: str
    substitute: str
    units: tuple[Literal["g", "ml", "tsp", "tbsp"], ...]
    original_parts: int = Field(gt=0)
    substitute_parts: int = Field(gt=0)
    mode: Literal["shortfall", "complete"]
    adjustment: str = Field(min_length=1)
    preparation: Literal["diced"] | None
    limitation: str = Field(min_length=1)
    diet: Literal["recheck"]
    allergens: Literal["unverified"]
    provenance: str = Field(min_length=1)
    review: Literal["offline_only"]

    @model_validator(mode="after")
    def valid_direction(self) -> "Rule":
        names = {self.original, self.substitute}
        if len(names) != 2 or any(not n or canonical_name(n) != n for n in names):
            raise ValueError("Expected distinct canonical ingredients")
        if not self.units or ("g" in self.units and len(self.units) != 1):
            raise ValueError("Expected one measurement family")
        return self


class Catalog(Record):
    version: str = Field(min_length=1)
    rules: tuple[Rule, ...] = Field(min_length=1, max_length=25)

    @model_validator(mode="after")
    def unique(self) -> "Catalog":
        if len({r.rule_id for r in self.rules}) != len(self.rules) or len({
            (r.recipe_id, r.original, r.substitute) for r in self.rules
        }) != len(self.rules):
            raise ValueError("Duplicate substitution rule")
        return self


def offline_catalog() -> Catalog:
    raw = CATALOG_PATH.read_text(encoding="utf-8")
    if sha256(raw.encode()).hexdigest() != APPROVED_DIGEST:
        raise ValueError("Catalog changed since offline approval")
    return Catalog.model_validate_json(raw)


#========================
#Allocation in serving-adjusted base units
#========================

MAX_PLANS = 32
DISHES = {
    "R001": "Vegetable Pulao", "R003": "Paneer Bhurji", "R004": "Chickpea Salad",
    "R009": "Black Bean Tacos", "R010": "Vegetable Quesadilla", "R011": "Tofu Stir-Fry",
    "R012": "Egg Fried Rice", "R014": "Peanut Noodles", "R015": "Lemon Chicken Skillet",
    "R016": "Baked Salmon", "R019": "Avocado Toast", "R020": "Apple Cinnamon Pancakes",
}


class Decision(Record):
    rule_id: str
    reason: str
    original: str = ""
    substitute: str = ""
    unit: str | None = None
    replaced: float | None = None
    needed: float | None = None
    free: float | None = None
    adjustment: str = ""
    limitation: str = ""


def allocate(item: StoredRecipe, profile: UserProfile, catalog: Catalog,
             ids: tuple[str, ...]) -> tuple[Decision, ...]:
    """One ledger per alternative. Reserve the original batch before any replacements."""
    if not ids or len(ids) > 25 or len(set(ids)) != len(ids):
        return (Decision(rule_id="", reason="empty_duplicate_or_excessive"),)
    index = {r.rule_id: r for r in catalog.rules}
    if any(key not in index for key in ids):
        return (Decision(rule_id="", reason="unknown_rule"),)
    rules = [index[key] for key in sorted(ids)]
    recipe = item.recipe
    if any(r.recipe_id != recipe.id or DISHES.get(r.recipe_id) != recipe.name for r in rules):
        return (Decision(rule_id="", reason="wrong_recipe"),)
    originals = {r.original for r in rules}
    if len(originals) != len(rules) or originals.intersection(r.substitute for r in rules):
        return tuple(Decision(rule_id=r.rule_id, reason="duplicate_target_or_chain") for r in rules)

    pantry = aggregate_pantry(profile.pantry)
    matches = match_ingredients(item, pantry, profile.servings)
    free = {(name, unit): total for name, stock in pantry.items()
            for unit, total in stock.totals.items()}
    uncertain = set()
    for line in matches:
        key = line.name, line.unit
        if line.required is None or line.status == "unknown":
            uncertain.add(line.name)
        elif key in free:
            free[key] = max(0.0, free[key] - line.required)

    result = []
    for rule in rules:
        targets = [line for line in matches if line.name == rule.original]
        decision = Decision(rule_id=rule.rule_id, original=rule.original,
                            substitute=rule.substitute, reason="unsupported_requirement",
                            adjustment=rule.adjustment, limitation=rule.limitation)
        if len(targets) != 1 or len(targets[0].requirements) != 1:
            result.append(decision)
            continue
        target = targets[0]
        source = target.requirements[0]
        reason = None
        if normalize_unit(source.unit) not in rule.units:
            reason = "unsupported_unit"
        elif source.preparation != rule.preparation:
            reason = "unsupported_preparation"
        elif target.status == "available":
            reason = "already_available"
        elif target.status == "unknown" or target.shortfall is None:
            reason = "unknown_requirement_or_stock"
        elif rule.substitute in uncertain:
            reason = "unknown_reservation"
        if reason:
            result.append(decision.model_copy(update={"reason": reason}))
            continue
        replaced = target.required if rule.mode == "complete" else target.shortfall
        needed = replaced * rule.substitute_parts / rule.original_parts
        key = rule.substitute, target.unit
        amount = free.get(key, 0.0)
        stock = pantry.get(rule.substitute)
        if not isfinite(needed) or needed <= 0:
            result.append(decision.model_copy(update={"reason": "invalid_quantity"}))
            continue
        if amount >= needed or isclose(amount, needed, rel_tol=1e-12):
            reason = "allocated"
            free[key] = max(0.0, amount - needed)
        elif stock and (None in stock.uncertain or target.unit in stock.uncertain):
            reason = "unknown_stock"
        elif stock and key not in free:
            reason = "incompatible_stock_unit"
        else:
            reason = "insufficient_stock"
        result.append(decision.model_copy(update=dict(
            reason=reason, unit=target.unit, replaced=replaced, needed=needed, free=amount)))
    return tuple(result)


def enumerate_plans(item: StoredRecipe, profile: UserProfile, catalog: Catalog,
                    limit: int = MAX_PLANS) -> tuple[list[tuple[Decision, ...]], bool]:
    if not 1 <= limit <= MAX_PLANS:
        raise ValueError("Invalid enumeration bound")
    keys = sorted(r.rule_id for r in catalog.rules if r.recipe_id == item.recipe.id)
    plans = (ids for n in range(1, len(keys) + 1) for ids in combinations(keys, n))
    bounded = list(islice(plans, limit + 1))
    return [allocate(item, profile, catalog, ids) for ids in bounded[:limit]], len(bounded) > limit


#========================
#Detached variation and evidence
#========================

class Gap(Record):
    name: str
    unit: str | None
    status: str
    shortfall: float | None
    explanation: str


class Assessment(Record):
    score: float
    feasible: bool
    remaining: tuple[Gap, ...]
    checks: tuple[ConstraintResult, ...]


class Plan(Record):
    decisions: tuple[Decision, ...]
    outcome: str
    after: Assessment | None = None


class Review(Record):
    outcome: Literal["evaluated", "unsupported"]
    before: Assessment
    plans: tuple[Plan, ...]
    enumeration_limited: bool
    scope: Literal["offline_only_unverified"] = "offline_only_unverified"


def assess(item: StoredRecipe, profile: UserProfile) -> Assessment:
    lines = match_ingredients(item, aggregate_pantry(profile.pantry), profile.servings)
    checks = tuple(check_constraints(item, profile))
    gaps = tuple(Gap.model_validate(line.model_dump(include=set(Gap.model_fields)))
                 for line in lines if line.status != "available")
    return Assessment(score=score_components(lines, Weights())[2], remaining=gaps,
                      feasible=bool(lines) and not gaps and not any(c.blocks for c in checks),
                      checks=checks)


def _variation(item: StoredRecipe, profile: UserProfile,
               decisions: tuple[Decision, ...]) -> StoredRecipe:
    #Ledger amounts are at requested yield. Store native amounts for the normal matcher.
    copy = item.model_copy(deep=True)
    recipe = copy.recipe
    scale = profile.servings / recipe.servings if profile.servings is not None else 1.0
    changes = {d.original: d for d in decisions}
    ingredients = []
    for line in recipe.ingredients:
        d = changes.get(canonical_name(line.name))
        if line.optional or not d:
            ingredients.append(line)
            continue
        original = convert_quantity(line.quantity, line.unit, d.unit)
        removed = d.replaced / scale
        if original > removed and not isclose(original, removed, rel_tol=1e-12):
            ingredients.append(Ingredient(name=line.name, quantity=original - removed,
                                          unit=d.unit, preparation=line.preparation, size=line.size))
        ingredients.append(Ingredient(name=d.substitute, quantity=d.needed / scale,
                                      unit=d.unit, preparation=line.preparation))
    recipe.ingredients = ingredients
    return StoredRecipe(internal_id=item.internal_id, recipe=recipe, allergen_absence_confirmed=False)


def review(item: StoredRecipe, profile: UserProfile, catalog: Catalog,
           ids: tuple[str, ...] | None = None, *, limit: int = MAX_PLANS) -> Review:
    before = assess(item, profile)
    if ids is None:
        groups, limited = enumerate_plans(item, profile, catalog, limit)
    else:
        groups, limited = [allocate(item, profile, catalog, ids)], False
    plans = []
    for decisions in groups:
        outcome = "rejected"
        after = None
        if all(d.reason == "allocated" for d in decisions):
            if not item.recipe.steps or any(not s.instruction.strip() for s in item.recipe.steps):
                outcome = "unsupported_instructions"
            else:
                after = assess(_variation(item, profile, decisions), profile)
                if any(c.blocks for c in (*before.checks, *after.checks)):
                    outcome = "constraint_blocked"
                else:
                    outcome = "eligible" if after.feasible else "remaining_shortfalls"
        plans.append(Plan(decisions=decisions, outcome=outcome, after=after))
    plans.sort(key=lambda p: (p.outcome != "eligible", p.outcome != "remaining_shortfalls",
                              -p.after.score if p.after else 0, len(p.decisions),
                              tuple(d.rule_id for d in p.decisions)))
    return Review(outcome="evaluated" if plans else "unsupported", before=before,
                  plans=tuple(plans), enumeration_limited=limited)
