import math
import random

from kit import arc, ball, cyl, extrude, lathe, mesh, model, torus, tube
from mathutils import Vector

V = Vector
STEM = "#4f8a1f"
LEAF = "#6cae2c"
DARK = "#3f7f22"
BARK = "#8a5a48"


def blade(base, direction, length, width, colour, up=(0, 0, 1), lift=0.0, fold=0.0, th=None, shape="leaf", n=8):
    """A solid leaf or petal from `base` along `direction`; `lift` bends the tip towards `up`, `fold` raises the edges."""
    base, d, up = V(base), V(direction).normalized(), V(up).normalized()
    up = up - d * up.dot(d)
    up = up.normalized() if up.length > 1e-5 else d.orthogonal().normalized()
    side = d.cross(up).normalized()
    th = th or max(width * 0.08, length * 0.025)
    verts, faces = [], []
    for i in range(n + 1):
        t = i / n
        if shape == "leaf":  # pointed
            w = math.sin(math.pi * t**0.8) * (1 - 0.25 * t)
        elif shape == "petal":  # broad round end
            w = math.sin(math.pi * (0.06 + 0.9 * t**1.5)) ** 0.7
        elif shape == "notch":
            w = math.sin(math.pi * (0.05 + 0.82 * t**1.3)) ** 0.6
        else:  # thin grass
            w = (1 - t) ** 0.5 * min(1, 0.4 + 3 * t)
        w = max(w, 0.06) * width / 2
        c = base + d * length * t + up * lift * length * t * t
        e = up * fold * w
        verts += [c - side * w + e, c + up * th / 2, c + side * w + e, c - up * th / 2]
    for i in range(n):
        a, b = i * 4, i * 4 + 4
        for k in range(4):
            faces.append((a + k, a + (k + 1) % 4, b + (k + 1) % 4, b + k))
    faces += [(3, 2, 1, 0), tuple(n * 4 + k for k in range(4))]
    return mesh(verts, faces, colour)


def vein(base, direction, length, colour, up=(0, 0, 1), lift=0.0, r=0.002, off=0.002):
    base, d, up = V(base), V(direction).normalized(), V(up).normalized()
    up = (up - d * up.dot(d)).normalized()
    pts = [base + d * length * t + up * (lift * length * t * t + off) for t in (0, 0.25, 0.5, 0.75, 0.9)]
    tube(pts, [r, r, r * 0.8, r * 0.6, r * 0.3], colour, 6)


def frame(n):
    n = V(n).normalized()
    u = V((1, 0, 0))
    u = (u - n * u.dot(n)).normalized()
    v = n.cross(u)
    if v.z < 0:
        v = -v
    return n, u, v


def ring(
    centre,
    normal,
    count,
    length,
    width,
    colour,
    inner=0.0,
    lift=0.15,
    phase=90,
    shape="petal",
    fold=0.2,
    th=None,
    seg=8,
):
    """Petals radiating round `centre` in the plane facing `normal`."""
    n, u, v = frame(normal)
    out = []
    for i in range(count):
        a = math.radians(phase + 360 * i / count)
        d = u * math.cos(a) + v * math.sin(a)
        c = V(centre) + d * inner + n * (0.0006 * (i % 2))
        blade(c, d, length, width, colour, up=n, lift=lift, fold=fold, shape=shape, th=th, n=seg)
        out.append(d)
    return out


def disc(centre, normal, r, h, colour, sides=18):
    n = V(normal).normalized()
    c = V(centre)
    tube([c - n * h / 2, c + n * h / 2], r, colour, sides)


def dots(centre, normal, radius, count, r, colour):
    _n, u, v = frame(normal)
    for i in range(count):
        d = radius * math.sqrt((i + 0.5) / count)
        a = i * 2.39996
        ball(r, V(centre) + u * d * math.cos(a) + v * d * math.sin(a), colour, sides=8)


@model("blossom")
def blossom():
    n = (0, -1, 0.35)
    c = V((0, 0, 0.17))
    tube([(0, 0.02, 0), (0, 0.025, 0.09), c + V((0, 0.012, 0))], 0.006, STEM)
    ring(c + V((0, 0.008, 0)), n, 9, 0.075, 0.045, "#ffc400", lift=0.25)
    ring(c, n, 9, 0.055, 0.032, "#ffd740", lift=0.3, phase=110)
    disc(c, n, 0.03, 0.014, "#f28c28")
    dots(c + V(n).normalized() * 0.009, n, 0.022, 22, 0.0045, "#ffcc66")
    for s in (-1, 1):
        blade((0, 0.022, 0.05), (s, -0.2, 0.5), 0.07, 0.035, LEAF, up=(0, -0.6, 1), fold=0.3)


@model("bouquet")
def bouquet():
    tie = V((0, 0, 0.12))
    cols = ["#e8467c", "#ffb300", "#ff6a4d", "#9b7be8", "#c62839", "#ec407a", "#ffc400"]
    heads = [
        (-0.12, -0.02, 0.27),
        (-0.06, -0.05, 0.31),
        (0.0, -0.01, 0.35),
        (0.065, -0.04, 0.32),
        (-0.09, 0.04, 0.34),
        (0.03, 0.05, 0.36),
        (0.1, 0.03, 0.29),
    ]
    for i, (h, col) in enumerate(zip(heads, cols, strict=False)):
        h = V(h)
        d = (h - tie).normalized()
        tube([tie - d * 0.11, tie, h], 0.005, STEM)
        lathe_at = h - d * 0.008
        o = lathe([(0, 0), (0.022, 0.008), (0.03, 0.028), (0.027, 0.048), (0.016, 0.05), (0, 0.035)], col, sides=12)
        o.location = lathe_at
        o.rotation_euler = d.to_track_quat("Z", "Y").to_euler()
        for k in range(3):
            a = k * 2.094 + i
            side = d.orthogonal().normalized()
            side.rotate(__import__("mathutils").Quaternion(d, a))
            blade(h + side * 0.022 + d * 0.015, d + side * 0.1, 0.052, 0.028, col, up=side, lift=-0.1, fold=-0.4)
    for x, y, z in [
        (-0.15, 0.01, 0.22),
        (0.15, 0.0, 0.22),
        (0.12, -0.03, 0.26),
        (-0.03, 0.07, 0.3),
        (0.06, -0.06, 0.23),
    ]:
        blade(tie, V((x, y, z)) - tie, (V((x, y, z)) - tie).length * 1.1, 0.04, LEAF, up=(0, -1, 0), fold=0.4)
    for dz in (-0.008, 0.006):
        torus(0.018, 0.008, tie + V((0, 0, dz)), "#e8dfa8")
    for s in (-1, 1):
        blade(tie + V((0, -0.025, 0)), (s * 0.5, -0.2, -1), 0.07, 0.018, "#e8dfa8", up=(0, -1, 0))


def five_flower(c, n, size, petal, centre="#d81b60", mid="#ffb74d", edge=None):
    c = V(c)
    nn = V(n).normalized()
    if edge:
        ring(c - nn * size * 0.06, n, 5, size * 1.12, size * 0.98, edge, lift=0.18, shape="notch")
    ring(c, n, 5, size, size * 0.84, petal, lift=0.18, shape="notch")
    ring(c + nn * size * 0.08, n, 5, size * 0.4, size * 0.14, centre, lift=0.1, phase=126, shape="leaf")
    ball(size * 0.13, c + nn * size * 0.1, mid, sides=8)


@model("cherry blossom")
def cherry_blossom():
    tube(
        [(-0.02, 0, 0), (0.0, 0, 0.1), (-0.015, 0, 0.19), (0.02, 0, 0.28), (0.01, 0, 0.36)],
        [0.018, 0.015, 0.012, 0.008, 0.004],
        "#6d4638",
    )
    for a, b in [
        ((0.0, 0, 0.1), (0.13, -0.01, 0.2)),
        ((-0.015, 0, 0.19), (-0.14, 0, 0.27)),
        ((0.02, 0, 0.28), (0.11, 0, 0.34)),
    ]:
        tube([a, (V(a) + V(b)) / 2 + V((0, 0, -0.012)), b], [0.01, 0.007, 0.004], "#6d4638")
    for i, p in enumerate(
        [
            (0.13, -0.02, 0.2),
            (-0.14, -0.015, 0.27),
            (0.11, -0.015, 0.34),
            (0.01, -0.015, 0.365),
            (0.065, -0.025, 0.16),
            (-0.07, -0.025, 0.215),
            (-0.005, -0.03, 0.27),
        ]
    ):
        tube([(p[0] * 0.7, 0.004, p[2] - 0.025), (p[0], p[1] + 0.004, p[2])], 0.005, "#6d4638")
        five_flower(p, (0.25 * (-1) ** i, -1, 0.3), 0.045, "#ffb3cf" if i % 3 else "#ff9ebf")
    for p in [(-0.11, 0, 0.3), (0.085, 0, 0.23), (0.04, 0, 0.32)]:
        ball(0.011, p, "#f06292", sides=8)
        tube([(0.0, 0, p[2] - 0.07), p], 0.0035, "#6d4638")


@model("coral")
def coral():
    ball(0.13, (0, 0, 0.0), "#e9c98a", scale=(1.25, 0.9, 0.22))
    red = "#ff5e52"

    def limb(pts, r):
        tube(pts, [r, r * 0.9, r * 0.8][: len(pts)], red, 8)
        ball(r * 0.82, pts[-1], red, sides=8)

    limb([(0, 0, 0.01), (-0.01, 0, 0.12), (0.01, 0, 0.19)], 0.028)
    limb([(0.01, 0, 0.19), (-0.02, 0, 0.25), (-0.015, 0, 0.31)], 0.018)
    limb([(0.01, 0, 0.18), (0.05, -0.01, 0.23), (0.05, 0, 0.29)], 0.017)
    limb([(-0.008, 0, 0.09), (-0.08, 0, 0.14), (-0.1, 0, 0.24)], 0.022)
    limb([(-0.08, 0, 0.14), (-0.14, 0, 0.17), (-0.16, 0, 0.22)], 0.015)
    limb([(-0.01, 0, 0.11), (0.08, 0, 0.14), (0.13, 0, 0.21)], 0.022)
    limb([(0.11, 0, 0.18), (0.17, 0, 0.19), (0.19, 0, 0.24)], 0.014)
    for p in [
        (-0.01, -0.028, 0.08),
        (0, -0.025, 0.15),
        (-0.095, -0.022, 0.19),
        (0.1, -0.022, 0.17),
        (-0.018, -0.018, 0.25),
        (0.05, -0.022, 0.25),
    ]:
        ball(0.008, p, "#ffe0c2", sides=8)
    for x, h in [(-0.12, 0.085), (-0.085, 0.065), (-0.145, 0.055)]:
        lathe([(0, 0), (0.012, 0.005), (0.02, h), (0.012, h), (0, h - 0.025)], "#12cbb5", (x, -0.05, 0.005), sides=10)
    for k in range(7):
        a = math.radians(30 + 20 * k)
        tube(
            [(0.11, -0.05, 0.01), (0.11 + 0.07 * math.cos(a), -0.05 - 0.01 * (k % 2), 0.01 + 0.08 * math.sin(a))],
            [0.009, 0.007],
            "#7e62d6",
            6,
        )


def soft(o):
    """Shaded round rather than in flat facets."""
    for p in o.data.polygons:
        p.use_smooth = True
    return o


@model("deciduous tree")
def deciduous_tree():
    soft(tube([(0, 0, 0), (0, 0, 0.3), (0, 0, 1.1), (0, 0, 2.3)], [0.3, 0.2, 0.17, 0.1], BARK, 18))
    for a, b in [((0, 0, 1.3), (0.75, -0.1, 2.3)), ((0, 0, 1.1), (-0.65, -0.1, 2.0))]:
        soft(tube([a, b], [0.11, 0.06], BARK, 12))
    # A cloud of leaves: big soft clumps, with smaller ones breaking up the outline.
    for p, r, col in [
        ((0, 0.1, 3.15), 0.95, "#7cb342"),
        ((-0.85, 0, 2.65), 0.7, "#689f38"),
        ((0.9, 0, 2.72), 0.72, "#689f38"),
        ((-0.45, 0.1, 3.4), 0.66, "#8bc34a"),
        ((0.45, 0.05, 3.42), 0.68, "#8bc34a"),
        ((0.05, 0.3, 2.5), 0.72, "#558b2f"),
        ((0.05, -0.05, 3.75), 0.5, "#9ccc50"),
        ((-0.55, -0.45, 2.85), 0.46, "#8bc34a"),
        ((0.5, -0.5, 2.95), 0.44, "#9ccc50"),
        ((0.05, -0.55, 2.55), 0.42, "#7cb342"),
        ((-1.2, -0.05, 2.95), 0.36, "#7cb342"),
        ((1.25, 0.05, 3.05), 0.38, "#8bc34a"),
    ]:
        soft(ball(r, p, col, sides=24))


@model("evergreen tree")
def evergreen_tree():
    soft(cyl(0.16, 0.6, (0, 0, 0.3), BARK, sides=24))
    # Skirts of branches, each curving down to a scalloped hem.
    k, rings = 48, 5
    tiers = [(0.4, 1.08, 0.82), (0.78, 0.94, 0.8), (1.16, 0.8, 0.76), (1.54, 0.65, 0.72), (1.92, 0.5, 0.82)]
    for i, (z, r, h) in enumerate(tiers):
        verts = [(0, 0, z + h), (0, 0, z + 0.2)]
        for ring in range(1, rings + 1):
            t = ring / rings
            for j in range(k):
                a = 2 * math.pi * (j / k + i / 16)
                point = 0.5 + 0.5 * math.cos(8 * a)
                reach = r * t * (1 - 0.22 * t * (1 - point))
                verts.append((reach * math.cos(a), reach * math.sin(a), z + h * (1 - t) ** 1.5 - 0.09 * point * t**3))
        hem = 2 + (rings - 1) * k
        faces = []
        for j in range(k):
            n = (j + 1) % k
            faces.append((0, 2 + j, 2 + n))
            for ring in range(rings - 1):
                top, low = 2 + ring * k, 2 + (ring + 1) * k
                faces.append((top + j, low + j, low + n, top + n))
            faces.append((1, hem + n, hem + j))
        soft(mesh(verts, faces, "#1b8a3a" if i % 2 else "#14752f"))

def tree_leaf(base, direction, length, colour, vc, up, lift=0.12, width=0.62, veins=True):
    base, d = V(base), V(direction).normalized()
    blade(base, d, length, length * width, colour, up=up, lift=lift, fold=0.12, th=length * 0.04, n=10)
    vein(base, d, length * 0.9, vc, up=up, lift=lift, r=length * 0.02, off=length * 0.028)
    if veins:
        u = V(up).normalized()
        u = (u - d * u.dot(d)).normalized()
        s = d.cross(u)
        for t in (0.25, 0.45, 0.63):
            for k in (-1, 1):
                a = base + d * length * t + u * (lift * length * t * t + length * 0.03)
                b = a + (d * 0.13 + s * k * width * 0.3) * length + u * length * 0.008
                tube([a, b], [length * 0.012, length * 0.005], vc, 5)


@model("fallen leaf")
def fallen_leaf():
    d = V((0.8, 0.25, 0.55))
    base = V((-0.06, 0, 0.012))
    tree_leaf(base, d, 0.15, "#c4673a", "#8d4328", (-0.25, -1, 0.55), lift=0.22)
    tube(
        [base + d.normalized() * 0.004, base + V((-0.03, -0.006, -0.008)), base + V((-0.045, -0.015, -0.012))],
        0.0045,
        "#8d4328",
    )


@model("flower")
def flower():
    c = V((0, 0, 0.2))
    tube([(0, 0, 0), c + V((0, 0.012, 0))], 0.008, STEM)
    ring(c, (0, -1, 0.15), 6, 0.075, 0.062, "#7e57c2", phase=90)
    disc(c + V((0, -0.008, 0)), (0, -1, 0.15), 0.027, 0.02, "#ffca28")
    for s in (-1, 1):
        blade((0, 0, 0.035), (s, 0, 0.45), 0.1, 0.055, LEAF, up=(0, -1, 0.4), fold=0.2)


def heart_leaflet(c, n, a, size, colour, light, count_wide):
    _, u, v = frame(n)
    d = u * math.cos(a) + v * math.sin(a)
    s = u * -math.sin(a) + v * math.cos(a)
    nn = V(n).normalized()
    k = 0.85 if count_wide else 1.0
    pts = [
        (0, 0),
        (0.36, 0.38),
        (0.66, 0.6),
        (0.94, 0.58),
        (1.09, 0.39),
        (1.09, 0.17),
        (0.88, 0),
        (1.09, -0.17),
        (1.09, -0.39),
        (0.94, -0.58),
        (0.66, -0.6),
        (0.36, -0.38),
    ]
    pts = [(x, y * k) for x, y in pts]
    th = size * 0.08
    verts = [
        V(c) + d * x * size + s * y * size + nn * (th * side + abs(y) * size * 0.18)
        for side in (0.5, -0.5)
        for x, y in pts
    ]
    m = len(pts)
    faces = [tuple(range(m)), tuple(range(2 * m - 1, m - 1, -1))]
    faces += [(i, i + m, (i + 1) % m + m, (i + 1) % m) for i in range(m)]
    mesh(verts, faces, colour)
    tube([V(c) + nn * th, V(c) + d * size * 0.7 + nn * th], [size * 0.035, size * 0.012], light, 5)


def clover(count, size, colour, phase, light):
    c = V((0, 0, 0.14))
    n = (0, -0.8, 0.6)
    tube([(0.035, 0.01, 0), (0.008, 0.008, 0.06), (0, 0.004, 0.11), c], 0.005, "#4c8c1e")
    for i in range(count):
        heart_leaflet(c, n, math.radians(phase + 360 * i / count), size, colour, light, count == 4)
    ball(size * 0.1, c, light, sides=8)


@model("four leaf clover")
def four_leaf_clover():
    clover(4, 0.062, "#76b82a", 45, "#b5d955")


@model("shamrock")
def shamrock():
    clover(3, 0.072, "#43a02d", 90, "#8bc34a")


@model("herb")
def herb():
    pts = [V((-0.03, 0, 0)), V((-0.015, 0, 0.07)), V((0.005, 0, 0.14)), V((0.04, 0, 0.21))]
    tube(pts, [0.006, 0.005, 0.004, 0.003], "#4c8c1e")
    for k, (i, sx, sz) in enumerate([(1, -1, 0.5), (1, 1, 0.15), (2, -1, 0.85), (2, 1, 0.45)]):
        blade(
            pts[i],
            (sx, -0.1 if k % 2 else 0.1, sz),
            0.1,
            0.045,
            "#5ea626" if k % 2 else "#4c8c1e",
            up=(0, -1, 0.3),
            fold=0.25,
        )
    blade(pts[3], (0.6, 0, 1), 0.085, 0.04, "#7cbf35", up=(0, -1, 0.3), fold=0.25)


@model("hibiscus")
def hibiscus():
    n = V((0, -0.85, 0.5)).normalized()
    c = V((0, 0, 0.08))
    for d in [(-1, 0, -0.55), (1, 0, -0.55), (0.15, 0.2, -1)]:
        blade(c - n * 0.002, d, 0.11, 0.065, "#2e7d32", up=n, fold=0.2)
    ring(c, n, 5, 0.095, 0.1, "#ec4a8b", lift=0.3, shape="notch", phase=90)
    ring(c + n * 0.006, n, 5, 0.05, 0.035, "#c2185b", lift=0.25, phase=90)
    _, u, v = frame(n)
    tip = c + n * 0.07 + v * 0.05 - u * 0.035
    tube([c, c + n * 0.045 + v * 0.015 - u * 0.008, tip], [0.008, 0.005, 0.004], "#f4a020")
    for i in range(12):
        t = 0.55 + 0.04 * i
        a = i * 2.4
        ball(0.0062, c.lerp(tip, t) + u * 0.008 * math.cos(a) + v * 0.008 * math.sin(a), "#ffd233", sides=8)


@model("hyacinth")
def hyacinth():
    tube([(0, 0, 0), (0, 0, 0.29)], 0.01, "#558b2f")
    for row in range(8):
        z = 0.11 + row * 0.024
        r = 0.04 * (1 - row * 0.075)
        for k in range(6):
            a = k * math.pi / 3 + row * 0.55
            d = V((math.cos(a), math.sin(a), 0.1))
            p = V((0, 0, z)) + d * r
            tube([(0, 0, z - 0.01), p], 0.004, "#6a4fc0", 5)
            ring(
                p,
                d,
                5,
                0.022 * (1 - row * 0.04),
                0.012,
                "#9575e8" if (k + row) % 2 else "#7352cf",
                lift=0.3,
                shape="leaf",
                seg=3,
            )
            ball(0.0045, p + d.normalized() * 0.003, "#d9ccff", sides=6)
    ball(0.016, (0, 0, 0.3), "#8a6ad8", scale=(1, 1, 1.3), sides=8)
    for d, length, col in [
        ((-0.55, -0.2, 1), 0.2, "#7cb342"),
        ((0.55, -0.2, 1), 0.18, "#7cb342"),
        ((0.2, 0.5, 1), 0.17, "#4c8c2a"),
    ]:
        blade((0, 0, 0.005), d, length, 0.042, col, up=(0, -1, 0.3), fold=0.5)


@model("leaf")
def leaf():
    d = V((0.65, 0, 0.75))
    base = V((-0.05, 0, 0.035))
    tree_leaf(base, d, 0.15, "#5aab2e", "#c5e68a", (0, -1, 0.35), lift=0.05, width=0.66)
    tube([base, base - d.normalized() * 0.045], 0.0045, "#3f7f22")


@model("leaf fluttering in wind")
def leaf_wind():
    # two tumbling bent leaves carried on one curling gust of air
    for base, d, length in [((-0.04, 0, 0.165), (1, 0, 0.55), 0.13), ((-0.02, 0, 0.04), (1, 0, 0.15), 0.145)]:
        tree_leaf(base, d, length, "#8bc34a", "#d4eb8a", (0, -1, 0.45), lift=0.3, width=0.6, veins=False)
        b = V(base)
        tube([b, b - V(d).normalized() * 0.025 + V((0, 0, -0.006))], 0.0035, "#5e9424")
    # smooth curling streaks of air beside the leaves
    for x, z, size in [(-0.1, 0.2, 1.0), (-0.085, 0.09, 1.15), (0.04, 0.0, 0.8)]:
        pts = [
            V((x - 0.07 * size, 0, z - 0.035 * size)),
            V((x - 0.045 * size, 0, z - 0.012 * size)),
            V((x - 0.015 * size, 0, z)),
        ]
        pts += arc((x - 0.01 * size, 0, z + 0.022 * size), 0.022 * size, -90, 180, "xz", 14)
        radii = [0.0015 + 0.003 * math.sin(math.pi * i / (len(pts) - 1)) for i in range(len(pts))]
        tube(pts, radii, "#8fd3f4", 6)


@model("leafless tree")
def leafless_tree():
    col = "#86574a"
    tube([(0, 0, 0), (0, 0, 0.25), (0.02, 0, 0.9), (-0.03, 0, 1.6)], [0.34, 0.22, 0.18, 0.13], col, 10)

    def br(pts, r):
        tube(pts, [r * (1 - 0.7 * i / (len(pts) - 1)) for i in range(len(pts))], col, 8)

    br([(0.02, 0, 0.9), (-0.6, -0.1, 1.35), (-0.95, -0.1, 1.5), (-1.4, -0.1, 1.55)], 0.12)
    br([(-0.6, -0.1, 1.35), (-0.85, -0.1, 1.85), (-0.85, -0.1, 2.2)], 0.07)
    br([(-0.03, 0, 1.5), (-0.4, 0.1, 2.05), (-0.35, 0.15, 2.5), (-0.55, 0.15, 2.9)], 0.13)
    br([(-0.37, 0.12, 2.25), (-0.05, 0.1, 2.6), (0.0, 0.1, 2.95)], 0.06)
    br([(-0.03, 0, 1.55), (0.45, -0.05, 2.0), (0.55, -0.05, 2.45), (0.45, -0.05, 2.85)], 0.12)
    br([(0.01, 0, 1.1), (0.65, 0.05, 1.5), (1.05, 0.05, 1.95), (1.45, 0.05, 2.1)], 0.11)
    br([(0.52, -0.05, 2.3), (0.95, -0.05, 2.55), (1.05, -0.05, 2.85)], 0.055)
    br([(0.85, 0.05, 1.72), (1.4, 0.05, 1.6)], 0.05)
    br([(0, 0, 1.2), (0.1, 0.55, 1.8), (0.15, 0.9, 2.1)], 0.09)
    br([(0, 0, 1.4), (-0.1, -0.5, 1.9), (-0.05, -0.75, 2.35)], 0.08)


@model("lotus")
def lotus():
    for x, y, r, col in [(-0.11, 0.02, 0.1, "#3f9142"), (0.11, 0.05, 0.095, "#55a84a"), (0.04, -0.09, 0.08, "#4a9c46")]:
        pts = [(x, y)] + [
            (x + r * math.cos(math.radians(a)), y + r * math.sin(math.radians(a))) for a in range(-65, 286, 25)
        ]
        extrude(pts, 0.008, col, plane="xy", at=(0, 0, 0.004 + r * 0.01))
    c = V((0, 0, 0.012))
    cyl(0.04, 0.035, c + V((0, 0, 0.012)), "#f48fb1")
    for count, tilt, length, w, col, ph in [
        (9, 0.25, 0.14, 0.062, "#f58aa0", 90),
        (8, 0.8, 0.12, 0.058, "#ff9fb4", 112),
        (7, 1.9, 0.095, 0.048, "#ffc1cc", 90),
    ]:
        for i in range(count):
            a = math.radians(ph + 360 * i / count)
            d = V((math.cos(a), math.sin(a), tilt)).normalized()
            blade(
                c + V((math.cos(a), math.sin(a), 0)) * 0.025 + V((0, 0, 0.015)),
                d,
                length,
                w,
                col,
                up=(-math.cos(a), -math.sin(a), 1),
                lift=0.3,
                fold=0.5,
            )
    lathe([(0, 0), (0.018, 0), (0.033, 0.055), (0, 0.06)], "#ffd233", c + V((0, 0, 0.02)))
    for i in range(9):
        r = 0.022 * math.sqrt(i / 9)
        ball(0.0055, c + V((r * math.cos(i * 2.4), r * math.sin(i * 2.4), 0.08)), "#f59f00", sides=8)


@model("maple leaf")
def maple_leaf():
    half = [
        (0, 1.0),
        (0.09, 0.8),
        (0.21, 0.85),
        (0.17, 0.52),
        (0.25, 0.46),
        (0.42, 0.66),
        (0.47, 0.55),
        (0.7, 0.6),
        (0.62, 0.37),
        (0.72, 0.3),
        (0.42, 0.07),
        (0.48, -0.07),
        (0.1, -0.02),
        (0.025, -0.08),
    ]
    outline = half + [(-x, y) for x, y in reversed(half[1:])]
    s = 0.11
    z0 = 0.05
    len(outline)
    # gradient: inner star orange-yellow, outer red
    for k, col, depth in [(1.0, "#e53212", 0.006), (0.74, "#ff7a14", 0.009), (0.45, "#ffaa14", 0.012)]:
        extrude([(x * s * k, z0 + ((y - 0.2) * k + 0.2) * s) for x, y in outline], depth, col)
    for tx, tz in [(0, 0.85), (0.55, 0.53), (-0.55, 0.53), (0.37, 0.02), (-0.37, 0.02)]:
        tube([(0, -0.0065, z0 + 0.08 * s), (tx * s, -0.0065, z0 + tz * s)], [0.0022, 0.0007], "#c4501a", 6)
    tube([(0, 0, z0 + 0.0), (0.002, 0, z0 - 0.03), (0.007, 0, z0 - 0.05)], 0.0035, "#8d3b1c")


@model("mushroom")
def mushroom():
    lathe([(0, 0), (0.036, 0.002), (0.032, 0.03), (0.026, 0.085), (0, 0.09)], "#ead6ae")
    R, H, z = 0.085, 0.07, 0.075
    prof = (
        [(0, z + 0.008), (R * 0.9, z)]
        + [(R * math.cos(a), z + 0.008 + H * math.sin(a)) for a in [math.radians(t) for t in range(0, 90, 12)]]
        + [(0, z + 0.008 + H)]
    )
    lathe(prof, "#f4511e", sides=24)
    for az, el, r in [
        (-90, 25, 0.016),
        (-135, 50, 0.012),
        (-50, 52, 0.014),
        (-90, 72, 0.012),
        (-20, 18, 0.012),
        (-160, 20, 0.012),
        (30, 45, 0.015),
        (100, 30, 0.015),
        (160, 55, 0.013),
        (90, 75, 0.01),
    ]:
        a, e = math.radians(az), math.radians(el)
        p = V((R * math.cos(e) * math.cos(a), R * math.cos(e) * math.sin(a), z + 0.008 + H * math.sin(e)))
        nr = V((p.x / R**2, p.y / R**2, (p.z - z - 0.008) / H**2)).normalized()
        disc(p, nr, r, 0.006, "#ffffff", 12)


@model("potted plant")
def potted_plant():
    lathe(
        [(0, 0), (0.07, 0), (0.1, 0.12), (0.112, 0.12), (0.112, 0.15), (0.095, 0.15), (0.092, 0.135), (0, 0.135)],
        "#e0603a",
    )
    cyl(0.094, 0.01, (0, 0, 0.136), "#5d4037", sides=20)
    specs = [
        (0, 0, 0.27, "#2e7d32"),
        (90, 0.45, 0.22, "#2e7d32"),
        (-60, 0.35, 0.2, "#43a047"),
        (10, 0.14, 0.2, "#66bb44"),
        (170, 0.14, 0.2, "#66bb44"),
        (-130, 0.18, 0.18, "#8bc34a"),
        (-50, 0.12, 0.17, "#8bc34a"),
        (50, 0.3, 0.21, "#43a047"),
        (130, 0.3, 0.21, "#43a047"),
    ]
    for i, (az, out, h, col) in enumerate(specs):
        a = math.radians(az)
        d = V((math.cos(a), math.sin(a), 0))
        reach = 0.19 if i else 0.01
        p0 = V((0, 0, 0.135)) + d * 0.02
        p2 = V((0, 0, 0.135 + h * (1 - out * 0.6))) + d * reach * (1 - out)
        p1 = (p0 + p2) / 2 + V((0, 0, 0.06))
        pts = [p0 * (1 - t) ** 2 + p1 * 2 * t * (1 - t) + p2 * t * t for t in (0, 0.2, 0.4, 0.6, 0.8, 1)]
        tube(pts, 0.003, col, 6)
        for j in range(1, 6):
            along = (pts[j] - pts[j - 1]).normalized()
            side = along.cross(V((-d.y, d.x, 0)) if i == 0 else V((0, 0, 1))).normalized()
            side = V((1, 0, 0)) if i == 0 else along.cross(V((0, 0, 1))).normalized()
            for s in (-1, 1):
                blade(pts[j], side * s + along * 0.7, 0.06 * (1 - j * 0.08), 0.02, col, up=(0, -0.3, 1))
        blade(pts[-1], pts[-1] - pts[-2], 0.04, 0.018, col, up=(0, -1, 0.3))


@model("rose")
def rose():
    top = V((0, 0, 0.2))
    tube([(0.008, 0, 0), (-0.004, 0, 0.09), top], 0.006, "#2e7d32")
    for z, s in [(0.05, 1), (0.085, -1), (0.125, 1), (0.155, -1)]:
        tube([(0, 0, z), (s * 0.018, 0, z + 0.007)], [0.005, 0.0004], "#6d4c2f", 6)
    for s, z in [(-1, 0.065), (1, 0.105)]:
        blade((0, 0, z), (s, -0.15, 0.35), 0.08, 0.042, "#388e3c", up=(0, -0.6, 1), fold=0.3)
    ball(0.02, top + V((0, 0, 0.005)), "#2e7d32", sides=10)
    for i in range(5):
        a = i * 1.2566 + 0.3
        blade(top, (math.cos(a), math.sin(a), -0.15), 0.052, 0.018, "#43a047", up=(0, 0, 1), lift=-0.4)
    lathe([(0, 0), (0.028, 0.008), (0.04, 0.03), (0.02, 0.05), (0, 0.055)], "#a80d22", top)
    for count, r0, length, w, ph, col, spread in [
        (5, 0.02, 0.082, 0.072, 0.4, "#d5112c", 0.33),
        (4, 0.014, 0.088, 0.058, 1.2, "#e8193a", 0.12),
        (3, 0.006, 0.086, 0.04, 0.2, "#b70d26", 0.02),
    ]:
        for i in range(count):
            a = ph + 2 * math.pi * i / count
            out = V((math.cos(a), math.sin(a), 0))
            blade(
                top + out * r0 + V((0, 0, 0.008)),
                out * spread + V((0, 0, 1)),
                length,
                w,
                col,
                up=out,
                lift=-0.15,
                fold=-0.75,
                shape="petal",
            )


@model("sheaf of rice")
def sheaf():
    rnd = random.Random(3)
    tie = V((0, 0, 0.2))
    for i in range(16):
        a = i * 2.39996
        r = math.sqrt((i + 0.5) / 16)
        d = V((math.cos(a) * r, math.sin(a) * r, 0))
        foot = d * 0.08
        neck = tie + d * 0.022
        top = V((d.x * 0.16, d.y * 0.12, 0.42 + rnd.uniform(-0.02, 0.04)))
        tip = top + V((d.x * 0.1 + 0.02 * (1 if d.x > 0 else -1), d.y * 0.07, -0.08))
        mid = (top + tip) / 2 + V((d.x * 0.03, 0, 0.045))
        tube([foot, neck, top], 0.0045, "#b5a22a", 6)
        ear = [top * (1 - t) ** 2 + mid * 2 * t * (1 - t) + tip * t * t for t in (0, 0.2, 0.4, 0.6, 0.8, 1)]
        tube(ear, 0.0028, "#d79b14", 5)
        for j in range(1, 5):
            along = (ear[j] - ear[j - 1]).normalized()
            side = along.orthogonal().normalized()
            for s in (-1, 1):
                p = ear[j] + side * s * 0.007
                o = ball(0.008, p, "#ffc526" if i % 3 else "#f2ae12", scale=(0.75, 0.75, 1.9), sides=5)
                o.rotation_euler = (along + side * s * 0.4).to_track_quat("Z", "Y").to_euler()
    for x, y, z in [(-0.19, -0.02, 0.36), (-0.13, -0.05, 0.44), (0.18, -0.03, 0.2), (-0.17, 0.03, 0.22)]:
        blade(
            tie,
            V((x, y, z)) - tie,
            (V((x, y, z)) - tie).length * 1.1,
            0.025,
            "#8a9a22",
            up=(0, -1, 0),
            lift=0.05,
            shape="grass",
        )
    for dz in (-0.012, 0.0, 0.012):
        torus(0.028, 0.009, tie + V((0, 0, dz)), "#a8641c")


@model("sprout")
def sprout():
    ball(0.035, (0, 0, 0.02), "#8d5a32", scale=(1.3, 1, 0.75))
    tube([(0, 0, 0.035), (-0.006, 0, 0.09), (0.0, 0, 0.15)], [0.008, 0.007, 0.006], "#7cb342")
    blade((0, 0, 0.145), (0.7, 0, 0.75), 0.095, 0.06, "#8bd13a", up=(0, -1, 0.5), lift=-0.12, fold=0.25)
    blade((-0.005, 0, 0.085), (-1, 0, 0.45), 0.075, 0.048, "#66bb33", up=(0, -1, 0.7), lift=-0.12, fold=0.25)


@model("sunflower")
def sunflower():
    n = V((0, -1, 0.15)).normalized()
    c = V((0, 0, 1.2))
    tube([(0, 0.06, 0), (0, 0.075, 0.6), (0, 0.07, 1.05), c - n * 0.04], 0.028, "#6f9e22")
    ring(c - n * 0.015, n, 18, 0.14, 0.085, "#ffa000", inner=0.14, lift=0.1, shape="leaf", phase=100)
    ring(c, n, 18, 0.135, 0.085, "#ffca10", inner=0.135, lift=0.18, shape="leaf")
    disc(c - n * 0.01, n, 0.175, 0.04, "#d8660e", 24)
    disc(c + n * 0.008, n, 0.13, 0.04, "#6d4c3d", 24)
    dots(c + n * 0.03, n, 0.11, 40, 0.012, "#4e342e")
    for s, z in [(-1, 0.45), (1, 0.65)]:
        tube([(0, 0.07, z), (s * 0.09, 0.05, z + 0.05)], 0.014, "#6f9e22")
        tree_leaf(
            (s * 0.08, 0.05, z + 0.045),
            (s, -0.1, 0.25),
            0.28,
            "#7cb030",
            "#b4d65a",
            (0, -0.6, 1),
            lift=0.1,
            width=0.75,
            veins=False,
        )


@model("tulip")
def tulip():
    top = V((0, 0, 0.23))
    tube([(0, 0, 0), top + V((0, 0, 0.01))], 0.006, STEM)
    lathe([(0, 0), (0.028, 0.008), (0.042, 0.035), (0.035, 0.07), (0, 0.075)], "#e8639a", top)
    for i in range(6):
        a = math.radians(-90 + 60 * i)
        out = V((math.cos(a), math.sin(a), 0))
        front = i % 2 == 0
        blade(
            top + out * 0.016 + V((0, 0, 0.004)),
            out * 0.62 + V((0, 0, 1)),
            0.12 if not front else 0.11,
            0.062,
            "#f48fb1" if front else "#ec5590",
            up=out,
            lift=-0.45,
            fold=-0.5,
            shape="petal",
        )
    for s in (-1, 1):
        blade(
            (0, 0, 0.008),
            (s * 0.5, -0.15, 1),
            0.2 if s < 0 else 0.17,
            0.052,
            "#7cb342" if s < 0 else "#9ccc50",
            up=(0, -1, 0.2),
            fold=0.5,
        )


@model("white flower")
def white_flower():
    n = V((0, -1, 0.3)).normalized()
    c = V((0, 0, 0.16))
    tube([(0, 0.02, 0), (0, 0.022, 0.09), c - n * 0.012], 0.006, STEM)
    ring(c - n * 0.006, n, 5, 0.094, 0.09, "#ff92b4", lift=0.14, shape="notch")
    ring(c, n, 5, 0.08, 0.07, "#fffdf8", lift=0.17, shape="notch")
    _, u, v = frame(n)
    disc(c + n * 0.004, n, 0.02, 0.008, "#ffd9e4")
    for i in range(6):
        a = i * math.pi / 3
        p = c + u * 0.02 * math.cos(a) + v * 0.02 * math.sin(a) + n * 0.01
        ball(0.0065, p, "#ff6f9c", sides=8)
    ball(0.0065, c + n * 0.01, "#ff6f9c", sides=8)
    blade((0, 0.021, 0.05), (1, -0.2, 0.5), 0.07, 0.035, LEAF, up=(0, -0.6, 1), fold=0.3)


@model("wilted flower")
def wilted():
    olive = "#7a8a3a"
    stem = [
        (0, 0, 0),
        (-0.004, 0, 0.1),
        (0, 0, 0.19),
        (0.018, 0, 0.235),
        (0.05, 0, 0.245),
        (0.078, 0, 0.222),
        (0.085, 0, 0.19),
    ]
    tube(stem, 0.0065, olive)
    head = V((0.085, 0, 0.19))
    ball(0.017, head, olive, sides=10)
    for i in range(8):
        a = i * math.pi / 4
        out = V((math.cos(a), math.sin(a), 0))
        blade(
            head + out * 0.008,
            out * 0.35 + V((0, 0, -1)),
            0.085 - 0.014 * (i % 3),
            0.036,
            "#c4142c" if i % 2 else "#96101f",
            up=out,
            lift=-0.1,
            fold=-0.3,
            shape="petal",
        )
    for a in (0.5, 2.6, 4.6):
        blade(head, (math.cos(a), math.sin(a), 0.1), 0.04, 0.014, olive, lift=-0.7)
    tube([(0, 0, 0.11), (-0.035, 0, 0.14), (-0.06, 0, 0.12)], 0.004, olive)
    blade((-0.058, 0, 0.122), (-0.2, 0, -1), 0.085, 0.04, "#8a9440", up=(0, -1, 0), fold=0.3)


@model("wood")
def wood():
    k = 28
    rnd = random.Random(1)
    radii = [0.11 * (1 + 0.035 * (j % 2) + rnd.uniform(-0.02, 0.03)) for j in range(k)]
    verts, faces = [], []
    for z, f in [(0, 1.18), (0.04, 1.02), (0.3, 0.97)]:
        for j in range(k):
            a = 2 * math.pi * j / k
            verts.append((radii[j] * f * math.cos(a), radii[j] * f * math.sin(a), z))
    for i in range(2):
        for j in range(k):
            a, b = i * k + j, i * k + (j + 1) % k
            faces.append((a, b, b + k, a + k))
    faces += [tuple(range(k - 1, -1, -1)), tuple(range(2 * k, 3 * k))]
    mesh(verts, faces, "#a56a4c")
    cyl(0.096, 0.008, (0, 0, 0.301), "#f0c27b", sides=28)
    for r in (0.022, 0.046, 0.07):
        torus(r, 0.0032, (0.004, 0, 0.305), "#c48a4a", sides=28)
    ball(0.008, (0.004, 0, 0.305), "#c48a4a", scale=(1, 1, 0.4), sides=8)
    for a, z0, z1 in [
        (-100, 0.06, 0.2),
        (-70, 0.17, 0.27),
        (-125, 0.2, 0.28),
        (-45, 0.03, 0.12),
        (60, 0.05, 0.22),
        (150, 0.1, 0.27),
    ]:
        t = math.radians(a)
        tube(
            [(0.113 * math.cos(t), 0.113 * math.sin(t), z0), (0.109 * math.cos(t), 0.109 * math.sin(t), z1)],
            0.004,
            "#7a4632",
            6,
        )
    tube([(-0.09, -0.02, 0.14), (-0.14, -0.035, 0.175)], [0.024, 0.02], "#a56a4c", 10)
    tube([(-0.138, -0.0345, 0.174), (-0.144, -0.0362, 0.1782)], 0.016, "#f0c27b", 10)
