"""Batch Stage 2 triage runner for Flashtap DB-backed `RoundTemplate` revisions (`review-and-trial.md` §2, §4, §7).

Fetches templates from `GET /api/v1/templates`, orders them strictly already-`live` unreviewed first and then easiest
band first (`B0 -> B7`), runs programmatic publish-mode verification + `review-shots.mjs` DOM checks + blind
`round-review` + `sanity` (and an optional 2nd distinct model family when pass 1 is spotless), persists structured
triage verdicts keyed by `(template_id, version, content_hash)`, and exposes a one-click / CLI refinement handoff into
a queued `round_template` authoring run pre-loaded from Flashtap's DB API.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import tempfile
import threading
import urllib.parse
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import db, settings, store, worker
from strataagent.authoring import runner as authoring_runner
from strataagent.authoring.kinds import round_template as rt
from strataagent.models import RoundTriageVerdict
from strataagent.roundreview import harness as rr

TriageBucket = Literal["perfect_review", "clean_with_notes", "template_curable", "upstream_content", "code_bug"]

SANITY_FLAGS = ("wording_clear", "nothing_given_away", "feedback_teaches", "safe_and_true")
_BAND_RE = re.compile(r"^B([0-7])$", re.IGNORECASE)

CODE_BUG_VERIFY_CODES = frozenset(
    {
        "SWEEP_CRASH",
        "SWEEP_NONDETERMINISTIC",
        "SWEEP_CHECK_FAILED",
        "SWEEP_ROUND_INVALID",
        "GENERATOR_UNKNOWN",
    }
)
UPSTREAM_VERIFY_CODES = frozenset(
    {
        "REF_UNKNOWN_PICTURE",
        "REF_MISSING_REGIONS",
        "REF_UNKNOWN_SKILL",
        "REF_UNKNOWN_INPUT",
        "REF_UNKNOWN_SCALE",
        "ASSETS_CLIP_MISSING",
        "OVERLAY_UNKNOWN_PICTURE",
        "OVERLAY_MISSING_REGION",
        "OVERLAY_UNKNOWN_SKILL",
        "OVERLAY_UNCHECKED_SOURCE",
        "OVERLAY_CLIP_MISSING",
    }
)
CODE_BUG_RENDER_CODES = frozenset(
    {
        "CONSOLE_ERROR",
        "PAGE_ERROR",
        "ROUND_LOAD_FAILED",
        "MISSING_ROOT",
        "IMAGE_LOAD_FAILED",
        "UNCLICKABLE_HOTSPOT",
        "RENDER_CHECKS_INVALID",
    }
)

_FAMILY_PREFIXES: tuple[tuple[str, str], ...] = (
    ("claude", "anthropic"),
    ("gemini", "google"),
    ("gemma", "google"),
    ("glm", "zhipu"),
    ("gpt", "openai"),
    ("o1", "openai"),
    ("o3", "openai"),
    ("o4", "openai"),
    ("muse", "meta"),
    ("llama", "meta"),
    ("nemotron", "nvidia"),
    ("deepseek", "deepseek"),
    ("qwen", "qwen"),
    ("mistral", "mistral"),
    ("mixtral", "mistral"),
)


class TriageVerdictOut(ApiModel):
    """Persisted Stage 2 triage verdict for one `(template_id, version, content_hash)`."""

    id: int
    template_id: str
    version: int
    content_hash: str
    band: str
    template_status: str
    verdict: TriageBucket
    perfect_review: bool
    verify_errors: int
    verify_warnings: int
    render_defects: int
    review_findings: int
    sanity_ok: bool
    sanity_problems: int
    model_families: list[str]
    findings: list[dict[str, Any]]
    detail: dict[str, Any]
    review_run_ids: list[int]
    cost_usd: float
    refinement_run_id: int | None
    created: str
    updated: str


class TriageBatchIn(ApiModel):
    """Parameters for running a batch Stage 2 triage sweep against Flashtap."""

    flashtap_url: str | None = None
    status: str | None = None
    band: str | None = None
    only_unreviewed: bool = False
    limit: int | None = Field(default=None, ge=1, le=500)
    concurrency: int = Field(default=1, ge=1, le=8)
    max_cost_usd: float | None = Field(default=None, ge=0.0)
    max_item_cost_usd: float = Field(default=2.0, gt=0.0)
    model: str | None = None
    second_model: str | None = None
    solver_model: str | None = None
    sanity_model: str | None = None
    audio: bool = False
    verify_seeds: int = Field(default=1000, ge=1, le=5000)
    max_turns: int = Field(default=80, ge=1, le=200)


class TriageBatchOut(ApiModel):
    """Result summary of one batch triage sweep."""

    total_candidates: int
    processed: int
    skipped: int
    spent_usd: float
    stopped_reason: str
    verdicts: list[TriageVerdictOut]
    errors: list[dict[str, str]] = Field(default_factory=lambda: [])


class RefineRequestIn(ApiModel):
    """Parameters for queuing a `round_template` refinement run from a triage verdict."""

    flashtap_url: str | None = None
    model: str | None = None
    review_model: str | None = None
    sanity_model: str | None = None
    max_turns: int = Field(default=24, ge=1, le=100)
    max_cost_usd: float = Field(default=1.0, gt=0.0)
    execute: bool = False


class RefinementQueuedOut(ApiModel):
    """The queued (or executed) `round_template` refinement run."""

    verdict_id: int | None
    template_id: str
    starting_version: int | None
    starting_content_hash: str
    run_id: int
    status: str
    request: str


def _canonical_origin(url: str) -> tuple[str, str]:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment:
        raise ValueError(f"Flashtap URL must be an http(s) origin/base URL without query or fragment, not {url!r}.")
    return parts.scheme.lower(), parts.netloc.lower()


def resolve_flashtap_url(raw: str | None = None, *, enforce_configured: bool = False) -> str:
    """Resolve Flashtap's base URL, enforcing the configured origin on HTTP routes so callers cannot target arbitrary hosts."""
    configured = (os.environ.get("FLASHTAP_URL") or "").strip().rstrip("/")
    candidate = (raw or configured).strip().rstrip("/")
    if not candidate:
        if enforce_configured:
            raise ValueError("Server FLASHTAP_URL is not configured; HTTP routes cannot target arbitrary URLs.")
        raise ValueError("Flashtap URL is required: pass --flashtap-url or set FLASHTAP_URL.")
    cand_origin = _canonical_origin(candidate)
    if enforce_configured:
        if not configured:
            raise ValueError("Server FLASHTAP_URL is not configured; HTTP routes cannot target arbitrary URLs.")
        if cand_origin != _canonical_origin(configured):
            raise ValueError(f"Flashtap URL {candidate!r} does not match the configured FLASHTAP_URL origin.")
    return candidate


def _base_model_id(model_id: str) -> str:
    primary = model_id.strip().split(">", 1)[0].strip()
    if ":" in primary:
        primary = primary.split(":", 1)[1].strip()
    return primary.lower()


def model_family(model_id: str) -> str:
    """Normalize a strata-models id (with optional group prefix / `>fallback`) into its model family (empty when unknown)."""
    lower = _base_model_id(model_id)
    if not lower or lower == "unknown":
        return ""
    for prefix, family in _FAMILY_PREFIXES:
        if lower == prefix or lower.startswith(f"{prefix}-") or lower.startswith(f"{prefix}."):
            return family
    return lower.split("-", 1)[0] if "-" in lower else lower


def normalize_band(raw: Any) -> str:
    """Normalize a pathway band token (`b0`..`b7`, `B0`..`B7`) or return `""`."""
    if not raw:
        return ""
    text = str(raw).strip().upper()
    return text if _BAND_RE.match(text) else ""


def _band_rank(band: str) -> int:
    m = _BAND_RE.match(band)
    return int(m.group(1)) if m else 99


def extract_band(detail: Mapping[str, Any], ver: Mapping[str, Any] | None = None) -> str:
    """Extract pathway band from a Flashtap template detail or its selected version spec."""
    direct = normalize_band(detail.get("band"))
    if direct:
        return direct
    ver_obj = ver if ver is not None else _selected_version_obj(detail)
    raw_spec = ver_obj.get("spec")
    spec: Mapping[str, Any] = cast(Mapping[str, Any], raw_spec) if isinstance(raw_spec, Mapping) else {}
    scheduling = cast(Mapping[str, Any], spec.get("scheduling") or {})
    extensions = cast(Mapping[str, Any], spec.get("extensions") or {})
    for candidate in (scheduling.get("band_override"), extensions.get("band"), spec.get("band")):
        norm = normalize_band(candidate)
        if norm:
            return norm
    return ""


def _selected_version_obj(detail: Mapping[str, Any]) -> Mapping[str, Any]:
    live_obj = detail.get("live")
    if isinstance(live_obj, Mapping):
        return cast(Mapping[str, Any], live_obj)
    latest_obj = detail.get("latest")
    if isinstance(latest_obj, Mapping):
        return cast(Mapping[str, Any], latest_obj)
    return {}


def is_unreviewed(detail: Mapping[str, Any], ver: Mapping[str, Any] | None = None) -> bool:
    """Return True when the revision lacks completed blind review provenance (`unreviewed_legacy` or verify-only)."""
    ver_obj = ver if ver is not None else _selected_version_obj(detail)
    summary = ver_obj.get("review_summary")
    if not isinstance(summary, Mapping):
        return True
    sm = cast(Mapping[str, Any], summary)
    if sm.get("review_provenance") == "unreviewed_legacy":
        return True
    if sm.get("perfect_review") is True or sm.get("triage_bucket"):
        return False
    return "review_findings" not in sm and "round_review" not in sm and "review" not in sm


def sort_templates(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Order strictly: already-`live` unreviewed first, then easiest band (`B0 -> B7`), unreviewed before reviewed."""
    ranked: list[tuple[tuple[int, int, int, str], dict[str, Any]]] = []
    for raw in items:
        item = dict(raw)
        ver = _selected_version_obj(item)
        status = str(item.get("status") or "")
        unrev = is_unreviewed(item, ver)
        band = extract_band(item, ver)
        tid = str(item.get("id") or "")
        live_unrev_first = 0 if (status == "live" and unrev) else 1
        key = (live_unrev_first, _band_rank(band), 0 if unrev else 1, tid)
        ranked.append((key, item))
    ranked.sort(key=lambda pair: pair[0])
    return [item for _, item in ranked]


def _verify_counts(report: Mapping[str, Any]) -> tuple[int, int, list[dict[str, Any]]]:
    issues = [
        dict(cast(Mapping[str, Any], item))
        for item in cast(list[Any], report.get("issues") or [])
        if isinstance(item, Mapping)
    ]
    errors = sum(1 for i in issues if str(i.get("severity") or "error") == "error")
    warnings = sum(1 for i in issues if str(i.get("severity") or "") == "warning")
    if report.get("ok") is not True and errors == 0:
        errors = 1
    return errors, warnings, issues


def _sanity_status(sanity_result: Mapping[str, Any] | None) -> tuple[bool, int, list[str]]:
    if not isinstance(sanity_result, Mapping):
        return False, 0, []
    all_true = all(sanity_result.get(k) is True for k in SANITY_FLAGS)
    problems = [str(p).strip() for p in cast(list[Any], sanity_result.get("problems") or []) if str(p).strip()]
    return all_true, len(problems), problems


def is_spotless_pass1(
    *,
    verify_errors: int,
    verify_warnings: int,
    render_defects: int,
    pass1_completed: bool,
    pass1_findings: Sequence[Mapping[str, Any]],
    sanity_all_true: bool,
    sanity_problems: int,
) -> bool:
    """Whether pass 1 cleared every zero-defect bar required before calling a 2nd distinct model family."""
    return (
        verify_errors == 0
        and verify_warnings == 0
        and render_defects == 0
        and pass1_completed
        and all(f.get("severity") == "nit" for f in pass1_findings)
        and sanity_all_true
        and sanity_problems == 0
    )


def classify_verdict(
    *,
    verify_report: Mapping[str, Any],
    render_issues: Sequence[Mapping[str, Any]],
    pass1_completed: bool,
    pass1_findings: Sequence[Mapping[str, Any]],
    pass2_completed: bool = False,
    pass2_findings: Sequence[Mapping[str, Any]] | None = None,
    sanity_result: Mapping[str, Any] | None,
    model_families: Sequence[str],
) -> tuple[TriageBucket, bool]:
    """Classify a Stage 2 triage run into its persisted verdict bucket and `perfect_review` boolean."""
    verify_errors, verify_warnings, v_issues = _verify_counts(verify_report)
    render_defects = len(render_issues)
    sanity_all_true, sanity_prob_count, _ = _sanity_status(sanity_result)
    all_findings = [*pass1_findings, *(pass2_findings or ())]
    distinct_families = {f for f in model_families if f}

    if is_spotless_pass1(
        verify_errors=verify_errors,
        verify_warnings=verify_warnings,
        render_defects=render_defects,
        pass1_completed=pass1_completed,
        pass1_findings=pass1_findings,
        sanity_all_true=sanity_all_true,
        sanity_problems=sanity_prob_count,
    ):
        if pass2_findings is None:
            return "clean_with_notes", False
        if pass2_completed and all(f.get("severity") == "nit" for f in pass2_findings) and len(distinct_families) >= 2:
            return "perfect_review", True
        # Otherwise pass 2 ran and failed, found issues, or lacked two distinct served families: fall through.

    # Precedence: code_bug > upstream_content > template_curable > clean_with_notes.
    for issue in v_issues:
        if str(issue.get("severity") or "error") == "error" and str(issue.get("code") or "") in CODE_BUG_VERIFY_CODES:
            return "code_bug", False
    for ri in render_issues:
        if str(ri.get("code") or "") in CODE_BUG_RENDER_CODES:
            return "code_bug", False

    for issue in v_issues:
        if str(issue.get("code") or "") in UPSTREAM_VERIFY_CODES:
            return "upstream_content", False
    for f in all_findings:
        if f.get("category") == "words" or f.get("word_change"):
            return "upstream_content", False

    blocking_render = any(str(ri.get("severity") or "error") in rt.BLOCKING_RENDER_SEVERITIES for ri in render_issues)
    blocking_finding = any(f.get("severity") in ("blocker", "major") for f in all_findings)
    if (
        verify_errors > 0
        or blocking_render
        or not pass1_completed
        or (pass2_findings is not None and not pass2_completed)
        or blocking_finding
        or not sanity_all_true
    ):
        return "template_curable", False

    return "clean_with_notes", False


def _to_out(row: RoundTriageVerdict) -> TriageVerdictOut:
    return TriageVerdictOut(
        id=row.id,
        template_id=row.template_id,
        version=row.version,
        content_hash=row.content_hash,
        band=row.band,
        template_status=row.template_status,
        verdict=cast(TriageBucket, row.verdict),
        perfect_review=row.perfect_review,
        verify_errors=row.verify_errors,
        verify_warnings=row.verify_warnings,
        render_defects=row.render_defects,
        review_findings=row.review_findings,
        sanity_ok=row.sanity_ok,
        sanity_problems=row.sanity_problems,
        model_families=cast(list[str], json.loads(row.model_families_json or "[]")),
        findings=cast(list[dict[str, Any]], json.loads(row.findings_json or "[]")),
        detail=cast(dict[str, Any], json.loads(row.detail_json or "{}")),
        review_run_ids=cast(list[int], json.loads(row.review_run_ids_json or "[]")),
        cost_usd=row.cost_usd,
        refinement_run_id=row.refinement_run_id,
        created=row.created.isoformat(),
        updated=row.updated.isoformat(),
    )


def upsert_verdict(
    s: Session,
    *,
    template_id: str,
    version: int,
    content_hash: str,
    band: str,
    template_status: str,
    verdict: TriageBucket,
    perfect_review: bool,
    verify_errors: int,
    verify_warnings: int,
    render_defects: int,
    review_findings: int,
    sanity_ok: bool,
    sanity_problems: int,
    model_families: Sequence[str],
    findings: Sequence[Mapping[str, Any]],
    detail: Mapping[str, Any],
    review_run_ids: Sequence[int],
    cost_usd: float,
) -> TriageVerdictOut:
    """Persist or update the triage verdict for `(template_id, version, content_hash)`."""
    now = datetime.datetime.now(datetime.UTC)
    existing = s.scalars(
        select(RoundTriageVerdict).where(
            RoundTriageVerdict.template_id == template_id,
            RoundTriageVerdict.version == version,
            RoundTriageVerdict.content_hash == content_hash,
        )
    ).first()
    findings_json = json.dumps([dict(f) for f in findings], ensure_ascii=False)
    detail_json = json.dumps(dict(detail), ensure_ascii=False)
    new_url = str(detail.get("flashtap_url") or "")

    def _apply(target: RoundTriageVerdict) -> None:
        old_detail = cast(dict[str, Any], json.loads(target.detail_json or "{}"))
        old_url = str(old_detail.get("flashtap_url") or "")
        if old_url != new_url or target.findings_json != findings_json:
            target.refinement_run_id = None
        target.band = band
        target.template_status = template_status
        target.verdict = verdict
        target.perfect_review = perfect_review
        target.verify_errors = verify_errors
        target.verify_warnings = verify_warnings
        target.render_defects = render_defects
        target.review_findings = review_findings
        target.sanity_ok = sanity_ok
        target.sanity_problems = sanity_problems
        target.model_families_json = json.dumps(list(model_families))
        target.findings_json = findings_json
        target.detail_json = detail_json
        target.review_run_ids_json = json.dumps(list(review_run_ids))
        target.cost_usd = cost_usd
        target.updated = now

    if existing is None:
        row = RoundTriageVerdict(
            template_id=template_id,
            version=version,
            content_hash=content_hash,
            band=band,
            template_status=template_status,
            verdict=verdict,
            perfect_review=perfect_review,
            verify_errors=verify_errors,
            verify_warnings=verify_warnings,
            render_defects=render_defects,
            review_findings=review_findings,
            sanity_ok=sanity_ok,
            sanity_problems=sanity_problems,
            model_families_json=json.dumps(list(model_families)),
            findings_json=findings_json,
            detail_json=detail_json,
            review_run_ids_json=json.dumps(list(review_run_ids)),
            cost_usd=cost_usd,
            created=now,
            updated=now,
        )
        s.add(row)
        try:
            s.commit()
        except IntegrityError:
            s.rollback()
            raced = s.scalars(
                select(RoundTriageVerdict).where(
                    RoundTriageVerdict.template_id == template_id,
                    RoundTriageVerdict.version == version,
                    RoundTriageVerdict.content_hash == content_hash,
                )
            ).one()
            _apply(raced)
            s.commit()
            row = raced
    else:
        _apply(existing)
        s.commit()
        row = existing
    s.refresh(row)
    return _to_out(row)


def list_verdicts(
    s: Session,
    *,
    template_id: str | None = None,
    verdict: str | None = None,
    status: str | None = None,
    band: str | None = None,
) -> list[TriageVerdictOut]:
    """List persisted triage verdicts, optionally filtered by template, verdict bucket, status, or band."""
    stmt = select(RoundTriageVerdict)
    if template_id:
        stmt = stmt.where(RoundTriageVerdict.template_id == template_id)
    if verdict:
        stmt = stmt.where(RoundTriageVerdict.verdict == verdict)
    if status:
        stmt = stmt.where(RoundTriageVerdict.template_status == status)
    if band:
        norm_band = normalize_band(band)
        if not norm_band:
            raise ValueError(f"Invalid band filter {band!r}: expected B0..B7.")
        stmt = stmt.where(RoundTriageVerdict.band == norm_band)
    rows = list(s.scalars(stmt.order_by(RoundTriageVerdict.updated.desc(), RoundTriageVerdict.id.desc())))
    return [_to_out(r) for r in rows]


def get_verdict(s: Session, verdict_id: int) -> TriageVerdictOut:
    row = s.get(RoundTriageVerdict, verdict_id)
    if row is None:
        raise KeyError(f"There is no triage verdict {verdict_id}.")
    return _to_out(row)


def _fetch_templates(base_url: str, *, status: str | None = None) -> list[dict[str, Any]]:
    url = f"{base_url}/api/v1/templates"
    if status:
        url = f"{url}?status={status}"
    _, got = rt._http_json("GET", url)  # pyright: ignore[reportPrivateUsage]
    if not isinstance(got, list):
        raise RuntimeError(f"Flashtap returned a non-list payload for GET {url}.")
    items: list[dict[str, Any]] = []
    for raw in cast(list[Any], got):
        if not isinstance(raw, Mapping):
            continue
        summary = dict(cast(Mapping[str, Any], raw))
        tid = str(summary.get("id") or "").strip()
        if not tid:
            continue
        _, detail = rt._http_json("GET", f"{base_url}/api/v1/templates/{tid}")  # pyright: ignore[reportPrivateUsage]
        if isinstance(detail, Mapping):
            items.append(dict(cast(Mapping[str, Any], detail)))
        else:
            items.append(summary)
    return items


def _default_verify(base_url: str, template_id: str, version: int, seeds: int) -> dict[str, Any]:
    status, got = rt._http_json(  # pyright: ignore[reportPrivateUsage]
        "POST",
        f"{base_url}/api/v1/templates/{template_id}/versions/{version}/verify",
        {"mode": "publish", "seeds": seeds},
        accept_statuses=frozenset({400}),
    )
    if (
        not isinstance(got, Mapping)
        or not isinstance(cast(Mapping[str, Any], got).get("ok"), bool)
        or not isinstance(cast(Mapping[str, Any], got).get("issues"), list)
    ):
        detail = cast(Mapping[str, Any], got).get("detail") if isinstance(got, Mapping) else None
        msg = str(detail) if detail else f"HTTP {status}: malformed verification response"
        return {"ok": False, "issues": [{"code": "VERIFY_REQUEST_FAILED", "severity": "error", "message": msg}]}
    return dict(cast(Mapping[str, Any], got))


def _default_make_kit(
    template_id: str, version: int, spec: Mapping[str, Any], out: Path
) -> tuple[Path, list[dict[str, Any]]]:
    return rt.make_kit(
        {"template_id": template_id},
        dict(spec),
        out,
        shots=True,
        template_ref=f"{template_id}@{version}",
    )


def _default_review(
    s: Session,
    kit_dir: Path,
    *,
    model: str,
    solver_model: str,
    max_turns: int,
    max_cost_usd: float,
    audio: bool,
    notes: Sequence[str],
) -> rr.RoundReviewResult:
    return rr.run_round_review(
        s,
        kit_dir,
        model=model,
        solver_model=solver_model,
        max_turns=max_turns,
        max_cost_usd=max_cost_usd,
        audio=audio,
        extra_notes=notes,
    )


def _default_sanity(template_id: str, spec: Mapping[str, Any], model: str) -> dict[str, Any]:
    return rt.sanity({"template_id": template_id}, dict(spec), model, None)


VerifyFn = Callable[[str, str, int, int], dict[str, Any]]
KitFn = Callable[[str, int, Mapping[str, Any], Path], tuple[Path, list[dict[str, Any]]]]
ReviewFn = Callable[..., rr.RoundReviewResult]
SanityFn = Callable[[str, Mapping[str, Any], str], dict[str, Any]]


def _triage_one(
    s: Session,
    item: Mapping[str, Any],
    *,
    base_url: str,
    reviewer_model: str,
    second_model: str | None,
    solver_model: str,
    sanity_model: str,
    verify_seeds: int,
    max_turns: int,
    max_item_cost_usd: float,
    audio: bool,
    verify_fn: VerifyFn,
    kit_fn: KitFn,
    review_fn: ReviewFn,
    sanity_fn: SanityFn,
    cost_acc: dict[str, float] | None = None,
) -> TriageVerdictOut:
    tid = str(item["id"])
    status = str(item.get("status") or "draft")
    ver = _selected_version_obj(item)
    version = int(ver.get("version") or item.get("live_version") or item.get("latest_version") or 1)
    content_hash = str(ver.get("content_hash") or "")
    spec = dict(cast(Mapping[str, Any], ver.get("spec") or {}))
    band = extract_band(item, ver)

    verify_report = verify_fn(base_url, tid, version, verify_seeds)
    verify_errors, verify_warnings, v_issues = _verify_counts(verify_report)
    cost_usd = 0.0
    run_ids: list[int] = []
    families: list[str] = []
    pass2_completed = False
    pass2_findings: list[dict[str, Any]] | None = None
    pass2_summary = ""
    pass2_served = ""

    with tempfile.TemporaryDirectory(prefix=f"triage-{tid}-") as d:
        kit_dir, render_issues = kit_fn(tid, version, spec, Path(d))
        render_notes = [
            f"Render check [{ri.get('severity', 'error')}] {ri.get('code', 'RENDER_ISSUE')} on {ri.get('round', 'kind')}: {ri.get('message', '')}"
            for ri in render_issues
        ]
        res1 = review_fn(
            s,
            kit_dir,
            model=reviewer_model,
            solver_model=solver_model,
            max_turns=max_turns,
            max_cost_usd=max_item_cost_usd,
            audio=audio,
            notes=render_notes,
        )
        cost_usd += float(res1.run.cost_usd)
        if cost_acc is not None:
            cost_acc["total"] = cost_usd
        run_ids.append(res1.run.id)
        pass1_served = str(res1.run.resolved_model or "")
        fam1 = model_family(pass1_served)
        if fam1:
            families.append(fam1)
        pass1_completed = bool(res1.summary)
        pass1_findings = [f.model_dump() for f in res1.findings]

        sanity_res = sanity_fn(tid, spec, sanity_model)
        raw_sanity_cost = sanity_res.get("cost_usd")
        if isinstance(raw_sanity_cost, int | float) and not isinstance(raw_sanity_cost, bool):
            cost_usd += float(raw_sanity_cost)
            if cost_acc is not None:
                cost_acc["total"] = cost_usd
        sanity_all_true, sanity_prob_count, sanity_problem_list = _sanity_status(sanity_res)

        remaining_for_pass2 = max_item_cost_usd - cost_usd
        if (
            second_model
            and remaining_for_pass2 > 0
            and is_spotless_pass1(
                verify_errors=verify_errors,
                verify_warnings=verify_warnings,
                render_defects=len(render_issues),
                pass1_completed=pass1_completed,
                pass1_findings=pass1_findings,
                sanity_all_true=sanity_all_true,
                sanity_problems=sanity_prob_count,
            )
        ):
            res2 = review_fn(
                s,
                kit_dir,
                model=second_model,
                solver_model=solver_model,
                max_turns=max_turns,
                max_cost_usd=remaining_for_pass2,
                audio=audio,
                notes=render_notes,
            )
            cost_usd += float(res2.run.cost_usd)
            if cost_acc is not None:
                cost_acc["total"] = cost_usd
            run_ids.append(res2.run.id)
            pass2_completed = bool(res2.summary)
            pass2_findings = [f.model_dump() for f in res2.findings]
            pass2_summary = res2.summary
            pass2_served = str(res2.run.resolved_model or "")
            fam2 = model_family(pass2_served)
            if fam2:
                families.append(fam2)

    all_findings = [*pass1_findings, *(pass2_findings or ())]
    verdict, perfect = classify_verdict(
        verify_report=verify_report,
        render_issues=render_issues,
        pass1_completed=pass1_completed,
        pass1_findings=pass1_findings,
        pass2_completed=pass2_completed,
        pass2_findings=pass2_findings,
        sanity_result=sanity_res,
        model_families=families,
    )
    detail: dict[str, Any] = {
        "flashtap_url": base_url,
        "verify_ok": verify_report.get("ok") is True,
        "verify_issues": v_issues,
        "render_issues": list(render_issues),
        "pass1_summary": res1.summary,
        "pass1_model": reviewer_model,
        "pass1_resolved_model": pass1_served,
        "pass2_summary": pass2_summary,
        "pass2_model": second_model if pass2_findings is not None else None,
        "pass2_resolved_model": pass2_served if pass2_findings is not None else None,
        "sanity": dict(sanity_res),
        "sanity_problems": sanity_problem_list,
    }
    return upsert_verdict(
        s,
        template_id=tid,
        version=version,
        content_hash=content_hash,
        band=band,
        template_status=status,
        verdict=verdict,
        perfect_review=perfect,
        verify_errors=verify_errors,
        verify_warnings=verify_warnings,
        render_defects=len(render_issues),
        review_findings=len(all_findings),
        sanity_ok=sanity_all_true,
        sanity_problems=sanity_prob_count,
        model_families=list(dict.fromkeys(families)),
        findings=all_findings,
        detail=detail,
        review_run_ids=run_ids,
        cost_usd=cost_usd,
    )


def run_batch_triage(
    s: Session,
    req: TriageBatchIn,
    *,
    enforce_configured_url: bool = False,
    verify_fn: VerifyFn | None = None,
    kit_fn: KitFn | None = None,
    review_fn: ReviewFn | None = None,
    sanity_fn: SanityFn | None = None,
    session_factory: Callable[[], Any] | None = None,
) -> TriageBatchOut:
    """Run batch Stage 2 triage ordered live-unreviewed first, then `B0 -> B7`, respecting limit/concurrency/budget."""
    base_url = resolve_flashtap_url(req.flashtap_url, enforce_configured=enforce_configured_url)
    reviewer_model = req.model or settings.round_review_model()
    solver_model = req.solver_model or settings.round_review_solver_model()
    sanity_model = req.sanity_model or settings.round_spec_sanity_model()
    if _base_model_id(reviewer_model) == _base_model_id(solver_model):
        raise ValueError(f"--solver-model ({solver_model!r}) must be distinct from --model ({reviewer_model!r}).")
    if req.second_model:
        if model_family(req.second_model) == model_family(reviewer_model):
            raise ValueError(
                f"--second-model ({req.second_model!r}) must belong to a different model family than "
                f"{reviewer_model!r} (both resolve to {model_family(reviewer_model)!r})."
            )
        if _base_model_id(req.second_model) == _base_model_id(solver_model):
            raise ValueError(
                f"--second-model ({req.second_model!r}) must be distinct from --solver-model ({solver_model!r})."
            )

    candidates = _fetch_templates(base_url, status=req.status)
    band_filter = ""
    if req.band:
        band_filter = normalize_band(req.band)
        if not band_filter:
            raise ValueError(f"Invalid band filter {req.band!r}: expected B0..B7.")
    if band_filter:
        candidates = [c for c in candidates if extract_band(c) == band_filter]
    if req.only_unreviewed:
        candidates = [c for c in candidates if is_unreviewed(c)]
    ordered = sort_templates(candidates)
    total_candidates = len(ordered)
    if req.limit is not None:
        ordered = ordered[: req.limit]

    v_fn = verify_fn or _default_verify
    k_fn = kit_fn or _default_make_kit
    r_fn = review_fn or _default_review
    sn_fn = sanity_fn or _default_sanity

    verdicts: list[TriageVerdictOut] = []
    errors: list[dict[str, str]] = []
    spent = 0.0
    reserved = 0.0
    stopped_reason = ""
    skipped = 0
    lock = threading.Lock()

    def _reserve() -> float | None:
        nonlocal reserved, stopped_reason, skipped
        with lock:
            if req.max_cost_usd is None:
                reserved += req.max_item_cost_usd
                return req.max_item_cost_usd
            remaining = req.max_cost_usd - (spent + reserved)
            if remaining <= 0:
                stopped_reason = "budget_cap"
                skipped += 1
                return None
            alloc = min(req.max_item_cost_usd, remaining)
            reserved += alloc
            return alloc

    def _settle(alloc: float, actual: float) -> None:
        nonlocal reserved, spent
        with lock:
            reserved -= alloc
            spent += actual

    if req.concurrency <= 1:
        for item in ordered:
            alloc = _reserve()
            if alloc is None:
                continue
            cost_acc = {"total": 0.0}
            try:
                out = _triage_one(
                    s,
                    item,
                    base_url=base_url,
                    reviewer_model=reviewer_model,
                    second_model=req.second_model,
                    solver_model=solver_model,
                    sanity_model=sanity_model,
                    verify_seeds=req.verify_seeds,
                    max_turns=req.max_turns,
                    max_item_cost_usd=alloc,
                    audio=req.audio,
                    verify_fn=v_fn,
                    kit_fn=k_fn,
                    review_fn=r_fn,
                    sanity_fn=sn_fn,
                    cost_acc=cost_acc,
                )
            except Exception as exc:
                errors.append({"template_id": str(item.get("id") or ""), "error": str(exc)})
                continue
            finally:
                _settle(alloc, cost_acc["total"])
            verdicts.append(out)
    else:
        open_session = session_factory or db.session

        def _worker(item: Mapping[str, Any]) -> TriageVerdictOut | None:
            alloc = _reserve()
            if alloc is None:
                return None
            cost_acc = {"total": 0.0}
            try:
                with open_session() as ws:
                    return _triage_one(
                        ws,
                        item,
                        base_url=base_url,
                        reviewer_model=reviewer_model,
                        second_model=req.second_model,
                        solver_model=solver_model,
                        sanity_model=sanity_model,
                        verify_seeds=req.verify_seeds,
                        max_turns=req.max_turns,
                        max_item_cost_usd=alloc,
                        audio=req.audio,
                        verify_fn=v_fn,
                        kit_fn=k_fn,
                        review_fn=r_fn,
                        sanity_fn=sn_fn,
                        cost_acc=cost_acc,
                    )
            finally:
                _settle(alloc, cost_acc["total"])

        with ThreadPoolExecutor(max_workers=req.concurrency) as pool:
            futs = {pool.submit(_worker, item): str(item.get("id") or "") for item in ordered}
            for fut in as_completed(futs):
                try:
                    got = fut.result()
                except Exception as exc:
                    errors.append({"template_id": futs[fut], "error": str(exc)})
                    continue
                if got is not None:
                    verdicts.append(got)
        order_index = {str(item.get("id") or ""): i for i, item in enumerate(ordered)}
        verdicts.sort(key=lambda v: order_index.get(v.template_id, 0))

    return TriageBatchOut(
        total_candidates=total_candidates,
        processed=len(verdicts),
        skipped=skipped,
        spent_usd=round(spent, 6),
        stopped_reason=stopped_reason,
        verdicts=verdicts,
        errors=errors,
    )


def format_refinement_request(
    *,
    template_id: str,
    findings: Sequence[Mapping[str, Any]] = (),
    verify_issues: Sequence[Mapping[str, Any]] = (),
    render_issues: Sequence[Mapping[str, Any]] = (),
    sanity_problems: Sequence[str] = (),
) -> str:
    """Turn Stage 2 triage findings into a concise refinement instruction for `round_template`."""
    lines = [f"Refine template `{template_id}` to clear every Stage 2 triage finding below:"]
    for issue in verify_issues:
        if str(issue.get("severity") or "error") in ("error", "warning"):
            where, msg = rt.format_issue(issue)
            lines.append(f"- [verify {where}] {msg}")
    for ri in render_issues:
        lines.append(
            f"- [render {ri.get('severity', 'error')}] {ri.get('code', 'RENDER_ISSUE')} on {ri.get('round', 'kind')}: "
            f"{ri.get('message', '')}"
        )
    for f in findings:
        sug = f" Suggestion: {f['suggestion']}" if f.get("suggestion") else ""
        lines.append(
            f"- [{f.get('severity', 'minor')}/{f.get('category', 'other')}] ({f.get('round', 'kind')}) "
            f"{f.get('title', '')}: {f.get('body', '')}{sug}"
        )
    for prob in sanity_problems:
        lines.append(f"- [sanity] {prob}")
    if len(lines) == 1:
        lines.append("- Review and tighten the wording, distractors, and step progression to reach zero findings.")
    return "\n".join(lines)


def queue_refinement(
    s: Session,
    *,
    verdict_id: int | None = None,
    template_id: str | None = None,
    version: int | str | None = None,
    flashtap_url: str | None = None,
    enforce_configured_url: bool = False,
    model: str | None = None,
    review_model: str | None = None,
    sanity_model: str | None = None,
    max_turns: int = 24,
    max_cost_usd: float = 1.0,
    execute: bool = False,
) -> RefinementQueuedOut:
    """Queue (and optionally execute) a `round_template` run pre-loaded from Flashtap's DB API + Stage 2 findings."""
    verdict_row: RoundTriageVerdict | None = None
    findings: list[dict[str, Any]] = []
    verify_issues: list[dict[str, Any]] = []
    render_issues: list[dict[str, Any]] = []
    sanity_problems: list[str] = []
    stored_url: str | None = None

    if verdict_id is not None:
        verdict_row = s.get(RoundTriageVerdict, verdict_id)
        if verdict_row is None:
            raise KeyError(f"There is no triage verdict {verdict_id}.")
        if version is not None:
            parsed_ver = rt.parse_revision_selector(version)
            if parsed_ver != verdict_row.version:
                raise ValueError(
                    f"Cannot override version ({version!r}) when refining verdict #{verdict_row.id} "
                    f"(recorded for {verdict_row.template_id}@{verdict_row.version}). "
                    "Target the template id directly to retarget."
                )
        template_id = verdict_row.template_id
        version = verdict_row.version
        findings = cast(list[dict[str, Any]], json.loads(verdict_row.findings_json or "[]"))
        detail = cast(dict[str, Any], json.loads(verdict_row.detail_json or "{}"))
        verify_issues = cast(list[dict[str, Any]], detail.get("verify_issues") or [])
        render_issues = cast(list[dict[str, Any]], detail.get("render_issues") or [])
        sanity_problems = cast(list[str], detail.get("sanity_problems") or [])
        raw_url = detail.get("flashtap_url")
        stored_url = str(raw_url) if raw_url else None
        if flashtap_url and stored_url and _canonical_origin(flashtap_url) != _canonical_origin(stored_url):
            raise ValueError(
                f"Cannot override Flashtap origin ({flashtap_url!r}) when refining verdict #{verdict_row.id} "
                f"(recorded from {stored_url!r})."
            )

    if not template_id:
        raise ValueError("Specify a triage verdict id or a template id to refine.")
    base_url = resolve_flashtap_url(flashtap_url or stored_url, enforce_configured=enforce_configured_url)
    fetched = rt.fetch_template_revision(base_url, template_id, selector=version)
    if fetched is None:
        raise RuntimeError(f"Flashtap returned no revision for template {template_id!r}.")
    spec, provenance = fetched

    request = format_refinement_request(
        template_id=template_id,
        findings=findings,
        verify_issues=verify_issues,
        render_issues=render_issues,
        sanity_problems=sanity_problems,
    )
    brief: dict[str, Any] = {
        "template_id": template_id,
        "request": request,
        "base_template": spec,
        "starting_revision": provenance,
        "triage_findings": findings,
        "_flashtap_url": base_url,
    }
    if verdict_row is not None:
        brief["triage_verdict_id"] = verdict_row.id

    defaults = rt.default_models()
    models = {
        "author": model or defaults["author"],
        "review": review_model or defaults["review"],
        "sanity": sanity_model or defaults["sanity"],
    }
    run, _sess = authoring_runner.queue_authoring(
        s,
        rt.ROUND_TEMPLATE,
        brief,
        models=models,
        max_turns=max_turns,
        max_cost_usd=max_cost_usd,
    )
    if verdict_row is not None:
        try:
            verdict_row.refinement_run_id = run.id
            verdict_row.updated = datetime.datetime.now(datetime.UTC)
            s.commit()
        except Exception:
            s.rollback()
            # Prevent an unlinked queued job from incurring spend after a failed verdict acknowledgment.
            orphan = s.get(type(run), run.id)
            if orphan is not None and orphan.status == "queued":
                orphan.status = "failed"
                s.commit()
            raise
    summary = worker.step_one(s, run.id) if execute else store.get_run(s, run.id)
    ver_num = provenance.get("version")
    return RefinementQueuedOut(
        verdict_id=verdict_row.id if verdict_row is not None else None,
        template_id=template_id,
        starting_version=int(ver_num) if isinstance(ver_num, int) else None,
        starting_content_hash=str(provenance.get("content_hash") or ""),
        run_id=summary.id,
        status=summary.status,
        request=request,
    )
