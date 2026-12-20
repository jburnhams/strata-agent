"""Repeated-complaint bookkeeping shared by artifact readers.

The comparison is deliberately textual and negation-safe: it is a steer for an author spending turns on no progress,
not proof that a candidate is valid. The reader decides whether to re-ask; the engine only records the repeat and offers
its tool and model context again.
"""

import re
from difflib import SequenceMatcher
from typing import Any

REPEATS_RECONSIDER = 1  # the same complaint twice: ask once more, pointing at the old complaint
REPEATS_STALL = 2  # the same complaint three times: the author may stop blocked, never done
RECONSIDER = (
    "Your last verdict's complaint was: {finding!r}. The drawing may have changed since (or not). Look again at what is on the page "
    "now. Is that still broken, and does it rest on a line of the list? If you still say so, point to what is wrong in this picture "
    "in other words than before: where it is and what would fix it. If it is met, or it is not on the list, say good enough."
)

_NEGATIONS = frozenset({"not", "no", "never", "isn", "doesn", "don", "without", "cannot", "missing"})


def normalise_complaint(value: str) -> str:
    """Comparable words of a complaint. Pairwise ids often matter, so square brackets and underscores are kept."""
    return " ".join(re.sub(r"[^a-z0-9\[\]_ ]+", " ", value.lower()).split())


def same_complaint(a: str, b: str) -> bool:
    """The same words, or mostly (>=80%), without treating an added or removed negation as the same complaint."""
    if not a or not b:
        return False
    if a == b:
        return True
    wa, wb = a.split(), b.split()
    if (set(wa) & _NEGATIONS) != (set(wb) & _NEGATIONS):
        return False
    return SequenceMatcher(None, wa, wb).ratio() >= 0.8


def complaint_of(verdict: dict[str, Any]) -> str:
    """A drawing reader's current complaint, absent after good-enough or ungrounded feedback."""
    if verdict.get("done") == "yes":
        return ""
    if verdict.get("ignored_complaint"):
        return ""
    return normalise_complaint(f"{verdict.get('worst_element', '')} {verdict.get('worst_part', '')}")
