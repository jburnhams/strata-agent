"""Approval and pipeline state share a transaction on the migrated database."""

import datetime as dt
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from strataagent import engine, gates
from strataagent.models import Gate, PipelineRun, VectorCandidate
from strataagent.vectorise import sweep


@pytest.fixture
def db_session(db_url: str) -> Iterator[Session]:
    # Each competing session needs its own connection, including on SQLite.
    bind = create_engine(db_url)
    try:
        with Session(bind) as session:
            yield session
    finally:
        bind.dispose()


@pytest.fixture
def open_gate(db_session: Session, tmp_path: Path) -> gates.GateRecord:
    item = sweep.seed_starter_corpus(db_session, root=tmp_path)[0]
    detail = sweep.run_baseline_sweep(db_session, item.id, backends=["vtracer"], root=tmp_path)
    candidate = db_session.get_one(VectorCandidate, detail.candidates[0].id)
    pipeline = gates.start_review(db_session, item.id)
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="Vectorise"), pipeline_run_id=pipeline.id)
    gates.open_review(db_session, pipeline, run.id, candidate)
    db_session.commit()
    return gates.list_for_item(db_session, item.id)[0]


def test_conflicting_replies_have_one_winner(db_session: Session, open_gate: gates.GateRecord):
    bind = db_session.get_bind()
    db_session.rollback()

    def submit(decision: gates.Decision) -> gates.GateRecord | None:
        with Session(bind) as session:
            try:
                return gates.reply(
                    session, open_gate.id, gates.GateReply(decision=decision, bound_digest=open_gate.bound_digest)
                )
            except ValueError:
                return None

    with ThreadPoolExecutor(2) as pool:
        approved, rejected = pool.map(submit, ("approve", "reject"))
    assert (approved is None) != (rejected is None)
    winner = approved or rejected
    assert winner is not None
    assert winner.decision is not None
    assert winner.replied_by == "owner"
    assert submit(winner.decision) == winner
    pipeline = db_session.get_one(PipelineRun, open_gate.pipeline_run_id, populate_existing=True)
    if approved:
        assert pipeline.status == "done"
        assert pipeline.current_stage == 2
        assert json.loads(pipeline.output_json or "{}")["svg_sha256"] == open_gate.bound_digest
    else:
        assert pipeline.status == "blocked"
        assert pipeline.current_stage == 0
        assert json.loads(pipeline.output_json or "{}")["reason"] == "approval_rejected"


@pytest.mark.parametrize("expiry", [True, False])
def test_stale_upload_cannot_advance_pipeline(db_session: Session, open_gate: gates.GateRecord, expiry: bool):
    row = db_session.get_one(Gate, open_gate.id)
    wrong = gates.GateReply(decision="approve", bound_digest="0" * 64)
    with pytest.raises(ValueError, match="no longer open"):
        gates.reply(db_session, row.id, wrong)
    assert row.state == "open"
    if expiry:
        row.expires = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
    else:
        gates.supersede(db_session, [row.candidate_id])
    db_session.commit()
    with pytest.raises(ValueError, match="no longer open"):
        gates.reply(db_session, row.id, gates.GateReply(decision="approve", bound_digest=open_gate.bound_digest))
    assert row.state == ("expired" if expiry else "superseded")
    pipeline = db_session.get_one(PipelineRun, row.pipeline_run_id)
    assert pipeline.status == "blocked"
    assert pipeline.current_stage == 0
