"""Domain-finalization failures must be recoverable without duplicating results or resetting human approval."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import strataagent.authoring.kinds  # noqa: F401 - registers the production kinds for a standalone test-module run
from strataagent import gates, llm, worker
from strataagent.authoring import runner
from strataagent.authoring.kind import KINDS, register
from strataagent.models import AuthoringCandidate, AuthoringRun, VectorCandidate
from strataagent.vectorise import agent_harness, sweep

HARNESS_CRITERION = "Current scene is valid pure-vector SVG and best feasible reconstruction is retained."


def _complete(call_id: str) -> llm.LlmResponse:
    return llm.LlmResponse(
        tool_calls=[
            llm.LlmToolCall(
                id=call_id,
                name="Complete",
                arguments={
                    "status": "done",
                    "summary": "done",
                    "criteria": [{"criterion": HARNESS_CRITERION, "status": "met", "evidence": "verified"}],
                },
            )
        ]
    )


class Author:
    """External model double only; vector fitting, rendering, persistence and approval use their real implementations."""

    def __init__(self, responses: list[llm.LlmResponse]) -> None:
        self.responses = list(responses)
        self.requests: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.requests.append(req)
        return self.responses.pop(0)

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise AssertionError("This regression is synchronous.")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return None


def _call(i: int, name: str, **arguments: Any) -> llm.LlmToolCall:
    return llm.LlmToolCall(id=str(i), name=name, arguments=arguments)


@pytest.mark.parametrize("failure_stage", ["before", "after"])
def test_a_domain_finalizer_failure_is_recoverable_without_duplicate_results(
    db_session: Session,
    tmp_path: Path,
    failure_stage: str,
):
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    item = next(i for i in items if i.name == "circle_and_arc")
    row = db_session.get_one(agent_harness.VectorItem, item.id)
    baseline = agent_harness._init_session(db_session, row, policy="clean", root=tmp_path)
    candidate_id = agent_harness._cand_id("r_001", 0, baseline.proposals["r_001"][0])
    actual = KINDS["vectorise_scene"].record_result
    assert actual is not None
    calls: list[str] = []
    run_ids: list[int] = []

    def fail_once(s: Session, sess: Any, run: Any, root: Path | None) -> None:
        """Inject one fault on the public Kind.record_result boundary, not a replacement for the vector implementation."""
        calls.append(failure_stage)
        run_ids.append(run.id)
        if len(calls) == 1:
            if failure_stage == "before":
                raise RuntimeError("injected failure before vector recording")
            actual(s, sess, run, root)
            # Emulate a helper committing its independently persisted evidence before terminal bookkeeping fails.
            s.commit()
            raise RuntimeError("injected failure after vector and approval recording")
        actual(s, sess, run, root)

    kind = register(
        replace(
            KINDS["vectorise_scene"],
            name=f"test_vector_finalize_{failure_stage}",
            record_result=fail_once,
        )
    )
    client = Author(
        [
            llm.LlmResponse(
                tool_calls=[
                    _call(
                        1,
                        "apply_candidate",
                        region_id="r_001",
                        candidate_id=candidate_id,
                        expected_version=1,
                    )
                ]
            ),
            llm.LlmResponse(tool_calls=[_call(2, "inspect_scene")]),
            _complete("end"),
        ]
    )
    pipeline = gates.start_review(db_session, item.id)
    with pytest.raises(RuntimeError, match="injected failure"):
        runner.run_authoring(
            db_session,
            kind,
            {"item_id": item.id, "arm": "arm_h_opus_harness", "policy": "clean"},
            models={"author": "model-stub"},
            llm_client=client,
            code_mode="off",
            root=tmp_path,
            max_turns=3,
            initial_image_refs=[baseline.source_sha256],
            pipeline_run_id=pipeline.id,
            stage_name="produce_candidate",
        )

    # Check from a new database session that the pending marker, and any completed domain evidence, really committed.
    with Session(db_session.get_bind()) as restarted:
        saved = restarted.scalars(select(AuthoringRun).where(AuthoringRun.run_id == run_ids[0])).one()
        assert saved.status == runner.FINALIZING_STATUS
        recorded_vectors = restarted.scalars(
            select(VectorCandidate).where(VectorCandidate.backend == "arm_h_opus_harness")
        ).all()
        assert len(recorded_vectors) == (1 if failure_stage == "after" else 0)
        approval_records = gates.list_for_item(restarted, item.id)
        assert len(approval_records) == (1 if failure_stage == "after" else 0)
        if failure_stage == "after":
            assert approval_records[0].run_id == run_ids[0]
        first_run_id = run_ids[0]
        assert worker.step_one(restarted, first_run_id, artifact_root=tmp_path).status == "done"
        saved = restarted.scalars(select(AuthoringRun).where(AuthoringRun.run_id == first_run_id)).one()
        assert saved.status == "done"

        recorded_vectors = restarted.scalars(
            select(VectorCandidate).where(VectorCandidate.backend == "arm_h_opus_harness")
        ).all()
        assert len(recorded_vectors) == 1
        approval_records = gates.list_for_item(restarted, item.id)
        assert len(approval_records) == 1
        assert approval_records[0].run_id == first_run_id
        assert approval_records[0].candidate_id == recorded_vectors[0].id
        assert approval_records[0].bound_digest == recorded_vectors[0].svg_sha256
        # Recovery does not duplicate the first/parent/fitted candidate chain or ask the external model again.
        lineage = restarted.scalars(
            select(AuthoringCandidate).where(AuthoringCandidate.authoring_run_id == saved.id)
        ).all()
        assert sorted(c.version for c in lineage) == [1, 2]

    assert len(calls) == 2
    assert run_ids == [run_ids[0], run_ids[0]]
    assert len(client.requests) == 3
