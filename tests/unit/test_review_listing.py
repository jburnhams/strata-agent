import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from strata_python.contracts import Page

from strataagent.models import AgentRun, PipelineRun, PrReview
from strataagent.review import listing

NOW = datetime.datetime(2026, 12, 12, 12, 0, tzinfo=datetime.UTC)


def add_review(
    s: Session,
    repo: str,
    number: int,
    status: str,
    *,
    minutes: int = 0,
    findings: int = 0,
    posted: int = 0,
    detail: str = "",
    cost: tuple[float, float | None] | None = None,
) -> PrReview:
    pipeline_id = None
    if cost is not None:
        run = PipelineRun(
            pipeline_name="review",
            status="done",
            current_stage=0,
            state_json="{}",
            input_json="{}",
            output_json="{}",
            created=NOW,
            updated=NOW,
        )
        s.add(run)
        s.commit()
        pipeline_id = run.id
        s.add(
            AgentRun(
                template_name="t", template_version=1, status="done", priority="high", model="m", spec_json="{}", state_json="{}",
                pipeline_run_id=pipeline_id, cost_usd=cost[0], list_cost_usd=cost[1], turns=3, resolved_model=None,
                pending_llm_job_id=None, parent_run_id=None, stage_name=None,
            )
        )  # fmt: skip
    when = NOW + datetime.timedelta(minutes=minutes)
    row = PrReview(
        repo=repo, number=number, head_sha=f"{number:040d}", status=status, created=when, updated=when, findings_total=findings,
        findings_posted=posted, detail=detail, pipeline_run_id=pipeline_id, github_review_id=900 + number if posted else None,
    )  # fmt: skip
    s.add(row)
    s.commit()
    return row


@pytest.fixture
def reviews(db_session: Session) -> Session:
    add_review(db_session, "me/app", 1, "done", minutes=1, findings=3, posted=2, detail="posted", cost=(0.0, 0.04))
    add_review(db_session, "me/app", 2, "skipped", minutes=2, detail="a draft")
    add_review(db_session, "me/lib", 3, "done", minutes=3, findings=0, detail="clean", cost=(0.01, None))
    add_review(db_session, "me/lib", 4, "failed", minutes=4, detail="infra_failure: GitHub 500")
    add_review(
        db_session, "me/app", 5, "replaced", minutes=5, detail="replaced; head x"
    )  # an attempt a later row took over
    return db_session


def numbers(page: Page[listing.ReviewItem]) -> list[int]:
    return [i.number for i in page.items]


def test_newest_first_by_default_and_attempts_taken_over_are_left_out(reviews: Session) -> None:
    page = listing.list_reviews(reviews)
    assert numbers(page) == [4, 3, 2, 1]
    assert page.total == 4
    assert numbers(listing.list_reviews(reviews, status="replaced")) == [5]  # shown when asked for


def test_filters_narrow_the_list(reviews: Session) -> None:
    assert numbers(listing.list_reviews(reviews, repo="me/app")) == [2, 1]  # an exact owner/name
    assert numbers(listing.list_reviews(reviews, repo="lib")) == [4, 3]  # part of a name
    assert numbers(listing.list_reviews(reviews, status="done")) == [3, 1]
    assert numbers(listing.list_reviews(reviews, number=2)) == [2]
    assert numbers(listing.list_reviews(reviews, q="draft")) == [2]
    assert numbers(listing.list_reviews(reviews, q="0000000000000000000000000000000000000003")) == [3]  # a head
    assert listing.list_reviews(reviews, repo="nothing").items == []


@pytest.mark.parametrize(
    ("sort", "order", "expected"),
    [
        ("updated", "asc", [1, 2, 3, 4]),
        ("number", "desc", [4, 3, 2, 1]),
        ("repo", "asc", [1, 2, 3, 4]),  # me/app, then me/lib; a tie goes the way the sort does (oldest first)
        ("findings", "desc", [1, 4, 3, 2]),
        ("posted", "desc", [1, 4, 3, 2]),
        ("status", "asc", [1, 3, 4, 2]),  # done, done, failed, skipped
        (
            "cost",
            "desc",
            [1, 3, 4, 2],
        ),  # the list cost: 0.04, 0.01 (an older run counts what it was charged), then none
    ],
)
def test_sorting_by_each_column(
    reviews: Session, sort: listing.SortKey, order: listing.Order, expected: list[int]
) -> None:
    assert numbers(listing.list_reviews(reviews, sort=sort, order=order)) == expected


@pytest.mark.parametrize(
    ("sort", "order"), [("updated", "desc"), ("repo", "asc"), ("findings", "desc"), ("cost", "desc"), ("status", "asc")]
)
def test_paging_walks_the_whole_list_once_in_the_same_order_whatever_the_sort(
    reviews: Session, sort: listing.SortKey, order: listing.Order
) -> None:
    whole = numbers(listing.list_reviews(reviews, sort=sort, order=order, limit=50))
    walked: list[int] = []
    cursor = None
    for _ in range(10):
        page = listing.list_reviews(reviews, sort=sort, order=order, limit=1, after=cursor)
        walked += numbers(page)
        cursor = page.next
        if cursor is None:
            break
    assert walked == whole
    assert len(set(walked)) == len(walked) == 4


def test_a_row_added_while_paging_does_not_repeat_or_skip_one(reviews: Session) -> None:
    first = listing.list_reviews(reviews, limit=2)
    assert numbers(first) == [4, 3]
    add_review(
        reviews, "me/new", 9, "done", minutes=30
    )  # newer than everything: a page after the cursor does not see it
    second = listing.list_reviews(reviews, limit=2, after=first.next)
    assert numbers(second) == [2, 1]
    assert second.next is None


def test_an_item_carries_its_links_and_what_it_cost(reviews: Session) -> None:
    by_number = {i.number: i for i in listing.list_reviews(reviews).items}
    done = by_number[1]
    assert done.pull_url == "https://github.com/me/app/pull/1"
    assert done.review_url == "https://github.com/me/app/pull/1#pullrequestreview-901"
    assert (done.cost_usd, done.list_cost_usd, done.turns) == (0.0, 0.04, 3)
    assert done.run_id is not None
    assert (by_number[3].cost_usd, by_number[3].list_cost_usd) == (0.01, 0.01)
    assert (by_number[2].run_id, by_number[2].review_url, by_number[2].cost_usd) == (None, None, 0.0)


def test_the_summary_counts_by_status_and_lists_the_repositories(reviews: Session) -> None:
    summary = listing.summarise(reviews)
    assert summary.total == 4
    assert {s.status: s.count for s in summary.by_status} == {"done": 2, "skipped": 1, "failed": 1}
    assert {r.repo: r.count for r in summary.repos} == {"me/app": 2, "me/lib": 2}
    narrowed = listing.summarise(reviews, repo="me/lib")
    assert narrowed.total == 2
    assert len(narrowed.repos) == 2  # the repositories to choose from do not shrink with the choice


def test_the_api_serves_the_list_and_refuses_a_bad_cursor(client: TestClient) -> None:
    from strata_python.db.web import database

    with Session(database(client.app).engine()) as own:  # the app's own database, not the fixture's
        add_review(own, "me/app", 1, "done", findings=1, posted=1)
    body = client.get("/api/reviews", params={"sort": "repo", "limit": 5}).json()
    assert [i["number"] for i in body["items"]] == [1]
    assert body["total"] == 1
    assert client.get("/api/reviews", params={"after": "nonsense"}).status_code == 400
    assert client.get("/api/reviews", params={"sort": "nope"}).status_code == 422
    assert client.get("/api/reviews/summary").json()["total"] == 1


def test_wildcards_in_a_search_are_text_not_patterns(reviews: Session) -> None:
    assert listing.list_reviews(reviews, q="%").items == []  # no reason, repository or commit contains a percent sign
    assert listing.list_reviews(reviews, repo="_").items == []
    assert numbers(listing.list_reviews(reviews, q="infra_failure")) == [
        4
    ]  # an underscore that is in the text still matches


def test_times_without_a_zone_are_sent_as_utc() -> None:
    naive = datetime.datetime(2026, 12, 12, 12, 0)
    assert listing._utc(naive) == naive.replace(tzinfo=datetime.UTC)  # type: ignore[comparison-overlap]
    assert listing._utc(NOW) is NOW
    assert listing._utc(None) is None


def test_a_failed_review_can_be_asked_for_again_and_the_poller_takes_it_at_once(reviews: Session) -> None:
    from sqlalchemy import select

    from strataagent.review import dispatcher

    failed = next(i for i in listing.list_reviews(reviews).items if i.status == "failed")
    item = listing.request_retry(reviews, failed.id)
    assert item.id == failed.id
    assert item.detail.startswith(dispatcher.REQUESTED)
    row = reviews.scalars(select(PrReview).where(PrReview.id == failed.id)).one()
    assert dispatcher._retry_infrastructure(reviews, row)  # no five-minute wait, no limit of three
    listing.request_retry(reviews, failed.id)  # asking twice does not pile up the text
    assert row.detail.count(dispatcher.REQUESTED) == 1
    done = next(i for i in listing.list_reviews(reviews).items if i.status == "done")
    with pytest.raises(listing.RetryRefused):
        listing.request_retry(reviews, done.id)
    with pytest.raises(LookupError):
        listing.request_retry(reviews, 99999)


def test_the_api_retries_a_failed_review_and_says_why_it_cannot(client: TestClient) -> None:
    from strata_python.db.web import database

    with Session(database(client.app).engine()) as own:
        failed = add_review(own, "me/app", 1, "failed", detail="infra_failure: down")
        done = add_review(own, "me/app", 2, "done")
        failed_id, done_id = failed.id, done.id
    ok = client.post(f"/api/reviews/{failed_id}/retry")
    assert ok.status_code == 200
    assert ok.json()["detail"].startswith("requested:")
    assert client.post(f"/api/reviews/{done_id}/retry").status_code == 409
    assert client.post("/api/reviews/99999/retry").status_code == 404
