"""Why an authoring run ended without a result (agent-design spec/keel/tools-and-agents.md §4k clause 8): one class for every
ending that is not `done`, set by the harness from recorded facts where it can and otherwise the author's word. It says
which fault to fix first and never changes what passes."""

import json
from typing import Any, Literal, cast, get_args

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from strataagent.models import AgentRun, ProblemReport, RunEvent

EndingReason = Literal[
    "source_fault",  # the owning application, a generator or a source is wrong
    "wanted",  # something it needs does not exist
    "readers_disagree",
    "check_could_not_run",
    "limit",  # turns, tokens, time or spend
    "harness_fault",
    "stopped_by_person",
]
REASONS: tuple[str, ...] = get_args(EndingReason)
EndingBy = Literal["harness", "author", "backfill"]
BROKEN_AFTER = 2  # a reader that could not run this many times in a row lets the author give up


def classify(s: DbSession, run: AgentRun, broken: dict[str, int]) -> tuple[str, str] | None:
    """(reason, "harness" or "author") for a finished run that is not `done`; None for one that is, or has no fact and
    no word to go by."""
    if run.status == "done":
        return None
    outcome = cast(dict[str, Any], json.loads(run.outcome_json) if run.outcome_json else {})
    error = str(outcome.get("error") or "")
    if error == "gate_cancelled":
        return "stopped_by_person", "harness"
    hit = select(RunEvent.id).where(RunEvent.run_id == run.id, RunEvent.kind.in_(("budget_stop", "context_overflow")))
    if run.status == "budget_exhausted" or error == "context_overflow" or s.scalars(hit.limit(1)).first() is not None:
        return "limit", "harness"
    if any(n >= BROKEN_AFTER for n in broken.values()):
        return "check_could_not_run", "harness"
    if asked := _asked_for(s, run, outcome):
        return asked, "harness"
    if error or outcome.get("failure_kind"):
        return "harness_fault", "harness"
    if outcome.get("reason") in REASONS:
        return str(outcome["reason"]), "author"
    return None


def _asked_for(s: DbSession, run: AgentRun, outcome: dict[str, Any]) -> str:
    """An open want or change request this run filed: a generator fault is the source's, anything else is missing."""
    reports = s.scalars(
        select(ProblemReport).where(
            ProblemReport.run_id == run.id,
            ProblemReport.status == "open",
            ProblemReport.subject_name.startswith("generator:"),
        )
    )
    problems = [r.problem for r in reports]
    if problems:
        return "source_fault" if any(p.startswith("[fault]") for p in problems) else "wanted"
    proposals = cast(list[dict[str, Any]], outcome.get("spun_off") or [])
    return "wanted" if any(p.get("blocks_this") for p in proposals) else ""
