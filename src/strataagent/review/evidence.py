"""Two evidence tools beside Definition: `BaseRead` (a file as it was before the PR) and `References` (where a name is used).

Why they exist: the review prompt asks whether a change breaks an unchanged consumer and whether a defect is the PR's or was already
there. Head reads and a text search answer both only by luck: the old code is gone from the tree, and `Grep` for a common name returns
every file that mentions it. agent-design `data/hypotheses/HYP-REVIEW-BASE-READ.yaml` and `HYP-REVIEW-SYMBOL-REFERENCES.yaml` ask
whether they raise recall; `docs/progress.md` has the measurement.

`References` is lexical: whole-word matches over tracked text files, sorted by how likely they are to be the same symbol. There is no
language server behind it, so a same-name unrelated symbol can appear (and is ranked last, labelled), and a use through a dynamic
registration or a string is not found. Every result says so, so the model does not read an empty answer as proof."""

import re
from pathlib import PurePosixPath
from typing import Any

from strata_python.gitrepo import CheckoutError

from strataagent.repotools import (
    DEFAULT_WINDOW,
    MAX_FILE_BYTES,
    MAX_RESULT_CHARS,
    _DEF_LINE,  # pyright: ignore[reportPrivateUsage]
    clip,
    err,
    int_arg,
    safe_path,
)
from strataagent.review.tools import ReviewWorkspace
from strataagent.tools import ToolContext, ToolResult, ToolSpec

IDENT = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
_COMMENT_START = ("//", "#", "*", "/*", "--", ";", "<!--", "'''", '"""')
_IMPORT = re.compile(
    r"^\s*(?:import\b|from\b[^\n]*\bimport\b|using\b|use\b|require\b|#include\b|export\b[^\n]*\bfrom\b|const\b[^\n]*=\s*require\()"
)
_TESTY = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs)/|[._-](test|tests|spec)\.[a-z]+$|^test_|_test\.[a-z]+$|Tests?\.[a-z]+$", re.I
)
REFERENCE_LIMIT = 40
REFERENCE_MAX = 120
PER_FILE = 6


def _rename_source(ws: ReviewWorkspace, rel: str) -> str:
    """The path a file had at the base: its old name when the PR renamed it, else the same path."""
    f = ws.diff.file(rel)
    return f.old_path if f is not None and f.status == "R" and f.old_path else rel


def make_base_read(ws: ReviewWorkspace) -> ToolSpec:
    """A numbered slice of a file at the merge base (the code before this PR), so what the change replaced can be compared with what it
    wrote, and a defect seen in a changed region can be told from one that was already there."""

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        got = safe_path(ws.co.path, str(args.get("path") or ""))
        if isinstance(got, str):
            return err(got)
        rel = _rename_source(ws, got[1])
        base = ws.co.base_sha
        if not base:
            return err("this review has no base revision.")
        try:
            probe = ws.co.git("cat-file", "-t", f"{base}:{rel}", check=False).strip()
            raw = (
                ws.co.git("show", f"{base}:{rel}", check=False, timeout=30, max_bytes=MAX_FILE_BYTES + 1)
                if probe == "blob"
                else ""
            )
        except CheckoutError as e:
            return err(str(e))
        if probe != "blob":
            added = ws.diff.file(got[1])
            why = "the PR adds it" if added is not None and added.status == "A" else "no such file there"
            return err(f"{rel} is not a file at the base {base[:8]} ({why}). Use ReadFile for the head.")
        if len(raw) > MAX_FILE_BYTES or "\0" in raw[:8000]:
            return err(f"{rel} at the base is binary or over the {MAX_FILE_BYTES:,}-byte limit.")
        lines = raw.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        start = max(1, int_arg(args, "start_line", 1))
        end = min(len(lines), int_arg(args, "end_line", start + DEFAULT_WINDOW - 1))
        if start > len(lines) and lines:
            return err(f"{rel} had {len(lines)} lines at the base; start_line {start} is past the end.")
        shown = lines[start - 1 : end]
        body = "\n".join(f"{n:>6}  {clip(t)}" for n, t in enumerate(shown, start=start))
        more = f"\n[{len(lines) - end} more lines: pass start_line={end + 1}]" if end < len(lines) else ""
        note = f" (renamed to {got[1]} by the PR)" if rel != got[1] else ""
        return ToolResult(
            text=f"BASE {rel}{note} @ {base[:8]}, lines {start}-{start + len(shown) - 1} of {len(lines)}; line numbers are the base's, not the head's\n{body}{more}",
            truncated=bool(more),
        )

    return ToolSpec(
        name="BaseRead",
        description=(
            "Read a file as it was BEFORE this PR (the merge base), with the base's line numbers. Use it to see what a changed region replaced, "
            "to check whether a problem in a changed function was already there, or to read a deleted file or function. "
            f"Shows up to {DEFAULT_WINDOW} lines from `start_line`. A finding still anchors to a head line shown in the diff."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path at the head (a renamed file is found by its new name).",
                },
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            },
            "required": ["path"],
        },
        handler=handle,
        read_only=True,
    )


def _symbol_at(ws: ReviewWorkspace, rel: str, line: int) -> str | None:
    """The name a definition on `rel:line` introduces, else the longest identifier of that line."""
    got = safe_path(ws.co.path, rel)
    if isinstance(got, str) or not got[0].is_file():
        return None
    try:
        text = got[0].read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return None
    if not 1 <= line <= len(text):
        return None
    row = text[line - 1]
    m = _DEF_LINE.match(row)
    names = IDENT.findall(row[m.end("kw") :] if m else row)
    names = [
        n
        for n in names
        if n
        not in {
            "self",
            "this",
            "def",
            "fn",
            "func",
            "function",
            "class",
            "const",
            "let",
            "var",
            "return",
            "public",
            "private",
            "static",
            "async",
            "export",
            "default",
            "None",
            "null",
            "true",
            "false",
        }
    ]
    return names[0] if m and names else (max(names, key=len) if names else None)


def make_references(ws: ReviewWorkspace) -> ToolSpec:
    """Where a name is used at the head: the definition, then the uses in files that import it, then the rest, each as `path:line` with the
    line. Bounded; the footer says what was left out and that matching is lexical."""

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        name = str(args.get("name") or "").strip()
        if not name and args.get("path") and args.get("line"):
            name = _symbol_at(ws, str(args["path"]), int_arg(args, "line", 0)) or ""
        name = name.split(".")[-1]
        if not name or not IDENT.fullmatch(name):
            return err("give `name` (an identifier), or `path` and `line` of a place that names it.")
        limit = max(1, min(int_arg(args, "max_results", REFERENCE_LIMIT), REFERENCE_MAX))
        try:
            out = ws.co.git(
                "grep", "-n", "-I", "-w", "--no-color", "-F", "-e", name, check=False, timeout=30, max_bytes=3_000_000
            )
        except CheckoutError as e:
            return err(str(e))
        hits: list[tuple[str, int, str]] = []
        for row in out.split("\n"):
            parts = row.split(":", 2)
            if len(parts) == 3 and parts[1].isdigit():
                hits.append((parts[0], int(parts[1]), parts[2]))
        if not hits:
            return ToolResult(
                text=f"No whole-word match for {name!r} in the tracked text files at {ws.co.head_sha[:8]}. This is a text search, not a symbol index: "
                "a use through a string, a registry, reflection or generated code would not appear."
            )
        defs: list[tuple[str, int, str]] = []
        uses: dict[str, list[tuple[int, str, str]]] = {}
        for path, line, text in hits:
            stripped = text.strip()
            m = _DEF_LINE.match(text)
            if (
                m is not None
                and re.search(rf"\b{re.escape(name)}\b", text[m.end("kw") :] if m else text)
                and not _IMPORT.match(text)
            ):
                defs.append((path, line, text))
                continue
            kind = (
                "import"
                if _IMPORT.match(text)
                else "comment"
                if stripped.startswith(_COMMENT_START)
                else "test"
                if _TESTY.search(path)
                else "use"
            )
            uses.setdefault(path, []).append((line, kind, text))
        def_files = {p for p, _, _ in defs}
        def_stems = {PurePosixPath(p).stem for p in def_files}
        changed = {f.path for f in ws.diff.files}

        def rank(path: str) -> tuple[int, int, str]:
            rows = uses[path]
            kinds = {k for _, k, _ in rows}
            linked = "import" in kinds or any(s and s in t for _, _, t in rows for s in def_stems)
            tier = 0 if path in def_files else 1 if linked else 3 if kinds <= {"comment"} else 2
            return (tier, 0 if path in changed else 1, path)

        files = sorted(uses, key=rank)
        lines: list[str] = []
        if defs:
            lines.append(f"Definitions of {name} ({len(defs)}):")
            lines += [f"  {p}:{n}: {clip(t.strip())[:200]}" for p, n, t in defs[:6]]
        shown = 0
        omitted_files = 0
        left = 0
        for path in files:
            tier = rank(path)[0]
            if shown >= limit:
                omitted_files += 1
                left += len(uses[path])
                continue
            label = {
                0: "defining file",
                1: "imports or names the defining module",
                2: "same name, no import seen",
                3: "comments only",
            }[tier]
            mark = ", changed in this PR" if path in changed else ""
            lines.append(f"{path} ({label}{mark}):")
            rows = uses[path]
            for line, kind, text in rows[:PER_FILE]:
                if shown >= limit:
                    left += 1
                    continue
                lines.append(f"  {line}: [{kind}] {clip(text.strip())[:200]}")
                shown += 1
            if len(rows) > PER_FILE:
                left += len(rows) - PER_FILE
                lines.append(f"  [+{len(rows) - PER_FILE} more in this file: Grep with `paths`]")
        if left or omitted_files:
            lines.append(
                f"[{left} more uses, {omitted_files} more files: raise `max_results` (up to {REFERENCE_MAX}) or narrow with Grep `paths`]"
            )
        lines.append(
            "Lexical whole-word matches, ordered by likelihood of being this symbol; a same-name symbol elsewhere can appear under 'no import seen'."
        )
        text = "\n".join(lines)
        return ToolResult(
            text=text[:MAX_RESULT_CHARS], truncated=len(text) > MAX_RESULT_CHARS or bool(left or omitted_files)
        )

    return ToolSpec(
        name="References",
        description=(
            "Where a function, class, type, constant or field is USED at the head commit (not just where it is defined): each use as `path:line` "
            "with its line, grouped by file, files that import or name the defining module first, files changed by this PR marked. Bounded. "
            "Give `name`, or `path` and `line` of a place that names it. Use it to find the unchanged consumers of something this PR changes. "
            "A text match: it can include a same-name symbol elsewhere, and misses dynamic registration."
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "The identifier, e.g. `parse_findings`."},
                "path": {"type": "string", "description": "With `line`: a head file whose line names the symbol."},
                "line": {"type": "integer"},
                "max_results": {
                    "type": "integer",
                    "description": f"Uses to show, default {REFERENCE_LIMIT}, at most {REFERENCE_MAX}.",
                },
            },
            "required": [],
        },
        handler=handle,
        read_only=True,
    )


# --- an existing test, run in isolation (HYP-REVIEW-FOCUSED-TEST) -------------------------------------------------------------------

_TEST_NAME = re.compile(r"^[A-Za-z0-9_.:\-\[\]/ ]{0,160}$")
_ENV_FAILURE = re.compile(
    r"ModuleNotFoundError|ImportError|No module named|command not found|not installed|Cannot find module|Cannot find package|"
    r"no required module provides|cannot find package|could not find|error: no matching package|failed to (?:fetch|download|get)|"
    r"unable to (?:access|resolve)|NU1101|NU1301|MSB1009|The specified framework|network|offline|no tests ran|collected 0 items|"
    r"npm error|ERR_MODULE_NOT_FOUND|Temporary failure|Could not resolve|timed out",
    re.I,
)


def test_command(rel: str, name: str) -> list[str] | None:
    """The argv that runs one existing test (a file, or a test in it) with the runner its language uses; None for a file that is not a test."""
    suffix = PurePosixPath(rel).suffix
    parent = str(PurePosixPath(rel).parent)
    if suffix == ".py":
        return [
            "python3",
            "-m",
            "pytest",
            "-x",
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
            f"{rel}::{name}" if name else rel,
        ]
    if suffix in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}:
        return ["npx", "--no-install", "vitest", "run", rel, *(["-t", name] if name else [])]
    if suffix == ".go":
        return [
            "go",
            "test",
            "-count=1",
            *(["-run", f"^{name}$"] if name else []),
            f"./{parent}" if parent != "." else ".",
        ]
    if suffix == ".rs":
        return ["cargo", "test", "--offline", *([name] if name else [])]
    if suffix == ".cs":
        return ["dotnet", "test", "--no-restore", *(["--filter", name] if name else [])]
    return None


def classify_test(text: str) -> str:
    """`passed`, `failed` (a test assertion, not the machine) or `inconclusive` (missing dependency or runner, no tests collected, a timeout)."""
    code = text.split("exit ", 1)[1].split(" ", 1)[0] if "exit " in text else "?"
    if code == "0" and "no tests ran" not in text and "collected 0 items" not in text:
        return "passed"
    if _ENV_FAILURE.search(text):
        return "inconclusive"
    return "failed" if code not in ("?",) else "inconclusive"


def make_run_test(ws: ReviewWorkspace) -> ToolSpec:
    """Run ONE test that already exists in the repository, on a scratch copy of the head with the network off, and say whether the outcome means anything."""
    from dataclasses import replace

    from strataagent.review.config import CheckSpec
    from strataagent.review.tools import run_check

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        got = safe_path(ws.co.path, str(args.get("path") or ""))
        if isinstance(got, str):
            return err(got)
        full, rel = got
        name = str(args.get("name") or "").strip()
        if not full.is_file():
            return err(f"{rel} is not a file at the head.")
        if not _TESTY.search(rel) and "test" not in PurePosixPath(rel).name.lower():
            return err(f"{rel} does not look like a test file: only a test that already exists can be run.")
        if not _TEST_NAME.match(name):
            return err("`name` is a test or class name (letters, digits and _ . : - [ ] only).")
        argv = test_command(rel, name)
        if argv is None:
            return err(f"no runner is known for {PurePosixPath(rel).suffix or rel} files.")
        spec = CheckSpec(argv=argv, timeout_s=90, description="one existing test")
        res = run_check(replace(ws, checks={"test": spec}), "test")
        if res.is_error:
            return ToolResult(text=f"inconclusive: {res.text}", is_error=False)
        verdict = classify_test(res.text)
        note = {
            "passed": "The test passed on the head. It says nothing about the PR unless it covers the changed code.",
            "failed": "The test failed on the head. Check whether it fails the same way on the base before blaming the PR (BaseRead shows the old code; this tool runs only the head).",
            "inconclusive": "Inconclusive: the environment could not run it (missing dependencies, runner or network, or a timeout). Do not read it as a pass or a failure.",
        }[verdict]
        return ToolResult(text=f"{verdict.upper()}: {note}\n{res.text}"[:MAX_RESULT_CHARS], truncated=res.truncated)

    return ToolSpec(
        name="RunTest",
        description=(
            "Run ONE existing test file (or a named test in it) of the repository on a scratch copy of the head commit, no network, 90 s. The answer says passed, failed "
            "or inconclusive (dependencies not installed, no runner, timeout): an inconclusive result is not evidence either way. Use it when a claim about runtime "
            "behaviour depends on what an existing test does; it never writes to the tree."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "A test file of the repository."},
                "name": {"type": "string", "description": "A test function or class name in it (optional)."},
            },
            "required": ["path"],
        },
        handler=handle,
    )
