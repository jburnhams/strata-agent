"""The tools a review agent gets over the checkout (agent-design `spec/tools.md`, `spec/forge-on-keel/forge.review`):
read the tree at the head SHA, search it, list it, see one file's diff again, and run a named check. Nothing writes.

Why these and not a shell (agent-design says review roles have no `Bash`): a model that can run any command on a
machine that holds the owner's tokens, reading a PR written by anyone, is the confused-deputy case the design is built
to avoid. The need behind the ask ("read other files, run a build") is met by two narrower things:
- reads go through `ReadFile`, `Grep` and `ListFiles`, which are confined to the checkout and cap what they return;
- builds go through `RunCheck`, which runs only commands named in `review.json` (never in the PR), with no shell,
  in a scratch copy of the tree, with a timeout, a minimal environment and (where the OS allows) no network.

Result formats are decisions the back-test measures, so they are options (`numbered` on `ReadFile`/`FileDiff`): every
line prefixed with its line number, which is what a finding must cite, or git's own text."""

import ast
import difflib
import functools
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, cast

from strata_python import oslib
from strata_python.gitrepo import Checkout, CheckoutError

from strataagent.review import findings
from strataagent.review.config import CheckSpec
from strataagent.review.diff import ReviewDiff, number_lines
from strataagent.tools import ToolContext, ToolResult, ToolSpec, make_complete_tool

MAX_FILE_BYTES = 2_000_000
DEFAULT_WINDOW = 150
MAX_LINE_CHARS = 400
MAX_RESULT_CHARS = 14_000
CHECK_TAIL_CHARS = 8_000


@dataclass
class ReviewWorkspace:
    """Everything the review tools act on: the checkout, its diff and the checks configured for the repository."""

    co: Checkout
    diff: ReviewDiff
    checks: dict[str, CheckSpec]
    numbered: bool = True
    require_isolation: bool = True
    # Files whose outline the model has been given (a long file read without a range answers with its outline once).
    outlined: set[str] = field(default_factory=lambda: set[str]())


def _int(args: dict[str, Any], key: str, default: int) -> int:
    """An integer argument, `default` when it is missing or not a number (the group already coerces numeric strings)."""
    value = args.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _err(text: str) -> ToolResult:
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


def _clip(line: str) -> str:
    return line if len(line) <= MAX_LINE_CHARS else line[:MAX_LINE_CHARS] + f" [+{len(line) - MAX_LINE_CHARS} chars]"


MAX_MULTI_CHARS = 30_000


def _suggest_paths(ws: ReviewWorkspace, rel: str) -> list[str]:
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


def _many(args: dict[str, Any], key: str, one: Callable[[dict[str, Any]], ToolResult]) -> ToolResult | None:
    """A call that names several things at once (`paths: [..]`, `names: [..]`): each answered as if asked alone, in order, under one
    size budget. None when the call names one thing the usual way."""
    raw = args.get(key)
    if not isinstance(raw, list) or not raw:
        return None
    singular = {"paths": "path", "names": "name"}[key]
    parts: list[str] = []
    used, errors = 0, False
    for item in cast(list[Any], raw)[:12]:
        if not isinstance(item, str):
            continue
        res = one({**args, singular: item, key: None})
        errors = errors or res.is_error
        text = res.text if used + len(res.text) <= MAX_MULTI_CHARS else res.text[: max(0, MAX_MULTI_CHARS - used)] + "\n[call budget used: ask for the rest on its own]"
        used += len(text)
        parts.append(f"=== {item}\n{text}")
        if used >= MAX_MULTI_CHARS:
            break
    return ToolResult(text="\n\n".join(parts), is_error=False, truncated=used >= MAX_MULTI_CHARS) if parts else None


def make_read_file(ws: ReviewWorkspace) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        many = _many(args, "paths", lambda a: handle(_ctx, a))
        if many is not None:
            return many
        got = safe_path(ws.co.path, str(args.get("path") or ""))
        if isinstance(got, str):
            return _err(got)
        full, rel = got
        if full.is_dir():  # the intent is clear: show what is there
            return ListFilesImpl(ws, rel, note=f"{rel} is a folder, not a file; its entries:\n")
        if not full.is_file():
            hint = _suggest_paths(ws, rel)
            return _err(
                f"{rel} is not a file at {ws.co.head_sha[:8]}."
                + (f" Did you mean: {', '.join(hint)}?" if hint else " Use ListFiles or Grep to find it.")
            )
        if full.stat().st_size > MAX_FILE_BYTES:
            return _err(
                f"{rel} is {full.stat().st_size:,} bytes, over the {MAX_FILE_BYTES:,}-byte read limit; use Grep."
            )
        data = full.read_bytes()
        if b"\0" in data[:8000]:
            return _err(f"{rel} is a binary file.")
        lines = data.decode("utf-8", errors="replace").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        ranged = args.get("start_line") is not None or args.get("end_line") is not None
        if not ranged and len(lines) > OUTLINE_FIRST_LINES and rel not in ws.outlined:
            # The first look at a long file is its shape; the text follows on a ranged read or a repeat of this call.
            ws.outlined.add(rel)
            entries = (_py_outline(data.decode("utf-8", errors="replace")) if rel.endswith(".py") else None) or _generic_outline(
                data.decode("utf-8", errors="replace")
            )
            if entries:
                rows = [f"{a:>6}-{b:<6} {'  ' * d}{_clip(sig)[:200]}" for a, b, d, sig in entries[:OUTLINE_MAX]]
                return ToolResult(
                    text=f"{rel} @ {ws.co.head_sha[:8]} is {len(lines)} lines: its outline (start-end, signature). Ask for the parts you need "
                    f"with ReadFile(path, start_line, end_line); the same call again reads from line 1.\n" + "\n".join(rows)
                )
        start = max(1, _int(args, "start_line", 1))
        end = min(len(lines), _int(args, "end_line", start + DEFAULT_WINDOW - 1))
        if start > len(lines) and lines:
            return _err(f"{rel} has {len(lines)} lines; start_line {start} is past the end.")
        shown = lines[start - 1 : end]
        body = "\n".join(f"{n:>6}  {_clip(t)}" if ws.numbered else _clip(t) for n, t in enumerate(shown, start=start))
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
OUTLINE_FIRST_LINES = 150
_KW = r"(?:export|default|pub(?:\([a-z]+\))?|public|private|protected|internal|static|async|abstract|final|override|open|data|sealed|unsafe|extern|const)"
_DEF_LINE = re.compile(
    rf"^(?P<indent>[ \t]{{0,8}})(?:{_KW}\s+)*(?P<kw>def|fn|func|function|class|interface|struct|enum|trait|impl|type|module|namespace|object|record|protocol|extension)\b[^\n]*"
)
_METHOD = re.compile(r"^(?P<indent>[ \t]{2,8})(?:(?:public|private|protected|static|async|override|final|get|set)\s+)*[A-Za-z_$][\w$]*\s*(?:<[^>\n]*>)?\([^)\n]*\)[^;\n=]*\{\s*$")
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
                if depth < 2:
                    walk(node.body, depth + 1)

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


def make_outline(ws: ReviewWorkspace) -> ToolSpec:
    """The shape of a file: every function, class, type and method with its signature line and the lines it spans, so a reader asks for the
    ranges it needs instead of the whole file (ReadFile of a whole file was most of what the reviews' tool results held)."""

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        many = _many(args, "paths", lambda a: handle(_ctx, a))
        if many is not None:
            return many
        got = safe_path(ws.co.path, str(args.get("path") or ""))
        if isinstance(got, str):
            return _err(got)
        full, rel = got
        if not full.is_file() or full.stat().st_size > MAX_FILE_BYTES:
            hint = _suggest_paths(ws, rel) if not full.is_file() else []
            return _err(
                f"{rel} is not a readable text file at {ws.co.head_sha[:8]}."
                + (f" Did you mean: {', '.join(hint)}?" if hint else "")
            )
        data = full.read_bytes()
        if b"\0" in data[:8000]:
            return _err(f"{rel} is a binary file.")
        text = data.decode("utf-8", errors="replace")
        entries = (_py_outline(text) if rel.endswith(".py") else None) or _generic_outline(text)
        total = text.count("\n") + 1
        if not entries:
            return ToolResult(text=f"{rel}: {total} lines, no definitions found; use ReadFile.")
        rows = [f"{a:>6}-{b:<6} {'  ' * d}{_clip(sig)[:200]}" for a, b, d, sig in entries[:OUTLINE_MAX]]
        more = f"\n[{len(entries) - OUTLINE_MAX} more]" if len(entries) > OUTLINE_MAX else ""
        return ToolResult(text=f"{rel} @ {ws.co.head_sha[:8]}, {total} lines; start-end then signature\n" + "\n".join(rows) + more)

    return ToolSpec(
        name="Outline",
        description=(
            "The shape of one file at the head commit: each function, class, type and method with its signature and the lines it spans "
            "(`start-end`). Use it before ReadFile on a file you only need the interface of, then read just the ranges that matter."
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


def make_definition(ws: ReviewWorkspace) -> ToolSpec:
    """Where a name is defined, and the lines that follow: a Grep for `def name` plus a ReadFile in one call. The back-test log showed
    most Grep calls were `func X|type X` lookups followed by a read of the file that held it."""

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        many = _many(args, "names", lambda a: handle(_ctx, a))
        if many is not None:
            return many
        name = str(args.get("name") or "").strip()
        if not name or not all(c.isalnum() or c in "_$." for c in name):
            return _err("name is required: a function, class, type or variable name (letters, digits, _ and $).")
        name = name.split(".")[-1]
        pattern = rf"(^|[^A-Za-z0-9_$]){_DEF_WORDS}[^\n]*[^A-Za-z0-9_$.]{name}([^A-Za-z0-9_$]|$)|^\s*{name}\s*(:=|=|\(|:)"
        try:
            out = ws.co.git("grep", "-n", "-I", "--no-color", "-E", "-e", pattern, check=False, timeout=30)
        except CheckoutError as e:
            return _err(str(e))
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
            body = "\n".join(f"{n:>6}  {_clip(t)}" for n, t in enumerate(chunk, start=line))
            shown.append(f"{rel}:{line}\n{body}")
        more = f"\n[{len(hits) - DEFINITION_MAX} more matches: pass a Grep with `paths`]" if len(hits) > DEFINITION_MAX else ""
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
                "names": {"type": "array", "items": {"type": "string"}, "description": "Several identifiers in one call."},
            },
            "required": [],
        },
        handler=handle,
        read_only=True,
    )


def make_grep(ws: ReviewWorkspace) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        pattern = str(args.get("pattern") or "")
        if not pattern:
            return _err("pattern is required.")
        raw_paths = args.get("paths")
        pathspec: list[str] = []
        for item in cast(list[Any], raw_paths) if isinstance(raw_paths, list) else []:
            if not isinstance(item, str):
                continue
            if item.startswith(":"):
                return _err("paths: pathspec magic (a leading ':') is not allowed.")
            bad = safe_path(ws.co.path, item.rstrip("*/") or ".") if item not in (".", "") else None
            if isinstance(bad, str):
                return _err(f"paths: {bad}")
            pathspec.append(item)
        limit = max(1, min(_int(args, "max_matches", 50), 200))
        flag = "-F" if args.get("fixed") else "-E"
        around = max(0, min(_int(args, "context", 0), 10))
        try:
            out = ws.co.git(
                "grep", "-n", "-I", "--no-color", *([f"-C{around}"] if around else []), flag, "-e", pattern, "--", *pathspec,
                check=False, timeout=30,
            )
        except CheckoutError as e:
            return _err(str(e))
        rows = [r for r in out.split("\n") if r]
        if not rows:
            return ToolResult(text=f"No matches for {pattern!r} at {ws.co.head_sha[:8]}.")
        kept = [_clip(r) for r in rows[:limit]]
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
                "context": {"type": "integer", "description": "Lines of context around each match, 0 to 10 (default 0)."},
            },
            "required": ["pattern"],
        },
        handler=handle,
        read_only=True,
    )


def ListFilesImpl(ws: ReviewWorkspace, raw: str, note: str = "") -> ToolResult:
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
                return _err(got)
            rev = f"HEAD:{got[1]}"
        out = ws.co.git("ls-tree", "-l", rev, check=False)
        if out.strip() or not raw:
            break
        raw = str(PurePosixPath(raw).parent) if "/" in raw else ""
    if not out.strip():
        return _err(f"{wanted or '.'} is not a folder of the repository at {ws.co.head_sha[:8]}.")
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


def make_list_files(ws: ReviewWorkspace) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        return ListFilesImpl(ws, str(args.get("path") or ""))

    return ToolSpec(
        name="ListFiles",
        description="List one folder of the repository at the head commit (not recursive): files with sizes, folders with a slash.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Folder, relative to the root; empty for the root."}
            },
        },
        handler=handle,
        read_only=True,
    )


def make_file_diff(ws: ReviewWorkspace) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        got = safe_path(ws.co.path, str(args.get("path") or ""))
        if isinstance(got, str):
            return _err(got)
        context = max(0, min(_int(args, "context", 20), 60))
        out = ws.co.git(
            "diff", f"-U{context}", "-M", "--no-color", "--no-ext-diff", ws.co.base_sha, ws.co.head_sha, "--", got[1]
        )
        if not out.strip():
            return ToolResult(text=f"{got[1]} has no changes in this PR.")
        if ws.numbered:
            out = number_lines(out)
        if len(out) > MAX_RESULT_CHARS:
            return ToolResult(text=out[:MAX_RESULT_CHARS] + "\n[cut: lower `context`]", truncated=True)
        return ToolResult(text=out)

    return ToolSpec(
        name="FileDiff",
        description=(
            "The PR's change to one file with more surrounding lines than the diff in your first message (default 20). "
            "Use it to see a changed function whole."
        ),
        parameters={
            "type": "object",
            "properties": {"path": {"type": "string"}, "context": {"type": "integer", "description": "0 to 60."}},
            "required": ["path"],
        },
        handler=handle,
        read_only=True,
    )


@functools.cache
def isolation_prefix() -> list[str] | None:
    """The command prefix that runs a program with no network, or None when this OS cannot do it here. Linux user
    namespaces (`unshare -rn`) work without root where the kernel allows them; elsewhere a check is refused unless the
    configuration says an open network is acceptable."""
    exe = shutil.which("unshare")
    if exe is None:
        return None
    try:
        ok = subprocess.run([exe, "-rn", "true"], capture_output=True, timeout=10, check=False).returncode == 0  # noqa: S603
    except (OSError, subprocess.TimeoutExpired):
        return None
    return [exe, "-rn"] if ok else None


def run_check(ws: ReviewWorkspace, name: str) -> ToolResult:
    spec = ws.checks.get(name)
    if spec is None:
        listed = ", ".join(sorted(ws.checks)) or "none configured for this repository"
        return _err(f"there is no check named {name!r}. Available: {listed}.")
    prefix = isolation_prefix()
    if prefix is None and ws.require_isolation:
        return _err("checks are not available on this machine: the network cannot be cut off for them.")
    scratch = Path(tempfile.mkdtemp(prefix="strata-check-"))
    try:
        tree = scratch / "tree"
        shutil.copytree(ws.co.path, tree, ignore=shutil.ignore_patterns(".git"), symlinks=True)
        (scratch / "home").mkdir()
        env = {
            "PATH": os.environ.get("PATH", os.defpath),
            "HOME": str(scratch / "home"),
            "CI": "1",
            "NO_COLOR": "1",
            "LC_ALL": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        for key in spec.env_pass:
            if key in os.environ:
                env[key] = os.environ[key]
        program = spec.argv[0]
        # A program with a directory part is the copied tree's own (./scripts/check): look there, not in the reviewer's cwd.
        found = (
            (tree / program).is_file() and os.access(tree / program, os.X_OK)
            if "/" in program or "\\" in program
            else shutil.which(program, path=env["PATH"]) is not None
        )
        if not found:
            return _err(f"check {name!r}: {spec.argv[0]!r} is not installed on this machine.")
        started = time.monotonic()
        # Its own process group, so a timeout stops the children too (`run(timeout=)` kills only the first process).
        popen = subprocess.Popen(  # noqa: S603 - argv comes from review.json, never from the PR or the model
            [*(prefix or []), *spec.argv],
            cwd=tree,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            **oslib.detached_kwargs(),
        )
        proc = cast("subprocess.Popen[bytes]", popen)  # the kwargs hide `text=False` from the type checkers
        try:
            out, err = proc.communicate(timeout=spec.timeout_s)
            code = str(proc.returncode)
        except subprocess.TimeoutExpired:
            oslib.kill_group(proc)
            out, err = proc.communicate()
            code = f"timed out after {spec.timeout_s} s"
        except BaseException:
            # Ctrl+C (or any other exit) while waiting: the check is detached, so nothing else would stop it
            # before the scratch tree it runs in is removed.
            oslib.kill_group(proc)
            proc.communicate()
            raise
        output = (out + err).decode("utf-8", errors="replace")
        took = time.monotonic() - started
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    tail = output if len(output) <= CHECK_TAIL_CHARS else "[earlier output cut]\n" + output[-CHECK_TAIL_CHARS:]
    net = "network off" if prefix else "network NOT isolated"
    return ToolResult(
        text=f"check {name} at {ws.co.head_sha[:8]}: exit {code} in {took:.1f} s ({net})\n{tail}",
        truncated=len(output) > CHECK_TAIL_CHARS,
    )


def make_run_check(ws: ReviewWorkspace) -> ToolSpec:
    listing = "; ".join(f"{n}: {c.description or ' '.join(c.argv)}" for n, c in sorted(ws.checks.items()))
    return ToolSpec(
        name="RunCheck",
        description=(
            "Run one of the repository's named checks (compile, type check, tests) on a scratch copy of the head commit and "
            f"read its result. Available: {listing}. A failing check on code this PR did not touch is not a finding."
        ),
        parameters={
            "type": "object",
            "properties": {"name": {"type": "string", "enum": sorted(ws.checks)}},
            "required": ["name"],
        },
        handler=lambda _ctx, args: run_check(ws, str(args.get("name") or "")),
    )


def make_review_complete(diff: ReviewDiff) -> ToolSpec:
    """Keel's `Complete` ending with the review's findings and the completion gate (`findings.gate`)."""

    def check(args: dict[str, Any]) -> list[str]:
        if "findings" not in args:
            return ["`findings` is required: pass [] when the PR has nothing to report."]
        return findings.gate(diff, args)

    spec = make_complete_tool(check=check)
    spec.parameters["properties"]["findings"] = findings.FINDINGS_SCHEMA
    spec.description = (
        "End the review. status='done' with `summary` (what the PR does and your overall read, two or three sentences) and "
        "`findings`. The harness refuses a finding that is not anchored to a line of the diff; fix it or drop it."
    )
    return spec


def review_tools(ws: ReviewWorkspace) -> list[ToolSpec]:
    tools = [make_read_file(ws), make_grep(ws), make_definition(ws), make_outline(ws), make_list_files(ws), make_file_diff(ws)]
    if ws.checks:
        tools.append(make_run_check(ws))
    tools.append(make_review_complete(ws.diff))
    return tools
