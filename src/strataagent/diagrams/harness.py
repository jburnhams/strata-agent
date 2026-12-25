"""The diagram run: draw a picture from a written brief, shape by shape, keeping only what a second model approves.

The third task on Keel Core after vectorisation and redraw, and the one a lesson, a story scene or a map is drawn
with. It starts from words, not a picture (`brief.py`), so it keeps the redraw task's drawing model, step discipline
and judge pattern and drops everything that compares with a reference image. Nothing here is specific to one picture.

Rules this module enforces so a prompt does not have to:
- the run's result is the **last judge-approved drawing**; a budget stop records that and never a step the judge
  rejected. A run the judge approved nothing in falls back to the drawn version the code checks like best, flagged
  `unapproved` (`best_unapproved`): a result to compare, never one the judge accepted;
- the model draws with tools that make named shapes whose ids are the brief's element ids; every change is checked
  before it is made (colours inside the brief's palette, no word that is not a listed label) so a step that breaks the
  brief never exists to be judged;
- a step that is not `better` is reverted by the harness, and so is one the judge likes that **breaks a position that
  held in the approved drawing**: the judge sees a picture, a number sees a box (`checks.py`);
- `Complete(done)` needs every requirement accounted for as `met` (the brief's requirements, frozen at the start),
  a judge verdict that the approved drawing is good enough to stop, and every code check passing on it. When the judge
  gives the same complaint three times in a row (no progress), the author may end with `Complete(blocked)` instead; the
  result says `stalled` on that complaint and is never a pass;
- every state change is replayable from the event ledger, and a judge call is replayed from its recorded outcome, never
  asked again."""

import io
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

from PIL import Image
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session
from strata_python.contracts import ApiModel
from strata_python.svg import Drawing, Shape, render, validate_shape
from strata_python.svg import guard as svg_guard

from strataagent import artifacts, clients, engine, llm, retrospective, settings, store
from strataagent.builtins import keel_builtin_tools
from strataagent.diagrams import (
    checks,
    components,
    fonts,
    gold,
    judge,
    profiles,
    sections,
    svg_harness,
    svgsource,
    universal,
)
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun, RunEvent
from strataagent.settings import is_free_group
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool

WORKLOAD = "diagram"
TEMPLATE = "diagram.draw"
REPLAYED_TOOLS: frozenset[str] = frozenset({"add_shape", "edit_shape", "remove_shape", "rollback", "judge"})
MAX_JUDGEMENTS = 12
MAX_BATCH = 32
# A thinking model spends its answer allowance on thought first: at the service's default it can answer nothing at all.
MAX_ANSWER_TOKENS = 16_000
MAX_TOKENS_IN = 3_000_000
# Text a font must draw for a font file to count as providing the brief's family.
_FONT_PROBE = "Hamburgefonstiv"

SYSTEM_PROMPT = """You draw a diagram from a written brief, built up from named shapes, so it is clean and exact: flat colours, clear
shapes, readable labels. The brief says what is in it (each element has an id), where things sit, which colours and
which words you may use, and the requirements you will be accounted for.

How to work. Turns are limited, so draw early and ask for several things at once: call several tools in one turn and
use the list forms (`shapes`, `changes`, `ids`).
1. First turn: one `add_shape` call with every element, background first. Give each element the shape id the brief
   gives it. An element made of several shapes uses `<id>__<part>` for the extra ones (e.g. `hen__wing`); the box of
   all of them together is what the position checks measure. Coordinates are pixels, origin top-left, the picture's size
   is in the brief. Draw the sizes and places the brief asks for; leave clear space between things.
2. Look at the picture each change returns. Then call `check`: code measures the drawing against the brief (every
   element and label present, positions, palette) and says exactly what is wrong. Fix those before you ask for a judgement.
3. Call `judge`: a second model decides whether the drawing is now closer to meeting the requirements than the last approved
   one. If not, the harness puts the approved drawing back, so try something different. It says which requirement and
   which shape need work most, and whether the approved drawing is good enough to stop.
4. As soon as `judge` says good enough to stop and `check` finds nothing, call `Complete`; do not polish further. Account
   for every requirement with the evidence you saw, using its text exactly as given.
5. Whenever a tool made you repeat yourself, guess, or settle for less, call `ReportProblem` and say what tool would have done it.

Shapes: rect {x, y, w, h, rx?}, ellipse {cx, cy, rx, ry}, polygon {points: [[x, y], ...]}, path {d: 'M 0 0 L 10 10 Z'},
text {x, y, size, text, anchor?: start|middle|end} (a label: the words must be listed in the brief; y is the baseline),
and tile / scatter for repeats. Colours are hex like #c8b89a, and only the brief's colours may be used if it lists any."""

_SHAPE_DOC = (
    "Shapes by kind. rect: params {x, y, w, h, rx?}. ellipse: {cx, cy, rx, ry}. polygon: {points: [[x, y], ...]}. "
    "path: {d: 'M 0 0 L 10 10 ...'} (a filled outline; curves with C, Q, A). text: {x, y, size, text, anchor?} one short label, "
    "y is its baseline. tile: {motif: {kind, params} drawn around (0, 0), origin: [x, y], a: [x, y], b: [x, y], clip: [x, y, w, h]} "
    "repeats a motif on a lattice. scatter: {motif: one part or a list of parts, points: [[x, y, scale?, '#hex'?]]}."
)

_PAINT_PROPS: dict[str, Any] = {
    "fill": {"type": ["string", "null"], "description": "Hex colour like #c8b89a, or null for none."},
    "stroke": {"type": ["string", "null"], "description": "Hex colour or null."},
    "stroke_width": {"type": "number", "minimum": 0},
    "opacity": {"type": "number", "minimum": 0, "maximum": 1},
}


class DiagramResult(ApiModel):
    """What a diagram run produced."""

    run: engine.RunSummary
    svg_sha256: str | None = None
    render_sha256: str | None = None
    judgements: int = 0
    judge_cost_usd: float = 0.0
    approved: bool = False
    # The run ended (status blocked, by the author's own Complete) on a complaint the judge kept repeating, without the judge's approval: what that complaint was.
    stalled: str = ""
    # No drawing was approved, so `svg_sha256` is the version the code checks like best (see `best_unapproved`): a result to
    # compare, never one the judge accepted.
    unapproved: bool = False
    # What the code checks still find wrong on the approved drawing: empty when it meets the brief as far as code can tell.
    problems: list[str] = Field(default_factory=lambda: [])
    # The universal-checks quality of the approved drawing, 0 to 1 (svg arm only; see `universal.py`).
    quality: float | None = None
    notes: list[str] = Field(default_factory=lambda: [])
    findings: list[retrospective.Finding] = Field(default_factory=lambda: [])


@dataclass
class DiagramSession:
    """Working state of one diagram run: the drawing, its snapshots, and the last approved drawing."""

    brief: DiagramBrief
    font_files: list[str]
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

    def report(self, d: Drawing | None = None) -> checks.CheckReport:
        return checks.check_drawing(d or self.drawing, self.brief, self.font_files)

    def approved_report(self) -> checks.CheckReport:
        """The code checks of the approved drawing."""
        return self.report(self.approved)


def new_session(
    brief: DiagramBrief,
    *,
    font_files: list[str],
    judge_model: str,
    client: llm.LlmClient | None,
    initial: Drawing | None = None,
) -> DiagramSession:
    blank = initial or Drawing(
        width=brief.width, height=brief.height, background=brief.background, font_family=brief.font_family
    )
    s = DiagramSession(
        brief=brief,
        font_files=font_files,
        judge_model=judge_model,
        client=client,
        drawing=blank,
        approved=blank.model_copy(deep=True),
    )
    s.snapshots[1] = blank.model_copy(deep=True)
    return s


def resolve_fonts(brief: DiagramBrief, given: list[str] | None) -> list[str]:
    """The font files a run renders with (see `fonts.font_files_for`)."""
    return fonts.font_files_for(brief.font_family, given, settings.diagram_font())


def check_fonts(brief: DiagramBrief, font_files: list[str]) -> None:
    """Refuse a run that prints labels with no font to print them in: the renderer never uses system fonts, so every
    label would draw as nothing and the judge would be asked about a picture with blank labels."""
    if not brief.labels:
        return
    if not font_files:
        raise ValueError(
            f"The brief has labels in {brief.font_family!r}, which is not a bundled family ({', '.join(fonts.BUNDLED)}), and no font file was "
            "given: pass --font FILE.ttf (or set diagram_font). The renderer never uses system fonts, so a label draws nothing without one."
        )
    for f in font_files:
        if not Path(f).is_file():
            raise ValueError(f"No such font file: {f}")
    probe = Drawing(width=260, height=60, font_family=brief.font_family)
    probe.add(Shape(id="probe", kind="text", params={"x": 6, "y": 40, "size": 32, "text": _FONT_PROBE}, fill="#000000"))
    if checks.drawn_box(probe, probe.shapes, font_files) is None:
        raise ValueError(
            f"The font files given do not provide the family {brief.font_family!r}: a label in it draws nothing. "
            "Set the brief's font_family to the family name inside the font file."
        )


def _render(vs: DiagramSession, d: Drawing) -> bytes:
    svg = d.to_svg()
    svg_guard.validate_and_measure_svg(svg, pure_vector=True)
    return render.render_svg_to_png(svg, width=d.width, height=d.height, font_files=vs.font_files)


def crop_png(png: bytes, region: tuple[int, int, int, int]) -> bytes:
    with Image.open(io.BytesIO(png)) as im:
        x, y, w, h = region
        box = (max(0, x), max(0, y), min(im.width, x + w), min(im.height, y + h))
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError("That region is outside the picture.")
        part = im.crop(box)
        scale = max(1.0, 480 / max(part.size))
        part = part.resize((round(part.width * scale), round(part.height * scale)), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        part.save(out, format="PNG")
        return out.getvalue()


def store_artifact(ctx: ToolContext, data: bytes, *, kind: str, media_type: str) -> artifacts.ArtifactRef:
    return artifacts.store_bytes(
        ctx.session, data, kind=kind, media_type=media_type, produced_by_run_id=ctx.run_id, root=ctx.artifact_root
    )


def _items(args: dict[str, Any], one: str, many: str) -> list[dict[str, Any]]:
    """Lenient single-or-batch input (agent-design tools §semantics): the object itself, or a list under `many`."""
    raw = args.get(many)
    if isinstance(raw, list):
        return [cast(dict[str, Any], i) for i in cast(list[Any], raw) if isinstance(i, dict)]
    return [args] if args.get(one) is not None or one == "shape" else []


def parse_region(raw: Any) -> tuple[int, int, int, int] | None:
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
        raise ValueError("region must be {x, y, width, height} or [x, y, width, height] in picture pixels.") from e
    if w <= 0 or h <= 0:
        raise ValueError("region needs width > 0 and height > 0.")
    return x, y, w, h


def _refusals(d: Drawing, brief: DiagramBrief) -> list[str]:
    """What a change may not leave in the drawing: a colour outside the palette, a word that is not a listed label."""
    return [*checks.palette_problems(d, brief), *checks.word_problems(d.words(), brief)]


def build_tool_group(vs: DiagramSession) -> ToolGroup:
    """The drawing tools, the code check, the judge, and `Complete` with the frozen requirements and the judge's word."""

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

    def _changed(ctx: ToolContext, args: dict[str, Any], answer: dict[str, Any]) -> ToolResult:
        """The answer to a change, with the result shown unless `show` is false: a look costs no extra turn."""
        if args.get("show") is False:
            return ToolResult(text=json.dumps({**answer, "version": vs.version}))
        # The change is made: a look at it that fails must not report the change as failed, or a replay would drop it.
        try:
            ref = store_artifact(ctx, _render(vs, vs.drawing), kind="diagram_render", media_type="image/png")
        except Exception as e:  # whatever it was, the change stands
            return ToolResult(text=json.dumps({**answer, "version": vs.version, "not_shown": str(e)}))
        return ToolResult(text=json.dumps({**answer, "version": vs.version}), artifacts=[ref], image_refs=[ref.sha256])

    def _commit(work: Drawing) -> list[str]:
        """Make `work` the drawing unless it breaks a rule of the brief; the refusals if so."""
        refused = _refusals(work, vs.brief)
        if refused:
            return refused
        try:
            work.to_svg()
        except ValueError as e:
            return [str(e)]
        vs.drawing = work
        vs.snapshot()
        return []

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
        refused = _commit(work)
        if refused:
            return ToolResult(text="Error: " + " ".join(refused) + " Nothing was added.", is_error=True)
        return _changed(ctx, args, {"added": added, "shapes": len(work.shapes)})

    def handle_edit(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        items = _items(args, "id", "changes")
        if not items:
            return ToolResult(text="Error: pass 'id' with changes, or 'changes': a list of {id, ...}.", is_error=True)
        work = vs.drawing.model_copy(deep=True)
        try:
            for item in items:
                work.edit(str(item.get("id") or ""), {k: v for k, v in item.items() if k not in ("id", "show")})
        except (ValueError, KeyError, TypeError) as e:
            return ToolResult(text=f"Error: {e.args[0] if e.args else e} Nothing was changed.", is_error=True)
        refused = _commit(work)
        if refused:
            return ToolResult(text="Error: " + " ".join(refused) + " Nothing was changed.", is_error=True)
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

    def handle_render(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            region = parse_region(args.get("region"))
            png = _render(vs, vs.drawing)
            if region is not None:
                png = crop_png(png, region)
        except (ValueError, svg_guard.SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        ref = store_artifact(ctx, png, kind="diagram_render", media_type="image/png")
        return ToolResult(text=json.dumps({"version": vs.version}), artifacts=[ref], image_refs=[ref.sha256])

    def handle_check(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        try:
            rep = vs.report()
        except (ValueError, svg_guard.SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        return ToolResult(
            text=json.dumps(
                {
                    "ok": rep.ok,
                    "problems": rep.problems,
                    "missing_elements": rep.missing,
                    "positions": [r.model_dump(mode="json") for r in rep.relations],
                    "boxes": {k: [round(x) for x in v] for k, v in rep.boxes.items()},
                    "version": vs.version,
                }
            )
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
            held = {r.sentence for r in vs.report(vs.approved).relations if r.holds}
            now = vs.report()
            candidate = _render(vs, vs.drawing)
            previous = _render(vs, vs.approved)
        except (ValueError, svg_guard.SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        # A position that held in the approved drawing and no longer does is a regression a number can see: no judge
        # is asked, so a step cannot be liked for a prettier picture that moved something where it was told to be.
        broken = sorted(held - {r.sentence for r in now.relations if r.holds})
        if broken:
            vs.apply_judgement(kept=False, done=False)
            return ToolResult(
                text=json.dumps(
                    {
                        "verdict": "reverted",
                        "kept": False,
                        "reason": "Your step broke a position the approved drawing had right: "
                        + "; ".join(broken)
                        + ".",
                        "approved_version": vs.approved_version,
                        "version": vs.version,
                        "judgements_left": MAX_JUDGEMENTS - vs.judgements,
                        "note": "The approved drawing is back. Make the change in a way that keeps those positions.",
                    }
                )
            )
        cand_ref = store_artifact(ctx, candidate, kind="diagram_render", media_type="image/png")
        prev_ref = store_artifact(ctx, previous, kind="diagram_render", media_type="image/png")
        try:
            verdict = judge.judge_step(
                ctx,
                reference_sha=None,
                previous_sha=prev_ref.sha256,
                candidate_sha=cand_ref.sha256,
                rubric=vs.brief.rubric(),
                model=vs.judge_model,
                client=vs.client,
                prompt=judge.JUDGE_PROMPT,
                template=judge.JUDGE_TEMPLATE,
                context=vs.brief.context(),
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
            [store_artifact(ctx, vs.approved.to_svg().encode(), kind="diagram_svg", media_type="image/svg+xml")]
            if kept
            else []
        )
        outstanding = vs.report(vs.approved).problems if kept else now.problems
        return ToolResult(
            artifacts=accepted,
            text=json.dumps(
                {
                    "verdict": verdict.verdict,
                    "kept": kept,
                    "good_enough_to_stop": verdict.done,
                    "worst_part": verdict.worst_part,
                    "worst_element": verdict.worst_element,
                    "reason": verdict.reason,
                    "code_problems_left": outstanding,
                    "approved_version": vs.approved_version,
                    "version": vs.version,
                    "judgements_left": MAX_JUDGEMENTS - vs.judgements,
                    "note": ""
                    if kept
                    else "Your step was reverted to the last approved drawing. Try a different change.",
                }
            ),
        )

    def check_complete(_args: dict[str, Any]) -> list[str]:
        if not vs.approved.shapes:
            return ["Nothing has been approved yet: build the drawing and call judge."]
        problems: list[str] = []
        if not vs.approved_done:
            problems.append(
                "The last judge verdict did not say the approved drawing is good enough to stop. Act on its worst_part, then call judge."
            )
        try:
            problems += vs.report(vs.approved).problems
        except (ValueError, svg_guard.SvgValidationError) as e:
            problems.append(str(e))
        return problems

    show_prop: dict[str, Any] = {
        "show": {"type": "boolean", "description": "Show the drawing afterwards (default true)."}
    }
    specs = [
        ToolSpec(
            name="add_shape",
            description=f"Add one shape, or several as 'shapes' (all or none). Later shapes draw on top. {_SHAPE_DOC}",
            parameters={
                "type": "object",
                "properties": {
                    "id": {
                        "type": "string",
                        "description": "The brief's element id, or `<id>__<part>`; generated if omitted.",
                    },
                    "kind": {
                        "type": "string",
                        "enum": ["rect", "ellipse", "polygon", "path", "text", "tile", "scatter"],
                    },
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
            read_only=False,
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
                    **show_prop,
                },
            },
            handler=handle_edit,
            read_only=False,
        ),
        ToolSpec(
            name="remove_shape",
            description="Remove one shape by id, or several as 'ids'.",
            parameters={
                "type": "object",
                "properties": {"id": {"type": "string"}, "ids": {"type": "array", "items": {"type": "string"}}},
            },
            handler=handle_remove,
            read_only=False,
        ),
        ToolSpec(
            name="list_shapes",
            description="The drawing's shapes bottom to top (id, kind, paint) and its version numbers.",
            parameters={"type": "object", "properties": {}},
            handler=handle_list,
            read_only=True,
        ),
        ToolSpec(
            name="render",
            description="Show the drawing as it renders now. Optional region {x, y, width, height} to zoom in on.",
            parameters={
                "type": "object",
                "properties": {
                    "region": {
                        "type": "object",
                        "properties": {
                            "x": {"type": "integer"},
                            "y": {"type": "integer"},
                            "width": {"type": "integer", "minimum": 1},
                            "height": {"type": "integer", "minimum": 1},
                        },
                    }
                },
            },
            handler=handle_render,
            read_only=True,
        ),
        ToolSpec(
            name="check",
            description=(
                "Code's checks of the drawing against the brief, measured on the render: every element and label present, "
                "each position (left_of, inside, ...) with the boxes it measured, the palette. Says exactly what is wrong. "
                "Free: use it before every judge."
            ),
            parameters={"type": "object", "properties": {}},
            handler=handle_check,
            read_only=True,
        ),
        ToolSpec(
            name="judge",
            description=(
                "Ask a second model whether the drawing is now closer to meeting the brief than the last approved one. If it is, "
                "the drawing becomes the approved one. If not, the harness puts the approved drawing back. Returns the verdict, "
                "the requirement and shape that most need work, and whether the approved drawing is good enough to stop."
            ),
            parameters={"type": "object", "properties": {}},
            handler=handle_judge,
            read_only=False,
        ),
        ToolSpec(
            name="rollback",
            description="Put the drawing back to an earlier version number (see list_shapes or any edit's answer).",
            parameters={"type": "object", "properties": {"version": {"type": "integer"}}, "required": ["version"]},
            handler=handle_rollback,
            read_only=False,
        ),
    ]
    complete = make_complete_tool(criteria=vs.brief.criteria(), check=check_complete)
    return ToolGroup([*specs, *keel_builtin_tools(), complete])


def _font_list(context: dict[str, Any]) -> list[str]:
    return [str(f) for f in cast(list[Any], context.get("font_files") or [])]


def judge_cost(s: Session, run_id: int) -> float:
    """What the judge cost under one drawing run: the pairwise judge's runs and the reviewer's."""
    return round(
        judge.spend_note(s, run_id, judge.JUDGE_TEMPLATE) + judge.spend_note(s, run_id, judge.REVIEW_TEMPLATE), 6
    )


def _context(
    brief: DiagramBrief,
    judge_model: str,
    font_files: list[str],
    retrospect: bool = True,
    arm: str = "shapes",
    profile: str | None = None,
    start: dict[str, str] | None = None,
    experiment: str | None = None,
    experiment_repeat: int | None = None,
    experiment_attempt: int | None = None,
    judge_cites: bool = False,
    judge_review: bool = False,
) -> dict[str, Any]:
    return {
        "workload": WORKLOAD,
        "arm": arm,
        "profile": profile or "",
        "brief": brief.model_dump(mode="json"),
        "judge_model": judge_model,
        "font_files": font_files,
        "retrospect": retrospect,
        **({"start": start} if start else {}),
        **({"experiment": experiment} if experiment else {}),
        **({"experiment_repeat": experiment_repeat} if experiment_repeat is not None else {}),
        **({"experiment_attempt": experiment_attempt} if experiment_attempt is not None else {}),
        **({"judge_cites": True} if judge_cites else {}),
        **({"judge_review": judge_review} if arm == "svg" else {}),
    }


def analyse_once(
    s: Session,
    run: AgentRun,
    *,
    client: llm.LlmClient,
    tools: ToolGroup | None = None,
    root: Path | None = None,
) -> list[retrospective.Finding]:
    """The after-run analysis of a finished diagram run, once (see `redraw.harness.analyse_once`)."""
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
        model=settings.diagram_retrospective_model(),
        tools_offered=tools.advertised_schemas() if tools else None,
        artifact_root=root,
    )


def rebuild_session(
    s: Session, run: AgentRun, spec: engine.RunSpec, *, root: Path | None, client: llm.LlmClient | None
) -> "DiagramSession | svg_harness.SvgSession":
    """Rebuild a run's session from its context by replaying its successful state-changing tool calls in order.

    A judge call is not asked again: its recorded outcome (kept or not, and whether it said done) is applied, so a
    restart or a parked batch cannot change a drawing the judge already ruled on."""
    c = spec.context
    svg_arm = c.get("arm") == svg_harness.ARM
    extra: dict[str, Any] = {}
    if svg_arm:
        extra["profile"] = str(c.get("profile") or "") or None
        if c.get("start"):
            extra["start_xml"] = str(c["start"]["xml"])
        if c.get("judge_cites"):
            extra["judge_cites"] = True
        extra["judge_review"] = bool(
            c.get("judge_review")
        )  # a run recorded before the reviewer existed was judged pairwise
    made = (svg_harness.new_session if svg_arm else new_session)(
        DiagramBrief.model_validate(c["brief"]),
        font_files=_font_list(c),
        judge_model=str(c.get("judge_model") or settings.diagram_judge_model()),
        client=client,
        **extra,
    )
    vs = made
    tools = (
        svg_harness.build_tool_group(cast(Any, vs), section=bool(c.get("section")))
        if svg_arm
        else build_tool_group(cast(Any, vs))
    )
    replayed_tools = svg_harness.REPLAYED_TOOLS if svg_arm else REPLAYED_TOOLS
    events = list(s.scalars(select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.seq.asc())))
    # A call's id is not always unique over a run (some models number their calls from the start each turn): a result is the
    # next one recorded under its call's id, in order, so a repeated id does not give an earlier call a later call's result.
    results: dict[str, list[dict[str, Any]]] = {}
    for ev in events:
        if ev.kind == "tool_result":
            payload = cast(dict[str, Any], json.loads(ev.payload_json))
            results.setdefault(str(payload.get("id")), []).append(payload)
    tctx = ToolContext(session=s, run_id=run.id, artifact_root=root)
    for ev in events:
        if ev.kind != "tool_call":
            continue
        call = cast(dict[str, Any], json.loads(ev.payload_json))
        name = str(call.get("name"))
        queue = results.get(str(call.get("id")))
        res = queue.pop(0) if queue else None
        if res is None or name not in replayed_tools:
            continue
        # A program that ran but whose parts the drawing refused was an error to the author and still left its definitions
        # in the session: later calls use them, so it is run again (and refused again) on replay.
        kept_session = (
            name == "run_python" and bool(res.get("is_error")) and svg_harness.SESSION_KEPT in str(res.get("text"))
        )
        if res.get("is_error") and not kept_session:
            continue
        if name == "judge":
            try:
                recorded = json.loads(str(res.get("text") or "{}"))
            except json.JSONDecodeError:
                continue
            kept = bool(recorded.get("kept"))
            if recorded.get("verdict") != "reverted":
                vs.judgements += int(recorded.get("verdicts") or 1)
            vs.apply_judgement(
                kept=kept, done=judge.settles(recorded.get("verdict"), recorded.get("good_enough_to_stop"), kept)
            )
            if svg_arm and "finding" in recorded:  # the no-progress count is what the verdict recorded
                cast(Any, vs).last_finding = str(recorded.get("finding") or "")
                cast(Any, vs).repeats = int(recorded.get("finding_repeats") or 0)
            continue
        arguments = cast(dict[str, Any], call.get("arguments") or {})
        if name == "draw_section":
            # The children are not run again: what they drew is applied from the ledger, as set_part would.
            # One change per section, as when they were applied, so version numbers come out the same.
            for group in sections.recorded_parts(str(res.get("text") or "{}")):
                tools.execute(tctx, "set_part", {"parts": group, "show": False}, endings_only=False)
            continue
        # `show` only draws a picture of the result; a replay wants the state, not the pictures again.
        replayed = tools.execute(tctx, name, {**arguments, "show": False}, endings_only=False)
        if kept_session:
            continue
        if name == "run_python" and not replayed.is_error:
            try:
                was = json.loads(str(res.get("text") or "{}")).get("digest")
            except json.JSONDecodeError:
                was = None  # the ledger keeps a long result cut short: there is no digest to compare
            now = json.loads(replayed.text).get("digest")
            if was is not None and was != now:
                raise RuntimeError("Could not rebuild the drawing: a script printed different output on replay.")
        if replayed.is_error:
            # Going on would hang later verdicts on a drawing that is not the one they judged.
            raise RuntimeError(f"Could not rebuild the drawing: {name} failed on replay: {replayed.text}")
    return vs


def tools_for_run(run: AgentRun, *, root: Path | None = None, llm_client: llm.LlmClient | None = None) -> ToolGroup:
    """Worker hook: the tool group for a diagram run, with its drawing rebuilt from the ledger."""
    s = object_session(run)
    if s is None:
        raise RuntimeError("A diagram run must be attached to a session to rebuild its tools.")
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    rebuilt = rebuild_session(s, run, spec, root=root, client=llm_client)
    if isinstance(rebuilt, svg_harness.SvgSession):
        return svg_harness.build_tool_group(rebuilt)
    return build_tool_group(rebuilt)


UNAPPROVED_KIND = "diagram_svg_unapproved"
_UNAPPROVED = (
    "unapproved"  # the key in a run's outcome that records its fallback drawing: not the artifact's kind, because an
)
# artifact is stored once for all runs, and an identical drawing from another run would keep that run's kind


class Unapproved(ApiModel):
    """The drawing a run falls back to when the judge approved nothing, with what the code checks said about it."""

    sha256: str
    problems: list[str] = Field(default_factory=lambda: [])
    quality: float | None = None


def best_unapproved(
    s: Session, run: AgentRun, spec: engine.RunSpec, *, root: Path | None
) -> tuple[artifacts.ArtifactRef, Unapproved] | None:
    """For a run the judge approved nothing in: of the versions it drew, the one the code checks find least wrong (problems
    plus missing elements; the latest wins a tie), stored and recorded in the run's outcome so it is worked out once, can be
    shown and scored, and is never mistaken for an approved drawing. None when it drew nothing that fits the brief, or the
    run cannot be rebuilt."""
    outcome: dict[str, Any] = json.loads(run.outcome_json) if run.outcome_json else {}
    if _UNAPPROVED in outcome:
        known = Unapproved.model_validate(outcome[_UNAPPROVED])
        try:
            return artifacts.get_meta(s, known.sha256), known
        except KeyError:
            pass
    try:
        vs = rebuild_session(s, run, spec, root=root, client=None)
    except (ValueError, KeyError, RuntimeError):
        return None  # a replay that diverged is no reason to lose the run's result
    candidates: list[tuple[int, str, checks.CheckReport]] = []  # (version, svg text, code checks)
    try:
        if isinstance(vs, DiagramSession):
            drawings = {
                v: d for v, d in {**vs.snapshots, vs.version: vs.drawing}.items() if d.shapes
            }  # not a blank page
            candidates = [(v, d.to_svg(), vs.report(d)) for v, d in sorted(drawings.items())]
        else:
            blank = svgsource.empty_source(vs.brief)
            sources = {v: t for v, t in {**vs.snapshots, vs.version: vs.source}.items() if t != blank}
            candidates = [(v, t, vs.report(t)) for v, t in sorted(sources.items())]
    except (ValueError, KeyError, RuntimeError, svg_guard.SvgValidationError):
        return None
    best: tuple[int, int, str, checks.CheckReport] | None = None
    for version, text, report in candidates:
        try:
            svg_guard.validate_and_measure_svg(text, pure_vector=True)
        except (ValueError, svg_guard.SvgValidationError):
            continue
        if vs.brief.elements and len(report.missing) >= len(vs.brief.elements):
            continue  # nothing of the brief is in it: not a result
        wrong = len(report.problems) + len(report.missing)
        if best is None or wrong <= best[0]:
            best = (wrong, version, text, report)
    if best is None:
        return None
    report = best[3]
    ref = artifacts.store_bytes(
        s, best[2].encode(), kind=UNAPPROVED_KIND, media_type="image/svg+xml", produced_by_run_id=run.id, root=root
    )
    quality = universal.quality(report.findings) if spec.context.get("arm") == svg_harness.ARM else None
    got = Unapproved(sha256=ref.sha256, problems=list(report.problems), quality=quality)
    run.outcome_json = json.dumps({**outcome, _UNAPPROVED: got.model_dump(mode="json")})
    s.flush()
    return ref, got


def latest_unapproved(s: Session, run_id: int) -> artifacts.ArtifactRef | None:
    """The fallback drawing recorded for a run that had no approved one, or None."""
    row = s.get(AgentRun, run_id)
    if row is None or not row.outcome_json:
        return None
    known = cast(dict[str, Any], json.loads(row.outcome_json)).get(_UNAPPROVED)
    if known is None:
        return None
    try:
        return artifacts.get_meta(s, Unapproved.model_validate(known).sha256)
    except KeyError:
        return None


def latest_approved(s: Session, run_id: int) -> artifacts.ArtifactRef | None:
    """The last drawing the judge approved, as stored (`diagram_svg`), or None if none was."""
    accepted = store.accepted_drawings(s, run_id)
    return artifacts.get_meta(s, accepted[-1]) if accepted else None


def start_note(start_model: str | None) -> str:
    """What the author is told about the part `draft` it starts from, by where the draft came from: a sketch of simple shapes
    (`layout:<planner>`), a specialist's drawing (of the layout's words, `layout:<planner>+<specialist>`, or of the whole brief), or each
    element drawn on its own (`parts:<planner>[+<specialist>]`, `partsfull:...`)."""
    model = start_model or ""
    if model.startswith(gold.PREFIX):
        return (
            "A first drawing, made in one go from a simple description of the finished picture (its main shapes, their layout and colours), "
            "is already in the picture as the part `draft` (its colours are the brief's). It has no labels and little detail: keep what is "
            "right, change or replace what is not, add what is missing, and use remove_part on `draft` (or on its pieces) "
            "once they are replaced."
        )
    if model.startswith((components.PREFIX, components.FULL_PREFIX)):
        return (
            "Each thing of the picture has already been drawn on its own, at the place planned for it, and put in the picture as the part "
            "`draft` (one group per element, `draft__<id>`; its colours are the brief's). Nothing is placed against its neighbours yet and "
            "no word is printed: assemble them. Keep the parts that are right, redraw or resize the ones that are not, make the brief's "
            "relations hold, add the labels, draw anything missing (a thing may have no part), and use remove_part on `draft` (or on its "
            "pieces) once they are replaced by your own elements."
        )
    if model.startswith("layout:") and not model.partition("+")[2]:
        return (
            "A rough layout sketch is already in the picture as the part `draft`: one simple shape per element at the position planned "
            "for it (its colours are the brief's), with no detail and no words. Keep the arrangement where it is right, move or resize "
            "what is not, draw each element properly in place of its block, add the labels, and use remove_part on `draft` (or on its "
            "pieces) once they are replaced."
        )
    drawer = model.partition("+")[2] if model.startswith("layout:") else model
    return (
        f"A first drawing by {drawer or 'a specialist drawing model'} is already in the picture as the part `draft` "
        "(its colours are the brief's). It knows nothing of the labels or the exact positions the brief asks for: keep what is "
        "right, change or replace what is not, add what is missing, and use remove_part on `draft` (or on its pieces) "
        "if it is not worth keeping."
    )


def run_diagram(
    s: Session,
    brief: DiagramBrief,
    *,
    model: str | None = None,
    judge_model: str | None = None,
    allow_paid: bool = False,
    arm: Literal["shapes", "svg"] = "shapes",
    profile: str | None = None,
    font_files: list[str] | None = None,
    priority: llm.Priority = "high",
    max_turns: int = 30,
    max_cost_usd: float = 1.0,
    llm_client: llm.LlmClient | None = None,
    root: Path | None = None,
    retrospect: bool = True,
    start_xml: str | None = None,
    start_model: str | None = None,
    experiment: str | None = None,
    experiment_repeat: int | None = None,
    experiment_attempt: int | None = None,
    judge_cites: bool = False,
    judge_review: bool | None = None,
) -> DiagramResult:
    """Draw `brief` to the end (for `high` priority) and record the last approved drawing. `start_xml` (svg arm only) is a first
    drawing by a specialist model, `start_model`, placed as the part `draft` before the author's first turn: it is stored in the
    run's context, so a replay starts from the same drawing. `experiment` names the comparison the run belongs to (kept in the run's
    context, so its runs are found, read back and told apart from product runs by that name)."""
    if judge_cites and arm != "svg":
        raise ValueError("A citing judge is for the svg arm.")
    if judge_review is True and arm != "svg":
        raise ValueError("A reviewing judge is for the svg arm.")
    review = arm == "svg" if judge_review is None else judge_review  # the svg arms review unless told not to
    if start_xml and arm != "svg":
        raise ValueError("A starting drawing is for the svg arm: the shapes arm draws from nothing.")
    fonts = resolve_fonts(brief, font_files)
    check_fonts(brief, fonts)
    judge_name = judge_model or settings.diagram_judge_model()
    # agent-design §4h rule 3: the judge is a different model from the author, checked on the resolved id.
    if judge_name == (model or settings.diagram_model()):
        raise ValueError(
            f"The judge and the author are both {judge_name}: pick a different judge model (--judge-model or the "
            "diagram_judge_model setting)."
        )
    author_name = model or settings.diagram_model()
    # Diagrams are drawn on the free groups only (Jonathan, 2026-12-14): a paid model has to be asked for by name.
    for role, name in (
        ("author", author_name),
        ("judge", judge_name),
        ("after-run analysis", settings.diagram_retrospective_model()),
    ):
        if not allow_paid and not is_free_group(name) and (role != "after-run analysis" or retrospect):
            raise ValueError(
                f"The {role} model {name!r} is not in a free group: use a `free:<model>` id (or `free`, `free-small`...), "
                "or pass allow_paid / --allow-paid to spend money on purpose."
            )
    client = llm_client or clients.make_client(base_url=settings.models_url())
    if arm == "svg":
        svg_session = svg_harness.new_session(
            brief,
            font_files=fonts,
            judge_model=judge_name,
            client=client,
            profile=profile,
            start_xml=start_xml,
            judge_cites=judge_cites,
            judge_review=review,
        )
        tools = svg_harness.build_tool_group(svg_session)
    else:
        tools = build_tool_group(new_session(brief, font_files=fonts, judge_model=judge_name, client=client))
    user = (
        "Draw this diagram.\n"
        + brief.to_text()
        + "\nRequirements you will be accounted for (use each text exactly in Complete):\n"
        + "\n".join(f"- {c}" for c in brief.criteria())
        + f"\nYou have {max_turns} turns."
    )
    if start_xml:
        user += "\n" + start_note(start_model)
    spec = engine.RunSpec(
        template_name=svg_harness.TEMPLATE if arm == "svg" else TEMPLATE,
        system_prompt=svg_harness.system_prompt(profiles.get(profile)) if arm == "svg" else SYSTEM_PROMPT,
        model=model or settings.diagram_model(),
        priority=priority,
        initial_user_message=user,
        max_tokens=MAX_ANSWER_TOKENS,
        budgets=engine.RunBudgets(max_turns=max_turns, max_cost_usd=max_cost_usd, max_tokens_in=MAX_TOKENS_IN),
        criteria=brief.criteria(),
        inject_promoted_learnings=True,
        context=_context(
            brief,
            judge_name,
            fonts,
            retrospect,
            arm,
            profile,
            {"xml": start_xml, "model": start_model or ""} if start_xml else None,
            experiment,
            experiment_repeat,
            experiment_attempt,
            judge_cites,
            review,
        ),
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


def _verdicts_in(result: dict[str, Any]) -> int:
    """How many judge verdicts a recorded judge result stands for (one, or two when the judge was asked again about a repeat)."""
    try:
        return int(json.loads(str(result.get("text") or "{}")).get("verdicts") or 1)
    except (json.JSONDecodeError, ValueError, AttributeError):
        return 1


def finalize(s: Session, run_id: int, *, root: Path | None = None, seconds: float = 0.0) -> DiagramResult:
    """The result of a finished (or parked) diagram run: the last approved drawing, what code still finds wrong with it,
    and what the judge cost."""
    del seconds
    summary = store.get_run(s, run_id)
    row = s.get_one(AgentRun, run_id)
    spec = engine.RunSpec.model_validate_json(row.spec_json)
    svg = latest_approved(s, run_id)
    notes: list[str] = []
    problems: list[str] = []
    quality: float | None = None
    render_sha: str | None = None
    unapproved = False
    if svg is None:
        picked = best_unapproved(s, row, spec, root=root)
        if picked is None:
            notes.append("No drawing was approved by the judge, and none was drawn, so there is no result.")
        else:
            svg, got = picked
            unapproved = True
            notes.append(
                "UNAPPROVED: the judge approved no drawing, so the result is the drawn version the code checks find least wrong."
            )
            problems = got.problems
            quality = got.quality
    if svg is not None:
        _, data = artifacts.read_bytes(s, svg.sha256, root=root)
        text = data.decode()
        svg_guard.validate_and_measure_svg(text, pure_vector=True)
        fonts = _font_list(spec.context)
        rendered = render.render_svg_to_png(text, font_files=fonts)
        render_sha = artifacts.store_bytes(
            s, rendered, kind="diagram_render", media_type="image/png", produced_by_run_id=run_id, root=root
        ).sha256
        if not unapproved:
            vs = rebuild_session(s, row, spec, root=root, client=None)
            approved = vs.approved_report()
            problems = approved.problems
            if spec.context.get("arm") == svg_harness.ARM:
                quality = universal.quality(approved.findings)
    if summary.status == "budget_exhausted":
        notes.append(
            "The run stopped on its budget before the judge approved anything."
            if unapproved
            else "The run stopped on its budget; the result is the last drawing the judge approved."
        )
    results = [
        cast(dict[str, Any], json.loads(e.payload_json))
        for e in s.scalars(select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.kind == "tool_result"))
    ]
    # Verdicts, not judge runs: an answer that never came, or a step reverted before the judge was asked, is not one.
    judged = [
        r
        for r in results
        if r.get("name") == "judge" and not r.get("is_error") and '"verdict": "reverted"' not in str(r.get("text"))
    ]
    last_verdict: dict[str, Any] = {}
    if judged:
        try:
            last_verdict = cast(dict[str, Any], json.loads(str(judged[-1].get("text") or "{}")))
        except json.JSONDecodeError:
            last_verdict = {}
    stalled = (
        str(last_verdict.get("finding") or "") if last_verdict.get("stalled") and summary.status == "blocked" else ""
    )
    return DiagramResult(
        run=summary,
        stalled=stalled,
        svg_sha256=svg.sha256 if svg is not None else None,
        render_sha256=render_sha,
        judgements=sum(_verdicts_in(r) for r in judged),
        judge_cost_usd=judge_cost(s, run_id),
        approved=svg is not None and not unapproved,
        unapproved=unapproved,
        problems=problems,
        quality=quality,
        notes=notes,
    )
