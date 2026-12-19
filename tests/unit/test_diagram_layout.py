"""The layout sketch as a starting drawing (`diagrams/layout.py`): one model call places each element in a simple shape, and the author starts from it."""

import json
from pathlib import Path

import pytest
from diagram_support import FONT, AuthorAndJudge, call, complete, make_brief, pairwise_compare
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.diagrams import layout
from strataagent.diagrams.brief import JudgeSpec
from strataagent.models import AgentRun

ANSWER = {
    "blocks": [
        {"id": "barn", "shape": "rect", "x": 170, "y": 30, "w": 110, "h": 90, "fill": "barn"},
        {"id": "hen", "shape": "ellipse", "x": 30, "y": 80, "w": 50, "h": 40, "fill": "hen"},
        {"id": "nothing", "shape": "rect", "x": 0, "y": 0, "w": 5, "h": 5, "fill": "ink"},
    ]
}


class WithLayout(AuthorAndJudge):
    """The scripted author and judge, and a layout model that answers `answer` (the layout calls are recorded)."""

    def __init__(self, answer: str, *a, **kw) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*a, **kw)
        self.answer = answer
        self.layout_requests: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if req.system == layout.SYSTEM:
            self.layout_requests.append(req)
            return llm.LlmResponse(text=self.answer)
        return super().complete(req)


def test_the_layout_model_reads_what_the_author_reads_and_never_the_judges_specification():
    spec = JudgeSpec(intent="SECRET-INTENT", facts=["SECRET-FACT"])
    text = layout.task_text(make_brief(spec=spec))
    assert "barn: a red barn" in text
    assert "hen left_of barn" in text
    assert "300 x 160" in text
    assert "SECRET" not in text


def test_an_answer_becomes_blocks_for_the_briefs_elements_only():
    blocks = layout.parse("```json\n" + json.dumps(ANSWER) + "\n```", make_brief())
    assert [b.id for b in blocks] == ["barn", "hen"]  # a block for an unknown id is dropped


@pytest.mark.parametrize(
    "text", ["no json here", '{"blocks": []}', '{"blocks": [{"id": "ghost", "x": 1, "y": 1, "w": 2, "h": 2}]}']
)
def test_an_answer_with_no_usable_block_says_what_is_wrong(text: str):
    with pytest.raises(ValueError, match="layout answer"):
        layout.parse(text, make_brief())


def test_the_sketch_is_drawn_at_the_canvas_scale_in_the_briefs_colours():
    b = make_brief()
    xml = layout.specialist.fit(
        layout.to_svg(b, layout.parse(json.dumps(ANSWER), b)), layout.specialist.DRAFT_ID, (0.0, 0.0, 300.0, 160.0), b
    )[0]
    assert xml.startswith('<g id="draft"')
    assert "scale(1.0000)" in xml
    assert 'fill="#b04030"' in xml
    assert "<ellipse" in xml


def test_the_draft_is_one_stored_run_and_an_unreadable_answer_is_asked_again(db_session: Session, tmp_path: Path):
    client = WithLayout("not json", [], [])
    with pytest.raises(ValueError, match="layout answer"):
        layout.draft(db_session, make_brief(), model="m", client=client, root=tmp_path, experiment="x")
    assert len(client.layout_requests) == 2  # one retry
    runs = db_session.query(AgentRun).filter(AgentRun.template_name == layout.TEMPLATE).all()
    assert len(runs) == 2
    good = WithLayout(json.dumps(ANSWER), [], [])
    xml, answer = layout.draft(db_session, make_brief(), model="m", client=good, root=tmp_path, experiment="x")
    assert xml.startswith('<g id="draft"')
    assert [b["id"] for b in answer["blocks"]] == ["barn", "hen"]


def test_an_author_started_from_a_layout_sees_it_as_the_draft(db_session: Session, tmp_path: Path):
    client = WithLayout(json.dumps(ANSWER), [("B", "yes"), ("A", "yes")], [[call(1, "judge")], [complete()]])
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["svg@layout:some-model"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        experiment="e",
    )
    assert rows[0].error == "", rows[0].error
    assert len(client.layout_requests) == 1
    row = db_session.get_one(AgentRun, rows[0].run_id or 0)
    assert "rough layout sketch" in row.spec_json
    assert "draft" in row.spec_json
    # an export keeps the starting picture and the layout step before the author's turn, for judging the intermediate result
    from strataagent.diagrams import export

    out = tmp_path / "export"
    manifest = export.export(
        db_session,
        ["e"],
        out,
        {make_brief().title: "t1-hen"},
        root=tmp_path,
        rename={("e", "agent+layout-some-model"): "sketch"},
    )
    drawing = manifest["drawings"][0]
    assert drawing["arm"] == "sketch"
    assert drawing["start"] is True
    assert drawing["before"][0]["role"] == "layout"
    assert "barn" in drawing["before"][0]["answer"]
    assert (out / "sketch" / "t1-hen.start.png").read_bytes().startswith(b"\x89PNG")


def test_the_layout_described_in_words_names_each_element_where_it_sits_and_how_big():
    b = make_brief()
    text = layout.description(b, layout.parse(json.dumps(ANSWER), b))
    assert text.startswith("A hen beside a barn.")
    assert "a red barn, large, halfway down, on the right." in text
    assert "a small cream hen, medium, halfway down, on the left." in text


def test_a_specialist_can_draw_from_the_layout_and_the_author_starts_from_that(db_session: Session, tmp_path: Path):
    asked: list[dict[str, object]] = []

    def run(role: str, params: dict[str, object], app: str, **kw: object) -> dict[str, object]:
        assert (
            not db_session.in_transaction()
        )  # a specialist may take minutes: no connection sits idle in a transaction meanwhile
        asked.append({"role": role, **params, **kw})
        return {
            "svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="5" height="5" fill="#b04030"/></svg>'
        }

    xml, answer = layout.draft(
        db_session,
        make_brief(),
        model="m",
        client=WithLayout(json.dumps(ANSWER), [], []),
        root=tmp_path,
        specialist_model="svgdraw-x",
        run=run,
    )
    assert xml.startswith('<g id="draft"')
    assert asked[0]["role"] == "svg-draw"
    assert asked[0]["model"] == "svgdraw-x"
    assert "a red barn, large, halfway down, on the right." in str(asked[0]["prompt"])
    assert [b["id"] for b in answer["blocks"]] == ["barn", "hen"]


def test_a_line_may_run_left_or_up_and_an_unknown_shape_or_colour_is_read_leniently():
    b = make_brief()
    answer = {
        "blocks": [
            {"id": "barn", "shape": "line", "x": 200, "y": 100, "w": -80, "h": -40, "fill": "barn"},
            {"id": "hen", "shape": "blob", "x": 30, "y": 80, "w": 50, "h": 40, "fill": "nonsense"},
        ]
    }
    blocks = layout.parse(json.dumps(answer), b)
    assert [x.id for x in blocks] == ["barn", "hen"]  # the leftward line survives
    assert blocks[1].shape == "rect"  # a shape the prompt does not offer is a box
    svg = layout.to_svg(b, blocks)
    assert 'x2="120.0" y2="60.0"' in svg
    ink = b.palette.get("ink") or next(iter(b.palette.values()))
    assert f'fill="{ink}"' in svg  # an unknown colour is the ink, not the ground


def test_a_layout_with_a_specialist_is_worded_as_that_drawing_and_every_layout_call_is_part_of_the_arms_cost(
    db_session: Session, tmp_path: Path
):
    def run(role: str, params: dict[str, object], app: str, **kw: object) -> dict[str, object]:
        return {
            "svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="5" height="5" fill="#b04030"/></svg>'
        }

    client = WithLayout("not json", [("B", "yes"), ("A", "yes")], [[call(1, "judge")], [complete()]])
    asked = iter(["not json", json.dumps(ANSWER)])  # the first answer cannot be read: two layout runs
    client.complete = lambda req, _super=client.complete: (  # type: ignore[method-assign]
        llm.LlmResponse(text=next(asked)) if req.system == layout.SYSTEM else _super(req)
    )
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["svg@layout:p+svgdraw-x"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        experiment="e",
        specialist_run=run,
    )
    assert rows[0].error == "", rows[0].error
    row = db_session.get_one(AgentRun, rows[0].run_id or 0)
    assert "rough layout sketch" not in row.spec_json  # a specialist's drawing, not a sketch of blocks
    assert "svgdraw-x" in row.spec_json
    layout_runs = db_session.query(AgentRun).filter(AgentRun.template_name == layout.TEMPLATE).all()
    assert len(layout_runs) == 2
    assert {r.parent_run_id for r in layout_runs} == {row.id}  # both calls are the arm's cost


def test_an_arm_with_an_empty_specialist_is_a_block_sketch_like_one_with_none(db_session: Session, tmp_path: Path):
    client = WithLayout(json.dumps(ANSWER), [("B", "yes"), ("A", "yes")], [[call(1, "judge")], [complete()]])
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["svg@layout:p+"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        experiment="e",
    )
    assert rows[0].error == "", rows[0].error
    assert "rough layout sketch" in db_session.get_one(AgentRun, rows[0].run_id or 0).spec_json
