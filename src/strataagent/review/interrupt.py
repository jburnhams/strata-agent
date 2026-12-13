"""Stopping a review whose pull request was pushed to, without throwing away what it has read.

A review of a head that is no longer the PR's head cannot be posted, and the next review will be of the new head. Finishing it is wasted
time (a large PR's reviewers took half an hour), but what it has read and found is not: the next review carries its findings and, for a single
reviewer, its conversation (`followup.py`). So when a tool call finds the head moved, the result tells the reviewer to finish now with what it
has, and the `Complete` that ends it is marked `cut` so the next review knows the earlier one did not read everything. A group reviewer that has
not started when the head moves is skipped (`moved`), and its files are recorded as unreviewed.

The head is read at most every `every_s` seconds (one GitHub call), after a tool ran."""

import dataclasses
import logging
import time
from collections.abc import Callable
from typing import Any

from strataagent.review.github import ReviewGitHub
from strataagent.tools import ToolContext, ToolResult, ToolSpec

log = logging.getLogger(__name__)

WATCH_EVERY_S = 20.0

NOTE = (
    "\n\n[The pull request was pushed to while you were reviewing: its head is now {head}, so a review of this one cannot be posted and the "
    "next review starts from your work. Do not read further. Call Complete now with status 'done': the findings you have checked so far, "
    "and in `summary` say which files or areas you had not got to.]"
)


def moved(gh: ReviewGitHub, repo: str, number: int, head: str) -> str:
    """The PR's head when it is not `head` (the review is of an old head), else ''. A read that fails says nothing moved."""
    try:
        now = gh.pull(repo, number).head_sha
    except Exception as e:
        log.warning("could not read %s#%s to see whether it was pushed to: %s", repo, number, e)
        return ""
    return now if now != head else ""


def watch_head(
    tools: list[ToolSpec],
    gh: ReviewGitHub,
    repo: str,
    number: int,
    head: str,
    *,
    every_s: float = WATCH_EVERY_S,
    clock: Callable[[], float] = time.monotonic,
) -> list[ToolSpec]:
    """The same tools; once the head has moved each result carries `NOTE`, and the review's ending is marked `cut`."""
    last = clock()
    seen: list[str] = []  # the new head, once it has been seen

    def check() -> None:
        nonlocal last
        now = clock()
        if seen or now - last < every_s:
            return
        last = now
        if new := moved(gh, repo, number, head):
            seen.append(new)

    def wrap(spec: ToolSpec) -> ToolSpec:
        inner = spec.handler

        def handler(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
            result = inner(ctx, args)
            check()
            if not seen:
                return result
            if result.ending_payload is not None:  # the review ends: say it was cut short
                return dataclasses.replace(
                    result, ending_payload={**result.ending_payload, "cut": True, "cut_head": seen[0]}
                )
            if result.is_error:
                return result
            return dataclasses.replace(result, text=result.text + NOTE.format(head=seen[0][:8]))

        return dataclasses.replace(spec, handler=handler)

    return [wrap(t) for t in tools]
