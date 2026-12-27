"""An answer in the wrong shape is read for what it says, never made right."""

from strataagent.roundreview import shapes


def test_a_wrapped_board_takes_a_bare_answer_with_tokens_from_a_string() -> None:
    example = {"sentences": [["10", "\u2212", "2", "=", "8"]]}
    assert shapes.fit({"sentences": [["10 - 2 = 8"]]}, example, {}) == example
    assert shapes.fit({"ids": ["cal"]}, {"answer": {"ids": ["ann"]}, "events": []}, {}) == {
        "answer": {"ids": ["cal"]},
        "events": [],
    }


def test_numbers_sides_and_blanks() -> None:
    assert shapes.fit({"n": "5"}, {"n": 4}, {}) == {"n": 5}
    compare = {"kind": "comparison_count", "ids": [["boat"], ["ball"]]}
    assert shapes.fit({"side": "ball", "difference": "3"}, {"side": "a", "difference": 1}, compare) == {
        "side": "b",
        "difference": 3,
    }
    bond = {"kind": "part_whole", "rows": [{"whole": 8, "parts": [7, None]}]}
    assert shapes.fit({"rows": [["1"]]}, {"rows": [[7, 1]]}, bond) == {"rows": [[7, 1]]}
    assert shapes.fit({"rows": [["2"]]}, {"rows": [[7, 1]]}, bond) == {"rows": [[7, 2]]}
    extra = shapes.fit({"rows": [["1"], ["9"]]}, {"rows": [[7, 1]]}, bond)
    assert extra == {"rows": [[7, 1], [9]]}
