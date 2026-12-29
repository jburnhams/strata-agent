"""The runs that send a model its own thinking back, beside those that do not (`strata-agent thinking`, docs/thinking.md).

A row is one kind of work on one model, so that a difference between its two arms is not a difference in what they were given. Only models that
returned thinking to some run in the window are counted: for the others (an ACP agent keeps its own conversation) the two arms are the same thing.
Which runs count is never decided by what a run itself did, since that is what the arm may have changed."""

import datetime
import json
from collections import defaultdict
from statistics import fmean
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent.engine import TERMINAL_STATUSES
from strataagent.models import AgentRun


class Arm(ApiModel):
    """The finished runs of one arm; each figure is a mean per run."""

    runs: int
    done: int  # how many ended `done`
    turns: float
    tokens_in: float
    cache_read: float
    tokens_out: float
    list_cost_usd: float
    findings: float | None  # over the runs that reported a list of them (reviews)
    carried: int  # runs with at least one request that did carry thinking


class Row(ApiModel):
    template: str
    model: str
    on: Arm | None
    off: Arm | None


class Report(ApiModel):
    days: int
    on: int  # runs made in the window, any model and state
    off: int
    rows: list[Row]


def _arm(runs: list[AgentRun]) -> Arm | None:
    if not runs:
        return None
    outcomes = [cast(dict[str, Any], json.loads(r.outcome_json or "null") or {}) for r in runs]
    found = [len(cast(list[Any], o["findings"])) for o in outcomes if isinstance(o.get("findings"), list)]
    return Arm(
        runs=len(runs),
        done=sum(r.status == "done" for r in runs),
        turns=fmean(r.turns for r in runs),
        tokens_in=fmean(r.tokens_in for r in runs),
        cache_read=fmean(r.cache_read for r in runs),
        tokens_out=fmean(r.tokens_out for r in runs),
        list_cost_usd=fmean(r.cost_usd if r.list_cost_usd is None else r.list_cost_usd for r in runs),
        findings=fmean(found) if found else None,
        carried=sum(r.thinking_sent > 0 for r in runs),
    )


def report(s: Session, *, days: int = 14) -> Report:
    since = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=days)
    window = (AgentRun.created >= since, AgentRun.resend_thinking.is_not(None))
    drawn = select(AgentRun.resend_thinking, func.count()).where(*window).group_by(AgentRun.resend_thinking)
    made: dict[bool | None, int] = {row[0]: row[1] for row in s.execute(drawn)}
    thinks = select(AgentRun.resolved_model).where(*window, AgentRun.thinking_returned > 0)
    groups: dict[tuple[str, str], dict[bool, list[AgentRun]]] = defaultdict(lambda: {True: [], False: []})
    for run in s.scalars(
        select(AgentRun).where(
            *window, AgentRun.status.in_(TERMINAL_STATUSES), AgentRun.resolved_model.in_(thinks.distinct())
        )
    ):
        groups[run.template_name, run.resolved_model or ""][bool(run.resend_thinking)].append(run)
    rows = [
        Row(template=template, model=model, on=_arm(arms[True]), off=_arm(arms[False]))
        for (template, model), arms in sorted(groups.items())
    ]
    return Report(days=days, on=made.get(True, 0), off=made.get(False, 0), rows=rows)


def text(r: Report) -> str:
    lines = [f"runs made in the last {r.days} days: {r.on} send thinking back, {r.off} do not"]
    if not r.rows:
        return "\n".join([*lines, "no finished run on a model that returned any thinking yet"])
    lines.append("means per finished run, on the models that returned thinking to some run:")
    lines.append(
        f"{'':5} {'runs':>5} {'done':>5} {'turns':>6} {'in':>9} {'cached':>9} {'out':>8} {'list $':>8} {'findings':>8} {'carried':>7}"
    )
    for row in r.rows:
        lines.append(f"{row.template} on {row.model}")
        for name, a in (("on", row.on), ("off", row.off)):
            if a is None:
                lines.append(f"  {name:3} none")
                continue
            findings = "-" if a.findings is None else f"{a.findings:.2f}"
            lines.append(
                f"  {name:3} {a.runs:5d} {a.done:5d} {a.turns:6.1f} {a.tokens_in:9.0f} {a.cache_read:9.0f} {a.tokens_out:8.0f}"
                f" {a.list_cost_usd:8.4f} {findings:>8} {a.carried:7d}"
            )
    return "\n".join(lines)
