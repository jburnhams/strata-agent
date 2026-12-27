import datetime
import json
from pathlib import Path

from sqlalchemy.orm import Session

from strataagent import engine, llm, retrospective
from strataagent.models import RunEvent
from strataagent.tools import ToolGroup, ToolResult, ToolSpec
from tests.unit.test_engine import FakeLlm


def test_the_record_says_where_it_shortened_a_line(db_session: Session) -> None:
    spec = engine.RunSpec(template_name="t", system_prompt="s", model="m", priority="high", initial_user_message="u")
    run = engine.create_run(db_session, spec).id
    events = [
        ("tool_call", {"name": "ReadFile", "arguments": {"path": "a.py"}}),
        ("tool_result", {"text": "x" * 2000 + "…", "text_chars": 9000}),
        ("tool_result", {"text": "short", "text_chars": 5}),
    ]
    for seq, (kind, payload) in enumerate(events, 1):
        db_session.add(
            RunEvent(
                run_id=1,
                seq=seq,
                kind=kind,
                payload_json=json.dumps(payload),
                created=datetime.datetime.now(datetime.UTC),
            )
        )
    db_session.flush()
    lines = retrospective.transcript(db_session, run).split("\n")
    assert lines[-3] == 'CALL ReadFile {"path": "a.py"}'
    assert lines[-2].endswith("x [shortened in this record only, from 9000 characters]")
    assert lines[-1] == "  -> short"


def test_the_analysis_is_told_the_tools_the_run_had(db_session: Session, tmp_path: Path) -> None:
    spec = engine.RunSpec(
        template_name="t", system_prompt="s", model="m", priority="high", initial_user_message="u" * 2000
    )
    run = engine.create_run(db_session, spec)
    finished = llm.LlmResponse(text="done", tool_calls=[], stop_reason="end_turn")
    tool = ToolSpec(
        "FileDiff", "One file's diff.", {"type": "object", "properties": {}}, lambda _c, _a: ToolResult("x")
    )
    engine.drive_run(
        db_session, run.id, llm_client=FakeLlm([finished]), tools=ToolGroup([tool]), artifact_root=tmp_path
    )
    run.status = "done"
    analyst = FakeLlm([llm.LlmResponse(text='{"findings": []}', tool_calls=[], stop_reason="end_turn")] * 3)
    retrospective.analyse(db_session, run.id, client=analyst, model="m", artifact_root=tmp_path)
    asked = str(analyst.requests[0].messages[0]["content"])
    assert "Tools offered:" in asked
    assert "- FileDiff: One file's diff." in asked
    assert "[shortened in this record only, from 2000 characters]" in asked
