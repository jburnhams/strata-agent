"""The `github.pr-review` pipeline: context, review, post (agent-design `spec/forge-on-keel/pr-review-fix.pipeline.json`
without its fix stage, and `spec/review.md` §6's single-stage run shape).

    context  deterministic  read the PR, check out the exact head SHA, build the diff, gather what has been said
    review   agent          read-only tools over the checkout; ends with findings through the completion gate
    post     deterministic  hold back repeats, rewrite outbound text, post one review if the head is still current

The checkout lives on disk between stages and is rebuilt from the recorded SHAs when it is missing (a restarted worker),
so a stage never depends on a directory only a dead process knew about. Everything the stages exchange is JSON in the
pipeline run's state, which is also the record of what the review saw."""

import contextlib
import os
import shutil
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from sqlalchemy.orm import Session
from strata_python.gitrepo import Checkout, checkout
from strata_python.http import HttpError

from strataagent import engine, pipelines
from strataagent.review import post
from strataagent.review.config import ReviewConfig
from strataagent.review.diff import DiffFormat, ReviewDiff, build_diff
from strataagent.review.envelope import SYSTEM_PROMPT, build_envelope
from strataagent.review.findings import Confidence, ReviewReport, parse_findings
from strataagent.review.github import ReviewGitHub
from strataagent.review.status import MARKER, ReviewStatus, watch_tools
from strataagent.review.tools import ReviewWorkspace, review_tools
from strataagent.tools import ToolGroup

PIPELINE_NAME = "github.pr-review"
TEMPLATE_NAME = "github.pr-review"
MAX_DIFF_CHARS = 150_000


# Larger PRs are skipped for now (Jonathan, 2026-12-07): a large diff ends the review's token budget (see docs/review.md).
MAX_REVIEW_LINES = 1500
MAX_REVIEW_FILES = 40


def size_reason(lines: int, files: int) -> str | None:
    """Why a diff of this size is not reviewed, or None. Counted on the diff actually reviewed (merge-base..the chosen head), so a
    review pinned to an earlier head is judged by that commit's size, not the current head's."""
    if lines > MAX_REVIEW_LINES or files > MAX_REVIEW_FILES:
        return f"too large to review: {lines} changed lines in {files} files (limits {MAX_REVIEW_LINES} and {MAX_REVIEW_FILES})"
    return None


class TooLarge(RuntimeError):
    """The diff of the chosen head is over the size limits: recorded as skipped, not failed."""


class HeadMoved(RuntimeError):
    """The PR was pushed to between choosing a head to review and starting: the review would be of the wrong code."""


@dataclass
class ReviewRuntime:
    """What a review needs from outside: the GitHub client, the model, the policy and where to put checkouts."""

    gh: ReviewGitHub
    cfg: ReviewConfig
    workroot: Path
    model: str = "claude-haiku-5-5-api"
    post_reviews: bool = False
    diff_format: DiffFormat = "numbered"
    numbered_tools: bool = True
    min_confidence: Confidence = "medium"
    post_clean: bool = False
    max_turns: int = 40
    max_cost_usd: float = 3.0
    # False only for a benchmark that must review every task to measure the reviewer itself (review/bench.py).
    enforce_size: bool = True
    # The status shown on a PR while its head is reviewed (review/status.py), keyed (repo, number, head_sha); filled by the dispatcher.
    statuses: dict[tuple[str, int, str], ReviewStatus] = field(
        default_factory=lambda: dict[tuple[str, int, str], ReviewStatus]()
    )


def workdir_for(rt: ReviewRuntime, repo: str, number: int, head_sha: str, attempt: int = 0) -> Path:
    """One directory per attempt: a forced re-review of a head that is still running must not share (and then delete)
    the first attempt's checkout."""
    return rt.workroot / f"{repo.replace('/', '_')}-{number}-{head_sha[:12]}-{attempt}"


def remove_tree(path: Path) -> None:
    """Delete a checkout; git writes read-only pack files, which on Windows `rmtree` will not remove by itself."""
    for root, dirs, files in os.walk(path):
        for name in (*dirs, *files):
            # follow_symlinks=False: never chmod what a link points at (a checkout is untrusted content).
            with contextlib.suppress(OSError, NotImplementedError):
                os.chmod(Path(root) / name, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC, follow_symlinks=False)
    shutil.rmtree(path, ignore_errors=True)


def _open_checkout(rt: ReviewRuntime, data: dict[str, Any]) -> Checkout:
    """The recorded checkout, or a fresh one of the same SHAs when the directory is gone or not at the head."""
    path = Path(str(data["workdir"]))
    head, base = str(data["head_sha"]), str(data["pr_base_sha"])
    url = rt.gh.clone_url(str(data["repo"]))
    if path.exists():
        co = Checkout(path=path, url=url, head_sha=head, base_sha=str(data["merge_base"]), token=rt.gh.token or None)
        if co.git("rev-parse", "HEAD", check=False).strip() == head:
            return co
        remove_tree(path)
    return checkout(url, head, base, path, token=rt.gh.token or None)


def _workspace(rt: ReviewRuntime, data: dict[str, Any]) -> ReviewWorkspace:
    co = _open_checkout(rt, data)
    diff: ReviewDiff = build_diff(co, fmt=rt.diff_format)
    diff.fit(MAX_DIFF_CHARS)
    repo_cfg = rt.cfg.for_repo(str(data["repo"]))
    return ReviewWorkspace(
        co=co,
        diff=diff,
        checks=repo_cfg.checks,
        numbered=rt.numbered_tools,
        require_isolation=rt.cfg.require_isolation,
    )


def context_stage(rt: ReviewRuntime) -> pipelines.DeterministicStage:
    def run(_s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
        repo, number, expected = str(data["repo"]), int(data["number"]), str(data["head_sha"])
        pr = rt.gh.pull(repo, number)
        pinned = bool(data.get("pinned"))  # a named earlier head: the PR's head is expected to differ
        if pr.head_sha != expected and not pinned:
            raise HeadMoved(
                f"head moved: {repo}#{number} head is {pr.head_sha[:8]}, not the {expected[:8]} chosen for review"
            )
        workdir = workdir_for(rt, repo, number, expected, int(data.get("attempt", 0)))
        remove_tree(workdir)
        workdir.parent.mkdir(parents=True, exist_ok=True)
        base = {**data, "workdir": str(workdir), "pr_base_sha": pr.base_sha, "merge_base": ""}
        co = checkout(rt.gh.clone_url(repo), expected, pr.base_sha, workdir, token=rt.gh.token or None)
        base["merge_base"] = co.base_sha
        ws = _workspace(rt, base)
        why = size_reason(sum(f.added + f.removed for f in ws.diff.files), len(ws.diff.files))
        if why is not None and rt.enforce_size:
            raise TooLarge(why)
        elided = [f.path for f in ws.diff.files if f.elided is not None]
        envelope = build_envelope(
            pr,
            ws.diff,
            # A back-test reviews the code as it stood: the comments written since (the reviewers' own findings and the fixes) are not shown.
            [] if pinned else rt.gh.review_comments(repo, number),
            [] if pinned else [c for c in rt.gh.issue_comments(repo, number) if MARKER not in c.body],
            [] if pinned else rt.gh.reviews(repo, number),
            conventions=rt.cfg.for_repo(repo).conventions,
            checks=[f"{n}: {c.description or ' '.join(c.argv)}" for n, c in sorted(ws.checks.items())],
        )
        return {
            "workdir": str(workdir),
            "pr_base_sha": pr.base_sha,
            "merge_base": co.base_sha,
            "title": pr.title,
            "envelope": envelope,
            "files": len(ws.diff.files),
            "elided": elided,
            "diff_chars": ws.diff.size_chars,
        }

    return pipelines.DeterministicStage(name="context", fn=run)


REVIEW_MAX_OUTPUT_TOKENS = 16_384
REVIEW_MAX_INPUT_TOKENS = 3_000_000


def review_stage(rt: ReviewRuntime) -> pipelines.AgentStage:
    def build_spec(data: dict[str, Any]) -> engine.RunSpec:
        return engine.RunSpec(
            template_name=TEMPLATE_NAME,
            model=rt.model,
            priority="high",
            system_prompt=SYSTEM_PROMPT,
            initial_user_message=str(data["envelope"]),
            # The back-test (2026-12-06) found the 2048-token default ended a first turn with no tool call, and the
            # 500k input budget stopped a large PR at 20 calls (each turn re-reads the growing history). Spend is
            # bounded by `max_cost_usd` and `max_turns`, so the token limits only need to be out of their way.
            max_tokens=REVIEW_MAX_OUTPUT_TOKENS,
            budgets=engine.RunBudgets(
                max_turns=rt.max_turns, max_cost_usd=rt.max_cost_usd, max_tokens_in=REVIEW_MAX_INPUT_TOKENS
            ),
            context={
                "workload": "github-review",
                "repo": data["repo"],
                "number": data["number"],
                "head_sha": data["head_sha"],
            },
        )

    def build_tools(data: dict[str, Any]) -> ToolGroup:
        tools = review_tools(_workspace(rt, data))
        status = rt.statuses.get((str(data["repo"]), int(data["number"]), str(data["head_sha"])))
        return ToolGroup(watch_tools(tools, status) if status is not None else tools)

    return pipelines.AgentStage(name="review", build_spec=build_spec, build_tools=build_tools)


def post_stage(rt: ReviewRuntime) -> pipelines.DeterministicStage:
    def run(_s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
        repo, number, head = str(data["repo"]), int(data["number"]), str(data["head_sha"])
        outcome = cast(dict[str, Any], data.get("review") or {})
        if outcome.get("status") != "done":
            return {
                "result": {"state": "not_done", "detail": str(outcome.get("summary") or outcome.get("error") or "")}
            }
        found, problems = parse_findings(outcome.get("findings"))
        report = ReviewReport(summary=str(outcome.get("summary") or ""), findings=found)
        pr = rt.gh.pull(repo, number)
        pinned = bool(data.get("pinned"))
        if pr.head_sha != head and not pinned:
            return {
                "result": {
                    "state": "stale",
                    "findings": len(found),
                    "detail": f"PR is now {pr.state} at {pr.head_sha[:8]}",
                }
            }
        if pr.state != "open" and rt.post_reviews:
            # Closed while the review ran: nothing is posted, and the head did not move, so it is not `stale`. A dry run
            # of a closed PR (the back-test) carries on and is recorded as an ordinary dry run.
            return {"result": {"state": "closed", "findings": len(found), "detail": f"PR is {pr.state}"}}
        plan = post.plan_post(
            report,
            [] if pinned else rt.gh.review_comments(repo, number),
            head_sha=head,
            model=rt.model,
            mention_allow=rt.cfg.mention_allow,
            min_confidence=rt.min_confidence,
        )
        result: dict[str, Any] = {
            "findings": len(found),
            "posted": len(plan.posted),
            "held": [{"path": f.path, "line": f.line, "title": f.title, "why": why} for f, why in plan.held],
            "rewrites": [r.kind for r in plan.rewrites],
            "malformed": problems,
            "body": plan.body,
        }
        if not plan.worth_posting and not rt.post_clean:
            return {"result": {**result, "state": "clean" if not found else "all_held"}}
        if not rt.post_reviews or pinned:  # an earlier head is history: it is never posted, whatever the setting
            return {"result": {**result, "state": "dry_run"}}
        try:
            review = rt.gh.post_review(repo, number, commit_id=head, body=plan.body, comments=plan.comments)
        except HttpError as e:
            if e.status != 422:
                raise
            review = rt.gh.post_review(
                repo, number, commit_id=head, body=post.body_with_findings(plan, mention_allow=rt.cfg.mention_allow)
            )
            result["fallback"] = "findings placed in the review body: GitHub refused a line comment"
        return {"result": {**result, "state": "posted", "review_id": review.id}}

    return pipelines.DeterministicStage(name="post", fn=run)


def build_pipeline(rt: ReviewRuntime) -> pipelines.Pipeline:
    return pipelines.Pipeline(name=PIPELINE_NAME, stages=[context_stage(rt), review_stage(rt), post_stage(rt)])
