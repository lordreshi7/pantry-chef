
from pathlib import Path

from app.pdf_parser import (
    extract_pdf_text,
    segment_recipes
)

from app.extractor import (
    get_gemini_client,
    extract_recipe
)


def main():

    # Locate the cookbook
    cookbook_path = Path(
        "data/cookbooks/Sample Cookbook.pdf"
    )

    # Extract PDF text
    pages = extract_pdf_text(cookbook_path)

    # Segment individual recipes
    recipe_blocks = segment_recipes(pages)

    print(f"Total recipes: {len(recipe_blocks)}")

    # Select the first recipe only
    first_recipe = recipe_blocks[0]

    print(
        f"\nExtracting recipe ID: "
        f"{first_recipe['recipe_id']}"
    )

    print("\nOriginal recipe text:")
    print("-" * 60)
    print(first_recipe["text"])

    # Initialize Gemini
    client = get_gemini_client()

    # Extract structured recipe
    recipe = extract_recipe(
        recipe_block=first_recipe,
        source_name=cookbook_path.name,
        client=client
    )

    # Display final validated Recipe
    print("\nStructured recipe:")
    print("-" * 60)

    print(
        recipe.model_dump_json(indent=4)
    )


if __name__ == "__main__":
    main()
