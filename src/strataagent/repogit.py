"""Git-aware reading for the repository tools: other revisions of a file (`at`), the history of a file or a change (`History`), and the search
options that need a revision or a glob (`Grep`).

Why (sandbox trials, 2026-12-15 and 16): 14% of the 1,711 `run_python` cells a reviewer wrote reached for git: the base version of a file
("OLD go.mod"), the commits that touched it, who last changed a line, the pack files of `.git`, `.gitignore`. The sandbox cannot run git
and should not; these are tools instead. A checkout is a blobless partial clone (every commit and tree, blobs on demand), so a log or a tree
listing is cheap and a blame or a pickaxe search may fetch blobs: each call has a timeout and says so when it runs out.

Every function here reads and never writes; `Checkout.git` is the only way in and it refuses what is not a read."""

import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any, cast

from strata_python.gitrepo import Checkout, CheckoutError

from strataagent.tools import ToolContext, ToolResult, ToolSpec

GIT_TIMEOUT_S = 30
MAX_HISTORY_CHARS = 12_000
MAX_BLAME_LINES = 150
MAX_LOG = 100
_HEAD_WORDS = {"", "head", "after", "new", "pr", "current", "now", "this", "latest"}
_BASE_WORDS = {
    "base",
    "before",
    "old",
    "original",
    "merge-base",
    "mergebase",
    "merge_base",
    "previous",
    "prev",
    "parent",
    "pre-pr",
}
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@~^+-]{0,200}$")


def _err(text: str) -> ToolResult:
    return ToolResult(text=f"Error: {text}", is_error=True)


def is_head(at: Any) -> bool:
    """True when `at` is empty or names the commit under review."""
    return not isinstance(at, str) or at.strip().lower() in _HEAD_WORDS


def resolve_ref(co: Checkout, at: Any) -> tuple[str, str] | str:
    """(commit sha, label) for `at`: the head under review (default), the PR's base (`base`, `before`, `old`: the merge-base the diff starts
    from), or any commit, tag, branch or `HEAD~3` in the checkout. A sentence saying why not when it cannot be resolved."""
    word = at.strip() if isinstance(at, str) else ""
    low = word.lower()
    if low in _HEAD_WORDS:
        return co.head_sha, co.head_sha[:8]
    if low in _BASE_WORDS:
        return co.base_sha, f"{co.base_sha[:8]} (base of the PR)"
    if not _REF.match(word):
        return f"`at` {word!r} is not a revision: use `head`, `base`, a commit sha, a tag or a branch."
    try:
        out = co.git(
            "rev-parse", "--verify", "--quiet", f"{word}^{{commit}}", check=False, timeout=GIT_TIMEOUT_S
        ).strip()
    except CheckoutError as e:
        return str(e)
    if not re.fullmatch(r"[0-9a-f]{40,64}", out):
        return (
            f"`at` {word!r} is not a commit, tag or branch of this checkout (only the PR's own history and its base are fetched). "
            f'The PR\'s head is {co.head_sha[:12]} (`head`) and its base {co.base_sha[:12]} (`base`); History with `scope: "pr"` '
            "lists its commits."
        )
    return out, f"{out[:8]} ({word})"


def tree_entry(co: Checkout, sha: str, rel: str) -> tuple[str, int] | None:
    """('blob'|'tree', size) of `rel` at commit `sha`, None when it is not there."""
    try:
        out = co.git("ls-tree", "-l", "-z", sha, "--", rel, check=False, timeout=GIT_TIMEOUT_S)
    except CheckoutError:
        return None
    for line in out.split("\0"):
        meta, _, name = line.partition("\t")
        parts = meta.split()
        if len(parts) >= 4 and name == rel:
            return parts[1], int(parts[3]) if parts[3].isdigit() else 0
    return None


def binary_blob(co: Checkout, sha: str, rel: str) -> bytes:
    """The exact bytes of the file `rel` at commit `sha`, for a picture: `Checkout.git` decodes its output as text, so the file goes
    through `git archive` into a zip on disk instead."""
    with tempfile.TemporaryDirectory(prefix="strata-blob-") as tmp:
        out = Path(tmp) / "one.zip"
        co.git("archive", "--format=zip", f"--output={out}", sha, "--", f":(literal){rel}", timeout=GIT_TIMEOUT_S)
        with zipfile.ZipFile(out) as z:
            return z.read(rel)


def renamed_to(co: Checkout, sha: str, rel: str) -> str:
    """What `rel`, a file at commit `sha`, is called at the head: `rel` itself unless git sees that it was renamed since."""
    if not sha or tree_entry(co, co.head_sha, rel) is not None:
        return rel
    try:
        out = co.git(
            "diff", "--name-status", "-z", "-M", "--diff-filter=R", sha, co.head_sha, check=False, timeout=GIT_TIMEOUT_S
        )
    except CheckoutError:
        return rel
    fields = out.split("\0")
    return next((new for old, new in zip(fields[1::3], fields[2::3], strict=False) if old == rel), rel)


def renamed_from(co: Checkout, sha: str, rel: str) -> str | None:
    """What the head's file `rel` was called at commit `sha`, when git sees a rename between them."""
    try:
        out = co.git(
            "diff", "--name-status", "-z", "-M", "--diff-filter=R", sha, co.head_sha, check=False, timeout=GIT_TIMEOUT_S
        )
    except CheckoutError:
        return None
    fields = out.split("\0")
    return next((old for old, new in zip(fields[1::3], fields[2::3], strict=False) if new == rel), None)


def show_blob(co: Checkout, sha: str, rel: str, max_bytes: int) -> bytes:
    """The bytes of `rel` at commit `sha` (cut at `max_bytes`)."""
    out = co.git("show", f"{sha}:{rel}", check=False, timeout=GIT_TIMEOUT_S, max_bytes=max_bytes)
    return out.encode("utf-8", errors="surrogateescape")


# --- Grep options ---------------------------------------------------------------------------------------------------------------------


MAX_BRACE_EXPANSIONS = 64
_BRACES = re.compile(r"\{([^{}]*,[^{}]*)\}")


def expand_braces(pattern: str) -> list[str]:
    """`{a,b}` as a shell reads it (`src/**/*.{ts,tsx}`, `{uv.lock,app.py}`, nested too). Braces with no comma (`{{name}}`) are part of the
    name, and a pattern with too many alternatives is left as written."""
    done: list[str] = []
    todo = [pattern]
    while todo:
        p = todo.pop(0)
        m = _BRACES.search(p)
        if m is None:
            done.append(p)
            continue
        todo += [p[: m.start()] + alt + p[m.end() :] for alt in m.group(1).split(",")]
        if len(todo) + len(done) > MAX_BRACE_EXPANSIONS:
            return [pattern]
    return list(dict.fromkeys(done))


def glob_pathspecs(globs: Any) -> list[str] | str:
    """git pathspecs for ripgrep-style globs: `*.py` matches at any depth, `src/**/*.ts` as written, `!tests/**` excludes. A sentence when a
    glob is refused."""
    items: list[str] = []
    if isinstance(globs, str):
        items = [globs]
    elif isinstance(globs, list):
        items = [g for g in cast(list[Any], globs) if isinstance(g, str)]
    out: list[str] = []
    for raw, expanded in [(i, e) for i in items for e in expand_braces(i)]:
        g = expanded.strip()
        neg = g.startswith("!")
        g = g.lstrip("!").strip().lstrip("/")
        if not g:
            continue
        if ".." in g.split("/") or g.startswith(":"):
            return f"glob {raw!r}: no '..' and no pathspec magic."
        if "/" not in g:
            g = "**/" + g
        elif g.endswith("/"):
            g += "**"
        out.append((":(exclude,glob)" if neg else ":(glob)") + g)
    return out


_PCRE_ONLY = re.compile(r"\\[dDsSwWhHt]|\(\?|\\[pPxuQE]|[*+?}]\+|\\[1-9]|\*\?|\+\?|\{\d+(?:,\d*)?\}\?")


def needs_pcre(pattern: str) -> bool:
    """True when the pattern uses what only Perl-style regular expressions have (`\\d`, `(?i)`, lookaround, lazy quantifiers)."""
    return bool(_PCRE_ONLY.search(pattern))


def to_posix(pattern: str) -> tuple[str, bool]:
    """(extended-syntax pattern, ignore case) for a Perl-style pattern, when git was built without PCRE: `\\d` `\\s` `\\w` become classes
    and a leading `(?i)` sets the flag. Whatever else needs PCRE stays and fails with git's own message."""
    ignore = False
    if pattern.startswith("(?i)"):
        pattern, ignore = pattern[4:], True
    for a, b in (
        (r"\t", "\t"),
        (r"\d", "[0-9]"),
        (r"\D", "[^0-9]"),
        (r"\s", "[[:space:]]"),
        (r"\S", "[^[:space:]]"),
        (r"\w", "[[:alnum:]_]"),
        (r"\W", "[^[:alnum:]_]"),
    ):
        pattern = pattern.replace(a, b)
    return pattern, ignore


# --- History --------------------------------------------------------------------------------------------------------------------------


def _clean(text: Any) -> str:
    return text.strip() if isinstance(text, str) else ""


_LINES_RE = re.compile(r"\s*L?(\d+)\s*(?:(?:-|:|,|\.\.|\u2013|to)\s*L?(\d+)?)?\s*", re.IGNORECASE)
_BRACKETS_RE = re.compile(r"^\s*(?:lines?\s*[:=]?\s*)?[\[(]?|[\])]\s*$", re.IGNORECASE)


def parse_window(raw: Any) -> tuple[int, int | None] | None:
    """(first, last or None) of a `lines` argument in any spelling a model uses: `120-160`, `120:160`, `L120-L160`, `120-`, `120`, also
    `[120, 160]`, `(120-160)`, `lines 120-160`, the integer 120 or the list [120, 160]; None when it is none of them. One parser for every
    tool that takes `lines` (ReadFile, blame), so a spelling that works in one works in the other."""
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw, None
    if isinstance(raw, list):
        items = cast(list[Any], raw)
        if 1 <= len(items) <= 2 and all(isinstance(i, int) and not isinstance(i, bool) for i in items):
            return cast(int, items[0]), cast(int, items[1]) if len(items) == 2 else None
        return None
    if isinstance(raw, str):
        m = _LINES_RE.fullmatch(_BRACKETS_RE.sub("", raw))
        if m:
            return int(m.group(1)), int(m.group(2)) if m.group(2) else None
    return None


def _line_range(args: dict[str, Any]) -> tuple[int, int] | None:
    """(first, last) line from `lines` (see `parse_window`) or start_line/end_line."""
    window = parse_window(args.get("lines"))
    if window is not None:
        return window[0], window[1] if window[1] is not None else window[0]
    s, e = args.get("start_line"), args.get("end_line")
    if isinstance(s, int) and not isinstance(s, bool):
        return s, e if isinstance(e, int) and not isinstance(e, bool) else s
    return None


def _timed_out(e: CheckoutError) -> ToolResult:
    text = str(e)
    if "timed out" in text.lower() or "timeout" in text.lower():
        return _err(
            f"git took longer than {GIT_TIMEOUT_S} s (the checkout fetches file contents on demand): narrow `path`, `limit` or `lines`."
        )
    return _err(text)


def make_history(ws: Any) -> ToolSpec:
    """`History`: the commits behind the code (log, one commit, blame, search by message or by the text a commit added or removed)."""
    co: Checkout = ws.co

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        if _clean(args.get("repo")):  # ignoring it answered about this repository as if it were the other one
            return _err("History reads only the repository under review: it takes no `repo`.")
        path = _clean(args.get("path") or args.get("file"))
        sha_arg = _clean(args.get("sha") or args.get("commit"))
        at = args.get("at") or args.get("ref")
        scope = _clean(args.get("scope")).lower()
        limit = args.get("limit")
        n = max(1, min(limit if isinstance(limit, int) and not isinstance(limit, bool) else 15, MAX_LOG))
        rng = _line_range(args)
        rel = ""
        if path and path not in (".", "/"):
            rel = path.replace("\\", "/").strip("/")
            if ".." in rel.split("/") or rel.startswith(":") or rel.split("/")[0] == ".git":
                return _err("path: give a path inside the repository, like src/app.py.")
        # One commit: its message, the files it changed, and the change (for `path` only when given).
        if sha_arg:
            got = resolve_ref(co, sha_arg)
            if isinstance(got, str):
                return _err(got)
            try:
                out = co.git(
                    "show", "--stat=120", "--patch", "-M", "--format=commit %H%nAuthor: %an%nDate:   %ad%n%n%B", "--date=short",
                    got[0], *(["--", rel] if rel else []), check=False, timeout=GIT_TIMEOUT_S,
                )  # fmt: skip
            except CheckoutError as e:
                return _timed_out(e)
            if rel and "\ndiff --git " not in out:  # the commit's message alone says nothing about where it did go
                files = co.git("show", "--stat=120", "--format=", got[0], check=False, timeout=GIT_TIMEOUT_S).strip()
                out = f"{out.rstrip()}\n\nNo change to {rel} in {got[1]}. This commit changes:\n{files or '(no files)'}".lstrip()
            return _cut(out or f"No change to {rel} in {got[1]}.")
        ref = resolve_ref(co, at)
        if isinstance(ref, str):
            return _err(ref)
        sha, label = ref
        # Blame: who last changed each line of a range, and in which commit.
        if rng and rel:
            first, last = max(1, min(rng)), max(rng)
            last = min(last, first + MAX_BLAME_LINES - 1)
            try:
                out = co.git(
                    "blame", "-w", "--date=short", "-L", f"{first},{last}", sha, "--", rel, check=False, timeout=GIT_TIMEOUT_S
                )  # fmt: skip
            except CheckoutError as e:
                return _timed_out(e)
            if not out.strip():
                return _err(f"{rel} has no lines {first}-{last} at {label}, or is not a file there.")
            return _cut(f"blame {rel} @ {label}, lines {first}-{last}\n{out}")
        # The log: the commits of the PR itself, the history before it, or everything reachable from the revision.
        flags = ["--no-color", "--date=short", f"-n{n}", "--format=%h %ad %an: %s"]
        search, code = _clean(args.get("search") or args.get("message")), _clean(args.get("code") or args.get("text"))
        if search:
            flags += [f"--grep={search}", "-i", "--fixed-strings"]
        if code:
            flags += [f"-G{code}" if args.get("regex") else f"-S{code}"]
        for key, flag in (("since", "--since"), ("until", "--until"), ("author", "--author")):
            val = _clean(args.get(key))
            if val:
                flags.append(f"{flag}={val}")
        entry = tree_entry(co, sha, rel) if rel else None
        if entry is not None and entry[0] == "blob" and not scope:
            flags.append("--follow")  # a file: follow it through renames
        if scope in ("pr", "this pr", "mine", "change", "changes"):
            rev = f"{co.base_sha}..{co.head_sha}" if is_head(at) else f"{co.base_sha}..{sha}"
            head_note = "commits of this PR"
        elif scope in ("before", "base", "earlier", "history"):
            rev, head_note = co.base_sha, "history before this PR"
        else:
            rev, head_note = sha, f"history from {label}"
        pr_log = head_note == "commits of this PR"
        if args.get("patch") and rel:  # `git log -p -- path`: what each commit did to it
            flags = [f if not f.startswith("--format=") else "--format=commit %h %ad %an: %s%n%b" for f in flags]
            flags.append("--patch")
        elif args.get("details") or args.get("patch"):
            flags = [f if not f.startswith("--format=") else "--format=%h %ad %an: %s%n%b" for f in flags] + [
                "--stat=120"
            ]
        if pr_log and not (
            args.get("details") or args.get("patch")
        ):  # few commits, and what each did is the question: their messages and files, not just subjects
            flags = [f if not f.startswith("--format=") else "--format=%h %ad %an: %s%n%b" for f in flags] + [
                "--stat=120"
            ]
        try:
            out = co.git("log", *flags, rev, *(["--", rel] if rel else []), check=True, timeout=GIT_TIMEOUT_S)
        except CheckoutError as e:
            return _timed_out(e)
        rows = [r for r in out.split("\n") if r]
        what = f"{head_note}{' of ' + rel if rel else ''}"
        if search:
            what += f", message matching {search!r}"
        if code:
            what += f", {'changing lines matching' if args.get('regex') else 'adding or removing'} {code!r}"
        if not rows:
            return ToolResult(text=f"No commits: {what}.")
        more = (
            f"\n[showing the newest {n}: raise `limit` or narrow `path`, `since`, `search`]" if len(rows) >= n else ""
        )
        if (args.get("details") or args.get("patch")) and not pr_log:  # rows are not commits here: count them
            counted = co.git("rev-list", "--count", rev, *(["--", rel] if rel else []), check=False).strip()
            more = f"\n[showing the newest {n} of {counted}]" if counted.isdigit() and int(counted) > n else ""
            return _cut(f"{what}:\n{out.strip()}{more}")
        if pr_log:
            counted = co.git("rev-list", "--count", rev, *(["--", rel] if rel else []), check=False).strip()
            total = int(counted) if counted.isdigit() else 0
            left = f"\n[showing the newest {n} of {total}: raise `limit` or narrow `path`]" if total > n else ""
            return _cut(f"{what} ({total}):\n" + "\n".join(rows) + left)
        return ToolResult(text=f"{what} ({len(rows)}):\n" + "\n".join(rows) + more, truncated=bool(more))

    return ToolSpec(
        name="History",
        also_takes=frozenset(
            {"repo", "path", "file", "sha", "commit", "at", "ref", "scope", "limit", "search", "message", "code"}
            | {"text", "regex", "patch", "details", "lines", "start_line", "end_line"}
        ),
        description=(
            "Git history of the repository. With no arguments: the newest commits. `path` (file or folder): the commits that touched it, "
            "following renames. `path` with `lines` (e.g. `120-160`): who last changed each of those lines and in which commit (blame). "
            "`sha`: one commit's message, files and change (only `path` when given). `search`: commits whose message contains it; `code`: "
            'commits that added or removed that text (`regex: true` for a pattern). `scope: "pr"` lists only this PR\'s own commits, '
            '`"before"` the history before the PR; `at` starts from another revision. `since`, `until`, `author` narrow by date or person. '
            "Use it to see why code looks as it does, what a line used to be, or whether a change was tried and reverted before."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File or folder; history is limited to it."},
                "lines": {
                    "type": "string",
                    "description": "With a file `path`: lines to blame, e.g. `120-160` or `42`.",
                },
                "sha": {"type": "string", "description": "Show this commit (sha, tag or branch) instead of listing."},
                "search": {
                    "type": "string",
                    "description": "Only commits whose message contains this (case-insensitive).",
                },
                "code": {"type": "string", "description": "Only commits that added or removed this text (pickaxe)."},
                "regex": {
                    "type": "boolean",
                    "description": "Treat `code` as a regular expression matched on changed lines.",
                },
                "scope": {
                    "type": "string",
                    "description": "`pr` (this PR's commits only), `before` (history before the PR) or empty (everything).",
                },
                "at": {
                    "type": "string",
                    "description": "Revision to start from: `head` (default), `base`, a sha, tag or branch.",
                },
                "since": {
                    "type": "string",
                    "description": "Only commits after this date, e.g. `2025-01-01` or `3 months ago`.",
                },
                "until": {"type": "string"},
                "author": {"type": "string"},
                "limit": {"type": "integer", "description": f"Commits to list, 1 to {MAX_LOG} (default 15)."},
                "details": {"type": "boolean", "description": "Each commit's full message and the files it changed."},
                "patch": {"type": "boolean", "description": "With `path`: each commit's change to it (`git log -p`)."},
            },
            "required": [],
        },
        handler=handle,
        read_only=True,
    )


def _cut(text: str) -> ToolResult:
    if len(text) <= MAX_HISTORY_CHARS:
        return ToolResult(text=text)
    return ToolResult(
        text=text[:MAX_HISTORY_CHARS]
        + f"\n[cut at {MAX_HISTORY_CHARS} characters: pass `path` to see one file's part]",
        truncated=True,
    )
