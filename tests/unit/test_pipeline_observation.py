"""Versioned pipeline observation, including explicit legacy and malformed history."""

import copy
import datetime
import hashlib
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from strataagent import db, engine, store
from strataagent import pipeline_observation as observation
from strataagent.models import PipelineRun


def pipeline(s: Session) -> tuple[PipelineRun, dict[str, Any]]:
    now = datetime.datetime.now(datetime.UTC)
    row = PipelineRun(
        pipeline_name="observed", status="running", current_stage=0, input_json="{}", state_json='{"data": {}}',
        output_json=None, created=now, updated=now,
    )  # fmt: skip
    s.add(row)
    s.commit()
    return row, {"data": {}}


def test_attempt_is_durable_bounded_and_never_reuses_its_identity(db_session: Session) -> None:
    row, state = pipeline(db_session)
    started = observation.start(row, state, stage="context", index=0, kind="deterministic", cause="initial")
    assert observation.require_active(state, "context", 0, "deterministic").attempt_id == started.attempt_id
    observation.finish(
        row, state, stage="context", index=0, kind="deterministic", disposition="completed",
        pointer="pipeline_runs.state_json#/data/context", outcome={"ok": True},
    )  # fmt: skip
    saved = json.loads(row.state_json)
    archived = observation.to_archive(saved).model_dump(mode="json")
    assert archived["complete"] is True
    assert archived["active_attempt_id"] is None
    assert archived["attempts"][0]["result"]["value"] == {"ok": True}
    assert archived["attempts"][0]["result"]["sha256"] == hashlib.sha256(b'{"ok":true}').hexdigest()

    observation.start(row, state, stage="context", index=0, kind="deterministic", cause="retry")
    observation.finish(
        row, state, stage="context", index=0, kind="deterministic", disposition="failed",
        pointer="pipeline_runs.output_json", outcome={"blob": "x" * 9000}, error="no",
    )  # fmt: skip
    attempts = observation.read(state).attempts
    assert [a.ordinal for a in attempts] == [1, 2]
    assert len({a.attempt_id for a in attempts}) == 2
    assert attempts[1].cause == "retry"
    assert len(attempts[1].result.sha256) == 64 if attempts[1].result else False
    assert attempts[1].result.truncated is True if attempts[1].result else False
    assert attempts[1].result.value is None if attempts[1].result else False


def test_legacy_and_bad_history_are_not_relabelled_complete(db_session: Session) -> None:
    assert observation.to_archive({}).model_dump(mode="json") == {
        "version": observation.OBSERVATION_VERSION,
        "complete": False,
        "active_attempt_id": None,
        "attempts": [],
    }
    row, state = pipeline(db_session)
    run = engine.create_run(
        db_session, engine.RunSpec(initial_user_message="resume"), pipeline_run_id=row.id, stage_name="old"
    )
    observation.attach_run(row, state, run)
    archived = observation.to_archive(state).model_dump(mode="json")
    assert archived["complete"] is False
    assert archived["attempts"][0]["cause"] == "legacy_resume"
    assert archived["attempts"][0]["agent_run_ids"] == [run.id]
    inspected = store.get_run(db_session, run.id)
    assert inspected.observation is not None
    assert inspected.observation.complete is False
    assert inspected.observation.model_dump(mode="json") == archived

    with pytest.raises(ValueError, match="expected 1"):
        observation.read({observation.OBSERVATION_KEY: {"version": 99, "attempts": []}})
    with pytest.raises(ValueError, match="active attempt"):
        observation.read(
            {
                observation.OBSERVATION_KEY: {
                    "version": 1,
                    "active_attempt_id": None,
                    "attempts": [archived["attempts"][0]],
                }
            }
        )
    with pytest.raises(ValueError, match="not deterministic"):
        observation.finish(
            row, state, stage="another", index=0, kind="deterministic", disposition="completed", pointer="nowhere"
        )
    with pytest.raises(ValueError, match="No active attempt"):
        observation.finish(
            row, {}, stage="old", index=0, kind="deterministic", disposition="completed", pointer="nowhere"
        )


def test_duplicate_and_out_of_order_attempts_are_rejected(db_session: Session) -> None:
    row, state = pipeline(db_session)
    observation.start(row, state, stage="post", index=0, kind="deterministic", cause="initial")
    raw = copy.deepcopy(json.loads(row.state_json))
    raw[observation.OBSERVATION_KEY]["attempts"].append(raw[observation.OBSERVATION_KEY]["attempts"][0])
    with pytest.raises(ValueError, match="Duplicate pipeline attempt ID"):
        observation.read(raw)

    observation.finish(
        row, state, stage="post", index=0, kind="deterministic", disposition="failed", pointer="output", error="stop"
    )
    observation.start(row, state, stage="post", index=0, kind="deterministic", cause="retry")
    raw = copy.deepcopy(json.loads(row.state_json))
    raw[observation.OBSERVATION_KEY]["attempts"][0]["ordinal"] = 2
    with pytest.raises(ValueError, match="expected 1"):
        observation.read(raw)

    missing = json.loads(row.state_json)
    missing[observation.OBSERVATION_KEY]["active_attempt_id"] = None
    with pytest.raises(ValueError, match="active attempt"):
        observation.read(missing)


def test_missing_and_mistyped_attempt_identity_is_rejected(db_session: Session) -> None:
    row, state = pipeline(db_session)
    observation.start(row, state, stage="post", index=0, kind="deterministic", cause="initial")
    observation.finish(
        row, state, stage="post", index=0, kind="deterministic", disposition="completed", pointer="output"
    )
    for field, value in [("stage", None), ("stage_index", "0"), ("ordinal", "1"), ("started_at", "yesterday")]:
        raw = copy.deepcopy(json.loads(row.state_json))
        if value is None:
            del raw[observation.OBSERVATION_KEY]["attempts"][0][field]
        else:
            raw[observation.OBSERVATION_KEY]["attempts"][0][field] = value
        with pytest.raises(ValueError, match="validation error for Observation"):
            observation.read(raw)


def test_inspection_refuses_an_unsupported_persisted_version(db_session: Session) -> None:
    row, state = pipeline(db_session)
    run = engine.create_run(
        db_session, engine.RunSpec(initial_user_message="old"), pipeline_run_id=row.id, stage_name="old"
    )
    state[observation.OBSERVATION_KEY] = {"version": 99, "complete": True, "attempts": []}
    row.state_json = json.dumps(state)
    db_session.commit()
    with pytest.raises(ValueError, match="Unsupported pipeline observation version 99"):
        store.get_run(db_session, run.id)


def test_http_inspection_exposes_legacy_observation(db_env: str, client: TestClient) -> None:
    assert db_env  # the client and this session deliberately share the same migrated database
    with db.session() as s:
        row, _state = pipeline(s)
        run = engine.create_run(s, engine.RunSpec(initial_user_message="old"), pipeline_run_id=row.id, stage_name="old")
        run_id = run.id
    response = client.get(f"/api/runs/{run_id}")
    assert response.status_code == 200
    assert response.json()["observation"] == {
        "version": observation.OBSERVATION_VERSION,
        "complete": False,
        "active_attempt_id": None,
        "attempts": [],
    }


def test_incoherent_attempt_times_and_run_links_are_rejected(db_session: Session) -> None:
    row, state = pipeline(db_session)
    observation.start(row, state, stage="post", index=0, kind="deterministic", cause="initial")
    observation.finish(
        row, state, stage="post", index=0, kind="deterministic", disposition="completed", pointer="output"
    )
    saved = copy.deepcopy(json.loads(row.state_json))

    with pytest.raises(ValueError, match="Unsupported pre-capture active attempt"):
        observation.read({"pipeline_active_attempt": "invented"})

    ordered = copy.deepcopy(saved)
    second = copy.deepcopy(ordered[observation.OBSERVATION_KEY]["attempts"][0])
    second["attempt_id"], second["ordinal"], second["started_at"] = "next", 2, "2000-01-01T00:00:00Z"
    ordered[observation.OBSERVATION_KEY]["attempts"].append(second)
    with pytest.raises(ValueError, match="not in start-time order"):
        observation.read(ordered)

    duplicate_agent = copy.deepcopy(saved)
    duplicate_agent[observation.OBSERVATION_KEY]["attempts"][0].update(kind="agent", agent_run_ids=[7, 7])
    with pytest.raises(ValueError, match="Duplicate agent-run link"):
        observation.read(duplicate_agent)

    deterministic_agent = copy.deepcopy(saved)
    deterministic_agent[observation.OBSERVATION_KEY]["attempts"][0]["agent_run_ids"] = [7]
    with pytest.raises(ValueError, match="deterministic stage cannot have agent-run links"):
        observation.read(deterministic_agent)

    running = copy.deepcopy(saved)
    attempt = running[observation.OBSERVATION_KEY]["attempts"][0]
    running[observation.OBSERVATION_KEY]["active_attempt_id"] = attempt["attempt_id"]
    attempt["disposition"] = "running"
    with pytest.raises(ValueError, match="running attempt cannot have a finish time"):
        observation.read(running)

    unfinished = copy.deepcopy(saved)
    unfinished[observation.OBSERVATION_KEY]["attempts"][0]["finished_at"] = None
    with pytest.raises(ValueError, match="no valid finish time"):
        observation.read(unfinished)


def test_invalid_observation_transitions_fail_before_history_is_invented(db_session: Session) -> None:
    row, state = pipeline(db_session)
    observation.start(row, state, stage="post", index=0, kind="deterministic", cause="initial")
    with pytest.raises(ValueError, match="another attempt is active"):
        observation.start(row, state, stage="post", index=0, kind="deterministic", cause="retry")
    with pytest.raises(ValueError, match="non-empty stage name"):
        observation.start(row, {"data": {}}, stage="", index=0, kind="deterministic", cause="initial")
    with pytest.raises(ValueError, match="cannot finish as running"):
        observation.finish(
            row, state, stage="post", index=0, kind="deterministic", disposition="running", pointer="output"
        )

    run = engine.create_run(
        db_session, engine.RunSpec(initial_user_message="old"), pipeline_run_id=row.id, stage_name="old"
    )
    run.stage_name = None
    with pytest.raises(ValueError, match="must name its stage"):
        observation.attach_run(row, {"data": {}}, run)
    run.stage_name, run.pipeline_run_id = "old", row.id + 1
    with pytest.raises(ValueError, match="belong to this pipeline"):
        observation.attach_run(row, {"data": {}}, run)
    run.pipeline_run_id = row.id
    captured_gap = {observation.OBSERVATION_KEY: observation.read({}).model_dump(mode="json")}
    with pytest.raises(ValueError, match="Missing active attempt"):
        observation.attach_run(row, captured_gap, run)


def test_picture_retention_reads_run_inputs_and_accepted_drawings(db_session: Session) -> None:
    from strataagent.models import Artifact, RunEvent

    refs = [f"{i:064x}" for i in range(1, 12)]
    for index, sha in enumerate(refs):
        db_session.add(
            Artifact(
                sha256=sha,
                kind="diagram_svg" if index >= 3 else "picture",
                media_type="image/png",
                size_bytes=1,
                rel_path=f"{index}.png",
                produced_by_run_id=None,
                meta_json="{}",
                created=datetime.datetime.now(datetime.UTC),
            )
        )
    db_session.commit()
    with pytest.raises(KeyError, match="no run 999"):
        store.run_pictures(db_session, 999)
    for name, given, labels in [
        ("redraw.judge", refs[:3], ["Original", "Drawing A", "Drawing B"]),
        ("diagram.judge", refs[:2], ["Drawing A", "Drawing B"]),
        ("redraw", refs[:1], ["Original"]),
        ("redraw", refs[:2], ["Given 1", "Given 2"]),
    ]:
        run = engine.create_run(db_session, engine.RunSpec(initial_image_refs=given))
        run.template_name = name
        assert [x.label for x in store.run_pictures(db_session, run.id)] == labels
    run = engine.create_run(db_session, engine.RunSpec())
    for seq, sha in enumerate(refs[3:6]):
        art = db_session.get_one(Artifact, sha)
        art.produced_by_run_id = run.id
        db_session.add(
            RunEvent(
                run_id=run.id,
                seq=seq,
                kind="tool_result",
                payload_json=json.dumps({"name": "judge", "artifacts": [sha]}),
                created=datetime.datetime.now(datetime.UTC),
            )
        )
    db_session.commit()
    assert store.accepted_drawings(db_session, run.id) == refs[3:6]
    assert [(x.label, x.sha256) for x in store.run_pictures(db_session, run.id)] == [
        ("Final drawing", refs[5]),
        ("Accepted drawing 1", refs[3]),
        ("Accepted drawing 2", refs[4]),
    ]
    ref = db_session.get_one(Artifact, refs[6])
    ref.produced_by_run_id = run.id
    db_session.commit()
    assert store.accepted_drawings(db_session, run.id) == refs[3:6]


def test_a_legacy_pipeline_resumed_past_stage_zero_stays_incomplete(db_session: Session) -> None:
    row, state = pipeline(db_session)
    observation.start(row, state, stage="post", index=2, kind="deterministic", cause="initial")
    observation.finish(
        row, state, stage="post", index=2, kind="deterministic", disposition="completed",
        pointer="pipeline_runs.state_json#/data/post", outcome={},
    )  # fmt: skip
    assert observation.to_archive(json.loads(row.state_json)).complete is False


def test_an_oversized_state_reference_is_marked_mutable_with_its_digest() -> None:
    big = {"payload": "x" * (observation.SNAPSHOT_BYTES + 10)}
    ref = observation._reference("pipeline_runs.state_json#/data", big)  # pyright: ignore[reportPrivateUsage]
    assert ref.truncated is True
    assert ref.mutable is True
    assert ref.value is None
    durable = observation._reference("agent_runs[1].outcome_json", big)  # pyright: ignore[reportPrivateUsage]
    assert durable.mutable is False
