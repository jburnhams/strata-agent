"""Tools the reviewer is shown briefly (`review_tool_reveal`, settings): `name=brief` pairs, e.g. `run_python=brief,History=brief`.

`brief`: the tool is offered with a one-line description, on every turn; its first result carries the full description (`ToolSpec.brief`,
`tools.ToolGroup`). It costs a line of prompt for a tool that is rarely used. Which tools to show briefly is a trial: the runs record `tool_reveal` in
their context, and a tool can be given a share as well (`review/shares.py`) to do it for part of the pull requests only.

The tool list does not change during a run. `deferred`, which hid a tool until it was asked for, did change it (a prompt-cache miss, and thinking that
can no longer be sent back: `thinking.py`) and is gone since 2026-12-28; a value kept from before reads as `brief`."""

import dataclasses
import re
from collections.abc import Mapping

from strataagent.review import shares
from strataagent.tools import ToolGroup, ToolSpec

MODES = ("brief", "deferred")  # `deferred` is read as `brief`
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def parse(value: str) -> dict[str, str]:
    """`run_python=brief, History=brief` as {"run_python": "brief", "History": "brief"}; an empty string is none. Raises ValueError for anything else."""
    out: dict[str, str] = {}
    for part in (p.strip() for p in value.replace(";", ",").split(",")):
        if not part:
            continue
        name, sep, mode = part.partition("=")
        name, mode = name.strip(), mode.strip().lower()
        if not sep or not _NAME.match(name) or mode not in MODES:
            raise ValueError(
                f"review_tool_reveal is name=brief pairs such as run_python=brief,History=brief, not {part!r}"
            )
        out[name] = "brief"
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
    """The tools as a group with the named ones brief. A name that matches no tool is ignored (it may be withheld by its share)."""
    named = {shares.key(n) for n in modes}
    return ToolGroup(
        [
            # `Complete` is always shown in full
            dataclasses.replace(spec, brief=spec.brief or brief_of(spec))
            if shares.key(spec.name) in named and spec.use != "finish"
            else spec
            for spec in tools
        ]
    )
