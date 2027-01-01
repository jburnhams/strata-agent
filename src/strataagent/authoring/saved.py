"""Authoring runs kept for the Authoring page: every candidate of a run, what each reader said of it and what changed.

The rows are the ones `candidates.save_run` wrote (docs/authoring.md). A person reads a run here and may say what they made of it
(`verdicts.py`); adopting the text is done in the app it is for, not from this page."""

import json
from typing import Any, cast

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent.authoring.candidates import artifact_text, text_diff
from strataagent.authoring.endings import EndingBy, EndingReason
from strataagent.authoring.verdicts import Reason, Verdict, VerdictOut, of_runs
from strataagent.models import (
    AgentRun,
    AuthoringCandidate,
    AuthoringChoice,
    AuthoringReading,
    AuthoringRun,
    AuthoringScore,
)


class AuthoringRunRow(ApiModel):
    id: int
    kind: str
    status: str
    judgement_mode: str
    run_id: int | None
    candidates: int
    passed_version: int | None
    models: dict[str, str]
    created: str
    verdict: Verdict | None = None  # the one that stands, None until a person has judged the run
    verdict_reason: Reason = ""
    ending_reason: str | None = (
        None  # why a run that is not `done` ended (authoring/endings.py); None when done or unknown
    )
    ending_reason_by: EndingBy | None = None


class ReadingView(ApiModel):
    reader: str
    ok: bool
    model: str | None
    summary: str
    problems: list[str] = Field(default_factory=lambda: [])


class CandidateView(ApiModel):
    version: int
    parent_version: int | None
    produced_by: str
    passed: bool
    code_problems: int
    text: str  # the artifact as text (a spec file as its own text, other artifacts as JSON)
    diff: str  # unified diff from the parent's text; empty for the first version
    readings: list[ReadingView] = Field(default_factory=lambda: [])
    scores: dict[str, float] = Field(default_factory=lambda: {})


class AuthoringRunDoc(AuthoringRunRow):
    brief: dict[str, Any]
    source_names: list[str] = Field(default_factory=lambda: [])
    candidate_list: list[CandidateView] = Field(default_factory=lambda: [])
    proposed_version: int | None = None
    chosen_version: int | None = None
    adoption: str = ""
    verdicts: list[VerdictOut] = Field(default_factory=lambda: [])  # newest first


def _reading(r: AuthoringReading) -> ReadingView:
    d = cast(dict[str, Any], json.loads(r.detail_json or "{}"))
    problems = [str(p)[:300] for p in cast(list[Any], d.get("problems") or [])]
    for f in cast(list[dict[str, Any]], d.get("findings") or []):
        problems.append(f"{f.get('severity', '?')} ({f.get('category', '?')}): {f.get('title', '')}"[:300])
    return ReadingView(
        reader=r.reader, ok=r.ok, model=r.model, summary=str(d.get("summary") or "")[:600], problems=problems
    )


def _row(a: AuthoringRun, cands: list[AuthoringCandidate], given: list[VerdictOut]) -> AuthoringRunRow:
    passed = next((c.version for c in cands if c.id == a.passed_candidate_id), None)
    return AuthoringRunRow(
        id=a.id,
        kind=a.kind,
        status=a.status,
        judgement_mode=a.judgement_mode,
        run_id=a.run_id,
        candidates=len(cands),
        passed_version=passed,
        models=cast(dict[str, str], json.loads(a.models_json)),
        created=a.created.isoformat(),
        verdict=given[0].verdict if given else None,
        verdict_reason=given[0].reason if given else "",
        ending_reason=cast(EndingReason | None, a.ending_reason),
        ending_reason_by=cast(EndingBy | None, a.ending_reason_by),
    )


def list_runs(s: Session) -> list[AuthoringRunRow]:
    """Newest first; the candidates of every run come in one query."""
    runs = list(s.scalars(select(AuthoringRun).order_by(AuthoringRun.id.desc())))
    by_run: dict[int, list[AuthoringCandidate]] = {a.id: [] for a in runs}
    for c in s.scalars(select(AuthoringCandidate).where(AuthoringCandidate.authoring_run_id.in_(by_run))):
        by_run[c.authoring_run_id].append(c)
    given = of_runs(s, by_run)
    return [_row(a, by_run[a.id], given.get(a.id, [])) for a in runs]


def get_run(s: Session, authoring_run_id: int) -> AuthoringRunDoc:
    a = s.get(AuthoringRun, authoring_run_id)
    if a is None:
        raise KeyError(f"authoring run {authoring_run_id} does not exist")
    cands = list(
        s.scalars(
            select(AuthoringCandidate)
            .where(AuthoringCandidate.authoring_run_id == a.id)
            .order_by(AuthoringCandidate.version)
        )
    )
    views: list[CandidateView] = []
    texts: dict[int, str] = {}
    for c in cands:
        text = artifact_text(c.artifact_json)
        texts[c.version] = text
        before = texts.get(c.parent_version) if c.parent_version is not None else None
        diff = text_diff(before, text, f"v{c.parent_version}", f"v{c.version}") if before is not None else ""
        readings = s.scalars(
            select(AuthoringReading).where(AuthoringReading.candidate_id == c.id).order_by(AuthoringReading.id)
        )
        scores = s.scalars(select(AuthoringScore).where(AuthoringScore.candidate_id == c.id))
        views.append(
            CandidateView(
                version=c.version,
                parent_version=c.parent_version,
                produced_by=c.produced_by,
                passed=c.passed,
                code_problems=c.code_problems,
                text=text,
                diff=diff,
                readings=[_reading(r) for r in readings],
                scores={x.category: x.value for x in scores},
            )
        )
    by_id = {c.id: c.version for c in cands}
    choice = s.scalars(select(AuthoringChoice).where(AuthoringChoice.authoring_run_id == a.id)).first()
    brief = {k: v for k, v in cast(dict[str, Any], json.loads(a.brief_json)).items() if not k.startswith("_")}
    sources: list[str] = []
    if a.run_id is not None:
        run = s.get(AgentRun, a.run_id)
        if run is not None:
            ctx = cast(dict[str, Any], json.loads(run.spec_json).get("context") or {})
            sources = [str(x["name"]) for x in cast(list[dict[str, Any]], ctx.get("sources") or [])]
    given = of_runs(s, [a.id], diff=True).get(a.id, [])
    row = _row(a, cands, given)
    return AuthoringRunDoc(
        **row.model_dump(),
        brief=brief,
        source_names=sources,
        candidate_list=views,
        proposed_version=by_id.get(choice.proposed_candidate_id) if choice and choice.proposed_candidate_id else None,
        chosen_version=by_id.get(choice.chosen_candidate_id) if choice and choice.chosen_candidate_id else None,
        adoption=choice.adoption if choice else "",
        verdicts=given,
    )
