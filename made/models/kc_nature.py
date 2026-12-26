"""Children's key concepts: nature, places, shapes, toys, weather, transport."""

import math
import random

import bmesh
import bpy
from kit import ball, box, cyl, extrude, lathe, mat, mesh, model, torus, tube
from mathutils import Matrix

GREEN, DGREEN, LGREEN = "#5cab3c", "#2f7d32", "#8bc34a"
BROWN, DBROWN, LBROWN = "#8d5a34", "#5a3a22", "#b98a57"
STONE, DSTONE, LSTONE = "#9e9e96", "#6f6f6a", "#c4c2b8"
WATER, LWATER = "#2b8fd6", "#8fd0f5"
SOIL, SAND, STRAW = "#6b4327", "#e0c48a", "#e3bd45"
WHITE, BLACK, RED, YELLOW = "#f4f2ec", "#222222", "#d33a2f", "#f7c531"


def scale_all(f):
    bpy.context.view_layer.update()
    for o in list(bpy.context.scene.collection.objects):
        o.data.transform(Matrix.Scale(f, 4) @ o.matrix_world)
        o.matrix_world = Matrix()


def field(x0, x1, y0, y1, nx, ny, h, colour, base=0.0):
    """A solid block of ground with top z=h(x,y); `colour` may be a function of the cell centre."""
    xs = [x0 + (x1 - x0) * i / nx for i in range(nx + 1)]
    ys = [y0 + (y1 - y0) * j / ny for j in range(ny + 1)]
    groups = {}

    def quad(c, q):
        v, f = groups.setdefault(c, ([], []))
        f.append(list(range(len(v), len(v) + len(q))))
        v.extend(q)

    def top(x, y):
        return (x, y, h(x, y))

    for i in range(nx):
        for j in range(ny):
            a, b, c, d = xs[i], xs[i + 1], ys[j], ys[j + 1]
            col = colour((a + b) / 2, (c + d) / 2) if callable(colour) else colour
            quad(col, [top(a, c), top(b, c), top(b, d), top(a, d)])
    side = colour(None, None) if callable(colour) else colour
    for i in range(nx):
        for y in (y0, y1):
            quad(side, [(xs[i], y, base), (xs[i + 1], y, base), top(xs[i + 1], y), top(xs[i], y)])
    for j in range(ny):
        for x in (x0, x1):
            quad(side, [(x, ys[j], base), (x, ys[j + 1], base), top(x, ys[j + 1]), top(x, ys[j])])
    for c, (v, f) in groups.items():
        mesh(v, f, c)


def blob(rx, ry, z, depth, colour, wob=0.15, n=28, at=(0, 0), seed=1):
    r = random.Random(seed)
    ph = [r.uniform(0, 6) for _ in range(2)]
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        k = 1 + wob * (math.sin(3 * t + ph[0]) + 0.6 * math.sin(5 * t + ph[1])) / 1.6
        pts.append((at[0] + rx * k * math.cos(t), at[1] + ry * k * math.sin(t)))
    return extrude(pts, depth, colour, (0, 0, z + depth / 2), plane="xy")


def leaf(base, tip, width, colour, thick=0.012):
    """A pointed blade from base to tip."""
    bx, by, bz = base
    tx, ty, tz = tip
    dx, dy = tx - bx, ty - by
    d = math.hypot(dx, dy) or 1
    sx, sy = (-dy / d * width / 2, dx / d * width / 2) if math.hypot(dx, dy) > 1e-6 else (width / 2, 0)
    m = ((bx + tx) / 2, (by + ty) / 2, (bz + tz) / 2)
    v = [
        (bx, by, bz),
        (m[0] + sx, m[1] + sy, m[2]),
        (tx, ty, tz),
        (m[0] - sx, m[1] - sy, m[2]),
        (m[0], m[1], m[2] + thick),
    ]
    mesh(v, [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4), (0, 3, 2, 1)], colour)


def tree(x, y, z, s, colour=GREEN, trunk=BROWN):
    cyl(0.09 * s, 0.6 * s, (x, y, z + 0.28 * s), trunk, sides=8)
    ball(0.38 * s, (x, y, z + 0.82 * s), colour, scale=(1, 1, 0.9), sides=10)


def pine(x, y, z, s):
    cyl(0.07 * s, 0.3 * s, (x, y, z + 0.14 * s), BROWN, sides=8)
    cyl(0.32 * s, 0.55 * s, (x, y, z + 0.52 * s), DGREEN, r2=0, sides=10)
    cyl(0.24 * s, 0.45 * s, (x, y, z + 0.82 * s), DGREEN, r2=0, sides=10)


def gable(w, d, h, z, colour, x=0, y=0, over=0.1):
    """Pitched roof with ridge along x."""
    a, b = w / 2 + over, d / 2 + over
    v = [
        (x - a, y - b, z),
        (x + a, y - b, z),
        (x + a, y + b, z),
        (x - a, y + b, z),
        (x - a, y, z + h),
        (x + a, y, z + h),
    ]
    mesh(v, [(0, 1, 5, 4), (2, 3, 4, 5), (0, 3, 2, 1), (0, 4, 3), (1, 2, 5)], colour)


def house(x, y, w, d, hw, wall, roof, z=0, rh=None, chimney=True):
    rh = rh or w * 0.45
    box((w, d, hw), (x, y, z + hw / 2), wall)
    gable(w, d, rh, z + hw, roof, x, y, over=w * 0.07)
    f = y - d / 2 - 0.01
    box((w * 0.2, 0.04, hw * 0.65), (x, f, z + hw * 0.325), DBROWN)
    for s in (-1, 1):
        box((w * 0.2, 0.04, hw * 0.3), (x + s * w * 0.3, f, z + hw * 0.55), LWATER)
    if chimney:
        box((w * 0.12, w * 0.12, rh), (x + w * 0.28, y + d * 0.1, z + hw + rh * 0.75), "#a5482f")


def paving(x0, x1, y0, y1, nx, ny, z, colours, gap=0.02, depth=0.08, stagger=True):
    r = random.Random(4)
    w, d = (x1 - x0) / nx, (y1 - y0) / ny
    for j in range(ny):
        off = w / 2 if stagger and j % 2 else 0
        for i in range(nx + (1 if off else 0)):
            a, b = max(x0, x0 + i * w - off), min(x1, x0 + (i + 1) * w - off)
            box((b - a - gap, d - gap, depth), ((a + b) / 2, y0 + (j + 0.5) * d, z - depth / 2), r.choice(colours))


def walls(w, d, h, colour, side=True):
    """Back wall and left wall of an open room."""
    box((w, 0.12, h), (0, d / 2, h / 2), colour)
    if side:
        box((0.12, d, h), (-w / 2, 0, h / 2), colour)


def window(x, y, z, w=0.9, h=0.8):
    box((w, 0.08, h), (x, y, z), WHITE)
    box((w - 0.12, 0.1, h - 0.12), (x, y, z), LWATER)
    box((0.05, 0.12, h), (x, y, z), WHITE)
    box((w, 0.12, 0.05), (x, y, z), WHITE)


# ---- nature, level 1 and 2


@model("sky")
def sky():
    box((2.4, 0.12, 1.6), (0, 0.1, 0.8), "#5bb8f0", bevel=0.05)
    ball(0.26, (-0.65, 0.02, 1.15), YELLOW, scale=(1, 0.3, 1))
    for cx, cz, s in ((0.45, 1.0, 1), (-0.25, 0.42, 0.75)):
        for dx, dz, r in ((-0.27, 0, 0.19), (0, 0.1, 0.27), (0.27, 0, 0.2), (0.05, -0.04, 0.2)):
            ball(r * s, (cx + dx * s, 0.02, cz + dz * s), WHITE, scale=(1, 0.45, 1))
    for x, z in ((0.75, 0.45), (0.45, 0.28)):
        tube(
            [
                (x - 0.12, 0.03, z),
                (x - 0.06, 0.03, z + 0.05),
                (x, 0.03, z),
                (x + 0.06, 0.03, z + 0.05),
                (x + 0.12, 0.03, z),
            ],
            0.014,
            BLACK,
        )


@model("grass")
def grass():
    r = random.Random(2)
    blob(0.2, 0.2, 0, 0.03, SOIL, 0.1)
    for _ in range(150):
        a, d = r.uniform(0, 6.3), 0.18 * math.sqrt(r.random())
        x, y = d * math.cos(a), d * math.sin(a)
        h = r.uniform(0.12, 0.26)
        leaf(
            (x, y, 0.02),
            (x + r.uniform(-0.06, 0.06), y + r.uniform(-0.06, 0.06), h),
            0.025,
            r.choice([GREEN, DGREEN, LGREEN]),
            0.004,
        )


@model("river")
def river():
    def mid(y):
        return 0.9 * math.sin(y * 1.1)

    def h(x, y):
        return 0.2 if abs(x - mid(y)) > 0.75 else 0.08

    def col(x, y):
        if x is None:
            return SOIL
        d = abs(x - mid(y))
        return WATER if d < 0.75 else SAND if d < 0.95 else GREEN

    field(-2.6, 2.6, -3, 3, 40, 36, h, col)
    for x, y, s in ((-2.0, 1.8, 1), (1.9, 0.6, 1.1), (-1.8, -1.6, 0.8), (2.0, -2.2, 0.7)):
        tree(x, y, 0.18, s)
    for y in (-2.2, -0.6, 0.9, 2.3):
        tube([(mid(y) - 0.3, y, 0.09), (mid(y), y + 0.1, 0.09), (mid(y) + 0.3, y, 0.09)], 0.035, WHITE)


@model("stream")
def stream():
    def mid(y):
        return 0.35 * math.sin(y * 2.6)

    def h(x, y):
        return 0.22 + 0.06 * math.sin(x * 3 + y) if abs(x - mid(y)) > 0.3 else 0.12

    def col(x, y):
        if x is None:
            return SOIL
        return WATER if abs(x - mid(y)) < 0.3 else GREEN

    field(-1.3, 1.3, -1.8, 1.8, 40, 36, h, col)
    r = random.Random(3)
    for i in range(16):
        y = -1.7 + i * 0.22
        s = 1 if i % 2 else -1
        ball(
            r.uniform(0.09, 0.15),
            (mid(y) + s * 0.34, y, 0.19),
            r.choice([STONE, DSTONE, LSTONE]),
            scale=(1, 1, 0.7),
            sides=8,
        )
    for y in (-1.0, 0.5):
        ball(0.13, (mid(y), y, 0.12), STONE, scale=(1, 0.9, 0.7), sides=8)
        torus(0.17, 0.02, (mid(y), y, 0.125), WHITE)


@model("hill")
def hill():
    def h(x, y):
        return 0.05 + 1.3 * math.exp(-(x * x + y * y) / 1.1)

    n, rings, v, f = 36, 12, [], []
    for j in range(rings):
        rr = 2.3 * (1 - j / rings)
        for i in range(n):
            t = 2 * math.pi * i / n
            x, y = rr * math.cos(t), rr * math.sin(t)
            v.append((x, y, h(x, y) if j else 0))
    for j in range(rings - 1):
        for i in range(n):
            a, b = j * n + i, j * n + (i + 1) % n
            f.append((a, b, b + n, a + n))
    v.append((0, 0, h(0, 0)))
    f += [((rings - 1) * n + i, (rings - 1) * n + (i + 1) % n, len(v) - 1) for i in range(n)]
    f.append(tuple(reversed(range(n))))
    mesh(v, f, GREEN)
    path = [(0.5 * math.sin(k * 0.9) * (k / 8), -2.0 + 0.25 * k) for k in range(9)]
    tube([(x, y, h(x, y)) for x, y in path], 0.07, SAND)
    tree(0, 0.05, h(0, 0) - 0.08, 0.8)
    tree(-1.2, -0.3, h(-1.2, -0.3) - 0.08, 0.45)


@model("mud")
def mud():
    blob(0.45, 0.38, 0, 0.04, "#5b3a20", 0.3)
    blob(0.3, 0.24, 0.035, 0.03, "#6e4626", 0.3, seed=5)
    ball(0.17, (0.02, 0.02, 0.04), "#5b3a20", scale=(1, 0.9, 0.65))
    ball(0.1, (-0.13, -0.08, 0.06), "#6e4626", scale=(1, 1, 0.75))
    ball(0.08, (0.17, -0.05, 0.06), "#4a2f1a")
    ball(0.045, (0.04, -0.02, 0.165), "#6e4626")
    r = random.Random(9)
    for i in range(9):
        a = i * 0.7
        ball(
            r.uniform(0.02, 0.045),
            (0.46 * math.cos(a), 0.39 * math.sin(a), 0.025),
            "#5b3a20",
            scale=(1, 1, 0.7),
            sides=8,
        )
        tube(
            [(0.46 * math.cos(a), 0.39 * math.sin(a), 0.02), (0.25 * math.cos(a), 0.2 * math.sin(a), 0.03)],
            0.012,
            "#5b3a20",
        )


def rock_dome(rx, ry, rz, inner_r, depth, colour, seed=6):
    """A rocky mound with an arched opening in the front (-Y)."""
    r = random.Random(seed)
    n = 16
    outer, inner = [], []
    for i in range(n + 1):
        t = math.pi * i / n
        k = 1 + (r.uniform(-0.13, 0.13) if 0 < i < n else 0)
        outer.append((rx * k * math.cos(t), rz * k * math.sin(t)))
        inner.append((inner_r * math.cos(t), inner_r * 1.15 * math.sin(t)))
    for i in range(n):
        q = [outer[i], outer[i + 1], inner[i + 1], inner[i]]
        extrude(q, depth * (1 + 0.06 * (i % 3)), [colour, DSTONE, colour][i % 3])
    return outer


@model("cave")
def cave():
    rock_dome(1.6, 1.0, 1.55, 1.0, 1.1, STONE)
    extrude(
        [(1.02 * math.cos(math.pi * i / 16), 1.17 * math.sin(math.pi * i / 16)) for i in range(17)],
        0.1,
        "#1c1712",
        (0, 0.3, 0),
    )
    box((2.1, 1.1, 0.06), (0, 0, 0.03), "#4a4038")
    for x, y, s in ((-1.4, -0.7, 0.3), (1.35, -0.75, 0.22), (1.6, -0.3, 0.3)):
        ball(s, (x, y, s * 0.5), DSTONE, scale=(1, 1, 0.7), sides=8)
    for x in (-0.35, 0.1, 0.4):
        cyl(0.09, 0.3, (x, -0.45, 1.1 - abs(x) * 0.35), DSTONE, r2=0.09, sides=6)
        cyl(0.0, 0.2, (x, -0.45, 0.86 - abs(x) * 0.35), DSTONE, r2=0.09, sides=6)


@model("pond")
def pond():
    blob(1.3, 1.0, 0, 0.1, GREEN, 0.12)
    blob(1.0, 0.72, 0.09, 0.03, WATER, 0.15, seed=3)
    r = random.Random(7)
    for i in range(22):
        t = i * 2 * math.pi / 22
        ball(
            r.uniform(0.09, 0.14),
            (1.04 * math.cos(t), 0.76 * math.sin(t), 0.1),
            r.choice([STONE, LSTONE, DSTONE]),
            scale=(1, 1, 0.6),
            sides=8,
        )
    for x, y, s in ((-0.4, -0.2, 0.2), (0.25, 0.15, 0.15), (0.45, -0.3, 0.13)):
        extrude(
            [(s * math.cos(a / 10), s * math.sin(a / 10)) for a in range(3, 60, 5)] + [(0, 0)],
            0.02,
            LGREEN,
            (x, y, 0.13),
            plane="xy",
        )
    for k in range(7):
        ball(
            0.06,
            (-0.4 + 0.05 * math.cos(k), -0.2 + 0.05 * math.sin(k), 0.16),
            "#f48fb1",
            scale=(1, 0.6, 0.8),
            rot=(0, 0, k * 51),
            sides=8,
        )
    for x, y in ((-0.95, 0.55), (-0.8, 0.68), (-1.05, 0.4), (0.9, 0.6)):
        cyl(0.015, 0.75, (x, y, 0.45), DGREEN, sides=6)
        cyl(0.045, 0.2, (x, y, 0.75), DBROWN, sides=8, bevel=0.02)


# ---- places, level 1


@model("room")
def room():
    box((3.2, 2.8, 0.1), (0, 0, -0.05), LBROWN)
    walls(3.2, 2.8, 2.0, "#f0d9a8")
    window(0.6, 1.33, 1.25)
    box((0.08, 0.75, 1.6), (-1.52, 0.4, 0.8), DBROWN)
    ball(0.05, (-1.47, 0.15, 0.8), YELLOW)
    box((1.6, 1.1, 0.03), (-0.2, -0.2, 0.015), RED)
    box((0.55, 0.55, 0.1), (-0.5, 0.2, 0.42), "#2e7d8a", bevel=0.03)
    box((0.55, 0.1, 0.65), (-0.5, 0.45, 0.75), "#2e7d8a", bevel=0.03)
    for x in (-0.72, -0.28):
        for y in (0.0, 0.4):
            box((0.07, 0.07, 0.4), (x, y, 0.2), DBROWN)
    box((0.55, 0.55, 0.06), (0.65, 0.7, 0.62), BROWN)
    cyl(0.05, 0.62, (0.65, 0.7, 0.31), BROWN)
    cyl(0.03, 0.25, (0.65, 0.7, 0.76), DSTONE)
    cyl(0.2, 0.22, (0.65, 0.7, 0.98), YELLOW, r2=0.1)


@model("floor")
def floor():
    box((2.4, 2.4, 0.06), (0, 0, 0), DBROWN)
    r = random.Random(1)
    for i in range(8):
        x = -1.05 + i * 0.3
        cut = r.uniform(-0.8, 0.8)
        for a, b in ((-1.2, cut), (cut, 1.2)):
            box((0.285, b - a - 0.015, 0.05), (x, (a + b) / 2, 0.045), r.choice([LBROWN, "#a8743f", "#c99a62", BROWN]))
            for y in (a + 0.06, b - 0.06):
                ball(0.015, (x, y, 0.07), DBROWN, sides=6)


@model("town")
def town():
    box((6, 5, 0.15), (0, 0, -0.075), "#a9c77a")
    box((6, 0.9, 0.04), (0, -0.55, 0.02), "#5d5f63")
    box((0.8, 5, 0.04), (0.2, 0, 0.022), "#5d5f63")
    house(-2.2, 0.55, 1.1, 0.9, 1.0, "#f2e3bd", RED)
    house(-0.9, 0.55, 0.9, 0.9, 1.3, "#d97f5f", "#455a64")
    box((1.3, 1.1, 2.3), (1.5, 0.7, 1.15), "#7fa6c9")
    for z in (0.5, 1.05, 1.6):
        for x in (1.15, 1.5, 1.85):
            box((0.22, 0.05, 0.3), (x, 0.14, z + 0.2), "#fff3b0")
    box((0.6, 0.6, 2.2), (2.5, 1.7, 1.1), LSTONE)
    cyl(0.45, 0.8, (2.5, 1.7, 2.6), "#455a64", r2=0, sides=4, rot=(0, 0, 45))
    cyl(0.18, 0.05, (2.5, 1.39, 1.85), WHITE, axis="y")
    house(-1.9, -1.75, 1.2, 0.8, 0.7, "#cfd8a0", "#8d4b32")
    house(1.7, -1.75, 1.3, 0.8, 0.75, "#f0b9a0", "#6a4c93")
    tree(-0.6, -1.7, 0, 0.8)
    tree(-2.5, 1.9, 0, 1.0)
    tree(-1.3, 1.9, 0, 0.8)


@model("street")
def street():
    box((3.0, 5, 0.1), (0, 0, -0.05), "#4a4c50")
    for y in (-2, -1, 0, 1, 2):
        box((0.1, 0.5, 0.02), (0, y, 0.01), WHITE)
    for s in (-1, 1):
        box((1.6, 5, 0.18), (s * 2.3, 0, -0.01), LSTONE)
        cols = (("#d97f5f", "#455a64"), ("#f2e3bd", RED), ("#7fa6c9", "#8d4b32"))
        for i, y in enumerate((-1.65, 0, 1.65)):
            wall, roof = cols[(i + (s > 0)) % 3]
            x = s * 2.55
            box((0.9, 1.4, 1.4), (x, y, 0.75), wall)
            v = [
                (x - 0.5, y - 0.75, 1.45),
                (x + 0.5, y - 0.75, 1.45),
                (x + 0.5, y + 0.75, 1.45),
                (x - 0.5, y + 0.75, 1.45),
                (x, y - 0.75, 2.0),
                (x, y + 0.75, 2.0),
            ]
            mesh(v, [(0, 4, 5, 3), (1, 2, 5, 4), (0, 1, 4), (2, 3, 5), (0, 3, 2, 1)], roof)
            f = x - s * 0.46
            box((0.05, 0.3, 0.7), (f, y, 0.42), DBROWN)
            for dy in (-0.45, 0.45):
                box((0.05, 0.3, 0.32), (f, y + dy, 0.95), LWATER)
        for y in (-0.85, 0.85):
            cyl(0.035, 1.6, (s * 1.7, y, 0.85), BLACK)
            ball(0.12, (s * 1.7, y, 1.7), YELLOW)


@model("path")
def path():
    def mid(y):
        return 0.6 * math.sin(y * 1.2)

    def h(x, y):
        return 0.12

    def col(x, y):
        if x is None:
            return SOIL
        return SAND if abs(x - mid(y)) < 0.5 else GREEN

    field(-1.7, 1.7, -2.5, 2.5, 44, 40, h, col)
    r = random.Random(8)
    for i in range(26):
        y = -2.4 + i * 0.19
        ball(
            r.uniform(0.07, 0.11),
            (mid(y) + r.uniform(-0.28, 0.28), y, 0.115),
            r.choice([LSTONE, STONE]),
            scale=(1.2, 0.9, 0.3),
            sides=8,
        )
    for i in range(70):
        x, y = r.uniform(-1.6, 1.6), r.uniform(-2.4, 2.4)
        if abs(x - mid(y)) < 0.65:
            continue
        for k in (-1, 0, 1):
            leaf((x, y, 0.11), (x + k * 0.08, y, 0.32), 0.05, DGREEN)
        if i % 4 == 0:
            cyl(0.008, 0.22, (x, y, 0.22), DGREEN, sides=5)
            ball(0.05, (x, y, 0.34), r.choice([WHITE, YELLOW, "#f06292"]), sides=8)


@model("line")
def line():
    box((0.3, 0.21, 0.004), (0, 0, 0.002), WHITE)
    cyl(0.006, 0.23, (0, 0, 0.007), "#1e4fbf", axis="x")
    for x in (-0.115, 0.115):
        ball(0.006, (x, 0, 0.007), "#1e4fbf")


# ---- places, level 2


@model("bedroom")
def bedroom():
    box((3.2, 2.8, 0.1), (0, 0, -0.05), LBROWN)
    walls(3.2, 2.8, 1.9, "#b9d6ee")
    window(-0.95, 1.33, 1.35, 0.8, 0.7)
    box((1.15, 2.0, 0.3), (0.15, 0.3, 0.25), BROWN)
    box((1.25, 0.12, 1.0), (0.15, 1.3, 0.5), BROWN, bevel=0.03)
    box((1.1, 1.9, 0.18), (0.15, 0.3, 0.45), WHITE, bevel=0.06)
    box((1.18, 1.3, 0.14), (0.15, -0.02, 0.53), RED, bevel=0.05)
    box((0.75, 0.4, 0.14), (0.15, 0.98, 0.58), WHITE, bevel=0.07)
    box((0.45, 0.4, 0.5), (1.15, 1.05, 0.25), DBROWN)
    cyl(0.04, 0.2, (1.15, 1.05, 0.6), DSTONE)
    cyl(0.18, 0.22, (1.15, 1.05, 0.8), YELLOW, r2=0.1)
    cyl(0.5, 0.03, (-0.95, -0.4, 0.015), "#7e57c2", sides=24)
    ball(0.16, (-0.95, -0.4, 0.18), "#c98b4a")
    ball(0.12, (-0.95, -0.42, 0.4), "#c98b4a")
    for s in (-1, 1):
        ball(0.05, (-0.95 + s * 0.09, -0.42, 0.51), "#c98b4a")
        ball(0.07, (-0.95 + s * 0.13, -0.52, 0.09), "#c98b4a")
        ball(0.018, (-0.95 + s * 0.045, -0.535, 0.43), BLACK)
    ball(0.04, (-0.95, -0.54, 0.38), DBROWN)


@model("roof")
def roof():
    w, d, h = 3.0, 2.2, 1.2
    gable(w, d, h, 0.12, "#8d3b28", over=0)
    box((w + 0.1, d + 0.1, 0.14), (0, 0, 0.07), LSTONE)
    for s in (-1, 1):
        for k in range(6):
            t = k / 6
            for i in range(12):
                x = -1.375 + i * 0.25 + (0.06 if k % 2 else -0.06)
                y = s * (d / 2) * (1 - t - 0.085)
                box(
                    (0.23, 0.26, 0.04),
                    (x, y, 0.12 + h * (t + 0.085) + 0.025),
                    ["#c4553a", "#b0452d"][(i + k) % 2],
                    rot=(-s * math.degrees(math.atan2(h, d / 2)), 0, 0),
                )
    cyl(0.07, w + 0.1, (0, 0, 0.12 + h), "#7a2e1e", axis="x")
    box((0.35, 0.35, 0.8), (0.8, 0.4, 1.25), "#a5482f")
    box((0.45, 0.45, 0.1), (0.8, 0.4, 1.68), LSTONE)


@model("stair")
def stair():
    for i in range(6):
        box((1.2, 0.3, 0.19 * (i + 1)), (0, -0.75 + i * 0.3, 0.095 * (i + 1)), LBROWN)
        box((1.26, 0.34, 0.045), (0, -0.77 + i * 0.3, 0.19 * (i + 1)), BROWN)
    for s in (-1, 1):
        for i in (0, 2, 5):
            cyl(0.03, 0.8, (s * 0.55, -0.75 + i * 0.3, 0.19 * (i + 1) + 0.4), WHITE, sides=8)
        tube([(s * 0.55, -0.85, 0.93), (s * 0.55, 0.85, 2.0)], 0.045, DBROWN)


@model("gate")
def gate():
    for s in (-1, 1):
        box((0.2, 0.2, 1.4), (s * 0.95, 0, 0.7), DBROWN)
        ball(0.13, (s * 0.95, 0, 1.45), DBROWN)
    for i in range(7):
        x = -0.72 + i * 0.24
        box((0.13, 0.06, 1.0), (x, -0.04, 0.65), LBROWN)
        cyl(0.092, 0.06, (x, -0.04, 1.15), LBROWN, axis="y", sides=4)
    for z in (0.35, 0.95):
        box((1.75, 0.07, 0.13), (0, 0.02, z), BROWN)
    tube([(-0.75, -0.08, 0.35), (0.75, -0.08, 0.95)], 0.04, BROWN)
    for z in (0.35, 0.95):
        box((0.3, 0.03, 0.05), (-0.75, -0.085, z), BLACK)
    box((0.14, 0.05, 0.06), (0.8, -0.085, 0.75), BLACK)


@model("stage")
def stage():
    box((3.6, 2.2, 0.6), (0, 0, 0.3), "#b9824c")
    box((3.62, 0.06, 0.5), (0, -1.11, 0.28), "#5a3a22")
    for i in range(3):
        box((0.8, 0.22, 0.2 * (3 - i)), (0, -1.2 - i * 0.2, 0.1 * (3 - i)), LBROWN)
    box((3.6, 0.1, 2.2), (0, 1.05, 1.7), "#5c1420")
    for s in (-1, 1):
        for k in range(4):
            cyl(
                0.14, 2.2, (s * (1.72 - k * 0.2), 0.75 - 0.0 * k, 1.7), ["#d32f2f", "#b71c1c"][k % 2], sides=10, r2=0.11
            )
    for i in range(14):
        cyl(0.16, 0.45, (-1.7 + i * 0.262, 0.7, 2.68), ["#d32f2f", "#b71c1c"][i % 2], axis="z", r2=0.14, sides=10)
    box((3.85, 0.35, 0.18), (0, 0.8, 2.93), YELLOW)
    for i in range(6):
        ball(0.06, (-1.5 + i * 0.6, -1.0, 0.63), "#fff3a0")
    extrude(
        [
            (0.28 * r * math.cos(a), 0.28 * r * math.sin(a))
            for r, a in [((1 if i % 2 == 0 else 0.45), math.radians(90 + i * 36)) for i in range(10)]
        ],
        0.06,
        YELLOW,
        (0, 0.98, 1.6),
    )


@model("tunnel")
def tunnel():
    n = 16
    for i in range(n):
        a, b = math.pi * i / n, math.pi * (i + 1) / n
        q = [
            (1.0 * math.cos(a), 1.1 * math.sin(a)),
            (1.35 * math.cos(a), 1.45 * math.sin(a)),
            (1.35 * math.cos(b), 1.45 * math.sin(b)),
            (1.0 * math.cos(b), 1.1 * math.sin(b)),
        ]
        extrude(q, 2.8, "#3d3a36")
        for y in (-1.45, 1.45):
            extrude(q, 0.2, ["#b5503a", "#9c3f2c"][i % 2], (0, y, 0))
    v, f = [], []
    for i in range(n + 1):
        t = math.pi * i / n
        v += [(1.4 * math.cos(t), -1.3, 1.5 * math.sin(t)), (1.4 * math.cos(t), 1.3, 1.5 * math.sin(t))]
    f = [(2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1) for i in range(n)]
    mesh(v, f, "#5cab3c")
    box((2.7, 3.4, 0.08), (0, 0, -0.03), "#55565a")
    for y in (-1.4, -0.7, 0, 0.7, 1.4):
        box((0.1, 0.4, 0.02), (0, y, 0.015), YELLOW)


@model("village")
def village():
    blob(3.0, 2.5, -0.15, 0.15, "#8dbd5a", 0.08)
    blob(0.9, 0.55, 0, 0.03, SAND, 0.15, at=(0, -0.3))
    house(-1.7, 0.2, 1.1, 0.9, 0.7, "#f2e3bd", "#c08a2e", rh=0.7)
    house(0.1, 1.2, 1.2, 0.9, 0.7, WHITE, RED)
    house(1.7, 0.0, 1.0, 0.9, 0.65, "#d9a27a", "#8d4b32")
    house(-0.9, -1.5, 0.9, 0.7, 0.55, "#eae0d0", "#6d4c41")
    box((0.55, 0.55, 1.6), (1.7, 1.3, 0.8), LSTONE)
    cyl(0.42, 0.8, (1.7, 1.3, 1.98), DSTONE, r2=0, sides=4, rot=(0, 0, 45))
    tree(-2.2, 1.3, 0, 0.9)
    tree(1.1, -1.4, 0, 0.8)
    tree(2.3, -0.9, 0, 0.6)
    cyl(0.2, 0.25, (0, -0.3, 0.14), STONE)
    for s in (-1, 1):
        box((0.05, 0.05, 0.4), (s * 0.19, -0.3, 0.42), DBROWN)
    gable(0.4, 0.3, 0.2, 0.6, BROWN, 0, -0.3)


@model("fence")
def fence():
    for i in range(10):
        x = -1.35 + i * 0.3
        extrude([(-0.08, 0), (0.08, 0), (0.08, 0.85), (0, 0.98), (-0.08, 0.85)], 0.05, WHITE, (x, -0.04, 0))
    for z in (0.25, 0.65):
        box((3.0, 0.06, 0.1), (0, 0.01, z), "#dcd8cc")


@model("square")
def square():
    box((0.3, 0.05, 0.3), (0, 0, 0.15), "#b71c1c")
    box((0.24, 0.06, 0.24), (0, 0, 0.15), "#ef5350")


@model("swing")
def swing():
    for s in (-1, 1):
        for y in (-0.7, 0.7):
            tube([(s * 1.1, y, 0), (s * 1.1, 0, 2.1)], 0.055, RED)
    cyl(0.065, 2.4, (0, 0, 2.1), RED, axis="x")
    for x in (-0.3, 0.3):
        tube([(x, 0, 2.1), (x, -0.15, 0.62)], 0.018, DSTONE)
    box((0.72, 0.26, 0.07), (0, -0.15, 0.6), YELLOW, bevel=0.02)


@model("storm")
def storm():
    for x, z, r in ((-0.6, 1.5, 0.35), (-0.2, 1.72, 0.48), (0.35, 1.65, 0.45), (0.72, 1.48, 0.32), (0.05, 1.45, 0.42)):
        ball(r, (x, 0, z), "#596273" if x != 0.05 else "#474f5e", scale=(1, 0.7, 0.85))
    bolt = [(-0.05, 1.2), (0.3, 1.2), (0.08, 0.75), (0.3, 0.75), (-0.2, 0.0), (-0.04, 0.55), (-0.24, 0.55)]
    extrude(bolt, 0.1, YELLOW, (0, -0.1, 0))
    for x, z in ((-0.75, 0.9), (-0.5, 0.55), (0.55, 0.85), (0.8, 0.5), (0.4, 0.35), (-0.7, 0.25)):
        tube([(x, 0, z), (x - 0.08, 0, z - 0.22)], [0.008, 0.04], WATER)


@model("shadow")
def shadow():
    # a child standing with their shadow stretched out on the ground beside them
    def figure(pt, colours, flat=False):
        _skin, top, legs = colours
        for s in (-1, 1):
            tube([pt(s * 0.09, 0), pt(s * 0.06, 0.5)], 0.065, legs)
            tube([pt(s * 0.15, 0.9), pt(s * 0.38, 0.62)], 0.045, top)
        tube([pt(0, 0.48), pt(0, 1.04)], 0.16, top)

    figure(lambda u, v: (u - 0.5, 0, v + 0.008), ("#e8b08a", RED, "#1e4fbf"))
    ball(0.19, (-0.5, 0, 1.22), "#e8b08a")
    ball(0.2, (-0.5, 0.04, 1.27), DBROWN)
    for s in (-1, 1):
        ball(0.022, (-0.5 + s * 0.07, -0.18, 1.24), BLACK)
    dark = "#2b2b33"
    d = (0.85, 0.55)
    n = math.hypot(*d)
    ux, uy = d[0] / n, d[1] / n

    def g(u, v):
        return (-0.5 + ux * v * 1.25 - uy * u * 1.1, uy * v * 1.25 + ux * u * 1.1)

    def bar(a, b, r):
        (ax, ay), (bx, by) = g(*a), g(*b)
        dx, dy = bx - ax, by - ay
        k = math.hypot(dx, dy)
        px, py = -dy / k * r, dx / k * r
        extrude(
            [(ax + px, ay + py), (ax - px, ay - py), (bx - px, by - py), (bx + px, by + py)],
            0.012,
            dark,
            (0, 0, 0.006),
            plane="xy",
        )

    for s in (-1, 1):
        bar((s * 0.09, 0), (s * 0.06, 0.55), 0.07)
        bar((s * 0.1, 0.92), (s * 0.4, 0.6), 0.05)
    bar((0, 0.46), (0, 1.0), 0.17)
    cx, cy = g(0, 1.1)
    cyl(0.23, 0.012, (cx, cy, 0.007), dark, sides=20)


# ---- nature, level 3


@model("jungle")
def jungle():
    r = random.Random(12)
    blob(1.6, 1.3, 0, 0.12, DGREEN, 0.15)

    def palm(x, y, h, lean):
        pts = [(x + lean * (k / 4) ** 2, y, h * k / 4) for k in range(5)]
        tube(pts, [0.11, 0.1, 0.09, 0.08, 0.07], BROWN)
        tx, ty, tz = pts[-1]
        for i in range(7):
            a = i * 0.9
            leaf(
                (tx, ty, tz),
                (tx + 0.75 * math.cos(a), ty + 0.75 * math.sin(a), tz - 0.12),
                0.28,
                [GREEN, LGREEN][i % 2],
                0.08,
            )

    palm(-0.7, 0.4, 2.1, -0.25)
    palm(0.7, 0.55, 1.7, 0.3)
    palm(0.05, 0.75, 2.45, 0.05)
    for i in range(16):
        x, y = r.uniform(-1.25, 1.25), r.uniform(-0.9, 0.5)
        for k in range(5):
            a = k * 1.26 + i
            leaf(
                (x, y, 0.1),
                (x + 0.4 * math.cos(a), y + 0.4 * math.sin(a), r.uniform(0.3, 0.7)),
                0.22,
                r.choice([GREEN, DGREEN, LGREEN]),
                0.04,
            )
    for x, y in ((-0.9, -0.6), (0.7, -0.5)):
        cyl(0.02, 0.5, (x, y, 0.35), DGREEN)
        ball(0.11, (x, y, 0.62), RED, scale=(1, 1, 0.6))
        ball(0.05, (x, y, 0.66), YELLOW)


@model("seed")
def seed():
    lathe(
        [(0, 0), (0.0028, 0.0008), (0.0048, 0.003), (0.0052, 0.0055), (0.0038, 0.009), (0.0016, 0.0115), (0, 0.013)],
        "#a8763e",
    )
    # split seed coat with a sprouting shoot, so it does not read as a pebble
    tube([(0, 0, 0.0115), (0.0006, 0, 0.016), (0.003, 0, 0.019)], 0.0008, LGREEN)
    leaf((0.003, 0, 0.019), (0.009, 0, 0.022), 0.0045, GREEN, 0.0006)
    leaf((0.003, 0, 0.019), (-0.001, 0, 0.025), 0.0035, GREEN, 0.0006)
    tube([(0, -0.0046, 0.003), (0, -0.0054, 0.006), (0, -0.0036, 0.0095)], 0.00045, "#e6cf9a")


@model("oak")
def oak():
    cyl(0.6, 2.6, (0, 0, 1.3), "#6d4a2f", r2=0.38, sides=10)
    for k in range(5):
        a = k * 1.26
        tube([(0, 0, 0.6), (0.9 * math.cos(a), 0.9 * math.sin(a), 0.05)], [0.3, 0.07], "#6d4a2f")
    for x, y, z in ((-1.4, 0, 3.0), (1.4, 0.1, 3.0), (0, -0.9, 3.0), (0, 1.0, 3.1)):
        tube([(0, 0, 2.1), (x * 0.8, y * 0.8, z)], [0.28, 0.12], "#6d4a2f")
    r = random.Random(5)
    for x, y, z, s in (
        (-1.7, 0, 3.3, 1.0),
        (1.7, 0.1, 3.3, 1.0),
        (0, -0.9, 3.4, 1.1),
        (0, 1.0, 3.6, 1.1),
        (-0.8, -0.2, 4.1, 1.1),
        (0.8, 0, 4.1, 1.1),
        (0, 0, 4.6, 0.95),
    ):
        ball(s, (x, y, z), r.choice([DGREEN, "#3f8f35", "#4c9a3a"]), sides=10)
    for x, y, z in ((-1.4, -0.85, 2.75), (1.5, -0.85, 2.9), (0.25, -1.9, 3.0), (-0.5, -1.75, 2.9)):
        ball(0.13, (x, y, z), "#c89a3c", scale=(1, 1, 1.4), sides=8)
        ball(0.15, (x, y, z + 0.13), DBROWN, scale=(1, 1, 0.6), sides=8)


@model("soil")
def soil():
    r = random.Random(3)
    lathe([(0, 0), (0.2, 0), (0.15, 0.04), (0.09, 0.095), (0.035, 0.125), (0, 0.13)], "#4e2f1b", sides=16)
    for _ in range(90):
        a, d = r.uniform(0, 6.3), r.random() * 0.21
        z = max(0.008, 0.128 * (1 - d / 0.2))
        ball(
            r.uniform(0.01, 0.026),
            (d * math.cos(a), d * math.sin(a), z),
            r.choice([SOIL, "#4e2f1b", "#3a2314", "#7a5030"]),
            sides=6,
        )
    tube(
        [(0.03, -0.09, 0.08), (0.05, -0.12, 0.09), (0.02, -0.15, 0.075), (0.05, -0.18, 0.04), (0.08, -0.2, 0.025)],
        0.012,
        "#e58f8a",
    )


@model("hay")
def hay():
    box((0.9, 0.5, 0.45), (0, 0, 0.23), STRAW, bevel=0.07)
    r = random.Random(14)
    for _ in range(260):
        face = r.randrange(3)
        x, y, z = r.uniform(-0.36, 0.36), r.uniform(-0.17, 0.17), r.uniform(0.09, 0.37)
        if face == 0:
            z = 0.45
        elif face == 1:
            y = r.choice([-0.248, 0.248])
        else:
            x = r.choice([-0.448, 0.448])
        d = (r.uniform(0.04, 0.12), r.uniform(-0.04, 0.04), r.uniform(-0.04, 0.05))
        d = tuple(v * 0.2 if k == (2, 1, 0)[face] else v for k, v in enumerate(d))
        tube(
            [(x - d[0] / 2, y - d[1] / 2, z - d[2] / 2), (x + d[0] / 2, y + d[1] / 2, z + d[2] / 2)],
            0.006,
            r.choice(["#f2d566", "#c99a2e", "#b8892a"]),
            sides=4,
        )
    for x in (-0.22, 0.22):
        box((0.035, 0.525, 0.475), (x, 0, 0.235), RED, bevel=0.012)


@model("puddle")
def puddle():
    blob(0.5, 0.36, 0, 0.008, "#4f9fd8", 0.28, n=40, seed=4)
    for r in (0.06, 0.12, 0.18):
        torus(r, 0.006, (-0.08, 0, 0.009), WHITE)
    lathe([(0, 0.07), (0.022, 0.09), (0.026, 0.11), (0.016, 0.135), (0, 0.17)], "#4f9fd8", (-0.08, 0, 0))
    tube([(-0.08, 0, 0.005), (-0.08, 0, 0.075)], 0.006, LWATER)


@model("twig")
def twig():
    tube(
        [(-0.2, 0, 0.012), (-0.08, 0.008, 0.016), (0.03, -0.006, 0.013), (0.2, 0.012, 0.016)],
        [0.011, 0.01, 0.008, 0.004],
        BROWN,
        sides=7,
    )
    tube([(-0.08, 0.008, 0.016), (-0.02, 0.07, 0.018), (0.02, 0.1, 0.03)], [0.007, 0.005, 0.003], BROWN, sides=6)
    tube([(0.03, -0.006, 0.013), (0.09, -0.06, 0.016), (0.11, -0.1, 0.014)], [0.006, 0.004, 0.003], BROWN, sides=6)
    tube([(-0.02, 0.07, 0.018), (-0.05, 0.11, 0.02)], [0.004, 0.002], BROWN, sides=6)
    leaf((0.02, 0.1, 0.03), (0.07, 0.13, 0.035), 0.03, GREEN, 0.004)


@model("stalk")
def stalk():
    cyl(0.018, 1.2, (0, 0, 0.6), "#7cb342", r2=0.012, sides=8)
    for z in (0.22, 0.52, 0.82):
        cyl(0.023, 0.025, (0, 0, z), "#558b2f", sides=8)
    for z, s, a in ((0.22, 1, 0), (0.52, -1, 0.3), (0.82, 1, -0.2)):
        leaf((0, 0, z), (s * 0.34, a * 0.2, z + 0.2), 0.09, "#8bc34a", 0.012)
    for k in range(18):
        z = 1.16 + (k // 3) * 0.05
        a = k * 2.1
        ball(0.022, (0.022 * math.cos(a), 0.022 * math.sin(a), z), STRAW, scale=(0.8, 0.8, 1.7), sides=8)
        if k % 2:
            tube(
                [(0.025 * math.cos(a), 0.025 * math.sin(a), z), (0.08 * math.cos(a), 0.08 * math.sin(a), z + 0.13)],
                0.003,
                STRAW,
                sides=4,
            )


@model("weed")
def weed():
    # a dandelion pulled with its root
    for i in range(9):
        a = i * 0.7
        c, s = math.cos(a), math.sin(a)
        leaf((0, 0, 0.1), (0.17 * c, 0.17 * s, 0.11 + 0.04 * (i % 2)), 0.055, [GREEN, DGREEN][i % 2], 0.006)
        for t in (0.45, 0.7):
            px, py = 0.17 * c * t, 0.17 * s * t
            for k in (-1, 1):
                zt = 0.101 + (0.01 + 0.04 * (i % 2)) * t
                mesh(
                    [
                        (px - 0.02 * c, py - 0.02 * s, zt),
                        (px + 0.015 * c, py + 0.015 * s, zt + 0.004),
                        (px - 0.012 * c - k * 0.034 * s, py - 0.012 * s + k * 0.034 * c, zt),
                    ],
                    [(0, 1, 2)],
                    [GREEN, DGREEN][i % 2],
                )
    tube([(0, 0, 0.11), (0.008, -0.01, 0.0)], [0.022, 0.003], "#d9c08a")
    for x, y, z in ((0.012, -0.02, 0.06), (-0.015, 0.01, 0.05)):
        tube([(0.004, -0.005, 0.07), (x * 3, y * 3, z - 0.035)], [0.005, 0.001], "#d9c08a", sides=5)
    for x, y, h in ((0.0, 0.0, 0.3), (-0.05, 0.03, 0.22)):
        tube([(0, 0, 0.1), (x, y, h)], 0.007, "#9ccc65")
        for k in range(16):
            a = k * math.pi / 8
            leaf((x, y, h), (x + 0.048 * math.cos(a), y + 0.048 * math.sin(a), h + 0.012), 0.014, YELLOW, 0.003)
        ball(0.022, (x, y, h + 0.004), "#ffb300", scale=(1, 1, 0.55))


@model("cliff")
def cliff():
    r = random.Random(16)
    box((3.4, 2.2, 0.1), (0, 0, 0.05), WATER)
    cols = ["#b59772", "#a0825f", "#c7ab85"]
    z = 0.05
    for i in range(7):
        x1 = 0.15 + r.uniform(-0.12, 0.12)
        for j in range(4):
            xj = x1 + r.uniform(-0.22, 0.22)
            box(
                (xj + 1.7, 0.57, 0.36),
                ((xj - 1.7) / 2, -0.82 + j * 0.55, z + 0.17),
                cols[(i + (j > 1)) % 3],
                bevel=0.05,
            )
        z += 0.34
    box((2.0, 2.22, 0.14), (-0.72, 0, z + 0.05), GREEN, bevel=0.04)
    tree(-1.0, 0.3, z + 0.1, 0.8)
    for x, y, s in ((0.55, -0.5, 0.24), (0.85, -0.35, 0.14), (0.5, 0.45, 0.18)):
        ball(s, (x, y, 0.12), STONE, sides=7)
        torus(s * 1.05, 0.03, (x, y, 0.11), WHITE)


@model("petal")
def petal():
    n, m = 12, 8
    v, f = [], []
    for _layer, dz in ((0, 0), (1, 0.0015)):
        for i in range(n + 1):
            t = i / n
            # narrow at the base, broad and rounded at the far end
            w = 0.002 + 0.021 * math.sin(math.pi / 2 * min(1, t / 0.65)) ** 1.3
            if t > 0.65:
                w = 0.023 * math.sqrt(max(0.02, 1 - ((t - 0.65) / 0.36) ** 2))
            for j in range(m + 1):
                u = j / m * 2 - 1
                y = t * 0.06
                v.append((u * w, y, 0.007 * u * u * t + 0.01 * t * t + dz))
    k = (n + 1) * (m + 1)

    def at(layer, i, j):
        return layer * k + i * (m + 1) + j

    for i in range(n):
        for j in range(m):
            f.append((at(1, i, j), at(1, i, j + 1), at(1, i + 1, j + 1), at(1, i + 1, j)))
            f.append((at(0, i, j), at(0, i + 1, j), at(0, i + 1, j + 1), at(0, i, j + 1)))
    edge = (
        [(0, j) for j in range(m + 1)]
        + [(i, m) for i in range(1, n + 1)]
        + [(n, j) for j in range(m - 1, -1, -1)]
        + [(i, 0) for i in range(n - 1, 0, -1)]
    )
    for (a, b), (c, d) in zip(edge, edge[1:] + edge[:1], strict=False):
        f.append((at(0, a, b), at(0, c, d), at(1, c, d), at(1, a, b)))
    mesh(v, f, "#f0507f")
    tube([(0, 0.001, 0.0016), (0, 0.02, 0.0028), (0, 0.04, 0.0062)], 0.0006, "#ffc1d3", sides=5)


@model("seaweed")
def seaweed():
    blob(0.2, 0.14, 0, 0.04, STONE, 0.2)
    for k, (x, y, h, col) in enumerate(
        (
            (-0.1, 0.02, 0.6, "#2e7d32"),
            (0.02, 0.05, 0.85, "#558b2f"),
            (0.11, -0.01, 0.5, "#1b6e4a"),
            (0.0, -0.05, 0.38, "#6b8e23"),
            (-0.05, 0.07, 0.45, "#1b6e4a"),
        )
    ):
        n = 18
        pts = [
            (x + 0.055 * math.sin(i / n * h * 14 + k * 2) * min(1, i / 4), y, 0.03 + h * i / n) for i in range(n + 1)
        ]
        w = [0.012 + 0.035 * math.sin(math.pi * (i / n) * 0.93) * (1 + 0.25 * math.sin(i * 2.2)) for i in range(n + 1)]
        v = []
        for (px, py, pz), ww in zip(pts, w, strict=False):
            v += [(px - ww, py, pz), (px, py - 0.012, pz), (px + ww, py, pz), (px, py + 0.012, pz)]
        f = [
            (4 * i + j, 4 * i + (j + 1) % 4, 4 * i + 4 + (j + 1) % 4, 4 * i + 4 + j) for i in range(n) for j in range(4)
        ]
        f += [(3, 2, 1, 0), (4 * n, 4 * n + 1, 4 * n + 2, 4 * n + 3)]
        mesh(v, f, col)


@model("valley")
def valley():
    def h(x, y):
        k = max(0, abs(x - 0.25 * math.sin(y * 2)) - 0.35)
        return 0.15 + 1.6 * min(1, k / 1.7) ** 1.3 + 0.12 * math.sin(y * 2.5 + x) * min(1, k)

    def col(x, y):
        if x is None:
            return SOIL
        d = abs(x - 0.25 * math.sin(y * 2))
        return WATER if d < 0.22 else LGREEN if d < 0.8 else GREEN if d < 1.6 else STONE

    field(-2.4, 2.4, -1.8, 1.8, 48, 30, h, col)
    for x, y in ((-1.0, -1.0), (-1.3, 0.4), (1.1, -0.3), (0.9, 1.1), (-0.8, 1.3), (1.4, -1.2)):
        pine(x, y, h(x, y) - 0.08, 0.55)


@model("fossil")
def fossil():
    blob(0.11, 0.095, 0, 0.03, "#b8ab93", 0.14, n=18, seed=2)
    pts, rad = [], []
    for i in range(110):
        t = i / 109
        a = t * 5.4 * math.pi
        rr = 0.004 + 0.062 * t**1.4
        pts.append((rr * math.cos(a), rr * math.sin(a), 0.031))
        rad.append(0.0018 + 0.0105 * t**1.3)
    tube(pts, rad, "#6e5a44")
    for i in range(16, 110, 4):
        p, q = pts[i], pts[i - 1]
        dx, dy = p[0] - q[0], p[1] - q[1]
        k = math.hypot(dx, dy)
        nx, ny = -dy / k * rad[i], dx / k * rad[i]
        tube(
            [(p[0] + nx, p[1] + ny, 0.034), (p[0], p[1], 0.031 + rad[i] * 1.05), (p[0] - nx, p[1] - ny, 0.034)],
            0.0017,
            "#e3d6bb",
            sides=5,
        )


# ---- places, level 3


@model("corridor")
def corridor():
    box((1.8, 5.0, 0.08), (0, 0, -0.04), "#c9b48c")
    for i in range(10):
        for j in range(4):
            if (i + j) % 2:
                box((0.4, 0.5, 0.01), (-0.6 + j * 0.4, -2.25 + i * 0.5, 0.003), "#8d7a5a")
    for s in (-1, 1):
        hw = 1.5 if s < 0 else 0.3
        box((0.12, 5.0, hw), (s * 0.96, 0, hw / 2), "#d9e6c8")
        for y in (-1.6, 0, 1.6):
            box((0.16, 0.75, min(1.2, hw + 0.02)), (s * 0.95, y, min(1.2, hw + 0.02) / 2), BROWN)
            if s < 0:
                ball(0.045, (s * 0.85, y - 0.25, 0.6), YELLOW)
    box((2.04, 0.12, 1.5), (0, 2.5, 0.75), "#d9e6c8")
    box((0.8, 0.08, 1.2), (0, 2.43, 0.6), "#1e4fbf")


@model("pavement")
def pavement():
    paving(-1.5, 1.5, -0.6, 1.0, 5, 3, 0.2, [LSTONE, "#b5b2a8", "#d0cdc2"])
    box((3.0, 1.6, 0.13), (0, 0.2, 0.065), DSTONE)
    for i in range(6):
        box((0.48, 0.18, 0.2), (-1.25 + i * 0.5, -0.69, 0.1), "#d8d6cc", bevel=0.015)
    box((3.0, 0.8, 0.06), (0, -1.15, 0.03), "#45474b")
    box((3.0, 0.07, 0.02), (0, -0.92, 0.065), YELLOW)


@model("classroom")
def classroom():
    box((4.0, 3.4, 0.1), (0, 0, -0.05), LBROWN)
    walls(4.0, 3.4, 2.0, "#f4e4b0")
    box((2.2, 0.08, 1.05), (-0.4, 1.62, 1.25), BROWN)
    box((2.05, 0.1, 0.9), (-0.4, 1.61, 1.25), "#2f5d46")
    for i, ch in enumerate("ABC"):
        from kit import text

        text(ch, 0.45, 0.03, (-1.0 + i * 0.6, 1.54, 1.3), WHITE)
    window(1.4, 1.63, 1.3, 0.75, 0.8)
    for x in (-1.1, 0.1, 1.3):
        for y in (-0.95, 0.25):
            box((0.7, 0.45, 0.07), (x, y, 0.6), "#d8a25e")
            for sx in (-0.3, 0.3):
                box((0.05, 0.4, 0.6), (x + sx, y, 0.3), DSTONE)
            box((0.38, 0.36, 0.06), (x, y - 0.42, 0.38), RED)
            box((0.38, 0.06, 0.34), (x, y - 0.6, 0.55), RED)
            for sx in (-0.15, 0.15):
                box((0.05, 0.05, 0.6 if False else 0.38), (x + sx, y - 0.58, 0.19), DSTONE)
                box((0.05, 0.05, 0.38), (x + sx, y - 0.28, 0.19), DSTONE)
            box((0.22, 0.16, 0.03), (x, y, 0.65), "#1e4fbf")


@model("cabin")
def cabin():
    w, d = 3.0, 2.2
    for i in range(7):
        z = 0.12 + i * 0.22
        for y in (-d / 2, d / 2):
            cyl(0.125, w + 0.35, (0, y, z), [BROWN, "#9c6b42"][i % 2], axis="x", sides=10)
        for x in (-w / 2, w / 2):
            cyl(0.125, d + 0.35, (x, 0, z + 0.05), [BROWN, "#9c6b42"][i % 2], axis="y", sides=10)
    for x in (-w / 2, w / 2):
        mesh([(x, -d / 2, 1.55), (x, d / 2, 1.55), (x, 0, 2.45)], [(0, 1, 2)], LBROWN)
    for s in (-1, 1):
        a = math.atan2(0.95, d / 2 + 0.25)
        L = math.hypot(0.95, d / 2 + 0.25)
        box(
            (w + 0.5, L + 0.05, 0.1),
            (0, s * (d / 2 + 0.25) / 2, 1.55 + 0.95 / 2),
            "#3e5a3a",
            rot=(-s * math.degrees(a), 0, 0),
        )
    box((0.6, 0.1, 1.1), (-0.5, -d / 2 - 0.11, 0.55), DBROWN)
    ball(0.045, (-0.3, -d / 2 - 0.18, 0.55), YELLOW)
    window(0.65, -d / 2 - 0.1, 0.85, 0.7, 0.6)
    box((0.3, 0.3, 1.0), (0.9, 0.45, 2.2), STONE)


@model("garage")
def garage():
    box((3.0, 2.6, 1.8), (0, 0.1, 0.9), "#d9a27a")
    gable(3.0, 2.6, 0.7, 1.8, "#455a64", 0, 0.1)
    box((2.4, 0.08, 1.45), (0, -1.21, 0.72), "#2b2b2b")
    for i in range(4):
        box((2.3, 0.08, 0.19), (0, -1.25, 1.33 - i * 0.205), WHITE)
    # car nose showing under the half-open door
    box((1.5, 0.7, 0.3), (0, -1.45, 0.33), RED, bevel=0.1)
    box((1.15, 0.45, 0.25), (0, -1.28, 0.55), RED, bevel=0.08)
    for x in (-0.66, 0.66):
        cyl(0.2, 0.2, (x, -1.55, 0.2), BLACK, axis="x")
        ball(0.09, (x * 0.75, -1.8, 0.36), "#fff3a0")
    box((2.6, 0.9, 0.05), (0, -1.55, 0.025), STONE)


def clump(radius, at, colour):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=radius)
    me = bpy.data.meshes.new("clump")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat(colour))
    o = bpy.data.objects.new("clump", me)
    bpy.context.scene.collection.objects.link(o)
    o.location = at


@model("hedge")
def hedge():
    box((2.4, 0.55, 0.85), (0, 0, 0.43), "#3b7d2c", bevel=0.14)
    r = random.Random(21)
    for _ in range(420):
        x, y, z = r.uniform(-1.14, 1.14), r.uniform(-0.23, 0.23), r.uniform(0.08, 0.79)
        k = r.randrange(5)
        if k < 2:
            y = -0.26
        elif k == 2:
            y = 0.26
        else:
            z = 0.84
        clump(r.uniform(0.05, 0.09), (x, y, z), r.choice(["#3b7d2c", "#4f9a38", "#2f6b24", "#62a844"]))


@model("chimney")
def chimney():
    # on the slope of a roof, so it is not just a brick pillar
    gable(2.2, 1.8, 0.8, 0, "#56616b", over=0)
    box((0.6, 0.55, 1.25), (0, -0.15, 0.95), "#8f3d29")
    for i in range(7):
        z = 0.48 + i * 0.16
        off = 0.1 if i % 2 else -0.05
        for x in (-0.18 + off, 0.13 + off):
            box((0.27, 0.59, 0.135), (x, -0.15, z), "#bd5539")
    box((0.74, 0.68, 0.12), (0, -0.15, 1.62), LSTONE)
    for x in (-0.15, 0.15):
        cyl(0.11, 0.28, (x, -0.15, 1.8), "#d2774a", r2=0.085)
    for x, z, s in ((0.18, 2.03, 0.12), (0.3, 2.2, 0.17), (0.5, 2.4, 0.22)):
        ball(s, (x, -0.15, z), "#e4e4e4")


def flame(x, y, z, r, h, colour):
    lathe([(0, 0), (r * 0.8, h * 0.12), (r, h * 0.3), (r * 0.55, h * 0.65), (0, h)], colour, (x, y, z), sides=10)


@model("fireplace")
def fireplace():
    box((1.6, 0.12, 1.5), (0, 0.22, 0.75), "#a5482f")
    for s in (-1, 1):
        box((0.34, 0.45, 0.95), (s * 0.58, 0, 0.53), "#bd5539")
        for z in (0.2, 0.42, 0.64, 0.86):
            box((0.36, 0.47, 0.02), (s * 0.58, 0, z), LSTONE)
    box((1.5, 0.45, 0.25), (0, 0, 1.1), "#bd5539")
    box((1.72, 0.6, 0.1), (0, -0.02, 1.27), DBROWN, bevel=0.02)
    box((1.75, 0.8, 0.09), (0, -0.12, 0.045), DSTONE)
    box((0.85, 0.05, 0.9), (0, 0.15, 0.53), "#1c1712")
    for rot, y in ((12, -0.06), (-12, 0.04)):
        cyl(0.065, 0.66, (0, y, 0.16), DBROWN, axis="x", rot=(0, 0, rot))
    for x, r, h, c in ((-0.18, 0.11, 0.38, "#e65100"), (0.17, 0.12, 0.45, "#e65100"), (0, 0.15, 0.62, "#ff8f00")):
        flame(x, 0, 0.15, r, h, c)
    flame(0, -0.11, 0.17, 0.08, 0.32, "#ffe033")


@model("basement")
def basement():
    # cut-away: a room under the ground floor, with stairs down
    box((3.2, 2.2, 0.12), (0, 0, 0.06), DSTONE)
    box((3.2, 0.14, 1.5), (0, 1.1, 0.87), STONE)
    for s in (-1, 1):
        box((0.14, 2.2, 1.5), (s * 1.6, 0, 0.87), STONE)
        box((0.6, 2.35, 1.6), (s * 1.95, 0, 0.8), SOIL)
        box((0.62, 2.37, 0.14), (s * 1.95, 0, 1.65), GREEN)
    box((3.3, 0.25, 1.6), (0, 1.28, 0.8), SOIL)
    house(0, 0.75, 2.2, 0.9, 0.8, "#f2e3bd", RED, z=1.62)
    box((3.4, 1.0, 0.14), (0, 0.8, 1.68), LBROWN)
    for i in range(7):
        box((0.22, 0.6, 0.21 * (7 - i)), (-1.42 + i * 0.22, 0.55, 0.12 + 0.105 * (7 - i)), LBROWN)
    for x, y, z in ((0.9, 0.7, 0.37), (1.25, 0.2, 0.37), (0.95, 0.7, 0.82)):
        box((0.45, 0.45, 0.45), (x, y, z), "#c99a62", bevel=0.02)
    cyl(0.25, 0.6, (0.35, 0.7, 0.42), "#2e7d8a")


@model("doorstep")
def doorstep():
    box((1.7, 0.2, 2.2), (0, 0.45, 1.1), "#bd5539")
    box((1.0, 0.08, 1.85), (0, 0.33, 1.2), WHITE)
    box((0.85, 0.1, 1.75), (0, 0.32, 1.15), "#1e4fbf")
    ball(0.05, (0.28, 0.24, 1.1), YELLOW)
    box((1.5, 0.75, 0.16), (0, 0, 0.18), LSTONE, bevel=0.02)
    box((1.8, 1.05, 0.12), (0, -0.1, 0.06), STONE, bevel=0.02)
    box((0.7, 0.35, 0.03), (0, 0.02, 0.27), "#a9762f")
    for x in (-0.55, 0.55):
        lathe(
            [(0, 0), (0.05, 0), (0.05, 0.05), (0.075, 0.2), (0.05, 0.25), (0.03, 0.26), (0.033, 0.32), (0, 0.32)],
            WHITE,
            (x, -0.05, 0.255),
        )
        cyl(0.036, 0.03, (x, -0.05, 0.58), "#c62828")


@model("cottage")
def cottage():
    box((2.4, 1.6, 1.0), (0, 0, 0.5), WHITE)
    gable(2.4, 1.6, 1.15, 0.98, "#c9a14a", over=0.22)
    cyl(0.1, 2.9, (0, 0, 2.13), "#a9822f", axis="x")
    box((0.3, 0.3, 1.0), (0.85, 0.2, 1.95), "#a5482f")
    box((0.42, 0.08, 0.72), (0, -0.82, 0.36), "#2e7d32")
    ball(0.03, (0.12, -0.87, 0.36), YELLOW)
    for x in (-0.72, 0.72):
        window(x, -0.8, 0.55, 0.48, 0.42)
    r = random.Random(2)
    for x in (-0.3, 0.3):
        for k in range(9):
            ball(0.075, (x + r.uniform(-0.05, 0.05), -0.82, 0.08 + k * 0.095), DGREEN, sides=6)
            if k > 4:
                ball(0.04, (x, -0.9, 0.1 + k * 0.095), "#f06292", sides=8)
    for x in (-0.95, -0.6, 0.6, 0.95):
        cyl(0.012, 0.25, (x, -0.95, 0.12), DGREEN)
        ball(0.06, (x, -0.95, 0.27), r.choice([RED, YELLOW, "#f06292"]), sides=8)
        ball(0.12, (x, -0.9, 0.05), GREEN, sides=8)


# ---- shapes, toys, transport, weather


@model("loop")
def loop():
    pts = [(-0.22, -0.02, 0.02), (-0.12, -0.012, 0.03)]
    for i in range(33):
        a = math.radians(-90 + 360 * i / 32)
        pts.append((0.1 * math.cos(a) - 0.04 + 0.08 * i / 32, -0.012 + 0.024 * i / 32, 0.13 + 0.1 * math.sin(a)))
    pts += [(0.12, 0.014, 0.03), (0.22, 0.022, 0.02)]
    tube(pts, 0.018, "#8e44ad", sides=10)


@model("dot")
def dot():
    box((0.22, 0.008, 0.22), (0, 0, 0.11), WHITE)
    cyl(0.055, 0.012, (0, -0.006, 0.11), "#d32f2f", axis="y", sides=32)


@model("sling")
def sling():
    cyl(0.018, 0.11, (0, 0, 0.055), BROWN, bevel=0.006)
    for s in (-1, 1):
        tube([(0, 0, 0.1), (s * 0.035, 0, 0.135), (s * 0.055, 0, 0.21)], [0.016, 0.014, 0.011], BROWN)
        cyl(0.014, 0.012, (s * 0.054, 0, 0.198), RED)
        tube([(s * 0.054, 0, 0.198), (s * 0.02, -0.07, 0.165)], 0.0045, "#c62828")
    box((0.05, 0.012, 0.028), (0, -0.07, 0.165), DBROWN, bevel=0.004)
    ball(0.013, (0, -0.058, 0.168), STONE)


@model("marble")
def marble():
    ball(0.008, (0, 0, 0.008), "#7ec8f0", sides=24)
    for k, col in enumerate((RED, YELLOW, WHITE)):
        pts = []
        for i in range(17):
            t = -1.25 + 2.5 * i / 16
            a = k * 2.09 + t * 1.5
            pts.append(
                (0.0076 * math.cos(t) * math.cos(a), 0.0076 * math.cos(t) * math.sin(a), 0.008 + 0.0076 * math.sin(t))
            )
        tube(pts, [0.0002] + [0.0008] * 15 + [0.0002], col, sides=6)


@model("firework")
def firework():
    # a rocket on its stick with a burst of sparks above
    tube([(0, 0, 0), (0, 0, 0.35)], 0.008, LBROWN)
    cyl(0.035, 0.18, (0, 0, 0.4), "#1e4fbf")
    for z in (0.36, 0.43):
        cyl(0.037, 0.022, (0, 0, z), YELLOW)
    cyl(0.05, 0.09, (0, 0, 0.53), RED, r2=0)
    c = (0, 0, 0.9)
    tube([(0, 0, 0.57), c], 0.006, "#ffb300")
    ball(0.04, c, WHITE)
    for k, (n, L, tilt) in enumerate(((12, 0.3, 0), (8, 0.19, 15))):
        for i in range(n):
            a = math.radians(i * 360 / n + tilt)
            col = ["#ff3d7f", YELLOW, "#39c0ff", "#7cdb4a"][(i + k) % 4]
            end = (L * math.cos(a), -0.02 * k, c[2] + L * math.sin(a))
            tube([c, end], [0.004, 0.013], col, sides=6)
            ball(0.022, end, col, sides=8)


@model("sail")
def sail():
    cyl(0.07, 3.3, (0, 0, 1.65), BROWN)
    cyl(0.045, 1.9, (0.9, 0, 0.45), BROWN, axis="x")
    n = 10
    for j in range(n):
        v = []
        for t in (j / n, (j + 1) / n):
            z = 0.5 + 2.7 * t
            for i in range(7):
                u = i / 6
                v.append(
                    (
                        0.03 + 1.75 * (1 - t) * u + 0.02,
                        -0.28 * math.sin(math.pi * u) * math.sin(math.pi * (0.1 + 0.8 * t)),
                        z,
                    )
                )
        mesh(v, [(i, i + 1, i + 8, i + 7) for i in range(6)], RED if j in (4, 5) else WHITE)
    tube([(1.8, 0, 0.5), (0, 0, 3.27)], 0.012, DSTONE)


@model("carriage")
def carriage():
    body = "#7b1f2b"
    box((1.0, 1.4, 0.75), (0, 0.1, 1.15), body, bevel=0.16)
    box((1.08, 1.0, 0.1), (0, 0.1, 1.55), BLACK, bevel=0.03)
    for s in (-1, 1):
        box((0.03, 0.42, 0.34), (s * 0.5, 0.1, 1.27), LWATER)
        box((0.04, 0.5, 0.05), (s * 0.5, 0.1, 0.98), YELLOW)
        for y, r in ((-0.6, 0.36), (0.75, 0.52)):
            x = s * 0.66
            torus(r, 0.04, (x, y, r + 0.04), YELLOW, axis="x")
            for k in range(8):
                a = k * math.pi / 4
                tube([(x, y, r + 0.04), (x, y + r * math.cos(a), r + 0.04 + r * math.sin(a))], 0.022, YELLOW, sides=6)
            ball(0.07, (x, y, r + 0.04), DBROWN)
        tube([(s * 0.25, -0.6, 0.45), (s * 0.3, -2.0, 0.6)], 0.035, DBROWN)
        tube([(s * 0.3, -0.6, 0.75), (s * 0.3, 0.75, 0.75)], 0.05, BLACK)
        for y, z in ((-0.6, 0.4), (0.75, 0.56)):
            tube([(s * 0.3, y, z), (s * 0.3, y, 0.8)], 0.035, BLACK)
    cyl(0.035, 1.36, (0, -0.6, 0.4), BLACK, axis="x")
    cyl(0.035, 1.36, (0, 0.75, 0.56), BLACK, axis="x")
    box((0.85, 0.32, 0.12), (0, -0.72, 1.12), BLACK, bevel=0.03)
    box((0.85, 0.14, 0.45), (0, -0.6, 0.95), body)


@model("flood")
def flood():
    box((4.2, 3.4, 0.5), (0, 0, 0.25), "#4f8fb8")
    for x, y, w, h, wall, roof in ((-0.8, 0.4, 1.4, 1.1, "#f2e3bd", RED), (1.1, -0.2, 1.0, 0.9, "#d9a27a", "#455a64")):
        house(x, y, w, 1.0, h, wall, roof)
    for x, y, s in ((-1.6, -0.9, 0.8), (1.6, 1.1, 0.9)):
        tree(x, y, 0.25, s)
    r = random.Random(4)
    for _ in range(18):
        x, y = r.uniform(-1.8, 1.8), r.uniform(-1.55, -0.5)
        tube([(x - 0.18, y, 0.5), (x, y + 0.06, 0.505), (x + 0.18, y, 0.5)], 0.022, WHITE, sides=6)


@model("frost")
def frost():
    # a leaf rimmed with white ice crystals
    out = [
        (0, -0.09),
        (0.05, -0.055),
        (0.068, 0.0),
        (0.052, 0.055),
        (0, 0.11),
        (-0.052, 0.055),
        (-0.068, 0.0),
        (-0.05, -0.055),
    ]
    extrude(out, 0.006, "#3f7f5f", plane="xy", at=(0, 0, 0.004))
    tube([(0, -0.13, 0.008), (0, 0.095, 0.008)], 0.004, "#cfeaf5", sides=6)
    for y in (-0.05, -0.01, 0.03):
        for s in (-1, 1):
            tube([(0, y, 0.008), (s * 0.048, y + 0.035, 0.008)], 0.002, "#cfeaf5", sides=5)
    r = random.Random(6)
    for i, (x, y) in enumerate(out):
        x2, y2 = out[(i + 1) % len(out)]
        for k in range(8):
            t = k / 8
            px, py = x + (x2 - x) * t, y + (y2 - y) * t
            cyl(
                0.0045,
                r.uniform(0.012, 0.022),
                (px, py, 0.012),
                r.choice([WHITE, "#dff4ff"]),
                r2=0,
                sides=5,
                rot=(r.uniform(-30, 30), r.uniform(-30, 30), 0),
            )
    for cx, cy in ((0.022, 0.012), (-0.025, -0.035), (-0.018, 0.05)):
        for k in range(3):
            a = k * math.pi / 3
            tube(
                [
                    (cx - 0.018 * math.cos(a), cy - 0.018 * math.sin(a), 0.012),
                    (cx + 0.018 * math.cos(a), cy + 0.018 * math.sin(a), 0.012),
                ],
                0.0022,
                WHITE,
                sides=5,
            )
