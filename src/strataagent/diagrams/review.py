"""The diagram judge as a reviewer: a change to a drawing is read the way a code review reads a diff.

The pairwise judge (`judge.py`) is shown two PNGs and nothing else, so a small real edit (a font size, one arrow removed, a
corner nudged) is invisible to it and comes back `same` or, because the two orders disagree, `unverified`. The SVG is the code
and the drawing is what it does, so the reviewer is given what a code reviewer has: the approved and the candidate source, the
diff between them (per element and as lines), what the code checks measured on each, both renders at normal size and again at
high resolution, and tools to look further: `Read` and `Grep` the source, `InspectXml` an element, `InspectImage` any crop of a
high-resolution render. It answers through `Complete` with the same shape of verdict the pairwise judge gives (`Judgement`), so
the harness keeps or reverts in the same way. One run, no swapped order: nothing here is a position to be biased by.

The reviewer is read-only and never ends the author's run; a verdict that does not parse is asked for once more."""

import difflib
import json
import xml.etree.ElementTree as ET
from typing import Any, cast

from strata_python.svg import render

from strataagent import engine, llm
from strataagent.builtins import (
    make_grep_tool,
    make_inspect_image_tool,
    make_inspect_xml_tool,
    make_read_tool,
)
from strataagent.diagrams import checks, harness, judge, svgsource
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun
from strataagent.redraw.judge import JudgeFailed, Judgement, ground
from strataagent.tools import ToolContext, ToolGroup, make_complete_tool

REVIEW_TEMPLATE = judge.REVIEW_TEMPLATE
MAX_TURNS = 10
MAX_COST_USD = 0.75
HI_RES_SIDE = 2400  # the long side of the high-resolution renders, at most
SUMMARY_CHARS = 6000
PER_ELEMENT_CHARS = 500

REVIEW_PROMPT = """You review a change to a drawing, the way a code review reviews a diff. The drawing is an SVG: the source is the
code, the render is what it does. An author changed the APPROVED drawing into the CANDIDATE. You decide whether the candidate is
better, the same or worse than the approved one against the list of what the picture has to get right, and whether the candidate is
already good enough to stop.

You are given: the list; the element-by-element diff and what the code checks measured on each drawing (positions, which relations
hold, which problems remain: these are measurements, not opinions); both renders; and artifact refs you can open. Tools: `Read` and
`Grep` open the source or the full diff by ref; `InspectXml` looks into an element; `InspectImage` shows any crop (`region`) of a
high-resolution render, so look closely at what the diff says changed rather than judging the whole picture by eye. Trust a
measurement over how a render looks; look at the render for what no measurement covers (does it read as what it is meant to be,
is it clean, are labels readable).

Rules for the verdict:
- "better": the candidate meets a line of the list that the approved drawing did not, or fixes a defect without breaking anything.
  "worse": it breaks a line the approved drawing met, or adds something the list does not ask for that spoils it. "same": the diff
  changes nothing the list cares about. A small real change that is right (a size, a colour, a position that now satisfies the
  list) is "better", even when it is hard to see.
- Every complaint must rest on a line of the list. Copy that line (or a clear part of it) word for word into "citation". A thing that
  would only be nicer, a detail nobody asked for, or something the list does not mention is not a complaint: if you cannot copy a
  line that is broken, good_enough is "yes" and worst_part and citation are empty strings. Do not ask for an element, an arrow or a
  label the list does not name; the list is the whole specification.
- good_enough is "yes" when every line of the list is met in the candidate and nothing large is wrong.
- worst_element is the id of the shape most at fault, or an empty string.

Finish by calling Complete with status "done" and, as the summary, one JSON object and nothing else:
{"verdict": "better" | "same" | "worse", "good_enough": "yes" | "no", "worst_part": "the line of the list it breaks and how, or empty", "worst_element": "shape id or empty", "citation": "the line copied from the list, or empty", "reason": "what you saw in the diff and the render, in two sentences at most"}"""


def parse_review(text: str) -> dict[str, Any]:
    """The verdict object in a reviewer's summary (a code fence or a sentence around it is tolerated)."""
    start, end = text.find("{"), text.rfind("}")
    try:
        raw: Any = json.loads(text[start : end + 1]) if start >= 0 else None
    except json.JSONDecodeError:
        raw = None
    if not isinstance(raw, dict):
        raise ValueError("the answer holds no JSON object")
    data = cast(dict[str, Any], raw)
    if data.get("verdict") not in ("better", "same", "worse") or data.get("good_enough") not in ("yes", "no"):
        raise ValueError('the answer needs verdict "better", "same" or "worse" and good_enough "yes" or "no"')
    if not str(data.get("reason") or "").strip() or not isinstance(data.get("worst_part", ""), str):
        raise ValueError("the answer needs a reason in words, and worst_part as text")
    return data


def _pretty(source: str) -> list[str]:
    """The source one element to a line pair, indented, so a line diff shows which element changed."""
    try:
        root = svgsource.parse(source)
    except ValueError:
        return source.splitlines()
    ET.indent(root, space=" ")
    return ET.tostring(root, encoding="unicode").splitlines()


def _by_id(source: str) -> dict[str, str]:
    try:
        root = svgsource.parse(source)
    except ValueError:
        return {}
    return {el.get("id", ""): svgsource.dump(el) for el in root.iter() if el.get("id")}


def line_diff(approved: str, candidate: str) -> str:
    """A unified diff of the two sources, one element to a line."""
    return "\n".join(
        difflib.unified_diff(_pretty(approved), _pretty(candidate), "approved.svg", "candidate.svg", lineterm="", n=2)
    )


def element_changes(approved: str, candidate: str) -> str:
    """What changed, per element id: added, removed, or changed with its source before and after (each cut short)."""
    before, after = _by_id(approved), _by_id(candidate)

    def cut(text: str) -> str:
        return text if len(text) <= PER_ELEMENT_CHARS else text[:PER_ELEMENT_CHARS] + " ..."

    lines: list[str] = []
    for i in sorted(after.keys() - before.keys()):
        lines.append(f"+ added {i}: {cut(after[i])}")
    for i in sorted(before.keys() - after.keys()):
        lines.append(f"- removed {i}: {cut(before[i])}")
    for i in sorted(k for k in before.keys() & after.keys() if before[k] != after[k]):
        lines.append(f"~ changed {i}:\n    was {cut(before[i])}\n    now {cut(after[i])}")
    text = "\n".join(lines) or "(no element with an id changed; see the line diff)"
    return text if len(text) <= SUMMARY_CHARS else text[:SUMMARY_CHARS] + "\n... (more in the full diff)"


def measurements(report: checks.CheckReport, brief: DiagramBrief) -> str:
    """What the code checks found on one drawing, as lines a reviewer can quote."""
    lines = [
        f"code problems: {len(report.problems)}" + ("" if not report.problems else " - " + "; ".join(report.problems))
    ]
    if report.warnings:
        lines.append("warnings: " + "; ".join(report.warnings))
    if report.relations:
        lines.append(
            "relations: " + "; ".join(f"{r.sentence} {'HOLDS' if r.holds else 'BROKEN'}" for r in report.relations)
        )
    wanted = [e.id for e in brief.elements]
    boxes = [f"{i} at ({b[0]:.0f},{b[1]:.0f})-({b[2]:.0f},{b[3]:.0f})" for i in wanted if (b := report.boxes.get(i))]
    if boxes:
        lines.append("boxes: " + "; ".join(boxes[:60]))
    if report.missing:
        lines.append("missing elements: " + ", ".join(report.missing))
    return "\n".join(lines)


def _hi_res(source: str, brief: DiagramBrief, font_files: list[str]) -> bytes:
    scale = max(1, min(4, HI_RES_SIDE // max(brief.width, brief.height, 1)))
    return render.render_svg_to_png(
        source, width=brief.width * scale, height=brief.height * scale, font_files=font_files
    )


def review_tools() -> ToolGroup:
    """The reviewer's tools: read-only, and the ending."""
    return ToolGroup(
        [
            make_read_tool(),
            make_grep_tool(),
            make_inspect_xml_tool(),
            make_inspect_image_tool(),
            make_complete_tool(),
        ]
    )


def review_step(
    ctx: ToolContext,
    *,
    brief: DiagramBrief,
    approved: str,
    candidate: str,
    approved_report: checks.CheckReport,
    candidate_report: checks.CheckReport,
    approved_png: bytes,
    candidate_png: bytes,
    font_files: list[str],
    model: str,
    client: llm.LlmClient,
    cite: bool = True,
    repeat_note: str = "",
) -> Judgement:
    """Review `candidate` against `approved`; raises `JudgeFailed` when no verdict could be had (nothing is then decided)."""
    store = harness.store_artifact
    approved_ref = store(ctx, approved.encode(), kind="diagram_svg", media_type="image/svg+xml")
    candidate_ref = store(ctx, candidate.encode(), kind="diagram_svg", media_type="image/svg+xml")
    diff_ref = store(ctx, line_diff(approved, candidate).encode(), kind="diagram_diff", media_type="text/plain")
    try:
        approved_hi = store(ctx, _hi_res(approved, brief, font_files), kind="diagram_render", media_type="image/png")
        candidate_hi = store(ctx, _hi_res(candidate, brief, font_files), kind="diagram_render", media_type="image/png")
    except ValueError as e:  # a drawing that cannot be rendered large is not a reason to judge nothing
        raise JudgeFailed(f"the high-resolution render failed: {e}") from e
    approved_ref_png = store(ctx, approved_png, kind="diagram_render", media_type="image/png")
    candidate_ref_png = store(ctx, candidate_png, kind="diagram_render", media_type="image/png")
    criteria = "\n".join(f"- {c}" for c in brief.rubric())
    task = (
        f"{brief.context()}\n\nWhat the picture has to get right:\n{criteria}\n\n"
        "Image 1 is the APPROVED drawing, image 2 is the CANDIDATE (normal size).\n\n"
        f"What changed, element by element:\n{element_changes(approved, candidate)}\n\n"
        f"Measured on the APPROVED drawing:\n{measurements(approved_report, brief)}\n\n"
        f"Measured on the CANDIDATE:\n{measurements(candidate_report, brief)}\n\n"
        "Artifacts you can open (Read, Grep, InspectXml for the source and diff; InspectImage with a `region` for a crop of a "
        "high-resolution render):\n"
        f"- approved source: artifact://{approved_ref.sha256}\n- candidate source: artifact://{candidate_ref.sha256}\n"
        f"- line diff: artifact://{diff_ref.sha256}\n"
        f"- approved render, high resolution: artifact://{approved_hi.sha256}\n"
        f"- candidate render, high resolution: artifact://{candidate_hi.sha256}\n"
    )
    if repeat_note:
        task += "\n" + repeat_note
    spec = engine.RunSpec(
        template_name=REVIEW_TEMPLATE,
        system_prompt=REVIEW_PROMPT,
        model=model,
        priority="high",
        initial_user_message=task,
        initial_image_refs=[approved_ref_png.sha256, candidate_ref_png.sha256],
        max_tokens=8000,
        budgets=engine.RunBudgets(max_turns=MAX_TURNS, max_cost_usd=MAX_COST_USD),
    )
    cost, problem = 0.0, "no answer"
    run_ids: list[int] = []
    for _attempt in range(2):
        child = engine.create_run(ctx.session, spec, parent_run_id=ctx.run_id)
        run_ids.append(child.id)
        finished = engine.drive_or_yield(
            ctx.session, child.id, llm_client=client, tools=review_tools(), artifact_root=ctx.artifact_root
        )
        row: AgentRun = finished or ctx.session.get_one(AgentRun, child.id)
        cost += row.cost_usd
        outcome = cast(dict[str, Any], json.loads(row.outcome_json or "{}"))
        if row.status != "done":
            raise JudgeFailed(str(outcome.get("error") or f"the reviewer run ended {row.status}"))
        try:
            data = parse_review(str(outcome.get("summary") or ""))
        except ValueError as e:
            problem = str(e)
            continue
        if cite:  # a complaint that cites no line of the list is dropped, as for the pairwise judge
            data = ground(data, brief.rubric())
        return Judgement(
            verdict=data["verdict"],
            done=data["good_enough"],
            worst_part=str(data.get("worst_part") or ""),
            worst_element=str(data.get("worst_element") or ""),
            reason=str(data.get("reason") or ""),
            citation=str(data.get("citation") or ""),
            ungrounded=str(data.get("ungrounded") or ""),
            cost_usd=round(cost, 6),
            child_run_ids=run_ids,
        )
    raise JudgeFailed(problem)
