"""Keeping every candidate of a run: the artifact, its parent and patch, each reader's verdict and the scores."""

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from strataagent.authoring.session import CandidateRec, Session
from strataagent.models import (
    AuthoringCandidate,
    AuthoringChoice,
    AuthoringReading,
    AuthoringRun,
    AuthoringScore,
)


def brief_sha256(brief: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(brief, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _scores(sess: Session, c: CandidateRec) -> dict[str, tuple[float, str]]:
    if sess.kind.score is None:
        return {}
    return sess.kind.score(sess.brief, c.artifact, {k: r.detail for k, r in c.readings.items()})


def save_run(
    s: DbSession,
    sess: Session,
    *,
    run_id: int | None,
    status: str,
    models: dict[str, str],
    into: AuthoringRun | None = None,
) -> tuple[AuthoringRun, dict[int, int]]:
    """Write the run, its candidates, readings and scores, and propose the passing candidate with the best total.
    `into` is the row a parked run was saved as before it had candidates: it is filled in rather than replaced, so what
    already points at it (an Etch request) keeps pointing at the finished run."""
    if into is None:
        row = AuthoringRun(
            kind=sess.kind.name,
            brief_sha256=brief_sha256(sess.brief),
            brief_json=json.dumps(sess.brief, ensure_ascii=False),
            models_json=json.dumps(models, sort_keys=True),
            judgement_mode=sess.kind.mode,
            run_id=run_id,
            status=status,
        )
        s.add(row)
    else:
        row = into
        row.models_json, row.status = json.dumps(models, sort_keys=True), status
    s.flush()
    ids: dict[int, int] = {}
    totals: dict[int, float] = {}
    for c in sess.candidates:
        cand = AuthoringCandidate(
            authoring_run_id=row.id,
            version=c.version,
            parent_version=c.parent_version,
            artifact_sha256=c.hash,
            artifact_json=json.dumps(c.artifact, ensure_ascii=False),
            patch_json=json.dumps(c.patch, ensure_ascii=False) if c.patch is not None else None,
            produced_by=c.produced_by,
            code_problems=c.problems,
            passed=c.passed,
        )
        s.add(cand)
        s.flush()
        ids[c.version] = cand.id
        for name, r in c.readings.items():
            reader = sess.reader(name)
            s.add(
                AuthoringReading(
                    candidate_id=cand.id,
                    reader=name,
                    ok=r.ok,
                    model=sess.models.get(reader.model_key) if reader.model_key else None,
                    detail_json=json.dumps(r.detail, ensure_ascii=False),
                )
            )
        total = 0.0
        for category, (value, source) in _scores(sess, c).items():
            s.add(AuthoringScore(candidate_id=cand.id, category=category, value=value, source=source))
            total += value
        totals[c.version] = total
    passing = [c.version for c in sess.candidates if c.passed]
    best = max(passing, key=lambda v: (totals[v], v)) if passing else None
    row.passed_candidate_id = ids[best] if best is not None else None
    choice = s.scalars(select(AuthoringChoice).where(AuthoringChoice.authoring_run_id == row.id)).first()
    if choice is None:
        s.add(AuthoringChoice(authoring_run_id=row.id, proposed_candidate_id=row.passed_candidate_id))
    else:  # a parked run saved earlier already has its (empty) choice: the proposal fills it in
        choice.proposed_candidate_id = row.passed_candidate_id
    s.commit()
    return row, ids


def choose(s: DbSession, authoring_run_id: int, candidate_id: int, *, by: str, adoption: str = "") -> AuthoringChoice:
    """A person picks a candidate (not necessarily the proposed one) and says what adopting it did."""
    cand = s.get_one(AuthoringCandidate, candidate_id)
    if cand.authoring_run_id != authoring_run_id:
        raise ValueError("That candidate belongs to another run.")
    choice = s.scalars(select(AuthoringChoice).where(AuthoringChoice.authoring_run_id == authoring_run_id)).one()
    choice.chosen_candidate_id, choice.chosen_by, choice.adoption = candidate_id, by, adoption
    s.commit()
    return choice
