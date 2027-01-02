"""Command line. From strata-python: `doctor`, `set`, `serve`, and `openapi`.
Keel Core commands: `run` (queue a run), `runs` (list runs), `trace` (export traces.jsonl), and `templates`."""

import argparse
import json
import os
import shlex
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast, get_args

from sqlalchemy import select
from strata_python import cli as shared
from strata_python.tasks import Ticker

from strataagent import __version__, armodds, clients, db, engine, llm, planvalue, service, settings, store, worker
from strataagent import slots as slots_module
from strataagent.authoring import submit as authoring_submit
from strataagent.githubgateway import cli as github_cli
from strataagent.models import ProblemReport, ReportCluster
from strataagent.principals import Named, NamedRule, PrincipalRule, RuleName, TeamRule
from strataagent.review import dispatcher as review_dispatcher
from strataagent.review import queue as review_queue
from strataagent.review import reveal, runbox, shares
from strataagent.review import runtime as review_runtime
from strataagent.reviewdata import cli as review_data_cli
from strataagent.vectorise import agent_harness as vec_agent
from strataagent.vectorise import backends as vec_backends
from strataagent.vectorise import eval_export as vec_eval_export
from strataagent.vectorise import sweep as vec_sweep

if TYPE_CHECKING:
    from fastapi import FastAPI

    from strataagent.diagrams.arms import ArmRow, ArmSummary


def run_server(host: str, port: int) -> None:
    from strataagent.server import app as server_app  # here, so the other commands do not import FastAPI's routes

    server_app.main(["--host", host, "--port", str(port)])


def create_app() -> "FastAPI":
    from strataagent.server.app import create_app as create  # only when `openapi` runs

    return create()


def _rule(text: str) -> PrincipalRule:
    """`@login` is one person, `org/team` a team, anything else a rule name (`principal`, `pr_author`, ...)."""
    if text.startswith("@"):
        return NamedRule(named=Named(id=text[1:]))
    if "/" in text:
        return TeamRule(team=text)
    if text not in get_args(RuleName):
        sys.exit(f"{text!r} is not a rule: use one of {', '.join(get_args(RuleName))}, @login or org/team.")
    return cast(PrincipalRule, text)


def cmd_run(args: argparse.Namespace) -> int:
    try:
        with db.session() as s:
            rec = store.create_run_from_input(
                s,
                store.RunCreateIn(
                    initial_user_message=args.prompt,
                    template_name=args.template,
                    model=args.model,
                    priority=args.priority,
                    ask_user=args.ask_user or None,
                    channel=args.channel,
                    answerable_by=[_rule(r) for r in args.answerable_by] or None,
                    requested_by=args.requested_by,
                ),
            )
            if args.execute:
                rec = worker.step_one(s, rec.id)
    except (ValueError, KeyError) as e:
        sys.exit(str(e))
    if args.json:
        print(rec.model_dump_json())
    else:
        print(f"{rec.status} run #{rec.id} ({rec.model}, priority={rec.priority})")
    return 0


def cmd_worker(args: argparse.Namespace) -> int:
    if args.run is not None:  # one slot's job
        with db.session() as s:
            worker.step_one(s, args.run)
        return 0

    from strataagent import reportclusters, reviewretro
    from strataagent.reviewdata import hints

    with db.sessions() as new_session:
        # The grouping waits on the models service's GPU queue, so it runs on a thread of its own (one at a time) instead of holding the pass.
        grouping = reportclusters.AutoRefresh(
            hints.strata_embedder(base_url=settings.models_url(), app=reportclusters.EMBED_APP),
            session_factory=None if args.once else new_session,
        )

        retros = reviewretro.AutoRetrospect(session_factory=None if args.once else new_session)

        parallel = settings.worker_parallel() if args.parallel is None else args.parallel
        reviews = shlex.split(settings.worker_review_command())
        slots = (
            slots_module.Slots(parallel, Path(settings.SETTINGS.home()) / "slots", reviews)
            if (parallel > 1 or reviews) and not args.once
            else None
        )

        def _pass() -> None:
            with db.session() as s:
                touched = worker.tick(s, cluster_reports=grouping, review_retrospect=retros, slots=slots)
            if args.json:
                print(json.dumps([r.model_dump(mode="json") for r in touched]))
            elif touched:
                for r in touched:
                    print(f"  #{r.id:<4} {r.status:<12} turns={r.turns} job={r.pending_llm_job_id}")

        if args.once:
            _pass()
            return 0
        ticker = Ticker(  # pragma: no cover - long-running loop
            max(0.1, float(args.poll_s)), _pass, name="strata-agent-worker", immediately=True
        )
        ticker.start()  # pragma: no cover
        try:  # pragma: no cover
            threading.Event().wait()
        except KeyboardInterrupt:  # pragma: no cover
            ticker.stop()
        return 0  # pragma: no cover


def cmd_runs(args: argparse.Namespace) -> int:
    with db.session() as s:
        items = store.list_runs(s)
    if args.json:
        print(json.dumps([r.model_dump(mode="json") for r in items], indent=1))
        return 0
    if not items:
        print('  (no runs yet: ./strata-agent run "Describe the task")')
        return 0
    for r in items:
        print(f"  #{r.id:<4} {r.status:<12} {r.priority:<7} {r.model:<20} turns={r.turns} cost=${r.cost_usd:.4f}")
    return 0


def cmd_trace(args: argparse.Namespace) -> int:
    try:
        with db.session() as s:
            text = engine.export_trace_jsonl(s, args.run_id)
    except KeyError as e:
        sys.exit(str(e))
    sys.stdout.write(text)
    return 0


def cmd_transcript(args: argparse.Namespace) -> int:
    try:
        with db.session() as s:
            text = engine.run_transcript(s, args.run_id, max_result_chars=args.max_result_chars)
    except (KeyError, ValueError) as e:
        sys.exit(str(e))
    sys.stdout.write(text + "\n")
    return 0


def cmd_repin(args: argparse.Namespace) -> int:
    try:
        with db.session() as s:
            run = engine.repin_run(s, args.run_id)
            status = run.status
    except (KeyError, ValueError) as e:
        sys.exit(str(e))
    print(f"  run #{args.run_id} re-pinned to the current MCP tool lists and queued ({status})")
    return 0


def cmd_templates(args: argparse.Namespace) -> int:
    with db.session() as s:
        items = store.list_templates(s)
    if args.json:
        print(json.dumps([t.model_dump(mode="json") for t in items], indent=1))
        return 0
    if not items:
        print("  (no templates saved yet)")
        return 0
    for t in items:
        print(f"  #{t.id:<4} {t.name}@{t.version}  model={t.spec.model}  priority={t.spec.priority}")
    return 0


def _split_chars_arg(value: str) -> int:
    """The setting's own rule (0, or 5000 to 150000 characters), so a benchmark arm cannot record a value the product refuses."""
    try:
        return settings.valid_split_chars(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def cmd_review_bench(a: argparse.Namespace) -> int:
    """`review bench`: one benchmark task from the RB_* variables, findings written to RB_OUT (docs/review.md, Benchmark)."""
    import os

    from strataagent.review import bench

    env = dict(os.environ)
    missing = [k for k in ("RB_PR_JSON", "RB_REPO", "RB_OUT") if not env.get(k)]
    if missing:
        sys.exit(f"review bench needs {', '.join(missing)} (see ReviewBench's AGENT_CONTRACT.md)")
    from strataagent.review.profiles import profile

    model = a.model or "free"
    if not a.allow_paid and not settings.is_free_group(model):
        sys.exit(
            f"review bench runs evals on a free group only, not {model!r}: use `free`, `free-small`, `free:<model>` "
            "or pass --allow-paid to spend money on purpose."
        )
    chosen = profile(a.profile)
    client: llm.LlmClient = clients.make_client(settings.models_url(), timeout=settings.review_llm_timeout())
    with db.session() as s:
        out = bench.run_bench_task(
            s,
            env=env,
            model=model,
            llm_client=client,
            enforce_size=not a.no_size_limit,
            passes=a.passes or chosen.passes,
            max_comments=chosen.max_comments
            if a.max_comments is None
            else (None if a.max_comments == 0 else a.max_comments),
            large_prs=not a.no_large,
            large_max_comments=chosen.large_max_comments
            if a.large_max_comments is None
            else (None if a.large_max_comments == 0 else a.large_max_comments),
            split_chars=chosen.split_chars if a.split_chars is None else a.split_chars,
            sandbox=a.sandbox,
            tool_shares=settings.review_tool_shares_options()[0]
            if a.tool_shares is None
            else shares.parse(a.tool_shares),
            tool_reveal=settings.review_tool_reveal_options()[0]
            if a.tool_reveal is None
            else reveal.parse(a.tool_reveal),
            report_findings=a.report_findings,
            effort=a.effort or "",
        )
    Path(env["RB_OUT"]).write_text(json.dumps(out, indent=1))
    print(f"  {len(out['findings'])} finding(s) -> {env['RB_OUT']}")
    return 0


def cmd_review_bench_import(a: argparse.Namespace) -> int:
    """`review bench-import`: keep a judged run folder's scores in the records, for the web app's Benchmark page."""
    from strataagent.review import bench_results

    with db.session() as s:
        try:
            run = bench_results.import_run(
                s,
                Path(a.run_dir),
                name=a.name,
                golden_dir=Path(a.golden) if a.golden else None,
                reviewer_model=a.reviewer_model,
                reviewer_cost_usd=a.reviewer_cost,
                judge_cost_usd=a.judge_cost,
                note=a.note,
            )
        except ValueError as e:
            sys.exit(str(e))
    sc = run.scores
    ratios = " ".join(
        f"{k}={'-' if v is None else f'{v:.1%}'}"
        for k, v in (
            ("GP", sc.grounded_precision),
            ("GR", sc.grounded_recall),
            ("AP", sc.augmented_precision),
            ("AR", sc.augmented_recall),
        )
    )
    print(f"  #{run.id} {run.name}: {run.pr_count} PR(s), {ratios}")
    return 0


def cmd_plan_value(a: argparse.Namespace) -> int:
    """`plan-value refresh` reads the plans and mypriors again; it fails, for the unit's alert, only on a problem not seen last time."""
    if a.plan_value_cmd == "refresh":
        kept, new = planvalue.refresh(settings.acp_google_plan())
    else:
        kept, new = planvalue.read(), []
    for plan, got in sorted(kept.get("plans", {}).items()):
        print(f"{plan:7} {got['name']:22} read {got['read']}  (values: mypriors.com)")
        for model in ("claude-haiku-5.5", "gpt-6.1-terra", "gpt-6.2-sol", "gemini-4-helium"):
            if model in got["models"]:
                print(f"        {model:22} $1 of the plan buys ${got['models'][model]:g} of list-price use")
    for problem in kept.get("problems", {}).values():
        print(f"problem: {problem}; what was read before is still used", file=sys.stderr)
    return 1 if new else 0


def cmd_review_odds(a: argparse.Namespace) -> int:
    group = a.group or settings.review_model()
    members = settings.acp_groups().get(group)
    if not members:
        print(f"{group!r} is not an acp group", file=sys.stderr)
        return 2
    efforts = armodds.agent_efforts(settings.review_effort_paid().split("|"))
    with db.session() as s:
        seen = armodds.history(s, clients.effective_cost(llm.StrataModelsClient(settings.models_url())))
    print(f"{group}: first reviews of the last {armodds.WINDOW_DAYS} days, plans taken as equally unused")
    print(f"{'model':32} {'effort':7} {'reviews':>7} {'score':>6} {'per $':>8} {'adjusted':>8} {'chance':>7}")
    for model, effort, runs, score, per_usd, adjusted, chance in armodds.table(
        [(m.model, m.effort) for m in members], efforts, seen
    ):
        print(f"{model:32} {effort:7} {runs:7d} {score:6.2f} {per_usd:8.1f} {adjusted:8.1f} {chance:7.1%}")
    return 0


def cmd_review(a: argparse.Namespace) -> int:
    """`review run owner/name#123`, `review poll`, `review list`: reviews of GitHub pull requests (docs/review.md)."""
    if a.review_cmd == "list":
        with db.session() as s:
            rows = review_dispatcher.recent(s, limit=a.limit)
        if a.json:
            print(json.dumps([r.model_dump(mode="json") for r in rows], indent=1))
            return 0
        if not rows:
            print("  (no reviews yet: strata-agent review run owner/name#123)")
        for r in rows:
            print(
                f"  {r.repo}#{r.number:<5} {r.head_sha[:8]} {r.status:<10} "
                f"findings={r.findings_total} posted={r.findings_posted} {r.detail[:60]}"
            )
        return 0
    if a.review_cmd == "queue":
        with db.session() as s:
            items = [
                {
                    "repo": i.repo,
                    "number": i.number,
                    "status": i.status,
                    "reason": i.reason,
                    "worker": i.claimed_by,
                    "enqueued": i.enqueued.isoformat(),
                }
                for i in review_queue.listing(s)
            ]  # read inside the session: the rows are detached once it closes
        if a.json:
            print(json.dumps(items, indent=1))
            return 0
        for i in items:
            print(
                f"  {i['repo']}#{i['number']:<5} {i['status']:<8} {str(i['enqueued'])[11:19]} {i['worker'] or '-':<14} {i['reason']}"
            )
        if not items:
            print("  the review queue is empty")
        return 0
    if a.post and a.dry_run:
        sys.exit("--post and --dry-run contradict each other: choose one.")
    try:
        rt = review_runtime.make_runtime(
            post=True if a.post else (False if a.dry_run else None), model=a.model, diff_format=a.diff_format
        )
        review_runtime.require_token_for_post(rt)
        client: llm.LlmClient = clients.make_client(
            settings.models_url(), timeout=settings.review_llm_timeout(), backend=settings.review_llm_backend()
        )
        with db.session() as s:
            if a.review_cmd == "run":
                repo, number = review_runtime.parse_ref(a.ref)
                row = review_dispatcher.review_pr(
                    s,
                    rt,
                    repo,
                    number,
                    llm_client=client,
                    review_bots=a.bots,
                    force=a.force,
                    fresh=a.fresh,
                    allow_closed=a.dry_run,  # history is only ever reviewed without posting
                    at_sha=a.at or "",
                )
                rows = [row] if row is not None else []
            elif a.review_cmd == "work":
                rows = review_dispatcher.work(
                    s,
                    rt,
                    llm_client=client,
                    worker=a.worker or f"worker-{os.getpid()}",
                    max_items=a.max,
                    review_bots=a.bots,
                    since=settings.review_since(),
                    check_mentions=not a.no_mentions,
                    session_factory=db.session,
                    settle=settings.review_settle(),
                )
            elif a.review_cmd == "enqueue":
                repos = a.repo or settings.review_repos()
                if not repos:
                    sys.exit(
                        "Name repositories: --repo owner/name, or `strata-agent set review_repos owner/a,owner/b`."
                    )
                added = review_dispatcher.enqueue_pass(
                    s,
                    rt,
                    review_dispatcher.expand_repos(rt.gh, repos),
                    settle=settings.review_settle(),
                    since=settings.review_since(),
                    check_mentions=not a.no_mentions,
                )
                waiting = review_queue.waiting(s)
                if a.json:
                    print(json.dumps({"added": [list(x) for x in added], "waiting": waiting}, indent=1))
                else:
                    for repo, number, outcome in added:
                        print(f"  {repo}#{number} {outcome}")
                    print(f"  {waiting} waiting in the review queue")
                return 0
            else:
                repos = a.repo or settings.review_repos()
                if not repos:
                    sys.exit(
                        "Name repositories: --repo owner/name, or `strata-agent set review_repos owner/a,owner/b`."
                    )
                rows = review_dispatcher.poll(
                    s,
                    rt,
                    review_dispatcher.expand_repos(rt.gh, repos),
                    llm_client=client,
                    max_reviews=a.max,
                    review_bots=a.bots,
                    settle=settings.review_settle(),
                    since=settings.review_since(),
                    workers=a.workers or settings.review_workers(),
                    session_factory=db.session,
                    check_mentions=not a.no_mentions,
                )
            out = [review_dispatcher.summarise(r) for r in rows]
    except (ValueError, KeyError) as e:
        sys.exit(str(e))
    if a.json:
        print(json.dumps(out, indent=1))
    else:
        for o in out:
            print(f"  {o['repo']}#{o['number']} {o['head_sha'][:8]} {o['status']} {o['detail']}")
        if not out:
            print("  nothing new to review")
    return 0


def cmd_vectorise(args: argparse.Namespace) -> int:
    if args.vec_cmd == "backends":
        info = vec_backends.list_backends()
        if args.json:
            print(json.dumps([b.model_dump(mode="json") for b in info], indent=1))
            return 0
        for b in info:
            status = b.version or "available" if b.available else "missing"
            print(f"  {b.name:<12} {status}")
        return 0
    if args.vec_cmd == "seed":
        with db.session() as s:
            items = vec_sweep.seed_starter_corpus(s)
        if args.json:
            print(json.dumps([i.model_dump(mode="json") for i in items], indent=1))
            return 0
        for i in items:
            print(f"  #{i.id:<4} {i.name:<18} {i.stratum:<12} {i.width}x{i.height}")
        return 0
    if args.vec_cmd == "import":
        added: list[vec_sweep.VectorItemSummary] = []
        with db.session() as s:
            for path in args.path:
                name = args.name if args.name and len(args.path) == 1 else Path(path).stem
                try:
                    data = Path(path).read_bytes()
                    added.append(
                        vec_sweep.import_raster_item(
                            s, name, data, stratum=args.stratum, description=args.description, max_side=args.max_side
                        )
                    )
                except (OSError, ValueError) as e:
                    sys.exit(f"{path}: {e}")
        if args.json:
            print(json.dumps([i.model_dump(mode="json") for i in added], indent=1))
            return 0
        for i in added:
            print(f"  #{i.id:<4} {i.name:<18} {i.stratum:<12} {i.width}x{i.height}")
        return 0
    if args.vec_cmd == "sweep":
        with db.session() as s:
            items = vec_sweep.list_items(s)
            if args.item:
                items = [i for i in items if i.name == args.item]
                if not items:
                    sys.exit(f"No vectorisation item named {args.item!r}.")
            results: list[vec_sweep.VectorItemDetail] = []
            for item in items:
                try:
                    results.append(vec_sweep.run_baseline_sweep(s, item.id, backends=args.backend or None))
                except (KeyError, ValueError, RuntimeError) as e:
                    sys.exit(str(e))
        if args.json:
            print(json.dumps([r.model_dump(mode="json") for r in results], indent=1))
            return 0
        for r in results:
            best = f"{r.item.best_iou:.3f}" if r.item.best_iou is not None else "n/a"
            print(f"  #{r.item.id:<4} {r.item.name:<18} candidates={len(r.candidates)} best_iou={best}")
        return 0
    if args.vec_cmd == "agent":
        with db.session() as s:
            items = [i for i in vec_sweep.list_items(s) if i.name == args.item]
            if not items:
                sys.exit(f"No vectorisation item named {args.item!r}.")
            try:
                res = vec_agent.run_agent_arm(
                    s,
                    items[0].id,
                    arm=args.arm,
                    policy=args.policy,
                    model=args.model,
                    priority=args.priority,
                    max_turns=args.max_turns,
                )
            except (KeyError, ValueError, RuntimeError) as e:
                sys.exit(str(e))
        if args.json:
            print(res.model_dump_json(indent=1))
            return 0
        # No candidate means the run is parked on a batch job, or ended without agent-attributable output (a harness
        # run that applied nothing records nothing, so the baseline is not credited to the model).
        if res.candidate:
            iou = f"{res.candidate.metrics.foreground_iou:.3f}"
        else:
            iou = "parked" if res.run.status in ("queued", "running", "waiting_llm", "waiting_tool") else "none"
        print(f"  run #{res.run.id} {res.arm} status={res.run.status} iou={iou} cost=${res.run.cost_usd:.4f}")
        return 0
    if args.vec_cmd == "report":
        with db.session() as s:
            rep = vec_agent.build_pilot_report(s)
        if args.json:
            print(rep.model_dump_json(indent=1))
            return 0
        print(f"Corpus: {rep.total_items} items, {rep.total_candidates} candidates")
        for a in rep.arms:
            print(
                f"  {a.backend}:{a.preset:<12} n={a.items:<3} pareto={a.pareto_count:<3} "
                f"iou={a.mean_iou:.3f} segs={a.mean_segments:.1f} gzip={a.mean_gzip_bytes:.0f}B"
            )
        return 0
    if args.vec_cmd == "export-eval":
        with db.session() as s:
            try:
                summary = vec_eval_export.export_vectorise_eval(
                    s,
                    experiment_name=args.name,
                    dataset_name=args.dataset,
                    baseline=args.baseline,
                    candidates=args.candidate or None,
                    policy=args.policy,
                    base_url=args.models_url,
                )
            except (KeyError, ValueError, RuntimeError) as e:
                sys.exit(str(e))
        if args.json:
            print(summary.model_dump_json(indent=1))
            return 0
        print(
            f"Exported eval {summary.experiment!r} (dataset={summary.dataset!r}, items={summary.items}, "
            f"baseline={summary.baseline!r}, candidates={summary.candidates}, outputs={summary.recorded_outputs})"
        )
        return 0
    return 0  # pragma: no cover


def cmd_lesson_specs(a: argparse.Namespace) -> int:
    """Write one lesson spec per factual or conceptual skill of a curriculum export, ready for `lesson`."""
    from strata_python import lessonspec

    try:
        graph = lessonspec.load_curriculum(a.curriculum)
        specs = (
            [lessonspec.build_spec(graph, a.skill)] if a.skill else lessonspec.build_specs(graph, subjects=a.subject)
        )
    except (OSError, ValueError) as e:
        sys.exit(str(e))
    if a.band:
        specs = [sp for sp in specs if sp.band in a.band]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for sp in specs:
        (out / f"{sp.skill}.json").write_text(json.dumps(sp.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  wrote {len(specs)} lesson specs to {out}")
    return 0


def _note_files(paths: Sequence[str]) -> list[str]:
    try:  # read once, before any run: a typo is an error, not a traceback halfway through the kits
        return [Path(f).read_text(encoding="utf-8").strip() for f in paths]
    except OSError as e:
        sys.exit(f"--note-file: {e}")


def _round_cases(a: argparse.Namespace) -> int:
    """Score the reviewer on the rounds of a folder's `cases.json` (docs/round-review.md, "Cases")."""
    from strataagent.roundreview import cases
    from strataagent.roundreview import harness as rr
    from strataagent.roundreview.findings import Finding

    if len(a.kits) < 2:
        sys.exit("usage: strata-agent round-review cases FOLDER [CASE ...] [--counted-only]")
    notes = [*a.note, *_note_files(a.note_file)]

    def review(kit: Path) -> tuple[list[Finding], float]:
        with db.session() as s:
            res = rr.run_round_review(
                s, kit, model=a.model, solver_model=a.solver_model, max_turns=a.max_turns, max_cost_usd=a.max_cost,
                audio=a.audio, extra_notes=notes,
            )  # fmt: skip
            if not res.summary:
                raise cases.Unfinished(
                    f"the review did not finish (run #{res.run.id}, {res.run.status})", float(res.run.cost_usd)
                )
            return [Finding.model_validate(f.model_dump()) for f in res.findings], res.run.cost_usd

    try:
        done = cases.run(Path(a.kits[1]), None if a.counted_only else review, a.kits[2:])
    except ValueError as e:
        sys.exit(str(e))
    print(json.dumps([r.model_dump() for r in done], indent=1) if a.json else cases.told(done))
    return 0 if all(r.passed for r in done) else 1


def cmd_round_review(a: argparse.Namespace) -> int:
    """Review kits of Flashtap rounds, run batch `--templates` triage, or trigger `refine` handoff."""
    from strataagent.roundreview import harness as rr
    from strataagent.roundreview import triage

    if a.kits and a.kits[0] == "refine":
        if len(a.kits) < 2:
            sys.exit("usage: strata-agent round-review refine <verdict_id_or_template_id> [--flashtap-url URL] ...")
        target = a.kits[1]
        verdict_id = int(target) if target.isdigit() else None
        template_id = None if verdict_id is not None else target
        with db.session() as s:
            try:
                queued = triage.queue_refinement(
                    s,
                    verdict_id=verdict_id,
                    template_id=template_id,
                    version=a.version,
                    flashtap_url=a.flashtap_url,
                    model=a.model,
                    review_model=a.review_model,
                    sanity_model=a.sanity_model,
                    max_turns=a.max_turns,
                    max_cost_usd=a.max_cost,
                    execute=a.execute,
                )
            except (KeyError, ValueError, RuntimeError) as e:
                sys.exit(str(e))
        if a.json:
            print(queued.model_dump_json(indent=1))
        else:
            print(
                f"  queued refinement run #{queued.run_id} ({queued.status}) for {queued.template_id}"
                + (f"@{queued.starting_version}" if queued.starting_version is not None else "")
            )
        return 0

    if a.kits and a.kits[0] == "cases":
        return _round_cases(a)

    if a.made:
        from strataagent.roundreview import made

        made_req = made.MadeBatchIn(
            flashtap_url=a.flashtap_url,
            limit=a.limit,
            max_cost_usd=a.budget,
            max_item_cost_usd=a.max_cost,
            model=a.model,
            solver_model=a.solver_model,
            max_turns=a.max_turns,
        )
        with db.session() as s:
            try:
                done = made.review_made(s, made_req)
            except (KeyError, ValueError, RuntimeError) as e:
                sys.exit(str(e))
        if a.json:
            print(done.model_dump_json(indent=1))
        else:
            for r in done.reviews:
                kept = ", ".join(f"{k} {v}" for k, v in r.flashtap.items() if isinstance(v, int))
                print(
                    f"  {r.template_id}@{r.version}: {r.rounds} rounds, {r.findings} findings, ${r.cost_usd:.4f}"
                    + (f" ({kept})" if kept else "")
                    + (f" NOT REVIEWED, handed back as major: {r.unreviewed}" if r.unreviewed and r.posted else "")
                    + (f" ERROR {r.error}" if r.error else "")
                )
                for n in r.not_looked:
                    print(f"    {n}")
            withdrawn = sum(bool(r.unreviewed) and r.posted for r in done.reviews)
            print(
                f"  templates waiting={done.waiting} reviewed={sum(r.posted for r in done.reviews) - withdrawn} "
                f"could not be reviewed={withdrawn} "
                f"spent=${done.spent_usd:.4f}" + (f" stopped={done.stopped_reason}" if done.stopped_reason else "")
            )
        return 1 if any(r.error for r in done.reviews) else 0

    if a.templates:
        req = triage.TriageBatchIn(
            flashtap_url=a.flashtap_url,
            status=a.status,
            band=a.band,
            only_unreviewed=a.only_unreviewed,
            limit=a.limit,
            concurrency=a.concurrency,
            max_cost_usd=a.budget,
            max_item_cost_usd=a.max_cost,
            model=a.model,
            second_model=a.second_model,
            solver_model=a.solver_model,
            sanity_model=a.sanity_model,
            audio=a.audio,
            verify_seeds=a.verify_seeds,
            max_turns=a.max_turns,
        )
        with db.session() as s:
            try:
                batch = triage.run_batch_triage(s, req)
            except (KeyError, ValueError, RuntimeError) as e:
                sys.exit(str(e))
        if a.out:
            out_dir = Path(a.out)
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "triage-summary.json").write_text(batch.model_dump_json(indent=1), encoding="utf-8")
        if a.json:
            print(batch.model_dump_json(indent=1))
        else:
            for v in batch.verdicts:
                print(
                    f"  #{v.id:<4} {v.template_id}@{v.version} [{v.band or '-'}] {v.verdict:<18} "
                    f"perfect={v.perfect_review} err={v.verify_errors} warn={v.verify_warnings} "
                    f"dom={v.render_defects} find={v.review_findings} cost=${v.cost_usd:.4f}"
                )
            for err in batch.errors:
                print(f"  ERROR {err['template_id']}: {err['error']}")
            print(
                f"  processed={batch.processed}/{batch.total_candidates} skipped={batch.skipped} "
                f"spent=${batch.spent_usd:.4f}" + (f" stopped={batch.stopped_reason}" if batch.stopped_reason else "")
            )
        return 1 if batch.errors else 0

    if not a.kits:
        sys.exit("Pass kit folders, `--templates`, `--made`, or `refine <verdict_id_or_template_id>`.")

    out = Path(a.out) if a.out else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    note_files = _note_files(a.note_file)
    bad = 0
    for kit in map(Path, a.kits):
        with db.session() as s:
            try:
                res = rr.run_round_review(
                    s,
                    kit,
                    model=a.model,
                    solver_model=a.solver_model,
                    max_turns=a.max_turns,
                    max_cost_usd=a.max_cost,
                    audio=a.audio,
                    extra_notes=[*a.note, *note_files],
                )
            except (KeyError, ValueError, RuntimeError) as e:
                sys.exit(str(e))
        if out and res.summary:
            (out / f"{res.kind}.json").write_text(res.model_dump_json(indent=1), encoding="utf-8")
            (out / f"{res.kind}.md").write_text(rr.to_markdown(res), encoding="utf-8")
        bad += not res.summary
        if a.json:
            print(res.model_dump_json(indent=1))
        else:
            by = {
                sev: sum(1 for f in res.findings if f.severity == sev) for sev in ("blocker", "major", "minor", "nit")
            }
            print(
                f"  {res.kind}: run #{res.run.id} status={res.run.status} findings={len(res.findings)} "
                f"(blocker {by['blocker']}, major {by['major']}, minor {by['minor']}, nit {by['nit']}) cost=${res.run.cost_usd:.4f}"
            )
            for n in [*res.notes, *res.not_looked]:
                print(f"    {n}")
    return 1 if bad else 0


def cmd_lesson(a: argparse.Namespace) -> int:
    """Write a lesson for each spec: the author iterates until the code checks, the curriculum judge and the sanity reader pass."""
    from strataagent.lessons import harness as lesson_harness

    out = Path(a.out) if a.out else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    approved = 0
    for src in map(Path, a.specs):
        if not src.is_file():
            sys.exit(f"No such spec: {src}")
        spec = json.loads(src.read_text(encoding="utf-8"))
        with db.session() as s:
            try:
                res, lesson = lesson_harness.run_lesson(
                    s,
                    spec,
                    model=a.model,
                    judge_model=a.judge_model,
                    sanity_model=a.sanity_model,
                    priority=a.priority,
                    max_turns=a.max_turns,
                    max_cost_usd=a.max_cost,
                )
            except (KeyError, ValueError, RuntimeError) as e:
                sys.exit(str(e))
        if lesson is not None and out:
            (out / f"{spec.get('skill', src.stem)}.json").write_text(
                json.dumps(lesson, ensure_ascii=False, indent=1), encoding="utf-8"
            )
        approved += res.approved
        if a.json:
            print(res.model_dump_json(indent=1))
        else:
            print(
                f"  {src.name}: run #{res.run.id} status={res.run.status} approved={res.approved} judgements={res.judgements} "
                f"sanity={res.sanity_runs} unchecked={','.join(res.unchecked_claims) or '-'} cost=${res.run.cost_usd:.4f}"
            )
            for n in res.notes:
                print(f"    {n}")
    return 0 if approved == len(a.specs) else 1


def cmd_story(a: argparse.Namespace) -> int:
    """Write a story to a spec: the author iterates until the code checks, a blind judge, a sanity reader and a structure reading all pass."""
    from strataagent.stories import harness as story_harness

    src = Path(a.spec)
    if not src.is_file():
        sys.exit(f"No such spec: {src}")
    spec = json.loads(src.read_text(encoding="utf-8"))
    with db.session() as s:
        try:
            res, story = story_harness.run_story(
                s,
                spec,
                model=a.model,
                judge_model=a.judge_model,
                sanity_model=a.sanity_model,
                priority=a.priority,
                max_turns=a.max_turns,
                max_cost_usd=a.max_cost,
            )
        except (KeyError, ValueError, RuntimeError) as e:
            sys.exit(str(e))
    if story is not None and a.out:
        Path(a.out).write_text(json.dumps(story, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.json:
        print(res.model_dump_json(indent=1))
        return 0 if res.approved else 1
    print(
        f"  run #{res.run.id} status={res.run.status} judgements={res.judgements} sanity={res.sanity_runs} structure={res.structure_runs} cost=${res.run.cost_usd:.4f}"
    )
    for note in res.notes:
        print(f"  {note}")
    print("  approved: all four checks passed" if res.approved else "  not approved")
    return 0 if res.approved else 1


def cmd_author(a: argparse.Namespace) -> int:
    """Write an artifact of any registered kind to a brief (docs/authoring.md): the author iterates until the kind's checks pass."""
    from strataagent.authoring import inputs as authoring_inputs
    from strataagent.authoring import runner as authoring_runner

    try:
        kind = authoring_submit.kind_named(a.kind)
    except ValueError as e:
        sys.exit(str(e))
    src = Path(a.brief)
    if not src.is_file():
        sys.exit(f"No such brief: {src}")
    brief = json.loads(src.read_text(encoding="utf-8"))
    models = {**kind.default_models(), **dict(x.split("=", 1) for x in a.models)}
    with db.session() as s:
        try:
            # The same way in as `submit`: files become artifacts and the brief goes through the service's intake.
            # Only the stepping differs: this process runs the code in this folder.
            brief = authoring_inputs.upload_named_files(
                kind, brief, lambda data, _type: authoring_inputs.store_upload(s, data).sha256
            )
            brief = authoring_submit.intake(s, kind, brief, version=a.version)
            if a.flashtap_url:
                brief["_flashtap_url"] = a.flashtap_url
            res, artifact = authoring_runner.run_authoring(
                s,
                kind,
                brief,
                models=models,
                max_turns=a.max_turns,
                max_cost_usd=a.max_cost,
                code_mode=a.code_mode,
                max_seconds=a.max_minutes * 60 if a.max_minutes else None,
            )
        except (KeyError, ValueError, RuntimeError) as e:
            sys.exit(str(e))
    if artifact is not None and a.out:
        Path(a.out).write_text(json.dumps(artifact, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.json:
        print(res.model_dump_json(indent=1))
        return 0 if res.approved else 1
    print(
        f"  run #{res.run.id} authoring run #{res.authoring_run_id} status={res.run.status} candidates={res.candidates} "
        f"calls={res.calls} cost=${res.run.cost_usd:.4f}"
    )
    for note in res.notes:
        print(f"  {note}")
    print("  approved: every check passed" if res.approved else "  not approved")
    return 0 if res.approved else 1


def cmd_submit(a: argparse.Namespace) -> int:
    """Queue an authoring run on the running service, so the deployed worker runs it (docs/authoring.md)."""
    src = Path(a.brief)
    if not src.is_file():
        sys.exit(f"No such brief: {src}")
    from strataagent.authoring import inputs as authoring_inputs

    base = (a.url or settings.service_url()).rstrip("/")

    def upload(data: bytes, media_type: str) -> str:
        return str(service.call(f"{base}/api/artifacts", data, content_type=media_type)["sha256"])

    try:
        brief = authoring_inputs.upload_named_files(
            authoring_submit.kind_named(a.kind), json.loads(src.read_text(encoding="utf-8")), upload
        )
    except (ValueError, service.ServiceError) as e:
        sys.exit(str(e))
    body: dict[str, object] = {
        "kind": a.kind,
        "brief": brief,
        "models": dict(x.split("=", 1) for x in a.models),
        "version": a.version,
        "draft": not a.no_draft,
        "max_turns": a.max_turns,
        "max_cost_usd": a.max_cost,
        "max_minutes": a.max_minutes,
        "experiment": a.experiment,
        "priority": a.priority,
        "code_mode": a.code_mode,
    }
    try:
        run = service.call(f"{base}/api/authoring", body)
        while a.wait and run["status"] not in engine.TERMINAL_STATUSES:
            time.sleep(a.poll_s)
            run = service.call(f"{base}/api/runs/{run['id']}")
    except service.ServiceError as e:
        sys.exit(str(e))
    print(json.dumps(run, indent=1) if a.json else f"  run #{run['id']} {run['status']} model={run['model']}")
    return 1 if a.wait and run["status"] != "done" else 0


def cmd_diagram(a: argparse.Namespace) -> int:
    """Draw a diagram from a written brief: the author builds named shapes, a second model judges each step."""
    from strata_python.svg import render

    from strataagent.diagrams import harness as diagram_harness
    from strataagent.diagrams.brief import DiagramBrief

    src = Path(a.brief)
    if not src.is_file():
        sys.exit(f"No such brief: {src}")
    try:
        brief = DiagramBrief.model_validate_json(src.read_text())
    except ValueError as e:
        sys.exit(f"The brief is not valid: {e}")
    with db.session() as s:
        try:
            res = diagram_harness.run_diagram(
                s,
                brief,
                judge_review=a.judge_review,
                model=a.model,
                judge_model=a.judge_model,
                allow_paid=a.allow_paid,
                arm=a.arm,
                profile=a.profile,
                font_files=a.font or None,
                priority=a.priority,
                max_turns=a.max_turns,
                max_cost_usd=a.max_cost,
                retrospect=not a.no_retrospective,
            )
        except (KeyError, ValueError, RuntimeError) as e:
            sys.exit(str(e))
        if res.svg_sha256 is not None and a.out:
            from strataagent import artifacts

            _, data = artifacts.read_bytes(s, res.svg_sha256)
            Path(a.out).write_bytes(data)
            if a.png:
                fonts = diagram_harness.resolve_fonts(brief, a.font or None)
                Path(a.png).write_bytes(render.render_svg_to_png(data.decode(), font_files=fonts))
    if a.json:
        print(res.model_dump_json(indent=1))
        return 0 if res.svg_sha256 is not None and not res.problems else 1
    print(f"  run #{res.run.id} status={res.run.status} judgements={res.judgements} cost=${res.run.cost_usd:.4f}")
    for note in res.notes:
        print(f"  {note}")
    for problem in res.problems:
        print(f"  code check: {problem}")
    if a.out and res.svg_sha256 is not None:
        print(f"  wrote {a.out}")
    for f in res.findings:
        print(f"  [{f.priority}] {f.subject_kind}:{f.subject_name}: {f.expected}")
    return 0 if res.svg_sha256 is not None and not res.problems else 1


def _tier_of(file: Path) -> int | None:
    """The difficulty tier a corpus brief file names (`t<tier>-<slug>.json`)."""
    n = file.name
    return int(n[1]) if len(n) > 2 and n[0] == "t" and n[1].isdigit() and n[2] == "-" else None


def _print_arm_tables(rows: "list[ArmRow]") -> None:
    """Quality and cost side by side per arm, overall and per difficulty tier: met share, mean quality, list cost per run
    and per success, tokens, agent steps and tool calls over the run tree, and `*` for the arms nothing else beats on quality and cost together."""
    from strataagent.diagrams import arms

    def table(title: str, summary: "list[ArmSummary]") -> None:
        print(title)
        print(
            f"  {'arm':20} {'met':>9} {'fidelity':>8} {'quality':>8} {'$/run':>9} {'$/met':>9} {'tokens':>8} {'steps':>6} {'tools':>6}"
        )
        for x in summary:
            per_met = f"{x.list_cost_per_met_usd:.4f}" if x.list_cost_per_met_usd is not None else "-"
            quality = f"{x.mean_quality:.2f}" if x.mean_quality is not None else "-"
            fid = f"{x.mean_fidelity:.2f}" if x.mean_fidelity is not None else "-"
            print(
                f"{'*' if x.on_frontier else ' '} {x.arm:20} {x.met:>3}/{x.runs:<3}{x.met_share:>4.0%} {fid:>8} {quality:>8} "
                f"{x.mean_list_cost_usd:>9.4f} {per_met:>9} {x.mean_tokens:>8} {x.mean_steps:>6} {x.mean_tool_calls:>6}"
                + (f"  ({x.failed_to_run} did not run)" if x.failed_to_run else "")
                + (f"  ({x.infra_failures} left out: model service down)" if x.infra_failures else "")
            )
        print()

    table("All briefs (list-price cost; * = on the quality and cost frontier)", arms.summarise(rows))
    for tier in sorted({r.tier for r in rows if r.tier is not None}):
        table(f"Tier {tier}", arms.summarise(rows, tier=tier))


def cmd_diagram_export(a: argparse.Namespace) -> int:
    """Write the final drawing of every run of the named experiments, one folder per arm (see `diagrams/export.py`)."""
    from strataagent.diagrams import export

    briefs = {
        json.loads(f.read_text())["title"]: f.stem
        for f in sorted(Path(a.corpus).rglob("*.json"))
        if f.name != "index.json"
    }
    with db.session() as s:
        renames: dict[tuple[str, str], str] = {}
        for item in cast(list[str], a.rename or []):
            key, _, new = item.partition("=")
            experiment, _, arm = key.partition(":")
            if not (experiment and arm and new):
                raise SystemExit(f"--rename {item!r}: give EXPERIMENT:ARM=NEW, each part non-empty.")
            renames[(experiment, arm)] = new
        manifest = export.export(s, a.experiment, Path(a.out), briefs, rename=renames)
    print(f"{len(manifest['drawings'])} drawings of {len(manifest['briefs'])} briefs in {a.out}")
    return 0


def cmd_diagram_overview(a: argparse.Namespace) -> int:
    """Write a copy of a corpus folder in which every brief has a layout overview, written by a model that reads the whole specification."""
    from strataagent import settings
    from strataagent.diagrams import overview

    tiers = {t.strip() for t in str(a.tier).split(",")} if a.tier else None
    client = clients.make_client(base_url=settings.models_url())
    with db.session() as s:
        done = overview.add_to_corpus(
            s,
            Path(a.corpus),
            Path(a.out),
            model=a.model,
            client=client,
            tiers=tiers,
            experiment=a.experiment,
            drawings=Path(a.drawings) if a.drawings else None,
        )
    print(f"{len(done)} briefs with an overview in {a.out}")
    return 0


def cmd_diagram_report(a: argparse.Namespace) -> int:
    """Re-read the diagram runs in the database (or a result file) as quality and cost tables, per arm and per tier."""
    from strataagent.diagrams import arms

    with db.session() as s:
        rows = arms.rows_from_db(s, experiment=a.experiment)
    tiers: dict[str, int] = {}
    for f in sorted(Path(a.corpus).glob("t*.json")) if a.corpus else []:
        tier = _tier_of(f)
        if tier is not None:
            tiers[json.loads(f.read_text())["title"]] = tier
    for r in rows:
        r.tier = tiers.get(r.brief)
    if a.out:
        summary = arms.summarise(rows)
        Path(a.out).write_text(
            json.dumps(
                {
                    "rows": [r.model_dump(mode="json") for r in rows],
                    "summary": [x.model_dump(mode="json") for x in summary],
                },
                indent=1,
            )
        )
    _print_arm_tables(rows)
    return 0


def cmd_diagram_score(a: argparse.Namespace) -> int:
    """Give every finished diagram run that has no fidelity score one (the strict vision scorer, `diagrams/fidelity.py`)."""
    from strataagent.diagrams import arms

    with db.session() as s:
        try:
            got = arms.score_unscored(s, model=a.model, allow_paid=a.allow_paid)
        except ValueError as e:
            sys.exit(str(e))
    for run_id, value, error in got:
        print(f"  run #{run_id}: " + (f"fidelity {value:.2f}" if value is not None else f"not scored: {error}"))
    print(f"scored {sum(1 for _, v, _ in got if v is not None)} of {len(got)}")
    return 0 if all(v is not None for _, v, _ in got) else 1


def cmd_diagram_search(a: argparse.Namespace) -> int:
    """Find which author, judge and scorer models do best together by simulated annealing (diagrams/search.py), not by running every combination."""
    from strataagent.diagrams import harness, search
    from strataagent.diagrams.brief import DiagramBrief

    files: list[Path] = []
    tiers: set[str] = {t.strip() for t in str(a.tier).split(",")} if a.tier else set()
    for name in a.briefs:
        src = Path(name)
        files += (
            [f for f in sorted(src.glob("*.json")) if f.name != "index.json" and (not tiers or f.name[1:2] in tiers)]
            if src.is_dir()
            else [src]
        )
    briefs: list[DiagramBrief] = []
    for src in files:
        try:
            briefs.append(DiagramBrief.model_validate_json(src.read_text()))
        except (OSError, ValueError) as e:
            sys.exit(f"{src} is not a valid brief: {e}")
    if not briefs:
        sys.exit("No briefs.")

    def models(v: str) -> tuple[str, ...]:
        return tuple(m.strip() for m in v.split(",") if m.strip())

    from strata_python import search as shared

    scorers = models(a.scorers or a.judges)
    space = search.space(models(a.authors), models(a.judges), scorers)
    if a.reference in scorers:
        print(
            f"note: the reference scorer {a.reference} is also one of the scorers searched; its own scores are used as they are"
        )
    if not a.allow_paid and not harness.is_free_group(
        a.reference
    ):  # the reference spends a call per drawing like any scorer
        sys.exit(
            f"The reference model {a.reference!r} is not in a free group: use a free model, or pass --allow-paid to spend money on purpose."
        )
    ev = search.evaluator(
        briefs,
        reference=a.reference,
        experiment=a.experiment,
        allow_paid=a.allow_paid,
        workers=a.parallel,
        max_turns=a.max_turns,
        max_cost_usd=a.run_cost,
        arm=a.arm,
    )
    try:
        records, trail = shared.anneal(
            space,
            [b.title for b in briefs],
            ev,
            steps=a.steps,
            probe=a.probe,
            top_up=a.top_up,
            margin=a.margin,
            cost_weight=a.cost_weight,
            t0=a.temperature,
            cooling=a.cooling,
            seed=a.seed,
            max_cost=a.max_cost,
            log=print,
        )
    except ValueError as e:
        sys.exit(str(e))
    ranked = shared.ranking(records, cost_weight=a.cost_weight)
    print()
    print("ranking (reference fidelity; own gap = the combination's scorer's distance from the reference):")
    for r in ranked:
        gap = r.gap()
        print(
            f"  {r.mean or 0:.3f} on {r.n:2}  {search.label(r.point)}  ${r.cost_per_run or 0:.4f}/run (total ${r.cost:.3f}, measuring ${r.overhead:.3f})"
            + (f"  own gap {gap:.3f}" if gap is not None else "")
        )
    if a.out:
        Path(a.out).write_text(
            json.dumps(
                {
                    "experiment": a.experiment,
                    "reference": a.reference,
                    "seed": a.seed,
                    "combos": [
                        {
                            "author": r.point[0],
                            "judge": r.point[1],
                            "scorer": r.point[2],
                            "mean": r.mean,
                            "n": r.n,
                            "cost": r.cost,
                            "measuring_cost": r.overhead,
                            "cost_per_run": r.cost_per_run,
                            "value": r.value(a.cost_weight),
                            "fidelity": r.values,
                            "own": r.aux,
                            "gap": r.gap(),
                        }
                        for r in shared.ranking(records, min_n=0, cost_weight=a.cost_weight)
                    ],
                    "steps": [
                        {
                            "index": t.index,
                            "combo": search.label(t.point),
                            "briefs": t.items,
                            "value": t.value,
                            "accepted": t.accepted,
                            "temperature": t.temperature,
                            "best": search.label(t.best) if t.best else None,
                        }
                        for t in trail
                    ],
                },
                indent=1,
            )
        )
    return 0


def cmd_diagram_arms(a: argparse.Namespace) -> int:
    """Run the same briefs through the chosen arms (default shapes and svg; `--ladder` for the five-step ladder) and say which met them more often."""
    from strataagent.diagrams import arms
    from strataagent.diagrams.brief import DiagramBrief

    briefs: list[DiagramBrief] = []
    files: list[Path] = []
    tier_of_title: dict[str, int] = {}
    for name in a.briefs:
        src = Path(name)
        if src.is_dir():  # a corpus folder: every brief in it, optionally only some tiers (file names start t<tier>-)
            tiers: set[str] = {t.strip() for t in str(a.tier).split(",")} if a.tier else set()
            files += [
                f for f in sorted(src.glob("*.json")) if f.name != "index.json" and (not tiers or f.name[1:2] in tiers)
            ]
        else:
            files.append(src)
    if a.look:
        from strataagent.diagrams import looks

        try:
            looks.resolve(a.look)
        except ValueError as e:
            sys.exit(f"--look: {e}")
    for src in files:
        if not src.is_file():
            sys.exit(f"No such brief: {src}")
        try:
            brief = DiagramBrief.model_validate_json(src.read_text())
            briefs.append(brief.with_look(a.look) if a.look else brief)
        except ValueError as e:
            sys.exit(f"{src} is not a valid brief: {e}")
        tier = _tier_of(src)
        if tier is not None:
            tier_of_title[briefs[-1].title] = tier
    chosen: list[str] = list(arms.LADDER) if a.ladder else (a.arms.split(",") if a.arms else ["shapes", "svg"])
    for arm in chosen:
        if arms.specialist_model(arm) is not None:
            continue
        try:
            arms.parse_arm(arm)
        except ValueError as e:
            sys.exit(str(e))
    earlier: list[ArmRow] = []
    attempts: dict[tuple[str, str, int], int] | None = None
    with db.session() as s, db.sessions() as session_factory:
        if a.resume:  # carry on: runs already in the database count, and only the missing ones run
            attempts = arms.comparison_attempts(s, experiment=a.experiment)
            earlier = [
                r
                for r in arms.rows_from_db(s, experiment=a.experiment)
                if not r.infra and r.brief in {b.title for b in briefs}
            ]
        rows = arms.compare(
            s,
            briefs,
            arms=chosen,
            runs=a.runs,
            model=a.model,
            judge_model=a.judge_model,
            allow_paid=a.allow_paid,
            font_files=a.font or None,
            max_turns=a.max_turns,
            max_cost_usd=a.max_cost,
            retrospect=False,
            score=not a.no_score,
            score_model=a.score_model,
            workers=a.parallel,
            session_factory=session_factory,
            skip={(r.brief, r.arm, r.repeat) for r in earlier},
            experiment=a.experiment,
            judge_cites=a.judge_cites,
            judge_review=a.judge_review,
            attempts=attempts,
        )
    rows = [*earlier, *rows]
    for r in rows:
        r.tier = tier_of_title.get(r.brief)
    summary = arms.summarise(rows)
    if a.out:
        Path(a.out).write_text(
            json.dumps(
                {
                    "rows": [r.model_dump(mode="json") for r in rows],
                    "summary": [x.model_dump(mode="json") for x in summary],
                },
                indent=1,
            )
        )
    for r in rows:
        mark = (
            "met"
            if r.met
            else ("error: " + r.error if r.error else f"not met ({r.status}; {len(r.problems)} code problems)")
        ) + (f" (not scored: {r.score_error})" if r.score_error else "")
        print(f"  {r.brief[:40]:40} {r.arm:20} #{r.repeat} {mark}  turns={r.turns} cost=${r.cost_usd:.4f}")
    print()
    _print_arm_tables(rows)
    return 0


def cmd_retrospective(a: argparse.Namespace) -> int:
    """Have a model read a run's record and file what got in its way as problem reports."""
    from strataagent import retrospective

    client = clients.make_client(base_url=settings.models_url())
    with db.session() as s:
        try:
            found = retrospective.analyse(s, a.run_id, client=client, model=a.model or settings.retrospective_model())
        except (KeyError, ValueError, RuntimeError) as e:
            sys.exit(str(e))
    if a.json:
        print(json.dumps([f.model_dump(mode="json") for f in found], indent=2))
        return 0
    for f in found:
        print(f"[{f.priority}] {f.subject_kind}:{f.subject_name}\n  {f.problem}\n  would help: {f.expected}")
    if not found:
        print("Nothing found.")
    return 0


def cmd_requests(a: argparse.Namespace) -> int:
    """The generator changes authoring runs have asked for; `--resolve` closes the ones that have shipped."""
    with db.session() as s:
        if a.resolve:
            for rid in a.resolve:
                report = s.get(ProblemReport, rid)
                if report is None or not report.subject_name.startswith("generator:"):
                    raise KeyError(f"No generator change request #{rid}.")
                report.status = "resolved"
            s.commit()
            print(f"resolved {len(a.resolve)}")
            return 0
        query = select(ProblemReport).where(ProblemReport.subject_name.startswith("generator:"))
        if a.generator:
            query = query.where(ProblemReport.subject_name.contains(a.generator))
        if not a.all:
            query = query.where(ProblemReport.status.in_(("open", "triaged")))
        for r in s.scalars(query.order_by(ProblemReport.subject_name, ProblemReport.id)):
            print(
                f"#{r.id} {r.subject_name.removeprefix('generator:')} {r.status}: {' '.join(r.problem.split())[:160]}"
            )
    return 0


def cmd_clusters(a: argparse.Namespace) -> int:
    """List the groups of problem reports or learnings; `refresh` first embeds what is new, regroups and names."""
    from strataagent import reportclusters
    from strataagent.reviewdata import hints

    if a.action == "refresh":
        client = None if a.no_names else clients.make_client(base_url=settings.models_url())
        embedder = hints.strata_embedder(base_url=settings.models_url(), app=reportclusters.EMBED_APP)
        with db.session() as s:
            try:
                results = reportclusters.refresh(
                    s, embedder=embedder, similarity=a.similarity, client=client, title_model=a.model
                )
            except (RuntimeError, ValueError) as e:
                sys.exit(f"error: {e}")
        for r in results:
            print(f"{r.kind}: {r.reports} reports in {r.clusters} groups ({r.embedded} embedded, {r.named} named)")
        return 0
    if a.action in ("resolve", "reopen", "set-status"):
        if a.id is None:
            sys.exit(f"error: {a.action} needs a group id")
        if a.action == "set-status" and a.status is None:
            sys.exit("error: set-status needs --status")
        with db.session() as s:
            group = s.get(ReportCluster, a.id)
            if group is None:
                sys.exit(f"error: no report cluster {a.id}")
            # resolve and reopen mean the status that fits the group's kind: a problem is resolved or open, a learning is rejected or a candidate
            fits = {
                "problem": {"resolve": "resolved", "reopen": "open"},
                "learning": {"resolve": "rejected", "reopen": "candidate"},
            }
            status = fits[group.kind].get(a.action) or str(a.status)
            try:
                changed = reportclusters.set_cluster_status(s, a.id, status)
            except (KeyError, ValueError) as e:
                sys.exit(f"error: {e}")
        print(f"group #{a.id}: {changed} reports set to {status}")
        return 0
    with db.session() as s:
        groups = reportclusters.list_clusters(s, a.kind, min_size=a.min_size, only_open=a.open)
    if a.json:
        print(json.dumps([g.model_dump(mode="json") for g in groups], indent=2))
        return 0
    for g in groups:
        who = "named" if g.named_by_model else "auto"
        print(
            f"#{g.id}\t{g.size} reports\t{g.open} open\t{g.blockers} blockers\t{g.runs} runs\t[{who}] {g.title}"
            + (f"\n\t{g.summary}" if g.summary else "")
        )
    return 0


def cmd_problems(a: argparse.Namespace) -> int:
    with db.session() as s:
        items = store.list_problems(s, run_id=a.run_id, priority=a.priority, status=a.status)
    if a.json:
        print(json.dumps([p.model_dump(mode="json") for p in items], indent=2))
    else:
        for p in items:
            run_tag = f"run=#{p.run_id}" if p.run_id is not None else "run=detached"
            print(f"#{p.id}\t{p.priority}\t{p.status}\t{p.subject_kind}:{p.subject_name}\t{run_tag}\t{p.problem}")
    return 0


def cmd_learnings(a: argparse.Namespace) -> int:
    with db.session() as s:
        items = store.list_learnings(s, run_id=a.run_id, category=a.category, status=a.status)
    if a.json:
        print(json.dumps([item.model_dump(mode="json") for item in items], indent=2))
    else:
        for item in items:
            run_tag = f"run=#{item.run_id}" if item.run_id is not None else "run=detached"
            print(
                f"#{item.id}\t{item.category}\t{item.status}\t{item.subject_kind}:{item.subject_name}\t{run_tag}\t{item.implication}"
            )
    return 0


def _run_code_check() -> tuple[Literal["ok", "missing"], str]:
    why = runbox.unavailable()
    return ("missing", f"reviews get no RunCode: {why}") if why else ("ok", "namespaces and limits")


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="strata-agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    shared.add_doctor(
        sub,
        "strata-agent",
        __version__,
        ("fastapi", "uvicorn", "pydantic", "sqlalchemy", "strata_python"),
        checks=(shared.Check("RunCode box", _run_code_check, optional=True),),
    )
    r = sub.add_parser("run", help="queue (and optionally execute) a new agent run")
    r.add_argument("prompt", help="starting task instruction")
    r.add_argument("--template", help="saved template name")
    r.add_argument("--model", help="override model/role name")
    r.add_argument("--priority", choices=list(settings.PRIORITIES), help="override scheduling priority")
    r.add_argument(
        "--ask-user", action="store_true", help="let the run ask a person a question and wait for the answer"
    )
    r.add_argument(
        "--channel",
        metavar="OWNER/REPO#N",
        help="also post the run's questions on this GitHub PR or issue and take replies from it (needs --ask-user)",
    )
    r.add_argument(
        "--answerable-by",
        action="append",
        default=[],
        metavar="RULE",
        help="who may answer on the channel, repeatable: principal (default), requested_by, pr_author, issue_reporter, "
        "issue_assignee, @login or org/team",
    )
    r.add_argument("--requested-by", metavar="LOGIN", help="the GitHub login of whoever asked (for requested_by)")
    r.add_argument("--execute", action="store_true", help="immediately step/submit the run against strata-models")
    r.add_argument("--json", action="store_true")
    r.set_defaults(fn=cmd_run)

    wk = sub.add_parser("worker", help="drive queued runs and poll parked strata-models batch jobs")
    wk.add_argument("--run", type=int, help="drive this one run and exit (what a slot does)")
    wk.add_argument("--once", action="store_true", help="run one pass and exit")
    wk.add_argument("--poll-s", type=float, default=10.0, help="seconds between passes")
    wk.add_argument(
        "--parallel",
        type=int,
        choices=range(1, settings.MAX_WORKER_PARALLEL + 1),
        metavar="N",
        help="runs to drive at once (default: the worker_parallel setting)",
    )
    wk.add_argument("--json", action="store_true")
    wk.set_defaults(fn=cmd_worker)

    rs = sub.add_parser("runs", help="list recorded runs")
    rs.add_argument("--json", action="store_true")
    rs.set_defaults(fn=cmd_runs)

    tr = sub.add_parser("trace", help="export a run's events as traces.jsonl")
    tr.add_argument("run_id", type=int)
    tr.set_defaults(fn=cmd_trace)

    tc = sub.add_parser(
        "transcript", help="a run's turns in one text: requests, answers, tokens, cache, tool calls and results"
    )
    tc.add_argument("run_id", type=int)
    tc.add_argument(
        "--max-result-chars", type=int, default=0, help="cut each tool result to this many characters (0: whole)"
    )
    tc.set_defaults(fn=cmd_transcript)

    rp = sub.add_parser(
        "repin",
        help="accept a run's changed MCP tool list (a run refused by a tool snapshot change) and requeue it",
    )
    rp.add_argument("run_id", type=int)
    rp.set_defaults(fn=cmd_repin)

    tp = sub.add_parser("templates", help="list saved templates")
    tp.add_argument("--json", action="store_true")
    tp.set_defaults(fn=cmd_templates)

    pr = sub.add_parser("problems", help="list agent-reported problems queued for triage")
    pr.add_argument("--run-id", type=int, help="filter by run id")
    pr.add_argument("--priority", choices=["note", "impairment", "blocker"], help="filter by priority")
    pr.add_argument("--status", choices=["open", "triaged", "resolved", "wontfix"], help="filter by triage status")
    pr.add_argument("--json", action="store_true")
    pr.set_defaults(fn=cmd_problems)

    lr = sub.add_parser("learnings", help="list in-session candidate learnings captured via Retrospect")
    lr.add_argument("--run-id", type=int, help="filter by run id")
    lr.add_argument(
        "--category",
        choices=["repo_fact", "procedure", "failure_shield", "success_shield", "review_signal"],
        help="filter by category",
    )
    lr.add_argument("--status", choices=["candidate", "promoted", "rejected"], help="filter by review status")
    lr.add_argument("--json", action="store_true")
    lr.set_defaults(fn=cmd_learnings)

    review_data_cli.add_parser(sub)
    pv = sub.add_parser("plan-value", help="what each plan's use is worth in money paid, from mypriors.com")
    pvs = pv.add_subparsers(dest="plan_value_cmd", required=True)
    pvs.add_parser("refresh", help="read each CLI's plan and mypriors again").set_defaults(fn=cmd_plan_value)
    pvs.add_parser("show", help="what was last read").set_defaults(fn=cmd_plan_value)
    github_cli.add_parser(sub)
    rv = sub.add_parser("review", help="review GitHub pull requests (run one, poll the configured repositories, list)")
    rsub = rv.add_subparsers(dest="review_cmd", required=True)
    for name, text in (
        ("run", "review one pull request at its current head"),
        ("poll", "review every new head (looks and reviews in one go; the timers use enqueue and work)"),
        ("enqueue", "add the pull requests with a head to review to the review queue, and say so on each"),
        ("work", "one review slot: take pull requests from the queue and review each at the head it has then"),
        ("queue", "list the review queue"),
    ):
        sp = rsub.add_parser(name, help=text)
        if name == "queue":
            sp.add_argument("--json", action="store_true")
            sp.set_defaults(fn=cmd_review)
            continue
        if name == "run":
            sp.add_argument("ref", help="owner/name#123 or the pull request URL")
            sp.add_argument(
                "--force",
                action="store_true",
                help="review again even if this head was reviewed: a second look that carries on the earlier review",
            )
            sp.add_argument(
                "--fresh",
                action="store_true",
                help="with --force, review from nothing: do not use the earlier review of this pull request",
            )
            sp.add_argument(
                "--at",
                metavar="SHA",
                help="review the PR as it stood at this commit (an earlier head: the back-test); needs --dry-run, "
                "hides the comments written since",
            )
        elif name == "work":
            sp.add_argument(
                "--max", type=int, default=12, help="most pull requests this slot takes (a bound on spend; 0: no bound)"
            )
            sp.add_argument(
                "--worker", default="", help="the name the queue shows for this slot (default: worker-<pid>)"
            )
            sp.add_argument("--no-mentions", action="store_true", help="skip answering @<bot> mentions")
        else:
            sp.add_argument(
                "--repo", action="append", help="owner/name (repeatable; default: the review_repos setting)"
            )
            sp.add_argument("--max", type=int, default=5, help="most reviews this pass (a bound on spend)")
            sp.add_argument(
                "--workers", type=int, default=0, help="reviews at once (default: the review_workers setting)"
            )
            sp.add_argument("--no-mentions", action="store_true", help="skip scanning open PRs for @<bot> mentions")
        sp.add_argument("--post", action="store_true", help="post to GitHub (overrides the review_post setting)")
        sp.add_argument("--dry-run", action="store_true", help="record only, post nothing (overrides review_post)")
        sp.add_argument("--model", help="override the review_model setting")
        sp.add_argument("--diff-format", choices=["unified", "numbered"], help="override review_diff_format")
        sp.add_argument("--bots", action="store_true", help="also review PRs authored by bots")
        sp.add_argument("--json", action="store_true")
        sp.set_defaults(fn=cmd_review)
    ro = rsub.add_parser(
        "odds", help="how likely each model and effort of a review group is, from what earlier reviews found"
    )
    ro.add_argument("group", nargs="?", help="an acp group (default: the review_model setting)")
    ro.set_defaults(fn=cmd_review_odds)
    rb = rsub.add_parser(
        "bench", help="review one ReviewBench task (RB_* variables, AGENT_CONTRACT.md) and write its findings file"
    )
    rb.add_argument(
        "--model",
        help="reviewer model for the eval: a free group only (`free`, `free-small`, `free:<model>`); default `free`. Not the review_model setting, which is the real harness",
    )
    rb.add_argument(
        "--allow-paid", action="store_true", help="let the eval use a model that is not on a free group (spends money)"
    )
    rb.add_argument(
        "--profile",
        choices=["normal", "extended"],
        default="normal",
        help="normal: one pass, 15 comments at most (none on a large PR); extended: two pooled passes, no limit (review/profiles.py)",
    )
    rb.add_argument("--passes", type=int, choices=[1, 2, 3], help="override the profile's passes")
    rb.add_argument(
        "--max-comments",
        type=int,
        choices=range(0, 101),
        metavar="0-100",
        help="override the profile's comment limit (0: no limit)",
    )
    rb.add_argument(
        "--large-max-comments",
        type=int,
        choices=range(0, 101),
        metavar="0-100",
        help="override the profile's comment limit for a large pull request (0: no limit)",
    )
    rb.add_argument(
        "--split-chars",
        type=_split_chars_arg,
        metavar="N",
        help="override the profile's split size: a diff over N characters is split between reviewers (0: never, the default of every profile; 18000 is the size measured)",
    )
    rb.add_argument(
        "--no-large",
        action="store_true",
        help="review a pull request over the size limits as one piece (with --no-size-limit) instead of splitting it between reviewers",
    )
    rb.add_argument(
        "--no-size-limit",
        action="store_true",
        help="review large diffs too (the product skips them): measures the reviewer alone",
    )
    rb.add_argument(
        "--sandbox",
        action="store_true",
        help="give the reviewer `run_python`: Python in the sandbox with the repository tools as functions (review/codetools.py; experiment)",
    )
    rb.add_argument(
        "--tool-shares",
        metavar="NAME=PERCENT,...",
        help="offer each named tool to this share of pull request heads, drawn per head (review/shares.py), e.g. History=50; default: the review_tool_shares setting",
    )
    rb.add_argument(
        "--tool-reveal",
        metavar="NAME=brief,...",
        help="offer each named tool with a one-line description, the full one coming with its first result (review/reveal.py); default: the review_tool_reveal setting",
    )
    rb.add_argument(
        "--report-findings",
        action="store_true",
        help="give every reviewer `ReportFindings` (findings recorded as they are made, each with a timestamp in the run's events), not only a large pull request's",
    )
    rb.add_argument(
        "--effort",
        choices=["none", "low", "medium", "high"],
        help="thinking effort of every reviewer run (none: the least the model offers); default: the model's own, whatever the review_effort_* settings say",
    )
    rb.set_defaults(fn=cmd_review_bench)
    ri = rsub.add_parser("bench-import", help="store a judged ReviewBench run folder in the records")
    ri.add_argument("run_dir", help="folder with findings/ and scoring/results.json")
    ri.add_argument("--name", help="run name (default the folder's); the same name replaces the earlier import")
    ri.add_argument("--golden", help="ReviewBench's golden/ folder, to record which known findings were missed")
    ri.add_argument("--reviewer-model", help="when the findings files do not say")
    ri.add_argument("--reviewer-cost", type=float, help="USD, when the findings files do not say")
    ri.add_argument("--judge-cost", type=float, help="USD (ReviewBench's results do not hold it)")
    ri.add_argument("--note", default="")
    ri.set_defaults(fn=cmd_review_bench_import)
    rl = rsub.add_parser("list", help="recent reviews")
    rl.add_argument("--limit", type=int, default=30)
    rl.add_argument("--json", action="store_true")
    rl.set_defaults(fn=cmd_review)

    vec = sub.add_parser("vectorise", help="M3 vectorisation workbench (backends, seed, import, sweep, agent, report)")
    vsub = vec.add_subparsers(dest="vec_cmd", required=True)
    vb = vsub.add_parser("backends", help="audit available vectorisation backends")
    vb.add_argument("--json", action="store_true")
    vb.set_defaults(fn=cmd_vectorise)
    vs = vsub.add_parser("seed", help="seed the starter synthetic corpus")
    vs.add_argument("--json", action="store_true")
    vs.set_defaults(fn=cmd_vectorise)
    vi = vsub.add_parser("import", help="add raster pictures (PNG, JPEG, ...) to the corpus, named after the file")
    vi.add_argument("path", nargs="+")
    vi.add_argument("--name", help="item name (one path only; default the file name without its extension)")
    vi.add_argument("--stratum", default="real_scan")
    vi.add_argument("--description", default="")
    vi.add_argument("--max-side", type=int, default=1024, help="scale larger pictures down to this many pixels a side")
    vi.add_argument("--json", action="store_true")
    vi.set_defaults(fn=cmd_vectorise)
    vw = vsub.add_parser("sweep", help="run baseline sweeps on corpus items")
    vw.add_argument("--item", help="limit sweep to one item name")
    vw.add_argument("--backend", action="append", help="backend name (repeatable; default all available)")
    vw.add_argument("--json", action="store_true")
    vw.set_defaults(fn=cmd_vectorise)
    va = vsub.add_parser("agent", help="run an agentic vectorisation arm (C/D direct or G/H harness)")
    va.add_argument("--item", required=True, help="corpus item name")
    va.add_argument(
        "--arm",
        choices=list(vec_agent.ARM_DEFAULT_MODEL.keys()),
        default="arm_g_haiku_harness",
        help="experimental arm id",
    )
    va.add_argument("--policy", choices=["clean", "facsimile", "abstract"], default="clean")
    va.add_argument("--model", help="override strata-models model id")
    va.add_argument("--priority", choices=list(settings.PRIORITIES), default="high")
    va.add_argument("--max-turns", type=int, default=6)
    va.add_argument("--json", action="store_true")
    va.set_defaults(fn=cmd_vectorise)
    vr = vsub.add_parser("report", help="print quality/complexity frontier summary across all arms")
    vr.add_argument("--json", action="store_true")
    vr.set_defaults(fn=cmd_vectorise)
    ve = vsub.add_parser("export-eval", help="export corpus items and candidates to strata-models evals over HTTP")
    ve.add_argument("name", help="strata-models experiment name")
    ve.add_argument("--dataset", help="override dataset name (defaults to experiment name)")
    ve.add_argument("--baseline", help="baseline candidate name (defaults to first sorted candidate)")
    ve.add_argument("--candidate", action="append", help="filter to specific candidate/backend (repeatable)")
    ve.add_argument("--policy", choices=["clean", "facsimile", "abstract"], help="filter to one policy preset")
    ve.add_argument("--models-url", help="override strata-models base URL")
    ve.add_argument("--json", action="store_true")
    ve.set_defaults(fn=cmd_vectorise)

    shared.add_set(sub, settings.SETTINGS)
    dg = sub.add_parser("diagram", help="draw a diagram from a written brief, judged by a second model at each step")
    dg.add_argument(
        "brief", help="the diagram brief (JSON: title, size, palette, elements, labels, relations, requirements)"
    )
    dg.add_argument("--out", help="write the last approved SVG here")
    dg.add_argument("--png", help="with --out: also write its render here")
    dg.add_argument(
        "--font",
        action="append",
        help="a .ttf/.otf file labels are drawn in (repeatable; default: the diagram_font setting, else the bundled font for the brief's font_family)",
    )
    dg.add_argument("--model", help="author model id (default: diagram_model setting)")
    dg.add_argument("--judge-model", help="judge model id (default: diagram_judge_model setting)")
    dg.add_argument(
        "--arm",
        choices=["shapes", "svg"],
        default="shapes",
        help="how the author draws: with shape tools (default), or by writing the SVG itself, whole or a part at a time",
    )
    dg.add_argument(
        "--allow-paid",
        action="store_true",
        help="allow a model outside the free groups (diagrams use only free ones by default)",
    )
    dg.add_argument("--priority", choices=list(settings.PRIORITIES), default="high")
    dg.add_argument(
        "--profile",
        help="svg arm: what the author is given (diagrams/profiles.py): full (default), direct_xml, monty_strings, monty_xml, monty_domain, monty_inspect",
    )
    dg.add_argument("--max-turns", type=int, default=30)
    dg.add_argument("--max-cost", type=float, default=1.0, help="USD budget for the run tree, judge included")
    dg.add_argument("--json", action="store_true")
    dg.add_argument("--no-retrospective", action="store_true", help="skip the after-run analysis")
    dg.add_argument(
        "--judge-review",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="svg arm: the judge is a reviewer with the source and crops (the default); --no-judge-review is the pairwise judge",
    )
    dg.set_defaults(fn=cmd_diagram)
    ds_ = sub.add_parser(
        "diagram-search",
        help="find the best author, judge and scorer models by simulated annealing over random combinations, not a full grid",
    )
    ds_.add_argument("briefs", nargs="+", help="diagram brief files, or a corpus folder")
    ds_.add_argument("--tier", help="with a corpus folder: only these difficulty tiers, e.g. 3,4")
    ds_.add_argument("--experiment", required=True, help="name kept on every run (as NAME/author+judge+scorer)")
    ds_.add_argument("--authors", required=True, help="comma-separated author model ids")
    ds_.add_argument("--judges", required=True, help="comma-separated judge model ids (a vision model, not the author)")
    ds_.add_argument("--scorers", help="comma-separated scorer model ids (default: the judges)")
    ds_.add_argument(
        "--reference", required=True, help="the one fixed vision model that scores every combination's drawings alike"
    )
    ds_.add_argument(
        "--arm", default="svg:monty_xml", help="the arm every combination draws with (default svg:monty_xml)"
    )
    ds_.add_argument("--steps", type=int, default=12, help="annealing steps (each evaluates one combination)")
    ds_.add_argument("--probe", type=int, default=4, help="briefs a new combination is first tried on")
    ds_.add_argument("--top-up", type=int, default=8, help="more briefs given to one that is not clearly behind")
    ds_.add_argument(
        "--margin", type=float, default=0.10, help="how far behind the best a probe may be and still get more briefs"
    )
    ds_.add_argument(
        "--cost-weight",
        type=float,
        default=0.0,
        help="fidelity given up per USD of list cost per run: the search maximises mean fidelity less this times the cost of a run (0: fidelity only; cost is reported either way)",
    )
    ds_.add_argument("--temperature", type=float, default=0.10, help="starting temperature, in fidelity units")
    ds_.add_argument("--cooling", type=float, default=0.85, help="temperature multiplier per step")
    ds_.add_argument("--seed", type=int, default=0)
    ds_.add_argument("--parallel", type=int, default=3, help="how many runs at once")
    ds_.add_argument("--max-turns", type=int, default=30)
    ds_.add_argument("--run-cost", type=float, default=1.0, help="most one run may spend, USD")
    ds_.add_argument("--max-cost", type=float, help="stop the search when this much has been spent, USD")
    ds_.add_argument("--allow-paid", action="store_true")
    ds_.add_argument("--out", help="write the ranking and the steps here (JSON)")
    ds_.set_defaults(fn=cmd_diagram_search)
    da = sub.add_parser(
        "diagram-arms", help="run the same briefs through both diagram arms (shape tools, written SVG) and compare"
    )
    da.add_argument(
        "briefs", nargs="+", help="diagram brief files, or a folder of them (see docs/diagram-briefs/, corpus/)"
    )
    da.add_argument(
        "--tier", help="with a corpus folder: only these difficulty tiers, e.g. 3,4 (docs/diagram-briefs/corpus/)"
    )
    da.add_argument(
        "--look",
        help="draw every brief in this look (replaces the brief's own colours; see diagrams/looks.py); use a separate database per look",
    )
    da.add_argument(
        "--experiment",
        help="a name for this comparison, kept on every run it makes (diagram-report --experiment NAME reads them back; "
        "--resume carries on only that experiment's runs)",
    )
    da.add_argument("--runs", type=int, default=1, help="runs per brief per arm")
    da.add_argument(
        "--resume",
        action="store_true",
        help="carry on a stopped comparison: runs already in the database count, only the missing ones run",
    )
    da.add_argument(
        "--no-score", action="store_true", help="skip the strict fidelity score of each drawing (one model call)"
    )
    da.add_argument("--score-model", help="the model that scores each drawing (default: the judge model)")
    da.add_argument("--parallel", type=int, default=1, help="how many runs at once (each has its own database session)")
    da.add_argument(
        "--arms",
        help="comma-separated arms: shapes, svg, author_svg, or svg:<profile> (default: shapes,svg); author_svg is the shared authoring kind and profiles are in diagrams/profiles.py",
    )
    da.add_argument(
        "--ladder",
        action="store_true",
        help="the ladder: svg:direct_xml (baseline), monty_strings, monty_xml, monty_domain, monty_inspect",
    )
    da.add_argument("--out", help="write every row and the summary here (JSON)")
    da.add_argument("--font", action="append", help="a .ttf/.otf file labels are drawn in (repeatable)")
    da.add_argument("--model", help="author model id (default: diagram_model setting)")
    da.add_argument("--judge-model", help="judge model id (default: diagram_judge_model setting)")
    da.add_argument(
        "--judge-cites",
        action="store_true",
        help="svg arms: the judge must cite the requirement line behind each complaint; an uncited complaint does not count",
    )
    da.add_argument(
        "--judge-review",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="svg arms: the judge is a reviewer with the SVG source, the diff, measurements and high-resolution crops "
        "(the default); --no-judge-review is the pairwise look at two PNGs",
    )
    da.add_argument("--allow-paid", action="store_true", help="allow a model outside the free groups")
    da.add_argument("--max-turns", type=int, default=30)
    da.add_argument("--max-cost", type=float, default=1.0, help="USD budget per run, judge included")
    da.set_defaults(fn=cmd_diagram_arms)
    dr = sub.add_parser(
        "diagram-report",
        help="re-read the diagram runs in the database as quality and cost tables, per arm and per tier",
    )
    dr.add_argument("--experiment", help="only the runs of the comparison made with this --experiment name")
    dr.add_argument("--corpus", help="the corpus folder, to assign each brief its difficulty tier")
    dr.add_argument("--out", help="also write the rows and summaries as JSON")
    dr.set_defaults(fn=cmd_diagram_report)
    dx = sub.add_parser(
        "diagram-export",
        help="write the drawings of experiments' diagram runs as files (SVG, PNG, manifest) for blind judging elsewhere",
    )
    dx.add_argument("--experiment", action="append", required=True, help="an experiment name (repeatable)")
    dx.add_argument("--corpus", required=True, help="the corpus folder: briefs are named by their file")
    dx.add_argument("--out", required=True, help="the folder to write one folder per arm and manifest.json into")
    dx.add_argument(
        "--rename",
        action="append",
        help="EXPERIMENT:ARM=NEW: call an experiment's arm NEW (repeatable), to keep one arm of two experiments apart",
    )
    dx.set_defaults(fn=cmd_diagram_export)
    do = sub.add_parser(
        "diagram-overview",
        help="copy a corpus folder with a layout overview written into every brief (a model reads the whole specification)",
    )
    do.add_argument("corpus", help="the corpus folder")
    do.add_argument("--out", required=True, help="the folder to write the briefs with overviews into")
    do.add_argument("--model", required=True, help="the model that writes the overviews")
    do.add_argument("--tier", help="only these tiers, comma separated (file names start t<tier>-)")
    do.add_argument("--experiment", help="tag the overview runs with this experiment name")
    do.add_argument(
        "--drawings", help="a folder of finished <brief>.svg drawings: write each overview backwards from its drawing"
    )
    do.set_defaults(fn=cmd_diagram_overview)
    ds = sub.add_parser("diagram-score", help="score finished diagram runs that have no fidelity score yet")
    ds.add_argument("--model", help="the scoring model (default: the judge model)")
    ds.add_argument("--allow-paid", action="store_true", help="allow a scoring model that is not on a free group")
    ds.set_defaults(fn=cmd_diagram_score)

    sp = sub.add_parser(
        "lesson-specs", help="write a lesson spec for each factual or conceptual skill of a curriculum export"
    )
    sp.add_argument("curriculum", help="the curriculum folder (subjects/, mappings/), a learning-research style export")
    sp.add_argument("--out", required=True, help="folder to write one <skill>.json spec into")
    sp.add_argument("--skill", help="only this skill id")
    sp.add_argument("--subject", action="append", default=[], help="only this subject folder (repeatable)")
    sp.add_argument("--band", action="append", default=[], help="only this band, such as L0.3 (repeatable)")
    sp.set_defaults(fn=cmd_lesson_specs)
    sp = sub.add_parser(
        "round-review",
        help="review a kind of Flashtap round from its kit, or batch-triage DB templates (`--templates`)",
    )
    sp.add_argument(
        "kits",
        nargs="*",
        help="kit folders holding kit.json, `refine <verdict_id_or_template_id>` to queue a refinement run, or "
        "`cases FOLDER [CASE ...]` to score the reviewer on kept rounds whose faults are known",
    )
    sp.add_argument(
        "--counted-only", action="store_true", help="with `cases`: only what code finds, with no model and no cost"
    )
    sp.add_argument(
        "--templates", action="store_true", help="batch-triage templates fetched from GET /api/v1/templates"
    )
    sp.add_argument(
        "--made",
        action="store_true",
        help="review the rounds Flashtap made overnight and hand the findings back (docs/round-review.md)",
    )
    sp.add_argument("--flashtap-url", help="Flashtap server base URL (default: FLASHTAP_URL env var)")
    sp.add_argument("--status", help="with --templates: filter templates by Flashtap status")
    sp.add_argument("--band", help="with --templates: filter templates by pathway band (B0..B7)")
    sp.add_argument("--only-unreviewed", action="store_true", help="with --templates: only unreviewed revisions")
    sp.add_argument("--limit", type=int, help="with --templates: maximum templates to process")
    sp.add_argument("--concurrency", type=int, default=1, help="with --templates: concurrent triage workers")
    sp.add_argument("--budget", type=float, help="with --templates: total USD budget cap across the batch")
    sp.add_argument(
        "--second-model",
        help="with --templates: 2nd distinct model family run when pass 1 is spotless to certify perfect_review",
    )
    sp.add_argument("--sanity-model", help="sanity model id for --templates or refine")
    sp.add_argument("--review-model", help="review model id for `refine`")
    sp.add_argument("--version", help="with `refine`: template revision selector (`live`, `latest`, or version number)")
    sp.add_argument("--execute", action="store_true", help="with `refine`: immediately step the queued run")
    sp.add_argument("--verify-seeds", type=int, default=1000, help="with --templates: publish-mode verify seed count")
    sp.add_argument("--out", help="folder to write <kind>.json and <kind>.md (or triage-summary.json) into")
    sp.add_argument("--model", help="reviewer model id (default: round_review_model setting)")
    sp.add_argument("--solver-model", help="solver model id (default: round_review_solver_model setting)")
    sp.add_argument("--max-turns", type=int, default=80)
    sp.add_argument("--max-cost", type=float, default=2.0, help="USD budget for each review")
    sp.add_argument("--json", action="store_true")
    sp.add_argument(
        "--audio",
        action="store_true",
        help="also review the audio (Listen): off by default, what matters is what a round is told to say; "
        "for a kind that would benefit. Pre-recorded sounds and clips under half a second are never listened to",
    )
    sp.add_argument("--note", action="append", default=[], help="an instruction to the reviewer (repeatable)")
    sp.add_argument(
        "--note-file", action="append", default=[], help="a file of instructions to the reviewer (repeatable)"
    )
    sp.set_defaults(fn=cmd_round_review)
    sp = sub.add_parser("lesson", help="write a lesson for each spec, iterating until three separate checks pass")
    sp.add_argument("specs", nargs="+", help="lesson spec files (from lesson-specs)")
    sp.add_argument("--out", help="folder to write each passing lesson into as <skill>.json")
    sp.add_argument("--model", help="author model id (default: lesson_model setting)")
    sp.add_argument("--judge-model", help="curriculum judge model id (default: lesson_judge_model setting)")
    sp.add_argument("--sanity-model", help="sanity checker model id (default: lesson_sanity_model setting)")
    sp.add_argument("--priority", choices=["high"], default="high", help="a lesson run is synchronous: high only")
    sp.add_argument("--max-turns", type=int, default=16)
    sp.add_argument("--max-cost", type=float, default=1.0, help="USD budget for each run")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_lesson)
    sp = sub.add_parser("story", help="write a listening story to a spec, iterating until four separate checks pass")
    sp.add_argument("spec", help="the story spec (JSON), as the strata-models story roles take it")
    sp.add_argument("--out", help="write the passing story JSON here")
    sp.add_argument("--model", help="author model id (default: story_model setting)")
    sp.add_argument("--judge-model", help="blind judge model id (default: story_judge_model setting)")
    sp.add_argument("--sanity-model", help="sanity checker model id (default: story_sanity_model setting)")
    sp.add_argument("--priority", choices=["high"], default="high", help="a story run is synchronous: high only")
    sp.add_argument("--max-turns", type=int, default=24)
    sp.add_argument("--max-cost", type=float, default=1.0, help="USD budget for the run")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_story)
    sp = sub.add_parser(
        "author", help="write an artifact of any kind to a brief; every candidate is kept (docs/authoring.md)"
    )
    sp.add_argument("kind", help="the kind (round_template, round_spec, ...)")
    sp.add_argument("brief", help="the brief (JSON), as the kind takes it")
    sp.add_argument("--out", help="write the passing artifact JSON here")
    sp.add_argument(
        "--flashtap-url",
        help="Flashtap server base URL for HTTP capabilities/verify/draft submission (kept out of the model brief)",
    )
    sp.add_argument(
        "--version",
        help="starting revision selector when pulling from Flashtap (`live`, `latest`, or integer version)",
    )
    sp.add_argument(
        "--models", nargs="*", default=[], metavar="ROLE=MODEL", help="override a role's model (author, review, sanity)"
    )
    sp.add_argument("--max-turns", type=int, default=24)
    sp.add_argument("--max-cost", type=float, default=1.0, help="USD budget for the author's run")
    sp.add_argument(
        "--max-minutes",
        type=float,
        help="time budget: once reached the author gets a final turn to write up (use this rather than killing the process)",
    )
    sp.add_argument(
        "--code-mode",
        choices=["off", "python"],
        help="give the author `run_python` (or not); by default each run draws from the authoring_code_mode setting",
    )
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_author)
    sm = sub.add_parser(
        "submit", help="queue an authoring run on the running service, for its worker to run (docs/authoring.md)"
    )
    sm.add_argument("kind", help="an authoring kind, such as round_template, story or redraw")
    sm.add_argument("brief", help="the brief (JSON), as the kind takes it")
    sm.add_argument("--url", help="the service's address (default: the service_url setting)")
    sm.add_argument("--version", help="starting revision selector (`live`, `latest`, or integer version)")
    sm.add_argument("--no-draft", action="store_true", help="do not submit a passing result to Flashtap as a draft")
    sm.add_argument("--models", nargs="*", default=[], metavar="ROLE=MODEL", help="override a role's model")
    sm.add_argument("--max-turns", type=int, default=24)
    sm.add_argument("--max-cost", type=float, default=1.0, help="USD budget for the author's run")
    sm.add_argument("--max-minutes", type=float, help="time budget for the run")
    sm.add_argument(
        "--priority",
        choices=list(settings.PRIORITIES),
        default="normal",
        help="low for bulk loads, so other work goes first",
    )
    sm.add_argument("--experiment", help="a tag recorded on the run, to find it again")
    sm.add_argument("--code-mode", choices=("off", "python"), help="give the author `run_python` (or not)")
    sm.add_argument("--wait", action="store_true", help="wait for the run to end; exit 1 unless it ended `done`")
    sm.add_argument("--poll-s", type=float, default=15.0, help="seconds between checks while waiting")
    sm.add_argument("--json", action="store_true")
    sm.set_defaults(fn=cmd_submit)
    cl = sub.add_parser(
        "clusters", help="group problem reports or learnings that say the same thing (list, refresh, resolve)"
    )
    cl.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=["list", "refresh", "resolve", "reopen", "set-status"],
        help="list (default); refresh embeds new reports, regroups and names; resolve/reopen/set-status change every report of group ID (resolve and reopen use the status that fits the kind: resolved/open for problems, rejected/candidate for learnings)",
    )
    cl.add_argument("id", nargs="?", type=int, help="group id, for resolve, reopen and set-status")
    cl.add_argument("--kind", choices=["problem", "learning"], default="problem")
    cl.add_argument("--min-size", type=int, default=1, help="only groups of at least this many reports")
    cl.add_argument("--open", action="store_true", help="only groups with reports still to deal with")
    cl.add_argument("--status", help="for set-status: the status to give every report of the group")
    cl.add_argument(
        "--similarity", type=float, help="refresh: average similarity to merge (default: cluster_similarity)"
    )
    cl.add_argument("--model", help="refresh: model that names groups (default: cluster_title_model)")
    cl.add_argument("--no-names", action="store_true", help="refresh: embed and group only, no naming model")
    cl.add_argument("--json", action="store_true")
    cl.set_defaults(fn=cmd_clusters)
    rq = sub.add_parser("requests", help="list or close the generator changes authoring runs have asked for")
    rq.add_argument("--generator", help="only this generator, or part of its name")
    rq.add_argument("--all", action="store_true", help="the resolved ones too")
    rq.add_argument("--resolve", type=int, nargs="+", metavar="ID", help="close requests whose change has shipped")
    rq.set_defaults(fn=cmd_requests)
    rt = sub.add_parser("retrospective", help="have a model read a finished run and file what got in its way")
    rt.add_argument("run_id", type=int)
    rt.add_argument("--model", help="model id (default: retrospective_model setting)")
    rt.add_argument("--json", action="store_true")
    rt.set_defaults(fn=cmd_retrospective)
    shared.add_serve(sub, run_server, default_port=8360)
    shared.add_openapi(sub, create_app)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":  # a worker slot starts its job this way
    sys.exit(main())
