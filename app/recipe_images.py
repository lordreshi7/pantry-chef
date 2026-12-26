"""Read only the reviewed, source-scoped illustration bundle."""
from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1] / "assets" / "recipes"
MANIFEST_HASH = "aa440b126deb2786a3529b9b5468be84bd6ca8da53f5bf885ca7343631cbac99"
NEUTRAL = "images/placeholder.webp"
NEUTRAL_HASH = "6723fb3966c7144bbdcf5c9ae2e40eee6a57f711346ed755bbcc7359a8feb92d"


def _read(name: str, digest: str) -> bytes | None:
    path = ROOT / name
    if any(p.is_symlink() or p.is_junction() for p in (ROOT.parent, ROOT, path.parent, path)):
        return None
    if not path.is_file() or path.stat().st_size > 1_000_000:
        return None
    blob = path.read_bytes()
    return blob if sha256(blob).hexdigest() == digest else None


def _recipe(source: str, external_id: str) -> bytes | None:
    #Pin the reviewed manifest so changing a path and its digest together cannot remap an image.
    raw = _read("manifest.json", MANIFEST_HASH)
    if not raw:
        return None
    manifest = json.loads(raw)
    if (manifest["schema_version"] != 1 or manifest["source_sha256"] != source
            or not re.fullmatch(r"R[0-9]{3}", external_id)):
        return None
    entries = [r for r in manifest["recipes"] if r["external_recipe_id"] == external_id]
    if len(entries) != 1:
        return None
    item = entries[0]
    if (item["status"] != "illustrative_asset" or item["source_sha256"] != source
            or item["illustrative"] is not True or (item["width"], item["height"]) != (800, 600)
            or not re.fullmatch(f"images/{external_id.lower()}-[a-z0-9-]+[.]webp", item["image"])):
        return None
    data = _read(item["image"], item["sha256"])
    return data if data and len(data) == item["size_bytes"] else None


def illustration(source: str, external_id: str) -> tuple[bytes | None, bool]:
    """Return verified image bytes and whether this is a recipe-specific illustration."""
    try:
        data = _recipe(source, external_id)
        if data:
            return data, True
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        return _read(NEUTRAL, NEUTRAL_HASH), False
    except OSError:
        return None, False
