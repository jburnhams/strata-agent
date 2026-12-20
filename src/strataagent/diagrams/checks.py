# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (numpy's overloads are partly unknown to pyright; the arrays here are checked by tests, not by the type checker)
"""What code can say about a drawing against its brief, so the judge is left only what needs eyes.

Every number here comes from **rendering**, not from reading shape parameters: a path's box, a tile's reach, an
offset, a `text` in the font the render was given, all come out of the same pixels a person (and the judge) sees. A
label that draws nothing (no font was given to the renderer) is therefore found, not trusted. These are the
position checks of the brief (`left_of`, `inside`, ...), the labels, the palette and the presence of each element;
`DiagramBrief` says what they mean and `harness.py` says what happens when one fails (the step is refused or reverted,
never judged better)."""

from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any, Literal, cast

import numpy as np
from PIL import Image
from pydantic import Field
from strata_python.contracts import ApiModel
from strata_python.svg import Drawing, Shape, render

from strataagent.diagrams.brief import DiagramBrief, Relation, norm_colour

Box = tuple[float, float, float, float]
# A pixel counts as drawn when its colour differs from both backgrounds a shape was rendered on by more than this.
_INK = 12
PART_JOIN = "__"


class RelationResult(ApiModel):
    sentence: str
    holds: bool
    detail: str = ""


Severity = Literal["hard", "soft"]


class Finding(ApiModel):
    """One universal finding (`universal.py`): `hard` ones are failures that block `Complete`; `soft` ones are graduated
    by `penalty` from 0 (fine) to 1 (as bad as it gets) and never block."""

    id: str  # the kind: text-hidden, contrast, ...
    severity: Severity
    message: str  # what is wrong, where, and how to fix it
    subjects: list[str] = Field(default_factory=lambda: [])  # the text or element names it is about
    penalty: float = 1.0


class CheckReport(ApiModel):
    """The code checks of one drawing. `problems` is empty exactly when every check passes."""

    problems: list[str] = Field(default_factory=lambda: [])
    missing: list[str] = Field(default_factory=lambda: [])
    relations: list[RelationResult] = Field(default_factory=lambda: [])
    boxes: dict[str, Box] = Field(default_factory=lambda: {})
    warnings: list[str] = Field(default_factory=lambda: [])
    # The universal findings (hard and soft) with the hard ones also in `problems`: see `universal.py`.
    findings: list[Finding] = Field(default_factory=lambda: [])

    @property
    def ok(self) -> bool:
        return not self.problems

    def failing_relations(self) -> set[str]:
        return {r.sentence for r in self.relations if not r.holds}


def parts_of(d: Drawing, element_id: str) -> list[Shape]:
    """The shapes that draw one element: the one named for it, and any named `<id>__<part>`."""
    return [s for s in d.shapes if s.id == element_id or s.id.startswith(element_id + PART_JOIN)]


def drawn_box(d: Drawing, shapes: Sequence[Shape], font_files: Sequence[str] = ()) -> Box | None:
    """The box (x0, y0, x1, y1, in drawing pixels) the shapes cover when rendered, or None if they draw nothing.

    Rendered over white and over black, so a shape painted in either colour is still seen."""
    alone = Drawing(
        width=d.width, height=d.height, background="#ffffff", font_family=d.font_family, shapes=list(shapes)
    )
    return ink_box(alone.to_svg(), d.width, d.height, font_files, flat_background=True)


def ink_box(
    svg: str, width: int, height: int, font_files: Sequence[str] = (), *, flat_background: bool = False
) -> Box | None:
    """The box of everything `svg` draws, found as the pixels that differ from the background on white and on black.

    `flat_background`: the SVG already paints its own background rect (a `Drawing` does, first, in white), so that rect is
    re-coloured black for the second render; otherwise the renderer's own background is varied."""
    on_white = _pixels(svg, width, height, font_files, "#ffffff")
    black_svg = svg.replace('fill="#ffffff"/>', 'fill="#000000"/>', 1) if flat_background else svg
    on_black = _pixels(black_svg, width, height, font_files, "#000000")
    mask = (np.abs(on_white - 255).max(axis=2) > _INK) | (on_black.max(axis=2) > _INK)
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    return float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)


def _pixels(svg: str, width: int, height: int, font_files: Sequence[str], background: str) -> Any:
    import io

    png = render.render_svg_to_png(svg, width=width, height=height, background=background, font_files=font_files)
    with Image.open(io.BytesIO(png)) as im:
        return np.asarray(im.convert("RGB"), dtype=np.int16)


def _colours(shape: Shape) -> Iterable[str]:
    if shape.fill:
        yield shape.fill
    if shape.stroke:
        yield shape.stroke
    p = shape.params
    if shape.kind in ("tile", "scatter"):
        motif = p.get("motif")
        for part in motif if isinstance(motif, list) else [motif]:
            if isinstance(part, dict):
                for key in ("fill", "stroke"):
                    if isinstance(part.get(key), str):
                        yield cast(str, part[key])
    if shape.kind == "scatter":
        for point in cast(list[list[Any]], p.get("points") or []):
            if len(point) > 3 and isinstance(point[3], str):
                yield point[3]


def _words(labels: Iterable[str]) -> set[str]:
    return {word.strip(".,!?'-").casefold() for label in labels for word in label.split()}


def palette_problems(d: Drawing, brief: DiagramBrief) -> list[str]:
    """Shapes painted outside the brief's palette (none when the brief names no palette)."""
    if not brief.palette:
        return []
    allowed = brief.palette_values()
    names = brief.palette_text()
    out: list[str] = []
    for s in d.shapes:
        bad = sorted({norm_colour(c) for c in _colours(s)} - allowed)
        if bad:
            hints = "".join(brief.nearest_hint(c) for c in bad[:2])
            out.append(f"{s.id} uses {', '.join(bad)}, which is not in the palette ({names}).{hints}")
    return out


def unlisted_words(texts: Iterable[str], labels: Iterable[str]) -> list[str]:
    """The words in `texts` that are not among `labels` (a brief's), case folded and with punctuation at a word's ends
    ignored, so "Root." is covered by "root". A word is reported as it was drawn."""
    ok = _words(labels)
    return [w for text in texts for w in text.split() if w.strip(".,!?'-").casefold() not in ok]


def word_problems(texts: Iterable[str], brief: DiagramBrief) -> list[str]:
    """Words drawn that the brief does not list."""
    extra = unlisted_words(texts, brief.labels)
    if not extra:
        return []
    listed = (
        f". The labels are: {'; '.join(brief.labels)}."
        if brief.labels
        else ". The brief lists no labels, so draw no text."
    )
    return ["These words are not in the brief's labels: " + ", ".join(repr(w) for w in extra) + listed]


def _norm_text(text: str) -> str:
    return " ".join(w.strip(".,!?'-").casefold() for w in text.split())


def absent_labels(texts: Iterable[str], brief: DiagramBrief) -> list[str]:
    """The brief's labels not drawn yet: each drawn text covers one label (same words, case and end punctuation aside),
    so a label listed twice must be drawn twice."""
    remaining = Counter(_norm_text(t) for t in texts)
    out: list[str] = []
    for label in brief.labels:
        key = _norm_text(label)
        if remaining[key] > 0:
            remaining[key] -= 1
        else:
            out.append(label)
    return out


def _gap(a: Box, b: Box) -> tuple[float, float]:
    """How far the boxes overlap along x and along y (negative: the gap between them)."""
    return min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])


def relation_holds(r: Relation, a: Box, b: Box) -> tuple[bool, str]:
    """Whether `a` and `b` stand as the relation says, and the numbers behind the answer."""
    t = r.tolerance
    ox, oy = _gap(a, b)
    span = f"{r.a} spans x {a[0]:.0f}-{a[2]:.0f}, y {a[1]:.0f}-{a[3]:.0f}; {r.b} spans x {b[0]:.0f}-{b[2]:.0f}, y {b[1]:.0f}-{b[3]:.0f}"
    k = r.relation
    if k == "left_of":
        ok = a[2] <= b[0] + t
    elif k == "right_of":
        ok = a[0] >= b[2] - t
    elif k == "above":
        ok = a[3] <= b[1] + t
    elif k == "below":
        ok = a[1] >= b[3] - t
    elif k == "inside":
        ok = a[0] >= b[0] - t and a[1] >= b[1] - t and a[2] <= b[2] + t and a[3] <= b[3] + t
    elif k == "overlaps":
        ok = ox > 0 and oy > 0
    elif k == "apart":
        ok = ox <= t or oy <= t
    elif k == "same_row":
        ok = abs((a[1] + a[3]) / 2 - (b[1] + b[3]) / 2) <= t
    else:  # same_column
        ok = abs((a[0] + a[2]) / 2 - (b[0] + b[2]) / 2) <= t
    return ok, span


def check_drawing(d: Drawing, brief: DiagramBrief, font_files: Sequence[str] = ()) -> CheckReport:
    """Every code check of the brief on `d`. Elements, labels, palette, then each relation (only between two elements
    that are both drawn and visible; a missing one is reported once, not once per relation)."""
    report = CheckReport()
    report.problems += palette_problems(d, brief)
    report.problems += word_problems(d.words(), brief)
    report.problems += label_problems(d.words(), brief)
    # Text that renders as nothing is a font problem, not a drawing choice: say so, or the judge sees a blank label.
    for s in d.shapes:
        if s.kind == "text" and drawn_box(d, [s], font_files) is None:
            report.problems.append(
                f"{s.id} draws nothing (text {s.params.get('text')!r}): the font {d.font_family!r} is not available to the "
                "renderer, or the colour matches the background. The run's font files must include that family."
            )
    for e in brief.elements:
        found = parts_of(d, e.id)
        if not found:
            report.missing.append(e.id)
            continue
        box = drawn_box(d, found, font_files)
        if box is None:
            report.problems.append(
                f"{e.id} is in the drawing but draws nothing visible (off the picture, or its colour is the background's)."
            )
            continue
        report.boxes[e.id] = box
    add_relations(report, brief)
    return report


def label_problems(texts: Iterable[str], brief: DiagramBrief) -> list[str]:
    left = absent_labels(texts, brief)
    return ["Labels not drawn yet: " + "; ".join(left) + "."] if left else []


def add_relations(report: CheckReport, brief: DiagramBrief) -> None:
    """The missing elements, then each relation between two elements that were both found and measured (a missing one is
    reported once, not once per relation). `report.boxes` and `report.missing` are filled by the caller."""
    if report.missing:
        report.problems.append("Elements not drawn yet: " + ", ".join(report.missing) + ".")
    for r in brief.relations:
        a, b = report.boxes.get(r.a), report.boxes.get(r.b)
        if a is None or b is None:
            continue
        ok, detail = relation_holds(r, a, b)
        report.relations.append(RelationResult(sentence=brief.sentence(r), holds=ok, detail=detail))
        if not ok:
            report.problems.append(f"Not so yet: {brief.sentence(r)} ({detail}; allowed give {r.tolerance:g} px).")
