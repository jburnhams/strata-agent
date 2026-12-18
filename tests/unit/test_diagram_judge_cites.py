"""A judge that has to cite (`--judge-cites`): a complaint counts only when it quotes a line of the requirements it was given."""

import json
from pathlib import Path

import pytest
from diagram_support import FONT, AuthorAndJudge, call, complete, make_brief
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.diagrams import arms, judge
from strataagent.models import AgentRun
from strataagent.models import AgentRun, RunEvent
from strataagent.redraw.judge import ground

GOOD = (
    '<svg xmlns="http://www.w3.org/2000/svg"><rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>'
    '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'
    '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'
    '<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text></svg>'
)
RUBRIC = ["[hen] a small cream hen", "The picture prints exactly these labels and no other words: hen; barn"]


def test_a_complaint_stands_only_when_it_quotes_a_line_of_the_list():
    said = {"closer": "B", "good_enough": "no", "worst_part": "hen too big", "worst_element": "hen", "reason": "r"}
    kept = ground({**said, "citation": "[HEN]  a small   cream hen"}, RUBRIC)  # case and spacing aside
    assert kept["good_enough"] == "no"
    assert kept["worst_part"] == "hen too big"
    part = ground({**said, "citation": "no other words: hen; barn"}, RUBRIC)  # a clear part of a line
    assert part["good_enough"] == "no"
    for cited in ("", "the depth is weak", "hen"):  # nothing quoted, a line that is not there, too short a part
        dropped = ground({**said, "citation": cited}, RUBRIC)
        assert dropped["good_enough"] == "yes"
        assert dropped["worst_part"] == ""
        assert dropped["ungrounded"] == "hen too big"
    fine = {**said, "good_enough": "yes"}
    assert ground(fine, RUBRIC) == fine


class Citing(AuthorAndJudge):
    """The scripted judge, answering the citing prompt with a complaint and the given citation."""

    def __init__(self, citation: str, *a, **kw) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*a, **kw)
        self.citation = citation

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if req.system == judge.CITED_PROMPT:
            self.judge_requests.append(req)
            closer, good = self.verdicts[self.judge_calls]
            self.judge_calls += 1
            verdict = {
                "closer": closer,
                "good_enough": good,
                "worst_part": "the hen is not small",
                "worst_element": "hen",
                "citation": self.citation,
                "reason": "r",
            }
            return llm.LlmResponse(text=json.dumps(verdict))
        return super().complete(req)


def _run(db_session: Session, tmp_path: Path, citation: str):  # type: ignore[no-untyped-def]
    client = Citing(
        citation,
        [("B", "no"), ("A", "no")],
        [[call(1, "write_svg", svg=GOOD)], [call(2, "judge")], [complete()]],
    )
    brief = make_brief()
    rows = arms.compare(
        db_session,
        [brief],
        arms=["svg"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        max_turns=6,
        judge_cites=True,
    )
    return rows[0], client, brief


def test_a_complaint_that_cites_nothing_does_not_stop_the_author_from_finishing(db_session: Session, tmp_path: Path):
    row, client, _ = _run(db_session, tmp_path, "")
    assert row.error == "", row.error
    assert row.met
    assert client.judge_requests[0].system == judge.CITED_PROMPT
    assert "judge_cites" in db_session.get_one(AgentRun, row.run_id or 0).spec_json


def test_a_complaint_that_cites_a_requirement_still_blocks_the_finish(db_session: Session, tmp_path: Path):
    brief = make_brief()
    row, _client, _ = _run(db_session, tmp_path, brief.rubric()[0])
    assert not row.met
    assert row.error == "", row.error
    assert not row.met
    seen = [
        json.loads(json.loads(e.payload_json)["text"])
        for e in db_session.query(RunEvent).filter(RunEvent.run_id == row.run_id, RunEvent.kind == "tool_result")
        if json.loads(e.payload_json).get("name") == "judge"
    ]
    assert seen
    assert all(v["good_enough_to_stop"] == "no" and "ignored_complaint" not in v for v in seen)
    assert seen[0]["citation"] == brief.rubric()[0]


def test_a_shapes_arm_is_refused_up_front_for_a_citing_judge(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="svg arms"):
        arms.compare(db_session, [make_brief()], arms=["shapes", "svg"], root=tmp_path, judge_cites=True)


def test_the_citation_shown_is_the_one_of_the_complaint_that_stood():
    said = {"closer": "B", "good_enough": "no", "worst_part": "x", "worst_element": "hen", "reason": "r"}
    assert ground({**said, "citation": "nothing like it"}, RUBRIC)["citation"] == ""
