"""A specialist text-to-SVG model as a drawing aid: the author asks for one element, gets it back ready to place.

strata-models serves specialist SVG generators under the role `svg-draw` (SVGThinker, IntroSVG, SVGen, ...). They draw icons and
simple illustrations well and whole labelled diagrams badly, so they are offered as a tool for single elements ("a red barn with a
hay door"), never for the diagram: the author asks for a part, gets an SVG group that already fits the box it named, whose colours
are the brief's palette and whose id is the brief element's, and places it with `set_part` like any part it wrote itself.

The tool does not change the drawing (a model's answer cannot be replayed, but the `set_part` call that places it can), and it is
lenient where the intent is clear: colours off the palette snap to the nearest palette colour, text the model wrote is dropped (the
brief's labels are the author's to draw), sizes and positions are fitted to the box. What cannot be repaired is refused in words."""

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from typing import Any, cast

from strataagent.diagrams import looks
from strataagent.diagrams.brief import HEX, DiagramBrief, norm_colour

APP = "strata-agent"
ROLE = "svg-draw"
SVG = "{http://www.w3.org/2000/svg}"
DRAFT_ID = (
    "draft"  # the id of a whole-picture draft (a start for the author, or the specialist's own entry in a comparison)
)
MAX_XML = 6000  # what is handed back to the author: more than this is too much to read and place
_COLOUR_ATTRS = ("fill", "stroke", "stop-color")
_UNSAFE_XML = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_NUM = r"-?\d+(?:\.\d+)?"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _snap(value: str, brief: DiagramBrief) -> str:
    """A colour as the palette has it: `none` and references stay; a hex is the nearest palette colour, a named colour or an rgb()
    that cannot be read is the palette's ink."""
    v = value.strip()
    if v.lower() in {"none", "transparent", "currentcolor"} or v.startswith("url("):
        return "none" if v.lower() in {"none", "transparent"} else v
    if not brief.palette:
        return v
    if HEX.match(v):
        if norm_colour(v) in brief.palette_values():
            return norm_colour(v)
        return looks.nearest(v, brief.palette)[1]
    rgb = re.fullmatch(rf"rgb\(\s*({_NUM})[ ,]+({_NUM})[ ,]+({_NUM})\s*\)", v)
    if rgb:
        r, g, b = (min(255, max(0, round(float(x)))) for x in rgb.groups())
        return looks.nearest(f"#{r:02x}{g:02x}{b:02x}", brief.palette)[1]
    return brief.palette.get("ink") or next(iter(brief.palette.values()))


def _view(root: ET.Element) -> tuple[float, float, float, float]:
    box = re.findall(_NUM, root.attrib.get("viewBox", ""))
    if len(box) == 4:
        x, y, w, h = (float(n) for n in box)
        if w > 0 and h > 0:
            return x, y, w, h
    w = float((re.findall(_NUM, root.attrib.get("width", "")) or ["100"])[0])
    h = float((re.findall(_NUM, root.attrib.get("height", "")) or ["100"])[0])
    return 0.0, 0.0, max(w, 1.0), max(h, 1.0)


_TAGS = {
    "g", "defs", "path", "rect", "circle", "ellipse", "polygon", "polyline", "line",
    "linearGradient", "radialGradient", "stop", "clipPath", "use",
}  # fmt: skip
_SHAPES = {"path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}
_ATTRS = {
    "id", "d", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "width", "height", "points", "transform", "offset",
    "fx", "fy", "gradientUnits", "gradientTransform", "clipPathUnits", "spreadMethod", "clip-path", "clip-rule", "fill-rule",
    "opacity", "fill-opacity", "stroke-opacity", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit",
    "stroke-dasharray", "stroke-dashoffset", "stop-opacity", *_COLOUR_ATTRS,
}  # fmt: skip
_LOCAL = re.compile(r"url\(\s*#([^)\s]+)\s*\)")


def _drop_unsafe(el: ET.Element) -> None:
    """Keep only drawing elements and the attributes that draw: anything else (event handlers, links outside the picture, scripts,
    text, styles, titles) goes, so what is placed in the drawing is geometry and paint and nothing active."""
    for child in list(el):
        if _local(child.tag) == "a":  # a link wrapper: what it wraps is drawing, the link is not
            at = list(el).index(child)
            el.remove(child)
            for k, inner in enumerate(list(child)):
                el.insert(at + k, inner)
    for child in list(el):
        if _local(child.tag) not in _TAGS:
            el.remove(child)
    for child in el:
        _drop_unsafe(child)
    for attr in list(el.attrib):
        name = _local(attr)
        if name == "href" and el.attrib[attr].startswith("#") and _local(el.tag) == "use":
            el.attrib["href"] = el.attrib.pop(attr)  # a reference inside the picture stays
        elif attr not in _ATTRS and name != "style":
            del el.attrib[attr]
    if _local(el.tag) == "use" and not el.attrib.get("href", "").startswith("#"):
        el.attrib["_gone"] = "1"


def _prune(el: ET.Element) -> None:
    for child in list(el):
        if child.attrib.pop("_gone", None):
            el.remove(child)
        else:
            _prune(child)


def _rename(root: ET.Element, prefix: str) -> int:
    """Every element's id is made from the brief element's (`hen__1`, `hen__d1`...), and the references to them (url(#id), href="#id")
    follow, so a gradient or a use still finds its target; a reference to an id the picture does not have is dropped. Returns the
    number of shapes."""
    names: dict[str, str] = {}
    shapes = 0
    defs = 0
    for el in root.iter():
        if _local(el.tag) in _SHAPES:
            shapes += 1
            new = f"{prefix}__{shapes}"
        else:
            defs += 1
            new = f"{prefix}__d{defs}"
        old = el.attrib.pop("id", None)
        if old is not None:
            names[old] = new
        if _local(el.tag) in _SHAPES or old is not None:
            el.attrib["id"] = new
    for el in root.iter():
        for attr, value in list(el.attrib.items()):
            if attr == "href":
                target = names.get(value[1:])
                if target is None:
                    del el.attrib[attr]
                else:
                    el.attrib[attr] = "#" + target
            elif "url(" in value:
                missing = [m for m in _LOCAL.findall(value) if m not in names]
                if missing:
                    del el.attrib[
                        attr
                    ]  # a paint or clip that points nowhere would leave the part unpainted: take the default
                else:
                    el.attrib[attr] = _LOCAL.sub(lambda m: f"url(#{names[m.group(1)]})", value)
    return shapes


def _clean(el: ET.Element, brief: DiagramBrief) -> None:
    for child in el:
        _clean(child, brief)
    style = el.attrib.pop("style", "")
    for part in filter(None, (s.strip() for s in style.split(";"))):
        key, _, val = part.partition(":")
        if key.strip() in _ATTRS:
            el.attrib[key.strip()] = val.strip()
    for attr in _COLOUR_ATTRS:
        if attr in el.attrib:
            el.attrib[attr] = _snap(el.attrib[attr], brief)
    if _local(el.tag) in _SHAPES and "fill" not in el.attrib and not el.attrib.get("clip-path", "").startswith("url("):
        # an SVG without a fill paints black: the model meant the shape to be solid, in the ink
        el.attrib["fill"] = _snap("#000000", brief)


def fit(svg: str, element_id: str, box: tuple[float, float, float, float], brief: DiagramBrief) -> tuple[str, int]:
    """(xml, shapes): the model's drawing as one group `<g id=element_id>` scaled and centred into `box` (x, y, width, height), its
    colours the brief's, its text and anything active dropped, its shapes given ids `<id>__1`, `<id>__2`... Raises ValueError saying
    what cannot be used."""
    if _UNSAFE_XML.search(svg):
        raise ValueError("the specialist's drawing holds a DOCTYPE or ENTITY declaration, which is not allowed.")
    try:
        root = ET.fromstring(svg)  # noqa: S314 - DOCTYPE and ENTITY are refused just above
    except ET.ParseError as e:
        raise ValueError(f"the specialist's drawing is not well-formed XML ({e}).") from e
    vx, vy, vw, vh = _view(root)
    bx, by, bw, bh = box
    if bw <= 0 or bh <= 0:
        raise ValueError("the box needs a positive width and height.")
    scale = min(bw / vw, bh / vh)
    tx = bx + (bw - vw * scale) / 2 - vx * scale
    ty = by + (bh - vh * scale) / 2 - vy * scale
    group = ET.Element("g")
    for child in list(root):
        group.append(child)
    _drop_unsafe(group)
    _prune(group)
    _clean(group, brief)
    shapes = _rename(group, element_id)
    if shapes == 0:
        raise ValueError("the specialist drew no shapes.")
    group.attrib["id"] = element_id
    group.attrib["transform"] = f"translate({tx:.2f} {ty:.2f}) scale({scale:.4f})"
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    out = ET.tostring(group, encoding="unicode")
    out = re.sub(r' xmlns(?::\w+)?="[^"]*"', "", out)
    return out, shapes


def ask(
    what: str,
    *,
    model: str | None,
    run: Callable[..., dict[str, Any]],
    size: tuple[int, int] = (512, 512),
) -> dict[str, Any]:
    """One drawing from strata-models (`run` is `strata_python.clients.models.run`, or a fake)."""
    params: dict[str, Any] = {"prompt": what, "width": size[0], "height": size[1]}
    return run(ROLE, params, APP, priority="high", model=model, timeout=900)


def brief_prompt(brief: DiagramBrief) -> str:
    """The brief as words for a text-to-SVG model asked to draw the whole picture: what it is and what is in it. No labels (the
    specialists draw text badly, and the brief's labels are checked on the finished drawing, not on theirs), no sizes."""
    parts = [brief.title.strip().rstrip(".") + "."]
    parts += [f"{e.what.strip().rstrip('.')}." for e in brief.elements]
    if brief.look:
        parts.append(looks.resolve(brief.look).summary)
    return " ".join(parts)


def draft(brief: DiagramBrief, *, model: str | None, run: Callable[..., dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    """(xml, answer): the specialist's drawing of the whole brief as one group `<g id="draft">` fitted to the canvas, in the brief's
    colours. Raises ValueError (what cannot be used) or RuntimeError/TimeoutError (the service)."""
    got = ask(brief_prompt(brief), model=model, run=run, size=(brief.width, brief.height))
    xml, _shapes = fit(str(got.get("svg") or ""), DRAFT_ID, (0.0, 0.0, float(brief.width), float(brief.height)), brief)
    return xml, got


def runner() -> Callable[..., dict[str, Any]]:
    """The strata-models job runner (a function so tests can replace it)."""
    from strata_python.clients import models

    return cast("Callable[..., dict[str, Any]]", models.run)
