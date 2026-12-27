"""The diff a review reads, built by the harness from the checkout (agent-design `spec/review.md` §2): the model never
runs `git diff` itself, so the diff is the same for every run on the same SHA pair, nothing is cut silently, and the
lines a finding may anchor to are known exactly.

Rules, each with its reason:
- The base is the merge-base, not the base branch tip: after the base moves on, a two-dot diff would charge the PR with
  reverting everything that landed since. `Checkout.base_sha` is already that merge-base.
- `-U5 -M --no-color --no-ext-diff`: five lines of context (the convergence of the review tools read), rename detection
  so a moved file is a header plus small hunks, and no external diff driver the repository could name.
- Whitespace is kept (no `-w`): it is meaning in Python and YAML.
- Elisions are visible, never silent: a generated file or a file over the per-file cap keeps its header and gets one
  bracketed line saying why its hunks are missing, so the model does not read absence as "unchanged".
- A big change to a data file (`DATA_SUFFIXES`: JSON, tables, text, HTML, SVG and so on) is left out too, and keeps its anchors: the reviewer reads it with `FileDiff` or
  `ReadFile` if it matters, and can then comment on it. Neither these nor generated files count towards the size limits
  (`counted_size`): nobody is asked to read them, so they are not what makes a pull request large. A file cut only for being
  over the per-file cap or the message budget still counts.
- Anchors: `FileDiff.anchors` is every new-file line GitHub shows in the diff (added and context lines of a kept hunk).
  A finding on any other line cannot be posted as a line comment, so the completion gate refuses it.
- Two renderings, so the format can be measured rather than argued: `unified` is git's own text, `numbered` prefixes each
  line that exists in the new file with its number (PR-Agent's "new hunk" idea), which removes the counting that
  produces off-by-a-few anchors. The default is chosen by the back-test (`docs/review.md`)."""

import fnmatch
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Literal

from strata_python.gitrepo import Checkout

DiffFormat = Literal["unified", "numbered"]
DEFAULT_GENERATED: tuple[str, ...] = (
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "uv.lock",
    "poetry.lock",
    "Cargo.lock",
    "go.sum",
    "*.lock",
    "*.min.js",
    "*.min.css",
    "*.map",
    "dist/*",
    "*/dist/*",
    "*.snap",
    "*.generated.*",
    "*.g.dart",
    "*_pb2.py",
    "*.pb.go",
)
# What is mostly produced or saved rather than written by hand, among the types with large changes in the review data store
# (2026-12-27): records, tables, text dumps, saved web pages, pictures as markup, disassembly.
DATA_SUFFIXES = (
    ".json",
    ".jsonl",
    ".ndjson",
    ".geojson",
    ".ipynb",
    ".csv",
    ".tsv",
    ".dat",
    ".txt",
    ".html",
    ".htm",
    ".svg",
    ".asm",
    ".orig",
)
# Such a file whose change is past either is big: hand-written config stays well under both, and minified JSON is caught by the characters.
BIG_DATA_LINES = 300
BIG_DATA_CHARS = 20_000
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
HEADER = re.compile(r'^diff --git (?:a/(.*?)|"a/(.*?)") (?:b/(.*)|"b/(.*)")$')
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v", '"': '"', "\\": "\\"}


def _unquote(raw: str) -> str:
    """A path as git quotes it (C-style escapes, octal bytes for non-ASCII) back to the real name."""
    out = bytearray()
    i = 0
    while i < len(raw):
        c = raw[i]
        if c == "\\" and i + 1 < len(raw):
            nxt = raw[i + 1]
            if nxt in "01234567" and i + 3 < len(raw) + 0 and raw[i + 1 : i + 4].isdigit():
                out.append(int(raw[i + 1 : i + 4], 8))
                i += 4
                continue
            out += _ESCAPES.get(nxt, nxt).encode()
            i += 2
            continue
        out += c.encode()
        i += 1
    return out.decode("utf-8", errors="replace")


def _empty_ints() -> frozenset[int]:
    return frozenset()


def generated_pattern(path: str, patterns: tuple[str, ...] = DEFAULT_GENERATED) -> str | None:
    base = path.rsplit("/", 1)[-1]
    return next((p for p in patterns if fnmatch.fnmatch(path, p) or fnmatch.fnmatch(base, p)), None)


def big_data(path: str, lines: int, chars: int) -> bool:
    return path.lower().endswith(DATA_SUFFIXES) and (lines > BIG_DATA_LINES or chars > BIG_DATA_CHARS)


# Prose elision, an experiment option (`ReviewRuntime.prose`, the `md-*` replay arms): a Markdown change over a size is
# replaced by a note, in one of three forms. "" (the default) shows prose as any other file.
PROSE_SUFFIXES = (".md", ".mdx", ".rst")
PROSE_STYLES = ("counts", "ranges", "outline")
HEADING = re.compile(r"^#{1,6} +(.*)")


def parse_prose(spec: str) -> tuple[str, int] | None:
    """`style:chars` such as `ranges:5000`: leave out a prose file whose diff is over `chars` characters; "" is None."""
    if not spec:
        return None
    style, _, chars = spec.partition(":")
    if style not in PROSE_STYLES or not chars.isdigit():
        raise ValueError(f"prose is style:chars with style one of {', '.join(PROSE_STYLES)}, not {spec!r}")
    return style, int(chars)


def _ranges(lines: list[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for n in lines:
        if out and n == out[-1][1] + 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return out


def prose_note(f: "FileDiff", style: str, text: str) -> str:
    """What the reviewer is told about a prose change it is not shown. `text` is the new file, for the headings."""
    note = f"+{f.added} -{f.removed} lines of prose, left out on purpose: FileDiff or ReadFile shows it if needed"
    if style == "counts" or not f.changed:
        return note
    spans = _ranges(sorted(f.changed))
    names = [f"{a}" if a == b else f"{a}-{b}" for a, b in spans]
    if style == "ranges":
        return f"{note}. Changed lines of the new file: {', '.join(names)}"
    rows = text.split("\n")
    headings = [(i, m.group(1).strip()) for i, ln in enumerate(rows, start=1) if (m := HEADING.match(ln))]
    listed: list[str] = []
    for name, (a, _) in zip(names, spans, strict=True):
        under = next((h for i, h in reversed(headings) if i <= a), "(top of file)")
        first = rows[a - 1].strip()[:80] if a <= len(rows) else ""
        listed.append(f'\n  lines {name} under "{under}", starting: {first}')
    return f"{note}. Changed places in the new file:{''.join(listed)}"


def elide_prose(diff: "ReviewDiff", spec: str, read: Callable[[str], str]) -> None:
    """Replace each large prose change by its note. The lines stay anchors, as for data; size counting is unchanged."""
    parsed = parse_prose(spec)
    if parsed is None:
        return
    style, over = parsed
    for f in diff.files:
        if f.hunks is not None and f.path.lower().endswith(PROSE_SUFFIXES) and len(f.hunks) > over:
            f.elided = prose_note(f, style, read(f.path) if style == "outline" else "")
            f.hunks = None


def counted_size(files: Iterable[tuple[str, int, int]]) -> tuple[int, int]:
    """(changed lines, files) that count towards the size limits, from each file's path, changed lines and patch characters
    (0 when GitHub sends no patch)."""
    kept = [n for path, n, chars in files if generated_pattern(path) is None and not big_data(path, n, chars)]
    return sum(kept), len(kept)


@dataclass
class FileDiff:
    """One changed file: its header, its hunks (None when elided) and the new-file lines a comment can anchor to."""

    path: str
    old_path: str | None
    status: str  # A added, D deleted, R renamed, M modified, B binary
    added: int
    removed: int
    header: str
    hunks: str | None
    elided: str | None = None
    counted: bool = True  # towards the size limits: not generated, not big data
    anchors: frozenset[int] = field(default_factory=_empty_ints)
    changed: frozenset[int] = field(default_factory=_empty_ints)  # the added lines only

    def render(self, fmt: DiffFormat = "unified") -> str:
        if self.elided is not None:
            return f"{self.header}\n[hunks elided: {self.elided}]\n"
        body = self.hunks or ""
        return f"{self.header}\n{number_lines(body) if fmt == 'numbered' else body}"


@dataclass
class ReviewDiff:
    """The whole diff of a PR plus what the completion gate needs to check a finding's anchor."""

    base_sha: str
    head_sha: str
    files: list[FileDiff]
    fmt: DiffFormat = "unified"

    def file(self, path: str) -> FileDiff | None:
        for f in self.files:
            if f.path == path:
                return f
        return None

    def anchorable(self, path: str, line: int) -> bool:
        f = self.file(path)
        return f is not None and line in f.anchors

    def render(self) -> str:
        return "".join(f.render(self.fmt) for f in self.files)

    def changed_files_block(self) -> str:
        rows: list[str] = []
        for f in self.files:
            name = f"{f.old_path} -> {f.path}" if f.status == "R" and f.old_path else f.path
            tail = " [elided]" if f.elided is not None else ""
            rows.append(f"{f.status} {name} (+{f.added} -{f.removed}){tail}")
        return "\n".join(rows)

    def fit(self, max_chars: int) -> list[str]:
        """Elide the largest files, with a visible reason, until the hunks fit in `max_chars`. Returns the paths elided."""
        cut: list[str] = []
        while self.size_chars > max_chars:
            candidates = [f for f in self.files if f.hunks is not None]
            if not candidates:
                break
            biggest = max(candidates, key=lambda f: len(f.hunks or ""))
            biggest.elided = f"{biggest.added + biggest.removed:,} changed lines, over the size budget for one review"
            biggest.hunks, biggest.anchors, biggest.changed = None, frozenset(), frozenset()
            cut.append(biggest.path)
        return cut

    def counted_size(self) -> tuple[int, int]:
        """(changed lines, files) towards the size limits."""
        kept = [f for f in self.files if f.counted]
        return sum(f.added + f.removed for f in kept), len(kept)

    @property
    def size_chars(self) -> int:
        return sum(len(f.hunks or "") for f in self.files)


def number_lines(hunks: str) -> str:
    """Prefix every line that exists in the new file (context and added) with its number; deleted lines get blanks so
    the columns stay aligned. Hunk headers and `\\ No newline` markers are left as they are."""
    out: list[str] = []
    new = 0
    for line in hunks.split("\n"):
        m = HUNK.match(line)
        if m:
            new = int(m.group(3))
            out.append(line)
        elif line.startswith("-"):
            out.append(f"{'':>6} {line}")
        elif line.startswith(("+", " ")):
            out.append(f"{new:>6} {line}")
            new += 1
        else:
            out.append(line)
    return "\n".join(out)


def _split(diff_text: str) -> list[list[str]]:
    sections: list[list[str]] = []
    for line in diff_text.split("\n"):
        if line.startswith("diff --git "):
            sections.append([line])
        elif sections:
            sections[-1].append(line)
    return sections


def _parse_section(lines: list[str], generated: tuple[str, ...], per_file_cap: int) -> FileDiff:
    m = HEADER.match(lines[0])
    if m:
        old_path = m.group(1) if m.group(1) is not None else _unquote(m.group(2))
        path = m.group(3) if m.group(3) is not None else _unquote(m.group(4))
    else:
        old_path, path = "", lines[0]
    header: list[str] = [lines[0]]
    status = "M"
    i = 1
    while i < len(lines) and not lines[i].startswith("@@") and not lines[i].startswith("Binary files"):
        if lines[i].startswith("new file mode"):
            status = "A"
        elif lines[i].startswith("deleted file mode"):
            status = "D"
        elif lines[i].startswith("rename from"):
            status = "R"
        header.append(lines[i])
        i += 1
    head = "\n".join(header)
    if i < len(lines) and lines[i].startswith("Binary files"):
        return FileDiff(path, old_path if old_path != path else None, "B", 0, 0, head + "\n" + lines[i], None)
    body_lines = lines[i:]
    while body_lines and body_lines[-1] == "":
        body_lines.pop()
    # body_lines starts at the first hunk, so the file headers are already out and `+++x` is an added line `++x`.
    added = sum(1 for ln in body_lines if ln.startswith("+"))
    removed = sum(1 for ln in body_lines if ln.startswith("-"))
    anchors: set[int] = set()
    changed: set[int] = set()
    new = 0
    for ln in body_lines:
        h = HUNK.match(ln)
        if h:
            new = int(h.group(3))
        elif ln.startswith("+"):
            anchors.add(new)
            changed.add(new)
            new += 1
        elif ln.startswith(" "):
            anchors.add(new)
            new += 1
    reason: str | None = None
    pattern = generated_pattern(path, generated)
    data = pattern is None and big_data(path, added + removed, sum(len(ln) + 1 for ln in body_lines))
    if pattern is not None:
        reason = f"{added + removed:,} changed lines, matched generated-file pattern {pattern!r}"
    elif data:
        reason = (
            f"{added + removed:,} changed lines of data, left out on purpose: FileDiff or ReadFile shows it if needed"
        )
    elif len(body_lines) > per_file_cap:
        reason = f"{added + removed:,} changed lines, exceeds the per-file limit of {per_file_cap} lines"
    hunks = "\n".join(body_lines) + "\n"
    return FileDiff(
        path=path,
        old_path=old_path if old_path != path else None,
        status=status,
        added=added,
        removed=removed,
        header=head,
        hunks=None if reason else hunks,
        elided=reason,
        counted=pattern is None and not data,
        anchors=frozenset() if reason and not data else frozenset(anchors),
        changed=frozenset() if reason and not data else frozenset(changed),
    )


def build_diff_between(
    co: Checkout,
    base_sha: str,
    head_sha: str,
    *,
    context: int = 5,
    fmt: DiffFormat = "unified",
    generated: tuple[str, ...] = DEFAULT_GENERATED,
    per_file_cap: int = 800,
) -> ReviewDiff:
    """The diff between two commits in `co`, built with the same flags, elision and anchor rules as `build_diff`."""
    text = co.git("diff", f"-U{context}", "-M", "--no-color", "--no-ext-diff", base_sha, head_sha, max_bytes=30_000_000)
    files = [_parse_section(section, generated, per_file_cap) for section in _split(text)]
    return ReviewDiff(base_sha=base_sha, head_sha=head_sha, files=files, fmt=fmt)


def build_diff(
    co: Checkout,
    *,
    context: int = 5,
    fmt: DiffFormat = "unified",
    generated: tuple[str, ...] = DEFAULT_GENERATED,
    per_file_cap: int = 800,
) -> ReviewDiff:
    """The review diff of `co`: merge-base to head, built by the procedure above."""
    return build_diff_between(
        co,
        co.base_sha,
        co.head_sha,
        context=context,
        fmt=fmt,
        generated=generated,
        per_file_cap=per_file_cap,
    )


def ensure_commit_and_is_ancestor(co: Checkout, older_sha: str, newer_sha: str) -> bool:
    """Fetch `older_sha` if missing from the blobless checkout and check whether it is an ancestor of `newer_sha`.

    Returns False on a force-push/rebase (or if `older_sha` can no longer be fetched) so the caller never
    fabricates an interdiff across a history rewrite (agent-design `spec/review.md` §7a)."""
    if not older_sha or not newer_sha:
        return False
    if co.git("cat-file", "-t", older_sha, check=False).strip() != "commit":
        co.git("fetch", "--filter=blob:none", "origin", older_sha, check=False)
    if co.git("cat-file", "-t", older_sha, check=False).strip() != "commit":
        return False
    return co.git("merge-base", older_sha, newer_sha, check=False).strip() == older_sha


def hunks_overlapping(
    diff: ReviewDiff, path: str, line: int | None, *, margin: int = 3, max_chars: int = 4000
) -> str | None:
    """Rendered interdiff hunks for `path` when `diff` touches `line ± margin` (or any line if `line` is None), else None."""
    f = diff.file(path)
    if f is None:
        return None
    if f.elided is not None:
        return f"[{f.elided}]"
    if line is not None:
        window = range(max(1, line - margin), line + margin + 1)
        if not any(n in f.anchors for n in window):
            return None
    rendered = f.render(diff.fmt).strip()
    return rendered if len(rendered) <= max_chars else rendered[:max_chars] + f"\n[+{len(rendered) - max_chars} chars]"
