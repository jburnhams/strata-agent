"""Whether a finding was acted on: did the code it points at change between the commit reviewed and the pull request's last commit?

agent-design `spec/medium.md` §3e: a finding counts as acted on only when the code at its anchored lines, or the symbol it names,
changed before the merge. The pull request's own last commit is read, not the merge commit: what the base branch did meanwhile answers no finding. A resolved thread, a reaction or a reply saying "fixed" never counts, because a click costs nothing. This is the code
resolution rate others publish, so ours can be read beside it.

The two versions of the file are read from GitHub and compared line by line, rather than asking GitHub to compare the commits: after a rebase or
a force push that comparison starts at the old base and shows the whole pull request as changed. Only merged pull requests are looked at, since
an open one may still act. The answer is kept in `rd_items.acted` with the head it was read against.

What it cannot see: a fix made in another file, a changed test that answers the finding, or an edit near the lines for another reason. The first
two undercount and the last overcounts, equally for every reviewer and arm, so it is for comparing them and not an absolute."""

import re
from collections import defaultdict
from collections.abc import Callable
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.models import RdFile, RdItem, RdPr
from strataagent.reviewdata.features import as_dict

LINES, SYMBOL, NONE, UNKNOWN = "lines", "symbol", "none", "unknown"
SLACK = 3  # a guard is added just above the line it protects: the same reach as the store's other line matches (golden.LINE_SLACK)
MAX_BLOCK = 120  # a named class of many hundred lines changes for many reasons
HUNK_CUT = 4000  # `collect` keeps this much of a diff hunk, and the anchored line is its last one
BATCH = 20  # files (two versions each) read in one query
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_NAMED = re.compile(r"`([A-Za-z_$][\w$.:]*)(?:\([^`]*\))?`")
_DEFINES = r"^\s*(?:[\w@]+\s+)*(?:def|class|function|const|let|var|fn|func|type|interface|struct|enum)\s+{name}\b"

GraphQl = Callable[[str, dict[str, Any]], dict[str, Any]]


def acted_on(it: RdItem) -> bool | None:
    """True or False once it is known, None while it is not (not merged, not read yet, or no line to look at)."""
    return None if it.acted in ("", UNKNOWN) else it.acted != NONE


def anchor(it: RdItem) -> tuple[int, int] | None:
    """The lines the finding was left on, in the file as it was reviewed. `rd_items.line` is not them: GitHub moves it with later pushes. Rows
    collected before the original lines were kept have them in the diff hunk, which ends at the anchored line."""
    if it.anchor_side == "LEFT":
        return None  # on a removed line: the reviewed file does not hold it
    if it.original_line is not None:
        return min(it.original_start_line or it.original_line, it.original_line), it.original_line
    rows = it.diff_hunk.splitlines()
    m = _HUNK.match(rows[0]) if rows else None
    if m is None or len(it.diff_hunk) >= HUNK_CUT or len(rows) < 2 or rows[-1].startswith("-"):
        return None
    line = int(m.group(1)) + sum(1 for r in rows[1:] if not r.startswith(("-", "\\"))) - 1
    return line, line


def changed_ranges(before: list[str], after: list[str]) -> list[tuple[int, int]]:
    """The 1-based lines of `before` that `after` changed or removed; lines inserted after line n are (n, n + 1), touching both neighbours."""
    a, b = [x.rstrip() for x in before], [x.rstrip() for x in after]
    out: list[tuple[int, int]] = []
    for op, i1, i2, _j1, _j2 in SequenceMatcher(None, a, b, autojunk=len(a) * len(b) > 25_000_000).get_opcodes():
        if op == "insert":
            out.append((i1, i1 + 1))
        elif op != "equal":
            out.append((i1 + 1, i2))
    return out


def _touches(ranges: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(lo <= end and start <= hi for lo, hi in ranges)


def _symbol_blocks(body: str, lines: list[str]) -> list[tuple[int, int]]:
    """Where the file defines the symbols the finding names in backticks: from the definition to the end of its indented block."""
    names = {n for full in _NAMED.findall(body) if len(n := re.split(r"[.:]", full)[-1]) > 2}
    out: list[tuple[int, int]] = []
    for name in sorted(names):
        rx = re.compile(_DEFINES.format(name=re.escape(name)))
        for i, text in enumerate(lines):
            if not rx.match(text):
                continue
            indent = len(text) - len(text.lstrip())
            end = i + 1
            # A closing bracket at the definition's own indent belongs to it: the end of a signature over several lines, or of the block.
            while end < len(lines) and (
                not (row := lines[end].strip())
                or len(lines[end]) - len(lines[end].lstrip()) > indent
                or row[0] in ")]}"
            ):
                end += 1
            if end - i <= MAX_BLOCK:
                out.append((i + 1, end))
    return out


def judge(before: str, after: str | None, lines: tuple[int, int], body: str) -> str:
    """`lines`, `symbol` or `none` for a finding on `lines` of `before`; `after` is None when the merged tree has no such file."""
    if after is None:
        return LINES
    old = before.splitlines()
    ranges = changed_ranges(old, after.splitlines())
    if _touches(ranges, lines[0] - SLACK, lines[1] + SLACK):
        return LINES
    return SYMBOL if any(_touches(ranges, lo, hi) for lo, hi in _symbol_blocks(body, old)) else NONE


def read_files(graphql: GraphQl, repo: str, wanted: list[tuple[str, str]]) -> dict[tuple[str, str], str | None]:
    """The text of each (commit, path): None when the commit does not have the file. One that cannot be told (the commit is gone, the file is
    binary or too large for GitHub to send) is left out."""
    owner, _, name = repo.partition("/")
    out: dict[tuple[str, str], str | None] = {}
    for at in range(0, len(wanted), BATCH):
        part = wanted[at : at + BATCH]
        variables: dict[str, Any] = {"owner": owner, "name": name}
        params, fields = ["$owner: String!", "$name: String!"], list[str]()
        for i, (sha, path) in enumerate(part):  # paths are data: they travel as variables, never inside the query
            variables[f"c{i}"], variables[f"p{i}"] = sha, f"{sha}:{path}"
            params += [f"$c{i}: String!", f"$p{i}: String!"]
            fields.append(
                f"c{i}: object(expression: $c{i}) {{ __typename }} "
                f"f{i}: object(expression: $p{i}) {{ ... on Blob {{ text isBinary isTruncated }} }}"
            )
        query = f"query({', '.join(params)}) {{ repository(owner: $owner, name: $name) {{ {' '.join(fields)} }} }}"
        got = as_dict(graphql(query, variables).get("repository"))
        for i, key in enumerate(part):
            blob = got.get(f"f{i}")
            if not got.get(f"c{i}"):
                continue
            if blob is None:
                out[key] = None
            elif not as_dict(blob).get("isBinary") and not as_dict(blob).get("isTruncated"):
                text = as_dict(blob).get("text")
                if isinstance(text, str):
                    out[key] = text
    return out


def pending(s: Session) -> list[tuple[RdPr, list[RdItem]]]:
    """Merged pull requests with inline findings not yet looked at against their final head, newest merge first. One whose files are not stored
    yet waits: without them a renamed file reads as a deleted one."""
    q = (
        select(RdPr, RdItem)
        .join(RdItem, RdItem.pr_id == RdPr.id)
        .where(
            RdPr.merged_at.is_not(None), RdPr.files_fetched.is_(True), RdItem.kind == "inline", RdItem.cls == "finding"
        )
        .where(RdItem.acted_head != RdPr.head_sha)
        .order_by(RdPr.merged_at.desc(), RdPr.id, RdItem.id)
    )
    prs: dict[int, RdPr] = {}
    items: dict[int, list[RdItem]] = defaultdict(list)
    for pr, it in s.execute(q):
        prs[pr.id] = pr
        items[pr.id].append(it)
    return [(prs[i], items[i]) for i in prs]


def settle(s: Session, graphql: GraphQl, pr: RdPr, items: list[RdItem]) -> None:
    """Decide and store what became of each of a merged pull request's findings."""
    files = list(s.scalars(select(RdFile).where(RdFile.pr_id == pr.id)))
    renamed = {f.previous_path: f.path for f in files if f.previous_path}
    removed = {f.path for f in files if f.status == "removed"}
    look: list[tuple[RdItem, tuple[int, int]]] = []
    for it in items:
        lines = anchor(it) if it.path and it.commit_sha else None
        if it.commit_sha and it.commit_sha == pr.head_sha:
            it.acted = NONE  # nothing was pushed after the review
        elif lines is None:
            it.acted = UNKNOWN
        else:
            look.append((it, lines))
    wanted: dict[tuple[str, str], None] = {}
    for it, _ in look:
        for key in ((it.commit_sha, it.path), (pr.head_sha, it.path), (pr.head_sha, renamed.get(it.path, ""))):
            if key[1]:
                wanted[key] = None
    texts = read_files(graphql, pr.repo, list(wanted))
    for it, lines in look:
        before, now = texts.get((it.commit_sha, it.path)), (pr.head_sha, it.path)
        if texts.get(now, "") is None and it.path in renamed:
            now = (pr.head_sha, renamed[it.path])
        gone = texts.get(now, "") is None and it.path not in removed
        # A file that is gone without the pull request removing it was its own: added, then dropped or renamed along the way. No telling which.
        it.acted = UNKNOWN if before is None or now not in texts or gone else judge(before, texts[now], lines, it.body)
    for it in items:
        it.acted_head = pr.head_sha
