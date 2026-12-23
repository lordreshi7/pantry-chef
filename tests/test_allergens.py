import pytest

from app.allergens import check_allergens
from app.matching import recommend
from app.schemas import Equipment, Ingredient, Recipe, Source, StoredRecipe, UserProfile


def profile(**fields):
    return UserProfile(pantry=[{"name": "tomato", "quantity": 1, "unit": "count"}], **fields)


def candidate(ingredient="tomato", declarations=None, confirmed=False, key=1, **fields):
    recipe = Recipe(id="R001", name="Example", source=Source(source_type="pdf", source_name="Book"),
                    ingredients=[Ingredient(name=ingredient, quantity=1, unit="count")],
                    allergens=declarations or [], **fields)
    return StoredRecipe(internal_id=key, recipe=recipe, allergen_absence_confirmed=confirmed)


@pytest.mark.parametrize("food,allergy", [
    ("ghee", "dairy"), ("firm tofu", "soy"), ("eggs", "egg"), ("peanut butter", "peanuts"),
    ("salmon fillets", "fish"), ("wheat flour", "gluten"), ("soy sauce", "wheat")
])
def test_ingredient_evidence_overrides_confirmation(food, allergy):
    dish = candidate(food, confirmed=True)
    assert check_allergens(dish, [allergy]).status == "conflict"
    assert not recommend([dish], profile(allergies=[allergy]))


def test_unknown_partial_and_explicit_allergen_evidence():
    user = profile(allergies=["Milk"])
    assert check_allergens(candidate(declarations=["Milk"]), user.allergies).status == "conflict"
    for dish in (candidate(), candidate(declarations=["Wheat"])):
        assert check_allergens(dish, user.allergies).status == "unknown"
        assert not recommend([dish], user)
    assert recommend([candidate(confirmed=True)], user)
    assert not recommend([candidate(confirmed=True)], profile(allergies=["unmapped"]))


def test_optional_allergen_still_excludes():
    dish = candidate(confirmed=True)
    dish.recipe.ingredients.append(Ingredient(name="cheddar", optional=True))
    assert not recommend([dish], profile(allergies=["milk"]))


def test_diet_conflict_and_missing_classification():
    vegan = profile(dietary_preference=["vegan"])
    for dish in [candidate(), candidate(dietary_classification="vegetarian"),
                 candidate("milk", dietary_classification="vegan")]:
        assert not recommend([dish], vegan)
    assert recommend([candidate(dietary_classification="vegan")],
                     profile(dietary_preference=["vegetarian"]))


def test_equipment_omitted_empty_and_supplied():
    dish = candidate(equipment=[Equipment(name="Wok")])
    assert recommend([dish], profile())
    assert not recommend([dish], profile(available_equipment=[]))
    assert not recommend([dish], profile(available_equipment=[Equipment(name="Pan")]))
    inventory = profile(available_equipment=[Equipment(name=" WOK ")])
    assert recommend([dish], inventory)
    assert not recommend([candidate()], inventory)


def test_time_includes_prep_and_zero_cook_time():
    dish = candidate(prep_time_mins=15, cook_time_mins=0)
    assert recommend([dish], profile(max_cooking_time_mins=15))
    assert not recommend([dish], profile(max_cooking_time_mins=14))
    assert not recommend([candidate()], profile(max_cooking_time_mins=30))


def test_skill_only_breaks_ties():
    ranked = recommend([candidate(difficulty="advanced"), candidate(key=2, difficulty="beginner")],
                       profile(skill_level="beginner"))
    assert [m.internal_id for m in ranked] == [2, 1]
    assert any(c.name == "skill" and c.status == "conflict" and not c.blocks
               for c in ranked[1].constraints)


def test_serialized_inventory_and_unrestricted_diet():
    dish = candidate(equipment=[Equipment(name="Pan")], dietary_classification="vegan")
    for original, expected in [(profile(), True), (profile(available_equipment=[]), False)]:
        restored = UserProfile.model_validate_json(original.model_dump_json())
        assert bool(recommend([dish], restored)) == expected
    assert recommend([dish], profile(dietary_preference=["unrestricted"]))
    assert not recommend([dish], profile(dietary_preference=["non-vegetarian"]))
