"""Queueing an authoring run for the worker: what `POST /api/authoring` takes and `strata-agent submit` sends
(docs/authoring.md)."""

import importlib
from typing import Any, Literal

from pydantic import Field
from strata_python.contracts import ApiModel
from strata_python.db.web import DbSession

from strataagent import llm, store
from strataagent.authoring import runner
from strataagent.authoring.kind import KINDS
from strataagent.engine import RunSummary
from strataagent.roundreview.triage import resolve_flashtap_url

# Only kinds whose brief names no file on this machine may come over HTTP.
Submittable = Literal["round_template", "round_spec", "asset_model"]


class SubmitIn(ApiModel):
    """An authoring run to queue. The Flashtap server is the service's own: a caller only says whether to submit a draft."""

    kind: Submittable
    brief: dict[str, Any]
    models: dict[str, str] = Field(default_factory=dict)
    version: str | None = None
    draft: bool = True
    max_turns: int = Field(default=24, ge=1, le=200)
    max_cost_usd: float = Field(default=1.0, ge=0)
    max_minutes: float | None = Field(default=None, gt=0)
    priority: llm.Priority = "normal"
    experiment: str | None = Field(default=None, max_length=200)


def submit(s: DbSession, body: SubmitIn) -> RunSummary:
    importlib.import_module("strataagent.authoring.kinds")  # registers every kind
    kind = KINDS[body.kind]
    # `_` keys are the engine's own, and the Flashtap endpoint is never the caller's to choose.
    brief = {k: v for k, v in body.brief.items() if not k.startswith("_") and k != "flashtap_url"}
    # An empty string means "submit nothing", whatever the environment configures.
    if body.kind != "asset_model":  # its result is a program, not a draft for Flashtap
        brief["_flashtap_url"] = resolve_flashtap_url(enforce_configured=True) if body.draft else ""
    if body.version:
        brief["base_version"] = body.version
    run, _session = runner.queue_authoring(
        s,
        kind,
        brief,
        models={**kind.default_models(), **body.models},
        max_turns=body.max_turns,
        max_cost_usd=body.max_cost_usd,
        max_seconds=body.max_minutes * 60 if body.max_minutes else None,
        experiment=body.experiment,
        priority=body.priority,
    )
    return store.get_run(s, run.id)
