import pytest
from pydantic import ValidationError

from app.matching import Weights, recommend
from app.schemas import Ingredient, PantryItem, Recipe, Source, StoredRecipe, UserProfile
from evaluation.evaluate import ranking_metrics


def dish(*ingredients, key=5, servings=2, **fields):
    return StoredRecipe(internal_id=key, allergen_absence_confirmed=False, recipe=Recipe(
        id="R001", name="Demo dish", source=Source(source_name="Example", source_type="pdf"),
        servings=servings, ingredients=list(ingredients), **fields
    ))


def item(name="salt", qty=10, unit="g", optional=False):
    return Ingredient(name=name, quantity=qty, unit=unit, optional=optional)


def profile(*lines, servings=None):
    return UserProfile(pantry=[PantryItem(name=n, quantity=q, unit=u) for n, q, u in lines],
                       servings=servings)


def test_compatible_duplicates_and_optional_do_not_mutate_inputs():
    recipe = dish(item("egg", 1, "count"), item("eggs", 2, "pieces"),
                  item("salt", optional=True))
    user = profile(("eggs", 1, "count"), ("Egg", 2, "pieces"))
    before = recipe.model_dump(), user.model_dump()
    match, = recommend([recipe], user)
    assert match.fully_feasible and match.feasibility == 1
    assert len(match.ingredients) == 1
    assert match.ingredients[0].required == 3
    assert len(match.ingredients[0].requirements) == 2
    match.stored.recipe.ingredients.clear()
    match.ingredients[0].pantry[0].quantity = 10
    assert before == (recipe.model_dump(), user.model_dump())


def test_repeated_requirements_do_not_reuse_stock():
    recipe = dish(item(), item(qty=0.01, unit="kg"), item("butter"))
    match, = recommend([recipe], profile(("salt", 10, "g")))
    assert match.ingredient_availability == 0.5
    assert match.quantity_coverage == 0.25
    assert match.feasibility == pytest.approx(0.35)
    assert match.insufficient[0].shortfall == 10
    assert match.missing[0].shortfall == 10 and match.missing[0].unit == "g"
    assert not match.fully_feasible


def test_serving_adjustment_scales_before_comparison():
    recipe = dish(item())
    match, = recommend([recipe], profile(("salt", 15, "g"), servings=4))
    assert match.insufficient[0].shortfall == 5
    assert match.quantity_coverage == 0.75
    assert recommend([recipe], profile(("salt", 5, "g"), servings=1))[0].fully_feasible


@pytest.mark.parametrize("recipe,user", [
    (dish(item(), servings=None), profile(("salt", 10, "g"), servings=2)),
    (dish(item(qty=None)), profile(("salt", 10, "g"))),
    (dish(item(qty=-1)), profile(("salt", 10, "g"))),
    (dish(item()), profile(("salt", None, "g"))),
    (dish(item()), profile(("salt", 10, None))),
    (dish(item()), profile(("salt", 10, "ml"))),
    (dish(item()), profile(("salt", 1, "g"), ("salt", None, "g"))),
    (dish(item(unit="pinch")), profile(("salt", 1, "pinch")))
])
def test_uncertainty_is_not_sufficiency(recipe, user):
    match, = recommend([recipe], user)
    assert not match.fully_feasible and match.unknown[0].shortfall is None
    assert match.unknown[0].explanation and match.quantity_coverage == 0
    assert match.feasibility == 0.4


def test_empty_pantry_and_empty_recipes():
    assert recommend([], profile()) == []
    assert recommend([dish(), dish(item(optional=True))], profile()) == []
    assert recommend([dish(item())], profile()) == []
    assert recommend([dish(item())], profile(("pepper", 1, "g"))) == []


def test_mixed_dimensions_have_separate_budgets():
    recipe = dish(item("tomato", 80), item("tomatoes", 2, "pieces"))
    match, = recommend([recipe], profile(("tomato", 90, "g")))
    assert match.quantity_coverage == 0.5
    assert "Incompatible" in match.unknown[0].explanation


def test_custom_weights_and_stable_order():
    recipes = [dish(item(), key=12), dish(item(), key=8), dish(item(qty=1), key=14)]
    user = profile(("salt", 1, "g"))
    for order in [recipes, reversed(recipes)]:
        result = recommend(order, user, Weights(availability=1, quantity=0))
        assert [m.internal_id for m in result] == [14, 8, 12]
        assert [m.fully_feasible for m in result] == [True, False, False]
    with pytest.raises(ValidationError):
        Weights(availability=0.6, quantity=0.6)


def test_metric_denominators_and_graded_relevance():
    assert ranking_metrics([], {}) == {"precision_at_3": 0, "recall_at_5": None, "ndcg_at_5": None}
    metrics = ranking_metrics(["b", "a"], {"a": 3, "b": 1})
    assert metrics["precision_at_3"] == pytest.approx(2/3)
    assert metrics["recall_at_5"] == 1 and 0 < metrics["ndcg_at_5"] < 1


def test_recommendations_require_selected_source(sessions):
    from app.matching import recommend_from_source
    from app.recipe_repository import RecipeRepository

    with sessions.begin() as session:
        recipe = dish(item()).recipe
        repo = RecipeRepository(session, pdf_digest="a" * 64)
        wanted = repo.insert(recipe)
        RecipeRepository(session, pdf_digest="b" * 64).insert(recipe)
        assert len(repo.list_stored_recipes()) == 2
        result, = recommend_from_source(repo, "a" * 64, profile(("salt", 10, "g")))
        assert result.internal_id == wanted
        with pytest.raises(ValueError):
            recommend_from_source(repo, "", profile())
