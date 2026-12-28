"""Collecting pull requests and every review of them from GitHub into the review data store.

One GraphQL query reads a page of pull requests with their files, reviews, review threads and conversation comments, so
the whole history of an account is a few hundred calls rather than thousands. Pull requests come newest-updated first
and the walk of a repository stops at the first one already read (`RdSync.through`), so a timer run costs one call per
repository that has not changed. A pull request is always re-read whole (its threads change under it: resolved,
outdated, answered), and its items are upserted by GitHub id, so rereading is safe and keeps the outcome columns
current. Reviewer text is data, never instructions: nothing here feeds a model."""

import datetime
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.models import RdItem, RdPr, RdSync
from strataagent.reviewdata import enrich, features
from strataagent.reviewdata.features import FileChange, as_dict, pr_features

PAGE = 10  # pull requests per query: each carries up to 100 files, reviews, threads and comments
ANCHOR = (
    "commit_sha",
    "path",
    "original_line",
    "original_start_line",
    "anchor_side",
)  # what `acted` reads a finding by
MAX_BODY = 20_000
# A thread's outcome (resolved, answered) can change without the pull request's own `updatedAt` moving, so a walk reads this far
# back past what it has already seen: recent pull requests are refreshed on every run, older ones are left as they are.
REFRESH = datetime.timedelta(days=14)

_PR_FIELDS = """
number title state isDraft createdAt mergedAt closedAt updatedAt baseRefName headRefOid
additions deletions changedFiles bodyText body headRefName isCrossRepository authorAssociation locked
author { login __typename }
milestone { title }
assignees { totalCount }
reviewRequests { totalCount }
closingIssuesReferences { totalCount }
forcePushes: timelineItems(itemTypes: [HEAD_REF_FORCE_PUSHED_EVENT]) { totalCount }
labels(first: 30) { nodes { name } }
commits(first: 100) {
  totalCount
  nodes { commit { message committedDate parents { totalCount } author { user { login } } } }
}
lastCommit: commits(last: 1) {
  nodes { commit { statusCheckRollup { state contexts(first: 100) { totalCount nodes {
    __typename
    ... on CheckRun { conclusion status }
    ... on StatusContext { state }
  } } } } }
}
files(first: 100) { totalCount nodes { path additions deletions changeType } }
reviews(first: 100) {
  totalCount
  nodes { databaseId state body submittedAt commit { oid } author { login __typename } }
}
reviewThreads(first: 100) {
  totalCount
  nodes {
    isResolved isOutdated path line originalLine originalStartLine diffSide
    comments(first: 30) {
      totalCount
      nodes {
        databaseId body createdAt diffHunk path originalLine
        author { login __typename }
        originalCommit { oid }
        pullRequestReview { databaseId }
      }
    }
    lastComments: comments(last: 10) { nodes { author { login } } }
  }
}
comments(first: 100) {
  totalCount
  nodes { databaseId body createdAt author { login __typename } }
}
"""

# One pull request by number.
_QUERY_ONE = (
    """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
"""
    + _PR_FIELDS
    + """
    }
  }
}
"""
)


def _ts(text: str | None) -> datetime.datetime | None:
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None


def _aware(t: datetime.datetime) -> datetime.datetime:
    """SQLite hands back naive datetimes; they were stored as UTC."""
    return t if t.tzinfo else t.replace(tzinfo=datetime.UTC)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _actor(node: dict[str, Any] | None) -> tuple[str, bool]:
    a = node or {}
    login = str(a.get("login") or "ghost")
    return login, a.get("__typename") == "Bot" or login.endswith("[bot]")


def _oid(node: dict[str, Any]) -> str:
    """A commit's id from an `{oid}` object, else empty."""
    return str((node or {}).get("oid") or "")


def _nodes(conn: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [cast(dict[str, Any], n) for n in cast(list[Any], (conn or {}).get("nodes") or []) if n]


def _total(conn: dict[str, Any] | None) -> int:
    return int((conn or {}).get("totalCount") or 0)


@dataclass
class Counts:
    prs: int = 0
    items: int = 0
    repos: int = 0


def _process(node: dict[str, Any]) -> dict[str, Any]:
    """The raw process facts of a pull request, as read (`contextfeatures.process_features` turns them into numbers)."""
    last = _nodes(node.get("lastCommit"))
    rollup = as_dict(as_dict(last[0].get("commit")).get("statusCheckRollup")) if last else {}
    ctx = _nodes(rollup.get("contexts"))
    bad = ("FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "STARTUP_FAILURE", "ACTION_REQUIRED")

    def outcome(c: dict[str, Any]) -> str:
        return str(c.get("conclusion") or c.get("state") or c.get("status") or "").upper()

    return {
        "body": str(node.get("body") or "")[:20_000],
        "files": [
            [str(f["path"]), int(f["additions"]), int(f["deletions"]), str(f.get("changeType") or "MODIFIED")]
            for f in _nodes(node.get("files"))
        ],
        "branch": str(node.get("headRefName") or ""),
        "cross_repository": bool(node.get("isCrossRepository")),
        "association": str(node.get("authorAssociation") or ""),
        "locked": bool(node.get("locked")),
        "milestone": str(as_dict(node.get("milestone")).get("title") or ""),
        "assignees": _total(node.get("assignees")),
        "review_requests": _total(node.get("reviewRequests")),
        "closing_issues": _total(node.get("closingIssuesReferences")),
        "force_pushes": _total(node.get("forcePushes")),
        "commit_list": [
            {
                "message": str(as_dict(c.get("commit")).get("message") or "")[:500],
                "date": as_dict(c.get("commit")).get("committedDate"),
                "parents": _total(as_dict(as_dict(c.get("commit")).get("parents"))),
                "author": str(as_dict(as_dict(as_dict(c.get("commit")).get("author")).get("user")).get("login") or ""),
            }
            for c in _nodes(node.get("commits"))
            if c.get("commit")
        ],
        "checks": {
            "state": str(rollup.get("state") or ""),
            "total": _total(rollup.get("contexts")),
            "failed": sum(1 for c in ctx if outcome(c) in bad),
            "pending": sum(
                1 for c in ctx if outcome(c) in ("PENDING", "IN_PROGRESS", "QUEUED", "EXPECTED", "WAITING", "REQUESTED")
            ),
            "success": sum(1 for c in ctx if outcome(c) in ("SUCCESS", "NEUTRAL", "SKIPPED", "COMPLETED")),
        },
    }


def store_pr(s: Session, repo: str, node: dict[str, Any], *, compute: bool = True) -> tuple[RdPr, int]:
    """Upsert one pull request (from the query above) and all its items. Returns the row and how many items it has."""
    number = int(node["number"])
    author, author_bot = _actor(node.get("author"))
    labels = [str(n["name"]) for n in _nodes(node.get("labels"))]
    files = [
        FileChange(str(f["path"]), int(f["additions"]), int(f["deletions"]), str(f.get("changeType") or "MODIFIED"))
        for f in _nodes(node.get("files"))
    ]
    body = str(node.get("bodyText") or "")
    feat = pr_features(
        files,
        title=str(node["title"]),
        body_chars=len(body),
        draft=bool(node["isDraft"]),
        commits=_total(node.get("commits")),
        labels=labels,
        changed_files=int(node["changedFiles"]),
    )
    truncated = any(
        _total(node.get(k)) > len(_nodes(node.get(k))) for k in ("files", "reviews", "reviewThreads", "comments")
    )
    process = _process(node)
    fields: dict[str, Any] = {
        "process_json": json.dumps(process, sort_keys=True),
        "title": str(node["title"]),
        "author": author,
        "author_is_bot": author_bot,
        "state": str(node["state"]),
        "draft": bool(node["isDraft"]),
        "created": _ts(node["createdAt"]),
        "head_sha": str(node["headRefOid"]),
        "base_ref": str(node["baseRefName"]),
        "additions": int(node["additions"]),
        "deletions": int(node["deletions"]),
        "changed_files": int(node["changedFiles"]),
        "commits": _total(node.get("commits")),
        "body_chars": len(body),
        "labels_json": json.dumps(labels),
        "features_json": json.dumps(feat, sort_keys=True),
        "features_version": features.VERSION,
        "github_updated": _ts(node["updatedAt"]),
        "collected": _now(),
        "merged_at": _ts(node.get("mergedAt")),
        "closed_at": _ts(node.get("closedAt")),
        "truncated": truncated,
    }
    pr = s.scalars(select(RdPr).where(RdPr.repo == repo, RdPr.number == number)).one_or_none()
    if pr is None:
        pr = RdPr(repo=repo, number=number, **fields)
        s.add(pr)
        s.flush()
    else:
        if pr.head_sha != fields["head_sha"]:
            pr.files_fetched = False  # a push: the stored patches are of an older head
        for k, v in fields.items():
            setattr(pr, k, v)
    existing = {(i.kind, i.github_id): i for i in s.scalars(select(RdItem).where(RdItem.pr_id == pr.id))}
    n = 0

    def put(kind: str, github_id: int, **v: Any) -> None:
        nonlocal n
        n += 1
        row = existing.get((kind, github_id))
        if row is None:
            s.add(RdItem(pr_id=pr.id, kind=kind, github_id=github_id, **v))
            return
        if any(k in v and getattr(row, k) != v[k] for k in ANCHOR):
            row.acted = row.acted_head = (
                ""  # read against another anchor (a row kept before these were stored): look again
            )
        for k, val in v.items():  # the thread outcome and the text may change; what a model decided stays
            setattr(row, k, val)

    for r in _nodes(node.get("reviews")):
        who, bot = _actor(r.get("author"))
        text = str(r.get("body") or "").strip()
        if who == author or not r.get("databaseId") or (not text and r.get("state") in ("COMMENTED", "DISMISSED")):
            continue  # a bare "commented" review is only the container of its inline threads
        put(
            "review",
            int(r["databaseId"]),
            reviewer=who,
            reviewer_is_bot=bot,
            created=_ts(r.get("submittedAt")) or pr.created,
            body=text[:MAX_BODY],
            commit_sha=_oid(r.get("commit") or {}),
            review_state=str(r.get("state") or ""),
        )
    for t in _nodes(node.get("reviewThreads")):
        comments = _nodes(t.get("comments"))
        if not comments or not comments[0].get("databaseId"):
            continue
        root = comments[0]
        who, bot = _actor(root.get("author"))
        if who == author:
            continue  # the author starting a thread is a note to reviewers, not a review
        later = comments[1:]
        put(
            "inline",
            int(root["databaseId"]),
            reviewer=who,
            reviewer_is_bot=bot,
            created=_ts(root.get("createdAt")) or pr.created,
            body=str(root.get("body") or "")[:MAX_BODY],
            commit_sha=_oid(root.get("originalCommit") or {}),
            github_review_id=as_dict(root.get("pullRequestReview")).get("databaseId"),
            path=str(t.get("path") or root.get("path") or ""),
            line=t.get("line") or t.get("originalLine") or root.get("originalLine"),
            original_line=t.get("originalLine") or root.get("originalLine"),
            original_start_line=t.get("originalStartLine"),
            anchor_side=str(t.get("diffSide") or ""),
            diff_hunk=str(root.get("diffHunk") or "")[:4000],
            resolved=bool(t.get("isResolved")),
            outdated=bool(t.get("isOutdated")),
            replies=max(len(later), _total(t.get("comments")) - 1),
            author_replied=any(_actor(c.get("author"))[0] == author for c in [*later, *_nodes(t.get("lastComments"))]),
        )
    for c in _nodes(node.get("comments")):
        who, bot = _actor(c.get("author"))
        if who == author or not c.get("databaseId"):
            continue
        put(
            "comment",
            int(c["databaseId"]),
            reviewer=who,
            reviewer_is_bot=bot,
            created=_ts(c.get("createdAt")) or pr.created,
            body=str(c.get("body") or "")[:MAX_BODY],
        )
    if compute:  # the full record from what is stored; patches and repository facts join it once fetched
        enrich.recompute(s, pr)
    return pr, n


# A thread can be resolved and a check can finish without the pull request's `updatedAt` moving, so one read more than this long
# ago is read again while it is inside the `REFRESH` window, at most `REREAD` of them a run.
STALE = datetime.timedelta(hours=24)
REREAD = 150

# What has changed is asked first, for 1 point a hundred pull requests; the full fields cost about 2 points a pull request.
_LIST = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(first: 100, after: $cursor, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes { number updatedAt }
    }
  }
}
"""


def _query_some(numbers: list[int]) -> str:
    aliases = "\n".join(f"p{n}: pullRequest(number: {n}) {{ {_PR_FIELDS} }}" for n in numbers)
    return (
        "query($owner: String!, $name: String!) {\n  repository(owner: $owner, name: $name) {\n"
        + aliases
        + "\n  }\n}\n"
    )


def collect_repo(
    s: Session,
    graphql: Callable[[str, dict[str, Any]], dict[str, Any]],
    repo: str,
    *,
    full: bool = False,
    max_pages: int = 400,
    ok: Callable[[], bool] | None = None,
    reread: list[int] | None = None,
) -> Counts:
    """Read the pull requests of `repo` that are new or have changed since they were stored (all of them with `full`).

    `reread` is the run's remaining allowance of unchanged ones to read again (`STALE`), shared between repositories."""
    owner, _, name = repo.partition("/")
    reread = [REREAD] if reread is None else reread
    sync = s.scalars(select(RdSync).where(RdSync.repo == repo)).one_or_none()
    through = None if full or sync is None else _aware(sync.through) - REFRESH
    stored = {
        number: (_aware(updated), _aware(collected))
        for number, updated, collected in s.execute(
            select(RdPr.number, RdPr.github_updated, RdPr.collected).where(RdPr.repo == repo)
        )
    }
    out = Counts(repos=1)
    cursor: str | None = None
    newest: datetime.datetime | None = None
    done = False
    wanted: list[int] = []
    for _ in range(max_pages):
        if ok is not None and not ok():  # out of allowance: no watermark, the next run walks again
            break
        data = graphql(_LIST, {"owner": owner, "name": name, "cursor": cursor})
        if not data.get(
            "repository"
        ):  # not readable (renamed, deleted, no access): no watermark, the caller reports it
            raise RuntimeError(f"{repo} is not readable with this token")
        conn = as_dict(as_dict(data.get("repository")).get("pullRequests"))
        for node in _nodes(conn):
            number, updated = int(node["number"]), cast(datetime.datetime, _ts(node["updatedAt"]))
            if through is not None and updated < through:
                done = True
                break
            newest = max(newest, updated) if newest else updated
            have = stored.get(number)
            if full or have is None or have[0] != updated:
                wanted.append(number)
            elif reread[0] > 0 and _now() - have[1] > STALE:
                reread[0] -= 1
                wanted.append(number)
        info = cast(dict[str, Any], conn.get("pageInfo") or {})
        if done or not info.get("hasNextPage"):
            done = True
            break
        cursor = str(info["endCursor"])
    touched: list[RdPr] = []
    for i in range(0, len(wanted), PAGE):
        if ok is not None and not ok():
            done = False
            break
        data = graphql(_query_some(wanted[i : i + PAGE]), {"owner": owner, "name": name})
        found = as_dict(data.get("repository"))
        for number in wanted[i : i + PAGE]:
            if node := as_dict(found.get(f"p{number}")):
                pr, n = store_pr(s, repo, node, compute=False)
                touched.append(pr)
                out.prs += 1
                out.items += n
        s.commit()  # a page at a time: an interrupted run keeps what it read, and `through` only moves at the end
    for pr in touched:  # newest-first means a pull request was stored before the older ones its history counts
        enrich.recompute(s, pr)
    s.commit()
    if done and newest is not None:
        if sync is None:
            s.add(RdSync(repo=repo, through=newest, updated=_now()))
        else:
            sync.through, sync.updated = max(_aware(sync.through), newest), _now()
        s.commit()
    elif done and sync is None:
        s.add(RdSync(repo=repo, through=_now(), updated=_now()))  # a repository with no pull requests
        s.commit()
    return out


def collect_one(
    s: Session, graphql: Callable[[str, dict[str, Any]], dict[str, Any]], repo: str, number: int
) -> RdPr | None:
    """Read one pull request (a review of ours is about to be logged against it) and store it."""
    owner, _, name = repo.partition("/")
    data = graphql(_QUERY_ONE, {"owner": owner, "name": name, "number": number})
    node = as_dict(as_dict(data.get("repository")).get("pullRequest"))
    if not node:
        return None
    pr, _ = store_pr(s, repo, node)
    s.commit()
    return pr
