"""Public cookbook projection and process-wide demo spending controls."""
from collections import deque
from contextlib import contextmanager
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
from threading import Lock
from time import monotonic

from app import config
from app.schemas import StoredRecipe

DIGEST = "8f17c6b730b3a652ddb02484af37f4ed4437df3688f0780b0040afe2007c7f84"
SNAPSHOT = Path(__file__).resolve().parents[1] / "data/demo.json"
CHECKSUM = "93e15406490954c9436b18a2c13011952c543322026bb66bb32917619a087e32"


def cloud():
    return os.getenv("PANTRY_CHEF_CLOUD_DEMO") == "1"


class Cookbook:
    def __init__(self):
        raw = SNAPSHOT.read_bytes()
        if sha256(raw).hexdigest() != CHECKSUM:
            raise ValueError("Cookbook integrity failure")
        data = json.loads(raw)
        rows = [StoredRecipe.model_validate(r, strict=True) for r in data["recipes"]]
        self.rows = {r.recipe.id:r for r in rows}
        if (data["source_sha256"] != DIGEST or len(rows) != 20
                or set(self.rows) != {f"R{n:03}" for n in range(1,21)}
                or len({r.internal_id for r in rows}) != 20 or any(r.allergen_absence_confirmed for r in rows)):
            raise ValueError("Unexpected cookbook")

    def list_stored_recipes(self, *, identity):
        return [r.model_copy(deep=True) for r in self.rows.values()] if identity == DIGEST else []

    def get_stored_by_source(self, identity, external_id):
        if identity == DIGEST and external_id in self.rows:
            return self.rows[external_id].model_copy(deep=True)


@contextmanager
def snapshot():
    yield Cookbook()


#Only timestamps are shared. Session counters and authorization stay in the session.
_attempts = deque()
_lock = Lock()


def configured():
    return bool(os.getenv("DEMO_ACCESS_CODE", "").strip() and (config.GEMINI_API_KEY or "").strip()
                and config.GEMINI_MODEL == "gemini-3.8-flash")


class Access:
    def __init__(self):
        self.counts = {"video":0, "chat":0}
        self._proof = None

    def unlock(self, value):
        self._proof = None
        if not configured() or not compare_digest(value.encode(), os.getenv("DEMO_ACCESS_CODE", "").encode()):
            return False
        self._proof = sha256(value.encode()).digest()
        return True

    def allowed(self):
        return not cloud() or (configured() and self._proof is not None and compare_digest(
            self._proof, sha256(os.getenv("DEMO_ACCESS_CODE", "").encode()).digest()))

    def submit(self, kind):
        if not cloud():
            return True
        with _lock:
            if not self.allowed() or self.counts[kind] >= {"video":3, "chat":10}[kind]:
                return False
            self.counts[kind] += 1
            return True

    def reserve(self):
        if not cloud():
            return True
        with _lock:
            now = monotonic()
            while _attempts and _attempts[0] <= now - 86400:
                _attempts.popleft()
            if not self.allowed() or len(_attempts) >= 50:
                return False
            _attempts.append(now)
            return True
