"""Vectorisation evaluation metrics and signed residual diff rendering (§19 of research spec)."""

import io
import math

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from strata_python.contracts import ApiModel

from strataagent.vectorise.svg_guard import SvgComplexity, validate_and_measure_svg


class VectorMetrics(ApiModel):
    """Per-candidate quality and complexity measurements against a source raster."""

    foreground_iou: float
    missing_ink_ratio: float
    excess_ink_ratio: float
    mae: float
    psnr: float
    ssim: float
    chamfer_px: float
    hausdorff95_px: float
    complexity: SvgComplexity


def _png_to_gray(png_bytes: bytes, size: tuple[int, int] | None = None) -> NDArray[np.float32]:
    """Decode PNG bytes into a float32 greyscale array in [0, 1] (0 = black ink, 1 = white paper)."""
    with Image.open(io.BytesIO(png_bytes)) as im:
        gray = im.convert("L")
        if size is not None and gray.size != size:
            gray = gray.resize(size, Image.Resampling.LANCZOS)
        return np.asarray(gray, dtype=np.float32) / 255.0


def _ssim_global(a: NDArray[np.float32], b: NDArray[np.float32]) -> float:
    """Block-averaged SSIM in pure NumPy (8x8 non-overlapping windows, deterministic and fast)."""
    h, w = a.shape
    bh = max(1, (h // 8) * 8)
    bw = max(1, (w // 8) * 8)
    if bh < 8 or bw < 8:
        mu_a = float(a.mean())
        mu_b = float(b.mean())
        va = float(a.var())
        vb = float(b.var())
        cov = float(((a - mu_a) * (b - mu_b)).mean())
        c1, c2 = 0.01**2, 0.03**2
        return float(((2 * mu_a * mu_b + c1) * (2 * cov + c2)) / ((mu_a**2 + mu_b**2 + c1) * (va + vb + c2)))

    ca = a[:bh, :bw].reshape(bh // 8, 8, bw // 8, 8).transpose(0, 2, 1, 3).reshape(-1, 64)
    cb = b[:bh, :bw].reshape(bh // 8, 8, bw // 8, 8).transpose(0, 2, 1, 3).reshape(-1, 64)
    mu_a = ca.mean(axis=1)
    mu_b = cb.mean(axis=1)
    va = ca.var(axis=1)
    vb = cb.var(axis=1)
    cov = ((ca - mu_a[:, None]) * (cb - mu_b[:, None])).mean(axis=1)
    c1, c2 = 0.01**2, 0.03**2
    num = (2.0 * mu_a * mu_b + c1) * (2.0 * cov + c2)
    den = (mu_a**2 + mu_b**2 + c1) * (va + vb + c2)
    return float(np.mean(num / den))


def _edge_coords(mask: NDArray[np.bool_], *, max_points: int = 1200) -> NDArray[np.float32]:
    """Extract boundary coordinates of a binary ink mask, subsampled deterministically if huge."""
    if not mask.any():
        return np.empty((0, 2), dtype=np.float32)
    edges = mask.copy()
    if mask.shape[0] > 2 and mask.shape[1] > 2:
        interior = mask[1:-1, 1:-1] & mask[:-2, 1:-1] & mask[2:, 1:-1] & mask[1:-1, :-2] & mask[1:-1, 2:]
        edges[1:-1, 1:-1] &= ~interior
    ys, xs = np.nonzero(edges)
    pts = np.empty((len(ys), 2), dtype=np.float32)
    pts[:, 0] = ys
    pts[:, 1] = xs
    if len(pts) > max_points:
        indices = [int(i * (len(pts) - 1) / (max_points - 1)) for i in range(max_points)]
        pts = pts[indices]
    return pts


def _p95(values: NDArray[np.float32]) -> float:
    s: list[float] = sorted(values.tolist())
    idx = min(len(s) - 1, int(0.95 * (len(s) - 1)))
    return float(s[idx])


def _chamfer_and_hausdorff95(mask_a: NDArray[np.bool_], mask_b: NDArray[np.bool_]) -> tuple[float, float]:
    """Symmetric Chamfer distance and 95th-percentile Hausdorff distance in pixels."""
    pa = _edge_coords(mask_a)
    pb = _edge_coords(mask_b)
    if len(pa) == 0 and len(pb) == 0:
        return 0.0, 0.0
    if len(pa) == 0 or len(pb) == 0:
        diag = math.hypot(mask_a.shape[0], mask_a.shape[1])
        return round(diag, 3), round(diag, 3)

    # Chunked pairwise Euclidean distance to keep peak memory small even at 1200 points.
    def directed(src: NDArray[np.float32], dst: NDArray[np.float32]) -> NDArray[np.float32]:
        mins = np.empty(len(src), dtype=np.float32)
        chunk = 256
        for i in range(0, len(src), chunk):
            diff = src[i : i + chunk, None, :] - dst[None, :, :]
            d2 = (diff * diff).sum(axis=2)
            mins[i : i + chunk] = np.sqrt(d2.min(axis=1))
        return mins

    dab = directed(pa, pb)
    dba = directed(pb, pa)
    chamfer = 0.5 * (float(dab.mean()) + float(dba.mean()))
    h95 = max(_p95(dab), _p95(dba))
    return round(chamfer, 3), round(h95, 3)


def compute_metrics(
    source_png: bytes,
    candidate_svg: str,
    rendered_png: bytes,
    *,
    ink_threshold: float = 0.5,
    pure_vector: bool = True,
) -> VectorMetrics:
    """Compute pixel, geometric, and structural complexity metrics for one candidate vectorisation."""
    complexity = validate_and_measure_svg(candidate_svg, pure_vector=pure_vector)
    src = _png_to_gray(source_png)
    h, w = src.shape
    ren = _png_to_gray(rendered_png, size=(w, h))

    src_ink = 1.0 - src
    ren_ink = 1.0 - ren
    src_mask = src_ink >= ink_threshold
    ren_mask = ren_ink >= ink_threshold

    inter = int(np.logical_and(src_mask, ren_mask).sum())
    union = int(np.logical_or(src_mask, ren_mask).sum())
    iou = 1.0 if union == 0 else inter / union

    src_total = max(1, int(src_mask.sum()))
    missing = int(np.logical_and(src_mask, ~ren_mask).sum()) / src_total
    excess = int(np.logical_and(~src_mask, ren_mask).sum()) / src_total

    diff = np.abs(src - ren)
    mae = float(diff.mean())
    mse = float(np.mean(diff * diff))
    psnr = 99.0 if mse < 1e-12 else float(10.0 * math.log10(1.0 / mse))
    ssim = _ssim_global(src, ren)
    chamfer, h95 = _chamfer_and_hausdorff95(src_mask, ren_mask)

    return VectorMetrics(
        foreground_iou=round(iou, 4),
        missing_ink_ratio=round(missing, 4),
        excess_ink_ratio=round(excess, 4),
        mae=round(mae, 4),
        psnr=round(psnr, 2),
        ssim=round(ssim, 4),
        chamfer_px=chamfer,
        hausdorff95_px=h95,
        complexity=complexity,
    )


def render_diff_png(source_png: bytes, rendered_png: bytes, *, ink_threshold: float = 0.5) -> bytes:
    """Render a signed residual image: red = missing ink (E > 0), blue = excess ink (E < 0), grey = matched ink."""
    src = _png_to_gray(source_png)
    h, w = src.shape
    ren = _png_to_gray(rendered_png, size=(w, h))

    src_mask = (1.0 - src) >= ink_threshold
    ren_mask = (1.0 - ren) >= ink_threshold

    rgb = np.full((h, w, 3), 255, dtype=np.uint8)
    matched = src_mask & ren_mask
    missing = src_mask & ~ren_mask
    excess = ~src_mask & ren_mask

    rgb[matched] = (140, 140, 145)
    rgb[missing] = (220, 48, 48)
    rgb[excess] = (48, 108, 220)

    out = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()
