"""The second model for a diagram: which of two renders is closer to meeting the brief?

The same sub-agent pattern as the redraw judge (agent-design `spec/keel/tools-and-agents.md` §4h, and `redraw/judge.py`
which does the asking): it looks at PNGs the harness rendered, never at SVG, never sees the author's argument,
compares pairwise in both orders, answers `unverified` when the orders disagree, is a different model from the
author, and never ends the run. What differs is that it has **no reference picture**: the brief's requirements, and the
elements and positions the brief names, are its whole rubric, and it names the element id that most needs work."""

from strataagent.authoring.diagnostics import (
    RECONSIDER,
    REPEATS_RECONSIDER,
    REPEATS_STALL,
    normalise_complaint,
)
from strataagent.authoring.diagnostics import (
    same_complaint as same_finding,
)
from strataagent.redraw.judge import JudgeFailed, Judgement, judge_step, parse_verdict, settles, spend_note

REVIEW_TEMPLATE = "diagram.review"  # the reviewing judge's child runs (`review.py`); their cost is judge spend like the pairwise judge's

JUDGE_TEMPLATE = "diagram.judge"

JUDGE_PROMPT = """You judge a diagram. You are shown two drawings of the same brief, A then B. There is no reference picture:
the requirements you are given are what the drawing has to get right, and the shapes are named by id in square brackets.

Decide which of A and B is closer to meeting the requirements, looking as a person would: is each thing there, does it
look like what it is meant to be, is it in the right place and the right size, are the labels readable and spelt as
listed, is it clean and uncluttered. Answer "same" only when you honestly cannot tell them apart. Judge only what you
see; never assume a drawing is better because it has more in it or because it is B. A label you cannot read counts
against the drawing.
Then name what most needs work in the one that is closer: the requirement it breaks, and the id of the shape at fault
(worst_element, or an empty string when it is the picture as a whole), and say whether it is already good enough to
stop (every requirement is met and nothing large is still wrong).

Answer with one JSON object and nothing else:
{"closer": "A" | "B" | "same", "good_enough": "yes" | "no", "worst_part": "the requirement it breaks and how", "worst_element": "shape id or empty", "reason": "why, in two sentences at most"}"""

CITED_PROMPT = JUDGE_PROMPT.replace(
    "Answer with one JSON object and nothing else:",
    """Every complaint has to rest on the list. Before you say something needs work or that the drawing is not good enough to stop,
find the line of "What the picture has to get right" that it breaks and copy that line (or a clear part of it) word for word
into "citation". A thing that would only be nicer, a detail nobody asked for, or something the list does not mention is not a
complaint: if you cannot copy a line that is broken, good_enough is "yes" and worst_part and citation are empty strings.

Answer with one JSON object and nothing else:""",
).replace(
    '"worst_part": "the requirement it breaks and how",',
    '"worst_part": "the requirement it breaks and how, or empty", "citation": "the line copied from the list, or empty",',
)


def finding_key(j: Judgement) -> str:
    """The complaint of a verdict that is not good enough, as comparable words (empty when it is good enough or says nothing)."""
    if j.done != "no":
        return ""
    return normalise_complaint(f"{j.worst_element} {j.worst_part}")


__all__ = [
    "CITED_PROMPT",
    "JUDGE_PROMPT",
    "JUDGE_TEMPLATE",
    "RECONSIDER",
    "REPEATS_RECONSIDER",
    "REPEATS_STALL",
    "REVIEW_TEMPLATE",
    "JudgeFailed",
    "Judgement",
    "finding_key",
    "judge_step",
    "parse_verdict",
    "same_finding",
    "settles",
    "spend_note",
]
