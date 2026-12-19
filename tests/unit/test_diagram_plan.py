"""What a diagram run was started from (`diagrams/plan.py`): the starting picture, the steps before the author's first turn, the parts drawn alone."""

import json
from pathlib import Path

from diagram_support import FONT, AuthorAndJudge, call, complete, make_brief, pairwise_compare
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.diagrams import components, gold, layout, plan

SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 160"><rect width="100" height="80" fill="#b04030"/></svg>'
)
BLOCKS = {
    "blocks": [
        {"id": "barn", "shape": "rect", "x": 170, "y": 30, "w": 110, "h": 90, "fill": "barn"},
        {"id": "hen", "shape": "ellipse", "x": 30, "y": 80, "w": 50, "h": 40, "fill": "hen"},
    ]
}
SUBS = {
    "components": [{"id": "barn", "description": "A big red barn."}, {"id": "hen", "description": "A small cream hen."}]
}


class Models(AuthorAndJudge):
    """The scripted author and judge, a layout planner, a components writer and a one-go drawer."""

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if req.system == layout.SYSTEM:
            return llm.LlmResponse(text=json.dumps(BLOCKS))
        if req.system == components.SYSTEM:
            return llm.LlmResponse(text=json.dumps(SUBS))
        if req.system == gold.SYSTEM:
            return llm.LlmResponse(text=SVG)
        return super().complete(req)


def _run(db_session: Session, tmp_path: Path, arm: str, brief_over: dict | None = None) -> int:  # type: ignore[type-arg]
    client = Models([("B", "yes"), ("A", "yes")], [[call(1, "judge")], [complete()]])
    rows = pairwise_compare(
        db_session,
        [make_brief(**(brief_over or {}))],
        arms=[arm],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        experiment="e",
        specialist_run=lambda role, params, app, **kw: {"svg": SVG},
    )
    assert rows[0].error == "", rows[0].error
    return rows[0].run_id or 0


def test_a_run_started_blank_has_an_empty_plan(db_session: Session, tmp_path: Path):
    run_id = _run(db_session, tmp_path, "svg:monty_xml")
    out = plan.run_plan(db_session, run_id, root=tmp_path)
    assert out.start_sha256 is None
    assert out.steps == []
    assert out.parts == []


def test_a_layout_run_shows_its_starting_picture_and_the_layout_the_planner_wrote(db_session: Session, tmp_path: Path):
    run_id = _run(db_session, tmp_path, "svg@layout:p")
    out = plan.run_plan(db_session, run_id, root=tmp_path)
    assert out.start_sha256
    assert [x.role for x in out.steps] == ["layout"]
    assert "barn" in out.steps[0].answer
    assert plan.run_plan(db_session, run_id, root=tmp_path).start_sha256 == out.start_sha256  # stored once


def test_a_parts_run_shows_the_layout_and_the_descriptions_of_the_parts(db_session: Session, tmp_path: Path):
    run_id = _run(db_session, tmp_path, "svg@parts:p+svgdraw-x")
    out = plan.run_plan(db_session, run_id, root=tmp_path)
    assert [x.role for x in out.steps] == ["layout", "components"]
    assert "A big red barn." in out.steps[1].answer


def test_a_gold_run_shows_the_description_it_was_drawn_from_and_the_author_never_read_it(
    db_session: Session, tmp_path: Path
):
    run_id = _run(db_session, tmp_path, "svg@gold:some-llm", {"overview": "A red box at the left."})
    out = plan.run_plan(db_session, run_id, root=tmp_path)
    assert out.start_sha256
    assert [x.role for x in out.steps] == ["drawn in one go from the description"]
    assert "A red box at the left." in out.steps[0].sent


def test_a_run_that_is_not_a_diagram_has_no_plan(db_session: Session):
    from strataagent import engine

    made = engine.create_run(
        db_session, engine.RunSpec(template_name="t", system_prompt="s", model="m", initial_user_message="hi")
    )
    assert plan.run_plan(db_session, made.id) == plan.RunPlan()
