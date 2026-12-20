"""Logging every review of ours as a row, with the configuration it ran under and the pull request's features.

Why at the end of `review_pr`, best effort: the row is for learning which configuration suits which change, so it must
exist for every review that reached the model, but a failure to write it must never fail or delay a review. The
configuration is `config_id` (a short readable key that two reviews share exactly when they were set up the same way)
plus `config_json` with the parts; the key changes when the prompt version or any setting in it changes. The features
are computed from the files GitHub lists for the head, the same extractor the collector uses, so a live row and a
collected row of the same pull request agree."""

import datetime
import hashlib
import json
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from strataagent.models import AgentRun, PrReview, RdReviewRun, RunEvent
from strataagent.reviewdata import collect, enrich, methods

# Bumped by hand whenever the review prompt, its tools or its post rules change in a way that could change results;
# `docs/review-prompt-changes.md` says what each number was.
PROMPT_VERSION = "v3r"


def config_of(rt: Any, repo: str = "", number: int = 0) -> dict[str, Any]:
    """The configuration a `ReviewRuntime` runs: everything that decides how a review reads and what it may post.
    For a pull request (`repo`, `number`) the options that are alternatives (review/choice.py) are the ones it drew, so the arms of a split are told apart."""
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
    if getattr(rt, "tool_shares_alts", None) or getattr(rt, "tool_reveal_alts", None):
        cfg["tool_shares"] = pipeline.shares_for(rt, data)  # only for a split, so earlier configurations keep their ids
        cfg["tool_reveal"] = pipeline.reveal_for(rt, data)
    cope = pipeline.cope_for(rt, data)
    if cope != "off":  # only when on, so earlier configurations keep their ids
        cfg["context_cope"] = cope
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
    """What the review's agent runs say about their context: the model each drew, the cope method, the peak request and how often history was compacted or
    the model switched. Empty values for a review from before the context policy."""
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
    """Key two reviews share exactly when they were set up the same way: a readable part (`<model>/<prompt>/p<passes>/c<limit>`
    plus `+<method>` for each optional method in use, `methods.py`) and a short hash of the whole configuration, so a change
    to any other setting (diff format, confidence floor, turn or cost limits, posting) is a different arm too."""
    limit = "all" if cfg.get("max_comments") is None else cfg["max_comments"]
    names: list[str] = [str(m) for m in cast(list[Any], cfg.get("methods") or [])]
    extra = "".join(f"+{m}" for m in names)
    # The resolved models are an outcome of the group name (`small` may answer with another model next month), not a setting.
    stable = {k: v for k, v in cfg.items() if k != "resolved_models"}
    digest = hashlib.sha1(json.dumps(stable, sort_keys=True).encode()).hexdigest()[:6]  # noqa: S324 - a label, not security
    return f"{cfg['model']}/{cfg['prompt']}/p{cfg['passes']}/c{limit}{extra}#{digest}"


def features_for(s: Session, gh: Any, repo: str, number: int, head_sha: str) -> dict[str, Any]:
    """The `f2` feature record of the pull request as it is now: read it into the store (one GraphQL call), fetch its patches
    and the repository's facts if the store lacks them, and compute. The store row is the same one the collector fills."""
    pr = collect.collect_one(s, gh._graphql, repo, number)  # pyright: ignore[reportPrivateUsage]
    if pr is None:
        raise LookupError(f"{repo}#{number} is not readable")
    if (
        pr.head_sha != head_sha
    ):  # a push during the review, or a back-test of an earlier head: the files are not the ones reviewed
        raise LookupError(f"head moved: reviewed {head_sha[:8]}, the pull request is at {pr.head_sha[:8]}")
    enrich.ensure_repo(s, gh._graphql, repo)  # pyright: ignore[reportPrivateUsage]
    if not pr.files_fetched:
        enrich.store_files(s, pr, enrich.fetch_files(gh._pages, repo, number))  # pyright: ignore[reportPrivateUsage]
    feat = enrich.recompute(s, pr)
    s.commit()
    return feat


def record_review(
    s: Session,
    row: PrReview,
    rt: Any,
    *,
    usage: Any,
    seconds: float | None,
) -> RdReviewRun | None:
    """One `rd_review_runs` row for a review that reached the model; None when it did not or one exists already."""
    if row.pipeline_run_id is None or row.status in ("skipped", "queued", "running"):
        return None
    if s.scalars(select(RdReviewRun).where(RdReviewRun.pr_review_id == row.id)).first() is not None:
        return None
    cfg = config_of(rt, row.repo, row.number)
    ctx = context_of_review(s, row.pipeline_run_id)
    if cfg.get("context_route") and ctx["model"]:
        cfg["model"] = ctx["model"]  # a routed draw depends on the pull request's size: the run knows which it was
    if ctx["cope"] and ctx["cope"] != "off":
        cfg["context_cope"] = ctx["cope"]
    cfg["resolved_models"] = getattr(usage, "models", "") if usage is not None else ""
    try:
        feat = features_for(s, rt.gh, row.repo, row.number, row.head_sha)
    except Exception as e:  # features are the optional half: the configuration and cost are worth keeping without them
        s.rollback()
        feat = {"version": enrich.VERSION, "error": f"{type(e).__name__}: {e}"[:200]}
    run = RdReviewRun(
        pr_review_id=row.id,
        repo=row.repo,
        number=row.number,
        head_sha=row.head_sha,
        config_id=config_id(cfg),
        created=datetime.datetime.now(datetime.UTC),
        config_json=json.dumps(cfg, sort_keys=True),
        features_json=json.dumps(feat, sort_keys=True),
        features_version=enrich.VERSION,
        status=row.status,
        findings_total=row.findings_total,
        findings_posted=row.findings_posted,
        tokens_in=int(getattr(usage, "tokens_in", 0) or 0),
        tokens_out=int(getattr(usage, "tokens_out", 0) or 0),
        cache_read=int(getattr(usage, "cache_read", 0) or 0),
        turns=int(getattr(usage, "turns", 0) or 0),
        cost_usd=float(getattr(usage, "cost_usd", 0) or 0),
        list_cost_usd=float(getattr(usage, "list_cost_usd", None) or getattr(usage, "cost_usd", 0.0) or 0.0),
        seconds=seconds,
        peak_context=ctx["peak"],
        compactions=ctx["compactions"],
        switches=ctx["switches"],
    )
    s.add(run)
    s.commit()
    return run
