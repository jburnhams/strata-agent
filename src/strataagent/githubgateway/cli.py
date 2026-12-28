"""`strata-agent github gateway` and `strata-agent github usage`."""

import argparse
import datetime
import logging
from typing import Any

from strataagent import db
from strataagent.githubgateway import server, usage

DEFAULT_PORT = 8384


def cmd_gateway(a: argparse.Namespace) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with db.sessions() as sessions:
        server.serve(a.socket or server.default_socket(), a.port, sessions)
    return 0


def cmd_usage(a: argparse.Namespace) -> int:
    since = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=a.hours)
    with db.session() as s:
        rows = usage.report(s, since.replace(minute=0, second=0, microsecond=0), a.by)
    print(f"{'cost':>7} {'requests':>9} {'free':>7} {'refused':>7}  {a.by}")
    for key, c in rows[: a.limit]:
        print(f"{c.cost:>7} {c.requests:>9} {c.cached:>7} {c.refused:>7}  {key}")
    return 0


def add_parser(sub: Any) -> None:
    gh = sub.add_parser("github", help="the shared GitHub gateway: run it, or see who spends the allowance")
    g = gh.add_subparsers(dest="github_cmd", required=True)
    run = g.add_parser("gateway", help="serve the gateway on a unix socket (for gh) and a loopback port")
    run.add_argument("--socket", help="unix socket path (default: $XDG_RUNTIME_DIR/strata-github.sock)")
    run.add_argument("--port", type=int, default=DEFAULT_PORT)
    run.set_defaults(fn=cmd_gateway)
    use = g.add_parser("usage", help="requests and cost through the gateway")
    use.add_argument("--hours", type=int, default=24)
    use.add_argument("--by", choices=["caller", "route", "hour"], default="caller")
    use.add_argument("--limit", type=int, default=40)
    use.set_defaults(fn=cmd_usage)
