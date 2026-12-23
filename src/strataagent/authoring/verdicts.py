"""What a person made of an authored version: approved as it is, edited, or rejected, with a quick reason and, if they like, their own words.

Passing every check only says the readers were satisfied. Whether the work was used is the one measure of it that no model gives, so it is kept
beside the readings: it shows which kinds are ready, which reasons keep coming back, and which readers pass work a person then turns down. The app
the work is approved in sends it (Flashtap by authoring run, Etch by drawing), and the Authoring page can record it too. Rows are only added:
the newest is the verdict that stands, and an earlier one shows that a mind was changed."""

from collections.abc import Iterable
from typing import Literal

from pydantic import ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel
from strata_python.db.writes import lock_row

from strataagent.authoring.candidates import edit_diff
from strataagent.models import AuthoringCandidate, AuthoringChoice, AuthoringRun, AuthoringVerdict

Verdict = Literal["approved", "edited", "rejected"]
# Few enough to pick from at a glance, and the same for a round, a story, a lesson and a picture, so they can be counted together.
Reason = Literal["", "incorrect", "unclear", "too_hard", "too_easy", "looks_wrong", "off_brief", "not_needed", "other"]
Source = Literal["app", "flashtap", "etch"]
Caller = Literal[
    "app", "flashtap"
]  # what the general route takes: "etch" is only said by Etch's own route, which checks its token

SAME = ("candidate_id", "verdict", "reason", "note", "final_text", "source")
REQUEST_ID_CHARS = 64


class VerdictBody(ApiModel):
    """The verdict itself, whoever sends it."""

    model_config = ConfigDict(extra="forbid")

    verdict: Verdict
    reason: Reason = ""
    note: str = Field(default="", max_length=2000)
    final_text: str = Field(default="", max_length=400_000)  # an edited version as it was used, so the edit can be read
    # Made by the sender once per decision. With it a retry is known however late it comes; without it only when nothing was said since.
    request_id: str = Field(default="", max_length=REQUEST_ID_CHARS)

    @model_validator(mode="after")
    def check_reason(self) -> "VerdictBody":
        if self.verdict != "approved" and not self.reason:
            raise ValueError("Say why: an edit or a rejection needs a reason.")
        return self


class VerdictIn(VerdictBody):
    version: int | None = None  # the version judged; the one that passed when left out
    source: Caller = "app"


class VerdictOut(ApiModel):
    id: int
    version: int
    verdict: Verdict
    reason: Reason
    note: str
    diff: str = ""  # what an edit changed, when the app sent the text it became and the run was asked for on its own
    source: Source
    created: str


def _out(row: AuthoringVerdict, cand: AuthoringCandidate, *, diff: bool = False) -> VerdictOut:
    return VerdictOut.model_validate(
        {
            "id": row.id,
            "version": cand.version,
            "verdict": row.verdict,
            "reason": row.reason,
            "note": row.note,
            "diff": edit_diff(cand.artifact_json, row.final_text) if diff and row.final_text else "",
            "source": row.source,
            "created": row.created.isoformat(),
        }
    )


def of_runs(s: Session, run_ids: Iterable[int], *, diff: bool = False) -> dict[int, list[VerdictOut]]:
    """The verdicts on each run, newest first: the first one stands."""
    out: dict[int, list[VerdictOut]] = {}
    rows = s.execute(
        select(AuthoringVerdict, AuthoringCandidate)
        .join(AuthoringCandidate, AuthoringCandidate.id == AuthoringVerdict.candidate_id)
        .where(AuthoringVerdict.authoring_run_id.in_(run_ids))
        .order_by(AuthoringVerdict.id.desc())
    )
    for row, cand in rows:
        out.setdefault(row.authoring_run_id, []).append(_out(row, cand, diff=diff))
    return out


def _candidate(s: Session, run: AuthoringRun, version: int | None) -> AuthoringCandidate:
    if version is None:
        if run.passed_candidate_id is None:
            raise ValueError("No version of this run has passed: name the version the verdict is on.")
        return s.get_one(AuthoringCandidate, run.passed_candidate_id)
    q = select(AuthoringCandidate).where(
        AuthoringCandidate.authoring_run_id == run.id, AuthoringCandidate.version == version
    )
    cand = s.scalars(q).first()
    if cand is None:
        raise KeyError(f"authoring run {run.id} has no version {version}")
    return cand


def record(s: Session, authoring_run_id: int, body: VerdictBody, *, version: int | None, source: Source) -> VerdictOut:
    """Keep a verdict. The same one sent again (a retry) adds nothing."""
    # One writer per run at a time, so the newest row and the chosen version always come from the same verdict.
    run = lock_row(s, AuthoringRun, authoring_run_id)
    cand = _candidate(s, run, version)
    row = AuthoringVerdict(
        authoring_run_id=run.id,
        candidate_id=cand.id,
        verdict=body.verdict,
        reason=body.reason,
        note=body.note.strip(),
        final_text=body.final_text if body.verdict == "edited" else "",
        source=source,
        request_id=body.request_id,
    )
    if body.request_id:
        sent = s.scalars(
            select(AuthoringVerdict).where(
                AuthoringVerdict.authoring_run_id == run.id,
                AuthoringVerdict.source == source,
                AuthoringVerdict.request_id == body.request_id,
            )
        ).first()
        if sent is not None:
            if any(getattr(sent, k) != getattr(row, k) for k in SAME):
                raise ValueError(
                    "This request_id was already used for another verdict: a new decision needs a new one."
                )
            return _out(sent, cand)
    last = s.scalars(
        select(AuthoringVerdict)
        .where(AuthoringVerdict.authoring_run_id == run.id)
        .order_by(AuthoringVerdict.id.desc())
        .limit(1)
    ).first()
    if not body.request_id and last is not None and all(getattr(last, k) == getattr(row, k) for k in SAME):
        return _out(last, cand)
    s.add(row)
    choice = s.scalars(select(AuthoringChoice).where(AuthoringChoice.authoring_run_id == run.id)).first()
    if choice is None:
        choice = AuthoringChoice(authoring_run_id=run.id, proposed_candidate_id=run.passed_candidate_id)
        s.add(choice)
    # What was used, as it is or as the start of an edit; a rejection takes an earlier choice back. What adopting it did stays as recorded.
    choice.chosen_candidate_id = cand.id if body.verdict != "rejected" else None
    choice.chosen_by = source if body.verdict != "rejected" else ""
    s.commit()
    return _out(row, cand)
