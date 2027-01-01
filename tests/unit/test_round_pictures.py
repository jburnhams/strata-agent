"""Two pictures a learner would call by the same word, found from what the reviewer says each one shows."""

from pathlib import Path
from typing import Any

from strataagent.roundreview import pictures
from strataagent.roundreview.kit import Kit


def _round(
    rid: str, answer: str, *tiles: tuple[str, str], show: str | None = None, drawn: bool = True
) -> dict[str, Any]:
    options = [{"id": w, "word": w, "picture": p if drawn else w} for w, p in tiles]
    return {
        "id": rid,
        "blind": {"prompt": "Which one?", "options": options, **({"show": show} if show else {})},
        "key": {"kind": "choose", "answer": answer, "options": [{"id": w, "correct": w == answer} for w, _ in tiles]},
    }


def _kit(*rounds: dict[str, Any]) -> Kit:
    return Kit(Path(), {"kind": {}, "rounds": list(rounds)})


DOG, DIG, SUN = ("dog", "etch:dog"), ("dig", "etch:dog-digging"), ("sun", "☀️")
SAID = [
    {"picture": "etch:dog", "seen": ["dog"]},
    {"picture": "etch:dog-digging", "seen": ["a dog", "digging", "hole"]},
    {"picture": "☀️", "seen": ["sun"]},
]


def test_a_wrong_picture_that_also_shows_the_word_asked_for_is_a_major_finding_once() -> None:
    kit = _kit(_round("r1", "dog", DOG, DIG, SUN), _round("r2", "dog", SUN, DOG, DIG))
    assert pictures.gate({"picture_check": SAID}, kit) == []
    (found,) = pictures.findings(SAID, kit)
    assert (found.round, found.severity, found.category) == ("r1", "major", "ambiguous")
    assert found.title == "The wrong picture “dig” also shows “dog”"
    assert found.evidence == "etch:dog-digging shows: a dog, digging, hole"


def test_the_same_pictures_are_fair_when_the_other_word_is_asked_for() -> None:
    assert pictures.findings(SAID, _kit(_round("r1", "dig", DOG, DIG), _round("r2", "dog", DOG, SUN))) == []


def test_a_picture_above_printed_words_must_not_show_a_wrong_one() -> None:
    kit = _kit(_round("r1", "dig", DOG, DIG, show="etch:dog-digging", drawn=False))
    assert pictures.to_say(kit) == ["etch:dog-digging"]
    assert [f.title for f in pictures.findings(SAID, kit)] == ["The picture also shows the wrong answer “dog”"]


def test_every_picture_must_be_said_and_a_round_with_none_owes_nothing() -> None:
    kit = _kit(_round("r1", "dog", DOG, DIG, SUN))
    assert "`picture_check` is required" in pictures.gate({}, kit)[0]
    assert pictures.gate({"picture_check": SAID[:1]}, kit) == ["`picture_check` says nothing of etch:dog-digging, ☀️."]
    assert "picture_check 1: seen" in pictures.gate({"picture_check": [{"picture": "x", "seen": []}]}, kit)[0]
    assert pictures.gate({}, _kit(_round("r1", "dog", DOG, DIG, drawn=False))) == []


def test_words_match_whole_with_an_article_or_a_plural() -> None:
    kit = _kit(_round("r1", "cat", ("cat", "etch:cat"), ("farm", "etch:farm")))
    for seen, clashes in (("cats", 1), ("The Cat", 1), ("cattle", 0), ("caterpillar", 0)):
        assert len(pictures.findings([{"picture": "etch:farm", "seen": [seen]}], kit)) == clashes, seen
