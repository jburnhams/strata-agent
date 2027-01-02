"""The ACP backend against a real process and real HTTP (`tests/utils/fake_acp.py`); only OpenCode and its model are stood in for."""

import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent import acp, acp_agents, clients, engine, llm, settings
from strataagent.tools import ToolGroup, make_complete_tool

TOOL = {"name": "lookup", "description": "Look up a word", "parameters": {"type": "object"}}


def stand_in(folder: Path, script: Path) -> Path:
    """An executable that runs `script` with this interpreter, on any system."""
    if sys.platform == "win32":
        command = folder / "agent.cmd"
        command.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    else:
        command = folder / "agent"
        command.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        command.chmod(0o755)
    return command


@dataclass
class Fake:
    build: Callable[..., acp.AcpClient]
    prompts: Callable[[], list[dict[str, Any]]]

    def __call__(self, **kwargs: Any) -> acp.AcpClient:
        return self.build(**kwargs)


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fake:
    monkeypatch.setenv("STRATA_AGENT_HOME", str(tmp_path / "home"))
    script = Path(__file__).parent.parent / "utils" / "fake_acp.py"
    command = stand_in(tmp_path, script)
    usage, prompts = tmp_path / "usage.jsonl", tmp_path / "prompts.jsonl"
    monkeypatch.setenv("FAKE_ACP_USAGE", str(usage))
    monkeypatch.setenv("FAKE_ACP_PROMPTS", str(prompts))

    def lines(path: Path) -> list[dict[str, Any]]:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def build(**kwargs: Any) -> acp.AcpClient:
        models = kwargs.pop("models", {"*": "plan/model"})
        return acp.AcpClient(
            models, command=str(command), agy_command=str(command), usage_reader=lambda _sid: lines(usage), **kwargs
        )

    return Fake(build, lambda: lines(prompts))


def request(**kwargs: Any) -> llm.LlmRequest:
    fields: dict[str, Any] = {"model": "small", "system": "be brief", "tools": [TOOL], "run_id": 1}
    fields["messages"] = [{"role": "user", "content": "go"}]
    return llm.LlmRequest.model_validate(fields | kwargs)


def answered(req: llm.LlmRequest, resp: llm.LlmResponse, *results: str) -> list[dict[str, Any]]:
    """The history the engine builds after a tool turn."""
    calls = [
        {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
        for c in resp.tool_calls
    ]
    replies = [
        {"role": "tool", "tool_call_id": c.id, "content": r} for c, r in zip(resp.tool_calls, results, strict=True)
    ]
    return [*req.messages, {"role": "assistant", "content": resp.text, "tool_calls": calls}, *replies]


def test_tool_turns_are_handed_to_the_caller_and_settled(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_ACP_STEPS", json.dumps([[["lookup", {"w": "a"}], ["lookup", {"w": "b"}]]]))
    client = fake()
    first = client.complete(request())
    assert [(c.name, c.arguments["w"]) for c in first.tool_calls] in (
        [("lookup", "a"), ("lookup", "b")],
        [("lookup", "b"), ("lookup", "a")],
    )
    assert first.stop_reason == "tool_use"
    assert first.model_seconds is not None
    assert 0 <= first.model_seconds < 30
    assert first.usage.tokens_in == 0  # the step is not over until it has the results
    messages = answered(request(), first, "one", "two")
    usage = client.settle(1, messages, over=False)
    assert usage is not None
    assert (usage.tokens_in, usage.tokens_out) == (100, 1)
    assert (usage.model_steps, usage.cost_usd, usage.listed_usd) == (1, 0, 0)
    assert first.reasoning_effort == acp.DEFAULT_EFFORT
    last = client.complete(request(messages=messages))
    assert sorted(last.text.split()) == ["one", "tools=lookup", "two"]  # parallel calls arrive in either order
    assert last.usage.tokens_in == 7
    assert last.resolved_model == "plan/model"
    assert len(fake.prompts()) == 1  # one conversation, not one per turn
    assert fake.prompts()[0]["system"] == "be brief"


def test_a_changed_history_starts_again_with_it_written_out(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_ACP_STEPS", json.dumps([[["lookup", {}]]]))
    client = fake()
    first = client.complete(request())
    messages = answered(request(), first, "one")
    messages[0] = {"role": "user", "content": "go (compacted)"}
    client.complete(request(messages=messages))
    second = "".join(b.get("text", "") for b in fake.prompts()[1]["content"])
    assert "already under way" in second
    assert "go (compacted)" in second
    assert "Called lookup" in second
    client.close()


def test_a_finished_run_stops_its_agent(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_ACP_STEPS", json.dumps([[["lookup", {}]]]))
    client = fake()
    first = client.complete(request())
    assert client.settle(1, answered(request(), first, "done"), over=True) is not None
    assert client.settle(1, [], over=False) is None


class Direct:
    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        return llm.LlmResponse(text=f"direct:{req.model}")

    def submit_async(self, req: llm.LlmRequest) -> int:
        return 5

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return llm.LlmResponse(text=f"polled {job_id}")


class Woken(Exception):
    """Raised by the faked sleep: the call was about to wait."""


def waits(client: acp.AcpClient, times: list[float], then: Callable[[], None] | None = None) -> None:
    """Fake the client's sleep: note how long, then move the gate's clock on; after `then`, or give up without one."""
    now = [time.time()]
    client.gate.clock = lambda: now[0]

    def sleep(seconds: float) -> None:
        times.append(seconds)
        if then is None:
            raise Woken
        now[0] += seconds + 1
        then()

    client.sleep = sleep


def test_a_spent_allowance_waits_and_tries_again(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_ACP_ERROR", "You've reached your monthly allowance")
    client = fake(fallback=Direct())
    slept: list[float] = []
    waits(client, slept, lambda: monkeypatch.delenv("FAKE_ACP_ERROR"))
    assert client.complete(request()).text != "direct:small"
    assert len(slept) == 1
    assert 590 < slept[0] <= 600
    assert len(fake.prompts()) == 2
    assert client.gate.wait("plan") == 0


def test_the_caller_is_told_before_a_wait(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_ACP_ERROR", "You've reached your monthly allowance")
    client = fake(fallback=Direct())
    waits(client, [], lambda: monkeypatch.delenv("FAKE_ACP_ERROR"))
    told: list[str] = []
    client.complete(request().model_copy(update={"on_wait": lambda reason, _: told.append(reason)}))
    assert told == ["allowance"]


def test_another_failure_is_raised(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_ACP_ERROR", "boom")
    with pytest.raises(llm.LlmInfrastructureError, match="boom"):
        fake(fallback=Direct()).complete(request())


def test_a_passing_rate_limit_is_raised_and_a_spent_harness_is_left_alone(
    fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_ACP_ERROR", "rate limit, try again")
    client = fake(fallback=Direct())
    with pytest.raises(llm.LlmInfrastructureError, match="rate limit"):
        client.complete(request())
    monkeypatch.setenv("FAKE_ACP_ERROR", "Free usage limit reached.")
    waits(client, [])
    with pytest.raises(Woken):
        client.complete(request(run_id=None))
    other = fake(fallback=Direct())  # another process: the same marks
    waits(other, [])
    with pytest.raises(Woken):
        other.complete(request(run_id=None))
    assert len(fake.prompts()) == 2


def test_models_can_stay_on_strata_models(fake: Fake) -> None:
    client = fake(models={"small": "strata-models", "*": "plan/model"}, fallback=Direct())
    assert client.complete(request()).text == "direct:small"
    assert client.model_for("free:some-model") == "plan/model"
    assert client.model_for("google-ai-plan/other>free") == "google-ai-plan/other"
    assert client.submit_async(request()) == 5
    assert client.poll_async(5) is not None


def test_an_acp_model_answers_now_and_only_the_rest_is_batched(fake: Fake) -> None:
    client = fake(models={"small": "strata-models", "*": "plan/model"})
    assert client.answers_now("free")
    assert not client.answers_now("small")
    with pytest.raises(llm.LlmInfrastructureError):
        client.submit_async(request())
    with pytest.raises(llm.LlmInfrastructureError):
        client.poll_async(1)


def test_every_step_keeps_its_usage_and_an_evicted_image_keeps_the_conversation(
    fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_ACP_STEPS", json.dumps([[["lookup", {}]], [["lookup", {}]]]))
    client = fake()
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,aGk="}}
    req = request()
    first = client.complete(req)
    history = answered(req, first, "one")
    shown = [*history, {"role": "user", "content": [{"type": "text", "text": "the render"}, image]}]
    usage = client.settle(1, shown, over=False)
    assert usage is not None
    assert usage.tokens_in == 100
    second = client.complete(request(messages=shown))
    evicted = [*history, {"role": "user", "content": "the render\n[Evicted one-turn image(s) from earlier turn: x.]"}]
    again = answered(request(messages=evicted), second, "two")
    usage = client.settle(1, again, over=False)
    assert usage is not None
    assert usage.tokens_in == 200
    last = client.complete(request(messages=again))
    assert "two" in last.text
    assert len(fake.prompts()) == 1


def test_usage_is_read_from_the_agents_server(tmp_path: Path) -> None:
    rows = [{"type": "user"}, {"type": "assistant", "finish": "stop", "tokens": {"input": 3}}, {"type": "assistant"}]
    script = tmp_path / "api.py"
    script.write_text(f"print({json.dumps({'data': rows})!r})", encoding="utf-8")
    command = str(stand_in(tmp_path, script))
    assert acp_agents.read_usage(command, "ses_1") == [{"input": 3}]
    script.write_text("print('nonsense')", encoding="utf-8")
    assert acp_agents.read_usage(command, "ses_1") == []


def test_an_effort_is_passed_on_and_a_silent_agent_is_given_up(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    client = fake()
    assert client.complete(request(tools=[], reasoning_effort="low")).text == "tools="
    monkeypatch.setenv("FAKE_ACP_ERROR", "the context is too long")
    with pytest.raises(llm.ContextOverflowError):
        client.complete(request())
    monkeypatch.setenv("FAKE_ACP_ERROR", "")
    monkeypatch.setenv("FAKE_ACP_SILENT", "1")
    slow = fake(timeout=0.5)
    with pytest.raises(llm.LlmInfrastructureError):
        slow.complete(request())


def test_usage_counts_cache_and_reasoning() -> None:
    usage = acp.as_usage([{"input": 10, "output": 2, "reasoning": 3, "cache": {"read": 20, "write": 1}}])
    assert (usage.tokens_in, usage.tokens_out, usage.cache_read, usage.cache_write) == (31, 5, 20, 1)


def models_of(client: llm.LlmClient) -> dict[str, str]:
    assert isinstance(client, acp.AcpClient)
    return client.models


def test_the_setting_chooses_what_goes_to_an_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    assert models_of(clients.make_client()) == {}
    monkeypatch.setenv("STRATA_AGENT_LLM_BACKEND", "acp")
    assert models_of(clients.make_client()) == settings.acp_models()


def test_an_agent_id_goes_to_its_agent_whatever_the_backend() -> None:
    client = clients.make_client()
    assert isinstance(client, acp.AcpClient)
    assert client.model_for("agy/gemini-helium") == "agy/gemini-helium"
    assert client.model_for("small-fast") is None
    assert client.model_for("z-ai/glm-5.3:free") is None  # a strata-models id with a slash


def test_an_unmapped_id_needs_strata_models(fake: Fake) -> None:
    with pytest.raises(llm.LlmInfrastructureError, match="no ACP model"):
        fake(models={}).complete(request())


def test_agy_gets_our_prompt_and_tools_and_reports_usage_as_it_goes(
    fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_ACP_STEPS", json.dumps([[["lookup", {}]]]))
    client = fake(models={"*": "agy/gemini-helium"})
    first = client.complete(request(reasoning_effort="low"))
    assert first.resolved_model == "agy/gemini-helium"
    messages = answered(request(), first, "seen")
    usage = client.settle(1, messages, over=False)
    assert usage is not None
    last = client.complete(request(messages=messages, reasoning_effort="low"))
    assert "seen" in last.text
    total = usage.tokens_in + first.usage.tokens_in + last.usage.tokens_in
    assert total == 100 + 30 + 7  # the running totals, counted once
    assert fake.prompts()[0]["system"] == "be brief"


@pytest.mark.parametrize(("log", "turns"), [("logged", [3, 2]), ("unlogged", [1] * 5), ("garbled", [1] * 5)])
def test_calls_agy_sends_one_by_one_are_one_turn_when_its_log_shows_them_together(
    fake: Fake, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, log: str, turns: list[int]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("FAKE_AGY_SERIAL", log)
    monkeypatch.setattr(acp, "BATCH_QUIET_S", 0.2)
    words = [["a", "b", "c"], ["a", "d"]]  # "a" again: a new response's call is not given the old result
    monkeypatch.setenv("FAKE_ACP_STEPS", json.dumps([[["lookup", {"w": w}] for w in step] for step in words]))
    client = fake(models={"*": "agy/m"})
    req = request()
    sizes: list[int] = []
    said: list[str] = []
    while (response := client.complete(req)).tool_calls:
        sizes.append(len(response.tool_calls))
        results = [f"{c.arguments['w']}{len(sizes)}" for c in response.tool_calls]
        said += results
        req = request(messages=answered(req, response, *results))
        assert client.settle(1, req.messages, over=False) is not None
    assert sizes == turns
    assert response.text.split()[1:] == said  # each call got its own result, in the order agy sent them
    assert len(fake.prompts()) == 1


def test_agys_own_tools_are_refused_and_never_let_run(
    fake: Fake, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    agent = acp_agents.Antigravity()
    agent.prepare(tmp_path, "s", "http://127.0.0.1:1/mcp")

    def decide(name: str, **args: str) -> str:
        call = json.dumps({"toolCall": {"name": name, "args": args}})
        argv = [sys.executable, "-I", str(tmp_path / ".agents" / "gate.py")]
        out = subprocess.run(argv, input=call, capture_output=True, text=True, check=True).stdout
        return json.loads(out)["decision"]

    assert decide("call_mcp_tool", ServerName="keel") == "allow"
    assert decide("read_file", Path="/x/mcp/keel/lookup.json") == "allow"
    assert decide("read_file", Path="/x/mcp/keel/../../secret") == "deny"
    assert decide("call_mcp_tool", ServerName="other") == "deny"
    assert decide("run_command", CommandLine="id") == "deny"
    monkeypatch.setenv("FAKE_ACP_RAN", "run_command")
    with pytest.raises(llm.LlmInfrastructureError, match="ran its own tool"):
        fake(models={"*": "agy/m"}).complete(request())


def test_reviews_can_use_acp_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STRATA_AGENT_REVIEW_LLM_BACKEND", "acp")
    assert settings.llm_backend() == "strata-models"
    assert models_of(clients.make_client(backend=settings.review_llm_backend())) == settings.acp_models()
    assert models_of(clients.make_client()) == {}


def test_claude_code_and_codex_ids_name_their_agents() -> None:
    for prefix, kind in (("claude-code/", acp_agents.ClaudeCode), ("codex/", acp_agents.Codex)):
        agent, name = acp_agents.agent_for(prefix + "m", opencode="o", agy="a")
        assert (type(agent), name) == (kind, "m")
    assert (
        acp_agents.reviewer_label("x", ["claude-code/sonnet", "codex/gpt"]) == "Claude Code sonnet, Codex gpt via ACP"
    )


def test_claude_code_gets_only_our_tools_and_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("CLAUDECODE", "1")
    agent = acp_agents.ClaudeCode("claude-agent-acp")
    env, servers = agent.prepare(tmp_path, "be brief", "http://x/mcp")
    assert "ANTHROPIC_API_KEY" not in env
    assert "CLAUDECODE" not in env
    assert [s["name"] for s in servers] == ["keel"]
    meta = agent.session_extra("be brief")["_meta"]
    assert meta["systemPrompt"] == "be brief"
    assert meta["claudeCode"]["options"]["tools"] == []
    assert env["MCP_TOOL_TIMEOUT"] == env["CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT"] == "3600000"
    assert env["CLAUDE_CODE_MCP_AUTO_BACKGROUND_MS"] == "0"


def test_claude_code_usage_is_read_once_per_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    log = tmp_path / "projects" / "p" / "s1.jsonl"
    log.parent.mkdir(parents=True)
    used = {"input_tokens": 2, "output_tokens": 3, "cache_read_input_tokens": 5, "cache_creation_input_tokens": 7}
    row = json.dumps({"type": "assistant", "message": {"id": "m1", "usage": used}})
    log.write_text(f"{row}\n{row}\n{{half", encoding="utf-8")
    assert acp_agents.ClaudeCode("c").steps("s1") == [{"input": 2, "output": 3, "cache": {"read": 5, "write": 7}}]


def test_codex_is_locked_down_and_its_usage_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text('[mcp_servers.node_repl]\ncommand = "x"\n', encoding="utf-8")
    env, servers = acp_agents.Codex("codex-acp").prepare(tmp_path, "be brief", "http://x/mcp")
    config = json.loads(env["CODEX_CONFIG"])
    assert servers == []
    assert config["mcp_servers"]["node_repl"] == {"enabled": False}
    assert config["mcp_servers"]["keel"]["default_tools_approval_mode"] == "approve"
    assert config["features"]["shell_tool"] is False
    used = {"input_tokens": 10, "cached_input_tokens": 4, "output_tokens": 6, "reasoning_output_tokens": 2}
    info = {"last_token_usage": used, "total_token_usage": {"total_tokens": 16}}
    row = json.dumps({"payload": {"type": "token_count", "info": info}})
    log = tmp_path / "sessions" / "2026" / "rollout-x-s1.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(f"{row}\n{row}\n", encoding="utf-8")
    assert acp_agents.Codex("c").steps("s1") == [{"input": 6, "output": 4, "reasoning": 2, "cache": {"read": 4}}]
    (tmp_path / "config.toml").unlink()
    assert acp_agents.Codex("c").prepare(tmp_path, "s", "u")[0]["CODEX_CONFIG"]


@pytest.mark.parametrize(
    "message",
    [
        "You've hit your 5-hour limit · resets 10:40pm (Europe/London)",
        "You've hit your weekly limit \u00b7 resets 9pm",
        "You've hit your session limit",
        "You've hit your usage limit. Upgrade to Pro.",
        "Individual quota reached. Resets in 3h.",
    ],
)
def test_each_plans_used_up_wording_is_recognised(message: str) -> None:
    assert acp._SPENT.search(message)  # pyright: ignore[reportPrivateUsage]


def test_a_transcript_too_long_for_the_agent_loses_old_results_and_keeps_the_newest() -> None:
    call = {"id": "c", "type": "function", "function": {"name": "ReadFile", "arguments": "{}"}}
    messages: list[dict[str, Any]] = [{"role": "user", "content": "the envelope"}]
    for n in range(8):
        messages.append({"role": "assistant", "content": "", "tool_calls": [call]})
        messages.append({"role": "tool", "tool_call_id": "c", "content": f"result {n} " + "x" * 1000})
    messages.append({"role": "user", "content": "<update>the threads</update>"})
    whole = "".join(b["text"] for b in acp.transcript(messages))
    assert "result 0" in whole
    cut = "".join(b["text"] for b in acp.transcript(messages, 5000))
    assert len(cut) < len(whole)
    assert "result 0" not in cut
    assert "result 7" in cut
    assert cut.rstrip().endswith("<update>the threads</update>")
    assert "the envelope" in cut


def test_a_first_message_too_long_on_its_own_loses_its_middle() -> None:
    messages = [{"role": "user", "content": "start " + "d" * 5000 + " end"}, {"role": "user", "content": "newest"}]
    text = "".join(b["text"] for b in acp.transcript(messages, 1000))
    assert "start " in text
    assert " end" in text
    assert "newest" in text
    assert len(text) < 2000


def test_each_request_is_priced_and_one_without_a_price_is_counted(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple[str, list[int]]] = []

    def pricer(model: str, steps: list[llm.LlmUsage]) -> float | None:
        asked.append((model, [u.tokens_in for u in steps]))
        return 0.25 if len(asked) == 1 else None

    monkeypatch.setenv("FAKE_ACP_STEPS", json.dumps([[["lookup", {}]]]))
    client = fake(pricer=pricer)
    first = client.complete(request())
    messages = answered(request(), first, "one")
    step = client.settle(1, messages, over=False)
    assert step is not None
    assert (step.list_cost_usd, step.listed_usd, step.cost_usd, step.unpriced_steps) == (0.25, 0.25, 0, 0)
    last = client.complete(request(messages=messages))
    assert (last.usage.list_cost_usd, last.usage.unpriced_steps) == (None, 1)
    assert asked == [("plan/model", [100]), ("plan/model", [7])]


def test_list_cost_is_asked_of_strata_models(http_server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    http_server.route("POST", "/api/list-cost", {"list_cost_usd": 0.5})
    direct = llm.StrataModelsClient(http_server.url)
    step = llm.LlmUsage(tokens_in=30, cache_read=20, cache_write=1, tokens_out=5)
    assert direct.list_cost(settings.acp_list_price_name("sonnet"), [step]) == 0.5
    assert settings.acp_list_price_name("google-ai-plan/gemini-helium") == "gemini-helium"
    assert llm.StrataModelsClient("http://127.0.0.1:1").list_cost("sonnet", [step]) is None


def test_a_cut_off_price_answer_is_no_price() -> None:
    class Cut(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b'{"list_cost_usd": 0.5}')  # then the connection closes

        def log_message(self, format: str, *args: Any) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Cut) as server:
        threading.Thread(target=server.handle_request, daemon=True).start()
        direct = llm.StrataModelsClient(f"http://127.0.0.1:{server.server_port}")
        assert direct.list_cost("sonnet", [llm.LlmUsage(tokens_in=1)]) is None


@pytest.mark.parametrize("priced", [True, False])
def test_a_run_over_acp_stops_at_its_token_limit_and_shows_a_list_cost(
    db_session: Session, fake: Fake, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, priced: bool
) -> None:
    monkeypatch.setenv("FAKE_ACP_STEPS", json.dumps([[["lookup", {}]]] * 5))
    client = fake(pricer=lambda _model, steps: 0.01 * len(steps) if priced else None)
    spec = engine.RunSpec(
        system_prompt="be brief",
        initial_user_message="go",
        model="small",
        budgets=engine.RunBudgets(max_tokens_in=150),
    )
    run = engine.create_run(db_session, spec)
    final = engine.drive_run(
        db_session, run.id, llm_client=client, tools=ToolGroup([make_complete_tool()]), artifact_root=tmp_path
    )
    view = engine.summarize_run(final)
    assert view.status == "budget_exhausted"
    assert view.tokens_in >= 150
    assert view.cost_usd == 0
    assert (view.list_cost_usd > 0) is priced
    assert view.unpriced_requests == (0 if priced else 3)


def test_the_exploration_share_reaches_the_client_the_app_makes(monkeypatch: pytest.MonkeyPatch) -> None:
    def share() -> float:
        client = clients.make_client()
        assert isinstance(client, acp.AcpClient)
        return client.explore

    assert share() == 0.02
    monkeypatch.setenv("STRATA_AGENT_ACP_EXPLORE_PERCENT", "0")
    assert share() == 0.0
