"""What the gateway decides about a request, apart from any socket: what may be answered from memory, who is refused when the
allowance runs low, and what a request cost. GitHub's allowance is per token and per resource (`core`, `graphql`, `search`),
so all of it is kept by a hash of the `Authorization` header; the header itself is never stored or logged."""

import hashlib
import json
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

# Background work (the data sync, the nightly repository jobs) stops while this much is left, so interactive work and reviews keep going.
RESERVE = {"core": 1500, "graphql": 1500}
# A GraphQL answer has no validator to check it with, so it is only held briefly: long enough to fold several watchers of one
# pull request into one query, short enough that "did CI pass?" after a push is not answered from before it.
GRAPHQL_TTL = 15.0
GRAPHQL_TTL_LOW = 45.0  # when little is left
LOW = 1000
REST_TTL = 5.0  # after this a REST answer is checked with its ETag, and an unchanged one (304) costs nothing
MAX_ENTRY = 2_000_000
MAX_CACHE = 64_000_000


def identity(authorization: str) -> str:
    token = re.sub(r"^\s*(token|bearer)\s+", "", authorization, flags=re.IGNORECASE)  # `gh` and we name it differently
    return hashlib.sha256(token.encode()).hexdigest()[:16] if token else "anonymous"


def resource_of(method: str, path: str) -> str:
    if path.startswith("/graphql"):
        return "graphql"
    if path.startswith("/search/code"):
        return "code_search"
    return "search" if path.startswith("/search/") else "core"


def graphql_query(body: bytes) -> str | None:
    """The query text when `body` only reads; None for a mutation or anything unclear (which is then never cached)."""
    try:
        data = json.loads(body)
        text = str(data["query"])
    except (ValueError, KeyError, TypeError):
        return None
    bare = re.sub(r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|#[^\n]*', " ", text)
    if re.search(r"\b(mutation|subscription)\b\s*[\w({@]", bare):
        return None
    return text


def route(method: str, path: str, body: bytes = b"") -> str:
    """A request's shape for the usage report: ids and commit hashes folded, the repository kept."""
    path = path.split("?", 1)[0]
    if path == "/graphql":
        try:
            text = str(json.loads(body)["query"])
        except (ValueError, KeyError, TypeError):
            return "POST /graphql"
        named = re.match(r"\s*(query|mutation)\s+(\w+)", text)
        if named:
            return f"graphql {named[1]} {named[2]}"[:200]
        fields = re.search(r"\{\s*(?:\w+\s*:\s*)?(\w+)(?:[^{]*\{\s*(?:\w+\s*:\s*)?(\w+))?", text)
        kind = "mutation" if text.lstrip().startswith("mutation") else "query"
        return f"graphql {kind} {'.'.join(g for g in fields.groups() if g) if fields else '?'}"[:200]
    path = re.sub(r"/[0-9a-f]{40}(?=/|$)", "/:sha", path)
    path = re.sub(r"/\d+(?=/|$)", "/:n", path)
    path = re.sub(r"(/(?:contents|git/refs?|compare|branches))/.*", r"\1/:ref", path)
    return f"{method} {path}"[:200]


@dataclass
class Entry:
    status: int
    headers: list[tuple[str, str]]
    body: bytes
    stored: float
    etag: str = ""


@dataclass
class Allowance:
    limit: int = 0
    remaining: int = 0
    used: int = 0
    reset: float = 0.0


@dataclass
class State:
    """The cache and the allowances, shared by every request thread."""

    clock: Callable[[], float] = time.time
    cache: "OrderedDict[str, Entry]" = field(default_factory=lambda: OrderedDict[str, Entry]())
    allowances: dict[tuple[str, str], Allowance] = field(default_factory=lambda: dict[tuple[str, str], Allowance]())
    held: dict[str, float] = field(default_factory=lambda: dict[str, float]())  # secondary limit: identity -> until
    generation: int = 0  # moved by every write, so an answer read before one is not stored after it
    size: int = 0
    lock: threading.RLock = field(default_factory=threading.RLock)

    def get(self, key: str) -> Entry | None:
        with self.lock:
            entry = self.cache.get(key)
            if entry is not None:
                self.cache.move_to_end(key)
            return entry

    def put(self, key: str, entry: Entry, generation: int) -> None:
        with self.lock:
            if generation != self.generation or len(entry.body) > MAX_ENTRY:
                return
            old = self.cache.pop(key, None)
            self.size -= len(old.body) if old else 0
            self.cache[key] = entry
            self.size += len(entry.body)
            while self.size > MAX_CACHE and self.cache:
                self.size -= len(self.cache.popitem(last=False)[1].body)

    def wrote(self) -> None:
        """Something may have changed: forget the answers that cannot be checked, keep the ones an ETag can check."""
        with self.lock:
            self.generation += 1
            for key, entry in list(self.cache.items()):
                if entry.etag:
                    entry.stored = 0.0
                else:
                    self.size -= len(entry.body)
                    del self.cache[key]

    def ttl(self, who: str, resource: str) -> float:
        if resource != "graphql":
            return REST_TTL
        a = self.allowances.get((who, resource))
        return GRAPHQL_TTL_LOW if a and a.remaining < LOW and a.reset > self.clock() else GRAPHQL_TTL

    def refusal(self, who: str, resource: str, background: bool) -> tuple[str, float] | None:
        """Why a request must not be sent now, and until when; None to send it."""
        now = self.clock()
        until = self.held.get(who, 0.0)
        if until > now:
            return "GitHub asked this token to slow down (secondary rate limit)", until
        a = self.allowances.get((who, resource))
        if a is None or a.reset <= now:
            return None
        if a.remaining <= 0:
            return f"API rate limit exceeded: the {resource} allowance is used up", a.reset
        reserve = min(RESERVE.get(resource, 0), a.limit // 3)
        if background and a.remaining < reserve:
            return f"API rate limit: the rest of the {resource} allowance is kept for interactive work", a.reset
        return None

    def observe(self, who: str, status: int, headers: Mapping[str, str]) -> int:
        """Take in the allowance an answer reports; returns what the request cost (0 for a free one)."""
        lower = {k.lower(): v for k, v in headers.items()}
        retry = lower.get("retry-after", "")
        with self.lock:
            if status in (403, 429) and retry.isdigit():
                self.held[who] = self.clock() + int(retry)
            resource = lower.get("x-ratelimit-resource", "")
            try:
                limit = int(lower["x-ratelimit-limit"])
                remaining = int(lower["x-ratelimit-remaining"])
                used = int(lower["x-ratelimit-used"])
                reset = float(lower["x-ratelimit-reset"])
            except (KeyError, ValueError):
                return 0
            before = self.allowances.get((who, resource))
            same = before is not None and before.reset == reset
            if before is None or not same or used >= before.used:  # answers can arrive out of order
                self.allowances[(who, resource)] = Allowance(limit, remaining, used, reset)
            if status == 304:
                return 0
            if resource != "graphql":
                return 1
            # Approximate when several queries run at once: the difference in `used` since the last answer seen.
            return max(used - before.used, 0) if before is not None and same else 1
