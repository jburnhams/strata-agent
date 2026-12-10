"""Gate channels: post a gate's question where a person will see it, and take their reply from there.

Design: agent-design `spec/keel/outputs.md` §7d (a gate has channels, each with the external ref its replies are matched
on), `medium.md` §5c (the suspension protocol is channel-agnostic: post, record the conversation reference, resume on
reply) and `formats.md` §5a (who may answer). One channel so far: a GitHub pull-request or issue conversation
(`RunSpec.channel`, `owner/repo#N`), reached through the review pipeline's client.

Who may answer is decided when a reply arrives, not when the question was posted. A reply is classified from its author:
`principal` (the review `tag_allow` list, else the repository owner) can answer the gate; `participant` (any other human)
is kept and handed over beside the principal's answer, never inside it; `automation` (a bot, this bot) is ignored. A
reply answers the question it was posted under: only comments made after the posted comment count, so a "yes" earlier in
the thread approves nothing here. `option_id` and `match` are harness assertions made from the text; the text itself
stays untrusted and goes through the same sanitising as an `@mention`.

Not here: a second channel type, mirroring the answer back as a record, `answerable_by` queries across gates,
principal sets other than the allowlist."""

import datetime as dt
import logging
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.github import IssueComment
from strata_python.http import HttpError

from strataagent import clarify, engine
from strataagent.models import ClarifyGate, ClarifyReply
from strataagent.review import config as review_config
from strataagent.review.github import ReviewGitHub
from strataagent.review.mentions import is_authorised_tagger, sanitize_untrusted
from strataagent.review.outbound import rewrite_outbound

log = logging.getLogger(__name__)

MAX_REPLY_CHARS = 2000
_TRIM = " \t\r\n.!`'\"*"


def _target(gate: ClarifyGate) -> tuple[str, int]:
    channel = engine.GateChannel.model_validate_json(cast(str, gate.channel_json))
    repo, _, number = channel.target.partition("#")
    return repo, int(number)


def principals(repo: str, cfg: review_config.ReviewConfig) -> list[str]:
    """Who may answer on `repo`: the review's `tag_allow`, else the repository owner."""
    return [a.strip() for a in cfg.tag_allow if a.strip()] or [repo.partition("/")[0]]


def render_question(gate: ClarifyGate, repo: str, cfg: review_config.ReviewConfig) -> str:
    """The comment that carries the question. It names who may answer (or says nobody can), so a gate is never silently
    unanswerable (`formats.md` §5a rule 1). Logins are written without `@`, so naming them pings nobody."""
    record = clarify.record_of(gate)
    lines = [f"<!-- strata-gate:{gate.id} -->", f"**{record.question}**"]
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
    who = principals(repo, cfg)
    lines += [
        "",
        "Only "
        + ", ".join(f"`{p}`" for p in who)
        + f" can answer here. This question expires {record.expires:%Y-%m-%d}.",
    ]
    text, _ = rewrite_outbound("\n".join(lines))
    return text


def deliver(s: Session, gh: ReviewGitHub, cfg: review_config.ReviewConfig) -> None:
    """Post every open gate's question that has not been posted. A failed post is tried again on the next pass."""
    gates = s.scalars(
        select(ClarifyGate).where(
            ClarifyGate.state == "open", ClarifyGate.channel_json.is_not(None), ClarifyGate.external_ref.is_(None)
        )
    )
    for gate in list(gates):
        repo, number = _target(gate)
        try:
            gate.external_ref = str(gh.post_issue_comment(repo, number, render_question(gate, repo, cfg)))
        except HttpError as e:
            log.warning("could not post question %s on %s#%s: %s", gate.id, repo, number, e)
            continue
        s.commit()


def match_option(text: str, record: clarify.ClarifyRecord) -> str | None:
    """The option a reply names exactly (its id or its label, ignoring case and trailing punctuation), else None."""
    said = text.strip().strip(_TRIM).lower()
    for option in record.options:
        if said in (option.id.lower(), option.label.lower()):
            return option.id
    return None


def classify(comment: IssueComment, repo: str, me: str, cfg: review_config.ReviewConfig) -> clarify.ReplySender:
    if comment.author_type == "Bot" or comment.author.endswith("[bot]") or comment.author == me:
        return "automation"
    allowed = is_authorised_tagger(comment.author, comment.author_type, repo, bot_logins={me}, tag_allow=cfg.tag_allow)
    return "principal" if allowed else "participant"


def _parse(created: str) -> dt.datetime:
    return dt.datetime.fromisoformat(created.replace("Z", "+00:00")) if created else dt.datetime.now(dt.UTC)


def poll(s: Session, gh: ReviewGitHub, cfg: review_config.ReviewConfig) -> None:
    """Record the new replies on every posted open gate, and let the first principal reply answer it."""
    gates = s.scalars(
        select(ClarifyGate).where(
            ClarifyGate.state == "open", ClarifyGate.channel_json.is_not(None), ClarifyGate.external_ref.is_not(None)
        )
    )
    for gate in list(gates):
        repo, number = _target(gate)
        try:
            comments = gh.issue_comments(repo, number)
            me = gh.whoami()
        except HttpError as e:
            log.warning("could not read replies to question %s on %s#%s: %s", gate.id, repo, number, e)
            continue
        record = clarify.record_of(gate)
        seen = set(s.scalars(select(ClarifyReply.ref).where(ClarifyReply.gate_id == gate.id)))
        after = int(cast(str, gate.external_ref))
        for c in sorted(comments, key=lambda c: c.id):
            if c.id <= after or str(c.id) in seen or c.author == me:
                continue
            text = sanitize_untrusted(c.body).strip()[:MAX_REPLY_CHARS]
            if not text:
                continue  # nothing is left once the hidden parts are stripped, so there is nothing to answer with
            option = match_option(text, record)
            s.add(
                ClarifyReply(
                    gate_id=gate.id,
                    ref=str(c.id),
                    author=c.author,
                    sender=classify(c, repo, me, cfg),
                    text=text,
                    match="exact" if option else "none",
                    created=_parse(c.created_at),
                    option_id=option,
                )
            )
        s.commit()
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
        clarify.reply(s, gate.id, body, replied_by=chosen.author, others=others)
    except ValueError as e:  # pydantic's ValidationError is one too
        # The gate closed (expired, or answered on the run page) between the read and the answer: nothing to do.
        log.info("reply %s did not answer question %s: %s", chosen.ref, gate.id, e)
        s.rollback()
        return
    chosen.acted_on = True
    s.commit()


def sync(s: Session, gh: ReviewGitHub | None = None) -> None:
    """One pass: post what is unposted, then read what has been said. Does nothing (and needs no token) when no open
    gate has a channel."""
    waiting = s.scalar(select(ClarifyGate.id).where(ClarifyGate.state == "open", ClarifyGate.channel_json.is_not(None)))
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
