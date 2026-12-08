# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (numpy's overloads are partly unknown to pyright; the arrays here are checked by tests, not by the type checker)
"""Finding every copy of a small repeated thing (the balloons of a wallpaper) so one call can draw them all.

Why instances and not only a lattice: `fit_lattice` gives two pitch vectors, which draws a perfectly regular pattern
and leaves the author to guess size, colour and phase turn by turn. Here each copy is found where it really is, with
its own size and colour, so the harness can place one motif on every one of them. The ground is estimated locally
(a heavily smoothed copy) because tape and photographs shade off towards the edges."""

import io

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageFilter
from strata_python.contracts import ApiModel

from strataagent.redraw.colour import connected_components, crop_box, hex_of

ANALYSIS_SIDE = 640
# A pixel belongs to a motif when it is at least this far (RGB distance) from the ground around it.
MIN_CONTRAST = 8.0
MIN_AREA_PX = 6
MAX_INSTANCES = 600
# How alike a place must be to the average copy (normalised correlation, 1 is identical) to count as one more.
MATCH_FLOOR = 0.5

Box = tuple[int, int, int, int]


class Instance(ApiModel):
    """One copy: its centre, its size, and its mean colour, in the reference's pixels."""

    x: float
    y: float
    w: float
    h: float
    colour: str
    group: int = 0


class Motifs(ApiModel):
    """Every copy found, the typical size, and the few colours the copies come in."""

    instances: list[Instance]
    median_w: float
    median_h: float
    groups: list[str]


def _ground(im: Image.Image, cell: int) -> NDArray[np.float64]:
    small = im.resize((max(1, im.width // cell), max(1, im.height // cell)), Image.Resampling.BOX)
    smooth = small.filter(ImageFilter.MedianFilter(5)).resize(im.size, Image.Resampling.BILINEAR)
    return np.asarray(smooth, dtype=np.float64)


def _matches(
    gray: NDArray[np.float64], seeds: list[tuple[float, float]], side_w: int, side_h: int
) -> list[tuple[float, float]]:
    """Places that look like the average of the copies already found: the faint ones a threshold misses. Normalised
    cross-correlation, so a copy in shade matches as well as one in light."""
    h, w = gray.shape
    hw, hh = side_w // 2 + 2, side_h // 2 + 2
    patches = [
        gray[y - hh : y + hh + 1, x - hw : x + hw + 1]
        for x, y in ((round(sx), round(sy)) for sx, sy in seeds)
        if hw <= x < w - hw and hh <= y < h - hh
    ]
    if len(patches) < 4:
        return []
    template = np.mean(patches, axis=0)
    template -= template.mean()
    norm = float(np.sqrt((template**2).sum()))
    if norm == 0:
        return []
    th, tw = template.shape
    shape = (h + th - 1, w + tw - 1)

    def correlate(a: NDArray[np.float64], b: NDArray[np.float64]) -> NDArray[np.float64]:
        out = np.fft.irfft2(np.fft.rfft2(a, s=shape) * np.fft.rfft2(b[::-1, ::-1], s=shape), s=shape)
        return out[th - 1 : h, tw - 1 : w]

    ones = np.ones_like(template)
    total, squares = correlate(gray, ones), correlate(gray**2, ones)
    spread = np.sqrt(np.maximum(squares - total**2 / template.size, 1e-6))
    score = np.where(spread > 2.0 * np.sqrt(template.size), correlate(gray, template) / (spread * norm), 0.0)
    found: list[tuple[float, float]] = []
    ys, xs = np.nonzero(score >= MATCH_FLOOR)
    for i in np.argsort(-score[ys, xs]):
        x, y = float(xs[i] + hw), float(ys[i] + hh)
        if all(abs(x - fx) > side_w * 0.8 or abs(y - fy) > side_h * 0.8 for fx, fy in found):
            found.append((x, y))
        if len(found) >= MAX_INSTANCES:
            break
    return found


def _group(colours: NDArray[np.float64], k: int) -> tuple[list[int], list[str]]:
    """A deterministic k-means over the instance colours, so a replayed run groups them the same way."""
    k = max(1, min(k, len(colours)))
    order = np.argsort(colours @ np.array([0.6, -0.2, -0.4]))
    centres = colours[order[[round(i * (len(order) - 1) / max(1, k - 1)) for i in range(k)]]].copy()
    labels = np.zeros(len(colours), dtype=np.intp)
    for _ in range(12):
        labels = np.argmin(((colours[:, None, :] - centres[None, :, :]) ** 2).sum(axis=2), axis=1)
        for c in range(k):
            if (labels == c).any():
                centres[c] = colours[labels == c].mean(axis=0)
    names = [hex_of((round(c[0]), round(c[1]), round(c[2]))) for c in centres]
    return [int(v) for v in labels], names


def find_motifs(png: bytes, region: Box | None = None, *, exclude: list[Box] | None = None, groups: int = 4) -> Motifs:
    """Every small thing standing out from the ground inside `region`, ignoring the `exclude` boxes."""
    with Image.open(io.BytesIO(png)) as src:
        rgb = src.convert("RGB")
    box = crop_box(rgb.width, rgb.height, region)
    crop = rgb.crop(box)
    scale = min(1.0, ANALYSIS_SIDE / max(crop.size))
    size = (max(1, round(crop.width * scale)), max(1, round(crop.height * scale)))
    small = crop.resize(size, Image.Resampling.BOX).filter(ImageFilter.GaussianBlur(0.8))
    arr = np.asarray(small, dtype=np.float64)
    diff = np.sqrt(((arr - _ground(small, 8)) ** 2).sum(axis=2))
    mask = diff > max(MIN_CONTRAST, float(diff.mean() + 0.4 * diff.std()))
    for ex, ey, ew, eh in exclude or []:
        x0, y0 = int((ex - box[0]) * scale), int((ey - box[1]) * scale)
        x1, y1 = int(np.ceil((ex + ew - box[0]) * scale)), int(np.ceil((ey + eh - box[1]) * scale))
        mask[max(0, y0) : max(0, y1), max(0, x0) : max(0, x1)] = False
    labels, n = connected_components(mask)
    found: list[tuple[int, float, float, float, float, NDArray[np.float64]]] = []
    for c in range(1, n + 1):
        ys, xs = np.nonzero(labels == c)
        w, h = int(xs.max() - xs.min()) + 1, int(ys.max() - ys.min()) + 1
        if ys.size < MIN_AREA_PX or max(w, h) > 3 * min(w, h) or max(w, h) > min(size) / 3:
            continue
        found.append((int(ys.size), float(xs.mean()), float(ys.mean()), w, h, arr[ys, xs].mean(axis=0)))
    if found:
        # Copies of one motif are about one size; specks and large objects are something else.
        typical = float(np.median([f[0] for f in sorted(found, key=lambda f: -f[0])[: max(8, len(found) // 2)]]))
        found = [f for f in found if 0.35 * typical <= f[0] <= 3 * typical][:MAX_INSTANCES]
    if found:
        side_w = max(3, round(float(np.median([f[3] for f in found]))))
        side_h = max(3, round(float(np.median([f[4] for f in found]))))
        gray = arr.mean(axis=2)
        for x, y in _matches(gray, [(f[1], f[2]) for f in found], side_w, side_h):
            known = any(abs(x - f[1]) <= side_w * 0.8 and abs(y - f[2]) <= side_h * 0.8 for f in found)
            ix, iy = min(size[0] - 1, round(x)), min(size[1] - 1, round(y))
            if (
                known
                or len(found) >= MAX_INSTANCES
                or any(
                    ex <= box[0] + x / scale <= ex + ew and ey <= box[1] + y / scale <= ey + eh
                    for ex, ey, ew, eh in exclude or []
                )
            ):
                continue
            core = arr[max(0, iy - side_h // 4) : iy + side_h // 4 + 1, max(0, ix - side_w // 4) : ix + side_w // 4 + 1]
            found.append((side_w * side_h, x, y, side_w, side_h, core.reshape(-1, 3).mean(axis=0)))
    if not found:
        return Motifs(instances=[], median_w=0, median_h=0, groups=[])
    inv = 1 / scale
    labels_k, names = _group(np.array([f[5] for f in found]), groups)
    instances = [
        Instance(
            x=round(box[0] + (f[1] + 0.5) * inv, 1),
            y=round(box[1] + (f[2] + 0.5) * inv, 1),
            w=round(f[3] * inv, 1),
            h=round(f[4] * inv, 1),
            colour=names[g],
            group=g,
        )
        for f, g in zip(found, labels_k, strict=True)
    ]
    return Motifs(
        instances=instances,
        median_w=round(float(np.median([i.w for i in instances])), 1),
        median_h=round(float(np.median([i.h for i in instances])), 1),
        groups=names,
    )
