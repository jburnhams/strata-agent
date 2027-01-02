"""Taking an authoring run in: what `POST /api/authoring` takes, and the one preparation that it, `strata-agent submit`
and `strata-agent author` all go through (docs/authoring.md)."""

import importlib
from pathlib import Path
from typing import Any, Literal

from pydantic import Field
from strata_python.contracts import ApiModel
from strata_python.db.web import DbSession

from strataagent import llm, store
from strataagent.authoring import inputs, runner
from strataagent.authoring.kind import KINDS, Kind
from strataagent.engine import RunSummary
from strataagent.roundreview.triage import resolve_flashtap_url


class SubmitIn(ApiModel):
    """An authoring run to queue. The Flashtap server is the service's own: a caller only says whether to submit a draft."""

    kind: str
    brief: dict[str, Any]
    models: dict[str, str] = Field(default_factory=dict)
    version: str | None = None
    draft: bool = True
    max_turns: int = Field(default=24, ge=1, le=200)
    max_cost_usd: float = Field(default=1.0, ge=0)
    max_minutes: float | None = Field(default=None, gt=0)
    priority: llm.Priority = "normal"
    experiment: str | None = Field(default=None, max_length=200)
    code_mode: Literal["off", "python"] | None = None


def kind_named(name: str) -> Kind:
    importlib.import_module("strataagent.authoring.kinds")  # registers every kind
    if name not in KINDS:
        raise ValueError(f"No such kind: {name} (one of {', '.join(sorted(KINDS))})")
    return KINDS[name]


def intake(
    s: DbSession, kind: Kind, brief: dict[str, Any], *, version: str | None = None, root: Path | None = None
) -> dict[str, Any]:
    """A caller's brief made ready for a run. `_` keys are the engine's own (a `_files` from a caller would read any
    file), the Flashtap endpoint is never the brief's to choose, and a file is an uploaded artifact."""
    out = {k: v for k, v in brief.items() if not k.startswith("_") and k != "flashtap_url"}
    inputs.require_references(s, kind, out)
    if version:
        out["base_version"] = version
    return out


def submit(s: DbSession, body: SubmitIn) -> RunSummary:
    kind = kind_named(body.kind)
    brief = intake(s, kind, body.brief, version=body.version)
    if kind.drafts:  # an empty string means "submit nothing", whatever the environment configures
        brief["_flashtap_url"] = resolve_flashtap_url(enforce_configured=True) if body.draft else ""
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
        code_mode=body.code_mode,
    )
    return store.get_run(s, run.id)
