"""Batch arguments for the review agent's reading tools: `ReadFile` takes several line ranges (`reads`), `Grep` several patterns (`patterns`), in one call.

Why: a reviewer given Python with the read tools as functions (the sandbox screen, 2026-12-15) used it mostly to batch: 3 to 6 `grep(...)` and
`read_file(path, a, b)` calls in one cell. `ReadFile` and `Outline` already take several whole files (`paths`); a window of each file and several
patterns were the missing parts. Each item is answered as if asked alone, labelled, under one size budget; a call without the new argument is the
plain tool."""

from collections.abc import Callable
from typing import Any, cast

from strataagent.tools import ToolContext, ToolResult, ToolSpec

MAX_BATCH = 8
MAX_BATCH_CHARS = 30_000


def _batched(
    spec: ToolSpec,
    key: str,
    item_schema: dict[str, Any],
    describe: str,
    one: Callable[[Any], dict[str, Any]],
    label: Callable[[Any], str],
) -> ToolSpec:
    """`spec` with one more optional list argument (`key`): each item answered as if asked alone, labelled, under one size budget."""

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        raw = args.get(key)
        if not isinstance(raw, list) or not raw:
            return spec.handler(ctx, args)
        items = cast(list[Any], raw)
        parts: list[str] = []
        used = 0
        failed = 0
        for n, item in enumerate(items):
            if n >= MAX_BATCH or used >= MAX_BATCH_CHARS:
                parts.append(
                    f"=== {label(item)}\n[not run: at most {MAX_BATCH} per call and {MAX_BATCH_CHARS} characters; ask again]"
                )
                continue
            base = {k: v for k, v in args.items() if k != key}
            res = spec.handler(ctx, {**base, **one(item)})
            failed += int(res.is_error)
            text = res.text[: max(0, MAX_BATCH_CHARS - used)]
            used += len(text)
            parts.append(f"=== {label(item)}\n{text}")
        return ToolResult(text="\n\n".join(parts), is_error=failed == len(items))

    props: dict[str, Any] = {
        **cast(dict[str, Any], spec.parameters["properties"]),
        key: {"type": "array", "items": item_schema, "description": describe},
    }
    params: dict[str, Any] = {**spec.parameters, "properties": props, "required": []}
    return ToolSpec(
        name=spec.name,
        description=spec.description + " " + describe,
        parameters=params,
        handler=handle,
        read_only=spec.read_only,
    )


def _read_item(r: Any) -> dict[str, Any]:
    d = cast(dict[str, Any], r) if isinstance(r, dict) else {}
    return {"path": str(d.get("path", "")), "start_line": d.get("start_line"), "end_line": d.get("end_line")}


def _read_label(r: Any) -> str:
    d = cast(dict[str, Any], r) if isinstance(r, dict) else {}
    return f"{d.get('path')} {d.get('start_line') or 1}-{d.get('end_line') or ''}"


def batch_tools(tools: list[ToolSpec]) -> list[ToolSpec]:
    """`ReadFile` and `Grep` with batch arguments: several line ranges (`reads`) or several patterns (`patterns`) in one call (the use the
    reviewer made of `run_python` most: 3 to 6 greps and reads in one cell)."""
    out: list[ToolSpec] = []
    for t in tools:
        if t.name == "ReadFile":
            t = _batched(
                t,
                "reads",
                {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "start_line": {"type": "integer"},
                        "end_line": {"type": "integer"},
                    },
                    "required": ["path"],
                },
                f"`reads`: up to {MAX_BATCH} {{path, start_line, end_line}} windows in one call (instead of `path`), answered in order.",
                _read_item,
                _read_label,
            )
        elif t.name == "Grep":
            t = _batched(
                t,
                "patterns",
                {"type": "string"},
                f"`patterns`: up to {MAX_BATCH} patterns in one call (instead of `pattern`), each answered under its own heading with the same `paths`, `fixed`, `context`, `max_matches`.",
                lambda p: {"pattern": str(p)},
                lambda p: f"grep {p}",
            )
        out.append(t)
    return out
