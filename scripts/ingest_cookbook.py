"""Extract a cookbook into MySQL. Use --dry-run for a no-API preview."""

import argparse
from dataclasses import asdict, dataclass, field
import json
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.extractor import extract_recipe, get_gemini_client
from app.import_database import import_sessions
from app.pdf_parser import extract_pdf_text, segment_recipes
from app.recipe_repository import RecipeConflict, RecipeRepository
from app.schemas import Source
from app.source_identity import pdf_fingerprint, source_identity


DEFAULT_COOKBOOK = Path(__file__).resolve().parents[1] / "data/cookbooks/Sample Cookbook.pdf"


@dataclass
class Run:
    discovered: int
    selected: int
    already_stored: int
    planned_calls: int
    skipped: int
    persisted: int = 0
    extraction_errors: int = 0
    persistence_errors: int = 0
    stored_ids: dict[str, int] = field(default_factory=dict)
    metrics: list[dict] = field(default_factory=list)


#========================
#Plan before constructing any client
#========================

def ingest_cookbook(
    cookbook_path: Path, limit: int | None = None, skip_existing: bool = False, *,
    factory: sessionmaker | None = None, dry_run: bool = False,
    max_calls: int | None = None
) -> Run:
    """Commit each successful recipe separately. Do not hold a session across extraction."""
    if limit is not None and limit < 0:
        raise ValueError("Limit must be nonnegative")
    digest = pdf_fingerprint(cookbook_path)
    blocks = segment_recipes(extract_pdf_text(cookbook_path))
    if digest != pdf_fingerprint(cookbook_path):
        raise RecipeConflict("PDF changed while parsing")
    if len({b["recipe_id"] for b in blocks}) != len(blocks):
        raise RecipeConflict("Duplicate recipe IDs in PDF")
    factory = factory or import_sessions("pantry_chef")
    with factory() as session:
        repo = RecipeRepository(session)
        source = repo.find_source(digest)
        name = source.source_name if source else cookbook_path.name
        legacy = Source(source_name=name, source_type="pdf")
        if repo.find_source(source_identity(legacy)) is not None:
            raise RecipeConflict("Reconcile the legacy source before ingestion")
        if source and (source.source_type != "pdf" or source.source_url is not None):
            raise RecipeConflict("Conflicting source metadata")
        existing = repo.source_ids(digest)
    selected = blocks[:limit]
    pending = [b for b in selected if not skip_existing or b["recipe_id"] not in existing]
    run = Run(len(blocks), len(selected), len(existing), len(pending), len(selected) - len(pending))
    run.stored_ids = existing
    print(json.dumps({"discovered": run.discovered, "selected": run.selected,
                      "already_stored": len(existing), "expected_calls": len(pending)}))
    if dry_run or not pending:
        return run
    if max_calls is not None and len(pending) > max_calls:
        raise ValueError("Plan exceeds the approved call budget")

    try:
        client = get_gemini_client(single_attempt=True) if max_calls is not None else get_gemini_client()
    except Exception as error:
        run.extraction_errors = len(pending)
        run.metrics.append({"calls": 0, "client_error": type(error).__name__})
        return run
    try:
        for block in pending:
            recipe_id = block["recipe_id"]
            metrics = {"id": recipe_id, "calls": 0}
            run.metrics.append(metrics)
            try:
                recipe = extract_recipe(block, name, client, metrics=metrics)
                if (recipe.id != recipe_id or recipe.source.source_name != name
                        or recipe.source.source_type != "pdf" or recipe.source.source_url is not None
                        or recipe.source.page_number != block["page_numbers"]):
                    raise ValueError("Extraction identity mismatch")
            except Exception as error:
                run.extraction_errors += 1
                metrics["extraction_error"] = type(error).__name__
                if isinstance(getattr(error, "code", None), int):
                    metrics["status"] = error.code
                continue

            try:
                with factory.begin() as session:
                    repo = RecipeRepository(session, pdf_digest=digest)
                    if skip_existing:
                        repo.insert(recipe)
                    else:
                        repo.upsert(recipe)
                run.persisted += 1
                metrics["persisted"] = True
            except Exception as error:
                run.persistence_errors += 1
                metrics["persistence_error"] = type(error).__name__
    finally:
        client.close()
    with factory() as session:
        run.stored_ids = RecipeRepository(session).source_ids(digest)
    return run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, default=DEFAULT_COOKBOOK)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-calls", type=int)
    args = parser.parse_args()
    try:
        run = ingest_cookbook(args.pdf, args.limit, args.skip_existing,
                              dry_run=args.dry_run, max_calls=args.max_calls)
    except Exception as error:
        print(f"Ingestion stopped ({type(error).__name__}). Verify stored IDs before retrying.")
        return 1
    print(json.dumps({"dry_run": args.dry_run, "total_stored": len(run.stored_ids),
                      "calls": sum(m["calls"] for m in run.metrics), **asdict(run)}))
    return int(bool(run.extraction_errors or run.persistence_errors))


if __name__ == "__main__":
    raise SystemExit(main())
