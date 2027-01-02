"""A Flashtap review kit as the reviewer sees it (`flashtap kinds kit`, Flashtap's `docs/round-review.md`).

The kit folder is the whole contract between the two apps: `kit.json` plus `audio/` and `shots/`. This module reads it,
renders a round as a learner meets it (the `blind` view: nothing that gives the answer), and judges an attempt from the
`key`, so the reviewer can try a round before it is shown what is right. It never imports Flashtap."""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from strataagent.roundreview import shapes

KIT_VERSIONS = (1,)
Json = dict[str, Any]

# Pictured things a round may carry besides `show` and its tiles: the board draws each; the screenshot is the true look,
# the JSON is what it is made from.
# The most of a round's board data a reader is shown: a maths board can be very long.
MAX_STIMULUS = 2000
ART = 0x2190  # from the arrows on: where a tile's picture is an emoji. Below it, it is letters or digits to read
PICTURED = (
    "clock",
    "until",
    "fraction",
    "drawing",
    "map",
    "ring",
    "chart",
    "grid",
    "stamps",
    "mixer",
    "experiment",
    "beat",
    "ladder",
    "sequencer",
)


SPEAKERS = ("🔊", "noto:speaker-high-volume", "speaker-high-volume")  # stands where a picture would, and shows nothing


def drawn(picture: object) -> bool:
    """Whether a tile's `picture` is a drawing, not a word, letter or number printed on it."""
    return isinstance(picture, str) and (":" in picture.strip(": ") or any(ord(c) >= ART for c in picture))


def above(r: Mapping[str, Any]) -> str:
    """What the board shows over its tiles: a template's kit keeps it with the rest of its board, under `stimulus`."""
    blind = cast(Json, r["blind"])
    shown = str(blind.get("show") or cast(Json, blind.get("stimulus") or {}).get("show") or "")
    return "" if shown.strip() in SPEAKERS else shown


def _name_drawings(doc: Json) -> None:
    """Give each drawing on a template's tiles its set, as a built-in kind's kit has it (`noto:dog`, not `dog`).

    Flashtap keeps template pictures without the set and puts it back to draw them. Read as it stands, "dog" is a word
    printed on the tile, so both checks for two pictures of one thing passed over every template. A template's tile has
    a `picture` only when one is drawn (a printed word is its `word` alone), so a bare name there is always a drawing."""
    if not cast(Json, doc.get("kind") or {}).get("template_id"):
        return
    for r in cast(list[Json], doc.get("rounds") or []):
        blind = cast(Json, r.get("blind") or {})
        for part in ("options", "pieces", "places"):
            for tile in cast(list[Json], blind.get(part) or []):
                if tile.get("picture") and not drawn(tile["picture"]):
                    tile["picture"] = f"noto:{tile['picture']}"


def _board_words(feedback: Json) -> list[str]:
    """The sentences a maths board shows after a wrong answer (Flashtap's `board_feedback`)."""
    said = [feedback.get("message"), *cast(list[Any], feedback.get("item_messages") or [])]
    return [str(x) for x in said if x]


@dataclass
class Kit:
    root: Path
    doc: Json
    attempts: dict[str, list[Any]] = field(default_factory=lambda: {})

    @property
    def kind(self) -> Json:
        return cast(Json, self.doc["kind"])

    @property
    def rounds(self) -> list[Json]:
        return cast(list[Json], self.doc["rounds"])

    def round(self, rid: str) -> Json | None:
        return next((r for r in self.rounds if r["id"] == rid), None)

    def file(self, rel: str) -> Path | None:
        """A file of the kit by its relative name, only inside the kit folder and only if it exists."""
        p = (self.root / rel).resolve()
        try:
            p.relative_to(self.root.resolve())
        except ValueError:
            return None
        return p if p.is_file() else None


def load(folder: str | Path) -> Kit:
    root = Path(folder)
    try:
        doc = cast(Json, json.loads((root / "kit.json").read_text(encoding="utf-8")))
    except FileNotFoundError:
        raise ValueError(
            f"{root} holds no kit.json: make one with `flashtap kinds kit <kind> --out <folder>`"
        ) from None
    if doc.get("kit_version") not in KIT_VERSIONS:
        raise ValueError(f"kit version {doc.get('kit_version')!r} is not one this reviewer reads ({KIT_VERSIONS})")
    _name_drawings(doc)
    return Kit(root=root, doc=doc)


def seen_by_browser(kit: Kit) -> dict[str, Json]:
    """What the browser wrote of each round when its picture was taken (`render-report.json`), by round id: `board`, the
    boxes to type in and whether there are keys for them, and `played`, what was pressed and the picture after it."""
    path = kit.file("render-report.json")
    try:
        doc: Any = json.loads(path.read_text(encoding="utf-8")) if path else {}
    except ValueError:  # the render check itself is reported as broken where its issues are read
        return {}
    rounds = cast(Json, doc).get("rounds") if isinstance(doc, dict) else None
    if not isinstance(rounds, list):
        return {}
    return {str(cast(Json, r).get("id")): cast(Json, r) for r in cast("list[Any]", rounds) if isinstance(r, dict)}


def played(kit: Kit, round_id: str) -> tuple[list[str], str | None]:
    """What a browser pressed on a round, answering anyhow, and the picture of the board then (None: not played)."""
    got = seen_by_browser(kit).get(round_id, {}).get("played")
    if not isinstance(got, dict):
        return [], None
    shot = cast(Json, got).get("shot")
    return [str(x) for x in cast("list[Any]", cast(Json, got).get("pressed") or [])], str(shot) if shot else None


def dossier(kit: Kit) -> str:
    """The kind as the first message gives it: what it is, its skills with what the programmes say, its steps and aids."""
    return json.dumps(kit.kind, ensure_ascii=False, indent=1)


def kind_id(doc_kind: Mapping[str, Any]) -> str:
    """Stable identifier for a kit's kind/template (`mode` on legacy kits, `id` on template kits)."""
    return str(doc_kind.get("mode") or doc_kind.get("id") or "")


def kind_name(doc_kind: Mapping[str, Any]) -> str:
    """Display title for a kit's kind/template (`name` on legacy kits, `title` on template kits)."""
    return str(doc_kind.get("name") or doc_kind.get("title") or kind_id(doc_kind))


def steps_of(doc_kind: Mapping[str, Any]) -> list[Json]:
    """Step ladder entries (`levels` on legacy kits, `steps` on template kits)."""
    return cast(list[Json], doc_kind.get("levels") or doc_kind.get("steps") or [])


def notes_block(kit: Kit, extra: Sequence[str] = ()) -> str:
    """Instructions to the reviewer at every level, as text for the first message: those the caller gave this run (`--note`),
    those the kit carries for the whole kind (`notes` in kit.json), then each step's (`levels[n].notes`, also shown by
    ShowRound for a round of that step) and any round's own (`notes` on the round, also shown by ShowRound)."""
    parts = [f"- {n}" for n in (*extra, *cast(list[str], kit.doc.get("notes") or []))]
    for n, step in enumerate(steps_of(kit.kind)):
        parts += [f"- Step {n}: {t}" for t in cast(list[str], step.get("notes") or [])]
    for r in kit.rounds:
        parts += [f"- Round {r['id']}: {t}" for t in cast(list[str], r.get("notes") or [])]
    return ("NOTES FOR THIS REVIEW\n" + "\n".join(parts) + "\n\n") if parts else ""


def author_brief_note(request: str) -> str:
    """The author's brief as a note to the reviewer of what it made. Passed bare it read as the reviewer's own task, and a
    reviewer asked to "fix what you find by saving a new version" reported that its tools could not."""
    return (
        "What the author of this draft was asked for, as context for judging it. It was addressed to the author, not to "
        f"you: you only review and report findings, and change or save nothing. The brief: «{request}»"
    )


def render_blind(kit: Kit, r: Mapping[str, Any], *, notes: bool = True) -> str:
    """A round as a learner meets it, in words: no answer, no feedback, nothing said only after a tap. `notes` adds the
    instructions to the reviewer for the round and its step: never given to the blind solver, which answers as a learner."""
    b = cast(Json, r["blind"])
    level = r.get("level")
    steps = steps_of(kit.kind)
    out = [f"ROUND {r['id']}  ({kind_name(kit.kind)}, mechanic {r['mechanic']})"]
    if level is not None and 0 <= int(level) < len(steps):
        s = steps[int(level)]
        aids = [k for k in ("heard", "unaided") if s.get(k)]
        label = s.get("says") or s.get("label") or ""
        out.append(f"Step {level}: {label}" + (f"  [aids taken away: {', '.join(aids)}]" if aids else ""))
    out.append(f"Heading shown: {b.get('prompt')!r}")
    if b.get("say") != b.get("prompt"):
        out.append(f"Said aloud (differs from the heading): {b.get('say')!r}")
    else:
        out.append("Said aloud: the heading")
    if b.get("lead"):
        out.append("Premise shown and said in steps before the choices appear: " + " | ".join(map(str, b["lead"])))
    if b.get("pictures"):
        out.append(f"Pictures above the question: {', '.join(map(str, b['pictures']))}")
    if b.get("show"):
        out.append(f"Big picture or word above the answer: {b['show']}")
    if b.get("run"):
        out.append("Read a part at a time, each lit as said ('?' is the gap, said 'missing'): " + " ".join(b["run"]))
    if b.get("hear"):
        out.append(f"Tapping the big picture says: {b['hear']!r}")
    if b.get("exposure_ms"):
        out.append(f"The big picture hides after {b['exposure_ms']} ms; {b.get('peeks', 0)} looks again allowed")
    if b.get("read_aloud"):
        out.append("Each tile's word is read aloud in turn after the heading")
    if b.get("say_on_hover"):
        out.append("A tile says its word when hovered")
    for k in PICTURED:
        if b.get(k):
            out.append(f"Drawn ({k}): {json.dumps(b[k], ensure_ascii=False)}")
    if b.get("options"):
        out.append("Tiles (order as laid out; `word` is for a screen reader and never printed on the tile):")
        for o in b["options"]:
            extra = "".join(f"  {k}={json.dumps(o[k], ensure_ascii=False)}" for k in ("caption", *PICTURED) if o.get(k))
            out.append(f"  {o['id']}: picture={o['picture']!r} word={o['word']!r}{extra}")
    stimulus = {k: v for k, v in cast(Json, b.get("stimulus") or {}).items() if k not in ("mode", "mechanic") and v}
    if stimulus:  # a template round keeps what its board draws here (paints, a ten frame, the tiles' drawings)
        out.append(f"On the board: {json.dumps(stimulus, ensure_ascii=False)[:MAX_STIMULUS]}")
    if b.get("response_shape"):
        out.append(
            "Answer with Attempt as a JSON object of this shape (the values are yours to work out; a list shows one "
            "entry, so give as many as the round needs): "
            f"{json.dumps(b['response_shape'], ensure_ascii=False)}"
        )
    if b.get("places") and b.get("pieces"):
        out.append('Answer with Attempt as {"<place id>": ["<piece id>", ...], ...}: one list for each place.')
    if b.get("pieces"):
        out.append("Pieces to place:")
        out.extend(f"  {p['id']}: picture={p['picture']!r} word={p['word']!r}" for p in b["pieces"])
    if b.get("places"):
        out.append("Places:")
        out.extend(f"  {p['id']}: picture={p.get('picture')!r} word={p['word']!r}" for p in b["places"])
    if b.get("tries"):
        out.append(f"Tries allowed: {b['tries']}")
    asked = [
        repr(s["line"]) + (" [pre-recorded: known correct]" if s.get("source") == "recorded" else "")
        for s in cast(list[Json], r["said"])
        if s.get("before_answer")
    ]
    out.append("Lines said before any answer: " + (" | ".join(asked) or "none"))
    if notes:
        out += [f"Note: {t}" for t in cast(list[str], r.get("notes") or [])]
        if level is not None and 0 <= int(level) < len(steps):
            out += [f"Step note: {t}" for t in cast(list[str], steps[int(level)].get("notes") or [])]
    return "\n".join(out)


def render_key(r: Mapping[str, Any]) -> str:
    """What is right and what every tap says, for after a first attempt."""
    k = cast(Json, r["key"])
    if k["kind"] == "choose":
        out = [f"Right answer: {k['answer']}"]
        out.extend(
            f"  {o['id']}: {'RIGHT' if o['correct'] else 'wrong'}"
            + (f" (made by distractor {o['distractor']!r})" if o["distractor"] else "")
            + f"; says {o['feedback']!r}"
            + (f"; if missed it says {o['reveal']!r}" if o["reveal"] else "")
            for o in k["options"]
        )
    elif k["kind"] != "place":  # a checked round (`verifier_check`): an answer the game works out, with its parameters
        right = k["answer"] if k.get("answer") is not None else json.dumps(k.get("example"), ensure_ascii=False)
        out = [f"Right answer: {right}", f"  checked against: {json.dumps(k.get('key'), ensure_ascii=False)}"]
    else:
        out = ["Right arrangement:"]
        out.extend(f"  {p['id']} ({p['word']}) holds {p['holds']} of {p['takes']}" for p in k["places"])
    if k.get("done_feedback"):
        out.append(f"When done it says: {k['done_feedback']!r}")
    if k["kind"] == "place" and k.get("miss"):  # Flashtap's kit key: what a wrong arrangement says
        out.append(f"After a wrong arrangement it says 'Not yet.' and then: {k['miss']!r}")
    return "\n".join(out)


def _as_object(answer: Any) -> dict[str, Any] | None:
    """The answer as a JSON object, also when it was sent as its text."""
    if isinstance(answer, str) and answer.lstrip().startswith("{"):
        try:
            answer = json.loads(answer)
        except ValueError:
            return None
    return cast("dict[str, Any]", answer) if isinstance(answer, dict) else None


# Reasons a generator gives for not marking an answer at all (`strata_python.templates.verify`).
UNMARKED = ("answered", "unscored", "review")
NOT_MARKED = "Not marked:"  # how `judge` begins when it cannot say right or wrong
# Starts the marker's reason inside what `judge` returns; the reviewer is shown it apart from the learner's words.
MARKER_CODE = " [Marker's code, which the learner is never shown: "
Marker = Callable[[str, Mapping[str, Any]], Mapping[str, Any]]


class WrongShape(ValueError):
    """The answer cannot be read as one the board could send: the writer's slip, not a wrong answer or a broken marker."""


def _tile_named(r: Mapping[str, Any], k: Mapping[str, Any], name: str) -> Json | None:
    """The one keyed tile whose word is `name` (any case), or else whose picture is: ShowRound prints both, and a solver
    that answers with the picture's name ("concept-1194") has still said which tile it means. So has one that leaves off the set, as a template's
    board data does."""
    want = name.strip().casefold().removeprefix("noto:")
    tiles = cast(list[Json], cast(Json, r.get("blind") or {}).get("options") or [])
    for shown in ("word", "picture") if want else ():
        ids = [str(t["id"]) for t in tiles if str(t.get(shown) or "").strip().casefold().removeprefix("noto:") == want]
        if len(ids) == 1:
            return next((o for o in cast(list[Json], k["options"]) if o["id"] == ids[0]), None)
        if ids:  # several tiles answer to it: which one is meant is not said
            return None
    return None


def _clock_tile(r: Mapping[str, Any], k: Mapping[str, Any], answer: Any) -> Json | None:
    """A time written as a learner says it ("8:25", or hours and minutes) names the clock tile `t_0825`."""
    given: Any = _as_object(answer) or answer
    if isinstance(given, dict):
        given = cast("Json", given).get("clock", given)
    if isinstance(given, dict):
        time = cast("Json", given)
        given = f"{time.get('hours', time.get('hour'))}:{time.get('minutes', time.get('minute', 0))}"
    found = re.fullmatch(r"\s*(\d{1,2})[:.](\d{1,2})\s*", str(given))
    if not found:
        return None
    want = f"t_{int(found[1]):02d}{int(found[2]):02d}"
    return next((o for o in cast(list[Json], k["options"]) if o["id"] == want), None)


def _by_ids(r: Mapping[str, Any], answer: str) -> str:
    """`answer` with each part that is a tile's or piece's word written as its id, when one id has that word."""
    blind = cast(Json, r.get("blind") or {})
    named: dict[str, list[str]] = {}
    for t in cast(list[Json], [*(blind.get("options") or []), *(blind.get("pieces") or [])]):
        named.setdefault(str(t.get("word") or "").casefold(), []).append(str(t["id"]))
    return "+".join(ids[0] if len(ids := named.get(p.strip().casefold(), [])) == 1 else p for p in answer.split("+"))


class MarkFailed(ValueError):
    """The marker could not be asked: it says nothing about the answer."""


def _parts(answer: Any) -> list[str]:
    return sorted(("+".join(map(str, cast(list[Any], answer))) if isinstance(answer, list) else str(answer)).split("+"))


def _says(answer: Any, keyed: Any) -> bool:
    """Whether a bare answer is the keyed one in another order. An object key is never matched as text."""
    return isinstance(keyed, str | int) and _parts(answer) == _parts(keyed)


def _picture_name(picture: Any) -> str:
    """A picture's name without its set, or nothing for the speaker that stands on every tile with no picture."""
    name = str(picture or "").strip().casefold()
    return "" if name in SPEAKERS else name.removeprefix("noto:")


def judge(r: Mapping[str, Any], answer: Any, mark: Marker | None = None) -> tuple[bool, str]:
    """Whether `answer` is right for the round, and what a learner would hear: an option id for a choose round, a mapping
    of place id to piece ids for a place round, and for any other round the answer as a string (parts joined by `+`,
    in any order). A marked round that is wrong says "Not yet." and the words its board shows."""
    k = cast(Json, r["key"])
    if k["kind"] == "choose":
        opt = next((o for o in k["options"] if o["id"] == str(answer)), None)
        if opt is None:  # a tile named by its word or picture is as clear as its id, when only one has it
            opt = _tile_named(r, k, str(answer)) or _clock_tile(r, k, answer)
        if opt is None:
            ids = ", ".join(o["id"] for o in k["options"])
            raise ValueError(f"{answer!r} is not one of this round's tiles ({ids})")
        return bool(opt["correct"]), str(opt["feedback"])
    if k["kind"] != "place":
        response = _as_object(answer)
        if "generator" in k and (
            response is not None or not _says(answer, k.get("answer"))
        ):  # only the generator can mark it
            if (
                response is None
            ):  # never compare other text with the key: that records a wrong attempt for a wrong shape
                # The blind shape, never the key's example: it can be the answer, and this attempt is not yet recorded.
                blind_shape = cast(Json, r.get("blind") or {}).get("response_shape")
                shape = json.dumps(blind_shape, ensure_ascii=False) if blind_shape else "ShowRound describes"
                raise WrongShape(f"this round takes a JSON object, in the shape ShowRound gives ({shape})")
            # A game is played turn by turn on its board; nothing here can play it, so no answer is a wrong one.
            if str(cast(Json, k["generator"]).get("ref")) == "strata.maths.game_engine":
                return False, "Not marked: a game round is played on its board and cannot be answered from here."
            if mark is None:
                return False, "Not marked: Flashtap, which marks this round, is not at hand."
            stimulus = cast(Json, cast(Json, r.get("blind") or {}).get("stimulus") or {})
            verdict = mark(str(r["id"]), shapes.fit(response, k.get("example"), stimulus))
            if verdict["correct"]:
                return True, str(k.get("done_feedback") or "")
            if verdict["reason"] in UNMARKED:
                return False, f"Not marked: the game records this answer without judging it ({verdict['reason']})."
            # A shape the board never sends (`invalid_value` from `strata_python` markers) is the reviewer's slip,
            # not a wrong answer: refused like any other malformed answer, so nothing records it as an attempt.
            if verdict["reason"] == "invalid_value":
                blind_shape = cast(Json, r.get("blind") or {}).get("response_shape")
                raise WrongShape(
                    "that is not the shape the board sends; answer in the shape ShowRound gives, with JSON numbers where "
                    f"it says <number> and as many list entries as the round needs: {json.dumps(blind_shape, ensure_ascii=False)}"
                )
            # What the board shows, then the marker's reason, which the harness keeps apart from the learner's words.
            shown = " ".join(["Not yet.", *_board_words(cast(Json, verdict.get("feedback") or {}))])
            return False, f"{shown}{MARKER_CODE}{verdict['reason']}]"
        if k.get("answer") is None:  # a kit from a Flashtap that cannot mark: say so, never call an answer wrong
            return False, "Not marked: this round's kit holds no answer. Judge it from ShowRound and Screenshot."
        given = "+".join(map(str, cast(list[Any], answer))) if isinstance(answer, list) else str(answer)
        if not _says(given, k["answer"]):
            given = _by_ids(r, given)
        if sorted(given.split("+")) == sorted(str(k["answer"]).split("+")):
            return True, str(k.get("done_feedback") or "")
        slips = cast(Json, cast(Json, k.get("key") or {}).get("distractors") or {})
        return False, f"Not yet. ({slips[given]})" if given in slips else "Not yet."
    if not isinstance(answer, dict):
        raise WrongShape("a place round takes {place id: [piece ids]}")
    placed = cast(dict[str, Any], answer)
    used: set[str] = set()  # a piece is one thing: it sits in one place, once
    blind = cast(Json, r.get("blind") or {})
    # What a piece may be called beside its id: its word, then its picture's name, which the round as shown also gives
    # (the solver put "noto:police-car" on p, was right, and was counted as disagreeing on five boards of eight).
    shown = cast(list[Json], [*(blind.get("options") or []), *(blind.get("pieces") or [])])
    words = {str(t["id"]): str(t.get("word") or "").strip().casefold() for t in shown}
    drawn_as = {str(t["id"]): _picture_name(t.get("picture")) for t in shown}
    wanted: dict[str, list[Any]] = {}
    for p in cast(list[Json], k["places"]):
        want: Any = placed.get(p["id"]) or []
        # One piece named by itself ("n0"), not in a list: the intent is clear.
        wanted[p["id"]] = cast(list[Any], [want] if isinstance(want, str) else want)
    by_id = {str(v) for vs in wanted.values() for v in vs}  # pieces named outright: no name may take one of these
    for p in cast(list[Json], k["places"]):
        got: list[str] = []
        for v in wanted[p["id"]]:
            x = str(v)
            if x not in words and x not in p["takes"]:  # an id is never read as a word: it names that piece
                # Its name: any piece of that name still free, as two "l" tiles are one letter to whoever places them.
                said = x.strip().casefold()
                taken = used | set(got) | by_id
                free = [i for i in p["takes"] if i not in taken]
                by_word = next((i for i in free if words.get(i) == said), None)
                x = by_word or next((i for i in free if drawn_as.get(i) and drawn_as[i] == _picture_name(x)), x)
            got.append(x)
        if len(got) != p["holds"] or len(set(got)) != len(got) or not set(got) <= set(p["takes"]) or used & set(got):
            return False, "Not yet."
        used.update(got)
    return True, str(k.get("done_feedback") or "")
