"""Pure, deterministic pantry comparisons over validated recipe snapshots."""

from collections.abc import Iterable
from math import isclose, isfinite
from typing import TYPE_CHECKING, Literal

from pydantic import Field, computed_field, model_validator

from app.allergens import ConstraintResult, check_constraints
from app.normalization import (
    UNITS, Stock, aggregate_pantry, canonical_name, convert_quantity, normalize_unit, valid_quantity
)
from app.schemas import Ingredient, PantryBaseModel, PantryItem, StoredRecipe, UserProfile


if TYPE_CHECKING:
    from app.recipe_repository import RecipeRepository


#========================
#Public result contract
#========================

class Weights(PantryBaseModel, frozen=True):
    availability: float = Field(default=0.4, ge=0, le=1)
    quantity: float = Field(default=0.6, ge=0, le=1)

    @model_validator(mode="after")
    def validate_total(self) -> "Weights":
        if not isclose(self.availability + self.quantity, 1, abs_tol=1e-12, rel_tol=0):
            raise ValueError("Weights must sum to one")
        return self


class IngredientMatch(PantryBaseModel):
    name: str
    requirements: list[Ingredient]
    pantry: list[PantryItem]
    unit: str | None
    required: float | None
    available: float | None
    shortfall: float | None
    status: Literal["available", "insufficient", "missing", "unknown"]
    coverage: float = Field(ge=0, le=1)
    explanation: str

    @property
    def absent(self) -> bool:
        return not self.pantry

    @property
    def required_unknown(self) -> bool:
        return self.required is None


class RecipeMatch(PantryBaseModel):
    internal_id: int
    stored: StoredRecipe
    ingredients: list[IngredientMatch]
    constraints: list[ConstraintResult]
    ingredient_availability: float = Field(ge=0, le=1)
    quantity_coverage: float = Field(ge=0, le=1)
    feasibility: float = Field(ge=0, le=1)
    fully_feasible: bool
    explanation: str

    @computed_field
    @property
    def missing(self) -> list[IngredientMatch]:
        return [i for i in self.ingredients if i.status == "missing"]

    @computed_field
    @property
    def insufficient(self) -> list[IngredientMatch]:
        return [i for i in self.ingredients if i.status == "insufficient"]

    @computed_field
    @property
    def unknown(self) -> list[IngredientMatch]:
        return [i for i in self.ingredients if i.status == "unknown"]


#========================
#One demand per ingredient and comparable measurement family
#========================

def _compare(name: str, unit: str | None, lines: list[Ingredient],
             stock: Stock, factor: float | None) -> IngredientMatch:
    have = stock.totals.get(unit)
    need = None
    reason = ""
    if factor is None:
        reason = "Cannot scale without positive recipe and requested servings."
    elif not unit:
        reason = "Missing or unsupported recipe unit."
    elif not all(valid_quantity(line.quantity) for line in lines):
        reason = "Missing or invalid required quantity."
    else:
        try:
            total = sum(convert_quantity(i.quantity, i.unit, unit) for i in lines) * factor
            if not isfinite(total) or total <= 0:
                raise ValueError()
            need = total
        except (ValueError, OverflowError):
            reason = "Quantity outside supported range."

    shortfall = None
    coverage = 0.0
    status = "unknown"
    if not name:
        reason = "Missing ingredient name."
    elif not stock.originals:
        status = "missing"
        shortfall = need
        reason = "Absent from pantry. " + (reason or f"Need {need:g} {unit}.")
    elif need is not None:
        if have is None:
            reason = ("Missing or invalid pantry quantity or unit."
                      if unit in stock.uncertain or None in stock.uncertain
                      else "Incompatible pantry units. No conversion assumed.")
        elif have >= need or isclose(have, need, rel_tol=1e-12):
            status, coverage, shortfall = "available", 1.0, 0.0
            reason = f"Have {have:g} of {need:g} {unit} required."
        elif unit in stock.uncertain or None in stock.uncertain:
            reason = f"Only {have:g} {unit} confirmed. Additional amount unknown."
        else:
            status, coverage, shortfall = "insufficient", have / need, need - have
            reason = f"Have {have:g} of {need:g} {unit}. Short by {shortfall:g} {unit}."
    return IngredientMatch(
        name=name, unit=unit, requirements=[i.model_copy(deep=True) for i in lines],
        pantry=[i.model_copy(deep=True) for i in stock.originals],
        required=need, available=have, shortfall=shortfall, status=status,
        coverage=coverage, explanation=reason.strip()
    )


def match_ingredients(item: StoredRecipe, pantry: dict[str, Stock],
                      servings: int | None = None) -> list[IngredientMatch]:
    """Compare the native batch unless the caller explicitly requests a yield."""
    native = item.recipe.servings
    factor = 1.0
    if servings is not None:
        factor = servings / native if native and native > 0 and servings > 0 else None
    groups: dict[tuple[str, str | None], list[Ingredient]] = {}
    for line in item.recipe.ingredients:
        if line.optional:
            continue
        key = normalize_unit(line.unit)
        family = UNITS[key][0] if key else None
        groups.setdefault((canonical_name(line.name), family), []).append(line)
    return [_compare(name, family, lines, pantry.get(name, Stock()), factor)
            for (name, family), lines in groups.items()]


#========================
#Feasibility and ranking
#========================

def score_components(matches: list[IngredientMatch], weights: Weights) -> tuple[float, float, float]:
    """All required groups count. Unknown amounts add no quantity credit."""
    if not matches:
        return 0.0, 0.0, 0.0
    availability = sum(bool(m.pantry) for m in matches) / len(matches)
    quantity = sum(m.coverage for m in matches) / len(matches)
    combined = weights.availability * availability + weights.quantity * quantity
    return availability, quantity, min(1.0, combined)


def rank_key(match: RecipeMatch) -> tuple:
    """Keep full matches first, with skill fit and stable ID breaking ties."""
    skill_warning = any(not c.hard and c.status in {"conflict", "unknown"} for c in match.constraints)
    return (not match.fully_feasible, -match.feasibility, skill_warning, match.internal_id)


def recommend(recipes: Iterable[StoredRecipe], user: UserProfile,
              weights: Weights = Weights()) -> list[RecipeMatch]:
    """Rank an explicitly selected collection. Hard conflicts never enter scoring."""
    pantry = aggregate_pantry(user.pantry)
    results = []
    for item in recipes:
        constraints = check_constraints(item, user)
        if any(c.blocks for c in constraints):
            continue
        matches = match_ingredients(item, pantry, user.servings)
        if not matches:
            continue
        availability, quantity, score = score_components(matches, weights)
        if availability == 0:
            continue
        complete = sum(m.status == "available" for m in matches)
        full = complete == len(matches)
        detail = f"{complete}/{len(matches)} required groups covered."
        if user.servings is None and not (item.recipe.servings and item.recipe.servings > 0):
            detail += " Native batch only. Yield unknown."
        results.append(RecipeMatch(
            internal_id=item.internal_id, stored=item.model_copy(deep=True), ingredients=matches,
            constraints=constraints, ingredient_availability=availability, quantity_coverage=quantity,
            feasibility=score, fully_feasible=full, explanation=detail
        ))
    return sorted(results, key=rank_key)


def recommend_from_source(repository: "RecipeRepository", identity: str, user: UserProfile,
                          weights: Weights = Weights()) -> list[RecipeMatch]:
    """Require an explicit source so unrelated collections cannot enter ranking."""
    if not identity or not identity.strip():
        raise ValueError("A source identity is required")
    return recommend(repository.list_stored_recipes(identity=identity), user, weights)
