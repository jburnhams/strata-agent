"""Unit tests for the generic code sandbox (`sandbox.py`): the runners behind one interface, and the tool built on it."""

import json
import re
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from strataagent import sandbox
from strataagent.tools import ToolContext, ToolResult

RUNNERS = ["monty", "subprocess"]


def _runner(name: str) -> sandbox.Runner:
    r = sandbox.RUNNERS[name]
    if not r.available():
        pytest.skip(f"the {name} runner cannot run here")
    return r


@pytest.mark.parametrize("name", RUNNERS)
def test_code_runs_after_the_prelude_in_one_namespace(name: str):
    got = _runner(name).run("print(double(21))", "def double(x):\n    return x * 2\n")
    assert got.ok, got.error
    assert got.output.strip() == "42"
    assert got.digest == _runner(name).run("print(double(21))", "def double(x):\n    return x * 2\n").digest


@pytest.mark.parametrize("name", RUNNERS)
@pytest.mark.parametrize(
    ("code", "match"),
    [
        ("1/0", "ZeroDivisionError"),
        ("while True: pass", "(time|Timeout)"),
        ("import socket; socket.create_connection(('1.1.1.1', 80), 2)", "Error"),
        ("print(open('/etc/passwd').read()[:5])", "Error"),
        ("x = [0] * (10**9)", "(MemoryError|memory)"),
        ("print('x' * 1_000_000)", "the most is"),
    ],
)
def test_code_that_misbehaves_is_stopped_and_says_why(name: str, code: str, match: str):
    got = _runner(name).run(code, "")
    assert not got.ok
    assert re.search(match, got.error), got.error


def test_the_configured_runner_is_used_and_none_available_refuses(monkeypatch: pytest.MonkeyPatch):
    from strataagent import settings

    monkeypatch.setattr(settings, "sandbox_runner", lambda: "subprocess")
    got = sandbox.runner()
    assert got is None or got.name == "subprocess"
    monkeypatch.setattr(settings, "sandbox_runner", lambda: "nonesuch")
    assert sandbox.runner() is None
    assert not sandbox.available()
    assert sandbox.run_code("print(1)").ok is False
    assert sandbox.code_tool(name="x", description="d", prelude="", handle=lambda *_: ToolResult(text="")) is None


def test_a_code_tool_runs_the_code_and_hands_the_result_to_the_task(db_session: Session, tmp_path: Path):
    if not sandbox.available():
        pytest.skip("no runner here")
    seen: list[str] = []

    def handle(_ctx: ToolContext, args: dict[str, object], ran: sandbox.SandboxResult) -> ToolResult:
        seen.append(str(args.get("label")))
        return ToolResult(text=json.dumps({"ok": ran.ok, "out": ran.output.strip(), "digest": ran.digest}))

    tool = sandbox.code_tool(
        name="calc",
        description="Run Python.",
        prelude="K = 7\n",
        handle=handle,
        extra_properties={"label": {"type": "string"}},
    )
    assert tool is not None
    assert tool.parameters["required"] == ["code"]
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    ok = tool.handler(ctx, {"code": "print(K * 6)", "label": "a"})
    assert json.loads(ok.text)["out"] == "42"
    assert seen == ["a"]
    empty = tool.handler(ctx, {"code": "  "})
    assert empty.is_error
