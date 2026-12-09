"""The GitHub client the review uses."""

import os
from typing import Any, cast

from strata_python.github import GitHub


class ReviewGitHub(GitHub):
    """strata-python's GitHub client plus the two reads polling many repositories needs (candidates to move upstream)."""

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
