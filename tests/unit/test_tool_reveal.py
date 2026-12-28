import datetime
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent import tools as tools_mod
from strataagent.artifacts import ArtifactRef
from strataagent.review import reveal
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec


def _spec(name: str, text: str = "Does a thing. More detail follows here.", **kw: Any) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=text,
        parameters={"type": "object", "properties": {"x": {"type": "string"}}},
        handler=lambda _c, _a: ToolResult(text=f"{name} ran"),
        **kw,
    )


def _ctx(db_session: Session) -> ToolContext:
    return ToolContext(session=db_session, run_id=1)


def test_brief_is_shown_on_every_turn_and_the_full_text_comes_once(db_session: Session) -> None:
    g = ToolGroup([_spec("A", "Full text of A.", brief="short A"), _spec("B")])
    offered = g.advertised_schemas()
    assert offered[0]["function"]["description"] == "short A"
    ctx = _ctx(db_session)
    first = g.execute(ctx, "A", {})
    assert "A ran" in first.text
    assert "Full text of A." in first.text
    assert "Full text" not in g.execute(ctx, "A", {}).text
    assert g.advertised_schemas() == offered  # the tool list is the same whatever was called


def test_parse_and_apply() -> None:
    assert reveal.parse("run_python=brief, History=Brief") == {"run_python": "brief", "History": "brief"}
    # A value kept from when a tool could be hidden until asked for: the tool is offered briefly instead.
    assert reveal.canonical("b=brief;a=deferred") == "a=brief,b=brief"
    for bad in ("History", "History=x", "=brief"):
        with pytest.raises(ValueError, match="review_tool_reveal"):
            reveal.parse(bad)
    done = ToolSpec(
        name="Complete",
        description="End.",
        parameters={"type": "object", "properties": {}},
        handler=lambda _c, _a: ToolResult(text="x"),
        use="finish",
    )
    g = reveal.apply(
        [_spec("ReadFile"), _spec("History"), _spec("run_python"), done],
        {"history": "brief", "RunPython": "brief", "Complete": "brief", "NotOffered": "brief"},
    )
    shown = {t["function"]["name"]: t["function"]["description"] for t in g.advertised_schemas()}
    full = "Does a thing. More detail follows here."
    assert shown == {"ReadFile": full, "History": "Does a thing.", "run_python": "Does a thing.", "Complete": "End."}
    assert reveal.brief_of(_spec("Z", "x" * 300)).endswith("...")
    assert reveal.brief_of(_spec("Z")) == "Does a thing."


def test_a_long_first_result_still_carries_the_full_description(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = ArtifactRef(
        sha256="0" * 64,
        kind="tool_output",
        media_type="text/plain",
        size_bytes=100,
        created=datetime.datetime.now(datetime.UTC),
    )

    def fake_store(*_a: Any, **_k: Any) -> ArtifactRef:
        return ref

    monkeypatch.setattr(tools_mod, "store_text", fake_store)
    long = ToolSpec(
        name="L",
        description="Full text of L.",
        parameters={"type": "object", "properties": {}},
        handler=lambda _c, _a: ToolResult(text="x\n" * 50),
        brief="short L",
    )
    g = ToolGroup([long], max_result_chars=20)
    out = g.execute(_ctx(db_session), "L", {})
    assert out.artifacts
    assert "Full text of L." in out.text
