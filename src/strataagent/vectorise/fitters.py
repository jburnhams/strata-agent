"""Connected-component region proposals and competing geometric fitters (§11-12 of research spec)."""

import io
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass
from typing import Any

import numpy as np
import vtracer  # pyright: ignore[reportMissingTypeStubs]
from numpy.typing import NDArray
from PIL import Image

from strataagent.vectorise.render import render_svg_to_png
from strataagent.vectorise.scene import SceneComponent, SceneGraph, compile_scene_to_svg, component_param_count
from strataagent.vectorise.svg_guard import validate_and_measure_svg


@dataclass(frozen=True)
class RegionMask:
    """One 8-connected foreground ink region in global source coordinates."""

    region_id: str
    bbox: tuple[int, int, int, int]  # x, y, w, h
    pixel_count: int
    local_mask: NDArray[np.bool_]  # shape (h, w) inside bbox


@dataclass(frozen=True)
class RegionCandidate:
    """One candidate geometric or contour reconstruction for a `RegionMask`."""

    component: SceneComponent
    local_iou: float
    param_count: int
    warnings: tuple[str, ...] = ()


def extract_regions(ink_mask: NDArray[np.bool_], *, min_pixels: int = 8) -> list[RegionMask]:
    """Extract 8-connected foreground ink components sorted by descending area."""
    h, w = ink_mask.shape
    visited = np.zeros((h, w), dtype=np.bool_)
    regions: list[RegionMask] = []
    ys, xs = np.nonzero(ink_mask)

    for sy_raw, sx_raw in zip(ys.tolist(), xs.tolist(), strict=True):
        sy, sx = int(sy_raw), int(sx_raw)
        if visited[sy, sx]:
            continue
        visited[sy, sx] = True
        queue: deque[tuple[int, int]] = deque([(sy, sx)])
        coords: list[tuple[int, int]] = []
        min_x = max_x = sx
        min_y = max_y = sy

        while queue:
            cy, cx = queue.popleft()
            coords.append((cy, cx))
            if cx < min_x:
                min_x = cx
            if cx > max_x:
                max_x = cx
            if cy < min_y:
                min_y = cy
            if cy > max_y:
                max_y = cy
            y0 = max(0, cy - 1)
            y1 = min(h - 1, cy + 1)
            x0 = max(0, cx - 1)
            x1 = min(w - 1, cx + 1)
            for ny in range(y0, y1 + 1):
                for nx in range(x0, x1 + 1):
                    if ink_mask[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        queue.append((ny, nx))

        if len(coords) < min_pixels:
            continue
        bw = max_x - min_x + 1
        bh = max_y - min_y + 1
        local = np.zeros((bh, bw), dtype=np.bool_)
        for cy, cx in coords:
            local[cy - min_y, cx - min_x] = True
        regions.append(
            RegionMask(
                region_id="",
                bbox=(min_x, min_y, bw, bh),
                pixel_count=len(coords),
                local_mask=local,
            )
        )

    regions.sort(key=lambda r: (-r.pixel_count, r.bbox[1], r.bbox[0]))
    return [
        RegionMask(region_id=f"r_{i + 1:03d}", bbox=r.bbox, pixel_count=r.pixel_count, local_mask=r.local_mask)
        for i, r in enumerate(regions)
    ]


def _score_component_local(comp: SceneComponent, region: RegionMask, *, pad: int = 4) -> float:
    """Render `comp` inside a padded local crop around `region.bbox` and return its foreground IoU."""
    rx, ry, rw, rh = region.bbox
    cw = rw + 2 * pad
    ch = rh + 2 * pad

    # Shift component into crop coordinates
    shifted = _translate_component(comp, -rx + pad, -ry + pad)
    mini = SceneGraph(version=1, width=cw, height=ch, components=[shifted])
    svg = compile_scene_to_svg(mini)
    ren_png = render_svg_to_png(svg, width=cw, height=ch)
    with Image.open(io.BytesIO(ren_png)) as im:
        ren_gray = np.asarray(im.convert("L"), dtype=np.float32) / 255.0
    ren_mask = (1.0 - ren_gray) >= 0.5

    target = np.zeros((ch, cw), dtype=np.bool_)
    target[pad : pad + rh, pad : pad + rw] = region.local_mask
    inter = int(np.logical_and(target, ren_mask).sum())
    union = int(np.logical_or(target, ren_mask).sum())
    return 1.0 if union == 0 else round(inter / union, 4)


def _translate_component(comp: SceneComponent, dx: float, dy: float) -> SceneComponent:
    p = dict(comp.params)
    if comp.kind == "line":
        p["x1"] = float(p["x1"]) + dx
        p["y1"] = float(p["y1"]) + dy
        p["x2"] = float(p["x2"]) + dx
        p["y2"] = float(p["y2"]) + dy
    elif comp.kind in ("circle", "ellipse"):
        p["cx"] = float(p["cx"]) + dx
        p["cy"] = float(p["cy"]) + dy
    elif comp.kind == "rect":
        p["x"] = float(p["x"]) + dx
        p["y"] = float(p["y"]) + dy
    elif comp.kind == "fallback_svg":
        p["offset_x"] = float(p.get("offset_x", 0.0)) + dx
        p["offset_y"] = float(p.get("offset_y", 0.0)) + dy
    return comp.model_copy(update={"params": p})


def _fit_line(region: RegionMask, comp_id: str, z_order: int) -> RegionCandidate | None:
    """PCA line fitter: estimates endpoints and stroke width from the region's foreground pixels."""
    rx, ry, _, _ = region.bbox
    ly, lx = np.nonzero(region.local_mask)
    if len(lx) < 8:
        return None
    pts = np.empty((len(lx), 2), dtype=np.float64)
    pts[:, 0] = lx + rx
    pts[:, 1] = ly + ry
    mean = pts.mean(axis=0)
    centered = pts - mean
    _, _, vt = np.linalg.svd(centered, full_matrices=False)
    axis = vt[0]
    perp = vt[1]
    proj = centered @ axis
    ortho = np.abs(centered @ perp)
    length = float(proj.max() - proj.min())
    if length < 4.0:
        return None
    if len(ortho) > 4:
        so: list[float] = sorted(ortho.tolist())
        half_w = float(so[int(0.9 * (len(so) - 1))])
    else:
        half_w = 1.5
    stroke_w = max(1.0, min(length * 0.5, 2.0 * half_w + 0.5))
    # Inset endpoints slightly by half stroke_width for round caps
    inset = min(length * 0.25, stroke_w * 0.45)
    p1 = mean + axis * (float(proj.min()) + inset)
    p2 = mean + axis * (float(proj.max()) - inset)
    comp = SceneComponent(
        id=comp_id,
        z_order=z_order,
        kind="line",
        bbox=region.bbox,
        params={"x1": float(p1[0]), "y1": float(p1[1]), "x2": float(p2[0]), "y2": float(p2[1])},
        fill=None,
        stroke="#111111",
        stroke_width=round(stroke_w, 2),
        provenance="fitter:line",
    )
    iou = _score_component_local(comp, region)
    return RegionCandidate(component=comp, local_iou=iou, param_count=component_param_count(comp))


def _fit_circle(region: RegionMask, comp_id: str, z_order: int) -> RegionCandidate | None:
    """Circle/disk fitter: tests both filled disk and stroked ring from bbox + radial distribution."""
    rx, ry, rw, rh = region.bbox
    if rw < 4 or rh < 4:
        return None
    aspect = max(rw, rh) / max(1, min(rw, rh))
    if aspect > 1.25:
        return None
    cx = rx + (rw - 1) / 2.0
    cy = ry + (rh - 1) / 2.0
    ly, lx = np.nonzero(region.local_mask)
    dists = np.sqrt((lx + rx - cx) ** 2 + (ly + ry - cy) ** 2)
    r_max = float(dists.max())
    r_min = float(dists.min())
    if r_max < 2.0:
        return None

    candidates: list[RegionCandidate] = []
    # Filled disk candidate
    disk = SceneComponent(
        id=comp_id,
        z_order=z_order,
        kind="circle",
        bbox=region.bbox,
        params={"cx": cx, "cy": cy, "r": r_max, "filled": True},
        fill="#111111",
        stroke=None,
        stroke_width=0.0,
        provenance="fitter:circle_filled",
    )
    candidates.append(RegionCandidate(component=disk, local_iou=_score_component_local(disk, region), param_count=3))

    # Stroked ring candidate when center is hollow
    if r_min > 1.5 and r_max - r_min >= 1.0:
        r_mid = 0.5 * (r_min + r_max)
        sw = max(1.0, r_max - r_min + 0.5)
        ring = SceneComponent(
            id=comp_id,
            z_order=z_order,
            kind="circle",
            bbox=region.bbox,
            params={"cx": cx, "cy": cy, "r": r_mid, "filled": False},
            fill=None,
            stroke="#111111",
            stroke_width=round(sw, 2),
            provenance="fitter:circle_stroke",
        )
        candidates.append(
            RegionCandidate(component=ring, local_iou=_score_component_local(ring, region), param_count=4)
        )

    candidates.sort(key=lambda c: -c.local_iou)
    return candidates[0]


def _fit_rect(region: RegionMask, comp_id: str, z_order: int) -> RegionCandidate | None:
    """Axis-aligned rectangle & stroked frame fitter."""
    rx, ry, rw, rh = region.bbox
    if rw < 4 or rh < 4:
        return None
    fill_ratio = region.pixel_count / float(rw * rh)
    candidates: list[RegionCandidate] = []

    if fill_ratio >= 0.7:
        filled = SceneComponent(
            id=comp_id,
            z_order=z_order,
            kind="rect",
            bbox=region.bbox,
            params={"x": float(rx), "y": float(ry), "w": float(rw), "h": float(rh), "filled": True},
            fill="#111111",
            stroke=None,
            stroke_width=0.0,
            provenance="fitter:rect_filled",
        )
        candidates.append(
            RegionCandidate(component=filled, local_iou=_score_component_local(filled, region), param_count=4)
        )
    else:
        # Estimate border thickness from top row run-length into interior
        mid_x = rw // 2
        top_t = 0
        while top_t < rh // 2 and region.local_mask[top_t, mid_x]:
            top_t += 1
        if top_t >= 1:
            sw = float(top_t)
            half = sw / 2.0
            frame = SceneComponent(
                id=comp_id,
                z_order=z_order,
                kind="rect",
                bbox=region.bbox,
                params={
                    "x": rx + half,
                    "y": ry + half,
                    "w": max(1.0, rw - sw),
                    "h": max(1.0, rh - sw),
                    "filled": False,
                },
                fill=None,
                stroke="#111111",
                stroke_width=round(sw, 2),
                provenance="fitter:rect_stroke",
            )
            candidates.append(
                RegionCandidate(component=frame, local_iou=_score_component_local(frame, region), param_count=5)
            )

    if not candidates:
        return None
    candidates.sort(key=lambda c: -c.local_iou)
    return candidates[0]


def _fit_fallback_contour(region: RegionMask, comp_id: str, z_order: int, *, pad: int = 4) -> RegionCandidate:
    """Local contour fallback using `vtracer` on the isolated region mask."""
    rx, ry, rw, rh = region.bbox
    cw, ch = rw + 2 * pad, rh + 2 * pad
    arr = np.full((ch, cw, 3), 255, dtype=np.uint8)
    arr[pad : pad + rh, pad : pad + rw][region.local_mask] = (17, 17, 17)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    svg = vtracer.convert_raw_image_to_svg(
        buf.getvalue(), img_format="png", colormode="binary", mode="spline", filter_speckle=1
    )
    comp_stats = validate_and_measure_svg(svg)
    root = ET.fromstring(svg)  # noqa: S314 - already validated by svg_guard
    paths: list[dict[str, Any]] = []
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1].lower() == "path":
            d = el.attrib.get("d", "").strip()
            if d:
                paths.append(
                    {
                        "d": d,
                        "fill": el.attrib.get("fill", "#111111"),
                        "transform": el.attrib.get("transform"),
                    }
                )
    comp = SceneComponent(
        id=comp_id,
        z_order=z_order,
        kind="fallback_svg",
        bbox=region.bbox,
        params={
            "offset_x": float(rx - pad),
            "offset_y": float(ry - pad),
            "paths": paths,
            "segment_count": comp_stats.segment_count,
        },
        fill="#111111",
        stroke=None,
        stroke_width=0.0,
        provenance="fallback:vtracer",
    )
    iou = _score_component_local(comp, region, pad=pad)
    return RegionCandidate(component=comp, local_iou=iou, param_count=component_param_count(comp))


def propose_candidates(region: RegionMask, *, z_order: int = 0) -> list[RegionCandidate]:
    """Generate competing geometric and fallback contour candidates for one ink region."""
    comp_id = f"c_{region.region_id}"
    out: list[RegionCandidate] = []
    for fitter in (_fit_line, _fit_circle, _fit_rect):
        cand = fitter(region, comp_id, z_order)
        if cand is not None:
            out.append(cand)
    out.append(_fit_fallback_contour(region, comp_id, z_order))
    out.sort(key=lambda c: (-c.local_iou, c.param_count))
    return out


def estimate_mean_width(mask: NDArray[np.bool_]) -> float:
    """Rough stroke width estimate from area / half-perimeter (useful for diagnostics)."""
    area = int(mask.sum())
    if area == 0:
        return 0.0
    edges = mask.copy()
    if mask.shape[0] > 2 and mask.shape[1] > 2:
        interior = mask[1:-1, 1:-1] & mask[:-2, 1:-1] & mask[2:, 1:-1] & mask[1:-1, :-2] & mask[1:-1, 2:]
        edges[1:-1, 1:-1] &= ~interior
    perim = max(1, int(edges.sum()))
    return round(min(float(area), 2.0 * area / perim), 2)
