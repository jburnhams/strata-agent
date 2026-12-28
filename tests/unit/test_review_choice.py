import pytest

from strataagent import settings
from strataagent.review import choice, pipeline, shares
from strataagent.review.pipeline import ReviewRuntime
from strataagent.tools import ToolResult, ToolSpec


def test_split_and_canonical() -> None:
    assert choice.split("a=1 | b=2|") == ["a=1", "b=2", ""]
    assert choice.split("x") == ["x"]
    assert choice.canonical("History=50|", shares.canonical) == "History=50|"
    with pytest.raises(ValueError, match="review_tool_shares"):
        choice.canonical("History=50|bad", shares.canonical)


def test_pick_is_stable_equal_and_independent_per_option() -> None:
    n = 3000
    picks = [choice.index(3, {"repo": "o/r", "number": i}, "k") for i in range(n)]
    assert picks == [choice.index(3, {"repo": "o/r", "number": i}, "k") for i in range(n)]
    for i in range(3):
        assert 800 < picks.count(i) < 1200
    other = [choice.index(3, {"repo": "o/r", "number": i}, "other") for i in range(n)]
    assert picks != other
    assert choice.index(1, {"repo": "o/r", "number": 1}, "k") == 0
    assert choice.pick(["only"], {"repo": "o/r", "number": 1}, "k") == "only"


def test_settings_accept_alternatives_and_reject_bad_ones() -> None:
    assert settings._tool_reveal("run_python=brief|") == "run_python=brief|"  # pyright: ignore[reportPrivateUsage]
    assert settings._tool_shares("History=50 | run_python=10") == "History=50|run_python=10"  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(ValueError, match="review_tool_reveal"):
        settings._tool_reveal("run_python=brief|History")  # pyright: ignore[reportPrivateUsage]


def test_runtime_uses_the_drawn_alternative() -> None:
    rt = ReviewRuntime.__new__(ReviewRuntime)
    rt.tool_shares = {"a": 1}
    rt.tool_reveal = {}
    rt.tool_shares_alts = [{"History": 100}, {"History": 0}]
    rt.tool_reveal_alts = [{}, {"run_python": "brief"}]
    seen = {
        (
            str(pipeline.shares_for(rt, {"repo": "o/r", "number": n})),
            str(pipeline.reveal_for(rt, {"repo": "o/r", "number": n})),
        )
        for n in range(200)
    }
    assert {s for s, _ in seen} == {"{'History': 100}", "{'History': 0}"}
    assert {r for _, r in seen} == {"{}", "{'run_python': 'brief'}"}
    rt.tool_shares_alts = []
    rt.tool_reveal_alts = []
    assert pipeline.shares_for(rt, {"repo": "o/r", "number": 1}) == {"a": 1}
    assert pipeline.reveal_for(rt, {"repo": "o/r", "number": 1}) == {}


def test_the_review_stage_group_applies_the_drawn_staging() -> None:
    def spec(name: str) -> ToolSpec:
        return ToolSpec(
            name=name,
            description="Does a thing. More.",
            parameters={"type": "object", "properties": {}},
            handler=lambda _c, _a: ToolResult(text="ok"),
        )

    rt = ReviewRuntime.__new__(ReviewRuntime)
    rt.tool_reveal = {}
    rt.tool_reveal_alts = [{}, {"History": "brief"}]
    seen: set[tuple[str, ...]] = set()
    for n in range(100):
        group = pipeline.group_of(rt, [spec("ReadFile"), spec("History")], {"repo": "o/r", "number": n})
        seen.add(tuple(s["function"]["description"] for s in group.advertised_schemas()))
    assert seen == {("Does a thing. More.", "Does a thing. More."), ("Does a thing. More.", "Does a thing.")}
