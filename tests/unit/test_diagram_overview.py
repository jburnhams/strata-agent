"""The overview in a brief (`diagrams/overview.py`): written with the whole specification, or backwards from a finished drawing, and read by the author."""

import json
from pathlib import Path

from diagram_support import AuthorAndJudge, make_brief
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.diagrams import overview
from strataagent.diagrams.brief import DiagramBrief, JudgeSpec
from strataagent.models import AgentRun


class Writer(AuthorAndJudge):
    """The scripted author and judge, and an overview writer that answers `text` (its requests are kept)."""

    def __init__(self, text: str, *a, **kw) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*a, **kw)
        self.text = text
        self.requests: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if req.system in (overview.SYSTEM, overview.SYSTEM_BACK):
            self.requests.append(req)
            return llm.LlmResponse(text=self.text)
        return super().complete(req)


def test_the_author_reads_the_overview_as_a_part_of_the_brief_and_without_one_nothing_changes():
    b = make_brief()
    assert "Layout overview" not in b.to_text()
    assert "barn at the right" in b.model_copy(update={"overview": "barn at the right"}).to_text()


def _corpus(tmp_path: Path) -> Path:
    src = tmp_path / "corpus"
    src.mkdir()
    (src / "index.json").write_text("[]")
    (src / "t1-barn.json").write_text(make_brief(spec=JudgeSpec(intent="THE-INTENT")).model_dump_json())
    return src


def test_the_writer_reads_the_whole_brief_and_the_copy_has_the_overview(db_session: Session, tmp_path: Path):
    client = Writer("The barn sits right.", [], [])
    done = overview.add_to_corpus(
        db_session, _corpus(tmp_path), tmp_path / "out", model="m", client=client, experiment="x"
    )
    assert done == [make_brief().title]
    assert "THE-INTENT" in str(client.requests[0].messages)  # written with the specification
    copy = DiagramBrief.model_validate(json.loads((tmp_path / "out" / "t1-barn.json").read_text()))
    assert copy.overview == "The barn sits right."
    assert (tmp_path / "out" / "index.json").is_file()
    run = db_session.query(AgentRun).filter(AgentRun.template_name == overview.TEMPLATE).one()
    assert "x" in run.spec_json


def test_written_backwards_the_writer_sees_the_drawing_and_never_the_specification(db_session: Session, tmp_path: Path):
    drawings = tmp_path / "drawings"
    drawings.mkdir()
    (drawings / "t1-barn.svg").write_text("<svg>DRAWN</svg>")
    client = Writer("A red block at the right.", [], [])
    overview.add_to_corpus(db_session, _corpus(tmp_path), tmp_path / "out", model="m", client=client, drawings=drawings)
    sent = str(client.requests[0].messages)
    assert "DRAWN" in sent
    assert "THE-INTENT" not in sent
    assert client.requests[0].system == overview.SYSTEM_BACK


def test_a_brief_with_no_drawing_is_left_out_of_the_backwards_corpus(db_session: Session, tmp_path: Path):
    drawings = tmp_path / "drawings"
    drawings.mkdir()
    done = overview.add_to_corpus(
        db_session, _corpus(tmp_path), tmp_path / "out", model="m", client=Writer("x", [], []), drawings=drawings
    )
    assert done == []
