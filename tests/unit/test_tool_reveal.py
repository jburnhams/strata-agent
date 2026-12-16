import datetime
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent import tools as tools_mod
from strataagent.artifacts import ArtifactRef
from strataagent.review import reveal
from strataagent.tools import ToolContext, ToolGroup, ToolOverride, ToolResult, ToolSpec, make_reveal_tool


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


def _names(g: ToolGroup) -> list[str]:
    return [s["function"]["name"] for s in g.advertised_schemas()]


def test_brief_shown_until_first_use_then_full_once(db_session: Session) -> None:
    g = ToolGroup([_spec("A", "Full text of A.", brief="short A")])
    assert g.advertised_schemas()[0]["function"]["description"] == "short A"
    first = g.execute(_ctx(db_session), "A", {})
    assert "A ran" in first.text
    assert "Full text of A." in first.text
    assert g.advertised_schemas()[0]["function"]["description"] == "Full text of A."
    assert "Full text" not in g.execute(_ctx(db_session), "A", {}).text


def test_deferred_hidden_revealed_on_request(db_session: Session) -> None:
    g = ToolGroup([_spec("A"), _spec("B", brief="the B tool")], overrides={"B": ToolOverride(visibility="deferred")})
    ask = make_reveal_tool(g)
    assert ask is not None
    assert "B: the B tool" in ask.description
    g.add(ask)
    assert _names(g) == ["A", "RevealTools"]
    out = g.execute(_ctx(db_session), "RevealTools", {"names": ["B", "nope"]})
    assert "B:" in out.text
    assert "nope: already available or unknown" in out.text
    assert _names(g) == ["A", "B", "RevealTools"]
    assert g.execute(_ctx(db_session), "RevealTools", {"name": "B"}).text.startswith("B: already")
    assert g.execute(_ctx(db_session), "RevealTools", {}).is_error


def test_calling_a_deferred_tool_loads_it_and_says_how(db_session: Session) -> None:
    g = ToolGroup([_spec("B")], overrides={"B": ToolOverride(visibility="deferred")})
    out = g.execute(_ctx(db_session), "B", {})
    assert out.is_error
    assert "now" in out.text
    assert "Parameters" in out.text
    assert _names(g) == ["B"]
    assert not g.execute(_ctx(db_session), "B", {}).is_error


def test_a_result_can_reveal_a_tool_by_condition(db_session: Session) -> None:
    maker = ToolSpec(
        name="Make",
        description="Makes.",
        parameters={"type": "object", "properties": {}},
        handler=lambda _c, _a: ToolResult(text="made", reveal=["Read"]),
    )
    g = ToolGroup([maker, _spec("Read")], overrides={"Read": ToolOverride(visibility="deferred")})
    assert _names(g) == ["Make"]
    g.execute(_ctx(db_session), "Make", {})
    assert _names(g) == ["Make", "Read"]
    assert make_reveal_tool(ToolGroup([_spec("A")])) is None


def test_parse_and_apply() -> None:
    assert reveal.parse("run_python=brief, History=Deferred") == {"run_python": "brief", "History": "deferred"}
    assert reveal.canonical("b=brief;a=deferred") == "a=deferred,b=brief"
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
        {"history": "deferred", "RunPython": "brief", "Complete": "deferred"},
    )
    assert _names(g) == ["ReadFile", "run_python", "Complete", "RevealTools"]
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
