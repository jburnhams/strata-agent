"""Repeated-complaint bookkeeping shared by artifact readers.

The comparison is deliberately textual and negation-safe: it is a steer for an author spending turns on no progress,
not proof that a candidate is valid. The reader decides whether to re-ask; the engine only records the repeat and offers
its tool and model context again.
"""

import re
from collections.abc import Callable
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


LISTED_MAX, LISTED_CHARS = 8, 240  # what the author is shown of a reading's reasons, and so what its record keeps
_SCORE_LINE = re.compile(
    r"^structure score \d"
)  # how far the work is from passing, not what is wrong with it: it may rise and still be refused


def shown(reasons: list[str]) -> list[str]:
    return [r[:LISTED_CHARS] for r in reasons][:LISTED_MAX]


def listed_complaints(reasons: list[str]) -> list[str]:
    """The complaints among the reasons an author was shown."""
    return [c for r in shown(reasons) if not _SCORE_LINE.match(r) and (c := normalise_complaint(r))]


def complaints_of(
    passes: Callable[[dict[str, Any]], tuple[bool, list[str]]],
) -> Callable[[dict[str, Any]], list[str] | None]:
    """The complaints of a reader that lists its reasons (a round review, a story judge) rather than naming one worst part: each reason its
    `passes` gives for refusing, and no complaint when it passed. Not a list but None when it did not finish reading: that is a fault of the
    reading, which neither adds a complaint nor shows that an old one is gone."""

    def listed(verdict: dict[str, Any]) -> list[str] | None:
        if verdict.get("completed") is False:
            return None
        ok, reasons = passes(verdict)
        return [] if ok else listed_complaints(reasons)

    return listed


def recount(previous: list[tuple[str, int]], complaints: list[str]) -> list[tuple[str, int]]:
    """Each complaint with how many readings in a row it has now come back after its first: one that matches a complaint of the last reading
    goes on from that one's count, a new one starts at 0, and one that is gone is forgotten. An old complaint is matched once, exact words
    first, so two alike complaints do not both inherit the longer history."""
    left = list(previous)
    out: list[tuple[str, int]] = []
    for c in sorted(dict.fromkeys(complaints), key=lambda c: c not in [p for p, _ in previous]):
        hit = next((p for p in left if p[0] == c), None) or next((p for p in left if same_complaint(c, p[0])), None)
        if hit is not None:
            left.remove(hit)
        out.append((c, hit[1] + 1 if hit is not None else 0))
    return out
