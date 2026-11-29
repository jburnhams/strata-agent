"""Content-addressed artifact store: SHA-256 blobs on disk with metadata rows in the database.

Images, SVGs, scene graphs and oversized tool results live here instead of inside model context; tools and turns pass
`ArtifactRef` handles and resolve bytes only when a renderer or a vision model call actually needs them."""

import datetime
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from pydantic import Field
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import settings
from strataagent.models import Artifact


def _empty_meta() -> dict[str, Any]:
    return {}


class ArtifactRef(ApiModel):
    """Metadata for one stored artifact (returned by tools, API routes and run events)."""

    sha256: str
    kind: str
    media_type: str
    size_bytes: int
    produced_by_run_id: int | None = None
    meta: dict[str, Any] = Field(default_factory=_empty_meta)
    created: datetime.datetime


def _utc(dt: datetime.datetime) -> datetime.datetime:
    return dt.replace(tzinfo=datetime.UTC) if dt.tzinfo is None else dt.astimezone(datetime.UTC)


def _artifact_root(root: Path | None) -> Path:
    return root if root is not None else Path(settings.SETTINGS.home()) / "artifacts"


def _to_ref(row: Artifact) -> ArtifactRef:
    return ArtifactRef(
        sha256=row.sha256,
        kind=row.kind,
        media_type=row.media_type,
        size_bytes=row.size_bytes,
        produced_by_run_id=row.produced_by_run_id,
        meta=json.loads(row.meta_json),
        created=_utc(row.created),
    )


def store_bytes(
    s: Session,
    data: bytes,
    *,
    kind: str,
    media_type: str,
    produced_by_run_id: int | None = None,
    meta: dict[str, Any] | None = None,
    root: Path | None = None,
) -> ArtifactRef:
    """Persist `data` content-addressed by SHA-256 and return its `ArtifactRef` (idempotent on identical bytes)."""
    digest = hashlib.sha256(data).hexdigest()
    rel = f"{digest[:2]}/{digest}"
    dest = _artifact_root(root) / rel
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Write to a sibling temp file then replace so concurrent readers never observe a partial blob.
        tmp = dest.with_name(f".{digest}.{os.getpid()}.tmp")
        tmp.write_bytes(data)
        tmp.replace(dest)

    existing = s.get(Artifact, digest)
    if existing is not None:
        return _to_ref(existing)

    row = Artifact(
        sha256=digest,
        kind=kind,
        media_type=media_type,
        size_bytes=len(data),
        rel_path=rel,
        produced_by_run_id=produced_by_run_id,
        meta_json=json.dumps(meta or {}, sort_keys=True),
        created=datetime.datetime.now(datetime.UTC),
    )
    s.add(row)
    s.commit()
    return _to_ref(row)


def store_text(
    s: Session,
    text: str,
    *,
    kind: str = "tool_output",
    media_type: str = "text/plain; charset=utf-8",
    produced_by_run_id: int | None = None,
    meta: dict[str, Any] | None = None,
    root: Path | None = None,
) -> ArtifactRef:
    """Store UTF-8 text as an artifact."""
    return store_bytes(
        s,
        text.encode("utf-8"),
        kind=kind,
        media_type=media_type,
        produced_by_run_id=produced_by_run_id,
        meta=meta,
        root=root,
    )


def get_meta(s: Session, sha256: str) -> ArtifactRef:
    """Return metadata for a stored artifact, raising KeyError if unknown."""
    row = s.get(Artifact, sha256)
    if row is None:
        raise KeyError(f"There is no artifact {sha256}.")
    return _to_ref(row)


def read_bytes(s: Session, sha256: str, *, root: Path | None = None) -> tuple[ArtifactRef, bytes]:
    """Return `(ArtifactRef, bytes)` for a stored artifact, raising KeyError if missing from DB or disk."""
    row = s.get(Artifact, sha256)
    if row is None:
        raise KeyError(f"There is no artifact {sha256}.")
    path = _artifact_root(root) / row.rel_path
    if not path.is_file():
        raise KeyError(f"Artifact blob {sha256} is missing on disk.")
    return _to_ref(row), path.read_bytes()


def preview_text(text: str, *, head_lines: int = 5, tail_lines: int = 5, max_line_chars: int = 1000) -> str:
    """Compact 5-head + 5-tail preview matching Deep Agents' eviction preview, each line clipped."""
    lines = text.splitlines()

    def clip(line: str) -> str:
        return line if len(line) <= max_line_chars else f"{line[:max_line_chars]}…[+{len(line) - max_line_chars} chars]"

    if len(lines) <= head_lines + tail_lines:
        return "\n".join(clip(line) for line in lines)
    head = [clip(line) for line in lines[:head_lines]]
    tail = [clip(line) for line in lines[-tail_lines:]]
    omitted = len(lines) - head_lines - tail_lines
    return "\n".join([*head, f"... ({omitted} lines omitted) ...", *tail])


def format_stub(ref: ArtifactRef, preview: str) -> str:
    """Render an `<artifact>` stub that tells the model where full content lives without bloating context."""
    return (
        f'<artifact sha256="{ref.sha256}" kind="{ref.kind}" '
        f'media_type="{ref.media_type}" bytes="{ref.size_bytes}">\n'
        f"{preview}\n"
        f"</artifact>"
    )
