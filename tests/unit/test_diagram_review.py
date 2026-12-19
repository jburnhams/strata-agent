"""Unit tests for the diagram judge as a reviewer (`diagrams/review.py`): the text it is given, the verdict it returns, and the
keep or revert it causes in a real svg run."""

import json
from pathlib import Path
from typing import Any

import pytest
from diagram_support import FONT, AuthorAndJudge, call, complete, make_brief, results, run
from sqlalchemy.orm import Session

from strataagent import engine, llm
from strataagent.diagrams import harness, review, svgsource
from strataagent.models import AgentRun, RunEvent

BRIEF = make_brief()
NS = 'xmlns="http://www.w3.org/2000/svg"'
GOOD = (
    f"<svg {NS}>"
    '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>'
    '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'
    '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'
    '<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text>'
    "</svg>"
)


class Reviewer(AuthorAndJudge):
    """The author's script as usual; a reviewer child run answers from `answers`, one per reviewer turn (a string is the
    summary of a `Complete` call, so a bad one is a bad verdict)."""

    def __init__(self, answers: list[str], author_steps: list[list[llm.LlmToolCall]]) -> None:
        super().__init__([], author_steps)
        self.answers = list(answers)
        self.reviews: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if req.system == review.REVIEW_PROMPT:
            self.reviews.append(req)
            self.models.append(req.model)
            summary = self.answers.pop(0)
            return llm.LlmResponse(tool_calls=[call(7, "Complete", status="done", summary=summary)])
        return super().complete(req)


def _verdict(verdict: str = "better", good: str = "yes", **kw: str) -> str:
    return json.dumps({"verdict": verdict, "good_enough": good, "worst_part": "", "reason": "the diff shows it", **kw})


def _run(db: Session, tmp_path: Path, client: Reviewer, **kw: Any):
    return run(db, tmp_path, client, arm="svg", judge_review=True, **kw)


STEPS = [[call(1, "write_svg", svg=GOOD)], [call(2, "judge")], [complete()]]


def test_a_verdict_is_read_from_a_summary_with_words_or_a_fence_around_it():
    text = "```json\n" + _verdict("same", "no", worst_part="x") + "\n```\nthanks"
    assert review.parse_review(text)["verdict"] == "same"


@pytest.mark.parametrize(
    "text",
    ["", "no json", "[1]", '{"verdict": "best", "good_enough": "yes", "reason": "r"}', _verdict(reason=" ")],
)
def test_a_summary_that_is_not_a_verdict_is_refused(text: str):
    with pytest.raises(ValueError, match="answer"):
        review.parse_review(text)


def test_the_diff_names_each_element_that_changed_and_the_measurements_are_quotable():
    after = GOOD.replace('fill="#b04030"', 'fill="#a03020"').replace('<text id="hen_label"', '<text id="hen_label2"')
    approved = svgsource.change(svgsource.empty_source(BRIEF), GOOD, BRIEF)[0]
    candidate = svgsource.change(approved, after, BRIEF)[0]
    changes = review.element_changes(approved, candidate)
    assert "~ changed barn" in changes
    assert "#a03020" in changes
    assert "+ added hen_label2" in changes
    assert "- removed hen_label" in changes
    diff = review.line_diff(approved, candidate)
    assert diff.startswith("--- approved.svg")
    assert "#a03020" in diff
    assert review.element_changes(approved, approved).startswith("(no element")
    rep = svgsource.check_source(approved, BRIEF, [FONT])
    text = review.measurements(rep, BRIEF)
    assert "code problems: 0" in text
    assert "HOLDS" in text
    assert "hen at (40,80)-(80,120)" in text
    broken = svgsource.check_source(svgsource.empty_source(BRIEF), BRIEF, [FONT])
    assert "missing elements: barn, hen" in review.measurements(broken, BRIEF)


def test_a_reviewer_who_says_better_and_good_enough_ends_the_run_approved(db_session: Session, tmp_path: Path):
    client = Reviewer([_verdict()], STEPS)
    res = _run(db_session, tmp_path, client)
    assert res.run.status == "done", res
    assert res.approved
    assert res.judgements == 1
    assert client.judge_calls == 0  # the pairwise judge was never asked
    first = client.reviews[0]
    text = json.dumps(first.messages)
    assert "What changed, element by element" in text
    assert "artifact://" in text
    assert {str(t.get("name") or t.get("function", {}).get("name")) for t in first.tools} >= {
        "Read",
        "Grep",
        "InspectXml",
        "InspectImage",
        "Complete",
    }
    assert json.loads(db_session.get_one(AgentRun, res.run.id).spec_json)["context"]["judge_review"] is True


def test_a_worse_verdict_reverts_and_the_author_is_told_why(db_session: Session, tmp_path: Path):
    answer = _verdict("worse", "no", worst_part="hen is left of barn", citation=BRIEF.rubric()[0], reason="it moved")
    client = Reviewer([answer], [[call(1, "write_svg", svg=GOOD)], [call(2, "judge")], [call(3, "get_svg")]])
    res = _run(db_session, tmp_path, client, max_turns=3)
    verdict = json.loads(results(db_session, res.run.id)[1]["text"])
    assert verdict["kept"] is False
    assert verdict["approved_version"] == 0
    assert "unverified" not in json.dumps(verdict)


def test_a_complaint_citing_nothing_in_the_list_does_not_count_when_the_judge_must_cite(
    db_session: Session, tmp_path: Path
):
    answer = _verdict("same", "no", worst_part="needs a sixth arrow", citation="a line nobody wrote")
    client = Reviewer([answer], STEPS)
    res = _run(db_session, tmp_path, client, judge_cites=True)
    verdict = json.loads(results(db_session, res.run.id)[1]["text"])
    assert verdict["verdict"] == "same"
    assert verdict["finding"] == ""  # no complaint stands, so the author is not sent after a sixth arrow


def test_a_reply_that_is_no_verdict_is_asked_for_once_more(db_session: Session, tmp_path: Path):
    client = Reviewer(["I think it is fine", _verdict()], STEPS)
    res = _run(db_session, tmp_path, client)
    assert res.approved
    assert len(client.reviews) == 2


def test_two_bad_replies_leave_the_drawing_unapproved_and_say_the_judge_could_not_run(
    db_session: Session, tmp_path: Path
):
    client = Reviewer(["no", "still no"], [[call(1, "write_svg", svg=GOOD)], [call(2, "judge")], [call(3, "get_svg")]])
    res = _run(db_session, tmp_path, client, max_turns=3)
    out = results(db_session, res.run.id)[1]
    assert out["is_error"]
    assert "the judge could not run" in out["text"]
    assert res.run.status == "budget_exhausted"


def test_a_reviewing_judge_is_for_the_svg_arm(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="svg arm"):
        harness.run_diagram(
            db_session, make_brief(), font_files=[FONT], llm_client=Reviewer([], []), root=tmp_path, judge_review=True
        )


def test_the_reviews_child_runs_are_recorded_under_the_authors_run(db_session: Session, tmp_path: Path):
    client = Reviewer([_verdict()], STEPS)
    res = _run(db_session, tmp_path, client)
    kids = db_session.query(AgentRun).filter(AgentRun.parent_run_id == res.run.id).all()
    assert [k.template_name for k in kids] == [review.REVIEW_TEMPLATE]
    assert db_session.query(RunEvent).filter(RunEvent.run_id == kids[0].id).count() > 0


def test_the_reviewers_cost_counts_as_judge_spend(db_session: Session, tmp_path: Path):
    client = Reviewer([_verdict()], STEPS)
    res = _run(db_session, tmp_path, client)
    kid = db_session.query(AgentRun).filter(AgentRun.parent_run_id == res.run.id).one()
    kid.cost_usd = 0.25
    db_session.commit()
    assert harness.judge_cost(db_session, res.run.id) == 0.25


def test_the_svg_arm_reviews_by_default_and_the_pairwise_judge_is_an_opt_out(db_session: Session, tmp_path: Path):
    client = Reviewer([_verdict()], STEPS)
    res = harness.run_diagram(
        db_session, BRIEF, font_files=[FONT], llm_client=client, root=tmp_path, arm="svg", max_turns=10
    )
    assert res.approved
    assert client.judge_calls == 0
    spec = json.loads(db_session.get_one(AgentRun, res.run.id).spec_json)
    assert spec["context"]["judge_review"] is True
    pairwise = AuthorAndJudge([("B", "yes"), ("A", "yes")], STEPS)
    res = run(db_session, tmp_path, pairwise, arm="svg")  # the helper opts out
    assert pairwise.judge_calls == 2
    spec = json.loads(db_session.get_one(AgentRun, res.run.id).spec_json)
    assert spec["context"]["judge_review"] is False


def test_a_run_recorded_before_the_reviewer_existed_is_replayed_with_the_pairwise_judge(
    db_session: Session, tmp_path: Path
):
    pairwise = AuthorAndJudge([("B", "yes"), ("A", "yes")], STEPS)
    res = run(db_session, tmp_path, pairwise, arm="svg")
    row = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(row.spec_json)
    del spec.context["judge_review"]  # what an older run's record looks like
    vs = harness.rebuild_session(db_session, row, spec, root=tmp_path, client=None)
    assert vs.judge_review is False  # type: ignore[attr-defined]
