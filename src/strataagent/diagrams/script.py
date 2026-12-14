"""Code mode for diagrams: the author writes a short Python script that prints SVG, for the parts that repeat or are computed.

Fifty fence posts, a row of windows, a ring of petals and a staircase are loops, not fifty hand-written elements. The
script runs in the generic sandbox (`strataagent.sandbox`: Monty by default, a subprocess as fallback, swappable) after
the helper kit below, and prints **top-level elements, each with an id** (`emit(...)`), which go through exactly the path
a hand-written part does (`svgsource.set_parts`, then the brief's refusals), so nothing a script prints is trusted more
than text the author typed. The kit is seeded (`random`), so a ledger replay re-runs a script to the same text and checks
the digest. Only the kit and what is done with the output are diagram-specific."""

from strataagent import sandbox
from strataagent.sandbox import SandboxResult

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
    """Print the top-level parts (strings or lists of strings). Each needs an id; the harness sets them in the drawing."""
    for p in parts:
        for s in (p if isinstance(p, (list, tuple)) else [p]):
            print(str(s))
'''


def available() -> bool:
    return sandbox.available()


def run_script(code: str) -> SandboxResult:
    return sandbox.run_code(code, prelude=KIT)
