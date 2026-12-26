"""Export the public sample only, from the guarded read-only repository."""
from hashlib import sha256
import json
from pathlib import Path

from app.tools import readonly_repository
from scripts.migrate_json_to_mysql import DIGEST


def main():
    root = Path(__file__).resolve().parents[1]
    if sha256((root/"data/cookbooks/Sample Cookbook.pdf").read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Unknown source")
    with readonly_repository() as repo:
        rows = repo.list_stored_recipes(identity=DIGEST)
    if len(rows) != 20 or {r.recipe.id for r in rows} != {f"R{n:03}" for n in range(1, 21)} or any(
            r.recipe.source.source_name != "Sample Cookbook.pdf" or r.recipe.source.source_url
            or r.allergen_absence_confirmed for r in rows):
        raise ValueError("Unexpected cookbook")
    payload = dict(source_sha256=DIGEST, recipes=[r.model_dump(mode="json") for r in rows])
    data = (json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode()
    path = root/"data/demo.json"
    with path.open("xb") as file:
        file.write(data)
    print(sha256(data).hexdigest())


if __name__ == "__main__":
    main()
