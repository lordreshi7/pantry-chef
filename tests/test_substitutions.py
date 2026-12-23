import json

import pytest

from app.normalization import canonical_name
from app.schemas import Ingredient, PantryItem, Recipe, Source, Step, StoredRecipe, UserProfile
from app.substitutions import Catalog, allocate, enumerate_plans, offline_catalog, review


def test_review_scope_and_oil_identity():
    rules = offline_catalog().rules
    assert len(rules) == 16
    assert len({r.recipe_id for r in rules}) == 12
    assert len({(r.original, r.substitute) for r in rules}) == 6
    assert canonical_name(" Oil ") != canonical_name("Refined CANOLA oil")
    assert all(r.review == "offline_only" and r.allergens == "unverified" for r in rules)


@pytest.mark.parametrize("change", [
    {"original_parts": 0}, {"units": ["g", "ml"]}, {"review": "verified"},
    {"substitute": "lemon juice"}, {"original": "capsicum"}, {"rule_id": "SUB002"},
])
def test_invalid_rule(change):
    data = offline_catalog().model_dump(mode="json")
    data["rules"][0].update(change)
    with pytest.raises(ValueError):
        Catalog.model_validate_json(json.dumps(data))


def test_catalog_tampering(tmp_path, monkeypatch):
    path = tmp_path / "changed.json"
    path.write_text("{}")
    monkeypatch.setattr("app.substitutions.CATALOG_PATH", path)
    with pytest.raises(ValueError, match="changed"):
        offline_catalog()


def salad():
    return StoredRecipe(internal_id=4, allergen_absence_confirmed=True, recipe=Recipe(
        id="R004", name="Chickpea Salad", servings=2, dietary_classification="vegan",
        source=Source(source_name="Sample Cookbook", source_type="pdf"),
        steps=[Step(step_number=1, instruction="Combine vegetables.")],
        ingredients=[Ingredient(name=n, unit="g", quantity=100, preparation="diced")
                     for n in ("cucumber", "tomato")]))


def stock(*items, servings=None):
    return UserProfile(servings=servings, pantry=[
        PantryItem(name=n, quantity=q, unit=u) for n, q, u in items])


def test_reserve_originals_and_scale_once():
    p = stock(("tomatoes", .22, "kg"), ("cucumbers", 150, "g"), servings=4)
    d, = allocate(salad(), p, offline_catalog(), ("SUB016",))
    assert d.needed == 50 and d.free == 20 and d.reason == "insufficient_stock"


def test_shared_stock_and_bounded_enumeration():
    p = stock(("capsicum", 80, "g"), ("tomato", 50, "g"), ("cucumber", 40, "g"))
    a, b = allocate(salad(), p, offline_catalog(), ("SUB015", "SUB014"))
    assert a.needed == 60 and b.free == 20 and b.reason == "insufficient_stock"
    plans, limited = enumerate_plans(salad(), p, offline_catalog(), 2)
    assert len(plans) == 2 and limited
    assert not enumerate_plans(salad(), p, offline_catalog())[1]


@pytest.mark.parametrize("ids,reason", [
    (("SUB014", "SUB014"), "empty_duplicate_or_excessive"),
    (("SUB014", "SUB016"), "duplicate_target_or_chain"),
    (("SUB015", "SUB016"), "duplicate_target_or_chain"),
    (("SUB999",), "unknown_rule"), (("SUB002",), "wrong_recipe"),
])
def test_illegal_plan(ids, reason):
    assert allocate(salad(), stock(), offline_catalog(), ids)[0].reason == reason


@pytest.mark.parametrize("amount,unit,reason", [
    (None, "g", "unknown_stock"), (100, "ml", "incompatible_stock_unit"),
    (.1, "kg", "allocated"), (99, "g", "insufficient_stock"),
])
def test_confirmed_amounts_only(amount, unit, reason):
    p = stock(("bell pepper", amount, unit))
    assert allocate(salad(), p, offline_catalog(), ("SUB014",))[0].reason == reason


@pytest.mark.parametrize("yield_count", [1, 2, 3, 4])
def test_variation_is_native_immutable_and_scaled_once(yield_count):
    item = salad()
    p = stock(("tomato", yield_count * 50, "g"), ("cucumber", 10, "g"),
              ("capsicum", yield_count * 50 - 10, "g"), servings=yield_count)
    snapshot = item.model_dump(), p.model_dump()
    result = review(item, p, offline_catalog(), ("SUB014",))
    assert not result.before.feasible
    plan, = result.plans
    assert plan.outcome == "eligible" and plan.after.feasible
    assert plan.decisions[0].needed == yield_count * 50 - 10
    assert (item.model_dump(), p.model_dump()) == snapshot


@pytest.mark.parametrize("field,value,check,status", [
    ("allergies", ["soy"], "allergens", "unknown"),
    ("allergies", ["bell pepper"], "allergens", "conflict"),
    ("available_equipment", [], "equipment", "unknown"),
    ("max_cooking_time_mins", 1, "time", "unknown"),
    ("dietary_preference", ["non-vegetarian"], "diet", "conflict"),
])
def test_recheck_constraints(field, value, check, status):
    p = stock(("tomato", 100, "g"), ("capsicum", 100, "g"))
    setattr(p, field, value)
    result = review(salad(), p, offline_catalog(), ("SUB014",))
    plan, = result.plans
    assert plan.outcome == "constraint_blocked" and not plan.after.feasible
    assert any(c.name == check and c.status == status for c in plan.after.checks)


def test_partial_plan_is_not_eligible():
    p = stock(("capsicum", 100, "g"))
    plan, = review(salad(), p, offline_catalog(), ("SUB014",)).plans
    assert plan.outcome == "remaining_shortfalls"
    assert plan.after.remaining[0].shortfall == 100


def test_preparation_and_instructions():
    item = salad()
    p = stock(("tomato", 200, "g"))
    item.recipe.steps.clear()
    assert review(item, p, offline_catalog(), ("SUB016",)).plans[0].outcome == "unsupported_instructions"
    item.recipe.ingredients[0].preparation = "roasted"
    assert allocate(item, p, offline_catalog(), ("SUB016",))[0].reason == "unsupported_preparation"
