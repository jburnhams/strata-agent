"""The picture built from its parts (`diagrams/components.py`): a sub-specification per element, each drawn alone in its planned box, the author assembles."""

import json
from pathlib import Path

import pytest
from diagram_support import FONT, AuthorAndJudge, call, complete, make_brief, pairwise_compare
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.diagrams import components, layout
from strataagent.diagrams.brief import JudgeSpec
from strataagent.models import AgentRun

BLOCKS = {
    "blocks": [
        {"id": "barn", "shape": "rect", "x": 170, "y": 30, "w": 110, "h": 90, "fill": "barn"},
        {"id": "hen", "shape": "ellipse", "x": 30, "y": 80, "w": 50, "h": 40, "fill": "hen"},
    ]
}
SUBS = {
    "components": [{"id": "barn", "description": "A big red barn."}, {"id": "hen", "description": "A small cream hen."}]
}
SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="5" height="5" fill="#b04030"/></svg>'


class Planner(AuthorAndJudge):
    """The scripted author and judge, a layout planner answering `BLOCKS` and a components writer answering `SUBS` (their requests are kept)."""

    def __init__(self, *a, **kw) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*a, **kw)
        self.component_requests: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if req.system == layout.SYSTEM:
            return llm.LlmResponse(text=json.dumps(BLOCKS))
        if req.system == components.SYSTEM:
            self.component_requests.append(req)
            return llm.LlmResponse(text=json.dumps(SUBS))
        return super().complete(req)


def test_an_answer_gives_a_description_for_the_briefs_own_elements_only():
    out = components.parse(
        json.dumps({"components": [*SUBS["components"], {"id": "ghost", "description": "x"}]}), make_brief()
    )
    assert out == {"barn": "A big red barn.", "hen": "A small cream hen."}
    with pytest.raises(ValueError, match="describes none"):
        components.parse('{"components": []}', make_brief())


def test_the_writer_reads_what_the_author_reads_unless_it_is_told_to_read_the_whole_brief(
    db_session: Session, tmp_path: Path
):
    brief = make_brief(spec=JudgeSpec(intent="SECRET-INTENT"))
    client = Planner([], [])
    components.sub_specs(db_session, brief, model="m", client=client, root=tmp_path)
    assert "SECRET" not in str(client.component_requests[0].messages)
    components.sub_specs(db_session, brief, model="m", client=client, root=tmp_path, full=True)
    assert "SECRET-INTENT" in str(client.component_requests[1].messages)


def test_a_part_is_one_element_under_its_draft_id_with_its_detailed_description_inside_its_box():
    brief = make_brief()
    box = components.box_of(brief, layout.Block(id="hen", shape="ellipse", x=30, y=80, w=50, h=40))
    sub = components.part_brief(brief, brief.elements[1], "A small cream hen.", box)
    assert [e.id for e in sub.elements] == ["draft__hen"]
    assert sub.elements[0].what == "A small cream hen."
    assert sub.labels == []
    assert sub.relations == []
    assert sub.region == box
    assert 0 <= box[0] <= 30
    assert box[0] + box[2] <= brief.width


def test_a_part_agents_drawing_gives_only_that_part(db_session: Session, tmp_path: Path):
    source = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 160"><rect data-bg="1" id="bg" width="300" height="160"/>'
        '<g id="draft__hen"><rect id="draft__hen__1" width="5" height="5"/></g><rect id="stray" width="1" height="1"/></svg>'
    )
    xml = components.parts_of(source, "draft__hen")
    assert 'id="draft__hen"' in xml
    assert "stray" not in xml
    assert "bg" not in xml


def test_each_element_is_drawn_in_its_box_by_a_specialist_or_a_part_agent(db_session: Session, tmp_path: Path):
    brief = make_brief()
    client = Planner([], [])
    asked: list[dict[str, object]] = []

    def run(role: str, params: dict[str, object], app: str, **kw: object) -> dict[str, object]:
        asked.append(params)
        return {"svg": SVG}

    xml, info = components.assemble(
        db_session, brief, planner="m", drawer="svgdraw-x", client=client, root=tmp_path, run=run
    )
    assert xml.startswith('<g id="draft">')
    assert 'id="draft__barn"' in xml
    assert 'id="draft__hen"' in xml
    assert [str(p["prompt"]) for p in asked] == ["A big red barn.", "A small cream hen."]
    assert info["missing"] == []
    seen: list[str] = []

    def draw_part(sub):  # type: ignore[no-untyped-def]
        seen.append(sub.elements[0].id)
        return (
            None
            if sub.elements[0].id == "draft__hen"
            else f'<svg xmlns="http://www.w3.org/2000/svg"><g id="{sub.elements[0].id}"><rect id="{sub.elements[0].id}__1" width="3" height="3"/></g></svg>'
        )

    xml, info = components.assemble(
        db_session, brief, planner="m", drawer="", client=client, root=tmp_path, draw_part=draw_part
    )
    assert seen == ["draft__barn", "draft__hen"]
    assert 'id="draft__barn"' in xml
    assert "draft__hen" not in xml
    assert info["missing"] == ["hen"]  # left to the author


def test_an_author_started_from_parts_is_told_to_assemble_them_and_every_call_is_the_arms_cost(
    db_session: Session, tmp_path: Path
):
    client = Planner([("B", "yes"), ("A", "yes")], [[call(1, "judge")], [complete()]])

    def run(role: str, params: dict[str, object], app: str, **kw: object) -> dict[str, object]:
        return {"svg": SVG}

    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["svg@parts:planner+svgdraw-x"],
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
    assert "drawn on its own" in row.spec_json
    linked = db_session.query(AgentRun).filter(
        AgentRun.parent_run_id == row.id, AgentRun.template_name.in_([layout.TEMPLATE, components.TEMPLATE])
    )
    assert {r.template_name for r in linked} == {layout.TEMPLATE, components.TEMPLATE}


def test_two_long_element_ids_that_start_alike_get_two_parts_and_every_part_id_fits():
    a, b = "a" * 30, "a" * 30 + "b"
    assert components.part_id(a) != components.part_id(b)
    assert len(components.part_id(a)) <= 32
    assert components.part_id("hen") == "draft__hen"


def test_no_part_drawn_says_why_and_a_failed_assemble_names_the_part_runs_it_made(db_session: Session, tmp_path: Path):
    brief = make_brief()

    def broken(sub):  # type: ignore[no-untyped-def]
        raise RuntimeError("the judge must differ from the author")

    with pytest.raises(ValueError, match="the judge must differ"):
        components.assemble(
            db_session, brief, planner="m", drawer="", client=Planner([], []), root=tmp_path, draw_part=broken
        )


def test_the_writer_asks_again_once_when_its_answer_cannot_be_read(db_session: Session, tmp_path: Path):
    class Fumbler(Planner):
        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            if req.system == components.SYSTEM:
                self.component_requests.append(req)
                text = "not json" if len(self.component_requests) == 1 else json.dumps(SUBS)
                return llm.LlmResponse(text=text)
            return super().complete(req)

    client = Fumbler([], [])
    described, run_ids = components.sub_specs(db_session, make_brief(), model="m", client=client, root=tmp_path)
    assert described["hen"] == "A small cream hen."
    assert len(run_ids) == 2


def test_the_whole_brief_writer_sees_the_overview_the_author_sees(db_session: Session, tmp_path: Path):
    client = Planner([], [])
    brief = make_brief(overview="A barn on the right, a hen on the left.")
    components.sub_specs(db_session, brief, model="m", client=client, root=tmp_path, full=True)
    assert "A barn on the right" in str(client.component_requests[0].messages)
