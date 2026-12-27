"""A stand-in for `opencode acp`: a real process speaking ACP on stdio and MCP over HTTP, scripted by the prompt.

It calls every tool named in `FAKE_ACP_STEPS` (JSON: a list of steps, each a list of [tool, arguments]), then says what it got back.
Each finished step is appended to `FAKE_ACP_USAGE`, which stands for the usage OpenCode's server reports."""

import json
import os
import sys
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

# As OpenCode it reads its configuration from the environment; as Antigravity from its workspace and `session/new`.
config = json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT", "null"))
url = config["mcp"]["servers"]["keel"]["url"] if config else ""
system = config["agents"]["keel"]["system"] if config else ""
totals = 0


def send(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
    sys.stdout.flush()


def mcp(method: str, params: dict[str, Any]) -> dict[str, Any]:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = urllib.request.Request(url, body, {"content-type": "application/json"})  # noqa: S310 - loopback
    with urllib.request.urlopen(request) as response:  # noqa: S310 - loopback
        return json.load(response)["result"]


def step(tokens: int, finish: str) -> None:
    global totals
    if not config:  # Antigravity reports running totals as it goes
        totals += tokens
        meta = {
            "antigravity": {
                "turnUsage": {"inputTokens": totals, "outputTokens": 1, "thoughtTokens": 1, "cachedWriteTokens": 0}
            }
        }
        send({"method": "session/update", "params": {"update": {"sessionUpdate": "usage_update", "_meta": meta}}})
        return
    with open(os.environ["FAKE_ACP_USAGE"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"input": tokens, "output": 1, "finish": finish}) + "\n")


def log_response(index: int, calls: list[Any]) -> None:
    folder = Path.home() / ".gemini/antigravity-cli/brain" / f"ses_{os.getpid()}" / ".system_generated/logs"
    folder.mkdir(parents=True, exist_ok=True)
    tool_calls = [{"name": "read_file", "args": {"Path": "lookup.json"}}] + [
        {"name": "call_mcp_tool", "args": {"ServerName": "keel", "ToolName": name, "Arguments": args}}
        for name, args in calls
    ]
    with (folder / "transcript_full.jsonl").open("a", encoding="utf-8") as f:
        if os.environ["FAKE_AGY_SERIAL"] == "garbled":
            f.write('{"type": "PLANNER_RESPONSE", "tool_calls": 1}\n')
        else:
            f.write(json.dumps({"step_index": index, "type": "PLANNER_RESPONSE", "tool_calls": tool_calls}) + "\n")


def run(number: int, content: list[dict[str, Any]]) -> None:
    with open(os.environ["FAKE_ACP_PROMPTS"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"content": content, "system": system}) + "\n")
    if error := os.environ.get("FAKE_ACP_ERROR"):
        send({"id": number, "error": {"code": -32603, "message": error}})
        return
    if os.environ.get("FAKE_ACP_SILENT"):
        return
    if ran := os.environ.get("FAKE_ACP_RAN"):
        update = {"sessionUpdate": "tool_call_update", "status": "completed", "name": ran}
        send({"method": "session/update", "params": {"update": update}})
        return
    mcp("initialize", {"protocolVersion": "2026-01-01"})
    names = [t["name"] for t in mcp("tools/list", {})["tools"]]
    said = [f"tools={','.join(names)}"]
    for i, calls in enumerate(json.loads(os.environ.get("FAKE_ACP_STEPS", "[]"))):
        serial = os.environ.get("FAKE_AGY_SERIAL")  # as Antigravity: one response's calls, logged, then sent one by one
        if serial and serial != "unlogged":
            log_response(i, calls)
        with ThreadPoolExecutor(1 if serial else 8) as pool:
            results = list(pool.map(lambda c: mcp("tools/call", {"name": c[0], "arguments": c[1]}), calls))
        said += [block.get("text", "image") for r in results for block in r["content"]]
        step(100 * (i + 1), "tool-calls")
        if not config:
            step(30, "tool-calls")  # a step of its own the engine never sees, such as reading a tool's schema
    step(7, "stop")
    send(
        {
            "method": "session/update",
            "params": {"update": {"sessionUpdate": "agent_message_chunk", "content": {"text": " ".join(said)}}},
        }
    )
    send({"id": number, "result": {"stopReason": "end_turn"}})


for line in sys.stdin:
    message = json.loads(line)
    method, number = message.get("method"), message.get("id")
    if method == "initialize":
        send({"id": number, "result": {"protocolVersion": 1}})
    elif method == "session/new":
        if not config:
            url = message["params"]["mcpServers"][0]["url"]
            with open("AGENTS.md", encoding="utf-8") as f:
                system = f.read()
        send(
            {
                "id": number,
                "result": {"sessionId": f"ses_{os.getpid()}", "configOptions": [{"id": "model"}, {"id": "effort"}]},
            }
        )
    elif method == "session/prompt":
        threading.Thread(target=run, args=(number, message["params"]["prompt"]), daemon=True).start()
    elif method == "session/set_config_option":
        send({"id": number, "result": {"configOptions": [{"id": "model"}, {"id": "effort"}]}})
    elif method and number is not None:
        send({"id": number, "result": {}})
