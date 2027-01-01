"""Round reviews kept for the Round reviews page: the finished review, the kit it read and every picture and clip in it.

Why keep the kit: a finding says "round X, the /t/ clip", and the person judging it needs to see that board and hear that clip
without the machine that made the kit. So the end of a run stores the kit (`round-kit`), each screenshot and clip as an artifact
(content-addressed, so the same clip in many rounds is one file), and the review itself (`round-review`) with a map from each
kit file to its artifact. Everything the page shows is read from those, never from Flashtap."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import artifacts, store
from strataagent.models import Artifact
from strataagent.roundreview import findings as fnd
from strataagent.roundreview import kit as kitlib

REVIEW_KIND = "round-review"


class SaidView(ApiModel):
    line: str
    before_answer: bool
    clips: list[str] = Field(default_factory=lambda: [])  # artifact sha256s, played in turn
    seconds: float | None = None
    heard: str | None = None  # what the speech model heard, when the reviewer listened


class RoundView(ApiModel):
    id: str
    level: int | None
    mechanic: str
    heading: str
    seen: str  # the blind view in words
    key: str  # the keyed answer and every tile's feedback
    shot: str | None = None  # artifact sha256 of the screenshot
    said: list[SaidView] = Field(default_factory=lambda: [])
    tried_right: bool | None = None  # the reviewer's first attempt
    solver: dict[str, Any] | None = None


class RoundReviewRow(ApiModel):
    run_id: int
    kind: str
    name: str
    rounds: int
    findings: int
    blocker: int
    major: int
    minor: int
    nit: int
    summary: str
    model: str
    created: str


class RoundReviewDoc(RoundReviewRow):
    guide: str
    dossier: dict[str, Any]
    finding_list: list[fnd.Finding] = Field(default_factory=lambda: [])
    round_list: list[RoundView] = Field(default_factory=lambda: [])


def save(
    s: Session,
    kit: kitlib.Kit,
    report: fnd.RoundReport,
    *,
    run_id: int,
    tried: Mapping[str, bool | None],
    solves: dict[str, dict[str, Any]],
    transcripts: dict[str, str],
    root: Path | None = None,
) -> str:
    """Keep a finished review and what it read; the sha256 of the review artifact."""
    files: dict[str, str] = {}
    for r in kit.rounds:
        for rel in [r["shot"], *(c for said in r["said"] for c in said["clips"])]:
            p = kit.file(rel)
            if p is not None and rel not in files:
                media = "image/png" if rel.endswith(".png") else "audio/wav"
                files[rel] = artifacts.store_bytes(
                    s, p.read_bytes(), kind="round-file", media_type=media, produced_by_run_id=run_id, root=root
                ).sha256
    doc_to_store: dict[str, Any] = dict(kit.doc)
    raw_kind = cast(dict[str, Any], kit.doc["kind"])
    if "mode" not in raw_kind or "name" not in raw_kind:
        # Preserve legacy `mode`/`name` aliases in stored kits so older base-version readers do not crash on list_reviews.
        doc_to_store["kind"] = {
            **raw_kind,
            "mode": raw_kind.get("mode") or kitlib.kind_id(raw_kind),
            "name": raw_kind.get("name") or kitlib.kind_name(raw_kind),
        }
    kit_ref = artifacts.store_text(
        s, json.dumps(doc_to_store, ensure_ascii=False), kind="round-kit", media_type="application/json",
        produced_by_run_id=run_id, root=root,
    )  # fmt: skip
    body = {
        "summary": report.summary,
        "findings": [f.model_dump(mode="json") for f in report.findings],
        "negative_steps": report.negative_steps,
        "level_check": [c.model_dump(mode="json") for c in report.level_check],
        "year_check": report.year_check.model_dump(mode="json") if report.year_check else None,
        "picture_check": report.picture_check,
        "kit": kit_ref.sha256,
        "files": files,
        "tried": tried,
        "solves": solves,
        "transcripts": dict(transcripts),
    }
    ref = artifacts.store_text(
        s, json.dumps(body, ensure_ascii=False, indent=1), kind=REVIEW_KIND, media_type="application/json",
        produced_by_run_id=run_id, root=root,
    )  # fmt: skip
    return ref.sha256


def _rows(s: Session) -> list[Artifact]:
    q = select(Artifact).where(Artifact.kind == REVIEW_KIND, Artifact.produced_by_run_id.is_not(None))
    return sorted(s.scalars(q), key=lambda a: a.created, reverse=True)


def _body(s: Session, a: Artifact, root: Path | None) -> dict[str, Any]:
    _, data = artifacts.read_bytes(s, a.sha256, root=root)
    return cast(dict[str, Any], json.loads(data))


def _row(s: Session, a: Artifact, body: dict[str, Any], kit: dict[str, Any]) -> RoundReviewRow:
    run = store.get_run(s, cast(int, a.produced_by_run_id))
    found = cast(list[dict[str, Any]], body["findings"])
    by = {sev: sum(1 for f in found if f["severity"] == sev) for sev in ("blocker", "major", "minor", "nit")}
    return RoundReviewRow(
        run_id=run.id,
        kind=kitlib.kind_id(cast(dict[str, Any], kit["kind"])),
        name=kitlib.kind_name(cast(dict[str, Any], kit["kind"])),
        rounds=len(kit["rounds"]),
        findings=len(found),
        summary=str(body["summary"]),
        model=run.resolved_model or run.model,
        created=a.created.isoformat(),
        **by,
    )


def _kit(s: Session, body: dict[str, Any], root: Path | None) -> dict[str, Any]:
    _, data = artifacts.read_bytes(s, str(body["kit"]), root=root)
    return cast(dict[str, Any], json.loads(data))


def list_reviews(s: Session, *, root: Path | None = None) -> list[RoundReviewRow]:
    out: list[RoundReviewRow] = []
    for a in _rows(s):
        body = _body(s, a, root)
        if "kit" not in body:  # a review kept before the kit was (findings only): nothing to explore
            continue
        out.append(_row(s, a, body, _kit(s, body, root)))
    return out


def get_review(s: Session, run_id: int, *, root: Path | None = None) -> RoundReviewDoc:
    a = next((x for x in _rows(s) if x.produced_by_run_id == run_id), None)
    body = _body(s, a, root) if a is not None else {}
    if a is None or "kit" not in body:
        raise KeyError(f"run {run_id} has no saved round review")
    doc = _kit(s, body, root)
    kit = kitlib.Kit(root=Path("."), doc=doc)
    files = cast(dict[str, str], body["files"])
    heard_by_rel = cast(dict[str, str | None], body.get("transcripts") or {})
    tried = cast(dict[str, bool | None], body["tried"])
    solves = cast(dict[str, dict[str, Any]], body["solves"])
    views: list[RoundView] = []
    for r in kit.rounds:
        views.append(
            RoundView(
                id=r["id"],
                level=r["level"],
                mechanic=r["mechanic"],
                heading=str(r["blind"].get("prompt", "")),
                seen=kitlib.render_blind(kit, r),
                key=kitlib.render_key(r),
                shot=files.get(r["shot"]),
                said=[
                    SaidView(
                        line=x["line"],
                        before_answer=bool(x.get("before_answer")),
                        clips=[files[c] for c in x["clips"] if c in files],
                        seconds=x["seconds"],
                        heard=" ".join(heard_by_rel[c] or "" for c in x["clips"] if heard_by_rel.get(c)) or None,
                    )
                    for x in r["said"]
                ],
                tried_right=tried.get(r["id"]),
                solver=solves.get(r["id"]),
            )
        )
    base = _row(s, a, body, doc)
    return RoundReviewDoc(
        **base.model_dump(),
        guide=str(doc["guide"]),
        dossier=cast(dict[str, Any], doc["kind"]),
        finding_list=[fnd.Finding.model_validate(f) for f in body["findings"]],
        round_list=views,
    )
