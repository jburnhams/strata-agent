"""The GitHub gateway over real sockets, with a real local server standing in for GitHub."""

import argparse
import contextlib
import datetime
import gzip
import http.client
import json
import socket
import sys
import tempfile
import threading
import time
from collections.abc import Generator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy.orm import Session

from strataagent import settings
from strataagent.githubgateway import cli, local, policy, server, usage
from strataagent.review.github import ReviewGitHub

QUERY = json.dumps({"query": "query { viewer { login } }"}).encode()
MUTATION = json.dumps({"query": 'mutation { addStar(input: {starrableId: "x"}) { clientMutationId } }'}).encode()


class GitHubStub(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass

    def reply(self) -> None:
        stub: Any = self.server
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        stub.seen.append((self.command, self.path, self.headers.get("If-None-Match"), body))
        resource = "graphql" if self.path == "/graphql" else "core"
        status, data = 200, json.dumps({"n": len(stub.seen)}).encode()
        if self.headers.get("If-None-Match") == '"v1"' and stub.etag_holds:
            status, data = 304, b""
        else:
            stub.used += 1 if resource == "core" else 3
        self.send_response(status)
        self.send_header("ETag", '"v1"')
        self.send_header("X-RateLimit-Resource", resource)
        self.send_header("X-RateLimit-Limit", "5000")
        self.send_header("X-RateLimit-Remaining", str(stub.remaining))
        self.send_header("X-RateLimit-Used", str(stub.used))
        self.send_header("X-RateLimit-Reset", str(int(time.time()) + 3600))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PATCH = reply


@pytest.fixture
def short_dir() -> Generator[Path]:
    """A unix socket's path has a limit of about 100 bytes, which `tmp_path` passes on macOS."""
    with tempfile.TemporaryDirectory(dir=None if sys.platform == "win32" else "/tmp") as d:
        yield Path(d)


@pytest.fixture
def stub() -> Iterator[Any]:
    srv: Any = ThreadingHTTPServer(("127.0.0.1", 0), GitHubStub)
    srv.seen, srv.used, srv.remaining, srv.etag_holds = [], 0, 4000, True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()


@pytest.fixture
def gateway(stub: Any) -> server.Gateway:
    return server.Gateway(lambda _host: http.client.HTTPConnection("127.0.0.1", stub.server_port))


@pytest.fixture
def port(gateway: server.Gateway) -> Iterator[int]:
    srv = server.TcpServer(0, gateway)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


def call(
    port: int, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, body=body, headers={"Authorization": "Bearer one", **(headers or {})})
    reply = conn.getresponse()
    return reply.status, {k.lower(): v for k, v in reply.getheaders()}, reply.read()


def test_a_repeated_read_is_answered_from_memory_then_checked_for_free(
    stub: Any, gateway: server.Gateway, port: int
) -> None:
    first = call(port, "GET", "/repos/o/r/pulls/1")
    assert call(port, "GET", "/repos/o/r/pulls/1")[2] == first[2]
    assert len(stub.seen) == 1
    gateway.state.clock = lambda: time.time() + policy.REST_TTL + 1
    status, _, data = call(port, "GET", "/repos/o/r/pulls/1")
    assert (status, data) == (200, first[2])
    assert stub.seen[1][2] == '"v1"'
    counts = list(gateway.usage.counts.values())
    assert [(c.requests, c.cached, c.cost) for c in counts] == [(3, 2, 1)]


def test_graphql_reads_are_shared_per_token_and_a_write_forgets_them(stub: Any, port: int) -> None:
    for _ in range(2):
        call(port, "POST", "/graphql", QUERY)
    assert len(stub.seen) == 1
    call(port, "POST", "/graphql", QUERY, {"Authorization": "Bearer two"})
    assert len(stub.seen) == 2
    call(port, "POST", "/graphql", MUTATION)
    call(port, "POST", "/graphql", MUTATION)
    call(port, "POST", "/graphql", QUERY)
    assert len(stub.seen) == 5


def test_background_work_stops_at_the_reserve_and_everyone_stops_at_nothing(stub: Any, port: int) -> None:
    stub.remaining = 100
    call(port, "GET", "/repos/o/r/a")
    status, headers, data = call(port, "GET", "/repos/o/r/b", headers={"User-Agent": "strata-agent-review-data"})
    assert status == 403
    assert "RATE_LIMITED" in json.loads(data)["message"]
    assert int(headers["retry-after"]) > 0
    assert call(port, "GET", "/repos/o/r/b")[0] == 200
    stub.remaining = 0
    call(port, "GET", "/repos/o/r/c")
    before = len(stub.seen)
    assert call(port, "GET", "/repos/o/r/d")[0] == 403
    assert len(stub.seen) == before
    assert call(port, "GET", "/rate_limit")[0] == 200  # asking what is left is never refused


def test_a_web_page_cannot_reach_it_by_another_name(port: int) -> None:
    assert call(port, "GET", "/user", headers={"Host": "evil.example"})[0] == 403


def test_the_unix_socket_forwards_by_host_and_refuses_strangers(
    stub: Any, gateway: server.Gateway, short_dir: Path
) -> None:
    if sys.platform == "win32":
        return pytest.skip("Windows has no unix sockets: the gateway serves its loopback port only")
    path = str(short_dir / "s")
    srv = server.UnixServer(path, gateway)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert Path(path).stat().st_mode & 0o777 == 0o600

        def ask(host: str) -> bytes:
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(path)
                s.sendall(
                    f"GET /x HTTP/1.1\r\nHost: {host}\r\nUser-Agent: GitHub CLI 2 Agent/claude-code_2-1_agent\r\n\r\n".encode()
                )
                return b"".join(iter(lambda: s.recv(4096), b""))

        assert b" 200 " in ask("api.github.com").split(b"\r\n")[0]
        assert b" 200 " in ask("uploads.github.com").split(b"\r\n")[0]
        assert b" 403 " in ask("example.com").split(b"\r\n")[0]
        (key,) = gateway.usage.counts
        assert key[1].startswith("claude-code@")
    finally:
        srv.shutdown()
        srv.server_close()


def test_usage_is_added_up_in_the_database(db_session: Session) -> None:
    u = usage.Usage()

    @contextlib.contextmanager
    def sessions() -> Generator[Session]:
        yield db_session

    for _ in range(2):
        u.record("a.service", "graphql", "graphql query x", cost=3)
        u.record("a.service", "graphql", "graphql query x", cached=True)
        u.flush(sessions)
    since = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=2)
    ((key, count),) = usage.report(db_session, since, "caller")
    assert (key, count.requests, count.cached, count.cost) == ("a.service [graphql]", 4, 2, 6)


def test_routes_and_reads_are_recognised() -> None:
    assert policy.route("GET", "/repos/o/r/pulls/12/files?page=2") == "GET /repos/o/r/pulls/:n/files"
    assert policy.route("POST", "/graphql", QUERY) == "graphql query viewer.login"
    assert policy.graphql_query(QUERY)
    assert policy.graphql_query(MUTATION) is None
    assert policy.graphql_query(json.dumps({"query": 'query { search(query: "mutation {") { n } }'}).encode())


def test_our_client_uses_the_gateway_only_while_it_listens(port: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "github_gateway_url", lambda: f"http://127.0.0.1:{port}")
    gh = ReviewGitHub("t")
    assert gh.api_url.endswith(str(port))
    assert gh.clone_url("o/r") == "https://github.com/o/r.git"
    monkeypatch.setattr(settings, "github_gateway_url", lambda: "http://127.0.0.1:1")
    assert ReviewGitHub("t").api_url == "https://api.github.com"


def node(number: int, status: str = "COMPLETED") -> dict[str, Any]:
    run = {"__typename": "CheckRun", "name": "ci", "status": status, "conclusion": "SUCCESS", "detailsUrl": "u"}
    rollup = {"state": "PENDING", "contexts": {"nodes": [run]}}
    return {
        "number": number,
        "state": "OPEN",
        "repository": {"nameWithOwner": "o/r"},
        "commits": {"nodes": [{"commit": {"statusCheckRollup": rollup}}]},
        "reviewThreads": {"nodes": [{"isResolved": True}, {"isResolved": False, "path": "a"}]},
    }


def test_many_pull_requests_cost_one_query_and_are_shared() -> None:
    api, queries = local.LocalApi(), list[str]()

    def graphql(query: str, _variables: dict[str, Any]) -> dict[str, Any]:
        queries.append(query)
        return {"p0": {"pullRequest": node(1)}, "p1": {"pullRequest": None}}

    path = "/_local/pr?ref=o/r%231&ref=o/r%232"
    api.handle(path, "me", graphql, lambda: 0)
    status, out = api.handle(path, "me", graphql, lambda: 0)
    assert status == 200
    assert len(queries) == 1
    first, missing = cast(list[dict[str, Any]], out["prs"])
    assert first["checks"] == [{"name": "ci", "result": "SUCCESS", "url": "u"}]
    assert [t["path"] for t in first["openThreads"]] == ["a"]
    assert missing["error"] == "not found"
    api.handle("/_local/pr?ref=o/r%231&ref=o/r%232", "me", graphql, lambda: 1)  # something was written since
    assert len(queries) == 2


def test_waiting_answers_when_the_checks_finish() -> None:
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    api = local.LocalApi(lambda: now[0], sleep)
    states = ["IN_PROGRESS", "IN_PROGRESS", "COMPLETED"]

    def graphql(_query: str, _variables: dict[str, Any]) -> dict[str, Any]:
        return {"p0": {"pullRequest": node(1, states.pop(0))}}

    status, out = api.handle("/_local/pr?ref=o/r%231&wait=checks", "me", graphql, lambda: 0)
    assert (status, out["pending"], states, now[0]) == (200, False, [], 2 * local.POLL)
    assert api.handle("/_local/pr?ref=nonsense", "me", graphql, lambda: 0)[0] == 400


def test_repositories_are_listed_once_an_hour_and_searched(stub: Any, gateway: server.Gateway, port: int) -> None:
    calls = list[str]()

    def graphql(query: str, _variables: dict[str, Any]) -> dict[str, Any]:
        calls.append(query)
        repo = {"nameWithOwner": "o/app", "description": "a thing", "defaultBranchRef": {"name": "main"}}
        return {"viewer": {"repositories": {"nodes": [repo], "pageInfo": {"hasNextPage": False}}}}

    api = local.LocalApi()
    assert api.handle("/_local/repos?q=thing", "me", graphql, lambda: 0)[1]["repos"][0]["defaultBranch"] == "main"
    assert api.handle("/_local/repos/o/app", "me", graphql, lambda: 5)[0] == 200  # writes do not age this list
    assert len(calls) == 1
    status, _, data = call(port, "GET", "/_local/nothing")
    assert (status, "message" in json.loads(data)) == (404, True)


def test_local_answers_through_the_gateway_with_the_callers_or_gh_login(
    stub: Any, gateway: server.Gateway, port: int
) -> None:
    status, _, data = call(port, "GET", "/_local/pr?ref=o/r%231")
    assert status == 502  # the stub's answer has no `data`
    assert "message" in json.loads(data)
    assert call(port, "GET", "/_local/repos", headers={"Authorization": ""})[0] == 401
    tokens = iter(["abc"])
    gateway.token_source = lambda: next(tokens)
    assert gateway.token() == gateway.token() == "abc"
    stub.remaining = 0
    call(port, "GET", "/repos/o/r/x")
    stub.used = 0
    gateway.state.allowances[(policy.identity("Bearer one"), "graphql")] = policy.Allowance(
        5000, 0, 5000, time.time() + 60
    )
    assert call(port, "GET", "/_local/prs")[0] == 403
    assert call(port, "POST", "/graphql", QUERY)[0] == 403
    assert call(port, "POST", "/graphql", MUTATION)[0] == 403


def test_open_pull_requests_are_read_page_by_page() -> None:
    pages = [{"hasNextPage": True, "endCursor": "1"}, {"hasNextPage": False}]
    asked: list[str] = []

    def graphql(_query: str, variables: dict[str, Any]) -> dict[str, Any]:
        asked.append(variables["q"])
        return {"search": {"nodes": [node(len(asked))], "pageInfo": pages[len(asked) - 1]}}

    api = local.LocalApi()
    status, out = api.handle("/_local/prs?repo=o/r", "me", graphql, lambda: 0)
    assert status == 200
    assert [p["number"] for p in cast(list[dict[str, Any]], out["prs"])] == [1, 2]
    assert "repo:o/r" in asked[0]
    assert api.handle("/_local/prs?repo=bad", "me", graphql, lambda: 0)[0] == 400
    assert api.handle("/_local/pr", "me", graphql, lambda: 0)[0] == 400
    assert api.handle("/_local/pr?ref=o/r%231&timeout=x", "me", graphql, lambda: 0)[0] == 400
    assert api.handle("/_local/repos/o/none", "me", _no_repos, lambda: 0)[0] == 404


def _no_repos(_query: str, _variables: dict[str, Any]) -> dict[str, Any]:
    return {"viewer": {"repositories": {"nodes": [], "pageInfo": {"hasNextPage": False}}}}


def test_downloads_stream_through_and_an_unreachable_host_is_a_502(stub: Any, port: int) -> None:
    status, _, data = call(port, "GET", "/rate_limit")
    assert (status, json.loads(data)) == (200, {"n": 1})
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("POST", "/repos/o/r/x", body=iter([b"ab", b"cd"]), headers={"Authorization": "a"}, encode_chunked=True)
    assert conn.getresponse().status == 200
    assert stub.seen[-1][3] == b"abcd"
    down = server.Gateway(lambda _host: http.client.HTTPConnection("127.0.0.1", 1))
    srv = server.TcpServer(0, down)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert call(srv.server_address[1], "GET", "/repos/o/r")[0] == 502
        assert call(srv.server_address[1], "GET", "http://elsewhere/x", headers={"Host": "127.0.0.1"})[0] == 400
    finally:
        srv.shutdown()


def test_a_secondary_limit_holds_the_token_and_the_cache_is_bounded() -> None:
    state = policy.State(clock=lambda: 100.0)
    state.observe("a", 403, {"Retry-After": "30"})
    refused = state.refusal("a", "core", background=False)
    assert refused
    assert refused[1] == 130.0
    big = b"x" * policy.MAX_ENTRY
    for i in range(policy.MAX_CACHE // policy.MAX_ENTRY + 3):
        state.put(str(i), policy.Entry(200, [], big, 0.0), state.generation)
    assert state.size <= policy.MAX_CACHE
    assert state.get("0") is None
    state.put("late", policy.Entry(200, [], b"", 0.0), state.generation - 1)
    assert state.get("late") is None
    state.put("kept", policy.Entry(200, [], b"", 5.0, etag="e"), state.generation)
    state.wrote()
    assert [e.stored for e in state.cache.values()] == [0.0]
    assert server.has_errors(b"not json")
    assert not server.has_errors(gzip.compress(b'{"data": 1}'))
    assert server.default_socket().endswith("strata-github.sock")


def test_the_commands_serve_and_report(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, short_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    @contextlib.contextmanager
    def session() -> Generator[Session]:
        yield db_session

    @contextlib.contextmanager
    def sessions() -> Generator[Any]:
        yield session

    monkeypatch.setattr(cli.db, "session", session)
    monkeypatch.setattr(cli.db, "sessions", sessions)
    served: list[tuple[str, int]] = []

    def serve(path: str, port: int, _sessions: Any) -> None:
        stop = threading.Event()
        threading.Timer(0.3, stop.set).start()
        real(path, 0, session, flush_every=0.1, stop=stop)
        served.append((path, port))

    real = server.serve
    monkeypatch.setattr(cli.server, "serve", serve)
    parser = argparse.ArgumentParser()
    cli.add_parser(parser.add_subparsers())
    a = parser.parse_args(["github", "gateway", "--socket", str(short_dir / "g"), "--port", "1"])
    assert a.fn(a) == 0
    assert served == [(str(short_dir / "g"), 1)]
    u = usage.Usage()
    u.record("x.service", "core", "GET /a", cost=1)
    u.flush(session)
    a = parser.parse_args(["github", "usage", "--by", "hour"])
    assert a.fn(a) == 0
    assert "[core]" in capsys.readouterr().out


def test_one_token_is_one_identity_and_a_negative_length_is_refused(port: int) -> None:
    assert policy.identity("token abc") == policy.identity("Bearer abc") != policy.identity("Bearer abd")
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(b"POST /x HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: -5\r\n\r\n")
        assert b" 400 " in s.recv(100)


def test_waiting_gives_only_a_new_head_time_to_start_its_checks() -> None:
    now = [datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC).timestamp()]
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    def answer(committed: str) -> local.Graphql:
        commit = {"commit": {"committedDate": committed, "statusCheckRollup": None}}
        pr = {"number": 1, "state": "OPEN", "commits": {"nodes": [commit]}}
        return lambda _q, _v: {"p0": {"pullRequest": pr}}

    for committed, waits in (("2025-01-01T00:00:00Z", 0), ("2025-12-31T23:59:00Z", 1)):
        slept.clear()
        api = local.LocalApi(lambda: now[0], sleep)
        api.handle("/_local/pr?ref=o/r%231&wait=checks", "me", answer(committed), lambda: 0)
        assert len(slept) == waits
