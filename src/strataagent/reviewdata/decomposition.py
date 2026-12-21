"""Inverse-probability reporting for ordinary incoming pull requests.

Only an explicit weighted assignment in committed pipeline input is sampled.
Manual reruns, custom runtimes, and follow-up heads are not new treatment
units. Every metric names its usable PR denominator. Service failures are
stratified by resolved model and UTC day, independently of review quality.
"""

from __future__ import annotations

import datetime
import json
import math
from decimal import Decimal
from fractions import Fraction
from typing import Any, Literal, cast

from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent.models import AgentRun, PipelineRun, PrReview, RdPr, RdReviewRun
from strataagent.review import policy
from strataagent.reviewdata.compare import error_kind, parse_since, since_default, size_band

EvidenceStatus = Literal["complete", "incomplete", "legacy_incomplete"]
Metric = dict[tuple[str, int], tuple[float, float]]


class SampledAttempt(ApiModel):
    repo: str
    number: int
    head_sha: str
    pipeline_run_id: int
    profile: Literal["normal", "extended"]
    probability: float
    probability_exact: str
    weight: float
    status: str
    quality: Literal["not_adjudicated"] = "not_adjudicated"


class CohortSummary(ApiModel):
    """A sampled cohort. ``*_observed`` counts real PRs, not comments or attempts.

    ``*_effective_sample`` is Kish's count from those PRs' inverse-probability
    weights. It is a weighting diagnostic, not an independent sample size.
    Missing or pre-terminal records do not become zero outcomes. A reserved zero
    after a completed zero-cost model call is different from an unknown cost.
    """

    profile: Literal["normal", "extended"]
    size: str
    resolved_model: str
    service_failure_window: str
    prs: int
    attempts: int
    completed: int
    failed: int
    completion_observed: int
    completion_effective_sample: float | None
    completion_mean: float | None
    completion_pr_se: float | None
    attempts_mean: float
    cost_list_observed: int
    cost_list_effective_sample: float | None
    cost_list_mean: float | None
    cost_list_pr_se: float | None
    turns_observed: int
    turns_effective_sample: float | None
    turns_mean: float | None
    turns_pr_se: float | None
    findings_observed: int
    findings_effective_sample: float | None
    findings_mean: float | None
    findings_pr_se: float | None
    reliability_observed: int
    reliability_effective_sample: None = None
    reliability_mean: float | None
    reliability_pr_se: float | None
    unresolved_attempts: int
    excluded_attempts: int
    legacy_incomplete_attempts: int
    excluded_note: str = (
        "Unsettled admissions have no honest profile cohort; the report carries the single unassigned count."
    )
    service_failures: int
    service_failure_kinds: dict[str, int]
    service_evidence_observed: int
    service_evidence_status: EvidenceStatus
    quality_mean: None = None
    quality_status: Literal["not_adjudicated_at_pr_level"] = "not_adjudicated_at_pr_level"
    service_failure_definition: str = (
        "failed AgentRun outcome_json errors classified as quota/outage, on this pipeline; UTC day is the "
        "initial PR admission day and is not a quality window. Absence of a model call is not provider health."
    )
    legacy_incomplete_definition: str = (
        "pre-terminal-settlement records, or records with missing/invalid terminal/settled/usage_complete "
        "markers; means cannot be reconstructed from an old populated numeric field"
    )
    method: str = (
        "inverse-probability weighted PR mean; observed count and Kish effective PR count per metric; "
        "approximate design-based PR-cluster SE with finite-certainty correction; two or more PRs for SE"
    )


def configuration(value: str) -> dict[str, Any]:
    try:
        raw: Any = json.loads(value)
    except ValueError:
        return {}
    return cast(dict[str, Any], raw) if isinstance(raw, dict) else {}


def excluded_attempts(s: Session, since: datetime.datetime) -> int:
    """Settled records that have no sampled assignment to an honest cohort."""
    return sum(
        not bool(configuration(rd.config_json).get("rct_eligible"))
        for rd in s.scalars(select(RdReviewRun).where(RdReviewRun.created >= since))
    )


def _weighted_mean(values: list[tuple[float, float]]) -> float | None:
    """Hajek mean: numerator weighted by 1/p, divided by total observed weight."""
    denominator = sum(weight for _, weight in values)
    if not values or denominator <= 0 or not math.isfinite(denominator):
        return None
    return sum(value * weight for value, weight in values) / denominator


def effective_sample(values: Metric) -> float | None:
    """Kish effective PR count for the PRs actually usable for one metric."""
    weights = [weight for _, weight in values.values()]
    squared = sum(weight * weight for weight in weights)
    return sum(weights) ** 2 / squared if squared else None


def _cluster_se(clusters: Metric) -> float | None:
    """Approximate design-based linearization SE over independent PRs.

    ``w*(w-1)`` supplies the certainty/finite-population correction: probability
    one has no allocation-sampling variance. It is not exact joint-inclusion
    variance for high-entropy unequal-probability sampling.
    """
    if len(clusters) < 2:
        return None
    values = [value for value, _ in clusters.values()]
    weights = [weight for _, weight in clusters.values()]
    mean_weight = sum(weights) / len(clusters)
    denominator = sum(weights)
    centre = sum(value * weight for value, weight in zip(values, weights, strict=True)) / denominator
    corrected = sum(
        weight * (weight - 1) * (value - centre) ** 2 for value, weight in zip(values, weights, strict=True)
    )
    return math.sqrt(corrected / (len(clusters) * (len(clusters) - 1) * mean_weight**2))


def sampled(s: Session, *, since: Any = None) -> list[SampledAttempt]:
    """Select incoming weighted cohorts from pipeline input, never today's runtime settings."""
    cutoff = parse_since(since) if isinstance(since, str) else since or since_default()
    rows = s.execute(
        select(PrReview, PipelineRun)
        .join(PipelineRun, PrReview.pipeline_run_id == PipelineRun.id)
        .where(PrReview.created >= cutoff)
        .order_by(PrReview.repo, PrReview.number, PrReview.created, PrReview.id)
    ).all()
    result: list[SampledAttempt] = []
    seen: dict[tuple[str, int], tuple[str, str]] = {}
    for row, pipeline in rows:
        data = configuration(pipeline.input_json)
        assignment = policy.assignment_of(data)
        if (
            not data.get("rct_eligible")
            or assignment is None
            or assignment.source != "weighted"
            or assignment.admission not in ("eligible_settled", "eligible_unsettled")
        ):
            continue
        identity = (str(assignment.profile), str(assignment.draw))
        previous = seen.setdefault((row.repo, row.number), identity)
        if previous != identity:
            raise ValueError(f"Conflicting frozen cohorts for {row.repo}#{row.number}")
        probability = Fraction(cast(Decimal, assignment.probability))
        result.append(
            SampledAttempt(
                repo=row.repo,
                number=row.number,
                head_sha=row.head_sha,
                pipeline_run_id=pipeline.id,
                profile=cast(Literal["normal", "extended"], assignment.profile),
                probability=float(probability),
                probability_exact=str(probability),
                weight=float(1 / probability),
                status=row.status,
            )
        )
    return result


def evidence_status(rd: RdReviewRun | None) -> EvidenceStatus:
    """Distinguish an unresolved new attempt from numeric fields written before terminal settlement."""
    if rd is None:
        return "incomplete"
    config = configuration(rd.config_json)
    keys = ("terminal", "settled", "usage_complete")
    if any(not isinstance(config.get(key), bool) for key in keys):
        return "legacy_incomplete"
    return "complete" if config["settled"] else "incomplete"


def outcome_rows(s: Session, *, since: Any = None, by_size: bool = False) -> list[dict[str, Any]]:
    """Observable real-traffic denominators, weighted costs and explicit unresolved/legacy counts.

    A failed post with a model summary and cost is unresolved, not a finished
    failure (and definitely not success). Service failures describe provider
    outcomes under a model and day, not the quality of the review's findings.
    """
    cutoff = parse_since(since) if isinstance(since, str) else since or since_default()
    reviews: dict[tuple[str, int, str], tuple[PrReview, RdReviewRun | None]] = {}
    for pr, rd in s.execute(
        select(PrReview, RdReviewRun)
        .outerjoin(RdReviewRun, RdReviewRun.pr_review_id == PrReview.id)
        .where(PrReview.created >= cutoff)
    ):
        key = (pr.repo, pr.number, pr.head_sha)
        if key in reviews:
            raise ValueError(f"Multiple review-data rows for reservation {pr.id}")
        reviews[key] = (pr, rd)
    prs = {(p.repo, p.number): p for p in s.scalars(select(RdPr))}
    selected = sampled(s, since=cutoff)
    pipeline_ids = [attempt.pipeline_run_id for attempt in selected]
    failures: dict[int, list[AgentRun]] = {run_id: [] for run_id in pipeline_ids}
    if pipeline_ids:
        for run in s.scalars(select(AgentRun).where(AgentRun.pipeline_run_id.in_(pipeline_ids))):
            if run.pipeline_run_id is not None:
                failures[run.pipeline_run_id].append(run)
    excluded_attempts = sum(
        not bool(configuration(rd.config_json).get("rct_eligible")) for _pr, rd in reviews.values() if rd is not None
    )
    groups: dict[
        tuple[Literal["normal", "extended"], str, str, str],
        dict[tuple[str, int], tuple[SampledAttempt, PrReview, RdReviewRun | None]],
    ] = {}
    for attempt in selected:
        pr, rd = reviews[(attempt.repo, attempt.number, attempt.head_sha)]
        base = prs.get((attempt.repo, attempt.number))
        size = (
            size_band(base.additions + base.deletions)
            if by_size and base is not None
            else "unavailable"
            if by_size
            else ""
        )
        created = pr.created if pr.created.tzinfo else pr.created.replace(tzinfo=datetime.UTC)
        window = created.astimezone(datetime.UTC).date().isoformat()
        served = sorted({run.resolved_model for run in failures[attempt.pipeline_run_id] if run.resolved_model})
        model = ",".join(served) or "unknown"
        cluster = (attempt.repo, attempt.number)
        group = groups.setdefault((attempt.profile, size, model, window), {})
        if cluster in group:
            raise ValueError(f"Multiple primary sampled heads for {attempt.repo}#{attempt.number}")
        group[cluster] = (attempt, pr, rd)

    output: list[dict[str, Any]] = []
    for (profile, size, model, window), clusters in groups.items():
        observations = list(clusters.values())
        completion: Metric = {}
        settled: dict[tuple[str, int], tuple[float, RdReviewRun]] = {}
        legacy = 0
        completed = 0
        failed = 0
        unresolved = 0
        for key, (attempt, pr, rd) in clusters.items():
            evidence = evidence_status(rd)
            legacy += evidence == "legacy_incomplete"
            if evidence != "complete" or rd is None:
                unresolved += 1
                continue
            completed += pr.status == "done"
            failed += pr.status == "failed"
            config = configuration(rd.config_json)
            completion[key] = (1.0 if pr.status == "done" else 0.0, attempt.weight)
            if config["usage_complete"] and rd.seconds is not None:
                settled[key] = (attempt.weight, rd)
        costs = {key: (float(rd.list_cost_usd), weight) for key, (weight, rd) in settled.items()}
        turns = {key: (float(rd.turns), weight) for key, (weight, rd) in settled.items()}
        findings = {key: (float(rd.findings_total), weight) for key, (weight, rd) in settled.items()}
        service_kinds: dict[str, int] = {}
        service_observed = 0
        for attempt, _pr, rd in observations:
            runs = failures[attempt.pipeline_run_id]
            for run in runs:
                if run.status == "failed":
                    kind = error_kind(run.outcome_json)
                    if kind in ("quota", "outage"):
                        service_kinds[kind] = service_kinds.get(kind, 0) + 1
            # "None observed" applies only to records that can actually name their outcomes; it is not
            # interpreted as a healthy provider before the model was called.
            if evidence_status(rd) == "complete" and bool(runs) and all(run.outcome_json is not None for run in runs):
                service_observed += 1
        status: EvidenceStatus = (
            "legacy_incomplete" if legacy else "complete" if service_observed == len(observations) else "incomplete"
        )
        summary = CohortSummary(
            profile=profile,
            size=size,
            resolved_model=model,
            service_failure_window=window,
            prs=len(clusters),
            attempts=len(observations),
            completed=completed,
            failed=failed,
            completion_observed=len(completion),
            completion_effective_sample=effective_sample(completion),
            completion_mean=_weighted_mean(list(completion.values())),
            completion_pr_se=_cluster_se(completion),
            attempts_mean=1.0,  # retries/follow-ups retain the original reservation, not new attempts
            cost_list_observed=len(costs),
            cost_list_effective_sample=effective_sample(costs),
            cost_list_mean=_weighted_mean(list(costs.values())),
            cost_list_pr_se=_cluster_se(costs),
            turns_observed=len(turns),
            turns_effective_sample=effective_sample(turns),
            turns_mean=_weighted_mean(list(turns.values())),
            turns_pr_se=_cluster_se(turns),
            findings_observed=len(findings),
            findings_effective_sample=effective_sample(findings),
            findings_mean=_weighted_mean(list(findings.values())),
            findings_pr_se=_cluster_se(findings),
            reliability_observed=0,
            reliability_mean=None,
            reliability_pr_se=None,
            unresolved_attempts=unresolved,
            excluded_attempts=0,
            legacy_incomplete_attempts=legacy,
            service_failures=sum(service_kinds.values()),
            service_failure_kinds=service_kinds,
            service_evidence_observed=service_observed,
            service_evidence_status=status,
        )
        output.append(summary.model_dump(mode="json"))
    return sorted(output, key=lambda row: (str(row["profile"]), str(row["size"]), str(row["service_failure_window"])))
