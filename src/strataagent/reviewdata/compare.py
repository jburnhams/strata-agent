"""`review-data compare`: the review configurations used on real pull requests side by side, from the store alone.

One row per arm: the model asked for (an alternative drawn per pull request, `review/choice.py`), the model that served it (a group answers with
a model; a fallback shows up here), and the tool shares/reveal drawn. For each arm: how many reviews and pull requests, how many failed, the
time, turns and cost of the ones that finished, the findings our review posted, and, on the same pull requests and the same head commits, the
findings third-party reviewers left (CodeRabbit, cubic, ...) and how many of ours were resolved. It replaces a benchmark run with what real
reviews already produced: pull requests differ in size, so a row also shows the mean changed lines, and `--pairs` lists the pull requests
where two arms were both used (the same pull request on two heads is the only fair pairing the draw allows)."""

import json
import statistics
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.models import RdItem, RdPr, RdReviewRun

OURS = "strata-agent"  # the login our reviews are posted under (`rd_items.reviewer`)


def arm_of(config_json: str) -> tuple[str, str, str]:
    """(model asked for, model that served it, tool options drawn) of one review's stored configuration."""
    try:
        cfg: dict[str, Any] = json.loads(config_json)
    except ValueError:
        return ("?", "?", "")
    served = cfg.get("resolved_models")
    extras = [f"{k}={cfg[k]}" for k in ("tool_shares", "tool_reveal") if cfg.get(k)]
    return (str(cfg.get("model", "?")), str(served) if served else "?", " ".join(extras))


@dataclass
class Arm:
    key: tuple[str, str, str]
    runs: int = 0
    failed: int = 0  # failed or stale: the review did not finish
    prs: set[tuple[str, int]] = field(default_factory=lambda: set())
    seconds: list[float] = field(default_factory=lambda: [])
    turns: list[int] = field(default_factory=lambda: [])
    list_usd: list[float] = field(default_factory=lambda: [])
    posted: list[int] = field(default_factory=lambda: [])
    found: list[int] = field(default_factory=lambda: [])
    lines: list[int] = field(default_factory=lambda: [])
    third: list[int] = field(default_factory=lambda: [])  # third-party findings on the same head, per finished run
    ours_items: int = 0
    ours_resolved: int = 0


def _mean(xs: Iterable[float]) -> float | None:
    v = list(xs)
    return sum(v) / len(v) if v else None


SIZES = ((100, "<100 lines"), (500, "100-499"), (2000, "500-1999"))


def size_band(lines: int) -> str:
    for limit, name in SIZES:
        if lines < limit:
            return name
    return "2000+"


def build(
    s: Session, *, since: datetime, ours: str = OURS, third: set[str] | None = None, by_size: bool = False
) -> list[Arm]:
    """The arms of the reviews created since `since`, ordered by number of reviews. `by_size` splits each arm by the pull request's changed
    lines (pull requests differ in size by orders of magnitude, and the largest are reviewed in several runs, so a plain mean mixes them)."""
    runs = list(s.scalars(select(RdReviewRun).where(RdReviewRun.created >= since).order_by(RdReviewRun.id)))
    prs = {(p.repo, p.number): p for p in s.scalars(select(RdPr))}
    pr_ids = {p.id: key for key, p in prs.items()}
    items: dict[tuple[str, int, str], list[RdItem]] = defaultdict(list)
    for it in s.scalars(select(RdItem).where(RdItem.cls == "finding")):
        key = pr_ids.get(it.pr_id)
        if key is not None:
            items[(key[0], key[1], it.commit_sha)].append(it)
    arms: dict[tuple[str, str, str], Arm] = {}
    for r in runs:
        pr = prs.get((r.repo, r.number))
        key = arm_of(r.config_json)
        if by_size:
            key = (
                key[0],
                key[1],
                " ".join(x for x in (key[2], size_band(pr.additions + pr.deletions) if pr else "?") if x),
            )
        arm = arms.setdefault(key, Arm(key))
        arm.runs += 1
        arm.prs.add((r.repo, r.number))
        if r.status != "done":
            arm.failed += 1
            continue
        if r.seconds is not None:
            arm.seconds.append(float(r.seconds))
        arm.turns.append(r.turns)
        arm.list_usd.append(float(r.list_cost_usd))
        arm.posted.append(r.findings_posted)
        arm.found.append(r.findings_total)
        if pr is not None:
            arm.lines.append(pr.additions + pr.deletions)
        here = items.get((r.repo, r.number, r.head_sha), [])
        arm.third.append(sum(1 for i in here if i.reviewer != ours and (third is None or i.reviewer in third)))
        mine = [i for i in here if i.reviewer == ours]
        arm.ours_items += len(mine)
        arm.ours_resolved += sum(1 for i in mine if i.resolved)
    return sorted(arms.values(), key=lambda a: (a.key[2] if by_size else "", -a.runs))


def rows(arms: list[Arm]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for a in arms:
        done = a.runs - a.failed
        out.append(
            {
                "model": a.key[0],
                "served_by": a.key[1],
                "tools": a.key[2],
                "reviews": a.runs,
                "prs": len(a.prs),
                "failed": a.failed,
                "median_minutes": round(statistics.median(a.seconds) / 60, 1) if a.seconds else None,
                "turns": _round(_mean(a.turns), 1),
                "list_usd": _round(_mean(a.list_usd), 3),
                "found": _round(_mean(a.found), 2),
                "posted": _round(_mean(a.posted), 2),
                "third_party": _round(_mean(a.third), 2),
                "resolved_share": round(a.ours_resolved / a.ours_items, 2) if a.ours_items else None,
                "changed_lines": _round(_mean(a.lines), 0),
                "finished": done,
            }
        )
    return out


def _round(x: float | None, n: int) -> float | None:
    return None if x is None else round(x, n)


def render(table: list[dict[str, Any]]) -> str:
    head = (
        f"{'model asked':<34}{'served by':<26}{'tools':<22}{'rev':>4}{'PRs':>4}{'fail':>5}"
        f"{'min':>6}{'turns':>6}{'$list':>7}{'found':>6}{'posted':>7}{'3rd':>6}{'resolved':>9}{'lines':>7}"
    )
    lines = [head]

    def f(v: Any, w: int, pct: bool = False) -> str:
        if v is None:
            return "-".rjust(w)
        return (f"{v:.0%}" if pct else f"{v:g}").rjust(w)

    for r in table:
        lines.append(
            f"{r['model'][:33]:<34}{r['served_by'][:25]:<26}{r['tools'][:21]:<22}{r['reviews']:>4}{r['prs']:>4}{r['failed']:>5}"
            f"{f(r['median_minutes'], 6)}{f(r['turns'], 6)}{f(r['list_usd'], 7)}{f(r['found'], 6)}{f(r['posted'], 7)}"
            f"{f(r['third_party'], 6)}{f(r['resolved_share'], 9, True)}{f(r['changed_lines'], 7)}"
        )
    lines.append(
        "min = median minutes; turns/$list/found/posted/3rd are means per finished review; 3rd = findings others left on the same head "
        "(inline threads only); resolved = share of our inline findings the author resolved; lines = mean added+deleted."
    )
    return "\n".join(lines)


def since_default() -> datetime:
    return datetime(2026, 12, 16, 13, 40, tzinfo=UTC)  # the day the split of `review_model` went live
