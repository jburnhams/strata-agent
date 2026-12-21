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
    stalled: str = ""  # the repeated complaint that allowed a blocked stop; never a passing reason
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
    sess = Session(kind=kind, brief=dict(brief), models=dict(models), reader_fns=dict(reader_fns or {}))
    if kind.starter is not None:
        sess.set_artifact(kind.starter(brief), {"name": kind.starter_name}, produced_by="starter")
        sess.record_if_passed()
    return sess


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
    tctx = ToolContext(session=session, run_id=run.id, artifact_root=root)
    tools = build_tool_group(sess, tctx)
    events = list(session.scalars(select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.seq.asc())))
    results: dict[str, dict[str, Any]] = {}
    for ev in events:
        if ev.kind == "tool_result":
            payload = cast(dict[str, Any], json.loads(ev.payload_json))
            results[str(payload.get("id"))] = payload
    recorded_groups = c.get("tool_groups")
    if recorded_groups is not None and list(recorded_groups) != sess.selected_groups:
        raise RuntimeError(
            f"The authoring tool configuration changed for run {run.id}: {recorded_groups!r} != {sess.selected_groups!r}."
        )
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
            or (
                name not in REPLAYED_TOOLS
                and name not in kind.replayed_tools
                and name not in sess.replay_tools
                and name not in sess.recorded_tools
                and name not in readers
            )
        ):
            continue
        if name in sess.recorded_tools:
            result = sess.recorded_tools[name](tctx, cast(dict[str, Any], call.get("arguments") or {}), res)
            if result.is_error:
                raise RuntimeError(f"Could not rebuild the {kind.name} run from the recorded {name}: {result.text}")

            continue
        if name in readers:
            m = re.match(r'\{"passed": (true|false), "done": (true|false)', str(res.get("text") or ""))
            ok, done = (m.group(1) == "true", m.group(2) == "true") if m else (False, False)
            detail = _recorded_detail(str(res.get("text") or ""))
            sess.calls[name] = sess.calls.get(name, 0) + int(detail.get("reader_call_count") or 1)
            # What the ledger kept of the verdict (its summary, which is clipped for a long one), not the whole verdict.
            sess.readings[name] = Reading(sess.current_hash(), ok, detail)
            sess.observe_complaint(name, str(detail.get("finding") or ""))
            cand = sess.current_candidate()
            if cand is not None:
                cand.readings[name] = sess.readings[name]
            if kind.mode == "keep_revert":
                sess.apply_judgement(kept=ok, done=done)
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


FINALIZING_STATUS = "finalizing"


def _complete_saved(
    s: DbSession,
    sess: Session,
    run: AgentRun,
    saved: AuthoringRun,
    root: Path | None,
) -> AuthoringRun:
    """Finish domain effects before terminal bookkeeping, leaving a durable resume marker on any failure.

    Artifact and gate helpers have their own commits. A terminal row here would make a worker declare this finished; the
    nonterminal marker first means every crash in a kind's finalizer can still be resumed. Domain callbacks must be
    idempotent against their originating run.
    """
    if saved.status != run.status:
        if sess.kind.record_result is not None and run.status in engine.TERMINAL_STATUSES:
            if saved.status != FINALIZING_STATUS:
                saved.status = FINALIZING_STATUS
                s.commit()
            sess.kind.record_result(s, sess, run, root)
        saved.status = run.status
        s.commit()
    return saved


def finalize_run(s: DbSession, run: AgentRun, *, root: Path | None = None) -> AuthoringRun | None:
    """Keep the candidates and the draft result of a finished authoring run that no one saved (a worker resumed it after
    a restart, so `run_authoring` never saw it end). Does nothing for another workload or a run already kept."""
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    if spec.context.get("workload") != WORKLOAD or run.status not in engine.TERMINAL_STATUSES:
        return None
    previous = s.scalars(select(AuthoringRun).where(AuthoringRun.run_id == run.id)).first()
    importlib.import_module("strataagent.authoring.kinds")
    kind = KINDS[str(spec.context["kind"])]
    if previous is not None:
        if previous.status in engine.TERMINAL_STATUSES or kind.record_result is None:
            return None
        # Reconstruct the domain state and retry its finalizer after any failure. Only a successful finalizer moves
        # the saved status to terminal; a later worker does not repeat already-recorded domain work.
        sess = rebuild_session(run, spec, s, root=root)
        return _complete_saved(s, sess, run, previous, root)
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
    saved, _ids = candidates.save_run(
        s,
        sess,
        run_id=run.id,
        status=FINALIZING_STATUS if kind.record_result is not None else run.status,
        models=sess.models,
    )
    return _complete_saved(s, sess, run, saved, root)


def tools_for_run(run: AgentRun, *, root: Path | None = None, llm_client: llm.LlmClient | None = None) -> ToolGroup:
    """Worker hook: the tool group for an authoring run, with its artifact rebuilt from the ledger."""
    importlib.import_module("strataagent.authoring.kinds")  # registers every kind

    s = object_session(run)
    if s is None:
        raise RuntimeError("An authoring run must be attached to a session to rebuild its tools.")
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    return build_tool_group(
        rebuild_session(run, spec, s, client=llm_client, root=root),
        ToolContext(session=s, run_id=run.id, artifact_root=root),
    )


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


def start_authoring(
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
    artifact_session: Session | None = None,
    initial_user_message: str | None = None,
    initial_image_refs: list[str] | None = None,
    pipeline_run_id: int | None = None,
    stage_name: str | None = None,
    inject_promoted_learnings: bool = False,
    allow_parked: bool = False,
    budgets: engine.RunBudgets | None = None,
    template_name: str | None = None,
    experiment: str | None = None,
    context: dict[str, Any] | None = None,
) -> tuple[Session, AgentRun]:
    """Create a queued authoring run without making a model request.

    The returned session is useful to a synchronous caller. An asynchronous caller
    keeps only `run.id` and reconstructs the exact candidate chain on resume.
    """
    if priority != "high" and not allow_parked:
        raise ValueError("Only a high-priority authoring run is synchronous unless allow_parked=True.")
    check_models(kind, models)
    client = llm_client if llm_client is not None else llm.StrataModelsClient(base_url=settings.models_url())
    sess = artifact_session or new_session(kind, brief, models, reader_fns)
    if sess.kind is not kind:
        raise ValueError("artifact_session belongs to another kind.")
    sess.client = client
    sess.code_mode = code_mode or draw_code_mode()
    sess.report_problem = secrets.randbelow(100) < settings.authoring_report_problem_share()
    refs = store_sources(s, kind, brief, sess, root)
    build_tool_group(sess, ToolContext(session=s, run_id=0, artifact_root=root))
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
    images = initial_image_refs if initial_image_refs is not None else [ref_sha] if ref_sha else []
    run_spec = engine.RunSpec(
        template_name=template_name or f"authoring.{kind.name}",
        system_prompt=kind.system_prompt,
        model=models["author"],
        priority=priority,
        initial_user_message=initial_user_message or user,
        initial_image_refs=images,
        inject_promoted_learnings=inject_promoted_learnings,
        max_tokens=16_000,
        budgets=budgets or engine.RunBudgets(max_turns=max_turns, max_cost_usd=max_cost_usd, max_tokens_in=2_000_000),
        criteria=kind.criteria_of(brief),
        context={
            "workload": WORKLOAD,
            "kind": kind.name,
            "brief": dict(brief),
            "models": dict(models),
            "code_mode": sess.code_mode,
            "report_problem": sess.report_problem,
            "tool_groups": list(sess.selected_groups),
            "sources": [{"name": n, "sha256": sha} for n, _, sha, _ in refs],
            **(context or {}),
            **({"experiment": experiment} if experiment is not None else {}),
        },
    )
    run = engine.create_run(s, run_spec, pipeline_run_id=pipeline_run_id, stage_name=stage_name)
    return sess, run


def step_authoring(
    s: DbSession,
    run_id: int,
    *,
    llm_client: llm.LlmClient | None = None,
    root: Path | None = None,
    save_progress: bool = False,
) -> AgentRun:
    """Run exactly one engine turn, rebuilding a queued/resumed authoring session.

    The ordinary worker is the recovery path: it calls the same terminal
    finalization if another dispatcher stops between turns.
    """
    run = s.get_one(AgentRun, run_id)
    if run.status in engine.TERMINAL_STATUSES:
        finalize_run(s, run, root=root)
        return run
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    sess = rebuild_session(run, spec, s, llm_client or llm.StrataModelsClient(base_url=settings.models_url()), root)
    row = engine.step_run(
        s,
        run.id,
        tools=build_tool_group(sess, ToolContext(session=s, run_id=0, artifact_root=root)),
        llm_client=llm_client or sess.client,
        artifact_root=root,
    )
    if row.status in engine.TERMINAL_STATUSES:
        finalize_run(s, row, root=root)
    return row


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
    artifact_session: Session | None = None,
    initial_user_message: str | None = None,
    initial_image_refs: list[str] | None = None,
    pipeline_run_id: int | None = None,
    stage_name: str | None = None,
    inject_promoted_learnings: bool = False,
    allow_parked: bool = False,
    budgets: engine.RunBudgets | None = None,
    template_name: str | None = None,
    experiment: str | None = None,
) -> tuple[AuthoringResult, Any | None]:
    """Execute the ordinary path using the same queue and replay operations as an adapter."""
    sess, run = start_authoring(
        s,
        kind,
        brief,
        models=models,
        priority=priority,
        max_turns=max_turns,
        max_cost_usd=max_cost_usd,
        llm_client=llm_client,
        reader_fns=reader_fns,
        root=root,
        code_mode=code_mode,
        artifact_session=artifact_session,
        initial_user_message=initial_user_message,
        initial_image_refs=initial_image_refs,
        pipeline_run_id=pipeline_run_id,
        stage_name=stage_name,
        inject_promoted_learnings=inject_promoted_learnings,
        allow_parked=allow_parked,
        budgets=budgets,
        template_name=template_name,
        experiment=experiment,
    )
    client = cast(llm.LlmClient, sess.client)
    tools = build_tool_group(sess, ToolContext(session=s, run_id=0, artifact_root=root))
    row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    while row.status in ("queued", "running"):
        row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    summary = store.get_run(s, row.id)
    notes: list[str] = []
    sha: str | None = None
    if summary.status not in engine.TERMINAL_STATUSES:
        notes.append("The run is not finished; its candidate chain will be rebuilt and completed by a worker.")
    elif sess.passed is None:
        notes.append(f"No version of the {kind.name} passed the gate, so there is no passing result.")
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
    stalled = sess.stalled_finding() if summary.status == "blocked" else ""
    if stalled:
        notes.append(f"Blocked on a repeated complaint: {stalled}")
    saved, _ids = candidates.save_run(
        s,
        sess,
        run_id=row.id,
        status=FINALIZING_STATUS
        if kind.record_result is not None and summary.status in engine.TERMINAL_STATUSES
        else summary.status,
        models=models,
    )
    _complete_saved(s, sess, row, saved, root)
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
            stalled=stalled,
            notes=notes,
        ),
        sess.passed,
    )


def resume_authoring(
    session: DbSession,
    run_id: int,
    *,
    llm_client: llm.LlmClient | None = None,
    reader_fns: dict[str, ReaderFn] | None = None,
    root: Path | None = None,
) -> AgentRun:
    """Advance one turn through the shared step operation, as the worker did before."""
    del reader_fns  # Sources and readers rebuild from the recorded draw context.
    return step_authoring(session, run_id, llm_client=llm_client, root=root)
