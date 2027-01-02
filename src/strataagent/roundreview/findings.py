"""What a round review produces: findings about a kind of round, each tied to the round that shows it (or to the kind),
and the gate that decides a review may end (the sibling of `review/findings.py`, for rounds instead of lines)."""

from collections.abc import Mapping
from typing import Any, Literal, cast

from pydantic import Field, ValidationError
from strata_python.contracts import ApiModel

from strataagent import streaks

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
AnswersBy = Literal["choice", "placing", "one_entry", "several_entries"]
Confidence = Literal["low", "medium", "high"]
KIND = "kind"  # a finding about the kind as a whole, not one round
MAX_FINDINGS = 30
HOLDS = ("blocker", "major")  # the severities Flashtap withdraws a round for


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
    too_hard: bool | None = None  # asks more than a learner of its step or school year manages; None: not said
    steps: list[int] | None = None  # for the kind: the steps it is about; None or empty: all of them
    word_change: WordChange | None = None


class RoundReport(ApiModel):
    summary: str
    findings: list[Finding] = Field(default_factory=lambda: cast(list[Finding], []))
    negative_steps: list[int] | None = None  # the steps that ask a negative question; None: a review that did not say
    level_check: list["StepLevel"] = Field(default_factory=lambda: cast(list[StepLevel], []))
    year_check: "YearCheck | None" = None
    picture_check: dict[str, list[str]] = Field(default_factory=dict[str, list[str]])  # each picture, and what it shows


class StepLevel(ApiModel):
    """What a reviewer says of one step for a learner who has just reached it."""

    step: int
    does: str = Field(min_length=3)
    answers_by: AnswersBy
    must_read: str = ""
    manages: bool
    why: str = Field(min_length=3)


LEVEL_SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": "One entry for every step with a round in the kit: whether a learner who has just reached it can do it.",
    "items": {
        "type": "object",
        "properties": {
            "step": {"type": "integer"},
            "does": {
                "type": "string",
                "description": "Everything a learner must do in one round, counted: 'matches 4 halves to 4 shapes'.",
            },
            "answers_by": {
                "type": "string",
                "enum": list(AnswersBy.__args__),  # pyright: ignore[reportAttributeAccessIssue]
                "description": "How an answer is given: one tap on one of a few things (choice), moving or sorting things already "
                "there (placing), one number or word put in (one_entry), or more than one (several_entries). Keys or a number line "
                "on the screen are still an entry.",
            },
            "must_read": {
                "type": "string",
                "description": "The printed words a learner must read to answer, that are not said before they answer (read out, or on mouse over) and that no "
                "picture shows; empty when there are none, or when reading them is the skill.",
            },
            "manages": {
                "type": "boolean",
                "description": "Whether a learner who can only do the step before (for the first step: only the skills this one "
                "needs) would usually get it right.",
            },
            "why": {
                "type": "string",
                "description": "What is new since the step before, and why that is or is not too much.",
            },
        },
        "required": ["step", "does", "answers_by", "must_read", "manages", "why"],
    },
}


class YearCheck(ApiModel):
    """Whether the round is how a learner of its school year would be asked its skill."""

    in_class: str = Field(min_length=10)
    fits: bool
    unfit_steps: list[int] = Field(default_factory=list[int])
    why: str = Field(min_length=10)
    instead: str = ""
    smallest_start: str = ""
    starts_there: bool | None = (
        None  # None: not asked, as a second form or a kind that follows another has no first meeting
    )


YEAR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": "Whether this round is a fitting way to test this skill with a learner of the school year it is FOR.",
    "properties": {
        "in_class": {
            "type": "string",
            "description": "Said before judging the round: how a good teacher of that year checks this skill, with what things, numbers and words.",
        },
        "fits": {"type": "boolean", "description": "Whether every step asks the skill in a way that suits that year."},
        "unfit_steps": {"type": "array", "items": {"type": "integer"}, "description": "The steps that do not."},
        "why": {
            "type": "string",
            "description": "Where the round is like that, and where it asks for more or for something else.",
        },
        "instead": {
            "type": "string",
            "description": "When it does not fit: the round that would test the same skill at that year.",
        },
        "smallest_start": {
            "type": "string",
            "description": "The smallest, easiest possible way to introduce this topic to a child: one thing to look at, one tap.",
        },
        "starts_there": {"type": "boolean", "description": "Whether step 0 is that, or as small."},
    },
    "required": ["in_class", "fits", "why", "smallest_start", "starts_there"],
}


def parse_year(raw: object) -> tuple[YearCheck | None, list[str]]:
    if not isinstance(raw, dict):
        return None, ["`year_check` is required: whether the round suits a learner of the school year it is for."]
    try:
        return YearCheck.model_validate(raw), []
    except ValidationError as e:
        streaks.note_invalid(e, "year_check")
        return None, [f"year_check: {w}" for w in wrongs(e)]


def year_gate(args: dict[str, Any], *, starts: bool = True, counted: list[Finding] | None = None) -> list[str]:
    """What stops a review that says a round does not suit its school year, or does not start small enough, and reports
    nothing that would hold it back. `starts`: step 0 is where a learner meets the skill."""
    said, problems = parse_year(args.get("year_check"))
    if said is None:
        return problems
    reported = [*parse(args.get("findings"))[0], *(counted or [])]
    held = {f.category for f in reported if f.severity in ("blocker", "major")}
    if not said.fits or said.unfit_steps:
        if not said.instead.strip():
            problems.append(
                "`year_check` says the round does not fit: say in `instead` what would test the skill at that year."
            )
        if not held & {"level", "skill", "aids"}:
            problems.append(
                "You say the round does not suit the school year it is for: report it as a major finding in `level` (too much "
                "for that year) or `skill` (not a way to test the skill)."
            )
    if starts:
        if not said.smallest_start.strip() or said.starts_there is None:
            problems.append(
                "`year_check` needs `smallest_start`, the smallest and easiest possible way to introduce this topic to a child, "
                "and `starts_there`, whether step 0 is that."
            )
        elif not said.starts_there and not held & {"level", "aids"}:
            problems.append(
                "You say step 0 is not the smallest way to introduce the topic: report it as a major finding in `level`."
            )
    return problems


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
            "too_hard": {
                "type": "boolean",
                "description": "Whether this says the round asks more than a learner who has just reached the step, or of its "
                "school year, manages. Needed on every `level` finding. Such a finding is major whatever you call it, and its "
                "rounds are withdrawn.",
            },
            "steps": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "For a finding on 'kind': the steps it is about, so that only their rounds are withdrawn for it. "
                "Needed on a `level` finding on 'kind', even when it is every step; any other may leave it out when it is.",
            },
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
        streaks.note_shape("findings")
        return [], ["`findings` must be a list (an empty list when there is nothing to report)."]
    found: list[Finding] = []
    problems: list[str] = []
    for n, item in enumerate(cast(list[Any], raw), start=1):
        try:
            found.append(Finding.model_validate(item))
        except ValidationError as e:
            streaks.note_invalid(e, "findings", "*")
            problems += [f"finding {n}: {w}" for w in wrongs(e)]
    return found, problems


def parse_negative(raw: object) -> tuple[list[int] | None, list[str]]:
    """The negative steps a review named, and what is wrong with how it named them."""
    if raw is None:
        return None, ["`negative_steps` is required: the steps that ask a negative question, or [] when none does."]
    if not isinstance(raw, list) or not all(
        isinstance(x, int) and not isinstance(x, bool) for x in cast(list[Any], raw)
    ):
        streaks.note_shape("negative_steps")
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


def wrongs(e: ValidationError) -> list[str]:
    """Every field an entry has wrong: told one at a time, a reviewer was refused nine times before it ended."""
    return [f"{'.'.join(str(p) for p in x['loc'])}: {x['msg']}" for x in e.errors()]


def parse_level(raw: object) -> tuple[list[StepLevel], list[str]]:
    """What a review says of each step, and what is wrong with how it says it."""
    if not isinstance(raw, list):
        streaks.note_shape("level_check")
        return [], [
            "`level_check` is required: one entry for each step, on whether a learner who just reached it manages."
        ]
    out: list[StepLevel] = []
    problems: list[str] = []
    for n, item in enumerate(cast(list[Any], raw), start=1):
        try:
            out.append(StepLevel.model_validate(item))
        except ValidationError as e:
            streaks.note_invalid(e, "level_check", "*")
            problems += [f"level_check {n}: {w}" for w in wrongs(e)]
    return out, problems


def level_gate(
    args: dict[str, Any],
    *,
    steps: set[int],
    reading: bool = False,
    starts: bool = True,
    counted: list[Finding] | None = None,
) -> list[str]:
    """What stops a review that passes over a step's level, or says a learner would not manage it and reports nothing.
    `reading`: the kind's skill is reading, so words to read are its point. `starts`: step 0 is where a learner meets
    the skill (not a second form, nor a kind that follows an easier one). `counted`: findings already made by code."""
    checks, problems = parse_level(args.get("level_check"))
    if problems:
        return problems
    if missing := sorted(steps - {c.step for c in checks}):
        problems.append(f"`level_check` says nothing of step {', '.join(map(str, missing))}.")
    reported = [*parse(args.get("findings"))[0], *(counted or [])]
    if any(f.severity in ("blocker", "major") and f.category in ("level", "aids") for f in reported):
        return problems
    by = {c.step: c.answers_by for c in checks}
    if starts and by.get(0) in ("one_entry", "several_entries"):
        problems.append(
            "Step 0 takes an entry: a first step is multiple choice, so report it as a major finding in the category `level`."
        )
    if starts and by.get(1) == "several_entries":
        problems.append(
            "Step 1 takes several entries: those come only on later steps, after multiple choice and a single entry, so report it "
            "as a major finding in the category `level`."
        )
    if hard := [c.step for c in checks if not c.manages]:
        problems.append(
            f"You say a learner would not manage step {', '.join(map(str, hard))}: report it as a major finding in the category "
            "`level`."
        )
    if unread := [c.step for c in checks if c.must_read.strip() and not reading]:
        problems.append(
            f"You say step {', '.join(map(str, unread))} needs words read that nobody says, and reading is not the skill: report "
            "it as a major finding in the category `level`, or leave `must_read` empty if a learner can answer without them."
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
        if f.category == "level" and f.severity not in HOLDS and f.too_hard is None:
            problems.append(
                f"finding {n}: say `too_hard`: true when it asks more than the learner manages, false when it is too easy or "
                "too like its neighbour."
            )
        if f.category == "level" and f.round == KIND and not f.steps:
            problems.append(
                f"finding {n}: say in `steps` which steps it is about (each one, if it is all): a major finding on 'kind' "
                "withdraws tonight's rounds of those steps, and only those."
            )
    return problems


def withdraw_too_hard(
    found: list[Finding],
    levels: list[StepLevel],
    year: YearCheck | None,
    *,
    steps: Mapping[str, int],
    reading: bool = False,
    counted: list[Finding] | None = None,
) -> list[Finding]:
    """`found`, with every round the review calls too hard held by a major finding, so that Flashtap withdraws it.

    The owner, 2027-01-02, asked whether such rounds should come out of play: all of them, opinion or not. Two ways
    were left for one to be played: a finding that said so and was called minor, and a step said to be too hard whose
    other rounds had no finding, since one major on one round satisfied the gates. `steps` is each round's step."""
    out = [f.model_copy(update={"severity": "major"}) if f.too_hard and f.severity not in HOLDS else f for f in found]
    why = {
        c.step: f"{c.does}: {c.why}" for c in levels if not c.manages or (c.must_read.strip() and not reading)
    }  # a step's own reason is closer to the round than the year's
    if year is not None and (not year.fits or year.unfit_steps):
        for step in year.unfit_steps or sorted(set(steps.values())):
            why.setdefault(step, year.why)
    holding = [f for f in [*out, *(counted or [])] if f.severity in HOLDS]
    held = {f.round for f in holding}
    for f in holding:  # a finding on the kind holds the rounds of the steps it is about
        if f.round == KIND:
            held |= {rid for rid, step in steps.items() if not f.steps or step in f.steps}
    return [
        *out,
        *(
            Finding(
                round=rid,
                severity="major",
                category="level",
                title=f"Step {step} is too hard for its learner",
                body=f"The review says this step asks too much. {why[step]}",
                evidence="The review's own answer for this step (`level_check` or `year_check`).",
                suggestion=year.instead if year else "",
                too_hard=True,
            )
            for rid, step in steps.items()
            if step in why and rid not in held
        ),
    ]
