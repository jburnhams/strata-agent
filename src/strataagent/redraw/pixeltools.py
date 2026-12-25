"""The redraw pixel tools: what to look at in a reference picture, what to trace from it, and whether things sit in the right place.

They were the tools of the redraw task (docs/still-redraw.md), which the Redraw kind of the authoring engine replaced; the
kind (`authoring/kinds/redraw.py`) offers them next to `write` and `edit`. They work on a `RedrawSession`: the reference, the
drawing the author has so far, and the white point a trace is cleaned with. Nothing here judges; the kind's judge does."""

import json
import re
import subprocess
from dataclasses import dataclass
from typing import Any, cast

from strata_python.svg import Drawing, Shape, render
from strata_python.svg import guard as svg_guard

from strataagent import artifacts
from strataagent.diagrams import fonts
from strataagent.redraw import colour, compare, lattice, motifs, overlay, parts
from strataagent.tools import ToolContext, ToolResult, ToolSpec

MAX_BATCH = 32
# Marks the backdrop a traced pattern lies on; no part id can be this.
GROUND = "~ground"


@dataclass
class RedrawSession:
    """What the pixel tools work on: the reference, the drawing so far and the white point traces are cleaned with."""

    reference_png: bytes
    reference_sha: str
    width: int
    height: int
    drawing: Drawing
    version: int = 1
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


def _render(d: Drawing) -> bytes:
    svg = d.to_svg()
    svg_guard.validate_and_measure_svg(svg, pure_vector=True)
    return render.render_svg_to_png(
        svg, width=d.width, height=d.height, font_files=fonts.font_files_for(d.font_family, None)
    )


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


def build_pixel_specs(vs: RedrawSession) -> list[ToolSpec]:
    """The pixel tools: what to look at, what to trace, whether things are in the right place."""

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

    def handle_list(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        return ToolResult(text=json.dumps({"version": vs.version, "shapes": vs.drawing.outline()}))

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
            read_only=False,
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
            read_only=False,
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
            read_only=False,
        ),
        ToolSpec(
            name="fit_lattice",
            description="Find the repeat of a pattern in a patch of the reference: two pitch vectors a and b and an origin, for a tile shape.",
            parameters={"type": "object", "properties": {"region": _REGION_PROP}},
            handler=handle_lattice,
            read_only=True,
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
            read_only=False,
        ),
    ]
    return specs
