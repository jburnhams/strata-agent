"""Prompt text that belongs to one tool: added to the reviewer's system prompt only when that tool is offered.

The tool's own description says what its parameters do; a note says what the role needs to know to use it well (what it is for and not for, when to
reach for it). Keeping it with the tool means a reviewer that is not offered the tool (`review/shares.py`, a tool under A/B test) is not told about it.
A new tool adds a line to `NOTES`; the always-offered tools need none."""

from collections.abc import Callable, Mapping
from typing import Any

from strataagent.review import codetools, shares

HISTORY_NOTE = (
    "History gives the commits, blame and earlier versions behind a line: a path's commits, `lines` to blame a range, `sha` for one commit, "
    "`search` and `code` to find the change that added or removed some text."
)

# Tool name -> its note (text, or a function when the text depends on the runner that will serve the tool).
NOTES: dict[str, str | Callable[[], str]] = {
    "History": HISTORY_NOTE,
    "run_python": codetools.prompt_note,
}


def is_offered(tool: str, now: Mapping[str, int], data: Mapping[str, Any]) -> bool:
    """Whether this review's reviewer is offered `tool`: its share, and for `run_python` also a runner that can reach the checkout."""
    if shares.key(tool) == shares.key("run_python"):
        return codetools.chosen(now, data)
    return shares.on(tool, now, data)


def text(now: Mapping[str, int], data: Mapping[str, Any]) -> str:
    """The notes of the tools this review is offered, each after a blank line, in the order of `NOTES`."""
    out = ""
    for tool, note in NOTES.items():
        if is_offered(tool, now, data):
            out += "\n\n" + (note if isinstance(note, str) else note())
    return out
