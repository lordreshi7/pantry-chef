import json

import pytest

from app import schemas
from app.recipe_mapper import RecipeMapper, source_identity, to_pydantic
from app.storage import RECIPE_FILE, load_recipes


#========================
#Existing recipe contract
#========================

def test_all_stored_recipes_round_trip() -> None:
    recipes = load_recipes()
    originals = json.loads(RECIPE_FILE.read_text(encoding="utf-8"))
    mapper = RecipeMapper()
    rows = [mapper.to_orm(recipe) for recipe in recipes]
    assert [to_pydantic(row).model_dump(mode="json") for row in rows] == originals

    by_key = {(row.source.source_name, row.external_recipe_id): row for row in rows}
    sample = by_key["Sample Cookbook.pdf", "R001"]
    dal = by_key["Sample Cookbook.pdf", "R002"]
    assert sample.source is dal.source
    assert sample.allergen_status == "unknown"
    assert dal.allergen_status == "declared"


def test_external_ids_are_scoped_to_source() -> None:
    mapper = RecipeMapper()
    rows = {
        recipe.source.source_name: mapper.to_orm(recipe)
        for recipe in load_recipes() if recipe.id == "R001"
    }
    demo = rows["Demo Cookbook"]
    sample = rows["Sample Cookbook.pdf"]
    assert demo.external_recipe_id == sample.external_recipe_id == "R001"
    assert demo.source.identity != sample.source.identity
    assert demo.id is None
    demo.id = 123
    assert to_pydantic(demo).id == "R001"


def test_missing_and_optional_values() -> None:
    recipe = schemas.Recipe(
        id="R005", name="Soup",
        source=schemas.Source(source_name="Demo", source_type="pdf"),
        ingredients=[
            schemas.Ingredient(name="Water"),
            schemas.Ingredient(name="Oil", quantity=0.0, unit="", optional=True)
        ],
        steps=[schemas.Step(step_number=1, instruction="Mix")],
        equipment=[schemas.Equipment(name="Pot")]
    )
    row = RecipeMapper().to_orm(recipe)
    assert row.ingredients[0].quantity is None
    assert row.ingredients[0].optional is False
    assert row.ingredients[1].optional is True
    assert row.steps[0].duration_mins is None
    assert to_pydantic(row) == recipe


#========================
#Provenance and ordering
#========================

def test_order_and_raw_values_survive_shared_lookups() -> None:
    recipe = schemas.Recipe(
        id="R009", name="Tea",
        source=schemas.Source(
            source_name="Book", source_type="pdf",
            source_url="https://example.org/book.pdf", page_number=[9, 2, 9]
        ),
        ingredients=[
            schemas.Ingredient(name=" Tea ", quantity=0.125, unit="tsp", preparation="dry"),
            schemas.Ingredient(name="tea", optional=True, size="fine")
        ],
        steps=[
            schemas.Step(step_number=7, instruction="Heat", duration_mins=0),
            schemas.Step(step_number=2, instruction="Pour"),
            schemas.Step(step_number=2, instruction="Serve")
        ],
        equipment=[
            schemas.Equipment(name="Pot", material="steel"),
            schemas.Equipment(name="POT", size_abs="2 L")
        ],
        allergens=["Milk", "Soy", "milk"]
    )
    row = RecipeMapper().to_orm(recipe)
    assert row.ingredients[0].ingredient is row.ingredients[1].ingredient
    assert row.equipment[0].equipment is row.equipment[1].equipment
    assert row.allergens[0].allergen is row.allergens[2].allergen
    for lines in (row.ingredients, row.steps, row.pages, row.equipment, row.allergens):
        assert [line.position for line in lines] == list(range(len(lines)))
        lines.reverse()
    assert to_pydantic(row) == recipe


def test_source_identity_uses_type_and_locator_without_pages() -> None:
    source = schemas.Source(
        source_type="youtube", source_name="Demo", source_url="https://youtu.be/abcdefghijk"
    )
    key = source_identity(source)
    source.page_number = [2]
    assert source_identity(source) == key
    source.source_type = "pdf"
    assert source_identity(source) != key
    source.source_type = "youtube"
    source.source_url = "https://youtu.be/abcdefghijX"
    assert source_identity(source) != key


def test_conflicting_provenance_is_rejected() -> None:
    mapper = RecipeMapper()
    recipe = schemas.Recipe(
        id="R001", name="Soup",
        source=schemas.Source(source_name="Demo", source_type="pdf")
    )
    recipe.source.source_url = "https://example.org/book.pdf"
    mapper.to_orm(recipe)
    recipe.source.source_name = "Different title"
    with pytest.raises(ValueError, match="Conflicting metadata"):
        mapper.to_orm(recipe)


#========================
#Allergen evidence
#========================

def test_confirmation_requires_explicit_metadata() -> None:
    recipe = schemas.Recipe(
        id="R001", name="Soup",
        source=schemas.Source(source_name="Demo", source_type="pdf")
    )
    assert not recipe.allergens
    assert RecipeMapper().to_orm(recipe).allergen_status == "unknown"
    row = RecipeMapper().to_orm(recipe, allergen_absence_confirmed=True)
    assert row.allergen_status == "confirmed_absent"
    #Legacy JSON cannot carry confirmation. Reimport must fail closed.
    assert RecipeMapper().to_orm(to_pydantic(row)).allergen_status == "unknown"


def test_declared_allergens_cannot_be_confirmed_absent() -> None:
    recipe = schemas.Recipe(
        id="R002", name="Tea", allergens=["Milk"],
        source=schemas.Source(source_name="Demo", source_type="pdf")
    )
    with pytest.raises(ValueError, match="Declared allergens"):
        RecipeMapper().to_orm(recipe, allergen_absence_confirmed=True)
    row = RecipeMapper().to_orm(recipe)
    row.allergen_absence_confirmed = True
    assert row.allergen_status == "declared"
