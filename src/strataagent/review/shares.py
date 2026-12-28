"""Per-tool availability: a share of reviews whose reviewer gets a tool, so any new tool can be A/B tested on live reviews.

`review_tool_shares` (settings) is `name=percent` pairs: `History=50,run_python=10`. A tool with a share is offered to that percent of pull
pull requests and withheld from the rest; a tool with no share is always offered. The draw is a hash of the pull request and the tool's
name, so it is made once per pull request (every pass, group and follow-up review of it agrees, which also keeps a resumed review's prompt and tools
together; a re-run decides the same way), it is independent between tools, and raising a share only adds pull requests. The runs record what was drawn (`tool_draws` in their context), which is how
the two groups are told apart afterwards. Tools that are off unless asked for (`DEFAULT_SHARES`) stay off until given a share.

A tool the prompt describes keeps that text in a note that is added only when the tool is offered (`review/toolnotes.py`), so a reviewer without
the tool is not told about it."""

import hashlib
import logging
import re
from collections.abc import Iterable, Mapping
from typing import Any

from strataagent.tools import ToolSpec

log = logging.getLogger(__name__)

# Tools that are off unless a share turns them on.
# ReportProblem lets the reviewer file a problem with its own tools or harness (`review_tool_shares ReportProblem=10` offers it to a tenth of
# the pull requests, or `ReportProblem=10|ReportProblem=30` splits them: see review/choice.py); it is kept to a share because every
# review that has it spends turns on it, and the after-run analysis (`strata-agent retrospective`) covers the rest.
# Query asks a data file a question (review/query.py); Dependency reads a locked library's source (review/dependency.py);
# RunCode runs the pull request's code in a box (review/runbox.py). OtherRepo reads a sibling repository (review/siblings.py) and
# ViewImage looks at a changed picture (review/images.py). LongContext is not a tool: the drawn reviews are trusted with twice the context before
# old results are compacted or the model is switched (review/context.py).
DEFAULT_SHARES: dict[str, int] = {
    "run_python": 0,
    "ReportProblem": 0,
    "Query": 0,
    "Dependency": 0,
    "RunCode": 0,
    "OtherRepo": 0,
    "ViewImage": 0,
    "LongContext": 0,
}
# Not tools but prompt notes for a kind of file (`review/kindnotes.py`), tested the same way; off without a share.
PROMPT_NOTES = ("TestsNote", "CiNote")
# Tools offered and withheld together under one name.
ALIASES: dict[str, str] = {
    "run_javascript": "run_python",
    "get_python_docs": "run_python",
    "get_javascript_docs": "run_python",
}
NEVER = frozenset({"complete"})  # the review cannot end without it

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def key(name: str) -> str:
    """A tool's name as the shares know it: the alias target, lower case, without underscores (`ReadFile` and `read_file` are one)."""
    name = ALIASES.get(name, name)
    return name.replace("_", "").lower()


def parse(value: str) -> dict[str, int]:
    """`History=50, run_python=10%` as {"History": 50, "run_python": 10}; an empty string is no shares. Raises ValueError for anything else."""
    out: dict[str, int] = {}
    for part in (p.strip() for p in value.replace(";", ",").split(",")):
        if not part:
            continue
        name, sep, pct = part.partition("=")
        name = name.strip()
        if not sep or not _NAME.match(name):
            raise ValueError(f"review_tool_shares is name=percent pairs such as History=50,run_python=10, not {part!r}")
        try:
            n = int(pct.strip().removesuffix("%").strip())
        except ValueError:
            raise ValueError(
                f"review_tool_shares: {name}'s share is a whole number from 0 to 100, not {pct!r}"
            ) from None
        if not 0 <= n <= 100:
            raise ValueError(f"review_tool_shares: {name}'s share is a whole number from 0 to 100, not {pct!r}")
        out[name] = n
    return out


def canonical(value: str) -> str:
    """The setting's normal form: sorted `name=percent` pairs."""
    return ",".join(f"{k}={v}" for k, v in sorted(parse(value).items()))


def effective(configured: Mapping[str, int], force: Iterable[str] = ()) -> dict[str, int]:
    """The defaults, then the configured shares; the tools in `force` (a benchmark arm that asks for one outright) at 100."""
    merged: dict[str, tuple[str, int]] = {key(n): (n, p) for n, p in DEFAULT_SHARES.items()}
    for name, pct in configured.items():
        merged[key(name)] = (name, pct)  # `RunPython=100` or `run_javascript=100` replaces the default for `run_python`
    for name in force:
        merged[key(name)] = (name, 100)
    return dict(merged.values())


def draw(tool: str, data: Mapping[str, Any]) -> int:
    """A number from 0 to 99 that depends only on the pull request and the tool (not its head: a follow-up that resumes an earlier review keeps that review's prompt)."""
    text = f"{data.get('repo')}#{data.get('number')}:{key(tool)}"
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:4], "big") % 100


def _share(tool: str, shares: Mapping[str, int]) -> int | None:
    k = key(tool)
    if k in NEVER:
        return None
    for name, pct in shares.items():
        if key(name) == k:
            return pct
    return None


def on(tool: str, shares: Mapping[str, int], data: Mapping[str, Any]) -> bool:
    """Whether this review's reviewer is offered `tool`: always without a share, else when the pull request's draw is under it."""
    pct = _share(tool, shares)
    return True if pct is None else draw(tool, data) < pct


def draws(shares: Mapping[str, int], data: Mapping[str, Any]) -> dict[str, bool]:
    """What each tool with a share drew for this pull request (recorded in the run's context)."""
    return {name: on(name, shares, data) for name in sorted(shares)}


def apply(tools: list[ToolSpec], shares: Mapping[str, int], data: Mapping[str, Any]) -> list[ToolSpec]:
    """`tools` without those the draw withholds; a share that names no tool is logged (a typo would otherwise test nothing)."""
    present = {key(t.name) for t in tools}
    for name in shares:
        if key(name) not in present and name not in DEFAULT_SHARES and name not in PROMPT_NOTES:
            log.warning("review_tool_shares names %r, which is not one of this review's tools", name)
    return [t for t in tools if on(t.name, shares, data)]
