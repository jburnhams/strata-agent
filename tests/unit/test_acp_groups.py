import json
import os
import random
import time
from pathlib import Path
from typing import Any

import pytest

from strataagent import acp, acp_groups, llm

GROUPS = acp_groups.parse("acp-small=agy/a,codex/b@high,small-fast")


def request(**kwargs: Any) -> llm.LlmRequest:
    fields: dict[str, Any] = {"model": "acp-small", "messages": [{"role": "user", "content": "go"}], "run_id": 1}
    return llm.LlmRequest.model_validate(fields | kwargs)


class Plans(acp_groups.Limits):
    def __init__(self, **left: float) -> None:
        super().__init__()
        self.plans = left

    def left(self, agent_model: str) -> float | None:
        return self.plans.get(agent_model.partition("/")[0])


class Strata:
    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        return llm.LlmResponse(text="strata", resolved_model=req.model)

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise NotImplementedError

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        raise NotImplementedError


class Client(acp.AcpClient):
    """The group logic with the agent turn faked: `down` members fail."""

    def __init__(self, down: tuple[str, ...] = (), **left: float) -> None:
        self.spread: list[float] = []
        super().__init__({}, fallback=Strata(), groups=GROUPS, reserve=10, limits=Plans(**left))
        self.down = set(down)
        draws = iter(range(99, 0, -1))
        self.random = lambda: next(draws) / 100 if not self.spread else self.spread.pop(0)  # listed order, unless given
        self.asked: list[tuple[str, str | None]] = []

    def _agent_turn(self, model: str, req: llm.LlmRequest) -> llm.LlmResponse:
        self.asked.append((model, req.reasoning_effort))
        if model in self.down:
            raise llm.LlmInfrastructureError(f"{model} is gone")
        return llm.LlmResponse(text="agent", resolved_model=model)


def test_runs_are_shared_in_proportion_to_what_is_left() -> None:
    client = Client(agy=90, codex=30)
    seeded = random.Random(1)  # noqa: S311 - a repeatable draw
    client.random = seeded.random
    served = [client.complete(request(run_id=i)).resolved_model for i in range(2000)]
    assert 0.72 < served.count("agy/a") / len(served) < 0.78  # 90 of 120


def test_a_plan_that_does_not_say_gets_the_average() -> None:
    client = Client(agy=40)
    seeded = random.Random(1)  # noqa: S311 - a repeatable draw
    client.random = seeded.random
    served = [client.complete(request(run_id=i)).resolved_model for i in range(2000)]
    assert 0.45 < served.count("codex/b") / len(served) < 0.55


def test_the_first_member_serves_and_a_failed_one_is_skipped_and_rested() -> None:
    assert Client().complete(request()).resolved_model == "agy/a"
    client = Client(down=("agy/a",))
    assert client.complete(request()).resolved_model == "codex/b"
    assert client.asked == [("agy/a", None), ("codex/b", "high")]
    assert client.complete(request(run_id=2)).resolved_model == "codex/b"
    assert [m for m, _ in client.asked].count("agy/a") == 1


def test_a_low_plan_takes_no_new_run_but_keeps_its_own() -> None:
    client = Client(agy=50)
    assert client.complete(request()).resolved_model == "agy/a"
    client.limits = Plans(agy=10)
    assert client.complete(request()).resolved_model == "agy/a"
    assert client.complete(request(run_id=2)).resolved_model == "codex/b"


def test_the_strata_group_is_the_last_resort() -> None:
    assert Client(agy=1, codex=10).complete(request()).resolved_model == "small-fast"
    assert Client(down=("agy/a", "codex/b")).complete(request(run_id=None)).resolved_model == "small-fast"


def test_an_overflow_or_nothing_left_is_raised() -> None:
    class Full(Client):
        def _agent_turn(self, model: str, req: llm.LlmRequest) -> llm.LlmResponse:
            raise llm.ContextOverflowError("too long")

    with pytest.raises(llm.ContextOverflowError):
        Full().complete(request())
    alone = Client(down=("agy/a", "codex/b"))
    alone.fallback = None
    with pytest.raises(llm.LlmInfrastructureError):
        alone.complete(request())


@pytest.mark.parametrize("spec", ["small=agy/a", "acp-x="])
def test_a_bad_group_is_refused(spec: str) -> None:
    with pytest.raises(ValueError, match="acp_groups"):
        acp_groups.parse(spec)


def test_each_plan_says_what_is_left(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    printed = {
        "claude": "Current session: 7% used · 5h\nCurrent week (all models): 98% used · resets 9pm",
        "agy": "Gemini Models\tWeekly Limit Remaining\t27%\t2026\nGemini Models\tFive Hour Limit Remaining\t81%\t2026\nClaude and GPT models\tWeekly Limit Remaining\t90%\t",
    }
    monkeypatch.setattr(acp_groups, "_output", lambda argv: printed[argv[0]])
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    limits = acp_groups.Limits()
    assert limits.left("claude-code/opus") == 2
    assert limits.left("agy/gemini-helium") == 27
    assert limits.left("agy/claude-x") == 90
    assert limits.left("google-ai-plan/gemini-helium") is None
    assert limits.left("codex/b") is None
    log = tmp_path / "sessions" / "rollout-1.jsonl"
    log.parent.mkdir()
    week = {"used_percent": 14.0, "resets_at": time.time() + 100}
    both = {"primary": week | {"used_percent": 30.0}, "secondary": week}
    log.write_text(json.dumps({"payload": {"rate_limits": both}}) + '\n{"rate_limits": \n')
    assert acp_groups.codex_left() == 70
    log.write_text(json.dumps({"payload": {"rate_limits": {"secondary": week | {"resets_at": 1}}}}))
    os.utime(log)
    assert acp_groups.codex_left() == 100
    printed["agy"] = printed["claude"] = ""
    assert acp_groups.agy_left("gemini") is None
    assert acp_groups.claude_left() is None


def test_a_missing_command_says_nothing() -> None:
    assert acp_groups.claude_left("no-such-command-here") is None


def test_opencode_goes_first_wherever_listed() -> None:
    client = Client(agy=90)
    client.groups = acp_groups.parse("acp-g=agy/a,google-ai-plan/x,small-fast")
    assert client.complete(request(model="acp-g")).resolved_model == "google-ai-plan/x"
    client.down = {"google-ai-plan/x"}
    assert client.complete(request(model="acp-g", run_id=2)).resolved_model == "agy/a"


def test_a_held_member_resting_after_another_runs_failure_is_skipped() -> None:
    client = Client()
    assert client.complete(request()).resolved_model == "agy/a"
    client.down = {"agy/a"}
    client.complete(request(run_id=2))
    client.asked.clear()
    assert client.complete(request()).resolved_model == "codex/b"
    assert [m for m, _ in client.asked] == ["codex/b"]


def test_a_mapped_id_can_name_a_group() -> None:
    client = Client(down=("agy/a",))
    client.models = {"*": "acp-small"}
    assert client.complete(request(model="free")).resolved_model == "codex/b"
