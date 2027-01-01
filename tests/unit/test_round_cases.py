"""The reviewer scored on rounds whose faults are known, and on good rounds it must leave alone."""

import json
from pathlib import Path
from typing import Any

import pytest

from strataagent.roundreview import cases
from strataagent.roundreview.findings import Finding

SORT = {"fault": "ten numbers at once", "categories": ["level"], "words": ["too many", "how many"]}
NAMES = {"fault": "names to read", "categories": ["level", "aids"], "words": ["names"]}


def _found(title: str, category: Any = "level", severity: Any = "major", rid: str = "r1") -> Finding:
    return Finding(
        round=rid, severity=severity, category=category, title=title, body="a longer body", evidence="seen there"
    )


def _folder(root: Path) -> Path:
    numbers = {"matching": [3, 11, 17], "complement": [8, 14, 20]}
    rounds = [{"id": "r1", "level": 0, "blind": {"prompt": "Odd or even?"}, "key": {"example": numbers}}]
    for name, held in (("odd", rounds), ("fine", [])):
        (root / name).mkdir()
        doc = {"kit_version": 1, "guide": "g", "kind": {"skills": [{"domain": "maths"}]}, "rounds": held}
        (root / name / "kit.json").write_text(json.dumps(doc), encoding="utf-8")
    listed = {
        "source": "a day of play",
        "cases": [
            {"id": "odd or even", "kit": "odd", "must_find": [SORT, NAMES], "first_review": {"result": "clean"}},
            {"id": "control", "kit": "fine", "must_find": []},
        ],
    }
    (root / cases.LIST).write_text(json.dumps(listed), encoding="utf-8")
    return root


def test_a_fault_needs_a_finding_that_withdraws_the_round_in_its_category_and_words() -> None:
    names = cases.Fault.model_validate({**NAMES, "seen_in": "screenshot"})
    assert cases.finds(names, _found("Names must be read"))
    assert cases.finds(names, _found("Names must be read", "aids", "blocker", "kind"))
    assert not cases.finds(names, _found("Names must be read", severity="minor"))
    assert not cases.finds(names, _found("Names must be read", "visual"))
    assert not cases.finds(names, _found("Too many at once"))


def test_cases_are_scored_and_a_major_finding_on_a_control_is_a_false_alarm(tmp_path: Path) -> None:
    said = {"odd": [_found("Names must be read")], "fine": [_found("Odd colours", "visual")]}
    odd, control = cases.run(_folder(tmp_path), lambda kit: (said[kit.name], 0.25))
    assert (odd.found, odd.missed, odd.passed) == (["names to read"], ["ten numbers at once"], False)
    assert (control.false_alarms, control.passed) == (["r1: Odd colours"], False)
    told = cases.told([odd, control])
    assert "faults found 1 of 2; controls with a false alarm 1 of 1; $0.5000" in told


def test_code_alone_is_scored_for_nothing_and_a_failed_review_does_not_stop_the_rest(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    (odd,) = cases.run(folder, None, ["odd or even"])
    assert (odd.found, odd.by_code, odd.missed) == ([SORT["fault"]], [SORT["fault"]], [NAMES["fault"]])

    def review(kit: Path) -> tuple[list[Finding], float]:
        if kit.name == "odd":
            raise RuntimeError("no answer")
        return [], 0.1

    failed, control = cases.run(folder, review)
    assert (failed.error, len(failed.missed), control.passed) == ("no answer", 2, True)


def test_what_a_review_cost_is_kept_when_it_does_not_finish(tmp_path: Path) -> None:
    def review(kit: Path) -> tuple[list[Finding], float]:
        raise cases.Unfinished("out of turns", 0.4)

    (odd, _control) = cases.run(_folder(tmp_path), review)
    assert (odd.error, odd.cost_usd) == ("out of turns", 0.4)


@pytest.mark.parametrize(
    ("report", "alarm"),
    [
        ('{"rounds": [{"id": "r1", "issues": [{"code": "STUCK", "severity": "error", "message": "stuck"}]}]}', "STUCK"),
        ("{bad", "RENDER_CHECKS_INVALID"),
        ('{"rounds": 123}', "RENDER_CHECKS_INVALID"),
    ],
)
def test_the_browsers_findings_are_scored_and_a_report_it_cannot_read_is_one(
    tmp_path: Path, report: str, alarm: str
) -> None:
    folder = _folder(tmp_path)
    (folder / "fine" / "render-report.json").write_text(report, encoding="utf-8")
    for review in (None, lambda kit: ([], 0.0)):  # pyright: ignore[reportUnknownLambdaType, reportUnknownVariableType]
        (control,) = cases.run(folder, review, ["control"])  # pyright: ignore[reportUnknownArgumentType]
        assert len(control.false_alarms) == 1
        assert alarm in control.false_alarms[0]


def test_a_missing_list_kit_or_name_is_said_before_anything_runs(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"holds no cases\.json"):
        cases.run(tmp_path, None)
    folder = _folder(tmp_path)
    with pytest.raises(ValueError, match="No case named nothing"):
        cases.run(folder, None, ["nothing"])
    (folder / "fine" / "kit.json").unlink()
    with pytest.raises(ValueError, match=r"No kit\.json in fine"):
        cases.run(folder, None)


def test_the_cli_scores_a_folder(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from strataagent.cli import main

    folder = _folder(tmp_path)
    assert main(["round-review", "cases", str(folder), "--counted-only"]) == 1
    assert "found (by code): ten numbers at once" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="usage"):
        main(["round-review", "cases"])
