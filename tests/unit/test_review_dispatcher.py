import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from strata_python.github import PullRequest
from strata_python.http_server import ScriptedServer

from strataagent import llm
from strataagent.models import AgentRun, Base, PipelineRun, PrReview, RdReviewRun
from strataagent.review import dispatcher, pipeline, policy
from strataagent.review.pipeline import size_reason
from tests.unit.test_engine import FakeLlm
from tests.unit.test_review_data import node
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import FINDING, REPO, pr_json, read_then_complete, runtime, script_pr


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return make_remote(tmp_path)


def pr(remote: Remote, **over: object) -> PullRequest:
    return PullRequest.from_json(REPO, pr_json(remote, **over))


@pytest.mark.parametrize(
    ("over", "reason"),
    [
        ({"draft": True}, "a draft"),
        ({"user": {"login": "dependabot[bot]", "type": "Bot"}}, "authored by a bot"),
        ({"head": {"sha": "a" * 40, "ref": "x", "repo": {"full_name": "someone/app"}}}, "from a fork"),
        ({"state": "closed"}, "the PR is closed"),
    ],
)
def test_skip_reasons(remote: Remote, over: dict[str, object], reason: str) -> None:
    assert dispatcher.skip_reason(pr(remote, **over)) == reason


def test_a_normal_pr_and_a_bot_pr_when_asked_for(remote: Remote) -> None:
    assert dispatcher.skip_reason(pr(remote)) is None
    bot = pr(remote, user={"login": "dependabot[bot]", "type": "Bot"})
    assert dispatcher.skip_reason(bot, review_bots=True) is None


def test_poll_reviews_each_new_head_once(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route(
        "GET",
        f"/repos/{REPO}/pulls",
        [pr_json(remote, 7), pr_json(remote, 8, draft=True), pr_json(remote, 9, user={"login": "b", "type": "Bot"})],
    )
    script_pr(http_server, remote, 7)
    http_server.route("GET", f"/repos/{REPO}/pulls/8", pr_json(remote, 8, draft=True))
    http_server.route("GET", f"/repos/{REPO}/pulls/9", pr_json(remote, 9, user={"login": "b", "type": "Bot"}))
    rt = runtime(http_server, remote, tmp_path)
    fake = FakeLlm(read_then_complete([FINDING]))

    rows = dispatcher.poll(db_session, rt, [REPO], llm_client=fake)

    assert [(r.number, r.status, r.detail) for r in rows] == [
        (7, "done", "dry_run"),
        (8, "skipped", "a draft"),
        (9, "skipped", "authored by a bot"),
    ]
    again = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm())  # nothing to ask the model: all taken
    assert again == []
    assert len(db_session.scalars(select(PrReview)).all()) == 3


def test_poll_stops_at_the_spend_bound(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7), pr_json(remote, 8)])
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path)
    rows = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm(read_then_complete([])), max_reviews=1)
    assert [r.number for r in rows] == [7]
    assert dispatcher.find(db_session, REPO, 8, remote.head) is None  # left for the next pass


def test_poll_retakes_a_head_whose_pass_died_but_not_one_still_running(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7)])
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path)
    pull = rt.gh.pull(REPO, 7)
    row = dispatcher._claim(db_session, pull, "running")  # a pass that was killed after claiming the head
    assert row is not None
    assert dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm()) == []  # a young row may be live: left alone
    row.updated = row.updated - dispatcher.INTERRUPTED_AFTER - dispatcher.datetime.timedelta(minutes=1)
    db_session.commit()
    rows = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm(read_then_complete([])))
    assert [r.status for r in rows] == ["done"]
    assert db_session.get(PrReview, row.id).status == "replaced"  # type: ignore[union-attr]


def test_force_takes_a_head_again_and_keeps_the_old_attempt(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path)
    first = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])))
    same = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm())
    assert first is not None
    assert same is not None
    assert same.id == first.id
    empty = {
        "pageInfo": {"hasNextPage": False, "endCursor": None},
        "nodes": [],
    }  # the second look reads the (no) threads
    http_server.route("POST", "/graphql", {"data": {"repository": {"pullRequest": {"reviewThreads": empty}}}})
    redo = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])), force=True)
    assert redo is not None
    assert redo.id != first.id
    assert db_session.get(PrReview, first.id).status == "replaced"  # type: ignore[union-attr]
    assert len(dispatcher.recent(db_session)) == 2


def test_fresh_weighted_assignment_executes_the_extended_profile(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    rt = runtime(
        http_server,
        remote,
        tmp_path,
        profile="normal",
        profile_options=("normal", "extended"),
        profile_weights=(0, 100),
    )
    fake = FakeLlm(read_then_complete([]) * 2)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert row is not None
    assert row.status == "done"
    runs = list(db_session.scalars(select(AgentRun)))
    assert [run.status for run in runs] == ["done", "done"]
    assert len(fake.requests) == len(runs) * 2  # scripted review/pass and structured completion responses
    assert row.pipeline_run_id is not None
    stored = db_session.get(PipelineRun, row.pipeline_run_id)
    assert stored is not None
    review = policy.parsed_input(stored.input_json)
    assert review["review_assignment"]["profile"] == "extended"
    assert (review["review_config"]["passes"], review["review_config"]["max_comments"]) == (2, None)


def test_an_unfinished_older_head_is_superseded_by_a_new_one(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    old = PrReview(
        repo=REPO,
        number=7,
        head_sha="e" * 40,
        status="running",
        created=dispatcher._now(),  # pyright: ignore[reportPrivateUsage]
        updated=dispatcher._now(),  # pyright: ignore[reportPrivateUsage]
    )
    db_session.add(old)
    db_session.commit()
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path)
    dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])))
    db_session.refresh(old)
    assert old.status == "superseded"


def test_recent_summarises_rows(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    dispatcher.review_pr(
        db_session, runtime(http_server, remote, tmp_path), REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING]))
    )
    [summary] = dispatcher.recent(db_session)
    assert (summary.repo, summary.number, summary.status, summary.findings_total) == (REPO, 7, "done", 1)
    assert summary.pipeline_run_id is not None


def test_a_large_pr_is_skipped_and_a_small_one_is_not(remote: Remote) -> None:
    assert dispatcher.skip_reason(pr(remote, additions=1200, deletions=400), large=True) is None
    assert dispatcher.skip_reason(pr(remote, additions=1000, deletions=400)) is None
    big = dispatcher.skip_reason(pr(remote, additions=1200, deletions=400))
    assert big is not None
    assert big.startswith("too large to review")
    assert dispatcher.skip_reason(pr(remote, changed_files=pipeline.MAX_REVIEW_FILES + 1)) is not None


def test_a_closed_pr_is_reviewable_only_when_asked_for_history(remote: Remote) -> None:
    closed = pr(remote, state="closed")
    assert dispatcher.skip_reason(closed) == "the PR is closed"
    assert dispatcher.skip_reason(closed, allow_closed=True) is None


def test_a_head_that_moved_before_context_is_recorded_as_stale_not_failed(db_session: Session) -> None:
    import json

    from strataagent.models import PipelineRun

    now = dispatcher._now()  # pyright: ignore[reportPrivateUsage]
    row = PrReview(repo=REPO, number=7, head_sha="a" * 40, status="running", created=now, updated=now)
    run = PipelineRun(
        pipeline_name="review",
        status="failed",
        current_stage=0,
        input_json="{}",
        state_json="{}",
        created=now,
        updated=now,
        output_json=json.dumps({"stage": "context", "error": "head moved: o/r#7 head is bbbbbbbb, not the aaaaaaaa"}),
    )
    dispatcher._record(db_session, row, run)
    assert row.status == "stale"


def test_a_named_earlier_head_is_reviewed_as_it_stood_and_never_posted(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    # the PR's head has since moved (here: to a commit that is not in the repository): the review is of the commit named
    moved = {"head": {"sha": "b" * 40, "ref": "x", "repo": {"full_name": REPO}}}
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, **moved))
    http_server.route("GET", f"/repos/{REPO}/pulls/7/comments", [{"path": "x", "body": "found later"}])
    rt = runtime(http_server, remote, tmp_path)
    with pytest.raises(ValueError, match="--dry-run"):
        dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(), at_sha=remote.head)
    row = dispatcher.review_pr(
        db_session,
        rt,
        REPO,
        7,
        llm_client=FakeLlm(read_then_complete([FINDING])),
        allow_closed=True,
        at_sha=remote.head,
    )
    assert row is not None
    assert (row.head_sha, row.status) == (remote.head, "done")  # keyed by the named commit, not the PR's current head
    assert row.findings_total == 1
    assert dispatcher.find(db_session, REPO, 7, "b" * 40) is None


def test_poll_leaves_a_pull_still_being_pushed_to_until_it_settles(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    now = dispatcher._now().strftime("%Y-%m-%dT%H:%M:%SZ")  # pyright: ignore[reportPrivateUsage]
    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7, updated_at=now)])
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path)
    assert dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm(), settle=120) == []  # changed seconds ago
    rows = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm(read_then_complete([])), settle=0)
    assert [r.number for r in rows] == [7]


def test_review_pr_checks_the_settle_time_on_the_head_it_fetches(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    # the list said the PR was quiet, but a push landed before the pull was fetched: it is left for the next pass
    now = dispatcher._now().strftime("%Y-%m-%dT%H:%M:%SZ")  # pyright: ignore[reportPrivateUsage]
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, updated_at=now))
    rt = runtime(http_server, remote, tmp_path)
    assert dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(), settle=120) is None
    assert dispatcher.find(db_session, REPO, 7, remote.head) is None


def test_size_limits_apply_to_the_diff_of_the_chosen_head_not_the_listed_totals(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the listing says the PR is small (the current head's totals), but the diff actually reviewed is over the limit
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 5)
    script_pr(http_server, remote, 7)
    row = dispatcher.review_pr(
        db_session,
        runtime(http_server, remote, tmp_path, large_prs=False),
        REPO,
        7,
        llm_client=FakeLlm(read_then_complete([])),
    )
    assert row is not None
    assert row.status == "skipped"
    assert row.detail.startswith("too large to review")
    assert size_reason(1, 1) is None


def test_an_at_that_names_the_current_head_is_still_history(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote, 7)
    with pytest.raises(ValueError, match="--dry-run"):
        dispatcher.review_pr(
            db_session, runtime(http_server, remote, tmp_path), REPO, 7, llm_client=FakeLlm(), at_sha=remote.head
        )


def test_a_back_test_does_not_supersede_the_current_heads_unfinished_review(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    moved = {"head": {"sha": "b" * 40, "ref": "x", "repo": {"full_name": REPO}}}
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, **moved))
    rt = runtime(http_server, remote, tmp_path)
    current = dispatcher._claim(db_session, PullRequest.from_json(REPO, pr_json(remote, 7, **moved)), "running")  # pyright: ignore[reportPrivateUsage]
    assert current is not None
    dispatcher.review_pr(
        db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])), allow_closed=True, at_sha=remote.head
    )
    db_session.refresh(current)
    assert current.status == "running"  # still recoverable by poll


@pytest.mark.parametrize(
    ("paths", "reason"),
    [
        (["package.json", "package-lock.json"], "only dependency files changed"),
        (["web/pnpm-lock.yaml", "uv.lock", "requirements-dev.txt"], "only dependency files changed"),
        (["README.md", "docs/design/overview.png"], None),  # documentation is reviewed
        (["uv.lock", "CHANGELOG.md"], None),
        (["src/app.py", "README.md"], None),
        (["package.json", "src/app.js"], None),
        ([], None),
    ],
)
def test_files_reason_skips_dependency_only_changes_and_reviews_documentation(
    paths: list[str], reason: str | None
) -> None:
    assert dispatcher.files_reason(paths) == reason


def test_a_dependency_only_pr_is_recorded_as_skipped_without_a_review(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote, paths=["package.json", "package-lock.json"])
    rt = runtime(http_server, remote, tmp_path)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm([]))
    assert row is not None
    assert (row.status, row.detail) == ("skipped", "only dependency files changed")


def test_expand_repos_takes_an_owners_repositories_minus_forks_archived_and_exclusions() -> None:
    class Gh:
        def owned_repos(self) -> list[dict[str, object]]:
            return [
                {"full_name": "me/old", "pushed_at": "2026-01-01T00:00:00Z"},
                {"full_name": "me/new", "pushed_at": "2026-12-01T00:00:00Z"},
                {"full_name": "me/forked", "fork": True},
                {"full_name": "me/gone", "archived": True},
                {"full_name": "me/contest", "pushed_at": "2026-06-01T00:00:00Z"},
                {"full_name": "org/shared", "pushed_at": "2026-12-05T00:00:00Z"},
            ]

    got = dispatcher.expand_repos(Gh(), ["me/*", "-me/contest", "other/lib", "me/new"])
    assert got == ["me/new", "me/old", "other/lib"]
    assert dispatcher.expand_repos(Gh(), ["a/b", "a/c"]) == ["a/b", "a/c"]  # no owner pattern: no API call needed


def test_poll_leaves_heads_committed_before_since_alone_and_records_them(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    import datetime

    since = datetime.datetime(2026, 12, 9, 7, 0, tzinfo=datetime.UTC)
    http_server.route(
        "GET",
        f"/repos/{REPO}/pulls",
        [pr_json(remote, 7, updated_at="2026-12-10T00:00:00Z"), pr_json(remote, 8, updated_at="2026-12-01T00:00:00Z")],
    )
    http_server.route(
        "GET", f"/repos/{REPO}/commits/{remote.head}", {"commit": {"committer": {"date": "2026-12-01T00:00:00Z"}}}
    )
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, updated_at="2026-12-10T00:00:00Z"))
    rt = runtime(http_server, remote, tmp_path)
    rows = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm([]), since=since)
    assert [(r.number, r.status) for r in rows] == [(7, "skipped")]
    kept = db_session.scalars(select(PrReview)).all()
    assert [(r.number, r.status) for r in kept] == [(7, "skipped")]  # #8 was not even looked up
    assert "before the review start" in kept[0].detail


def test_a_rename_of_source_into_a_dependency_file_is_still_reviewed(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    http_server.route(
        "GET",
        f"/repos/{REPO}/pulls/7/files",
        [{"filename": "pyproject.toml", "previous_filename": "src/app.py", "status": "renamed"}],
    )
    rt = runtime(http_server, remote, tmp_path)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])))
    assert row is not None
    assert row.status != "skipped"


def test_poll_with_workers_reviews_heads_at_once_and_each_once(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    """Two heads are reviewed by two workers, each on a session of its own, and the rows come back in listing order.
    A file database of its own: the shared test engine holds one connection, which threads must not share."""
    engine = create_engine(f"sqlite:///{tmp_path / 'workers.db'}")
    Base.metadata.create_all(engine)
    db_session = Session(engine)
    db_engine = engine
    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7), pr_json(remote, 8, draft=True)])
    script_pr(http_server, remote, 7)
    http_server.route("GET", f"/repos/{REPO}/pulls/8", pr_json(remote, 8, draft=True))
    rt = runtime(http_server, remote, tmp_path)
    with pytest.raises(ValueError, match="session_factory"):  # sessions are not shared between threads
        dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm(), workers=2)
    rows = dispatcher.poll(
        db_session,
        rt,
        [REPO],
        llm_client=FakeLlm(read_then_complete([FINDING])),
        workers=2,
        session_factory=lambda: Session(db_engine),
    )
    assert [(r.number, r.status) for r in rows] == [(7, "done"), (8, "skipped")]
    assert (
        dispatcher.poll(
            db_session, rt, [REPO], llm_client=FakeLlm(), workers=2, session_factory=lambda: Session(db_engine)
        )
        == []
    )


def test_poll_asks_again_for_a_review_that_failed_on_infrastructure_a_few_times_only(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7)])
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path)
    pull = rt.gh.pull(REPO, 7)
    infra = 'infra_failure: {"stage": "review", "outcome": {"error": "strata-models is not reachable"}}'
    long_ago = dispatcher.datetime.timedelta(minutes=10)

    def fail_head(detail: str, age: dispatcher.datetime.timedelta = long_ago) -> None:
        row = dispatcher.find(db_session, REPO, 7, pull.head_sha) or dispatcher._claim(db_session, pull, "running")
        assert row is not None
        row.status, row.detail, row.updated = "failed", detail, dispatcher._now() - age
        db_session.commit()

    fail_head('{"stage": "review", "outcome": {"error": "the model refused"}}')  # not infrastructure: stays failed
    assert dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm()) == []
    fail_head(infra, age=dispatcher.datetime.timedelta(seconds=30))  # too recent: the service may still be coming back
    assert dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm()) == []

    for _ in range(dispatcher.INFRA_RETRIES):
        fail_head(infra)
        failed = dispatcher.find(db_session, REPO, 7, pull.head_sha)
        assert failed is not None
        assert dispatcher._infra_retries_left(db_session, failed)  # what the PR's comment promises ("tried again")
        rows = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm(read_then_complete([])))
        assert [r.status for r in rows] == ["done"]
    fail_head(infra)  # asked for the allowed number of times already: it stays failed
    spent = dispatcher.find(db_session, REPO, 7, pull.head_sha)
    assert spent is not None
    assert not dispatcher._infra_retries_left(db_session, spent)  # so the comment says to ask again by hand
    assert dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm()) == []


def test_a_failed_retry_count_does_not_stop_the_comment_being_finished(
    monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    def broken(*_: object) -> bool:
        raise RuntimeError("database went away")

    monkeypatch.setattr(dispatcher, "_infra_retries_left", broken)
    assert dispatcher._retry_promised(db_session, cast(Any, SimpleNamespace(repo=REPO, number=7))) is False


def test_a_retry_chosen_from_a_stale_view_does_not_replace_a_fresher_attempt(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7)])
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path)
    pull = rt.gh.pull(REPO, 7)
    old = dispatcher._claim(db_session, pull, "running")
    assert old is not None
    old.status = "failed"
    old.detail = "infra_failure: {}"
    db_session.commit()
    stale_id = old.id
    # Another poll retries first: its attempt is the live row now, and the failed one was renamed away.
    fresh = dispatcher.review_pr(
        db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])), replace_row=stale_id
    )
    assert fresh is not None
    assert fresh.id != stale_id
    # A second poll, still holding the stale choice, gets that fresh row back and starts nothing.
    again = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(), replace_row=stale_id)
    assert again is not None
    assert again.id == fresh.id


def test_the_failure_kind_survives_a_long_error_text() -> None:
    row = PrReview(
        repo="a/b", number=1, head_sha="h", status="running", created=dispatcher._now(), updated=dispatcher._now()
    )
    run = type(
        "Run",
        (),
        {
            "id": 1,
            "status": "failed",
            "output_json": json.dumps(
                {"stage": "review", "outcome": {"error": "x" * 5000, "failure_kind": "infra_failure"}}
            ),
        },
    )()
    dispatcher._record(None, row, run)  # type: ignore[arg-type]
    assert row.status == "failed"
    assert row.detail.startswith("infra_failure:")
    assert len(row.detail) <= 2000


def _status_bodies(server: ScriptedServer) -> list[str]:
    return [
        json.loads(r.body)["body"]
        for r in server.requests
        if r.method in ("POST", "PATCH") and "/issues/" in r.path and not r.path.endswith("/reactions")
    ]


@pytest.mark.parametrize(
    ("over", "words"),
    [
        ({"draft": True}, "it is a draft; it will be reviewed once it is marked ready for review"),
        ({"user": {"login": "dependabot[bot]", "type": "Bot"}}, "it is authored by a bot"),
        ({"head": {"sha": "a" * 40, "ref": "x", "repo": {"full_name": "someone/app"}}}, "it comes from a fork"),
    ],
)
def test_a_pr_the_poller_will_not_review_still_gets_a_status_comment_saying_why(
    http_server: ScriptedServer,
    remote: Remote,
    tmp_path: Path,
    db_session: Session,
    over: dict[str, object],
    words: str,
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, **over))
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm())
    assert row is not None
    assert row.status == "skipped"
    bodies = _status_bodies(http_server)
    assert len(bodies) == 1
    assert "Not reviewing" in bodies[0]
    assert words in bodies[0]
    assert [
        r for r in http_server.requests if r.path.endswith("/reactions") and r.method == "POST"
    ] == []  # no 👀 added
    assert row.noted_at is not None


def test_a_dry_run_says_nothing_on_a_pr_it_skips(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, draft=True))
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path)
    dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm())
    assert [r for r in http_server.requests if r.method != "GET"] == []


def test_a_draft_is_reviewed_once_it_is_marked_ready_without_a_new_push(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    draft = pr_json(remote, 7, draft=True)
    http_server.route("GET", f"/repos/{REPO}/pulls", [draft], once=True)
    http_server.route("GET", f"/repos/{REPO}/pulls/7", draft, once=True)
    http_server.route("GET", f"/repos/{REPO}/pulls", [draft], once=True)  # the second poll: still a draft
    script_pr(http_server, remote, 7)  # afterwards the PR is ready (the pull is not a draft)
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    first = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm())
    assert [(r.status, r.detail) for r in first] == [("skipped", "a draft")]
    assert (
        dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm()) == []
    )  # still a draft: left alone, nothing said again

    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7)])  # marked ready: the same head
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    second = dispatcher.poll(db_session, rt, [REPO], llm_client=FakeLlm(read_then_complete([FINDING])))
    assert [r.status for r in second] == ["done"]
    bodies = _status_bodies(http_server)
    assert "draft" in bodies[0]
    assert "Reviewed" in bodies[-1]


def test_every_skip_reason_says_why_on_the_pr(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    import datetime

    big = pr_json(remote, 7, additions=5000, deletions=10, changed_files=3)
    http_server.route("GET", f"/repos/{REPO}/pulls/7", big)
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path, post_reviews=True, large_prs=False)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm())
    assert row is not None
    assert row.detail.startswith("too large to review")
    assert "too large to review" in _status_bodies(http_server)[-1]

    script_pr(http_server, remote, 8, paths=["package.json", "package-lock.json"])
    http_server.route("GET", f"/repos/{REPO}/pulls/8", pr_json(remote, 8))
    dispatcher.review_pr(db_session, rt, REPO, 8, llm_client=FakeLlm())
    assert "only dependency files changed" in _status_bodies(http_server)[-1]

    script_pr(http_server, remote, 9)
    http_server.route("GET", f"/repos/{REPO}/pulls/9", pr_json(remote, 9))
    http_server.route(
        "GET", f"/repos/{REPO}/commits/{remote.head}", {"commit": {"committer": {"date": "2026-12-01T00:00:00Z"}}}
    )
    since = datetime.datetime(2026, 12, 9, tzinfo=datetime.UTC)
    dispatcher.review_pr(db_session, rt, REPO, 9, llm_client=FakeLlm(), since=since)
    assert "from before automatic review started" in _status_bodies(http_server)[-1]


def test_a_history_run_writes_nothing_to_the_pr(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, state="closed"))
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    dispatcher.review_pr(
        db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])), at_sha=remote.head, allow_closed=True
    )
    assert [r for r in http_server.requests if r.method != "GET"] == []


def test_a_head_skipped_before_the_comment_existed_gets_it_once_when_posting_is_on(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7, user={"login": "b", "type": "Bot"})])
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, user={"login": "b", "type": "Bot"}))
    script_pr(http_server, remote, 7)
    dry = runtime(http_server, remote, tmp_path)  # a dry poll: the head is skipped and nothing is said
    first = dispatcher.poll(db_session, dry, [REPO], llm_client=FakeLlm())
    assert [r.status for r in first] == ["skipped"]
    assert first[0].noted_at is None
    assert [r for r in http_server.requests if r.method != "GET"] == []

    posting = runtime(http_server, remote, tmp_path, post_reviews=True)
    assert (
        dispatcher.poll(db_session, posting, [REPO], llm_client=FakeLlm()) == []
    )  # no review to run; the note is backfilled
    bodies = _status_bodies(http_server)
    assert len(bodies) == 1
    assert "it is authored by a bot" in bodies[0]
    db_session.expire_all()
    assert db_session.scalars(select(PrReview)).one().noted_at is not None
    dispatcher.poll(db_session, posting, [REPO], llm_client=FakeLlm())
    assert len(_status_bodies(http_server)) == 1  # said once


def test_a_crashed_attempts_eyes_come_off_when_the_retaken_head_is_skipped(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, draft=True))
    http_server.route(
        "GET", f"/repos/{REPO}/issues/7/reactions", [{"id": 5, "user": {"login": "bot"}}]
    )  # before the defaults
    http_server.route("DELETE", f"/repos/{REPO}/issues/7/reactions/5", {})
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm())
    assert [r.path for r in http_server.requests if r.method == "DELETE"] == [f"/repos/{REPO}/issues/7/reactions/5"]


def test_review_pr_itself_takes_a_ready_draft_again(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, draft=True), once=True)
    script_pr(http_server, remote, 7)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    first = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm())
    assert first is not None
    assert first.detail == "a draft"
    second = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert second is not None
    assert second.status == "done"  # no force, no new push: it was marked ready


def test_a_post_stage_failure_from_github_is_marked_for_a_later_retry() -> None:
    now = dispatcher._now()  # pyright: ignore[reportPrivateUsage]
    row = PrReview(repo="a/b", number=1, head_sha="h", status="running", created=now, updated=now)
    for error, marked in (
        ("api.github.com answered 500", True),
        ("api.github.com answered 403: API rate limit exceeded", True),
        ("api.github.com answered 401: Bad credentials", True),
        ("api.github.com answered 404", False),
    ):
        run = type(
            "Run", (), {"id": 1, "status": "failed", "output_json": json.dumps({"stage": "post", "error": error})}
        )()
        dispatcher._record(None, row, run)  # type: ignore[arg-type]  # pyright: ignore[reportPrivateUsage]
        assert row.detail.startswith("infra_failure:") is marked


def test_a_review_that_ran_is_logged_with_its_configuration_and_features(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route(
        "GET",
        f"/repos/{REPO}/pulls/7/files",
        [
            {
                "filename": "src/app.py",
                "status": "modified",
                "additions": 3,
                "deletions": 1,
                "changes": 4,
                "patch": "@@ -1 +1,3 @@\n+import json\n+x = 1\n+y = 2\n-z = 0\n",
            }
        ],
    )
    script_pr(http_server, remote, 7)
    graphql_pr = {"data": {"repository": {"pullRequest": node(7, headRefOid=remote.head)}}}
    graphql_repo = {
        "data": {
            "repository": {
                "isPrivate": False,
                "diskUsage": 5,
                "primaryLanguage": {"name": "Python"},
                "languages": {"edges": []},
                "root": {"entries": [{"name": "tests"}]},
                "workflows": None,
            }
        }
    }
    http_server.route("POST", "/graphql", graphql_pr, once=True)
    http_server.route("POST", "/graphql", graphql_repo, once=True)
    rt = runtime(http_server, remote, tmp_path, log_review_data=True)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert row is not None
    logged = db_session.scalars(select(RdReviewRun)).one()
    assert logged.pr_review_id == row.id
    assert "/p1/c15#" in logged.config_id
    assert logged.findings_total == 1
    feat = json.loads(logged.features_json)
    assert feat["version"] == "f2"
    assert feat["n_import_added"] == 1
    assert "repo" in feat["groups"]
    assert json.loads(logged.config_json)["prompt"]


def test_a_failing_data_log_never_fails_the_review(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote, 7)
    http_server.route("POST", "/graphql", {"data": {"repository": {"pullRequest": node(7, headRefOid="d" * 40)}}})
    rt = runtime(http_server, remote, tmp_path, log_review_data=True)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert row is not None
    assert row.status == "done"
    logged = db_session.scalars(select(RdReviewRun)).one()
    assert "head moved" in json.loads(logged.features_json)["error"]  # the files are not the ones reviewed


class Killed(BaseException):
    """The process dying in the middle of a model call: nothing in the review's own error handling sees it."""


class DiesOnSecondCall(FakeLlm):
    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if self.requests:
            self.requests.append(req)
            raise Killed
        return super().complete(req)


def _killed_mid_review(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> tuple[pipeline.ReviewRuntime, PrReview]:
    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7)])
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path)
    responses = read_then_complete([FINDING])
    with pytest.raises(Killed):
        dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=DiesOnSecondCall([responses[0]]))
    db_session.rollback()
    row = dispatcher.find(db_session, REPO, 7, rt.gh.pull(REPO, 7).head_sha)
    assert row is not None
    assert row.status == "running"
    assert row.pipeline_run_id is not None  # the row says which pipeline run to carry on
    return rt, row


def test_a_review_cut_off_mid_run_is_carried_on_not_started_again(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    rt, row = _killed_mid_review(http_server, remote, tmp_path, db_session)
    run_id = row.pipeline_run_id
    agent = db_session.scalars(select(AgentRun).where(AgentRun.pipeline_run_id == run_id)).one()
    agent.lease_until = dispatcher._now() - dispatcher.datetime.timedelta(
        minutes=1
    )  # the dead driver's lease has lapsed
    row.updated = row.updated - dispatcher.INTERRUPTED_AFTER - dispatcher.datetime.timedelta(minutes=1)
    db_session.commit()
    llm_client = FakeLlm(
        read_then_complete([FINDING])[1:]
    )  # only the answer the kill cut off: the first read is not repeated
    rows = dispatcher.poll(db_session, rt, [REPO], llm_client=llm_client)
    assert [(r.id, r.status, r.findings_total) for r in rows] == [(row.id, "done", 1)]
    assert len(llm_client.requests) == 1
    assert db_session.get(PrReview, row.id).pipeline_run_id == run_id  # type: ignore[union-attr]
    assert db_session.scalars(select(PrReview).where(PrReview.status == "replaced")).first() is None
    assert len(db_session.scalars(select(PipelineRun)).all()) == 1


def test_a_review_whose_driver_is_still_alive_is_left_running_when_taken_over(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    rt, row = _killed_mid_review(http_server, remote, tmp_path, db_session)  # its lease has not lapsed
    llm_client = FakeLlm()
    again = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=llm_client, replace_row=row.id)
    assert again is not None
    assert (again.id, again.status) == (row.id, "running")  # not failed, not replaced: the other driver owns it
    assert llm_client.requests == []


def test_a_forced_review_still_starts_again(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    rt, row = _killed_mid_review(http_server, remote, tmp_path, db_session)
    fresh = dispatcher.review_pr(
        db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])), replace_row=row.id, force=True
    )
    assert fresh is not None
    assert fresh.id != row.id
    assert fresh.status == "done"


def test_a_review_whose_post_was_refused_posts_again_without_reviewing_again(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote, 7)
    collected = {
        "data": {
            "repository": {
                "pullRequest": node(7, headRefOid=remote.head),
                "isPrivate": False,
                "diskUsage": 5,
                "primaryLanguage": {"name": "Python"},
                "languages": {"edges": []},
                "root": {"entries": [{"name": "tests"}]},
                "workflows": None,
            }
        }
    }
    for _ in range(3):  # failed and resumed logging both collect the same immutable pull-request/repository facts
        http_server.route("POST", "/graphql", collected, once=True)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"message": "Bad credentials"}, status=401, once=True)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True, log_review_data=True)
    first = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert first is not None
    assert first.status == "failed"
    assert first.detail.startswith("infra_failure:")  # the token had expired: the poller takes it again
    pipeline_run = first.pipeline_run_id
    logged = db_session.scalars(select(RdReviewRun)).one()
    # The model answered and its usage is durable, but terminal publication is unresolved until the retry.
    assert logged.turns > 0
    pending = json.loads(logged.config_json)
    assert pending["terminal"] is False
    assert pending["usage_complete"] is False
    assert pending["settled"] is False
    reservation_id = logged.id

    no_model = FakeLlm()  # nothing for the model to answer: only the post is run again
    again = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=no_model, replace_row=first.id)
    assert again is not None
    assert (again.id, again.status, again.findings_posted) == (first.id, "done", 1)
    assert again.pipeline_run_id == pipeline_run
    assert no_model.requests == []
    assert len([r for r in http_server.requests if r.method == "POST" and r.path.endswith("/reviews")]) == 2
    assert len(db_session.scalars(select(PrReview)).all()) == 1  # one row: carried on, not replaced
    logged = db_session.get(RdReviewRun, reservation_id)
    assert logged is not None
    finished = json.loads(logged.config_json)
    assert finished["terminal"] is True
    assert finished["usage_complete"] is True
    assert finished["settled"] is True
    assert finished["disposition"] == "settled"


def test_an_unpublished_review_stays_unsettled_when_same_pipeline_resumes_are_exhausted(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    from strataagent import pipelines

    script_pr(http_server, remote, 7)
    collected = {
        "data": {
            "repository": {
                "pullRequest": node(7, headRefOid=remote.head),
                "isPrivate": False,
                "diskUsage": 5,
                "primaryLanguage": {"name": "Python"},
                "languages": {"edges": []},
                "root": {"entries": [{"name": "tests"}]},
                "workflows": None,
            }
        }
    }
    for _ in range(2 * (pipelines.MAX_RESUMES + 1) + 1):
        http_server.route("POST", "/graphql", collected, once=True)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"message": "Bad credentials"}, status=401)
    rt = runtime(http_server, remote, tmp_path, post_reviews=True, log_review_data=True)
    model = FakeLlm(read_then_complete([FINDING]))
    first = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=model)
    assert first is not None
    assert first.status == "failed"
    assert model.requests  # one real model conversation produced the durable review
    row = first
    for _ in range(pipelines.MAX_RESUMES):
        no_model = FakeLlm()
        row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=no_model, replace_row=row.id)
        assert row is not None
        assert row.status == "failed"
        assert no_model.requests == []
    assert row.pipeline_run_id == first.pipeline_run_id
    assert not dispatcher.resumable_failed(db_session, rt, row)
    pipeline = db_session.get(PipelineRun, first.pipeline_run_id)
    assert pipeline is not None
    assert pipeline.status == "failed"
    assert json.loads(pipeline.state_json)["resumes"] == pipelines.MAX_RESUMES
    logged = db_session.scalars(select(RdReviewRun)).one()
    exhausted = json.loads(logged.config_json)
    assert logged.turns > 0  # measured usage is not thrown away
    assert exhausted["terminal"] is False
    assert exhausted["settled"] is False
    assert exhausted["usage_complete"] is False
    assert exhausted["disposition"] == "failed"


def test_a_review_that_lost_the_model_service_carries_on_from_its_conversation(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    from strataagent import llm

    script_pr(http_server, remote, 7)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    turns = read_then_complete([FINDING])
    cut = FakeLlm([turns[0], llm.LlmInfrastructureError("strata-models is not reachable")])
    first = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=cut)
    assert first is not None
    assert first.status == "failed"
    assert len(cut.requests) == 2

    rest = FakeLlm([turns[1]])
    again = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=rest, replace_row=first.id)
    assert again is not None
    assert (again.id, again.status) == (first.id, "done")
    assert len(rest.requests) == 1  # one more turn, not two: the first one (the read) was not paid for again
    assert len(rest.requests[0].messages) == len(
        cut.requests[1].messages
    )  # it asked with the conversation the cut run had
    assert len(db_session.scalars(select(PrReview)).all()) == 1


def test_a_failure_that_cannot_be_carried_on_is_reviewed_again_from_the_start(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path)
    first = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert first is not None
    first.status, first.detail = (
        "failed",
        "infra_failure: something else",
    )  # a row whose pipeline run is done: nothing to carry on
    db_session.commit()
    assert not dispatcher.resumable_failed(db_session, rt, first)


def test_a_skipped_follow_up_head_says_so_as_a_follow_up_when_the_note_is_backfilled(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    """The note for a skipped head names the earlier review it follows (`_backfill_notes` looks the prior session up), instead of reading as a first review."""
    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7, user={"login": "b", "type": "Bot"})])
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, user={"login": "b", "type": "Bot"}))
    script_pr(http_server, remote, 7)
    db_session.add(
        PrReview(
            repo=REPO,
            number=7,
            head_sha="a" * 40,
            status="done",
            detail="",
            findings_total=0,
            findings_posted=0,
            created=dispatcher._now(),
            updated=dispatcher._now(),
        )
    )
    db_session.commit()
    dry = runtime(http_server, remote, tmp_path)
    dispatcher.poll(db_session, dry, [REPO], llm_client=FakeLlm())
    posting = runtime(http_server, remote, tmp_path, post_reviews=True)
    dispatcher.poll(db_session, posting, [REPO], llm_client=FakeLlm())
    bodies = _status_bodies(http_server)
    assert len(bodies) == 1
    assert "Not running follow-up review" in bodies[0]
    assert "since `aaaaaaaa`" in bodies[0]


def test_cohort_survives_a_crash_before_the_first_agent_turn(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    rt = runtime(http_server, remote, tmp_path, log_review_data=True, profile="normal", profile_options=("normal",))
    script_pr(http_server, remote, 7)
    http_server.route("POST", "/graphql", {"data": {"repository": {"pullRequest": node(7, headRefOid=remote.head)}}})
    row = PrReview(
        repo=REPO, number=7, head_sha=remote.head, status="queued", created=dispatcher._now(), updated=dispatcher._now()
    )
    db_session.add(row)
    db_session.flush()

    def crashed(*args: object, **kwargs: object) -> None:
        raise RuntimeError("review stop after reservation")

    monkeypatch.setattr(dispatcher.pipelines, "advance_pipeline", crashed)
    with pytest.raises(RuntimeError, match="review stop after reservation"):
        dispatcher._run_review(db_session, rt, row, llm_client=FakeLlm(), pinned=False, allow_closed=False)
    db_session.refresh(row)
    pipeline_run = db_session.get(PipelineRun, row.pipeline_run_id)
    reservation = db_session.scalar(select(RdReviewRun).where(RdReviewRun.pr_review_id == row.id))
    assert row.status in ("failed", "running")
    assert pipeline_run is not None
    assert db_session.scalar(select(AgentRun)) is None
    assert reservation is not None
    frozen = json.loads(reservation.config_json)["pipeline_input"]
    assignment = policy.ProfileAssignment.model_validate(frozen["review_assignment"])
    assert (assignment.profile, assignment.source) == ("normal", "normal")
    assert json.loads(reservation.config_json)["usage_complete"] is False
    monkeypatch.undo()
    dispatcher._run_review(
        db_session, rt, row, llm_client=FakeLlm(read_then_complete([])), pinned=False, allow_closed=False, resume=True
    )
    db_session.refresh(row)
    assert row.pipeline_run_id == pipeline_run.id
    assert json.loads(pipeline_run.input_json) == frozen
    assert row.status == "done"
    assert json.loads(reservation.config_json)["settled"] is True


def test_post_settlement_diagnostics_cannot_downgrade_completed_usage(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote, 7)
    http_server.route("POST", "/graphql", {"data": {"repository": {"pullRequest": node(7, headRefOid=remote.head)}}})
    rt = runtime(
        http_server,
        remote,
        tmp_path,
        log_review_data=True,
        profile_options=("normal", "extended"),
        profile_weights=(0, 100),
    )
    # Initial extended execution now performs both recorded passes, with one completion each.
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([]) * 2))
    assert row is not None
    reservation = db_session.scalar(select(RdReviewRun).where(RdReviewRun.pr_review_id == row.id))
    assert reservation is not None
    assert reservation.turns == 4
    original = json.loads(reservation.config_json)
    row.status = "skipped"  # added diagnostics after a terminal record must not erase its usage or status
    dispatcher._log_review_data(db_session, rt, row)  # pyright: ignore[reportPrivateUsage]
    assert reservation.turns == 4
    config = json.loads(reservation.config_json)
    assert config["settled"] is True
    assert config["usage_complete"] is True
    assert config["pipeline_input"]["review_assignment"] == original["pipeline_input"]["review_assignment"]
    assert config["review_assignment"] == original["review_assignment"]


@pytest.mark.parametrize(("path", "status"), [("examples.json", "done"), ("examples.py", "skipped")])
def test_a_pr_that_is_large_only_for_its_json_is_reviewed(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session, path: str, status: str
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, additions=5000, deletions=0, changed_files=1))
    http_server.route(
        "GET",
        f"/repos/{REPO}/pulls/7/files",
        [{"filename": path, "status": "added", "additions": 5000, "deletions": 0}],
    )
    script_pr(http_server, remote)  # routes above answer first: the size check sees the big PR
    row = dispatcher.review_pr(
        db_session,
        runtime(http_server, remote, tmp_path, large_prs=False),
        REPO,
        7,
        llm_client=FakeLlm(read_then_complete([])),
    )
    assert row is not None
    assert row.status == status, row.detail
