"""Exporting a failed review and carrying it on in a scratch database (`reviewdata/resume.py`)."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import engine, settings
from strataagent.models import AgentRun, PipelineRun, PrReview
from strataagent.reviewdata import resume


def _failed_review(s: Session, error: str = "empty response (finish length)", head: str = "a") -> int:
    import datetime

    now = datetime.datetime.now(datetime.UTC)
    pr = PipelineRun(
        pipeline_name="github.pr-review",
        status="failed",
        current_stage=0,
        input_json="{}",
        state_json="{}",
        output_json=None,
        created=now,
        updated=now,
    )
    s.add(pr)
    s.flush()
    spec = engine.RunSpec(template_name="github.pr-review", model="small", max_tokens=16384)
    run = engine.create_run(s, spec, pipeline_run_id=pr.id, stage_name="review", commit=False)
    run.status = "failed"
    run.outcome_json = json.dumps({"error": error})
    s.add(
        PrReview(
            repo="o/r", number=3, head_sha=head * 40, status="failed", created=now, updated=now, pipeline_run_id=pr.id
        )
    )
    s.commit()
    return run.id


def test_failed_runs_keeps_only_empty_response_failures(db_session: Session) -> None:
    keep = _failed_review(db_session)
    _failed_review(db_session, "budget_exhausted", "b")
    assert [r.id for r in resume.failed_runs(db_session)] == [keep]


def test_export_then_import_carries_the_arms_compaction_and_cap(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings.SETTINGS, "home", lambda: str(tmp_path))
    run_id = _failed_review(db_session)
    dump = json.loads(json.dumps(resume.export_run(db_session, run_id)))
    assert (dump["repo"], dump["number"], dump["head"]) == ("o/r", 3, "a" * 40)
    review_id = resume.import_dump(db_session, dump, compaction=(80_000, 4), max_tokens=65_536)
    assert db_session.get_one(PrReview, review_id).status == "failed"
    spec: dict[str, Any] = json.loads(db_session.get_one(AgentRun, run_id).spec_json)
    assert spec["compaction"]["trigger_chars"] == 80_000
    assert spec["compaction"]["keep_turns"] == 4
    assert spec["max_tokens"] == 65_536
    # a second import (a resume killed and tried again) starts from the export again instead of failing on a duplicate key
    resume.import_dump(db_session, dump, compaction=None)
    assert json.loads(db_session.get_one(AgentRun, run_id).spec_json)["compaction"] is None
    assert len(list(db_session.scalars(select(PipelineRun)))) == 1


def test_export_refuses_a_run_without_a_review_row(db_session: Session) -> None:
    run_id = _failed_review(db_session)
    db_session.query(PrReview).delete()
    db_session.commit()
    with pytest.raises(ValueError, match="no review row"):
        resume.export_run(db_session, run_id)
