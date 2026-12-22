"""Unit tests for the specialist arms: a specialist model's whole-brief drawing as an entry of its own (`specialist:<model>`) and as the
start an author refines (`svg:<profile>@<model>`)."""

import json
from pathlib import Path
from typing import Any

import pytest
from diagram_support import FONT, AuthorAndJudge, call, complete, make_brief, pairwise_compare
from sqlalchemy.orm import Session

from strataagent import cli, engine
from strataagent.diagrams import arms, fidelity, harness, specialist, svg_harness
from strataagent.llm import LlmToolCall
from strataagent.models import AgentRun

HEN = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#e8f0d8"/>'
    '<circle cx="30" cy="60" r="20" fill="#f0e0c0"/><rect x="60" y="30" width="30" height="50" fill="#b04030"/></svg>'
)


class FakeModels:
    """strata_python.clients.models.run: records the calls and answers with a fixed drawing."""

    def __init__(self, svg: str = HEN) -> None:
        self.svg = svg
        self.calls: list[tuple[str, dict[str, Any], str | None]] = []

    def __call__(self, role: str, params: dict[str, Any], app: str, **kw: Any) -> dict[str, Any]:
        self.calls.append((role, params, kw.get("model")))
        return {"svg": self.svg, "model": kw.get("model") or "default", "seconds": 4.5}


def test_the_brief_becomes_words_without_labels_or_sizes():
    brief = make_brief(look="child-vivid")
    words = specialist.brief_prompt(brief)
    assert words.startswith("A hen beside a barn.")
    assert "a red barn." in words
    assert "a small cream hen." in words
    assert "300" not in words
    assert "label" not in words.lower()
    assert words.endswith(".")  # the look's summary closes the prompt


def test_a_draft_is_one_group_fitted_to_the_canvas_in_the_briefs_colours():
    models = FakeModels()
    xml, got = specialist.draft(make_brief(), model="svgdraw-omnisvg-4b", run=models)
    assert xml.startswith('<g id="draft" transform="translate(70.00 0.00) scale(1.6000)">')
    assert models.calls[0][0] == "svg-draw"
    assert models.calls[0][1]["width"] == 300
    assert models.calls[0][2] == "svgdraw-omnisvg-4b"
    assert got["model"] == "svgdraw-omnisvg-4b"
    with pytest.raises(ValueError, match="not well-formed"):
        specialist.draft(make_brief(), model=None, run=FakeModels("<svg><rect></svg>"))


def test_a_session_can_start_from_a_draft_the_author_may_remove():
    brief = make_brief()
    xml, _ = specialist.draft(brief, model=None, run=FakeModels())
    session = svg_harness.new_session(brief, font_files=[FONT], judge_model="j", client=None, start_xml=xml)
    assert 'id="draft"' in session.source
    assert session.snapshots[1] == session.source == session.approved
    from strataagent.diagrams import svgsource

    assert 'id="draft"' not in svgsource.remove_parts(session.source, ["draft"])


def test_arm_labels_name_the_specialist():
    assert arms.parse_arm("svg:monty_xml@svgdraw-omnisvg-4b") == ("svg", "monty_xml")
    assert arms.parse_arm("svg@") == ("svg", None)
    assert arms.split_start("svg:monty_xml@m") == ("svg:monty_xml", "m")
    assert arms.split_start("svg:monty_xml") == ("svg:monty_xml", None)
    assert arms.specialist_model("specialist:m") == "m"
    assert arms.specialist_model("specialist:") == ""
    assert arms.specialist_model("svg") is None
    with pytest.raises(ValueError, match="draws from nothing"):
        arms.parse_arm("shapes@m")
    with pytest.raises(ValueError, match="specialist:<model>"):
        arms.parse_arm("specialist")


def test_a_specialist_arm_is_checked_and_scored_like_an_authors_drawing(db_session: Session, tmp_path: Path):
    brief = make_brief(
        spec={
            "intent": "A hen and a barn.",
            "checks": [{"id": "hen", "look_for": "a small hen", "fail_if": "no hen", "weight": 1}],
        }
    )
    client = AuthorAndJudge([], [])
    client.score = 6
    models = FakeModels()
    rows = pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:svgdraw-omnisvg-4b"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=models,
    )
    row = rows[0]
    assert row.error == ""
    assert row.score_error == ""
    assert row.status == "done"
    assert row.run_id
    assert row.quality is not None
    assert row.fidelity == pytest.approx(0.6)
    assert row.seconds == 4.5
    assert row.steps == 0
    parent = db_session.get(AgentRun, row.run_id)
    assert parent is not None
    assert parent.template_name == "diagram.specialist"
    assert parent.status == "done"
    assert db_session.query(AgentRun).filter(AgentRun.template_name == fidelity.TEMPLATE).count() == 1
    assert models.calls[0][2] == "svgdraw-omnisvg-4b"


def test_runs_are_tagged_with_their_experiment_and_read_back_by_it(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge([], [])
    client.score = 6
    brief = make_brief(
        spec={"intent": "A hen.", "checks": [{"id": "hen", "look_for": "a hen", "fail_if": "no hen", "weight": 1}]}
    )
    pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:om"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=FakeModels(),
        experiment="specs-1",
    )
    pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:om"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=FakeModels(),
        experiment="specs-2",
    )
    pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:om"],
        score=False,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=FakeModels(),
    )
    run = db_session.query(AgentRun).filter(AgentRun.template_name == "diagram.specialist").first()
    assert run is not None
    assert json.loads(run.spec_json)["context"]["experiment"] == "specs-1"
    assert len(arms.rows_from_db(db_session, root=tmp_path)) == 3
    only = arms.rows_from_db(db_session, root=tmp_path, experiment="specs-1")
    assert len(only) == 1
    assert only[0].arm == "specialist:om"
    assert only[0].met is False  # no labels drawn: the brief asks for them
    assert only[0].problems
    assert only[0].fidelity == pytest.approx(0.6)
    assert only[0].quality is not None
    assert only[0].seconds == 4.5
    assert arms.rows_from_db(db_session, root=tmp_path, experiment="nope") == []


def test_a_specialist_run_that_failed_is_read_back_as_an_error_row(db_session: Session, tmp_path: Path):
    pairwise_compare(
        db_session,
        [make_brief()],
        arms=["specialist:om"],
        score=False,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=FakeModels("<svg><rect></svg>"),
        experiment="e",
    )
    row = arms.rows_from_db(db_session, root=tmp_path, experiment="e")[0]
    assert "not well-formed" in row.error
    assert not row.met


def test_the_author_arm_keeps_the_experiment_in_its_context(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")], [[call(1, "write_svg", svg=GOOD)], [call(2, "judge")], [complete()]]
    )
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["svg:direct_xml"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        experiment="auth",
    )
    run = db_session.get(AgentRun, rows[0].run_id)
    assert run is not None
    assert json.loads(run.spec_json)["context"]["experiment"] == "auth"
    assert len(arms.rows_from_db(db_session, root=tmp_path, experiment="auth")) == 1


def test_a_specialist_that_cannot_draw_is_a_row_with_an_error_not_a_stop(db_session: Session, tmp_path: Path):
    def down(*a: Any, **k: Any) -> dict[str, Any]:
        raise TimeoutError("the service did not answer")

    broken = FakeModels("<svg><rect></svg>")
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["specialist:a", "specialist:b"],
        score=False,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=broken,
    )
    assert all("specialist's drawing" in r.error and not r.met for r in rows)
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["specialist:a"],
        score=False,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=down,
    )
    assert "did not answer" in rows[0].error


def test_an_author_started_from_a_draft_sees_it_and_the_run_replays_from_it(db_session: Session, tmp_path: Path):
    brief = make_brief()
    models = FakeModels()
    removal = [call(1, "remove_part", ids=["draft"])]
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")], [removal, [call(2, "write_svg", svg=GOOD)], [call(3, "judge")], [complete()]]
    )
    rows = pairwise_compare(
        db_session,
        [brief],
        arms=["svg:direct_xml@om"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        specialist_run=models,
    )
    assert rows[0].error == ""
    assert rows[0].arm == "svg:direct_xml@om"
    run = db_session.get(AgentRun, rows[0].run_id)
    assert run is not None
    spec = json.loads(run.spec_json)
    assert spec["context"]["start"]["model"] == "om"
    assert 'id="draft"' in spec["context"]["start"]["xml"]
    assert "A first drawing by om is already in the picture" in spec["initial_user_message"]
    rebuilt = arms.rows_from_db(db_session, root=tmp_path)
    assert rebuilt[0].arm == "svg:direct_xml@om"
    # the rebuilt session starts from the draft too
    from strataagent import engine

    session = harness.rebuild_session(
        db_session, run, engine.RunSpec.model_validate_json(run.spec_json), root=tmp_path, client=None
    )
    assert 'id="draft"' not in session.source  # the replayed removal took it out again


def test_a_draft_that_cannot_be_had_leaves_that_run_with_an_error(db_session: Session, tmp_path: Path):
    rows = pairwise_compare(
        db_session,
        [make_brief()],
        arms=["svg:direct_xml@om"],
        score=False,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=FakeModels("not xml"),
    )
    assert "not well-formed" in rows[0].error


def test_a_starting_drawing_is_only_for_the_svg_arm(db_session: Session):
    with pytest.raises(ValueError, match="svg arm"):
        harness.run_diagram(
            db_session,
            make_brief(),
            arm="shapes",
            start_xml="<g id='draft'/>",
            model="a",
            judge_model="b",
            allow_paid=True,
        )


def test_the_arms_command_accepts_specialist_arms(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
):
    models = FakeModels()
    monkeypatch.setattr(specialist, "runner", lambda *_: models)
    brief = tmp_path / "b.json"
    brief.write_text(make_brief().model_dump_json())
    monkeypatch.setattr(cli, "_diagram_font", lambda *a, **k: [FONT], raising=False)
    code = cli.main(["diagram-arms", str(brief), "--arms", "specialist:om", "--no-score", "--font", FONT])
    assert code in (0, None)
    assert "specialist:om" in capsys.readouterr().out


GOOD = (
    '<svg xmlns="http://www.w3.org/2000/svg"><rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>'
    '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'
    '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'
    '<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text></svg>'
)
_ = LlmToolCall


def test_repeats_read_back_numbered_and_an_unscored_specialist_run_can_be_scored_later(
    db_session: Session, tmp_path: Path
):
    brief = make_brief(
        spec={"intent": "A hen.", "checks": [{"id": "hen", "look_for": "a hen", "fail_if": "no hen", "weight": 1}]}
    )
    client = AuthorAndJudge([], [])
    client.score = 6
    pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:om"],
        runs=2,
        score=False,
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=FakeModels(),
    )
    rows = arms.rows_from_db(db_session, root=tmp_path)
    assert sorted(r.repeat for r in rows) == [1, 2]
    assert all(r.fidelity is None for r in rows)
    done = arms.score_unscored(db_session, client=client, root=tmp_path)
    assert len(done) == 2
    assert all(err == "" and score is not None for _, score, err in done)
    assert all(r.fidelity is not None for r in arms.rows_from_db(db_session, root=tmp_path))


def test_a_specialist_whose_runner_cannot_start_or_whose_render_breaks_is_an_error_row(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    brief = make_brief()
    client = AuthorAndJudge([], [])

    def broken(*a, **k):
        raise ConnectionError("models service is down")

    rows = pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:om"],
        score=False,
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=broken,
    )
    assert "down" in rows[0].error or rows[0].error

    from strataagent.diagrams import specialist_eval

    monkeypatch.setattr(
        specialist_eval.render, "render_svg_to_png", lambda *a, **k: (_ for _ in ()).throw(OSError("no renderer"))
    )
    rows = pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:om"],
        score=False,
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=FakeModels(),
    )
    assert "no renderer" in rows[0].error
    run = db_session.get(AgentRun, rows[0].run_id)
    assert run is not None
    assert run.status == "failed"


def test_the_database_is_not_held_in_a_transaction_while_a_model_draws(db_session: Session, tmp_path: Path):
    brief = make_brief()
    models = FakeModels()
    seen: list[bool] = []

    def slow(*args, **kwargs):
        seen.append(db_session.in_transaction())  # a model that takes minutes must not hold the connection idle
        return models(*args, **kwargs)

    pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:om"],
        score=False,
        llm_client=AuthorAndJudge([], []),
        root=tmp_path,
        font_files=[FONT],
        specialist_run=slow,
    )
    assert seen == [False]


def test_a_start_arm_reuses_the_drawing_a_specialist_already_made_and_draws_only_what_is_missing(
    db_session: Session, tmp_path: Path
):
    brief = make_brief()
    alone = FakeModels()
    pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:om"],
        score=False,
        llm_client=AuthorAndJudge([], []),
        root=tmp_path,
        font_files=[FONT],
        specialist_run=alone,
    )
    assert len(alone.calls) == 1
    again = FakeModels()
    client = AuthorAndJudge([("B", "yes")], [[call(2, "write_svg", svg=GOOD)], [call(3, "judge")], [complete()]])
    rows = pairwise_compare(
        db_session,
        [brief],
        arms=["svg:direct_xml@om"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        specialist_run=again,
    )
    assert rows[0].error == ""
    assert again.calls == []  # the stored drawing was used, the model was not asked
    run = db_session.get(AgentRun, rows[0].run_id)
    assert run is not None
    assert 'id="draft"' in json.loads(run.spec_json)["context"]["start"]["xml"]
    other = FakeModels()  # a model with nothing stored is asked
    client2 = AuthorAndJudge([("B", "yes")], [[call(2, "write_svg", svg=GOOD)], [call(3, "judge")], [complete()]])
    pairwise_compare(
        db_session,
        [brief],
        arms=["svg:direct_xml@other"],
        llm_client=client2,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        specialist_run=other,
    )
    assert len(other.calls) == 1


def test_a_drawing_is_reused_only_for_the_same_brief_and_the_default_model_reuses_its_own(
    db_session: Session, tmp_path: Path
):
    from strataagent.diagrams import specialist_eval

    brief = make_brief()
    for arm in ("specialist:om", "specialist:"):
        pairwise_compare(
            db_session,
            [brief],
            arms=[arm],
            score=False,
            llm_client=AuthorAndJudge([], []),
            root=tmp_path,
            font_files=[FONT],
            specialist_run=FakeModels(),
        )
    assert 'id="draft"' in (specialist_eval.stored_draft(db_session, brief, "om", root=tmp_path) or "")
    assert 'id="draft"' in (specialist_eval.stored_draft(db_session, brief, "", root=tmp_path) or "")
    edited = brief.model_copy(update={"width": brief.width + 40})  # same title, another canvas: not its drawing
    assert specialist_eval.stored_draft(db_session, edited, "om", root=tmp_path) is None


def test_labels_name_the_arms_for_judging_and_an_export_writes_each_drawing_with_the_spec(
    db_session: Session, tmp_path: Path
):
    from strataagent.diagrams import export

    assert export.label("svg:monty_xml") == "agent"
    assert export.label("svg:monty_xml@svgdraw-omnisvg-4b") == "agent+omnisvg-4b"
    assert export.label("specialist:svgdraw-svgthinker-7b") == "specialist-svgthinker-7b"
    assert export.label("svg:direct_xml") == "svg-direct-xml"
    brief = make_brief()
    client = AuthorAndJudge([], [])
    pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:svgdraw-om"],
        score=False,
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=FakeModels(),
        experiment="blind",
    )
    pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:svgdraw-om"],
        score=False,
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        specialist_run=FakeModels(),
        experiment="other",
    )
    out = tmp_path / "export"
    manifest = export.export(db_session, ["blind"], out, {brief.title: "t1-hen"}, root=tmp_path)
    assert [d["arm"] for d in manifest["drawings"]] == ["specialist-om"]
    assert (out / "specialist-om" / "t1-hen.svg").read_text().startswith("<svg")
    assert (out / "specialist-om" / "t1-hen.png").read_bytes().startswith(b"\x89PNG")
    assert manifest["briefs"]["t1-hen"]["title"] == brief.title
    assert json.loads((out / "manifest.json").read_text())["drawings"][0]["experiment"] == "blind"
    assert (
        export.export(db_session, ["none"], tmp_path / "e2", {brief.title: "t1-hen"}, root=tmp_path)["drawings"] == []
    )


def test_an_export_labels_shapes_runs_as_shapes_and_skips_a_drawing_it_cannot_read(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from strataagent.diagrams import export

    brief = make_brief()
    pairwise_compare(
        db_session,
        [brief],
        arms=["specialist:om", "specialist:om2"],
        score=False,
        llm_client=AuthorAndJudge([], []),
        root=tmp_path,
        font_files=[FONT],
        specialist_run=FakeModels(),
        experiment="e",
    )
    real = export._drawing

    def broken(s, run, fonts, root):
        if "om2" in run.spec_json:
            raise KeyError("missing artifact")
        return real(s, run, fonts, root)

    monkeypatch.setattr(export, "_drawing", broken)
    manifest = export.export(db_session, ["e"], tmp_path / "x", {brief.title: "t1-hen"}, root=tmp_path)
    assert [d["arm"] for d in manifest["drawings"]] == ["specialist-om"]
    assert [d["arm"] for d in manifest["skipped"]] == ["specialist-om2"]
    assert "missing artifact" in manifest["skipped"][0]["error"]
    spec = engine.RunSpec(
        template_name="x", system_prompt="s", model="m", context={"workload": "diagram", "arm": "shapes"}
    )
    assert export._arm(spec) == "shapes"
    assert export.label("shapes") == "shapes"
