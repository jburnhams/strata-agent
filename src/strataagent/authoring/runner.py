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

from strataagent import artifacts, clients, engine, llm, settings, store
from strataagent.authoring import candidates, endings, inputs
from strataagent.authoring.diagnostics import listed_complaints
from strataagent.authoring.kind import KINDS, Kind, ReaderFn
from strataagent.authoring.session import Reading, Session
from strataagent.authoring.tools import REPLAYED_TOOLS, build_tool_group
from strataagent.models import AgentRun, AuthoringCandidate, AuthoringRun, RunEvent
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


def _results_by_call(events: list[RunEvent]) -> dict[int, dict[str, Any]]:
    """Each tool call's result, by the call's event sequence number. A provider may reuse a call id in a later turn, so a
    result belongs to the nearest call before it that has that id and no result yet."""
    waiting: dict[str, list[int]] = {}
    out: dict[int, dict[str, Any]] = {}
    for ev in events:
        if ev.kind not in ("tool_call", "tool_result"):
            continue
        payload = cast(dict[str, Any], json.loads(ev.payload_json))
        call_id = str(payload.get("id"))
        if ev.kind == "tool_call":
            waiting.setdefault(call_id, []).append(ev.seq)
        elif waiting.get(call_id):
            out[waiting[call_id].pop()] = payload
    return out


def _allow_for_readers(run: AgentRun, spec: engine.RunSpec, kind: Kind) -> None:
    """A run queued before its kind's readers were runs has no room for them in its ledger: give it that room, in its
    stored spec (the ledger reads it there), before its next reading is charged to the author's own limits."""
    if run.status in engine.TERMINAL_STATUSES or spec.budgets.reader_cost_usd:
        return
    budgets = with_reader_allowance(kind, spec.budgets)
    if budgets != spec.budgets:
        run.spec_json = spec.model_copy(update={"budgets": budgets}).model_dump_json()


def rebuild_session(
    run: AgentRun, spec: engine.RunSpec, session: DbSession, client: Any = None, root: Path | None = None
) -> Session:
    """Rebuild a run's artifact from its ledger: changes replayed in order, each reading applied from its record."""
    c = spec.context
    kind = KINDS[str(c["kind"])]
    brief = inputs.locate(session, kind, cast(dict[str, Any], c["brief"]), root)
    sess = new_session(kind, brief, cast(dict[str, str], c["models"]))
    sess.client = client
    sess.code_mode = str(c.get("code_mode") or "off")
    sess.report_problem = bool(c.get("report_problem"))
    for src in cast(
        list[dict[str, str]], c.get("sources") or []
    ):  # the readers' sources, from the artifacts stored at the start
        _, data = artifacts.read_bytes(session, src["sha256"], root=root)
        sess.sources[src["name"]] = data.decode("utf-8")
    _allow_for_readers(run, spec, kind)
    tctx = ToolContext(session=session, run_id=run.id, artifact_root=root)
    tools = build_tool_group(sess, tctx)
    events = list(session.scalars(select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.seq.asc())))
    results = _results_by_call(events)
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
        res = results.get(ev.seq)
        if (
            name in readers and res is not None
        ):  # a reader that could not run is counted, so a blocked ending rebuilds too
            broken = cast(dict[str, Any], res.get("record") or {}).get("broken")
            if broken:
                sess.broken[name] = int(broken)
            elif not res.get("is_error"):
                sess.broken.pop(name, None)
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
            record = cast(dict[str, Any], res.get("record") or {})  # runs started before it was kept have only the text
            if record.get("candidate") not in (None, sess.current_hash()):
                raise RuntimeError(
                    f"Could not rebuild the {kind.name} run: {name}'s stored verdict is of another text."
                )
            ok, done = bool(record.get("passed", ok)), bool(record.get("done", done))
            if record.get("verdict") is not None:
                detail = {**detail, "verdict": record["verdict"]}
            calls = record.get("reader_call_count") or detail.get("reader_call_count") or 1
            sess.calls[name] = sess.calls.get(name, 0) + int(calls)
            # What the ledger kept of the verdict (its summary, which is clipped for a long one), not the whole verdict.
            sess.readings[name] = Reading(sess.current_hash(), ok, detail)
            sess.observe_complaints(name, _recorded_complaints(sess, name, record, detail))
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


def _recorded_complaints(sess: Session, name: str, record: dict[str, Any], detail: dict[str, Any]) -> list[str] | None:
    if "complaints" in record:
        return cast(list[str] | None, record["complaints"])
    one = str(
        detail.get("finding") or ""
    )  # an older run: the reasons the author was shown, when the clipped text still holds them
    if one and sess.reader(name).complaints is not None:
        return listed_complaints(cast(list[str], detail.get("problems") or []))
    return [one] if one else []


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
    ended = endings.classify(s, run, sess.broken) if run.status in engine.TERMINAL_STATUSES else None
    if ended and saved.ending_reason is None:
        saved.ending_reason, saved.ending_reason_by = ended
        s.commit()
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
        if previous.status in engine.TERMINAL_STATUSES:
            return None
        sess = rebuild_session(run, spec, s, root=root)
        if (
            s.scalars(select(AuthoringCandidate.id).where(AuthoringCandidate.authoring_run_id == previous.id)).first()
            is None
        ):
            # Saved while the run was parked, before it had any candidate: fill that row in, so what points at it (an Etch
            # request) sees the finished run. A kind with no finalizer then only needs its status brought up to date.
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
                into=previous,
            )
            return _complete_saved(s, sess, run, saved, root)
        if kind.record_result is None:
            return None
        # Reconstruct the domain state and retry its finalizer after any failure. Only a successful finalizer moves
        # the saved status to terminal; a later worker does not repeat already-recorded domain work.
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


def with_reader_allowance(kind: Kind, budgets: engine.RunBudgets) -> engine.RunBudgets:
    """The run's budgets plus room in its tree's ledger for every reading its run readers may make, so the author's own
    limits are what they were and a reading is still charged to the run that asked for it."""
    readers = [(r.max_calls + 1, r.as_run) for r in kind.readers if r.as_run]  # +1: the confirming read
    return budgets.model_copy(
        update={
            "reader_cost_usd": sum(n * a.max_cost_usd for n, a in readers),
            "reader_tokens_in": sum(n * a.max_tokens_in for n, a in readers),
        }
    )


def _prepare_authoring(
    s: DbSession,
    kind: Kind,
    brief: dict[str, Any],
    *,
    models: dict[str, str],
    priority: llm.Priority = "high",
    max_turns: int = 24,
    max_cost_usd: float = 1.0,
    max_seconds: float | None = None,
    reader_fns: dict[str, ReaderFn] | None = None,
    root: Path | None = None,
    code_mode: str | None = None,
    artifact_session: Session | None = None,
    initial_user_message: str | None = None,
    initial_image_refs: list[str] | None = None,
    pipeline_run_id: int | None = None,
    stage_name: str | None = None,
    inject_promoted_learnings: bool = False,
    budgets: engine.RunBudgets | None = None,
    template_name: str | None = None,
    experiment: str | None = None,
    experiment_repeat: int | None = None,
    experiment_attempt: int | None = None,
    llm_client: llm.LlmClient | None = None,
) -> tuple[AgentRun, Session, ToolGroup]:
    """Prepare sources, tools, and RunSpec and enqueue an authoring run without stepping it."""
    check_models(kind, models)
    if artifact_session is None and kind.prepare_brief is not None:
        brief = kind.prepare_brief(dict(brief))
    if artifact_session is None:
        brief = inputs.locate(s, kind, brief, root)
    sess = artifact_session or new_session(kind, brief, models, reader_fns)
    if sess.kind is not kind:
        raise ValueError("artifact_session belongs to another kind.")
    sess.client = llm_client
    sess.code_mode = code_mode or kind.code_mode or draw_code_mode()
    sess.report_problem = kind.report_faults or secrets.randbelow(100) < settings.authoring_report_problem_share()
    refs = store_sources(s, kind, sess.brief, sess, root)
    tools = build_tool_group(sess, ToolContext(session=s, run_id=0, artifact_root=root))
    user = (
        f"Write this {kind.name} to the brief, then check it until it is done.\nBrief:\n"
        + json.dumps(kind.public(sess.brief), ensure_ascii=False, indent=1)
        + sources_note(refs)
        + f"\nYou have {max_turns} turns."
    )
    shown = kind.reference(sess.brief) if kind.reference is not None else None
    ref_sha = (
        artifacts.store_bytes(s, shown[0], kind="authoring_reference", media_type=shown[1], root=root).sha256
        if shown is not None
        else None
    )
    images = initial_image_refs if initial_image_refs is not None else [ref_sha] if ref_sha else []
    if kind.opening is not None and initial_user_message is None:
        more, pictures = kind.opening(sess)
        user += more
        if initial_image_refs is None:
            images = [*images, *pictures]
    run_spec = engine.RunSpec(
        template_name=template_name or f"authoring.{kind.name}",
        system_prompt=kind.system_prompt,
        model=models["author"],
        priority=priority,
        initial_user_message=initial_user_message or user,
        initial_image_refs=images,
        inject_promoted_learnings=inject_promoted_learnings,
        max_tokens=16_000,
        budgets=with_reader_allowance(
            kind,
            budgets
            or engine.RunBudgets(
                max_turns=max_turns, max_cost_usd=max_cost_usd, max_tokens_in=2_000_000, max_seconds=max_seconds
            ),
        ),
        criteria=kind.criteria_of(sess.brief),
        context={
            "workload": WORKLOAD,
            "kind": kind.name,
            "brief": dict(sess.brief),
            "models": dict(models),
            "code_mode": sess.code_mode,
            "report_problem": sess.report_problem,
            "tool_groups": list(sess.selected_groups),
            "sources": [{"name": n, "sha256": sha} for n, _, sha, _ in refs],
            **({"experiment": experiment} if experiment is not None else {}),
            **({"experiment_repeat": experiment_repeat} if experiment_repeat is not None else {}),
            **({"experiment_attempt": experiment_attempt} if experiment_attempt is not None else {}),
        },
    )
    run = engine.create_run(s, run_spec, pipeline_run_id=pipeline_run_id, stage_name=stage_name)
    return run, sess, tools


def queue_authoring(
    s: DbSession,
    kind: Kind,
    brief: dict[str, Any],
    *,
    models: dict[str, str],
    priority: llm.Priority = "high",
    max_turns: int = 24,
    max_cost_usd: float = 1.0,
    max_seconds: float | None = None,
    reader_fns: dict[str, ReaderFn] | None = None,
    root: Path | None = None,
    code_mode: str | None = None,
    artifact_session: Session | None = None,
    initial_user_message: str | None = None,
    initial_image_refs: list[str] | None = None,
    pipeline_run_id: int | None = None,
    stage_name: str | None = None,
    inject_promoted_learnings: bool = False,
    budgets: engine.RunBudgets | None = None,
    template_name: str | None = None,
    experiment: str | None = None,
    experiment_repeat: int | None = None,
    experiment_attempt: int | None = None,
) -> tuple[AgentRun, Session]:
    """Enqueue an authoring run for the worker without executing any model calls."""
    run, sess, _tools = _prepare_authoring(
        s,
        kind,
        brief,
        models=models,
        priority=priority,
        max_turns=max_turns,
        max_cost_usd=max_cost_usd,
        max_seconds=max_seconds,
        reader_fns=reader_fns,
        root=root,
        code_mode=code_mode,
        artifact_session=artifact_session,
        initial_user_message=initial_user_message,
        initial_image_refs=initial_image_refs,
        pipeline_run_id=pipeline_run_id,
        stage_name=stage_name,
        inject_promoted_learnings=inject_promoted_learnings,
        budgets=budgets,
        template_name=template_name,
        experiment=experiment,
        experiment_repeat=experiment_repeat,
        experiment_attempt=experiment_attempt,
    )
    return run, sess


def queue_saved_authoring(
    s: DbSession,
    kind: Kind,
    brief: dict[str, Any],
    *,
    models: dict[str, str],
    budgets: engine.RunBudgets,
    template_name: str | None = None,
) -> int:
    """`queue_authoring` at low priority, keeping the authoring row too, for a caller that needs its id at once (an Etch
    request with an ACP model, which would otherwise draw the whole picture inside the request). Returns that id; the
    worker fills the row in when the run ends (`finalize_run`)."""
    run, sess = queue_authoring(
        s,
        kind,
        brief,
        models=models,
        priority="low",
        max_turns=budgets.max_turns,
        max_cost_usd=budgets.max_cost_usd,
        budgets=budgets,
        template_name=template_name,
    )
    saved, _ids = candidates.save_run(s, sess, run_id=run.id, status=run.status, models=models)
    s.commit()
    return saved.id


def run_authoring(
    s: DbSession,
    kind: Kind,
    brief: dict[str, Any],
    *,
    models: dict[str, str],
    priority: llm.Priority = "high",
    max_turns: int = 24,
    max_cost_usd: float = 1.0,
    max_seconds: float | None = None,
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
    experiment_repeat: int | None = None,
    experiment_attempt: int | None = None,
) -> tuple[AuthoringResult, Any | None]:
    """Run one authoring task to the end (or its next parked model result), returning the output of the chosen
    acceptance policy. Synchronous runs finish here; worker-resumable runs return pending and keep their candidates."""
    if priority not in llm.ANSWERED_NOW and not allow_parked:
        raise ValueError("An authoring run is synchronous only at priority high or urgent, unless allow_parked=True.")
    client = llm_client or clients.make_client(base_url=settings.models_url())
    run, sess, tools = _prepare_authoring(
        s,
        kind,
        brief,
        models=models,
        priority=priority,
        max_turns=max_turns,
        max_cost_usd=max_cost_usd,
        max_seconds=max_seconds,
        reader_fns=reader_fns,
        root=root,
        code_mode=code_mode,
        artifact_session=artifact_session,
        initial_user_message=initial_user_message,
        initial_image_refs=initial_image_refs,
        pipeline_run_id=pipeline_run_id,
        stage_name=stage_name,
        inject_promoted_learnings=inject_promoted_learnings,
        budgets=budgets,
        template_name=template_name,
        experiment=experiment,
        experiment_repeat=experiment_repeat,
        experiment_attempt=experiment_attempt,
        llm_client=client,
    )
    row = engine.drive_run(s, run.id, tools=tools, llm_client=client, artifact_root=root, max_steps=None)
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
