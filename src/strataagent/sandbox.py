"""A persistent Python sandbox for an agent session, behind one interface so the engine can be swapped.

A run may be given two tools, `run_python` and `get_python_docs` (`code_tools`). `run_python(code, reset=False)` executes
code in a **persistent REPL scoped to the task**: functions, imports and variables survive from call to call, so the model
defines a helper once, inspects a result, and improves it without writing the same code again. `reset=True` starts clean.
The value of the last expression is returned, as in a notebook, with what the code printed. `get_python_docs` answers with
what the task says about its helpers and what the sandbox allows.

The engine is a `Runner`: **Monty** (Pydantic's Python interpreter in Rust; no filesystem, environment, network or host
imports exist inside it; limits on time, memory and recursion; it keeps state across calls natively) is the default, and the
**subprocess** runner (bubblewrap with a read-only `/usr`, no home and no network, the system Python and rlimits; else
`unshare -rn`) is the fallback and the reference. It has no live process to keep: it re-runs the cells that succeeded, in
order, before each new one, so a script must be repeatable (`random` is the prelude's business). `sandbox_runner` (setting)
is `auto`, or a name in `RUNNERS`. Code is never run unsandboxed: with no runner available the tools are not offered.

Nothing here knows what the code is for. A task supplies a **prelude** (helpers run first in the session) and decides what
the output means; diagrams (`diagrams/script.py`) print SVG parts. The result has a `digest`, which a task records in its
ledger so a replay can check it rebuilt the same thing. The session itself is rebuilt by replaying the ledger's
`run_python` calls in order, like any other state-changing tool."""

import contextlib
import hashlib
import importlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from strataagent.review import tools as review_tools
from strataagent.tools import ToolContext, ToolResult, ToolSpec

TIMEOUT_S = 10
MAX_OUTPUT = 150_000
MAX_CODE = 20_000
_PYTHON = "/usr/bin/python3"
_SENT = "\x00CELL\x00"
_VALUE = "\x00VALUE\x00"

# What the sandbox allows, for `get_python_docs` (a task adds its own helpers after it).
BASE_DOCS = """Python in a sandbox: a subset of Python 3 (functions, classes, comprehensions, f-strings, math, random, re, json
and most built-in types). No network, no files, no environment, and nothing else can be imported. Each call has a 10 second
limit and the memory is limited. State persists between calls in this task: functions, imports and variables you define stay,
so define a helper once and call it later. `reset=true` starts from a clean session. What the code prints comes back as
`output`, and the value of the last expression as `value`."""

_RUNNER = """
import ast, json, resource, sys
resource.setrlimit(resource.RLIMIT_CPU, ({cpu}, {cpu}))
resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))
resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
cells = json.load(open("cells.json"))
ns = {{"__name__": "__main__"}}


def go(src, last):
    body = ast.parse(src).body
    tail = body.pop().value if last and body and isinstance(body[-1], ast.Expr) else None
    exec(compile(ast.Module(body, []), "cell", "exec"), ns)
    return None if tail is None else eval(compile(ast.Expression(tail), "cell", "eval"), ns)


for src in cells[:-1]:
    go(src, False)
sys.stdout.write({sent!r})
sys.stdout.flush()
v = go(cells[-1], True)
if v is not None:
    sys.stdout.write({value!r} + repr(v))
"""


@dataclass(frozen=True)
class SandboxResult:
    ok: bool
    output: str = ""
    error: str = ""
    value: str = ""

    @property
    def digest(self) -> str:
        return hashlib.sha256((self.output + "\x00" + self.value).encode()).hexdigest()[:16]


class RunnerSession(Protocol):
    def feed(self, code: str) -> SandboxResult: ...

    def close(self) -> None: ...


class Runner(Protocol):
    """An engine. A runner that cannot run here says so (`available`)."""

    @property
    def name(self) -> str: ...

    def available(self) -> bool: ...

    def open(self, prelude: str) -> RunnerSession: ...


# --- the subprocess runner ---


def sandbox_command(scratch: Path) -> list[str] | None:
    """The argv that runs `runner.py` in `scratch` with no network and nothing of the host but a read-only /usr, or None."""
    bwrap = shutil.which("bwrap")
    if bwrap and Path(_PYTHON).exists():
        return [
            bwrap,
            *["--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib"],
            *["--symlink", "usr/lib", "/lib64", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"],  # noqa: S108
            *["--unshare-all", "--die-with-parent", "--new-session", "--ro-bind", str(scratch), "/work"],
            *["--chdir", "/work", _PYTHON, "-I", "-S", "runner.py"],
        ]
    prefix = review_tools.isolation_prefix()
    if prefix is not None:
        return [*prefix, sys.executable, "-I", "runner.py"]
    return None


def _clip(text: str) -> str:
    return text if len(text) <= 400 else text[:200] + " ... " + text[-200:]


class _SubprocessSession:
    def __init__(self, prelude: str) -> None:
        self.cells: list[str] = [prelude]

    def close(self) -> None:
        self.cells = []

    def feed(self, code: str) -> SandboxResult:
        scratch = Path(tempfile.mkdtemp(prefix="strata-code-"))
        try:
            (scratch / "cells.json").write_text(json.dumps([*self.cells, code]))
            (scratch / "runner.py").write_text(_RUNNER.format(cpu=TIMEOUT_S, sent=_SENT, value=_VALUE))
            argv = sandbox_command(scratch)
            if argv is None:
                return SandboxResult(False, error="Code cannot be run on this machine: it cannot be sandboxed here.")
            env = {"PATH": "/usr/bin", "LC_ALL": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"}
            popen = subprocess.Popen(  # noqa: S603 - argv is fixed here, only the cells file's text is the model's
                argv,
                cwd=scratch,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            try:
                out, err = popen.communicate(timeout=TIMEOUT_S + 2)
            except subprocess.TimeoutExpired:
                os.killpg(popen.pid, signal.SIGKILL)
                popen.communicate()
                return SandboxResult(False, error=f"The code ran longer than {TIMEOUT_S} s and was stopped.")
            if popen.returncode != 0:
                lines = [
                    ln
                    for ln in err.decode("utf-8", "replace").strip().splitlines()
                    if "go(" not in ln and "~^" not in ln and "exec(compile" not in ln and "eval(compile" not in ln
                ]
                tail = lines[-6:] or [f"it was stopped (exit {popen.returncode}): the time or memory limit"]
                return SandboxResult(False, error="The code failed:\n" + "\n".join(tail))
            text = out.decode("utf-8", "replace")
            text = text.split(_SENT, 1)[-1]
            text, _, value = text.partition(_VALUE)
            if len(text) > MAX_OUTPUT:
                return SandboxResult(False, error=f"The code printed {len(text)} characters; the most is {MAX_OUTPUT}.")
            self.cells.append(code)
            return SandboxResult(True, output=text, value=value)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


def _subprocess_available() -> bool:
    return sandbox_command(Path("/nonexistent")) is not None


# --- the Monty runner ---


def _mute(_stream: str, _text: str) -> None:
    """A rebuild's output was already given when the call first ran."""


class _MontySession:
    """Monty keeps state across calls natively. A call that fails may have changed it half way, so it is rebuilt from the
    prelude and the calls that succeeded: a failed call has no effect, as with the subprocess runner."""

    def __init__(self, prelude: str) -> None:
        self._monty: Any = importlib.import_module("pydantic_monty")
        self._prelude = prelude
        self._cells: list[str] = []
        self._stack: contextlib.ExitStack | None = None
        self._session: Any = None
        self._start()

    def _start(self) -> None:
        self.close()
        limits = self._monty.ResourceLimits(
            max_feed_duration_secs=float(TIMEOUT_S), max_memory=256 << 20, max_recursion_depth=200
        )
        stack = contextlib.ExitStack()
        pool = stack.enter_context(self._monty.Monty())
        self._session = stack.enter_context(pool.checkout(limits=limits))
        self._stack = stack
        self._session.feed_run(self._prelude, print_callback=_mute)
        for cell in self._cells:
            self._session.feed_run(cell, print_callback=_mute)

    def close(self) -> None:
        if self._stack is not None:
            self._stack.close()
        self._stack = None

    def feed(self, code: str) -> SandboxResult:
        lines: list[str] = []
        size = 0

        def collect(_stream: str, text: str) -> None:
            nonlocal size
            size += len(text)
            if size <= MAX_OUTPUT:
                lines.append(text)

        try:
            value = self._session.feed_run(code, print_callback=collect)
        except self._monty.MontyError as e:
            self._start()
            return SandboxResult(False, error=f"The code failed: {_clip(str(e).strip())}")
        if size > MAX_OUTPUT:
            self._start()
            return SandboxResult(False, error=f"The code printed {size} characters; the most is {MAX_OUTPUT}.")
        self._cells.append(code)
        return SandboxResult(True, output="".join(lines), value="" if value is None else repr(value))


def _monty_available() -> bool:
    try:
        importlib.import_module("pydantic_monty")
    except ImportError:
        return False
    return True


@dataclass(frozen=True)
class _Runner:
    name: str
    _available: Callable[[], bool]
    _open: Callable[[str], RunnerSession]

    def available(self) -> bool:
        return self._available()

    def open(self, prelude: str) -> RunnerSession:
        return self._open(prelude)


RUNNERS: dict[str, Runner] = {
    "monty": _Runner("monty", _monty_available, _MontySession),
    "subprocess": _Runner("subprocess", _subprocess_available, _SubprocessSession),
}
_AUTO = ("monty", "subprocess")


def runner() -> Runner | None:
    """The configured runner (`sandbox_runner`: auto, or a name in `RUNNERS`), or None when none can run here."""
    from strataagent import settings

    wanted = settings.sandbox_runner()
    for name in _AUTO if wanted == "auto" else (wanted,):
        r = RUNNERS.get(name)
        if r is not None and r.available():
            return r
    return None


def available() -> bool:
    return runner() is not None


# --- the session a task holds ---


class CodeSession:
    """A persistent REPL scoped to one agent task: the prelude, then every call's code in one namespace. Opened on first
    use and closed when the session is dropped, so a task that never runs code costs nothing."""

    def __init__(self, prelude: str = "") -> None:
        self.prelude = prelude
        self.calls = 0
        self._inner: RunnerSession | None = None
        self._finalizer: weakref.finalize[..., Any] | None = None

    def _open(self) -> RunnerSession:
        if self._inner is None:
            r = runner()
            if r is None:
                raise RuntimeError("Code cannot be run on this machine: no sandbox can run here.")
            self._inner = r.open(self.prelude)
            self._finalizer = weakref.finalize(self, self._inner.close)
        return self._inner

    def reset(self) -> None:
        if self._inner is not None:
            self._inner.close()
        self._inner = None
        self.calls = 0

    def close(self) -> None:
        self.reset()

    def run(self, code: str, *, reset: bool = False) -> SandboxResult:
        if len(code) > MAX_CODE:
            return SandboxResult(False, error=f"The code is {len(code)} characters; the most is {MAX_CODE}.")
        if reset:
            self.reset()
        try:
            result = self._open().feed(code)
        except RuntimeError as e:
            return SandboxResult(False, error=str(e))
        self.calls += 1
        return result


def run_code(code: str, *, prelude: str = "") -> SandboxResult:
    """One-off: `code` after `prelude` in a fresh session that is closed afterwards."""
    s = CodeSession(prelude)
    try:
        return s.run(code)
    finally:
        s.close()


def code_tools(
    session: CodeSession,
    *,
    docs: str = "",
    handle: Callable[[ToolContext, dict[str, Any], SandboxResult], ToolResult] | None = None,
    extra_properties: dict[str, Any] | None = None,
    description: str = "",
) -> list[ToolSpec]:
    """`run_python` and `get_python_docs` over `session` (none when no runner can run here, so they are not offered).

    `handle` turns a result into the tool's answer: the task's chance to do something with the output (diagrams apply the
    SVG the code emitted). It is called with a failed result too. Without it the answer is the result as JSON."""
    if not available():
        return []

    def _answer(result: SandboxResult) -> ToolResult:
        if not result.ok:
            return ToolResult(text=f"Error: {result.error}", is_error=True)
        return ToolResult(text=json.dumps({"output": result.output, "value": result.value, "digest": result.digest}))

    def _run(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        code = args.get("code")
        if not isinstance(code, str) or not code.strip():
            return ToolResult(text="Error: pass 'code': the Python to run.", is_error=True)
        result = session.run(code, reset=bool(args.get("reset")))
        return handle(ctx, args, result) if handle is not None else _answer(result)

    def _docs(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        return ToolResult(text=BASE_DOCS + ("\n\n" + docs.strip() if docs.strip() else ""))

    return [
        ToolSpec(
            name="run_python",
            description=(
                "Run Python in a persistent, isolated sandbox: what you define (functions, variables) stays for later calls. "
                "Returns what it printed and the value of the last expression. `reset` starts clean. "
                + (description + " " if description else "")
                + "Call get_python_docs for what is available."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "code": {"type": "string"},
                    "reset": {"type": "boolean", "description": "Discard everything defined so far first."},
                    **(extra_properties or {}),
                },
                "required": ["code"],
            },
            handler=_run,
        ),
        ToolSpec(
            name="get_python_docs",
            description="What the Python sandbox allows and the helper functions this task provides, with examples.",
            parameters={"type": "object", "properties": {}},
            handler=_docs,
            read_only=True,
        ),
    ]


__all__ = [
    "BASE_DOCS",
    "RUNNERS",
    "CodeSession",
    "Runner",
    "RunnerSession",
    "SandboxResult",
    "available",
    "code_tools",
    "run_code",
    "runner",
]
