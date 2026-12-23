"""Recipe-only documents and local CPU embeddings. No import-time model loads."""

from dataclasses import dataclass
from functools import cached_property
from hashlib import sha256

from app.schemas import StoredRecipe


MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "c9745ed1d9f207416be6d2e6f8de32d1f16199bf"
CONFIG = dict(model=MODEL, revision=REVISION, dimensions=384, distance="cosine", format_version=1)


@dataclass(frozen=True)
class Document:
    id: str
    text: str

    @property
    def checksum(self) -> str:
        return sha256(self.text.encode("utf8")).hexdigest()


def document(row: StoredRecipe) -> Document:
    """Preserve recipe order and omit unsupported facts."""
    recipe = row.recipe
    ingredients = []
    for line in recipe.ingredients:
        parts = [line.name, line.preparation, "optional" if line.optional else None]
        ingredients.append(", ".join(filter(None, parts)))
    fields = [
        ("Recipe", recipe.name), ("Cuisine", recipe.cuisine),
        ("Diet", recipe.dietary_classification), ("Ingredients", "; ".join(ingredients)),
        ("Difficulty", recipe.difficulty), ("Prep minutes", recipe.prep_time_mins),
        ("Cook minutes", recipe.cook_time_mins),
        ("Equipment", ", ".join(e.name for e in recipe.equipment)),
        ("Method", " ".join(step.instruction for step in recipe.steps))
    ]
    lines = [f"{label}: {' '.join(str(value).split())}" for label, value in fields
             if value is not None and str(value).strip()]
    return Document(str(row.internal_id), "\n".join(lines))


#========================
#Local inference only
#========================

class LocalEncoder:
    @cached_property
    def model(self):
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(
            MODEL, revision=REVISION, device="cpu", local_files_only=True, trust_remote_code=False
        )
        if model.get_embedding_dimension() != CONFIG["dimensions"]:
            raise ValueError("Unexpected model dimensions")
        return model

    def encode(self, texts: list[str]) -> list[list[float]]:
        return self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False).tolist()
