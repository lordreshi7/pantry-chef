"""Conservative evidence checks. A passing check is never a safety guarantee."""

from typing import Literal

from app.normalization import canonical_name, clean
from app.schemas import PantryBaseModel, StoredRecipe, UserProfile


class ConstraintResult(PantryBaseModel):
    name: str
    hard: bool
    status: Literal["pass", "conflict", "unknown", "unchecked"]
    reason: str

    @property
    def blocks(self) -> bool:
        return self.hard and self.status in {"conflict", "unknown"}


#========================
#Evidence includes optional ingredients and composite food names
#========================

FAMILIES = {
    "milk": {"milk", "dairy", "butter", "ghee", "paneer", "cheddar", "cheese",
             "cream", "whey", "yogurt", "yoghurt"},
    "egg": {"egg", "eggs"},
    "peanut": {"peanut", "peanuts", "groundnut", "groundnuts"},
    "soy": {"soy", "soya", "soybean", "soybeans", "tofu", "miso"},
    "fish": {"fish", "salmon"},
    "wheat": {"wheat"},
    "oats": {"oat", "oats"}
}
ALIASES = {word: family for family, terms in FAMILIES.items() for word in terms}


def evidence(name: str) -> set[str]:
    value = canonical_name(name)
    terms = set(value.replace("-", " ").split())
    if value == "peanut butter":
        terms.discard("butter")
    result = {value} | {ALIASES.get(word, word) for word in terms}
    if value == "soy sauce":
        result.add("wheat")
    if result & {"wheat", "barley", "rye"}:
        result.add("gluten")
    return result


def _check(name: str, status: str, reason: str, hard: bool = True) -> ConstraintResult:
    return ConstraintResult(name=name, status=status, reason=reason, hard=hard)


def check_allergens(item: StoredRecipe, allergies: list[str]) -> ConstraintResult:
    """Reject unresolved requests even when no known ingredient conflicts."""
    if not allergies:
        return _check("allergens", "unchecked", "No allergies supplied.")
    requested = {ALIASES.get(clean(a), canonical_name(a)) for a in allergies}
    conflicts = []
    for kind, names in (("declared", item.recipe.allergens),
                        ("ingredient", [i.name for i in item.recipe.ingredients])):
        for name in names:
            hits = requested & evidence(name)
            if hits:
                conflicts.append(f"{kind} {name} ({', '.join(sorted(hits))})")
    if conflicts:
        return _check("allergens", "conflict", "Evidence: " + ", ".join(conflicts))
    if requested - (set(FAMILIES) | {"gluten"}):
        return _check("allergens", "unknown", "Unrecognized allergy needs review.")
    if item.allergen_status != "confirmed_absent" or not item.recipe.ingredients:
        return _check("allergens", "unknown", "No complete absence confirmation for this request.")
    return _check("allergens", "pass", "Explicit absence recorded. Verify ingredients and cross-contact.")


#========================
#Declared diet, equipment and time are hard when requested
#========================

DIETS = {
    "vegan": {"vegan"},
    "vegetarian": {"vegetarian", "vegan"},
    "eggetarian": {"eggetarian", "vegetarian", "vegan"},
    "non-vegetarian": {"non-vegetarian"}
}
LEVELS = ["beginner", "intermediate", "advanced"]


def _diet(item: StoredRecipe, requested: list[str]) -> ConstraintResult:
    requested = [d for d in requested if clean(d) not in {"any", "unrestricted", "no preference"}]
    if not requested:
        return _check("diet", "unchecked", "No diet requested.")
    label = clean(item.recipe.dietary_classification or "")
    choices = {clean(d) for d in requested}
    if label not in DIETS or not choices <= DIETS.keys():
        return _check("diet", "unknown", "Unknown classification or unsupported diet.")
    if not all(label in DIETS[d] for d in choices):
        return _check("diet", "conflict", f"Classification {label} conflicts with requested diet.")
    terms = set()
    for name in item.recipe.allergens + [i.name for i in item.recipe.ingredients]:
        terms.update(evidence(name))
    excluded = set()
    if choices - {"non-vegetarian"}:
        excluded.update({"fish", "chicken", "pork", "beef", "meat"})
    if choices & {"vegetarian", "vegan"}:
        excluded.add("egg")
    if "vegan" in choices:
        excluded.update({"milk", "honey"})
    if terms & excluded:
        return _check("diet", "conflict", "Conflicting evidence: " + ", ".join(sorted(terms & excluded)))
    return _check("diet", "pass", f"Matches declared {label} classification.")


def check_constraints(item: StoredRecipe, user: UserProfile) -> list[ConstraintResult]:
    """An omitted inventory leaves equipment unchecked. An explicit empty inventory has no tools."""
    r = item.recipe
    results = [check_allergens(item, user.allergies), _diet(item, user.dietary_preference)]
    if user.available_equipment is None:
        tool = _check("equipment", "unchecked", "No equipment inventory supplied.")
    elif not r.equipment or any(not clean(e.name) for e in r.equipment):
        tool = _check("equipment", "unknown", "Required equipment is unknown.")
    else:
        missing = {clean(e.name) for e in r.equipment} - {clean(e.name) for e in user.available_equipment}
        tool = (_check("equipment", "conflict", "Missing: " + ", ".join(sorted(missing)))
                if missing else _check("equipment", "pass", "Required equipment names present."))
    results.append(tool)
    limit = user.max_cooking_time_mins
    if limit is None:
        time = _check("time", "unchecked", "No time limit.")
    elif limit <= 0 or any(t is None or t < 0 for t in (r.prep_time_mins, r.cook_time_mins)):
        time = _check("time", "unknown", "Invalid limit or incomplete prep and cook times.")
    else:
        total = r.prep_time_mins + r.cook_time_mins
        time = _check("time", "pass" if total <= limit else "conflict", f"{total} minutes vs {limit} allowed.")
    results.append(time)
    difficulty = clean(r.difficulty or "")
    if not user.skill_level:
        skill = _check("skill", "unchecked", "No skill level supplied.", False)
    elif difficulty not in LEVELS:
        skill = _check("skill", "unknown", "Difficulty unknown.", False)
    else:
        fits = LEVELS.index(difficulty) <= LEVELS.index(user.skill_level)
        skill = _check("skill", "pass" if fits else "conflict", f"{difficulty} vs {user.skill_level}.", False)
    return [*results, skill]
