"""What differs between ACP agents: how one is started with only our tools and our system prompt, and where its usage comes from.

`acp.AcpClient` is the same for all of them. An agent model is `opencode`'s `provider/model`, or `agy/model` for Antigravity."""

import json
import logging
import os
import shlex
import subprocess
import sys
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Any, cast

from strataagent import llm

log = logging.getLogger(__name__)

SERVER = "keel"  # our MCP server's name: OpenCode names its tools `keel_<tool>`
# How long a held tool call may wait for its result, seconds.
HOLD_S = 3600.0

Usage = dict[str, Any]
# The agent's session id to the usage of each finished model step, oldest first.
UsageReader = Callable[[str], list[Usage]]


def read_usage(command: str, session_id: str) -> list[Usage]:
    """Each finished assistant step's tokens, from OpenCode's own server: its ACP reports only one total per prompt."""
    path = f"/api/session/{session_id}/context"
    argv = [command, "api", "GET", path]
    out = subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False).stdout  # noqa: S603 - the configured agent
    try:
        rows = cast(list[dict[str, Any]], json.loads(out)["data"])
    except (ValueError, KeyError, TypeError):
        log.warning("acp: no usage readable for %s", session_id)
        return []
    return [r["tokens"] for r in rows if r.get("type") == "assistant" and r.get("finish") and r.get("tokens")]


def reviewer_label(requested: str, answered: list[str]) -> str:
    """What to call the reviewer: the model asked for, unless ACP agents answered, which are then named (`agy gemini-helium via ACP`)."""
    names = [
        f"{'agy' if m.startswith(AGY) else 'OpenCode'} {m.partition('/')[2]}"
        for m in dict.fromkeys(answered)
        if is_agent_id(m)
    ]
    return f"{', '.join(names)} via ACP" if names else requested


class Agent:
    """One ACP agent's ways. A new instance serves each conversation, so it may keep that conversation's counters."""

    # True when the agent reports usage as it goes, so nothing has to be waited for; else `usage` is read from outside.
    reports_usage = False
    # The configuration option that sets the reasoning effort.
    effort_option = "effort"

    def __init__(self, command: str) -> None:
        self.command = command

    def argv(self) -> list[str]:
        return [self.command, "acp"]

    def prepare(self, workspace: Path, system: str, url: str) -> tuple[dict[str, str], list[dict[str, Any]]]:
        """Set up the empty `workspace` the agent runs in. Returns its environment and the `mcpServers` of `session/new`."""
        raise NotImplementedError

    def permits(self, tool: str) -> bool:
        """False for a tool call that must never have run."""
        return True

    def update(self, update: Mapping[str, Any]) -> None:
        """A `session/update` of the running prompt."""

    def steps(self, session_id: str) -> list[Usage]:
        """The usage of each step so far, in OpenCode's shape (`input`, `output`, `reasoning`, `cache`)."""
        raise NotImplementedError


class OpenCode(Agent):
    def __init__(self, command: str = "opencode", usage_reader: UsageReader | None = None) -> None:
        super().__init__(command)
        self.usage_reader = usage_reader

    def prepare(self, workspace: Path, system: str, url: str) -> tuple[dict[str, str], list[dict[str, Any]]]:
        config = {
            "default_agent": SERVER,
            "compaction": {
                "auto": False
            },  # the engine compacts; a second compaction would hide steps from `read_usage`
            "agents": {
                SERVER: {
                    "mode": "primary",
                    "system": system or "Follow the instructions.",
                    # Everything of the agent's own (shell, files, web) is off: it acts only through our tools.
                    "permissions": [
                        {"action": "*", "resource": "*", "effect": "deny"},
                        {"action": f"{SERVER}_*", "resource": "*", "effect": "allow"},
                    ],
                }
            },
            # Given here, not in `session/new`, because only the configuration can turn Code Mode off for the server.
            "mcp": {
                "timeout": {"execution": int(HOLD_S * 1000)},
                "servers": {SERVER: {"type": "remote", "url": url, "codemode": False, "oauth": False}},
            },
        }
        env = dict(
            os.environ,
            OPENCODE_CONFIG_CONTENT=json.dumps(config),
            OPENCODE_DISABLE_CLAUDE_CODE="1",
            OPENCODE_DISABLE_PROJECT_CONFIG="1",
        )
        return env, []

    def steps(self, session_id: str) -> list[Usage]:
        reader = self.usage_reader or partial(read_usage, self.command)
        return reader(session_id)


# Antigravity has no setting that turns its tools off for one ACP session, so a hook in the workspace refuses them. It reads an MCP
# tool's schema from a file before calling it, so that one read is let through.
_GATE = """import json, sys

call = json.load(sys.stdin).get("toolCall", {})
name, args = call.get("name"), call.get("args", {})
path = str(args.get("Path", ""))
ok = (name == "call_mcp_tool" and args.get("ServerName") == "keel") or (
    name == "read_file" and "/mcp/keel/" in path and ".." not in path
)
print(json.dumps({"decision": "allow" if ok else "deny", "reason": "only the keel tools may be used"}))
"""


class Antigravity(Agent):
    """`agy acp`. The system prompt goes in the workspace's `AGENTS.md`; the user's own global rules are still added by agy."""

    reports_usage = True
    effort_option = "thought_level"

    def __init__(self, command: str = "agy") -> None:
        super().__init__(command)
        # input, output, thought, cache read and write: agy reports running totals
        self._seen: tuple[int, ...] = (0, 0, 0, 0, 0)
        self._steps: list[Usage] = []

    def argv(self) -> list[str]:
        return [self.command, "acp", "--sandbox"]  # a second wall should the hook ever be skipped

    def prepare(self, workspace: Path, system: str, url: str) -> tuple[dict[str, str], list[dict[str, Any]]]:
        (workspace / ".agents").mkdir()
        (workspace / "AGENTS.md").write_text(system or "Follow the instructions.", encoding="utf-8")
        gate = workspace / ".agents" / "gate.py"
        gate.write_text(_GATE, encoding="utf-8")
        hook = {"type": "command", "command": shlex.join([sys.executable, "-I", str(gate)]), "timeout": 30}
        hooks = {"gate": {"PreToolUse": [{"matcher": ".*", "hooks": [hook]}]}}
        (workspace / ".agents" / "hooks.json").write_text(json.dumps(hooks), encoding="utf-8")
        return dict(os.environ), [{"type": "http", "name": SERVER, "url": url, "headers": []}]

    def permits(self, tool: str) -> bool:
        return tool in ("", "call_mcp_tool", "read_file")

    def update(self, update: Mapping[str, Any]) -> None:
        meta = cast(dict[str, Any], update.get("_meta") or {})
        usage = cast(dict[str, int], cast(dict[str, Any], meta.get("antigravity") or {}).get("turnUsage") or {})
        if not usage:
            return
        keys = ("inputTokens", "outputTokens", "thoughtTokens", "cachedReadTokens", "cachedWriteTokens")
        now = tuple(usage.get(k, 0) for k in keys)
        new, output, thought, read, write = (max(0, a - b) for a, b in zip(now, self._seen, strict=True))
        self._seen = now
        # thought tokens are part of the output; `output` here is the rest of it, as OpenCode counts
        self._steps.append(
            {"input": new, "output": output - thought, "reasoning": thought, "cache": {"read": read, "write": write}}
        )

    def steps(self, session_id: str) -> list[Usage]:
        return list(self._steps)


AGY = "agy/"
# The ids that name an agent outright. Listed, not "anything with a slash": strata-models has ids such as `vendor/model` too.
AGENT_PREFIXES = (AGY, "google-ai-plan/", "opencode/")


def is_agent_id(model: str) -> bool:
    return model.startswith(AGENT_PREFIXES)


def agent_for(model: str, *, opencode: str, agy: str, usage_reader: UsageReader | None = None) -> tuple[Agent, str]:
    """The agent that serves `model`, and the model's name to that agent."""
    if model.startswith(AGY):
        return Antigravity(agy), model.removeprefix(AGY)
    if "/" not in model:
        raise llm.LlmError(f"an agent model is provider/model or {AGY}model, not {model!r}")
    return OpenCode(opencode, usage_reader), model
