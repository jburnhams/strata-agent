import datetime
import json
import math
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import engine, settings
from strataagent.models import AgentRun, RunEvent
from strataagent.review import choice, context, modelshare, status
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


def policy(cope: str, **over: Any) -> engine.ContextPolicy:
    ladder = [engine.ContextRung(model="glm>free", limit=150_000), engine.ContextRung(model="small", limit=200_000)]
    return engine.ContextPolicy(cope=cope, limit=100_000, ladder=ladder, **over)  # type: ignore[arg-type]


def events(s: Session, run: AgentRun, kind: str) -> list[RunEvent]:
    return list(s.scalars(select(RunEvent).where(RunEvent.run_id == run.id, RunEvent.kind == kind)))


def cope(s: Session, run: AgentRun, state: dict[str, Any], p: engine.ContextPolicy, tmp: Path) -> None:
    engine.cope_with_context(s, run, state, p, artifact_root=tmp)


def test_below_threshold_does_nothing(db_session: Session, tmp_path: Path) -> None:
    run = new_run(db_session)
    state: dict[str, Any] = {"messages": turns(8), "ctx_last": 50_000}
    cope(db_session, run, state, policy("compact+switch"), tmp_path)
    assert not events(db_session, run, "compaction")
    assert not events(db_session, run, "context_switch")
    assert "model_now" not in state


def test_compact_stubs_near_limit_and_never_switches(db_session: Session, tmp_path: Path) -> None:
    run = new_run(db_session)
    state: dict[str, Any] = {"messages": turns(8), "ctx_last": 85_000}
    cope(db_session, run, state, policy("compact"), tmp_path)
    assert len(events(db_session, run, "compaction")) == 1
    assert not events(db_session, run, "context_switch")
    assert state["compact_turns"] == [run.turns]
    assert any(str(m["content"]).startswith("[Compacted") for m in state["messages"] if m["role"] == "tool")
    state["ctx_last"] = 99_000
    cope(db_session, run, state, policy("compact"), tmp_path)
    assert "model_now" not in state


def test_switch_moves_up_the_ladder_one_rung_at_a_time(db_session: Session, tmp_path: Path) -> None:
    run = new_run(db_session)
    state: dict[str, Any] = {"messages": turns(8), "ctx_last": 95_000, "served_by": "haiku"}
    p = policy("switch")
    cope(db_session, run, state, p, tmp_path)
    assert not events(db_session, run, "compaction")
    assert (state["model_now"], state["limit_now"], state["served_by"]) == ("glm>free", 150_000, "")
    assert state["switches"][0]["from"] == run.model
    state["ctx_last"] = 100_000  # under 90 % of the new limit: stays
    cope(db_session, run, state, p, tmp_path)
    assert state["model_now"] == "glm>free"
    state["ctx_last"] = 140_000
    cope(db_session, run, state, p, tmp_path)
    assert state["model_now"] == "small"
    assert len(state["switches"]) == 2
    state["ctx_last"] = 199_000
    cope(db_session, run, state, p, tmp_path)  # top of the ladder: nowhere to go
    assert state["model_now"] == "small"
    assert len(events(db_session, run, "context_switch")) == 2


def test_compact_then_switch_switches_after_repeated_compactions(db_session: Session, tmp_path: Path) -> None:
    run = new_run(db_session)
    state: dict[str, Any] = {"messages": turns(12), "ctx_last": 85_000}
    p = policy("compact+switch", keep_turns=2)
    cope(db_session, run, state, p, tmp_path)
    assert len(events(db_session, run, "compaction")) == 1
    assert "model_now" not in state
    run.turns += 1
    state["messages"] += turns(4)[1:]
    state["ctx_last"] = 86_000
    cope(db_session, run, state, p, tmp_path)
    assert state["model_now"] == "glm>free"  # the second compaction in the window moves it up
    assert state["compact_turns"] == []


def test_compact_then_switch_switches_when_nothing_is_left_to_stub(db_session: Session, tmp_path: Path) -> None:
    run = new_run(db_session)
    state: dict[str, Any] = {"messages": turns(2), "ctx_last": 95_000}
    cope(db_session, run, state, policy("compact+switch"), tmp_path)
    assert not events(db_session, run, "compaction")
    assert state["model_now"] == "glm>free"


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
    assert context.parse_cope("compact|switch") == ["compact", "switch"]
    assert context.canonical_cope(" compact | off ") == "compact|off"
    with pytest.raises(ValueError, match="review_context_cope"):
        context.parse_cope("squash")
    assert settings._context_cope("") == "off"
    assert settings._context_limits("") == ""
    assert settings._context_limits("x=2000") == "x=2000"
    assert context.policy_for("small", "off", LIMITS) is None
    p = context.policy_for("claude-haiku-5-5-api>free", "compact", LIMITS)
    assert p is not None
    assert p.limit == 100_000
    assert p.ladder == []
    p = context.policy_for("claude-haiku-5-5-api>free", "switch", LIMITS)
    assert p is not None
    assert len(p.ladder) == 2
    assert context.is_group("small")
    assert context.is_group("small-fast")
    assert context.is_group("free2")
    assert not context.is_group("glm")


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


def test_a_continued_or_retried_run_keeps_the_model_it_moved_to_but_not_the_old_compaction_turns() -> None:
    old = {
        "model_now": "big",
        "limit_now": 400_000,
        "ctx_peak": 9,
        "ctx_last": 8,
        "switches": [{"to": "big"}],
        "compact_turns": [5, 6],
    }
    new: dict[str, Any] = {}
    engine.carry_context(old, new)
    assert new["model_now"] == "big"
    assert new["switches"] == [{"to": "big"}]
    assert "compact_turns" not in new
