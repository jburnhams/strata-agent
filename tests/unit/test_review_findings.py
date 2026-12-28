from pathlib import Path
from typing import Any

import pytest
from strata_python.gitrepo import checkout

from strataagent.review import findings, post
from strataagent.review.diff import ReviewDiff, build_diff
from tests.utils.gitfixtures import make_remote


@pytest.fixture
def diff(tmp_path: Path) -> ReviewDiff:
    r = make_remote(tmp_path)
    return build_diff(checkout(r.url, r.head, r.main_tip, tmp_path / "work"))


def finding(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "path": "src/app.py",
        "line": 4,
        "severity": "major",
        "category": "bug",
        "title": "qty is not validated",
        "body": "item.qty can be None here, which raises TypeError.",
        "evidence": "ReadFile src/app.py 1-20; Grep qty",
    }
    base.update(over)
    return base


def test_a_well_anchored_finding_passes(diff: ReviewDiff) -> None:
    assert findings.gate(diff, {"findings": [finding()]}) == []
    assert findings.gate(diff, {"findings": []}) == []


def test_a_line_outside_the_diff_moves_to_a_near_one_or_to_the_file(diff: ReviewDiff) -> None:
    shown = diff.file("src/app.py")
    assert shown is not None
    last = max(shown.anchors)
    args = {"findings": [finding(line=last + findings.SNAP_LINES), finding(line=99, end_line=120, title="far away")]}
    assert findings.gate(diff, args) == []
    near, far = args["findings"]
    assert near["line"] == last
    assert near["body"].startswith(f"(Line {last + findings.SNAP_LINES}.) ")
    assert far["line"] == 99
    assert far["file_level"]
    assert "end_line" not in far


def test_an_unchanged_file_is_refused_and_an_elided_one_takes_the_finding_on_the_file(diff: ReviewDiff) -> None:
    assert "not a changed file" in findings.gate(diff, {"findings": [finding(path="other.txt")]})[0]
    args = {"findings": [finding(path="uv.lock", line=1)]}
    assert findings.gate(diff, args) == []
    assert args["findings"][0]["file_level"]
    assert findings.gate(diff, {"findings": "no"}) == [
        "`findings` must be a list (an empty list when there is nothing to report)."
    ]


def test_a_file_level_finding_goes_in_the_review_body(diff: ReviewDiff) -> None:
    args = {"findings": [finding(path="uv.lock", line=1, file_level=True)]}
    assert findings.gate(diff, args) == []
    assert "repeats" in findings.gate(diff, {"findings": args["findings"] * 2})[0]
    assert findings.gate(diff, {"findings": [finding(path="other.txt", file_level=True)]})
    found, _ = findings.parse_findings(args["findings"])
    plan = post.plan_post(findings.ReviewReport(summary="Fine.", findings=found), [], head_sha="a" * 40, model="m")
    assert plan.comments == []
    assert plan.worth_posting
    assert "**uv.lock:1**" in plan.body
    assert "1 finding below." in plan.body


def test_malformed_findings_are_problems_not_crashes(diff: ReviewDiff) -> None:
    problems = findings.gate(diff, {"findings": [{"path": "src/app.py"}, {"severity": "huge"}, 7]})
    assert len(problems) == 3
    assert findings.gate(diff, {"findings": "none"}) == [
        "`findings` must be a list (an empty list when there is nothing to report)."
    ]


def test_duplicates_span_order_and_the_cap(diff: ReviewDiff) -> None:
    assert "repeats an earlier finding" in findings.gate(diff, {"findings": [finding(), finding()]})[0]
    many = [finding(line=4, title=f"distinct problem number {n}") for n in range(findings.MAX_FINDINGS + 1)]
    assert "strongest" in findings.gate(diff, {"findings": many})[0]


def test_parse_findings_accepts_none() -> None:
    assert findings.parse_findings(None) == ([], [])


def test_a_range_that_cannot_be_posted_loses_its_end(diff: ReviewDiff) -> None:
    for end in (900, 2):
        args = {"findings": [finding(end_line=end)]}
        assert findings.gate(diff, args) == []
        assert "end_line" not in args["findings"][0]
