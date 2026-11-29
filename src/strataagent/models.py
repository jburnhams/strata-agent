"""The app's records: SQLAlchemy models, migrated by Alembic (`src/strataagent/migrations/`, declared in
`src/strataagent/strata-db.toml`).

Each model change comes with a reviewed revision: `uv run strata-db revision -m "..."` writes it from the difference
between these models and the migrations, and `uv run strata-db check` (CI) fails when they disagree. Models stay
portable (generic types) so the same code runs on the local SQLite fallback and on the shared Postgres."""

import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, MetaData, String, Text, UniqueConstraint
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
    pipeline_name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(32))
    current_stage: Mapped[int] = mapped_column(Integer)
    input_json: Mapped[str] = mapped_column(Text)
    state_json: Mapped[str] = mapped_column(Text)
    output_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))
    updated: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True))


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
    outcome_json: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )
    updated: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )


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
