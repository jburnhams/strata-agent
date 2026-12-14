"""Code mode: the author writes a short Python script that prints SVG, for the parts that repeat or are computed.

Fifty fence posts, a row of windows, a ring of petals and a staircase are loops, not fifty hand-written elements. The
script runs in a sandbox and prints **top-level elements, each with an id** (`emit(...)`), which go through exactly the
path a hand-written part does (`svgsource.set_parts`, then the brief's refusals), so nothing a script prints is trusted
more than text the author typed.

Behind `ScriptRunner`, so the sandbox can be swapped: **Monty** (Pydantic's Python interpreter in Rust: no filesystem,
environment, network or imports of the host exist inside it; time, memory and recursion limits) is the default; the
**subprocess** runner (bubblewrap with a read-only `/usr`, no home, no network, or `unshare -rn`, the system Python, rlimits)
is the fallback and the reference. The tool is offered only when a runner is available; a script is never run unsandboxed.
The output is capped. Output is deterministic (`random` is seeded, there is no clock a script is told), so
replaying a run's ledger re-runs a script to the same text, and the replay checks that it did."""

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
from typing import Protocol

from strataagent.review import tools as review_tools

TIMEOUT_S = 10
MAX_OUTPUT = 150_000
MAX_CODE = 20_000
_PYTHON = "/usr/bin/python3"

KIT = '''
"""svg helpers for a diagram script. Every function returns a string of SVG; `emit(...)` prints the top-level parts."""
import math, random

random.seed(7)
_ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}


def esc(s):
    return "".join(_ESC.get(c, c) for c in str(s))


def n(v):
    """A number as short text (no trailing zeros)."""
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError("not a finite number")
        return ("%.2f" % v).rstrip("0").rstrip(".")
    return str(v)


def el(tag, *children, **attrs):
    """<tag a=".." ...>children</tag>. Underscores in names become hyphens (stroke_width -> stroke-width); `id_` -> id."""
    parts = []
    for k, v in attrs.items():
        if v is None:
            continue
        parts.append('%s="%s"' % (k.rstrip("_").replace("_", "-"), esc(n(v))))
    head = " ".join([tag] + parts)
    inner = "".join(str(c) for c in children)
    return "<%s>%s</%s>" % (head, inner, tag) if inner else "<%s/>" % head


def g(id, *children, **attrs):
    return el("g", *children, id=id, **attrs)


def rect(x, y, w, h, **a):
    return el("rect", x=x, y=y, width=w, height=h, **a)


def circle(cx, cy, r, **a):
    return el("circle", cx=cx, cy=cy, r=r, **a)


def ellipse(cx, cy, rx, ry, **a):
    return el("ellipse", cx=cx, cy=cy, rx=rx, ry=ry, **a)


def line(x1, y1, x2, y2, **a):
    return el("line", x1=x1, y1=y1, x2=x2, y2=y2, **a)


def polygon(points, **a):
    return el("polygon", points=" ".join("%s,%s" % (n(x), n(y)) for x, y in points), **a)


def path(d, **a):
    return el("path", d=d, **a)


def text(x, y, words, size=16, anchor="start", **a):
    return el("text", esc(words), x=x, y=y, font_size=size, text_anchor=anchor, **a)


def regular_polygon(cx, cy, r, sides, rotate=-90, **a):
    pts = [(cx + r * math.cos(math.radians(rotate + 360 * i / sides)), cy + r * math.sin(math.radians(rotate + 360 * i / sides))) for i in range(sides)]
    return polygon(pts, **a)


def star(cx, cy, outer, inner, points=5, rotate=-90, **a):
    pts = []
    for i in range(points * 2):
        r = outer if i % 2 == 0 else inner
        t = math.radians(rotate + 180 * i / points)
        pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    return polygon(pts, **a)


def rotated(shape, angle, cx, cy):
    """`shape` (a string) inside a <g> rotated by `angle` degrees about (cx, cy)."""
    return el("g", shape, transform="rotate(%s %s %s)" % (n(angle), n(cx), n(cy)))


def ring(count, cx, cy, radius, make, start=0.0):
    """`count` shapes around a circle; `make(x, y, angle_degrees, i)` returns each one's SVG."""
    return [make(cx + radius * math.cos(math.radians(start + 360 * i / count)), cy + radius * math.sin(math.radians(start + 360 * i / count)), start + 360 * i / count, i) for i in range(count)]


def row(count, x, y, step, make):
    """`count` shapes in a row, `step` apart; `make(x, y, i)`."""
    return [make(x + i * step, y, i) for i in range(count)]


def grid(cols, rows, x, y, dx, dy, make):
    """cols x rows shapes; `make(x, y, col, row)`."""
    return [make(x + c * dx, y + r * dy, c, r) for r in range(rows) for c in range(cols)]


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    """Blend two #rrggbb colours."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(lerp(p, q, t)) for p, q in zip(a, b))


def emit(*parts):
    """Print the top-level parts (strings or lists of strings). Each needs an id; the harness sets them in the drawing."""
    for p in parts:
        for s in (p if isinstance(p, (list, tuple)) else [p]):
            print(str(s))
'''

_RUNNER = """
import resource, sys
resource.setrlimit(resource.RLIMIT_CPU, ({cpu}, {cpu}))
resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))
resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
sys.path.insert(0, ".")
from kit import *
exec(compile(open("script.py").read(), "script.py", "exec"))
"""


@dataclass(frozen=True)
class ScriptResult:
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


def _run_subprocess(code: str) -> ScriptResult:
    if len(code) > MAX_CODE:
        return ScriptResult(False, error=f"The script is {len(code)} characters; the most is {MAX_CODE}.")
    scratch = Path(tempfile.mkdtemp(prefix="strata-script-"))
    try:
        (scratch / "kit.py").write_text(KIT)
        (scratch / "script.py").write_text(code)
        (scratch / "runner.py").write_text(_RUNNER.format(cpu=TIMEOUT_S))
        argv = sandbox_command(scratch)
        if argv is None:
            return ScriptResult(
                False, error="Scripts are not available on this machine: they cannot be sandboxed here."
            )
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
            return ScriptResult(False, error=f"The script ran longer than {TIMEOUT_S} s and was stopped.")
        if len(out) > MAX_OUTPUT:
            return ScriptResult(False, error=f"The script printed {len(out)} bytes; the most is {MAX_OUTPUT}.")
        if popen.returncode != 0:
            lines = [
                ln
                for ln in err.decode("utf-8", "replace").strip().splitlines()
                if "exec(compile" not in ln and "~^" not in ln
            ]
            tail = lines[-6:] or [f"it was stopped (exit {popen.returncode}): the time or memory limit"]
            return ScriptResult(False, error="The script failed:\n" + "\n".join(tail))
        return ScriptResult(True, output=out.decode("utf-8", "replace"))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _subprocess_available() -> bool:
    return sandbox_command(Path("/nonexistent")) is not None


def _run_monty(code: str) -> ScriptResult:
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
            session.feed_run(KIT, print_callback=collect)
            session.feed_run(code, print_callback=collect)
    except monty.MontyError as e:
        return ScriptResult(False, error=f"The script failed: {str(e).strip()[-600:]}")
    if size > MAX_OUTPUT:
        return ScriptResult(False, error=f"The script printed {size} characters; the most is {MAX_OUTPUT}.")
    return ScriptResult(True, output="".join(lines))


def _monty_available() -> bool:
    try:
        importlib.import_module("pydantic_monty")
    except ImportError:
        return False
    return True


class ScriptRunner(Protocol):
    """Runs the author's script in a sandbox. A runner that cannot run here says so (`available`)."""

    @property
    def name(self) -> str: ...

    def available(self) -> bool: ...

    def run(self, code: str) -> ScriptResult: ...


@dataclass(frozen=True)
class _Runner:
    name: str
    _available: Callable[[], bool]
    _run: Callable[[str], ScriptResult]

    def available(self) -> bool:
        return self._available()

    def run(self, code: str) -> ScriptResult:
        return self._run(code)


RUNNERS: dict[str, ScriptRunner] = {
    "monty": _Runner("monty", _monty_available, _run_monty),
    "subprocess": _Runner("subprocess", _subprocess_available, _run_subprocess),
}
_AUTO = ("monty", "subprocess")


def runner() -> ScriptRunner | None:
    """The configured runner (`diagram_script_runner`: auto, or a name in `RUNNERS`), or None when none can run here."""
    from strataagent import settings

    wanted = settings.diagram_script_runner()
    names = _AUTO if wanted == "auto" else (wanted,)
    for name in names:
        r = RUNNERS.get(name)
        if r is not None and r.available():
            return r
    return None


def available() -> bool:
    return runner() is not None


def run_script(code: str) -> ScriptResult:
    """Run `code` (Python, with the kit imported) and return what it printed, or why it failed."""
    if len(code) > MAX_CODE:
        return ScriptResult(False, error=f"The script is {len(code)} characters; the most is {MAX_CODE}.")
    r = runner()
    if r is None:
        return ScriptResult(False, error="Scripts are not available on this machine: no sandbox can run here.")
    return r.run(code)
