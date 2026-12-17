"""The gold start (`diagrams/gold.py`): a description of the finished picture drawn once, and the author starts from that drawing."""

from pathlib import Path

import pytest
from diagram_support import FONT, AuthorAndJudge, call, complete, make_brief
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.diagrams import arms, gold
from strataagent.models import AgentRun

SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 160"><rect width="100" height="80" fill="#b04030"/></svg>'
)
DESC = "A red box at the left."


class Drawer(AuthorAndJudge):
    """The scripted author and judge, and a drawing model that answers `answer` (its requests are kept)."""

    def __init__(self, answer: str, *a, **kw) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*a, **kw)
        self.answer = answer
        self.requests: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if req.system == gold.SYSTEM:
            self.requests.append(req)
            return llm.LlmResponse(text=f"Here it is:\n{self.answer}")
        return super().complete(req)


def test_a_brief_with_no_description_cannot_be_drawn_from(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="no description"):
        gold.draft(db_session, make_brief(), model="m", client=Drawer(SVG, [], []), root=tmp_path)


def test_an_llm_draws_the_description_once_and_a_specialist_by_its_name(db_session: Session, tmp_path: Path):
    brief = make_brief(overview=DESC)
    client = Drawer(SVG, [], [])
    xml, info = gold.draft(db_session, brief, model="some-llm", client=client, root=tmp_path, experiment="x")
    assert xml.startswith('<g id="draft"')
    assert DESC in str(client.requests[0].messages)
    assert len(info["run_ids"]) == 1
    asked: list[dict[str, object]] = []

    def run(role: str, params: dict[str, object], app: str, **kw: object) -> dict[str, object]:
        asked.append({**params, **kw})
        return {"svg": SVG}

    xml, info = gold.draft(db_session, brief, model="svgdraw-x", client=client, root=tmp_path, run=run)
    assert xml.startswith('<g id="draft"')
    assert asked[0]["prompt"] == DESC
    assert asked[0]["model"] == "svgdraw-x"
    assert info["run_ids"] == []


def test_an_unreadable_answer_is_asked_again_then_refused(db_session: Session, tmp_path: Path):
    client = Drawer("no svg here", [], [])
    with pytest.raises(ValueError, match="complete SVG"):
        gold.draft(db_session, make_brief(overview=DESC), model="m", client=client, root=tmp_path)
    assert len(client.requests) == 2


def test_the_author_starts_from_the_drawing_and_never_reads_the_description(db_session: Session, tmp_path: Path):
    client = Drawer(SVG, [("B", "yes"), ("A", "yes")], [[call(1, "judge")], [complete()]])
    rows = arms.compare(
        db_session,
        [make_brief(overview=DESC)],
        arms=["svg@gold:some-llm"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        experiment="e",
    )
    assert rows[0].error == "", rows[0].error
    row = db_session.get_one(AgentRun, rows[0].run_id or 0)
    assert "one go from a simple description" in row.spec_json
    assert DESC not in row.spec_json
    linked = (
        db_session.query(AgentRun)
        .filter(AgentRun.parent_run_id == row.id, AgentRun.template_name == gold.TEMPLATE)
        .count()
    )
    assert linked == 1
