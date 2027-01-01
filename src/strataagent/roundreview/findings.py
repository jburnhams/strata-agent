"""What a round review produces: findings about a kind of round, each tied to the round that shows it (or to the kind),
and the gate that decides a review may end (the sibling of `review/findings.py`, for rounds instead of lines)."""

from collections.abc import Mapping
from typing import Any, Literal, cast

from pydantic import Field, ValidationError
from strata_python.contracts import ApiModel

Severity = Literal["blocker", "major", "minor", "nit"]
Category = Literal[
    "wrong_answer",  # the keyed answer is not right, or a wrong tile is right
    "not_tap_only",  # needs timing, drawing, a ruler, precise dragging or speaking
    "ambiguous",  # more than one tile is defensible, or the question can be read two ways
    "gives_away",  # a trick gets the answer without the skill: picture, speech, position, a pattern in the options
    "level",  # too hard or too easy for its step, or steps that do not climb
    "skill",  # asks something other than the skill it is credited to, or leans on an uncredited skill
    "aids",  # the aids (heard, unaided, read aloud, hover) do not match the skill credited
    "speech",  # a said line that reads badly aloud, or a clip that does not say its line
    "visual",  # the board as drawn: cut off, overlapping, unreadable, the wrong picture
    "content",  # a wrong, odd or unsuitable word, picture, number or fact
    "feedback",  # what a tap says is wrong, unkind, misleading or gives nothing
    "distractors",  # wrong tiles that are silly, repetitive or never the slip a learner makes
    "variety",  # the sampled rounds repeat, or show a bias (the answer's position, the same words)
    "words",  # a fault in the word list itself (picture, name, category, level): carries a `word_change`
    "other",
]
WordChangeKind = Literal["picture", "alias", "category", "level", "remove", "add", "pair"]
Confidence = Literal["low", "medium", "high"]
KIND = "kind"  # a finding about the kind as a whole, not one round
MAX_FINDINGS = 30


class WordChange(ApiModel):
    """A change to Flashtap's word list a reviewer proposes (its docs/words.md): a person adopts it."""

    word: str = Field(min_length=1, description="The word's text as in the word table.")
    change: WordChangeKind
    detail: str = Field(min_length=3, description="What to change it to, or what to do (e.g. 'alias peanut, onset p').")


class Finding(ApiModel):
    round: str = Field(description="A round id, or 'kind' for the kind as a whole.")
    severity: Severity
    category: Category
    title: str = Field(min_length=3, max_length=140)
    body: str = Field(min_length=10)
    evidence: str = Field(min_length=5)
    confidence: Confidence = "medium"
    suggestion: str = ""
    word_change: WordChange | None = None


class RoundReport(ApiModel):
    summary: str
    findings: list[Finding] = Field(default_factory=lambda: cast(list[Finding], []))
    negative_steps: list[int] | None = None  # the steps that ask a negative question; None: a review that did not say


NEGATIVE_TILES = 3  # an odd-one-out of two things has two right answers
NEGATIVE_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {"type": "integer"},
    "description": "The steps (numbered as ListRounds does) whose question asks for the one that is NOT, is different or is "
    "wrong; an empty list when no step does.",
}


FINDINGS_SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": f"Up to {MAX_FINDINGS} findings, strongest first; an empty list when the kind is fine.",
    "items": {
        "type": "object",
        "properties": {
            "round": {"type": "string", "description": "A round id from ListRounds, or 'kind'."},
            "severity": {"type": "string", "enum": ["blocker", "major", "minor", "nit"]},
            "category": {"type": "string", "enum": list(Category.__args__)},  # pyright: ignore[reportAttributeAccessIssue]
            "title": {"type": "string", "description": "One line: what is wrong."},
            "body": {"type": "string", "description": "Why it is wrong and what a learner would meet, concretely."},
            "evidence": {
                "type": "string",
                "description": "What you saw, heard or tried: the tile, the line, the screenshot, the attempt, the curriculum text.",
            },
            "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
            "suggestion": {"type": "string", "description": "The fix, in a sentence (optional)."},
            "word_change": {
                "type": "object",
                "description": "For a fault in the word list (category 'words'): the change you propose to one word.",
                "properties": {
                    "word": {"type": "string", "description": "The word as the word table gives it."},
                    "change": {"type": "string", "enum": list(WordChangeKind.__args__)},  # pyright: ignore[reportAttributeAccessIssue]
                    "detail": {"type": "string", "description": "What to change it to, or what to do."},
                },
                "required": ["word", "change", "detail"],
            },
        },
        "required": ["round", "severity", "category", "title", "body", "evidence"],
    },
}


def parse(raw: object) -> tuple[list[Finding], list[str]]:
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], ["`findings` must be a list (an empty list when there is nothing to report)."]
    found: list[Finding] = []
    problems: list[str] = []
    for n, item in enumerate(cast(list[Any], raw), start=1):
        try:
            found.append(Finding.model_validate(item))
        except ValidationError as e:
            first = e.errors()[0]
            problems.append(f"finding {n}: {'.'.join(str(p) for p in first['loc'])}: {first['msg']}")
    return found, problems


def parse_negative(raw: object) -> tuple[list[int] | None, list[str]]:
    """The negative steps a review named, and what is wrong with how it named them."""
    if raw is None:
        return None, ["`negative_steps` is required: the steps that ask a negative question, or [] when none does."]
    if not isinstance(raw, list) or not all(
        isinstance(x, int) and not isinstance(x, bool) for x in cast(list[Any], raw)
    ):
        return None, [f"`negative_steps` is a list of step numbers, such as [2, 3] or [], not {raw!r}."]
    return sorted(set(cast(list[int], raw))), []


def negative_gate(args: dict[str, Any], *, tiles: Mapping[int, int], held_out: bool = False) -> list[str]:
    """What stops a review that marks negative steps and lets them break the two rules. `tiles` is the fewest tiles a
    sampled round of each step lays out (0 for a board with none)."""
    steps, problems = parse_negative(args.get("negative_steps"))
    if steps is None:
        return problems
    if unknown := [n for n in steps if n not in tiles]:
        problems.append(
            f"`negative_steps` names {unknown}, which no sampled round is at; the steps are {sorted(tiles)}."
        )
    holding = [f for f in parse(args.get("findings"))[0] if f.severity in ("blocker", "major")]
    if 0 in steps and not held_out and not any(f.category == "level" for f in holding):
        problems.append(
            "Step 0 is in `negative_steps`: a first step never asks for the one that is not or is different, so report it "
            "as a major finding in the category `level` (or leave step 0 out if its question is a positive one)."
        )
    few = [n for n in steps if 0 < tiles.get(n, 0) < NEGATIVE_TILES]
    if few and not any(f.category == "ambiguous" for f in holding):
        problems.append(
            f"Step {', '.join(map(str, few))} asks a negative question with fewer than {NEGATIVE_TILES} things: either could be "
            "the odd one, so report it as a major finding in the category `ambiguous`."
        )
    return problems


def gate(
    args: dict[str, Any],
    *,
    round_ids: set[str],
    untried: list[str],
    unseen: list[str],
    more: tuple[str, ...] | list[str] = (),
) -> list[str]:
    """Problems that stop `Complete(done)`: every round must have been tried blind and every screenshot looked at, and every
    finding must name a real round."""
    found, problems = parse(args.get("findings"))
    if "findings" not in args:
        problems.append("`findings` is required: pass [] when the kind has nothing to report.")
    if untried:
        problems.append(
            f"You have not tried every round: Attempt {', '.join(untried[:6])}{' ...' if len(untried) > 6 else ''}."
        )
    if unseen:
        problems.append(
            f"You have not looked at the screenshot of every round: Screenshot {', '.join(unseen[:6])}{' ...' if len(unseen) > 6 else ''}."
        )
    problems.extend(more)
    if len(found) > MAX_FINDINGS:
        problems.append(f"{len(found)} findings: report the {MAX_FINDINGS} strongest.")
    seen: set[tuple[str, str]] = set()
    for n, f in enumerate(found, start=1):
        if f.round != KIND and f.round not in round_ids:
            problems.append(f"finding {n}: {f.round!r} is no round of this kit (ListRounds) and not 'kind'.")
        key = (f.round, f.title.lower())
        if key in seen:
            problems.append(f"finding {n}: repeats an earlier finding on {f.round}.")
        seen.add(key)
    return problems
