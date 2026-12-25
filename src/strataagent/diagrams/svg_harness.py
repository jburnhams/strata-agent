"""The second way to draw a diagram: the author writes the SVG itself, whole or a part at a time, and iterates on it.

Same task, same brief, same code checks and the same blind pairwise judge as the shape arm (`harness.py`); only what
the author holds differs. Here it is given the SVG text and returns **the whole document** (`write_svg`), **one part**
by id (`set_part`, so a diagram can be built in several calls and one piece redrawn without touching the rest), or **an
exact patch** (`patch_svg`, each `old` occurring once). Nothing is trusted (`svgsource.py`): a change that is not
well-formed, paints outside the palette, prints an unlisted word or **drops a brief element id** is refused before it
exists, so every step is still a stored, replayable, revertible state and the judge only ever sees valid pictures.

Which arm draws better is not decided by argument: `scripts/diagram_arms.py` runs both on the same briefs."""

import io
import json
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np
from PIL import Image
from strata_python.svg import SvgValidationError, render

from strataagent import llm, sandbox, xmlinspect
from strataagent.builtins import keel_builtin_tools
from strataagent.diagrams import (
    checks,
    harness,
    judge,
    lint,
    looks,
    profiles,
    review,
    script,
    sections,
    specialist,
    svgsource,
    universal,
)
from strataagent.diagrams.brief import HEX, DiagramBrief
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool

MAX_GET_CHARS = 12_000
ARM = "svg"
TEMPLATE = "diagram.draw-svg"
REPLAYED_TOOLS: frozenset[str] = frozenset(
    {"write_svg", "set_part", "patch_svg", "remove_part", "run_python", "draw_section", "rollback", "judge"}
)

# A section sub-agent works on a part of the picture and is not judged: no judge, no rollback, no removing an element.
_SECTION_WITHOUT = frozenset({"judge", "rollback", "remove_part"})

_PROMPT_HEAD = """You draw a diagram from a written brief by writing SVG, so it is clean and exact: flat colours, clear shapes,
readable labels. The brief says what is in it (each element has an id), where things sit, which colours and which words you
may use, and the requirements you will be accounted for.

How to work. Turns are limited, so write early and do several things in one turn.
1. First turn: write the diagram. Either `write_svg` with the whole document, or one `set_part` call per element (`parts` takes
   several at once), each an element whose `id` is exactly the brief's element id. An element made of several shapes is a
   `<g id="hen">` holding them (or extra shapes with ids `hen__wing`); the box of all of them is what the position checks measure.
   Use only these tags: rect circle ellipse line polyline polygon path text tspan g defs use clipPath and gradients. No style
   element, no images, no scripts. Coordinates are pixels, origin top-left; the picture's size, background and font are
   already set. Draw the sizes and places the brief asks for, with clear space between things. Labels are `<text>` with
   `x`, `y` (the baseline), `font-size` and `text-anchor` and only the listed words. Colours are hex, from the palette if it has one.
   If the brief names a Look, follow its guidelines (line weight, rounding, text size, how many hues): the finished picture is scored against them.
2. Look at the picture each change returns. Every change answer also carries `brief_checks`: code measures the drawing against
   the brief (every element and label present, positions, palette) and says exactly what is wrong. When `ok` is true there is
   nothing to fix there and you can go straight to `judge`; `check` gives the full detail (boxes, every position)."""
_PROMPT_RENDER = """
   `render` returns the picture's artifact ref: view it again, crop or zoom with `InspectImage` (full-resolution region crops), render
   an earlier `version`, and `compare` two versions (side by side with the changed pixels in red) to see what a change touched."""
_PROMPT_SECTION = """
   A big diagram with many elements or distinct areas: `draw_section` hands sections (element ids, a region, the labels) to
   sub-agents that draw them one after another; then look at the whole and fix the seams yourself."""
_PROMPT_PYTHON = """
   For repeated or computed shapes (a row of posts, a ring of petals) use `run_python`: a persistent Python session, so a helper
   you define stays for later calls (see `get_python_docs`); `emit(...)` sends parts to the drawing, set like any part."""
_PROMPT_SPECIALIST = """
   `specialist_part` asks a specialist drawing model for ONE element (`id` of a brief element, `what` to draw in plain words, and the
   box `x`, `y`, `w`, `h` it must fill). It returns an SVG group already scaled into the box, in the palette, with the element's id;
   place it with `set_part` (nothing changes until you do). It draws a single object or creature well (a hen, a barn, a sun) and a
   whole diagram badly: use it for the hard organic shapes, then position, label and connect them yourself."""
_PROMPT_MID = """
3. Change what is wrong with `set_part` (redraw one element) or `patch_svg` (exact replacements; `get_svg` shows the current
   text, one part with `id`). A change that drops a brief element, or breaks the rules above, is refused.
4. Call `judge`: a second model decides whether the drawing is now closer to meeting the requirements than the last approved
   one. If not, the harness puts the approved drawing back, so try something different. It says which requirement and which
   shape need work most, and whether the approved drawing is good enough to stop.
5. As soon as `judge` says good enough to stop and `check` finds nothing, call `Complete`; do not polish further. Account for
   every requirement with the evidence you saw, using its text exactly as given."""
_PROMPT_CHECKS = """
   Every change answer also carries `checks`: universal checks of any picture. `fix_first` lists hard failures (text over text,
   off the edge, hidden under a shape, unreadable against its backdrop, too small); they block `Complete`. `improve` lists soft
   findings, each with a penalty from 0 to 1 (larger is further from good), and `quality` (1 is nothing left to improve): fix
   the hard ones, then the biggest penalties while they are cheap to fix; do not chase a penalty under 0.2."""
_PROMPT_LINT = """
   A change answer lists lint warnings (a path that will not draw, a shape with no fill, ...); `lint`, `measure` (box of any element,
   width of any text) and `render` with `grid` help to place things. A document you write is auto-repaired where the repair is safe
   (code fence, stray &, missing xmlns): the answer says so."""
_PROMPT_TAIL = """
6. Whenever a tool made you repeat yourself, guess, or settle for less, call `ReportProblem` and say what tool would have done it."""


def system_prompt(profile: profiles.Profile | None = None) -> str:
    """The author's instructions, naming only the tools its profile offers."""
    p = profile or profiles.get(None)
    return (
        _PROMPT_HEAD
        + (_PROMPT_RENDER if profiles.offers(p, "compare") else "")
        + (_PROMPT_SECTION if profiles.offers(p, "draw_section") else "")
        + (_PROMPT_PYTHON if p.python else "")
        + (_PROMPT_SPECIALIST if profiles.offers(p, "specialist_part") else "")
        + _PROMPT_MID
        + _PROMPT_CHECKS
        + (_PROMPT_LINT if profiles.offers(p, "lint") else "")
        + _PROMPT_TAIL
    )


SYSTEM_PROMPT = system_prompt()


@dataclass
class SvgSession:
    """Working state of one svg-arm run: the source, its snapshots, and the last approved source."""

    brief: DiagramBrief
    font_files: list[str]
    judge_model: str
    client: llm.LlmClient | None
    source: str
    approved: str
    version: int = 1
    approved_version: int = 0
    snapshots: dict[int, str] = field(default_factory=lambda: {})
    judgements: int = 0
    approved_done: bool = False
    last: judge.Judgement | None = None
    # No progress: the judge's last complaint (as `judge.finding_key`) and how many times in a row it came back (0: new).
    last_finding: str = ""
    repeats: int = 0
    judge_cites: bool = (
        False  # the judge must cite the requirement behind each complaint (an uncited one does not count)
    )
    judge_review: bool = False  # the judge is a reviewer with the source and tools (diagrams/review.py)
    code: sandbox.CodeSession = field(default_factory=script.new_session)
    profile: profiles.Profile = field(default_factory=lambda: profiles.get(None))
    _reports: dict[str, checks.CheckReport] = field(default_factory=lambda: {})

    def snapshot(self) -> None:
        self.version += 1
        self.snapshots[self.version] = self.source

    def apply_judgement(self, *, kept: bool, done: bool) -> None:
        """Keep the source as the approved one, or put the approved one back (the same call a replay makes)."""
        if kept:
            self.approved = self.source
            self.approved_version = self.version
            self.approved_done = done
        else:
            self.approved_done = self.approved_done or (
                done and self.approved_version > 0
            )  # a "same" verdict that is good enough settles an approved drawing
            self.source = self.approved
            self.snapshot()

    def report(self, source: str | None = None) -> checks.CheckReport:
        text = source or self.source
        cached = self._reports.get(text)
        if cached is None:  # one render pass per distinct drawing: a change answer, `check` and `Complete` share it
            cached = svgsource.check_source(text, self.brief, self.font_files)
            self._reports = {text: cached}
        return cached.model_copy(deep=True)

    def approved_report(self) -> checks.CheckReport:
        """The code checks of the approved drawing."""
        return self.report(self.approved)

    def png(self, source: str | None = None) -> bytes:
        return render.render_svg_to_png(
            source or self.source, width=self.brief.width, height=self.brief.height, font_files=self.font_files
        )


def diff_pngs(before: bytes, after: bytes) -> tuple[bytes, float, list[int] | None]:
    """A PNG of `before`, `after` and `after` with the changed pixels in red, side by side; the share of pixels that changed
    and their box [x0, y0, x1, y1] (None when nothing did)."""
    with Image.open(io.BytesIO(before)) as a, Image.open(io.BytesIO(after)) as b:
        ia, ib = a.convert("RGB"), b.convert("RGB")
    if ia.size != ib.size:
        raise ValueError("The two versions render at different sizes.")
    pa, pb = np.asarray(ia, dtype=np.int16), np.asarray(ib, dtype=np.int16)
    changed = np.abs(pa - pb).max(axis=2) > 12
    marked = np.asarray(ib, dtype=np.uint8).copy()
    marked = (marked * 0.35 + 255 * 0.65).astype(np.uint8)
    marked[changed] = (230, 30, 30)
    ys, xs = np.nonzero(changed)
    box = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if len(xs) else None
    gap = 8
    canvas = Image.new("RGB", (ia.width * 3 + gap * 2, ia.height), (120, 120, 120))
    canvas.paste(ia, (0, 0))
    canvas.paste(ib, (ia.width + gap, 0))
    canvas.paste(Image.fromarray(marked), (2 * (ia.width + gap), 0))
    out = io.BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue(), float(changed.mean()), box


def _progress_note(repeats: int) -> str:
    if repeats >= judge.REPEATS_STALL:
        return (
            f"The judge has now given this same complaint {repeats + 1} times in a row: the last changes did not move it. Either try "
            "a quite different way of meeting it, or, if it cannot be met (the requirement is not in the brief, or the brief rules "
            "the fix out), call Complete with status blocked and say in the summary what is left and why. That is recorded as stopped "
            "on a repeated complaint, not as a pass."
        )
    return (
        "The judge gave the same complaint as last time. Either your change did not address it (do something different), or "
        "the complaint may not hold: check that the requirement it names is in the brief and really broken."
    )


def new_session(
    brief: DiagramBrief,
    *,
    font_files: list[str],
    judge_model: str,
    client: llm.LlmClient | None,
    profile: str | None = None,
    start_xml: str | None = None,
    judge_cites: bool = False,
    judge_review: bool = False,
) -> SvgSession:
    """A session on the blank drawing, or on one that already holds `start_xml` (a part `draft`: a specialist model's first try,
    which the author keeps, changes or removes like any part it wrote itself)."""
    blank = svgsource.empty_source(brief)
    if start_xml:
        blank = svgsource.set_parts(blank, [(specialist.DRAFT_ID, start_xml)])
    chosen = profiles.get(profile)
    s = SvgSession(
        brief=brief,
        font_files=font_files,
        judge_model=judge_model,
        client=client,
        source=blank,
        approved=blank,
        code=script.new_session(shapes=chosen.shapes_library),
        profile=chosen,
        judge_cites=judge_cites,
        judge_review=judge_review,
    )
    s.snapshots[1] = blank
    return s


def _pairs(args: dict[str, Any], key: str) -> list[tuple[str, str]]:
    """`parts: [{id, xml}]`, or one `id` and `xml`."""
    raw = args.get("parts")
    items = (
        [cast(dict[str, Any], i) for i in cast(list[Any], raw) if isinstance(i, dict)]
        if isinstance(raw, list)
        else [args]
    )
    out = [(str(i.get("id") or ""), str(i.get("xml") or "")) for i in items if i.get("id") and i.get("xml")]
    if not out:
        raise ValueError(f"Pass 'id' and 'xml' (one element), or 'parts': a list of {{id, xml}}. ({key})")
    return out


SESSION_KEPT = "Your definitions are kept; the drawing was not changed."


def build_tool_group(vs: SvgSession, *, section: bool = False) -> ToolGroup:
    """The SVG tools, the code check, the judge, and `Complete` with the frozen requirements and the judge's word."""

    def _changed(ctx: ToolContext, args: dict[str, Any], answer: dict[str, Any]) -> ToolResult:
        """The answer to a change, with the result shown unless `show` is false."""
        notes = _lint_notes()
        if notes:
            answer = {**answer, "lint": notes}
        # The universal checks run on every change: hard failures to fix, graduated improvements to weigh.
        try:
            rep = vs.report()
        except (
            ValueError,
            SvgValidationError,
        ) as e:  # say so: this is when the author most needs the verdict of the code
            answer = {**answer, "brief_checks": {"ok": None, "unavailable": str(e)[:300]}}
        else:
            answer = {**answer, "checks": universal.feedback(rep.findings), "brief_checks": _brief_checks(rep)}
        if args.get("show") is False:
            return ToolResult(text=json.dumps({**answer, "version": vs.version}))
        try:
            ref = harness.store_artifact(ctx, vs.png(), kind="diagram_render", media_type="image/png")
        except Exception as e:  # whatever it was, the change stands
            return ToolResult(text=json.dumps({**answer, "version": vs.version, "not_shown": str(e)}))
        shown = {**answer, "version": vs.version, "render": f"artifact://{ref.sha256}"}
        return ToolResult(text=json.dumps(shown), artifacts=[ref], image_refs=[ref.sha256])

    def _brief_checks(rep: checks.CheckReport) -> dict[str, Any]:
        """What `check` would say, short: whether the drawing meets the brief as far as code can tell, and what is off."""
        out: dict[str, Any] = {"ok": rep.ok}
        if rep.problems:
            out["problems"] = rep.problems[:6]
        if rep.missing:
            out["missing_elements"] = rep.missing
        failing = [r.sentence + " (" + r.detail + ")" for r in rep.relations if not r.holds]
        if failing:
            out["positions_not_holding"] = failing[:6]
        return out

    def _lint_notes() -> list[str]:
        """Warnings on the current source (cheap, static: no render), at most 8."""
        try:
            found = lint.lint(svgsource.parse(vs.source), vs.brief)
        except ValueError:
            return []
        return found[:8] + ([f"... and {len(found) - 8} more (the lint tool lists all)."] if len(found) > 8 else [])

    def _commit(after: str, *, removing: list[str] | None = None) -> list[str]:
        """Make `after` the source unless the brief forbids it; the reasons if so."""
        text, problems = svgsource.change(vs.source, after, vs.brief, removing=removing or [])
        if problems:
            return problems
        vs.source = text
        vs.snapshot()
        return []

    def _refuse(problems: list[str], nothing: str) -> ToolResult:
        return ToolResult(text="Error: " + " ".join(problems) + f" {nothing}", is_error=True)

    def handle_write(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        svg = args.get("svg")
        if not isinstance(svg, str) or not svg.strip():
            return ToolResult(text="Error: pass 'svg': the whole document, <svg ...>...</svg>.", is_error=True)
        fixed, fixes = lint.autofix(svg)
        problems = _commit(fixed)
        if problems:
            return _refuse(problems, "Nothing was changed.")
        answer: dict[str, Any] = {"written": True, "parts": len(svgsource.element_ids(svgsource.parse(vs.source)))}
        if fixes:
            answer["auto_fixed"] = fixes
        return _changed(ctx, args, answer)

    def handle_set_part(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            pairs = _pairs(args, "set_part")
            after = svgsource.set_parts(vs.source, pairs)
        except ValueError as e:
            return ToolResult(text=f"Error: {e} Nothing was changed.", is_error=True)
        problems = _commit(after)
        if problems:
            return _refuse(problems, "Nothing was changed.")
        return _changed(ctx, args, {"set": [p for p, _ in pairs]})

    def handle_patch(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        raw = args.get("edits")
        if not isinstance(raw, list) or not raw:
            return ToolResult(text="Error: pass 'edits': a list of {old, new}.", is_error=True)
        try:
            edits = [
                (str(cast(dict[str, Any], e).get("old", "")), str(cast(dict[str, Any], e).get("new", "")))
                for e in cast(list[Any], raw)
            ]
            after = svgsource.patch(vs.source, edits)
        except ValueError as e:
            return ToolResult(text=f"Error: {e} Nothing was changed.", is_error=True)
        problems = _commit(after)
        if problems:
            return _refuse(problems, "Nothing was changed.")
        return _changed(ctx, args, {"patched": len(edits)})

    started: list[int] = [vs.version]

    def begin_call() -> Callable[[], None]:
        """Note the drawing before a code call; the returned undo puts it back if the call fails half way."""
        before = (vs.source, vs.version, dict(vs.snapshots))
        started[0] = vs.version

        def undo() -> None:
            vs.source, vs.version, vs.snapshots = before[0], before[1], before[2]

        return undo

    def host_functions(ctx: ToolContext, _args: dict[str, Any]) -> dict[str, Callable[..., Any]]:
        """The tools the author's code may call (Monty only): the same handlers, answers as plain data, a refusal as an
        exception that the code may catch (an uncaught one fails the call, which then changes nothing)."""

        def call(handler: Callable[[ToolContext, dict[str, Any]], ToolResult], args: dict[str, Any]) -> Any:
            res = handler(ctx, {**args, "show": False})
            if res.is_error:
                raise ValueError(res.text.removeprefix("Error: "))
            return json.loads(res.text)

        def get_svg(id: str | None = None) -> Any:
            got = call(handle_get, {"id": id} if id else {"full": True})
            return got["svg"]

        def edits_of(edits: list[Any]) -> list[dict[str, str]]:
            out: list[dict[str, str]] = []
            for e in edits:
                if isinstance(e, dict):
                    d = cast(dict[str, Any], e)
                    out.append({"old": str(d["old"]), "new": str(d["new"])})
                else:
                    pair = cast(list[Any], e)
                    out.append({"old": str(pair[0]), "new": str(pair[1])})
            return out

        def list_parts() -> Any:
            return call(handle_list, {})["parts"]

        def check() -> Any:
            return call(handle_check, {})

        def lint_all() -> Any:
            return call(handle_lint, {})

        def measure(ids: list[str] | None = None, texts: list[Any] | None = None) -> Any:
            return call(handle_measure, {"ids": ids, "texts": texts})

        def set_part(id: str, xml: str) -> Any:
            return call(handle_set_part, {"id": id, "xml": xml})

        def patch(edits: list[Any]) -> Any:
            return call(handle_patch, {"edits": edits_of(edits)})

        def remove_part(id: str) -> Any:
            return call(handle_remove, {"id": id})

        def commit(after: str, removing: list[str] | None = None) -> dict[str, Any]:
            problems = _commit(after, removing=removing)
            if problems:
                raise ValueError(" ".join(problems))
            return {"ok": True, "version": vs.version}

        def tree(fn: Callable[[], str]) -> dict[str, Any]:
            try:
                return commit(fn())
            except ValueError as e:
                raise ValueError(str(e)) from e

        def find(
            tag: str | None = None,
            id: str | None = None,
            attr: str | None = None,
            value: str | None = None,
            under: str | None = None,
            limit: int = 200,
        ) -> list[dict[str, Any]]:
            return svgsource.find(vs.source, tag=tag, id=id, attr=attr, value=value, under=under, limit=limit)

        def attrs(id: str) -> dict[str, str]:
            hits = svgsource.find(vs.source, id=id, limit=1)
            if not hits or hits[0]["id"] != id:
                raise ValueError(f"There is no element with id {id!r}.")
            return hits[0]["attrs"]

        def set_attrs(id: str, **changes: Any) -> dict[str, Any]:
            return tree(lambda: svgsource.set_attrs(vs.source, id, changes))

        def set_text(id: str, words: str) -> dict[str, Any]:
            return tree(lambda: svgsource.set_text(vs.source, id, words))

        def translate(ids: list[str] | str, dx: float, dy: float) -> dict[str, Any]:
            return tree(lambda: svgsource.translate(vs.source, [ids] if isinstance(ids, str) else ids, dx, dy))

        def recolour(mapping: dict[str, str], ids: list[str] | None = None) -> dict[str, Any]:
            return tree(lambda: svgsource.recolour(vs.source, mapping, ids))

        def palette() -> dict[str, str]:
            return dict(vs.brief.palette)

        def colour(name: str) -> str:
            """A palette colour by role (case, spaces and underscores do not matter) or the nearest one to a hex."""
            pal = vs.brief.palette
            if not pal:
                raise ValueError("The brief has no palette: use any hex colour.")
            if HEX.match(name.strip()):
                return looks.nearest(name.strip(), pal)[1]
            wanted = name.strip().lower().replace(" ", "-").replace("_", "-")
            for role, value in pal.items():
                if role.lower() == wanted:
                    return value
            raise ValueError(f"No palette role {name!r}. Roles: {', '.join(pal)}.")

        def text_colour(fill: str) -> str:
            pal = vs.brief.palette
            if not pal:  # no palette: black or white, whichever reads better on the hex given
                if not HEX.match(fill.strip()):
                    raise ValueError(f"The brief has no palette: give a hex colour, not {fill!r}.")
                return looks.text_on(fill.strip(), {})
            return looks.text_on(colour(fill), pal)

        everything: dict[str, tuple[str, Callable[..., Any]]] = {
            "palette": ("xml", palette),
            "colour": ("xml", colour),
            "text_colour": ("xml", text_colour),
            "find": ("xml", find),
            "attrs": ("xml", attrs),
            "set_attrs": ("xml", set_attrs),
            "set_text": ("xml", set_text),
            "translate": ("xml", translate),
            "recolour": ("xml", recolour),
            "get_svg": ("xml", get_svg),
            "list_parts": ("xml", list_parts),
            "set_part": ("xml", set_part),
            "patch": ("xml", patch),
            "remove_part": ("xml", remove_part),
            "check": ("inspect", check),
            "lint": ("inspect", lint_all),
            "measure": ("inspect", measure),
        }
        return {name: fn for name, (group, fn) in everything.items() if group in vs.profile.host}

    def handle_script(ctx: ToolContext, args: dict[str, Any], ran: sandbox.SandboxResult) -> ToolResult:
        if not ran.ok:
            return ToolResult(text=f"Error: {ran.error} Neither the session nor the drawing changed.", is_error=True)
        emitted, printed = script.split_output(ran.output)
        seen: dict[str, Any] = {"output": printed, "value": ran.value, "digest": ran.digest}
        if ran.files:
            seen["artifacts"] = ran.listing()
        if not emitted:
            if vs.version != started[0]:  # its calls to set_part and the like changed the drawing
                return _changed(ctx, args, {**seen, "drawing_changed": True})
            return ToolResult(text=json.dumps({**seen, "drawing_changed": False, "version": vs.version}))
        kept = SESSION_KEPT
        try:
            holder = svgsource.parse(f'<svg xmlns="{svgsource.SVG_NS}">{"".join(emitted)}</svg>')
        except ValueError as e:
            return ToolResult(text=f"Error: what you emitted is not valid SVG: {e} {kept}", is_error=True)
        pairs = [(el.attrib.get("id", ""), svgsource.dump(el)) for el in holder]
        if any(not i for i, _ in pairs):
            return ToolResult(
                text=f"Error: each emitted part needs an id (use g(id, ...)). {kept}",
                is_error=True,
            )
        try:
            after = svgsource.set_parts(vs.source, pairs)
        except ValueError as e:
            return ToolResult(text=f"Error: {e} {kept}", is_error=True)
        problems = _commit(after)
        if problems:
            return _refuse(problems, kept)
        return _changed(ctx, args, {**seen, "set": [i for i, _ in pairs]})

    def handle_section(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        if vs.client is None:
            return ToolResult(
                text="Error: no model client is attached to this run, so no section can be drawn.", is_error=True
            )
        try:
            wanted = sections.parse_sections(args.get("sections"), vs.brief)
        except ValueError as e:
            return ToolResult(text=f"Error: {e} Nothing was started.", is_error=True)

        def child_tools(sb: DiagramBrief) -> tuple[ToolGroup, Callable[[], str]]:
            child = new_session(
                sb,
                font_files=vs.font_files,
                judge_model=vs.judge_model,
                client=vs.client,
                judge_cites=vs.judge_cites,
                judge_review=vs.judge_review,
            )
            return build_tool_group(child, section=True), lambda: child.source

        outcomes = sections.run_sections(
            ctx,
            brief=vs.brief,
            sections=wanted,
            parent_source=lambda: vs.source,
            new_child_tools=child_tools,
            client=vs.client,
            max_turns=int(args.get("max_turns") or sections.CHILD_TURNS),
        )
        applied: list[list[dict[str, str]]] = []
        report: list[dict[str, Any]] = []
        for o in outcomes:
            row = sections.outcome_json(o)
            if o.parts:
                try:
                    after = svgsource.set_parts(vs.source, o.parts)
                except ValueError as e:
                    row["problems"] = [*o.problems, str(e)]
                else:
                    refused = _commit(after)
                    if refused:
                        row["problems"] = [*o.problems, *refused]
                        row["set"] = []
                    else:
                        applied.append([{"id": i, "xml": x} for i, x in o.parts])
            report.append(row)
        answer: dict[str, Any] = {"sections": report, "applied": applied}
        return _changed(ctx, args, answer)

    def handle_remove(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        ids = (
            [str(i) for i in cast(list[Any], args["ids"])]
            if isinstance(args.get("ids"), list)
            else [str(args.get("id") or "")]
        )
        try:
            after = svgsource.remove_parts(vs.source, ids)
        except ValueError as e:
            return ToolResult(text=f"Error: {e} Nothing was removed.", is_error=True)
        problems = _commit(after, removing=ids)
        if problems:
            return _refuse(problems, "Nothing was removed.")
        return ToolResult(text=json.dumps({"removed": ids, "version": vs.version}))

    def handle_get(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        part = args.get("id")
        if not part and len(vs.source) > MAX_GET_CHARS and not args.get("full"):
            # A big document is not read whole by default: its summary and hierarchy say where to look.
            data = vs.source.encode()
            return ToolResult(
                text=json.dumps(
                    {
                        "version": vs.version,
                        "approved_version": vs.approved_version,
                        "too_large": f"The SVG is {len(vs.source)} characters; here is its outline instead.",
                        "summary": xmlinspect.summary(data),
                        "structure": xmlinspect.structure(data),
                        "next": "get_svg with an `id` for one part, or `full: true` for all of it.",
                    }
                )
            )
        if not part:
            return ToolResult(
                text=json.dumps({"version": vs.version, "approved_version": vs.approved_version, "svg": vs.source})
            )
        root = svgsource.parse(vs.source)
        nodes = svgsource.part_nodes(root, str(part))
        if not nodes:
            known = ", ".join(i for i in svgsource.element_ids(root)[:30]) or "none yet"
            return ToolResult(text=f"Error: there is no part {part!r}. Ids: {known}.", is_error=True)
        return ToolResult(text=json.dumps({"id": part, "svg": [svgsource.dump(n) for n in nodes]}))

    def handle_list(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        root = svgsource.parse(vs.source)
        return ToolResult(
            text=json.dumps(
                {"version": vs.version, "approved_version": vs.approved_version, "parts": svgsource.outline(root)}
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
        vs.source = snap
        vs.snapshot()
        return ToolResult(text=json.dumps({"restored_from": version, "version": vs.version}))

    def source_of(which: Any) -> tuple[str, str]:
        """(source, name) of `which`: the current drawing (None), "approved", or a version number."""
        if which in (None, "", "current"):
            return vs.source, f"version {vs.version}"
        if which == "approved":
            return vs.approved, f"approved (version {vs.approved_version})"
        try:
            v = int(which)
        except (TypeError, ValueError) as e:
            raise ValueError(f"A version is a number, 'approved' or 'current', not {which!r}.") from e
        snap = vs.snapshots.get(v)
        if snap is None:
            raise ValueError(f"There is no version {v}. Versions: {sorted(vs.snapshots)[-10:]}.")
        return snap, f"version {v}"

    def handle_render(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            region = harness.parse_region(args.get("region"))
            source, name = source_of(args.get("version"))
            png = vs.png(svgsource.with_grid(source, vs.brief) if args.get("grid") else source)
            if region is not None:
                png = harness.crop_png(png, region)
        except (ValueError, SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        ref = harness.store_artifact(ctx, png, kind="diagram_render", media_type="image/png")
        body = {"version": vs.version, "rendered": name, "render": f"artifact://{ref.sha256}"}
        return ToolResult(text=json.dumps(body), artifacts=[ref], image_refs=[ref.sha256])

    def handle_compare(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        """Before and after side by side with what changed marked, and how much changed."""
        try:
            before, bname = source_of(args.get("a", "approved"))
            after, aname = source_of(args.get("b"))
            png, share, box = diff_pngs(vs.png(before), vs.png(after))
        except (ValueError, SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        ref = harness.store_artifact(ctx, png, kind="diagram_render", media_type="image/png")
        body: dict[str, Any] = {
            "a": bname,
            "b": aname,
            "changed_share": round(share, 4),
            "changed_box": box,
            "render": f"artifact://{ref.sha256}",
            "layout": "left: a, middle: b, right: b with the changed pixels in red",
        }
        return ToolResult(text=json.dumps(body), artifacts=[ref], image_refs=[ref.sha256])

    def handle_lint(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        """Every lint of the current source: static warnings and the render-based layout ones."""
        try:
            rep = vs.report()
            static = lint.lint(svgsource.parse(vs.source), vs.brief)
        except (ValueError, SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        return ToolResult(
            text=json.dumps({"warnings": static + rep.warnings, "layout_problems": rep.problems, "version": vs.version})
        )

    def handle_specialist(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        ids = {e.id: e for e in vs.brief.elements}
        eid = str(args.get("id") or "")
        if eid not in ids:
            return ToolResult(
                text=f"Error: id {eid!r} is not a brief element. Elements: {', '.join(ids) or '(none)'}.", is_error=True
            )
        try:
            x, y, w, h = (float(args[k]) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError):
            return ToolResult(
                text="Error: give the box the element must fill as numbers x, y, w, h (pixels, origin top-left).",
                is_error=True,
            )
        what = str(args.get("what") or ids[eid].what).strip()
        try:
            got = specialist.ask(what, model=cast("str | None", args.get("model")), run=specialist.runner())
            xml, shapes = specialist.fit(str(got.get("svg") or ""), eid, (x, y, w, h), vs.brief)
        except (ValueError, RuntimeError, TimeoutError) as e:
            return ToolResult(
                text=f"Error: the specialist could not draw {eid!r}: {e} Draw it yourself, or try other words.",
                is_error=True,
            )
        if len(xml) > specialist.MAX_XML:
            return ToolResult(
                text=f"Error: the specialist's {eid!r} is {len(xml)} characters, more than the {specialist.MAX_XML} you can place. Ask for a simpler picture (`what`: fewer details).",
                is_error=True,
            )
        answer = {
            "id": eid,
            "xml": xml,
            "shapes": shapes,
            "model": got.get("model"),
            "seconds": got.get("seconds"),
            "next": "place it with set_part (nothing has changed yet)",
        }
        return ToolResult(text=json.dumps(answer))

    def handle_measure(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        """Boxes of drawn parts, and the size text will take, so labels can be placed before they are drawn."""
        out: dict[str, Any] = {}
        try:
            root = svgsource.parse(vs.source)
            raw = args.get("ids")
            ids = [str(i) for i in cast(list[Any], raw)] if isinstance(raw, list) else [e.id for e in vs.brief.elements]
            boxes: dict[str, Any] = {}
            for i in ids:
                if not svgsource.part_nodes(root, i):
                    boxes[i] = None
                    continue
                b = svgsource.element_box(root, i, vs.brief, vs.font_files)
                boxes[i] = None if b is None else [round(x) for x in b]
            out["boxes"] = boxes
            texts_raw = args.get("texts")
            if isinstance(texts_raw, list):
                sizes: list[dict[str, Any]] = []
                for item in cast(list[Any], texts_raw)[:20]:
                    d = cast(dict[str, Any], item) if isinstance(item, dict) else {"text": str(item)}
                    size = float(d.get("size") or 16)
                    box = svgsource.measure_text(str(d.get("text", "")), size, vs.brief, vs.font_files)
                    sizes.append(
                        {
                            "text": d.get("text"),
                            "size": size,
                            "width": None if box is None else round(box[2]),
                            "height": None if box is None else round(box[3]),
                        }
                    )
                out["texts"] = sizes
        except (ValueError, SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        return ToolResult(text=json.dumps(out))

    def handle_check(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        try:
            rep = vs.report()
        except (ValueError, SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        return ToolResult(
            text=json.dumps(
                {
                    "ok": rep.ok,
                    "problems": rep.problems,
                    "missing_elements": rep.missing,
                    "warnings": rep.warnings[:12],
                    **universal.feedback(rep.findings, limit=8),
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
        if vs.judgements >= harness.MAX_JUDGEMENTS:
            return ToolResult(
                text=f"Error: the most judgements a run may ask for is {harness.MAX_JUDGEMENTS}.", is_error=True
            )
        if vs.source == svgsource.empty_source(vs.brief):
            return ToolResult(
                text="Error: the drawing is empty; write something before asking for a judgement.", is_error=True
            )
        try:
            held = {r.sentence for r in vs.report(vs.approved).relations if r.holds}
            now = vs.report()
            candidate = vs.png()
            previous = vs.png(vs.approved)
        except (ValueError, SvgValidationError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        # A position that held in the approved drawing and no longer does is a regression a number can see: no judge is asked.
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
                        "judgements_left": harness.MAX_JUDGEMENTS - vs.judgements,
                        "note": "The approved drawing is back. Make the change in a way that keeps those positions.",
                    }
                )
            )
        if vs.judge_review:
            # A reviewer, not a pairwise look: it has the source, the diff, the measurements and high-resolution crops, so a small
            # real edit is visible to it. One verdict, no swapped order, so no "unverified" and no reconsidering pass.
            try:
                verdict = review.review_step(
                    ctx,
                    brief=vs.brief,
                    approved=vs.approved,
                    candidate=vs.source,
                    approved_report=vs.report(vs.approved),
                    candidate_report=now,
                    approved_png=previous,
                    candidate_png=candidate,
                    font_files=vs.font_files,
                    model=vs.judge_model,
                    client=vs.client,
                    cite=vs.judge_cites,
                )
            except judge.JudgeFailed as e:
                return ToolResult(
                    text=f"Error: the judge could not run: {e}. Your drawing is unchanged and not yet approved.",
                    is_error=True,
                )
            verdicts = 1
            key = judge.finding_key(verdict)
            again = judge.same_finding(key, vs.last_finding)
        else:
            cand_ref = harness.store_artifact(ctx, candidate, kind="diagram_render", media_type="image/png")
            prev_ref = harness.store_artifact(ctx, previous, kind="diagram_render", media_type="image/png")
            try:
                verdict = judge.judge_step(
                    ctx,
                    reference_sha=None,
                    previous_sha=prev_ref.sha256,
                    candidate_sha=cand_ref.sha256,
                    rubric=vs.brief.rubric(),
                    model=vs.judge_model,
                    client=vs.client,
                    prompt=judge.CITED_PROMPT if vs.judge_cites else judge.JUDGE_PROMPT,
                    template=judge.JUDGE_TEMPLATE,
                    context=vs.brief.context(),
                    cite=vs.judge_cites,
                )
            except judge.JudgeFailed as e:
                return ToolResult(
                    text=f"Error: the judge could not run: {e}. Your drawing is unchanged and not yet approved.",
                    is_error=True,
                )
            key = judge.finding_key(verdict)
            again = judge.same_finding(key, vs.last_finding)
            verdicts = 1
            if again and vs.repeats + 1 >= judge.REPEATS_RECONSIDER and vs.repeats + 1 < judge.REPEATS_STALL:
                # The same complaint a second time in a row: ask the judge to look again and say it differently, once.
                with suppress(judge.JudgeFailed):  # on failure the first verdict stands
                    verdict = judge.judge_step(
                        ctx,
                        reference_sha=None,
                        previous_sha=prev_ref.sha256,
                        candidate_sha=cand_ref.sha256,
                        rubric=vs.brief.rubric(),
                        model=vs.judge_model,
                        client=vs.client,
                        prompt=judge.CITED_PROMPT if vs.judge_cites else judge.JUDGE_PROMPT,
                        template=judge.JUDGE_TEMPLATE,
                        context=vs.brief.context() + "\n" + judge.RECONSIDER.format(finding=vs.last_finding),
                        cite=vs.judge_cites,
                    )
                    verdicts = 2  # the second verdict is a judge call of its own: it counts against the cap
                key = judge.finding_key(verdict)
                again = judge.same_finding(key, vs.last_finding)
        vs.repeats = vs.repeats + 1 if again else 0
        vs.last_finding = key
        vs.judgements += verdicts
        vs.last = verdict
        kept = verdict.verdict == "better"
        vs.apply_judgement(kept=kept, done=judge.settles(verdict.verdict, verdict.done, kept))
        accepted = (
            [harness.store_artifact(ctx, vs.approved.encode(), kind="diagram_svg", media_type="image/svg+xml")]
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
                    **({"citation": verdict.citation} if verdict.citation else {}),
                    **({"ignored_complaint": verdict.ungrounded} if verdict.ungrounded else {}),
                    "reason": verdict.reason,
                    "finding": key,
                    **({"verdicts": verdicts} if verdicts > 1 else {}),
                    **(
                        {"finding_repeats": vs.repeats, "note_on_progress": _progress_note(vs.repeats)}
                        if vs.repeats
                        else {}
                    ),
                    **({"stalled": True} if vs.repeats >= judge.REPEATS_STALL else {}),
                    "code_problems_left": outstanding,
                    "quality": universal.quality(vs.report(vs.approved if kept else None).findings),
                    "approved_version": vs.approved_version,
                    "version": vs.version,
                    "judgements_left": harness.MAX_JUDGEMENTS - vs.judgements,
                    "note": ""
                    if kept
                    else "Your step was reverted to the last approved drawing. Try a different change.",
                }
            ),
        )

    def check_complete(_args: dict[str, Any]) -> list[str]:
        if vs.approved == svgsource.empty_source(vs.brief):
            return ["Nothing has been approved yet: write the diagram and call judge."]
        problems: list[str] = []
        if not vs.approved_done:
            problems.append(
                "The last judge verdict did not say the approved drawing is good enough to stop. Act on its worst_part, then call judge."
            )
        try:
            problems += vs.report(vs.approved).problems
        except (ValueError, SvgValidationError) as e:
            problems.append(str(e))
        return problems

    show: dict[str, Any] = {"show": {"type": "boolean", "description": "Show the drawing afterwards (default true)."}}
    part_item: dict[str, Any] = {
        "type": "object",
        "properties": {"id": {"type": "string"}, "xml": {"type": "string"}},
        "required": ["id", "xml"],
    }
    section_tool = [
        ToolSpec(
            name="draw_section",
            description=(
                "Draw a big diagram a part at a time: each section is given to a sub-agent that draws only the elements `ids` "
                "(brief element ids) inside an optional `region` {x, y, width, height} (the picture's own coordinates), printing "
                "only the `labels` (words from the brief) you give it, following your `notes`. Sections run one after another and "
                "their parts are set in the drawing like set_part; one that fails changes nothing. Up to 4 per call. Use it when "
                "the diagram has many elements or distinct areas; then look at the whole and fix the seams yourself."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "sections": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "ids": {"type": "array", "items": {"type": "string"}},
                                "region": {
                                    "type": "object",
                                    "properties": {
                                        "x": {"type": "integer"},
                                        "y": {"type": "integer"},
                                        "width": {"type": "integer"},
                                        "height": {"type": "integer"},
                                    },
                                },
                                "labels": {"type": "array", "items": {"type": "string"}},
                                "notes": {"type": "string"},
                            },
                            "required": ["ids"],
                        },
                    },
                    "max_turns": {"type": "integer", "description": "Turns for each section agent (default 10)."},
                    **show,
                },
                "required": ["sections"],
            },
            handler=handle_section,
            read_only=False,
        )
    ]
    scripts = sandbox.code_tools(
        vs.code,
        docs=script.docs_for(
            shapes=vs.profile.shapes_library, xml="xml" in vs.profile.host, inspect="inspect" in vs.profile.host
        ),
        handle=handle_script,
        functions=host_functions,
        begin=begin_call,
        extra_properties=show,
        description="Here emit(...) sends SVG parts to the drawing exactly like set_part, so use it for repeated or computed shapes.",
    )
    specs = [
        ToolSpec(
            name="write_svg",
            description="Replace the whole document with `svg` (<svg>...</svg>; size, background and font are already set). All or nothing.",
            parameters={"type": "object", "properties": {"svg": {"type": "string"}, **show}, "required": ["svg"]},
            handler=handle_write,
            read_only=False,
        ),
        ToolSpec(
            name="set_part",
            description=(
                "Add or redraw one element: `id` and `xml` (one element whose id attribute is that id; a <g> holds several shapes). "
                "It replaces the element of that id (and its `<id>__...` parts) where it was, or is added on top. Several at once as `parts`."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "xml": {"type": "string"},
                    "parts": {"type": "array", "items": part_item},
                    **show,
                },
            },
            handler=handle_set_part,
            read_only=False,
        ),
        ToolSpec(
            name="patch_svg",
            description="Exact text replacements in the current SVG, in order: each `old` must occur exactly once (add context to make it so). All or nothing.",
            parameters={
                "type": "object",
                "properties": {
                    "edits": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"old": {"type": "string"}, "new": {"type": "string"}},
                            "required": ["old", "new"],
                        },
                    },
                    **show,
                },
                "required": ["edits"],
            },
            handler=handle_patch,
            read_only=False,
        ),
        *(scripts if vs.profile.python else []),
        *([] if section else section_tool),
        ToolSpec(
            name="remove_part",
            description="Remove an element by id (and its `<id>__...` parts), or several as 'ids'. The only way to drop a brief element.",
            parameters={
                "type": "object",
                "properties": {"id": {"type": "string"}, "ids": {"type": "array", "items": {"type": "string"}}},
            },
            handler=handle_remove,
            read_only=False,
        ),
        ToolSpec(
            name="get_svg",
            description=(
                "The current SVG text (version numbers included), or just the part with `id`. A document over "
                f"{MAX_GET_CHARS} characters comes as its summary and element hierarchy unless `full` is true."
            ),
            parameters={"type": "object", "properties": {"id": {"type": "string"}, "full": {"type": "boolean"}}},
            handler=handle_get,
            read_only=True,
        ),
        ToolSpec(
            name="list_parts",
            description="The ids in the drawing and their tags, and its version numbers.",
            parameters={"type": "object", "properties": {}},
            handler=handle_list,
            read_only=True,
        ),
        ToolSpec(
            name="render",
            description=(
                "Show the drawing as it renders (now, or an earlier `version`, or 'approved'). Optional region {x, y, width, height} "
                "to zoom in on. The answer gives the picture's artifact ref, which InspectImage can view again, crop and zoom."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "version": {
                        "type": ["integer", "string"],
                        "description": "A version number, 'approved' or 'current'.",
                    },
                    "grid": {
                        "type": "boolean",
                        "description": "Overlay a coordinate grid (a line and number every 100 px) to read positions.",
                    },
                    "region": {
                        "type": "object",
                        "properties": {
                            "x": {"type": "integer"},
                            "y": {"type": "integer"},
                            "width": {"type": "integer", "minimum": 1},
                            "height": {"type": "integer", "minimum": 1},
                        },
                    },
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
            name="compare",
            description=(
                "Two versions side by side with what changed marked in red, and the share of the picture that changed. `a` "
                "(default 'approved') and `b` (default the current drawing) are a version number, 'approved' or 'current'. Use it to "
                "check that a change touched only what you meant to."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "a": {"type": ["integer", "string"]},
                    "b": {"type": ["integer", "string"]},
                },
            },
            handler=handle_compare,
            read_only=True,
        ),
        ToolSpec(
            name="lint",
            description=(
                "Every lint of the current SVG: a path that will not draw, a shape with no size or no fill, a use or fill pointing at a "
                "missing id, text too small, over other text or off the picture, low contrast. Free. Change answers carry the cheap ones."
            ),
            parameters={"type": "object", "properties": {}},
            handler=handle_lint,
            read_only=True,
        ),
        ToolSpec(
            name="specialist_part",
            description=(
                "Ask a specialist drawing model for one brief element: `id`, what to draw (`what`, default the element's own words) "
                "and the box `x`, `y`, `w`, `h` it must fill. Returns an SVG group in the palette, fitted to the box, to place with "
                "`set_part`; it changes nothing itself."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "what": {"type": "string"},
                    "x": {"type": "number"},
                    "y": {"type": "number"},
                    "w": {"type": "number"},
                    "h": {"type": "number"},
                    "model": {
                        "type": "string",
                        "description": "a strata-models model of the svg-draw role (default the role's own)",
                    },
                },
                "required": ["id", "x", "y", "w", "h"],
            },
            handler=handle_specialist,
            read_only=True,
        ),
        ToolSpec(
            name="measure",
            description=(
                "Measured boxes [x0,y0,x1,y1] of drawn elements (`ids`, default all brief elements) and the width and height that "
                "`texts` ([{text, size}]) will take in the brief's font, so you can place and size labels before drawing."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "ids": {"type": "array", "items": {"type": "string"}},
                    "texts": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"text": {"type": "string"}, "size": {"type": "number"}},
                        },
                    },
                },
            },
            handler=handle_measure,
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
            description="Put the drawing back to an earlier version number (see get_svg or any change's answer).",
            parameters={"type": "object", "properties": {"version": {"type": "integer"}}, "required": ["version"]},
            handler=handle_rollback,
            read_only=False,
        ),
    ]

    def check_section_complete(_args: dict[str, Any]) -> list[str]:
        """A section has no judge: it is done when its own code checks pass on what is drawn now."""
        if vs.source == svgsource.empty_source(vs.brief):
            return ["Nothing is drawn yet."]
        try:
            return vs.report().problems
        except (ValueError, SvgValidationError) as e:
            return [str(e)]

    if section:
        specs = [sp for sp in specs if sp.name not in _SECTION_WITHOUT]
    specs = [sp for sp in specs if profiles.offers(vs.profile, sp.name)]
    extras = [
        t for t in keel_builtin_tools() if vs.profile.inspection_builtins or t.name not in profiles.INSPECTION_BUILTINS
    ]
    complete = make_complete_tool(
        criteria=vs.brief.criteria(), check=check_section_complete if section else check_complete
    )
    return ToolGroup([*specs, *extras, complete])
