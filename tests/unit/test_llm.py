import json
import re
from typing import Any

import pytest
from strata_python.clients import models as sm
from strata_python.http_server import ScriptedServer

from strataagent import llm


def test_cache_tracker_flags_unexpected_drop_and_ignores_small_fluctuations():
    t = llm.CacheTracker(min_drop_ratio=0.05, min_missed_tokens=2000)
    assert t.observe(llm.LlmUsage(tokens_in=10_000, cache_write=10_000)) is None
    assert t.established_tokens == 10_000
    # Tiny drop under threshold: no collapse.
    assert t.observe(llm.LlmUsage(tokens_in=10_000, cache_read=9_800)) is None
    # Sharp drop: collapse reported.
    c = t.observe(llm.LlmUsage(tokens_in=12_000, cache_read=2_000, cache_write=10_000))
    assert c is not None
    assert (c.established_tokens, c.cache_read_tokens, c.missed_tokens) == (10_000, 2_000, 8_000)
    assert t.established_tokens == 12_000


def _cold_after(
    tracker: llm.CacheTracker, *, now: float = 10.0, retention: float | None = 300.0, compacted: bool = False
) -> str | None:
    tracker.observe(llm.LlmUsage(tokens_in=10_000, cache_write=10_000), now=0.0)
    c = tracker.observe(
        llm.LlmUsage(tokens_in=10_000, cache_write=10_000), now=now, retention=retention, compacted=compacted
    )
    return c.reason if c else None


def test_a_cache_collapse_is_classified_and_only_unexpected_and_unknown_are_reported():
    assert _cold_after(llm.CacheTracker()) == "unexpected"
    assert _cold_after(llm.CacheTracker(), retention=None) == "unknown"  # the provider publishes no window
    assert _cold_after(llm.CacheTracker(), now=301.0) is None  # ttl_expired
    assert _cold_after(llm.CacheTracker(), compacted=True) is None


def test_a_prefix_that_moves_every_request_is_reported_once_until_a_healthy_read():
    t = llm.CacheTracker()
    assert _cold_after(t) == "unexpected"
    cold = llm.LlmUsage(tokens_in=10_000, cache_write=10_000)
    assert t.observe(cold, now=20.0, retention=300.0) is None
    assert t.observe(llm.LlmUsage(tokens_in=10_000, cache_read=10_000), now=30.0, retention=300.0) is None
    assert t.observe(cold, now=40.0, retention=300.0) is not None


def test_encode_image_block():
    blk = llm.encode_image_block("image/png", b"hi")
    assert blk == {"type": "image_url", "image_url": {"url": "data:image/png;base64,aGk="}}


def test_strata_models_client_sync_and_async_over_real_http(http_server: ScriptedServer):
    http_server.route(
        "POST",
        "/v1/chat/completions",
        {
            "model": "claude-haiku-4-5-20251001",
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "content": "thinking",
                        "tool_calls": [
                            {
                                "id": "tc_1",
                                "type": "function",
                                "function": {"name": "inspect", "arguments": '{"id": "r1"}'},
                            }
                        ],
                    },
                }
            ],
            "usage": {
                "prompt_tokens": 500,
                "completion_tokens": 50,
                "cache_read_input_tokens": 400,
                "cache_creation_input_tokens": 100,
                "cost_usd": 0.002,
            },
        },
        once=True,
    )
    http_server.route(
        "POST",
        "/v1/chat/completions",
        {"detail": "prompt is too long: maximum context length exceeded"},
        status=400,
        once=True,
    )
    http_server.route("POST", "/v1/chat/completions", {"detail": "server failed"}, status=500, once=True)

    http_server.route("POST", "/api/jobs/bulk", {"ids": [42]}, once=True)
    http_server.route("GET", "/api/jobs/42", {"id": 42, "status": "running"}, once=True)
    http_server.route(
        "GET",
        "/api/jobs/42",
        {
            "id": 42,
            "status": "done",
            "result": {
                "text": "done in batch",
                "resolved_model": "claude-haiku-4-5-20251001",
                "batch_id": "msgbatch_1",
                "usage": {"tokens_in": 100, "tokens_out": 20, "cost_usd": 0.0005},
            },
        },
        once=True,
    )
    http_server.route("GET", "/api/jobs/43", {"id": 43, "status": "failed", "error": "context window too long"})
    http_server.route("GET", "/api/jobs/44", {"id": 44, "status": "done", "result": "bad"})
    http_server.route("GET", "/api/jobs/45", {"id": 45, "status": "failed", "error": "over budget"})

    client = llm.StrataModelsClient(http_server.url)

    resp = client.complete(
        llm.LlmRequest(
            model="claude-haiku",
            priority="urgent",
            system="You are helpful.",
            messages=[{"role": "user", "content": "hi"}],
            tools=[{"type": "function", "function": {"name": "inspect", "parameters": {}}}],
            tool_choice="auto",
            max_tokens=256,
            run_id=7,
        )
    )
    assert resp.resolved_model == "claude-haiku-4-5-20251001"
    assert resp.text == "thinking"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].arguments == {"id": "r1"}
    assert (resp.usage.tokens_in, resp.usage.cache_read, resp.usage.cost_usd) == (500, 400, 0.002)
    hdrs = {k.lower(): v for k, v in http_server.requests[0].headers.items()}
    assert hdrs["x-strata-run-id"] == "7"
    # strata-models has no `urgent`: the real client asks for it as `high`.
    assert hdrs["x-strata-priority"] == "high"

    with pytest.raises(llm.ContextOverflowError):
        client.complete(llm.LlmRequest(model="overflow"))
    with pytest.raises(llm.LlmError, match="500"):
        client.complete(llm.LlmRequest(model="boom"))

    # Async batch job lifecycle: queued -> running -> done
    jid = client.submit_async(llm.LlmRequest(model="ok-batch", priority="normal"))
    assert jid == 42
    assert client.poll_async(42) is None
    batch_resp = client.poll_async(42)
    assert batch_resp is not None
    assert (batch_resp.text, batch_resp.batch_id) == ("done in batch", "msgbatch_1")

    with pytest.raises(llm.ContextOverflowError):
        client.poll_async(43)
    with pytest.raises(llm.LlmError, match="without a dict result"):
        client.poll_async(44)
    with pytest.raises(llm.LlmError, match="over budget"):
        client.poll_async(45)

    # Unreachable server raises LlmError
    bad_client = llm.StrataModelsClient("http://127.0.0.1:1", sleep=lambda _s: None)
    with pytest.raises(llm.LlmError, match="not reachable"):
        bad_client.complete(llm.LlmRequest(model="x"))


def test_a_gemini_thought_signature_survives_into_the_replayed_call():
    # Gemini 3 answers 400 to the next turn unless each replayed call carries the signature it returned
    from strata_python.clients import models as sm

    from strataagent import engine

    ans = sm.ChatAnswer.from_json(
        {"text": "", "tool_calls": [{"id": "c1", "name": "ListFiles", "arguments": {}, "thought_signature": "sig=="}]}
    )
    call = llm._from_chat_answer(ans).tool_calls[0]  # pyright: ignore[reportPrivateUsage]
    assert call.thought_signature == "sig=="
    assert engine._replayed_call(call)["thought_signature"] == "sig=="  # pyright: ignore[reportPrivateUsage]
    assert "thought_signature" not in engine._replayed_call(llm.LlmToolCall(id="c2", name="x"))  # pyright: ignore[reportPrivateUsage]


def test_the_client_waits_out_an_unreachable_service_but_not_an_error_answer():
    waits: list[float] = []
    client = llm.StrataModelsClient("http://127.0.0.1:9", sleep=waits.append)
    with pytest.raises(llm.LlmInfrastructureError, match="not reachable"):
        client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}]))
    assert waits == list(llm.StrataModelsClient.RETRY_WAITS_S)


@pytest.mark.parametrize(
    ("message", "waited", "outage"),
    [
        ("HTTP 503: overloaded", len(llm.StrataModelsClient.RETRY_WAITS_S), True),  # waited out, then an outage
        ("OpenCode API 503: Inference admission is unavailable", len(llm.StrataModelsClient.RETRY_WAITS_S), True),
        (
            "HTTP 500: internal error",
            0,
            True,
        ),  # not waited for, but still the provider's trouble and not the reviewer's
        ("HTTP 429: rate limited", 0, True),
        ("HTTP 400: bad request", 0, False),  # the call's own fault: a plain failure
    ],
)
def test_the_client_waits_out_an_overloaded_provider_only(
    message: str, waited: int, outage: bool, monkeypatch: pytest.MonkeyPatch
):
    def refuse(*_a: object, **_k: object) -> None:
        raise sm.JobFailed(message)

    monkeypatch.setattr(sm, "chat", refuse)  # the provider is the external here
    waits: list[float] = []
    client = llm.StrataModelsClient(sleep=waits.append)
    with pytest.raises(llm.LlmError, match=re.escape(message)) as raised:
        client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}]))
    assert len(waits) == waited
    # An exhausted outage is infrastructure (the engine records `infra_failure`, so a tolerated reviewer stops the review and is carried on).
    assert isinstance(raised.value, llm.LlmInfrastructureError) is outage


def test_a_call_that_outlasts_the_wait_is_followed_not_resent(monkeypatch: pytest.MonkeyPatch):
    sent: list[int] = []

    def slow(*_a: object, **_k: object) -> None:
        sent.append(1)
        raise sm.Unavailable("strata-models answered 504: job 7 is still running; poll GET /api/jobs/7")

    answers: list[dict[str, object] | None] = [None, {"text": "late"}]
    monkeypatch.setattr(sm, "chat", slow)  # the service is the external here
    monkeypatch.setattr(sm, "poll", lambda job_id, **_k: answers.pop(0))
    client = llm.StrataModelsClient(sleep=lambda _s: None)
    request = llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}])
    assert client.complete(request).text == "late"
    assert sent == [1]
    monkeypatch.setattr(sm, "poll", lambda job_id, **_k: None)
    with pytest.raises(llm.LlmInfrastructureError, match="did not finish"):
        client.complete(request)


def test_the_services_own_503_is_retried_over_real_http(http_server: ScriptedServer):
    http_server.route("POST", "/v1/chat/completions", {"detail": "overloaded"}, status=503, once=True)
    http_server.route(
        "POST",
        "/v1/chat/completions",
        {"model": "m", "choices": [{"message": {"role": "assistant", "content": "back"}, "finish_reason": "stop"}]},
    )
    waits: list[float] = []
    client = llm.StrataModelsClient(http_server.url, sleep=waits.append)
    assert client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}])).text == "back"
    assert waits == [llm.StrataModelsClient.RETRY_WAITS_S[0]]


def test_a_call_cut_by_a_restart_is_retried_however_long_it_ran(monkeypatch: pytest.MonkeyPatch):
    """A long Muse call in flight when strata-models restarts fails with a closed connection after minutes: that is the restart, not a
    timeout, so it is asked again (it was lost, not billed). A call that merely timed out after the same time is still not repeated."""
    clock = [0.0]
    monkeypatch.setattr(llm.time, "monotonic", lambda: clock[0])
    calls: list[int] = []

    def cut(*_a: object, **_k: object) -> dict[str, object]:
        clock[0] += 100.0  # the call ran for 100 s before it was cut
        calls.append(1)
        if len(calls) == 1:
            raise sm.Unavailable(
                "strata-models is not reachable at http://x: Remote end closed connection without response"
            )
        return {
            "model": "m",
            "choices": [{"message": {"role": "assistant", "content": "back"}, "finish_reason": "stop"}],
        }

    monkeypatch.setattr(sm, "chat", cut)
    waits: list[float] = []
    client = llm.StrataModelsClient(sleep=waits.append)
    assert client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}])).text == "back"
    assert len(calls) == 2
    assert len(waits) == 1

    calls.clear()

    def slow_timeout(*_a: object, **_k: object) -> None:
        clock[0] += 100.0
        calls.append(1)
        raise sm.Unavailable("strata-models is not reachable at http://x: timed out")

    monkeypatch.setattr(sm, "chat", slow_timeout)
    with pytest.raises(llm.LlmInfrastructureError):
        client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}]))
    assert len(calls) == 1


def test_a_cut_call_is_not_asked_again_once_the_lease_would_be_overrun(monkeypatch: pytest.MonkeyPatch):
    """Dropped calls are exempt from the 30 s rule only while the whole retry sequence plus one more longest call fits the lease."""
    clock = [0.0]
    monkeypatch.setattr(llm.time, "monotonic", lambda: clock[0])
    calls: list[int] = []

    def cut(*_a: object, **_k: object) -> None:
        clock[0] += 1700.0  # each attempt ran 1700 s before it was cut
        calls.append(1)
        raise sm.Unavailable(
            "strata-models is not reachable at http://x: Remote end closed connection without response"
        )

    monkeypatch.setattr(sm, "chat", cut)
    client = llm.StrataModelsClient(timeout=1800.0, sleep=lambda _s: None)
    with pytest.raises(llm.LlmInfrastructureError):
        client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}]))
    assert len(calls) == 1  # 1700 s + 502 s of waits + a 1800 s call is more than the lease


def test_cut_calls_are_asked_again_until_the_whole_sequence_would_overrun_the_lease(monkeypatch: pytest.MonkeyPatch):
    """The bound is cumulative: one 600 s cut fits (600+502+1800 < 3300) and retries after 2 s, the second (1202+500+1800 > 3300) is refused."""
    clock = [0.0]
    monkeypatch.setattr(llm.time, "monotonic", lambda: clock[0])
    calls: list[int] = []

    def cut(*_a: object, **_k: object) -> None:
        clock[0] += 600.0
        calls.append(1)
        raise sm.Unavailable(
            "strata-models is not reachable at http://x: Remote end closed connection without response"
        )

    monkeypatch.setattr(sm, "chat", cut)
    waits: list[float] = []
    client = llm.StrataModelsClient(
        timeout=1800.0, sleep=lambda w: (waits.append(w), clock.__setitem__(0, clock[0] + w))[0]
    )
    with pytest.raises(llm.LlmInfrastructureError):
        client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}]))
    assert len(calls) == 2
    assert waits == [2.0]


def test_the_chat_answer_carries_the_list_cost_beside_the_charge():
    from strata_python.clients import models as sm

    raw = {
        "text": "ok",
        "usage": {"prompt_tokens": 10, "completion_tokens": 2, "cost_usd": 0.0, "list_cost_usd": 0.0123},
    }
    usage = llm._from_chat_answer(sm.ChatAnswer.from_json(raw), raw).usage  # pyright: ignore[reportPrivateUsage]
    assert (usage.cost_usd, usage.list_cost_usd, usage.listed_usd) == (0.0, 0.0123, 0.0123)
    older = {"text": "ok", "usage": {"prompt_tokens": 10, "completion_tokens": 2, "cost_usd": 0.5}}
    usage = llm._from_chat_answer(sm.ChatAnswer.from_json(older), older).usage  # pyright: ignore[reportPrivateUsage]
    assert (usage.list_cost_usd, usage.listed_usd) == (
        None,
        0.5,
    )  # a service that gives no list price: what was charged


def test_the_list_cost_survives_the_real_http_path_sync_and_batch(http_server: ScriptedServer):
    http_server.route(
        "POST",
        "/v1/chat/completions",
        {
            "model": "muse-ember-1.1",
            "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 5, "cost_usd": 0.0, "list_cost_usd": 0.021},
        },
    )
    http_server.route("POST", "/api/jobs/bulk", {"ids": [91]}, once=True)
    http_server.route(
        "GET",
        "/api/jobs/91",
        {
            "id": 91,
            "status": "done",
            "result": {
                "text": "batch",
                "resolved_model": "muse-ember-1.1",
                "usage": {"tokens_in": 100, "tokens_out": 20, "cost_usd": 0.0, "list_cost_usd": 0.034},
            },
        },
    )
    client = llm.StrataModelsClient(http_server.url)
    sync = client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "hi"}]))
    assert (sync.usage.cost_usd, sync.usage.list_cost_usd) == (0.0, 0.021)
    job = client.submit_async(
        llm.LlmRequest(model="m", priority="normal", messages=[{"role": "user", "content": "hi"}])
    )
    polled = client.poll_async(job)
    assert polled is not None
    assert (polled.usage.cost_usd, polled.usage.list_cost_usd) == (0.0, 0.034)


def _still_going(job: int) -> sm.Unavailable:
    return sm.Unavailable(f"strata-models answered 504: job {job} is still running; poll GET /api/jobs/{job}")


def test_a_followed_call_survives_a_restart_by_waiting_and_sending_it_again(monkeypatch: pytest.MonkeyPatch):
    """Run 526 (2026-12-12): a call longer than the service's own wait is followed by polling its job; strata-models was restarted, the first
    refused poll failed the review. Now the poll waits for the service as a call does, finds the job gone (a restart ends a running job as
    failed) and sends the call again, once, paying for it only the once it ran."""
    chats: list[int] = []

    def chat(*_a: object, **_k: object) -> dict[str, object]:
        chats.append(1)
        if len(chats) == 1:
            raise _still_going(7)
        return {
            "model": "m",
            "choices": [{"message": {"role": "assistant", "content": "second"}, "finish_reason": "stop"}],
        }

    polls: list[object] = [
        None,  # still going
        sm.Unavailable("strata-models is not reachable at http://x: <urlopen error [Errno 111] Connection refused>"),
        sm.Unavailable("strata-models is not reachable at http://x: <urlopen error [Errno 111] Connection refused>"),
        sm.JobFailed("the service restarted while this ran"),
    ]

    def poll(job_id: int, **_k: object) -> dict[str, object] | None:
        item = polls.pop(0)
        if isinstance(item, Exception):
            raise item
        return item  # type: ignore[return-value]

    monkeypatch.setattr(sm, "chat", chat)
    monkeypatch.setattr(sm, "poll", poll)
    waits: list[float] = []
    client = llm.StrataModelsClient(sleep=waits.append)
    assert client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}])).text == "second"
    assert len(chats) == 2  # sent once, then again after the restart
    assert (
        waits.count(2.0) == 1
    )  # a refused poll waited the first step of the restart allowance (two polls were refused)


def test_a_followed_call_lost_to_restart_after_restart_stops_after_the_resubmits(monkeypatch: pytest.MonkeyPatch):
    sent: list[int] = []

    def chat(*_a: object, **_k: object) -> None:
        sent.append(1)
        raise _still_going(len(sent))

    def poll(job_id: int, **_k: object) -> None:
        raise sm.JobFailed("the service restarted while this ran")

    monkeypatch.setattr(sm, "chat", chat)
    monkeypatch.setattr(sm, "poll", poll)
    client = llm.StrataModelsClient(sleep=lambda _s: None)
    with pytest.raises(llm.LlmInfrastructureError, match=r"restarted under the call \(3 times"):
        client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}]))
    assert len(sent) == llm.StrataModelsClient.RESUBMITS + 1


def test_a_followed_call_whose_service_does_not_come_back_fails_as_infrastructure(monkeypatch: pytest.MonkeyPatch):
    def chat(*_a: object, **_k: object) -> None:
        raise _still_going(7)

    def poll(job_id: int, **_k: object) -> None:
        raise sm.Unavailable(
            "strata-models is not reachable at http://x: <urlopen error [Errno 111] Connection refused>"
        )

    monkeypatch.setattr(sm, "chat", chat)
    monkeypatch.setattr(sm, "poll", poll)
    waits: list[float] = []
    client = llm.StrataModelsClient(sleep=waits.append)
    with pytest.raises(llm.LlmInfrastructureError, match="not reachable"):
        client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}]))
    assert sum(waits) == llm.StrataModelsClient.JOB_POLL_S + sum(
        llm.StrataModelsClient.RETRY_WAITS_S
    )  # a poll interval, then the whole allowance


def test_a_followed_call_that_failed_for_another_reason_is_not_sent_again(monkeypatch: pytest.MonkeyPatch):
    sent: list[int] = []

    def chat(*_a: object, **_k: object) -> None:
        sent.append(1)
        raise _still_going(7)

    def poll(job_id: int, **_k: object) -> None:
        raise sm.JobFailed("the provider refused the request")

    monkeypatch.setattr(sm, "chat", chat)
    monkeypatch.setattr(sm, "poll", poll)
    client = llm.StrataModelsClient(sleep=lambda _s: None)
    with pytest.raises(llm.LlmError, match="refused"):
        client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}]))
    assert sent == [1]


def test_a_followed_call_is_not_sent_again_when_another_attempt_would_not_fit_in_the_lease(
    monkeypatch: pytest.MonkeyPatch,
):
    clock = [0.0]
    monkeypatch.setattr(llm.time, "monotonic", lambda: clock[0])
    sent: list[int] = []

    def chat(*_a: object, **_k: object) -> None:
        sent.append(1)
        clock[0] += 2000.0  # a long call, followed for a long time
        raise _still_going(7)

    def poll(job_id: int, **_k: object) -> None:
        raise sm.JobFailed("the service restarted while this ran")

    monkeypatch.setattr(sm, "chat", chat)
    monkeypatch.setattr(sm, "poll", poll)
    client = llm.StrataModelsClient(timeout=1800.0, sleep=lambda _s: None)  # a review's call timeout
    with pytest.raises(llm.LlmInfrastructureError, match="restarted under the call"):
        client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}]))
    assert sent == [
        1
    ]  # 2000 s in, a second whole attempt would run past the lease: the poller carries the review on instead


def test_only_a_restart_makes_a_followed_job_lost(monkeypatch: pytest.MonkeyPatch):
    sent: list[int] = []

    def chat(*_a: object, **_k: object) -> None:
        sent.append(1)
        raise _still_going(7)

    def poll(job_id: int, **_k: object) -> None:
        raise sm.JobFailed("no such job 7")  # lost some other way: it may have been billed

    monkeypatch.setattr(sm, "chat", chat)
    monkeypatch.setattr(sm, "poll", poll)
    client = llm.StrataModelsClient(sleep=lambda _s: None)
    with pytest.raises(llm.LlmError, match="no such job"):
        client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}]))
    assert sent == [1]


def test_a_group_answer_names_the_model_that_served_it_over_the_real_http_path(http_server: ScriptedServer):
    http_server.route(
        "POST",
        "/v1/chat/completions",
        {
            "model": "muse-ember-1.1",
            "strata": {"model": "muse-ember-1.1-api", "group": "free", "tried": []},
            "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 1},
        },
    )
    client = llm.StrataModelsClient(http_server.url)
    resp = client.complete(llm.LlmRequest(model="free", messages=[{"role": "user", "content": "hi"}]))
    assert resp.served_by == "muse-ember-1.1-api"
    assert llm.preferring("free", resp.served_by) == "free:muse-ember-1.1-api"
    assert llm.preferring("free", "") == "free"


def test_a_run_can_ask_a_group_for_another_model_than_the_ones_named():
    assert llm.preferring("small", "", ["a"]) == "small:-a"
    assert llm.preferring("small", "", ["a", "b"]) == "small:-a,b"
    assert llm.preferring("small", "c", ["a"]) == "small:c"  # answered: the run stays on that model
    assert llm.preferring("glm>free", "", ["a"]) == "glm>free:-a"
    assert llm.split_fallback("glm>free:-a") == ("glm", "free:-a")
    assert llm.preferring("glm", "", ["a"]) == "glm"  # a named model has no group to choose from


def test_an_answer_to_a_named_model_has_nothing_to_prefer():
    from strata_python.clients import models as sm

    for raw in (
        {"text": "ok", "strata": {"model": "claude-haiku-5-5-api", "group": None, "tried": []}},  # a model, not a group
        {"text": "ok"},  # an older service
    ):
        assert llm._from_chat_answer(sm.ChatAnswer.from_json(raw), raw).served_by == ""  # pyright: ignore[reportPrivateUsage]


def _answer() -> dict[str, object]:
    return {
        "id": "x",
        "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        "usage": {},
    }


def _timeouts(monkeypatch: pytest.MonkeyPatch, outcomes: list[BaseException | dict[str, object]]) -> list[int]:
    """strata-python's own `_call` with `urlopen` scripted: each call takes the next outcome, an exception to raise or an answer."""
    import io
    from contextlib import contextmanager

    calls: list[int] = []

    @contextmanager
    def fake_urlopen(*_a: object, **_k: object):
        calls.append(1)
        out = outcomes.pop(0)
        if isinstance(out, BaseException):
            raise out
        yield io.BytesIO(json.dumps(out).encode())

    monkeypatch.setattr(sm.urllib.request, "urlopen", fake_urlopen)
    return calls


def _chat(waits: list[float]) -> str:
    client = llm.StrataModelsClient(sleep=waits.append)
    return client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}])).text


def test_the_kind_of_timeout_is_read_from_what_strata_python_replaced(monkeypatch: pytest.MonkeyPatch):
    import urllib.error

    _timeouts(
        monkeypatch, [urllib.error.URLError(TimeoutError("timed out")), TimeoutError("timed out"), OSError("boom")]
    )
    kinds: list[str | None] = []
    for _ in range(3):
        with pytest.raises(sm.Unavailable) as e:
            sm.chat([{"role": "user", "content": "x"}], app="t", timeout=1.0, base_url="http://x")
        kinds.append(llm.StrataModelsClient.timeout_kind(e.value))
    assert kinds == ["connect", "response", None]
    assert (
        llm.StrataModelsClient.timeout_kind(sm.Unavailable("strata-models is not reachable at http://x: timed out"))
        is None
    )


def test_a_response_timeout_is_asked_again_once_and_then_fails(monkeypatch: pytest.MonkeyPatch):
    waits: list[float] = []
    calls = _timeouts(monkeypatch, [TimeoutError("timed out"), _answer()])
    assert _chat(waits) == "ok"
    assert len(calls) == 2
    assert waits == [llm.StrataModelsClient.RETRY_WAITS_S[0]]
    calls = _timeouts(monkeypatch, [TimeoutError("timed out"), TimeoutError("timed out"), _answer()])
    with pytest.raises(llm.LlmInfrastructureError, match="timed out"):
        _chat([])
    assert len(calls) == 2


def test_a_connect_timeout_follows_the_standard_policy_even_when_it_took_long(monkeypatch: pytest.MonkeyPatch):
    import urllib.error

    clock = [0.0]
    monkeypatch.setattr(llm.time, "monotonic", lambda: clock[0])
    outcomes: list[BaseException | dict[str, object]] = [urllib.error.URLError(TimeoutError("timed out"))] * 3 + [
        _answer()
    ]
    calls = _timeouts(monkeypatch, outcomes)
    waits: list[float] = []

    def sleep(w: float) -> None:
        waits.append(w)
        clock[0] += 100.0  # each attempt "took" 100 s: slow, yet a connect timeout is retried all the same

    client = llm.StrataModelsClient(sleep=sleep)
    assert client.complete(llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}])).text == "ok"
    assert len(calls) == 4
    assert waits == list(llm.StrataModelsClient.RETRY_WAITS_S[:3])


def test_a_named_model_that_refuses_for_quota_is_asked_again_as_its_fallback(monkeypatch: pytest.MonkeyPatch):
    from strata_python.clients import models as sm

    asked: list[str] = []
    refusal = "opencode 5h has 10% left (the reserve is 10%), resets 22:00: the call is not made; use another model"

    def chat(_messages: object, **kw: Any) -> dict[str, Any]:
        asked.append(kw["model"])
        if kw["model"] == "glm":
            raise sm.JobFailed(refusal)
        return {
            "model": "m",
            "strata": {"model": "iceman", "group": "free", "tried": []},
            "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        }

    monkeypatch.setattr(sm, "chat", chat)
    client = llm.StrataModelsClient(sleep=lambda _s: None)
    request = llm.LlmRequest(model=llm.with_fallback("glm", "free"), messages=[{"role": "user", "content": "x"}])
    resp = client.complete(request)
    assert asked == ["glm", "free"]
    assert resp.served_by == "iceman"
    # later turns stay with the model that answered; before any answer the pair is sent as it is
    assert llm.preferring(request.model, resp.served_by) == "free:iceman"
    assert llm.preferring(request.model, "") == "glm>free"


def test_another_failure_of_a_named_model_is_not_moved_to_its_fallback(monkeypatch: pytest.MonkeyPatch):
    from strata_python.clients import models as sm

    asked: list[str] = []

    def chat(_messages: object, **kw: Any) -> dict[str, Any]:
        asked.append(kw["model"])
        raise sm.JobFailed("HTTP 400: bad request")

    monkeypatch.setattr(sm, "chat", chat)
    client = llm.StrataModelsClient(sleep=lambda _s: None)
    with pytest.raises(llm.LlmError, match="bad request"):
        client.complete(llm.LlmRequest(model="glm>free", messages=[{"role": "user", "content": "x"}]))
    assert asked == ["glm"]


def test_a_named_model_that_is_out_of_service_is_asked_again_as_its_fallback(monkeypatch: pytest.MonkeyPatch):
    from strata_python.clients import models as sm

    asked: list[str] = []

    def chat(_messages: object, **kw: Any) -> dict[str, Any]:
        asked.append(kw["model"])
        if kw["model"] == "glm":
            raise sm.JobFailed("HTTP 500: upstream broke")
        return {"model": "m", "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}]}

    monkeypatch.setattr(sm, "chat", chat)
    client = llm.StrataModelsClient(sleep=lambda _s: None)
    assert client.complete(llm.LlmRequest(model="glm>free", messages=[{"role": "user", "content": "x"}])).text == "ok"
    assert asked == ["glm", "free"]


def test_a_broken_provider_stream_is_asked_again_twice(monkeypatch: pytest.MonkeyPatch):
    broke = "the Claude API stalled with nothing usable: the stream broke: [Errno 104] Connection reset by peer"
    calls: list[int] = []

    def cut(*_a: object, **_k: object) -> dict[str, object]:
        calls.append(1)
        if len(calls) < 3:
            raise sm.JobFailed(broke)
        return {
            "model": "m",
            "choices": [{"message": {"role": "assistant", "content": "back"}, "finish_reason": "stop"}],
        }

    monkeypatch.setattr(sm, "chat", cut)
    client = llm.StrataModelsClient(sleep=lambda _s: None)
    request = llm.LlmRequest(model="m", messages=[{"role": "user", "content": "x"}])
    assert client.complete(request).text == "back"
    assert len(calls) == 3

    calls.clear()

    def always(*_a: object, **_k: object) -> None:
        calls.append(1)
        raise sm.JobFailed(broke)

    monkeypatch.setattr(sm, "chat", always)
    with pytest.raises(llm.LlmError):
        client.complete(request)
    assert len(calls) == 3

    # A stream that breaks after a very long attempt is not sent again.
    calls.clear()
    clock = [0.0]
    monkeypatch.setattr(llm.time, "monotonic", lambda: clock[0])

    def late(*_a: object, **_k: object) -> None:
        clock[0] += 700.0
        calls.append(1)
        raise sm.JobFailed(broke)

    monkeypatch.setattr(sm, "chat", late)
    with pytest.raises(llm.LlmError):
        client.complete(request)
    assert len(calls) == 1


def test_a_chat_answer_carries_the_models_own_time(http_server: ScriptedServer) -> None:
    answer = {"model": "m", "choices": [{"message": {"content": "ok"}}], "usage": {}}
    http_server.route("POST", "/v1/chat/completions", {**answer, "strata": {"run_s": 1.5}}, once=True)
    http_server.route("POST", "/v1/chat/completions", answer)
    client = llm.StrataModelsClient(http_server.url)
    request = llm.LlmRequest(model="m", messages=[{"role": "user", "content": "hi"}])
    assert client.complete(request).model_seconds == 1.5
    assert client.complete(request).model_seconds is None
    http_server.route("GET", "/api/jobs/7", {"status": "done", "result": {"text": "ok", "run_s": 2}})
    polled = client.poll_async(7)
    assert polled is not None
    assert polled.model_seconds == 2.0
