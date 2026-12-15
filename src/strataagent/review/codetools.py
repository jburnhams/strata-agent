"""`RunPython` for the review agent (an experiment, off by default: `ReviewRuntime.sandbox`, `review bench --sandbox`).

The reviewer gets the persistent Python sandbox (`strataagent.sandbox`) with the repository tools as host functions, so a search that takes many
calls (every caller of each changed function, every place a config key is read, a rule checked over all files) can be one loop in code, and only what
the code prints enters the conversation. The code can read the checkout through the same tools the reviewer has (same confinement, same caps per
call, a limit on calls per run of code) and nothing else: no files, no network, nothing written. The tools return text; the helpers below return
that text as it is, so the code parses it itself (split lines, `re`)."""

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from strataagent import sandbox
from strataagent.review.tools import (
    ReviewWorkspace,
    make_definition,
    make_file_diff,
    make_grep,
    make_list_files,
    make_outline,
    make_read_file,
)
from strataagent.tools import ToolContext, ToolResult, ToolSpec

DOCS = """Python for analysing the source code of the checkout (read-only, at the PR's head). This is not the project's development or execution environment: you cannot build, run, test or lint the project, install anything or run commands; you write Python that reads and analyses the files. Do a search that needs many tool calls as one loop, print only what you
need (the printed output is what you get back; keep it short).
Files: the checkout is the current folder (/repo): open('path').read(), pathlib.Path('src').rglob('*.py'), os.walk('.'), os.listdir and glob(pattern)
work, read-only (no writes, no symlinks, nothing outside the checkout). Only these modules import: re, json, csv, tomllib, math, itertools, collections,
functools, fnmatch, pathlib, os, posixpath, hashlib, base64, datetime, random, bisect, statistics, copy, typing, dataclasses, unicodedata, decimal, time, sys.
Not available: subprocess (nothing can be run: no node, go, git, tsc, tests; read the code instead), shutil, ast, yaml, difflib, textwrap, struct, io,
string, enum, uuid, logging, xml, glob (use the helper glob(pattern) below, no import), __import__, yield/generators.
Limits of the interpreter: open(p) and Path.read_text() take no keyword arguments (no encoding=, errors=); sort Paths with key=str; at most about 1000
file operations (open, listdir, stat) per call, so to search many files use grep(), not a loop over open(); one statement per line (no `if x: y` or `for ...: ...`
on one line). `print` what you need: only printed text comes back.
Helpers (they return the text a tool of that name returns, with line numbers; an error is an exception you can catch):
  grep(pattern, paths=None, context=0, fixed=False, function=False, max_matches=200)  git grep: `path:line:text` (faster than walking files)
  read_file(path, start_line=None, end_line=None)     numbered lines of one file (open() gives the raw text, without numbers)
  definition(name)    where an identifier is defined          outline(path)    a file's functions and classes
  list_files(path='')  one folder                             glob(pattern)    paths matching a glob, e.g. glob('src/**/*.ts')
  diff(path=None, context=3)  this PR's change (all files, or one)       changed_files()  [{path, status, added, removed}] of the PR
get_python_docs() returns this text again (it is also a tool). Example, who calls the names this PR changes, and how many lines each changed file has:
  for n in ['parse_findings', 'pool']:
      print(n, grep(r'\\b' + n + r'\\(', max_matches=30))
  for f in changed_files():
      print(f['path'], len(open(f['path']).read().splitlines()))"""

DOCS_ERYX = """Python for analysing the source code of the checkout (read-only, at the PR's head). This is not the project's development or execution environment: you cannot build, run, test or lint the project, install anything or run commands (no subprocess, no network, nothing written); you write Python that reads and analyses the files. Do a search that needs many tool calls as one loop, print only what you
need (the printed output is what you get back; keep it short).
This is full CPython 3.14 with its standard library (re, json, csv, tomllib, pathlib, os, glob, fnmatch, difflib, textwrap, struct, io, string, enum, ast, collections, itertools, functools, dataclasses, hashlib, datetime, ...; no third-party packages such as yaml).
Files: the checkout is the current folder (/repo): open('path', encoding='utf-8', errors='replace').read(), pathlib.Path('src').rglob('*.py'), os.walk('.'), glob.glob(pattern, recursive=True), read-only (no writes, no symlinks, nothing outside the checkout).
Helpers are async: call them with `await` (top-level await works; a function that calls them is `async def` and called with `await`):
  await grep(pattern, paths=None, context=0, fixed=False, function=False, max_matches=200)   git grep: `path:line:text`
  await read_file(path, start_line=None, end_line=None)     numbered lines of one file (open() gives the raw text, without numbers)
  await definition(name)    where an identifier is defined          await outline(path)    a file's functions and classes
  await list_files(path='')  one folder                             await diff(path=None, context=3)  this PR's change (all files, or one)
  await changed_files()  [{path, status, added, removed}] of the PR     glob(pattern)  sorted file paths matching a glob, e.g. glob('src/**/*.ts')
An error from a helper is an exception you can catch. get_python_docs() returns this text again (it is also a tool). Example, who calls the names this PR changes, and how many lines each changed file has:
  for n in ['parse_findings', 'pool']:
      print(n, await grep(r'\\b' + n + r'\\(', max_matches=30))
  for f in await changed_files():
      print(f['path'], len(open(f['path'], errors='replace').read().splitlines()))"""

DOCS_JS = """JavaScript for analysing the source code of the checkout (read-only, at the PR's head). This is not the project's development or execution environment: you cannot build, run, test or lint the project, install anything or run commands (no process, no network, no filesystem of its own); you write JavaScript that reads and analyses the files through the functions below. Do a search that needs many tool calls as one loop, and print only what you need with console.log (the printed output, and the value of the last expression, is what you get back; keep it short).
This is QuickJS (modern ECMAScript: let/const, arrow functions, classes, regular expressions with lookbehind and named groups, JSON, Map/Set, template strings, destructuring, async is not needed). No require/import, no fs, no fetch, no timers. `var`, `let`, `const` and function declarations stay between calls.
The functions are synchronous (no await) and return text or plain data; an error is a thrown exception you can catch:
  grep(pattern, opts)      opts = {paths: [..], context: 0, fixed: false, function: false, max_matches: 200}; git grep: `path:line:text`
  read_file(path, start_line, end_line)   numbered lines of one file          read_text(path)    the file's raw text (no line numbers; at most 2 MB)
  definition(name)         where an identifier is defined                     outline(path)      a file's functions and classes
  list_files(path)         one folder                                         glob(pattern)      array of file paths matching a glob, e.g. glob('src/**/*.ts')
  diff(path, context)      this PR's change (path optional)                   changed_files()    [{path, status, added, removed}] of the PR
get_javascript_docs() returns this text again (it is also a tool). Example, who calls the names this PR changes, and how many lines each changed file has:
  for (const n of ['parseFindings', 'pool']) console.log(n, grep('\\b' + n + '\\(', {max_matches: 30}));
  for (const f of changed_files()) console.log(f.path, read_text(f.path).split('\\n').length)"""

PRELUDE = """
def glob(pattern, root='.'):
    import pathlib
    return sorted(str(p) for p in pathlib.Path(root).glob(pattern) if p.is_file())
"""
PROMPT_NOTE = """

You also have `run_python`: a place to write and run Python that analyses the source code (it is not the project's development or execution environment: you cannot build, run or test the project or run commands; read the code instead). The checkout is mounted read-only (open(), pathlib, os.walk) and helpers grep, read_file, definition,
outline, list_files, glob, diff and changed_files (see `get_python_docs`). Use it when checking a change means many lookups (every caller of a changed
function, every use of a renamed key, the same rule over many files, a count or a comparison across files): write a loop, print only the lines that
matter. For one or two lookups the ordinary tools are quicker. Findings still need the code you read, quoted with its file and line."""

PROMPT_NOTE_ERYX = PROMPT_NOTE.replace(
    "write and run Python that analyses the source code",
    "write and run Python (full CPython with its standard library; the helpers are async, so you `await` them) that analyses the source code",
)
PROMPT_NOTE_JS = """

You also have `run_javascript`: a place to write and run JavaScript that analyses the source code (it is not the project's development or execution environment: you cannot build, run or test the project or run commands; read the code instead). The functions grep, read_file, read_text, definition,
outline, list_files, glob, diff and changed_files read the checkout (see `get_javascript_docs`). Use it when checking a change means many lookups (every caller of a changed
function, every use of a renamed key, the same rule over many files, a count or a comparison across files): write a loop, print only the lines that
matter with console.log. For one or two lookups the ordinary tools are quicker. Findings still need the code you read, quoted with its file and line."""

# What the model tried that is not available, and what to do instead: appended to a failed call's error.
HINTS = (
    (
        r"No module named '(subprocess|os\.system|shutil|socket|urllib|requests)'",
        "no commands or network: use grep(...), glob(...) and open().",
    ),
    (
        r"does not support processes|networking not enabled|no attribute 'system'",
        "nothing can be run and there is no network: use grep(...), open() and the other helpers to read the code.",
    ),
    (r"No module named 'glob'", "use the helper glob(pattern) (no import)."),
    (
        r"read_text\(\) takes no keyword|'errors' argument|'encoding' argument",
        "open(p).read() and read_text() take no keyword arguments (no encoding=, errors=).",
    ),
    (r"'<' not supported between instances of 'PosixPath'", "sort Paths with key=str: sorted(paths, key=str)."),
    (
        r"suspension limit",
        "about 1000 file operations per call: search many files with grep(pattern, paths=[...]), or read fewer files.",
    ),
    (
        r"Compound statements are not allowed|Expected a statement|yield expressions",
        "write one statement per line (no `if x: y` on one line) and no generators.",
    ),
    (r"__import__", "use an ordinary import statement."),
    (
        r"No module named '(ast|yaml|difflib|textwrap|struct|io|string|enum)'",
        "that module is not available; re, json, tomllib, csv, pathlib and os are.",
    ),
    (
        r"name '(dir|globals|locals|vars|eval|exec|compile|__import__)' is not defined",
        "that built-in is not available; the helpers are listed by get_python_docs.",
    ),
    (
        r"PermissionError",
        "reads are inside the checkout only (relative paths from /repo), read-only; the path may be absent at this commit or a symlink.",
    ),
    (r"FileNotFoundError", "no such file at this commit: check with list_files(folder) or glob(pattern)."),
)
MAX_HELPER_CALLS = 60


def make_run_python(ws: ReviewWorkspace) -> list[ToolSpec]:
    """`run_python` and `get_python_docs` with the checkout's read tools as host functions (none when no sandbox can run here)."""
    r = sandbox.runner()
    language = r.language if r is not None else "python"
    runner_name = r.name if r is not None else ""
    specs = {
        "read_file": make_read_file(ws),
        "grep": make_grep(ws),
        "definition": make_definition(ws),
        "outline": make_outline(ws),
        "list_files": make_list_files(ws),
        "file_diff": make_file_diff(ws),
    }

    def functions(ctx: ToolContext, _args: dict[str, Any]) -> dict[str, Callable[..., Any]]:
        def call(name: str, args: dict[str, Any]) -> str:
            res: ToolResult = specs[name].handler(ctx, {k: v for k, v in args.items() if v is not None})
            if res.is_error:
                raise ValueError(res.text.removeprefix("Error: "))
            return res.text

        def grep(
            pattern: str,
            paths: list[str] | None = None,
            context: int = 0,
            fixed: bool = False,
            function: bool = False,
            max_matches: int = 200,
        ) -> str:
            return call(
                "grep",
                {
                    "pattern": pattern,
                    "paths": paths,
                    "context": context,
                    "fixed": fixed,
                    "function": function,
                    "max_matches": max_matches,
                },
            )

        def read_file(path: str, start_line: int | None = None, end_line: int | None = None) -> str:
            return call("read_file", {"path": path, "start_line": start_line, "end_line": end_line})

        def definition(name: str) -> str:
            return call("definition", {"name": name})

        def outline(path: str) -> str:
            return call("outline", {"path": path})

        def list_files(path: str = "") -> str:
            return call("list_files", {"path": path})

        def diff(path: str | None = None, context: int = 3) -> str:
            """This PR's change: every file as the review shows it, or one file with `context` lines around each change."""
            if path is None:
                return ws.diff.render()
            return call("file_diff", {"path": path, "context": context})

        def changed_files() -> list[dict[str, Any]]:
            return [{"path": f.path, "status": f.status, "added": f.added, "removed": f.removed} for f in ws.diff.files]

        def get_python_docs() -> str:
            return DOCS_ERYX if runner_name == "eryx" else DOCS

        return {
            "get_python_docs": get_python_docs,
            "diff": diff,
            "changed_files": changed_files,
            "grep": grep,
            "read_file": read_file,
            "definition": definition,
            "outline": outline,
            "list_files": list_files,
        }

    root = ws.co.path

    def js_functions(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Callable[..., Any]]:
        """The same helpers for JavaScript: positional arguments, options as one object, plus the raw text of a file and glob (no filesystem there)."""
        py = functions(ctx, args)

        def grep(pattern: str, opts: dict[str, Any] | None = None) -> str:
            return py["grep"](pattern, **{k: v for k, v in (opts or {}).items() if k in _GREP_OPTIONS})

        def read_text(path: str) -> str:
            f = _inside(root, path)
            if f.stat().st_size > MAX_TEXT_BYTES:
                raise ValueError(
                    f"{path} is larger than {MAX_TEXT_BYTES} bytes: read part of it with read_file(path, start_line, end_line)"
                )
            return f.read_text(encoding="utf-8", errors="replace")

        def glob(pattern: str) -> list[str]:
            return sorted(
                str(f.relative_to(root))
                for f in root.glob(pattern)
                if f.is_file() and not f.is_symlink() and ".git" not in f.relative_to(root).parts
            )[:MAX_GLOB]

        return {
            "grep": grep,
            "read_file": lambda path, start=None, end=None: py["read_file"](path, start, end),
            "definition": py["definition"],
            "outline": py["outline"],
            "list_files": lambda path="": py["list_files"](path),
            "diff": lambda path=None, context=3: py["diff"](path, context),
            "changed_files": py["changed_files"],
            "read_text": read_text,
            "glob": glob,
            "get_javascript_docs": lambda: DOCS_JS,
        }

    session = sandbox.CodeSession(
        "" if language == "javascript" else PRELUDE, mounts=(sandbox.Mount(str(ws.co.path), "/repo"),)
    )
    if language == "javascript":
        made = sandbox.code_tools(
            session,
            docs=DOCS_JS,
            functions=js_functions,
            description=(
                "Write and run JavaScript that analyses the source files (a code-reading tool, not the project's dev or execution environment: nothing is built, run or tested, no commands): "
                "loops of grep/read_file/read_text/definition/outline/list_files/glob/diff calls, results parsed with regular expressions. Use it for searches "
                "that would take many separate tool calls; print only what you need with console.log."
            ),
        )
        return [_renamed(t) for t in made]
    made = sandbox.code_tools(
        session,
        docs=DOCS_ERYX if runner_name == "eryx" else DOCS,
        functions=functions,
        description=(
            "Write and run Python that analyses the source files (a code-reading tool, not the project's dev or execution environment: nothing is built, run or tested, no commands, no subprocess): loops of grep/read_file/definition/outline/list_files/diff "
            "calls and open()/pathlib/os.walk on the files, results parsed with re. "
            + (
                "Full CPython with its standard library; the helpers are async: `await grep(...)`. "
                if runner_name == "eryx"
                else "open()/read_text() take no keyword arguments; sort Paths with key=str; glob is a helper, not a module. "
            )
            + "Use it for searches that would take many separate tool calls; print only what you need."
        ),
    )
    return [_with_hints(t) if t.name == "run_python" else t for t in made]


_GREP_OPTIONS = {"paths", "context", "fixed", "function", "max_matches"}
MAX_TEXT_BYTES = 2_000_000
MAX_GLOB = 2000


def _inside(root: Path, path: str) -> Path:
    """A regular file inside the checkout: no `..`, no symlinks (not even a folder on the way), nothing else."""
    rel = Path(path.lstrip("/"))
    if ".." in rel.parts:
        raise PermissionError(f"{path}: outside the checkout")
    f = root / rel
    cur = root
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            raise PermissionError(f"{path}: a symlink")
    if not f.is_file():
        raise FileNotFoundError(f"{path}: no such file at this commit")
    return f


def _renamed(spec: ToolSpec) -> ToolSpec:
    """The same tool under the language's name (`run_javascript`, `get_javascript_docs`)."""
    names = {"run_python": "run_javascript", "get_python_docs": "get_javascript_docs"}
    desc = spec.description.replace("get_python_docs", "get_javascript_docs").replace("run_python", "run_javascript")
    return ToolSpec(
        name=names.get(spec.name, spec.name),
        description=desc,
        parameters=spec.parameters,
        handler=spec.handler,
        read_only=spec.read_only,
    )


def prompt_note() -> str:
    """The note about the code tool that goes at the end of the prompt, for the runner that will serve it."""
    r = sandbox.runner()
    if r is None:
        return PROMPT_NOTE
    return {"eryx": PROMPT_NOTE_ERYX, "quickjs": PROMPT_NOTE_JS}.get(r.name, PROMPT_NOTE)


def _with_hints(spec: ToolSpec) -> ToolSpec:
    """`run_python` whose failed call says what to do instead when the code reached for something the sandbox does not have."""

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        res = spec.handler(ctx, args)
        if res.is_error:
            for pattern, hint in HINTS:
                if re.search(pattern, res.text):
                    return ToolResult(text=f"{res.text}\nHint: {hint}", is_error=True)
        return res

    return ToolSpec(
        name=spec.name,
        description=spec.description,
        parameters=spec.parameters,
        handler=handle,
        read_only=spec.read_only,
    )


MAX_BATCH = 8
MAX_BATCH_CHARS = 30_000


def _batched(
    spec: ToolSpec,
    key: str,
    item_schema: dict[str, Any],
    describe: str,
    one: Callable[[Any], dict[str, Any]],
    label: Callable[[Any], str],
) -> ToolSpec:
    """`spec` with one more optional list argument (`key`): each item answered as if asked alone, labelled, under one size budget."""

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        items = args.get(key)
        if not isinstance(items, list) or not items:
            return spec.handler(ctx, args)
        parts: list[str] = []
        used = 0
        failed = 0
        for n, item in enumerate(items):
            if n >= MAX_BATCH or used >= MAX_BATCH_CHARS:
                parts.append(
                    f"=== {label(item)}\n[not run: at most {MAX_BATCH} per call and {MAX_BATCH_CHARS} characters; ask again]"
                )
                continue
            base = {k: v for k, v in args.items() if k != key}
            res = spec.handler(ctx, {**base, **one(item)})
            failed += int(res.is_error)
            text = res.text[: max(0, MAX_BATCH_CHARS - used)]
            used += len(text)
            parts.append(f"=== {label(item)}\n{text}")
        return ToolResult(text="\n\n".join(parts), is_error=failed == len(items))

    props = {**spec.parameters["properties"], key: {"type": "array", "items": item_schema, "description": describe}}
    params = {**spec.parameters, "properties": props, "required": []}
    return ToolSpec(
        name=spec.name,
        description=spec.description + " " + describe,
        parameters=params,
        handler=handle,
        read_only=spec.read_only,
    )


def batch_tools(tools: list[ToolSpec]) -> list[ToolSpec]:
    """`ReadFile` and `Grep` with batch arguments: several line ranges (`reads`) or several patterns (`patterns`) in one call (the use the
    reviewer made of `run_python` most: 3 to 6 greps and reads in one cell)."""
    out: list[ToolSpec] = []
    for t in tools:
        if t.name == "ReadFile":
            t = _batched(
                t,
                "reads",
                {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "start_line": {"type": "integer"},
                        "end_line": {"type": "integer"},
                    },
                    "required": ["path"],
                },
                f"`reads`: up to {MAX_BATCH} {{path, start_line, end_line}} windows in one call (instead of `path`), answered in order.",
                lambda r: (
                    {"path": str(r.get("path", "")), "start_line": r.get("start_line"), "end_line": r.get("end_line")}
                    if isinstance(r, dict)
                    else {}
                ),
                lambda r: (
                    f"{r.get('path')} {r.get('start_line') or 1}-{r.get('end_line') or ''}"
                    if isinstance(r, dict)
                    else str(r)
                ),
            )
        elif t.name == "Grep":
            t = _batched(
                t,
                "patterns",
                {"type": "string"},
                f"`patterns`: up to {MAX_BATCH} patterns in one call (instead of `pattern`), each answered under its own heading with the same `paths`, `fixed`, `context`, `max_matches`.",
                lambda p: {"pattern": str(p)},
                lambda p: f"grep {p}",
            )
        out.append(t)
    return out


def wanted(rt_sandbox: bool) -> bool:
    return rt_sandbox and sandbox.available()


__all__ = ["DOCS", "make_run_python", "prompt_note", "wanted"]
