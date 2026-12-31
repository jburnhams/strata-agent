import datetime
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import engine, llm, mcp_client, pipeline_observation, pipelines, worker
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup, make_complete_tool
from tests.unit.test_engine import FakeLlm


def test_hybrid_deterministic_and_batched_agent_pipeline(db_session: Session, tmp_path: Path):
    def propose(_s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
        return {"candidates": ["arc", "cubic"], "source": data["image"]}

    def export_stage(_s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
        return {"svg": f"<svg>{data['choose']['summary']}</svg>"}

    pipe = pipelines.Pipeline(
        name="vectorise-pilot",
        stages=[
            pipelines.DeterministicStage(name="propose", fn=propose),
            pipelines.AgentStage(
                name="choose",
                build_spec=lambda d: engine.RunSpec(
                    model="claude-haiku",
                    priority="normal",
                    initial_user_message=f"Pick best of {d['candidates']} for {d['source']}",
                ),
                build_tools=lambda _d: ToolGroup([make_complete_tool()]),
            ),
            pipelines.DeterministicStage(name="export", fn=export_stage),
        ],
    )

    fake = FakeLlm()
    pr = pipelines.start_pipeline(db_session, pipe, {"image": "plate1.png"}, llm_client=fake, artifact_root=tmp_path)
    assert pr.status == "waiting"
    assert pr.current_stage == 1

    # Complete the parked batch job and resume the pipeline.
    fake.finish_job(
        100,
        llm.LlmResponse(
            tool_calls=[llm.LlmToolCall(id="c1", name="Complete", arguments={"status": "done", "summary": "cubic"})]
        ),
    )
    done = pipelines.advance_pipeline(db_session, pr.id, pipe, llm_client=fake, artifact_root=tmp_path)
    assert done.status == "done"
    out = json.loads(done.output_json or "{}")
    assert out["svg"] == "<svg>cubic</svg>"
    # Advancing a completed pipeline is a no-op.
    assert pipelines.advance_pipeline(db_session, pr.id, pipe, llm_client=fake).status == "done"
    observed = pipeline_observation.to_archive(json.loads(done.state_json)).model_dump(mode="json")
    assert [(a["stage"], a["kind"], a["disposition"]) for a in observed["attempts"]] == [
        ("propose", "deterministic", "completed"),
        ("choose", "agent", "completed"),
        ("export", "deterministic", "completed"),
    ]
    run = db_session.scalars(select(AgentRun)).one()
    assert observed["attempts"][1]["agent_run_ids"] == [run.id]
    assert run.pipeline_run_id == done.id
    assert run.stage_name == "choose"


def test_an_interrupted_deterministic_attempt_is_finished_before_its_retry(db_session: Session) -> None:
    calls = 0

    def almost(_s: Session, _d: dict[str, Any], _r: Path | None) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise KeyboardInterrupt  # a hard stop after the start checkpoint, not a stage-declared failure
        return {"published": True}

    pipe = pipelines.Pipeline("interrupted", [pipelines.DeterministicStage("post", almost)])
    with pytest.raises(KeyboardInterrupt):
        pipelines.start_pipeline(db_session, pipe, {}, llm_client=FakeLlm())
    row = db_session.scalars(select(pipelines.PipelineRun)).one()
    active = pipeline_observation.require_active(json.loads(row.state_json), "post", 0, "deterministic")
    assert active.disposition == "running"
    assert row.status == "running"

    done = pipelines.advance_pipeline(db_session, row.id, pipe, llm_client=FakeLlm())
    attempts = pipeline_observation.read(json.loads(done.state_json)).attempts
    assert [(a.ordinal, a.disposition, a.cause) for a in attempts] == [
        (1, "interrupted", "initial"),
        (2, "completed", "retry"),
    ]
    assert len({a.attempt_id for a in attempts}) == 2
    assert json.loads(done.output_json or "{}") == {"published": True}


def test_agent_result_survives_an_observer_crash_without_reopening_the_model(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipe = pipelines.Pipeline("observation-recovery", [_agent("review")])
    original_dump = pipeline_observation._dump

    def refuse_final_observation(
        pr: pipelines.PipelineRun, state: dict[str, Any], observed: pipeline_observation.Observation
    ) -> None:
        if observed.active_attempt_id is None:
            raise OSError("result observation did not reach its checkpoint")
        original_dump(pr, state, observed)

    monkeypatch.setattr(pipeline_observation, "_dump", refuse_final_observation)
    created: list[int] = []
    with pytest.raises(OSError, match="result observation did not reach its checkpoint"):
        pipelines.start_pipeline(
            db_session, pipe, {}, llm_client=FakeLlm([_done("kept")]), on_created=lambda row: created.append(row.id)
        )
    monkeypatch.setattr(pipeline_observation, "_dump", original_dump)
    db_session.rollback()  # the engine's completed run is durable independently of this failed pipeline checkpoint
    before = len(db_session.scalars(select(AgentRun)).all())
    done = pipelines.advance_pipeline(db_session, created[0], pipe, llm_client=FakeLlm([]))
    assert done.status == "done"
    assert len(db_session.scalars(select(AgentRun)).all()) == before == 1
    observed = pipeline_observation.read(json.loads(done.state_json))
    assert [(a.stage, a.disposition, a.agent_run_ids) for a in observed.attempts] == [("review", "completed", [before])]
    assert json.loads(done.output_json or "{}")["review"]["summary"] == "kept"


def test_legacy_agent_result_replays_without_reopening_the_model(db_session: Session) -> None:
    now = datetime.datetime.now(datetime.UTC)
    row = pipelines.PipelineRun(
        pipeline_name="legacy-agent", status="running", current_stage=0, input_json="{}",
        state_json="{}", output_json=None, created=now, updated=now,
    )  # fmt: skip
    db_session.add(row)
    db_session.flush()
    run = engine.create_run(
        db_session,
        engine.RunSpec(model="m", initial_user_message="review"),
        pipeline_run_id=row.id,
        stage_name="review",
    )
    row.state_json = json.dumps({"data": {}, "active_run_id": run.id})
    db_session.commit()
    completed = engine.step_run(
        db_session, run.id, llm_client=FakeLlm([_done("kept legacy result")]), tools=ToolGroup([make_complete_tool()])
    )
    assert completed.status == "done"

    advanced = pipelines.advance_pipeline(
        db_session, row.id, pipelines.Pipeline("legacy-agent", [_agent("review")]), llm_client=FakeLlm([])
    )
    assert advanced.status == "done"
    assert len(db_session.scalars(select(AgentRun)).all()) == 1
    observed = pipeline_observation.to_archive(json.loads(advanced.state_json))
    assert observed.complete is False
    assert [(a.cause, a.disposition, a.agent_run_ids) for a in observed.attempts] == [
        ("legacy_resume", "completed", [run.id])
    ]
    assert observed.attempts[0].result is not None
    assert observed.attempts[0].result.value["summary"] == "kept legacy result"
    assert json.loads(advanced.output_json or "{}")["review"]["summary"] == "kept legacy result"


def test_new_agent_attempt_requires_a_stage_identity(db_session: Session) -> None:
    now = datetime.datetime.now(datetime.UTC)
    row = pipelines.PipelineRun(
        pipeline_name="identity", status="running", current_stage=0, input_json="{}",
        state_json="{}", output_json=None, created=now, updated=now,
    )  # fmt: skip
    db_session.add(row)
    db_session.flush()
    run = engine.create_run(
        db_session, engine.RunSpec(initial_user_message="review"), pipeline_run_id=row.id, stage_name="review"
    )
    run.stage_name = None
    with pytest.raises(ValueError, match="needs its agent stage identity"):
        pipelines._checkpoint_attempt(row, {"attempts": []}, run)
    assert pipeline_observation.read({}).attempts == []


def test_observation_store_rejection_stops_the_pipeline(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    def must_not_run(_s: Session, _d: dict[str, Any], _r: Path | None) -> dict[str, Any]:
        nonlocal called
        called = True
        return {"posted": True}

    def refuse_store(
        _pr: pipelines.PipelineRun, _state: dict[str, Any], _obs: pipeline_observation.Observation
    ) -> None:
        raise OSError("pipeline observation store refused the write")

    monkeypatch.setattr(pipeline_observation, "_dump", refuse_store)
    pipe = pipelines.Pipeline("unobserved", [pipelines.DeterministicStage("post", must_not_run)])
    with pytest.raises(OSError, match="observation store refused"):
        pipelines.start_pipeline(db_session, pipe, {}, llm_client=FakeLlm())
    row = db_session.scalars(select(pipelines.PipelineRun)).one()
    assert row.status == "running"
    assert not called
    assert pipeline_observation.to_archive(json.loads(row.state_json)).complete is False


@pytest.mark.parametrize("names", [["", "other"], ["same", "same"]])
def test_observed_stage_names_are_stable_and_unique(db_session: Session, names: list[str]) -> None:
    pipe = pipelines.Pipeline(
        "bad-stages", [pipelines.DeterministicStage(name, lambda _s, _d, _r: {}) for name in names]
    )
    with pytest.raises(ValueError, match="stage"):
        pipelines.start_pipeline(db_session, pipe, {}, llm_client=FakeLlm())
    assert db_session.scalars(select(pipelines.PipelineRun)).all() == []


def test_pipeline_failure_paths(db_session: Session):
    def explode(_s: Session, _d: dict[str, Any], _r: Path | None) -> dict[str, Any]:
        raise RuntimeError("bad geometry")

    p1 = pipelines.Pipeline(name="fail-det", stages=[pipelines.DeterministicStage(name="boom", fn=explode)])
    pr1 = pipelines.start_pipeline(db_session, p1, {}, llm_client=FakeLlm())
    assert pr1.status == "failed"
    assert "bad geometry" in (pr1.output_json or "")

    p2 = pipelines.Pipeline(
        name="fail-agent",
        stages=[
            pipelines.AgentStage(
                name="decide",
                build_spec=lambda _d: engine.RunSpec(model="m", priority="high", initial_user_message="go"),
                build_tools=lambda _d: ToolGroup([make_complete_tool()]),
            )
        ],
    )
    pr2 = pipelines.start_pipeline(
        db_session,
        p2,
        {},
        llm_client=FakeLlm(
            [
                llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(id="c1", name="Complete", arguments={"status": "blocked", "summary": "unclear"})
                    ]
                )
            ]
        ),
    )
    assert pr2.status == "blocked"

    with pytest.raises(KeyError, match="no pipeline run 999"):
        pipelines.advance_pipeline(db_session, 999, p2, llm_client=FakeLlm())


def test_pipeline_budget_exhausted_is_terminal_on_resume(db_session: Session):
    from strataagent import builtins

    p = pipelines.Pipeline(
        name="budget-agent",
        stages=[
            pipelines.AgentStage(
                name="work",
                build_spec=lambda _d: engine.RunSpec(
                    model="m",
                    priority="high",
                    initial_user_message="go",
                    budgets=engine.RunBudgets(max_turns=1),
                ),
                build_tools=lambda _d: ToolGroup([builtins.make_read_tool(), make_complete_tool()]),
            )
        ],
    )
    fake = FakeLlm(
        [
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="c1", name="Read", arguments={"ref": f"artifact://{'0' * 64}"})]
            ),
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="c2", name="Read", arguments={"ref": f"artifact://{'0' * 64}"})]
            ),
        ]
    )
    pr = pipelines.start_pipeline(db_session, p, {}, llm_client=fake)
    assert pr.status == "budget_exhausted"
    runs_before = len(db_session.scalars(select(AgentRun)).all())
    assert runs_before == 1

    # Resuming a budget-exhausted pipeline must be a no-op (no second AgentRun created).
    resumed = pipelines.advance_pipeline(db_session, pr.id, p, llm_client=FakeLlm([]))
    assert resumed.status == "budget_exhausted"
    assert len(db_session.scalars(select(AgentRun)).all()) == 1


@pytest.mark.parametrize("result", ["live", "expired", "missing", "offline", "worker_offline", "automatic", "repeated"])
def test_pipeline_retry_inherits_acknowledged_mcp_task(
    db_session: Session, http_server: ScriptedServer, monkeypatch: pytest.MonkeyPatch, result: str
):
    clock = SimpleNamespace(now=1000.0)
    for module in (engine, mcp_client, pipelines):
        monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: clock.now))

    def rpc(request_id: int, **fields: object) -> None:
        http_server.route("POST", "/mcp", {"jsonrpc": "2.0", "id": request_id, **fields}, once=True)

    def discovery() -> None:
        rpc(
            1,
            result={
                "resultType": "complete",
                "supportedVersions": ["2026-07-28"],
                "capabilities": {"tools": {}, "extensions": {"io.modelcontextprotocol/tasks": {}}},
            },
        )
        rpc(
            2,
            result={
                "resultType": "complete",
                "tools": [
                    {
                        "name": "publish",
                        "inputSchema": {"type": "object", "properties": {}},
                        "execution": {"taskSupport": "required"},
                    }
                ],
            },
        )

    url = http_server.url + "/mcp"
    automatic = result in ("automatic", "repeated")
    definition = pipelines.Pipeline(
        "review",
        [
            pipelines.AgentStage(
                "publish",
                lambda _data: engine.RunSpec(initial_user_message="Publish", mcp_servers=[url]),
                lambda _data: ToolGroup([*mcp_client.load_mcp_tools(url), make_complete_tool()]),
                retry=pipelines.RetryPolicy(max_attempts=3) if automatic else None,
            )
        ],
    )
    fake = FakeLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(id="original", name="publish"),
                    llm.LlmToolCall(id="unstarted", name="publish"),
                ]
            ),
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="finish",
                        name="Complete",
                        arguments={"status": "done", "summary": "Published"},
                    )
                ]
            ),
        ]
    )

    discovery()
    rpc(3, result={"resultType": "task", "taskId": "publish-1", "status": "working", "ttl": 2000})
    pipe = pipelines.start_pipeline(db_session, definition, {}, llm_client=fake)
    assert pipe.status == "waiting"
    previous_id = json.loads(pipe.state_json)["active_run_id"]
    pipe_id = pipe.id
    if result == "live":
        # A worker already recorded the original interruption. The pipeline reconciles it before the explicit retry.
        engine.fail_run(db_session, previous_id, "worker interrupted")
        assert pipelines.advance_pipeline(db_session, pipe_id, definition, llm_client=fake).status == "blocked"
    if automatic:
        engine.fail_run(db_session, previous_id, "worker interrupted", failure_kind="infra_failure")
    clock.now += 3 if result == "expired" else 1
    if result in ("offline", "worker_offline"):
        http_server.route("POST", "/mcp", status=503, once=True)  # Discovery
        http_server.route("POST", "/mcp", status=503, once=True)  # Legacy handshake fallback
    elif result != "expired":
        discovery()
        if result == "repeated":
            rpc(3, result={"resultType": "complete", "taskId": "publish-1", "status": "working"})
        elif result == "missing":
            rpc(3, error={"code": -32602, "message": "Unknown task"})
        else:
            rpc(
                3,
                result={
                    "resultType": "complete",
                    "taskId": "publish-1",
                    "status": "completed",
                    "result": {"content": [{"type": "text", "text": "Original publication succeeded."}]},
                },
            )

    with Session(db_session.get_bind()) as restarted:
        if automatic:
            retry = pipelines.advance_pipeline(restarted, pipe_id, definition, llm_client=fake)
        else:
            retry = pipelines.retry_interrupted_stage(
                restarted, pipe_id, definition, interrupted_run_id=previous_id, llm_client=fake
            )
        if result == "repeated":
            assert retry.status == "waiting"
            retry_id = json.loads(retry.state_json)["active_run_id"]
            engine.fail_run(restarted, retry_id, "worker interrupted again", failure_kind="lease_lost")
            retry = pipelines.advance_pipeline(restarted, pipe_id, definition, llm_client=fake)
        if result in ("offline", "worker_offline"):
            assert retry.status == "waiting"
            clock.now += 2
            if result == "worker_offline":
                http_server.route("POST", "/mcp", status=503, once=True)
                http_server.route("POST", "/mcp", status=503, once=True)
                advanced = worker.tick(restarted, llm_client=fake)
                assert [run.status for run in advanced] == ["blocked"]
            retry = pipelines.advance_pipeline(restarted, pipe_id, definition, llm_client=fake)
        assert retry.status == ("done" if result in ("live", "automatic") else "blocked")
        assert restarted.get_one(AgentRun, previous_id).status == "blocked"
        run_count = len(list(restarted.scalars(select(AgentRun))))
        assert run_count == (1 if result == "expired" else 2)
        # Save the status first: the second call may mutate the same PipelineRun instance it returns.
        expected_status = retry.status
        again = pipelines.retry_interrupted_stage(
            restarted, pipe_id, definition, interrupted_run_id=previous_id, llm_client=fake
        )
        assert again.status == expected_status
        assert len(list(restarted.scalars(select(AgentRun)))) == run_count

        if result in ("live", "automatic"):
            (initial, resumed) = fake.requests
            assert initial.run_id == previous_id
            assert resumed.run_id != previous_id
            assert any(message.get("content") == "Original publication succeeded." for message in resumed.messages)
            assert any("Do not reissue" in message.get("content", "") for message in resumed.messages)
            assert json.loads(retry.output_json or "{}")["publish"]["summary"] == "Published"
        else:
            assert len(fake.requests) == 1
            output = json.loads(retry.output_json or "{}")
            assert (output["error"], output["tool"], output["task_id"]) == (
                "repeated_infra_failure" if result == "repeated" else "expired_task_handle",
                "publish",
                "publish-1",
            )

    requests = [request.json() for request in http_server.requests]
    assert sum(request["method"] == "tools/call" for request in requests) == 1
    assert [request["params"]["taskId"] for request in requests if request["method"] == "tasks/get"] == (
        [] if result in ("expired", "offline", "worker_offline") else ["publish-1"]
    )


def test_retry_rejects_a_stage_without_an_interrupted_task(db_session: Session):
    definition = pipelines.Pipeline(
        "work",
        [
            pipelines.AgentStage(
                "agent",
                lambda _data: engine.RunSpec(initial_user_message="go"),
                lambda _data: ToolGroup([make_complete_tool()]),
            )
        ],
    )
    fake = FakeLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="blocked",
                        name="Complete",
                        arguments={"status": "blocked", "summary": "needs review"},
                    )
                ]
            )
        ]
    )
    pipe = pipelines.start_pipeline(db_session, definition, {}, llm_client=fake)
    run_id = json.loads(pipe.output_json or "{}")["run_id"]
    with pytest.raises(ValueError, match="pipeline definition"):
        pipelines.retry_interrupted_stage(
            db_session, pipe.id, pipelines.Pipeline("wrong", []), interrupted_run_id=run_id, llm_client=fake
        )
    with pytest.raises(ValueError, match="current agent stage"):
        pipelines.retry_interrupted_stage(
            db_session, pipe.id, pipelines.Pipeline("work", []), interrupted_run_id=run_id, llm_client=fake
        )
    with pytest.raises(ValueError, match="no acknowledged MCP task"):
        pipelines.retry_interrupted_stage(db_session, pipe.id, definition, interrupted_run_id=run_id, llm_client=fake)
    assert pipe.status == "blocked"
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    ("policy", "expected"),
    [(pipelines.RetryPolicy(max_attempts=3), 1), (pipelines.RetryPolicy(max_attempts=2, on=("failed",)), 2)],
)
def test_failed_stage_retry_requires_opt_in_and_counts_initial_attempt(
    db_session: Session,
    policy: pipelines.RetryPolicy,
    expected: int,
):
    stage = pipelines.AgentStage(
        "work",
        lambda _: engine.RunSpec(initial_user_message="go"),
        lambda _: ToolGroup([make_complete_tool()]),
        retry=policy,
    )
    pipeline = pipelines.Pipeline("retry", [stage])
    failure = llm.LlmResponse(
        tool_calls=[
            llm.LlmToolCall(id="f", name="Complete", arguments={"status": "failed", "summary": "Failed"}),
        ]
    )
    fake = FakeLlm([failure] * expected)
    row = pipelines.start_pipeline(db_session, pipeline, {}, llm_client=fake)
    assert row.status == "failed"
    assert len(fake.requests) == expected
    assert len(json.loads(row.state_json)["attempts"]) == expected
    assert pipelines.advance_pipeline(db_session, row.id, pipeline, llm_client=fake).status == "failed"
    with pytest.raises(ValueError, match="greater than or equal to 1"):
        pipelines.RetryPolicy(max_attempts=0)


def test_synchronous_service_unavailability_can_retry(db_session: Session):
    stage = pipelines.AgentStage(
        "work",
        lambda _: engine.RunSpec(initial_user_message="go"),
        lambda _: ToolGroup([make_complete_tool()]),
        retry=pipelines.RetryPolicy(max_attempts=2),
        start=lambda *_: pipelines.StageStart(state={"avoid": ["a"]}),
    )
    fake = FakeLlm(
        [
            llm.LlmInfrastructureError("service unavailable"),
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="done",
                        name="Complete",
                        arguments={"status": "done", "summary": "Recovered"},
                    )
                ]
            ),
        ]
    )
    row = pipelines.start_pipeline(db_session, pipelines.Pipeline("availability", [stage]), {}, llm_client=fake)
    assert row.status == "done"
    first, second = fake.requests
    assert first.run_id != second.run_id
    assert json.loads(db_session.get_one(AgentRun, second.run_id).state_json)["avoid"] == [
        "a"
    ]  # the retry is still that stage
    assert json.loads(row.state_json)["stage_attempts"]["0"] == [first.run_id, second.run_id]


def _agent(name: str, **kw: Any) -> pipelines.AgentStage:
    return pipelines.AgentStage(
        name=name,
        build_spec=lambda _d: engine.RunSpec(model="m", priority="high", initial_user_message="go"),
        build_tools=lambda _d: ToolGroup([make_complete_tool()]),
        **kw,
    )


def _complete(status: str, summary: str = "s") -> llm.LlmResponse:
    return llm.LlmResponse(
        tool_calls=[llm.LlmToolCall(id="c1", name="Complete", arguments={"status": status, "summary": summary})]
    )


def test_a_stage_that_skips_itself_stores_its_outcome_and_starts_no_run(db_session: Session):
    pipe = pipelines.Pipeline(
        name="skips",
        stages=[
            _agent("maybe", skip=lambda d: {"status": "skipped"} if d["go"] is False else None),
            pipelines.DeterministicStage(name="after", fn=lambda _s, d, _r: {"saw": d["maybe"]["status"]}),
        ],
    )
    fake = FakeLlm([])
    pr = pipelines.start_pipeline(db_session, pipe, {"go": False}, llm_client=fake)
    assert pr.status == "done"
    assert json.loads(pr.output_json or "{}")["saw"] == "skipped"
    assert fake.requests == []  # no run was started for the skipped stage
    skipped = pipeline_observation.read(json.loads(pr.state_json)).attempts
    assert [(a.stage, a.disposition, a.agent_run_ids) for a in skipped] == [
        ("maybe", "skipped", []),
        ("after", "completed", []),
    ]

    fake = FakeLlm([_complete("done", "ran")])
    pr = pipelines.start_pipeline(db_session, pipe, {"go": True}, llm_client=fake)
    assert json.loads(pr.output_json or "{}")["saw"] == "done"
    assert len(fake.requests) == 1


def test_a_tolerated_stage_that_ends_blocked_is_recorded_and_the_pipeline_goes_on(db_session: Session):
    pipe = pipelines.Pipeline(
        name="tolerates",
        stages=[
            _agent("extra", tolerate=True),
            pipelines.DeterministicStage(name="after", fn=lambda _s, d, _r: {"saw": d["extra"]}),
        ],
    )
    pr = pipelines.start_pipeline(db_session, pipe, {}, llm_client=FakeLlm([_complete("blocked", "unclear")]))
    assert pr.status == "done"
    saw = json.loads(pr.output_json or "{}")["saw"]
    assert (saw["status"], saw["tolerated"], saw["summary"]) == ("blocked", True, "unclear")

    # The same stage without `tolerate` stops the pipeline, as before.
    strict = pipelines.Pipeline(name="strict", stages=[_agent("extra")])
    assert (
        pipelines.start_pipeline(db_session, strict, {}, llm_client=FakeLlm([_complete("blocked")])).status == "blocked"
    )


def test_a_tolerated_stage_that_fails_on_the_model_service_stops_the_pipeline_and_can_be_carried_on(
    db_session: Session,
) -> None:
    # A reviewer lost to an outage is not a result to keep: posting without its part of the diff would lower recall without a word.
    pipe = pipelines.Pipeline(
        name="tolerates-results-not-outages",
        stages=[
            _agent("first", tolerate=True),
            _agent("second", tolerate=True),
            pipelines.DeterministicStage(name="after", fn=lambda _s, d, _r: {"saw": [d["first"], d["second"]]}),
        ],
    )
    failed = pipelines.start_pipeline(
        db_session,
        pipe,
        {},
        llm_client=FakeLlm([_complete("done", "one"), llm.LlmInfrastructureError("strata-models is not reachable")]),
    )
    assert failed.status == "failed"
    output = json.loads(failed.output_json or "{}")
    assert output["stage"] == "second"
    assert output["outcome"]["failure_kind"] == "infra_failure"  # what the dispatcher reads to ask the review again
    assert json.loads(failed.state_json)["data"]["first"]["status"] == "done"  # the finished sibling is kept

    # Carried on, the second reviewer continues from its conversation and the first is not run again.
    done = pipelines.reopen_failed(db_session, failed.id, pipe, llm_client=FakeLlm([_complete("done", "two")]))
    assert done.status == "done"
    saw = json.loads(done.output_json or "{}")["saw"]
    assert [x["summary"] for x in saw] == ["one", "two"]


def test_a_tolerated_stage_that_fails_for_another_reason_is_still_recorded(db_session: Session) -> None:
    pipe = pipelines.Pipeline(
        name="tolerates-other-failures",
        stages=[
            _agent("extra", tolerate=True),
            pipelines.DeterministicStage(name="after", fn=lambda _s, d, _r: {"saw": d["extra"]}),
        ],
    )
    pr = pipelines.start_pipeline(db_session, pipe, {}, llm_client=FakeLlm([_complete("failed", "gave up")]))
    assert pr.status == "done"
    assert json.loads(pr.output_json or "{}")["saw"]["tolerated"] is True


def _two_stage_pipeline(calls: dict[str, int], fail_export: list[bool]) -> pipelines.Pipeline:
    def export_stage(_s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
        calls["export"] += 1
        if fail_export and fail_export.pop(0):
            raise RuntimeError("GitHub answered 401")
        return {"posted": data["choose"]["summary"]}

    return pipelines.Pipeline(
        name="resume-test",
        stages=[
            pipelines.AgentStage(
                name="choose",
                build_spec=lambda d: engine.RunSpec(model="m", priority="high", initial_user_message="pick"),
                build_tools=lambda _d: ToolGroup([make_complete_tool()]),
            ),
            pipelines.DeterministicStage(name="export", fn=export_stage),
        ],
    )


def _done(summary: str) -> llm.LlmResponse:
    return llm.LlmResponse(
        tool_calls=[llm.LlmToolCall(id="c1", name="Complete", arguments={"status": "done", "summary": summary})]
    )


def test_a_failed_deterministic_stage_is_run_again_without_redoing_the_agent_stage(
    db_session: Session, tmp_path: Path
) -> None:
    calls = {"export": 0}
    pipe = _two_stage_pipeline(calls, [True])
    fake = FakeLlm([_done("cubic")])
    failed = pipelines.start_pipeline(db_session, pipe, {}, llm_client=fake, artifact_root=tmp_path)
    assert failed.status == "failed"
    assert json.loads(failed.output_json or "{}") == {"stage": "export", "error": "GitHub answered 401"}
    assert pipelines.resumable_failure(db_session, failed, pipe)

    done = pipelines.reopen_failed(
        db_session, failed.id, pipe, llm_client=FakeLlm(), artifact_root=tmp_path
    )  # no model answer is needed
    assert done.status == "done"
    assert json.loads(done.output_json or "{}")["posted"] == "cubic"
    assert calls["export"] == 2
    assert len(db_session.scalars(select(AgentRun)).all()) == 1  # the agent stage was not run again


def test_a_failed_agent_stage_continues_from_the_conversation_so_far(db_session: Session, tmp_path: Path) -> None:
    calls = {"export": 0}
    pipe = _two_stage_pipeline(calls, [])
    unreachable = llm.LlmInfrastructureError("strata-models is not reachable")
    first = FakeLlm([unreachable])
    failed = pipelines.start_pipeline(db_session, pipe, {}, llm_client=first, artifact_root=tmp_path)
    assert failed.status == "failed"
    assert calls["export"] == 0
    previous = db_session.scalars(select(AgentRun)).one()
    assert previous.status == "failed"

    second = FakeLlm([_done("after the outage")])
    done = pipelines.reopen_failed(db_session, failed.id, pipe, llm_client=second, artifact_root=tmp_path)
    assert done.status == "done"
    assert json.loads(done.output_json or "{}")["posted"] == "after the outage"
    runs = db_session.scalars(select(AgentRun).order_by(AgentRun.id)).all()
    assert [r.status for r in runs] == ["failed", "done"]
    attempts = pipeline_observation.read(json.loads(done.state_json)).attempts
    assert [(a.disposition, a.agent_run_ids) for a in attempts] == [
        ("failed", [runs[0].id]),
        ("completed", [runs[1].id]),
        ("completed", []),
    ]
    assert (
        second.requests[0].messages == first.requests[0].messages
    )  # the new run asked with the first run's conversation
    assert json.loads(runs[1].state_json)["continued_from"] == previous.id
    events = engine.list_events(db_session, runs[1].id)
    assert "run_continued" in [e.kind for e in events]
    assert json.loads(done.state_json)["resumes"] == 1


def test_a_pipeline_is_carried_on_only_so_many_times_and_only_when_it_failed(
    db_session: Session, tmp_path: Path
) -> None:
    calls = {"export": 0}
    pipe = _two_stage_pipeline(calls, [True, True, True, True, True])
    pr = pipelines.start_pipeline(db_session, pipe, {}, llm_client=FakeLlm([_done("x")]), artifact_root=tmp_path)
    for _ in range(pipelines.MAX_RESUMES):
        assert pr.status == "failed"
        pr = pipelines.reopen_failed(db_session, pr.id, pipe, llm_client=FakeLlm(), artifact_root=tmp_path)
    assert pr.status == "failed"
    assert not pipelines.resumable_failure(db_session, pr, pipe)  # carried on three times: the rest is a full retry's
    again = pipelines.reopen_failed(db_session, pr.id, pipe, llm_client=FakeLlm(), artifact_root=tmp_path)
    assert calls["export"] == 1 + pipelines.MAX_RESUMES  # refused: nothing ran
    assert again.status == "failed"
    ok = pipelines.start_pipeline(
        db_session, _two_stage_pipeline({"export": 0}, []), {}, llm_client=FakeLlm([_done("y")]), artifact_root=tmp_path
    )
    assert ok.status == "done"
    assert not pipelines.resumable_failure(db_session, ok, pipe)


def test_tolerated_agent_failure_retains_its_real_disposition_and_result(db_session: Session) -> None:
    pipe = pipelines.Pipeline("tolerated-observation", [_agent("review", tolerate=True)])
    done = pipelines.start_pipeline(db_session, pipe, {}, llm_client=FakeLlm([_complete("failed", "gave up")]))
    attempt = pipeline_observation.read(json.loads(done.state_json)).attempts[0]
    assert attempt.disposition == "tolerated"
    assert attempt.tolerated is True
    assert attempt.result is not None
    assert attempt.result.value["status"] == "failed"
    assert json.loads(done.output_json or "{}")["review"]["status"] == "failed"


def test_a_retried_stage_is_not_left_asked_for_a_summary(db_session: Session):
    stage = _agent(
        "work",
        retry=pipelines.RetryPolicy(max_attempts=2),
        start=lambda *_: pipelines.StageStart(
            messages=[{"role": "user", "content": engine.SUMMARY_REQUEST}],
            state={"summarising": {"tokens_before": 9}},
        ),
    )
    fake = FakeLlm([llm.LlmInfrastructureError("service unavailable"), _complete("done")])
    pipelines.start_pipeline(db_session, pipelines.Pipeline("summary", [stage]), {}, llm_client=fake)
    second = fake.requests[1]
    assert engine.SUMMARY_REQUEST not in [m.get("content") for m in second.messages]
    assert "summarising" not in json.loads(db_session.get_one(AgentRun, second.run_id).state_json)
