"""The gateway's own answers, under `/_local/`: what agents ask for most, read in bulk with GraphQL and held for everyone.

    /_local/repos[?q=text&fresh=1]        every repository of the account, with its metadata (held an hour)
    /_local/repos/{owner}/{name}          one of them
    /_local/prs[?repo=owner/name]         open pull requests with their CI and review state (30 s)
    /_local/pr?ref=owner/name%23N&...     several pull requests in one query: checks by name, reviews, open threads (15 s)
      &wait=checks[&timeout=540]          ...answered when none of their checks is still running

`fresh=1` reads again whatever the age."""

import datetime
import json
import re
import threading
import time
from collections.abc import Callable
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

REPOS_TTL = 3600.0
PRS_TTL = 30.0
ALL_PRS_TTL = 120.0  # every repository: several pages, so held longer
PR_TTL = 15.0
POLL = 30.0  # how often a waiting request looks again
MAX_WAIT = 900.0
NEW_HEAD = 300.0  # a head younger than this with no checks may not have started them yet

# query, variables -> the answer's `data`; raises `Refused` when GitHub or the reserve says no
Graphql = Callable[[str, dict[str, Any]], dict[str, Any]]

_REPOS = """
query($cursor: String) {
  viewer { repositories(first: 100, after: $cursor, ownerAffiliations: OWNER, orderBy: {field: PUSHED_AT, direction: DESC}) {
    pageInfo { hasNextPage endCursor }
    nodes {
      nameWithOwner description url isPrivate isArchived isFork pushedAt updatedAt diskUsage
      defaultBranchRef { name } primaryLanguage { name }
      repositoryTopics(first: 10) { nodes { topic { name } } }
    }
  } }
}
"""

_PR_SUMMARY = """
number title url state isDraft updatedAt mergeable reviewDecision headRefName headRefOid baseRefName
author { login }
repository { nameWithOwner }
commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
"""

_PRS = (
    "query($q: String!, $cursor: String) { search(query: $q, type: ISSUE, first: 50, after: $cursor) "
    "{ pageInfo { hasNextPage endCursor } nodes { ... on PullRequest {" + _PR_SUMMARY + "} } } }"
)

_PR_FULL = (
    _PR_SUMMARY.replace("commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }", "")
    + """
body mergeStateStatus merged
commits(last: 1) { nodes { commit { committedDate statusCheckRollup { state contexts(first: 100) { nodes {
  __typename
  ... on CheckRun { name status conclusion detailsUrl }
  ... on StatusContext { context state targetUrl }
} } } } } }
reviews(last: 20) { nodes { author { login } state body submittedAt } }
reviewThreads(first: 100) { nodes { isResolved isOutdated path line comments(first: 10) { nodes { databaseId author { login } body } } } }
comments(last: 20) { nodes { author { login } body createdAt } }
"""
)


class Refused(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def obj(value: Any) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def nodes(value: Any) -> list[dict[str, Any]]:
    """The `nodes` of a GraphQL connection."""
    return [obj(n) for n in cast(list[Any], obj(value).get("nodes") or []) if n]


def rollup_of(node: dict[str, Any]) -> dict[str, Any]:
    commits = nodes(node.get("commits"))
    return obj(obj(commits[0].get("commit") if commits else None).get("statusCheckRollup"))


def summary(node: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "repo": obj(node.get("repository")).get("nameWithOwner"),
        "author": obj(node.get("author")).get("login"),
        "ci": rollup_of(node).get("state"),
    }
    out.update({k: v for k, v in node.items() if k not in ("repository", "author", "commits")})
    return out


def full(node: dict[str, Any]) -> dict[str, Any]:
    out = summary(node)
    checks: list[dict[str, Any]] = []
    for c in nodes(rollup_of(node).get("contexts")):
        if c.get("__typename") == "CheckRun":
            done = c.get("status") == "COMPLETED"
            checks.append(
                {
                    "name": c.get("name"),
                    "result": c.get("conclusion") if done else "PENDING",
                    "url": c.get("detailsUrl"),
                }
            )
        else:
            checks.append({"name": c.get("context"), "result": c.get("state"), "url": c.get("targetUrl")})
    out["checks"] = checks
    commits = nodes(node.get("commits"))
    out["committedDate"] = obj(commits[0].get("commit") if commits else None).get("committedDate")
    out["reviews"] = nodes(out.get("reviews"))
    out["comments"] = nodes(out.get("comments"))
    out["openThreads"] = [t for t in nodes(out.pop("reviewThreads", None)) if not t.get("isResolved")]
    return out


def pending(prs: list[dict[str, Any]]) -> bool:
    """Whether a check is still to finish. A new head has none for a few seconds, which the caller allows for."""
    return any(
        p.get("state") == "OPEN" and any(c["result"] in ("PENDING", "EXPECTED") for c in p["checks"]) for p in prs
    )


def new_head(pr: dict[str, Any], now: float) -> bool:
    try:
        at = datetime.datetime.fromisoformat(str(pr.get("committedDate")))
    except ValueError:
        return False
    return now - at.timestamp() < NEW_HEAD


class LocalApi:
    def __init__(self, clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep) -> None:
        self.clock, self.sleep = clock, sleep
        self.held: dict[str, tuple[float, int, Any]] = {}  # key -> when read, at which write generation, value
        self.locks: dict[str, threading.Lock] = {}
        self.lock = threading.Lock()

    def cached(self, key: str, ttl: float, generation: int, read: Callable[[], Any], fresh: bool) -> tuple[Any, float]:
        """The value and its age, read by one caller at a time. A write through the gateway (`generation`) ages it at once,
        except the repository list, which hardly ever changes by one."""
        with self.lock:
            one = self.locks.setdefault(key, threading.Lock())
        with one:
            have = self.held.get(key)
            now = self.clock()
            if have and not fresh and now - have[0] < ttl and (ttl >= REPOS_TTL or have[1] == generation):
                return have[2], now - have[0]
            value = read()
            if len(self.held) > 2000:
                self.held.clear()
                with self.lock:  # one in use stays: its holder is about to store under it
                    self.locks = {k: v for k, v in self.locks.items() if v.locked()}
            self.held[key] = (now, generation, value)
            return value, 0.0

    def repos(self, graphql: Graphql) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        cursor = None
        for _ in range(30):
            conn = graphql(_REPOS, {"cursor": cursor})["viewer"]["repositories"]
            for n in nodes(conn):
                n["defaultBranch"] = obj(n.pop("defaultBranchRef", None)).get("name")
                n["language"] = obj(n.pop("primaryLanguage", None)).get("name")
                n["topics"] = [obj(t.get("topic")).get("name") for t in nodes(n.pop("repositoryTopics", None))]
                out.append(n)
            if not conn["pageInfo"]["hasNextPage"]:
                break
            cursor = conn["pageInfo"]["endCursor"]
        return out

    def open_prs(self, graphql: Graphql, repo: str) -> list[dict[str, Any]]:
        q = f"is:pr is:open archived:false sort:updated-desc {f'repo:{repo}' if repo else 'user:@me'}"
        out: list[dict[str, Any]] = []
        cursor = None
        for _ in range(10):
            found = graphql(_PRS, {"q": q, "cursor": cursor})["search"]
            out += [summary(n) for n in nodes(found)]
            if not found["pageInfo"]["hasNextPage"]:
                break
            cursor = found["pageInfo"]["endCursor"]
        return out

    def some_prs(self, graphql: Graphql, refs: list[tuple[str, str, int]]) -> list[dict[str, Any]]:
        parts = "\n".join(
            f"p{i}: repository(owner: {json.dumps(o)}, name: {json.dumps(n)}) {{ pullRequest(number: {num}) {{{_PR_FULL}}} }}"
            for i, (o, n, num) in enumerate(refs)
        )
        data = graphql("query {\n" + parts + "\n}", {})
        out: list[dict[str, Any]] = []
        for i, (o, n, num) in enumerate(refs):
            node = obj(obj(data.get(f"p{i}")).get("pullRequest"))
            out.append(full(node) if node else {"repo": f"{o}/{n}", "number": num, "error": "not found", "checks": []})
        return out

    def handle(self, path: str, who: str, graphql: Graphql, generation: Callable[[], int]) -> tuple[int, Any]:
        url = urlsplit(path)
        args = parse_qs(url.query)
        fresh = args.get("fresh", ["0"])[0] == "1"
        parts = url.path.removeprefix("/_local/").strip("/").split("/")
        try:
            if parts[0] == "repos":
                repos, age = self.cached(f"{who} repos", REPOS_TTL, generation(), lambda: self.repos(graphql), fresh)
                if len(parts) == 3:
                    name = f"{parts[1]}/{parts[2]}".lower()
                    one = next((r for r in cast(list[Any], repos) if r["nameWithOwner"].lower() == name), None)
                    return (200, one) if one else (404, {"message": "no such repository of yours (try fresh=1)"})
                q = args.get("q", [""])[0].lower()
                found = [
                    r for r in cast(list[Any], repos) if q in f"{r['nameWithOwner']} {r['description'] or ''}".lower()
                ]
                return 200, {"age": round(age), "repos": found}
            if parts == ["prs"]:
                repo = args.get("repo", [""])[0]
                if repo and not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
                    return 400, {"message": "repo is owner/name"}
                prs, age = self.cached(
                    f"{who} prs {repo}",
                    PRS_TTL if repo else ALL_PRS_TTL,
                    generation(),
                    lambda: self.open_prs(graphql, repo),
                    fresh,
                )
                return 200, {"age": round(age), "prs": prs}
            if parts == ["pr"]:
                return self.wait_pr(args, who, graphql, generation, fresh)
        except Refused as e:
            return e.status, {"message": str(e)}
        return 404, {"message": "see docs/github-gateway.md for the /_local/ paths"}

    def wait_pr(
        self,
        args: dict[str, list[str]],
        who: str,
        graphql: Graphql,
        generation: Callable[[], int],
        fresh: bool,
    ) -> tuple[int, Any]:
        refs: list[tuple[str, str, int]] = []
        for ref in args.get("ref", []):
            m = re.fullmatch(r"([\w.-]+)/([\w.-]+)#(\d+)", ref)
            if not m:
                return 400, {"message": f"ref is owner/name#number, not {ref!r}"}
            refs.append((m[1], m[2], int(m[3])))
        if not 1 <= len(refs) <= 20:
            return 400, {"message": "give 1 to 20 ref=owner/name%23number"}
        wait = args.get("wait", [""])[0] == "checks"
        try:
            timeout = min(float(args.get("timeout", ["540"])[0]), MAX_WAIT)
        except ValueError:
            return 400, {"message": "timeout is seconds"}
        started = self.clock()
        key = f"{who} pr {refs}"
        first = True
        while True:
            prs, age = self.cached(key, PR_TTL, generation(), lambda: self.some_prs(graphql, refs), fresh and first)
            # a head just pushed has no checks yet: give them a moment to appear before calling it done
            unstarted = first and any(
                p.get("state") == "OPEN" and not p["checks"] and new_head(p, self.clock()) for p in prs
            )
            left = timeout - (self.clock() - started)
            if not wait or left <= 0 or not (pending(prs) or unstarted):
                return 200, {"age": round(age), "pending": pending(prs), "prs": prs}
            first = False
            self.sleep(min(POLL, left))
