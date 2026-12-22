"""Import the reviewed JSON snapshot. Default to read-only planning."""

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.import_database import import_sessions
from app.pdf_parser import extract_pdf_text, segment_recipes
from app.recipe_repository import RecipeConflict, RecipeRepository
from app.schemas import Recipe
from app.source_identity import pdf_fingerprint, source_identity
from app.storage import RECIPE_FILE, load_recipes


#========================
#Explicit reconciliation manifest
#========================

COOKBOOK = RECIPE_FILE.parent / "cookbooks" / "Sample Cookbook.pdf"
SAMPLE = "Sample Cookbook.pdf"
DIGEST = "8f17c6b730b3a652ddb02484af37f4ed4437df3688f0780b0040afe2007c7f84"
EXPECTED = {("Demo Cookbook", "R001"), (SAMPLE, "R001"), (SAMPLE, "R002")}


@dataclass
class Summary:
    dry_run: bool
    new: int
    unchanged: int
    reconciled: bool
    ids: dict[str, int]


def validated_snapshot(path: Path = RECIPE_FILE, pdf: Path = COOKBOOK) -> list[Recipe]:
    """Only this edition and these three records were reviewed for automatic import."""
    records = load_recipes(path)
    if len(records) != len(EXPECTED) or {(r.source.source_name, r.id) for r in records} != EXPECTED:
        raise RecipeConflict("Unexpected or duplicate JSON records")
    if pdf_fingerprint(pdf) != DIGEST:
        raise RecipeConflict("Unreviewed cookbook edition")
    blocks = segment_recipes(extract_pdf_text(pdf))
    for recipe in records:
        source = recipe.source
        if source.source_type != "pdf" or source.source_url is not None:
            raise RecipeConflict("Unexpected legacy provenance")
        if source.source_name == SAMPLE:
            matches = [b for b in blocks if b["recipe_id"] == recipe.id]
            if (len(matches) != 1 or matches[0]["page_numbers"] != source.page_number
                    or recipe.name not in matches[0]["text"].splitlines()):
                raise RecipeConflict("Recipe does not match the reviewed PDF")
    return records


def migrate(factory: sessionmaker, *, dry_run: bool = True,
            path: Path = RECIPE_FILE, pdf: Path = COOKBOOK) -> Summary:
    """Move an exact legacy source in place. Abort on divergent data or split identity."""
    records = validated_snapshot(path, pdf)
    sample = [r for r in records if r.source.source_name == SAMPLE]
    legacy = source_identity(sample[0].source)
    result = Summary(dry_run, 0, 0, False, {})
    with factory.begin() as session:
        repo = RecipeRepository(session)
        old = repo.find_source(legacy)
        if old is not None:
            if repo.find_source(DIGEST) is not None or set(repo.source_ids(legacy)) != {r.id for r in sample}:
                raise RecipeConflict("Ambiguous source reconciliation")
            if any(repo.get_by_source(legacy, r.id) != r for r in sample):
                raise RecipeConflict("Legacy contents differ from JSON")
            result.reconciled = True
            if not dry_run:
                old.identity = DIGEST
                session.flush()

        for recipe in records:
            is_sample = recipe.source.source_name == SAMPLE
            digest = DIGEST if is_sample else None
            key = source_identity(recipe.source, pdf_digest=digest)
            if is_sample and old is not None and dry_run:
                key = legacy
            stored = repo.get_stored_by_source(key, recipe.id)
            label = f"{recipe.source.source_name}/{recipe.id}"
            if stored is not None:
                if stored.recipe != recipe:
                    raise RecipeConflict("Existing recipe differs. Manual review required")
                result.ids[label] = stored.internal_id
                result.unchanged += 1
            else:
                result.new += 1
                if not dry_run:
                    result.ids[label] = RecipeRepository(session, pdf_digest=digest).insert(recipe)

        if not dry_run:
            session.expire_all()
            for recipe in records:
                label = f"{recipe.source.source_name}/{recipe.id}"
                if repo.get_by_id(result.ids[label]) != recipe:
                    raise RecipeConflict("Read-back mismatch")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, choices=["pc1cverify", "pantry_chef"])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        result = migrate(import_sessions(args.target), dry_run=not args.apply)
    except Exception as error:
        print(f"Migration failed ({type(error).__name__}). Check target before retrying.")
        return 1
    print(json.dumps({"target": args.target, **asdict(result)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
