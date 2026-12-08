# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (numpy's overloads are partly unknown to pyright; the arrays here are checked by tests, not by the type checker)
"""Colour of a picture as a few flat blobs: the palette a redraw has to match and where each colour sits.

Why blobs: a redraw is judged on whether it reads as the same picture, and the first thing a model needs is the
handful of flat colours and their rough shapes, not 400k pixels. Pillow's median-cut quantiser gives a deterministic
palette; regions are found on a downscaled copy, so a connected-component pass in plain Python stays fast and the
tool answer stays short whatever the picture's size."""

import io
from collections import Counter
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from strata_python.contracts import ApiModel

# Regions are found at this size at most, then scaled back to the picture's pixels.
ANALYSIS_SIDE = 192
# Regions below this share of the picture are folded into the answer's "small" count, not listed.
MIN_REGION_SHARE = 0.0015
MAX_REGIONS = 40


class ColourRegion(ApiModel):
    """One connected blob of one palette colour."""

    id: str
    colour: str
    share: float
    bbox: tuple[int, int, int, int]
    centroid: tuple[int, int]


class ColourSample(ApiModel):
    """The dominant colours of a crop."""

    mean: str
    dominant: list[tuple[str, float]]


@dataclass(frozen=True)
class Quantised:
    labels: NDArray[np.intp]
    palette: list[tuple[int, int, int]]
    scale: float


def hex_of(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def _open_rgb(png: bytes) -> Image.Image:
    with Image.open(io.BytesIO(png)) as im:
        return im.convert("RGB")


def crop_box(width: int, height: int, region: tuple[int, int, int, int] | None) -> tuple[int, int, int, int]:
    """A region [x, y, w, h] clipped to the picture, as the (left, top, right, bottom) PIL wants."""
    if region is None:
        return 0, 0, width, height
    x, y, w, h = region
    left, top = max(0, min(x, width - 1)), max(0, min(y, height - 1))
    right, bottom = max(left + 1, min(x + w, width)), max(top + 1, min(y + h, height))
    return left, top, right, bottom


def quantise(png: bytes, colours: int = 8) -> Quantised:
    im = _open_rgb(png)
    scale = min(1.0, ANALYSIS_SIDE / max(im.size))
    small = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.Resampling.BOX)
    q = small.quantize(colors=max(2, min(colours, 32)), method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    raw = q.getpalette() or []
    used = int(np.asarray(q).max()) + 1
    palette = [(raw[i * 3], raw[i * 3 + 1], raw[i * 3 + 2]) for i in range(used)]
    return Quantised(labels=np.asarray(q, dtype=np.intp), palette=palette, scale=scale)


def connected_components(mask: NDArray[np.bool_]) -> tuple[NDArray[np.intp], int]:
    """4-connected components of a boolean mask by union-find on rows; plain Python is fine at analysis size."""
    h, w = mask.shape
    parent: list[int] = []

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    labels = np.zeros((h, w), dtype=np.intp)
    next_label = 1
    parent.append(0)
    for y in range(h):
        row = mask[y]
        for x in range(w):
            if not row[x]:
                continue
            left = int(labels[y, x - 1]) if x > 0 and row[x - 1] else 0
            up = int(labels[y - 1, x]) if y > 0 and mask[y - 1, x] else 0
            if left == 0 and up == 0:
                parent.append(next_label)
                labels[y, x] = next_label
                next_label += 1
            elif left and up:
                ra, rb = find(left), find(up)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
                labels[y, x] = min(ra, rb)
            else:
                labels[y, x] = left or up
    roots = np.array([find(i) for i in range(next_label)], dtype=np.intp)
    flat = roots[labels]
    # Renumber 1..n in one pass (0 stays the background), not one scan of the picture per component.
    uniq, inverse = np.unique(np.concatenate([[0], flat.ravel()]), return_inverse=True)
    return inverse[1:].reshape(flat.shape).astype(np.intp), len(uniq) - 1


def colour_regions(
    png: bytes, *, colours: int = 8, region: tuple[int, int, int, int] | None = None
) -> tuple[list[ColourRegion], int]:
    """The blobs of a picture (or of one crop), biggest first, and how many smaller ones were left out."""
    if region is not None:
        with Image.open(io.BytesIO(png)) as im:
            box = crop_box(im.width, im.height, region)
            cropped = im.convert("RGB").crop(box)
        buf = io.BytesIO()
        cropped.save(buf, format="PNG")
        png_in, ox, oy = buf.getvalue(), box[0], box[1]
    else:
        png_in, ox, oy = png, 0, 0
    q = quantise(png_in, colours)
    h, w = q.labels.shape
    total = h * w
    found: list[tuple[int, ColourRegion]] = []
    small = 0
    for idx, rgb in enumerate(q.palette):
        comp, n = connected_components(q.labels == idx)
        for c in range(1, n + 1):
            ys, xs = np.nonzero(comp == c)
            area = int(ys.size)
            if area / total < MIN_REGION_SHARE:
                small += 1
                continue
            x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
            found.append(
                (
                    area,
                    ColourRegion(
                        id="",
                        colour=hex_of(rgb),
                        share=round(area / total, 4),
                        bbox=(
                            ox + round(x0 / q.scale),
                            oy + round(y0 / q.scale),
                            round((x1 - x0) / q.scale),
                            round((y1 - y0) / q.scale),
                        ),
                        centroid=(ox + round(float(xs.mean()) / q.scale), oy + round(float(ys.mean()) / q.scale)),
                    ),
                )
            )
    found.sort(key=lambda t: -t[0])
    listed = [r.model_copy(update={"id": f"b{i + 1}"}) for i, (_, r) in enumerate(found[:MAX_REGIONS])]
    return listed, small + max(0, len(found) - MAX_REGIONS)


def sample_colour(png: bytes, region: tuple[int, int, int, int] | None = None, *, colours: int = 4) -> ColourSample:
    """The mean and the dominant flat colours of a crop."""
    im = _open_rgb(png)
    box = crop_box(im.width, im.height, region)
    crop = im.crop(box)
    arr = np.asarray(crop, dtype=np.float64).reshape(-1, 3)
    mean = tuple(round(v) for v in arr.mean(axis=0))
    q = crop.quantize(colors=max(2, min(colours, 8)), method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    raw = q.getpalette() or []
    counts = Counter(np.asarray(q).ravel().tolist())
    total = sum(counts.values())
    dominant = [
        (hex_of((raw[i * 3], raw[i * 3 + 1], raw[i * 3 + 2])), round(n / total, 3))
        for i, n in counts.most_common(colours)
    ]
    return ColourSample(mean=hex_of((mean[0], mean[1], mean[2])), dominant=dominant)


Gains = tuple[float, float, float]


def white_gains(png: bytes, region: tuple[int, int, int, int], target: str = "#eeece8") -> Gains:
    """The per-channel multipliers that turn a spot that should be white (paper) into `target`: what tape and bad light
    took away. Median, so lettering inside the spot does not count; capped, so a dark spot cannot blow the picture out."""
    im = _open_rgb(png)
    median = np.median(
        np.asarray(im.crop(crop_box(im.width, im.height, region)), dtype=np.float64).reshape(-1, 3), axis=0
    )
    want = [int(target[i : i + 2], 16) for i in (1, 3, 5)]
    return (
        min(3.0, want[0] / max(1.0, float(median[0]))),
        min(3.0, want[1] / max(1.0, float(median[1]))),
        min(3.0, want[2] / max(1.0, float(median[2]))),
    )


def apply_gains(colour: str, gains: Gains) -> str:
    r, g, b = (min(255, round(int(colour[i : i + 2], 16) * k)) for i, k in zip((1, 3, 5), gains, strict=True))
    return hex_of((r, g, b))
