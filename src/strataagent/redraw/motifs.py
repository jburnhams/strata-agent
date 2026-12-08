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
# How much a group's hue is strengthened over what was seen: tape and dim light wash pastels out to near grey.
HUE_BOOST = 3.0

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
    # The same groups with their hue strengthened: what a washed-out copy was probably printed in.
    hues: list[str]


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
    score = np.where(spread > 2.0 * np.sqrt(template.size), correlate(gray, template) / (spread * norm), 0.0)  # pyright: ignore[reportUnknownMemberType]
    found: list[tuple[float, float]] = []
    ys, xs = np.nonzero(score >= MATCH_FLOOR)
    for i in np.argsort(-score[ys, xs]):  # pyright: ignore[reportUnknownMemberType]
        x, y = float(xs[i] + hw), float(ys[i] + hh)
        if all(abs(x - fx) > side_w * 0.8 or abs(y - fy) > side_h * 0.8 for fx, fy in found):
            found.append((x, y))
        if len(found) >= MAX_INSTANCES:
            break
    return found


def _group(colours: NDArray[np.float64], ground: NDArray[np.float64], k: int) -> tuple[list[int], list[str], list[str]]:
    """A deterministic k-means over what colour each copy is, so a replayed run groups them the same way.

    Copies are compared by how they differ from the ground around them, with hue counted far above brightness: on a dim
    or cast picture pastels differ very little in hue and a lot in how much light fell on them."""
    k = max(1, min(k, len(colours)))
    away = colours - ground
    features = np.stack(  # pyright: ignore[reportUnknownMemberType]
        [away.mean(axis=1) * 0.25, (away[:, 0] - away[:, 1]) * 1.5, (away[:, 2] - (away[:, 0] + away[:, 1]) / 2)],
        axis=1,
    )
    # Start from copies far apart from each other, so a rare colour gets a group of its own.
    picked = [int(np.argmax(((features - features.mean(axis=0)) ** 2).sum(axis=1)))]  # pyright: ignore[reportUnknownMemberType]
    while len(picked) < k:
        gap = ((features[:, None, :] - features[picked][None, :, :]) ** 2).sum(axis=2).min(axis=1)
        picked.append(int(np.argmax(gap)))  # pyright: ignore[reportUnknownMemberType]
    centres = features[picked].copy()
    labels = np.zeros(len(colours), dtype=np.intp)
    for _ in range(20):
        labels = np.argmin(((features[:, None, :] - centres[None, :, :]) ** 2).sum(axis=2), axis=1)  # pyright: ignore[reportUnknownMemberType]
        for c in range(k):
            if (labels == c).any():
                centres[c] = features[labels == c].mean(axis=0)
    names: list[str] = []
    strong: list[str] = []
    # Only groups with copies in them are reported, numbered in order.
    kept = sorted({int(v) for v in labels})
    for c in kept:
        members = labels == c
        mean, behind = colours[members].mean(axis=0), ground[members].mean(axis=0)
        names.append(_hex(mean))
        # The ground (cast included, so a white point still removes it once), plus how much lighter the copies are,
        # plus their own hue made visible.
        off = mean - behind
        strong.append(_hex(behind + off.mean() + HUE_BOOST * (off - off.mean())))
    return [kept.index(int(v)) for v in labels], names, strong


def _hex(rgb: NDArray[np.float64]) -> str:
    r, g, b = (min(255, max(0, round(float(v)))) for v in rgb)
    return hex_of((r, g, b))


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
    # One pass over the labelled pixels, grouped by label: a noisy crop has thousands of specks, and a scan of the whole
    # picture for each of them is what made it slow.
    ys_all, xs_all = np.nonzero(labels)
    order = np.argsort(labels[ys_all, xs_all], kind="stable")  # pyright: ignore[reportUnknownMemberType]
    ys_all, xs_all = ys_all[order], xs_all[order]
    ends = np.cumsum(np.bincount(labels[ys_all, xs_all], minlength=n + 1))  # pyright: ignore[reportUnknownMemberType]
    for c in range(1, n + 1):
        start, end = int(ends[c - 1]), int(ends[c])
        if end - start < MIN_AREA_PX:
            continue
        ys, xs = ys_all[start:end], xs_all[start:end]
        w, h = int(xs.max() - xs.min()) + 1, int(ys.max() - ys.min()) + 1
        if max(w, h) > 3 * min(w, h) or max(w, h) > min(size) / 3:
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
        return Motifs(instances=[], median_w=0, median_h=0, groups=[], hues=[])
    inv = 1 / scale
    ground = _ground(small, 8)
    behind = np.array([ground[min(size[1] - 1, int(f[2])), min(size[0] - 1, int(f[1]))] for f in found])
    labels_k, names, strong = _group(np.array([f[5] for f in found]), behind, groups)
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
        hues=strong,
    )
