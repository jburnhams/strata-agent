"""Run an authoring task of any kind to its end, rebuild one after a restart, and keep every candidate.

The rules a kind cannot opt out of (agent-design §4j): the models are passed in, never carried in the brief the models read
(one model may fill every role: the prompts differ); a reading belongs to one exact text; `Complete(done)` is refused
until the gate passes; the result is the last text that passed, stored as a draft; every candidate is kept; every state
change is replayable from the event ledger (a reader call is replayed from its recorded outcome, never asked again)."""

import importlib
import json
import re
import secrets
from pathlib import Path
from typing import Any, cast

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import object_session
from strata_python.contracts import ApiModel

from strataagent import artifacts, engine, llm, settings, store
from strataagent.authoring import candidates
from strataagent.authoring.kind import KINDS, Kind, ReaderFn
from strataagent.authoring.session import Reading, Session
from strataagent.authoring.tools import REPLAYED_TOOLS, build_tool_group
from strataagent.models import AgentRun, AuthoringRun, RunEvent
from strataagent.tools import ToolContext, ToolGroup

WORKLOAD = "authoring"


class AuthoringResult(ApiModel):
    """What an authoring run produced."""

    run: engine.RunSummary
    authoring_run_id: int
    kind: str
    approved: bool = False
    artifact_sha256: str | None = None
    passed_candidate_id: int | None = None
    candidates: int = 0
    calls: dict[str, int] = Field(default_factory=lambda: {})
    notes: list[str] = Field(default_factory=lambda: [])


def check_models(kind: Kind, models: dict[str, str]) -> None:
    """Every role the run needs has a model. They may be the same model: the roles have different prompts."""
    if not models.get("author"):
        raise ValueError("`models` must name the author.")
    for r in kind.readers:
        if r.model_key and not models.get(r.model_key):
            raise ValueError(f"`models` must name a model for {r.model_key} (the {r.name} reader).")


def new_session(
    kind: Kind, brief: dict[str, Any], models: dict[str, str], reader_fns: dict[str, ReaderFn] | None = None
) -> Session:
    return Session(kind=kind, brief=dict(brief), models=dict(models), reader_fns=dict(reader_fns or {}))


def rebuild_session(
    run: AgentRun, spec: engine.RunSpec, session: DbSession, client: Any = None, root: Path | None = None
) -> Session:
    """Rebuild a run's artifact from its ledger: changes replayed in order, each reading applied from its record."""
    c = spec.context
    kind = KINDS[str(c["kind"])]
    sess = new_session(kind, cast(dict[str, Any], c["brief"]), cast(dict[str, str], c["models"]))
    sess.client = client
    sess.code_mode = str(c.get("code_mode") or "off")
    sess.report_problem = bool(c.get("report_problem"))
    for src in cast(
        list[dict[str, str]], c.get("sources") or []
    ):  # the readers' sources, from the artifacts stored at the start
        _, data = artifacts.read_bytes(session, src["sha256"], root=root)
        sess.sources[src["name"]] = data.decode("utf-8")
    tools = build_tool_group(sess)
    events = list(session.scalars(select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.seq.asc())))
    results: dict[str, dict[str, Any]] = {}
    for ev in events:
        if ev.kind == "tool_result":
            payload = cast(dict[str, Any], json.loads(ev.payload_json))
            results[str(payload.get("id"))] = payload
    tctx = ToolContext(session=session, run_id=run.id)
    readers = {r.name for r in kind.readers}
    for ev in events:
        if ev.kind != "tool_call":
            continue
        call = cast(dict[str, Any], json.loads(ev.payload_json))
        name = str(call.get("name"))
        res = results.get(str(call.get("id")))
        if (
            res is None
            or res.get("is_error")
            or (name not in REPLAYED_TOOLS and name not in kind.replayed_tools and name not in readers)
        ):
            continue
        if name in readers:
            m = re.match(r'\{"passed": (true|false), "done": (true|false)', str(res.get("text") or ""))
            ok, done = (m.group(1) == "true", m.group(2) == "true") if m else (False, False)
            sess.calls[name] = sess.calls.get(name, 0) + 1
            # What the ledger kept of the verdict (its summary, which is clipped for a long one), not the whole verdict.
            sess.readings[name] = Reading(sess.current_hash(), ok, _recorded_detail(str(res.get("text") or "")))
            cand = sess.current_candidate()
            if cand is not None:
                cand.readings[name] = sess.readings[name]
            if kind.mode == "keep_revert":
                sess.apply_judgement(kept=ok, done=done and ok)
            sess.record_if_passed()
            continue
        replayed = tools.execute(tctx, name, cast(dict[str, Any], call.get("arguments") or {}), endings_only=False)
        if replayed.is_error:
            raise RuntimeError(f"Could not rebuild the {kind.name} run: {name} failed on replay: {replayed.text}")
    return sess


def _recorded_detail(text: str) -> dict[str, Any]:
    try:
        got = json.loads(text)
    except ValueError:
        return {}
    return cast(dict[str, Any], got) if isinstance(got, dict) else {}


def finalize_run(s: DbSession, run: AgentRun, *, root: Path | None = None) -> AuthoringRun | None:
    """Keep the candidates and the draft result of a finished authoring run that no one saved (a worker resumed it after
    a restart, so `run_authoring` never saw it end). Does nothing for another workload or a run already kept."""
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    if spec.context.get("workload") != WORKLOAD or run.status not in engine.TERMINAL_STATUSES:
        return None
    if s.scalars(select(AuthoringRun).where(AuthoringRun.run_id == run.id)).first() is not None:
        return None
    importlib.import_module("strataagent.authoring.kinds")
    sess = rebuild_session(run, spec, s, root=root)
    if sess.passed is not None:
        artifacts.store_text(
            s,
            json.dumps(sess.passed, ensure_ascii=False, indent=1),
            kind=sess.kind.name,
            media_type="application/json",
            produced_by_run_id=run.id,
            root=root,
        )
    saved, _ids = candidates.save_run(s, sess, run_id=run.id, status=run.status, models=sess.models)
    return saved


def tools_for_run(run: AgentRun, *, root: Path | None = None, llm_client: llm.LlmClient | None = None) -> ToolGroup:
    """Worker hook: the tool group for an authoring run, with its artifact rebuilt from the ledger."""
    importlib.import_module("strataagent.authoring.kinds")  # registers every kind

    s = object_session(run)
    if s is None:
        raise RuntimeError("An authoring run must be attached to a session to rebuild its tools.")
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    return build_tool_group(rebuild_session(run, spec, s, client=llm_client, root=root))


def store_sources(
    s: Any, kind: Kind, brief: dict[str, Any], sess: Session, root: Path | None
) -> list[tuple[str, str, str, int]]:
    """Store each of the kind's sources as an artifact (with where it came from) and hand the texts to the session's
    readers; returns (name, why, sha256, characters) for the author's first message."""
    out: list[tuple[str, str, str, int]] = []
    for src in kind.sources(brief):
        ref = artifacts.store_text(
            s,
            src.text,
            kind="authoring_source",
            media_type=src.media_type,
            meta={"name": src.name, **src.provenance},
            root=root,
        )
        sess.sources[src.name] = src.text
        out.append((src.name, src.why, ref.sha256, len(src.text)))
    return out


def sources_note(refs: list[tuple[str, str, str, int]]) -> str:
    if not refs:
        return ""
    lines = [
        f'- {n} ({chars} characters): {why} Read it with Read(ref="artifact://{sha}"); search it with Grep.'
        for n, why, sha, chars in refs
    ]
    return (
        "\nSources (supporting material you may check the work against; it is all of it that applies, and no more):\n"
        + "\n".join(lines)
    )


def draw_code_mode() -> str:
    """This run's code mode, drawn with equal chance from the setting's alternatives (`off|python`) and recorded in its
    context, so a rebuild offers the same tools and the runs with and without code can be compared over time."""
    return secrets.choice(settings.authoring_code_mode().split("|"))


def run_authoring(
    s: DbSession,
    kind: Kind,
    brief: dict[str, Any],
    *,
    models: dict[str, str],
    priority: llm.Priority = "high",
    max_turns: int = 24,
    max_cost_usd: float = 1.0,
    llm_client: llm.LlmClient | None = None,
    reader_fns: dict[str, ReaderFn] | None = None,
    root: Path | None = None,
    code_mode: str | None = None,
) -> tuple[AuthoringResult, Any | None]:
    """Run one authoring task to the end; return the result and the last artifact that passed (None if none did)."""
    if priority != "high":
        # Only a high-priority run is stepped synchronously; others park as waiting_llm and the loop below would stop
        # with the run still pending and its passing text held only in this process.
        raise ValueError("An authoring run is synchronous, so its priority must be 'high'.")
    check_models(kind, models)
    client = llm_client or llm.StrataModelsClient(base_url=settings.models_url())
    sess = new_session(kind, brief, models, reader_fns)
    sess.client = client
    sess.code_mode = code_mode or draw_code_mode()
    sess.report_problem = secrets.randbelow(100) < settings.authoring_report_problem_share()
    refs = store_sources(s, kind, brief, sess, root)
    tools = build_tool_group(sess)
    user = (
        f"Write this {kind.name} to the brief, then check it until it is done.\nBrief:\n"
        + json.dumps(kind.public(brief), ensure_ascii=False, indent=1)
        + sources_note(refs)
        + f"\nYou have {max_turns} turns."
    )
    shown = kind.reference(brief) if kind.reference is not None else None
    ref_sha = (
        artifacts.store_bytes(s, shown[0], kind="authoring_reference", media_type=shown[1], root=root).sha256
        if shown is not None
        else None
    )
    run_spec = engine.RunSpec(
        template_name=f"authoring.{kind.name}",
        system_prompt=kind.system_prompt,
        model=models["author"],
        priority=priority,
        initial_user_message=user,
        initial_image_refs=[ref_sha] if ref_sha else [],
        max_tokens=16_000,
        budgets=engine.RunBudgets(max_turns=max_turns, max_cost_usd=max_cost_usd, max_tokens_in=2_000_000),
        criteria=kind.criteria_of(brief),
        context={
            "workload": WORKLOAD,
            "kind": kind.name,
            "brief": dict(brief),
            "models": dict(models),
            "code_mode": sess.code_mode,
            "report_problem": sess.report_problem,
            "sources": [{"name": n, "sha256": sha} for n, _, sha, _ in refs],
        },
    )
    run = engine.create_run(s, run_spec)
    row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    while row.status in ("queued", "running"):
        row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    summary = store.get_run(s, row.id)
    notes: list[str] = []
    sha: str | None = None
    if sess.passed is None:
        notes.append(f"No version of the {kind.name} passed the gate, so there is no result.")
    else:
        ref = artifacts.store_text(
            s,
            json.dumps(sess.passed, ensure_ascii=False, indent=1),
            kind=kind.name,
            media_type="application/json",
            produced_by_run_id=row.id,
            root=root,
        )
        sha = ref.sha256
    if summary.status == "budget_exhausted":
        notes.append("The run stopped on its budget; the result is the last version that passed the gate, if any.")
    saved, _ids = candidates.save_run(s, sess, run_id=row.id, status=summary.status, models=models)
    return (
        AuthoringResult(
            run=summary,
            authoring_run_id=saved.id,
            kind=kind.name,
            approved=sess.passed is not None,
            artifact_sha256=sha,
            passed_candidate_id=saved.passed_candidate_id,
            candidates=len(sess.candidates),
            calls=dict(sess.calls),
            notes=notes,
        ),
        sess.passed,
    )
