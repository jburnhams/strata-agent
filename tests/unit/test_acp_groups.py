import json
import os
import random
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from strataagent import acp, acp_gate, acp_groups, llm

GROUPS = acp_groups.parse("acp-small=agy/a,codex/b@high")


class Waited(Exception):
    """The group found nothing to ask and was about to wait."""


@pytest.fixture(autouse=True)
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STRATA_AGENT_HOME", str(tmp_path / "home"))


def request(**kwargs: Any) -> llm.LlmRequest:
    fields: dict[str, Any] = {"model": "acp-small", "messages": [{"role": "user", "content": "go"}], "run_id": 1}
    return llm.LlmRequest.model_validate(fields | kwargs)


class Plans(acp_groups.Limits):
    def __init__(self, **left: float) -> None:
        super().__init__()
        self.plans = left

    def left(self, agent_model: str) -> float | None:
        return self.plans.get(agent_model.partition("/")[0])


class Client(acp.AcpClient):
    """The group logic with the agent turn faked: `down` members fail, `spent` ones have no allowance."""

    def __init__(self, down: tuple[str, ...] = (), spent: tuple[str, ...] = (), **left: float) -> None:
        self.spread: list[float] = []
        super().__init__({}, groups=GROUPS, reserve=10, limits=Plans(**left))
        self.spent = set(spent)
        self.slept: list[float] = []
        self.now = time.time()
        self.gate.clock = lambda: self.now
        self.wake: Callable[[], None] | None = None
        self.sleep = self._sleep
        self.down = set(down)
        draws = iter(range(99, 0, -1))
        self.random = lambda: next(draws) / 100 if not self.spread else self.spread.pop(0)  # listed order, unless given
        self.asked: list[tuple[str, str | None]] = []

    def _sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        if self.wake is None:
            raise Waited
        self.now += seconds + 1
        self.wake()

    def _agent_turn(self, model: str, req: llm.LlmRequest) -> llm.LlmResponse:
        self.asked.append((model, req.reasoning_effort))
        if model in self.spent:
            raise acp.AllowanceSpent("usage limit reached")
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


def test_a_spent_harness_is_tried_once_every_ten_minutes_and_the_group_waits() -> None:
    client = Client(spent=("agy/a", "codex/b"))
    with pytest.raises(Waited):
        client.complete(request())
    assert [m for m, _ in client.asked] == ["agy/a", "codex/b"]
    with pytest.raises(Waited):
        client.complete(request(run_id=2))
    assert len(client.asked) == 2  # both marked: not asked again yet
    client.wake = client.spent.clear
    assert client.complete(request(run_id=3)).resolved_model == "agy/a"
    assert 590 < client.slept[-1] <= 600
    assert client.gate.wait("agy") == 0


def test_a_group_with_every_plan_at_the_reserve_waits() -> None:
    client = Client(agy=1, codex=10)
    client.wake = lambda: setattr(client, "limits", Plans(agy=50, codex=10))
    assert client.complete(request()).resolved_model == "agy/a"
    assert client.slept == [600]


def test_an_overflow_or_nothing_left_is_raised() -> None:
    class Full(Client):
        def _agent_turn(self, model: str, req: llm.LlmRequest) -> llm.LlmResponse:
            raise llm.ContextOverflowError("too long")

    with pytest.raises(llm.ContextOverflowError):
        Full().complete(request())
    with pytest.raises(llm.LlmInfrastructureError, match="gone"):
        Client(down=("agy/a", "codex/b")).complete(request())


@pytest.mark.parametrize("spec", ["small=agy/a", "acp-x=", "acp-x=agy/a,small-fast"])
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
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))  # no saved sessions: the command is asked as it is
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


def test_saved_sessions_are_hidden_from_the_usage_check(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "projects").mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(acp_groups.sys, "platform", "linux")
    monkeypatch.setattr(acp_groups.shutil, "which", lambda _name: "/usr/bin/bwrap")
    asked: list[list[str]] = []
    works = True

    def output(argv: list[str]) -> str:
        asked.append(argv)
        return "" if argv[0].endswith("bwrap") and not works else "Current session: 7% used"

    monkeypatch.setattr(acp_groups, "_output", output)
    assert acp_groups.claude_left() == 93
    assert [a[0] for a in asked] == ["/usr/bin/bwrap"]
    assert asked[0][asked[0].index("--tmpfs") + 1] == str(tmp_path / "projects")
    works = False  # bubblewrap cannot run here: asked as it is
    asked.clear()
    assert acp_groups.claude_left() == 93
    assert [a[0] for a in asked] == ["/usr/bin/bwrap", "claude"]


def test_processes_share_what_is_left(tmp_path: Path) -> None:
    asked: list[str] = []

    def limits() -> acp_groups.Limits:
        one = acp_groups.Limits(root=tmp_path)
        one.readers = {"claude-code": lambda model: asked.append(model) or 40.0}
        return one

    assert limits().left("claude-code/opus") == 40
    assert limits().left("claude-code/opus") == 40
    assert asked == ["opus"]
    saved = tmp_path / "claude-code-opus.json"
    saved.write_text(json.dumps({"at": time.time() - acp_groups.USAGE_TTL_S - 1, "left": 90}))
    assert limits().left("claude-code/opus") == 40
    saved.write_text("{")
    assert limits().left("claude-code/opus") == 40
    assert asked == ["opus"] * 3


def test_a_missing_command_says_nothing() -> None:
    assert acp_groups.claude_left("no-such-command-here") is None


def test_opencode_goes_first_wherever_listed() -> None:
    client = Client(agy=90)
    client.groups = acp_groups.parse("acp-g=agy/a,google-ai-plan/x")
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


def test_only_one_call_gets_the_try_when_it_comes_due(tmp_path: Path) -> None:
    now = [1000.0]
    one, two = (acp_gate.Gate(tmp_path, clock=lambda: now[0]) for _ in range(2))
    assert one.claim("agy") is False
    one.block("agy")
    assert two.claim("agy") is None
    now[0] += 600
    stale = (tmp_path / "agy").stat().st_mtime_ns
    assert one.claim("agy") is True
    assert two.claim("agy") is None
    assert not (tmp_path / f"agy.{stale}.claim").exists() or two.wait("agy") == 600
    one.clear("agy")
    assert two.claim("agy") is False
    assert acp_gate.harness("google-ai-plan/x") == acp_gate.harness("opencode/y") == "opencode"


def test_a_mark_cleared_while_claiming_is_not_put_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gate = acp_gate.Gate(tmp_path, every=0)
    gate.block("agy")
    touch = Path.touch

    def cleared_meanwhile(self: Path, mode: int = 0o666, exist_ok: bool = True) -> None:
        touch(self, mode, exist_ok)
        if self.name.endswith(".claim"):
            (tmp_path / "agy").unlink()

    monkeypatch.setattr(Path, "touch", cleared_meanwhile)
    assert gate.claim("agy") is None
    assert gate.claim("agy") is False


@pytest.mark.skipif(sys.platform == "win32", reason="places are POSIX file locks")
def test_a_full_member_is_passed_over_and_a_held_one_is_waited_for(tmp_path: Path) -> None:
    client = Client()
    client.places = acp_gate.Places({"agy": 1}, tmp_path / "busy")
    elsewhere = acp_gate.Places({"agy": 1}, tmp_path / "busy")
    assert client.complete(request()).resolved_model == "agy/a"  # run 1 is now on agy
    with elsewhere.take("agy/a") as taken:
        assert taken
        assert client.complete(request(run_id=2)).resolved_model == "codex/b"
        with pytest.raises(Waited):
            client.complete(request())
    assert client.slept == [acp.BUSY_S]
    assert client.complete(request()).resolved_model == "agy/a"


def test_a_lower_priority_comes_after_the_whole_of_the_one_above() -> None:
    members = acp_groups.parse("acp-g=agy/c > agy/a, codex/b @high>google-ai-plan/x".replace(" ", ""))["acp-g"]
    assert [(m.model, m.tier) for m in members] == [("agy/c", 0), ("agy/a", 1), ("codex/b", 1), ("google-ai-plan/x", 2)]
    client = acp.AcpClient({})
    client.limits = acp_groups.Limits()
    client.limits.readers = {}
    client.random = iter([0.1, 0.9, 0.5, 0.5, 0.5]).__next__
    drawn = [m.model for m in client._draw(members, llm.LlmRequest(model="acp-g"))]
    assert drawn[0] == "agy/c"
    assert set(drawn[1:3]) == {"agy/a", "codex/b"}
    assert drawn[3] == "google-ai-plan/x"


def test_antigravity_counts_claude_apart_from_gemini() -> None:
    assert acp_gate.allowance("agy/claude-sonnet-5-5") != acp_gate.allowance("agy/gemini-helium") == "agy"
    assert acp_gate.allowance("claude-code/sonnet") == "claude-code"
    assert acp_gate.allowance("opencode-go/claude-haiku-5-5") != acp_gate.allowance("google-ai-plan/x")


def test_every_member_is_asked_first_on_its_share_of_weighted_runs() -> None:
    members = acp_groups.parse("acp-g=google-ai-plan/x,agy/a>codex/b")["acp-g"]
    client = acp.AcpClient({}, explore=0.02)
    client.limits = acp_groups.Limits()
    client.limits.readers = {}
    weighted = llm.LlmRequest(model="acp-g", effort_choices=["low"])

    def first(at: float, req: llm.LlmRequest = weighted) -> str:
        client.random = iter([0.5, 0.5, at]).__next__
        return client._draw(members, req)[0].model

    # The OpenCode member goes first as a rule; each member, a later tier's too, has its own 2%.
    assert [first(at) for at in (0.0, 0.019, 0.021, 0.041, 0.061, 0.9)] == [
        "google-ai-plan/x",
        "google-ai-plan/x",
        "agy/a",
        "codex/b",
        "google-ai-plan/x",
        "google-ai-plan/x",
    ]
    # A share too large for the group is an even split of it, not a share for the first members only.
    client.explore = 1.0
    assert [first(at) for at in (0.0, 0.34, 0.67)] == ["google-ai-plan/x", "agy/a", "codex/b"]
    client.explore = 0.02
    # A run that is not drawn by findings is not explored: the random number for it is never asked for.
    client.random = iter([0.5, 0.5]).__next__
    assert client._draw(members, llm.LlmRequest(model="acp-g"))[0].model == "google-ai-plan/x"
