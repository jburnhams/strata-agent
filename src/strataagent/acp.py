"""An `LlmClient` that runs each model turn through an ACP agent (`opencode acp`, `agy acp`) instead of strata-models (docs/acp.md).

What differs between agents is in `acp_agents`.

The engine owns the turn loop: it asks for one turn, runs the tools itself and asks again. An ACP agent owns its loop too, so this
inverts it: our tools are served to the agent over MCP, an incoming tool call is *held* and handed to the engine as the turn's
`tool_calls`, and the engine's tool results, found in the next request, answer it. Tools, gates, budgets and records stay ours.

One agent process serves one conversation. Its history lives inside the agent, so a request that no longer extends what the agent has
seen (compaction, a resumed run, another process) starts a new one with the history written out as text.

A turn that calls tools has no usage report until the agent has its results (the step is not over), so `settle` hands the results in as
soon as the engine has them and returns that step's usage; the engine adds it to the turn it belongs to."""

import atexit
import json
import logging
import queue
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Literal, cast

from strataagent import acp_gate, llm
from strataagent.acp_agents import HOLD_S, OPENCODE_PREFIXES, SERVER, Agent, Usage, UsageReader, agent_for, is_agent_id
from strataagent.acp_gate import Gate, Places
from strataagent.acp_groups import Limits, Member, usage_root
from strataagent.armodds import Arm, agent_efforts

log = logging.getLogger(__name__)

# No further tool call for this long after one arrives: the step's calls are all in.
BATCH_QUIET_S = 1.0
IDLE_CLOSE_S = HOLD_S
USAGE_WAIT_S = 20.0
_EVICTED = "[Evicted one-turn image(s)"
# The plan's own words for a used-up allowance. A passing rate limit is not one: the agent waits and retries those itself.
_SPENT = re.compile(
    r"reached your (monthly|today's).*(allowance|limit)|usage limit reached|free-limit|quota (exceeded|exhausted|reached)|insufficient.quota"
    r"|exhausted your (capacity|quota)|resource.exhausted|hit your (session|weekly|usage|monthly|opus|sonnet|\d+[- ]hour)[ a-z-]*limit",  # Claude Code and Codex
    re.IGNORECASE,
)
# How long a group member that failed, its allowance aside, is tried after the others.
REST_S = 600.0
BUSY_S = 5.0  # between looks for a free place (`acp_concurrency`)
DEFAULT_EFFORT = "low"


# What `agent-model`'s requests would cost at list price (one `LlmUsage` per request), None when nothing prices it.
Pricer = Callable[[str, list[llm.LlmUsage]], float | None]


def as_usage(steps: list[Usage]) -> llm.LlmUsage:
    """OpenCode counts cached and reasoning tokens apart; ours are inside `tokens_in` and `tokens_out`. A plan bills no money."""
    total = llm.LlmUsage()
    for s in steps:
        cache = cast(Mapping[str, int], s.get("cache") or {})
        total.tokens_in += int(s.get("input") or 0) + int(cache.get("read") or 0) + int(cache.get("write") or 0)
        total.tokens_out += int(s.get("output") or 0) + int(s.get("reasoning") or 0)
        total.cache_read += int(cache.get("read") or 0)
        total.cache_write += int(cache.get("write") or 0)
        total.tokens_reasoning += int(s.get("reasoning") or 0)
        total.model_steps += 1
    return total


class _Busy(Exception):
    """No place free for this agent."""


class AllowanceSpent(llm.LlmInfrastructureError):
    """The agent's plan has nothing left."""


@dataclass
class _Call:
    id: str
    name: str
    arguments: dict[str, Any]
    answered: threading.Event = field(default_factory=threading.Event)
    content: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    planned: bool = False  # read from the agent's log, not yet sent by it


def _blocks(content: object) -> list[dict[str, Any]]:
    """Our message content (text, or OpenAI-style blocks) as MCP/ACP content blocks."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    out: list[dict[str, Any]] = []
    for b in cast(list[dict[str, Any]], content or []):
        url = cast(dict[str, str], b.get("image_url") or {}).get("url", "")
        if url.startswith("data:"):
            head, _, data = url.partition(",")
            out.append({"type": "image", "mimeType": head[5:].split(";")[0], "data": data})
        elif b.get("type") == "text":
            out.append({"type": "text", "text": str(b.get("text") or "")})
    return out


def _shape(message: Mapping[str, Any]) -> tuple[str, str, str, tuple[str, ...]]:
    """What makes two histories the same conversation. Images are left out: the engine swaps a one-turn image for a note once it has
    been answered, and the agent, which has already seen it, need not start again for that."""
    content = message.get("content")
    text = (
        content
        if isinstance(content, str)
        else "".join(str(b.get("text") or "") for b in cast(list[dict[str, Any]], content or []))
    )
    calls = tuple(str(c.get("id")) for c in cast(list[dict[str, Any]], message.get("tool_calls") or []))
    return (
        str(message.get("role")),
        str(message.get("tool_call_id") or ""),
        text.partition(_EVICTED)[0].strip(),
        calls,
    )


def _answer(conversation: "_Conversation", messages: list[dict[str, Any]]) -> bool:
    """Give the held calls their results from `messages`; False when they are not all there yet."""
    new = messages[len(conversation.sent) :]
    results = {m["tool_call_id"]: m for m in new if m.get("role") == "tool"}
    if not all(c.id in results for c in conversation.pending):
        return False
    # What followed the results (a steer, a rendered image) goes with the last one: the agent takes nothing else mid-turn.
    extra = [b for m in new if m.get("role") == "user" for b in _blocks(m.get("content"))]
    for c in conversation.pending:
        c.content = _blocks(results[c.id].get("content")) + (extra if c is conversation.pending[-1] else [])
        c.answered.set()
    conversation.early = [c for c in conversation.pending if c.planned]
    conversation.agent.handed = time.monotonic()
    conversation.pending, conversation.sent = [], list(messages)
    return True


_KEEP_NEWEST = 6  # messages at the end that are never shortened
_OMITTED = "[omitted to fit the prompt; call the tool again if you need it]"


def _size(value: object) -> int:
    return len(str(value).encode())


def _fit(messages: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """`messages` with their oldest, least needed text stubbed until the text is within `limit` bytes. An agent that is given more
    cuts the end of the prompt, where the latest request is, so what goes is chosen here: old tool results, then old call
    arguments, then the middle of the first message (its diff). The newest messages and the last user message stay whole."""
    out = [dict(m) for m in messages]

    def text(m: dict[str, Any]) -> int:
        calls = cast(list[dict[str, Any]], m.get("tool_calls") or [])
        return sum(_size(b.get("text", "")) for b in _blocks(m.get("content"))) + sum(
            _size(c["function"]["arguments"]) for c in calls
        )

    over = sum(text(m) for m in out) - limit
    if over <= 0:
        return out
    last_user = max((i for i, m in enumerate(out) if m.get("role") == "user"), default=-1)
    old = [i for i in range(len(out) - _KEEP_NEWEST) if i != last_user]
    for i in old:
        if over > 0 and out[i].get("role") == "tool" and text(out[i]) > len(_OMITTED):
            over -= text(out[i]) - len(_OMITTED)
            out[i]["content"] = _OMITTED
    for i in old:
        calls = cast(list[dict[str, Any]], out[i].get("tool_calls") or [])
        if over > 0 and calls:
            before = text(out[i])
            out[i]["tool_calls"] = [
                {**c, "function": {**c["function"], "arguments": _OMITTED}}
                if _size(c["function"]["arguments"]) > len(_OMITTED)
                else c
                for c in calls
            ]
            over -= before - text(out[i])
    if over > 0 and out and last_user != 0:
        whole = "".join(str(b.get("text", "")) for b in _blocks(out[0].get("content")))
        cut = min(over + 200, max(len(whole) - 400, 0))
        keep = (len(whole) - cut) // 2
        if cut > len(_OMITTED) + 2:  # else the note is longer than what it replaces
            content = out[0].get("content")
            blocks = cast(list[dict[str, Any]], content) if isinstance(content, list) else []
            pictures = [b for b in blocks if b.get("type") != "text"]
            shorter = f"{whole[:keep]}\n{_OMITTED}\n{whole[len(whole) - keep :]}"
            out[0]["content"] = [{"type": "text", "text": shorter}, *pictures] if pictures else shorter
            over -= _size(whole) - _size(shorter)
    log.warning("acp: the prompt was shortened to fit %d bytes (%d still over)", limit, max(over, 0))
    return out


def transcript(messages: list[dict[str, Any]], limit: int | None = None) -> list[dict[str, Any]]:
    """A conversation as one prompt: a single user message as it is, anything longer with each turn labelled."""
    if len(messages) == 1 and messages[0].get("role") == "user":
        return _blocks(messages[0].get("content"))
    if limit is not None:
        messages = _fit(messages, limit)
    out: list[dict[str, Any]] = [
        {"type": "text", "text": "This conversation is already under way; continue it from the end.\n"}
    ]
    for m in messages:
        calls = [c["function"] for c in cast(list[dict[str, Any]], m.get("tool_calls") or [])]
        head = f"\n## {m.get('role')}" + (f" (call {m['tool_call_id']})" if m.get("tool_call_id") else "")
        out.append({"type": "text", "text": head + "\n"})
        out.extend(_blocks(m.get("content")))
        for c in calls:
            out.append({"type": "text", "text": f"Called {c['name']} with {c['arguments']}\n"})
    return out


def _least_effort(option: dict[str, Any]) -> str:
    """What `none` means on this model: the least of the efforts it offers."""
    offered = {v.get("value") for v in cast(list[dict[str, Any]], option.get("options") or [])}
    return next((e for e in ("none", "minimal") if e in offered), "low")


class _Process:
    """One ACP agent process, the MCP server it gets our tools from, and what it has said since it was last asked."""

    def __init__(
        self,
        agent: Agent,
        model: str,
        system: str,
        tools: list[dict[str, Any]],
        effort: str | None,
        parallel: list[str] | None = None,
    ) -> None:
        self.agent = agent
        self.model = model  # the agent's own name for it
        self.parallel = frozenset(parallel or ())
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.text: list[str] = []
        self.steps_read = 0
        # When the model was last given something to go on (its prompt, or its tools' results) and last said something.
        self.handed = self.heard = time.monotonic()
        self.tools = [t.get("function", t) for t in tools]
        self.http = _serve(self)
        self.cwd = tempfile.mkdtemp(prefix="strata-acp-")  # empty: nothing of a repository reaches the agent unasked
        url = f"http://127.0.0.1:{self.http.server_port}/mcp"
        env, servers = agent.prepare(Path(self.cwd), system, url)
        self.process = subprocess.Popen(  # noqa: S603 - the configured agent command
            agent.argv(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=self.cwd,
        )
        self._ids = 0
        self._replies: dict[int, queue.Queue[dict[str, Any]]] = {}
        self._write = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()
        self.effort: str | None = None  # what the agent was set to
        try:
            self.request("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
            session = self.request(
                "session/new", {"cwd": self.cwd, "mcpServers": servers, **agent.session_extra(system)}
            )
            self.session_id = str(session["sessionId"])
            configured = self._configure("model", model)  # the options that follow are this model's
            options = {o.get("id"): o for o in cast(list[dict[str, Any]], configured.get("configOptions") or [])}
            # Set even for a job that asks for none: the agents' own defaults differ (agy starts at high).
            if agent.effort_option in options:
                self.effort = effort or DEFAULT_EFFORT
                if self.effort == "none":
                    self.effort = _least_effort(options[agent.effort_option])
                self._configure(agent.effort_option, self.effort)
        except BaseException:
            self.close()
            raise

    def _configure(self, option: str, value: str) -> dict[str, Any]:
        return self.request(
            "session/set_config_option", {"sessionId": self.session_id, "configId": option, "value": value}
        )

    def _send(self, message: dict[str, Any]) -> None:
        stdin = self.process.stdin
        with self._write:
            try:
                if stdin is None:
                    raise BrokenPipeError
                stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
                stdin.flush()
            except (BrokenPipeError, ValueError) as e:
                raise llm.LlmInfrastructureError("the ACP agent is gone") from e

    def _start(self, method: str, params: dict[str, Any], reply: queue.Queue[dict[str, Any]]) -> None:
        with self._write:
            self._ids += 1
            number = self._ids
            self._replies[number] = reply
        self._send({"id": number, "method": method, "params": params})

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        reply: queue.Queue[dict[str, Any]] = queue.Queue()
        self._start(method, params, reply)
        try:
            answer = reply.get(timeout=120)
        except queue.Empty:
            raise llm.LlmInfrastructureError(f"the ACP agent did not answer {method}") from None
        if "error" in answer:
            raise llm.LlmInfrastructureError(f"ACP {method}: {answer['error'].get('message')}")
        return cast(dict[str, Any], answer.get("result") or {})

    def prompt(self, content: list[dict[str, Any]]) -> None:
        """Send a prompt; its end arrives as a `done` event, after any tool calls it makes."""
        done: queue.Queue[dict[str, Any]] = queue.Queue()
        self.handed = time.monotonic()
        self._start("session/prompt", {"sessionId": self.session_id, "prompt": content}, done)
        threading.Thread(target=lambda: self.say("done", done.get()), daemon=True).start()

    def say(self, kind: str, value: Any) -> None:
        """An event for `_turn`, timed as it arrives: it may be read much later."""
        self.heard = time.monotonic()
        self.events.put((kind, value))

    def cancel(self) -> None:
        self._send({"method": "session/cancel", "params": {"sessionId": self.session_id}})

    def _read(self) -> None:
        for line in self.process.stdout or ():
            try:
                message = cast(dict[str, Any], json.loads(line))
            except ValueError:
                continue
            if "method" not in message:
                reply = self._replies.pop(int(message.get("id") or 0), None)
                if reply is not None:
                    reply.put(message)
            elif "id" in message:  # it asks us something (a permission): nothing is granted
                self._send({"id": message["id"], "result": {"outcome": {"outcome": "cancelled"}}})
            else:
                update = cast(dict[str, Any], message.get("params", {}).get("update") or {})
                kind = update.get("sessionUpdate")
                if kind == "agent_message_chunk":
                    self.text.append(str(update.get("content", {}).get("text") or ""))
                elif kind == "tool_call_update" and update.get("status") == "completed":
                    name = str(update.get("name") or "")
                    if not self.agent.permits(name):
                        self.say("done", {"error": {"message": f"the agent ran its own tool {name}: stopped"}})
                        self.process.kill()
                self.agent.update(update)
        gone = {"error": {"message": "the ACP agent exited"}}
        for reply in list(self._replies.values()):
            reply.put(gone)

    def close(self) -> None:
        self.process.kill()
        self.http.shutdown()
        self.http.server_close()
        shutil.rmtree(self.cwd, ignore_errors=True)


def _serve(agent: "_Process") -> ThreadingHTTPServer:
    """The MCP server (streamable HTTP, plain JSON answers) that offers the turn's tools and holds each call until it is answered."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _empty(self, status: int) -> None:
            self.send_response(status)
            self.send_header("content-length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            self._empty(405)

        def do_DELETE(self) -> None:
            self._empty(200)

        def do_POST(self) -> None:
            message = cast(dict[str, Any], json.loads(self.rfile.read(int(self.headers.get("content-length") or 0))))
            if "id" not in message:
                return self._empty(202)
            method = message.get("method")
            params = cast(dict[str, Any], message.get("params") or {})
            result: dict[str, Any] = {}
            if method == "initialize":
                result = {
                    "protocolVersion": params.get("protocolVersion"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": SERVER, "version": "1"},
                }
            elif method == "tools/list":
                result = {
                    "tools": [
                        {
                            "name": t["name"],
                            "description": t.get("description", ""),
                            "inputSchema": t.get("parameters") or t.get("input_schema") or {"type": "object"},
                            **({"annotations": {"readOnlyHint": True}} if t["name"] in agent.parallel else {}),
                        }
                        for t in agent.tools
                    ]
                }
            elif method == "tools/call":
                call = _Call(f"acp_{uuid.uuid4().hex[:16]}", str(params["name"]), dict(params.get("arguments") or {}))
                agent.say("call", call)
                if not call.answered.wait(IDLE_CLOSE_S):
                    call.content = [{"type": "text", "text": "Error: the tool did not finish."}]
                result = {"content": call.content}
            body = json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}).encode()
            try:
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass  # the agent went away while the call was held

    class Server(ThreadingHTTPServer):
        def handle_error(self, request: object, client_address: object) -> None:
            log.debug("acp: the agent dropped a connection")  # it probes with a GET and closes without reading

    server = Server(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@dataclass
class _Conversation:
    agent: _Process
    key: tuple[str, str, str]
    sent: list[dict[str, Any]]
    pending: list[_Call] = field(default_factory=list[_Call])
    used: float = 0.0
    early: list[_Call] = field(default_factory=list[_Call])  # calls of this response still to arrive (`_Call.planned`)


class AcpClient:
    """`llm.LlmClient` over ACP. `models` maps a requested strata-models id to an agent model (`provider/model`); `*` is the rest, and
    the value `strata-models` keeps that id on `fallback`. An agent's work never moves there: with no allowance left, the call waits."""

    def __init__(
        self,
        models: Mapping[str, str],
        *,
        fallback: llm.LlmClient | None = None,
        command: str = "opencode",
        agy_command: str = "agy",
        claude_command: str = "claude-agent-acp",
        codex_command: str = "codex-acp",
        timeout: float = 1800.0,
        usage_reader: UsageReader | None = None,
        groups: Mapping[str, list[Member]] | None = None,
        reserve: float = 0.0,
        limits: Limits | None = None,
        gate: Gate | None = None,
        places: Places | None = None,
        odds: Callable[[Sequence[Arm]], list[float]] | None = None,
        pricer: Pricer | None = None,
        multiplier: Callable[[str], float | None] | None = None,
        explore: float = 0.0,
        default_efforts: Sequence[str] = (),
    ) -> None:
        self.pricer = pricer
        self.default_efforts = list(default_efforts)  # drawn from for a job that names no effort, as reviews do
        self.multiplier = multiplier
        self.odds = odds
        self.explore = explore  # the share of weighted runs each member is asked first on, whatever its tier
        self.models = dict(models)
        self.groups = dict(groups or {})
        self.reserve = reserve
        self.limits = limits or Limits(agy=agy_command, root=usage_root())
        self.random: Callable[[], float] = random.random
        self.gate = gate or Gate()
        self.places = places or Places({})
        self.sleep: Callable[[float], None] = time.sleep
        self._member: dict[tuple[str, int], tuple[str, str | None]] = {}  # (group, run) to its member and effort
        self.fallback = fallback
        self.command = command
        self.agy_command = agy_command
        self.claude_command = claude_command
        self.codex_command = codex_command
        self.timeout = timeout
        self.usage_reader = usage_reader
        self._open: list[_Conversation] = []
        self._lock = threading.Lock()
        self._failed: dict[str, float] = {}  # group member to when it stops being tried last
        atexit.register(self.close)

    def model_for(self, requested: str) -> str | None:
        """The agent model for a requested id, or None for one that stays on strata-models."""
        name = llm.split_fallback(requested)[0]
        if is_agent_id(name):
            return name
        name = name.partition(":")[0]
        model = self.models.get(name) or self.models.get("*")
        return None if model in (None, "strata-models") else model

    def _low(self, member: Member, held: str | None) -> bool:
        """Its plan is down to the reserve, and the run is not already on it."""
        if member.model == held or not self.reserve:
            return False
        left = self.limits.left(member.model)
        return left is not None and left <= self.reserve

    def _ask(self, model: str, req: llm.LlmRequest) -> llm.LlmResponse | None:
        with self.places.take(model) as free:
            if not free:
                raise _Busy
            return self._ask_open(model, req)

    def _ask_open(self, model: str, req: llm.LlmRequest) -> llm.LlmResponse | None:
        """One turn on the agent, or None when its harness has no allowance: found now, or not yet due another try."""
        name = acp_gate.allowance(model)
        probe = self.gate.claim(name)
        if probe is None:
            return None
        try:
            response = self._agent_turn(model, req)
        except AllowanceSpent as e:
            log.warning("acp: %s has no allowance: %s", name, e)
            self.gate.block(name)
            return None
        if probe:
            self.gate.clear(name)
        return response

    def _pause(self, what: str, models: list[str], req: llm.LlmRequest) -> None:
        """Sleep until the first of these harnesses is due another try, or for the whole interval when none is marked spent."""
        waits = [w for m in models if (w := self.gate.wait(acp_gate.allowance(m))) > 0]
        seconds = max(1.0, min(waits, default=self.gate.every))
        log.warning("acp: no allowance for %s, trying again in %d s", what, int(seconds))
        self._wait(req, "allowance", seconds)

    def _wait(self, req: llm.LlmRequest, reason: Literal["busy", "allowance"], seconds: float) -> None:
        if req.on_wait is not None:
            req.on_wait(reason, seconds)
        self.sleep(seconds)

    def _choices(self, req: llm.LlmRequest) -> Sequence[str]:
        """The efforts to draw between: the job's own choices; for a job that names no effort at all, the defaults."""
        return req.effort_choices or ([] if req.reasoning_effort else self.default_efforts)

    def _efforts(self, member: Member, req: llm.LlmRequest) -> dict[str, float]:
        """The efforts this member may be set to (its own, else the job's choices, else the one the job asked for, else the
        client's `default_efforts`), with their weights.
        `none` and the model's own are the agents' least, `low`."""
        choices = self._choices(req) or [req.reasoning_effort or ""]
        efforts = [member.effort] if member.effort else agent_efforts(choices)
        arms = [(member.model, e) for e in efforts]
        return dict(zip(efforts, self.odds(arms) if self.odds else [1.0] * len(arms), strict=True))

    def _effort(self, member: Member, req: llm.LlmRequest) -> str | None:
        """One of them, in proportion to its weight; the job's own when it named one and gave no choices."""
        if member.effort or not self._choices(req):
            return member.effort or req.reasoning_effort
        weight = self._efforts(member, req)
        at = self.random() * sum(weight.values())
        for effort, w in weight.items():
            at -= w
            if at < 0:
                return effort
        return list(weight)[-1]  # a rounding remainder

    def _draw(self, members: list[Member], req: llm.LlmRequest) -> list[Member]:
        """Tier by tier, each ordered as `_draw_tier` says. Where the draw is by what each has found, each member is also asked first on
        `explore` of runs: a later tier, or one behind a member with its own allowance, would otherwise go unasked and its weight go stale.
        A share too large for the group is cut to an even split, so that no member is left out of it."""
        order = [
            m
            for t in sorted({m.tier for m in members})
            for m in self._draw_tier([m for m in members if m.tier == t], req)
        ]
        if not self.explore:
            return order
        at = self.random() / min(self.explore, 1.0 / len(members))
        if at >= len(members):
            return order
        chosen = members[int(at)]
        return [chosen, *(m for m in order if m != chosen)]

    def _draw_tier(self, members: list[Member], req: llm.LlmRequest) -> list[Member]:
        """OpenCode's members first, as listed: its plan has an allowance of its own. Then the other agents in a random order, one with
        more of its plan left the likelier to come sooner. A plan that does not say what it
        has left is weighted as the average of those that do."""
        first = [m for m in members if m.model.startswith(OPENCODE_PREFIXES)]
        agents = [m for m in members if m not in first]
        left = {m.model: self.limits.left(m.model) for m in agents}
        known = [v for v in left.values() if v is not None]
        unknown = sum(known) / len(known) if known else 100.0
        weight = {m: max(unknown if v is None else v, 0.01) for m, v in left.items()}
        for (
            m
        ) in agents:  # and by what it has found in reviews, whoever asks: the mean over the efforts it may be set to
            efforts = self._efforts(m, req)
            weight[m.model] *= sum(efforts.values()) / len(efforts)
        drawn = sorted(agents, key=lambda m: self.random() ** (1.0 / weight[m.model]), reverse=True)
        return first + drawn

    def _group(self, name: str, req: llm.LlmRequest) -> llm.LlmResponse:
        """The group's agents, OpenCode's first and the rest in a weighted random order. A run stays on the one that served it until that
        one fails; the reserve keeps new runs off a low plan but does not move a run already on it. When none can take it for want of
        allowance, wait and go round again."""
        key = (name, req.run_id if req.run_id is not None else -1)
        members = self.groups[name]
        while True:
            held, held_effort = self._member.get(key, (None, None)) if req.run_id is not None else (None, None)
            order = sorted(
                self._draw(members, req),
                key=lambda m: (time.monotonic() < self._failed.get(m.model, 0.0), m.model != held),
            )
            failure: llm.LlmError | None = None
            short = False  # some member was passed over for its allowance
            busy = False  # some member has as many turns running as it may
            for member in order:
                if self._low(member, held):
                    short = True
                    continue
                effort = held_effort if member.model == held else self._effort(member, req)
                asked = req.model_copy(update={"model": member.model, "reasoning_effort": effort})
                try:
                    response = self._ask(member.model, asked)
                except _Busy:
                    busy = True
                    if member.model == held:  # its conversation is there: wait for a place rather than move
                        break
                    continue
                except llm.ContextOverflowError:
                    raise
                except llm.LlmError as e:
                    log.warning("acp: %s of %s failed, trying the next: %s", member.model, name, e)
                    self._failed[member.model] = time.monotonic() + REST_S
                    failure = e
                    continue
                if response is None:
                    short = True
                    continue
                if req.run_id is not None:
                    self._member[key] = (member.model, effort)
                return response
            if busy:
                self._wait(req, "busy", BUSY_S)
                continue
            if failure is not None and not short:
                raise failure
            self._pause(name, [m.model for m in members], req)

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        name = llm.split_fallback(req.model)[0].partition(":")[0]
        if name in self.groups:
            return self._group(name, req)
        model = self.model_for(req.model)
        if model in self.groups:
            return self._group(model, req)
        if model is None:
            if self.fallback is None:
                raise llm.LlmInfrastructureError(f"no ACP model for {req.model!r} and no strata-models")
            return self.fallback.complete(req)
        while True:
            try:
                response = self._ask(model, req)
            except _Busy:
                self._wait(req, "busy", BUSY_S)
                continue
            if response is not None:
                return response
            self._pause(model, [model], req)

    def _agent_turn(self, model: str, req: llm.LlmRequest) -> llm.LlmResponse:
        """One turn on an agent, keeping it for the next while it waits on tool results."""
        key = (
            model,
            req.system,
            json.dumps([req.tools, req.reasoning_effort, req.run_id, req.parallel_tools], sort_keys=True),
        )
        conversation = self._take(key, req)
        try:
            response = self._turn(conversation, model)
        except llm.LlmError:
            conversation.agent.close()
            raise
        if response.tool_calls:
            with self._lock:
                self._open.append(conversation)
        else:
            conversation.agent.close()
        return response

    def _take(self, key: tuple[str, str, str], req: llm.LlmRequest) -> _Conversation:
        """The open conversation this request extends, with its held calls answered; else a new one."""
        messages = req.messages
        shapes = [_shape(m) for m in messages]
        with self._lock:
            stale = [c for c in self._open if time.monotonic() - c.used > IDLE_CLOSE_S]
            # An earlier conversation of this run with the same model and prompt is this one or is out of date.
            same = [c for c in self._open if c.key == key and c not in stale]
            self._open = [c for c in self._open if c not in same and c not in stale]
        for c in stale:
            c.agent.close()
        found = next((c for c in same if shapes[: len(c.sent)] == [_shape(m) for m in c.sent]), None)
        for c in same:
            if c is not found:
                c.agent.close()
        if found is not None:
            waiting = bool(found.pending)
            # Already answered by `settle`: only a request that adds nothing since can carry on.
            if _answer(found, messages) if waiting else len(messages) == len(found.sent):
                return found
            found.agent.close()
        model = key[0]
        kind, name = agent_for(
            model,
            opencode=self.command,
            agy=self.agy_command,
            claude=self.claude_command,
            codex=self.codex_command,
            usage_reader=self.usage_reader,
        )
        agent = _Process(kind, name, req.system, req.tools, req.reasoning_effort, req.parallel_tools)
        conversation = _Conversation(agent, key, list(messages))
        try:
            agent.prompt(transcript(messages, kind.prompt_limit))
        except BaseException:
            agent.close()
            raise
        return conversation

    def _turn(self, conversation: _Conversation, model: str) -> llm.LlmResponse:
        """Wait for the agent to either call tools or finish."""
        agent = conversation.agent
        calls: list[_Call] = []
        stop = ""
        deadline = time.monotonic() + self.timeout
        while not stop:
            try:
                kind, value = agent.events.get(
                    timeout=BATCH_QUIET_S if calls else max(0.1, deadline - time.monotonic())
                )
            except queue.Empty:
                if calls:
                    break
                agent.cancel()
                raise llm.LlmInfrastructureError(f"the ACP agent said nothing in {int(self.timeout)} s") from None
            if kind == "call":
                if self._serve_early(conversation, value):
                    deadline = time.monotonic() + self.timeout
                    continue
                calls.append(value)
                if conversation.early:
                    break  # its whole response was read from the agent's log
                continue
            if "error" in value:
                message = str(value["error"].get("message"))
                if _SPENT.search(message):
                    raise AllowanceSpent(f"ACP agent: {message}")
                if "context" in message.lower() or "too long" in message.lower():
                    raise llm.ContextOverflowError(message)
                raise llm.LlmInfrastructureError(f"ACP agent: {message}")
            stop = str(value.get("result", {}).get("stopReason") or "end_turn")
        text, agent.text = "".join(agent.text), []
        if calls:
            calls, conversation.early = [*calls, *conversation.early], []
        conversation.pending, conversation.used = calls, time.monotonic()
        replayed: dict[str, Any] = {"role": "assistant", "content": text}
        if calls:
            replayed["tool_calls"] = [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}} for c in calls
            ]
        conversation.sent = [*conversation.sent, replayed]
        usage = llm.LlmUsage() if calls else self._usage(agent, one=False)
        return llm.LlmResponse(
            text=text,
            tool_calls=[
                llm.LlmToolCall(id=c.id, name=c.name.removeprefix(f"{SERVER}_"), arguments=c.arguments) for c in calls
            ],
            stop_reason="tool_use" if calls else {"max_tokens": "max_tokens"}.get(stop, "end_turn"),
            resolved_model=model,
            reasoning_effort=agent.effort,
            usage=usage,
            # From the agent being given its prompt or results to the last thing it said: our tools run outside that, and so does the
            # quiet waited out after its last call.
            model_seconds=round(max(0.0, agent.heard - agent.handed), 3),
        )

    def _serve_early(self, conversation: _Conversation, call: _Call) -> bool:
        """Calls that run together are one turn even from an agent that sends them one by one (`Agent.batch`). The first to
        arrive of a response brings the rest into `early` for this turn; true for a later one, which already has its result."""
        fresh = conversation.agent.agent.batch(conversation.agent.session_id)
        if fresh:
            sent = (call.name.removeprefix(f"{SERVER}_"), call.arguments)
            at = fresh.index(sent) if sent in fresh else len(fresh)
            conversation.early = [_Call(f"acp_{uuid.uuid4().hex[:16]}", n, a, planned=True) for n, a in fresh[at + 1 :]]
            return False
        for held in conversation.early:
            if (held.name, held.arguments) == (call.name.removeprefix(f"{SERVER}_"), call.arguments):
                conversation.early.remove(held)
                call.content = held.content
                call.answered.set()
                return True
        conversation.early = []
        return False

    def _usage(self, agent: _Process, *, one: bool) -> llm.LlmUsage:
        """The usage not yet reported: one step's (a tool turn, waited for), or all that is left (the answer). An agent that
        reports as it goes has it already, its own hidden steps (reading a tool's schema) included."""
        if agent.agent.reports_usage:
            one = False
        deadline = time.monotonic() + USAGE_WAIT_S
        wait = 0.5
        while True:
            steps = agent.agent.steps(agent.session_id)
            if agent.agent.reports_usage or len(steps) > agent.steps_read or time.monotonic() > deadline:
                end = min(agent.steps_read + 1, len(steps)) if one else len(steps)
                new, agent.steps_read = steps[agent.steps_read : end], max(agent.steps_read, end)
                return self._priced(agent.model, new)
            time.sleep(wait)  # each look is a process: back off
            wait = min(wait * 2, 4.0)

    def _priced(self, model: str, steps: list[Usage]) -> llm.LlmUsage:
        """`steps` summed, with their list cost: a plan bills nothing, and comparing it with the gateway needs what it would have."""
        usage = as_usage(steps)
        if not steps:
            return usage
        usage.list_cost_usd = self.pricer(model, [as_usage([s]) for s in steps]) if self.pricer else None
        if usage.list_cost_usd is None:
            usage.unpriced_steps = usage.model_steps
        elif self.multiplier and (worth := self.multiplier(model)):
            usage.effective_cost_usd = usage.list_cost_usd / worth
        return usage

    def settle(self, run_id: int, messages: list[dict[str, Any]], *, over: bool) -> llm.LlmUsage | None:
        """Hand the last turn's tool results to the agent and return that step's usage. `over`: no further turn is wanted, so the
        agent is stopped. None when there is nothing held for the run, or some result is not in yet (the next turn brings it)."""
        with self._lock:
            conversation = next((c for c in self._open if json.loads(c.key[2])[2] == run_id and c.pending), None)
        if conversation is None:
            if over:
                self.release(run_id)
            return None
        if not _answer(conversation, messages):
            if over:
                self.release(run_id)
            return None
        usage = self._usage(conversation.agent, one=True)
        if over:
            self.release(run_id)
        return usage

    def holding(self, run_id: int) -> bool:
        """True while an agent is kept for the run."""
        with self._lock:
            return any(json.loads(c.key[2])[2] == run_id for c in self._open)

    def release(self, run_id: int) -> None:
        """Stop the agents of a finished run."""
        with self._lock:
            done = [c for c in self._open if json.loads(c.key[2])[2] == run_id]
            self._open = [c for c in self._open if c not in done]
        for c in done:
            c.agent.cancel()
            c.agent.close()

    def close(self) -> None:
        with self._lock:
            open_, self._open = self._open, []
        for c in open_:
            c.agent.close()

    def answers_now(self, model: str) -> bool:
        """A plan has no batch price, and a held agent lives in this process: the engine takes these turns at once, whatever the
        run's priority, instead of parking the run on a job."""
        name = llm.split_fallback(model)[0].partition(":")[0]
        return name in self.groups or self.model_for(model) is not None

    def submit_async(self, req: llm.LlmRequest) -> int:
        """Only for a model that stays on strata-models (see `answers_now`)."""
        if self.fallback is None:
            raise llm.LlmInfrastructureError("there is no batch over ACP")
        return self.fallback.submit_async(req)

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        if self.fallback is None:
            raise llm.LlmInfrastructureError("there is no batch over ACP")
        return self.fallback.poll_async(job_id)
