"""Unit tests for the generic code sandbox (`sandbox.py`): persistent sessions on every runner, and the tools."""

import json
import re
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from strataagent import engine, sandbox
from strataagent.tools import ToolContext

RUNNERS = ["monty", "subprocess"]


def _session(name: str, prelude: str = "") -> sandbox.RunnerSession:
    r = sandbox.RUNNERS[name]
    if not r.available():
        pytest.skip(f"the {name} runner cannot run here")
    return r.open(prelude)


@pytest.mark.parametrize("name", RUNNERS)
def test_state_persists_between_calls_and_the_last_expression_is_returned(name: str):
    s = _session(name, "def double(x):\n    return x * 2\n")
    assert s.feed("total = double(21)").ok
    got = s.feed("print('seen', total)\ntotal + 1")
    assert got.ok, got.error
    assert got.output.strip() == "seen 42"
    assert got.value == "43"
    assert got.digest == s.feed("print('seen', total)\ntotal + 1").digest
    s.close()


@pytest.mark.parametrize("name", RUNNERS)
def test_a_failed_call_has_no_effect_on_the_session(name: str):
    s = _session(name)
    assert s.feed("keep = 1").ok
    bad = s.feed("keep = 99\nlost = 5\n1/0")
    assert not bad.ok
    assert "ZeroDivisionError" in bad.error
    got = s.feed("keep")
    assert got.value == "1"
    assert not s.feed("lost").ok
    s.close()


@pytest.mark.parametrize("name", RUNNERS)
@pytest.mark.parametrize(
    ("code", "match"),
    [
        ("while True: pass", "(time|Timeout)"),
        ("import socket; socket.create_connection(('1.1.1.1', 80), 2)", "Error"),
        ("print(open('/etc/passwd').read()[:5])", "Error"),
        ("x = [0] * (10**9)", "(MemoryError|memory)"),
        ("print('x' * 1_000_000)", "the most is"),
    ],
)
def test_code_that_misbehaves_is_stopped_and_says_why(name: str, code: str, match: str):
    s = _session(name)
    got = s.feed(code)
    assert not got.ok
    assert re.search(match, got.error), got.error
    assert s.feed("1 + 1").value == "2"  # the session survives
    s.close()


def test_both_runners_agree():
    if not all(sandbox.RUNNERS[n].available() for n in RUNNERS):
        pytest.skip("both runners are needed")
    cells = ["import math\nr = [round(math.sin(i), 3) for i in range(5)]", "print(r)\nsum(r)", "{'a': r[1]}"]
    outs = []
    for name in RUNNERS:
        s = _session(name)
        outs.append([s.feed(c) for c in cells])
        s.close()
    assert [(x.output, x.value) for x in outs[0]] == [(x.output, x.value) for x in outs[1]]


def test_the_configured_runner_is_used_and_none_available_offers_no_tools(monkeypatch: pytest.MonkeyPatch):
    from strataagent import settings

    monkeypatch.setattr(settings, "sandbox_runner", lambda: "nonesuch")
    assert sandbox.runner() is None
    assert not sandbox.available()
    assert sandbox.run_code("print(1)").ok is False
    assert sandbox.code_tools(sandbox.CodeSession()) == []
    monkeypatch.setattr(settings, "sandbox_runner", lambda: "subprocess")
    got = sandbox.runner()
    assert got is None or got.name == "subprocess"


def test_the_tools_keep_a_session_reset_it_and_document_it(db_session: Session, tmp_path: Path):
    if not sandbox.available():
        pytest.skip("no runner here")
    tools = {t.name: t for t in sandbox.code_tools(sandbox.CodeSession("K = 7\n"), docs="Helper: K is seven.")}
    assert set(tools) == {"run_python", "get_python_docs"}
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    run = tools["run_python"].handler
    assert json.loads(run(ctx, {"code": "answer = K * 6"}).text)["value"] == ""
    assert json.loads(run(ctx, {"code": "answer"}).text)["value"] == "42"
    assert run(ctx, {"code": "answer", "reset": True}).is_error
    assert json.loads(run(ctx, {"code": "K"}).text)["value"] == "7"
    assert run(ctx, {"code": "  "}).is_error
    docs = tools["get_python_docs"].handler(ctx, {}).text
    assert "persist" in docs
    assert "K is seven" in docs
    assert tools["run_python"].parameters["required"] == ["code"]


# --- artifacts ---

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc0f01f0005000201a5f645400000000049454e44ae426082"
)


@pytest.mark.parametrize("name", RUNNERS)
def test_code_returns_files_and_the_output_stays_clean(name: str, monkeypatch: pytest.MonkeyPatch):
    from strataagent import settings

    if not sandbox.RUNNERS[name].available():
        pytest.skip(f"the {name} runner cannot run here")
    monkeypatch.setattr(settings, "sandbox_runner", lambda: name)
    s = sandbox.CodeSession()
    got = s.run(
        "print('before')\nsave_artifact('notes.txt', 'héllo')\nsave_artifact('dot.png', bytes([1, 2, 255]), 'image/png')\nprint('after')\n7"
    )
    assert got.ok, got.error
    assert got.output.strip().splitlines() == ["before", "after"]
    assert got.value == "7"
    assert [(f.name, f.media_type, f.data) for f in got.files] == [
        ("notes.txt", "text/plain", "héllo".encode()),
        ("dot.png", "image/png", bytes([1, 2, 255])),
    ]
    s.close()


def test_a_file_over_the_limit_is_refused_inside_the_sandbox_and_the_session_survives():
    if not sandbox.available():
        pytest.skip("no runner here")
    s = sandbox.CodeSession()
    big = s.run(f"save_artifact('big.bin', bytes(10) * {sandbox.MAX_FILE_BYTES})")
    assert not big.ok
    assert "at most" in big.error
    assert s.run("1 + 1").value == "2"
    s.close()


def test_returned_files_are_stored_as_artifacts_and_attached_to_the_result(db_session: Session, tmp_path: Path):
    from strataagent import artifacts

    if not sandbox.available():
        pytest.skip("no runner here")
    tools = {t.name: t for t in sandbox.code_tools(sandbox.CodeSession(), kind="scratch")}
    spec = engine.RunSpec(
        template_name="t",
        system_prompt="s",
        model="m",
        initial_user_message="u",
        budgets=engine.RunBudgets(max_turns=2),
    )
    run = engine.create_run(db_session, spec)
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    code = f"save_artifact('a.txt', 'hello')\nsave_artifact('p.png', bytes.fromhex('{PNG.hex()}'), 'image/png')"
    got = tools["run_python"].handler(ctx, {"code": code})
    assert not got.is_error, got.text
    body = json.loads(got.text)
    assert [a["name"] for a in body["artifacts"]] == ["a.txt", "p.png"]
    assert len(got.artifacts) == 2
    assert got.image_refs == [got.artifacts[1].sha256]  # only the image is shown to the model
    ref, data = artifacts.read_bytes(db_session, body["artifacts"][0]["sha256"], root=tmp_path)
    assert data == b"hello"
    assert ref.kind == "scratch"
    assert ref.media_type == "text/plain"
    again = tools["run_python"].handler(ctx, {"code": "1"})
    assert json.loads(again.text).get("artifacts") is None
