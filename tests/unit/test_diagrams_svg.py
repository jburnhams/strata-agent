"""Unit tests for the diagram task's second arm: the author writes the SVG itself (whole, a part, or a patch)."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from diagram_support import FONT, AuthorAndJudge, call, complete, make_brief, pairwise_compare, results, run
from sqlalchemy.orm import Session

from strataagent import artifacts, cli, engine, llm, worker
from strataagent.diagrams import harness, svg_harness, svgsource
from strataagent.models import AgentRun

NS = 'xmlns="http://www.w3.org/2000/svg"'
GOOD = (
    f"<svg {NS}>"
    '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>'
    '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'
    '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'
    '<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text>'
    "</svg>"
)
BRIEF = make_brief()


def _change(after: str, before: str | None = None, **kw: Any) -> list[str]:
    return svgsource.change(before or svgsource.empty_source(BRIEF), after, BRIEF, **kw)[1]


# --- the document and what it may hold ---


def test_the_blank_document_carries_the_briefs_size_font_and_background():
    root = svgsource.parse(svgsource.empty_source(BRIEF))
    assert root.attrib["width"] == "300"
    assert root.attrib["viewBox"] == "0 0 300 160"
    assert root.attrib["font-family"] == "Silkscreen"
    assert svgsource.parse(svgsource.empty_source(BRIEF))[0].attrib["fill"] == BRIEF.background


def test_a_document_written_whole_keeps_the_briefs_background_exactly_once():
    text, _ = svgsource.normalise(GOOD, make_brief(background="#e8f0d8"))
    root = svgsource.parse(text)
    assert root[0].attrib["fill"] == "#e8f0d8"
    assert root[0].attrib["data-bg"] == "1"
    again, _ = svgsource.normalise(text, make_brief(background="#e8f0d8"))
    assert again == text
    assert sum(1 for el in svgsource.parse(again) if el.attrib.get("data-bg")) == 1


def test_a_good_document_passes_every_check_on_the_render():
    text, problems = svgsource.change(svgsource.empty_source(BRIEF), GOOD, BRIEF)
    assert problems == []
    rep = svgsource.check_source(text, BRIEF, [FONT])
    assert rep.ok, rep.problems
    assert rep.boxes["hen"] == (40.0, 80.0, 80.0, 120.0)
    assert rep.boxes["barn"] == (170.0, 40.0, 270.0, 120.0)
    assert rep.relations[0].holds


@pytest.mark.parametrize(
    ("svg", "match"),
    [
        ("not xml", "not well-formed"),
        ("<html/>", "root must be <svg>"),
        (f'<!DOCTYPE svg [<!ENTITY a "b">]><svg {NS}/>', "DOCTYPE"),
        (f"<svg {NS}><script>alert(1)</script></svg>", "script"),
        (f"<svg {NS}><style>rect{{fill:red}}</style></svg>", "not allowed: style"),
        (f'<svg {NS}><image href="http://x/y.png"/></svg>', "(not allowed|forbidden|External)"),
        (f'<svg {NS}><rect id="a" width="1" height="1"/><rect id="a" width="1" height="1"/></svg>', "unique"),
        (f'<svg {NS}><rect id="1bad" width="1" height="1"/></svg>', "must start with a letter"),
        (f'<svg {NS}><rect width="1" height="1" fill="#ff00ff"/></svg>', "not in the palette"),
        (f'<svg {NS}><rect width="1" height="1" style="fill:#ff00ff"/></svg>', "not in the palette"),
        (f'<svg {NS}><rect width="1" height="1" fill="red"/></svg>', "hex"),
        (f'<svg {NS}><rect width="1" height="1" fill="#b04030" stroke="#ff00ff"/></svg>', "not in the palette"),
        (f'<svg {NS}><rect id="plain" width="1" height="1"/></svg>', "plain has no fill, so it paints black"),
        (f'<svg {NS}><g fill="#b04030"><rect width="1" height="1"/></g></svg>', None),
        (f'<svg {NS}><text x="1" y="9">moo</text></svg>', "'moo'"),
    ],
)
def test_a_document_that_breaks_the_brief_is_refused_with_the_reason(svg: str, match: str | None):
    problems = _change(svg)
    if match is None:
        assert not [p for p in problems if "palette" in p or "no fill" in p or "background colour" in p]
        return
    assert problems
    assert any(re.search(match, p) for p in problems), problems


def test_a_change_may_not_drop_a_brief_element_unless_it_says_so():
    before, _ = svgsource.change(svgsource.empty_source(BRIEF), GOOD, BRIEF)
    without_hen = GOOD.replace('<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>', "")
    problems = _change(without_hen, before)
    assert any("drop the element(s) hen" in p for p in problems)
    assert _change(without_hen, before, removing=["hen"]) == []


def test_set_parts_replaces_in_place_adds_on_top_and_keeps_ids_honest():
    before, _ = svgsource.change(svgsource.empty_source(BRIEF), GOOD, BRIEF)
    redrawn = svgsource.set_parts(
        before,
        [
            (
                "hen",
                '<g id="hen" xmlns="http://www.w3.org/2000/svg"><rect x="50" y="80" width="40" height="40" fill="#f0e0c0"/></g>',
            )
        ],
    )
    ids = [i["id"] for i in svgsource.outline(svgsource.parse(redrawn))]
    assert ids == ["barn", "hen", "hen_label", "barn_label"]  # same place in the stack
    assert 'x="50"' in redrawn
    added = svgsource.set_parts(before, [("cloud", '<ellipse id="cloud" cx="5" cy="5" rx="3" ry="2" fill="#e8f0d8"/>')])
    assert [i["id"] for i in svgsource.outline(svgsource.parse(added))][-1] == "cloud"
    with pytest.raises(ValueError, match="must have id"):
        svgsource.set_parts(before, [("hen", '<g id="other"/>')])
    with pytest.raises(ValueError, match="exactly one element"):
        svgsource.set_parts(before, [("hen", '<g id="hen"/><g id="x"/>')])
    with pytest.raises(ValueError, match="one element"):
        svgsource.set_parts(before, [("hen", "just words")])


def test_a_part_replaces_its_own_double_underscore_parts_too():
    doc = f'<svg {NS}><rect id="hen" width="9" height="9"/><rect id="hen__wing" width="3" height="3"/><rect id="henhouse" width="2" height="2"/></svg>'
    out = svgsource.set_parts(doc, [("hen", '<rect id="hen" width="5" height="5"/>')])
    assert [i["id"] for i in svgsource.outline(svgsource.parse(out))] == ["hen", "henhouse"]
    assert [i["id"] for i in svgsource.outline(svgsource.parse(svgsource.remove_parts(doc, ["hen"])))] == ["henhouse"]
    with pytest.raises(ValueError, match="no part 'cow'"):
        svgsource.remove_parts(doc, ["cow"])
    anon = f'<svg {NS}><rect width="9" height="9"/><rect id="hen" width="3" height="3"/></svg>'
    with pytest.raises(ValueError, match="empty"):
        svgsource.remove_parts(anon, [""])
    assert svgsource.remove_parts(anon, ["hen"]).count("<rect") == 1


def test_patches_are_exact_and_each_old_text_must_be_unique():
    doc = "<a><b/><b/><c/></a>"
    assert svgsource.patch(doc, [("<c/>", "<d/>"), ("<d/>", "<e/>")]) == "<a><b/><b/><e/></a>"
    with pytest.raises(ValueError, match="occurs 2 times"):
        svgsource.patch(doc, [("<b/>", "<x/>")])
    with pytest.raises(ValueError, match="not in the SVG"):
        svgsource.patch(doc, [("<z/>", "<x/>")])
    with pytest.raises(ValueError, match="empty"):
        svgsource.patch(doc, [("", "<x/>")])


def test_a_patch_finds_text_the_document_wrote_out_differently():
    doc = '<g id="a">\n  <circle cx="1" cy="2" r="3" fill="#fff" />\n  <circle cx="5" cy="2" r="3" />\n</g>'
    # The author wrote single quotes, tight spacing and no gap before the slash.
    out = svgsource.patch(doc, [("<circle cx='1'  cy='2' r='3' fill='#fff'/>", '<circle cx="1" r="9"/>')])
    assert '<circle cx="1" r="9"/>' in out
    assert out.count("<circle") == 2
    # Two loose matches are still ambiguous.
    with pytest.raises(ValueError, match="not in the SVG"):
        svgsource.patch(doc, [("<circle cy='2' r='3'/>", "<x/>")])
    both = '<g><circle r="3" /><circle r="3" /></g>'
    with pytest.raises(ValueError, match="not in the SVG"):
        svgsource.patch(both, [("<circle r='3'/>", "<x/>")])


def test_an_element_is_measured_alone_whatever_is_drawn_over_or_around_it():
    # A big background and an overlapping shape must not widen the box of `hen`; a <use> of a def still draws.
    doc = (
        f'<svg {NS}><defs><circle id="dot" r="5"/></defs>'
        '<rect width="300" height="160" fill="#e8f0d8"/>'
        '<g id="hen"><use href="#dot" x="60" y="100" fill="#f0e0c0"/></g>'
        '<rect id="barn" x="50" y="90" width="100" height="60" fill="#b04030"/></svg>'
    )
    root = svgsource.parse(svgsource.normalise(doc, BRIEF)[0])
    box = svgsource.element_box(root, "hen", BRIEF, [FONT])
    assert box is not None
    assert box[0] >= 54
    assert box[2] <= 66
    assert svgsource.element_box(root, "barn", BRIEF, [FONT]) == (50.0, 90.0, 150.0, 150.0)


def test_a_label_with_no_font_draws_nothing_and_is_said_so():
    text, _ = svgsource.change(svgsource.empty_source(BRIEF), GOOD, BRIEF)
    rep = svgsource.check_source(text, BRIEF, [])
    assert any("draws nothing" in p and "hen_label" in p for p in rep.problems)


def test_a_wrong_position_and_missing_elements_are_each_named():
    moved = GOOD.replace('x="40" y="80"', 'x="240" y="80"')
    text, _ = svgsource.change(svgsource.empty_source(BRIEF), moved, BRIEF)
    rep = svgsource.check_source(text, BRIEF, [FONT])
    assert any("Not so yet: hen is left of barn" in p for p in rep.problems)
    rep = svgsource.check_source(svgsource.empty_source(BRIEF), BRIEF, [FONT])
    assert rep.missing == ["barn", "hen"]


def test_a_label_listed_twice_must_be_drawn_twice_and_words_do_not_stand_in_for_labels():
    from strataagent.diagrams import checks

    brief = make_brief(labels=["hen", "hen", "red barn"])
    assert checks.absent_labels(["hen", "barn red"], brief) == ["hen", "red barn"]
    assert checks.absent_labels(["Hen.", "hen", "Red barn"], brief) == []


def test_the_bundled_test_font_is_in_the_tree():
    assert Path(FONT).is_file()
    assert Path(FONT).with_name("Silkscreen-OFL.txt").is_file()


# --- the loop ---


def _write(i: int, svg: str = GOOD) -> Any:
    return call(i, "write_svg", svg=svg)


def _run(db: Session, tmp_path: Path, client: AuthorAndJudge, **kw: Any):
    return run(db, tmp_path, client, arm="svg", **kw)


def test_the_author_writes_the_svg_and_the_judge_approves_it(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[_write(1)], [call(2, "check")], [call(3, "judge")], [complete()]],
    )
    res = _run(db_session, tmp_path, client)
    assert res.run.status == "done", res
    assert res.approved
    assert res.judgements == 1
    assert res.problems == []
    _, svg = artifacts.read_bytes(db_session, res.svg_sha256 or "", root=tmp_path)
    assert b'id="hen"' in svg
    assert b"<text" in svg
    assert client.judge_calls == 2
    assert json.loads(results(db_session, res.run.id)[1]["text"])["ok"] is True
    row = db_session.get_one(AgentRun, res.run.id)
    assert row.template_name == svg_harness.TEMPLATE


def test_a_document_built_one_part_at_a_time(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [
            [
                call(
                    1,
                    "set_part",
                    parts=[
                        {
                            "id": "barn",
                            "xml": '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>',
                        },
                        {
                            "id": "hen",
                            "xml": '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>',
                        },
                    ],
                )
            ],
            [
                call(
                    2,
                    "set_part",
                    id="hen_label",
                    xml='<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>',
                )
            ],
            [
                call(
                    3,
                    "set_part",
                    id="barn_label",
                    xml='<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text>',
                )
            ],
            [call(4, "judge")],
            [complete()],
        ],
    )
    res = _run(db_session, tmp_path, client)
    assert res.run.status == "done", res
    assert res.problems == []


def test_a_step_that_breaks_the_brief_never_exists_and_says_why(db_session: Session, tmp_path: Path):
    bad_colour = GOOD.replace("#b04030", "#ff00ff")
    bad_word = GOOD.replace(">barn<", ">cow<")
    client = AuthorAndJudge(
        [],
        [
            [_write(1, bad_colour), _write(2, bad_word), call(3, "get_svg")],
            [call(4, "patch_svg", edits=[{"old": "nothing like this", "new": "x"}])],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=3)
    out = results(db_session, res.run.id)
    assert out[0]["is_error"]
    assert "not in the palette" in out[0]["text"]
    assert out[1]["is_error"]
    assert "'cow'" in out[1]["text"]
    assert "Nothing was changed" in out[1]["text"]
    assert svgsource.outline(svgsource.parse(json.loads(out[2]["text"])["svg"])) == []
    assert out[3]["is_error"]
    assert "not in the SVG" in out[3]["text"]


def test_a_patch_cannot_drop_a_brief_element_and_a_part_can_be_read(db_session: Session, tmp_path: Path):
    drop = '<g id="hen">'  # renaming the element is dropping it
    client = AuthorAndJudge(
        [],
        [
            [
                _write(1),
                call(2, "patch_svg", edits=[{"old": drop, "new": '<g id="chicken">'}]),
                call(3, "get_svg", id="hen"),
            ],
            [call(4, "remove_part", id="hen"), call(5, "list_parts"), call(6, "get_svg", id="hen")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=3)
    out = results(db_session, res.run.id)
    assert out[1]["is_error"]
    assert "drop the element(s) hen" in out[1]["text"]
    assert "hen" in json.loads(out[2]["text"])["svg"][0]
    assert not out[3]["is_error"]
    assert [p["id"] for p in json.loads(out[4]["text"])["parts"]] == ["barn", "hen_label", "barn_label"]
    assert out[5]["is_error"]


def test_a_step_that_breaks_a_held_position_is_reverted_without_asking_the_judge(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "no"), ("A", "no")],
        [
            [_write(1)],
            [call(2, "judge")],
            [call(3, "patch_svg", edits=[{"old": 'x="40" y="80"', "new": 'x="240" y="80"'}], show=False)],
            [call(4, "judge")],
            [call(5, "list_parts")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=9)
    assert client.judge_calls == 2
    second = [r for r in results(db_session, res.run.id) if r["name"] == "judge" and "reverted" in r["text"]]
    assert "hen is left of barn" in json.loads(second[0]["text"])["reason"]
    assert res.judgements == 1


def test_complete_needs_the_code_checks_to_pass_as_well_as_the_judge(db_session: Session, tmp_path: Path):
    no_labels = GOOD.replace(
        '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>', ""
    ).replace('<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text>', "")
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[_write(1, no_labels)], [call(2, "judge")], [complete()]],
    )
    res = _run(db_session, tmp_path, client, max_turns=4)
    done = next(r for r in results(db_session, res.run.id) if r["name"] == "Complete")
    assert done["is_error"]
    assert "Labels not drawn yet" in done["text"]
    assert any("Labels not drawn yet" in p for p in res.problems)


def test_the_svg_session_is_rebuilt_from_the_ledger_without_asking_the_judge_again(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [
            [_write(1)],
            [call(2, "judge")],
            [call(3, "patch_svg", edits=[{"old": 'x="40" y="80"', "new": 'x="30" y="80"'}], show=False)],
            [call(4, "list_parts")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=8)
    row = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(row.spec_json)
    assert spec.context["arm"] == "svg"
    rebuilt = harness.rebuild_session(db_session, row, spec, root=tmp_path, client=None)
    assert isinstance(rebuilt, svg_harness.SvgSession)
    assert rebuilt.judgements == 1
    assert rebuilt.approved_done is True
    assert 'x="40" y="80"' in rebuilt.approved
    assert 'x="30" y="80"' in rebuilt.source
    assert client.judge_calls == 2
    group = worker.default_tools_for_run(row, tmp_path, llm_client=None)
    names = {t["function"]["name"] for t in group.advertised_schemas()}
    assert {"write_svg", "set_part", "patch_svg", "remove_part", "get_svg", "check", "judge", "Complete"} <= names


def test_the_command_draws_with_the_svg_arm(db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[_write(1)], [call(2, "judge")], [complete()]],
    )
    monkeypatch.setattr(llm, "StrataModelsClient", lambda **_: client)
    brief_file = tmp_path / "brief.json"
    brief_file.write_text(make_brief().model_dump_json())
    out = tmp_path / "out.svg"
    code = cli.main(
        [
            "diagram",
            str(brief_file),
            "--arm",
            "svg",
            "--font",
            FONT,
            "--out",
            str(out),
            "--no-retrospective",
            "--no-judge-review",
        ]
    )
    assert code == 0
    assert b'id="barn"' in out.read_bytes()


def test_python_draws_repeated_parts_keeps_its_definitions_and_is_rebuilt_from_the_ledger(
    db_session: Session, tmp_path: Path
):
    from strataagent import sandbox

    if not sandbox.available():
        pytest.skip("no sandbox on this machine")
    define = "def post(x, y, i):\n    return rect(x, y, 8, 40, fill='#f0e0c0')\n'defined'"
    draw = "emit(g('hen', *row(2, 40, 80, 10, post)))"
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [
            [_write(1)],
            [call(2, "run_python", code=define)],
            [call(3, "run_python", code=draw, show=False)],
            [call(4, "run_python", code="1/0")],
            [call(5, "run_python", code="emit(rect(0, 0, 5, 5, fill='#b04030'))")],
            [call(6, "get_python_docs")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=9)
    texts = [str(r.get("text")) for r in results(db_session, res.run.id)]
    assert any('"value": "\'defined\'"' in t and '"drawing_changed": false' in t for t in texts)
    assert any('"set": ["hen"]' in t for t in texts), [t[:300] for t in texts[1:4]]
    assert any("ZeroDivisionError" in t and "neither the session nor the drawing changed" in t.lower() for t in texts)
    assert any("each emitted part needs an id" in t for t in texts)
    assert any("emit(*parts)" in t for t in texts)
    row = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(row.spec_json)
    rebuilt = harness.rebuild_session(db_session, row, spec, root=tmp_path, client=None)
    assert isinstance(rebuilt, svg_harness.SvgSession)
    assert rebuilt.source.count('width="8"') == 2


# --- section sub-agents ---

BARN_PARTS = [
    {"id": "barn", "xml": '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>'},
    {"id": "barn_label", "xml": '<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text>'},
]
HEN_PARTS = [
    {"id": "hen", "xml": '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'},
    {"id": "hen_label", "xml": '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'},
]
SECTIONS = [
    {"name": "barn", "ids": ["barn"], "labels": ["barn"], "region": {"x": 150, "y": 0, "width": 150, "height": 160}},
    {"name": "hen", "ids": ["hen"], "labels": ["hen"], "region": {"x": 0, "y": 0, "width": 150, "height": 160}},
]


def _section_complete(i: int, *requirements: str) -> Any:
    return complete(*requirements)


def test_sections_are_drawn_by_child_runs_and_put_together_by_the_parent(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [
            [call(1, "draw_section", sections=SECTIONS, show=False)],
            [call(2, "set_part", parts=BARN_PARTS, show=False)],
            [_section_complete(3, "barn: a red barn", "Everything of this section stays inside x 150-300, y 0-160.")],
            [call(4, "set_part", parts=HEN_PARTS, show=False)],
            [
                _section_complete(
                    5, "hen: a small cream hen", "Everything of this section stays inside x 0-150, y 0-160."
                )
            ],
            [call(6, "judge")],
            [complete()],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=12)
    assert res.run.status == "done", res
    assert res.problems == []
    first = json.loads(results(db_session, res.run.id)[0]["text"])
    assert [s["status"] for s in first["sections"]] == ["done", "done"]
    assert [s["set"] for s in first["sections"]] == [["barn", "barn_label"], ["hen", "hen_label"]]
    assert len(first["applied"]) == 2
    children = db_session.query(AgentRun).filter(AgentRun.parent_run_id == res.run.id).all()
    drawn = [c for c in children if c.template_name == "diagram.draw-section"]
    assert len(drawn) == 2
    assert all(c.status == "done" for c in drawn)
    row = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(row.spec_json)
    rebuilt = harness.rebuild_session(db_session, row, spec, root=tmp_path, client=None)
    assert isinstance(rebuilt, svg_harness.SvgSession)
    assert 'id="barn"' in rebuilt.source
    assert 'id="hen"' in rebuilt.source
    assert rebuilt.judgements == 1


def test_a_section_that_draws_outside_its_region_cannot_complete_and_none_of_it_is_used(
    db_session: Session, tmp_path: Path
):
    wrong = [{"id": "barn", "xml": '<rect id="barn" x="10" y="40" width="100" height="80" fill="#b04030"/>'}]
    client = AuthorAndJudge(
        [],
        [
            [call(1, "draw_section", sections=SECTIONS[:1], max_turns=3, show=False)],
            [call(2, "set_part", parts=wrong, show=False)],
            [call(3, "check")],
            [_section_complete(4, "barn: a red barn", "Everything of this section stays inside x 150-300, y 0-160.")],
            [call(5, "get_svg")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=8)
    first = json.loads(results(db_session, res.run.id)[0]["text"])
    assert first["sections"][0]["status"] != "done"
    assert first["sections"][0]["set"] == []
    assert first["applied"] == []
    child = db_session.query(AgentRun).filter(AgentRun.parent_run_id == res.run.id).first()
    assert child is not None
    checked = json.loads(results(db_session, child.id)[1]["text"])
    assert any("outside this section's region" in p for p in checked["problems"])


@pytest.mark.parametrize(
    ("sections", "match"),
    [
        ([], "Pass 'sections'"),
        ([{"ids": ["cow"]}], "not elements: cow"),
        ([{"ids": ["hen"]}, {"ids": ["hen"]}], "repeats"),
        ([{"ids": ["hen"], "labels": ["moo"]}], "not in it"),
        ([{"ids": ["hen"], "region": {"x": 0, "y": 0, "width": 999, "height": 10}}], "inside the 300x160"),
        ([{"ids": ["hen"]}] * 9, "At most"),
        (["hen"], "must be an object"),
        ([{"ids": ["hen"], "region": [1, 2, 3, 4]}], "region is"),
        ([{"ids": ["hen"], "region": {"x": "a", "y": 0, "width": 5, "height": 5}}], "whole numbers"),
    ],
)
def test_a_bad_section_is_refused_before_anything_starts(sections: list[Any], match: str):
    from strataagent.diagrams import sections as sec

    with pytest.raises(ValueError, match=match):
        sec.parse_sections(sections, BRIEF)


# --- tool calls from code (host functions, Monty) ---


def test_code_can_read_check_and_change_the_drawing_through_the_tools_and_a_failed_call_undoes_it(
    db_session: Session, tmp_path: Path
):
    from strataagent import sandbox

    runner = sandbox.RUNNERS["monty"]
    if not runner.available():
        pytest.skip("host functions need the Monty sandbox")
    shift = (
        "import json\n"
        "before = get_svg('hen')[0]\n"
        'r = patch([[\'x="40" y="80"\', \'x="60" y="80"\']])\n'
        "c = check()\n"
        "[r['patched'], c['ok'], 'x=\"60\"' in get_svg('hen')[0]]"
    )
    refused = 'set_part(\'barn\', \'<rect id="barn" x="1" y="1" width="5" height="5" fill="#ff00ff"/>\')'
    caught = f"try:\n    {refused}\nexcept ValueError as e:\n    msg = str(e)\nmsg[:100]"
    half = 'set_part(\'hen\', \'<g id="hen"><rect x="5" y="80" width="40" height="40" fill="#f0e0c0"/></g>\')\n1/0'
    client = AuthorAndJudge(
        [],
        [
            [_write(1)],
            [call(2, "run_python", code=shift, show=False)],
            [call(3, "run_python", code=caught)],
            [call(4, "run_python", code=half)],
            [call(5, "get_svg", id="hen")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=7)
    rows = results(db_session, res.run.id)
    texts = [str(r.get("text")) for r in rows]
    moved = json.loads(texts[1])
    assert moved["drawing_changed"] is True
    assert json.loads(moved["value"].replace("True", "true").replace("False", "false")) == [1, True, True]
    assert "not in the palette" in texts[2]
    assert "ZeroDivisionError" in texts[3]
    final = json.loads(texts[4])["svg"][0]  # the half-done set_part of the failed call was undone
    assert 'x="60"' in final
    assert 'x="5"' not in final


def test_a_big_document_is_summarised_not_read_whole_unless_asked(db_session: Session, tmp_path: Path):
    many = "".join(f'<rect x="{i % 290}" y="{i % 150}" width="2" height="2" fill="#202020"/>' for i in range(400))
    big = GOOD.replace("</svg>", f'<g id="dots">{many}</g></svg>')
    client = AuthorAndJudge(
        [],
        [[_write(1, big)], [call(2, "get_svg")], [call(3, "get_svg", full=True)], [call(4, "get_svg", id="hen")]],
    )
    res = _run(db_session, tmp_path, client, max_turns=6)
    texts = [str(r["text"]) for r in results(db_session, res.run.id)[1:4]]
    summary = json.loads(texts[0])
    assert "too_large" in summary
    assert summary["summary"]["elements"] > 400
    assert "rect × 400" in summary["structure"]
    assert len(texts[0]) < 3000
    assert texts[1].startswith(
        "<artifact "
    )  # `full` is big, so the engine stores it and leaves a stub, as for any tool output
    assert json.loads(texts[2])["id"] == "hen"


def test_renders_carry_refs_any_version_can_be_rendered_and_compare_marks_what_changed(
    db_session: Session, tmp_path: Path
):
    client = AuthorAndJudge(
        [],
        [
            [_write(1)],
            [call(2, "patch_svg", edits=[{"old": 'x="40" y="80"', "new": 'x="60" y="80"'}], show=False)],
            [call(3, "render", version=2)],
            [call(4, "compare", a=2, b="current")],
            [call(5, "compare", a=99)],
            [call(6, "render", version="approved", grid=True)],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=8)
    rows = results(db_session, res.run.id)
    written = json.loads(str(rows[0]["text"]))
    assert written["render"].startswith("artifact://")
    rendered = json.loads(str(rows[2]["text"]))
    assert rendered["rendered"] == "version 2"
    assert rendered["render"].startswith("artifact://")
    compared = json.loads(str(rows[3]["text"]))
    assert 0 < compared["changed_share"] < 0.2
    assert compared["changed_box"][0] >= 40
    assert "no version 99" in str(rows[4]["text"]).lower()
    assert "approved" in json.loads(str(rows[5]["text"]))["rendered"]
    ref, png = artifacts.read_bytes(db_session, compared["render"].removeprefix("artifact://"), root=tmp_path)
    assert ref.media_type == "image/png"
    assert png[:4] == b"\x89PNG"
    from strataagent import builtins
    from strataagent.tools import ToolContext

    ctx = ToolContext(session=db_session, run_id=res.run.id, artifact_root=tmp_path)
    zoom = builtins.make_inspect_image_tool().handler(
        ctx, {"id": compared["render"], "region": {"x": 0, "y": 0, "width": 100, "height": 100}}
    )
    assert not zoom.is_error, zoom.text


def test_code_works_on_the_tree_with_find_translate_recolour_and_set_attrs(db_session: Session, tmp_path: Path):
    from strataagent import sandbox

    if not sandbox.RUNNERS["monty"].available():
        pytest.skip("host functions need the Monty sandbox")
    code = (
        "hits = find(tag='rect', id='b*')\n"
        "names = [h['id'] for h in hits]\n"
        "translate('hen', 10, 0)\n"
        "recolour({'#B04030': '#202020'}, ids=['barn'])\n"
        "set_attrs('barn', opacity=0.9)\n"
        "set_text('hen_label', 'hen')\n"
        "[names, attrs('barn')['fill'], attrs('barn')['opacity'], len(find(attr='fill', value='#f0e0c0'))]"
    )
    bad = "translate('cow', 1, 1)"
    client = AuthorAndJudge(
        [],
        [
            [_write(1)],
            [call(2, "run_python", code=code, show=False)],
            [call(3, "run_python", code=bad)],
            [call(4, "get_svg")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=6)
    texts = [str(r["text"]) for r in results(db_session, res.run.id)]
    done = json.loads(texts[1])
    assert done["drawing_changed"] is True
    assert "'barn'" in done["value"]
    assert "#202020" in done["value"]
    assert "no element with id 'cow'" in texts[2]
    doc = json.loads(texts[3])["svg"]
    assert 'transform="translate(10 0)"' in doc
    assert 'opacity="0.9"' in doc


def test_the_inspection_tools_answer_and_refuse_bad_input_in_words(db_session: Session, tmp_path: Path):
    bad = f"<svg {NS}><rect id='barn' width='1' height='1' fill='#ff00ff'/></svg>"
    client = AuthorAndJudge(
        [],
        [
            [_write(1)],
            [call(2, "rollback", version="x")],
            [call(3, "rollback", version=99)],
            [call(4, "rollback", version=2)],
            [call(5, "render", version="nope")],
            [call(6, "render", region={"x": 0, "y": 0, "width": 0, "height": 5})],
            [call(7, "render", region=[10, 10, 80, 60], version="current")],
            [call(8, "compare", a="approved", b="current")],
            [call(9, "lint")],
            [call(10, "measure", ids=["barn", "cow"], texts=[{"text": "hen", "size": 14}, "barn"])],
            [call(11, "list_parts")],
            [call(12, "remove_part", id="")],
            [call(13, "remove_part", ids=["barn"])],
            [call(14, "write_svg", svg=bad)],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=16)
    t = [str(r["text"]) for r in results(db_session, res.run.id)]
    assert "version must be an integer" in t[1]
    assert "no version 99" in t[2].lower()
    assert json.loads(t[3])["restored_from"] == 2
    assert "A version is a number" in t[4]
    assert "width > 0" in t[5]
    assert json.loads(t[6])["rendered"].startswith("version")
    assert json.loads(t[7])["changed_share"] > 0
    assert "warnings" in json.loads(t[8])
    measured = json.loads(t[9])
    assert measured["boxes"]["cow"] is None
    assert "barn" in measured["boxes"]
    assert [s["text"] for s in measured["texts"]] == ["hen", "barn"]
    assert {p["id"] for p in json.loads(t[10])["parts"]} >= {"barn", "hen"}
    assert "empty" in t[11]
    assert json.loads(t[12])["removed"] == ["barn"] or "Error" in t[12]
    assert "not in the palette" in t[13]


def test_malformed_tool_calls_are_refused_in_words_and_change_nothing(db_session: Session, tmp_path: Path):
    fenced = "```svg\n" + GOOD + "\n```"
    client = AuthorAndJudge(
        [],
        [
            [call(1, "write_svg")],
            [call(2, "write_svg", svg="not xml at all <")],
            [call(3, "write_svg", svg=fenced, show=False)],
            [call(4, "set_part")],
            [call(5, "set_part", id="cow", xml="<rect/>")],
            [call(6, "patch_svg")],
            [call(7, "patch_svg", edits=[{"old": "", "new": "x"}])],
            [call(8, "remove_part", id="cow")],
            [call(9, "remove_part", ids=["hen_label"])],
            [call(10, "judge")],
            [complete()],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=12)
    t = [str(r["text"]) for r in results(db_session, res.run.id)]
    assert "pass 'svg'" in t[0]
    assert t[1].startswith("Error")
    assert "auto_fixed" in t[2]
    assert "Pass 'id' and 'xml'" in t[3]
    assert t[4].startswith("Error")
    assert "pass 'edits'" in t[5]
    assert t[6].startswith("Error")
    assert "no part 'cow'" in t[7]
    assert t[8]
    assert t[9].startswith("Error") or "verdict" in t[9]


def test_code_reaches_every_host_function_and_its_errors_come_back_as_exceptions(db_session: Session, tmp_path: Path):
    from strataagent import sandbox

    if not sandbox.RUNNERS["monty"].available():
        pytest.skip("host functions need the Monty sandbox")
    code = (
        "out = {}\n"
        "out['parts'] = [p['id'] for p in list_parts()]\n"
        "out['lint'] = type(lint()).__name__\n"
        "out['measure'] = sorted(measure(['barn'], ['hen'])['boxes'])\n"
        "out['svg'] = len(get_svg('barn'))\n"
        "out['check'] = 'ok' in check()\n"
        'set_part(\'moo\', \'<circle id="moo" cx="5" cy="5" r="3" fill="#202020"/>\')\n'
        "remove_part('moo')\n"
        "errs = []\n"
        "for fn in (lambda: remove_part('cow'), lambda: set_part('barn', '<rect id=\"barn\" fill=\"#ff00ff\"/>'),\n"
        "           lambda: get_svg('cow'), lambda: patch([['zzz', 'y']]), lambda: set_attrs('cow', fill='#202020')):\n"
        "    try:\n"
        "        fn()\n"
        "    except Exception as e:\n"
        "        errs.append(type(e).__name__)\n"
        "out['errors'] = len(errs)\n"
        "out"
    )
    client = AuthorAndJudge([], [[_write(1)], [call(2, "run_python", code=code)]])
    res = _run(db_session, tmp_path, client, max_turns=3)
    done = json.loads(str(results(db_session, res.run.id)[1]["text"]))
    assert "barn" in done["value"]
    assert "'errors': 5" in done["value"], done


def test_tree_helpers_refuse_and_report_in_words():
    doc = (
        f'<svg {NS}><g id="grp" style="fill:#B04030;stroke:#202020"><rect id="a" width="2" height="2" style="fill:#B04030"/>'
        '<text id="t" x="1" y="9">hen<tspan>x</tspan></text></g></svg>'
    )
    with pytest.raises(ValueError, match="characters; the most is"):
        svgsource.parse("<svg>" + "x" * (svgsource.MAX_SOURCE + 1) + "</svg>")
    with pytest.raises(ValueError, match="no element with id 'nope'"):
        svgsource.find(doc, under="nope")
    assert [h["id"] for h in svgsource.find(doc, under="grp", tag="rect")] == ["a"]
    with pytest.raises(ValueError, match="id is not changed"):
        svgsource.set_attrs(doc, "a", {"id": "b"})
    assert "width" not in svgsource.set_attrs(doc, "a", {"width": None}).split('id="a"')[1].split(">")[0]
    assert "<tspan" not in svgsource.set_text(doc, "t", "cow")
    out = svgsource.recolour(doc, {"#b04030": "#202020"})
    assert "B04030" not in out
    assert svgsource.recolour(doc, {"#111111": "#222222"}, ids=["a"]).count("#222222") == 0


def test_paint_in_the_background_colour_is_a_lint_warning_not_a_refusal():
    from strataagent.diagrams import lint

    doc = f'<svg {NS}><rect id="ghost" width="1" height="1" fill="#ffffff"/><rect id="seen" width="1" height="1" fill="#b04030"/></svg>'
    assert not [p for p in _change(doc) if "background colour" in p]
    warnings = lint.lint(svgsource.parse(doc), BRIEF)
    assert any("ghost: painted only in the background colour" in w for w in warnings)
    assert not any("seen" in w for w in warnings)


def test_the_judge_and_complete_refuse_an_empty_drawing_and_emitted_parts_are_checked(
    db_session: Session, tmp_path: Path
):
    from strataagent import sandbox

    if not sandbox.RUNNERS["monty"].available():
        pytest.skip("emit needs the Monty sandbox")
    client = AuthorAndJudge(
        [],
        [
            [call(1, "judge")],
            [complete()],
            [call(3, "run_python", code="emit('<rect width=3')")],
            [call(4, "run_python", code='emit(\'<rect width="3" height="3" fill="#b04030"/>\')')],
            [call(5, "run_python", code='emit(\'<rect id="barn" width="3" height="3" fill="#ff00ff"/>\')')],
            [call(6, "run_python", code="print('nothing emitted')")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=8)
    t = [str(r["text"]) for r in results(db_session, res.run.id)]
    assert "drawing is empty" in t[0]
    assert t[1].lower().startswith("error") or "approved" in t[1]
    assert "not valid SVG" in t[2]
    assert "needs an id" in t[3]
    assert "not in the palette" in t[4]
    assert json.loads(t[5])["drawing_changed"] is False


def test_a_childs_parts_skip_its_background_and_refuse_ids_it_does_not_own():
    from strataagent.diagrams import sections as sec

    spec = sec.SectionSpec(name="s", ids=["hen"])
    child = (
        f'<svg {NS}><rect data-bg="1" width="5" height="5"/><defs/><rect width="2" height="2"/>'
        '<g id="hen"/><g id="hen__wing"/><g id="barn"/></svg>'
    )
    parent = svgsource.empty_source(BRIEF)
    parent = svgsource.set_parts(parent, [("barn", '<g id="barn"/>')])
    parts, problems = sec._parts_from(child, spec, parent)  # pyright: ignore[reportPrivateUsage]
    assert [i for i, _ in parts] == ["hen", "hen__wing"]
    assert any("has no id" in p for p in problems)
    assert any("'barn' is already in the drawing" in p for p in problems)


def test_tools_say_so_when_the_source_cannot_be_read_or_there_is_no_model(db_session: Session, tmp_path: Path):
    from strataagent.tools import ToolContext

    vs = svg_harness.new_session(BRIEF, font_files=[FONT], judge_model="judge", client=None)
    group = svg_harness.build_tool_group(vs)
    ctx = ToolContext(session=db_session, run_id=1, artifact_root=tmp_path)
    vs.source = "this is not xml <"
    for name, args in [
        ("check", {}),
        ("lint", {}),
        ("measure", {}),
        ("render", {}),
        ("compare", {}),
        ("list_parts", {}),
    ]:
        out = group.execute(ctx, name, args)
        assert out.is_error, name
    for name, args in [("judge", {}), ("draw_section", {"sections": [{"ids": ["hen"]}]})]:
        out = group.execute(ctx, name, args)
        assert out.is_error
        assert "no model client" in out.text


def test_a_font_the_author_names_is_set_to_the_briefs_font_instead_of_refused():
    doc = (
        f'<svg {NS} font-family="Arial"><text id="hen_label" x="40" y="140" font-size="14" fill="#202020" '
        'font-family="sans-serif">hen</text><text id="barn_label" x="190" y="140" font-size="14" fill="#202020" '
        'style="font-family:Georgia;font-weight:bold">barn</text></svg>'
    )
    text, problems = svgsource.change(svgsource.empty_source(BRIEF), doc, BRIEF)
    assert not [p for p in problems if "font" in p.lower()], problems
    assert text.count('font-family="Silkscreen"') >= 2
    assert "Georgia" not in text
    assert "font-weight:bold" in text


def test_every_change_answer_carries_the_brief_checks_so_check_is_not_needed_to_see_them(
    db_session: Session, tmp_path: Path
):
    moved = GOOD.replace('x="40" y="80"', 'x="240" y="80"')
    client = AuthorAndJudge([], [[_write(1, moved)], [_write(2)]])
    res = _run(db_session, tmp_path, client, max_turns=3)
    first, second = (json.loads(str(r["text"])) for r in results(db_session, res.run.id)[:2])
    assert first["brief_checks"]["ok"] is False
    assert any("hen is left of barn" in p for p in first["brief_checks"]["positions_not_holding"])
    assert "brief_checks" in second
    assert "positions_not_holding" not in second["brief_checks"]


def test_a_program_whose_parts_were_refused_still_counts_in_a_rebuilt_session(db_session: Session, tmp_path: Path):
    from strataagent import sandbox

    if not sandbox.RUNNERS["monty"].available():
        pytest.skip("code needs the Monty sandbox")
    refused = 'data = [1, 2, 3]\nemit(\'<rect id="barn" width="3" height="3" fill="#ff00ff"/>\')'
    client = AuthorAndJudge(
        [],
        [
            [_write(1)],
            [call(2, "run_python", code=refused)],
            [call(3, "run_python", code="sum(data)")],
        ],
    )
    res = _run(db_session, tmp_path, client, max_turns=4)
    texts = [str(r["text"]) for r in results(db_session, res.run.id)]
    assert "not in the palette" in texts[1]
    assert json.loads(texts[2])["value"] == "6"
    row = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(row.spec_json)
    rebuilt = harness.rebuild_session(db_session, row, spec, root=tmp_path, client=None)
    assert isinstance(rebuilt, svg_harness.SvgSession)
    assert rebuilt.version == 2


def test_a_patch_written_with_the_authors_line_breaks_finds_the_compact_document():
    doc = f'<svg {NS}><g id="a"><rect id="r" x="1" y="2" width="3" height="4"/></g><circle id="c" r="2"/></svg>'
    old = '</g>\n   <circle id="c"\n r="2"/>'
    out = svgsource.patch(doc, [(old, '</g><circle id="c" r="5"/>')])
    assert 'r="5"' in out
    assert 'r="2"' not in out


def test_a_change_says_so_when_the_code_checks_could_not_run(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def broken(self: object, source: str | None = None) -> None:
        raise ValueError("render failed")

    client = AuthorAndJudge([], [[_write(1)]])
    monkeypatch.setattr(svg_harness.SvgSession, "report", broken)
    res = _run(db_session, tmp_path, client, max_turns=2)
    first = json.loads(str(results(db_session, res.run.id)[0]["text"]))
    assert first["brief_checks"] == {"ok": None, "unavailable": "render failed"}
    assert "checks" not in first


def test_a_run_the_judge_approved_nothing_in_returns_its_best_checking_version_flagged_unapproved(
    db_session: Session, tmp_path: Path
):
    stop = call(
        9,
        "Complete",
        status="blocked",
        summary="the judge never approved it",
        criteria=[{"criterion": r, "status": "unmet", "evidence": "none"} for r in BRIEF.criteria()],
    )
    client = AuthorAndJudge([("A", "no")], [[_write(1)], [call(2, "judge")], [stop]])
    res = _run(db_session, tmp_path, client)
    assert res.run.status == "blocked", res
    assert not res.approved
    assert res.unapproved
    assert res.svg_sha256 is not None
    assert res.render_sha256 is not None
    assert any("UNAPPROVED" in n for n in res.notes)
    _, svg = artifacts.read_bytes(db_session, res.svg_sha256, root=tmp_path)
    assert b'id="hen"' in svg
    assert harness.latest_approved(db_session, res.run.id) is None
    stored = harness.latest_unapproved(db_session, res.run.id)
    assert stored is not None
    assert stored.sha256 == res.svg_sha256


def test_a_run_that_drew_nothing_has_no_result_at_all(db_session: Session, tmp_path: Path):
    stop = call(
        9,
        "Complete",
        status="blocked",
        summary="nothing drawn",
        criteria=[{"criterion": r, "status": "unmet", "evidence": "none"} for r in BRIEF.criteria()],
    )
    res = _run(db_session, tmp_path, AuthorAndJudge([], [[stop]]))
    assert not res.approved
    assert not res.unapproved
    assert res.svg_sha256 is None


def test_an_unapproved_run_is_a_flagged_row_that_is_never_met_and_is_exported_with_the_flag(
    db_session: Session, tmp_path: Path
):
    from strataagent.diagrams import arms, export

    stop = call(
        9,
        "Complete",
        status="blocked",
        summary="the judge never approved it",
        criteria=[{"criterion": r, "status": "unmet", "evidence": "none"} for r in BRIEF.criteria()],
    )
    client = AuthorAndJudge([("A", "no")], [[_write(1)], [call(2, "judge")], [stop]])
    rows = pairwise_compare(
        db_session,
        [BRIEF],
        arms=["svg"],
        score=False,
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        experiment="e",
    )
    assert rows[0].status == "blocked"
    assert rows[0].unapproved
    assert not rows[0].met
    again = arms.rows_from_db(db_session, root=tmp_path)
    assert again[0].unapproved
    assert not again[0].met
    manifest = export.export(db_session, ["e"], tmp_path / "out", {BRIEF.title: "t1-hen"}, root=tmp_path)
    assert [d["unapproved"] for d in manifest["drawings"]] == [True]
    label = manifest["drawings"][0]["arm"]
    assert (tmp_path / "out" / label / "t1-hen.svg").read_text().startswith("<svg")
    # worked out once: the second look reads what the first recorded
    assert harness.latest_unapproved(db_session, rows[0].run_id or 0) is not None


def test_a_run_that_cannot_be_replayed_still_has_a_result_without_the_fallback(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    stop = call(
        9,
        "Complete",
        status="blocked",
        summary="no",
        criteria=[{"criterion": r, "status": "unmet", "evidence": "none"} for r in BRIEF.criteria()],
    )
    client = AuthorAndJudge([("A", "no")], [[_write(1)], [call(2, "judge")], [stop]])
    res = _run(db_session, tmp_path, client)

    def diverged(*a: object, **kw: object) -> object:
        raise RuntimeError("Could not rebuild the drawing: a script printed different output on replay.")

    monkeypatch.setattr(harness, "rebuild_session", diverged)
    row = db_session.get_one(AgentRun, res.run.id)
    row.outcome_json = json.dumps({k: v for k, v in json.loads(row.outcome_json or "{}").items() if k != "unapproved"})
    db_session.flush()
    again = harness.finalize(db_session, res.run.id, root=tmp_path)
    assert not again.unapproved
    assert again.svg_sha256 is None


def test_a_run_whose_calls_reuse_an_id_is_rebuilt_with_each_calls_own_result(db_session: Session, tmp_path: Path):
    refused = GOOD.replace("#b04030", "#123456")  # outside the palette: refused, an error result
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")], [[_write(1, refused)], [_write(1)], [call(3, "judge")], [complete()]]
    )
    res = _run(db_session, tmp_path, client)
    assert res.run.status == "done", res
    row = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(row.spec_json)
    rebuilt = harness.rebuild_session(db_session, row, spec, root=tmp_path, client=None)
    assert isinstance(rebuilt, svg_harness.SvgSession)
    assert 'id="hen"' in rebuilt.approved


def test_a_reverted_same_verdict_that_is_good_enough_settles_only_an_approved_drawing():
    from strataagent.diagrams.brief import DiagramBrief
    from strataagent.diagrams.svg_harness import SvgSession

    brief = DiagramBrief.model_validate(
        {"title": "t", "width": 100, "height": 100, "elements": [], "requirements": ["r"]}
    )
    vs = SvgSession(brief=brief, font_files=[], judge_model="m", client=None, source="<svg/>", approved="<svg/>")
    vs.apply_judgement(kept=False, done=True)  # nothing approved yet: a verdict about nothing settles nothing
    assert not vs.approved_done
    vs.apply_judgement(kept=True, done=False)
    vs.apply_judgement(kept=False, done=True)  # a later step judged "same" and good enough: the approved one is
    assert vs.approved_done
    vs.apply_judgement(kept=False, done=False)  # a verdict that settles nothing does not take it back
    assert vs.approved_done


def test_a_ground_the_author_painted_again_is_dropped_so_a_look_without_one_stays_clear():
    brief = make_brief(background="#e8f0d8")
    again = '<rect width="300" height="160" fill="#E8F0D8"/>'
    band = '<rect y="100" width="300" height="60" fill="#e8f0d8"/>'
    open_tag = GOOD.index(">", GOOD.index("<svg")) + 1
    text, _ = svgsource.normalise(GOOD[:open_tag] + again + band + GOOD[open_tag:], brief)
    painted = [el for el in svgsource.parse(text) if el.attrib.get("fill", "").lower() == "#e8f0d8"]
    assert [(el.attrib.get("data-bg"), el.attrib["height"]) for el in painted] == [("1", "160"), (None, "60")]
