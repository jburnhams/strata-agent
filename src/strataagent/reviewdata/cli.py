"""`strata-agent review-data`: collect, screen and judge reviews of our pull requests; show what the store holds."""

import argparse
import json
import sys
from typing import Any

from sqlalchemy import case, func, select

from strataagent import db, llm, settings
from strataagent.models import RdItem, RdPr, RdReviewRun
from strataagent.review.github import ReviewGitHub
from strataagent.reviewdata import collect, enrich, golden, triage
from strataagent.reviewdata.features import as_dict

# Left out of the default repository list: a repository whose pull requests are not ours to learn from.
DEFAULT_REPOS = ["jburnhams/*", "-jburnhams/teleport-contest"]


# GitHub's hourly GraphQL allowance is shared with the review pipeline and the poller. A run leaves `RESERVE` points untouched
# and spends at most `SPEND` points a stage (collect, patch fetch); what it did not finish waits for the next run: a repository
# stopped early has no watermark, so it is walked again, and a pull request without patches is fetched next time.
RESERVE = 1500
SPEND = 2000
_SEEN: dict[int, int] = {}  # client -> allowance at its first look, to measure what a stage spent


def budget_left(gh: ReviewGitHub, spend: int = SPEND) -> bool:
    """True while the token has more than `RESERVE` GraphQL points and this stage has spent less than `spend` (0: no cap);
    `GET /rate_limit` costs none. An unreadable allowance counts as yes."""
    try:
        data = as_dict(gh._get_json("/rate_limit"))  # pyright: ignore[reportPrivateUsage]
        left = as_dict(as_dict(data.get("resources")).get("graphql")).get("remaining")
    except Exception:
        return True
    if not isinstance(left, int):
        return True
    top = _SEEN[id(gh)] = max(
        _SEEN.get(id(gh), left), left
    )  # the allowance when this client first looked (a reset raises it)
    return left > RESERVE and (spend <= 0 or top - left < spend)


def rate_limited(e: Exception) -> bool:
    return "RATE_LIMIT" in str(e).upper()


def repos_for(gh: ReviewGitHub, given: list[str] | None) -> list[str]:
    """The repositories to collect: `--repo`, else the `review_repos` setting, else everything the account owns. `owner/*`
    keeps archived repositories (their reviews are history, unlike the poller's wish to review them) and drops forks
    (a fork's pull requests are someone else's); `-owner/name` takes one out."""
    want = given or settings.review_repos() or DEFAULT_REPOS
    skip = {r[1:].lower() for r in want if r.startswith("-")}
    owners = {r[:-2].lower() for r in want if r.endswith("/*")}
    out = [r for r in want if not r.startswith("-") and not r.endswith("/*")]
    if owners:
        rows = sorted(gh.owned_repos(), key=lambda d: str(d.get("pushed_at") or ""), reverse=True)
        out += [
            str(d["full_name"])
            for d in rows
            if str(d["full_name"]).split("/")[0].lower() in owners and not d.get("fork") and not d.get("disabled")
        ]
    kept: dict[str, str] = {}
    for r in out:
        if r.lower() not in skip:
            kept.setdefault(r.lower(), r)
    return list(kept.values())


def cmd_collect(a: argparse.Namespace) -> int:
    gh = ReviewGitHub(user_agent="strata-agent-review-data")
    if not gh.token:
        sys.exit("Collecting needs a GitHub token: set GITHUB_TOKEN (or GH_TOKEN).")
    repos = repos_for(gh, a.repo)
    total = collect.Counts()
    with db.session() as s:
        for repo in repos:
            if not budget_left(gh, a.spend):
                print(
                    f"  stopping at {repo}: GitHub's GraphQL allowance is nearly spent; the next run resumes",
                    file=sys.stderr,
                )
                break
            try:
                c = collect.collect_repo(s, gh._graphql, repo, full=a.full, ok=lambda: budget_left(gh, a.spend))  # pyright: ignore[reportPrivateUsage]
            except Exception as e:  # one unreadable repository does not stop the others
                s.rollback()
                print(f"  {repo}: failed: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
                if rate_limited(e):
                    break
                continue
            total.prs, total.items, total.repos = total.prs + c.prs, total.items + c.items, total.repos + 1
            if c.prs:
                print(f"  {repo}: {c.prs} pull requests, {c.items} items")
    print(f"collected {total.prs} pull requests and {total.items} items from {total.repos} repositories")
    return 0


def cmd_features(a: argparse.Namespace) -> int:
    """Fetch the patches and repository facts the store lacks, then compute every pull request's feature record.

    The fetch is the only part that needs GitHub; `--recompute` alone rebuilds the records from what is stored (after a
    feature definition changes, or after judging changed the history counts)."""
    gh = ReviewGitHub(user_agent="strata-agent-review-data")
    fetched = computed = 0
    touched: set[int] = set()
    with db.session() as s:
        if not a.offline:
            if not gh.token:
                sys.exit("Fetching patches needs a GitHub token: set GITHUB_TOKEN (or GH_TOKEN), or use --offline.")
            q = select(RdPr).where(RdPr.files_fetched.is_(False)).order_by(RdPr.created.desc())
            for i, pr in enumerate(s.scalars(q.limit(a.limit) if a.limit else q).all()):
                if i % 25 == 24 and not budget_left(gh, a.spend):
                    print(
                        "  stopping the patch fetch: GitHub's allowance is nearly spent; the next run resumes",
                        file=sys.stderr,
                    )
                    break
                try:
                    enrich.ensure_repo(s, gh._graphql, pr.repo)  # pyright: ignore[reportPrivateUsage]
                    enrich.store_files(s, pr, enrich.fetch_files(gh._pages, pr.repo, pr.number))  # pyright: ignore[reportPrivateUsage]
                    s.commit()
                    fetched += 1
                    touched.add(pr.id)
                except Exception as e:  # one unreadable pull request does not stop the rest
                    s.rollback()
                    print(f"  {pr.repo}#{pr.number}: {type(e).__name__}: {str(e)[:160]}", file=sys.stderr)
                    if rate_limited(e):
                        break
        todo = select(RdPr)
        if not a.recompute:
            todo = todo.where((RdPr.features_version != enrich.VERSION) | RdPr.id.in_(touched))
        for pr in s.scalars(todo).all():
            enrich.recompute(s, pr)
            computed += 1
            if computed % 200 == 0:
                s.commit()
        s.commit()
    print(f"fetched patches for {fetched} pull requests; computed features for {computed}")
    return 0


def cmd_judge(a: argparse.Namespace) -> int:
    client = llm.StrataModelsClient(settings.models_url(), timeout=300)
    with db.session() as s:
        ruled = triage.apply_rules(s)
        left = s.scalar(select(func.count()).select_from(RdItem).where(RdItem.cls == "")) or 0
        print(f"rules settled {ruled}; {left} left for the model")
        judged, failed = triage.judge(
            s,
            client,
            model=a.model or settings.review_data_model(),
            limit=a.limit or None,
            workers=a.workers,
            retry_errors=a.retry_errors,
            progress=lambda j, f: print(f"  judged {j}, failed {f}", flush=True),
        )
    print(f"judged {judged}, failed {failed}")
    return 0


def cmd_update(a: argparse.Namespace) -> int:
    """Collect, fetch what is missing, judge what is new, then recompute features (their history counts use the judging):
    the command the timer runs."""
    rc = cmd_collect(a) or cmd_features(
        argparse.Namespace(offline=False, limit=a.fetch_limit, recompute=False, spend=a.spend)
    )
    rc = rc or cmd_judge(a)
    return rc or cmd_features(argparse.Namespace(offline=True, limit=0, recompute=True))


def cmd_stats(a: argparse.Namespace) -> int:
    with db.session() as s:
        total = {
            "pull_requests": s.scalar(select(func.count()).select_from(RdPr)) or 0,
            "items": s.scalar(select(func.count()).select_from(RdItem)) or 0,
            "own_review_runs": s.scalar(select(func.count()).select_from(RdReviewRun)) or 0,
        }
        by_class: dict[str, int] = {
            c or "": int(n) for c, n in s.execute(select(RdItem.cls, func.count()).group_by(RdItem.cls))
        }
        reviewers: list[dict[str, Any]] = []
        for who, n, valid, resolved in s.execute(
            select(
                RdItem.reviewer,
                func.count(),
                func.sum(case((RdItem.valid == "yes", 1), else_=0)),
                func.sum(case((RdItem.resolved, 1), else_=0)),
            )
            .where(RdItem.cls == "finding")
            .group_by(RdItem.reviewer)
            .order_by(func.count().desc())
            .limit(a.top)
        ):
            reviewers.append(
                {"reviewer": who, "findings": int(n), "valid_yes": int(valid or 0), "resolved": int(resolved or 0)}
            )
    if a.json:
        print(json.dumps({**total, "by_class": by_class, "findings_by_reviewer": reviewers}, indent=1))
        return 0
    print(
        f"{total['pull_requests']} pull requests, {total['items']} items, {total['own_review_runs']} of our review runs"
    )
    for k, v in sorted(by_class.items(), key=lambda kv: -kv[1]):
        print(f"  {k or '(not yet screened)':<20}{v}")
    print("findings by reviewer:")
    for r in reviewers:
        print(f"  {r['reviewer']:<34}{r['findings']:>6}  valid={r['valid_yes']}  resolved={r['resolved']}")
    return 0


def cmd_golden(a: argparse.Namespace) -> int:
    """Label every pull request from its judged reviews and what became of them (`golden.py`): print the summary, and
    with `--out` write one JSON line per labelled pull request."""
    with db.session() as s:
        labels = golden.build(s, repos=set(a.repo) if a.repo else None)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            golden.dump(labels, fh)
    summ = golden.summary(labels)
    if a.json:
        print(json.dumps(summ, indent=1))
        return 0
    print(f"labels {summ['version']}: {summ['pull_requests']} pull requests")
    for k, v in sorted(summ["sets"].items(), key=lambda kv: -kv[1]):
        print(f"  set {k:<14}{v}")
    print("  gold findings: " + ", ".join(f"{k} {v}" for k, v in sorted(summ["gold_findings"].items())))
    for r in summ["reviewers"][: a.top]:
        print(f"  {r['reviewer']:<34}{r['total']:>6} findings, {r['confirmed_share']:.0%} confirmed")
    return 0


def add_parser(sub: Any) -> None:
    """Add the `review-data` command to the top-level parser's subcommands (`sub`, from `add_subparsers`)."""
    rd = sub.add_parser(
        "review-data", help="the review data store: collect reviews of our pull requests, screen and judge them"
    )
    rsub = rd.add_subparsers(dest="review_data_cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--repo", action="append", help="owner/name (repeatable; default: review_repos, else all ours)")
        sp.add_argument(
            "--spend", type=int, default=SPEND, help="GraphQL points one stage may spend before it stops (0: no cap)"
        )
        sp.add_argument("--full", action="store_true", help="read every pull request again, not only the recent ones")

    def judging(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--model", help="override the review_data_model setting")
        sp.add_argument("--limit", type=int, default=0, help="judge at most this many items (0: all)")
        sp.add_argument("--workers", type=int, default=12)
        sp.add_argument("--retry-errors", action="store_true", help="ask again about items that failed before")

    c = rsub.add_parser("collect", help="read pull requests, reviews and threads from GitHub into the store")
    common(c)
    c.set_defaults(fn=cmd_collect)
    j = rsub.add_parser("judge", help="screen unclassified items by rule, then judge the rest with the model")
    judging(j)
    j.set_defaults(fn=cmd_judge)
    u = rsub.add_parser("update", help="collect, then judge what is new (the timer's command)")
    common(u)
    judging(u)
    u.add_argument(
        "--fetch-limit", type=int, default=0, help="fetch patches for at most this many pull requests (0: all)"
    )
    u.set_defaults(fn=cmd_update)
    f = rsub.add_parser(
        "features", help="fetch missing patches and repository facts, then compute every feature record"
    )
    f.add_argument("--spend", type=int, default=SPEND, help="GraphQL points the fetch may spend (0: no cap)")
    f.add_argument("--offline", action="store_true", help="no GitHub: compute from what is stored")
    f.add_argument("--recompute", action="store_true", help="every pull request, not only those on an older version")
    f.add_argument("--limit", type=int, default=0, help="fetch patches for at most this many pull requests (0: all)")
    f.set_defaults(fn=cmd_features)
    g = rsub.add_parser("golden", help="label pull requests (findings, clean, needed a fix) from the judged reviews")
    g.add_argument("--repo", action="append", help="owner/name: only this repository (repeatable)")
    g.add_argument("--out", help="write one JSON line per labelled pull request to this file")
    g.add_argument("--top", type=int, default=25)
    g.add_argument("--json", action="store_true")
    g.set_defaults(fn=cmd_golden)
    st = rsub.add_parser("stats", help="what the store holds")
    st.add_argument("--top", type=int, default=25)
    st.add_argument("--json", action="store_true")
    st.set_defaults(fn=cmd_stats)
