"""Code execution for an agent session, behind one interface so the sandbox can be swapped.

A run may be given a tool that takes a short Python script, runs it in a sandbox and hands what it printed to the task
(`code_tool`). The sandbox is a `Runner`: **Monty** (Pydantic's Python interpreter in Rust; no filesystem, environment,
network or host imports exist inside it; time, memory and recursion limits) is the default, and the **subprocess** runner
(bubblewrap with a read-only `/usr`, no home and no network, the system Python and rlimits; else `unshare -rn`) is the
fallback and the reference. `sandbox_runner` (setting) is `auto`, or the name of one in `RUNNERS`. Code is never run
unsandboxed: with no runner available the tool is simply not offered.

Nothing here knows what the code is for. A task supplies a **prelude** (helper functions run first in the same namespace;
its own seeded randomness, so a run is repeatable) and decides what to do with the output; diagrams (`diagrams/script.py`)
use it to print SVG parts. The result carries a `digest` of the output, which a task records in its ledger so that a replay
can check it is rebuilding the same thing."""

import hashlib
import importlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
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

_RUNNER = """
import resource
resource.setrlimit(resource.RLIMIT_CPU, ({cpu}, {cpu}))
resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))
resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
ns = {{"__name__": "__main__"}}
exec(compile(open("prelude.py").read(), "prelude.py", "exec"), ns)
exec(compile(open("script.py").read(), "script.py", "exec"), ns)
"""


@dataclass(frozen=True)
class SandboxResult:
    ok: bool
    output: str = ""
    error: str = ""

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.output.encode()).hexdigest()[:16]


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


def _run_subprocess(code: str, prelude: str) -> SandboxResult:
    if len(code) > MAX_CODE:
        return SandboxResult(False, error=f"The code is {len(code)} characters; the most is {MAX_CODE}.")
    scratch = Path(tempfile.mkdtemp(prefix="strata-script-"))
    try:
        (scratch / "prelude.py").write_text(prelude)
        (scratch / "script.py").write_text(code)
        (scratch / "runner.py").write_text(_RUNNER.format(cpu=TIMEOUT_S))
        argv = sandbox_command(scratch)
        if argv is None:
            return SandboxResult(False, error="Code cannot be run on this machine: it cannot be sandboxed here.")
        env = {"PATH": "/usr/bin", "LC_ALL": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"}
        popen = subprocess.Popen(  # noqa: S603 - argv is fixed here, only the script file's text is the author's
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
        if len(out) > MAX_OUTPUT:
            return SandboxResult(False, error=f"The code printed {len(out)} bytes; the most is {MAX_OUTPUT}.")
        if popen.returncode != 0:
            lines = [
                ln
                for ln in err.decode("utf-8", "replace").strip().splitlines()
                if "exec(compile" not in ln and "~^" not in ln
            ]
            tail = lines[-6:] or [f"it was stopped (exit {popen.returncode}): the time or memory limit"]
            return SandboxResult(False, error="The code failed:\n" + "\n".join(tail))
        return SandboxResult(True, output=out.decode("utf-8", "replace"))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _subprocess_available() -> bool:
    return sandbox_command(Path("/nonexistent")) is not None


def _run_monty(code: str, prelude: str) -> SandboxResult:
    import pydantic_monty as monty

    lines: list[str] = []
    size = 0

    def collect(_stream: str, text: str) -> None:
        nonlocal size
        size += len(text)
        if size <= MAX_OUTPUT:
            lines.append(text)

    limits = monty.ResourceLimits(
        max_feed_duration_secs=float(TIMEOUT_S), max_memory=256 << 20, max_recursion_depth=200
    )
    try:
        with monty.Monty() as pool, pool.checkout(limits=limits) as session:
            session.feed_run(prelude, print_callback=collect)
            session.feed_run(code, print_callback=collect)
    except monty.MontyError as e:
        return SandboxResult(False, error=f"The code failed: {str(e).strip()[-600:]}")
    if size > MAX_OUTPUT:
        return SandboxResult(False, error=f"The code printed {size} characters; the most is {MAX_OUTPUT}.")
    return SandboxResult(True, output="".join(lines))


def _monty_available() -> bool:
    try:
        importlib.import_module("pydantic_monty")
    except ImportError:
        return False
    return True


class Runner(Protocol):
    """Runs the author's script in a sandbox. A runner that cannot run here says so (`available`)."""

    @property
    def name(self) -> str: ...

    def available(self) -> bool: ...

    def run(self, code: str, prelude: str) -> SandboxResult: ...


@dataclass(frozen=True)
class _Runner:
    name: str
    _available: Callable[[], bool]
    _run: Callable[[str, str], SandboxResult]

    def available(self) -> bool:
        return self._available()

    def run(self, code: str, prelude: str) -> SandboxResult:
        return self._run(code, prelude)


RUNNERS: dict[str, Runner] = {
    "monty": _Runner("monty", _monty_available, _run_monty),
    "subprocess": _Runner("subprocess", _subprocess_available, _run_subprocess),
}
_AUTO = ("monty", "subprocess")


def runner() -> Runner | None:
    """The configured runner (`sandbox_runner`: auto, or a name in `RUNNERS`), or None when none can run here."""
    from strataagent import settings

    wanted = settings.sandbox_runner()
    names = _AUTO if wanted == "auto" else (wanted,)
    for name in names:
        r = RUNNERS.get(name)
        if r is not None and r.available():
            return r
    return None


def available() -> bool:
    return runner() is not None


def run_code(code: str, *, prelude: str = "") -> SandboxResult:
    """Run `code` after `prelude` (both Python, one namespace) and return what it printed, or why it failed."""
    if len(code) > MAX_CODE:
        return SandboxResult(False, error=f"The code is {len(code)} characters; the most is {MAX_CODE}.")
    r = runner()
    if r is None:
        return SandboxResult(False, error="Scripts are not available on this machine: no sandbox can run here.")
    return r.run(code, prelude)


def code_tool(
    *,
    name: str,
    description: str,
    prelude: str,
    handle: Callable[[ToolContext, dict[str, Any], SandboxResult], ToolResult],
    extra_properties: dict[str, Any] | None = None,
    read_only: bool = False,
) -> ToolSpec | None:
    """A tool that runs the `code` argument in the sandbox after `prelude` and passes the result to `handle`, which turns
    it into the tool's answer (it is called with a failed result too, to say what failed in the task's words). None when
    no runner can run here, so the tool is not offered."""
    if not available():
        return None

    def _handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        code = args.get("code")
        if not isinstance(code, str) or not code.strip():
            return ToolResult(text="Error: pass 'code': the Python to run.", is_error=True)
        return handle(ctx, args, run_code(code, prelude=prelude))

    return ToolSpec(
        name=name,
        description=description,
        parameters={
            "type": "object",
            "properties": {"code": {"type": "string"}, **(extra_properties or {})},
            "required": ["code"],
        },
        handler=_handle,
        read_only=read_only,
    )
