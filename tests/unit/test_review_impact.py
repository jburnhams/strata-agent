"""`review-data impact`: the reviews of pull requests that drew an ability beside those that did not."""

import datetime
import json

from sqlalchemy.orm import Session

from strataagent.models import AgentRun, PipelineRun, PrReview, RdReviewRun, RunEvent
from strataagent.reviewdata import impact

T0 = datetime.datetime(2026, 12, 20, tzinfo=datetime.UTC)


def review(s: Session, number: int, share: int, drew: bool, *, calls: int = 0, tokens: int = 1000) -> None:
    pipeline = PipelineRun(
        pipeline_name="github.pr-review",
        status="done",
        current_stage=0,
        input_json="{}",
        output_json=None,
        state_json="{}",
        created=T0,
        updated=T0,
    )
    s.add(pipeline)
    s.flush()
    context = {"tool_shares": {"Query": share}, "tool_draws": {"Query": drew}}
    run = AgentRun(
        template_name="github.pr-review",
        template_version=1,
        status="done",
        priority="high",
        model="m",
        resolved_model=None,
        spec_json=json.dumps({"context": context}),
        state_json="{}",
        pending_llm_job_id=None,
        parent_run_id=None,
        pipeline_run_id=pipeline.id,
        stage_name="review",
        created=T0,
        updated=T0,
    )
    s.add(run)
    s.flush()
    for seq in range(calls):
        for kind, payload in (
            ("tool_call", {"name": "Query"}),
            ("tool_result", {"name": "Query", "is_error": not seq}),
        ):
            s.add(RunEvent(run_id=run.id, seq=seq * 2, kind=kind, payload_json=json.dumps(payload), created=T0))
    row = PrReview(
        repo="ada/app",
        number=number,
        head_sha="a" * 40,
        status="done",
        created=T0,
        updated=T0,
        pipeline_run_id=pipeline.id,
    )
    s.add(row)
    s.flush()
    s.add(
        RdReviewRun(
            pr_review_id=row.id,
            repo="ada/app",
            number=number,
            head_sha="a" * 40,
            config_id="c",
            created=T0,
            config_json="{}",
            features_json="{}",
            features_version="f",
            status="done",
            findings_total=2,
            findings_posted=1,
            tokens_in=tokens,
            tokens_out=1,
            cache_read=0,
            turns=4,
            cost_usd=0.0,
            list_cost_usd=0.0,
        )
    )
    s.flush()


def test_each_share_is_split_by_what_the_pull_request_drew(db_session: Session) -> None:
    review(db_session, 1, 25, True, calls=3, tokens=2000)
    review(db_session, 2, 25, False, tokens=6000)
    review(db_session, 3, 0, False, tokens=9000)  # before the trial: in neither side
    table = impact.rows(db_session, since=T0)
    assert [(r["name"], r["arm"], r["reviews"], r["tokens_in"]) for r in table] == [
        ("Query", "on", 1, 2000),
        ("Query", "off", 1, 6000),
    ]
    assert (table[0]["calls"], table[0]["call_errors"], table[0]["turns"], table[0]["found"]) == (3.0, 1, 4.0, 2.0)
    assert impact.rows(db_session, since=T0, only="other") == []
    assert "Query" in impact.render(table)
