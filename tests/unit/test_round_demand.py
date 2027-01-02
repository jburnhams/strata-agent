"""What a round asks a learner to hold, counted from the kit, on the rounds reviews passed and a learner found too hard."""

import json
from pathlib import Path
from typing import Any

import pytest

from strataagent.roundreview import demand, findings, harness
from strataagent.roundreview.kit import Kit

ODD_EVEN = {"id": "maths.number.multiplication.odd_even", "role": "primary", "domain": "maths"}


def _kit(rounds: list[dict[str, Any]], skill: dict[str, Any] = ODD_EVEN, band: str | None = "L1.1", **kind: Any) -> Kit:
    return Kit(Path(), {"kind": {"skills": [skill], "band": {"id": band}, **kind}, "rounds": rounds})


def _sort(step: int, *numbers: int) -> dict[str, Any]:
    odd, even = [n for n in numbers if n % 2], [n for n in numbers if not n % 2]
    return {
        "id": f"classification-L{step}", "level": step,
        "blind": {"prompt": "Odd or even?", "stimulus": {"kind": "classification", "values": list(numbers)}},
        "key": {"kind": "verifier_check", "example": {"matching": odd, "complement": even}},
    }  # fmt: skip


def _line(*names: str, kinds: tuple[str, ...] = ("person",)) -> dict[str, Any]:
    items = [
        {"id": n.lower(), "name": n, "kind": kinds[i % len(kinds)], "row": 0, "col": i} for i, n in enumerate(names)
    ]
    return {
        "id": "position-L1", "level": 1,
        "blind": {"prompt": "How many are between Hal and Ann?", "stimulus": {"items": items}},
        "key": {"kind": "verifier_check", "example": {"answer": {"n": 0}, "events": []}},
    }  # fmt: skip


def _titles(kit: Kit) -> list[str]:
    found = demand.findings(kit)
    assert all((f.severity, f.category) == ("major", "level") for f in found)
    return [f"{f.round}: {f.title}" for f in found]


def test_sorting_six_numbers_then_eight_to_fifty_is_too_much_at_both_steps() -> None:
    kit = _kit([_sort(0, 3, 8, 11, 14, 17, 20), _sort(1, 15, 22, 33, 32, 50, 16, 7, 38)])
    assert _titles(kit) == [
        "kind: The first step asks for too many answers",
        "kind: Step 1 is too big a jump from step 0",
    ]
    told = demand.text(kit)
    assert "Step 1: 8 answers to give in a round, numbers up to 50" in told
    assert "leave these out of yours" in told


def test_a_second_step_sampled_alone_is_held_to_its_own_limit() -> None:
    assert _titles(_kit([_sort(1, 15, 22, 33, 32, 50, 16, 7, 38)])) == ["kind: Step 1 asks for too many answers"]
    assert _titles(_kit([_sort(1, 15, 22, 33)])) == []


def test_one_single_digit_number_then_a_few_is_a_fair_start() -> None:
    kit = _kit([_sort(0, 7), _sort(1, 4, 9), _sort(2, 3, 6, 11, 14)])
    assert _titles(kit) == []
    assert "1 answer to give" in demand.text(kit)


def test_a_first_steps_numbers_are_held_to_its_band_for_maths_only() -> None:
    assert _titles(_kit([_sort(0, 24)])) == ["kind: The first step uses numbers too large for its band"]
    assert _titles(_kit([_sort(0, 24)], band="L1.2")) == []
    assert _titles(_kit([_sort(0, 24)], band=None)) == []
    assert _titles(_kit([_sort(0, 24)], skill={"id": "science.space", "role": "primary"})) == []
    assert _titles(_kit([_sort(0, 24)], held_out=True)) == []  # a second form has no first step


def test_people_drawn_the_same_need_their_names_read() -> None:
    hal = _line("Hal", "Ann", "Ben", "Cal", "Dee")
    assert _titles(_kit([hal])) == ["position-L1: Only printed names tell the things apart"]
    assert "Hal, Ann, Ben" in demand.findings(_kit([hal]))[0].body
    assert _titles(_kit([_line("Cat", "Dog", "Cow", kinds=("cat", "dog", "cow"))])) == []
    assert _titles(_kit([hal], band="L2.1")) == []
    assert _titles(_kit([hal], skill={"id": "english.word_reading.names", "role": "primary"})) == []


def test_answers_are_counted_as_a_learner_gives_them() -> None:
    def answers(key: dict[str, Any]) -> int:
        return demand.of({"id": "r", "level": 0, "blind": {}, "key": key}).answers

    assert answers({"kind": "choose", "answer": "a"}) == 1
    assert answers({"kind": "place", "places": [{"holds": 2}, {"holds": 1}]}) == 3
    assert answers({"example": {"rows": [["duck", "ball", "duck"]]}}) == 3  # one row of three
    assert answers({"example": {"sentences": [["2", "+", "8"], ["8", "+", "2"]]}}) == 2
    assert answers({"example": None}) == 1


def test_a_time_or_a_decimal_is_not_a_large_number() -> None:
    def largest(prompt: str) -> int | None:
        return demand.of({"id": "r", "blind": {"prompt": prompt, "lead": ["It is 10:45."]}, "key": {}}).largest

    assert largest("Is 7 more than 3?") == 7
    assert largest("Which clock says 8:25?") is None
    assert largest("Find 3.75.") is None


def _level(step: int = 0, **kw: Any) -> dict[str, Any]:
    return {
        "step": step,
        "does": "sorts 8 numbers",
        "answers_by": "choice",
        "must_read": "",
        "manages": True,
        "why": "more of them",
    } | kw


def _why(*levels: dict[str, Any], found: list[dict[str, Any]] | None = None, **kw: Any) -> str:
    return " ".join(findings.level_gate({"level_check": list(levels), "findings": found or []}, steps={0, 1}, **kw))


def test_a_review_answers_for_every_step_and_reports_what_it_says_is_too_hard() -> None:
    def finding(severity: str) -> dict[str, Any]:
        return {"round": "kind", "severity": severity, "category": "level", "title": "Too hard",
                "body": "A learner would not manage it.", "evidence": "the board"}  # fmt: skip

    assert "required" in " ".join(findings.level_gate({}, steps={0}))
    assert "level_check 1: manages" in _why({"step": 0, "does": "sorts", "answers_by": "choice", "why": "more"})
    assert "nothing of step 1" in _why(_level())
    assert not _why(_level(), _level(1))
    hard = _level(1, manages=False)
    assert "would not manage step 1" in _why(_level(), hard)
    assert "would not manage step 1" in _why(_level(), hard, found=[finding("minor")])  # what let these rounds through
    assert not _why(_level(), hard, found=[finding("major")])
    assert not _why(_level(), hard, counted=demand.findings(_kit([_sort(0, 1, 2, 3, 4, 5, 6)])))
    names = _level(1, must_read="Hal, Ann")
    assert "needs words read" in _why(_level(), names)
    assert not _why(_level(), names, reading=True)


def test_entries_come_after_multiple_choice() -> None:
    typed = _level(answers_by="one_entry")
    assert "first step is multiple choice" in _why(typed, _level(1))
    assert not _why(typed, _level(1), starts=False)
    assert "Step 1 takes several entries" in _why(_level(), _level(1, answers_by="several_entries"))
    assert not _why(_level(), _level(1, answers_by="one_entry"))
    assert not _why(_level(answers_by="placing"), _level(1))


def test_boxes_to_type_in_are_held_to_the_mouse_and_to_the_order_of_steps(tmp_path: Path) -> None:
    def titles(*boards: dict[str, Any], **kind: Any) -> list[str]:
        kit = _kit([_sort(0, 5), _sort(1, 7)], **kind)
        kit.root = tmp_path
        seen = [{"id": f"classification-L{n}", "issues": [], "board": b} for n, b in enumerate(boards)]
        (tmp_path / "render-report.json").write_text(json.dumps({"ok": True, "rounds": seen}))
        return [f.title for f in demand.findings(kit)]

    choice, one, two = ({"boxes": n, "keys": True} for n in (0, 1, 2))
    assert titles(choice, one) == []
    assert titles(one, one) == ["The first step is not multiple choice"]
    assert titles(choice, two) == ["The second step takes several entries"]
    assert titles(one, two, follows="odd_even") == []
    assert titles(choice, {"boxes": 1, "keys": False}) == ["Needs a keyboard"]
    kit = _kit([_sort(0, 5)])
    kit.root = tmp_path
    for text in ("not json", "[]", '{"rounds": [1, {"id": "x"}]}'):
        (tmp_path / "render-report.json").write_text(text)
        assert demand.findings(kit) == []


def test_the_reviewer_is_told_that_too_hard_is_never_minor() -> None:
    told = harness.system_prompt(False, words=False)
    assert "Too hard is never minor" in told
    assert "`level_check`" in told


def test_one_overfull_round_is_enough_at_a_first_step() -> None:
    kit = _kit([_sort(0, 1, 2), _sort(0, 3, 4), _sort(0, 1, 2, 3, 4, 5, 6, 7, 8)])
    assert any("The first step asks for too many answers" in t for t in _titles(kit))


@pytest.mark.parametrize("skill", ["english.oral.follow_instructions", "english.grammar.plurals"])
def test_english_that_is_not_reading_may_not_rest_on_printed_names(skill: str) -> None:
    kit = _kit([_line("Hal", "Ann", "Eve")], skill={"id": skill, "role": "primary"}, band="L0.4")
    assert any("Only printed names tell the things apart" in t for t in _titles(kit))


def _hard(rid: str, severity: Any = "minor", too_hard: bool | None = True) -> findings.Finding:
    return findings.Finding(round=rid, severity=severity, category="level", title=f"Level of {rid}",
                            body="What the learner meets.", evidence="the board", too_hard=too_hard)  # fmt: skip


def test_every_round_a_review_calls_too_hard_is_withdrawn() -> None:
    steps = {"a": 0, "b": 1, "c": 1}

    def major(found: list[findings.Finding], *levels: dict[str, Any], **kw: Any) -> list[str]:
        checks = findings.parse_level(list(levels))[0]
        got = findings.withdraw_too_hard(found, checks, kw.pop("year", None), steps=steps, **kw)
        return sorted(f.round for f in got if f.severity == "major")

    assert major([_hard("a"), _hard("b", too_hard=False)]) == ["a"]  # called minor, and too hard all the same
    hard = _level(1, manages=False)
    assert major([_hard("b", "major")], _level(), hard) == ["b", "c"]  # one finding had left `c` to be played
    assert major([], _level(), hard, counted=[_hard("kind", "major")]) == []  # the whole kind is held already
    later = _hard("kind", "major").model_copy(update={"steps": [4]})
    assert major([later], _level(), hard) == ["b", "c", "kind"]  # step 4's fault does not answer for step 1
    both = later.model_copy(update={"steps": [1, 4]})
    assert major([both], _level(), hard) == ["kind"]
    names = _level(1, must_read="Hal, Ann")
    assert major([], _level(), names) == ["b", "c"]
    assert major([], _level(), names, reading=True) == []
    year = findings.YearCheck(
        in_class="Two ribbons, side by side.", fits=False, unfit_steps=[0], why="Three routes....."
    )
    assert major([], _level(), year=year) == ["a"]
    assert major([], _level(), year=year.model_copy(update={"unfit_steps": []})) == ["a", "b", "c"]
    assert major([], _level(), year=year.model_copy(update={"fits": True, "unfit_steps": []})) == []


def test_a_level_finding_that_does_not_hold_a_round_says_which_way_it_is_wrong() -> None:
    def why(f: findings.Finding) -> str:
        args = {"findings": [f.model_dump(mode="json")]}
        return " ".join(findings.gate(args, round_ids={"a"}, untried=[], unseen=[]))

    assert "say `too_hard`" in why(_hard("a", too_hard=None))
    assert not why(_hard("a", too_hard=False))
    assert not why(_hard("a", "major", too_hard=None))
    assert "which steps it is about" in why(_hard("kind", "major"))
    assert not why(_hard("kind", "major").model_copy(update={"steps": [4]}))
