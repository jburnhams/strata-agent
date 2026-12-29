"""Review a benchmark task (ReviewBench's agent contract) with the same pipeline that reviews a GitHub PR.

ReviewBench hands a reviewer a checkout at the head commit, the diff and `pr.json`, and wants a findings file back
(its `AGENT_CONTRACT.md`). The pipeline needs a GitHub client for exactly five things: the PR's facts, its clone URL and
the three kinds of earlier comment. `BenchGitHub` answers all five from the contract's files, so the reviewer under test
is the production pipeline (context, review, post stages, tools, prompt, policy) and not a copy of it. The earlier comments
are empty on purpose: this is a pinned review of history (`pinned`), which already hides them.

What is exported is what the product would post: every finding that survives the post stage's own holds (repeats,
low confidence, the 10-comment cap). Findings it held back are counted in `usage.held` of the output, so a run can be re-read
with a different policy without a new model call."""

import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.github import PullRequest, Review, ReviewComment

from strataagent import llm
from strataagent.models import AgentRun, PipelineRun
from strataagent.review import dispatcher, post
from strataagent.review import findings as findings_mod
from strataagent.review.config import RepoConfig, ReviewConfig
from strataagent.review.findings import Finding, parse_findings
from strataagent.review.github import ReviewGitHub
from strataagent.review.pipeline import DEFAULT_LARGE_MAX_COMMENTS, ReviewRuntime
from strataagent.review.runtime import workroot


class BenchGitHub(ReviewGitHub):
    """A GitHub client with no network: the PR is `pr.json`, the code is a local checkout, nobody has commented."""

    def __init__(self, pr_json: dict[str, Any], checkout: Path) -> None:
        super().__init__("", user_agent="strata-agent-bench")
        self._pr_json, self._checkout = pr_json, checkout

    def clone_url(self, repo: str) -> str:
        return str(self._checkout)

    def pull(self, repo: str, number: int) -> PullRequest:
        j = self._pr_json
        return PullRequest(
            repo=repo,
            number=number,
            title=str(j.get("title") or ""),
            body=str(j.get("body") or ""),
            state="closed",  # history: never posted, and `allow_closed` lets it be reviewed
            draft=False,
            merged=True,
            author="bench",
            author_type="User",
            head_sha=str(j["head"]),
            head_ref="bench",
            head_repo=repo,
            base_sha=str(j["base"]),
            base_ref="main",
            url=f"https://github.com/{repo}/pull/{number}",
            updated_at="",
        )

    def review_comments(self, repo: str, number: int) -> list[ReviewComment]:
        return []

    def issue_comments(self, repo: str, number: int) -> list[Any]:
        return []

    def reviews(self, repo: str, number: int) -> list[Review]:
        return []


def bench_findings(run: PipelineRun) -> tuple[list[Finding], list[dict[str, Any]]]:
    """The findings the post stage would post, and the held ones (path, line, why), from a finished pipeline run."""
    state = cast(dict[str, Any], json.loads(run.state_json or "{}").get("data", {}))
    review = cast(dict[str, Any], state.get("review") or {})
    found, _problems = parse_findings(review.get("findings"))
    held = cast(list[dict[str, Any]], cast(dict[str, Any], state.get("result") or {}).get("held") or [])
    held_keys = {(h["path"], h["line"], h.get("title")) for h in held}  # two findings can share a line
    return [f for f in found if (f.path, f.line, f.title) not in held_keys], held


def finding_message(f: Finding) -> str:
    """One message the judge matches on: what is wrong and why, with the fix when there is one (AGENT_CONTRACT.md)."""
    text = f"{f.title}. {f.body}"
    return f"{text} Suggested fix: {f.suggestion}" if f.suggestion else text


def model_usage(s: Session, pipeline_run_id: int) -> dict[str, Any]:
    """What the review's agent runs spent, in AGENT_CONTRACT.md's usage fields, so a score comes with its price."""
    runs = s.scalars(select(AgentRun).where(AgentRun.pipeline_run_id == pipeline_run_id)).all()
    tokens_in, tokens_out = sum(r.tokens_in for r in runs), sum(r.tokens_out for r in runs)
    return {
        "prompt_tokens": tokens_in,
        "completion_tokens": tokens_out,
        "total_tokens": tokens_in + tokens_out,
        "cached_tokens": sum(r.cache_read for r in runs),
        # Beyond the contract (readers ignore them): what the efficiency half of the review score is made of.
        "cache_write_tokens": sum(r.cache_write for r in runs),
        "turns": sum(r.turns for r in runs),
        # A benchmark compares reviewers by what they cost at the list price: a model that is free for now would otherwise score $0.
        "cost_usd": round(sum(r.cost_usd if r.list_cost_usd is None else r.list_cost_usd for r in runs), 6),
        "charged_cost_usd": round(sum(r.cost_usd for r in runs), 6),
        # Of the review's agent runs, how many were to send the model its thinking back, and how many had a request that did.
        "resend_thinking_runs": sum(bool(r.resend_thinking) for r in runs),
        "thinking_sent_runs": sum(r.thinking_sent > 0 for r in runs),
        "agent_runs": len(runs),
    }


def bench_extras(run: PipelineRun) -> dict[str, Any]:
    """What a multi-pass or split review recorded beyond the contract (readers ignore it): every candidate with its pass (or group reviewer),
    what pooling did, and the split of a large pull request, so a result can be re-pooled or cut without a new review."""
    state = cast(dict[str, Any], json.loads(run.state_json or "{}").get("data", {}))
    out: dict[str, Any] = {k: state[k] for k in ("candidates", "pool") if k in state}
    out.update(
        {k: state[k] for k in ("diff_chars", "files") if k in state}
    )  # the size of the pull request, for results by size (bench/bysize.py)
    lg = state.get("large")
    if isinstance(lg, dict):  # a large pull request: how it was split
        plan = cast(dict[str, Any], cast(dict[str, Any], lg).get("plan") or {})
        out["large"] = {
            "why": cast(dict[str, Any], lg).get("why"),
            "total_chars": plan.get("total_chars"),
            "groups": [
                {"index": g["index"], "files": len(g["paths"]), "chars": g["chars"], "pages": g["pages"]}
                for g in cast(list[dict[str, Any]], plan.get("groups") or [])
            ],
        }
    return out


INFRA_RETRY_WAIT_S = 60.0


def review_config(nwo: str, conventions: str = "") -> ReviewConfig:
    """The review configuration of a back-test: no checks, and the repository's `conventions` (shown in the review's opening message) when given."""
    return ReviewConfig(repos={nwo: RepoConfig(conventions=conventions)} if conventions else {})


def run_bench_task(
    s: Session,
    *,
    env: dict[str, str],
    model: str,
    llm_client: llm.LlmClient,
    workdir: Path | None = None,
    enforce_size: bool = True,
    passes: int = 1,
    max_comments: int | None = post.DEFAULT_MAX_COMMENTS,
    large_prs: bool = True,
    large_max_comments: int | None = DEFAULT_LARGE_MAX_COMMENTS,
    report_findings: bool = False,
    sandbox: bool = False,
    tool_shares: dict[str, int] | None = None,
    tool_reveal: dict[str, str] | None = None,
    compaction: tuple[int, int] | None = None,
    max_findings: int | None = findings_mod.MAX_FINDINGS,
    resume_failed: bool = False,
    split_chars: int = 0,
    conventions: str = "",
    prose: str = "",
    effort: str = "",
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Review the task the `RB_*` variables describe and return the findings file's content."""
    pr_json = json.loads(Path(env["RB_PR_JSON"]).read_text())
    nwo, number, head = str(pr_json["nwo"]), int(pr_json["pr_number"]), str(pr_json["head"])
    gh = BenchGitHub({**pr_json, "head": head}, Path(env["RB_REPO"]))
    rt = ReviewRuntime(
        gh=gh,
        cfg=review_config(nwo, conventions),
        workroot=workdir or workroot() / "bench",
        model=model,
        post_reviews=False,
        enforce_size=enforce_size,
        passes=passes,
        max_comments=max_comments,
        large_prs=large_prs,
        large_max_comments=large_max_comments,
        report_findings=report_findings,
        sandbox=sandbox,
        tool_shares=dict(tool_shares or {}),
        tool_reveal=dict(tool_reveal or {}),
        compaction=compaction,
        max_findings=max_findings,
        split_chars=split_chars,
        prose=prose,
        effort_free=effort,  # one task has one model, so the bench does not tell a free one from a paid one
        effort_paid=effort,
    )
    # The checkout is fetched by SHA from a local path: git refuses a SHA that is not an advertised ref unless told otherwise.
    os.environ.setdefault("GIT_CONFIG_COUNT", "1")
    os.environ.setdefault("GIT_CONFIG_KEY_0", "uploadpack.allowAnySHA1InWant")
    os.environ.setdefault("GIT_CONFIG_VALUE_0", "true")
    # A task cut off earlier in this database (its process was killed) is carried on from the agent run's ledger, not started again;
    # nothing else drives a task's own database, so a lease its dead process held is cleared.
    earlier = dispatcher.find(s, nwo, number, head)
    if resume_failed and earlier is not None and dispatcher.resumable_failed(s, rt, earlier):
        # A failed review put in this database on purpose (`reviewdata/resume.py`): carried on from the stage it failed at, not started again.
        row = dispatcher.review_pr(
            s, rt, nwo, number, llm_client=llm_client, replace_row=earlier.id, allow_closed=True, at_sha=head
        )
    elif earlier is not None and dispatcher.resumable(s, earlier):
        dispatcher.release_leases(s, earlier)
        row = dispatcher.review_pr(
            s, rt, nwo, number, llm_client=llm_client, replace_row=earlier.id, allow_closed=True, at_sha=head
        )
    else:
        row = dispatcher.review_pr(
            s, rt, nwo, number, llm_client=llm_client, force=True, allow_closed=True, at_sha=head
        )
    # The same policy as the poller (dispatcher.INFRA_RETRIES): a review that ended because strata-models went away is asked again once
    # it is back, not scored as a miss. Only that kind: any other failure is the reviewer's own and the task fails.
    for _ in range(dispatcher.INFRA_RETRIES):
        if row is None or row.status != "failed" or not row.detail.startswith("infra_failure:"):
            break
        sleep(INFRA_RETRY_WAIT_S)
        row = dispatcher.review_pr(
            s, rt, nwo, number, llm_client=llm_client, force=True, allow_closed=True, at_sha=head
        )
    if row is not None and row.status == "skipped":  # the product's own policy (too large): an honest empty review
        posted, held, usage, extras = [], [], {"skipped": row.detail}, {}
    elif row is None or row.status != "done" or row.pipeline_run_id is None:
        detail = f"{row.status} {row.detail}" if row else "no row"
        raise RuntimeError(f"review of {nwo}#{number} did not finish: {detail}")  # the task fails, as in the benchmark
    else:
        run = s.get(PipelineRun, row.pipeline_run_id)
        if run is None:
            raise RuntimeError(f"pipeline run {row.pipeline_run_id} of {nwo}#{number} is missing")
        posted, held = bench_findings(run)
        usage = {"held": len(held), **model_usage(s, run.id)}
        extras = bench_extras(run)
    agent = env.get("RB_AGENT", "strata-agent")
    return {
        "pr": {"repo": str(pr_json["repo"]), "pr_number": number, "base": str(pr_json["base"]), "head": head},
        "agent": agent,
        "model": model,  # not in the contract (its readers ignore it); `bench-import` records it
        "findings": [
            {
                "file": f.path,
                "start_line": f.line,
                "end_line": f.end_line or f.line,
                "message": finding_message(f),
                "producer": agent,
            }
            for f in posted
        ],
        "usage": usage,
        "passes": passes,
        "max_comments": max_comments,
        "large_prs": large_prs,
        "large_max_comments": large_max_comments,
        "report_findings": report_findings,
        "sandbox": sandbox,
        "tool_shares": dict(tool_shares or {}),
        "tool_reveal": dict(tool_reveal or {}),
        "compaction": list(compaction) if compaction else None,
        "max_findings": max_findings,
        "split_chars": split_chars,
        "effort": effort,
        **extras,
    }
