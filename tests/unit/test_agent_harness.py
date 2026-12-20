"""Unit tests for M3c Phase 6 agentic vectorisation harness (Arms C/D direct, Arms G/H harness, pilot report)."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.testing import run_cli

from strataagent import cli, engine, gates, llm, worker
from strataagent.models import RunEvent
from strataagent.server.app import create_app
from strataagent.vectorise import agent_harness, sweep

HARNESS_CRITERION = "Current scene is valid pure-vector SVG and best feasible reconstruction is retained."


def _complete(call_id: str, criterion: str = HARNESS_CRITERION) -> llm.LlmResponse:
    return llm.LlmResponse(
        tool_calls=[
            llm.LlmToolCall(
                id=call_id,
                name="Complete",
                arguments={
                    "status": "done",
                    "summary": "done",
                    "criteria": [{"criterion": criterion, "status": "met", "evidence": "verified"}],
                },
            )
        ]
    )


def test_parked_batch_run_rebuilds_tools_replays_state_and_records_candidate(db_session: Session, tmp_path: Path):
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    item = next(i for i in items if i.name == "circle_and_arc")

    # A candidate id the deterministic session will offer for the first region.
    row = db_session.get(agent_harness.VectorItem, item.id)
    assert row is not None
    vs = agent_harness._init_session(db_session, row, policy="clean", root=tmp_path)
    cid = agent_harness._cand_id("r_001", 0, vs.proposals["r_001"][0])

    def apply(call_id: str, version: int) -> llm.LlmResponse:
        return llm.LlmResponse(
            tool_calls=[
                llm.LlmToolCall(
                    id=call_id,
                    name="apply_candidate",
                    arguments={"region_id": "r_001", "candidate_id": cid, "expected_version": version},
                )
            ]
        )

    # Job 701 applies at version 1; job 702 applies at version 2, which is valid only if the first apply was replayed
    # when the worker rebuilt the session from the ledger; job 703 completes.
    client = ScriptedLlm([], async_responses={701: apply("a1", 1), 702: apply("a2", 2), 703: _complete("z")})
    parked = agent_harness.run_agent_arm(
        db_session,
        item.id,
        arm="arm_h_opus_harness",
        priority="low",
        llm_client=client,
        root=tmp_path,
        require_approval=True,
    )
    assert parked.run.status == "waiting_llm"
    assert parked.candidate is None

    for _ in range(2):
        worker.tick(db_session, llm_client=client, artifact_root=tmp_path)

    # Simulate a crash after the engine commits the final turn and before the worker opens the gate.
    engine.resume_waiting_runs(
        db_session,
        llm_client=client,
        tools_for_run=lambda row: worker.default_tools_for_run(row, tmp_path, llm_client=client),
        artifact_root=tmp_path,
    )
    with Session(db_session.get_bind()) as restarted:
        assert gates.list_for_item(restarted, item.id) == []
        recovered = worker.tick(restarted, llm_client=client, artifact_root=tmp_path)
        assert [r.id for r in recovered] == [parked.run.id]

    run = store_run(db_session, parked.run.id)
    assert run.status == "done", db_session.get_one(agent_harness.AgentRun, parked.run.id).outcome_json
    events = engine.list_events(db_session, parked.run.id)
    results = [e for e in events if e.kind == "tool_result" and e.payload["name"] == "apply_candidate"]
    assert len(results) == 2
    assert all(not e.payload["is_error"] for e in results)  # the second apply passed its version check

    detail = sweep.get_item_detail(db_session, item.id)
    candidate = next(c for c in detail.candidates if c.backend == "arm_h_opus_harness")
    with Session(db_session.get_bind()) as restarted:
        (gate,) = gates.list_for_item(restarted, item.id)
        assert (gate.state, gate.bound_digest, gate.run_id) == ("open", candidate.svg_sha256, run.id)
        assert worker.step_one(restarted, run.id, artifact_root=tmp_path).status == "done"
        assert gates.list_for_item(restarted, item.id) == [gate]


def store_run(s: Session, run_id: int) -> engine.RunSummary:
    from strataagent import store

    return store.get_run(s, run_id)


def test_direct_arm_without_a_submission_records_no_candidate(db_session: Session, tmp_path: Path):
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    item = next(i for i in items if i.name == "circle_and_arc")
    client = ScriptedLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(id="f1", name="Complete", arguments={"status": "failed", "summary": "gave up"})
                ]
            )
        ]
    )
    res = agent_harness.run_agent_arm(
        db_session, item.id, arm="arm_d_opus_direct", priority="high", llm_client=client, root=tmp_path
    )
    assert res.run.status == "failed"
    assert res.candidate is None
    detail = sweep.get_item_detail(db_session, item.id)
    assert not any(c.backend == "arm_d_opus_direct" for c in detail.candidates)


class ScriptedLlm:
    """Deterministic `LlmClient` double playing back a scripted sequence of responses (sync or async)."""

    def __init__(
        self, responses: list[llm.LlmResponse], async_responses: dict[int, llm.LlmResponse] | None = None
    ) -> None:
        self._responses = list(responses)
        self.async_responses = dict(async_responses or {})
        self.requests: list[llm.LlmRequest] = []
        self.submitted: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.requests.append(req)
        return self._responses.pop(0)

    def submit_async(self, req: llm.LlmRequest) -> int:
        self.submitted.append(req)
        return 700 + len(self.submitted)

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return self.async_responses.get(job_id)


def test_arm_g_harness_tools_version_check_rollback_and_pareto(db_session: Session, tmp_path: Path):
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    target = next(i for i in items if i.name == "circle_and_arc")

    # Scripted agent: inspect -> propose -> bad version + valid apply -> classify_residuals -> rollback -> Complete
    class DynamicHarnessLlm(ScriptedLlm):
        def __init__(self) -> None:
            super().__init__([])
            self._turn = 0

        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            self.requests.append(req)
            self._turn += 1
            if self._turn == 1:
                return llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(id="c1", name="inspect_scene", arguments={}),
                        llm.LlmToolCall(id="c2", name="propose_reconstructions", arguments={"region_id": "r_001"}),
                        llm.LlmToolCall(id="c3", name="propose_reconstructions", arguments={"region_id": "r_missing"}),
                    ],
                    usage=llm.LlmUsage(tokens_in=200, tokens_out=30, cost_usd=0.001),
                )
            if self._turn == 2:
                # Extract a real candidate_id from the propose_reconstructions tool result
                cand_id = "r_001:0:fallback_vtracer"
                for m in req.messages:
                    if m.get("role") == "tool" and m.get("tool_call_id") == "c2":
                        data = json.loads(str(m.get("content", "{}")))
                        cand_id = data["candidates"][0]["candidate_id"]
                return llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(
                            id="c4",
                            name="apply_candidate",
                            arguments={"region_id": "r_001", "candidate_id": cand_id, "expected_version": 99},
                        ),
                        llm.LlmToolCall(
                            id="c4b",
                            name="apply_candidate",
                            arguments={"region_id": "r_001", "candidate_id": cand_id, "expected_version": 1},
                        ),
                        llm.LlmToolCall(id="c5", name="classify_residuals", arguments={}),
                        llm.LlmToolCall(id="c6", name="rollback", arguments={"version": 1}),
                        llm.LlmToolCall(id="c7", name="rollback", arguments={"version": 999}),
                    ],
                    usage=llm.LlmUsage(tokens_in=300, tokens_out=40, cost_usd=0.001),
                )
            return llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="c8",
                        name="Complete",
                        arguments={
                            "status": "done",
                            "summary": "Verified Arm B baseline scene.",
                            "criteria": [
                                {
                                    "criterion": "Current scene is valid pure-vector SVG and best feasible reconstruction is retained.",
                                    "status": "met",
                                    "evidence": "inspect_scene and apply_candidate passed svg_guard",
                                }
                            ],
                        },
                    )
                ],
                usage=llm.LlmUsage(tokens_in=350, tokens_out=25, cost_usd=0.001),
            )

    fake = DynamicHarnessLlm()

    res = agent_harness.run_agent_arm(
        db_session,
        target.id,
        arm="arm_g_haiku_harness",
        policy="clean",
        priority="high",
        llm_client=fake,
        root=tmp_path,
    )
    assert res.run.status == "done"
    assert res.candidate is not None
    assert res.candidate.backend == "arm_g_haiku_harness"
    assert res.candidate.metrics.foreground_iou > 0.7

    # Second call updates existing candidate in place
    res2 = agent_harness.run_agent_arm(
        db_session,
        target.id,
        arm="arm_g_haiku_harness",
        policy="clean",
        priority="high",
        llm_client=ScriptedLlm(
            [
                llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(
                            id="k1",
                            name="Complete",
                            arguments={
                                "status": "done",
                                "summary": "ok",
                                "criteria": [
                                    {
                                        "criterion": "Current scene is valid pure-vector SVG and best feasible reconstruction is retained.",
                                        "status": "met",
                                        "evidence": "arm_b baseline verified",
                                    }
                                ],
                            },
                        )
                    ]
                )
            ]
        ),
        root=tmp_path,
    )
    assert res2.candidate is not None
    assert res2.candidate.id == res.candidate.id

    # Verify trace export has events
    trace_lines = engine.export_trace_jsonl(db_session, res.run.id).strip().splitlines()
    assert len(trace_lines) >= 5

    # Verify pilot report aggregates across candidates
    report = agent_harness.build_pilot_report(db_session)
    assert report.total_items == len(items)
    assert report.total_candidates >= 1
    assert any(a.backend == "arm_g_haiku_harness" for a in report.arms)


def test_arm_c_direct_svg_validation_and_batch_parking(db_session: Session, tmp_path: Path):
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    target = next(i for i in items if i.name == "circle_and_arc")

    valid_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256">'
        '<rect width="256" height="256" fill="#fff"/>'
        '<circle cx="128" cy="128" r="72" fill="none" stroke="#111" stroke-width="5"/>'
        "</svg>"
    )
    fake = ScriptedLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(id="d1", name="submit_svg", arguments={"svg": "<svg><script>x</script></svg>"}),
                    llm.LlmToolCall(id="d2", name="submit_svg", arguments={"svg": valid_svg}),
                ]
            ),
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="d3",
                        name="Complete",
                        arguments={
                            "status": "done",
                            "summary": "Submitted direct SVG.",
                            "criteria": [
                                {
                                    "criterion": "A valid pure-vector SVG has been submitted and rendered via submit_svg.",
                                    "status": "met",
                                    "evidence": "submit_svg returned metrics and render artifact",
                                }
                            ],
                        },
                    )
                ]
            ),
        ]
    )
    res = agent_harness.run_agent_arm(
        db_session,
        target.id,
        arm="arm_c_haiku_direct",
        priority="high",
        llm_client=fake,
        root=tmp_path,
    )
    assert res.run.status == "done"
    assert res.candidate is not None
    assert res.candidate.backend == "arm_c_haiku_direct"

    # Low-priority batch mode parks cleanly in waiting_llm without recording a premature candidate
    batch_fake = ScriptedLlm([])
    parked = agent_harness.run_agent_arm(
        db_session,
        target.id,
        arm="arm_h_opus_harness",
        priority="low",
        llm_client=batch_fake,
        root=tmp_path,
    )
    assert parked.run.status == "waiting_llm"
    assert parked.run.pending_llm_job_id == 701
    assert parked.candidate is None

    with pytest.raises(KeyError):
        agent_harness.run_agent_arm(db_session, 99999, llm_client=batch_fake, root=tmp_path)


def test_vectorise_report_api_and_cli():
    with TestClient(create_app()) as c:
        c.post("/api/vectorise/items/seed")
        items = c.get("/api/vectorise/items").json()
        c.post(f"/api/vectorise/items/{items[0]['id']}/sweep", json={"backends": ["vtracer"]})
        rep = c.get("/api/vectorise/report")
        assert rep.status_code == 200
        assert rep.json()["total_candidates"] == 3

    assert run_cli(cli.main, "vectorise", "report").code == 0
    rep_json = json.loads(run_cli(cli.main, "vectorise", "report", "--json").stdout)
    assert rep_json["total_candidates"] == 3
    assert run_cli(cli.main, "vectorise", "agent", "--item", "missing_item", check=False).code != 0


def test_harness_answers_stay_small_on_a_busy_picture_and_accept_component_ids(db_session: Session, tmp_path: Path):
    # A scanned engraving has thousands of regions and residuals; listing all of them made answers of 129 KB and 3.7 MB
    # that were offloaded where the model could not read them (trial on omarchy, 2026-11-30).
    import io

    from PIL import Image, ImageDraw

    from strataagent.tools import ToolContext

    im = Image.new("RGB", (240, 240), "white")
    draw = ImageDraw.Draw(im)
    for y in range(4, 236, 8):
        for x in range(4, 236, 8):
            draw.rectangle((x, y, x + 3, y + 3), fill="black")  # 29 x 29 separate dots
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    item = sweep.import_raster_item(db_session, "dots", buf.getvalue(), root=tmp_path)
    row = db_session.get(agent_harness.VectorItem, item.id)
    assert row is not None
    vs = agent_harness._init_session(db_session, row, policy="clean", root=tmp_path)
    assert len(vs.regions) > agent_harness.LIST_LIMIT
    tools = agent_harness.build_harness_tool_group(vs)
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="inspect"))
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)

    scene = json.loads(tools.execute(ctx, "inspect_scene", {}).text)
    assert scene["region_count"] == len(vs.regions)
    assert len(scene["regions"]) == agent_harness.LIST_LIMIT
    assert len(scene["components"]) <= agent_harness.LIST_LIMIT

    res = json.loads(tools.execute(ctx, "classify_residuals", {}).text)
    assert len(res["residuals"]) <= agent_harness.LIST_LIMIT
    assert sum(c["count"] for c in res["by_category"].values()) == res["residual_count"]

    rid = scene["regions"][0]["region_id"]
    by_component = tools.execute(ctx, "propose_reconstructions", {"region_id": f"c_{rid}"})
    assert not by_component.is_error
    assert json.loads(by_component.text)["region_id"] == rid


def test_split_region_harness_tool(db_session: Session, tmp_path: Path):
    import io

    from PIL import Image, ImageDraw

    from strataagent.tools import ToolContext

    # 1. Clean '+' cross is auto-split by Arm B; _init_session reconciles regions/proposals with the adopted split.
    im_auto = Image.new("RGB", (96, 96), "white")
    draw_auto = ImageDraw.Draw(im_auto)
    draw_auto.rectangle((12, 44, 84, 52), fill="black")
    draw_auto.rectangle((44, 12, 52, 84), fill="black")
    buf_auto = io.BytesIO()
    im_auto.save(buf_auto, format="PNG")
    auto_item = sweep.import_raster_item(db_session, "auto_split_cross", buf_auto.getvalue(), root=tmp_path)
    auto_row = db_session.get(agent_harness.VectorItem, auto_item.id)
    assert auto_row is not None
    auto_vs = agent_harness._init_session(db_session, auto_row, policy="clean", root=tmp_path)
    assert {r.region_id for r in auto_vs.regions} == {c.id.removeprefix("c_") for c in auto_vs.current.components}
    assert len(auto_vs.regions) == 2

    # 2. junction_cross has cubic S-curves crossing straight lines so Arm B keeps it as 1 fallback region;
    # the agent can call split_region on demand, roll it back cleanly, and run detect_hatching.
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    jc_item = next(i for i in items if i.name == "junction_cross")
    jc_row = db_session.get(agent_harness.VectorItem, jc_item.id)
    assert jc_row is not None
    vs = agent_harness._init_session(db_session, jc_row, policy="clean", root=tmp_path)
    tools = agent_harness.build_harness_tool_group(vs)
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="split"))
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)

    # Version conflict guard & unknown region guard.
    assert tools.execute(ctx, "split_region", {"region_id": "r_001", "expected_version": 99}).is_error
    assert tools.execute(ctx, "split_region", {"region_id": "r_999", "expected_version": 1}).is_error

    # Non-splittable single-bar region returns split=False cleanly.
    small_im = Image.new("RGB", (64, 64), "white")
    ImageDraw.Draw(small_im).rectangle((10, 26, 54, 34), fill="black")
    small_buf = io.BytesIO()
    small_im.save(small_buf, format="PNG")
    small_item = sweep.import_raster_item(db_session, "plain_bar", small_buf.getvalue(), root=tmp_path)
    small_row = db_session.get(agent_harness.VectorItem, small_item.id)
    assert small_row is not None
    small_vs = agent_harness._init_session(db_session, small_row, policy="clean", root=tmp_path)
    small_tools = agent_harness.build_harness_tool_group(small_vs)
    no_split = small_tools.execute(
        ctx, "split_region", {"region_id": small_vs.regions[0].region_id, "expected_version": 1}
    )
    assert not no_split.is_error
    assert json.loads(no_split.text)["split"] is False

    # Splittable junction_cross separates into stroke sub-regions and increments scene_version.
    cross_reg = vs.regions[0]
    pre_split_ids = {r.region_id for r in vs.regions}
    did_split = tools.execute(ctx, "split_region", {"region_id": cross_reg.region_id, "expected_version": 1})
    assert not did_split.is_error
    payload = json.loads(did_split.text)
    assert payload["split"] is True
    assert payload["scene_version"] == 2
    assert payload["sub_region_count"] >= 2
    assert len(payload["sub_regions"]) <= agent_harness.LIST_LIMIT
    assert "diff_artifact" in payload
    assert cross_reg.region_id not in vs.proposals

    # Rolling back to version 1 restores both the scene AND the pre-split regions/proposals catalog!
    rb = tools.execute(ctx, "rollback", {"version": 1})
    assert not rb.is_error
    assert {r.region_id for r in vs.regions} == pre_split_ids
    assert cross_reg.region_id in vs.proposals

    # detect_hatching tool reports detected=False on non-hatch region and detected=True on hatch_patch.
    no_hatch = tools.execute(ctx, "detect_hatching", {"region_id": cross_reg.region_id})
    assert not no_hatch.is_error
    assert json.loads(no_hatch.text)["detected"] is False
    assert tools.execute(ctx, "detect_hatching", {"region_id": "r_999"}).is_error

    hp_item = next(i for i in items if i.name == "hatch_patch")
    hp_row = db_session.get(agent_harness.VectorItem, hp_item.id)
    assert hp_row is not None
    hp_vs = agent_harness._init_session(db_session, hp_row, policy="clean", root=tmp_path)
    hp_tools = agent_harness.build_harness_tool_group(hp_vs)
    yes_hatch = hp_tools.execute(ctx, "detect_hatching", {"region_id": hp_vs.regions[0].region_id})
    assert not yes_hatch.is_error
    hp_data = json.loads(yes_hatch.text)
    assert hp_data["detected"] is True
    assert hp_data["line_count"] >= 10


def test_harness_clean_completion_respects_deliberate_rollback(db_session: Session, tmp_path: Path):
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    cross = next(i for i in items if i.name == "junction_cross")
    row = db_session.get(agent_harness.VectorItem, cross.id)
    assert row is not None
    baseline_vs = agent_harness._init_session(db_session, row, policy="clean", root=tmp_path)
    baseline_segs = baseline_vs.best_metrics.complexity.segment_count

    # Agent splits r_001 (which may raise IoU and segment count), then deliberately rolls back to v1 and completes.
    fake = ScriptedLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="rb1",
                        name="split_region",
                        arguments={"region_id": "r_001", "expected_version": 1},
                    )
                ]
            ),
            llm.LlmResponse(tool_calls=[llm.LlmToolCall(id="rb2", name="rollback", arguments={"version": 1})]),
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="rb3",
                        name="Complete",
                        arguments={
                            "status": "done",
                            "summary": "Rolled back split because clean policy prefers simpler trace.",
                            "criteria": [
                                {
                                    "criterion": "Current scene is valid pure-vector SVG and best feasible reconstruction is retained.",
                                    "status": "met",
                                    "evidence": "rolled back to v1",
                                }
                            ],
                        },
                    )
                ]
            ),
        ]
    )
    res = agent_harness.run_agent_arm(
        db_session,
        cross.id,
        arm="arm_g_haiku_harness",
        policy="clean",
        priority="high",
        llm_client=fake,
        root=tmp_path,
    )
    assert res.run.status == "done"
    assert res.run.digest is not None
    assert res.run.digest.rollbacks == 1
    assert res.run.digest.high_friction is False
    assert res.candidate is not None
    assert res.candidate.metrics.complexity.segment_count == baseline_segs


def test_export_vectorise_eval_pushes_dataset_spec_and_outputs(db_session: Session, tmp_path: Path):
    from strataagent.vectorise import eval_export

    with pytest.raises(ValueError, match="No vectorisation items"):
        eval_export.export_vectorise_eval(db_session, experiment_name="vec-demo", root=tmp_path)

    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    cross = next(i for i in items if i.name == "junction_cross")

    with pytest.raises(ValueError, match="No vectorisation candidates"):
        eval_export.export_vectorise_eval(db_session, experiment_name="vec-demo", root=tmp_path)

    # Sweep arm_b on junction_cross to produce clean/facsimile/abstract candidates.
    sweep.run_baseline_sweep(db_session, cross.id, backends=["arm_b"], root=tmp_path)

    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_put(path: str, body: dict[str, Any]) -> dict[str, Any]:
        calls.append((path, body))
        return {"ok": True}

    with pytest.raises(ValueError, match="Baseline 'missing'"):
        eval_export.export_vectorise_eval(
            db_session,
            experiment_name="vec-demo",
            policy="clean",
            baseline="missing",
            root=tmp_path,
            put_fn=fake_put,
        )
    with pytest.raises(ValueError, match="No candidates matched"):
        eval_export.export_vectorise_eval(
            db_session,
            experiment_name="vec-demo",
            candidates=["nope"],
            root=tmp_path,
            put_fn=fake_put,
        )

    summary = eval_export.export_vectorise_eval(
        db_session,
        experiment_name="vec-demo",
        dataset_name="vec-starter",
        policy="clean",
        baseline="arm_b",
        root=tmp_path,
        put_fn=fake_put,
    )
    assert summary.experiment == "vec-demo"
    assert summary.dataset == "vec-starter"
    assert summary.items == len(items)
    assert summary.candidates == ["arm_b"]
    assert summary.baseline == "arm_b"
    assert summary.recorded_outputs == 1

    paths = [p for p, _ in calls]
    assert paths == [
        "/api/evals/datasets/vec-starter",
        "/api/evals/vec-demo/spec",
        "/api/evals/vec-demo/outputs/arm_b",
    ]
    ds_body = calls[0][1]
    assert len(ds_body["items"]) == len(items)
    assert Path(ds_body["items"][0]["input"]["image"]).is_file()
    spec_body = calls[1][1]
    assert spec_body["role"] == "vectorise"
    assert spec_body["decision"]["primary"] == "vec_ink_f1"
    out_rec = calls[2][1]["records"][0]
    assert out_rec["item_id"] == "junction_cross"
    assert out_rec["output"]["svg"].startswith("<svg")
    assert out_rec["output"]["nodes"] == out_rec["output"]["metrics"]["complexity"]["segment_count"]
    assert Path(out_rec["output"]["path"]).is_file()

    # Real HTTP end-to-end path through `_default_put` (`strata_python.clients.models.request`) and CLI `export-eval`.
    import http.server
    import threading

    http_calls: list[tuple[str, dict[str, Any]]] = []

    class _EvalStub(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_PUT(self) -> None:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
            http_calls.append((self.path, body))
            raw = json.dumps({"ok": True}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _EvalStub)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base_url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        real_summary = eval_export.export_vectorise_eval(
            db_session,
            experiment_name="vec-http",
            policy="clean",
            base_url=base_url,
            root=tmp_path,
        )
    finally:
        srv.shutdown()
        srv.server_close()

    assert real_summary.recorded_outputs == 1
    assert [p for p, _ in http_calls] == [
        "/api/evals/datasets/vec-http",
        "/api/evals/vec-http/spec",
        "/api/evals/vec-http/outputs/arm_b",
    ]
    assert isinstance(http_calls[2][1]["records"][0]["output"]["nodes"], int)


def test_scene_and_metrics_match_between_old_and_new_engines(db_session: Session, tmp_path: Path):
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    item = next(i for i in items if i.name == "circle_and_arc")
    row = db_session.get(agent_harness.VectorItem, item.id)
    assert row is not None
    vs = agent_harness._init_session(db_session, row, policy="clean", root=tmp_path)
    candidate_id = agent_harness._cand_id("r_001", 0, vs.proposals["r_001"][0])

    def run(use_legacy: bool):
        client = ScriptedLlm(
            [
                llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(
                            id="apply",
                            name="apply_candidate",
                            arguments={"region_id": "r_001", "candidate_id": candidate_id, "expected_version": 1},
                        )
                    ]
                ),
                llm.LlmResponse(tool_calls=[llm.LlmToolCall(id="inspect", name="inspect_scene", arguments={})]),
                llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(
                            id="end",
                            name="Complete",
                            arguments={
                                "status": "done",
                                "summary": "Measured the fitted scene.",
                                "criteria": [
                                    {
                                        "criterion": HARNESS_CRITERION,
                                        "status": "met",
                                        "evidence": "inspect_scene and apply_candidate returned the fitted scene",
                                    }
                                ],
                            },
                        )
                    ]
                ),
            ]
        )
        return agent_harness.run_agent_arm(
            db_session,
            item.id,
            arm="arm_h_opus_harness",
            llm_client=client,
            root=tmp_path,
            use_legacy=use_legacy,
        )

    before = run(True)
    after = run(False)
    assert before.run.status == "done"
    assert after.run.status == "done"
    assert before.candidate is not None
    assert after.candidate is not None
    assert after.candidate.svg_sha256 == before.candidate.svg_sha256
    assert after.candidate.metrics.foreground_iou == before.candidate.metrics.foreground_iou
    assert after.candidate.metrics.complexity.segment_count == before.candidate.metrics.complexity.segment_count


def test_harness_spawn_subagent_read_only_delegation(db_session: Session, tmp_path: Path):
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    cross = next(i for i in items if i.name == "junction_cross")

    # Sequence of LLM responses across parent -> child (sync inside SpawnSubagent) -> parent:
    # 1. Parent spawns an isolated read-only subagent to inspect the scene.
    # 2. Child calls `inspect_scene` (allowed) and tries `apply_candidate` (rejected: not in child's read-only tools).
    # 3. Child completes with a summary.
    # 4. Parent completes cleanly.
    fake = ScriptedLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="p1",
                        name="SpawnSubagent",
                        arguments={
                            "task": "Inspect the current scene and report region count.",
                            "mode": "isolated",
                            "max_turns": 3,
                        },
                    )
                ]
            ),
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(id="c1", name="inspect_scene", arguments={}),
                    llm.LlmToolCall(
                        id="c2",
                        name="apply_candidate",
                        arguments={"region_id": "r_001", "candidate_id": "cand_0", "expected_version": 1},
                    ),
                ]
            ),
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="c3",
                        name="Complete",
                        arguments={"status": "done", "summary": "Inspected scene: 1 region."},
                    )
                ]
            ),
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="p2",
                        name="Complete",
                        arguments={
                            "status": "done",
                            "summary": "Subagent confirmed scene is clean.",
                            "criteria": [
                                {
                                    "criterion": "Current scene is valid pure-vector SVG and best feasible reconstruction is retained.",
                                    "status": "met",
                                    "evidence": "subagent inspection",
                                }
                            ],
                        },
                    )
                ]
            ),
        ]
    )

    res = agent_harness.run_agent_arm(
        db_session,
        cross.id,
        arm="arm_g_haiku_harness",
        policy="clean",
        priority="high",
        llm_client=fake,
        root=tmp_path,
    )
    assert res.run.status == "done"
    assert res.run.digest is not None
    assert res.run.digest.subagents_spawned == 1

    # Verify child run was recorded with parent_run_id and could not mutate via apply_candidate.
    parent_events = list(
        db_session.scalars(select(RunEvent).where(RunEvent.run_id == res.run.id).order_by(RunEvent.seq.asc())).all()
    )
    spawn_res = next(
        json.loads(ev.payload_json)
        for ev in parent_events
        if ev.kind == "tool_result" and json.loads(ev.payload_json).get("id") == "p1"
    )
    spawn_payload = json.loads(spawn_res["text"])
    assert spawn_payload["status"] == "done"
    child_events = list(
        db_session.scalars(
            select(RunEvent).where(RunEvent.run_id == int(spawn_payload["child_run_id"])).order_by(RunEvent.seq.asc())
        ).all()
    )
    c2_res = next(
        json.loads(ev.payload_json)
        for ev in child_events
        if ev.kind == "tool_result" and json.loads(ev.payload_json).get("id") == "c2"
    )
    assert c2_res["is_error"] is True
    assert "not granted" in c2_res["text"]


def test_apply_candidate_lenient_batch_overlapping_order_and_helpful_errors(db_session: Session, tmp_path: Path):
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    np_item = next(i for i in items if i.name == "near_parallel")
    row = db_session.get(agent_harness.VectorItem, np_item.id)
    assert row is not None
    vs = agent_harness._init_session(db_session, row, policy="clean", root=tmp_path)
    tools = agent_harness.build_harness_tool_group(vs)
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="batch apply test"))
    tctx = agent_harness.ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)

    # Helpful error messages on version conflict, missing changes, invalid region, invalid candidate (atomic).
    res_ver = tools.execute(
        tctx, "apply_candidate", {"expected_version": 99, "region_id": "r_001", "candidate_id": "x"}
    )
    assert res_ver.is_error
    assert "Resubmit with expected_version=1" in res_ver.text

    res_bad_ver = tools.execute(tctx, "apply_candidate", {"expected_version": "abc"})
    assert res_bad_ver.is_error
    assert "must be an integer" in res_bad_ver.text

    res_empty = tools.execute(tctx, "apply_candidate", {"expected_version": 1})
    assert res_empty.is_error
    assert "Missing candidate selection" in res_empty.text

    res_bad_list = tools.execute(tctx, "apply_candidate", {"expected_version": 1, "changes": []})
    assert res_bad_list.is_error
    assert "non-empty list" in res_bad_list.text

    res_bad_entry = tools.execute(tctx, "apply_candidate", {"expected_version": 1, "changes": ["not_a_dict"]})
    assert res_bad_entry.is_error
    assert "changes[0]" in res_bad_entry.text

    res_incomplete = tools.execute(
        tctx, "apply_candidate", {"expected_version": 1, "changes": [{"region_id": "r_001"}]}
    )
    assert res_incomplete.is_error
    assert "Incomplete change" in res_incomplete.text

    res_bad_reg = tools.execute(
        tctx,
        "apply_candidate",
        {"expected_version": 1, "changes": [{"region_id": "r_999", "candidate_id": "r_999:0:x"}]},
    )
    assert res_bad_reg.is_error
    assert "Known regions:" in res_bad_reg.text

    # Propose candidates for r_001 and r_002; test atomic rejection when second item in batch is invalid.
    p1 = json.loads(tools.execute(tctx, "propose_reconstructions", {"region_id": "r_001"}).text)["candidates"]
    p2 = json.loads(tools.execute(tctx, "propose_reconstructions", {"region_id": "r_002"}).text)["candidates"]
    r1_c0 = p1[0]["candidate_id"]
    r1_c1 = p1[-1]["candidate_id"]
    r2_c0 = p2[0]["candidate_id"]

    res_atomic = tools.execute(
        tctx,
        "apply_candidate",
        {
            "expected_version": 1,
            "changes": [
                {"region_id": "r_001", "candidate_id": r1_c0},
                {"region_id": "r_002", "candidate_id": "r_002:99:bogus"},
            ],
        },
    )
    assert res_atomic.is_error
    assert "Valid candidates:" in res_atomic.text
    assert r2_c0 in res_atomic.text
    assert vs.current.version == 1  # untouched on error

    # Lenient batch: omit region_id on r_002 (inferred from candidate_id prefix) and apply overlapping r_001 entries
    # in order so the second r_001 entry wins atomically in one version bump!
    res_ok = tools.execute(
        tctx,
        "apply_candidate",
        {
            "expected_version": 1,
            "changes": [
                {"region_id": "r_001", "candidate_id": r1_c0},
                {"candidate_id": r2_c0},
                {"region_id": "c_r_001", "candidate_id": r1_c1},
            ],
        },
    )
    assert not res_ok.is_error
    payload = json.loads(res_ok.text)
    assert payload["scene_version"] == 2
    assert [a["candidate_id"] for a in payload["applied"]] == [r1_c0, r2_c0, r1_c1]
    assert vs.current.version == 2
    comp_r1 = next(c for c in vs.current.components if c.id == "c_r_001")
    assert comp_r1.provenance == p1[-1]["provenance"]

    # Batch propose_reconstructions, detect_hatching, split_region, and rollback helpful errors.
    prop_batch = tools.execute(tctx, "propose_reconstructions", {"region_ids": ["r_001", "c_r_002", "r_001"]})
    assert not prop_batch.is_error
    pb_data = json.loads(prop_batch.text)
    assert [p["region_id"] for p in pb_data["proposals"]] == ["r_001", "r_002"]

    prop_empty = tools.execute(tctx, "propose_reconstructions", {})
    assert prop_empty.is_error
    assert "Known regions:" in prop_empty.text

    prop_bad_list = tools.execute(tctx, "propose_reconstructions", {"region_ids": []})
    assert prop_bad_list.is_error
    assert "non-empty list" in prop_bad_list.text

    prop_unknown = tools.execute(tctx, "propose_reconstructions", {"region_ids": ["r_001", "r_999"]})
    assert prop_unknown.is_error
    assert "Known regions:" in prop_unknown.text

    hatch_batch = tools.execute(tctx, "detect_hatching", {"regions": ["r_001", "r_002"]})
    assert not hatch_batch.is_error
    hb_data = json.loads(hatch_batch.text)
    assert [r["region_id"] for r in hb_data["results"]] == ["r_001", "r_002"]

    hatch_unknown = tools.execute(tctx, "detect_hatching", {"region_id": "r_999"})
    assert hatch_unknown.is_error
    assert "Known regions:" in hatch_unknown.text

    split_bad_ver = tools.execute(tctx, "split_region", {"expected_version": "bad", "region_ids": ["r_001"]})
    assert split_bad_ver.is_error
    assert "Resubmit with expected_version=2" in split_bad_ver.text

    split_conflict = tools.execute(tctx, "split_region", {"expected_version": 99, "region_ids": ["r_001"]})
    assert split_conflict.is_error
    assert "Resubmit with expected_version=2" in split_conflict.text

    split_no_junc = tools.execute(tctx, "split_region", {"expected_version": 2, "region_ids": ["r_001", "r_002"]})
    assert not split_no_junc.is_error
    assert json.loads(split_no_junc.text)["split"] is False

    rb_bad = tools.execute(tctx, "rollback", {"version": "abc"})
    assert rb_bad.is_error
    assert "Available versions:" in rb_bad.text

    rb_miss = tools.execute(tctx, "rollback", {"version": 99})
    assert rb_miss.is_error
    assert "Available versions: 1, 2" in rb_miss.text

    # inspect_scene sorting, paging, top_improvable_regions, and helpful validation errors.
    ins_bad_sort = tools.execute(tctx, "inspect_scene", {"sort_by": "bogus"})
    assert ins_bad_sort.is_error
    assert "area_px" in ins_bad_sort.text

    ins_bad_off = tools.execute(tctx, "inspect_scene", {"offset": "nope"})
    assert ins_bad_off.is_error
    assert "must be integers" in ins_bad_off.text

    ins_gap = tools.execute(tctx, "inspect_scene", {"sort_by": "iou_gap", "offset": 0, "limit": 2})
    assert not ins_gap.is_error
    gap_data = json.loads(ins_gap.text)
    assert len(gap_data["regions"]) == 2
    assert "top_improvable_regions" in gap_data
    assert "current_local_iou" in gap_data["regions"][0]
    assert "best_candidate_id" in gap_data["regions"][0]

    ins_low = tools.execute(tctx, "inspect_scene", {"sort_by": "lowest_iou", "offset": 1, "limit": 2})
    assert not ins_low.is_error
    assert json.loads(ins_low.text)["offset"] == 1
