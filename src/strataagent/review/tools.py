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

import functools
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, cast

from strata_python import oslib
from strata_python.gitrepo import Checkout, CheckoutError

from strataagent.review import findings
from strataagent.review.config import CheckSpec
from strataagent.review.diff import ReviewDiff, number_lines
from strataagent.tools import ToolContext, ToolResult, ToolSpec, make_complete_tool

MAX_FILE_BYTES = 2_000_000
DEFAULT_WINDOW = 400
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


def make_read_file(ws: ReviewWorkspace) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        got = safe_path(ws.co.path, str(args.get("path") or ""))
        if isinstance(got, str):
            return _err(got)
        full, rel = got
        if not full.is_file():
            return _err(f"{rel} is not a file at {ws.co.head_sha[:8]} (use ListFiles to see what exists).")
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
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            },
            "required": ["path"],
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
        try:
            out = ws.co.git(
                "grep", "-n", "-I", "--no-color", flag, "-e", pattern, "--", *pathspec, check=False, timeout=30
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
            },
            "required": ["pattern"],
        },
        handler=handle,
        read_only=True,
    )


def make_list_files(ws: ReviewWorkspace) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        raw = str(args.get("path") or "").strip().strip("/")
        if raw == ".":  # a model reads "the root" as "." as often as "": both mean the root
            raw = ""
        rev = "HEAD"
        if raw:
            got = safe_path(ws.co.path, raw)
            if isinstance(got, str):
                return _err(got)
            rev = f"HEAD:{got[1]}"
        out = ws.co.git("ls-tree", "-l", rev, check=False)
        if not out.strip():
            return _err(f"{raw or '.'} is not a folder of the repository at {ws.co.head_sha[:8]}.")
        rows: list[str] = []
        for line in out.split("\n")[:300]:
            meta, _, name = line.partition("\t")
            parts = meta.split()
            if len(parts) < 4:
                continue
            rows.append(f"{name}/" if parts[1] == "tree" else f"{name}  ({parts[3]} bytes)")
        return ToolResult(text="\n".join(rows))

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


def make_review_complete(
    diff: ReviewDiff,
    *,
    interdiff: ReviewDiff | None = None,
    reconcile_ids: tuple[str, ...] = (),
) -> ToolSpec:
    """Keel's `Complete` ending with the review's findings and the completion gate (`findings.gate` / `followup.gate_followup`)."""
    from strataagent.review import followup

    is_followup = interdiff is not None or bool(reconcile_ids)

    def check(args: dict[str, Any]) -> list[str]:
        if "findings" not in args:
            return ["`findings` is required: pass [] when the PR has nothing to report."]
        if is_followup:
            return followup.gate_followup(diff, interdiff, reconcile_ids, args)
        return findings.gate(diff, args)

    spec = make_complete_tool(check=check)
    spec.parameters["properties"]["findings"] = findings.FINDINGS_SCHEMA
    if reconcile_ids:
        spec.parameters["properties"]["thread_updates"] = followup.THREAD_UPDATES_SCHEMA
        spec.description = (
            "End the follow-up review. status='done' with `summary`, `findings` (new defects in <incremental_diff>, "
            "or []), and `thread_updates` (one entry per thread in <threads_to_reconcile>)."
        )
    else:
        spec.description = (
            "End the review. status='done' with `summary` (what the PR does and your overall read, two or three sentences) and "
            "`findings`. The harness refuses a finding that is not anchored to a line of the diff; fix it or drop it."
        )
    return spec


def review_tools(
    ws: ReviewWorkspace,
    *,
    interdiff: ReviewDiff | None = None,
    reconcile_ids: tuple[str, ...] = (),
) -> list[ToolSpec]:
    tools = [make_read_file(ws), make_grep(ws), make_list_files(ws), make_file_diff(ws)]
    if ws.checks:
        tools.append(make_run_check(ws))
    tools.append(make_review_complete(ws.diff, interdiff=interdiff, reconcile_ids=reconcile_ids))
    return tools
