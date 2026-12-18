"""Content-addressed artifact store: SHA-256 blobs on disk with metadata rows in the database.

Images, SVGs, scene graphs and oversized tool results live here instead of inside model context; tools and turns pass
`ArtifactRef` handles and resolve bytes only when a renderer or a vision model call actually needs them."""

import datetime
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import Field
from sqlalchemy.orm import Session
from strata_python import files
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
    commit: bool = True,
) -> ArtifactRef:
    """Persist `data` content-addressed by SHA-256 and return its `ArtifactRef` (idempotent on identical bytes)."""
    digest = hashlib.sha256(data).hexdigest()
    rel = f"{digest[:2]}/{digest}"
    dest = _artifact_root(root) / rel
    if not dest.exists():
        files.write_bytes_atomic(dest, data)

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
    if commit:
        s.commit()
    else:
        s.flush()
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
    commit: bool = True,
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
        commit=commit,
    )


def get_meta(s: Session, sha256: str) -> ArtifactRef:
    """Return metadata for a stored artifact, raising KeyError if unknown."""
    row = s.get(Artifact, sha256)
    if row is None:
        raise KeyError(f"There is no artifact {sha256}.")
    return _to_ref(row)


def artifact_path(s: Session, sha256: str, *, root: Path | None = None) -> Path:
    """Return the resolved on-disk path for a stored artifact, raising KeyError if missing."""
    row = s.get(Artifact, sha256)
    if row is None:
        raise KeyError(f"There is no artifact {sha256}.")
    path = (_artifact_root(root) / row.rel_path).resolve()
    if not path.is_file():
        raise KeyError(f"Artifact blob {sha256} is missing on disk.")
    return path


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


def format_stub(
    ref: ArtifactRef,
    preview: str,
    *,
    total_lines: int | None = None,
    showed_lines: tuple[int, int] | None = None,
) -> str:
    """Render an `<artifact>` stub that tells the model where full content lives and the exact next call to read it."""
    attrs = [
        f'sha256="{ref.sha256}"',
        f'id="artifact://{ref.sha256}"',
        f'kind="{ref.kind}"',
        f'media_type="{ref.media_type}"',
        f'bytes="{ref.size_bytes}"',
    ]
    if total_lines is not None:
        attrs.append(f'lines="{total_lines}"')
    width = ref.meta.get("width")
    height = ref.meta.get("height")
    if isinstance(width, int) and isinstance(height, int):
        attrs.append(f'dims="{width}x{height}"')

    footer_lines: list[str] = []
    if ref.media_type in ("image/svg+xml", "text/xml", "application/xml"):
        footer_lines.append(
            f'! XML artifact. Call InspectXml(id="artifact://{ref.sha256}", mode="summary"), then "structure", "text" (an excerpt), '
            '"preview" (rendered, for SVG) or "validate"; do not read it whole.'
        )
    elif ref.media_type.startswith("image/"):
        footer_lines.append(
            f'! Image artifact. Call InspectImage(id="artifact://{ref.sha256}", op="view")'
            " or pass region={x, y, width, height} to crop."
        )
    elif total_lines is not None:
        start, end = showed_lines or (1, min(5, total_lines))
        next_start = min(end + 1, total_lines)
        next_end = min(next_start + 199, total_lines)
        footer_lines.append(
            f'! Showed lines {start}-{end} of {total_lines}. Call Read(ref="artifact://{ref.sha256}:{next_start}-{next_end}")'
            f' to read more, or Grep(ref="artifact://{ref.sha256}", pattern="...") to search.'
        )
    else:
        footer_lines.append(
            f'! Stored off-context. Call Read(ref="artifact://{ref.sha256}:1-200")'
            f' or Grep(ref="artifact://{ref.sha256}", pattern="...") to inspect.'
        )

    body_parts = [p for p in (preview, *footer_lines) if p]
    return f"<artifact {' '.join(attrs)}>\n" + "\n".join(body_parts) + "\n</artifact>"


_SHA_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_RANGE_RE = re.compile(r"^(\d+)(?:-(\d*))?$")


@dataclass(frozen=True)
class ParsedArtifactRef:
    """Parsed `artifact://<sha256>[:<selector>]` reference (Keel artifacts.md §2)."""

    sha256: str
    start_line: int | None = None
    end_line: int | None = None
    raw: bool = False

    @property
    def has_selector(self) -> bool:
        return self.start_line is not None or self.end_line is not None or self.raw


# Said with every refused ref: runs on weaker models reach for Read/Grep to "call" a check tool (the story runs' `judge`, 2026-12-14),
# and an empty or made-up ref is the first sign. The error is where such a model looks next.
REF_HINT = " Read and Grep open an artifact by the ref a tool result gave you; other tools (a checker such as `judge`) are called by their own name."


def parse_artifact_ref(value: str) -> ParsedArtifactRef:
    """Parse a bare SHA-256 or `artifact://<sha256>[:<selector>]` string into its components."""
    text = value.strip()
    if text.startswith("artifact://"):
        text = text[len("artifact://") :]
    if not text:
        raise ValueError("Artifact ref must not be empty." + REF_HINT)

    sha_part, sep, selector = text.partition(":")
    if not _SHA_RE.match(sha_part):
        raise ValueError(
            f"Invalid artifact ref {value!r}: expected a 64-character hex sha256 (with optional 'artifact://')."
            + REF_HINT
        )
    sha = sha_part.lower()
    if not sep or not selector:
        return ParsedArtifactRef(sha256=sha)
    if selector == "raw":
        return ParsedArtifactRef(sha256=sha, raw=True)
    m = _RANGE_RE.match(selector)
    if not m:
        raise ValueError(
            f"Invalid selector {selector!r} in {value!r}: expected ':START-END', ':START-', ':LINE', or ':raw'."
        )
    start = int(m.group(1))
    if start < 1:
        raise ValueError(f"Line numbers are 1-based; got start={start} in {value!r}.")
    if "-" not in selector:
        end: int | None = start
    elif m.group(2):
        end = int(m.group(2))
        if end < start:
            raise ValueError(f"End line {end} is before start line {start} in {value!r}.")
    else:
        end = None
    return ParsedArtifactRef(sha256=sha, start_line=start, end_line=end)


def read_raw_slice(
    text: str,
    ref: ArtifactRef,
    *,
    char_offset: int = 0,
    max_chars: int = 16_000,
) -> tuple[str, bool]:
    """Return `(formatted_text, truncated)` for an unclipped character slice `[char_offset, char_offset + max_chars)`."""
    total_chars = len(text)
    if total_chars == 0:
        return f'<artifact id="artifact://{ref.sha256}:raw" chars="0">\n! Empty artifact.\n</artifact>', False
    if char_offset >= total_chars:
        return (
            f'<artifact id="artifact://{ref.sha256}:raw" chars="{total_chars}">\n'
            f"! Requested char_offset={char_offset} reaches or exceeds total chars ({total_chars}).\n"
            f"</artifact>",
            False,
        )
    end_char = min(total_chars, char_offset + max_chars)
    chunk = text[char_offset:end_char]
    truncated = end_char < total_chars
    if truncated:
        footer = (
            f"! Showed chars {char_offset}-{end_char} of {total_chars}. "
            f'Call Read(ref="artifact://{ref.sha256}:raw", char_offset={end_char}) to continue.'
        )
    else:
        footer = f"! Showed chars {char_offset}-{end_char} of {total_chars} (end of artifact)."
    return (
        f'<artifact id="artifact://{ref.sha256}:raw" chars="{total_chars}">\n{chunk}\n{footer}\n</artifact>',
        truncated,
    )


def read_text_range(
    text: str,
    ref: ArtifactRef,
    *,
    start_line: int = 1,
    end_line: int | None = None,
    max_chars: int = 16_000,
    max_line_chars: int = 1000,
) -> tuple[str, bool]:
    """Return `(formatted_text, truncated)` for 1-based inclusive `[start_line, end_line]` with `lineno\\tline` prefixes."""
    lines = text.splitlines()
    total = len(lines)
    if total == 0:
        return f'<artifact id="artifact://{ref.sha256}" lines="0">\n! Empty artifact.\n</artifact>', False
    if start_line > total:
        return (
            f'<artifact id="artifact://{ref.sha256}" lines="{total}">\n'
            f"! Requested start_line={start_line} exceeds total lines ({total}).\n"
            f"</artifact>",
            False,
        )

    stop = min(total, end_line) if end_line is not None else total
    out_lines: list[str] = []
    used_chars = 0
    last_shown = start_line - 1
    truncated = False
    clipped_lines = 0

    for lineno in range(start_line, stop + 1):
        raw_line = lines[lineno - 1]
        if len(raw_line) <= max_line_chars:
            clipped = raw_line
        else:
            clipped = f"{raw_line[:max_line_chars]}…[+{len(raw_line) - max_line_chars} chars]"
            clipped_lines += 1
        formatted = f"{lineno}\t{clipped}"
        if out_lines and used_chars + len(formatted) + 1 > max_chars:
            truncated = True
            break
        out_lines.append(formatted)
        used_chars += len(formatted) + 1
        last_shown = lineno

    if clipped_lines > 0:
        truncated = True

    footer: list[str] = []
    if last_shown < total:
        next_start = last_shown + 1
        next_end = min(next_start + 199, total)
        footer.append(
            f"! Showed lines {start_line}-{last_shown} of {total}. "
            f'Call Read(ref="artifact://{ref.sha256}:{next_start}-{next_end}") to continue.'
        )
    else:
        footer.append(f"! Showed lines {start_line}-{last_shown} of {total} (end of artifact).")
    if clipped_lines > 0:
        footer.append(
            f"! {clipped_lines} long line(s) clipped at {max_line_chars} chars. "
            f'Call Read(ref="artifact://{ref.sha256}:raw", char_offset=0) to paginate unclipped text.'
        )

    body = "\n".join([*out_lines, *footer])
    return f'<artifact id="artifact://{ref.sha256}" lines="{total}">\n{body}\n</artifact>', truncated


def grep_text(
    text: str,
    ref: ArtifactRef,
    pattern: str,
    *,
    ignore_case: bool = False,
    context_lines: int = 0,
    max_matches: int = 50,
    max_line_chars: int = 500,
    max_chars: int = 16_000,
) -> tuple[str, bool]:
    """Search UTF-8 artifact text with a regex and return line-numbered matches within `max_chars`."""
    flags = re.IGNORECASE if ignore_case else 0
    compiled = re.compile(pattern, flags)
    lines = text.splitlines()
    total = len(lines)
    matched_indices = [idx for idx, line in enumerate(lines) if compiled.search(line)]
    total_matches = len(matched_indices)
    if total_matches == 0:
        return (
            f'<artifact id="artifact://{ref.sha256}" lines="{total}">\n! No matches for /{pattern}/.\n</artifact>',
            False,
        )

    shown_matches = matched_indices[:max_matches]
    truncated = total_matches > max_matches
    included: set[int] = set()
    for idx in shown_matches:
        lo = max(0, idx - context_lines)
        hi = min(total - 1, idx + context_lines)
        included.update(range(lo, hi + 1))

    out_lines: list[str] = []
    used_chars = 0
    char_capped = False
    prev_idx: int | None = None
    for idx in sorted(included):
        sep_line = "--" if prev_idx is not None and idx > prev_idx + 1 else None
        raw_line = lines[idx]
        clipped = (
            raw_line
            if len(raw_line) <= max_line_chars
            else f"{raw_line[:max_line_chars]}…[+{len(raw_line) - max_line_chars} chars]"
        )
        formatted = f"{idx + 1}\t{clipped}"
        addition = len(formatted) + 1 + (len(sep_line) + 1 if sep_line is not None else 0)
        if out_lines and used_chars + addition > max_chars:
            char_capped = True
            truncated = True
            break
        if sep_line is not None:
            out_lines.append(sep_line)
            used_chars += len(sep_line) + 1
        out_lines.append(formatted)
        used_chars += len(formatted) + 1
        prev_idx = idx

    if char_capped:
        out_lines.append(
            f"! Output capped at {max_chars} chars (from {total_matches} matching lines). "
            "Narrow pattern, reduce context_lines/max_matches, or Read specific line ranges."
        )
    elif truncated:
        out_lines.append(
            f"! Showed first {len(shown_matches)} of {total_matches} matching lines. Narrow pattern or raise max_matches."
        )
    else:
        out_lines.append(f"! {total_matches} matching line(s) in {total} total lines.")

    body = "\n".join(out_lines)
    return f'<artifact id="artifact://{ref.sha256}" lines="{total}">\n{body}\n</artifact>', truncated
