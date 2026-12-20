"""Backward compatibility for vector runs recorded by the original task, without reviving its duplicate execution loop."""

import datetime
import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import engine, gates, worker
from strataagent.models import AgentRun, PipelineRun, RunEvent, VectorCandidate
from strataagent.tools import ToolContext, ToolGroup
from strataagent.vectorise import agent_harness, scene, sweep


def _legacy_run(
    db: Session,
    root: Path,
    *,
    arm: str = "arm_h_opus_harness",
    approval: bool = True,
) -> tuple[AgentRun, Any, Any, Any]:
    item = next(i for i in sweep.seed_starter_corpus(db, root=root) if i.name == "circle_and_arc")
    row = db.get_one(agent_harness.VectorItem, item.id)
    baseline = agent_harness.start_vector_session(db, row, policy="clean", root=root)
    pipeline = gates.start_review(db, item.id) if approval else None
    run = engine.create_run(
        db,
        engine.RunSpec(
            template_name=arm,
            template_version=1,
            system_prompt="Test reconstruction of a previously recorded vectorisation arm.",
            model="model-stub",
            initial_user_message="Refine the baseline.",
            initial_image_refs=[baseline.source_sha256],
            context={
                "workload": agent_harness.WORKLOAD,
                "item_id": item.id,
                "arm": arm,
                "policy": "clean",
            },
        ),
        pipeline_run_id=pipeline.id if pipeline is not None else None,
        stage_name="produce_candidate" if pipeline is not None else None,
    )
    return run, baseline, item, pipeline


def _record_tool_call(
    db: Session,
    run: AgentRun,
    root: Path,
    seq: int,
    name: str,
    arguments: dict[str, Any],
    tools: ToolGroup | None = None,
) -> Any:
    """Record a real original-tool result as a historical ledger entry, including genuine refusals."""
    group = tools or agent_harness.tools_for_vectorise_run(run, root=root)
    ctx = ToolContext(session=db, run_id=run.id, artifact_root=root)
    result = group.execute(ctx, name, arguments, endings_only=False)
    for kind, payload in [
        ("tool_call", {"id": f"old_{seq}", "name": name, "arguments": arguments}),
        ("tool_result", {"id": f"old_{seq}", "text": result.text, "is_error": result.is_error}),
    ]:
        db.add(
            RunEvent(
                run_id=run.id,
                seq=seq,
                kind=kind,
                payload_json=json.dumps(payload),
                created=datetime.datetime.now(datetime.UTC),
            )
        )
    return result


def _apply_first_candidate(db: Session, run: AgentRun, root: Path, baseline: Any, seq: int, tools: ToolGroup) -> Any:
    candidate_id = agent_harness._cand_id("r_001", 0, baseline.proposals["r_001"][0])
    return _record_tool_call(
        db,
        run,
        root,
        seq,
        "apply_candidate",
        {"region_id": "r_001", "candidate_id": candidate_id, "expected_version": 1},
        tools,
    )


def _vectors_for_arm(db: Session) -> list[VectorCandidate]:
    return list(db.scalars(select(VectorCandidate).where(VectorCandidate.backend == "arm_h_opus_harness")))


def test_a_historical_ledger_restores_rollbacks_and_skips_failed_or_read_only_calls(
    db_session: Session, tmp_path: Path
):
    run, baseline, _item, _pipeline = _legacy_run(db_session, tmp_path, approval=False)
    original = scene.compile_scene_to_svg(baseline.current)
    tools = agent_harness.build_harness_tool_group(baseline)
    applied = _apply_first_candidate(db_session, run, tmp_path, baseline, 1, tools)
    assert not applied.is_error
    assert baseline.current.version == 2
    candidate_id = agent_harness._cand_id("r_001", 0, baseline.proposals["r_001"][0])
    failed = _record_tool_call(
        db_session,
        run,
        tmp_path,
        2,
        "apply_candidate",
        {"region_id": "r_missing", "candidate_id": candidate_id, "expected_version": 1},
    )
    assert failed.is_error
    assert not _record_tool_call(db_session, run, tmp_path, 3, "inspect_scene", {}, tools).is_error
    assert not _record_tool_call(db_session, run, tmp_path, 4, "rollback", {"version": 1}, tools).is_error
    db_session.commit()

    rebuilt = agent_harness.rebuild_session(
        db_session, run, engine.RunSpec.model_validate_json(run.spec_json), root=tmp_path
    )
    assert (
        rebuilt.current.version == 3
    )  # rollback restores the chosen scene as a new revision, rather than rewinding history
    assert [h.version for h in rebuilt.history] == [1, 2, 3]
    assert scene.compile_scene_to_svg(rebuilt.current) == original


def test_a_historical_terminal_run_records_and_reuses_its_approval(db_session: Session, tmp_path: Path):
    run, baseline, item, _pipeline = _legacy_run(db_session, tmp_path)
    tools = agent_harness.build_harness_tool_group(baseline)
    assert not _apply_first_candidate(db_session, run, tmp_path, baseline, 1, tools).is_error
    run.status = "done"
    db_session.commit()

    assert worker.step_one(db_session, run.id, artifact_root=tmp_path).status == "done"
    expected = _vectors_for_arm(db_session)
    assert len(expected) == 1
    assert worker.step_one(db_session, run.id, artifact_root=tmp_path).status == "done"
    assert _vectors_for_arm(db_session) == expected
    (approval,) = gates.list_for_item(db_session, item.id)
    assert approval.run_id == run.id
    assert approval.candidate_id == expected[0].id
    assert approval.bound_digest == expected[0].svg_sha256


def test_a_historical_vector_run_without_its_original_source_is_not_approved(db_session: Session, tmp_path: Path):
    run, baseline, item, pipeline = _legacy_run(db_session, tmp_path)
    tools = agent_harness.build_harness_tool_group(baseline)
    assert not _apply_first_candidate(db_session, run, tmp_path, baseline, 1, tools).is_error
    run.status = "done"
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    run.spec_json = spec.model_copy(update={"initial_image_refs": []}).model_dump_json()
    db_session.commit()

    assert agent_harness.finalize_run(db_session, run, root=tmp_path) is None
    current = db_session.get_one(agent_harness.PipelineRun, pipeline.id)
    assert current.status == "blocked"
    assert json.loads(current.output_json)["reason"] == "source_superseded"
    assert gates.list_for_item(db_session, item.id) == []
    assert _vectors_for_arm(db_session) == []


def test_a_failed_historical_direct_submission_blocks_no_candidate(db_session: Session, tmp_path: Path):
    run, baseline, item, pipeline = _legacy_run(db_session, tmp_path, arm="arm_d_opus_direct")
    run.status = "failed"
    db_session.commit()

    assert agent_harness.finalize_run(db_session, run, vs=baseline, root=tmp_path) is None
    current = db_session.get_one(agent_harness.PipelineRun, pipeline.id)
    assert current.status == "blocked"
    assert json.loads(current.output_json)["reason"] == "no_candidate"
    assert gates.list_for_item(db_session, item.id) == []
    assert not list(db_session.scalars(select(VectorCandidate).where(VectorCandidate.backend == "arm_d_opus_direct")))


def test_historical_rebuild_chooses_the_old_arm_tools_and_refuses_bad_context(db_session: Session, tmp_path: Path):
    run, baseline, _item, _pipeline = _legacy_run(db_session, tmp_path, approval=False)
    tools = agent_harness.tools_for_vectorise_run(run, root=tmp_path)
    assert tools.get_spec("apply_candidate").name == "apply_candidate"
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    rebuilt = agent_harness.rebuild_session(db_session, run, spec, root=tmp_path)
    assert rebuilt.source_sha256 == baseline.source_sha256

    direct_run, _baseline, _item, _pipeline = _legacy_run(db_session, tmp_path, arm="arm_d_opus_direct", approval=False)
    direct = agent_harness.tools_for_vectorise_run(direct_run, root=tmp_path)
    assert direct.get_spec("submit_svg").name == "submit_svg"
    db_session.expunge(direct_run)
    with pytest.raises(RuntimeError, match="must be attached to a session"):
        agent_harness.tools_for_vectorise_run(direct_run, root=tmp_path)

    direct_run.status = "queued"
    db_session.add(direct_run)
    assert agent_harness.finalize_run(db_session, direct_run, root=tmp_path) is None
    direct_run.status = "done"
    unknown = engine.RunSpec.model_validate_json(direct_run.spec_json)
    direct_run.spec_json = unknown.model_copy(
        update={"context": {**unknown.context, "arm": "unknown_arm"}}
    ).model_dump_json()
    with pytest.raises(ValueError, match="unknown vectorisation arm"):
        agent_harness.finalize_run(db_session, direct_run, root=tmp_path)


def test_invalid_candidate_version_argument_is_not_applied(db_session: Session, tmp_path: Path) -> None:
    run, baseline, _item, _pipeline = _legacy_run(db_session, tmp_path, approval=False)
    candidate_id = agent_harness._cand_id("r_001", 0, baseline.proposals["r_001"][0])
    tools = agent_harness.build_harness_tool_group(baseline)
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    refused = tools.execute(
        ctx,
        "apply_candidate",
        {"region_id": "r_001", "candidate_id": candidate_id, "expected_version": "not-a-number"},
    )
    assert refused.is_error
    assert baseline.current.version == 1


def test_a_valid_historical_direct_svg_records_measured_candidate_and_approval(
    db_session: Session, tmp_path: Path
) -> None:
    run, _baseline, item, _pipeline = _legacy_run(db_session, tmp_path, arm="arm_d_opus_direct")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
        '<rect x="8" y="8" width="48" height="48" fill="#000000" />'
        "</svg>"
    )
    result = _record_tool_call(db_session, run, tmp_path, 1, "submit_svg", {"svg": svg})
    assert not result.is_error
    run.status = "done"
    db_session.commit()

    recorded = agent_harness.finalize_run(db_session, run, root=tmp_path)
    assert recorded is not None
    assert recorded.backend == "arm_d_opus_direct"
    assert isinstance(recorded.metrics.foreground_iou, float)
    assert agent_harness.finalize_run(db_session, run, root=tmp_path).id == recorded.id
    candidates = list(
        db_session.scalars(select(agent_harness.VectorCandidate).where(agent_harness.VectorCandidate.id == recorded.id))
    )
    assert len(candidates) == 1
    (approval,) = gates.list_for_item(db_session, item.id)
    assert approval.candidate_id == recorded.id
    assert approval.run_id == run.id
    assert approval.bound_digest == recorded.svg_sha256


def test_a_candidate_can_infer_an_unambiguous_region_and_missing_selection_is_refused(
    db_session: Session, tmp_path: Path
) -> None:
    run, baseline, _item, _pipeline = _legacy_run(db_session, tmp_path, approval=False)
    candidate_id = agent_harness._cand_id("r_001", 0, baseline.proposals["r_001"][0])
    tools = agent_harness.build_harness_tool_group(baseline)
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    inferred = tools.execute(ctx, "apply_candidate", {"candidate_id": candidate_id, "expected_version": 1})
    assert not inferred.is_error
    assert baseline.current.version == 2
    assert baseline.region_history
    for bad_selection in ({"expected_version": 2}, {"expected_version": 2, "changes": [None]}):
        refused = tools.execute(ctx, "apply_candidate", bad_selection)
        assert refused.is_error
        assert baseline.current.version == 2


def test_inspection_reports_matched_current_and_best_candidate_iou(db_session: Session, tmp_path: Path):
    run, baseline, _item, _pipeline = _legacy_run(db_session, tmp_path, approval=False)
    cid = agent_harness._cand_id("r_001", 0, baseline.proposals["r_001"][0])
    group = agent_harness.build_harness_tool_group(baseline)
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    applied = group.execute(ctx, "apply_candidate", {"region_id": "r_001", "candidate_id": cid, "expected_version": 1})
    assert not applied.is_error
    inspected = group.execute(ctx, "inspect_scene", {"sort_by": "iou_gap", "offset": 0, "limit": 10})
    assert not inspected.is_error
    report = json.loads(inspected.text)
    assert report["sort_by"] == "iou_gap"
    assert report["offset"] == 0
    assert report["limit"] == 10
    assert report["scene_version"] == baseline.current.version
    assert (
        report["regions_listed"] == f"{len(report['regions'])} of {report['region_count']} sorted by iou_gap (offset=0)"
    )
    assert len(report["regions"]) <= 10
    impacts = [row["iou_gap"] * row["area_px"] for row in report["regions"]]
    assert impacts == sorted(impacts, reverse=True)
    region = next(row for row in report["regions"] if row["region_id"] == "r_001")
    assert region["current_kind"] is not None
    assert region["current_local_iou"] is not None
    assert region["best_candidate_id"]
    assert region["best_candidate_iou"] is not None
    assert region["iou_gap"] >= 0


def test_unfinished_or_stopped_pipeline_work_does_not_create_a_candidate(db_session: Session, tmp_path: Path):
    run, baseline, _item, pipeline = _legacy_run(db_session, tmp_path)
    assert pipeline is not None
    pipeline.status = "done"
    run.status = "done"
    pipeline_run_id = pipeline.id
    assert (
        agent_harness.record_authoring_result(db_session, baseline, arm="arm_h_opus_harness", run=run, root=tmp_path)
        is None
    )
    assert agent_harness.finalize_run(db_session, run, root=tmp_path) is None
    db_session.commit()
    db_session.expire_all()
    assert db_session.get_one(PipelineRun, pipeline_run_id).status == "done"
    assert _vectors_for_arm(db_session) == []

    unfinished, _baseline, _item, _pipeline = _legacy_run(db_session, tmp_path, approval=False)
    unfinished.status = "running"
    assert (
        agent_harness.record_authoring_result(
            db_session, baseline, arm="arm_h_opus_harness", run=unfinished, root=tmp_path
        )
        is None
    )
    assert agent_harness.finalize_run(db_session, unfinished, root=tmp_path) is None
    assert _vectors_for_arm(db_session) == []


def test_a_worse_direct_svg_does_not_replace_the_measured_best(db_session: Session, tmp_path: Path):
    run, baseline, _item, _pipeline = _legacy_run(db_session, tmp_path, arm="arm_d_opus_direct", approval=False)
    tools = agent_harness.tools_for_vectorise_run(run, root=tmp_path)
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    prefix = f'<svg xmlns="http://www.w3.org/2000/svg" width="{baseline.width}" height="{baseline.height}" viewBox="0 0 {baseline.width} {baseline.height}">'
    strong = prefix + f'<rect width="{baseline.width}" height="{baseline.height}" fill="#000000" /></svg>'
    blank = prefix + f'<rect width="{baseline.width}" height="{baseline.height}" fill="#ffffff" /></svg>'
    first = tools.execute(ctx, "submit_svg", {"svg": strong})
    assert not first.is_error
    first_score = baseline.best_metrics.foreground_iou
    best_svg = baseline.best_svg
    second = tools.execute(ctx, "submit_svg", {"svg": blank})
    assert not second.is_error
    assert first_score > json.loads(second.text)["metrics"]["foreground_iou"]
    assert baseline.best_metrics.foreground_iou == first_score
    assert baseline.best_svg == best_svg


def test_lowest_iou_sort_places_unknown_current_scores_below_numeric_scores(db_session: Session, tmp_path: Path):
    run, baseline, _item, _pipeline = _legacy_run(db_session, tmp_path, approval=False)
    known = agent_harness._cand_id("r_001", 0, baseline.proposals["r_001"][0])
    tools = agent_harness.build_harness_tool_group(baseline)
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    assert not tools.execute(
        ctx, "apply_candidate", {"region_id": "r_001", "candidate_id": known, "expected_version": 1}
    ).is_error
    report = json.loads(tools.execute(ctx, "inspect_scene", {"sort_by": "lowest_iou"}).text)
    assert report["sort_by"] == "lowest_iou"
    scores = [
        (2.0 if row["current_local_iou"] is None else float(row["current_local_iou"]), -row["area_px"])
        for row in report["regions"]
    ]
    assert scores == sorted(scores)
    assert any(row["current_local_iou"] is not None for row in report["regions"])
