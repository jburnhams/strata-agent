"""Prompt text that belongs to one tool: added to the reviewer's system prompt only when that tool is offered.

The tool's own description says what its parameters do; a note says what the role needs to know to use it well (what it is for and not for, when to
reach for it). Keeping it with the tool means a reviewer that is not offered the tool (`review/shares.py`, a tool under A/B test) is not told about it.
A new tool adds a line to `NOTES`; the always-offered tools need none."""

from collections.abc import Callable, Mapping
from typing import Any

from strataagent.review import codetools, runbox, shares

HISTORY_NOTE = (
    "History gives the commits, blame and earlier versions behind a line: a path's commits, `lines` to blame a range, `sha` for one commit, "
    "`search` and `code` to find the change that added or removed some text."
)

REPORT_PROBLEM_NOTE = (
    "ReportProblem files a problem with the review tools or harness for the people who maintain them: a tool call that failed or was refused for "
    "no reason you could see, a path or argument form you had to guess at, a check you needed and were not given, an instruction that contradicts "
    "what you can see, a limit that stopped you finishing. It does not end the review. It is not for defects in the code under review: those are "
    "findings. Report only what happened, with the exact call or error in `evidence`; two or three reports at most."
)

QUERY_NOTE = (
    "Query answers questions about JSON, CSV, TSV, TOML and lock files in one call (SQL over the file, or `changes: true` for what the pull "
    "request changed in it): use it to count, find duplicates, check that ids exist and see which versions moved, instead of reading or grepping "
    "the whole file."
)

DEPENDENCY_NOTE = (
    "Dependency reads the source of a library at the version the lock file pins: check how it really behaves (a signature, a default, what it "
    "raises) before reporting or dismissing a problem that depends on it."
)

RUN_CODE_NOTE = (
    "RunCode runs the pull request's code in an isolated box: when a finding turns on what the code does (an edge case, an error, whether a "
    "test passes), try it and report what you saw instead of guessing. Do not spend it on running the whole test suite."
)

OTHER_REPO_NOTE = (
    "OtherRepo reads another repository of the same owner: when a finding turns on what a service or shared library there accepts or "
    "returns, read it instead of inferring it from the caller or a test fake."
)

VIEW_IMAGE_NOTE = (
    "This pull request changes pictures. ViewImage shows the base, the head and the changed pixels: check that what changed is what the "
    "description says, and look for clipped, missing or unreadable content."
)

# Tool name -> its note (text, or a function when the text depends on the runner that will serve the tool).
NOTES: dict[str, str | Callable[[str], str]] = {
    "History": HISTORY_NOTE,
    "Query": QUERY_NOTE,
    "Dependency": DEPENDENCY_NOTE,
    "RunCode": RUN_CODE_NOTE,
    "OtherRepo": OTHER_REPO_NOTE,
    "ViewImage": VIEW_IMAGE_NOTE,
    "ReportProblem": REPORT_PROBLEM_NOTE,
    "run_python": codetools.prompt_note,  # takes the engine
}


def is_offered(tool: str, now: Mapping[str, int], data: Mapping[str, Any], engine: str = "") -> bool:
    """Whether this review's reviewer is offered `tool`: its share, and for `run_python` also a runner that can reach the checkout."""
    if shares.key(tool) == shares.key("run_python"):
        return codetools.chosen(now, data, engine)
    if shares.key(tool) == shares.key("RunCode") and not runbox.available():
        return False  # no bwrap here: not offered, so the runs do not count it as an arm
    if shares.key(tool) == shares.key("ViewImage") and not data.get("view_images"):
        return False  # nothing to look at, or a model that takes no pictures: not an arm
    return shares.on(tool, now, data)


def text(now: Mapping[str, int], data: Mapping[str, Any], engine: str = "") -> str:
    """The notes of the tools this review is offered, each after a blank line, in the order of `NOTES`."""
    out = ""
    for tool, note in NOTES.items():
        if is_offered(tool, now, data, engine):
            out += "\n\n" + (note if isinstance(note, str) else note(engine))
    return out
