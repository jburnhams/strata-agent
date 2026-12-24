"""The Diagram (SVG) kind: a diagram drawn from a written brief, as an SVG document.

The same task as the svg arm of the diagram task (`strataagent.diagrams.svg_harness`) in its plainest profile
(`direct_xml`: write the document or patch it, look at the picture, the code checks, one judge), as a kind of the
authoring engine in keep-revert mode. The brief is the diagram task's `DiagramBrief`; the artifact is `{"svg": text}`; a
patch is exact replacements (`svgsource.patch`). The code checks are the task's own (`svgsource.check_source`: palette,
words, labels, text layout, universal findings, every element and relation), the judge is the task's own reviewing
judge (`diagrams.review.review_step`: a read-only child run with both sources, the diff, the code's measurements, both renders
and tools to look closer; chosen over the pairwise judge on the eval of 2026-12-19, which wasted about 20% of judgements as
`unverified`). Not carried over, on the evidence of the earlier evals (inspect tools worse; layout-first, specialist and
SVGThinker starts no better than the agent alone; the code-mode profile no better than plain XML at the same cost): the
part-wise tools, code mode, the profile ladder, section sub-agents and the specialist drawing model."""

import json
import logging
import re
from collections.abc import Mapping
from typing import Any, cast

from sqlalchemy import select
from strata_python.svg import SvgValidationError, render

from strataagent import llm, settings
from strataagent.authoring.kind import Kind, Reader, ReaderContext, Verdict, no_hiding, register
from strataagent.authoring.svg_tools import raw_svg_tools
from strataagent.diagrams import checks, critic, fonts, harness, judge, looks, review, svgsource
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import Artifact, RunEvent
from strataagent.redraw.judge import settles

log = logging.getLogger(__name__)
MAX_JUDGEMENTS = harness.MAX_JUDGEMENTS
_GROUND = re.compile(r"<(?:\w+:)?rect\b[^>]*\bdata-bg=\"1\"[^>]*/>")

SYSTEM_PROMPT = """You draw a diagram from a written brief by writing SVG, so it is clean and exact: clear shapes and readable
labels, in flat colours unless the brief's look asks for shading (then its guidelines are part of the job: draw them from the
first `write`, as extra `<id>__<part>` shapes). The brief says what is in it (each element has an id), where things sit, which colours and which words you
may use, and the requirements you will be accounted for. You do not grade your own work: `check` runs the code checks and
`judge` asks a second model, which looks at the picture; `Complete` refuses until the judge has said the approved drawing is
good enough to stop and the code checks of that drawing find nothing.

How to work. Turns are limited, so write early and do several things in one turn.
1. `write` the diagram: the artifact is {"svg": "<svg ...>...</svg>"}, the whole document. Each element of the brief is a shape
   (or a `<g>`) whose `id` is exactly the brief's element id; extra shapes of one element are `<id>__<part>` (`hen__wing`), and
   the position checks measure them as one box. Use only these tags: rect circle ellipse line polyline polygon path text tspan g
   defs use clipPath and gradients. No style element, no images, no scripts. Coordinates are pixels, origin top-left; the
   picture's size, background and font are already set. Draw the sizes and places the brief asks for, with clear space between
   things. Labels are `<text>` with `x`, `y` (the baseline), `font-size` and `text-anchor` and only the listed words. Colours are
   hex, from the palette if it has one.
2. Look at the picture each change returns, and read `code_problems`: code measures the drawing against the brief (every element
   and label present, positions, palette, text layout) and says exactly what is wrong. Fix what it lists.
3. Change what is wrong with `edit` (exact replacements of text found once; each change is checked, and one that drops a brief
   element or breaks the rules above is refused).
4. When `check` finds nothing, call `judge`: a second model decides whether the drawing is now closer to meeting the requirements
   than the last approved one. If not, the harness puts the approved drawing back, so try something different. It says which
   requirement and which shape need work most, and whether the approved drawing is good enough to stop.
   With a drawn look, `judge` also passes on an art director's faults and a CLIP likeness score: fix the major points first, in
   one `write` or several edits, then judge again. A point that would break a requirement is not to be taken.
   Until then keep going while turns remain: a run that stops as blocked gives no picture at all, so when a change is judged
   worse, try a different one and judge again rather than giving up.
5. As soon as `judge` says good enough to stop and `check` finds nothing, call `Complete`; do not polish further. Account for
   every requirement with the evidence you saw, using its text exactly as given."""


def _brief(brief: Mapping[str, Any]) -> DiagramBrief:
    return DiagramBrief.model_validate({k: v for k, v in brief.items() if not k.startswith("_")})


def _fonts(b: DiagramBrief) -> list[str]:
    """The font files the brief's labels are drawn and measured in (the bundled family, or the configured file)."""
    return fonts.font_files_for(b.font_family, None, settings.diagram_font())


def diagram_brief(brief: Mapping[str, Any]) -> DiagramBrief:
    """Decode a persisted artifact brief using the diagram task's schema."""
    return _brief(brief)


def font_files_for(brief: DiagramBrief) -> list[str]:
    """Font files for a decoded brief using the normal diagram settings."""
    return _fonts(brief)


def font_files_for_brief(brief: Mapping[str, Any]) -> list[str]:
    """Resolve per-run font overrides without exposing private runner metadata to the author."""
    raw = brief.get("_font_files")
    if raw is not None:
        if not isinstance(raw, list):
            raise ValueError("_font_files must be a list of font paths.")
        values = cast(list[Any], raw)
        if not all(isinstance(f, str) for f in values):
            raise ValueError("_font_files must be a list of font paths.")
        return list(cast(list[str], values))
    return _fonts(_brief(brief))


def _svg(artifact: Any) -> str:
    return str(cast(dict[str, Any], artifact).get("svg", ""))


def criteria_for(brief: Mapping[str, Any]) -> list[str]:
    return _brief(brief).criteria()


def shape_problems(artifact: Any) -> list[str]:
    svg: Any = cast(dict[str, Any], artifact).get("svg") if isinstance(artifact, dict) else None
    return [] if isinstance(svg, str) and svg.strip() else ['the artifact is an object {"svg": "<the whole document>"}']


def canonical(artifact: Any) -> str:
    return _svg(artifact)


def apply_patch(brief: Mapping[str, Any], artifact: Any, patch: dict[str, Any]) -> tuple[Any, list[str]]:
    raw = patch.get("edits")
    if not isinstance(raw, list) or not raw:
        return artifact, ["pass 'edits': a list of {old, new}"]
    try:
        edits = [
            (str(cast(dict[str, Any], e).get("old", "")), str(cast(dict[str, Any], e).get("new", "")))
            for e in cast(list[Any], raw)
        ]
        return {"svg": svgsource.patch(_svg(artifact), edits)}, []
    except ValueError as e:
        return artifact, [str(e)]


def code_checks(brief: Mapping[str, Any], artifact: Any) -> list[tuple[str, str]]:
    b = _brief(brief)
    svg = _svg(artifact)
    try:
        text, root = svgsource.normalise(svg, b)
    except ValueError as e:
        return [("svg", str(e))]
    out = [("svg", p) for p in svgsource.refusals(root, text, b)]
    if out:
        return out
    try:
        report = svgsource.check_source(text, b, font_files_for_brief(brief))
    except (ValueError, SvgValidationError) as e:
        return [("svg", str(e))]
    return [("brief", p) for p in report.problems]


def render_png(brief: Mapping[str, Any], artifact: Any) -> tuple[bytes, str]:
    b = _brief(brief)
    text, _root = svgsource.normalise(_svg(artifact), b)
    return render.render_svg_to_png(
        text, width=b.width, height=b.height, font_files=font_files_for_brief(brief)
    ), "image/png"


def _png(brief: DiagramBrief, svg: str, font_files: list[str]) -> bytes:
    text, _root = svgsource.normalise(svg, brief)
    return render.render_svg_to_png(text, width=brief.width, height=brief.height, font_files=font_files)


def judge_reader(brief: Mapping[str, Any], artifact: Any, model: str, approved: Any, rc: ReaderContext) -> Verdict:
    """The task's reviewing judge on the working drawing against the approved one (the blank drawing before any): a read-only
    child run with both sources, the diff, what the code measured on each, both renders and tools to look closer (it left 0 of 47
    judgements unverified where the pairwise judge, shown two PNGs, left 13 of 65: eval 2026-12-19). A position that held in the
    approved drawing and no longer does is a regression a number can see: no judge is asked."""
    b = _brief(brief)
    now = _svg(artifact)
    before = _svg(approved) if approved is not None else svgsource.empty_source(b)
    files = font_files_for_brief(brief)
    try:
        now_text, _ = svgsource.normalise(now, b)
        before_text, _ = svgsource.normalise(before, b)
        now_report = svgsource.check_source(now_text, b, files)
        before_report = svgsource.check_source(before_text, b, files)
        candidate, previous = _png(b, now, files), _png(b, before, files)
    except (ValueError, SvgValidationError) as e:
        raise ValueError(str(e)) from e
    broken = (
        sorted(
            {r.sentence for r in before_report.relations if r.holds}
            - {r.sentence for r in now_report.relations if r.holds}
        )
        if approved is not None
        else []
    )
    if broken:
        return {
            "verdict": "reverted",
            "done": "no",
            "reason": "Your step broke a position the approved drawing had right: " + "; ".join(broken) + ".",
        }
    look = looks.resolve(b.look) if b.look else None
    if brief.get("_single"):  # a redraw after a low grade: one draft, nothing left to compare it with
        return {"verdict": "better", "done": "yes"}
    if (grader := brief.get("_grade")) and rc.client is not None:
        return _grade(b, rc, candidate, str(grader))
    if look is not None and look.critic and rc.client is not None:
        loose = _loose(b, now_text, now_report, files)
        earlier = previous if approved is not None else None
        return _art_director(b, rc, look, _parts(b, now_report), loose, candidate, earlier, model, now_text)
    try:
        v = review.review_step(
            rc.tool,
            brief=b,
            approved=before_text,
            candidate=now_text,
            approved_report=before_report,
            candidate_report=now_report,
            approved_png=previous,
            candidate_png=candidate,
            font_files=files,
            model=model,
            client=cast(llm.LlmClient, rc.client),
            repeat_note=judge.RECONSIDER.format(finding=rc.previous_finding) if rc.previous_finding else "",
        )
    except judge.JudgeFailed as e:
        raise RuntimeError(f"the judge could not run: {e}") from e
    kept = v.verdict == "better"
    return {
        "verdict": v.verdict,
        "done": "yes" if settles(v.verdict, v.done, kept) else "no",
        "good_enough_to_stop": v.done,
        "worst_part": v.worst_part,
        "worst_element": v.worst_element,
        "citation": v.citation,
        "reason": v.reason,
        **({"ignored_complaint": v.ungrounded} if v.ungrounded else {}),
    }


def _parts(b: DiagramBrief, report: checks.CheckReport) -> str:
    """Where each named part is drawn: enough to point at one without reading the code."""
    lines: list[str] = []
    for e in b.elements:
        box = report.boxes.get(e.id)
        where = f" (x {box[0]:.0f} to {box[2]:.0f}, y {box[1]:.0f} to {box[3]:.0f})" if box else ""
        lines.append(f"- {e.id}{where}")
    return "\n".join(lines)


def _loose(b: DiagramBrief, svg: str, report: checks.CheckReport, files: list[str]) -> list[str]:
    """`critic.loose_parts` of a drawing, rendered without its ground."""
    if not b.look or not looks.resolve(b.look).critic:
        return []
    bare = _GROUND.sub("", svg, count=1)
    on = [
        render.render_svg_to_png(bare, width=b.width, height=b.height, background=ground, font_files=files)
        for ground in ("#ffffff", "#000000")
    ]
    return critic.loose_parts(on[0], on[1], report.boxes, b.width)


def _grade(b: DiagramBrief, rc: ReaderContext, png: bytes, model: str) -> Verdict:
    """A first draft is kept and only scored: whoever asked decides from the score whether to draw it again."""
    rc.tool.session.commit()
    out: dict[str, Any] = {"verdict": "better", "done": "yes"}
    try:
        got = critic.grade(
            rc.tool.session, cast(llm.LlmClient, rc.client), b, png, model,
            parent_run_id=rc.tool.run_id, artifact_root=rc.tool.artifact_root,
        )  # fmt: skip
    except (llm.LlmError, ValueError) as e:  # an ungraded draft is still a draft
        log.warning("no grade: %s", e)
        return out
    return {**out, "grade": got.score, "problem": got.problem}


def _art_director(
    b: DiagramBrief,
    rc: ReaderContext,
    look: looks.Look,
    parts: str,
    loose: list[str],
    png: bytes,
    before: bytes | None,
    model: str,
    svg: str,
) -> Verdict:
    """The judgement of a drawing in a look with an art director (`critic.py`), which is the judge for that look."""
    ledger = list(rc.tool.session.scalars(select(RunEvent).where(RunEvent.run_id == rc.tool.run_id)))
    asked = _asked(ledger)
    # The art director and CLIP can take minutes, longer than a transaction may sit idle (strata_python.db ends it).
    rc.tool.session.commit()
    client = cast(llm.LlmClient, rc.client)
    try:
        got = critic.review(
            rc.tool.session, client, b, look, png, before, model, svg, parts=parts, earlier=asked,
            attempts=_attempts(rc), parent_run_id=rc.tool.run_id, artifact_root=rc.tool.artifact_root,
        )  # fmt: skip
    except (llm.LlmError, ValueError) as e:
        raise RuntimeError(f"the judge could not run: {e}") from e
    # What the pixels say is loose comes first: it needs no one's opinion.
    findings = [f"major: {n}: not attached to the rest of the picture -> close the gap" for n in loose]
    findings += [f"{p['severity']}: {p['fix']}" for p in got.points]
    # Anything is better than the blank drawing.
    verdict = got.verdict if before is not None else "better"
    kept = verdict == "better"
    history = [*_weights(ledger), critic.weight(findings) if kept else None]
    done = settles(verdict, "yes" if critic.passes(findings) else "no", kept) or critic.stalled(history)
    out: dict[str, Any] = {"verdict": verdict, "done": "yes" if done else "no"}
    if findings:
        out["art_director"] = findings
    scores = critic.clip_score(b, [png] if before is None else [png, before])
    if scores:
        out["clip"] = {"this": scores[0], **({"approved_before": scores[1]} if len(scores) > 1 else {})}
    return out


def _attempts(rc: ReaderContext) -> tuple[str, ...]:
    """Renders of the drawings this run has had judged before, the last few, oldest first."""
    seen = rc.tool.session.scalars(
        select(Artifact.sha256)
        .where(Artifact.produced_by_run_id == rc.tool.run_id, Artifact.kind == "diagram_render")
        .order_by(Artifact.created.desc())
        .limit(4)
    )
    return tuple(reversed(list(seen)))


def _weights(ledger: list[RunEvent]) -> list[int | None]:
    """The weight of each earlier review of this run, None where the drawing was not kept."""
    out: list[int | None] = []
    for problems in _reviews(ledger):
        found = [p.removeprefix("art director, ") for p in problems if p.startswith("art director, ")]
        out.append(None if any(p.startswith("the judge said") for p in problems) else critic.weight(found))
    return out


def _reviews(ledger: list[RunEvent]) -> list[list[str]]:
    """The problem lines of each judgement in the ledger, oldest first."""
    out: list[list[str]] = []
    for event in sorted(ledger, key=lambda e: e.seq):
        if event.kind != "tool_result":
            continue
        try:
            got: Any = json.loads(str(cast("dict[str, Any]", json.loads(event.payload_json)).get("text") or ""))
        except ValueError:
            continue
        if isinstance(got, dict) and "problems" in got:
            out.append([str(p) for p in cast("list[Any]", cast("dict[str, Any]", got)["problems"] or [])])
    return out


def _asked(ledger: list[RunEvent]) -> tuple[str, ...]:
    """The art director's points from the run's last judgement that carried any."""
    for problems in reversed(_reviews(ledger)):
        if asked := tuple(p for p in problems if p.startswith("art director")):
            return asked
    return ()


def judge_passes(v: Verdict) -> tuple[bool, list[str]]:
    kept = v.get("verdict") == "better"
    why = (
        []
        if kept
        else [f"the judge said {v.get('verdict')}: the approved drawing is back. {v.get('reason', '')}"[:240]]
    )
    if v.get("worst_part"):
        why.append(f"worst: {v['worst_part']} ({v.get('worst_element') or 'the picture as a whole'})"[:240])
    why += [f"art director, {p}"[:920] for p in cast("list[str]", v.get("art_director") or [])]
    if clip := cast("dict[str, float]", v.get("clip") or {}):
        was = f" (the approved drawing before: {clip['approved_before']})" if "approved_before" in clip else ""
        why.append(f"CLIP likeness to the subject: {clip['this']}{was}")
    if v.get("ignored_complaint"):
        why.append(f"a complaint the rubric did not back was set aside: {v['ignored_complaint']}"[:240])
    return kept, why


def judge_done(v: Verdict) -> bool:
    return v.get("done") == "yes"


def default_models() -> dict[str, str]:
    return {"author": settings.diagram_model(), "judge": settings.diagram_judge_model()}


DIAGRAM_SVG = register(
    Kind(
        name="diagram_svg",
        system_prompt=SYSTEM_PROMPT
        + no_hiding(
            "Do not shrink, fade, cover or move away a part, or drop a label, only so that `check` or `judge` no longer sees what is wrong with it."
        ),
        criteria=[],
        criteria_for=criteria_for,
        mode="keep_revert",
        artifact_description='The whole SVG document as {"svg": "<svg ...>...</svg>"}.',
        artifact_schema={
            "type": "object",
            "properties": {"svg": {"type": "string", "description": "The whole SVG document."}},
            "required": ["svg"],
        },
        patch_description="Exact replacements in the SVG text: edits, each {old, new} with old found once.",
        patch_schema={
            "type": "object",
            "properties": {
                "edits": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"old": {"type": "string"}, "new": {"type": "string"}},
                        "required": ["old", "new"],
                    },
                }
            },
            "required": ["edits"],
        },
        canonical=canonical,
        default_models=default_models,
        shape_problems=shape_problems,
        apply_patch=apply_patch,
        code_checks=code_checks,
        render=render_png,
        extra_tools=raw_svg_tools,
        readers=(
            Reader(
                "judge",
                "A second model reviews this drawing against the approved one, as a code review reads a diff (sources, diff, measurements, renders, crops), and says whether this one is better, which requirement and shape need work most, and whether the approved drawing is good enough to stop. If not better, the approved drawing comes back.",
                cast(Any, judge_reader),
                judge_passes,
                model_key="judge",
                max_calls=MAX_JUDGEMENTS,
                done=judge_done,
                repeat_reask=True,
                wants_context=True,
            ),
        ),
    )
)
