"""Tools shown to the reviewer in stages (`review_tool_reveal`, settings): `name=brief` or `name=deferred` pairs, e.g. `run_python=brief,History=deferred`.

`brief`: the tool is offered with a one-line description; its first result carries the full description (`ToolSpec.brief`, `tools.ToolGroup`).
`deferred`: the tool is not shown; `RevealTools` lists it with its one-line entry and loads it when asked (`tools.make_reveal_tool`), and a call to it
before that loads it and answers with how to call it. Both cost a line of prompt for a tool that is rarely used, at the price of one changed tool list
(a prompt-cache miss) when a deferred tool is revealed. Which tools to stage is a trial: the runs record `tool_reveal` in their context, and a tool
can be given a share as well (`review/shares.py`) to stage it for part of the pull requests only.

A tool can also be revealed by a condition: a handler returns `ToolResult(reveal=[...])` (`tools.py`), for a tool that only makes sense once
something exists."""

import dataclasses
import re
from collections.abc import Mapping

from strataagent.review import shares
from strataagent.tools import ToolGroup, ToolOverride, ToolSpec, make_reveal_tool

MODES = ("brief", "deferred")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def parse(value: str) -> dict[str, str]:
    """`run_python=brief, History=deferred` as {"run_python": "brief", "History": "deferred"}; an empty string is none. Raises ValueError for anything else."""
    out: dict[str, str] = {}
    for part in (p.strip() for p in value.replace(";", ",").split(",")):
        if not part:
            continue
        name, sep, mode = part.partition("=")
        name, mode = name.strip(), mode.strip().lower()
        if not sep or not _NAME.match(name) or mode not in MODES:
            raise ValueError(
                f"review_tool_reveal is name=brief or name=deferred pairs such as run_python=brief,History=deferred, not {part!r}"
            )
        out[name] = mode
    return out


def canonical(value: str) -> str:
    return ",".join(f"{k}={v}" for k, v in sorted(parse(value).items()))


def brief_of(spec: ToolSpec) -> str:
    """A tool's one-line entry: its first sentence, cut at 160 characters."""
    first = spec.description.strip().splitlines()[0]
    cut = first.find(". ")
    first = first[: cut + 1] if cut > 0 else first
    return first if len(first) <= 160 else first[:157].rstrip() + "..."


def apply(tools: list[ToolSpec], modes: Mapping[str, str]) -> ToolGroup:
    """The tools as a group with the named ones staged. A name that matches no tool is ignored (it may be withheld by its share)."""
    by_key = {shares.key(n): m for n, m in modes.items()}
    staged: list[ToolSpec] = []
    overrides: dict[str, ToolOverride] = {}
    for spec in tools:
        mode = by_key.get(shares.key(spec.name))
        if mode is None or spec.use == "finish":  # `Complete` is never staged
            staged.append(spec)
            continue
        staged.append(dataclasses.replace(spec, brief=spec.brief or brief_of(spec)))
        if mode == "deferred":
            overrides[spec.name] = ToolOverride(visibility="deferred")
    group = ToolGroup(staged, overrides=overrides)
    ask = make_reveal_tool(group)
    if ask is not None:
        group.add(ask)
    return group
