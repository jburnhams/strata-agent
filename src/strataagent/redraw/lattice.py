# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (numpy's overloads are partly unknown to pyright; the arrays here are checked by tests, not by the type checker)
"""Finding the repeat of a pattern, such as wallpaper, so it can be drawn as one motif on a lattice.

Why autocorrelation: a repeating pattern correlates with itself when shifted by exactly one pitch, so the strongest
off-origin peaks of the autocorrelation are the two pitch vectors, whatever the motif looks like and however noisy
the picture. A zero-padded FFT keeps the shifts from wrapping round the crop, and dividing by how many pixels
overlap at each shift keeps far peaks as strong as near ones."""

import io
import math

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from strata_python.contracts import ApiModel

from strataagent.redraw.colour import crop_box

ANALYSIS_SIDE = 256
# A shift counts as a repeat when the pattern matches itself at least this well there (1 is identical).
PEAK_FLOOR = 0.3
# The origin's own lobe is wider than this many pixels, so peaks closer than it are not repeats.
MIN_PITCH_PX = 4


class LatticeFit(ApiModel):
    """The two pitch vectors of a pattern, where one motif sits near the crop's top-left, and how sure the fit is."""

    a: tuple[float, float]
    b: tuple[float, float]
    origin: tuple[float, float]
    confidence: float


def _autocorrelation(gray: NDArray[np.float64]) -> NDArray[np.float64]:
    h, w = gray.shape
    centred = gray - gray.mean()
    spec = np.fft.rfft2(centred, s=(2 * h, 2 * w))
    ac = np.fft.irfft2(spec * np.conj(spec), s=(2 * h, 2 * w))
    ac = np.fft.fftshift(ac)
    cy, cx = h, w
    ys = np.arange(2 * h) - cy
    xs = np.arange(2 * w) - cx
    overlap = np.outer(np.maximum(h - np.abs(ys), 1), np.maximum(w - np.abs(xs), 1)).astype(np.float64)
    ac = ac / overlap
    peak = float(ac[cy, cx])
    return ac / peak if peak > 0 else ac


def _peaks(ac: NDArray[np.float64], h: int, w: int) -> list[tuple[float, float, float]]:
    """(dx, dy, strength) of local maxima in one half plane, within half the crop's size."""
    cy, cx = h, w
    inner = ac[cy - h // 2 : cy + h // 2 + 1, cx - w // 2 : cx + w // 2 + 1]
    ok = np.ones_like(inner, dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                ok &= inner > np.roll(np.roll(inner, dy, axis=0), dx, axis=1)
    ys, xs = np.nonzero(ok & (inner >= PEAK_FLOOR))
    out: list[tuple[float, float, float]] = []
    for y, x in zip(ys.tolist(), xs.tolist(), strict=True):
        dy, dx = y - h // 2, x - w // 2
        if math.hypot(dx, dy) < MIN_PITCH_PX:
            continue
        if dx > 0 or (dx == 0 and dy > 0):
            out.append((dx + _sub(inner, y, x, 0, 1), dy + _sub(inner, y, x, 1, 0), float(inner[y, x])))
    return out


def _sub(a: NDArray[np.float64], y: int, x: int, axis_y: int, axis_x: int) -> float:
    """Sub-pixel offset of a peak along one axis: the vertex of the parabola through it and its two neighbours."""
    h, w = a.shape
    if not (0 < y < h - 1 and 0 < x < w - 1):
        return 0.0
    lo, mid, hi = float(a[y - axis_y, x - axis_x]), float(a[y, x]), float(a[y + axis_y, x + axis_x])
    denom = lo - 2 * mid + hi
    return 0.5 * (lo - hi) / denom if denom else 0.0


def fit_lattice(png: bytes, region: tuple[int, int, int, int] | None = None) -> LatticeFit | None:
    """The lattice a pattern repeats on, or None when no two independent repeats are found in the crop."""
    with Image.open(io.BytesIO(png)) as im:
        rgb = im.convert("RGB")
        box = crop_box(rgb.width, rgb.height, region)
        crop = rgb.crop(box).convert("L")
    scale = min(1.0, ANALYSIS_SIDE / max(crop.size))
    small = crop.resize((max(8, round(crop.width * scale)), max(8, round(crop.height * scale))), Image.Resampling.BOX)
    gray = np.asarray(small, dtype=np.float64)
    h, w = gray.shape
    peaks = _peaks(_autocorrelation(gray), h, w)
    if not peaks:
        return None
    best = max(s for _, _, s in peaks)
    strong = sorted((p for p in peaks if p[2] >= 0.6 * best), key=lambda p: math.hypot(p[0], p[1]))
    a = strong[0]
    b = next(
        (
            p
            for p in strong[1:]
            if abs(a[0] * p[1] - a[1] * p[0]) >= 0.3 * math.hypot(a[0], a[1]) * math.hypot(p[0], p[1])
        ),
        None,
    )
    if b is None:
        return None
    # Where a motif sits: the strongest deviation from the mean inside the first cell, found on the small copy.
    dev = np.abs(gray - gray.mean())
    cell_w = min(w, max(1, round(abs(a[0]) + abs(b[0]))))
    cell_h = min(h, max(1, round(abs(a[1]) + abs(b[1]))))
    window = dev[:cell_h, :cell_w]
    oy, ox = np.unravel_index(int(np.argmax(window)), window.shape)
    inv = 1.0 / scale
    return LatticeFit(
        a=(round(a[0] * inv, 1) + 0.0, round(a[1] * inv, 1) + 0.0),
        b=(round(b[0] * inv, 1) + 0.0, round(b[1] * inv, 1) + 0.0),
        origin=(round(box[0] + float(ox) * inv, 1), round(box[1] + float(oy) * inv, 1)),
        confidence=round(min(a[2], b[2]), 3),
    )
