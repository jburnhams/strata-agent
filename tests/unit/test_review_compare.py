"""`review-data compare`: the arms of the reviews on real pull requests and the table that shows them."""

import argparse
import datetime
import json
from decimal import Decimal
from fractions import Fraction
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import choice_protocol, engine
from strataagent.models import AgentRun, PipelineRun, PrReview, RdItem, RdPr, RdReviewRun
from strataagent.review import policy
from strataagent.reviewdata import cli, compare, decomposition, evaluation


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
    arm.ours_known, arm.ours_acted, arm.ours_claimed = 2, 1, 1
    arm.peaks, arm.compactions, arm.switches = [80_000, 120_000], [0, 2], [0, 1]
    (row,) = compare.rows([arm])
    assert (row["peak_context"], row["compactions"], row["switches"]) == (100_000, 1, 0.5)
    assert (row["reviews"], row["prs"], row["failed"], row["stale"], row["finished"]) == (4, 2, 1, 1, 2)
    assert (row["errors"], row["retried"], row["error_kinds"]) == (3, 1, {"quota": 2, "outage": 1})
    assert (row["median_minutes"], row["turns"], row["list_usd"]) == (2.0, 9, 0.03)
    assert (row["found"], row["posted"], row["third_party"], row["changed_lines"]) == (3, 2.5, 0.5, 100)
    assert row["resolved_share"] == 0.25
    assert (row["acted_share"], row["claimed_share"], row["acted_known"]) == (0.5, 0.5, 2)
    text = compare.render([row])
    assert "small" in text
    assert "50%" in text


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
                acted="none" if resolved else "",  # ours was resolved with a click: the code never changed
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
    assert (small["acted_share"], small["claimed_share"], small["acted_known"]) == (0, 1, 1)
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


def _weighted(number: int, admission: str, weights: tuple[int, int]) -> dict[str, Any]:
    event = choice_protocol.select(
        "review-profile", ("a/b", number), dict(zip(("normal", "extended"), weights, strict=True))
    )
    assert event.selection is not None
    selected = [option.name for option in event.options].index(event.selection)
    return policy.ProfileAssignment(
        profile=event.selection,
        options=["normal", "extended"],
        weights=list(weights),
        probability=Decimal(weights[selected]) / sum(weights),
        draw=event.draw,
        source="weighted",
        admission=admission,
        choice=event,
    ).model_dump(mode="json")


def test_sampled_comparison_uses_one_eligible_pr_and_inverse_sampling_weights(db_session: Session) -> None:
    judged_pr = RdPr(
        repo="a/b", number=1, title="t", author="a", author_is_bot=False, state="OPEN", draft=False,
        created=datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC), head_sha="1" * 40, base_ref="main",
        additions=10, deletions=5, changed_files=1, commits=1, body_chars=0, labels_json="[]",
        features_json="{}", features_version="f2", github_updated=datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC),
        collected=datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC),
    )  # fmt: skip
    db_session.add(judged_pr)
    db_session.flush()
    for github_id, label in [(1, "yes"), (2, "no")]:
        db_session.add(
            RdItem(
                pr_id=judged_pr.id, kind="inline", github_id=github_id, reviewer=compare.OURS, reviewer_is_bot=True,
                created=judged_pr.created, body="x", commit_sha=judged_pr.head_sha, resolved=False, cls="finding",
                valid=label,
            )
        )  # fmt: skip
    for n, admission, cost, marks in [
        (1, "eligible_unsettled", 2.0, ["valid", "invalid"]),
        (6, "eligible_unsettled", 10.0, ["valid"]),
        (3, "manual_review", 100.0, ["invalid"]),
    ]:
        pipeline = PipelineRun(
            pipeline_name="review",
            status="done",
            current_stage=1,
            input_json="{}",
            state_json="{}",
            output_json="{}",
            created=datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC),
            updated=datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC),
        )
        db_session.add(pipeline)
        db_session.flush()
        primary = PrReview(
            repo="a/b",
            number=n,
            head_sha=str(n) * 40,
            status="done",
            created=datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC),
            updated=datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC),
            pipeline_run_id=pipeline.id,
        )
        db_session.add(primary)
        db_session.flush()
        assignment = _weighted(n, admission, (75, 25))
        pipeline.input_json = json.dumps(
            {"rct_eligible": admission.startswith("eligible_"), "review_assignment": assignment}
        )
        db_session.add(
            RdReviewRun(
                pr_review_id=primary.id,
                repo="a/b",
                number=n,
                head_sha=primary.head_sha,
                config_id="reserved",
                created=datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC),
                config_json=json.dumps(
                    {
                        "review_assignment": assignment,
                        "usage_complete": True,
                        "terminal": True,
                        "settled": True,
                        "rct_eligible": admission.startswith("eligible_"),
                        "resolved_models": "model-a",
                    }
                ),
                features_json=json.dumps(
                    {"marks": {str(i): mark for i, mark in enumerate(marks)}, "cost": {"usd": cost}}
                ),
                features_version="f2",
                status="done",
                findings_total=len(marks),
                seconds=10.0,
                turns=2,
                list_cost_usd=cost,
                findings_posted=len(marks),
                tokens_in=1,
                tokens_out=1,
                cache_read=0,
                cost_usd=cost,
            )
        )
    db_session.commit()
    assert [
        (attempt.profile, attempt.probability) for attempt in decomposition.sampled(db_session, since="2026-01-01")
    ] == [
        ("normal", 0.75),
        ("extended", 0.25),
    ]
    groups = {row["profile"]: row for row in decomposition.outcome_rows(db_session, since="2026-01-01")}
    assert len(groups) == 2
    assert groups["normal"]["prs"] == 1
    assert groups["normal"]["cost_list_pr_se"] is None  # one PR cannot support a between-PR standard error
    assert groups["normal"]["completion_effective_sample"] == pytest.approx(1.0)
    assert groups["normal"]["reliability_effective_sample"] is None
    assert groups["normal"]["excluded_attempts"] == 0
    assert decomposition.excluded_attempts(db_session, since=datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)) == 1
    assert groups["normal"]["cost_list_mean"] == pytest.approx(2.0)
    assert groups["extended"]["cost_list_mean"] == pytest.approx(10.0)
    assert groups["normal"]["quality_mean"] is None  # marks never invent a ground-truth quality score
    assert groups["normal"]["reliability_observed"] == 0  # individual valid/invalid labels are not PR reliability
    assert groups["normal"]["reliability_mean"] is None


def test_weighted_outcomes_cluster_by_pr_and_keep_unresolved_and_unusable_attempts(db_session: Session) -> None:
    def attempt(
        number: int, probability: str, cost: float, *, status: str = "done", admission: str = "eligible_unsettled"
    ) -> None:
        now = datetime.datetime(2026, 12, 2, tzinfo=datetime.UTC)
        assignment = _weighted(number, admission, (75, 25) if probability == "0.75" else (25, 75))
        pipeline = PipelineRun(
            pipeline_name="review",
            status="running",
            current_stage=0,
            input_json=json.dumps({"rct_eligible": admission.startswith("eligible_"), "review_assignment": assignment}),
            state_json="{}",
            output_json="{}",
            created=now,
            updated=now,
        )
        db_session.add(pipeline)
        db_session.flush()
        review = PrReview(
            repo="a/b",
            number=number,
            head_sha=str(number) * 40,
            status=status,
            created=now,
            updated=now,
            pipeline_run_id=pipeline.id,
        )
        db_session.add(review)
        db_session.flush()
        if status == "running":
            return  # the reservation has neither a model call nor a fabricated zero-cost outcome
        db_session.add(
            RdReviewRun(
                pr_review_id=review.id,
                repo="a/b",
                number=number,
                head_sha=review.head_sha,
                config_id="reserved",
                created=now,
                config_json=json.dumps(
                    {
                        "rct_eligible": admission.startswith("eligible_"),
                        "usage_complete": True,
                        "terminal": True,
                        "settled": True,
                    }
                ),
                features_json="{}",
                features_version="f2",
                status=status,
                findings_total=0,
                findings_posted=0,
                tokens_in=0,
                tokens_out=0,
                cache_read=0,
                turns=0,
                cost_usd=cost,
                list_cost_usd=cost,
                seconds=1.0,
            )
        )

    attempt(1, "0.75", 2.0)
    attempt(7, "0.25", 14.0)
    attempt(5, "0.75", 0.0, status="running")
    attempt(4, "0.75", 100.0, admission="manual_review")
    db_session.commit()

    (row,) = decomposition.outcome_rows(db_session, since="2026-01-01")
    assert (row["completed"], row["unresolved_attempts"], row["excluded_attempts"]) == (2, 1, 0)
    assert row["completion_observed"] == 2
    assert row["completion_mean"] == pytest.approx(1.0)
    assert row["completion_effective_sample"] == pytest.approx(1.6)
    assert row["cost_list_effective_sample"] == pytest.approx(1.6)
    assert row["turns_effective_sample"] == pytest.approx(1.6)
    assert row["findings_effective_sample"] == pytest.approx(1.6)
    assert row["service_failure_window"] == "2026-12-02"
    assert row["resolved_model"] == "unknown"
    assert row["legacy_incomplete_attempts"] == 0
    assert row["service_evidence_status"] == "incomplete"
    assert row["cost_list_observed"] == 2
    assert row["cost_list_mean"] == pytest.approx(11.0)  # (2 / .75 + 14 / .25) / (1 / .75 + 1 / .25)
    # Only these two settled PRs enter the mean: 11; the running PR remains an unresolved cost outcome.
    assert row["cost_list_pr_se"] == pytest.approx(10.125**0.5)
    assert row["quality_mean"] is None

    (single,) = decomposition.outcome_rows(db_session, since="2026-01-01", by_size=True)
    assert single["size"] == "unavailable"
    assert single["excluded_attempts"] == 0  # unsettled exclusions are reported once, above the cohort rows
    assignment_json = next(
        p.input_json
        for p in db_session.scalars(select(PipelineRun))
        if json.loads(p.input_json)["review_assignment"]["probability"] == "0.25"
    )
    assignment = json.loads(assignment_json)
    assignment["review_assignment"]["draw"] = (assignment["review_assignment"]["draw"] + 1) % 2**64
    row = next(p for p in db_session.scalars(select(PipelineRun)) if p.input_json == assignment_json)
    row.input_json = json.dumps(assignment)
    with pytest.raises(ValueError, match="stored general choice"):
        decomposition.sampled(db_session, since="2026-01-01")


def test_sampled_cli_requires_json_and_does_not_silently_accept_selectors(
    db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    assert db_session  # real migrated store used through the command's patched session
    from unittest.mock import patch

    args = argparse.Namespace(
        since="2026-01-01", ours="strata-agent", third=None, by_size=False, json=True, sampled=True
    )
    with patch.object(cli.db, "session") as session:
        session.return_value.__enter__.return_value = db_session
        assert cli.cmd_compare(args) == 0
    assert json.loads(capsys.readouterr().out)["cohorts"] == []
    args.sampled = False
    with pytest.raises(ValueError, match="accept only"):
        cli.cmd_compare(argparse.Namespace(**{**vars(args), "sampled": True, "json": True, "third": ["bot"]}))
    args.sampled = True
    args.json = False
    with pytest.raises(ValueError, match="requires --json"):
        cli.cmd_compare(args)


def test_sampled_uncertainty_distinguishes_a_census_from_an_unequal_probability_sample() -> None:
    census = {(repo, number): (float(number), 1.0) for number, repo in [(1, "a/b"), (2, "a/b")]}
    assert decomposition._cluster_se(census) == 0
    assert decomposition._cluster_se({("a/b", 1): (2.0, 1.0)}) is None
    weighted = decomposition._cluster_se({("a/b", 1): (2.0, 1 / 0.75), ("a/b", 2): (14.0, 4.0)})
    assert weighted == pytest.approx(10.125**0.5)


def test_sampled_failure_windows_and_legacy_incomplete_evidence(db_session: Session) -> None:
    """One provider failure is stratified, while an unfinished and a legacy attempt stay out of means."""

    def add(number: int, evidence: str, *, cost: float) -> None:
        now = datetime.datetime(2026, 12, 3, tzinfo=datetime.UTC)
        # An exhausted primary-model outage is a terminal failed review, not a successful publication.
        # The separately incomplete row is still resumable; the legacy row predates explicit settlement markers.
        status = "done" if evidence == "legacy" else "failed"
        assignment = _weighted(number, "eligible_unsettled", (75, 25))
        pipe = PipelineRun(
            pipeline_name="review", status=status, current_stage=0,
            input_json=json.dumps({"rct_eligible": True, "review_assignment": assignment, "review_config": {"passes": 1}}),
            state_json="{}", output_json="{}", created=now, updated=now,
        )  # fmt: skip
        db_session.add(pipe)
        db_session.flush()
        review = PrReview(
            repo="a/b", number=number, head_sha=str(number) * 40, status=status,
            created=now, updated=now, pipeline_run_id=pipe.id,
        )  # fmt: skip
        db_session.add(review)
        db_session.flush()
        settle = evidence != "incomplete"
        config = {
            "rct_eligible": True,
            # The explicitly incomplete record names its non-terminal evidence; the legacy fixture omits it.
            **({} if evidence == "legacy" else {"terminal": evidence == "complete"}),
            "usage_complete": True,
            "settled": settle,
            "resolved_models": "model-a",
        }
        db_session.add(
            RdReviewRun(
                pr_review_id=review.id, repo="a/b", number=number, head_sha=review.head_sha,
                config_id="reserved", created=now, config_json=json.dumps(config), features_json="{}",
                features_version="f2", status=status, findings_total=0, findings_posted=0,
                tokens_in=0, tokens_out=0, cache_read=0, turns=0, cost_usd=cost, list_cost_usd=cost,
                seconds=1.0,
            )
        )  # fmt: skip
        if evidence == "complete":
            agent = engine.create_run(db_session, engine.RunSpec(model="model-a", initial_user_message="review"))
            agent.pipeline_run_id = pipe.id
            agent.resolved_model = "model-a"  # the response observed this served model before the provider failed
            engine.fail_run(db_session, agent.id, "OpenCode API 503: down")

    add(1, "complete", cost=12.0)
    add(5, "incomplete", cost=99.0)
    add(6, "legacy", cost=50.0)
    db_session.commit()
    attempts = decomposition.sampled(db_session, since="2026-01-01")
    assert len(attempts) == 3
    rows = {
        (row["profile"], row["resolved_model"]): row
        for row in decomposition.outcome_rows(db_session, since="2026-01-01")
    }
    assert set(rows) == {("normal", "model-a"), ("normal", "unknown"), ("extended", "unknown")}
    ordinary = rows["normal", "model-a"]
    assert ordinary["completion_observed"] == 1, rows
    assert (ordinary["completed"], ordinary["failed"], ordinary["completion_mean"]) == (0, 1, 0.0)
    assert ordinary["unresolved_attempts"] == 0
    assert ordinary["cost_list_mean"] == pytest.approx(12.0)
    assert ordinary["cost_list_effective_sample"] == pytest.approx(1.0)
    assert ordinary["service_failure_window"] == "2026-12-03"
    assert ordinary["resolved_model"] == "model-a"
    assert ordinary["service_failure_kinds"] == {"outage": 1}
    assert ordinary["service_failures"] == 1
    unresolved = rows["normal", "unknown"]
    # An unfinished reservation has no actual served model; the legacy config label cannot promote it
    # into model-a's stratum or lend its populated numeric fields to a terminal mean.
    assert unresolved["unresolved_attempts"] == 1
    assert unresolved["completion_observed"] == 0
    assert unresolved["cost_list_mean"] is None
    assert unresolved["service_evidence_status"] == "incomplete"
    extended = rows["extended", "unknown"]
    assert extended["completion_observed"] == 0
    assert extended["completion_effective_sample"] is None
    assert extended["cost_list_mean"] is None
    assert extended["legacy_incomplete_attempts"] == 1
    assert extended["service_evidence_status"] == "legacy_incomplete"
    compared = evaluation.evaluate_sampled(db_session, attempts)
    assert compared["normal"].finding_precision.mean is None
    assert compared["normal"].reliability.denominator == 0
    assert compared["extended"].cost_effectiveness.mean is None
    assert compared["extended"].legacy_incomplete_attempts == 1
    assert compared["normal"].service_failure_incompatibilities[0].outage == 1
    assert compared["normal"].service_failure_incompatibilities[0].implementation_release is None


def test_sampled_comparison_has_no_empty_list_average_or_unidentified_provider(db_session: Session) -> None:
    now = datetime.datetime(2026, 12, 4, tzinfo=datetime.UTC)
    pipeline = PipelineRun(
        pipeline_name="review", status="done", current_stage=0,
        input_json=json.dumps({"rct_eligible": True, "review_assignment": _weighted(1, "eligible_settled", (75, 25))}),
        state_json="{}", output_json="{}", created=now, updated=now,
    )  # fmt: skip
    db_session.add(pipeline)
    db_session.flush()
    review = PrReview(
        repo="a/b", number=1, head_sha="a" * 40, status="done", created=now, updated=now,
        pipeline_run_id=pipeline.id,
    )  # fmt: skip
    db_session.add(review)
    db_session.flush()
    agent = engine.create_run(
        db_session,
        engine.RunSpec(model="served-model", initial_user_message="review"),
        pipeline_run_id=pipeline.id,
        stage_name="review:0",
    )
    agent.outcome_json = json.dumps({"error": "upstream 429: quota"})
    engine.fail_run(db_session, agent.id, "OpenCode API 503: unavailable")
    db_session.commit()

    attempts = decomposition.sampled(db_session, since="2026-01-01")
    cohorts = evaluation.evaluate_sampled(db_session, attempts)
    missing = cohorts["extended"]
    assert missing.cost_effectiveness.mean is None
    assert missing.reliability.numerator == 0
    assert missing.finding_precision.mean is None
    assert missing.sampled_pull_requests == 0
    assert missing.reliability.denominator == 0
    assert missing.reliability.mean is None
    ordinary = cohorts["normal"]
    assert ordinary.reliability.numerator == 0
    assert ordinary.service_failure_incompatibilities[0].outage == 1
    assert ordinary.finding_precision.mean is None
    assert ordinary.sampled_pull_requests == 0  # this service failure has no usable quality sample
    # An unavailable model is a labeled provider window, not "healthy" or a quality outcome.
    assert ordinary.model == "unknown"
    assert decomposition.effective_sample({}) is None
    assert decomposition.effective_sample({("a/b", 1): (1.0, 0.0)}) is None


def test_same_head_findings_and_models_belong_to_the_attempt_that_executed_them(db_session: Session) -> None:
    """Two profiles on one head cannot share judgments, a fallback label, or a fictitious cost sample."""
    now = datetime.datetime(2026, 12, 5, tzinfo=datetime.UTC)
    head = "e" * 40
    base = RdPr(
        repo="a/b", number=9, title="t", author="a", author_is_bot=False, state="OPEN", draft=False,
        created=now, head_sha=head, base_ref="main", additions=1, deletions=0, changed_files=1, commits=1,
        body_chars=0, labels_json="[]", features_json="{}", features_version="f2", github_updated=now, collected=now,
    )  # fmt: skip
    db_session.add(base)
    db_session.flush()
    attempts: list[decomposition.SampledAttempt] = []
    for index, (profile, probability, resolved_model, cost) in enumerate(
        [("normal", "3/4", "served-normal", 2.0), ("extended", "1/4", "served-extended", 10.0)], start=1
    ):
        pipe = PipelineRun(
            pipeline_name="review", status="done", current_stage=1,
            input_json=json.dumps({"review_config": {"passes": 1}}), state_json="{}", output_json="{}",
            created=now, updated=now,
        )  # fmt: skip
        db_session.add(pipe)
        db_session.flush()
        stored_head = head if profile == "extended" else f"{head[:30]}~{index:09d}"
        row = PrReview(
            repo="a/b",
            number=9,
            head_sha=stored_head,
            status="done" if profile == "extended" else "replaced",
            detail="" if profile == "extended" else f"replaced; head {head}",
            created=now,
            updated=now,
            pipeline_run_id=pipe.id,
            github_review_id=1000 + index,
        )
        db_session.add(row)
        db_session.flush()
        db_session.add(
            AgentRun(
                template_name="review",
                template_version=1,
                status="done",
                priority="high",
                model="configured-fallback",
                resolved_model=resolved_model,
                spec_json="{}",
                state_json="{}",
                pipeline_run_id=pipe.id,
                outcome_json='{"completed": true}',
                pending_llm_job_id=None,
                parent_run_id=None,
                stage_name="review:0",
            )
        )
        db_session.add(
            RdReviewRun(
                pr_review_id=row.id,
                repo="a/b",
                number=9,
                head_sha=head,
                config_id=profile,
                created=now,
                config_json=json.dumps(
                    {
                        "terminal": True,
                        "settled": True,
                        "usage_complete": True,
                        # This old reporting field must not replace AgentRun.resolved_model.
                        "resolved_models": f"configured-{profile}",
                    }
                ),
                features_json="{}",
                features_version="f2",
                status="done",
                findings_total=2,
                findings_posted=2,
                tokens_in=1,
                tokens_out=1,
                cache_read=0,
                turns=1,
                cost_usd=cost,
                list_cost_usd=cost,
                # The extended attempt cannot borrow the normal attempt's latency to become a full cost sample.
                seconds=10.0 if profile == "normal" else None,
            )
        )
        for n, (valid, resolved) in enumerate([("yes", True), ("no", False)], start=1):
            db_session.add(
                RdItem(
                    pr_id=base.id,
                    kind="inline",
                    github_id=index * 10 + n,
                    github_review_id=1000 + index,
                    reviewer=compare.OURS,
                    reviewer_is_bot=True,
                    created=now,
                    body=profile,
                    commit_sha=head,
                    resolved=resolved,
                    acted="lines" if profile == "normal" and resolved else "none",
                    cls="finding",
                    # The observed labels differ between attempts: shared head and storage never share them.
                    valid=valid if profile == "normal" else "no",
                )
            )
        fraction = Fraction(probability)
        attempts.append(
            decomposition.SampledAttempt(
                repo="a/b",
                number=9,
                head_sha=head,
                pipeline_run_id=pipe.id,
                profile=profile,
                probability=float(fraction),
                probability_exact=probability,
                weight=float(1 / fraction),
                status="done",
            )
        )
    db_session.add(
        RdItem(
            pr_id=base.id,
            kind="inline",
            github_id=999,
            reviewer=compare.OURS,
            reviewer_is_bot=True,
            created=now,
            body="old unattributed comment",
            commit_sha=head,
            cls="finding",
            valid="yes",
        )
    )
    db_session.commit()

    cohorts = evaluation.evaluate_sampled(db_session, attempts)
    ordinary, extended = cohorts["normal"], cohorts["extended"]
    assert (ordinary.model, extended.model) == ("served-normal", "served-extended")
    assert ordinary.finding_precision.numerator == 1
    assert ordinary.finding_precision.denominator == 2
    assert ordinary.finding_precision.mean == pytest.approx(0.5)
    assert extended.finding_precision.numerator == 0
    assert extended.finding_precision.denominator == 2
    assert ordinary.reliability.mean == pytest.approx(0.5)
    # The normal review's acted-on finding was not copied here, and the resolved thread is no evidence of a change.
    assert (extended.reliability.mean, extended.reliability.denominator) == (0, 2)
    assert (ordinary.finding_attribution_unknown, extended.finding_attribution_unknown) == (1, 1)
    assert ordinary.cost_effectiveness.mean == pytest.approx(2.0)
    assert ordinary.cost_effectiveness.effective_sample == pytest.approx(1.0)
    assert extended.cost_effectiveness.mean is None
    assert extended.cost_effectiveness.effective_sample is None
    assert (extended.cost_effectiveness.numerator, extended.cost_effectiveness.denominator) == (0, 1)
    assert extended.finding_precision.denominator == 2  # quality evidence is independent of missing cost latency
    assert {
        (row.profile, row.resolved_model): row.status
        for row in [*ordinary.service_failure_incompatibilities, *extended.service_failure_incompatibilities]
    } == {("normal", "served-normal"): "complete", ("extended", "served-extended"): "complete"}
    for finding in db_session.scalars(select(RdItem)):
        # Replaced snapshots and their aliases cannot make one legacy judgment multiple unknown findings.
        finding.github_review_id = None
    db_session.flush()
    ambiguous = evaluation.evaluate_sampled(db_session, attempts)
    expected_legacy = len(list(db_session.scalars(select(RdItem))))
    assert expected_legacy == 5
    assert ambiguous["normal"].finding_attribution_unknown == expected_legacy
    assert ambiguous["normal"].reliability.denominator == 0
    assert ambiguous["extended"].finding_attribution_unknown == expected_legacy
    assert ambiguous["extended"].finding_precision.mean is None


def test_sampled_command_keeps_provenance_and_empty_quality(
    db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    args = argparse.Namespace(since="2026-01-01", ours=compare.OURS, third=None, by_size=True, json=True, sampled=True)
    test_sampled_comparison_uses_one_eligible_pr_and_inverse_sampling_weights(db_session)
    cohorts = evaluation.evaluate_sampled(db_session, decomposition.sampled(db_session, since="2026-01-01"))
    assert cohorts["normal"].finding_precision.numerator == 1
    assert cohorts["normal"].finding_precision.mean == 0.5
    assert cohorts["normal"].reliability.mean is None  # nothing merged: not known, which is not "none acted on"
    assert cohorts["normal"].cost_effectiveness.mean == 2.0
    # This fixture records no model call, so its provider evidence is unknown, not healthy.
    assert cohorts["normal"].service_failure_incompatibilities[0].status == "incomplete"
    assert cohorts["normal"].choice_namespace == policy.DRAW_NAMESPACE
    assert cohorts["normal"].implementation_release is None
    assert cohorts["normal"].finding_precision.effective_sample == 1.0  # two findings of one PR draw are one sample
    assert cohorts["normal"].execution_time_window == "2026-12-01..2026-12-01"
    assert cohorts["extended"].cost_effectiveness.mean == 10.0
    assert decomposition.sampled(db_session, since=None) == []
    assert decomposition.configuration('"string"') == {}
    assert decomposition.effective_sample({("a/b", 1): (1.0, 0.0)}) is None
    with patch.object(cli.db, "session") as session:
        session.return_value.__enter__.return_value = db_session
        assert cli.cmd_compare(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["sampled_attempts"] == 2
    assert result["evaluated"]["normal"]["reliability"]["mean"] is None
    assert result["evaluated"]["normal"]["finding_precision"]["denominator"] == 2
    assert result["excluded_attempts"] == 1


def test_legacy_command_places_judged_findings_in_its_real_table(
    db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(db_session)
    args = argparse.Namespace(since="2026-12-17", ours="*", third=[], by_size=True, json=False)
    text = compare.render(compare.rows(compare.build(db_session, since=SINCE)))
    assert "glm-5.3" in text
    with patch.object(cli.db, "session") as session:
        session.return_value.__enter__.return_value = db_session
        assert cli.cmd_compare(args) == 0
    assert "glm-5.3" in capsys.readouterr().out


def test_sampled_evidence_status_does_not_promote_missing_or_malformed_markers(
    db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    from unittest.mock import patch

    now = datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC)
    for value, expected in (
        ("not JSON", "legacy_incomplete"),
        (json.dumps({"resolved_models": "unknown"}), "legacy_incomplete"),
        (json.dumps({"terminal": False, "settled": False, "usage_complete": False}), "incomplete"),
        (json.dumps({"terminal": True, "settled": True, "usage_complete": False}), "complete"),
    ):
        row = RdReviewRun(
            repo="a/b", number=1, pr_review_id=1, head_sha="a" * 40, config_id="c", created=now, config_json=value,
            features_json="{}", features_version="f2", status="done", findings_total=0,
            findings_posted=0, tokens_in=0, tokens_out=0, cache_read=0, turns=0,
            cost_usd=0, list_cost_usd=0, seconds=None,
        )  # fmt: skip
        assert decomposition.evidence_status(row) == expected
    args = argparse.Namespace(since="2026-01-01", ours=compare.OURS, third=None, by_size=False, json=True, sampled=True)
    with patch.object(cli.db, "session") as session:
        session.return_value.__enter__.return_value = db_session
        assert cli.cmd_compare(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["sampled_attempts"] == 0
    assert result["cohorts"] == []
    assert result["excluded_attempts"] == 0
    assert result["evaluated"]["normal"]["cost_effectiveness"]["mean"] is None


def _attempt(number: int, pipeline_run_id: int, *, status: str = "done") -> decomposition.SampledAttempt:
    return decomposition.SampledAttempt(
        repo="a/b",
        number=number,
        head_sha=str(number) * 40,
        pipeline_run_id=pipeline_run_id,
        profile="normal",
        probability=1.0,
        probability_exact="1",
        weight=1.0,
        status=status,
    )


def test_sampled_evaluation_counts_missing_pr_identity_as_unresolved(db_session: Session) -> None:
    now = datetime.datetime(2026, 12, 6, tzinfo=datetime.UTC)
    orphan = PipelineRun(
        pipeline_name="review", status="failed", current_stage=1, input_json="{}", state_json="{}",
        output_json="{}", created=now, updated=now,
    )  # fmt: skip
    db_session.add(orphan)
    db_session.flush()
    db_session.commit()

    report = evaluation.evaluate_sampled(db_session, [_attempt(1, 999_999), _attempt(2, orphan.id)])["normal"]
    assert report.run_count == 0
    assert report.sampled_pull_requests == 0
    assert report.unresolved_attempts == 2
    assert report.service_failure_incompatibilities == [
        evaluation.ServiceFailureIncompatibility(
            profile="normal",
            resolved_model="unknown",
            window="2026-12-06",
            status="incomplete",
            quota=0,
            outage=0,
            attempts=1,
            evidence_observed=0,
        )
    ]


def test_sampled_evaluation_keeps_mixed_service_evidence_and_config_exclusions(
    db_session: Session,
) -> None:
    now = datetime.datetime(2026, 12, 7, tzinfo=datetime.UTC)
    attempts: list[decomposition.SampledAttempt] = []
    for number, evidence, passes in [(1, "complete", 2), (2, "incomplete", 1), (3, "legacy", 1)]:
        pipeline = PipelineRun(
            pipeline_name="review", status="done" if evidence == "legacy" else "failed", current_stage=1,
            input_json=json.dumps({"review_config": {"passes": passes}}), state_json="{}", output_json="{}",
            created=now, updated=now,
        )  # fmt: skip
        db_session.add(pipeline)
        db_session.flush()
        row = PrReview(
            repo="a/b", number=number, head_sha=str(number) * 40,
            status="replaced" if evidence == "legacy" else pipeline.status,
            detail="replaced; head malformed" if evidence == "legacy" else "",
            created=now, updated=now, pipeline_run_id=pipeline.id,
        )  # fmt: skip
        db_session.add(row)
        db_session.flush()
        config = (
            {"resolved_models": "configured-alias"}
            if evidence == "legacy"
            else {
                "terminal": evidence == "complete",
                "settled": evidence == "complete",
                "usage_complete": True,
                "resolved_models": "configured-alias",
            }
        )
        db_session.add(
            RdReviewRun(
                pr_review_id=row.id,
                repo=row.repo,
                number=number,
                head_sha=row.head_sha,
                config_id="reserved",
                created=now,
                config_json=json.dumps(config),
                features_json="{}",
                features_version="f2",
                status=row.status,
                findings_total=0,
                findings_posted=0,
                tokens_in=0,
                tokens_out=0,
                cache_read=0,
                turns=0,
                cost_usd=50.0,
                list_cost_usd=50.0,
                seconds=None,
            )
        )
        attempts.append(_attempt(number, pipeline.id, status=row.status))
    db_session.commit()

    report = evaluation.evaluate_sampled(db_session, attempts)["normal"]
    assert (report.unresolved_attempts, report.legacy_incomplete_attempts) == (1, 1)
    assert (report.excluded_attempts, report.excluded_unweighted_attempts) == (3, 1)
    assert report.cost_effectiveness.mean is None
    assert report.run_count == 0
    (service,) = report.service_failure_incompatibilities
    # The configured alias never substitutes for an actual AgentRun.resolved_model. The two-pass
    # config is excluded from comparability, while mixed evidence degrades to explicit legacy unknown.
    assert (service.resolved_model, service.status, service.excluded) == ("unknown", "legacy_incomplete", True)
    assert (service.attempts, service.evidence_observed) == (3, 0)


def test_terminal_completion_does_not_complete_cost_usage(db_session: Session) -> None:
    now = datetime.datetime(2026, 12, 8, tzinfo=datetime.UTC)
    pipeline = PipelineRun(
        pipeline_name="review", status="done", current_stage=1,
        input_json=json.dumps({
            "rct_eligible": True,
            "review_assignment": _weighted(1, "eligible_settled", (75, 25)),
            "review_config": {"passes": 1},
        }),
        state_json="{}", output_json="{}", created=now, updated=now,
    )  # fmt: skip
    db_session.add(pipeline)
    db_session.flush()
    review = PrReview(
        repo="a/b", number=1, head_sha="a" * 40, status="done",
        created=now, updated=now, pipeline_run_id=pipeline.id,
    )  # fmt: skip
    db_session.add(review)
    db_session.flush()
    db_session.add(
        RdReviewRun(
            pr_review_id=review.id,
            repo=review.repo,
            number=1,
            head_sha=review.head_sha,
            config_id="reserved",
            created=now,
            config_json=json.dumps({"terminal": True, "settled": True, "usage_complete": False}),
            features_json="{}",
            features_version="f2",
            status="done",
            findings_total=0,
            findings_posted=0,
            tokens_in=0,
            tokens_out=0,
            cache_read=0,
            turns=0,
            cost_usd=99.0,
            list_cost_usd=99.0,
            seconds=1.0,
        )
    )
    db_session.commit()

    attempts = decomposition.sampled(db_session, since="2026-01-01")
    (row,) = decomposition.outcome_rows(db_session, since="2026-01-01")
    assert (row["completed"], row["completion_observed"], row["completion_mean"]) == (1, 1, 1.0)
    for metric in ("cost_list", "turns", "findings"):
        assert row[f"{metric}_observed"] == 0
        assert row[f"{metric}_effective_sample"] is None
        assert row[f"{metric}_mean"] is None
    comparable = evaluation.evaluate_sampled(db_session, attempts)["normal"]
    assert comparable.run_count == 1
    assert (comparable.cost_effectiveness.numerator, comparable.cost_effectiveness.denominator) == (0, 1)
    assert comparable.cost_effectiveness.mean is None


def test_sampled_selection_rejects_conflicting_frozen_cohorts(db_session: Session) -> None:
    now = datetime.datetime(2026, 12, 9, tzinfo=datetime.UTC)
    for source_pr, head in [(1, "a"), (2, "b")]:
        pipeline = PipelineRun(
            pipeline_name="review", status="done", current_stage=1,
            input_json=json.dumps({
                "rct_eligible": True,
                "review_assignment": _weighted(source_pr, "eligible_unsettled", (75, 25)),
            }),
            state_json="{}", output_json="{}", created=now, updated=now,
        )  # fmt: skip
        db_session.add(pipeline)
        db_session.flush()
        db_session.add(
            PrReview(
                repo="a/b",
                number=1,
                head_sha=head * 40,
                status="done",
                created=now,
                updated=now,
                pipeline_run_id=pipeline.id,
            )
        )
    db_session.commit()
    with pytest.raises(ValueError, match="Conflicting frozen cohorts"):
        decomposition.sampled(db_session, since="2026-01-01")


def test_attempt_effective_sample_and_weighted_share_use_inclusion_weights() -> None:
    assert evaluation._attempt_effective_sample([2.0, 2.0]) == pytest.approx(2.0)
    assert evaluation._attempt_effective_sample([]) is None
    # Weights 4/3 (valid) and 4 (invalid): the unweighted share is 0.5, the inverse-probability share 0.25.
    assert evaluation._weighted_share([(4 / 3, True), (4.0, False)]) == pytest.approx(0.25)
    assert evaluation._weighted_share([]) is None
