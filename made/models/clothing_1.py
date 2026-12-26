"""Clothing and accessories."""

import itertools
import math

import bmesh
from kit import _add, arc, ball, box, cyl, extrude, lathe, mat, mesh, model, rod, torus, tube
from mathutils import Vector

GOLD = "#fbc02d"
DARK = "#37383c"
WHITE = "#f5f5f5"
SILVER = "#b8bfc4"


# ---------------------------------------------------------------- helpers
def loft(rings, colour, caps=True, metal=0.0):
    bm = bmesh.new()
    vs = [[bm.verts.new(p) for p in r] for r in rings]
    n = len(vs[0])
    for a, b in itertools.pairwise(vs):
        for k in range(n):
            bm.faces.new((a[k], a[(k + 1) % n], b[(k + 1) % n], b[k]))
    if caps:
        bm.faces.new(list(reversed(vs[0])))
        bm.faces.new(vs[-1])
    return _add(bm, colour, "loft", metal)


def paint(o, colour, where):
    """Recolour the faces whose centre satisfies `where`."""
    me = o.data
    me.materials.append(mat(colour))
    slot = len(me.materials) - 1
    for p in me.polygons:
        if where(p.center):
            p.material_index = slot
    return o


def cut(o, height, slope, curve=0.0):
    """Split the faces along the line z = height + slope*x, so a painted stripe has a clean edge."""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bmesh.ops.bisect_plane(
        bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces), plane_co=(0, 0, height), plane_no=(-slope, 0, 1)
    )
    bm.to_mesh(o.data)
    bm.free()


def sq(c, p):
    return math.copysign(abs(c) ** (2 / p), c)


def ring(z, w, d, cx=0.0, cy=0.0, p=2.6, n=32):
    out = []
    for i in range(n):
        t = 2 * math.pi * i / n
        out.append((cx + w * sq(math.cos(t), p), cy + d * sq(math.sin(t), p), z))
    return out


def lerp(table, z):
    if z <= table[0][0]:
        return table[0][1:]
    for a, b in itertools.pairwise(table):
        if z <= b[0]:
            f = (z - a[0]) / (b[0] - a[0])
            return [u + (v - u) * f for u, v in zip(a[1:], b[1:], strict=False)]
    return table[-1][1:]


class Body:
    """A soft garment body from (z, half-width, half-depth) rows."""

    def __init__(self, rows, colour, steps=24, n=40, cx=0.0, p=2.6, caps=True):
        self.rows, self.cx, self.p = rows, cx, p
        z0, z1 = rows[0][0], rows[-1][0]
        zs = sorted({z0 + (z1 - z0) * i / steps for i in range(steps + 1)} | {r[0] for r in rows})
        self.o = loft([ring(z, *lerp(rows, z), cx=cx, p=p, n=n) for z in zs], colour, caps)

    def front(self, x, z, lift=0.0):
        w, d = lerp(self.rows, z)
        u = min(abs(x - self.cx) / w, 0.985)
        return (x, -d * (1 - u**self.p) ** (1 / self.p) - lift, z)

    def line(self, pts, r, colour, n=8, lift=0.0, sides=8):
        out = []
        for (xa, za), (xb, zb) in itertools.pairwise(pts):
            out += [self.front(xa + (xb - xa) * i / n, za + (zb - za) * i / n, lift) for i in range(n)]
        out.append(self.front(*pts[-1], lift))
        return tube(out, r, colour, sides)

    def dot(self, x, z, r, colour):
        return ball(r, self.front(x, z), colour, scale=(1, 0.5, 1), sides=10)

    def patch(self, outline_rows, colour, lift=0.004, n=8):
        """A panel lying on the front, from rows (z, x_left, x_right)."""
        verts, faces = [], []
        rows = []
        for (za, la, ra), (zb, lb, rb) in itertools.pairwise(outline_rows):
            rows += [(za + (zb - za) * i / n, la + (lb - la) * i / n, ra + (rb - ra) * i / n) for i in range(n)]
        rows.append(outline_rows[-1])
        for z, left, r in rows:
            verts += [self.front(left + (r - left) * i / n, z, lift) for i in range(n + 1)]
        for j in range(len(rows) - 1):
            for i in range(n):
                a = j * (n + 1) + i
                faces.append((a, a + 1, a + n + 2, a + n + 1))
        return mesh(verts, faces, colour)


def limb(pts, radii, colour, flat=0.6, n=16):
    """A sleeve or leg: elliptical cross-sections (flattened front to back) along points in the XZ plane."""
    pts = [Vector(p) for p in pts]
    rings = []
    for i, p in enumerate(pts):
        a = pts[max(i - 1, 0)]
        b = pts[min(i + 1, len(pts) - 1)]
        t = (b - a).normalized()
        side = Vector((-t.z, 0, t.x))
        r = radii[i]
        rings.append(
            [
                p + side * r * math.cos(2 * math.pi * k / n) + Vector((0, r * flat * math.sin(2 * math.pi * k / n), 0))
                for k in range(n)
            ]
        )
    return loft(rings, colour)


def oval(x, y, z, rx, ry, colour, h=0.004, sides=24):
    o = cyl(1, h, (x, y, z), colour, sides=sides)
    o.scale = (rx, ry, 1)
    return o


def loop(centre, rx, ry, r, colour, plane="xy", n=24):
    x, y, z = centre
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        u, v = rx * math.cos(t), ry * math.sin(t)
        pts.append({"xy": (x + u, y + v, z), "xz": (x + u, y, z + v), "yz": (x, y + u, z + v)}[plane])
    return tube(pts, r, colour, 8, closed=True)


def shoe(rows, colour, x=0.0, n=24, p=2.4):
    """A shoe part from (y, half-width, z_bottom, z_top, x_offset?) sections, toe at -Y."""
    rings = []
    for row in rows:
        y, w, lo, hi = row[:4]
        c, h = (lo + hi) / 2, (hi - lo) / 2
        rings.append(
            [
                (x + w * sq(math.cos(t), p), y, c + h * sq(math.sin(t), p))
                for t in (2 * math.pi * k / n for k in range(n))
            ]
        )
    return loft(rings, colour)


def laces(x, pts, half, colour, r=0.0035):
    """Criss-cross laces over points (y, z) running along a shoe."""
    for (ya, za), (yb, zb) in itertools.pairwise(pts):
        rod((x - half, ya, za - 0.004), (x + half, yb, zb - 0.004), r, colour, 6)
        rod((x + half, ya, za - 0.004), (x - half, yb, zb - 0.004), r, colour, 6)


# ---------------------------------------------------------------- footwear
@model("ballet shoes")
def ballet_shoes():
    for x, _s in ((-0.055, -1), (0.055, 1)):
        o = shoe(
            [
                (-0.12, 0.012, 0.006, 0.03),
                (-0.105, 0.03, 0, 0.04),
                (-0.06, 0.037, 0, 0.038),
                (0.0, 0.032, 0, 0.036),
                (0.06, 0.036, 0, 0.055),
                (0.095, 0.028, 0, 0.065),
                (0.11, 0.008, 0.015, 0.055),
            ],
            "#eeb08f",
            x,
        )
        paint(o, "#c98a6b", lambda c: c.z < 0.005)
        oval(x, 0.03, 0.038, 0.024, 0.055, "#8d5a4a", h=0.008)
        loop((x, 0.03, 0.043), 0.025, 0.056, 0.004, "#f6cbb0")
        # satin ribbons wound over the instep and tied in a bow
        for d in (-1, 1):
            tube(
                [
                    (x + d * 0.031, 0.04, 0.025),
                    (x + d * 0.022, 0.012, 0.055),
                    (x, -0.012, 0.06),
                    (x - d * 0.022, -0.032, 0.048),
                    (x - d * 0.035, -0.045, 0.022),
                ],
                0.0055,
                "#d98f74",
            )
            tube(
                [(x, -0.012, 0.062), (x + d * 0.022, -0.028, 0.076), (x + d * 0.032, -0.008, 0.07), (x, -0.012, 0.062)],
                0.0055,
                "#f7c3aa",
            )
            tube(
                [(x, -0.012, 0.062), (x + d * 0.012, -0.045, 0.054), (x + d * 0.022, -0.068, 0.037)], 0.0055, "#f7c3aa"
            )
        ball(0.009, (x, -0.012, 0.063), "#d98f74", sides=8)


@model("flat shoe")
def flat_shoe():
    shoe(
        [
            (-0.125, 0.012, 0.012, 0.028),
            (-0.11, 0.032, 0.008, 0.042),
            (-0.07, 0.042, 0.008, 0.048),
            (-0.01, 0.038, 0.008, 0.043),
            (0.05, 0.038, 0.008, 0.05),
            (0.1, 0.035, 0.008, 0.066),
            (0.12, 0.02, 0.014, 0.06),
        ],
        "#0391d1",
    )
    oval(0, 0.035, 0.047, 0.027, 0.065, "#263238", h=0.012)
    tube(
        [
            (0.027 * math.cos(t), 0.035 + 0.066 * math.sin(t), 0.053 + 0.008 * math.sin(t))
            for t in (2 * math.pi * i / 28 for i in range(28))
        ],
        0.0045,
        "#29b6f6",
        closed=True,
    )
    shoe(
        [
            (-0.122, 0.016, 0, 0.012),
            (-0.1, 0.035, 0, 0.012),
            (-0.05, 0.043, 0, 0.012),
            (0.0, 0.036, 0, 0.012),
            (0.12, 0.034, 0, 0.018),
        ],
        "#8d5236",
        p=5,
    )
    box((0.064, 0.05, 0.016), (0, 0.09, 0.006), "#6d3b28", bevel=0.004)


@model("high-heeled shoe")
def high_heeled():
    red, dark = "#e53935", "#8e2424"
    o = shoe(
        [
            (-0.13, 0.006, 0.0, 0.016),
            (-0.1, 0.028, 0.0, 0.032),
            (-0.06, 0.038, 0.0, 0.038),
            (-0.025, 0.032, 0.008, 0.042),
            (0.015, 0.026, 0.035, 0.064),
            (0.05, 0.031, 0.065, 0.1),
            (0.085, 0.033, 0.08, 0.15),
            (0.11, 0.02, 0.09, 0.155),
            (0.118, 0.006, 0.11, 0.14),
        ],
        red,
    )
    paint(o, dark, lambda c: c.z < 0.006)
    tube(
        [(0, -0.035, 0.032), (0, -0.005, 0.047), (0, 0.04, 0.087), (0, 0.082, 0.128)],
        [0.008, 0.017, 0.022, 0.02],
        "#263238",
        10,
    )
    tube([(0, 0.092, 0.095), (0, 0.094, 0.055), (0, 0.098, 0.004)], [0.018, 0.008, 0.006], red, 10)
    cyl(0.008, 0.008, (0, 0.098, 0.004), dark, sides=10)


@model("man’s shoe")
def mans_shoe():
    o = shoe(
        [
            (-0.14, 0.02, 0.02, 0.045),
            (-0.125, 0.045, 0.018, 0.062),
            (-0.08, 0.052, 0.018, 0.072),
            (-0.03, 0.048, 0.018, 0.078),
            (0.02, 0.048, 0.018, 0.108),
            (0.075, 0.047, 0.018, 0.103),
            (0.12, 0.043, 0.02, 0.102),
            (0.138, 0.022, 0.035, 0.088),
        ],
        "#9c643c",
    )
    paint(o, "#7a4a2b", lambda c: c.y > 0.09)
    shoe(
        [
            (-0.146, 0.022, 0, 0.022),
            (-0.125, 0.05, 0, 0.022),
            (-0.08, 0.056, 0, 0.022),
            (0.0, 0.049, 0, 0.022),
            (0.12, 0.049, 0, 0.022),
            (0.146, 0.022, 0, 0.022),
        ],
        "#4e2f1f",
        p=6,
    )
    box((0.096, 0.075, 0.018), (0, 0.097, 0.006), "#3b2217", bevel=0.004)
    oval(0, 0.07, 0.106, 0.033, 0.044, "#3b2217", h=0.008)
    loop((0, 0.07, 0.11), 0.034, 0.045, 0.004, "#b5794a")
    laces(0, [(-0.05, 0.081), (-0.028, 0.083), (-0.005, 0.098), (0.018, 0.111)], 0.022, "#2d1a10")
    tube(arc((0, -0.078, 0.02), 0.052, 20, 160, "xz"), 0.003, "#6d4127")


def lace_boot(colour, collar, sole, lace, trim):
    o = shoe(
        [
            (-0.14, 0.02, 0.035, 0.065),
            (-0.12, 0.052, 0.033, 0.09),
            (-0.07, 0.058, 0.033, 0.1),
            (-0.02, 0.055, 0.033, 0.11),
            (0.03, 0.055, 0.033, 0.135),
            (0.09, 0.055, 0.033, 0.13),
            (0.13, 0.046, 0.035, 0.115),
            (0.14, 0.03, 0.05, 0.1),
        ],
        colour,
    )
    Body(
        [(0.08, 0.052, 0.065), (0.16, 0.048, 0.055), (0.225, 0.052, 0.058)], colour, steps=5, p=2.2
    ).o.location.y = 0.062
    paint(o, trim, lambda c: c.y < -0.105 or c.y > 0.11)
    loop((0, 0.062, 0.226), 0.047, 0.053, 0.013, collar)
    oval(0, 0.062, 0.226, 0.042, 0.047, "#3b2a20", h=0.006)
    s = shoe(
        [
            (-0.15, 0.028, 0, 0.038),
            (-0.12, 0.062, 0, 0.038),
            (-0.04, 0.062, 0, 0.038),
            (0.0, 0.054, 0, 0.038),
            (0.05, 0.06, 0, 0.038),
            (0.13, 0.055, 0, 0.038),
            (0.15, 0.028, 0, 0.038),
        ],
        sole,
        p=7,
    )
    paint(s, "#4e342e", lambda c: c.z < 0.006)
    for y in (-0.11, -0.08, -0.05, -0.02, 0.04, 0.07, 0.1, 0.13):
        for x in (-0.056, 0.056):
            box((0.012, 0.016, 0.022), (x if abs(y) < 0.12 else x * 0.85, y, 0.009), "#3e2723")
    path = [(-0.085, 0.104), (-0.05, 0.11), (-0.015, 0.119), (0.003, 0.15), (0.009, 0.18), (0.006, 0.212)]
    laces(0, path, 0.026, lace, 0.005)


@model("hiking boot")
def hiking_boot():
    lace_boot("#7b4a2e", "#c98a3c", "#e6a817", "#e53935", "#5d3520")


@model("woman’s boot")
def womans_boot():
    c, d = "#d96c3b", "#7a3b22"
    shoe(
        [
            (-0.135, 0.008, 0.008, 0.028),
            (-0.11, 0.028, 0.008, 0.055),
            (-0.06, 0.038, 0.008, 0.065),
            (0.0, 0.036, 0.015, 0.09),
            (0.04, 0.04, 0.03, 0.12),
            (0.085, 0.038, 0.045, 0.12),
            (0.105, 0.02, 0.055, 0.11),
        ],
        c,
    )
    Body(
        [(0.07, 0.038, 0.045), (0.12, 0.032, 0.037), (0.24, 0.047, 0.052), (0.34, 0.05, 0.056)], c, steps=12, p=2.1
    ).o.location.y = 0.055
    loop((0, 0.055, 0.34), 0.049, 0.055, 0.007, "#f08a55")
    oval(0, 0.055, 0.341, 0.044, 0.05, d, h=0.004)
    shoe(
        [
            (-0.135, 0.01, 0, 0.012),
            (-0.11, 0.031, 0, 0.012),
            (-0.06, 0.04, 0, 0.012),
            (0.0, 0.032, 0.006, 0.022),
            (0.04, 0.025, 0.028, 0.042),
        ],
        d,
        p=5,
    )
    loft([ring(0, 0.022, 0.02, cy=0.085, p=4, n=16), ring(0.06, 0.035, 0.035, cy=0.072, p=3, n=16)], d)


@model("running shoe")
def running_shoe():
    blue, light = "#0277bd", "#03a9f4"
    o = shoe(
        [
            (-0.14, 0.02, 0.04, 0.058),
            (-0.125, 0.044, 0.028, 0.07),
            (-0.085, 0.052, 0.025, 0.078),
            (-0.03, 0.047, 0.028, 0.09),
            (0.02, 0.047, 0.028, 0.12),
            (0.075, 0.048, 0.028, 0.105),
            (0.12, 0.044, 0.03, 0.128),
            (0.14, 0.022, 0.045, 0.11),
        ],
        blue,
    )
    paint(o, light, lambda c: c.y < -0.07 and c.z > 0.045)
    shoe(
        [
            (-0.148, 0.022, 0.028, 0.048),
            (-0.125, 0.051, 0.008, 0.038),
            (-0.08, 0.057, 0, 0.034),
            (0.0, 0.05, 0, 0.038),
            (0.11, 0.053, 0, 0.042),
            (0.148, 0.028, 0.012, 0.045),
        ],
        WHITE,
        p=4,
    )
    shoe(
        [
            (-0.13, 0.04, 0.006, 0.014),
            (-0.08, 0.058, -0.004, 0.008),
            (0.11, 0.054, -0.004, 0.008),
            (0.14, 0.035, 0.008, 0.018),
        ],
        "#1a237e",
        p=5,
    )
    oval(0, 0.072, 0.108, 0.031, 0.04, "#0d2a5e", h=0.01)
    loop((0, 0.072, 0.112), 0.033, 0.042, 0.006, "#1a237e")
    laces(0, [(-0.06, 0.086), (-0.035, 0.093), (-0.012, 0.11), (0.014, 0.123)], 0.024, WHITE, 0.0045)
    for x in (-0.048, 0.048):
        for k in (0, 0.028, 0.056):
            rod((x, -0.01 + k, 0.044), (x, 0.012 + k, 0.078), 0.004, WHITE, 6)


@model("roller skate")
def roller_skate():
    blue, dark = "#039be5", "#1565c0"
    o = shoe(
        [
            (-0.13, 0.02, 0.092, 0.12),
            (-0.11, 0.046, 0.088, 0.143),
            (-0.06, 0.05, 0.088, 0.155),
            (-0.01, 0.05, 0.088, 0.175),
            (0.04, 0.05, 0.088, 0.19),
            (0.11, 0.046, 0.09, 0.18),
            (0.125, 0.025, 0.1, 0.16),
        ],
        blue,
    )
    b = Body([(0.14, 0.048, 0.058), (0.2, 0.045, 0.053), (0.265, 0.049, 0.057)], blue, steps=6, p=2.3)
    b.o.location.y = 0.06
    paint(o, dark, lambda c: c.z < 0.105)
    loop((0, 0.06, 0.265), 0.046, 0.054, 0.01, dark)
    oval(0, 0.06, 0.266, 0.04, 0.047, "#0d2a5e")
    for x in (-0.049, 0.049):
        for i, col in enumerate(("#e53935", "#ff9800", "#ffeb3b", "#66bb6a")):
            z = 0.175 - i * 0.015
            tube([(x, 0.105, z + 0.012), (x, 0.05, z + 0.006), (x, -0.04, z - 0.035)], 0.007, col)
    laces(0, [(-0.075, 0.152), (-0.04, 0.165), (-0.005, 0.18), (0.006, 0.215), (0.005, 0.25)], 0.024, GOLD, 0.0048)
    box((0.07, 0.24, 0.02), (0, -0.005, 0.082), "#455a64", bevel=0.006)
    for y in (-0.08, 0.08):
        box((0.04, 0.035, 0.04), (0, y, 0.058), "#607d8b", bevel=0.005)
        rod((-0.06, y, 0.038), (0.06, y, 0.038), 0.007, SILVER, metal=0.6)
        for x in (-0.052, 0.052):
            cyl(0.038, 0.034, (x, y, 0.038), GOLD, axis="x", bevel=0.009, sides=20)
            cyl(0.015, 0.04, (x, y, 0.038), "#fff3c4", axis="x", sides=12)
    cyl(0.022, 0.035, (0, -0.135, 0.07), "#78909c", axis="y", rot=(-35, 0, 0))


@model("thong sandal")
def thong_sandal():
    teal = "#7fccc6"
    out = [
        (-0.035, 0.125),
        (-0.052, 0.09),
        (-0.052, 0.05),
        (-0.037, -0.01),
        (-0.04, -0.08),
        (-0.028, -0.115),
        (0, -0.128),
        (0.028, -0.115),
        (0.04, -0.08),
        (0.037, -0.01),
        (0.052, 0.05),
        (0.05, 0.095),
        (0.028, 0.128),
        (-0.008, 0.135),
    ]
    out = [(u, -v) for u, v in out][::-1]
    extrude(out, 0.022, "#00838f", (0, 0, 0.011), plane="xy", bevel=0.006)
    extrude([(u * 0.93, v * 0.96) for u, v in out], 0.012, teal, (0, 0, 0.025), plane="xy", bevel=0.004)
    post = (0.004, -0.08, 0.052)
    rod((0.004, -0.08, 0.025), post, 0.006, "#1565c0")
    for x in (-0.046, 0.046):
        tube(
            [post, (x * 0.55, -0.045, 0.064), (x * 0.92, -0.005, 0.052), (x * 0.9, 0.012, 0.026)],
            [0.007, 0.011, 0.011, 0.008],
            "#1e88e5",
        )
    ball(0.009, post, "#1565c0", sides=10)


@model("woman’s sandal")
def womans_sandal():
    tan, light, dark = "#b06a35", "#e8a56a", "#6d3b1f"
    # chunky block heel mule: raised footbed, wide open-toed band
    shoe(
        [
            (-0.125, 0.018, 0.012, 0.028),
            (-0.1, 0.038, 0.01, 0.03),
            (-0.05, 0.042, 0.01, 0.03),
            (0.0, 0.03, 0.022, 0.042),
            (0.06, 0.033, 0.055, 0.075),
            (0.11, 0.032, 0.058, 0.077),
            (0.128, 0.016, 0.06, 0.075),
        ],
        light,
        p=5,
    )
    shoe(
        [(-0.122, 0.02, 0, 0.012), (-0.1, 0.04, 0, 0.012), (-0.04, 0.042, 0, 0.012), (-0.005, 0.028, 0.012, 0.024)],
        dark,
        p=5,
    )
    box((0.056, 0.058, 0.064), (0, 0.092, 0.031), tan, bevel=0.008)
    for rows in ((-0.085, -0.028),):
        rings = []
        for y, w in ((rows[0], 0.043), (rows[1], 0.041)):
            outer = [(w * math.cos(t), y, 0.022 + 0.052 * math.sin(t)) for t in (math.pi * i / 14 for i in range(15))]
            inner = [
                ((w - 0.008) * math.cos(t), y, 0.022 + 0.043 * math.sin(t))
                for t in (math.pi * i / 14 for i in range(14, -1, -1))
            ]
            rings.append(outer + inner)
        loft(rings, tan)
    for y in (-0.082, -0.031):
        tube(
            [(0.043 * math.cos(t), y, 0.022 + 0.052 * math.sin(t)) for t in (math.pi * i / 14 for i in range(15))],
            0.004,
            "#ffcc80",
        )


# ---------------------------------------------------------------- eyewear, jewellery, small things
def specs(frame, lens, tint_w=0.052, tint_h=0.036, r=0.006, glint=False):
    for x in (-0.066, 0.066):
        pts = [
            (x + tint_w * sq(math.cos(t), 3.2), 0, tint_h * sq(math.sin(t), 3.2))
            for t in (2 * math.pi * i / 32 for i in range(32))
        ]
        tube(pts, r, frame, closed=True)
        extrude([(p[0] - x, p[2]) for p in pts], 0.004, lens, (x, 0, 0))
        if glint:
            tube([(x - 0.03, -0.003, 0.004), (x - 0.008, -0.003, 0.022)], 0.003, "#90a4ae")
        e = x * 1.82
        tube(
            [
                (x * 1.75, 0, 0.022),
                (e, 0.008, 0.022),
                (e, 0.11, 0.022),
                (e * 0.98, 0.135, 0.008),
                (e * 0.93, 0.15, -0.022),
            ],
            0.005,
            frame,
        )
    tube([(-0.018, 0, 0.012), (0, -0.006, 0.024), (0.018, 0, 0.012)], r * 0.8, frame)


@model("glasses")
def glasses():
    specs("#6d4034", "#b3e0ff")


@model("sunglasses")
def sunglasses():
    specs("#111216", "#20262b", 0.056, 0.038, 0.008, glint=True)


@model("goggles")
def goggles():
    def path(t, w, h, y=0.0):
        nose = 0.022 * max(0, 1 - abs(math.cos(t)) * 3) if math.sin(t) < 0 else 0
        x = w * sq(math.cos(t), 2.8)
        return (x, y + 0.9 * x * x, h * sq(math.sin(t), 2.8) + nose)

    ts = [2 * math.pi * i / 48 for i in range(48)]
    loft([[path(t, 0.096, 0.052, 0.0) for t in ts], [path(t, 0.092, 0.049, 0.03) for t in ts]], "#e8e8e8")
    tube([path(t, 0.092, 0.049, -0.001) for t in ts], 0.009, "#cfd4d8", closed=True)
    rings = [[path(t, 0.08 * s, 0.037 * s, y) for t in ts] for s, y in ((1, -0.004), (0.92, -0.012))]
    loft(rings, "#a8dde6")
    tube([(-0.055, -0.007, 0.004), (-0.035, -0.012, 0.022)], 0.004, WHITE)
    strap = [(0.092 * math.cos(t), 0.022 + 0.11 * math.sin(t), 0.004) for t in (math.pi * i / 20 for i in range(21))]
    for dz in (-0.009, 0, 0.009):
        tube([(x, y, z + dz) for x, y, z in strap], 0.0065, "#2f6f80" if dz else "#37474f")


@model("ring")
def ring_():
    torus(0.0095, 0.0017, (0, 0, 0.0112), "#c5cbd0", axis="y", sides=32, metal=0.7)
    lathe([(0, 0), (0.0028, 0), (0.0045, 0.004), (0.0034, 0.004), (0, 0.004)], "#aeb6bc", (0, 0, 0.0202), 8, metal=0.6)
    gem((0, 0, 0.0232), 0.0068)


def gem(at, r):
    """A brilliant cut: point down, faceted crown, flat table."""
    n = 8
    levels = [(0.02, 0.0, 0), (1.0, 0.95, 0), (0.82, 1.2, 0.5), (0.56, 1.38, 0)]
    verts = []
    for rr, z, off in levels:
        verts += [
            (
                at[0] + r * rr * math.cos(2 * math.pi * (i + off) / n),
                at[1] + r * rr * math.sin(2 * math.pi * (i + off) / n),
                at[2] + r * z,
            )
            for i in range(n)
        ]
    shades = ["#4fc3f7", "#1e88e5", "#b3e5fc", "#29b6f6", "#81d4fa"]
    faces = {c: [] for c in shades}
    k = 0
    for a in range(3):
        for i in range(n):
            j = (i + 1) % n
            p, q, u, v = a * n + i, a * n + j, (a + 1) * n + i, (a + 1) * n + j
            for f in ((p, q, v), (p, v, u)):
                faces[shades[k % 5]].append(f)
                k += 1
    faces["#b3e5fc"].append(tuple(range(3 * n, 4 * n)))
    faces["#4fc3f7"].append(tuple(range(n - 1, -1, -1)))
    for colour, fs in faces.items():
        used = sorted({i for f in fs for i in f})
        mesh([verts[i] for i in used], [[used.index(i) for i in f] for f in fs], colour)


@model("gem stone")
def gem_stone():
    gem((0, 0, 0), 0.025)


@model("crown")
def crown():
    n = 100
    outer, _inner = [], []
    for i in range(n):
        t = 2 * math.pi * i / n - math.pi / 2
        f = (i % 20) / 20
        h = 0.075 + 0.065 * abs(1 - 2 * f) ** 1.6
        outer.append((t, h))
    rings = []
    for r, zf in ((0.085, lambda h: 0), (0.098, lambda h: h), (0.09, lambda h: h), (0.078, lambda h: 0)):
        rings.append([(r * math.cos(t), r * math.sin(t), zf(h)) for t, h in outer])
    rings.append(rings[0])
    loft(rings, GOLD, caps=False)
    for i in range(5):
        t = 2 * math.pi * i / 5 - math.pi / 2
        ball(0.014, (0.095 * math.cos(t), 0.095 * math.sin(t), 0.145), GOLD, sides=10)
        u = t + math.pi / 5
        ball(0.012, (0.09 * math.cos(u), 0.09 * math.sin(u), 0.038), "#26a69a", sides=10)
        ball(0.018, (0.09 * math.cos(t), 0.09 * math.sin(t), 0.042), "#e53935", scale=(1, 1, 1.25), sides=10)
    torus(0.085, 0.008, (0, 0, 0.008), "#f57f17", sides=40)


@model("lipstick")
def lipstick():
    cyl(0.0115, 0.03, (0, 0, 0.015), "#2b2b30", bevel=0.0015, sides=24)
    cyl(0.0103, 0.008, (0, 0, 0.034), GOLD, metal=0.5, sides=24)
    cyl(0.0092, 0.012, (0, 0, 0.043), "#e0a000", metal=0.5, sides=24)
    n = 24
    rings = [ring(0.048, 0.0078, 0.0078, p=2, n=n), ring(0.062, 0.0078, 0.0078, p=2, n=n)]
    top = [(x, y, 0.073 - x * 0.9 - 0.0005) for x, y, _ in rings[0]]
    o = loft([*rings, top], "#c62828")
    paint(o, "#ef5350", lambda c: c.z > 0.064 and abs(c.x) < 0.004)


@model("watch")
def watch():
    brown = "#8d5a3b"
    cyl(0.022, 0.011, (0, 0, 0), SILVER, axis="y", sides=32, bevel=0.002, metal=0.6)
    cyl(0.0185, 0.002, (0, -0.0058, 0), "#fafafa", axis="y", sides=32)
    torus(0.0195, 0.002, (0, -0.006, 0), "#90a4ae", axis="y", sides=32, metal=0.6)
    for i in range(12):
        a = math.radians(i * 30)
        box((0.0014, 0.001, 0.003), (0.0154 * math.sin(a), -0.007, 0.0154 * math.cos(a)), DARK, rot=(0, i * 30, 0))
    rod((0, -0.0076, 0), (-0.008, -0.0076, 0.005), 0.0011, DARK, 6)
    rod((0, -0.0076, 0), (0.012, -0.0076, 0.006), 0.0008, DARK, 6)
    ball(0.0017, (0, -0.0078, 0), "#c62828", sides=8)
    cyl(0.0036, 0.006, (0.0245, 0, 0), "#78909c", axis="x", sides=10, metal=0.5)
    # the strap closes into a loop behind the case
    pts = [(0, 0.03 - 0.032 * math.cos(t), 0.034 * math.sin(t)) for t in (2 * math.pi * i / 36 for i in range(36))]
    for x in (-0.008, -0.003, 0.003, 0.008):
        tube([(x, y, z) for _, y, z in pts], 0.0032, brown, closed=True)


# ---------------------------------------------------------------- hats and helmets
@model("billed cap")
def billed_cap():
    blue, light = "#1e88e5", "#64b5f6"
    lathe([(0.092, 0), (0.094, 0.03), (0.082, 0.065), (0.052, 0.09), (0, 0.1)], blue, sides=24)
    a, b = [], []
    for i in range(17):
        t = math.radians(200 + 140 * i / 16)
        s = math.sin(math.pi * i / 16)
        a.append((0.088 * math.cos(t), 0.088 * math.sin(t)))
        b.append((0.093 * math.cos(t) * (1 + 0.1 * s), 0.088 * math.sin(t) - 0.085 * s))
    verts = []
    for dz in (0, 0.009):
        verts += [(x, y, 0.012 + dz) for x, y in a] + [(x, y, 0.0 + dz - 0.002) for x, y in b]
    faces, m = [], 17
    for i in range(16):
        faces += [
            (i, i + 1, m + i + 1, m + i),
            (2 * m + i, 3 * m + i, 3 * m + i + 1, 2 * m + i + 1),
            (m + i, m + i + 1, 3 * m + i + 1, 3 * m + i),
            (i, 2 * m + i, 2 * m + i + 1, i + 1),
        ]
    faces += [(0, m, 3 * m, 2 * m), (16, 2 * m + 16, 3 * m + 16, m + 16)]
    mesh(verts, faces, light)
    ball(0.01, (0, 0, 0.1), "#1565c0", scale=(1, 1, 0.6))
    for deg in range(0, 360, 60):
        t = math.radians(deg)
        tube(
            [
                (r * math.cos(t), r * math.sin(t), z)
                for r, z in ((0.094, 0.028), (0.083, 0.066), (0.052, 0.091), (0.006, 0.1))
            ],
            0.0017,
            "#1565c0",
            6,
        )
    torus(0.092, 0.004, (0, 0, 0.004), "#1565c0", sides=32)


@model("top hat")
def top_hat():
    black = "#2b2b2e"
    lathe(
        [
            (0, 0),
            (0.15, 0),
            (0.158, 0.012),
            (0.148, 0.018),
            (0.095, 0.01),
            (0.088, 0.02),
            (0.084, 0.09),
            (0.095, 0.185),
            (0.09, 0.192),
            (0, 0.19),
        ],
        black,
        sides=32,
    )
    lathe([(0.0905, 0.014), (0.0885, 0.05)], GOLD, sides=32)
    torus(0.155, 0.006, (0, 0, 0.012), "#555559", sides=40)
    torus(0.092, 0.004, (0, 0, 0.187), "#777779", sides=40)


@model("graduation cap")
def graduation_cap():
    black = "#3a3b3f"
    lathe([(0.078, 0), (0.084, 0.02), (0.086, 0.075), (0, 0.075)], "#27282b", sides=24)
    box((0.23, 0.23, 0.012), (0, 0, 0.079), black, bevel=0.003, rot=(0, 0, 45))
    ball(0.012, (0, 0, 0.087), GOLD, scale=(1, 1, 0.6))
    tube(
        [(0, 0, 0.088), (-0.07, -0.04, 0.089), (-0.108, -0.062, 0.086), (-0.118, -0.068, 0.06), (-0.118, -0.068, 0.03)],
        0.004,
        GOLD,
    )
    ball(0.01, (-0.118, -0.068, 0.028), "#f9a825")
    cyl(0.018, 0.05, (-0.118, -0.068, 0.002), GOLD, r2=0.008, sides=10)


@model("military helmet")
def military_helmet():
    green = "#556b3f"
    lathe(
        [
            (0.142, 0.048),
            (0.143, 0.058),
            (0.128, 0.072),
            (0.125, 0.11),
            (0.113, 0.15),
            (0.09, 0.182),
            (0.055, 0.203),
            (0, 0.213),
        ],
        green,
        sides=28,
    )
    lathe([(0, 0.07), (0.115, 0.065), (0.142, 0.048)], "#3b4a2b", sides=28)
    torus(0.127, 0.006, (0, 0, 0.078), "#445632", sides=36)
    strap = [
        (-0.12, 0, 0.07),
        (-0.095, -0.03, 0.01),
        (-0.04, -0.055, -0.025),
        (0.04, -0.055, -0.025),
        (0.095, -0.03, 0.01),
        (0.12, 0, 0.07),
    ]
    tube(strap, 0.008, "#7a5238")
    box((0.035, 0.014, 0.024), (0.045, -0.055, -0.022), "#b0a48a", bevel=0.003)


@model("rescue worker’s helmet")
def rescue_helmet():
    red = "#e53935"
    lathe(
        [(0.15, 0.05), (0.153, 0.072), (0.127, 0.08), (0.122, 0.135), (0.095, 0.182), (0.05, 0.207), (0, 0.213)],
        red,
        sides=28,
    )
    lathe([(0, 0.07), (0.15, 0.05)], "#8e2424", sides=28)
    tube(
        [(0, -0.11 * math.cos(t), 0.09 + 0.125 * math.sin(t)) for t in (math.pi * i / 20 for i in range(21))],
        0.012,
        "#c62828",
    )
    for size in ((0.085, 0.018, 0.029), (0.029, 0.018, 0.085)):
        box(size, (0, -0.122, 0.137), WHITE, bevel=0.002)
    tube(
        [
            (-0.11, 0, 0.065),
            (-0.085, -0.035, 0.0),
            (-0.035, -0.06, -0.035),
            (0.035, -0.06, -0.035),
            (0.085, -0.035, 0.0),
            (0.11, 0, 0.065),
        ],
        0.008,
        "#7a4a2e",
    )
    box((0.05, 0.02, 0.025), (0, -0.06, -0.035), "#a1887f", bevel=0.005)


@model("woman’s hat")
def womans_hat():
    straw, deep, purple = "#f9d67a", "#e0ae4e", "#7e57c2"
    lathe(
        [(0, 0.004), (0.19, 0), (0.195, 0.008), (0.15, 0.016), (0.095, 0.022), (0.09, 0.07), (0.065, 0.1), (0, 0.108)],
        straw,
        sides=36,
    )
    for r, z in ((0.125, 0.019), (0.16, 0.014), (0.192, 0.008)):
        torus(r, 0.0028, (0, 0, z), deep, sides=40)
    lathe([(0.097, 0.022), (0.094, 0.052)], purple, sides=36)
    y = -0.103
    for s in (-1, 1):
        tube(
            [
                (0, y, 0.04),
                (s * 0.04, y - 0.012, 0.072),
                (s * 0.072, y - 0.006, 0.045),
                (s * 0.038, y - 0.014, 0.022),
                (0, y, 0.038),
            ],
            0.011,
            "#8c5cf0",
        )
        tube(
            [(s * 0.005, y, 0.035), (s * 0.03, y - 0.04, 0.03), (s * 0.055, y - 0.085, 0.014)],
            [0.011, 0.013, 0.015],
            purple,
        )
    ball(0.019, (0, y - 0.006, 0.039), "#5e35b1")


# ---------------------------------------------------------------- bags
@model("briefcase")
def briefcase():
    brown, dark = "#7a4632", "#56301f"
    box((0.42, 0.11, 0.28), (0, 0, 0.14), brown, bevel=0.022)
    box((0.428, 0.118, 0.13), (0, 0, 0.222), dark, bevel=0.022)
    tube(
        [(-0.075, 0, 0.28), (-0.07, 0, 0.335), (-0.045, 0, 0.35), (0.045, 0, 0.35), (0.07, 0, 0.335), (0.075, 0, 0.28)],
        0.014,
        "#8d5a3b",
    )
    for x in (-0.075, 0.075):
        box((0.035, 0.035, 0.016), (x, 0, 0.29), GOLD, bevel=0.003, metal=0.5)
    box((0.05, 0.012, 0.075), (0, -0.062, 0.16), "#8d5a3b", bevel=0.004)
    box((0.042, 0.012, 0.03), (0, -0.07, 0.143), GOLD, bevel=0.004, metal=0.5)


@model("handbag")
def handbag():
    tan, brown = "#e3a569", "#8d5030"
    Body(
        [(0, 0.19, 0.065), (0.02, 0.195, 0.07), (0.13, 0.17, 0.058), (0.22, 0.13, 0.03), (0.235, 0.125, 0.012)],
        tan,
        p=4,
    )
    Body([(-0.001, 0.193, 0.068), (0.02, 0.198, 0.073), (0.09, 0.183, 0.066)], brown, p=4, steps=8)
    tube([(-0.12, 0, 0.233), (0.12, 0, 0.233)], 0.012, brown)
    for y in (-0.026, 0.026):
        tube(
            [
                (-0.085, y, 0.19),
                (-0.08, y * 0.7, 0.3),
                (-0.045, y * 0.5, 0.345),
                (0.045, y * 0.5, 0.345),
                (0.08, y * 0.7, 0.3),
                (0.085, y, 0.19),
            ],
            0.012,
            brown,
        )
    for x in (-0.085, 0.085):
        box((0.03, 0.018, 0.04), (x, -0.052, 0.18), brown, bevel=0.004)
    box((0.033, 0.016, 0.033), (0, -0.052, 0.155), GOLD, rot=(0, 45, 0), bevel=0.003)


@model("clutch bag")
def clutch_bag():
    yellow = "#fbc02d"
    Body(
        [(0, 0.11, 0.02), (0.018, 0.128, 0.031), (0.07, 0.122, 0.028), (0.11, 0.095, 0.017), (0.128, 0.055, 0.007)],
        yellow,
        p=2.8,
    )
    zipper = [
        (-0.124, 0, 0.055),
        (-0.113, 0, 0.095),
        (-0.075, 0, 0.122),
        (0, 0, 0.134),
        (0.075, 0, 0.122),
        (0.113, 0, 0.095),
        (0.124, 0, 0.055),
    ]
    tube(zipper, 0.0085, "#fff1b0")
    tube([(x, -0.008, z) for x, y, z in zipper], 0.0025, "#a0a7ad")
    torus(0.009, 0.0025, (-0.129, 0, 0.05), "#90a4ae", axis="y", sides=12)
    box((0.022, 0.008, 0.042), (-0.135, 0, 0.025), "#90a4ae", bevel=0.004, rot=(0, 25, 0))


@model("purse")
def purse():
    pink, deep = "#ff6d9c", "#e0407a"
    b = Body(
        [(0, 0.07, 0.022), (0.012, 0.092, 0.04), (0.035, 0.09, 0.042), (0.08, 0.062, 0.027), (0.112, 0.056, 0.012)],
        pink,
        p=2.6,
    )
    paint(b.o, deep, lambda c: c.z < 0.018)
    tube(
        [
            (-0.059, 0, 0.096),
            (-0.062, 0, 0.122),
            (-0.048, 0, 0.133),
            (0.048, 0, 0.133),
            (0.062, 0, 0.122),
            (0.059, 0, 0.096),
        ],
        0.007,
        SILVER,
        metal=0.6,
    )
    rod((-0.056, 0, 0.112), (0.056, 0, 0.112), 0.008, SILVER, metal=0.6)
    for x in (-0.012, 0.012):
        rod((x * 0.6, 0, 0.132), (x, 0, 0.148), 0.0035, SILVER, metal=0.6)
        ball(0.011, (x, 0, 0.152), "#d5dade", metal=0.6)
    for x in (-0.025, 0, 0.025):
        b.line([(x * 0.4, 0.104), (x, 0.065)], 0.0028, deep)


@model("shopping bags")
def shopping_bags():
    def bag(x, y, w, d, h, colour, side, handle):
        verts = [
            (x + sx * w / 2 * k, y + sy * d / 2 * k, z)
            for z, k in ((0, 0.9), (h, 1.0))
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
        o = mesh(verts, [(3, 2, 1, 0), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7)], colour)
        paint(o, side, lambda c: abs(c.x - x) > w * 0.4)
        box((w * 0.9, d * 0.8, 0.002), (x, y, h), side)
        for dy in (-d / 2 + 0.004, d / 2 - 0.004):
            tube(
                [
                    (x - w * 0.22, y + dy, h - 0.02),
                    (x - w * 0.2, y + dy, h + 0.055),
                    (x, y + dy, h + 0.085),
                    (x + w * 0.2, y + dy, h + 0.055),
                    (x + w * 0.22, y + dy, h - 0.02),
                ],
                0.006,
                handle,
            )

    bag(-0.08, 0.05, 0.2, 0.1, 0.32, "#62d9a0", "#1f9d73", "#00695c")
    bag(0.07, -0.042, 0.17, 0.09, 0.22, "#ff9e9e", "#d6457a", "#ad1457")


@model("luggage")
def luggage():
    blue, dark = "#039be5", "#0277bd"
    box((0.36, 0.2, 0.52), (0, 0, 0.32), blue, bevel=0.045)
    box((0.368, 0.022, 0.525), (0, 0, 0.32), dark, bevel=0.005)
    for x in (-0.1, 0, 0.1):
        box((0.022, 0.012, 0.42), (x, -0.1, 0.32), dark, bevel=0.004)
    for x in (-0.085, 0.085):
        rod((x, 0.04, 0.57), (x, 0.04, 0.76), 0.012, "#78909c", metal=0.5)
    tube([(-0.11, 0.04, 0.76), (0.11, 0.04, 0.76)], 0.022, DARK)
    box((0.12, 0.05, 0.03), (0, -0.04, 0.59), DARK, bevel=0.01)
    for x in (-0.13, 0.13):
        for y in (-0.06, 0.06):
            box((0.03, 0.03, 0.04), (x, y, 0.055), DARK)
            cyl(0.033, 0.028, (x, y, 0.033), "#455a64", axis="x", bevel=0.006)
    cyl(0.04, 0.008, (-0.05, -0.108, 0.44), "#fff59d", axis="y", sides=8)
    cyl(0.015, 0.012, (-0.05, -0.11, 0.44), "#ff9800", axis="y")
    box((0.09, 0.008, 0.05), (0.06, -0.108, 0.36), "#8bc34a", rot=(0, -20, 0))
    cyl(0.035, 0.008, (-0.02, -0.108, 0.22), "#795548", axis="y")


# ---------------------------------------------------------------- handheld
@model("folding hand fan")
def folding_fan():
    n = 22

    def pleat(i):
        return -0.006 if i % 2 else 0.006

    for k in range(n):
        verts = []
        for i in (k, k + 1):
            a = math.radians(15 + 150 * i / n)
            for r in (0.105, 0.23):
                verts.append((r * math.cos(a), pleat(i), r * math.sin(a)))
        front = [(x, y - 0.0015, z) for x, y, z in verts]
        back = [(x, y + 0.0015, z) for x, y, z in verts]
        mesh(
            front + back,
            [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (1, 5, 7, 3), (0, 2, 6, 4)],
            "#f4211d" if k % 2 else "#c4120f",
        )
    for i in range(0, n + 1, 2):
        a = math.radians(15 + 150 * i / n)
        rod(
            (0, 0, 0),
            (0.135 * math.cos(a), pleat(i) - 0.001, 0.135 * math.sin(a)),
            0.0036,
            "#e8894a" if i % 4 else "#f4a261",
            6,
        )
    for deg in (15, 165):
        a = math.radians(deg)
        rod((0, 0, 0), (0.232 * math.cos(a), 0.006, 0.232 * math.sin(a)), 0.007, "#bf5b32", 8)
    cyl(0.012, 0.028, (0, 0, 0), GOLD, axis="y")


@model("umbrella")
def umbrella():
    R, n, sub = 0.5, 8, 6
    cols = ["#7e6bf0", "#4f3fe0"]
    top = 0.98
    for k in range(n):
        rings = []
        for j in range(7):
            f = max(j / 6, 0.02)
            ring_ = []
            for s in range(sub + 1):
                t = 2 * math.pi * (k + s / sub) / n - math.pi / 2 - math.pi / n
                scallop = math.sin(math.pi * s / sub)
                r = R * math.sin(f * math.pi / 2) * (1 - 0.05 * scallop * f)
                z = top - 0.26 * (1 - math.cos(f * math.pi / 2)) + 0.045 * scallop * f**3
                ring_.append((r * math.cos(t), r * math.sin(t), z))
            rings.append(ring_)
        verts = [p for r in rings for p in r]
        faces = [
            (j * (sub + 1) + s, (j + 1) * (sub + 1) + s, (j + 1) * (sub + 1) + s + 1, j * (sub + 1) + s + 1)
            for j in range(6)
            for s in range(sub)
        ]
        under = [(x, y, z - 0.008) for x, y, z in verts]
        len(verts)
        mesh(verts, faces, cols[k % 2])
        mesh(under, [tuple(reversed(f)) for f in faces], "#2b1f8f")
        t = 2 * math.pi * k / n - math.pi / 2 - math.pi / n
        tube(
            [
                (
                    R * math.sin(f * math.pi / 2) * math.cos(t),
                    R * math.sin(f * math.pi / 2) * math.sin(t),
                    top - 0.26 * (1 - math.cos(f * math.pi / 2)) - 0.004,
                )
                for f in (0.02, 0.25, 0.5, 0.75, 1)
            ],
            0.007,
            "#1a237e",
            6,
        )
    rod((0, 0, 0.1), (0, 0, top + 0.06), 0.013, "#90a4ae", metal=0.6)
    tube(
        [(0, 0, 0.2), (0, 0, 0.09), *arc((0.065, 0, 0.09), 0.065, 180, 360, "xz", 14)[1:], (0.13, 0, 0.13)],
        0.024,
        "#2f6f80",
        10,
    )


# ---------------------------------------------------------------- garments
def sleeves(z, x, end, r0, r1, colour, cuff=None, flat=0.55):
    """Both sleeves from the shoulder (x, z) to `end` (x, z)."""
    for s in (-1, 1):
        a = Vector((s * x, 0, z))
        b = Vector((s * end[0], 0, end[1]))
        mid = a.lerp(b, 0.5) + Vector((s * 0.012, 0, 0.012))
        limb([a, mid, b], [r0, (r0 + r1) / 2, r1], colour, flat)
        ball(r0, a, colour, scale=(1, flat, 1))
        if cuff:
            limb([b.lerp(mid, 0.22), b + (b - mid).normalized() * 0.005], [r1 * 1.12, r1 * 1.12], cuff, flat)


def neck(z, w, d, colour="#5d4037", rim=None, r=0.008):
    oval(0, 0, z, w, d, colour, h=0.006)
    if rim:
        loop((0, 0, z + 0.003), w, d, r, rim)


def tee(colour, trim):
    b = Body(
        [(0, 0.21, 0.07), (0.3, 0.195, 0.065), (0.47, 0.23, 0.07), (0.56, 0.21, 0.052), (0.62, 0.085, 0.035)], colour
    )
    neck(0.622, 0.072, 0.036, "#607d8b", trim, 0.012)
    return b


@model("t-shirt")
def t_shirt():
    tee("#b6e3ea", "#0288d1")
    sleeves(0.51, 0.19, (0.33, 0.4), 0.08, 0.06, "#b6e3ea", "#29b6f6")


@model("woman’s clothes")
def womans_clothes():
    c = "#cdaee8"
    b = Body([(0, 0.2, 0.07), (0.2, 0.145, 0.052), (0.38, 0.19, 0.075), (0.47, 0.185, 0.05), (0.53, 0.08, 0.035)], c)
    sleeves(0.43, 0.16, (0.29, 0.34), 0.072, 0.05, c, "#9575cd")
    neck(0.532, 0.068, 0.034, "#7e57c2")
    for s in (-1, 1):
        b.patch(
            [
                (0.455, s * 0.04 - 0.018, s * 0.04 + 0.018),
                (0.49, s * 0.055 - 0.05, s * 0.055 + 0.05),
                (0.528, s * 0.043 - 0.038, s * 0.043 + 0.038),
            ],
            WHITE,
            0.012,
        )
    for z in (0.4, 0.33, 0.26):
        b.dot(0, z, 0.012, "#7e57c2")


@model("shirt")
def shirt():
    c, d = "#5c9ded", "#2f6fc4"
    b = Body([(0, 0.2, 0.065), (0.3, 0.18, 0.06), (0.48, 0.22, 0.07), (0.58, 0.19, 0.05), (0.63, 0.085, 0.036)], c)
    sleeves(0.51, 0.18, (0.33, 0.32), 0.076, 0.05, c, d)
    neck(0.632, 0.066, 0.034, "#263a5e")
    for s in (-1, 1):
        verts = [
            (s * 0.006, -0.043, 0.625),
            (s * 0.085, -0.03, 0.67),
            (s * 0.11, -0.072, 0.58),
            (s * 0.035, -0.07, 0.565),
        ]
        v2 = [(x, y - 0.008, z) for x, y, z in verts]
        mesh(verts + v2, [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)], WHITE)
    b.patch([(0.01, -0.022, 0.022), (0.57, -0.022, 0.022)], "#8ec0f8", 0.004, 12)
    for z in (0.5, 0.4, 0.3, 0.2, 0.1):
        b.dot(0, z, 0.013, WHITE)
    b.line([(0.06, 0.43), (0.06, 0.34), (0.15, 0.34), (0.15, 0.43), (0.06, 0.43)], 0.0045, d, lift=0.002)


@model("running shirt")
def running_shirt():
    c = "#56c0e8"
    b = Body([(0, 0.19, 0.065), (0.28, 0.17, 0.058), (0.4, 0.19, 0.065), (0.47, 0.165, 0.045)], c, steps=20, n=64)
    for h in (0.225, 0.315):
        cut(b.o, h, 0.8)
    paint(b.o, "#ffca28", lambda p: abs((p.z - 0.27) - p.x * 0.8) < 0.045)
    for s in (-1, 1):
        limb([(s * 0.105, 0, 0.455), (s * 0.1, 0, 0.53), (s * 0.09, 0, 0.61)], [0.043, 0.032, 0.03], c, 0.9)
        tube(
            [(s * 0.062, -0.022, 0.61), (s * 0.063, -0.03, 0.53), (s * 0.052, -0.046, 0.474), (0, -0.048, 0.455)],
            0.01,
            "#1565c0",
        )
        tube(
            [
                (s * 0.119, -0.012, 0.61),
                (s * 0.131, -0.018, 0.53),
                (s * 0.145, -0.022, 0.465),
                (s * 0.178, -0.025, 0.415),
            ],
            0.009,
            "#1565c0",
        )
    torus(0.19, 0.009, (0, 0, 0.005), "#1565c0", sides=40).scale = (1, 0.34, 1)


@model("coat")
def coat():
    c, d, btn = "#d3a86a", "#a8783f", "#5d4037"
    b = Body(
        [
            (0, 0.27, 0.1),
            (0.42, 0.18, 0.075),
            (0.52, 0.19, 0.082),
            (0.76, 0.24, 0.09),
            (0.85, 0.2, 0.065),
            (0.9, 0.085, 0.045),
        ],
        c,
        steps=30,
    )
    sleeves(0.8, 0.2, (0.37, 0.36), 0.085, 0.058, c, d)
    neck(0.902, 0.075, 0.043, "#6d4c2f")
    for s in (-1, 1):
        b.patch(
            [
                (0.56, s * 0.02 - 0.005, s * 0.02 + 0.005),
                (0.78, s * 0.08 - 0.055, s * 0.08 + 0.055),
                (0.82, s * 0.07 - 0.028, s * 0.07 + 0.028),
                (0.895, s * 0.05 - 0.038, s * 0.05 + 0.038),
            ],
            d,
            0.016,
        )
    b.line([(0.012, 0.01), (0.012, 0.56)], 0.006, d)
    Body([(0.45, 0.19, 0.087), (0.51, 0.198, 0.092)], d, steps=2)
    box((0.055, 0.02, 0.066), (0.015, -0.098, 0.48), btn, bevel=0.006)
    for z in (0.62, 0.34, 0.22):
        for x in (-0.055, 0.065):
            b.dot(x, z, 0.018, btn)
    for s in (-1, 1):
        b.line([(s * 0.09, 0.3), (s * 0.18, 0.25)], 0.009, d)


@model("lab coat")
def lab_coat():
    c, line, shade = "#f7f9fa", "#8aa9bd", "#d9e4ea"
    b = Body(
        [(0, 0.215, 0.075), (0.45, 0.17, 0.065), (0.7, 0.215, 0.08), (0.8, 0.18, 0.06), (0.86, 0.082, 0.04)],
        c,
        steps=30,
    )
    sleeves(0.75, 0.175, (0.3, 0.27), 0.074, 0.05, c, shade)
    neck(0.862, 0.072, 0.038, "#5f8fb0", line, 0.006)
    b.patch([(0.6, -0.008, 0.008), (0.855, -0.06, 0.06)], "#5f8fb0", 0.003)
    for s in (-1, 1):
        b.line(
            [(0.01, 0.6), (s * 0.105, 0.76), (s * 0.075, 0.775), (s * 0.095, 0.815), (s * 0.062, 0.858)],
            0.007,
            line,
            lift=0.004,
        )
        b.line(
            [(s * 0.06, 0.29), (s * 0.155, 0.29), (s * 0.155, 0.19), (s * 0.06, 0.19), (s * 0.06, 0.29)], 0.005, line
        )
    b.line([(0.012, 0.008), (0.012, 0.6)], 0.005, line)
    b.line([(0.05, 0.66), (0.14, 0.66), (0.14, 0.58), (0.05, 0.58), (0.05, 0.66)], 0.005, line)
    for x, col in ((0.075, "#1565c0"), (0.1, "#e53935")):
        b.line([(x, 0.625), (x, 0.69)], 0.007, col, lift=0.006)
    for z in (0.54, 0.43, 0.32, 0.21):
        b.dot(-0.02, z, 0.013, line)


@model("martial arts uniform")
def gi():
    c, line, belt = "#f2f2f2", "#aab1b6", "#33363a"
    b = Body(
        [(0.45, 0.21, 0.085), (0.62, 0.17, 0.07), (0.82, 0.22, 0.083), (0.92, 0.18, 0.06), (0.97, 0.085, 0.04)],
        c,
        steps=26,
    )
    sleeves(0.86, 0.175, (0.39, 0.65), 0.085, 0.07, c, "#dde1e4", 0.6)
    neck(0.972, 0.07, 0.035, "#8d99a0")
    for s in (-1, 1):
        limb([(s * 0.085, 0, 0.5), (s * 0.105, 0, 0.27), (s * 0.12, 0, 0.03)], [0.098, 0.08, 0.065], c, 0.65)
    b.line([(-0.065, 0.965), (0.02, 0.79), (0.115, 0.66)], 0.02, line, lift=0.002)
    b.line([(0.065, 0.965), (-0.01, 0.8)], 0.02, line, lift=0.002)
    Body([(0.595, 0.19, 0.082), (0.66, 0.19, 0.082)], belt, steps=2)
    ball(0.035, (0, -0.092, 0.625), belt, scale=(1.3, 0.6, 1))
    for s in (-1, 1):
        tube([(0, -0.098, 0.62), (s * 0.045, -0.115, 0.54), (s * 0.085, -0.11, 0.43)], 0.019, belt)


@model("dress")
def dress():
    blue, dark = "#1565c0", "#0d47a1"
    n, rings = 64, []
    for z, w, d, ruf in (
        (0, 0.29, 0.2, 0.1),
        (0.2, 0.22, 0.15, 0.08),
        (0.4, 0.14, 0.092, 0.045),
        (0.54, 0.095, 0.062, 0),
        (0.66, 0.13, 0.082, 0),
        (0.73, 0.135, 0.07, 0),
        (0.76, 0.11, 0.045, 0),
    ):
        rings.append(
            [
                (w * (1 + ruf * math.cos(10 * t)) * math.cos(t), d * (1 + ruf * math.cos(10 * t)) * math.sin(t), z)
                for t in (2 * math.pi * i / n for i in range(n))
            ]
        )
    loft(rings, blue)
    Body([(0.525, 0.099, 0.066), (0.565, 0.106, 0.07)], "#4fc3f7", steps=2, p=2)
    for s in (-1, 1):
        tube(
            [(s * 0.08, -0.035, 0.745), (s * 0.085, -0.02, 0.83), (s * 0.085, 0.02, 0.83), (s * 0.08, 0.035, 0.745)],
            0.014,
            dark,
        )
    oval(0, 0, 0.761, 0.065, 0.033, dark)


def legs(z_top, z_end, x_end, r0, r1, colour, x0=0.07, flat=0.72):
    for s in (-1, 1):
        limb(
            [(s * x0, 0, z_top), (s * (x0 + x_end) / 2, 0, (z_top + z_end) / 2), (s * x_end, 0, z_end)],
            [r0, (r0 + r1) / 2, r1],
            colour,
            flat,
        )


@model("jeans")
def jeans():
    c, d, stitch = "#2457b3", "#16408c", "#ffb74d"
    b = Body([(0.74, 0.14, 0.075), (0.84, 0.172, 0.082), (0.96, 0.15, 0.07)], c, steps=10)
    legs(0.8, 0.02, 0.105, 0.083, 0.058, c, 0.078)
    Body([(0.93, 0.158, 0.076), (0.975, 0.156, 0.075)], d, steps=2)
    for s in (-1, 1):
        b.line([(s * 0.06, 0.928), (s * 0.085, 0.875), (s * 0.15, 0.86)], 0.0055, stitch, lift=0.002)
        limb([(s * 0.1043, 0, 0.065), (s * 0.106, 0, 0.0)], [0.062, 0.062], "#6fa8f5", 0.74)
    b.line([(0, 0.93), (0, 0.8), (-0.008, 0.77)], 0.0045, stitch, lift=0.002)
    b.line([(0, 0.82), (0.033, 0.84), (0.036, 0.928)], 0.0035, stitch, lift=0.002)
    b.dot(0, 0.953, 0.014, GOLD)


@model("shorts")
def shorts():
    c, dark, wave = "#29b6f6", "#1a3fae", "#69e0c0"
    b = Body([(0.21, 0.165, 0.075), (0.28, 0.19, 0.085), (0.4, 0.17, 0.072)], c, steps=10)
    legs(0.26, 0.0, 0.128, 0.092, 0.1, c, 0.085, 0.75)
    Body([(0.37, 0.176, 0.078), (0.43, 0.174, 0.077)], dark, steps=2)
    for s in (-1, 1):
        limb([(s * 0.1246, 0, 0.022), (s * 0.129, 0, -0.008)], [0.103, 0.103], dark, 0.76)
        pts = []
        for i in range(48):
            t = 2 * math.pi * i / 48
            pts.append((s * 0.122 + 0.099 * math.cos(t), 0.076 * math.sin(t), 0.05 + 0.012 * math.sin(8 * t)))
        tube(pts, 0.009, wave, closed=True)
        tube(
            [(0, -0.084, 0.39), (s * 0.028, -0.092, 0.385), (s * 0.022, -0.092, 0.37), (0, -0.084, 0.39)], 0.004, WHITE
        )
        tube([(0, -0.084, 0.39), (s * 0.014, -0.096, 0.33)], 0.004, WHITE)
    b.line([(0, 0.32), (0, 0.22)], 0.0045, dark)


def bottoms(rows, colour, trim, top):
    """Briefs seen as cloth: a narrow gusset widening in hollow curves round the leg openings."""
    b = Body(rows, colour, steps=30, n=48, p=2.3)
    for s in (-1, 1):
        zs = [rows[0][0] + (top - rows[0][0]) * i / 16 for i in range(17)]
        tube([(s * lerp(rows, z)[0], 0, z) for z in zs], 0.008, trim)
    return b


@model("briefs")
def briefs():
    c, band, trim = "#0288d1", "#29b6f6", "#0d3c78"
    b = bottoms(
        [
            (0, 0.035, 0.03),
            (0.025, 0.04, 0.045),
            (0.055, 0.058, 0.058),
            (0.085, 0.095, 0.068),
            (0.115, 0.165, 0.072),
            (0.21, 0.158, 0.068),
        ],
        c,
        trim,
        0.115,
    )
    Body([(0.185, 0.165, 0.074), (0.228, 0.164, 0.073)], band, steps=2, p=2.3)
    oval(0, 0, 0.229, 0.145, 0.06, "#0a2f5c")
    loop((0, 0, 0.229), 0.154, 0.066, 0.006, band)
    b.line([(0.045, 0.18), (0.035, 0.09), (0.0, 0.06)], 0.006, band, lift=0.001)
    b.line([(-0.045, 0.18), (-0.035, 0.09), (0.0, 0.06)], 0.006, band, lift=0.001)


@model("bikini")
def bikini():
    red, dark, dot = "#ff5252", "#c62828", "#ffcdd2"
    b = bottoms(
        [
            (0, 0.028, 0.025),
            (0.025, 0.034, 0.04),
            (0.055, 0.058, 0.055),
            (0.085, 0.105, 0.065),
            (0.11, 0.165, 0.07),
            (0.14, 0.162, 0.068),
        ],
        red,
        dark,
        0.11,
    )
    Body([(0.122, 0.168, 0.073), (0.147, 0.166, 0.071)], red, steps=2, p=2.3)
    oval(0, 0, 0.148, 0.148, 0.058, "#8e1b1b")
    loop((0, 0, 0.148), 0.157, 0.064, 0.006, dark)
    for x, z in ((-0.09, 0.095), (-0.03, 0.085), (0.04, 0.1), (0.1, 0.09), (0, 0.045), (0.07, 0.06), (-0.065, 0.062)):
        b.dot(x, z, 0.01, dot)
    # top: two domed triangle cups, a band and a halter
    for s in (-1, 1):
        base = [(s * 0.008, -0.07, 0.29), (s * 0.155, -0.04, 0.29), (s * 0.07, -0.05, 0.42)]
        apex = (s * 0.075, -0.115, 0.32)
        back = [(x, y + 0.02, z) for x, y, z in base]
        mesh(
            [*base, apex, *back],
            [(0, 1, 3), (1, 2, 3), (2, 0, 3), (4, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 4, 0)],
            red,
        )
        for p in ((s * 0.05, -0.1, 0.315), (s * 0.105, -0.085, 0.317), (s * 0.072, -0.086, 0.36)):
            ball(0.009, p, dot, sides=8)
        tube([base[2], (s * 0.04, -0.02, 0.49), (0, 0.02, 0.51)], 0.006, dark)
    tube(
        [(0.162 * math.cos(t), -0.005 + 0.065 * math.sin(t), 0.287) for t in (2 * math.pi * i / 36 for i in range(36))],
        0.0075,
        dark,
        closed=True,
    )
    for s in (-1, 1):
        tube([(0, -0.07, 0.3), (s * 0.02, -0.078, 0.33), (s * 0.025, -0.075, 0.3), (0, -0.072, 0.3)], 0.004, dark)


@model("one-piece swimsuit")
def swimsuit():
    blue, teal, navy = "#0291e8", "#00796b", "#1f3f8a"
    b = Body(
        [
            (0, 0.032, 0.035),
            (0.05, 0.065, 0.055),
            (0.13, 0.155, 0.08),
            (0.2, 0.165, 0.082),
            (0.33, 0.115, 0.062),
            (0.47, 0.16, 0.085),
            (0.55, 0.14, 0.055),
        ],
        blue,
        steps=24,
        n=64,
        p=2.3,
    )
    for h in (0.29, 0.245, 0.185):
        cut(b.o, h, -1.3)

    def f(p):
        return p.z - (0.27 - 1.3 * p.x)

    paint(b.o, teal, lambda p: f(p) > 0.02)
    paint(b.o, "#56c8c0", lambda p: -0.025 < f(p) <= 0.02)
    paint(b.o, navy, lambda p: -0.085 < f(p) <= -0.025)
    for s in (-1, 1):
        limb([(s * 0.098, 0, 0.53), (s * 0.085, 0, 0.66)], [0.033, 0.022], teal, 0.9)
        tube(
            [(s * 0.06, -0.02, 0.65), (s * 0.06, -0.04, 0.58), (s * 0.035, -0.054, 0.545), (0, -0.056, 0.535)],
            0.008,
            navy,
        )
        b.line([(s * 0.155, 0.17), (s * 0.085, 0.11), (s * 0.04, 0.02)], 0.009, navy)


@model("safety vest")
def safety_vest():
    orange, yellow, edge = "#ff9100", "#ffee00", "#55585c"
    b = Body([(0, 0.21, 0.085), (0.3, 0.19, 0.075), (0.4, 0.195, 0.078), (0.45, 0.17, 0.062)], orange, steps=45, n=64)
    paint(b.o, yellow, lambda p: 0.09 < p.z < 0.135 or 0.19 < p.z < 0.235)
    for s in (-1, 1):
        limb([(s * 0.11, 0, 0.44), (s * 0.105, 0, 0.52), (s * 0.095, 0, 0.6)], [0.062, 0.048, 0.043], orange, 0.55)
        tube(
            [(s * 0.115, -0.051, 0.24), (s * 0.115, -0.063, 0.4), (s * 0.112, -0.05, 0.48), (s * 0.097, -0.036, 0.6)],
            0.019,
            yellow,
        )
        tube([(s * 0.058, -0.02, 0.605), (s * 0.052, -0.04, 0.5), (s * 0.015, -0.075, 0.33)], 0.009, edge)
        tube(
            [(s * 0.135, -0.008, 0.6), (s * 0.152, -0.014, 0.52), (s * 0.167, -0.02, 0.45), (s * 0.192, -0.015, 0.39)],
            0.008,
            edge,
        )
    b.patch([(0.33, -0.006, 0.006), (0.448, -0.06, 0.06)], "#e64a19", 0.003)
    b.line([(0, 0.0), (0, 0.33)], 0.007, edge, lift=0.002)
    torus(0.21, 0.008, (0, 0, 0.004), edge, sides=48).scale = (1, 0.4, 1)


@model("kimono")
def kimono():
    pink, deep, navy, sash = "#ff9ec0", "#f06292", "#27357a", "#8fb8c8"
    b = Body(
        [(0, 0.2, 0.085), (0.55, 0.175, 0.07), (0.8, 0.19, 0.08), (0.9, 0.17, 0.055), (0.95, 0.08, 0.04)],
        pink,
        steps=30,
    )
    # deep hanging sleeves
    for s in (-1, 1):
        out = [(s * 0.14, 0.92), (s * 0.42, 0.82), (s * 0.43, 0.46), (s * 0.4, 0.43), (s * 0.24, 0.45), (s * 0.19, 0.7)]
        extrude(out if s > 0 else out[::-1], 0.07, pink, bevel=0.022)
        tube([(s * 0.427, -0.02, 0.8), (s * 0.435, -0.02, 0.47)], 0.014, deep)
    neck(0.952, 0.068, 0.035, "#8e3b5e")
    b.line([(-0.065, 0.945), (0.03, 0.76), (0.07, 0.69)], 0.019, navy, lift=0.002)
    b.line([(0.065, 0.945), (-0.015, 0.79)], 0.019, navy, lift=0.002)
    b.line([(-0.047, 0.95), (0.038, 0.78)], 0.007, WHITE, lift=0.012)
    Body([(0.56, 0.188, 0.086), (0.69, 0.192, 0.09)], sash, steps=3)
    Body([(0.612, 0.197, 0.094), (0.638, 0.198, 0.095)], navy, steps=1)
    box((0.09, 0.035, 0.05), (0, -0.098, 0.625), "#e8f4f8", bevel=0.012)
    b.line([(0.02, 0.01), (0.02, 0.55)], 0.006, deep)

    def flower(at, r):
        for i in range(5):
            a = math.radians(90 + 72 * i)
            ball(r, (at[0] + r * math.cos(a), at[1], at[2] + r * math.sin(a)), WHITE, scale=(1, 0.3, 1), sides=8)
        ball(r * 0.55, (at[0], at[1] - r * 0.25, at[2]), "#e91e63", scale=(1, 0.4, 1), sides=8)

    for x, z in ((-0.1, 0.16), (0.1, 0.3), (-0.07, 0.42), (0.11, 0.09), (-0.1, 0.8), (0.11, 0.84)):
        flower(b.front(x, z, 0.003), 0.022)
    for x, z in ((-0.33, 0.55), (0.32, 0.72), (0.34, 0.52), (-0.3, 0.76)):
        flower((x, -0.037, z), 0.022)


@model("sari")
def sari():
    teal, green, gold, red = "#26a69a", "#00796b", "#ffd54f", "#d32f2f"
    n, rings = 64, []
    for z, w, d, ruf in (
        (0, 0.25, 0.14, 0.07),
        (0.35, 0.19, 0.105, 0.05),
        (0.68, 0.16, 0.082, 0.02),
        (0.84, 0.13, 0.065, 0),
    ):
        rings.append(
            [
                (w * (1 + ruf * math.cos(12 * t)) * math.cos(t), d * (1 + ruf * math.cos(12 * t)) * math.sin(t), z)
                for t in (2 * math.pi * i / n for i in range(n))
            ]
        )
    loft(rings, teal)
    torus(0.254, 0.014, (0, 0, 0.022), gold, sides=64).scale = (1, 0.56, 1)
    torus(0.245, 0.01, (0, 0, 0.065), green, sides=64).scale = (1, 0.57, 1)
    # blouse
    Body([(0.83, 0.132, 0.067), (0.98, 0.165, 0.085), (1.08, 0.155, 0.06), (1.12, 0.075, 0.038)], red, steps=10)
    sleeves(1.04, 0.14, (0.25, 0.9), 0.055, 0.042, red, gold, 0.7)
    neck(1.122, 0.062, 0.032, "#7f1d1d", gold, 0.007)
    # the draped pallu: a broad sash from the right hip over the left shoulder and down the back
    path = [
        (-0.11, -0.095, 0.7),
        (-0.03, -0.108, 0.83),
        (0.05, -0.108, 0.96),
        (0.1, -0.08, 1.06),
        (0.115, -0.01, 1.12),
        (0.11, 0.075, 1.04),
        (0.09, 0.11, 0.8),
        (0.07, 0.14, 0.45),
    ]
    across = Vector((0.062, 0, -0.045))
    for off, col, lift in ((-0.55, teal, 0), (0.35, green, 0), (1.15, gold, 0.004)):
        pts = [Vector(p) + across * off + Vector((0, -lift if p[1] < 0 else lift, 0)) for p in path]
        tube(pts, 0.03 if col != gold else 0.012, col, 8)
    for x, z in ((-0.08, 0.25), (0.02, 0.2), (0.11, 0.28), (-0.03, 0.45), (0.08, 0.5), (-0.12, 0.13), (0.13, 0.12)):
        w, d = lerp([(0, 0.25, 0.14), (0.35, 0.19, 0.105), (0.68, 0.16, 0.082)], z)
        y = -d * math.sqrt(1 - (x / w) ** 2) * 1.04
        box((0.022, 0.016, 0.022), (x, y, z), gold, rot=(0, 45, 0))


@model("necktie")
def necktie():
    c, d = "#ffd23f", "#e8a400"
    extrude([(-0.02, 0.45), (0.02, 0.45), (0.048, 0.07), (0, 0), (-0.048, 0.07)], 0.012, c, bevel=0.004)
    extrude([(-0.036, 0.505), (0.036, 0.505), (0.022, 0.445), (-0.022, 0.445)], 0.03, c, bevel=0.007)
    for z in (0.12, 0.21, 0.3, 0.38):
        w = 0.048 - 0.028 * (z - 0.07) / 0.38
        rod((-w + 0.004, -0.007, z - 0.022), (w - 0.004, -0.007, z + 0.018), 0.005, d, 6)
    # the collar it hangs from
    rod((-0.05, 0.008, 0.515), (0.05, 0.008, 0.515), 0.012, "#dfe4e8")
    for s in (-1, 1):
        extrude(
            [(s * 0.012, 0.515), (s * 0.08, 0.55), (s * 0.095, 0.45), (s * 0.033, 0.47)][::s],
            0.02,
            WHITE,
            (0, 0.0, 0),
            bevel=0.003,
        )


@model("scarf")
def scarf():
    red, dark = "#f44336", "#c62828"
    for i, (z, col) in enumerate(((0.55, red), (0.525, dark), (0.5, red))):
        tube(
            [
                (0.1 * math.cos(t), 0.075 * math.sin(t), z + 0.018 * math.sin(t) + 0.008 * i * math.cos(t))
                for t in (2 * math.pi * k / 32 for k in range(32))
            ],
            0.03,
            col,
            10,
            closed=True,
        )

    def tail(x0, x1, z1, y, colour):
        limb_pts = [(x0, y, 0.5), ((x0 + x1) / 2, y - 0.008, (0.5 + z1) / 2), (x1, y, z1)]
        limb(limb_pts, [0.04, 0.05, 0.055], colour, 0.25)
        for k in range(5):
            x = x1 - 0.044 + 0.022 * k
            rod((x, y, z1 + 0.01), (x + (x1 - x0) * 0.12, y, z1 - 0.07), 0.007, colour, 6)
        for f in (0.82, 0.92):
            z = 0.5 + (z1 - 0.5) * f
            x = x0 + (x1 - x0) * f
            rod((x - 0.05, y - 0.016, z), (x + 0.05, y - 0.016, z), 0.006, "#ffab91", 6)

    tail(0.02, 0.05, 0.1, -0.098, red)
    tail(-0.04, -0.11, 0.24, -0.082, dark)
    ball(0.047, (-0.005, -0.08, 0.5), red, scale=(1.2, 0.7, 1))


@model("socks")
def socks():
    c, red, blue = "#dcecef", "#f4554a", "#64b5f6"
    for x, y in ((-0.075, 0.035), (0.07, -0.035)):
        path = [
            (x, y, 0.3),
            (x, y, 0.19),
            (x, y, 0.11),
            (x, y - 0.012, 0.07),
            (x, y - 0.05, 0.045),
            (x, y - 0.11, 0.036),
            (x, y - 0.14, 0.036),
        ]
        radii = [0.04, 0.036, 0.035, 0.042, 0.038, 0.036, 0.026]
        tube(path, radii, c, 16)
        ball(0.028, (x, y - 0.14, 0.036), blue, scale=(1.05, 1.1, 1))
        tube([(x, y - 0.115, 0.036), (x, y - 0.142, 0.036)], [0.0375, 0.029], blue, 16)
        ball(0.036, (x, y + 0.004, 0.072), blue, scale=(1.13, 1, 1))
        oval(x, y, 0.301, 0.033, 0.033, "#78909c")
        torus(0.038, 0.005, (x, y, 0.299), WHITE)
        for z, r in ((0.268, 0.039), (0.238, 0.0378)):
            cyl(r + 0.0015, 0.016, (x, y, z), red, sides=16)


@model("gloves")
def gloves():
    c, rib = "#78a9b8", "#4f8496"
    for s in (-1, 1):
        x = s * 0.075
        Body(
            [(0.0, 0.043, 0.02), (0.06, 0.04, 0.018), (0.11, 0.052, 0.02), (0.15, 0.052, 0.018), (0.163, 0.047, 0.012)],
            c,
            steps=10,
            cx=x,
            p=3,
        )
        # four fingers, then the thumb on the inner side
        for i, length in enumerate((0.066, 0.08, 0.074, 0.056)):
            fx = x + s * (-0.037 + 0.025 * i)
            top = (fx + s * (i - 1.5) * 0.006, 0, 0.155 + length)
            tube([(fx, 0, 0.14), top], [0.0125, 0.0115], c, 10)
            ball(0.0115, top, c, sides=10)
        tip = (x - s * 0.088, 0, 0.152)
        tube([(x - s * 0.028, 0, 0.065), (x - s * 0.064, 0, 0.1), tip], [0.021, 0.016, 0.0125], c, 10)
        ball(0.0125, tip, c, sides=10)
        Body([(-0.004, 0.046, 0.023), (0.052, 0.043, 0.021)], rib, steps=2, cx=x, p=3)
        for k in range(-2, 3):
            rod((x + k * 0.015, -0.022, 0.002), (x + k * 0.015, -0.021, 0.048), 0.003, c, 6)
