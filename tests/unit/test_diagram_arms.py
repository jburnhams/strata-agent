"""Unit tests for the arm comparison and the sample briefs."""

import json
from pathlib import Path

import pytest
from diagram_support import FIRST, FONT, AuthorAndJudge, call, complete, make_brief
from sqlalchemy.orm import Session

from strataagent import cli
from strataagent.diagrams import arms
from strataagent.diagrams.brief import DiagramBrief

GOOD_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg">'
    '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>'
    '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'
    '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'
    '<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text></svg>'
)
BRIEFS = sorted((Path(__file__).parent.parent.parent / "docs" / "diagram-briefs").glob("*.json"))


def test_the_sample_briefs_are_valid_and_use_a_bundled_font():
    assert len(BRIEFS) >= 3
    for path in BRIEFS:
        brief = DiagramBrief.model_validate_json(path.read_text())
        assert brief.font_family == "Instrument Sans"
        assert brief.requirements
        assert brief.elements
        # Every element is a thing a relation or a requirement can name; ids are the shape ids a run draws with.
        assert len({e.id for e in brief.elements}) == len(brief.elements)


def test_both_arms_run_on_the_same_brief_and_are_summarised(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes"), ("B", "yes"), ("A", "yes")],
        [
            [call(1, "add_shape", shapes=FIRST)],
            [call(2, "judge")],
            [complete()],
            [call(3, "write_svg", svg=GOOD_SVG)],
            [call(4, "judge")],
            [complete()],
        ],
    )
    rows = arms.compare(
        db_session, [make_brief()], llm_client=client, root=tmp_path, font_files=[FONT], retrospect=False
    )
    assert [(r.arm, r.met, r.error) for r in rows] == [("shapes", True, ""), ("svg", True, "")]
    assert all(r.run_id and r.judgements == 1 for r in rows)
    summary = {x.arm: x for x in arms.summarise(rows)}
    assert summary["shapes"].met_share == 1.0
    assert summary["svg"].runs == 1


def test_a_run_that_cannot_start_counts_against_its_arm_and_the_comparison_goes_on(db_session: Session, tmp_path: Path):
    # No font for this family: both runs are refused before any model call.
    rows = arms.compare(
        db_session, [make_brief()], llm_client=AuthorAndJudge([], []), root=tmp_path, font_files=[], retrospect=False
    )
    assert [r.met for r in rows] == [False, False]
    assert all("no font file" in r.error for r in rows)
    assert {x.arm: (x.met, x.failed_to_run) for x in arms.summarise(rows)} == {"shapes": (0, 1), "svg": (0, 1)}


def test_a_run_that_stops_with_code_problems_is_not_met(db_session: Session, tmp_path: Path):
    # The judge approves a drawing with no labels, but the run never completes: not met, and the problems are kept.
    no_labels = FIRST[:2]
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[call(1, "add_shape", shapes=no_labels)], [call(2, "judge")]],
    )
    rows = arms.compare(
        db_session,
        [make_brief()],
        arms=["shapes"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        max_turns=4,
    )
    assert rows[0].met is False
    assert any("Labels not drawn yet" in p for p in rows[0].problems)


def test_the_command_prints_a_table_and_writes_the_rows(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    from strataagent import llm

    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes"), ("B", "yes"), ("A", "yes")],
        [
            [call(1, "add_shape", shapes=FIRST)],
            [call(2, "judge")],
            [complete()],
            [call(3, "write_svg", svg=GOOD_SVG)],
            [call(4, "judge")],
            [complete()],
        ],
    )
    monkeypatch.setattr(llm, "StrataModelsClient", lambda **_: client)
    brief_file = tmp_path / "brief.json"
    brief_file.write_text(make_brief().model_dump_json())
    out = tmp_path / "arms.json"
    assert cli.main(["diagram-arms", str(brief_file), "--font", FONT, "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "shapes" in printed
    assert "met 1/1 (100%)" in printed
    data = json.loads(out.read_text())
    assert [r["arm"] for r in data["rows"]] == ["shapes", "svg"]
    assert len(data["summary"]) == 2
