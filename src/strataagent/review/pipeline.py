"""The `github.pr-review` pipeline: context, review, post (agent-design `spec/forge-on-keel/pr-review-fix.pipeline.json`
without its fix stage, and `spec/review.md` §6's single-stage run shape).

    context  deterministic  read the PR, check out the exact head SHA, build the diff, gather what has been said
    review   agent          read-only tools over the checkout; ends with findings through the completion gate
    post     deterministic  hold back repeats, rewrite outbound text, post one review if the head is still current

The checkout lives on disk between stages and is rebuilt from the recorded SHAs when it is missing (a restarted worker),
so a stage never depends on a directory only a dead process knew about. Everything the stages exchange is JSON in the
pipeline run's state, which is also the record of what the review saw."""

import contextlib
import dataclasses
import json
import logging
import math
import os
import secrets
import shutil
import stat
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

import sqlalchemy
from sqlalchemy.orm import Session
from strata_python.gitrepo import Checkout, checkout
from strata_python.http import HttpError

from strataagent import engine, pipelines, repogit, settings
from strataagent.acp_agents import is_agent_id, reviewer_label
from strataagent.builtins import make_read_tool, make_report_problem_tool
from strataagent.models import AgentRun, PrReview
from strataagent.repotools import RepoView
from strataagent.review import (
    choice,
    codetools,
    context,
    followup,
    images,
    interrupt,
    kindnotes,
    large,
    modelshare,
    passes,
    policy,
    post,
    reported,
    reveal,
    runbox,
    shares,
    siblings,
    toolnotes,
)
from strataagent.review import findings as findings_mod
from strataagent.review.config import ReviewConfig
from strataagent.review.dependency import Dependencies, make_dependency
from strataagent.review.diff import (
    DiffFormat,
    ReviewDiff,
    build_diff,
    build_diff_between,
    elide_prose,
    ensure_commit_and_is_ancestor,
)
from strataagent.review.envelope import SYSTEM_PROMPT, build_envelope, envelope_head, render_existing
from strataagent.review.findings import Confidence, ReviewReport, parse_findings
from strataagent.review.github import ReviewGitHub
from strataagent.review.outbound import Rewrite, rewrite_outbound
from strataagent.review.status import MARKER, ReviewStatus, annotation_level, watch_tools
from strataagent.review.tools import ReviewWorkspace, make_report_findings, review_tools
from strataagent.tools import ToolGroup, ToolSpec

log = logging.getLogger(__name__)

PIPELINE_NAME = "github.pr-review"
TEMPLATE_NAME = "github.pr-review"
MAX_DIFF_CHARS = 150_000


# A diff over these is a large pull request: one reviewer's message cannot hold it, so it is split between reviewers (review/large.py). Before
# 2026-12-11 it was skipped (a large diff ended the single reviewer's token budget); with `review_large` off it still is.
MAX_REVIEW_LINES = 1500
MAX_REVIEW_FILES = 40
# The most comments a large pull request posts by default: none, the owner's choice (2026-12-11). The median large PR gets 22 findings and the
# 90th percentile 61 (ReviewBench), and at a limit of 10 a split review lost half its recall. Set with `review_large_max_comments`.
DEFAULT_LARGE_MAX_COMMENTS: int | None = None


def size_reason(lines: int, files: int) -> str | None:
    """Why a diff of this size is a large pull request, or None. Counted on the diff actually reviewed (merge-base..the chosen head), so a
    review pinned to an earlier head is judged by that commit's size, not the current head's."""
    if lines > MAX_REVIEW_LINES or files > MAX_REVIEW_FILES:
        return f"too large to review in one piece: {lines} changed lines in {files} files (limits {MAX_REVIEW_LINES} and {MAX_REVIEW_FILES})"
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
    prose: str = ""  # `diff.parse_prose`: an experiment option the replay arms set; live reviews leave it empty
    numbered_tools: bool = True
    min_confidence: Confidence = "medium"
    post_clean: bool = True
    max_turns: int = 40
    max_cost_usd: float = 3.0
    # Independent review passes whose findings are pooled (review/passes.py): 1 is the single pass; 2 costs about 1.8 times as much for
    # about six points more recall (ReviewBench, docs/review-prompt-changes.md); a third pass added none. A follow-up review is always one pass.
    passes: int = 1
    # Comments one review posts at most; None is no limit (review/post.py, `DEFAULT_MAX_COMMENTS`).
    max_comments: int | None = post.DEFAULT_MAX_COMMENTS
    # A pull request over the size limits is split between reviewers and read in pages (review/large.py); False skips it, as before 2026-12-11.
    large_prs: bool = True
    # Whether the poller splits a large pull request, and reviews a later push of a reviewed one, without being asked (dispatcher).
    # Not part of a review's frozen configuration: they decide whether it starts, not how it runs.
    auto_large: bool = True
    auto_followup: bool = True
    # The model of a large or follow-up review that somebody asked for, in place of `model` ("" leaves it): the dispatcher puts it in
    # that review's data, where the model draw reads it, so it is not part of the frozen configuration either.
    requested_model: str = ""
    # Thinking effort of the reviewers on a free group and on any other model ("" leaves the model's own). Read when a run starts.
    effort_free: str = ""
    effort_paid: str = ""
    # Comments a large pull request posts at most; None is no limit.
    large_max_comments: int | None = DEFAULT_LARGE_MAX_COMMENTS
    # The reviewers get `ReportFindings` (review/tools.py): findings are recorded as they are made, a few per call (every reviewer, since 2026-12-15;
    # before that only a large pull request's group reviewers). Off in every profile.
    report_findings: bool = False
    # The reviewer also gets `run_python` (review/codetools.py): Python in the sandbox with the repository tools as functions, for searches that
    # would take many calls. An experiment (`review bench --sandbox`); off elsewhere.
    sandbox: bool = False
    # The share (0 to 100) of pull request heads that are offered each named tool, drawn once per head and tool (review/shares.py); a tool not named is always offered.
    tool_shares: dict[str, int] = field(default_factory=dict[str, int])
    # Named tools offered with a one-line description (`brief`), the full one coming with the first result (review/reveal.py).
    tool_reveal: dict[str, str] = field(default_factory=dict[str, str])
    # Alternatives for the two above when a setting gives several (`a|b`, review/choice.py): each pull request uses one, drawn per pull request; empty means `tool_shares` / `tool_reveal` as they are.
    tool_shares_alts: list[dict[str, int]] = field(default_factory=list[dict[str, int]])
    tool_reveal_alts: list[dict[str, str]] = field(default_factory=list[dict[str, str]])
    # The engines `run_python` is served by, one drawn per pull request (setting `review_sandbox_runner`); none is `sandbox_runner`.
    sandbox_engines: list[str] = field(default_factory=list[str])
    context_limits: list[tuple[str, int]] = field(default_factory=list[tuple[str, int]])
    context_route: bool = False
    # False for the bench, whose task names one model and whose result is read as that model's: no review there moves up the ladder.
    switch_models: bool = True
    # How many times a review may restart from a summary (`RunBudgets.context_restarts`): `0`, `1`, `2` or alternatives drawn once per pull request.
    context_restarts: str = "0"
    # The most findings one reviewer may report (`findings.MAX_FINDINGS`); None is no cap, for a benchmark that measures how many it finds.
    max_findings: int | None = findings_mod.MAX_FINDINGS
    # A pull request under the size limits whose diff is longer than this many characters is split between reviewers instead of read by one
    # (or two passes of one): the same groups and no extra passes as a large pull request, in groups of `large.MID_GROUP_CHARS`. 0: never.
    split_chars: int = 0
    # Whether each review is logged to the review data store with its configuration and the pull request's features (reviewdata/live.py).
    log_review_data: bool = True
    # Live profile assignment. A single option is unchanged normal behavior; an
    # explicitly constructed custom/benchmark runtime is not given a cohort.
    profile: str | None = None
    profile_options: tuple[str, ...] = ()
    profile_weights: tuple[int, ...] = ()
    # Seconds between looks at whether the PR was pushed to while it is reviewed (review/interrupt.py); 0 never looks.
    watch_head_s: float = interrupt.WATCH_EVERY_S
    # False only for a benchmark that must review every task to measure the reviewer itself (review/bench.py).
    enforce_size: bool = True
    # Where a finished review's check run links to ('' for no link): this app's address as a reader reaches it; see settings.review_details_url.
    details_url: str = ""
    # The status shown on a PR while its head is reviewed (review/status.py), keyed (repo, number, head_sha); filled by the dispatcher.
    statuses: dict[tuple[str, int, str], ReviewStatus] = field(
        default_factory=lambda: dict[tuple[str, int, str], ReviewStatus]()
    )


def shares_for(rt: ReviewRuntime, data: dict[str, Any]) -> dict[str, int]:
    """The tool shares this pull request's reviews use: its draw among the alternatives, else the one setting."""
    return choice.pick(rt.tool_shares_alts, data, "tool_shares") if rt.tool_shares_alts else rt.tool_shares


def reveal_for(rt: ReviewRuntime, data: dict[str, Any]) -> dict[str, str]:
    """The tool staging this pull request's reviews use: its draw among the alternatives, else the one setting."""
    return choice.pick(rt.tool_reveal_alts, data, "tool_reveal") if rt.tool_reveal_alts else rt.tool_reveal


def engine_for(rt: ReviewRuntime, data: dict[str, Any]) -> str:
    """The sandbox engine of this pull request's reviews: its draw among `review_sandbox_runner`'s alternatives ('': the setting)."""
    alts = getattr(rt, "sandbox_engines", None)
    return choice.pick(alts, data, "sandbox_engine") if alts else ""


def restarts_for(rt: ReviewRuntime, data: Mapping[str, Any]) -> int:
    """This pull request's reviews' restarts from a summary: its draw among the alternatives, else the one setting."""
    return int(choice.pick(choice.split(rt.context_restarts), data, "context_restarts"))


def context_limits(rt: ReviewRuntime) -> list[tuple[str, int]]:
    return rt.context_limits or context.parse_limits(context.DEFAULT_LIMITS)


def effort_for(
    rt: ReviewRuntime, model: str, data: Mapping[str, Any]
) -> Literal["none", "low", "medium", "high"] | None:
    """The thinking effort of a review run that asks for `model`. `free:<model>` is the free group. A named model with a fallback (`model>free`) counts as paid: it is asked first. Of alternatives (`none|low|medium`), the pull request's draw."""
    spec = rt.effort_free if settings.is_free_group(model) else rt.effort_paid
    effort = choice.pick(choice.split(spec), data, "effort")
    return cast(Literal["none", "low", "medium", "high"], effort) if effort else None


def effort_choices_for(rt: ReviewRuntime, model: str) -> list[Literal["none", "low", "medium", "high"]]:
    """The efforts an ACP group may choose between for a review run that asks for `model`, weighed by what each model and effort has found
    (`armodds.py`). `effort_for` is what a model named outright gets."""
    spec = rt.effort_free if settings.is_free_group(model) else rt.effort_paid
    return cast(list[Literal["none", "low", "medium", "high"]], [e or "low" for e in choice.split(spec)])


def context_policy_for(rt: ReviewRuntime, data: dict[str, Any]) -> engine.ContextPolicy:
    """The context policy of this pull request's reviews: its drawn model's limit and the models above it."""
    # The models above a free group (a requested review's, or one drawn) are paid ones, and a ladder does not cross tiers.
    model = modelshare.pick_for(rt, data)
    free = bool(data.get("requested_model")) or settings.is_free_group(model)
    return context.policy_for(model, context_limits(rt), switches=rt.switch_models and not free)


def context_facts(rt: ReviewRuntime, data: dict[str, Any]) -> dict[str, Any]:
    """What the run records about its context routing: the limit it was held to and the peak the pull request's size predicted for its model."""
    model = modelshare.pick_for(rt, data)
    facts: dict[str, Any] = {"context_limit": context.limit_of(model, context_limits(rt))}
    size = context.size_of(data)
    if size is not None:
        facts["predicted_peak"] = round(math.exp(context.predict(size, model)))
    return facts


def dependencies_for(rt: ReviewRuntime, ws: RepoView, repo: str) -> Dependencies:
    """The `Dependency` tool's sources for one review. The token goes with a git dependency only when `repo` is private."""

    def private() -> bool:
        try:
            got = cast(dict[str, Any], rt.gh._get_json(f"/repos/{repo}"))  # pyright: ignore[reportPrivateUsage]
        except Exception:  # not knowing is public: the fetch goes without the token
            log.warning("could not read whether %s is private", repo, exc_info=True)
            return False
        return got.get("private") is True

    return Dependencies(ws, rt.workroot / "dependencies", token=rt.gh.fresh_token, private=private)


def siblings_for(rt: ReviewRuntime, repo: str) -> siblings.Siblings:
    """The repositories the reading tools take with `repo` in one review."""

    def get(path: str) -> dict[str, Any]:
        return cast(dict[str, Any], rt.gh._get_json(path))  # pyright: ignore[reportPrivateUsage]

    return siblings.Siblings(
        repo, rt.workroot / "siblings", get=get, token=rt.gh.fresh_token, readable=rt.cfg.private_readable
    )


def group_of(rt: ReviewRuntime, tools: list[ToolSpec], data: dict[str, Any]) -> ToolGroup:
    """The reviewer's tools as a group, with the ones this pull request drew to be brief (review/reveal.py), if any."""
    staged = reveal_for(rt, data)
    return reveal.apply(tools, staged) if staged else ToolGroup(tools)


def offered(now: dict[str, int], data: dict[str, Any], sandbox_engine: str = "") -> dict[str, bool]:
    """What each tool with a share was offered for this head (`toolnotes.is_offered`: the draw, and for `run_python` also a runner that can reach the checkout)."""
    return {name: toolnotes.is_offered(name, now, data, sandbox_engine) for name in sorted(now)}


def workdir_for(rt: ReviewRuntime, repo: str, number: int, head_sha: str, attempt: int = 0) -> Path:
    """One directory per attempt: a forced re-review of a head that is still running must not share (and then delete)
    the first attempt's checkout."""
    return rt.workroot / f"{repo.replace('/', '_')}-{number}-{head_sha[:12]}-{attempt}"


def remove_tree(path: Path) -> None:
    """Delete a checkout; git writes read-only pack files, which on Windows `rmtree` will not remove by itself. The checkout's `RunCode` box beside it goes too."""
    if (box := runbox.box_of(path)).is_dir():
        remove_tree(box)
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
        co = Checkout(
            path=path, url=url, head_sha=head, base_sha=str(data["merge_base"]), token=rt.gh.fresh_token() or None
        )
        if co.git("rev-parse", "HEAD", check=False).strip() == head:
            return co
        remove_tree(path)
    return checkout(url, head, base, path, token=rt.gh.fresh_token() or None)


def _workspace(
    rt: ReviewRuntime, data: dict[str, Any], *, paths: list[str] | None = None, fit: bool = True
) -> ReviewWorkspace:
    """The checkout, the diff and the tools' settings. A large PR's diff is not fitted to one message (it is paged), and a group's reviewer
    gets the diff restricted to its files, so the completion gate refuses a finding anywhere else."""
    co = _open_checkout(rt, data)
    diff: ReviewDiff = build_diff(co, fmt=rt.diff_format)
    elide_prose(diff, rt.prose, lambda path: co.git("show", f"{co.head_sha}:{path}", check=False))
    if fit:
        diff.fit(MAX_DIFF_CHARS)
    if paths is not None:
        diff = large.subdiff(diff, paths)
    repo_cfg = rt.cfg.for_repo(str(data["repo"]))
    return ReviewWorkspace(
        co=co,
        diff=diff,
        checks=repo_cfg.checks,
        numbered=rt.numbered_tools,
        require_isolation=rt.cfg.require_isolation,
    )


SCOPE_MARK = (
    "<<scope>>"  # where a group reviewer's own files go in the envelope built for it when the context stage ran
)


def follow_up_interdiff(co: Checkout, fu: dict[str, Any], *, fmt: DiffFormat, fit: bool = True) -> ReviewDiff | None:
    """The changes since the earlier review, or None when the whole diff is read (a rebase, a re-review of the same head, an earlier review
    that was stopped and cannot be carried on)."""
    last = str(fu["last_head_sha"])
    if fu.get("whole") or fu.get("same_head") or not ensure_commit_and_is_ancestor(co, last, co.head_sha):
        return None
    inter = build_diff_between(co, last, co.head_sha, fmt=fmt)
    if fit:
        inter.fit(MAX_DIFF_CHARS)
    return inter


def follow_up_scope(
    co: Checkout, fu: dict[str, Any], full: ReviewDiff, *, fmt: DiffFormat, fit: bool = True
) -> ReviewDiff | None:
    """What a follow-up review reads for new findings: the changes since the earlier review and the files that review did not get to, whole.
    None is the whole diff."""
    return followup.scope_of(follow_up_interdiff(co, fu, fmt=fmt, fit=fit), full, fu.get("unreviewed") or [])


def could_show_before(s: Session, run_id: int) -> dict[str, bool] | None:
    """Which notes by file kind the run being carried on could have been shown: its record, or for an older one its opening message."""
    run = s.get(AgentRun, run_id)
    if run is None:
        return None
    spec = cast(dict[str, Any], json.loads(run.spec_json))
    recorded = cast(dict[str, Any], spec.get("context") or {}).get("tool_applies")
    if recorded is not None:
        return cast(dict[str, bool], recorded)
    opening = str(spec.get("initial_user_message") or "")
    return kindnotes.could_show(kindnotes.changed_paths(opening)) if "<changed_files>" in opening else None


def follow_up_context(
    rt: ReviewRuntime,
    s: Session,
    data: dict[str, Any],
    pr: Any,
    co: Checkout,
    ws: ReviewWorkspace,
    prior: followup.PriorSession,
    base: dict[str, Any],
    workdir: Path,
    checks_desc: list[str],
    conventions: str,
) -> dict[str, Any]:
    """The context of a review that carries on an earlier one (docs/review.md, "Follow-up reviews"): what changed since, the open threads, the
    earlier review's unposted findings and the files it did not get to. When that is over the size limits it is split between reviewers, as a
    large pull request is, over just that scope."""
    repo, number, expected = str(data["repo"]), int(data["number"]), str(data["head_sha"])
    rebased = not ensure_commit_and_is_ancestor(co, prior.last_head_sha, expected)
    whole = rebased or (prior.cut and prior.resume_run_id is None)
    fu: dict[str, Any] = {
        "last_head_sha": prior.last_head_sha,
        "rebased": rebased,
        "whole": whole,
        "same_head": prior.same_head,
        "unreviewed": list(prior.unreviewed),
    }
    interdiff = follow_up_interdiff(co, fu, fmt=rt.diff_format)
    scope = followup.scope_of(interdiff, ws.diff, prior.unreviewed)
    size_diff = scope if scope is not None else ws.diff
    why = size_reason(*size_diff.counted_size())
    split = why is not None and rt.enforce_size
    refused = str(data.get("split_refused") or "")  # nobody asked for this review, so it is not split (dispatcher)
    if split and (not rt.large_prs or refused):
        raise TooLarge(f"{why}. Note that {refused}" if refused else str(why))
    try:
        threads = rt.gh.review_threads(repo, number)
    except Exception as e:
        log.warning("could not read review threads for %s#%s: %s", repo, number, e)
        threads = []
    bot_logins: set[str] = set()
    try:
        bot_logins = followup.bot_login_variants(rt.gh.whoami())
    except Exception as e:
        log.warning("could not read bot login for %s#%s: %s", repo, number, e)
    db_threads = followup.load_db_threads(s, repo, number)
    # The threads were last settled at the review that posted, which is further back than the latest review when that one never posted.
    thread_diff, threads_rebased = interdiff, rebased
    thread_base = prior.thread_base_sha
    if thread_base and thread_base != prior.last_head_sha:
        if ensure_commit_and_is_ancestor(co, thread_base, expected):
            thread_diff = build_diff_between(co, thread_base, expected, fmt=rt.diff_format)
            thread_diff.fit(MAX_DIFF_CHARS)
            threads_rebased = False
        else:
            thread_diff, threads_rebased = None, True
    candidates = followup.classify_threads(threads, thread_diff, bot_logins, db_threads, rebased=threads_rebased)
    # A thread or an earlier finding keeps the path it was made on. A file renamed since is named as it is now, or the reviewer is
    # asked to read a file that is not there.
    candidates = [
        dataclasses.replace(c, path=repogit.renamed_to(co, thread_base or prior.last_head_sha, c.path))
        for c in candidates
    ]
    prior = dataclasses.replace(
        prior,
        carried=tuple(
            {**c, "path": repogit.renamed_to(co, prior.last_head_sha, str(c.get("path") or ""))} for c in prior.carried
        ),
    )
    candidates = followup.with_code_now(co.path, candidates)
    to_reconcile = [c for c in candidates if c.kind in ("code_changed", "replied")]
    unchanged = scope is not None and not scope.files
    if unchanged and not to_reconcile and not prior.carried:
        raise followup.NothingNew("no code changes or new replies since last review")
    # Nothing changed in the code and nobody replied: the earlier review's unposted findings are as true as they were, so they go
    # on to the post stage as they stand and no model is asked.
    passthrough = unchanged and not to_reconcile and bool(prior.carried)
    # A conversation is not handed to another provider's model: a review on `requested_model` starts its own.
    resume = prior.resume_run_id is not None and not passthrough and not split and not data.get("requested_model")
    issue_comments = [c for c in rt.gh.issue_comments(repo, number) if MARKER not in c.body]
    fu.update(
        {
            "same_head": prior.same_head,
            "prior_rounds": prior.prior_rounds,
            "reconcile_threads": {c.thread_id: c.to_state() for c in to_reconcile},
            "open_fingerprints": [c.fingerprint for c in candidates if c.fingerprint],
            # The earlier review's unposted findings, to be checked against this head (review stage), and what it is built on.
            "carried": list(prior.carried),
            "passthrough": passthrough,
            "resume_run_id": prior.resume_run_id if resume else None,
            "resume_applies": could_show_before(s, prior.resume_run_id) if resume and prior.resume_run_id else None,
        }
    )
    out: dict[str, Any] = {
        "workdir": str(workdir),
        "pr_base_sha": pr.base_sha,
        "merge_base": co.base_sha,
        "title": pr.title,
        "followup": fu,
    }
    reviewers = 1
    if split:
        big = _workspace(rt, {**base, "large": {}}, fit=False)
        big_scope = followup.scope_of(
            follow_up_interdiff(co, fu, fmt=rt.diff_format, fit=False), big.diff, prior.unreviewed
        )
        scope_diff = big_scope if big_scope is not None else big.diff
        plan = large.make_plan(scope_diff)
        if plan.total_chars > large.MAX_LARGE_CHARS:
            raise TooLarge(
                f"too large to review: its diff is {plan.total_chars:,} characters (the most read is {large.MAX_LARGE_CHARS:,})"
            )
        reviewers = len(plan.groups)
        owner = {p: g.index for g in plan.groups for p in g.paths}
        groups: dict[str, dict[str, Any]] = {}
        envelopes: dict[str, str] = {}
        for g in plan.groups:
            mine_threads = [c for c in candidates if (owner.get(c.path) or 1) == g.index]
            refs = {
                i: c for i, c in followup.numbered(prior.carried).items() if owner.get(str(c.get("path"))) == g.index
            }
            groups[str(g.index)] = {
                "reconcile": [c.thread_id for c in mine_threads if c.kind in ("code_changed", "replied")],
                "carried": list(refs),
            }
            envelopes[str(g.index)] = followup.build_followup_envelope(
                pr,
                big.diff,
                None if big_scope is None else big_scope,
                prior,
                mine_threads,
                issue_comments,
                rebased=rebased,
                conventions=conventions,
                checks=checks_desc,
                carried=refs,
                scope_blocks=[SCOPE_MARK],
            )
        fu.update(
            {
                "large": True,
                "groups": groups,
                # Findings on files the new commits do not touch (and no group reads) stand as they were: nobody is asked about them.
                "untouched": [
                    i for i, c in followup.numbered(prior.carried).items() if str(c.get("path")) not in owner
                ],
            }
        )
        out.update(
            {
                "files": len(scope_diff.files),
                "elided": [f.path for f in scope_diff.files if f.elided is not None],
                "diff_chars": plan.total_chars,
                "large": {"plan": plan.to_json(), "head": "", "existing": "", "why": why, "envelopes": envelopes},
            }
        )
        active = scope_diff
    else:
        out["envelope"] = followup.build_followup_envelope(
            pr,
            ws.diff,
            scope,
            prior,
            candidates,
            issue_comments,
            rebased=rebased,
            conventions=conventions,
            checks=checks_desc,
            resume=resume,
        )
        active = scope if scope is not None else ws.diff
        out.update(
            {
                "files": len(active.files),
                "elided": [f.path for f in active.files if f.elided is not None],
                "diff_chars": active.size_chars,
            }
        )
    status = rt.statuses.get((repo, number, expected))
    if status is not None:
        status.followup_plan(
            rebased=rebased,
            files=len(active.files),
            added=sum(f.added for f in active.files),
            removed=sum(f.removed for f in active.files),
            threads_replied=sum(1 for c in to_reconcile if c.kind == "replied"),
            threads_changed=sum(1 for c in to_reconcile if c.kind == "code_changed"),
            prior_head_sha=prior.last_head_sha,
            carried=len(prior.carried),
            resumed=resume,
            same_head=prior.same_head,
            reviewers=reviewers,
        )
    return out


def context_stage(rt: ReviewRuntime) -> pipelines.DeterministicStage:
    def run(s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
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
        base = {
            **data,
            "workdir": str(workdir),
            "pr_base_sha": pr.base_sha,
            "merge_base": "",
            "pr_lines": pr.additions
            + pr.deletions,  # what the model draw knows of the pull request's size (review/context.py)
            "pr_files": pr.changed_files,
        }
        status = rt.statuses.get((repo, number, expected))
        if status is not None and not status.model:  # the status line says which model once the draw (sized) is known
            status.model = modelshare.pick_for(rt, base)
        co = checkout(rt.gh.clone_url(repo), expected, pr.base_sha, workdir, token=rt.gh.fresh_token() or None)
        base["merge_base"] = co.base_sha
        ws = _workspace(rt, base)
        checks_desc = [f"{n}: {c.description or ' '.join(c.argv)}" for n, c in sorted(ws.checks.items())]
        conventions = rt.cfg.for_repo(repo).conventions
        prior = (
            None
            if pinned or data.get("fresh")
            else followup.find_prior_session(s, repo, number, expected, same_head=bool(data.get("retrigger")))
        )
        if prior is not None:
            return follow_up_context(rt, s, data, pr, co, ws, prior, base, workdir, checks_desc, conventions)

        why = size_reason(*ws.diff.counted_size())
        refused = str(data.get("split_refused") or "")  # nobody asked for this review, so it is not split (dispatcher)
        if why is not None and rt.enforce_size and (not rt.large_prs or refused):
            raise TooLarge(f"{why}. Note that {refused}" if refused else why)
        elided = [f.path for f in ws.diff.files if f.elided is not None]
        # A back-test reviews the code as it stood: the comments written since (the reviewers' own findings and the fixes) are not shown.
        prior_comments = [] if pinned else rt.gh.review_comments(repo, number)
        prior_issue = [] if pinned else [c for c in rt.gh.issue_comments(repo, number) if MARKER not in c.body]
        prior_reviews = [] if pinned else rt.gh.reviews(repo, number)
        mid = (
            why is None and rt.large_prs and not refused and rt.split_chars > 0 and ws.diff.size_chars > rt.split_chars
        )
        plan: large.Plan | None = None
        big = ws  # replaced by the unfitted workspace when the diff is split between reviewers
        if (why is not None and rt.large_prs) or mid:
            # Over the limits: each reviewer's opening message is built from `head` (everything but the diff) when its stage starts.
            big = _workspace(rt, {**base, "large": {}}, fit=False)
            plan = large.make_plan(
                big.diff, group_chars=large.MID_GROUP_CHARS if mid else None, min_groups=2 if mid else 1
            )
            if mid and len(plan.groups) < 2:
                plan = None  # one file cannot be split between reviewers: the pull request is read as before (and by every pass)
            elif mid:
                why = (
                    f"split between reviewers: its diff is {ws.diff.size_chars:,} characters (over {rt.split_chars:,})"
                )
        if plan is not None and why is not None:
            if plan.total_chars > large.MAX_LARGE_CHARS:
                raise TooLarge(
                    f"too large to review: its diff is {plan.total_chars:,} characters (the most read is {large.MAX_LARGE_CHARS:,})"
                )
            nonce = secrets.token_hex(6)
            head = envelope_head(
                pr,
                len(big.diff.files),
                big.diff.base_sha,
                big.diff.head_sha,
                conventions=conventions,
                checks=checks_desc,
                nonce=nonce,
            )
            return {
                "workdir": str(workdir),
                "pr_base_sha": pr.base_sha,
                "merge_base": co.base_sha,
                "title": pr.title,
                "files": len(big.diff.files),
                "elided": [f.path for f in big.diff.files if f.elided is not None],
                "diff_chars": plan.total_chars,
                "large": {
                    "plan": plan.to_json(),
                    "head": "\n".join(head),
                    "existing": render_existing(nonce, prior_comments, prior_issue, prior_reviews),
                    "why": why,
                    "mid": mid,  # split by `split_chars` under the size limits: it posts under `max_comments`, not the large limit
                },
            }
        envelope = build_envelope(
            pr,
            ws.diff,
            prior_comments,
            prior_issue,
            prior_reviews,
            conventions=conventions,
            checks=checks_desc,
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


MAX_PASSES = 3  # a third pass added no recall (docs/review-prompt-changes.md), so more are not offered
REVIEW_MAX_OUTPUT_TOKENS = 16_384
REVIEW_MAX_INPUT_TOKENS = 3_000_000
# The input budget is the sum over turns of the prompt each turn re-reads, so a long review of a large pull request reaches 3M well before its turn budget
# (2026-12-13: group reviewers ended `budget_exhausted` at 30 to 42 of 70 to 100 turns). It grows with the turns allowed; `max_cost_usd` is the real bound.
REVIEW_INPUT_TOKENS_PER_TURN = 100_000


@dataclass
class Scope:
    """What one stage of a large review reads: the files it owns (its completion gate accepts findings only there) and the pages of their
    diff, of which it is given the first and fetches the rest with `DiffPage`."""

    paths: list[str] | None = None
    pages: list[str] | None = None
    index: int | None = None  # the group's number in the plan, for what a follow-up asks of just this group


_PAGES: dict[tuple[str, tuple[str, ...]], list[str]] = {}
_PAGES_KEPT = 32


def _pages(rt: ReviewRuntime, data: dict[str, Any], paths: list[str]) -> list[str]:
    """The pages of a file list's diff, cached per checkout: the stage builds its message, its tools and its turn budget from the same pages."""
    key = (str(data["workdir"]), tuple(paths))
    if key not in _PAGES:
        ws = _workspace(rt, data, fit=False)
        diff = ws.diff
        fu = cast(dict[str, Any] | None, data.get("followup"))
        if (
            fu is not None
        ):  # a follow-up reads the changes since the earlier review (and the files it missed), not the whole PR
            diff = follow_up_scope(ws.co, fu, ws.diff, fmt=rt.diff_format, fit=False) or ws.diff
        while len(_PAGES) >= _PAGES_KEPT:
            _PAGES.pop(next(iter(_PAGES)))
        _PAGES[key] = large.render_pages(large.files_in(diff, paths), diff.fmt)
    return _PAGES[key]


def applies(data: dict[str, Any], opening: str) -> dict[str, bool] | None:
    """`tool_applies` for a review's run. A conversation carried on with nothing pushed keeps its system prompt and is not sent the files
    again, so it keeps what the earlier run could have been shown; None (not recorded, so `impact` judges by the stored files) when that
    run does not say either."""
    fu = cast(dict[str, Any] | None, data.get("followup"))
    if fu is not None and fu.get("resume_run_id") and "<changed_files>" not in opening:
        return cast(dict[str, bool] | None, fu.get("resume_applies"))
    return kindnotes.could_show(kindnotes.changed_paths(opening))


def review_stage(
    rt: ReviewRuntime,
    name: str = "review",
    *,
    skip: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
    tolerate: bool = False,
    system: Callable[[dict[str, Any]], str] | None = None,
    message: Callable[[dict[str, Any]], str] | None = None,
    scope: Callable[[dict[str, Any]], Scope] | None = None,
    turns: Callable[[dict[str, Any]], int] | None = None,
    unlike: Sequence[str] = (),
) -> pipelines.AgentStage:
    """One review agent. The extra passes are copies of the first (same message, prompt, model and tools) under another stage name; a copy is
    `tolerate`d, so one that fails does not lose what the first pass and the others found. The reviewers of a large pull request differ in
    what they are told and what they may read (`system`, `message`, `scope`, `turns`). `unlike` names the earlier stages whose models this one
    would rather not run on: another model of the same group is asked first, when the group has one (`llm.preferring`)."""

    def build_spec(data: dict[str, Any]) -> engine.RunSpec:
        is_followup = bool(data.get("followup"))
        max_turns = turns(data) if turns else rt.max_turns
        if is_followup and turns is None:
            max_turns = min(max_turns, followup.followup_turns(data))
        prompt = (system(data) if system else SYSTEM_PROMPT) + (followup.FOLLOWUP_RULES if is_followup else "")
        now = shares.effective(shares_for(rt, data), force=["run_python"] if rt.sandbox else [])
        sandbox_engine = engine_for(rt, data)
        prompt += toolnotes.text(
            now, data, sandbox_engine
        )  # the notes of the tools this review is offered (run_python, History)
        model = modelshare.pick_for(rt, data)
        opening = message(data) if message else str(data["envelope"])
        prompt += kindnotes.text(now, data, opening)
        return engine.RunSpec(
            template_name=TEMPLATE_NAME,
            model=model,
            reasoning_effort=effort_for(rt, model, data),
            effort_choices=effort_choices_for(rt, model) if name == "review" else [],
            priority="high",
            system_prompt=prompt,
            initial_user_message=opening,
            # The back-test (2026-12-06) found the 2048-token default ended a first turn with no tool call, and the
            # 500k input budget stopped a large PR at 20 calls (each turn re-reads the growing history). Spend is
            # bounded by `max_cost_usd` and `max_turns`, so the token limits only need to be out of their way.
            max_tokens=REVIEW_MAX_OUTPUT_TOKENS,
            context_policy=context_policy_for(rt, data),
            budgets=engine.RunBudgets(
                max_turns=max_turns,
                max_cost_usd=rt.max_cost_usd,
                context_restarts=restarts_for(rt, data),
                max_tokens_in=max(REVIEW_MAX_INPUT_TOKENS, max_turns * REVIEW_INPUT_TOKENS_PER_TURN),
            ),
            context={
                "workload": "github-review",
                "stage": name,
                "repo": data["repo"],
                "number": data["number"],
                "head_sha": data["head_sha"],
                "followup": is_followup,
                "tool_draws": offered(
                    now, data, sandbox_engine
                ),  # which tools this review was offered, for the runs to be told apart afterwards
                "tool_shares": shares_for(rt, data),
                **({"tool_applies": could} if (could := applies(data, opening)) is not None else {}),
                "tool_reveal": reveal_for(rt, data),
                "context_restarts": restarts_for(rt, data),
                # only when it serves this review's `run_python`, so a comparison never counts a review that had no tool
                **(
                    {"sandbox_engine": sandbox_engine}
                    if sandbox_engine and codetools.chosen(now, data, sandbox_engine)
                    else {}
                ),
                **context_facts(rt, data),
                **policy.as_context(data),
            },
        )

    def build_tools(data: dict[str, Any]) -> ToolGroup:
        sc = scope(data) if scope else None
        # A group's reviewer is shown, and held to, the whole diff of its files: the single review's size fit would elide hunks its pages show.
        ws = _workspace(rt, data, paths=sc.paths if sc else None, fit=sc is None)
        fu = cast(dict[str, Any] | None, data.get("followup"))
        interdiff: ReviewDiff | None = None
        reconcile_ids: tuple[str, ...] = ()
        carried: dict[int, dict[str, Any]] = {}
        if fu is not None:
            reconcile_ids = tuple(str(k) for k in cast(dict[str, Any], fu.get("reconcile_threads") or {}))
            carried = followup.numbered(cast(list[dict[str, Any]], fu.get("carried") or []))
            # A group reviewer of a split follow-up is asked about its own files' threads and findings, and held to its files' new lines.
            mine = (
                cast(dict[str, Any], cast(dict[str, Any], fu.get("groups") or {}).get(str(sc.index)))
                if sc and sc.index
                else None
            )
            if mine is not None:
                reconcile_ids = tuple(str(i) for i in mine["reconcile"])
                carried = {i: carried[i] for i in cast(list[int], mine["carried"])}
            full = _workspace(rt, data, fit=False).diff if sc is not None else ws.diff
            interdiff = follow_up_scope(ws.co, fu, full, fmt=rt.diff_format, fit=sc is None)
            if interdiff is not None and sc is not None and sc.paths is not None:
                interdiff = large.subdiff(interdiff, sc.paths)
        threads: dict[str, str] = {}
        thread_lines: dict[str, int] = {}
        shown: dict[str, frozenset[int]] = {}
        if fu is not None:
            to_reconcile = cast(dict[str, dict[str, Any]], fu.get("reconcile_threads") or {})
            threads = {str(k): str(v.get("path") or "") for k, v in to_reconcile.items()}
            thread_lines = {
                str(k): int(v["current_line"]) for k, v in to_reconcile.items() if v.get("current_line") is not None
            }
            # The run's opening message holds the new lines (a resumed review's too); after a rebase it has to read.
            if interdiff is not None and not fu.get("rebased"):
                # A split review's opening holds only the first page of its diff.
                first = sc.pages[0] if sc is not None and sc.pages and len(sc.pages) > 1 else None
                shown = {
                    f.path: f.anchors
                    for f in interdiff.files
                    if f.elided is None and (first is None or f.path in first)
                }
        if fu is not None:
            for tid in reconcile_ids:  # a group reviewer's own threads: the others' code was not in its message
                v = cast(dict[str, dict[str, Any]], fu.get("reconcile_threads") or {}).get(tid) or {}
                if span := cast(list[int] | None, v.get("now_lines")):
                    path = str(v.get("path") or "")
                    shown[path] = shown.get(path, frozenset()) | frozenset(range(span[0], span[1] + 1))
        tools = review_tools(
            ws,
            threads=threads,
            thread_lines=thread_lines,
            shown=shown,
            not_shown=large.not_shown(
                interdiff if interdiff is not None else ws.diff, sc.pages if sc is not None else None
            ),
            interdiff=interdiff,
            reconcile_ids=reconcile_ids,
            carried=carried,
            max_findings=rt.max_findings,
            pictures=images.sees_images(modelshare.pick_for(rt, data)),
            others=siblings_for(rt, str(data["repo"])),
        )
        if sc is not None and sc.pages and len(sc.pages) > 1:
            tools.insert(-1, large.make_diff_page(sc.pages))  # before `Complete`, which stays last
        tools.insert(
            -1, make_read_tool()
        )  # reads back a result held as an artifact (a large one, or one stubbed after an overflow)
        if rt.report_findings:
            tools.insert(-1, make_report_findings(ws.diff, max_findings=rt.max_findings))
        now = shares.effective(shares_for(rt, data), force=["run_python"] if rt.sandbox else [])
        deps = dependencies_for(rt, ws, str(data["repo"]))
        tools.insert(-1, make_dependency(deps))  # withheld by its share
        if runbox.available():
            tools.insert(-1, runbox.make_run_code(runbox.RunBox(ws, runbox.box_of(ws.co.path), deps)))  # and by its
        if codetools.chosen(now, data, engine_for(rt, data)):
            for spec in reversed(codetools.make_run_python(ws, engine_for(rt, data))):
                tools.insert(-1, spec)  # before `Complete`, which stays last
        tools.insert(
            -1, make_report_problem_tool()
        )  # withheld by its share (default 0) from every review but the drawn ones
        tools = shares.apply(tools, now, data)
        status = rt.statuses.get((str(data["repo"]), int(data["number"]), str(data["head_sha"])))
        if status is not None:
            tools = watch_tools(tools, status)
        if (
            rt.watch_head_s and rt.post_reviews and not data.get("pinned")
        ):  # a review of an old head is stopped, keeping what it has found
            tools = interrupt.watch_head(
                tools, rt.gh, str(data["repo"]), int(data["number"]), str(data["head_sha"]), every_s=rt.watch_head_s
            )
        return group_of(rt, tools, data)

    def start(s: Session, data: dict[str, Any]) -> pipelines.StageStart | None:
        fu = cast(dict[str, Any] | None, data.get("followup"))
        run_id = fu.get("resume_run_id") if fu is not None else None
        if not run_id:
            return None
        return followup.resume_start(s, int(run_id), str(data["envelope"]), model=modelshare.pick_for(rt, data))

    def start_unlike(_s: Session, data: dict[str, Any]) -> pipelines.StageStart | None:
        used = [str((_outcome(data, n) or {}).get("served_by") or "") for n in unlike]
        avoid = list(dict.fromkeys(m for m in used if m))
        return pipelines.StageStart(state={"avoid": avoid}) if avoid else None

    return pipelines.AgentStage(
        name=name,
        build_spec=build_spec,
        build_tools=build_tools,
        skip=skip,
        tolerate=tolerate,
        collect=_collect,
        start=start if name == "review" else start_unlike if unlike else None,
    )


def _collect(s: Session, run: AgentRun, outcome: dict[str, Any]) -> dict[str, Any]:
    """The stage's outcome with its reported findings, and which of the group's models did it: `served_by` (empty for a named model, so left
    out), and for a later pass the models it was asked to `avoid`, so a pass that did get another model can be told from one that could not."""
    out = reported.collect(s, run, outcome)
    state = cast(dict[str, Any], json.loads(run.state_json))
    if run.resolved_model and is_agent_id(run.resolved_model):
        out = {**out, "answered_by": run.resolved_model}
    return {**out, **{k: state[k] for k in ("served_by", "avoid") if state.get(k)}}


def _outcome(data: dict[str, Any], name: str) -> dict[str, Any] | None:
    out = data.get(name)
    return cast(dict[str, Any], out) if isinstance(out, dict) else None


def _first_pass_done(data: dict[str, Any]) -> dict[str, Any] | None:
    """A pass beyond the first runs only for a full review whose first pass finished; a follow-up review (one push since the last) is one pass."""
    first = _outcome(data, "review")
    ok = first is not None and first.get("status") == "done" and not data.get("followup") and not data.get("large")
    return None if ok else {"status": "skipped"}


def _is_large(data: dict[str, Any]) -> bool:
    """A pull request over the size limits (not one only split by `split_chars`): it posts under `large_max_comments`."""
    lg = data.get("large")
    return bool(lg) and not (isinstance(lg, dict) and cast(dict[str, Any], lg).get("mid"))


def _not_large(data: dict[str, Any]) -> dict[str, Any] | None:
    """The single reviewer does not run for a large pull request: its group reviewers do. Nor does it when the code is the same as when the
    earlier review (whose findings were never posted) was made: those findings stand as they are."""
    fu = cast(dict[str, Any] | None, data.get("followup"))
    if fu is not None and fu.get("passthrough"):
        return {
            "status": "done",
            "passthrough": True,
            "findings": list(cast(list[dict[str, Any]], fu.get("carried") or [])),
            "summary": f"No code changed since {str(fu.get('last_head_sha'))[:8]} and nobody replied: the earlier review's findings stand.",
        }
    return {"status": "skipped"} if data.get("large") else None


def _plan(data: dict[str, Any]) -> large.Plan:
    return large.Plan.from_json(cast(dict[str, Any], cast(dict[str, Any], data["large"])["plan"]))


def _group_of(data: dict[str, Any], gi: int) -> large.Group | None:
    if not data.get("large"):
        return None
    groups = _plan(data).groups
    return groups[gi - 1] if gi <= len(groups) else None


def _stopped(rt: ReviewRuntime, data: dict[str, Any]) -> dict[str, Any] | None:
    """A stage that has not started when the PR is pushed to does not start: its files are recorded as unreviewed and the next review reads them."""
    if not rt.watch_head_s or not rt.post_reviews or data.get("pinned"):
        return None
    now = interrupt.moved(rt.gh, str(data["repo"]), int(data["number"]), str(data["head_sha"]))
    return {"status": "skipped", "moved": now} if now else None


def worker_stage(rt: ReviewRuntime, gi: int) -> pipelines.AgentStage:
    """The reviewer of group `gi` of a large pull request: the group's diff in pages and the list of every changed file. A group the plan
    does not have is skipped; a reviewer that fails is `tolerate`d, so the other groups' findings are still posted."""

    def group(data: dict[str, Any]) -> large.Group:
        g = _group_of(data, gi)
        if g is None:  # the stage's skip keeps it from running without a group
            raise LookupError(f"the plan has no group {gi}")
        return g

    def pages_of(data: dict[str, Any]) -> list[str]:
        return _pages(rt, data, group(data).paths)

    def system(data: dict[str, Any]) -> str:
        pages = pages_of(data)
        paged = (
            f" (its diff is {len(pages)} pages; the first is below and `DiffPage` returns the others)"
            if len(pages) > 1
            else ""
        )
        return SYSTEM_PROMPT + large.GROUP_PROMPT.format(
            index=gi, count=len(_plan(data).groups), paged=paged, turns=large.turn_target(len(pages))
        )

    def message(data: dict[str, Any]) -> str:
        lg = cast(dict[str, Any], data["large"])
        ws = _workspace(rt, data, fit=False)
        fu = cast(dict[str, Any] | None, data.get("followup"))
        if (
            fu is not None
        ):  # a split follow-up: the group's envelope, built when the context ran, with its own files where the mark is
            diff = follow_up_scope(ws.co, fu, ws.diff, fmt=rt.diff_format, fit=False) or ws.diff
            mine = "\n".join(
                [
                    "<changed_files>",
                    large.manifest(diff, _plan(data), group(data)),
                    "</changed_files>",
                    large.group_opening(diff, group(data), pages_of(data)),
                ]
            )
            return str(cast(dict[str, Any], lg["envelopes"])[str(gi)]).replace(SCOPE_MARK, mine)
        return "\n".join(
            [
                str(lg["head"]),
                "<changed_files>",
                large.manifest(ws.diff, _plan(data), group(data)),
                "</changed_files>",
                large.group_opening(ws.diff, group(data), pages_of(data)),
                str(lg["existing"]),
                "Review your part of this pull request and finish with Complete.",
            ]
        )

    return review_stage(
        rt,
        f"w{gi}",
        system=system,
        message=message,
        scope=lambda data: Scope(paths=group(data).paths, pages=pages_of(data), index=gi),
        turns=lambda data: large.worker_turns(len(pages_of(data))),
        skip=lambda data: (
            {"status": "skipped"}
            if _group_of(data, gi) is None
            else _stopped(rt, data)  # no such group; or the PR was pushed to
        ),
        tolerate=True,
    )


def worker_names() -> list[str]:
    return [f"w{i}" for i in range(1, large.MAX_GROUPS + 1)]


def large_merge(rt: ReviewRuntime, data: dict[str, Any]) -> dict[str, Any]:
    """The findings of the group reviewers, pooled like the passes' (the groups' files are disjoint, so this only drops repeats at the seams)."""
    outcomes = [(n, o) for n in worker_names() if (o := _outcome(data, n)) is not None]
    done = [(n, o) for n, o in outcomes if o.get("status") == "done"]
    planned = len(_plan(data).groups)
    stopped = any(o.get("moved") or o.get("cut") for _, o in outcomes)
    if not done and not stopped:
        # Nothing was read to the end: the run fails (and is asked again), rather than posting an empty review as if the pull request were clean.
        raise RuntimeError(f"none of the {planned} reviewers of this large pull request finished")
    # What a reviewer that stopped early (blocked, out of turns) had already found is kept with the finished ones'.
    usable = [(n, o) for n, o in outcomes if o.get("status") == "done" or o.get("findings")]
    cands = passes.candidates_of(usable)
    kept, info = passes.pool(cands, rt.min_confidence)
    info["stages"] = {n: sum(1 for c in cands if c["stage"] == n) for n, _ in usable}
    summaries = [str(o.get("summary") or "") for _, o in done]
    note = (
        ""
        if len(done) == planned
        else f" ({planned - len(done)} of {planned} reviewers did not finish, so part of this pull request was not read)"
    )
    review: dict[str, Any] = {
        "status": "done",
        "findings": kept,
        "summary": (" ".join(x for x in summaries if x) + note)[:2000],
    }
    fu = cast(dict[str, Any] | None, data.get("followup"))
    if (
        fu is not None
    ):  # a split follow-up: what each group answered about its files' threads and earlier findings, and what stands untouched
        carried = followup.numbered(cast(list[dict[str, Any]], fu.get("carried") or []))
        # A group that was stopped before it answered did not check its files' findings: they stand as they were, for the next review.
        groups = cast(dict[str, Any], fu.get("groups") or {})
        answered = {n for n, o in usable if o.get("carried_updates") is not None}
        unanswered = [
            i for gi, g in groups.items() if f"w{gi}" not in answered for i in cast(list[int], g.get("carried") or [])
        ]
        keep = [
            *(carried[i] for i in cast(list[int], fu.get("untouched") or [])),
            *(k for _, o in usable for k in followup.kept_carried(carried, o.get("carried_updates"))),
            *(carried[i] for i in unanswered),
        ]
        review["findings"] = [*keep, *kept]
        review["thread_updates"] = [u for _, o in done for u in cast(list[Any], o.get("thread_updates") or [])]
        review["carried_kept"] = len(keep)
    # The files of the reviewers that did not read to the end, for the next review to read whole.
    finished = {n for n, o in outcomes if o.get("status") == "done" and not o.get("cut")}
    unread = [p for g in _plan(data).groups if f"w{g.index}" not in finished for p in g.paths]
    return {
        "candidates": cands,
        "pool": info,
        "review": review,
        "coverage": {"unreviewed": unread, "cut": False},
    }


def followup_merge(data: dict[str, Any]) -> dict[str, Any]:
    """A follow-up review's findings are the earlier review's unposted findings that still hold (the answers in `carried_updates`, on the
    lines they are at now) and the new ones it found, so the next round, like the post stage, has the whole set in one place."""
    fu = cast(dict[str, Any], data["followup"])
    carried = cast(list[dict[str, Any]], fu.get("carried") or [])
    first = _outcome(data, "review")
    if not carried or first is None or first.get("status") != "done" or first.get("passthrough"):
        return {}
    kept = followup.kept_carried(followup.numbered(carried), first.get("carried_updates"))
    own = {followup.finding_fingerprint(str(k.get("path")), str(k.get("category")), str(k.get("title"))) for k in kept}
    new = [
        f
        for f in cast(list[dict[str, Any]], first.get("findings") or [])
        if followup.finding_fingerprint(str(f.get("path")), str(f.get("category")), str(f.get("title"))) not in own
    ]
    summary = (
        f"{first.get('summary') or ''} {len(kept)} of {len(carried)} findings of the earlier review still hold.".strip()
    )
    return {
        "review": {**first, "findings": [*kept, *new], "summary": summary[:2000], "carried_kept": len(kept)},
    }


def pass_stage(rt: ReviewRuntime, n: int) -> pipelines.AgentStage:
    """The nth independent pass. Its worth is what the passes before it missed, so it prefers a model of the group that none of them ran on."""
    return review_stage(
        rt,
        f"pass{n}",
        skip=lambda data: _first_pass_done(data) or _stopped(rt, data),
        tolerate=True,
        unlike=["review", *(f"pass{k}" for k in range(2, n))],
    )


def merge_stage(rt: ReviewRuntime, names: list[str]) -> pipelines.DeterministicStage:
    """Pool the findings of the passes that finished into the one review outcome the post stage reads. Every finding stays in `candidates`."""

    def run(_s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
        if data.get("large"):
            return large_merge(rt, data)
        out = followup_merge(data) if data.get("followup") else pooled(data)
        # What the next review needs to know of this one: a reviewer stopped by a push (its `Complete` is marked `cut`) did not read everything.
        cut = any((o := _outcome(data, n)) is not None and bool(o.get("cut")) for n in names)
        return {**out, "coverage": {"unreviewed": [], "cut": cut}}

    def pooled(data: dict[str, Any]) -> dict[str, Any]:
        if len(names) < 2:
            return {}
        first = _outcome(data, "review")
        done = [(n, o) for n in names if (o := _outcome(data, n)) is not None and o.get("status") == "done"]
        if first is None or first.get("status") != "done":
            return {}
        cands = passes.candidates_of(done)
        kept, info = passes.pool(cands, rt.min_confidence)
        info["stages"] = {n: sum(1 for c in cands if c["stage"] == n) for n, _ in done}
        if len(done) < 2:
            # Only the first pass finished: its review stands exactly as it was, but its candidates (the held ones too) are still recorded.
            return {"candidates": cands, "pool": info}
        summaries = [str(o.get("summary") or "") for _, o in done]
        return {
            "pass1": first,
            "candidates": cands,
            "pool": info,
            "review": {**first, "findings": kept, "summary": " ".join(x for x in summaries if x)[:2000]},
        }

    return pipelines.DeterministicStage(name="merge", fn=run)


# GitHub answers a review POST with a 500, or a rate-limit 403, now and then; the review is already paid for, so the post waits and asks again
# (a POST is not idempotent: before each retry it looks for the review the failed call may have created).
POST_RETRY_WAITS_S: tuple[float, ...] = (5.0, 15.0, 45.0, 120.0)
_sleep = time.sleep


def _transient(e: HttpError) -> bool:
    return e.status >= 500 or e.status == 0 or e.limited or (e.status == 403 and "rate limit" in str(e).lower())


def post_review_retrying(rt: ReviewRuntime, repo: str, number: int, *, head: str, body: str, comments: Any = ()) -> Any:
    comments = list(comments)
    for wait in (*POST_RETRY_WAITS_S, None):
        try:
            return rt.gh.post_review(repo, number, commit_id=head, body=body, comments=comments)
        except HttpError as e:
            if not _transient(e) or wait is None:
                raise
            log.warning("posting the review on %s#%s failed (%s); asking again in %.0f s", repo, number, e, wait)
            _sleep(wait)
            try:
                made = [r for r in rt.gh.reviews(repo, number) if r.commit_id == head and r.body == body]
            except HttpError:
                made = []
            if made:
                return made[-1]  # the failed call went through after all: do not post a second review
    raise AssertionError("unreachable: the last attempt returns or raises")  # pragma: no cover


def post_stage(rt: ReviewRuntime) -> pipelines.DeterministicStage:
    def run(s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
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
        fu = cast(dict[str, Any] | None, data.get("followup"))
        prior_fps = cast(list[str], fu.get("open_fingerprints") or []) if fu is not None else []
        plan = post.plan_post(
            report,
            [] if pinned else rt.gh.review_comments(repo, number),
            head_sha=head,
            model=reviewer_label(
                modelshare.pick_for(rt, data),
                [
                    str(cast(dict[str, Any], v)["answered_by"])
                    for v in data.values()
                    if isinstance(v, dict) and "answered_by" in v
                ],
            ),
            mention_allow=rt.cfg.mention_allow,
            min_confidence=rt.min_confidence,
            max_comments=rt.large_max_comments if _is_large(data) else rt.max_comments,
            prior_fingerprints=prior_fps,
        )
        thread_res = followup.ThreadExecutionResult(rewrites=[], details=[])
        if fu is not None:
            updates, u_problems = followup.parse_thread_updates(outcome.get("thread_updates"))
            problems += u_problems
            thread_res = followup.execute_thread_updates(
                s,
                rt.gh,
                repo,
                number,
                updates,
                cast(dict[str, dict[str, Any]], fu.get("reconcile_threads") or {}),
                post_reviews=rt.post_reviews and not pinned,
                mention_allow=rt.cfg.mention_allow,
            )
        # Recorded as each delivery happens: a reply is out whatever becomes of the review after it.
        run_id = rewrite_run(s, repo, number, data.get("pipeline_run_id"))
        engine.record_outbound_rewrite(s, run_id, "thread_reply", [r.kind for r in thread_res.delivered])
        all_rewrites = [r.kind for r in plan.rewrites] + [r.kind for r in (thread_res.rewrites or [])]
        annotated: list[
            list[str]
        ] = []  # per annotation, the rules that fired on it: recorded when the check run is written

        def clean(text: str, limit: int) -> str:
            out, changes = rewrite_outbound(text, mention_allow=rt.cfg.mention_allow)
            annotated[-1].extend(r.kind for r in changes)
            return out[:limit]

        def annotation(f: Any) -> dict[str, Any]:
            annotated.append([])
            return {
                "path": f.path,
                "start_line": f.line,
                "end_line": max(f.line, f.end_line or f.line),
                "annotation_level": annotation_level(f.severity),
                "title": clean(f.title, 255),
                "message": clean(f.body, 60000),
            }

        result: dict[str, Any] = {
            "findings": len(found),
            "posted": len(plan.posted),
            "threads_resolved": thread_res.resolved,
            "threads_replied": thread_res.replied,
            "thread_updates": thread_res.details or [],
            "held": [{"path": f.path, "line": f.line, "title": f.title, "why": why} for f, why in plan.held],
            "rewrites": all_rewrites,
            "malformed": problems,
            "body": plan.body,
            # What was posted, as check-run annotations on its lines (review/status.py); the text passes the same outbound check as the review.
            "annotations": [annotation(f) for f in plan.posted],
            "annotation_rewrites": annotated,
        }
        has_thread_action = bool(thread_res.resolved or thread_res.replied)
        if not plan.worth_posting and not rt.post_clean:
            if has_thread_action:
                return {"result": {**result, "state": "posted" if (rt.post_reviews and not pinned) else "dry_run"}}
            return {"result": {**result, "state": "clean" if not found else "all_held"}}
        if not rt.post_reviews or pinned:  # an earlier head is history: it is never posted, whatever the setting
            return {"result": {**result, "state": "dry_run"}}
        fallback: list[Rewrite] = []  # what the check changed only for the body fallback
        try:
            review = post_review_retrying(rt, repo, number, head=head, body=plan.body, comments=plan.comments)
        except HttpError as e:
            if e.status != 422:
                raise
            body = post.body_with_findings(plan, mention_allow=rt.cfg.mention_allow, rewrites=fallback)
            review = post_review_retrying(rt, repo, number, head=head, body=body)
            result["fallback"] = "findings placed in the review body: GitHub refused a line comment"
        engine.record_outbound_rewrite(s, run_id, "review", [r.kind for r in [*plan.rewrites, *fallback]])
        return {"result": {**result, "state": "posted", "review_id": review.id}}

    return pipelines.DeterministicStage(name="post", fn=run)


def rewrite_run(s: Session, repo: str, number: int, pipeline_run_id: int | None) -> int | None:
    """The run an `outbound_rewrite` event of a review hangs on: the review's latest reviewer run, or, for one that ran none (an earlier
    review's findings passed through), the latest of the pull request's earlier reviews."""
    latest = sqlalchemy.select(AgentRun.id).order_by(AgentRun.id.desc()).limit(1)
    own = s.scalar(latest.where(AgentRun.pipeline_run_id == pipeline_run_id)) if pipeline_run_id is not None else None
    if own is not None:
        return own
    earlier = latest.join(PrReview, PrReview.pipeline_run_id == AgentRun.pipeline_run_id)
    return s.scalar(earlier.where(PrReview.repo == repo, PrReview.number == number))


def build_pipeline(rt: ReviewRuntime) -> pipelines.Pipeline:
    """context, review, then (when `rt.passes` is above 1) the other passes, then the merge that pools them, then post. A large pull request
    skips the review and the passes: its group reviewers run instead (`worker_stage`), and the merge pools those."""
    if not 1 <= rt.passes <= MAX_PASSES:
        raise ValueError(f"passes is 1 to {MAX_PASSES}, not {rt.passes!r}")
    extra = [pass_stage(rt, n) for n in range(2, rt.passes + 1)]
    stages: list[pipelines.PipelineStage] = [context_stage(rt), review_stage(rt, skip=_not_large), *extra]
    if rt.large_prs:
        stages += [worker_stage(rt, i) for i in range(1, large.MAX_GROUPS + 1)]
    stages.append(merge_stage(rt, ["review", *(st.name for st in extra)]))
    return pipelines.Pipeline(name=PIPELINE_NAME, stages=[*stages, post_stage(rt)])
