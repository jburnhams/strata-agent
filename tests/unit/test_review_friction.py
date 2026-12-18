import datetime
import re

import pytest
from sqlalchemy.orm import Session
from strata_python.clients import models as sm

from strataagent import engine, llm
from strataagent.models import AgentRun, PipelineRun
from strataagent.review import friction
from strataagent.review.status import Usage
from strataagent.tools import ToolGroup, make_complete_tool
from tests.unit.test_engine import FakeLlm


def test_a_failed_call_says_how_often_the_client_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: object, **_k: object) -> None:
        raise sm.JobFailed("HTTP 503: overloaded")

    monkeypatch.setattr(sm, "chat", refuse)
    client = llm.StrataModelsClient(sleep=lambda _s: None)
    with pytest.raises(llm.LlmError, match=re.escape("HTTP 503")) as raised:
        client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}]))
    assert raised.value.retries == len(llm.StrataModelsClient.RETRY_WAITS_S)


def test_model_errors_and_retries_reach_the_digest_and_the_review_line(db_session: Session) -> None:
    done = llm.LlmResponse(
        tool_calls=[llm.LlmToolCall(id="c", name="Complete", arguments={"status": "done", "summary": "ok"})],
        retries=2,  # the client waited twice before this answer
    )
    fake = FakeLlm([llm.LlmError("empty response (finish MAX_TOKENS)"), done])
    run = engine.create_run(
        db_session, engine.RunSpec(model="claude-haiku-5-5-api", priority="high", initial_user_message="go")
    )
    finished = engine.drive_run(db_session, run.id, llm_client=fake, tools=ToolGroup([make_complete_tool()]))
    assert finished.status == "done"
    digest = engine.compute_run_digest(db_session, run.id)
    assert (digest.llm_errors, digest.llm_retries) == (1, 3)  # the empty turn asked again, plus the client's two waits

    # The review's totals come from its runs: a failed run is an agent error, a second run of a stage an agent retry.
    second = engine.create_run(
        db_session, engine.RunSpec(model="claude-haiku-5-5-api", priority="high", initial_user_message="go")
    )
    engine.drive_run(
        db_session, second.id, llm_client=FakeLlm([llm.LlmError("HTTP 400: bad request")]), tools=ToolGroup([])
    )
    pipeline = PipelineRun(
        pipeline_name="github.pr-review",
        status="done",
        current_stage=0,
        input_json="{}",
        output_json=None,
        state_json="{}",
        created=datetime.datetime.now(datetime.UTC),
        updated=datetime.datetime.now(datetime.UTC),
    )
    db_session.add(pipeline)
    db_session.flush()
    for r in (run, second):
        row = db_session.get(AgentRun, r.id)
        assert row is not None
        row.pipeline_run_id, row.stage_name = pipeline.id, "review"
    db_session.commit()
    total = friction.friction_of(db_session, pipeline.id)
    assert (total.llm_errors, total.llm_retries) == (2, 3)
    assert (total.agent_errors, total.agent_retries) == (1, 1)
    line = "Errors (retries): tool 0 (0), model 2 (3), agent 1 (1)"
    assert total.line() == line
    assert Usage(friction=line).line(None).endswith(f"\n\n{line}")
