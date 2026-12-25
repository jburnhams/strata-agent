from typing import Any

from strataagent.builtins import keel_builtin_tools
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, with_many


def _echo(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    if args.get("key") == "bad":
        return ToolResult(text="Error: no such key.", is_error=True)
    return ToolResult(text=f"{args.get('key')}={args.get('value', '')}", image_refs=[str(args.get("key"))])


def _spec(*, read_only: bool = True) -> ToolSpec:
    return ToolSpec(
        name="Look",
        description="Look.",
        parameters={
            "type": "object",
            "properties": {"key": {"type": "string"}, "value": {"type": "string"}},
            "required": ["key"],
        },
        handler=_echo,
        read_only=read_only,
    )


def _ctx() -> ToolContext:
    return None  # type: ignore[return-value]  # the echo handler never reads it


def test_one_item_is_asked_as_before() -> None:
    many = with_many(_spec(), "keys", ("key",))
    assert many.handler(_ctx(), {"key": "a"}).text == "a="
    assert many.parameters["required"] == []


def test_several_items_answer_together_and_one_bad_item_does_not_fail_the_call() -> None:
    got = with_many(_spec(), "keys", ("key",)).handler(_ctx(), {"keys": ["a", "bad"], "value": "v"})
    assert got.text == "## 1. a\na=v\n\n## 2. bad\nError: no such key."
    assert got.image_refs == ["a"]
    assert not got.is_error


def test_all_bad_fails_and_both_forms_together_are_all_run() -> None:
    many = with_many(_spec(), "keys", ("key",))
    assert many.handler(_ctx(), {"keys": ["bad"]}).is_error
    assert "## 2. b" in many.handler(_ctx(), {"key": "a", "keys": ["b"]}).text


def test_objects_and_the_limit() -> None:
    many = with_many(_spec(), "items", ("key", "value"), limit=2)
    assert many.handler(_ctx(), {"items": [{"key": "a", "value": "1"}]}).text == "## 1. a, 1\na=1"
    assert many.handler(_ctx(), {"items": ["a"]}).is_error
    assert "at most 2" in many.handler(_ctx(), {"items": [{}, {}, {}]}).text


def test_only_tools_safe_side_by_side_are_named_parallel() -> None:
    names = ToolGroup(keel_builtin_tools()).parallel_names()
    assert {"Read", "Grep", "ReportProblem", "Retrospect"} <= set(names)
    assert ToolGroup([ToolSpec("Plain", "Plain.", {"type": "object"}, _echo)]).parallel_names() == ["Plain"]
    writes = _spec(read_only=False)
    assert ToolGroup([writes]).parallel_names() == []
