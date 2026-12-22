"""Idempotent overlay draft submission shared by the `story` and `lesson` authoring kinds.

When `FLASHTAP_URL` (or `brief["flashtap_url"]` / `brief["_flashtap_url"]`) is configured, passing drafts are posted to
`POST /api/v1/overlays/{id}/versions` mirroring `round_template.record_result`, without importing Flashtap or forcing
an overlay-schema package bump in `strata-agent`.
"""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, cast

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from strataagent import artifacts
from strataagent.authoring.kinds import round_template as rt
from strataagent.models import AgentRun, Artifact, AuthoringChoice, AuthoringRun

OverlayKind = Literal["story", "spoken_lesson"]

STORY_SUBMISSION_ARTIFACT_KIND = "story_overlay_submission"
LESSON_SUBMISSION_ARTIFACT_KIND = "lesson_overlay_submission"
MAX_NOTE_LEN = 300
_ID_SLUG_RE = re.compile(r"[^a-z0-9_-]+")


def prepare_session(sess: Any, _ctx: Any) -> None:
    """Pin the effective Flashtap endpoint (or empty string when intentionally unconfigured) into `sess.brief`."""
    rt.prepare_session(sess, _ctx)


def _slug(raw: str) -> str:
    cleaned = _ID_SLUG_RE.sub("-", raw.strip().lower()).strip("-_")
    if not cleaned:
        return ""
    return cleaned if cleaned[0].isalpha() else f"ov-{cleaned}"


def overlay_id_for(overlay_kind: OverlayKind, brief: Mapping[str, Any], artifact: Mapping[str, Any]) -> str:
    """Resolve a stable `TemplateOverlay.id`-compatible slug (`^[a-z][a-z0-9_-]*$`, max 120)."""
    for candidate in (
        brief.get("overlay_id"),
        artifact.get("id"),
        brief.get("id"),
        brief.get("story_id") if overlay_kind == "story" else None,
    ):
        if isinstance(candidate, str) and _slug(candidate):
            return _slug(candidate)[:120]
    if overlay_kind == "spoken_lesson":
        skill = brief.get("skill") or artifact.get("skill")
        if isinstance(skill, str) and _slug(skill.replace(".", "-")):
            raw = _slug(skill.replace(".", "-"))
            return (raw if raw.startswith("lesson-") else f"lesson-{raw}")[:120]
    title = artifact.get("title") or brief.get("title")
    if isinstance(title, str) and _slug(title):
        return _slug(title)[:120]
    raise ValueError(f"cannot determine an overlay_id for {overlay_kind} draft submission")


def build_review_summary(overlay_kind: OverlayKind, readings: Mapping[str, Any]) -> dict[str, Any]:
    """Summarize passing `judge`, `sanity`, and (for stories) `structure` readings for `review_summary`."""
    summary: dict[str, Any] = {"overlay_kind": overlay_kind}
    judge = readings.get("judge")
    if isinstance(judge, Mapping):
        jd = cast(Mapping[str, Any], judge)
        summary["judge"] = {
            "verdict": jd.get("verdict"),
            "ok": bool(cast(Mapping[str, Any], jd.get("_gate") or {}).get("ok", jd.get("verdict") == "pass")),
        }
    sanity = readings.get("sanity")
    if isinstance(sanity, Mapping):
        sd = cast(Mapping[str, Any], sanity)
        summary["sanity"] = {
            "verdict": sd.get("verdict"),
            "problems": [str(p)[:200] for p in cast(list[Any], sd.get("problems") or [])][:10],
        }
    structure = readings.get("structure")
    if isinstance(structure, Mapping):
        st = cast(Mapping[str, Any], structure)
        summary["structure"] = {
            "score": float(st.get("score") or 0.0),
            "problems": [str(p)[:200] for p in cast(list[Any], st.get("problems") or [])][:10],
        }
    return summary


def submit_overlay_draft(
    base_url: str,
    overlay_id: str,
    *,
    overlay_kind: OverlayKind,
    spec: Mapping[str, Any],
    author_run_id: str,
    note: str | None = None,
    review_summary: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Save a passing overlay draft via `POST /api/v1/overlays/{id}/versions` (never promotes to `live`)."""
    url = f"{base_url.rstrip('/')}/api/v1/overlays/{overlay_id}/versions"
    payload: dict[str, Any] = {
        "overlay_kind": overlay_kind,
        "spec": dict(spec),
        "author": "strata-agent",
        "author_run_id": str(author_run_id),
        "idempotency_key": f"{overlay_kind}:{overlay_id}:run:{author_run_id}",
    }
    if note:
        payload["note"] = note[:MAX_NOTE_LEN]
    if review_summary is not None:
        payload["review_summary"] = dict(review_summary)
    _, got = rt._http_json("POST", url, payload)  # pyright: ignore[reportPrivateUsage]
    if not isinstance(got, dict):
        raise RuntimeError(f"Flashtap overlay submission returned non-object JSON for {overlay_id}.")
    return cast(dict[str, Any], got)


def _ensure_adoption(s: DbSession, author_run: AuthoringRun | None, record: Mapping[str, Any]) -> None:
    if author_run is None:
        return
    choice = s.scalars(select(AuthoringChoice).where(AuthoringChoice.authoring_run_id == author_run.id)).first()
    if choice is None or choice.adoption:
        return
    oid = str(record.get("overlay_id") or "")
    ver_num = record.get("version")
    content_hash = str(record.get("content_hash") or "")
    choice.adoption = f"overlay draft saved to flashtap: {oid}@{ver_num} ({content_hash[:12]})"
    s.commit()


def record_overlay_result(
    s: DbSession,
    sess: Any,
    run: AgentRun,
    root: Path | None,
    *,
    overlay_kind: OverlayKind,
    submission_artifact_kind: str,
) -> dict[str, Any] | None:
    """Idempotently save a passing story or lesson draft to Flashtap's `/api/v1/overlays/{id}/versions`."""
    base = rt._flashtap_url(sess.brief)  # pyright: ignore[reportPrivateUsage]
    if base is None:
        return None
    author_run = s.scalars(select(AuthoringRun).where(AuthoringRun.run_id == run.id)).first()
    existing = s.scalars(
        select(Artifact).where(
            Artifact.kind == submission_artifact_kind,
            Artifact.produced_by_run_id == run.id,
        )
    ).first()
    if existing is not None:
        _, raw = artifacts.read_bytes(s, existing.sha256, root=root)
        existing_record = cast(dict[str, Any], json.loads(raw))
        _ensure_adoption(s, author_run, existing_record)
        return existing_record
    spec_to_submit, readings = rt._passed_artifact_and_readings(s, sess, author_run)  # pyright: ignore[reportPrivateUsage]
    if spec_to_submit is None:
        return None
    overlay_id = overlay_id_for(overlay_kind, sess.brief, spec_to_submit)
    author_run_id = str(sess.brief.get("author_run_id") or (author_run.id if author_run is not None else run.id))
    summary = build_review_summary(overlay_kind, readings)
    note = str(sess.brief.get("note") or f"strata-agent {overlay_kind} run #{author_run_id}")
    result = submit_overlay_draft(
        base,
        overlay_id,
        overlay_kind=overlay_kind,
        spec=spec_to_submit,
        author_run_id=author_run_id,
        note=note,
        review_summary=summary,
    )
    raw_ver = result.get("version")
    if not isinstance(raw_ver, Mapping):
        raise RuntimeError(f"Flashtap overlay submission for {overlay_id} returned no version object.")
    ver_obj = cast(Mapping[str, Any], raw_ver)
    ver_num = ver_obj.get("version")
    content_hash = ver_obj.get("content_hash")
    if isinstance(ver_num, bool) or not isinstance(ver_num, int) or ver_num < 1:
        raise RuntimeError(f"Flashtap overlay submission for {overlay_id} returned invalid version {ver_num!r}.")
    if not isinstance(content_hash, str) or not content_hash.strip():
        raise RuntimeError(f"Flashtap overlay submission for {overlay_id} returned no content_hash.")
    content_hash = content_hash.strip()
    record = {
        "overlay_id": overlay_id,
        "overlay_kind": overlay_kind,
        "version": ver_num,
        "content_hash": content_hash,
        "author": "strata-agent",
        "author_run_id": author_run_id,
        "review_summary": summary,
        "url": f"{base}/api/v1/overlays/{overlay_id}",
    }
    artifacts.store_text(
        s,
        json.dumps(record, ensure_ascii=False, indent=2),
        kind=submission_artifact_kind,
        media_type="application/json",
        meta={"overlay_id": overlay_id, "overlay_kind": overlay_kind, "version": ver_num, "content_hash": content_hash},
        produced_by_run_id=run.id,
        root=root,
    )
    _ensure_adoption(s, author_run, record)
    return record
