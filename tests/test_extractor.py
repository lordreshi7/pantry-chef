import json
from unittest.mock import MagicMock
import pytest
from app.extractor import extract_recipe
from app.schemas import RecipeExtraction
from pydantic import ValidationError

#Creating a MagicMock client workflow to test function calls
def make_mock_client(recipe_data: dict):
    '''
    Creates a mock test flow, just to check functionality. It doesn't check for accurate values, rather it checks for correct functions being called accurately. 
    '''
    client = MagicMock()
    response = MagicMock()
    response.text = json.dumps(recipe_data)
    response.usage_metadata = None
    client.models.generate_content.return_value = response
    return client

#Test the MagicMock recipe extraction pipeline
def test_extract_recipe_success():

    recipe_data = {
        "name": "Vegetable Pulao",
        "cuisine": "Indian",
        "servings": 2,
        "ingredients": [
            {
                "name": "basmati rice",
                "quantity": 200,
                "unit": "g",
                "optional": False,
                "preparation": "rinsed",
                "size": None
            }
        ],
        "steps": [
            {
                "step_number": 1,
                "instruction": "Rinse the rice.",
                "duration_mins": None
            }
        ],
        "equipment": [],
        "allergens": []
    }

    recipe_block = {
        "recipe_id": "R001",
        "page_numbers": [1],
        "text": "Vegetable Pulao\n200 g basmati rice"
    }

    client = make_mock_client(recipe_data)

    recipe = extract_recipe(
        recipe_block=recipe_block,
        source_name="Sample Cookbook.pdf",
        client=client
    )

    assert recipe.id == "R001"
    assert recipe.name == "Vegetable Pulao"
    assert recipe.cuisine == "Indian"
    assert recipe.servings == 2

    assert len(recipe.ingredients) == 1
    assert recipe.ingredients[0].name == "basmati rice"
    assert recipe.ingredients[0].quantity == 200.0

    assert recipe.source.source_name == "Sample Cookbook.pdf"
    assert recipe.source.source_type == "pdf"
    assert recipe.source.page_number == [1]

    client.models.generate_content.assert_called_once()

#Test Gemini response
def test_extract_recipe_empty_response():

    client = MagicMock()

    client.models.generate_content.return_value.text = ""
    client.models.generate_content.return_value.usage_metadata = None

    recipe_block = {
        "recipe_id": "R001",
        "page_numbers": [1],
        "text": "Vegetable Pulao"
    }

    with pytest.raises(
        ValueError,
        match="Gemini returned an empty response"
    ):
        extract_recipe(
            recipe_block=recipe_block,
            source_name="Sample Cookbook.pdf",
            client=client
        )

#Testing invlaid structure output
def test_extract_recipe_invalid_json():

    client = MagicMock()

    client.models.generate_content.return_value.text = (
        '{"name": "Vegetable Pulao", "unexpected_field": "test"}'
    )

    client.models.generate_content.return_value.usage_metadata = None

    recipe_block = {
        "recipe_id": "R001",
        "page_numbers": [1],
        "text": "Vegetable Pulao"
    }

    with pytest.raises(ValidationError):
        extract_recipe(
            recipe_block=recipe_block,
            source_name="Sample Cookbook.pdf",
            client=client
        )
