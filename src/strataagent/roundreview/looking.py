"""A second model that only looks: it is shown a board and what the board asks, and is not told what anything is meant to be.

The reviewer knows too much to see. Told that a tile is "dig", it wrote that the picture of a dog digging shows "dig"; told
that a press draws an arrow, it looked at the result and saw one (the trial on the owner's reported rounds, 2027-01-01).
So another model says first what is on the board, before and after a browser answered it. Two of its answers are
settled by code: one picture that could be the answer as much as the right one, and one thing of a row left alone on a
line. The rest it doubts, and the reviewer must settle each doubt as real or not before it may finish."""

import base64
import json
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import Field, ValidationError
from strata_python.contracts import ApiModel

from strataagent.roundreview import kit as kitlib
from strataagent.roundreview import pictures
from strataagent.roundreview.findings import Finding, wrongs

log = logging.getLogger(__name__)

MAX_LOOKS = 6  # boards looked at in one review: the steps in turn, so a big sample does not cost a call a round
WAITS = (5.0, 20.0)  # seconds before the second and the third asking
MAX_TOKENS = 8_000  # a thinking model spends most of it before the answer: at 2,000 the free ones were cut off
MAX_DOUBTS = 4  # kept of one board: more than this is nagging, and each has to be settled

PROMPT = """You are shown a screen from a children's learning game{second}. On it a child is told: "{asks}"

You have never seen this game. Say only what you see, not what it must be meant to be. Reply with one JSON object:

{{"pictures": [{{"where": "left tile", "shows": ["boat", "sea"]}}],
 "left_alone": "",
 "doubts": [{{"picture": 1, "sees": "...", "trouble": "..."}}]}}

- `pictures`: every separate drawing of a thing on the FIRST screen, in reading order, each with the plain words a child might
  say on seeing it, the likeliest first. Skip printed words, numbers and buttons. [] when there are none.
- `left_alone`: things that belong in one row (the boxes of a pattern, the items of a line) that have run over on to a second
  line with a single one alone on it: say which. "" when there is no such thing. A last choice button alone is not this.
  Nor are two amounts put one above the other to compare, or a last row that is shorter because some are left over.
- `doubts`: what would mislead or stop a child, at most {most}, worst first, [] when nothing would. `picture` is the screen it
  is on (1 or 2). Ask of each thing drawn: does it look like what the words call it? Could a printed number or letter be taken to
  tell something it does not? Do drawn things cover each other or run off an edge? Is it plain what to press?
  A small lamp with the word Wait or Go is a sign that tells when to start, not a button: leave it out. Do not say how many
  of a thing are drawn unless you can point to each one.
  Do not comment on taste, colour, empty space or how hard the question is."""
SECOND = ", and then the same screen after somebody pressed things without knowing the answer"


class Drawing(ApiModel):
    where: str = ""
    shows: list[str] = Field(default_factory=list[str])


class Doubt(ApiModel):
    picture: int = 1
    sees: str = ""
    trouble: str = Field(min_length=3)  # becomes a finding's title


class Look(ApiModel):
    pictures: list[Drawing] = Field(default_factory=list[Drawing])
    left_alone: str = ""
    doubts: list[Doubt] = Field(default_factory=list[Doubt])


class Settled(ApiModel):
    doubt: str = Field(min_length=1)
    holds: Literal["major", "minor", "no"]
    why: str = Field(min_length=5)  # becomes its evidence


LookFn = Callable[[str, Sequence[Path], str], Mapping[str, Any]]

SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": "One entry for each doubt listed in the first message, settled by looking at that board yourself.",
    "items": {
        "type": "object",
        "properties": {
            "doubt": {"type": "string", "description": "Its id, such as 'D1'."},
            "holds": {
                "type": "string",
                "enum": ["major", "minor", "no"],
                "description": "major: a learner would be misled or stopped, and the round is withdrawn. minor: true, but they would manage. no: it is not so.",
            },
            "why": {"type": "string", "description": "What you see on the board that settles it."},
        },
        "required": ["doubt", "holds", "why"],
    },
}


def models_look(prompt: str, shots: Sequence[Path], model: str) -> dict[str, Any]:
    """A model shown pictures and asked for one JSON object."""
    from strata_python.clients import models

    from strataagent import settings

    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for p in shots:
        data = base64.b64encode(p.read_bytes()).decode()
        content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}})

    def once() -> dict[str, Any]:
        got = models.chat(
            [{"role": "user", "content": content}], "strata-agent", model=model, max_tokens=MAX_TOKENS,
            base_url=settings.models_url(),
        )  # fmt: skip
        text = models.ChatAnswer.from_json(got).text
        start, end = text.find("{"), text.rfind("}")
        raw: Any = json.loads(text[start : end + 1]) if start >= 0 else None
        if not isinstance(raw, dict):
            raise ValueError("the model shown the board answered with no JSON object")
        return cast(dict[str, Any], raw)

    return patiently(once)


def patiently(ask: Callable[[], dict[str, Any]], sleep: Callable[[float], object] = time.sleep) -> dict[str, Any]:
    """`ask`, and again after each of `WAITS`. A free model is often over its limit for a few seconds, and one picture it
    was not shown is not worth a review without it; the last failure is raised."""
    for wait in WAITS:
        try:
            return ask()
        except (ValueError, RuntimeError, OSError) as e:
            log.info("the model shown a board failed (%s); asking again in %s s", e, wait)
            sleep(wait)
    return ask()


def chosen(kit: kitlib.Kit) -> list[kitlib.Json]:
    """The rounds to look at: one of each step, then a second of each, up to the most there may be."""
    by_step: dict[int, list[kitlib.Json]] = {}
    for r in kit.rounds:
        if r.get("shot") and kit.file(str(r["shot"])):
            by_step.setdefault(int(r.get("level") or 0), []).append(r)
    turns = max((len(v) for v in by_step.values()), default=0)
    return [v[n] for n in range(turns) for _, v in sorted(by_step.items()) if n < len(v)][:MAX_LOOKS]


def look(kit: kitlib.Kit, r: Mapping[str, Any], look_fn: LookFn, model: str) -> Look:
    """What the looker says of one round's board. Raises ValueError for an answer that cannot be read."""
    shots = [kit.file(str(r["shot"])), kit.file(kitlib.played(kit, str(r["id"]))[1] or "-")]
    there = [p for p in shots if p]
    asks = str(r["blind"].get("say") or r["blind"].get("prompt") or "")
    got = look_fn(
        PROMPT.format(asks=asks, most=MAX_DOUBTS, second=SECOND if len(there) > 1 else ""), there, model
    )  # fmt: skip
    try:
        said = Look.model_validate(got)
    except ValidationError as e:
        raise ValueError("; ".join(wrongs(e))) from e
    return said.model_copy(update={"doubts": said.doubts[:MAX_DOUBTS]})


def doubts(looks: Mapping[str, Look]) -> dict[str, tuple[str, Doubt]]:
    """Every doubt by the id the reviewer settles it by, with its round."""
    each = [(rid, d) for rid, said in looks.items() for d in said.doubts]
    return {f"D{n}": x for n, x in enumerate(each, start=1)}


def text(looks: Mapping[str, Look]) -> str:
    """What the reviewer is told before it starts."""
    if not looks:
        return ""
    lines = ["WHAT ANOTHER MODEL SAW, told only what the board asks a learner"]
    for rid, said in looks.items():
        drawn = "; ".join(f"{p.where}: {', '.join(p.shows)}" for p in said.pictures if p.shows)
        lines.append(f"- {rid}: {drawn or 'no drawings of things'}")
    if each := doubts(looks):
        lines.append(
            "It doubts these. It can be wrong: look at that board yourself (picture 2 is the one after it was played) "
            "and settle each in `look_check`."
        )
        lines += [f"- {k} ({rid}, picture {d.picture}): {d.sees} {d.trouble}" for k, (rid, d) in each.items()]
    return "\n".join(lines) + "\n\n"


def parse(raw: object) -> tuple[list[Settled], list[str]]:
    if not isinstance(raw, list):
        return [], ["`look_check` is required: one entry for each doubt (D1, D2, ...) in the first message."]
    out: list[Settled] = []
    problems: list[str] = []
    for n, item in enumerate(cast(list[Any], raw), start=1):
        try:
            out.append(Settled.model_validate(item))
        except ValidationError as e:
            problems += [f"look_check {n}: {w}" for w in wrongs(e)]
    return out, problems


def gate(args: Mapping[str, Any], looks: Mapping[str, Look]) -> list[str]:
    each = doubts(looks)
    if not each:
        return []
    said, problems = parse(args.get("look_check"))
    if problems:
        return problems
    missing = [k for k in each if k not in {s.doubt.strip().upper() for s in said}]
    return [f"`look_check` does not settle {', '.join(missing)}."] if missing else []


def _finding(
    rid: str, category: str, title: str, body: str, evidence: str, suggestion: str, severity: str = "major"
) -> Finding:
    return Finding.model_validate(
        {"round": rid, "severity": severity, "category": category, "title": title[:140], "body": body,
         "evidence": evidence, "confidence": "medium", "suggestion": suggestion}
    )  # fmt: skip


def _clash(r: Mapping[str, Any], said: Look) -> Finding | None:
    """Two drawings a child would call by the one word asked for. Only where the choices are drawn and nothing is drawn
    above them: a round that shows a dog and asks for the same one is meant to have two."""
    tiles, right = pictures.choices(r)
    if (
        r["blind"].get("show")
        or len(right) != 1
        or not tiles
        or not all(pictures.drawn(t.get("picture")) for t in tiles)
    ):
        return None
    word = next(str(t.get("word") or "") for t in tiles if str(t["id"]) in right)
    them = [p for p in said.pictures if any(pictures.same(word, s) for s in p.shows)]
    if not word or len(them) < 2:
        return None
    return _finding(
        str(r["id"]), "ambiguous", f"More than one picture shows “{word}”",
        f"Asked for “{word}”, a learner can fairly pick either, and is told they are wrong for one of them.",
        "A model not told the words saw " + "; ".join(f"{p.where}: {', '.join(p.shows)}" for p in them),
        "Keep the two out of one round, or give one a picture that shows only its own word.",
    )  # fmt: skip


def _rows(r: Mapping[str, Any]) -> bool:
    """Whether the board was asked for in rows: two amounts to compare, or what is left over when rows are filled. Such a row
    never wraps, so a short one is the question. Nine of thirteen rounds the looker called broken were these (2027-01-02)."""
    blind = cast(Mapping[str, Any], r["blind"])
    stimulus = cast(Mapping[str, Any], blind.get("stimulus") or {})
    display = cast(Mapping[str, Any], blind.get("display") or stimulus.get("display") or {})
    return display.get("kind") == "rows"


def findings(kit: kitlib.Kit, looks: Mapping[str, Look], settled: object = None) -> list[Finding]:
    """What the looks found: by code alone, and the doubts the reviewer held to be real."""
    out: list[Finding] = []
    for rid, said in looks.items():
        r = kit.round(rid)
        if r and (clash := _clash(r, said)):
            out.append(clash)
        if said.left_alone.strip() and not (r and _rows(r)):
            out.append(
                _finding(
                    rid, "visual", "One of a row is left alone on a second line",
                    "A row that is read as one thing is broken up, and the one alone looks like something apart.",
                    f"Seen on the board: {said.left_alone.strip()}",
                    "Fit the row on one line, or split it so that no line holds a single one.",
                )
            )  # fmt: skip
    each = doubts(looks)
    for s in parse(settled)[0]:
        if s.holds != "no" and (had := each.pop(s.doubt.strip().upper(), None)):
            rid, d = had
            out.append(
                _finding(rid, "visual", d.trouble, f"Seen by two models: {d.sees} {d.trouble}", s.why, "", s.holds)
            )
    return out
