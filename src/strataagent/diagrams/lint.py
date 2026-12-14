"""Syntax checking and linting for SVG a model writes: fix what is safe to fix, say exactly where the rest is wrong.

A coding agent gets a compiler's line and column, a linter's warnings and a formatter that fixes the trivial things; an
agent writing SVG should too. Three layers, cheapest first:

1. `autofix`: mistakes a model makes every time that have one obvious repair (the markdown fence round the answer, text
   before `<svg`, an XML declaration, a bare `&`, a missing `xmlns`). Applied silently by the harness, and **reported**, so
   the author learns the document it wrote is not the document that was kept.
2. `diagnose`: a parse error as `line L, column C: what; near: ...` with the line and a caret, not "not well-formed".
3. `lint`: warnings on a document that parses and is allowed: a path that will not draw, a rect with no size, a shape that
   falls back to black, a `use` that points nowhere, a shape off the canvas. They never refuse a change (the brief's
   rules do that, `svgsource.refusals`); they ride along in the answer to a change so the next call can fix them.

Render-based lints (text that runs off the picture, text over text, low contrast) need boxes and are in `layout_lints`."""

import math
import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence

from strataagent.diagrams import checks
from strataagent.diagrams.brief import HEX, DiagramBrief, norm_colour

SVG_NS = "http://www.w3.org/2000/svg"
_BARE_AMP = re.compile(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9A-Fa-f]+);)")
_DECL = re.compile(r"^\s*<\?xml[^>]*\?>\s*")
_PATH_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def autofix(text: str) -> tuple[str, list[str]]:
    """`text` with the safe repairs made, and a sentence for each one."""
    fixes: list[str] = []
    out = text.strip()
    start, end = out.find("<svg"), out.rfind("</svg>")
    if start >= 0 and end > start and (start > 0 or end + 6 < len(out)):
        around = out[:start] + out[end + 6 :]
        out = out[start : end + 6]
        fixes.append(
            "removed the markdown code fence around the SVG" if "```" in around else "removed the text around the SVG"
        )
    if _DECL.match(out):
        out = _DECL.sub("", out, count=1)
        fixes.append("removed the XML declaration")
    if _BARE_AMP.search(out):
        out = _BARE_AMP.sub("&amp;", out)
        fixes.append("escaped a bare & as &amp;")
    head = re.match(r"<svg\b[^>]*>", out)
    if head and "xmlns=" not in head.group(0):
        out = f'<svg xmlns="{SVG_NS}"' + out[4:]
        fixes.append("added the missing xmlns")
    return out, fixes


def diagnose(text: str, error: ET.ParseError) -> str:
    """A parse error as the position, the cause and the line it is on, with a caret."""
    line, col = error.position
    lines = text.splitlines() or [""]
    cause = str(error).split(":", 1)[0]
    shown = lines[line - 1] if 0 < line <= len(lines) else ""
    start = max(0, col - 40)
    snippet = shown[start : col + 40]
    caret = " " * (col - start) + "^"
    return f"line {line}, column {col}: {cause}.\n    {snippet}\n    {caret}"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _num(value: str | None) -> float | None:
    if value is None:
        return None
    m = re.fullmatch(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)(?:px)?\s*", value)
    return float(m.group(1)) if m else None


def path_problem(d: str) -> str | None:
    """Why a path's `d` will not draw, or None. Checks the command letters and the count of numbers each takes."""
    tokens = re.findall(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", d)
    leftover = re.sub(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|[\s,]", "", d)
    if leftover:
        return f"unexpected characters {leftover[:10]!r}"
    if not tokens:
        return "it is empty"
    if tokens[0] not in "Mm":
        return f"it must start with M (move), not {tokens[0]!r}"
    i = 0
    while i < len(tokens):
        cmd = tokens[i]
        if not cmd.isalpha() or cmd.upper() not in _PATH_ARGS:
            return f"{cmd!r} is not a path command (use M L H V C S Q T A Z)"
        need = _PATH_ARGS[cmd.upper()]
        j = i + 1
        args: list[str] = []
        while j < len(tokens) and not tokens[j].isalpha():
            args.append(tokens[j])
            j += 1
        if need == 0:
            if args:
                return f"{cmd} takes no numbers, but is followed by {len(args)}"
        elif not args or len(args) % need:
            return f"{cmd} takes {need} numbers at a time, but is followed by {len(args)}"
        if cmd.upper() == "A":
            for k in range(0, len(args), 7):
                if args[k + 3] not in ("0", "1") or args[k + 4] not in ("0", "1"):
                    return "an A (arc) flag must be 0 or 1"
        i = j
    return None


def _inherited(root: ET.Element, el: ET.Element, attr: str, parents: dict[ET.Element, ET.Element]) -> bool:
    cur: ET.Element | None = el
    while cur is not None:
        if attr in cur.attrib or f"{attr}:" in cur.attrib.get("style", ""):
            return True
        cur = parents.get(cur)
    return False


_SHAPES = frozenset({"rect", "circle", "ellipse", "path", "polygon", "polyline", "text"})
_DEFINITIONS = frozenset(
    {"defs", "clipPath", "mask", "marker", "symbol", "pattern", "linearGradient", "radialGradient"}
)


def _inside_definition(el: ET.Element, parents: dict[ET.Element, ET.Element]) -> bool:
    cur = parents.get(el)
    while cur is not None:
        if _local(cur.tag) in _DEFINITIONS:
            return True
        cur = parents.get(cur)
    return False


def lint(root: ET.Element, brief: DiagramBrief) -> list[str]:
    """Warnings on a document that parses and is allowed. Each names the element and says what to change."""
    out: list[str] = []
    parents = {c: p for p in root.iter() for c in p}
    ids = {el.attrib["id"] for el in root.iter() if "id" in el.attrib}

    def where(el: ET.Element) -> str:
        return el.attrib.get("id") or f"<{_local(el.tag)}>"

    background = norm_colour(brief.background)

    def paint(el: ET.Element, attr: str) -> str | None:
        cur: ET.Element | None = el
        while cur is not None:
            if attr in cur.attrib:
                return cur.attrib[attr].strip()
            cur = parents.get(cur)
        return None

    def unseen(value: str | None) -> bool:
        return (
            value is None
            or value.lower() in ("none", "transparent")
            or (HEX.match(value) is not None and norm_colour(value) == background)
        )

    for el in root.iter():
        name = _local(el.tag)
        if (
            name in _SHAPES
            and not el.attrib.get("data-bg")
            and paint(el, "fill") is not None
            and unseen(paint(el, "fill"))
            and unseen(paint(el, "stroke"))
            and not _inside_definition(el, parents)
        ):
            out.append(
                f"{where(el)}: painted only in the background colour (or not at all), so it shows nothing unless it "
                "is meant to hide what is under it."
            )
        for attr, value in el.attrib.items():
            if re.search(r"\b(nan|inf|infinity)\b", value, re.IGNORECASE) and attr != "id":
                out.append(f"{where(el)}: {attr}={value!r} holds a non-number.")
        if name == "rect":
            w, h = _num(el.attrib.get("width")), _num(el.attrib.get("height"))
            if w is None or h is None or w <= 0 or h <= 0:
                out.append(f"{where(el)}: a rect needs width and height above 0 (it draws nothing now).")
        elif name == "circle":
            r = _num(el.attrib.get("r"))
            if r is None or r <= 0:
                out.append(f"{where(el)}: a circle needs r above 0.")
        elif name == "ellipse":
            rx, ry = _num(el.attrib.get("rx")), _num(el.attrib.get("ry"))
            if rx is None or ry is None or rx <= 0 or ry <= 0:
                out.append(f"{where(el)}: an ellipse needs rx and ry above 0.")
        elif name == "path":
            problem = path_problem(el.attrib.get("d", ""))
            if problem:
                out.append(f"{where(el)}: the path will not draw: {problem}.")
        elif name in ("polygon", "polyline"):
            nums = _NUMBER.findall(el.attrib.get("points", ""))
            if len(nums) < 4 or len(nums) % 2:
                out.append(
                    f"{where(el)}: points needs pairs of numbers, at least two pairs; it has {len(nums)} numbers."
                )
        elif name == "text":
            if "x" not in el.attrib or "y" not in el.attrib:
                out.append(f"{where(el)}: a text needs x and y (y is the baseline); it is drawn at 0,0 now.")
            size = _num(el.attrib.get("font-size"))
            if size is not None and size < 10:
                out.append(f"{where(el)}: font-size {size:g} is too small to read; use 12 or more.")
        elif name == "use":
            href = el.attrib.get("href") or ""
            if not href.startswith("#") or href[1:] not in ids:
                out.append(f"{where(el)}: use points at {href!r}, which is not an id in the document.")
        elif name == "g" and len(el) == 0 and not el.text:
            out.append(f"{where(el)}: an empty group draws nothing.")
        unpainted = (
            name in ("rect", "circle", "ellipse", "path", "polygon")
            and not _inherited(root, el, "fill", parents)
            and "stroke" not in el.attrib
            and "stroke:" not in el.attrib.get("style", "")
        )
        if unpainted:
            out.append(f"{where(el)}: it has no fill and no stroke, so it is painted black; give it a fill.")
        for attr in ("fill", "stroke", "clip-path"):
            ref = re.fullmatch(r"url\(\s*#([\w-]+)\s*\)", el.attrib.get(attr, ""))
            if ref and ref.group(1) not in ids:
                out.append(f"{where(el)}: {attr} points at #{ref.group(1)}, which is not in the document.")
        if (
            name in ("rect", "circle", "ellipse")
            and "transform" not in el.attrib
            and not _within_transform(el, parents)
        ):
            box = _static_box(el)
            if box and (box[2] <= 0 or box[3] <= 0 or box[0] >= brief.width or box[1] >= brief.height):
                out.append(f"{where(el)}: it lies entirely outside the {brief.width}x{brief.height} picture.")
    return out


def _within_transform(el: ET.Element, parents: dict[ET.Element, ET.Element]) -> bool:
    cur = parents.get(el)
    while cur is not None:
        if "transform" in cur.attrib:
            return True
        cur = parents.get(cur)
    return False


def _static_box(el: ET.Element) -> tuple[float, float, float, float] | None:
    """(x0, y0, x1, y1) of a rect, circle or ellipse from its own attributes, or None if they are missing."""
    a = el.attrib
    name = _local(el.tag)
    if name == "rect":
        x, y, w, h = (_num(a.get(k, "0" if k in "xy" else None)) for k in ("x", "y", "width", "height"))
        if None in (x, y, w, h):
            return None
        return (x or 0.0, y or 0.0, (x or 0.0) + (w or 0.0), (y or 0.0) + (h or 0.0))
    cx, cy = _num(a.get("cx", "0")), _num(a.get("cy", "0"))
    rx = _num(a.get("r") if name == "circle" else a.get("rx"))
    ry = _num(a.get("r") if name == "circle" else a.get("ry"))
    if None in (cx, cy, rx, ry) or any(isinstance(v, float) and not math.isfinite(v) for v in (cx, cy, rx, ry)):
        return None
    return ((cx or 0.0) - (rx or 0.0), (cy or 0.0) - (ry or 0.0), (cx or 0.0) + (rx or 0.0), (cy or 0.0) + (ry or 0.0))


def _luminance(hex_colour: str) -> float:
    c = hex_colour.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    channels = [int(c[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two hex colours (1 to 21)."""
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def layout_lints(
    text_boxes: Sequence[tuple[str, checks.Box, str | None]], brief: DiagramBrief
) -> tuple[list[str], list[str]]:
    """(problems, warnings) from the rendered boxes of the labels: `(name, box, fill)` each. A label that runs off the
    picture or sits on another label cannot be read, which is a problem (it blocks `Complete`); a label with a low
    contrast against the brief's background is a warning (it may sit on a shape of another colour)."""
    problems: list[str] = []
    warnings: list[str] = []
    for name, box, fill in text_boxes:
        if box[0] <= 0 or box[1] <= 0 or box[2] >= brief.width or box[3] >= brief.height:
            problems.append(
                f"{name} touches or runs off the picture's edge (x {box[0]:.0f}-{box[2]:.0f}, y {box[1]:.0f}-{box[3]:.0f}); move or shrink it."
            )
        if fill and fill.startswith("#") and len(fill) in (4, 7) and contrast(fill, brief.background) < 3:
            warnings.append(
                f"{name}: its colour {fill} has a contrast of {contrast(fill, brief.background):.1f} against the background; it may be hard to read."
            )
    for i, (a_name, a, _) in enumerate(text_boxes):
        for b_name, b, _ in text_boxes[i + 1 :]:
            ox, oy = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            if ox > 1 and oy > 1:
                problems.append(f"{a_name} and {b_name} overlap ({ox:.0f}x{oy:.0f} px): move one so both can be read.")
    return problems, warnings
