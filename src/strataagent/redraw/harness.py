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
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from PIL import Image
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session
from strata_python.contracts import ApiModel
from strata_python.svg import Drawing, Shape, render, validate_shape
from strata_python.svg import guard as svg_guard

from strataagent import artifacts, engine, llm, retrospective, settings, store
from strataagent.builtins import keel_builtin_tools
from strataagent.models import AgentRun, RunEvent
from strataagent.redraw import colour, compare, judge, lattice, motifs, overlay, parts
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool

WORKLOAD = "redraw"
TEMPLATE = "redraw.draw"
REPLAYED_TOOLS: frozenset[str] = frozenset(
    {
        "add_shape",
        "edit_shape",
        "remove_shape",
        "rollback",
        "trace_parts",
        "judge",
        "trace_pattern",
        "set_white_point",
        "check_positions",
    }
)
DEFAULT_CRITERIA = ["The drawing reads as the same picture as the reference, redrawn cleanly."]
MAX_JUDGEMENTS = 12
MAX_BATCH = 32
# Marks the backdrop a traced pattern lies on; no part id can be this.
GROUND = "~ground"
# A thinking model spends its answer allowance on thought first: at the service's default it can answer nothing at all.
MAX_ANSWER_TOKENS = 16_000
# Every turn re-reads the conversation and its pictures; the cost budget is the real bound.
MAX_TOKENS_IN = 3_000_000

SYSTEM_PROMPT = """You redraw a reference picture as a clean SVG, built up from named shapes. You are not copying noise: the
reference may be soft, grainy or colour-shifted, and the result should read as the same picture, cleanly redrawn.

How to work. Turns are limited, so draw early and ask for several things at once: call several tools in one turn, and
use the list forms (`shapes`, `changes`, `regions`, `points`).
1. First turn: one `trace_parts` call naming every part you can see, with its box: the patterned ground ('pattern'),
   each sheet ('plain', and 'white': true on one that should be white), each picture ('flat'), each block of lettering
   ('ink'). Do not zoom or sample first: it draws everything in place and keeps close-ups of every part in view.
2. Look at the result, then call `judge`.
3. As soon as `judge` says the approved drawing is good enough to stop, call `Complete`; do not polish further.
   Otherwise fix only what reads wrong: `edit_shape` for colours and moves; trace a part again with other `colours` or a better
   box; where traced lettering is rough, add clean `path` strokes instead and let `judge` pick. `check_positions` (with
   apply=true) nudges shapes onto the reference; its scores are hints, not the verdict.
4. For what `trace_parts` does not cover: shapes are rect, ellipse, polygon, path, tile and scatter, and `compare` takes
   `regions` to zoom in on several places at once. After each meaningful step call `judge`. A second model decides
   whether the step made the drawing closer; if not, the harness reverts it, so try something different.
5. Whenever a tool made you repeat yourself, guess, or settle for less, call `ReportProblem` and say what tool would have
   done it. Finish with `Complete` only after `judge` says the approved drawing is good enough to stop, and account for
   every criterion with the evidence you saw.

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
    findings: list[retrospective.Finding] = Field(default_factory=lambda: [])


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
    gains: colour.Gains | None = None
    reference_edges: overlay.Mask | None = None

    def edges(self) -> overlay.Mask:
        if self.reference_edges is None:
            self.reference_edges = overlay.edges(self.reference_png)
        return self.reference_edges

    def clean(self, value: str) -> str:
        return colour.apply_gains(value, self.gains) if self.gains else value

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
            self.approved_done = self.approved_done or (
                done and self.approved_version > 0
            )  # a "same" verdict that is good enough settles an approved drawing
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


def _box(raw: Any) -> tuple[int, int, int, int]:
    found = _region({"region": raw})
    if found is None:
        raise ValueError("A region must be {x, y, width, height} or [x, y, width, height].")
    return found


def _boxes(raw: Any) -> list[tuple[int, int, int, int]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(cast(list[Any], raw)) > MAX_BATCH:
        raise ValueError(f"Give a list of at most {MAX_BATCH} regions.")
    return [_box(item) for item in cast(list[Any], raw)]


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

    def _sheet(ctx: ToolContext, regions: list[tuple[int, int, int, int]]) -> tuple[artifacts.ArtifactRef, bytes]:
        rendered = _render(vs.drawing)
        sheets = [compare.side_by_side(vs.reference_png, rendered, r) for r in regions or [None]]
        sheet = sheets[0] if len(sheets) == 1 else compare.stacked(sheets)
        return _store(ctx, sheet, kind="redraw_compare", media_type="image/png"), rendered

    def _changed(ctx: ToolContext, args: dict[str, Any], answer: dict[str, Any]) -> ToolResult:
        """The answer to a change, with the result shown unless `show` is false: a look costs no extra turn."""
        if args.get("show") is False:
            return ToolResult(text=json.dumps({**answer, "version": vs.version}))
        # The change is made: a look at it that fails must not report the change as failed, or a replay would drop it.
        try:
            ref, rendered = _sheet(ctx, [])
            position = overlay.score(vs.edges(), overlay.edges(rendered)).model_dump(mode="json")
        except Exception as e:  # whatever it was, the change stands
            return ToolResult(text=json.dumps({**answer, "version": vs.version, "not_shown": str(e)}))
        text = json.dumps({**answer, "version": vs.version, "position": position})
        return ToolResult(text=text, artifacts=[ref], image_refs=[ref.sha256])

    def handle_add(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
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
        return _changed(ctx, args, {"added": added, "shapes": len(work.shapes)})

    def handle_edit(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        items = _items(args, "id", "changes")
        if not items:
            return ToolResult(text="Error: pass 'id' with changes, or 'changes': a list of {id, ...}.", is_error=True)
        work = vs.drawing.model_copy(deep=True)
        try:
            for item in items:
                sid = str(item.get("id") or "")
                work.edit(sid, {k: v for k, v in item.items() if k not in ("id", "show")})
        except (ValueError, KeyError, TypeError) as e:
            return ToolResult(text=f"Error: {e.args[0] if e.args else e} Nothing was changed.", is_error=True)
        vs.drawing = work
        vs.snapshot()
        return _changed(ctx, args, {"edited": [str(i.get("id")) for i in items]})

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
        listed = [{**r.model_dump(mode="json"), **({"clean": vs.clean(r.colour)} if vs.gains else {})} for r in regions]
        return ToolResult(text=json.dumps({"regions": listed, "smaller_blobs_not_listed": small}))

    def handle_sample(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            region = _region(args)
            regions = _boxes(args.get("regions"))
            points: Any = args.get("points") or []
            if not isinstance(points, list) or len(cast(list[Any], points)) > MAX_BATCH:
                raise ValueError(f"points is a list of at most {MAX_BATCH} [x, y] pairs.")
            # A point is read as a small spot, so noise on one pixel does not decide its colour.
            spots = [(int(p[0]) - 2, int(p[1]) - 2, 5, 5) for p in cast(list[list[float]], points)]
        except (ValueError, TypeError, IndexError, KeyError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)

        def one(r: tuple[int, int, int, int] | None) -> dict[str, Any]:
            out = colour.sample_colour(vs.reference_png, r).model_dump(mode="json")
            return {**out, "clean": vs.clean(out["mean"])} if vs.gains else out

        if not regions and not spots:
            return ToolResult(text=json.dumps(one(region)))
        wanted = [*([region] if region else []), *regions, *spots]
        return ToolResult(text=json.dumps({"samples": [{"region": list(r), **one(r)} for r in wanted]}))

    def handle_white(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            region = _region(args)
            target = str(args.get("target") or "#eeece8")
            if region is None:
                raise ValueError("set_white_point needs the region of something that should be white.")
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", target):
                raise ValueError("target is a colour like #eeece8.")
            vs.gains = colour.white_gains(vs.reference_png, region, target)
        except ValueError as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        return ToolResult(
            text=json.dumps(
                {
                    "gains": [round(g, 3) for g in vs.gains],
                    "use": "colours, sample_colour and trace_pattern now give the clean colour: draw with that.",
                }
            )
        )

    def handle_trace(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            region = _region(args)
            exclude = _boxes(args.get("exclude"))
            groups = max(1, min(int(args.get("colours") or 4), 8))
        except (ValueError, TypeError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        found = motifs.find_motifs(vs.reference_png, region, exclude=exclude, groups=groups)
        if not found.instances:
            return ToolResult(
                text="No copies of a small thing stand out there. Try another region or fewer exclusions."
            )
        summary: dict[str, Any] = {
            "copies": len(found.instances),
            "typical_size": [found.median_w, found.median_h],
            "colours": [
                {
                    "group": g,
                    "copies": sum(1 for i in found.instances if i.group == g),
                    "seen": c,
                    "clean": vs.clean(c),
                    "hue": vs.clean(found.hues[g]),
                }
                for g, c in enumerate(found.groups)
            ],
        }
        fills = args.get("fills")
        if fills is not None and (not isinstance(fills, list) or len(cast(list[Any], fills)) < len(found.groups)):
            return ToolResult(
                text=f"Error: fills is a list of {len(found.groups)} colours, one per group in order.", is_error=True
            )
        paint = [str(f) for f in cast(list[Any], fills)] if fills else [vs.clean(h) for h in found.hues]
        motif = args.get("motif")
        if motif is None:
            summary["use"] = (
                "call again with 'motif': parts drawn around (0, 0) at the typical size, and an 'id', to draw all copies "
                "in each group's 'hue' colour, or give 'fills' to choose them."
            )
            return ToolResult(text=json.dumps(summary))
        typical = max(1.0, found.median_w * found.median_h) ** 0.5
        points = [
            [i.x, i.y, round(min(1.4, max(0.7, (i.w * i.h) ** 0.5 / typical)), 2), paint[i.group]]
            for i in found.instances
        ]
        work = vs.drawing.model_copy(deep=True)
        try:
            shape = Shape(
                id=str(args.get("id") or work.next_id()),
                kind="scatter",
                params={"motif": motif, "points": points},
                fill=paint[0],
            )
            at = args.get("at")
            work.add(shape, at=int(at) if isinstance(at, int) else None)
        except (ValueError, TypeError) as e:
            return ToolResult(text=f"Error: {e} Nothing was added.", is_error=True)
        vs.drawing = work
        vs.snapshot()
        return _changed(ctx, args, {**summary, "added": [shape.id]})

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

    def _parts(raw: Any) -> tuple[list[parts.Part], str | None]:
        if not isinstance(raw, list) or not 1 <= len(cast(list[Any], raw)) <= MAX_BATCH:
            raise ValueError(f"parts is a list of 1 to {MAX_BATCH} of {{id, box, how}}.")
        out: list[parts.Part] = []
        white: str | None = None
        for item in cast(list[Any], raw):
            d = cast(dict[str, Any], item) if isinstance(item, dict) else {}
            how = d.get("how")
            if how not in parts.HOWS or not d.get("id"):
                raise ValueError(f"Each part needs an id, a box and how: one of {', '.join(parts.HOWS)}.")
            box = d.get("box") or ([0, 0, vs.width, vs.height] if how == "pattern" else None)
            colours = int(d.get("colours") or (4 if how == "pattern" else 5))
            out.append(parts.Part(id=str(d["id"]), box=_box(box), how=how, colours=colours))
            if d.get("white") is True:
                white = str(d["id"])
        if len({p.id for p in out}) != len(out):
            raise ValueError("Part ids must differ.")
        return out, white

    def _paint_clean(shape: Shape) -> Shape:
        """A traced shape in the colours it would have had without the cast."""
        update: dict[str, Any] = {"fill": vs.clean(shape.fill)} if shape.fill else {}
        if shape.kind == "scatter":
            points = cast(list[list[Any]], shape.params["points"])
            update["params"] = {**shape.params, "points": [[*p[:3], vs.clean(p[3])] for p in points]}
        return shape.model_copy(update=update)

    def handle_parts(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        # A white point set by a call that then fails must not stay: a replay skips failed calls.
        gains = vs.gains
        try:
            wanted, white = _parts(args.get("parts"))
            if white is not None:
                vs.gains = colour.white_gains(vs.reference_png, next(p.box for p in wanted if p.id == white))
            # Ground first, then sheets, pictures on them, lettering on top: the order they lie in.
            rank = {"pattern": 0, "plain": 1, "flat": 2, "ink": 3}
            # A pattern leaves out whatever else is named now, and whatever was drawn as a box before.
            boxes = [
                (int(s.params["x"]), int(s.params["y"]), int(s.params["w"]), int(s.params["h"]))
                for s in vs.drawing.shapes
                if s.kind == "rect" and s.part != GROUND
            ]
            found: dict[str, motifs.Motifs] = {}
            work = vs.drawing.model_copy(deep=True)
            made: dict[str, int] = {}
            empty: list[str] = []
            for part in sorted(wanted, key=lambda p: (rank[p.how], -p.box[2] * p.box[3])):
                ground: Shape | None = None
                if part.how == "pattern":
                    others = [p.box for p in wanted if p.how != "pattern"] + boxes
                    shapes, found[part.id] = parts.pattern(vs.reference_png, part, others)
                    if shapes and not any(s.part == GROUND for s in work.shapes):
                        x, y, w, h = part.box
                        behind = parts.ground_colour(vs.reference_png, part.box, others)
                        taken = {p.id for p in wanted} | {s.id for s in work.shapes}
                        name = next(n for n in ("ground", "ground-under", work.next_id()) if n not in taken)
                        ground = Shape(
                            id=name, kind="rect", params={"x": x, "y": y, "w": w, "h": h}, fill=behind, part=GROUND
                        )
                elif part.how == "plain":
                    shapes = parts.plain(vs.reference_png, part)
                elif part.how == "flat":
                    shapes = parts.flat(vs.reference_png, part)
                else:
                    shapes = parts.ink(vs.reference_png, part)
                if not shapes:
                    empty.append(part.id)
                    continue
                if ground is not None:
                    work.add(_paint_clean(ground), at=0)
                # Tracing a part again replaces it where it lies.
                # Its own shapes, or one drawn by hand under its name. Another part's layer that happens to share the name is
                # left alone, and adding over it is refused.
                old = [
                    i for i, s in enumerate(work.shapes) if s.part == part.id or (s.part is None and s.id == part.id)
                ]
                work.shapes = [s for i, s in enumerate(work.shapes) if i not in old]
                at = old[0] if old else len(work.shapes)
                for n, shape in enumerate(shapes):
                    work.add(_paint_clean(shape).model_copy(update={"part": part.id}), at=at + n)
                made[part.id] = len(shapes)
        except (ValueError, TypeError, RuntimeError, StopIteration, OSError, subprocess.SubprocessError) as e:
            vs.gains = gains
            return ToolResult(text=f"Error: {e} Nothing was drawn.", is_error=True)
        vs.drawing = work
        vs.snapshot()
        answer: dict[str, Any] = {
            "drawn": made,
            "nothing_found": empty,
            "layers": {s.id: s.fill for s in work.shapes if s.kind != "scatter"},
            "patterns": {
                k: {"copies": len(v.instances), "colours": sorted({vs.clean(c) for c in v.hues})}
                for k, v in found.items()
            },
            "next": (
                "Fix only what reads wrong: edit_shape changes a layer's fill (a pattern's colours with 'recolour': "
                "{old: new}), or remove traced lettering and draw cleaner strokes. Then judge."
            ),
        }
        result = _changed(ctx, args, answer)
        if args.get("show") is not False:
            try:
                sheet = _store(
                    ctx,
                    parts.close_ups(vs.reference_png, wanted, found, vs.clean),
                    kind="redraw_compare",
                    media_type="image/png",
                )
            except Exception as e:  # the trace stands
                result.text = json.dumps({**json.loads(result.text), "close_ups_not_shown": str(e)})
                return result
            result.artifacts.append(sheet)
            # Kept in view for the whole run, so no part has to be zoomed in on again.
            result.pinned_image_refs.append(sheet.sha256)
        return result

    def handle_compare(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            region = _region(args)
            regions = [*([region] if region else []), *_boxes(args.get("regions"))]
            ref, rendered = _sheet(ctx, regions)
        except (ValueError, svg_guard.SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        hints = compare.hints(vs.reference_png, rendered)
        drawn = overlay.edges(rendered)
        positions = [
            {**({"region": list(r)} if r else {}), **overlay.score(vs.edges(), drawn, r).model_dump(mode="json")}
            for r in [None, *regions]
        ]
        note = "Panels left to right: reference, your drawing, difference (dark where they agree); one row per region."
        return ToolResult(
            text=json.dumps(
                {"version": vs.version, "hints": hints.model_dump(mode="json"), "position": positions, "panels": note}
            ),
            artifacts=[ref],
            image_refs=[ref.sha256],
        )

    def _alone(shape: Shape) -> overlay.Mask:
        """The outline one shape draws by itself, in a grey that shows on white whatever its own colour is."""
        params = shape.params
        if shape.kind == "scatter":

            def grey(part: dict[str, Any]) -> dict[str, Any]:
                return {k: ("#404040" if k in ("fill", "stroke") and v else v) for k, v in part.items()}

            motif = params["motif"]
            parts_in = cast(list[dict[str, Any]], motif if isinstance(motif, list) else [motif])
            points = cast(list[list[Any]], params["points"])
            params = {"motif": [grey(p) for p in parts_in], "points": [p[:3] for p in points]}
        flat = shape.model_copy(
            update={
                "params": params,
                "fill": "#404040" if shape.fill else None,
                "stroke": "#404040" if shape.stroke else None,
                "opacity": 1.0,
            }
        )
        return overlay.edges(_render(Drawing(width=vs.width, height=vs.height, shapes=[flat])))

    def handle_positions(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            region = _region(args)
            raw = args.get("ids")
            if raw is not None and not isinstance(raw, list):
                raise ValueError("ids is a list of shape ids.")
            if raw is None:
                shapes = [s for s in vs.drawing.shapes if s.kind not in ("tile", "scatter")][:MAX_BATCH]
            else:
                # Each shape once, or an applied move would be applied twice.
                names = list(dict.fromkeys(str(i) for i in cast(list[Any], raw)))
                shapes = [vs.drawing.find(n) for n in names[:MAX_BATCH]]
            fits = [f for s in shapes if (f := overlay.best_move(vs.edges(), _alone(s), s.id)) is not None]
            moved: list[str] = []
            if args.get("apply") is True:
                work = vs.drawing.model_copy(deep=True)
                for f in fits:
                    # Only a clear gain is taken: a shape that matches nothing anywhere is left where it was put.
                    if f.move != (0, 0) and f.match_after >= 0.5 and f.match_after >= f.match + 0.15:
                        work.edit(f.id, {"dx": f.move[0], "dy": f.move[1]})
                        moved.append(f.id)
                if moved:
                    vs.drawing = work
                    vs.snapshot()
        except (ValueError, KeyError, OSError, svg_guard.SvgValidationError) as e:
            return ToolResult(text=f"Error: {e.args[0] if e.args else e}", is_error=True)
        answer: dict[str, Any] = {
            "version": vs.version,
            "shapes": [f.model_dump(mode="json") for f in sorted(fits, key=lambda f: f.match)],
            "moved": moved,
            "picture": "green: edge in place; red: only in the reference; blue: only in your drawing.",
        }
        # As with a change: once moves are applied, a failure to score or show them is not a failure of the call.
        try:
            drawn = overlay.edges(_render(vs.drawing))
            answer["position"] = overlay.score(vs.edges(), drawn, region).model_dump(mode="json")
            if args.get("show") is False:
                return ToolResult(text=json.dumps(answer))
            ref = _store(ctx, overlay.picture(vs.edges(), drawn, region), kind="redraw_compare", media_type="image/png")
        except Exception as e:  # applied moves stand
            return ToolResult(text=json.dumps({**answer, "not_shown": str(e)}))
        return ToolResult(text=json.dumps(answer), artifacts=[ref], image_refs=[ref.sha256])

    def _after_judge(kept: bool) -> str:
        """What to do next: once the approved drawing is good enough, finishing beats polishing."""
        finish = (
            "Call Complete now with status 'done' and one criteria entry for EACH of these, each with the criterion's "
            "exact text, status 'met' (or the truth) and evidence: " + " | ".join(vs.rubric)
        )
        if vs.approved_done:
            return ("" if kept else "That step was reverted. ") + "The approved drawing is good enough. " + finish
        return "" if kept else "Your step was reverted to the last approved drawing. Try a different change."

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
        try:
            verdict = judge.judge_step(
                ctx,
                reference_sha=vs.reference_sha,
                previous_sha=prev_ref.sha256,
                candidate_sha=cand_ref.sha256,
                rubric=vs.rubric,
                model=vs.judge_model,
                client=vs.client,
            )
        except judge.JudgeFailed as e:
            return ToolResult(
                text=f"Error: the judge could not run: {e}. Your drawing is unchanged and not yet approved.",
                is_error=True,
            )
        vs.judgements += 1
        vs.last = verdict
        kept = verdict.verdict == "better"
        vs.apply_judgement(kept=kept, done=judge.settles(verdict.verdict, verdict.done, kept))
        # In the result, so the run's own record says which drawing each verdict accepted.
        accepted = (
            [_store(ctx, vs.approved.to_svg().encode(), kind="redraw_svg", media_type="image/svg+xml")] if kept else []
        )
        return ToolResult(
            artifacts=accepted,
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
                    "note": _after_judge(kept),
                }
            ),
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
        "clip: [x, y, w, h]} repeats the motif on a lattice inside the clip. scatter: {motif: one part or a list of parts "
        "{kind, params, fill?, stroke?}, points: [[x, y, scale?, '#hex'?]]}; a part with no fill takes the point's colour."
    )
    show_prop: dict[str, Any] = {
        "show": {"type": "boolean", "description": "Show reference | drawing | difference afterwards (default true)."}
    }
    regions_prop: dict[str, Any] = {"type": "array", "items": _REGION_PROP, "maxItems": MAX_BATCH}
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
            description="The mean and dominant flat colours of spots or crops of the reference: ask for all you need at once with 'regions' or 'points'.",
            parameters={
                "type": "object",
                "properties": {
                    "region": _REGION_PROP,
                    "regions": regions_prop,
                    "points": {"type": "array", "items": {"type": "array"}, "description": "[[x, y], ...]"},
                },
            },
            handler=handle_sample,
            read_only=True,
        ),
        ToolSpec(
            name="trace_parts",
            description=(
                "Trace the whole picture in one call. Name each part with its box [x, y, w, h] and how: 'plain' (a sheet of "
                "one colour), 'flat' (a picture, as posterised colour layers), 'ink' (lettering or line work, its dark "
                "strokes), 'pattern' (a repeated motif such as wallpaper; box may be left out, other parts are skipped). "
                "'white': true on the part that should be white undoes a colour cast. Everything is drawn in place, and "
                "close-ups of every part stay in view. Calling again with the same id redoes that part."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "parts": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "box": {"type": "array", "items": {"type": "integer"}},
                                "how": {"type": "string", "enum": list(parts.HOWS)},
                                "colours": {"type": "integer", "minimum": 1, "maximum": 12},
                                "white": {"type": "boolean"},
                            },
                            "required": ["id", "how"],
                        },
                    },
                    **show_prop,
                },
                "required": ["parts"],
            },
            handler=handle_parts,
        ),
        ToolSpec(
            name="set_white_point",
            description="Undo a colour cast: name a plain area that should be white (paper). Colour answers then also give the clean colour.",
            parameters={
                "type": "object",
                "properties": {"region": _REGION_PROP, "target": {"type": "string", "description": "Default #eeece8."}},
                "required": ["region"],
            },
            handler=handle_white,
        ),
        ToolSpec(
            name="trace_pattern",
            description=(
                "Find every copy of a small repeated thing (a wallpaper's motif) in a region, with each copy's place, size and "
                "colour. Without 'motif' it reports them; with 'motif' it draws one on every copy as a single scatter shape."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "region": _REGION_PROP,
                    "exclude": {
                        **regions_prop,
                        "description": "Boxes to ignore, such as a sheet lying on the pattern.",
                    },
                    "colours": {"type": "integer", "minimum": 1, "maximum": 8},
                    "fills": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "A colour per group, in order.",
                    },
                    "motif": {
                        "description": "One part or a list of {kind, params, fill?} around (0, 0) at typical size."
                    },
                    "id": {"type": "string"},
                    "at": {"type": "integer"},
                    **show_prop,
                },
            },
            handler=handle_trace,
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
                    "kind": {"type": "string", "enum": ["rect", "ellipse", "polygon", "path", "tile", "scatter"]},
                    "params": {"type": "object"},
                    **_PAINT_PROPS,
                    "at": {"type": "integer", "description": "Optional position in the stack (0 = bottom)."},
                    "shapes": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "Several shapes, each as above.",
                    },
                    **show_prop,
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
                    "recolour": {"type": "object", "description": "A pattern's colours: {old: new}."},
                    "z": {"type": ["string", "integer"]},
                    "changes": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "Several edits, each with an id.",
                    },
                    **show_prop,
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
            description="Render the drawing and show reference | drawing | difference side by side, with rough colour-difference hints. Optional region, or several 'regions' to zoom in on at once.",
            parameters={"type": "object", "properties": {"region": _REGION_PROP, "regions": regions_prop}},
            handler=handle_compare,
            read_only=True,
        ),
        ToolSpec(
            name="check_positions",
            description=(
                "Are things in the right place? Lays the reference's outlines over your drawing's, scores them, and says for "
                "each shape how well it sits and which move would sit it better. apply=true makes the clear moves for you."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Default: every shape but patterns.",
                    },
                    "region": _REGION_PROP,
                    "apply": {"type": "boolean"},
                    **show_prop,
                },
            },
            handler=handle_positions,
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


def _context(
    sha: str, rubric: list[str], judge_model: str, w: int, h: int, background: str, retrospect: bool = True
) -> dict[str, Any]:
    return {
        "workload": WORKLOAD,
        "reference_sha": sha,
        "rubric": rubric,
        "judge_model": judge_model,
        "width": w,
        "height": h,
        "background": background,
        "retrospect": retrospect,
    }


def analyse_once(
    s: Session,
    run: AgentRun,
    *,
    client: llm.LlmClient,
    tools: ToolGroup | None = None,
    root: Path | None = None,
) -> list[retrospective.Finding]:
    """The after-run analysis of a finished redraw run, once: whoever finishes the run (the command, or the worker for
    a parked one) may call it. Nothing is done for an unfinished run, one that opted out or one already analysed."""
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    if (
        spec.context.get("workload") != WORKLOAD
        or not spec.context.get("retrospect", True)
        or run.status not in engine.TERMINAL_STATUSES
        or retrospective.analysed(s, run.id)
    ):
        return []
    return retrospective.analyse(
        s,
        run.id,
        client=client,
        model=settings.retrospective_model(),
        tools_offered=tools.advertised_schemas() if tools else None,
        artifact_root=root,
    )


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
                done=judge.settles(
                    recorded.get("verdict"), recorded.get("good_enough_to_stop"), bool(recorded.get("kept"))
                ),
            )
            continue
        arguments = cast(dict[str, Any], call.get("arguments") or {})
        # `show` only draws a picture of the result; a replay wants the state, not the pictures again.
        replayed = tools.execute(tctx, name, {**arguments, "show": False}, endings_only=False)
        if replayed.is_error:
            # Going on would hang later verdicts on a drawing that is not the one they judged.
            raise RuntimeError(f"Could not rebuild the drawing: {name} failed on replay: {replayed.text}")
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
    accepted = store.accepted_drawings(s, run_id)
    return artifacts.get_meta(s, accepted[-1]) if accepted else None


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
    retrospect: bool = True,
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
        + f"\nYou have {max_turns} turns."
    )
    spec = engine.RunSpec(
        template_name=TEMPLATE,
        system_prompt=SYSTEM_PROMPT,
        model=model or settings.redraw_model(),
        priority=priority,
        initial_user_message=user,
        initial_image_refs=[ref.sha256],
        max_tokens=MAX_ANSWER_TOKENS,
        budgets=engine.RunBudgets(max_turns=max_turns, max_cost_usd=max_cost_usd, max_tokens_in=MAX_TOKENS_IN),
        criteria=rubric,
        inject_promoted_learnings=True,
        context=_context(ref.sha256, rubric, judge_name, width, height, background, retrospect),
    )
    run = engine.create_run(s, spec)
    t0 = time.monotonic()
    row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    while row.status in ("queued", "running"):
        row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    result = finalize(s, row.id, root=root, seconds=time.monotonic() - t0)
    # Every finished run is looked over, one that ran out of turns or failed included.
    try:
        result.findings = analyse_once(s, row, client=client, tools=tools, root=root)
    except (RuntimeError, ValueError, llm.LlmError) as e:
        result.notes.append(f"The after-run analysis failed: {e}")
    return result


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
    # Verdicts, not judge runs: an answer that had to be asked again, or one that never came, is not a judgement.
    verdicts = [
        cast(dict[str, Any], json.loads(e.payload_json))
        for e in s.scalars(select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.kind == "tool_result"))
    ]
    return RedrawResult(
        run=summary,
        svg_sha256=svg.sha256 if svg is not None else None,
        render_sha256=render_sha,
        judgements=sum(1 for v in verdicts if v.get("name") == "judge" and not v.get("is_error")),
        judge_cost_usd=judge.spend_note(s, run_id),
        approved=svg is not None,
        notes=notes,
    )
