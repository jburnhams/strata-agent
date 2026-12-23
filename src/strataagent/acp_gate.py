"""Which ACP harnesses have no allowance left, shared by every process on the machine: a spent harness is asked again by one call every
`EVERY_S`, and no other call touches it until that one succeeds. One file a harness, whose time is when it was last found spent."""

import contextlib
import os
import time
from collections.abc import Callable
from pathlib import Path

from strataagent.acp_agents import OPENCODE_PREFIXES

EVERY_S = 600.0


def harness(model: str) -> str:
    """The program an agent id runs on: what has the sign-in and the allowance."""
    return "opencode" if model.startswith(OPENCODE_PREFIXES) else model.partition("/")[0]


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
