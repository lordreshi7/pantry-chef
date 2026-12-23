"""Build or refresh the reviewed cookbook. Run as python -m scripts.index_recipes."""

import json
from time import perf_counter

from sqlalchemy import text

from app.import_database import import_sessions
from app.recipe_repository import RecipeRepository
from app.vector_store import ROOT, open_index
from scripts.migrate_json_to_mysql import DIGEST


def main():
    with import_sessions("pantry_chef")() as session:
        session.execute(text("START TRANSACTION READ ONLY"))
        rows = RecipeRepository(session).list_stored_recipes(identity=DIGEST)
    if not rows:
        raise ValueError("No source records found")
    start = perf_counter()
    store = open_index(DIGEST, create=True)
    report = store.sync(rows)
    elapsed = perf_counter() - start
    repeat = store.sync(rows)
    size = sum(p.stat().st_size for p in ROOT.rglob("*") if p.is_file())
    print(json.dumps(dict(first=report, repeat=repeat, records=store.collection.count(),
                          seconds=elapsed, directory_bytes=size, config=store.config), indent=2))


if __name__ == "__main__":
    main()
