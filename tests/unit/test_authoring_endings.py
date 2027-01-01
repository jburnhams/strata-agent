"""Every authoring ending that is not `done` records why (agent-design §4k clause 8), from facts first."""

import datetime
import importlib
import json
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent.authoring import endings
from strataagent.models import AgentRun, ProblemReport, RunEvent


def _run(s: Session, status: str, **outcome: Any) -> AgentRun:
    run = AgentRun(
        template_name="authoring",
        template_version=1,
        status=status,
        priority="normal",
        model="m",
        resolved_model=None,
        spec_json="{}",
        state_json="{}",
        pending_llm_job_id=None,
        parent_run_id=None,
        pipeline_run_id=None,
        stage_name=None,
        outcome_json=json.dumps(outcome),
    )
    s.add(run)
    s.flush()
    return run


@pytest.mark.parametrize(
    ("status", "outcome", "broken", "expected"),
    [
        ("done", {}, {}, None),
        ("failed", {"error": "gate_cancelled"}, {}, ("stopped_by_person", "harness")),
        ("budget_exhausted", {"error": "budget_exhausted"}, {}, ("limit", "harness")),
        ("failed", {"error": "context_overflow"}, {}, ("limit", "harness")),
        ("blocked", {"reason": "wanted"}, {"judge": 2}, ("check_could_not_run", "harness")),
        ("failed", {"error": "boom", "failure_kind": "infra_failure"}, {}, ("harness_fault", "harness")),
        ("blocked", {"spun_off": [{"blocks_this": True}], "reason": "source_fault"}, {}, ("wanted", "harness")),
        ("blocked", {"reason": "readers_disagree"}, {"judge": 1}, ("readers_disagree", "author")),
        ("failed", {"reason": "something else"}, {}, None),
    ],
)
def test_the_reason_comes_from_facts_then_the_author(
    db_session: Session, status: str, outcome: dict[str, Any], broken: dict[str, int], expected: tuple[str, str] | None
) -> None:
    assert endings.classify(db_session, _run(db_session, status, **outcome), broken) == expected


def test_a_budget_stop_the_run_outlived_is_still_a_limit(db_session: Session) -> None:
    run = _run(db_session, "blocked", reason="readers_disagree")
    now = datetime.datetime.now(datetime.UTC)
    db_session.add(RunEvent(run_id=run.id, seq=1, kind="budget_stop", payload_json="{}", created=now))
    db_session.flush()
    assert endings.classify(db_session, run, {}) == ("limit", "harness")


@pytest.mark.parametrize(("problem", "expected"), [("[fault] wrong", "source_fault"), ("[option] none", "wanted")])
def test_an_open_generator_request_says_which_side_is_wrong(db_session: Session, problem: str, expected: str) -> None:
    run = _run(db_session, "blocked")
    db_session.add(
        ProblemReport(
            run_id=run.id,
            template_name="authoring",
            subject_kind="capability",
            subject_name="generator:x@1",
            priority="blocker",
            problem=problem,
            expected="it",
            status="resolved" if expected == "wanted" else "open",  # answered since or not, it was why the run ended
        )
    )
    db_session.flush()
    assert endings.classify(db_session, run, {}) == (expected, "harness")


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        ([{"is_error": True, "record": {"broken": 2}}], "check_could_not_run"),
        ([{"is_error": True, "record": {"broken": 2}}, {"is_error": False, "record": {"broken": 0}}], None),
    ],
)
def test_the_backfill_counts_a_reader_only_while_it_stays_broken(
    db_session: Session, results: list[dict[str, Any]], expected: str | None
) -> None:
    migration = importlib.import_module("strataagent.migrations.20261231_7c1e4a9b2f60_authoring_ending_reason")
    run = _run(db_session, "blocked")
    now = datetime.datetime.now(datetime.UTC)
    for seq, result in enumerate(results):
        payload = json.dumps({"name": "judge", **result})
        db_session.add(RunEvent(run_id=run.id, seq=seq, kind="tool_result", payload_json=payload, created=now))
    db_session.flush()
    row = SimpleNamespace(id=0, run_id=run.id, status="blocked", outcome_json="{}")
    assert migration._reason(db_session.connection(), row) == expected
