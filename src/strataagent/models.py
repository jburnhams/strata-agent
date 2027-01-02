"""The app's records: SQLAlchemy models, migrated by Alembic (`src/strataagent/migrations/`, declared in
`src/strataagent/strata-db.toml`).

Each model change comes with a reviewed revision: `uv run strata-db revision -m "..."` writes it from the difference
between these models and the migrations, and `uv run strata-db check` (CI) fails when they disagree. Models stay
portable (generic types) so the same code runs on the local SQLite fallback and on the shared Postgres."""

import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, MappedAsDataclass, mapped_column
from strata_python.db import NAMING_CONVENTION


class Base(MappedAsDataclass, DeclarativeBase):
    # Written out rather than `make_base()`: ty refuses a function's result as a base class. The shared naming convention
    # gives every constraint the same name on every app and engine, so migrations never drift on a name.
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class AgentTemplate(Base):
    """A versioned, immutable agent template (system prompt, model/role, tool group, budgets, completion contract)."""

    __tablename__ = "templates"
    __table_args__ = (
        UniqueConstraint("name", "version"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(500))
    spec_json: Mapped[str] = mapped_column(Text)
    digest: Mapped[str] = mapped_column(String(64))
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))


class PipelineRun(Base):
    """A multi-stage workflow combining deterministic Python stages and LLM agent stages."""

    __tablename__ = "pipeline_runs"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    pipeline_name: Mapped[str] = mapped_column(String(140))
    status: Mapped[str] = mapped_column(String(32))
    current_stage: Mapped[int] = mapped_column(Integer)
    input_json: Mapped[str] = mapped_column(Text)
    state_json: Mapped[str] = mapped_column(Text)
    output_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    updated: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    # A spin-off is a child pipeline run (agent-design `pipelines.md` §7f): who it came from, how, and how deep. 0 and
    # None for work that was not spun off. `subject` is the issue or pull request key the caps count over.
    parent_pipeline_run_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("pipeline_runs.id"), nullable=True, index=True, default=None
    )
    spun_off_relation: Mapped[str | None] = mapped_column(String(16), nullable=True, default=None)
    spinoff_depth: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    subject: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True, default=None)
    abandon_reason: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)


class AgentRun(Base):
    """One agent execution: resumable across process restarts and parked strata-models batch jobs."""

    __tablename__ = "runs"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    template_name: Mapped[str] = mapped_column(String(120))
    template_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32))
    priority: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(120))
    resolved_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    spec_json: Mapped[str] = mapped_column(Text)
    state_json: Mapped[str] = mapped_column(Text)
    pending_llm_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    parent_run_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("runs.id"), nullable=True)
    pipeline_run_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("pipeline_runs.id"), nullable=True)
    stage_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    turns: Mapped[int] = mapped_column(Integer, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cache_read: Mapped[int] = mapped_column(Integer, default=0)
    cache_write: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    # The cost at the list price (what the run would cost once any freebie ends); None for a run from before the column, which counts as cost_usd.
    list_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # What was paid for it, plans counted at their value (`planvalue.py`); None while nothing of the run has a known figure.
    effective_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    outcome_json: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )
    updated: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )
    # The claim on a step that is waiting on a model call with no transaction open (engine.step_run): who holds it and until when.
    lease_token: Mapped[str | None] = mapped_column(String(40), nullable=True, default=None)
    lease_until: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # Counts the claims on the run, so a driver can tell that another one has been inside it since its own last step.
    claims: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # Waiting on a spent plan: since when (cleared by the next answer), and for a run put back in the queue, when to try it.
    waiting_since: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    not_before: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # Whether this run sends the model its own thinking back (thinking.py): decided once, when the run is made, and never changed after. None for a
    # run from before the column, which sends none.
    # Which arm of the thinking trial a run was in (2026-12-28 to 2026-12-31). Nothing writes it now; kept for the rows that have it.
    resend_thinking: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    # Turns whose answer came with thinking that could be sent back (counted whether or not it is), and turns whose request carried any.
    thinking_returned: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    thinking_sent: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))


class RunEvent(Base):
    """Append-only event ledger for one run (transcript, tool calls, cache collapses, overflows, completion)."""

    __tablename__ = "run_events"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    run_id: Mapped[int] = mapped_column(Integer, ForeignKey("runs.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(48))
    payload_json: Mapped[str] = mapped_column(Text)
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))


class Artifact(Base):
    """Content-addressed blob (image, SVG, scene graph, large tool output) kept on disk and referenced by sha256."""

    __tablename__ = "artifacts"

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(48))
    media_type: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    rel_path: Mapped[str] = mapped_column(String(255))
    produced_by_run_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("runs.id"), nullable=True)
    meta_json: Mapped[str] = mapped_column(Text)
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))


class VectorItem(Base):
    """One raster illustration in the vectorisation corpus (synthetic known-vector or scanned plate)."""

    __tablename__ = "vector_items"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    stratum: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(String(500))
    source_sha256: Mapped[str] = mapped_column(String(64), ForeignKey("artifacts.sha256"))
    ground_truth_svg_sha256: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("artifacts.sha256"), nullable=True
    )
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    meta_json: Mapped[str] = mapped_column(Text)
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))


class VectorCandidate(Base):
    """One measured vectorisation candidate (baseline preset or future agent output) for a `VectorItem`."""

    __tablename__ = "vector_candidates"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    item_id: Mapped[int] = mapped_column(Integer, ForeignKey("vector_items.id"), index=True)
    pipeline_run_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("pipeline_runs.id"), nullable=True)
    backend: Mapped[str] = mapped_column(String(64))
    preset: Mapped[str] = mapped_column(String(64))
    params_json: Mapped[str] = mapped_column(Text)
    svg_sha256: Mapped[str] = mapped_column(String(64), ForeignKey("artifacts.sha256"))
    render_sha256: Mapped[str] = mapped_column(String(64), ForeignKey("artifacts.sha256"))
    diff_sha256: Mapped[str] = mapped_column(String(64), ForeignKey("artifacts.sha256"))
    metrics_json: Mapped[str] = mapped_column(Text)
    wall_ms: Mapped[int] = mapped_column(Integer)
    pareto: Mapped[bool] = mapped_column(Boolean, default=False)
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )


class ProblemReport(Base):
    """Structured agent-to-maintainer problem report (`ReportProblem`, memory.md §6): never fed back to models."""

    __tablename__ = "problem_reports"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    run_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("runs.id"), nullable=True, index=True)
    template_name: Mapped[str] = mapped_column(String(120))
    subject_kind: Mapped[str] = mapped_column(String(32))
    subject_name: Mapped[str] = mapped_column(String(120))
    priority: Mapped[str] = mapped_column(String(16))
    problem: Mapped[str] = mapped_column(Text)
    expected: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="open")
    workaround: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    evidence: Mapped[str] = mapped_column(Text, default="")
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )


class LearningCandidate(Base):
    """In-session candidate learning (`Retrospect`, memory.md §3b): accumulated for review/promotion, never auto-loaded."""

    __tablename__ = "learning_candidates"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    run_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("runs.id"), nullable=True, index=True)
    template_name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(32))
    subject_kind: Mapped[str] = mapped_column(String(32))
    subject_name: Mapped[str] = mapped_column(String(120))
    observation: Mapped[str] = mapped_column(Text)
    implication: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(Text)
    confidence: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="candidate")
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )


class ReportCluster(Base):
    """A group of problem reports, or of learning candidates, that say the same thing (`reportclusters.py`).

    The grouping is recomputed from the stored vectors on every refresh, so a row is an identity kept across refreshes (the
    members overlap), not a fixed set: `title`, `summary` and `title_size` say what the title was written for, and it is
    written again when the group has grown well past that."""

    __tablename__ = "report_clusters"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    kind: Mapped[str] = mapped_column(String(12), index=True)  # problem | learning
    title: Mapped[str] = mapped_column(String(200), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    title_source: Mapped[str] = mapped_column(String(8), default="auto")  # auto (a member's subject) | model
    title_size: Mapped[int] = mapped_column(Integer, default=0)  # members when a model last wrote the title
    # Another group that says the same thing in other words (found by comparing the named groups' titles and summaries, the
    # second level): this group is shown inside it. Always the lowest id of the set, so the id a page links to is the oldest.
    merged_into: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("report_clusters.id", ondelete="SET NULL"), nullable=True, index=True, default=None
    )
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )
    updated: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )


class ReportVector(Base):
    """The embedding of one problem report or learning candidate and the cluster it is in (`reportclusters.py`).

    Little-endian float32 bytes, like `rd_embeddings`; `model` is the embedding model, because vectors of two models are
    not comparable. `text_sha` is the text that was embedded, so a changed text is embedded again."""

    __tablename__ = "report_vectors"
    __table_args__ = (UniqueConstraint("kind", "item_id", "model"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    kind: Mapped[str] = mapped_column(String(12), index=True)
    item_id: Mapped[int] = mapped_column(Integer)
    model: Mapped[str] = mapped_column(String(60))
    text_sha: Mapped[str] = mapped_column(String(16))
    dim: Mapped[int] = mapped_column(Integer)
    vector: Mapped[bytes] = mapped_column(LargeBinary)
    cluster_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("report_clusters.id", ondelete="SET NULL"), nullable=True, index=True, default=None
    )


class Gate(Base):
    """A durable human decision on a pipeline edge."""

    __tablename__ = "gates"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    pipeline_run_id: Mapped[int] = mapped_column(Integer, ForeignKey("pipeline_runs.id"), unique=True)
    run_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("runs.id", ondelete="SET NULL"))
    item_id: Mapped[int] = mapped_column(Integer, ForeignKey("vector_items.id"), index=True)
    candidate_id: Mapped[int] = mapped_column(Integer)
    bound_digest: Mapped[str] = mapped_column(String(64), ForeignKey("artifacts.sha256"))
    expires: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    opened: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))  # when it was asked (expires - 7 days)
    state: Mapped[str] = mapped_column(String(16), default="open")
    decision: Mapped[str | None] = mapped_column(String(16), default=None)
    replied_by: Mapped[str | None] = mapped_column(String(32), default=None)
    resolved: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class ClarifyGate(Base):
    """A question a run asked a person with `AskUser`, and the run parked as `waiting_human` until it is answered.

    Separate from `Gate` (the vectorise edge approval, which is tied to a pipeline and an SVG artifact): a clarify gate
    belongs to a run alone. agent-design `spec/keel/outputs.md` §7d, first slice: one open gate per run (the partial
    unique index makes a second open one impossible, not just unlikely), expiry after 7 days, and a reply bound to
    `bound_digest`, the SHA-256 of the question as it was asked, so an answer to a changed question is refused."""

    __tablename__ = "clarify_gates"
    __table_args__ = (
        Index(
            "uq_clarify_gates_open_run",
            "run_id",
            unique=True,
            sqlite_where=text("state = 'open'"),
            postgresql_where=text("state = 'open'"),
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    run_id: Mapped[int] = mapped_column(Integer, ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    context: Mapped[str] = mapped_column(Text)
    options_json: Mapped[str] = mapped_column(Text)
    bound_digest: Mapped[str] = mapped_column(String(64))
    expires: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(16), default="open")
    answer: Mapped[str | None] = mapped_column(Text, default=None)
    option_id: Mapped[str | None] = mapped_column(String(32), default=None)
    replied_by: Mapped[str | None] = mapped_column(String(39), default=None)  # a GitHub login is up to 39
    resolved: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    # `clarify` or `approve_action` (agent-design `gate.schema.json` kinds). An approve_action gate names the action
    # in `action_json`; approving it starts `execute_run_id`, a fresh run that never sees the asking run's transcript.
    kind: Mapped[str] = mapped_column(String(16), default="clarify", server_default="clarify")
    action_json: Mapped[str | None] = mapped_column(Text, default=None)
    # What the staged files hashed to when the question was asked (`clarify.inputs_digest`); a yes is refused if they differ.
    inputs_digest: Mapped[str | None] = mapped_column(String(64), default=None)
    # Where the staged files are read when it is answered, if not the default artifact directory (a test or embedding).
    artifact_root: Mapped[str | None] = mapped_column(String(512), default=None)
    execute_run_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("runs.id", ondelete="SET NULL"), default=None
    )
    # Where the question is also posted (agent-design `ChannelRef`): `{"type": "github_pr", "target": "owner/repo#7"}`.
    # `external_ref` is the id of the posted comment, which replies are matched after; None until it is delivered.
    channel_json: Mapped[str | None] = mapped_column(Text, default=None)
    external_ref: Mapped[str | None] = mapped_column(String(64), default=None)
    # Who may answer, as agent-design `PrincipalSetRule`s (JSON), resolved when a reply arrives; None is `["principal"]`.
    principal_json: Mapped[str | None] = mapped_column(Text, default=None)
    # The id of the comment that recorded the outcome on the channel (the audit trail); None until it is posted.
    mirror_ref: Mapped[str | None] = mapped_column(String(64), default=None)


class ClarifyReply(Base):
    """One reply to a gate that arrived on its channel. `sender` (principal, participant, automation), `option_id` and
    `match` are the harness's assertions; `text` is untrusted. Only a `principal` reply can answer the gate; a
    `participant` reply is kept and handed over beside the principal's, an `automation` reply is recorded and ignored
    (`formats.md` §5a). `(gate_id, ref)` is unique so polling the same comment twice records it once."""

    __tablename__ = "clarify_replies"
    __table_args__ = (UniqueConstraint("gate_id", "ref"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    gate_id: Mapped[int] = mapped_column(Integer, ForeignKey("clarify_gates.id", ondelete="CASCADE"), index=True)
    ref: Mapped[str] = mapped_column(String(64))
    author: Mapped[str] = mapped_column(String(200))
    sender: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    match: Mapped[str] = mapped_column(String(16))
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    option_id: Mapped[str | None] = mapped_column(String(32), default=None)
    acted_on: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # `ui` for an answer on the run page, else the channel type (`github_pr`).
    channel: Mapped[str] = mapped_column(String(16), default="github_pr", server_default="github_pr")
    # The channel message a run-page answer says it answers (`ReplyRequest.channel_message_ref`). Kept apart from `ref`,
    # which is this row's own key: a comment polled from that message has its own row under the same ref.
    in_reply_to: Mapped[str | None] = mapped_column(String(64), default=None)


class PrReview(Base):
    """One review of one pull request head (agent-design `spec/review.md`, GitHub as the provider).

    The unique key is the head SHA: a PR is reviewed once per head, a push makes a new row, and polling twice never
    reviews twice. `status` runs queued -> running -> done | failed, or ends early as skipped (a draft, a bot author, a
    fork), superseded (a newer head was pushed first) or stale (the head moved while the review ran, so nothing was
    posted)."""

    __tablename__ = "pr_reviews"
    __table_args__ = (UniqueConstraint("repo", "number", "head_sha"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    number: Mapped[int] = mapped_column(Integer)
    head_sha: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16))
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    updated: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    base_sha: Mapped[str] = mapped_column(String(40), default="")
    pipeline_run_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("pipeline_runs.id"), nullable=True, default=None
    )
    findings_total: Mapped[int] = mapped_column(Integer, default=0)
    findings_posted: Mapped[int] = mapped_column(Integer, default=0)
    github_review_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, default=None)
    detail: Mapped[str] = mapped_column(Text, default="")
    # When the PR's status comment last said what became of this head (a review's outcome, or why it is not reviewed): None until then, so a
    # poll that posts can say it once for a head that was skipped before the comment existed or in a dry run.
    noted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)


class PrReviewQueue(Base):
    """A pull request waiting to be reviewed (docs/review.md, "The review queue").

    One row per PR, never per head: the worker that takes it reviews whatever the head is then, so a push while it waits
    (or while it is being reviewed: `again`) costs nothing. The poll only adds rows; workers take them, oldest first, under a
    lease that lapses if the worker dies."""

    __tablename__ = "pr_review_queue"
    __table_args__ = (UniqueConstraint("repo", "number"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    number: Mapped[int] = mapped_column(Integer)
    enqueued: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | claimed
    reason: Mapped[str] = mapped_column(String(200), default="")  # why it was added (a new head, a retry, a mention)
    claimed_by: Mapped[str] = mapped_column(String(80), default="")
    claimed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    again: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # asked for again while claimed
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Parked for plan allowance: no worker takes it before this.
    not_before: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)


class PrReviewThread(Base):
    """One bot-authored inline review thread tracked across follow-up reviews of a pull request
    (agent-design `spec/review.md` §7 and §11d).

    Holds the GraphQL thread id (for resolution), the root REST comment id (for replies), a stable
    finding fingerprint (for deduplication when lines shift), and `standing_firm_count` so the harness
    enforces at most one standing-firm reply per thread across all sessions."""

    __tablename__ = "pr_review_threads"
    __table_args__ = (UniqueConstraint("repo", "number", "thread_id"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    number: Mapped[int] = mapped_column(Integer)
    thread_id: Mapped[str] = mapped_column(String(120))
    root_comment_id: Mapped[int] = mapped_column(BigInteger)
    at_sha: Mapped[str] = mapped_column(String(40))
    path: Mapped[str] = mapped_column(String(500))
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    updated: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    line: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    pr_review_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("pr_reviews.id"), nullable=True, default=None)
    fingerprint: Mapped[str] = mapped_column(String(64), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(24), default="open")
    standing_firm_count: Mapped[int] = mapped_column(Integer, default=0)


class PrReviewTrigger(Base):
    """One `@mention` comment on a pull request handled by the review bot (on-demand review or read-only Q&A).

    Keyed by `(repo, number, comment_kind, comment_id)` so polling never handles the same comment twice across
    GitHub's separate issue-comment and review-comment id namespaces."""

    __tablename__ = "pr_review_triggers"
    __table_args__ = (
        UniqueConstraint("repo", "number", "comment_kind", "comment_id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    number: Mapped[int] = mapped_column(Integer)
    comment_id: Mapped[int] = mapped_column(BigInteger)
    comment_kind: Mapped[str] = mapped_column(String(16))  # "issue" | "review"
    author: Mapped[str] = mapped_column(String(120))
    mode: Mapped[str] = mapped_column(String(16))  # "review" | "ask" | "ignored"
    status: Mapped[str] = mapped_column(String(16))  # "running" | "done" | "skipped" | "failed"
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    updated: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    run_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("runs.id"), nullable=True, default=None)
    reply_comment_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, default=None)
    detail: Mapped[str] = mapped_column(Text, default="")


class BenchRun(Base):
    """One judged ReviewBench run, imported from its folder (`review/bench_results.py`). The ratios are upstream's
    macro averages; `results_json` is its whole `results.json`."""

    __tablename__ = "bench_runs"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    agent: Mapped[str] = mapped_column(String(120))
    reviewer_model: Mapped[str] = mapped_column(String(200))
    judge_model: Mapped[str] = mapped_column(String(200))
    pr_count: Mapped[int] = mapped_column(Integer)
    grounded_precision: Mapped[float | None] = mapped_column(Float, nullable=True)
    grounded_recall: Mapped[float | None] = mapped_column(Float, nullable=True)
    augmented_precision: Mapped[float | None] = mapped_column(Float, nullable=True)
    augmented_recall: Mapped[float | None] = mapped_column(Float, nullable=True)
    candidate_count: Mapped[int] = mapped_column(Integer)
    golden_tp_count: Mapped[int] = mapped_column(Integer)
    matched_tp_count: Mapped[int] = mapped_column(Integer)
    novel_tp_count: Mapped[int] = mapped_column(Integer)
    reviewer_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    judge_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    time_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    note: Mapped[str] = mapped_column(Text)
    golden_hash: Mapped[str] = mapped_column(String(64))
    prs_hash: Mapped[str] = mapped_column(String(64))
    results_json: Mapped[str] = mapped_column(Text)
    judged: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))


class BenchPr(Base):
    """One PR of a benchmark run: its scores, the reviewer's findings and the known true findings."""

    __tablename__ = "bench_prs"
    __table_args__ = (UniqueConstraint("run_id", "pr_key"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    run_id: Mapped[int] = mapped_column(Integer, ForeignKey("bench_runs.id", ondelete="CASCADE"), index=True)
    pr_key: Mapped[str] = mapped_column(String(200))
    scores_json: Mapped[str] = mapped_column(Text)
    findings_json: Mapped[str] = mapped_column(Text)
    golden_json: Mapped[str] = mapped_column(Text)


class Spinoff(Base):
    """One proposal in a run's `Complete.report.spun_off`, and what the harness did with it (agent-design
    `orchestration.md` §6, `pipelines.md` §7f, `outputs.md` §7c). The run only ever proposes; this row is the harness's
    answer: `filed` (a child pipeline run exists, possibly waiting on a person) or `declined` with the cap or rule that
    stopped it. The gate fields are the `spinoff_approval` gate when the edge is declared with an approval, and stay
    empty for an `auto` edge. The proposal is frozen when filed, so the gate's digest covers it exactly."""

    __tablename__ = "spinoffs"
    __table_args__ = (
        UniqueConstraint("parent_run_id", "position"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    parent_run_id: Mapped[int] = mapped_column(Integer, ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)  # the entry's index in the report, so refiling is idempotent
    parent_pipeline_run_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("pipeline_runs.id"), nullable=True)
    relation: Mapped[str] = mapped_column(String(16))
    edge_id: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(200))
    rationale: Mapped[str] = mapped_column(Text)
    paths_json: Mapped[str] = mapped_column(Text)
    kinds_json: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16))  # filed | declined
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(64), default=None)  # why it was declined
    child_pipeline_run_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("pipeline_runs.id"), unique=True, nullable=True, default=None
    )
    # The `spinoff_approval` gate, when the edge asks a person.
    bound_digest: Mapped[str | None] = mapped_column(String(64), default=None)
    gate_state: Mapped[str | None] = mapped_column(String(16), default=None)  # open | resolved | expired | cancelled
    expires: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    decision: Mapped[str | None] = mapped_column(String(16), default=None)
    replied_by: Mapped[str | None] = mapped_column(String(32), default=None)
    resolved: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class RdPr(Base):
    """One pull request in the review data store (`reviewdata/`): what it was, and its preflight features.

    The store is the permanent record the review-configuration work learns from (agent-design Suite 3): every pull
    request our repositories have had, with every review comment any reviewer left on it. It is collected from GitHub
    by `strata-agent review-data collect` and kept current by the same command run on a timer. Nothing here is a
    review of ours: our own runs are in `rd_review_runs`, and our comments come in through `rd_items` like anyone's."""

    __tablename__ = "rd_prs"
    __table_args__ = (UniqueConstraint("repo", "number"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(120))
    author_is_bot: Mapped[bool] = mapped_column(Boolean)
    state: Mapped[str] = mapped_column(String(12))  # OPEN | CLOSED | MERGED
    draft: Mapped[bool] = mapped_column(Boolean)
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    head_sha: Mapped[str] = mapped_column(String(40))
    base_ref: Mapped[str] = mapped_column(String(200))
    additions: Mapped[int] = mapped_column(Integer)
    deletions: Mapped[int] = mapped_column(Integer)
    changed_files: Mapped[int] = mapped_column(Integer)
    commits: Mapped[int] = mapped_column(Integer)
    body_chars: Mapped[int] = mapped_column(Integer)
    labels_json: Mapped[str] = mapped_column(Text)
    features_json: Mapped[str] = mapped_column(Text)
    features_version: Mapped[str] = mapped_column(String(12))
    github_updated: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    collected: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    merged_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    closed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    truncated: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )  # a connection had over 100 nodes
    # Commits, checks, timeline and branch facts as read (`reviewdata/collect.py`), for the process features.
    process_json: Mapped[str] = mapped_column(Text, default="", server_default="")
    files_fetched: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )  # `rd_files` holds the patches


class RdItem(Base):
    """One thing a reviewer left on a pull request: an inline comment thread (its first comment), a review's own text,
    or a conversation comment. The reviewer is any login but the PR's author.

    `cls` says what the item is (`finding`, `no_issues`, `skipped`, `summary`, `praise`, `question`, `chatter`) and is
    set first by cheap rules and then by a model (`reviewdata/triage.py`); `severity`, `category` and `valid` come from
    the judge and only for findings. The outcome columns (`resolved`, `outdated`, `replies`, `author_replied`) are what
    happened to an inline thread afterwards, read from GitHub on every collection."""

    __tablename__ = "rd_items"
    __table_args__ = (
        UniqueConstraint("pr_id", "kind", "github_id"),
        Index("idx_items_github_review", "github_review_id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    pr_id: Mapped[int] = mapped_column(Integer, ForeignKey("rd_prs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(8))  # inline | review | comment
    github_id: Mapped[int] = mapped_column(BigInteger)
    reviewer: Mapped[str] = mapped_column(String(120), index=True)
    reviewer_is_bot: Mapped[bool] = mapped_column(Boolean)
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    body: Mapped[str] = mapped_column(Text)
    commit_sha: Mapped[str] = mapped_column(String(40), default="")
    path: Mapped[str] = mapped_column(String(500), default="")
    line: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    diff_hunk: Mapped[str] = mapped_column(Text, default="")
    review_state: Mapped[str] = mapped_column(String(24), default="")
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    outdated: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    replies: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    author_replied: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    cls: Mapped[str] = mapped_column(String(16), default="", server_default="", index=True)
    cls_by: Mapped[str] = mapped_column(String(60), default="")  # `rule:<name>` or the model that decided
    severity: Mapped[str] = mapped_column(String(12), default="")
    category: Mapped[str] = mapped_column(String(40), default="")
    valid: Mapped[str] = mapped_column(String(10), default="")  # yes | no | unclear
    judge_json: Mapped[str] = mapped_column(Text, default="")
    judged_by: Mapped[str] = mapped_column(String(60), default="")
    judged: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # GitHub's review id links two profiles' comments on the same head to the correct attempt.
    github_review_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, default=None)
    # Where the thread was left in the reviewed commit (`line` moves with later pushes), and on which side of the diff (LEFT: a removed line).
    original_line: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    original_start_line: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    anchor_side: Mapped[str] = mapped_column(String(8), default="", server_default="")
    # Whether the code changed between the reviewed commit and the merged head (`reviewdata/acted.py`): lines | symbol | none | unknown, and
    # the head it was compared with. Empty until the pull request has merged and been looked at.
    acted: Mapped[str] = mapped_column(String(8), default="", server_default="")
    acted_head: Mapped[str] = mapped_column(String(40), default="", server_default="")


class RdReviewRun(Base):
    """What one of our own reviews was configured as, what the pull request looked like beforehand and what it cost:
    one row per `pr_reviews` row that reached the model. The table the configuration selector learns from, together
    with `rd_items` for the outcome (which of the review's comments were resolved, answered or judged real)."""

    __tablename__ = "rd_review_runs"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    pr_review_id: Mapped[int] = mapped_column(Integer, ForeignKey("pr_reviews.id", ondelete="CASCADE"), unique=True)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    number: Mapped[int] = mapped_column(Integer)
    head_sha: Mapped[str] = mapped_column(String(40))
    config_id: Mapped[str] = mapped_column(String(200), index=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    config_json: Mapped[str] = mapped_column(Text)
    features_json: Mapped[str] = mapped_column(Text)
    features_version: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(16))
    findings_total: Mapped[int] = mapped_column(Integer)
    findings_posted: Mapped[int] = mapped_column(Integer)
    tokens_in: Mapped[int] = mapped_column(BigInteger)
    tokens_out: Mapped[int] = mapped_column(BigInteger)
    cache_read: Mapped[int] = mapped_column(BigInteger)
    turns: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[float] = mapped_column(Float)
    list_cost_usd: Mapped[float] = mapped_column(Float)
    seconds: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # The largest request the review sent (`engine.context_of`), and how often its history was compacted or its model switched up the ladder; None before the columns.
    peak_context: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    compactions: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    switches: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)


class RdSync(Base):
    """How far the collector has read each repository: pull requests updated at or before `through` are in the store."""

    __tablename__ = "rd_syncs"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    repo: Mapped[str] = mapped_column(String(200), unique=True)
    through: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    updated: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))


class RdFile(Base):
    """One changed file of a stored pull request, with its patch, so any later feature definition can be computed again
    without asking GitHub (`reviewdata/enrich.py`). GitHub leaves the patch out for a binary or very large file
    (`patch` empty, `patch_missing` true); a patch is cut at 200,000 characters."""

    __tablename__ = "rd_files"
    __table_args__ = (UniqueConstraint("pr_id", "path"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    pr_id: Mapped[int] = mapped_column(Integer, ForeignKey("rd_prs.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(16))
    additions: Mapped[int] = mapped_column(Integer)
    deletions: Mapped[int] = mapped_column(Integer)
    patch: Mapped[str] = mapped_column(Text, default="")
    patch_missing: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    previous_path: Mapped[str] = mapped_column(String(1000), default="")


class RdRepo(Base):
    """What a repository looked like when last read: size, languages, age, activity and which conventions it has (root
    files, instruction files, workflows). One row per repository, replaced on each read; `facts_json` keeps the whole
    answer so a later feature can come from it."""

    __tablename__ = "rd_repos"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    repo: Mapped[str] = mapped_column(String(200), unique=True)
    facts_json: Mapped[str] = mapped_column(Text)
    collected: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))


class RdReplay(Base):
    """One replay of a stored pull request under one review arm (`reviewdata/replay.py`): what the arm posted, what it cost
    and, once scored, how it did against the gold findings. One row per repository, pull request, arm and repeat; the row
    the selector experiment (`reviewdata/router.py`) learns from, so a replay is never lost with its result file."""

    __tablename__ = "rd_replays"
    __table_args__ = (UniqueConstraint("repo", "number", "arm", "repeat"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    number: Mapped[int] = mapped_column(Integer)
    arm: Mapped[str] = mapped_column(String(60), index=True)
    repeat: Mapped[int] = mapped_column(Integer)
    version: Mapped[str] = mapped_column(String(12))
    head_sha: Mapped[str] = mapped_column(String(40))
    arm_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12))  # done | skipped | failed
    detail: Mapped[str] = mapped_column(Text)
    findings_json: Mapped[str] = mapped_column(Text)
    usage_json: Mapped[str] = mapped_column(Text)
    started: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    score_json: Mapped[str] = mapped_column(Text, default="")  # the scorer's whole answer; empty until scored
    scored: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    scorer: Mapped[str] = mapped_column(String(60), default="")


class RdBlob(Base):
    """A large text kept once and referred to by its SHA-256 (`reviewdata/archive.py`): a system prompt, the first message of
    a review (the pull request as the reviewer saw it) or a whole conversation. Runs that used the same prompt share a row."""

    __tablename__ = "rd_blobs"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    sha: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(24))  # system_prompt | user_message | transcript
    text: Mapped[str] = mapped_column(Text)


class RdRun(Base):
    """The permanent record of one agent run that reviewed a pull request, wherever it ran: our service (`live`), a benchmark
    task (`bench`, in a scratch database) or a replay (`replay`). What it was given (model, budgets, prompts, the pull request
    at its head commit), what it said (outcome with every finding) and what it cost, so the run is never lost with its
    scratch database. `source_key` makes an import repeatable."""

    __tablename__ = "rd_runs"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    source_key: Mapped[str] = mapped_column(String(300), unique=True)
    kind: Mapped[str] = mapped_column(String(12), index=True)
    run_name: Mapped[str] = mapped_column(String(120), index=True)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    number: Mapped[int] = mapped_column(Integer)
    head_sha: Mapped[str] = mapped_column(String(40))
    stage_name: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(80))
    resolved_model: Mapped[str] = mapped_column(String(80))
    system_sha: Mapped[str] = mapped_column(String(64))
    user_sha: Mapped[str] = mapped_column(String(64))
    transcript_sha: Mapped[str] = mapped_column(String(64))
    spec_json: Mapped[str] = mapped_column(Text)  # the run's spec without the two large texts
    outcome_json: Mapped[str] = mapped_column(Text)  # status, summary, every finding, digest
    pipeline_json: Mapped[str] = mapped_column(
        Text
    )  # the pull request row's own input, result and settings known to the pipeline
    turns: Mapped[int] = mapped_column(Integer)
    tokens_in: Mapped[int] = mapped_column(BigInteger)
    tokens_out: Mapped[int] = mapped_column(BigInteger)
    cache_read: Mapped[int] = mapped_column(BigInteger)
    cache_write: Mapped[int] = mapped_column(BigInteger)
    cost_usd: Mapped[float] = mapped_column(Float)
    created: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    code_ref: Mapped[str] = mapped_column(String(40), default="")  # strata-agent commit that ran it, when known
    note: Mapped[str] = mapped_column(Text, default="")


class RdEmbedding(Base):
    """A vector kept from the review-technique studies (`reviewdata/hints.py`): the diff of a pull request (`kind` "diff": the
    normalised mean of its chunk vectors), its title and file list ("intent") or one gold finding ("finding", `ref` the
    `rd_items` id). Stored as little-endian float32 bytes so a later study reads them without asking the model service again."""

    __tablename__ = "rd_embeddings"
    __table_args__ = (UniqueConstraint("kind", "repo", "number", "ref", "model"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    kind: Mapped[str] = mapped_column(String(12))  # diff | intent | finding
    repo: Mapped[str] = mapped_column(String(200), index=True)
    number: Mapped[int] = mapped_column(Integer)
    ref: Mapped[str] = mapped_column(String(40))  # "" for a pull request, the item id for a finding
    model: Mapped[str] = mapped_column(String(60))
    dim: Mapped[int] = mapped_column(Integer)
    vector: Mapped[bytes] = mapped_column(LargeBinary)


class RdHint(Base):
    """The hint a replay arm showed the reviewer for one pull request (`reviewdata/hints.py`): what reviewers said on earlier
    pull requests of the repository (`kind` "similar") or the rules written from their recurring findings ("themes"). Kept
    with the replays so a result can be read next to the text it was made with; `sha` is the identity `rd_replays` records."""

    __tablename__ = "rd_hints"
    __table_args__ = (UniqueConstraint("repo", "number", "kind"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    number: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(12))
    sha: Mapped[str] = mapped_column(String(12))
    text: Mapped[str] = mapped_column(Text)


class RdAnalysis(Base):
    """The output of one analysis of the review data (a router run, a feature audit, a repeat study, a paired comparison):
    the command and its parameters, the report it printed and, when the analysis made one, its numbers as JSON. Added
    to, never rewritten: a rerun is a new row (`name` is unique), so the studies stay comparable."""

    __tablename__ = "rd_analyses"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    kind: Mapped[str] = mapped_column(String(24), index=True)  # router | feature-audit | repeat-study | hints | other
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    params_json: Mapped[str] = mapped_column(Text)
    report: Mapped[str] = mapped_column(Text)
    result_json: Mapped[str] = mapped_column(Text, default="")


class AuthoringRun(Base):
    """One authoring run of any kind (docs/authoring.md): the brief, the models and how it ended."""

    __tablename__ = "authoring_runs"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    kind: Mapped[str] = mapped_column(String(64), index=True)
    brief_sha256: Mapped[str] = mapped_column(String(64), index=True)
    brief_json: Mapped[str] = mapped_column(Text)
    models_json: Mapped[str] = mapped_column(Text)
    judgement_mode: Mapped[str] = mapped_column(String(16))
    run_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("runs.id"), nullable=True, index=True, default=None)
    status: Mapped[str] = mapped_column(String(32), default="finished")
    passed_candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    # Why a run that is not `done` ended (authoring/endings.py), and whose word it is: harness, author or backfill.
    ending_reason: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    ending_reason_by: Mapped[str | None] = mapped_column(String(16), nullable=True, default=None)
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )


class AuthoringCandidate(Base):
    """One version of the artifact a run made: its parent, the patch that made it and where it came from."""

    __tablename__ = "authoring_candidates"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    authoring_run_id: Mapped[int] = mapped_column(Integer, ForeignKey("authoring_runs.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    parent_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    artifact_sha256: Mapped[str] = mapped_column(String(64))
    artifact_json: Mapped[str] = mapped_column(Text)
    patch_json: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    produced_by: Mapped[str] = mapped_column(String(32), default="author_write")  # author_write, author_patch, revert
    code_problems: Mapped[int] = mapped_column(Integer, default=0)
    passed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class AuthoringReading(Base):
    """One reader's verdict on one exact candidate (a rescore reuses it)."""

    __tablename__ = "authoring_readings"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    candidate_id: Mapped[int] = mapped_column(Integer, ForeignKey("authoring_candidates.id"), index=True)
    reader: Mapped[str] = mapped_column(String(64))
    ok: Mapped[bool] = mapped_column(Boolean)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True, default=None)
    detail_json: Mapped[str] = mapped_column(Text, default="{}")


class AuthoringScore(Base):
    """A number a candidate is ranked by: computed by code or judged by a reader."""

    __tablename__ = "authoring_scores"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    candidate_id: Mapped[int] = mapped_column(Integer, ForeignKey("authoring_candidates.id"), index=True)
    category: Mapped[str] = mapped_column(String(64))
    value: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(16), default="computed")  # computed or judged


class AuthoringChoice(Base):
    """The candidate proposed for a run (best total) and the one a person chose, with what adopting it did."""

    __tablename__ = "authoring_choices"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    authoring_run_id: Mapped[int] = mapped_column(Integer, ForeignKey("authoring_runs.id"), index=True)
    proposed_candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    chosen_candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    chosen_by: Mapped[str] = mapped_column(String(120), default="")
    adoption: Mapped[str] = mapped_column(Text, default="")
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )


class AuthoringVerdict(Base):
    """What a person made of an authored version (`authoring/verdicts.py`). Rows are only added; the newest one of a run stands."""

    __tablename__ = "authoring_verdicts"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    authoring_run_id: Mapped[int] = mapped_column(Integer, ForeignKey("authoring_runs.id"), index=True)
    candidate_id: Mapped[int] = mapped_column(Integer, ForeignKey("authoring_candidates.id"))
    verdict: Mapped[str] = mapped_column(String(16))  # approved, edited, rejected
    reason: Mapped[str] = mapped_column(String(32), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    final_text: Mapped[str] = mapped_column(Text, default="")  # an edited version as it was used
    source: Mapped[str] = mapped_column(String(16), default="app")  # app, flashtap, etch
    request_id: Mapped[str] = mapped_column(
        String(64), default=""
    )  # the sender's id for this decision, so a late retry is known
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )


class EtchRequest(Base):
    """One Etch drawing request: immutable once accepted, with the authoring run that is drawing it.

    The idempotency key is global and its digest stops a reuse from changing the picture. Only the run it points
    at, its attempt count and the delivery bookkeeping change. Status is read from that run, never stored.
    """

    __tablename__ = "etch_requests"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy reads it from the class

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    uuid: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    target: Mapped[str] = mapped_column(String(200))
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    request_digest: Mapped[str] = mapped_column(String(64))
    request_json: Mapped[str] = mapped_column(Text)
    authoring_kind: Mapped[str] = mapped_column(String(40))
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    updated: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    authoring_run_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("authoring_runs.id", ondelete="RESTRICT"), nullable=True, default=None
    )
    previous_authoring_runs_json: Mapped[str] = mapped_column(Text, default="[]")
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    cancelled_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    consumed_by: Mapped[str] = mapped_column(String(200), default="")
    consumed_sha256: Mapped[str] = mapped_column(String(64), default="")
    consumed_candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    consumed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)


class RoundTriageVerdict(Base):
    """Structured Stage 2 triage verdict for one Flashtap `(template_id, version, content_hash)` revision."""

    __tablename__ = "round_triage_verdicts"
    __table_args__ = (
        UniqueConstraint("template_id", "version", "content_hash"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    template_id: Mapped[str] = mapped_column(String(120), index=True)
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    verdict: Mapped[str] = mapped_column(String(24), index=True)
    band: Mapped[str] = mapped_column(String(16), default="")
    template_status: Mapped[str] = mapped_column(String(16), default="draft")
    perfect_review: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    verify_errors: Mapped[int] = mapped_column(Integer, default=0)
    verify_warnings: Mapped[int] = mapped_column(Integer, default=0)
    render_defects: Mapped[int] = mapped_column(Integer, default=0)
    review_findings: Mapped[int] = mapped_column(Integer, default=0)
    sanity_ok: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    sanity_problems: Mapped[int] = mapped_column(Integer, default=0)
    model_families_json: Mapped[str] = mapped_column(Text, default="[]")
    findings_json: Mapped[str] = mapped_column(Text, default="[]")
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    review_run_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    refinement_run_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("runs.id", ondelete="SET NULL"), nullable=True, default=None
    )
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )
    updated: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )


class GithubUsage(Base):
    """What went through the GitHub gateway, by hour, caller and route (`githubgateway/usage.py`)."""

    __tablename__ = "github_usage"
    __table_args__ = (UniqueConstraint("hour", "caller", "resource", "route"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    hour: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    caller: Mapped[str] = mapped_column(String(200))
    resource: Mapped[str] = mapped_column(String(40))
    route: Mapped[str] = mapped_column(String(200))
    requests: Mapped[int] = mapped_column(Integer)
    cached: Mapped[int] = mapped_column(Integer)
    refused: Mapped[int] = mapped_column(Integer)
    cost: Mapped[int] = mapped_column(Integer)


class ClientEvent(Base):
    """One fault browsers report (`clientevents`): a row per app and fingerprint, counted across devices and days."""

    __tablename__ = "client_events"
    __table_args__ = (UniqueConstraint("app", "fingerprint"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
    app: Mapped[str] = mapped_column(String(60))
    fingerprint: Mapped[str] = mapped_column(String(700))
    kind: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(String(600))
    count: Mapped[int] = mapped_column(Integer)
    first_seen: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), index=True)
    version: Mapped[str | None] = mapped_column(String(60))
    agent: Mapped[str] = mapped_column(String(300))
    sample_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="open")


class ClientEventBatch(Base):
    """A batch already counted: a browser sends one again until it is told it was taken."""

    __tablename__ = "client_event_batches"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    received: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), index=True)
