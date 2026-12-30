"""What differs between ACP agents: how one is started with only our tools and our system prompt, and where its usage comes from.

`acp.AcpClient` is the same for all of them. An agent model is `opencode`'s `provider/model`, or `agy/model` for Antigravity."""

import json
import logging
import os
import shlex
import shutil
import subprocess
import sys
import tomllib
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
    agents = {AGY: "agy", CLAUDE: "Claude Code", CODEX: "Codex"}
    names = [
        f"{agents.get(m.partition('/')[0] + '/', 'OpenCode')} {m.partition('/')[2]}"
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
    # The longest prompt the agent reads, in bytes of text; None when we know of no limit. A longer one loses its end, which is the newest.
    prompt_limit: int | None = None

    def __init__(self, command: str) -> None:
        self.command = command

    def argv(self) -> list[str]:
        return [self.command, "acp"]

    def prepare(self, workspace: Path, system: str, url: str) -> tuple[dict[str, str], list[dict[str, Any]]]:
        """Set up the empty `workspace` the agent runs in. Returns its environment and the `mcpServers` of `session/new`."""
        raise NotImplementedError

    def session_extra(self, system: str) -> dict[str, Any]:
        """Extra parameters of `session/new`."""
        return {}

    def permits(self, tool: str) -> bool:
        """False for a tool call that must never have run."""
        return True

    def update(self, update: Mapping[str, Any]) -> None:
        """A `session/update` of the running prompt."""

    def batch(self, session_id: str) -> list[tuple[str, dict[str, Any]]]:
        """The calls of the model response being run, for an agent that sends them one at a time; else nothing."""
        return []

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
    # agy keeps about 191,000 bytes and cuts the tail (seen on three rebuilt review transcripts); this leaves it room.
    prompt_limit = 180_000

    def __init__(self, command: str = "agy") -> None:
        super().__init__(command)
        # input, output, thought, cache read and write: agy reports running totals
        self._seen: tuple[int, ...] = (0, 0, 0, 0, 0)
        self._batched = -1  # the log step whose calls `batch` last gave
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

    def batch(self, session_id: str) -> list[tuple[str, dict[str, Any]]]:
        """Agy sends the calls of one model response over MCP one at a time, each only after the last is answered, so they are
        read from its own log, where the response is written whole before the first is sent. Each response is given once. The log
        is agy's internal format: anything unexpected gives nothing, and each call is then a turn of its own as before."""
        log_file = (
            Path.home() / ".gemini/antigravity-cli/brain" / session_id / ".system_generated/logs/transcript_full.jsonl"
        )
        try:
            for line in reversed(log_file.read_text(encoding="utf-8").splitlines()):
                if '"tool_calls"' not in line:
                    continue
                step = json.loads(line)
                if step.get("type") != "PLANNER_RESPONSE":
                    continue
                if int(step["step_index"]) <= self._batched:
                    break
                calls: list[tuple[str, dict[str, Any]]] = []
                for call in step["tool_calls"]:
                    args = call["args"]
                    if call["name"] != "call_mcp_tool" or args.get("ServerName") != SERVER:
                        continue  # its schema reads
                    sent: object = args.get("Arguments") or {}
                    arguments = cast(dict[str, Any], json.loads(sent) if isinstance(sent, str) else sent)
                    calls.append((str(args["ToolName"]), dict(arguments)))
                if calls:
                    self._batched = int(step["step_index"])
                return calls
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("agy: its log could not be read, so calls are taken one at a time: %s", e)
        return []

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


def _plan_env(*secrets: str) -> dict[str, str]:
    """The environment without API keys (the plan is what pays) and without the marks of a session we may be inside."""
    return {
        k: v
        for k, v in os.environ.items()
        if k not in secrets and k != "CLAUDECODE" and not k.startswith("CLAUDE_CODE_")
    }


class ClaudeCode(Agent):
    """`claude-agent-acp`, the Claude Agent SDK over ACP, on the Claude Code sign-in. Usage is read from the session's own log."""

    def argv(self) -> list[str]:
        return [self.command]

    def prepare(self, workspace: Path, system: str, url: str) -> tuple[dict[str, str], list[dict[str, Any]]]:
        env = _plan_env("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
        if cli := shutil.which("claude"):
            env["CLAUDE_CODE_EXECUTABLE"] = cli
        # Our calls are held until the engine has run the tool, which can take many minutes (a review by another agent): no
        # per-request or idle limit short of the hold, and no moving a slow call to a background task.
        env["MCP_TOOL_TIMEOUT"] = env["CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT"] = str(int(HOLD_S * 1000))
        env["CLAUDE_CODE_MCP_AUTO_BACKGROUND_MS"] = "0"
        return env, [{"type": "http", "name": SERVER, "url": url, "headers": []}]

    def session_extra(self, system: str) -> dict[str, Any]:
        # No tools of its own, none of the user's settings, memory or MCP servers: only what we give it.
        options = {"tools": [], "settingSources": [], "strictMcpConfig": True, "allowedTools": [f"mcp__{SERVER}"]}
        return {"_meta": {"systemPrompt": system or "Follow the instructions.", "claudeCode": {"options": options}}}

    def steps(self, session_id: str) -> list[Usage]:
        root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
        seen: dict[str, Usage] = {}  # one message is logged once per content block
        for log_file in root.glob(f"*/{session_id}.jsonl"):
            for row in _rows(log_file):
                message = cast(dict[str, Any], row.get("message") or {})
                used = cast(dict[str, int], message.get("usage") or {})
                if row.get("type") == "assistant" and used:
                    seen[str(message.get("id"))] = {
                        "input": used.get("input_tokens", 0),
                        "output": used.get("output_tokens", 0),
                        "cache": {
                            "read": used.get("cache_read_input_tokens", 0),
                            "write": used.get("cache_creation_input_tokens", 0),
                        },
                    }
        return list(seen.values())


# Codex's own tools and add-ons, all off: it is to act only through ours.
_CODEX_OFF = (
    "shell_tool",
    "unified_exec",
    "apps",
    "plugins",
    "remote_plugin",
    "multi_agent",
    "computer_use",
    "browser_use",
    "browser_use_external",
    "in_app_browser",
    "image_generation",
    "goals",
    "sleep_tool",
    "view_image",
    "code_mode_host",
    "tool_suggest",
    "hooks",
)


class Codex(Agent):
    """`codex-acp` on the ChatGPT sign-in. Our system prompt goes in as developer instructions; usage is read from the session's log."""

    effort_option = "reasoning_effort"

    def argv(self) -> list[str]:
        return [self.command]

    def prepare(self, workspace: Path, system: str, url: str) -> tuple[dict[str, str], list[dict[str, Any]]]:
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        try:
            users = tomllib.loads((home / "config.toml").read_text(encoding="utf-8")).get("mcp_servers", {})
        except (OSError, ValueError):
            users = {}
        servers: dict[str, Any] = {name: {"enabled": False} for name in cast(dict[str, Any], users)}
        # Given here, not in `session/new`, so its calls can be approved in advance: with `never` they are refused otherwise.
        servers[SERVER] = {"url": url, "default_tools_approval_mode": "approve", "tool_timeout_sec": int(HOLD_S)}
        config = {
            "developer_instructions": system,
            "approval_policy": "never",
            "sandbox_mode": "read-only",
            "web_search": "disabled",
            "project_doc_max_bytes": 0,
            "mcp_servers": servers,
            "features": dict.fromkeys(_CODEX_OFF, False),
        }
        env = _plan_env("OPENAI_API_KEY", "CODEX_API_KEY")
        env["CODEX_CONFIG"] = json.dumps(config)
        if cli := shutil.which("codex"):
            env["CODEX_PATH"] = cli
        return env, []

    def steps(self, session_id: str) -> list[Usage]:
        root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
        out: list[Usage] = []
        total: object = None
        for log_file in root.glob(f"**/rollout-*{session_id}.jsonl"):
            for row in _rows(log_file):
                payload = cast(dict[str, Any], row.get("payload") or {})
                info = cast(dict[str, Any], payload.get("info") or {})
                used = cast(dict[str, int], info.get("last_token_usage") or {})
                # the same count is logged again when only the rate limits moved
                if payload.get("type") != "token_count" or not used or info.get("total_token_usage") == total:
                    continue
                total = info.get("total_token_usage")
                cached = used.get("cached_input_tokens", 0)
                thought = used.get("reasoning_output_tokens", 0)
                out.append(
                    {
                        "input": used.get("input_tokens", 0) - cached,
                        "output": used.get("output_tokens", 0) - thought,
                        "reasoning": thought,
                        "cache": {"read": cached},
                    }
                )
        return out


def _rows(path: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(cast(dict[str, Any], json.loads(line)))
        except ValueError:
            continue  # a line still being written
    return out


AGY = "agy/"
CLAUDE = "claude-code/"
CODEX = "codex/"
# The ids that name an agent outright. Listed, not "anything with a slash": strata-models has ids such as `vendor/model` too.
OPENCODE_PREFIXES = ("google-ai-plan/", "opencode/", "opencode-go/")
AGENT_PREFIXES = (AGY, CLAUDE, CODEX, *OPENCODE_PREFIXES)


def is_agent_id(model: str) -> bool:
    return model.startswith(AGENT_PREFIXES)


def agent_for(
    model: str,
    *,
    opencode: str,
    agy: str,
    claude: str = "claude-agent-acp",
    codex: str = "codex-acp",
    usage_reader: UsageReader | None = None,
) -> tuple[Agent, str]:
    """The agent that serves `model`, and the model's name to that agent."""
    if model.startswith(AGY):
        return Antigravity(agy), model.removeprefix(AGY)
    if model.startswith(CLAUDE):
        return ClaudeCode(claude), model.removeprefix(CLAUDE)
    if model.startswith(CODEX):
        return Codex(codex), model.removeprefix(CODEX)
    if "/" not in model:
        raise llm.LlmError(f"an agent model is provider/model or {AGY}model, not {model!r}")
    return OpenCode(opencode, usage_reader), model
