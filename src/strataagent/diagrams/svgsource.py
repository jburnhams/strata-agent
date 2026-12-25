"""A diagram as SVG source the model writes and edits, held to the same brief and checks as the shape drawing.

The other way to draw (see `docs/diagrams.md`): instead of calling shape tools, the author is given the SVG text and
returns the whole document, one **part** (an element, by id) or an exact text patch. Nothing a model writes is
trusted. A change is refused, before it exists, when the result is not well-formed, uses an element outside a small
allow list, paints outside the brief's palette, prints a word the brief does not list, sets a font other than the
brief's, repeats an id, or **loses a brief element id the drawing had** (a patch cannot drop what a position or a round
depends on; `remove_part` says it is meant). What it measures is the same as for shapes: element boxes from the render,
by hiding every other drawn thing (`checks.ink_box`), so the same relations, labels and font rules apply."""

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from strata_python.svg import SvgValidationError, validate_and_measure_svg

from strataagent.diagrams import checks, lint, looks, universal
from strataagent.diagrams.brief import HEX, ID, DiagramBrief, norm_colour
from strataagent.diagrams.checks import PART_JOIN, CheckReport

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)
MAX_SOURCE = 200_000
# What a flat diagram needs. No <style> (it could repaint outside the palette), no <image>, no filters or masks.
ALLOWED = frozenset(
    {
        "svg", "g", "defs", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text", "tspan", "use",
        "clipPath", "linearGradient", "radialGradient", "stop", "title", "desc",
    }
)  # fmt: skip
DRAWABLE = frozenset({"rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text", "use"})
_UNSAFE_XML = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_COLOUR_ATTRS = ("fill", "stroke", "stop-color", "color")
_LOCAL_REF = re.compile(r"^url\(\s*#[A-Za-z][\w-]*\s*\)$")
_NAMED_OK = frozenset({"none", "transparent", "currentcolor"})


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _q(name: str) -> str:
    return f"{{{SVG_NS}}}{name}"


def empty_source(brief: DiagramBrief) -> str:
    """The blank document: the brief's size and font, and the background rect `_normalise` keeps first."""
    root = ET.Element(_q("svg"))
    _normalise(root, brief)
    return dump(root)


def dump(root: ET.Element) -> str:
    return ET.tostring(root, encoding="unicode")


def parse(source: str) -> ET.Element:
    """The document's root, or the sentence that says what is wrong with the text."""
    if len(source) > MAX_SOURCE:
        raise ValueError(f"The SVG is {len(source)} characters; the most is {MAX_SOURCE}. Simplify it.")
    if _UNSAFE_XML.search(source):
        raise ValueError("DOCTYPE and ENTITY declarations are not allowed.")
    try:
        root = ET.fromstring(source)  # noqa: S314 - DOCTYPE/ENTITY refused above, scripts and references by the guard
    except ET.ParseError as e:
        raise ValueError(f"The SVG is not well-formed XML at {lint.diagnose(source, e)}") from e
    if local(root.tag) != "svg":
        raise ValueError(f"The document's root must be <svg>, not <{local(root.tag)}>.")
    return root


def _style(el: ET.Element) -> dict[str, str]:
    out: dict[str, str] = {}
    for decl in el.attrib.get("style", "").split(";"):
        if ":" in decl:
            k, v = decl.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _prop(el: ET.Element, name: str) -> str | None:
    return _style(el).get(name) or el.attrib.get(name)


def _is_ground(el: ET.Element, brief: DiagramBrief) -> bool:
    """A rect the author painted over the whole canvas in the brief's background colour: a second ground, which a look
    stored without one would keep."""
    a = el.attrib
    return (
        local(el.tag) == "rect"
        and a.get("fill", "").strip().lower() == brief.background.lower()
        and a.get("stroke", "none") == "none"
        and a.get("x", "0") == "0"
        and a.get("y", "0") == "0"
        and a.get("width") in (str(brief.width), "100%")
        and a.get("height") in (str(brief.height), "100%")
    )


def _normalise(root: ET.Element, brief: DiagramBrief) -> None:
    """The size, font and background are the brief's, whatever the author wrote: set on the root, and a background rect
    (marked `data-bg`, no id) is kept first, so a document written whole cannot lose the brief's background colour."""
    root.set("width", str(brief.width))
    root.set("height", str(brief.height))
    root.set("viewBox", f"0 0 {brief.width} {brief.height}")
    if "font-family" not in root.attrib:
        root.set("font-family", brief.font_family)
    for (
        el
    ) in root.iter():  # the brief's font is the only one there is: a family the author wrote (sans-serif) is set to it
        if "font-family" in el.attrib:
            el.set("font-family", brief.font_family)
        style = el.attrib.get("style")
        if style and "font-family" in style.lower():
            el.set(
                "style",
                ";".join(
                    f"font-family:{brief.font_family}" if d.split(":", 1)[0].strip().lower() == "font-family" else d
                    for d in style.split(";")
                ),
            )
    for old in [el for el in root if el.attrib.get("data-bg") or _is_ground(el, brief)]:
        root.remove(old)
    bg = ET.Element(
        _q("rect"), {"data-bg": "1", "width": str(brief.width), "height": str(brief.height), "fill": brief.background}
    )
    root.insert(0, bg)


def normalise(source: str, brief: DiagramBrief) -> tuple[str, ET.Element]:
    root = parse(source)
    _normalise(root, brief)
    return dump(root), root


def _fragment(xml: str) -> ET.Element:
    """One element from `xml` (with or without the SVG namespace)."""
    text = xml.strip()
    if not text.startswith("<"):
        raise ValueError('A part is one element like <rect id="hen" .../>.')
    wrapped = f'<svg xmlns="{SVG_NS}">{_strip_ns(text)}</svg>'
    holder = parse(wrapped)
    if len(holder) != 1:
        raise ValueError(f"A part is exactly one element (a <g> to hold several); this has {len(holder)}.")
    return holder[0]


def _strip_ns(text: str) -> str:
    return text.replace(f' xmlns="{SVG_NS}"', "")


def element_ids(root: ET.Element) -> list[str]:
    return [el.attrib["id"] for el in root.iter() if "id" in el.attrib]


def part_nodes(root: ET.Element, element_id: str) -> list[ET.Element]:
    """The nodes that draw one element: the one with its id, and any `<id>__<part>`."""
    return [
        el
        for el in root.iter()
        if el.attrib.get("id") == element_id or el.attrib.get("id", "").startswith(element_id + PART_JOIN)
    ]


def present_elements(root: ET.Element, brief: DiagramBrief) -> set[str]:
    return {e.id for e in brief.elements if part_nodes(root, e.id)}


def texts(root: ET.Element) -> list[str]:
    """What each <text> prints (its own text and its <tspan>s'), one string per <text>."""
    return ["".join(el.itertext()).strip() for el in root.iter() if local(el.tag) == "text"]


_FILLED = frozenset({"rect", "circle", "ellipse", "path", "polygon", "polyline", "text"})
_NO_PAINT = frozenset({"defs", "clipPath", "mask", "marker", "symbol", "pattern", "linearGradient", "radialGradient"})


def _default_black(el: ET.Element, parents: dict[ET.Element, ET.Element]) -> bool:
    """A drawn shape or text with no fill anywhere up its ancestry: the SVG default, black."""
    return _drawn(el, parents) and _effective(el, parents, "fill") is None


def _effective(el: ET.Element, parents: dict[ET.Element, ET.Element], attr: str) -> str | None:
    """The value of a presentation attribute on `el` or the nearest ancestor that sets it."""
    cur: ET.Element | None = el
    while cur is not None:
        v = _prop(cur, attr)
        if v is not None:
            return v.strip()
        cur = parents.get(cur)
    return None


def _drawn(el: ET.Element, parents: dict[ET.Element, ET.Element]) -> bool:
    """A shape or text that is painted on the picture (not a definition, clip, mask, marker, pattern or gradient)."""
    if local(el.tag) not in _FILLED:
        return False
    cur: ET.Element | None = parents.get(el)
    while cur is not None:
        if local(cur.tag) in _NO_PAINT:
            return False
        cur = parents.get(cur)
    return True


def _open_palette(brief: DiagramBrief) -> bool:
    return bool(brief.look) and looks.resolve(brief.look).open_palette


def _colour_problems(root: ET.Element, brief: DiagramBrief) -> list[str]:
    out: list[str] = []
    names = brief.palette_text()
    allowed = brief.palette_values()
    parents = {c: p for p in root.iter() for c in p}
    placed = {c for el in root.iter() if "data-picture" in el.attrib for c in el.iter()}
    for el in root.iter():
        if el in placed:  # a library picture keeps its own colours
            continue
        if brief.palette and _default_black(el, parents) and "#000000" not in allowed:
            where = el.attrib.get("id") or f"<{local(el.tag)}>"
            out.append(
                f"{where} has no fill, so it paints black (#000000), which is not in the palette ({names}): give it a fill."
            )
        for attr in _COLOUR_ATTRS:
            value = _prop(el, attr)
            if value is None:
                continue
            v = value.strip()
            where = el.attrib.get("id") or f"<{local(el.tag)}>"
            if v.lower() in _NAMED_OK or _LOCAL_REF.match(v):
                continue
            if not HEX.match(v):
                out.append(f"{where} has {attr}={value!r}: colours are hex like #c8b89a (or none).")
            elif brief.palette and not _open_palette(brief) and norm_colour(v) not in allowed:
                out.append(f"{where} has {attr}={v}, which is not in the palette ({names}).{brief.nearest_hint(v)}")
    return out


def refusals(root: ET.Element, source: str, brief: DiagramBrief) -> list[str]:
    """What a document may not contain: each is a sentence that says what to change."""
    out: list[str] = []
    try:
        validate_and_measure_svg(source, pure_vector=True)
    except SvgValidationError as e:
        return [str(e)]
    bad = sorted({local(el.tag) for el in root.iter() if local(el.tag) not in ALLOWED})
    if bad:
        return [f"Elements not allowed: {', '.join(bad)}. Use only {', '.join(sorted(ALLOWED))}."]
    ids = element_ids(root)
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        out.append(f"Ids must be unique; repeated: {', '.join(dup)}.")
    for i in ids:
        if not ID.match(i):
            out.append(f"id {i!r} must start with a letter and use only letters, digits, '_' and '-' (max 32).")
    out += _colour_problems(root, brief)
    out += checks.word_problems(texts(root), brief)
    return out


def change(before: str, after: str, brief: DiagramBrief, *, removing: Iterable[str] = ()) -> tuple[str, list[str]]:
    """The normalised `after` and the reasons it may not replace `before` (none: it may). A brief element that `before`
    had must still be in `after`, unless it is named in `removing`."""
    try:
        text, root = normalise(after, brief)
    except ValueError as e:
        return before, [str(e)]
    problems = refusals(root, text, brief)
    if not problems:
        old = present_elements(parse(before), brief)
        lost = sorted(old - present_elements(root, brief) - set(removing))
        if lost:
            problems.append(
                f"This would drop the element(s) {', '.join(lost)}, which the brief needs: keep them (change them, do not "
                "delete them), or use remove_part if you mean it."
            )
    return text, problems


def set_parts(source: str, parts: Sequence[tuple[str, str]]) -> str:
    """`source` with each (id, xml) part replacing the element of that id (and its `<id>__` parts), or added at the
    end of the picture if there is none. Raises ValueError for a part whose own id is not the id it is filed under."""
    root = parse(source)
    for part_id, xml in parts:
        node = _fragment(xml)
        if node.attrib.get("id") != part_id:
            raise ValueError(f'The part for {part_id!r} must have id="{part_id}" on its element.')
        at = _replace_at(root, part_id)
        if at is None:
            root.append(node)
        else:
            parent, index = at
            parent.insert(index, node)
    return dump(root)


def _replace_at(root: ET.Element, element_id: str) -> tuple[ET.Element, int] | None:
    """Remove the nodes of `element_id` (its own and its parts) and say where the first one was."""
    first: tuple[ET.Element, int] | None = None
    for parent in list(root.iter()):
        for index, child in list(enumerate(parent)):
            cid = child.attrib.get("id", "")
            if cid == element_id or cid.startswith(element_id + PART_JOIN):
                if first is None:
                    first = (parent, index)
                parent.remove(child)
    return first


def remove_parts(source: str, ids: Sequence[str]) -> str:
    root = parse(source)
    for i in ids:
        if not i.strip():
            raise ValueError("A part id is empty: name the part to remove.")
        if _replace_at(root, i) is None:
            raise ValueError(f"There is no part {i!r}.")
    return dump(root)


def _loose(old: str) -> re.Pattern[str]:
    """A pattern for `old` that ignores how the document was written out: runs of spacing and newlines match any spacing (or none: the stored document has none between tags),
    `/>` matches `/>` with or without a space before it, and either kind of quote matches either."""
    parts: list[str] = []
    for piece in re.split(r"(\s+|/>|[\"'])", old):
        if not piece:
            continue
        if piece.isspace():
            parts.append(r"\s*")  # the document has no spacing between tags, however the author laid its text out
        elif piece == "/>":
            parts.append(r"\s*/>")
        elif piece in "\"'":
            parts.append("[\"']")
        else:
            parts.append(re.escape(piece))
    return re.compile("".join(parts))


def patch(source: str, edits: Sequence[tuple[str, str]]) -> str:
    """Replacements, in order: each `old` must occur exactly once in the text as it then stands. The text the author
    wrote is rewritten when it is read (spacing, quotes, `/>`), so an `old` that is not there as written is tried again
    ignoring those differences, and used if that finds it exactly once."""
    out = source
    for n, (old, new) in enumerate(edits, start=1):
        if not old:
            raise ValueError(f"Edit {n}: 'old' is empty.")
        count = out.count(old)
        if count == 0:
            loose = list(_loose(old).finditer(out))
            if len(loose) == 1:
                hit = loose[0]
                out = out[: hit.start()] + new + out[hit.end() :]
                continue
        if count != 1:
            raise ValueError(
                f"Edit {n}: 'old' occurs {count} times in the SVG (it must occur exactly once): add surrounding text to make it unique."
                if count
                else f"Edit {n}: 'old' is not in the SVG. Call get_svg to read the current text."
            )
        out = out.replace(old, new, 1)
    return out


def outline(root: ET.Element) -> list[dict[str, Any]]:
    return [{"id": el.attrib["id"], "tag": local(el.tag)} for el in root.iter() if "id" in el.attrib]


# --- measuring on the render ---


def isolated(root: ET.Element, keep: Callable[[ET.Element], bool]) -> str:
    """A copy of the document that draws only the nodes `keep` picks (and what is inside them)."""
    copy = ET.fromstring(dump(root))  # noqa: S314 - our own serialisation

    def walk(el: ET.Element, inside: bool) -> None:
        name = local(el.tag)
        if name in ("defs", "clipPath", "linearGradient", "radialGradient"):
            return  # what `use` and `url(#..)` point at: never hidden
        inside = inside or keep(el)
        if name in DRAWABLE and not inside:
            el.set("display", "none")
        for child in el:
            walk(child, inside)

    walk(copy, False)
    return dump(copy)


def element_box(root: ET.Element, element_id: str, brief: DiagramBrief, fonts: Sequence[str]) -> checks.Box | None:
    wanted = {n.attrib["id"] for n in part_nodes(root, element_id)}
    svg = isolated(root, lambda el: el.attrib.get("id") in wanted)
    return checks.ink_box(svg, brief.width, brief.height, fonts)


def text_boxes(
    root: ET.Element, brief: DiagramBrief, fonts: Sequence[str]
) -> list[tuple[str, checks.Box | None, str | None]]:
    """`(name, ink box, fill)` of each <text>, drawn alone. The box is None if it draws nothing."""
    nodes = [el for el in root.iter() if local(el.tag) == "text"]
    out: list[tuple[str, checks.Box | None, str | None]] = []
    for n, node in enumerate(nodes):
        marker = f"k{n}"
        node.set("data-k", marker)
        try:
            svg = isolated(root, lambda el, marker=marker: el.attrib.get("data-k") == marker)
        finally:
            del node.attrib["data-k"]
        label = "".join(node.itertext()).strip()
        name = node.attrib.get("id") or f"the text {label!r}"
        out.append((name, checks.ink_box(svg, brief.width, brief.height, fonts), _prop(node, "fill")))
    return out


def blank_texts(boxes: Sequence[tuple[str, checks.Box | None, str | None]], brief: DiagramBrief) -> list[str]:
    """The <text>s that draw nothing, which is a font (or colour) problem, not a drawing choice."""
    return [
        f"{name} draws nothing: the font {brief.font_family!r} is not available to the renderer, or its colour matches "
        "the background. The run's font files must include that family."
        for name, box, _ in boxes
        if box is None
    ]


def check_source(source: str, brief: DiagramBrief, fonts: Sequence[str] = ()) -> CheckReport:
    """Every code check of the brief on an SVG document (see `checks.check_drawing`, which this mirrors)."""
    report = CheckReport()
    root = parse(source)
    report.problems += _colour_problems(root, brief)
    report.problems += checks.word_problems(texts(root), brief)
    report.problems += checks.label_problems(texts(root), brief)
    boxes = text_boxes(root, brief, fonts)
    report.problems += blank_texts(boxes, brief)
    layout_problems, layout_warnings = lint.layout_lints([(n, b, f) for n, b, f in boxes if b is not None], brief)
    report.problems += layout_problems
    static = lint.lint(root, brief)
    report.warnings += layout_warnings + static
    report.findings += [checks.Finding(id="text-layout", severity="hard", message=m) for m in layout_problems]
    report.findings += [checks.Finding(id="lint", severity="soft", message=m, penalty=0.15) for m in static]
    for f in universal.findings(source, root, brief, fonts, boxes):
        report.findings.append(f)
        if f.severity == "hard":
            report.problems.append(f.message)
    for e in brief.elements:
        if not part_nodes(root, e.id):
            report.missing.append(e.id)
            continue
        box = element_box(root, e.id, brief, fonts)
        if box is None:
            report.problems.append(
                f"{e.id} is in the drawing but draws nothing visible (off the picture, or its colour is the background's)."
            )
            continue
        report.boxes[e.id] = box
        if brief.region is not None:
            x, y, w, h = brief.region
            if box[0] < x - 2 or box[1] < y - 2 or box[2] > x + w + 2 or box[3] > y + h + 2:
                report.problems.append(
                    f"{e.id} spans x {box[0]:.0f}-{box[2]:.0f}, y {box[1]:.0f}-{box[3]:.0f}, outside this section's region "
                    f"x {x}-{x + w}, y {y}-{y + h}."
                )
    checks.add_relations(report, brief)
    return report


def measure_text(
    text: str, size: float, brief: DiagramBrief, fonts: Sequence[str], *, weight: str = "normal"
) -> checks.Box | None:
    """The width and height `text` takes at `size` in the brief's font: the ink box of a throwaway drawing, as
    (0, 0, width, height) relative to the text's own start and its top, for laying out labels before drawing them."""
    esc = text.replace("&", "&amp;").replace("<", "&lt;")
    doc = (
        f'<svg xmlns="{SVG_NS}" width="{brief.width}" height="{brief.height}" font-family="{brief.font_family}">'
        f'<text x="0" y="{size * 1.2:g}" font-size="{size:g}" font-weight="{weight}" fill="#000000">{esc}</text></svg>'
    )
    box = checks.ink_box(doc, brief.width, brief.height, fonts)
    return None if box is None else (0.0, 0.0, box[2] - box[0], box[3] - box[1])


def with_grid(source: str, brief: DiagramBrief, step: int = 100) -> str:
    """`source` with a coordinate grid over it (a line and the number every `step` pixels), for reading positions off a render."""
    root = parse(source)
    g = ET.SubElement(
        root, _q("g"), {"data-grid": "1", "stroke": "#ff00ff", "stroke-opacity": "0.45", "stroke-width": "1"}
    )
    for x in range(0, brief.width, step):
        ET.SubElement(g, _q("line"), {"x1": str(x), "y1": "0", "x2": str(x), "y2": str(brief.height)})
        t = ET.SubElement(
            g, _q("text"), {"x": str(x + 3), "y": "12", "font-size": "11", "fill": "#c000c0", "stroke": "none"}
        )
        t.text = str(x)
    for y in range(0, brief.height, step):
        ET.SubElement(g, _q("line"), {"x1": "0", "y1": str(y), "x2": str(brief.width), "y2": str(y)})
        if y:
            t = ET.SubElement(
                g, _q("text"), {"x": "3", "y": str(y - 3), "font-size": "11", "fill": "#c000c0", "stroke": "none"}
            )
            t.text = str(y)
    return dump(root)


# --- working with the tree: queries and edits by id, for the author's code ---


def find(
    source: str,
    *,
    tag: str | None = None,
    id: str | None = None,
    attr: str | None = None,
    value: str | None = None,
    under: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """The elements matching every given filter, in document order: `tag` (local name), `id` (a glob like `post_*`), `attr`
    present (and equal to `value` if given), inside the element with id `under`. Each as {id, tag, attrs, children, text}."""
    import fnmatch

    root = parse(source)
    scope = root
    if under:
        found = next((el for el in root.iter() if el.attrib.get("id") == under), None)
        if found is None:
            raise ValueError(f"There is no element with id {under!r}.")
        scope = found
    out: list[dict[str, Any]] = []
    for el in scope.iter():
        if el is scope and under is None:
            continue
        if tag and local(el.tag) != tag:
            continue
        if id and not fnmatch.fnmatchcase(el.attrib.get("id", ""), id):
            continue
        if attr and (attr not in el.attrib or (value is not None and el.attrib[attr] != value)):
            continue
        out.append(
            {
                "id": el.attrib.get("id", ""),
                "tag": local(el.tag),
                "attrs": {k: v[:80] for k, v in el.attrib.items()},
                "children": len(el),
                "text": "".join(el.itertext()).strip()[:60],
            }
        )
        if len(out) >= limit:
            break
    return out


def _node(root: ET.Element, element_id: str) -> ET.Element:
    found = next((el for el in root.iter() if el.attrib.get("id") == element_id), None)
    if found is None:
        raise ValueError(f"There is no element with id {element_id!r}.")
    return found


def set_attrs(source: str, element_id: str, attrs: dict[str, str | int | float | None]) -> str:
    """`source` with the attributes of the element `element_id` set (a value of None removes the attribute)."""
    root = parse(source)
    node = _node(root, element_id)
    for k, v in attrs.items():
        if k == "id":
            raise ValueError("An element's id is not changed here: redraw it with set_part.")
        if v is None:
            node.attrib.pop(k, None)
        else:
            node.set(k, f"{v:g}" if isinstance(v, float) else str(v))
    return dump(root)


def set_text(source: str, element_id: str, words: str) -> str:
    root = parse(source)
    node = _node(root, element_id)
    for child in list(node):
        node.remove(child)
    node.text = words
    return dump(root)


def translate(source: str, ids: Sequence[str], dx: float, dy: float) -> str:
    """`source` with every part of each element in `ids` moved by (dx, dy): a translate put in front of any transform it has,
    so it is right for every shape (a path, a polygon, a group) without rewriting coordinates."""
    root = parse(source)
    for element_id in ids:
        nodes = part_nodes(root, element_id)
        if not nodes:
            raise ValueError(f"There is no element with id {element_id!r}.")
        # A part inside a moved group moves with it; only the outermost nodes get the translate.
        inner = {id(d) for n in nodes for d in n.iter() if d is not n}
        for n in nodes:
            if id(n) in inner:
                continue
            existing = n.attrib.get("transform", "")
            n.set("transform", f"translate({dx:g} {dy:g}) {existing}".strip())
    return dump(root)


def recolour(source: str, mapping: dict[str, str], ids: Sequence[str] | None = None) -> str:
    """`source` with each colour in `mapping` (hex to hex, compared case-insensitively) replaced in fill, stroke, stop-color
    and style declarations, over the whole drawing or only inside the elements `ids`."""
    root = parse(source)
    want = {norm_colour(k): v for k, v in mapping.items()}
    scopes = [n for i in ids for n in part_nodes(root, i)] if ids is not None else [root]
    for scope in scopes:
        for el in scope.iter():
            for a in _COLOUR_ATTRS:
                v = el.attrib.get(a)
                if v and norm_colour(v) in want:
                    el.set(a, want[norm_colour(v)])
            style = el.attrib.get("style")
            if style:
                parts: list[str] = []
                for decl in style.split(";"):
                    if ":" in decl:
                        k, val = decl.split(":", 1)
                        if k.strip().lower() in _COLOUR_ATTRS and norm_colour(val.strip()) in want:
                            decl = f"{k.strip()}:{want[norm_colour(val.strip())]}"
                    parts.append(decl)
                el.set("style", ";".join(parts))
    return dump(root)
