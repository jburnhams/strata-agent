"""A review of a head that was pushed past is told to stop and its ending is marked cut (review/interrupt.py)."""

from types import SimpleNamespace
from typing import Any, cast

from strataagent.review import interrupt
from strataagent.review.github import ReviewGitHub
from strataagent.tools import ToolContext, ToolResult, ToolSpec


class FakeGh:
    def __init__(self, head: str) -> None:
        self.head = head
        self.reads = 0

    def pull(self, repo: str, number: int) -> Any:
        self.reads += 1
        if self.head == "boom":
            raise RuntimeError("down")
        return SimpleNamespace(head_sha=self.head)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def spec(name: str, result: ToolResult) -> ToolSpec:
    return ToolSpec(name=name, description="", parameters={}, handler=lambda ctx, args: result)


CTX = cast(ToolContext, None)


def watched(gh: FakeGh, clock: Clock, *tools: ToolSpec) -> list[ToolSpec]:
    return interrupt.watch_head(list(tools), cast(ReviewGitHub, gh), "o/r", 1, "a" * 40, every_s=20, clock=clock)


def test_nothing_changes_while_the_head_is_the_one_reviewed() -> None:
    gh, clock = FakeGh("a" * 40), Clock()
    (tool,) = watched(gh, clock, spec("Read", ToolResult(text="body")))
    clock.t = 30
    assert tool.handler(CTX, {}).text == "body"


def test_once_the_head_moved_results_carry_the_note_and_the_ending_is_cut() -> None:
    gh, clock = FakeGh("b" * 40), Clock()
    read, end = watched(
        gh,
        clock,
        spec("Read", ToolResult(text="body")),
        spec("Complete", ToolResult(text="ok", ending_payload={"status": "done"})),
    )
    clock.t = 21
    assert "pushed to" in read.handler(CTX, {}).text
    ended = end.handler(CTX, {})
    assert ended.ending_payload == {"status": "done", "cut": True, "cut_head": "b" * 40}


def test_the_head_is_read_at_most_every_interval_and_an_error_is_not_decorated() -> None:
    gh, clock = FakeGh("a" * 40), Clock()
    ok, bad = watched(gh, clock, spec("Read", ToolResult(text="x")), spec("Bad", ToolResult(text="no", is_error=True)))
    ok.handler(CTX, {})
    ok.handler(CTX, {})
    assert gh.reads == 0
    clock.t = 25
    gh.head = "c" * 40
    assert bad.handler(CTX, {}).text == "no"  # an error says what failed, not the note
    assert gh.reads == 1
    assert "pushed to" in ok.handler(CTX, {}).text
    ok.handler(CTX, {})
    assert gh.reads == 1  # once seen, it is not read again


def test_a_failed_read_of_the_head_says_nothing_moved() -> None:
    assert interrupt.moved(cast(ReviewGitHub, FakeGh("boom")), "o/r", 1, "a" * 40) == ""
