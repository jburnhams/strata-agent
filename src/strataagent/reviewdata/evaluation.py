"""One observable slice of the sampled comparison, with explicit incomparability.

There is no full-review quality score or ICE extrapolation here. Provider
outcomes are reported beside, never substituted for, finding-level judgment.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Literal, cast

from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent.models import AgentRun, PipelineRun, PrReview, RdItem, RdPr, RdReviewRun
from strataagent.review.policy import assignment_of
from strataagent.reviewdata.acted import acted_on
from strataagent.reviewdata.compare import error_kind
from strataagent.reviewdata.decomposition import SampledAttempt, configuration, evidence_status


class QualityMetric(ApiModel):
    name: str
    effective_sample: float | None
    numerator: int
    denominator: int
    mean: float | None


class ServiceFailureIncompatibility(ApiModel):
    profile: str
    resolved_model: str
    stage: Literal["fixed_review_slice"] = "fixed_review_slice"
    window: str
    status: str
    configuration_version: int | None = None
    choice_namespace: str | None = None
    implementation_release: str | None = None
    quota: int
    outage: int
    attempts: int = 0
    evidence_observed: int = 0
    excluded: bool = False


class EvaluationOutcome(ApiModel):
    profile: str
    model: str
    stage: Literal["fixed_review_slice"] = "fixed_review_slice"
    execution_time_window: str
    configuration_version: int | None = None
    choice_namespace: str | None = None
    implementation_release: str | None = None
    sampled_pull_requests: int
    run_count: int
    reliability: QualityMetric
    finding_precision: QualityMetric
    cost_effectiveness: QualityMetric
    finding_attribution_unknown: int
    excluded_attempts: int
    excluded_unweighted_attempts: int
    legacy_incomplete_attempts: int
    unresolved_attempts: int
    service_failure_incompatibilities: list[ServiceFailureIncompatibility]
    notes: list[str]


def _served_models(runs: list[AgentRun]) -> str:
    """Execution evidence, not the runtime's requested model or a configured fallback label."""
    return ",".join(sorted({run.resolved_model for run in runs if run.resolved_model})) or "unknown"


def provenance(pipeline: PipelineRun | None) -> tuple[int | None, str | None]:
    """Record the assignment's immutable configuration, never guess an application build.

    There is no persisted source revision. A requested/fallback model is not an observed release or
    a provider identity. Assignment SHA-pinning is checked separately when reading a sampled row.
    """
    if pipeline is None:
        return None, None
    data = configuration(pipeline.input_json)
    assignment = assignment_of(data)
    namespace = assignment.choice.namespace if assignment is not None and assignment.choice is not None else None
    version = data.get("review_config_version")
    return int(version) if isinstance(version, int) else None, str(namespace) if isinstance(namespace, str) else None


def _attempt_effective_sample(weights: list[float]) -> float | None:
    """Kish effective sample over independent PR draws, one weight per draw."""
    squared = sum(weight * weight for weight in weights)
    return sum(weights) ** 2 / squared if squared else None


def _weighted_share(values: list[tuple[float, bool]]) -> float | None:
    """Inverse-probability weighted share of the true entries."""
    total = sum(weight for weight, _ in values)
    return sum(weight for weight, hit in values if hit) / total if total > 0 else None


def evaluate_sampled(s: Session, attempts: list[SampledAttempt]) -> dict[str, EvaluationOutcome]:
    """Report a first-model, first-pass ordinary-budget slice, excluding only incompatible configs.

    Unfinished, unreadable, and pre-settlement records are named. A service
    failure is not a review-quality decision; no observed records are fabricated.
    """
    all_reviews = list(s.scalars(select(PrReview)))
    reviews = {row.pipeline_run_id: row for row in all_reviews if row.pipeline_run_id is not None}
    reviews_by_head: dict[tuple[str, int, str], list[PrReview]] = defaultdict(list)
    reviews_by_id: dict[tuple[str, int, int], list[PrReview]] = defaultdict(list)
    for row in all_reviews:
        reviews_by_head[(row.repo, row.number, row.head_sha)].append(row)
        if row.github_review_id is not None:
            reviews_by_id[(row.repo, row.number, row.github_review_id)].append(row)
        if row.status == "replaced" and row.detail.startswith("replaced; head "):
            # A forced same-head retry renames the old row to satisfy the durable uniqueness key. Its original
            # head remains in detail; findings still carry that commit, so both historical attempts are candidates.
            original = row.detail.removeprefix("replaced; head ")
            if len(original) == 40:
                reviews_by_head[(row.repo, row.number, original)].append(row)
    datapoints = {row.pr_review_id: row for row in s.scalars(select(RdReviewRun))}
    identity = {(p.id): (p.repo, p.number) for p in s.scalars(select(RdPr))}
    findings: dict[int, list[RdItem]] = defaultdict(list)
    unknown_findings: dict[int, set[int]] = defaultdict(set)
    for item in s.scalars(select(RdItem).where(RdItem.reviewer == "strata-agent", RdItem.cls == "finding")):
        key = identity.get(item.pr_id)
        if key is None:
            continue
        candidates = reviews_by_head.get((*key, item.commit_sha), [])
        if item.github_review_id is not None:
            # The GitHub review id is stronger than the mutable PrReview.head_sha: replaced same-head rows keep
            # their review id even after their uniqueness-key head has been renamed.
            matched = reviews_by_id.get((*key, item.github_review_id), [])
        else:
            # Old rows have no review id. One historical pipeline is identifiable; two profiles on one
            # head are not. A replaced row can have both its renamed head and its original-head alias.
            matched = candidates if len({candidate.pipeline_run_id for candidate in candidates}) == 1 else []
        if len(matched) == 1:
            findings[matched[0].id].append(item)
        else:
            for candidate_id in {candidate.id for candidate in candidates}:
                unknown_findings[candidate_id].add(item.id)

    these: dict[str, list[tuple[SampledAttempt, PrReview, RdReviewRun, list[AgentRun]]]] = defaultdict(list)
    counters: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    service: dict[tuple[str, str, str], ServiceFailureIncompatibility] = {}
    pipeline_ids = [attempt.pipeline_run_id for attempt in attempts]
    pipelines = {row.id: row for row in s.scalars(select(PipelineRun).where(PipelineRun.id.in_(pipeline_ids)))}
    agents: dict[int, list[AgentRun]] = defaultdict(list)
    if pipeline_ids:
        for agent in s.scalars(select(AgentRun).where(AgentRun.pipeline_run_id.in_(pipeline_ids))):
            agents[cast(int, agent.pipeline_run_id)].append(agent)
    for attempt in attempts:
        profile = attempt.profile
        counts = counters[profile]
        pipeline = pipelines.get(attempt.pipeline_run_id)
        row = reviews.get(attempt.pipeline_run_id)
        rd = datapoints.get(row.id) if row is not None else None
        runs = agents[attempt.pipeline_run_id]
        state = evidence_status(rd)
        # A terminal record without a model call has unknown provider evidence, not a healthy empty call.
        # Only the service observation downgrades; the review's own judged findings still count.
        service_state = "incomplete" if state == "complete" and not runs else state
        if pipeline is None:
            counts["unresolved"] += 1
        else:
            window = (row.created if row is not None else pipeline.created).date().isoformat()
            # Every service observation is keyed by the model that actually served that AgentRun.
            # An unavailable request is unknown, not silently assigned to its configured fallback.
            service_models = {_served_models([run]) for run in runs} or {"unknown"}
            for model in sorted(service_models):
                selected = [run for run in runs if _served_models([run]) == model]
                kinds = [error_kind(run.outcome_json) for run in selected if run.status == "failed"]
                key = (profile, model, window)
                current = service.get(key)
                if current is None:
                    current = ServiceFailureIncompatibility(
                        profile=profile,
                        resolved_model=model,
                        window=window,
                        status=service_state,
                        quota=0,
                        outage=0,
                        configuration_version=provenance(pipeline)[0],
                        choice_namespace=provenance(pipeline)[1],
                    )
                    service[key] = current
                else:
                    if service_state == "legacy_incomplete":
                        current.status = service_state
                    elif current.status != "legacy_incomplete":
                        current.status = "complete" if current.status == service_state == "complete" else "incomplete"
                current.quota += kinds.count("quota")
                current.outage += kinds.count("outage")
                current.attempts += 1
                current.evidence_observed += (
                    service_state == "complete"
                    and bool(selected)
                    and all(run.outcome_json is not None for run in selected)
                )
        if pipeline is None or row is None:
            if pipeline is not None and row is None:
                # A pipeline without its durable PR identity is an unresolved sampled attempt,
                # not a service-only observation that silently disappears from the denominator.
                counts["unresolved"] += 1
            continue
        if state == "legacy_incomplete":
            counts["legacy"] += 1
            continue
        if state != "complete" or rd is None:
            counts["unresolved"] += 1
            continue
        raw_frozen = configuration(pipeline.input_json).get("review_config")
        frozen = (
            cast(dict[str, Any], raw_frozen)
            if isinstance(raw_frozen, dict)
            else configuration(raw_frozen)
            if isinstance(raw_frozen, str)
            else {}
        )
        comparable = int(frozen.get("passes") or 1) == 1 and not frozen.get("review_budget_exemption")
        if not comparable:
            # This exclusion is not based on a quality result or on a service exception.
            counts["excluded_unweighted"] += 1
            for key, current in service.items():
                if key[0] == profile:
                    current.excluded = True
            continue
        these[profile].append((attempt, row, rd, runs))

    result: dict[str, EvaluationOutcome] = {}
    for profile in sorted({attempt.profile for attempt in attempts} | {"normal", "extended"}):
        these_attempts = [attempt for attempt in attempts if attempt.profile == profile]
        rows = these[profile]
        counts = counters[profile]
        items = [item for _, row, _, _ in rows for item in findings[row.id]]
        judged = [item for item in items if item.valid in ("yes", "no")]
        item_weights = [(attempt.weight, item) for attempt, row, _, _ in rows for item in findings[row.id]]
        valid_item_weights = [(weight, item) for weight, item in item_weights if item.valid in ("yes", "no")]
        # One PR draw supplies all of its findings, so the effective sample counts each attempt once, however
        # many findings it produced; the means weight every finding by its PR's inverse inclusion probability.
        followed_total_effective = _attempt_effective_sample(
            [
                attempt.weight
                for attempt, row, _, _ in rows
                if any(acted_on(item) is not None for item in findings[row.id])
            ]
        )
        judged_total_effective = _attempt_effective_sample(
            [
                attempt.weight
                for attempt, row, _, _ in rows
                if any(item.valid in ("yes", "no") for item in findings[row.id])
            ]
        )
        followed = [(weight, acted) for weight, item in item_weights if (acted := acted_on(item)) is not None]
        acted_mean = _weighted_share(followed)
        valid_mean = _weighted_share([(weight, item.valid == "yes") for weight, item in valid_item_weights])
        observed_provenance = [
            provenance(pipeline) for attempt in these_attempts if (pipeline := pipelines.get(attempt.pipeline_run_id))
        ]
        windows = {row.created.date().isoformat() for _attempt, row, _, _ in rows}
        complete = [
            (attempt, rd)
            for attempt, _, rd, _ in rows
            if rd.seconds is not None and configuration(rd.config_json).get("usage_complete") is True
        ]
        weights = sum(attempt.weight for attempt, _ in complete)
        cost_mean = (
            sum(attempt.weight * float(rd.list_cost_usd) for attempt, rd in complete) / weights
            if len(complete) == len(rows) and weights > 0
            else None
        )
        # This metric has one estimand. A latency-incomplete attempt is missing for the fixed
        # slice's cost estimate; it cannot retain a positive effective-cost sample by itself.
        cost_effective = (
            weights**2 / sum(attempt.weight**2 for attempt, _ in complete) if cost_mean is not None else None
        )
        versions = {version for version, _ in observed_provenance}
        namespaces = {namespace for _, namespace in observed_provenance}
        result[profile] = EvaluationOutcome(
            profile=profile,
            model=",".join(sorted({_served_models(runs) for _, _, _, runs in rows})) or "unknown",
            execution_time_window=f"{min(windows)}..{max(windows)}" if windows else "unknown",
            configuration_version=versions.pop() if len(versions) == 1 else None,
            choice_namespace=namespaces.pop() if len(namespaces) == 1 else None,
            sampled_pull_requests=len({(row.repo, row.number) for _, row, _, _ in rows}),
            run_count=len(rows),
            reliability=QualityMetric(
                name="acted_on_findings",
                effective_sample=followed_total_effective,
                numerator=sum(acted for _, acted in followed),
                denominator=len(followed),
                mean=acted_mean,
            ),
            finding_precision=QualityMetric(
                name="judged_valid_findings",
                effective_sample=judged_total_effective,
                numerator=sum(item.valid == "yes" for item in judged),
                denominator=len(judged),
                mean=valid_mean,
            ),
            cost_effectiveness=QualityMetric(
                name="weighted_list_cost_per_comparable_pr_usd",
                effective_sample=cost_effective,
                numerator=len(complete),
                denominator=len(rows),
                mean=cost_mean,
            ),
            finding_attribution_unknown=sum(len(unknown_findings[row.id]) for _, row, _, _ in rows),
            excluded_attempts=counts["excluded_unweighted"] + counts["unresolved"] + counts["legacy"],
            excluded_unweighted_attempts=counts["excluded_unweighted"],
            legacy_incomplete_attempts=counts["legacy"],
            unresolved_attempts=counts["unresolved"],
            service_failure_incompatibilities=[row for key, row in sorted(service.items()) if key[0] == profile],
            notes=[
                "One first-model, first-pass ordinary-budget slice; no gold-ratio extrapolation or ICE.",
                "Reliability is findings whose code changed between the reviewed and the merged commit, of those on merged pull requests; a resolved thread does not count. Precision is judged valid findings. Absence of judgments is not zero quality.",
                "Finding links use GitHub review ids; ambiguous legacy links are counted as unknown, not copied between profiles.",
                "Finding weights use each finding's PR draw; their effective samples are independent of cost and service denominators.",
                "Assignment/config provenance is persisted; no source implementation release was recorded, so it stays unknown.",
            ],
        )
    return result
