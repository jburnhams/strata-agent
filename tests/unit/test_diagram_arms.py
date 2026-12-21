"""Unit tests for the arm comparison and the sample briefs."""

import json
from pathlib import Path
from typing import Any

import pytest
from diagram_support import FIRST, FONT, AuthorAndJudge, call, complete, make_brief, pairwise_compare
from sqlalchemy import text
from sqlalchemy.orm import Session

from strataagent import cli, engine
from strataagent.diagrams import arms
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun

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
    rows = pairwise_compare(
        db_session, [make_brief()], llm_client=client, root=tmp_path, font_files=[FONT], retrospect=False, score=False
    )
    assert [(r.arm, r.met, r.error) for r in rows] == [("shapes", True, ""), ("svg", True, "")]
    assert all(r.run_id and r.judgements == 1 for r in rows)
    summary = {x.arm: x for x in arms.summarise(rows)}
    assert summary["shapes"].met_share == 1.0
    assert summary["svg"].runs == 1


def test_a_run_that_cannot_start_counts_against_its_arm_and_the_comparison_goes_on(db_session: Session, tmp_path: Path):
    # No font for this family: both runs are refused before any model call.
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        llm_client=AuthorAndJudge([], []),
        root=tmp_path,
        font_files=[],
        retrospect=False,
        score=False,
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
    rows = pairwise_compare(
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
    assert cli.main(["diagram-arms", str(brief_file), "--font", FONT, "--out", str(out), "--no-judge-review"]) == 0
    printed = capsys.readouterr().out
    assert "shapes" in printed
    assert "1/1" in printed
    assert "100%" in printed
    assert "$/met" in printed
    data = json.loads(out.read_text())
    assert [r["arm"] for r in data["rows"]] == ["shapes", "svg"]
    assert len(data["summary"]) == 2


def _row(arm: str, *, met: bool, quality: float, cost: float, tier: int | None = None) -> arms.ArmRow:
    return arms.ArmRow(
        brief="b", arm=arm, repeat=1, met=met, quality=quality, list_cost_usd=cost, tokens=1000, seconds=10.0, tier=tier
    )


def test_summaries_report_quality_and_list_cost_together_and_mark_the_frontier():
    rows = [
        _row("cheap", met=True, quality=0.8, cost=0.01),
        _row("cheap", met=False, quality=0.8, cost=0.01),
        _row("good", met=True, quality=0.9, cost=0.04),
        _row("good", met=True, quality=0.9, cost=0.04),
        _row("dominated", met=True, quality=0.7, cost=0.05),
        _row("dominated", met=False, quality=0.7, cost=0.05),
    ]
    by = {x.arm: x for x in arms.summarise(rows)}
    assert by["good"].met_share == 1.0
    assert by["good"].list_cost_per_met_usd == 0.04
    assert by["cheap"].list_cost_per_met_usd == 0.02  # 0.02 spent for one success
    assert by["cheap"].mean_list_cost_usd == 0.01
    assert by["cheap"].on_frontier
    assert by["good"].on_frontier
    assert not by["dominated"].on_frontier  # worse on met share and quality, and dearer than cheap


def test_summaries_can_be_cut_by_difficulty_tier():
    rows = [_row("a", met=True, quality=1.0, cost=0.01, tier=1), _row("a", met=False, quality=0.5, cost=0.03, tier=4)]
    assert arms.summarise(rows, tier=1)[0].met_share == 1.0
    assert arms.summarise(rows, tier=4)[0].met_share == 0.0
    assert arms.summarise(rows)[0].mean_list_cost_usd == 0.02


def test_tree_cost_adds_the_runs_below_a_run(db_session: Session):
    from strataagent import engine

    spec = engine.RunSpec(
        template_name="t",
        system_prompt="s",
        model="m",
        initial_user_message="u",
        budgets=engine.RunBudgets(max_turns=2),
    )
    root = engine.create_run(db_session, spec)
    child = engine.create_run(db_session, spec)
    child.parent_run_id = root.id
    root.list_cost_usd, root.tokens_in, root.tokens_out = 0.01, 100, 50
    child.list_cost_usd, child.tokens_in, child.tokens_out = 0.02, 10, 5
    db_session.flush()
    got = arms.tree_cost(db_session, root.id)
    assert got.list_usd == 0.03
    assert got.tokens == 165
    assert got.runs == 2
    assert got.steps == 0
    assert got.tool_calls == 0


def test_running_more_than_one_at_once_needs_a_session_factory_for_each_run(db_session: Session):
    with pytest.raises(ValueError, match="session_factory"):
        pairwise_compare(db_session, [make_brief()], arms=["svg"], workers=2)


def _stub(status: str, outcome: dict[str, str] | None, run_id: int):
    from types import SimpleNamespace

    run = SimpleNamespace(id=run_id, status=status, outcome=outcome, turns=3, cost_usd=0.0)
    return SimpleNamespace(run=run, problems=[], quality=0.9, judgements=1, approved=True, unapproved=False, stalled="")


def test_an_infrastructure_failure_is_retried_and_then_left_out_not_counted_as_a_miss(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    down = {"failure_kind": "infra_failure", "error": "strata-models is not reachable"}
    attempts: list[str] = []

    def fake(_s: Session, brief: DiagramBrief, **kw: object):
        attempts.append(str(kw["profile"]))
        if kw["profile"] == "monty_xml":  # always down
            return _stub("failed", down, len(attempts))
        if len(attempts) == 1:  # down once, then fine
            return _stub("failed", down, len(attempts))
        return _stub("done", None, len(attempts))

    monkeypatch.setattr(arms.harness, "run_diagram", fake)
    rows = pairwise_compare(db_session, [make_brief()], arms=["svg:direct_xml", "svg:monty_xml"], score=False)
    by = {r.arm: r for r in rows}
    assert by["svg:direct_xml"].met
    assert not by["svg:direct_xml"].infra
    assert by["svg:monty_xml"].infra
    assert not by["svg:monty_xml"].met
    assert attempts.count("monty_xml") == arms.INFRA_RETRIES + 1
    summary = {x.arm: x for x in arms.summarise(rows)}
    assert summary["svg:direct_xml"].met_share == 1.0
    assert "svg:monty_xml" not in summary or summary["svg:monty_xml"].runs == 0
    assert sum(x.infra_failures for x in summary.values()) == 1


def test_skip_leaves_out_runs_already_done(db_session: Session, monkeypatch: pytest.MonkeyPatch):
    seen: list[str] = []

    def fake(_s: Session, brief: DiagramBrief, **kw: object):
        seen.append(str(kw["profile"]))
        return _stub("done", None, len(seen))

    monkeypatch.setattr(arms.harness, "run_diagram", fake)
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["svg:direct_xml", "svg:monty_xml"],
        skip={(make_brief().title, "svg:direct_xml", 1)},
        score=False,
    )
    assert seen == ["monty_xml"]
    assert [r.arm for r in rows] == ["svg:monty_xml"]


def test_parallel_runs_each_get_their_own_session_on_one_shared_engine(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    from strataagent import db

    seen: list[Session] = []  # kept, so a closed session's id cannot be reused by the next

    def fake(session: Session, brief: DiagramBrief, **kw: object):
        seen.append(session)
        session.execute(text("select 1"))
        return _stub("done", None, len(seen))

    monkeypatch.setattr(arms.harness, "run_diagram", fake)
    with db.sessions() as factory:
        rows = pairwise_compare(
            db_session,
            [make_brief()],
            arms=["svg:direct_xml", "svg:monty_xml", "svg:monty_strings", "svg:monty_domain"],
            workers=4,
            session_factory=factory,
        )
    assert [r.arm for r in rows] == ["svg:direct_xml", "svg:monty_xml", "svg:monty_strings", "svg:monty_domain"]
    assert all(r.met for r in rows)
    assert len({id(x) for x in seen}) == 4


def test_rows_are_rebuilt_from_the_runs_in_the_database(db_session: Session, tmp_path: Path):
    from diagram_support import run

    client = AuthorAndJudge([("B", "yes")], [[call(1, "add_shape", shapes=FIRST)], [call(2, "judge")], [complete()]])
    res = run(db_session, tmp_path, client)
    rows = arms.rows_from_db(db_session, root=tmp_path)
    assert [(r.brief, r.arm, r.run_id) for r in rows] == [("A hen beside a barn", "shapes", res.run.id)]
    assert rows[0].steps >= 3
    assert rows[0].tool_calls >= 2


def test_the_arms_and_report_commands_run_resume_and_print_tables(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    from strataagent import llm

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    brief = make_brief()
    (corpus / "t2-hen.json").write_text(brief.model_dump_json())
    (corpus / "index.json").write_text("[]")
    steps = [[call(1, "write_svg", svg=GOOD_SVG)], [call(2, "judge")], [complete()]]
    monkeypatch.setattr(llm, "StrataModelsClient", lambda **_: AuthorAndJudge([("B", "yes")], steps))
    out, rep = tmp_path / "out.json", tmp_path / "rep.json"
    args = [
        "diagram-arms",
        str(corpus),
        "--arms",
        "svg:monty_xml",
        "--tier",
        "2",
        "--font",
        FONT,
        "--out",
        str(out),
        "--no-judge-review",
    ]
    assert cli.main(args) == 0
    assert "Tier 2" in capsys.readouterr().out
    assert json.loads(out.read_text())["rows"][0]["tier"] == 2
    # Resuming finds the finished run and runs nothing new.
    monkeypatch.setattr(llm, "StrataModelsClient", lambda **_: AuthorAndJudge([], []))
    assert cli.main([*args, "--resume"]) == 0
    assert len(json.loads(out.read_text())["rows"]) == 1
    assert cli.main(["diagram-report", "--corpus", str(corpus), "--out", str(rep)]) == 0
    assert "svg:monty_xml" in capsys.readouterr().out
    assert json.loads(rep.read_text())["summary"][0]["arm"] == "svg:monty_xml"
    with pytest.raises(SystemExit, match="No such brief"):
        cli.main(["diagram-arms", str(tmp_path / "missing.json")])
    with pytest.raises(SystemExit):
        cli.main(["diagram-arms", str(corpus), "--arms", "nonsense"])
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    with pytest.raises(SystemExit, match="not a valid brief"):
        cli.main(["diagram-arms", str(bad)])


def test_rebuilt_rows_mark_infrastructure_failures_and_runs_that_cannot_be_finalised(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from diagram_support import run

    from strataagent.diagrams import harness
    from strataagent.models import AgentRun

    client = AuthorAndJudge([("B", "yes")], [[call(1, "add_shape", shapes=FIRST)], [call(2, "judge")], [complete()]])
    res = run(db_session, tmp_path, client)
    row = db_session.get_one(AgentRun, res.run.id)
    row.status = "failed"
    row.outcome_json = json.dumps({"failure_kind": "infra_failure", "error": "strata-models down"})
    db_session.commit()
    rows = arms.rows_from_db(db_session, root=tmp_path)
    assert rows[0].infra
    assert "strata-models down" in rows[0].error
    row.outcome_json = None
    db_session.commit()

    def broken(*_a: object, **_k: object) -> None:
        raise ValueError("cannot finalise")

    monkeypatch.setattr(harness, "finalize", broken)
    rows = arms.rows_from_db(db_session, root=tmp_path)
    assert rows[0].error == "cannot finalise"
    assert not rows[0].met


def test_scoring_a_spent_run_starts_a_bounded_linked_evaluation(db_session: Session, tmp_path: Path) -> None:
    from strataagent.diagrams import fidelity, harness

    brief = make_brief()
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")], [[call(1, "add_shape", shapes=FIRST)], [call(2, "judge")], [complete()]]
    )
    client.score = 6
    rows = pairwise_compare(db_session, [brief], arms=["shapes"], llm_client=client, root=tmp_path, font_files=[FONT])
    parent = db_session.get_one(AgentRun, rows[0].run_id or 0)
    before = arms.tree_cost(db_session, parent.id)

    # Exhaust the author only after it completed, so the scorer's admission has the same parent-budget condition
    # observed in the corpus, without twenty real turns of setup.
    source_spec = engine.RunSpec.model_validate_json(parent.spec_json)
    parent.spec_json = source_spec.model_copy(
        update={"budgets": source_spec.budgets.model_copy(update={"max_turns": 1})}
    ).model_dump_json()
    db_session.flush()
    assert engine.ledger_reason(db_session, parent, source_spec) == "max_turns (1) reached"
    picture = harness.finalize(db_session, parent.id, root=tmp_path)
    assert picture.render_sha256 is not None

    score = fidelity.score_run(
        db_session,
        parent.id,
        brief,
        picture.render_sha256,
        model=str(engine.RunSpec.model_validate_json(parent.spec_json).context["judge_model"]),
        client=client,
        root=tmp_path,
    )
    assert score.score == pytest.approx(0.6)
    assert score.run_id is not None
    scorer = db_session.get_one(AgentRun, score.run_id)
    assert scorer.template_name == fidelity.TEMPLATE
    assert scorer.parent_run_id is None
    assert engine.RunSpec.model_validate_json(scorer.spec_json).context["scored_run_id"] == parent.id
    assert scorer.turns == 1
    # The scorer gets its own one-call budget; it may not become a route around a hard budget after that call.
    assert engine.ledger_reason(db_session, scorer, engine.RunSpec.model_validate_json(scorer.spec_json)) == (
        "max_turns (1) reached"
    )
    readback = fidelity.stored(db_session, parent.id, brief)
    assert readback is not None
    assert readback.score == pytest.approx(0.6)
    # The independent scorer stays out of the drawing's cost ledger; readback asks no model to evaluate again.
    assert arms.tree_cost(db_session, parent.id).list_usd == before.list_usd


def test_a_drawing_is_scored_by_the_briefs_own_checks_and_the_score_is_read_back_from_the_database(
    db_session: Session, tmp_path: Path
):
    from strataagent.diagrams import fidelity

    brief = make_brief(
        spec={
            "intent": "A hen and a barn.",
            "checks": [
                {"id": "hen", "look_for": "a small hen", "fail_if": "no hen", "weight": 3},
                {"id": "barn", "look_for": "a red barn", "fail_if": "no barn", "weight": 1},
            ],
        }
    )
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")], [[call(1, "add_shape", shapes=FIRST)], [call(2, "judge")], [complete()]]
    )
    client.score = 6
    rows = pairwise_compare(db_session, [brief], arms=["shapes"], llm_client=client, root=tmp_path, font_files=[FONT])
    assert rows[0].error == ""
    assert rows[0].fidelity == pytest.approx(0.6)
    # Its source link keeps scoring tied to the completed run without spending the author's turn allocation.
    spent = arms.tree_cost(db_session, rows[0].run_id or 0)
    assert spent.runs == db_session.query(AgentRun).count() - 1
    assert db_session.query(AgentRun).filter(AgentRun.template_name == fidelity.TEMPLATE).count() == 1
    again = arms.rows_from_db(db_session, root=tmp_path)
    assert again[0].fidelity == pytest.approx(0.6)
    got = fidelity.stored(db_session, rows[0].run_id or 0, brief)
    assert got is not None
    assert got.checks == {"hen": 0.6, "barn": 0.6}
    assert arms.summarise(rows)[0].mean_fidelity == pytest.approx(0.6)


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("no json", "no JSON object"),
        ('{"checks": {}, "requirements": [], "composition": {"score": 5}}', "needs"),
        ('{"checks": {}, "requirements": [{"score": 11, "flaw": ""}, {"score": 5}]}', "0 to 10"),
        ('{"checks": {}, "requirements": [{"score": 5}], "composition": 5}', "requirements needs 2"),
    ],
)
def test_a_score_that_cannot_be_read_says_what_is_missing(text: str, match: str):
    from strataagent.diagrams import fidelity

    with pytest.raises(ValueError, match=match):
        fidelity.parse(text, make_brief())


def test_a_brief_without_a_spec_is_scored_on_its_requirements_and_looks(db_session: Session, tmp_path: Path):
    from strataagent.diagrams import fidelity

    brief = make_brief()
    good = {"score": 8, "flaw": ""}
    text = json.dumps(
        {
            "requirements": [good, {"score": 4, "flaw": "weak"}],
            "composition": good,
            "style": good,
            "polish": {"score": 6, "flaw": "clumsy"},
        }
    )
    got = fidelity.parse(text, brief)
    assert got.score == pytest.approx(0.7 * 0.6 + 0.3 * (0.8 + 0.8 + 0.6) / 3)
    assert got.flaws == ["requirement 2: weak", "polish: clumsy"]
    assert "requirements[1]" in fidelity.task_text(brief)


def test_runs_with_no_score_are_scored_later_once_each(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    from diagram_support import run

    from strataagent import llm

    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")], [[call(1, "add_shape", shapes=FIRST)], [call(2, "judge")], [complete()]]
    )
    res = run(db_session, tmp_path, client)
    assert arms.rows_from_db(db_session, root=tmp_path)[0].fidelity is None
    first = arms.score_unscored(db_session, client=client, root=tmp_path)
    assert [(i, v, e) for i, v, e in first] == [(res.run.id, pytest.approx(0.8), "")]
    assert arms.score_unscored(db_session, client=client, root=tmp_path) == []
    assert arms.rows_from_db(db_session, root=tmp_path)[0].fidelity == pytest.approx(0.8)
    assert arms.score_unscored(db_session, client=client, root=tmp_path, only={999}) == []
    monkeypatch.setattr(llm, "StrataModelsClient", lambda **_: client)
    assert cli.main(["diagram-score"]) == 0
    assert "scored 0 of 0" in capsys.readouterr().out


def _drawn_run(db_session: Session, tmp_path: Path) -> AuthorAndJudge:
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")], [[call(1, "add_shape", shapes=FIRST)], [call(2, "judge")], [complete()]]
    )
    client.score = 8
    return client


def test_a_run_with_no_approved_drawing_scores_zero_in_the_comparison_and_when_read_back(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from strataagent.diagrams import harness

    original = harness.run_diagram

    def without_drawing(*a: object, **kw: object) -> harness.DiagramResult:
        return original(*a, **kw).model_copy(update={"render_sha256": None})  # type: ignore[arg-type]

    monkeypatch.setattr(harness, "run_diagram", without_drawing)
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["shapes"],
        llm_client=_drawn_run(db_session, tmp_path),
        root=tmp_path,
        font_files=[FONT],
    )
    assert rows[0].fidelity == 0.0
    assert arms.summarise(rows)[0].mean_fidelity == 0.0
    real_finalize = harness.finalize
    monkeypatch.setattr(
        harness, "finalize", lambda *a, **kw: real_finalize(*a, **kw).model_copy(update={"render_sha256": None})
    )
    assert arms.rows_from_db(db_session, root=tmp_path)[0].fidelity == 0.0


def test_a_scorer_that_fails_leaves_the_run_in_the_means_with_a_note(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from strataagent.diagrams import fidelity
    from strataagent.redraw.judge import JudgeFailed

    def broken(*a: object, **kw: object) -> fidelity.Fidelity:
        raise JudgeFailed("scorer is down")

    monkeypatch.setattr(fidelity, "score_run", broken)
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["shapes"],
        llm_client=_drawn_run(db_session, tmp_path),
        root=tmp_path,
        font_files=[FONT],
    )
    assert rows[0].error == ""
    assert rows[0].score_error == "scorer is down"
    assert rows[0].fidelity is None
    summary = arms.summarise(rows)[0]
    assert summary.failed_to_run == 0
    assert summary.mean_list_cost_usd == pytest.approx(rows[0].list_cost_usd)
    assert summary.mean_fidelity is None


def test_the_scorer_must_be_on_a_free_group_unless_paid_is_allowed(
    db_session: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    client = _drawn_run(db_session, tmp_path)
    with pytest.raises(ValueError, match="scoring model 'claude-opus' is not in a free group"):
        pairwise_compare(
            db_session, [make_brief()], arms=["shapes"], llm_client=client, score_model="claude-opus", font_files=[FONT]
        )
    with pytest.raises(ValueError, match="allow_paid / --allow-paid"):
        arms.score_unscored(db_session, model="claude-opus", client=client)
    assert arms.score_unscored(db_session, model="claude-opus", client=client, allow_paid=True) == []
    with pytest.raises(SystemExit, match="not in a free group"):
        cli.main(["diagram-score", "--model", "claude-opus"])


def test_the_frontier_uses_fidelity_only_when_every_arm_was_scored():
    def summary(arm: str, fid: float | None, quality: float) -> arms.ArmSummary:
        return arms.ArmSummary(
            arm=arm,
            runs=2,
            met=2,
            met_share=1.0,
            mean_cost_usd=0,
            mean_turns=1,
            mean_judgements=1,
            mean_quality=quality,
            mean_fidelity=fid,
            mean_list_cost_usd=0.01,
            failed_to_run=0,
        )

    scored = [summary("a", 0.5, 0.99), summary("b", 0.9, 0.80)]
    arms.mark_frontier(scored)
    assert [x.on_frontier for x in scored] == [False, True]  # fidelity decides, whatever the universal quality says
    mixed = [summary("a", None, 0.99), summary("b", 0.9, 0.80)]
    arms.mark_frontier(mixed)
    assert [x.on_frontier for x in mixed] == [True, False]  # unscored arm present: quality for all, never mixed scales


def test_a_run_whose_brief_cannot_be_read_does_not_stop_the_scoring_or_the_report(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from diagram_support import run

    from strataagent.diagrams import fidelity, harness

    res = run(db_session, tmp_path, _drawn_run(db_session, tmp_path))
    boom = lambda *a, **kw: (_ for _ in ()).throw(KeyError("brief"))  # noqa: E731
    monkeypatch.setattr(fidelity, "stored", boom)
    assert arms.rows_from_db(db_session, root=tmp_path)[0].fidelity is None
    got = arms.score_unscored(db_session, client=_drawn_run(db_session, tmp_path), root=tmp_path)
    assert [(i, v) for i, v, _ in got] == [(res.run.id, None)]
    assert "brief" in got[0][2]
    del harness


def test_a_run_that_failed_before_its_first_turn_is_infrastructure_not_a_miss():
    failed = _stub("failed", {"error": "model 'x' does not have the chat role"}, 7)
    failed.run.turns = 0
    assert arms._infra_failure(failed) is not None  # type: ignore[arg-type]
    failed.run.turns = 5
    assert arms._infra_failure(failed) is None  # type: ignore[arg-type]


def test_a_connection_the_database_cut_is_asked_again_and_past_the_retries_is_an_infra_row(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from sqlalchemy.exc import InternalError

    calls: list[int] = []
    real = arms.harness.run_diagram

    def cut_twice(*a: Any, **kw: Any) -> Any:
        calls.append(1)
        if len(calls) <= 2:
            raise InternalError("SELECT 1", {}, Exception("terminating connection due to idle-in-transaction timeout"))
        return real(*a, **kw)

    monkeypatch.setattr(arms.harness, "run_diagram", cut_twice)
    rolled: list[int] = []
    real_rollback = db_session.rollback
    monkeypatch.setattr(db_session, "rollback", lambda: (rolled.append(1), real_rollback())[1])
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")], [[call(1, "write_svg", svg=GOOD_SVG)], [call(2, "judge")], [complete()]]
    )
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["svg"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
    )
    assert len(calls) == 3
    assert len(rolled) == 2  # the shared session starts clean for each new attempt
    assert rows[0].error == ""
    assert rows[0].met

    def always(*a: Any, **kw: Any) -> Any:
        raise InternalError("SELECT 1", {}, Exception("terminating connection due to idle-in-transaction timeout"))

    monkeypatch.setattr(arms.harness, "run_diagram", always)
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["svg"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
    )
    assert rows[0].infra
    assert "InternalError" in rows[0].error


def test_a_cut_after_the_run_was_made_is_not_paid_for_twice_and_a_parallel_cut_is_asked_again(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from sqlalchemy.exc import InternalError

    from strataagent import db

    cut = InternalError("SELECT 1", {}, Exception("terminating connection due to idle-in-transaction timeout"))
    made: list[int] = []
    real = arms.harness.run_diagram

    def once(*a: Any, **kw: Any) -> Any:
        made.append(1)
        return real(*a, **kw)

    def scorer_cut(*a: Any, **kw: Any) -> Any:
        raise cut

    monkeypatch.setattr(arms.harness, "run_diagram", once)
    monkeypatch.setattr(arms.fidelity, "score_run", scorer_cut)
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")], [[call(1, "write_svg", svg=GOOD_SVG)], [call(2, "judge")], [complete()]]
    )
    rows = pairwise_compare(
        db_session, [make_brief()], arms=["svg"], llm_client=client, root=tmp_path, font_files=[FONT], retrospect=False
    )
    assert len(made) == 1  # the finished run was not started again
    assert rows[0].infra
    assert rows[0].run_id is not None  # and can be read back

    # Parallel: the session factory gives each attempt a new session, and a cut is asked again.
    made.clear()
    calls: list[int] = []

    def cut_once(session: Session, brief: DiagramBrief, **kw: object):
        calls.append(1)
        if len(calls) == 1:
            raise cut
        return _stub("done", None, 1)

    monkeypatch.setattr(arms.harness, "run_diagram", cut_once)
    with db.sessions() as factory:
        rows = pairwise_compare(
            db_session,
            [make_brief()],
            arms=["svg:monty_xml", "svg:direct_xml"],
            workers=2,
            session_factory=factory,
            score=False,
        )
    assert len(calls) == 3
    assert all(r.met for r in rows)
