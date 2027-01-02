"""The Redraw kind: a reference picture redrawn as a clean SVG built from named shapes.

The same task as `strataagent.redraw` in its plainest profile (shapes added, edited and removed by the author, the picture
seen after each change, the task's own pairwise judge asked in both orders) as a kind of the authoring engine in keep-revert
mode. The brief is `{"image": "artifact://<sha256>", "brief": text, "criteria": [...], "background": "#fff"}`; the picture is read from the
path when a run starts and again by the judge (the path, not the picture, is what the run records, so a private still stays
out of the repository). The artifact is `{"shapes": [...]}` (the shapes of `strata_python.svg.Drawing`, bottom to top, sized
as the picture); a patch is `{"add": [...], "edit": [{"id", ...changes}], "remove": [ids]}`.

Not carried over, so a result here is the author's own drawing: the pixel tools (`trace_parts`, `trace_pattern`,
`check_positions`, colour sampling, `compare`) and the retrospective. They are what made the redraw task cheap in turns, and they
are the next thing to port if this kind is to replace it."""

import io
import json
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from PIL import Image
from strata_python.svg import Drawing, Shape, render
from strata_python.svg import guard as svg_guard

from strataagent import artifacts, settings
from strataagent.authoring import inputs
from strataagent.authoring.kind import Kind, Reader, ReaderContext, Verdict, no_hiding, register
from strataagent.authoring.kinds.diagram_svg import judge_done, judge_passes
from strataagent.authoring.session import Session
from strataagent.authoring.svg_tools import reference_tools
from strataagent.diagrams import fonts
from strataagent.redraw import judge, pixeltools
from strataagent.tools import ToolContext, ToolResult, ToolSpec

DEFAULT_CRITERIA = ["The drawing reads as the same picture as the reference, redrawn cleanly."]
MAX_JUDGEMENTS = 12

SYSTEM_PROMPT = """You redraw a reference picture as a clean SVG built from named shapes. You are not copying noise: the
reference may be soft, grainy or colour-shifted, and the result should read as the same picture, cleanly redrawn. You were shown
the reference at the start; coordinates are its pixels, origin top-left; colours are hex like #c8b89a.

Shapes, bottom to top, each {id, kind, params, fill, stroke?, stroke_width?, opacity?}: rect {x, y, w, h, rx?}; text {x, y (the baseline), size, text (1 to 40 characters of letters, digits, spaces and . , ' ! ? -), anchor?: start|middle|end}; ellipse {cx, cy,
rx, ry}; polygon {points: [[x, y], ...]}; path {d: 'M 0 0 L 10 10 ...'}; tile {motif: {kind, params} drawn around (0, 0), origin,
a, b, clip: [x, y, w, h]} repeats a motif on a lattice; scatter {motif, points: [[x, y, scale?, '#hex'?]]}.

How to work. Turns are limited, so do several things in one turn and use the list forms.
1. First turn: one `trace_parts` call naming every part you can see, with its box: the patterned ground ('pattern'), each sheet
   ('plain', and 'white': true on one that should be white), each picture ('flat'), each block of lettering ('ink'). Do not zoom or
   sample first: it draws everything in place and keeps close-ups of every part in view. (Or `write` a first drawing yourself.)
2. Look at the picture each change returns, then call `judge`: a second model decides whether the drawing is closer to the reference
   than the last approved one, in both orders. If not, the harness puts the approved drawing back, so try something different. It
   says what needs work most and whether the approved drawing is good enough to stop.
3. Fix only what reads wrong: `edit` ({"add": [shapes], "edit": [{"id", "fill", "params": {...}, "dx", "z"}], "remove": [ids]};
   params merge key by key) for colours and moves; trace a part again with other `colours` or a better box; where traced lettering
   is rough, add clean `path` strokes or `text` shapes and let `judge` pick. `check_positions` (apply=true) nudges shapes onto the
   reference; its scores are hints, not the verdict. `colours`, `sample_colour`, `fit_lattice`, `compare` (with `regions`) and
   `list_shapes` look at the reference and your drawing; `set_white_point` undoes a colour cast; `trace_pattern` draws a repeat.
4. As soon as `judge` says good enough to stop, call `Complete`; do not polish further. Account for every criterion with the
   evidence you saw, using its text exactly as given.
"""


def _image(brief: Mapping[str, Any]) -> bytes:
    # `_files` is where the uploaded artifact is stored. A path in `image` is a brief stored before uploads, or one
    # built in process; the service refuses it.
    files = cast(dict[str, str], brief.get("_files") or {})
    return Path(files.get("image") or str(brief["image"])).expanduser().read_bytes()


def reference(brief: Mapping[str, Any]) -> tuple[bytes, str]:
    data = _image(brief)
    return data, inputs.image_type(data)


def _size(brief: Mapping[str, Any]) -> tuple[int, int]:
    with Image.open(io.BytesIO(_image(brief))) as im:
        return im.size


def public(brief: Mapping[str, Any]) -> dict[str, Any]:
    """What the author is told of the brief: the picture is shown, not named by its path."""
    out = {k: v for k, v in brief.items() if not k.startswith("_") and k != "image"}
    out["size"] = "x".join(str(n) for n in _size(brief))
    return out


def criteria_for(brief: Mapping[str, Any]) -> list[str]:
    raw: Any = brief.get("criteria")
    return [str(c) for c in cast(list[Any], raw)] if isinstance(raw, list) and raw else list(DEFAULT_CRITERIA)


FONT_FAMILY = fonts.DEFAULT_FAMILY  # the bundled family: a label is drawn only in a font file the render is given


def _fonts() -> list[str]:
    return fonts.font_files_for(
        FONT_FAMILY, None
    )  # not `diagram_font`: another face would not be the family the drawing names


def _drawing(brief: Mapping[str, Any], artifact: Any) -> Drawing:
    width, height = _size(brief)
    raw: list[Any] = cast(dict[str, Any], artifact).get("shapes", []) if isinstance(artifact, dict) else []
    return Drawing(
        width=width,
        height=height,
        background=str(brief.get("background") or "#ffffff"),
        font_family=FONT_FAMILY,
        shapes=[Shape.model_validate(s) for s in raw],
    )


def _shapes(d: Drawing) -> dict[str, Any]:
    return {"shapes": [s.model_dump(mode="json") for s in d.shapes]}


def drawing_from(brief: Mapping[str, Any], artifact: Any) -> Drawing:
    """Resolve a persisted shape artifact into the shared structured drawing primitive."""
    return _drawing(brief, artifact)


def shapes_artifact(d: Drawing) -> dict[str, Any]:
    """The durable shape representation of a structured drawing."""
    return _shapes(d)


def shape_problems(artifact: Any) -> list[str]:
    raw: Any = cast(dict[str, Any], artifact).get("shapes") if isinstance(artifact, dict) else None
    if not isinstance(raw, list):
        return ['the artifact is an object {"shapes": [...]}']
    out: list[str] = []
    for i, s in enumerate(cast(list[Any], raw)):
        try:
            Shape.model_validate(s)
        except ValueError as e:
            out.append(f"shape {i}: {e}"[:300])
    return out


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
    return _shapes(d), []


def _png(brief: Mapping[str, Any], artifact: Any) -> bytes:
    d = _drawing(brief, artifact)
    svg = d.to_svg()
    svg_guard.validate_and_measure_svg(svg, pure_vector=True)
    return render.render_svg_to_png(svg, width=d.width, height=d.height, font_files=_fonts())


def code_checks(brief: Mapping[str, Any], artifact: Any) -> list[tuple[str, str]]:
    try:
        _png(brief, artifact)
    except Exception as e:  # a drawing that cannot be rendered is the one thing the code can say is wrong
        return [("drawing", str(e)[:300])]
    return []


def render_png(brief: Mapping[str, Any], artifact: Any) -> tuple[bytes, str]:
    return _png(brief, artifact), "image/png"


def judge_reader(brief: Mapping[str, Any], artifact: Any, model: str, approved: Any, rc: ReaderContext) -> Verdict:
    """The task's pairwise judge on the working drawing against the approved one (a blank drawing before any), both orders."""
    ctx = rc.tool

    def store(data: bytes, kind: str) -> str:
        return artifacts.store_bytes(
            ctx.session,
            data,
            kind=kind,
            media_type="image/png",
            produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        ).sha256

    try:
        v = judge.judge_step(
            ctx,
            reference_sha=store(_image(brief), "authoring_reference"),
            previous_sha=store(_png(brief, approved if approved is not None else {"shapes": []}), "authoring_render"),
            candidate_sha=store(_png(brief, artifact), "authoring_render"),
            rubric=criteria_for(brief),
            model=model,
            client=rc.client,
            repeat_note=rc.previous_finding,
        )
    except judge.JudgeFailed as e:
        raise RuntimeError(f"the judge could not run: {e}") from e
    kept = v.verdict == "better"
    return {
        "verdict": v.verdict,
        "done": "yes" if judge.settles(v.verdict, v.done, kept) else "no",
        "good_enough_to_stop": v.done,
        "worst_part": v.worst_part,
        "reason": v.reason,
    }


PIXEL_TOOLS = (
    "colours",
    "sample_colour",
    "set_white_point",
    "trace_parts",
    "trace_pattern",
    "fit_lattice",
    "list_shapes",
    "compare",
    "check_positions",
)
PIXEL_CHANGES = ("set_white_point", "trace_parts", "trace_pattern", "check_positions")  # replayed on a rebuild


def extra_tools(sess: Session) -> list[ToolSpec]:
    """The pixel tools, working on the session's drawing: each one sees the artifact as it stands and a change it makes is set
    on the session like a `write` (so it is a version, a candidate and replayed on a rebuild)."""
    brief = sess.brief
    width, height = _size(brief)
    data = _image(brief)
    vs = pixeltools.RedrawSession(
        reference_png=data,
        reference_sha="",
        width=width,
        height=height,
        drawing=_drawing(brief, sess.artifact or {"shapes": []}),
    )

    sess.state["redraw"] = vs

    def wrap(spec: ToolSpec) -> ToolSpec:
        def handler(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
            vs.drawing = _drawing(brief, sess.artifact or {"shapes": []})
            vs.version = max(sess.version, 1)
            res = spec.handler(ctx, args)
            if spec.name in PIXEL_CHANGES and not res.is_error:
                now = _shapes(vs.drawing)
                if now != (sess.artifact or {"shapes": []}):
                    sess.set_artifact(now)
                    sess.record_if_passed()
            return res

        return replace(spec, handler=handler)

    return [wrap(t) for t in pixeltools.build_pixel_specs(vs) if t.name in PIXEL_TOOLS]


def default_models() -> dict[str, str]:
    return {"author": settings.redraw_model(), "judge": settings.redraw_judge_model()}


REDRAW = register(
    Kind(
        file_fields=("image",),
        name="redraw",
        system_prompt=SYSTEM_PROMPT
        + no_hiding(
            "Do not cover, fade, blur or remove a part of the picture only so that `judge` no longer sees what is wrong with it."
        ),
        criteria=list(DEFAULT_CRITERIA),
        criteria_for=criteria_for,
        mode="keep_revert",
        artifact_description='The whole drawing as {"shapes": [...]}, bottom to top.',
        artifact_schema={
            "type": "object",
            "properties": {"shapes": {"type": "array", "items": {"type": "object"}}},
            "required": ["shapes"],
        },
        patch_description="Changes to the shapes: add (shapes, each with optional id and at), edit (each with id and changes), remove (ids).",
        patch_schema={
            "type": "object",
            "properties": {
                "add": {"type": "array", "items": {"type": "object"}},
                "edit": {"type": "array", "items": {"type": "object"}},
                "remove": {"type": "array", "items": {"type": "string"}},
            },
        },
        canonical=canonical,
        public=public,
        default_models=default_models,
        shape_problems=shape_problems,
        apply_patch=apply_patch,
        code_checks=code_checks,
        render=render_png,
        reference=reference,
        extra_tools=reference_tools,
        replayed_tools=PIXEL_CHANGES,
        readers=(
            Reader(
                "judge",
                "A second model compares this drawing with the approved one against the reference, in both orders, and says whether this one is closer, what needs work most, and whether the approved drawing is good enough to stop. If not closer, the approved drawing comes back.",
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
