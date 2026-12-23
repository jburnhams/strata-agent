"""Follow-up and large reviews the poller leaves until someone asks (`rt.auto_followup`, `rt.auto_large`)."""

import datetime
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import settings
from strataagent.models import AgentRun
from strataagent.review import dispatcher, pipeline
from strataagent.review.runtime import make_runtime
from tests.unit.test_engine import FakeLlm
from tests.unit.test_review_followup import APP_ROUND2, _push_commit, _route_graphql, _status_bodies
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import FINDING, REPO, pr_json, read_then_complete, runtime, script_pr


def _later() -> str:
    return (datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _script(server: ScriptedServer, remote: Remote, *, ask: bool = False, **over: Any) -> None:
    server.routes.clear()
    listed = pr_json(remote, 7, updated_at=_later(), **over)
    server.route("GET", f"/repos/{REPO}/pulls", [listed])
    server.route("GET", f"/repos/{REPO}/pulls/7", listed)  # the first route wins over script_pr's
    if ask:
        comment = {"id": 980, "user": {"login": "octo", "type": "User"}, "body": "@bot review"}
        server.route("GET", f"/repos/{REPO}/issues/7/comments", [{**comment, "created_at": "2026-12-09T12:00:00Z"}])
    script_pr(server, remote, 7)
    _route_graphql(server, [])


def test_a_follow_up_waits_for_a_comment(http_server: ScriptedServer, tmp_path: Path, db_session: Session) -> None:
    remote = make_remote(tmp_path)
    _script(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    rt = runtime(
        http_server,
        remote,
        tmp_path,
        post_reviews=True,
        auto_followup=False,
        requested_model="free",
        effort_free="medium",
        effort_paid="low",
    )
    first = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm(read_then_complete([FINDING])))
    assert [r.status for r in first] == ["done"]  # a small first review still runs by itself

    remote2 = replace(remote, head=_push_commit(remote, APP_ROUND2))
    _script(http_server, remote2)
    assert dispatcher.enqueue_pass(db_session, rt, [REPO]) == [(REPO, 7, "queued to skip")]
    rows = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm())
    assert [r.status for r in rows] == ["skipped"]
    assert "follow-up reviews run on request only, and one is not needed" in rows[0].detail
    assert "<!-- strata-agent-review-waiting -->" in _status_bodies(http_server)[-1]

    # The comment arrives in the same pass as anything else the queue does with the PR.
    _script(http_server, remote2, ask=True)
    dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm(read_then_complete([])), check_mentions=True)
    row = dispatcher.find(db_session, REPO, 7, remote2.head)
    assert row is not None
    assert row.status == "done"
    models = db_session.scalars(select(AgentRun.model).order_by(AgentRun.id)).all()
    specs = [json.loads(x) for x in db_session.scalars(select(AgentRun.spec_json).order_by(AgentRun.id))]
    assert [spec["reasoning_effort"] for spec in specs] == ["low", "medium"]
    assert models == ["test-model", "free"]  # the first review as configured, the one asked for on the free group


def test_a_large_pr_waits_to_be_asked(http_server: ScriptedServer, tmp_path: Path, db_session: Session) -> None:
    remote = make_remote(tmp_path)
    big = {"additions": 2000, "deletions": 500, "changed_files": 50}
    _script(http_server, remote, **big)
    rt = runtime(http_server, remote, tmp_path, auto_large=False, requested_model="free", context_cope="compact+switch")
    rows = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm())
    assert [r.status for r in rows] == ["skipped"]
    assert "large pull requests are reviewed on request only" in rows[0].detail

    asked = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])))
    assert asked is not None
    assert asked.status == "done"
    run = db_session.scalars(select(AgentRun).order_by(AgentRun.id.desc())).first()
    assert run is not None
    assert run.model == "free"
    assert pipeline.cope_for(rt, {"requested_model": "free"}) == "compact"  # never up to a paid model


def test_a_requested_review_stays_requested_when_taken_again(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    _script(http_server, remote, additions=2000, deletions=500, changed_files=50)
    rt = runtime(http_server, remote, tmp_path, auto_large=False)
    asked = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])))
    assert asked is not None
    # A pass that died: the detail says nothing, so the request is read from the review's pipeline input.
    asked.status, asked.detail = "running", ""
    asked.updated -= dispatcher.INTERRUPTED_AFTER + datetime.timedelta(minutes=1)
    db_session.commit()
    again = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm(read_then_complete([])))
    assert [r.status for r in again] == ["done"]


def test_the_requested_model_comes_from_its_setting_unless_a_model_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    assert make_runtime(post=False).requested_model == "free"
    assert make_runtime(post=False, model="small").requested_model == ""
    monkeypatch.setenv("STRATA_AGENT_REVIEW_REQUESTED_MODEL", " free-medium ")
    assert make_runtime(post=False).requested_model == "free-medium"
    with pytest.raises(ValueError, match="one model or group"):
        settings.SETTINGS.save({"review_requested_model": "free|small"})
