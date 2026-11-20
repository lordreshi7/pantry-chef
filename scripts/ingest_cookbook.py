import argparse
from pathlib import Path
from time import perf_counter

from app.pdf_parser import extract_pdf_text, segment_recipes
from app.extractor import get_gemini_client, extract_recipe
from app.storage import load_recipes, save_recipes


PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_COOKBOOK = (
    PROJECT_ROOT / "data" / "cookbooks" / "Sample Cookbook.pdf"
)


def ingest_cookbook(cookbook_path: Path, limit: int | None = None, skip_existing: bool = False) -> None:

    #Step 1: Extract PDF text
    pages = extract_pdf_text(cookbook_path)

    #Step 2: Segment into recipes
    recipe_blocks = segment_recipes(pages)

    if limit is not None:
        recipe_blocks = recipe_blocks[:limit]


    print(f"Found {len(recipe_blocks)} recipes to process.")

    #Step 3: Load previously stored recipes
    stored_recipes = load_recipes()

    #Index existing recipes by source + recipe ID
    recipe_index = {
        (recipe.source.source_name, recipe.id): recipe
        for recipe in stored_recipes
    }

    #Step 4: Initialize Gemini once
    client = get_gemini_client()

    success_count = 0
    failure_count = 0

    #Step 5: Process recipes independently
    for block in recipe_blocks:

        recipe_id = block["recipe_id"]

        key = (cookbook_path.name, recipe_id)
        
        if skip_existing and key in recipe_index:
            print(f"Skipping {recipe_id}: already stored.")
            continue
        
        print(f"\nProcessing {recipe_id}...")

        start_time = perf_counter()

        try:
            recipe = extract_recipe(
                recipe_block=block,
                source_name=cookbook_path.name,
                client=client
            )

            #Update or insert by source + recipe ID
            key = (recipe.source.source_name, recipe.id)
            recipe_index[key] = recipe

            #Save after each successful extraction
            save_recipes(list(recipe_index.values()))

            elapsed = perf_counter() - start_time

            print(
                f"Saved {recipe_id} "
                f"({elapsed:.2f} seconds)"
            )

            success_count += 1

        except Exception as error:

            failure_count += 1

            print(
                f"Failed {recipe_id}: "
                f"{type(error).__name__}: {error}"
            )

    print("\nIngestion complete.")
    print(f"Successful: {success_count}")
    print(f"Failed: {failure_count}")
    print(f"Total stored recipes: {len(recipe_index)}")


def main():

    parser = argparse.ArgumentParser(
        description="Extract and store recipes from a PDF cookbook."
    )

    parser.add_argument(
        "--pdf",
        type=Path,
        default=DEFAULT_COOKBOOK
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None
    )

    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip recipes already stored for this cookbook."
    )

    args = parser.parse_args()

    ingest_cookbook(
        cookbook_path=args.pdf,
        limit=args.limit,
        skip_existing=args.skip_existing
    )


if __name__ == "__main__":
    main()
