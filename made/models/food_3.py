import itertools
import math
import random

import bpy
from kit import arc, ball, box, cyl, extrude, lathe, mat, mesh, model, rod, text, torus, tube
from mathutils import Matrix, Vector

TAU = 2 * math.pi


# local helpers
def paint(o, colour, pred):
    """Give the faces whose centre satisfies `pred` another colour."""
    m = mat(colour)
    names = list(o.data.materials)
    if m not in names:
        o.data.materials.append(m)
        names.append(m)
    i = names.index(m)
    for p in o.data.polygons:
        if pred(p.center):
            p.material_index = i
    return o


def warp(o, fn):
    for v in o.data.vertices:
        v.co = Vector(fn(v.co.copy()))
    o.data.update()
    return o


def leaf(at, length, width, colour="#43a047", rot=(0, 0, 0)):
    """A pointed leaf starting at `at`, running along +X before turning."""
    n = 8
    top = [(length * i / n, width / 2 * math.sin(math.pi * i / n)) for i in range(n + 1)]
    bottom = [(u, -v) for u, v in reversed(top[1:-1])]
    return extrude(top + bottom, width * 0.14, colour, at=at, plane="xy", rot=rot)


def surf(rx, ry, rz, at, dirs, size, colour, squash=0.5, sides=8):
    """Small dots on an ellipsoid at the given (azimuth, elevation) degrees; azimuth -90 is the front."""
    for a, e in dirs:
        a, e = math.radians(a), math.radians(e)
        p = (at[0] + rx * math.cos(e) * math.cos(a), at[1] + ry * math.cos(e) * math.sin(a), at[2] + rz * math.sin(e))
        ball(size, p, colour, sides=sides, scale=(1, 1, 1 if squash == 1 else squash + 0.3))


def disc(r, z0, z1, colour, at=(0, 0, 0), sides=28, round_=0.0):
    c = round_
    return lathe([(0, z0), (r - c, z0), (r, z0 + c), (r, z1 - c), (r - c, z1), (0, z1)], colour, at=at, sides=sides)


def scatter(n, radius, seed):
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        a = i * 2.39996
        r = radius * math.sqrt((i + 0.5) / n)
        out.append((r * math.cos(a), r * math.sin(a), rnd))
    return out


@model("peach")
def peach():
    o = ball(0.04, (0, 0, 0.038), "#ffb04a", sides=48)

    def shape(c):
        x, y, z = c
        a = math.atan2(x, -y)
        k = 1 - 0.2 * math.exp(-((a / 0.16) ** 2)) - 0.08 * math.exp(-(((abs(a) - math.pi) / 0.22) ** 2))
        x, y = x * k, y * k
        z *= 0.94 - 0.16 * math.exp(-((x * x + y * y) / 0.0002))
        return (x, y, z)

    # a soft blush on one cheek, in steps
    def near(c):
        return (c - Vector((0.028, -0.024, 0.008))).length

    for colour, reach in (("#ff9a48", 0.062), ("#ff8148", 0.049), ("#f66545", 0.037), ("#e94b45", 0.025)):
        paint(o, colour, lambda c, reach=reach: near(c) < reach)
    warp(o, shape)
    rod((0, 0, 0.066), (0, 0, 0.08), 0.0035, "#6d4c41")
    leaf((0, 0, 0.073), 0.048, 0.025, "#558b2f", rot=(35, -18, 14))


def peanut_shell(at, turn, tip=0.0):
    prof = [
        (0, -0.034),
        (0.01, -0.032),
        (0.0155, -0.022),
        (0.015, -0.012),
        (0.0085, -0.001),
        (0.0135, 0.01),
        (0.0145, 0.022),
        (0.01, 0.031),
        (0, 0.034),
    ]
    o = lathe(prof, "#e3a543", sides=14, at=at, rot=(90 - tip, 0, turn))
    return paint(
        o, "#c07a22", lambda c: int((c.z + 1) * 190) % 3 == 0 and int(math.atan2(c.y, c.x) * 2.3 + 20) % 2 == 0
    )


@model("peanuts")
def peanuts():
    peanut_shell((-0.02, 0.006, 0.0155), 35)
    peanut_shell((0.018, 0.008, 0.0155), -50)
    peanut_shell((-0.001, 0.004, 0.037), 75, tip=8)
    for p, t in [((-0.012, -0.022, 0.0075), 20), ((0.008, -0.021, 0.0075), -35), ((0.027, -0.013, 0.0075), 60)]:
        ball(0.0095, p, "#a9492a", scale=(1.45, 0.9, 0.8), sides=10, rot=(0, 0, t))


@model("pear")
def pear():
    lathe(
        [
            (0, 0.004),
            (0.016, 0),
            (0.031, 0.006),
            (0.038, 0.022),
            (0.037, 0.036),
            (0.028, 0.052),
            (0.02, 0.066),
            (0.018, 0.08),
            (0.012, 0.09),
            (0, 0.093),
        ],
        "#b5cc18",
        sides=24,
    )
    tube([(0, 0, 0.09), (-0.001, 0, 0.102), (-0.006, 0, 0.114)], 0.0028, "#6d4c41")
    leaf((-0.001, 0, 0.099), 0.028, 0.015, "#558b2f", rot=(30, -20, 0))


@model("pickle")
def pickle():
    pts = [
        (-0.062, 0, 0.022),
        (-0.056, 0, 0.021),
        (-0.04, 0, 0.019),
        (-0.015, 0, 0.017),
        (0.015, 0, 0.018),
        (0.04, 0, 0.022),
        (0.056, 0, 0.028),
        (0.062, 0, 0.031),
    ]
    rs = [0.006, 0.013, 0.017, 0.018, 0.018, 0.017, 0.013, 0.006]
    tube(pts, rs, "#4f8f2f", sides=14)
    rnd = random.Random(4)
    for i in range(46):
        k = 1 + i % 6
        a = rnd.uniform(0, TAU)
        p = Vector(pts[k]).lerp(Vector(pts[k + 1]), rnd.random())
        r = rs[k] * 0.9 if k < 6 else rs[k] * 0.75
        ball(0.0034, (p.x, r * math.cos(a), p.z + r * math.sin(a)), "#8bbf4a" if i % 3 == 0 else "#2e6b25", sides=6)
    tube([(x, -r * 0.99, z) for (x, _, z), r in zip(pts[1:-1], rs[1:-1], strict=False)], 0.0015, "#2e6b25", sides=6)


@model("pie")
def pie():
    lathe([(0, 0), (0.085, 0), (0.108, 0.038), (0.116, 0.04), (0.11, 0.045), (0, 0.045)], "#b8bcc2", sides=32)
    lathe([(0, 0.038), (0.106, 0.042), (0.098, 0.058), (0.07, 0.072), (0.035, 0.08), (0, 0.082)], "#eda63a", sides=32)
    for i in range(20):
        a = TAU * i / 20
        ball(0.015, (0.104 * math.cos(a), 0.104 * math.sin(a), 0.048), "#d9861f", scale=(1.1, 1.1, 0.75), sides=8)
    for a in (30, 90, 150):
        t = math.radians(a)
        d = Vector((math.cos(t), math.sin(t), 0))
        tube(
            [d * -0.03 + Vector((0, 0, 0.078)), Vector((0, 0, 0.0825)), d * 0.03 + Vector((0, 0, 0.078))],
            0.0035,
            "#8d4a12",
            sides=6,
        )


@model("pineapple")
def pineapple():
    prof = [(0, 0), (0.04, 0.004), (0.058, 0.03), (0.064, 0.075), (0.058, 0.125), (0.038, 0.155), (0, 0.162)]
    lathe(prof, "#f9b522", sides=20)

    def rad(z):
        for (r0, z0), (r1, z1) in itertools.pairwise(prof):
            if z0 <= z <= z1:
                return r0 + (r1 - r0) * (z - z0) / (z1 - z0)
        return 0.03

    for row, z in enumerate([0.022, 0.044, 0.066, 0.088, 0.11, 0.132]):
        for i in range(12):
            a = TAU * (i + 0.5 * (row % 2)) / 12
            r = rad(z)
            p = (r * math.cos(a), r * math.sin(a), z)
            cyl(0.012, 0.012, p, "#e58a0c", r2=0, sides=4, rot=(0, 90, math.degrees(a)))
    for ring, (n, out, h, base) in enumerate(
        [(8, 0.062, 0.195, 0.15), (7, 0.042, 0.225, 0.152), (5, 0.022, 0.25, 0.155)]
    ):
        for i in range(n):
            a = TAU * (i + ring * 0.37) / n
            d = Vector((math.cos(a), math.sin(a), 0))
            tube(
                [
                    d * 0.01 + Vector((0, 0, base)),
                    d * out * 0.6 + Vector((0, 0, (base + h) / 2 + 0.008)),
                    d * out + Vector((0, 0, h)),
                ],
                [0.012, 0.01, 0.001],
                "#2e7d32" if ring % 2 else "#558b2f",
                sides=4,
            )


def sector(r0, r1, a0, a1, n=10):
    out = [
        (r1 * math.cos(math.radians(a0 + (a1 - a0) * i / n)), r1 * math.sin(math.radians(a0 + (a1 - a0) * i / n)))
        for i in range(n + 1)
    ]
    if r0 <= 0:
        return [*out, (0, 0)]
    return out + [
        (r0 * math.cos(math.radians(a1 - (a1 - a0) * i / n)), r0 * math.sin(math.radians(a1 - (a1 - a0) * i / n)))
        for i in range(n + 1)
    ]


@model("pizza")
def pizza():
    extrude(sector(0, 0.17, 66, 114), 0.012, "#e8a13a", at=(0, 0, 0.006), plane="xy")
    extrude(sector(0, 0.163, 67.5, 112.5), 0.006, "#ffd36b", at=(0, 0, 0.014), plane="xy")
    tube(arc((0, 0, 0.014), 0.17, 66, 114, "xy", 10), 0.015, "#d98a22", sides=10)
    for x, y in [(-0.016, 0.135), (0.028, 0.128), (0.002, 0.098), (-0.012, 0.064), (0.012, 0.042)]:
        cyl(0.015 if y > 0.05 else 0.009, 0.005, (x, y, 0.018), "#d32f2f", sides=14)
    for x, y in [(0.014, 0.075), (-0.028, 0.105), (0.006, 0.152)]:
        ball(0.005, (x, y, 0.017), "#fff0b0", scale=(1, 1, 0.5), sides=8)


@model("popcorn")
def popcorn():
    n = 16
    for i in range(n):
        a0, a1 = TAU * i / n, TAU * (i + 1) / n
        v = [(r * math.cos(a), r * math.sin(a), z) for r, z in ((0.05, 0), (0.072, 0.13)) for a in (a0, a1)]
        mesh(
            [*v, (0, 0, 0), (0, 0, 0.12)],
            [(0, 1, 3, 2), (0, 4, 1), (2, 3, 5), (0, 2, 5, 4), (1, 4, 5, 3)],
            "#e53935" if i % 2 else "#f5f5f5",
        )
    torus(0.072, 0.004, (0, 0, 0.13), "#e53935", sides=16)
    rnd = random.Random(2)
    k = 0
    for count, rad, z in [(12, 0.056, 0.136), (8, 0.036, 0.156), (4, 0.017, 0.174)]:
        for i in range(count):
            a = TAU * i / count + z * 40
            c = Vector((rad * math.cos(a), rad * math.sin(a), z))
            col = ["#fff1c1", "#ffd54f", "#ffe69a"][k % 3]
            k += 1
            ball(0.015, c, col, sides=8)
            for _ in range(2):
                d = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(0, 1))).normalized()
                ball(0.01, c + d * 0.011, col, sides=6)
    ball(0.04, (0, 0, 0.128), "#ffe082", scale=(1.4, 1.4, 0.8))


@model("pot of food")
def pot_of_food():
    lathe(
        [
            (0, 0),
            (0.085, 0),
            (0.11, 0.025),
            (0.115, 0.09),
            (0.122, 0.095),
            (0.122, 0.105),
            (0.106, 0.105),
            (0.102, 0.08),
            (0, 0.08),
        ],
        "#5f6368",
        sides=32,
    )
    for s in (-1, 1):
        tube(
            [(s * 0.11, -0.035, 0.085), (s * 0.15, -0.028, 0.088), (s * 0.15, 0.028, 0.088), (s * 0.11, 0.035, 0.085)],
            0.01,
            "#45484d",
        )
    disc(0.104, 0.078, 0.09, "#f2a430")
    for i, (x, y, rnd) in enumerate(scatter(26, 0.09, 5)):
        c = ["#fff0b3", "#d84315", "#7cb342", "#8d5524"][i % 4]
        if i % 2:
            box((0.018, 0.012, 0.012), (x, y, 0.092), c, bevel=0.003, rot=(0, 0, rnd.uniform(0, 180)))
        else:
            ball(0.01, (x, y, 0.09), c, scale=(1, 1, 0.7), sides=8)


@model("poultry leg")
def poultry_leg():
    tube(
        [
            (0.075, 0, 0.042),
            (0.06, 0, 0.042),
            (0.035, 0, 0.043),
            (0.01, 0, 0.042),
            (-0.015, 0, 0.042),
            (-0.04, 0, 0.042),
            (-0.058, 0, 0.042),
        ],
        [0.014, 0.033, 0.042, 0.034, 0.019, 0.013, 0.011],
        "#c96a45",
        sides=18,
    )
    rod((-0.05, 0, 0.042), (-0.095, 0, 0.042), 0.0085, "#fbe8c4")
    for dy in (-0.009, 0.009):
        ball(0.0125, (-0.097, dy, 0.042), "#fbe8c4", sides=10)
    for x, z in [(0.04, 0.078), (0.018, 0.074)]:
        ball(0.009, (x, -0.018, z), "#a84e2c", scale=(1.4, 1, 0.6), sides=8)


@model("pouring liquid")
def pouring_liquid():
    tilt = 112
    base = Vector((-0.06, 0, 0.19))
    m = Matrix.Rotation(math.radians(tilt), 3, "Y")
    lathe(
        [(0, 0), (0.038, 0), (0.048, 0.11), (0.042, 0.11), (0.033, 0.008), (0, 0.008)],
        "#dfe5ea",
        at=base,
        rot=(0, tilt, 0),
        sides=24,
    )
    torus(0.046, 0.004, base + m @ Vector((0, 0, 0.11)), "#aeb7bf", rot=(0, tilt, 0))
    lathe(
        [(0, 0.008), (0.036, 0.008), (0.042, 0.07), (0, 0.07)],
        "#8d5a44",
        at=base + m @ Vector((0.0015, 0, 0.004)),
        rot=(0, tilt, 0),
    )
    lip = base + m @ Vector((0.046, 0, 0.11))
    inner = base + m @ Vector((0.034, 0, 0.065))
    tube(
        [
            inner,
            lip + Vector((-0.004, 0, 0.002)),
            lip + Vector((0.012, 0, -0.012)),
            lip + Vector((0.019, 0, -0.04)),
            Vector((lip.x + 0.021, 0, 0.006)),
        ],
        [0.008, 0.009, 0.009, 0.007, 0.007],
        "#8d5a44",
        sides=10,
    )
    disc(0.033, 0, 0.007, "#8d5a44", at=(lip.x + 0.021, 0, 0), round_=0.003)


@model("pretzel")
def pretzel():
    right = [(0.035, 0.095), (0.055, 0.108), (0.08, 0.098), (0.092, 0.07), (0.08, 0.035), (0.045, 0.012)]
    ctrl = [(-0.046, -0.012, 0.018), (-0.024, -0.016, 0.038), (0.004, -0.016, 0.062)]
    ctrl += [(x, 0, z) for x, z in right] + [(0, 0, 0.006)] + [(-x, 0, z) for x, z in reversed(right)]
    ctrl += [(-0.004, 0.0, 0.062), (0.024, -0.015, 0.038), (0.046, -0.012, 0.018)]
    c = [Vector(p) for p in ctrl]
    c = [c[0], *c, c[-1]]
    path = []
    for a, b, d, e in zip(c, c[1:], c[2:], c[3:], strict=False):
        for k in range(4):
            t = k / 4
            path.append(
                0.5 * (2 * b + (d - a) * t + (2 * a - 5 * b + 4 * d - e) * t * t + (3 * b - a - 3 * d + e) * t**3)
            )
    path.append(c[-2])
    tube(path, 0.0105, "#c4741c", sides=10)
    for i in range(2, len(path) - 1, 3):
        p = path[i]
        box((0.005, 0.004, 0.005), (p.x + 0.003 * (-1) ** i, p.y - 0.0105, p.z), "#ffffff", rot=(0, 30 * i, 0))


@model("red apple")
def red_apple():
    o = lathe(
        [
            (0, 0.008),
            (0.016, 0),
            (0.026, 0.003),
            (0.035, 0.011),
            (0.041, 0.023),
            (0.043, 0.037),
            (0.042, 0.05),
            (0.037, 0.063),
            (0.029, 0.072),
            (0.019, 0.076),
            (0.01, 0.073),
            (0, 0.066),
        ],
        "#f4421f",
        sides=28,
    )
    paint(o, "#d01030", lambda c: c.z < 0.022)
    tube([(0, 0, 0.064), (-0.002, 0, 0.082), (-0.01, 0, 0.096)], 0.003, "#5d4037")
    leaf((-0.002, 0, 0.08), 0.042, 0.022, "#43a047", rot=(35, -22, 0))


@model("rice cracker")
def rice_cracker():
    # stands on edge, facing the front
    cyl(0.045, 0.012, (0, 0, 0.045), "#f0951f", axis="y", sides=28, bevel=0.004)
    box((0.05, 0.02, 0.067), (0, 0, 0.033), "#333333", bevel=0.003)
    random.Random(3)
    for x, z in [(-0.03, 0.062), (-0.012, 0.08), (0.016, 0.078), (0.033, 0.055), (-0.035, 0.035), (0.035, 0.03)]:
        ball(0.0045, (x, -0.006, z), "#c96a0c", scale=(1.2, 0.5, 1), sides=8)


@model("roasted sweet potato")
def sweet_potato():
    xs = [-0.052, -0.04, -0.015, 0.015, 0.045, 0.07, 0.09]
    rs = [0.028, 0.035, 0.038, 0.035, 0.027, 0.015, 0.004]
    pts = [(x, 0, 0.04 - (0.012 if x > 0.06 else 0)) for x in xs]
    tube(pts, rs, "#b83270", sides=18)
    cyl(0.028, 0.008, (-0.054, 0, 0.04), "#8e1f57", axis="x", sides=18)
    cyl(0.025, 0.006, (-0.058, 0, 0.04), "#ffd35c", axis="x", sides=18)
    for x, z, r in [(-0.02, 0.066, 0.031), (0.008, 0.05, 0.033), (0.035, 0.058, 0.026), (-0.005, 0.03, 0.035)]:
        ball(0.004, (x, -r, z), "#7b1038", scale=(1.6, 0.8, 0.8), sides=8)


@model("root vegetable")
def root_vegetable():
    lathe(
        [
            (0, 0),
            (0.003, 0.004),
            (0.007, 0.025),
            (0.025, 0.038),
            (0.044, 0.06),
            (0.047, 0.08),
            (0.036, 0.1),
            (0.016, 0.111),
            (0, 0.113),
        ],
        "#c2183a",
        sides=22,
    )
    for tip, end in [((-0.03, 0, 0.15), 1), ((0.01, 0.01, 0.168), 2), ((0.04, -0.005, 0.142), 3)]:
        tube([(0, 0, 0.108), (tip[0] * 0.5, tip[1] * 0.5, 0.13), tip], 0.0045, "#558b2f", sides=6)
        for dx, dz, r in [(0, 0.008, 0.02), (-0.016, -0.002, 0.014), (0.016, 0, 0.015)]:
            ball(
                r, (tip[0] + dx, tip[1], tip[2] + dz), "#689f38" if end % 2 else "#7cb342", scale=(1, 0.45, 1), sides=10
            )


@model("sake")
def sake():
    x = 0.022
    lathe([(0, 0), (0.03, 0), (0.037, 0.02), (0.035, 0.055), (0.018, 0.092)], "#8fc3cc", at=(x, 0, 0), sides=24)
    lathe(
        [(0.018, 0.092), (0.014, 0.11), (0.02, 0.135), (0.015, 0.135), (0.01, 0.11), (0, 0.1)],
        "#e8eef0",
        at=(x, 0, 0),
        sides=24,
    )
    cx = -0.035
    lathe(
        [(0, 0), (0.016, 0), (0.018, 0.006), (0.027, 0.038), (0.023, 0.038), (0.018, 0.02), (0, 0.02)],
        "#a9d3da",
        at=(cx, -0.025, 0),
        sides=24,
    )
    disc(0.0225, 0.022, 0.032, "#f3f8fa", at=(cx, -0.025, 0))


@model("salad")
def salad():
    lathe(
        [(0, 0), (0.045, 0), (0.05, 0.012), (0.085, 0.03), (0.105, 0.07), (0.097, 0.07), (0.078, 0.04), (0, 0.025)],
        "#f1ede2",
        sides=32,
    )
    torus(0.101, 0.005, (0, 0, 0.07), "#4a90c2", sides=32)
    disc(0.092, 0.03, 0.062, "#558b2f")
    rnd = random.Random(8)
    for i, (x, y, _) in enumerate(scatter(30, 0.08, 1)):
        z = 0.064 + 0.028 * (1 - (x * x + y * y) / 0.0064)
        ball(
            0.026,
            (x, y, z),
            ["#7cb342", "#9ccc65", "#558b2f"][i % 3],
            scale=(1, 0.75, 0.35),
            sides=9,
            rot=(rnd.uniform(-35, 35), rnd.uniform(-35, 35), rnd.uniform(0, 180)),
        )
    ball(0.06, (0, 0, 0.058), "#689f38", scale=(1.2, 1.2, 0.5))
    for x, y in [(-0.04, -0.03), (0.035, -0.045), (0.045, 0.025), (-0.015, 0.045)]:
        ball(0.016, (x, y, 0.096), "#e53935", sides=10)
    for x, y in [(0.0, -0.01), (-0.055, 0.015), (0.015, -0.062)]:
        cyl(0.018, 0.006, (x, y, 0.097 if abs(y) < 0.05 else 0.085), "#dcedc8", sides=14, rot=(20, 10, 0))
        cyl(0.012, 0.008, (x, y, 0.097 if abs(y) < 0.05 else 0.085), "#aed581", sides=10, rot=(20, 10, 0))
    for x, y in [(-0.02, -0.05), (0.02, 0.012)]:
        box((0.05, 0.008, 0.006), (x, y, 0.098), "#ff8f00", rot=(0, 8, 40))


@model("salt")
def salt():
    lathe([(0, 0), (0.033, 0), (0.035, 0.008), (0.031, 0.05)], "#f7f7f7", sides=8)
    lathe([(0.031, 0.05), (0.027, 0.085), (0.025, 0.09), (0, 0.09)], "#b7dbe3", sides=8)
    torus(0.034, 0.0025, (0, 0, 0.007), "#8fc3cc", sides=8)
    lathe([(0, 0.088), (0.028, 0.088), (0.028, 0.108), (0.022, 0.118), (0.012, 0.122), (0, 0.123)], "#a7abb0", sides=20)
    for x, y in [(0, -0.01), (-0.009, 0.005), (0.009, 0.005)]:
        cyl(0.0032, 0.004, (x, y, 0.1218), "#3c4043", sides=8)
    text("SALT", 0.018, 0.004, (0, -0.0315, 0.033), "#455a64")


def rounded_slice(w, h):
    pts = [(-w / 2, 0), (w / 2, 0), (w / 2, h * 0.68)]
    pts += [
        (w * 0.55 * math.cos(t), h * 0.68 + h * 0.32 * math.sin(t)) for t in [math.pi * i / 12 for i in range(1, 12)]
    ]
    return [*pts, (-w / 2, h * 0.68)]


@model("sandwich")
def sandwich():
    def bread(z):
        outline = [(u, v - 0.052) for u, v in rounded_slice(0.11, 0.108)]
        extrude(outline, 0.018, "#d8861f", at=(0, 0, z), plane="xy")
        extrude([(u * 0.91, v * 0.91) for u, v in outline], 0.02, "#fbe0ae", at=(0, 0, z), plane="xy")

    bread(0.009)
    n = 36
    lettuce = [
        (0.063 * math.cos(TAU * i / n) * (1 + 0.09 * (i % 2)), 0.061 * math.sin(TAU * i / n) * (1 + 0.09 * (i % 2)))
        for i in range(n)
    ]
    box((0.105, 0.102, 0.012), (0, 0, 0.022), "#ef9a9a", bevel=0.004)
    for x, y in [(-0.032, -0.045), (0.032, -0.045), (0.044, 0.02), (-0.044, 0.025)]:
        cyl(0.022, 0.01, (x, y, 0.032), "#d32f2f", sides=16)
    box((0.108, 0.106, 0.006), (0, 0, 0.039), "#ffca28", rot=(0, 0, 6))
    extrude(lettuce, 0.007, "#8bc34a", at=(0, 0, 0.045), plane="xy")
    bread(0.057)


@model("shallow pan of food")
def shallow_pan():
    lathe(
        [(0, 0), (0.15, 0), (0.172, 0.04), (0.178, 0.043), (0.172, 0.047), (0.164, 0.043), (0.145, 0.012), (0, 0.012)],
        "#55585c",
        sides=36,
    )
    for s in (-1, 1):
        tube(
            [(s * 0.165, -0.05, 0.04), (s * 0.208, -0.038, 0.042), (s * 0.208, 0.038, 0.042), (s * 0.165, 0.05, 0.04)],
            0.009,
            "#6d7075",
        )
    disc(0.152, 0.01, 0.027, "#f2b02e", sides=36)
    for i, (x, y, rnd) in enumerate(scatter(60, 0.138, 9)):
        k = i % 5
        a = rnd.uniform(0, 180)
        if k in (0, 3):
            box((0.038, 0.009, 0.008), (x, y, 0.029), "#5a9e32", bevel=0.002, rot=(0, 0, a))
        elif k == 1:
            ball(0.016, (x, y, 0.028), "#8d4b2a", scale=(1.4, 0.9, 0.6), sides=8, rot=(0, 0, a))
        elif k == 2:
            box((0.028, 0.008, 0.008), (x, y, 0.029), "#d84315", bevel=0.002, rot=(0, 0, a))
        else:
            ball(0.008, (x, y, 0.028), "#fff3d0", sides=6)


@model("shaved ice")
def shaved_ice():
    lathe([(0, 0), (0.008, 0.002), (0.052, 0.09), (0.055, 0.094), (0.048, 0.094), (0, 0.075)], "#e6eaee", sides=24)
    o = ball(0.05, (0, 0, 0.108), "#f8fbff", sides=28)
    rnd = random.Random(6)
    warp(o, lambda c: c * (1 + rnd.uniform(-0.035, 0.035)))
    paint(o, "#f0608f", lambda c: c.z > 0.008 + 0.008 * math.sin(math.atan2(c.y, c.x) * 6))
    tube([(0.012, -0.016, 0.09), (0.062, -0.036, 0.185)], 0.0065, "#1e88e5", sides=10)


@model("shortcake")
def shortcake():
    # a wedge seen from its side: point to +x, rounded back to -x
    def wedge(z, h, colour, grow=0.0):
        extrude(
            [
                (0.065 + grow, 0),
                (-0.055 - grow, 0.05 + grow),
                (-0.064 - grow, 0.025),
                (-0.067 - grow, 0),
                (-0.064 - grow, -0.025),
                (-0.055 - grow, -0.05 - grow),
            ],
            h,
            colour,
            at=(0, 0, z + h / 2),
            plane="xy",
        )

    wedge(0, 0.022, "#ffa52c")
    wedge(0.022, 0.014, "#fff3e6", 0.001)
    wedge(0.036, 0.022, "#ffa52c")
    wedge(0.058, 0.012, "#ffd3cb", 0.002)
    for x in (-0.04, -0.008, 0.022):
        y = -0.05 * (0.065 - x) / 0.12
        ball(0.009, (x, y, 0.029), "#ef4123", scale=(1.3, 0.55, 0.75), sides=10)
    for x in (-0.045, -0.005):
        ball(0.016, (x, 0, 0.072), "#fff8f0", scale=(1, 1, 0.65), sides=10)
    lathe(
        [(0, 0), (0.008, 0.004), (0.019, 0.022), (0.016, 0.031), (0, 0.035)], "#f4511e", at=(-0.025, 0, 0.069), sides=14
    )
    for a in range(0, 360, 60):
        leaf((-0.025, 0, 0.104), 0.013, 0.007, "#7cb342", rot=(0, 10, a))
    for a, z in [(-90, 0.087), (-130, 0.095), (-50, 0.093), (-70, 0.081), (-115, 0.081)]:
        t = math.radians(a)
        r = 0.0185 if z > 0.086 else 0.015
        ball(0.0022, (-0.025 + r * math.cos(t), r * math.sin(t), z), "#fff59d", sides=6)


@model("slice of cake")
def slice_of_cake():
    # chocolate layers with pink frosting and a cherry, to differ from the shortcake
    def wedge(z, h, colour, grow=0.0):
        extrude(
            [
                (-0.065 - grow, 0),
                (0.055 + grow, -0.052 - grow),
                (0.064 + grow, -0.027),
                (0.067 + grow, 0),
                (0.064 + grow, 0.027),
                (0.055 + grow, 0.052 + grow),
            ],
            h,
            colour,
            at=(0, 0, z + h / 2),
            plane="xy",
        )

    wedge(0, 0.022, "#6d3b24")
    wedge(0.022, 0.008, "#fbe3c4", 0.001)
    wedge(0.03, 0.022, "#6d3b24")
    wedge(0.052, 0.008, "#fbe3c4", 0.001)
    wedge(0.06, 0.022, "#6d3b24")
    wedge(0.082, 0.012, "#f48fb1", 0.002)
    tube(
        [
            (0.058, -0.051, 0.087),
            (0.067, -0.027, 0.087),
            (0.07, 0, 0.087),
            (0.067, 0.027, 0.087),
            (0.058, 0.051, 0.087),
        ],
        0.008,
        "#f48fb1",
    )
    ball(0.016, (0.035, 0, 0.104), "#fff8f0", scale=(1, 1, 0.6), sides=10)
    ball(0.012, (0.035, 0, 0.118), "#c62828", sides=12)
    tube([(0.035, 0, 0.127), (0.031, 0, 0.14), (0.022, 0, 0.147)], 0.0017, "#5d4037", sides=6)


@model("soft ice cream")
def soft_ice_cream():
    lathe(
        [(0, 0), (0.017, 0), (0.02, 0.012), (0.033, 0.085), (0.037, 0.087), (0.037, 0.103), (0, 0.103)],
        "#e89a2c",
        sides=20,
    )
    for i in range(10):
        a = TAU * i / 10
        rod(
            (0.021 * math.cos(a), 0.021 * math.sin(a), 0.016),
            (0.0335 * math.cos(a), 0.0335 * math.sin(a), 0.084),
            0.0022,
            "#b96f14",
            sides=5,
        )
    pts, rs = [], []
    n = 90
    for i in range(n + 1):
        f = i / n
        a = f * TAU * 3.6
        R = 0.028 * (1 - f) ** 0.9
        pts.append((R * math.cos(a), R * math.sin(a), 0.108 + 0.084 * f))
        rs.append(0.0165 * (1 - f) + 0.004)
    tube(pts, rs, "#fff0cf", sides=10)
    lathe([(0, 0.1), (0.03, 0.105), (0.016, 0.14), (0.004, 0.18), (0, 0.19)], "#f6dfae")
    tube([pts[-1], (0.006, 0, 0.2), (0.014, 0, 0.202)], [0.005, 0.003, 0.0008], "#fff0cf")


@model("spaghetti")
def spaghetti():
    lathe(
        [(0, 0), (0.08, 0), (0.13, 0.018), (0.135, 0.022), (0.128, 0.025), (0.085, 0.012), (0, 0.012)],
        "#eef0f2",
        sides=36,
    )
    lathe([(0, 0.006), (0.078, 0.009), (0.06, 0.032), (0.03, 0.045), (0, 0.048)], "#f2b53c", sides=24)
    rnd = random.Random(11)
    for i in range(30):
        R = rnd.uniform(0.015, 0.072)
        a0 = rnd.uniform(0, 360)
        cx, cy = rnd.uniform(-0.012, 0.012), rnd.uniform(-0.012, 0.012)
        z = 0.017 + 0.038 * (1 - R / 0.08)
        pts = arc((cx, cy, z), R, a0, a0 + rnd.uniform(140, 260), "xy", 10)
        tube(pts, 0.0032, "#ffd76a" if i % 2 else "#f7c24a", sides=5)
    ball(0.035, (0, 0, 0.053), "#c8321e", scale=(1, 1, 0.38), sides=14)
    for x, y, z in [(-0.018, -0.01, 0.063), (0.018, 0.008, 0.063), (0.0, 0.022, 0.061)]:
        ball(0.011, (x, y, z), "#8d3b22", sides=10)
    leaf((0, -0.012, 0.0645), 0.025, 0.014, "#43a047", rot=(10, -10, -40))
    # a fork lifting a few strands
    grey = "#9aa0a6"
    tube(
        [(0.012, 0, 0.11), (0.04, 0, 0.122), (0.085, 0, 0.126), (0.135, 0, 0.14)], [0.006, 0.0035, 0.004, 0.0065], grey
    )
    for dy in (-0.009, -0.003, 0.003, 0.009):
        tube([(0.018, 0, 0.113), (0.002, dy, 0.108), (-0.018, dy, 0.098)], [0.003, 0.0022, 0.0012], grey, sides=6)
    for k, (dx, dy) in enumerate([(-0.008, -0.007), (0.0, 0.0), (0.006, 0.007), (-0.012, 0.005)]):
        tube(
            [(dx * 1.6, dy * 1.6, 0.055), (dx * 0.5, dy, 0.08), (dx, dy, 0.104), (dx + 0.006, dy, 0.113)],
            0.0026,
            "#ffd76a" if k % 2 else "#f7c24a",
            sides=5,
        )


@model("spoon")
def spoon():
    # a table spoon leaning back, hollow of the bowl to the viewer
    silver, inner, edge = "#b8bec4", "#8f979e", "#e3e6e9"
    before = set(bpy.context.scene.collection.objects)
    n, rings = 32, (1.0, 0.75, 0.5, 0.25)

    def p(k, i, depth):
        t = TAU * i / n
        return (-0.045 + 0.034 * k * math.cos(t), 0.025 * k * math.sin(t), -depth * (1 - k * k))

    for depth, colour in ((0.006, inner), (0.013, silver)):
        verts = [p(k, i, depth) for k in rings for i in range(n)] + [(-0.045, 0, -depth)]
        faces = []
        for j in range(len(rings) - 1):
            for i in range(n):
                a, b = j * n + i, j * n + (i + 1) % n
                faces.append((a, b, b + n, a + n))
        last = (len(rings) - 1) * n
        faces += [(last + i, last + (i + 1) % n, len(verts) - 1) for i in range(n)]
        mesh(verts, faces, colour, metal=0.3)
    tube([p(1, i, 0) for i in range(n)], 0.0022, edge, closed=True, metal=0.3)
    tube(
        [(-0.013, 0, -0.002), (0.008, 0, -0.001), (0.04, 0, 0), (0.078, 0, 0)],
        [0.0058, 0.0044, 0.0062, 0.0085],
        silver,
        metal=0.3,
    )
    ball(0.0095, (0.08, 0, 0), silver, scale=(1.3, 1, 0.65), metal=0.3)
    bpy.context.view_layer.update()
    m = Matrix.Rotation(math.radians(-35), 4, "Y") @ Matrix.Rotation(math.radians(65), 4, "X")
    for o in set(bpy.context.scene.collection.objects) - before:
        o.data.transform(m @ o.matrix_world)
        o.matrix_world = Matrix()


@model("strawberry")
def strawberry():
    prof = [(0, 0), (0.008, 0.003), (0.022, 0.02), (0.03, 0.038), (0.029, 0.05), (0.018, 0.058), (0, 0.059)]
    lathe(prof, "#f4292a", sides=24)
    for row, (z, r) in enumerate([(0.011, 0.015), (0.022, 0.0232), (0.033, 0.0278), (0.045, 0.0294)]):
        n = 7 + row * 2
        for i in range(n):
            a = TAU * (i + 0.5 * (row % 2)) / n
            ball(0.0022, (r * math.cos(a), r * math.sin(a), z), "#ffe9a0", sides=6)
    for i in range(7):
        a = 360 * i / 7
        leaf((0, 0, 0.0595), 0.032, 0.014, "#7cb342", rot=(0, 8 if i % 2 else -6, a))
    tube([(0, 0, 0.058), (0.001, 0, 0.068), (0.006, 0, 0.075)], 0.003, "#558b2f")


@model("stuffed flatbread")
def stuffed_flatbread():
    # a pita pocket, open at the top
    n = 18
    half = [
        (0.075 * math.cos(math.radians(180 + 180 * i / n)), 0.07 + 0.07 * math.sin(math.radians(180 + 180 * i / n)))
        for i in range(n + 1)
    ]
    for y in (-0.022, 0.022):
        extrude(half, 0.011, "#f6d092", at=(0, y, 0), bevel=0.004)
    tube([(u, 0, v) for u, v in half], 0.024, "#e9b56b", sides=10)
    for x, z in [(-0.04, 0.035), (0.01, 0.022), (0.042, 0.045), (-0.008, 0.05), (0.028, 0.015)]:
        ball(0.006, (x, -0.028, z), "#d89a4a", scale=(1.2, 0.45, 0.9), sides=8)
    box((0.13, 0.034, 0.025), (0, 0, 0.06), "#7a4a2b", bevel=0.008)
    for i, x in enumerate([-0.055, -0.033, -0.011, 0.011, 0.033, 0.055]):
        ball(
            0.022,
            (x, 0.008 * (-1) ** i, 0.08 + 0.008 * (i % 2)),
            "#7cb342" if i % 2 else "#8bc34a",
            scale=(1, 0.55, 1),
            sides=9,
        )
    for x in (-0.042, 0.024):
        cyl(0.022, 0.008, (x, -0.012, 0.077), "#e53935", axis="y", sides=16)
        cyl(0.012, 0.01, (x, -0.012, 0.077), "#ff8a80", axis="y", sides=10)
    for x in (-0.008, 0.05):
        torus(0.015, 0.0035, (x, -0.014, 0.075), "#9c3d8f", axis="y", sides=14)
    for x in (-0.022, 0.035):
        box((0.02, 0.018, 0.03), (x, 0.006, 0.082), "#8d5524", bevel=0.005, rot=(0, 25, 0))


def nigiri(at, topping, stripes):
    x, y, z = at
    box((0.062, 0.032, 0.024), (x, y, z + 0.012), "#f7f5ee", bevel=0.01)
    xs = [-0.038, -0.026, -0.01, 0.01, 0.026, 0.038]
    zs = [0.016, 0.026, 0.03, 0.03, 0.026, 0.016]
    o = tube(
        [(a, 0, b) for a, b in zip(xs, zs, strict=False)], [0.006, 0.009, 0.01, 0.01, 0.009, 0.006], topping, sides=12
    )
    warp(o, lambda c: (c.x, c.y * 1.9, c.z))
    o.location = (x, y, z)
    if stripes:
        for sx in (-0.02, -0.002, 0.016):
            tube(
                [
                    (x + sx - 0.006, y - 0.016, z + 0.031),
                    (x + sx, y, z + 0.0395),
                    (x + sx + 0.008, y + 0.016, z + 0.031),
                ],
                0.0018,
                "#ffe0c2",
                sides=6,
            )


@model("sushi")
def sushi():
    box((0.17, 0.11, 0.01), (0, 0, 0.005), "#4a3b35", bevel=0.003)
    nigiri((-0.035, -0.018, 0.01), "#d81b43", False)
    nigiri((0.035, 0.022, 0.01), "#ff7a2f", True)
    cyl(0.017, 0.028, (0.052, -0.028, 0.024), "#1f3b2a", sides=16)
    cyl(0.0145, 0.03, (0.052, -0.028, 0.024), "#f7f5ee", sides=16)
    cyl(0.006, 0.032, (0.052, -0.028, 0.024), "#ef5350", sides=10)


@model("tamale")
def tamale():
    pts = [(x, 0, 0.03) for x in (-0.07, -0.062, -0.03, 0.03, 0.062, 0.07)]
    tube(pts, [0.022, 0.029, 0.031, 0.031, 0.029, 0.025], "#f2d27a", sides=16)
    for i in range(12):
        a = TAU * i / 12
        tube(
            [
                (x, r * math.cos(a), 0.03 + r * math.sin(a))
                for x, r in [(-0.062, 0.029), (-0.03, 0.031), (0.03, 0.031), (0.062, 0.029)]
            ],
            0.0016,
            "#d9ad4e",
            sides=5,
        )
    # open front end showing masa, tied near the back
    cyl(0.021, 0.006, (-0.072, 0, 0.03), "#ffc21a", axis="x", sides=18)
    torus(0.023, 0.004, (-0.072, 0, 0.03), "#fbe7a5", axis="x", sides=18)
    cyl(0.009, 0.008, (-0.073, 0, 0.03), "#e8890c", axis="x", sides=10)
    torus(0.032, 0.0035, (0.015, 0, 0.03), "#fff3c4", axis="x", sides=20)
    for dy, dz in [(-0.018, 0.02), (0.01, 0.026)]:
        tube([(0.015, 0, 0.062), (0.03, dy, 0.062 + dz * 0.5)], [0.004, 0.0015], "#fff3c4", sides=6)
    ball(0.006, (0.015, 0, 0.063), "#fff3c4", sides=8)
    tube([(0.064, 0, 0.03), (0.082, 0, 0.03), (0.098, 0, 0.032)], [0.026, 0.011, 0.02], "#e5bd62", sides=10)


@model("tangerine")
def tangerine():
    lathe(
        [(0, 0.004), (0.02, 0), (0.035, 0.01), (0.042, 0.03), (0.036, 0.05), (0.022, 0.061), (0.008, 0.062), (0, 0.06)],
        "#ff8f00",
        sides=24,
    )
    surf(
        0.0405,
        0.0405,
        0.029,
        (0, 0, 0.031),
        [(-50, 30), (-30, 10), (-60, 5), (-25, 35), (-130, -10), (20, 20), (120, 10)],
        0.0024,
        "#e86a00",
    )
    tube([(0, 0, 0.058), (-0.001, 0, 0.07), (-0.004, 0, 0.076)], 0.0038, "#556b2f")
    leaf((0, 0, 0.065), 0.04, 0.022, "#558b2f", rot=(30, -10, 0))


@model("teacup without handle")
def teacup():
    lathe([(0, 0), (0.022, 0), (0.024, 0.008)], "#5f9ea0", sides=28)
    lathe(
        [(0.024, 0.008), (0.033, 0.018), (0.037, 0.075), (0.033, 0.075), (0.029, 0.02), (0, 0.016)], "#bccfd4", sides=28
    )
    disc(0.0325, 0.05, 0.066, "#7cb342")
    torus(0.0352, 0.0022, (0, 0, 0.075), "#8fb3bb", sides=28)


@model("teapot")
def teapot():
    red = "#ee5d47"
    lathe([(0, 0), (0.04, 0), (0.042, 0.01)], "#c43e2e", sides=28)
    lathe([(0.042, 0.01), (0.064, 0.03), (0.068, 0.055), (0.055, 0.082), (0.032, 0.095), (0, 0.096)], red, sides=28)
    torus(0.031, 0.004, (0, 0, 0.095), "#f2a02c", sides=24)
    lathe([(0, 0.093), (0.029, 0.095), (0.02, 0.107), (0, 0.11)], red)
    ball(0.011, (0, 0, 0.117), "#c43e2e", sides=12)
    tube(
        [(-0.055, 0, 0.04), (-0.085, 0, 0.055), (-0.095, 0, 0.082), (-0.115, 0, 0.1)],
        [0.018, 0.012, 0.009, 0.007],
        red,
        sides=10,
    )
    tube(
        [(0.052, 0, 0.078), (0.09, 0, 0.09), (0.11, 0, 0.065), (0.098, 0, 0.038), (0.06, 0, 0.03)],
        0.0085,
        red,
        sides=10,
    )


@model("tropical drink")
def tropical_drink():
    glass = "#dceaf0"
    lathe([(0, 0), (0.033, 0), (0.033, 0.004), (0.006, 0.01), (0.005, 0.05), (0.012, 0.056)], glass, sides=24)
    bands = [
        [(0, 0.054), (0.012, 0.056), (0.03, 0.07), (0.035, 0.085)],
        [(0.035, 0.085), (0.033, 0.103)],
        [(0.033, 0.103), (0.028, 0.122)],
        [(0.028, 0.122), (0.028, 0.132)],
        [(0.028, 0.132), (0.032, 0.15), (0, 0.15)],
    ]
    for prof, c in zip(bands, ["#e53918", "#ff6f00", "#ffa000", "#ffd54f", "#fff3cf"], strict=False):
        lathe(prof, c, sides=24)
    torus(0.0322, 0.0022, (0, 0, 0.151), glass, sides=24)
    tube([(-0.006, 0, 0.14), (0.02, 0, 0.19), (0.045, 0, 0.198)], 0.0035, "#e53935")
    cx, cz = -0.03, 0.153
    half = [(math.cos(math.pi * i / 12), math.sin(math.pi * i / 12)) for i in range(13)]
    extrude([(0.025 * u, 0.025 * v) for u, v in half], 0.008, "#fb8c00", at=(cx, -0.004, cz), rot=(0, -25, 0))
    extrude([(0.019 * u, 0.019 * v + 0.001) for u, v in half], 0.01, "#ffd54f", at=(cx, -0.004, cz), rot=(0, -25, 0))
    rod((-0.028, -0.004, 0.165), (-0.047, -0.004, 0.2), 0.0016, "#c8a165")
    ball(0.009, (-0.043, -0.004, 0.193), "#c62828", sides=10)


@model("tumbler glass")
def tumbler():
    glass = "#d5e0e6"
    lathe([(0, 0), (0.036, 0), (0.037, 0.012)], glass, sides=28)
    lathe([(0.037, 0.012), (0.038, 0.042), (0, 0.042)], "#b5651d", sides=28)
    lathe([(0.038, 0.042), (0.042, 0.095), (0.038, 0.095), (0.035, 0.044)], glass, sides=28)
    disc(0.0355, 0.041, 0.044, "#e59a3a")
    torus(0.04, 0.0028, (0, 0, 0.095), "#f4f8fa", sides=28)


@model("waffle")
def waffle():
    box((0.12, 0.12, 0.014), (0, 0, 0.007), "#e8a33a", bevel=0.004)
    for i in range(5):
        p = -0.056 + 0.028 * i
        box((0.009, 0.12, 0.012), (p, 0, 0.018), "#f7bd52", bevel=0.002)
        box((0.12, 0.009, 0.0125), (0, p, 0.018), "#f7bd52", bevel=0.002)
    box((0.034, 0.034, 0.012), (0.004, -0.006, 0.03), "#ffe066", bevel=0.004, rot=(0, 0, 22))


@model("watermelon")
def watermelon():
    # a half-round slice standing on its rind
    def half(R, depth, colour):
        n = 24
        pts = [(R * math.cos(math.pi + math.pi * i / n), R * math.sin(math.pi + math.pi * i / n)) for i in range(n + 1)]
        extrude(pts, depth, colour, at=(0, 0, 0.13))

    half(0.13, 0.04, "#558b2f")
    half(0.117, 0.042, "#e8f0b8")
    half(0.106, 0.044, "#f4545f")
    for x, z in [(-0.06, 0.1), (-0.025, 0.075), (0.012, 0.095), (0.05, 0.072), (0.065, 0.108), (-0.005, 0.048)]:
        for y in (-0.022, 0.022):
            ball(0.0065, (x, y, z), "#2b1d1d", scale=(0.75, 0.35, 1.25), sides=8, rot=(0, -x * 300, 0))


@model("wine glass")
def wine_glass():
    glass = "#dbe7ee"
    lathe([(0, 0), (0.035, 0), (0.033, 0.004), (0.005, 0.01), (0.004, 0.08), (0.008, 0.086)], glass, sides=28)
    lathe([(0, 0.084), (0.008, 0.086), (0.028, 0.098), (0.037, 0.12), (0.037, 0.13)], "#9b1030", sides=28)
    disc(0.035, 0.125, 0.13, "#c21f43")
    lathe(
        [(0.037, 0.13), (0.033, 0.165), (0.029, 0.178), (0.027, 0.178), (0.031, 0.163), (0.035, 0.13)], glass, sides=28
    )
