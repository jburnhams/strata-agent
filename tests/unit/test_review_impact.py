"""`review-data impact`: the reviews of pull requests that drew an ability beside those that did not."""

import datetime
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.models import AgentRun, PipelineRun, PrReview, RdFile, RdPr, RdReviewRun, RunEvent
from strataagent.reviewdata import impact

T0 = datetime.datetime(2026, 12, 20, tzinfo=datetime.UTC)


def review(
    s: Session,
    number: int,
    share: int,
    drew: bool,
    *,
    calls: int = 0,
    tokens: int = 1000,
    name: str = "Query",
    applies: bool | None = None,
) -> None:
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
    context: dict[str, object] = {"tool_shares": {name: share}, "tool_draws": {name: drew}}
    if applies is not None:
        context["tool_applies"] = {name: applies}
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


def test_a_note_by_file_kind_is_compared_only_where_it_could_be_shown(db_session: Session) -> None:
    review(db_session, 1, 50, True, name="TestsNote", applies=True)
    review(db_session, 2, 50, False, name="TestsNote", applies=True)
    review(db_session, 3, 50, True, name="TestsNote", applies=False)
    # Older runs did not record it: the stored files say, and with none stored the review is left out.
    for number in (4, 5):
        review(db_session, number, 50, False, name="TestsNote")
    pr = RdPr(
        repo="ada/app",
        number=4,
        title="t",
        author="ada",
        author_is_bot=False,
        state="MERGED",
        draft=False,
        created=T0,
        head_sha="a" * 40,
        base_ref="main",
        additions=1,
        deletions=0,
        changed_files=1,
        commits=1,
        body_chars=0,
        labels_json="[]",
        features_json="{}",
        features_version="f",
        github_updated=T0,
        collected=T0,
    )
    pr.files_fetched = True
    db_session.add(pr)
    db_session.flush()
    db_session.add(RdFile(pr_id=pr.id, path="tests/test_x.py", status="modified", additions=1, deletions=0))
    db_session.flush()
    table = impact.rows(db_session, since=T0)
    assert [(r["name"], r["arm"], r["reviews"]) for r in table] == [("TestsNote", "on", 1), ("TestsNote", "off", 2)]
    # Rows left from the head before, not yet fetched again, say nothing either.
    pr.files_fetched = False
    db_session.flush()
    table = impact.rows(db_session, since=T0)
    assert [(r["name"], r["arm"], r["reviews"]) for r in table] == [("TestsNote", "on", 1), ("TestsNote", "off", 1)]
    pr.files_fetched = True
    # Stored files of a later head say nothing about the head that was reviewed.
    pr.head_sha = "b" * 40
    db_session.flush()
    table = impact.rows(db_session, since=T0)
    assert [(r["name"], r["arm"], r["reviews"]) for r in table] == [("TestsNote", "on", 1), ("TestsNote", "off", 1)]
    # An older run's own opening message says what it was shown.
    run = db_session.scalars(select(AgentRun).order_by(AgentRun.id.desc())).first()
    assert run is not None
    opening = "<changed_files>\nM tests/test_y.py (+1 -0)\n</changed_files>"
    run.spec_json = json.dumps({**json.loads(run.spec_json), "initial_user_message": opening})
    db_session.flush()
    table = impact.rows(db_session, since=T0)
    assert [(r["name"], r["arm"], r["reviews"]) for r in table] == [("TestsNote", "on", 1), ("TestsNote", "off", 2)]
