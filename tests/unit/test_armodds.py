import datetime
import json
from collections import Counter
from contextlib import nullcontext

import pytest

from strataagent import armodds, cli, llm
from strataagent.acp import AcpClient
from strataagent.acp_groups import Member
from strataagent.armodds import Arm, Seen
from strataagent.models import AgentRun, PipelineRun, PrReview, RdItem, RdPr, RdReviewRun, RunEvent

A, B = "codex/a", "claude-code/b"


def seen_(runs: int, per_mtok: float) -> Seen:
    return Seen(runs, per_mtok * runs, runs, runs, per_mtok)


def test_no_findings_data_is_an_even_draw() -> None:
    arms = [(A, "low"), (A, "high"), (B, "low")]
    assert armodds.weights(arms, {}) == [1.0, 1.0, 1.0]
    assert armodds.weights(arms, {(A, "low"): seen_(50, 0)}) == [1.0, 1.0, 1.0]  # nothing was found by anyone


def test_weights_follow_score_per_token() -> None:
    seen = {(A, "low"): seen_(100, 2), (A, "high"): seen_(100, 1)}
    low, high, unknown = armodds.weights([(A, "low"), (A, "high"), (B, "low")], seen)
    assert low > unknown > high  # the same findings for twice the tokens is worth half; no reviews takes the average


def test_a_few_reviews_move_an_arm_little_and_none_is_dropped() -> None:
    seen = {
        (A, "low"): seen_(1000, 1),
        (B, "low"): seen_(1000, 1),
        ("c", "low"): seen_(1, 0),
        ("d", "low"): seen_(1000, 0),
    }
    good, few, none = armodds.weights([(A, "low"), ("c", "low"), ("d", "low")], seen)
    average = 2000 / 3001  # every arm counted by its reviews
    assert few == pytest.approx(average * (20 / 21) ** 2)  # one review, blended with the model and then with everything
    assert none == pytest.approx(average * armodds.FLOOR)
    assert good > few > none


def test_little_data_leans_on_the_model_and_then_on_everything() -> None:
    seen = {(A, "low"): seen_(100, 10), (A, "high"): seen_(1, 0), (B, "low"): seen_(100, 2), (B, "high"): seen_(1, 0)}
    strong, weak, new = armodds.weights([(A, "high"), (B, "high"), ("c", "low")], seen)
    average = 1200 / 202
    assert new == pytest.approx(average)  # no record of the model: the overall figure
    assert strong > new > weak  # as few reviews each, told apart by what their models did at another effort


def test_table_chances_sum_to_one_and_a_fixed_effort_is_one_arm() -> None:
    rows = armodds.table([(A, None), (B, "medium")], ["low", "high"], {(A, "low"): seen_(10, 1)})
    assert [(m, e) for m, e, *_ in rows] == [(A, "low"), (A, "high"), (B, "medium")]
    assert sum(r[-1] for r in rows) == pytest.approx(1.0)


def _by_tokens(_model: str, calls) -> float:  # type: ignore[no-untyped-def]
    """A dollar a million tokens, so a score per dollar reads as one per million tokens."""
    return sum(c.tokens_in + c.tokens_out for c in calls) / 1e6


def _review(  # type: ignore[no-untyped-def]
    s,
    *,
    items: list[tuple[str, str, str, str]],
    arms: list[str] | None = None,
    state: str = "MERGED",
    posted: int | None = None,
    followup: bool = False,
    detail: str = "posted",
    truncated: bool = False,
    stale: bool = False,
    lines: int | None = None,
) -> None:
    """A review of its own pull request: one run per model of `arms`, and `items` (cls, severity, valid, acted) in the store."""
    now = datetime.datetime.now(datetime.UTC)
    pipeline = PipelineRun(
        pipeline_name="github.pr-review",
        status="done",
        current_stage=0,
        input_json="{}",
        state_json="{}",
        output_json=None,
        created=now,
        updated=now,
    )
    s.add(pipeline)
    s.flush()
    n = pipeline.id
    s.add(
        PrReview(
            repo="o/r",
            number=n,
            head_sha=f"{n:040d}",
            status="done",
            created=now,
            updated=now,
            pipeline_run_id=n,
            detail=detail,
            findings_posted=len(items) if posted is None else posted,
            github_review_id=1000 + n,
        )
    )
    pr = RdPr(
        repo="o/r",
        number=n,
        title="t",
        author="a",
        author_is_bot=False,
        state=state,
        draft=False,
        created=now,
        head_sha=f"{n:040d}",
        base_ref="main",
        additions=1,
        deletions=0,
        changed_files=1,
        commits=1,
        body_chars=0,
        labels_json="[]",
        features_json="{}",
        truncated=truncated,
        features_version="1",
        github_updated=now,
        collected=now - datetime.timedelta(days=1) if stale else now + datetime.timedelta(minutes=1),
    )
    s.add(pr)
    s.flush()
    if lines is not None:
        review = s.query(PrReview).filter_by(number=n).one()
        s.add(
            RdReviewRun(
                pr_review_id=review.id,
                repo="o/r",
                number=n,
                head_sha=f"{n:040d}",
                config_id="c",
                created=now,
                config_json="{}",
                features_json=json.dumps({"lines": lines}),
                features_version="1",
                status="done",
                findings_total=0,
                findings_posted=0,
                tokens_in=0,
                tokens_out=0,
                cache_read=0,
                turns=0,
                cost_usd=0.0,
                list_cost_usd=0.0,
            )
        )
    for i, (cls, severity, valid, acted) in enumerate(items):
        s.add(
            RdItem(
                pr_id=pr.id,
                kind="inline",
                github_id=i,
                reviewer="strata-agent",
                reviewer_is_bot=True,
                created=now,
                body="b",
                cls=cls,
                cls_by="x",
                severity=severity,
                category="c",
                valid=valid,
                judge_json="{}",
                judged_by="x",
                github_review_id=1000 + n,
                acted=acted,
            )
        )
    for k, model in enumerate(arms or [A]):
        run = AgentRun(
            template_name=armodds.TEMPLATE_NAME,
            template_version=1,
            status="done",
            priority="high",
            model="acp-small",
            spec_json=json.dumps({"context": {"stage": "review" if k == 0 else f"pass{k + 1}", "followup": followup}}),
            state_json="{}",
            resolved_model=model,
            pending_llm_job_id=None,
            parent_run_id=None,
            pipeline_run_id=n,
            stage_name=None,
            outcome_json="{}",
            tokens_in=900,
            tokens_out=100,
        )
        s.add(run)
        s.flush()
        for seq, m in enumerate(["codex/earlier", model]):
            got: dict[str, object] = {"resolved_model": m, "reasoning_effort": "low"}
            if seq == 1:
                got["usage"] = {"tokens_in": 900, "tokens_out": 100}
            payload = json.dumps(got)
            s.add(RunEvent(run_id=run.id, seq=seq, kind="llm_response", payload_json=payload, created=run.created))


def test_history_scores_acted_findings_of_merged_first_reviews_per_token(db_session) -> None:  # type: ignore[no-untyped-def]
    session = db_session
    acted = ("finding", "high", "yes", "lines")
    _review(session, items=[acted, ("finding", "nit", "unclear", "symbol")])  # 4.25
    _review(session, items=[("finding", "low", "no", "lines"), ("finding", "medium", "yes", "none")])  # 0
    _review(session, items=[], arms=[A, A])  # found nothing: counts, with both runs' tokens
    _review(session, items=[acted], state="OPEN")
    _review(session, items=[("finding", "low", "yes", "")])  # fate not read yet
    _review(session, items=[("", "", "", "")])  # not judged yet
    _review(session, items=[], posted=2)  # findings the store does not hold
    _review(session, items=[acted], stale=True)  # not collected since the review
    _review(session, items=[acted], followup=True)
    _review(session, items=[acted], detail="dry_run")
    _review(session, items=[acted], posted=2)  # only one of its two findings was collected
    _review(session, items=[acted], truncated=True)
    _review(session, items=[("error", "", "", "")])  # the judge could not answer
    _review(session, items=[acted], arms=[A, B])  # two arms
    session.commit()
    got = armodds.history(session, _by_tokens)[(A, "low")]
    assert (got.runs, got.score, got.cost) == (3, 4.25, pytest.approx(0.004))
    assert got.weight == pytest.approx(3, abs=0.01)
    assert got.adjusted == pytest.approx(1062.5, rel=0.01)  # alone, it is what all arms score
    odds = armodds.Odds(lambda: nullcontext(session), _by_tokens)
    assert odds([(A, "low"), (B, "low")]) == [pytest.approx(1062.5, rel=0.01)] * 2


def test_an_arm_is_set_against_reviews_of_like_size_and_day() -> None:
    now = datetime.datetime(2027, 1, 10, tzinfo=datetime.UTC)
    then = now - datetime.timedelta(days=1)
    old = now - datetime.timedelta(days=6)
    # On the old day every review was four times as cheap for what it found; A served only then, B only now, and C both.
    answered = [((A, "low"), armodds.Outcome(1, 0, old), 1000)] * 200
    answered += [((B, "low"), armodds.Outcome(1, 0, then), 4000)] * 200
    answered += [(("c", "low"), armodds.Outcome(1, 0, day), used) for day, used in ((old, 1000), (then, 4000))] * 200
    seen = armodds._tally(answered, now)
    a, b = seen[(A, "low")], seen[(B, "low")]
    assert a.per_usd == pytest.approx(4 * b.per_usd)
    assert a.adjusted == pytest.approx(b.adjusted, rel=0.05)
    assert a.weight == pytest.approx(200 * 0.5 ** (6 / 5))  # older reviews count for less
    # A large pull request is compared with large ones: twice the tokens for the same score is normal there.
    sized = [((A, "low"), armodds.Outcome(1, 0, then), 1000), ((B, "low"), armodds.Outcome(1, 2, then), 2000)] * 500
    got = armodds._tally(sized, now)
    assert got[(A, "low")].adjusted == pytest.approx(got[(B, "low")].adjusted, rel=0.05)
    assert armodds._tally([], now) == {}


def test_an_unreadable_history_is_an_even_draw() -> None:
    def broken():  # type: ignore[no-untyped-def]
        raise OSError("no database")

    assert armodds.Odds(broken, _by_tokens)([(A, "low"), (B, "low")]) == [1.0, 1.0]


def _client(members: list[Member], weight: dict[Arm, float], asked: list[tuple[str, str | None]]) -> AcpClient:
    client = AcpClient({}, groups={"acp-x": members}, odds=lambda arms: [weight.get(a, 1.0) for a in arms])
    client.limits.left = lambda _model: None  # type: ignore[method-assign]

    def ask(model: str, req: llm.LlmRequest) -> llm.LlmResponse:
        asked.append((model, req.reasoning_effort))
        return llm.LlmResponse(text="ok", resolved_model=model)

    client._ask = ask  # type: ignore[method-assign]
    return client


def test_the_group_draws_member_and_effort_by_their_weights_and_a_run_keeps_them() -> None:
    asked: list[tuple[str, str | None]] = []
    weight = {(A, "low"): 0.0001, (A, "high"): 0.0001, (B, "low"): 1.0, (B, "high"): 3.0}
    client = _client([Member(A), Member(B)], weight, asked)
    for run_id in range(400):
        req = llm.LlmRequest(
            model="acp-x", run_id=run_id, reasoning_effort="low", effort_choices=["none", "low", "high"]
        )
        client.complete(req)
        client.complete(req)
    assert asked[::2] == asked[1::2]  # the second turn of a run is on the same member and effort
    got = Counter(asked[::2])
    assert got[(B, "high")] > 2 * got[(B, "low")] > 0
    assert got[(B, "high")] + got[(B, "low")] > 390


def test_a_members_own_effort_wins_and_without_choices_the_jobs_is_used() -> None:
    asked: list[tuple[str, str | None]] = []
    client = _client([Member(A, "medium")], {}, asked)
    client.complete(llm.LlmRequest(model="acp-x", reasoning_effort="low", effort_choices=["high"]))
    client = _client([Member(B)], {}, asked)
    client.complete(llm.LlmRequest(model="acp-x", reasoning_effort="low"))
    assert asked == [(A, "medium"), (B, "low")]


def test_review_odds_prints_each_arm_of_the_group(isolated_env, capsys: pytest.CaptureFixture[str]) -> None:  # type: ignore[no-untyped-def]
    assert cli.main(["review", "odds", "acp-small"]) == 0
    out = capsys.readouterr().out
    assert "codex/gpt-6.2-sol" in out
    assert cli.main(["review", "odds", "nope"]) == 2


def test_a_review_is_sized_as_recorded_when_it_ran_else_by_the_pull_request(db_session) -> None:  # type: ignore[no-untyped-def]
    _review(db_session, items=[], lines=3000)
    _review(db_session, items=[])
    db_session.commit()
    assert sorted(o.band for o in armodds._scores(db_session, [1, 2]).values()) == [0, 3]


def test_a_review_of_unknown_cost_is_given_the_average_of_its_size() -> None:
    now = datetime.datetime(2027, 1, 10, tzinfo=datetime.UTC)
    answered = [
        ((A, "low"), armodds.Outcome(1, 0, now), 1.0),
        ((A, "low"), armodds.Outcome(1, 0, now), 3.0),
        ((A, "low"), armodds.Outcome(1, 2, now), 10.0),
        ((B, "low"), armodds.Outcome(1, 0, now), None),
        ((B, "low"), armodds.Outcome(1, 2, now), None),
        (("c", "low"), armodds.Outcome(1, 3, now), None),  # no review of this size has a cost: the average of all
    ]
    seen = armodds._tally(answered, now)
    assert seen[(B, "low")].cost == pytest.approx(2.0 + 10.0)
    assert seen[("c", "low")].cost == pytest.approx(14.0 / 3)
    assert armodds._tally([((A, "low"), armodds.Outcome(1, 0, now), None)], now) == {}  # nothing to rank by


def test_a_job_that_is_not_a_review_is_drawn_by_the_same_rankings() -> None:
    asked: list[tuple[str, str | None]] = []
    weight = {(A, "medium"): 0.0001, (B, "medium"): 1.0}
    client = _client([Member(A), Member(B)], weight, asked)
    for run_id in range(50):
        client.complete(llm.LlmRequest(model="acp-x", run_id=run_id, reasoning_effort="medium"))
    assert set(asked) == {(B, "medium")}  # the job's own effort is kept


def test_a_job_that_names_no_effort_has_one_drawn_by_the_rankings() -> None:
    asked: list[tuple[str, str | None]] = []
    weight = {(A, "low"): 0.0001, (A, "medium"): 0.0001, (A, "high"): 1.0}
    client = _client([Member(A)], weight, asked)
    client.default_efforts = ["none", "low", "medium", "high"]
    for run_id in range(50):
        client.complete(llm.LlmRequest(model="acp-x", run_id=run_id))
    assert set(asked) == {(A, "high")}
    asked.clear()
    client.complete(llm.LlmRequest(model="acp-x", reasoning_effort="none"))  # named, so kept
    assert asked == [(A, "none")]
