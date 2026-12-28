import json
from collections import Counter
from contextlib import nullcontext

import pytest

from strataagent import armodds, cli, llm
from strataagent.acp import AcpClient
from strataagent.acp_groups import Member
from strataagent.armodds import Arm, Seen
from strataagent.models import AgentRun, RunEvent

A, B = "codex/a", "claude-code/b"


def test_no_findings_data_is_an_even_draw() -> None:
    arms = [(A, "low"), (A, "high"), (B, "low")]
    assert armodds.weights(arms, {}) == [1.0, 1.0, 1.0]
    assert armodds.weights(arms, {(A, "low"): Seen(50, 0)}) == [1.0, 1.0, 1.0]  # nothing was found by anyone


def test_weights_follow_findings_with_a_charge_for_effort() -> None:
    seen = {(A, "low"): Seen(100, 100), (A, "high"): Seen(100, 100), (B, "low"): Seen(100, 200)}
    low, high, better, unknown = armodds.weights([(A, "low"), (A, "high"), (B, "low"), (B, "high")], seen)
    assert better > low > high  # as many findings for more effort is worth less
    assert better > unknown > high  # an arm with no reviews takes the average


def test_a_few_reviews_move_an_arm_little_and_none_is_dropped() -> None:
    seen = {(A, "low"): Seen(1000, 1000), (B, "low"): Seen(1, 0), (B, "medium"): Seen(100000, 0)}
    good, few, none = armodds.weights([(A, "low"), (B, "low"), (B, "medium")], seen)
    average = 1 / 3
    assert few == pytest.approx(average * 20 / 21)
    assert none == pytest.approx(average * armodds.FLOOR)
    assert good > few > none


def test_table_chances_sum_to_one_and_a_fixed_effort_is_one_arm() -> None:
    rows = armodds.table([(A, None), (B, "medium")], ["low", "high"], {(A, "low"): Seen(10, 10)})
    assert [(m, e) for m, e, *_ in rows] == [(A, "low"), (A, "high"), (B, "medium")]
    assert sum(r[-1] for r in rows) == pytest.approx(1.0)


def _run(s, *, findings: int, model: str, effort: str, followup: bool = False, stage: str = "review") -> None:  # type: ignore[no-untyped-def]
    run = AgentRun(
        template_name=armodds.TEMPLATE_NAME,
        template_version=1,
        status="done",
        priority="high",
        model="acp-small",
        spec_json=json.dumps({"context": {"stage": stage, "followup": followup}}),
        state_json="{}",
        resolved_model=model,
        pending_llm_job_id=None,
        parent_run_id=None,
        pipeline_run_id=None,
        stage_name=None,
        outcome_json=json.dumps({"status": "done", "findings": [{}] * findings}),
    )
    s.add(run)
    s.flush()
    for seq, (m, e) in enumerate([("codex/earlier", "low"), (model, effort)]):
        payload = json.dumps({"resolved_model": m, "reasoning_effort": e})
        s.add(RunEvent(run_id=run.id, seq=seq, kind="llm_response", payload_json=payload, created=run.created))


def test_history_counts_first_reviews_under_the_arm_that_answered_last(db_session) -> None:  # type: ignore[no-untyped-def]
    session = db_session
    _run(session, findings=2, model=A, effort="low")
    _run(session, findings=9, model=A, effort="low")  # capped
    _run(session, findings=1, model=A, effort="low", followup=True)
    _run(session, findings=1, model=A, effort="low", stage="verify")
    session.commit()
    assert armodds.history(session) == {(A, "low"): Seen(2, 5)}
    odds = armodds.Odds(lambda: nullcontext(session))
    assert odds([(A, "low"), (B, "low")]) == [pytest.approx(2.5), pytest.approx(2.5)]


def test_an_unreadable_history_is_an_even_draw() -> None:
    def broken():  # type: ignore[no-untyped-def]
        raise OSError("no database")

    assert armodds.Odds(broken)([(A, "low"), (B, "low")]) == [1.0, 1.0]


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
