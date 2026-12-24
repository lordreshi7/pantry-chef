"""Source-scoped Chroma collections. SQL snapshots own document membership."""

import logging
from math import isfinite
from pathlib import Path
import re
from time import perf_counter

from app.embeddings import CONFIG, LocalEncoder, document
from app.schemas import StoredRecipe


ROOT = Path(__file__).resolve().parents[1] / ".pantry" / "chroma"


class IndexUnavailable(RuntimeError):
    """The caller can still serve structured matches."""


def relevance(distance: float) -> float:
    """Cosine distance = 1 - cosine similarity. Map [-1, 1] to [0, 1]."""
    if not isfinite(distance) or not -1e-5 <= distance <= 2.00001:
        raise IndexUnavailable("Invalid cosine distance")
    return max(0., min(1., 1 - distance / 2))


def open_index(source: str, *, create: bool = False, path: Path = ROOT, encoder=None):
    """Only an indexing operation may create a collection."""
    if not re.fullmatch("[a-f0-9]{64}", source):
        raise ValueError("Expected a source fingerprint")
    if not create and not (path / "chroma.sqlite3").is_file():
        raise IndexUnavailable("Missing local index")
    import chromadb
    from chromadb.config import Settings

    client = chromadb.PersistentClient(path=str(path), settings=Settings(anonymized_telemetry=False))
    args = dict(name="recipes-" + source, embedding_function=None)
    try:
        if create:
            collection = client.get_or_create_collection(
                **args, metadata=dict(CONFIG, source=source), configuration={"hnsw": {"space": "cosine"}}
            )
        else:
            collection = client.get_collection(**args)
        return RecipeIndex(collection, source, encoder or LocalEncoder(), client=client)
    except Exception:
        try:
            client.close()
        except Exception:
            logging.getLogger(__name__).warning("Could not release the failed Chroma client.")
        raise


#========================
#Validate membership and content before retrieval
#========================

class RecipeIndex:
    def __init__(self, collection, source: str, encoder, *, client=None):
        self._client = client
        self.collection = collection
        self.source = source
        self.encoder = encoder
        self.config = dict(CONFIG, source=source)
        if (collection.metadata != self.config
                or (collection.configuration.get("hnsw") or {}).get("space") != "cosine"):
            raise IndexUnavailable("Collection configuration mismatch")

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def _changes(self, rows: list[StoredRecipe]):
        docs = {str(r.internal_id): document(r) for r in rows}
        if len(docs) != len(rows):
            raise ValueError("Repeated SQL identifier")
        data = self.collection.get(include=["metadatas", "documents"])
        existing = dict(zip(data["ids"], zip(data["metadatas"], data["documents"], strict=True),
                            strict=True))
        if any((meta or {}).get("source") != self.source for meta, _ in existing.values()):
            raise IndexUnavailable("Foreign source in collection")
        changed = [d for key, d in docs.items()
                   if existing.get(key) != (dict(self.config, checksum=d.checksum), d.text)]
        return changed, sorted(existing.keys() - docs.keys())

    def sync(self, rows: list[StoredRecipe], *, approved_stale: tuple[str, ...] = ()) -> dict:
        """Reconcile only an exact approved list from a previous dry inspection."""
        changed, stale = self._changes(rows)
        if approved_stale and sorted(approved_stale) != stale:
            raise ValueError("Stale IDs changed since review")
        if changed:
            texts = [d.text for d in changed]
            self.collection.upsert(ids=[d.id for d in changed], documents=texts,
                                   embeddings=self.encoder.encode(texts),
                                   metadatas=[dict(self.config, checksum=d.checksum) for d in changed])
        if approved_stale:
            self.collection.delete(ids=stale)
        return dict(upserted=len(changed), skipped=len(rows) - len(changed),
                    stale=stale, removed=len(approved_stale))

    def search(self, rows: list[StoredRecipe], query: str, timings: dict) -> dict[int, float]:
        """Score every document in this small source. Reject partial results."""
        if not rows or not query.strip():
            return {}
        start = perf_counter()
        if any(self._changes(rows)):
            raise IndexUnavailable("Missing, changed or stale documents")
        ready = perf_counter()
        vector = self.encoder.encode([query.strip()])
        encoded = perf_counter()
        result = self.collection.query(query_embeddings=vector, n_results=len(rows),
                                       where={"source": self.source}, include=["distances"])
        timings["embedding"] = (encoded - ready) * 1000
        timings["vector"] = (ready - start + perf_counter() - encoded) * 1000
        scores = {int(key): relevance(distance) for key, distance in
                  zip(result["ids"][0], result["distances"][0], strict=True)}
        if set(scores) != {r.internal_id for r in rows}:
            raise IndexUnavailable("Incomplete semantic scores")
        return scores
