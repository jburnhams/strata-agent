# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (numpy's overloads are partly unknown to pyright; the arrays here are checked by tests, not by the type checker)
"""Putting the reference and the drawing side by side, and the rough numbers that say where they differ most.

Why one image of three panels: a model judges a redraw by looking, and comparing two images across two turns loses
the detail that one picture keeps. The numbers are hints for the author (and a guard on a step), never the verdict:
the owner's rule for this task is that whether the redraw is better is a qualitative call for a second model."""

import io

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from strata_python.contracts import ApiModel

from strataagent.redraw.colour import crop_box

PANEL_MAX_SIDE = 640
# A small crop is enlarged to this, or its detail could not be seen at all.
PANEL_MIN_SIDE = 320
GAP = 6


class Hints(ApiModel):
    """Mean colour difference (0 identical, 1 opposite) overall and in the cells that differ most."""

    overall: float
    worst_cells: list[tuple[tuple[int, int, int, int], float]]


def _rgb(png: bytes) -> Image.Image:
    with Image.open(io.BytesIO(png)) as im:
        return im.convert("RGB")


def _diff_array(a: Image.Image, b: Image.Image) -> NDArray[np.float64]:
    bb = b if b.size == a.size else b.resize(a.size, Image.Resampling.LANCZOS)
    return np.abs(np.asarray(a, dtype=np.float64) - np.asarray(bb, dtype=np.float64)).mean(axis=2) / 255.0


def side_by_side(reference_png: bytes, render_png: bytes, region: tuple[int, int, int, int] | None = None) -> bytes:
    """Panels left to right: reference, drawing, difference (dark where they agree)."""
    ref = _rgb(reference_png)
    box = crop_box(ref.width, ref.height, region)
    ref_c = ref.crop(box)
    ren = _rgb(render_png)
    ren = ren if ren.size == ref.size else ren.resize(ref.size, Image.Resampling.LANCZOS)
    ren_c = ren.crop(box)
    diff = Image.fromarray((255 - np.clip(_diff_array(ref_c, ren_c) * 4, 0, 1) * 255).astype(np.uint8)).convert("RGB")
    longest = max(ref_c.size)
    scale = PANEL_MAX_SIDE / longest if longest > PANEL_MAX_SIDE else max(1.0, PANEL_MIN_SIDE / longest)
    size = (max(1, round(ref_c.width * scale)), max(1, round(ref_c.height * scale)))
    panels = [p.resize(size, Image.Resampling.LANCZOS) for p in (ref_c, ren_c, diff)]
    sheet = Image.new("RGB", (size[0] * 3 + GAP * 2, size[1]), (255, 0, 255))
    for i, p in enumerate(panels):
        sheet.paste(p, (i * (size[0] + GAP), 0))
    out = io.BytesIO()
    sheet.save(out, format="PNG")
    return out.getvalue()


def stacked(sheets: list[bytes]) -> bytes:
    """Several side-by-side sheets in one image, top to bottom, so several crops cost one look."""
    images = [_rgb(s) for s in sheets]
    out_im = Image.new("RGB", (max(i.width for i in images), sum(i.height for i in images) + GAP * (len(images) - 1)))
    y = 0
    for im in images:
        out_im.paste(im, (0, y))
        y += im.height + GAP
    out = io.BytesIO()
    out_im.save(out, format="PNG")
    return out.getvalue()


def hints(reference_png: bytes, render_png: bytes, *, grid: int = 4, top: int = 3) -> Hints:
    ref = _rgb(reference_png)
    d = _diff_array(ref, _rgb(render_png))
    h, w = d.shape
    cells: list[tuple[tuple[int, int, int, int], float]] = []
    for gy in range(grid):
        for gx in range(grid):
            x0, x1, y0, y1 = gx * w // grid, (gx + 1) * w // grid, gy * h // grid, (gy + 1) * h // grid
            cells.append(((x0, y0, x1 - x0, y1 - y0), round(float(d[y0:y1, x0:x1].mean()), 3)))
    cells.sort(key=lambda c: -c[1])
    return Hints(overall=round(float(d.mean()), 3), worst_cells=cells[:top])
