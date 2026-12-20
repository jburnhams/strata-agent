"""Looking into an XML artifact without reading all of it: five modes, each bounded, for the `InspectXml` tool.

A big SVG (or any XML) should not be read whole to answer a question about it. The modes go from cheap to complete:
`summary` (size, element count, root, namespaces, the common tags), `structure` (the element hierarchy, condensed: runs of
the same sibling collapse to `rect x12`, depth and line limits), `text` (a bounded excerpt of the raw XML with the offset to
continue from), `preview` (a rendered image where the XML is something that renders: SVG) and `validate` (does it parse, with
the position of the first error; with an XSD artifact given as `schema`, also does it conform, by `xmlschema`, with the path
and reason of the first 10 violations). The schema is read from an artifact, parsed with every import and include refused
(`allow="none"`: a schema that needs another file or a URL cannot be used, and nothing is fetched).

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
    name = el.attrib.get("id")
    return local(el.tag) + (f' [id="{name[:40]}"]' if name else "")


def structure(
    data: bytes, *, depth: int = STRUCTURE_DEPTH, max_lines: int = STRUCTURE_LINES, under: str | None = None
) -> str:
    """The element hierarchy as a tree. An element with an id is listed on its own as `tag [id="x"]`; elements without one
    that share a tag are one line, `tag × N` (a lone one with children is just `tag`; the children of the first are shown beneath).
    Bounded by `depth` and `max_lines`; `under` starts at the element with that id. For example::

        svg
        ├── defs
        │   └── linearGradient × 3
        ├── g [id="background"]
        │   └── rect × 1
        └── g [id="grid"]
            └── circle × 2500
    """
    root = parse(data)
    start = root
    if under:
        found = next((el for el in root.iter() if el.attrib.get("id") == under), None)
        if found is None:
            raise XmlProblem(f"There is no element with id {under!r}.")
        start = found
    lines: list[str] = [_label(start)]
    cut = False

    def entries(el: ET.Element) -> list[tuple[str, ET.Element]]:
        """The lines under `el`: each element with an id, and each tag's id-less elements grouped, in first-seen order."""
        order: list[str | ET.Element] = []
        groups: dict[str, list[ET.Element]] = {}
        for k in el:
            if k.attrib.get("id"):
                order.append(k)
            else:
                tag = local(k.tag)
                if tag not in groups:
                    groups[tag] = []
                    order.append(tag)
                groups[tag].append(k)
        out: list[tuple[str, ET.Element]] = []
        for item in order:
            if isinstance(item, str):
                members = groups[item]
                single_parent = (
                    len(members) == 1 and len(members[0]) > 0
                )  # a lone element with children is just its tag
                out.append((item if single_parent else f"{item} × {len(members)}", members[0]))
            else:
                out.append((_label(item), item))
        return out

    def walk(el: ET.Element, prefix: str, level: int) -> None:
        nonlocal cut
        if level >= depth:
            return
        items = entries(el)
        for i, (label, child) in enumerate(items):
            if len(lines) >= max_lines:
                cut = True
                return
            last = i == len(items) - 1
            lines.append(prefix + ("└── " if last else "├── ") + label)
            walk(child, prefix + ("    " if last else "│   "), level + 1)

    walk(start, "", 0)
    if cut:
        lines.append("... (more: raise max_lines, lower depth, or pass `under` an element id)")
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


MAX_SCHEMA_ERRORS = 10


def validate(data: bytes, schema: bytes | None = None) -> dict[str, Any]:
    """Well-formed or the first error's position; with an XSD (`schema`), also whether it conforms."""
    try:
        parse(data)
    except XmlProblem as e:
        return {"well_formed": False, "error": str(e)}
    if schema is None:
        return {"well_formed": True, "schema": "not checked (pass `schema`, an XSD artifact, to check conformance)"}
    import xmlschema

    if _UNSAFE.search(schema):
        raise XmlProblem("The schema has a DOCTYPE or ENTITY declaration, which is refused.")
    try:
        xsd = xmlschema.XMLSchema(schema.decode("utf-8", "replace"), allow="none")
    except Exception as e:  # xmlschema raises many kinds for a schema it cannot use
        raise XmlProblem(f"The schema cannot be used: {str(e).strip().splitlines()[0][:300]}") from e
    errors: list[dict[str, str]] = []
    total = 0
    for err in xsd.iter_errors(data.decode("utf-8", "replace")):
        total += 1
        if len(errors) < MAX_SCHEMA_ERRORS:
            errors.append(
                {"path": str(getattr(err, "path", "") or ""), "reason": str(err.reason or err.message).strip()[:300]}
            )
    return {"well_formed": True, "conforms": total == 0, "violations": total, "errors": errors}
