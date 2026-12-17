"""The layout sketch as a starting drawing (`diagrams/layout.py`): one model call places each element in a simple shape, and the author starts from it."""

import json
from pathlib import Path

import pytest
from diagram_support import FONT, AuthorAndJudge, call, complete, make_brief
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.diagrams import arms, layout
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
    rows = arms.compare(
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
