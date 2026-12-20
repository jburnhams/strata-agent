"""Code mode for diagrams: the author writes a short Python script that prints SVG, for the parts that repeat or are computed.

Fifty fence posts, a row of windows, a ring of petals and a staircase are loops, not fifty hand-written elements. The
script runs in the generic sandbox (`strataagent.sandbox`: Monty by default, a subprocess as fallback, swappable) after
the helper kit below, and prints **top-level elements, each with an id** (`emit(...)`), which go through exactly the path
a hand-written part does (`svgsource.set_parts`, then the brief's refusals), so nothing a script prints is trusted more
than text the author typed. The kit is seeded (`random`), so a ledger replay re-runs a script to the same text and checks
the digest. Only the kit and what is done with the output are diagram-specific."""

from strataagent import sandbox

KIT = '''
"""svg helpers for a diagram script. Every function returns a string of SVG; `emit(...)` prints the top-level parts."""
import math, random

random.seed(7)
_ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}


def esc(s):
    return "".join(_ESC.get(c, c) for c in str(s))


def n(v):
    """A number as short text (no trailing zeros)."""
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError("not a finite number")
        return ("%.2f" % v).rstrip("0").rstrip(".")
    return str(v)


def el(tag, *children, **attrs):
    """<tag a=".." ...>children</tag>. Underscores in names become hyphens (stroke_width -> stroke-width); `id_` -> id."""
    parts = []
    for k, v in attrs.items():
        if v is None:
            continue
        parts.append('%s="%s"' % (k.rstrip("_").replace("_", "-"), esc(n(v))))
    head = " ".join([tag] + parts)
    inner = "".join(str(c) for c in children)
    return "<%s>%s</%s>" % (head, inner, tag) if inner else "<%s/>" % head


def g(id, *children, **attrs):
    return el("g", *children, id=id, **attrs)


def rect(x, y, w, h, **a):
    return el("rect", x=x, y=y, width=w, height=h, **a)


def circle(cx, cy, r, **a):
    return el("circle", cx=cx, cy=cy, r=r, **a)


def ellipse(cx, cy, rx, ry, **a):
    return el("ellipse", cx=cx, cy=cy, rx=rx, ry=ry, **a)


def line(x1, y1, x2, y2, **a):
    return el("line", x1=x1, y1=y1, x2=x2, y2=y2, **a)


def polygon(points, **a):
    return el("polygon", points=" ".join("%s,%s" % (n(x), n(y)) for x, y in points), **a)


def path(d, **a):
    return el("path", d=d, **a)


def text(x, y, words, size=16, anchor="start", **a):
    return el("text", esc(words), x=x, y=y, font_size=size, text_anchor=anchor, **a)


def regular_polygon(cx, cy, r, sides, rotate=-90, **a):
    pts = [(cx + r * math.cos(math.radians(rotate + 360 * i / sides)), cy + r * math.sin(math.radians(rotate + 360 * i / sides))) for i in range(sides)]
    return polygon(pts, **a)


def star(cx, cy, outer, inner, points=5, rotate=-90, **a):
    pts = []
    for i in range(points * 2):
        r = outer if i % 2 == 0 else inner
        t = math.radians(rotate + 180 * i / points)
        pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    return polygon(pts, **a)


def rotated(shape, angle, cx, cy):
    """`shape` (a string) inside a <g> rotated by `angle` degrees about (cx, cy)."""
    return el("g", shape, transform="rotate(%s %s %s)" % (n(angle), n(cx), n(cy)))


def ring(count, cx, cy, radius, make, start=0.0):
    """`count` shapes around a circle; `make(x, y, angle_degrees, i)` returns each one's SVG."""
    return [make(cx + radius * math.cos(math.radians(start + 360 * i / count)), cy + radius * math.sin(math.radians(start + 360 * i / count)), start + 360 * i / count, i) for i in range(count)]


def row(count, x, y, step, make):
    """`count` shapes in a row, `step` apart; `make(x, y, i)`."""
    return [make(x + i * step, y, i) for i in range(count)]


def grid(cols, rows, x, y, dx, dy, make):
    """cols x rows shapes; `make(x, y, col, row)`."""
    return [make(x + c * dx, y + r * dy, c, r) for r in range(rows) for c in range(cols)]


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    """Blend two #rrggbb colours."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(lerp(p, q, t)) for p, q in zip(a, b))


def emit(*parts):
    """Send top-level parts (strings or lists of strings) to the drawing. Each needs an id."""
    for p in parts:
        for s in (p if isinstance(p, (list, tuple)) else [p]):
            print("\\x1eSVG\\x1e" + str(s).replace("\\n", " "))
'''


_DOCS_BASE = """Python session for this drawing. emit(*parts) sends top-level SVG parts (strings, or lists of strings) to the drawing, each
with an id, exactly as set_part would; what you only print comes back to you as output and changes nothing. esc(text) escapes
text for SVG and n(number) writes a number short. A call that fails changes neither the session nor the drawing. Define your own
helpers once and reuse them in later calls. `random` is seeded (7), so a rebuilt run draws the same.
Example: emit('<g id="fence">' + ''.join(f'<rect x="{20 + i * 24}" y="100" width="10" height="50" fill="#a07040"/>' for i in range(8)) + '</g>')"""

_DOCS_SHAPES = """Helpers are already defined (functions that return SVG text; attributes are keyword arguments, and stroke_width becomes
stroke-width, a trailing underscore is dropped): el(tag, *children, **attrs), g(id, *children, **attrs), rect(x, y, w, h),
circle(cx, cy, r), ellipse(cx, cy, rx, ry), line(x1, y1, x2, y2), polygon(points), path(d), text(x, y, words, size=16, anchor='start'),
regular_polygon(cx, cy, r, sides), star(cx, cy, outer, inner, points=5), rotated(shape, angle, cx, cy), ring(count, cx, cy, radius, make),
row(count, x, y, step, make), grid(cols, rows, x, y, dx, dy, make), lerp(a, b, t), mix(colour1, colour2, t).
Example: emit(g('fence', *row(8, 20, 100, 24, lambda x, y, i: rect(x, y, 10, 50, fill='#a07040'))))"""

_DOCS_XML = """Host functions (tool calls from code; they need the Monty sandbox) run the same tools you have, with the same checks, and
return plain data: get_svg(id=None) (the document, or the parts of that id as a list), list_parts(), set_part(id, xml), patch(edits)
where edits is a list of [old, new] exact replacements (an XML diff), and remove_part(id).
XML helpers: find(tag=None, id=None, attr=None, value=None, under=None) lists matching elements as {id, tag, attrs, children, text}
(`id` may be a glob like 'post_*'; `under` is an element id); attrs(id); set_attrs(id, **attributes) (None removes one);
set_text(id, words); translate(ids, dx, dy) moves every part of those elements (it adds a transform, so it is right for paths and
groups too); recolour({'#aa0000': '#00aa00'}, ids=None) replaces colours in fills, strokes and styles. Colours: palette() is the brief's {role: hex};
colour('blue-light') gives a role's hex (or the palette colour nearest to a hex you pass); text_colour(fill) the palette's ink or paper,
whichever reads better on that fill. A change the brief forbids
raises ValueError with the reason (catch it to try something else); if the call fails, every change it made is undone. Code can read
the drawing, compute the change (move every hen 20px right, recolour all the posts) and apply it, all in one call."""

_DOCS_INSPECT = """Inspection from code: check() ({ok, problems, missing_elements, warnings, positions, boxes}), lint() and
measure(ids=None, texts=None) are the tools of the same names, returning data you can test and loop over."""


def docs_for(*, shapes: bool, xml: bool, inspect: bool) -> str:
    return "\n\n".join(
        d for d, on in ((_DOCS_BASE, True), (_DOCS_SHAPES, shapes), (_DOCS_XML, xml), (_DOCS_INSPECT, inspect)) if on
    )


DOCS = docs_for(shapes=True, xml=True, inspect=True)

MARK = "\x1eSVG\x1e"


_SPLIT_FROM, _SPLIT_TO = KIT.index("def el("), KIT.index("def emit(")
KIT_BASE = KIT[:_SPLIT_FROM] + KIT[_SPLIT_TO:]  # imports, the seed, esc, n and emit
KIT_SHAPES = KIT[_SPLIT_FROM:_SPLIT_TO]  # el, g, rect, ... mix: the domain library


# What the drawing model tries that does not work in the sandbox, and what to do instead: appended to a failed call's error.
HINTS: sandbox.Hints = (
    (
        ("PermissionError", "Read-only file system"),
        "Files cannot be written here: return a file with save_artifact(name, content), or send SVG to the drawing with emit(...).",
    ),
    (
        ("callable replacement",),
        "re.sub takes a replacement string here, not a function: use a loop over re.finditer, or str methods.",
    ),
    (
        (
            "name 'globals' is not defined",
            "name 'locals' is not defined",
            "name 'eval' is not defined",
            "name 'exec' is not defined",
            "name 'open' is not defined",
        ),
        "That built-in is not available in the sandbox; keep what you need in plain variables.",
    ),
    (
        ("emit() got an unexpected keyword",),
        "emit takes SVG text only, each part with its own id: emit(g('hen', ...)), not keyword arguments.",
    ),
    (
        ("timed out", "ran longer than", "the time or memory limit"),
        "A call has a time limit: do less per call (fewer shapes, a smaller loop), or split the work over calls.",
    ),
)


def new_session(*, shapes: bool = True) -> sandbox.CodeSession:
    return sandbox.CodeSession(KIT if shapes else KIT_BASE, hints=HINTS)


def split_output(output: str) -> tuple[list[str], str]:
    """The parts a call emitted (the lines marked by `emit`) and the rest of what it printed."""
    parts: list[str] = []
    rest: list[str] = []
    for line in output.split("\n"):
        if line.startswith(MARK):
            parts.append(line.removeprefix(MARK))
        elif line:
            rest.append(line)
    return parts, "\n".join(rest)
