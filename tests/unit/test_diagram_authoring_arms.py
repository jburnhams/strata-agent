"""The shared SVG authoring kind is measurable through the ordinary paired diagram comparison."""

import datetime
import json
from pathlib import Path

import pytest
from diagram_support import FONT, AuthorAndJudge, call, complete, make_brief
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import engine, llm
from strataagent.authoring import runner
from strataagent.authoring.kind import KINDS
from strataagent.diagrams import arms, authoring_arm, harness, review
from strataagent.models import AgentRun, AuthoringCandidate, AuthoringRun, RunEvent

NS = 'xmlns="http://www.w3.org/2000/svg"'
GOOD = (
    f"<svg {NS}>"
    '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>'
    '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'
    '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'
    '<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text>'
    "</svg>"
)


def _verdict(verdict: str = "better", good: str = "yes", **extra: str) -> str:
    return json.dumps(
        {"verdict": verdict, "good_enough": good, "worst_part": "", "reason": "the diff shows it", **extra}
    )


class ReviewingAuthor(AuthorAndJudge):
    """Only the remote author/reviewer/scorer are scripted; both lifecycles, renders and candidate stores are real."""

    def __init__(self, answers: list[str], steps: list[list[llm.LlmToolCall]]) -> None:
        super().__init__([], steps)
        self.answers = list(answers)
        self.reviews: list[llm.LlmRequest] = []
        self.author_requests: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if req.system == review.REVIEW_PROMPT:
            self.reviews.append(req)
            self.models.append(req.model)
            return llm.LlmResponse(tool_calls=[call(7, "Complete", status="done", summary=self.answers.pop(0))])
        self.author_requests.append(req)
        return super().complete(req)


def test_legacy_and_shared_svg_arms_use_one_comparison_and_read_back(db_session: Session, tmp_path: Path) -> None:
    client = ReviewingAuthor(
        [_verdict(), _verdict()],
        [
            [call(1, "write_svg", svg=GOOD)],
            [call(2, "judge")],
            [complete()],
            [call(3, "write", artifact={"svg": GOOD})],
            [call(4, "judge")],
            [complete()],
        ],
    )
    rows = arms.compare(
        db_session,
        [make_brief()],
        arms=["svg:direct_xml", "author_svg"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        experiment="authoring-parity",
    )
    assert [(r.arm, r.met, r.error) for r in rows] == [("svg:direct_xml", True, ""), ("author_svg", True, "")]
    assert all(r.judgements == 1 and r.fidelity == pytest.approx(0.8) for r in rows)
    assert len(client.reviews) == 2

    shared = db_session.get_one(AgentRun, rows[1].run_id or 0)
    assert shared.template_name == authoring_arm.TEMPLATE
    context = engine.RunSpec.model_validate_json(shared.spec_json).context
    assert context["kind"] == authoring_arm.KIND
    assert context["experiment"] == "authoring-parity"
    assert context["brief"]["_font_files"] == [FONT]
    assert context["tool_groups"] == ["svg"]
    assert context["experiment_repeat"] == rows[1].repeat == 1
    assert context["experiment_attempt"] == 1
    legacy = db_session.get_one(AgentRun, rows[0].run_id or 0)
    legacy_context = engine.RunSpec.model_validate_json(legacy.spec_json).context
    assert legacy_context["experiment_repeat"] == rows[0].repeat == 1
    assert legacy_context["experiment_attempt"] == 1
    assert arms.comparison_attempts(db_session, experiment="authoring-parity") == {
        (make_brief().title, "svg:direct_xml", 1): 1,
        (make_brief().title, "author_svg", 1): 1,
    }
    assert "_font_files" not in json.dumps([req.messages for req in client.author_requests])
    saved = db_session.scalars(select(AuthoringRun).where(AuthoringRun.run_id == shared.id)).one()
    candidates = db_session.scalars(
        select(AuthoringCandidate).where(AuthoringCandidate.authoring_run_id == saved.id)
    ).all()
    assert len(candidates) == 1
    assert saved.passed_candidate_id == candidates[0].id

    calls_before = len(client.reviews) + len(client.author_requests)
    # The separate readback and report paths use stored candidate/readings/fidelity records, not another model call.
    final = authoring_arm.finalize(db_session, shared.id, root=tmp_path)
    assert final.approved
    assert not final.unapproved
    assert final.judgements == 1
    reread = arms.rows_from_db(db_session, root=tmp_path, experiment="authoring-parity")
    assert [(r.arm, r.met, r.run_id) for r in reread] == [
        ("svg:direct_xml", True, rows[0].run_id),
        ("author_svg", True, shared.id),
    ]
    assert reread[1].fidelity == pytest.approx(0.8)
    calls_after = len(client.reviews) + len(client.author_requests)
    assert calls_after == calls_before


def test_explicit_repeat_metadata_is_used_instead_of_ordinal_readback(db_session: Session, tmp_path: Path) -> None:
    """A resumed second planned repeat stays repeat 2; ordinal recovery alone would incorrectly call it the first."""
    title = make_brief().title
    legacy = harness.run_diagram(
        db_session,
        make_brief(),
        arm="svg",
        profile="direct_xml",
        llm_client=AuthorAndJudge([], [[call(1, "write_svg", svg=GOOD)], [call(2, "judge")], [complete()]]),
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        experiment="repeat-metadata",
        experiment_repeat=2,
        experiment_attempt=4,
    )
    shared = authoring_arm.run_diagram(
        db_session,
        make_brief(),
        llm_client=ReviewingAuthor(
            [_verdict()], [[call(1, "write", artifact={"svg": GOOD})], [call(2, "judge")], [complete()]]
        ),
        root=tmp_path,
        font_files=[FONT],
        experiment="repeat-metadata",
        experiment_repeat=2,
        experiment_attempt=4,
    )
    for row in [legacy, shared]:
        record = db_session.get_one(AgentRun, row.run.id)
        context = engine.RunSpec.model_validate_json(record.spec_json).context
        assert context["experiment_repeat"] == 2
        assert context["experiment_attempt"] == 4
    for row in arms.rows_from_db(db_session, root=tmp_path, experiment="repeat-metadata"):
        assert row.repeat == 2
    assert arms.comparison_attempts(db_session, experiment="repeat-metadata") == {
        (title, "svg:direct_xml", 2): 4,
        (title, "author_svg", 2): 4,
    }

    # A later real attempt replaces the previous root for that same planned repeat: it is not another sample.
    replacement = harness.run_diagram(
        db_session,
        make_brief(),
        arm="svg",
        profile="direct_xml",
        llm_client=AuthorAndJudge([], [[call(1, "write_svg", svg=GOOD)], [call(2, "judge")], [complete()]]),
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        experiment="repeat-metadata",
        experiment_repeat=2,
        experiment_attempt=5,
    )
    reread = arms.rows_from_db(db_session, root=tmp_path, experiment="repeat-metadata")
    assert len(reread) == 2
    assert {row.run_id for row in reread} == {replacement.run.id, shared.run.id}
    assert all(row.repeat == 2 for row in reread)
    assert arms.comparison_attempts(db_session, experiment="repeat-metadata").get((title, "svg:direct_xml", 2)) == 5

    # An interrupted replacement still advances resume allocation even though it has no reportable terminal row.
    replacement_record = db_session.get_one(AgentRun, replacement.run.id)
    spec = engine.RunSpec.model_validate_json(replacement_record.spec_json)
    spec.context["experiment_attempt"] = 6
    pending = engine.create_run(db_session, spec)
    assert pending.status == "queued"
    assert arms.comparison_attempts(db_session, experiment="repeat-metadata")[title, "svg:direct_xml", 2] == 6


def test_shared_arm_reports_stalled_and_unapproved_on_readback(db_session: Session, tmp_path: Path) -> None:
    complaint = _verdict(
        "worse", "no", worst_element="hen", worst_part="the edges are rough", citation=make_brief().rubric()[0]
    )
    client = ReviewingAuthor(
        [
            complaint,
            complaint,
            complaint,
            complaint,
        ],  # one initial, then a repeated complaint and its re-ask, then a stall
        [
            [call(1, "write", artifact={"svg": GOOD})],
            [call(2, "judge")],
            [call(3, "judge")],
            [call(4, "judge")],
            [
                call(
                    5,
                    "Complete",
                    status="blocked",
                    summary="the same complaint kept recurring",
                    reason="readers_disagree",
                )
            ],
        ],
    )
    rows = arms.compare(
        db_session,
        [make_brief()],
        arms=["author_svg"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        experiment="authoring-stall",
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.status == "blocked"
    assert not row.met
    assert row.unapproved
    assert "rough" in row.stalled
    assert row.judgements == 4
    final = authoring_arm.finalize(db_session, row.run_id or 0, root=tmp_path)
    assert final.svg_sha256 is not None
    assert final.unapproved
    assert not final.approved
    assert final.stalled == row.stalled
    assert final.judgements == 4
    reread = arms.rows_from_db(db_session, root=tmp_path, experiment="authoring-stall")
    assert len(reread) == 1
    assert reread[0].unapproved
    assert reread[0].stalled == row.stalled
    assert reread[0].judgements == 4
    assert not reread[0].met
    successful = [
        event
        for event in db_session.scalars(
            select(RunEvent).where(RunEvent.run_id == row.run_id, RunEvent.kind == "tool_result")
        )
        if json.loads(event.payload_json).get("name") == "judge" and not json.loads(event.payload_json).get("is_error")
    ]
    for event, malformed in zip((successful[0], successful[-1]), ("not JSON", "[]"), strict=True):
        payload = json.loads(event.payload_json)
        payload["text"] = malformed
        event.payload_json = json.dumps(payload)
    db_session.flush()
    recovered = authoring_arm.finalize(db_session, row.run_id or 0, root=tmp_path)
    assert recovered.stalled == row.stalled  # the candidate's structured final reading survives malformed bounded text
    assert recovered.judgements == 4
    # The repeated re-ask also has to recover its two-verdict cost when its own text is unreadable.
    reask = json.loads(successful[1].payload_json)
    assert reask["text"].find('"reader_call_count": 2') >= 0
    reask["text"] = (
        '{"passed": false, "done": false, "reader_call_count": 2,'  # clipped after the early counter, before the rest of the verdict
    )
    successful[1].payload_json = json.dumps(reask)
    db_session.flush()
    recovered = authoring_arm.finalize(db_session, row.run_id or 0, root=tmp_path)
    assert recovered.judgements == 4
    # A later non-stalled verdict supersedes an earlier complaint rather than reviving it.
    db_session.add(
        RunEvent(
            run_id=row.run_id or 0,
            seq=max(event.seq for event in successful) + 1,
            kind="tool_result",
            payload_json=json.dumps(
                {
                    "id": "a4",
                    "name": "judge",
                    "text": json.dumps(
                        {
                            "passed": False,
                            "done": False,
                            "reader_call_count": 1,
                            "finding_repeats": 0,
                            "stalled": False,
                            "finding": "",
                        }
                    ),
                }
            ),
            created=datetime.datetime.now(datetime.UTC),
        )
    )
    db_session.flush()
    assert authoring_arm._judge_stats(db_session, authoring_arm._saved(db_session, row.run_id or 0), "blocked")[1] == ""


def test_a_kept_drawing_is_approved_even_when_it_is_not_ready_to_finish(db_session: Session, tmp_path: Path) -> None:
    client = ReviewingAuthor(
        [_verdict("better", "no")],
        [
            [call(1, "write", artifact={"svg": GOOD})],
            [call(2, "judge")],
            [call(3, "Complete", status="failed", summary="more work remains", reason="readers_disagree")],
        ],
    )
    row = arms.compare(
        db_session,
        [make_brief()],
        arms=["author_svg"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        experiment="authoring-approved-not-finished",
    )[0]
    assert row.status == "failed"
    assert not row.met
    assert not row.unapproved
    final = authoring_arm.finalize(db_session, row.run_id or 0, root=tmp_path)
    assert final.approved
    assert not final.unapproved
    assert final.svg_sha256 is not None
    reread = arms.rows_from_db(db_session, root=tmp_path, experiment="authoring-approved-not-finished")
    assert reread[0].met is False
    assert reread[0].unapproved is False


def test_unapproved_fallback_skips_invalid_and_empty_documents(db_session: Session, tmp_path: Path) -> None:
    partial = (
        f"<svg {NS}>"
        '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'
        '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'
        "</svg>"
    )
    client = ReviewingAuthor(
        [],
        [
            [call(1, "write", artifact={"svg": "<svg"})],
            [call(2, "write", artifact={"svg": partial})],
            [call(3, "write", artifact={"svg": f"<svg {NS}/>"})],
        ],
    )
    row = arms.compare(
        db_session,
        [make_brief()],
        arms=["author_svg"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        max_turns=3,
        retrospect=False,
        score=False,
        experiment="authoring-unapproved",
    )[0]
    assert row.status == "budget_exhausted"
    assert not row.met
    assert row.unapproved
    final = authoring_arm.finalize(db_session, row.run_id or 0, root=tmp_path)
    assert final.svg_sha256 is not None
    assert any("budget" in note for note in final.notes)
    assert any("UNAPPROVED" in note for note in final.notes)
    _meta, data = authoring_arm.artifacts.read_bytes(db_session, final.svg_sha256, root=tmp_path)
    text = data.decode()
    assert 'id="hen"' in text
    assert 'id="barn"' not in text


def test_finalize_can_create_a_missing_saved_row_without_a_drawing(db_session: Session, tmp_path: Path) -> None:
    brief = {**make_brief(font_family="Instrument Sans").model_dump(), "_font_files": []}
    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name=authoring_arm.TEMPLATE,
            system_prompt="draw",
            model="free-small",
            initial_user_message="draw",
            context={
                "workload": "authoring",
                "kind": authoring_arm.KIND,
                "brief": brief,
                "models": {"author": "free-small", "judge": "free"},
                "code_mode": "off",
                "tool_groups": ["svg"],
            },
        ),
    )
    run.status = "done"
    run.outcome_json = json.dumps({"summary": "no artifact was written"})
    db_session.commit()
    assert authoring_arm._saved(db_session, run.id) is None
    final = authoring_arm.finalize(db_session, run.id, root=tmp_path)
    assert final.svg_sha256 is None
    assert not final.approved
    assert final.notes
    assert authoring_arm._saved(db_session, run.id) is not None
    wrong_kind = engine.RunSpec.model_validate_json(run.spec_json)
    wrong_kind.context["kind"] = "story"
    run.spec_json = wrong_kind.model_dump_json()
    db_session.commit()
    with pytest.raises(ValueError, match="not a shared diagram_svg run"):
        authoring_arm.finalize(db_session, run.id, root=tmp_path)


def test_the_shared_arm_refuses_a_paid_author_unless_opted_in(db_session: Session, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"author model.*allow_paid"):
        authoring_arm.run_diagram(
            db_session,
            make_brief(),
            model="paid-author",
            judge_model="free-small",
            font_files=[FONT],
            root=tmp_path,
            llm_client=ReviewingAuthor([], []),
        )


def test_an_unscored_shared_run_can_be_scored_later(db_session: Session, tmp_path: Path) -> None:
    client = ReviewingAuthor(
        [_verdict()],
        [
            [call(1, "write", artifact={"svg": GOOD})],
            [call(2, "judge")],
            [complete()],
        ],
    )
    row = arms.compare(
        db_session,
        [make_brief()],
        arms=["author_svg"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        experiment="authoring-score",
    )[0]
    assert row.met
    assert row.fidelity is None
    scored = arms.score_unscored(db_session, client=client, root=tmp_path, only=[row.run_id or 0])
    assert scored == [(row.run_id, pytest.approx(0.8), "")]
    reread = arms.rows_from_db(db_session, root=tmp_path, experiment="authoring-score")
    assert reread[0].fidelity == pytest.approx(0.8)


def test_ordinary_authoring_runs_are_not_comparison_rows(db_session: Session, tmp_path: Path) -> None:
    client = ReviewingAuthor(
        [_verdict()],
        [
            [call(1, "write", artifact={"svg": GOOD})],
            [call(2, "judge")],
            [complete()],
        ],
    )
    brief = {**make_brief(font_family="Silkscreen").model_dump(), "_font_files": [FONT]}
    result, _artifact = runner.run_authoring(
        db_session,
        KINDS[authoring_arm.KIND],
        brief,
        models={"author": "free:author", "judge": "free:judge"},
        llm_client=client,
        root=tmp_path,
        code_mode="off",
    )
    assert result.run.template_name == "authoring.diagram_svg"
    assert arms.rows_from_db(db_session, root=tmp_path) == []


def test_a_local_position_revert_is_not_counted_as_a_model_judgement(db_session: Session, tmp_path: Path) -> None:
    client = ReviewingAuthor(
        [_verdict("better", "no"), _verdict()],
        [
            [call(1, "write", artifact={"svg": GOOD})],
            [call(2, "judge")],
            [call(3, "edit", patch={"edits": [{"old": 'x="40" y="80"', "new": 'x="290" y="80"'}]})],
            [call(4, "judge")],
            [call(5, "judge")],
            [complete()],
        ],
    )
    row = arms.compare(
        db_session,
        [make_brief()],
        arms=["author_svg"],
        llm_client=client,
        root=tmp_path,
        font_files=[FONT],
        retrospect=False,
        score=False,
        experiment="authoring-local-revert",
    )[0]
    assert row.met
    assert len(client.reviews) == 2  # the broken-position guard rejects locally, without asking the review model
    assert row.judgements == 2
    events = db_session.scalars(
        select(RunEvent).where(RunEvent.run_id == row.run_id, RunEvent.kind == "tool_result")
    ).all()
    reverted = next(event for event in events if '"verdict": "reverted"' in str(json.loads(event.payload_json)["text"]))
    payload = json.loads(reverted.payload_json)
    payload["text"] = '{"passed": false, "done": false, "reader_call_count": 1, "verdict": "reverted",'
    reverted.payload_json = json.dumps(payload)
    db_session.flush()
    saved = authoring_arm._saved(db_session, row.run_id or 0)
    assert authoring_arm._judge_stats(db_session, saved, "done") == (2, "")


def test_the_shared_arm_does_not_let_the_author_be_the_judge(db_session: Session, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="pick a different judge model"):
        authoring_arm.run_diagram(
            db_session,
            make_brief(),
            model="free:same",
            judge_model="free:same",
            font_files=[FONT],
            root=tmp_path,
        )


def test_the_shared_arm_rejects_unsupported_profile_overrides(db_session: Session) -> None:
    assert arms.parse_arm("author_svg") == ("author_svg", None)
    with pytest.raises(ValueError, match="no SVG document"):
        authoring_arm._normalised(make_brief(), [], None)
    with pytest.raises(ValueError, match="no SVG document"):
        authoring_arm._normalised(make_brief(), [], {"svg": "   "})
    with pytest.raises(ValueError, match="starting drawing"):
        arms.parse_arm("author_svg@free-small")
    with pytest.raises(ValueError, match="no-judge-review"):
        arms.compare(db_session, [make_brief()], arms=["author_svg"], judge_review=False, score=False)
    with pytest.raises(ValueError, match="judge-cites"):
        arms.compare(db_session, [make_brief()], arms=["author_svg"], judge_cites=True, score=False)
