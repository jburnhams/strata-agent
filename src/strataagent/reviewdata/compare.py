"""`review-data compare`: the review configurations used on real pull requests side by side, from the store alone.

One row per arm: the model asked for (an alternative drawn per pull request, `review/choice.py`), the model that served it (a group answers with
a model; a fallback shows up here), and the tool shares/reveal drawn. For each arm: how many reviews and pull requests, how many failed, the
time, turns and cost of the ones that finished, the findings our review posted, and, on the same pull requests and the same head commits, the
findings third-party reviewers left (CodeRabbit, cubic, ...) and how many of ours were resolved. It replaces a benchmark run with what real
reviews already produced: pull requests differ in size, so a row also shows the mean changed lines, and `--pairs` lists the pull requests
where two arms were both used (the same pull request on two heads is the only fair pairing the draw allows)."""

import json
import re
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent.models import AgentRun, PrReview, RdItem, RdPr, RdReviewRun
from strataagent.reviewdata.acted import acted_on

OURS = "strata-agent"  # the login our reviews are posted under (`rd_items.reviewer`)


def arm_of(config_json: str) -> tuple[str, str, str]:
    """(model asked for, model that served it, tool options drawn) of one review's stored configuration."""
    try:
        cfg: dict[str, Any] = json.loads(config_json)
    except ValueError:
        return ("?", "?", "")
    served = cfg.get("resolved_models")
    extras = [
        f"{k}={_label(cfg[k])}"
        for k in ("tool_shares", "tool_reveal", "context_cope", "context_restarts")
        if cfg.get(k) not in (None, "", {})
    ]
    return (str(cfg.get("model", "?")), str(served) if served else "?", " ".join(extras))


def _label(value: Any) -> str:
    """A stored tool option as one short label: a dictionary of shares is `History:100,Grep:50`, anything else as it is."""
    if isinstance(value, dict):
        return ",".join(f"{k}:{v}" for k, v in sorted(cast(dict[str, Any], value).items()))
    return str(value)


def parse_since(raw: str) -> datetime:
    """An ISO date or time as UTC: a time with an offset is converted, one without is taken as UTC."""
    when = datetime.fromisoformat(raw)
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


@dataclass
class Arm:
    key: tuple[
        str, str, str, str
    ]  # model asked for, model that served it, tool options, size band ('' unless split by size)
    runs: int = 0
    failed: int = 0  # the review ended failed
    stale: int = 0  # the head moved while it ran: nothing posted, and no fault of the arm
    errors: int = (
        0  # agent runs of these reviews that ended in an error (each one is an attempt that did not give an answer)
    )
    retried: int = 0  # of those, the ones a later attempt recovered: the review finished after them
    error_kinds: dict[str, int] = field(default_factory=lambda: {})
    prs: set[tuple[str, int]] = field(default_factory=lambda: set())
    seconds: list[float] = field(default_factory=lambda: [])
    turns: list[int] = field(default_factory=lambda: [])
    list_usd: list[float] = field(default_factory=lambda: [])
    posted: list[int] = field(default_factory=lambda: [])
    found: list[int] = field(default_factory=lambda: [])
    lines: list[int] = field(default_factory=lambda: [])
    third: list[int] = field(default_factory=lambda: [])  # third-party findings on the same head, per finished run
    peaks: list[int] = field(
        default_factory=lambda: []
    )  # the largest request of each finished review that recorded one
    compactions: list[int] = field(default_factory=lambda: [])
    switches: list[int] = field(default_factory=lambda: [])
    ours_items: int = 0
    ours_resolved: int = 0
    ours_known: int = 0  # of ours, on merged pull requests: whether the code changed is known (acted.py)
    ours_acted: int = 0
    ours_claimed: int = 0  # resolved, yet the code did not change
    pipelines: list[int] = field(
        default_factory=lambda: []
    )  # the pipeline runs of these reviews (`impact.py` reads their events)


def _mean(xs: Iterable[float]) -> float | None:
    v = list(xs)
    return sum(v) / len(v) if v else None


_KINDS = (
    ("quota", re.compile(r"reserve is|the call is not made|quota", re.IGNORECASE)),
    ("outage", re.compile(r"(?:HTTP|API|answered) (?:429|5\d\d)\b|not reachable|restarted", re.IGNORECASE)),
    ("empty answer", re.compile(r"empty response", re.IGNORECASE)),
    ("context", re.compile(r"context|too long|overflow", re.IGNORECASE)),
)


def error_kind(outcome_json: str | None) -> str:
    """What an agent run's error was: a quota refusal, an outage of the provider, an empty answer, a context overflow, or other."""
    try:
        data: Any = json.loads(outcome_json or "{}")
    except ValueError:
        data = {}
    err = str(cast(dict[str, Any], data).get("error", "")) if isinstance(data, dict) else ""
    for name, rx in _KINDS:
        if rx.search(err):
            return name
    return "other"


SIZES = ((100, "<100 lines"), (500, "100-499"), (2000, "500-1999"))


def size_band(lines: int) -> str:
    for limit, name in SIZES:
        if lines < limit:
            return name
    return "2000+"


def build(
    s: Session,
    *,
    since: datetime,
    ours: str = OURS,
    third: set[str] | None = None,
    by_size: bool = False,
    keys: Callable[[RdReviewRun], list[tuple[str, str, str]]] | None = None,
) -> list[Arm]:
    """The arms of the reviews created since `since`, ordered by number of reviews. `by_size` splits each arm by the pull request's changed
    lines (pull requests differ in size by orders of magnitude, and the largest are reviewed in several runs, so a plain mean mixes them).
    `keys` replaces the arms a review belongs to (several, or none): `impact.py` uses it to split by what each pull request drew."""
    runs = list(s.scalars(select(RdReviewRun).where(RdReviewRun.created >= since).order_by(RdReviewRun.id)))
    prs = {(p.repo, p.number): p for p in s.scalars(select(RdPr))}
    pr_ids = {p.id: key for key, p in prs.items()}
    items: dict[tuple[str, int, str], list[RdItem]] = defaultdict(list)
    for it in s.scalars(select(RdItem).where(RdItem.cls == "finding", RdItem.kind == "inline")):
        key = pr_ids.get(it.pr_id)
        if key is not None:
            items[(key[0], key[1], it.commit_sha)].append(it)
    pipeline_of = {rid: pid for rid, pid in s.execute(select(PrReview.id, PrReview.pipeline_run_id)) if pid is not None}
    broken: dict[int, list[str]] = defaultdict(
        list
    )  # pipeline run -> the error kind of each agent run of it that failed
    for pid, outcome in s.execute(
        select(AgentRun.pipeline_run_id, AgentRun.outcome_json).where(
            AgentRun.status == "failed", AgentRun.pipeline_run_id.is_not(None)
        )
    ):
        if pid is not None:
            broken[int(pid)].append(error_kind(outcome))
    arms: dict[tuple[str, str, str, str], Arm] = {}
    for r in runs:
        pr = prs.get((r.repo, r.number))
        band = (size_band(pr.additions + pr.deletions) if pr else "?") if by_size else ""
        for named in keys(r) if keys is not None else [arm_of(r.config_json)]:
            key = (*named, band)
            arm = arms.setdefault(key, Arm(key))
            if r.pr_review_id in pipeline_of:
                arm.pipelines.append(pipeline_of[r.pr_review_id])
            arm.runs += 1
            arm.prs.add((r.repo, r.number))
            for kind in broken.get(pipeline_of.get(r.pr_review_id, -1), []):
                arm.errors += 1
                arm.error_kinds[kind] = arm.error_kinds.get(kind, 0) + 1
                if r.status == "done":
                    arm.retried += 1
            if r.status != "done":
                if r.status == "stale":
                    arm.stale += 1
                else:
                    arm.failed += 1
                continue
            if r.seconds is not None:
                arm.seconds.append(float(r.seconds))
            arm.turns.append(r.turns)
            if r.peak_context is not None:
                arm.peaks.append(r.peak_context)
                arm.compactions.append(r.compactions or 0)
                arm.switches.append(r.switches or 0)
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
            known = [i for i in mine if acted_on(i) is not None]
            arm.ours_known += len(known)
            arm.ours_acted += sum(1 for i in known if acted_on(i))
            arm.ours_claimed += sum(1 for i in known if not acted_on(i) and i.resolved)
    return sorted(arms.values(), key=lambda a: (a.key[3], -a.runs))


def rows(arms: list[Arm]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for a in arms:
        done = a.runs - a.failed - a.stale
        out.append(
            {
                "model": a.key[0],
                "served_by": a.key[1],
                "tools": a.key[2],
                "size": a.key[3],
                "reviews": a.runs,
                "prs": len(a.prs),
                "failed": a.failed,
                "stale": a.stale,
                "errors": a.errors,
                "retried": a.retried,
                "error_kinds": dict(sorted(a.error_kinds.items(), key=lambda kv: -kv[1])),
                "median_minutes": round(statistics.median(a.seconds) / 60, 1) if a.seconds else None,
                "turns": _round(_mean(a.turns), 1),
                "list_usd": _round(_mean(a.list_usd), 3),
                "found": _round(_mean(a.found), 2),
                "posted": _round(_mean(a.posted), 2),
                "third_party": _round(_mean(a.third), 2),
                "resolved_share": round(a.ours_resolved / a.ours_items, 2) if a.ours_items else None,
                "acted_share": round(a.ours_acted / a.ours_known, 2) if a.ours_known else None,
                "claimed_share": round(a.ours_claimed / a.ours_known, 2) if a.ours_known else None,
                "acted_known": a.ours_known,
                "changed_lines": _round(_mean(a.lines), 0),
                "peak_context": round(statistics.median(a.peaks)) if a.peaks else None,
                "compactions": _round(_mean(a.compactions), 2),
                "switches": _round(_mean(a.switches), 2),
                "finished": done,
            }
        )
    return out


def _round(x: float | None, n: int) -> float | None:
    return None if x is None else round(x, n)


def render(table: list[dict[str, Any]]) -> str:
    head = (
        f"{'model asked':<32}{'served by':<24}{'tools':<26}{'size':<10}{'rev':>4}{'PRs':>4}{'fail':>5}{'stale':>6}{'err':>4}{'retry':>6}"
        f"{'min':>6}{'turns':>6}{'$list':>7}{'found':>6}{'posted':>7}{'3rd':>6}{'acted':>7}{'of':>4}{'claimed':>8}{'lines':>7}{'peak k':>7}{'compact':>8}{'switch':>7}"
    )
    lines = [head]

    def f(v: Any, w: int, pct: bool = False) -> str:
        if v is None:
            return "-".rjust(w)
        return (f"{v:.0%}" if pct else f"{v:g}").rjust(w)

    for r in table:
        lines.append(
            f"{r['model'][:31]:<32}{r['served_by'][:23]:<24}{r['tools'][:25]:<26}{r['size'][:9]:<10}{r['reviews']:>4}{r['prs']:>4}"
            f"{r['failed']:>5}{r['stale']:>6}{r['errors']:>4}{r['retried']:>6}"
            f"{f(r['median_minutes'], 6)}{f(r['turns'], 6)}{f(r['list_usd'], 7)}{f(r['found'], 6)}{f(r['posted'], 7)}"
            f"{f(r['third_party'], 6)}{f(r['acted_share'], 7, True)}{r['acted_known']:>4}{f(r['claimed_share'], 8, True)}{f(r['changed_lines'], 7)}"
            f"{f(None if r['peak_context'] is None else round(r['peak_context'] / 1000), 7)}{f(r['compactions'], 8)}{f(r['switches'], 7)}"
        )
    lines.append(
        "fail = reviews that ended failed; stale = the head moved first; err = agent runs that ended in an error; retry = errors a later "
        "attempt recovered. min = median minutes; turns/$list/found/posted/3rd are means per finished review; 3rd = findings others left "
        "on the same head (inline threads only); acted = share of our inline findings whose code changed before the merge, of the ones on merged pull requests; claimed = share resolved with no change to the code; lines = mean added+deleted of the pull request as last collected. peak k = median largest request in thousands of tokens; compact/switch = mean per review of history compactions and model switches (reviews that recorded them)."
    )
    return "\n".join(lines)


def review_ids(s: Session, *, since: datetime, model: str, served_by: str, tools: str = "", size: str = "") -> set[int]:
    """The `pr_reviews` ids of one arm (the row `rows` shows for these values): what the Reviews page filters on when a row is clicked."""
    lines = {(p.repo, p.number): p.additions + p.deletions for p in s.scalars(select(RdPr))} if size else {}
    found: set[int] = set()
    for r in s.scalars(select(RdReviewRun).where(RdReviewRun.created >= since)):
        if arm_of(r.config_json) != (model, served_by, tools):
            continue
        if size:
            n = lines.get((r.repo, r.number))
            if (size_band(n) if n is not None else "?") != size:
                continue
        found.add(r.pr_review_id)
    return found


def since_default() -> datetime:
    return datetime(2026, 12, 16, 13, 40, tzinfo=UTC)  # the day the split of `review_model` went live


class ArmRow(ApiModel):
    """One row of `rows`, as `GET /api/reviews/arms` sends it (the Arms page)."""

    model: str
    served_by: str
    tools: str
    size: str
    reviews: int
    finished: int
    prs: int
    failed: int
    stale: int
    errors: int
    retried: int
    error_kinds: dict[str, int]
    median_minutes: float | None
    turns: float | None
    list_usd: float | None
    found: float | None
    posted: float | None
    third_party: float | None
    resolved_share: float | None
    acted_share: float | None
    claimed_share: float | None
    acted_known: int
    changed_lines: float | None
    peak_context: int | None
    compactions: float | None
    switches: float | None
