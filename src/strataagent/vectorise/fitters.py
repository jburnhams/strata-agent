"""Connected-component region proposals and competing geometric fitters (§11-12 of research spec)."""

import io
import math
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
    elif comp.kind == "bezier":
        for i in range(4):
            p[f"x{i}"] = float(p[f"x{i}"]) + dx
            p[f"y{i}"] = float(p[f"y{i}"]) + dy
    elif comp.kind == "hatch":
        p["lines"] = [
            [float(s[0]) + dx, float(s[1]) + dy, float(s[2]) + dx, float(s[3]) + dy] for s in p.get("lines", [])
        ]
        p["offset_x"] = float(p.get("offset_x", 0.0)) + dx
        p["offset_y"] = float(p.get("offset_y", 0.0)) + dy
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


def _extract_svg_paths(svg: str) -> list[dict[str, Any]]:
    """Extract `<path>` elements from a validated SVG while preserving inherited `<g>` transforms and fills."""
    root = ET.fromstring(svg)  # noqa: S314 - already validated by svg_guard
    paths: list[dict[str, Any]] = []

    def _walk(el: ET.Element, inherited_tx: str | None, inherited_fill: str | None) -> None:
        tag = el.tag.rsplit("}", 1)[-1].lower()
        own_tx = (el.attrib.get("transform") or "").strip() or None
        tx = f"{inherited_tx} {own_tx}" if inherited_tx and own_tx else (own_tx or inherited_tx)
        own_fill = (el.attrib.get("fill") or "").strip() or None
        fill = own_fill or inherited_fill
        if tag == "path":
            d = el.attrib.get("d", "").strip()
            if d:
                paths.append({"d": d, "fill": fill or "#111111", "transform": tx})
        for child in el:
            _walk(child, tx, fill)

    _walk(root, None, None)
    return paths


def _padded_region_png(region: RegionMask, *, pad: int) -> bytes:
    _rx, _ry, rw, rh = region.bbox
    cw, ch = rw + 2 * pad, rh + 2 * pad
    arr = np.full((ch, cw, 3), 255, dtype=np.uint8)
    arr[pad : pad + rh, pad : pad + rw][region.local_mask] = (17, 17, 17)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def _fallback_candidate_from_svg(
    region: RegionMask,
    comp_id: str,
    z_order: int,
    svg: str,
    *,
    provenance: str,
    pad: int,
) -> RegionCandidate | None:
    comp_stats = validate_and_measure_svg(svg)
    paths = _extract_svg_paths(svg)
    if not paths:
        return None
    rx, ry, _rw, _rh = region.bbox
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
        provenance=provenance,
    )
    iou = _score_component_local(comp, region, pad=pad)
    return RegionCandidate(component=comp, local_iou=iou, param_count=component_param_count(comp))


def _fit_fallback_contour(region: RegionMask, comp_id: str, z_order: int, *, pad: int = 4) -> RegionCandidate:
    """Local contour fallback using `vtracer` on the isolated region mask."""
    png_bytes = _padded_region_png(region, pad=pad)
    svg = vtracer.convert_raw_image_to_svg(
        png_bytes, img_format="png", colormode="binary", mode="spline", filter_speckle=1
    )
    cand = _fallback_candidate_from_svg(region, comp_id, z_order, svg, provenance="fallback:vtracer", pad=pad)
    if cand is not None:
        return cand
    rx, ry, _rw, _rh = region.bbox
    empty = SceneComponent(
        id=comp_id,
        z_order=z_order,
        kind="fallback_svg",
        bbox=region.bbox,
        params={"offset_x": float(rx - pad), "offset_y": float(ry - pad), "paths": [], "segment_count": 0},
        fill="#111111",
        stroke=None,
        stroke_width=0.0,
        provenance="fallback:vtracer",
    )
    return RegionCandidate(component=empty, local_iou=0.0, param_count=component_param_count(empty))


def _fit_potrace_contour(region: RegionMask, comp_id: str, z_order: int, *, pad: int = 4) -> RegionCandidate | None:
    """Local contour fallback using `potrace` when available on PATH (sharper & more compact than vtracer)."""
    from strataagent.vectorise.backends import PotraceAdapter

    adapter = PotraceAdapter()
    if not adapter.available():
        return None
    png_bytes = _padded_region_png(region, pad=pad)
    try:
        svg = adapter.trace(png_bytes, {"turdsize": 1, "alphamax": 1.0, "opttolerance": 0.15})
    except Exception:
        return None
    return _fallback_candidate_from_svg(region, comp_id, z_order, svg, provenance="fallback:potrace", pad=pad)


def _longest_skeleton_path(skel: NDArray[np.bool_]) -> list[tuple[int, int]]:
    """Return the longest simple geodesic path `(x, y)` through an 8-connected skeleton via two-pass BFS."""
    ys, xs = np.nonzero(skel)
    if len(xs) < 8:
        return []
    nodes: set[tuple[int, int]] = {(int(x), int(y)) for x, y in zip(xs.tolist(), ys.tolist(), strict=True)}

    def _bfs(start: tuple[int, int]) -> tuple[tuple[int, int], dict[tuple[int, int], tuple[int, int] | None]]:
        q: deque[tuple[int, int]] = deque([start])
        parent: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
        far = start
        while q:
            cur = q.popleft()
            far = cur
            cx, cy = cur
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nb = (cx + dx, cy + dy)
                    if nb in nodes and nb not in parent:
                        parent[nb] = cur
                        q.append(nb)
        return far, parent

    seed = next(iter(nodes))
    end_a, _ = _bfs(seed)
    end_b, parent_map = _bfs(end_a)
    path: list[tuple[int, int]] = []
    cur: tuple[int, int] | None = end_b
    while cur is not None:
        path.append(cur)
        cur = parent_map[cur]
    path.reverse()
    return path


def _fit_bezier(region: RegionMask, comp_id: str, z_order: int) -> RegionCandidate | None:
    """Single-stroke cubic Bézier fitter from skeleton centerline (closes Problem #2 on curved strokes)."""
    if region.pixel_count < 16:
        return None
    skel = skeletonize(region.local_mask)
    skel_count = int(skel.sum())
    if skel_count < 10:
        return None
    path = _longest_skeleton_path(skel)
    # Require the centerline path to explain most of the skeleton so multi-branch junctions aren't misfit as one stroke.
    if len(path) < 10 or len(path) < int(0.6 * skel_count):
        return None

    rx, ry, _, _ = region.bbox
    pts = np.array([(rx + x + 0.5, ry + y + 0.5) for x, y in path], dtype=np.float64)
    cum_list: list[float] = [0.0]
    for idx in range(1, len(path)):
        x0_p, y0_p = path[idx - 1]
        x1_p, y1_p = path[idx]
        cum_list.append(cum_list[-1] + math.hypot(x1_p - x0_p, y1_p - y0_p))
    arc_len = cum_list[-1]
    if arc_len < 6.0:
        return None
    t = np.array(cum_list, dtype=np.float64) / arc_len

    p0 = pts[0]
    p3 = pts[-1]
    u = 1.0 - t
    b0 = u * u * u
    b1 = 3.0 * u * u * t
    b2 = 3.0 * u * t * t
    b3 = t * t * t

    a11 = float(np.sum(b1 * b1))
    a12 = float(np.sum(b1 * b2))
    a22 = float(np.sum(b2 * b2))
    det = a11 * a22 - a12 * a12
    if abs(det) < 1e-9:
        return None

    rhs = pts - np.outer(b0, p0) - np.outer(b3, p3)
    c1 = np.sum(b1[:, None] * rhs, axis=0)
    c2 = np.sum(b2[:, None] * rhs, axis=0)
    p1 = (a22 * c1 - a12 * c2) / det
    p2 = (-a12 * c1 + a11 * c2) / det

    base_w = max(1.0, min(20.0, estimate_mean_width(region.local_mask)))
    params = {
        "x0": float(p0[0]),
        "y0": float(p0[1]),
        "x1": float(p1[0]),
        "y1": float(p1[1]),
        "x2": float(p2[0]),
        "y2": float(p2[1]),
        "x3": float(p3[0]),
        "y3": float(p3[1]),
    }
    best_cand: RegionCandidate | None = None
    for sw in (base_w, base_w + 0.6, max(1.0, base_w - 0.5)):
        comp = SceneComponent(
            id=comp_id,
            z_order=z_order,
            kind="bezier",
            bbox=region.bbox,
            params=params,
            fill=None,
            stroke="#111111",
            stroke_width=round(sw, 2),
            provenance="fitter:bezier",
        )
        iou = _score_component_local(comp, region)
        cand = RegionCandidate(component=comp, local_iou=iou, param_count=component_param_count(comp))
        if best_cand is None or cand.local_iou > best_cand.local_iou:
            best_cand = cand
    return best_cand


def propose_candidates(region: RegionMask, *, z_order: int = 0) -> list[RegionCandidate]:
    """Generate competing geometric (line, circle, rect, bezier, hatch) and fallback contour (Potrace, VTracer) candidates."""
    comp_id = f"c_{region.region_id}"
    out: list[RegionCandidate] = []
    for fitter in (_fit_line, _fit_circle, _fit_rect, _fit_bezier, _fit_hatch):
        cand = fitter(region, comp_id, z_order)
        if cand is not None:
            out.append(cand)
    potrace_cand = _fit_potrace_contour(region, comp_id, z_order)
    if potrace_cand is not None:
        out.append(potrace_cand)
    out.append(_fit_fallback_contour(region, comp_id, z_order))
    out.sort(key=lambda c: (-c.local_iou, c.param_count))
    return out


def _pad_u8(mask: NDArray[np.bool_]) -> NDArray[np.uint8]:
    h, w = mask.shape
    padded = np.zeros((h + 2, w + 2), dtype=np.uint8)
    padded[1:-1, 1:-1] = mask.astype(np.uint8)
    return padded


def skeletonize(mask: NDArray[np.bool_], *, max_iters: int = 64) -> NDArray[np.bool_]:
    """Pure-NumPy Zhang-Suen binary thinning returning a 1-pixel-wide skeleton of `mask`."""
    img = _pad_u8(mask)
    for _ in range(max_iters):
        changed = False
        for step in (0, 1):
            p2 = img[0:-2, 1:-1]
            p3 = img[0:-2, 2:]
            p4 = img[1:-1, 2:]
            p5 = img[2:, 2:]
            p6 = img[2:, 1:-1]
            p7 = img[2:, 0:-2]
            p8 = img[1:-1, 0:-2]
            p9 = img[0:-2, 0:-2]

            neighbors = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            transitions = (
                ((p2 == 0) & (p3 == 1)).astype(np.uint8)
                + ((p3 == 0) & (p4 == 1)).astype(np.uint8)
                + ((p4 == 0) & (p5 == 1)).astype(np.uint8)
                + ((p5 == 0) & (p6 == 1)).astype(np.uint8)
                + ((p6 == 0) & (p7 == 1)).astype(np.uint8)
                + ((p7 == 0) & (p8 == 1)).astype(np.uint8)
                + ((p8 == 0) & (p9 == 1)).astype(np.uint8)
                + ((p9 == 0) & (p2 == 1)).astype(np.uint8)
            )
            cond_m = (
                (p2 * p4 * p6 == 0) & (p4 * p6 * p8 == 0) if step == 0 else (p2 * p4 * p8 == 0) & (p2 * p6 * p8 == 0)
            )
            remove = (img[1:-1, 1:-1] == 1) & (neighbors >= 2) & (neighbors <= 6) & (transitions == 1) & cond_m
            if bool(remove.any()):
                img[1:-1, 1:-1][remove] = 0
                changed = True
        if not changed:
            break
    return img[1:-1, 1:-1].astype(np.bool_)


def _dilate_square(mask: NDArray[np.bool_], radius: int) -> NDArray[np.bool_]:
    h, w = mask.shape
    out = mask.copy()
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dy == 0 and dx == 0:
                continue
            y0_s = max(0, -dy)
            y1_s = min(h, h - dy)
            x0_s = max(0, -dx)
            x1_s = min(w, w - dx)
            out[y0_s + dy : y1_s + dy, x0_s + dx : x1_s + dx] |= mask[y0_s:y1_s, x0_s:x1_s]
    return out


def _branch_direction(xs: NDArray[np.float64], ys: NDArray[np.float64]) -> tuple[float, float]:
    """Principal unit direction vector `(dx, dy)` of a 2D point cloud via closed-form 2x2 covariance eigensystem."""
    if len(xs) < 2:
        return (1.0, 0.0)
    dx = xs - float(xs.mean())
    dy = ys - float(ys.mean())
    cxx = float((dx * dx).mean())
    cyy = float((dy * dy).mean())
    cxy = float((dx * dy).mean())
    angle = 0.5 * math.atan2(2.0 * cxy, cxx - cyy)
    return (math.cos(angle), math.sin(angle))


def split_region_strokes(region: RegionMask, *, min_branch_pixels: int = 6) -> list[RegionMask]:
    """Split a connected-component region at skeleton junctions into separate stroke sub-regions.

    Opposite collinear branches meeting at a junction (e.g. the two crossing bars of a `+` or `X`) are merged
    into a single continuous stroke so geometric fitters can recover clean crossing lines instead of half-arms."""
    h, w = region.local_mask.shape
    if h < 8 or w < 8 or region.pixel_count < 24:
        return [region]

    skel = skeletonize(region.local_mask)
    padded = _pad_u8(skel)
    nbrs = (
        padded[0:-2, 0:-2]
        + padded[0:-2, 1:-1]
        + padded[0:-2, 2:]
        + padded[1:-1, 0:-2]
        + padded[1:-1, 2:]
        + padded[2:, 0:-2]
        + padded[2:, 1:-1]
        + padded[2:, 2:]
    )
    junctions = skel & (nbrs >= 3)
    if not bool(junctions.any()):
        return [region]

    mean_w = estimate_mean_width(region.local_mask)
    cut_radius = max(2, min(8, round(mean_w * 0.65)))
    cut_mask = _dilate_square(junctions, cut_radius)
    branches_mask = skel & ~cut_mask
    raw_branches = extract_regions(branches_mask, min_pixels=3)
    if len(raw_branches) < 2:
        return [region]

    # Collect skeleton coordinates in local region coordinates for each branch.
    branch_points: list[tuple[NDArray[np.intp], NDArray[np.intp]]] = []
    dirs: list[tuple[float, float]] = []
    centroids: list[tuple[float, float]] = []
    for b in raw_branches:
        bx, by, _bw, _bh = b.bbox
        ys_local, xs_local = np.nonzero(b.local_mask)
        xs = xs_local + bx
        ys = ys_local + by
        branch_points.append((xs, ys))
        xs_f = xs.astype(np.float64)
        ys_f = ys.astype(np.float64)
        dirs.append(_branch_direction(xs_f, ys_f))
        centroids.append((float(xs_f.mean()), float(ys_f.mean())))

    # Merge pairs of opposite collinear branches that straddle any junction pixel so multi-junction crossing bars stay whole.
    j_ys, j_xs = np.nonzero(junctions)
    j_xs_f = j_xs.astype(np.float64)
    j_ys_f = j_ys.astype(np.float64)
    perp_tol = max(3.5, mean_w * 1.2)
    parent = list(range(len(raw_branches)))

    def _find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(raw_branches)):
        dix, diy = dirs[i]
        cix, ciy = centroids[i]
        for j in range(i + 1, len(raw_branches)):
            djx, djy = dirs[j]
            if abs(dix * djx + diy * djy) < 0.90:
                continue
            cjx, cjy = centroids[j]
            del_x, del_y = cjx - cix, cjy - ciy
            dist = math.hypot(del_x, del_y)
            if dist < 2.0:
                continue
            ux, uy = del_x / dist, del_y / dist
            if abs(ux * dix + uy * diy) < 0.88 or abs(ux * djx + uy * djy) < 0.88:
                continue
            vx = j_xs_f - cix
            vy = j_ys_f - ciy
            proj = vx * ux + vy * uy
            between = (proj >= -float(cut_radius)) & (proj <= dist + float(cut_radius))
            if not bool(between.any()):
                continue
            perp = np.hypot(vx[between] - proj[between] * ux, vy[between] - proj[between] * uy)
            if float(perp.min()) <= perp_tol:
                ri, rj = _find(i), _find(j)
                if ri != rj:
                    parent[rj] = ri

    groups: dict[int, list[tuple[NDArray[np.intp], NDArray[np.intp]]]] = {}
    for idx, pts in enumerate(branch_points):
        groups.setdefault(_find(idx), []).append(pts)
    if len(groups) < 2:
        return [region]

    # Assign every foreground pixel of `region.local_mask` to its nearest stroke group via multi-source BFS (O(H*W)).
    labels = np.full((h, w), -1, dtype=np.int32)
    q: deque[tuple[int, int, int]] = deque()
    for g_idx, pts_list in enumerate(groups.values()):
        for xs, ys in pts_list:
            for xi_np, yi_np in zip(xs.tolist(), ys.tolist(), strict=True):
                xi, yi = int(xi_np), int(yi_np)
                if labels[yi, xi] == -1:
                    labels[yi, xi] = g_idx
                    q.append((yi, xi, g_idx))

    while q:
        cy, cx, lbl = q.popleft()
        for dy in (-1, 0, 1):
            ny = cy + dy
            if ny < 0 or ny >= h:
                continue
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                nx = cx + dx
                if 0 <= nx < w and bool(region.local_mask[ny, nx]) and labels[ny, nx] == -1:
                    labels[ny, nx] = lbl
                    q.append((ny, nx, lbl))

    rx, ry, _rw, _rh = region.bbox
    sub_regions: list[RegionMask] = []
    for g_idx in range(len(groups)):
        sub_mask = labels == g_idx
        px = int(sub_mask.sum())
        if px < min_branch_pixels:
            continue
        ys, xs = np.nonzero(sub_mask)
        x0, x1 = int(xs.min()), int(xs.max())
        y0, y1 = int(ys.min()), int(ys.max())
        sub_regions.append(
            RegionMask(
                region_id=f"{region.region_id}_s{len(sub_regions) + 1:02d}",
                bbox=(rx + x0, ry + y0, x1 - x0 + 1, y1 - y0 + 1),
                pixel_count=px,
                local_mask=sub_mask[y0 : y1 + 1, x0 : x1 + 1].copy(),
            )
        )
    return sub_regions if len(sub_regions) >= 2 else [region]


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


@dataclass(frozen=True)
class HatchFieldReport:
    """Detected regular parallel hatch-line field inside a region (e.g. engraving shading)."""

    region_id: str
    line_count: int
    angle_deg: float
    mean_spacing_px: float
    spacing_cv: float
    mean_stroke_width: float
    coverage_ratio: float


def _extract_hatch_cluster(
    region: RegionMask, *, min_lines: int = 4
) -> tuple[HatchFieldReport, list[tuple[RegionMask, tuple[float, float, float, float]]]] | None:
    """Detect a regular parallel hatch-line field and return `(report, [(sub_region, (x1, y1, x2, y2)), ...])`."""
    subs = split_region_strokes(region)
    if len(subs) < min_lines:
        return None

    linear: list[tuple[RegionMask, float, float, float, float, tuple[float, float, float, float]]] = []
    for sub in subs:
        cand = _fit_line(sub, f"c_{sub.region_id}", 0)
        if cand is None or cand.local_iou < 0.58:
            continue
        p = cand.component.params
        x1, y1, x2, y2 = float(p["x1"]), float(p["y1"]), float(p["x2"]), float(p["y2"])
        length = math.hypot(x2 - x1, y2 - y1)
        if length < 10.0:
            continue
        ang = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180.0
        cx, cy = 0.5 * (x1 + x2), 0.5 * (y1 + y2)
        linear.append((sub, ang, cx, cy, cand.component.stroke_width, (x1, y1, x2, y2)))

    if len(linear) < min_lines:
        return None

    best_cluster: list[tuple[RegionMask, float, float, float, float, tuple[float, float, float, float]]] = []
    for _sub, ref_ang, _cx, _cy, _sw, _seg in linear:
        cluster = [item for item in linear if min(abs(item[1] - ref_ang), 180.0 - abs(item[1] - ref_ang)) <= 10.0]
        if len(cluster) > len(best_cluster):
            best_cluster = cluster

    if len(best_cluster) < min_lines:
        return None

    # Axial circular mean modulo 180 deg so nearly-horizontal strokes at 179 deg and 1 deg average to 0 deg, not 90 deg.
    sin2 = sum(math.sin(2.0 * math.radians(item[1])) for item in best_cluster)
    cos2 = sum(math.cos(2.0 * math.radians(item[1])) for item in best_cluster)
    mean_ang = (0.5 * math.degrees(math.atan2(sin2, cos2))) % 180.0
    rad = math.radians(mean_ang)
    nx, ny = -math.sin(rad), math.cos(rad)
    offsets = sorted(item[2] * nx + item[3] * ny for item in best_cluster)
    gaps = [offsets[k + 1] - offsets[k] for k in range(len(offsets) - 1) if offsets[k + 1] - offsets[k] >= 2.0]
    if len(gaps) < min_lines - 1:
        return None

    mean_gap = sum(gaps) / len(gaps)
    var_gap = sum((g - mean_gap) ** 2 for g in gaps) / len(gaps)
    cv = math.sqrt(var_gap) / max(1e-6, mean_gap)
    if cv > 0.55:
        return None

    hatch_px = sum(item[0].pixel_count for item in best_cluster)
    mean_sw = sum(item[4] for item in best_cluster) / len(best_cluster)
    report = HatchFieldReport(
        region_id=region.region_id,
        line_count=len(best_cluster),
        angle_deg=round(mean_ang, 1),
        mean_spacing_px=round(mean_gap, 2),
        spacing_cv=round(cv, 3),
        mean_stroke_width=round(mean_sw, 2),
        coverage_ratio=round(hatch_px / max(1, region.pixel_count), 3),
    )
    return report, [(item[0], item[5]) for item in best_cluster]


def detect_hatch_field(region: RegionMask, *, min_lines: int = 4) -> HatchFieldReport | None:
    """Detect whether `region` contains a regular parallel hatch-line field (e.g. engraving shading)."""
    found = _extract_hatch_cluster(region, min_lines=min_lines)
    return found[0] if found is not None else None


def _fit_hatch(region: RegionMask, comp_id: str, z_order: int, *, pad: int = 4) -> RegionCandidate | None:
    """Fit a compact `hatch` primitive (parallel `<line>` elements + optional border contour) for engraving regions."""
    found = _extract_hatch_cluster(region)
    if found is None:
        return None
    report, items = found

    rx, ry, rw, rh = region.bbox
    rem_mask = region.local_mask.copy()
    lines_out: list[list[float]] = []
    # Extend each hatch line slightly (half stroke width) so endpoints meet any surrounding border cleanly.
    ext = max(1.0, report.mean_stroke_width * 0.5)
    for sub, (x1, y1, x2, y2) in items:
        sx, sy, sw_b, sh_b = sub.bbox
        lx0, ly0 = sx - rx, sy - ry
        rem_mask[ly0 : ly0 + sh_b, lx0 : lx0 + sw_b] &= ~sub.local_mask
        dx, dy = x2 - x1, y2 - y1
        ln = math.hypot(dx, dy)
        if ln > 1e-6:
            ux, uy = dx / ln, dy / ln
            lines_out.append(
                [round(x1 - ux * ext, 2), round(y1 - uy * ext, 2), round(x2 + ux * ext, 2), round(y2 + uy * ext, 2)]
            )
        else:
            lines_out.append([round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)])

    border_paths: list[dict[str, Any]] = []
    border_segment_count = 0
    if int(rem_mask.sum()) >= 8:
        rem_region = RegionMask(
            region_id=f"{region.region_id}_border",
            bbox=(rx, ry, rw, rh),
            pixel_count=int(rem_mask.sum()),
            local_mask=rem_mask,
        )
        border_cand = _fit_potrace_contour(rem_region, f"{comp_id}_b", z_order, pad=pad) or _fit_fallback_contour(
            rem_region, f"{comp_id}_b", z_order, pad=pad
        )
        border_paths = list(border_cand.component.params.get("paths", []))
        border_segment_count = int(border_cand.component.params.get("segment_count", 0))

    comp = SceneComponent(
        id=comp_id,
        z_order=z_order,
        kind="hatch",
        bbox=region.bbox,
        params={
            "lines": lines_out,
            "angle_deg": report.angle_deg,
            "spacing_px": report.mean_spacing_px,
            "line_count": len(lines_out),
            "offset_x": float(rx - pad),
            "offset_y": float(ry - pad),
            "border_paths": border_paths,
            "border_segment_count": border_segment_count,
        },
        fill=None,
        stroke="#111111",
        stroke_width=report.mean_stroke_width,
        provenance="fitter:hatch_field",
    )
    iou = _score_component_local(comp, region, pad=pad)
    return RegionCandidate(component=comp, local_iou=iou, param_count=component_param_count(comp))
