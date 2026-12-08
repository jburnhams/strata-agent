"""Whether things are in the right place: the outlines of the reference laid over the outlines of the drawing.

Why outlines and not pixels: a clean redraw is meant to differ in colour and grain from a soft, cast reference, so a
pixel difference mostly measures the tape. Where the edges are (of the sheet, the panels, each stroke of lettering) is
what has to agree. The scores and the suggested moves are hints for the author; the judge still decides what is kept."""

import io

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageFilter
from strata_python.contracts import ApiModel

from strataagent.redraw.colour import crop_box

# Two edges this far apart or nearer count as the same edge.
TOLERANCE = 3
# The least change in grey per pixel (after a light blur) that counts as an edge.
EDGE_FLOOR = 7.0
SEARCH = 16

Mask = NDArray[np.bool_]
Box = tuple[int, int, int, int]


class PositionScore(ApiModel):
    """`placed`: share of the drawing's edges that sit on a reference edge. `found`: share of the reference's edges the
    drawing has. `score` combines them (1 is every edge in its place and none invented)."""

    placed: float
    found: float
    score: float


class Fit(ApiModel):
    """How well one shape's outline sits on the reference, and the move that would sit it best."""

    id: str
    match: float
    move: tuple[int, int]
    match_after: float


def edges(png: bytes) -> Mask:
    with Image.open(io.BytesIO(png)) as im:
        grey = np.asarray(im.convert("L").filter(ImageFilter.GaussianBlur(1.0)), dtype=np.float64)
    # A picture one pixel wide or high has no change along that side, and np.gradient refuses it.
    gy = np.gradient(grey, axis=0) if grey.shape[0] > 1 else np.zeros_like(grey)  # pyright: ignore[reportUnknownMemberType]
    gx = np.gradient(grey, axis=1) if grey.shape[1] > 1 else np.zeros_like(grey)  # pyright: ignore[reportUnknownMemberType]
    strength = np.hypot(gx, gy)
    mask = strength > EDGE_FLOOR
    # Thin each edge to the ridge of its gradient, so a soft edge on tape weighs the same as a sharp drawn one.
    across = np.abs(gx) >= np.abs(gy)
    ridge_x = (strength >= np.roll(strength, 1, axis=1)) & (strength >= np.roll(strength, -1, axis=1))  # pyright: ignore[reportUnknownMemberType]
    ridge_y = (strength >= np.roll(strength, 1, axis=0)) & (strength >= np.roll(strength, -1, axis=0))  # pyright: ignore[reportUnknownMemberType]
    out = mask & np.where(across, ridge_x, ridge_y)  # pyright: ignore[reportUnknownMemberType]
    out[:2, :] = out[-2:, :] = False
    out[:, :2] = out[:, -2:] = False
    return out


def _grow(mask: Mask, by: int = TOLERANCE) -> Mask:
    img = Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(2 * by + 1))
    return np.asarray(img) > 0


def score(reference: Mask, drawing: Mask, region: Box | None = None) -> PositionScore:
    """Matched over the whole picture and then counted in the region, so an edge just outside it still matches."""
    placed_at, found_at = drawing & _grow(reference), reference & _grow(drawing)
    if region is not None:
        left, top, right, bottom = crop_box(reference.shape[1], reference.shape[0], region)
        placed_at, found_at = placed_at[top:bottom, left:right], found_at[top:bottom, left:right]
        reference, drawing = reference[top:bottom, left:right], drawing[top:bottom, left:right]
    placed = float(placed_at.sum()) / max(1, int(drawing.sum()))
    found = float(found_at.sum()) / max(1, int(reference.sum()))
    both = 2 * placed * found / (placed + found) if placed + found else 0.0
    return PositionScore(placed=round(placed, 3), found=round(found, 3), score=round(both, 3))


def best_move(reference: Mask, shape: Mask, shape_id: str) -> Fit | None:
    """The shift of up to `SEARCH` pixels that puts most of a shape's outline on reference edges, or None when the
    shape draws no outline. The smallest of equally good moves wins."""
    ys, xs = np.nonzero(shape)
    if ys.size == 0:
        return None
    near = _grow(reference, 2)
    # `edges` finds nothing in the outer two pixels of a rendering, so a move there would not survive being drawn.
    near[:2, :] = near[-2:, :] = False
    near[:, :2] = near[:, -2:] = False
    h, w = reference.shape

    def share(dx: int, dy: int) -> float:
        x, y = xs + dx, ys + dy
        inside = (x >= 0) & (x < w) & (y >= 0) & (y < h)
        return float(near[y[inside], x[inside]].sum()) / ys.size

    here = share(0, 0)
    best, move = here, (0, 0)
    steps = sorted(
        ((dx, dy) for dx in range(-SEARCH, SEARCH + 1) for dy in range(-SEARCH, SEARCH + 1)),
        key=lambda m: (abs(m[0]) + abs(m[1]), m),
    )
    for dx, dy in steps:
        got = share(dx, dy)
        if got > best + 0.01:
            best, move = got, (dx, dy)
    return Fit(id=shape_id, match=round(here, 3), move=move, match_after=round(best, 3))


def picture(reference: Mask, drawing: Mask, region: Box | None = None) -> bytes:
    """Green where an edge is in its place, red where only the reference has one, blue where only the drawing does."""
    near_ref, near_draw = _grow(reference, TOLERANCE), _grow(drawing, TOLERANCE)
    out = np.full((*reference.shape, 3), 255, dtype=np.uint8)
    out[_grow(reference, 1) & ~near_draw] = (220, 30, 30)
    out[_grow(drawing, 1) & ~near_ref] = (30, 60, 230)
    out[_grow(drawing, 1) & near_ref] = (20, 150, 60)
    im = Image.fromarray(out)
    if region is not None:
        im = im.crop(crop_box(im.width, im.height, region))
        scale = max(1.0, 480 / max(im.size))
        im = im.resize((round(im.width * scale), round(im.height * scale)), Image.Resampling.NEAREST)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()
