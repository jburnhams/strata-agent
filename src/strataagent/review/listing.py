"""The list of reviews the poller has made or skipped: what the Reviews page and `GET /api/reviews` read.

One row per PR head (`pr_reviews`), with what the review cost summed from its agent runs. Filters narrow it, `sort` and `order` arrange it, and
`paging.keyset_page` pages it (the shared `Page` shape)."""

import datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel, Page

from strataagent.models import AgentRun, PrReview
from strataagent.paging import keyset_page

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


def _costs() -> Any:
    """Per pipeline run: the review's agent runs summed (a subquery the list joins on)."""
    return (
        select(
            AgentRun.pipeline_run_id.label("pipeline_run_id"),
            func.min(AgentRun.id).label("run_id"),
            func.sum(AgentRun.turns).label("turns"),
            func.sum(AgentRun.cost_usd).label("cost"),
            func.sum(func.coalesce(AgentRun.list_cost_usd, AgentRun.cost_usd)).label("list_cost"),
        )
        .where(AgentRun.pipeline_run_id.is_not(None))
        .group_by(AgentRun.pipeline_run_id)
        .subquery()
    )


def _filters(
    *, repo: str | None, status: str | None, number: int | None, q: str | None, noted: bool | None = None
) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = []
    if repo:
        where.append(PrReview.repo == repo if "/" in repo else PrReview.repo.ilike(f"%{repo}%"))
    if status:
        where.append(PrReview.status == status)
    else:
        where.append(PrReview.status.not_in(_HIDDEN_BY_DEFAULT))
    if number is not None:
        where.append(PrReview.number == number)
    if q:
        like = f"%{q}%"
        where.append(or_(PrReview.repo.ilike(like), PrReview.detail.ilike(like), PrReview.head_sha.ilike(f"{q}%")))
    if noted is not None:
        where.append(PrReview.noted_at.is_not(None) if noted else PrReview.noted_at.is_(None))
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
        created=r.created,
        updated=r.updated,
        noted_at=r.noted_at,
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
) -> Page[ReviewItem]:
    """One page of reviews, filtered and sorted. `repo` is an exact `owner/name` or, without a slash, part of one."""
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
    where = _filters(repo=repo, status=status, number=number, q=q)
    base = (
        select(PrReview, costs.c.run_id, costs.c.turns, costs.c.cost, costs.c.list_cost)
        .outerjoin(costs, costs.c.pipeline_run_id == PrReview.pipeline_run_id)
        .where(and_(*where))
    )
    total = s.scalar(select(func.count()).select_from(PrReview).where(and_(*where))) or 0
    return keyset_page(
        s,
        base,
        sort=columns[sort],
        row_id=PrReview.id,
        descending=order == "desc",
        after=after,
        limit=limit,
        make=_item,
        sort_value=lambda it: _sort_value(it, sort),
        id_of=lambda it: it.id,
        total=int(total),
    )


def _sort_value(item: ReviewItem, sort: str) -> Any:
    return {
        "updated": item.updated,
        "created": item.created,
        "repo": item.repo,
        "number": item.number,
        "status": item.status,
        "findings": item.findings_total,
        "posted": item.findings_posted,
        "cost": item.list_cost_usd,
    }[sort]


def summarise(s: Session, *, repo: str | None = None, number: int | None = None, q: str | None = None) -> ReviewSummary:
    """The counts the filter bar shows: by status under the repo, number and text filters, and the repositories (under the same ones, with
    the status filter left out so a status can be switched without losing the list of repositories)."""
    where = _filters(repo=repo, status=None, number=number, q=q)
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
