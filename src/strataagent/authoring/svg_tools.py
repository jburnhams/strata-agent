"""SVG-domain tool groups bound to the common artifact revision and replay ledger.

The existing task packages own SVG syntax, fitting, rendering and reference-image analysis. These adapters keep that
expertise in one place. Successful legacy changes are translated into the same atomic artifact candidates as write/edit;
only explicitly deterministic mutations are replayed. The common `ToolGroup.get_spec` interface keeps this a supported
composition point rather than a route into tool-grant internals.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any, TypeVar, cast

from strata_python.svg import Drawing, Shape

from strataagent.authoring.kind import ToolBinding
from strataagent.authoring.session import Session
from strataagent.diagrams import harness as shape_harness
from strataagent.diagrams import sections as section_tools
from strataagent.diagrams import svg_harness
from strataagent.diagrams.brief import DiagramBrief
from strataagent.redraw import harness as redraw_harness
from strataagent.tools import ToolContext, ToolResult, ToolSpec

LegacyState = TypeVar("LegacyState")


def bind_task_tools(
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


def raw_svg_tools(sess: Session) -> list[ToolBinding]:
    """Inspection, part editing and render tools from the SVG-source task, excluding its separate judge."""
    from strataagent.authoring.kinds import diagram_svg

    brief = diagram_svg.diagram_brief(sess.brief)
    legacy = cast(svg_harness.SvgSession | None, sess.runtime.get("svg_source_session"))
    if legacy is None:
        legacy = svg_harness.new_session(
            brief,
            font_files=diagram_svg.font_files_for(brief),
            judge_model=sess.models.get("judge", ""),
            client=sess.client,
            start_xml=cast("str | None", sess.brief.get("_start_xml")),
        )
        sess.runtime["svg_source_session"] = legacy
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
            return replace(result, text=json.dumps(body, ensure_ascii=False))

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
        out.append(ToolBinding(group.get_spec("specialist_part"), group="svg-model"))
    return out


def _replay_sections(sess: Session, _ctx: ToolContext, args: dict[str, Any], result: dict[str, Any]) -> ToolResult:
    """Apply a section-producing tool's child result from the ledger, without asking that child model again."""
    try:
        groups = section_tools.recorded_parts(str(result.get("text") or ""))
    except ValueError as e:
        return ToolResult(text=f"Invalid recorded section result: {e}", is_error=True)
    source = cast(dict[str, Any], sess.artifact or {}).get("svg")
    svg = (
        source
        if isinstance(source, str) and source.strip()
        else svg_harness.svgsource.empty_source(DiagramBrief.model_validate(sess.brief))
    )
    try:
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
    legacy = cast(shape_harness.DiagramSession | None, sess.runtime.get("diagram_shape_session"))
    if legacy is None:
        legacy = shape_harness.new_session(
            brief,
            font_files=diagram_svg.font_files_for(brief),
            judge_model=sess.models.get("judge", ""),
            client=sess.client,
            initial=_shape_drawing(brief, {"shapes": []}),
        )
        sess.runtime["diagram_shape_session"] = legacy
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
    """Reference-image inspection, colour recovery, tracing and position fitting from the redraw task."""
    from strataagent.authoring.kinds import redraw as redraw_kind

    image = redraw_kind.read_reference(sess.brief)
    width, height = redraw_kind.reference_size(sess.brief)

    def drawing(artifact: Any) -> Drawing:
        return redraw_kind.drawing_from(sess.brief, artifact or {"shapes": []})

    legacy = cast(redraw_harness.RedrawSession | None, sess.runtime.get("redraw_session"))
    if legacy is None:
        legacy = redraw_harness.new_session(
            image,
            hashlib.sha256(image).hexdigest(),
            width=width,
            height=height,
            rubric=redraw_kind.criteria_for(sess.brief),
            judge_model=sess.models.get("judge", ""),
            client=sess.client,
            background=str(sess.brief.get("background") or "#ffffff"),
        )
        sess.runtime["redraw_session"] = legacy
    legacy.client = sess.client

    def sync(session: redraw_harness.RedrawSession, artifact: Any) -> None:
        session.drawing = drawing(artifact)

    def artifact_of(session: redraw_harness.RedrawSession) -> Any:
        return redraw_kind.shapes_artifact(session.drawing)

    group = redraw_harness.build_tool_group(legacy)
    names = (
        "colours",
        "sample_colour",
        "set_white_point",
        "trace_pattern",
        "fit_lattice",
        "trace_parts",
        "compare",
        "check_positions",
    )
    return bind_task_tools(
        sess,
        legacy,
        sync,
        artifact_of,
        [group.get_spec(name) for name in names],
        "reference",
    )
