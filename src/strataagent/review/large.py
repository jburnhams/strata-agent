"""Pull requests over the size gate: how to read them anyway (agent-design `spec/eval.md` "Massive pull requests",
`data/hypotheses/HYP-REVIEW-LARGE-*.yaml`).

The product skips a diff above 1,500 changed lines or 40 files. These are the pieces a review needs to take one on:

- pages: the diff cut into pages of about `page_chars`, an oversized file cut at line boundaries (every part names its file and position);
  the first page is in the opening message and `DiffPage` returns the others, so one reviewer can read a diff far bigger than one message;
- an order for the pages: patch order, or the riskiest files first (a file that changes a contract other files use before one that does not);
- groups: the files split between reviewers by position (`contiguous`), by directory, or by what refers to what (`linked`: a file joins
  the files that mention the names it defines, and a test joins its source), each file assigned to exactly one group;
- the openings and prompts of a group's reviewer, a whole-PR contract reviewer, and the lenses of the full grid.

Everything here is deterministic and cheap: no model call, only `git grep` over the checkout."""

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from strata_python.gitrepo import Checkout, CheckoutError

from strataagent.review import seed as seedmod
from strataagent.review.diff import DiffFormat, FileDiff, ReviewDiff
from strataagent.tools import ToolContext, ToolResult, ToolSpec

MAX_MANIFEST_ROWS = 220
MAX_CONTRACT_ROWS = 120
MAX_CONSUMER_NAMES = 50
RARE_IN_CHANGED = (
    6  # a name in more changed files than this does not tie them together (it is `self`, `id`, `name` in disguise)
)
_KEYWORD_DEF = re.compile(
    r"^\s*(?:export\s+|pub(?:\([a-z]+\))?\s+|public\s+|private\s+|protected\s+|internal\s+|static\s+|async\s+|abstract\s+|final\s+|override\s+|default\s+)*"
    r"(?:def|class|function\*?|fn|interface|struct|enum|trait|type|record|namespace)\s+([A-Za-z_][A-Za-z0-9_]{2,})"
)
_GO_FUNC = re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_][A-Za-z0-9_]{2,})")
_CONST = re.compile(
    r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_][A-Za-z0-9_]{2,})\s*[:=]"
)  # top level only (no indent): a local is not a contract
_MODIFIED = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|static|async|virtual|override|abstract|sealed|final|export|default|extern|unsafe|readonly|get|set)\s+)+"
    r"[\w<>\[\],.?*&:\s]*?\b([A-Za-z_][A-Za-z0-9_]{2,})\s*(?:\(|=>|\{\s*get|:)"
)


def def_name(line: str) -> str | None:
    """The name a line of source defines, when it is a function, class, type, exported constant or member signature; None for a local or a statement."""
    for pat in (_KEYWORD_DEF, _GO_FUNC, _CONST, _MODIFIED):
        m = pat.match(line)
        if m:
            return m.group(1)
    return None


_LOW = re.compile(
    r"(^|/)(docs?|vendor|node_modules|dist|build|generated|__snapshots__|fixtures?|testdata)/|\.(md|mdx|rst|txt|lock|snap|svg|json|ya?ml)$",
    re.I,
)
_TEST = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs)/|[._-](test|tests|spec)\.[a-z]+$|(^|/)test_[^/]+$|_test\.[a-z]+$|Tests?\.[a-z]+$",
    re.I,
)


def _empty_strs() -> list[str]:
    return []


@dataclass
class Group:
    """One reviewer's share: the files it reads (each file belongs to one group), and its pages of diff."""

    index: int
    paths: list[str]
    chars: int = 0
    pages: int = 1


@dataclass
class Plan:
    """How a large PR is read. JSON-safe through `to_json`, so it lives in the pipeline state and a restarted worker re-plans nothing."""

    mode: str
    partition: str
    order: list[str] = field(default_factory=_empty_strs)
    groups: list[Group] = field(default_factory=lambda: [])
    total_chars: int = 0

    def to_json(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "partition": self.partition,
            "order": self.order,
            "total_chars": self.total_chars,
            "groups": [{"index": g.index, "paths": g.paths, "chars": g.chars, "pages": g.pages} for g in self.groups],
        }

    @staticmethod
    def from_json(d: dict[str, Any]) -> "Plan":
        return Plan(
            mode=str(d["mode"]),
            partition=str(d["partition"]),
            order=list(d.get("order") or []),
            total_chars=int(d.get("total_chars") or 0),
            groups=[
                Group(int(g["index"]), list(g["paths"]), int(g["chars"]), int(g["pages"]))
                for g in d.get("groups") or []
            ],
        )


def _size(f: FileDiff, fmt: DiffFormat) -> int:
    return len(f.render(fmt))


def file_chars(f: FileDiff, fmt: DiffFormat) -> int:
    """How many characters a file's diff takes in a reviewer's message."""
    return _size(f, fmt)


def render_pages(files: list[FileDiff], fmt: DiffFormat, page_chars: int) -> list[str]:
    """The files' diffs in the given order cut into pages: a file stays whole when it fits, an oversized one is cut at line boundaries
    into parts that each repeat the file's header and say which part of how many they are."""
    pages: list[str] = []
    cur: list[str] = []
    used = 0

    def flush() -> None:
        nonlocal cur, used
        if cur:
            pages.append("".join(cur))
        cur, used = [], 0

    for f in files:
        r = f.render(fmt)
        if len(r) > page_chars:
            body = r[len(f.header) + 1 :] if r.startswith(f.header) else r
            rows = body.split("\n")
            parts: list[str] = []
            chunk: list[str] = []
            n = 0
            for row in rows:
                if n + len(row) + 1 > page_chars - len(f.header) - 80 and chunk:
                    parts.append("\n".join(chunk) + "\n")
                    chunk, n = [], 0
                chunk.append(row)
                n += len(row) + 1
            if chunk:
                parts.append("\n".join(chunk) + "\n")
            flush()
            for i, part in enumerate(parts, start=1):
                pages.append(f"{f.header}\n[part {i} of {len(parts)} of this file's diff]\n{part}")
            continue
        if used + len(r) > page_chars and cur:
            flush()
        cur.append(r)
        used += len(r)
    flush()
    return pages or [""]


def _names_defined(f: FileDiff) -> set[str]:
    out: set[str] = set()
    for line in (f.hunks or "").split("\n"):
        if line[:1] in "+-" and not line.startswith(("+++", "---")):
            n = def_name(line[1:])
            if n:
                out.add(n)
    return out


def _names_mentioned(f: FileDiff) -> set[str]:
    out: set[str] = set()
    for line in (f.hunks or "").split("\n"):
        if line[:1] in "+-" and not line.startswith(("+++", "---")):
            out.update(n for n in seedmod.IDENT.findall(line) if n.lower() not in seedmod._STOP)  # pyright: ignore[reportPrivateUsage]
    return out


def risk_order(co: Checkout, diff: ReviewDiff) -> list[str]:
    """Paths riskiest first: a file whose diff removes or changes a definition other files use, then one that adds definitions, then plain
    edits, then tests, then prose, data and generated files. Within a tier, the more files mention its changed names, the earlier."""
    defined = {f.path: _names_defined(f) for f in diff.files}
    removed_defs: dict[str, set[str]] = {}
    for f in diff.files:
        gone: set[str] = set()
        for line in (f.hunks or "").split("\n"):
            if line.startswith("-") and not line.startswith("---"):
                n = def_name(line[1:])
                if n:
                    gone.add(n)
        removed_defs[f.path] = gone
    names = sorted({n for ns in defined.values() for n in ns}, key=lambda n: (-len(n), n))[: MAX_CONSUMER_NAMES * 2]
    fan: dict[str, int] = {}
    for n in names:
        try:
            out = co.git(
                "grep", "-l", "-I", "-w", "-F", "--no-color", "-e", n, check=False, timeout=30, max_bytes=500_000
            )
        except CheckoutError:
            continue
        fan[n] = len([p for p in out.split("\n") if p])

    def key(f: FileDiff) -> tuple[int, int, str]:
        if _LOW.search(f.path):
            tier = 4
        elif _TEST.search(f.path):
            tier = 3
        elif removed_defs[f.path]:
            tier = 0  # a definition was changed or removed: its users may break
        elif defined[f.path]:
            tier = 1
        else:
            tier = 2
        fan_in = sum(min(fan.get(n, 0), 60) for n in defined[f.path] | removed_defs[f.path])
        return (tier, -fan_in, f.path)

    return [f.path for f in sorted(diff.files, key=key)]


def _balanced(units: list[tuple[list[str], int]], n: int) -> list[list[str]]:
    """Cut an ordered list of (paths, chars) units into at most `n` consecutive groups of near-equal size, never inside a unit."""
    total = sum(c for _, c in units) or 1
    target = total / n
    groups: list[list[str]] = [[]]
    used = 0.0
    for paths, c in units:
        if groups[-1] and len(groups) < n and used + c / 2 > target * len(groups):
            groups.append([])
        groups[-1].extend(paths)
        used += c
    return [g for g in groups if g]


def _dir_units(files: list[FileDiff], fmt: DiffFormat, limit: float) -> list[tuple[list[str], int]]:
    """Directories kept whole while they fit in `limit` characters, split by their children (then by file) when they do not, in path order."""
    sizes = {f.path: _size(f, fmt) for f in files}

    def walk(paths: list[str], depth: int) -> list[tuple[list[str], int]]:
        total = sum(sizes[p] for p in paths)
        if total <= limit or len(paths) == 1:
            return [(paths, total)]
        buckets: dict[str, list[str]] = defaultdict(list)
        for p in paths:
            parts = PurePosixPath(p).parts
            buckets[parts[depth] if len(parts) > depth + 1 else ""].append(p)
        if len(buckets) == 1 and "" not in buckets:
            return walk(paths, depth + 1)
        out: list[tuple[list[str], int]] = []
        for k in sorted(buckets):
            sub = buckets[k]
            if k == "":
                out += [([p], sizes[p]) for p in sorted(sub)]
            else:
                out += walk(sub, depth + 1)
        return out

    return walk(sorted(sizes), 0)


def _linked_units(co: Checkout, files: list[FileDiff], fmt: DiffFormat, limit: float) -> list[tuple[list[str], int]]:
    """Components of the graph that joins a file to the files mentioning a name it defines (a name that appears in at most
    `RARE_IN_CHANGED` changed files) and a test to its source; a component over `limit` is cut back into consecutive pieces."""
    del co  # the graph is built from the diff alone: an edge needs both ends changed
    by_path = {f.path: f for f in files}
    parent = {p: p for p in by_path}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    defines = {p: _names_defined(f) for p, f in by_path.items()}
    mentions = {p: _names_mentioned(f) for p, f in by_path.items()}
    holders: dict[str, set[str]] = defaultdict(set)
    for p, ns in mentions.items():
        for n in ns | defines[p]:
            holders[n].add(p)
    for p, ns in defines.items():
        for n in ns:
            others = holders[n]
            if 1 < len(others) <= RARE_IN_CHANGED:
                for o in others:
                    union(p, o)
    stems: dict[str, list[str]] = defaultdict(list)
    for p in by_path:
        stem = re.sub(r"(^test_|_test$|\.test$|\.spec$|Tests?$|^Test)", "", PurePosixPath(p).stem)
        stems[stem.lower()].append(p)
    for ps in stems.values():
        if 1 < len(ps) <= 4 and any(_TEST.search(p) for p in ps) and any(not _TEST.search(p) for p in ps):
            for q in ps[1:]:
                union(ps[0], q)
    comps: dict[str, list[str]] = defaultdict(list)
    for p in by_path:
        comps[find(p)].append(p)
    ordered = sorted(comps.values(), key=lambda c: min(c))
    sizes = {p: _size(f, fmt) for p, f in by_path.items()}
    units: list[tuple[list[str], int]] = []
    for comp in ordered:
        comp.sort()
        total = sum(sizes[p] for p in comp)
        if total <= limit:
            units.append((comp, total))
            continue
        cur: list[str] = []
        used = 0
        for p in comp:
            if cur and used + sizes[p] > limit:
                units.append((cur, used))
                cur, used = [], 0
            cur.append(p)
            used += sizes[p]
        if cur:
            units.append((cur, used))
    return units


def plan_groups(co: Checkout, diff: ReviewDiff, partition: str, *, page_chars: int, max_groups: int) -> list[Group]:
    """The files split into groups. The count is the diff's size over one page (at most `max_groups`); a group over a page is paged."""
    fmt = diff.fmt
    sizes = {f.path: _size(f, fmt) for f in diff.files}
    total = sum(sizes.values())
    n = max(1, min(max_groups, math.ceil(total / page_chars)))
    target = total / n
    if partition == "directory":
        units = _dir_units(diff.files, fmt, target)
    elif partition == "linked":
        units = _linked_units(co, diff.files, fmt, target)
    else:
        units = [([f.path], sizes[f.path]) for f in diff.files]
    if partition == "linked":
        # Components are packed largest first into the emptiest group: a linked set stays together, balance is secondary to that.
        bins: list[list[str]] = [[] for _ in range(n)]
        load = [0] * n
        for paths, c in sorted(units, key=lambda u: -u[1]):
            i = load.index(min(load))
            bins[i].extend(paths)
            load[i] += c
        order = {f.path: i for i, f in enumerate(diff.files)}
        grouped = [sorted(b, key=lambda p: order[p]) for b in bins if b]
    else:
        grouped = _balanced(units, n)
    out: list[Group] = []
    for i, paths in enumerate(grouped, start=1):
        chars = sum(sizes[p] for p in paths)
        out.append(Group(i, paths, chars, max(1, math.ceil(chars / page_chars))))
    return out


def make_plan(co: Checkout, diff: ReviewDiff, *, mode: str, partition: str, page_chars: int, max_groups: int) -> Plan:
    """The plan for one large PR under the arm's mode."""
    total = sum(_size(f, diff.fmt) for f in diff.files)
    plan = Plan(mode=mode, partition=partition, total_chars=total)
    if mode == "partition":
        plan.groups = plan_groups(co, diff, partition, page_chars=page_chars, max_groups=max_groups)
        plan.order = [p for g in plan.groups for p in g.paths]
    else:
        plan.order = risk_order(co, diff) if mode == "paged-risk" else [f.path for f in diff.files]
        plan.groups = [Group(1, plan.order, total, max(1, math.ceil(total / page_chars)))]
    return plan


def files_in(diff: ReviewDiff, paths: list[str]) -> list[FileDiff]:
    by_path = {f.path: f for f in diff.files}
    return [by_path[p] for p in paths if p in by_path]


def subdiff(diff: ReviewDiff, paths: list[str]) -> ReviewDiff:
    """The diff restricted to some files, in the order given: the completion gate then accepts a finding only in those files."""
    return ReviewDiff(base_sha=diff.base_sha, head_sha=diff.head_sha, files=files_in(diff, paths), fmt=diff.fmt)


def manifest(diff: ReviewDiff, plan: Plan, mine: Group | None) -> str:
    """Every changed file with its disposition. Your own files in full; other groups' files by name (a very large PR: by folder)."""
    where = {p: g.index for g in plan.groups for p in g.paths}
    rows: list[str] = []
    other_dirs: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for f in diff.files:
        name = f"{f.old_path} -> {f.path}" if f.status == "R" and f.old_path else f.path
        tail = f" [hunks elided: {f.elided}; read it with ReadFile]" if f.elided is not None else ""
        owner = where.get(f.path)
        label = "" if mine is None and plan.mode != "partition" else f" [group {owner}]"
        row = f"{f.status} {name} (+{f.added} -{f.removed}){label}{tail}"
        if mine is not None and owner != mine.index and len(diff.files) > MAX_MANIFEST_ROWS:
            top = str(PurePosixPath(f.path).parent)
            other_dirs[owner or 0][top] += 1
            continue
        rows.append(row)
    if other_dirs:
        rows.append("Files of the other groups, by folder (their reviewers read these diffs):")
        for gi in sorted(other_dirs):
            ds = sorted(other_dirs[gi].items(), key=lambda kv: -kv[1])[:8]
            rows.append(f"  group {gi}: " + ", ".join(f"{d or '.'} ({n})" for d, n in ds))
    elif len(rows) > MAX_MANIFEST_ROWS:
        extra = len(rows) - MAX_MANIFEST_ROWS
        rows = rows[:MAX_MANIFEST_ROWS] + [f"[{extra} more files not listed; `DiffPage` shows every file in order]"]
    return "\n".join(rows)


def contract_digest(co: Checkout, diff: ReviewDiff, plan: Plan) -> str:
    """What the whole-PR reviewer needs that no single group's reviewer sees: the definitions this PR changes or removes (old signature next
    to new), and where unchanged files still use those names."""
    where = {p: g.index for g in plan.groups for p in g.paths}
    old: dict[str, tuple[str, str, int]] = {}
    new: dict[str, tuple[str, str, int]] = {}
    for f in diff.files:
        if f.hunks is None:
            continue
        line_no = 0
        for line in f.hunks.split("\n"):
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            if m:
                line_no = int(m.group(1))
                continue
            if line.startswith("+") and not line.startswith("+++"):
                dn = def_name(line[1:])
                if dn:
                    new.setdefault(dn, (f.path, line[1:].strip(), line_no))
                line_no += 1
            elif line.startswith("-") and not line.startswith("---"):
                dn = def_name(line[1:])
                if dn:
                    old.setdefault(dn, (f.path, line[1:].strip(), line_no))
            elif line.startswith(" "):
                line_no += 1
    rows: list[str] = []
    risky: list[str] = []
    for name in sorted(set(old) | set(new)):
        o, n = old.get(name), new.get(name)
        if o and n and o[1] == n[1]:
            continue
        g = lambda p: f"group {where.get(p, '?')}"  # noqa: E731
        if o and n:
            rows.append(
                f"changed {name}: {o[0]} ({g(o[0])})\n    was: {o[1][:160]}\n    now: {n[1][:160]}  [{n[0]}:{n[2]}]"
            )
            risky.append(name)
        elif o:
            rows.append(f"removed {name}: {o[0]} ({g(o[0])})\n    was: {o[1][:160]}")
            risky.append(name)
        elif n:
            rows.append(f"added {name}: {n[0]}:{n[2]} ({g(n[0])})  {n[1][:160]}")
        if len(rows) >= MAX_CONTRACT_ROWS:
            rows.append("[more changed definitions not listed]")
            break
    changed = {f.path for f in diff.files} | {f.old_path for f in diff.files if f.old_path}
    uses: list[str] = []
    for name in risky[:MAX_CONSUMER_NAMES]:
        try:
            out = co.git(
                "grep", "-n", "-I", "-w", "-F", "--no-color", "-e", name, check=False, timeout=30, max_bytes=800_000
            )
        except CheckoutError:
            continue
        hits = [r for r in out.split("\n") if r and r.split(":", 1)[0] not in changed]
        if hits:
            shown = "; ".join(h[:140] for h in hits[:3])
            uses.append(f"{name}: {len(hits)} use(s) in files this PR does not touch, e.g. {shown}")
    text = (
        "<changed_definitions>\n"
        + ("\n".join(rows) if rows else "(none found by pattern)")
        + "\n</changed_definitions>"
    )
    text += "\n<unchanged_consumers>\n" + ("\n".join(uses) if uses else "(none found)") + "\n</unchanged_consumers>"
    return text


def make_diff_page(pages: list[str], note: str = "") -> ToolSpec:
    """The pages after the first, on request. A page is sized to fit one message, so it is never spilled to storage."""

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        n = args.get("page")
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(pages):
            return ToolResult(text=f"Error: `page` is a number from 1 to {len(pages)}.", is_error=True)
        return ToolResult(text=f"<diff_page {n} of {len(pages)}>\n{pages[n - 1].rstrip()}\n</diff_page>")

    return ToolSpec(
        name="DiffPage",
        description=(
            f"Page `page` (1 to {len(pages)}) of the diff you were given the first page of. {note}Line-numbered like the diff in your first message; "
            "a finding anchors to a line it shows."
        ),
        parameters={"type": "object", "properties": {"page": {"type": "integer"}}, "required": ["page"]},
        handler=handle,
        read_only=True,
        no_spill=True,
    )


PAGED_PROMPT = """

This pull request is larger than one message holds, so its diff is in pages: the first is below, and `DiffPage` returns the others
(<changed_files> lists every file; {order}). Read every page, one after another, and review each as you read it: do the checks above on its
changed code before moving to the next page. The pages already read stay in this conversation, so note what later pages may break (a
changed signature, a removed function, a renamed key) and check it against them. A finding anchors to a line of a page you were shown.
Your turn target is larger for this pull request: about {turns} turns, and finish only after the last page."""

GROUP_PROMPT = """

This pull request is large, so it is split between reviewers. You are reviewer {index} of {count} and read group {index}: the files in
<your_files>{paged}. The other groups' files are listed in <changed_files> (by name or folder) and read by other reviewers; you can read them
yourself with ReadFile and FileDiff, but report findings only in your own files, anchored to a line of your diff. Where your files change
something other files depend on (a signature, a return value, an accepted input, a key, a schema), check those uses, in unchanged files
and in other groups' files, and anchor the finding to your changed line. Your turn target is about {turns} turns."""

GLOBAL_PROMPT = """

This pull request is large and was split between reviewers, each of whom read their own group's diff and reported what is inside it. You are
the whole-PR reviewer. You do not re-review the groups. You look for what no single group can see: a contract changed in one place and
used in another (a signature, a return value or what it can be, an accepted input, an error, a config key or a schema), a rename or move
that left a stale reference, an order that breaks a rollout (a migration or schema step relative to the code that needs it), and a change
whose callers or tests sit in another group or in an unchanged file. <changed_definitions> and <unchanged_consumers> list the definitions
this PR changed and where unchanged files still use them; <group_reports> says what each group's reviewer covered and found, so do not
repeat it. For each candidate: open the new code with FileDiff or ReadFile, the old code with BaseRead, and the consumer with References,
Definition or ReadFile, trace one input that reaches the break, and only then report it, anchored to the changed line. Your turn target is
about {turns} turns. A pull request with no cross-group break is a correct outcome: finish with no findings."""

GLOBAL_GENERIC_PROMPT = """

This pull request is large and was split between reviewers, each of whom read their own group's diff. You are the whole-PR reviewer: read
what each group's reviewer reported (<group_reports>), look at the pull request as a whole, and report problems the group reviewers are
likely to have missed, anchored to a changed line. Do not repeat what they reported. Your turn target is about {turns} turns."""

LOCAL_LENSES = {
    "logic": "Your lens is logic and state: wrong conditions, off-by-ones, wrong or swapped values, unhandled None and error paths, state left behind on failure, races.",
    "contracts": "Your lens is contracts: every call into and out of the changed code against the callee's signature and data shape; changed return values, accepted inputs and error behaviour against their users.",
    "tests": "Your lens is tests and documentation: new behaviour or branches with no test, tests that cannot fail or mock away what they claim to check, comments, docs and messages the change leaves false.",
    "safety": "Your lens is security and reliability: injection, secrets, missing authorisation or validation, path handling, unsafe parsing, missing timeouts, retries and cleanup, swallowed errors.",
}
GLOBAL_LENSES = {
    "contract": "Your lens is changed contracts: a signature, return value, accepted input, error or key changed in one place and used in another.",
    "rollout": "Your lens is rollout order: a migration, schema or config change relative to the code that needs it, deploy order, backward compatibility of data already stored.",
    "schema": "Your lens is schema and API deltas: for each changed schema, type, message or endpoint, find every old and new consumer and producer and check both sides.",
    "moves": "Your lens is moves and renames: a moved, renamed, split or merged file or symbol; find every stale reference, import, registration and string that still names the old one.",
    "state": "Your lens is cross-cutting state and errors: an invariant, lock, cache, transaction or error convention that several changed places must keep together, and a place that no longer does.",
}


def turn_target(pages: int) -> int:
    """The turns a group's reviewer is told to aim for: the base prompt's twelve, again for each further page."""
    return min(60, 12 * pages)


def worker_turns(pages: int) -> int:
    """The most turns it may take: never under the single pass's budget of 40, more for each further page."""
    return min(100, 40 + 15 * (pages - 1))


def group_opening(diff: ReviewDiff, group: Group, plan: Plan, pages: list[str]) -> str:
    """The group reviewer's share of the opening message: its file list and the first page of its diff."""
    mine = [f"{f.status} {f.path} (+{f.added} -{f.removed})" for f in files_in(diff, group.paths)]
    note = f'<diff_page 1 of {len(pages)} format="{diff.fmt}">\n{pages[0].rstrip()}\n</diff_page>' + (
        "\n" + f"[{len(pages) - 1} more pages: DiffPage(page=2..{len(pages)})]" if len(pages) > 1 else ""
    )
    return "<your_files>\n" + "\n".join(mine) + "\n</your_files>\n" + note


def sample_group_report(index: int, outcome: dict[str, Any], pages_read: int, pages: int) -> str:
    finds = outcome.get("findings") or []
    lines = [
        f"group {index}: pages read {pages_read} of {pages}, {len(finds)} finding(s){' (the reviewer did not finish)' if outcome.get('tolerated') else ''}. {str(outcome.get('summary') or '')[:500]}"
    ]
    for f in finds[:12]:
        lines.append(f"  - {f.get('path')}:{f.get('line')} {str(f.get('title'))[:120]}")
    return "\n".join(lines)
