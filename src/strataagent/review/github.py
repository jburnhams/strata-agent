"""The GitHub client the review uses."""

from typing import Any, cast

from strata_python.github import GitHub


class ReviewGitHub(GitHub):
    """strata-python's GitHub client plus the two reads polling many repositories needs (candidates to move upstream)."""

    def owned_repos(self) -> list[dict[str, Any]]:
        """The repositories the token's account owns, private ones included (`GET /user/repos?affiliation=owner`)."""
        return [dict(d) for d in self._pages("/user/repos", {"affiliation": "owner", "sort": "pushed"}, max_items=2000)]

    def commit_date(self, repo: str, sha: str) -> str:
        """When a commit was made (its committer date, ISO), the age of a head that GitHub's `updated_at` cannot give."""
        data = cast(dict[str, Any], self._get_json(f"/repos/{repo}/commits/{sha}"))
        commit = cast(dict[str, Any], data.get("commit") or {})
        committer = cast(dict[str, Any], commit.get("committer") or {})
        return str(committer.get("date") or "")
