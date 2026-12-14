"""Hints for a replay: what reviewers said on the EARLIER pull requests of the same repository, shown to the reviewer as the
repository's conventions (`RepoConfig.conventions`, which the finder reads in its opening message).

Two kinds, both built only from pull requests created before the one reviewed (nothing of the pull request's own review
or of any later one can reach it):

  similar  the gold findings of the 3 earlier pull requests whose diffs are closest (bge-m3 embedding of the diff in chunks);
  themes   recurring concerns: the repository's earlier gold findings are embedded and grouped, a group that holds at least
           3 findings from at least 2 pull requests is written as one rule by a model; the rules are those of the pull
           requests before the first of the month the reviewed one was opened (a rule set per repository and month).

`replay-hints` writes one text file per pull request under `<out>/hints/<kind>/`; a replay arm with `hints=<kind>` reads it
(no file: no hint, the review is the plain one) and the result is scored like any other arm."""

import datetime
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.models import RdFile, RdPr

KINDS = ("similar", "themes")
EMBED_MODEL = "bge-m3"
HIGH = ("high", "medium")
CHUNKS = 8  # diff chunks embedded per pull request
CHUNK_CHARS = 6000
FILE_CHARS = 1500
SIMILAR_PRS = 3
SIMILAR_MIN = 0.45  # cosine below which a pull request is not "similar"
FINDING_CHARS = 280
CLUSTER_COS = 0.72
CLUSTER_MIN_FINDINGS = 3
CLUSTER_MIN_PRS = 2
MAX_RULES = 8
MIN_HISTORY = 6  # high/medium findings before a repository has themes

SIMILAR_HEAD = (
    "Reviewers commented on these earlier pull requests in this repository, which changed similar code. They show what "
    "reviewers here care about. They may not apply to this change: raise one only when this diff really has the problem."
)
THEMES_HEAD = (
    "Concerns reviewers raised again and again on earlier pull requests in this repository. Check this change against "
    "them, and raise one only when this diff really breaks it."
)
RULE_PROMPT = (
    "The comments below were left by reviewers on different pull requests of one repository. State the single recurring "
    "rule or concern they share as one imperative sentence of at most 30 words, specific to this repository (name the "
    "kind of code or file it concerns). If they share nothing concrete, answer exactly NONE. Answer with the sentence only."
)


@dataclass
class Embeddings:
    prs: dict[tuple[str, int], np.ndarray]  # normalised mean of a pull request's diff chunk vectors
    gold: dict[
        tuple[str, int], list[tuple[dict[str, Any], np.ndarray]]
    ]  # a pull request's high/medium findings with vectors


def hint_path(out_dir: Path, kind: str, repo: str, number: int) -> Path:
    return out_dir / "hints" / kind / f"{repo.replace('/', '__')}__{number}.txt"


def read_hint(out_dir: Path, kind: str, repo: str, number: int) -> str:
    p = hint_path(out_dir, kind, repo, number)
    return p.read_text() if p.exists() else ""


def _unit(v: np.ndarray) -> np.ndarray:
    norm = float((v * v).sum() ** 0.5)
    return v / (norm + 1e-12)


def diff_chunks(files: list[tuple[str, str]]) -> list[str]:
    """A diff as at most `CHUNKS` texts of about `CHUNK_CHARS`, spread over the whole diff."""
    chunks: list[str] = []
    cur = ""
    for path, patch in sorted(files):
        piece = f"--- {path}\n{patch[:FILE_CHARS]}\n"
        if cur and len(cur) + len(piece) > CHUNK_CHARS:
            chunks.append(cur)
            cur = ""
        cur += piece[:CHUNK_CHARS]
    if cur:
        chunks.append(cur)
    if len(chunks) > CHUNKS:
        idx = np.linspace(0, len(chunks) - 1, CHUNKS).round().astype(int)
        chunks = [chunks[i] for i in idx]
    return chunks


def embed(texts: list[str], embedder: Callable[[list[str]], np.ndarray]) -> np.ndarray:
    return embedder(texts) if texts else np.zeros((0, 1), dtype=np.float32)


def strata_embedder(model: str = EMBED_MODEL, base_url: str | None = None) -> Callable[[list[str]], np.ndarray]:
    """Vectors from strata-models' `text-embed` role, at low priority (a bulk job). `embed_text` has no URL argument, it reads
    `STRATA_MODELS_URL`, so the configured one (`base_url`) is put there for the calls."""
    import os

    from strata_python.clients import models as sm

    def run(texts: list[str]) -> np.ndarray:
        if base_url:
            os.environ["STRATA_MODELS_URL"] = base_url
        out: list[list[float]] = []
        for i in range(0, len(texts), 256):
            out.extend(
                sm.embed_text(
                    texts[i : i + 256], app="strata-agent-hints", priority="low", model=model, timeout=1800
                ).vectors
            )
        return np.array(out, dtype=np.float32)

    return run


def load_inputs(
    session: Session, targets: dict[tuple[str, int], dict[str, Any]]
) -> dict[tuple[str, int], tuple[str, list[tuple[str, str]]]]:
    """Title and (path, patch) of each target's files, read at once so the database is not held open while vectors are made."""
    rows = {(r.repo, r.number): r for r in session.scalars(select(RdPr)) if (r.repo, r.number) in targets}
    by_id: dict[int, list[tuple[str, str]]] = {}
    ids = sorted(r.id for r in rows.values())
    for i in range(0, len(ids), 500):  # only the targets' files are read, not every patch in the store
        for pr_id, path, patch in session.execute(
            select(RdFile.pr_id, RdFile.path, RdFile.patch).where(RdFile.pr_id.in_(ids[i : i + 500]))
        ):
            by_id.setdefault(pr_id, []).append((path, patch))
    return {k: (r.title, by_id.get(r.id, [])) for k, r in rows.items()}


def build_embeddings(
    inputs: dict[tuple[str, int], tuple[str, list[tuple[str, str]]]],
    targets: dict[tuple[str, int], dict[str, Any]],
    embedder: Callable[[list[str]], np.ndarray],
) -> Embeddings:
    """Vectors for the diffs of the pull requests in `targets` and for their high/medium gold findings."""
    texts: list[str] = []
    owner: list[tuple[str, int]] = []
    for k in sorted(targets):
        if k not in inputs:
            continue  # nothing stored for this pull request: nothing to embed (an empty text would embed as noise)
        title, files = inputs[k]
        for c in diff_chunks(files) or ([title] if title else []):
            texts.append(c)
            owner.append(k)
    vecs = embed(texts, embedder)
    sums: dict[tuple[str, int], np.ndarray] = {}
    for k, v in zip(owner, vecs, strict=True):
        sums[k] = sums.get(k, 0) + v
    prs = {k: _unit(v) for k, v in sums.items()}
    items: list[tuple[tuple[str, int], dict[str, Any]]] = [
        (k, g) for k in sorted(targets) for g in targets[k].get("gold", []) if g.get("severity") in HIGH
    ]
    gvecs = embed([g["text"][: FINDING_CHARS * 2] for _, g in items], embedder)
    gold: dict[tuple[str, int], list[tuple[dict[str, Any], np.ndarray]]] = {}
    for (k, g), v in zip(items, gvecs, strict=True):
        gold.setdefault(k, []).append((g, _unit(v)))
    return Embeddings(prs, gold)


def _finding_line(g: dict[str, Any]) -> str:
    text = " ".join(str(g["text"]).split())[:FINDING_CHARS]
    return f"- {g.get('path') or 'general'}: {text}"


def similar_hint(key: tuple[str, int], created: dict[tuple[str, int], datetime.datetime], emb: Embeddings) -> str:
    """The findings on the closest earlier pull requests of the repository, or "" when none is close enough."""
    repo, _ = key
    me = emb.prs.get(key)
    if me is None or key not in created:
        return ""
    cands = [
        (float(me @ v), k)
        for k, v in emb.prs.items()
        if k[0] == repo and k != key and k in created and created[k] < created[key] and emb.gold.get(k)
    ]
    cands = sorted((c for c in cands if c[0] >= SIMILAR_MIN), reverse=True)[:SIMILAR_PRS]
    if not cands:
        return ""
    lines = [SIMILAR_HEAD]
    for sim, k in cands:
        lines.append(f"Pull request #{k[1]} (diff similarity {sim:.2f}):")
        lines.extend(_finding_line(g) for g, _ in emb.gold[k][:3])
    return "\n".join(lines)


def cluster(vectors: np.ndarray, cos: float = CLUSTER_COS) -> list[list[int]]:
    """Greedy grouping: each vector joins the nearest group whose centroid is within `cos`, else starts one."""
    cents: list[np.ndarray] = []
    members: list[list[int]] = []
    for i, v in enumerate(vectors):
        best, best_c = -1, cos
        for j, c in enumerate(cents):
            s = float(v @ _unit(c))
            if s >= best_c:
                best, best_c = j, s
        if best < 0:
            cents.append(v.copy())
            members.append([i])
        else:
            cents[best] = cents[best] + v
            members[best].append(i)
    return members


def theme_rules(
    findings: list[tuple[tuple[str, int], dict[str, Any], np.ndarray]],
    ask: Callable[[str], str],
) -> list[str]:
    """Rules for a repository from its earlier findings: groups of at least `CLUSTER_MIN_FINDINGS` from at least
    `CLUSTER_MIN_PRS` pull requests, the biggest `MAX_RULES`, each written by `ask` (NONE: left out)."""
    if len(findings) < MIN_HISTORY:
        return []
    groups = cluster(np.array([v for _, _, v in findings]))
    groups = [
        g for g in groups if len(g) >= CLUSTER_MIN_FINDINGS and len({findings[i][0] for i in g}) >= CLUSTER_MIN_PRS
    ]
    rules: list[str] = []
    for g in sorted(groups, key=len, reverse=True)[:MAX_RULES]:
        sample = "\n".join(f"- {' '.join(str(findings[i][1]['text']).split())[:FINDING_CHARS]}" for i in g[:6])
        ans = ask(f"{RULE_PROMPT}\n\n{sample}").strip().strip('"')
        if ans and ans.upper().rstrip(".") != "NONE" and len(ans) < 400 and ans not in rules:
            rules.append(ans)
    return rules


def month_start(t: datetime.datetime) -> datetime.datetime:
    return t.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def themes_hint(rules: list[str]) -> str:
    return "" if not rules else THEMES_HEAD + "\n" + "\n".join(f"{i}. {r}" for i, r in enumerate(rules, 1))


def write_hints(
    out_dir: Path,
    kinds: list[str],
    targets: dict[tuple[str, int], dict[str, Any]],
    created: dict[tuple[str, int], datetime.datetime],
    emb: Embeddings,
    ask: Callable[[str], str],
    cache: dict[str, list[str]],
) -> dict[str, int]:
    """Write the hint files of each kind for every pull request in `targets`; returns how many pull requests got one.
    `cache` holds the written rules by "repo|cutoff" so a month's rule set is written once (and reused on a rerun)."""
    made = dict.fromkeys(kinds, 0)
    for key in sorted(targets):
        repo, number = key
        if key not in created:
            continue
        for kind in kinds:
            if kind == "similar":
                text = similar_hint(key, created, emb)
            elif kind == "themes":
                cutoff = month_start(created[key])
                earlier = [
                    (k, g, v)
                    for k, items in emb.gold.items()
                    if k[0] == repo and k in created and created[k] < cutoff
                    for g, v in items
                ]
                # the key carries a fingerprint of the findings, so re-judged or added findings write fresh rules
                finger = hashlib.sha256("\n".join(sorted(str(g) for _, g, _ in earlier)).encode()).hexdigest()[:10]
                ck = f"{repo}|{cutoff.date()}|{finger}"
                if ck not in cache:
                    cache[ck] = theme_rules(earlier, ask)
                text = themes_hint(cache[ck])
            else:
                raise ValueError(f"unknown hint kind {kind!r}: use one of {', '.join(KINDS)}")
            p = hint_path(out_dir, kind, repo, number)
            if text:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
                made[kind] += 1
            elif p.exists():
                p.unlink()
    return made


def asker(client: llm.LlmClient, model: str) -> Callable[[str], str]:
    def ask(prompt: str) -> str:
        return client.complete(
            llm.LlmRequest(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=200,
                app="strata-agent-hints",
            )
        ).text

    return ask


def load_cache(path: Path) -> dict[str, list[str]]:
    return json.loads(path.read_text()) if path.exists() else {}
