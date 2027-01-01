"""A round is written and judged for the school year of its band."""

from typing import Any

from strataagent import school_years, tap_only
from strataagent.roundreview.findings import year_gate

SAID: dict[str, Any] = {
    "in_class": "Two ribbons laid side by side: which is longer?",
    "fits": False,
    "unfit_steps": [1],
    "why": "Three routes of straight and slanted lines ask for more than that.",
    "smallest_start": "Two ribbons, one plainly longer: tap the longer one.",
    "starts_there": True,
    "instead": "Two paths, one plainly longer.",
}


def _major(category: str) -> dict[str, Any]:
    return {"round": "kind", "severity": "major", "category": category, "title": "Not for Reception",
            "body": "It asks for more than that.", "evidence": "three routes"}  # fmt: skip


def test_a_band_names_its_year_and_writers_are_told_them_all() -> None:
    assert school_years.of({"band": {"id": "L0.3"}}) == "Reception (age 4 to 5)"
    assert school_years.of({"band": {"id": "L9.9"}}) is None
    assert school_years.of({}) is None
    assert all(year in tap_only.WRITER for year in school_years.YEARS.values())


def test_a_round_that_does_not_suit_its_year_needs_a_major_finding_and_what_to_ask_instead() -> None:
    assert "major finding" in " ".join(year_gate({"year_check": SAID, "findings": []}))
    assert "major finding" in " ".join(year_gate({"year_check": SAID, "findings": [_major("visual")]}))
    assert year_gate({"year_check": SAID, "findings": [_major("level")]}) == []
    assert "`instead`" in year_gate({"year_check": {**SAID, "instead": " "}, "findings": [_major("skill")]})[0]


def test_one_unfit_step_is_not_hidden_by_saying_the_kind_fits() -> None:
    assert year_gate({"year_check": {**SAID, "fits": True}, "findings": []}) != []
    assert year_gate({"year_check": {**SAID, "fits": True, "unfit_steps": []}, "findings": []}) == []


def test_a_missing_or_half_said_check_is_refused_with_every_field() -> None:
    assert "`year_check` is required" in year_gate({})[0]
    told = " ".join(year_gate({"year_check": {"fits": True}}))
    assert "in_class" in told
    assert "why" in told


def test_a_first_step_that_could_be_smaller_is_a_major_finding_unless_the_skill_was_met_before() -> None:
    big = {**SAID, "fits": True, "unfit_steps": [], "starts_there": False}
    assert "smallest way to introduce" in year_gate({"year_check": big, "findings": []})[0]
    assert year_gate({"year_check": big, "findings": [_major("level")]}) == []
    assert year_gate({"year_check": big, "findings": []}, starts=False) == []
    assert "`smallest_start`" in year_gate({"year_check": {**big, "smallest_start": ""}, "findings": []})[0]
