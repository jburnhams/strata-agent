"""Pull requests over the size gate: split between several reviewers, each reading its own share in pages.

ReviewBench (agent-design `HYP-REVIEW-LARGE-*`, docs/review-prompt-changes.md "Large pull requests") compared one reviewer paging through the whole
diff with a diff split between reviewers, by position, by folder, or by what refers to what. A split read more of the pull request, and the position
split (`contiguous`: the files in patch order, cut into runs of near-equal size) did as well as the cleverer ones, so that is what runs here.

- the diff is cut into groups of about `PAGE_CHARS` (at most `MAX_GROUPS`); each file is in exactly one group;
- a group's reviewer gets its files' diff in pages (the first in its opening message, `DiffPage` for the others), the list of every changed file
  with the group each is in, and the same tools as a single review; its completion gate accepts a finding only in its own files;
- the findings of all the groups are pooled like those of two passes (`review/passes.py`).

Everything here is deterministic and cheap: no model call."""

import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, cast

from strataagent.review.diff import HEADER, DiffFormat, FileDiff, ReviewDiff
from strataagent.tools import ToolContext, ToolResult, ToolSpec

PAGE_CHARS = 60_000  # a page fits one message with room for the opening and the tool results that follow
MAX_GROUPS = 8
# A mid-size diff (under the size limits, over `review_split_chars`) is cut into groups of about this many characters: the size at which a split
# of small pull requests was measured (ReviewBench, agent-design EVAL-REVIEWBENCH-PASSES).
MID_GROUP_CHARS = 15_000
# A diff over this is not read at all (a generated or vendored bulk): eight reviewers at their turn limit could not read it anyway.
MAX_LARGE_CHARS = MAX_GROUPS * PAGE_CHARS * 8
MAX_MANIFEST_ROWS = 220


@dataclass
class Group:
    """One reviewer's share: the files it reads (each file belongs to one group), and the pages of their diff."""

    index: int
    paths: list[str]
    chars: int = 0
    pages: int = 1


@dataclass
class Plan:
    """How a large PR is read. JSON-safe through `to_json`, so it lives in the pipeline state and a restarted worker re-plans nothing."""

    total_chars: int = 0
    groups: list[Group] = field(default_factory=lambda: [])

    def to_json(self) -> dict[str, Any]:
        return {
            "total_chars": self.total_chars,
            "groups": [{"index": g.index, "paths": g.paths, "chars": g.chars, "pages": g.pages} for g in self.groups],
        }

    @staticmethod
    def from_json(d: dict[str, Any]) -> "Plan":
        raw = cast(list[dict[str, Any]], d.get("groups") or [])
        return Plan(
            total_chars=int(d.get("total_chars") or 0),
            groups=[
                Group(int(g["index"]), [str(p) for p in g["paths"]], int(g["chars"]), int(g["pages"])) for g in raw
            ],
        )


def file_chars(f: FileDiff, fmt: DiffFormat) -> int:
    """How many characters a file's diff takes in a reviewer's message."""
    return len(f.render(fmt))


def render_pages(files: list[FileDiff], fmt: DiffFormat, page_chars: int | None = None) -> list[str]:
    """The files' diffs in the given order cut into pages: a file stays whole when it fits, an oversized one is cut at line boundaries
    into parts that each repeat the file's header and say which part of how many they are."""
    page_chars = page_chars or PAGE_CHARS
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
            parts: list[str] = []
            chunk: list[str] = []
            n = 0
            budget = max(200, page_chars - len(f.header) - 80)
            for row in body.split("\n"):
                if len(row) > budget:  # one line longer than a page (minified code, a data blob): cut, and say so
                    row = row[: budget - 60] + f" [line cut: {len(row) - budget + 60} more characters]"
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


def make_plan(
    diff: ReviewDiff,
    *,
    page_chars: int | None = None,
    max_groups: int | None = None,
    group_chars: int | None = None,
    min_groups: int = 1,
) -> Plan:
    """The files in patch order, cut into as many runs as the diff has groups of `group_chars` (default one page, `page_chars`; at most
    `max_groups`, at least `min_groups` while there are files for them); a run over a page is paged."""
    page_chars, max_groups = page_chars or PAGE_CHARS, max_groups or MAX_GROUPS
    sizes = {f.path: file_chars(f, diff.fmt) for f in diff.files}
    total = sum(sizes.values())
    n = max(min(min_groups, len(diff.files)), 1, min(max_groups, math.ceil(total / (group_chars or page_chars))))
    grouped = _balanced([([f.path], sizes[f.path]) for f in diff.files], n)
    plan = Plan(total_chars=total)
    for i, paths in enumerate(grouped, start=1):
        chars = sum(sizes[p] for p in paths)
        plan.groups.append(Group(i, paths, chars, max(1, math.ceil(chars / page_chars))))
    return plan


def files_in(diff: ReviewDiff, paths: list[str]) -> list[FileDiff]:
    by_path = {f.path: f for f in diff.files}
    return [by_path[p] for p in paths if p in by_path]


def subdiff(diff: ReviewDiff, paths: list[str]) -> ReviewDiff:
    """The diff restricted to some files, in the order given: the completion gate then accepts a finding only in those files."""
    return ReviewDiff(base_sha=diff.base_sha, head_sha=diff.head_sha, files=files_in(diff, paths), fmt=diff.fmt)


def manifest(diff: ReviewDiff, plan: Plan, mine: Group) -> str:
    """Every changed file with the group that reads it. A very large PR lists the other groups' files by folder."""
    where = {p: g.index for g in plan.groups for p in g.paths}
    rows: list[str] = []
    other_dirs: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for f in diff.files:
        name = f"{f.old_path} -> {f.path}" if f.status == "R" and f.old_path else f.path
        tail = f" [hunks elided: {f.elided}; read it with ReadFile]" if f.elided is not None else ""
        owner = where.get(f.path)
        if owner != mine.index and len(diff.files) > MAX_MANIFEST_ROWS:
            other_dirs[owner or 0][str(PurePosixPath(f.path).parent)] += 1
            continue
        rows.append(f"{f.status} {name} (+{f.added} -{f.removed}) [group {owner}]{tail}")
    if other_dirs:
        rows.append("Files of the other groups, by folder (their reviewers read these diffs):")
        for gi in sorted(other_dirs):
            ds = sorted(other_dirs[gi].items(), key=lambda kv: -kv[1])[:8]
            rows.append(f"  group {gi}: " + ", ".join(f"{d or '.'} ({n})" for d, n in ds))
    return "\n".join(rows)


def group_opening(diff: ReviewDiff, group: Group, pages: list[str]) -> str:
    """The group reviewer's share of the opening message: its file list and the first page of its diff."""
    mine = [f"{f.status} {f.path} (+{f.added} -{f.removed})" for f in files_in(diff, group.paths)]
    more = f"\n[{len(pages) - 1} more pages: DiffPage(page=2..{len(pages)})]" if len(pages) > 1 else ""
    return (
        "<your_files>\n"
        + "\n".join(mine)
        + "\n</your_files>\n"
        + f'<diff_page 1 of {len(pages)} format="{diff.fmt}">\n{pages[0].rstrip()}\n</diff_page>'
        + more
    )


def not_shown(diff: ReviewDiff, pages: list[str] | None) -> frozenset[str]:
    """The changed files a reviewer has not seen from its first message: those on later pages of its diff, and those left out
    for their size. Generated files, data and prose are left out on purpose and are not asked for."""
    out = {
        f.path
        for f in diff.files
        if f.elided is not None and ("over the size budget" in f.elided or "per-file limit" in f.elided)
    }
    if pages and len(pages) > 1:
        first = {(m.group(3) or m.group(4)) for row in pages[0].split("\n") if (m := HEADER.match(row))}
        out |= {f.path for f in diff.files if f.hunks is not None and f.path not in first}
    return frozenset(out)


def make_diff_page(pages: list[str]) -> ToolSpec:
    """The pages after the first, on request. A page is sized to fit one message, so it is never spilled to storage."""

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        n = args.get("page")
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(pages):
            return ToolResult(text=f"Error: `page` is a number from 1 to {len(pages)}.", is_error=True)
        return ToolResult(text=f"<diff_page {n} of {len(pages)}>\n{pages[n - 1].rstrip()}\n</diff_page>")

    return ToolSpec(
        name="DiffPage",
        description=(
            f"Page `page` (1 to {len(pages)}) of the diff you were given the first page of. Line-numbered like the diff in your first message; "
            "a finding anchors to a line it shows."
        ),
        parameters={"type": "object", "properties": {"page": {"type": "integer"}}, "required": ["page"]},
        handler=handle,
        read_only=True,
        no_spill=True,
    )


GROUP_PROMPT = """

This pull request is large, so it is split between reviewers. You are reviewer {index} of {count} and read group {index}: the files in
<your_files>{paged}. The other groups' files are listed in <changed_files> (by name or folder) and read by other reviewers; you can read them
yourself with ReadFile and FileDiff, but report findings only in your own files, anchored to a line of your diff. Where your files change
something other files depend on (a signature, a return value, an accepted input, a key, a schema), check those uses, in unchanged files
and in other groups' files, and anchor the finding to your changed line. Your turn target is about {turns} turns."""


def turn_target(pages: int) -> int:
    """The turns a group's reviewer is told to aim for: the base prompt's twelve, again for each further page."""
    return min(60, 12 * pages)


def worker_turns(pages: int) -> int:
    """The most turns it may take: never under the single pass's budget of 40, more for each further page."""
    return min(100, 40 + 15 * (pages - 1))
