"""Stable source keys without changing legacy JSON serialization."""

from hashlib import file_digest, sha256
from json import dumps
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

from app.schemas import Source


def pdf_fingerprint(path: Path) -> str:
    """Identify the exact edition, independent of its filename."""
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def youtube_id(value: str) -> str:
    """Accept a bare ID or one unambiguous video on a supported host."""
    pattern = r"[A-Za-z0-9_-]{11}"
    if re.fullmatch(pattern, value):
        return value
    url = urlsplit(value)
    if url.scheme not in {"http", "https"} or url.username or url.port:
        raise ValueError("Invalid video locator")
    candidates = parse_qs(url.query, keep_blank_values=True).get("v", [])
    path = url.path.strip("/")
    if url.hostname == "youtu.be":
        candidates.append(path)
    elif url.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if path.startswith(("shorts/", "embed/", "live/")):
            candidates.append(path.split("/", 1)[1])
        elif path != "watch":
            raise ValueError("Unknown video path")
    else:
        raise ValueError("Unknown video host")
    if len(candidates) != 1 or not re.fullmatch(pattern, candidates[0]):
        raise ValueError("Invalid or ambiguous video ID")
    return candidates[0]


def manual_source(name: str) -> Source:
    """Allocate once. The UUID URN persists in the existing source_url field."""
    return Source(source_type="manual", source_name=name, source_url=uuid4().urn)


def source_identity(source: Source, *, pdf_digest: str | None = None) -> str:
    """Keep the old name/URL key for explicitly unreconciled legacy sources."""
    kind = source.source_type.casefold()
    if pdf_digest is not None:
        if kind != "pdf" or not re.fullmatch("[0-9a-f]{64}", pdf_digest):
            raise ValueError("Expected a PDF fingerprint")
        return pdf_digest
    if kind == "youtube":
        locator = ("video", youtube_id(source.source_url or ""))
    elif kind == "manual":
        if not (source.source_url or "").startswith("urn:uuid:"):
            raise ValueError("Manual source requires a persistent UUID")
        locator = ("uuid", UUID(source.source_url).hex)
    else:
        locator = ("url", source.source_url) if source.source_url else ("name", source.source_name)
    key = dumps([kind if kind in {"manual", "youtube"} else source.source_type, *locator],
                ensure_ascii=False)
    return sha256(key.encode("utf-8")).hexdigest()
