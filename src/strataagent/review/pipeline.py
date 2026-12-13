"""The `github.pr-review` pipeline: context, review, post (agent-design `spec/forge-on-keel/pr-review-fix.pipeline.json`
without its fix stage, and `spec/review.md` §6's single-stage run shape).

    context  deterministic  read the PR, check out the exact head SHA, build the diff, gather what has been said
    review   agent          read-only tools over the checkout; ends with findings through the completion gate
    post     deterministic  hold back repeats, rewrite outbound text, post one review if the head is still current

The checkout lives on disk between stages and is rebuilt from the recorded SHAs when it is missing (a restarted worker),
so a stage never depends on a directory only a dead process knew about. Everything the stages exchange is JSON in the
pipeline run's state, which is also the record of what the review saw."""

import contextlib
from collections.abc import Callable
import logging
import os
import secrets
import shutil
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from sqlalchemy.orm import Session
from strata_python.gitrepo import Checkout, checkout
from strata_python.http import HttpError

from strataagent import engine, pipelines
from strataagent.review import followup, large, passes, post
from strataagent.review.arms import DEFAULT, ReviewOptions
from strataagent.review.config import ReviewConfig
from strataagent.review.diff import (
    DiffFormat,
    ReviewDiff,
    build_diff,
    build_diff_between,
    ensure_commit_and_is_ancestor,
)
from strataagent.review.envelope import SYSTEM_PROMPT, build_envelope, envelope_head, render_existing, system_prompt
from strataagent.review.findings import Confidence, ReviewReport, parse_findings
from strataagent.review.github import ReviewGitHub
from strataagent.review.seed import build_seed
from strataagent.review.status import MARKER, ReviewStatus, watch_tools
from strataagent.review.tools import ReviewWorkspace, review_tools
from strataagent.tools import ToolGroup, make_complete_tool

log = logging.getLogger(__name__)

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
    # Which arm of the review hypotheses this review runs (`review/arms.py`); the default is the single pass the product runs.
    options: ReviewOptions = DEFAULT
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


def _workspace(
    rt: ReviewRuntime, data: dict[str, Any], *, paths: list[str] | None = None, fit: bool = True
) -> ReviewWorkspace:
    """The checkout, the diff and the tools' settings. A large PR's diff is not fitted to one message (it is paged), and a group's reviewer
    gets the diff restricted to its files, so the completion gate refuses a finding anywhere else."""
    co = _open_checkout(rt, data)
    diff: ReviewDiff = build_diff(co, fmt=rt.diff_format)
    if fit and not data.get("large"):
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
        base = {**data, "workdir": str(workdir), "pr_base_sha": pr.base_sha, "merge_base": ""}
        co = checkout(rt.gh.clone_url(repo), expected, pr.base_sha, workdir, token=rt.gh.token or None)
        base["merge_base"] = co.base_sha
        ws = _workspace(rt, base)
        checks_desc = [f"{n}: {c.description or ' '.join(c.argv)}" for n, c in sorted(ws.checks.items())]
        conventions = rt.cfg.for_repo(repo).conventions
        prior = None if pinned else followup.find_prior_session(s, repo, number, expected)
        if prior is not None:
            rebased = not ensure_commit_and_is_ancestor(co, prior.last_head_sha, expected)
            interdiff: ReviewDiff | None = None
            if not rebased:
                interdiff = build_diff_between(co, prior.last_head_sha, expected, fmt=rt.diff_format)
                interdiff.fit(MAX_DIFF_CHARS)
            size_diff = interdiff if interdiff is not None else ws.diff
            why = size_reason(sum(f.added + f.removed for f in size_diff.files), len(size_diff.files))
            if why is not None and rt.enforce_size:
                raise TooLarge(why)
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
            candidates = followup.classify_threads(threads, interdiff, bot_logins, db_threads, rebased=rebased)
            to_reconcile = [c for c in candidates if c.kind in ("code_changed", "replied")]
            if not rebased and interdiff is not None and not interdiff.files and not to_reconcile:
                raise followup.NothingNew("no code changes or new replies since last review")
            issue_comments = [c for c in rt.gh.issue_comments(repo, number) if MARKER not in c.body]
            envelope = followup.build_followup_envelope(
                pr,
                ws.diff,
                interdiff,
                prior,
                candidates,
                issue_comments,
                rebased=rebased,
                conventions=conventions,
                checks=checks_desc,
            )
            active = interdiff if interdiff is not None else ws.diff
            return {
                "workdir": str(workdir),
                "pr_base_sha": pr.base_sha,
                "merge_base": co.base_sha,
                "title": pr.title,
                "envelope": envelope,
                "files": len(active.files),
                "elided": [f.path for f in active.files if f.elided is not None],
                "diff_chars": active.size_chars,
                "followup": {
                    "last_head_sha": prior.last_head_sha,
                    "rebased": rebased,
                    "prior_rounds": prior.prior_rounds,
                    "reconcile_threads": {c.thread_id: c.to_state() for c in to_reconcile},
                    "open_fingerprints": [c.fingerprint for c in candidates if c.fingerprint],
                },
            }

        opts = rt.options
        why = size_reason(sum(f.added + f.removed for f in ws.diff.files), len(ws.diff.files))
        over = why is not None and rt.enforce_size
        if over and opts.large == "gate":
            raise TooLarge(why or "")
        elided = [f.path for f in ws.diff.files if f.elided is not None]
        prior_comments = [] if pinned else rt.gh.review_comments(repo, number)
        prior_issue = [] if pinned else [c for c in rt.gh.issue_comments(repo, number) if MARKER not in c.body]
        prior_reviews = [] if pinned else rt.gh.reviews(repo, number)
        result: dict[str, Any] = {
            "workdir": str(workdir),
            "pr_base_sha": pr.base_sha,
            "merge_base": co.base_sha,
            "title": pr.title,
        }
        big_pr = over or (
            opts.size_floor > 0 and sum(large.file_chars(f, ws.diff.fmt) for f in ws.diff.files) > opts.size_floor
        )
        if big_pr and opts.large in ("paged", "paged-risk", "partition"):
            # A pull request over the gate, read in pages by one reviewer or split between several (review/large.py). The opening message of
            # each reviewer is built from `head` (everything but the diff) when its stage starts.
            big = _workspace(rt, {**base, "large": {}}, fit=False)
            plan = large.make_plan(
                big.co,
                big.diff,
                mode=opts.large,
                partition=opts.partition,
                page_chars=opts.page_chars,
                max_groups=opts.max_groups,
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
            existing = render_existing(nonce, prior_comments, prior_issue, prior_reviews)
            return {
                **result,
                "files": len(big.diff.files),
                "elided": [f.path for f in big.diff.files if f.elided is not None],
                "diff_chars": plan.total_chars,
                "large": {"plan": plan.to_json(), "head": "\n".join(head), "existing": existing, "why": why},
            }
        extra = ""
        if opts.seed != "off":
            found = build_seed(co, ws.diff, opts.seed)
            extra = found.text
            result["seed"] = found.info()
        if opts.guide:
            from strataagent.review.guide import render_guide

            block, result["guide"] = render_guide(opts.guide, str(data["repo"]), pr.base_sha)
            extra = (extra + "\n" + block).strip() if block else extra
        envelope = build_envelope(
            pr,
            ws.diff,
            # A back-test reviews the code as it stood: the comments written since (the reviewers' own findings and the fixes) are not shown.
            prior_comments,
            prior_issue,
            prior_reviews,
            conventions=conventions,
            checks=checks_desc,
            extra=extra,
        )
        return {
            **result,
            "envelope": envelope,
            "files": len(ws.diff.files),
            "elided": elided,
            "diff_chars": ws.diff.size_chars,
            "size_over_gate": bool(why),
        }

    return pipelines.DeterministicStage(name="context", fn=run)


REVIEW_MAX_OUTPUT_TOKENS = 16_384
REVIEW_MAX_INPUT_TOKENS = 3_000_000


@dataclass
class Scope:
    """What one stage of a large review reads: the files it owns (its completion gate accepts findings only there) and the pages of their
    diff beyond the first, which it fetches with `DiffPage`."""

    paths: list[str] | None = None
    pages: list[str] | None = None


_PAGES: dict[tuple[str, tuple[str, ...]], list[str]] = {}


def _pages(rt: ReviewRuntime, data: dict[str, Any], paths: list[str]) -> list[str]:
    """The pages of a file list's diff, cached per checkout: the stage builds its message, its tools and its turn budget from the same pages."""
    key = (str(data["workdir"]), tuple(paths))
    if key not in _PAGES:
        ws = _workspace(rt, data, fit=False)
        _PAGES[key] = large.render_pages(large.files_in(ws.diff, paths), ws.diff.fmt, rt.options.page_chars)
    return _PAGES[key]


def review_stage(
    rt: ReviewRuntime,
    name: str = "review",
    *,
    system: Callable[[dict[str, Any]], str] | None = None,
    message: Callable[[dict[str, Any]], str] | None = None,
    scope: Callable[[dict[str, Any]], Scope] | None = None,
    turns: Callable[[dict[str, Any]], int] | None = None,
    skip: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
    force_tools: tuple[str, ...] = (),
    log_reads: bool = False,
    tolerate: bool = False,
) -> pipelines.AgentStage:
    """A review agent. The defaults are the product's single pass; the other arguments are how an arm's stages differ."""

    def build_spec(data: dict[str, Any]) -> engine.RunSpec:
        is_followup = bool(data.get("followup"))
        if is_followup:
            prompt = followup.FOLLOWUP_SYSTEM_PROMPT
        else:
            prompt = system(data) if system else system_prompt(rt.options.version_evidence)
        max_turns = turns(data) if turns else rt.max_turns
        return engine.RunSpec(
            template_name=TEMPLATE_NAME,
            model=rt.model,
            priority="high",
            system_prompt=prompt,
            initial_user_message=message(data) if message else str(data["envelope"]),
            # The back-test (2026-12-06) found the 2048-token default ended a first turn with no tool call, and the
            # 500k input budget stopped a large PR at 20 calls (each turn re-reads the growing history). Spend is
            # bounded by `max_cost_usd` and `max_turns`, so the token limits only need to be out of their way.
            max_tokens=REVIEW_MAX_OUTPUT_TOKENS,
            budgets=engine.RunBudgets(
                max_turns=min(max_turns, followup.FOLLOWUP_MAX_TURNS) if is_followup else max_turns,
                max_cost_usd=rt.max_cost_usd,
                max_tokens_in=REVIEW_MAX_INPUT_TOKENS,
            ),
            context={
                "workload": "github-review",
                "stage": name,
                "repo": data["repo"],
                "number": data["number"],
                "head_sha": data["head_sha"],
                "followup": is_followup,
            },
        )

    def build_tools(data: dict[str, Any]) -> ToolGroup:
        sc = scope(data) if scope else None
        ws = _workspace(rt, data, paths=sc.paths if sc else None)
        fu = cast(dict[str, Any] | None, data.get("followup"))
        interdiff: ReviewDiff | None = None
        reconcile_ids: tuple[str, ...] = ()
        if fu is not None:
            reconcile_ids = tuple(str(k) for k in cast(dict[str, Any], fu.get("reconcile_threads") or {}))
            if not fu.get("rebased") and ensure_commit_and_is_ancestor(
                ws.co, str(fu["last_head_sha"]), str(data["head_sha"])
            ):
                interdiff = build_diff_between(
                    ws.co, str(fu["last_head_sha"]), str(data["head_sha"]), fmt=rt.diff_format
                )
                interdiff.fit(MAX_DIFF_CHARS)
        tools = review_tools(
            ws, interdiff=interdiff, reconcile_ids=reconcile_ids, options=rt.options, force=force_tools
        )
        if sc is not None and sc.pages and len(sc.pages) > 1:
            tools.insert(-1, large.make_diff_page(sc.pages))
        if log_reads:
            tools = passes.logged(tools, str(data["workdir"]), name)
        status = rt.statuses.get((str(data["repo"]), int(data["number"]), str(data["head_sha"])))
        return ToolGroup(watch_tools(tools, status) if status is not None else tools)

    return pipelines.AgentStage(
        name=name,
        build_spec=build_spec,
        build_tools=build_tools,
        skip=skip,
        tolerate=tolerate,
        retry=pipelines.RetryPolicy(max_attempts=3, on=("infra_failure", "lease_lost")) if tolerate else None,
    )


def _skip_unless(cond: Callable[[dict[str, Any]], bool]) -> Callable[[dict[str, Any]], dict[str, Any] | None]:
    return lambda data: None if cond(data) else {"status": "skipped"}


def _not_large(data: dict[str, Any]) -> bool:
    return not data.get("large")


def _done(data: dict[str, Any], name: str) -> dict[str, Any] | None:
    out = data.get(name)
    return out if isinstance(out, dict) and out.get("status") == "done" else None  # pyright: ignore[reportUnknownVariableType]


# --- a second look, repeated passes, an appeal (small pull requests) ------------------------------------------------------------


def second_stage(rt: ReviewRuntime) -> pipelines.AgentStage:
    """Fork from the first pass: the opening message again, with what the first pass reported and (for `coverage`) the changed files it never opened."""
    kind = rt.options.second_look

    def message(data: dict[str, Any]) -> str:
        first = cast(dict[str, Any], data.get("review") or {})
        found = [f.model_dump(mode="json") for f in parse_findings(first.get("findings"))[0]]
        ws = _workspace(rt, data)
        opened, _ = passes.read_log(str(data["workdir"]), ["review"])
        changed = [f.path for f in ws.diff.files if f.hunks is not None and f.status != "D"]
        unopened = passes.unopened_files(changed, opened, {f.path for f in ws.diff.files if f.elided is not None})
        brief = passes.second_look_brief(kind, found, str(first.get("summary") or ""), unopened)
        return str(data["envelope"]) + "\n" + brief

    return review_stage(
        rt,
        "second",
        message=message,
        skip=_skip_unless(lambda d: _not_large(d) and _done(d, "review") is not None),
        log_reads=False,
        tolerate=True,
    )


def pass_stage(rt: ReviewRuntime, n: int) -> pipelines.AgentStage:
    """An independent copy of the first pass: the same opening message, prompt, model and tools."""
    return review_stage(rt, f"pass{n}", skip=_skip_unless(_not_large), tolerate=True)


def _dropped(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c["finding"] for c in cands if not passes._postable(c)]  # pyright: ignore[reportPrivateUsage]


def appeal_stage(rt: ReviewRuntime) -> pipelines.AgentStage:
    """A fresh reviewer examines the candidates the post stage would hold for low confidence, and may restore one with code evidence."""

    def message(data: dict[str, Any]) -> str:
        cands = cast(list[dict[str, Any]], data.get("candidates") or [])
        kept = [c["finding"] for c in cands if passes._postable(c)]  # pyright: ignore[reportPrivateUsage]
        return str(data["envelope"]) + "\n" + passes.appeal_brief(_dropped(cands), kept)

    return review_stage(
        rt,
        "appeal",
        message=message,
        skip=_skip_unless(
            lambda d: _not_large(d) and bool(_dropped(cast(list[dict[str, Any]], d.get("candidates") or [])))
        ),
        log_reads=False,
        tolerate=True,
    )


def merge_stage(rt: ReviewRuntime, names: list[str]) -> pipelines.DeterministicStage:
    """Pool what the stages in `names` reported (every finding kept as a candidate with its stage), merge by proximity or by the arm's regroup
    policy, and hand the post stage one ordinary review outcome. Nothing is dropped here without being counted in `regroup`."""
    opts = rt.options

    def run(_s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
        outs = [(n, o) for n in names if (o := _done(data, n)) is not None]
        cands = passes.candidates_of(outs)
        large_run = bool(data.get("large"))
        policy = opts.regroup if large_run else "proximity"
        cap = opts.max_comments if large_run else None
        clusters = cast(list[list[int]] | None, cast(dict[str, Any], data.get("cluster") or {}).get("clusters"))
        kept, info = passes.regroup(cands, policy, cap, clusters)
        info["stages"] = {n: len(passes.candidates_of([(n, o)])) for n, o in outs}
        summaries = [str(o.get("summary") or "") for _, o in outs]
        status = "done" if outs else str(cast(dict[str, Any], data.get("review") or {}).get("status") or "blocked")
        first = data.get("review")
        return {
            "pass1": first,
            "candidates": cands,
            "regroup": info,
            "review": {
                "status": status,
                "summary": " ".join(x for x in summaries if x)[:2000] or "No stage finished.",
                "findings": kept,
            },
        }

    return pipelines.DeterministicStage(name="merge", fn=run)


def restore_stage() -> pipelines.DeterministicStage:
    """Add what the appeal restored to the review, once, by proximity."""

    def run(_s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
        out = _done(data, "appeal")
        if out is None:
            return {}
        review = dict(cast(dict[str, Any], data["review"]))
        cands = cast(list[dict[str, Any]], data.get("candidates") or [])
        restored = passes.candidates_of([("appeal", out)])
        for i, c in enumerate(restored):
            c["id"] = len(cands) + i
        pool = [c for c in cands if passes._postable(c)] + restored  # pyright: ignore[reportPrivateUsage]
        kept, info = passes.regroup(pool, "proximity", None)
        review["findings"] = kept
        return {"review": review, "restored": len(restored), "candidates": cands + restored, "regroup_appeal": info}

    return pipelines.DeterministicStage(name="restore", fn=run)


# --- pull requests over the size gate -------------------------------------------------------------------------------------------


def _plan(data: dict[str, Any]) -> large.Plan:
    return large.Plan.from_json(cast(dict[str, Any], data["large"]["plan"]))


def _group_of(data: dict[str, Any], gi: int) -> large.Group | None:
    if not data.get("large"):
        return None
    groups = _plan(data).groups
    return groups[gi - 1] if gi <= len(groups) else None


def _closing(extra: str = "") -> str:
    return "Review this pull request and finish with Complete." if not extra else extra


def worker_stage(rt: ReviewRuntime, gi: int, lens: str | None = None) -> pipelines.AgentStage:
    """The reviewer of group `gi` (optionally through one lens of the grid): the group's diff in pages, the manifest of everything else."""
    name = f"w{gi}" + (f"_{lens}" if lens else "")

    def pages_of(data: dict[str, Any]) -> list[str]:
        group = _group_of(data, gi)
        assert group is not None
        return _pages(rt, data, group.paths)

    def system(data: dict[str, Any]) -> str:
        plan = _plan(data)
        group = _group_of(data, gi)
        assert group is not None
        pages = pages_of(data)
        turns = large.turn_target(len(pages))
        base = system_prompt(rt.options.version_evidence)
        if plan.mode == "partition":
            paged = (
                f" (its diff is {len(pages)} pages; the first is below and `DiffPage` returns the others)"
                if len(pages) > 1
                else ""
            )
            text = large.GROUP_PROMPT.format(index=gi, count=len(plan.groups), paged=paged, turns=turns)
        else:
            order = (
                "riskiest files first: a file that changes something other files use comes before one that does not"
                if plan.mode == "paged-risk"
                else "in patch order"
            )
            text = large.PAGED_PROMPT.format(order=order, turns=turns)
        if lens:
            text += "\n\n" + large.LOCAL_LENSES[lens]
        return base + text

    def message(data: dict[str, Any]) -> str:
        plan = _plan(data)
        group = _group_of(data, gi)
        assert group is not None
        ws = _workspace(rt, data, fit=False)
        pages = pages_of(data)
        lg = cast(dict[str, Any], data["large"])
        parts = [
            str(lg["head"]),
            "<changed_files>",
            large.manifest(ws.diff, plan, group if plan.mode == "partition" else None),
            "</changed_files>",
            large.group_opening(ws.diff, group, plan, pages),
            str(lg["existing"]),
            "Review your part of this pull request and finish with Complete.",
        ]
        return "\n".join(parts)

    def scope(data: dict[str, Any]) -> Scope:
        group = _group_of(data, gi)
        assert group is not None
        return Scope(paths=group.paths, pages=pages_of(data))

    def turns(data: dict[str, Any]) -> int:
        return large.worker_turns(len(pages_of(data)))

    return review_stage(
        rt,
        name,
        system=system,
        message=message,
        scope=scope,
        turns=turns,
        skip=_skip_unless(lambda d: _group_of(d, gi) is not None),
        log_reads=True,
        tolerate=True,
    )


def global_stage(rt: ReviewRuntime, lens: str | None = None) -> pipelines.AgentStage:
    """The whole-PR reviewer: sees what the groups reported and the contracts that changed, may read base and head, and may anchor anywhere."""
    name = "global" if lens is None else f"g_{lens}"
    generic = rt.options.roles == "global-generic"

    def worker_names(data: dict[str, Any]) -> list[str]:
        return [n for n in _worker_names(rt) if _done(data, n) is not None]

    def system(data: dict[str, Any]) -> str:
        turns = 20
        tail = (large.GLOBAL_GENERIC_PROMPT if generic else large.GLOBAL_PROMPT).format(turns=turns)
        if lens:
            tail += "\n\n" + large.GLOBAL_LENSES[lens]
        return system_prompt(rt.options.version_evidence) + tail

    def message(data: dict[str, Any]) -> str:
        plan = _plan(data)
        ws = _workspace(rt, data, fit=False)
        lg = cast(dict[str, Any], data["large"])
        reports: list[str] = []
        for n in worker_names(data):
            out = cast(dict[str, Any], _done(data, n))
            gi = int(n[1:].split("_")[0])
            group = plan.groups[gi - 1]
            _files, pages_read = passes.read_log(str(data["workdir"]), [n])
            reports.append(f"[{n}] " + large.sample_group_report(gi, out, len(pages_read) or 1, group.pages))
        digest = "" if generic else large.contract_digest(ws.co, ws.diff, plan)
        return "\n".join(
            [
                str(lg["head"]),
                "<changed_files>",
                large.manifest(ws.diff, plan, None),
                "</changed_files>",
                digest,
                "<group_reports>",
                "\n".join(reports) or "(no group finished)",
                "</group_reports>",
                str(lg["existing"]),
                "Review this pull request as a whole and finish with Complete.",
            ]
        )

    return review_stage(
        rt,
        name,
        system=system,
        message=message,
        turns=lambda _d: 40,
        skip=_skip_unless(lambda d: bool(d.get("large")) and _plan(d).mode == "partition" and len(_plan(d).groups) > 1),
        force_tools=("base_read", "references"),
        log_reads=True,
        tolerate=True,
    )


def _worker_names(rt: ReviewRuntime) -> list[str]:
    """Every worker stage this arm has, in the order they run: one per group, or one per group and lens in the grid."""
    o = rt.options
    if o.large == "partition" and o.roles == "grid":
        return [f"w{g}_{lens}" for g in range(1, o.max_groups + 1) for lens in large.LOCAL_LENSES]
    if o.large == "partition":
        return [f"w{g}" for g in range(1, o.max_groups + 1)]
    return ["w1"]


def _global_names(rt: ReviewRuntime) -> list[str]:
    o = rt.options
    if o.large != "partition":
        return []
    if o.roles == "grid":
        return [f"g_{lens}" for lens in large.GLOBAL_LENSES]
    if o.roles in ("global", "global-generic"):
        return ["global"]
    return []


def cluster_stage(rt: ReviewRuntime, names: list[str]) -> pipelines.AgentStage:
    """One model call that says which candidates are one defect (`regroup` = contract); skipped for every other policy."""

    def cands(data: dict[str, Any]) -> list[dict[str, Any]]:
        outs = [(n, o) for n in names if (o := _done(data, n)) is not None]
        return [c for c in passes.candidates_of(outs) if passes._postable(c)]  # pyright: ignore[reportPrivateUsage]

    def build_spec(data: dict[str, Any]) -> engine.RunSpec:
        pool = cands(data)
        return engine.RunSpec(
            template_name=TEMPLATE_NAME,
            model=rt.model,
            priority="high",
            system_prompt=passes.CLUSTER_PROMPT,
            initial_user_message="<candidates>\n"
            + passes.cluster_brief(pool)
            + "\n</candidates>\nFinish with Complete.",
            max_tokens=REVIEW_MAX_OUTPUT_TOKENS,
            budgets=engine.RunBudgets(max_turns=4, max_cost_usd=rt.max_cost_usd, max_tokens_in=REVIEW_MAX_INPUT_TOKENS),
            context={
                "workload": "github-review",
                "stage": "cluster",
                "repo": data["repo"],
                "number": data["number"],
                "head_sha": data["head_sha"],
            },
        )

    def build_tools(data: dict[str, Any]) -> ToolGroup:
        ids = {c["id"] for c in cands(data)}
        spec = make_complete_tool(check=lambda args: passes.cluster_args_ok(args, ids))
        spec.parameters["properties"]["clusters"] = {
            "type": "array",
            "description": "Lists of candidate ids that report one and the same defect (two or more ids each).",
            "items": {"type": "array", "items": {"type": "integer"}},
        }
        spec.description = "End. status='done' with `summary` and `clusters` (an empty list when no two candidates are the same defect)."
        return ToolGroup([spec])

    return pipelines.AgentStage(
        name="cluster",
        build_spec=build_spec,
        build_tools=build_tools,
        skip=lambda d: (
            None
            if (rt.options.regroup == "contract" and d.get("large") and len(cands(d)) > 1)
            else {"status": "skipped"}
        ),
        tolerate=True,
    )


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
            model=rt.model,
            mention_allow=rt.cfg.mention_allow,
            min_confidence=rt.min_confidence,
            max_comments=rt.options.max_comments,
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
        all_rewrites = [r.kind for r in plan.rewrites] + [r.kind for r in (thread_res.rewrites or [])]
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
        }
        has_thread_action = bool(thread_res.resolved or thread_res.replied)
        if not plan.worth_posting and not rt.post_clean:
            if has_thread_action:
                return {"result": {**result, "state": "posted" if (rt.post_reviews and not pinned) else "dry_run"}}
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
    """context, review, post: the product. An arm's options add stages (each skips itself when it has nothing to do), and a `merge` stage
    that pools what they found; the default options add nothing."""
    o = rt.options
    stages: list[pipelines.PipelineStage] = [context_stage(rt)]
    first = review_stage(
        rt,
        skip=_skip_unless(_not_large) if o.large in ("paged", "paged-risk", "partition") else None,
        log_reads=o.second_look != "none",
    )
    stages.append(first)
    small = ["review"]
    for n in range(2, o.passes + 1):
        stages.append(pass_stage(rt, n))
        small.append(f"pass{n}")
    if o.second_look != "none":
        stages.append(second_stage(rt))
        small.append("second")
    workers: list[str] = []
    if o.large in ("paged", "paged-risk"):
        stages.append(worker_stage(rt, 1))
        workers = ["w1"]
    elif o.large == "partition":
        if o.roles == "grid":
            for g in range(1, o.max_groups + 1):
                for lens in large.LOCAL_LENSES:
                    stages.append(worker_stage(rt, g, lens))
        else:
            for g in range(1, o.max_groups + 1):
                stages.append(worker_stage(rt, g))
        workers = _worker_names(rt)
        if o.roles == "grid":
            stages += [global_stage(rt, lens) for lens in large.GLOBAL_LENSES]
        elif o.roles in ("global", "global-generic"):
            stages.append(global_stage(rt))
    pooled = small + workers + _global_names(rt)
    if o.large == "partition" and o.regroup == "contract":
        stages.append(cluster_stage(rt, pooled))
    if len(pooled) > 1 or o.large in ("paged", "paged-risk") or o.appeal:
        stages.append(merge_stage(rt, pooled))
    if o.appeal:
        stages += [appeal_stage(rt), restore_stage()]
    stages.append(post_stage(rt))
    return pipelines.Pipeline(name=PIPELINE_NAME, stages=stages)
