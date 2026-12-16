"""Unit tests for Keel Core Streamable HTTP MCP tool client (`mcp_client.py`) against a real local HTTP server."""

from __future__ import annotations

import base64
import http.server
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent import artifacts, engine, llm, mcp_client, worker
from strataagent.tools import ToolContext, ToolGroup

# Valid 1x1 white PNG
TINY_PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4//8/AAX+Av4N70a4AAAAAElFTkSuQmCC"


class _FakeLlm(llm.LlmClient):
    def __init__(self, responses: list[llm.LlmResponse]) -> None:
        self._responses = list(responses)

    def complete(self, request: llm.LlmRequest) -> llm.LlmResponse:
        return self._responses.pop(0)


def _start_mcp_server() -> tuple[http.server.ThreadingHTTPServer, str, list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []
    initialized_notified = {"ok": False}

    class _Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(length).decode("utf-8"))
            seen.append({"headers": dict(self.headers), "body": req})
            method = req.get("method")
            req_id = req.get("id")
            params = req.get("params") or {}

            if method == "initialize":
                self._send_json(
                    {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": mcp_client.MCP_PROTOCOL_VERSION}},
                    session_id="sess-42",
                )
            elif method == "notifications/initialized":
                initialized_notified["ok"] = True
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif method == "tools/list":
                if not initialized_notified["ok"]:
                    self._send_json(
                        {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32002, "message": "not initialized"}}
                    )
                    return
                if not params.get("cursor"):
                    self._send_json(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "tools": [
                                    {
                                        "name": "vectorise_region",
                                        "description": "Vectorise a region with a specialist model.",
                                        "inputSchema": {
                                            "type": "object",
                                            "properties": {"mode": {"type": "string"}},
                                            "required": ["mode"],
                                        },
                                        "annotations": {"readOnlyHint": True},
                                    }
                                ],
                                "nextCursor": "page2",
                            },
                        }
                    )
                else:
                    self._send_json(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "tools": [
                                    {
                                        "name": "sse_echo",
                                        "description": "",
                                        "inputSchema": {"type": "object", "properties": {}},
                                    }
                                ]
                            },
                        }
                    )
            elif method == "tools/call":
                name = params.get("name")
                args = params.get("arguments") or {}
                if name == "sse_echo":
                    note = json.dumps({"jsonrpc": "2.0", "method": "notifications/progress", "params": {"p": 1}})
                    payload = json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {"content": [{"type": "text", "text": "from-sse"}], "isError": False},
                        }
                    )
                    raw = f"event: message\ndata: {note}\n\nevent: message\ndata: {payload}\n\n".encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    self.wfile.flush()
                    return

                mode = args.get("mode")
                if mode == "ok":
                    self._send_json(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "content": [
                                    {"type": "text", "text": "<svg/>"},
                                    {"type": "image", "mimeType": "image/png", "data": TINY_PNG_B64},
                                ],
                                "isError": False,
                            },
                        }
                    )
                elif mode == "tool_err":
                    self._send_json(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "content": [{"type": "text", "text": "Unsupported region size."}],
                                "isError": True,
                            },
                        }
                    )
                elif mode == "rpc_err":
                    self._send_json({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": "GPU busy"}})
                else:
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b"internal boom")
            else:
                self._send_json({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "not found"}})

        def _send_json(self, obj: dict[str, Any], *, session_id: str | None = None) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            if session_id:
                self.send_header("Mcp-Session-Id", session_id)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/mcp", seen


def test_mcp_client_discovers_calls_images_sse_errors_and_worker_integration(db_session: Session, tmp_path: Path):
    srv, url, seen = _start_mcp_server()
    try:
        specs = mcp_client.load_mcp_tools(url, name_prefix="models_")
        assert [s.name for s in specs] == ["models_vectorise_region", "models_sse_echo"]
        assert specs[0].read_only is True
        assert specs[1].read_only is False

        # The client asks `server/discover` first; this fake server does not speak it, so it falls back to
        # `initialize`. Find the request after `initialize` by its method, not by index, so an added discover does not
        # move the check onto the wrong request.
        assert seen[0]["body"]["method"] == "server/discover"
        init_at = next(i for i, r in enumerate(seen) if r["body"].get("method") == "initialize")
        assert seen[init_at + 1]["headers"].get("Mcp-Session-Id") == "sess-42"

        group = ToolGroup(specs)
        run = engine.create_run(db_session, engine.RunSpec(initial_user_message="test mcp"))
        ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)

        # Text + base64 image content stored as artifact & attached via image_refs with <artifact> stub.
        r_ok = group.execute(ctx, "models_vectorise_region", {"mode": "ok"})
        assert not r_ok.is_error
        assert "<svg/>" in r_ok.text
        assert '<artifact id="artifact://' in r_ok.text
        assert len(r_ok.image_refs) == 1
        assert len(r_ok.artifacts) == 1
        assert base64.b64decode(TINY_PNG_B64)

        # Progressive-disclosure deferred MCP surface (`SearchMcpTools` + `CallMcpTool`).
        def_group = ToolGroup(mcp_client.make_deferred_mcp_tools(url))
        r_list = def_group.execute(ctx, "SearchMcpTools", {})
        assert not r_list.is_error
        assert "vectorise_region" in r_list.text
        assert "sse_echo" in r_list.text

        r_schema = def_group.execute(ctx, "SearchMcpTools", {"name": "vectorise_region"})
        assert not r_schema.is_error
        assert "inputSchema:" in r_schema.text

        r_miss = def_group.execute(ctx, "SearchMcpTools", {"name": "missing"})
        assert r_miss.is_error
        assert "Available tools:" in r_miss.text

        r_nomatch = def_group.execute(ctx, "SearchMcpTools", {"query": "zzz_no_match"})
        assert not r_nomatch.is_error
        assert "No MCP tools matched" in r_nomatch.text

        r_dcall = def_group.execute(ctx, "CallMcpTool", {"name": "sse_echo", "arguments": {}})
        assert not r_dcall.is_error
        assert r_dcall.text == "from-sse"

        r_dbad = def_group.execute(ctx, "CallMcpTool", {"name": "missing"})
        assert r_dbad.is_error
        assert "Available tools:" in r_dbad.text

        assert len(mcp_client._cap_description("A" * 5000)) == mcp_client.MAX_MCP_DESCRIPTION_CHARS

        # SSE response body parsing.
        r_sse = group.execute(ctx, "models_sse_echo", {})
        assert not r_sse.is_error
        assert r_sse.text == "from-sse"

        # MCP tool-execution error (`isError: true`).
        r_terr = group.execute(ctx, "models_vectorise_region", {"mode": "tool_err"})
        assert r_terr.is_error
        assert "Unsupported region size" in r_terr.text

        # JSON-RPC error and HTTP 500 become actionable tool errors rather than crashing the run.
        r_rpc = group.execute(ctx, "models_vectorise_region", {"mode": "rpc_err"})
        assert r_rpc.is_error
        assert "GPU busy" in r_rpc.text

        r_http = group.execute(ctx, "models_vectorise_region", {"mode": "http_500"})
        assert r_http.is_error
        assert "MCP HTTP 500" in r_http.text

        # End-to-end RunSpec(mcp_servers=[url]) through worker.step_one.
        mcp_run = engine.create_run(
            db_session,
            engine.RunSpec(
                template_name="mcp_demo",
                initial_user_message="Call vectorise_region",
                priority="high",
                mcp_servers=[url],
            ),
        )
        fake = _FakeLlm(
            [
                llm.LlmResponse(
                    tool_calls=[llm.LlmToolCall(id="m1", name="vectorise_region", arguments={"mode": "ok"})]
                ),
                llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(
                            id="m2",
                            name="Complete",
                            arguments={"status": "done", "summary": "Vectorised via remote MCP tool."},
                        )
                    ]
                ),
            ]
        )
        summary = worker.step_one(db_session, mcp_run.id, llm_client=fake, artifact_root=tmp_path)
        assert summary.status == "done"
        assert summary.outcome is not None
        assert summary.outcome["summary"] == "Vectorised via remote MCP tool."

        # Multiple MCP servers advertising the same tool names are deterministically namespaced without colliding.
        multi_run = engine.create_run(
            db_session,
            engine.RunSpec(template_name="mcp_multi", initial_user_message="go", mcp_servers=[url, url]),
        )
        multi_group = worker.default_tools_for_run(multi_run, tmp_path)
        multi_names = {s["function"]["name"] for s in multi_group.advertised_schemas()}
        assert "vectorise_region" in multi_names
        assert "mcp2_vectorise_region" in multi_names

        # An unreachable/invalid MCP server fails only the affected run during worker.tick(); healthy queued runs proceed.
        bad_run = engine.create_run(
            db_session,
            engine.RunSpec(
                template_name="mcp_bad",
                initial_user_message="fail discovery",
                priority="high",
                mcp_servers=["file:///not-allowed"],
            ),
        )
        good_run = engine.create_run(
            db_session,
            engine.RunSpec(template_name="mcp_good", initial_user_message="ok", priority="high", mcp_servers=[url]),
        )
        tick_llm = _FakeLlm(
            [
                llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(id="g1", name="Complete", arguments={"status": "done", "summary": "healthy"})
                    ]
                )
            ]
        )
        # Close earlier test runs cleanly so tick only sees bad_run and good_run.
        engine.fail_run(db_session, run.id, "done with setup")
        engine.fail_run(db_session, multi_run.id, "done with setup")
        summaries = worker.tick(db_session, llm_client=tick_llm, artifact_root=tmp_path)
        by_id = {s.id: s for s in summaries}
        assert by_id[bad_run.id].status == "failed"
        assert by_id[good_run.id].status == "done"
    finally:
        srv.shutdown()
        srv.server_close()

    # Non-HTTP scheme and connection failure (against the now-closed server port) raise McpError during discovery.
    with pytest.raises(mcp_client.McpError, match="http:// or https://"):
        mcp_client.load_mcp_tools("file:///etc/passwd")
    with pytest.raises(mcp_client.McpError, match=r"transport error|connection error"):
        mcp_client.load_mcp_tools(url, timeout=1.0)

    res_rl = mcp_client._mcp_result_to_tool_result(
        ctx,
        {
            "content": [
                {"type": "resource_link", "uri": "artifact://abc", "name": "out.svg", "mimeType": "image/svg+xml"},
                {"type": "image", "mimeType": "image/png", "data": "!!!not-base64!!!"},
                {"type": "custom", "value": 1},
            ]
        },
    )
    assert '<artifact id="artifact://abc"' in res_rl.text
    assert "invalid base64" in res_rl.text
    assert '"value": 1' in res_rl.text

    # Audio is kept for the transcript to play, and the model is told so rather than given the bytes.
    res_au = mcp_client._mcp_result_to_tool_result(
        ctx,
        {
            "content": [
                {"type": "audio", "mimeType": "audio/wav", "data": base64.b64encode(b"RIFFxxxx").decode()},
                {"type": "audio", "data": "!!!not-base64!!!"},
            ]
        },
    )
    assert len(res_au.audio_refs) == 1
    assert not res_au.image_refs
    assert 'kind="audio"' in res_au.text
    assert "invalid base64 audio" in res_au.text
    assert artifacts.read_bytes(db_session, res_au.audio_refs[0], root=tmp_path)[0].media_type == "audio/wav"

    res_sc = mcp_client._mcp_result_to_tool_result(ctx, {"structuredContent": {"nodes": 12}})
    assert '"nodes": 12' in res_sc.text

    # worker.step_one preserves already-terminal runs and isolates McpError on queued runs.
    done_again = worker.step_one(db_session, mcp_run.id, llm_client=fake, artifact_root=tmp_path)
    assert done_again.status == "done"
    bad_step = engine.create_run(
        db_session,
        engine.RunSpec(template_name="bad_step", initial_user_message="go", mcp_servers=["file:///nope"]),
    )
    step_failed = worker.step_one(db_session, bad_step.id, llm_client=fake, artifact_root=tmp_path)
    assert step_failed.status == "failed"
    assert engine.fail_run(db_session, mcp_run.id, "ignored").status == "done"


@pytest.mark.parametrize("terminal", ["completed", "lost", "expired", "failed", "transient"])
def test_mcp_client_auto_uses_2026_tasks_for_slow_tools(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, terminal: str
):
    """Tools advertising execution.taskSupport='optional' on a 2026-07-28 Tasks server auto-run via MCP Tasks."""
    polls: dict[str, int] = {}
    task_outcome = "completed"
    methods_seen: list[str] = []

    class _TasksHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(length).decode("utf-8"))
            method = str(req.get("method") or "")
            methods_seen.append(method)
            req_id = req.get("id")
            params = req.get("params") or {}

            if method == "initialize":
                self._send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "resultType": "complete",
                            "protocolVersion": "2026-07-28",
                            "capabilities": {
                                "tools": {},
                                "extensions": {"io.modelcontextprotocol/tasks": {}},
                            },
                        },
                    }
                )
            elif method == "notifications/initialized":
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif method == "tools/list":
                self._send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "resultType": "complete",
                            "tools": [
                                {
                                    "name": "slow_vectorise",
                                    "description": "Slow GPU vectorisation job.",
                                    "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}},
                                    "execution": {"taskSupport": "optional"},
                                }
                            ],
                        },
                    }
                )
            elif method == "tools/call":
                assert "_meta" in params
                assert "io.modelcontextprotocol/tasks" in params["_meta"]
                polls["t-1"] = 0
                self._send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "resultType": "task",
                            "taskId": "t-1",
                            "status": "working",
                            "pollInterval": 10,
                            "ttl": 30000,
                        },
                    }
                )
            elif method == "tasks/get":
                tid = str(params.get("taskId") or "")
                assert tid == "t-1"
                polls[tid] = polls.get(tid, 0) + 1
                if task_outcome == "transient" and polls[tid] == 1:
                    self.send_error(503)
                elif task_outcome == "lost":
                    self._send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Unknown task"}})
                elif task_outcome == "failed":
                    self._send(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "resultType": "complete",
                                "taskId": tid,
                                "status": "failed",
                                "statusMessage": "Job failed",
                            },
                        }
                    )
                elif polls[tid] < 2:
                    self._send(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "resultType": "complete",
                                "taskId": tid,
                                "status": "working",
                                "pollInterval": 10,
                            },
                        }
                    )
                else:
                    self._send(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "resultType": "complete",
                                "taskId": tid,
                                "status": "completed",
                                "result": {
                                    "content": [
                                        {"type": "text", "text": '<vectorise paths="42"/>'},
                                        {"type": "image", "mimeType": "image/png", "data": TINY_PNG_B64},
                                    ],
                                    "isError": False,
                                },
                            },
                        }
                    )
            else:
                self._send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "unknown"}})

        def _send(self, obj: dict[str, Any]) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _TasksHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/mcp"
    try:
        run = engine.create_run(db_session, engine.RunSpec(template_name="tasks_test", initial_user_message="go"))
        ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)

        specs = mcp_client.load_mcp_tools(url, task_max_wait_s=5.0)
        group = ToolGroup(specs)
        res = group.execute(ctx, "slow_vectorise", {"path": "/tmp/plate.png"})
        assert not res.is_error
        assert '<vectorise paths="42"/>' in res.text
        assert len(res.image_refs) == 1
        assert "tasks/get" in methods_seen

        # Deferred surface (CallMcpTool) also executes via MCP Tasks automatically.
        def_group = ToolGroup(mcp_client.make_deferred_mcp_tools(url, task_max_wait_s=5.0))
        res2 = def_group.execute(ctx, "CallMcpTool", {"name": "slow_vectorise", "arguments": {"path": "/tmp/a.png"}})
        assert not res2.is_error
        assert '<vectorise paths="42"/>' in res2.text

        # Auto-deferral via RunSpec.mcp_defer_threshold (1 tool <= 8 stays eager; threshold=0 defers to Search/Call).
        eager_run = engine.create_run(
            db_session,
            engine.RunSpec(
                template_name="eager_mcp", initial_user_message="go", mcp_servers=[url], mcp_defer_threshold=8
            ),
        )
        eager_names = {
            s["function"]["name"] for s in worker.default_tools_for_run(eager_run, tmp_path).advertised_schemas()
        }
        assert "slow_vectorise" in eager_names
        assert "SearchMcpTools" not in eager_names

        before_list_calls = methods_seen.count("tools/list")
        deferred_run = engine.create_run(
            db_session,
            engine.RunSpec(
                template_name="defer_mcp", initial_user_message="go", mcp_servers=[url], mcp_defer_threshold=0
            ),
        )
        defer_names = {
            s["function"]["name"] for s in worker.default_tools_for_run(deferred_run, tmp_path).advertised_schemas()
        }
        assert "SearchMcpTools" in defer_names
        assert "CallMcpTool" in defer_names
        assert "slow_vectorise" not in defer_names
        # Single tools/list round-trip (no double discovery).
        assert methods_seen.count("tools/list") == before_list_calls + 1

        # An eager binding (what a stage builds for `publish`) keeps every tool a schema even at threshold 0.
        eager_bound = engine.create_run(
            db_session,
            engine.RunSpec(
                template_name="eager_bound",
                initial_user_message="go",
                mcp_servers=[url],
                mcp_defer_threshold=0,
                mcp_tools="eager",
            ),
        )
        bound_names = {
            s["function"]["name"] for s in worker.default_tools_for_run(eager_bound, tmp_path).advertised_schemas()
        }
        assert "slow_vectorise" in bound_names
        assert "SearchMcpTools" not in bound_names
        # Queued runs are driven by the restart pass below, so close this one here like the other direct checks.
        engine.fail_run(db_session, eager_bound.id, "Eager binding check finished")

        # Restart with a new session and MCP client while a model turn is parked.
        use_deferred = terminal in ("lost", "expired")
        first_run = deferred_run if use_deferred else eager_run
        engine.fail_run(db_session, run.id, "Direct adapter check finished")
        engine.fail_run(db_session, (eager_run if use_deferred else deferred_run).id, "Discovery check finished")
        tool = "CallMcpTool" if use_deferred else "slow_vectorise"
        call_args: dict[str, Any] = {"path": "plate.png"}
        if use_deferred:
            call_args = {"name": "slow_vectorise", "arguments": call_args}
        clock = SimpleNamespace(now=1000.0)
        fake_time = SimpleNamespace(time=lambda: clock.now)
        monkeypatch.setattr(engine, "time", fake_time)
        monkeypatch.setattr(worker, "time", fake_time)
        monkeypatch.setattr(mcp_client, "time", fake_time)
        fake = _FakeLlm(
            [
                llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(id="slow", name=tool, arguments=call_args),
                        llm.LlmToolCall(id="tail", name="invalid_tail", arguments={}),
                    ]
                )
            ]
        )
        submissions = methods_seen.count("tools/call")
        before_polls = methods_seen.count("tasks/get")
        parked = worker.step_one(db_session, first_run.id, llm_client=fake, artifact_root=tmp_path)
        assert parked.status == "waiting_tool"
        assert methods_seen.count("tasks/get") == before_polls
        task_outcome = terminal
        db_session.commit()
        with Session(db_session.get_bind()) as restarted:
            assert worker.tick(restarted, llm_client=fake, artifact_root=tmp_path) == []
            for seconds in [31] if terminal == "expired" else [1, 1] if terminal in ("completed", "transient") else [1]:
                clock.now += seconds
                polled = worker.tick(restarted, llm_client=fake, artifact_root=tmp_path)
                assert polled[0].status == "waiting_tool"  # The unstarted suffix still has to run.
            events = engine.list_events(restarted, first_run.id)
            assert [e.payload["task_id"] for e in events if e.kind == "mcp_task_started"] == ["t-1"]
            (result,) = [e.payload for e in events if e.kind == "tool_result"]
            assert result["id"] == "slow"
            if terminal in ("lost", "expired"):
                assert result["outcome"] == "unknown"
                assert result["is_error"] is False
                assert "do not call the tool again" in result["text"]
            elif terminal == "failed":
                assert result["is_error"] is True
                assert "Job failed" in result["text"]
            else:
                assert '<vectorise paths="42"/>' in result["text"]
                assert len(result["image_refs"]) == 1
            assert methods_seen.count("tools/call") == submissions + 1
            after_polls = methods_seen.count("tasks/get") - before_polls
            assert after_polls == {"completed": 2, "transient": 2, "expired": 0, "failed": 1, "lost": 1}[terminal]
            # Resume the rest of the original turn before issuing another model request.
            final = worker.step_one(
                restarted,
                first_run.id,
                llm_client=_FakeLlm(
                    [
                        llm.LlmResponse(
                            tool_calls=[
                                llm.LlmToolCall(
                                    id="finish",
                                    name="Complete",
                                    arguments={"status": "done", "summary": "Recorded available results"},
                                )
                            ]
                        )
                    ]
                ),
                artifact_root=tmp_path,
            )
            assert final.status == "done"
            assert bool((final.outcome or {}).get("unknown_tasks")) == (terminal in ("lost", "expired"))
            events = engine.list_events(restarted, first_run.id)
            assert [e.payload["id"] for e in events if e.kind == "tool_call"] == ["slow", "tail", "finish"]
            assert methods_seen.count("tools/call") == submissions + 1

        # Two deferred servers get paired prefixed names in both tool descriptions and search instructions.
        two_defer = engine.create_run(
            db_session,
            engine.RunSpec(
                template_name="two_defer",
                initial_user_message="go",
                mcp_servers=[url, url],
                mcp_defer_threshold=0,
            ),
        )
        two_group = worker.default_tools_for_run(two_defer, tmp_path)
        two_names = {s["function"]["name"] for s in two_group.advertised_schemas()}
        assert {"SearchMcpTools", "CallMcpTool", "mcp2_SearchMcpTools", "mcp2_CallMcpTool"} <= two_names
        r_s2 = two_group.execute(ctx, "mcp2_SearchMcpTools", {})
        assert "mcp2_SearchMcpTools(name=" in r_s2.text
        assert "mcp2_CallMcpTool(name, arguments)" in r_s2.text
        r_s2_none = two_group.execute(ctx, "mcp2_SearchMcpTools", {"query": "zzz_no_match"})
        assert "mcp2_SearchMcpTools()" in r_s2_none.text
    finally:
        srv.shutdown()
        srv.server_close()

    # Deferred CallMcpTool preserves per-tool readOnlyHint for unread tracking on failed reads.
    srv2, url2, _seen2 = _start_mcp_server()
    try:
        ro_run = engine.create_run(
            db_session,
            engine.RunSpec(
                template_name="defer_ro",
                initial_user_message="read",
                mcp_servers=[url2],
                mcp_defer_threshold=0,
            ),
        )
        ro_llm = _FakeLlm(
            [
                llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(
                            id="d1",
                            name="CallMcpTool",
                            arguments={"name": "vectorise_region", "arguments": {"mode": "tool_err"}},
                        )
                    ]
                ),
                llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(
                            id="d2", name="Complete", arguments={"status": "done", "summary": "handled read err"}
                        )
                    ]
                ),
            ]
        )
        ro_sum = worker.step_one(db_session, ro_run.id, llm_client=ro_llm, artifact_root=tmp_path)
        assert ro_sum.status == "done"
        assert ro_sum.outcome is not None
        assert ro_sum.outcome["digest"]["unread_count"] == 1
        assert len(ro_sum.outcome["unread"]) == 1
    finally:
        srv2.shutdown()
        srv2.server_close()
