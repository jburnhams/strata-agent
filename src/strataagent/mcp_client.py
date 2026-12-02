"""Keel Core MCP tool client (Streamable HTTP JSON-RPC 2.0).

Allows `strata-agent` to stay focused on platform features (engine, memory, feedback, artifacts, subagents) while
agents discover and invoke domain tools hosted on external services (`strata-models`, `strata-scan`, etc.) over MCP."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from typing import Any, cast

from strataagent import artifacts
from strataagent.tools import ToolContext, ToolResult, ToolSpec

MCP_PROTOCOL_VERSION = "2025-03-26"


class McpError(RuntimeError):
    """Raised when an MCP server cannot be reached or returns a malformed JSON-RPC envelope."""


class McpHttpClient:
    """Minimal stdlib-only Streamable HTTP MCP client (`initialize`, `tools/list`, `tools/call`)."""

    def __init__(self, url: str, *, timeout: float = 60.0, headers: dict[str, str] | None = None) -> None:
        if not url.startswith(("http://", "https://")):
            raise McpError(f"MCP server URL must use http:// or https://, got {url!r}")
        self.url = url
        self.timeout = timeout
        self._headers = dict(headers or {})
        self._next_id = 1
        self._session_id: str | None = None
        self._initialized = False

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        raw = json.dumps(payload).encode("utf-8")
        hdrs = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **self._headers,
        }
        if self._session_id:
            hdrs["Mcp-Session-Id"] = self._session_id
        req = urllib.request.Request(self.url, data=raw, headers=hdrs, method="POST")  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                sid = resp.headers.get("Mcp-Session-Id")
                if sid:
                    self._session_id = sid
                ctype = (resp.headers.get("Content-Type") or "").lower()
                body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:400]
            raise McpError(f"MCP HTTP {e.code} from {self.url}: {detail}") from e
        except urllib.error.URLError as e:
            raise McpError(f"MCP connection error to {self.url}: {e.reason}") from e

        data = _parse_rpc_body(body, ctype)
        if "error" in data and data["error"] is not None:
            err = data["error"]
            msg = str(cast(dict[str, Any], err).get("message", err)) if isinstance(err, dict) else str(err)
            raise McpError(f"MCP JSON-RPC error on {method}: {msg}")
        result = data.get("result")
        if not isinstance(result, dict):
            raise McpError(f"MCP {method} returned non-object result: {result!r}")
        return cast(dict[str, Any], result)

    def ensure_initialized(self) -> None:
        if self._initialized:
            return
        self._rpc(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "strata-agent", "version": "0.1.0"},
            },
        )
        self._initialized = True

    def list_tools(self) -> list[dict[str, Any]]:
        self.ensure_initialized()
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            params: dict[str, Any] = {"cursor": cursor} if cursor else {}
            res = self._rpc("tools/list", params)
            batch = res.get("tools")
            if isinstance(batch, list):
                for entry in cast(list[Any], batch):
                    if isinstance(entry, dict):
                        tools.append(cast(dict[str, Any], entry))
            nxt = res.get("nextCursor")
            if isinstance(nxt, str) and nxt:
                cursor = nxt
            else:
                break
        return tools

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.ensure_initialized()
        return self._rpc("tools/call", {"name": name, "arguments": arguments})


def _parse_rpc_body(body: str, content_type: str) -> dict[str, Any]:
    """Parse either a plain JSON response or an SSE `data: {...}` stream returned by Streamable HTTP MCP."""
    if "text/event-stream" in content_type:
        last_obj: dict[str, Any] | None = None
        for line in body.splitlines():
            if line.startswith("data:"):
                chunk = line[5:].strip()
                if not chunk or chunk == "[DONE]":
                    continue
                parsed = json.loads(chunk)
                if isinstance(parsed, dict):
                    last_obj = cast(dict[str, Any], parsed)
        if last_obj is None:
            raise McpError("MCP SSE response contained no JSON-RPC data event.")
        return last_obj
    parsed = json.loads(body)
    if not isinstance(parsed, dict):
        raise McpError(f"MCP response was not a JSON object: {parsed!r}")
    return cast(dict[str, Any], parsed)


def _mcp_result_to_tool_result(ctx: ToolContext, res: dict[str, Any]) -> ToolResult:
    """Convert an MCP `tools/call` result (`content` blocks + `isError`) into a Keel `ToolResult`."""
    is_error = bool(res.get("isError"))
    content = res.get("content")
    text_parts: list[str] = []
    out_artifacts: list[artifacts.ArtifactRef] = []
    image_refs: list[str] = []

    if isinstance(content, list):
        for block in cast(list[Any], content):
            if not isinstance(block, dict):
                continue
            b = cast(dict[str, Any], block)
            btype = str(b.get("type") or "")
            if btype == "text":
                text_parts.append(str(b.get("text") or ""))
            elif btype == "image":
                raw_b64 = str(b.get("data") or "")
                mime = str(b.get("mimeType") or "image/png")
                try:
                    img_bytes = base64.b64decode(raw_b64)
                except ValueError:
                    text_parts.append("[MCP returned invalid base64 image block]")
                    continue
                ref = artifacts.store_bytes(
                    ctx.session,
                    img_bytes,
                    kind="mcp_image",
                    media_type=mime,
                    produced_by_run_id=ctx.run_id,
                    root=ctx.artifact_root,
                )
                out_artifacts.append(ref)
                image_refs.append(ref.sha256)
                text_parts.append(f"[Attached image artifact://{ref.sha256}]")
            else:
                text_parts.append(json.dumps(b, sort_keys=True))
    elif "structuredContent" in res:
        text_parts.append(json.dumps(res["structuredContent"], sort_keys=True))

    text = "\n".join(p for p in text_parts if p) or "(empty MCP tool result)"
    return ToolResult(text=text, artifacts=out_artifacts, image_refs=image_refs, is_error=is_error)


def load_mcp_tools(
    server_url: str,
    *,
    timeout: float = 60.0,
    name_prefix: str = "",
    headers: dict[str, str] | None = None,
) -> list[ToolSpec]:
    """Discover tools from an MCP server over Streamable HTTP and wrap them as Keel `ToolSpec`s."""
    client = McpHttpClient(server_url, timeout=timeout, headers=headers)
    remote_tools = client.list_tools()
    specs: list[ToolSpec] = []
    for entry in remote_tools:
        remote_name = str(entry.get("name") or "").strip()
        if not remote_name:
            continue
        public_name = f"{name_prefix}{remote_name}" if name_prefix else remote_name
        description = str(entry.get("description") or f"Remote MCP tool `{remote_name}`.")
        raw_schema = entry.get("inputSchema")
        schema: dict[str, Any] = (
            cast(dict[str, Any], raw_schema) if isinstance(raw_schema, dict) else {"type": "object", "properties": {}}
        )
        ann = entry.get("annotations")
        read_only = bool(isinstance(ann, dict) and cast(dict[str, Any], ann).get("readOnlyHint") is True)

        def _make_handler(tname: str) -> Any:
            def _handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
                try:
                    res = client.call_tool(tname, args)
                except McpError as e:
                    # Surface transport/RPC failures as actionable tool-execution errors so the model can recover.
                    return ToolResult(text=f"Error calling MCP tool '{tname}': {e}", is_error=True)
                return _mcp_result_to_tool_result(ctx, res)

            return _handle

        specs.append(
            ToolSpec(
                name=public_name,
                description=description,
                parameters=schema,
                handler=_make_handler(remote_name),
                read_only=read_only,
            )
        )
    return specs
