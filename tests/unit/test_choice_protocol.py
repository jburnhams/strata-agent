from fractions import Fraction

import pytest

from strataagent import choice_protocol as choices


def test_named_choices_are_stable_and_preserve_order_and_zero_weights() -> None:
    a = choices.select("a-namespace", ("octo/app", 7), {"normal": 0, "extended": 50, "other": 50})
    repeated = choices.select("a-namespace", ("octo/app", 7), {"normal": 0, "extended": 50, "other": 50})
    different = choices.select("another-namespace", ("octo/app", 7), {"normal": 0, "extended": 50, "other": 50})
    assert a == repeated
    assert a.draw != different.draw
    assert a.selection in ("extended", "other")
    assert [option.name for option in a.options] == ["normal", "extended", "other"]
    assert choices.probability(a, "normal") == 0
    assert choices.probability(a, "extended") == choices.probability(a, "other") == 0.5
    assert choices.decode_event(a.model_dump(mode="json")) == a


def test_binding_protocol_is_not_an_implicit_fallback_to_another_option() -> None:
    ternary = choices.select("three-options", (1,), {"a": 0, "b": 0, "c": 100})
    assert ternary.selection == ternary.binding_result == "c"
    empty = choices.decode_event(
        {**ternary.model_dump(mode="json"), "selection": None, "binding_result": None, "never_applied": True}
    )
    assert empty.binding_result is None
    unavailable = choices.select("three-options", (1,), {"a": 0, "b": 0, "c": 100}, never=True)
    assert unavailable.selection == "c"
    assert unavailable.binding_result is None
    invited = choices.select("three-options", (1,), {"a": 0, "b": 0, "c": 100}, invited=True, support=Fraction(3, 5))
    assert invited.binding_result == invited.selection


def test_choices_validate_their_seed_roster_and_binding_data() -> None:
    event = choices.select("p", ("octo/app", 1), {"a": 50, "b": 50})
    with pytest.raises(ValueError, match="indexed namespace draw"):
        choices.decode_event({**event.model_dump(mode="json"), "selection": None, "binding_result": None})
    with pytest.raises(ValueError, match="one hundred"):
        choices.select("p", (1,), {})
    with pytest.raises(ValueError, match="one hundred"):
        choices.select("p", (1,), {str(i): 1 for i in range(101)})
    with pytest.raises(ValueError, match="non-negative integer"):
        choices.select("p", (1,), {"a": True})
    with pytest.raises(ValueError, match="Unknown choice option"):
        choices.probability(event, "unavailable")
    all_zero = choices.select("never-binding", (1,), {"a": 0, "b": 0}, never=True)
    assert all_zero.selection is None
    assert all_zero.binding_result is None
    invited = choices.select(
        "empty-invitation", (1,), {"a": 0, "b": 0}, invited=True, support=Fraction(3, 5)
    )
    assert invited.invited
    assert invited.support == Fraction(3, 5)
    assert choices.decode_event(invited.model_dump(mode="json")) == invited


def test_replay_rejects_every_inconsistent_roster_or_binding_claim() -> None:
    event = choices.select("p", (1,), {"a": 50, "b": 50})
    data = event.model_dump(mode="json")
    other = next(name for name in ("a", "b") if name != event.selection)
    with pytest.raises(ValueError, match="unique names"):
        choices.decode_event({**data, "options": [data["options"][0], data["options"][0]]})
    with pytest.raises(ValueError, match="Selection must be"):
        choices.decode_event({**data, "selection": "missing", "binding_result": None})
    unavailable = choices.select("p", (1,), {"a": 50, "b": 50}, never=True)
    with pytest.raises(ValueError, match="never leaves"):
        choices.decode_event({**unavailable.model_dump(mode="json"), "binding_result": unavailable.selection})
    with pytest.raises(ValueError, match="cannot invent"):
        choices.decode_event({**data, "binding_result": other})
    with pytest.raises(ValueError, match="Support or invitation"):
        choices.decode_event({**data, "invited": True, "binding_result": None})
    with pytest.raises(ValueError, match="One to one hundred"):
        choices.select("", (1,), {"a": 100})
    with pytest.raises(ValueError, match="non-empty names"):
        choices.select("p", (1,), {"": 100})


def test_zero_share_selection_and_probability_never_fall_back_to_another_option() -> None:
    event = choices.select("zero", (1,), {"a": 0, "b": 100}, never=True)
    with pytest.raises(ValueError, match="exact draw interval"):
        choices.decode_event({**event.model_dump(mode="json"), "selection": "a"})
    all_zero = choices.select("zero", (1,), {"a": 0, "b": 0}, never=True)
    replayed = choices.decode_event({**all_zero.model_dump(mode="json"), "never_applied": False})
    assert replayed.selection is None
    with pytest.raises(ValueError, match="indexed namespace draw"):
        choices.decode_event(
            {**all_zero.model_dump(mode="json"), "never_applied": False, "draw": (all_zero.draw + 1) % choices.DIM}
        )
    with pytest.raises(ValueError, match="zero-total roster"):
        choices.probability(all_zero, "a")


def test_replay_preserves_exact_support_and_rejects_invalid_rosters() -> None:
    event = choices.select("exact", (1,), {"a": 1, "b": 2}, support=Fraction(1, 3))
    decoded = choices.decode_event(event.model_dump(mode="json"))
    assert decoded == event
    assert decoded.support == Fraction(1, 3)
    raw = event.model_dump(mode="json")
    with pytest.raises(ValueError, match="valid integer"):
        choices.decode_event({**raw, "draw": "not-an-index"})
    with pytest.raises(ValueError, match="at least 1 item"):
        choices.decode_event({**raw, "options": []})
    with pytest.raises(ValueError, match="outside the option's exact draw interval"):
        choices.decode_event(
            {**raw, "options": [{**raw["options"][0], "weight": 0}, {**raw["options"][1], "weight": 0}]}
        )
