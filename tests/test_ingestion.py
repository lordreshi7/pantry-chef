
from unittest.mock import patch

from app.schemas import Recipe, Source
from scripts.ingest_cookbook import ingest_cookbook


def make_recipe(recipe_id: str) -> Recipe:
    return Recipe(
        id=recipe_id,
        name=f"Test Recipe {recipe_id}",
        source=Source(
            source_name="Sample Cookbook.pdf",
            source_type="pdf",
            page_number=[1]
        )
    )


def test_skip_existing(tmp_path):

    existing = make_recipe("R001")

    blocks = [
        {
            "recipe_id": "R001",
            "page_numbers": [1],
            "text": "Recipe R001"
        },
        {
            "recipe_id": "R002",
            "page_numbers": [2],
            "text": "Recipe R002"
        }
    ]

    with (
        patch(
            "scripts.ingest_cookbook.extract_pdf_text",
            return_value=[{"page_number": 1, "text": "mock"}]
        ),
        patch(
            "scripts.ingest_cookbook.segment_recipes",
            return_value=blocks
        ),
        patch(
            "scripts.ingest_cookbook.load_recipes",
            return_value=[existing]
        ),
        patch(
            "scripts.ingest_cookbook.save_recipes"
        ) as mock_save,
        patch(
            "scripts.ingest_cookbook.get_gemini_client"
        ),
        patch(
            "scripts.ingest_cookbook.extract_recipe",
            return_value=make_recipe("R002")
        ) as mock_extract
    ):

        ingest_cookbook(
            cookbook_path=tmp_path / "Sample Cookbook.pdf",
            skip_existing=True
        )

        assert mock_extract.call_count == 1
        assert mock_save.call_count == 1

        saved_recipes = mock_save.call_args.args[0]

        assert len(saved_recipes) == 2
        assert {r.id for r in saved_recipes} == {
            "R001",
            "R002"
        }
        

def test_partial_extraction_failure(tmp_path):
    blocks = [
        {
            "recipe_id": f"R{i:03d}",
            "page_numbers": [i],
            "text": f"Recipe R{i:03d}"
        }
        for i in range(1, 4)
    ]

    def fake_extract(recipe_block, source_name, client):
        recipe_id = recipe_block["recipe_id"]

        if recipe_id == "R002":
            raise RuntimeError("Simulated Gemini failure")

        return make_recipe(recipe_id)

    with (
        patch(
            "scripts.ingest_cookbook.extract_pdf_text",
            return_value=[]
        ),
        patch(
            "scripts.ingest_cookbook.segment_recipes",
            return_value=blocks
        ),
        patch(
            "scripts.ingest_cookbook.load_recipes",
            return_value=[]
        ),
        patch(
            "scripts.ingest_cookbook.save_recipes"
        ) as mock_save,
        patch(
            "scripts.ingest_cookbook.get_gemini_client"
        ),
        patch(
            "scripts.ingest_cookbook.extract_recipe",
            side_effect=fake_extract
        ) as mock_extract
    ):
        ingest_cookbook(
            cookbook_path=tmp_path / "Sample Cookbook.pdf"
        )

        assert mock_extract.call_count == 3
        assert mock_save.call_count == 2

        saved_recipes = mock_save.call_args.args[0]

        assert {r.id for r in saved_recipes} == {
            "R001", "R003"
        }


def test_duplicate_prevention(tmp_path):
    existing = make_recipe("R001")
    existing.name = "Old Recipe Name"

    updated = make_recipe("R001")
    updated.name = "Updated Recipe Name"

    blocks = [
        {
            "recipe_id": "R001",
            "page_numbers": [1],
            "text": "Updated recipe text"
        }
    ]

    with (
        patch(
            "scripts.ingest_cookbook.extract_pdf_text",
            return_value=[]
        ),
        patch(
            "scripts.ingest_cookbook.segment_recipes",
            return_value=blocks
        ),
        patch(
            "scripts.ingest_cookbook.load_recipes",
            return_value=[existing]
        ),
        patch(
            "scripts.ingest_cookbook.save_recipes"
        ) as mock_save,
        patch(
            "scripts.ingest_cookbook.get_gemini_client"
        ),
        patch(
            "scripts.ingest_cookbook.extract_recipe",
            return_value=updated
        ) as mock_extract
    ):
        ingest_cookbook(
            cookbook_path=tmp_path / "Sample Cookbook.pdf",
            skip_existing=False
        )

        mock_extract.assert_called_once()
        mock_save.assert_called_once()

        saved_recipes = mock_save.call_args.args[0]

        assert len(saved_recipes) == 1
        assert saved_recipes[0].name == "Updated Recipe Name"


def test_preserve_existing_recipes(tmp_path):
    existing = Recipe(
        id="R001",
        name="Existing Recipe",
        source=Source(
            source_name="Other Cookbook.pdf",
            source_type="pdf",
            page_number=[1]
        )
    )

    blocks = [
        {
            "recipe_id": "R001",
            "page_numbers": [1],
            "text": "New cookbook recipe"
        }
    ]

    with (
        patch(
            "scripts.ingest_cookbook.extract_pdf_text",
            return_value=[]
        ),
        patch(
            "scripts.ingest_cookbook.segment_recipes",
            return_value=blocks
        ),
        patch(
            "scripts.ingest_cookbook.load_recipes",
            return_value=[existing]
        ),
        patch(
            "scripts.ingest_cookbook.save_recipes"
        ) as mock_save,
        patch(
            "scripts.ingest_cookbook.get_gemini_client"
        ),
        patch(
            "scripts.ingest_cookbook.extract_recipe",
            return_value=make_recipe("R001")
        )
    ):
        ingest_cookbook(
            cookbook_path=tmp_path / "Sample Cookbook.pdf"
        )

        saved_recipes = mock_save.call_args.args[0]

        assert len(saved_recipes) == 2

        assert {
            r.source.source_name for r in saved_recipes
        } == {
            "Other Cookbook.pdf",
            "Sample Cookbook.pdf"
        }
