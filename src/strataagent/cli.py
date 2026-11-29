"""Command line. From strata-python: `doctor`, `set`, `serve`, and `openapi`.
Keel Core commands: `run` (queue a run), `runs` (list runs), `trace` (export traces.jsonl), and `templates`."""

import argparse
import json
import sys
import threading
from collections.abc import Sequence
from typing import TYPE_CHECKING

from strata_python import cli as shared
from strata_python.tasks import Ticker

from strataagent import __version__, db, engine, settings, store, worker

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

    tp = sub.add_parser("templates", help="list saved templates")
    tp.add_argument("--json", action="store_true")
    tp.set_defaults(fn=cmd_templates)

    shared.add_set(sub, settings.SETTINGS)
    shared.add_serve(sub, run_server, default_port=8360)
    shared.add_openapi(sub, create_app)
    a = p.parse_args(argv)
    return a.fn(a)
