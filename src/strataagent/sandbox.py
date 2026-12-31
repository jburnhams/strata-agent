"""A persistent Python sandbox for an agent session, behind one interface so the engine can be swapped.

A run may be given two tools, `run_python` and `get_python_docs` (`code_tools`). `run_python(code, reset=False)` executes
code in a **persistent REPL scoped to the task**: functions, imports and variables survive from call to call, so the model
defines a helper once, inspects a result, and improves it without writing the same code again. `reset=True` starts clean.
The value of the last expression is returned, as in a notebook, with what the code printed. Code can also **return files**:
`save_artifact(name, content, media_type)` (text or bytes) leaves the sandbox as an artifact, stored through the existing
artifact store (`artifacts.py`) and attached to the tool's result like any other, so the run's tooling shows, links and
reuses it (images are shown to the model). Files travel as marked lines of the output, which the session strips, so it
works the same on every runner and the sandbox still reaches nothing but its output. `get_python_docs` answers with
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
`run_python` calls in order, like any other state-changing tool.

**Provenance.** Three kinds of state live differently: the REPL's variables and functions last as long as the task; generated
source scripts and generated artifacts are persistent and content-addressed (so versioned by their hash). The source that made an
artifact is worth more than the artifact, so every file the code returns gets a **provenance record** (an artifact of kind
`provenance`, JSON) and a **generator source** (an artifact of kind `generator_source`: the prelude and every call that
succeeded since the last reset, in order, as one script, because the last snippet alone may depend on earlier definitions).
The record has the content hash, the generator, the ordered history (each call's code and output digest, and which host
functions it used), the runtime and library versions, the execution parameters, the input artifacts the code read
(`read_artifact`) and the parent artifact it was derived from (`save_artifact(..., parent=)`). That gives reproducibility
(`reproduce` re-runs the generator and compares hashes), cheap modification (edit the source and run it again), provenance and
reusable generators. Monty's own snapshots are an optimisation for undoing a failed call, never the stored form."""

import ast
import contextlib
import functools
import hashlib
import importlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from strataagent import artifacts
from strataagent.review import tools as review_tools
from strataagent.tools import ToolContext, ToolResult, ToolSpec

# The limits are there to stop a runaway, not slow work, so they are far above what real work takes on a busy machine.
TIMEOUT_S = 600  # the default time for one call into a sandbox (a turn)
LIFETIME_S = 6 * 3600  # the default time one sandbox may live, busy or idle
MAX_OUTPUT = 150_000
MAX_CODE = 20_000
# The most host-function calls (tool calls from code) one call may make: a loop that calls one per item still ends.
MAX_HOST_CALLS = 500
_PYTHON = "/usr/bin/python3"
_SENT = "\x00CELL\x00"
_VALUE = "\x00VALUE\x00"

_ARTIFACT = "\x1eARTIFACT\x1e"
_SHOWN = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})
MAX_FILES = 20
MAX_FILE_BYTES = 5 << 20
MAX_FILES_BYTES = 15 << 20

# Defined first in every session: how code hands a file to the host.
_PRELUDE_SOURCE = """
import json


def save_artifact(name, content, media_type="text/plain", parent=None):
    \"\"\"Return a file from the sandbox as an artifact: `content` is text or bytes; `parent` is the artifact it derives from.\"\"\"
    raw = content.encode("utf-8") if isinstance(content, str) else bytes(content)
    if len(raw) > @LIMIT@:
        raise ValueError("save_artifact: a file may be at most @LIMIT@ bytes")
    print("@MARK@" + json.dumps({"name": str(name), "media_type": str(media_type), "hex": raw.hex(), "parent": None if parent is None else str(parent)}))
"""
BASE_PRELUDE = _PRELUDE_SOURCE.replace("@LIMIT@", str(MAX_FILE_BYTES)).replace(
    "@MARK@", _ARTIFACT.encode("unicode_escape").decode()
)

# What the sandbox allows, for `get_python_docs` (a task adds its own helpers after it).
BASE_DOCS = """Python in a sandbox: a subset of Python 3 (functions, classes, comprehensions, f-strings, math, random, re, json
and most built-in types). No network, no files, no environment, and nothing else can be imported. Each call has a 10 second
limit and the memory is limited. State persists between calls in this task: functions, imports and variables you define stay,
so define a helper once and call it later. `reset=true` starts from a clean session. What the code prints comes back as
`output`, and the value of the last expression as `value`. save_artifact(name, content, media_type='text/plain', parent=None)
returns a file (text or bytes, at most 5 MB, up to 20 files a call) as an artifact; `parent` is the artifact ref it derives from.
The answer lists each with its sha256, its provenance record and its generator source (the code that made it, kept).
read_artifact(ref, start=0, length=100000) (Monty only) reads a text artifact, and counts as an input of what you save later."""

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
class SandboxFile:
    """A file the code returned with `save_artifact`; `ref` is set once the host has stored it."""

    name: str
    media_type: str
    data: bytes
    ref: artifacts.ArtifactRef | None = None
    parent: str | None = None
    provenance: artifacts.ArtifactRef | None = None
    generator: artifacts.ArtifactRef | None = None


@dataclass(frozen=True)
class SandboxResult:
    ok: bool
    output: str = ""
    error: str = ""
    value: str = ""
    files: tuple[SandboxFile, ...] = ()
    dropped: tuple[str, ...] = ()

    @property
    def digest(self) -> str:
        h = hashlib.sha256((self.output + "\x00" + self.value).encode())
        for f in self.files:
            h.update(f.name.encode() + hashlib.sha256(f.data).digest())
        return h.hexdigest()[:16]

    def listing(self) -> list[dict[str, Any]]:
        """The files for a tool's answer: name, type, size and the artifact's sha256 (after `code_tools` stored them)."""
        return [
            {
                "name": f.name,
                "media_type": f.media_type,
                "bytes": len(f.data),
                "sha256": f.ref.sha256 if f.ref else None,
                "provenance": f"artifact://{f.provenance.sha256}" if f.provenance else None,
                "generator_source": f"artifact://{f.generator.sha256}" if f.generator else None,
            }
            for f in self.files
        ]


def _split_files(output: str) -> tuple[str, list[SandboxFile], list[str]]:
    """The output without the marked file lines, the files, and what was dropped (over a limit or unreadable)."""
    kept: list[str] = []
    files: list[SandboxFile] = []
    dropped: list[str] = []
    total = 0
    for line in output.split("\n"):
        if not line.startswith(_ARTIFACT):
            kept.append(line)
            continue
        try:
            d = json.loads(line.removeprefix(_ARTIFACT))
            data = bytes.fromhex(str(d["hex"]))
            name, media = str(d["name"]) or "file", str(d["media_type"]) or "application/octet-stream"
        except (ValueError, KeyError, TypeError):
            dropped.append("a file that could not be read")
            continue
        if len(files) >= MAX_FILES or total + len(data) > MAX_FILES_BYTES or len(data) > MAX_FILE_BYTES:
            dropped.append(f"{name} (over the file limits)")
            continue
        total += len(data)
        parent = d.get("parent")
        files.append(SandboxFile(name, media, data, parent=None if parent is None else str(parent)))
    return "\n".join(kept), files, dropped


@dataclass(frozen=True)
class Mount:
    """A host folder the code can read, read-only, at `virtual_path` (symlinks, `..` and writes are refused by the engine). Monty only: the
    subprocess runner ignores mounts, so code that needs one must not be offered there."""

    host_path: str
    virtual_path: str = "/repo"


@dataclass(frozen=True)
class Limits:
    """How long a sandbox may take; a job that needs other times passes its own. `turn_s` bounds one call (None: `TIMEOUT_S`)
    and is enforced by the engine itself, so it holds even if the host dies. `lifetime_s` bounds the sandbox from its opening:
    a worker process is killed at that moment, and an engine inside our process is discarded at its next call."""

    turn_s: float | None = None
    lifetime_s: float = LIFETIME_S

    @property
    def turn(self) -> float:
        return float(self.turn_s if self.turn_s is not None else TIMEOUT_S)


class RunnerSession(Protocol):
    def feed(self, code: str, functions: dict[str, Callable[..., Any]] | None = None) -> SandboxResult:
        """Run `code`. `functions` are host functions the code may call by name; a runner that cannot offer them (the
        subprocess runner has no way back to the host) ignores them, and the code sees a NameError."""
        ...

    def close(self) -> None: ...


class Runner(Protocol):
    """An engine. A runner that cannot run here says so (`available`)."""

    @property
    def name(self) -> str: ...

    def available(self) -> bool: ...

    @property
    def language(self) -> str: ...

    @property
    def hosted(self) -> bool:
        """Whether code can read mounts and call host functions (`feed(functions=...)`); the subprocess runner cannot."""
        ...

    def open(self, prelude: str, mounts: tuple[Mount, ...] = (), limits: Limits = Limits()) -> RunnerSession: ...


# --- the subprocess runner ---


def _python_in_usr() -> str | None:
    """`/usr/bin/python3` with its links followed, if that is a real file under `/usr` (a link out to /etc/alternatives or a
    toolcache is not visible inside the sandbox, which sees only /usr), else None."""
    try:
        real = Path(_PYTHON).resolve(strict=True)
    except OSError:
        return None
    return str(real) if real.is_relative_to("/usr") else None


def _root_links() -> list[str]:
    """bwrap arguments that give the sandbox the host's /bin, /lib and /lib64 as they are: a link into /usr where the
    host merged them (the dynamic loader is found through them, and where it lives differs between distributions), the
    directory itself where it did not."""
    out: list[str] = []
    for name in ("bin", "sbin", "lib", "lib32", "lib64"):
        path = Path("/") / name
        if path.is_symlink():
            out += ["--symlink", os.readlink(path), str(path)]
        elif path.is_dir():
            out += ["--ro-bind", str(path), str(path)]
    return out


def sandbox_command(scratch: Path) -> list[str] | None:
    """The argv that runs `runner.py` in `scratch` with no network and nothing of the host but a read-only /usr, or None."""
    bwrap = shutil.which("bwrap")
    python = _python_in_usr()
    if bwrap and python:
        return [
            bwrap,
            *["--ro-bind", "/usr", "/usr"],
            *_root_links(),
            *["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"],  # noqa: S108
            *["--unshare-all", "--die-with-parent", "--new-session", "--ro-bind", str(scratch), "/work"],
            *["--chdir", "/work", python, "-I", "-S", "runner.py"],
        ]
    prefix = review_tools.isolation_prefix()
    if prefix is not None:
        return [*prefix, sys.executable, "-I", "runner.py"]
    return None


def _clip(text: str) -> str:
    return text if len(text) <= 400 else text[:200] + " ... " + text[-200:]


class _SubprocessSession:
    def __init__(self, prelude: str, mounts: tuple[Mount, ...] = (), limits: Limits = Limits()) -> None:
        del mounts
        self.turn = limits.turn
        self.cells: list[str] = [prelude]

    def close(self) -> None:
        self.cells = []

    def feed(self, code: str, functions: dict[str, Callable[..., Any]] | None = None) -> SandboxResult:
        del functions  # no way back to the host from a separate process
        scratch = Path(tempfile.mkdtemp(prefix="strata-code-"))
        try:
            (scratch / "cells.json").write_text(json.dumps([*self.cells, code]))
            (scratch / "runner.py").write_text(_RUNNER.format(cpu=max(1, round(self.turn)), sent=_SENT, value=_VALUE))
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
                out, err = popen.communicate(timeout=self.turn + 2)
            except subprocess.TimeoutExpired:
                os.killpg(popen.pid, signal.SIGKILL)
                popen.communicate()
                return SandboxResult(False, error=f"The code ran longer than {self.turn:g} s and was stopped.")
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
    """Monty keeps state across calls natively. A call that fails may have changed it half way, so after each good call the
    state is dumped, and a failed call is undone by restoring the dump into a fresh session: a failed call has no effect,
    as with the subprocess runner. It also lets code call host functions (`feed(code, functions)`)."""

    def __init__(self, prelude: str, mounts: tuple[Mount, ...] = (), limits: Limits = Limits()) -> None:
        self._turn = limits.turn
        self._deadline = time.monotonic() + limits.lifetime_s
        self._timer: threading.Timer | None = None
        self._monty: Any = importlib.import_module("pydantic_monty")
        self._stack: contextlib.ExitStack | None = None
        self._session: Any = None
        # Read-only mounts of host folders (the first one is the working folder), so code reads files with open(), pathlib and os.walk.
        self._mount: list[Any] = [
            self._monty.MountDir(host_path=m.host_path, virtual_path=m.virtual_path, mode="read-only") for m in mounts
        ]
        self._fs: dict[str, Any] = {"mount": self._mount, "cwd": mounts[0].virtual_path} if mounts else {}
        self._open(None)
        self._session.feed_run(prelude, print_callback=_mute, **self._fs)
        self._snap: bytes = self._session.dump()

    def _open(self, state: bytes | None) -> None:
        self.close()
        limits = self._monty.ResourceLimits(
            max_feed_duration_secs=self._turn, max_memory=256 << 20, max_recursion_depth=200
        )
        stack = contextlib.ExitStack()
        # `request_timeout` is the backstop for a worker that does not stop itself at the limit.
        pool = stack.enter_context(self._monty.Monty(request_timeout=self._turn + 5))
        self._session = stack.enter_context(pool.checkout(limits=limits))
        self._stack = stack
        # The pid is read now because it is None while a call is running.
        self._timer = threading.Timer(
            max(0.0, self._deadline - time.monotonic()), _kill_worker, [self._session.worker_pid]
        )
        self._timer.daemon = True
        self._timer.start()
        if state is not None:
            self._session.load_session(state)

    def close(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = None
        if self._stack is not None:
            self._stack.close()
        self._stack = None

    def feed(self, code: str, functions: dict[str, Callable[..., Any]] | None = None) -> SandboxResult:
        lines: list[str] = []
        size = 0

        def collect(_stream: str, text: str) -> None:
            nonlocal size
            size += len(text)
            if size <= MAX_OUTPUT:
                lines.append(text)

        try:
            value = self._session.feed_run(code, print_callback=collect, external_lookup=functions or {}, **self._fs)
        except self._monty.MontyError as e:
            if time.monotonic() >= self._deadline:  # its worker was killed: there is nothing to restore into
                raise RuntimeError("The sandbox reached its lifetime.") from e
            self._open(self._snap)
            return SandboxResult(False, error=f"The code failed: {_monty_error(e)}")
        if size > MAX_OUTPUT:
            self._open(self._snap)
            return SandboxResult(False, error=f"The code printed {size} characters; the most is {MAX_OUTPUT}.")
        self._snap = self._session.dump()
        return SandboxResult(True, output="".join(lines), value="" if value is None else repr(value))


def _monty_error(e: Any) -> str:
    """The exception, then where it was raised: `str(e)` alone names no line, so the model cannot tell which of its statements failed."""
    said = _clip(str(e).strip())
    try:
        trace = str(e.display()).strip()
    except Exception:  # the traceback is a help; the exception is the answer
        return said
    # The first frame is always in the call that just ran; another input name is code an earlier call defined.
    current = re.search(r"<python-input-(\d+)>", trace)

    def label(m: re.Match[str]) -> str:
        return "<this code>" if current and m[1] == current[1] else f"<earlier call {m[1]}>"

    lines = [ln for ln in re.sub(r"<python-input-(\d+)>", label, trace).splitlines() if ln.startswith(" ")]
    if not lines:
        return said
    if len(lines) > 16:
        lines = [*lines[:4], "  ...", *lines[-12:]]
    return said + "\nTraceback (line numbers are of the call each frame names):\n" + "\n".join(ln[:200] for ln in lines)


def _kill_worker(pid: int | None) -> None:
    """Ends a sandbox at its lifetime, whether it is busy or idle."""
    if pid is not None:
        with contextlib.suppress(OSError):
            os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))  # Windows has no SIGKILL; SIGTERM ends it there


def _monty_available() -> bool:
    try:
        importlib.import_module("pydantic_monty")
    except ImportError:
        return False
    return True


class _EryxSession:  # pragma: no cover - needs pyeryx
    """eryx (the `pyeryx` package): full CPython in WebAssembly. The mounts are read-only volumes (symlinks and `..` out of the
    folder are refused, writes fail); no network, no processes, no shell. Host functions are async there, so code calls them with
    `await name(...)` (top-level await works). A failed call is undone by restoring the state taken after the last good call."""

    language = "python"

    def __init__(self, prelude: str, mounts: tuple[Mount, ...] = (), limits: Limits = Limits()) -> None:
        eryx: Any = importlib.import_module("eryx")
        self._fns: dict[str, Callable[..., Any]] = {}
        self._named: set[str] = set()
        registry = eryx.CallbackRegistry()

        @registry.callback(name="_host", description="Call a host function by name.")
        def _host(name: str, args: list[Any], kwargs: dict[str, Any]) -> Any:
            fn = self._fns.get(name)
            if fn is None:
                raise NameError(f"no host function {name!r}")
            return fn(*args, **kwargs)

        bounds = eryx.ResourceLimits(
            execution_timeout_ms=int(limits.turn * 1000), max_memory_bytes=512 << 20, max_callback_invocations=100_000
        )
        self._session: Any = eryx.Session(
            volumes=[(m.host_path, m.virtual_path, True) for m in mounts] or None,
            callbacks=registry,
            resource_limits=bounds,
        )
        first = mounts[0].virtual_path if mounts else None
        self._run((f"import os\nos.chdir({first!r})\n" if first else "") + prelude)
        self._snap: Any = self._session.snapshot_state()
        self._snap_named: set[str] = set()  # the proxies the snapshot holds: a restore takes the others away

    def _run(self, code: str) -> str:
        return str(self._session.execute(code).stdout.decode("utf-8", "replace"))

    def close(self) -> None:
        self._session = None

    def _proxies(self, names: list[str]) -> str:
        fresh = [n for n in names if n not in self._named]
        self._named.update(fresh)
        return "".join(f"async def {n}(*a, **k):\n    return await _host({n!r}, list(a), k)\n" for n in fresh)

    def feed(self, code: str, functions: dict[str, Callable[..., Any]] | None = None) -> SandboxResult:
        self._fns = dict(functions or {})
        try:
            proxies = self._proxies(list(self._fns))
            if proxies:
                self._run(proxies)
            head, last = _split_last_expression(code)
            out = self._run(head)
            value = ""
            if last is not None:
                out += self._run("__eryx_value = " + last)
                value = self._run("print(repr(__eryx_value), end='')")
                if value == "None":
                    value = ""
        except Exception as e:
            self._session.restore_state(self._snap)
            self._named = set(self._snap_named)
            return SandboxResult(False, error=f"The code failed: {_clip(_eryx_error(e))}")
        if len(out) > MAX_OUTPUT:
            self._session.restore_state(self._snap)
            self._named = set(self._snap_named)
            return SandboxResult(False, error=f"The code printed {len(out)} characters; the most is {MAX_OUTPUT}.")
        self._snap = self._session.snapshot_state()
        self._snap_named = set(self._named)
        return SandboxResult(True, output=out, value=value)


def _eryx_error(e: Exception) -> str:  # pragma: no cover - see _EryxSession
    """The traceback's last lines: the user's frames and the exception, without the engine's own frames."""
    text = str(e).strip()
    lines = [ln for ln in text.splitlines() if "_eryx_exec" not in ln and 'File "<string>"' not in ln]
    return "\n".join(lines[-12:]) or text


def _split_last_expression(code: str) -> tuple[str, str | None]:  # pragma: no cover - see _EryxSession
    """(code without its last statement, that statement's source) when the last statement is an expression; else (code, None)."""
    try:
        tree = compile(code, "<code>", "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    except SyntaxError:
        return code, None
    if not isinstance(tree, ast.Module) or not tree.body or not isinstance(tree.body[-1], ast.Expr):
        return code, None
    node = tree.body[-1]
    if node.col_offset != 0:  # `import x; f(x)` on one line: the statements before it would be lost
        return code, None
    lines = code.splitlines()
    head = "\n".join(lines[: node.lineno - 1])
    expr = ast.get_source_segment(code, node.value)
    return (head, expr) if expr else (code, None)


def _eryx_available() -> bool:
    try:
        importlib.import_module("eryx")
    except ImportError:
        return False
    return True


# JavaScript: console.log and print collect into one buffer; host functions are plain functions.
_QJS_PRELUDE = """
var __out = [];
var __fmt = (a) => a.map(x => typeof x === 'string' ? x : JSON.stringify(x)).join(' ');
var console = { log: (...a) => { __out.push(__fmt(a)); }, error: (...a) => { __out.push(__fmt(a)); } };
var print = console.log;
"""


class _QuickJSSession:
    """quickjs-rs: JavaScript (QuickJS) in WebAssembly, driven from Python. No files, network, console or modules: the code reads
    the checkout through the host functions only. Declarations (`var`, `let`, functions) stay between calls."""

    language = "javascript"

    def __init__(self, prelude: str, mounts: tuple[Mount, ...] = (), limits: Limits = Limits()) -> None:
        self._turn = limits.turn
        self._qjs: Any = importlib.import_module("quickjs_rs")
        self._runtime: Any = self._qjs.Runtime(memory_limit=256 << 20)
        self._prelude = prelude
        self._cells: list[
            str
        ] = []  # the calls that succeeded: a failed call is undone by building the context again and running these
        self._named: set[str] = set()
        self._fns: dict[str, Callable[..., Any]] = {}
        self._ctx: Any = self._fresh()

    def _fresh(self) -> Any:
        ctx = self._runtime.new_context(timeout=self._turn)
        ctx.eval(_QJS_PRELUDE)
        if self._prelude:
            ctx.eval(self._prelude)
        return ctx

    def _rollback(self) -> None:
        """QuickJS has no snapshot: a call that failed (or printed too much) may have declared names (`const x`, so a retry would fail on the
        redeclaration), so the context is built again from the calls that succeeded, as the other runners restore their last good state."""
        with contextlib.suppress(Exception):
            self._ctx.close()
        self._ctx = self._fresh()
        self._named = set()
        for n in self._fns:
            self._install(n)
        for cell in self._cells:
            with contextlib.suppress(Exception):
                self._ctx.eval("__out.length = 0;")
                self._ctx.eval(cell)

    def close(self) -> None:
        for h in (self._ctx, self._runtime):
            with contextlib.suppress(Exception):
                h.close()

    def _install(self, name: str) -> None:
        def call(*args: Any) -> Any:
            return self._fns[name](*args)

        call.__name__ = name
        self._ctx.function(call)
        self._named.add(name)

    def feed(self, code: str, functions: dict[str, Callable[..., Any]] | None = None) -> SandboxResult:
        self._fns = dict(functions or {})
        for n in self._fns:
            if n not in self._named:
                self._install(n)
        try:
            self._ctx.eval("__out.length = 0;")
            value = self._ctx.eval(code)
            lines = self._ctx.eval("__out")
            out = "".join(f"{ln}\n" for ln in lines)
        except Exception as e:
            self._rollback()
            stack = str(getattr(e, "stack", None) or "").rstrip()
            where = f"\n{stack[:1200]}" if stack else ""
            return SandboxResult(False, error=f"The code failed: {_clip(str(e).strip())}{where}")
        if len(out) > MAX_OUTPUT:
            self._rollback()
            return SandboxResult(False, error=f"The code printed {len(out)} characters; the most is {MAX_OUTPUT}.")
        self._cells.append(code)
        shown = "" if value is None or value is self._qjs.UNDEFINED else json.dumps(value, default=str)
        return SandboxResult(True, output=out, value=shown)


def _quickjs_available() -> bool:
    try:
        importlib.import_module("quickjs_rs")
    except ImportError:
        return False
    return True


@dataclass(frozen=True)
class _Runner:
    name: str
    _available: Callable[[], bool]
    _open: Callable[..., RunnerSession]
    language: str = "python"
    hosted: bool = True

    def available(self) -> bool:
        return self._available()

    def open(self, prelude: str, mounts: tuple[Mount, ...] = (), limits: Limits = Limits()) -> RunnerSession:
        return self._open(prelude, mounts, limits)


RUNNERS: dict[str, Runner] = {
    "monty": _Runner("monty", _monty_available, _MontySession),
    "subprocess": _Runner("subprocess", _subprocess_available, _SubprocessSession, hosted=False),
    "eryx": _Runner("eryx", _eryx_available, _EryxSession),
    "quickjs": _Runner("quickjs", _quickjs_available, _QuickJSSession, "javascript"),
}
_AUTO = ("monty", "subprocess")


def runner(name: str = "") -> Runner | None:
    """The runner `name`, else the configured one (`sandbox_runner`: auto, or a name in `RUNNERS`); None when none can run here."""
    from strataagent import settings

    wanted = name or settings.sandbox_runner()
    for name in _AUTO if wanted == "auto" else (wanted,):
        r = RUNNERS.get(name)
        if r is not None and r.available():
            return r
    return None


def available(name: str = "") -> bool:
    return runner(name) is not None


def hosted(name: str = "") -> bool:
    """Whether the runner that would serve code can read mounts and call host functions, as a code tool over a checkout needs."""
    r = runner(name)
    return r is not None and r.hosted


# --- the session a task holds ---


# --- await is optional -------------------------------------------------------------------------------------------------------
# A host function is a plain call on Monty and an async one on eryx, and a model switches between the two styles without noticing
# (`await rect(...)` on a plain helper, `list_parts()` on eryx). Where the intent is clear the call is made to work: the code is
# rewritten before it runs so that exactly the host functions (and the functions the code defines that call them) are awaited on
# eryx, and nothing is on the other engines. Line numbers in a traceback follow the rewritten text, so code is only rewritten when
# something had to change.


def _own_awaits(fn: ast.AST) -> bool:
    """Whether `fn`'s own body (not a function nested in it) awaits something."""
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Await):
            return True
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
            continue
        stack.extend(ast.iter_child_nodes(node))
    return False


_AW = "__aw"  # awaits its argument when that is awaitable: a call through a parameter may be either kind
_AW_SOURCE = f"async def {_AW}(x):\n    return (await x) if hasattr(x, '__await__') else x\n"


class _AwaitFixer(ast.NodeTransformer):
    def __init__(self, asyncs: set[str], *, keep: bool, params: dict[str, set[str]]) -> None:
        self.asyncs = asyncs  # names that are awaited: host functions and the async defs so far
        self.keep = keep
        self.params = params  # per function: the parameters it calls, which may be async functions passed in
        self.scope: list[set[str]] = []
        self.changed = False

    def _through_param(self, call: ast.Call) -> bool:
        return bool(self.keep and self.scope and isinstance(call.func, ast.Name) and call.func.id in self.scope[-1])

    def _maybe(self, call: ast.Call) -> ast.AST:
        self.changed = True
        helper = ast.Call(func=ast.Name(id=_AW, ctx=ast.Load()), args=[call], keywords=[])
        return ast.copy_location(ast.Await(value=helper), call)

    def visit_Await(self, node: ast.Await) -> ast.AST:
        call = node.value
        if isinstance(call, ast.Call):
            self.generic_visit(call)  # its arguments, but the call itself is awaited (or not) here
            if self._through_param(call):
                return self._maybe(call)
            plain = isinstance(call.func, ast.Name) and (not self.keep or call.func.id not in self.asyncs)
            if plain:
                self.changed = True  # awaiting a plain function: the await is dropped
                return call
            return node
        if not self.keep:
            self.changed = True
            return self.visit(call)
        return self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        if self._through_param(node):
            return self._maybe(node)
        if self.keep and isinstance(node.func, ast.Name) and node.func.id in self.asyncs:
            self.changed = True
            return ast.copy_location(ast.Await(value=node), node)
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        self.scope.append(self.params.get(node.name, set()) if self.keep else set())
        try:
            self.generic_visit(node)
        finally:
            self.scope.pop()
        if self.keep and node.name in self.asyncs:
            self.changed = True
            fn = ast.AsyncFunctionDef(
                name=node.name,
                args=node.args,
                body=node.body,
                decorator_list=node.decorator_list,
                returns=node.returns,
                type_comment=node.type_comment,
            )
            return ast.copy_location(fn, node)
        return node


def _called_names(fn: ast.AST) -> set[str]:
    return {c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}


def adapt_awaits(code: str, hosts: set[str], asyncs: set[str], *, keep: bool) -> str:
    """`code` with `await` where the engine needs it (`keep`: eryx) and nowhere else. `asyncs` holds the names of the functions
    the code defined earlier that await, and the names bound to an async function; it is updated with the ones this code
    defines. A function that calls one of its parameters, and is given an async function to call, awaits the result of that
    call when it is awaitable."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code
    params: dict[str, set[str]] = {}
    if keep:
        defs = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
        calls = [(c.func.id, c) for c in ast.walk(tree) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)]
        aliases = [  # (new name, the name it is bound to)
            (a.targets[0].id, a.value.id)
            for a in ast.walk(tree)
            if isinstance(a, ast.Assign)
            and len(a.targets) == 1
            and isinstance(a.targets[0], ast.Name)
            and isinstance(a.value, ast.Name)
        ]
        # A function that calls an async one is async itself, and so are its callers, and so is a name bound to one:
        # find them all before rewriting.
        grow = True
        while grow:
            grow = False
            known = hosts | asyncs
            for new, old in aliases:
                if old in known and new not in asyncs:
                    asyncs.add(new)
                    grow = True
            for fn in defs:
                if fn.name in asyncs or fn.name in hosts:
                    continue
                if _own_awaits(fn) or _called_names(fn) & known:
                    asyncs.add(fn.name)
                    grow = True
            # A function given an async function as an argument, which it calls: it awaits that call.
            for fn in defs:
                names = [a.arg for a in fn.args.posonlyargs + fn.args.args]
                called = _called_names(fn)
                for callee, c in calls:
                    if callee != fn.name:
                        continue
                    given = {
                        names[i]
                        for i, a in enumerate(c.args)
                        if i < len(names) and isinstance(a, ast.Name) and a.id in known
                    }
                    given |= {
                        k.arg
                        for k in c.keywords
                        if k.arg in names and isinstance(k.value, ast.Name) and k.value.id in known
                    }
                    take = (given & called) - params.get(fn.name, set())
                    if take:
                        params.setdefault(fn.name, set()).update(take)
                        asyncs.add(fn.name)
                        grow = True
    fixer = _AwaitFixer(hosts | asyncs, keep=keep, params=params)
    tree = fixer.visit(tree)
    if not fixer.changed:
        return code
    out = ast.unparse(ast.fix_missing_locations(tree))
    if keep and _AW in out and _AW not in asyncs:
        asyncs.add(_AW)
        out = _AW_SOURCE + out
    return out


Hints = tuple[tuple[tuple[str, ...], str], ...]  # (error substrings, one line of help): what a task tells its model


def _hint(error: str, hints: Hints) -> str:
    """One line of help for the failures models meet most (a sandbox limit, not their mistake), or ''."""
    for needles, text in hints:
        if any(n in error for n in needles):
            return text
    return ""


class CodeSession:
    """A persistent REPL scoped to one agent task: the prelude, then every call's code in one namespace. Opened on first
    use and closed when the session is dropped, so a task that never runs code costs nothing."""

    def __init__(
        self,
        prelude: str = "",
        mounts: tuple[Mount, ...] = (),
        hints: Hints = (),
        engine: str = "",
        limits: Limits = Limits(),
    ) -> None:
        self.limits = limits
        self._opened = 0.0
        self.wanted = engine  # a runner name for this session only ('': the setting)
        self._extra = prelude
        self.hints = hints  # what the task tells its model about the failures it meets
        self.prelude = BASE_PRELUDE + prelude
        self.mounts = mounts
        self.calls = 0
        # The calls that succeeded since the last reset, in order: what a rebuild or a generator needs, because the last call
        # alone may depend on definitions from earlier ones.
        self.history: list[dict[str, Any]] = []
        self.inputs: list[str] = []
        self._inner: RunnerSession | None = None
        self._engine = ""
        self._python = False  # whether the engine runs Python, so `await` can be adapted
        self._asyncs: set[str] = set()  # functions the code defined that await (eryx)
        self._finalizer: weakref.finalize[..., Any] | None = None

    def _open(self) -> RunnerSession:
        if self._inner is None:
            r = runner(self.wanted)
            if r is None:
                raise RuntimeError("Code cannot be run on this machine: no sandbox can run here.")
            self._engine = r.name
            self._python = r.language == "python"
            self._opened = time.monotonic()
            self._inner = r.open(self.prelude if r.language == "python" else self._extra, self.mounts, self.limits)
            self._finalizer = weakref.finalize(self, self._inner.close)
        return self._inner

    def reset(self) -> None:
        if self._inner is not None:
            self._inner.close()
        self._inner = None
        self._asyncs = set()
        self.calls = 0
        self.history = []
        self.inputs = []

    def _expired(self) -> bool:
        return self._inner is not None and time.monotonic() - self._opened >= self.limits.lifetime_s

    def _end_of_life(self) -> SandboxResult:
        self.reset()
        return SandboxResult(
            False,
            error=f"The sandbox reached its lifetime of {self.limits.lifetime_s:g} s and was closed: variables and "
            "functions from earlier calls are gone. Define what you need again and repeat the call.",
        )

    def generator_source(self) -> str:
        """One script that rebuilds this session's state: the prelude, then each successful call in order."""
        parts = [
            "# Generator: the prelude, then every call since the last reset, in order.",
            "# --- prelude ---",
            self.prelude,
        ]
        for n, cell in enumerate(self.history, 1):
            parts += [f"# --- call {n} ---", str(cell["code"])]
        return "\n".join(parts) + "\n"

    def close(self) -> None:
        self.reset()

    def run(
        self, code: str, *, reset: bool = False, functions: dict[str, Callable[..., Any]] | None = None
    ) -> SandboxResult:
        if len(code) > MAX_CODE:
            return SandboxResult(False, error=f"The code is {len(code)} characters; the most is {MAX_CODE}.")
        if reset:
            self.reset()
        if self._expired():
            return self._end_of_life()
        used: list[str] = []
        made = 0

        def recorded(name: str, fn: Callable[..., Any]) -> Callable[..., Any]:
            def call(*args: Any, **kwargs: Any) -> Any:
                nonlocal made
                made += 1
                if made > MAX_HOST_CALLS:
                    raise RuntimeError(
                        f"This call made more than {MAX_HOST_CALLS} calls to host functions; do the repeated work in "
                        "Python (build the whole list first, then apply it in one call)."
                    )
                if name not in used:
                    used.append(name)
                return fn(*args, **kwargs)

            return call

        wrapped = {n: recorded(n, f) for n, f in (functions or {}).items()}
        before = set(self._asyncs)
        try:
            inner = self._open()
            ready = code
            if self._python:
                ready = adapt_awaits(code, set(wrapped), self._asyncs, keep=self._engine == "eryx")
            result = inner.feed(ready, wrapped)
        except RuntimeError as e:
            if self._expired():
                return self._end_of_life()
            self._asyncs = before
            return SandboxResult(False, error=str(e))
        if not result.ok and self._expired():  # the worker was killed under this call
            return self._end_of_life()
        self.calls += 1
        if not result.ok:
            self._asyncs = before  # the engine restores its state after a failed call, so the names go with it
        if not result.ok and (hint := _hint(result.error, self.hints)):
            result = SandboxResult(False, error=f"{result.error.rstrip()} {hint}")
        if result.ok:
            self.history.append({"code": code, "digest": result.digest, "host_calls": used})
        if result.ok and _ARTIFACT in result.output:
            text, found, dropped = _split_files(result.output)
            result = SandboxResult(True, text, "", result.value, tuple(found), tuple(dropped))
        return result


def run_code(code: str, *, prelude: str = "") -> SandboxResult:
    """One-off: `code` after `prelude` in a fresh session that is closed afterwards."""
    s = CodeSession(prelude)
    try:
        return s.run(code)
    finally:
        s.close()


@functools.cache
def _system_python() -> str:
    try:
        out = subprocess.run([_PYTHON, "--version"], capture_output=True, text=True, timeout=10, check=False)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return (out.stdout or out.stderr).strip() or "unknown"


def _version(package: str) -> str:
    from importlib import metadata

    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "not installed"


def provenance_record(
    session: CodeSession, f: SandboxFile, *, content_hash: str, generator: str, run_id: int, args: dict[str, Any]
) -> dict[str, Any]:
    """Where a returned file came from: enough to explain it, re-run it, or change it and run it again."""
    used = runner()
    name = used.name if used else "none"
    return {
        "schema": 1,
        "artifact_id": f"artifact://{content_hash}",
        "content_hash": content_hash,
        "name": f.name,
        "media_type": f.media_type,
        "run_id": run_id,
        "generator_source": f"artifact://{generator}",
        "history": [dict(c) for c in session.history],
        "runtime": {
            "runner": name,
            "runner_version": _version("pydantic-monty") if name == "monty" else _system_python(),
        },
        "library_versions": {"strata-agent": _version("strata-agent"), "strata-python": _version("strata-python")},
        "input_artifact_ids": [f"artifact://{i}" for i in session.inputs],
        "execution_parameters": {
            "reset": bool(args.get("reset")),
            "timeout_s": session.limits.turn,
            "lifetime_s": session.limits.lifetime_s,
            "max_memory_mb": 256,
            "max_recursion_depth": 200,
            "prelude_sha256": hashlib.sha256(session.prelude.encode()).hexdigest(),
        },
        "parent_artifact_id": f.parent,
        # Host functions read or change state outside the sandbox, so a generator that used one re-runs only against that state.
        "reproducible_from_source": not any(c["host_calls"] for c in session.history),
    }


@dataclass(frozen=True)
class Reproduction:
    ok: bool | None  # None: the generator used host functions, so a re-run cannot be compared
    detail: str


def reproduce(s: Any, provenance_sha: str, *, root: Path | None = None) -> Reproduction:
    """Re-run a file's generator in a fresh sandbox and compare what it returns with the recorded content hash."""
    _ref, raw = artifacts.read_bytes(s, provenance_sha, root=root)
    record = json.loads(raw)
    if not record.get("reproducible_from_source"):
        return Reproduction(
            None, "The generator called host functions, which read or change state outside the sandbox."
        )
    _gref, source = artifacts.read_bytes(s, str(record["generator_source"]).removeprefix("artifact://"), root=root)
    fresh = CodeSession()
    try:
        result = fresh.run(source.decode())
    finally:
        fresh.close()
    if not result.ok:
        return Reproduction(False, f"The generator failed: {result.error}")
    made = {f.name: hashlib.sha256(f.data).hexdigest() for f in result.files}
    got = made.get(str(record["name"]))
    if got is None:
        return Reproduction(False, f"The generator no longer returns {record['name']!r}.")
    if got != record["content_hash"]:
        return Reproduction(
            False, f"{record['name']!r} came out different: {got[:12]} instead of {str(record['content_hash'])[:12]}."
        )
    return Reproduction(True, "Re-running the generator gives the same bytes.")


def code_tools(
    session: CodeSession,
    *,
    docs: str = "",
    handle: Callable[[ToolContext, dict[str, Any], SandboxResult], ToolResult] | None = None,
    extra_properties: dict[str, Any] | None = None,
    description: str = "",
    kind: str = "code_output",
    functions: Callable[[ToolContext, dict[str, Any]], dict[str, Callable[..., Any]]] | None = None,
    begin: Callable[[], Callable[[], None]] | None = None,
) -> list[ToolSpec]:
    """`run_python` and `get_python_docs` over `session` (none when no runner can run here, so they are not offered).

    `handle` turns a result into the tool's answer: the task's chance to do something with the output (diagrams apply the
    SVG the code emitted). It is called with a failed result too. Without it the answer is the result as JSON. Files the code
    returned are stored as artifacts of `kind` produced by the run, and attached to the answer (images are also shown to the
    model), whatever `handle` does.

    `functions(ctx, args)` gives the **host functions** this call's code may call (tool calls from code: read the task's
    state, change it); they run on the host with the task's own checks, and an exception in one is an exception in the code,
    which can catch it. Only a runner that can call back offers them (Monty). `begin()` is called before the code runs and
    returns an undo, called when the call fails, so a call that changed the task's state through those functions and then
    failed leaves it as it was."""
    if not available(session.wanted):
        return []

    def _answer(result: SandboxResult) -> ToolResult:
        if not result.ok:
            return ToolResult(text=f"Error: {result.error}", is_error=True)
        body: dict[str, Any] = {"output": result.output, "value": result.value, "digest": result.digest}
        if result.files:
            body["artifacts"] = result.listing()
        if result.dropped:
            body["dropped"] = list(result.dropped)
        return ToolResult(text=json.dumps(body))

    def _store(ctx: ToolContext, result: SandboxResult, args: dict[str, Any]) -> SandboxResult:
        """Put the returned files in the artifact store, produced by this run, each with its provenance and generator."""
        source = session.generator_source()
        generator = artifacts.store_text(
            ctx.session,
            source,
            kind="generator_source",
            media_type="text/x-python; charset=utf-8",
            produced_by_run_id=ctx.run_id,
            meta={"calls": len(session.history)},
            root=ctx.artifact_root,
        )
        stored: list[SandboxFile] = []
        for f in result.files:
            sha = hashlib.sha256(f.data).hexdigest()
            record = provenance_record(
                session, f, content_hash=sha, generator=generator.sha256, run_id=ctx.run_id, args=args
            )
            prov = artifacts.store_text(
                ctx.session,
                json.dumps(record, indent=1, sort_keys=True),
                kind="provenance",
                media_type="application/json",
                produced_by_run_id=ctx.run_id,
                meta={"for": sha, "name": f.name},
                root=ctx.artifact_root,
            )
            ref = artifacts.store_bytes(
                ctx.session,
                f.data,
                kind=kind,
                media_type=f.media_type,
                produced_by_run_id=ctx.run_id,
                meta={"name": f.name, "provenance": prov.sha256, "generator_source": generator.sha256},
                root=ctx.artifact_root,
            )
            stored.append(SandboxFile(f.name, f.media_type, f.data, ref, f.parent, prov, generator))
        return SandboxResult(result.ok, result.output, result.error, result.value, tuple(stored), result.dropped)

    def read_artifact(ctx: ToolContext) -> Callable[..., str]:
        """The host function `read_artifact(ref, start=0, length=100000)`: a text artifact's characters, noted as an input."""

        def read(ref: str, start: int = 0, length: int = 100_000) -> str:
            parsed = artifacts.parse_artifact_ref(ref)
            meta, data = artifacts.read_bytes(ctx.session, parsed.sha256, root=ctx.artifact_root)
            if meta.media_type.startswith(("image/", "audio/", "video/")) and meta.media_type != "image/svg+xml":
                raise ValueError(f"artifact://{meta.sha256} is {meta.media_type}, not text.")
            if meta.sha256 not in session.inputs:
                session.inputs.append(meta.sha256)
            body = data.decode("utf-8", "replace")
            return body[max(0, start) : max(0, start) + max(1, min(length, 200_000))]

        return read

    def _run(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        code = args.get("code")
        if not isinstance(code, str) or not code.strip():
            return ToolResult(text="Error: pass 'code': the Python to run.", is_error=True)
        undo = begin() if begin is not None else None
        host = {"read_artifact": read_artifact(ctx), **(functions(ctx, args) if functions is not None else {})}
        result = session.run(code, reset=bool(args.get("reset")), functions=host)
        if not result.ok and undo is not None:
            undo()
        if result.ok and result.files:
            result = _store(ctx, result, args)
        answered = handle(ctx, args, result) if handle is not None else _answer(result)
        if not answered.is_error:
            have = {a.sha256 for a in answered.artifacts}
            for f in result.files:
                if f.ref is not None and f.ref.sha256 not in have:
                    have.add(f.ref.sha256)
                    answered.artifacts.append(f.ref)
                    if f.media_type in _SHOWN and f.ref.sha256 not in answered.image_refs:
                        answered.image_refs.append(f.ref.sha256)
        return answered

    def _docs(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        return ToolResult(text=BASE_DOCS + ("\n\n" + docs.strip() if docs.strip() else ""))

    return [
        ToolSpec(
            name="run_python",
            description=(
                "Run Python in a persistent, isolated sandbox: what you define (functions, variables) stays for later calls. "
                "Returns what it printed and the value of the last expression. `reset` starts clean. "
                "Batch everything one step needs into one call: each call is a full model round trip, and the work inside "
                "the code is cheap, so coming back to decide is the expensive part. Print only what you need to see. "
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
            read_only=False,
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
    "Reproduction",
    "Runner",
    "RunnerSession",
    "SandboxFile",
    "SandboxResult",
    "available",
    "code_tools",
    "provenance_record",
    "reproduce",
    "run_code",
    "runner",
]
