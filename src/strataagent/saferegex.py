"""A regular expression from the model, run over file text with a time limit.

Python's `re` backtracks without bound: `(a+)+$` over a few dozen characters takes minutes, and a thread cannot be interrupted. So a pattern
the model wrote runs in a child interpreter that gets only the pattern and the text (no files, no network, a memory cap where the platform has
one) and is killed when it runs out of time."""

import json
import subprocess
import sys
from collections.abc import Iterable
from typing import Any, cast

TIMEOUT_S = 8.0
MAX_SPANS = 500
MAX_TOTAL_CHARS = 24_000_000

_SCRIPT = r"""
import json, re, sys
try:
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
except Exception:
    pass
job = json.load(sys.stdin)
try:
    rx = re.compile(job["pattern"], job["flags"])
except re.error as e:
    print(json.dumps({"error": f"not a valid regular expression ({e})"}))
    raise SystemExit
out = {}
for key, text in job["items"]:
    if job["mode"] == "lines":
        out[key] = [n for n, line in enumerate(text.split("\n"), 1) if rx.search(line)]
    else:
        out[key] = [[m.start(), m.end()] for _, m in zip(range(job["max_spans"]), rx.finditer(text))]
print(json.dumps({"results": out}))
"""


def _run(pattern: str, flags: int, items: list[tuple[str, str]], mode: str) -> dict[str, Any] | str:
    if sum(len(t) for _, t in items) > MAX_TOTAL_CHARS:
        return "too much text to search in one call: narrow `paths` or `glob`."
    job = {
        "pattern": pattern,
        "flags": flags,
        "mode": mode,
        "max_spans": MAX_SPANS,
        "items": [[k, t] for k, t in items],
    }
    try:
        done = subprocess.run(  # noqa: S603 - a fixed interpreter and script; the pattern and text go in on stdin only
            [sys.executable, "-I", "-c", _SCRIPT],
            input=json.dumps(job),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return f"the pattern took longer than {TIMEOUT_S:.0f} s (nested repeats such as `(a+)+` can backtrack for ever): simplify it."
    try:
        got = cast(dict[str, Any], json.loads(done.stdout))
    except ValueError:
        return "the pattern could not be run (too much memory or text): simplify it or narrow the search."
    if "error" in got:
        return str(got["error"])
    return cast(dict[str, Any], got["results"])


def lines(pattern: str, flags: int, text: str) -> list[int] | str:
    """The 1-based numbers of the lines of `text` that `pattern` matches, or a sentence when the pattern is invalid or runs out of time."""
    got = _run(pattern, flags, [("t", text)], "lines")
    return got if isinstance(got, str) else [int(n) for n in got["t"]]


def spans(pattern: str, flags: int, items: Iterable[tuple[str, str]]) -> dict[str, list[tuple[int, int]]] | str:
    """For each (key, text): the (start, end) of each match of `pattern` (at most 500 a text), or a sentence as for `lines`."""
    got = _run(pattern, flags, list(items), "spans")
    if isinstance(got, str):
        return got
    return {str(k): [(int(a), int(b)) for a, b in v] for k, v in got.items()}
