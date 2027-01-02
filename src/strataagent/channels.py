"""Gate channels: post a gate's question where a person will see it, and take their reply from there.

Design: agent-design `spec/keel/outputs.md` §7d (a gate has channels, each with the external ref its replies are matched
on), `medium.md` §5c (the suspension protocol is channel-agnostic: post, record the conversation reference, resume on
reply) and `formats.md` §5a (who may answer). One channel so far: a GitHub pull-request or issue conversation
(`RunSpec.channel`, `owner/repo#N`), reached through the review pipeline's client.

Who may answer is decided when a reply arrives, not when the question was posted (`principals.py`: the run's rules are
resolved then). A reply is classified from its author: `principal` (matches the rules) can answer the gate; `participant` (any other human)
is kept and handed over beside the principal's answer, never inside it; `automation` (a bot, this bot) is ignored. A
reply answers the question it was posted under: only comments made after the posted comment count, so a "yes" earlier in
the thread approves nothing here. `option_id` and `match` are harness assertions made from the text; the text itself
stays untrusted and goes through the same sanitising as an `@mention`.

After the gate closes, the outcome is posted back on the channel as a record (`mirror`), and replies that arrive on a
closed gate are still recorded (and resume nothing), so the thread and the gate agree.

Not here: a second channel type (Jira, chat, email)."""

import datetime as dt
import logging
from dataclasses import dataclass, field
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from strata_python.github import IssueComment
from strata_python.http import HttpError

from strataagent import clarify, engine
from strataagent.models import AgentRun, ClarifyGate, ClarifyReply
from strataagent.principals import NamedRule, PrincipalRule, TeamRule, describe
from strataagent.review import config as review_config
from strataagent.review.github import ReviewGitHub
from strataagent.review.mentions import sanitize_untrusted
from strataagent.review.outbound import rewrite_outbound

log = logging.getLogger(__name__)


MAX_REPLY_CHARS = 2000
MAX_READ_CHARS = (
    8000  # how much of a comment is sanitised at all: the hidden-markup scan is quadratic in the worst case
)
MARKER = "<!-- strata-"  # what the harness's own comments open with (the question, its outcome, review status)
CLOSED_REPLY_DAYS = 7  # replies to a closed gate are still recorded for this long, and resume nothing
_TRIM = " \t\r\n.!`'\"*"


@dataclass
class Allowed:
    """Who may answer a gate right now: logins (lower case) and teams (`org/slug`), resolved from its rules."""

    logins: set[str] = field(default_factory=lambda: set[str]())
    teams: list[str] = field(default_factory=lambda: list[str]())
    notes: list[str] = field(default_factory=lambda: list[str]())  # each rule in words, for the posted question

    def permits(self, gh: ReviewGitHub, login: str) -> bool:
        return login.lower() in self.logins or any(gh.is_team_member(t, login) for t in self.teams)


def _target(gate: ClarifyGate) -> tuple[str, int]:
    channel = engine.GateChannel.model_validate_json(cast(str, gate.channel_json))
    repo, _, number = channel.target.partition("#")
    return repo, int(number)


def _spec(s: Session, gate: ClarifyGate) -> engine.RunSpec:
    run = s.get_one(AgentRun, gate.run_id)
    return engine.RunSpec.model_validate_json(run.spec_json)


def resolve(
    gh: ReviewGitHub,
    repo: str,
    number: int,
    rules: list[PrincipalRule],
    cfg: review_config.ReviewConfig,
    requested_by: str,
) -> Allowed:
    """The people the rules name, as of now. A rule that names nobody (no assignee, an unreadable issue) adds nobody."""
    out = Allowed()
    issue: dict[str, Any] | None = None

    def read_issue() -> dict[str, Any]:
        nonlocal issue
        if issue is None:
            try:
                issue = gh.issue(repo, number)
            except HttpError as e:
                log.warning("could not read %s#%s to resolve who may answer: %s", repo, number, e)
                issue = {}
        return issue

    for rule in rules:
        if isinstance(rule, TeamRule):
            out.teams.append(rule.team)
        elif isinstance(rule, NamedRule):
            out.logins.add(rule.named.id.lower())
        elif rule == "principal":
            out.logins.update(a.lower() for a in (cfg.tag_allow or [repo.partition("/")[0]]) if a.strip())
        elif rule in ("requested_by", "trigger_owner"):
            out.logins.add(requested_by.lower())
        elif rule in ("pr_author", "issue_reporter"):
            login = cast(dict[str, Any], read_issue().get("user") or {}).get("login")
            if login:
                out.logins.add(str(login).lower())
        else:  # issue_assignee
            for a in cast(list[dict[str, Any]], read_issue().get("assignees") or []):
                if a.get("login"):
                    out.logins.add(str(a["login"]).lower())
        out.notes.append(describe(rule))
    return out


def gate_marker(gate: ClarifyGate) -> str:
    """Names this gate and this version of its question: asked again after its files changed, it is a new comment."""
    return f"<!-- strata-gate:{gate.id}:{gate.bound_digest[:8]} -->"


def render_question(gate: ClarifyGate, allowed: Allowed) -> tuple[str, list[str]]:
    # (the comment, the outbound rules that fired on it)
    """The comment that carries the question. It names who may answer, or says nobody can, so a gate is never silently
    unanswerable (`formats.md` §5a rule 1). Logins are written without `@`, so naming them pings nobody."""
    record = clarify.record_of(gate)
    lines = [gate_marker(gate), f"**{record.question}**"]
    if record.context:
        lines += ["", record.context]
    if record.action is not None:
        a = record.action
        lines += ["", f"Action: **{a.operation}** on **{a.target}**", "", a.steps]
        if a.staged_paths:
            lines += ["", "Files: " + ", ".join(f"`{p}`" for p in a.staged_paths)]
    if record.options:
        choices = ", ".join(f"`{o.id}` ({o.label})" for o in record.options)
        lines += ["", f"Reply with one of: {choices}. Any other reply is taken as a written answer."]
    else:
        lines += ["", "Reply to this comment with your answer."]
    names = sorted(allowed.logins) + [f"members of {t}" for t in allowed.teams]
    if names:
        lines += ["", "Only " + ", ".join(f"`{n}`" if n in allowed.logins else n for n in names) + " can answer here."]
    else:
        lines += [
            "",
            f"Nobody can answer here right now ({'; '.join(allowed.notes) or 'no rule names anyone'}). "
            "A reply on this thread will not resume the run: answer it on the run page.",
        ]
    lines += ["", f"This question expires {record.expires:%Y-%m-%d}."]
    text, changes = rewrite_outbound("\n".join(lines))
    return text, [r.kind for r in changes]


def _gates(s: Session, *where: Any) -> list[ClarifyGate]:
    return list(s.scalars(select(ClarifyGate).where(ClarifyGate.channel_json.is_not(None), *where)))


def deliver(s: Session, gh: ReviewGitHub, cfg: review_config.ReviewConfig) -> None:
    """Post every open gate's question that has not been posted. A failed post is tried again on the next pass."""
    for gate in _gates(s, ClarifyGate.state == "open", ClarifyGate.external_ref.is_(None)):
        repo, number = _target(gate)
        spec = _spec(s, gate)
        try:
            # A post GitHub accepted before the process stopped has no `external_ref`: find it by its marker rather than
            # post a second question, which would put a reply made in between before the stored ref and lose it.
            marker = gate_marker(gate)
            legacy = f"<!-- strata-gate:{gate.id} -->"  # the marker before it carried the digest
            posted = next(
                (c.id for c in gh.issue_comments(repo, number) if c.body.lstrip().startswith((marker, legacy))), None
            )
            allowed = resolve(gh, repo, number, clarify.rules_of(gate), cfg, spec.requested_by)
            question, rules = render_question(gate, allowed)
            if posted is None:
                posted = gh.post_issue_comment(repo, number, question)
            # Also for one found already posted: the stop that lost its ref lost this record with it.
            engine.record_outbound_rewrite(s, gate.run_id, "gate_question", rules)
            gate.external_ref = str(posted)
        except HttpError as e:
            log.warning("could not post question %s on %s#%s: %s", gate.id, repo, number, e)
            continue
        s.commit()


def match_option(text: str, record: clarify.ClarifyRecord) -> str | None:
    """The option a reply names exactly (its id or its label, ignoring case and trailing punctuation), else None."""
    exact = text.strip().lower()
    for option in record.options:  # the words as written first, so a label that ends in punctuation still matches
        if exact in (option.id.lower(), option.label.lower()):
            return option.id
    said = exact.strip(_TRIM)
    for option in record.options:
        if said in (option.id.lower(), option.label.lower().strip(_TRIM)):
            return option.id
    return None


def classify(comment: IssueComment, me: str, allowed: Allowed, gh: ReviewGitHub) -> clarify.ReplySender:
    # The token's own login is not enough to call a comment the agent's: with a person's token the owner's real replies
    # share it. The agent's comments are told apart by their opening marker instead (`is_ours`).
    if comment.author_type == "Bot" or comment.author.endswith("[bot]") or is_ours(comment):
        return "automation"
    return "principal" if allowed.permits(gh, comment.author) else "participant"


def is_ours(comment: IssueComment) -> bool:
    return comment.body.lstrip().startswith(MARKER)


def _parse(created: str) -> dt.datetime:
    return dt.datetime.fromisoformat(created.replace("Z", "+00:00")) if created else dt.datetime.now(dt.UTC)


def poll(s: Session, gh: ReviewGitHub, cfg: review_config.ReviewConfig) -> None:
    """Record the new replies on every posted gate, and let the first principal reply answer one that is still open.

    A gate closed in the last week is read too: what people say after it closed is kept beside it and resumes nothing
    (`formats.md` §5a rule 3)."""
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=CLOSED_REPLY_DAYS)
    for gate in _gates(
        s,
        ClarifyGate.external_ref.is_not(None),
        (ClarifyGate.state == "open") | (ClarifyGate.resolved > since),
    ):
        repo, number = _target(gate)
        spec = _spec(s, gate)
        try:
            comments = gh.issue_comments(repo, number)
            me = gh.whoami()
        except HttpError as e:
            log.warning("could not read replies to question %s on %s#%s: %s", gate.id, repo, number, e)
            continue
        record = clarify.record_of(gate)
        allowed = resolve(gh, repo, number, clarify.rules_of(gate), cfg, spec.requested_by)
        seen = set(s.scalars(select(ClarifyReply.ref).where(ClarifyReply.gate_id == gate.id)))
        after = int(cast(str, gate.external_ref))
        for c in sorted(comments, key=lambda c: c.id):
            if c.id <= after or str(c.id) in seen or is_ours(c) or c.id == int(gate.mirror_ref or 0):
                continue
            raw = c.body[:MAX_READ_CHARS]
            whole = sanitize_untrusted(raw).strip()
            if not whole:
                continue  # nothing is left once the hidden parts are stripped, so there is nothing to answer with
            text = whole[:MAX_REPLY_CHARS]
            # A choice is read from the whole reply: a long one that was cut can never count as a bare "approve".
            option = (
                match_option(whole, record) if len(c.body) <= MAX_READ_CHARS and len(whole) <= MAX_REPLY_CHARS else None
            )
            s.add(
                ClarifyReply(
                    gate_id=gate.id,
                    ref=str(c.id),
                    author=c.author,
                    sender=classify(c, me, allowed, gh),
                    text=text,
                    match="exact" if option else "none",
                    created=_parse(c.created_at),
                    option_id=option,
                    channel="github_pr",
                )
            )
        try:
            s.commit()
        except IntegrityError:  # another worker recorded the same comment first: its row stands
            s.rollback()
            continue
        if gate.state == "open":
            _answer(s, gate)


def _answer(s: Session, gate: ClarifyGate) -> None:
    """Answer the gate with its first principal reply that has not been acted on."""
    rows = list(s.scalars(select(ClarifyReply).where(ClarifyReply.gate_id == gate.id).order_by(ClarifyReply.id)))
    chosen = next((r for r in rows if r.sender == "principal" and not r.acted_on and (r.option_id or r.text)), None)
    if chosen is None:
        return
    others = [r for r in clarify.replies_of(s, gate.id) if r.sender == "participant"]
    try:
        body = clarify.ClarifyReply(
            bound_digest=gate.bound_digest,
            option_id=chosen.option_id,
            # An exact option is the whole answer; anything else is the person's own words.
            text=None if chosen.option_id else (chosen.text or None),
        )
        clarify.reply(s, gate.id, body, replied_by=chosen.author, others=others, source=chosen)
    except ValueError as e:  # pydantic's ValidationError is one too
        # The gate closed (expired, or answered on the run page) between the read and the answer: nothing to do.
        log.info("reply %s did not answer question %s: %s", chosen.ref, gate.id, e)
        s.rollback()


def outcome_text(record: clarify.ClarifyRecord) -> str:
    """The record of how a gate ended, for the thread."""
    if record.state == "expired":
        return "This question expired unanswered, so the run was stopped."
    if record.state == "cancelled":
        return "This question was cancelled by the owner, so the run was stopped."
    who = f"`{record.replied_by}`" if record.replied_by not in (None, "owner") else "the owner, on the run page"
    chosen = next((o.label for o in record.options if o.id == record.option_id), None)
    said = ". ".join(x for x in (chosen, record.answer) if x) or "answered"
    if record.execute_run_id is not None:
        return f"Approved by {who}. Run {record.execute_run_id} takes the action."
    return f"Answered by {who}: {said}. The run continues."


def mirror(s: Session, gh: ReviewGitHub) -> None:
    """Record each closed gate's outcome on its channel, once, so the thread shows what the run was told."""
    for gate in _gates(
        s, ClarifyGate.state != "open", ClarifyGate.external_ref.is_not(None), ClarifyGate.mirror_ref.is_(None)
    ):
        repo, number = _target(gate)
        text, changes = rewrite_outbound(
            f"<!-- strata-gate:{gate.id}:outcome -->\n{outcome_text(clarify.record_of(gate))}"
        )
        try:
            gate.mirror_ref = str(gh.post_issue_comment(repo, number, text))
            engine.record_outbound_rewrite(s, gate.run_id, "gate_outcome", [r.kind for r in changes])
        except HttpError as e:
            log.warning("could not record the outcome of question %s on %s#%s: %s", gate.id, repo, number, e)
            continue
        s.commit()


def sync(s: Session, gh: ReviewGitHub | None = None) -> None:
    """One pass: post what is unposted, read what has been said, record what was decided. Does nothing (and needs no
    token) when no gate with a channel is open or recently closed."""
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=CLOSED_REPLY_DAYS)
    waiting = s.scalar(
        select(ClarifyGate.id).where(
            ClarifyGate.channel_json.is_not(None),
            (ClarifyGate.state == "open") | (ClarifyGate.mirror_ref.is_(None) & (ClarifyGate.resolved > since)),
        )
    )
    if waiting is None:
        return
    try:
        cfg = review_config.load_config()
    except ValueError as e:
        # A wrong review.json must not stop the worker driving runs: say so, and leave the gates to the run page.
        log.warning("not syncing gate channels: review.json is not valid: %s", e)
        return
    client = gh or ReviewGitHub(user_agent="strata-agent-gates")
    deliver(s, client, cfg)
    poll(s, client, cfg)
    mirror(s, client)
