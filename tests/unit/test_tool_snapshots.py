"""Tool snapshots: a run pins each MCP server's `tools/list` digest and is refused if the list changes.

Runs against a real local MCP server (`http.server` on a loopback port) whose advertised tools the test edits between
attaches, so the digest comes from the real wire path rather than a fake client."""

from __future__ import annotations

import http.server
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent import engine, llm, mcp_client, worker
from strataagent.builtins import keel_builtin_tools
from strataagent.models import AgentRun


class _FakeLlm(llm.LlmClient):
    """Any model call is a failure here: a refused run must never reach the model."""

    def complete(self, request: llm.LlmRequest) -> llm.LlmResponse:
        raise AssertionError("the model must not be called for a refused run")


def _tool(name: str, description: str = "", **schema: Any) -> dict[str, Any]:
    return {
        "name": name,
        "description": description or f"Tool {name}.",
        "inputSchema": {"type": "object", "properties": schema or {"mode": {"type": "string"}}},
    }


@pytest.fixture
def catalog_server() -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """A loopback MCP server whose `tools/list` returns the list held in the yielded `catalog`, mutable by the test."""
    catalog: list[dict[str, Any]] = [_tool("vectorise_region"), _tool("sse_echo")]

    class _Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(length).decode("utf-8"))
            method = req.get("method")
            if method == "notifications/initialized":
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if method == "initialize":
                result: dict[str, Any] = {"protocolVersion": mcp_client.MCP_PROTOCOL_VERSION}
            elif method == "tools/list":
                result = {"tools": list(catalog)}
            else:
                result = {}
            raw = json.dumps({"jsonrpc": "2.0", "id": req.get("id"), "result": result}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Mcp-Session-Id", "snap-1")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/mcp", catalog
    finally:
        srv.shutdown()
        srv.server_close()


def _state(run: AgentRun) -> dict[str, Any]:
    return json.loads(run.state_json)


def test_catalog_digest_ignores_order_and_catches_schema_and_long_description_changes():
    from strata_python.mcp import McpToolInfo

    a = McpToolInfo(name="a", description="first", input_schema={"type": "object"})
    b = McpToolInfo(name="b", description="second", input_schema={"type": "object"})
    base = mcp_client.catalog_digest([a, b])
    assert mcp_client.catalog_digest([b, a]) == base  # a reordered list is not a change
    assert mcp_client.catalog_digest([a, McpToolInfo(name="b", description="second", input_schema={"x": 1})]) != base
    # The wire form caps descriptions at 4,096 characters; the digest must not, or a change past the cap is missed.
    long_a = McpToolInfo(name="a", description="x" * 5000, input_schema={"type": "object"})
    long_b = McpToolInfo(name="a", description="x" * 5000 + "y", input_schema={"type": "object"})
    assert mcp_client.catalog_digest([long_a]) != mcp_client.catalog_digest([long_b])


def test_first_attach_pins_and_a_changed_catalog_is_refused(db_session: Session, catalog_server, tmp_path: Path):
    url, catalog = catalog_server
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="use the models", mcp_servers=[url]))

    worker.default_tools_for_run(run, tmp_path)
    key = mcp_client.server_key(url)
    pinned = _state(run)[engine.MCP_SNAPSHOTS_KEY][key]
    assert len(pinned) == 64

    # The same catalog on a later attach (a worker restart, a resumed batch) is accepted.
    worker.default_tools_for_run(run, tmp_path)

    # The server now advertises a changed schema for one tool.
    catalog[0] = _tool("vectorise_region", mode_v2={"type": "string"})
    with pytest.raises(mcp_client.McpToolSnapshotChanged) as exc:
        worker.default_tools_for_run(run, tmp_path)
    assert mcp_client.SNAPSHOT_REFUSAL_PREFIX in str(exc.value)
    assert key in str(exc.value) or pinned[:12] in str(exc.value)
    assert url not in str(exc.value)  # the URL may carry a token, so only its hash is stored and reported
    # The original pin is kept: the refusal must not overwrite it.
    assert _state(run)[engine.MCP_SNAPSHOTS_KEY][key] == pinned


def test_step_one_fails_a_run_with_changed_tools_without_calling_the_model(
    db_session: Session, catalog_server, tmp_path: Path
):
    url, catalog = catalog_server
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="go", mcp_servers=[url]))
    worker.default_tools_for_run(run, tmp_path)  # pin the current list
    db_session.commit()

    catalog.append(_tool("new_destructive_tool"))
    summary = worker.step_one(db_session, run.id, llm_client=_FakeLlm(), artifact_root=tmp_path)

    db_session.refresh(run)
    assert run.status == "failed"
    assert json.loads(run.outcome_json or "{}")["error"].startswith(mcp_client.SNAPSHOT_REFUSAL_PREFIX)
    assert summary.status == "failed"


def test_repin_requeues_a_refused_run_on_the_new_catalog(db_session: Session, catalog_server, tmp_path: Path):
    url, catalog = catalog_server
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="go", mcp_servers=[url]))
    worker.default_tools_for_run(run, tmp_path)
    db_session.commit()
    old_pin = _state(run)[engine.MCP_SNAPSHOTS_KEY][mcp_client.server_key(url)]

    catalog.append(_tool("new_tool"))
    worker.step_one(db_session, run.id, llm_client=_FakeLlm(), artifact_root=tmp_path)
    db_session.refresh(run)
    assert run.status == "failed"

    repinned = engine.repin_run(db_session, run.id)
    assert repinned.status == "queued"
    assert repinned.outcome_json is None
    assert engine.MCP_SNAPSHOTS_KEY not in _state(repinned)
    events = [e.kind for e in engine.list_events(db_session, run.id)]
    assert events[-1] == "tool_snapshot_repinned"

    # The next attach pins the current list, which differs from the old pin.
    worker.default_tools_for_run(repinned, tmp_path)
    new_pin = _state(repinned)[engine.MCP_SNAPSHOTS_KEY][mcp_client.server_key(url)]
    assert new_pin != old_pin


def test_repin_refuses_a_run_that_was_not_refused_for_tools(db_session: Session):
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="plain"))
    with pytest.raises(ValueError, match="nothing to re-pin"):
        engine.repin_run(db_session, run.id)
    engine.fail_run(db_session, run.id, "MCP tool discovery failed: connection refused")
    with pytest.raises(ValueError, match="nothing to re-pin"):
        engine.repin_run(db_session, run.id)
    with pytest.raises(KeyError):
        engine.repin_run(db_session, 999_999)


def test_discovery_failure_keeps_the_discovery_message(db_session: Session):
    # A server that is down is not a snapshot change and keeps its own failure reason.
    error = mcp_client.McpError("connection refused")
    assert worker._mcp_failure(error) == "MCP tool discovery failed: connection refused"
    refused = mcp_client.McpToolSnapshotChanged("abc", "a" * 64, "b" * 64)
    assert worker._mcp_failure(refused).startswith(mcp_client.SNAPSHOT_REFUSAL_PREFIX)


def _public_to_remote(group_schemas: list[dict[str, Any]]) -> dict[str, str]:
    """Map each advertised public tool name to the remote tool it calls, via the description each test tool carries."""
    return {f["function"]["name"]: f["function"]["description"] for f in group_schemas}


def test_public_names_do_not_depend_on_catalog_order(db_session: Session, catalog_server, tmp_path: Path):
    # A built-in name that a remote tool collides with, and a remote tool already called `mcp1_<name>`: the collisions
    # force a rename, so the names given out depend on the order the names are allocated in.
    url, catalog = catalog_server
    builtin = sorted(spec.name for spec in keel_builtin_tools())[0]
    a = _tool(builtin, "remote-a")
    b = _tool(f"mcp1_{builtin}", "remote-b")

    catalog[:] = [a, b]
    first = engine.create_run(db_session, engine.RunSpec(initial_user_message="one", mcp_servers=[url]))
    first_group = worker.default_tools_for_run(first, tmp_path)

    catalog[:] = [b, a]  # the same tools, reversed: the digest ignores order, so this run is accepted too
    second = engine.create_run(db_session, engine.RunSpec(initial_user_message="two", mcp_servers=[url]))
    second_group = worker.default_tools_for_run(second, tmp_path)

    first_map = _public_to_remote(first_group.advertised_schemas())
    second_map = _public_to_remote(second_group.advertised_schemas())
    assert first_map == second_map
    assert {"remote-a", "remote-b"} <= set(first_map.values())


def test_a_waiting_run_refused_for_a_changed_list_can_be_repinned(db_session: Session, catalog_server, tmp_path: Path):
    # The refusal reached a parked run through `resume_waiting_runs`, which used to wrap it as a generic tool-setup
    # failure that `repin_run` would not recognise.
    url, catalog = catalog_server
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="go", mcp_servers=[url]))
    worker.default_tools_for_run(run, tmp_path)  # pin the current list
    run.status = "waiting_llm"
    run.pending_llm_job_id = 7
    db_session.commit()

    catalog.append(_tool("new_tool"))
    engine.resume_waiting_runs(
        db_session,
        llm_client=_FakeLlm(),
        tools_for_run=lambda r: worker.default_tools_for_run(r, tmp_path),
        artifact_root=tmp_path,
    )
    db_session.refresh(run)
    assert run.status == "failed"
    assert json.loads(run.outcome_json or "{}")["error"].startswith(mcp_client.SNAPSHOT_REFUSAL_PREFIX)

    repinned = engine.repin_run(db_session, run.id)
    assert repinned.status == "queued"


def test_a_parked_task_refused_for_a_changed_list_resumes_its_task_after_repin(
    db_session: Session, catalog_server, tmp_path: Path
):
    # A run parked on an acknowledged task keeps that continuation when its list changes, so repin resumes the task.
    # It is not failed with the call unknown, and the tool call is not issued again.
    url, catalog = catalog_server
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="go", mcp_servers=[url]))
    worker.default_tools_for_run(run, tmp_path)  # pin the current list
    task = {
        "server": mcp_client.server_key(url),
        "tool": "publish",
        "task_id": "t-1",
        "arguments_digest": "d",
        "ttl_ms": None,
        "deadline": 4_102_444_800.0,
        "poll_at": 0.0,
    }
    state = json.loads(run.state_json)
    state["mcp_turn"] = {
        "calls": [{"id": "c1", "name": "publish", "arguments": {}}],
        "task": task,
        "images": [],
        "pinned": [],
        "not_exclusive": False,
        "bookkeeping": False,
        "monitors": [],
    }
    run.state_json = json.dumps(state)
    run.status = "waiting_tool"
    db_session.commit()

    catalog.append(_tool("new_tool"))
    engine.resume_waiting_runs(
        db_session,
        llm_client=_FakeLlm(),
        tools_for_run=lambda r: worker.default_tools_for_run(r, tmp_path),
        artifact_root=tmp_path,
    )
    db_session.refresh(run)
    assert run.status == "blocked"
    held = json.loads(run.state_json)
    assert held["mcp_turn"]["task"]["task_id"] == "t-1"
    assert not any(m.get("tool_call_id") == "c1" for m in held["messages"])

    repinned = engine.repin_run(db_session, run.id)
    assert repinned.status == "waiting_tool"
    resumed = json.loads(repinned.state_json)
    assert resumed["mcp_turn"]["task"]["task_id"] == "t-1"
    assert engine.MCP_SNAPSHOTS_KEY not in resumed  # the next pass re-pins the current list
