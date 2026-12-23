"""Model groups over ACP (`acp-small`, `acp-medium`, `acp-large`): an ordered list of members a job can name instead of one model.

The members are agent ids, ended by a strata-models group as the last resort. A member is skipped when its plan is down to the reserve
(`acp_reserve_percent` of the week), and rested for a while after it fails. `acp.AcpClient` does the trying; this module says what the
groups are and how much each plan has left."""

import json
import logging
import os
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

log = logging.getLogger(__name__)

PREFIX = "acp-"
DEFAULT_GROUPS = (
    "acp-small=google-ai-plan/gemini-helium,agy/gemini-helium,codex/gpt-6-luna,claude-code/haiku,small-fast;"
    "acp-medium=google-ai-plan/gemini-4-hydrogen,agy/gemini-4-hydrogen,claude-code/sonnet,codex/gpt-6.1-terra,medium;"
    "acp-large=claude-code/opus,codex/gpt-6.3-astra,agy/gemini-4-neon,large"
)
# How long a plan's figure is trusted before it is asked again.
USAGE_TTL_S = 300.0


@dataclass(frozen=True)
class Member:
    model: str
    effort: str | None = None  # `model@high`: this member's own effort, over the job's


def parse(spec: str) -> dict[str, list[Member]]:
    """`acp-small=a,b@high,small-fast;acp-large=...`. Raises ValueError for a group without the prefix or without members."""
    groups: dict[str, list[Member]] = {}
    for part in (p.strip() for p in spec.split(";") if p.strip()):
        name, _, rest = part.partition("=")
        members = [Member(m, e or None) for m, _, e in (x.strip().partition("@") for x in rest.split(",") if x.strip())]
        if not name.strip().startswith(PREFIX) or not members:
            raise ValueError(f"acp_groups is {PREFIX}name=model,model;... and not {part!r}")
        groups[name.strip()] = members
    return groups


def _output(argv: list[str]) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False).stdout  # noqa: S603 - the configured agent
    except (OSError, subprocess.SubprocessError):
        return ""


def claude_week_left(command: str = "claude") -> float | None:
    used = re.search(r"Current week \(all models\): (\d+(?:\.\d+)?)% used", _output([command, "-p", "/usage"]))
    return None if used is None else 100.0 - float(used.group(1))


def agy_week_left(model: str, command: str = "agy") -> float | None:
    """`agy -p /usage` prints a line per window of each family of models."""
    family = "Gemini" if model.startswith("gemini") else "Claude and GPT"
    for line in _output([command, "-p", "/usage"]).splitlines():
        cells = [c.strip() for c in line.split("\t")]
        if len(cells) > 2 and cells[0].startswith(family) and cells[1].startswith("Weekly"):
            return float(cells[2].rstrip("%"))
    return None


def codex_week_left() -> float | None:
    """Codex logs its limits with each session: the newest log that has them, unless that week has since reset."""
    root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    for log_file in sorted(root.glob("**/rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
        for line in reversed(log_file.read_text(encoding="utf-8", errors="replace").splitlines()):
            if '"rate_limits"' not in line:
                continue
            try:
                limits = cast(dict[str, Any], json.loads(line)["payload"]["rate_limits"])
                week = cast(dict[str, float], limits["secondary"])
                return 100.0 if week["resets_at"] < time.time() else 100.0 - week["used_percent"]
            except (ValueError, KeyError, TypeError):
                continue
    return None


class Limits:
    """What each plan has left of its week, asked at most every `USAGE_TTL_S`. None where a plan does not say (OpenCode's)."""

    def __init__(self, agy: str = "agy", claude: str = "claude") -> None:
        self.readers: dict[str, Callable[[str], float | None]] = {
            "agy": lambda model: agy_week_left(model, agy),
            "claude-code": lambda _model: claude_week_left(claude),
            "codex": lambda _model: codex_week_left(),
        }
        self._seen: dict[tuple[str, str], tuple[float, float | None]] = {}

    def week_left(self, agent_model: str) -> float | None:
        plan, _, model = agent_model.partition("/")
        reader = self.readers.get(plan)
        if reader is None:
            return None
        key = (plan, model.split("-")[0])
        at, left = self._seen.get(key, (0.0, None))
        if not at or time.monotonic() - at > USAGE_TTL_S:
            left = reader(model)
            self._seen[key] = (time.monotonic(), left)
            log.info("acp: %s has %s%% of its week left", plan, left)
        return left
