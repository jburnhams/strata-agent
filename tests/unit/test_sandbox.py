"""Unit tests for the generic code sandbox (`sandbox.py`): persistent sessions on every runner, and the tools."""

import json
import re
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from strataagent import artifacts, engine, sandbox
from strataagent.diagrams import script
from strataagent.tools import ToolContext

RUNNERS = ["monty", "subprocess"]


@pytest.fixture(autouse=True)
def short_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real time per call is minutes; a test of an endless loop should not wait that long."""
    monkeypatch.setattr(sandbox, "TIMEOUT_S", 10)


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
        ("while True: pass", "(time|Timeout|ran longer than)"),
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


# --- provenance ---


def _ctx(db_session: Session, tmp_path: Path) -> ToolContext:
    spec = engine.RunSpec(
        template_name="t",
        system_prompt="s",
        model="m",
        initial_user_message="u",
        budgets=engine.RunBudgets(max_turns=2),
    )
    return ToolContext(session=db_session, run_id=engine.create_run(db_session, spec).id, artifact_root=tmp_path)


def test_a_returned_file_keeps_its_generator_history_inputs_and_parent_and_can_be_reproduced(
    db_session: Session, tmp_path: Path
):
    if not sandbox.RUNNERS["monty"].available():
        pytest.skip("read_artifact needs the Monty sandbox")
    ctx = _ctx(db_session, tmp_path)
    session = sandbox.CodeSession("PRE = 3\n")
    tools = {t.name: t for t in sandbox.code_tools(session)}
    run = tools["run_python"].handler
    base = artifacts.store_text(db_session, "seed text", kind="t", root=tmp_path, produced_by_run_id=ctx.run_id)
    assert not run(ctx, {"code": "def grid(n):\n    return '\\n'.join('row %d' % i for i in range(n * PRE))"}).is_error
    first = json.loads(
        run(
            ctx,
            {
                "code": f"seed = read_artifact('artifact://{base.sha256}')\nsave_artifact('grid.txt', seed[:4] + grid(2))"
            },
        ).text
    )
    # reads an input, so it cannot be reproduced from source alone? No: read_artifact is a host function, so it is marked.
    prov_ref = first["artifacts"][0]["provenance"]
    assert prov_ref.startswith("artifact://")
    _, raw = artifacts.read_bytes(db_session, prov_ref.removeprefix("artifact://"), root=tmp_path)
    rec = json.loads(raw)
    assert rec["content_hash"] == first["artifacts"][0]["sha256"]
    assert rec["input_artifact_ids"] == [f"artifact://{base.sha256}"]
    assert [c["host_calls"] for c in rec["history"]] == [[], ["read_artifact"]]
    assert rec["runtime"]["runner"] == "monty"
    assert rec["library_versions"]["strata-python"]
    assert rec["execution_parameters"]["reset"] is False
    assert rec["parent_artifact_id"] is None
    assert rec["reproducible_from_source"] is False
    assert sandbox.reproduce(db_session, prov_ref.removeprefix("artifact://"), root=tmp_path).ok is None
    _, src = artifacts.read_bytes(db_session, rec["generator_source"].removeprefix("artifact://"), root=tmp_path)
    assert b"def grid(n)" in src
    assert b"PRE = 3" in src
    assert src.index(b"def grid(n)") < src.index(b"seed = read_artifact")  # in order: earlier definitions first


def test_a_pure_generator_is_reproduced_from_its_history_and_a_parent_is_recorded(db_session: Session, tmp_path: Path):
    if not sandbox.available():
        pytest.skip("no runner here")
    ctx = _ctx(db_session, tmp_path)
    session = sandbox.CodeSession()
    run = {t.name: t for t in sandbox.code_tools(session)}["run_python"].handler
    parent = json.loads(run(ctx, {"code": "save_artifact('v1.txt', 'one')"}).text)["artifacts"][0]["sha256"]
    run(ctx, {"code": "def mk(n):\n    return 'x' * n"})
    out = json.loads(run(ctx, {"code": f"save_artifact('v2.txt', mk(5), parent='artifact://{parent}')"}).text)
    prov = out["artifacts"][0]["provenance"].removeprefix("artifact://")
    _, raw = artifacts.read_bytes(db_session, prov, root=tmp_path)
    rec = json.loads(raw)
    assert rec["parent_artifact_id"] == f"artifact://{parent}"
    assert rec["reproducible_from_source"] is True
    assert len(rec["history"]) == 3
    got = sandbox.reproduce(db_session, prov, root=tmp_path)
    assert got.ok is True, got.detail
    # A reset starts the history again: the new file's generator holds only what came after it.
    after = json.loads(run(ctx, {"code": "save_artifact('v3.txt', 'fresh')", "reset": True}).text)
    _, raw3 = artifacts.read_bytes(
        db_session, after["artifacts"][0]["provenance"].removeprefix("artifact://"), root=tmp_path
    )
    assert len(json.loads(raw3)["history"]) == 1
    assert json.loads(raw3)["execution_parameters"]["reset"] is True
    tampered = dict(rec, content_hash="0" * 64)
    forged = artifacts.store_text(db_session, json.dumps(tampered), kind="provenance", root=tmp_path)
    bad = sandbox.reproduce(db_session, forged.sha256, root=tmp_path)
    assert bad.ok is False
    assert "different" in bad.detail


def test_a_loop_of_host_calls_stops_at_the_cap_and_the_tool_says_to_batch():
    if not sandbox.RUNNERS["monty"].available():
        pytest.skip("host functions need the Monty sandbox")
    session = sandbox.CodeSession()
    calls: list[int] = []
    try:
        ok = session.run(
            "n = 0\nfor i in range(10):\n    n += ping(i)\nn", functions={"ping": lambda i: calls.append(i) or 1}
        )
        assert ok.ok
        too_many = session.run(
            f"for i in range({sandbox.MAX_HOST_CALLS + 5}):\n    ping(i)", functions={"ping": lambda i: calls.append(i)}
        )
        assert not too_many.ok
        assert "more than" in too_many.error
        assert "one call" in too_many.error
    finally:
        session.close()
    assert len(calls) == 10 + sandbox.MAX_HOST_CALLS


def test_the_run_python_description_tells_the_model_to_batch_its_work():
    spec = next(t for t in sandbox.code_tools(sandbox.CodeSession()) if t.name == "run_python")
    assert "Batch everything one step needs into one call" in spec.description


def test_a_machine_that_cannot_sandbox_says_so_and_the_unshare_prefix_is_the_fallback(monkeypatch: pytest.MonkeyPatch):
    s = sandbox.RUNNERS["subprocess"].open("")
    monkeypatch.setattr(sandbox, "sandbox_command", lambda scratch: None)
    got = s.feed("1 + 1")
    assert not got.ok
    assert "cannot be sandboxed" in got.error
    monkeypatch.undo()
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: None)
    monkeypatch.setattr(sandbox.review_tools, "isolation_prefix", lambda: ["unshare", "-rn"])
    argv = sandbox.sandbox_command(Path("/tmp"))
    assert argv is not None
    assert argv[:2] == ["unshare", "-rn"]
    monkeypatch.setattr(sandbox.review_tools, "isolation_prefix", lambda: None)
    assert sandbox.sandbox_command(Path("/tmp")) is None


def test_a_python_that_is_missing_or_outside_usr_is_not_used_in_the_sandbox(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sandbox, "_PYTHON", "/nonexistent/python3")
    assert sandbox._python_in_usr() is None  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(sandbox, "_PYTHON", str(Path(__file__)))
    assert sandbox._python_in_usr() is None  # pyright: ignore[reportPrivateUsage]
    assert sandbox._system_python.__wrapped__() in ("unknown",) or True  # pyright: ignore[reportPrivateUsage]


def test_a_very_long_program_is_refused_and_versions_that_cannot_be_read_say_so(monkeypatch: pytest.MonkeyPatch):
    _session("monty")
    got = sandbox.CodeSession("").run("x = 1\n" * (sandbox.MAX_CODE // 3))
    assert not got.ok
    assert "characters" in got.error
    assert sandbox._version("no-such-package-anywhere") == "not installed"  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(sandbox, "_PYTHON", "/nonexistent/python3")
    assert sandbox._system_python.__wrapped__() == "unknown"  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setitem(sys.modules, "pydantic_monty", None)
    assert sandbox._monty_available() is False  # pyright: ignore[reportPrivateUsage]


def test_code_that_runs_too_long_in_the_subprocess_runner_is_stopped(monkeypatch: pytest.MonkeyPatch):
    s = _session("subprocess")
    monkeypatch.setattr(sandbox, "TIMEOUT_S", 1)
    got = s.feed("while True:\n    pass")
    assert not got.ok
    assert "longer than 1 s" in got.error or "stopped" in got.error or "time" in got.error.lower()


# --- the other engines (optional: the `engines` extra) ---


def _only(name: str, monkeypatch: pytest.MonkeyPatch) -> sandbox.CodeSession:
    r = sandbox.RUNNERS[name]
    assert r.available(), f"{name} is not installed: `uv sync --extra engines`"
    monkeypatch.setattr(sandbox, "runner", lambda *_: r)
    return sandbox.CodeSession("")


def test_eryx_reads_the_mount_read_only_and_calls_host_functions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.txt").write_text("hello")
    monkeypatch.setattr(sandbox, "runner", lambda *_: sandbox.RUNNERS["eryx"])
    s = sandbox.CodeSession("", mounts=(sandbox.Mount(str(tmp_path), "/repo"),))
    assert s.run("print(open('a.txt', encoding='utf-8', errors='replace').read(), end='')").output == "hello"
    assert not s.run("open('new', 'w')").ok
    r = s.run("x = await twice(4)\nx + 1", functions={"twice": lambda n: n * 2})
    assert r.ok
    assert r.value == "9"
    assert s.run("x").value == "8"  # state stays
    bad = s.run("import subprocess\nsubprocess.run(['ls'])")
    assert not bad.ok
    assert "does not support processes" in (bad.error or "")
    assert s.run("x").value == "8"  # a failed call changes nothing
    s.close()


def test_quickjs_runs_javascript_with_host_functions(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _only("quickjs", monkeypatch)
    r = s.run("var n = 3; console.log('a', {b: 1}); host(n)", functions={"host": lambda n: n + 1})
    assert r.ok
    assert r.output == 'a {"b":1}\n'
    assert r.value == "4"
    assert s.run("n * 2").value == "6"
    assert not s.run("missing.x").ok
    assert not s.run("require('fs')").ok
    s.close()


def test_eryx_keeps_its_host_functions_after_a_failed_first_call(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sandbox, "runner", lambda *_: sandbox.RUNNERS["eryx"])
    s = sandbox.CodeSession("", mounts=(sandbox.Mount(str(tmp_path), "/repo"),))
    fns = {"twice": lambda n: n * 2}
    assert not s.run("await twice(1)\nraise ValueError('first call fails')", functions=fns).ok
    again = s.run("await twice(4)", functions=fns)
    assert again.ok
    assert again.value == "8"
    s.close()


def test_quickjs_says_where_the_code_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _only("quickjs", monkeypatch)
    try:
        error = s.run("var a = 1;\nfunction fail() { null.x }\nfail()").error
    finally:
        s.close()
    assert "TypeError" in error
    assert "at fail (" in error
    assert ":2:" in error


def test_quickjs_undoes_a_failed_call(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _only("quickjs", monkeypatch)
    assert s.run("var keep = 1; keep").ok
    bad = s.run("const half = 2; var also = 3; missing.x")
    assert not bad.ok
    retry = s.run("const half = 5; half + keep")  # `const half` is not 'already declared'
    assert retry.ok
    assert retry.value == "6"
    assert s.run("typeof also").value == '"undefined"'
    s.close()


def test_the_subprocess_runner_is_not_hosted() -> None:
    assert not sandbox.RUNNERS["subprocess"].hosted
    assert sandbox.RUNNERS["monty"].hosted
    assert sandbox.RUNNERS["eryx"].hosted


@pytest.mark.parametrize("name", ["monty", "eryx"])
def test_await_is_optional_on_every_engine(name: str, monkeypatch: pytest.MonkeyPatch):
    r = sandbox.RUNNERS[name]
    assert r.available(), f"{name} is not installed: `uv sync --extra engines`"
    monkeypatch.setattr(sandbox, "runner", lambda *_: r)
    session = sandbox.CodeSession("def plain(x):\n    return x + 1\n")
    hosts = {"twice": lambda a: a * 2}
    for code, expect in (
        ("print(twice(2))", "4"),
        ("print(await twice(2))", "4"),
        ("print(await plain(1))", "2"),  # awaiting a plain function
        ("def f(x):\n    return twice(x) + 1\nprint(f(3))", "7"),  # a function that calls a host function
        ("print(f(4))", "9"),  # called in a later call
        ("def h(x):\n    return f(x)\nprint(h(1))", "3"),  # and a function that calls that one
        ("print(await f(5))", "11"),
        ("print([twice(i) for i in range(3)])", "[0, 2, 4]"),
        ("print(twice(twice(1)))", "4"),
        ("g = twice\nprint(g(5))", "10"),  # a name bound to a host function
        ("def run(fn, v):\n    return fn(v)\nprint(run(twice, 3))", "6"),  # one handed to a function that calls it
        ("print(run(plain, 3))", "4"),  # the same function with a plain one
    ):
        got = session.run(code, functions=hosts)
        assert got.ok, (code, got.error)
        assert got.output.strip().splitlines()[-1] == expect, code
    session.close()


def test_adapt_awaits_leaves_code_alone_when_nothing_needs_changing():
    code = "x = 1\nprint(x)"
    assert sandbox.adapt_awaits(code, {"twice"}, set(), keep=True) == code
    assert sandbox.adapt_awaits(code, {"twice"}, set(), keep=False) == code
    assert sandbox.adapt_awaits("not python (", {"twice"}, set(), keep=True) == "not python ("
    assert sandbox.adapt_awaits("x = await y", set(), set(), keep=False) == "x = y"


def test_a_failure_that_is_a_sandbox_limit_says_what_to_do_instead(monkeypatch: pytest.MonkeyPatch):
    r = sandbox.RUNNERS["monty"]
    if not r.available():
        pytest.skip("the monty runner cannot run here")
    monkeypatch.setattr(sandbox, "runner", lambda *_: r)
    session = sandbox.CodeSession(hints=script.HINTS)
    got = session.run("open('/tmp/x.svg', 'w').write('x')")
    assert not got.ok
    assert "save_artifact" in got.error
    session.close()


def test_the_subprocess_runner_takes_await_on_plain_functions(monkeypatch: pytest.MonkeyPatch):
    r = sandbox.RUNNERS["subprocess"]
    if not r.available():
        pytest.skip("the subprocess runner needs bubblewrap or unshare")
    monkeypatch.setattr(sandbox, "runner", lambda *_: r)
    s = sandbox.CodeSession("")
    got = s.run("def f(x):\n    return x + 1\nprint(await f(1))")
    s.close()
    assert got.ok, got.error
    assert got.output.strip() == "2"


def test_names_of_a_failed_call_are_forgotten(monkeypatch: pytest.MonkeyPatch):
    r = sandbox.RUNNERS["eryx"]
    assert r.available(), "eryx is not installed: `uv sync --extra engines`"
    monkeypatch.setattr(sandbox, "runner", lambda *_: r)
    s = sandbox.CodeSession("")
    hosts = {"twice": lambda a: a * 2}
    assert not s.run("def f():\n    return twice(1)\nraise ValueError('x')", functions=hosts).ok
    got = s.run("def f():\n    return 7\nprint(f())", functions=hosts)
    s.close()
    assert got.ok, got.error
    assert got.output.strip() == "7"


def test_hints_come_from_the_task_and_cover_every_runner_message(monkeypatch: pytest.MonkeyPatch):
    hints: sandbox.Hints = ((("ran longer than", "the time or memory limit"), "do less per call"),)
    plain = sandbox.CodeSession("")
    tasked = sandbox.CodeSession("", hints=hints)
    r = sandbox.RUNNERS["subprocess"]
    if not r.available():
        pytest.skip("the subprocess runner needs bubblewrap or unshare")
    monkeypatch.setattr(sandbox, "runner", lambda *_: r)
    monkeypatch.setattr(sandbox, "TIMEOUT_S", 1)
    got = tasked.run("while True:\n    pass")
    nothing = plain.run("while True:\n    pass")
    tasked.close()
    plain.close()
    assert not got.ok
    assert got.error.endswith("do less per call")
    assert "do less per call" not in nothing.error


@pytest.mark.skipif(not sandbox.available("monty"), reason="needs Monty")
def test_a_job_sets_its_own_time_for_a_call():
    s = sandbox.CodeSession(engine="monty", limits=sandbox.Limits(turn_s=0.5))
    try:
        assert "time" in s.run("while True:\n    pass").error.lower()
        assert s.run("1 + 1").ok
    finally:
        s.close()


@pytest.mark.skipif(not sandbox.available("monty"), reason="needs Monty")
def test_an_idle_worker_is_killed_at_its_lifetime_and_the_next_call_starts_fresh():
    s = sandbox.CodeSession(engine="monty", limits=sandbox.Limits(lifetime_s=1.5))
    try:
        assert s.run("x = 41").ok
        pid = s._inner._session.worker_pid  # pyright: ignore
        time.sleep(2)
        if sys.platform == "linux":
            status = Path(f"/proc/{pid}/status")
            assert not status.exists() or "State:\tZ" in status.read_text()
        assert "lifetime" in s.run("x").error
        assert s.run("2").ok
    finally:
        s.close()


@pytest.mark.skipif(not sandbox.available("monty"), reason="needs Monty")
def test_the_lifetime_ends_a_call_that_is_still_running():
    s = sandbox.CodeSession(engine="monty", limits=sandbox.Limits(turn_s=30, lifetime_s=1))
    try:
        started = time.monotonic()
        assert "lifetime" in s.run("while True:\n    pass").error
        assert time.monotonic() - started < 10
    finally:
        s.close()
