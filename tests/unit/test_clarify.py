"""Clarify gates: `AskUser` parks a run as `waiting_human`; a bound reply resumes it; an unanswered gate blocks it."""

import datetime as dt
from collections import deque
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from strataagent import clarify, engine, llm, store, worker
from strataagent.builtins import make_ask_user_tool
from strataagent.models import AgentRun, ClarifyGate, PipelineRun
from strataagent.tools import ToolGroup, make_complete_tool


class ScriptedLlm:
    """Plays a fixed list of responses and keeps the requests it was sent."""

    def __init__(self, responses: list[llm.LlmResponse]) -> None:
        self.responses = deque(responses)
        self.requests: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.requests.append(req)
        return self.responses.popleft()

    def submit_async(self, req: llm.LlmRequest) -> int:  # pragma: no cover - runs here are high priority
        raise AssertionError("not used")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:  # pragma: no cover
        raise AssertionError("not used")


def call(name: str, call_id: str, **arguments: object) -> llm.LlmResponse:
    return llm.LlmResponse(
        text="", tool_calls=[llm.LlmToolCall(id=call_id, name=name, arguments=dict(arguments))], resolved_model="m"
    )


def tools() -> ToolGroup:
    return ToolGroup([make_ask_user_tool(), make_complete_tool()])


def parked(db_session: Session, tmp_path: Path, **ask: object) -> tuple[AgentRun, ScriptedLlm]:
    fake = ScriptedLlm([call("AskUser", "a1", **(ask or {"question": "Which colour?", "options": ["red", "blue"]}))])
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="Paint it", ask_user=True))
    out = engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    return out, fake


def test_ask_user_parks_the_run_without_another_model_call(db_session: Session, tmp_path: Path):
    run, fake = parked(
        db_session, tmp_path, question="Which colour?", context="Brief says both.", options=["red", "blue"]
    )
    assert run.status == "waiting_human"
    assert len(fake.requests) == 1
    [gate] = clarify.list_for_run(db_session, run.id)
    assert (gate.state, gate.question, gate.context) == ("open", "Which colour?", "Brief says both.")
    assert [(o.id, o.label) for o in gate.options] == [("o1", "red"), ("o2", "blue")]
    assert gate.expires - gate.created == dt.timedelta(days=clarify.EXPIRY_DAYS)
    kinds = [e.kind for e in engine.list_events(db_session, run.id)]
    assert kinds[-1] == "gate_opened"
    # A parked run is not driven, whoever asks.
    again = engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    assert again.status == "waiting_human"
    assert len(fake.requests) == 1


def test_reply_resumes_the_same_run_with_the_answer_as_a_message(db_session: Session, tmp_path: Path):
    run, fake = parked(db_session, tmp_path)
    [gate] = clarify.list_for_run(db_session, run.id)
    done = clarify.reply(
        db_session, gate.id, clarify.ClarifyReply(bound_digest=gate.bound_digest, option_id="o2", text="but navy")
    )
    assert (done.state, done.option_id, done.answer, done.replied_by) == ("resolved", "o2", "but navy", "owner")
    resumed = db_session.get_one(AgentRun, run.id, populate_existing=True)
    assert resumed.status == "queued"

    fake.responses.append(call("Complete", "c1", status="done", summary="Painted it blue"))
    finished = engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    assert finished.id == run.id
    assert finished.status == "done"
    last = fake.requests[-1].messages[-1]
    assert last["role"] == "user"
    assert 'answered your question "Which colour?": blue. but navy' in last["content"]
    kinds = [e.kind for e in engine.list_events(db_session, run.id)]
    assert "gate_resolved" in kinds


def test_a_repeat_of_the_same_answer_is_not_an_error_and_a_different_one_is(db_session: Session, tmp_path: Path):
    run, _ = parked(db_session, tmp_path)
    [gate] = clarify.list_for_run(db_session, run.id)
    body = clarify.ClarifyReply(bound_digest=gate.bound_digest, option_id="o1")
    first = clarify.reply(db_session, gate.id, body)
    assert clarify.reply(db_session, gate.id, body) == first
    with pytest.raises(ValueError, match="no longer open"):
        clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=gate.bound_digest, option_id="o2"))


def test_an_answer_bound_to_a_different_question_is_refused(db_session: Session, tmp_path: Path):
    run, _ = parked(db_session, tmp_path)
    [gate] = clarify.list_for_run(db_session, run.id)
    stale = clarify.digest("A different question?", "", gate.options)
    with pytest.raises(ValueError, match="no longer open"):
        clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=stale, option_id="o1"))
    assert db_session.get_one(AgentRun, run.id, populate_existing=True).status == "waiting_human"
    assert clarify.list_for_run(db_session, run.id)[0].state == "open"


def test_reply_needs_an_answer_and_a_real_option(db_session: Session, tmp_path: Path):
    run, _ = parked(db_session, tmp_path)
    [gate] = clarify.list_for_run(db_session, run.id)
    with pytest.raises(ValidationError, match="Choose an option or write an answer"):
        clarify.ClarifyReply(bound_digest=gate.bound_digest, text="  ")
    with pytest.raises(ValueError, match="not one of the options"):
        clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=gate.bound_digest, option_id="o9"))
    with pytest.raises(KeyError, match="no question 999"):
        clarify.reply(db_session, 999, clarify.ClarifyReply(bound_digest=gate.bound_digest, text="x"))


def test_an_open_question_with_no_options_takes_free_text(db_session: Session, tmp_path: Path):
    run, fake = parked(db_session, tmp_path, question="Which file?")
    [gate] = clarify.list_for_run(db_session, run.id)
    assert gate.options == []
    clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=gate.bound_digest, text="  a.txt "))
    fake.responses.append(call("Complete", "c1", status="done", summary="ok"))
    engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    assert fake.requests[-1].messages[-1]["content"].endswith(": a.txt")


def test_an_unanswered_gate_expires_and_blocks_the_run(db_session: Session, tmp_path: Path):
    run, _ = parked(db_session, tmp_path)
    [gate] = clarify.list_for_run(db_session, run.id)
    db_session.execute(update(ClarifyGate).values(expires=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)))
    db_session.commit()
    with pytest.raises(ValueError, match="no longer open"):
        clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=gate.bound_digest, option_id="o1"))
    blocked = db_session.get_one(AgentRun, run.id, populate_existing=True)
    assert blocked.status == "blocked"
    assert engine.summarize_run(blocked).outcome["error"] == "clarify_expired"  # type: ignore[index]
    assert clarify.list_for_run(db_session, run.id)[0].state == "expired"


def test_the_worker_tick_expires_gates(db_session: Session, tmp_path: Path):
    run, _ = parked(db_session, tmp_path)
    db_session.execute(update(ClarifyGate).values(expires=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)))
    db_session.commit()
    worker.tick(db_session, llm_client=ScriptedLlm([]), artifact_root=tmp_path)
    assert db_session.get_one(AgentRun, run.id, populate_existing=True).status == "blocked"


def test_only_one_open_question_per_run(db_session: Session, tmp_path: Path):
    run, _ = parked(db_session, tmp_path)
    with pytest.raises(ValueError, match="already has an open question"):
        clarify.open_gate(db_session, run.id, "Second?", "", [])


def test_ask_user_must_be_the_only_call_in_its_turn(db_session: Session, tmp_path: Path):
    both = llm.LlmResponse(
        text="",
        resolved_model="m",
        tool_calls=[
            llm.LlmToolCall(id="a1", name="AskUser", arguments={"question": "Q?"}),
            llm.LlmToolCall(id="c1", name="Complete", arguments={"status": "done", "summary": "x"}),
        ],
    )
    fake = ScriptedLlm([both, call("AskUser", "a2", question="Q?")])
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="go", ask_user=True))
    out = engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    # The refusal is an error result the model reads; it asks again on its own and only then does the run park.
    assert out.status == "waiting_human"
    errors = [e.payload["text"] for e in engine.list_events(db_session, run.id) if e.kind == "tool_result"]
    assert "terminal_not_exclusive" in errors[0]
    assert "terminal_not_exclusive" in errors[1]  # the ending tool beside it is refused too
    assert len(db_session.scalars(select(ClarifyGate)).all()) == 1


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"question": "  "}, "question must be non-empty"),
        ({"question": "Q?", "options": ["only one"]}, "2 to 4"),
        ({"question": "Q?", "options": ["a", "b", "c", "d", "e"]}, "2 to 4"),
        ({"question": "Q?", "options": ["a", " "]}, "2 to 4"),
        ({"question": "Q?", "options": ["a", "b" * (clarify.MAX_OPTION + 1)]}, "at most 200 characters"),
        ({"question": "Q?", "kind": "approve"}, "only kind 'clarify'"),
        ({"question": "x" * (clarify.MAX_QUESTION + 1)}, "at most"),
    ],
)
def test_a_bad_question_is_an_error_the_model_reads_not_a_parked_run(
    db_session: Session, tmp_path: Path, args: dict[str, object], message: str
):
    fake = ScriptedLlm([call("AskUser", "a1", **args), call("Complete", "c1", status="done", summary="no question")])
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="go", ask_user=True))
    out = engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    assert out.status == "done"  # the run was never parked
    assert db_session.scalars(select(ClarifyGate)).first() is None
    result = next(e for e in engine.list_events(db_session, run.id) if e.kind == "tool_result")
    assert result.payload["is_error"] is True
    assert message in result.payload["text"]


def test_a_run_grants_ask_user_only_when_its_spec_says_so(db_session: Session):
    asking = engine.create_run(db_session, engine.RunSpec(initial_user_message="go", ask_user=True))
    plain = engine.create_run(db_session, engine.RunSpec(initial_user_message="go"))
    resolver = worker._resolve_tools_for_run(None, None, ScriptedLlm([]))  # pyright: ignore[reportPrivateUsage]
    assert "AskUser" in {t["function"]["name"] for t in resolver(asking).advertised_schemas()}
    assert resolver(plain).advertised_schemas() == []


def test_deleting_a_run_removes_its_questions(db_session: Session, tmp_path: Path):
    run, _ = parked(db_session, tmp_path)
    store.delete_run(db_session, run.id)
    assert db_session.scalars(select(ClarifyGate)).first() is None


def test_questions_of_a_missing_run_are_an_error_not_an_empty_list(db_session: Session):
    with pytest.raises(KeyError, match="There is no run 99"):
        clarify.list_for_run(db_session, 99)


def test_an_expired_question_ends_the_pipeline_that_was_waiting_on_it(db_session: Session, tmp_path: Path):
    pipeline = PipelineRun(
        pipeline_name="p",
        status="waiting",
        current_stage=0,
        input_json="{}",
        state_json="{}",
        output_json=None,
        created=dt.datetime.now(dt.UTC),
        updated=dt.datetime.now(dt.UTC),
    )
    db_session.add(pipeline)
    db_session.flush()
    fake = ScriptedLlm([call("AskUser", "a1", question="Which?")])
    run = engine.create_run(
        db_session, engine.RunSpec(initial_user_message="go", ask_user=True), pipeline_run_id=pipeline.id
    )
    engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)
    db_session.execute(update(ClarifyGate).values(expires=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)))
    db_session.commit()
    clarify.expire(db_session)
    ended = db_session.get_one(PipelineRun, pipeline.id, populate_existing=True)
    assert ended.status == "blocked"
    assert ended.output_json == '{"reason": "clarify_expired"}'


def test_stepping_a_parked_run_leaves_it_parked_without_building_its_tools(db_session: Session, tmp_path: Path):
    run, _ = parked(db_session, tmp_path)

    def refuse(_run: AgentRun) -> ToolGroup:
        raise AssertionError("a run waiting for a person has no tools to build")

    summary = worker.step_one(
        db_session, run.id, llm_client=ScriptedLlm([]), tools_for_run=refuse, artifact_root=tmp_path
    )
    assert summary.status == "waiting_human"
