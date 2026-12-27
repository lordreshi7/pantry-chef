"""Display labels for trusted assessments and user-entered values."""
import re


LABELS = {
    "dietary_preference":"Diet", "max_cooking_time_mins":"Cooking time",
    "available_equipment":"Equipment", "skill_level":"Skill level",
    "semantic_unavailable":"Using pantry-based recommendations",
    "deterministic_fallback":"Standard recipe matching",
    "propose_profile_update":"Profile update proposed", "get_recipe_details":"Recipe details viewed",
    "get_profile":"Profile viewed", "search_recipes":"Recipe search", "chat":"AI Chef",
    "invalid_json":"Unable to process the model response", "invalid_selection":"Invalid recipe selection",
    "provider_failure":"Gemini request failed", "budget_exhausted":"Request limit reached",
    "disabled":"Gemini off", "unauthorized":"Demo access required", "unavailable":"Gemini unavailable",
    "structured":"Pantry fit", "cook_now":"Ready to cook", "no_cook":"No cooking",
    "success":"Draft extracted", "partial":"Partial draft", "non_recipe":"No recipe found",
    "insufficient":"Insufficient recipe evidence", "invalid":"Draft validation failed",
    "multiple_recipes":"Multiple recipes", "request_rejected":"Video request rejected",
}


def title(value):
    text = str(value).replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def label(code):
    return LABELS.get(code, title(code)) if code else "—"


def count(n, noun):
    return f"{n:,} {noun}" + ("" if n == 1 else "s")


def amount(q, unit):
    if q is None:
        return unit if unit and unit.lower() == 'to taste' else 'Unknown' + (f' ({unit})' if unit else '')
    if unit == "count":
        return f"{q:g}"
    if unit in {"slice", "clove", "stalk", "piece"} and q != 1:
        unit += "s"
    return f"{q:g} {unit or ''}".strip()


def human(value):
    if value is None:
        return "Unspecified"
    if isinstance(value, (list, tuple)):
        return ", ".join(map(human, value)) or "None"
    if isinstance(value, dict):
        if "name" in value:
            extra = amount(value["quantity"], value.get("unit")) if "quantity" in value else ""
            return join(title(value["name"]), extra)
        return join(*(f"{label(key)} · {human(val)}" for key,val in value.items()))
    return title(value)


def join(*values):
    return "  ·  ".join(str(v) for v in values if v is not None and v != "")


def preference(key, value):
    if value is not None:
        if key == "max_cooking_time_mins":
            return f"Up to {value} min"
        if key == "servings":
            return count(value, "serving")
    return human(value)


def timing(recipe):
    prep, cook = recipe.prep_time_mins, recipe.cook_time_mins
    if prep is not None and cook is not None:
        return f"{prep + cook} min"
    if cook is not None:
        return f"Cook {cook} min"
    if prep is not None:
        return f"Prep {prep} min"
    return "Time unspecified"


def availability(d):
    if d.fully_feasible:
        return "Ready to cook"
    return join(*(f"{len(lines)} {word}" for lines, word in (
        (d.missing,"missing"), (d.insufficient,"short"), (d.unknown,"to check")) if lines)) or "Check pantry"


def recommendation(detail):
    """Describe only the first verified match and its assessed requirements."""
    parts = [f"{detail.recipe.name} · {timing(detail.recipe)}."]
    present = [x.name for x in detail.requirements if x.status != "missing"]
    if detail.fully_feasible:
        parts.append("You have enough of the required ingredients.")
    elif present:
        parts.append("On hand: " + ", ".join(present) + ".")
    for lines, prefix in ((detail.missing, "Missing"), (detail.insufficient, "Short on"),
                          (detail.unknown, "Check quantities or units for")):
        if lines:
            parts.append(prefix + ": " + ", ".join(x.name for x in lines) + ".")
    return " ".join(parts)


def response_kind(prompt):
    #Presentation only. The session has already authorized the selection.
    text = " ".join(prompt.casefold().split())
    if "missing" in text or "do i need" in text:
        return "missing"
    if re.search(r"^(?:can i (make|cook) (this|it|that)|do i have enough) for ", text):
        return "servings"
    if "complete recipe" in text or "recipe for " in text:
        return "recipe"
    if re.search(r"\b(steps?|instructions?|prepare|how do i (make|cook))\b", text):
        return "method"
    return "recipe"
