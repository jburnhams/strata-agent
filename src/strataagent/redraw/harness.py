"""The redraw run: tools that build a drawing shape by shape, and the loop that keeps only what a second model approves.

This is the second kind of task on Keel Core after vectorisation (docs/still-redraw.md): a result built up in small
steps, each step named, undoable and replayable, and decided by a second model rather than a number. Nothing here is
specific to one picture; the task is given as a reference image, a brief and the criteria the drawing is accounted
for against at completion.

Rules this module enforces so a prompt does not have to:
- the run records the **last judge-approved drawing** and nothing else as its result. The vectorise harness keeps a
  `best_svg` chosen by a metric and records it when a run stops on its budget; here a budget stop records the
  approved drawing, so a step the judge rejected can never be the deliverable;
- a step that is not `better` is reverted by the harness (the model is told, and may try something larger);
- `Complete(done)` needs the criteria (frozen at the start, by `make_complete_tool`) and a judge verdict that the
  approved drawing is good enough to stop; the judge never ends the run itself (agent-design §4h rule 6);
- every state change is replayable from the event ledger, so a worker that restarts, or a parked batch that resumes,
  rebuilds the same drawing (a judge call is replayed from its recorded outcome, never asked again)."""

import io
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from PIL import Image
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session
from strata_python.contracts import ApiModel

from strataagent import artifacts, engine, llm, settings, store
from strataagent.builtins import keel_builtin_tools
from strataagent.models import AgentRun, RunEvent
from strataagent.redraw import colour, compare, judge, lattice
from strataagent.redraw.drawing import Drawing, Shape, validate_shape
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool
from strataagent.vectorise import render, svg_guard

WORKLOAD = "redraw"
TEMPLATE = "redraw.draw"
REPLAYED_TOOLS: frozenset[str] = frozenset({"add_shape", "edit_shape", "remove_shape", "rollback", "judge"})
DEFAULT_CRITERIA = ["The drawing reads as the same picture as the reference, redrawn cleanly."]
MAX_JUDGEMENTS = 12

SYSTEM_PROMPT = """You redraw a reference picture as a clean SVG, built up from named shapes. You are not copying noise: the
reference may be soft, grainy or colour-shifted, and the result should read as the same picture, cleanly redrawn.

How to work:
1. Look at the reference, then call `colours` for its flat colour blobs, with their colours, sizes and boxes, and `sample_colour` for a spot.
2. Block in the biggest flat areas first (the ground, then each large sheet or panel), then the pattern, then the details. Few
   shapes beat many. Shapes are rect, ellipse, polygon (filled) and path (an SVG path, for lettering or strokes: fill null, stroke set).
3. A pattern that repeats (wallpaper, tiles) is one `tile` shape: call `fit_lattice` on a patch of it for the pitch vectors and an
   origin, then draw one motif around (0, 0) and let the tile repeat it. Never draw each repeat as its own shape.
4. After each meaningful step call `compare` to see the reference, your drawing and their difference side by side, then call
   `judge`. A second model decides whether the step made the drawing closer to the reference. If it did not, the harness
   reverts the step; read its reason and its worst_part, and try something different, not the same thing again.
5. Finish with `Complete` only after `judge` says the approved drawing is good enough to stop, and account for every criterion
   with the evidence you saw. Use ReportProblem when a tool misbehaves or lacks something you need.

Coordinates are the reference's pixels, origin top-left. Colours are hex like #c8b89a."""


class RedrawResult(ApiModel):
    """What a redraw run produced."""

    run: engine.RunSummary
    svg_sha256: str | None = None
    render_sha256: str | None = None
    judgements: int = 0
    judge_cost_usd: float = 0.0
    approved: bool = False
    notes: list[str] = Field(default_factory=list)


@dataclass
class RedrawSession:
    """Working state of one redraw run: the drawing, its snapshots, and the last approved drawing."""

    reference_png: bytes
    reference_sha: str
    width: int
    height: int
    rubric: list[str]
    judge_model: str
    client: llm.LlmClient | None
    drawing: Drawing
    approved: Drawing
    version: int = 1
    approved_version: int = 0
    snapshots: dict[int, Drawing] = field(default_factory=lambda: {})
    judgements: int = 0
    approved_done: bool = False
    last: judge.Judgement | None = None
    palette: tuple[list[colour.ColourRegion], int] | None = None

    def snapshot(self) -> None:
        self.version += 1
        self.snapshots[self.version] = self.drawing.model_copy(deep=True)

    def apply_judgement(self, *, kept: bool, done: bool) -> None:
        """Keep the drawing as the approved one, or put the approved one back (the same call a replay makes)."""
        if kept:
            self.approved = self.drawing.model_copy(deep=True)
            self.approved_version = self.version
            self.approved_done = done
        else:
            self.drawing = self.approved.model_copy(deep=True)
            self.snapshot()


def new_session(
    reference_png: bytes,
    reference_sha: str,
    *,
    width: int,
    height: int,
    rubric: list[str],
    judge_model: str,
    client: llm.LlmClient | None,
    background: str = "#ffffff",
) -> RedrawSession:
    blank = Drawing(width=width, height=height, background=background)
    vs = RedrawSession(
        reference_png=reference_png,
        reference_sha=reference_sha,
        width=width,
        height=height,
        rubric=rubric,
        judge_model=judge_model,
        client=client,
        drawing=blank,
        approved=blank.model_copy(deep=True),
    )
    vs.snapshots[1] = blank.model_copy(deep=True)
    return vs


def _render(d: Drawing) -> bytes:
    svg = d.to_svg()
    svg_guard.validate_and_measure_svg(svg, pure_vector=True)
    return render.render_svg_to_png(svg, width=d.width, height=d.height)


def _store(ctx: ToolContext, data: bytes, *, kind: str, media_type: str) -> artifacts.ArtifactRef:
    return artifacts.store_bytes(
        ctx.session, data, kind=kind, media_type=media_type, produced_by_run_id=ctx.run_id, root=ctx.artifact_root
    )


def _region(args: dict[str, Any]) -> tuple[int, int, int, int] | None:
    raw = args.get("region")
    if raw is None:
        return None
    try:
        if isinstance(raw, dict):
            d = cast(dict[str, Any], raw)
            vals = [d["x"], d["y"], d["width"], d["height"]]
        else:
            vals = list(cast(list[Any], raw))
        x, y, w, h = (int(v) for v in vals)
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError("region must be {x, y, width, height} or [x, y, width, height] in reference pixels.") from e
    if w <= 0 or h <= 0:
        raise ValueError("region needs width > 0 and height > 0.")
    return x, y, w, h


_REGION_PROP: dict[str, Any] = {
    "description": "Optional crop {x, y, width, height} in the reference's pixels.",
    "type": "object",
    "properties": {
        "x": {"type": "integer"},
        "y": {"type": "integer"},
        "width": {"type": "integer", "minimum": 1},
        "height": {"type": "integer", "minimum": 1},
    },
}

_PAINT_PROPS: dict[str, Any] = {
    "fill": {"type": ["string", "null"], "description": "Hex colour like #c8b89a, or null for none."},
    "stroke": {"type": ["string", "null"], "description": "Hex colour or null."},
    "stroke_width": {"type": "number", "minimum": 0},
    "opacity": {"type": "number", "minimum": 0, "maximum": 1},
}


def _items(args: dict[str, Any], one: str, many: str) -> list[dict[str, Any]]:
    """Lenient single-or-batch input (agent-design tools §semantics): the object itself, or a list under `many`."""
    raw = args.get(many)
    if isinstance(raw, list):
        return [cast(dict[str, Any], i) for i in cast(list[Any], raw) if isinstance(i, dict)]
    return [args] if args.get(one) is not None or one == "shape" else []


def build_tool_group(vs: RedrawSession) -> ToolGroup:
    """The drawing tools, the judge, and `Complete` with the frozen criteria and the judge's word."""

    def _shape_from(item: dict[str, Any], d: Drawing) -> Shape:
        kind = str(item.get("kind") or "")
        params = item.get("params")
        if not isinstance(params, dict):
            raise ValueError(
                f"A {kind or 'shape'} needs 'params' (an object); see the add_shape description for each kind."
            )
        shape = Shape(
            id=str(item.get("id") or d.next_id()),
            kind=cast(Any, kind),
            params=cast(dict[str, Any], params),
            fill=item.get("fill", "#808080"),
            stroke=item.get("stroke"),
            stroke_width=float(item.get("stroke_width", 1.0)),
            opacity=float(item.get("opacity", 1.0)),
        )
        validate_shape(shape)
        return shape

    def handle_add(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        items = _items(args, "kind", "shapes")
        if not items:
            return ToolResult(
                text="Error: pass a shape (kind, params, fill...) or 'shapes': a list of them.", is_error=True
            )
        work = vs.drawing.model_copy(deep=True)
        try:
            added: list[str] = []
            for item in items:
                shape = _shape_from(item, work)
                at = item.get("at")
                work.add(shape, at=int(at) if isinstance(at, int) else None)
                added.append(shape.id)
        except (ValueError, TypeError) as e:
            return ToolResult(text=f"Error: {e} Nothing was added.", is_error=True)
        vs.drawing = work
        vs.snapshot()
        return ToolResult(text=json.dumps({"added": added, "shapes": len(work.shapes), "version": vs.version}))

    def handle_edit(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        items = _items(args, "id", "changes")
        if not items:
            return ToolResult(text="Error: pass 'id' with changes, or 'changes': a list of {id, ...}.", is_error=True)
        work = vs.drawing.model_copy(deep=True)
        try:
            for item in items:
                sid = str(item.get("id") or "")
                work.edit(sid, {k: v for k, v in item.items() if k != "id"})
        except (ValueError, KeyError, TypeError) as e:
            return ToolResult(text=f"Error: {e.args[0] if e.args else e} Nothing was changed.", is_error=True)
        vs.drawing = work
        vs.snapshot()
        return ToolResult(text=json.dumps({"edited": [str(i.get("id")) for i in items], "version": vs.version}))

    def handle_remove(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        ids = (
            [str(i) for i in cast(list[Any], args["ids"])]
            if isinstance(args.get("ids"), list)
            else [str(args.get("id") or "")]
        )
        work = vs.drawing.model_copy(deep=True)
        try:
            for sid in ids:
                work.remove(sid)
        except KeyError as e:
            return ToolResult(text=f"Error: {e.args[0]} Nothing was removed.", is_error=True)
        vs.drawing = work
        vs.snapshot()
        return ToolResult(text=json.dumps({"removed": ids, "shapes": len(work.shapes), "version": vs.version}))

    def handle_list(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        return ToolResult(
            text=json.dumps(
                {"version": vs.version, "approved_version": vs.approved_version, "shapes": vs.drawing.outline()}
            )
        )

    def handle_rollback(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        raw = args.get("version")
        if isinstance(raw, bool) or not isinstance(raw, int | str) or not str(raw).lstrip("-").isdigit():
            return ToolResult(text="Error: version must be an integer.", is_error=True)
        version = int(raw)
        snap = vs.snapshots.get(version)
        if snap is None:
            return ToolResult(
                text=f"Error: there is no version {version}. Versions: {sorted(vs.snapshots)[-10:]}.", is_error=True
            )
        vs.drawing = snap.model_copy(deep=True)
        vs.snapshot()
        return ToolResult(text=json.dumps({"restored_from": version, "version": vs.version}))

    def handle_colours(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            region = _region(args)
            n = max(2, min(int(args.get("colours") or 8), 16))
        except (ValueError, TypeError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        regions, small = colour.colour_regions(vs.reference_png, colours=n, region=region)
        return ToolResult(
            text=json.dumps(
                {"regions": [r.model_dump(mode="json") for r in regions], "smaller_blobs_not_listed": small}
            )
        )

    def handle_sample(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            region = _region(args)
        except ValueError as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        return ToolResult(text=colour.sample_colour(vs.reference_png, region).model_dump_json())

    def handle_lattice(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            region = _region(args)
        except ValueError as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        fit = lattice.fit_lattice(vs.reference_png, region)
        if fit is None:
            return ToolResult(
                text="No repeat found in that region. Try a larger patch of the pattern, away from other things."
            )
        return ToolResult(
            text=json.dumps(
                {
                    **fit.model_dump(mode="json"),
                    "use": "tile: origin, a, b, clip = your area; draw one motif around (0, 0). Check it with compare.",
                }
            )
        )

    def handle_compare(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            region = _region(args)
            rendered = _render(vs.drawing)
        except (ValueError, svg_guard.SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        sheet = compare.side_by_side(vs.reference_png, rendered, region)
        ref = _store(ctx, sheet, kind="redraw_compare", media_type="image/png")
        hints = compare.hints(vs.reference_png, rendered)
        note = "Panels left to right: reference, your drawing, difference (dark where they agree)."
        return ToolResult(
            text=json.dumps({"version": vs.version, "hints": hints.model_dump(mode="json"), "panels": note}),
            artifacts=[ref],
            image_refs=[ref.sha256],
        )

    def handle_judge(ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if vs.client is None:
            return ToolResult(
                text="Error: no model client is attached to this run, so nothing can judge.", is_error=True
            )
        if vs.judgements >= MAX_JUDGEMENTS:
            return ToolResult(text=f"Error: the most judgements a run may ask for is {MAX_JUDGEMENTS}.", is_error=True)
        if not vs.drawing.shapes:
            return ToolResult(
                text="Error: the drawing has no shapes yet; add some before asking for a judgement.", is_error=True
            )
        try:
            candidate = _render(vs.drawing)
            previous = _render(vs.approved)
        except (ValueError, svg_guard.SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        cand_ref = _store(ctx, candidate, kind="redraw_render", media_type="image/png")
        prev_ref = _store(ctx, previous, kind="redraw_render", media_type="image/png")
        verdict = judge.judge_step(
            ctx,
            reference_sha=vs.reference_sha,
            previous_sha=prev_ref.sha256,
            candidate_sha=cand_ref.sha256,
            rubric=vs.rubric,
            model=vs.judge_model,
            client=vs.client,
        )
        vs.judgements += 1
        vs.last = verdict
        kept = verdict.verdict == "better"
        vs.apply_judgement(kept=kept, done=kept and verdict.done == "yes")
        if kept:
            _store(ctx, vs.approved.to_svg().encode(), kind="redraw_svg", media_type="image/svg+xml")
        return ToolResult(
            text=json.dumps(
                {
                    "verdict": verdict.verdict,
                    "kept": kept,
                    "good_enough_to_stop": verdict.done,
                    "worst_part": verdict.worst_part,
                    "reason": verdict.reason,
                    "approved_version": vs.approved_version,
                    "version": vs.version,
                    "judgements_left": MAX_JUDGEMENTS - vs.judgements,
                    "note": ""
                    if kept
                    else "Your step was reverted to the last approved drawing. Try a different change.",
                }
            )
        )

    def check_complete(_args: dict[str, Any]) -> list[str]:
        if not vs.approved.shapes:
            return ["Nothing has been approved yet: build the drawing and call judge."]
        if not vs.approved_done:
            return [
                "The last judge verdict did not say the approved drawing is good enough to stop. Act on its worst_part, then call judge."
            ]
        return []

    shape_doc = (
        "Shapes by kind. rect: params {x, y, w, h, rx?}. ellipse: {cx, cy, rx, ry}. polygon: {points: [[x, y], ...]}. "
        "path: {d: 'M 0 0 L 10 10 ...'}. tile: {motif: {kind, params} drawn around (0, 0), origin: [x, y], a: [x, y], b: [x, y], "
        "clip: [x, y, w, h]} repeats the motif on a lattice inside the clip."
    )
    specs = [
        ToolSpec(
            name="colours",
            description="The reference's flat colour blobs, biggest first: colour, share of the picture, box, centre. Optional region and number of colours.",
            parameters={
                "type": "object",
                "properties": {"region": _REGION_PROP, "colours": {"type": "integer", "minimum": 2, "maximum": 16}},
            },
            handler=handle_colours,
            read_only=True,
        ),
        ToolSpec(
            name="sample_colour",
            description="The mean and dominant flat colours of a spot or crop of the reference.",
            parameters={"type": "object", "properties": {"region": _REGION_PROP}},
            handler=handle_sample,
            read_only=True,
        ),
        ToolSpec(
            name="fit_lattice",
            description="Find the repeat of a pattern in a patch of the reference: two pitch vectors a and b and an origin, for a tile shape.",
            parameters={"type": "object", "properties": {"region": _REGION_PROP}},
            handler=handle_lattice,
            read_only=True,
        ),
        ToolSpec(
            name="add_shape",
            description=f"Add one shape, or several as 'shapes' (all or none). Later shapes draw on top. {shape_doc}",
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Optional name, e.g. 'paper'; generated if omitted."},
                    "kind": {"type": "string", "enum": ["rect", "ellipse", "polygon", "path", "tile"]},
                    "params": {"type": "object"},
                    **_PAINT_PROPS,
                    "at": {"type": "integer", "description": "Optional position in the stack (0 = bottom)."},
                    "shapes": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "Several shapes, each as above.",
                    },
                },
            },
            handler=handle_add,
        ),
        ToolSpec(
            name="edit_shape",
            description=(
                "Change one shape by id, or several as 'changes' (all or none): fill, stroke, stroke_width, opacity, params "
                "(merged key by key), dx and dy (move by), z ('front', 'back' or a position)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "params": {"type": "object"},
                    **_PAINT_PROPS,
                    "dx": {"type": "number"},
                    "dy": {"type": "number"},
                    "z": {"type": ["string", "integer"]},
                    "changes": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "Several edits, each with an id.",
                    },
                },
            },
            handler=handle_edit,
        ),
        ToolSpec(
            name="remove_shape",
            description="Remove one shape by id, or several as 'ids'.",
            parameters={
                "type": "object",
                "properties": {"id": {"type": "string"}, "ids": {"type": "array", "items": {"type": "string"}}},
            },
            handler=handle_remove,
        ),
        ToolSpec(
            name="list_shapes",
            description="The drawing's shapes bottom to top (id, kind, paint) and its version numbers.",
            parameters={"type": "object", "properties": {}},
            handler=handle_list,
            read_only=True,
        ),
        ToolSpec(
            name="compare",
            description="Render the drawing and show reference | drawing | difference side by side, with rough colour-difference hints. Optional region.",
            parameters={"type": "object", "properties": {"region": _REGION_PROP}},
            handler=handle_compare,
            read_only=True,
        ),
        ToolSpec(
            name="judge",
            description=(
                "Ask a second model whether the drawing is now closer to the reference than the last approved one. If it is, the "
                "drawing becomes the approved one. If not, the harness puts the approved drawing back. Returns the verdict, what "
                "most needs work and whether the approved drawing is good enough to stop."
            ),
            parameters={"type": "object", "properties": {}},
            handler=handle_judge,
        ),
        ToolSpec(
            name="rollback",
            description="Put the drawing back to an earlier version number (see list_shapes or any edit's answer).",
            parameters={"type": "object", "properties": {"version": {"type": "integer"}}, "required": ["version"]},
            handler=handle_rollback,
        ),
    ]
    complete = make_complete_tool(criteria=vs.rubric, check=check_complete)
    return ToolGroup([*specs, *keel_builtin_tools(), complete])


def _context(sha: str, rubric: list[str], judge_model: str, w: int, h: int, background: str) -> dict[str, Any]:
    return {
        "workload": WORKLOAD,
        "reference_sha": sha,
        "rubric": rubric,
        "judge_model": judge_model,
        "width": w,
        "height": h,
        "background": background,
    }


def rebuild_session(
    s: Session, run: AgentRun, spec: engine.RunSpec, *, root: Path | None, client: llm.LlmClient | None
) -> RedrawSession:
    """Rebuild a run's session from its context by replaying its successful state-changing tool calls in order.

    A judge call is not asked again: its recorded outcome (kept or not, and whether it said done) is applied, so a
    restart or a parked batch cannot change a drawing the judge already ruled on."""
    c = spec.context
    sha = str(c["reference_sha"])
    _, png = artifacts.read_bytes(s, sha, root=root)
    vs = new_session(
        png,
        sha,
        width=int(c["width"]),
        height=int(c["height"]),
        rubric=list(c.get("rubric") or []),
        judge_model=str(c.get("judge_model") or settings.redraw_judge_model()),
        client=client,
        background=str(c.get("background") or "#ffffff"),
    )
    tools = build_tool_group(vs)
    events = list(s.scalars(select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.seq.asc())))
    results: dict[str, dict[str, Any]] = {}
    for ev in events:
        if ev.kind == "tool_result":
            payload = cast(dict[str, Any], json.loads(ev.payload_json))
            results[str(payload.get("id"))] = payload
    tctx = ToolContext(session=s, run_id=run.id, artifact_root=root)
    for ev in events:
        if ev.kind != "tool_call":
            continue
        call = cast(dict[str, Any], json.loads(ev.payload_json))
        name = str(call.get("name"))
        res = results.get(str(call.get("id")))
        if res is None or res.get("is_error") or name not in REPLAYED_TOOLS:
            continue
        if name == "judge":
            try:
                recorded = json.loads(str(res.get("text") or "{}"))
            except json.JSONDecodeError:
                continue
            vs.judgements += 1
            vs.apply_judgement(
                kept=bool(recorded.get("kept")),
                done=recorded.get("good_enough_to_stop") == "yes" and bool(recorded.get("kept")),
            )
            continue
        tools.execute(tctx, name, cast(dict[str, Any], call.get("arguments") or {}), endings_only=False)
    return vs


def tools_for_run(run: AgentRun, *, root: Path | None = None, llm_client: llm.LlmClient | None = None) -> ToolGroup:
    """Worker hook: the tool group for a redraw run, with its drawing rebuilt from the ledger."""
    s = object_session(run)
    if s is None:
        raise RuntimeError("A redraw run must be attached to a session to rebuild its tools.")
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    return build_tool_group(rebuild_session(s, run, spec, root=root, client=llm_client))


def latest_approved(s: Session, run_id: int) -> artifacts.ArtifactRef | None:
    """The last drawing the judge approved, as stored (`redraw_svg`), or None if none was."""
    from strataagent.models import Artifact

    row = s.scalars(
        select(Artifact)
        .where(Artifact.produced_by_run_id == run_id, Artifact.kind == "redraw_svg")
        .order_by(Artifact.created.desc(), Artifact.sha256)
    ).first()
    return artifacts.get_meta(s, row.sha256) if row is not None else None


def run_redraw(
    s: Session,
    reference_png: bytes,
    *,
    brief: str = "",
    criteria: list[str] | None = None,
    model: str | None = None,
    judge_model: str | None = None,
    priority: llm.Priority = "high",
    max_turns: int = 40,
    max_cost_usd: float = 2.0,
    background: str = "#ffffff",
    llm_client: llm.LlmClient | None = None,
    root: Path | None = None,
) -> RedrawResult:
    """Run a redraw of `reference_png` to the end (for `high` priority) and record the last approved drawing."""
    with Image.open(io.BytesIO(reference_png)) as im:
        width, height = im.size
    ref = artifacts.store_bytes(s, reference_png, kind="redraw_reference", media_type="image/png", root=root)
    rubric = list(criteria or DEFAULT_CRITERIA)
    judge_name = judge_model or settings.redraw_judge_model()
    # agent-design §4h rule 3: the judge is a different model from the author, checked on the resolved id.
    if judge_name == (model or settings.redraw_model()):
        raise ValueError(
            f"The judge and the author are both {judge_name}: pick a different judge model (--judge-model or the "
            "redraw_judge_model setting)."
        )
    client = llm_client or llm.StrataModelsClient(base_url=settings.models_url())
    vs = new_session(
        reference_png,
        ref.sha256,
        width=width,
        height=height,
        rubric=rubric,
        judge_model=judge_name,
        client=client,
        background=background,
    )
    tools = build_tool_group(vs)
    user = (
        f"Redraw the reference ({width}x{height} px, image ref artifact://{ref.sha256}) as a clean SVG."
        + (f"\nBrief: {brief}" if brief.strip() else "")
        + "\nCriteria you will be accounted for:\n"
        + "\n".join(f"- {c}" for c in rubric)
    )
    spec = engine.RunSpec(
        template_name=TEMPLATE,
        system_prompt=SYSTEM_PROMPT,
        model=model or settings.redraw_model(),
        priority=priority,
        initial_user_message=user,
        initial_image_refs=[ref.sha256],
        budgets=engine.RunBudgets(max_turns=max_turns, max_cost_usd=max_cost_usd),
        criteria=rubric,
        inject_promoted_learnings=True,
        context=_context(ref.sha256, rubric, judge_name, width, height, background),
    )
    run = engine.create_run(s, spec)
    t0 = time.monotonic()
    row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    while row.status in ("queued", "running"):
        row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    return finalize(s, row.id, root=root, seconds=time.monotonic() - t0)


def finalize(s: Session, run_id: int, *, root: Path | None = None, seconds: float = 0.0) -> RedrawResult:
    """The result of a finished (or parked) redraw run: the last approved drawing and what the judge cost."""
    del seconds
    summary = store.get_run(s, run_id)
    svg = latest_approved(s, run_id)
    notes: list[str] = []
    render_sha: str | None = None
    if svg is None:
        notes.append("No drawing was approved by the judge, so there is no result.")
    else:
        _, data = artifacts.read_bytes(s, svg.sha256, root=root)
        text = data.decode()
        svg_guard.validate_and_measure_svg(text, pure_vector=True)
        rendered = render.render_svg_to_png(text)
        render_sha = artifacts.store_bytes(
            s, rendered, kind="redraw_render", media_type="image/png", produced_by_run_id=run_id, root=root
        ).sha256
    if summary.status == "budget_exhausted":
        notes.append("The run stopped on its budget; the result is the last drawing the judge approved.")
    judged = s.query(AgentRun).filter(AgentRun.parent_run_id == run_id, AgentRun.template_name == judge.JUDGE_TEMPLATE)
    return RedrawResult(
        run=summary,
        svg_sha256=svg.sha256 if svg is not None else None,
        render_sha256=render_sha,
        judgements=judged.count() // 2,
        judge_cost_usd=judge.spend_note(s, run_id),
        approved=svg is not None,
        notes=notes,
    )
