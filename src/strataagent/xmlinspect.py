"""Looking into an XML artifact without reading all of it: five modes, each bounded, for the `InspectXml` tool.

A big SVG (or any XML) should not be read whole to answer a question about it. The modes go from cheap to complete:
`summary` (size, element count, root, namespaces, the common tags), `structure` (the element hierarchy, condensed: runs of
the same sibling collapse to `rect x12`, depth and line limits), `text` (a bounded excerpt of the raw XML with the offset to
continue from), `preview` (a rendered image where the XML is something that renders: SVG) and `validate` (does it parse, with
the position of the first error). Schema validation is not offered: the standard library has none and no XML schema library
is a dependency here, so `validate` says well-formed or not and nothing more.

Parsing refuses DOCTYPE and ENTITY declarations (entity expansion attacks) and caps the size."""

import io
import re
import xml.etree.ElementTree as ET
from collections import Counter
from typing import Any

MAX_XML_BYTES = 8 << 20
TEXT_DEFAULT = 4_000
TEXT_MAX = 16_000
STRUCTURE_LINES = 60
STRUCTURE_DEPTH = 4
_UNSAFE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_KEY_ATTRS = ("id", "name", "class", "type", "href", "d", "x", "y")


class XmlProblem(ValueError):
    """The text is not usable XML; the message says where and why."""


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse(data: bytes) -> ET.Element:
    if len(data) > MAX_XML_BYTES:
        raise XmlProblem(f"The XML is {len(data)} bytes; the most that is parsed is {MAX_XML_BYTES}.")
    if _UNSAFE.search(data):
        raise XmlProblem("DOCTYPE and ENTITY declarations are not parsed.")
    try:
        return ET.fromstring(data)  # noqa: S314 - DOCTYPE/ENTITY refused above
    except ET.ParseError as e:
        raise XmlProblem(_where(data, e)) from e


def _where(data: bytes, e: ET.ParseError) -> str:
    line, col = e.position
    lines = data.decode("utf-8", "replace").split("\n")
    shown = lines[line - 1] if 0 < line <= len(lines) else ""
    start = max(0, col - 40)
    return f"line {line}, column {col}: {str(e).split(':', 1)[0]}.\n    {shown[start : col + 40]}\n    {' ' * (col - start)}^"


def _namespaces(data: bytes) -> dict[str, str]:
    found: dict[str, str] = {}
    try:
        for _event, ns in ET.iterparse(io.BytesIO(data), events=("start-ns",)):  # noqa: S314
            prefix, uri = ns
            found[prefix or "(default)"] = uri
    except ET.ParseError:
        pass
    return found


def summary(data: bytes) -> dict[str, Any]:
    root = parse(data)
    count = 0
    depth = 0
    tags: Counter[str] = Counter()
    ids = 0
    stack: list[tuple[ET.Element, int]] = [(root, 1)]
    while stack:
        el, d = stack.pop()
        count += 1
        depth = max(depth, d)
        tags[local(el.tag)] += 1
        ids += "id" in el.attrib
        stack.extend((c, d + 1) for c in el)
    out: dict[str, Any] = {
        "bytes": len(data),
        "root": local(root.tag),
        "elements": count,
        "max_depth": depth,
        "elements_with_id": ids,
        "namespaces": _namespaces(data),
        "common_tags": dict(tags.most_common(10)),
    }
    if local(root.tag) == "svg":
        out["svg"] = {k: root.attrib[k] for k in ("width", "height", "viewBox") if k in root.attrib}
    return out


def _label(el: ET.Element) -> str:
    attrs = [f'{k}="{el.attrib[k][:30]}"' for k in _KEY_ATTRS if k in el.attrib][:3]
    return " ".join([local(el.tag), *attrs])


def structure(
    data: bytes, *, depth: int = STRUCTURE_DEPTH, max_lines: int = STRUCTURE_LINES, under: str | None = None
) -> str:
    """The element hierarchy: tag and a few key attributes per element, identical sibling runs collapsed, bounded by depth
    and lines. `under` starts at the element with that id."""
    root = parse(data)
    start = root
    if under:
        found = next((el for el in root.iter() if el.attrib.get("id") == under), None)
        if found is None:
            raise XmlProblem(f"There is no element with id {under!r}.")
        start = found
    lines: list[str] = []
    cut = False

    def walk(el: ET.Element, d: int) -> None:
        nonlocal cut
        if len(lines) >= max_lines:
            cut = True
            return
        kids = list(el)
        lines.append("  " * d + _label(el) + (f"  [{len(kids)} children]" if kids and d >= depth else ""))
        if d >= depth:
            return
        i = 0
        while i < len(kids):
            k = kids[i]
            run = 1
            while (
                i + run < len(kids)
                and local(kids[i + run].tag) == local(k.tag)
                and not k.attrib.get("id")
                and not kids[i + run].attrib.get("id")
                and len(k) == 0
                and len(kids[i + run]) == 0
            ):
                run += 1
            if run > 2:
                lines.append("  " * (d + 1) + f"{local(k.tag)} x{run}")
                i += run
                continue
            walk(k, d + 1)
            i += 1

    walk(start, 0)
    if cut:
        lines.append("... (more; raise max_lines, lower depth, or pass `under` an element id)")
    return "\n".join(lines)


def text(data: bytes, *, start: int = 0, length: int = TEXT_DEFAULT) -> dict[str, Any]:
    """A bounded excerpt of the raw text, with the offset to continue from."""
    body = data.decode("utf-8", "replace")
    length = max(1, min(length, TEXT_MAX))
    start = max(0, min(start, len(body)))
    chunk = body[start : start + length]
    end = start + len(chunk)
    return {
        "start": start,
        "end": end,
        "total_chars": len(body),
        "text": chunk,
        "next_start": end if end < len(body) else None,
    }


def validate(data: bytes) -> dict[str, Any]:
    try:
        parse(data)
    except XmlProblem as e:
        return {"well_formed": False, "error": str(e)}
    return {"well_formed": True, "schema": "not checked (no schema validator is available)"}
