"""Command line. From strata-python: `doctor`, `set`, `serve`, and `openapi`.
Keel Core commands: `run` (queue a run), `runs` (list runs), `trace` (export traces.jsonl), and `templates`."""

import argparse
import json
import sys
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from strata_python import cli as shared
from strata_python.tasks import Ticker

from strataagent import __version__, db, engine, settings, store, worker
from strataagent.vectorise import agent_harness as vec_agent
from strataagent.vectorise import backends as vec_backends
from strataagent.vectorise import eval_export as vec_eval_export
from strataagent.vectorise import sweep as vec_sweep

if TYPE_CHECKING:
    from fastapi import FastAPI


def run_server(host: str, port: int) -> None:
    from strataagent.server import app as server_app  # here, so the other commands do not import FastAPI's routes

    server_app.main(["--host", host, "--port", str(port)])


def create_app() -> "FastAPI":
    from strataagent.server.app import create_app as create  # only when `openapi` runs

    return create()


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
    def _pass() -> None:
        with db.session() as s:
            touched = worker.tick(s)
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


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="strata-agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    shared.add_doctor(
        sub, "strata-agent", __version__, ("fastapi", "uvicorn", "pydantic", "sqlalchemy", "strata_python")
    )
    r = sub.add_parser("run", help="queue (and optionally execute) a new agent run")
    r.add_argument("prompt", help="starting task instruction")
    r.add_argument("--template", help="saved template name")
    r.add_argument("--model", help="override model/role name")
    r.add_argument("--priority", choices=list(settings.PRIORITIES), help="override scheduling priority")
    r.add_argument("--execute", action="store_true", help="immediately step/submit the run against strata-models")
    r.add_argument("--json", action="store_true")
    r.set_defaults(fn=cmd_run)

    wk = sub.add_parser("worker", help="drive queued runs and poll parked strata-models batch jobs")
    wk.add_argument("--once", action="store_true", help="run one pass and exit")
    wk.add_argument("--poll-s", type=float, default=10.0, help="seconds between passes")
    wk.add_argument("--json", action="store_true")
    wk.set_defaults(fn=cmd_worker)

    rs = sub.add_parser("runs", help="list recorded runs")
    rs.add_argument("--json", action="store_true")
    rs.set_defaults(fn=cmd_runs)

    tr = sub.add_parser("trace", help="export a run's events as traces.jsonl")
    tr.add_argument("run_id", type=int)
    tr.set_defaults(fn=cmd_trace)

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
    shared.add_serve(sub, run_server, default_port=8360)
    shared.add_openapi(sub, create_app)
    a = p.parse_args(argv)
    return a.fn(a)
