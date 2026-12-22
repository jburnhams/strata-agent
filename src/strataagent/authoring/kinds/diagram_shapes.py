"""Diagrams built from named shapes rather than raw SVG, on the common authoring lifecycle.

`strata_python.svg.Drawing` is deliberately the primitive; this module is only the artifact kind. The original diagram
handlers mutate the same shape objects through selected tools, and the SVG-source kind's reviewing reader sees the
compiled document. Ordinary shape operations and reference-free diagram generation therefore share one history.
"""

import json
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, cast

from strata_python.svg import Drawing, Shape, render
from strata_python.svg import guard as svg_guard

from strataagent.authoring.kind import Kind, ReaderContext, Verdict, no_hiding, register
from strataagent.authoring.kinds import diagram_svg, redraw
from strataagent.authoring.svg_tools import diagram_shape_tools
from strataagent.diagrams import checks
from strataagent.diagrams.brief import DiagramBrief

SYSTEM_PROMPT = """Draw the requested diagram as named shapes, then inspect its render and fix it.
`write` a first draft of every required element, `edit` it structurally and look at what those changes produce. The
`add_shape`, `edit_shape`, `remove_shape`, `list_shapes` and `render` tools are compatible operations on the same
Drawing; they are not a second authoring session. The reviewing second model reads the resulting SVG, both renders and
its checks. Keep good changes, replace rejected experiments and finish only when the approved drawing is good enough.
Account for every requirement in Complete."""


def _brief(brief: Mapping[str, Any]) -> DiagramBrief:
    return diagram_svg.diagram_brief(brief)


def _drawing(brief: Mapping[str, Any], artifact: Any) -> Drawing:
    b = _brief(brief)
    raw = cast(dict[str, Any], artifact or {})
    return Drawing(
        width=b.width,
        height=b.height,
        background=b.background,
        font_family=b.font_family,
        shapes=[Shape.model_validate(s) for s in raw.get("shapes", [])],
    )


def _svg(brief: Mapping[str, Any], artifact: Any) -> str:
    return _drawing(brief, artifact).to_svg()


def svg_of(brief: Mapping[str, Any], artifact: Any) -> str:
    """The document a shape list draws, for callers outside the kind (the Etch boundary)."""
    return _svg(brief, artifact)


def shape_problems(artifact: Any) -> list[str]:
    return redraw.shape_problems(artifact)


def canonical(artifact: Any) -> str:
    return json.dumps(artifact, sort_keys=True, ensure_ascii=False)


def apply_patch(brief: Mapping[str, Any], artifact: Any, patch: dict[str, Any]) -> tuple[Any, list[str]]:
    if not any(patch.get(k) for k in ("add", "edit", "remove")):
        return artifact, ["pass 'add', 'edit' and/or 'remove'"]
    try:
        d = _drawing(brief, artifact)
        for sid in cast(list[Any], patch.get("remove") or []):
            d.remove(str(sid))
        for change in cast(list[dict[str, Any]], patch.get("edit") or []):
            d.edit(str(change["id"]), {k: v for k, v in change.items() if k != "id"})
        for raw in cast(list[dict[str, Any]], patch.get("add") or []):
            shape = Shape.model_validate({"id": d.next_id(), **raw})
            d.add(shape, at=cast("int | None", raw.get("at")))
        d.to_svg()
    except (ValueError, KeyError, TypeError) as e:
        return artifact, [str(e)[:400]]
    return redraw.shapes_artifact(d), []


def code_checks(brief: Mapping[str, Any], artifact: Any) -> list[tuple[str, str]]:
    b = _brief(brief)
    try:
        report = checks.check_drawing(_drawing(brief, artifact), b, diagram_svg.font_files_for_brief(brief))
    except Exception as e:
        return [("drawing", str(e)[:300])]
    return [("brief", p) for p in report.problems]


def render_png(brief: Mapping[str, Any], artifact: Any) -> tuple[bytes, str]:
    d = _drawing(brief, artifact)
    svg_guard.validate_and_measure_svg(d.to_svg(), pure_vector=True)
    return render.render_svg_to_png(
        d.to_svg(), width=d.width, height=d.height, font_files=diagram_svg.font_files_for_brief(brief)
    ), "image/png"


def judge_reader(brief: Mapping[str, Any], artifact: Any, model: str, approved: Any, rc: ReaderContext) -> Verdict:
    return diagram_svg.judge_reader(
        brief,
        {"svg": _svg(brief, artifact)},
        model,
        {"svg": _svg(brief, approved)} if approved is not None else None,
        rc,
    )


DIAGRAM_SHAPES = register(
    Kind(
        name="diagram_shapes",
        system_prompt=SYSTEM_PROMPT
        + no_hiding(
            "Do not shrink, fade, cover or move away a shape, or drop a label, only so that `check` or `judge` no longer sees what is wrong with it."
        ),
        criteria=[],
        criteria_for=diagram_svg.criteria_for,
        mode="keep_revert",
        artifact_description='The whole drawing as {"shapes": [...]}, bottom to top.',
        artifact_schema={
            "type": "object",
            "properties": {"shapes": {"type": "array", "items": {"type": "object"}}},
            "required": ["shapes"],
        },
        patch_description="Changes to the shapes: add, edit by id, and remove. Shape ids are kept in candidate history.",
        patch_schema=redraw.REDRAW.patch_schema,
        canonical=canonical,
        default_models=diagram_svg.default_models,
        shape_problems=shape_problems,
        apply_patch=apply_patch,
        code_checks=code_checks,
        render=render_png,
        extra_tools=diagram_shape_tools,
        readers=(replace(diagram_svg.DIAGRAM_SVG.readers[0], run=cast(Any, judge_reader)),),
    )
)
