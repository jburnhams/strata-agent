"""Which ACP harnesses have no allowance left, shared by every process on the machine: a spent harness is asked again by one call every
`EVERY_S`, and no other call touches it until that one succeeds. One file a harness, whose time is when it was last found spent."""

import contextlib
import os
import re
import sys
import time
from collections.abc import Callable, Generator, Mapping
from pathlib import Path

from strataagent.acp_agents import OPENCODE_PREFIXES

EVERY_S = 600.0


def harness(model: str) -> str:
    """The program an agent id runs on: what has the sign-in and the allowance."""
    return "opencode" if model.startswith(OPENCODE_PREFIXES) else model.partition("/")[0]


def allowance(model: str) -> str:
    """What a spent mark covers: the harness, but Antigravity counts Claude apart from Gemini, and
    OpenCode Go is a plan of its own beside the others OpenCode signs in to."""
    name = harness(model)
    if model.startswith("opencode-go/"):
        return "opencode-go"
    return "agy-claude" if name == "agy" and model.startswith("agy/claude") else name


def _default_root() -> Path:
    return Path(os.environ.get("STRATA_AGENT_HOME") or Path.home() / ".strata-agent") / "acp-spent"


class Gate:
    def __init__(
        self, root: Path | None = None, *, every: float = EVERY_S, clock: Callable[[], float] = time.time
    ) -> None:
        self.root = root or _default_root()
        self.every = every
        self.clock = clock

    def wait(self, name: str) -> float:
        """Seconds until `name` may be asked: 0 when it is open or due its next try."""
        try:
            at = (self.root / name).stat().st_mtime
        except FileNotFoundError:
            return 0.0
        return max(0.0, at + self.every - self.clock())

    def claim(self, name: str) -> bool | None:
        """Leave to ask `name`: False, it is open; True, it is spent and this call is its one try for now; None, not yet."""
        file = self.root / name
        try:
            seen = file.stat()
        except FileNotFoundError:
            return False
        if self.clock() < seen.st_mtime + self.every:
            return None
        try:
            (self.root / f"{name}.{seen.st_mtime_ns}.claim").touch(exist_ok=False)
        except FileExistsError:
            return None
        try:
            unchanged = file.stat().st_mtime_ns == seen.st_mtime_ns
        except FileNotFoundError:
            unchanged = False
        if not unchanged:  # a try that finished meanwhile cleared or renewed the mark
            (self.root / f"{name}.{seen.st_mtime_ns}.claim").unlink(missing_ok=True)
            return None
        self.block(name, keep=seen.st_mtime_ns)
        return True

    def block(self, name: str, *, keep: int = 0) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        file = self.root / name
        file.touch()
        os.utime(file, (self.clock(), self.clock()))
        self._drop_claims(name, keep)

    def clear(self, name: str) -> None:
        with contextlib.suppress(FileNotFoundError):
            (self.root / name).unlink()
        self._drop_claims(name, 0)

    def _drop_claims(self, name: str, keep: int) -> None:
        for claim in self.root.glob(f"{name}.*.claim"):
            if claim.name != f"{name}.{keep}.claim":
                claim.unlink(missing_ok=True)


def parse_concurrency(value: str) -> dict[str, int]:
    """`acp_concurrency`: `name=N,...`, where a name is a harness (`claude-code`) or an agent id (`claude-code/haiku`)."""
    out: dict[str, int] = {}
    for item in filter(str.strip, value.split(",")):
        name, _, number = (part.strip() for part in item.partition("="))
        if not name or not number.isdigit() or int(number) < 1:
            raise ValueError(f"acp_concurrency is name=N pairs with N of 1 or more, not {item.strip()!r}")
        out[name] = int(number)
    return out


class Places:
    """How many turns an agent may be working on at once, across every process on the machine: a locked file a place. Only
    the agent's own work holds one, not the time it waits for a tool result, so a run whose tool starts another run (an
    author asking for a review) never holds the place that run needs."""

    def __init__(self, limits: Mapping[str, int], root: Path | None = None) -> None:
        self.limits = dict(limits)
        self.root = root or _default_root().with_name("acp-busy")

    @contextlib.contextmanager
    def take(self, model: str) -> Generator[bool]:
        """Hold a place for `model` under its own limit and its harness's; yields False, holding none, when either is full."""
        held: list[int] = []
        try:
            free = True
            for name in (model, harness(model)):
                if name not in self.limits or sys.platform == "win32":  # file locks are POSIX: no limit on Windows
                    continue
                fd = self._lock(name, self.limits[name])
                if fd is None:
                    free = False
                    break
                held.append(fd)
            yield free
        finally:
            for fd in held:
                os.close(fd)

    def _lock(self, name: str, size: int) -> int | None:
        if sys.platform == "win32":
            return None
        import fcntl

        self.root.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^A-Za-z0-9.-]", "_", name)
        for n in range(size):
            fd = os.open(self.root / f"{stem}.{n}", os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                continue
            return fd
        return None
