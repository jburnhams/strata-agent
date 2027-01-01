"""Best-effort attribution, fingerprint and usage capture; review-data failures never block a review.

An admitted attempt reserves one row before its first pipeline stage, then settles that same row with the
actual usage and finding outcomes. The reservation preserves the frozen PipelineRun input; it does not assert
that an agent started or manufacture completion evidence when no agent was created.
"""

import datetime
import hashlib
import json
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from strataagent.models import AgentRun, PipelineRun, PrReview, RdReviewRun, RunEvent
from strataagent.review import policy
from strataagent.reviewdata import collect, enrich, methods

# Bumped by hand whenever the review prompt, its tools or its post rules change in a way that could change results;
# `docs/review-prompt-changes.md` says what each number was.
PROMPT_VERSION = "v3t"


def config_of(rt: Any, repo: str = "", number: int = 0) -> dict[str, Any]:
    """The behavior configuration a `ReviewRuntime` runs, with any alternatives already drawn for this PR."""
    from strataagent.review import modelshare, pipeline

    data = {"repo": repo, "number": number}
    cfg: dict[str, Any] = {
        "model": modelshare.pick(rt.model, data),
        "prompt": PROMPT_VERSION,
        "passes": rt.passes,
        "max_comments": rt.max_comments,
        "diff_format": rt.diff_format,
        "min_confidence": rt.min_confidence,
        "numbered_tools": rt.numbered_tools,
        "max_turns": rt.max_turns,
        "enforce_size": rt.enforce_size,
        "max_cost_usd": rt.max_cost_usd,
        "post_reviews": rt.post_reviews,
        "post_clean": rt.post_clean,
        "methods": methods.active_methods(rt),
    }
    if (
        "|" in f"{getattr(rt, 'effort_free', '')}{getattr(rt, 'effort_paid', '')}"
    ):  # only when drawn, so earlier configurations keep their ids
        cfg["effort"] = pipeline.effort_for(rt, str(cfg["model"]), data)
    if getattr(rt, "profile_options", ()) or getattr(rt, "profile", None) is not None:
        cfg["review_profile"] = rt.profile
    if getattr(rt, "tool_shares_alts", None) or getattr(rt, "tool_reveal_alts", None):
        cfg["tool_shares"] = pipeline.shares_for(rt, data)
        cfg["tool_reveal"] = pipeline.reveal_for(rt, data)
    if getattr(rt, "context_restarts", "0") != "0":  # only when on, so earlier configurations keep their ids
        cfg["context_restarts"] = pipeline.restarts_for(rt, data)
    if getattr(rt, "context_route", False):
        cfg["context_route"] = True
    return cfg


def _find(obj: Any, key: str) -> Any:
    """The first value stored under `key` anywhere in a decoded JSON document (None when absent)."""
    if isinstance(obj, dict):
        d = cast(dict[str, Any], obj)
        if key in d:
            return d[key]
        for v in d.values():
            hit = _find(v, key)
            if hit is not None:
                return hit
    elif isinstance(obj, list):
        for v in cast(list[Any], obj):
            hit = _find(v, key)
            if hit is not None:
                return hit
    return None


def context_of_review(s: Session, pipeline_run_id: int) -> dict[str, Any]:
    """Context evidence from the review's actual agent runs; no reservation implies that any exists."""
    runs = s.scalars(select(AgentRun).where(AgentRun.pipeline_run_id == pipeline_run_id).order_by(AgentRun.id)).all()
    out: dict[str, Any] = {"model": None, "cope": None, "peak": None, "compactions": 0, "switches": 0}
    for r in runs:
        if out["model"] is None:
            out["model"] = r.model
        try:
            spec = json.loads(r.spec_json)
            state = json.loads(r.state_json)
        except ValueError:
            continue
        cope = _find(spec, "context_cope")
        if out["cope"] is None and isinstance(cope, str):
            out["cope"] = cope
        peak = _find(state, "ctx_peak")
        if isinstance(peak, int | float):
            out["peak"] = max(int(peak), out["peak"] or 0)
    ids = [r.id for r in runs]
    if ids:
        for kind, key in (("compaction", "compactions"), ("context_switch", "switches")):
            out[key] = int(
                s.scalar(
                    select(func.count()).select_from(RunEvent).where(RunEvent.run_id.in_(ids), RunEvent.kind == kind)
                )
                or 0
            )
    return out


def config_id(cfg: dict[str, Any]) -> str:
    """Keep the established readable key, hashing the frozen behavior with its cohort provenance.

    Admission bookkeeping and the large state blob are not behavior settings; the cohort and frozen input
    digest are included so two sampled PRs can never silently draw different configurations under one key.
    """
    limit = "all" if cfg.get("max_comments") is None else cfg["max_comments"]
    names: list[str] = [str(m) for m in cast(list[Any], cfg.get("methods") or [])]
    extra = "".join(f"+{m}" for m in names)
    bookkeeping = {
        "admission_version",
        "review_assignment",
        "review_config_version",
        "pipeline_input",
        "rct_eligible",
        "outside_rct_why",
        "reserved",
        "settled",
        "disposition",
        "usage_complete",
        "resolved_models",
    }
    stable = {k: v for k, v in cfg.items() if k not in bookkeeping}
    # The resolved models are an outcome of a group name, not a setting. Input is identified by a digest,
    # preserving the cohort and exclusion reason without putting the graph/input blob in every comparison id.
    raw_input = cfg.get("pipeline_input")
    if isinstance(raw_input, dict):
        stable["pipeline_input_digest"] = hashlib.sha256(json.dumps(raw_input, sort_keys=True).encode()).hexdigest()[
            :12
        ]
        for name in ("review_assignment", "rct_eligible", "outside_rct_why", "review_config_version"):
            stable[name] = cfg.get(name)
    digest = hashlib.sha1(json.dumps(stable, sort_keys=True).encode()).hexdigest()[:6]  # noqa: S324 - a label, not security
    return f"{cfg['model']}/{cfg['prompt']}/p{cfg['passes']}/c{limit}{extra}#{digest}"


def features_for(s: Session, gh: Any, repo: str, number: int, head_sha: str) -> dict[str, Any]:
    """Compute the reviewed head's features through the same collector as external review data."""
    pr = collect.collect_one(s, gh._graphql, repo, number)  # pyright: ignore[reportPrivateUsage]
    if pr is None:
        raise LookupError(f"{repo}#{number} is not readable")
    if pr.head_sha != head_sha:
        raise LookupError(f"head moved: reviewed {head_sha[:8]}, the pull request is at {pr.head_sha[:8]}")
    enrich.ensure_repo(s, gh._graphql, repo)  # pyright: ignore[reportPrivateUsage]
    if not pr.files_fetched:
        enrich.store_files(s, pr, enrich.fetch_files(gh._pages, repo, number))  # pyright: ignore[reportPrivateUsage]
    feat = enrich.recompute(s, pr)
    s.commit()
    return feat


def _pipeline_input(s: Session, row: PrReview) -> dict[str, Any]:
    """Read the reservation or its durable pipeline, never a fresh assignment at completion time."""
    existing = s.scalars(select(RdReviewRun).where(RdReviewRun.pr_review_id == row.id)).first()
    if existing is not None:
        config: dict[str, Any] = json.loads(existing.config_json)
        frozen = config.get("pipeline_input")
        if isinstance(frozen, dict):
            return policy.parsed_input(cast(dict[str, Any], frozen))
    if row.pipeline_run_id is not None:
        pipeline = s.get(PipelineRun, row.pipeline_run_id)
        if pipeline is None:
            raise ValueError(
                "A review's frozen pipeline is missing; its cohort cannot be inferred from ambient settings."
            )
        return policy.parsed_input(pipeline.input_json)
    # Historical/unadmitted rows cannot become an experimental cohort through completion-time settings.
    return {}


def _uses_eligibility(input_json: dict[str, Any]) -> bool:
    assignment = policy.assignment_of(input_json)
    return bool(
        input_json.get("rct_eligible")
        and assignment is not None
        and assignment.source == "weighted"
        and assignment.admission in ("eligible_settled", "eligible_unsettled")
    )


def record_admission(
    s: Session, row: PrReview, pipeline_input: dict[str, Any], *, enabled: bool = True
) -> RdReviewRun | None:
    """Reserve an attempt before its stages. A resume updates this row, never a completion clone."""
    if not enabled:
        return None
    assignment = policy.assignment_of(pipeline_input)
    existing = s.scalars(select(RdReviewRun).where(RdReviewRun.pr_review_id == row.id)).first()
    config: dict[str, Any] = json.loads(existing.config_json) if existing is not None else {}
    previous = config.get("pipeline_input")
    if isinstance(previous, dict):
        original = policy.assignment_of(cast(dict[str, Any], previous))
        original_key = (original.profile, original.probability, original.draw) if original is not None else None
        new_key = (assignment.profile, assignment.probability, assignment.draw) if assignment is not None else None
        if original_key != new_key:
            raise ValueError("A reserved attempt cannot change its PR-keyed cohort or frozen draw.")
        if config.get("settled"):
            if previous != pipeline_input:
                raise ValueError("A settled attempt cannot be re-admitted with a different input or disposition.")
            return existing  # terminal outcome and complete/incomplete usage are both monotonic evidence
    eligible = _uses_eligibility(pipeline_input)
    config.update(
        {
            "admission_version": 1,
            "review_assignment": assignment.model_dump(mode="json") if assignment is not None else None,
            "review_config_version": pipeline_input.get("review_config_version"),
            "pipeline_input": pipeline_input,
            "rct_eligible": eligible,
            "outside_rct_why": None
            if eligible
            else (assignment.admission if assignment is not None else "legacy_admission"),
            "reserved": True,
            "usage_complete": False,
        }
    )
    if existing is None:
        existing = RdReviewRun(
            pr_review_id=row.id,
            repo=row.repo,
            number=row.number,
            head_sha=row.head_sha,
            config_id=f"reserved#{row.id}",
            created=datetime.datetime.now(datetime.UTC),
            config_json=json.dumps(config, sort_keys=True),
            features_json=json.dumps({"version": enrich.VERSION, "pending": True}),
            features_version=enrich.VERSION,
            status=row.status,
            findings_total=0,
            findings_posted=0,
            tokens_in=0,
            tokens_out=0,
            cache_read=0,
            turns=0,
            cost_usd=0.0,
            list_cost_usd=0.0,
            seconds=None,
        )
        s.add(existing)
    else:
        existing.config_json = json.dumps(config, sort_keys=True)
        existing.status = row.status
    s.commit()
    return existing


def link_pipeline_run(s: Session, row: PrReview, pipeline: PipelineRun) -> RdReviewRun | None:
    """Link the one shared PR/PipelineRun identity before the first stage."""
    if row.pipeline_run_id != pipeline.id:
        raise ValueError("The pipeline must be linked to its PR review before this attempt is admitted.")
    return record_admission(s, row, policy.parsed_input(pipeline.input_json))


def terminal_review(s: Session, row: PrReview, rt: Any, frozen: dict[str, Any]) -> bool:
    """Whether the durable pipeline reached a terminal outcome, not merely whether an answer used tokens.

    A failed post (or failed model stage) has a real agent answer and measured usage, but can still be resumed.
    Recording its cost snapshot must not settle the attempt as a successful observation. An already-settled row
    never becomes unobserved under a later failing or malformed request.
    """
    existing = s.scalars(select(RdReviewRun).where(RdReviewRun.pr_review_id == row.id)).first()
    if existing is not None and json.loads(existing.config_json).get("settled") is True:
        return True
    if row.status in ("skipped", "stale"):
        return True
    if row.pipeline_run_id is None:
        return False
    prun = s.get(PipelineRun, row.pipeline_run_id)
    if prun is None:
        raise ValueError(f"review {row.id} lost its durable pipeline before recording its outcome")
    if row.status in ("replaced", "superseded"):
        return prun.status == "abandoned"  # ended while parked: nothing will resume it
    if row.status == "done":
        return prun.status == "done"
    if row.status != "failed" or prun.status != "failed":
        return False
    from strataagent import pipelines
    from strataagent.review.pipeline import build_pipeline

    pipeline = build_pipeline(policy.restore(rt, frozen))
    if prun.current_stage < len(pipeline.stages) and isinstance(
        pipeline.stages[prun.current_stage], pipelines.DeterministicStage
    ):
        # A post that still failed after its resume cap has not published. Unlike a completed
        # model-stage failure, retry exhaustion cannot turn it into a terminal publication outcome.
        return False
    return not pipelines.resumable_failure(s, prun, pipeline)


def record_review(
    s: Session,
    row: PrReview,
    rt: Any,
    *,
    usage: Any,
    seconds: float | None,
) -> RdReviewRun | None:
    """Complete an admitted review's record in place; failure still retains its admission and usage."""
    existing = s.scalars(select(RdReviewRun).where(RdReviewRun.pr_review_id == row.id)).first()
    if row.status in ("queued", "running"):
        return existing
    if existing is None and (row.pipeline_run_id is None or row.status == "skipped"):
        return None
    if existing is not None and json.loads(existing.config_json).get("settled") is True:
        return existing
    frozen = _pipeline_input(s, row)
    assignment = policy.assignment_of(frozen)
    previous: dict[str, Any] = json.loads(existing.config_json) if existing is not None else {}
    source = frozen.get("review_config")
    cfg: dict[str, Any] = (
        config_of(policy.restore(rt, frozen), row.repo, row.number)
        if isinstance(source, dict)
        else config_of(rt, row.repo, row.number)
    )
    if assignment is not None:
        cfg["review_profile"] = assignment.profile
    ctx = context_of_review(s, row.pipeline_run_id) if row.pipeline_run_id is not None else {}
    if cfg.get("context_route") and ctx.get("model"):
        cfg["model"] = ctx["model"]  # routing is an outcome of the PR's size, not a new profile assignment
        if "effort" in cfg:
            from strataagent.review import pipeline

            cfg["effort"] = pipeline.effort_for(rt, cfg["model"], {"repo": row.repo, "number": row.number})
    if ctx.get("cope") and ctx["cope"] != "off":
        cfg["context_cope"] = ctx["cope"]
    # A retry whose usage lookup fails keeps the earlier measured snapshot rather than overwriting it with zeros.
    keep_usage = usage is None and existing is not None
    cfg["resolved_models"] = (
        getattr(usage, "models", "") if usage is not None else str(previous.get("resolved_models") or "")
    )
    eligible = bool(previous.get("rct_eligible")) and _uses_eligibility(frozen)
    terminal = terminal_review(s, row, rt, frozen)
    cfg.update(
        {
            "admission_version": 1,
            "review_assignment": assignment.model_dump(mode="json") if assignment is not None else None,
            "review_config_version": frozen.get("review_config_version"),
            "pipeline_input": frozen,
            "rct_eligible": eligible,
            "outside_rct_why": None
            if eligible
            else (assignment.admission if assignment is not None else "legacy_admission"),
            # Incomplete attempts retain their measured usage as a snapshot, never a terminal zero-cost result.
            "usage_complete": bool(previous.get("usage_complete") or (terminal and usage is not None)),
            "settled": terminal,
            "terminal": terminal,
            "reserved": existing is not None,
            "disposition": row.status,
        }
    )
    try:
        # A replaced row's head is renamed to free its slot; the admitted record holds the real one.
        head = existing.head_sha if existing is not None else row.head_sha
        feat = features_for(s, rt.gh, row.repo, row.number, head)
    except Exception as e:  # features are optional; the immutable configuration and observed usage are not
        s.rollback()
        feat = {"version": enrich.VERSION, "error": f"{type(e).__name__}: {e}"[:200]}
    values: dict[str, Any] = {
        "config_id": config_id(cfg),
        "config_json": json.dumps(cfg, sort_keys=True),
        "features_json": json.dumps(feat, sort_keys=True),
        "features_version": enrich.VERSION,
        "status": row.status,
        "findings_total": row.findings_total,
        "findings_posted": row.findings_posted,
        "tokens_in": int(getattr(usage, "tokens_in", 0) or 0),
        "tokens_out": int(getattr(usage, "tokens_out", 0) or 0),
        "cache_read": int(getattr(usage, "cache_read", 0) or 0),
        "turns": int(getattr(usage, "turns", 0) or 0),
        "cost_usd": float(getattr(usage, "cost_usd", 0) or 0),
        "list_cost_usd": float(getattr(usage, "list_cost_usd", None) or getattr(usage, "cost_usd", 0.0) or 0.0),
        "seconds": seconds,
        "peak_context": ctx.get("peak"),
        "compactions": ctx.get("compactions", 0),
        "switches": ctx.get("switches", 0),
    }
    if keep_usage and existing is not None:
        for name in ("tokens_in", "tokens_out", "cache_read", "turns", "cost_usd", "list_cost_usd"):
            values[name] = getattr(existing, name)
        if seconds is None:
            values["seconds"] = existing.seconds
    if existing is None:
        existing = RdReviewRun(
            pr_review_id=row.id,
            repo=row.repo,
            number=row.number,
            head_sha=row.head_sha,
            created=datetime.datetime.now(datetime.UTC),
            **values,
        )
        s.add(existing)
    else:
        for name, value in values.items():
            setattr(existing, name, value)
    s.commit()
    return existing


def settle_review(s: Session, row: PrReview, rt: Any, *, usage: Any, seconds: float | None) -> RdReviewRun | None:
    """Settle only a durable terminal outcome; leave resumable failures available for their next retry."""
    before = s.scalars(select(RdReviewRun).where(RdReviewRun.pr_review_id == row.id)).first()
    if before is not None and json.loads(before.config_json).get("settled") is True:
        return before  # a settled disposition and its usage are monotonic evidence; never rewrite them
    existing = record_review(s, row, rt, usage=usage, seconds=seconds)
    if existing is None:
        return None
    config: dict[str, Any] = json.loads(existing.config_json)
    # `record_review` checks the pipeline, including whether a GitHub post can be resumed. Never promote
    # an answer/usage snapshot just because this final logging hook was called.
    config["settled"] = config.get("terminal") is True
    config["disposition"] = "settled" if config["settled"] and row.status == "done" else row.status
    existing.config_json = json.dumps(config, sort_keys=True)
    s.commit()
    return existing
