"""Clarify gates: a run asks a person one question and parks as `waiting_human` until it is answered.

Design: agent-design `spec/keel/outputs.md` §7d and `triggers-and-runs.md` §10 (first gate slice, decision row
"Clarify gates, first slice"). One open gate per run; the parked run makes no model call; the reply resumes the *same*
run with the answer as its next message; the gate expires after 7 days and then blocks the run. The reply is bound to
`bound_digest`, the SHA-256 of the question as it was asked, so an answer given to a question that has since changed
(or to a stale page) is refused, not silently applied to the wrong question.

Second slice: an `approve_action` gate asks a yes or no about one named action. Approving it (the `approve` option, no
note) starts a *fresh* run that holds the action and the original task but not the asking run's transcript, so text
the first run read cannot steer the run that acts (`formats.md` §5); the asking run ends. Anything else (a decline, a
note, a conditional yes) resumes the asking run as a clarify. The approval is bound to the action as asked
(`bound_digest` covers the action, its steps and the staged path names); the *bytes* of staged files are not hashed
here, so an approval does not yet lapse when a staged file changes.

Not here yet: edge approvals from other templates, spinoffs and channels. The vectorise edge approval (`gates.py`)
stays its own table: it is tied to a pipeline and an SVG candidate."""

import datetime as dt
import hashlib
import json
import re
import secrets
from pathlib import Path
from typing import Literal, cast

from pydantic import Field, TypeAdapter, field_validator, model_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import artifacts, engine, gates, pipelines
from strataagent.models import AgentRun, ClarifyGate, PipelineRun
from strataagent.models import ClarifyReply as ClarifyReplyRow
from strataagent.principals import DEFAULT_RULES, PrincipalRule

# Under `defaults.policy` in the design; there is no policy file here yet, so the default is the constant.
EXPIRY_DAYS = 7
MAX_QUESTION = 4000
MAX_OPTIONS = 4
MAX_OPTION = 200
MAX_ANSWER = 4000
MAX_OTHER_REPLIES = 10
MAX_OTHER_REPLIES_CHARS = 6000

ClarifyState = Literal["open", "resolved", "expired", "cancelled"]
ClarifyKind = Literal["clarify", "approve_action"]
APPROVE = "approve"
DECLINE = "decline"
MAX_STAGED = 50


class ClarifyOption(ApiModel):
    id: str
    label: str


class ClarifyAction(ApiModel):
    """The one action an `approve_action` gate asks about: what, on which target, by which steps."""

    operation: str = Field(min_length=1, max_length=MAX_OPTION)
    target: str = Field(min_length=1, max_length=MAX_OPTION)  # empty is refused: nobody approves something unnamed
    steps: str = Field(min_length=1, max_length=MAX_QUESTION)
    staged_paths: list[str] = Field(default_factory=list, max_length=MAX_STAGED)

    @field_validator("operation", "target", "steps")
    @classmethod
    def _named(cls, value: str) -> str:
        """Strip, then refuse what is left empty: a target of spaces is still nobody approving something named."""
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class ClarifyReply(ApiModel):
    """A person's answer: one of the options, free text, or both (the text then qualifies the option)."""

    bound_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    option_id: str | None = None
    text: str | None = Field(default=None, max_length=MAX_ANSWER)

    @model_validator(mode="after")
    def _something_answered(self) -> "ClarifyReply":
        if self.option_id is None and not (self.text or "").strip():
            raise ValueError("Choose an option or write an answer.")
        return self


ReplySender = Literal["principal", "participant", "automation"]


class ClarifyReplyRecord(ApiModel):
    """A reply that arrived on the gate's channel. `sender` and `match` are the harness's assertions, `text` is not."""

    id: int
    channel: str
    author: str
    sender: ReplySender
    text: str
    option_id: str | None
    match: Literal["exact", "none"]
    acted_on: bool
    created: dt.datetime


class ClarifyRecord(ApiModel):
    id: int
    run_id: int
    kind: ClarifyKind = "clarify"
    state: ClarifyState
    question: str
    context: str
    options: list[ClarifyOption]
    action: ClarifyAction | None
    execute_run_id: int | None
    channel: str | None  # where it was also posted, as `owner/repo#N`
    principal_set: list[PrincipalRule]  # who may answer, resolved when a reply arrives
    mirrored: bool  # the outcome was recorded on the channel
    replies: list[ClarifyReplyRecord]
    bound_digest: str
    created: dt.datetime
    expires: dt.datetime
    answer: str | None
    option_id: str | None
    replied_by: str | None
    resolved: dt.datetime | None


def _utc(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=dt.UTC) if value.tzinfo is None else value.astimezone(dt.UTC)


def digest(
    question: str,
    context: str,
    options: list[ClarifyOption],
    action: ClarifyAction | None = None,
    inputs: str | None = None,
) -> str:
    """What the reply is bound to: the question, its context, the options (ids and labels) and, for an approval, the
    action, canonically encoded. A clarify digest has no `action` key, so it is the same as before approvals existed."""
    body: dict[str, object] = {"question": question, "context": context, "options": [o.model_dump() for o in options]}
    if action is not None:
        body["action"] = action.model_dump()
    if inputs is not None:
        body["inputs"] = inputs  # the bytes of the staged files, so a changed file is a different question
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


ARTIFACT_PATH = re.compile(r"^artifact://([0-9a-f]{64})$")
INPUTS_CHANGED = "approval_inputs_changed"


def inputs_digest(s: Session, action: ClarifyAction, root: Path | None = None) -> str | None:
    """What the action's staged files are right now, as one hash (`formats.md` §5a: approval is bound to the action
    and the bytes of the staged files). A run's files are content-addressed artifacts, so a staged path written
    `artifact://<sha256>` is hashed from the stored bytes (not trusted from its name), read under `root` as the run
    reads them. A blob that is gone cannot be approved: it raises, so a missing file is never a digest value that a
    later yes could match. A path that is not an artifact ref names no stored bytes and is not hashed. None when
    nothing staged is an artifact, so such an action's digest is unchanged."""
    parts: list[tuple[str, str]] = []
    for path in sorted(action.staged_paths):
        found = ARTIFACT_PATH.match(path)
        if found is None:
            continue
        try:
            _, data = artifacts.read_bytes(s, found.group(1), root=root)
        except KeyError as e:
            raise ValueError(f"The staged file {path} does not exist, so there is nothing to approve.") from e
        parts.append((path, hashlib.sha256(data).hexdigest()))
    if not parts:
        return None
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def _options(gate: ClarifyGate) -> list[ClarifyOption]:
    return [ClarifyOption.model_validate(o) for o in json.loads(gate.options_json)]


def _action(gate: ClarifyGate) -> ClarifyAction | None:
    return ClarifyAction.model_validate_json(gate.action_json) if gate.action_json else None


def _channel_target(gate: ClarifyGate) -> str | None:
    return engine.GateChannel.model_validate_json(gate.channel_json).target if gate.channel_json else None


def _replies(s: Session, gate_id: int) -> list[ClarifyReplyRecord]:
    rows = s.scalars(select(ClarifyReplyRow).where(ClarifyReplyRow.gate_id == gate_id).order_by(ClarifyReplyRow.id))
    return [
        ClarifyReplyRecord(
            id=r.id,
            channel=r.channel,
            author=r.author,
            sender=cast(ReplySender, r.sender),
            text=r.text,
            option_id=r.option_id,
            match=cast(Literal["exact", "none"], r.match),
            acted_on=r.acted_on,
            created=_utc(r.created),
        )
        for r in rows
    ]


def rules_of(gate: ClarifyGate) -> list[PrincipalRule]:
    if not gate.principal_json:
        return list(DEFAULT_RULES)
    return TypeAdapter(list[PrincipalRule]).validate_json(gate.principal_json)


def record(s: Session | None, gate: ClarifyGate) -> ClarifyRecord:
    return ClarifyRecord(
        channel=_channel_target(gate),
        principal_set=rules_of(gate),
        mirrored=gate.mirror_ref is not None,
        replies=_replies(s, gate.id) if s is not None else [],
        id=gate.id,
        run_id=gate.run_id,
        kind=cast(ClarifyKind, gate.kind),
        action=_action(gate),
        execute_run_id=gate.execute_run_id,
        state=cast(ClarifyState, gate.state),
        question=gate.question,
        context=gate.context,
        options=_options(gate),
        bound_digest=gate.bound_digest,
        created=_utc(gate.created),
        expires=_utc(gate.expires),
        answer=gate.answer,
        option_id=gate.option_id,
        replied_by=gate.replied_by,
        resolved=_utc(gate.resolved) if gate.resolved is not None else None,
    )


def record_of(gate: ClarifyGate) -> ClarifyRecord:
    """The gate as a record without its replies: for a caller that holds the row and has no use for them."""
    return record(None, gate)


def replies_of(s: Session, gate_id: int) -> list[ClarifyReplyRecord]:
    return _replies(s, gate_id)


def open_gate(
    s: Session,
    run_id: int,
    question: str,
    context: str,
    option_labels: list[str],
    *,
    action: ClarifyAction | None = None,
    artifact_root: Path | None = None,
) -> ClarifyGate:
    """Open the run's one gate: a clarify question, or (with `action`) an approval of that action. Flushes; the engine
    commits it together with the run's `waiting_human`."""
    if s.scalar(select(ClarifyGate.id).where(ClarifyGate.run_id == run_id, ClarifyGate.state == "open")) is not None:
        raise ValueError("This run already has an open question; wait for its answer.")
    run = s.get(AgentRun, run_id)
    run_spec = engine.RunSpec.model_validate_json(run.spec_json) if run is not None else None
    if run_spec is not None and not run_spec.ask_user:
        # Granted per run. The stage or tool group that a driver builds may still offer the tool (a pipeline stage's own
        # tools), so the grant is checked here too: an approved action's run is made with it off and must stay so.
        raise ValueError("This run was not granted AskUser.")
    channel = run_spec.channel if run_spec is not None else None
    rules = run_spec.answerable_by if run_spec is not None else list(DEFAULT_RULES)
    if action is not None:
        # The options of an approval are fixed, so a person never has to guess what a "yes" covers.
        options = [ClarifyOption(id=APPROVE, label="Approve"), ClarifyOption(id=DECLINE, label="Decline")]
    else:
        options = [ClarifyOption(id=f"o{i}", label=label) for i, label in enumerate(option_labels, 1)]
    inputs = inputs_digest(s, action, artifact_root) if action is not None else None
    now = dt.datetime.now(dt.UTC)
    gate = ClarifyGate(
        run_id=run_id,
        question=question,
        context=context,
        options_json=json.dumps([o.model_dump() for o in options]),
        bound_digest=digest(question, context, options, action, inputs),
        inputs_digest=inputs,
        artifact_root=str(artifact_root) if artifact_root is not None else None,
        expires=now + dt.timedelta(days=EXPIRY_DAYS),
        created=now,
        kind="approve_action" if action is not None else "clarify",
        action_json=action.model_dump_json() if action is not None else None,
        channel_json=channel.model_dump_json() if channel is not None else None,
        principal_json=TypeAdapter(list[PrincipalRule]).dump_json(rules).decode() if rules != DEFAULT_RULES else None,
    )
    s.add(gate)
    s.flush()
    return gate


def list_for_run(s: Session, run_id: int) -> list[ClarifyRecord]:
    if s.get(AgentRun, run_id) is None:
        raise KeyError(f"There is no run {run_id}.")
    expire(s, run_id)
    rows = s.scalars(select(ClarifyGate).where(ClarifyGate.run_id == run_id).order_by(ClarifyGate.id.desc()))
    return [record(s, gate) for gate in rows]


def expire(s: Session, run_id: int | None = None) -> None:
    """Close every open gate past its time and block its run (the run cannot go on without the answer)."""
    now = dt.datetime.now(dt.UTC)
    due = select(ClarifyGate.id).where(ClarifyGate.state == "open", ClarifyGate.expires <= now)
    if run_id is not None:
        due = due.where(ClarifyGate.run_id == run_id)
    ids = list(s.scalars(due))
    if not ids:
        return
    # The conditional update is the claim, so a reply racing the expiry has exactly one winner.
    claimed = s.execute(
        update(ClarifyGate)
        .where(ClarifyGate.id.in_(ids), ClarifyGate.state == "open")
        .values(state="expired", resolved=now)
        .returning(ClarifyGate.id, ClarifyGate.run_id)
    ).all()
    for gate_id, gate_run_id in claimed:
        run = s.get(AgentRun, gate_run_id)
        if run is not None and run.status == "waiting_human":
            engine.block_waiting_run(s, run, "clarify_expired", gate_id=gate_id)
            # A pipeline stage that asked is parked as `waiting`; nothing advances it again, so end it here, as
            # `gates.expire` does for an edge approval.
            pipeline = s.get(PipelineRun, run.pipeline_run_id) if run.pipeline_run_id is not None else None
            if pipeline is not None and pipeline.status == "waiting":
                gates.mark_blocked(pipeline, "clarify_expired")
    s.commit()


def cancel(s: Session, gate_id: int) -> ClarifyRecord:
    """Close an open gate on a principal's say-so: the run it parked ends `failed` (`gate_cancelled`), and a pipeline
    stage that asked is ended with it. Repeating it returns the same record; a gate that was answered is not undone."""
    gate = s.get(ClarifyGate, gate_id)
    if gate is None:
        raise KeyError(f"There is no question {gate_id}.")
    now = dt.datetime.now(dt.UTC)
    claimed = s.scalars(
        update(ClarifyGate)
        .where(ClarifyGate.id == gate_id, ClarifyGate.state == "open", ClarifyGate.expires > now)
        .values(state="cancelled", resolved=now, replied_by="owner")
        .returning(ClarifyGate.run_id)
        .execution_options(synchronize_session=False)
    ).first()
    if claimed is None:
        s.rollback()
        expire(s, s.get_one(ClarifyGate, gate_id).run_id)  # past its time and not yet swept: it expired
        gate = s.get_one(ClarifyGate, gate_id, populate_existing=True)
        if gate.state == "cancelled":
            return record(s, gate)
        raise ValueError(f"This question is already {gate.state}, so it cannot be cancelled.")
    run = s.get_one(AgentRun, claimed, populate_existing=True)
    if run.status == "waiting_human":
        engine.fail_run(s, run.id, "gate_cancelled", commit=False)
        # Locked, so a driver that is just then parking the pipeline commits first and this sees `waiting`.
        pipeline = (
            s.get(PipelineRun, run.pipeline_run_id, with_for_update=True, populate_existing=True)
            if run.pipeline_run_id is not None
            else None
        )
        if pipeline is not None and pipeline.status == "waiting":
            gates.mark_blocked(pipeline, "gate_cancelled")
    s.commit()
    return record(s, s.get_one(ClarifyGate, gate_id, populate_existing=True))


def _answer_text(gate: ClarifyGate, body: ClarifyReply) -> str:
    label = None
    if body.option_id is not None:
        label = next((o.label for o in _options(gate) if o.id == body.option_id), None)
        if label is None:
            raise ValueError(f"'{body.option_id}' is not one of the options of this question.")
    note = (body.text or "").strip()
    answer = f"{label}. {note}" if label and note else (label or note)
    return f'A person answered your question "{gate.question}": {answer}'


def other_replies_block(replies: list[ClarifyReplyRecord]) -> str:
    """What other people said on the channel, handed over beside the principal's answer and never inside it. Run-nonced
    like every untrusted block, so a reply cannot close it early (`formats.md` §5a rule 2)."""
    if not replies:
        return ""
    nonce = secrets.token_hex(8)
    said = [r for r in replies if r.sender == "participant"]
    kept: list[ClarifyReplyRecord] = []
    budget = MAX_OTHER_REPLIES_CHARS
    for r in reversed(said):  # the most recent first, so a busy thread keeps what was said last
        cost = len(r.text) + len(r.author) + 40  # the text and its markup
        if len(kept) >= MAX_OTHER_REPLIES or budget < cost:
            break
        kept.append(r)
        budget -= cost
    kept.reverse()
    skipped = len(said) - len(kept)
    body = "".join(f'\n  <reply from="{r.sender}" author="{r.author}">{r.text}</reply>' for r in kept)
    if skipped:
        body = f"\n  <note>{skipped} earlier repl{'y' if skipped == 1 else 'ies'} left out for length</note>" + body
    return f'\n\n<other_replies nonce="{nonce}">{body}\n</other_replies nonce="{nonce}">' if body else ""


def reply(
    s: Session,
    gate_id: int,
    body: ClarifyReply,
    *,
    replied_by: str = "owner",
    others: list[ClarifyReplyRecord] | None = None,
    source: ClarifyReplyRow | None = None,
    ref: str | None = None,
) -> ClarifyRecord:
    """Answer the gate and resume its run, in one transaction. A repeat of the same answer returns the same record.

    `replied_by` is the person the harness attested (the owner on the run page, a login on a channel); `others` are
    what other people said meanwhile, appended to a *resume* only: an execute run never gets them. `source` is the recorded
    channel reply that answers; without one the answer came from the run page and is recorded here, so every answer
    has its reply row (`ui`, the one authenticated person)."""
    gate = s.get(ClarifyGate, gate_id)
    if gate is None:
        raise KeyError(f"There is no question {gate_id}.")
    answer = _answer_text(gate, body)  # refuses an option the question does not have, before the claim
    _refuse_if_inputs_changed(s, gate, body)
    now = dt.datetime.now(dt.UTC)
    # The conditional update is the claim; the run resumes in the same transaction, so a crash leaves both or neither.
    claimed = s.scalars(
        update(ClarifyGate)
        .where(
            ClarifyGate.id == gate_id,
            ClarifyGate.state == "open",
            ClarifyGate.bound_digest == body.bound_digest,
            ClarifyGate.expires > now,
        )
        .values(
            state="resolved",
            answer=(body.text or "").strip() or None,
            option_id=body.option_id,
            replied_by=replied_by,
            resolved=now,
        )
        .returning(ClarifyGate.run_id)
        .execution_options(synchronize_session=False)
    ).first()
    if claimed is None:
        s.rollback()
        gate = s.get_one(ClarifyGate, gate_id, populate_existing=True)
        if (
            gate.state == "resolved"
            and gate.bound_digest == body.bound_digest
            and gate.option_id == body.option_id
            and gate.answer == ((body.text or "").strip() or None)
        ):
            return record(s, gate)
        expire(s, gate.run_id)
        raise ValueError("This question is no longer open for that answer.")
    run = s.get_one(AgentRun, claimed, populate_existing=True)
    if source is not None:
        source.acted_on = True
    else:
        s.add(
            ClarifyReplyRow(
                gate_id=gate_id,
                ref=f"ui-{gate_id}",
                in_reply_to=ref,
                author=replied_by,
                sender="principal",
                text=(body.text or "").strip(),
                match="exact" if body.option_id else "none",
                created=now,
                option_id=body.option_id,
                acted_on=True,
                channel="ui",
            )
        )
    action = _action(gate)
    if action is not None and body.option_id == APPROVE and not (body.text or "").strip():
        try:
            execute = _start_execute_run(s, run, gate, action)
        except ValueError:  # the stage moved on: nothing was claimed or started, so the gate stays as it was
            s.rollback()
            raise
        engine.end_approved_run(s, run, gate_id=gate_id, execute_run_id=execute.id)
        s.execute(update(ClarifyGate).where(ClarifyGate.id == gate_id).values(execute_run_id=execute.id))
    else:
        # Channel callers pass what they read; an answer on the run page hears the participants already recorded.
        heard = [r for r in replies_of(s, gate_id) if r.sender == "participant"] if others is None else others
        engine.resume_from_human(s, run, answer + other_replies_block(heard), gate_id=gate_id)
    s.commit()
    return record(s, s.get_one(ClarifyGate, gate_id, populate_existing=True))


def _refuse_if_inputs_changed(s: Session, gate: ClarifyGate, body: ClarifyReply) -> None:
    """A yes that would start the action is refused when the staged files are not what the person saw. The question is
    asked again: it is re-bound to the files as they are now (so the old reply cannot be replayed) and, on a channel,
    posted again. Every principal reply so far is spent (`acted_on`), so polling does not apply one to the new question."""
    action = _action(gate)
    if action is None or gate.state != "open" or body.option_id != APPROVE or (body.text or "").strip():
        return
    if gate.bound_digest != body.bound_digest:
        return  # a stale reply is refused by the claim below, with its own sentence
    root = Path(gate.artifact_root) if gate.artifact_root else None
    try:
        now_inputs = inputs_digest(s, action, root)
    except ValueError as e:  # a file is gone: not asked again, since there is nothing to show; the yes is refused
        raise ValueError(f"{INPUTS_CHANGED}: {e}") from e
    if now_inputs == gate.inputs_digest:
        return
    rebound = digest(gate.question, gate.context, _options(gate), action, now_inputs)
    # Conditional like the claim in `reply`, so a reply that just resolved the gate is not overwritten.
    changed = s.scalars(
        update(ClarifyGate)
        .where(ClarifyGate.id == gate.id, ClarifyGate.state == "open", ClarifyGate.bound_digest == gate.bound_digest)
        .values(
            inputs_digest=now_inputs,
            bound_digest=rebound,
            **({"external_ref": None} if gate.channel_json is not None else {}),  # `channels.deliver` asks again
        )
        .returning(ClarifyGate.id)
        .execution_options(synchronize_session=False)
    ).first()
    if changed is None:
        s.rollback()
        raise ValueError("This question is no longer open for that answer.")
    # Every principal reply recorded so far answered the old question: none may be applied to the new one.
    s.execute(
        update(ClarifyReplyRow)
        .where(ClarifyReplyRow.gate_id == gate.id, ClarifyReplyRow.sender == "principal")
        .values(acted_on=True)
    )
    s.commit()
    raise ValueError(f"{INPUTS_CHANGED}: the staged files changed since this was asked, so it is asked again.")


def _start_execute_run(s: Session, asking: AgentRun, gate: ClarifyGate, action: ClarifyAction) -> AgentRun:
    """Queue the run that takes the approved action. It gets the original task and the action, not the transcript.

    It is a child of the asking run, so what it spends counts against the same tree budget. It cannot ask for another
    approval (`ask_user` off, `keel_tools` on so it keeps the built-ins it needs to act and finish): an approved action that wants a second yes is a new plan, and the asking run is the one
    that decides that. When the asking run is a pipeline stage, the execute run takes its place as the stage's attempt
    (same stage name, `pipelines.replace_attempt`), so the stage's outcome is what the approved action did and the
    pipeline does not wait on a run it no longer follows."""
    spec = engine.RunSpec.model_validate_json(asking.spec_json)
    nonce = secrets.token_hex(8)  # on both tags, so text inside the action cannot close the block early
    staged = "".join(f"\n  <path>{p}</path>" for p in action.staged_paths)
    message = (
        f"{spec.initial_user_message}\n\n"
        f"A person approved the action below (question {gate.id}, reply `approve`). Perform exactly this action, "
        "verify it, and finish. Do not do anything beyond it; if it cannot be done as written, say so and stop.\n"
        f'<approved_action nonce="{nonce}">\n  <operation>{action.operation}</operation>\n'
        f'  <target>{action.target}</target>\n  <steps>{action.steps}</steps>{staged}\n</approved_action nonce="{nonce}">'
    )
    execute = engine.create_run(
        s,
        spec.model_copy(update={"initial_user_message": message, "ask_user": False, "keel_tools": True}),
        parent_run_id=asking.id,
        pipeline_run_id=asking.pipeline_run_id,
        stage_name=asking.stage_name,
        resend_thinking=asking.resend_thinking,
        commit=False,
    )
    if asking.pipeline_run_id is not None:
        pipeline = s.get_one(PipelineRun, asking.pipeline_run_id, populate_existing=True)
        pipelines.replace_attempt(s, pipeline, asking, execute)
    return execute
