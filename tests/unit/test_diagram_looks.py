"""Unit tests for the named looks: palette quality, lenient lookup, brief integration, helpers, scoring."""

import json
from pathlib import Path
from typing import Any

import pytest
from diagram_support import AuthorAndJudge, make_brief, results, run
from sqlalchemy.orm import Session

from strataagent.diagrams import fidelity, looks
from strataagent.diagrams.brief import DiagramBrief
from strataagent.llm import LlmToolCall


def call(i: int, name: str, **args: Any) -> LlmToolCall:
    return LlmToolCall(id=f"c{i}", name=name, arguments=args)


@pytest.mark.parametrize("look", list(looks.LOOKS.values()), ids=list(looks.LOOKS))
def test_every_look_reads_well_ink_on_ground_and_the_better_text_colour_on_every_fill(look: looks.Look):
    pal = look.palette
    assert looks.contrast(pal["ink"], pal["ground"]) >= 7
    for role, hexval in pal.items():
        if role in {"ink", "line", "ground", "paper"}:
            continue
        assert looks.contrast(looks.text_on(hexval, pal), hexval) >= 4.5, role


@pytest.mark.parametrize("look", list(looks.LOOKS.values()), ids=list(looks.LOOKS))
def test_the_hues_of_a_look_share_lightness_and_chroma_and_neutrals_are_tinted(look: looks.Look):
    pal = look.palette
    bases = [
        r for r in pal if r.rsplit("-", 1)[-1] not in {"light", "dark"} and r not in {"ink", "line", "ground", "paper"}
    ]
    assert len(bases) >= 4
    for r in bases:
        assert {f"{r}-light", f"{r}-dark"} <= pal.keys()
    # no two base colours are close enough to be taken for one another
    for i, a in enumerate(bases):
        for b in bases[i + 1 :]:
            assert looks.distance(pal[a], pal[b]) > 6, (a, b)
    # the neutrals lean to a hue: not all three channels equal
    for r in ("ground", "ink"):
        c = pal[r].lstrip("#")
        assert len({c[0:2], c[2:4], c[4:6]}) > 1


def test_looks_are_found_leniently_and_an_unknown_one_lists_the_looks():
    assert looks.resolve("Child Vivid").name == "child-vivid"
    assert looks.resolve("kids").name == "child-vivid"
    assert looks.resolve("TEXTBOOK").name == "educational"
    assert looks.resolve("soft_pastel").name == "soft-pastel"
    with pytest.raises(ValueError, match=r"unknown look 'gothic'.*child-vivid.*educational"):
        looks.resolve("gothic")


def test_a_brief_with_a_look_gets_its_ground_and_palette_and_its_own_colours_win():
    b = make_brief(look="fun", palette={"ink": "#101010", "extra": "#123456"}, labels=["hen"])
    assert b.look == "child-vivid"
    assert b.background == looks.LOOKS["child-vivid"].ground
    assert b.palette["ink"] == "#101010"
    assert b.palette["extra"] == "#123456"
    assert b.palette["blue-light"] == looks.LOOKS["child-vivid"].palette["blue-light"]
    own = make_brief(look="educational", background="#fafafa")
    assert own.background == "#fafafa"


def test_a_bad_look_in_a_brief_is_refused_with_the_list():
    with pytest.raises(ValueError, match="unknown look"):
        make_brief(look="gothic")


def test_the_author_reads_the_look_and_the_judge_and_scorer_are_given_it_to_mark():
    b = make_brief(look="child-vivid")
    text = b.to_text()
    assert "Look: child-vivid" in text
    assert "thick (3 to 4 px)" in text
    assert any(r.startswith("Look to match: child-vivid") for r in b.rubric())
    assert "Look" not in make_brief().to_text()


def test_with_look_replaces_the_palette_or_adds_to_it():
    b = make_brief()
    swapped = b.with_look("child")
    assert swapped.look == "child-vivid"
    assert "barn" not in swapped.palette
    assert swapped.background == looks.LOOKS["child-vivid"].palette["ground"]
    kept = b.with_look("educational", replace_palette=False)
    assert kept.palette["barn"] == "#b04030"
    assert "green" in kept.palette


def test_a_colour_outside_the_palette_is_refused_with_the_nearest_one():
    b = make_brief(look="child-vivid", palette={})
    near = looks.LOOKS["child-vivid"].palette["blue"]
    assert looks.nearest("#60aefd", b.palette) == ("blue", near)
    hint = b.nearest_hint("#60aefd")
    assert "Nearest palette colour: blue" in hint
    assert make_brief(palette={}).nearest_hint("#60aefd") == ""
    assert b.palette_text().startswith("roles ")
    assert "barn #b04030" in make_brief().palette_text()


def test_text_on_picks_the_readable_of_ink_and_paper():
    pal = looks.LOOKS["child-vivid"].palette
    assert looks.text_on(pal["blue-dark"], pal) == pal["paper"]
    assert looks.text_on(pal["yellow"], pal) == pal["ink"]
    assert looks.text_on("#abc", {}) == "#000000"


def test_hex_helpers_round_trip_and_oklab_distance_is_zero_for_the_same_colour():
    assert looks.oklch_hex(1.0, 0.0, 0) == "#ffffff"
    assert looks.oklch_hex(0.0, 0.0, 0) == "#000000"
    assert looks.distance("#abc", "#aabbcc") == pytest.approx(0, abs=1e-9)
    assert looks.distance("#ff0000", "#00ff00") > 20
    assert looks.contrast("#fff", "#000") == pytest.approx(21)


def test_the_look_adds_a_scored_item_and_the_scorer_must_answer_it():
    b = make_brief(look="educational")
    assert "look: educational" in fidelity.task_text(b)
    answer: dict[str, Any] = {
        "requirements": [{"score": 8, "flaw": ""}, {"score": 8, "flaw": ""}],
        "composition": {"score": 8, "flaw": ""},
        "style": {"score": 8, "flaw": ""},
        "polish": {"score": 8, "flaw": ""},
    }
    with pytest.raises(ValueError, match="look needs a score"):
        fidelity.parse(json.dumps(answer), b)
    answer["look"] = {"score": 5, "flaw": "outlines are thick"}
    got = fidelity.parse(json.dumps(answer), b)
    assert got.look["look"] == 0.5
    assert any("look: outlines are thick" in f for f in got.flaws)
    plain = fidelity.parse(json.dumps({k: v for k, v in answer.items() if k != "look"}), make_brief())
    assert "look" not in plain.look


def test_code_in_the_drawing_can_read_the_palette_and_ask_for_colours(db_session: Session, tmp_path: Path):
    from strataagent import sandbox

    if not sandbox.RUNNERS["monty"].available():
        pytest.skip("host functions need the Monty sandbox")
    code = "[len(palette()), colour('Blue Light'), colour('#60aefd'), text_colour('blue-dark'), text_colour('yellow')]"
    bad = "colour('mauve')"
    b = make_brief(look="child-vivid", palette={}, labels=["hen", "barn"])
    client = AuthorAndJudge([], [[call(1, "run_python", code=code)], [call(2, "run_python", code=bad)]])
    res = run(db_session, tmp_path, client, brief=b, arm="svg", max_turns=3)
    texts = [str(r["text"]) for r in results(db_session, res.run.id)]
    pal = looks.LOOKS["child-vivid"].palette
    assert pal["blue-light"] in texts[0]
    assert pal["blue"] in texts[0]
    assert "No palette role 'mauve'" in texts[1]
    with pytest.raises(ValueError, match="unknown look"):
        DiagramBrief.model_validate({**b.model_dump(), "look": "nope"})
