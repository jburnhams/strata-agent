"""A GitHub API on loopback (the strata-python `http_server`) plus a real git remote, wired into a `ReviewRuntime`."""

from pathlib import Path
from typing import Any

from strata_python.http import Http
from strata_python.http_server import ScriptedServer

from strataagent import llm
from strataagent.review.config import ReviewConfig
from strataagent.review.github import ReviewGitHub
from strataagent.review.pipeline import ReviewRuntime
from tests.utils.gitfixtures import Remote

REPO = "octo/app"


class LocalGitHub(ReviewGitHub):
    """The real client against the loopback API, cloning from a local repository instead of github.com."""

    def __init__(self, api_url: str, clone: str) -> None:
        super().__init__("test-token", api_url=api_url, http=Http("test", min_interval=0))
        self.checks_off = (
            True  # the check-run calls are tested on their own; the rest of the suite does not script them
        )
        self._clone = clone

    def clone_url(self, repo: str) -> str:
        return self._clone


def pr_json(remote: Remote, number: int = 7, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "number": number,
        "title": "Weight the total by quantity",
        "body": "Totals ignored qty.",
        "state": "open",
        "draft": False,
        "merged_at": None,
        "user": {"login": "ada", "type": "User"},
        "head": {"sha": remote.head, "ref": "pr", "repo": {"full_name": REPO}},
        "base": {"sha": remote.main_tip, "ref": "main"},
        "html_url": f"https://example.invalid/{REPO}/pull/{number}",
        "updated_at": "2026-12-06T10:00:00Z",
    }
    base.update(over)
    return base


def script_status(server: ScriptedServer, number: int = 7) -> None:
    """The calls the PR status makes (the 👀 and the status comment) while a review is posted."""
    server.route("GET", "/user", {"login": "bot"})
    server.route("POST", f"/repos/{REPO}/issues/{number}/reactions", {"id": 1, "content": "eyes"})
    server.route("GET", f"/repos/{REPO}/issues/{number}/reactions", [])
    server.route("POST", f"/repos/{REPO}/issues/{number}/comments", {"id": 99})
    server.route("PATCH", f"/repos/{REPO}/issues/comments/99", {"id": 99})


def script_pr(
    server: ScriptedServer,
    remote: Remote,
    number: int = 7,
    *,
    comments: list[dict[str, Any]] | None = None,
    paths: list[str] | None = None,
) -> None:
    server.route("GET", f"/repos/{REPO}/pulls/{number}", pr_json(remote, number))
    server.route(
        "GET",
        f"/repos/{REPO}/pulls/{number}/files",
        [{"filename": p, "status": "modified"} for p in paths or ["src/app.py"]],
    )
    server.route("GET", f"/repos/{REPO}/pulls/{number}/comments", comments or [])
    server.route("GET", f"/repos/{REPO}/issues/{number}/comments", [])
    server.route("GET", f"/repos/{REPO}/pulls/{number}/reviews", [])
    script_status(server, number)


def runtime(server: ScriptedServer, remote: Remote, tmp_path: Path, **over: Any) -> ReviewRuntime:
    return ReviewRuntime(
        gh=LocalGitHub(server.url, remote.url),
        cfg=over.pop("cfg", ReviewConfig()),
        workroot=tmp_path / "review-work",
        model=over.pop("model", "test-model"),
        **{
            "log_review_data": False,
            "post_clean": False,
            **over,
        },  # the data log has its own test; clean reviews post their summary in production, but most tests do not script that call
    )


def read_then_complete(
    findings: list[dict[str, Any]], summary: str = "Weights the total by quantity."
) -> list[llm.LlmResponse | Exception]:
    """A model that reads the changed file, then ends the review."""
    return [
        llm.LlmResponse(tool_calls=[llm.LlmToolCall(id="c1", name="ReadFile", arguments={"path": "src/app.py"})]),
        llm.LlmResponse(
            tool_calls=[
                llm.LlmToolCall(
                    id="c2", name="Complete", arguments={"status": "done", "summary": summary, "findings": findings}
                )
            ]
        ),
    ]


FINDING: dict[str, Any] = {
    "path": "src/app.py",
    "line": 13,
    "severity": "major",
    "category": "bug",
    "title": "average divides by zero for an empty list",
    "body": "average() calls len(items) as the divisor, which is 0 for an empty list and raises ZeroDivisionError.",
    "evidence": "ReadFile src/app.py 1-13",
    "confidence": "high",
}
