"""Model groups over ACP (`acp-small`, `acp-medium`, `acp-large`): a list of members a job can name instead of one model.

A run goes to a group's OpenCode member first, which has an allowance of its own, and otherwise to one of the other agents at random, in proportion to what each plan has left. The members are agent ids. A member is skipped when its plan is down to the reserve
(`acp_reserve_percent` of its 5-hour window or week), and rested for a while after it fails. `acp.AcpClient` does the trying; this module says what the
groups are and how much each plan has left."""

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from strata_python.oslib import file_lock

from strataagent.acp_agents import is_agent_id

log = logging.getLogger(__name__)

PREFIX = "acp-"
DEFAULT_GROUPS = (
    "acp-small=google-ai-plan/gemini-helium,agy/gemini-helium,codex/gpt-6.1-terra,codex/gpt-6.2-sol,claude-code/haiku;"
    "acp-medium=google-ai-plan/gemini-4-hydrogen,agy/gemini-4-hydrogen,claude-code/sonnet,codex/gpt-6.2-sol;"
    "acp-large=claude-code/opus,codex/gpt-6.3-astra,agy/gemini-4-neon"
)
# How long a plan's figure is trusted before it is asked again.
USAGE_TTL_S = 600.0


@dataclass(frozen=True)
class Member:
    model: str
    effort: str | None = None  # `model@high`: this member's own effort, over the job's
    tier: int = 0  # 0 is asked first; a later tier only takes what the earlier ones cannot


def parse(spec: str) -> dict[str, list[Member]]:
    """`acp-small=agy/a,codex/b@high>agy/c;acp-large=...`: `>` starts a lower priority. Raises ValueError for a group without the prefix or without members."""
    groups: dict[str, list[Member]] = {}
    for part in (p.strip() for p in spec.split(";") if p.strip()):
        name, _, rest = part.partition("=")
        members = [
            Member(m, e or None, tier)
            for tier, names in enumerate(rest.split(">"))
            for m, _, e in (x.strip().partition("@") for x in names.split(",") if x.strip())
        ]
        if not name.strip().startswith(PREFIX) or not members:
            raise ValueError(f"acp_groups is {PREFIX}name=model,model;... and not {part!r}")
        if others := [m.model for m in members if not is_agent_id(m.model)]:
            raise ValueError(f"acp_groups members are agent ids, such as agy/<model>, not {', '.join(others)}")
        groups[name.strip()] = members
    return groups


def usage_root() -> Path:
    """Where what each plan has left is shared between the processes on this machine."""
    return Path(os.environ.get("STRATA_AGENT_HOME") or Path.home() / ".strata-agent") / "acp-usage"


def _output(argv: list[str]) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False).stdout  # noqa: S603 - the configured agent
    except (OSError, subprocess.SubprocessError):
        return ""


def _usage_text(command: str) -> str:
    """`claude -p /usage`, with the saved sessions hidden from it where bubblewrap can (Linux). Only the percentages are
    wanted, but it also sums up what used them from every session of the last week, which is gigabytes read at each
    call. Hidden behind an empty folder rather than by another config folder, so the sign-in it reads and renews is the
    real one. Where bubblewrap cannot run, it is asked as it is."""
    argv = [command, "-p", "/usage"]
    sessions = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    if sys.platform == "linux" and sessions.is_dir() and (bwrap := shutil.which("bwrap")):
        hidden = [bwrap, "--die-with-parent", "--dev-bind", "/", "/", "--tmpfs", str(sessions), "--", *argv]
        if "Current " in (text := _output(hidden)):
            return text
    return _output(argv)


def claude_left(command: str = "claude") -> float | None:
    """The smaller of what `claude -p /usage` says is left of the 5-hour session and of the week."""
    text = _usage_text(command)
    used = re.findall(r"Current (?:session|week \(all models\)): (\d+(?:\.\d+)?)% used", text)
    return min((100.0 - float(u) for u in used), default=None)


def agy_left(model: str, command: str = "agy") -> float | None:
    """`agy -p /usage` prints a line per window of each family of models: the smaller of the model's family's."""
    family = "Gemini" if model.startswith("gemini") else "Claude and GPT"
    rows = ([c.strip() for c in line.split("\t")] for line in _output([command, "-p", "/usage"]).splitlines())
    return min((float(c[2].rstrip("%")) for c in rows if len(c) > 2 and c[0].startswith(family)), default=None)


def codex_left() -> float | None:
    """Codex logs its limits with each session: the newest log that has them. A window that has since reset is full again."""
    root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    for log_file in sorted(root.glob("**/rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
        for line in reversed(log_file.read_text(encoding="utf-8", errors="replace").splitlines()):
            if '"rate_limits"' not in line:
                continue
            try:
                limits = cast(dict[str, Any], json.loads(line)["payload"]["rate_limits"])
                windows = [cast(dict[str, float], limits[k]) for k in ("primary", "secondary") if limits.get(k)]
                left = [100.0 if w["resets_at"] < time.time() else 100.0 - w["used_percent"] for w in windows]
            except (ValueError, KeyError, TypeError):
                continue
            return min(left, default=None)
    return None


class Limits:
    """What each plan has left, of its 5-hour window or its week whichever is less, asked at most every `USAGE_TTL_S`. None where a plan does not say (OpenCode's).

    With `root`, the figures are kept there and shared by every process on the machine, one of them asking at a time: each
    review is a process of its own and would otherwise ask afresh."""

    def __init__(self, agy: str = "agy", claude: str = "claude", root: Path | None = None) -> None:
        self.root = root
        self.readers: dict[str, Callable[[str], float | None]] = {
            "agy": lambda model: agy_left(model, agy),
            "claude-code": lambda _model: claude_left(claude),
            "codex": lambda _model: codex_left(),
        }
        self._seen: dict[tuple[str, str], tuple[float, float | None]] = {}

    def left(self, agent_model: str) -> float | None:
        plan, _, model = agent_model.partition("/")
        reader = self.readers.get(plan)
        if reader is None:
            return None
        key = (plan, model.split("-")[0])
        at, left = self._seen.get(key, (0.0, None))
        if not at or time.monotonic() - at > USAGE_TTL_S:
            left, age = self._ask(key, model, reader)
            self._seen[key] = (time.monotonic() - age, left)
        return left

    def _ask(
        self, key: tuple[str, str], model: str, reader: Callable[[str], float | None]
    ) -> tuple[float | None, float]:
        """What is left and how many seconds ago it was read: from `root` while that is fresh, else from the plan."""
        if self.root is None:
            return self._read(key[0], model, reader), 0.0
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / (re.sub(r"[^A-Za-z0-9-]", "_", "-".join(key)) + ".json")
        with path.open("a+", encoding="utf-8") as f, file_lock(f):
            f.seek(0)
            try:
                saved = json.loads(f.read())
                age = time.time() - float(saved["at"])
                if 0 <= age <= USAGE_TTL_S:
                    return (None if saved["left"] is None else float(saved["left"])), age
            except (ValueError, KeyError, TypeError):
                pass  # empty or half written: ask again
            left = self._read(key[0], model, reader)
            f.truncate(0)  # append mode: the write then starts the file
            f.write(json.dumps({"at": time.time(), "left": left}))
        return left, 0.0

    def _read(self, plan: str, model: str, reader: Callable[[str], float | None]) -> float | None:
        left = reader(model)
        log.info("acp: %s has %s%% left", plan, left)
        return left
