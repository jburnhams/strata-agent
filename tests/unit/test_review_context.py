import datetime
import json
import math
import re
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import artifacts, engine, llm, settings, thinking
from strataagent.builtins import make_read_tool
from strataagent.models import AgentRun, RunEvent
from strataagent.review import choice, context, followup, modelshare, pipeline, status
from strataagent.review import policy as review_policy
from strataagent.reviewdata import compare
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool
from tests.unit.test_engine import FakeLlm
from tests.unit.test_review_reported import new_run

LIMITS = context.parse_limits(context.DEFAULT_LIMITS)


def turns(n: int) -> list[dict[str, Any]]:
    msgs: list[dict[str, Any]] = [{"role": "user", "content": "review"}]
    for i in range(n):
        msgs.append(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"c{i}",
                        "type": "function",
                        "function": {"name": "ReadFile", "arguments": f'{{"path": "f{i}"}}'},
                    }
                ],
            }
        )
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "line\n" * 600})
    return msgs


def policy(limit: int = 100_000) -> engine.ContextPolicy:
    ladder = [engine.ContextRung(model="glm>free", limit=150_000), engine.ContextRung(model="small", limit=200_000)]
    return engine.ContextPolicy(limit=limit, ladder=ladder)


def events(s: Session, run: AgentRun, kind: str) -> list[RunEvent]:
    return list(s.scalars(select(RunEvent).where(RunEvent.run_id == run.id, RunEvent.kind == kind)))


def move(s: Session, run: AgentRun, state: dict[str, Any], p: engine.ContextPolicy) -> str | None:
    return engine.fit_context(s, run, state, engine.RunSpec(context_policy=p), _tools(), FakeLlm([]))


def test_below_the_threshold_nothing_moves(db_session: Session) -> None:
    run = new_run(db_session)
    state: dict[str, Any] = {"messages": turns(8), "ctx_last": 89_999}
    move(db_session, run, state, policy())
    assert not events(db_session, run, "context_switch")
    assert "model_now" not in state


def test_switch_moves_up_the_ladder_one_rung_at_a_time_without_editing_or_carrying_thinking(
    db_session: Session,
) -> None:
    run = new_run(db_session)
    messages = turns(8)
    messages[1] |= {thinking.FIELD: {"data": "t"}, thinking.PREFIX: "h"}
    said = [m["content"] for m in messages]
    state: dict[str, Any] = {"messages": messages, "ctx_last": 90_000, "served_by": "haiku"}
    p = policy()
    move(db_session, run, state, p)
    assert (state["model_now"], state["limit_now"], state["served_by"]) == ("glm>free", 150_000, "")
    assert state["switches"][0]["from"] == run.model
    assert [m["content"] for m in state["messages"]] == said  # no answered result is stubbed
    assert not any(thinking.FIELD in m or thinking.PREFIX in m for m in state["messages"])
    state["ctx_last"] = 100_000  # under 90 % of the new limit: stays
    move(db_session, run, state, p)
    assert state["model_now"] == "glm>free"
    state["ctx_last"] = 140_000
    move(db_session, run, state, p)
    assert state["model_now"] == "small"
    state["ctx_last"] = 199_000
    assert (
        move(db_session, run, state, p) == "context limit (200000 tokens) reached"
    )  # top of the ladder: nowhere to go
    assert state["model_now"] == "small"
    assert len(events(db_session, run, "context_switch")) == len(state["switches"]) == 2


def test_a_stored_spec_with_the_retired_compaction_fields_still_reads() -> None:
    old = {
        "model": "small",
        "compaction": {"trigger_chars": 80_000, "keep_turns": 4},
        "context_policy": {"cope": "compact+switch", "limit": 100_000, "ladder": [], "compact_at": 0.8},
    }
    spec = engine.RunSpec.model_validate(old)
    assert spec.context_policy == engine.ContextPolicy(limit=100_000)


def test_context_of_and_limits() -> None:
    class U:
        tokens_in, cache_read, cache_write = 100, 300, 50

    assert engine.context_of(U()) == 350
    assert context.limit_of("claude-haiku-5-5-api>free", LIMITS) == 100_000
    assert context.limit_of("other", LIMITS) == context.DEFAULT_LIMIT
    assert [r.model for r in context.ladder_above("claude-haiku-5-5-api>free", LIMITS)] == [
        "glm-5.3-opencode-go-api>free",
        "small",
    ]
    assert context.ladder_above("small", LIMITS) == []


def test_parsing_and_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    assert context.canonical_limits("b=2000, a=1000") == "a=1000,b=2000"
    for bad in ("a", "a=x", "a=5", "a=1000,a=2000"):
        with pytest.raises(ValueError, match="review_context_limits"):
            context.parse_limits(bad)
    assert settings._context_limits("") == ""
    assert settings._context_limits("x=2000") == "x=2000"
    p = context.policy_for("claude-haiku-5-5-api>free", LIMITS)
    assert (p.limit, len(p.ladder)) == (100_000, 2)
    assert context.policy_for("claude-haiku-5-5-api>free", LIMITS, switches=False).ladder == []
    assert llm.is_group("small")
    assert llm.is_group("small-fast")
    assert llm.is_group("free2")
    assert not llm.is_group("glm")


def test_prediction_and_weights() -> None:
    assert context.size_of({}) is None
    assert context.size_of({"pr_lines": 0, "pr_files": 0}) is None
    small, big = context.Size(10, 1), context.Size(5000, 80)
    assert context.predict(big, "glm-5.3") > context.predict(big, "haiku") > context.predict(small, "haiku")
    assert context.fits(small, "haiku", 100_000) > context.fits(big, "haiku", 100_000)
    models = ["claude-haiku-5-5-api", "small"]
    assert context.weights(models, LIMITS, None) == [1.0, 1.0]
    w = context.weights(models, LIMITS, big)
    assert w[0] < w[1]
    assert min(w) >= context.FLOOR
    assert math.isclose(context.fits(small, "haiku", 10**9), 1.0)


def test_pick_weighted_follows_the_weights_and_is_stable() -> None:
    opts = ["a", "b"]
    counts = {"a": 0, "b": 0}
    for n in range(2000):
        d = {"repo": "r", "number": n}
        got = context.pick_weighted(opts, [1.0, 3.0], d, "model")
        assert got == context.pick_weighted(opts, [1.0, 3.0], d, "model")
        counts[got] += 1
    assert 0.18 < counts["a"] / 2000 < 0.32
    assert context.pick_weighted(["x"], [0.1], {"repo": "r", "number": 1}, "model") == "x"
    assert 0 <= choice.fraction({"repo": "r", "number": 1}, "model") < 1


class RT:
    model = "claude-haiku-5-5-api|small"
    context_route = True
    context_limits = LIMITS


def test_pick_for_routes_by_size_and_label_hides_a_routed_draw() -> None:
    rt = RT()
    huge = {"repo": "r", "number": 1, "pr_lines": 50_000, "pr_files": 400}
    smalls = {"haiku": 0, "small": 0}
    for n in range(600):
        d = {"repo": "r", "number": n, "pr_lines": 3, "pr_files": 1}
        smalls["haiku" if modelshare.pick_for(rt, d).startswith("claude") else "small"] += 1
    bigs = {"haiku": 0, "small": 0}
    for n in range(600):
        d = {**huge, "number": n}
        bigs["haiku" if modelshare.pick_for(rt, d).startswith("claude") else "small"] += 1
    assert bigs["haiku"] < smalls["haiku"]
    assert modelshare.pick_for(rt, {"repo": "r", "number": 1}) in (
        "claude-haiku-5-5-api",
        "small",
    )  # no size: equal draw
    assert modelshare.routed(rt)
    assert modelshare.label(rt, "r", 1) == ""
    rt.context_route = False
    assert not modelshare.routed(rt)
    assert modelshare.label(rt, "r", 1) in ("claude-haiku-5-5-api", "small")


def test_fit_recovers_known_coefficients() -> None:
    rows: list[tuple[int, int, bool, int]] = []
    for i in range(1, 60):
        lines, files, glm = i * 40, i % 9 + 1, i % 2 == 0
        rows.append(
            (
                lines,
                files,
                glm,
                round(math.exp(9 + 0.1 * math.log1p(lines) + 0.2 * math.log1p(files) + (0.4 if glm else 0))),
            )
        )
    got = context.fit(rows)
    assert got is not None
    assert got["n"] == 59
    assert abs(got["shift"]["glm"] - 0.4) < 0.01
    assert abs(got["coef"]["files"] - 0.2) < 0.01
    assert context.fit(rows[:5]) is None
    assert context.fit([(1, 1, False, 100)] * 20) is None  # constant columns


def test_status_wording() -> None:
    named = status.ReviewStatus(None, "r/x", 1, "abc", "small")  # type: ignore[arg-type]
    unnamed = status.ReviewStatus(None, "r/x", 1, "abc", "")  # type: ignore[arg-type]
    assert (named.by, named.tag) == ("automated, small", " (small)")
    assert (unnamed.by, unnamed.tag) == ("automated", "")


def test_review_context_is_read_from_the_runs(db_session: Session) -> None:
    from strataagent.models import PipelineRun
    from strataagent.reviewdata import live

    now = datetime.datetime.now(datetime.UTC)
    pr = PipelineRun(
        pipeline_name="review",
        status="done",
        current_stage=0,
        input_json="{}",
        state_json="{}",
        output_json=None,
        created=now,
        updated=now,
    )
    db_session.add(pr)
    db_session.commit()
    run = new_run(db_session)
    run.pipeline_run_id = pr.id
    run.model = "glm>free"
    run.spec_json = json.dumps({"context": {"context_cope": "switch"}})
    run.state_json = json.dumps({"ctx_peak": 123_456})
    db_session.add_all(
        [
            RunEvent(run_id=run.id, seq=i, kind=k, payload_json="{}", created=run.created)
            for i, k in enumerate(("compaction", "compaction", "context_switch"))
        ]
    )
    db_session.commit()
    got = live.context_of_review(db_session, pr.id)
    assert got == {"model": "glm>free", "cope": "switch", "peak": 123_456, "compactions": 2, "switches": 1}
    assert live.context_of_review(db_session, pr.id + 99)["model"] is None
    assert live._find([{"a": 1}, {"b": {"c": 2}}], "c") == 2


def test_a_continued_or_retried_run_keeps_the_model_it_moved_to() -> None:
    old = {"model_now": "big", "limit_now": 400_000, "ctx_peak": 9, "ctx_last": 8, "switches": [{"to": "big"}]}
    new: dict[str, Any] = {}
    engine.carry_context(old, new)
    assert new["model_now"] == "big"
    assert new["switches"] == [{"to": "big"}]


def test_a_follow_up_keeps_the_model_it_moved_up_to_and_another_model_gets_no_thinking(db_session: Session) -> None:
    run = new_run(db_session)
    messages = [{"role": "assistant", "content": "a", thinking.FIELD: {"data": "t"}, thinking.PREFIX: "h"}]
    run.state_json = json.dumps({"messages": messages, "model_now": "big", "limit_now": 200_000, "ctx_last": 7})
    db_session.commit()
    same = followup.resume_start(db_session, run.id, "More.", model=run.model)
    assert (same.state["model_now"], same.state["limit_now"], same.state["ctx_last"]) == ("big", 200_000, 7)
    assert thinking.FIELD in same.messages[0]
    other = followup.resume_start(db_session, run.id, "More.", model="another")
    assert "model_now" not in other.state
    assert thinking.FIELD not in other.messages[0]


def test_no_review_moves_up_from_a_free_group_or_in_the_bench() -> None:
    class Rt:
        model = "free"
        context_route = False
        context_limits = LIMITS
        switch_models = True

    data = {"repo": "r", "number": 1}
    assert pipeline.context_policy_for(Rt(), data).ladder == []  # type: ignore[arg-type]
    rt = Rt()
    rt.model = "claude-haiku-5-5-api"
    assert pipeline.context_policy_for(rt, data).ladder  # type: ignore[arg-type]
    rt.switch_models = False
    assert pipeline.context_policy_for(rt, data).ladder == []  # type: ignore[arg-type]


def _spec(restarts: int = 1, **budgets: Any) -> engine.RunSpec:
    return engine.RunSpec(
        model="m",
        system_prompt="s",
        initial_user_message="Review it. Only the parser.",
        priority="high",
        context_policy=engine.ContextPolicy(limit=100_000),
        budgets=engine.RunBudgets(context_restarts=restarts, **budgets),
    )


def _tools() -> ToolGroup:
    def work(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        return ToolResult(text="line 1\nline 2")

    schema: dict[str, Any] = {"type": "object", "properties": {}}
    return ToolGroup(
        [ToolSpec(name="work", description="", parameters=schema, handler=work), make_read_tool(), make_complete_tool()]
    )


def _call(tokens: int, name: str = "work", text: str = "", **args: Any) -> llm.LlmResponse:
    return llm.LlmResponse(
        text=text,
        usage=llm.LlmUsage(tokens_in=tokens),
        tool_calls=[llm.LlmToolCall(id=f"{name}{tokens}", name=name, arguments=args)] if name else [],
    )


def _done(tokens: int) -> llm.LlmResponse:
    return _call(tokens, "Complete", status="done", summary="ok")


def _drive(db_session: Session, tmp_path: Path, spec: engine.RunSpec, script: list[llm.LlmResponse]) -> Any:
    fake = FakeLlm(script)
    run = engine.create_run(db_session, spec)
    done = engine.drive_run(db_session, run.id, llm_client=fake, tools=_tools(), artifact_root=tmp_path)
    return done, fake, json.loads(done.state_json)


def test_a_run_at_the_top_of_its_ladder_restarts_from_a_summary(db_session: Session, tmp_path: Path) -> None:
    summary = llm.LlmResponse(text="Checked line 1.", usage=llm.LlmUsage(tokens_in=93_000))
    run, fake, state = _drive(db_session, tmp_path, _spec(), [_call(95_000), summary, _done(20_000)])
    assert run.status == "done"
    asked = fake.requests[1].messages[-1]["content"]
    assert asked == engine.SUMMARY_REQUEST
    assert fake.requests[1].tools == fake.requests[0].tools == fake.requests[2].tools  # the same tools and instructions
    fresh = fake.requests[2].messages
    assert [m["role"] for m in fresh] == ["user", "user"]
    assert fresh[0]["content"] == "Review it. Only the parser."
    assert "<summary>\nChecked line 1.\n</summary>" in fresh[1]["content"]
    ref = re.search(r"work\(\{\}\): artifact://([0-9a-f]{64})", fresh[1]["content"])
    assert ref is not None
    assert artifacts.read_bytes(db_session, ref[1], root=tmp_path)[1].decode() == "line 1\nline 2"
    (event,) = events(db_session, run, "conversation_restart")
    got = json.loads(event.payload_json)
    assert (got["reason"], got["tokens_before"], got["tokens_after"]) == ("context", 95_000, 20_000)
    old = json.loads(artifacts.read_bytes(db_session, got["transcript"].removeprefix("artifact://"), root=tmp_path)[1])
    assert old[-1]["content"] == "Checked line 1."
    assert any(m["role"] == "tool" for m in old)  # the old conversation is kept whole
    assert state["restarts"] == 1
    assert run.turns == 3  # the summary turn is charged to the run


def test_without_restarts_the_run_gets_its_final_turn(db_session: Session, tmp_path: Path) -> None:
    run, fake, _ = _drive(db_session, tmp_path, _spec(0), [_call(95_000), _done(96_000)])
    assert "Budget exhausted (context limit (100000 tokens) reached)" in fake.requests[1].messages[-1]["content"]
    assert not events(db_session, run, "conversation_restart")


def test_a_restart_that_leaves_the_context_above_half_is_the_last(db_session: Session, tmp_path: Path) -> None:
    summary = llm.LlmResponse(text="S", usage=llm.LlmUsage(tokens_in=93_000))
    script = [_call(95_000), summary, _call(60_000), _call(92_000), _done(93_000)]
    run, fake, state = _drive(db_session, tmp_path, _spec(2), script)
    assert state["restart_spent"] is True
    assert "Budget exhausted (context limit" in fake.requests[4].messages[-1]["content"]
    assert len(events(db_session, run, "conversation_restart")) == 1


@pytest.mark.parametrize("answer", [_call(93_000), _call(93_000, "")])
def test_a_summary_turn_that_is_no_summary_leaves_the_conversation(
    db_session: Session, tmp_path: Path, answer: llm.LlmResponse
) -> None:
    run, fake, state = _drive(db_session, tmp_path, _spec(), [_call(95_000), answer, _done(96_000)])
    assert len(events(db_session, run, "context_summary_failed")) == 1
    assert "restarts" not in state
    assert "Budget exhausted (context limit" in fake.requests[2].messages[-1]["content"]
    refused = [m["content"] for m in state["messages"] if m.get("tool_call_id") == "work93000"]
    assert refused == (["Not run: this turn was only for the summary."] if answer.tool_calls else [])


def test_the_templates_own_high_water_mark_comes_first(db_session: Session, tmp_path: Path) -> None:
    spec = _spec(context_high_water_tokens=50_000)
    _, fake, _ = _drive(db_session, tmp_path, spec, [_call(55_000), _done(56_000)])
    assert "context_high_water_tokens (50000) reached" in fake.requests[1].messages[-1]["content"]


def test_an_agent_that_serves_the_turn_manages_its_own_context(db_session: Session, tmp_path: Path) -> None:
    class Agent(FakeLlm):
        def answers_now(self, _model: str) -> bool:
            return True

    fake = Agent([_call(95_000), _done(96_000)])
    run = engine.create_run(db_session, _spec(0))
    engine.drive_run(db_session, run.id, llm_client=fake, tools=_tools(), artifact_root=tmp_path)
    assert not events(db_session, run, "budget_stop")


def _summary(tokens: int, text: str = "S") -> llm.LlmResponse:
    return llm.LlmResponse(text=text, usage=llm.LlmUsage(tokens_in=tokens))


def test_a_second_restart_keeps_every_earlier_result_and_one_summary(db_session: Session, tmp_path: Path) -> None:
    script = [
        _call(95_000),
        _summary(93_000, "first"),
        _call(20_000),
        _call(95_100),
        _summary(93_000, "second"),
        _done(20_000),
    ]
    run, fake, state = _drive(db_session, tmp_path, _spec(2), script)
    assert state["restarts"] == 2
    assert len(state["restart_results"]) == 3
    fresh = fake.requests[-1].messages
    assert sum("<summary>" in str(m["content"]) for m in fresh) == 1
    assert "second" in fresh[-1]["content"]
    assert len(events(db_session, run, "conversation_restart")) == 2


def test_a_run_without_read_is_not_restarted(db_session: Session, tmp_path: Path) -> None:
    fake = FakeLlm([_call(95_000), _done(96_000)])
    run = engine.create_run(db_session, _spec())
    tools = ToolGroup([make_complete_tool()])
    engine.drive_run(db_session, run.id, llm_client=fake, tools=tools, artifact_root=tmp_path)
    (event,) = events(db_session, run, "context_summary_failed")
    assert "no Read tool" in event.payload_json


def test_a_summary_turn_the_budget_refuses_is_taken_back(db_session: Session, tmp_path: Path) -> None:
    _, fake, state = _drive(db_session, tmp_path, _spec(max_turns=1), [_call(95_000), _done(96_000)])
    assert engine.SUMMARY_REQUEST not in [m.get("content") for m in fake.requests[1].messages]
    assert "max_turns (1) reached" in fake.requests[1].messages[-1]["content"]
    assert "summarising" not in state


def test_a_summary_request_that_overflows_is_taken_back(db_session: Session, tmp_path: Path) -> None:
    class Overflowing(FakeLlm):
        def complete(self, request: llm.LlmRequest) -> llm.LlmResponse:
            if request.messages[-1].get("content") == engine.SUMMARY_REQUEST:
                raise llm.ContextOverflowError("too long")
            return super().complete(request)

    fake = Overflowing([_call(95_000), _done(96_000)])
    run = engine.create_run(db_session, _spec())
    engine.drive_run(db_session, run.id, llm_client=fake, tools=_tools(), artifact_root=tmp_path)
    assert engine.SUMMARY_REQUEST not in [m.get("content") for m in fake.requests[-1].messages]


def test_a_run_that_carries_on_keeps_what_restarting_has_done(db_session: Session) -> None:
    old = {"restarts": 1, "restart_spent": True, "restart_results": ["- r"], "summarising": {"tokens_before": 9}}
    old["restarted"] = {"tokens_before": 9, "transcript": "artifact://t"}
    run = new_run(db_session)
    run.state_json = json.dumps({**old, "messages": [{"role": "user", "content": engine.SUMMARY_REQUEST}]})
    db_session.commit()
    carried = json.loads(engine.continue_run(db_session, run).state_json)
    assert {k: carried[k] for k in old} == old
    follow = followup.resume_start(db_session, run.id, "More.", model=run.model)
    assert follow.state["restart_results"] == ["- r"]
    assert not {"restarts", "restart_spent", "restarted", "summarising"} & follow.state.keys()
    assert [m["content"] for m in follow.messages] == ["More."]


def test_a_persons_answer_stays_in_the_new_conversation(db_session: Session, tmp_path: Path) -> None:
    fake = FakeLlm([_call(95_000), _summary(93_000), _done(20_000)])
    run = engine.create_run(db_session, _spec())
    run.status = "waiting_human"
    engine.resume_from_human(db_session, run, "Only Python.", gate_id=1)
    db_session.commit()
    engine.drive_run(db_session, run.id, llm_client=fake, tools=_tools(), artifact_root=tmp_path)
    assert "Only Python." in [m["content"] for m in fake.requests[2].messages]
    assert not any("human_answer" in m for r in fake.requests for m in r.messages)


def test_the_restart_setting_takes_zero_to_two_and_alternatives() -> None:
    for good in ("0", "2", "0|1"):
        assert settings._context_restarts(good) == good
    with pytest.raises(ValueError, match="review_context_restarts"):
        settings._context_restarts("3")
    assert review_policy.ADDED_FIELDS["context_restarts"] == "0"
    assert "context_restarts=0" in " ".join(compare.arm_of(json.dumps({"context_restarts": 0})))


def test_a_restart_starts_a_new_cache_baseline_and_a_fork_keeps_the_archived_results(
    db_session: Session, tmp_path: Path
) -> None:
    first = llm.LlmResponse(
        usage=llm.LlmUsage(tokens_in=95_000, cache_read=90_000),
        tool_calls=[llm.LlmToolCall(id="w", name="work", arguments={})],
    )
    summary = llm.LlmResponse(
        text="S", usage=llm.LlmUsage(tokens_in=93_000, cache_read=91_000)
    )  # the old one, still cached
    run, _, state = _drive(db_session, tmp_path, _spec(), [first, summary, _done(20_000)])
    assert not events(db_session, run, "cache_collapse")
    child = engine.spawn_subagent(db_session, run.id, "Look again.", mode="fork")
    assert json.loads(child.state_json)["restart_results"] == state["restart_results"]
