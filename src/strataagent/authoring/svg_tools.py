"""SVG-domain tool groups bound to the common artifact revision and replay ledger.

The existing task packages own SVG syntax, fitting, rendering and reference-image analysis. These adapters keep that
expertise in one place. Successful legacy changes are translated into the same atomic artifact candidates as write/edit;
only explicitly deterministic mutations are replayed. The common `ToolGroup.get_spec` interface keeps this a supported
composition point rather than a route into tool-grant internals.
"""

import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any, TypeVar, cast

from strata_python.svg import Drawing, Shape

from strataagent import artifacts
from strataagent.authoring.kind import ToolBinding
from strataagent.authoring.session import Session
from strataagent.diagrams import harness as shape_harness
from strataagent.diagrams import sections as section_tools
from strataagent.diagrams import svg_harness
from strataagent.diagrams.brief import DiagramBrief
from strataagent.tools import ToolContext, ToolResult, ToolSpec

LegacyState = TypeVar("LegacyState")


def bind_task_tools[LegacyState](
    sess: Session,
    legacy: LegacyState,
    sync: Callable[[LegacyState, Any], None],
    artifact_of: Callable[[LegacyState], Any],
    specs: list[ToolSpec],
    group: str,
) -> list[ToolBinding]:
    """Adapt task handlers to the common commit. `sync` restores the legacy view before each call."""
    out: list[ToolBinding] = []
    for original in specs:
        spec = original

        def call(ctx: ToolContext, args: dict[str, Any], spec: ToolSpec = spec) -> ToolResult:
            before = sess.artifact
            sync(legacy, before)
            result = spec.handler(ctx, args)
            if result.is_error:
                return result
            after = artifact_of(legacy)
            problems = sess.kind.shape_problems(after)
            if problems:
                sync(legacy, before)
                return ToolResult(text="Error: " + "; ".join(problems), is_error=True)
            if sess.artifact is None or sess.kind.text_hash(after) != sess.kind.text_hash(before):
                sess.set_artifact(after, dict(args), produced_by=spec.name)
            sess.record_if_passed()
            if not result.text.startswith("{"):
                return result
            try:
                data = json.loads(result.text)
            except ValueError:
                return result
            if not isinstance(data, dict):
                return result
            if "version" in data:
                data["version"] = sess.version
            if "approved_version" in data:
                data["approved_version"] = sess.approved_version or 0
            return replace(result, text=json.dumps(data, ensure_ascii=False))

        out.append(ToolBinding(replace(spec, handler=cast(Any, call)), replay=not spec.read_only, group=group))
    return out


def specialist_part_tool(brief: Any) -> ToolSpec:
    """Use the existing strata-models SVG specialist for one proposed part, never for another authoring model call."""
    from strataagent.diagrams import specialist

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        del ctx  # this tool has no artifact or filesystem effect: set_part must place its proposal deterministically
        request, element_id = (s.strip() for s in (str(args.get("request") or ""), str(args.get("id") or "")))
        if not request or not element_id:
            return ToolResult(text="Error: name the part and the element id for the specialist drawing.", is_error=True)
        box: Any = args.get("box")
        if not isinstance(box, dict):
            return ToolResult(text="Error: box is an object with x, y, width and height.", is_error=True)
        safe_box = cast("dict[str, Any]", box)
        try:
            xywh = (
                float(safe_box["x"]),
                float(safe_box["y"]),
                float(safe_box["width"]),
                float(safe_box["height"]),
            )
            if xywh[2] <= 0 or xywh[3] <= 0:
                return ToolResult(text="Error: width and height must be positive.", is_error=True)
            got = specialist.ask(
                request,
                model=None,
                run=specialist.runner(),
                size=(max(1, round(xywh[2])), max(1, round(xywh[3]))),
            )
            svg, shapes = specialist.fit(str(got.get("svg") or ""), element_id, xywh, brief)
        except (KeyError, TypeError, ValueError, RuntimeError, TimeoutError) as e:
            return ToolResult(text=f"Error: the specialist could not draw this part: {e}", is_error=True)
        if len(svg) > specialist.MAX_XML:
            return ToolResult(
                text="Error: the specialist's drawing is too large to place; ask for a simpler part.", is_error=True
            )
        return ToolResult(text=json.dumps({"xml": svg, "shapes": shapes}))

    return ToolSpec(
        name="specialist_part",
        description=(
            "Ask the strata-models SVG specialist for one part (for example a barn or one icon), not the whole diagram. "
            "It returns a fitted SVG group for you to place with set_part. It changes no drawing itself, and is not replayed."
        ),
        parameters={
            "type": "object",
            "properties": {
                "request": {"type": "string", "description": "The one object/part to draw."},
                "id": {"type": "string", "description": "The id to give the returned group when you place it."},
                "box": {
                    "type": "object",
                    "properties": {key: {"type": "number"} for key in ("x", "y", "width", "height")},
                    "required": ["x", "y", "width", "height"],
                },
            },
            "required": ["request", "id", "box"],
        },
        handler=handle,
        read_only=True,
    )


def raw_svg_tools(sess: Session) -> list[ToolBinding]:
    """Inspection, part editing and render tools from the SVG-source task, excluding its separate judge."""
    from strataagent.authoring.kinds import diagram_svg

    brief = diagram_svg.diagram_brief(sess.brief)
    legacy = cast(svg_harness.SvgSession | None, sess.state.get("svg_source_session"))
    if legacy is None:
        legacy = svg_harness.new_session(
            brief,
            font_files=diagram_svg.font_files_for_brief(sess.brief),
            judge_model=sess.models.get("judge", ""),
            client=sess.client,
            start_xml=cast("str | None", sess.brief.get("_start_xml")),
        )
        sess.state["svg_source_session"] = legacy
        if sess.brief.get("_start_xml") and sess.artifact is None:
            # A whole model draft may be supplied by strata-models. It is recorded as an initial artifact, not a fake
            # first write by the author; later ordinary section changes replay from their stored XML, not another call.
            sess.set_artifact({"svg": legacy.source}, {"name": "model_draft"}, produced_by="starter")
    legacy.client = sess.client

    def sync(session: svg_harness.SvgSession, artifact: Any) -> None:
        source = cast(dict[str, Any], artifact or {"svg": ""}).get("svg")
        session.source = (
            source if isinstance(source, str) and source.strip() else svg_harness.svgsource.empty_source(brief)
        )

    def artifact_of(session: svg_harness.SvgSession) -> dict[str, Any]:
        return {"svg": session.source}

    names = ("get_svg", "list_parts", "set_part", "remove_part", "render", "compare", "lint", "measure")
    group = svg_harness.build_tool_group(legacy)
    out = bind_task_tools(
        sess,
        legacy,
        sync,
        artifact_of,
        [group.get_spec(name) for name in names],
        "svg",
    )
    raw_options = sess.brief.get("_tool_groups", ())
    options = (raw_options,) if isinstance(raw_options, str) else tuple(cast(list[str], raw_options))
    unknown = sorted(set(options) - {"draw_section", "specialist_part"})
    if unknown:
        raise ValueError(f"Unknown SVG model tool groups: {', '.join(unknown)}")
    if "draw_section" in options:
        section_spec = group.get_spec("draw_section")

        def draw_section(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
            # The legacy handler validates and applies child parts. Their exact recorded parts must also reach the
            # common artifact before any judge or next tool reads it, not only when the run is later replayed.
            sync(legacy, sess.artifact)
            result = section_spec.handler(ctx, args)
            if result.is_error:
                return result
            applied = _replay_sections(sess, ctx, args, {"text": result.text})
            if applied.is_error:
                raise RuntimeError(f"The live section could not enter the common artifact ledger: {applied.text}")
            sync(legacy, sess.artifact)
            body = json.loads(result.text)
            body["version"] = sess.version
            text = json.dumps(body, ensure_ascii=False)
            # Do not rely on an optional spill: the engine's bounded event is a summary. Persist the exact applied
            # groups for deterministic reconstruction without the model, linked to this tool and originating run.
            ref = artifacts.store_text(
                ctx.session,
                text,
                kind="tool_output",
                media_type="application/json",
                produced_by_run_id=ctx.run_id,
                meta={"tool": "draw_section", "purpose": "recorded_effects"},
                commit=ctx.pending_mcp is None,
                root=ctx.artifact_root,
            )
            return replace(result, text=text, artifacts=[*result.artifacts, ref])

        out.append(
            ToolBinding(
                replace(section_spec, handler=draw_section),
                group="svg-model",
                replay_recorded=lambda ctx, args, res: _replay_sections(sess, ctx, args, res),
            )
        )
    if "specialist_part" in options:
        # A specialist proposes a part without changing the drawing. The later set_part is deterministic and replayable,
        # so its XML is restored without asking strata-models to draw it again.
        out.append(ToolBinding(specialist_part_tool(brief), group="svg-model"))
    return out


def _full_recorded_section_text(ctx: ToolContext, result: dict[str, Any]) -> str | None:
    """Use the tool-output artifact with this exact tool and run, not a different image or another operation's text."""
    for sha in reversed(cast(list[str], result.get("artifacts") or [])):
        ref, data = artifacts.read_bytes(ctx.session, str(sha), root=ctx.artifact_root)
        if (
            ref.kind == "tool_output"
            and ref.meta.get("tool") == "draw_section"
            and ref.produced_by_run_id == ctx.run_id
        ):
            return data.decode("utf-8")
    return None


def _replay_sections(sess: Session, ctx: ToolContext, args: dict[str, Any], result: dict[str, Any]) -> ToolResult:
    """Apply a section-producing tool's child result from the ledger, without asking that child model again."""
    try:
        # ToolGroup.execute stores a long result in tool_output and returns an artifact stub; the engine also clips the
        # event text at 2 KB. Only the full artifact, not the bounded ledger snippet, can reconstruct all XML parts.
        text = _full_recorded_section_text(ctx, result) or str(result.get("text") or "")
        groups = section_tools.recorded_parts(text)
    except (KeyError, OSError, UnicodeDecodeError, ValueError) as e:
        return ToolResult(text=f"Invalid recorded section result: {e}", is_error=True)
    source = cast(dict[str, Any], sess.artifact or {}).get("svg")
    try:
        # Preserve kind-private flow state without leaking it into the persisted diagram schema; errors during
        # reconstruction are returned as tool errors, not exceptions escaping the replay boundary.
        from strataagent.authoring.kinds import diagram_svg

        svg = (
            source
            if isinstance(source, str) and source.strip()
            else svg_harness.svgsource.empty_source(diagram_svg.diagram_brief(sess.brief))
        )
        for parts in groups:
            # Recorded sections store {id, xml}; set_parts takes the established (id, xml) tuples.
            tagged = [(str(p["id"]), str(p["xml"])) for p in parts]
            # A section is one validated change in the original too; preserving each one keeps the parent/version chain exact.
            svg = svg_harness.svgsource.set_parts(svg, tagged)
            sess.set_artifact({"svg": svg}, dict(args), produced_by="draw_section")
    except (ValueError, TypeError) as e:
        return ToolResult(text=f"Recorded section could not be applied: {e}", is_error=True)
    sess.record_if_passed()
    return ToolResult(text=json.dumps({"applied_groups": len(groups), "version": sess.version}))


def _shape_drawing(brief: DiagramBrief, artifact: Any) -> Drawing:
    raw = cast(dict[str, Any], artifact or {})
    return Drawing(
        width=brief.width,
        height=brief.height,
        background=brief.background,
        font_family=brief.font_family,
        shapes=[Shape.model_validate(s) for s in raw.get("shapes", [])],
    )


def diagram_shape_tools(sess: Session) -> list[ToolBinding]:
    """The structured `Drawing` path from the diagram task, with its original part operations and checks."""
    from strataagent.authoring.kinds import diagram_svg
    from strataagent.authoring.kinds import redraw as redraw_kind

    brief = diagram_svg.diagram_brief(sess.brief)
    legacy = cast(shape_harness.DiagramSession | None, sess.state.get("diagram_shape_session"))
    if legacy is None:
        legacy = shape_harness.new_session(
            brief,
            font_files=diagram_svg.font_files_for_brief(sess.brief),
            judge_model=sess.models.get("judge", ""),
            client=sess.client,
            initial=_shape_drawing(brief, {"shapes": []}),
        )
        sess.state["diagram_shape_session"] = legacy
    legacy.client = sess.client

    def sync(session: shape_harness.DiagramSession, artifact: Any) -> None:
        session.drawing = _shape_drawing(brief, artifact)

    def artifact_of(session: shape_harness.DiagramSession) -> Any:
        return redraw_kind.shapes_artifact(session.drawing)

    group = shape_harness.build_tool_group(legacy)
    names = ("add_shape", "edit_shape", "remove_shape", "list_shapes", "render")
    return bind_task_tools(
        sess,
        legacy,
        sync,
        artifact_of,
        [group.get_spec(name) for name in names],
        "shapes",
    )


def reference_tools(sess: Session) -> list[ToolBinding]:
    """Compose the shared redraw pixel tools with the explicit replay/group metadata."""
    from strataagent.authoring.kinds.redraw import extra_tools as pixel_tools

    return [
        ToolBinding(
            spec=spec,
            replay=spec.name in sess.kind.replayed_tools,
            group="reference",
        )
        for spec in pixel_tools(sess)
    ]
