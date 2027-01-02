"""The files a brief needs. A brief names no path: the file is an uploaded artifact and the brief holds its
`artifact://` reference (agent-design `tools-and-agents.md` §4k clause 10), so a run can be queued from anywhere.
A kind declares which of its brief fields are files (`Kind.file_fields`)."""

import io
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from PIL import Image
from sqlalchemy.orm import Session as DbSession

from strataagent import artifacts
from strataagent.authoring.kind import Kind

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
# Pictures only, as no kind takes anything else. A wider list would let an upload be served back as a page (text/html).
_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}


def image_type(data: bytes) -> str:
    """The media type of a picture, read from its bytes rather than from what the sender says it is."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format
            im.verify()
    except Exception as e:  # PIL raises many types for a broken file, and each means the same
        raise ValueError("The upload is not a readable picture (PNG, JPEG, WEBP or GIF).") from e
    if fmt not in _FORMATS:
        raise ValueError(f"A {fmt} picture is not accepted: send PNG, JPEG, WEBP or GIF.")
    return _FORMATS[fmt]


def store_upload(s: DbSession, data: bytes, root: Path | None = None) -> artifacts.ArtifactRef:
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError(f"The upload is over {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    return artifacts.store_bytes(s, data, kind="upload", media_type=image_type(data), root=root)


def _is_ref(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("artifact://")


def upload_named_files(kind: Kind, brief: Mapping[str, Any], upload: Callable[[bytes, str], str]) -> dict[str, Any]:
    """The caller's side: send each file a brief names by path with `upload(data, media_type)` (which returns the
    artifact's sha256) and put the reference in the path's place."""
    out = dict(brief)
    for field in kind.file_fields:
        value = out.get(field)
        if not isinstance(value, str) or _is_ref(value):
            continue
        path = Path(value).expanduser()
        if not path.is_file():
            raise ValueError(f"The brief's `{field}` names no such file: {value}")
        # Said here because the service answers an over-long body before it has all arrived, which a sender sees only as a
        # dropped connection.
        if path.stat().st_size > MAX_UPLOAD_BYTES:
            raise ValueError(f"The brief's `{field}` is over {MAX_UPLOAD_BYTES // (1024 * 1024)} MB: {value}")
        data = path.read_bytes()
        out[field] = f"artifact://{upload(data, image_type(data))}"
    return out


def require_references(s: DbSession, kind: Kind, brief: Mapping[str, Any]) -> None:
    """The service's side: every file field is a reference to an artifact that exists, never a path."""
    for field in kind.file_fields:
        value = brief.get(field)
        if not _is_ref(value):
            raise ValueError(
                f"`{field}` must be an uploaded artifact: send the file to POST /api/artifacts and give its "
                "artifact://<sha256> reference. A brief names no path."
            )
        ref = artifacts.parse_artifact_ref(str(value))
        if ref.has_selector:
            raise ValueError(f"`{field}` names a whole file, so its reference takes no selector.")
        artifacts.get_meta(s, ref.sha256)


def locate(s: DbSession, kind: Kind, brief: Mapping[str, Any], root: Path | None = None) -> dict[str, Any]:
    """The brief with `_files` naming where each referenced file is stored, for the kind's code to read. Worked out
    again at every start and rebuild, so it follows the artifact store if that moves."""
    out = {k: v for k, v in brief.items() if k != "_files"}
    files = {
        field: str(artifacts.artifact_path(s, artifacts.parse_artifact_ref(str(out[field])).sha256, root=root))
        for field in kind.file_fields
        if _is_ref(out.get(field))
    }
    return {**out, "_files": files} if files else out
