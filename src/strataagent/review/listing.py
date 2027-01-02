"""The list of reviews the poller has made or skipped: what the Reviews page and `GET /api/reviews` read.

One row per PR head (`pr_reviews`), with what the review cost summed from its agent runs. Filters narrow it, `sort` and `order` arrange it, and
`strata_python.db.keyset` pages it (the shared `Page` shape, an id-only cursor)."""

import datetime
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import ColumnElement, and_, case, func, or_, select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel, Page
from strata_python.db import keyset

from strataagent.models import AgentRun, PrReview
from strataagent.review.friction import Friction, friction_by_pipeline

SortKey = Literal["updated", "created", "repo", "number", "status", "findings", "posted", "cost"]
Order = Literal["asc", "desc"]

# `replaced` and `superseded` rows are attempts a later row took over: the list shows them only when asked for by status.
_HIDDEN_BY_DEFAULT = ("replaced", "superseded")


class ReviewItem(ApiModel):
    """One reviewed (or skipped) PR head."""

    id: int
    repo: str
    number: int
    head_sha: str
    status: str
    detail: str
    findings_total: int
    findings_posted: int
    pull_url: str
    review_url: str | None = None
    pipeline_run_id: int | None = None
    run_id: int | None = None  # the review agent's first run: its page has the transcript
    turns: int = 0
    cost_usd: float = 0.0
    list_cost_usd: float = 0.0
    effective_cost_usd: float | None = None  # what was paid, plans counted at their value; None while not known
    friction: Friction = Field(default_factory=Friction)  # errors and retries of the review's runs (review/friction.py)
    created: datetime.datetime
    updated: datetime.datetime
    noted_at: datetime.datetime | None = None


class StatusCount(ApiModel):
    status: str
    count: int


class RepoCount(ApiModel):
    repo: str
    count: int


class ReviewSummary(ApiModel):
    """What the filters leave: how many, by status, and the repositories to choose from."""

    total: int
    by_status: list[StatusCount]
    repos: list[RepoCount]


def total_effective_cost() -> Any:
    """What agent runs were worth in money paid, summed; null where any run that used a model has no figure."""
    unknown = and_(AgentRun.tokens_in + AgentRun.tokens_out > 0, AgentRun.effective_cost_usd.is_(None))
    return case((func.sum(case((unknown, 1), else_=0)) == 0, func.sum(AgentRun.effective_cost_usd)))


def _costs() -> Any:
    """Per pipeline run: the review's agent runs summed (a subquery the list joins on)."""
    return (
        select(
            AgentRun.pipeline_run_id.label("pipeline_run_id"),
            func.min(AgentRun.id).label("run_id"),
            func.sum(AgentRun.turns).label("turns"),
            func.sum(AgentRun.cost_usd).label("cost"),
            func.sum(func.coalesce(AgentRun.list_cost_usd, AgentRun.cost_usd)).label("list_cost"),
            total_effective_cost().label("effective_cost"),
        )
        .where(AgentRun.pipeline_run_id.is_not(None))
        .group_by(AgentRun.pipeline_run_id)
        .subquery()
    )


def _like(text: str) -> str:
    """`text` as the literal middle of a LIKE pattern: `%`, `_` and the escape itself in a person's search are not wildcards."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _utc(when: datetime.datetime | None) -> datetime.datetime | None:
    """A time as UTC: SQLite hands back the zone-less value it stored, which the API would send as if it were local."""
    return when if when is None or when.tzinfo else when.replace(tzinfo=datetime.UTC)


def _filters(
    *, repo: str | None, status: str | None, number: int | None, q: str | None, ids: set[int] | None = None
) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = []
    if ids is not None:
        where.append(PrReview.id.in_(ids))
    if repo:
        where.append(PrReview.repo == repo if "/" in repo else PrReview.repo.ilike(f"%{_like(repo)}%", escape="\\"))
    if status:
        where.append(PrReview.status == status)
    else:
        where.append(PrReview.status.not_in(_HIDDEN_BY_DEFAULT))
    if number is not None:
        where.append(PrReview.number == number)
    if q:
        like = _like(q)
        where.append(
            or_(
                PrReview.repo.ilike(f"%{like}%", escape="\\"),
                PrReview.detail.ilike(f"%{like}%", escape="\\"),
                PrReview.head_sha.ilike(f"{like}%", escape="\\"),
            )
        )
    return where


def _item(row: Any) -> ReviewItem:
    r: PrReview = row[0]
    pull = f"https://github.com/{r.repo}/pull/{r.number}"
    return ReviewItem(
        id=r.id,
        repo=r.repo,
        number=r.number,
        head_sha=r.head_sha[:40],
        status=r.status,
        detail=r.detail[:300],
        findings_total=r.findings_total,
        findings_posted=r.findings_posted,
        pull_url=pull,
        review_url=f"{pull}#pullrequestreview-{r.github_review_id}" if r.github_review_id else None,
        pipeline_run_id=r.pipeline_run_id,
        run_id=row.run_id,
        turns=int(row.turns or 0),
        cost_usd=round(float(row.cost or 0.0), 6),
        list_cost_usd=round(float(row.list_cost or 0.0), 6),
        effective_cost_usd=None if row.effective_cost is None else round(float(row.effective_cost), 6),
        created=_utc(r.created) or r.created,
        updated=_utc(r.updated) or r.updated,
        noted_at=_utc(r.noted_at),
    )


def list_reviews(
    s: Session,
    *,
    repo: str | None = None,
    status: str | None = None,
    number: int | None = None,
    q: str | None = None,
    sort: SortKey = "updated",
    order: Order = "desc",
    after: str | None = None,
    limit: int = 50,
    ids: set[int] | None = None,
) -> Page[ReviewItem]:
    """One page of reviews, filtered and sorted. `repo` is an exact `owner/name` or, without a slash, part of one; `ids` limits the list to
    those reviews (the ones of one configuration, `reviewdata/compare.py`)."""
    costs = _costs()
    columns: dict[str, Any] = {
        "updated": PrReview.updated,
        "created": PrReview.created,
        "repo": PrReview.repo,
        "number": PrReview.number,
        "status": PrReview.status,
        "findings": PrReview.findings_total,
        "posted": PrReview.findings_posted,
        "cost": func.coalesce(costs.c.list_cost, 0.0),
    }
    where = _filters(repo=repo, status=status, number=number, q=q, ids=ids)
    base = (
        select(PrReview, costs.c.run_id, costs.c.turns, costs.c.cost, costs.c.list_cost, costs.c.effective_cost)
        .outerjoin(costs, costs.c.pipeline_run_id == PrReview.pipeline_run_id)
        .where(and_(*where))
    )
    total = s.scalar(select(func.count()).select_from(PrReview).where(and_(*where))) or 0
    page = keyset.page(
        s,
        base,
        key=columns[sort],
        id_col=PrReview.id.expression,
        descending=order == "desc",
        cursor=after,
        limit=limit,
        make=_item,
        id_of=lambda it: it.id,
        source=PrReview.__table__.outerjoin(
            costs, costs.c.pipeline_run_id == PrReview.pipeline_run_id
        ),  # the cost key is read through the join
        total=int(total),
    )
    counted = friction_by_pipeline(s, [it.pipeline_run_id for it in page.items if it.pipeline_run_id is not None])
    for it in page.items:
        if it.pipeline_run_id in counted:
            it.friction = counted[it.pipeline_run_id]
    return page


class RetryRefused(ValueError):
    """The review cannot be retried (`status` is why): only a failed review can."""


def request_retry(s: Session, review_id: int) -> ReviewItem:
    """Ask for a failed review to be run again: marks the row so the next poll pass takes it (from where it failed). Raises LookupError for no such
    review and `RetryRefused` for one that did not fail."""
    from strataagent.review.dispatcher import REQUESTED

    row = s.get(PrReview, review_id)
    if row is None:
        raise LookupError(f"no review {review_id}")
    if row.status != "failed":
        raise RetryRefused(f"review {review_id} is {row.status}: only a failed review can be retried")
    if not row.detail.startswith(REQUESTED):
        row.detail = f"{REQUESTED} retry asked for on the Reviews page; it failed with: {row.detail}"[:480]
        s.commit()
    items = list_reviews(s, number=row.number, repo=row.repo, status="failed", limit=200).items
    return next(i for i in items if i.id == review_id)


def summarise(
    s: Session, *, repo: str | None = None, number: int | None = None, q: str | None = None, ids: set[int] | None = None
) -> ReviewSummary:
    """The counts the filter bar shows: by status under the repo, number and text filters, and every repository with its count (none of the
    filters applied, so a repository can be chosen whatever is typed in the search box)."""
    where = _filters(repo=repo, status=None, number=number, q=q, ids=ids)
    by_status = s.execute(
        select(PrReview.status, func.count())
        .where(and_(*where))
        .group_by(PrReview.status)
        .order_by(func.count().desc())
    ).all()
    repos = s.execute(
        select(PrReview.repo, func.count())
        .where(and_(*_filters(repo=None, status=None, number=None, q=None)))
        .group_by(PrReview.repo)
        .order_by(PrReview.repo)
    ).all()
    return ReviewSummary(
        total=sum(int(n) for _, n in by_status),
        by_status=[StatusCount(status=st, count=int(n)) for st, n in by_status],
        repos=[RepoCount(repo=r, count=int(n)) for r, n in repos],
    )
