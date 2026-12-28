"""The gateway's sockets. `gh` reaches it over a unix socket (its `http_unix_socket` setting), where it speaks plain HTTP
with the real host in `Host`; our own code uses the loopback port, which only ever means the API. The gateway holds no
token: it forwards the caller's, over TLS."""

import contextlib
import gzip
import http.client
import json
import logging
import os
import re
import signal
import socket
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

from sqlalchemy.orm import Session

from strataagent.githubgateway import policy
from strataagent.githubgateway.local import LocalApi, Refused
from strataagent.githubgateway.usage import Usage

log = logging.getLogger(__name__)

API_HOST = "api.github.com"
# Where `gh` goes: the API, sign-in, uploads, and the storage that release files and run logs redirect to.
HOSTS = re.compile(r"(?:[\w-]+\.)*(?:github\.com|githubusercontent\.com|githubapp\.com|blob\.core\.windows\.net)")
# Units whose requests can wait: they stop first when the allowance runs low. Callers can also say so with a User-Agent.
BACKGROUND_UNITS = frozenset({"github-sync.service", "strata-agent-review-data.service"})
BACKGROUND_AGENTS = ("review-data", "review-replay")
HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)

Connect = Callable[[str], http.client.HTTPConnection]
TokenSource = Callable[[], str]


def gh_token() -> str:
    """The login `gh` holds, for `/_local/` requests on the owner-only socket that bring none of their own."""
    try:
        return subprocess.run(
            ["gh", "auth", "token"],  # noqa: S607 - the user's own gh
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def https(host: str) -> http.client.HTTPConnection:
    return http.client.HTTPSConnection(host, timeout=120)


def default_socket() -> str:
    base = os.environ.get("XDG_RUNTIME_DIR")
    if not base:
        base = f"/run/user/{os.getuid()}" if sys.platform != "win32" else tempfile.gettempdir()
    return str(Path(base) / "strata-github.sock")


def peer_caller(sock: socket.socket, agent: str) -> tuple[str, str]:
    """`(caller, unit)` of the process on the other end of a unix socket: an agent and its folder, else its systemd unit."""
    unit, folder = "", ""
    with contextlib.suppress(OSError, AttributeError):
        pid = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]
        folder = Path(os.readlink(f"/proc/{pid}/cwd")).name
        unit = Path(f"/proc/{pid}/cgroup").read_text().strip().rsplit("/", 1)[-1]
    by_agent = re.search(r"Agent/([A-Za-z][\w-]*?)(?:_[\d_-]+)?(?:_agent)?(?:\s|$)", agent)
    if by_agent:
        return f"{by_agent[1]}@{folder}", unit
    if unit.endswith(".service"):
        return unit, unit
    return f"{agent.split(' (')[0].split('/')[0] or 'unknown'}@{folder}", unit


class Gateway:
    def __init__(self, connect: Connect = https, *, concurrency: int = 10, token: TokenSource = gh_token) -> None:
        self.connect = connect
        self.local = LocalApi()
        self.token_source = token
        self.token_held = ("", 0.0)
        self.state = policy.State()
        self.usage = Usage()
        self.slots = threading.BoundedSemaphore(concurrency)  # bursts are what GitHub's secondary limits punish
        self.flights: dict[str, threading.Lock] = {}
        self.flights_lock = threading.Lock()

    def token(self) -> str:
        value, at = self.token_held
        if not value or time.monotonic() - at > 300:
            value = self.token_source()
            self.token_held = (value, time.monotonic())
        return value

    def flight(self, key: str) -> threading.Lock:
        """One upstream request at a time per distinct read: the others wait and take its answer."""
        with self.flights_lock:
            if len(self.flights) > 4096:
                self.flights = {k: v for k, v in self.flights.items() if v.locked()}
            return self.flights.setdefault(key, threading.Lock())


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "strata-github-gateway"
    unix = False  # True on the unix socket

    @property
    def gateway(self) -> Gateway:
        return cast(Any, self.server).gateway

    def log_message(self, format: str, *args: Any) -> None:  # the request log would carry query strings
        pass

    def handle_request(self) -> None:
        self.close_connection = True
        host = (self.headers.get("Host") or "").lower().removesuffix(":443").removesuffix(":80")
        if self.unix:
            if not HOSTS.fullmatch(host):
                return self.answer(403, [], b"host not allowed\n")
        elif host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):  # a web page rebinding a name to loopback
            return self.answer(403, [], b"host not allowed\n")
        else:
            host = API_HOST
        path = self.path
        if "://" in path:
            return self.answer(400, [], b"origin-form paths only\n")
        try:
            body = self.read_body()
        except ValueError:
            return self.answer(400, [], b"bad request body\n")
        try:
            if path.startswith("/_local/") and self.command == "GET":
                return self.answer_local(path)
            self.forward(host, path, body)
        except (OSError, http.client.HTTPException) as e:
            log.warning("%s %s%s failed: %s", self.command, host, path.split("?")[0], e)
            with contextlib.suppress(OSError):
                self.answer(502, [], f"could not reach {host}: {type(e).__name__}\n".encode())

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = handle_request

    def read_body(self) -> bytes:
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            parts: list[bytes] = []
            while size := int(self.rfile.readline().split(b";")[0], 16):
                parts.append(self.rfile.read(size))
                self.rfile.readline()
            while self.rfile.readline().strip():
                pass
            return b"".join(parts)
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0:  # read(-n) would wait for the client to close
            raise ValueError("negative Content-Length")
        return self.rfile.read(length)

    def upstream_headers(self, host: str) -> dict[str, str]:
        out = {k: v for k, v in self.headers.items() if k.lower() not in HOP | {"host", "content-length"}}
        out["Host"] = host
        if host == API_HOST:
            out = {k: v for k, v in out.items() if k.lower() != "accept-encoding"}
            out["Accept-Encoding"] = "identity"  # cached and read here, so never compressed
        return out

    def answer(self, status: int, headers: list[tuple[str, str]], body: bytes) -> None:
        self.send_response_only(status)
        for k, v in headers:
            if k.lower() not in HOP | {"content-length"}:
                self.send_header(k, v)
        length = (
            next((v for k, v in headers if k.lower() == "content-length"), None) if self.command == "HEAD" else None
        )
        self.send_header("Content-Length", length or str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def answer_local(self, path: str) -> None:
        gw = self.gateway
        auth = self.headers.get("Authorization") or ""
        if not auth and self.unix and (token := gw.token()):
            auth = f"Bearer {token}"
        if not auth:
            return self.answer(401, [], b"send an Authorization header\n")
        who = policy.identity(auth)
        agent = self.headers.get("User-Agent") or ""
        caller = peer_caller(self.connection, agent)[0] if self.unix else (agent.split(" ")[0] or "unknown")

        def graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
            sent = json.dumps({"query": query, "variables": variables}).encode()
            headers = {"Host": API_HOST, "Authorization": auth, "User-Agent": "strata-github-gateway"}
            headers["Content-Type"] = "application/json"
            route = policy.route("POST", "/graphql", sent)
            status, got, data = self.send(API_HOST, "/graphql", sent, headers, who, "graphql", False, "POST")
            if status == 0:
                gw.usage.record(caller, "graphql", route, refused=True)
                raise Refused(403, json.loads(data)["message"])
            gw.usage.record(caller, "graphql", route, cost=gw.state.observe(who, status, dict(got)))
            try:
                answer = json.loads(data)
            except ValueError:
                raise Refused(502, f"GitHub answered {status}") from None
            if status != 200 or not answer.get("data"):
                raise Refused(502 if status == 200 else status, str(answer.get("errors") or answer.get("message")))
            return answer["data"]

        status, value = gw.local.handle(path, who, graphql, lambda: gw.state.generation)
        self.answer(status, [("Content-Type", "application/json; charset=utf-8")], json.dumps(value).encode())

    def forward(self, host: str, path: str, body: bytes) -> None:
        gw, method = self.gateway, self.command
        bare = path.split("?", 1)[0]
        if host != API_HOST or bare == "/rate_limit":  # no allowance to save: stream it through
            return self.relay(host, path, body)
        agent = self.headers.get("User-Agent") or ""
        caller, unit = peer_caller(self.connection, agent) if self.unix else (agent.split(" ")[0] or "unknown", "")
        background = unit in BACKGROUND_UNITS or any(a in agent for a in BACKGROUND_AGENTS)
        who = policy.identity(self.headers.get("Authorization") or "")
        resource, route = policy.resource_of(method, bare), policy.route(method, path, body)
        read_graphql = method == "POST" and bare == "/graphql" and policy.graphql_query(body) is not None
        readable = read_graphql or (method == "GET" and not self.headers.get("If-None-Match"))
        if not readable:
            if method not in ("GET", "HEAD"):
                gw.state.wrote()
            status, headers, data = self.send(host, path, body, self.upstream_headers(host), who, resource, background)
            if status == 0:
                gw.usage.record(caller, resource, route, refused=True)
                return self.answer(403, headers, data)
            if method not in ("GET", "HEAD"):
                gw.state.wrote()  # a read that overlapped the write is not kept either
            gw.usage.record(caller, resource, route, cost=gw.state.observe(who, status, dict(headers)))
            return self.answer(status, headers, data)
        key = "\0".join(
            (
                who,
                method,
                path,
                self.headers.get("Accept") or "",
                body.decode("utf-8", "replace") if read_graphql else "",
            )
        )
        with gw.flight(key):
            entry = gw.state.get(key)
            if entry and gw.state.clock() - entry.stored < gw.state.ttl(who, resource):
                gw.usage.record(caller, resource, route, cached=True)
                return self.answer(entry.status, entry.headers, entry.body)
            sent = self.upstream_headers(host)
            if entry and entry.etag:
                sent["If-None-Match"] = entry.etag
            generation = gw.state.generation
            status, headers, data = self.send(host, path, body, sent, who, resource, background)
            if status == 0:
                gw.usage.record(caller, resource, route, refused=True)
                return self.answer(403, headers, data)
            cost = gw.state.observe(who, status, dict(headers))
            if status == 304 and entry:
                entry.stored = gw.state.clock()
                gw.usage.record(caller, resource, route, cached=True)
                return self.answer(entry.status, entry.headers, entry.body)
            gw.usage.record(caller, resource, route, cost=cost)
            etag = next((v for k, v in headers if k.lower() == "etag"), "") if not read_graphql else ""
            if status == 200 and not (read_graphql and has_errors(data)):
                gw.state.put(key, policy.Entry(status, headers, data, gw.state.clock(), etag), generation)
        self.answer(status, headers, data)

    def send(
        self,
        host: str,
        path: str,
        body: bytes,
        sent: dict[str, str],
        who: str,
        resource: str,
        background: bool,
        method: str = "",
    ) -> tuple[int, list[tuple[str, str]], bytes]:
        """The upstream answer, or status 0 with the refusal to give when nothing should be sent."""
        gw = self.gateway
        if refused := gw.state.refusal(who, resource, background):
            why, until = refused
            log.info("refused a %s request: %s", resource, why)
            headers = [
                ("Content-Type", "application/json; charset=utf-8"),
                ("X-RateLimit-Remaining", "0"),
                ("X-RateLimit-Reset", str(int(until))),
                ("X-RateLimit-Resource", resource),
                ("Retry-After", str(max(int(until - gw.state.clock()), 1))),
            ]
            message = f"RATE_LIMITED: {why}; it resets at {int(until)} (refused by the local GitHub gateway)"
            return 0, headers, json.dumps({"message": message, "errors": [{"message": message}]}).encode()
        with gw.slots:
            conn = gw.connect(host)
            try:
                conn.request(method or self.command, path, body=body or None, headers=sent)
                reply = conn.getresponse()
                return reply.status, reply.getheaders(), reply.read()
            finally:
                conn.close()

    def relay(self, host: str, path: str, body: bytes) -> None:
        """Pass a request through without keeping it: downloads can be large, so the answer is streamed."""
        conn = self.gateway.connect(host)
        try:
            conn.request(self.command, path, body=body or None, headers=self.upstream_headers(host))
            reply = conn.getresponse()
            self.send_response_only(reply.status)
            for k, v in reply.getheaders():
                if k.lower() not in HOP:
                    self.send_header(k, v)
            self.send_header("Connection", "close")  # an unsized body ends with the connection
            self.end_headers()
            while chunk := reply.read(65536):
                self.wfile.write(chunk)
        finally:
            conn.close()


def has_errors(body: bytes) -> bool:
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    try:
        return bool(json.loads(body).get("errors"))
    except (ValueError, AttributeError):
        return True


class UnixHandler(Handler):
    unix = True

    def address_string(self) -> str:
        return "local"


class TcpServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, gateway: Gateway) -> None:
        self.gateway = gateway
        super().__init__(("127.0.0.1", port), Handler)


if sys.platform != "win32":  # Windows has no unix sockets here: it gets the loopback port alone

    class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True
        request_queue_size = 64

        def __init__(self, path: str, gateway: Gateway) -> None:
            self.gateway = gateway
            Path(path).unlink(missing_ok=True)
            old = os.umask(0o177)  # the socket carries tokens in the clear: its owner only, from the moment it exists
            try:
                super().__init__(path, UnixHandler)
            finally:
                os.umask(old)


def serve(
    socket_path: str,
    port: int,
    sessions: Callable[[], AbstractContextManager[Session]],
    *,
    flush_every: float = 60.0,
    stop: threading.Event | None = None,
) -> None:
    gateway = Gateway()
    servers: list[socketserver.BaseServer] = [TcpServer(port, gateway)]
    if sys.platform != "win32":
        servers.append(UnixServer(socket_path, gateway))
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("GitHub gateway on %s and 127.0.0.1:%d", socket_path, port)
    if stop is None:
        stop = threading.Event()
        done = stop

        def quit_(_signum: int, _frame: object) -> None:
            done.set()

        signal.signal(signal.SIGTERM, quit_)
    try:
        while not stop.wait(flush_every):
            gateway.usage.flush(sessions)
    except KeyboardInterrupt:
        pass
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        Path(socket_path).unlink(missing_ok=True)
        gateway.usage.flush(sessions)
