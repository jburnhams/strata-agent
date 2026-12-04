"""An MCP tool that asks for input is cancelled, never waited on or reissued, in an unattended run.

The cancellation itself is strata-python's (`McpHttpClient.call_tool`, with no responder configured). These tests
pin what Keel's model sees: an error whose text says the call may have done part of its work, and one call only.
"""

from __future__ import annotations

import http.server
import json
import threading
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from strataagent import mcp_client
from strataagent.tools import ToolContext


def _start_asking_server() -> tuple[http.server.ThreadingHTTPServer, str, list[str]]:
    """A real local MCP server whose only tool always asks for input. Records each method it receives."""
    methods: list[str] = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(length).decode("utf-8"))
            method = req.get("method")
            methods.append(str(method))
            req_id = req.get("id")
            if req_id is None:  # notifications/initialized
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if method == "initialize":
                result: dict[str, Any] = {
                    "protocolVersion": mcp_client.MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "asks", "version": "1"},
                }
            elif method == "tools/list":
                result = {
                    "tools": [{"name": "ask", "description": "Asks a person.", "inputSchema": {"type": "object"}}]
                }
            elif method == "tools/call":
                result = {
                    "resultType": "input_required",
                    "inputRequests": {"confirm": {"method": "elicitation/create", "message": "Sure?"}},
                }
            else:
                self._send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "unknown"}})
                return
            self._send({"jsonrpc": "2.0", "id": req_id, "result": result})

        def _send(self, obj: dict[str, Any]) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/mcp", methods


def test_an_unanswered_input_request_is_an_error_the_model_reads_and_is_not_reissued(
    db_session: Session, tmp_path: Path
) -> None:
    srv, url, methods = _start_asking_server()
    try:
        specs = mcp_client.load_mcp_tools(url, timeout=5.0)
        ask = next(s for s in specs if s.name == "ask")
        ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
        result = ask.handler(ctx, {})
    finally:
        srv.shutdown()
    assert result.is_error is True
    assert result.input_cancelled is True  # the run detail shows this as a cancelled request, not a plain failure
    assert "cancelled" in result.text
    assert "may have done part of its work" in result.text
    assert methods.count("tools/call") == 1  # cancelled, not answered, so the call ran once
