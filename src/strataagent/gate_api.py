"""The one gate resource (agent-design `contracts/schemas/gate.schema.json`, `outputs.md` §7d, `api.md`).

Everything waiting on a person is one list, whichever table holds it: a clarify question or an approval of an action
(`ClarifyGate`) or the approval of a vectorisation edge (`Gate`). A caller lists them (`GET /api/gates`), reads one,
answers one (`POST /api/gates/{id}/replies`) and cancels one (`POST /api/gates/{id}:cancel`) without knowing which kind
it is. The kinds keep their own tables and rules; this module only translates.

Ids: the schema's `Id` is a type prefix and 10 to 40 letters or digits, and the two tables number their rows from 1
each, so a gate's id here is `gate_` + `c` (clarify) or `e` (edge) + the row id padded to 10 digits. `parse_id` reads
one back; the old integer route of the edge approval (`/api/gates/{n}/replies`) is gone: the web app answers it through this resource.

Adaptations, each raised with the design: the app has one authenticated person, so `answerable_by=me` is every open
gate that has not expired (the owner is always in the principal set, `principals.py`), and the author of a reply is
that person. `ReplyRequest` has no digest, so a reply answers the question as it stands; an approval is the exception:
it must name the digest it approves (`bound_digest`, an extension to the request), because the gate may have been
re-asked over changed files since the person looked, and a bare click would then approve what they never saw."""

import base64
import datetime as dt
import re
from typing import Literal, cast

from pydantic import Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel, Page

from strataagent import clarify, gates
from strataagent.models import ClarifyGate, Gate, VectorItem
from strataagent.principals import DEFAULT_RULES, PrincipalRule, describe

GateKind = Literal["clarify", "approve_action", "edge_approval", "spinoff_approval"]
GateStateName = Literal["open", "resolved", "expired", "superseded", "cancelled"]
Outcome = Literal["resume", "execute", "continue", "amend", "decline"]
ID = re.compile(r"^gate_([ce])(\d{10})$")
EDGE_OPTIONS = [("approve", "Approve"), ("reject", "Reject")]


def clarify_id(n: int) -> str:
    return f"gate_c{n:010d}"


def edge_id(n: int) -> str:
    return f"gate_e{n:010d}"


def parse_id(value: str) -> tuple[Literal["c", "e"], int]:
    found = ID.match(value)
    if found is None:
        raise KeyError(f"There is no gate {value}.")
    return cast(Literal["c", "e"], found.group(1)), int(found.group(2))


class GateOption(ApiModel):
    id: str
    label: str
    implication: str | None = None


class GateAction(ApiModel):
    operation: str
    target: str
    steps: str
    staged_paths: list[str]


class GateQuestion(ApiModel):
    text: str
    context: str
    options: list[GateOption]
    action: GateAction | None


class ChannelRef(ApiModel):
    type: Literal["github_pr"]
    target: str


class GateChannel(ApiModel):
    channel: ChannelRef
    external_ref: str | None
    purpose: Literal["conversation", "mirror"]


class PrincipalRef(ApiModel):
    type: Literal["user", "service", "team"]
    id: str


class GateReplyView(ApiModel):
    id: str
    at: dt.datetime
    channel: str
    author: PrincipalRef
    sender: Literal["principal", "participant", "automation"] = Field(serialization_alias="from")
    text: str
    option_id: str | None
    match: Literal["exact", "inferred", "none"]
    acted_on: bool


class GateResolution(ApiModel):
    reply_id: str
    outcome: Outcome
    run_id: int | None


class GateView(ApiModel):
    id: str
    kind: GateKind
    run_id: int | None
    state: GateStateName
    question: GateQuestion
    bound_digest: str
    principal_set: list[PrincipalRule]
    answerable_by_note: str
    channels: list[GateChannel]
    replies: list[GateReplyView]
    resolution: GateResolution | None
    expires_at: dt.datetime
    created_at: dt.datetime
    pipeline_run_id: int | None
    stage: str | None
    edge_id: str | None


class ReplyRequest(ApiModel):
    """The schema's `ReplyRequest`, plus `bound_digest` (required for an approval, see the module's opening)."""

    text: str | None = Field(default=None, max_length=clarify.MAX_ANSWER)
    option_id: str | None = None
    channel_message_ref: str | None = Field(default=None, max_length=64)
    bound_digest: str | None = None


def _note(rules: list[PrincipalRule]) -> str:
    return "May be answered by " + ", ".join(describe(r) for r in rules) + "."


def _digest(value: str) -> str:
    return f"sha256:{value}"


def _clarify(s: Session, gate: ClarifyGate) -> GateView:
    rec = clarify.record(s, gate)
    replies = [
        GateReplyView(
            id=str(r.id),
            at=r.created,
            channel=r.channel,
            author=PrincipalRef(type="user", id=r.author),
            sender=r.sender,
            text=r.text,
            option_id=r.option_id,
            match=r.match,
            acted_on=r.acted_on,
        )
        for r in rec.replies
    ]
    channels: list[GateChannel] = []
    if rec.channel is not None:
        ref = ChannelRef(type="github_pr", target=rec.channel)
        channels.append(GateChannel(channel=ref, external_ref=gate.external_ref, purpose="conversation"))
        if gate.mirror_ref is not None:
            channels.append(GateChannel(channel=ref, external_ref=gate.mirror_ref, purpose="mirror"))
    resolution = None
    if rec.state == "resolved":
        # The reply that answered is the one acted on; a run-page answer has its own `ui` row.
        acted = [r for r in rec.replies if r.acted_on and r.sender == "principal"]
        if rec.kind == "approve_action":
            # From what was said, not from the execute run, which can be deleted later: a bare yes executes.
            outcome: Outcome = (
                "decline"
                if rec.option_id == clarify.DECLINE
                else "execute"
                if rec.option_id == clarify.APPROVE and not rec.answer
                else "amend"
            )
        else:
            outcome = "resume"
        resolution = GateResolution(
            reply_id=str(acted[-1].id) if acted else "none", outcome=outcome, run_id=rec.execute_run_id
        )
    action = rec.action
    return GateView(
        id=clarify_id(gate.id),
        kind=rec.kind,
        run_id=gate.run_id,
        state=rec.state,
        question=GateQuestion(
            text=rec.question,
            context=rec.context,
            options=[GateOption(id=o.id, label=o.label) for o in rec.options],
            action=GateAction(**action.model_dump()) if action is not None else None,
        ),
        bound_digest=_digest(gate.bound_digest),
        principal_set=rec.principal_set,
        answerable_by_note=_note(rec.principal_set),
        channels=channels,
        replies=replies,
        resolution=resolution,
        expires_at=rec.expires,
        created_at=rec.created,
        pipeline_run_id=None,
        stage=None,
        edge_id=None,
    )


def _edge(s: Session, gate: Gate) -> GateView:
    rec = gates.record_of(gate)
    item = s.get(VectorItem, gate.item_id)
    resolution = None
    replies: list[GateReplyView] = []
    if rec.state == "resolved" and rec.decision is not None and rec.resolved is not None:
        # The one decision, as the reply it was: the edge keeps who and when on the gate row itself.
        reply_id = f"{edge_id(gate.id)}-reply"
        replies.append(
            GateReplyView(
                id=reply_id,
                at=rec.resolved,
                channel="ui",
                author=PrincipalRef(type="user", id=rec.replied_by or "owner"),
                sender="principal",
                text="",
                option_id=rec.decision,
                match="exact",
                acted_on=True,
            )
        )
        resolution = GateResolution(
            reply_id=reply_id, outcome="continue" if rec.decision == "approve" else "decline", run_id=None
        )
    return GateView(
        id=edge_id(gate.id),
        kind="edge_approval",
        run_id=rec.run_id,
        state=rec.state,
        question=GateQuestion(
            text=f"Approve this vectorisation of {item.name if item is not None else 'the item'}?",
            context=f"Candidate {rec.candidate_id}.",
            options=[GateOption(id=i, label=label) for i, label in EDGE_OPTIONS],
            action=None,
        ),
        bound_digest=_digest(rec.bound_digest),
        principal_set=list(DEFAULT_RULES),
        answerable_by_note=_note(list(DEFAULT_RULES)),
        channels=[],
        replies=replies,
        resolution=resolution,
        expires_at=rec.expires,
        created_at=_utc(gate.opened),
        pipeline_run_id=rec.pipeline_run_id,
        stage=None,
        edge_id="review",
    )


def get(s: Session, gate_id: str, *, expiring: bool = True) -> GateView:
    kind, n = parse_id(gate_id)
    if expiring:
        clarify.expire(s)
        gates.expire(s)
    if kind == "c":
        row = s.get(ClarifyGate, n)
        if row is None:
            raise KeyError(f"There is no gate {gate_id}.")
        return _clarify(s, row)
    edge = s.get(Gate, n)
    if edge is None:
        raise KeyError(f"There is no gate {gate_id}.")
    return _edge(s, edge)


def _cursor(created: dt.datetime, gate_id: str) -> str:
    """Opaque: where the page ended, by time and id, so it holds after that gate is deleted."""
    return base64.urlsafe_b64encode(f"{_utc(created).isoformat()}|{gate_id}".encode()).decode()


def _from_cursor(cursor: str) -> tuple[dt.datetime, Literal["c", "e"], int]:
    try:
        stamp, _, gate_id = base64.urlsafe_b64decode(cursor.encode()).decode().partition("|")
        kind, n = parse_id(gate_id)
        return dt.datetime.fromisoformat(stamp), kind, n
    except (ValueError, KeyError) as e:
        raise ValueError("That is not a cursor this list gave.") from e


def list_gates(
    s: Session,
    *,
    state: str | None = None,
    answerable_by: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> Page[GateView]:
    """Newest first across both tables, ordered by when each was asked and then by id. The page is chosen from
    `(time, id)` keys alone and only its own gates are loaded in full; `next` is a cursor for the key it ended on."""
    if answerable_by not in (None, "me"):
        raise ValueError("answerable_by can only be 'me'.")
    if state is not None and state not in ("open", "resolved", "expired", "superseded", "cancelled"):
        raise ValueError(f"'{state}' is not a gate state.")
    if answerable_by == "me" and state not in (None, "open"):
        return Page(items=[], next=None, total=None)
    clarify.expire(s)
    gates.expire(s)
    now = dt.datetime.now(dt.UTC)
    want = "open" if answerable_by == "me" else state
    q1 = select(ClarifyGate.created, ClarifyGate.id)
    q2 = select(Gate.opened, Gate.id)
    if want is not None:
        q1, q2 = q1.where(ClarifyGate.state == want), q2.where(Gate.state == want)
    if answerable_by == "me":
        q1, q2 = q1.where(ClarifyGate.expires > now), q2.where(Gate.expires > now)
    if cursor is not None:
        at, kind, n = _from_cursor(cursor)
        # Ids compare as strings, so at the same instant every clarify gate (`gate_c...`) sorts before an edge one.
        q1 = q1.where(
            ClarifyGate.created <= at
            if kind == "e"
            else or_(ClarifyGate.created < at, and_(ClarifyGate.created == at, ClarifyGate.id < n))
        )
        q2 = q2.where(or_(Gate.opened < at, and_(Gate.opened == at, Gate.id < n)) if kind == "e" else Gate.opened < at)
    keys = [
        (_utc(c), clarify_id(i))
        for c, i in s.execute(q1.order_by(ClarifyGate.created.desc(), ClarifyGate.id.desc()).limit(limit + 1))
    ]
    keys += [
        (_utc(c), edge_id(i)) for c, i in s.execute(q2.order_by(Gate.opened.desc(), Gate.id.desc()).limit(limit + 1))
    ]
    keys.sort(reverse=True)
    page = keys[:limit]
    items = [get(s, gate_id, expiring=False) for _, gate_id in page]
    more = len(keys) > limit
    return Page(items=items, next=_cursor(*page[-1]) if more and page else None, total=None)


def _utc(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=dt.UTC) if value.tzinfo is None else value.astimezone(dt.UTC)


def _bare(value: str | None) -> str | None:
    return value.removeprefix("sha256:") if value is not None else None


def reply(s: Session, gate_id: str, body: ReplyRequest) -> GateView:
    """Answer one gate, whichever kind. The reply is the owner's (the app's one authenticated person)."""
    kind, n = parse_id(gate_id)
    if kind == "c":
        row = s.get(ClarifyGate, n)
        if row is None:
            raise KeyError(f"There is no gate {gate_id}.")
        digest = _bare(body.bound_digest)
        if digest is None:
            if row.kind == "approve_action":
                raise ValueError("An approval reply names the digest it approves (`bound_digest`).")
            digest = row.bound_digest
        clarify.reply(
            s,
            n,
            clarify.ClarifyReply(bound_digest=digest, option_id=body.option_id, text=body.text),
            ref=body.channel_message_ref,
        )
        return get(s, gate_id, expiring=False)
    edge = s.get(Gate, n)
    if edge is None:
        raise KeyError(f"There is no gate {gate_id}.")
    if body.option_id not in ("approve", "reject") or (body.text or "").strip():
        raise ValueError("An edge approval is answered with the option `approve` or `reject` and nothing else.")
    digest = _bare(body.bound_digest)
    if digest is None:
        raise ValueError("An approval reply names the digest it approves (`bound_digest`).")
    gates.reply(s, n, gates.GateReply(decision=body.option_id, bound_digest=digest))  # pyright: ignore[reportArgumentType]
    return get(s, gate_id, expiring=False)


def cancel(s: Session, gate_id: str) -> GateView:
    kind, n = parse_id(gate_id)
    if kind == "c":
        clarify.cancel(s, n)
    else:
        gates.cancel(s, n)
    return get(s, gate_id, expiring=False)
