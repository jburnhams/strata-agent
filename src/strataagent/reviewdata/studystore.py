"""Keeps what the review-technique studies make in the database: the embeddings (`rd_embeddings`), the hint texts the hint
arms showed the reviewer (`rd_hints`) and the report of each analysis (`rd_analyses`). Only ever added to: a vector or a
hint that is stored again is updated in place when it changed, an analysis is a new row under a new name."""

import datetime
import json
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.models import RdAnalysis, RdEmbedding, RdHint
from strataagent.reviewdata import hints, replay

ANALYSIS_KINDS = ("router", "feature-audit", "repeat-study", "hints", "other")
INTENT_FILES = 120  # files named in a pull request's "intent" text (the title and the changed paths)


def intent_text(title: str, files: list[tuple[str, str]]) -> str:
    """What a pull request says it is about: its title and the paths it changes."""
    return f"{title}\n" + "\n".join(p for p, _ in sorted(files)[:INTENT_FILES])


def pack(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype="<f4").tobytes()


def unpack(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype="<f4").copy()  # pyright: ignore[reportUnknownMemberType]


def _put(s: Session, kind: str, repo: str, number: int, ref: str, model: str, v: np.ndarray) -> bool:
    """Store one vector; True when a row was added or changed."""
    raw = pack(v)
    row = s.scalars(
        select(RdEmbedding).where(
            RdEmbedding.kind == kind,
            RdEmbedding.repo == repo,
            RdEmbedding.number == number,
            RdEmbedding.ref == ref,
            RdEmbedding.model == model,
        )
    ).first()
    if row is None:
        s.add(RdEmbedding(kind=kind, repo=repo, number=number, ref=ref, model=model, dim=len(v), vector=raw))
        return True
    if row.vector != raw:
        row.vector, row.dim = raw, len(v)
        return True
    return False


def save_embeddings(
    s: Session, emb: hints.Embeddings, intents: dict[tuple[str, int], np.ndarray], model: str
) -> dict[str, int]:
    """Store the diff vector and the gold-finding vectors of `emb`, and the intent vectors; returns how many rows changed."""
    n: dict[str, int] = dict.fromkeys(("diff", "intent", "finding"), 0)
    for (repo, number), v in emb.prs.items():
        n["diff"] += _put(s, "diff", repo, number, "", model, v)
    for (repo, number), v in intents.items():
        n["intent"] += _put(s, "intent", repo, number, "", model, v)
    for (repo, number), items in emb.gold.items():
        for g, v in items:
            n["finding"] += _put(s, "finding", repo, number, str(g["item_id"]), model, v)
    return n


def load_embeddings(
    s: Session, model: str, targets: dict[tuple[str, int], dict[str, Any]]
) -> tuple[hints.Embeddings, dict[tuple[str, int], np.ndarray]]:
    """The stored vectors of `model` in the form `save_embeddings` was given them, for the pull requests in `targets`: the
    diff vectors, the finding vectors paired with their gold row from `targets` (a stored vector whose finding is no longer
    in the targets is left out) and the intent vectors. Ready for `hints.write_hints`."""
    prs: dict[tuple[str, int], np.ndarray] = {}
    intents: dict[tuple[str, int], np.ndarray] = {}
    gold: dict[tuple[str, int], list[tuple[dict[str, Any], np.ndarray]]] = {}
    for r in s.scalars(select(RdEmbedding).where(RdEmbedding.model == model)):
        key = (r.repo, r.number)
        if key not in targets:
            continue
        if r.kind == "diff":
            prs[key] = unpack(r.vector)
        elif r.kind == "intent":
            intents[key] = unpack(r.vector)
        else:
            row = next((g for g in targets[key].get("gold", []) if str(g.get("item_id")) == r.ref), None)
            if row is not None:
                gold.setdefault(key, []).append((row, unpack(r.vector)))
    return hints.Embeddings(prs, gold), intents


def load_hints(s: Session, kind: str | None = None) -> dict[tuple[str, int, str], str]:
    """The stored hint texts by (repository, pull request, kind)."""
    q = select(RdHint) if kind is None else select(RdHint).where(RdHint.kind == kind)
    return {(r.repo, r.number, r.kind): r.text for r in s.scalars(q)}


def load_analysis(s: Session, name: str) -> RdAnalysis | None:
    """One stored analysis by name, or None."""
    return s.scalars(select(RdAnalysis).where(RdAnalysis.name == name)).first()


def save_hints(s: Session, out_dir: Path) -> dict[str, int]:
    """Store the hint files under `out_dir/hints/<kind>/` (added or changed ones); returns how many rows changed per kind."""
    n: dict[str, int] = dict.fromkeys(hints.KINDS, 0)
    for kind in hints.KINDS:
        folder = out_dir / "hints" / kind
        for p in sorted(folder.glob("*.txt")) if folder.is_dir() else []:
            repo_part, _, number = p.stem.rpartition("__")
            if not number.isdigit():
                continue  # not a hint file (`hint_path` names them <owner>__<repo>__<number>.txt)
            repo = repo_part.replace("__", "/", 1)  # only the owner separator: a repository name may hold "__"
            text = p.read_text()
            row = s.scalars(
                select(RdHint).where(RdHint.repo == repo, RdHint.number == int(number), RdHint.kind == kind)
            ).first()
            sha = replay.hint_sha(text)
            if row is None:
                s.add(RdHint(repo=repo, number=int(number), kind=kind, sha=sha, text=text))
                n[kind] += 1
            elif row.sha != sha:
                row.sha, row.text = sha, text
                n[kind] += 1
    return n


def save_analysis(
    s: Session,
    name: str,
    kind: str,
    report: str,
    params: dict[str, Any],
    result: Any = None,
    now: datetime.datetime | None = None,
) -> RdAnalysis:
    """Add the report of one analysis under a new `name`; a name already used is refused (an analysis is never overwritten)."""
    if load_analysis(s, name) is not None:
        raise ValueError(f"an analysis called {name!r} is already stored: use another name")
    row = RdAnalysis(
        name=name,
        kind=kind,
        created=now or datetime.datetime.now(datetime.UTC),
        params_json=json.dumps(params, sort_keys=True),
        report=report,
        result_json=json.dumps(result, sort_keys=True) if result is not None else "",
    )
    s.add(row)
    return row
