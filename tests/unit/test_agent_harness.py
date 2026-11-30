"""Unit tests for M3c Phase 6 agentic vectorisation harness (Arms C/D direct, Arms G/H harness, pilot report)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from strata_python.testing import run_cli

from strataagent import cli, engine, llm
from strataagent.server.app import create_app
from strataagent.vectorise import agent_harness, sweep


class ScriptedLlm:
    """Deterministic `LlmClient` double playing back a scripted sequence of responses (sync or async)."""

    def __init__(self, responses: list[llm.LlmResponse]) -> None:
        self._responses = list(responses)
        self.requests: list[llm.LlmRequest] = []
        self.submitted: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.requests.append(req)
        return self._responses.pop(0)

    def submit_async(self, req: llm.LlmRequest) -> int:
        self.submitted.append(req)
        return 700 + len(self.submitted)

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return None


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
