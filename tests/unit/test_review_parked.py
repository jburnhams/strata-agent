"""A review whose stage run finds no plan allowance gives its queue slot back and is carried on later (run-spec §3f)."""

import datetime
import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import llm, store, worker
from strataagent.models import AgentRun, PrReview, PrReviewQueue, RdReviewRun
from strataagent.review import dispatcher, queue
from strataagent.tools import ToolGroup
from tests.unit.test_engine import FakeLlm
from tests.utils.gitfixtures import make_remote
from tests.utils.review_fixtures import FINDING, REPO, pr_json, read_then_complete, runtime, script_pr


class Spent(FakeLlm):
    """Finds no allowance on its first call, as `acp.AcpLlmClient` does before each sleep, then answers from the script."""

    spent = True

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if self.spent:
            self.spent = False
            assert req.on_wait is not None
            req.on_wait("allowance", 600)
        return super().complete(req)


def _past() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC) - datetime.timedelta(minutes=1)


def _due(s: Session) -> None:
    for row in [*s.scalars(select(AgentRun)), *s.scalars(select(PrReviewQueue))]:
        if row.not_before is not None:
            row.not_before = _past()
    s.commit()


def test_a_parked_review_frees_its_slot_and_is_carried_on(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path)
    queue.enqueue(db_session, REPO, 7)
    client = Spent(read_then_complete([FINDING]))

    dispatcher.work(db_session, rt, llm_client=client, worker="w1")

    run = db_session.scalars(select(AgentRun)).one()
    item = db_session.scalars(select(PrReviewQueue)).one()
    assert (run.status, item.status, item.claimed_by) == ("queued", "queued", "")
    assert item.not_before is not None
    assert db_session.scalars(select(PrReview)).one().status == "running"
    assert queue.waiting(db_session) == 0
    assert dispatcher.work(db_session, rt, llm_client=client, worker="w1") == []
    # Not the generic worker's to drive, due or not: only the review has this run's tools.
    _due(db_session)
    worker.tick(db_session, llm_client=FakeLlm(), tools_for_run=lambda _: ToolGroup([]))
    db_session.refresh(run)
    assert (run.status, run.turns) == ("queued", 0)

    rows = dispatcher.work(db_session, rt, llm_client=client, worker="w2")

    assert [r.status for r in rows] == ["done"]
    assert db_session.scalars(select(PrReviewQueue)).all() == []
    assert store.stranded_runs(db_session, 3600) == []


def test_a_pr_closed_while_its_review_waited_ends_it(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path)
    queue.enqueue(db_session, REPO, 7)
    dispatcher.work(db_session, rt, llm_client=Spent(read_then_complete([])), worker="w1")
    _due(db_session)
    del http_server.routes["GET", f"/repos/{REPO}/pulls/7"]
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, state="closed"))

    dispatcher.work(db_session, rt, llm_client=FakeLlm(), worker="w1")

    assert db_session.scalars(select(PrReview)).one().status == "stale"
    assert db_session.scalars(select(AgentRun)).one().status == "failed"
    assert db_session.scalars(select(PrReviewQueue)).all() == []


def test_a_push_while_it_waited_ends_it_for_the_new_head(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path)
    queue.enqueue(db_session, REPO, 7)
    dispatcher.work(db_session, rt, llm_client=Spent(read_then_complete([])), worker="w1")
    _due(db_session)
    head = {"sha": "f" * 40, "ref": "feature", "repo": {"full_name": REPO}}
    del http_server.routes["GET", f"/repos/{REPO}/pulls/7"]
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, head=head))

    dispatcher.work(db_session, rt, llm_client=FakeLlm(), worker="w1", max_items=1)

    old = db_session.scalars(select(PrReview).where(PrReview.head_sha == remote.head)).one()
    assert (old.status, old.detail) == ("stale", "pushed to while it waited for plan allowance")
    assert db_session.scalars(select(AgentRun).order_by(AgentRun.id).limit(1)).one().status == "failed"


def test_a_review_run_by_hand_that_supersedes_a_parked_one_ends_its_runs(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path)
    rt.log_review_data = True
    http_server.route("POST", "/graphql", {"data": {"repository": None}})  # no features to collect here
    queue.enqueue(db_session, REPO, 7)
    dispatcher.work(db_session, rt, llm_client=Spent(read_then_complete([])), worker="w1")
    old = db_session.scalars(select(PrReview)).one()

    dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])), force=True)

    db_session.refresh(old)
    assert old.status == "replaced"
    record = db_session.scalars(select(RdReviewRun).where(RdReviewRun.pr_review_id == old.id)).one()
    assert json.loads(record.config_json)["settled"] is True
    first = db_session.scalars(select(AgentRun).order_by(AgentRun.id).limit(1)).one()
    assert first.status == "failed"
    assert dispatcher.parked_review(db_session, REPO, 7) is None
