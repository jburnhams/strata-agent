import datetime
import json

from sqlalchemy.orm import Session

from strataagent import engine, retrospective
from strataagent.models import RunEvent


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
