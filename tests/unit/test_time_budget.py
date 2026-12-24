"""`max_seconds` is the run's own time, not the time it waited to be taken up."""

import datetime
import json
from pathlib import Path

from sqlalchemy.orm import Session

from strataagent import engine, llm
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup, make_complete_tool
from tests.unit.test_clarify import ScriptedLlm


def test_a_run_that_waited_in_the_queue_still_has_its_time(db_session: Session, tmp_path: Path):
    run = engine.create_run(
        db_session,
        engine.RunSpec(
            system_prompt="s", model="m", initial_user_message="go", budgets=engine.RunBudgets(max_seconds=60)
        ),
    )
    row = db_session.get_one(AgentRun, run.id)
    row.created = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=1)
    db_session.commit()
    done = llm.LlmResponse(text="fine", resolved_model="m")
    got = engine.step_run(
        db_session,
        run.id,
        llm_client=ScriptedLlm([done]),
        tools=ToolGroup([make_complete_tool()]),
        artifact_root=tmp_path,
    )
    assert got.status != "budget_exhausted"
    assert engine.DRIVEN_AT in json.loads(db_session.get_one(AgentRun, run.id).state_json)
    assert not [e for e in engine.list_events(db_session, run.id) if e.kind == "budget_stop"]
