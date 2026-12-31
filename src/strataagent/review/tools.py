"""The tools a review agent gets over the checkout (agent-design `spec/tools.md`, `spec/forge-on-keel/forge.review`):
read the tree at the head SHA, search it, list it, see one file's diff again, and run a named check. Nothing writes.

Why these and not a shell (agent-design says review roles have no `Bash`): a model that can run any command on a
machine that holds the owner's tokens, reading a PR written by anyone, is the confused-deputy case the design is built
to avoid. The need behind the ask ("read other files, run a build") is met by two narrower things:
- reads go through `ReadFile`, `Grep`, `Definition`, `Outline` and `ListFiles`, which are confined to the checkout and cap what they return;
- builds go through `RunCheck`, which runs only commands named in `review.json` (never in the PR), with no shell,
  in a scratch copy of the tree, with a timeout, a minimal environment and (where the OS allows) no network.

Result formats are decisions the back-test measures, so they are options (`numbered` on `ReadFile`/`FileDiff`): every
line prefixed with its line number, which is what a finding must cite, or git's own text."""

import copy
import dataclasses
import functools
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from strata_python import oslib

from strataagent import repogit
from strataagent.models import AgentRun
from strataagent.repotools import (
    DEFAULT_WINDOW as DEFAULT_WINDOW,
)
from strataagent.repotools import (
    MAX_FILE_BYTES as MAX_FILE_BYTES,
)
from strataagent.repotools import (
    MAX_LINE_CHARS as MAX_LINE_CHARS,
)
from strataagent.repotools import (
    MAX_RESULT_CHARS,
    RepoView,
    err,
    int_arg,
    make_definition,
    make_grep,
    make_list_files,
    make_outline,
    make_read_file,
)
from strataagent.repotools import (
    safe_path as safe_path,
)
from strataagent.review import batching, findings, images, siblings
from strataagent.review.config import CheckSpec
from strataagent.review.diff import ReviewDiff, number_lines
from strataagent.review.query import make_query
from strataagent.tools import ToolContext, ToolResult, ToolSpec, make_complete_tool

CHECK_TAIL_CHARS = 8_000


@dataclass
class ReviewWorkspace(RepoView):
    """Everything the review tools act on: the checkout, its diff and the checks configured for the repository."""

    diff: ReviewDiff
    checks: dict[str, CheckSpec]
    require_isolation: bool = True


_HUNK_NEW = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def hunks_within(diff: str, first: int, last: int) -> str:
    """A file's diff with only the hunks that touch lines `first..last` of the new file (the header lines stay)."""
    header, *hunks = re.split(r"(?m)^(?=@@ )", diff)
    kept: list[str] = []
    for hunk in hunks:
        m = _HUNK_NEW.match(hunk)
        if m is None:
            continue
        start, size = int(m.group(1)), int(m.group(2)) if m.group(2) else 1
        if start <= last and first <= start + max(size, 1) - 1:
            kept.append(hunk)
    if not kept:
        return f"{header}[no hunk touches lines {first}-{last}; the file has {len(hunks)}]\n"
    return header + "".join(kept)


def _changed_between(ws: ReviewWorkspace, since: str, until: str, label: str) -> ToolResult:
    """The pull request's files that differ between two revisions. What merging the base branch brought in is left out."""
    ours = {f.path for f in ws.diff.files}
    out = ws.co.git("diff", "--numstat", "-z", "--no-renames", since, until, check=False)
    rows = [r.split("\t", 2) for r in out.split("\0") if r.count("\t") >= 2]
    listed = [f"{path} (+{added} -{removed})" for added, removed, path in rows if path in ours]
    if not listed:
        return ToolResult(text=f"None of this PR's files changed {label}.")
    head = f"{len(listed)} of this PR's files changed {label} (pass `path` with the same `since` for a file's diff):"
    return ToolResult(text="\n".join([head, *listed])[:MAX_RESULT_CHARS])


def make_file_diff(ws: ReviewWorkspace) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        since, label = ws.co.base_sha, "in this PR"
        if args.get("since"):
            # A commit, or `sha..head` as History's `since` readers write it.
            first = str(args["since"]).split("..")[0].strip()
            if not first:
                return err("`since` needs a commit before any `..`.")
            ref = repogit.resolve_ref(ws.co, first)
            if isinstance(ref, str):
                return err(ref.replace("`at`", "`since`"))
            since, label = ref[0], f"since {ref[1]}"
        until, until_label = ws.co.head_sha, ""
        if not repogit.is_head(args.get("at")):
            ref = repogit.resolve_ref(ws.co, args["at"])
            if isinstance(ref, str):
                return err(ref)
            until, until_label = ref[0], f" (up to {ref[1]})"
        label += until_label
        if not str(args.get("path") or "").strip():
            if args.get("since") or until_label:
                return _changed_between(ws, since, until, label)
            if not ws.diff.files:
                return ToolResult(text="This PR changes no files.")
            listed = ws.diff.changed_files_block()
            return ToolResult(
                text=f"{len(ws.diff.files)} changed files (pass `path` or `paths` for a file's diff):\n{listed}"[
                    :MAX_RESULT_CHARS
                ]
            )
        got = safe_path(ws.co.path, str(args.get("path") or ""))
        if isinstance(got, str):
            return err(got)
        context = max(0, min(int_arg(args, "context", 20), 60))
        window = repogit.parse_window(args.get("lines"))
        entry = ws.diff.file(got[1])
        # A renamed file is diffed with its old name, or git shows it as wholly new.
        paths = [p for p in (entry.old_path if entry and not args.get("since") else None, got[1]) if p]
        out = ws.co.git("diff", f"-U{context}", "-M", "--no-color", "--no-ext-diff", since, until, "--", *paths)
        if not out.strip():
            moved = next((f.path for f in ws.diff.files if f.old_path == got[1]), None)
            now = f" This PR renames it to {moved}." if moved else ""
            return ToolResult(text=f"{got[1]} has no changes {label}.{now}")
        if window is not None:
            out = hunks_within(out, window[0], window[1] if window[1] is not None else window[0])
        if ws.numbered:
            out = number_lines(out)
        offset = max(0, int_arg(args, "offset", 0))
        if offset:
            if offset >= len(out):
                return ToolResult(text=f"The diff is {len(out):,} characters: offset={offset} is past its end.")
            out = out[offset:]
        if len(out) > MAX_RESULT_CHARS:
            shown = out[:MAX_RESULT_CHARS]
            shown = shown[: shown.rfind("\n") + 1] or shown  # end on a whole line
            return ToolResult(
                text=f"{shown}\n[cut: {len(out) - len(shown):,} more characters; pass `lines` (e.g. `200-320`) for the hunks "
                f"there, offset={offset + len(shown)} to read on, or a lower `context`]",
                truncated=True,
            )
        return ToolResult(text=out)

    return ToolSpec(
        name="FileDiff",
        aliases={"file": "path", "file_path": "path"},
        also_takes=frozenset(),
        description=(
            "The PR's change to one file with more surrounding lines than the diff in your first message (default 20). "
            "Use it to see a changed function whole. With no `path` it lists the changed files. `lines` keeps only the hunks "
            "that touch those lines of the new file; `since` (a commit, such as the one reviewed before) shows what changed since then, "
            "and with no `path` lists which files did. `at` ends the diff at another revision instead of the head."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "context": {"type": "integer", "description": "0 to 60."},
                "lines": {"type": "string", "description": "Only the hunks touching these lines, e.g. `200-320`."},
                "since": {
                    "type": "string",
                    "description": "Diff from this commit to the head instead of from the base.",
                },
                "at": {"type": "string", "description": "Diff up to this revision instead of the head."},
                "offset": {"type": "integer", "description": "Read on from a cut diff: the number its footer gives."},
            },
            "required": [],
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
        return err(f"there is no check named {name!r}. Available: {listed}.")
    prefix = isolation_prefix()
    if prefix is None and ws.require_isolation:
        return err("checks are not available on this machine: the network cannot be cut off for them.")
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
            return err(f"check {name!r}: {spec.argv[0]!r} is not installed on this machine.")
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
            out, stderr = proc.communicate(timeout=spec.timeout_s)
            code = str(proc.returncode)
        except subprocess.TimeoutExpired:
            oslib.kill_group(proc)
            out, stderr = proc.communicate()
            code = f"timed out after {spec.timeout_s} s"
        except BaseException:
            # Ctrl+C (or any other exit) while waiting: the check is detached, so nothing else would stop it
            # before the scratch tree it runs in is removed.
            oslib.kill_group(proc)
            proc.communicate()
            raise
        output = (out + stderr).decode("utf-8", errors="replace")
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
    max_findings: int | None = findings.MAX_FINDINGS,
    carried: Mapping[int, dict[str, Any]] | None = None,
    threads: Mapping[str, str] | None = None,
    thread_lines: Mapping[str, int] | None = None,
    shown: Mapping[str, frozenset[int]] | None = None,
    not_shown: frozenset[str] = frozenset(),
) -> ToolSpec:
    """Keel's `Complete` ending with the review's findings and the completion gate (`findings.gate` / `followup.gate_followup`)."""
    from strataagent.review import followup

    is_followup = interdiff is not None or bool(reconcile_ids) or bool(carried)

    def check(args: dict[str, Any]) -> list[str]:
        if "findings" not in args:
            return ["`findings` is required: pass [] when the PR has nothing to report."]
        if is_followup:
            return followup.gate_followup(
                diff, interdiff, reconcile_ids, args, carried, max_findings=max_findings, threads=threads
            )
        return findings.gate(diff, args, max_findings=max_findings)

    spec = make_complete_tool(check=check)
    if is_followup:
        inner = spec.handler

        def read_first(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
            if str(args.get("status")) != "done":
                return inner(ctx, args)
            args = followup.with_kept(ctx.session, ctx.run_id, args)
            claims = followup.claimed_paths(args, threads or {}, carried or {}, thread_lines)
            if unread := followup.unread_claims(ctx.session, ctx.run_id, claims, shown or {}):
                # With whatever else is wrong, so that one refusal says all of it. `check` edits its argument, hence the copy.
                problems = [*unread, *check(copy.deepcopy(args)), followup.KEPT_NOTE]
                return ToolResult(text="Error: " + "\n- ".join(problems), is_error=True)
            return inner(ctx, args)

        spec = dataclasses.replace(spec, handler=read_first)
    if not_shown:
        spec = _read_the_rest(spec, not_shown)
    spec.parameters["properties"]["findings"] = findings.findings_schema(max_findings)
    spec.parameters["required"] = [*spec.parameters["required"], "findings"]
    if reconcile_ids or carried:
        spec.description = (
            "End the follow-up review. status='done' with `summary`, `findings` (new defects in <incremental_diff>, "
            "or [])"
        )
        if reconcile_ids:
            spec.parameters["properties"]["thread_updates"] = followup.THREAD_UPDATES_SCHEMA
            spec.description += ", `thread_updates` (one entry per thread in <threads_to_reconcile>)"
        if carried:
            spec.parameters["properties"]["carried_updates"] = followup.CARRIED_UPDATES_SCHEMA
            spec.description += ", `carried_updates` (one entry per finding in <unposted_findings>)"
        spec.description += "."
    else:
        spec.description = (
            "End the review. status='done' with `summary` (what the PR does and your overall read, two or three sentences) and "
            "`findings`, each anchored to a line of the diff (one that is not is moved to the nearest line, or to the file)."
        )
    return spec


_NOT_READ = "changed files were not in what you were shown and you have not opened them"


def _read_the_rest(spec: ToolSpec, not_shown: frozenset[str]) -> ToolSpec:
    """Ask once for the changed files the review never saw (too large for its message, or a later page of its diff). Only
    once, and not on the last turn: the review ends whatever it answers, so this can neither fail a run nor hold it."""
    from strataagent.review import followup

    inner = spec.handler

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        if str(args.get("status")) != "done":
            return inner(ctx, args)
        run = ctx.session.get(AgentRun, ctx.run_id)
        if run is None or json.loads(run.state_json or "{}").get("final_turn_steered"):
            return inner(ctx, args)
        missed = set(not_shown)
        for name, asked, text, failed in followup.calls_of(ctx.session, ctx.run_id):
            if name == "Complete" and _NOT_READ in text:
                return inner(ctx, args)
            if not failed:
                missed = {p for p in missed if not followup.sees(name, asked, text, p)}
        if not missed:
            return inner(ctx, args)
        listed = sorted(missed)
        more = f" and {len(listed) - 20} more" if len(listed) > 20 else ""
        return ToolResult(
            text=f"Error: {len(listed)} {_NOT_READ}: {', '.join(listed[:20])}{more}. Read them (FileDiff or ReadFile), then call "
            "Complete again. If you mean to finish without them, call it again as it is and say so in `summary`.",
            is_error=True,
        )

    return dataclasses.replace(spec, handler=handle)


def make_report_findings(diff: ReviewDiff, *, max_findings: int | None = None) -> ToolSpec:
    """`ReportFindings`: record a few findings now, each with a ref, so a long review is not one giant `Complete` (review/reported.py)."""
    from strataagent.review import reported

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        text, refused = reported.report(ctx.session, ctx.run_id, diff, args, max_findings=max_findings)
        return ToolResult(text=text, is_error=refused)

    return ToolSpec(
        name="ReportFindings",
        description=(
            f"Record findings as soon as you are sure of them: up to {reported.BATCH_MAX} in one call, so a large review takes a few calls, not one "
            "for each finding. Each is checked on its own (anchored to a line of the diff, not a repeat) and given a ref (F1, F2, ...); the answer lists "
            "the refs held so far, so you know what is already reported and need not repeat it. `withdraw` takes refs to drop. Findings recorded are "
            "kept even if the review is cut short. End with Complete(status='done', summary, findings=[]): findings you pass there are added."
        ),
        parameters={
            "type": "object",
            "properties": {
                "findings": {
                    **findings.findings_schema(max_findings),
                    "description": f"Up to {reported.BATCH_MAX} findings to record now.",
                },
                "withdraw": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Refs of recorded findings to drop.",
                },
            },
        },
        handler=handle,
        read_only=False,
    )


def review_tools(
    ws: ReviewWorkspace,
    *,
    interdiff: ReviewDiff | None = None,
    reconcile_ids: tuple[str, ...] = (),
    max_findings: int | None = findings.MAX_FINDINGS,
    carried: Mapping[int, dict[str, Any]] | None = None,
    pictures: bool = False,
    others: siblings.Siblings | None = None,
    threads: Mapping[str, str] | None = None,
    thread_lines: Mapping[str, int] | None = None,
    shown: Mapping[str, frozenset[int]] | None = None,
    not_shown: frozenset[str] = frozenset(),
) -> list[ToolSpec]:
    """`pictures`: the reviewer's model takes images, so ReadFile and FileDiff show them. `others`: the owner's other repositories,
    which the reading tools take with `repo`."""
    read, diff = make_read_file(ws), make_file_diff(ws)
    if pictures:
        read = images.with_pictures(read, ws, compare=False, says=images.READ_SAYS)
        diff = images.with_pictures(diff, ws, compare=True, says=images.DIFF_SAYS)
    reading = [read, make_grep(ws), make_definition(ws), make_outline(ws), make_list_files(ws)]
    if others is not None:
        reading = [siblings.with_repo(t, others) for t in reading]
    tools = batching.batch_tools([*reading, repogit.make_history(ws), diff])
    tools.append(make_query(ws))  # offered to the share of reviews that draws it (review/shares.py)
    # Everything so far only reads the checkout. Set here, after the wrappers, which build new specs.
    tools = [dataclasses.replace(t, note_repeats=True) for t in tools]
    if ws.checks:
        tools.append(make_run_check(ws))
    tools.append(
        make_review_complete(
            ws.diff,
            interdiff=interdiff,
            reconcile_ids=reconcile_ids,
            carried=carried,
            max_findings=max_findings,
            threads=threads,
            thread_lines=thread_lines,
            shown=shown,
            not_shown=not_shown,
        )
    )
    return tools
