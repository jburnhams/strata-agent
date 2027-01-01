"""Database CRUD and query layer for Keel Core templates, runs, and system counts.

Every function takes the caller's `Session` and returns typed `ApiModel`s so FastAPI routes, CLI commands, and tests
share one validated contract."""

import datetime
import hashlib
import json
import urllib.parse
from typing import Any, Literal, cast

from pydantic import Field, model_validator
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel, Page

from strataagent import engine, llm, pipeline_observation, settings, spinoffs
from strataagent.continuations import Continuation, SpinoffPolicy
from strataagent.continuations import check as check_continuations
from strataagent.models import (
    AgentRun,
    AgentTemplate,
    Artifact,
    ClarifyGate,
    ClarifyReply,
    LearningCandidate,
    PipelineRun,
    ProblemReport,
    RunEvent,
    Spinoff,
)
from strataagent.principals import PrincipalRule

MAX_NAME = 120
MAX_DESCRIPTION = 500


def _empty_strs() -> list[str]:
    return []


def _utc(dt: datetime.datetime) -> datetime.datetime:
    return dt.replace(tzinfo=datetime.UTC) if dt.tzinfo is None else dt.astimezone(datetime.UTC)


class TemplateSpec(ApiModel):
    """Immutable spec stored inside an `AgentTemplate`."""

    system_prompt: str = ""
    model: str = "claude-haiku-5-5-api"
    priority: llm.Priority = "normal"
    budgets: engine.RunBudgets = Field(default_factory=engine.RunBudgets)
    criteria: list[str] = Field(default_factory=_empty_strs)
    # What the template may hand on (`continuations.py`): `Complete` gains `spun_off`, and each relation has an edge.
    spinoffs: SpinoffPolicy | None = None
    continuations: list[Continuation] = Field(default_factory=list[Continuation])

    @model_validator(mode="after")
    def _declared_edges_are_honourable(self) -> "TemplateSpec":
        check_continuations(self.spinoffs, self.continuations)
        return self


class TemplateRecord(ApiModel):
    """A saved, versioned agent template."""

    id: int
    name: str
    version: int
    description: str
    spec: TemplateSpec
    digest: str
    created: datetime.datetime


class TemplateIn(ApiModel):
    """Request body for saving a new template version."""

    name: str
    description: str = ""
    system_prompt: str = ""
    model: str | None = None
    priority: llm.Priority | None = None
    max_turns: int = 20
    max_cost_usd: float = 5.0
    criteria: list[str] = Field(default_factory=_empty_strs)
    spinoffs: SpinoffPolicy | None = None
    continuations: list[Continuation] = Field(default_factory=list[Continuation])


class RunCreateIn(ApiModel):
    """Request body for queueing a new run (from a saved template or ad-hoc)."""

    initial_user_message: str
    template_name: str | None = None
    template_version: int | None = None
    system_prompt: str | None = None
    model: str | None = None
    priority: llm.Priority | None = None
    max_turns: int | None = None
    max_cost_usd: float | None = None
    criteria: list[str] | None = None
    # What this run may hand on, when it differs from its template's (`continuations.py`); the subject the caps count over.
    spinoffs: SpinoffPolicy | None = None
    continuations: list[Continuation] | None = None
    subject: str | None = Field(default=None, max_length=200)
    # Streamable HTTP MCP servers whose tools this run gets beside the built-ins and `Complete`: another app's own tools,
    # so that app can ask for work on what it holds without being copied into the prompt (`RunSpec.mcp_servers`).
    mcp_servers: list[str] = Field(default_factory=_empty_strs, max_length=8)
    # Let the run ask a person a question with `AskUser` and wait for the answer.
    ask_user: bool | None = None
    # Also post the run's gate questions on a GitHub PR or issue (`owner/repo#N`) and take replies from there.
    channel: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+$")
    # Who may answer on the channel (`principals.py`); omitted means the people allowed to direct the bot.
    answerable_by: list[PrincipalRule] | None = None
    # The GitHub login of whoever asked for the run, for the `requested_by` rule.
    requested_by: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*$", max_length=39)


def _to_template(row: AgentTemplate) -> TemplateRecord:
    return TemplateRecord(
        id=row.id,
        name=row.name,
        version=row.version,
        description=row.description,
        spec=TemplateSpec.model_validate_json(row.spec_json),
        digest=row.digest,
        created=_utc(row.created),
    )


def list_templates(s: Session) -> list[TemplateRecord]:
    """Every saved template, newest first."""
    rows = s.scalars(select(AgentTemplate).order_by(AgentTemplate.id.desc())).all()
    return [_to_template(r) for r in rows]


def create_template(s: Session, body: TemplateIn) -> TemplateRecord:
    """Save a new immutable version of `body.name` (version auto-increments per name)."""
    name = body.name.strip()
    if not name:
        raise ValueError("Enter a template name.")
    if len(name) > MAX_NAME:
        raise ValueError(f"Use at most {MAX_NAME} characters for the template name; this is {len(name)}.")
    desc = body.description.strip()
    if len(desc) > MAX_DESCRIPTION:
        raise ValueError(f"Use at most {MAX_DESCRIPTION} characters for the description; this is {len(desc)}.")
    if body.max_turns < 1:
        raise ValueError("max_turns must be at least 1.")
    if body.max_cost_usd < 0:
        raise ValueError("max_cost_usd must be non-negative.")

    spec = TemplateSpec(
        system_prompt=body.system_prompt,
        model=(body.model or "").strip() or settings.default_model(),
        priority=body.priority or settings.default_priority(),
        budgets=engine.RunBudgets(max_turns=body.max_turns, max_cost_usd=body.max_cost_usd),
        criteria=[c.strip() for c in body.criteria if c.strip()],
        spinoffs=body.spinoffs,
        continuations=body.continuations,
    )
    canonical = json.dumps(spec.model_dump(mode="json"), sort_keys=True)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    latest_ver = s.scalar(select(func.max(AgentTemplate.version)).where(AgentTemplate.name == name)) or 0
    row = AgentTemplate(
        name=name,
        version=int(latest_ver) + 1,
        description=desc,
        spec_json=canonical,
        digest=digest,
        created=datetime.datetime.now(datetime.UTC),
    )
    s.add(row)
    s.commit()
    return _to_template(row)


def delete_template(s: Session, template_id: int) -> TemplateRecord:
    """Delete one saved template by id, raising KeyError if missing."""
    row = s.get(AgentTemplate, template_id)
    if row is None:
        raise KeyError(f"There is no template {template_id}.")
    rec = _to_template(row)
    s.delete(row)
    s.commit()
    return rec


def list_runs(s: Session) -> list[engine.RunSummary]:
    """Every run, newest first."""
    rows = s.scalars(select(AgentRun).order_by(AgentRun.id.desc())).all()
    return [engine.summarize_run(r) for r in rows]


def list_child_runs(s: Session, parent_run_id: int) -> list[engine.RunSummary]:
    """Direct child (`SpawnSubagent`) runs of `parent_run_id`, oldest first."""
    if s.get(AgentRun, parent_run_id) is None:
        raise KeyError(f"There is no run {parent_run_id}.")
    rows = s.scalars(select(AgentRun).where(AgentRun.parent_run_id == parent_run_id).order_by(AgentRun.id.asc())).all()
    return [engine.summarize_run(r) for r in rows]


class StrandedRun(ApiModel):
    """A run that should be moving and is not."""

    id: int
    template_name: str
    status: str
    priority: str
    reason: Literal["waiting_allowance", "lapsed_lease", "not_started"]
    since: datetime.datetime


def stranded_runs(s: Session, after_s: float) -> list[StrandedRun]:
    """Runs waiting on a spent plan or never started for `after_s` (agent-design run-spec §3f, pipelines `stranded`), and runs
    `running` past their lease, which a live worker takes over at once: one still listed means no worker is doing so."""
    now = datetime.datetime.now(datetime.UTC)
    cutoff = now - datetime.timedelta(seconds=after_s)
    waiting = and_(AgentRun.status.in_(("queued", "running")), AgentRun.waiting_since <= cutoff)
    idle = now - datetime.timedelta(seconds=engine.LEASE_SECONDS)  # between turns a run holds no lease
    lapsed = and_(
        AgentRun.status == "running",
        or_(
            AgentRun.lease_until < now,
            and_(AgentRun.lease_token.is_(None), AgentRun.lease_until.is_(None), AgentRun.updated < idle),
        ),
    )
    unstarted = and_(
        AgentRun.status == "queued", AgentRun.turns == 0, AgentRun.waiting_since.is_(None), AgentRun.created <= cutoff
    )
    out: list[StrandedRun] = []
    for run in s.scalars(select(AgentRun).where(or_(waiting, lapsed, unstarted)).order_by(AgentRun.id)):
        reason: Literal["waiting_allowance", "lapsed_lease", "not_started"] = "not_started"
        since = run.created
        dropped = run.lease_token is None and run.lease_until is None and engine.aware(run.updated) < idle
        if dropped and run.status == "running" and engine.waiting_on_a_child(s, run, idle):
            continue
        lapsed_at = run.lease_until
        if run.status == "running" and (dropped or (lapsed_at is not None and engine.aware(lapsed_at) <= now)):
            reason, since = "lapsed_lease", run.lease_until or run.updated
        elif run.waiting_since is not None:
            reason, since = "waiting_allowance", run.waiting_since
        out.append(
            StrandedRun(
                id=run.id,
                template_name=run.template_name,
                status=run.status,
                priority=run.priority,
                reason=reason,
                since=since if since.tzinfo else since.replace(tzinfo=datetime.UTC),
            )
        )
    return out


def page_runs(s: Session, after: int | None = None, limit: int = 20) -> Page[engine.RunSummary]:
    """Cursor-paged runs (`after=<last id>`), newest first."""
    q = select(AgentRun).order_by(AgentRun.id.desc())
    if after is not None:
        q = q.where(AgentRun.id < after)
    rows = list(s.scalars(q.limit(limit + 1)).all())
    has_more = len(rows) > limit
    items = [engine.summarize_run(r) for r in rows[:limit]]
    nxt = str(items[-1].id) if has_more and items else None
    return Page(items=items, next=nxt, total=None)


class RunInspection(engine.RunSummary):
    """One agent run plus its pipeline's versioned, possibly legacy stage history."""

    observation: pipeline_observation.Observation | None = None


class RunPicture(ApiModel):
    """A picture a person should see on a run's page: what it was given, or what it made."""

    sha256: str
    label: str


# What a drawing run stores each approved drawing as: a redraw of a picture, or a diagram drawn to a brief.
DRAWING_KINDS = ("redraw_svg", "diagram_svg")


def accepted_drawings(s: Session, run_id: int) -> list[str]:
    """The drawings a run's judge accepted, in the order it accepted them: the last is the run's drawing.

    Read from the run's own record, because an artifact is stored once for all runs: the same drawing accepted again,
    or by a second run, keeps its first owner and date. Runs recorded before the ledger held the drawing fall back to
    the artifacts they produced."""
    found: list[str] = []
    rows = s.scalars(
        select(RunEvent.payload_json)
        .where(RunEvent.run_id == run_id, RunEvent.kind == "tool_result")
        .order_by(RunEvent.seq)
    )
    for raw in rows:
        payload = cast(dict[str, Any], json.loads(raw))
        if payload.get("name") != "judge":
            continue
        # The ledger keeps each result's artifacts as their hashes.
        for sha in cast(list[str], payload.get("artifacts") or []):
            artifact = s.get(Artifact, sha)
            if artifact is not None and artifact.kind in DRAWING_KINDS:
                found.append(sha)
    if found:
        return found
    return list(
        s.scalars(
            select(Artifact.sha256)
            .where(Artifact.produced_by_run_id == run_id, Artifact.kind.in_(DRAWING_KINDS))
            .order_by(Artifact.created, Artifact.sha256)
        )
    )


def run_pictures(s: Session, run_id: int) -> list[RunPicture]:
    """What the run was shown, then the drawings it had accepted (the final one first). The event log holds every
    other picture, as small thumbnails among the steps."""
    row = s.get(AgentRun, run_id)
    if row is None:
        raise KeyError(f"There is no run {run_id}.")
    given = engine.RunSpec.model_validate_json(row.spec_json).initial_image_refs
    if row.template_name == "redraw.judge" and len(given) == 3:
        labels = ["Original", "Drawing A", "Drawing B"]
    elif row.template_name == "diagram.judge" and len(given) == 2:
        labels = ["Drawing A", "Drawing B"]
    elif len(given) == 1:
        labels = ["Original"]
    else:
        labels = [f"Given {n}" for n in range(1, len(given) + 1)]
    out = [RunPicture(sha256=sha, label=label) for sha, label in zip(given, labels, strict=True)]
    accepted = accepted_drawings(s, run_id)
    if accepted:
        out.append(RunPicture(sha256=accepted[-1], label="Final drawing"))
        earlier = [sha for sha in dict.fromkeys(accepted[:-1]) if sha != accepted[-1]]
        out += [RunPicture(sha256=sha, label=f"Accepted drawing {n}") for n, sha in enumerate(earlier, start=1)]
    return out


def get_run(s: Session, run_id: int) -> RunInspection:
    """Return one run and its durable pipeline observation, if it has a pipeline."""
    row = s.get(AgentRun, run_id)
    if row is None:
        raise KeyError(f"There is no run {run_id}.")
    pipeline = s.get(PipelineRun, row.pipeline_run_id) if row.pipeline_run_id is not None else None
    observed = pipeline_observation.to_archive(json.loads(pipeline.state_json)) if pipeline is not None else None
    return RunInspection.model_validate({**engine.summarize_run(row).model_dump(), "observation": observed})


def create_run_from_input(s: Session, body: RunCreateIn) -> engine.RunSummary:
    """Queue a new run from a saved template (optional) plus per-run overrides."""
    prompt = body.initial_user_message.strip()
    if not prompt:
        raise ValueError("Enter a task prompt for the run.")

    if body.channel and not body.ask_user:
        raise ValueError("A channel carries a run's questions, so the run needs ask_user.")
    for url in body.mcp_servers:
        # Said now, to the caller: the worker would only find out later, and fail a run nobody is watching.
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(f"An MCP server is an http or https URL, not {url!r}.")
        if parts.username or parts.password:
            # The spec is stored and shown on the run's page.
            raise ValueError("An MCP server URL must not carry a user name or password.")
    if (body.answerable_by or body.requested_by) and not body.channel:
        raise ValueError("Who may answer is decided on a channel, so name one with channel.")

    tpl_spec: TemplateSpec | None = None
    tpl_name = "adhoc"
    tpl_ver = 1
    if body.template_name and body.template_name.strip():
        name = body.template_name.strip()
        q = select(AgentTemplate).where(AgentTemplate.name == name)
        if body.template_version is not None:
            q = q.where(AgentTemplate.version == body.template_version)
        else:
            q = q.order_by(AgentTemplate.version.desc())
        row = s.scalars(q.limit(1)).first()
        if row is None:
            raise KeyError(f"There is no template {name!r}.")
        tpl_spec = TemplateSpec.model_validate_json(row.spec_json)
        tpl_name = row.name
        tpl_ver = row.version

    base_budgets = tpl_spec.budgets if tpl_spec else engine.RunBudgets()
    budgets = base_budgets.model_copy(
        update={
            "max_turns": body.max_turns if body.max_turns is not None else base_budgets.max_turns,
            "max_cost_usd": body.max_cost_usd if body.max_cost_usd is not None else base_budgets.max_cost_usd,
        }
    )
    if budgets.max_turns < 1:
        raise ValueError("max_turns must be at least 1.")
    if budgets.max_cost_usd < 0:
        raise ValueError("max_cost_usd must be non-negative.")

    spec = engine.RunSpec(
        template_name=tpl_name,
        template_version=tpl_ver,
        system_prompt=body.system_prompt
        if body.system_prompt is not None
        else (tpl_spec.system_prompt if tpl_spec else ""),
        model=(body.model or "").strip() or (tpl_spec.model if tpl_spec else settings.default_model()),
        priority=body.priority or (tpl_spec.priority if tpl_spec else settings.default_priority()),
        initial_user_message=prompt,
        budgets=budgets,
        criteria=body.criteria if body.criteria is not None else (tpl_spec.criteria if tpl_spec else []),
        ask_user=bool(body.ask_user),
        mcp_servers=body.mcp_servers,
        channel=engine.GateChannel(target=body.channel) if body.channel else None,
        spinoffs=body.spinoffs if body.spinoffs is not None else (tpl_spec.spinoffs if tpl_spec else None),
        continuations=body.continuations
        if body.continuations is not None
        else (tpl_spec.continuations if tpl_spec else []),
        subject=body.subject,
    )
    if body.answerable_by:
        spec.answerable_by = body.answerable_by
    if body.requested_by:
        spec.requested_by = body.requested_by
    if spec.spinoffs is not None:
        # A run that may spin off work belongs to a pipeline run, so there is a stage to wait on a `blocks_this` child.
        pipeline_run = spinoffs.start_template_run(s, spec)
        s.commit()
        return engine.summarize_run(s.get_one(AgentRun, json.loads(pipeline_run.state_json)["active_run_id"]))
    run = engine.create_run(s, spec)
    return engine.summarize_run(run)


def delete_run(s: Session, run_id: int) -> engine.RunSummary:
    """Remove a run and its recorded events, detaching any referencing artifacts and child runs first."""
    row = s.get(AgentRun, run_id)
    if row is None:
        raise KeyError(f"There is no run {run_id}.")
    summary = engine.summarize_run(row)
    # Content-addressed artifacts, problem reports, learning candidates, and child runs stay intact; only clear FK.
    s.execute(update(Artifact).where(Artifact.produced_by_run_id == run_id).values(produced_by_run_id=None))
    s.execute(update(ProblemReport).where(ProblemReport.run_id == run_id).values(run_id=None))
    s.execute(update(LearningCandidate).where(LearningCandidate.run_id == run_id).values(run_id=None))
    s.execute(update(AgentRun).where(AgentRun.parent_run_id == run_id).values(parent_run_id=None))
    s.execute(delete(RunEvent).where(RunEvent.run_id == run_id))
    s.execute(
        delete(ClarifyReply).where(ClarifyReply.gate_id.in_(select(ClarifyGate.id).where(ClarifyGate.run_id == run_id)))
    )
    s.execute(delete(ClarifyGate).where(ClarifyGate.run_id == run_id))
    spinoffs.close_open_gates(s, run_id)
    s.flush()
    s.execute(delete(Spinoff).where(Spinoff.parent_run_id == run_id))
    pipeline_run = s.get(PipelineRun, row.pipeline_run_id) if row.pipeline_run_id is not None else None
    if (
        pipeline_run is not None
        and spinoffs.is_template(pipeline_run)
        and pipeline_run.status in spinoffs.OPEN_STATUSES
    ):
        # Its stage points at the run being deleted (and at the spin-offs just removed), so the worker could never resume
        # it: end it here rather than leave it open.
        pipeline_run.status = "abandoned"
        pipeline_run.abandon_reason = "run_deleted"
        pipeline_run.state_json = json.dumps(
            {**json.loads(pipeline_run.state_json), "waiting_on": None, "active_run_id": None}
        )
    s.delete(row)
    s.commit()
    return summary


ProblemStatus = Literal["open", "triaged", "resolved", "wontfix"]


class ProblemReportOut(ApiModel):
    """One structured agent problem report queued for human triage (`ReportProblem`, memory.md §6)."""

    id: int
    run_id: int | None = None
    template_name: str
    subject_kind: str
    subject_name: str
    priority: str
    status: str
    problem: str
    expected: str
    workaround: str | None = None
    evidence: str
    created: datetime.datetime


class ProblemReportUpdateIn(ApiModel):
    """Triage status update for a `ProblemReport`."""

    status: ProblemStatus


def _problem_out(row: ProblemReport) -> ProblemReportOut:
    return ProblemReportOut(
        id=row.id,
        run_id=row.run_id,
        template_name=row.template_name,
        subject_kind=row.subject_kind,
        subject_name=row.subject_name,
        priority=row.priority,
        status=row.status,
        problem=row.problem,
        expected=row.expected,
        workaround=row.workaround,
        evidence=row.evidence,
        created=_utc(row.created),
    )


def list_problems(
    s: Session,
    *,
    run_id: int | None = None,
    priority: str | None = None,
    status: str | None = None,
    after: int | None = None,
    limit: int | None = None,
) -> list[ProblemReportOut]:
    """Return problem reports newest first, optionally filtered and cursor-paginated (`after=<last id>`)."""
    q = select(ProblemReport).order_by(ProblemReport.id.desc())
    if run_id is not None:
        q = q.where(ProblemReport.run_id == run_id)
    if priority:
        q = q.where(ProblemReport.priority == priority)
    if status:
        q = q.where(ProblemReport.status == status)
    if after is not None:
        q = q.where(ProblemReport.id < after)
    if limit is not None:
        q = q.limit(limit)
    return [_problem_out(r) for r in s.scalars(q).all()]


def page_problems(
    s: Session,
    *,
    run_id: int | None = None,
    priority: str | None = None,
    status: str | None = None,
    after: int | None = None,
    limit: int = 50,
) -> Page[ProblemReportOut]:
    """Cursor-paged problem reports (`after=<last id>`), newest first."""
    rows = list_problems(s, run_id=run_id, priority=priority, status=status, after=after, limit=limit + 1)
    has_more = len(rows) > limit
    items = rows[:limit]
    nxt = str(items[-1].id) if has_more and items else None
    return Page(items=items, next=nxt, total=None)


def update_problem_status(s: Session, problem_id: int, status: ProblemStatus) -> ProblemReportOut:
    """Update a problem report's triage status, raising KeyError if unknown."""
    row = s.get(ProblemReport, problem_id)
    if row is None:
        raise KeyError(f"There is no problem report {problem_id}.")
    row.status = status
    s.commit()
    return _problem_out(row)


LearningStatus = Literal["candidate", "promoted", "rejected"]


class LearningCandidateOut(ApiModel):
    """One in-session candidate learning captured via `Retrospect` (`memory.md` §3b)."""

    id: int
    run_id: int | None = None
    template_name: str
    category: str
    subject_kind: str
    subject_name: str
    observation: str
    implication: str
    evidence: str
    confidence: str
    status: str
    created: datetime.datetime


class LearningStatusUpdateIn(ApiModel):
    """Promotion/rejection status update for a `LearningCandidate`."""

    status: LearningStatus


def _learning_out(row: LearningCandidate) -> LearningCandidateOut:
    return LearningCandidateOut(
        id=row.id,
        run_id=row.run_id,
        template_name=row.template_name,
        category=row.category,
        subject_kind=row.subject_kind,
        subject_name=row.subject_name,
        observation=row.observation,
        implication=row.implication,
        evidence=row.evidence,
        confidence=row.confidence,
        status=row.status,
        created=_utc(row.created),
    )


def list_learnings(
    s: Session,
    *,
    run_id: int | None = None,
    category: str | None = None,
    status: str | None = None,
    after: int | None = None,
    limit: int | None = None,
) -> list[LearningCandidateOut]:
    """Return candidate learnings newest first, optionally filtered and cursor-paginated."""
    q = select(LearningCandidate).order_by(LearningCandidate.id.desc())
    if run_id is not None:
        q = q.where(LearningCandidate.run_id == run_id)
    if category:
        q = q.where(LearningCandidate.category == category)
    if status:
        q = q.where(LearningCandidate.status == status)
    if after is not None:
        q = q.where(LearningCandidate.id < after)
    if limit is not None:
        q = q.limit(limit)
    return [_learning_out(r) for r in s.scalars(q).all()]


def page_learnings(
    s: Session,
    *,
    run_id: int | None = None,
    category: str | None = None,
    status: str | None = None,
    after: int | None = None,
    limit: int = 50,
) -> Page[LearningCandidateOut]:
    """Cursor-paged candidate learnings (`after=<last id>`), newest first."""
    rows = list_learnings(s, run_id=run_id, category=category, status=status, after=after, limit=limit + 1)
    has_more = len(rows) > limit
    items = rows[:limit]
    nxt = str(items[-1].id) if has_more and items else None
    return Page(items=items, next=nxt, total=None)


def update_learning_status(s: Session, learning_id: int, status: LearningStatus) -> LearningCandidateOut:
    """Update a learning candidate's status (`candidate` | `promoted` | `rejected`), raising KeyError if unknown."""
    row = s.get(LearningCandidate, learning_id)
    if row is None:
        raise KeyError(f"There is no learning candidate {learning_id}.")
    row.status = status
    s.commit()
    return _learning_out(row)


def counts(s: Session) -> tuple[int, int, int]:
    """Return `(runs, templates, artifacts)` counts for `GET /api/system`."""
    runs = int(s.scalar(select(func.count(AgentRun.id))) or 0)
    templates = int(s.scalar(select(func.count(AgentTemplate.id))) or 0)
    arts = int(s.scalar(select(func.count(Artifact.sha256))) or 0)
    return runs, templates, arts
