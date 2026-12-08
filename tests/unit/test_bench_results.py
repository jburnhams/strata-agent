from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from strataagent import cli
from strataagent.review import bench_results
from tests.utils.bench_run import PR_KEY, make_run


def test_a_run_is_stored_with_upstreams_scores_and_what_was_missed(tmp_path: Path, db_session: Session) -> None:
    run, golden = make_run(tmp_path)
    summary = bench_results.import_run(db_session, run, golden_dir=golden, judge_cost_usd=0.01)
    assert (summary.name, summary.agent, summary.reviewer_model) == ("run-a", "strata-agent", "test-model")
    assert (summary.judge_model, summary.pr_count, summary.reviewer_cost_usd) == ("strata/judge", 1, 0.25)
    assert (summary.scores.grounded_precision, summary.scores.grounded_recall, summary.time_ms) == (1.0, 0.5, 1500)

    detail = bench_results.get_run(db_session, summary.id)
    assert [g.name for g in detail.by_severity] == ["high"]
    assert detail.by_severity[0].scores.grounded_precision is None
    [pr] = detail.prs
    assert pr.pr_key == PR_KEY
    assert [f.status for f in pr.findings] == ["matched_tp", "novel_fp"]
    # The golden file's false positive is left out; index 1 was covered, index 2 was missed.
    assert [(g.message, g.found) for g in pr.golden] == [
        ("Total ignores quantity.", True),
        ("Empty cart divides by zero.", False),
    ]


def test_the_same_name_replaces_the_earlier_import(tmp_path: Path, db_session: Session) -> None:
    run, golden = make_run(tmp_path, cost=None)
    bench_results.import_run(db_session, run, golden_dir=golden)
    bench_results.import_run(db_session, run, note="again", reviewer_model="other", reviewer_cost_usd=1.0)
    [only] = bench_results.list_runs(db_session)
    assert (only.note, only.reviewer_model, only.reviewer_cost_usd) == ("again", "other", 1.0)
    assert bench_results.get_run(db_session, only.id).prs[0].golden == []


def test_a_golden_folder_from_another_judging_is_refused_before_anything_is_replaced(
    tmp_path: Path, db_session: Session
) -> None:
    run, golden = make_run(tmp_path)
    bench_results.import_run(db_session, run, golden_dir=golden)
    (golden / f"{PR_KEY}.json").write_text('{"findings": []}')
    with pytest.raises(ValueError, match="golden_hash differs"):
        bench_results.import_run(db_session, run, golden_dir=golden, note="second")
    [only] = bench_results.list_runs(db_session)
    assert only.note == ""


def test_a_scored_pr_without_judgment_details_is_refused(tmp_path: Path, db_session: Session) -> None:
    run, _ = make_run(tmp_path)
    (run / "scoring" / "results.details.json").write_text("[]")
    with pytest.raises(ValueError, match="no entry for"):
        bench_results.import_run(db_session, run)
    assert bench_results.list_runs(db_session) == []


def test_a_scored_pr_without_a_findings_file_makes_the_totals_unknown(tmp_path: Path, db_session: Session) -> None:
    run, _ = make_run(tmp_path)
    (run / "findings" / f"{PR_KEY}.json").unlink()
    summary = bench_results.import_run(db_session, run)
    assert (summary.reviewer_cost_usd, summary.time_ms) == (None, None)


def test_an_unknown_cost_stays_unknown(tmp_path: Path, db_session: Session) -> None:
    run, _ = make_run(tmp_path, cost=None)
    assert bench_results.import_run(db_session, run).reviewer_cost_usd is None


def test_a_folder_that_was_not_judged_or_a_missing_run_says_so(tmp_path: Path, db_session: Session) -> None:
    with pytest.raises(ValueError, match=r"no results\.json"):
        bench_results.import_run(db_session, tmp_path)
    (tmp_path / "scoring").mkdir()
    (tmp_path / "scoring" / "results.json").write_text("{")
    with pytest.raises(ValueError, match="is not JSON"):
        bench_results.import_run(db_session, tmp_path)
    with pytest.raises(KeyError, match="no benchmark run 9"):
        bench_results.get_run(db_session, 9)


def test_the_command_imports_and_the_api_serves_it(
    tmp_path: Path, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    run, golden = make_run(tmp_path)
    assert cli.main(["review", "bench-import", str(run), "--golden", str(golden)]) == 0
    assert "run-a: 1 PR(s), GP=100.0% GR=50.0%" in capsys.readouterr().out
    [row] = client.get("/api/bench/runs").json()
    assert client.get(f"/api/bench/runs/{row['id']}").json()["prs"][0]["pr_key"] == PR_KEY
    assert client.get("/api/bench/runs/999").status_code == 404
    with pytest.raises(SystemExit, match=r"no results\.json"):
        cli.main(["review", "bench-import", str(tmp_path / "nothing")])
