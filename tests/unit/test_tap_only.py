from strataagent.authoring.kinds import round_spec, round_template
from strataagent.roundreview import harness
from strataagent.tap_only import LADDER, NEGATIVE, TAP_ONLY


def test_writers_and_reviewer_are_told_the_rule() -> None:
    for prompt in (round_template.SYSTEM_PROMPT, round_spec.SYSTEM_PROMPT, harness.system_prompt(False, words=False)):
        assert TAP_ONLY in prompt


def test_writers_are_told_when_a_negative_question_may_be_asked_and_to_mark_it() -> None:
    for prompt in (round_template.SYSTEM_PROMPT, round_spec.SYSTEM_PROMPT):
        assert NEGATIVE in prompt
        assert LADDER in prompt
    assert "a first step never asks one" in NEGATIVE
    assert "at least three things" in NEGATIVE
    assert "extensions.negative" in NEGATIVE


def test_a_not_tap_only_blocker_fails_the_review() -> None:
    finding = {"severity": "blocker", "category": "not_tap_only", "title": "Needs drawing", "round": "kind"}
    for kind in (round_template, round_spec):
        passed, _ = kind.review_passes({"completed": True, "findings": [finding]})
        assert not passed


def test_untimed_typing_is_allowed_and_timing_is_not() -> None:
    assert "Typing is fine while nothing times it, as long as the board" in TAP_ONLY
    assert "typing words" not in TAP_ONLY
    assert "never needs exact timing" in TAP_ONLY
