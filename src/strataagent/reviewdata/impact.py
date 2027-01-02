"""`review-data impact`: what each ability on trial changed, from live reviews.

Every ability tried on a share of reviews (`review_tool_shares`, `review/shares.py`) is drawn per pull request by a hash, so the reviews that got
it and those that did not are comparable without a benchmark. For each name with a share the finished reviews made while it had one are split by
what their pull request drew (`tool_draws` in the runs' context) and summed as `compare.py` sums an arm, plus what the runs' events say: how often
the tool was called and failed, and the problems the reviewers reported. Reviews from before a name had a share are left out."""

import json
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.models import AgentRun, ProblemReport, PrReview, RdFile, RdPr, RdReviewRun, RunEvent
from strataagent.review import kindnotes, shares
from strataagent.reviewdata import compare

ON, OFF = "on", "off"


def _object(text: str | None) -> dict[str, Any]:
    try:
        data: Any = json.loads(text or "{}")
    except ValueError:
        return {}
    return cast(dict[str, Any], data) if isinstance(data, dict) else {}


def _contexts(s: Session, since: datetime) -> list[tuple[int, dict[str, Any], str]]:
    """Each review run since then: its pipeline run, its spec's context and its opening message."""
    query = select(AgentRun.pipeline_run_id, AgentRun.spec_json).where(
        AgentRun.pipeline_run_id.is_not(None), AgentRun.created >= since
    )
    out: list[tuple[int, dict[str, Any], str]] = []
    for pid, spec in s.execute(query):
        decoded = _object(spec)
        context = decoded.get("context")
        if pid is not None and isinstance(context, dict):
            out.append((pid, cast(dict[str, Any], context), str(decoded.get("initial_user_message") or "")))
    return out


def drawn(
    s: Session, since: datetime, contexts: list[tuple[int, dict[str, Any], str]] | None = None
) -> dict[int, dict[str, bool]]:
    """`pr_reviews` id -> {name: drawn on} for every name that had a share above 0 when its runs were made."""
    by_pipeline: dict[int, dict[str, bool]] = defaultdict(dict)
    for pid, c, _ in _contexts(s, since) if contexts is None else contexts:
        shares = cast(dict[str, Any], c.get("tool_shares") or {})
        draws = cast(dict[str, Any], c.get("tool_draws") or {})
        for name, share in shares.items():
            if share and name in draws:
                by_pipeline[pid][name] = bool(by_pipeline[pid].get(name)) or bool(draws[name])
    reviews = select(PrReview.id, PrReview.pipeline_run_id).where(PrReview.pipeline_run_id.is_not(None))
    return {rid: by_pipeline[pid] for rid, pid in s.execute(reviews) if pid in by_pipeline}


def could_not_show(
    s: Session, since: datetime, contexts: list[tuple[int, dict[str, Any], str]] | None = None
) -> dict[int, set[str]]:
    """`pr_reviews` id -> the names (as the setting spells them) that could have changed nothing there: a note for a kind of file the
    pull request does not have. Runs record it; for older ones the files listed in their opening message say, else the stored files
    while they are still those of the head reviewed, and with none of these the review is left out too."""
    notes = {shares.key(n): n for n in kindnotes.NOTES}
    recorded: dict[int, dict[str, bool]] = defaultdict(dict)
    shared: dict[int, set[str]] = defaultdict(set)
    for pid, c, opening in _contexts(s, since) if contexts is None else contexts:
        if "tool_applies" not in c and "<changed_files>" in opening:  # what it was shown, from before that was recorded
            c = {**c, "tool_applies": kindnotes.could_show(kindnotes.changed_paths(opening))}
        shared[pid] |= {n for n in cast(dict[str, Any], c.get("tool_shares") or {}) if shares.key(n) in notes}
        for name, could in cast(dict[str, Any], c.get("tool_applies") or {}).items():
            key = shares.key(name)
            recorded[pid][key] = recorded[pid].get(key, False) or bool(could)
    out: dict[int, set[str]] = {}
    stored: dict[tuple[str, int, str], dict[str, bool]] = {}
    reviews = select(PrReview.id, PrReview.pipeline_run_id, PrReview.repo, PrReview.number, PrReview.head_sha).where(
        PrReview.pipeline_run_id.is_not(None)
    )
    for rid, pid, repo, number, head in s.execute(reviews):
        if pid is None:
            continue
        for name in shared.get(pid, set()):
            could = recorded.get(pid, {}).get(shares.key(name))
            if could is None:
                if (repo, number, head) not in stored:
                    paths = select(RdFile.path).join(RdPr, RdPr.id == RdFile.pr_id)
                    found = list(
                        s.scalars(
                            paths.where(
                                RdPr.repo == repo, RdPr.number == number, RdPr.head_sha == head, RdPr.files_fetched
                            )
                        )
                    )
                    stored[repo, number, head] = {shares.key(n): v for n, v in kindnotes.could_show(found).items()}
                could = stored[repo, number, head][shares.key(name)]
            if not could:
                out.setdefault(rid, set()).add(name)
    return out


def _events(s: Session, pipelines: set[int]) -> dict[int, Counter[tuple[str, str]]]:
    """pipeline run -> counts of (`call` | `error` | `problem`, tool name or '')."""
    out: dict[int, Counter[tuple[str, str]]] = defaultdict(Counter)
    ids = sorted(pipelines)
    for start in range(0, len(ids), 500):
        part = AgentRun.pipeline_run_id.in_(ids[start : start + 500])
        events = (
            select(AgentRun.pipeline_run_id, RunEvent.kind, RunEvent.payload_json)
            .join(RunEvent, RunEvent.run_id == AgentRun.id)
            .where(part, RunEvent.kind.in_(("tool_call", "tool_result")))
        )
        for pid, kind, payload in s.execute(events):
            p = _object(payload)
            if pid is None:
                continue
            if kind == "tool_call":
                out[pid]["call", str(p.get("name") or "")] += 1
            elif p.get("is_error") is True:
                out[pid]["error", str(p.get("name") or "")] += 1
        problems = select(AgentRun.pipeline_run_id).join(ProblemReport, ProblemReport.run_id == AgentRun.id).where(part)
        for pid in s.scalars(problems):
            if pid is not None:
                out[pid]["problem", ""] += 1
    return out


def rows(s: Session, *, since: datetime, by_size: bool = False, only: str = "") -> list[dict[str, Any]]:
    """One row per (name, on/off[, size]): `compare.rows`' measures, then tokens and what the events say."""
    contexts = _contexts(s, since)
    draws = drawn(s, since, contexts)
    inapplicable = could_not_show(s, since, contexts)

    def keys(r: RdReviewRun) -> list[tuple[str, str, str]]:
        return [
            (name, ON if got else OFF, "")
            for name, got in draws.get(r.pr_review_id, {}).items()
            if (not only or name == only) and name not in inapplicable.get(r.pr_review_id, set())
        ]

    arms = compare.build(s, since=since, by_size=by_size, keys=keys)
    events = _events(s, {p for a in arms for p in a.pipelines})
    tokens: dict[int, int] = {}
    for rid, total, status in s.execute(
        select(RdReviewRun.pr_review_id, RdReviewRun.tokens_in, RdReviewRun.status).where(RdReviewRun.created >= since)
    ):
        if status == "done":
            tokens[rid] = total
    review_of = {r.pipeline_run_id: r.id for r in s.execute(select(PrReview.pipeline_run_id, PrReview.id))}
    out: list[dict[str, Any]] = []
    for arm, row in zip(arms, compare.rows(arms), strict=True):
        name, side = arm.key[0], arm.key[1]
        counts: Counter[tuple[str, str]] = Counter()
        for p in arm.pipelines:
            counts.update(events.get(p, Counter()))
        n = max(1, len(arm.pipelines))
        read = [tokens[rid] for p in arm.pipelines if (rid := review_of.get(p)) in tokens]
        out.append(
            {
                "name": name,
                "arm": side,
                **{k: v for k, v in row.items() if k not in ("model", "served_by", "tools")},
                "tokens_in": round(sum(read) / len(read)) if read else None,
                "calls": round(counts["call", name] / n, 2),
                "call_errors": counts["error", name],
                "tool_errors": round(sum(v for (kind, _), v in counts.items() if kind == "error") / n, 2),
                "problems": counts["problem", ""],
            }
        )
    return sorted(out, key=lambda r: (r["name"], r["size"], r["arm"] != ON))


def render(table: list[dict[str, Any]]) -> str:
    cols: list[tuple[str, str, int]] = [
        ("name", "name", 16),
        ("arm", "arm", 4),
        ("size", "size", 9),
        ("reviews", "rev", 5),
        ("failed", "fail", 5),
        ("median_minutes", "min", 6),
        ("turns", "turns", 7),
        ("tokens_in", "tok k", 7),
        ("list_usd", "$list", 7),
        ("found", "found", 6),
        ("posted", "posted", 7),
        ("acted_share", "acted", 6),
        ("acted_known", "of", 4),
        ("compactions", "compact", 8),
        ("switches", "switch", 7),
        ("calls", "calls", 6),
        ("call_errors", "cerr", 5),
        ("tool_errors", "terr", 6),
        ("problems", "probs", 6),
    ]
    lines = ["".join(head.ljust(w) if i < 3 else head.rjust(w) for i, (_, head, w) in enumerate(cols))]
    for r in table:
        cells: list[str] = []
        for i, (key, _, w) in enumerate(cols):
            v = r.get(key)
            if v is None:
                text = "-"
            elif key == "acted_share":
                text = f"{v:.0%}"
            elif key == "tokens_in":
                text = f"{v / 1000:.0f}"
            else:
                text = str(v)
            cells.append(text[: w - 1].ljust(w) if i < 3 else text.rjust(w))
        lines.append("".join(cells))
    lines.append(
        "on/off = what the pull request drew; turns/tok k/$list/found/posted are means per finished review, min a median; acted = share of our "
        "inline findings whose code changed before the merge (merged pull requests only: `of`); calls = that tool's calls per review, cerr = its "
        "failed calls, terr = failed calls of any tool per review, probs = problem reports. Pull requests are drawn by hash, but with few reviews "
        "the two sides still differ by chance: read it once each side has a few dozen."
    )
    return "\n".join(lines)
