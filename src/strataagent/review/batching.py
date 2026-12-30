"""Batch arguments for the review agent's reading tools: `ReadFile` takes several line ranges (`reads`), `Grep` several patterns (`patterns`), in one call.

Why: a reviewer given Python with the read tools as functions (the sandbox screen, 2026-12-15) used it mostly to batch: 3 to 6 `grep(...)` and
`read_file(path, a, b)` calls in one cell. `ReadFile` and `Outline` already take several whole files (`paths`); a window of each file and several
patterns were the missing parts. Each item is answered as if asked alone, labelled, under one size budget; a call without the new argument is the
plain tool."""

import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any, cast

from strataagent.tools import ToolContext, ToolResult, ToolSpec

MAX_BATCH = 8
MAX_BATCH_CHARS = (
    20_000  # under the 24,000 characters above which a result is stored and replaced by a preview (tools.ToolGroup)
)


def _from_string(args: dict[str, Any], key: str) -> dict[str, Any]:
    """A list sent as a JSON string is read as the list. Models also run the arguments after it into the same string
    (`'["a", "b"], "paths": ["src"]'`): those are read too, without overriding ones sent properly."""
    raw = args.get(key)
    if not isinstance(raw, str) or not raw.lstrip().startswith("["):
        return args
    text = raw.strip()
    try:
        items, end = json.JSONDecoder().raw_decode(text)
        rest = text[end:].strip()
        more: Any = {}
        if rest:
            if not rest.startswith(","):
                return args
            body = rest[1:].strip().rstrip("}")
            more = json.loads("{" + body + "}")
    except ValueError:
        return args
    return {**cast(dict[str, Any], more), **args, key: items}


def _shares(sizes: list[int], budget: int) -> list[int]:
    """The budget split so that no item starves another: small answers take what they need, the large ones share the rest."""
    rooms = [0] * len(sizes)
    left = max(0, budget)
    order = sorted(range(len(sizes)), key=sizes.__getitem__)
    for done, i in enumerate(order):
        rooms[i] = min(sizes[i], left // (len(order) - done))
        left -= rooms[i]
    return rooms


def _batched(
    spec: ToolSpec,
    key: str,
    item_schema: dict[str, Any],
    describe: str,
    cleared: tuple[str, ...],
    one: Callable[[Any], dict[str, Any]],
    label: Callable[[Any], str],
) -> ToolSpec:
    """`spec` with one more optional list argument (`key`): each item answered as if asked alone, labelled, under one size budget."""

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        args = _from_string(args, key)
        if key == "patterns" and isinstance(args.get("pattern"), dict):
            args = {**args, "pattern": _pattern_of(args["pattern"])}
        if key == "patterns" and isinstance(args.get("pattern"), list):  # several patterns sent as `pattern`
            args = {**args, "patterns": args["pattern"], "pattern": None}
        raw = args.get(key)
        if not isinstance(raw, list) or not raw:
            return spec.handler(ctx, args)
        items = cast(list[Any], raw)
        if key == "patterns" and not args.get("max_matches") and len(items) > 2:
            args = {
                **args,
                "max_matches": 20,
            }  # many patterns share one budget: a few hits each beat one flooding the rest
        if key == "reads":
            items = [_loose_read(i, args.get("path")) for i in items]
        heads = [f"=== {label(item)}\n" for item in items[:MAX_BATCH]]
        results: list[ToolResult] = []
        for item in items[:MAX_BATCH]:
            # The item is answered alone: the other arguments that would take over from it (`paths` beside `reads`) are cleared.
            base = {k: v for k, v in args.items() if k != key and k not in cleared}
            results.append(spec.handler(ctx, {**base, **one(item)}))
        rooms = _shares([len(r.text) for r in results], MAX_BATCH_CHARS - sum(map(len, heads)))
        parts: list[str] = []
        cut = len(items) > MAX_BATCH
        for head, res, room in zip(heads, results, rooms, strict=True):
            text = res.text
            if len(text) > room:
                text = text[:room] + "\n[cut: the call's size budget is shared; ask for this one on its own]"
                cut = True
            parts.append(head + text)
        parts += [
            f"=== {label(i)}\n[not run: at most {MAX_BATCH} per call; ask for it on its own]" for i in items[MAX_BATCH:]
        ]
        return ToolResult(
            text="\n\n".join(parts),
            is_error=all(r.is_error for r in results),
            truncated=cut,
            image_refs=[i for r in results for i in r.image_refs],
            pinned_image_refs=[i for r in results for i in r.pinned_image_refs],
            artifacts=[x for r in results for x in r.artifacts],
        )

    props: dict[str, Any] = {
        **cast(dict[str, Any], spec.parameters["properties"]),
        key: {"type": "array", "items": item_schema, "description": describe},
    }
    params: dict[str, Any] = {**spec.parameters, "properties": props, "required": []}
    return ToolSpec(
        name=spec.name,
        aliases=spec.aliases,
        description=spec.description + " " + describe,
        parameters=params,
        handler=handle,
        read_only=spec.read_only,
    )


def _no_repo(
    handler: Callable[[ToolContext, dict[str, Any]], ToolResult],
) -> Callable[[ToolContext, dict[str, Any]], ToolResult]:
    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        if args.get("repo"):
            return ToolResult(
                text="`repo` is not available here: only the repository under review can be read.", is_error=True
            )
        return handler(ctx, args)

    return handle


def _loose_read(r: Any, path: Any) -> Any:
    """A read as agents write it: `start` and `end` for the line numbers, and a `path` beside `reads` for the items with none."""
    if not isinstance(r, dict):
        return r
    d = dict(cast(dict[str, Any], r))
    for short, full in (("start", "start_line"), ("end", "end_line")):
        if short in d:
            d.setdefault(full, d.pop(short))
    if not d.get("path") and isinstance(path, str):
        d["path"] = path
    return d


def _read_item(r: Any) -> dict[str, Any]:
    d = cast(dict[str, Any], r) if isinstance(r, dict) else {}
    out: dict[str, Any] = {
        "path": str(d.get("path", "")),
        "start_line": d.get("start_line"),
        "end_line": d.get("end_line"),
    }
    # A window, a match filter or another revision per item (`reads` of the same file at `head` and at `base`, say).
    # (only the keys the item has: a shared `at` or `match` beside `reads` stays in force for the items that do not say otherwise.)
    for k in ("lines", "match", "context", "ignore_case", "at", "from", "to", "raw", "repo", "chars"):
        if k in d and d[k] is not None:
            out[k] = d[k]
    return out


def _read_label(r: Any) -> str:
    d = cast(dict[str, Any], r) if isinstance(r, dict) else {}
    at = f" @{d.get('at')}" if d.get("at") else ""
    win = d.get("lines") or f"{d.get('start_line') or 1}-{d.get('end_line') or ''}"
    where = f"{d.get('repo')}:" if d.get("repo") else ""
    return f"{where}{d.get('path')} {win}{at}"


def _pattern_of(p: Any) -> Any:
    """A pattern written as `{"pattern": "..."}`."""
    return cast(dict[str, Any], p).get("pattern", p) if isinstance(p, dict) else p


def batch_tools(tools: list[ToolSpec]) -> list[ToolSpec]:
    """`ReadFile` and `Grep` with batch arguments: several line ranges (`reads`) or several patterns (`patterns`) in one call (the use the
    reviewer made of `run_python` most: 3 to 6 greps and reads in one cell)."""
    out: list[ToolSpec] = []
    for t in tools:
        if t.name == "ReadFile":
            # offered per item only where the call itself takes it (review/siblings.py)
            says = t.parameters["properties"].get("repo")
            repo = {"repo": says} if says else {}
            if (
                not says
            ):  # a plain ReadFile would read the checkout and the answer would be labelled as the other repository
                t = replace(t, handler=_no_repo(t.handler))
            t = _batched(
                t,
                "reads",
                {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "start_line": {"type": "integer"},
                        "end_line": {"type": "integer"},
                        "lines": {"type": "string", "description": "`120-160` instead of start_line and end_line."},
                        "match": {
                            "type": "string",
                            "description": "Only the lines matching this regular expression, with context.",
                        },
                        "from": {
                            "type": "string",
                            "description": "Start at the first line matching this regular expression.",
                        },
                        "to": {"type": "string", "description": "With `from`: end at the next line matching this one."},
                        "raw": {"type": "boolean", "description": "Plain text, without line numbers."},
                        "chars": {"type": "string", "description": "Characters of a very long line, `400-1600`."},
                        "at": {
                            "type": "string",
                            "description": "`base` or a commit, tag or branch instead of the head.",
                        },
                        **repo,
                    },
                    "required": ["path"],
                },
                f"`reads`: up to {MAX_BATCH} {{path, lines, match, from, to, raw, at{', repo' if says else ''}}} reads in one call (instead of `path`; `path` may be a glob), answered in order.",
                ("paths", "path"),
                _read_item,
                _read_label,
            )
        elif t.name == "Grep":
            t = _batched(
                t,
                "patterns",
                {"type": "string"},
                f"`patterns`: up to {MAX_BATCH} patterns in one call (instead of `pattern`), each answered under its own heading with the same `paths`, `fixed`, `context`, `max_matches`.",
                ("pattern",),
                lambda p: {"pattern": str(_pattern_of(p))},
                lambda p: f"grep {p}",
            )
        elif t.name == "FileDiff":
            t = _batched(
                t,
                "paths",
                {"type": "string"},
                f"`paths`: up to {MAX_BATCH} files in one call (instead of `path`), with the same `context`.",
                ("path",),
                lambda p: {"path": str(p)},
                lambda p: f"diff {p}",
            )
        out.append(t)
    return out
