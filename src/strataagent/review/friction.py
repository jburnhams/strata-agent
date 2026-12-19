"""What went wrong on the way to a review, and how often it was tried again: tool, model-call and agent errors with their retries.

Summed from the agent runs of a review's pipeline run, from the digest each run records when it ends (`engine.RunDigest`) and from the runs
themselves: an agent error is a run that failed, an agent retry is a second (or later) run of the same stage. The status comment says it in
one line and the Reviews list carries the numbers, so a review that finished "clean" after six failed reads reads as what it was."""

import json
from collections import Counter
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent.models import AgentRun


class Friction(ApiModel):
    tool_calls: int = 0
    tool_errors: int = 0
    tool_retries: int = 0
    llm_errors: int = 0
    llm_retries: int = 0
    agent_errors: int = 0
    agent_retries: int = 0

    @property
    def errors(self) -> int:
        return self.tool_errors + self.llm_errors + self.agent_errors

    @property
    def retries(self) -> int:
        return self.tool_retries + self.llm_retries + self.agent_retries

    def line(self) -> str:
        """`Errors (retries): tool 6 (2), model 1 (3), agent 0 (0)`: always said, so a clean run says so too."""
        return (
            "Errors (retries): "
            f"tool {self.tool_errors} ({self.tool_retries}), model {self.llm_errors} ({self.llm_retries}), "
            f"agent {self.agent_errors} ({self.agent_retries})"
        )


@dataclass
class _Row:
    pipeline_run_id: int
    stage: str
    status: str
    outcome_json: str | None


def friction_by_pipeline(s: Session, pipeline_run_ids: list[int]) -> dict[int, Friction]:
    """The friction of each pipeline run, from its agent runs. Pipelines with no run are absent."""
    if not pipeline_run_ids:
        return {}
    rows = [
        _Row(cast(int, r[0]), r[1] or f"run{r[4]}", r[2], r[3])
        for r in s.execute(
            select(
                AgentRun.pipeline_run_id, AgentRun.stage_name, AgentRun.status, AgentRun.outcome_json, AgentRun.id
            ).where(AgentRun.pipeline_run_id.in_(pipeline_run_ids))
        ).all()
    ]
    totals: dict[int, Friction] = {}
    stages: dict[int, Counter[str]] = {}
    for r in rows:
        f = totals.setdefault(r.pipeline_run_id, Friction())
        stages.setdefault(r.pipeline_run_id, Counter())[r.stage] += 1
        if r.status == "failed":
            f.agent_errors += 1
        digest: dict[str, Any] = {}
        if r.outcome_json:
            try:
                outcome: Any = json.loads(r.outcome_json)
                digest = (
                    cast(dict[str, Any], cast(dict[str, Any], outcome).get("digest") or {})
                    if isinstance(outcome, dict)
                    else {}
                )
            except ValueError:
                digest = {}
        for name in ("tool_calls", "tool_errors", "tool_retries", "llm_errors", "llm_retries"):
            setattr(f, name, getattr(f, name) + int(digest.get(name) or 0))
    for pid, counts in stages.items():
        totals[pid].agent_retries = sum(n - 1 for n in counts.values())
    return totals


def friction_of(s: Session, pipeline_run_id: int) -> Friction:
    return friction_by_pipeline(s, [pipeline_run_id]).get(pipeline_run_id, Friction())
