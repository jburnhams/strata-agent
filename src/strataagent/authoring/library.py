"""Etch's approved pictures, for an author to find, look at and place instead of drawing again.

The author never handles a picture's source: `insert_picture` puts it into the drawing by its handle and box, so placing
one costs a call and not thousands of characters. An approved picture's drawing never changes, so replaying a run's
`insert_picture` puts in the same source."""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, cast

from strata_python.svg.guard import SvgValidationError, validate_and_measure_svg

from strataagent import artifacts, settings
from strataagent.authoring.kind import Kind, ToolBinding
from strataagent.authoring.session import Session
from strataagent.diagrams import svgsource
from strataagent.tools import ToolContext, ToolResult, ToolSpec

MAX_NAMES = 12
PER_NAME = 4
# Looks that sit well in a child's picture, best first. `lucide` is outline icons and is never offered.
LOOKS = ("child-vivid", "noto", "educational", "official")

_SLOT = re.compile(r'<svg\b(?P<attrs>[^<>]*?\bdata-picture="#?(?P<id>\d+)"[^<>]*?)\s*(?:/>|>\s*</svg>)')
_URL_ID = re.compile(r"url\((['\"]?)#([^)'\"]+)\1\)")
_ROOT_ONLY = ("x", "y", "width", "height", "viewBox", "id", "version")


def _get(path: str) -> bytes:
    url = settings.etch_url() + path
    try:
        with urllib.request.urlopen(url, timeout=20) as got:  # noqa: S310 - the configured Etch service
            return got.read()
    except urllib.error.HTTPError as e:
        raise ValueError(f"Etch has no such picture ({e.code}).") from e
    except OSError as e:
        raise ValueError(f"Etch could not be asked: {e}") from e


def _approved(picture_id: int) -> dict[str, Any]:
    detail = cast("dict[str, Any]", json.loads(_get(f"/api/pictures/{picture_id}")))
    if detail.get("status") != "approved":
        raise ValueError(f"Picture #{picture_id} is not approved, so it cannot be used.")
    return detail


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def _inside(source: str, prefix: str) -> tuple[str, dict[str, str], str]:
    """A picture's viewBox, what its root paints, and its children with ids of our own (two placements never clash)."""
    try:
        validate_and_measure_svg(source, pure_vector=True)
    except SvgValidationError as e:
        raise ValueError(f"It cannot be placed: {e}") from e
    root = ET.fromstring(source)  # noqa: S314 - validated just above
    view = root.get("viewBox") or "0 0 {} {}".format(
        *(root.get(k, "0").removesuffix("px") for k in ("width", "height"))
    )
    ids = {el.get("id"): f"{prefix}{n}" for n, el in enumerate(e for e in root.iter() if e.get("id"))}
    for el in root.iter():
        el.tag = _local(el.tag)
        if el.tag not in svgsource.ALLOWED:
            raise ValueError(f"It cannot be placed: it uses <{el.tag}>.")
        attributes = {_local(k): v for k, v in el.attrib.items()}
        el.attrib.clear()
        for name, value in attributes.items():
            if name == "id":
                value = ids[value]
            elif name == "href" and value.strip().lstrip("#") in ids:
                value = "#" + ids[value.strip().lstrip("#")]
            el.set(name, _URL_ID.sub(lambda m: f"url(#{ids.get(m[2], m[2])})", value))
    paint = {k: v for k, v in root.attrib.items() if k not in _ROOT_ONLY}
    return view, paint, "".join(ET.tostring(child, encoding="unicode") for child in root)


def expand_svg(svg: str) -> str:
    """`svg` with each empty `<svg data-picture="#n" .../>` filled with that picture; the rest of the text is untouched."""
    count = svg.count("data-picture=")
    if not count:
        return svg
    start = len(re.findall(r'\bid="pic\d+_', svg))  # filled earlier in this document: do not reuse their ids

    def fill(m: re.Match[str]) -> str:
        nonlocal start
        attrs = m["attrs"].rstrip()
        if missing := [a for a in ("x", "y", "width", "height") if not re.search(rf'(?<![-\w]){a}="', attrs)]:
            raise ValueError(f"The placed picture #{m['id']} needs {', '.join(missing)}.")
        picture_id = int(m["id"])
        _approved(picture_id)
        start += 1
        view, paint, inner = _inside(_get(f"/api/pictures/{picture_id}/svg").decode(), f"pic{picture_id}_{start}_")
        extra = "" if "viewBox=" in attrs else f' viewBox="{view}"'
        extra += "".join(f' {k}="{v}"' for k, v in paint.items() if not re.search(rf"(?<![-\w]){k}=", attrs))
        return f"<svg{attrs}{extra}>{inner}</svg>"

    return _SLOT.sub(fill, svg)


def carry(old: Any, new: Any) -> Any:
    """The `Kind.carry` of a kind that places pictures: a rewrite that leaves a placed picture's element empty keeps the
    picture there, so the author need not insert it again."""
    before = str(cast("Mapping[str, Any]", old).get("svg", ""))
    after = str(cast("Mapping[str, Any]", new).get("svg", ""))
    if "data-picture" not in before:
        return new
    try:
        root = svgsource.parse(after)
        placed = {
            el.get("id"): list(el)
            for el in svgsource.parse(before).iter()
            if el.get("id") and len(el) and all("data-picture" in c.attrib for c in el)
        }
    except ValueError:
        return new  # the code checks say what is wrong with it
    kept = False
    for el in root.iter():
        if _local(el.tag) == "g" and not len(el) and (pictures := placed.get(el.get("id"))):
            el.extend(pictures)
            kept = True
    return {"svg": svgsource.dump(root)} if kept else new


def _search(name: str) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode({"q": name, "status": "approved", "limit": 40})
    items = cast("list[dict[str, Any]]", json.loads(_get(f"/api/pictures?{query}"))["items"])
    usable = [p for p in items if p["look"] in LOOKS]
    # The thing named exactly comes before things that only mention it ("umbrella" before "beach with umbrella").
    usable.sort(key=lambda p: (str(p["name"]).lower() != name, LOOKS.index(p["look"]), len(str(p["name"]))))
    return [
        {"picture": f"#{p['id']}", "name": p["name"], "look": p["look"], "tags": p["picture_tags"]}
        for p in usable[:PER_NAME]
    ]


def insert(svg: str, picture: str, into: str, box: Mapping[str, Any]) -> str:
    """`svg` with the picture as the only content of the element `into` (a new group, on top, when there is none)."""
    handle = picture.strip().lstrip("#")
    if not handle.isdigit():
        raise ValueError('Pass `picture`, a handle from find_pictures such as "#12".')
    if not svgsource.ID.match(into):
        raise ValueError("Pass `into`, the id of the element the picture is (letters, digits, '_' and '-').")
    numbers: dict[str, str] = {}
    for name in ("x", "y", "width", "height"):
        value = box.get(name)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"Pass `{name}` as a number.")
        numbers[name] = f"{value:g}"
    root = svgsource.parse(svg)
    slot = next((el for el in root.iter() if el.get("id") == into), None)
    if slot is None:
        slot = ET.SubElement(root, f"{{{svgsource.SVG_NS}}}g", {"id": into})
    if _local(slot.tag) != "g" or (len(slot) and not all("data-picture" in c.attrib for c in slot)):
        raise ValueError(f"{into} already holds a drawing: insert into an empty <g> or a new id.")
    for child in list(slot):
        slot.remove(child)
    ET.SubElement(slot, f"{{{svgsource.SVG_NS}}}svg", {"data-picture": f"#{handle}", **numbers})
    return expand_svg(svgsource.dump(root))


def tools(sess: Session) -> list[ToolSpec | ToolBinding]:
    def place(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        del ctx
        if sess.artifact is None:
            return ToolResult(text="Error: `write` your drawing first.", is_error=True)
        svg = str(cast("Mapping[str, Any]", sess.artifact).get("svg", ""))
        try:
            after = insert(svg, str(args.get("picture") or ""), str(args.get("into") or ""), args)
        except (ValueError, KeyError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        sess.set_artifact({"svg": after}, dict(args), produced_by="insert_picture")
        sess.record_if_passed()
        return ToolResult(text=json.dumps({"code_problems": [f"{w}: {m}" for w, m in sess.problems()]}))

    def find(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        del ctx
        raw = args.get("names")
        names = [str(n).strip().lower() for n in cast("list[Any]", raw)] if isinstance(raw, list) else []
        if not (names := [n for n in names if n][:MAX_NAMES]):
            return ToolResult(text="Error: pass `names`, a list of plain names of things.", is_error=True)
        try:
            return ToolResult(text=json.dumps({name: _search(name) for name in names}))
        except (ValueError, KeyError) as e:
            return ToolResult(text=f"Error: {e}", is_error=True)

    def look_at(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        handle = str(args.get("picture") or "").strip().lstrip("#")
        if not handle.isdigit():
            return ToolResult(text='Error: pass `picture`, a handle from find_pictures such as "#12".', is_error=True)
        try:
            detail = _approved(int(handle))
            if args.get("svg") is True:
                source = _get(f"/api/pictures/{handle}/svg").decode()
                return ToolResult(text=f"#{handle}, {detail.get('name')}:\n{source}")
            png = _get(f"/api/pictures/{handle}/png?size=256")
        except ValueError as e:
            return ToolResult(text=f"Error: {e}", is_error=True)
        ref = artifacts.store_bytes(
            ctx.session, png, kind="reference_picture", media_type="image/png", produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )  # fmt: skip
        return ToolResult(text=f"#{handle}, {detail.get('name')}: artifact://{ref.sha256}", image_refs=[ref.sha256])

    return [
        ToolSpec(
            name="find_pictures",
            description="Search the library of approved pictures, several things in one call. Gives each one's handle.",
            parameters={
                "type": "object",
                "properties": {"names": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_NAMES}},
                "required": ["names"],
            },
            handler=find,
            read_only=True,
        ),
        ToolSpec(
            name="get_picture",
            description="See one library picture; with `svg` true, read its source instead.",
            parameters={
                "type": "object",
                "properties": {"picture": {"type": "string"}, "svg": {"type": "boolean"}},
                "required": ["picture"],
            },
            handler=look_at,
            read_only=True,
        ),
        ToolBinding(
            ToolSpec(
                name="insert_picture",
                description="Put a library picture into your drawing, in the box given. Answers the code problems left.",
                parameters={
                    "type": "object",
                    "properties": {
                        "picture": {"type": "string"},
                        "into": {"type": "string", "description": "The id of the element this picture is."},
                        **{k: {"type": "number"} for k in ("x", "y", "width", "height")},
                    },
                    "required": ["picture", "into", "x", "y", "width", "height"],
                },
                handler=place,
                read_only=False,
            ),
            replay=True,
        ),
    ]


# What a kind that offers these tools tells its author.
GUIDANCE = """
The brief names library pictures (approved drawings, as "library picture #12") that this one must match: use each of
those, and draw everything else yourself. `find_pictures` searches the library by name. To use a picture, `write` your
drawing with an empty <g id="..."/> where it belongs (document order is painting order), then `insert_picture` into that
id with its box. You never handle its XML; it keeps its own colours. Insert again with the same id to move or resize it;
another `write` keeps it where it is as long as its <g id="..."/> is still there, empty. Judge the code problems once your pictures are in. `get_picture`
shows one, or its source."""


# How a brief asks for the library: it names the picture to match, as "library picture #12".
_ASKED = re.compile(r"\blibrary picture #\d+", re.IGNORECASE)


def asked(brief: Mapping[str, Any]) -> bool:
    return bool(_ASKED.search(json.dumps(brief, default=str)))


def with_library(kind: Kind, *, name: str) -> Kind:
    """`kind` with the library tools and what its author is told about them."""
    return replace(kind, name=name, system_prompt=kind.system_prompt + GUIDANCE, extra_tools=tools, carry=carry)
