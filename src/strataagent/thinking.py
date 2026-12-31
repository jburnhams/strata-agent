"""A model's thinking, sent back to it on the next turns of a run (docs/thinking.md).

Every run sends it back wherever the model returns it (agent-design `spec/tools.md`, rule 2; the half-and-half trial ended on 2026-12-31).

strata-models returns the thinking behind an answer as one opaque field on the assistant message and gives it back to the vendor when the message comes
with it. Thinking belongs to the exact request it was an answer to: Claude's newest models refuse (400) a history in which the system prompt, the tools
or a message before a thinking block changed. A run's history does change (compaction, one-turn images, a follow-up run with other tools), so each
answer that is kept with its thinking also keeps a hash of what the model had read, and thinking whose hash no longer fits is dropped.

When it does not fit, everything up to that turn goes, not only that turn: the vendor's rule is that the oldest thinking may be left out but none from the
middle. It is removed from the run's state, so it cannot come back when a later change happens to undo the first."""

import hashlib
import json
from typing import Any

FIELD = "reasoning_state"  # strata-models' name for it (its docs/reasoning.md)
PREFIX = "reasoning_prefix"  # ours, on a stored assistant message: the hash of what the model had read. Never sent.
OWN = frozenset({FIELD, PREFIX})


def _bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, default=str).encode()


def prefixes(system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]]) -> list[str]:
    """For each message the hash of everything before it, and last the hash of the whole request. Thinking itself is not counted: leaving out the
    oldest is allowed, and must not make the rest look changed."""
    seen = hashlib.sha256(_bytes([system, tools]))
    out = [seen.hexdigest()]
    for m in messages:
        seen.update(_bytes({k: v for k, v in m.items() if k not in OWN}))
        out.append(seen.hexdigest())
    return out


def drop(message: dict[str, Any]) -> None:
    """Take the thinking, and the hash kept with it, off a stored message."""
    message.pop(FIELD, None)
    message.pop(PREFIX, None)


def refit(
    stored: list[dict[str, Any]], sent: list[dict[str, Any]], system: str, tools: list[dict[str, Any]]
) -> tuple[str, int]:
    """Drop the thinking that no longer fits from `stored` (the run's own messages) and `sent` (the same ones, as the request holds them). Returns the hash an answer to this request is kept with, and how many turns still carry thinking."""
    at = prefixes(system, tools, sent)
    held = [i for i, m in enumerate(stored) if FIELD in m]
    stale = [i for i in held if stored[i].get(PREFIX) != at[i]]
    last = stale[-1] if stale else -1
    for i in held:
        if i <= last:
            drop(stored[i])
            sent[i].pop(FIELD, None)
    return at[-1], sum(i > last for i in held)
