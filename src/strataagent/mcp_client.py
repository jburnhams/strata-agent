"""Keel Core MCP tool adapter backed by `strata_python.mcp.McpHttpClient` (MCP `2026-07-28` + Tasks).

Allows `strata-agent` to stay focused on platform features (engine, memory, feedback, artifacts, subagents) while
agents discover and invoke domain tools hosted on external services (`strata-models`, `strata-scan`, etc.) over MCP.
Long-running tools that declare `execution.taskSupport` (`optional` or `required`) automatically run via MCP Tasks
(`io.modelcontextprotocol/tasks`) so slow GPU/LLM jobs never hold open blocking HTTP requests."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from collections.abc import Callable
from typing import Any, cast

from strata_python.mcp import (
    MCP_PROTOCOL_VERSION,
    McpError,
    McpHttpClient,
    McpRpcError,
    McpTask,
    McpToolInfo,
)

from strataagent import artifacts
from strataagent.tools import PendingMcpTask, ToolContext, ToolResult, ToolSpec, unknown_mcp_outcome

# agent-design `spec/tools.md` §230: MCP descriptions are untrusted external context; cap upfront descriptions at 4,096 chars.
MAX_MCP_DESCRIPTION_CHARS = 4096

# Tool snapshots (`agent-design` FEAT-TOOL-SNAPSHOTS): a run pins each MCP server's `tools/list` digest the first time it
# attaches that server, and refuses to continue if a later attach sees a different catalog. The prefix is what
# `engine.repin_run` recognises when it requeues a refused run, so keep the two in step.
SNAPSHOT_REFUSAL_PREFIX = "MCP tool snapshot changed"


class McpToolSnapshotChanged(McpError):
    """A server's advertised tools differ from the digest pinned on the run; the run must not continue on new tools."""

    def __init__(self, server_key: str, pinned: str, current: str) -> None:
        super().__init__(
            f"{SNAPSHOT_REFUSAL_PREFIX} for server {server_key}: pinned {pinned[:12]}, now {current[:12]}. "
            "Check the server's tool list, then re-pin the run with `strata-agent repin <run_id>`."
        )


def server_key(server_url: str) -> str:
    """Stable key for a server in run state. A hash, not the URL, because a URL can carry a token in its query."""
    return hashlib.sha256(server_url.encode("utf-8")).hexdigest()[:16]


def catalog_digest(catalog: list[McpToolInfo]) -> str:
    """Digest of everything a model could see or act on from a `tools/list` result.

    Sorted by name so a server that reorders its list does not look changed; the full description is hashed (not the
    4,096-char wire form) so a change past the cap is still caught."""
    canonical = [
        {
            "name": t.name,
            "description": t.description,
            "inputSchema": t.input_schema,
            "taskSupport": t.task_support,
            "annotations": t.annotations or {},
        }
        for t in sorted(catalog, key=lambda t: t.name)
    ]
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


__all__ = [
    "DEFAULT_MCP_DEFER_THRESHOLD",
    "MAX_MCP_DESCRIPTION_CHARS",
    "MCP_PROTOCOL_VERSION",
    "SNAPSHOT_REFUSAL_PREFIX",
    "McpError",
    "McpHttpClient",
    "McpTask",
    "McpToolInfo",
    "McpToolSnapshotChanged",
    "catalog_digest",
    "discover_mcp_tools_auto",
    "load_mcp_tools",
    "load_mcp_tools_auto",
    "make_deferred_mcp_tools",
    "server_key",
]

DEFAULT_MCP_DEFER_THRESHOLD = 8


def _mcp_result_to_tool_result(ctx: ToolContext, res: dict[str, Any]) -> ToolResult:
    """Convert an MCP `tools/call` result (`content` blocks + `isError`) into a Keel `ToolResult`.

    Follows agent-design `spec/tools.md` §262-290, `spec/artifacts.md` §8, and `spec/formats.md` §8g:
    - Prefer `content` text blocks; only fall back to `structuredContent` if `content` produced no text.
    - Store `image` blocks in `artifacts` and emit a self-describing `<artifact>` stub + one-turn `image_refs`.
    - Render `resource_link` blocks as `<artifact>` URI stubs rather than raw JSON envelopes."""
    is_error = bool(res.get("isError"))
    content = res.get("content")
    text_parts: list[str] = []
    out_artifacts: list[artifacts.ArtifactRef] = []
    image_refs: list[str] = []
    audio_refs: list[str] = []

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
                    commit=ctx.pending_mcp is None,
                )
                out_artifacts.append(ref)
                image_refs.append(ref.sha256)
                text_parts.append(
                    f'<artifact id="artifact://{ref.sha256}" kind="image" mime="{mime}" bytes="{len(img_bytes)}">\n'
                    f"! Attached for one turn. Use InspectImage(id='artifact://{ref.sha256}', region=...) to zoom or pin=true to keep.\n"
                    f"</artifact>"
                )
            elif btype == "audio":
                # Audio an MCP tool returned: kept as an artifact and listed for the run's transcript to play. A model
                # that cannot hear gets a stub saying so, never the bytes.
                mime = str(b.get("mimeType") or "audio/wav")
                try:
                    audio_bytes = base64.b64decode(str(b.get("data") or ""))
                except ValueError:
                    text_parts.append("! MCP returned an invalid base64 audio block.")
                    continue
                ref = artifacts.store_bytes(
                    ctx.session,
                    audio_bytes,
                    kind="mcp_audio",
                    media_type=mime,
                    produced_by_run_id=ctx.run_id,
                    root=ctx.artifact_root,
                    commit=ctx.pending_mcp is None,
                )
                out_artifacts.append(ref)
                audio_refs.append(ref.sha256)
                text_parts.append(
                    f'<artifact id="artifact://{ref.sha256}" kind="audio" mime="{mime}" bytes="{len(audio_bytes)}">\n'
                    f"! Audio is kept for the transcript; this model is not given it.\n</artifact>"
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
    # strata-python marks a cancelled input request `inputCancelled` (its result is an error too); keep both flags so the
    # run detail can say why the call failed rather than reporting a plain error.
    input_cancelled = res.get("inputCancelled") is True
    return ToolResult(
        text=text,
        artifacts=out_artifacts,
        image_refs=image_refs,
        audio_refs=audio_refs,
        is_error=is_error,
        input_cancelled=input_cancelled,
    )


def _cap_description(raw: str, *, limit: int = MAX_MCP_DESCRIPTION_CHARS) -> str:
    text = raw.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _invoke(ctx: ToolContext, client: McpHttpClient, name: str, args: dict[str, Any], max_wait_s: float) -> ToolResult:
    pending = ctx.pending_mcp
    server = server_key(client.url)
    digest = hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()
    if pending is not None:
        if (pending.server, pending.tool, pending.arguments_digest) != (server, name, digest):
            return unknown_mcp_outcome()
        now = time.time()
        if now >= pending.deadline:
            return unknown_mcp_outcome()
        if now < pending.poll_at:
            return ToolResult(text="", pending_mcp=pending)
        try:
            task = client.get_task(pending.task_id)
            if task.task_id != pending.task_id:
                return unknown_mcp_outcome()
            if task.status != "working":
                ctx.mcp_polled = True
                return _mcp_result_to_tool_result(ctx, client.wait_for_task(task, max_wait_s=max_wait_s))
        except McpError as exc:
            if isinstance(exc, McpRpcError) and exc.code in (-32601, -32602):
                return unknown_mcp_outcome()
            # A transient failure says nothing about the task. Keep the original deadline.
            return ToolResult(text="", pending_mcp=pending.model_copy(update={"poll_at": time.time() + 1}))
        interval = max((task.poll_interval or 1000) / 1000, 0.05)
        return ToolResult(text="", pending_mcp=pending.model_copy(update={"poll_at": time.time() + interval}))

    try:
        result = client.call_tool(name, args, poll_until_done=not ctx.durable_mcp, max_wait_s=max_wait_s)
        if not ctx.durable_mcp or not (result.get("resultType") == "task" or isinstance(result.get("task"), dict)):
            return _mcp_result_to_tool_result(ctx, result)
        task = McpTask.from_wire(result)
    except McpError as exc:
        return ToolResult(text=f"Error calling MCP tool '{name}': {exc}", is_error=True)

    now = time.time()
    lifetime = max_wait_s if task.ttl is None else min(max_wait_s, task.ttl / 1000)
    return ToolResult(
        text="",
        pending_mcp=PendingMcpTask(
            server=server,
            tool=name,
            task_id=task.task_id,
            arguments_digest=digest,
            ttl_ms=task.ttl,
            deadline=now + lifetime,
            poll_at=now + (max((task.poll_interval or 1000) / 1000, 0.05) if task.status == "working" else 0),
        ),
    )


def _build_eager_mcp_tools(
    client: McpHttpClient,
    remote_tools: list[McpToolInfo],
    *,
    task_max_wait_s: float = 600.0,
    name_prefix: str = "",
) -> list[ToolSpec]:
    specs: list[ToolSpec] = []
    for entry in remote_tools:
        public_name = f"{name_prefix}{entry.name}" if name_prefix else entry.name
        description = _cap_description(entry.description or f"Remote MCP tool `{entry.name}`.")

        def _make_handler(tname: str) -> Any:
            def _handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
                return _invoke(ctx, client, tname, args, task_max_wait_s)

            return _handle

        specs.append(
            ToolSpec(
                name=public_name,
                description=description,
                parameters=entry.input_schema,
                handler=_make_handler(entry.name),
                follows_mcp_tasks=True,
                read_only=bool(entry.annotations and entry.annotations.get("readOnlyHint") is True),
            )
        )
    return specs


def load_mcp_tools(
    server_url: str,
    *,
    timeout: float = 60.0,
    task_max_wait_s: float = 600.0,
    name_prefix: str = "",
    headers: dict[str, str] | None = None,
) -> list[ToolSpec]:
    """Discover tools from an MCP server over Streamable HTTP and wrap them as Keel `ToolSpec`s.

    Tools on servers advertising `io.modelcontextprotocol/tasks` with `taskSupport` of `'optional'` or `'required'`
    are automatically invoked as durable MCP Tasks and polled up to `task_max_wait_s` seconds."""
    client = McpHttpClient(server_url, timeout=timeout, headers=headers, client_name="strata-agent")
    remote_tools = client.list_tools()
    return _build_eager_mcp_tools(client, remote_tools, task_max_wait_s=task_max_wait_s, name_prefix=name_prefix)


def _build_deferred_mcp_tools(
    client: McpHttpClient,
    catalog: list[McpToolInfo],
    *,
    task_max_wait_s: float = 600.0,
    name_prefix: str = "",
) -> list[ToolSpec]:
    by_name: dict[str, McpToolInfo] = {t.name: t for t in catalog}
    search_name = f"{name_prefix}SearchMcpTools"
    call_name = f"{name_prefix}CallMcpTool"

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
            desc = _cap_description(entry.description)
            schema = json.dumps(entry.input_schema, sort_keys=True)
            return ToolResult(text=f'<mcp_tool name="{exact}">\n{desc}\ninputSchema: {schema}\n</mcp_tool>')
        lines: list[str] = []
        for name in sorted(by_name):
            entry = by_name[name]
            desc = (_cap_description(entry.description, limit=160).splitlines() or [""])[0]
            if not query or query in name.lower() or query in desc.lower():
                lines.append(f" {name}: {desc}")
        if not lines:
            return ToolResult(
                text=f"No MCP tools matched {query!r}. Call {search_name}() with no query to list all {len(by_name)} tools."
            )
        return ToolResult(
            text=(
                f'<mcp_tools count="{len(lines)}" total="{len(by_name)}">\n'
                + "\n".join(lines)
                + f"\n! Call {search_name}(name='<tool>') to inspect its inputSchema, then {call_name}(name, arguments).\n"
                "</mcp_tools>"
            )
        )

    def _handle_call(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        name = str(args.get("name") or "").strip()
        entry = by_name.get(name)
        if entry is None:
            return ToolResult(
                text=f"Unknown MCP tool {name!r}. Available tools: {', '.join(sorted(by_name))}.",
                is_error=True,
            )
        is_read_only = bool(entry.annotations and entry.annotations.get("readOnlyHint") is True)
        raw_args = args.get("arguments")
        call_args: dict[str, Any] = cast(dict[str, Any], raw_args) if isinstance(raw_args, dict) else {}
        tool_res = _invoke(ctx, client, name, call_args, task_max_wait_s)
        tool_res.read_only = is_read_only
        return tool_res

    return [
        ToolSpec(
            name=search_name,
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
            name=call_name,
            description=f"Invoke a tool discovered via {search_name} by name with its JSON arguments.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": f"Exact MCP tool name from {search_name}."},
                    "arguments": {"type": "object", "description": "Arguments matching the tool's inputSchema."},
                },
                "required": ["name"],
            },
            handler=_handle_call,
            follows_mcp_tasks=True,
            read_only=False,
        ),
    ]


def make_deferred_mcp_tools(
    server_url: str,
    *,
    timeout: float = 60.0,
    task_max_wait_s: float = 600.0,
    name_prefix: str = "",
    headers: dict[str, str] | None = None,
) -> list[ToolSpec]:
    """Progressive-disclosure MCP surface (agent-design `spec/tools.md` §195-222) for servers with many tools.

    Exposes two constant-schema tools (`SearchMcpTools` and `CallMcpTool`, or prefixed equivalents) so remote tool
    schemas stay out of the cached prompt prefix until the model asks for them."""
    client = McpHttpClient(server_url, timeout=timeout, headers=headers, client_name="strata-agent")
    catalog = client.list_tools()
    return _build_deferred_mcp_tools(client, catalog, task_max_wait_s=task_max_wait_s, name_prefix=name_prefix)


def task_poller(
    server_url: str, *, timeout: float = 60.0, task_max_wait_s: float = 600.0, headers: dict[str, str] | None = None
) -> Callable[[ToolContext, dict[str, Any]], ToolResult]:
    """Poll an acknowledged task on this server by its saved identity (tool name, arguments digest, task id).

    The poll does not need the tool to be listed: a repin may have changed the catalog since the task started. The
    identity and argument checks in `_invoke` still refuse a mismatch."""
    client = McpHttpClient(server_url, timeout=timeout, headers=headers, client_name="strata-agent")

    def _poll(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        pending = ctx.pending_mcp
        if pending is None:
            return unknown_mcp_outcome()
        return _invoke(ctx, client, pending.tool, args, task_max_wait_s)

    return _poll


def discover_mcp_tools(
    server_url: str,
    *,
    timeout: float = 60.0,
    task_max_wait_s: float = 600.0,
    name_prefix: str = "",
    headers: dict[str, str] | None = None,
) -> tuple[list[ToolSpec], str]:
    """Every tool of the server as its own schema (no progressive disclosure), with the `catalog_digest` of the same list."""
    client = McpHttpClient(server_url, timeout=timeout, headers=headers, client_name="strata-agent")
    catalog = client.list_tools()
    return (
        _build_eager_mcp_tools(client, catalog, task_max_wait_s=task_max_wait_s, name_prefix=name_prefix),
        catalog_digest(catalog),
    )


def discover_mcp_tools_auto(
    server_url: str,
    *,
    defer_threshold: int = DEFAULT_MCP_DEFER_THRESHOLD,
    timeout: float = 60.0,
    task_max_wait_s: float = 600.0,
    name_prefix: str = "",
    deferred_prefix: str = "",
    headers: dict[str, str] | None = None,
) -> tuple[list[ToolSpec], str]:
    """Like `load_mcp_tools_auto`, also returning `catalog_digest` of the same `tools/list` result.

    The digest is taken from the catalog the tools were built from, so a snapshot can never pin a different list than
    the one the model is given."""
    client = McpHttpClient(server_url, timeout=timeout, headers=headers, client_name="strata-agent")
    catalog = client.list_tools()
    digest = catalog_digest(catalog)
    if catalog and len(catalog) > defer_threshold:
        specs = _build_deferred_mcp_tools(
            client, catalog, task_max_wait_s=task_max_wait_s, name_prefix=deferred_prefix or name_prefix
        )
    else:
        specs = _build_eager_mcp_tools(client, catalog, task_max_wait_s=task_max_wait_s, name_prefix=name_prefix)
    return specs, digest


def load_mcp_tools_auto(
    server_url: str,
    *,
    defer_threshold: int = DEFAULT_MCP_DEFER_THRESHOLD,
    timeout: float = 60.0,
    task_max_wait_s: float = 600.0,
    name_prefix: str = "",
    deferred_prefix: str = "",
    headers: dict[str, str] | None = None,
) -> list[ToolSpec]:
    """Discover MCP tools in a single `tools/list` pass and auto-defer when `len(catalog) > defer_threshold`.

    When `defer_threshold == 0` (or the server advertises more than `defer_threshold` tools), returns the compact
    `SearchMcpTools` + `CallMcpTool` progressive-disclosure pair instead of eager schemas."""
    specs, _digest = discover_mcp_tools_auto(
        server_url,
        defer_threshold=defer_threshold,
        timeout=timeout,
        task_max_wait_s=task_max_wait_s,
        name_prefix=name_prefix,
        deferred_prefix=deferred_prefix,
        headers=headers,
    )
    return specs
