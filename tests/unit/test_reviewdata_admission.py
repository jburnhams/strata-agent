"""One durable review attempt: admission and outcome invariants without model calls."""

import datetime
import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import engine
from strataagent.models import AgentRun, PipelineRun, PrReview, RdReviewRun
from strataagent.review import dispatcher, policy
from strataagent.review.pipeline import ReviewRuntime, build_pipeline
from strataagent.reviewdata import live
from tests.unit.test_review_data import node
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import runtime


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return make_remote(tmp_path)


def _row(number: int = 1) -> PrReview:
    now = datetime.datetime.now(datetime.UTC)
    return PrReview(
        repo="octo/app", number=number, head_sha="a" * 40, base_sha="b" * 40,
        status="running", created=now, updated=now,
    )  # fmt: skip


def _reserved_input(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> tuple[ReviewRuntime, dict[str, Any]]:
    rt = runtime(
        http_server,
        remote,
        tmp_path,
        profile_options=("normal", "extended"),
        profile_weights=(0, 100),
        log_review_data=True,
    )
    return rt, policy.seal(rt, {"repo": "octo/app", "number": 1, "head_sha": "a" * 40}, admission="eligible_unsettled")


def test_disabled_recording_creates_no_pipeline_reservation(
    db_session: Session, http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    row = _row()
    db_session.add(row)
    db_session.flush()
    _, input_json = _reserved_input(http_server, remote, tmp_path)
    assert live.record_admission(db_session, row, input_json, enabled=False) is None
    assert list(db_session.scalars(select(RdReviewRun))) == []
    row.status = "done"
    assert live.record_review(db_session, row, runtime(http_server, remote, tmp_path), usage=None, seconds=None) is None
    assert live.settle_review(db_session, row, runtime(http_server, remote, tmp_path), usage=None, seconds=None) is None


def test_explicit_ineligibility_and_outcome_fields_survive_the_selected_profile_name(
    db_session: Session, http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    _, input_json = _reserved_input(http_server, remote, tmp_path)
    assignment = policy.assignment_of(input_json)
    assert assignment is not None
    assert assignment.profile == "extended"
    explicit = {**input_json, "rct_eligible": False}
    row = _row()
    db_session.add(row)
    db_session.flush()
    recorded = live.record_admission(db_session, row, explicit)
    assert recorded is not None
    config = json.loads(recorded.config_json)
    assert (config["rct_eligible"], config["outside_rct_why"]) == (False, "eligible_unsettled")
    stored = db_session.scalars(select(PipelineRun)).one_or_none()  # reservation is independent of a made-up model turn
    assert stored is None


def test_an_admitted_pipeline_preserves_its_original_input(
    db_session: Session, http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    rt, input_json = _reserved_input(http_server, remote, tmp_path)
    row = _row()
    db_session.add(row)
    db_session.flush()
    pipeline = dispatcher.reserve_admission_pipeline(
        db_session, rt, row, {**input_json, "rct_eligible": True}, pipeline=build_pipeline(rt)
    )
    recorded = db_session.scalars(select(RdReviewRun)).one()
    assert recorded.config_id == f"reserved#{row.id}"
    assert recorded.seconds is None
    config = json.loads(recorded.config_json)
    assert config["pipeline_input"] == {**input_json, "rct_eligible": True}
    assert config["rct_eligible"] is True
    assert config["reserved"] is True
    assert config["usage_complete"] is False
    assert not config.get("settled")
    other = _row(2)
    db_session.add(other)
    db_session.flush()
    with pytest.raises(ValueError, match="linked"):
        live.link_pipeline_run(db_session, other, pipeline)
    with pytest.raises(ValueError, match="cohort"):
        live.record_admission(db_session, row, {**input_json, "review_assignment": None})
    same = live.record_admission(db_session, row, {**input_json, "rct_eligible": True})
    assert same is not None
    assert same.id == recorded.id


def test_a_legacy_runtime_without_new_profile_attributes_keeps_its_configuration() -> None:
    class Legacy:
        model, passes, max_comments, diff_format, min_confidence = "m", 1, 15, "numbered", "medium"
        numbered_tools, max_turns, enforce_size = True, 40, True
        max_cost_usd, post_reviews, post_clean = 3.0, False, False

    config = live.config_of(Legacy())
    assert "review_profile" not in config
    assert "review_profile_options" not in config
    assert live.config_id(config) == live.config_id(live.config_of(Legacy()))


def test_a_failed_attempt_without_a_call_has_unknown_usage(
    db_session: Session, http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    rt = runtime(http_server, remote, tmp_path)
    stored = node(1, headRefOid="a" * 40)
    for _ in range(2):
        http_server.route("POST", "/graphql", {"data": {"repository": {"pullRequest": stored}}})
    for path in ("src/app.py", "tests/test_app.py", "uv.lock"):
        http_server.route("GET", "/repos/octo/app/pulls/1/files", [{"filename": path}])
    input_json = policy.seal(rt, {"repo": "octo/app", "number": 1}, admission="legacy_admission")
    row = _row()
    pipeline = PipelineRun(
        pipeline_name="review", status="failed", current_stage=1,
        input_json=json.dumps({"repo": "octo/app", "number": 1}),
        state_json=json.dumps({"data": input_json, "active_run_id": None}),
        output_json=None, created=datetime.datetime.now(datetime.UTC), updated=datetime.datetime.now(datetime.UTC),
    )  # fmt: skip
    db_session.add_all([row, pipeline])
    db_session.flush()
    row.pipeline_run_id = pipeline.id
    row.status = "failed"
    live.record_admission(db_session, row, input_json)
    settled = live.settle_review(db_session, row, rt, usage=None, seconds=None)
    assert settled is not None
    config = json.loads(settled.config_json)
    assert config["usage_complete"] is False
    assert config["settled"] is True
    assert settled.turns == 0
    now = datetime.datetime.now(datetime.UTC)
    created = settled.created if settled.created.tzinfo else settled.created.replace(tzinfo=datetime.UTC)
    assert created <= now
    assert list(db_session.scalars(select(AgentRun))) == []


def test_settled_usage_is_monotonic_and_a_missing_frozen_pipeline_is_not_rebuilt(
    db_session: Session, http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    rt, input_json = _reserved_input(http_server, remote, tmp_path)
    admitted = {**input_json, "rct_eligible": True}
    row = _row()
    db_session.add(row)
    db_session.flush()
    reserved = live.record_admission(db_session, row, admitted)
    assert reserved is not None
    assert live.record_review(db_session, row, rt, usage=None, seconds=None) is reserved
    config = json.loads(reserved.config_json)
    config.update({"settled": True, "usage_complete": True})
    reserved.config_json = json.dumps(config)
    db_session.commit()
    row.status = "done"
    assert live.record_review(db_session, row, rt, usage=None, seconds=None) is reserved
    assert live.record_admission(db_session, row, admitted) is reserved
    with pytest.raises(ValueError, match="settled attempt"):
        live.record_admission(db_session, row, {**admitted, "rct_eligible": False})

    missing = _row(2)
    missing.pipeline_run_id = 999_999
    missing.status = "done"
    with pytest.raises(ValueError, match="frozen pipeline is missing"):
        live.record_review(db_session, missing, rt, usage=None, seconds=None)


def test_configuration_freezes_drawn_tools_and_ignores_malformed_legacy_context(
    db_session: Session, http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    rt = runtime(
        http_server,
        remote,
        tmp_path,
        tool_shares_alts=[{"Grep": 0}, {"Grep": 100}],
        tool_reveal_alts=[{"Grep": "brief"}, {"Grep": "full"}],
        context_cope_alts=["off", "compact"],
        context_route=True,
    )
    first = live.config_of(rt, "octo/app", 1)
    assert first == live.config_of(rt, "octo/app", 1)  # this PR's independent option draws are stable
    assert first["context_cope"] in ("off", "compact")
    assert first["context_route"] is True
    assert first["tool_shares"] in ({"Grep": 0}, {"Grep": 100})
    assert first["tool_reveal"] in ({"Grep": "brief"}, {"Grep": "full"})

    now = datetime.datetime.now(datetime.UTC)
    pipeline = PipelineRun(
        pipeline_name="review", status="done", current_stage=1, input_json="{}", state_json="{}",
        output_json="{}", created=now, updated=now,
    )  # fmt: skip
    db_session.add(pipeline)
    db_session.flush()
    run = engine.create_run(
        db_session,
        engine.RunSpec(model="requested-model", initial_user_message="old"),
        pipeline_run_id=pipeline.id,
        stage_name="review",
    )
    run.spec_json, run.state_json = "not JSON", "also not JSON"
    db_session.commit()
    assert live.context_of_review(db_session, pipeline.id) == {
        "model": "requested-model",
        "cope": None,
        "peak": None,
        "compactions": 0,
        "switches": 0,
    }


def test_terminal_review_requires_real_unless_already_settled(
    db_session: Session, http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    rt = runtime(http_server, remote, tmp_path)
    unlinked = _row(1)
    unlinked.status = "failed"
    db_session.add(unlinked)
    db_session.flush()
    assert live.terminal_review(db_session, unlinked, rt, {}) is False
    missing = _row(3)
    missing.id = 999_999
    missing.status = "failed"
    missing.pipeline_run_id = 999_999
    # This transient legacy row names a lost pipeline without violating the migrated FK by persisting it.
    with pytest.raises(ValueError, match="lost its durable pipeline"):
        live.terminal_review(db_session, missing, rt, {})

    settled = _row(2)
    db_session.add(settled)
    db_session.flush()
    sealed = policy.seal(rt, {"repo": settled.repo, "number": settled.number}, admission="legacy_admission")
    recorded = live.record_admission(db_session, settled, sealed)
    assert recorded is not None
    config = json.loads(recorded.config_json)
    config.update({"settled": True, "terminal": True, "usage_complete": True})
    recorded.config_json = json.dumps(config)
    settled.status = "failed"
    assert live.terminal_review(db_session, settled, rt, {}) is True  # terminal evidence is monotonic


def test_historical_terminal_run_creates_its_first_review_data_row(
    db_session: Session, http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    rt = runtime(http_server, remote, tmp_path, context_route=True, context_cope="compact")
    stored = node(1, headRefOid="a" * 40)
    for _ in range(2):
        http_server.route("POST", "/graphql", {"data": {"repository": {"pullRequest": stored}}})
    for path in ("src/app.py", "tests/test_app.py", "uv.lock"):
        http_server.route("GET", "/repos/octo/app/pulls/1/files", [{"filename": path}])
    frozen = policy.seal(rt, {"repo": "octo/app", "number": 1}, admission="legacy_admission")
    now = datetime.datetime.now(datetime.UTC)
    pipeline = PipelineRun(
        pipeline_name="github.pr-review", status="done", current_stage=1,
        input_json=json.dumps(frozen), state_json=json.dumps({"data": frozen}),
        output_json="{}", created=now, updated=now,
    )  # fmt: skip
    row = _row()
    row.status = "done"
    db_session.add_all([pipeline, row])
    db_session.flush()
    row.pipeline_run_id = pipeline.id
    run = engine.create_run(
        db_session,
        engine.RunSpec(model="routed-model", initial_user_message="review"),
        pipeline_run_id=pipeline.id,
        stage_name="review",
    )
    run.status = "done"
    run.resolved_model = "served-model"
    run.spec_json = json.dumps({"nested": {"context_cope": "compact"}})
    run.state_json = json.dumps({"messages": [], "ctx_peak": 12_345})
    run.turns, run.tokens_in, run.tokens_out, run.cost_usd = 1, 10, 5, 0.25
    db_session.commit()

    recorded = live.record_review(db_session, row, rt, usage=dispatcher._usage(db_session, row), seconds=2.0)
    assert recorded is not None
    assert db_session.scalars(select(RdReviewRun)).one().id == recorded.id
    config = json.loads(recorded.config_json)
    assert (config["terminal"], config["settled"], config["usage_complete"]) == (True, True, True)
    assert config["reserved"] is False
    assert (config["model"], config["context_cope"], config["context_route"]) == (
        "routed-model",
        "compact",
        True,
    )
    assert config["resolved_models"] == "served-model"
    assert recorded.peak_context == 12_345
    assert recorded.cost_usd == 0.25


def test_resume_admission_requires_and_restores_the_retained_pipeline(
    db_session: Session, http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    rt, sealed = _reserved_input(http_server, remote, tmp_path)
    missing = _row(1)
    db_session.add(missing)
    db_session.flush()
    with pytest.raises(ValueError, match="no durable pipeline to resume"):
        dispatcher.resume_admission_pipeline(db_session, rt, missing)

    reserved = dispatcher.reserve_admission_pipeline(
        db_session, rt, missing, {**sealed, "rct_eligible": True}, pipeline=build_pipeline(rt)
    )
    changed = runtime(
        http_server,
        remote,
        tmp_path,
        profile_options=("normal", "extended"),
        profile_weights=(100, 0),
        max_comments=1,
        log_review_data=True,
    )
    restored, resumed, inherited = dispatcher.resume_admission_pipeline(db_session, changed, missing)
    assert resumed.id == reserved.id
    assert resumed.input_json == json.dumps(inherited, sort_keys=True)
    assert (restored.passes, restored.max_comments) == (2, None)
    assert json.loads(resumed.input_json)["review_assignment"]["profile"] == "extended"
    saved = db_session.scalars(select(RdReviewRun)).one()
    assert json.loads(saved.config_json)["pipeline_input"] == inherited
