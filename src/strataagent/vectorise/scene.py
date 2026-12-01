"""Versioned Scene Graph and deterministic SVG compiler (§10 of research spec).

SVG is an export format, not the internal source of truth. `SceneGraph` stores typed geometric primitives
(`line`, `circle`, `rect`, `ellipse`, `polyline`) alongside local `fallback_svg` fragments, preserving stable IDs,
provenance, and ignored-residual decisions."""

from typing import Any, Literal
from xml.sax.saxutils import escape

from pydantic import Field
from strata_python.contracts import ApiModel


def _empty_components() -> list["SceneComponent"]:
    return []


def _empty_residuals() -> list[dict[str, Any]]:
    return []


PolicyName = Literal["clean", "facsimile", "abstract"]
ComponentKind = Literal["line", "circle", "rect", "ellipse", "polyline", "bezier", "hatch", "fallback_svg"]


class SceneComponent(ApiModel):
    """One reconstructed vector entity inside a `SceneGraph`."""

    id: str
    z_order: int
    kind: ComponentKind
    bbox: tuple[int, int, int, int]  # x, y, w, h in global source pixels
    params: dict[str, Any]
    fill: str | None = None
    stroke: str | None = "#111111"
    stroke_width: float = 2.0
    provenance: str = "arm_b"
    uncertainty: Literal["observed", "inferred"] = "observed"


class SceneGraph(ApiModel):
    """Versioned internal vector scene representation."""

    version: int = 1
    width: int
    height: int
    policy: PolicyName = "clean"
    components: list[SceneComponent] = Field(default_factory=_empty_components)
    ignored_residuals: list[dict[str, Any]] = Field(default_factory=_empty_residuals)


def component_param_count(comp: SceneComponent) -> int:
    """Count independent geometric scalar parameters for complexity comparison (§14)."""
    if comp.kind == "line":
        return 5  # x1, y1, x2, y2, width
    if comp.kind == "circle":
        return 3 if comp.params.get("filled") else 4  # cx, cy, r [, stroke_width]
    if comp.kind == "rect":
        return 4 if comp.params.get("filled") else 5  # x, y, w, h [, stroke_width]
    if comp.kind == "ellipse":
        return 4 if comp.params.get("filled") else 5
    if comp.kind == "polyline":
        pts: list[Any] = comp.params.get("points", [])
        return max(4, len(pts) * 2)
    if comp.kind == "bezier":
        return 9  # x0, y0, x1, y1, x2, y2, x3, y3, stroke_width
    if comp.kind == "hatch":
        lines_list: list[Any] = comp.params.get("lines", [])
        border_segs = int(comp.params.get("border_segment_count", 0))
        # Each stored hatch line carries 4 independent endpoint coordinates (x1, y1, x2, y2) plus shared stroke_width.
        return 1 + len(lines_list) * 4 + border_segs * 4
    # fallback_svg: approximate parameter count from stored segment count
    return max(8, int(comp.params.get("segment_count", 16)) * 4)


def scene_param_count(scene: SceneGraph) -> int:
    """Total independent geometric scalars across all components in `scene`."""
    return sum(component_param_count(c) for c in scene.components)


def _render_component(comp: SceneComponent) -> str:
    p = comp.params
    cid = escape(comp.id)
    fill = escape(comp.fill) if comp.fill else "none"
    stroke = escape(comp.stroke) if comp.stroke else "none"
    sw = f"{comp.stroke_width:.2f}"
    if comp.kind == "line":
        return (
            f'  <line id="{cid}" x1="{float(p["x1"]):.2f}" y1="{float(p["y1"]):.2f}" '
            f'x2="{float(p["x2"]):.2f}" y2="{float(p["y2"]):.2f}" '
            f'stroke="{stroke}" stroke-width="{sw}" stroke-linecap="round"/>'
        )
    if comp.kind == "circle":
        if p.get("filled"):
            return (
                f'  <circle id="{cid}" cx="{float(p["cx"]):.2f}" cy="{float(p["cy"]):.2f}" '
                f'r="{float(p["r"]):.2f}" fill="{fill}" stroke="none"/>'
            )
        return (
            f'  <circle id="{cid}" cx="{float(p["cx"]):.2f}" cy="{float(p["cy"]):.2f}" '
            f'r="{float(p["r"]):.2f}" fill="none" stroke="{stroke}" stroke-width="{sw}"/>'
        )
    if comp.kind == "rect":
        if p.get("filled"):
            return (
                f'  <rect id="{cid}" x="{float(p["x"]):.2f}" y="{float(p["y"]):.2f}" '
                f'width="{float(p["w"]):.2f}" height="{float(p["h"]):.2f}" fill="{fill}" stroke="none"/>'
            )
        return (
            f'  <rect id="{cid}" x="{float(p["x"]):.2f}" y="{float(p["y"]):.2f}" '
            f'width="{float(p["w"]):.2f}" height="{float(p["h"]):.2f}" '
            f'fill="none" stroke="{stroke}" stroke-width="{sw}"/>'
        )
    if comp.kind == "ellipse":
        return (
            f'  <ellipse id="{cid}" cx="{float(p["cx"]):.2f}" cy="{float(p["cy"]):.2f}" '
            f'rx="{float(p["rx"]):.2f}" ry="{float(p["ry"]):.2f}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
        )
    if comp.kind == "polyline":
        pts_str = " ".join(f"{float(pt[0]):.2f},{float(pt[1]):.2f}" for pt in p.get("points", []))
        return (
            f'  <polyline id="{cid}" points="{pts_str}" fill="none" '
            f'stroke="{stroke}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round"/>'
        )
    if comp.kind == "bezier":
        return (
            f'  <path id="{cid}" d="M {float(p["x0"]):.2f} {float(p["y0"]):.2f} '
            f"C {float(p['x1']):.2f} {float(p['y1']):.2f} "
            f"{float(p['x2']):.2f} {float(p['y2']):.2f} "
            f'{float(p["x3"]):.2f} {float(p["y3"]):.2f}" '
            f'fill="none" stroke="{stroke}" stroke-width="{sw}" stroke-linecap="round"/>'
        )
    if comp.kind == "hatch":
        inner_h: list[str] = []
        for seg in p.get("lines", []):
            x1, y1, x2, y2 = float(seg[0]), float(seg[1]), float(seg[2]), float(seg[3])
            inner_h.append(
                f'    <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
                f'stroke="{stroke}" stroke-width="{sw}" stroke-linecap="round"/>'
            )
        border_paths = p.get("border_paths", [])
        if border_paths:
            box_x = float(p.get("offset_x", 0.0))
            box_y = float(p.get("offset_y", 0.0))
            inner_h.append(f'    <g transform="translate({box_x:.2f},{box_y:.2f})">')
            for item in border_paths:
                d = escape(str(item["d"]))
                pfill = escape(str(item.get("fill") or "#111111"))
                tx = item.get("transform")
                t_attr = f' transform="{escape(str(tx))}"' if tx else ""
                inner_h.append(f'      <path d="{d}" fill="{pfill}"{t_attr}/>')
            inner_h.append("    </g>")
        body_h = "\n".join(inner_h)
        return f'  <g id="{cid}">\n{body_h}\n  </g>'
    # fallback_svg: list of (d, fill, transform) path tuples translated into global coordinates
    ox = float(p.get("offset_x", 0.0))
    oy = float(p.get("offset_y", 0.0))
    paths = p.get("paths", [])
    inner: list[str] = []
    for item in paths:
        d = escape(str(item["d"]))
        pfill = escape(str(item.get("fill") or "#111111"))
        tx = item.get("transform")
        t_attr = f' transform="{escape(str(tx))}"' if tx else ""
        inner.append(f'    <path d="{d}" fill="{pfill}"{t_attr}/>')
    body = "\n".join(inner)
    return f'  <g id="{cid}" transform="translate({ox:.2f},{oy:.2f})">\n{body}\n  </g>'


def compile_scene_to_svg(scene: SceneGraph, *, background: str = "#ffffff") -> str:
    """Deterministically compile `scene` into a clean, grouped, pure-vector SVG document."""
    ordered = sorted(scene.components, key=lambda c: (c.z_order, c.id))
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{scene.width}" height="{scene.height}" '
        f'viewBox="0 0 {scene.width} {scene.height}">',
        f'  <rect width="{scene.width}" height="{scene.height}" fill="{escape(background)}"/>',
    ]
    for comp in ordered:
        lines.append(_render_component(comp))
    lines.append("</svg>")
    return "\n".join(lines)
