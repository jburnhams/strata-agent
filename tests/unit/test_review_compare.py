"""`review-data compare`: the arms of the reviews on real pull requests and the table that shows them."""

import argparse
import datetime
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from strataagent.models import AgentRun, PipelineRun, PrReview, RdItem, RdPr, RdReviewRun
from strataagent.reviewdata import cli, compare


def test_an_arm_is_the_model_asked_for_the_model_that_served_it_and_the_tool_options_drawn() -> None:
    cfg = {"model": "glm>free", "resolved_models": "glm-5.3", "tool_shares": "History=100", "tool_reveal": ""}
    assert compare.arm_of(json.dumps(cfg)) == ("glm>free", "glm-5.3", "tool_shares=History=100")
    assert compare.arm_of(json.dumps({"model": "small"})) == ("small", "?", "")
    assert compare.arm_of("not json") == ("?", "?", "")
    assert compare.arm_of(json.dumps({"model": "small", "context_cope": "compact"})) == (
        "small",
        "?",
        "context_cope=compact",
    )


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
    arm.peaks, arm.compactions, arm.switches = [80_000, 120_000], [0, 2], [0, 1]
    (row,) = compare.rows([arm])
    assert (row["peak_context"], row["compactions"], row["switches"]) == (100_000, 1, 0.5)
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
    assert (row["peak_context"], row["compactions"], row["switches"]) == (None, None, None)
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


NOW = datetime.datetime(2026, 12, 17, 9, 0, tzinfo=datetime.UTC)
SINCE = datetime.datetime(2026, 12, 17, 0, 0, tzinfo=datetime.UTC)


def seed(s: Session) -> dict[str, int]:
    """Three reviews: GLM on a small PR (an outage first, then done, with a third-party finding and one of ours resolved), GLM on a big PR
    that ended failed on a quota refusal, and Savant on the small PR's other head that went stale."""
    ids: dict[str, int] = {}
    pr_small = RdPr(
        repo="me/app", number=1, title="t", author="a", author_is_bot=False, state="OPEN", draft=False, created=NOW,
        head_sha="a" * 40, base_ref="main", additions=30, deletions=10, changed_files=1, commits=1, body_chars=0,
        labels_json="[]", features_json="{}", features_version="f2", github_updated=NOW, collected=NOW,
    )  # fmt: skip
    pr_big = RdPr(
        repo="me/app", number=2, title="t", author="a", author_is_bot=False, state="OPEN", draft=False, created=NOW,
        head_sha="b" * 40, base_ref="main", additions=2500, deletions=0, changed_files=9, commits=1, body_chars=0,
        labels_json="[]", features_json="{}", features_version="f2", github_updated=NOW, collected=NOW,
    )  # fmt: skip
    s.add_all([pr_small, pr_big])
    s.commit()

    def review(number: int, head: str, status: str, model: str, served: str, *, errors: list[str]) -> RdReviewRun:
        pipe = PipelineRun(
            pipeline_name="review", status="done", current_stage=0, state_json="{}", input_json="{}", output_json="{}",
            created=NOW, updated=NOW,
        )  # fmt: skip
        s.add(pipe)
        s.commit()
        for outcome in errors:
            s.add(
                AgentRun(
                    template_name="t", template_version=1, status="failed", priority="high", model=model, spec_json="{}",
                    state_json="{}", pipeline_run_id=pipe.id, outcome_json=outcome, resolved_model=None,
                    pending_llm_job_id=None, parent_run_id=None, stage_name=None,
                )
            )  # fmt: skip
        pr = PrReview(
            repo="me/app",
            number=number,
            head_sha=head,
            status=status,
            created=NOW,
            updated=NOW,
            pipeline_run_id=pipe.id,
        )
        s.add(pr)
        s.commit()
        run = RdReviewRun(
            pr_review_id=pr.id, repo="me/app", number=number, head_sha=head, config_id="c", created=NOW,
            config_json=json.dumps({"model": model, "resolved_models": served}), features_json="{}", features_version="f2",
            status=status, findings_total=3, findings_posted=2, tokens_in=1, tokens_out=1, cache_read=0, turns=10,
            cost_usd=0.0, list_cost_usd=0.5, seconds=600.0,
        )  # fmt: skip
        s.add(run)
        s.commit()
        ids[f"{number}{status}"] = pr.id
        return run

    review(1, "a" * 40, "done", "glm", "glm-5.3", errors=['{"error": "OpenCode API 503: down"}'])
    review(2, "b" * 40, "failed", "glm", "glm-5.3", errors=['{"error": "the reserve is 10%: the call is not made"}'])
    review(1, "c" * 40, "stale", "small", "savant", errors=[])
    for who, resolved, kind in (
        ("coderabbitai", False, "inline"),
        ("strata-agent", True, "inline"),
        ("coderabbitai", False, "review"),
    ):
        s.add(
            RdItem(
                pr_id=pr_small.id, kind=kind, github_id=len(who) + int(resolved) + len(kind), reviewer=who,
                reviewer_is_bot=True, created=NOW, body="x", commit_sha="a" * 40, resolved=resolved, cls="finding",
            )
        )  # fmt: skip
    s.commit()
    return ids


def test_build_counts_failures_errors_and_retries_and_the_others_findings_on_the_same_head(db_session: Session) -> None:
    seed(db_session)
    table = {(r["model"], r["size"]): r for r in compare.rows(compare.build(db_session, since=SINCE, by_size=True))}
    small = table[("glm", "<100 lines")]
    assert (small["reviews"], small["failed"], small["errors"], small["retried"]) == (
        1,
        0,
        1,
        1,
    )  # recovered after an outage
    assert small["error_kinds"] == {"outage": 1}
    assert small["third_party"] == 1  # the inline CodeRabbit finding; its review-body finding is not counted
    assert small["resolved_share"] == 1
    big = table[("glm", "2000+")]
    assert (big["failed"], big["errors"], big["retried"], big["error_kinds"]) == (1, 1, 0, {"quota": 1})
    assert big["median_minutes"] is None
    stale = table[("small", "<100 lines")]
    assert (stale["stale"], stale["failed"], stale["finished"]) == (1, 0, 0)
    joined = {(r["model"]): r for r in compare.rows(compare.build(db_session, since=SINCE))}
    assert (joined["glm"]["reviews"], joined["glm"]["size"]) == (2, "")
    assert compare.build(db_session, since=SINCE + datetime.timedelta(days=1)) == []  # a later window leaves nothing


def test_review_ids_pick_the_reviews_of_one_arm_and_size(db_session: Session) -> None:
    ids = seed(db_session)
    glm = compare.review_ids(db_session, since=SINCE, model="glm", served_by="glm-5.3")
    assert glm == {ids["1done"], ids["2failed"]}
    assert compare.review_ids(db_session, since=SINCE, model="glm", served_by="glm-5.3", size="2000+") == {
        ids["2failed"]
    }
    assert compare.review_ids(db_session, since=SINCE, model="glm", served_by="glm-5.3", size="?") == set()
    assert compare.review_ids(db_session, since=SINCE, model="glm", served_by="other") == set()


def test_since_converts_an_offset_time_to_utc() -> None:
    assert compare.parse_since("2026-12-17T02:00:00+02:00") == datetime.datetime(
        2026, 12, 17, 0, 0, tzinfo=datetime.UTC
    )
    assert compare.parse_since("2026-12-17") == SINCE


def test_a_tool_option_that_is_a_dictionary_keeps_every_share_in_its_label() -> None:
    cfg = {"model": "m", "tool_shares": {"History": 100, "Grep": 50}, "tool_reveal": "x=brief"}
    assert compare.arm_of(json.dumps(cfg))[2] == "tool_shares=Grep:50,History:100 tool_reveal=x=brief"


def test_the_api_serves_the_arms_and_filters_the_reviews_to_one(client: TestClient) -> None:
    from strata_python.db.web import database

    with Session(database(client.app).engine()) as own:
        ids = seed(own)
    arms = client.get("/api/reviews/arms", params={"since": "2026-12-17", "by_size": "true"}).json()
    assert {(a["model"], a["size"]) for a in arms} == {("glm", "<100 lines"), ("glm", "2000+"), ("small", "<100 lines")}
    params = {"model": "glm", "served_by": "glm-5.3", "since": "2026-12-17"}
    page = client.get("/api/reviews", params={**params, "status": "failed"}).json()
    assert [i["id"] for i in page["items"]] == [ids["2failed"]]
    assert client.get("/api/reviews/summary", params={**params, "size": "2000+"}).json()["total"] == 1
    assert client.get("/api/reviews/arms", params={"since": "yesterday"}).status_code == 400


def test_peak_fit_prints_the_fit_or_says_there_are_too_few(
    db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    ids = seed(db_session)  # three reviews, none with a recorded peak
    assert ids
    args = argparse.Namespace(since=None, json=False)
    assert cli.cmd_peak_fit(args) == 0
    assert "too few" in capsys.readouterr().out
    args.json = True
    assert cli.cmd_peak_fit(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["fitted"] is None
    assert out["current"]["version"]


def test_peak_rows_are_the_size_model_and_peak_of_each_finished_review_that_recorded_one(db_session: Session) -> None:
    from sqlalchemy import update

    from strataagent.models import RdReviewRun

    seed(db_session)
    assert cli.peak_rows(db_session, SINCE) == []  # no peak recorded yet
    db_session.execute(update(RdReviewRun).values(peak_context=90_000))
    db_session.commit()
    # the one finished review is the GLM review of the 40-line, one-file pull request; the failed and stale ones are left out
    assert cli.peak_rows(db_session, SINCE) == [(40, 1, True, 90_000)]
    assert cli.peak_rows(db_session, NOW + datetime.timedelta(days=1)) == []


def test_peak_fit_reports_a_fit_beside_the_one_in_use(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from strataagent.review import context

    monkeypatch.setattr(cli, "peak_rows", lambda s, since: [(1, 1, False, 100)])
    monkeypatch.setattr(
        context,
        "fit",
        lambda rows: {"n": len(rows), "r2": 0.2, "sigma": 0.5, "coef": {"const": 1.0}, "shift": {"glm": 0.3}},
    )
    assert cli.cmd_peak_fit(argparse.Namespace(since="2000-01-01", json=False)) == 0
    out = capsys.readouterr().out
    assert "fitted on 1 reviews" in out
    assert "in use" in out
