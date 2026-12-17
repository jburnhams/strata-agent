"""`review-data compare`: the arms of the reviews on real pull requests and the table that shows them."""

import argparse
import json

import pytest
from sqlalchemy.orm import Session

from strataagent.reviewdata import cli, compare


def test_an_arm_is_the_model_asked_for_the_model_that_served_it_and_the_tool_options_drawn() -> None:
    cfg = {"model": "glm>free", "resolved_models": "glm-5.3", "tool_shares": "History=100", "tool_reveal": ""}
    assert compare.arm_of(json.dumps(cfg)) == ("glm>free", "glm-5.3", "tool_shares=History=100")
    assert compare.arm_of(json.dumps({"model": "small"})) == ("small", "?", "")
    assert compare.arm_of("not json") == ("?", "?", "")


@pytest.mark.parametrize(
    ("lines", "band"), [(0, "<100 lines"), (99, "<100 lines"), (100, "100-499"), (1999, "500-1999"), (2000, "2000+")]
)
def test_size_bands(lines: int, band: str) -> None:
    assert compare.size_band(lines) == band


def test_rows_report_medians_and_means_of_the_finished_reviews_only() -> None:
    arm = compare.Arm(("small", "savant", "", ""))
    arm.runs, arm.failed, arm.stale = 4, 1, 1
    arm.errors, arm.retried, arm.error_kinds = 3, 1, {"quota": 2, "outage": 1}
    arm.prs = {("a/b", 1), ("a/b", 2)}
    arm.seconds, arm.turns, arm.list_usd = [60.0, 180.0], [8, 10], [0.02, 0.04]
    arm.found, arm.posted, arm.third, arm.lines = [2, 4], [2, 3], [0, 1], [50, 150]
    arm.ours_items, arm.ours_resolved = 4, 1
    (row,) = compare.rows([arm])
    assert (row["reviews"], row["prs"], row["failed"], row["stale"], row["finished"]) == (4, 2, 1, 1, 2)
    assert (row["errors"], row["retried"], row["error_kinds"]) == (3, 1, {"quota": 2, "outage": 1})
    assert (row["median_minutes"], row["turns"], row["list_usd"]) == (2.0, 9, 0.03)
    assert (row["found"], row["posted"], row["third_party"], row["changed_lines"]) == (3, 2.5, 0.5, 100)
    assert row["resolved_share"] == 0.25
    text = compare.render([row])
    assert "small" in text
    assert "25%" in text


def test_an_arm_with_no_finished_review_has_blanks_not_zeros() -> None:
    arm = compare.Arm(("glm", "?", "", ""))
    arm.runs = arm.failed = 2
    (row,) = compare.rows([arm])
    assert (row["median_minutes"], row["posted"], row["resolved_share"]) == (None, None, None)
    assert " -" in compare.render([row])


def test_the_command_prints_json_for_an_empty_store(db_session: Session, capsys: pytest.CaptureFixture[str]) -> None:
    args = argparse.Namespace(since=None, ours=compare.OURS, third=None, by_size=True, json=True)
    assert cli.cmd_compare(args) == 0
    assert json.loads(capsys.readouterr().out) == []


@pytest.mark.parametrize(
    ("outcome", "kind"),
    [
        ('{"error": "opencode 5h has 10% left (the reserve is 10%): the call is not made"}', "quota"),
        ('{"error": "OpenCode API 503: Inference admission is unavailable"}', "outage"),
        ('{"error": "empty response (finish length)"}', "empty answer"),
        ('{"error": "something odd"}', "other"),
        (None, "other"),
        ("not json", "other"),
    ],
)
def test_error_kinds(outcome: str | None, kind: str) -> None:
    assert compare.error_kind(outcome) == kind
