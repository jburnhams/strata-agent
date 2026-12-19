"""The Diagram (SVG) kind: a diagram drawn from a written brief, as an SVG document.

The same task as the svg arm of the diagram task (`strataagent.diagrams.svg_harness`) in its plainest profile
(`direct_xml`: write the document or patch it, look at the picture, the code checks, one pairwise judge), as a kind of the
authoring engine in keep-revert mode. The brief is the diagram task's `DiagramBrief`; the artifact is `{"svg": text}`; a
patch is exact replacements (`svgsource.patch`). The code checks are the task's own (`svgsource.check_source`: palette,
words, labels, text layout, universal findings, every element and relation), the judge is the task's own blind pairwise
judge (`diagrams.judge.judge_step`, both orders, `unverified` when they disagree), shown the two renders, never the SVG.
Not carried over (each a generic engine tool if it earns it): the part-wise tools, code mode, the profile ladder, section
sub-agents, the specialist drawing model and the reviewing judge."""

from collections.abc import Mapping
from typing import Any, cast

from strata_python.svg import SvgValidationError, render

from strataagent import settings
from strataagent.authoring.kind import Kind, Reader, ReaderContext, Verdict, register
from strataagent.diagrams import fonts, judge, svgsource
from strataagent.diagrams import harness as diagram_harness
from strataagent.diagrams.brief import DiagramBrief
from strataagent.redraw.judge import settles

MAX_JUDGEMENTS = diagram_harness.MAX_JUDGEMENTS

SYSTEM_PROMPT = """You draw a diagram from a written brief by writing SVG, so it is clean and exact: flat colours, clear shapes,
readable labels. The brief says what is in it (each element has an id), where things sit, which colours and which words you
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
5. As soon as `judge` says good enough to stop and `check` finds nothing, call `Complete`; do not polish further. Account for
   every requirement with the evidence you saw, using its text exactly as given."""


def _brief(brief: Mapping[str, Any]) -> DiagramBrief:
    return DiagramBrief.model_validate({k: v for k, v in brief.items() if not k.startswith("_")})


def _fonts(b: DiagramBrief) -> list[str]:
    """The font files the brief's labels are drawn and measured in (the bundled family, or the configured file)."""
    return fonts.font_files_for(b.font_family, None, settings.diagram_font())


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
        report = svgsource.check_source(text, b, _fonts(b))
    except (ValueError, SvgValidationError) as e:
        return [("svg", str(e))]
    return [("brief", p) for p in report.problems]


def render_png(brief: Mapping[str, Any], artifact: Any) -> tuple[bytes, str]:
    b = _brief(brief)
    text, _root = svgsource.normalise(_svg(artifact), b)
    return render.render_svg_to_png(text, width=b.width, height=b.height, font_files=_fonts(b)), "image/png"


def _png(brief: DiagramBrief, svg: str) -> bytes:
    text, _root = svgsource.normalise(svg, brief)
    return render.render_svg_to_png(text, width=brief.width, height=brief.height, font_files=_fonts(brief))


def _held(brief: DiagramBrief, svg: str) -> set[str]:
    text, _root = svgsource.normalise(svg, brief)
    return {r.sentence for r in svgsource.check_source(text, brief, _fonts(brief)).relations if r.holds}


def judge_reader(brief: Mapping[str, Any], artifact: Any, model: str, approved: Any, rc: ReaderContext) -> Verdict:
    """The task's pairwise judge on the working render against the approved one (the blank drawing before any). A position
    that held in the approved drawing and no longer does is a regression a number can see: no judge is asked."""
    b = _brief(brief)
    now = _svg(artifact)
    before = _svg(approved) if approved is not None else svgsource.empty_source(b)
    try:
        broken = sorted(_held(b, before) - _held(b, now)) if approved is not None else []
        candidate, previous = _png(b, now), _png(b, before)
    except (ValueError, SvgValidationError) as e:
        raise ValueError(str(e)) from e
    if broken:
        return {
            "verdict": "reverted",
            "done": "no",
            "reason": "Your step broke a position the approved drawing had right: " + "; ".join(broken) + ".",
        }
    cand = diagram_harness.store_artifact(rc.tool, candidate, kind="diagram_render", media_type="image/png")
    prev = diagram_harness.store_artifact(rc.tool, previous, kind="diagram_render", media_type="image/png")
    try:
        v = judge.judge_step(
            rc.tool,
            reference_sha=None,
            previous_sha=prev.sha256,
            candidate_sha=cand.sha256,
            rubric=b.rubric(),
            model=model,
            client=rc.client,
            prompt=judge.JUDGE_PROMPT,
            template=judge.JUDGE_TEMPLATE,
            context=b.context(),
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
        "reason": v.reason,
    }


def judge_passes(v: Verdict) -> tuple[bool, list[str]]:
    kept = v.get("verdict") == "better"
    why = (
        []
        if kept
        else [f"the judge said {v.get('verdict')}: the approved drawing is back. {v.get('reason', '')}"[:240]]
    )
    if v.get("worst_part"):
        why.append(f"worst: {v['worst_part']} ({v.get('worst_element') or 'the picture as a whole'})"[:240])
    return kept, why


def judge_done(v: Verdict) -> bool:
    return v.get("done") == "yes"


def default_models() -> dict[str, str]:
    return {"author": settings.diagram_model(), "judge": settings.diagram_judge_model()}


DIAGRAM_SVG = register(
    Kind(
        name="diagram_svg",
        system_prompt=SYSTEM_PROMPT,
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
        readers=(
            Reader(
                "judge",
                "A second model looks at the two renders (the approved drawing and this one), in both orders, and says whether this one is closer to meeting the requirements, which shape needs work most, and whether the approved drawing is good enough to stop. If not closer, the approved drawing comes back.",
                cast(Any, judge_reader),
                judge_passes,
                model_key="judge",
                max_calls=MAX_JUDGEMENTS,
                done=judge_done,
                wants_context=True,
            ),
        ),
    )
)
