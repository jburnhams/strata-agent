"""Tracing the parts of a picture into shapes that are already in place, so the author edits instead of looking.

Why: in the first real runs the author spent most of its turns zooming in on each part and then guessing coordinates
and colours for it. Told only where each part is and what sort of thing it is, the harness can do that itself: a
`plain` sheet is its outline colour, a `flat` picture is a few posterised colour layers, `ink` (lettering) is its
dark strokes, and a `pattern` is one motif, taken from the average copy, on every copy. Potrace turns each mask into
curves; the author then fixes what reads wrong, and the judge decides."""

import io
import json
import math
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, cast

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from strataagent.redraw import motifs
from strataagent.redraw.colour import crop_box, hex_of
from strataagent.redraw.drawing import Shape

How = Literal["plain", "flat", "ink", "pattern"]
HOWS: tuple[How, ...] = ("plain", "flat", "ink", "pattern")
UPSCALE = 3
# A path's `d` is capped by the drawing; a trace over this drops smaller blobs until it fits.
MAX_PATH_CHARS = 19_000
# How far, in the picture's pixels, a thinned outline may stray from the traced one.
SIMPLIFY_PX = 0.4
# Groups of a pattern whose colours are nearer than this are one colour.
SAME_COLOUR = 9.0

Box = tuple[int, int, int, int]
Mask = NDArray[np.bool_]


@dataclass(frozen=True)
class Part:
    id: str
    box: Box
    how: How
    colours: int


def _rgb(png: bytes) -> Image.Image:
    with Image.open(io.BytesIO(png)) as im:
        return im.convert("RGB")


def _hex(rgb: NDArray[np.float64]) -> str:
    r, g, b = (min(255, max(0, round(float(v)))) for v in rgb)
    return hex_of((r, g, b))


def simplify(ring: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
    """Drop the points of a closed ring that lie within `tolerance` of the line without them (Douglas-Peucker). Potrace
    gives curves as many short steps and straight sides as few long ones, so dropping every other point cut corners off."""
    if len(ring) < 5:
        return ring

    def thin(run: list[tuple[float, float]]) -> list[tuple[float, float]]:
        (ax, ay), (bx, by) = run[0], run[-1]
        dx, dy = bx - ax, by - ay
        squared = dx * dx + dy * dy
        worst, at = 0.0, 0
        for i, (px, py) in enumerate(run[1:-1], start=1):
            # Distance to the segment itself, not its endless line: a spike past an end is not "on" it.
            along = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / squared)) if squared else 0.0
            away = math.hypot(px - ax - along * dx, py - ay - along * dy)
            if away > worst:
                worst, at = away, i
        if worst <= tolerance:
            return [run[0], run[-1]]
        return thin(run[: at + 1])[:-1] + thin(run[at:])

    # Cut the ring at the point farthest from its start, so both halves have ends to measure from.
    far = max(range(len(ring)), key=lambda i: math.hypot(ring[i][0] - ring[0][0], ring[i][1] - ring[0][1]))
    return thin(ring[: far + 1])[:-1] + thin([*ring[far:], ring[0]])[:-1]


def trace_mask(
    mask: Mask, *, origin: tuple[float, float], scale: float, speckle: int = 8, outline: bool = False
) -> str | None:
    """An SVG path round the true pixels of `mask`, mapped back by `scale` and moved to `origin`: holes included, or with
    `outline` only the outer edge of the largest blob."""
    exe = shutil.which("potrace")
    if exe is None:
        raise RuntimeError("potrace is not installed on PATH.")
    if not mask.any():
        return None
    pbm = Image.fromarray(np.where(mask, 0, 255).astype(np.uint8)).convert("1", dither=Image.Dither.NONE)  # pyright: ignore[reportUnknownMemberType]
    buf = io.BytesIO()
    pbm.save(buf, format="PPM")
    height = mask.shape[0]
    for turd in (speckle, speckle * 4, speckle * 16, speckle * 64):
        out = subprocess.run(  # noqa: S603 - a fixed program found on PATH, fed a bitmap we made
            [exe, "-b", "geojson", "-t", str(turd), "-o", "-", "-"],
            input=buf.getvalue(),
            capture_output=True,
            check=True,
            timeout=60,
        )
        d: list[str] = []
        blobs = [
            cast(list[list[list[float]]], f["geometry"]["coordinates"])
            for f in cast(list[Any], json.loads(out.stdout)["features"])
        ]
        if outline and blobs:
            blobs = [[max(blobs, key=lambda b: max(x for x, _ in b[0]) - min(x for x, _ in b[0]))[0]]]
        for blob in blobs:
            for ring in blob:
                mapped = [(origin[0] + x / scale, origin[1] + (height - y) / scale) for x, y in ring[:-1]]
                points = [f"{round(x, 1):g} {round(y, 1):g}" for x, y in simplify(mapped, SIMPLIFY_PX)]
                d.append("M " + " L ".join(points) + " Z")
        text = " ".join(d)
        if len(text) <= MAX_PATH_CHARS:
            return text or None
    return None


def _crop(png: bytes, box: Box) -> tuple[Image.Image, tuple[int, int]]:
    im = _rgb(png)
    left, top, right, bottom = crop_box(im.width, im.height, box)
    return im.crop((left, top, right, bottom)), (left, top)


def _rect(shape_id: str, box: Box, fill: str) -> Shape:
    x, y, w, h = box
    return Shape(id=shape_id, kind="rect", params={"x": x, "y": y, "w": w, "h": h}, fill=fill)


def plain(png: bytes, part: Part) -> list[Shape]:
    """A sheet or block of one colour: the median, so what lies on it does not change it."""
    crop, _ = _crop(png, part.box)
    return [_rect(part.id, part.box, _hex(np.median(np.asarray(crop, dtype=np.float64).reshape(-1, 3), axis=0)))]


def flat(png: bytes, part: Part) -> list[Shape]:
    """A picture as flat colour layers: the commonest colour fills the box, each other colour is traced on top."""
    crop, origin = _crop(png, part.box)
    big = crop.resize((crop.width * UPSCALE, crop.height * UPSCALE), Image.Resampling.BICUBIC)
    big = big.filter(ImageFilter.MedianFilter(5))
    quantised = big.quantize(
        colors=max(2, min(part.colours, 12)), method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE
    )
    labels = np.asarray(quantised)
    pixels = np.asarray(big, dtype=np.float64)
    order = sorted((int(v) for v in np.unique(labels)), key=lambda v: -int((labels == v).sum()))  # pyright: ignore[reportUnknownMemberType]
    shapes = [_rect(part.id, part.box, _hex(pixels[labels == order[0]].mean(axis=0)))]
    for n, value in enumerate(order[1:], start=1):
        mask = labels == value
        d = trace_mask(mask, origin=origin, scale=UPSCALE, speckle=UPSCALE * UPSCALE * 3)
        if d:
            shapes.append(
                Shape(id=f"{part.id}_{n}", kind="path", params={"d": d}, fill=_hex(pixels[mask].mean(axis=0)))
            )
    return shapes


def ink(png: bytes, part: Part) -> list[Shape]:
    """The dark strokes in a box (lettering, line work), traced as one filled path in their own colour."""
    crop, origin = _crop(png, part.box)
    big = crop.resize((crop.width * UPSCALE, crop.height * UPSCALE), Image.Resampling.BICUBIC)
    grey = np.asarray(big.convert("L").filter(ImageFilter.GaussianBlur(1.0)), dtype=np.float64)
    ground = np.asarray(
        crop.convert("L").filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(6)).resize(big.size),
        dtype=np.float64,
    )
    darker = ground - grey
    mask = darker > max(20.0, 0.45 * float(np.percentile(darker, 99)))  # pyright: ignore[reportUnknownMemberType]
    d = trace_mask(mask, origin=origin, scale=UPSCALE, speckle=UPSCALE * UPSCALE * 2)
    if not d:
        return []
    pixels = np.asarray(big, dtype=np.float64)
    # The darker end of the stroke's pixels: a soft stroke's middle value is half paper.
    return [Shape(id=part.id, kind="path", params={"d": d}, fill=_hex(np.percentile(pixels[mask], 20, axis=0)))]  # pyright: ignore[reportUnknownMemberType]


def _average_motif(png: bytes, found: motifs.Motifs) -> dict[str, Any]:
    """The outline of the average copy, around (0, 0): its real shape (a balloon's neck), not a guessed ellipse."""
    im = np.asarray(_rgb(png), dtype=np.float64)
    hw, hh = round(found.median_w * 0.8), round(found.median_h * 0.8)
    patches = [
        im[y - hh : y + hh + 1, x - hw : x + hw + 1]
        for x, y in ((round(i.x), round(i.y)) for i in found.instances)
        if hw <= x < im.shape[1] - hw and hh <= y < im.shape[0] - hh
    ]
    ellipse = {"kind": "ellipse", "params": {"cx": 0, "cy": 0, "rx": found.median_w / 2, "ry": found.median_h / 2}}
    if len(patches) < 4:
        return ellipse
    mean = np.mean(patches, axis=0)
    edge = np.concatenate([mean[0], mean[-1], mean[:, 0], mean[:, -1]]).mean(axis=0)  # pyright: ignore[reportUnknownMemberType]
    away = np.sqrt(((mean - edge) ** 2).sum(axis=2))
    img = Image.fromarray(np.clip(away / max(1.0, float(away.max())) * 255, 0, 255).astype(np.uint8))  # pyright: ignore[reportUnknownMemberType]
    big = np.asarray(img.resize((img.width * 6, img.height * 6), Image.Resampling.BICUBIC))
    d = trace_mask(big > 90, origin=(-hw - 0.5, -hh - 0.5), scale=6, speckle=60, outline=True)
    return {"kind": "path", "params": {"d": d}} if d else ellipse


def pattern(png: bytes, part: Part, exclude: list[Box]) -> tuple[list[Shape], motifs.Motifs]:
    """Every copy in the box (other parts left out), each drawn with the average copy's outline in its group's hue."""
    found = motifs.find_motifs(png, part.box, exclude=exclude, groups=max(1, min(part.colours, 8)))
    if not found.instances:
        return [], found
    paint: list[str] = []
    for hue in found.hues:
        rgb = [int(hue[i : i + 2], 16) for i in (1, 3, 5)]
        same = next(
            (
                p
                for p in paint
                if sum((int(p[i : i + 2], 16) - v) ** 2 for i, v in zip((1, 3, 5), rgb, strict=True)) < SAME_COLOUR**2
            ),
            None,
        )
        paint.append(same or hue)
    typical = max(1.0, found.median_w * found.median_h) ** 0.5
    points = [
        [i.x, i.y, round(min(1.25, max(0.8, (i.w * i.h) ** 0.5 / typical)), 2), paint[i.group]] for i in found.instances
    ]
    shape = Shape(
        id=part.id, kind="scatter", params={"motif": _average_motif(png, found), "points": points}, fill=paint[0]
    )
    # What is shown and reported is what was drawn, merged colours included.
    return [shape], found.model_copy(update={"hues": paint})


def ground_colour(png: bytes, box: Box, exclude: list[Box]) -> str:
    """The colour behind a pattern: the median of the box without the other parts (copies are a minority of it)."""
    im = np.asarray(_rgb(png), dtype=np.float64)
    keep = np.zeros(im.shape[:2], dtype=bool)
    left, top, right, bottom = crop_box(im.shape[1], im.shape[0], box)
    keep[top:bottom, left:right] = True
    for x, y, w, h in exclude:
        keep[max(0, y) : max(0, y + h), max(0, x) : max(0, x + w)] = False
    return _hex(np.median(im[keep] if keep.any() else im.reshape(-1, 3), axis=0))


def close_ups(
    png: bytes, parts: list[Part], found: dict[str, motifs.Motifs], clean: Callable[[str], str] = str
) -> bytes:
    """One labelled sheet: each part of the reference enlarged, and for a pattern a strip of real copies (hue made
    visible) beside each colour chosen for them, so a colour can be changed by looking, without tracing again."""
    tiles: list[tuple[str, Image.Image]] = []
    im = _rgb(png)
    for part in parts:
        if part.how == "pattern":
            seen = found.get(part.id)
            if seen is None or not seen.instances:
                continue
            strip = Image.new("RGB", (5 * 56, 56 * len(seen.hues)), (255, 255, 255))
            vivid = ImageEnhance.Color(im).enhance(3.0)
            for g, hue in enumerate(seen.hues):
                for n, i in enumerate([i for i in seen.instances if i.group == g][:4]):
                    box = (
                        int(i.x - i.w / 2) - 3,
                        int(i.y - i.h / 2) - 3,
                        int(i.x + i.w / 2) + 3,
                        int(i.y + i.h / 2) + 3,
                    )
                    strip.paste(vivid.crop(box).resize((52, 52), Image.Resampling.BICUBIC), (n * 56, g * 56))
                ImageDraw.Draw(strip).rectangle((4 * 56, g * 56, 4 * 56 + 52, g * 56 + 52), fill=clean(hue))
            tiles.append((f"{part.id}: real copies (colour boosted) | colour drawn", strip))
            continue
        crop, _ = _crop(png, part.box)
        scale = min(4.0, 360 / max(crop.size))
        tiles.append(
            (
                f"{part.id} at {list(part.box)}",
                crop.resize(
                    (max(1, round(crop.width * scale)), max(1, round(crop.height * scale))), Image.Resampling.BICUBIC
                ),
            )
        )
    if not tiles:
        tiles = [("nothing to show", Image.new("RGB", (60, 20), (255, 255, 255)))]
    width = 760
    x = y = row = 0
    placed: list[tuple[str, Image.Image, int, int]] = []
    for label, tile in tiles:
        if x + tile.width > width and x:
            x, y, row = 0, y + row + 8, 0
        placed.append((label, tile, x, y))
        x += max(tile.width, 6 * len(label)) + 8
        row = max(row, tile.height + 14)
    sheet = Image.new("RGB", (width, y + row), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)
    for label, tile, px, py in placed:
        draw.text((px, py), label, fill=(0, 0, 0))
        sheet.paste(tile, (px, py + 12))
    out = io.BytesIO()
    sheet.save(out, format="PNG")
    return out.getvalue()
