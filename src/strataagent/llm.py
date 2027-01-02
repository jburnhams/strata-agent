"""LLM seam to `strata-models` and prompt-cache collapse detection.

Delegates HTTP transport, OpenAI chat payloads, and batch job submission/polling to `strata_python.clients.models`:
- `priority="high"`: synchronous `POST /v1/chat/completions` (`clients.models.chat`).
- `priority="normal" | "low"`: asynchronous `POST /api/jobs/bulk` on role `chat` (`clients.models.chat_submit`) +
  non-blocking `GET /api/jobs/{id}?wait=0` (`clients.models.poll`)."""

import http.client
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypeVar, cast

from pydantic import Field
from strata_python.clients import models as sm
from strata_python.clients.models import encode_image_block as encode_image_block
from strata_python.contracts import ApiModel

from strataagent import thinking

Priority = Literal["urgent", "high", "normal", "low"]
# Someone is waiting on these: the turn is answered at once rather than parked on a batch job.
ANSWERED_NOW: tuple[Priority, ...] = ("urgent", "high")

logger = logging.getLogger(__name__)


def _queue(priority: Priority) -> Literal["high", "normal", "low"]:
    """The priority strata-models knows it by: it has no `urgent`, which differs from `high` only in which run is claimed first here."""
    return "high" if priority == "urgent" else priority


def _empty_dict() -> dict[str, Any]:
    return {}


def _empty_dict_list() -> list[dict[str, Any]]:
    return []


def _empty_tool_calls() -> list["LlmToolCall"]:
    return []


class LlmError(RuntimeError):
    """A model call failed at the provider or strata-models boundary."""

    retries: int = 0  # how many times the client asked again before it gave up (`LlmClient.complete` sets it)


class LlmInfrastructureError(LlmError):
    """The synchronous model service was unavailable before a tool turn could be returned."""


class ContextOverflowError(LlmError):
    """The provider refused the request because its input exceeded the context window."""


class LlmToolCall(ApiModel):
    """One tool invocation emitted by the model."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=_empty_dict)
    # Gemini 3 returns an opaque signature with each call and answers 400 to the next turn unless the replayed call carries it back.
    thought_signature: str | None = None


class LlmUsage(ApiModel):
    """Token and cost accounting returned by `strata-models`."""

    tokens_in: int = 0
    tokens_out: int = 0
    cache_read: int = 0
    cache_write: int = 0
    tokens_reasoning: int = 0  # the part of `tokens_out` spent thinking, where the service says
    model_steps: int = 0  # model requests behind these counts, where an agent takes several in one turn
    cost_usd: float = 0.0  # what was charged: 0 while a model is free
    # What the call costs at the list price (strata-models `usage.list_cost_usd`); None from a service that does not say, which counts as cost_usd.
    list_cost_usd: float | None = None
    unpriced_steps: int = 0  # model requests in these counts that nothing gave a list price
    # What a plan's use is worth in money actually paid: list price over `planvalue.multiplier`. None where not served on a plan, or not known.
    effective_cost_usd: float | None = None

    @property
    def listed_usd(self) -> float:
        """The list-price cost, or what was charged when the service gave none."""
        return self.cost_usd if self.list_cost_usd is None else self.list_cost_usd


def _empty_strs() -> list[str]:
    return []


class LlmRequest(ApiModel):
    """Provider-neutral multi-turn chat request sent to `strata-models`."""

    model: str
    priority: Priority = "high"
    system: str = ""
    messages: list[dict[str, Any]] = Field(default_factory=_empty_dict_list)
    tools: list[dict[str, Any]] = Field(default_factory=_empty_dict_list)
    tool_choice: str | dict[str, Any] | None = None
    max_tokens: int | None = None
    # How hard the model thinks (low, medium, high); None leaves it to the model's own setting in strata-models.
    reasoning_effort: str | None = None
    run_id: int | None = None
    app: str = "strata-agent"
    # Names a submitted (batch priority) call, so that asking again finds the same strata-models job (`engine._submit_key`).
    # Not part of what the model is asked.
    submit_key: str | None = Field(default=None, exclude=True)
    # Names of the tools that may be called side by side. Only an ACP agent needs telling (`acp.py`); strata-models is not sent it.
    parallel_tools: list[str] = Field(default_factory=_empty_strs)
    # The efforts an ACP group may set the member it picks to; with them the group also weighs its members by what earlier reviews found
    # (`armodds.py`). Empty keeps `reasoning_effort` and the plain draw. Not sent to strata-models.
    effort_choices: list[str] = Field(default_factory=_empty_strs)
    # Told before a client sleeps for want of a free place ("busy") or of plan allowance ("allowance"), with the seconds it
    # means to sleep. The engine renews the run's lease there, or raises out of the call to put the run back in the queue.
    on_wait: Callable[[Literal["busy", "allowance"], float], None] | None = Field(
        default=None, exclude=True, repr=False
    )


class LlmResponse(ApiModel):
    """Normalised model response from either sync `/v1/chat/completions` or an async `strata-models` job."""

    text: str = ""
    tool_calls: list[LlmToolCall] = Field(default_factory=_empty_tool_calls)
    stop_reason: str = "end_turn"
    resolved_model: str = ""
    # The strata-models registry key that served the call (`strata.model` of a chat answer): what a later call of the same run prefers.
    served_by: str = ""
    # The vendor a routing provider (OpenRouter) sent the call to: each keeps its own prompt cache.
    vendor: str = ""
    usage: LlmUsage = Field(default_factory=LlmUsage)
    batch_id: str | None = None
    # The thinking behind this answer, as strata-models gives it: opaque, for the next request to send back as it is (`thinking.py`).
    reasoning_state: dict[str, Any] | None = None
    reasoning_effort: str | None = None  # the effort an agent was set to, when the client chose it
    retries: int = 0  # waits and resends the client made before this answer (a restart, an overloaded provider, a lost job, a fallback)
    # Seconds the model took, with no queueing, model loading or tool running; None where nothing says (a batch, an older service).
    model_seconds: float | None = None


FALLBACK_SEP = ">"
# A refusal that is the model's own quota, not a fault of the call: strata-models never moves a named model to another, so it says so.
_QUOTA_REFUSAL = re.compile(r"the reserve is|the call is not made|use another model", re.IGNORECASE)


_REFUSED_REQUEST = re.compile(r"HTTP 4(?!29)\d\d\b")


def with_fallback(model: str, fallback: str) -> str:
    """`glm-5.3-opencode-go-api>free`: a model that is asked for by name, and the group (or model) asked instead when it refuses for quota or
    is out of service. Without it a named model is never moved, so a review waits for the quota reset."""
    return f"{model}{FALLBACK_SEP}{fallback}" if fallback else model


def split_fallback(model: str) -> tuple[str, str]:
    primary, _, fallback = model.partition(FALLBACK_SEP)
    return primary.strip(), fallback.strip()


def is_group(name: str) -> bool:
    """A strata-models group name (`small`, `small-fast`, `medium`, `large`, `free...`): it falls back inside the service, where a named model needs `>free`."""
    return name in ("small", "small-fast", "medium", "large") or name.startswith("free")


def preferring(model: str, served_by: str, avoid: Sequence[str] = ()) -> str:
    """`model` as a request that prefers the model which answered before: `free:muse-ember-1.1-api` for a group (the service tries that
    model first while the group still has it, and falls back to the rest of the group when it does not). `served_by` is only ever set by an
    answer to a group request (`strata.group` in the answer), so a named model is sent as it is. A conversation stays on one model where it
    can: the provider's prompt cache is kept, and a model is not handed another model's tool calls.

    `avoid` is the models a run would rather not start on (another run's, whose work it repeats): `small:-a,b` asks the service for the group
    with those last. It is a preference, so a group with nothing else still answers with one of them, and once a model has answered the run
    stays with it as above. A named model has no group to choose from and is sent as it is."""
    _primary, fallback = split_fallback(model)
    if avoid and not served_by and is_group(fallback or model):
        return f"{model}:-{','.join(avoid)}"  # with a fallback the suffix lands on the fallback group: `glm>free:-a`
    if fallback:
        # `served_by` is only set once the fallback group answered: the run stays with the model that did.
        return f"{fallback}:{served_by}" if served_by else model
    return f"{model}:{served_by}" if served_by else model


class LlmClient(Protocol):
    """Boundary between the Keel turn engine and `strata-models` (real HTTP or a test double)."""

    def complete(self, req: LlmRequest) -> LlmResponse: ...

    def submit_async(self, req: LlmRequest) -> int: ...

    def poll_async(self, job_id: int) -> LlmResponse | None: ...


@dataclass
class CacheCollapse:
    """A response that read back less of the prompt cache than was established (agent-design `triggers-and-runs.md` §10)."""

    established_tokens: int
    cache_read_tokens: int
    missed_tokens: int
    reason: str  # unexpected, unknown, ttl_expired or compacted


# Only these two are events: the others say why a cold read is no surprise.
REPORTED_COLLAPSES = frozenset({"unexpected", "unknown"})


class CacheTracker:
    """The established prompt-cache prefix of one model within one conversation. A provider that reports no cache counts at all
    establishes nothing, so has nothing to collapse from (the design's `unreported`)."""

    def __init__(self, *, min_drop_ratio: float = 0.05, min_missed_tokens: int = 2000) -> None:
        self.min_drop_ratio = min_drop_ratio
        self.min_missed_tokens = min_missed_tokens
        self.established_tokens = 0
        self.quiet = False  # reported, and no healthy read-back since: a prefix that moves every request reports once
        self.at = 0.0  # when the previous request of this model was counted

    def observe(
        self, usage: LlmUsage, *, now: float = 0.0, retention: float | None = None, compacted: bool = False
    ) -> CacheCollapse | None:
        """The collapse `usage` shows, if any. `retention` is the provider's window in seconds, None when it publishes none."""
        confirmed = usage.cache_read + usage.cache_write
        missed = self.established_tokens - usage.cache_read
        since, self.at = now - self.at, now
        if not (
            self.established_tokens > 0
            and missed >= self.min_missed_tokens
            and missed / self.established_tokens > self.min_drop_ratio
        ):
            if usage.cache_read > 0:
                self.quiet = False
            self.established_tokens = max(self.established_tokens, confirmed)
            return None
        if compacted:
            reason = "compacted"
        elif retention is None:
            reason = "unknown"
        else:
            reason = "ttl_expired" if since > retention else "unexpected"
        collapse = CacheCollapse(
            established_tokens=self.established_tokens,
            cache_read_tokens=usage.cache_read,
            missed_tokens=missed,
            reason=reason,
        )
        self.established_tokens = confirmed
        if reason not in REPORTED_COLLAPSES or self.quiet:
            return None
        self.quiet = True
        return collapse


def _is_overflow(detail: str) -> bool:
    low = detail.lower()
    return "context" in low or "too long" in low or "maximum context length" in low


# A job that failed because the provider (or strata-models) answered 429 or a 5xx, after the client's own waits for an overloaded provider: an
# outage, not a result of the call. The engine records it as `infra_failure`, so a retry policy, a tolerated stage and the review poller treat it as
# one (carried on and asked again) and not as a reviewer that gave up. A 4xx other than 429 (a bad request) stays a plain `LlmError`.
_PROVIDER_TROUBLE = re.compile(r"(?:HTTP|API|answered) (?:429|5\d\d)\b")


class LlmJobLost(LlmInfrastructureError):
    """A submitted job went with a strata-models restart: nothing was billed, so the turn is to be submitted again."""


class LlmUnreachable(LlmInfrastructureError):
    """strata-models could not be asked about a submitted job. The job is not known to be lost."""


def _failure(e: sm.JobFailed) -> LlmError:
    """The error a failed job becomes: a context overflow, an outage of the provider, or any other failure of the call."""
    detail = str(e)
    if _is_overflow(detail):
        return ContextOverflowError(detail)
    return LlmInfrastructureError(detail) if _PROVIDER_TROUBLE.search(detail) else LlmError(detail)


def _list_cost(raw: object) -> float | None:
    """`usage.list_cost_usd` of a chat answer (strata_python's ChatAnswer does not carry it), or None."""
    if not isinstance(raw, dict):
        return None
    usage: Any = cast(dict[str, Any], raw).get("usage")
    value = cast(dict[str, Any], usage).get("list_cost_usd") if isinstance(usage, dict) else None
    return float(value) if isinstance(value, (int, float)) else None


def _served_by(raw: object) -> str:
    """`strata.model` of a chat answer to a request for a group (`strata.group` names it): the registry model that really served it. Empty
    for a request that named a model, which there is nothing to prefer for."""
    meta: Any = cast(dict[str, Any], raw).get("strata") if isinstance(raw, dict) else None
    if not isinstance(meta, dict) or not cast(dict[str, Any], meta).get("group"):
        return ""
    value = cast(dict[str, Any], meta).get("model")
    return value if isinstance(value, str) else ""


def _run_s(raw: object) -> float | None:
    """The model's own time: `strata.run_s` of a chat answer, or `run_s` of a followed job's result."""
    got = cast(dict[str, Any], raw) if isinstance(raw, dict) else {}
    meta = got.get("strata")
    value = cast(dict[str, Any], meta).get("run_s") if isinstance(meta, dict) else got.get("run_s")
    return float(value) if isinstance(value, int | float) else None


def _vendor(raw: object) -> str:
    """`strata.served_by` of a chat answer, or `served_by` of a job's result: who a routing provider sent the call to."""
    at: Any = cast(dict[str, Any], raw) if isinstance(raw, dict) else {}
    value = (at.get("strata") or at).get("served_by")
    return value if isinstance(value, str) else ""


def _reasoning_state(raw: object) -> dict[str, Any] | None:
    """The thinking in an answer (strata_python's ChatAnswer does not carry it): on the message of a chat answer, beside the text in a job's result
    (a batch, or a call that was followed)."""
    at: Any = cast(dict[str, Any], raw) if isinstance(raw, dict) else {}
    if at.get("choices"):
        at = at["choices"][0].get("message") or {}
    state = at.get(thinking.FIELD)
    return cast(dict[str, Any], state) if isinstance(state, dict) else None


def _from_chat_answer(ans: sm.ChatAnswer, raw: object = None) -> LlmResponse:
    return LlmResponse(
        text=ans.text,
        tool_calls=[
            LlmToolCall(id=tc.id, name=tc.name, arguments=tc.arguments, thought_signature=tc.thought_signature)
            for tc in ans.tool_calls
        ],
        stop_reason=ans.stop_reason,
        resolved_model=ans.model or "",
        served_by=_served_by(raw),
        vendor=_vendor(raw),
        usage=LlmUsage(
            tokens_in=ans.usage.tokens_in,
            tokens_out=ans.usage.tokens_out,
            cache_read=ans.usage.cache_read,
            cache_write=ans.usage.cache_write,
            cost_usd=ans.usage.cost_usd,
            list_cost_usd=_list_cost(raw),
        ),
        batch_id=ans.batch_id,
        reasoning_state=_reasoning_state(raw),
        model_seconds=None if ans.batch_id else _run_s(raw),
    )


_T = TypeVar("_T")
# strata-models stops waiting on a slow call before the call stops: it answers with the job to ask about.
_RESTARTED = re.compile(
    r"restarted while this ran", re.IGNORECASE
)  # only the restart: a job lost any other way may have been billed


class _JobLost(Exception):
    """The job being followed went with a strata-models restart: the caller sends the call again."""


_STILL_GOING = re.compile(r"job (\d+) is still (?:queued|running)")


class StrataModelsClient:
    """Thin adapter from `LlmClient` onto `strata_python.clients.models`."""

    # Waits between attempts when strata-models cannot be reached or a provider is overloaded.
    # About 8 minutes in all: a strata-models restart loads its models and can take several minutes (a 3.5 minute allowance lost a review on
    # 2026-12-09). With the longest model call (1800 s) and up to eight failed attempts (30 s each) it stays inside the engine's lease (LEASE_SECONDS).
    RETRY_WAITS_S: tuple[float, ...] = (2.0, 5.0, 15.0, 30.0, 60.0, 90.0, 120.0, 180.0)
    # An attempt that failed slower than this was a timeout, not a restart: asking again could pay for the call twice
    # (unless the connection was cut by a restart: see `dropped` below).
    RETRY_ONLY_UNDER_S = 30.0
    BROKEN_STREAMS = 2
    BROKEN_STREAM_UNDER_S = 600.0
    # What a sequence of retries may use of the engine's lease (3600 s), leaving a margin for the checkpoint around it.
    LEASE_BUDGET_S = 3300.0
    # The longest a call that outlasted the service's own wait is followed before the run gives up on it.
    JOB_WAIT_S = 900.0
    JOB_POLL_S = 5.0

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8366",
        *,
        timeout: float = 300.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.sleep = sleep
        self._tally = threading.local()  # per calling thread: parallel reviews share one client

    def _retried(self) -> None:
        self._tally.retries = getattr(self._tally, "retries", 0) + 1

    @staticmethod
    def timeout_kind(e: BaseException) -> Literal["connect", "response"] | None:
        """Which timeout a strata-models `Unavailable` was, read from the exception it replaced (strata-python raises it `from
        None`, which keeps the original as `__context__`): a **connect** timeout is a `URLError` whose reason is a timeout, so the
        request never reached the service; a **response** timeout is a bare `TimeoutError` while waiting for the answer, so the
        service may have it. None for anything else, including a bare message that only says "timed out"."""
        cause = e.__context__
        if isinstance(cause, urllib.error.URLError) and isinstance(cause.reason, TimeoutError):
            return "connect"
        if isinstance(cause, TimeoutError):
            return "response"
        return None

    def _while_unreachable(self, call: Callable[[], _T], *, retry_failed: bool = True) -> _T:
        first = time.monotonic()
        response_retried = False
        broken = 0
        for n, wait in enumerate(self.RETRY_WAITS_S):
            started = time.monotonic()
            try:
                return call()
            except (sm.Unavailable, sm.JobFailed) as e:
                kind = self.timeout_kind(e)
                if kind == "response":
                    # The service took the call and did not answer in time: ask again once (it may be paid for twice, which a
                    # wait that long suggests is already lost), then fail as infrastructure.
                    if response_retried:
                        raise
                    response_retried = True
                    self._retried()
                    self.sleep(self.RETRY_WAITS_S[0])
                    continue
                # Waiting helps a service that is restarting and a provider that says it is overloaded (a 503 is not
                # billed). Any other error answer would only be repeated.
                gone = isinstance(e, sm.Unavailable) and "not reachable" in str(e)
                # The provider's 503 arrives inside a failed job; the service's own as an error answer.
                # OpenCode's API words it "OpenCode API 503: ... Inference admission is unavailable" (a burst of these failed reviews on 2026-12-16).
                # A followed job that has failed stays failed: asking about it again returns the same answer (`retry_failed=False`).
                busy = any(w in str(e) for w in ("HTTP 503", "answered 503", "API 503")) and (
                    retry_failed or not isinstance(e, sm.JobFailed)
                )
                # A call lost to a restart ("Remote end closed connection", "reset") ran for a long time before it was cut, and says nothing about
                # a timeout: the service that held it is gone, so asking again after it is back cannot pay for the call twice.
                dropped = gone and any(
                    w in str(e).lower() for w in ("closed connection", "connection reset", "broken pipe")
                )
                # A cut call is asked again only while the whole sequence stays inside the engine's lease: this attempt, the waits still to
                # come and one more call as long as the longest allowed would otherwise run past it (LEASE_SECONDS, 3600 s).
                in_lease = time.monotonic() - first + sum(self.RETRY_WAITS_S[n:]) + self.timeout < self.LEASE_BUDGET_S
                slow = time.monotonic() - started > self.RETRY_ONLY_UNDER_S
                # A connect timeout never reached the service, so nothing can be paid twice however long it took: it follows the
                # standard policy like any other unreachable service.
                unsent = kind == "connect"
                # A provider's stream cut with nothing usable in it (a connection reset) says nothing about the request: ask again, but
                # only `BROKEN_STREAMS` times and only when the attempt failed within `BROKEN_STREAM_UNDER_S`, since what had been sent
                # may have been billed. The words are strata-models' own (`runtimes/claude.py`: "stalled with nothing usable: the stream
                # broke: ..."); the resets that failed two reviews came about two minutes in, so the slow-call limit below is too short.
                reset = "stalled with nothing usable: the stream broke" in str(e) and (
                    retry_failed or not isinstance(e, sm.JobFailed)
                )
                reset = reset and time.monotonic() - started <= self.BROKEN_STREAM_UNDER_S
                broken += reset
                if reset and broken <= self.BROKEN_STREAMS and in_lease:
                    self._retried()
                    self.sleep(wait)
                    continue
                if not (gone or busy) or (slow and not ((dropped or unsent) and in_lease)):
                    raise
                self._retried()
                self.sleep(wait)
        return call()

    # A call followed to its end (below) that strata-models loses to a restart is sent again, at most this many times: the restart killed
    # the job (it ends "the service restarted while this ran"), so nothing is paid twice by asking again.
    RESUBMITS = 2

    def list_cost(self, model: str, steps: list[LlmUsage]) -> float | None:
        """What `steps` (one per model request) would cost at `model`'s list price, from strata-models, which holds the price tables.
        None when it has no price or cannot say: the figure is for comparison and no budget reads it, so a turn never fails for it."""
        requests = [
            {
                "tokens_in": max(0, u.tokens_in - u.cache_read - u.cache_write),
                "tokens_out": u.tokens_out,
                "cache_read": u.cache_read,
                "cache_write": u.cache_write,
            }
            for u in steps
        ]
        post = urllib.request.Request(  # noqa: S310 - the configured strata-models address
            f"{self.base_url}/api/list-cost",
            data=json.dumps({"model": model, "requests": requests}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(post, timeout=10) as response:  # noqa: S310
                cost = json.load(response)["list_cost_usd"]
            return None if cost is None else float(cost)
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as e:
            logger.warning("no list cost for %s: %s", model, e)
            return None

    def complete(self, req: LlmRequest) -> LlmResponse:
        """One answer, with `retries` counting what it took to get it (also set on the error when the call fails)."""
        self._tally.retries = 0
        try:
            resp = self._complete(req)
        except LlmError as e:
            e.retries = self._tally.retries
            raise
        resp.retries = self._tally.retries
        return resp

    def _complete(self, req: LlmRequest) -> LlmResponse:
        primary, fallback = split_fallback(req.model)
        if not fallback:
            return self._complete_resubmitting(req)
        first = time.monotonic()
        try:
            return self._complete_resubmitting(req.model_copy(update={"model": primary}))
        except LlmInfrastructureError as e:
            if _REFUSED_REQUEST.search(str(e)):
                raise  # the request itself was refused (HTTP 4xx other than 429): another model would not be asked the same
        except LlmError as e:
            if not _QUOTA_REFUSAL.search(str(e)):
                raise
        # The two attempts share the engine's lease: a fallback that could not finish inside it would be run again by another worker.
        if time.monotonic() - first + self.timeout + sum(self.RETRY_WAITS_S) >= self.LEASE_BUDGET_S:
            raise LlmInfrastructureError(f"{primary} failed and there is no time left in the lease to ask {fallback}")
        self._retried()
        return self._complete_resubmitting(req.model_copy(update={"model": fallback}))

    def _complete_resubmitting(self, req: LlmRequest) -> LlmResponse:
        first = time.monotonic()
        for attempt in range(self.RESUBMITS + 1):
            try:
                return self._complete_once(req)
            except _JobLost:
                self._retried()
                # strata-models came back, but the call it was running did not: ask again, if another whole attempt (a call as long as the
                # longest allowed and the restart allowance) still fits in the engine's lease; else fail as infrastructure and let the
                # poller carry the review on from its last turn.
                spent = time.monotonic() - first
                if attempt == self.RESUBMITS or spent + self.timeout + sum(self.RETRY_WAITS_S) >= self.LEASE_BUDGET_S:
                    raise LlmInfrastructureError(
                        f"strata-models restarted under the call ({attempt + 1} time{'s' if attempt else ''}, {int(spent)} s in)"
                    ) from None
        raise LlmInfrastructureError("unreachable")  # pragma: no cover

    def _complete_once(self, req: LlmRequest) -> LlmResponse:
        try:
            raw = self._while_unreachable(
                lambda: sm.chat(
                    req.messages,
                    app=req.app,
                    model=req.model or None,
                    system=req.system or None,
                    tools=req.tools or None,
                    tool_choice=req.tool_choice,
                    max_tokens=req.max_tokens,
                    reasoning_effort="low" if req.reasoning_effort == "none" else req.reasoning_effort,
                    priority=_queue(req.priority),
                    run_id=req.run_id,
                    timeout=self.timeout,
                    base_url=self.base_url,
                )
            )
        except sm.JobFailed as e:
            raise _failure(e) from e
        except sm.Unavailable as e:
            still = _STILL_GOING.search(str(e))
            if still is None:
                raise LlmInfrastructureError(str(e)) from e
            return self._follow(int(still.group(1)))
        return _from_chat_answer(sm.ChatAnswer.from_json(raw), raw)

    def _follow(self, job_id: int) -> LlmResponse:
        """The answer of a call that is still going: asked about until it ends, not sent (and paid for) again while it is. Only a restart
        that kills the job ends that: `_poll_followed` says so with `_JobLost` and `complete` decides whether to send it again."""
        deadline = time.monotonic() + self.JOB_WAIT_S
        # The count bounds a test whose sleep does not move the clock; the clock bounds slow polls.
        for _ in range(int(self.JOB_WAIT_S / self.JOB_POLL_S)):
            left = deadline - time.monotonic()
            if left <= 0:
                break
            self.sleep(min(self.JOB_POLL_S, left))
            answer = self._poll_followed(job_id, timeout=max(1.0, min(self.timeout, deadline - time.monotonic())))
            if answer is not None:
                return answer
        raise LlmInfrastructureError(f"strata-models job {job_id} did not finish in {int(self.JOB_WAIT_S)} s")

    def _poll_followed(self, job_id: int, *, timeout: float) -> LlmResponse | None:
        """One look at a followed job. A strata-models that cannot be reached is waited for as for a call (run 526, 2026-12-12: it was
        followed for five minutes, strata-models restarted, and the first refused poll failed the whole review). Back again, the job is gone:
        a restart ends a running job as failed ("the service restarted while this ran"), which is `_JobLost`, so the call is sent again."""
        try:
            raw = self._while_unreachable(
                lambda: sm.poll(job_id, base_url=self.base_url, timeout=timeout), retry_failed=False
            )
        except sm.JobFailed as e:
            if _RESTARTED.search(str(e)):
                raise _JobLost(str(e)) from e
            raise _failure(e) from e
        except sm.Unavailable as e:
            raise LlmInfrastructureError(str(e)) from e
        return None if raw is None else _from_chat_answer(sm.ChatAnswer.from_json(raw), raw)

    def submit_async(self, req: LlmRequest) -> int:
        # A batch call has no fallback (it is not a call that waits for an answer): the named model alone is asked.
        model = split_fallback(req.model)[0]
        try:
            return sm.chat_submit(
                req.messages,
                app=req.app,
                model=model or None,
                system=req.system or None,
                tools=req.tools or None,
                tool_choice=req.tool_choice,
                max_tokens=req.max_tokens,
                reasoning_effort="low" if req.reasoning_effort == "none" else req.reasoning_effort,
                priority=_queue(req.priority),
                key=req.submit_key,
                base_url=self.base_url,
            )
        except sm.Unavailable as e:
            # Same classification as the synchronous path, so a retry policy that covers infrastructure applies to batch priority too.
            raise LlmInfrastructureError(str(e)) from e
        except sm.JobFailed as e:
            raise _failure(e) from e

    def poll_async(self, job_id: int, *, timeout: float | None = None) -> LlmResponse | None:
        try:
            raw = sm.poll(job_id, base_url=self.base_url, timeout=timeout or self.timeout)
        except sm.JobFailed as e:
            if _RESTARTED.search(str(e)):
                raise LlmJobLost(str(e)) from e
            raise _failure(e) from e
        except sm.Unavailable as e:
            raise LlmUnreachable(str(e)) from e
        if raw is None:
            return None
        return _from_chat_answer(sm.ChatAnswer.from_json(raw), raw)
