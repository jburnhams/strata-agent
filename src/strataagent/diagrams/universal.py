"""Universal checks: what makes any diagram readable, whatever its brief (the brief's own requirements are separate).

Every change the author makes is checked against these automatically, and the answer says what to do about each finding.
They come in two kinds, and the difference matters to what the author does next:

- **hard** findings are failures: the picture cannot be accepted with one (text over text, text run off the edge,
  text hidden under a shape, text you cannot read against what is behind it, text too small to read). They block
  `Complete`, and each says what is wrong, where, and how to fix it.
- **soft** findings are graduated: each carries a `penalty` from 0 (fine) to 1 (as bad as it gets) that grows with how
  far the measurement is from good, so the author can see which improvement is worth the most and when more polish
  stops paying. They never block; they add up to a `quality` between 0 and 1 for the picture.

The same findings give an eval a second number next to "every requirement met": the mean `quality` of the final render."""

import io
import math
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from typing import Any

import numpy as np
from PIL import Image
from strata_python.svg import render

from strataagent.diagrams import checks, lint
from strataagent.diagrams.brief import DiagramBrief
from strataagent.diagrams.checks import Finding

SMALLEST_READABLE = 7.0  # ink height in pixels (about a 9 px font) under which text is a hard failure
COMFORTABLE = 11.0  # ink height above which size is no concern
HARD_CONTRAST = 1.8
GOOD_CONTRAST = 4.5
HARD_HIDDEN = 0.35  # share of a label's ink that is covered by something drawn over it
EDGE_GAP = 10.0  # content nearer than this to the edge is a soft concern
MIN_FILL = 0.3  # content smaller than this share of the picture area leaves it looking empty
DRAWN_TEXT_SIZES = 3  # more different label sizes than this look unplanned


def _soft(id_: str, penalty: float, message: str, subjects: Sequence[str] = ()) -> Finding:
    return Finding(
        id=id_, severity="soft", penalty=round(max(0.0, min(1.0, penalty)), 2), message=message, subjects=list(subjects)
    )


def _hard(id_: str, message: str, subjects: Sequence[str] = ()) -> Finding:
    return Finding(id=id_, severity="hard", penalty=1.0, message=message, subjects=list(subjects))


def quality(findings: Sequence[Finding]) -> float:
    """1 for a picture with nothing to improve; each soft finding takes its penalty off, more slowly as they pile up
    (so a dozen small things read as worse than one, without ever being worse than a hard failure). A hard failure caps
    the score at 0.5: it is not an acceptable picture however tidy the rest is."""
    soft = [f.penalty for f in findings if f.severity == "soft"]
    keep = 1.0
    for p in soft:
        keep *= 1.0 - 0.5 * p
    score = keep
    return round(min(score, 0.5) if any(f.severity == "hard" for f in findings) else score, 3)


def feedback(findings: Sequence[Finding], limit: int = 4) -> dict[str, Any]:
    """What the author is told after a change: the hard failures first (all of them), then the soft findings worth
    the most (at most `limit`, biggest penalty first), and the quality score."""
    hard = [f.message for f in findings if f.severity == "hard"]
    soft = sorted((f for f in findings if f.severity == "soft"), key=lambda f: -f.penalty)
    out: dict[str, Any] = {"quality": quality(findings)}
    if hard:
        out["fix_first"] = hard
    if soft:
        out["improve"] = [f"[{f.penalty:.1f}] {f.message}" for f in soft[:limit]]
        if len(soft) > limit:
            out["improve_more"] = len(soft) - limit
    return out


# --- rendering variants of one document ---


def _png(svg: str, brief: DiagramBrief, fonts: Sequence[str], background: str) -> Any:
    data = render.render_svg_to_png(
        svg, width=brief.width, height=brief.height, background=background, font_files=fonts
    )
    with Image.open(io.BytesIO(data)) as im:
        return np.asarray(im.convert("RGB"), dtype=np.int16)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _variants(root: ET.Element) -> tuple[str, str]:
    """(no text, only text): the picture without its labels, and the labels alone."""
    from strataagent.diagrams import svgsource

    only_text = svgsource.isolated(root, lambda el: _local(el.tag) == "text")
    no_text = ET.fromstring(svgsource.dump(root))  # noqa: S314 - our own serialisation
    for el in no_text.iter():
        if _local(el.tag) == "text":
            el.set("display", "none")
    return svgsource.dump(no_text), only_text


def _backdrop_contrast(fill: str | None, backdrop: Sequence[float]) -> float | None:
    if not fill or not fill.startswith("#") or len(fill) not in (4, 7):
        return None
    hexed = "#{:02x}{:02x}{:02x}".format(*(round(c) for c in backdrop))
    return lint.contrast(fill, hexed)


def findings(
    source: str,
    root: ET.Element,
    brief: DiagramBrief,
    fonts: Sequence[str],
    boxes: Sequence[tuple[str, checks.Box | None, str | None]],
) -> list[Finding]:
    """Every universal finding on a drawing. `boxes` are the ink boxes of its texts, `(name, box, fill)` each."""
    out: list[Finding] = []
    drawn = [(n, b, f) for n, b, f in boxes if b is not None]
    out += _text_findings(source, root, brief, fonts, drawn)
    out += _frame_findings(source, brief, fonts)
    out += _line_crossings(root)
    return out


def _text_findings(
    source: str,
    root: ET.Element,
    brief: DiagramBrief,
    fonts: Sequence[str],
    drawn: list[tuple[str, checks.Box, str | None]],
) -> list[Finding]:
    out: list[Finding] = []
    for name, box, _ in drawn:
        height = box[3] - box[1]
        if height < SMALLEST_READABLE:
            out.append(
                _hard(
                    "text-too-small",
                    f"{name} is only {height:.0f} px tall: too small to read. Make it at least 10 px tall (font-size 12 or more).",
                    [name],
                )
            )
        elif height < COMFORTABLE:
            out.append(
                _soft(
                    "text-small",
                    (COMFORTABLE - height) / (COMFORTABLE - SMALLEST_READABLE),
                    f"{name} is small ({height:.0f} px tall); a bigger font-size reads more easily.",
                    [name],
                )
            )
    sizes = sorted({round((b[3] - b[1]) / 3) for _, b, _ in drawn})
    if len(sizes) > DRAWN_TEXT_SIZES + 1:
        out.append(
            _soft(
                "text-sizes",
                0.15 * (len(sizes) - DRAWN_TEXT_SIZES),
                f"The labels come in {len(sizes)} different sizes; use at most {DRAWN_TEXT_SIZES} (a title, a label, a small note) so the text looks planned.",
            )
        )
    for i, (a_name, a, _) in enumerate(drawn):
        for b_name, b, _ in drawn[i + 1 :]:
            gapx = max(a[0], b[0]) - min(a[2], b[2])
            gapy = max(a[1], b[1]) - min(a[3], b[3])
            if gapx <= 0 and gapy <= 0:
                continue  # overlap is a hard finding of lint.layout_lints
            if gapx > 0 and gapy > 0:
                continue  # diagonal neighbours are never crowded
            gap = max(gapx, gapy)
            if 0 <= gap < 4:
                out.append(
                    _soft(
                        "text-crowded",
                        0.3 * (4 - gap) / 4 + 0.1,
                        f"{a_name} and {b_name} are {max(gap, 0):.0f} px apart: leave at least 6 px between labels.",
                        [a_name, b_name],
                    )
                )
    if not drawn:
        return out
    no_text, only_text = _variants(root)
    try:
        base = _png(no_text, brief, fonts, brief.background)
        full = _png(source, brief, fonts, brief.background)
        ink_w = _png(only_text, brief, fonts, "#ffffff")
        ink_k = _png(only_text, brief, fonts, "#000000")
    except Exception:  # a render that fails is reported by the other checks
        return out
    ink = (np.abs(ink_w - 255).max(axis=2) > 24) | (ink_k.max(axis=2) > 24)
    solid = ink & (np.abs(ink_w - ink_k).max(axis=2) <= 24)  # fully opaque ink pixels: their colour is the label's own
    differs = np.abs(full - ink_k).max(axis=2) > 24
    for name, box, fill in drawn:
        x0, y0, x1, y1 = (int(box[0]), int(box[1]), int(np.ceil(box[2])), int(np.ceil(box[3])))
        mask = solid[y0:y1, x0:x1]
        n = int(mask.sum())
        if n == 0:
            continue
        hidden = float((differs[y0:y1, x0:x1] & mask).sum()) / n
        if hidden >= HARD_HIDDEN:
            out.append(
                _hard(
                    "text-hidden",
                    f"{name} is {hidden:.0%} covered by a shape drawn over it: draw the label after (below in the file) the shape it sits on, or move it.",
                    [name],
                )
            )
        elif hidden >= 0.05:
            out.append(
                _soft(
                    "text-partly-hidden",
                    hidden / HARD_HIDDEN,
                    f"{name} is {hidden:.0%} covered by a shape drawn over it: put it after that shape.",
                    [name],
                )
            )
        region = base[y0:y1, x0:x1].reshape(-1, 3)
        backdrop = np.median(region, axis=0)
        c = _backdrop_contrast(fill, backdrop.tolist())
        if c is None:
            continue
        if c < HARD_CONTRAST:
            out.append(
                _hard(
                    "contrast",
                    f"{name} (colour {fill}) has a contrast of {c:.1f} against what is behind it: it cannot be read. Use a colour that is much lighter or darker than its backdrop (aim for 4.5 or more).",
                    [name],
                )
            )
        elif c < GOOD_CONTRAST:
            out.append(
                _soft(
                    "contrast",
                    (GOOD_CONTRAST - c) / (GOOD_CONTRAST - HARD_CONTRAST),
                    f"{name} has a contrast of {c:.1f} against what is behind it; 4.5 or more reads easily.",
                    [name],
                )
            )
    return out


def _frame_findings(source: str, brief: DiagramBrief, fonts: Sequence[str]) -> list[Finding]:
    """How the content sits in the picture: too close to the edge, too small in its frame, or off to one side."""
    try:
        full = _png(source, brief, fonts, brief.background)
    except Exception:
        return []
    bg = _png(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{brief.width}" height="{brief.height}"/>',
        brief,
        fonts,
        brief.background,
    )
    mask = np.abs(full - bg).max(axis=2) > 24
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return []
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    out: list[Finding] = []
    near = min(x0, y0, brief.width - x1, brief.height - y1)
    if 0 <= near < EDGE_GAP and near > 0:
        out.append(
            _soft(
                "edge-margin",
                (EDGE_GAP - near) / EDGE_GAP * 0.6,
                f"The drawing comes within {near} px of the picture's edge; leave a margin of about {int(EDGE_GAP * 2)} px.",
            )
        )
    fill = (x1 - x0) * (y1 - y0) / (brief.width * brief.height)
    if fill < MIN_FILL:
        out.append(
            _soft(
                "small-in-frame",
                (MIN_FILL - fill) / MIN_FILL,
                f"The drawing covers only {fill:.0%} of the picture's area: scale it up to use the space.",
            )
        )
    off = abs((x0 + x1) / 2 - brief.width / 2) / brief.width + abs((y0 + y1) / 2 - brief.height / 2) / brief.height
    if off > 0.12:
        out.append(
            _soft(
                "off-centre",
                min(1.0, (off - 0.12) * 3),
                f"The drawing's centre is off the picture's centre by {off:.0%}: balance the composition unless that is deliberate.",
            )
        )
    return out


def _line_crossings(root: ET.Element) -> list[Finding]:
    """Straight `<line>`s that cross each other: for leader lines and connectors a crossing is almost always a mistake."""
    segs: list[tuple[str, tuple[float, float, float, float]]] = []
    for el in root.iter():
        if _local(el.tag) != "line":
            continue
        try:
            vals = tuple(float(el.attrib[k]) for k in ("x1", "y1", "x2", "y2"))
        except (KeyError, ValueError):
            continue
        segs.append((el.attrib.get("id") or f"line {len(segs) + 1}", (vals[0], vals[1], vals[2], vals[3])))
    if len(segs) > 80:
        return []
    mark_max = 0.12 * _canvas_width(root)  # a mark drawn on purpose is small beside the picture; a leader line is long
    crossing: list[tuple[str, str]] = []
    for i, (an, a) in enumerate(segs):
        for bn, b in segs[i + 1 :]:
            if _cross(a, b) and not _is_mark(a, b, mark_max):
                crossing.append((an, bn))
    if not crossing:
        return []
    shown = "; ".join(f"{a} x {b}" for a, b in crossing[:3])
    return [
        _soft(
            "lines-cross",
            0.2 + 0.1 * min(len(crossing), 6),
            f"{len(crossing)} pair(s) of lines cross ({shown}): reroute them so none cross, unless a crossing is meant.",
            [n for pair in crossing[:3] for n in pair],
        )
    ]


def _canvas_width(root: ET.Element) -> float:
    """The picture's width in its own units (viewBox, else width), 0 when it says neither."""
    box = root.attrib.get("viewBox", "").replace(",", " ").split()
    try:
        return float(box[2]) if len(box) == 4 else float(root.attrib.get("width", "0").removesuffix("px"))
    except ValueError:
        return 0.0


def _is_mark(a: tuple[float, float, float, float], b: tuple[float, float, float, float], longest: float) -> bool:
    """Two short lines that cross each other near both their middles and are of like length: a plus or an X drawn on purpose (a cross, a
    hatch mark, a tick), not a leader that wandered over another. (Found by a run that drew a lamp's cross as one `<path>` to
    get past the check, learning 9 of 2026-12-18; a path was never flagged, so the same mark as two lines was punished for nothing.)"""

    def along(s: tuple[float, float, float, float]) -> tuple[float, float]:
        return s[2] - s[0], s[3] - s[1]

    (ax, ay), (bx, by) = along(a), along(b)
    la, lb = math.hypot(ax, ay), math.hypot(bx, by)
    denom = ax * by - ay * bx
    if la == 0 or lb == 0 or denom == 0 or max(la, lb) > longest or min(la, lb) < 0.5 * max(la, lb):
        return False
    t = ((b[0] - a[0]) * by - (b[1] - a[1]) * bx) / denom  # where on a the lines meet (0 start, 1 end)
    u = ((b[0] - a[0]) * ay - (b[1] - a[1]) * ax) / denom  # and on b
    return 0.3 <= t <= 0.7 and 0.3 <= u <= 0.7


def _cross(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    def side(px: float, py: float, qx: float, qy: float, rx: float, ry: float) -> float:
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)

    d1 = side(*a, b[0], b[1])
    d2 = side(*a, b[2], b[3])
    d3 = side(b[0], b[1], b[2], b[3], a[0], a[1])
    d4 = side(b[0], b[1], b[2], b[3], a[2], a[3])
    if {(a[0], a[1]), (a[2], a[3])} & {(b[0], b[1]), (b[2], b[3])}:
        return False  # they meet at an end: a junction, not a crossing
    return d1 * d2 < 0 and d3 * d4 < 0
