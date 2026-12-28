"""`strata-agent review-data`: collect, screen and judge reviews of our pull requests; show what the store holds."""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from strataagent import clients, db, settings
from strataagent.models import RdItem, RdPr, RdReviewRun
from strataagent.review.github import ReviewGitHub
from strataagent.reviewdata import (
    acted,
    archive,
    collect,
    compare,
    decomposition,
    enrich,
    evaluation,
    golden,
    hints,
    impact,
    replay,
    resume,
    router,
    studystore,
    triage,
)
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
    reread = [collect.REREAD]
    with db.session() as s:
        for repo in repos:
            if not budget_left(gh, a.spend):
                print(
                    f"  stopping at {repo}: GitHub's GraphQL allowance is nearly spent; the next run resumes",
                    file=sys.stderr,
                )
                break
            try:
                c = collect.collect_repo(
                    s,
                    gh._graphql,  # pyright: ignore[reportPrivateUsage]
                    repo,
                    full=a.full,
                    ok=lambda: budget_left(gh, a.spend),
                    reread=reread,
                )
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
    client = clients.make_client(settings.models_url(), timeout=300)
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


def cmd_acted(a: argparse.Namespace) -> int:
    """Whether each finding on a merged pull request was acted on (`acted.py`): the ones not yet looked at, newest merge first."""
    gh = ReviewGitHub(user_agent="strata-agent-review-data")
    if not gh.token:
        sys.exit("Reading the files needs a GitHub token: set GITHUB_TOKEN (or GH_TOKEN).")
    counts: dict[str, int] = {}
    with db.session() as s:
        todo = acted.pending(s)
        for i, (pr, items) in enumerate(todo[: a.limit] if a.limit else todo):
            if i % 25 == 0 and not budget_left(gh, a.spend):
                print("  stopping: GitHub's allowance is nearly spent; the next run resumes", file=sys.stderr)
                break
            where = f"{pr.repo}#{pr.number}"
            try:
                acted.settle(s, gh._graphql, pr, items)  # pyright: ignore[reportPrivateUsage]
                s.commit()
            except Exception as e:  # one unreadable pull request does not stop the rest
                s.rollback()
                print(f"  {where}: {type(e).__name__}: {str(e)[:160]}", file=sys.stderr)
                if rate_limited(e):
                    break
                continue
            for it in items:
                counts[it.acted] = counts.get(it.acted, 0) + 1
    print("findings looked at: " + (", ".join(f"{k} {n}" for k, n in sorted(counts.items())) or "none"))
    return 0


def cmd_update(a: argparse.Namespace) -> int:
    """Collect, fetch what is missing, judge what is new, see which findings were acted on, then recompute features (their history counts use the judging):
    the command the timer runs."""
    rc = cmd_collect(a) or cmd_features(
        argparse.Namespace(offline=False, limit=a.fetch_limit, recompute=False, spend=a.spend)
    )
    rc = rc or cmd_judge(a)
    rc = rc or cmd_acted(argparse.Namespace(limit=a.fetch_limit, spend=a.spend))
    rc = rc or cmd_archive(argparse.Namespace(live=True, scratch=[], code_ref="", note=""))
    return rc or cmd_features(argparse.Namespace(offline=True, limit=0, recompute=True))


def cmd_archive(a: argparse.Namespace) -> int:
    """Keep every review run in `rd_runs` (`archive.py`): `--live` the service's own, `--scratch ROOT` the benchmark run folders
    under ROOT (`ROOT/<run>/.home/<n>/strata-agent.db`, the run's name being the folder's)."""
    added = 0
    with db.session() as s:
        if a.live:
            n = archive.archive(
                s, archive.session_source(s), kind="live", name="live", code_ref=a.code_ref, note=a.note
            )
            print(f"live: {n} run(s) added")
            added += n
        for root in a.scratch:
            for run in sorted(p for p in Path(root).expanduser().iterdir() if (p / ".home").is_dir()):
                n = 0
                for dbf in sorted((run / ".home").glob("*/strata-agent.db")):
                    n += archive.archive(
                        s,
                        archive.sqlite_source(dbf),
                        kind="bench",
                        name=run.name,
                        prefix=f"bench:{run.name}:{dbf.parent.name}",
                        code_ref=a.code_ref,
                        note=a.note,
                    )
                print(f"{run.name}: {n} run(s) added", flush=True)
                added += n
    print(f"{added} run(s) added in all")
    return 0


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


def cmd_compare(a: argparse.Namespace) -> int:
    """The review configurations used on real pull requests, side by side (`compare.py`): replaces a benchmark run."""
    since = compare.parse_since(a.since) if a.since else compare.since_default()
    sampled = getattr(a, "sampled", False)
    if sampled and (a.ours != compare.OURS or a.third):
        raise ValueError("Sampled reports accept only --since, --by-size and --json; selector filters are not ignored.")
    if sampled and not a.json:
        raise ValueError(
            "Sampled report requires --json: weighted uncertainty and unavailable quality are preserved there."
        )
    with db.session() as s:
        table = (
            decomposition.outcome_rows(s, since=since, by_size=a.by_size)
            if sampled
            else compare.rows(
                compare.build(s, since=since, ours=a.ours, third=set(a.third) if a.third else None, by_size=a.by_size)
            )
        )
        evaluated = evaluation.evaluate_sampled(s, decomposition.sampled(s, since=since)) if sampled else None
        excluded_attempts = decomposition.excluded_attempts(s, since) if sampled else 0
    report: dict[str, Any] | None = None
    if sampled:
        report = {
            "report_version": 1,
            "source": "committed_durable_pipeline_input",
            "sampling_frame": "ordinary incoming human pull requests explicitly eligible before the first profile choice",
            "cohorts": table,
            "evaluated": {key: value.model_dump(mode="json") for key, value in (evaluated or {}).items()},
            "sampled_attempts": sum(int(row["attempts"]) for row in table),
            "unresolved_attempts": sum(int(row["unresolved_attempts"]) for row in table),
            "legacy_incomplete_attempts": sum(int(row["legacy_incomplete_attempts"]) for row in table),
            "excluded_attempts": excluded_attempts,
            "excluded_note": (
                "Explicitly ineligible attempts have no cohort assignment; they are counted once here, never "
                "reweighted into the sampled frame or duplicated across profile/day/size rows."
            ),
        }
    if a.json:
        print(json.dumps(report if report is not None else table, indent=1))
    else:
        print(compare.render(table))
    return 0


def cmd_impact(a: argparse.Namespace) -> int:
    """What each ability tried on a share of reviews changed, on against off (`impact.py`)."""
    since = compare.parse_since(a.since) if a.since else compare.since_default()
    with db.session() as s:
        table = impact.rows(s, since=since, by_size=a.by_size, only=a.name or "")
    if a.json:
        print(json.dumps(table, indent=1))
    elif table:
        print(impact.render(table))
    else:
        print("  no finished review since then had a share to compare (review_tool_shares)")
    return 0


def peak_rows(s: Session, since: datetime.datetime) -> list[tuple[int, int, bool, int]]:
    """`(lines, files, glm, peak)` of each finished review since `since` that recorded its peak context: what `context.fit` fits."""
    prs = {(p.repo, p.number): p for p in s.scalars(select(RdPr))}
    data: list[tuple[int, int, bool, int]] = []
    for r in s.scalars(select(RdReviewRun).where(RdReviewRun.created >= since, RdReviewRun.status == "done")):
        pr = prs.get((r.repo, r.number))
        if pr is not None and r.peak_context:
            data.append(
                (
                    pr.additions + pr.deletions,
                    pr.changed_files,
                    "glm" in compare.arm_of(r.config_json)[0],
                    r.peak_context,
                )
            )
    return data


def cmd_peak_fit(a: argparse.Namespace) -> int:
    """Refit the peak-context predictor (`review/context.py`) on the finished reviews that recorded a peak, and print it beside the one in use."""
    from strataagent.review import context

    since = compare.parse_since(a.since) if a.since else compare.since_default()
    with db.session() as s:
        data = peak_rows(s, since)
    result = context.fit(data)
    current = {"version": context.VERSION, "coef": context.COEF, "shift": context.SHIFT, "sigma": context.SIGMA}
    if a.json:
        print(json.dumps({"fitted": result, "current": current}, indent=1))
    elif result is None:
        print(f"{len(data)} reviews with a recorded peak since {since:%Y-%m-%d}: too few (or no GLM ones) to fit")
    else:
        print(f"fitted on {result['n']} reviews: R2 {result['r2']}, sigma {result['sigma']}")
        print(f"  fitted  {result['coef']} {result['shift']}")
        print(f"  in use  {current['coef']} {current['shift']} sigma {current['sigma']} ({current['version']})")
        print("To adopt it, edit COEF/SHIFT/SIGMA in review/context.py and bump VERSION.")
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


REPLAY_DIR = "~/work/review-replays"


def _replay_dirs(a: argparse.Namespace) -> tuple[Path, Path]:
    out = Path(os.path.expanduser(a.out_dir))
    return out, Path(os.path.expanduser(a.repos_dir)) if a.repos_dir else out / "repos"


def cmd_replay(a: argparse.Namespace) -> int:
    """Review stored pull requests under each named arm, one subprocess per review (its own scratch database, nothing
    posted), writing one result file each; a result that exists is not redone. `replay-score` then scores them."""
    out, repos = _replay_dirs(a)
    table = replay.arms(a.model or settings.review_data_model())
    unknown = [n for n in a.arm if n not in table]
    if unknown:
        sys.exit(f"unknown arm {unknown}: use one of {', '.join(table)}")
    if os.environ.get("GITHUB_TOKEN") is None and os.environ.get("GH_TOKEN") is None:
        sys.exit("Replaying needs a GitHub token: set GITHUB_TOKEN (or GH_TOKEN).")
    with db.session() as s:
        labels = golden.build(s)
        chosen = replay.targets(
            labels,
            sets=tuple(a.set or ["findings", "clean"]),
            repos=set(a.repo) if a.repo else None,
            limit=0 if (a.large or a.prs) else a.limit,
            seed=a.seed,
        )
        if a.large:  # only pull requests over the size limits, the ones a split review reads in pages
            from strataagent.review.pipeline import MAX_REVIEW_FILES, MAX_REVIEW_LINES

            size = {
                r[0]: (r[1] + r[2], r[3])
                for r in s.execute(select(RdPr.id, RdPr.additions, RdPr.deletions, RdPr.changed_files))
            }
            chosen = [
                lab
                for lab in chosen
                if size.get(lab.pr_id, (0, 0))[0] > MAX_REVIEW_LINES
                or size.get(lab.pr_id, (0, 0))[1] > MAX_REVIEW_FILES
            ]
            chosen = chosen[: a.limit] if a.limit else chosen
        if a.min_gold:  # the pull requests the other reviewers raised many findings on: where one `Complete` holding all of them is the question
            chosen = [
                lab
                for lab in chosen
                if len([f for f in lab.findings if not f.own and f.grade != "rejected"]) >= a.min_gold
            ]
        if a.prs:  # only these pull requests: a JSON list of [repo, number]; the limit then counts these
            wanted = {(r, int(n)) for r, n in json.loads(Path(a.prs).read_text())}
            chosen = [lab for lab in chosen if (lab.repo, lab.number) in wanted]
            missing = wanted - {(lab.repo, lab.number) for lab in chosen}
            if missing:
                print(
                    f"{len(missing)} of the {len(wanted)} pull requests in {a.prs} are not in the replay set (sets, merged, repository)"
                )
            chosen = chosen[: a.limit] if a.limit else chosen
        ids = {f.item_id for lab in chosen for f in lab.findings if not f.own}
        texts = {r[0]: r[1] for r in s.execute(select(RdItem.id, RdItem.body).where(RdItem.id.in_(ids)))} if ids else {}
    out.mkdir(parents=True, exist_ok=True)
    known = replay.load_targets(out)
    for lab in chosen:
        known[(lab.repo, lab.number)] = replay.target_row(lab, texts)
    (out / "targets.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in known.values()))
    jobs = [
        (n, lab.repo, lab.number, r)
        for r in range(a.repeats)
        for lab in chosen
        for n in a.arm
        if not replay.current(
            replay.result_path(out, n, lab.repo, lab.number, r),
            hints.read_hint(out, table[n].hints, lab.repo, lab.number) if table[n].hints else None,
        )
        and not (a.only_hinted and table[n].hints and not hints.read_hint(out, table[n].hints, lab.repo, lab.number))
    ]
    print(
        f"{len(chosen)} pull requests, {len(jobs)} replays to run ({len(a.arm) * len(chosen) * a.repeats - len(jobs)} already done)"
    )
    if a.dry_run:
        return 0

    def one(job: tuple[str, str, int, int]) -> tuple[tuple[str, str, int, int], int]:
        arm, repo, number, repeat = job
        folder = replay.job_dir(
            out, arm, repo, number, repeat
        )  # kept if the process dies: the next run carries on from it
        home = folder / "home"
        home.mkdir(parents=True, exist_ok=True)
        env = {
            **os.environ,
            "STRATA_AGENT_HOME": str(home),
            "STRATA_AGENT_DATA": str(home),
            "STRATA_MODELS_URL": settings.models_url(),
        }
        env.pop("STRATA_DB_LIVE", None)  # a replay never touches the live database
        env.pop("STRATA_DB_DATABASE", None)
        cmd = [
            sys.executable,
            "-c",
            "import sys; from strataagent.cli import main; sys.exit(main(sys.argv[1:]))",
            "review-data",
            "replay-one",
            "--arm",
            arm,
            "--repo",
            repo,
            "--number",
            str(number),
            "--repeat",
            str(repeat),
            "--out-dir",
            str(out),
            "--repos-dir",
            str(repos),
            "--model",
            a.model or settings.review_data_model(),
        ]
        done = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)  # noqa: S603
        if done.returncode:
            print(f"  {repo}#{number} [{arm}] failed: {done.stderr.strip()[-200:]}", file=sys.stderr)
        else:
            shutil.rmtree(folder, ignore_errors=True)
        return job, done.returncode

    finished = 0
    with ThreadPoolExecutor(max_workers=max(1, a.workers)) as pool:
        for _job, rc in pool.map(one, jobs):
            finished += 1
            if finished % 10 == 0 or rc:
                print(f"  {finished}/{len(jobs)} replays done", flush=True)
                _store_replays(out)
    _store_replays(out)
    return 0


def _store_replays(out: Path, scorer: str = "") -> int:
    """Keep the replay results in the database (the batch runs against the live one; a scratch run stores into its own)."""
    with db.session() as s:
        return replay.store_results(s, out, scorer=scorer)


def cmd_replay_import(a: argparse.Namespace) -> int:
    """Copy the replay result and score files into the database (idempotent; `replay` and `replay-score` do it too)."""
    out, _ = _replay_dirs(a)
    print(f"{_store_replays(out)} replay row(s) added or changed")
    return 0


def cmd_replay_hints(a: argparse.Namespace) -> int:
    """Write the hint files the `normal-similar` and `normal-themes` arms read, for every pull request in the targets file:
    what reviewers said on the earlier pull requests of the same repository (`hints.py`)."""
    out, _ = _replay_dirs(a)
    kinds: list[str] = list(a.kind or hints.KINDS)
    targets = replay.load_targets(out)
    if not targets:
        sys.exit(f"no targets under {out}: run `review-data replay --dry-run` first")
    model = a.model or settings.review_data_model()
    client = clients.make_client(settings.models_url(), timeout=300)
    with db.session() as s:
        created = {(r.repo, r.number): r.created for r in s.scalars(select(RdPr))}
        inputs = hints.load_inputs(s, targets)
    emb = None
    if a.stored_embeddings:
        with db.session() as s:
            stored, _ = studystore.load_embeddings(s, a.embed_model, targets)
        if all(k in stored.prs for k in targets if k in inputs):
            emb = stored
            print(f"using the {len(stored.prs)} stored diff vectors of {a.embed_model}", flush=True)
        else:
            print("the stored vectors do not cover every pull request: embedding them again", flush=True)
    if emb is None:
        print(f"embedding the diffs and findings of {len(targets)} pull requests with {a.embed_model}", flush=True)
        emb = hints.build_embeddings(inputs, targets, hints.strata_embedder(a.embed_model, settings.models_url()))
    cache_file = (
        out / "hints" / "cache" / f"themes-rules-{re.sub(r'[^A-Za-z0-9._-]', '_', model)}.json"
    )  # not `hints/*.json`: `load_results` reads `<folder>/*.json`
    cache = hints.load_cache(cache_file)
    made = hints.write_hints(out, kinds, targets, created, emb, hints.asker(client, model), cache)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(cache, indent=1, sort_keys=True))
    for kind, n in made.items():
        print(f"{kind}: {n} of {len(targets)} pull requests have a hint")
    return 0


def cmd_store_embeddings(a: argparse.Namespace) -> int:
    """Embed the diff, the title and file list of every pull request in the targets file, and each high/medium gold finding,
    and keep the vectors in `rd_embeddings` (`studystore.py`) so a later study does not have to embed them again."""
    out, _ = _replay_dirs(a)
    targets = replay.load_targets(out)
    if not targets:
        sys.exit(f"no targets under {out}: run `review-data replay --dry-run` first")
    with db.session() as s:
        inputs = hints.load_inputs(s, targets)
    embedder = hints.strata_embedder(a.embed_model, settings.models_url())
    print(f"embedding {len(targets)} pull requests with {a.embed_model}", flush=True)
    emb = hints.build_embeddings(inputs, targets, embedder)
    keys = sorted(k for k in targets if k in inputs)
    texts = [studystore.intent_text(inputs[k][0], inputs[k][1]) for k in keys]
    vecs = hints.embed(texts, embedder)
    intents = {k: hints.unit(v) for k, v in zip(keys, vecs, strict=True)}
    with db.session() as s:
        n = studystore.save_embeddings(s, emb, intents, a.embed_model)
        s.commit()
    print(", ".join(f"{k}: {v} stored or changed" for k, v in n.items()))
    return 0


def cmd_store_hints(a: argparse.Namespace) -> int:
    """Keep the hint files the hint arms read in `rd_hints`, next to the replays made with them."""
    out, _ = _replay_dirs(a)
    with db.session() as s:
        n = studystore.save_hints(s, out)
        s.commit()
    if not any((out / "hints" / k).is_dir() for k in hints.KINDS):
        sys.exit(f"no hint files under {out / 'hints'}: run `review-data replay-hints` first")
    print(", ".join(f"{k}: {v} stored or changed" for k, v in n.items()))
    return 0


def cmd_store_analysis(a: argparse.Namespace) -> int:
    """Keep the report of an analysis (a router run, a feature audit, a repeat study) in `rd_analyses` under a new name."""
    report = Path(os.path.expanduser(a.file)).read_text()
    params: dict[str, Any] = {}
    wanted: list[str] = a.param or []
    for kv in wanted:
        k, sep, v = kv.partition("=")
        if not sep:
            sys.exit(f"--param wants name=value, not {kv!r}")
        params[k] = v
    result = json.loads(Path(os.path.expanduser(a.result)).read_text()) if a.result else None
    with db.session() as s:
        try:
            studystore.save_analysis(s, a.name, a.kind, report, params, result)
        except ValueError as e:
            sys.exit(str(e))
        s.commit()
    print(f"stored analysis {a.name} ({len(report)} characters)")
    return 0


def cmd_replay_one(a: argparse.Namespace) -> int:
    """One replay, in its own process and scratch database (called by `replay`)."""
    if os.environ.get("STRATA_DB_LIVE"):
        sys.exit("replay-one refuses to run against the live database")
    out, repos = _replay_dirs(a)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    gh = ReviewGitHub(token, user_agent="strata-agent-review-replay")
    client = clients.make_client(settings.models_url(), timeout=settings.review_llm_timeout())
    arm = replay.arms(a.model)[a.arm]
    with db.session() as s:
        row = replay.run_one(
            arm=arm,
            repo=a.repo,
            number=a.number,
            repeat=a.repeat,
            out_dir=out,
            repos_dir=repos,
            gh=gh,
            client=client,
            session=s,
            token=token,
            scratch=replay.job_dir(out, a.arm, a.repo, a.number, a.repeat) / "scratch",
        )
    keep = replay.result_path(out, a.arm, a.repo, a.number, a.repeat).with_suffix(".db")
    replay.keep_database(
        Path(db.default_url().removeprefix("sqlite:///")), keep
    )  # the run's own record, imported later
    print(f"{a.repo}#{a.number} [{a.arm}] {row['status']}: {len(row['findings'])} finding(s) {row['detail']}")
    return 0


def cmd_resume_failed(a: argparse.Namespace) -> int:
    """Carry the failed reviews (an empty response: the output cap, or a stop with nothing said) on under each named `r-*` arm, one subprocess each in
    its own scratch database: whether compaction would have saved them. Reads the live database for the failed runs, writes nothing to it."""
    out, repos = _replay_dirs(a)
    table = replay.arms(a.model or settings.review_data_model())
    unknown = [n for n in a.arm if n not in table]
    if unknown:
        sys.exit(f"unknown arm {unknown}: use one of {', '.join(table)}")
    with db.session() as s:
        ids = a.run_id or [r.id for r in resume.failed_runs(s, since_days=a.days)]
        dumps: dict[int, Path] = {}
        dumps_meta: dict[int, tuple[str, int]] = {}
        for i in ids:
            try:
                dump = resume.export_run(s, i)
                dumps[i] = resume.keep(out, dump)
                dumps_meta[i] = (str(dump["repo"]), int(dump["number"]))
            except ValueError as e:  # a run with no review row (a back-test, a follow-up): nothing to carry on
                print(f"  run {i} skipped: {e}")
        ids = list(dumps)
    jobs = [
        (n, i)
        for i in ids
        for n in a.arm
        if not replay.finished(replay.result_path(out, n, str(dumps_meta[i][0]), int(dumps_meta[i][1]), i))
    ]  # a resume that finished is not done again
    print(f"{len(ids)} failed runs, {len(jobs)} resumes")
    if a.dry_run:
        return 0

    def one(job: tuple[str, int]) -> int:
        arm, run_id = job
        folder = out / "work" / f"{arm}-run{run_id}"
        home = folder / "home"
        home.mkdir(parents=True, exist_ok=True)
        env = {
            **os.environ,
            "STRATA_AGENT_HOME": str(home),
            "STRATA_AGENT_DATA": str(home),
            "STRATA_MODELS_URL": settings.models_url(),
        }
        env.pop("STRATA_DB_LIVE", None)
        env.pop("STRATA_DB_DATABASE", None)
        cmd = [
            sys.executable, "-c", "import sys; from strataagent.cli import main; sys.exit(main(sys.argv[1:]))",
            "review-data", "resume-one", "--arm", arm, "--dump", str(dumps[run_id]),
            "--out-dir", str(out), "--repos-dir", str(repos), "--model", a.model or settings.review_data_model(),
        ]  # fmt: skip
        done = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)  # noqa: S603
        print(done.stdout.strip() or done.stderr.strip()[-200:], flush=True)
        if not done.returncode:
            shutil.rmtree(folder, ignore_errors=True)
        return done.returncode

    with ThreadPoolExecutor(max_workers=max(1, a.workers)) as pool:
        list(pool.map(one, jobs))
    return 0


def cmd_resume_one(a: argparse.Namespace) -> int:
    """One failed review carried on, in its own scratch database (called by `resume-failed`)."""
    if os.environ.get("STRATA_DB_LIVE"):
        sys.exit("resume-one refuses to run against the live database")
    out, repos = _replay_dirs(a)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    gh = ReviewGitHub(token, user_agent="strata-agent-review-replay")
    client = clients.make_client(settings.models_url(), timeout=settings.review_llm_timeout())
    arm = replay.arms(a.model)[a.arm]
    dump = json.loads(Path(a.dump).read_text())
    with db.session() as s:
        row = resume.resume_one(
            arm=arm, dump=dump, out_dir=out, repos_dir=repos, gh=gh, client=client, session=s, token=token,
            scratch=out / "work" / f"{a.arm}-run{dump['run_id']}" / "scratch",
        )  # fmt: skip
    print(
        f"{row['repo']}#{row['number']} run {dump['run_id']} [{a.arm}] {row['status']}: {len(row['findings'])} finding(s) {row['detail']}"
    )
    return 0


def cmd_replay_score(a: argparse.Namespace) -> int:
    """Score the result files in the folder against their gold findings (one model call each) and print the report."""
    out, _ = _replay_dirs(a)
    client = clients.make_client(settings.models_url(), timeout=300)
    scores = replay.score_dir(
        client, a.model or settings.review_data_model(), out, arm=a.arm, redo=a.redo, workers=a.workers, bulk=a.bulk
    )
    _store_replays(out, scorer=a.model or settings.review_data_model())
    rep = replay.report(scores)
    if a.json:
        print(json.dumps(rep, indent=1))
        return 0
    for arm, r in rep.items():
        print(f"{arm}: {r['scored']}/{r['runs']} scored ({r['failed']} failed, {r['skipped']} skipped)")
        print(
            f"  recall of gold findings {r['recall']} (high/medium {r['recall_high']}) over {r['findings_prs']} pull requests"
        )
        print(
            f"  share of posted findings that match a gold one {r['match_share_of_posted']} (a lower bound on precision)"
        )
        print(
            f"  posted per clean pull request {r['clean_posted_per_pr']} over {r['clean_prs']}; cost/PR {r['cost_usd_per_pr']}, turns/PR {r['turns_per_pr']}"
        )
    return 0


def cmd_router(a: argparse.Namespace) -> int:
    """The selector experiment on scored replays: fixed arm, rules, ridge and (if installed) XGBoost against the oracle,
    on unseen repositories and on later pull requests (`router.py`)."""
    out, _ = _replay_dirs(a)
    _store_replays(out)  # whatever is only in files goes into the database first
    with db.session() as s:
        scores = replay.stored_scores(s)
    if not scores:
        sys.exit(f"no scored replays under {out}: run `review-data replay` then `replay-score`")
    with db.session() as s:
        rows = {(r.repo, r.number): r for r in s.scalars(select(RdPr))}
    cheap: list[str] | None = None
    if a.features == "cheap":
        cheap = sorted(
            router.numeric_features(
                as_dict(
                    enrich.features.pr_features(files=[], title="", body_chars=0, draft=False, commits=1, labels=[])
                )
            )
        )

    def feats(repo: str, number: int) -> dict[str, Any] | None:
        r = rows.get((repo, number))
        return as_dict(json.loads(r.features_json)) if r and r.features_json else None

    def created(repo: str, number: int) -> str:
        r = rows.get((repo, number))
        return r.created.isoformat() if r else ""

    data = router.build_data(scores, feats, created, names=cheap, gold=a.gold)
    res = router.run_experiment(data, folds=a.folds, boot=a.boot)
    if a.json:
        print(json.dumps(res, indent=1))
        return 0
    for split, rep in res.items():
        meta = rep["_meta"]
        print(
            f"{split}: {meta['pull_requests']} pull requests, {meta['repositories']} repositories, arms {meta['arms']}, gold {meta['gold']}"
        )
        for name, r in rep.items():
            if name == "_meta":
                continue
            ci = r.get("f1_vs_fixed_ci95")
            diff = f"  vs fixed {r['f1_vs_fixed']:+.4f} {ci}" if "f1_vs_fixed" in r else ""
            print(
                f"  {name:<8} F1 {r['f1']:.4f}  recall {r['recall']:.3f}  cost/PR {r['cost_per_pr']:.4f}  arms {r['arm_counts']}{diff}"
            )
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
    ac = rsub.add_parser(
        "acted", help="see which findings on merged pull requests had their code changed before the merge"
    )
    ac.add_argument("--limit", type=int, default=0, help="at most this many pull requests (0: all)")
    ac.add_argument("--spend", type=int, default=SPEND, help="GraphQL points it may spend (0: no cap)")
    ac.set_defaults(fn=cmd_acted)
    g = rsub.add_parser("golden", help="label pull requests (findings, clean, needed a fix) from the judged reviews")
    g.add_argument("--repo", action="append", help="owner/name: only this repository (repeatable)")
    g.add_argument("--out", help="write one JSON line per labelled pull request to this file")
    g.add_argument("--top", type=int, default=25)
    g.add_argument("--json", action="store_true")
    g.set_defaults(fn=cmd_golden)

    def replay_dirs(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--out-dir", default=REPLAY_DIR, help="where results, targets and scores live")
        sp.add_argument("--repos-dir", help="the shared clones (default: <out-dir>/repos)")
        sp.add_argument(
            "--model", help="the model for the reviewer and the matcher (default: review_data_model, `small`)"
        )

    rp = rsub.add_parser(
        "replay", help="review stored pull requests under each arm, nothing posted, one result file each"
    )
    replay_dirs(rp)
    rp.add_argument("--arm", action="append", required=True, help="an arm (a review profile name); repeatable")
    rp.add_argument(
        "--set",
        action="append",
        default=None,
        help="findings, clean or needed_a_fix (repeatable; default findings and clean)",
    )
    rp.add_argument("--repo", action="append", help="only this repository (repeatable)")
    rp.add_argument("--limit", type=int, default=0, help="the first N pull requests in the seeded order (0: all)")
    rp.add_argument(
        "--large",
        action="store_true",
        help="only pull requests over the size limits (the ones reviewed in pages); --limit then counts these",
    )
    rp.add_argument("--min-gold", type=int, default=0, help="only pull requests with at least this many gold findings")
    rp.add_argument("--prs", help="only the pull requests in this JSON file, a list of [repo, number]")
    rp.add_argument("--seed", type=int, default=7)
    rp.add_argument("--repeats", type=int, default=1)
    rp.add_argument("--workers", type=int, default=6)
    rp.add_argument(
        "--only-hinted",
        action="store_true",
        help="skip a hint arm's replay of a pull request that has no hint (it would be the plain review again)",
    )
    rp.add_argument("--dry-run", action="store_true")
    rp.set_defaults(fn=cmd_replay)
    rh = rsub.add_parser(
        "replay-hints",
        help="write what reviewers said on earlier pull requests of the same repository, for the hint arms of `replay`",
    )
    replay_dirs(rh)
    rh.add_argument("--kind", action="append", choices=hints.KINDS, help="similar and/or themes (default: both)")
    rh.add_argument("--embed-model", default=hints.EMBED_MODEL)
    rh.add_argument(
        "--stored-embeddings",
        action="store_true",
        help="use the vectors `store-embeddings` kept instead of embedding the pull requests again",
    )
    rh.set_defaults(fn=cmd_replay_hints)
    se = rsub.add_parser(
        "store-embeddings", help="embed the pull requests of the targets file and keep the vectors in the database"
    )
    replay_dirs(se)
    se.add_argument("--embed-model", default=hints.EMBED_MODEL)
    se.set_defaults(fn=cmd_store_embeddings)
    sh = rsub.add_parser("store-hints", help="keep the hint files of the hint arms in the database")
    replay_dirs(sh)
    sh.set_defaults(fn=cmd_store_hints)
    sa = rsub.add_parser("store-analysis", help="keep the report of an analysis in the database, under a new name")
    sa.add_argument("name")
    sa.add_argument("--kind", required=True, choices=studystore.ANALYSIS_KINDS)
    sa.add_argument("--file", required=True, help="the report the analysis printed")
    sa.add_argument("--param", action="append", help="name=value of a parameter of the run (repeatable)")
    sa.add_argument("--result", help="a JSON file with the analysis's numbers")
    sa.set_defaults(fn=cmd_store_analysis)
    r1 = rsub.add_parser("replay-one", help="one replay in a scratch database (used by `replay`)")
    replay_dirs(r1)
    r1.add_argument("--arm", required=True)
    r1.add_argument("--repo", required=True)
    r1.add_argument("--number", type=int, required=True)
    r1.add_argument("--repeat", type=int, default=0)
    r1.set_defaults(fn=cmd_replay_one)
    rf = rsub.add_parser(
        "resume-failed", help="carry the failed reviews (empty response) on under each r-* arm, nothing posted"
    )
    replay_dirs(rf)
    rf.add_argument("--arm", action="append", required=True)
    rf.add_argument(
        "--run-id",
        type=int,
        action="append",
        help="a failed agent run (repeatable; default: every empty-response failure)",
    )
    rf.add_argument("--days", type=int, default=10)
    rf.add_argument("--workers", type=int, default=4)
    rf.add_argument("--dry-run", action="store_true")
    rf.set_defaults(fn=cmd_resume_failed)
    r2 = rsub.add_parser(
        "resume-one", help="one failed review carried on in a scratch database (used by `resume-failed`)"
    )
    replay_dirs(r2)
    r2.add_argument("--arm", required=True)
    r2.add_argument("--dump", required=True)
    r2.set_defaults(fn=cmd_resume_one)
    rs = rsub.add_parser("replay-score", help="score replay results against the gold findings and print the report")
    replay_dirs(rs)
    rs.add_argument("--arm")
    rs.add_argument("--redo", action="store_true", help="score again what already has a score")
    rs.add_argument("--workers", type=int, default=8, help="matcher calls at once (the model service queues them)")
    rs.add_argument(
        "--bulk",
        action="store_true",
        help="submit every matcher call first, at low priority, so strata-models can batch them (half price on a model with a batch API)",
    )
    rs.add_argument("--json", action="store_true")
    rs.set_defaults(fn=cmd_replay_score)
    ar = rsub.add_parser("archive", help="keep every review run (prompts, settings, findings, cost) in rd_runs")
    ar.add_argument("--live", action="store_true", help="the service's own reviews")
    ar.add_argument("--scratch", action="append", default=[], help="a folder of benchmark runs (repeatable)")
    ar.add_argument("--code-ref", default="", help="strata-agent commit that ran them, when known")
    ar.add_argument("--note", default="")
    ar.set_defaults(fn=cmd_archive)
    ri = rsub.add_parser("replay-import", help="copy replay result and score files into the database")
    replay_dirs(ri)
    ri.set_defaults(fn=cmd_replay_import)
    ro = rsub.add_parser(
        "router", help="the selector experiment on scored replays: fixed, rules, ridge, xgboost, oracle"
    )
    ro.add_argument("--out-dir", default=REPLAY_DIR)
    ro.add_argument("--repos-dir", help=argparse.SUPPRESS)
    ro.add_argument(
        "--features", choices=("all", "cheap"), default="all", help="cheap: only the features of the file list"
    )
    ro.add_argument(
        "--gold",
        choices=("high", "all"),
        default="high",
        help="which gold findings count: the judge's high and medium ones (default), or every one including nits",
    )
    ro.add_argument("--folds", type=int, default=5)
    ro.add_argument("--boot", type=int, default=1000)
    ro.add_argument("--json", action="store_true")
    ro.set_defaults(fn=cmd_router)
    cp = rsub.add_parser(
        "compare", help="our review configurations on real pull requests: time, cost, findings, third-party findings"
    )
    cp.add_argument(
        "--since", help="ISO date or time (UTC) to start from; default the day the review_model split went live"
    )
    cp.add_argument("--ours", default=compare.OURS, help="the login our reviews are posted under")
    cp.add_argument(
        "--third",
        action="append",
        help="count only this third-party reviewer's findings (repeatable); default all others",
    )
    cp.add_argument(
        "--by-size",
        action="store_true",
        help="split every arm by the pull request's changed lines (<100, 100-499, 500-1999, 2000+)",
    )
    cp.add_argument(
        "--sampled", action="store_true", help="only weighted ordinary incoming PRs; no quality outcome is inferred"
    )
    cp.add_argument("--json", action="store_true")
    cp.set_defaults(fn=cmd_compare)
    pf = rsub.add_parser("peak-fit", help="refit the peak-context predictor on the reviews that recorded their peak")
    pf.add_argument(
        "--since", help="ISO date or time (UTC) to start from; default the day the review_model split went live"
    )
    pf.add_argument("--json", action="store_true")
    pf.set_defaults(fn=cmd_peak_fit)
    ip = rsub.add_parser("impact", help="what each ability tried on a share of reviews changed: on against off")
    ip.add_argument(
        "--since", help="ISO date or time (UTC) to start from; default the day the review_model split went live"
    )
    ip.add_argument("--name", help="one share only, e.g. Query")
    ip.add_argument("--by-size", action="store_true", help="split each side by the pull request's changed lines")
    ip.add_argument("--json", action="store_true")
    ip.set_defaults(fn=cmd_impact)
    st = rsub.add_parser("stats", help="what the store holds")
    st.add_argument("--top", type=int, default=25)
    st.add_argument("--json", action="store_true")
    st.set_defaults(fn=cmd_stats)
