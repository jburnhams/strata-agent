"""The review data store: features, collection from a GitHub GraphQL answer, rules and the model's judging, and the
live review log. GitHub and the model are the externals, so they are answered by small fakes here; the database is real."""

import datetime
import json
import re
from typing import Any

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.models import RdItem, RdPr, RdSync
from strataagent.reviewdata import collect, features, triage


def node(number: int, *, updated: str = "2026-12-01T10:00:00Z", **over: Any) -> dict[str, Any]:
    n: dict[str, Any] = {
        "number": number,
        "title": f"Change {number}",
        "state": "MERGED",
        "isDraft": False,
        "createdAt": "2026-11-30T10:00:00Z",
        "mergedAt": "2026-12-01T09:00:00Z",
        "closedAt": "2026-12-01T09:00:00Z",
        "updatedAt": updated,
        "baseRefName": "main",
        "headRefOid": "a" * 40,
        "additions": 30,
        "deletions": 5,
        "changedFiles": 3,
        "bodyText": "Does a thing",
        "author": {"login": "ada", "__typename": "User"},
        "labels": {"nodes": [{"name": "bug"}]},
        "commits": {"totalCount": 2},
        "files": {
            "totalCount": 3,
            "nodes": [
                {"path": "src/app.py", "additions": 20, "deletions": 5, "changeType": "MODIFIED"},
                {"path": "tests/test_app.py", "additions": 10, "deletions": 0, "changeType": "ADDED"},
                {"path": "uv.lock", "additions": 400, "deletions": 300, "changeType": "MODIFIED"},
            ],
        },
        "reviews": {
            "totalCount": 2,
            "nodes": [
                {
                    "databaseId": 11,
                    "state": "COMMENTED",
                    "body": "Review skipped: rate limit reached",
                    "submittedAt": "2026-12-01T09:10:00Z",
                    "commit": {"oid": "a" * 40},
                    "author": {"login": "coderabbitai", "__typename": "Bot"},
                },
                {  # a bare container of inline threads: not an item
                    "databaseId": 12,
                    "state": "COMMENTED",
                    "body": "",
                    "submittedAt": "2026-12-01T09:11:00Z",
                    "commit": {"oid": "a" * 40},
                    "author": {"login": "codex[bot]", "__typename": "Bot"},
                },
            ],
        },
        "reviewThreads": {
            "totalCount": 1,
            "nodes": [
                {
                    "isResolved": True,
                    "isOutdated": False,
                    "path": "src/app.py",
                    "line": 12,
                    "originalLine": 12,
                    "comments": {
                        "totalCount": 2,
                        "nodes": [
                            {
                                "databaseId": 21,
                                "body": "This drops the lock before the write, so two writers can interleave.",
                                "createdAt": "2026-12-01T09:12:00Z",
                                "diffHunk": "@@ -1,3 +1,4 @@\n+    lock.release()",
                                "path": "src/app.py",
                                "originalLine": 12,
                                "author": {"login": "codex[bot]", "__typename": "Bot"},
                                "originalCommit": {"oid": "a" * 40},
                                "pullRequestReview": {"databaseId": 1001},
                            },
                            {
                                "databaseId": 22,
                                "body": "Fixed, thanks",
                                "createdAt": "2026-12-01T09:20:00Z",
                                "diffHunk": "",
                                "path": "src/app.py",
                                "originalLine": 12,
                                "author": {"login": "ada", "__typename": "User"},
                                "originalCommit": {"oid": "b" * 40},
                            },
                        ],
                    },
                }
            ],
        },
        "comments": {
            "totalCount": 2,
            "nodes": [
                {
                    "databaseId": 31,
                    "body": "LGTM",
                    "createdAt": "2026-12-01T09:30:00Z",
                    "author": {"login": "bob", "__typename": "User"},
                },
                {
                    "databaseId": 32,
                    "body": "thanks!",
                    "createdAt": "2026-12-01T09:31:00Z",
                    "author": {"login": "ada", "__typename": "User"},
                },
            ],
        },
    }
    n.update(over)
    return n


class FakeGraphQL:
    """Answers the collector's two queries from a list of nodes, newest first: the list of what there is (a page of 100)
    and the full fields of the pull requests asked for by number."""

    def __init__(self, nodes: list[dict[str, Any]]) -> None:
        self.nodes = nodes
        self.calls: list[dict[str, Any]] = []
        self.read: list[int] = []  # the pull requests whose full fields were asked for

    def __call__(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(variables)
        if asked := [int(n) for n in re.findall(r"pullRequest\(number: (\d+)\)", query)]:
            self.read += asked
            return {"repository": {f"p{n['number']}": n for n in self.nodes if n["number"] in asked}}
        start = int(variables["cursor"] or 0)
        return {
            "repository": {
                "pullRequests": {
                    "pageInfo": {"hasNextPage": start + 100 < len(self.nodes), "endCursor": str(start + 100)},
                    "nodes": [
                        {"number": n["number"], "updatedAt": n["updatedAt"]} for n in self.nodes[start : start + 100]
                    ],
                }
            }
        }


def test_features_ignore_lockfiles_and_count_tests() -> None:
    files = [
        features.FileChange("src/app.py", 20, 5),
        features.FileChange("tests/test_app.py", 10, 0, "ADDED"),
        features.FileChange("uv.lock", 400, 300),
    ]
    f = features.pr_features(files, title="x", body_chars=4, draft=False, commits=2, labels=["bug"], changed_files=3)
    assert f["lines"] == 35
    assert f["eligible_files"] == 2
    assert f["lock_or_generated_files"] == 1
    assert f["test_share"] == pytest.approx(10 / 35, abs=0.001)
    assert f["dominant_language"] == "python"
    assert f["added_files"] == 1
    assert not f["source_without_test"]


def test_features_of_nothing_are_zero() -> None:
    f = features.pr_features([], title="", body_chars=0, draft=True, commits=0, labels=[])
    assert f["lines"] == 0
    assert f["language_entropy"] == 0.0
    assert f["top_dir_share"] == 0.0
    assert f["draft"]


def test_collect_stores_items_and_skips_the_author_and_empty_reviews(db_session: Session) -> None:
    out = collect.collect_repo(db_session, FakeGraphQL([node(1)]), "ada/app")
    assert (out.prs, out.items) == (1, 3)
    pr = db_session.scalars(select(RdPr)).one()
    assert json.loads(pr.features_json)["lines"] == 35
    assert pr.author == "ada"
    assert not pr.truncated
    items = {(i.kind, i.github_id): i for i in db_session.scalars(select(RdItem))}
    assert set(items) == {
        ("review", 11),
        ("inline", 21),
        ("comment", 31),
    }  # the bare review, the author's reply and note are not items
    inline = items[("inline", 21)]
    assert inline.resolved
    assert inline.author_replied
    assert inline.replies == 1
    assert inline.reviewer_is_bot
    assert inline.github_review_id == 1001
    assert inline.path == "src/app.py"
    assert inline.line == 12


def test_collect_again_updates_outcomes_and_keeps_judgements(db_session: Session) -> None:
    gql = FakeGraphQL([node(1)])
    collect.collect_repo(db_session, gql, "ada/app")
    item = db_session.scalars(select(RdItem).where(RdItem.kind == "inline")).one()
    item.cls, item.valid = "finding", "yes"
    db_session.commit()
    changed = node(1, updated="2026-12-02T10:00:00Z")
    changed["reviewThreads"]["nodes"][0]["isResolved"] = False
    collect.collect_repo(db_session, FakeGraphQL([changed]), "ada/app", full=True)
    again = db_session.scalars(select(RdItem).where(RdItem.kind == "inline")).one()
    assert not again.resolved
    assert again.cls == "finding"
    assert again.valid == "yes"
    assert len(db_session.scalars(select(RdItem)).all()) == 3


def test_a_finding_whose_anchor_is_read_again_differently_is_looked_at_again(db_session: Session) -> None:
    collect.collect_repo(db_session, FakeGraphQL([node(1)]), "ada/app")
    it = db_session.scalars(select(RdItem).where(RdItem.kind == "inline")).first()
    assert it is not None
    it.acted, it.acted_head = "none", "a" * 40
    db_session.flush()
    collect.collect_repo(db_session, FakeGraphQL([node(1)]), "ada/app", full=True)
    assert (it.acted, it.acted_head) == ("none", "a" * 40)  # the same anchor: the answer stands
    it.original_line = None  # as a row kept before the line was stored
    collect.collect_repo(db_session, FakeGraphQL([node(1)]), "ada/app", full=True)
    assert (it.original_line, it.acted, it.acted_head) == (12, "", "")


def test_collect_reads_only_what_is_new_or_changed(db_session: Session) -> None:
    nodes = [node(i, updated=f"2026-12-{20 - i:02d}T10:00:00Z") for i in range(1, 16)]  # 12-19 down to 12-05
    gql = FakeGraphQL(nodes)
    collect.collect_repo(db_session, gql, "ada/app")
    assert len(db_session.scalars(select(RdPr)).all()) == 15
    assert len(gql.calls) == 3  # one list, then the fifteen in two batches
    sync = db_session.scalars(select(RdSync)).one()
    assert sync.through.isoformat().startswith("2026-12-19")
    # nothing changed: the list alone, and nothing older than the refresh window is taken for new
    gql2 = FakeGraphQL([*nodes, node(99, updated="2026-10-01T10:00:00Z")])
    assert collect.collect_repo(db_session, gql2, "ada/app").prs == 0
    assert gql2.read == []
    assert len(gql2.calls) == 1
    gql3 = FakeGraphQL([node(3, updated="2026-12-21T10:00:00Z"), *nodes[:2], *nodes[3:]])
    assert collect.collect_repo(db_session, gql3, "ada/app").prs == 1
    assert gql3.read == [3]


def test_collect_reads_stale_ones_again_within_the_runs_allowance(db_session: Session) -> None:
    nodes = [node(i, updated=f"2026-12-{20 - i:02d}T10:00:00Z") for i in range(1, 6)]
    collect.collect_repo(db_session, FakeGraphQL(nodes), "ada/app")
    for pr in db_session.scalars(select(RdPr)):
        pr.collected -= collect.STALE * 2
    db_session.commit()
    left = [3]
    gql = FakeGraphQL(nodes)
    assert collect.collect_repo(db_session, gql, "ada/app", reread=left).prs == 3
    assert (gql.read, left) == ([1, 2, 3], [0])


def test_collect_marks_a_cut_connection_truncated(db_session: Session) -> None:
    n = node(1)
    n["comments"]["totalCount"] = 250
    collect.collect_repo(db_session, FakeGraphQL([n]), "ada/app")
    assert db_session.scalars(select(RdPr)).one().truncated


@pytest.mark.parametrize(
    ("body", "reviewer", "bot", "kind", "want"),
    [
        ("Review skipped: rate limit reached", "coderabbitai", True, "review", "skipped"),
        ("Looks good to me", "bob", False, "comment", "no_issues"),
        (
            "<!-- This is an auto-generated comment: summarize by coderabbit.ai -->\n## Walkthrough",
            "coderabbitai",
            True,
            "comment",
            "summary",
        ),
        ("bump", "dependabot[bot]", True, "comment", "chatter"),
        (
            "<!-- codex-pull-request-review-summary -->\n<!-- codex-review-state:v1 {} -->",
            "chatgpt-codex-connector",
            True,
            "comment",
            "summary",
        ),
        (
            "<!-- codex-review-receipt:v1 -->\n\nCodex Review: Didn't find any major issues. :tada:",
            "chatgpt-codex-connector",
            True,
            "comment",
            "no_issues",
        ),
        (
            "Codex Review: Didn't find any major issues.\n\n" + "A real finding follows here. " * 20,
            "chatgpt-codex-connector",
            True,
            "comment",
            None,
        ),
        (
            "<!-- codex-review-receipt:v1 -->\n\n### 💡 Codex Review\n\nHere are some automated review suggestions",
            "chatgpt-codex-connector",
            True,
            "review",
            "summary",
        ),
        (
            "<!-- cubic:review-summary:start -->\n**3 issues found** across 2 files",
            "cubic-dev-ai",
            True,
            "review",
            "summary",
        ),
        ("<!-- greptile_summary -->\n<h3>Confidence Score: 4/5</h3>", "greptile-apps", True, "comment", "summary"),
        ("👋 Jules, reporting for duty! I'm here to lend a hand", "google-labs-jules", True, "comment", "summary"),
        (
            "<!-- coderabbit-ai-generated:v1 -->\n<!-- This is an auto-generated reply by CodeRabbit -->",
            "coderabbitai",
            True,
            "comment",
            "summary",
        ),
        (
            "<!-- codex-code-review-finding:v1 -->\n### 💡 Codex Review\n\nThe lock is released too early.",
            "chatgpt-codex-connector",
            True,
            "review",
            None,
        ),
        ("  ", "bob", False, "comment", "chatter"),
        ("This drops the lock before the write.", "codex[bot]", True, "inline", None),
        ("LGTM, except the retry loop never sleeps.", "bob", False, "comment", None),
        ("This exceeds the limit of the buffer and misses a rate limit check.", "bob", False, "comment", None),
        ("Possible SQL injection here", "snyk-bot", True, "comment", None),
        ("Skipped because rate limit: this function should check for None.", "bob", False, "inline", None),
    ],
)
def test_rules_settle_only_the_unmistakable(body: str, reviewer: str, bot: bool, kind: str, want: str | None) -> None:
    import datetime

    it = RdItem(
        pr_id=1,
        kind=kind,
        github_id=1,
        reviewer=reviewer,
        reviewer_is_bot=bot,
        created=datetime.datetime.now(datetime.UTC),
        body=body,
    )
    got = triage.rule_class(it)
    assert (got[0] if got else None) == want


def test_parse_verdict_accepts_the_shape_and_refuses_the_rest() -> None:
    v = triage.parse_verdict(
        'ok {"cls": "finding", "severity": "high", "category": "concurrency", "valid": "yes", "findings": 2, "reason": "r"} done'
    )
    assert (v.cls, v.severity, v.valid, v.findings) == ("finding", "high", "yes", 2)
    assert triage.parse_verdict('{"cls": "skipped", "reason": "limit"}').severity == ""
    good = '"category": "style", "valid": "unclear", "findings": 1'
    for bad, why in (
        ("no json", "no JSON"),
        ('{"cls": "poem"}', "unknown class"),
        ("{broken}", "not valid JSON"),
        ("[1, 2]", "no JSON object"),
        ('{"x": 1} {"cls": "finding"}', "not valid JSON"),
        ('{"cls": "finding", "severity": "urgent", ' + good + "}", "severity"),
        ('{"cls": "finding", "severity": "low", "category": "style", "valid": "maybe", "findings": 1}', "valid"),
        ('{"cls": "finding", "severity": "low", "category": "vibes", "valid": "yes", "findings": 1}', "category"),
        ('{"cls": "finding", "severity": "low", "category": "style", "valid": "yes", "findings": "x"}', "findings"),
        ('{"cls": "finding", "severity": "low", "category": "style", "valid": "yes", "findings": 0}', "findings"),
    ):
        with pytest.raises(ValueError, match=why):
            triage.parse_verdict(bad)


class FakeModel:
    """Answers each screening call by what its text says; a call whose text names `down` is an infrastructure failure."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        text = str(req.messages[0]["content"])
        self.asked.append(text)
        if "down" in text:
            raise llm.LlmInfrastructureError("service down")
        if "garbled" in text:
            return llm.LlmResponse(text="I think this is fine")
        if "lock" in text:
            return llm.LlmResponse(
                text='{"cls": "finding", "severity": "high", "category": "concurrency", "valid": "unclear", "findings": 1, "reason": "race"}',
                resolved_model="muse-ember-1.1-api",
            )
        return llm.LlmResponse(text='{"cls": "praise", "reason": "thanks"}', resolved_model="muse-ember-1.1-api")

    def submit_async(self, req: llm.LlmRequest) -> int:  # the protocol's other halves, unused here
        raise NotImplementedError

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        raise NotImplementedError


def test_judge_commits_before_the_model_calls_and_after_each_result(db_session: Session) -> None:
    """The server ends an idle transaction and a model call takes a minute: the reads are committed before the first call
    and every result is committed as it arrives, so none stays open while a call runs."""
    collect.collect_repo(db_session, FakeGraphQL([node(1)]), "ada/app")
    pr = db_session.scalars(select(RdPr)).one()
    db_session.add(
        RdItem(
            pr_id=pr.id,
            kind="comment",
            github_id=77,
            reviewer="bob",
            reviewer_is_bot=False,
            created=datetime.datetime.now(datetime.UTC),
            body="a second unsettled item",
        )
    )
    db_session.commit()
    log: list[str] = []

    class Watching(FakeModel):
        def complete(self, req: Any) -> Any:
            log.append("call")
            return super().complete(req)

    triage.apply_rules(db_session)
    event.listen(db_session, "after_commit", lambda _s: log.append("commit"))
    judged, failed = triage.judge(db_session, Watching(), model="m", workers=1)
    assert log[0] == "commit"
    assert log.count("call") >= 2
    stamps = [i.judged for i in db_session.scalars(select(RdItem)) if i.judged]
    assert len(stamps) >= 2
    assert len(set(stamps)) == len(stamps)  # each verdict is stamped when it arrives, not once for the run
    assert log.count("commit") >= judged + failed + 1


def test_judge_records_verdicts_errors_and_leaves_infrastructure_failures(db_session: Session) -> None:
    collect.collect_repo(db_session, FakeGraphQL([node(1)]), "ada/app")
    pr = db_session.scalars(select(RdPr)).one()
    import datetime

    for gid, body in ((41, "garbled answer please"), (42, "service down text"), (43, "nice work!")):
        db_session.add(
            RdItem(
                pr_id=pr.id,
                kind="comment",
                github_id=gid,
                reviewer="bob",
                reviewer_is_bot=False,
                created=datetime.datetime.now(datetime.UTC),
                body=body,
            )
        )
    db_session.commit()
    assert triage.apply_rules(db_session) == 2  # the skipped review and the LGTM
    model = FakeModel()
    judged, failed = triage.judge(db_session, model, model="muse-ember-1.1-api", workers=3)
    assert (judged, failed) == (2, 1)
    by = {i.github_id: i for i in db_session.scalars(select(RdItem))}
    assert by[21].cls == "finding"
    assert by[21].severity == "high"
    assert by[21].judged_by == "muse-ember-1.1-api"
    assert by[41].cls == "error"
    assert "no JSON" in by[41].judge_json
    assert by[42].cls == ""
    assert by[42].judged is None
    assert by[43].cls == "praise"
    again, _ = triage.judge(db_session, FakeModel(), model="m")  # only the one left
    assert again == 0  # the infrastructure failure fails again, and the error row is left alone
    retried, _ = triage.judge(db_session, FakeModel(), model="m", retry_errors=True)
    assert retried == 0  # "garbled" still garbled; nothing newly judged


def test_item_prompt_hides_the_thread_outcome(db_session: Session) -> None:
    collect.collect_repo(db_session, FakeGraphQL([node(1)]), "ada/app")
    pr = db_session.scalars(select(RdPr)).one()
    it = db_session.scalars(select(RdItem).where(RdItem.kind == "inline")).one()
    text = triage.item_prompt(it, pr)
    assert "src/app.py:12" in text
    assert "lock.release()" in text
    assert "resolved" not in text.lower().replace("thread", "")  # validity is judged without what became of the thread
    assert "author_replied" not in text
