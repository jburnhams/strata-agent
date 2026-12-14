"""Unit tests for the diagram task: the brief, the render-based checks, the judge without a reference, and the loop."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from strata_python.svg import Drawing, Shape

from strataagent import artifacts, cli, engine, llm, retrospective, settings, store, worker
from strataagent.diagrams import checks, fonts, harness, judge
from strataagent.diagrams.brief import DiagramBrief, Relation
from strataagent.models import AgentRun, RunEvent

FONT = str(Path(__file__).parent.parent / "data" / "fonts" / "Silkscreen-Regular.ttf")


def _brief(**over: Any) -> DiagramBrief:
    base: dict[str, Any] = {
        "title": "A hen beside a barn",
        "width": 300,
        "height": 160,
        "font_family": "Silkscreen",
        "palette": {"ground": "#e8f0d8", "barn": "#b04030", "hen": "#f0e0c0", "ink": "#202020"},
        "elements": [{"id": "barn", "what": "a red barn"}, {"id": "hen", "what": "a small cream hen"}],
        "labels": ["hen", "barn"],
        "relations": [{"a": "hen", "relation": "left_of", "b": "barn"}],
        "requirements": ["The hen is smaller than the barn", "Both are labelled"],
    }
    return DiagramBrief.model_validate({**base, **over})


def _rect(sid: str, x: float, y: float, w: float, h: float, fill: str) -> Shape:
    return Shape(id=sid, kind="rect", params={"x": x, "y": y, "w": w, "h": h}, fill=fill)


def _label(sid: str, text: str, x: float, y: float) -> Shape:
    return Shape(id=sid, kind="text", params={"x": x, "y": y, "size": 14, "text": text}, fill="#202020")


def _good() -> Drawing:
    d = Drawing(width=300, height=160, background="#ffffff", font_family="Silkscreen")
    d.add(_rect("barn", 170, 40, 100, 80, "#b04030"))
    d.add(_rect("hen", 40, 80, 40, 40, "#f0e0c0"))
    d.add(_label("hen_label", "hen", 40, 140))
    d.add(_label("barn_label", "barn", 190, 140))
    return d


# --- the brief ---


def test_a_brief_checks_itself():
    b = _brief()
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
        _brief(**over)


# --- checks measured on the render ---


def test_a_good_drawing_passes_every_check():
    rep = checks.check_drawing(_good(), _brief(), [FONT])
    assert rep.ok, rep.problems
    assert rep.relations[0].holds
    assert rep.boxes["hen"] == (40.0, 80.0, 80.0, 120.0)


def test_a_label_without_a_font_draws_nothing_and_is_said_so():
    rep = checks.check_drawing(_good(), _brief(), [])
    assert any("draws nothing" in p and "font" in p for p in rep.problems)


def test_missing_elements_labels_and_words_are_each_named():
    d = Drawing(width=300, height=160, font_family="Silkscreen")
    d.add(_rect("barn", 170, 40, 100, 80, "#b04030"))
    d.add(_label("note", "cow", 10, 20))
    rep = checks.check_drawing(d, _brief(), [FONT])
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
    problems = checks.palette_problems(d, _brief())
    assert any(p.startswith("hen uses #ff0000") for p in problems)
    assert any(p.startswith("grain uses #00ff00") for p in problems)
    assert checks.palette_problems(d, _brief(palette={})) == []
    # Spelling does not matter: #ABC is #aabbcc.
    ok = Drawing(width=300, height=160)
    ok.add(_rect("barn", 0, 0, 10, 10, "#B04030"))
    assert checks.palette_problems(ok, _brief()) == []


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
    ],
)
def test_each_relation_is_measured_on_boxes(relation: str, a: checks.Box, b: checks.Box, holds: bool):
    ok, detail = checks.relation_holds(Relation(a="a", relation=relation, b="b", tolerance=4), a, b)  # type: ignore[arg-type]
    assert ok is holds
    assert "a spans" in detail


def test_a_wrong_position_says_where_the_boxes_are():
    d = _good()
    d.edit("hen", {"dx": 200})
    rep = checks.check_drawing(d, _brief(), [FONT])
    assert not rep.ok
    assert any("Not so yet: hen is left of barn" in p and "x 240-280" in p for p in rep.problems)


def test_an_element_drawn_in_parts_is_measured_as_one_box():
    d = Drawing(width=300, height=160, font_family="Silkscreen")
    d.add(_rect("hen", 40, 80, 40, 40, "#f0e0c0"))
    d.add(_rect("hen__wing", 60, 60, 30, 30, "#202020"))
    d.add(_rect("henhouse", 200, 0, 10, 10, "#202020"))  # not a part of hen
    box = checks.drawn_box(d, checks.parts_of(d, "hen"))
    assert box == (40.0, 60.0, 90.0, 120.0)


def test_a_shape_painted_in_the_background_colour_is_still_found():
    d = Drawing(width=100, height=100, background="#ffffff")
    d.add(_rect("w", 10, 10, 20, 20, "#ffffff"))
    d.add(_rect("k", 50, 50, 20, 20, "#000000"))
    assert checks.drawn_box(d, d.shapes[:1]) == (10.0, 10.0, 30.0, 30.0)
    assert checks.drawn_box(d, d.shapes[1:]) == (50.0, 50.0, 70.0, 70.0)


def test_a_shape_off_the_picture_draws_nothing():
    d = Drawing(width=100, height=100)
    d.add(_rect("far", 500, 500, 20, 20, "#000000"))
    assert checks.drawn_box(d, d.shapes) is None


def test_fonts_are_checked_before_a_run_starts():
    with pytest.raises(ValueError, match="no font file"):
        harness.check_fonts(_brief(), [])
    with pytest.raises(ValueError, match="No such font"):
        harness.check_fonts(_brief(), ["/nope.ttf"])
    with pytest.raises(ValueError, match="do not provide the family"):
        harness.check_fonts(_brief(font_family="Nonesuch"), [FONT])
    harness.check_fonts(_brief(), [FONT])
    harness.check_fonts(_brief(labels=[]), [])  # no labels, no font needed


# --- the loop ---


class AuthorAndJudge:
    """Scripted `LlmClient`: the author draws then asks for a judgement then completes; the judge answers by `verdicts`,
    one `(closer, good_enough)` per judge call, in order. The judge is asked with exactly two images and no reference."""

    def __init__(self, verdicts: list[tuple[str, str]], author_steps: list[list[llm.LlmToolCall]]) -> None:
        self.verdicts = list(verdicts)
        self.author_steps = list(author_steps)
        self.judge_calls = 0
        self.judge_requests: list[llm.LlmRequest] = []
        self.models: list[str] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.models.append(req.model)
        if req.system == retrospective.PROMPT:
            return llm.LlmResponse(text=json.dumps({"findings": []}))
        if req.system == judge.JUDGE_PROMPT:
            assert not req.tools
            self.judge_requests.append(req)
            closer, good = self.verdicts[self.judge_calls]
            self.judge_calls += 1
            verdict = {
                "closer": closer,
                "good_enough": good,
                "worst_part": "the hen is not small",
                "worst_element": "hen",
                "reason": "r",
            }
            return llm.LlmResponse(text=json.dumps(verdict))
        # Out of script: look at the list until the turn budget ends the run.
        return llm.LlmResponse(tool_calls=self.author_steps.pop(0) if self.author_steps else [_call(0, "list_shapes")])

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise AssertionError("no batch in this test")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return None


def _call(i: int, name: str, **args: Any) -> llm.LlmToolCall:
    return llm.LlmToolCall(id=f"a{i}", name=name, arguments=args)


def _complete(*requirements: str) -> llm.LlmToolCall:
    return _call(
        9,
        "Complete",
        status="done",
        summary="done",
        criteria=[{"criterion": r, "status": "met", "evidence": "seen"} for r in requirements or _brief().criteria()],
    )


def _shape(sid: str, x: float, y: float, w: float, h: float, fill: str) -> dict[str, Any]:
    return {"id": sid, "kind": "rect", "params": {"x": x, "y": y, "w": w, "h": h}, "fill": fill}


def _text(sid: str, text: str, x: float, y: float) -> dict[str, Any]:
    return {"id": sid, "kind": "text", "params": {"x": x, "y": y, "size": 14, "text": text}, "fill": "#202020"}


FIRST = [
    _shape("barn", 170, 40, 100, 80, "#b04030"),
    _shape("hen", 40, 80, 40, 40, "#f0e0c0"),
    _text("hen_label", "hen", 40, 140),
    _text("barn_label", "barn", 190, 140),
]


def _run(db: Session, tmp_path: Path, client: AuthorAndJudge, brief: DiagramBrief | None = None, **kw: Any):
    return harness.run_diagram(
        db,
        brief or _brief(),
        font_files=[FONT],
        llm_client=client,
        root=tmp_path,
        max_turns=kw.pop("max_turns", 10),
        **kw,
    )


def test_a_drawing_is_judged_without_a_reference_and_completion_needs_good_enough(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[_call(1, "add_shape", shapes=FIRST)], [_call(2, "check")], [_call(3, "judge")], [_complete()]],
    )
    res = _run(db_session, tmp_path, client)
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
        harness.run_diagram(db_session, _brief(), model="m", judge_model="m", font_files=[FONT], root=tmp_path)


def test_a_brief_with_labels_and_no_font_is_refused_before_any_model_call(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="no font file"):
        harness.run_diagram(db_session, _brief(), font_files=[], root=tmp_path)


def _results(db: Session, run_id: int) -> list[dict[str, Any]]:
    rows = db.query(RunEvent).filter(RunEvent.run_id == run_id, RunEvent.kind == "tool_result").order_by(RunEvent.seq)
    return [json.loads(r.payload_json) for r in rows]


def test_a_step_that_breaks_the_brief_is_refused_before_it_exists(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [],
        [
            [
                _call(1, "add_shape", shapes=[_shape("barn", 170, 40, 100, 80, "#ff00ff")]),  # not in the palette
                _call(2, "add_shape", shapes=[_text("cow", "moo", 10, 10)]),  # not a listed word
                _call(3, "list_shapes"),
            ],
            [_call(4, "list_shapes")] * 12,
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=3)
    out = _results(db_session, res.run.id)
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
            [_call(1, "add_shape", shapes=FIRST)],
            [_call(2, "judge")],
            [_call(3, "edit_shape", **move, show=False)],
            [_call(4, "judge")],
            [_call(5, "list_shapes")],
            [_call(6, "list_shapes")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=9)
    assert client.judge_calls == 2  # the first judgement only: the regression was caught by code
    second = json.loads(
        next(r for r in _results(db_session, res.run.id) if r["name"] == "judge" and "reverted" in r["text"])["text"]
    )
    assert second["verdict"] == "reverted"
    assert "hen is left of barn" in second["reason"]
    assert res.judgements == 1
    listed = [r for r in _results(db_session, res.run.id) if r["name"] == "list_shapes" and not r["is_error"]]
    shapes = json.loads(listed[-1]["text"])["shapes"]
    assert [s["id"] for s in shapes] == ["barn", "hen", "hen_label", "barn_label"]


def test_complete_needs_the_code_checks_to_pass_as_well_as_the_judge(db_session: Session, tmp_path: Path):
    few = [_shape("barn", 170, 40, 100, 80, "#b04030"), _shape("hen", 40, 80, 40, 40, "#f0e0c0")]
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[_call(1, "add_shape", shapes=few)], [_call(2, "judge")], [_complete()], [_call(3, "list_shapes")]],
    )
    res = _run(db_session, tmp_path, client, max_turns=4)
    done = next(r for r in _results(db_session, res.run.id) if r["name"] == "Complete")
    assert done["is_error"]
    assert "Labels not drawn yet" in done["text"]
    assert res.run.status != "done"
    # What code still finds wrong on the approved drawing is in the result, so a caller does not trust a stop on budget.
    assert any("Labels not drawn yet" in p for p in res.problems)


def test_every_requirement_must_be_accounted_for_verbatim(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [
            [_call(1, "add_shape", shapes=FIRST)],
            [_call(2, "judge")],
            [_complete("The hen is smaller than the barn")],
            [_call(3, "list_shapes")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=4)
    done = next(r for r in _results(db_session, res.run.id) if r["name"] == "Complete")
    assert done["is_error"]
    assert "missing criterion: 'Both are labelled'" in done["text"]


def test_the_session_is_rebuilt_from_the_ledger_without_asking_the_judge_again(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [
            [_call(1, "add_shape", shapes=FIRST)],
            [_call(2, "judge")],
            [_call(3, "edit_shape", id="hen", dx=-5, show=False)],  # unjudged work in progress
            [_call(4, "list_shapes")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=8)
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
            [_call(1, "add_shape", shapes=FIRST)],
            [_call(2, "check"), _call(3, "render", region={"x": 0, "y": 0, "width": 100, "height": 100})],
            [_call(4, "render", region={"x": 900, "y": 900, "width": 10, "height": 10})],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=3)
    out = _results(db_session, res.run.id)
    check = json.loads(out[1]["text"])
    assert check["ok"] is True
    assert check["boxes"]["barn"] == [170, 40, 270, 120]
    assert not out[2]["is_error"]
    assert out[3]["is_error"]
    assert "outside the picture" in out[3]["text"]


def test_the_command_draws_a_brief_file(db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[_call(1, "add_shape", shapes=FIRST)], [_call(2, "judge")], [_complete()]],
    )
    monkeypatch.setattr(llm, "StrataModelsClient", lambda **_: client)
    brief_file = tmp_path / "brief.json"
    brief_file.write_text(_brief().model_dump_json())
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
    brief = _brief(font_family="Instrument Sans")
    assert DiagramBrief.model_validate({"title": "t", "requirements": ["r"]}).font_family == "Instrument Sans"
    for family in ("Instrument Sans", "Geist"):
        b = _brief(font_family=family)
        files = harness.resolve_fonts(b, None)
        assert files == [str(fonts.BUNDLED[family])]
        harness.check_fonts(b, files)
        d = Drawing(width=300, height=160, font_family=family)
        d.add(_label("hen_label", "hen", 40, 140))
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
            harness.run_diagram(db_session, _brief(), font_files=[FONT], root=tmp_path, **kw)
    # The defaults are free ones and different from each other.
    assert harness.is_free_group(settings.diagram_model())
    assert harness.is_free_group(settings.diagram_judge_model())
    assert harness.is_free_group(settings.diagram_retrospective_model())
    assert settings.diagram_model() != settings.diagram_judge_model()
    # Asked for by name, a paid model is allowed.
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[_call(1, "add_shape", shapes=FIRST)], [_call(2, "judge")], [_complete()]],
    )
    res = _run(db_session, tmp_path, client, model="claude-haiku-5-5-api", allow_paid=True, retrospect=False)
    assert res.run.status == "done"
