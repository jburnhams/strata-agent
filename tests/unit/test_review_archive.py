"""Keeping every review run, with its prompts and findings, in the database."""

import argparse
import datetime
import json
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from strataagent import pipeline_observation as observation
from strataagent.models import RdBlob, RdRun
from strataagent.reviewdata import archive, replay


def scratch(path: Path, *, system: str = "be careful", first: str = "<pull_request>x</pull_request>") -> Path:
    con = sqlite3.connect(path)
    con.executescript(
        "create table pipeline_runs(id integer primary key, input_json text, output_json text, state_json text);"
        "create table runs(id integer primary key, template_name text, stage_name text, status text, model text,"
        " resolved_model text, spec_json text, state_json text, turns int, tokens_in int, tokens_out int, cache_read int,"
        " cache_write int, cost_usd real, outcome_json text, created text, updated text, pipeline_run_id int);"
    )
    con.execute(
        "insert into pipeline_runs values (1, ?, ?, ?)",
        (
            json.dumps({"repo": "ada/app", "number": 7, "head_sha": "a" * 40}),
            json.dumps({"attempt": 1, "result": {"posted": 1}}),
            None,
        ),
    )
    spec = {"system_prompt": system, "initial_user_message": first, "budgets": {"turns": 40}}
    state = {"effective_system_prompt": system, "messages": [{"role": "user", "content": first}]}
    outcome = {"status": "done", "findings": [{"file": "a.py", "body": "bug"}]}
    con.execute(
        "insert into runs values (1, 'github.pr-review', 'review', 'done', 'small', 'muse', ?, ?, 5, 100, 20, 10, 0, 0.03,"
        " ?, '2026-12-09 07:03:38.635970', '2026-12-09 07:10:00', 1)",
        (json.dumps(spec), json.dumps(state), json.dumps(outcome)),
    )
    con.execute(  # a run that is not a review, and one that has not finished: neither is kept
        "insert into runs values (2, 'other', 'x', 'done', 'm', 'm', '{}', '{}', 0, 0, 0, 0, 0, 0, '{}', null, null, 1)"
    )
    con.execute(
        "insert into runs values (3, 'github.pr-review', 'review', 'running', 'm', 'm', '{}', '{}', 0, 0, 0, 0, 0, 0, '{}',"
        " null, null, 1)"
    )
    con.commit()
    con.close()
    return path


def test_archive_keeps_the_run_with_prompts_findings_and_cost_once(tmp_path: Path, db_session: Session) -> None:
    dbf = scratch(tmp_path / "s.db")
    n = archive.archive(db_session, archive.sqlite_source(dbf), kind="bench", name="base", code_ref="abc1234", every=1)
    assert n == 1
    run = db_session.scalars(select(RdRun)).one()
    assert (run.repo, run.number, run.head_sha, run.model, run.resolved_model) == (
        "ada/app",
        7,
        "a" * 40,
        "small",
        "muse",
    )
    assert run.stage_name == "github.pr-review:review"
    assert json.loads(run.outcome_json)["findings"][0]["body"] == "bug"
    assert json.loads(run.spec_json) == {"budgets": {"turns": 40}}  # the two long texts live in rd_blobs
    assert (run.turns, run.tokens_in, run.cost_usd, run.code_ref) == (5, 100, 0.03, "abc1234")
    assert run.created is not None
    blobs = {b.kind: b.text for b in db_session.scalars(select(RdBlob))}
    assert blobs["system_prompt"] == "be careful"
    assert blobs["user_message"].startswith("<pull_request>")
    assert json.loads(blobs["transcript"])[0]["role"] == "user"
    assert archive.archive(db_session, archive.sqlite_source(dbf), kind="bench", name="base") == 0  # repeatable
    assert json.loads(run.pipeline_json)["observation"] == {
        "version": 1,
        "complete": False,
        "active_attempt_id": None,
        "attempts": [],
    }


def test_archive_keeps_deterministic_and_agent_lifecycle_and_rejects_bad_versions(
    tmp_path: Path, db_session: Session
) -> None:
    attempts = [
        {
            "attempt_id": "ctx", "stage": "context", "stage_index": 0, "ordinal": 1, "kind": "deterministic",
            "cause": "initial", "disposition": "completed", "started_at": "2026-01-01T00:00:00Z",
            "finished_at": "2026-01-01T00:00:01Z", "agent_run_ids": [], "error": "", "tolerated": False,
        },
        {
            "attempt_id": "run", "stage": "review", "stage_index": 1, "ordinal": 1, "kind": "agent",
            "cause": "initial", "disposition": "interrupted", "started_at": "2026-01-01T00:00:02Z",
            "finished_at": "2026-01-01T00:00:03Z", "agent_run_ids": [1], "error": "stopped", "tolerated": False,
        },
    ]  # fmt: skip
    good = scratch(tmp_path / "good.db")
    with sqlite3.connect(good) as con:
        con.execute(
            "update pipeline_runs set state_json = ?",
            (
                json.dumps(
                    {observation.OBSERVATION_KEY: {"version": 1, "active_attempt_id": None, "attempts": attempts}}
                ),
            ),
        )
    archive.archive(db_session, archive.sqlite_source(good), kind="live", name="observed")
    stored = json.loads(db_session.scalars(select(RdRun)).one().pipeline_json)["observation"]
    assert stored["complete"] is True
    assert [(a["stage"], a["disposition"], a["agent_run_ids"]) for a in stored["attempts"]] == [
        ("context", "completed", []),
        ("review", "interrupted", [1]),
    ]

    bad = scratch(tmp_path / "bad.db")
    with sqlite3.connect(bad) as con:
        con.execute(
            "update pipeline_runs set state_json = ?",
            (json.dumps({observation.OBSERVATION_KEY: {"version": 999, "attempts": []}}),),
        )
    with pytest.raises(ValueError, match="999"):
        archive.archive(db_session, archive.sqlite_source(bad), kind="live", name="bad")


def test_archived_run_retains_resolved_model_and_rejects_a_non_object_pipeline_state(db_session: Session) -> None:
    # Raw SQLite rows are how a replay's terminal states arrive; do not infer their model from a requested LLM alias.
    now = datetime.datetime.now(datetime.UTC)
    record = {
        "run_id": 1, "template_name": "github.review", "stage_name": "review", "status": "done",
        "model": "small>free", "resolved_model": "served-model", "spec_json": "{}", "state_json": "{}",
        "turns": 1, "tokens_in": 2, "tokens_out": 3, "cache_read": 4, "cache_write": 5, "cost_usd": 0.01,
        "outcome_json": "{}", "created": now, "updated": None, "pipeline_run_id": None,
        "input_json": "[]", "output_json": "{}", "pipeline_state_json": None,
    }  # fmt: skip
    blobs = archive.Blobs(db_session)
    row = archive.run_row(record, blobs, kind="replay", name="normal", prefix="p", code_ref="", note="")
    assert (row.model, row.resolved_model, row.number, row.updated) == ("small>free", "served-model", 0, None)
    record["pipeline_state_json"] = "[]"
    with pytest.raises(ValueError, match="must be a JSON object"):
        archive.run_row(record, blobs, kind="replay", name="normal", prefix="p", code_ref="", note="")


def test_session_source_reads_real_rows_and_malformed_json_is_explicitly_empty(db_session: Session) -> None:
    fetch = archive.session_source(db_session)
    assert list(fetch("select 1 as value")) == [{"value": 1}]
    assert archive._json("not JSON") == {}
    assert archive._json(None) == {}


def test_blobs_are_shared_between_runs_with_the_same_prompt(tmp_path: Path, db_session: Session) -> None:
    archive.archive(db_session, archive.sqlite_source(scratch(tmp_path / "a.db")), kind="bench", name="a")
    archive.archive(db_session, archive.sqlite_source(scratch(tmp_path / "b.db")), kind="bench", name="b")
    assert db_session.scalar(select(func.count()).select_from(RdRun)) == 2
    assert db_session.scalar(select(func.count()).select_from(RdBlob)) == 3  # one prompt, one message, one conversation
    assert len({r.system_sha for r in db_session.scalars(select(RdRun))}) == 1


def test_a_replay_keeps_its_scratch_database_and_store_results_archives_it(tmp_path: Path, db_session: Session) -> None:
    out = tmp_path / "out"
    path = replay.result_path(out, "normal", "ada/app", 7, 0)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "arm": {"name": "normal"},
                "repo": "ada/app",
                "number": 7,
                "repeat": 0,
                "status": "done",
                "findings": [],
                "usage": {},
            }
        )
    )
    replay.keep_database(scratch(tmp_path / "live.db"), path.with_suffix(".db"))
    replay.keep_database(tmp_path / "missing.db", tmp_path / "never.db")  # nothing to keep: nothing made
    assert not (tmp_path / "never.db").exists()
    replay.store_results(db_session, out)
    run = db_session.scalars(select(RdRun)).one()
    assert (run.kind, run.run_name, run.repo) == ("replay", "normal", "ada/app")
    replay.store_results(db_session, out)
    assert db_session.scalar(select(func.count()).select_from(RdRun)) == 1


def test_archive_command_reads_scratch_folders_and_the_live_database(
    tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from strataagent.reviewdata import cli

    class Same:
        def __enter__(self) -> Session:
            return db_session

        def __exit__(self, *a: object) -> None:
            return None

    monkeypatch.setattr(cli.db, "session", lambda: Same())
    home = tmp_path / "runs" / "base-x" / ".home" / "3"
    home.mkdir(parents=True)
    scratch(home / "strata-agent.db")
    (tmp_path / "runs" / "not-a-run").mkdir()
    args = argparse.Namespace(live=True, scratch=[str(tmp_path / "runs")], code_ref="c0ffee1", note="n")
    assert cli.cmd_archive(args) == 0
    text = capsys.readouterr().out
    assert "base-x: 1 run(s) added" in text
    run = db_session.scalars(select(RdRun).where(RdRun.kind == "bench")).one()
    assert (run.run_name, run.code_ref, run.note) == ("base-x", "c0ffee1", "n")
    assert cli.cmd_archive(args) == 0
    assert "0 run(s) added in all" in capsys.readouterr().out
