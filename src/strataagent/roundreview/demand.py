"""What a round asks a learner to hold, counted by code from the kit: how many answers they give, how large the numbers
are, and whether only a printed name tells two things apart.

Reviewers passed rounds that were far too hard for a first meeting (the owner, 2027-01-01): eight numbers to 50 to sort
at the second step, and "how many are between Hal and Ann?" over five identical people. A reviewer judges each round on
its own and a model that reads everything does not notice that a learner cannot, so these are counted here, shown to the
reviewer, and reported as major findings whether or not the reviewer agrees. The rules are deliberately few and only for
what is plainly too much: the rest is the reviewer's, who must answer for each step (`findings.level_gate`)."""

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from statistics import median
from typing import Any, cast

from strataagent.roundreview import findings as fnd
from strataagent.roundreview.kit import Json, Kit, seen_by_browser

FIRST_ANSWERS = 4  # the most answers one round of a first step may want: an order of four, a match of four
SECOND_ANSWERS = (
    6  # the same for the step after it. A made round's kit may hold that step alone, with no first to compare
)
JUMP_ANSWERS = 3  # the most more answers one step may want than the step before it
READS_FROM = 1.3  # the band from which a learner is taken to read a short name unaided (`L1.3`)
# The largest number a first step of a maths kind may use, up to and including each band.
FIRST_NUMBER = ((0.4, 10), (1.1, 20))

# What tells two drawn things apart. Where a thing stands is not what it looks like.
LOOKS = (
    "kind",
    "picture",
    "token",
    "shape",
    "colour",
    "pattern",
    "size",
    "facing",
    "tags",
    "drawing",
    "image",
    "count",
)
NAMES = ("name", "word", "label")


@dataclass(frozen=True)
class Demand:
    round: str
    step: int
    answers: int  # how many things a learner gives, places or sorts
    largest: int | None  # the largest number in the question, on the tiles or in what is to be sorted
    alike: tuple[str, ...]  # names printed under things drawn the same


def _given(value: Any) -> int:
    """How many things an answer gives. Each entry of a list is one, whatever it is made of (a whole number sentence, a
    piece with its place); a list of one list is that list."""
    if isinstance(value, Mapping):
        return sum(_given(v) for k, v in cast("Mapping[str, Any]", value).items() if k != "events")
    if isinstance(value, list):
        items = cast("list[Any]", value)
        return _given(items[0]) if len(items) == 1 and isinstance(items[0], list) else len(items)
    return 0 if value is None or value == "" else 1


def _answers(r: Mapping[str, Any]) -> int:
    key = cast(Json, r.get("key") or {})
    if key.get("kind") == "place":
        return sum(int(p.get("holds") or 0) for p in cast("list[Json]", key.get("places") or []))
    return max(1, _given(key.get("example")))


def _numbers(r: Mapping[str, Any]) -> Iterator[int]:
    """Numbers a learner reads or is told: not positions, sizes or times, which the board's data is full of."""
    b = cast(Json, r.get("blind") or {})
    texts = [b.get("prompt"), b.get("say"), *cast("list[Any]", b.get("lead") or [])]
    for part in ("options", "pieces"):
        texts += [t.get("word") for t in cast("list[Json]", b.get(part) or [])]
    for text in texts:
        yield from (int(n) for n in re.findall(r"(?<![\w.,:/])\d{1,6}(?![\w:/]|[.,]\d)", str(text or "")))
    values = cast(Json, b.get("stimulus") or {}).get("values")
    if isinstance(values, list):
        yield from (v for v in cast("list[Any]", values) if isinstance(v, int) and not isinstance(v, bool))


def _alike(value: Any) -> Iterator[str]:
    """The names in any list of named things where two or more are drawn the same."""
    if isinstance(value, Mapping):
        for v in cast("Mapping[str, Any]", value).values():
            yield from _alike(v)
    if not isinstance(value, list):
        return
    items = cast("list[Any]", value)
    looks: dict[str, list[str]] = {}
    for x in items:
        yield from _alike(x)
        if not isinstance(x, Mapping):
            continue
        thing = cast("Mapping[str, Any]", x)
        name = next((str(thing[k]) for k in NAMES if thing.get(k)), "")
        look = {k: thing[k] for k in LOOKS if thing.get(k)}
        # A thing with no look of its own is a word tile or a place, drawn as its text: that is another matter.
        if (
            look
            and len(name) > 1
            and name.isalpha()
            and name.casefold() not in {str(v).casefold() for v in look.values()}
        ):
            looks.setdefault(repr(look), []).append(name)
    for names in looks.values():
        if len(set(names)) > 1:
            yield from names


def of(r: Mapping[str, Any]) -> Demand:
    stimulus = cast(Json, r.get("blind") or {}).get("stimulus")
    return Demand(
        round=str(r["id"]),
        step=int(r.get("level") or 0),
        answers=_answers(r),
        largest=max(_numbers(r), default=None),
        alike=tuple(dict.fromkeys(_alike(stimulus))),
    )


def band(kind: Mapping[str, Any]) -> float | None:
    """The kind's band as a number (`L1.2` is 1.2); None for a kit that does not say."""
    found = re.fullmatch(r"L(\d+\.\d+)", str(cast(Json, kind.get("band") or {}).get("id") or ""))
    return float(found[1]) if found else None


def _primary(kind: Mapping[str, Any]) -> str:
    """What the kind is credited with, as text to tell a subject from."""
    skills = [s for s in cast("list[Json]", kind.get("skills") or []) if s.get("role") == "primary"]
    return " ".join(str(s.get(k) or "") for s in skills for k in ("id", "domain", "strand")).casefold()


def asks_reading(kind: Mapping[str, Any]) -> bool:
    """Whether reading is what the kind is for, so that print nobody reads out is the point of it. Not all English is:
    `english.oral...` is listening and talk, and grammar is asked of learners who may still have a sentence read to them."""
    return bool(re.search(r"reading|phonics|spelling|transcription|comprehension|literacy", _primary(kind)))


def starts(kind: Mapping[str, Any]) -> bool:
    """Whether its first step is where a learner meets the skill: a second form, or a kind that `follows` an easier one of
    the same skill, is met by a learner who has it."""
    return not (kind.get("held_out") or kind.get("follows"))


def boards(kit: Kit) -> dict[str, tuple[int, bool]]:
    """What the browser saw of each round (`render-report.json`): how many boxes to type in, and whether there are keys on
    the screen for them. Empty for a kit whose screenshots did not say."""
    out: dict[str, tuple[int, bool]] = {}
    for rid, r in seen_by_browser(kit).items():
        if isinstance(r.get("board"), dict):
            b = cast(Json, r["board"])
            out[rid] = (int(b.get("boxes") or 0), bool(b.get("keys")))
    return out


def _entries(kit: Kit) -> list[fnd.Finding]:
    """Rounds a mouse cannot do, and steps that ask for entries too soon."""
    seen = boards(kit)
    out = [
        _finding(
            rid, "Needs a keyboard", "The board has a box to type in and no keys on the screen, so it cannot be done with a mouse.",
            f"{boxes} box(es), no number line, number pad or keyboard drawn.", "Draw keys or a number line, or offer choices.",
            category="not_tap_only",
        )
        for rid, (boxes, keys) in seen.items()
        if boxes and not keys
    ]  # fmt: skip
    if not starts(kit.kind):
        return out
    most: dict[int, int] = {}
    for r in kit.rounds:
        step = int(r.get("level") or 0)
        most[step] = max(most.get(step, 0), seen.get(str(r["id"]), (0, True))[0])
    if most.get(0):
        out.append(
            _finding(
                fnd.KIND, "The first step is not multiple choice",
                "A learner meeting this must put an answer in, with nothing to choose from.",
                f"step 0 has {most[0]} box(es) to fill.", "Start with a few answers to choose from, then a single entry.",
            )
        )  # fmt: skip
    if most.get(1, 0) > 1:
        out.append(
            _finding(
                fnd.KIND, "The second step takes several entries",
                "Several answers put in by hand in one round belong on later steps, after a single entry.",
                f"step 1 has {most[1]} boxes to fill.", "Ask for one entry here, and several later.",
            )
        )  # fmt: skip
    return out


def _finding(
    where: str, title: str, body: str, evidence: str, suggestion: str, category: fnd.Category = "level"
) -> fnd.Finding:
    return fnd.Finding(
        round=where, severity="major", category=category, title=title, body=body,
        evidence=f"Counted from the kit: {evidence}", confidence="high", suggestion=suggestion,
    )  # fmt: skip


def _unsaid(kit: Kit, d: Demand) -> bool:
    """Whether some name that tells the things apart is in no line the round says."""
    said = " ".join(str(s.get("line")) for s in cast("list[Json]", (kit.round(d.round) or {}).get("said") or []))
    return not {n.casefold() for n in d.alike} <= set(re.findall(r"[a-z]+", said.casefold()))


def findings(kit: Kit) -> list[fnd.Finding]:
    """What is plainly too much, as major findings."""
    demands = [of(r) for r in kit.rounds]
    at = band(kit.kind)
    out = _entries(kit)
    if not asks_reading(kit.kind) and (at is None or at < READS_FROM):
        out += [
            _finding(
                d.round,
                "Only printed names tell the things apart",
                f"{', '.join(d.alike)} are drawn the same, so a learner who cannot read the names cannot answer, and reading "
                "is not what this round is for." + (" Nothing says the names aloud." if _unsaid(kit, d) else ""),
                f"{len(d.alike)} named things share one picture.",
                "Draw things a learner can tell apart without reading, such as different animals.",
            )
            for d in demands
            if d.alike
        ]
    steps = summary(demands)
    first = steps.get(0)
    if first and starts(kit.kind):
        largest = first[1]
        answers = _most(demands, 0)  # the most of any round, not the usual: each round is somebody's first
        if answers > FIRST_ANSWERS:
            out.append(
                _finding(
                    fnd.KIND, "The first step asks for too many answers",
                    f"A learner meeting this for the first time must get {answers} things right in one round.",
                    f"step 0 wants {answers} answers; a first step has at most {FIRST_ANSWERS}.",
                    "Start with one thing to decide and build up.",
                )
            )  # fmt: skip
        most = next((n for top, n in FIRST_NUMBER if at is not None and at <= top), None)
        if most and largest and largest > most and re.search(r"maths", _primary(kit.kind)):
            out.append(
                _finding(
                    fnd.KIND, "The first step uses numbers too large for its band",
                    f"The first step goes up to {largest}, in a band where learners work with numbers to {most}.",
                    f"largest number at step 0 is {largest}; band L{at}.",
                    f"Keep the first step to numbers up to {most}, and single digits before that.",
                )
            )  # fmt: skip
    second = steps.get(1)
    at_second = _most(demands, 1)
    if second and not first and starts(kit.kind) and at_second > SECOND_ANSWERS:
        out.append(
            _finding(
                fnd.KIND, "Step 1 asks for too many answers",
                f"One step after meeting this, a learner must get {at_second} things right in one round.",
                f"step 1 wants {at_second} answers; a second step has at most {SECOND_ANSWERS}.",
                "Make one thing harder at a time, with a step between.",
            )
        )  # fmt: skip
    for n in sorted(steps):
        if n - 1 not in steps:
            continue
        (was, was_top), (now, now_top) = steps[n - 1], steps[n]
        grown = bool(was_top and now_top and now_top > 2 * was_top)
        if now - was > JUMP_ANSWERS or (now - was >= 2 and now > FIRST_ANSWERS and grown):
            tops = f", and the largest number from {was_top} to {now_top}" if grown else ""
            out.append(
                _finding(
                    fnd.KIND, f"Step {n} is too big a jump from step {n - 1}",
                    f"The answers a round wants go from {was} to {now}{tops}, all in one step.",
                    f"step {n - 1}: {was} answers, largest number {was_top}; step {n}: {now}, {now_top}.",
                    "Make one thing harder at a time, with a step between.",
                )
            )  # fmt: skip
    return out


def _most(demands: Sequence[Demand], step: int) -> int:
    return max((d.answers for d in demands if d.step == step), default=0)


def summary(demands: Sequence[Demand]) -> dict[int, tuple[int, int | None]]:
    """Each step's usual number of answers and its largest number."""
    out: dict[int, tuple[int, int | None]] = {}
    for step in sorted({d.step for d in demands}):
        here = [d for d in demands if d.step == step]
        out[step] = (
            int(median(d.answers for d in here)),
            max((d.largest for d in here if d.largest is not None), default=None),
        )
    return out


def text(kit: Kit) -> str:
    """What was counted, for the reviewer's first message."""
    lines = [
        f"- Step {n}: {answers} answer{'' if answers == 1 else 's'} to give in a round"
        + ("" if top is None else f", numbers up to {top}")
        for n, (answers, top) in summary([of(r) for r in kit.rounds]).items()
    ]
    found = findings(kit)
    told = [f"- On {f.round}: {f.title}. {f.body}" for f in found]
    return "\n".join(
        ["COUNTED FROM THE KIT", *lines]
        + (["Already reported as major findings, so leave these out of yours:", *told] if told else [])
    )
