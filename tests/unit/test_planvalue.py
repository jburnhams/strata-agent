import datetime
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import acp, cli, clients, engine, llm, planvalue
from strataagent.models import AgentRun, PipelineRun
from strataagent.review import listing, status

VALUES = {
    "Claude Max 5x": {"claude-haiku-5.5": 80.0},
    "ChatGPT Plus": {"gpt-6.2-sol": 10.0},
    "Google AI Pro": {"gemini-4-helium": 25.0},
}
NOW = datetime.datetime(2027, 1, 2, tzinfo=datetime.UTC)


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("STRATA_AGENT_HOME", str(tmp_path))
    return tmp_path


def refresh(**kwargs):  # type: ignore[no-untyped-def]
    given = {"claude": lambda: "Claude Max 5x", "codex": lambda: "ChatGPT Plus", "source": lambda: VALUES, "now": NOW}
    return planvalue.refresh("Google AI Pro", **{**given, **kwargs})


def broken() -> str:
    raise OSError("signed out")


def test_a_multiplier_is_the_plans_figure_for_the_model() -> None:
    assert planvalue.multiplier("claude-code/haiku", "claude-haiku-5-5-api") is None  # nothing read yet
    _, new = refresh()
    assert new == []
    assert planvalue.multiplier("claude-code/haiku", "claude-haiku-5-5-api") == 80.0
    assert planvalue.multiplier("codex/gpt-6.2-sol", "gpt-6.2-sol") == 10.0
    for agent in ("agy/gemini-helium", "google-ai-plan/gemini-helium"):
        assert planvalue.multiplier(agent, "gemini-helium") == 25.0
    assert planvalue.multiplier("opencode/some-free", "some-free") is None
    assert planvalue.multiplier("codex/other", "other") is None


def test_a_failed_read_keeps_the_last_figures_and_is_reported_once() -> None:
    refresh()
    later = NOW + datetime.timedelta(days=1)
    kept, new = refresh(codex=broken, now=later)
    assert len(new) == 1
    assert "codex" in new[0]
    assert kept["plans"]["codex"]["name"] == "ChatGPT Plus"
    assert planvalue.multiplier("codex/gpt-6.2-sol", "gpt-6.2-sol") == 10.0
    _, again = refresh(codex=broken, now=later)
    assert again == []  # still failing, already said

    def down():  # type: ignore[no-untyped-def]
        raise OSError("no network")

    kept, new = refresh(source=down, now=later)
    assert len(new) == 1
    assert "mypriors" in new[0]
    assert kept["plans"]["claude"]["read"] == later.isoformat(timespec="seconds")
    assert planvalue.multiplier("claude-code/haiku", "claude-haiku-5-5-api") == 80.0
    _, new = refresh(claude=lambda: "Claude Max 50x")
    assert len(new) == 1
    assert "Max 50x" in new[0]


def test_the_plans_are_read_from_each_cli(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said = '{"subscriptionType": "max", "planTier": "max_5x"}'
    windows = sys.platform == "win32"  # which cannot start a shell script
    claude = home / ("claude.cmd" if windows else "claude")
    claude.write_text(f"@echo off\necho {said}\n" if windows else f"#!/bin/sh\necho '{said}'\n")
    claude.chmod(0o755)
    assert planvalue.claude_plan(str(claude)) == "Claude Max 5x"
    sessions = home / "codex" / "sessions" / "2027"
    sessions.mkdir(parents=True)
    monkeypatch.setenv("CODEX_HOME", str(home / "codex"))
    with pytest.raises(ValueError, match="no recent"):
        planvalue.codex_plan()
    (sessions / "rollout-1.jsonl").write_text(json.dumps({"rate_limits": {"plan_type": "plus"}}))
    assert planvalue.codex_plan() == "ChatGPT Plus"


def test_plan_value_show_prints_what_was_read(capsys: pytest.CaptureFixture[str], isolated_env) -> None:  # type: ignore[no-untyped-def]
    refresh()
    assert cli.main(["plan-value", "show"]) == 0
    assert "Google AI Pro" in capsys.readouterr().out


def test_an_agents_call_is_worth_its_list_price_over_the_plans_figure() -> None:
    client = acp.AcpClient({}, pricer=lambda _m, _s: 2.0, multiplier=lambda _m: 80.0)
    got = client._priced("claude-code/haiku", [{"input": 10, "output": 1}])
    assert got.effective_cost_usd == pytest.approx(0.025)
    unknown = acp.AcpClient({}, pricer=lambda _m, _s: 2.0, multiplier=lambda _m: None)
    assert unknown._priced("opencode/x", [{"input": 10}]).effective_cost_usd is None


def test_past_calls_are_priced_at_todays_figures() -> None:
    refresh()
    asked: list[tuple[str, int]] = []

    class Direct(llm.StrataModelsClient):
        def list_cost(self, model: str, steps: list[llm.LlmUsage]) -> float | None:
            asked.append((model, len(steps)))
            return None if model == "gemini-helium" else 1.0

    cost = clients.effective_cost(Direct("http://127.0.0.1:1"))
    recorded = llm.LlmUsage(tokens_in=10, list_cost_usd=3.0)
    unpriced = llm.LlmUsage(tokens_in=10, model_steps=2, unpriced_steps=2)
    assert cost("codex/gpt-6.2-sol", [recorded, unpriced]) == pytest.approx(0.4)
    assert asked == [("gpt-6.2-sol", 2)]
    assert cost("agy/gemini-helium", [unpriced]) is None  # no list price
    assert cost("opencode/free", [recorded]) is None  # no plan, nothing charged
    assert cost("some-paid-model", [llm.LlmUsage(cost_usd=0.5)]) == 0.5


def test_the_reviews_own_line_says_about_what_was_paid() -> None:
    line = status.Usage(cost_usd=0.0, list_cost_usd=0.8, models="codex/gpt-6.2-sol", effective_cost_usd=0.086).line(
        None
    )
    assert "about $0.0860 paid" in line


def test_a_run_with_any_call_of_unknown_value_has_no_total() -> None:
    def run() -> AgentRun:
        return cast(
            AgentRun,
            SimpleNamespace(
                tokens_in=0,
                tokens_out=0,
                cache_read=0,
                cache_write=0,
                cost_usd=0.0,
                list_cost_usd=None,
                effective_cost_usd=None,
                peak_context=0,
                model="m",
                resolved_model=None,
            ),
        )

    def count(r: AgentRun, **usage: float) -> None:
        engine._count_usage(cast(Session, None), r, {}, llm.LlmUsage(tokens_in=10, **usage))  # type: ignore[arg-type]

    r = run()
    count(r, effective_cost_usd=0.5)
    count(r, cost_usd=0.25)  # charged, not over a plan
    assert r.effective_cost_usd == 0.75
    count(r)  # a free or unpriced call
    assert r.effective_cost_usd is None
    count(r, effective_cost_usd=0.5)
    assert r.effective_cost_usd is None


def test_a_review_with_any_run_of_unknown_value_has_no_total(db_session) -> None:  # type: ignore[no-untyped-def]
    now = datetime.datetime.now(datetime.UTC)
    pipeline = PipelineRun(
        pipeline_name="p",
        status="done",
        current_stage=0,
        input_json="{}",
        state_json="{}",
        output_json=None,
        created=now,
        updated=now,
    )
    db_session.add(pipeline)
    db_session.flush()

    def add(cost: float | None, tokens: int) -> None:
        db_session.add(
            AgentRun(
                template_name="t",
                template_version=1,
                status="done",
                priority="high",
                model="m",
                spec_json="{}",
                state_json="{}",
                resolved_model="m",
                pending_llm_job_id=None,
                parent_run_id=None,
                pipeline_run_id=pipeline.id,
                stage_name=None,
                outcome_json="{}",
                tokens_in=tokens,
                tokens_out=0,
                effective_cost_usd=cost,
            )
        )
        db_session.flush()

    total = select(listing.total_effective_cost())
    add(0.5, 10)
    add(None, 0)  # it never reached a model
    assert db_session.scalar(total) == 0.5
    add(None, 10)
    assert db_session.scalar(total) is None
