"""LLM seam to `strata-models` and prompt-cache collapse detection.

Two transport modes share one OpenAI-style chat payload:
- `priority="high"`: synchronous `POST /v1/chat/completions` on `strata-models` (immediate answer).
- `priority="normal" | "low"`: asynchronous `POST /api/jobs` (role `chat`) + `GET /api/jobs/{id}`, so
  `strata-models`' existing `Batcher` sweeps waves of pending turns into Claude Message Batches at half price."""

import base64
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Literal, Protocol, cast

from pydantic import Field
from strata_python.contracts import ApiModel

Priority = Literal["high", "normal", "low"]


def _empty_dict() -> dict[str, Any]:
    return {}


def _empty_dict_list() -> list[dict[str, Any]]:
    return []


def _empty_tool_calls() -> list["LlmToolCall"]:
    return []


class LlmError(RuntimeError):
    """A model call failed at the provider or strata-models boundary."""


class ContextOverflowError(LlmError):
    """The provider refused the request because its input exceeded the context window."""


class LlmToolCall(ApiModel):
    """One tool invocation emitted by the model."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=_empty_dict)


class LlmUsage(ApiModel):
    """Token and cost accounting returned by `strata-models`."""

    tokens_in: int = 0
    tokens_out: int = 0
    cache_read: int = 0
    cache_write: int = 0
    cost_usd: float = 0.0


class LlmRequest(ApiModel):
    """Provider-neutral multi-turn chat request sent to `strata-models`."""

    model: str
    priority: Priority = "high"
    system: str = ""
    messages: list[dict[str, Any]] = Field(default_factory=_empty_dict_list)
    tools: list[dict[str, Any]] = Field(default_factory=_empty_dict_list)
    tool_choice: str | dict[str, Any] | None = None
    max_tokens: int | None = None
    run_id: int | None = None
    app: str = "strata-agent"


class LlmResponse(ApiModel):
    """Normalised model response from either sync `/v1/chat/completions` or an async `strata-models` job."""

    text: str = ""
    tool_calls: list[LlmToolCall] = Field(default_factory=_empty_tool_calls)
    stop_reason: str = "end_turn"
    resolved_model: str = ""
    usage: LlmUsage = Field(default_factory=LlmUsage)
    batch_id: str | None = None


class LlmClient(Protocol):
    """Boundary between the Keel turn engine and `strata-models` (real HTTP or a test double)."""

    def complete(self, req: LlmRequest) -> LlmResponse: ...

    def submit_async(self, req: LlmRequest) -> int: ...

    def poll_async(self, job_id: int) -> LlmResponse | None: ...


@dataclass
class CacheCollapse:
    """Recorded when a provider's reported cache-read drops unexpectedly below the established prefix."""

    established_tokens: int
    cache_read_tokens: int
    missed_tokens: int
    reason: str = "unexpected"


class CacheTracker:
    """Tracks the established prompt-cache prefix across turns (proposal 2 in prompts/agent-design)."""

    def __init__(self, *, min_drop_ratio: float = 0.05, min_missed_tokens: int = 2000) -> None:
        self.min_drop_ratio = min_drop_ratio
        self.min_missed_tokens = min_missed_tokens
        self.established_tokens = 0

    def observe(self, usage: LlmUsage) -> CacheCollapse | None:
        """Update the high-water cached prefix and return a `CacheCollapse` if cache reads dropped sharply."""
        collapse: CacheCollapse | None = None
        if self.established_tokens > 0 and usage.cache_read < self.established_tokens:
            missed = self.established_tokens - usage.cache_read
            ratio = missed / self.established_tokens
            if missed >= self.min_missed_tokens and ratio > self.min_drop_ratio:
                collapse = CacheCollapse(
                    established_tokens=self.established_tokens,
                    cache_read_tokens=usage.cache_read,
                    missed_tokens=missed,
                )
        confirmed = usage.cache_read + usage.cache_write
        if confirmed > self.established_tokens:
            self.established_tokens = confirmed
        return collapse


def encode_image_block(media_type: str, data: bytes) -> dict[str, Any]:
    """Build an OpenAI-compatible `image_url` content block from raw bytes."""
    b64 = base64.b64encode(data).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{b64}"}}


def _openai_payload(req: LlmRequest) -> dict[str, Any]:
    msgs: list[dict[str, Any]] = []
    if req.system:
        msgs.append({"role": "system", "content": req.system})
    msgs.extend(req.messages)
    body: dict[str, Any] = {"model": req.model, "messages": msgs}
    if req.tools:
        body["tools"] = req.tools
    if req.tool_choice is not None:
        body["tool_choice"] = req.tool_choice
    if req.max_tokens is not None:
        body["max_tokens"] = req.max_tokens
    return body


def _parse_openai_response(data: dict[str, Any]) -> LlmResponse:
    """Parse either an OpenAI `/v1/chat/completions` body or a `strata-models` chat job result."""
    raw_choices = data.get("choices")
    if isinstance(raw_choices, list) and raw_choices:
        choice = cast(dict[str, Any], raw_choices[0])
        msg = cast(dict[str, Any], choice.get("message") or {})
        text = str(msg.get("content") or "")
        raw_calls = cast(list[dict[str, Any]], msg.get("tool_calls") or [])
        calls: list[LlmToolCall] = []
        for idx, tc in enumerate(raw_calls):
            fn = cast(dict[str, Any], tc.get("function") or {})
            raw_args: Any = fn.get("arguments", "{}")
            args: dict[str, Any] = (
                json.loads(raw_args) if isinstance(raw_args, str) else dict(cast(dict[str, Any], raw_args))
            )
            calls.append(
                LlmToolCall(id=str(tc.get("id") or f"call_{idx}"), name=str(fn.get("name") or ""), arguments=args)
            )
        raw_usage = cast(dict[str, Any], data.get("usage") or {})
        prompt_details = cast(dict[str, Any], raw_usage.get("prompt_tokens_details") or {})
        usage = LlmUsage(
            tokens_in=int(raw_usage.get("prompt_tokens", raw_usage.get("tokens_in", 0)) or 0),
            tokens_out=int(raw_usage.get("completion_tokens", raw_usage.get("tokens_out", 0)) or 0),
            cache_read=int(raw_usage.get("cache_read_input_tokens", prompt_details.get("cached_tokens", 0)) or 0),
            cache_write=int(raw_usage.get("cache_creation_input_tokens", 0) or 0),
            cost_usd=float(raw_usage.get("cost_usd", 0.0) or 0.0),
        )
        return LlmResponse(
            text=text,
            tool_calls=calls,
            stop_reason=str(choice.get("finish_reason") or "stop"),
            resolved_model=str(data.get("model") or ""),
            usage=usage,
            batch_id=data.get("batch"),
        )
    # Direct normalised result shape (e.g. from strata-models chat job result).
    return LlmResponse.model_validate(data)


def _is_overflow(status: int, detail: str) -> bool:
    low = detail.lower()
    return status == 400 and ("context" in low or "too long" in low or "maximum context length" in low)


class StrataModelsClient:
    """Stdlib HTTP client talking to a local `strata-models` service."""

    def __init__(self, base_url: str = "http://127.0.0.1:8366", *, timeout: float = 300.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request_json(
        self, method: str, path: str, body: dict[str, Any] | None = None, headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        hdrs = {"Content-Type": "application/json", **(headers or {})}
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, method=method, headers=hdrs)  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")
            if _is_overflow(e.code, detail):
                raise ContextOverflowError(detail) from e
            raise LlmError(f"strata-models HTTP {e.code}: {detail}") from e
        except urllib.error.URLError as e:
            raise LlmError(f"strata-models unreachable at {self.base_url}: {e.reason}") from e

    def complete(self, req: LlmRequest) -> LlmResponse:
        headers = {"X-Strata-Priority": req.priority, "X-Strata-App": req.app}
        if req.run_id is not None:
            headers["X-Strata-Run-Id"] = str(req.run_id)
        data = self._request_json("POST", "/v1/chat/completions", _openai_payload(req), headers=headers)
        return _parse_openai_response(data)

    def submit_async(self, req: LlmRequest) -> int:
        # strata-models queues normal/low (batchable) work via POST /api/jobs/bulk, which routes Claude jobs through Batcher.
        payload: dict[str, Any] = {
            "role": "chat",
            "priority": req.priority,
            "app": req.app,
            "items": [_openai_payload(req)],
        }
        if req.model:
            payload["model"] = req.model
        data = self._request_json("POST", "/api/jobs/bulk", payload)
        ids = cast(list[int], data["ids"])
        return int(ids[0])

    def poll_async(self, job_id: int) -> LlmResponse | None:
        data = self._request_json("GET", f"/api/jobs/{job_id}")
        status = str(data.get("status") or "")
        if status in ("queued", "running"):
            return None
        if status == "done":
            result = data.get("result")
            if not isinstance(result, dict):
                raise LlmError(f"strata-models job {job_id} finished without a dict result")
            return _parse_openai_response(cast(dict[str, Any], result))
        err = str(data.get("error") or f"job {job_id} ended with status {status}")
        if _is_overflow(400, err):
            raise ContextOverflowError(err)
        raise LlmError(err)
