import math
import random

from kit import ball, box, cyl, extrude, lathe, mesh, model, rod, torus, tube

WOOD = "#a0623c"
WHITE = "#eef2f4"
CHROME = "#b8c4cc"


def circle(cx, cz, r, n=24):
    return [(cx + r * math.cos(2 * math.pi * i / n), cz + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def disc(r, d, at, colour, sides=28, **kw):
    return cyl(r, d, at, colour, axis="y", sides=sides, **kw)


def hand(c, angle, length, w, colour):
    """A clock hand on a face looking -Y; angle in degrees clockwise from 12."""
    a = math.radians(angle)
    x, y, z = c
    rod((x, y, z), (x + length * math.sin(a), y, z + length * math.cos(a)), w, colour, 6)


def dial(c, r, colour="#333333", hands=(-60, 60)):
    x, y, z = c
    for i in range(12):
        a = math.radians(i * 30)
        rod(
            (x + 0.74 * r * math.sin(a), y, z + 0.74 * r * math.cos(a)),
            (x + 0.9 * r * math.sin(a), y, z + 0.9 * r * math.cos(a)),
            r * 0.025,
            colour,
            5,
        )
    hand((x, y - r * 0.02, z), hands[0], r * 0.48, r * 0.05, colour)
    hand((x, y - r * 0.05, z), hands[1], r * 0.72, r * 0.035, colour)
    disc(r * 0.08, r * 0.14, (x, y - r * 0.04, z), colour, 10)


@model("alarm clock")
def alarm_clock():
    red = "#e53935"
    disc(0.06, 0.045, (0, 0, 0.08), red, bevel=0.006)
    disc(0.048, 0.004, (0, -0.0235, 0.08), "#fafafa")
    dial((0, -0.027, 0.08), 0.048, "#4e342e")
    for s in (-1, 1):
        rod((s * 0.03, 0, 0.035), (s * 0.048, 0, 0.006), 0.006, "#78909c")
        ball(0.008, (s * 0.049, 0, 0.007), "#78909c", sides=10)
        rod((s * 0.03, 0, 0.128), (s * 0.042, 0, 0.148), 0.004, CHROME)
        lathe(
            [(0, 0), (0.029, 0), (0.026, 0.012), (0.015, 0.022), (0, 0.025)],
            "#c62828",
            (s * 0.041, 0, 0.14),
            rot=(0, s * 35, 0),
        )
        ball(0.005, (s * 0.0565, 0, 0.162), "#78909c", sides=8)
    rod((0, 0, 0.135), (0, 0, 0.165), 0.003, "#78909c")
    box((0.028, 0.008, 0.008), (0, 0, 0.166), "#78909c", bevel=0.002)


@model("amphora")
def amphora():
    clay, dark = "#f07f3c", "#6d3a22"
    lathe([(0, 0), (0.07, 0), (0.065, 0.02), (0.04, 0.04)], dark)
    lathe([(0.04, 0.04), (0.09, 0.11), (0.13, 0.21), (0.14, 0.28)], clay)
    lathe([(0.14, 0.28), (0.138, 0.33)], dark)
    lathe([(0.138, 0.33), (0.11, 0.385), (0.055, 0.42), (0.048, 0.5), (0.055, 0.52)], clay)
    lathe([(0.055, 0.52), (0.08, 0.53), (0.082, 0.555), (0.05, 0.555), (0.04, 0.5), (0, 0.5)], dark)
    # Greek key band
    for i in range(16):
        a = 2 * math.pi * i / 16
        deg = math.degrees(a)
        for dz, w, da in ((0.018, 0.04, 0), (-0.004, 0.012, -0.09), (-0.018, 0.03, 0.03)):
            r = 0.1405
            box(
                (0.006, w, 0.008),
                (r * math.cos(a + da), r * math.sin(a + da), 0.303 + dz),
                "#f7a05c",
                rot=(0, 0, deg + math.degrees(da)),
            )
    for s in (-1, 1):
        tube(
            [
                (s * 0.05, 0, 0.51),
                (s * 0.1, 0, 0.525),
                (s * 0.135, 0, 0.49),
                (s * 0.135, 0, 0.43),
                (s * 0.105, 0, 0.375),
            ],
            0.014,
            dark,
        )


@model("bathtub")
def bathtub():
    def ring(a, b, z, n=32):
        pts = []
        for i in range(n):
            t = 2 * math.pi * i / n
            c, s = math.cos(t), math.sin(t)
            pts.append((a * math.copysign(abs(c) ** 0.7, c), b * math.copysign(abs(s) ** 0.8, s), z))
        return pts

    n = 32
    levels = [
        (0.55, 0.22, 0.14),
        (0.68, 0.31, 0.22),
        (0.76, 0.36, 0.4),
        (0.8, 0.39, 0.57),
        (0.73, 0.33, 0.57),
        (0.69, 0.3, 0.42),
        (0.6, 0.25, 0.24),
    ]
    verts = [p for a, b, z in levels for p in ring(a, b, z, n)]
    faces = [
        [level * n + i, level * n + (i + 1) % n, (level + 1) * n + (i + 1) % n, (level + 1) * n + i]
        for level in range(len(levels) - 1)
        for i in range(n)
    ]
    faces += [list(range(n))[::-1], [(len(levels) - 1) * n + i for i in range(n)]]
    mesh(verts, faces, WHITE)
    tube(ring(0.775, 0.367, 0.575), 0.028, "#cfd8dc", closed=True)
    mesh(ring(0.722, 0.325, 0.49), [list(range(n))], "#81d4fa")
    for sx in (-1, 1):
        for sy in (-1, 1):
            tube(
                [(sx * 0.48, sy * 0.21, 0.2), (sx * 0.57, sy * 0.27, 0.1), (sx * 0.58, sy * 0.28, 0.03)],
                [0.06, 0.035, 0.03],
                "#90a4ae",
            )
            ball(0.045, (sx * 0.59, sy * 0.285, 0.03), "#90a4ae", scale=(1, 1, 0.7), sides=10)
    tube([(0.77, 0, 0.55), (0.77, 0, 1.45), (0.73, 0, 1.53), (0.62, 0, 1.53), (0.56, 0, 1.47)], 0.022, "#90a4ae")
    cyl(0.1, 0.07, (0.55, 0, 1.43), "#78909c", r2=0.03, rot=(0, -20, 0))
    random.seed(3)
    for _i in range(22):
        r = random.uniform(0.045, 0.085)
        ball(
            r,
            (random.uniform(0.02, 0.55), random.uniform(-0.22, 0.22), 0.5 + random.uniform(0, 0.08)),
            "#e1f5fe",
            sides=8,
        )
    for x, z, r in ((0.2, 0.64, 0.07), (0.24, 0.73, 0.055), (0.27, 0.8, 0.04)):
        ball(r, (x, 0, z), "#e1f5fe", sides=12)


@model("broom")
def broom():
    # leaning: bristles low left, handle up to the right
    a = math.radians(40)
    d = (math.sin(a), 0, math.cos(a))

    def p(t, w=0.0):
        return (d[0] * t + d[2] * w, 0, d[2] * t - d[0] * w)

    def panel(t0, w0, t1, w1, depth, colour):
        outline = [p(t0, -w0), p(t0, w0), p(t1, w1), p(t1, -w1)]
        extrude([(q[0], q[2]) for q in outline], depth, colour, bevel=0.008)

    rod(p(0.42), p(1.05), 0.022, WOOD)
    ball(0.023, p(1.05), WOOD, sides=8)
    panel(0.32, 0.11, 0.47, 0.035, 0.08, "#f6c343")
    panel(0.14, 0.18, 0.33, 0.11, 0.07, "#fbd34d")
    for i in range(11):
        w = (i - 5) / 5
        rod((p(0.16, w * 0.16)), p(0.0, w * 0.23), 0.022, "#e5ac18" if i % 2 else "#fbd34d", 6)
    for t, w in ((0.29, 0.125), (0.35, 0.098)):
        for y in (-0.043, 0.043):
            rod((p(t, -w)[0], y, p(t, -w)[2]), (p(t, w)[0], y, p(t, w)[2]), 0.008, "#d84315")


@model("bubbles")
def bubbles():
    # floating spheres: deliberately separate pieces
    for x, z, r, c in (
        (-0.06, 0.15, 0.07, "#a7e3f2"),
        (0.08, 0.21, 0.042, "#d1c4e9"),
        (0.07, 0.09, 0.052, "#b2ebf2"),
        (-0.05, 0.035, 0.035, "#f8bbd0"),
        (0.01, 0.255, 0.024, "#b2ebf2"),
        (0.135, 0.15, 0.022, "#f8bbd0"),
        (-0.14, 0.085, 0.022, "#d1c4e9"),
    ):
        ball(r, (x, 0, z), c, sides=24)
        # the curved shine on the upper left
        pts = []
        for t in range(105, 176, 14):
            u, w = 0.68 * math.cos(math.radians(t)), 0.68 * math.sin(math.radians(t))
            pts.append((x + r * u, -r * math.sqrt(1 - u * u - w * w) * 1.01, z + r * w))
        tube(pts, r * 0.075, "#ffffff", 6)
        ball(r * 0.09, (x + r * 0.42, -r * 0.82, z - r * 0.42), "#ffffff", sides=8)


@model("bucket")
def bucket():
    blue = "#03a9f4"
    lathe([(0, 0), (0.11, 0), (0.15, 0.27), (0.137, 0.27), (0.1, 0.015), (0, 0.015)], blue, sides=28)
    torus(0.148, 0.012, (0, 0, 0.27), "#4fc3f7", sides=32)
    torus(0.135, 0.006, (0, 0, 0.17), "#0277bd", sides=32)
    pts = [
        (0.152 * math.cos(math.radians(t)), -0.13 * math.sin(math.radians(t)), 0.235 - 0.09 * math.sin(math.radians(t)))
        for t in range(0, 181, 12)
    ]
    tube(pts, 0.008, "#b0bec5")
    tube(pts[5:11], 0.015, "#78909c")
    for s in (-1, 1):
        ball(0.017, (s * 0.148, 0, 0.235), "#0277bd", sides=10)


@model("candle")
def candle():
    wax = "#e8edf0"
    lathe([(0, 0), (0.035, 0), (0.036, 0.008), (0.035, 0.15), (0.03, 0.16), (0.018, 0.154), (0, 0.153)], wax, sides=24)
    for a, drop in ((-100, 0.07), (-55, 0.035), (20, 0.05), (140, 0.04), (-140, 0.025)):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        tube(
            [(0.025 * c, 0.025 * s, 0.155), (0.035 * c, 0.035 * s, 0.152), (0.036 * c, 0.036 * s, 0.155 - drop)],
            [0.006, 0.007, 0.006],
            "#fafafa",
        )
        ball(0.0075, (0.036 * c, 0.036 * s, 0.155 - drop), "#fafafa", sides=8)
    rod((0, 0, 0.15), (0, 0, 0.176), 0.0025, "#37474f")
    lathe([(0, 0.168), (0.015, 0.183), (0.017, 0.196), (0.01, 0.218), (0, 0.245)], "#ffa000")
    ball(0.0085, (0, -0.012, 0.19), "#fff176", scale=(1, 0.8, 1.5), sides=10)


@model("cigarette")
def cigarette():
    cyl(0.0045, 0.052, (-0.006, 0, 0.0045), "#f5f5f5", axis="x", sides=14)
    cyl(0.0047, 0.026, (0.033, 0, 0.0045), "#f0952f", axis="x", sides=14)
    cyl(0.0048, 0.0015, (0.023, 0, 0.0045), "#c9a227", axis="x", sides=14)
    for x, y, z in ((0.035, -1, 0.3), (0.04, -0.5, 0.85), (0.028, -0.9, -0.2), (0.042, -0.8, -0.4)):
        ball(0.0007, (x, y * 0.0045, 0.0045 + z * 0.0045), "#ffd18a", sides=6)
    cyl(0.0043, 0.008, (-0.036, 0, 0.0045), "#616161", axis="x", sides=10)
    for y, z in ((-0.003, 0.006), (0, 0.008), (-0.002, 0.002)):
        ball(0.0018, (-0.039, y, z), "#e53935", sides=8)
    pts = [
        (-0.039 - 0.008 * math.sin(i / 16 * 2.6 * math.pi) * (0.4 + i / 16), 0, 0.007 + i * 0.0033) for i in range(17)
    ]
    tube(pts, [0.001 + 0.0055 * math.sin(math.pi * min(i / 18, 1)) for i in range(17)], "#cfd4d6", 10)


@model("clock")
def clock():
    disc(0.16, 0.04, (0, 0, 0.16), "#263238", sides=40, bevel=0.006)
    disc(0.142, 0.006, (0, -0.021, 0.16), "#fafafa", sides=40)
    dial((0, -0.026, 0.16), 0.138, "#212121", hands=(90, 0))


@model("couch and lamp")
def couch_and_lamp():
    blue, dark = "#3daee0", "#1976d2"
    box((1.7, 0.8, 0.24), (0, 0, 0.24), dark, bevel=0.04)
    box((1.5, 0.22, 0.6), (0, 0.29, 0.55), dark, bevel=0.05)
    for s in (-1, 1):
        box((0.69, 0.18, 0.45), (s * 0.355, 0.17, 0.66), blue, bevel=0.07)
        box((0.7, 0.62, 0.16), (s * 0.355, -0.1, 0.41), blue, bevel=0.05)
        box((0.22, 0.84, 0.42), (s * 0.82, -0.01, 0.39), blue, bevel=0.09)
        for y in (-0.33, 0.33):
            cyl(0.03, 0.14, (s * 0.74, y, 0.07), WOOD, r2=0.045)
    x = 0.95
    cyl(0.16, 0.035, (x, 0.1, 0.018), "#8d6e63")
    rod((x, 0.1, 0.02), (x, 0.1, 1.4), 0.022, "#c9a15a")
    lathe([(0.23, 0), (0.14, 0.3), (0.125, 0.3), (0.215, 0.0), (0.23, 0)], "#ffd600", (x, 0.1, 1.27), sides=24)
    rod((x - 0.16, 0.1, 1.4), (x + 0.16, 0.1, 1.4), 0.008, "#c9a15a")
    ball(0.06, (x, 0.1, 1.36), "#fff9c4")


@model("door")
def door():
    frame, leaf = "#6d4c41", "#c98d55"
    for s in (-1, 1):
        box((0.09, 0.14, 2.12), (s * 0.49, 0, 1.06), frame, bevel=0.01)
    box((1.07, 0.14, 0.1), (0, 0, 2.11), frame, bevel=0.01)
    box((0.98, 0.14, 0.04), (0, 0, 0.02), frame)
    # leaf hinged at the left, swung a little open
    a = math.radians(-32)
    hx, hy = -0.445, -0.03

    def at(u, v, z):
        return (hx + u * math.cos(a) - v * math.sin(a), hy + u * math.sin(a) + v * math.cos(a), z)

    rot = (0, 0, -32)
    box((0.89, 0.05, 2.02), at(0.445, 0, 1.05), leaf, bevel=0.008, rot=rot)
    for z, h in ((1.52, 0.78), (0.55, 0.72)):
        for v in (-0.028, 0.028):
            box((0.62, 0.014, h), at(0.445, v, z), "#a86d3c", bevel=0.006, rot=rot)
    for v in (-0.065, 0.065):
        rod(at(0.79, 0, 1.03), at(0.79, v, 1.03), 0.014, "#ffca28")
        ball(0.038, at(0.79, v, 1.03), "#ffca28", sides=12)


@model("framed picture")
def framed_picture():
    w, h = 0.5, 0.5
    for s in (-1, 1):
        box((0.06, 0.045, h), (s * (w / 2 - 0.03), 0, h / 2), "#d9822b", bevel=0.012)
        box((w, 0.045, 0.06), (0, 0, h / 2 + s * (h / 2 - 0.03)), "#d9822b", bevel=0.012)
        box((0.025, 0.035, 0.38), (s * 0.178, 0, h / 2), "#ffc107", bevel=0.004)
        box((0.38, 0.035, 0.025), (0, 0, h / 2 + s * 0.178), "#ffc107", bevel=0.004)
    box((0.39, 0.02, 0.39), (0, 0.006, 0.25), "#81d4fa")
    extrude(
        [(-0.17, 0.08), (0.17, 0.08), (0.17, 0.25), (0.08, 0.22), (-0.02, 0.17), (-0.17, 0.2)],
        0.008,
        "#7cb342",
        (0, -0.006, 0),
    )
    extrude(
        [(-0.17, 0.08), (0.17, 0.08), (0.17, 0.11), (0.05, 0.16), (-0.08, 0.14), (-0.17, 0.1)],
        0.008,
        "#c0ca33",
        (0, -0.01, 0),
    )
    for x, z, s in ((-0.12, 0.17, 1), (-0.085, 0.16, 0.75), (0.13, 0.2, 0.6)):
        extrude([(x - 0.025 * s, z), (x + 0.025 * s, z), (x, z + 0.13 * s)], 0.008, "#2e7d32", (0, -0.014, 0))
    for x, z, r in ((0.0, 0.33, 0.03), (0.04, 0.34, 0.04), (0.085, 0.33, 0.025)):
        disc(r, 0.008 + r * 0.05, (x, -0.007, z), "#ffffff", 16)


@model("hair pick")
def hair_pick():
    black = "#4a4a4a"
    a = math.radians(45)

    def p(t, w):
        return (t * math.cos(a) - w * math.sin(a), t * math.sin(a) + w * math.cos(a))

    def shape(pts, d=0.011):
        extrude([p(*q) for q in pts], d, black, bevel=0.002)

    shape([(0.085, -0.036), (0.108, -0.04), (0.108, 0.04), (0.085, 0.036)], 0.014)
    shape([(0.038, -0.012), (0.06, -0.012), (0.09, -0.036), (0.09, 0.036), (0.06, 0.012), (0.038, 0.012)])
    shape([(0.0, -0.014), (0.042, -0.012), (0.042, 0.012), (0.0, 0.014)], 0.013)
    for i in range(6):
        w = -0.035 + i * 0.014
        x0, z0 = p(0.105, w)
        x1, z1 = p(0.205, w)
        tube([(x0, 0, z0), (x1, 0, z1)], [0.0042, 0.0028], black)
        ball(0.0029, (x1, 0, z1), black, sides=8)
    x, z = p(-0.008, 0)
    torus(0.013, 0.0065, (x, 0, z), black, axis="y")


@model("knot")
def knot():
    # one thick rope tied in a single big overhand knot, both ends sticking out
    def trefoil(t):
        return (math.sin(t) + 2 * math.sin(2 * t), -0.8 * math.sin(3 * t), math.cos(t) - 2 * math.cos(2 * t))

    path = [(-4.6, -0.3, -1.5), (-2.4, -0.5, -1.55), (-0.5, -0.7, -1.25)]
    path += [trefoil(0.3 + (2 * math.pi - 0.6) * i / 24) for i in range(25)]
    path += [(0.5, 0.7, -1.25), (2.4, 0.5, -1.55), (4.6, 0.3, -1.5)]
    pts = []
    for i in range(len(path) - 1):
        p0, p1, p2, p3 = path[max(i - 1, 0)], path[i], path[i + 1], path[min(i + 2, len(path) - 1)]
        for k in range(3):
            t = k / 3
            pts.append(
                tuple(
                    0.035
                    * 0.5
                    * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t**3)
                    for a, b, c, d in zip(p0, p1, p2, p3, strict=False)
                )
            )
    pts.append(tuple(0.035 * v for v in path[-1]))
    tube(pts, 0.017, "#d7a86e", 12)
    for i in range(3, len(pts) - 3, 4):
        tube([pts[i], pts[i + 1]], 0.0177, "#a9793f", 12)
    for end, step in ((pts[0], -1), (pts[-1], 1)):
        for dz in (-0.014, 0.0, 0.014):
            rod(end, (end[0] + step * 0.035, end[1], end[2] + dz), 0.005, "#e8c592")


@model("lotion bottle")
def lotion_bottle():
    teal, grey = "#4de0d2", "#78909c"
    lathe(
        [(0, 0), (0.044, 0), (0.05, 0.012), (0.046, 0.08), (0.034, 0.135), (0.018, 0.155), (0, 0.155)], teal, sides=24
    )
    cyl(0.02, 0.022, (0, 0, 0.162), grey)
    cyl(0.007, 0.03, (0, 0, 0.185), CHROME)
    box((0.03, 0.026, 0.018), (0, 0, 0.205), grey, bevel=0.005)
    tube([(0, 0, 0.21), (-0.038, 0, 0.21), (-0.046, 0, 0.198)], 0.006, grey)
    drop = [(0, 0.102)] + [
        (0.018 * math.cos(math.radians(t)), 0.066 + 0.018 * math.sin(math.radians(t))) for t in range(30, -211, -20)
    ]
    extrude(drop, 0.006, "#ffffff", (0, -0.0475, 0))


@model("mantelpiece clock")
def mantelpiece_clock():
    brown, dark = "#8d5638", "#5d3a29"
    out = [(-0.19, 0.03), (0.19, 0.03), (0.19, 0.06), (0.15, 0.075), (0.125, 0.11)]
    out += [(0.118 * math.cos(math.radians(t)), 0.13 + 0.118 * math.sin(math.radians(t))) for t in range(0, 181, 15)]
    out += [(-0.125, 0.11), (-0.15, 0.075), (-0.19, 0.06)]
    extrude(out, 0.09, brown, bevel=0.006)
    box((0.41, 0.11, 0.022), (0, 0, 0.026), dark, bevel=0.004)
    for x in (-0.17, 0.17):
        box((0.05, 0.1, 0.018), (x, 0, 0.009), dark, bevel=0.003)
    disc(0.09, 0.012, (0, -0.047, 0.135), "#d9a514", sides=32, bevel=0.003)
    disc(0.076, 0.006, (0, -0.054, 0.135), "#fcebc9", sides=32)
    dial((0, -0.058, 0.135), 0.074, "#4e342e")


@model("mirror")
def mirror_():
    def oval(a, b, n=40):
        return [(a * math.cos(2 * math.pi * i / n), 0.4 + b * math.sin(2 * math.pi * i / n)) for i in range(n)]

    extrude(oval(0.27, 0.38), 0.035, "#c98d55", bevel=0.008)
    tube([(x, -0.018, z) for x, z in oval(0.245, 0.355)], 0.022, "#dfa66b", closed=True)
    extrude(oval(0.22, 0.33), 0.008, "#90caf9", (0, -0.02, 0))
    for off, w in ((0.0, 0.035), (0.075, 0.014)):
        extrude(
            [(-0.15 + off, 0.42), (-0.15 + off + w, 0.4), (0.0 + off + w, 0.62), (0.0 + off, 0.64)],
            0.003,
            "#e3f2fd",
            (0, -0.025, 0),
        )


@model("plunger")
def plunger():
    red = "#e8605c"
    lathe(
        [
            (0.085, 0),
            (0.088, 0.015),
            (0.074, 0.02),
            (0.072, 0.055),
            (0.055, 0.085),
            (0.026, 0.1),
            (0.022, 0.125),
            (0, 0.125),
        ],
        red,
        sides=28,
    )
    lathe([(0.085, 0), (0.07, 0.0), (0.05, 0.06), (0, 0.07)], "#a83c3a", sides=28)
    torus(0.082, 0.008, (0, 0, 0.012), "#f08080", sides=32)
    rod((0, 0, 0.11), (0, 0, 0.5), 0.016, WOOD)
    ball(0.017, (0, 0, 0.5), WOOD, sides=10)


@model("safety pin")
def safety_pin():
    steel, light = "#8fb4c4", "#b0cdd9"
    a = math.radians(42)

    def p(t, w, y=0.0):
        return (t * math.cos(a) - w * math.sin(a), y, t * math.sin(a) + w * math.cos(a))

    # coil at the lower left
    coil = [
        p(0.006 * math.cos(math.radians(t)), 0.006 * math.sin(math.radians(t)), -0.0022 + 0.0044 * (t - 90) / 540)
        for t in range(90, 631, 20)
    ]
    tube(coil, 0.0016, steel)
    # two arms: the top one into the clasp, the pin one ending in a point under it
    tube([coil[0], p(0.02, 0.0085), p(0.082, 0.0125)], 0.0016, steel)
    tube([coil[-1], p(0.02, -0.0085), p(0.074, -0.01), p(0.086, -0.004)], [0.0016, 0.0016, 0.0016, 0.0003], steel)
    cap = [
        (0.073, -0.009),
        (0.084, -0.011),
        (0.096, -0.003),
        (0.098, 0.009),
        (0.092, 0.017),
        (0.082, 0.017),
        (0.077, 0.012),
        (0.083, 0.006),
        (0.078, -0.002),
    ]
    extrude([(p(*q)[0], p(*q)[2]) for q in cap], 0.0075, light, bevel=0.0012)


@model("seat")
def seat():
    blue, navy, grey = "#0d62c4", "#1a3080", "#9ea7ad"
    # aircraft seat
    box((0.48, 0.48, 0.1), (0, -0.03, 0.46), blue, bevel=0.035)
    box((0.5, 0.5, 0.06), (0, -0.01, 0.39), navy, bevel=0.02)
    box((0.46, 0.11, 0.72), (0, 0.25, 0.82), navy, bevel=0.05, rot=(-10, 0, 0))
    box((0.28, 0.08, 0.55), (0, 0.19, 0.78), blue, bevel=0.035, rot=(-10, 0, 0))
    box((0.34, 0.13, 0.22), (0, 0.28, 1.13), blue, bevel=0.05, rot=(-10, 0, 0))
    box((0.24, 0.02, 0.15), (0, 0.213, 1.141), "#eceff1", bevel=0.006, rot=(-10, 0, 0))
    for s in (-1, 1):
        box((0.08, 0.46, 0.06), (s * 0.29, 0.02, 0.64), grey, bevel=0.025)
        box((0.06, 0.1, 0.3), (s * 0.28, 0.18, 0.5), grey, bevel=0.015)
        box((0.06, 0.4, 0.07), (s * 0.27, 0.01, 0.38), grey, bevel=0.015)
        box((0.06, 0.08, 0.36), (s * 0.17, 0.02, 0.2), "#78838a", bevel=0.01)
        box((0.07, 0.5, 0.05), (s * 0.17, -0.02, 0.025), "#78838a", bevel=0.012)
    box((0.36, 0.06, 0.05), (0, 0.02, 0.2), "#78838a")


@model("shower")
def shower():
    grey, dark = "#a7adb2", "#6f767c"
    # wall flange, arm, then the head pointing down and to the left
    cyl(0.04, 0.015, (0.25, 0, 0.43), dark, axis="x")
    tube([(0.25, 0, 0.43), (0.16, 0, 0.45), (0.07, 0, 0.43), (0.02, 0, 0.39)], 0.017, grey)
    a = 40
    d = (-math.sin(math.radians(a)), 0, -math.cos(math.radians(a)))

    def along(t, u=0.0, v=0.0):
        side = (math.cos(math.radians(a)), 0, -math.sin(math.radians(a)))
        return (0.03 + d[0] * t + side[0] * u, v, 0.4 + d[2] * t + side[2] * u)

    ball(0.028, along(0), dark, sides=12)
    lathe(
        [(0, 0), (0.1, 0), (0.104, 0.018), (0.07, 0.05), (0.025, 0.08), (0, 0.082)],
        grey,
        along(0.08),
        rot=(0, a, 0),
        sides=28,
    )
    cyl(0.09, 0.008, along(0.082), dark, rot=(0, a, 0), sides=28)
    for u, v in (
        (0, 0),
        (0.06, 0),
        (-0.06, 0),
        (0, 0.06),
        (0, -0.06),
        (0.042, 0.042),
        (-0.042, -0.042),
        (0.042, -0.042),
        (-0.042, 0.042),
    ):
        tube([along(0.08, u, v), along(0.34, u * 1.7, v * 1.7)], [0.0055, 0.007], "#4fc3f7", 6)


@model("soap")
def soap():
    pink = "#f48fb1"
    box((0.11, 0.07, 0.032), (0, 0, 0.016), pink, bevel=0.014)
    box((0.075, 0.042, 0.004), (0, 0, 0.032), "#f8bbd0", bevel=0.0018)
    for x, y, r in (
        (-0.035, 0.008, 0.017),
        (-0.014, 0.018, 0.011),
        (-0.043, -0.012, 0.009),
        (0.036, -0.018, 0.008),
        (0.047, -0.028, 0.011),
        (-0.022, 0.0, 0.008),
    ):
        ball(r, (x, y, 0.032 + r * 0.7), "#d4f1fb", sides=14)


@model("sponge")
def sponge():
    # a kitchen sponge: yellow foam full of holes, green scourer on top
    yellow, hole, green = "#ffdd33", "#d99b0b", "#2e9e55"
    box((0.16, 0.095, 0.05), (0, 0, 0.025), yellow, bevel=0.012)
    box((0.158, 0.093, 0.018), (0, 0, 0.058), green, bevel=0.005)
    for x, z, r in (
        (-0.06, 0.027, 0.008),
        (-0.038, 0.014, 0.004),
        (-0.02, 0.033, 0.006),
        (0.004, 0.017, 0.009),
        (0.028, 0.035, 0.004),
        (0.046, 0.022, 0.007),
        (0.064, 0.036, 0.004),
        (-0.05, 0.038, 0.004),
    ):
        disc(r, 0.002, (x, -0.0475, z), hole, 10)
    for y, z, r in ((-0.022, 0.028, 0.007), (0.012, 0.018, 0.009), (0.025, 0.036, 0.005)):
        for s in (-1, 1):
            cyl(r, 0.002, (s * 0.08, y, z), hole, axis="x", sides=10)
    rng = random.Random(3)
    for i in range(34):
        x = -0.066 + 0.132 * (i % 9) / 8 + rng.uniform(-0.005, 0.005)
        y = -0.033 + 0.022 * (i // 9) + rng.uniform(-0.005, 0.005)
        cyl(0.0035, 0.003, (x, y, 0.067), "#1b6e39", sides=6)


@model("thread")
def thread():
    wood, blue = "#eab676", "#1e88e5"
    for z in (0.006, 0.084):
        lathe(
            [(0, -0.006), (0.027, -0.006), (0.031, -0.002), (0.031, 0.002), (0.027, 0.006), (0, 0.006)],
            wood,
            (0, 0, z),
            sides=24,
        )
    cyl(0.009, 0.002, (0, 0, 0.0905), "#6d4c41")
    cyl(0.022, 0.068, (0, 0, 0.045), blue, sides=24)
    for i in range(11):
        torus(0.022, 0.0016, (0, 0, 0.016 + i * 0.0058), "#42a5f5" if i % 2 else "#1565c0", sides=16)
    tube(
        [
            (-0.022, -0.004, 0.06),
            (-0.035, -0.01, 0.045),
            (-0.038, -0.016, 0.02),
            (-0.028, -0.028, 0.0015),
            (0, -0.042, 0.0012),
            (0.035, -0.038, 0.0012),
        ],
        0.0013,
        blue,
        6,
    )


@model("toilet")
def toilet():
    white, blue = "#eef2f4", "#2f7488"

    def bowl(profile, colour, sy=1.25):
        o = lathe(profile, colour, (0, -0.08, 0), sides=28)
        o.scale = (1, sy, 1)

    bowl(
        [
            (0, 0),
            (0.14, 0),
            (0.135, 0.03),
            (0.09, 0.1),
            (0.085, 0.2),
            (0.15, 0.27),
            (0.19, 0.34),
            (0.195, 0.4),
            (0.15, 0.4),
            (0.12, 0.33),
            (0, 0.29),
        ],
        white,
    )
    bowl([(0.148, 0.398), (0.15, 0.418), (0.205, 0.418), (0.205, 0.398), (0.148, 0.398)], blue)
    bowl([(0, 0.34), (0.133, 0.34)], "#81d4fa")
    box((0.22, 0.2, 0.36), (0, 0.17, 0.18), white, bevel=0.03)
    box((0.42, 0.18, 0.42), (0, 0.24, 0.59), white, bevel=0.03)
    box((0.44, 0.2, 0.04), (0, 0.24, 0.815), blue, bevel=0.012)
    rod((-0.15, 0.15, 0.73), (-0.15, 0.13, 0.73), 0.018, CHROME)
    rod((-0.15, 0.135, 0.73), (-0.09, 0.135, 0.72), 0.009, CHROME)


@model("toothbrush")
def toothbrush():
    orange = "#fb8c00"
    a = math.radians(38)

    def p(t, w, y=0.0):
        return (t * math.cos(a) - w * math.sin(a), y, t * math.sin(a) + w * math.cos(a))

    tube(
        [p(0, 0), p(0.02, 0), p(0.08, 0), p(0.12, 0), p(0.14, 0), p(0.172, 0)],
        [0.008, 0.0085, 0.007, 0.0045, 0.006, 0.0065],
        orange,
        10,
    )
    ball(0.008, p(0, 0), orange, sides=10)
    ball(0.0065, p(0.172, 0), orange, sides=10)
    tube([p(0.012, 0, -0.0065), p(0.075, 0, -0.0055)], 0.0035, "#e65100")
    for i in range(6):
        t = 0.139 + i * 0.0065
        for y in (-0.0032, 0.0032):
            tube([p(t, 0.004, y), p(t, 0.022, y)], 0.0029, "#ffffff" if i % 3 else "#81d4fa", 6)


@model("umbrella on ground")
def umbrella_on_ground():
    # as pictured: a beach umbrella planted in a little mound of sand, tilted
    lathe([(0, 0), (0.42, 0), (0.3, 0.05), (0.12, 0.09), (0, 0.1)], "#f2c879", sides=24)
    a = math.radians(14)

    def p(x, y, z):
        return (x * math.cos(a) + z * math.sin(a), y, -x * math.sin(a) + z * math.cos(a) + 0.05)

    rod(p(0, 0, 0), p(0, 0, 1.45), 0.025, "#4aa3b5")
    n, rings = 12, ((0.0, 1.4), (0.28, 1.36), (0.52, 1.23), (0.7, 1.03))
    for k in range(n):
        verts, faces = [p(0, 0, 1.4)], []
        t0, t1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
        for r, z in rings[1:]:
            verts += [p(r * math.cos(t0), r * math.sin(t0), z), p(r * math.cos(t1), r * math.sin(t1), z)]
        faces = [[0, 1, 2], [1, 3, 4, 2], [3, 5, 6, 4]]
        m = len(verts)
        verts += [(x, y, z - 0.014) for x, y, z in verts]
        faces += [[i + m for i in f][::-1] for f in faces]
        for i, j in ((0, 1), (1, 3), (3, 5), (5, 6), (6, 4), (4, 2), (2, 0)):
            faces.append([i, j, j + m, i + m])
        mesh(verts, faces, "#ef5b4c" if k % 2 else "#fafafa")
    ball(0.035, p(0, 0, 1.43), "#4aa3b5", sides=10)


@model("wastebasket")
def wastebasket():
    c = "#7fa9b8"
    r0, r1, h = 0.11, 0.155, 0.34
    n = 16
    for k in range(n):
        for d in (-1, 1):
            pts = []
            for i in range(7):
                f = i / 6
                t = 2 * math.pi * (k + d * f * 3.5) / n
                r = r0 + (r1 - r0) * f
                pts.append((r * math.cos(t), r * math.sin(t), 0.02 + (h - 0.02) * f))
            tube(pts, 0.0045, c, 5)
    torus(r1, 0.012, (0, 0, h), "#5f8d9e", sides=32)
    torus(r0, 0.012, (0, 0, 0.02), "#5f8d9e", sides=32)
    cyl(r0, 0.015, (0, 0, 0.0125), "#5f8d9e", sides=32)


@model("wind chime")
def wind_chime():
    # as pictured: a Japanese glass wind bell with a paper strip
    lathe(
        [
            (0.062, 0.2),
            (0.066, 0.23),
            (0.058, 0.265),
            (0.037, 0.288),
            (0, 0.297),
            (0, 0.29),
            (0.034, 0.28),
            (0.052, 0.26),
            (0.059, 0.23),
            (0.056, 0.2),
            (0.062, 0.2),
        ],
        "#4fc3f7",
        sides=28,
    )
    torus(0.061, 0.005, (0, 0, 0.2), "#0288d1", sides=32)
    for x, z in ((-0.025, 0.25), (0.022, 0.225)):
        y = -math.sqrt(0.064**2 - x * x)
        for i in range(5):
            t = 2 * math.pi * i / 5 + math.pi / 2
            disc(0.0075, 0.004, (x + 0.008 * math.cos(t), y, z + 0.008 * math.sin(t)), "#f8bbd0", 10)
        disc(0.004, 0.007, (x, y, z), "#ffca28", 8)
    rod((0, 0, 0.29), (0, 0, 0.34), 0.003, "#00838f")
    torus(0.012, 0.0035, (0, 0, 0.35), "#00838f", axis="y")
    rod((0, 0, 0.295), (0, 0, 0.11), 0.0022, "#00838f")
    ball(0.009, (0, 0, 0.19), "#00bcd4", sides=10)
    strip = [
        (-0.022, 0.12),
        (0.022, 0.12),
        (0.03, 0.085),
        (0.018, 0.05),
        (0.028, 0.0),
        (-0.018, 0.0),
        (-0.028, 0.05),
        (-0.014, 0.085),
    ]
    extrude(strip, 0.003, "#f1f5f7")
    for z in (0.095, 0.04):
        extrude([(-0.015, z), (0.015, z + 0.012), (0.015, z + 0.02), (-0.015, z + 0.008)], 0.005, "#81d4fa")


@model("window")
def window():
    wood, inner = "#d08a52", "#a9653a"
    w = 1.0
    for s in (-1, 1):
        box((0.11, 0.12, w), (s * (w / 2 - 0.055), 0, w / 2), wood, bevel=0.012)
        box((w, 0.12, 0.11), (0, 0, w / 2 + s * (w / 2 - 0.055)), wood, bevel=0.012)
    box((0.8, 0.02, 0.8), (0, 0.01, 0.5), "#90d5f5")
    box((0.08, 0.08, 0.8), (0, 0, 0.5), inner, bevel=0.008)
    box((0.8, 0.08, 0.08), (0, 0, 0.5), inner, bevel=0.008)
    for x in (-0.215, 0.215):
        for z in (0.285, 0.715):
            extrude(
                [(x - 0.12, z - 0.02), (x - 0.12, z - 0.09), (x + 0.09, z + 0.12), (x + 0.02, z + 0.12)],
                0.004,
                "#e1f5fe",
                (0, -0.002, 0),
            )


@model("yarn")
def yarn():
    from mathutils import Euler, Vector

    R = 0.06
    ball(R, (0, 0, R), "#d81b60", sides=18)
    random.seed(7)
    # bands of parallel windings crossing the ball in different directions
    for n, tilt in enumerate(((65, 30, 0), (20, -55, 0), (100, 15, 60))):
        e = Euler([math.radians(a) for a in tilt])
        for i in range(-3, 4):
            off = i * 0.0085 + n * 0.0015
            r = math.sqrt(R * R - off * off) + 0.0006 + n * 0.0007
            pts = []
            for k in range(20):
                t = 2 * math.pi * k / 20
                v = Vector((r * math.cos(t), r * math.sin(t), off))
                v.rotate(e)
                pts.append((v.x, v.y, v.z + R))
            tube(pts, 0.0028, ("#ec407a", "#ad1457", "#f06292")[n], 4, closed=True)
    tube(
        [
            (0.035, -0.045, 0.025),
            (0.02, -0.07, 0.006),
            (-0.01, -0.085, 0.0042),
            (0.03, -0.098, 0.0042),
            (0.075, -0.075, 0.0042),
            (0.095, -0.045, 0.0042),
        ],
        0.0042,
        "#f48fb1",
    )
    # two knitting needles stuck through the ball
    for a, b in (((-0.07, -0.02, 0.035), (0.075, -0.035, 0.175)), ((0.065, -0.005, 0.03), (-0.08, -0.02, 0.17))):
        rod(a, b, 0.0045, "#ffca28")
        ball(0.009, b, "#1976d2", sides=12)
