"""More than one reviewer on a pull request: pooling what several passes found, choosing what survives a cap, and the briefs of a second look
and an appeal (agent-design `data/hypotheses/HYP-REVIEW-REPEATED-DISCOVERY.yaml`, `HYP-REVIEW-COVERAGE-PROMPT.yaml`, `HYP-REVIEW-APPEAL.yaml`,
`HYP-REVIEW-LARGE-REGROUP.yaml`).

Every finding of every pass is kept as a *candidate* with where it came from, before anything is dropped, so a run can be replayed at another
cap or with another merge without new model calls. Dropping is the job of `regroup`, and it says what it dropped."""

import json
import re
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from strataagent.review.findings import Finding, parse_findings
from strataagent.tools import ToolContext, ToolResult, ToolSpec

NEAR = 3
SEVERITY = {"blocker": 0, "major": 1, "minor": 2}
CONFIDENCE = {"low": 0, "medium": 1, "high": 2}
READ_TOOLS = ("ReadFile", "Outline", "FileDiff")
_HEADER = re.compile(r"^(\S+?):(\d+)$")


# --- what a pass opened -----------------------------------------------------------------------------------------------------------------


def reads_path(workdir: str | Path) -> Path:
    """The tool log of a review's passes: beside the checkout, so a restarted worker still has it, and outside the tree the tools read."""
    return Path(f"{workdir}.reads.jsonl")


def logged(tools: list[ToolSpec], workdir: str | Path, stage: str) -> list[ToolSpec]:
    """The same tools, each call appended to the log: the files a pass opened (`ReadFile`, `Outline`, `FileDiff`, and the files `Definition`
    showed lines of) and the pages it fetched. Seeing a hunk in the opening message is not opening the file, and is not logged."""
    path = reads_path(workdir)

    def wrap(spec: ToolSpec) -> ToolSpec:
        inner = spec.handler

        def handler(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
            result = inner(ctx, args)
            row: dict[str, Any] = {"stage": stage, "tool": spec.name, "error": result.is_error}
            if spec.name in READ_TOOLS and not result.is_error:
                names = [args.get("path"), *(args.get("paths") or [])]
                row["paths"] = [str(n) for n in names if isinstance(n, str) and n]
            elif spec.name == "Definition" and not result.is_error:
                row["paths"] = sorted(
                    {m.group(1) for ln in result.text.split("\n") if (m := _HEADER.match(ln.strip()))}
                )
            elif spec.name == "DiffPage" and not result.is_error:
                row["page"] = args.get("page")
            else:
                row = {}
            if row:
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row) + "\n")
            return result

        return ToolSpec(
            name=spec.name,
            description=spec.description,
            parameters=spec.parameters,
            handler=handler,
            use=spec.use,
            aliases=spec.aliases,
            read_only=spec.read_only,
            no_spill=spec.no_spill,
            follows_mcp_tasks=spec.follows_mcp_tasks,
            allow_on_final_turn=spec.allow_on_final_turn,
            admission=spec.admission,
        )

    return [wrap(t) for t in tools]


def read_log(workdir: str | Path, stages: list[str] | None = None) -> tuple[set[str], set[int]]:
    """(files opened, pages fetched) by the given stages (all of them when None)."""
    files: set[str] = set()
    pages: set[int] = set()
    p = reads_path(workdir)
    if not p.exists():
        return files, pages
    for line in p.read_text(encoding="utf-8").split("\n"):
        if not line.strip():
            continue
        row = json.loads(line)
        if stages is not None and row.get("stage") not in stages:
            continue
        files.update(row.get("paths") or [])
        if isinstance(row.get("page"), int):
            pages.add(row["page"])
    return files, pages


# --- candidates -------------------------------------------------------------------------------------------------------------------------


def candidates_of(stages: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    """Every finding of every finished stage, in stage order, each with its stage and its position. Nothing is dropped here."""
    out: list[dict[str, Any]] = []
    for stage, outcome in stages:
        found, _ = parse_findings(outcome.get("findings"))
        for i, f in enumerate(found):
            out.append({"id": len(out), "stage": stage, "rank": i, "finding": f.model_dump(mode="json")})
    return out


def _f(c: dict[str, Any]) -> Finding:
    return Finding.model_validate(c["finding"])


def _postable(c: dict[str, Any]) -> bool:
    """The post stage holds a low-confidence finding back unless it is a blocker, so it does not count against a cap."""
    f = c["finding"]
    return CONFIDENCE[f["confidence"]] >= CONFIDENCE["medium"] or f["severity"] == "blocker"


def proximity_groups(cands: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Candidates in the same file within `NEAR` lines of the group's first line, in order: one point reported twice by two passes."""
    groups: list[list[dict[str, Any]]] = []
    by_file: dict[str, list[list[dict[str, Any]]]] = defaultdict(list)
    for c in cands:
        f = c["finding"]
        for g in by_file[f["path"]]:
            if abs(g[0]["finding"]["line"] - f["line"]) <= NEAR:
                g.append(c)
                break
        else:
            g = [c]
            by_file[f["path"]].append(g)
            groups.append(g)
    return groups


def _best(group: list[dict[str, Any]]) -> dict[str, Any]:
    return min(
        group, key=lambda c: (SEVERITY[c["finding"]["severity"]], -CONFIDENCE[c["finding"]["confidence"]], c["id"])
    )


def regroup(
    cands: list[dict[str, Any]],
    policy: str,
    cap: int | None,
    clusters: list[list[int]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The findings that survive, and what was dropped.

    - `chunk`: the postable candidates in stage order, the first `cap` of them (what a reviewer per chunk concatenated would give);
    - `proximity`: candidates in one file within three lines are one point, kept once with the strongest wording; points seen by more stages
      first, then by severity;
    - `contract`: the same, after merging the candidates the model's `clusters` (lists of candidate ids) say report one broken contract
      with one trigger and one effect, even across files.
    `cap` None keeps every survivor (the post stage applies its own limit)."""
    pool = [c for c in cands if _postable(c)]
    info: dict[str, Any] = {
        "candidates": len(cands),
        "postable": len(pool),
        "policy": policy,
        "merged_away": 0,
        "dropped_by_cap": 0,
    }
    if policy == "chunk":
        kept = pool if cap is None else pool[:cap]
        info["dropped_by_cap"] = len(pool) - len(kept)
        return [c["finding"] for c in kept], info
    groups = proximity_groups(pool)
    if policy == "contract" and clusters:
        pos: dict[int, int] = {}
        for gi, g in enumerate(groups):
            for c in g:
                pos[c["id"]] = gi
        parent = list(range(len(groups)))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for cl in clusters:
            gis = sorted({pos[i] for i in cl if i in pos})
            for gi in gis[1:]:
                parent[find(gi)] = find(gis[0])
        merged: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for gi, g in enumerate(groups):
            merged[find(gi)].extend(g)
        groups = [sorted(g, key=lambda c: c["id"]) for _, g in sorted(merged.items())]
    info["merged_away"] = len(pool) - len(groups)

    def key(g: list[dict[str, Any]]) -> tuple[int, int, int]:
        best = _best(g)
        return (-len({c["stage"] for c in g}), SEVERITY[best["finding"]["severity"]], best["id"])

    ranked = sorted(groups, key=key)
    kept_groups = ranked if cap is None else ranked[:cap]
    info["dropped_by_cap"] = len(ranked) - len(kept_groups)
    out: list[dict[str, Any]] = []
    for g in kept_groups:
        best = _best(g)
        row = dict(best["finding"])
        out.append(row)
    return out, info


def cluster_brief(cands: list[dict[str, Any]], limit: int = 120) -> str:
    """The list a model reads to say which candidates are one defect."""
    rows = []
    for c in cands[:limit]:
        f = c["finding"]
        rows.append(
            f"[{c['id']}] {f['path']}:{f['line']} ({f['severity']}, from {c['stage']}) {f['title']}\n    {' '.join(f['body'].split())[:320]}"
        )
    more = f"\n[{len(cands) - limit} more candidates not shown]" if len(cands) > limit else ""
    return "\n".join(rows) + more


CLUSTER_PROMPT = """You merge duplicate findings from several reviewers of one pull request. Each candidate says what is wrong, where, and why.
Two candidates are the SAME finding only when they report the same defect: the same broken contract or flaw, reached by the same triggering
input or situation, with the same failure effect, even if they sit in different files or on different lines (for example the definition that
changed and the caller that now breaks). Two candidates that are near each other but report different defects are NOT the same, and neither
are two different defects of one kind. Do not judge whether a finding is right. Finish with Complete(status="done", summary, clusters) where
`clusters` is a list of lists of candidate ids; list only groups of two or more, and use an id once."""


def cluster_args_ok(args: dict[str, Any], ids: set[int]) -> list[str]:
    cl = args.get("clusters")
    if not isinstance(cl, list):
        return ["`clusters` must be a list of lists of candidate ids (an empty list when nothing repeats)."]
    problems: list[str] = []
    seen: set[int] = set()
    for group in cl:
        if not isinstance(group, list) or not all(isinstance(i, int) for i in group):
            problems.append("each cluster must be a list of integer ids.")
            continue
        for i in group:
            if i not in ids:
                problems.append(f"id {i} is not a candidate.")
            if i in seen:
                problems.append(f"id {i} is in two clusters.")
            seen.add(i)
    return problems


def pool_with(
    pass_outcomes: list[tuple[str, dict[str, Any]]], cap: int | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """The candidates of the given passes, the survivors after pooling by proximity, and the regroup report."""
    cands = candidates_of(pass_outcomes)
    kept, info = regroup(cands, "proximity", cap)
    return cands, kept, info


SECOND_GENERIC = """<second_look>
You finished a first pass over this pull request; what it reported is in <first_pass>. Take a second, independent look at the whole change with fresh
eyes and report only defects that are NOT already in <first_pass> (a different point, or a different line of a related one). Use the same standards
and the same ending as before. If you find nothing new, finish with no findings.
</second_look>"""


def second_look_brief(kind: str, first_findings: list[dict[str, Any]], summary: str, unopened: list[str]) -> str:
    """The second look's addition to the opening message. `coverage` names the changed files the first pass never opened; with none to name it is
    the generic look in both arms, so the two differ only where there was something to name."""
    first = "\n".join(f"- {f['path']}:{f['line']} {f['title']}" for f in first_findings) or "(no findings)"
    block = f"<first_pass>\nsummary: {summary[:600]}\nfindings:\n{first}\n</first_pass>\n"
    if kind == "coverage" and unopened:
        listed = "\n".join(f"- {p}" for p in unopened[:60])
        extra = f"\n[{len(unopened) - 60} more]" if len(unopened) > 60 else ""
        return block + (
            "<second_look>\nYou finished a first pass over this pull request; what it reported is in <first_pass>. These changed files were NOT opened during that pass "
            "(their hunks were only seen in the diff): the second look starts with them. Open each one, read it and what it calls, and review it with the same standards "
            "as the rest. Report only defects that are NOT already in <first_pass>. If you find nothing new, finish with no findings.\n"
            f"<unopened_files>\n{listed}{extra}\n</unopened_files>\n</second_look>"
        )
    return block + SECOND_GENERIC


APPEAL = """<appeal>
A first pass over this pull request found the candidates in <dropped_candidates>. Each was held back for low confidence. You are the second opinion: decide, for
each, whether the code supports it. Open the code it names (and what it calls) and check the claim. RESTORE a candidate only when you can point to code that makes it
true; report it in `findings` with confidence medium or high and say what you read. Leave out one the code contradicts, one that rests on a guess about code you could
not find, and one that is not a defect. What was kept is in <kept_findings>; do not repeat it. If none can be restored, finish with no findings.
</appeal>"""


def appeal_brief(dropped: list[dict[str, Any]], kept: list[dict[str, Any]]) -> str:
    rows = []
    for i, f in enumerate(dropped, start=1):
        rows.append(
            f"[{i}] {f['path']}:{f['line']} ({f['severity']}, {f['confidence']} confidence) {f['title']}\n    {' '.join(f['body'].split())[:500]}\n    evidence given: {' '.join(f['evidence'].split())[:300]}"
        )
    k = "\n".join(f"- {f['path']}:{f['line']} {f['title']}" for f in kept) or "(none)"
    return (
        f"{APPEAL}\n<dropped_candidates>\n"
        + "\n".join(rows)
        + f"\n</dropped_candidates>\n<kept_findings>\n{k}\n</kept_findings>"
    )


def unopened_files(changed: list[str], opened: set[str], elided: set[str]) -> list[str]:
    """Changed files with hunks that no tool call of the first pass opened. Inline diff coverage does not count as opening."""
    return [p for p in changed if p not in opened and p not in elided]


Builder = Callable[[dict[str, Any]], str]
