"""Regression coverage for durable attempt dispositions and provider-evidence completeness."""

import argparse
import datetime
import json
from unittest.mock import patch

import pytest
from sqlalchemy.orm import Session

from strataagent import engine, pipeline_observation, pipelines
from strataagent.models import AgentRun, PipelineRun, PrReview, RdReviewRun
from strataagent.reviewdata import cli, decomposition, evaluation
from strataagent.tools import make_complete_tool
from tests.unit.test_engine import FakeLlm
from tests.unit.test_review_compare import _weighted


@pytest.mark.parametrize(("error", "disposition"), [("task interrupted", "interrupted"), ("provider down", "failed")])
def test_tolerated_worker_outcome_matches_its_disposition(db_session: Session, error: str, disposition: str) -> None:
    stage = pipelines.AgentStage(
        "review",
        build_spec=lambda _d: engine.RunSpec(model="m", priority="normal", initial_user_message="review"),
        build_tools=lambda _d: pipelines.ToolGroup([make_complete_tool()]),
        tolerate=True,
    )
    pipe = pipelines.Pipeline("review", [stage])
    # A normal-priority stage parks as a batch job; the run then fails (or is interrupted) before the pipeline resumes.
    started = pipelines.start_pipeline(db_session, pipe, {}, llm_client=FakeLlm())
    assert started.status == "waiting"
    from sqlalchemy import select

    run = db_session.scalars(select(AgentRun)).one()
    engine.fail_run(db_session, run.id, error, failure_kind=None if disposition == "interrupted" else "infra_failure")
    if disposition == "interrupted":
        state = json.loads(run.state_json)
        state["interrupted_attempt"] = {"server": "test", "tool": "complete", "task_id": "old"}
        run.state_json = json.dumps(state)
    db_session.commit()

    result = pipelines.advance_pipeline(db_session, started.id, pipe, llm_client=FakeLlm())
    (attempt,) = pipeline_observation.read(json.loads(result.state_json)).attempts
    assert attempt.disposition == disposition
    assert attempt.result is not None
    assert attempt.result.value["tolerated"] is False
    assert attempt.tolerated is False
    assert result.status == "failed"
    assert json.loads(result.output_json or "{}")["outcome"]["tolerated"] is False


def _no_agent_attempt(db_session: Session, number: int) -> None:
    now = datetime.datetime(2026, 12, 21, tzinfo=datetime.UTC)
    pipe = PipelineRun(
        pipeline_name="review",
        status="done",
        current_stage=0,
        input_json=json.dumps(
            {"rct_eligible": True, "review_assignment": _weighted(number, "eligible_unsettled", (75, 25))}
        ),
        state_json="{}",
        output_json="{}",
        created=now,
        updated=now,
    )
    db_session.add(pipe)
    db_session.flush()
    review = PrReview(
        repo="octo/app",
        number=number,
        head_sha=str(number) * 40,
        status="done",
        created=now,
        updated=now,
        pipeline_run_id=pipe.id,
    )
    db_session.add(review)
    db_session.flush()
    db_session.add(
        RdReviewRun(
            pr_review_id=review.id,
            repo=review.repo,
            number=number,
            head_sha=review.head_sha,
            config_id="reserved#1",
            created=now,
            features_json="{}",
            features_version="f2",
            config_json=json.dumps({"rct_eligible": True, "terminal": True, "settled": True, "usage_complete": True}),
            status="done",
            findings_total=0,
            findings_posted=0,
            tokens_in=0,
            tokens_out=0,
            cache_read=0,
            turns=0,
            cost_usd=0,
            list_cost_usd=0,
            seconds=1.0,
        )
    )


def test_no_agent_history_is_incomplete_service_evidence_not_a_healthy_provider(db_session: Session) -> None:
    _no_agent_attempt(db_session, 1)
    db_session.commit()
    (row,) = decomposition.outcome_rows(db_session, since="2026-01-01")
    assert row["service_evidence_observed"] == 0
    assert row["service_evidence_status"] == "incomplete"
    report = evaluation.evaluate_sampled(db_session, decomposition.sampled(db_session, since="2026-01-01"))["normal"]
    assert sum(item.evidence_observed for item in report.service_failure_incompatibilities) == 0
    assert {item.status for item in report.service_failure_incompatibilities} == {"incomplete"}


def test_unassignable_exclusions_survive_an_empty_sampled_report(
    db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    now = datetime.datetime(2026, 12, 21, tzinfo=datetime.UTC)
    for number, created in [(1, datetime.datetime(2025, 12, 1, tzinfo=datetime.UTC)), (2, now)]:
        review = PrReview(
            repo="octo/app", number=number, head_sha=str(number) * 40, status="done", created=created, updated=created
        )
        db_session.add(review)
        db_session.flush()
        db_session.add(
            RdReviewRun(
                pr_review_id=review.id,
                repo=review.repo,
                number=number,
                head_sha=review.head_sha,
                config_id=f"excluded#{number}",
                created=created,
                config_json=json.dumps({"rct_eligible": False}),
                features_json="{}",
                features_version="f2",
                status="done",
                findings_total=0,
                findings_posted=0,
                tokens_in=0,
                tokens_out=0,
                cache_read=0,
                turns=0,
                cost_usd=0,
                list_cost_usd=0,
                seconds=None,
            )
        )
    db_session.commit()
    args = argparse.Namespace(
        since="2026-01-01", ours="strata-agent", third=None, by_size=False, json=True, sampled=True
    )
    with patch.object(cli.db, "session") as session:
        session.return_value.__enter__.return_value = db_session
        assert cli.cmd_compare(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["sampled_attempts"] == 0
    assert report["cohorts"] == []
    assert report["excluded_attempts"] == 1
