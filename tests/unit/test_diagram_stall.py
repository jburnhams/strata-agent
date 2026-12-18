"""No progress: a judge that gives the same complaint again is asked to look again, then the author may stop on it."""

from pathlib import Path

from diagram_support import FONT, AuthorAndJudge, call, complete, make_brief
from sqlalchemy.orm import Session

from strataagent.diagrams import arms, judge
from strataagent.redraw.judge import Judgement

GOOD = (
    '<svg xmlns="http://www.w3.org/2000/svg"><rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>'
    '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'
    '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'
    '<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text></svg>'
)


def _said(part: str, element: str = "hen", done: str = "no") -> Judgement:
    return Judgement(verdict="same", done=done, worst_part=part, worst_element=element)  # type: ignore[arg-type]


def test_the_same_complaint_is_the_same_in_other_case_and_punctuation_and_nearly_the_same_in_most_words():
    a = judge.finding_key(_said("The Pupil leader ends on the iris."))
    assert a == "hen the pupil leader ends on the iris"
    assert judge.same_finding(a, judge.finding_key(_said("the pupil leader ends on the iris")))
    assert judge.same_finding(a, judge.finding_key(_said("The pupil leader still ends on the iris")))
    assert not judge.same_finding(a, judge.finding_key(_said("depth is weak", element="path")))
    assert judge.finding_key(_said("anything", done="yes")) == ""  # good enough is no complaint
    assert not judge.same_finding("", "")


def test_a_complaint_given_three_times_lets_the_author_stop_and_the_run_says_it_stopped_on_it(
    db_session: Session, tmp_path: Path
):
    # Judge 1: better, but not good enough; judge 2: the same complaint (asked again, same answer); judge 3: the same again.
    verdicts = [("B", "no"), ("A", "no")] + [("same", "no")] * 4 + [("same", "no")] * 2
    client = AuthorAndJudge(
        verdicts,
        [
            [call(1, "write_svg", svg=GOOD)],
            [call(2, "judge")],
            [call(3, "write_svg", svg=GOOD)],
            [call(4, "judge")],
            [call(5, "write_svg", svg=GOOD)],
            [call(6, "judge")],
            [complete()],
        ],
    )
    rows = arms.compare(
        db_session,
        [make_brief()],
        arms=["svg"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
    )
    row = rows[0]
    assert row.error == "", row.error
    assert client.judge_calls == 8  # the second complaint was asked about once more, in both orders
    assert row.status == "done"
    assert row.stalled
    assert not row.met  # stopped without the judge's approval is not a met brief


def test_a_complaint_that_changes_is_not_a_repeat(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "no"), ("A", "no")],
        [[call(1, "write_svg", svg=GOOD)], [call(2, "judge")], [complete()]],
    )
    rows = arms.compare(
        db_session,
        [make_brief()],
        arms=["svg"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        max_turns=6,
    )
    assert rows[0].stalled == ""
    assert not rows[0].met  # one complaint, not good enough: the gate still holds
