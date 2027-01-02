"""Which pull request heads get reviewed, and when (agent-design `spec/forge-on-keel/pr-review.trigger.json`, with GitHub
as the provider and polling as the event source).

A poll lists each configured repository's open PRs, skips any head already in `pr_reviews`, and reviews the rest. The head
SHA is the dedupe key (the design's `event.subject + '@' + head_sha`), so polling twice, or restarting mid-way, never
reviews the same code twice, and a push is a new head and gets a new review.

Why polling and not a webhook: strata-agent is local-first with no inbound endpoint. A webhook receiver would feed the
same `review_pr`; only the source of "this head exists" changes. Skips are recorded as rows too, so a draft that is later
marked ready is reviewed on its next head (a skipped head is not retried: the key includes the SHA) and the reason is on
record."""

import datetime
import json
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from typing import Any, cast

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel
from strata_python.github import PullRequest

from strataagent import engine, llm, pipelines
from strataagent.models import AgentRun, PipelineRun, PrReview
from strataagent.review import followup, listing, modelshare, policy, queue
from strataagent.review.diff import counted_size
from strataagent.review.friction import friction_of
from strataagent.review.pipeline import (
    HeadMoved,
    ReviewRuntime,
    build_pipeline,
    remove_tree,
    rewrite_run,
    size_reason,
    workdir_for,
)
from strataagent.review.status import ReviewStatus, Usage
from strataagent.reviewdata.live import record_admission, settle_review

log = logging.getLogger(__name__)

OPEN_STATES = ("queued", "running")
# A pass that is killed (the unit's TimeoutStartSec, a reboot) leaves its row `running` for good, and the head key would
# keep every later poll away from it. A `running` row untouched for longer than any pass may run (the unit allows an hour)
# is taken to be dead and its head is reviewed again. Two reviews of one head cannot overlap: a live one is younger.
INTERRUPTED_AFTER = datetime.timedelta(hours=2)


class ReviewSummary(ApiModel):
    """One row of `review list`: what was reviewed and how it ended."""

    repo: str
    number: int
    head_sha: str
    status: str
    findings_total: int
    findings_posted: int
    github_review_id: int | None = None
    pipeline_run_id: int | None = None
    detail: str = ""


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


FIRST_PAGE = 100  # the newest-updated pulls: a repository with more open PRs than this leaves the stalest ones unread (see `poll`)


def _age(updated_at: str) -> float:
    """Seconds since GitHub's `updated_at` timestamp (`2026-12-06T10:00:00Z`)."""
    return (_now() - datetime.datetime.fromisoformat(updated_at.replace("Z", "+00:00"))).total_seconds()


def skip_reason(
    pr: PullRequest,
    *,
    review_bots: bool = False,
    allow_closed: bool = False,
    pinned: bool = False,
    check_size: bool = True,
    large: bool = False,
    size: tuple[int, int] | None = None,
) -> str | None:
    """Why a PR head is not reviewed, or None. Drafts are work in progress; bot authors (dependency bumps) are noise unless
    asked for; forks are code from outside the repository, and a review runs checks on it."""
    if pr.state != "open" and not allow_closed:
        return f"the PR is {pr.state}"
    if pr.draft:
        return "a draft"
    if pr.author_type == "Bot" and not review_bots:
        return "authored by a bot"
    if pr.is_fork:
        return "from a fork"
    # The PR's totals are the current head's: a cheap early skip for a live initial review. A review pinned to an earlier head or a
    # follow-up review is sized on its own diff (`pipeline.context_stage`: the interdiff, or full diff if rebased). A large PR (`large`: the runtime
    # reviews those) is not skipped here.
    if pinned or large or not check_size:
        return None
    return size_reason(*(size or (pr.additions + pr.deletions, pr.changed_files)))


# What a "dependency-only" change touches: the manifests and lockfiles package managers rewrite. A PR whose every file is one of these has
# nothing for a code review to say. Documentation-only changes are reviewed (owner, 2026-12-16: they often contain bugs too).
_DEPENDENCY_FILES = frozenset(
    [
        "package.json",
        "package-lock.json",
        "npm-shrinkwrap.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "bun.lock",
        "bun.lockb",
        "uv.lock",
        "poetry.lock",
        "pdm.lock",
        "pipfile",
        "pipfile.lock",
        "pyproject.toml",
        "requirements.txt",
        "cargo.toml",
        "cargo.lock",
        "go.mod",
        "go.sum",
        "gemfile",
        "gemfile.lock",
        "composer.json",
        "composer.lock",
        "packages.lock.json",
        "dependabot.yml",
        "renovate.json",
        ".pre-commit-config.yaml",
        ".python-version",
        ".nvmrc",
        ".node-version",
        ".tool-versions",
        "mise.toml",
    ]
)


def _is_dependency(path: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    return name in _DEPENDENCY_FILES or (name.startswith("requirements") and name.endswith(".txt"))


def files_reason(paths: list[str]) -> str | None:
    """Why a PR is not reviewed given what it touches: only dependency manifests and lockfiles. Documentation is reviewed."""
    if paths and all(_is_dependency(p) for p in paths):
        return "only dependency files changed"
    return None


def find(s: Session, repo: str, number: int, head_sha: str) -> PrReview | None:
    return s.scalar(
        select(PrReview).where(PrReview.repo == repo, PrReview.number == number, PrReview.head_sha == head_sha)
    )


def _claim(s: Session, pr: PullRequest, status: str, detail: str = "", head_sha: str = "") -> PrReview | None:
    """Insert the row that says this head is taken (`head_sha` names a commit other than the PR's current head: the back-test);
    None when another process already has it."""
    now = _now()
    row = PrReview(
        repo=pr.repo,
        number=pr.number,
        head_sha=head_sha or pr.head_sha,
        status=status,
        created=now,
        updated=now,
        detail=detail,
    )
    s.add(row)
    try:
        s.commit()
    except IntegrityError:
        s.rollback()
        return None
    if head_sha:
        return row  # a back-test row is history: it must not retire the current head's unfinished review (poll would never retry it)
    # Older heads of the same PR that never finished are superseded by this one.
    s.execute(
        update(PrReview)
        .where(
            PrReview.repo == pr.repo,
            PrReview.number == pr.number,
            PrReview.id != row.id,
            PrReview.status.in_(OPEN_STATES),
        )
        .values(status="superseded", updated=now)
    )
    s.commit()
    return row


def review_pr(
    s: Session,
    rt: ReviewRuntime,
    repo: str,
    number: int,
    *,
    llm_client: llm.LlmClient,
    review_bots: bool = False,
    force: bool = False,
    replace_row: int | None = None,
    allow_closed: bool = False,
    at_sha: str = "",
    settle: float = 0,
    since: datetime.datetime | None = None,
    fresh: bool = False,
    auto: bool = False,
    may_defer: bool = False,
) -> PrReview | None:
    """Review the PR's current head once, or the commit `at_sha` names (a head the PR had earlier: the back-test reviews the code
    its reviewers saw, not the fixed code now at the head; the diff is still merge-base..that commit, and nothing is ever posted). Returns its row (new, or the existing one when the head was already taken).
    `force` takes the head again: the old row is kept as `replaced` so the history of attempts is not lost, and the review carries on from it
    (a second look at the same head, with its conversation) unless `fresh` asks for a review from nothing.
    `allow_closed` reviews a merged or closed PR at its recorded head: the back-test on history (never with posting).
    `auto` says nobody asked for this review (the poller and the queue): follow-ups and large pull requests are then skipped
    unless `rt.auto_followup` / `rt.auto_large` allow them. Anything else (a mention, `review run`) is a request."""
    asked_again = (
        force  # the caller's own ask, before a takeover of an interrupted attempt sets `force` for its own reasons
    )
    pr = rt.gh.pull(repo, number)
    pinned = (
        at_sha != ""
    )  # any named commit is history, even the current head: it is never posted and sees no later comments
    if pinned and not allow_closed:
        raise ValueError("--at reviews history: run it with --dry-run")
    if settle and _age(pr.updated_at) < settle:
        return None  # pushed to since it was listed: the settle check is on the head about to be reviewed, not the listed one
    head = at_sha or pr.head_sha
    existing = find(s, repo, number, head)
    if existing is not None and replace_row is None and not force and not pinned and _ready_after_draft(existing, pr):
        replace_row = (
            existing.id
        )  # `review run`, a mention and the poll all take a head again once its draft is marked ready
    if (
        existing is not None
        and replace_row is None
        and not (auto or force or pinned)
        and existing.status == "skipped"
        and ON_REQUEST in existing.detail
    ):
        replace_row = existing.id  # this is the request the skip was waiting for
    # A requested review stays requested when it is taken again (an interrupted pass, a retry): see `_was_requested`.
    requested = not auto or asked_again or (existing is not None and _was_requested(s, existing))
    if existing is not None and replace_row == existing.id and not force and resumable_failed(s, rt, existing):
        # The attempt failed on something outside the review (strata-models down, an expired token, GitHub refusing the post) with its pipeline run
        # at a stage it can carry on from: do that, not the whole review again. Claimed like the takeover below.
        taken = s.scalars(
            update(PrReview)
            .where(PrReview.id == existing.id, PrReview.status == "failed", PrReview.updated == existing.updated)
            .values(status="running", updated=_now(), detail="resumed from where it failed")
            .returning(PrReview.id)
        ).first()
        s.commit()
        if taken is None:
            return find(s, repo, number, head)
        s.refresh(existing)
        return _run_review(
            s,
            rt,
            existing,
            llm_client=llm_client,
            pinned=pinned,
            allow_closed=allow_closed,
            resume=True,
            may_defer=may_defer,
        )
    if existing is not None and replace_row == existing.id and not force and resumable(s, existing):
        # The attempt was cut off with its pipeline run unfinished (a restart, a crash): the agent run is kept in the ledger, so
        # carry on from where it stopped instead of reviewing the head again from the start. Claimed like a takeover is: if
        # another poll got there first the row has moved on and is theirs.
        taken = s.scalars(
            update(PrReview)
            .where(PrReview.id == existing.id, PrReview.status == "running", PrReview.updated == existing.updated)
            .values(updated=_now())
            .returning(PrReview.id)
        ).first()
        s.commit()
        if taken is None:
            return find(s, repo, number, head)
        s.refresh(existing)
        return _run_review(
            s,
            rt,
            existing,
            llm_client=llm_client,
            pinned=pinned,
            allow_closed=allow_closed,
            resume=True,
            may_defer=may_defer,
        )
    if existing is not None and replace_row is not None:
        # A poll chose to take over this one attempt (an interrupted pass, or a retry after an infrastructure failure). If another poll got
        # there first the head now holds a different, fresher row, which must not be replaced on the strength of a stale choice.
        taken = s.scalars(
            update(PrReview)
            .where(
                PrReview.id == replace_row,
                PrReview.id == existing.id,
                PrReview.status == existing.status,
                PrReview.updated == existing.updated,
            )
            .values(status="replaced")
            .returning(PrReview.id)
        ).first()
        if taken is None:
            s.rollback()
            return find(s, repo, number, head)
        s.refresh(existing)
        force = True
    if existing is not None and not force:
        return existing
    if existing is not None:
        existing.status, existing.updated = "replaced", _now()
        existing.detail = f"replaced; head {existing.head_sha}"  # the key below is renamed to free the unique slot
        existing.head_sha = f"{existing.head_sha[:30]}~{existing.id:09d}"[:40]
        s.commit()
        # At once: a GitHub call below may raise, and nothing else would find the replaced row's parked runs until the next review.
        _drop_superseded_parked(s, rt, repo, number)

    # A head taken again (`--force`, `@bot re-review`) was reviewed before: that review is the prior session, and what is asked is a second look.
    retrigger = existing is not None and asked_again
    prior = None if pinned or fresh else followup.find_prior_session(s, repo, number, head, same_head=retrigger)
    prior_sha = prior.last_head_sha if prior is not None else ""

    def skip(reason: str) -> PrReview | None:
        """Record the head as skipped and, when reviews are posted, say so on the PR: a PR the poller has seen is never silent."""
        row = _claim(s, pr, "skipped", reason, at_sha)
        _drop_superseded_parked(s, rt, repo, number)
        said = row is not None and rt.post_reviews and not pinned and not allow_closed
        if (
            row is not None
            and said
            and ReviewStatus(
                rt.gh,
                repo,
                number,
                head,
                modelshare.label(rt, repo, number),
                prior_head_sha=prior_sha,
            ).not_reviewing(reason)
        ):
            row.noted_at = _now()
            s.commit()
        return row or find(s, repo, number, head)

    if since is not None and not pinned and _before(rt.gh.commit_date(repo, head), since):
        # Checked on the head fetched here, not the one the poll listed: a force-push in between must not slip an old head through.
        return skip(f"head committed before the review start ({since.isoformat()})")
    gated = not (requested or pinned or allow_closed)
    if gated and prior is not None and not rt.auto_followup:
        return skip(
            f"follow-up reviews run {ON_REQUEST}, and one is not needed if you have addressed the previous comments "
            f"and made no further significant changes. If you still need one, {_how_to_ask(rt)}"
        )
    split_refused = (
        f"large pull requests are reviewed {ON_REQUEST}, and a review should not generally be requested. Consider "
        "splitting this one instead: keep documentation changes separate, as they do not need a pull request, and make "
        f"large code changes as smaller, feature-specific ones. If a review is still needed, {_how_to_ask(rt)}"
        if gated and not rt.auto_large
        else ""
    )
    size = _size(rt, pr)
    # A large or follow-up review is the expensive kind: one somebody asked for runs on `requested_model`.
    costly = prior is not None or size_reason(*size) is not None
    requested_model = rt.requested_model if requested and costly and not (pinned or allow_closed) else ""
    why = skip_reason(
        pr,
        review_bots=review_bots,
        allow_closed=allow_closed,
        pinned=pinned,
        check_size=prior is None,
        large=rt.large_prs and not split_refused,
        size=size,
    )
    if why is not None:
        if split_refused and rt.large_prs and why.startswith("too large"):
            why = f"{why}. Note that {split_refused}"
        return skip(why)
    if not pinned and not allow_closed:
        why = files_reason([p for f in rt.gh.files(repo, number) for p in (f.path, f.previous_path or f.path)])
        if why is not None:
            return skip(why)
    row = _claim(s, pr, "running", "", at_sha)
    _drop_superseded_parked(s, rt, repo, number)
    if row is None:
        return find(s, repo, number, head)
    return _run_review(
        s,
        rt,
        row,
        llm_client=llm_client,
        pinned=pinned,
        allow_closed=allow_closed,
        retrigger=retrigger,
        fresh=fresh,
        requested=requested,
        split_refused=split_refused,
        requested_model=requested_model,
        may_defer=may_defer,
    )


def _size(rt: ReviewRuntime, pr: PullRequest) -> tuple[int, int]:
    """(changed lines, files) towards the size limits (`diff.counted_size`). The file list is read only when the PR's totals are
    over them: leaving files out can only make it smaller. What is left out is taken off the totals, so a file GitHub does not list
    (it lists 3,000 at most) still counts."""
    totals = (pr.additions + pr.deletions, pr.changed_files)
    if size_reason(*totals) is None:
        return totals
    files = rt.gh.files(pr.repo, pr.number)
    listed = [(f.path, f.additions + f.deletions, len(f.patch or "")) for f in files]
    lines, count = counted_size(listed)
    return totals[0] - (sum(n for _, n, _ in listed) - lines), totals[1] - (len(listed) - count)


# In the reason of a head skipped only because nobody asked: a later request takes it, and the PR's comment says how to ask.
ON_REQUEST = "on request only"


def _how_to_ask(rt: ReviewRuntime) -> str:
    try:
        login = rt.gh.whoami().removesuffix("[bot]")
    except Exception as e:  # the skip is recorded either way
        log.warning("could not read the bot login: %s", e)
        login = ""
    return f"comment `@{login or '<bot>'} review`"


def _was_requested(s: Session, row: PrReview) -> bool:
    if row.detail.startswith(REQUESTED):  # the Reviews page's Retry
        return True
    prun = s.get(PipelineRun, row.pipeline_run_id) if row.pipeline_run_id is not None else None
    if prun is None:
        return False
    try:
        return bool(policy.parsed_input(prun.input_json).get("requested"))
    except ValueError:
        return False


def resumable(s: Session, row: PrReview) -> bool:
    """An attempt that stopped before its pipeline run finished: the row is still `running` and the run it started is open."""
    if row.status != "running" or row.pipeline_run_id is None:
        return False
    run = s.get(PipelineRun, row.pipeline_run_id)
    return run is not None and run.status in ("running", "waiting")


def resumable_failed(s: Session, rt: ReviewRuntime, row: PrReview) -> bool:
    """A failed attempt whose pipeline run stopped at a stage that can be carried on (`pipelines.resumable_failure`): a post that GitHub refused,
    or an agent run that failed on the model service. A review that failed some other way is reviewed again from the start, as before."""
    if row.status != "failed" or row.pipeline_run_id is None:
        return False
    prun = s.get(PipelineRun, row.pipeline_run_id)
    if prun is None:
        return False
    try:
        # The next retry may run under changed ambient settings; stage numbering
        # and conditional stages must still come from this pipeline's frozen layout.
        effective_rt = policy.restore(rt, json.loads(prun.input_json))
    except ValueError:
        effective_rt = rt  # pre-allocation or custom legacy pipeline
    return pipelines.resumable_failure(s, prun, build_pipeline(effective_rt))


def release_leases(s: Session, row: PrReview) -> None:
    """Let a resumed review take over its agent run at once. An agent run that was waiting on a model when its process died holds a
    lease that lapses only after an hour; a caller that knows no other driver exists (a replay's own scratch database) clears it."""
    if row.pipeline_run_id is None:
        return
    s.execute(
        update(AgentRun)
        .where(AgentRun.pipeline_run_id == row.pipeline_run_id, AgentRun.status == "running")
        .values(lease_token=None, lease_until=None)
    )
    s.commit()


def admit_live_review(
    s: Session,
    rt: ReviewRuntime,
    row: PrReview,
    data: dict[str, Any],
    *,
    admission: policy.Admission,
    previous: dict[str, Any] | None = None,
    inherit_configuration: bool = True,
    rct_eligible: bool,
) -> tuple[ReviewRuntime, dict[str, Any]]:
    """Freeze and commit admission before checkout or model work; this never invents a `started` stage event."""
    restored, sealed = policy.prepare(
        rt, data, admission=admission, previous=previous, inherit_configuration=inherit_configuration
    )
    sealed["rct_eligible"] = rct_eligible
    try:
        record_admission(s, row, sealed, enabled=rt.log_review_data)
    except SQLAlchemyError:
        # The review-data record is optional evidence; the pipeline reservation that follows is mandatory, so a failed
        # write here must not leave the claimed row `running` with no pipeline.
        s.rollback()
        log.warning("review data admission for %s#%s could not be recorded", row.repo, row.number, exc_info=True)
    return restored, sealed


def reserve_admission_pipeline(
    s: Session, rt: ReviewRuntime, row: PrReview, input_json: str | dict[str, Any], *, pipeline: pipelines.Pipeline
) -> PipelineRun:
    """Persist the PR's frozen assignment and graph without advancing either deterministic or agent stages."""
    data = policy.parsed_input(input_json) if isinstance(input_json, str) else dict(input_json)
    if not isinstance(data.get("rct_eligible"), bool):
        raise ValueError("A review reservation requires its explicit eligibility flag.")
    if data.get("review_assignment") is None:
        raise ValueError("A review needs its validated frozen assignment before pipeline admission.")
    policy.restore(rt, data)
    now = _now()
    prun = PipelineRun(
        pipeline_name=pipeline.name,
        status="running",
        current_stage=0,
        input_json=json.dumps(data, sort_keys=True),
        state_json=json.dumps({"data": data, "active_run_id": None}, sort_keys=True),
        output_json="{}",
        created=now,
        updated=now,
    )
    s.add(prun)
    s.flush()  # the database is the primitive that assigns the durable run's identity
    row.pipeline_run_id = prun.id
    if record_admission(s, row, data, enabled=rt.log_review_data) is None:
        s.commit()
    return prun


def resume_admission_pipeline(
    s: Session, rt: ReviewRuntime, row: PrReview
) -> tuple[ReviewRuntime, PipelineRun, dict[str, Any]]:
    """Validate and link the inherited assignment without redrawing or backfilling an experimental cohort."""
    if row.pipeline_run_id is None:
        raise ValueError(f"review {row.id} has no durable pipeline to resume")
    prun = s.get(PipelineRun, row.pipeline_run_id)
    if prun is None:
        raise ValueError(f"review {row.id} lost its durable pipeline before resuming")
    data = policy.parsed_input(prun.input_json)
    assignment = policy.assignment_of(data)
    admission: policy.Admission = assignment.admission if assignment is not None else "legacy_admission"
    restored, sealed = admit_live_review(
        s, rt, row, data, admission=admission, rct_eligible=bool(data.get("rct_eligible"))
    )
    return restored, prun, sealed


def _run_review(
    s: Session,
    rt: ReviewRuntime,
    row: PrReview,
    *,
    llm_client: llm.LlmClient,
    pinned: bool,
    allow_closed: bool,
    resume: bool = False,
    retrigger: bool = False,
    fresh: bool = False,
    requested: bool = False,
    split_refused: str = "",
    requested_model: str = "",
    may_defer: bool = False,
) -> PrReview:
    """Run the review pipeline for the claimed row (or resume its run), with its first cohort frozen for every later attempt."""
    repo, number, head = row.repo, row.number, row.head_sha
    admission: policy.Admission = (
        "eligible_unsettled"
        if resume
        else policy.manual_or_new_head(
            s, row, repo, number, head, pinned=pinned, allow_closed=allow_closed, retrigger=retrigger
        )
    )
    prior_input: dict[str, Any] | None = None
    if resume:
        prun = s.get(PipelineRun, row.pipeline_run_id) if row.pipeline_run_id is not None else None
        if prun is None:
            raise ValueError(f"review {row.id} has no durable pipeline to resume")
        run_input = policy.parsed_input(prun.input_json)
        if "review_config" not in run_input:
            admission = "legacy_admission"
        elif (original := policy.assignment_of(run_input)) is not None:
            admission = original.admission
    else:
        prior = policy.previous_for(s, row, repo, number)
        if prior is not None and prior.pipeline_run_id is not None:
            previous_run = s.get(PipelineRun, prior.pipeline_run_id)
            if previous_run is not None:
                prior_input = policy.parsed_input(previous_run.input_json)
        run_input = {
            "repo": repo, "number": number, "head_sha": head, "attempt": row.id, "pinned": pinned,
            **({"retrigger": True} if retrigger else {}), **({"fresh": True} if fresh else {}),
            **({"requested": True} if requested else {}), **({"split_refused": split_refused} if split_refused else {}),
            **({"requested_model": requested_model} if requested_model else {}),
        }  # fmt: skip
    rt, run_input = admit_live_review(
        s,
        rt,
        row,
        run_input,
        admission=admission,
        previous=prior_input,
        inherit_configuration=not pinned and not retrigger,
        rct_eligible=not pinned and not allow_closed and not retrigger,
    )
    if resume and row.pipeline_run_id is not None:
        prun = s.get(PipelineRun, row.pipeline_run_id)
        if prun is None:
            raise ValueError(f"review {row.id} lost its durable pipeline before resuming")
        if "review_config" not in policy.parsed_input(prun.input_json):
            # A legacy pipeline is sealed once, here: persist it so a later resume cannot seal it again under
            # different settings and change its recorded cohort.
            pstate = json.loads(prun.state_json)
            pstate["data"] = {**pstate.get("data", {}), **run_input}
            prun.input_json = json.dumps(run_input, sort_keys=True)
            prun.state_json = json.dumps(pstate, sort_keys=True)
            s.commit()
    else:
        reserve_admission_pipeline(s, rt, row, run_input, pipeline=build_pipeline(rt))
    reserved = s.get(PipelineRun, row.pipeline_run_id) if row.pipeline_run_id is not None else None
    prun_input = reserved.input_json if reserved is not None else "{}"
    workdir = workdir_for(rt, repo, number, head, row.id)
    status: ReviewStatus | None = None
    if (
        rt.post_reviews and not pinned and not allow_closed
    ):  # the PR shows a 👀 and a status comment while this head is reviewed
        prior = None if fresh else followup.find_prior_session(s, repo, number, head, same_head=retrigger)
        status = ReviewStatus(
            rt.gh,
            repo,
            number,
            head,
            # From the pipeline's input, so a resumed review names the model it started with.
            str(policy.parsed_input(prun_input).get("requested_model") or "") or modelshare.label(rt, repo, number),
            prior_head_sha=prior.last_head_sha if prior is not None else "",
            details_base=rt.details_url,
        )
        rt.statuses[(repo, number, head)] = status
        status.start()
    held = False
    try:
        if resume and row.pipeline_run_id is not None:
            # A failure the pipeline carries on from at the stage it failed at.
            prun = s.get(PipelineRun, row.pipeline_run_id)
            if prun is not None and prun.status == "failed":
                run = pipelines.reopen_failed(
                    s, row.pipeline_run_id, build_pipeline(rt), llm_client=llm_client, may_defer=may_defer
                )
            else:
                if prun is None:
                    raise ValueError(f"review {row.id} lost its durable pipeline while resuming")
                run = pipelines.advance_pipeline(
                    s, prun.id, build_pipeline(rt), llm_client=llm_client, may_defer=may_defer
                )
            held = run.status in ("running", "waiting")  # another driver still has its agent run: leave the row to it
        else:
            prun = s.get(PipelineRun, row.pipeline_run_id)
            if prun is None:
                raise ValueError(f"review {row.id} lost its reserved pipeline before starting")
            run = pipelines.advance_pipeline(s, prun.id, build_pipeline(rt), llm_client=llm_client, may_defer=may_defer)
            held = run.status in ("running", "waiting")
        if not held:
            _record(s, row, run)
    except (
        HeadMoved
    ) as e:  # pragma: no cover - the head moved between listing and context; the next poll gets the new one
        row.status, row.detail = "stale", str(e)
    except Exception as e:
        s.rollback()
        row = s.merge(row)
        row.status, row.detail = "failed", f"{type(e).__name__}: {e}"[:2000]
        raise
    finally:
        try:
            row.updated = _now()
            s.commit()
            if not held:
                remove_tree(workdir)
        finally:  # the PR's comment and 👀 are ended even if the commit above failed
            if status is not None:
                rt.statuses.pop((repo, number, head), None)
            if status is not None and not held:
                resolved, replied = _thread_counts(s, row)
                noted = status.finish(
                    row.status,
                    row.detail,
                    row.findings_total,
                    row.findings_posted,
                    _usage(s, row),
                    threads_resolved=resolved,
                    threads_replied=replied,
                    result=_result(s, row),
                    details_url=_details_url(s, rt, row),
                    detail_passes=_passes(s, row),
                    retry_pending=_retry_promised(s, row),
                )
                if status.annotations_sent:
                    _record_annotation_rewrites(s, row, status.annotations_sent)
                if noted:
                    try:
                        row.noted_at = _now()
                        s.commit()
                    except Exception:  # the mark only spares a later poll one write
                        s.rollback()
            if not held:
                _log_review_data(
                    s, rt, row
                )  # last: the PR's comment is final and the checkout is gone before any extra call is made
    return row


def _record_annotation_rewrites(s: Session, row: PrReview, sent: int) -> None:
    """The `check_run` rewrites, for the annotations that were written. Best effort, as the check run itself is."""
    try:
        per = cast(list[list[str]], _result(s, row).get("annotation_rewrites") or [])[:sent]
        run_id = rewrite_run(s, row.repo, row.number, row.pipeline_run_id)
        engine.record_outbound_rewrite(s, run_id, "check_run", [kind for kinds in per for kind in kinds])
        s.commit()
    except Exception:
        s.rollback()
        log.warning("could not record the check run's rewrites of review %s", row.id, exc_info=True)


def _log_review_data(s: Session, rt: ReviewRuntime, row: PrReview) -> None:
    """The configuration, features and cost of this review for the review data store (`reviewdata/live.py`). Never fails a
    review, but says so in the log when it cannot, so a broken store is noticed."""
    if not rt.log_review_data:
        return
    try:
        if row.pipeline_run_id is not None:
            run = s.get(PipelineRun, row.pipeline_run_id)
            if run is not None and json.loads(run.input_json).get("review_config"):
                restored = policy.restore(rt, json.loads(run.input_json))
            else:
                restored = rt
        else:
            restored = rt
        settle_review(s, row, restored, usage=_usage(s, row), seconds=(row.updated - row.created).total_seconds())
    except Exception:
        s.rollback()
        log.warning("review data log failed for %s#%s %s", row.repo, row.number, row.head_sha[:8], exc_info=True)


def _details_url(s: Session, rt: ReviewRuntime, row: PrReview) -> str:
    """Where the review's check run and comment link to: the review agent's run page in this app (empty when no base address is set, or the
    review never ran an agent)."""
    if not rt.details_url or row.pipeline_run_id is None:
        return ""
    try:
        run_id = s.scalar(
            select(AgentRun.id).where(AgentRun.pipeline_run_id == row.pipeline_run_id).order_by(AgentRun.id).limit(1)
        )
    except Exception:
        s.rollback()
        return ""
    return f"{rt.details_url}/runs/{run_id}" if run_id is not None else ""


def _passes(s: Session, row: PrReview) -> int:
    """How many agent runs (review passes) the review's pipeline had."""
    if row.pipeline_run_id is None:
        return 0
    try:
        return int(
            s.scalar(select(func.count()).select_from(AgentRun).where(AgentRun.pipeline_run_id == row.pipeline_run_id))
            or 0
        )
    except Exception:
        s.rollback()
        return 0


def _result(s: Session, row: PrReview) -> dict[str, Any]:
    """The post stage's result of the review's pipeline run (best effort), for the check run's annotations and text."""
    if row.pipeline_run_id is None:
        return {}
    try:
        prun = s.get(PipelineRun, row.pipeline_run_id)
        return (
            cast(dict[str, Any], json.loads(prun.output_json or "{}").get("result") or {}) if prun is not None else {}
        )
    except Exception:
        return {}


def _thread_counts(s: Session, row: PrReview) -> tuple[int, int]:
    """Threads resolved and replied to by this review, from its pipeline output (best effort)."""
    if row.pipeline_run_id is None:
        return 0, 0
    try:
        prun = s.get(PipelineRun, row.pipeline_run_id)
        if prun is None:
            return 0, 0
        res = cast(dict[str, Any], json.loads(prun.output_json or "{}").get("result") or {})
        return int(res.get("threads_resolved") or 0), int(res.get("threads_replied") or 0)
    except Exception:
        return 0, 0


def _record(s: Session, row: PrReview, run: PipelineRun) -> None:
    """Copy the outcome of the pipeline run onto the row, so the list of reviews answers without opening each run."""
    row.pipeline_run_id = run.id
    out: dict[str, Any] = json.loads(run.output_json or "{}")
    if run.status == "done":
        result: dict[str, Any] = out.get("result") or {}
        row.status = {"stale": "stale", "closed": "skipped"}.get(str(result.get("state")), "done")
        row.findings_total = int(result.get("findings") or 0)
        row.findings_posted = int(result.get("posted") or 0) if result.get("state") == "posted" else 0
        review_id = result.get("review_id")
        row.github_review_id = review_id if isinstance(review_id, int) else None
        row.detail = (
            str(result.get("detail") or result.get("state") or "")
            if row.status == "stale"
            else str(result.get("state") or "")
        )
    elif str(out.get("error", "")).startswith(("too large to review", "no code changes or new replies")):
        row.status, row.detail = "skipped", str(out.get("error"))[:2000]
    elif str(out.get("error", "")).startswith("head moved"):
        # The context stage saw a push before it began; the pipeline reports its errors as a failed run, so the
        # dispatcher's `except HeadMoved` never sees it. The next poll reviews the new head.
        row.status, row.detail = "stale", str(out.get("error"))[:2000]
    else:
        row.status = "failed"
        outcome = out.get("outcome")
        kind = str(cast(dict[str, Any], outcome).get("failure_kind") or "") if isinstance(outcome, dict) else ""
        if (
            not kind
            and out.get("stage") == "post"
            and re.search(r"answered (5\d\d|429|401)|rate limit|Bad credentials", str(out.get("error", "")))
        ):
            kind = "infra_failure"  # GitHub was down or limiting us at the post step: a later poll asks again
        # The kind leads the detail: a long error text must not push it past the stored length (a poll reads it to decide on a retry).
        row.detail = (f"{kind}: " if kind else "") + json.dumps(out)[:1900]


# A review that failed because strata-models or its provider was down (the client had already waited and retried) is asked for again on a
# later pass, a few times, not left failed for good: the head key would otherwise keep every later poll away from it.
INFRA_RETRY_AFTER = datetime.timedelta(minutes=5)
INFRA_RETRIES = 3


# A person asked for a failed review to be run again (the Reviews page's Retry): the next pass takes it at once, whatever its age and how many
# retries it has had, and it carries on from where it failed like any retried review.
REQUESTED = "requested:"


def _retry_infrastructure(s: Session, row: PrReview) -> bool:
    if row.status == "failed" and row.detail.startswith(REQUESTED):
        return True
    if row.status != "failed" or not row.detail.startswith("infra_failure:"):
        return False
    updated = row.updated if row.updated.tzinfo else row.updated.replace(tzinfo=datetime.UTC)
    if _now() - updated < INFRA_RETRY_AFTER:
        return False
    return _infra_retries_left(s, row)


def _retry_promised(s: Session, row: PrReview) -> bool:
    """What the PR's comment may promise: a lookup that fails must not stop the comment being finished, and when unsure it is the manual instruction that is never wrong, so False."""
    try:
        return _infra_retries_left(s, row)
    except Exception:
        s.rollback()
        log.warning(
            "could not count the retries of %s#%s; the comment will not promise one",
            row.repo,
            row.number,
            exc_info=True,
        )
        return False


def _infra_retries_left(s: Session, row: PrReview) -> bool:
    """Whether the poller will still ask again for this outage-failed review (the age wait aside): the budget is `INFRA_RETRIES` earlier attempts at the head."""
    earlier = s.scalar(
        select(func.count())
        .select_from(PrReview)
        .where(
            PrReview.repo == row.repo, PrReview.number == row.number, PrReview.head_sha.like(f"{row.head_sha[:30]}~%")
        )
    )
    return (earlier or 0) < INFRA_RETRIES


def _usage(s: Session, row: PrReview) -> Usage | None:
    """The model calls of the review's pipeline run, summed over its agent runs (None when there is no pipeline run on the row: a review
    that ended before the pipeline returned, or never reached the model). A courtesy for the status comment, so no failure escapes."""
    if row.pipeline_run_id is None:
        return None
    try:
        t = s.execute(
            select(
                func.coalesce(func.sum(AgentRun.tokens_in), 0),
                func.coalesce(func.sum(AgentRun.tokens_out), 0),
                func.coalesce(func.sum(AgentRun.cache_read), 0),
                func.coalesce(func.sum(AgentRun.cache_write), 0),
                func.coalesce(func.sum(AgentRun.cost_usd), 0.0),
                func.coalesce(func.sum(func.coalesce(AgentRun.list_cost_usd, AgentRun.cost_usd)), 0.0),
                func.coalesce(func.sum(AgentRun.turns), 0),
                func.count(AgentRun.id),
                listing.total_effective_cost(),
            ).where(AgentRun.pipeline_run_id == row.pipeline_run_id)
        ).one()
        models = s.scalars(
            select(AgentRun.resolved_model)
            .where(AgentRun.pipeline_run_id == row.pipeline_run_id, AgentRun.resolved_model.is_not(None))
            .distinct()
        ).all()
    except Exception:
        s.rollback()
        return None
    if t[7] == 0:
        return None  # admission is not a zero-token model call; the reservation stays usage-incomplete
    paid = t[8]
    return Usage(
        int(t[0]),
        int(t[1]),
        int(t[2]),
        int(t[3]),
        float(t[4]),
        float(t[5]),
        int(t[6]),
        ", ".join(sorted(str(m) for m in models)),
        _friction_line(s, row.pipeline_run_id),
        None if paid is None else float(paid),
    )


def _friction_line(s: Session, pipeline_run_id: int) -> str:
    try:
        return friction_of(s, pipeline_run_id).line()
    except Exception:  # a courtesy line: never the reason a review's comment is not written
        s.rollback()
        return ""


BACKFILL_PER_PASS = (
    30  # a pass says it on at most this many PRs: the rest follow on the next, so a first pass cannot flood GitHub
)


def _backfill_notes(
    s: Session, rt: ReviewRuntime, open_prs: list[tuple[str, PullRequest]], since: datetime.datetime | None
) -> None:
    """Say why on every PR whose current head was skipped before the status comment existed, or in a dry run (so `noted_at` is empty):
    a PR the poller has seen is never silent. Open PRs touched since the start only; once said, `noted_at` keeps later polls quiet."""
    said = 0
    for repo, pr in open_prs:
        if said >= BACKFILL_PER_PASS:
            return
        if since is not None and _before(pr.updated_at, since):
            continue
        row = find(s, repo, pr.number, pr.head_sha)
        if row is None or row.status != "skipped" or row.noted_at is not None or _ready_after_draft(row, pr):
            continue
        said += 1
        prior = followup.find_prior_session(s, repo, pr.number, pr.head_sha)
        prior_sha = prior.last_head_sha if prior is not None else ""
        if ReviewStatus(
            rt.gh,
            repo,
            pr.number,
            pr.head_sha,
            modelshare.label(rt, repo, pr.number),
            prior_head_sha=prior_sha,
        ).not_reviewing(row.detail):
            row.noted_at = _now()
            s.commit()


def _ready_after_draft(row: PrReview, pr: PullRequest) -> bool:
    """A head skipped because the PR was a draft is reviewed once the PR is marked ready, with no new push needed."""
    return row.status == "skipped" and row.detail == "a draft" and not pr.draft


def _interrupted(row: PrReview) -> bool:
    updated = row.updated if row.updated.tzinfo else row.updated.replace(tzinfo=datetime.UTC)
    return row.status == "running" and _now() - updated > INTERRUPTED_AFTER


def _before(timestamp: str, since: datetime.datetime) -> bool:
    return datetime.datetime.fromisoformat(timestamp.replace("Z", "+00:00")) < since


def expand_repos(gh: Any, repos: list[str]) -> list[str]:
    """`owner/*` becomes the repositories the token's account owns under that name (forks, archived and disabled ones left out),
    and `-owner/name` removes one; plain names pass through. Newest-pushed first, so a busy account's active repositories are polled
    before the quiet ones within the `max_reviews` bound."""
    out: list[str] = []
    skip = {r[1:].lower() for r in repos if r.startswith("-")}
    owners = {r[:-2].lower() for r in repos if r.endswith("/*")}
    if owners:
        rows = sorted(gh.owned_repos(), key=lambda d: str(d.get("pushed_at") or ""), reverse=True)
        out += [
            str(d["full_name"])
            for d in rows
            if str(d["full_name"]).split("/")[0].lower() in owners
            and not d.get("fork")
            and not d.get("archived")
            and not d.get("disabled")
        ]
    out += [r for r in repos if not r.startswith("-") and not r.endswith("/*")]
    kept: dict[str, str] = {}
    for r in out:
        if r.lower() not in skip:
            kept.setdefault(r.lower(), r)
    return list(kept.values())


def _wanted(
    s: Session, repo: str, pr: PullRequest, *, settle: float, since: datetime.datetime | None
) -> tuple[bool, int | None]:
    """Whether the PR's head needs a review now, and the row to take over when it is a retake (an interrupted pass, a failure to retry,
    a draft marked ready). Reads the database and the listing only: nothing is fetched from GitHub."""
    if settle and _age(pr.updated_at) < settle:
        return False, None  # still moving: the next pass takes it (`review_pr` checks again on the head it fetches)
    if since is not None and _before(pr.updated_at, since):
        return False, None  # not touched since the start: nothing to look up
    existing = find(s, repo, pr.number, pr.head_sha)
    if (
        existing is not None
        and not _interrupted(existing)
        and not _retry_infrastructure(s, existing)
        and not _ready_after_draft(existing, pr)
    ):
        return False, None
    return True, existing.id if existing is not None else None


def poll(
    s: Session,
    rt: ReviewRuntime,
    repos: list[str],
    *,
    llm_client: llm.LlmClient,
    max_reviews: int = 5,
    review_bots: bool = False,
    settle: float = 0,
    since: datetime.datetime | None = None,
    workers: int = 1,
    session_factory: Callable[[], AbstractContextManager[Session]] | None = None,
    check_mentions: bool = False,
) -> list[PrReview]:
    """Review new heads across `repos`, at most `max_reviews` this pass (a bound on spend; the rest wait for the next).

    Cheap enough to run every minute: one list call per repo, newest-updated first, and a pull is read in full only when its head is
    new. A push bumps `updated_at`, so a new head is among the newest-updated pulls; only a repository with more than FIRST_PAGE open
    pulls can hide one (pushed down by that many later updates before it was reviewed, or a repository added late), and it waits
    until its PR is updated again. `settle` seconds must pass since the PR last changed before its head is reviewed, so a push still being made (several commits
    in a row) is reviewed once, not once per commit.

    `workers` reviews that many heads at once (a review is mostly waiting for the model, so a pass of five takes as long as the slowest,
    not the sum); each worker has a session of its own from `session_factory`, which `workers > 1` requires. The heads to review are
    chosen first, one at a time, so two workers never take the same head."""
    todo: list[tuple[str, PullRequest, int | None]] = []
    open_prs: list[tuple[str, PullRequest]] = []
    for repo in repos:
        for pr in rt.gh.pulls(repo, state="open", max_items=FIRST_PAGE):
            open_prs.append((repo, pr))
            if len(todo) >= max_reviews:
                if check_mentions:
                    continue
                break
            wanted, replace_row = _wanted(s, repo, pr, settle=settle, since=since)
            if wanted:
                todo.append((repo, pr, replace_row))

    scan: set[tuple[str, int]] = set()
    if (
        check_mentions
    ):  # asked before the reviews: a row they write is newer than the comment that asked, and would hide it
        from strataagent.review import mentions

        scan = {
            (repo, pr.number)
            for repo, pr in open_prs
            if not (since is not None and _before(pr.updated_at, since))
            and mentions.pr_needs_mention_scan(s, repo, pr.number, pr.updated_at)
        }

    def one(session: Session, item: tuple[str, PullRequest, int | None]) -> PrReview | None:
        repo, pr, replace_row = item
        return review_pr(
            session,
            rt,
            repo,
            pr.number,
            llm_client=llm_client,
            review_bots=review_bots,
            replace_row=replace_row,
            settle=settle,
            since=since,  # a comment or a label that only bumped `updated_at` is not a new head: the check is on the head's commit date
            auto=True,
        )

    if workers <= 1 or len(todo) <= 1:
        reviewed = [r for r in (one(s, item) for item in todo) if r is not None]
    else:
        if session_factory is None:
            raise ValueError(
                "poll with several workers needs a session_factory: sessions are not shared between threads"
            )
        factory = session_factory

        def in_thread(item: tuple[str, PullRequest, int | None]) -> PrReview | None:
            with factory() as own:
                row = one(own, item)
                if row is not None:
                    own.refresh(row)
                    own.expunge(row)  # it is read after its session closes
                return row

        with ThreadPoolExecutor(max_workers=min(workers, len(todo))) as pool:
            reviewed = [r for r in pool.map(in_thread, todo) if r is not None]

    if rt.post_reviews:
        _backfill_notes(s, rt, open_prs, since)

    if check_mentions:
        from strataagent.review import mentions

        remaining = max(0, max_reviews - len(reviewed))
        for repo, pr in open_prs:
            if remaining <= 0:
                break
            if (repo, pr.number) not in scan:
                continue
            try:
                handled = mentions.handle_pr_mentions(
                    s, rt, repo, pr.number, llm_client=llm_client, review_bots=review_bots, max_actions=remaining
                )
                remaining -= sum(1 for row in handled if row.mode in ("review", "ask") and row.status != "skipped")
            except Exception as e:
                log.warning("mention check failed on %s#%s: %s", repo, pr.number, e)
    return reviewed


def recent(s: Session, *, limit: int = 30) -> list[ReviewSummary]:
    rows = s.scalars(select(PrReview).order_by(PrReview.id.desc()).limit(limit)).all()
    return [ReviewSummary.model_validate(summarise(r)) for r in rows]


def summarise(r: PrReview) -> dict[str, Any]:
    return {
        "repo": r.repo,
        "number": r.number,
        "head_sha": r.head_sha,
        "status": r.status,
        "findings_total": r.findings_total,
        "findings_posted": r.findings_posted,
        "github_review_id": r.github_review_id,
        "pipeline_run_id": r.pipeline_run_id,
        "detail": r.detail,
    }


def enqueue_pass(
    s: Session,
    rt: ReviewRuntime,
    repos: list[str],
    *,
    settle: float = 0,
    since: datetime.datetime | None = None,
    check_mentions: bool = False,
) -> list[tuple[str, int, str]]:
    """The poll that only looks: add every pull request with a head to review (or a mention to answer) to the review queue and say so on
    the PR, then return. No review is started here, so it is as cheap as a listing and never waits for a slot; the workers (`work`) take
    the queue. A PR is queued once however many pushes it gets: the worker reviews whatever head it finds. Returns (repo, number, outcome)
    for each PR added (outcome: queued) or asked for again while a worker has it."""
    out: list[tuple[str, int, str]] = []
    open_prs: list[tuple[str, PullRequest]] = []
    for repo in repos:
        for pr in rt.gh.pulls(repo, state="open", max_items=FIRST_PAGE):
            open_prs.append((repo, pr))
            wanted, _ = _wanted(s, repo, pr, settle=settle, since=since)
            reason = "a head to review" if wanted else ""
            if not wanted and check_mentions and not (since is not None and _before(pr.updated_at, since)):
                from strataagent.review import mentions

                if mentions.pr_needs_mention_scan(s, repo, pr.number, pr.updated_at):
                    reason = "a mention to answer"
            if not reason:
                continue
            outcome = queue.enqueue(s, repo, pr.number, reason)
            if outcome == "waiting":
                continue
            # A follow-up nobody asked for is still queued, for the worker to record the skip, but no review is promised.
            skipping = (
                wanted
                and not rt.auto_followup
                and followup.find_prior_session(s, repo, pr.number, pr.head_sha) is not None
            )
            out.append((repo, pr.number, "queued to skip" if skipping and outcome == "queued" else outcome))
            if outcome == "queued" and rt.post_reviews and wanted and not skipping:
                try:
                    ahead = queue.ahead_of(s, repo, pr.number)
                    prior = followup.find_prior_session(s, repo, pr.number, pr.head_sha)
                    prior_sha = prior.last_head_sha if prior is not None else ""
                    ReviewStatus(
                        rt.gh,
                        repo,
                        pr.number,
                        pr.head_sha,
                        modelshare.label(rt, repo, pr.number),
                        prior_head_sha=prior_sha,
                    ).queued(ahead)
                except Exception as e:  # the comment is a courtesy: the PR is queued whether or not it is said
                    log.warning("could not say that %s#%s is queued: %s", repo, pr.number, e)
    if rt.post_reviews:
        _backfill_notes(s, rt, open_prs, since)
    return out


class StillMoving(Exception):
    """The PR was pushed to within the settle window: it goes back to the end of the queue, so a burst of pushes is reviewed once."""


def _mention_scan(s: Session, repo: str, number: int, pr: PullRequest) -> bool:
    from strataagent.review import mentions

    return mentions.pr_needs_mention_scan(s, repo, number, pr.updated_at)


def _answer_mentions(
    s: Session,
    rt: ReviewRuntime,
    repo: str,
    number: int,
    *,
    llm_client: llm.LlmClient,
    review_bots: bool,
) -> None:
    from strataagent.review import mentions

    try:
        mentions.handle_pr_mentions(s, rt, repo, number, llm_client=llm_client, review_bots=review_bots, max_actions=5)
    except Exception as e:
        log.warning("mention check failed on %s#%s: %s", repo, number, e)


def _work_item(
    s: Session,
    rt: ReviewRuntime,
    repo: str,
    number: int,
    *,
    llm_client: llm.LlmClient,
    review_bots: bool,
    since: datetime.datetime | None,
    check_mentions: bool,
    recovered: bool = False,
    settle: float = 0,
) -> PrReview | None:
    """Do one queue item against the PR as it is now: read it again, and review the head it has if that head is wanted. `recovered`: an
    earlier take of this PR did not finish (its slot died: a restart, a kill), so a review of this head still `running` is nobody's, and
    is carried on from where it stopped (review_pr resumes the pipeline run kept in the ledger)."""
    pr = rt.gh.pull(repo, number)
    waiting = parked_review(s, repo, number)
    if waiting is not None:
        row_ = waiting[0]
        if pr.state == "open" and pr.head_sha == row_.head_sha:
            # Carried on before anything else, as a review that waited in place would have been.
            scan = check_mentions and _mention_scan(s, repo, number, pr)  # asked before the resume writes the row
            resumed = _resume_parked(s, rt, row_, llm_client=llm_client)
            if scan:
                _answer_mentions(s, rt, repo, number, llm_client=llm_client, review_bots=review_bots)
            return resumed
        # Closed, or pushed to: what it would find could no longer be posted, so no more allowance is spent on it.
        _abandon_parked(s, rt, row_, "closed" if pr.state != "open" else "pushed to")
    if pr.state != "open":
        return None  # closed or merged while it waited: nothing to review, nothing to say
    if settle and _age(pr.updated_at) < settle:
        raise StillMoving(f"{repo}#{number} was pushed to {_age(pr.updated_at):.0f} s ago")
    existing = find(s, repo, number, pr.head_sha)
    row: PrReview | None = None  # only a review made now is returned: a head already reviewed is left as it is
    # Asked before the review: the row it writes is newer than the comment that asked, and would hide it.
    scan = check_mentions and _mention_scan(s, repo, number, pr)
    retake = existing is not None and (
        _interrupted(existing)
        or (recovered and existing.status == "running")
        or _retry_infrastructure(s, existing)
        or _ready_after_draft(existing, pr)
    )
    if existing is None or retake:
        row = review_pr(
            s,
            rt,
            repo,
            number,
            llm_client=llm_client,
            review_bots=review_bots,
            replace_row=existing.id if existing is not None else None,
            since=since,
            auto=True,
            may_defer=True,
        )
    if scan:
        _answer_mentions(s, rt, repo, number, llm_client=llm_client, review_bots=review_bots)
    return row


def parked_review(s: Session, repo: str, number: int) -> tuple[PrReview, datetime.datetime] | None:
    """The PR's review that is waiting for plan allowance, with when to try it again."""
    found = s.execute(
        select(PrReview, AgentRun.not_before)
        .join(AgentRun, AgentRun.pipeline_run_id == PrReview.pipeline_run_id)
        .where(
            PrReview.repo == repo,
            PrReview.number == number,
            PrReview.status == "running",
            AgentRun.status == "queued",
            AgentRun.not_before.is_not(None),
        )
        .order_by(AgentRun.not_before)
        .limit(1)
    ).first()
    if found is None:
        return None
    row, until = found
    return None if until is None else (row, engine.aware(until))


def _resume_parked(s: Session, rt: ReviewRuntime, row: PrReview, *, llm_client: llm.LlmClient) -> PrReview | None:
    taken = s.scalars(
        update(PrReview)
        .where(PrReview.id == row.id, PrReview.status == "running", PrReview.updated == row.updated)
        .values(updated=_now())
        .returning(PrReview.id)
    ).first()
    s.commit()
    if taken is None:
        return None
    s.refresh(row)
    return _run_review(s, rt, row, llm_client=llm_client, pinned=False, allow_closed=False, resume=True, may_defer=True)


def _end_parked_attempt(s: Session, rt: ReviewRuntime, row: PrReview, why: str) -> None:
    """End a parked review's runs and pipeline, which nobody will drive again, remove its checkout and settle its record."""
    for run_id in s.scalars(
        select(AgentRun.id).where(AgentRun.pipeline_run_id == row.pipeline_run_id, AgentRun.status == "queued")
    ).all():
        engine.fail_run(s, run_id, why)
    prun = s.get(PipelineRun, row.pipeline_run_id)
    if prun is not None:
        prun.status, prun.updated = "abandoned", _now()
    s.commit()
    remove_tree(workdir_for(rt, row.repo, row.number, row.head_sha, row.id))
    _log_review_data(s, rt, row)


def _abandon_parked(s: Session, rt: ReviewRuntime, row: PrReview, what: str) -> None:
    """The PR was closed or pushed to while its review waited: end the review and its comment."""
    # The comment's identity as the review started it (a follow-up's is marked with its head), read while the row is still open.
    prun = s.get(PipelineRun, row.pipeline_run_id)
    asked = policy.parsed_input(prun.input_json) if prun is not None else {}
    prior = (
        None
        if asked.get("fresh")
        else followup.find_prior_session(s, row.repo, row.number, row.head_sha, same_head=bool(asked.get("retrigger")))
    )
    row.status, row.detail, row.updated = "stale", f"{what} while it waited for plan allowance", _now()
    s.commit()
    _end_parked_attempt(s, rt, row, f"The pull request was {what} while its review waited for plan allowance.")
    if rt.post_reviews:
        note = ReviewStatus(
            rt.gh,
            row.repo,
            row.number,
            row.head_sha,
            str(asked.get("requested_model") or "") or modelshare.label(rt, row.repo, row.number),
            prior_head_sha=prior.last_head_sha if prior is not None else "",
            details_base=rt.details_url,
        )
        note.start()
        note.finish(
            row.status,
            row.detail,
            row.findings_total,
            row.findings_posted,
            _usage(s, row),
            details_url=_details_url(s, rt, row),
        )


def _drop_superseded_parked(s: Session, rt: ReviewRuntime, repo: str, number: int) -> None:
    """A parked review that a newer one has superseded or replaced (a `review run`, a mention) is never carried on."""
    rows = s.scalars(
        select(PrReview)
        .join(AgentRun, AgentRun.pipeline_run_id == PrReview.pipeline_run_id)
        .where(
            PrReview.repo == repo,
            PrReview.number == number,
            PrReview.status.in_(("superseded", "replaced")),
            AgentRun.status == "queued",
            AgentRun.not_before.is_not(None),
        )
    ).all()
    for row in {row.id: row for row in rows}.values():
        _end_parked_attempt(s, rt, row, "A newer review took this one's place while it waited for plan allowance.")


def work(
    s: Session,
    rt: ReviewRuntime,
    *,
    llm_client: llm.LlmClient,
    worker: str,
    max_items: int = 0,
    review_bots: bool = False,
    since: datetime.datetime | None = None,
    check_mentions: bool = False,
    session_factory: Callable[[], AbstractContextManager[Session]] | None = None,
    settle: float = 0,
) -> list[PrReview]:
    """One review slot: take PRs from the queue, oldest first, and review each at the head it has when taken, until the queue is empty
    (or `max_items`, a bound on spend; 0 is no bound). A PR that fails for a reason outside the review goes back for another take
    (queue.release); the review's own failures are recorded on its row as ever."""
    done: list[PrReview] = []
    taken = 0
    while not max_items or taken < max_items:
        item = queue.claim(s, worker)
        if item is None:
            break
        taken += 1
        repo, number, item_id, recovered = item.repo, item.number, item.id, item.attempts > 1
        try:
            with queue.heartbeat(session_factory, item_id, worker):
                row = _work_item(
                    s,
                    rt,
                    repo,
                    number,
                    llm_client=llm_client,
                    review_bots=review_bots,
                    since=since,
                    check_mentions=check_mentions,
                    recovered=recovered,
                    settle=settle,
                )
        except StillMoving as e:
            s.rollback()
            log.info("%s: back in the queue to settle", e)
            queue.requeue(s, item_id)
            break  # taking it again now would only spin: the next slot (the check starts one each minute) finds it settled
        except Exception as e:
            s.rollback()
            log.warning("review of %s#%s failed outside the review, back in the queue: %s", repo, number, e)
            queue.release(s, item_id)
            continue
        waiting = parked_review(s, repo, number)
        if waiting is not None:
            queue.park(s, item_id, waiting[1])  # the slot is free while the plan is spent
        else:
            queue.finish(s, item_id)
        if row is not None:
            done.append(row)
    return done
