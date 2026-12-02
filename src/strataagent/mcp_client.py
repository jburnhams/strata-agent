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
# `agent-design/tools.md` §230: MCP descriptions are untrusted external context; cap upfront descriptions at 4,096 chars.
MAX_MCP_DESCRIPTION_CHARS = 4096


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

    def _build_headers(self) -> dict[str, str]:
        hdrs = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **self._headers,
        }
        if self._session_id:
            hdrs["Mcp-Session-Id"] = self._session_id
        return hdrs

    def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        """Send a JSON-RPC 2.0 notification (no `id`; servers typically reply 202 Accepted with an empty body)."""
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        req = urllib.request.Request(  # noqa: S310
            self.url, data=json.dumps(payload).encode("utf-8"), headers=self._build_headers(), method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                sid = resp.headers.get("Mcp-Session-Id")
                if sid:
                    self._session_id = sid
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:400]
            raise McpError(f"MCP HTTP {e.code} from {self.url} on {method}: {detail}") from e
        except urllib.error.URLError as e:
            raise McpError(f"MCP connection error to {self.url}: {e.reason}") from e
        except (TimeoutError, OSError) as e:
            raise McpError(f"MCP connection error to {self.url}: {e}") from e

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        raw = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.url, data=raw, headers=self._build_headers(), method="POST")  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                sid = resp.headers.get("Mcp-Session-Id")
                if sid:
                    self._session_id = sid
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "text/event-stream" in ctype:
                    data = _read_sse_response(resp, req_id)
                else:
                    data = _parse_json_response(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:400]
            raise McpError(f"MCP HTTP {e.code} from {self.url}: {detail}") from e
        except urllib.error.URLError as e:
            raise McpError(f"MCP connection error to {self.url}: {e.reason}") from e
        except (TimeoutError, OSError) as e:
            raise McpError(f"MCP connection error to {self.url}: {e}") from e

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
        # MCP Streamable HTTP lifecycle requires `notifications/initialized` before normal requests (`tools/list`).
        self._notify("notifications/initialized")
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


def _parse_json_response(body: str) -> dict[str, Any]:
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as e:
        raise McpError(f"MCP response was not valid JSON: {e}") from e
    if not isinstance(parsed, dict):
        raise McpError(f"MCP response was not a JSON object: {parsed!r}")
    return cast(dict[str, Any], parsed)


def _read_sse_response(resp: Any, req_id: int) -> dict[str, Any]:
    """Read SSE lines incrementally and return as soon as the JSON-RPC response for `req_id` arrives."""
    data_lines: list[str] = []
    last_obj: dict[str, Any] | None = None

    def _flush() -> dict[str, Any] | None:
        nonlocal last_obj
        if not data_lines:
            return None
        chunk = "\n".join(data_lines).strip()
        data_lines.clear()
        if not chunk or chunk == "[DONE]":
            return None
        try:
            parsed = json.loads(chunk)
        except json.JSONDecodeError as e:
            raise McpError(f"MCP SSE event was not valid JSON: {e}") from e
        if isinstance(parsed, dict):
            obj = cast(dict[str, Any], parsed)
            last_obj = obj
            if obj.get("id") == req_id and ("result" in obj or "error" in obj):
                return obj
        return None

    for raw_line in resp:
        line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
        if line == "":
            matched = _flush()
            if matched is not None:
                return matched
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    matched = _flush()
    if matched is not None:
        return matched
    if last_obj is not None:
        return last_obj
    raise McpError("MCP SSE response contained no JSON-RPC data event.")


def _mcp_result_to_tool_result(ctx: ToolContext, res: dict[str, Any]) -> ToolResult:
    """Convert an MCP `tools/call` result (`content` blocks + `isError`) into a Keel `ToolResult`.

    Follows `agent-design/tools.md` §262-290, `artifacts.md` §8, and `formats.md` §8g:
    - Prefer `content` text blocks; only fall back to `structuredContent` if `content` produced no text.
    - Store `image` blocks in `artifacts` and emit a self-describing `<artifact>` stub + one-turn `image_refs`.
    - Render `resource_link` blocks as `<artifact>` URI stubs rather than raw JSON envelopes."""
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
                    text_parts.append("! MCP returned an invalid base64 image block.")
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
                text_parts.append(
                    f'<artifact id="artifact://{ref.sha256}" kind="image" mime="{mime}" bytes="{len(img_bytes)}">\n'
                    f"! Attached for one turn. Use InspectImage(id='artifact://{ref.sha256}', region=...) to zoom or pin=true to keep.\n"
                    f"</artifact>"
                )
            elif btype == "resource_link":
                uri = str(b.get("uri") or "")
                rname = str(b.get("name") or uri)
                mime = str(b.get("mimeType") or "application/octet-stream")
                text_parts.append(f'<artifact id="{uri}" name="{rname}" mime="{mime}"/>')
            else:
                text_parts.append(json.dumps(b, sort_keys=True))

    if not text_parts and "structuredContent" in res and res["structuredContent"] is not None:
        text_parts.append(json.dumps(res["structuredContent"], sort_keys=True))

    text = "\n".join(p for p in text_parts if p) or "(empty MCP tool result)"
    return ToolResult(text=text, artifacts=out_artifacts, image_refs=image_refs, is_error=is_error)


def _cap_description(raw: str, *, limit: int = MAX_MCP_DESCRIPTION_CHARS) -> str:
    text = raw.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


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
        description = _cap_description(str(entry.get("description") or f"Remote MCP tool `{remote_name}`."))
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


def make_deferred_mcp_tools(
    server_url: str,
    *,
    timeout: float = 60.0,
    headers: dict[str, str] | None = None,
) -> list[ToolSpec]:
    """Progressive-disclosure MCP surface (`agent-design/tools.md` §195-222) for servers with many tools.

    Exposes two constant-schema tools (`SearchMcpTools` and `CallMcpTool`) so remote tool schemas stay out of the
    cached prompt prefix until the model asks for them."""
    client = McpHttpClient(server_url, timeout=timeout, headers=headers)
    catalog = client.list_tools()
    by_name: dict[str, dict[str, Any]] = {
        str(t["name"]): t for t in catalog if isinstance(t.get("name"), str) and t["name"].strip()
    }

    def _handle_search(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        query = str(args.get("query") or "").strip().lower()
        exact = str(args.get("name") or "").strip()
        if exact:
            entry = by_name.get(exact)
            if entry is None:
                return ToolResult(
                    text=f"Unknown MCP tool {exact!r}. Available tools: {', '.join(sorted(by_name))}.",
                    is_error=True,
                )
            desc = _cap_description(str(entry.get("description") or ""))
            schema = json.dumps(entry.get("inputSchema") or {"type": "object", "properties": {}}, sort_keys=True)
            return ToolResult(text=f'<mcp_tool name="{exact}">\n{desc}\ninputSchema: {schema}\n</mcp_tool>')
        lines: list[str] = []
        for name in sorted(by_name):
            entry = by_name[name]
            desc = (_cap_description(str(entry.get("description") or ""), limit=160).splitlines() or [""])[0]
            if not query or query in name.lower() or query in desc.lower():
                lines.append(f" {name}: {desc}")
        if not lines:
            return ToolResult(
                text=f"No MCP tools matched {query!r}. Call SearchMcpTools() with no query to list all {len(by_name)} tools."
            )
        return ToolResult(
            text=(
                f'<mcp_tools count="{len(lines)}" total="{len(by_name)}">\n'
                + "\n".join(lines)
                + "\n! Call SearchMcpTools(name='<tool>') to inspect its inputSchema, then CallMcpTool(name, arguments).\n"
                "</mcp_tools>"
            )
        )

    def _handle_call(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        name = str(args.get("name") or "").strip()
        if name not in by_name:
            return ToolResult(
                text=f"Unknown MCP tool {name!r}. Available tools: {', '.join(sorted(by_name))}.",
                is_error=True,
            )
        raw_args = args.get("arguments")
        call_args: dict[str, Any] = cast(dict[str, Any], raw_args) if isinstance(raw_args, dict) else {}
        try:
            res = client.call_tool(name, call_args)
        except McpError as e:
            return ToolResult(text=f"Error calling MCP tool '{name}': {e}", is_error=True)
        return _mcp_result_to_tool_result(ctx, res)

    return [
        ToolSpec(
            name="SearchMcpTools",
            description=(
                f"Discover tools hosted on the connected MCP server ({len(by_name)} available) without bloating context. "
                "Pass query to filter, or name to inspect a tool's full inputSchema."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Optional keyword filter over tool names/descriptions."},
                    "name": {"type": "string", "description": "Exact tool name to reveal its full inputSchema."},
                },
            },
            handler=_handle_search,
            read_only=True,
        ),
        ToolSpec(
            name="CallMcpTool",
            description="Invoke a tool discovered via SearchMcpTools by name with its JSON arguments.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Exact MCP tool name from SearchMcpTools."},
                    "arguments": {"type": "object", "description": "Arguments matching the tool's inputSchema."},
                },
                "required": ["name"],
            },
            handler=_handle_call,
        ),
    ]
