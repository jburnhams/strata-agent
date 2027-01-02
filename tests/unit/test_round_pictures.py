"""Two pictures a learner would call by the same word, found from what the reviewer says each one shows."""

import json
from pathlib import Path
from typing import Any

from strataagent.roundreview import looking, pictures
from strataagent.roundreview.kit import Kit, judge, load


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


def _template_kit(root: Path, show: str) -> Kit:
    """As Flashtap writes a template's round: pictures without their set, and what is over them under `stimulus`."""
    r = _round("r1", "dog", ("dog", "dog"), ("dig", "concept-1382"), ("sun", "sun"))
    r["blind"]["stimulus"] = {"show": show}
    root.mkdir()
    (root / "kit.json").write_text(json.dumps({"kit_version": 1, "kind": {"template_id": "talk"}, "rounds": [r]}))
    return load(root)


def test_a_template_kit_names_its_pictures_without_their_set_and_they_are_drawings_all_the_same(tmp_path: Path) -> None:
    kit = _template_kit(tmp_path / "heard", "🔊")
    assert pictures.to_say(kit) == ["noto:dog", "noto:concept-1382", "noto:sun"]
    (found,) = pictures.findings([{"picture": "noto:concept-1382", "seen": ["dog"]}], kit)
    assert found.title == "The wrong picture “dig” also shows “dog”"
    dogs = looking.Look.model_validate({"pictures": [{"where": w, "shows": ["dog"]} for w in ("left", "middle")]})
    assert [f.title for f in looking.findings(kit, {"r1": dogs})] == ["More than one picture shows “dog”"]
    matching = _template_kit(tmp_path / "matching", "noto:dog")  # the same picture is above, so two dogs are meant
    assert looking.findings(matching, {"r1": dogs}) == []
    read = _template_kit(tmp_path / "read", "dog")  # the word, printed to be read: one picture is meant
    assert len(looking.findings(read, {"r1": dogs})) == 1


def test_an_answer_may_name_a_template_picture_with_or_without_its_set(tmp_path: Path) -> None:
    (r,) = _template_kit(tmp_path / "k", "🔊").rounds
    options = [{"id": o["id"], "correct": o["word"] == "dig", "feedback": o["word"]} for o in r["blind"]["options"]]
    r["key"] = {"kind": "choose", "options": options}
    for answer in ("concept-1382", "noto:concept-1382", "dig"):
        assert judge(r, answer) == (True, "dig"), answer
    assert judge(r, "sun") == (False, "sun")


def test_a_word_printed_on_a_template_tile_is_not_made_a_drawing(tmp_path: Path) -> None:
    r = _round("r1", "dog", DOG, DIG)
    for tile in r["blind"]["options"]:
        tile["picture"] = None
    (tmp_path / "kit.json").write_text(json.dumps({"kit_version": 1, "kind": {"template_id": "x"}, "rounds": [r]}))
    assert pictures.to_say(load(tmp_path)) == []
