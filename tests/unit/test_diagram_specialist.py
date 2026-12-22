"""Unit tests for the specialist drawing aid: fitting a model's SVG into a box and palette, and the `specialist_part` tool."""

import json
from pathlib import Path
from typing import Any

import pytest
from diagram_support import AuthorAndJudge, make_brief, results, run
from sqlalchemy.orm import Session

from strataagent.diagrams import profiles, specialist, svg_harness
from strataagent.llm import LlmToolCall

RAW = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
    "<title>hen</title><style>.a{fill:red}</style>"
    '<g id="body"><rect id="r" x="0" y="0" width="100" height="50" fill="#b14030" class="a"/>'
    '<circle cx="10" cy="10" r="5" style="fill: rgb(240, 224, 192); stroke:#000; stroke-width:2"/>'
    '<path d="M0 0 L5 5"/><text x="1" y="1">hen</text></g></svg>'
)


def call(i: int, name: str, **args: Any) -> LlmToolCall:
    return LlmToolCall(id=f"c{i}", name=name, arguments=args)


def test_fit_scales_centres_snaps_colours_and_drops_text_and_ids():
    brief = make_brief()
    xml, shapes = specialist.fit(RAW, "hen", (10, 20, 200, 200), brief)
    assert shapes == 3
    assert xml.startswith('<g id="hen" transform="translate(10.00 70.00) scale(2.0000)">')
    assert "<text" not in xml
    assert "<title" not in xml
    assert "<style" not in xml
    assert "class=" not in xml
    assert 'id="hen__1"' in xml
    assert 'id="hen__3"' in xml
    assert 'id="body"' not in xml
    allowed = brief.palette_values()
    import re

    for colour in re.findall(r'(?:fill|stroke)="(#[0-9a-f]{6})"', xml):
        assert colour in allowed, colour
    # the path with no fill would paint black: it takes the ink
    assert f'fill="{brief.palette["ink"]}"' in xml
    assert 'stroke-width="2"' in xml


def test_fit_leaves_colours_alone_when_the_brief_has_no_palette_and_reads_width_height():
    brief = make_brief(palette={})
    raw = '<svg width="40" height="20"><rect width="40" height="20" fill="#123456"/></svg>'
    xml, _ = specialist.fit(raw, "hen", (0, 0, 80, 80), brief)
    assert 'fill="#123456"' in xml
    assert "scale(2.0000)" in xml
    assert "translate(0.00 20.00)" in xml


def test_fit_refuses_what_cannot_be_used_in_words():
    brief = make_brief()
    with pytest.raises(ValueError, match="not well-formed"):
        specialist.fit("<svg><rect></svg>", "hen", (0, 0, 10, 10), brief)
    with pytest.raises(ValueError, match="drew no shapes"):
        specialist.fit('<svg viewBox="0 0 1 1"><text>x</text></svg>', "hen", (0, 0, 10, 10), brief)
    with pytest.raises(ValueError, match="positive width"):
        specialist.fit(RAW, "hen", (0, 0, 0, 10), brief)


def test_unreadable_colours_become_the_ink_and_none_stays_none():
    brief = make_brief()
    assert specialist._snap("none", brief) == "none"
    assert specialist._snap("transparent", brief) == "none"
    assert specialist._snap("url(#g)", brief) == "url(#g)"
    assert specialist._snap("goldenrod", brief) == brief.palette["ink"]
    assert specialist._snap("#B04030", brief) == "#b04030"
    assert specialist._snap("#abc", make_brief(palette={})) == "#abc"


def test_ask_sends_the_role_params_and_runner_is_the_models_client(monkeypatch):
    seen: list[Any] = []

    def fake(role: str, params: dict[str, Any], app: str, **kw: Any) -> dict[str, Any]:
        seen.append((role, params, app, kw))
        return {"svg": RAW}

    got = specialist.ask("a hen", model="m", run=fake, size=(300, 200))
    assert got == {"svg": RAW}
    assert seen == [
        (
            "svg-draw",
            {"prompt": "a hen", "width": 300, "height": 200},
            "strata-agent",
            {"priority": "high", "model": "m", "timeout": 900},
        )
    ]
    from strata_python.clients import models

    assert specialist.runner() is models.run


def test_the_specialist_profile_offers_the_tool_and_the_prompt_says_so():
    p = profiles.get("monty_specialist")
    assert profiles.offers(p, "specialist_part")
    assert not profiles.offers(profiles.get("monty_xml"), "specialist_part")
    assert "specialist_part" in svg_harness.system_prompt(p)
    assert "specialist_part" not in svg_harness.system_prompt(profiles.get("monty_xml"))
    assert "monty_specialist" not in profiles.LADDER


def test_the_tool_returns_a_fitted_part_and_refuses_in_words(db_session: Session, tmp_path: Path, monkeypatch):
    asked: list[Any] = []

    def fake_run(role: str, params: dict[str, Any], app: str, **kw: Any) -> dict[str, Any]:
        asked.append(params["prompt"])
        return {"svg": RAW, "model": "m1", "seconds": 1.2}

    monkeypatch.setattr(specialist, "runner", lambda *_: fake_run)
    client = AuthorAndJudge(
        [],
        [
            [call(1, "specialist_part", id="hen", x=10, y=20, w=100, h=80)],
            [call(2, "specialist_part", id="cow", x=1, y=1, w=5, h=5)],
            [call(3, "specialist_part", id="hen", x="a")],
            [call(4, "specialist_part", id="hen", what="a hen", x=0, y=0, w=50, h=50, model="m2")],
        ],
    )
    res = run(db_session, tmp_path, client, arm="svg", profile="monty_specialist", max_turns=5)
    t = [str(r["text"]) for r in results(db_session, res.run.id)]
    ok = json.loads(t[0])
    assert ok["id"] == "hen"
    assert ok["xml"].startswith('<g id="hen"')
    assert ok["shapes"] == 3
    assert ok["model"] == "m1"
    assert "set_part" in ok["next"]
    assert asked[0] == "a small cream hen"  # the element's own words by default
    assert "not a brief element" in t[1]
    assert "barn" in t[1]
    assert "x, y, w, h" in t[2]
    assert json.loads(t[3])["id"] == "hen"
    assert asked[1] == "a hen"


def test_a_failing_or_oversized_specialist_is_reported_not_raised(db_session: Session, tmp_path: Path, monkeypatch):
    state = {"n": 0}

    def fake_run(role: str, params: dict[str, Any], app: str, **kw: Any) -> dict[str, Any]:
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("service down")
        big = "".join(f'<path d="M{i} {i} L{i + 1} {i + 2}" fill="#b04030"/>' for i in range(400))
        return {"svg": f'<svg viewBox="0 0 10 10">{big}</svg>'}

    monkeypatch.setattr(specialist, "runner", lambda *_: fake_run)
    client = AuthorAndJudge(
        [],
        [
            [call(1, "specialist_part", id="hen", x=0, y=0, w=50, h=50)],
            [call(2, "specialist_part", id="hen", x=0, y=0, w=50, h=50)],
        ],
    )
    res = run(db_session, tmp_path, client, arm="svg", profile="monty_specialist", max_turns=3)
    t = [str(r["text"]) for r in results(db_session, res.run.id)]
    assert "could not draw 'hen': service down" in t[0]
    assert "Draw it yourself" in t[0]
    assert "more than the 6000 you can place" in t[1]


ACTIVE = (
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10" onload="x()">'
    '<defs><linearGradient id="g1"><stop offset="0" stop-color="#b04030" onmouseover="y()"/></linearGradient>'
    '<clipPath id="cp"><rect id="cr" width="5" height="5"/></clipPath></defs>'
    '<a href="javascript:alert(1)"><rect id="a" width="4" height="4" fill="url(#g1)" onclick="z()"/></a>'
    '<rect id="b" width="4" height="4" fill="url(#gone)" clip-path="url(#cp)"/>'
    '<use id="u1" href="#a"/><use id="u2" xlink:href="https://evil.example/s.svg#a"/>'
    '<script>alert(1)</script><image href="https://evil.example/x.png"/></svg>'
)


def test_fit_keeps_only_drawing_elements_and_attributes_and_remaps_references():
    brief = make_brief()
    xml, shapes = specialist.fit(ACTIVE, "hen", (0, 0, 100, 100), brief)
    for bad in (
        "onload",
        "onclick",
        "onmouseover",
        "javascript",
        "evil.example",
        "<script",
        "<image",
        "<a ",
        "xlink",
        "u2",
    ):
        assert bad not in xml, bad
    # the gradient and clip path keep working under their new names; a paint that points nowhere is dropped
    import re

    ids = set(re.findall(r'id="([^"]+)"', xml))
    for ref in re.findall(r'url\(#([^)]+)\)|href="#([^"]+)"', xml):
        assert (ref[0] or ref[1]) in ids
    assert 'fill="url(#hen__d' in xml
    assert "url(#gone)" not in xml
    assert 'clip-path="url(#hen__d' in xml
    assert shapes == 3  # the clip path's rect and rects a and b
    assert 'href="#hen__2"' in xml  # the use of `a` follows its new id


def test_a_drawing_with_a_doctype_or_entity_is_refused_before_it_is_parsed():
    bomb = '<!DOCTYPE svg [<!ENTITY a "aaaa">]><svg viewBox="0 0 1 1"><rect width="1" height="1"/></svg>'
    with pytest.raises(ValueError, match="DOCTYPE or ENTITY"):
        specialist.fit(bomb, "hen", (0, 0, 10, 10), make_brief())


def test_an_unknown_look_on_the_command_line_blames_the_look_not_a_brief(tmp_path: Path):
    from strataagent import cli

    brief = tmp_path / "b.json"
    brief.write_text(make_brief().model_dump_json())
    with pytest.raises(SystemExit, match=r"--look: unknown look 'gothic'"):
        cli.main(["diagram-arms", str(brief), "--look", "gothic"])


def test_text_colour_works_without_a_palette_and_asks_for_a_hex_there(db_session: Session, tmp_path: Path):
    from strataagent import sandbox

    if not sandbox.RUNNERS["monty"].available():
        pytest.skip("host functions need the Monty sandbox")
    client = AuthorAndJudge(
        [],
        [
            [call(1, "run_python", code="[text_colour('#ffffff'), text_colour('#101010')]")],
            [call(2, "run_python", code="text_colour('blue')")],
        ],
    )
    res = run(
        db_session, tmp_path, client, brief=make_brief(palette={}), arm="svg", profile="monty_specialist", max_turns=3
    )
    t = [str(r["text"]) for r in results(db_session, res.run.id)]
    assert "#000000" in t[0]
    assert "#ffffff" in t[0]
    assert "no palette: give a hex colour" in t[1]
