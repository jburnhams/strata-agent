"""Repository tools any agent can use over a git checkout at one commit: read files (one or several at once), list a folder, search with
`git grep` (context lines, or the whole enclosing function), find a definition, outline a file. Read-only and confined to the tree.

Inputs are lenient where the intent is clear (a list where one name is expected, a folder given to ReadFile, a missing folder answered
with the nearest one that exists) and strict otherwise, with an error that says what to try (a missing file names the closest paths).
The review agent binds them to a pull request's head (`review/tools.py`); the tools themselves know nothing about reviews."""

import ast
import difflib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, cast

from strata_python.gitrepo import Checkout, CheckoutError

from strataagent.tools import ToolContext, ToolResult, ToolSpec

MAX_FILE_BYTES = 2_000_000
DEFAULT_WINDOW = 400
MAX_LINE_CHARS = 400
MAX_RESULT_CHARS = 14_000


@dataclass
class RepoView:
    """What the repository tools read: a git checkout at one commit (`co`), and whether results carry line numbers. A review binds it
    to a pull request's head (`ReviewWorkspace` adds the diff and the checks); another agent can bind it to any checkout. Reads are
    confined to the tree and never write."""

    co: Checkout
    numbered: bool = field(default=True, kw_only=True)


def int_arg(args: dict[str, Any], key: str, default: int) -> int:
    """An integer argument, `default` when it is missing or not a number (the group already coerces numeric strings)."""
    value = args.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def err(text: str) -> ToolResult:
    return ToolResult(text=f"Error: {text}", is_error=True)


def safe_path(root: Path, raw: str) -> tuple[Path, str] | str:
    """The file under `root` that `raw` names and its clean relative path, or a sentence saying why it is refused.
    Refuses absolute paths, `..`, anything under `.git`, and a symlink that leads outside the checkout."""
    text = raw.strip().replace("\\", "/")
    if not text or text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        return "give a path relative to the repository root, like src/app.py."
    rel = PurePosixPath(text)
    if ".." in rel.parts:
        return "paths may not contain '..'."
    if rel.parts and rel.parts[0] == ".git":
        return "the .git folder is not part of the code under review."
    full = (root / rel).resolve()
    base = root.resolve()
    if not full.is_relative_to(base):
        return "that path leads outside the repository."
    if full.relative_to(base).parts[:1] == (".git",):
        return "the .git folder is not part of the code under review."  # a committed symlink can point at it
    return full, str(rel)


def clip(line: str) -> str:
    return line if len(line) <= MAX_LINE_CHARS else line[:MAX_LINE_CHARS] + f" [+{len(line) - MAX_LINE_CHARS} chars]"


MAX_MULTI_CHARS = 20_000  # under the 24,000-character limit above which a result is stored and replaced by a preview


def _suggest_paths(ws: RepoView, rel: str) -> list[str]:
    """Tracked files that look like the path the model asked for: the same file name elsewhere, or a close spelling."""
    try:
        listed = [r for r in ws.co.git("ls-files", check=False, timeout=30).split("\n") if r]
    except CheckoutError:
        return []
    base = PurePosixPath(rel).name
    same = [f for f in listed if PurePosixPath(f).name == base]
    close = difflib.get_close_matches(rel, listed, n=3, cutoff=0.6)
    out: list[str] = []
    for f in [*same[:3], *close]:
        if f not in out:
            out.append(f)
    return out[:4]


MAX_MULTI_ITEMS = 12


def _many(args: dict[str, Any], key: str, one: Callable[[dict[str, Any]], ToolResult]) -> ToolResult | None:
    """A call that names several things at once (`paths: [..]`, `names: [..]`): each answered as if asked alone, in order, under one
    size budget, from its first line (a window given beside the list is not applied to every file). Items past the limit, or past the
    budget, are named so the caller asks for them again. An error only when every item failed. None when the call names one thing."""
    raw = args.get(key)
    if not isinstance(raw, list) or not raw:
        return None
    singular = {"paths": "path", "names": "name"}[key]
    items = [i for i in cast(list[Any], raw) if isinstance(i, str)]
    parts: list[str] = []
    used, failed = 0, 0
    skipped: list[str] = []
    for n, item in enumerate(items):
        if n >= MAX_MULTI_ITEMS or used >= MAX_MULTI_CHARS:
            skipped.append(item)
            continue
        res = one({**args, singular: item, key: None, "start_line": None, "end_line": None})
        failed += int(res.is_error)
        text = res.text
        if used + len(text) > MAX_MULTI_CHARS:
            text = (
                text[: max(0, MAX_MULTI_CHARS - used)]
                + "\n[cut: the call's size budget is used; ask for the rest on its own]"
            )
        used += len(text)
        parts.append(f"=== {item}\n{text}")
    if skipped:
        parts.append(f"[not read in this call ({len(skipped)}): {', '.join(skipped)}; ask for them in another call]")
    if not parts:
        return None
    return ToolResult(
        text="\n\n".join(parts),
        is_error=failed == len(items) - len(skipped) and failed > 0,
        truncated=bool(skipped) or used >= MAX_MULTI_CHARS,
    )


def make_read_file(ws: RepoView) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        many = _many(args, "paths", lambda a: handle(_ctx, a))
        if many is not None:
            return many
        got = safe_path(ws.co.path, str(args.get("path") or ""))
        if isinstance(got, str):
            return err(got)
        full, rel = got
        if full.is_dir():  # the intent is clear: show what is there
            return ListFilesImpl(ws, rel, note=f"{rel} is a folder, not a file; its entries:\n")
        if not full.is_file():
            hint = _suggest_paths(ws, rel)
            return err(
                f"{rel} is not a file at {ws.co.head_sha[:8]}."
                + (f" Did you mean: {', '.join(hint)}?" if hint else " Use ListFiles or Grep to find it.")
            )
        if full.stat().st_size > MAX_FILE_BYTES:
            return err(
                f"{rel} is {full.stat().st_size:,} bytes, over the {MAX_FILE_BYTES:,}-byte read limit; use Grep."
            )
        data = full.read_bytes()
        if b"\0" in data[:8000]:
            return err(f"{rel} is a binary file.")
        lines = data.decode("utf-8", errors="replace").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        start = max(1, int_arg(args, "start_line", 1))
        end = min(len(lines), int_arg(args, "end_line", start + DEFAULT_WINDOW - 1))
        if start > len(lines) and lines:
            return err(f"{rel} has {len(lines)} lines; start_line {start} is past the end.")
        shown = lines[start - 1 : end]
        body = "\n".join(f"{n:>6}  {clip(t)}" if ws.numbered else clip(t) for n, t in enumerate(shown, start=start))
        more = f"\n[{len(lines) - end} more lines: pass start_line={end + 1}]" if end < len(lines) else ""
        head = f"{rel} @ {ws.co.head_sha[:8]}, lines {start}-{start + len(shown) - 1} of {len(lines)}"
        text = f"{head}\n{body}{more}"
        return ToolResult(text=text, truncated=bool(more))

    return ToolSpec(
        name="ReadFile",
        description=(
            "Read a text file of the repository exactly as it is at the head commit under review, with line numbers. "
            f"Shows up to {DEFAULT_WINDOW} lines from `start_line`; pass `end_line` for a different window."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path from the repository root."},
                "paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Several files in one call (instead of `path`): each is read from its first line, in order.",
                },
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            },
            "required": [],
        },
        handler=handle,
        read_only=True,
    )


DEFINITION_LINES = 40
DEFINITION_MAX = 4
_DEF_WORDS = r"(def|async def|class|function|func|fn|type|interface|struct|enum|trait|impl|const|let|var|export|public|private|protected|static)"


OUTLINE_MAX = 250
_KW = r"(?:export|default|pub(?:\([a-z]+\))?|public|private|protected|internal|static|async|abstract|final|override|open|data|sealed|unsafe|extern|const)"
_DEF_LINE = re.compile(
    rf"^(?P<indent>[ \t]{{0,8}})(?:{_KW}\s+)*(?P<kw>def|fn|func|function|class|interface|struct|enum|trait|impl|type|module|namespace|object|record|protocol|extension)\b[^\n]*"
)
_METHOD = re.compile(
    r"^(?P<indent>[ \t]{2,8})(?:(?:public|private|protected|static|async|override|final|get|set)\s+)*[A-Za-z_$][\w$]*\s*(?:<[^>\n]*>)?\([^)\n]*\)[^;\n=]*\{\s*$"
)
_NOT_METHOD = ("if", "for", "while", "switch", "catch", "return", "else", "try", "with", "function", "constructor ")


def _py_outline(text: str) -> list[tuple[int, int, int, str]] | None:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    lines = text.split("\n")
    out: list[tuple[int, int, int, str]] = []

    def walk(body: list[ast.stmt], depth: int) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                out.append((node.lineno, node.end_lineno or node.lineno, depth, lines[node.lineno - 1].strip()))
                if depth < 3:
                    walk(node.body, depth + 1)
            elif isinstance(
                node, ast.If | ast.Try | ast.With | ast.For | ast.While
            ):  # a definition under a condition is still one
                for block in (node.body, getattr(node, "orelse", []), *(h.body for h in getattr(node, "handlers", []))):
                    walk(block, depth)

    walk(tree.body, 0)
    return out


def _generic_outline(text: str) -> list[tuple[int, int, int, str]]:
    lines = text.split("\n")
    heads: list[tuple[int, int, str]] = []
    for i, raw in enumerate(lines, start=1):
        m = _DEF_LINE.match(raw)
        if m is None:
            m2 = _METHOD.match(raw)
            if m2 is None or raw.strip().startswith(_NOT_METHOD):
                continue
            m = m2
        indent = len(m.group("indent").expandtabs(2))
        heads.append((i, indent, raw.strip()))
    out: list[tuple[int, int, int, str]] = []
    for n, (line, indent, sig) in enumerate(heads):
        end = len(lines)
        for line2, indent2, _ in heads[n + 1 :]:
            if indent2 <= indent:
                end = line2 - 1
                break
        out.append((line, end, min(indent // 2, 3), sig))
    return out


def make_outline(ws: RepoView) -> ToolSpec:
    """The shape of a file: every function, class, type and method with its signature line and the lines it spans, so a reader asks for the
    ranges it needs instead of the whole file (ReadFile of a whole file was most of what the reviews' tool results held)."""

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        many = _many(args, "paths", lambda a: handle(_ctx, a))
        if many is not None:
            return many
        got = safe_path(ws.co.path, str(args.get("path") or ""))
        if isinstance(got, str):
            return err(got)
        full, rel = got
        if not full.is_file() or full.stat().st_size > MAX_FILE_BYTES:
            hint = _suggest_paths(ws, rel) if not full.is_file() else []
            return err(
                f"{rel} is not a readable text file at {ws.co.head_sha[:8]}."
                + (f" Did you mean: {', '.join(hint)}?" if hint else "")
            )
        data = full.read_bytes()
        if b"\0" in data[:8000]:
            return err(f"{rel} is a binary file.")
        text = data.decode("utf-8", errors="replace")
        entries = (_py_outline(text) if rel.endswith(".py") else None) or _generic_outline(text)
        total = text.count("\n") + 1
        if not entries:
            return ToolResult(text=f"{rel}: {total} lines, no definitions found; use ReadFile.")
        rows = [f"{a:>6}-{b:<6} {'  ' * d}{clip(sig)[:200]}" for a, b, d, sig in entries[:OUTLINE_MAX]]
        more = f"\n[{len(entries) - OUTLINE_MAX} more]" if len(entries) > OUTLINE_MAX else ""
        return ToolResult(
            text=f"{rel} @ {ws.co.head_sha[:8]}, {total} lines; start-end then signature\n" + "\n".join(rows) + more
        )

    return ToolSpec(
        name="Outline",
        description=(
            "The shape of one file at the head commit: each function, class, type and method with its signature and the lines it spans "
            "(`start-end`; nested to three levels, definitions under if/try included). Use it before ReadFile on a file you only need the interface of, then read just the ranges that matter."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path from the repository root."},
                "paths": {"type": "array", "items": {"type": "string"}, "description": "Several files in one call."},
            },
            "required": [],
        },
        handler=handle,
        read_only=True,
    )


def make_definition(ws: RepoView) -> ToolSpec:
    """Where a name is defined, and the lines that follow: a Grep for `def name` plus a ReadFile in one call. The back-test log showed
    most Grep calls were `func X|type X` lookups followed by a read of the file that held it."""

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        many = _many(args, "names", lambda a: handle(_ctx, a))
        if many is not None:
            return many
        name = str(args.get("name") or "").strip()
        if not name or not all(c.isalnum() or c in "_$." for c in name):
            return err("name is required: a function, class, type or variable name (letters, digits, _ and $).")
        name = name.split(".")[-1]
        pattern = (
            rf"(^|[^A-Za-z0-9_$]){_DEF_WORDS}[^\n]*[^A-Za-z0-9_$.]{name}([^A-Za-z0-9_$]|$)|^\s*{name}\s*(:=|=|\(|:)"
        )
        try:
            out = ws.co.git("grep", "-n", "-I", "--no-color", "-E", "-e", pattern, check=False, timeout=30)
        except CheckoutError as e:
            return err(str(e))
        hits: list[tuple[str, int]] = []
        for row in out.split("\n"):
            parts = row.split(":", 2)
            if len(parts) == 3 and parts[1].isdigit():
                hits.append((parts[0], int(parts[1])))
        if not hits:
            return ToolResult(text=f"No definition of {name!r} found at {ws.co.head_sha[:8]}: try Grep.")
        # Tests last: the definition a reviewer wants is the code under test, not a test helper of the same name.
        hits.sort(key=lambda h: ("test" in h[0].lower(), h[0], h[1]))
        shown: list[str] = []
        for path, line in hits[:DEFINITION_MAX]:
            got = safe_path(ws.co.path, path)
            if isinstance(got, str):
                continue
            full, rel = got
            try:
                lines = full.read_text(encoding="utf-8", errors="replace").split("\n")
            except OSError:
                continue
            chunk = lines[line - 1 : line - 1 + DEFINITION_LINES]
            body = "\n".join(f"{n:>6}  {clip(t)}" for n, t in enumerate(chunk, start=line))
            shown.append(f"{rel}:{line}\n{body}")
        more = (
            f"\n[{len(hits) - DEFINITION_MAX} more matches: pass a Grep with `paths`]"
            if len(hits) > DEFINITION_MAX
            else ""
        )
        text = "\n\n".join(shown) + more
        return ToolResult(text=text[:MAX_RESULT_CHARS], truncated=bool(more))

    return ToolSpec(
        name="Definition",
        description=(
            "Find where a function, class, type or variable is defined at the head commit and read its first lines in the same call "
            f"(up to {DEFINITION_MAX} places, {DEFINITION_LINES} lines each, line-numbered; test files last). Use it instead of a Grep for "
            "`def name` followed by ReadFile. Not a parser: when it finds nothing, use Grep."
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "The identifier, e.g. `parse_findings` or `Checkout`."},
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Several identifiers in one call.",
                },
            },
            "required": [],
        },
        handler=handle,
        read_only=True,
    )


def make_grep(ws: RepoView) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        pattern = str(args.get("pattern") or "")
        if not pattern:
            return err("pattern is required.")
        raw_paths = args.get("paths")
        pathspec: list[str] = []
        for item in cast(list[Any], raw_paths) if isinstance(raw_paths, list) else []:
            if not isinstance(item, str):
                continue
            if item.startswith(":"):
                return err("paths: pathspec magic (a leading ':') is not allowed.")
            bad = safe_path(ws.co.path, item.rstrip("*/") or ".") if item not in (".", "") else None
            if isinstance(bad, str):
                return err(f"paths: {bad}")
            pathspec.append(item)
        limit = max(1, min(int_arg(args, "max_matches", 50), 200))
        flag = "-F" if args.get("fixed") else "-E"
        around = max(0, min(int_arg(args, "context", 0), 10))
        whole = bool(args.get("function"))
        try:
            out = ws.co.git(
                "grep",
                "-n",
                "-I",
                "--no-color",
                *(["-W"] if whole else [f"-C{around}"] if around else []),
                flag,
                "-e",
                pattern,
                "--",
                *pathspec,
                check=False,
                timeout=30,
            )
        except CheckoutError as e:
            return err(str(e))
        rows = [r for r in out.split("\n") if r]
        if not rows:
            return ToolResult(text=f"No matches for {pattern!r} at {ws.co.head_sha[:8]}.")
        if around or whole:
            # Context or function output is groups of rows (git separates them with `--`): the limit counts matches, not rows, so a
            # group is never cut in the middle and the footer counts what is left.
            groups: list[list[str]] = [[]]
            for r in rows:
                if r == "--":
                    groups.append([])
                else:
                    groups[-1].append(clip(r))
            groups = [g for g in groups if g]
            shown = groups[:limit]
            text = "\n--\n".join("\n".join(g) for g in shown)
            more = (
                f"\n[{len(groups) - limit} more matches: narrow `paths` or the pattern]" if len(groups) > limit else ""
            )
            return ToolResult(text=text[:MAX_RESULT_CHARS] + more, truncated=bool(more) or len(text) > MAX_RESULT_CHARS)
        kept = [clip(r) for r in rows[:limit]]
        more = f"\n[{len(rows) - limit} more matches: narrow `paths` or the pattern]" if len(rows) > limit else ""
        return ToolResult(text="\n".join(kept) + more, truncated=bool(more))

    return ToolSpec(
        name="Grep",
        description=(
            "Search the repository at the head commit with a regular expression (extended syntax; `fixed: true` for a "
            "literal). Returns `path:line:text`. Use it to find callers, definitions and other uses before calling a change "
            "wrong."
        ),
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Limit to these paths or globs.",
                },
                "fixed": {"type": "boolean"},
                "max_matches": {"type": "integer"},
                "context": {
                    "type": "integer",
                    "description": "Lines of context around each match, 0 to 10 (default 0).",
                },
                "function": {
                    "type": "boolean",
                    "description": "Show the whole function or block around each match (git grep -W) instead of one line; use max_matches to keep it short.",
                },
            },
            "required": ["pattern"],
        },
        handler=handle,
        read_only=True,
    )


def ListFilesImpl(ws: RepoView, raw: str, note: str = "") -> ToolResult:
    """One folder at the head commit. A folder that does not exist answers with its nearest folder that does (the intent is
    clear: the model is looking for something around there), saying so."""
    raw = raw.strip().strip("/")
    if raw == ".":  # a model reads "the root" as "." as often as "": both mean the root
        raw = ""
    wanted, out = raw, ""
    while True:
        rev = "HEAD"
        if raw:
            got = safe_path(ws.co.path, raw)
            if isinstance(got, str):
                return err(got)
            rev = f"HEAD:{got[1]}"
        out = ws.co.git("ls-tree", "-l", rev, check=False)
        if out.strip() or not raw:
            break
        raw = str(PurePosixPath(raw).parent) if "/" in raw else ""
    if not out.strip():
        return err(f"{wanted or '.'} is not a folder of the repository at {ws.co.head_sha[:8]}.")
    if raw != wanted and not note:
        note = f"{wanted} is not a folder at {ws.co.head_sha[:8]}; the nearest folder that exists is {raw or '.'}:\n"
    rows: list[str] = []
    for line in out.split("\n")[:300]:
        meta, _, name = line.partition("\t")
        parts = meta.split()
        if len(parts) < 4:
            continue
        rows.append(f"{name}/" if parts[1] == "tree" else f"{name}  ({parts[3]} bytes)")
    return ToolResult(text=note + "\n".join(rows))


MAX_FOUND = 200


def glob_regex(pattern: str) -> re.Pattern[str]:
    """A glob over repository paths: `*` and `?` stay inside one folder, `**` crosses folders (`src/**/*.ts`, `**/test_*.py`)."""
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
            continue
        if pattern.startswith("**", i):
            out += ".*"
            i += 2
            continue
        out += "[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c)
        i += 1
    return re.compile(out + r"\Z")


def find_files(ws: RepoView, pattern: str, raw: str) -> ToolResult:
    """Every file under `raw` (the whole repository when empty) at the head commit whose path, relative to `raw`, matches the glob `pattern`."""
    raw = raw.strip().strip("/")
    spec: list[str] = []
    folder = ""
    if raw and raw != ".":
        got = safe_path(ws.co.path, raw)
        if isinstance(got, str):
            return err(got)
        folder = got[1]  # the cleaned spelling (`./src`, `src//` and the like are `src`)
        spec = ["--", folder]
    try:
        rx = glob_regex(pattern.strip().lstrip("/"))
    except re.error as e:
        return err(f"pattern: {e}")
    rows: list[str] = []
    try:
        listing = ws.co.git("ls-tree", "-r", "-l", "HEAD", *spec, check=False, timeout=30)
    except CheckoutError as e:
        return err(str(e))
    for line in listing.split("\n"):
        meta, _, name = line.partition("\t")
        parts = meta.split()
        rel = name.removeprefix(folder + "/") if folder else name
        if len(parts) >= 4 and rx.match(rel):
            rows.append(f"{name}  ({parts[3]} bytes)")
    if not rows:
        return ToolResult(text=f"No file matches {pattern} at {ws.co.head_sha[:8]}.")
    more = len(rows) - MAX_FOUND
    text = "\n".join(rows[:MAX_FOUND])
    note = f"\n[{more} more files match: narrow the pattern or the folder]" if more > 0 else ""
    return ToolResult(text=text + note, truncated=more > 0)


def make_list_files(ws: RepoView) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        pattern = str(args.get("pattern") or "").strip()
        if pattern:
            return find_files(ws, pattern, str(args.get("path") or ""))
        return ListFilesImpl(ws, str(args.get("path") or ""))

    return ToolSpec(
        name="ListFiles",
        description=(
            "List one folder of the repository at the head commit (not recursive): files with sizes, folders with a slash. "
            "With `pattern` (a glob such as `src/**/*.ts` or `**/test_*.py`) it instead finds every matching file under `path`, in any folder."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Folder, relative to the root; empty for the root."},
                "pattern": {
                    "type": "string",
                    "description": "Glob of file paths to find in all folders under `path` (`*` stays in a folder, `**` crosses folders).",
                },
            },
        },
        handler=handle,
        read_only=True,
    )


def repo_tools(view: RepoView) -> list[ToolSpec]:
    """The tools of this module over `view`: ReadFile, Grep, Definition, Outline, ListFiles."""
    return [make_read_file(view), make_grep(view), make_definition(view), make_outline(view), make_list_files(view)]
