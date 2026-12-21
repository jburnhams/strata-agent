"""Exact locally available, zero-priced model proof before every Etch operation."""

import datetime
import decimal
import hashlib
import json
from collections.abc import Iterator
from typing import Any, cast

from pydantic import TypeAdapter
from strata_python.clients import models
from typing_extensions import override

from strataagent import llm, settings

from .contract import ModelProof

PRICE_LABELS = ("in", "out", "cache_read", "cache_write")
JsonMap = dict[str, Any]
EmptyMap: JsonMap = {}
_METADATA = TypeAdapter(JsonMap)


class BudgetProofError(llm.LlmError):
    def __init__(self, message: str, *, code: str = "model_not_cost_free") -> None:
        super().__init__(message)
        self.code = code


def _rows(root: JsonMap, key: str) -> Iterator[JsonMap]:
    values = root.get(key)
    if isinstance(values, list):
        for value in cast(list[object], values):
            if isinstance(value, dict):
                yield _METADATA.validate_python(value)


def _record(root: JsonMap, key: str, model: str) -> JsonMap:
    return next((value for value in _rows(root, key) if value.get("key") == model), EmptyMap)


class ZeroCostClient(llm.StrataModelsClient):
    """Prove exact served local zero-price models; reject unknown or paid routes."""

    def __init__(self, selected: dict[str, str], *, timeout: float = 10.0, url: str | None = None) -> None:
        super().__init__(timeout=timeout, base_url=url if url is not None else settings.models_url())
        if set(selected) != {"author", "judge"} or any(not value for value in selected.values()):
            raise ValueError("Exactly the explicit author and judge model IDs are required.")
        self.selected = selected
        self.last_proofs: dict[str, ModelProof] = {}
        self.baseline_cost_usd = 0.0

    def _metadata(self) -> list[JsonMap]:
        try:
            return [
                _METADATA.validate_python(models.request("GET", path, base_url=self.base_url, timeout=self.timeout))
                for path in ("/api/catalogue", "/api/registry", "/api/roles/chat/models")
            ]
        except (models.Unavailable, models.JobFailed) as error:
            raise BudgetProofError(
                "The live model routing/cost catalogue is unavailable.", code="catalogue_unavailable"
            ) from error
        except ValueError as error:
            raise BudgetProofError(
                "The live model routing/cost response was not an object.", code="catalogue_unavailable"
            ) from error

    def prove(self, model: str) -> None:
        if model not in self.selected.values() or "|" in model or model.startswith(("free:", "url:", "models:")):
            raise BudgetProofError(f"Model {model!r} was not explicitly selected.", code="model_selection_not_allowed")
        catalogue, registry, routes = self._metadata()
        prices = _record(catalogue, "models", model) or _record(catalogue, "prices", model)
        backends = _rows(registry, "models")
        backend = next((r for r in backends if r.get("model") == model), EmptyMap)
        route = next(
            (r for r in _rows(routes, "models") if r.get("key") == backend.get("key") or r.get("model") == model),
            EmptyMap,
        )
        if not backend or backend.get("key") != route.get("key"):
            route = _record(routes, "models", model)
        runtime = backend.get("installed_runtime") or backend.get("runtime")
        required = {
            "catalogue_offer": bool(prices),
            "registered_backend": bool(backend) and backend.get("kind") == "local",
            "local_only": backend.get("leaves") is False and backend.get("inputs_leave_machine") is False,
            "no_spend_allowance": backend.get("allowance") in (False, "", "none", None),
            "installed_runtime": isinstance(runtime, str) and bool(runtime),
            "callable_route": bool(route) and route.get("enabled", route.get("available")) is True,
            "vision": prices.get("vision") is True or backend.get("vision") is True or route.get("vision") is True,
            "zero_prices": all(type(prices.get(k)) in (int, float) and prices[k] == 0 for k in PRICE_LABELS),
        }
        if missing := sorted(key for key, value in required.items() if not value):
            raise BudgetProofError(
                f"{model!r} lacks required zero-cost evidence: {', '.join(missing)}; no job was submitted."
            )
        self.last_proofs[model] = ModelProof(
            model=model,
            backend=str(backend["key"]),
            runtime=str(runtime),
            prices={label: float(prices[label]) for label in PRICE_LABELS},
            catalogue_sha256=hashlib.sha256(
                json.dumps({"prices": prices, "backend": backend, "route": route}, sort_keys=True).encode()
            ).hexdigest(),
            checked_at=datetime.datetime.now(datetime.UTC).isoformat(),
        )

    def _response(self, model: str, response: llm.LlmResponse) -> llm.LlmResponse:
        """A gated request never accepts a fallback model or a paid response, even at net zero."""
        if model not in self.selected.values() or response.resolved_model not in ("", model):
            raise BudgetProofError(
                "The model service answered through a model other than the proved request.", code="model_identity_changed"
            )
        if response.usage.cost_usd != 0 or response.usage.listed_usd != 0:
            raise BudgetProofError(
                "The model response reported a nonzero charge; the service refused further calls.", code="uncertain_model_charge"
            )
        if not response.usage.tokens_in and not response.usage.tokens_out and response.text and not response.tool_calls:
            raise BudgetProofError("A nonempty model response had no usage record.", code="model_usage_missing")
        return response

    def before_execution(self, model: str) -> None:
        self.prove(llm.split_fallback(model)[0])
        for name in self.selected.values():
            self.prove(name)

    @override
    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.before_execution(req.model)
        return self._response(
            llm.split_fallback(req.model)[0], super().complete(req.model_copy(update={"model": llm.split_fallback(req.model)[0]}))
        )

    @override
    def submit_async(self, req: llm.LlmRequest) -> int:
        self.before_execution(req.model)
        return super().submit_async(req.model_copy(update={"model": llm.split_fallback(req.model)[0]}))

    @override
    def poll_async(self, job_id: int, *, timeout: float | None = None) -> llm.LlmResponse | None:
        self.before_execution(self.selected["author"])
        response = super().poll_async(job_id, timeout=timeout)
        return None if response is None else self._response(self.selected["author"], response)
