"""Questions that belong to one kind of file, added to the reviewer's system prompt only when the pull request changes such a file.

Each is under A/B test on live reviews through `review_tool_shares` (`TestsNote=50,CiNote=50`, off without a share; `review/shares.py`): the
draw is per pull request and recorded in the run's `tool_draws` like a tool's."""

import re
from collections.abc import Mapping
from typing import Any

from strataagent.review import shares

TESTS = re.compile(r"(^|/)(tests?|__tests__|e2e)/|(^|/)test_[^/]*\.py$|\.(test|spec)\.[cm]?[tj]sx?$|_test\.(go|py|rs)$")
CI = re.compile(
    r"(^|/)\.github/(workflows|actions)/|(^|/)Dockerfile[^/]*$|(^|/)(docker-)?compose[^/]*\.ya?ml$|\.(service|timer)$|(^|/)deploy/"
)
# A row of `<changed_files>`: status, the path (the new one of a rename), then the counts.
ROW = re.compile(r"^[AMDRB] (?:.* -> )?(.+?) \(\+\d+ -\d+\)", re.MULTILINE)

NOTES: dict[str, tuple[re.Pattern[str], str]] = {
    "TestsNote": (
        TESTS,
        "This pull request changes tests. For each new or changed test ask: would it fail if the change it covers were reverted? Does a mock, "
        "fixture or patch stand in for the thing it claims to check? Does it pass for the wrong reason (an empty loop, an early return, an "
        "assertion that is always true)?",
    ),
    "CiNote": (
        CI,
        "This pull request changes CI or deployment files. Check: secrets or tokens exposed to logs or untrusted code; permissions wider than "
        "needed; unpinned third-party actions or images; the order services and steps start in; what happens on restart, on a failure half "
        "way, on rollback and on a first install.",
    ),
}


def changed_paths(message: str) -> list[str]:
    """The paths of the `<changed_files>` blocks of a reviewer's opening message (only those: the diff below may quote anything)."""
    blocks = re.findall(r"^<changed_files>\n(.*?)\n</changed_files>", message, re.MULTILINE | re.DOTALL)
    return ROW.findall("\n".join(blocks[:1]))


def could_show(paths: list[str]) -> dict[str, bool]:
    """For each note, whether a pull request changing `paths` would be shown it if drawn: `impact` compares only those."""
    return {name: any(kind.search(p) for p in paths) for name, (kind, _) in NOTES.items()}


def text(now: Mapping[str, int], data: Mapping[str, Any], message: str) -> str:
    """The notes this review gets, each after a blank line."""
    paths = changed_paths(message)
    out = ""
    given = {shares.key(n) for n in now}  # a setting may spell a name `testsnote` or `tests_note`
    for name, (kind, note) in NOTES.items():
        if shares.key(name) in given and shares.on(name, now, data) and any(kind.search(p) for p in paths):
            out += "\n\n" + note
    return out
