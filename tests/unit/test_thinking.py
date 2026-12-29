"""A model's thinking sent back to it on the next turns (thinking.py), through the real client over HTTP to a scripted strata-models."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import artifacts, cli, engine, llm, thinking, thinkingreport
from strataagent.models import AgentRun, RunEvent
from strataagent.review import followup
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool

LONG = "line\n" * 100


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STRATA_AGENT_RESEND_THINKING", "true")


@pytest.fixture
def off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STRATA_AGENT_RESEND_THINKING", "false")


def thought(n: int) -> dict[str, Any]:
    return {
        "provider": "claude",
        "model": "claude-x",
        "data": [{"type": "thinking", "thinking": "", "signature": f"s{n}"}],
    }


def answer(n: int, tool: str = "Look", *, thinks: bool = True) -> dict[str, Any]:
    """Turn `n` of a scripted conversation, as strata-models' chat endpoint answers it."""
    args = {"status": "done", "summary": "ok"} if tool == "Complete" else {}
    call = {"id": f"c{n}", "type": "function", "function": {"name": tool, "arguments": json.dumps(args)}}
    message: dict[str, Any] = {"role": "assistant", "content": f"turn {n}", "tool_calls": [call]}
    if thinks:
        message[thinking.FIELD] = thought(n)
    return {"model": "claude-x", "choices": [{"finish_reason": "tool_calls", "message": message}], "usage": {}}


def look(description: str = "Look at it.", *, image: bool = False) -> ToolGroup:
    def handler(ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if not image:
            return ToolResult(text=LONG)
        ref = artifacts.store_bytes(
            ctx.session,
            b"PNG",
            kind="image",
            media_type="image/png",
            produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )
        return ToolResult(text="seen", artifacts=[ref], image_refs=[ref.sha256])

    spec = ToolSpec(
        name="Look", description=description, parameters={"type": "object", "properties": {}}, handler=handler
    )
    return ToolGroup([spec, make_complete_tool()])


class Harness:
    """One run against the scripted service: `turns` drives it an answer at a time, `carried` says which thinking the last request held."""

    def __init__(self, s: Session, http: ScriptedServer, root: Path, **spec: Any) -> None:
        self.s, self.http, self.root = s, http, root
        self.client = llm.StrataModelsClient(http.url)
        self.run = engine.create_run(
            s, engine.RunSpec(system_prompt="Be careful.", prompt="Go.", model="claude-x", priority="high", **spec)
        )

    def turn(self, n: int, tool: str = "Look", *, tools: ToolGroup | None = None, thinks: bool = True) -> list[str]:
        self.http.route("POST", "/v1/chat/completions", answer(n, tool, thinks=thinks), once=True)
        self.run = engine.step_run(
            self.s, self.run.id, llm_client=self.client, tools=tools or look(), artifact_root=self.root
        )
        return self.carried()

    def sent(self) -> list[dict[str, Any]]:
        return json.loads(self.http.requests[-1].body)["messages"]

    def carried(self) -> list[str]:
        return [m[thinking.FIELD]["data"][0]["signature"] for m in self.sent() if thinking.FIELD in m]

    def responses(self) -> list[dict[str, Any]]:
        rows = self.s.scalars(select(RunEvent).where(RunEvent.kind == "llm_response").order_by(RunEvent.id))
        return [json.loads(r.payload_json) for r in rows]


@pytest.mark.usefixtures("off")
def test_a_run_that_is_off_and_nothing_is_sent_or_kept(
    db_session: Session, http_server: ScriptedServer, tmp_path: Path
) -> None:
    h = Harness(db_session, http_server, tmp_path)
    assert [h.turn(1), h.turn(2), h.turn(3, "Complete")] == [[], [], []]
    assert h.run.status == "done"
    assert thinking.FIELD not in h.run.state_json
    assert [r["thinking_kept"] for r in h.responses()] == [False, False, False]
    assert (h.run.resend_thinking, h.run.thinking_returned, h.run.thinking_sent) == (False, 3, 0)


@pytest.mark.usefixtures("on")
def test_each_turn_carries_the_thinking_of_those_before_it(
    db_session: Session, http_server: ScriptedServer, tmp_path: Path
) -> None:
    h = Harness(db_session, http_server, tmp_path)
    assert h.turn(1) == []
    assert h.turn(2) == ["s1"]
    assert h.turn(3, thinks=False) == ["s1", "s2"]
    assert h.turn(4, "Complete") == ["s1", "s2"]
    kept = next(m for m in h.sent() if thinking.FIELD in m)
    assert kept[thinking.FIELD] == thought(1)  # unchanged
    assert thinking.PREFIX not in json.dumps(h.sent())  # our own note is not sent
    assert [(r["thinking_sent"], r["thinking_kept"]) for r in h.responses()] == [
        (0, True),
        (1, True),
        (2, False),
        (2, True),
    ]
    assert (h.run.resend_thinking, h.run.thinking_returned, h.run.thinking_sent) == (True, 3, 3)


@pytest.mark.usefixtures("on")
def test_compaction_drops_the_thinking_up_to_the_last_turn_it_changed(
    db_session: Session, http_server: ScriptedServer, tmp_path: Path
) -> None:
    h = Harness(
        db_session,
        http_server,
        tmp_path,
        compaction=engine.Compaction(trigger_chars=1_000, keep_turns=1, min_chars=200),
    )
    assert h.turn(1) == []
    assert h.turn(2) == ["s1"]
    # The history is now over 1,000 characters: the first result is stubbed. Turn 2 had read it whole; turn 1 had not read it at all, but the
    # vendor takes no gap, so with turn 2's gone turn 1's goes too.
    assert h.turn(3) == []
    assert "[Compacted result of" in json.dumps(h.sent())


@pytest.mark.usefixtures("on")
def test_thinking_about_an_image_goes_when_the_image_does_and_later_thinking_stays(
    db_session: Session, http_server: ScriptedServer, tmp_path: Path
) -> None:
    h = Harness(db_session, http_server, tmp_path)
    pictures = look(image=True)
    h.turn(1, tools=pictures)
    assert h.turn(2, tools=pictures) == ["s1"]  # reads the image of turn 1
    assert (
        h.turn(3, "Look", tools=look()) == []
    )  # that image is evicted: the thinking of turn 2 was about a history that had it
    plain = look()
    state = json.loads(h.run.state_json)
    assert [thinking.FIELD in m for m in state["messages"] if m["role"] == "assistant"] == [False, False, True]
    # turn 3 itself read the image of turn 2, which goes now
    assert h.turn(4, tools=plain) == []
    assert h.turn(5, tools=plain) == ["s4"]


@pytest.mark.usefixtures("on")
def test_changed_tools_drop_it_for_good(db_session: Session, http_server: ScriptedServer, tmp_path: Path) -> None:
    h = Harness(db_session, http_server, tmp_path)
    h.turn(1)
    assert h.turn(2, tools=look("Another description."), thinks=False) == []
    assert h.turn(3) == []  # the first tools again: what was left out once stays out


@pytest.mark.usefixtures("on")
def test_changing_the_setting_changes_no_run_that_has_begun(
    db_session: Session, http_server: ScriptedServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Harness(db_session, http_server, tmp_path)
    h.turn(1)
    assert h.turn(2) == ["s1"]
    monkeypatch.setenv("STRATA_AGENT_RESEND_THINKING", "false")
    assert h.turn(3) == ["s1", "s2"]
    h.run.status = "failed"
    db_session.commit()
    h.run = engine.continue_run(db_session, h.run)  # nor one that carries it on
    assert h.turn(4) == ["s1", "s2", "s3"]
    assert followup.resume_start(db_session, h.run.id, "Again.", model="claude-x").resend_thinking is True
    fork = engine.spawn_subagent(db_session, h.run.id, "Look too.", mode="fork")
    assert fork.resend_thinking is True
    assert Harness(db_session, http_server, tmp_path).run.resend_thinking is False


@pytest.mark.usefixtures("on")
def test_a_run_that_carries_on_one_from_before_the_split_sends_none(
    db_session: Session, http_server: ScriptedServer, tmp_path: Path
) -> None:
    h = Harness(db_session, http_server, tmp_path)
    h.run.resend_thinking = None
    h.turn(1)
    h.run.status = "failed"
    db_session.commit()
    h.run = engine.continue_run(db_session, h.run)
    assert [h.turn(2), h.turn(3)] == [[], []]
    assert h.run.resend_thinking is None
    assert followup.resume_start(db_session, h.run.id, "Again.", model="claude-x").resend_thinking is None
    assert engine.spawn_subagent(db_session, h.run.id, "Look too.", mode="fork").resend_thinking is None


def test_by_default_half_of_the_runs_are_on_and_a_run_says_which(db_session: Session) -> None:
    spec = engine.RunSpec(system_prompt="Be careful.", prompt="Go.", model="claude-x")
    runs = [engine.create_run(db_session, spec, commit=False) for _ in range(20)]
    assert {r.resend_thinking for r in runs} == {True, False}
    assert [r.resend_thinking for r in runs] == [thinking.draw(r.id, "half") for r in runs]
    started = db_session.scalars(select(RunEvent).where(RunEvent.kind == "run_started").order_by(RunEvent.run_id))
    assert [json.loads(e.payload_json)["resend_thinking"] for e in started] == [r.resend_thinking for r in runs]
    assert 0.48 < sum(thinking.draw(i, "half") for i in range(10_000)) / 10_000 < 0.52


def test_the_report_compares_the_arms_on_the_models_that_return_thinking(
    db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "no finished run" in thinkingreport.text(thinkingreport.report(db_session))
    spec = engine.RunSpec(system_prompt="Be careful.", prompt="Go.", model="m")

    def made(on: bool, model: str, *, returned: int, findings: int, cost: float, status: str = "done") -> None:
        run = engine.create_run(db_session, spec, resend_thinking=on, commit=False)
        run.status, run.resolved_model, run.turns, run.cost_usd = status, model, 4, cost
        run.thinking_returned, run.thinking_sent = returned, returned if on else 0
        run.outcome_json = json.dumps({"findings": [{}] * findings}) if status == "done" else None

    made(True, "thinks", returned=3, findings=2, cost=0.3)
    made(True, "thinks", returned=0, findings=0, cost=0.1)  # counted though this run returned none
    made(True, "thinks", returned=1, findings=0, cost=0.2, status="failed")
    made(False, "thinks", returned=3, findings=1, cost=0.1)
    made(False, "silent", returned=0, findings=5, cost=0.1)
    made(True, "thinks", returned=1, findings=0, cost=9.0, status="running")
    db_session.commit()

    got = thinkingreport.report(db_session)
    assert (got.on, got.off, len(got.rows)) == (4, 2, 1)
    on, off = got.rows[0].on, got.rows[0].off
    assert on is not None
    assert off is not None
    assert (on.runs, on.done, on.findings, on.carried) == (3, 2, 1.0, 2)
    assert on.list_cost_usd == pytest.approx(0.2)
    assert (off.runs, off.done, off.findings, off.carried) == (1, 1, 1.0, 0)
    assert "on thinks" in thinkingreport.text(got)
    assert cli.main(["thinking"]) == 0  # the command's own database, which is empty
    assert "0 send thinking back" in capsys.readouterr().out
    assert cli.main(["thinking", "--json", "--days", "3"]) == 0
    assert json.loads(capsys.readouterr().out) == {"days": 3, "on": 0, "off": 0, "rows": []}


@pytest.mark.usefixtures("on")
def test_a_continued_run_keeps_it(db_session: Session, http_server: ScriptedServer, tmp_path: Path) -> None:
    h = Harness(db_session, http_server, tmp_path)
    h.turn(1)
    h.run.status = "failed"
    db_session.commit()
    h.run = engine.continue_run(db_session, h.run)
    assert h.turn(2) == ["s1"]


@pytest.mark.usefixtures("on")
def test_a_batched_turn_keeps_it_too(db_session: Session, http_server: ScriptedServer, tmp_path: Path) -> None:
    client = llm.StrataModelsClient(http_server.url)
    spec = engine.RunSpec(system_prompt="Be careful.", prompt="Go.", model="claude-x", priority="low")
    run: AgentRun = engine.create_run(db_session, spec)
    result = {"text": "", "tool_calls": [{"id": "c1", "name": "Look", "arguments": {}}], thinking.FIELD: thought(1)}
    http_server.route("POST", "/api/jobs/bulk", {"ids": [42]}, once=True)
    http_server.route("GET", "/api/jobs/42", {"id": 42, "status": "done", "result": result})
    http_server.route("POST", "/api/jobs/bulk", {"ids": [43]}, once=True)
    for _ in range(3):  # submitted, answered, submitted again
        run = engine.step_run(db_session, run.id, llm_client=client, tools=look(), artifact_root=tmp_path)
    assert run.pending_llm_job_id == 43
    submitted = json.loads(http_server.requests[-1].body)
    assert thought(1) == next(m for m in _messages(submitted) if m["role"] == "assistant")[thinking.FIELD]


def _messages(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The messages of a bulk submission, wherever its one job holds them."""
    found = [v for k, v in _walk(body) if k == "messages"]
    assert len(found) == 1
    return found[0]


def _walk(x: Any) -> list[tuple[str, Any]]:
    if isinstance(x, list):
        return [p for v in x for p in _walk(v)]
    if isinstance(x, dict):
        return [(k, v) for k, v in x.items()] + [p for k, v in x.items() if k != "messages" for p in _walk(v)]
    return []


def test_a_brief_tools_full_description_is_given_once_though_its_tools_are_built_again(
    db_session: Session, http_server: ScriptedServer, tmp_path: Path
) -> None:
    def brief() -> ToolGroup:
        group = look("Look at it closely.")
        group.get_spec("Look").brief = "Look."
        return group

    h = Harness(db_session, http_server, tmp_path)
    h.turn(1, tools=brief())
    h.turn(2, tools=brief())
    h.run.status = "failed"
    db_session.commit()
    h.run = engine.continue_run(db_session, h.run)
    h.turn(3, tools=brief())
    h.turn(4, "Complete", tools=brief())
    assert json.dumps(h.sent()).count("Look at it closely.") == 1
