"""Two pictures a learner would call by the same word: a clash no word list shows.

A round asked for the picture of "dog" and a wrong tile, the picture for "dig", was drawn as a dog digging (the owner,
2027-01-01). Every check had passed it: the words differ, and so do the pictures' names. What a picture is *for* is in
the kit, what it *shows* is not, and a reviewer told that a tile is "dig" sees digging. So the reviewer says everything
each picture shows before it may finish, and code, not the reviewer, compares that with the words the round asks for."""

from collections.abc import Mapping
from typing import Any, cast

from pydantic import Field, ValidationError
from strata_python.contracts import ApiModel

from strataagent import streaks
from strataagent.roundreview.findings import Finding, wrongs
from strataagent.roundreview.kit import Kit

ART = 0x2190  # from the arrows on: where a tile's picture is an emoji. Below it, it is letters or digits to read
ARTICLES = ("a ", "an ", "the ")
MAX_NAMED = 12  # the pictures named in one refusal: the rest follow once these are there


class Seen(ApiModel):
    picture: str = Field(min_length=1)
    seen: list[str] = Field(min_length=1)


SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": "One entry for each different picture on a tile or above the question, from the Screenshots: what it shows, whatever it is for.",
    "items": {
        "type": "object",
        "properties": {
            "picture": {"type": "string", "description": "As ShowRound gives it, such as 'noto:dog'."},
            "seen": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Single words a learner might say on seeing it: every animal, person and thing in it and what they are doing. A man in a hat is ['man', 'hat'].",
            },
        },
        "required": ["picture", "seen"],
    },
}


def drawn(picture: object) -> bool:
    """Whether a tile's `picture` is a drawing, not a word, letter or number printed on it."""
    return isinstance(picture, str) and (":" in picture.strip(": ") or any(ord(c) >= ART for c in picture))


def _plain(word: str) -> str:
    w = " ".join(word.lower().replace(".", " ").split())
    return next((w.removeprefix(a) for a in ARTICLES if w.startswith(a)), w)


def same(one: str, other: str) -> bool:
    a, b = _plain(one), _plain(other)
    return bool(a) and (a == b or f"{a}s" == b or f"{b}s" == a)


def choices(r: Mapping[str, Any]) -> tuple[list[dict[str, Any]], set[str]]:
    """A choose round's tiles, and the ids of the right ones (none for a round that is not one)."""
    key = cast(dict[str, Any], r.get("key") or {})
    keyed = cast(list[dict[str, Any]], key.get("options") or [])
    right = {str(o["id"]) for o in keyed if o.get("correct")}
    tiles = cast(list[dict[str, Any]], r["blind"].get("options") or [])
    return (tiles, right) if right else ([], right)


def _above(r: Mapping[str, Any]) -> str | None:
    """The one picture a word is chosen for. Several are a set to count, and a number is not a name for what is shown."""
    show = r["blind"].get("show")
    one = drawn(show) and len(str(show).split()) == 1
    words = (str(t.get("word") or "") for t in cast(list[dict[str, Any]], r["blind"].get("options") or []))
    return str(show) if one and any(w.isalpha() for w in words) else None


def to_say(kit: Kit) -> list[str]:
    """The pictures a review must say: each that is a tile beside others, or the one a word is chosen for."""
    out: dict[str, None] = {}
    for r in kit.rounds:
        tiles, _ = choices(r)
        if len(tiles) < 2:
            continue
        out.update(dict.fromkeys(str(t["picture"]) for t in tiles if drawn(t.get("picture"))))
        if above := _above(r):
            out[above] = None
    return list(out)


def parse(raw: object) -> tuple[list[Seen], list[str]]:
    if not isinstance(raw, list):
        streaks.note_shape("picture_check")
        return [], ["`picture_check` is required: one entry for each different picture, with every thing it shows."]
    out: list[Seen] = []
    problems: list[str] = []
    for n, item in enumerate(cast(list[Any], raw), start=1):
        try:
            out.append(Seen.model_validate(item))
        except ValidationError as e:
            streaks.note_invalid(e, "picture_check", "*")
            problems += [f"picture_check {n}: {w}" for w in wrongs(e)]
    return out, problems


def gate(args: Mapping[str, Any], kit: Kit) -> list[str]:
    """What stops a review that leaves a picture unsaid. A kind with no pictures to choose by owes nothing."""
    needed = to_say(kit)
    if not needed:
        return []
    said, problems = parse(args.get("picture_check"))
    if problems:
        return problems
    if missing := [p for p in needed if p not in {s.picture for s in said}]:
        more = f" and {len(missing) - MAX_NAMED} more" if len(missing) > MAX_NAMED else ""
        return [f"`picture_check` says nothing of {', '.join(missing[:MAX_NAMED])}{more}."]
    return []


def findings(raw: object, kit: Kit) -> list[Finding]:
    """One major finding for each pair of word and picture that clash, at the first round that shows it."""
    seen = {s.picture: s.seen for s in parse(raw)[0]}
    out: dict[tuple[str, str], Finding] = {}

    def clash(r: Mapping[str, Any], word: str, picture: str, title: str, body: str) -> None:
        out.setdefault(
            (_plain(word), picture),
            Finding(
                round=str(r["id"]),
                severity="major",
                category="ambiguous",
                title=title[:140],
                body=body,
                evidence=f"{picture} shows: {', '.join(seen[picture])}",
                confidence="high",
                suggestion="Keep the two out of one round, or give one a picture that shows only its own word.",
            ),
        )

    for r in kit.rounds:
        tiles, right = choices(r)
        if len(tiles) < 2:
            continue
        above = _above(r)
        for t in tiles:
            word, picture = str(t.get("word") or ""), str(t.get("picture") or "")
            if str(t["id"]) in right:
                continue
            if above and not drawn(picture) and any(same(word, s) for s in seen.get(above, [])):
                clash(
                    r, word, above, f"The picture also shows the wrong answer “{word}”",
                    f"A learner who sees “{word}” in the picture and picks it is told they are wrong.",
                )  # fmt: skip
            for a in (a for a in tiles if str(a["id"]) in right and a.get("word")):
                wanted = str(a["word"])
                if drawn(picture) and any(same(wanted, s) for s in seen.get(picture, [])):
                    clash(
                        r, wanted, picture, f"The wrong picture “{word}” also shows “{wanted}”",
                        f"Asked for “{wanted}”, a learner can fairly pick the picture for “{word}”, and is told they are wrong.",
                    )  # fmt: skip
    return list(out.values())
