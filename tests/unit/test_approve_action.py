"""Approve-action gates (second gate slice): a yes starts a fresh run with no transcript; anything else resumes."""

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import artifacts, clarify, engine, worker
from strataagent.models import AgentRun, ClarifyGate, PipelineRun
from tests.unit.test_clarify import ScriptedLlm, call, tools

ACTION = {
    "operation": "push",
    "target": "origin/main",
    "steps": "git push origin HEAD:main",
    "staged_paths": ["notes.md"],
}


def ask_approval(db_session: Session, tmp_path: Path) -> tuple[AgentRun, ScriptedLlm]:
    fake = ScriptedLlm([call("AskUser", "a1", kind="approve", question="Push the fix?", action=ACTION)])
    run = engine.create_run(
        db_session, engine.RunSpec(initial_user_message="Fix the typo", ask_user=True, system_prompt="be careful")
    )
    out = engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    return out, fake


def approve(db_session: Session, gate_id: int, **extra: object) -> clarify.ClarifyRecord:
    gate = db_session.get_one(ClarifyGate, gate_id)
    return clarify.reply(
        db_session,
        gate_id,
        clarify.ClarifyReply(bound_digest=gate.bound_digest, **{"option_id": "approve", **extra}),  # pyright: ignore[reportArgumentType]
    )


def test_an_approval_parks_the_run_with_fixed_options_and_the_action(db_session: Session, tmp_path: Path):
    run, _ = ask_approval(db_session, tmp_path)
    assert run.status == "waiting_human"
    [gate] = clarify.list_for_run(db_session, run.id)
    assert gate.kind == "approve_action"
    assert [(o.id, o.label) for o in gate.options] == [("approve", "Approve"), ("decline", "Decline")]
    assert gate.action is not None
    assert (gate.action.target, gate.action.staged_paths) == ("origin/main", ["notes.md"])


def test_the_digest_covers_the_action(db_session: Session, tmp_path: Path):
    run, _ = ask_approval(db_session, tmp_path)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert gate.action is not None
    options = gate.options
    other = gate.action.model_copy(update={"target": "origin/other"})
    assert clarify.digest(gate.question, gate.context, options, other) != gate.bound_digest
    assert clarify.digest(gate.question, gate.context, options, gate.action) == gate.bound_digest
    # A clarify digest has no action key, so it is what it was before approvals existed.
    assert clarify.digest("q", "", [], None) == clarify.digest("q", "", [])


def test_a_yes_starts_a_fresh_run_without_the_transcript_and_ends_the_asking_run(db_session: Session, tmp_path: Path):
    run, fake = ask_approval(db_session, tmp_path)
    [gate] = clarify.list_for_run(db_session, run.id)
    done = approve(db_session, gate.id)
    assert done.state == "resolved"
    assert done.execute_run_id is not None

    asking = db_session.get_one(AgentRun, run.id, populate_existing=True)
    assert (asking.status, asking.outcome_json is not None) == ("done", True)
    execute = db_session.get_one(AgentRun, done.execute_run_id)
    assert (execute.status, execute.parent_run_id) == ("queued", run.id)

    fake.responses.append(call("Complete", "c1", status="done", summary="pushed"))
    finished = engine.drive_run(db_session, execute.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    assert finished.status == "done"
    sent = fake.requests[-1].messages
    assert [m["role"] for m in sent] == ["user"]  # no transcript of the asking run
    body = sent[0]["content"]
    assert "Fix the typo" in body
    assert "<target>origin/main</target>" in body
    assert "<path>notes.md</path>" in body
    assert "Push the fix?" not in body
    # The acting run cannot ask for another yes, but keeps the built-ins it needs to act and finish.
    execute_spec = engine.RunSpec.model_validate_json(execute.spec_json)
    assert (execute_spec.ask_user, execute_spec.keel_tools) == (False, True)
    names = {t["function"]["name"] for t in worker.default_tools_for_run(execute).advertised_schemas()}
    assert {"Complete", "Read"} <= names
    assert "AskUser" not in names
    events = [e for e in engine.list_events(db_session, run.id) if e.kind == "gate_resolved"]
    assert events[-1].payload["execute_run_id"] == execute.id


def test_a_decline_a_note_or_a_conditional_yes_resumes_the_asking_run(db_session: Session, tmp_path: Path):
    for extra in ({"option_id": "decline"}, {"text": "yes, but on a branch"}):
        run, _ = ask_approval(db_session, tmp_path)
        [gate] = clarify.list_for_run(db_session, run.id)
        done = approve(db_session, gate.id, **extra)
        assert done.execute_run_id is None
        resumed = db_session.get_one(AgentRun, run.id, populate_existing=True)
        assert resumed.status == "queued"
    assert db_session.scalars(select(AgentRun).where(AgentRun.parent_run_id.is_not(None))).first() is None


def test_a_repeat_of_the_approval_returns_the_same_run(db_session: Session, tmp_path: Path):
    run, _ = ask_approval(db_session, tmp_path)
    [gate] = clarify.list_for_run(db_session, run.id)
    first = approve(db_session, gate.id)
    again = approve(db_session, gate.id)
    assert again.execute_run_id == first.execute_run_id
    assert len(list(db_session.scalars(select(AgentRun).where(AgentRun.parent_run_id == run.id)))) == 1


def test_an_approval_of_a_changed_action_is_refused(db_session: Session, tmp_path: Path):
    run, _ = ask_approval(db_session, tmp_path)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert gate.action is not None
    changed = clarify.digest(
        gate.question, gate.context, gate.options, gate.action.model_copy(update={"target": "prod"})
    )
    with pytest.raises(ValueError, match="no longer open"):
        clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=changed, option_id="approve"))
    assert db_session.get_one(AgentRun, run.id, populate_existing=True).status == "waiting_human"


@pytest.mark.parametrize(
    ("action", "message"),
    [
        ({"operation": "push", "target": "", "steps": "go"}, "target"),
        ({"operation": "push", "target": "   ", "steps": "go"}, "target"),
        ({"operation": "push", "target": "main"}, "steps"),
        (None, "action"),
    ],
)
def test_an_approval_must_name_its_target(
    db_session: Session, tmp_path: Path, action: dict[str, object] | None, message: str
):
    fake = ScriptedLlm(
        [
            call("AskUser", "a1", kind="approve", question="Ok?", **({"action": action} if action else {})),
            call("Complete", "c1", status="done", summary="no"),
        ]
    )
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="go", ask_user=True))
    out = engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    assert out.status == "done"
    assert db_session.scalars(select(ClarifyGate)).first() is None
    result = next(e for e in engine.list_events(db_session, run.id) if e.kind == "tool_result")
    assert message in result.payload["text"]


def test_an_unknown_kind_is_an_error(db_session: Session, tmp_path: Path):
    fake = ScriptedLlm(
        [call("AskUser", "a1", kind="grant", question="x"), call("Complete", "c1", status="done", summary="n")]
    )
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="go", ask_user=True))
    engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    result = next(e for e in engine.list_events(db_session, run.id) if e.kind == "tool_result")
    assert "kind must be" in result.payload["text"]


def test_an_approved_stage_hands_the_stage_to_the_execute_run(db_session: Session, tmp_path: Path):
    import datetime as dt
    import json

    now = dt.datetime.now(dt.UTC)
    pipeline = PipelineRun(
        pipeline_name="p",
        status="running",
        current_stage=0,
        input_json="{}",
        state_json="{}",
        output_json=None,
        created=now,
        updated=now,
    )
    db_session.add(pipeline)
    db_session.flush()
    fake = ScriptedLlm([call("AskUser", "a1", kind="approve", question="Ok?", action=ACTION)])
    run = engine.create_run(
        db_session,
        engine.RunSpec(initial_user_message="go", ask_user=True),
        pipeline_run_id=pipeline.id,
        stage_name="act",
    )
    pipeline.state_json = json.dumps({"active_run_id": run.id})
    out = engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    assert out.status == "waiting_human"
    gate = db_session.scalars(select(ClarifyGate)).one()
    done = approve(db_session, gate.id)
    execute = db_session.get_one(AgentRun, done.execute_run_id)
    assert (execute.pipeline_run_id, execute.stage_name) == (pipeline.id, "act")
    db_session.refresh(pipeline)
    state = json.loads(pipeline.state_json)
    assert state["active_run_id"] == execute.id
    assert state["attempts"] == [run.id, execute.id]
    assert pipeline.status == "running"
    assert worker._superseded(db_session, db_session.get_one(AgentRun, run.id))
    assert not worker._superseded(db_session, execute)


def staged_file(db_session: Session, root: Path, data: bytes = b"the plan") -> str:
    """Stored under the run's own artifact root (not the default), as the engine reads files."""
    ref = artifacts.store_bytes(db_session, data, kind="file", media_type="text/plain", root=root)
    return f"artifact://{ref.sha256}"


def ask_with(db_session: Session, tmp_path: Path, *paths: str) -> AgentRun:
    action = {**ACTION, "staged_paths": list(paths)}
    fake = ScriptedLlm([call("AskUser", "a1", kind="approve", question="Push the fix?", action=action)])
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="Fix the typo", ask_user=True))
    return engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)


def test_an_approval_is_bound_to_the_bytes_of_its_staged_files(db_session: Session, tmp_path: Path):
    ref = staged_file(db_session, tmp_path)
    run = ask_with(db_session, tmp_path, ref)
    [gate] = clarify.list_for_run(db_session, run.id)
    row = db_session.scalars(select(ClarifyGate)).one()
    assert row.inputs_digest is not None
    # The digest is over the files too, so the same action over other bytes is a different question.
    assert gate.bound_digest != clarify.digest(gate.question, gate.context, gate.options, gate.action)
    assert approve(db_session, gate.id).execute_run_id is not None  # unchanged files: the yes goes through


def test_a_yes_over_files_that_changed_is_refused_and_the_question_asked_again(db_session: Session, tmp_path: Path):
    ref = staged_file(db_session, tmp_path)
    run = ask_with(db_session, tmp_path, ref)
    [gate] = clarify.list_for_run(db_session, run.id)
    old_digest = gate.bound_digest
    artifacts.artifact_path(db_session, ref.removeprefix("artifact://"), root=tmp_path).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="approval_inputs_changed"):
        approve(db_session, gate.id)
    [again] = clarify.list_for_run(db_session, run.id)
    assert (again.state, again.bound_digest != old_digest) == ("open", True)
    assert db_session.get_one(AgentRun, run.id, populate_existing=True).status == "waiting_human"
    with pytest.raises(ValueError, match="no longer open"):
        clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=old_digest, option_id="approve"))
    # Seen again, the person approves what is there now.
    fresh = clarify.reply(
        db_session, gate.id, clarify.ClarifyReply(bound_digest=again.bound_digest, option_id="approve")
    )
    assert fresh.execute_run_id is not None


def test_a_missing_staged_file_cannot_be_approved(db_session: Session):
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="go", ask_user=True))
    action = clarify.ClarifyAction(
        operation="push", target="main", steps="push", staged_paths=[f"artifact://{'0' * 64}"]
    )
    with pytest.raises(ValueError, match="does not exist"):
        clarify.open_gate(db_session, run.id, "Push?", "", [], action=action)


def test_a_blob_that_is_gone_is_never_approvable(db_session: Session, tmp_path: Path):
    ref = staged_file(db_session, tmp_path)
    sha = ref.removeprefix("artifact://")
    artifacts.artifact_path(db_session, sha, root=tmp_path).unlink()  # the row stays, the file goes
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="go", ask_user=True))
    action = clarify.ClarifyAction(operation="push", target="main", steps="push", staged_paths=[ref])
    with pytest.raises(ValueError, match="does not exist"):
        clarify.open_gate(db_session, run.id, "Push?", "", [], action=action, artifact_root=tmp_path)


def test_a_file_deleted_between_the_question_and_the_yes_stays_refused(db_session: Session, tmp_path: Path):
    ref = staged_file(db_session, tmp_path)
    run = ask_with(db_session, tmp_path, ref)
    [gate] = clarify.list_for_run(db_session, run.id)
    artifacts.artifact_path(db_session, ref.removeprefix("artifact://"), root=tmp_path).unlink()
    for _ in range(2):  # not re-bound to "gone", so a second yes does not slip through
        with pytest.raises(ValueError, match=r"approval_inputs_changed: The staged file .* does not exist"):
            approve(db_session, gate.id)
    assert clarify.list_for_run(db_session, run.id)[0].bound_digest == gate.bound_digest


def stage_pipeline(retry: object = None):
    from strataagent import pipelines

    return pipelines.Pipeline(
        name="p",
        stages=[
            pipelines.AgentStage(
                name="act",
                build_spec=lambda _d: engine.RunSpec(initial_user_message="go", ask_user=True),
                build_tools=lambda _d: tools(),  # offers AskUser to the execute run too
                retry=retry,  # pyright: ignore[reportArgumentType]
            )
        ],
    )


def test_a_pipeline_goes_on_from_the_action_a_stage_had_approved(db_session: Session, tmp_path: Path):
    """The asking run parks the pipeline; a yes starts the execute run as the stage's attempt, and the next advance
    drives it and takes its outcome as the stage's, not the asking run's. The stage's tools offer AskUser, but the
    execute run was not granted it, so a second ask is refused instead of looping."""
    from strataagent import pipelines

    pipe = stage_pipeline()
    fake = ScriptedLlm(
        [
            call("AskUser", "a1", kind="approve", question="Push?", action=ACTION),
            call("AskUser", "a2", kind="approve", question="Again?", action=ACTION),
            call("Complete", "c1", status="done", summary="pushed"),
        ]
    )
    pr = pipelines.start_pipeline(db_session, pipe, {}, llm_client=fake, artifact_root=tmp_path)
    assert pr.status == "waiting"
    gate = db_session.scalars(select(ClarifyGate)).one()
    done_gate = approve(db_session, gate.id)
    done = pipelines.advance_pipeline(db_session, pr.id, pipe, llm_client=fake, artifact_root=tmp_path)
    assert done.status == "done"
    assert "pushed" in (done.output_json or "")
    assert len(db_session.scalars(select(ClarifyGate)).all()) == 1
    asked = [e for e in engine.list_events(db_session, done_gate.execute_run_id or 0) if e.kind == "tool_result"]
    assert "was not granted AskUser" in asked[0].payload["text"]


def test_the_worker_leaves_a_stage_handover_to_the_pipeline(db_session: Session, tmp_path: Path):
    """Its generic tools are not the stage's, so a tick before the next advance must not drive the execute run."""
    from strataagent import pipelines

    pipe = stage_pipeline()
    fake = ScriptedLlm([call("AskUser", "a1", kind="approve", question="Push?", action=ACTION)])
    pr = pipelines.start_pipeline(db_session, pipe, {}, llm_client=fake, artifact_root=tmp_path)
    done_gate = approve(db_session, db_session.scalars(select(ClarifyGate)).one().id)
    assert worker.tick(db_session, llm_client=fake, artifact_root=tmp_path) == []
    execute = db_session.get_one(AgentRun, done_gate.execute_run_id)
    assert execute.status == "queued"
    assert pr.id == execute.pipeline_run_id


def test_a_handover_does_not_use_up_a_retry_attempt(db_session: Session, tmp_path: Path):
    from strataagent import pipelines

    pipe = stage_pipeline(pipelines.RetryPolicy(max_attempts=2, on=("failed",)))
    fake = ScriptedLlm(
        [
            call("AskUser", "a1", kind="approve", question="Push?", action=ACTION),
            call("Complete", "c1", status="failed", summary="no"),
            call("Complete", "c2", status="done", summary="second try"),
        ]
    )
    pr = pipelines.start_pipeline(db_session, pipe, {}, llm_client=fake, artifact_root=tmp_path)
    approve(db_session, db_session.scalars(select(ClarifyGate)).one().id)
    done = pipelines.advance_pipeline(db_session, pr.id, pipe, llm_client=fake, artifact_root=tmp_path)
    assert done.status == "done"  # the execute run failed once and got its one retry
    assert "second try" in (done.output_json or "")


def test_a_yes_is_refused_once_the_stage_has_moved_on(db_session: Session, tmp_path: Path):
    """A retry replaced the asking run: its approval must not pull the pipeline back."""
    import json

    from strataagent import pipelines

    pipe = stage_pipeline()
    fake = ScriptedLlm([call("AskUser", "a1", kind="approve", question="Push?", action=ACTION)])
    pr = pipelines.start_pipeline(db_session, pipe, {}, llm_client=fake, artifact_root=tmp_path)
    gate = db_session.scalars(select(ClarifyGate)).one()
    state = json.loads(pr.state_json)
    state["active_run_id"] = None
    pr.state_json = json.dumps(state)
    db_session.commit()
    with pytest.raises(ValueError, match="moved on"):
        approve(db_session, gate.id)
    assert db_session.get_one(ClarifyGate, gate.id).state == "open"
    assert db_session.scalars(select(AgentRun).where(AgentRun.parent_run_id.is_not(None))).first() is None
