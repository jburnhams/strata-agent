"""Unit tests for the diagram task: the brief, the render-based checks, the judge without a reference, and the loop."""

import json
from pathlib import Path
from typing import Any

import pytest
from diagram_support import (
    FIRST,
    FONT,
    AuthorAndJudge,
    call,
    complete,
    label,
    make_brief,
    rect,
    results,
    run,
    shape,
    text,
)
from sqlalchemy.orm import Session
from strata_python.svg import Drawing, Shape

from strataagent import artifacts, cli, engine, llm, settings, store, worker
from strataagent.diagrams import checks, fonts, harness
from strataagent.diagrams.brief import DiagramBrief, Relation
from strataagent.models import AgentRun


def _good() -> Drawing:
    d = Drawing(width=300, height=160, background="#ffffff", font_family="Silkscreen")
    d.add(rect("barn", 170, 40, 100, 80, "#b04030"))
    d.add(rect("hen", 40, 80, 40, 40, "#f0e0c0"))
    d.add(label("hen_label", "hen", 40, 140))
    d.add(label("barn_label", "barn", 190, 140))
    return d


# --- the brief ---


def test_a_brief_checks_itself():
    b = make_brief()
    assert b.criteria() == ["The hen is smaller than the barn", "Both are labelled"]
    assert "[barn] a red barn" in b.rubric()
    assert "hen is left of barn" in b.rubric()
    assert "Colours you may use" in b.to_text()


@pytest.mark.parametrize(
    ("over", "match"),
    [
        ({"requirements": []}, "at least one requirement"),
        ({"requirements": ["a", "a"]}, "must differ"),
        ({"elements": [{"id": "x", "what": "w"}, {"id": "x", "what": "w"}]}, "Element ids must differ"),
        ({"relations": [{"a": "hen", "relation": "left_of", "b": "cow"}]}, "not an element"),
        ({"relations": [{"a": "hen", "relation": "left_of", "b": "hen"}]}, "twice"),
        ({"palette": {"ground": "green"}}, "hex colour"),
        ({"width": 5}, "width and height"),
        ({"elements": [{"id": "1bad", "what": "w"}]}, "must start with a letter"),
    ],
)
def test_a_brief_that_cannot_be_drawn_is_refused(over: dict[str, Any], match: str):
    with pytest.raises(ValueError, match=match):
        make_brief(**over)


# --- checks measured on the render ---


def test_a_good_drawing_passes_every_check():
    rep = checks.check_drawing(_good(), make_brief(), [FONT])
    assert rep.ok, rep.problems
    assert rep.relations[0].holds
    assert rep.boxes["hen"] == (40.0, 80.0, 80.0, 120.0)


def test_a_label_without_a_font_draws_nothing_and_is_said_so():
    rep = checks.check_drawing(_good(), make_brief(), [])
    assert any("draws nothing" in p and "font" in p for p in rep.problems)


def test_missing_elements_labels_and_words_are_each_named():
    d = Drawing(width=300, height=160, font_family="Silkscreen")
    d.add(rect("barn", 170, 40, 100, 80, "#b04030"))
    d.add(label("note", "cow", 10, 20))
    rep = checks.check_drawing(d, make_brief(), [FONT])
    text = " ".join(rep.problems)
    assert rep.missing == ["hen"]
    assert "Elements not drawn yet: hen" in text
    assert "'cow'" in text
    assert "not in the brief's labels" in text
    assert "Labels not drawn yet: hen; barn" in text
    # A relation with a missing end is not reported on its own.
    assert not rep.relations


def test_the_palette_is_enforced_on_fill_stroke_and_scatter_points():
    d = _good()
    d.shapes[1] = d.shapes[1].model_copy(update={"fill": "#ff0000"})
    d.add(
        Shape(
            id="grain",
            kind="scatter",
            params={
                "motif": {"kind": "ellipse", "params": {"cx": 0, "cy": 0, "rx": 2, "ry": 2}},
                "points": [[10, 10, 1, "#00ff00"]],
            },
            fill="#e8f0d8",
        )
    )
    problems = checks.palette_problems(d, make_brief())
    assert any(p.startswith("hen uses #ff0000") for p in problems)
    assert any(p.startswith("grain uses #00ff00") for p in problems)
    assert checks.palette_problems(d, make_brief(palette={})) == []
    # Spelling does not matter: #ABC is #aabbcc.
    ok = Drawing(width=300, height=160)
    ok.add(rect("barn", 0, 0, 10, 10, "#B04030"))
    assert checks.palette_problems(ok, make_brief()) == []


@pytest.mark.parametrize(
    ("relation", "a", "b", "holds"),
    [
        ("left_of", (0, 0, 10, 10), (12, 0, 30, 10), True),
        ("left_of", (0, 0, 20, 10), (12, 0, 30, 10), False),
        ("left_of", (0, 0, 14, 10), (12, 0, 30, 10), True),  # inside the 4 px give
        ("right_of", (30, 0, 40, 10), (0, 0, 20, 10), True),
        ("above", (0, 0, 10, 10), (0, 20, 10, 30), True),
        ("below", (0, 20, 10, 30), (0, 0, 10, 10), True),
        ("below", (0, 5, 10, 30), (0, 0, 10, 10), False),
        ("inside", (5, 5, 10, 10), (0, 0, 20, 20), True),
        ("inside", (5, 5, 30, 10), (0, 0, 20, 20), False),
        ("overlaps", (0, 0, 10, 10), (5, 5, 15, 15), True),
        ("overlaps", (0, 0, 10, 10), (10, 0, 15, 10), False),
        ("apart", (0, 0, 10, 10), (20, 0, 30, 10), True),
        ("apart", (0, 0, 10, 10), (5, 5, 30, 30), False),
        ("same_row", (0, 0, 10, 10), (50, 2, 60, 12), True),
        ("same_row", (0, 0, 10, 10), (50, 20, 60, 30), False),
        ("same_column", (0, 0, 10, 10), (2, 50, 12, 60), True),
        ("same_column", (0, 0, 10, 10), (20, 50, 30, 60), False),
        ("same_column", (0, 0, 10, 10), (4, 50, 14, 60), True),  # exactly the tolerance
        ("same_column", (0, 0, 10, 10), (4.5, 50, 14.5, 60), False),  # just past it
        ("left_of", (0, 0, 16, 10), (12, 0, 30, 10), True),  # exactly the give
        ("left_of", (0, 0, 16.5, 10), (12, 0, 30, 10), False),
    ],
)
def test_each_relation_is_measured_on_boxes(relation: str, a: checks.Box, b: checks.Box, holds: bool):
    ok, detail = checks.relation_holds(Relation(a="a", relation=relation, b="b", tolerance=4), a, b)  # type: ignore[arg-type]
    assert ok is holds
    assert "a spans" in detail


def test_a_wrong_position_says_where_the_boxes_are():
    d = _good()
    d.edit("hen", {"dx": 200})
    rep = checks.check_drawing(d, make_brief(), [FONT])
    assert not rep.ok
    assert any("Not so yet: hen is left of barn" in p and "x 240-280" in p for p in rep.problems)


def test_an_element_drawn_in_parts_is_measured_as_one_box():
    d = Drawing(width=300, height=160, font_family="Silkscreen")
    d.add(rect("hen", 40, 80, 40, 40, "#f0e0c0"))
    d.add(rect("hen__wing", 60, 60, 30, 30, "#202020"))
    d.add(rect("henhouse", 200, 0, 10, 10, "#202020"))  # not a part of hen
    box = checks.drawn_box(d, checks.parts_of(d, "hen"))
    assert box == (40.0, 60.0, 90.0, 120.0)


def test_a_shape_painted_in_the_background_colour_is_still_found():
    d = Drawing(width=100, height=100, background="#ffffff")
    d.add(rect("w", 10, 10, 20, 20, "#ffffff"))
    d.add(rect("k", 50, 50, 20, 20, "#000000"))
    assert checks.drawn_box(d, d.shapes[:1]) == (10.0, 10.0, 30.0, 30.0)
    assert checks.drawn_box(d, d.shapes[1:]) == (50.0, 50.0, 70.0, 70.0)


def test_a_shape_off_the_picture_draws_nothing():
    d = Drawing(width=100, height=100)
    d.add(rect("far", 500, 500, 20, 20, "#000000"))
    assert checks.drawn_box(d, d.shapes) is None


def test_fonts_are_checked_before_a_run_starts():
    with pytest.raises(ValueError, match="no font file"):
        harness.check_fonts(make_brief(), [])
    with pytest.raises(ValueError, match="No such font"):
        harness.check_fonts(make_brief(), ["/nope.ttf"])
    with pytest.raises(ValueError, match="do not provide the family"):
        harness.check_fonts(make_brief(font_family="Nonesuch"), [FONT])
    harness.check_fonts(make_brief(), [FONT])
    harness.check_fonts(make_brief(labels=[]), [])  # no labels, no font needed


# --- the loop ---


def test_a_drawing_is_judged_without_a_reference_and_completion_needs_good_enough(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[call(1, "add_shape", shapes=FIRST)], [call(2, "check")], [call(3, "judge")], [complete()]],
    )
    res = run(db_session, tmp_path, client)
    assert res.run.status == "done", res
    assert res.approved
    assert res.judgements == 1
    assert res.problems == []
    assert client.judge_calls == 2
    # Two pictures and the brief's own words: no reference image, no SVG.
    req = client.judge_requests[0]
    parts = req.messages[0]["content"]
    assert [p["type"] for p in parts] == ["text", "image_url", "image_url"]
    assert "Image 1 is drawing A" in parts[0]["text"]
    assert "REFERENCE" not in parts[0]["text"]
    assert "[hen] a small cream hen" in parts[0]["text"]
    _, svg = artifacts.read_bytes(db_session, res.svg_sha256 or "", root=tmp_path)
    assert b'id="hen"' in svg
    assert b"<text" in svg
    assert settings.diagram_model() in client.models
    assert settings.diagram_judge_model() in client.models
    assert store.accepted_drawings(db_session, res.run.id)
    assert res.judge_cost_usd >= 0


def test_the_author_and_the_judge_must_differ(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="pick a different judge model"):
        harness.run_diagram(db_session, make_brief(), model="m", judge_model="m", font_files=[FONT], root=tmp_path)


def test_a_brief_with_labels_and_no_font_is_refused_before_any_model_call(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="no font file"):
        harness.run_diagram(db_session, make_brief(), font_files=[], root=tmp_path)


def test_a_step_that_breaks_the_brief_is_refused_before_it_exists(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [],
        [
            [
                call(1, "add_shape", shapes=[shape("barn", 170, 40, 100, 80, "#ff00ff")]),  # not in the palette
                call(2, "add_shape", shapes=[text("cow", "moo", 10, 10)]),  # not a listed word
                call(3, "list_shapes"),
            ],
            [call(4, "list_shapes")] * 12,
        ],
    )
    res = run(db_session, tmp_path, client, max_turns=3)
    out = results(db_session, res.run.id)
    assert out[0]["is_error"]
    assert "not in the palette" in out[0]["text"]
    assert "Nothing was added" in out[0]["text"]
    assert out[1]["is_error"]
    assert "'moo'" in out[1]["text"]
    assert json.loads(out[2]["text"])["shapes"] == []


def test_a_step_the_judge_likes_but_that_breaks_a_held_position_is_reverted_without_asking(
    db_session: Session, tmp_path: Path
):
    move = {"id": "hen", "dx": 200}
    client = AuthorAndJudge(
        [("B", "no"), ("A", "no")],
        [
            [call(1, "add_shape", shapes=FIRST)],
            [call(2, "judge")],
            [call(3, "edit_shape", **move, show=False)],
            [call(4, "judge")],
            [call(5, "list_shapes")],
            [call(6, "list_shapes")],
        ],
    )
    res = run(db_session, tmp_path, client, max_turns=9)
    assert client.judge_calls == 2  # the first judgement only: the regression was caught by code
    second = json.loads(
        next(r for r in results(db_session, res.run.id) if r["name"] == "judge" and "reverted" in r["text"])["text"]
    )
    assert second["verdict"] == "reverted"
    assert "hen is left of barn" in second["reason"]
    assert res.judgements == 1
    listed = [r for r in results(db_session, res.run.id) if r["name"] == "list_shapes" and not r["is_error"]]
    shapes = json.loads(listed[-1]["text"])["shapes"]
    assert [s["id"] for s in shapes] == ["barn", "hen", "hen_label", "barn_label"]


def test_complete_needs_the_code_checks_to_pass_as_well_as_the_judge(db_session: Session, tmp_path: Path):
    few = [shape("barn", 170, 40, 100, 80, "#b04030"), shape("hen", 40, 80, 40, 40, "#f0e0c0")]
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[call(1, "add_shape", shapes=few)], [call(2, "judge")], [complete()], [call(3, "list_shapes")]],
    )
    res = run(db_session, tmp_path, client, max_turns=4)
    done = next(r for r in results(db_session, res.run.id) if r["name"] == "Complete")
    assert done["is_error"]
    assert "Labels not drawn yet" in done["text"]
    assert res.run.status != "done"
    # What code still finds wrong on the approved drawing is in the result, so a caller does not trust a stop on budget.
    assert any("Labels not drawn yet" in p for p in res.problems)


def test_every_requirement_must_be_accounted_for_verbatim(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [
            [call(1, "add_shape", shapes=FIRST)],
            [call(2, "judge")],
            [complete("The hen is smaller than the barn")],
            [call(3, "list_shapes")],
        ],
    )
    res = run(db_session, tmp_path, client, max_turns=4)
    done = next(r for r in results(db_session, res.run.id) if r["name"] == "Complete")
    assert done["is_error"]
    assert "missing criterion: 'Both are labelled'" in done["text"]


def test_the_session_is_rebuilt_from_the_ledger_without_asking_the_judge_again(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [
            [call(1, "add_shape", shapes=FIRST)],
            [call(2, "judge")],
            [call(3, "edit_shape", id="hen", dx=-5, show=False)],  # unjudged work in progress
            [call(4, "list_shapes")],
        ],
    )
    res = run(db_session, tmp_path, client, max_turns=8)
    row = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(row.spec_json)
    rebuilt = harness.rebuild_session(db_session, row, spec, root=tmp_path, client=None)
    assert rebuilt.judgements == 1
    assert rebuilt.approved_version == 2
    assert rebuilt.approved_done is True
    assert [s.id for s in rebuilt.approved.shapes] == ["barn", "hen", "hen_label", "barn_label"]
    assert rebuilt.drawing.find("hen").offset == (-5.0, 0.0)
    assert client.judge_calls == 2
    group = worker.default_tools_for_run(row, tmp_path, llm_client=None)
    assert {"add_shape", "check", "judge", "render", "Complete"} <= {
        t["function"]["name"] for t in group.advertised_schemas()
    }


def test_check_and_render_tools_answer(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [],
        [
            [call(1, "add_shape", shapes=FIRST)],
            [call(2, "check"), call(3, "render", region={"x": 0, "y": 0, "width": 100, "height": 100})],
            [call(4, "render", region={"x": 900, "y": 900, "width": 10, "height": 10})],
        ],
    )
    res = run(db_session, tmp_path, client, max_turns=3)
    out = results(db_session, res.run.id)
    check = json.loads(out[1]["text"])
    assert check["ok"] is True
    assert check["boxes"]["barn"] == [170, 40, 270, 120]
    assert not out[2]["is_error"]
    assert out[3]["is_error"]
    assert "outside the picture" in out[3]["text"]


def test_the_command_draws_a_brief_file(db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[call(1, "add_shape", shapes=FIRST)], [call(2, "judge")], [complete()]],
    )
    monkeypatch.setattr(llm, "StrataModelsClient", lambda **_: client)
    brief_file = tmp_path / "brief.json"
    brief_file.write_text(make_brief().model_dump_json())
    out, png = tmp_path / "out.svg", tmp_path / "out.png"
    code = cli.main(
        ["diagram", str(brief_file), "--font", FONT, "--out", str(out), "--png", str(png), "--no-retrospective"]
    )
    assert code == 0
    assert b'id="barn"' in out.read_bytes()
    assert png.read_bytes().startswith(b"\x89PNG")
    with pytest.raises(SystemExit, match="No such brief"):
        cli.main(["diagram", str(tmp_path / "missing.json")])


def test_the_apps_own_fonts_are_bundled_and_draw_ink():
    # No font file is given: the brief's family (flashtap's Instrument Sans by default) comes from the bundled files.
    brief = make_brief(font_family="Instrument Sans")
    assert DiagramBrief.model_validate({"title": "t", "requirements": ["r"]}).font_family == "Instrument Sans"
    for family in ("Instrument Sans", "Geist"):
        b = make_brief(font_family=family)
        files = harness.resolve_fonts(b, None)
        assert files == [str(fonts.BUNDLED[family])]
        harness.check_fonts(b, files)
        d = Drawing(width=300, height=160, font_family=family)
        d.add(label("hen_label", "hen", 40, 140))
        assert checks.drawn_box(d, d.shapes, files) is not None
    assert brief.labels == ["hen", "barn"]
    # Asked for, or configured, wins over the bundled file; an unknown family has none.
    assert harness.resolve_fonts(brief, [FONT]) == [FONT]
    assert fonts.font_files_for("Nonesuch", None) == []
    assert fonts.font_files_for("Geist", None, "/x/own.ttf") == ["/x/own.ttf"]
    # The families must really be the ones named: a bundled file that did not provide its family would draw nothing.
    for family, path in fonts.BUNDLED.items():
        assert path.is_file()
        assert (path.parent / f"{path.stem}-OFL.txt").is_file(), f"{family} needs its licence beside it"


@pytest.mark.parametrize(
    ("name", "free"),
    [
        ("free", True),
        ("free:muse-ember-1.1-api", True),
        ("free-small", True),
        ("free-medium:iceman-contributor-free-opencode-api", True),
        ("claude-haiku-5-5-api", False),
        ("gemini-3.8-flash-api", False),
        ("small", False),
        ("freebie", False),
    ],
)
def test_which_models_are_in_a_free_group(name: str, free: bool):
    assert harness.is_free_group(name) is free


def test_diagrams_use_only_the_free_groups_unless_paid_is_asked_for(db_session: Session, tmp_path: Path):
    for kw in ({"model": "claude-haiku-5-5-api"}, {"judge_model": "gemini-3.8-flash-api"}):
        with pytest.raises(ValueError, match="not in a free group"):
            harness.run_diagram(db_session, make_brief(), font_files=[FONT], root=tmp_path, **kw)
    # The defaults are free ones and different from each other.
    assert harness.is_free_group(settings.diagram_model())
    assert harness.is_free_group(settings.diagram_judge_model())
    assert harness.is_free_group(settings.diagram_retrospective_model())
    assert settings.diagram_model() != settings.diagram_judge_model()
    # Asked for by name, a paid model is allowed.
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[call(1, "add_shape", shapes=FIRST)], [call(2, "judge")], [complete()]],
    )
    res = run(db_session, tmp_path, client, model="claude-haiku-5-5-api", allow_paid=True, retrospect=False)
    assert res.run.status == "done"


def test_the_shapes_arm_edits_removes_lists_and_rolls_back_in_words(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [],
        [
            [call(1, "add_shape", shapes=FIRST)],
            [call(2, "edit_shape", id="barn", dx=5)],
            [call(3, "edit_shape", id="cow", dx=5)],
            [call(4, "list_shapes")],
            [call(5, "remove_shape", id="hen")],
            [call(6, "remove_shape", ids=["cow"])],
            [call(7, "rollback", version="x")],
            [call(8, "rollback", version=99)],
            [call(9, "rollback", version=2)],
            [call(10, "list_shapes")],
        ],
    )
    res = run(db_session, tmp_path, client, max_turns=11)
    t = [str(r["text"]) for r in results(db_session, res.run.id)]
    assert "edited" in t[1]
    assert "cow" in t[2]
    assert json.loads(t[3])["shapes"]
    assert json.loads(t[4])["removed"] == ["hen"]
    assert "Nothing was removed" in t[5]
    assert "must be an integer" in t[6]
    assert "no version 99" in t[7]
    assert json.loads(t[8])["restored_from"] == 2
    assert any(s["id"] == "hen" for s in json.loads(t[9])["shapes"])


def test_the_shapes_arm_refuses_malformed_calls_and_early_judgement_in_words(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [],
        [
            [call(1, "judge")],
            [call(2, "add_shape")],
            [call(3, "add_shape", kind="bogus", params={})],
            [call(4, "edit_shape")],
            [call(5, "edit_shape", id="barn", fill="#ff00ff")],
            [complete()],
            [call(7, "add_shape", shapes=FIRST)],
            [call(8, "edit_shape", id="barn", fill="#ff00ff")],
            [call(9, "edit_shape", changes=[{"id": "barn", "dx": 1}, {"id": "cow", "dx": 1}])],
            [call(10, "render", region={"x": 0, "y": 0, "width": 50, "height": 50})],
            [call(11, "render", region=[0, 0, -1, 5])],
        ],
    )
    res = run(db_session, tmp_path, client, max_turns=12)
    t = [str(r["text"]) for r in results(db_session, res.run.id)]
    assert "no shapes yet" in t[0]
    assert "pass a shape" in t[1]
    assert t[2].startswith("Error")
    assert "pass 'id' with changes" in t[3]
    assert t[4].startswith("Error")
    assert t[5].lower().startswith("error") or "approved" in t[5]
    assert t[7].startswith("Error")
    assert t[8].startswith("Error")
    assert not t[9].startswith("Error")
    assert t[10].startswith("Error")


def test_shapes_tools_report_a_render_that_fails_and_regions_that_cannot_be_read(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from strataagent.tools import ToolContext

    for bad in ("x", ["a"], {"x": 1}):
        with pytest.raises(ValueError, match="region must be"):
            harness.parse_region(bad)
    vs = harness.new_session(make_brief(), font_files=[FONT], judge_model="judge", client=AuthorAndJudge([], []))
    group = harness.build_tool_group(vs)
    ctx = ToolContext(session=db_session, run_id=1, artifact_root=tmp_path)
    added = group.execute(ctx, "add_shape", {"shapes": FIRST, "show": False})
    assert not added.is_error, added.text

    def broken(*_a: Any, **_k: Any) -> bytes:
        raise ValueError("no render today")

    monkeypatch.setattr(harness, "_render", broken)
    assert "no render today" in group.execute(ctx, "render", {}).text
    assert "no render today" in group.execute(ctx, "judge", {}).text
    shown = group.execute(ctx, "add_shape", {"shapes": [shape("moo", 5, 5, 5, 5, "#202020")]})
    assert "not_shown" in shown.text
    vs.judgements = harness.MAX_JUDGEMENTS
    assert "most judgements" in group.execute(ctx, "judge", {}).text
    vs.client = None
    vs.judgements = 0
    assert "no model client" in group.execute(ctx, "judge", {}).text
