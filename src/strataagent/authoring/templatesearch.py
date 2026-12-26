"""Finding Flashtap templates like the one being written: an embedding (strata-models' `text-embed` role) of each
template's title, description, skills, generator and steps, ranked by cosine against what the author asks for.

Vectors are kept in a file beside the settings, keyed by template id and version, so a run embeds only what is new."""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, cast

import numpy as np
import numpy.typing as npt

from strataagent import settings
from strataagent.reviewdata import hints

Get = Callable[[str], Any]
Vectors = npt.NDArray[np.float32]
Embedder = Callable[[list[str]], Vectors]


def describe(spec: Mapping[str, Any]) -> str:
    """What a template is about, in the words a search would use."""
    skills = cast(list[dict[str, Any]], cast(dict[str, Any], spec.get("curriculum") or {}).get("skills") or [])
    generator = cast(dict[str, Any], spec.get("generator") or {}).get("ref") or ""
    mechanics = cast(dict[str, Any], spec.get("mechanics") or {})
    steps = cast(list[dict[str, Any]], spec.get("steps") or [])
    return "\n".join(
        [
            f"{spec.get('title', '')}: {spec.get('description', '')}",
            "skills: " + ", ".join(str(s.get("skill", "")) for s in skills),
            f"generator: {generator}, {mechanics.get('interaction', '')}",
            "steps: " + "; ".join(str(s.get("label", "")) for s in steps),
        ]
    )


def cache_path() -> Path:
    return Path(settings.SETTINGS.path()).parent / "template-vectors.json"


def embedder() -> Embedder:
    return hints.strata_embedder(base_url=settings.models_url(), app="strata-agent-authoring")


def index(base: str, get: Get, embed: Embedder, cache: Path) -> dict[str, dict[str, Any]]:
    """Every template Flashtap holds that is not retired, by id, with its text and vector."""
    try:
        kept = cast(dict[str, dict[str, Any]], json.loads(cache.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        kept = {}
    out: dict[str, dict[str, Any]] = {}
    new: list[str] = []
    for row in cast(list[dict[str, Any]], get(f"{base}/api/v1/templates")):
        tid, version, status = str(row.get("id")), row.get("latest_version"), str(row.get("status"))
        if status == "retired":
            continue
        old = kept.get(tid)
        if old and old.get("version") == version:
            out[tid] = {**old, "status": status}
            continue
        got = cast(dict[str, Any], get(f"{base}/api/v1/templates/{urllib.parse.quote(tid, safe='')}"))
        held = cast(dict[str, Any], got.get("latest") or got.get("live") or {})
        spec = cast(dict[str, Any], held.get("spec") or {})
        if not spec:
            continue
        out[tid] = {"version": version, "status": status, "text": describe(spec)}
        new.append(tid)
    if new:
        vectors = embed([out[t]["text"] for t in new])
        for tid, vector in zip(new, vectors, strict=True):
            unit = hints.unit(np.asarray(vector))
            out[tid]["vector"] = [round(float(x), 6) for x in unit]
        cache.parent.mkdir(parents=True, exist_ok=True)
        part = cache.with_suffix(f".{id(out)}.part")  # several authoring processes may write at once
        part.write_text(json.dumps(out), encoding="utf-8")
        part.replace(cache)
    return out


def search(base: str, query: str, get: Get, embed: Embedder, cache: Path, *, limit: int = 8) -> str:
    """The closest templates, one paragraph each."""
    held = index(base, get, embed, cache)
    if not held:
        return "Flashtap holds no templates."
    asked = hints.unit(np.asarray(embed([query])[0]))
    ids = list(held)
    stored: Vectors = np.array([held[t]["vector"] for t in ids], dtype=np.float32)
    scores = stored @ asked
    best = np.argsort(-scores)[:limit]
    return "\n\n".join(f"`{ids[i]}` ({held[ids[i]]['status']}, {scores[i]:.2f})\n{held[ids[i]]['text']}" for i in best)
