"""The GitHub client the review uses."""

import logging
import os
import re
import shlex
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, cast
from urllib.parse import urlsplit

from strata_python.github import DEFAULT_API_URL, GitHub
from strata_python.http import HttpError

from strataagent import settings

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ThreadComment:
    """One comment inside a GitHub pull-request review thread."""

    id: int
    author: str
    body: str
    created_at: str = ""
    original_commit: str = ""
    diff_hunk: str = ""


@dataclass(frozen=True)
class ReviewThread:
    """One inline review thread on a pull request, including its GraphQL node id and resolved state."""

    id: str
    is_resolved: bool
    path: str
    line: int | None
    original_line: int | None
    comments: tuple[ThreadComment, ...] = field(default_factory=tuple)


_REVIEW_THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $cursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          isResolved
          path
          line
          originalLine
          comments(first: 50) {
            nodes {
              databaseId
              author { login }
              body
              createdAt
              diffHunk
              originalCommit { oid }
            }
          }
        }
      }
    }
  }
}
"""

_RESOLVE_THREAD_MUTATION = """
mutation($threadId: ID!) {
  resolveReviewThread(input: {threadId: $threadId}) {
    thread { id isResolved }
  }
}
"""


# A GitHub App's installation token lasts an hour; a review waiting on a slow model (or a queue of them) can run longer, and its last step
# (posting) then met "401 Bad credentials" after the whole review was paid for (strata-python #218, 2026-12-12). The token is asked for again
# from a command (the script that minted it) once it is this old.
TOKEN_MAX_AGE_S = 45 * 60
_TOKEN = re.compile(
    r"(?:gh[a-z]_|github_pat_)[A-Za-z0-9_.\-]{16,}|[A-Za-z0-9_\-]{20,}"
)  # what a GitHub token looks like: ghs_... / github_pat_... (an installation token has dots in it since December 2026, 380+ characters), or one plain word


def listening(url: str) -> bool:
    parts = urlsplit(url)
    try:
        with socket.create_connection((parts.hostname or "", parts.port or 80), timeout=1):
            return True
    except OSError:
        return False


class ReviewGitHub(GitHub):
    """strata-python's GitHub client plus the two reads polling many repositories needs (candidates to move upstream).

    With `STRATA_AGENT_GITHUB_TOKEN_COMMAND` set (a command that prints `<token> <login>`, the app-token script), the token is renewed
    when it is older than `TOKEN_MAX_AGE_S`, before the request that would have used it, so a long review never posts with an expired one.

    With the `github_gateway_url` setting, API requests go through the gateway while it is listening (git still goes to GitHub)."""

    def __init__(self, *args: Any, **kw: Any) -> None:
        super().__init__(*args, **kw)
        self._direct_url = self.api_url
        gateway = settings.github_gateway_url()
        if gateway and self.api_url == DEFAULT_API_URL:
            if listening(gateway):
                self.api_url = gateway.rstrip("/")
            else:
                log.warning("the GitHub gateway at %s is not listening: calling GitHub directly", gateway)
        self._token_command = os.environ.get("STRATA_AGENT_GITHUB_TOKEN_COMMAND", "")
        self._token_born = time.monotonic()
        self._token_lock = threading.Lock()

    def clone_url(self, repo: str) -> str:
        """git talks to GitHub itself: it costs no API allowance, and the gateway only speaks the API."""
        if self.api_url != self._direct_url and self._direct_url == DEFAULT_API_URL:
            return f"https://github.com/{repo}.git"
        return super().clone_url(repo)

    def _headers(self) -> dict[str, str]:
        self.fresh_token()
        return super()._headers()

    def fresh_token(self) -> str:
        """The token to use now, renewed first if it is old: what a `git fetch` reads (a checkout starts long after the last API call can be)."""
        if self._token_command and time.monotonic() - self._token_born > TOKEN_MAX_AGE_S:
            self._renew_token()
        return self.token

    def _renew_token(self) -> None:
        with self._token_lock:
            if time.monotonic() - self._token_born <= TOKEN_MAX_AGE_S:
                return  # another thread renewed it while this one waited
            try:
                out = subprocess.run(  # noqa: S603 - the owner's own command, from the environment
                    shlex.split(self._token_command), capture_output=True, text=True, timeout=60, check=True
                ).stdout.split()
            except (OSError, ValueError, subprocess.SubprocessError) as e:  # ValueError: a command that does not parse
                log.warning(
                    "could not renew the GitHub token: %s", e
                )  # the old one may still work: carry on, and try again in a minute
                self._token_born = time.monotonic() - TOKEN_MAX_AGE_S + 60
                return
            if out and _TOKEN.fullmatch(out[0]):
                self.token = out[0]
                self._token_born = time.monotonic()
            else:  # an exit 0 that printed something else is not a token: keep the old one and try again in a minute
                log.warning("the GitHub token command printed no token")
                self._token_born = time.monotonic() - TOKEN_MAX_AGE_S + 60

    def owned_repos(self) -> list[dict[str, Any]]:
        """The repositories the token's account owns, private ones included (`GET /user/repos?affiliation=owner`); for a GitHub App's
        installation token, which cannot read that, the repositories the app is installed on (`GET /installation/repositories`)."""
        if os.environ.get("STRATA_AGENT_GITHUB_LOGIN", "").endswith("[bot]"):
            out: list[dict[str, Any]] = []
            for page in range(1, 41):
                data = cast(
                    dict[str, Any], self._get_json("/installation/repositories", {"per_page": 100, "page": page})
                )
                got = cast(list[dict[str, Any]], data.get("repositories") or [])
                out += got
                if len(got) < 100:
                    break
            return out
        return [dict(d) for d in self._pages("/user/repos", {"affiliation": "owner", "sort": "pushed"}, max_items=2000)]

    _me: str = ""
    checks_off: bool = False  # set once GitHub refuses a check run (the app lacks Checks: write): later calls in this process are skipped

    def whoami(self) -> str:
        """The login the token belongs to (`GET /user`)."""
        if not self._me:  # one call per client: the login does not change
            # A GitHub App's installation token cannot read /user: the poll script hands the bot's login (`name[bot]`) in the environment.
            self._me = os.environ.get("STRATA_AGENT_GITHUB_LOGIN", "")
        if not self._me:
            data = cast(dict[str, Any], self._get_json("/user"))
            self._me = str(data.get("login") or "")
        return self._me

    def add_eyes(self, repo: str, number: int) -> None:
        """React 👀 to the PR (a second reaction by the same user is answered 200 and changes nothing)."""
        self.http.post(
            f"{self.api_url}/repos/{repo}/issues/{number}/reactions",
            json_body={"content": "eyes"},
            headers=self._headers(),
        ).raise_for_status()

    def remove_eyes(self, repo: str, number: int) -> None:
        """Take this user's 👀 off the PR."""
        me = self.whoami()
        for item in self._pages(f"/repos/{repo}/issues/{number}/reactions", {"content": "eyes"}):
            user = cast(dict[str, Any], item.get("user") or {})
            if user.get("login") == me:
                self.http.request(
                    "DELETE",
                    f"{self.api_url}/repos/{repo}/issues/{number}/reactions/{item['id']}",
                    headers=self._headers(),
                ).raise_for_status()

    def create_check_run(
        self,
        repo: str,
        head_sha: str,
        name: str,
        *,
        status: str,
        output: dict[str, Any],
        conclusion: str = "",
        details_url: str = "",
    ) -> int:
        """A check run on the commit (`POST /repos/{repo}/check-runs`; needs a GitHub App with Checks: write). A completed one carries its
        conclusion; an in-progress one is updated with `update_check_run`."""
        body: dict[str, Any] = {"name": name, "head_sha": head_sha, "status": status, "output": output}
        if status == "completed":
            body["conclusion"] = conclusion
        if details_url:
            body["details_url"] = details_url
        reply = self.http.post(
            f"{self.api_url}/repos/{repo}/check-runs", json_body=body, headers=self._headers()
        ).raise_for_status()
        return int(cast(dict[str, Any], reply.json())["id"])

    def open_check_runs(self, repo: str, head_sha: str, name: str) -> list[int]:
        """The ids of this app's check runs named `name` on the commit that were never completed (`GET /repos/{repo}/commits/{sha}/check-runs`)."""
        data = cast(
            dict[str, Any],
            self._get_json(f"/repos/{repo}/commits/{head_sha}/check-runs", {"check_name": name, "per_page": 100}),
        )
        runs = cast(list[dict[str, Any]], data.get("check_runs") or [])
        return [int(r["id"]) for r in runs if r.get("status") != "completed"]

    def update_check_run(
        self,
        repo: str,
        run_id: int,
        *,
        status: str,
        output: dict[str, Any],
        conclusion: str = "",
        details_url: str = "",
    ) -> None:
        body: dict[str, Any] = {"status": status, "output": output}
        if status == "completed":
            body["conclusion"] = conclusion
        if details_url:
            body["details_url"] = details_url
        self.http.request(
            "PATCH", f"{self.api_url}/repos/{repo}/check-runs/{run_id}", json_body=body, headers=self._headers()
        ).raise_for_status()

    def edit_comment(self, repo: str, comment_id: int, body: str) -> None:
        self.http.request(
            "PATCH",
            f"{self.api_url}/repos/{repo}/issues/comments/{comment_id}",
            json_body={"body": body},
            headers=self._headers(),
        ).raise_for_status()

    def upsert_comment(self, repo: str, number: int, marker: str, body: str) -> int:
        """Write `body` (which must contain `marker`) as this user's conversation comment on the PR: edit the one that already carries the
        marker, else create it. Returns the comment id."""
        me = self.whoami()
        for c in self.issue_comments(repo, number):
            if marker in c.body and c.author == me:
                self.http.request(
                    "PATCH",
                    f"{self.api_url}/repos/{repo}/issues/comments/{c.id}",
                    json_body={"body": body},
                    headers=self._headers(),
                ).raise_for_status()
                return c.id
        reply = self.http.post(
            f"{self.api_url}/repos/{repo}/issues/{number}/comments", json_body={"body": body}, headers=self._headers()
        ).raise_for_status()
        return int(cast(dict[str, Any], reply.json())["id"])

    def commit_date(self, repo: str, sha: str) -> str:
        """When a commit was made (its committer date, ISO), the age of a head that GitHub's `updated_at` cannot give."""
        data = cast(dict[str, Any], self._get_json(f"/repos/{repo}/commits/{sha}"))
        commit = cast(dict[str, Any], data.get("commit") or {})
        committer = cast(dict[str, Any], commit.get("committer") or {})
        return str(committer.get("date") or "")

    def _graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        """POST a GitHub GraphQL query or mutation to `{api_url}/graphql`."""
        reply = self.http.post(
            f"{self.api_url}/graphql",
            json_body={"query": query, "variables": variables},
            headers=self._headers(),
        ).raise_for_status()
        payload = cast(dict[str, Any], reply.json())
        errors = payload.get("errors")
        if errors:
            raise RuntimeError(f"GitHub GraphQL error: {errors}")
        return cast(dict[str, Any], payload.get("data") or {})

    def review_threads(self, repo: str, number: int) -> list[ReviewThread]:
        """All inline review threads on `repo#number` with resolved status and GraphQL thread ids."""
        owner, _, name = repo.partition("/")
        threads: list[ReviewThread] = []
        cursor: str | None = None
        for _ in range(20):
            data = self._graphql(
                _REVIEW_THREADS_QUERY,
                {"owner": owner, "name": name, "number": number, "cursor": cursor},
            )
            repo_node = cast(dict[str, Any], data.get("repository") or {})
            pr_node = cast(dict[str, Any], repo_node.get("pullRequest") or {})
            conn = cast(dict[str, Any], pr_node.get("reviewThreads") or {})
            for node in cast(list[dict[str, Any]], conn.get("nodes") or []):
                comment_conn = cast(dict[str, Any], node.get("comments") or {})
                comments: list[ThreadComment] = []
                for c in cast(list[dict[str, Any]], comment_conn.get("nodes") or []):
                    author = cast(dict[str, Any], c.get("author") or {})
                    orig = cast(dict[str, Any], c.get("originalCommit") or {})
                    comments.append(
                        ThreadComment(
                            id=int(c.get("databaseId") or 0),
                            author=str(author.get("login") or ""),
                            body=str(c.get("body") or ""),
                            created_at=str(c.get("createdAt") or ""),
                            original_commit=str(orig.get("oid") or ""),
                            diff_hunk=str(c.get("diffHunk") or ""),
                        )
                    )
                threads.append(
                    ReviewThread(
                        id=str(node.get("id") or ""),
                        is_resolved=bool(node.get("isResolved")),
                        path=str(node.get("path") or ""),
                        line=int(node["line"]) if node.get("line") is not None else None,
                        original_line=int(node["originalLine"]) if node.get("originalLine") is not None else None,
                        comments=tuple(comments),
                    )
                )
            page_info = cast(dict[str, Any], conn.get("pageInfo") or {})
            if not page_info.get("hasNextPage") or not page_info.get("endCursor"):
                break
            cursor = str(page_info["endCursor"])
        return threads

    def reply_to_comment(self, repo: str, number: int, comment_id: int, body: str) -> int:
        """Post a reply on an existing inline review comment thread; returns the new comment id."""
        reply = self.http.post(
            f"{self.api_url}/repos/{repo}/pulls/{number}/comments/{comment_id}/replies",
            json_body={"body": body},
            headers=self._headers(),
        ).raise_for_status()
        return int(cast(dict[str, Any], reply.json())["id"])

    def issue(self, repo: str, number: int) -> dict[str, Any]:
        """The issue (or pull request) as GitHub keeps it: its reporter (`user`) and `assignees`."""
        return cast(dict[str, Any], self._get_json(f"/repos/{repo}/issues/{number}"))

    def is_team_member(self, team: str, login: str) -> bool:
        """Whether `login` is an active member of `org/team-slug`. A team that does not exist, or that this token may
        not read, has no members as far as a gate is concerned (so nobody is let in by an error)."""
        org, _, slug = team.partition("/")
        if not org or not slug:
            return False
        try:
            data = cast(dict[str, Any], self._get_json(f"/orgs/{org}/teams/{slug}/memberships/{login}"))
        except HttpError:
            return False
        return data.get("state") == "active"

    def post_issue_comment(self, repo: str, number: int, body: str) -> int:
        """Post a conversation comment on the PR; returns the new comment id."""
        reply = self.http.post(
            f"{self.api_url}/repos/{repo}/issues/{number}/comments",
            json_body={"body": body},
            headers=self._headers(),
        ).raise_for_status()
        return int(cast(dict[str, Any], reply.json())["id"])

    def resolve_thread(self, thread_id: str) -> bool:
        """Resolve a pull-request review thread by its GraphQL node id."""
        data = self._graphql(_RESOLVE_THREAD_MUTATION, {"threadId": thread_id})
        res = cast(dict[str, Any], data.get("resolveReviewThread") or {})
        thread = cast(dict[str, Any], res.get("thread") or {})
        return bool(thread.get("isResolved"))
