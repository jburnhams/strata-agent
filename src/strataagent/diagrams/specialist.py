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
MAX_XML = 6000  # what is handed back to the author: more than this is too much to read and place
_COLOUR_ATTRS = ("fill", "stroke", "stop-color")
_DROP = {"text", "tspan", "script", "style", "image", "foreignObject", "title", "desc", "metadata"}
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


def _clean(el: ET.Element, brief: DiagramBrief, prefix: str, counter: list[int]) -> None:
    for child in list(el):
        if _local(child.tag) in _DROP:
            el.remove(child)
    for child in el:
        _clean(child, brief, prefix, counter)
    for attr in _COLOUR_ATTRS:
        if attr in el.attrib:
            el.attrib[attr] = _snap(el.attrib[attr], brief)
    style = el.attrib.pop("style", "")
    for part in filter(None, (s.strip() for s in style.split(";"))):
        key, _, val = part.partition(":")
        if key.strip() in _COLOUR_ATTRS:
            el.attrib[key.strip()] = _snap(val, brief)
        elif key.strip() in {
            "stroke-width",
            "opacity",
            "fill-opacity",
            "stroke-opacity",
            "stroke-linecap",
            "stroke-linejoin",
        }:
            el.attrib[key.strip()] = val.strip()
    if (
        _local(el.tag) in {"path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}
        and "fill" not in el.attrib
    ):
        # an SVG without a fill paints black: the model meant the shape to be solid, in the ink
        el.attrib["fill"] = _snap("#000000", brief)
    el.attrib.pop("class", None)
    el.attrib.pop("id", None)
    if _local(el.tag) in {"path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}:
        counter[0] += 1
        el.attrib["id"] = f"{prefix}__{counter[0]}"


def fit(svg: str, element_id: str, box: tuple[float, float, float, float], brief: DiagramBrief) -> tuple[str, int]:
    """(xml, shapes): the model's drawing as one group `<g id=element_id>` scaled and centred into `box` (x, y, width, height), its
    colours the brief's, its text and anything active dropped, its shapes given ids `<id>__1`, `<id>__2`... Raises ValueError saying
    what cannot be used."""
    try:
        root = ET.fromstring(svg)  # noqa: S314 - the runtime refused a DOCTYPE or ENTITY before handing this over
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
    counter = [0]
    _clean(group, brief, element_id, counter)
    if counter[0] == 0:
        raise ValueError("the specialist drew no shapes.")
    group.attrib["id"] = element_id
    group.attrib["transform"] = f"translate({tx:.2f} {ty:.2f}) scale({scale:.4f})"
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    out = ET.tostring(group, encoding="unicode")
    out = re.sub(r' xmlns(?::\w+)?="[^"]*"', "", out)
    return out, counter[0]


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


def runner() -> Callable[..., dict[str, Any]]:
    """The strata-models job runner (a function so tests can replace it)."""
    from strata_python.clients import models

    return cast("Callable[..., dict[str, Any]]", models.run)
