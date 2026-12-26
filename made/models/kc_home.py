"""Key-concept words: home things, a few foods, materials and tools."""

import math
import random

from kit import ball, box, cyl, extrude, lathe, mesh, model, rod, star_outline, text, torus, tube

STEEL, DARK, WHITE = "#b8c0c8", "#2b2b30", "#f4f2ec"


def slab(x0, x1, y0, y1, z0, z1, colour, bevel=0.0, metal=0.0):
    return box((x1 - x0, y1 - y0, z1 - z0), ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), colour, bevel, metal=metal)


def wavy(x0, x1, z0, z1, colour, amp, waves, y=0.0, thick=0.004, pinch=None, n=40):
    """A hanging cloth with vertical folds; `pinch(t)` maps height 0..1 to (left, right) x."""
    rows = 12
    verts, faces = [], []
    for side in (0, thick):
        for j in range(rows + 1):
            t = j / rows
            a, b = pinch(t) if pinch else (x0, x1)
            for i in range(n + 1):
                u = i / n
                verts.append((a + (b - a) * u, y + side + amp * math.sin(u * waves * 2 * math.pi), z0 + (z1 - z0) * t))
    w = n + 1
    half = w * (rows + 1)
    for j in range(rows):
        for i in range(n):
            k = j * w + i
            faces.append((k, k + 1, k + w + 1, k + w))
            faces.append((half + k, half + k + w, half + k + w + 1, half + k + 1))
    edge = list(range(w)) + [j * w + n for j in range(1, rows + 1)]
    edge += [rows * w + i for i in range(n - 1, -1, -1)] + [j * w for j in range(rows - 1, 0, -1)]
    for a, b in zip(edge, edge[1:] + edge[:1], strict=False):
        faces.append((a, b, b + half, a + half))
    mesh(verts, faces, colour)


def lump(r, at, colour, seed, scale=(1, 1, 1), jitter=0.3):
    """A faceted irregular stone."""
    rnd = random.Random(seed)
    t = (1 + 5**0.5) / 2
    base = [
        (-1, t, 0),
        (1, t, 0),
        (-1, -t, 0),
        (1, -t, 0),
        (0, -1, t),
        (0, 1, t),
        (0, -1, -t),
        (0, 1, -t),
        (t, 0, -1),
        (t, 0, 1),
        (-t, 0, -1),
        (-t, 0, 1),
    ]
    faces = [
        (0, 11, 5),
        (0, 5, 1),
        (0, 1, 7),
        (0, 7, 10),
        (0, 10, 11),
        (1, 5, 9),
        (5, 11, 4),
        (11, 10, 2),
        (10, 7, 6),
        (7, 1, 8),
        (3, 9, 4),
        (3, 4, 2),
        (3, 2, 6),
        (3, 6, 8),
        (3, 8, 9),
        (4, 9, 5),
        (2, 4, 11),
        (6, 2, 10),
        (8, 6, 7),
        (9, 8, 1),
    ]
    verts = []
    for v in base:
        k = r / math.hypot(*v) * (1 + rnd.uniform(-jitter, jitter))
        verts.append(tuple(at[i] + v[i] * k * scale[i] for i in range(3)))
    mesh(verts, faces, colour)


# food


@model("jam")
def jam():
    lathe([(0, 0), (0.038, 0), (0.042, 0.008), (0.042, 0.072), (0.033, 0.084), (0.033, 0.092), (0, 0.092)], "#b01030")
    cyl(0.0428, 0.036, (0, 0, 0.042), "#f6ecd0", sides=24)
    text("JAM", 0.02, 0.002, (0, -0.0435, 0.043), "#8c0c24")
    lathe([(0.03, 0.082), (0.046, 0.082), (0.038, 0.096), (0.036, 0.104), (0, 0.106)], "#d83a3a", sides=16)
    for i in range(-2, 3):
        box((0.005, 0.066 - abs(i) * 0.008, 0.001), (i * 0.012, 0, 0.1062), WHITE)
        box((0.066 - abs(i) * 0.008, 0.005, 0.001), (0, i * 0.012, 0.1064), WHITE)
    torus(0.0385, 0.0025, (0, 0, 0.092), "#e8c15a")


@model("crumb")
def crumb():
    lathe([(0, 0), (0.07, 0), (0.1, 0.012), (0.096, 0.015), (0.068, 0.006), (0, 0.006)], "#6f9fd0", sides=28)
    lump(0.022, (-0.022, 0.012, 0.022), "#d99a45", 3, (1.2, 1, 0.85), 0.25)
    rnd = random.Random(7)
    for i, (x, y) in enumerate(
        [
            (0.012, -0.012),
            (0.03, -0.032),
            (0.004, -0.04),
            (0.045, 0.004),
            (0.022, 0.022),
            (-0.03, -0.035),
            (0.05, -0.02),
            (-0.048, -0.018),
            (0.008, 0.045),
            (0.035, 0.04),
            (-0.012, -0.015),
        ]
    ):
        s = rnd.uniform(0.005, 0.009)
        lump(s, (x, y, 0.006 + s * 0.6), ["#d99a45", "#eec27a", "#b9762c"][i % 3], i + 20)


@model("crisp")
def crisp():
    def one(cx, cy, cz, turn, tx, ty, rx=0.032, ry=0.024):
        n, rings = 18, 3
        verts, faces = [], []
        for side in (0, 0.0022):
            verts.append((0, 0, side))
            for k in range(1, rings + 1):
                for i in range(n):
                    a = 2 * math.pi * i / n
                    x, y = rx * k / rings * math.cos(a), ry * k / rings * math.sin(a)
                    z = 9 * x * x - 7 * y * y + 0.0018 * math.sin(x * 330) * (k / rings) + side
                    verts.append((x, y, z))
        half = 1 + rings * n
        for i in range(n):
            j = (i + 1) % n
            faces += [(0, 1 + i, 1 + j), (half, half + 1 + j, half + 1 + i)]
            for k in range(rings - 1):
                a, b = 1 + k * n, 1 + (k + 1) * n
                faces += [(a + i, b + i, b + j, a + j), (half + a + i, half + a + j, half + b + j, half + b + i)]
            o = 1 + (rings - 1) * n
            faces.append((o + i, half + o + i, half + o + j, o + j))
        c, s = math.cos(turn), math.sin(turn)
        out = []
        for x, y, z in verts:
            x, y = x * c - y * s, x * s + y * c
            z += x * tx + y * ty
            out.append((x + cx, y + cy, z + cz))
        mesh(out, faces, "#f2bf3c")
        ring = [out[1 + (rings - 1) * n + i] for i in range(n)]
        tube(ring, 0.0016, "#b9741c", 5, closed=True)

    one(-0.028, -0.012, 0.008, 0.3, 0.1, 0.1)
    one(0.026, -0.018, 0.01, 2.0, -0.15, 0.1)
    one(0.012, 0.022, 0.009, 1.1, 0.1, -0.15)
    one(-0.022, 0.022, 0.012, 2.6, 0.2, -0.1)
    one(0.0, 0.0, 0.022, 0.8, -0.25, 0.15)
    one(0.004, 0.006, 0.036, 2.3, 0.45, 0.2)


@model("peel")
def peel():
    # a banana skin, splayed
    for _k, a in enumerate((-90, 25, 150, 215)):
        a = math.radians(a)
        c, s = math.cos(a), math.sin(a)
        path = [(0.004, 0.062), (0.025, 0.064), (0.045, 0.04), (0.066, 0.012), (0.095, 0.006), (0.125, 0.016)]
        widths = [0.011, 0.018, 0.022, 0.022, 0.015, 0.003]
        for off, colour, scale in ((0.0, "#f8d22a", 1.0), (-0.004, "#fff0b8", 0.8)):
            verts, faces = [], []
            for (r, z), w in zip(path, widths, strict=False):
                w *= scale
                for side, dz in ((-1, 0.005), (0, 0.0), (1, 0.005)):
                    verts.append((c * r - s * w * side, s * r + c * w * side, z + dz + off))
                for side, dz in ((-1, 0.002), (0, -0.0035), (1, 0.002)):
                    verts.append((c * r - s * w * side, s * r + c * w * side, z + dz + off))
            for i in range(len(path) - 1):
                p, q = i * 6, (i + 1) * 6
                for u, v in ((0, 1), (1, 2), (2, 5), (5, 4), (4, 3), (3, 0)):
                    faces.append((p + u, p + v, q + v, q + u))
            faces.append((0, 3, 4, 5, 2, 1))
            e = (len(path) - 1) * 6
            faces.append((e, e + 1, e + 2, e + 5, e + 4, e + 3))
            mesh(verts, faces, colour)
    ball(0.015, (0, 0, 0.062), "#eec21e", scale=(1, 1, 0.8), sides=10)
    tube([(0, 0, 0.066), (0.002, 0, 0.085), (0.008, 0, 0.096)], [0.009, 0.007, 0.006], "#d8b020")
    ball(0.007, (0.009, 0, 0.098), "#5a4318", sides=8)


@model("lemonade")
def lemonade():
    lathe([(0, 0), (0.052, 0), (0.06, 0.012), (0.062, 0.15), (0, 0.15)], "#f6e04a")
    lathe([(0.062, 0.148), (0.06, 0.185), (0.066, 0.2), (0.061, 0.2), (0.055, 0.185), (0.057, 0.15)], "#cfe8f2")
    tube([(0.05, 0, 0.18), (0.105, 0, 0.17), (0.11, 0, 0.09), (0.058, 0, 0.045)], 0.01, "#cfe8f2")
    mesh(
        [(-0.058, -0.018, 0.2), (-0.058, 0.018, 0.2), (-0.088, 0, 0.206), (-0.055, 0, 0.175)],
        [(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)],
        "#cfe8f2",
    )

    def slice_(x, y, z, r, axis="y"):
        cyl(r, 0.008, (x, y, z), "#f2c418", axis=axis, sides=20)
        cyl(r * 0.82, 0.01, (x, y, z), "#fff6b0", axis=axis, sides=20)
        for i in range(6):
            a = i * math.pi / 3
            rod(
                (x, y - 0.006, z),
                (x + r * 0.8 * math.cos(a), y - 0.006, z + r * 0.8 * math.sin(a)),
                0.0016,
                "#e8b80c",
                5,
            )

    slice_(0, -0.063, 0.085, 0.032)
    slice_(0.028, -0.045, 0.205, 0.028)
    rod((-0.01, 0.01, 0.14), (-0.035, 0.015, 0.255), 0.005, "#e0455a")
    ball(0.036, (0.095, -0.06, 0.028), "#f8d21c", scale=(1.3, 1, 0.82))
    ball(0.008, (0.14, -0.06, 0.028), "#e0b810", sides=8)
    ball(0.02, (0.05, -0.05, 0.015), "#6cab3c", scale=(1.2, 0.8, 0.3), sides=10)


@model("flour")
def flour():
    box((0.11, 0.07, 0.15), (0, 0, 0.075), "#e9dcc0", bevel=0.012)
    box((0.098, 0.058, 0.02), (0, 0, 0.158), "#d9c8a4", bevel=0.004)
    box((0.104, 0.03, 0.016), (0, 0, 0.172), "#e9dcc0", bevel=0.004)
    box((0.112, 0.072, 0.055), (0, 0, 0.075), "#2f64b0", bevel=0.004)
    text("FLOUR", 0.028, 0.002, (0, -0.0366, 0.075), WHITE)
    lathe([(0.075, 0), (0.05, 0.016), (0.025, 0.036), (0, 0.044)], "#fffdf6", at=(0.095, -0.04, 0))
    # wooden scoop
    lathe(
        [(0, 0), (0.022, 0), (0.028, 0.03), (0.024, 0.03), (0.019, 0.006), (0, 0.006)],
        "#b5793c",
        at=(0.085, -0.04, 0.042),
        rot=(0, 55, 0),
    )
    rod((0.085, -0.04, 0.046), (0.05, -0.052, 0.09), 0.007, "#b5793c")
    ball(0.02, (0.098, -0.04, 0.052), "#fffdf6", scale=(1, 1, 0.7), sides=10)


@model("fudge")
def fudge():
    def cube(x, y, z, turn):
        box((0.038, 0.038, 0.028), (x, y, z), "#a4622a", bevel=0.005, rot=(0, 0, turn))
        box((0.034, 0.034, 0.006), (x, y, z + 0.0135), "#c98a48", bevel=0.002, rot=(0, 0, turn))

    slab(-0.075, 0.075, -0.05, 0.05, 0, 0.004, "#eee6d2")
    cube(-0.042, -0.004, 0.018, 6)
    cube(0.001, 0.004, 0.018, -8)
    cube(0.044, -0.003, 0.018, 12)
    cube(-0.02, 0.002, 0.048, 18)
    cube(0.023, 0.0, 0.048, -5)
    cube(0.002, 0.0, 0.078, 30)


# home


@model("desk")
def desk():
    wood, light = "#8a5a32", "#b07a46"
    slab(-0.7, 0.7, -0.35, 0.35, 0.72, 0.76, light, 0.008)
    slab(0.25, 0.66, -0.31, 0.31, 0.05, 0.73, wood)
    for x in (0.28, 0.63):
        for y in (-0.28, 0.28):
            slab(x - 0.025, x + 0.025, y - 0.025, y + 0.025, 0, 0.06, wood)
    for z in (0.17, 0.39, 0.61):
        slab(0.28, 0.63, -0.325, -0.3, z - 0.095, z + 0.095, light, 0.005)
        ball(0.022, (0.455, -0.34, z), "#e8c15a", sides=10, metal=0.6)
    for y in (-0.3, 0.3):
        slab(-0.66, -0.6, y - 0.03, y + 0.03, 0, 0.73, wood)
    slab(-0.63, 0.3, 0.27, 0.3, 0.45, 0.73, wood)
    # things on top
    slab(-0.3, -0.02, -0.25, -0.04, 0.759, 0.766, WHITE)
    rod((0.03, -0.24, 0.768), (0.09, -0.06, 0.768), 0.01, "#f2b820")
    cyl(0.09, 0.02, (-0.52, 0.16, 0.77), "#2e7d6b")
    tube([(-0.52, 0.16, 0.77), (-0.55, 0.16, 1.0), (-0.42, 0.1, 1.1)], 0.014, "#2e7d6b")
    cyl(0.1, 0.12, (-0.39, 0.08, 1.07), "#2e7d6b", r2=0.045, rot=(20, -30, 0))
    for i, c in enumerate(["#c0392b", "#2f64b0", "#4c9a44"]):
        slab(0.28 + i * 0.075, 0.34 + i * 0.075, 0.08, 0.26, 0.759, 0.93 - i * 0.015, c)


@model("button")
def button():
    # a sewing button, stood on edge and leaning back a little
    blue = "#d8403c"
    cyl(0.015, 0.004, (0, 0, 0.0165), blue, axis="y", sides=32, bevel=0.0012)
    torus(0.0135, 0.002, (0, -0.002, 0.0165), "#ef6a60", axis="y", sides=32)
    for x in (-0.0042, 0.0042):
        for z in (-0.0042, 0.0042):
            cyl(0.0024, 0.001, (x, -0.0024, 0.0165 + z), "#3a0d0c", axis="y", sides=12)
    for s in (1, -1):
        tube(
            [(-0.0042, -0.0024, 0.0165 - 0.0042 * s), (0, -0.0045, 0.0165), (0.0042, -0.0024, 0.0165 + 0.0042 * s)],
            0.0009,
            "#fff4d8",
            6,
        )


@model("tap")
def tap():
    chrome = "#aebbc6"
    cyl(0.04, 0.016, (0, 0.05, 0.008), chrome, metal=0.8)
    cyl(0.022, 0.11, (0, 0.05, 0.07), chrome, metal=0.8)
    tube(
        [
            (0, 0.05, 0.11),
            (0, 0.045, 0.165),
            (0, 0.015, 0.195),
            (0, -0.04, 0.195),
            (0, -0.07, 0.17),
            (0, -0.075, 0.135),
        ],
        0.017,
        chrome,
        12,
        metal=0.8,
    )
    cyl(0.021, 0.02, (0, -0.075, 0.133), chrome, metal=0.8)
    # cross handle on the side
    rod((0, 0.05, 0.09), (0.055, 0.05, 0.09), 0.012, chrome, metal=0.8)
    for a in ((0, 0.036), (0.036, 0)):
        rod((0.058, 0.05 - a[0], 0.09 - a[1]), (0.058, 0.05 + a[0], 0.09 + a[1]), 0.007, chrome, metal=0.8)
    for y, z in ((0.036, 0), (-0.036, 0), (0, 0.036), (0, -0.036)):
        ball(0.011, (0.058, 0.05 + y, 0.09 + z), "#2a78d8", sides=10)
    lathe(
        [(0, 0.058), (0.012, 0.064), (0.013, 0.074), (0.008, 0.086), (0, 0.108)], "#3ea6f0", at=(0, -0.075, 0), sides=12
    )
    # running water joining drop and spout
    rod((0, -0.075, 0.104), (0, -0.075, 0.128), 0.0035, "#3ea6f0")


@model("blanket")
def blanket():
    red, cream, green = "#b8342c", "#f0e2c0", "#2f6b4a"

    def fold(z, w, d):
        box((w, d, 0.06), (0, 0, z), red, bevel=0.028)
        for x in (-0.16, 0.1):
            box((0.05, d + 0.004, 0.064), (x, 0, z), cream, bevel=0.028)
            box((0.012, d + 0.008, 0.068), (x + 0.05, 0, z), green, bevel=0.028)
        box((w + 0.004, 0.014, 0.064), (0, 0.03, z), green, bevel=0.006)

    fold(0.032, 0.52, 0.36)
    fold(0.088, 0.51, 0.35)
    fold(0.144, 0.5, 0.34)
    for i in range(22):
        x = -0.24 + i * 0.48 / 21
        for _z in (0.03, 0.142):
            pass
        tube([(x, -0.155, 0.158), (x, -0.182, 0.14), (x, -0.19, 0.095 + (i % 2) * 0.008)], 0.005, cream, 5)


@model("lid")
def lid():
    lathe(
        [
            (0, 0.012),
            (0.13, 0.004),
            (0.14, 0),
            (0.142, 0.014),
            (0.128, 0.022),
            (0.1, 0.045),
            (0.055, 0.062),
            (0, 0.068),
        ],
        "#c3ccd4",
        sides=32,
        metal=0.7,
    )
    torus(0.138, 0.006, (0, 0, 0.014), "#8d979f", sides=32, metal=0.7)
    cyl(0.014, 0.03, (0, 0, 0.078), "#8d979f", metal=0.7)
    lathe([(0, 0.088), (0.022, 0.09), (0.038, 0.102), (0.035, 0.115), (0, 0.12)], DARK)


@model("sheet")
def sheet():
    # a bed sheet pegged out on a line
    for x in (-0.95, 0.95):
        cyl(0.03, 1.55, (x, 0, 0.775), "#8a5a32")
        box((0.2, 0.34, 0.05), (x, 0, 0.025), "#8a5a32", bevel=0.01)
    rod((-0.95, 0, 1.5), (0.95, 0, 1.5), 0.012, "#c9a86a")
    wavy(-0.75, 0.75, 0.45, 1.5, "#dcecf8", 0.05, 4, y=-0.004, thick=0.012)
    wavy(-0.752, 0.752, 0.45, 0.53, "#6c9fd8", 0.05, 4, y=-0.008, thick=0.02)
    for x in (-0.68, 0, 0.68):
        box((0.04, 0.06, 0.13), (x, 0, 1.52), "#e2803a", bevel=0.008)


@model("tin")
def tin():
    silver = "#c5ccd2"
    lathe([(0, 0), (0.042, 0), (0.042, 0.112), (0.038, 0.112), (0.038, 0.104), (0, 0.104)], silver, sides=32, metal=0.6)
    for z in (0.003, 0.012, 0.102, 0.111):
        torus(0.0422, 0.0022, (0, 0, z), silver, sides=32, metal=0.6)
    cyl(0.0432, 0.072, (0, 0, 0.056), "#2f8f4e", sides=32)
    cyl(0.0437, 0.012, (0, 0, 0.082), "#f4d03f", sides=32)
    cyl(0.038, 0.004, (0, 0.047, 0.137), silver, sides=32, rot=(55, 0, 0), metal=0.6)
    torus(0.011, 0.0025, (0, 0.028, 0.116), "#8d979f", rot=(10, 0, 0), metal=0.6)
    box((0.016, 0.012, 0.006), (0, 0.04, 0.113), "#8d979f")
    for i in range(7):
        a = i * 2 * math.pi / 7
        ball(0.009, (0.022 * math.cos(a), 0.022 * math.sin(a), 0.105), "#5fae3a", sides=8)


@model("curtain")
def curtain():
    rod((-0.82, 0, 1.75), (0.82, 0, 1.75), 0.022, "#c99a3c")
    for x in (-0.84, 0.84):
        ball(0.05, (x, 0, 1.75), "#c99a3c")
    for s in (-1, 1):

        def pinch(t, s=s):
            tie = 0.36
            d = (t - tie) / (1 - tie) if t > tie else (tie - t) / tie
            inner = 0.5 - (0.47 if t > tie else 0.27) * d**0.7
            a, b = s * inner, s * 0.74
            return min(a, b), max(a, b)

        wavy(0, 0, 0.02, 1.73, "#b3263a", 0.04, 4, thick=0.012, pinch=pinch)
        box((0.29, 0.13, 0.07), (s * 0.62, 0, 0.635), "#e8b83c", bevel=0.02)
        for i in range(6):
            torus(0.035, 0.008, (s * (0.08 + i * 0.125), 0, 1.745), "#c99a3c", axis="x", sides=12)
    box((1.6, 0.11, 0.14), (0, 0, 1.69), "#8e1c2e", bevel=0.02)


@model("drawer")
def drawer():
    wood, front, inside = "#8a5a32", "#c08a50", "#e0bc88"
    # cabinet shell with an empty slot
    slab(-0.3, 0.3, -0.2, 0.2, 0.0, 0.05, wood)
    slab(-0.3, 0.3, -0.2, 0.2, 0.27, 0.31, wood)
    slab(-0.3, -0.26, -0.2, 0.2, 0.0, 0.31, wood)
    slab(0.26, 0.3, -0.2, 0.2, 0.0, 0.31, wood)
    slab(-0.3, 0.3, 0.17, 0.2, 0.0, 0.31, wood)
    # the drawer, pulled well out
    slab(-0.25, 0.25, -0.52, 0.1, 0.048, 0.085, inside)
    slab(-0.25, -0.22, -0.52, 0.1, 0.07, 0.22, inside)
    slab(0.22, 0.25, -0.52, 0.1, 0.07, 0.22, inside)
    slab(-0.25, 0.25, 0.07, 0.1, 0.07, 0.22, inside)
    slab(-0.27, 0.27, -0.56, -0.515, 0.045, 0.265, front, 0.008)
    for x in (-0.1, 0.1):
        ball(0.028, (x, -0.58, 0.16), "#e8c15a", metal=0.6, sides=10)
    for i, c in enumerate(["#d0453c", "#3a78c8", "#4c9a44"]):
        box((0.11, 0.3, 0.06), (-0.13 + i * 0.13, -0.27, 0.11), c, bevel=0.025)
        box((0.114, 0.06, 0.064), (-0.13 + i * 0.13, -0.3, 0.11), WHITE, bevel=0.025)


@model("bin")
def bin_():
    body, rim = "#5f7d8c", "#47606e"
    lathe([(0, 0), (0.19, 0), (0.23, 0.5), (0, 0.5)], body, sides=28)
    for i in range(18):
        a = i * 2 * math.pi / 18
        rod(
            (0.193 * math.cos(a), 0.193 * math.sin(a), 0.03),
            (0.227 * math.cos(a), 0.227 * math.sin(a), 0.47),
            0.009,
            rim,
            6,
        )
    torus(0.19, 0.012, (0, 0, 0.015), rim)
    lathe([(0.2, 0.49), (0.245, 0.49), (0.25, 0.53), (0.19, 0.565), (0.08, 0.59), (0, 0.595)], rim, sides=28)
    tube([(-0.07, 0, 0.58), (-0.06, 0, 0.64), (0.06, 0, 0.64), (0.07, 0, 0.58)], 0.016, DARK)
    for x in (-0.23, 0.23):
        tube(
            [(x * 0.95, -0.05, 0.43), (x * 1.17, -0.04, 0.43), (x * 1.17, 0.04, 0.43), (x * 0.95, 0.05, 0.43)],
            0.012,
            DARK,
        )


@model("cage")
def cage():
    gold = "#d4a83a"
    cyl(0.17, 0.04, (0, 0, 0.02), "#a67c24", sides=28, bevel=0.008)
    for i in range(18):
        a = i * 2 * math.pi / 18
        c, s = math.cos(a), math.sin(a)
        pts = [(0.155 * c, 0.155 * s, 0.03)]
        pts += [
            (0.155 * math.cos(t) * c, 0.155 * math.cos(t) * s, 0.24 + 0.15 * math.sin(t))
            for t in (j * math.pi / 2 / 6 for j in range(7))
        ]
        tube(pts, 0.0045, gold, 5, metal=0.5)
    for z in (0.09, 0.24):
        torus(0.155, 0.007, (0, 0, z), gold, metal=0.5)
    ball(0.022, (0, 0, 0.392), gold, sides=10, metal=0.5)
    torus(0.028, 0.006, (0, 0, 0.438), gold, axis="y", metal=0.5)
    # perch
    rod((-0.155, 0, 0.14), (0.155, 0, 0.14), 0.008, "#8a5a32")


@model("towel")
def towel():
    teal, stripe = "#2fa6a0", "#f4f2ec"
    for x in (-0.3, 0.3):
        cyl(0.045, 0.02, (x, 0.07, 0.9), STEEL, axis="y", metal=0.7)
        rod((x, 0.07, 0.9), (x, -0.02, 0.9), 0.013, STEEL, metal=0.7)
    rod((-0.33, -0.02, 0.9), (0.33, -0.02, 0.9), 0.016, STEEL, metal=0.7)
    wavy(-0.22, 0.22, 0.3, 0.9, teal, 0.012, 2, y=-0.052, thick=0.016)
    wavy(-0.22, 0.22, 0.55, 0.9, teal, 0.008, 2, y=0.0, thick=0.016)
    box((0.44, 0.075, 0.03), (0, -0.02, 0.912), teal, bevel=0.013)
    for z, h in ((0.38, 0.05), (0.46, 0.02)):
        wavy(-0.221, 0.221, z, z + h, stripe, 0.012, 2, y=-0.054, thick=0.02)
    for i in range(17):
        x = -0.21 + i * 0.42 / 16
        y = -0.044 + 0.012 * math.sin(i / 16 * 4 * math.pi)
        rod((x, y, 0.305), (x, y, 0.262), 0.005, stripe, 5)


@model("sack")
def sack():
    cloth, dark = "#b8915a", "#96713f"
    lathe(
        [
            (0, 0),
            (0.17, 0),
            (0.215, 0.07),
            (0.22, 0.18),
            (0.18, 0.31),
            (0.09, 0.39),
            (0.05, 0.43),
            (0.062, 0.46),
            (0.1, 0.52),
            (0.075, 0.515),
            (0, 0.47),
        ],
        cloth,
        sides=14,
    )
    torus(0.058, 0.014, (0, 0, 0.43), "#6e4422")
    tube([(0.02, -0.066, 0.43), (0.07, -0.1, 0.39), (0.075, -0.14, 0.33)], 0.008, "#6e4422")
    tube([(0.0, -0.068, 0.43), (-0.02, -0.11, 0.37), (-0.04, -0.14, 0.33)], 0.008, "#6e4422")
    box((0.13, 0.015, 0.11), (0.0, -0.215, 0.17), dark, bevel=0.004, rot=(2, 0, 0))
    for x in (-0.05, -0.025, 0, 0.025, 0.05):
        for z in (0.12, 0.22):
            box((0.006, 0.006, 0.026), (x, -0.224, z), "#4f3418")


@model("stamp")
def stamp():
    w, h, r = 0.05, 0.062, 0.0032
    pts = []
    corners = [(-w / 2, 0), (w / 2, 0), (w / 2, h), (-w / 2, h)]
    for k in range(4):
        (ax, az), (bx, bz) = corners[k], corners[(k + 1) % 4]
        length = math.hypot(bx - ax, bz - az)
        dx, dz = (bx - ax) / length, (bz - az) / length
        n = round(length / 0.0085)
        step = length / n
        for i in range(n):
            s = (i + 0.5) * step
            pts.append((ax + dx * i * step, az + dz * i * step))
            for j in range(7):
                t = math.pi - j * math.pi / 6
                u, v = s + r * math.cos(t), r * math.sin(t)
                pts.append((ax + dx * u - dz * v, az + dz * u + dx * v))
    extrude(pts, 0.002, WHITE)
    box((0.038, 0.001, 0.05), (0, -0.0013, 0.031), "#3f8fd2")
    mesh(
        [
            (-0.019, -0.0022, 0.016),
            (-0.005, -0.0022, 0.036),
            (0.004, -0.0022, 0.025),
            (0.009, -0.0022, 0.031),
            (0.019, -0.0022, 0.016),
        ],
        [(0, 1, 2, 3, 4)],
        "#3c8a48",
    )
    box((0.038, 0.001, 0.01), (0, -0.0018, 0.011), "#b03a30")
    cyl(0.0055, 0.001, (0.008, -0.002, 0.044), "#f8c830", axis="y")
    text("POST", 0.008, 0.0006, (0, -0.0026, 0.0108), WHITE)


@model("glue")
def glue():
    box((0.07, 0.042, 0.11), (0, 0, 0.055), WHITE, bevel=0.018)
    cyl(0.02, 0.022, (0, 0, 0.117), WHITE)
    cyl(0.019, 0.024, (0, 0, 0.138), "#f07820")
    cyl(0.013, 0.038, (0, 0, 0.167), "#f07820", r2=0.003)
    box((0.072, 0.044, 0.056), (0, 0, 0.052), "#f07820", bevel=0.01)
    text("GLUE", 0.022, 0.002, (0, -0.0225, 0.052), WHITE)
    ball(0.006, (0, 0, 0.19), "#e8f4ff", scale=(1, 1, 1.4), sides=10)


@model("kettle")
def kettle():
    red = "#cc3030"
    lathe([(0, 0), (0.1, 0), (0.115, 0.02), (0.112, 0.08), (0.085, 0.135), (0.045, 0.158), (0, 0.162)], red, sides=28)
    torus(0.113, 0.006, (0, 0, 0.018), STEEL, metal=0.7)
    lathe([(0.05, 0.154), (0.048, 0.168), (0, 0.176)], STEEL, metal=0.7)
    ball(0.018, (0, 0, 0.187), DARK)
    tube(
        [(-0.095, 0, 0.055), (-0.14, 0, 0.09), (-0.165, 0, 0.14), (-0.19, 0, 0.16)],
        [0.03, 0.022, 0.016, 0.013],
        red,
        12,
    )
    cyl(0.017, 0.02, (-0.193, 0, 0.162), STEEL, axis="x", rot=(0, 35, 0), metal=0.7)
    for x in (-0.078, 0.078):
        rod((x, 0, 0.13), (x * 1.1, 0, 0.2), 0.008, STEEL, metal=0.7)
    tube([(-0.086, 0, 0.2), (-0.065, 0, 0.245), (0, 0, 0.262), (0.065, 0, 0.245), (0.086, 0, 0.2)], 0.012, DARK, 10)


@model("doorbell")
def doorbell():
    brass = "#d0a640"
    box((0.085, 0.022, 0.15), (0, 0, 0.075), "#8a5a32", bevel=0.008)
    box((0.066, 0.01, 0.128), (0, -0.013, 0.075), brass, bevel=0.004, metal=0.6)
    cyl(0.025, 0.014, (0, -0.022, 0.062), "#9a7622", axis="y", sides=24, bevel=0.003, metal=0.6)
    ball(0.017, (0, -0.029, 0.062), WHITE, scale=(1, 0.7, 1))
    # little bell above the button
    lathe([(0.019, 0), (0.015, 0.005), (0.011, 0.022), (0.006, 0.028), (0, 0.029)], DARK, at=(0, -0.022, 0.098))
    ball(0.005, (0, -0.022, 0.097), DARK, sides=8)
    ball(0.004, (0, -0.022, 0.129), DARK, sides=8)
    for z in (0.02, 0.135):
        cyl(0.004, 0.004, (0, -0.019, z), DARK, axis="y")


@model("wardrobe")
def wardrobe():
    wood, light = "#8a5a32", "#b47c46"
    slab(-0.5, 0.5, 0.24, 0.28, 0.08, 1.9, "#6b4426")
    for x in (-0.5, 0.46):
        slab(x, x + 0.04, -0.26, 0.28, 0.08, 1.9, wood)
    slab(-0.5, 0.5, -0.26, 0.28, 0.08, 0.34, wood)
    slab(-0.54, 0.54, -0.3, 0.3, 1.88, 1.96, light, 0.015)
    for x in (-0.46, 0.46):
        for y in (-0.22, 0.24):
            cyl(0.035, 0.1, (x, y, 0.05), wood, r2=0.045)
    slab(-0.4, 0.4, -0.275, -0.255, 0.12, 0.3, light, 0.006)
    ball(0.025, (0, -0.29, 0.21), "#e8c15a", metal=0.6)
    # one door shut, one swung open
    slab(0.0, 0.46, -0.28, -0.245, 0.36, 1.87, light, 0.006)
    slab(0.07, 0.39, -0.29, -0.275, 0.45, 1.78, wood, 0.006)
    ball(0.028, (0.05, -0.3, 1.1), "#e8c15a", metal=0.6)
    box((0.035, 0.46, 1.51), (-0.58, -0.46, 1.115), light, bevel=0.006, rot=(0, 0, -20))
    ball(0.028, (-0.62, -0.66, 1.1), "#e8c15a", metal=0.6)
    rod((-0.48, 0.02, 1.68), (0.02, 0.02, 1.68), 0.012, STEEL, metal=0.7)
    for i, (c, low) in enumerate([("#d0453c", 0.75), ("#3a78c8", 0.95), ("#e8b83c", 0.65)]):
        x = -0.38 + i * 0.14
        extrude([(-0.03, low), (0.03, low), (0.02, 1.52), (0.0, 1.6), (-0.02, 1.52)], 0.34, c, at=(x, 0, 0))
        tube([(x, 0.02, 1.57), (x, 0.02, 1.7)], 0.006, STEEL)


@model("magazine")
def magazine():
    w, h = 0.21, 0.28
    box((w, 0.012, h), (0, 0, h / 2), WHITE)
    box((w, 0.003, h), (0, -0.007, h / 2), "#e8456a")
    box((0.006, 0.018, h), (-w / 2, -0.001, h / 2), "#c02850")
    text("MAG", 0.072, 0.002, (0.002, -0.0095, 0.238), WHITE)
    box((0.13, 0.002, 0.15), (-0.02, -0.009, 0.108), "#7cc4ee")
    ball(0.032, (-0.02, -0.01, 0.125), "#f2c29a", scale=(1, 0.12, 1.1))
    ball(0.035, (-0.02, -0.0095, 0.145), "#6a3a1c", scale=(1.05, 0.1, 0.75))
    extrude(
        [(-0.07, 0.035), (0.03, 0.035), (0.015, 0.085), (-0.02, 0.095), (-0.055, 0.085)],
        0.002,
        "#3c8a48",
        at=(0, -0.012, 0),
    )
    for z, c in ((0.165, "#ffe04a"), (0.14, WHITE), (0.115, WHITE), (0.06, "#ffe04a")):
        box((0.045, 0.002, 0.012), (0.07, -0.009, z), c)
    box((0.04, 0.002, 0.025), (0.072, -0.009, 0.022), WHITE)


@model("penny")
def penny():
    copper, light = "#b8652f", "#e09258"
    r = 0.0102
    cyl(r, 0.0018, (0, 0, r), copper, axis="y", sides=40, metal=0.6)
    torus(r - 0.0006, 0.0006, (0, -0.001, r), light, axis="y", sides=40, metal=0.6)
    text("1", 0.0125, 0.0008, (0, -0.0012, r + 0.0012), "#ffd0a0")
    text("PENNY", 0.0032, 0.0006, (0, -0.0012, r - 0.0057), "#ffd0a0")


@model("mattress")
def mattress():
    box((0.92, 1.9, 0.22), (0, 0, 0.11), "#eef0f6", bevel=0.06)
    for i in range(9):
        x = -0.36 + i * 0.09
        box((0.025, 1.82, 0.223), (x, 0, 0.11), "#6c90cc", bevel=0.008)
    for z in (0.045, 0.175):
        for y in (-0.945, 0.945):
            tube([(-0.41, y, z), (0.41, y, z)], 0.012, "#35589a")
        for x in (-0.457, 0.457):
            tube([(x, -0.9, z), (x, 0.9, z)], 0.012, "#35589a")
    for x in (-0.225, 0.045, 0.315):
        for y in (-0.6, -0.2, 0.2, 0.6):
            ball(0.028, (x, y, 0.222), "#35589a", scale=(1, 1, 0.35), sides=10)


@model("badge")
def badge():
    r = 0.035
    cyl(r, 0.01, (0, 0, r), "#e8b830", axis="y", sides=32, bevel=0.003, metal=0.5)
    cyl(r * 0.82, 0.005, (0, -0.006, r), "#2660c0", axis="y", sides=32)
    extrude(star_outline(5, 0.023, 0.01), 0.004, "#ffe048", at=(0, -0.009, r))
    # ribbon tails mark it as a badge to wear
    for s in (-1, 1):
        extrude(
            [(s * 0.004, 0.02), (s * 0.026, 0.02), (s * 0.038, -0.033), (s * 0.027, -0.026), (s * 0.016, -0.036)],
            0.003,
            "#d0342c",
            at=(0, 0.004, 0),
        )


@model("mop")
def mop():
    rod((0, 0, 0.14), (0, 0, 1.35), 0.018, "#3a78c8")
    cyl(0.022, 0.09, (0, 0, 1.38), DARK, bevel=0.008)
    cyl(0.045, 0.07, (0, 0, 0.15), "#d0453c", bevel=0.01)
    rnd = random.Random(4)
    for ring, n, reach in ((0, 20, 0.2), (1, 14, 0.14), (2, 7, 0.07)):
        for i in range(n):
            a = 2 * math.pi * (i + ring * 0.4) / n
            d = reach * rnd.uniform(0.85, 1.12)
            c, s = math.cos(a), math.sin(a)
            tube(
                [
                    (0.025 * c, 0.025 * s, 0.135),
                    (d * 0.55 * c, d * 0.55 * s, 0.1 - ring * 0.01),
                    (d * 0.85 * c, d * 0.85 * s, 0.035),
                    (d * 1.15 * c, d * 1.15 * s, 0.013),
                ],
                0.013,
                "#e9e3d2" if i % 2 else "#d6cfbb",
                6,
            )


@model("vacuum")
def vacuum():
    red = "#d03a34"
    # canister with wheels, hose, wand and floor head
    ball(0.17, (0.14, 0.08, 0.2), red, scale=(1.35, 1, 0.9), sides=24)
    box((0.22, 0.2, 0.06), (0.16, 0.08, 0.35), DARK, bevel=0.025)
    for y in (-0.09, 0.25):
        cyl(0.11, 0.05, (0.24, y, 0.11), DARK, axis="y", sides=24, bevel=0.012)
        cyl(0.045, 0.056, (0.24, y, 0.11), STEEL, axis="y")
    cyl(0.03, 0.1, (0.0, 0.08, 0.08), DARK)
    tube(
        [
            (-0.05, 0.06, 0.24),
            (-0.16, 0.0, 0.36),
            (-0.2, -0.04, 0.55),
            (-0.3, -0.08, 0.7),
            (-0.39, -0.1, 0.68),
            (-0.42, -0.11, 0.6),
        ],
        0.03,
        "#55575f",
        10,
    )
    rod((-0.42, -0.11, 0.62), (-0.55, -0.14, 0.06), 0.022, STEEL, metal=0.7)
    tube([(-0.42, -0.11, 0.6), (-0.39, -0.1, 0.68), (-0.33, -0.09, 0.7)], 0.038, DARK, 10)
    box((0.13, 0.3, 0.06), (-0.56, -0.14, 0.035), red, bevel=0.022)
    box((0.14, 0.31, 0.018), (-0.56, -0.14, 0.012), DARK, bevel=0.005)


@model("menu")
def menu():
    cover = "#7a1f2b"
    for s in (-1, 1):
        box((0.17, 0.01, 0.27), (s * 0.082, 0.022, 0.135), cover, bevel=0.003, rot=(0, 0, s * 15))
    a = math.radians(15)

    def on(s, u, z, lift=0.0075):
        cx, cy = s * 0.082, 0.022
        d = s * a
        return (cx + u * math.cos(d) + lift * math.sin(d), cy + u * math.sin(d) - lift * math.cos(d), z)

    for s in (-1, 1):
        box((0.14, 0.004, 0.235), on(s, 0, 0.135, 0.006), "#f6eeda", rot=(0, 0, s * 15))
    text("MENU", 0.04, 0.002, on(-1, 0, 0.225, 0.009), cover, rot=(90, 0, -15))
    # a knife and fork on the left page
    rod(on(-1, -0.025, 0.05, 0.01), on(-1, -0.025, 0.14, 0.01), 0.004, DARK)
    box((0.026, 0.004, 0.012), on(-1, -0.025, 0.145, 0.01), DARK, rot=(0, 0, -15))
    for u in (-0.035, -0.025, -0.015):
        rod(on(-1, u, 0.145, 0.01), on(-1, u, 0.18, 0.01), 0.0028, DARK)
    rod(on(-1, 0.025, 0.05, 0.01), on(-1, 0.025, 0.12, 0.01), 0.004, DARK)
    box((0.016, 0.004, 0.07), on(-1, 0.022, 0.148, 0.01), DARK, rot=(0, 0, -15))
    for i in range(6):
        z = 0.215 - i * 0.033
        box((0.07, 0.002, 0.008), on(1, -0.014, z, 0.009), "#4a4038", rot=(0, 0, 15))
        box((0.018, 0.002, 0.008), on(1, 0.047, z, 0.009), cover, rot=(0, 0, 15))


@model("wallet")
def wallet():
    leather, dark = "#7a4a26", "#5c3418"
    # banknotes and cards standing out of an open-topped wallet
    for i, (c, x) in enumerate((("#7fb86a", -0.008), ("#9ccc7c", 0.01))):
        box((0.092, 0.0034, 0.096), (x, 0.0055 - i * 0.005, 0.055), c, rot=(0, -3 + i * 7, 0))
        cyl(0.011, 0.0042, (x + 0.01, 0.0055 - i * 0.005, 0.09), "#4f8a40", axis="y")
    box((0.052, 0.004, 0.07), (-0.022, -0.004, 0.059), "#e8b830", rot=(0, -6, 0))
    box((0.052, 0.002, 0.006), (-0.022, -0.0072, 0.083), DARK, rot=(0, -6, 0))
    box((0.115, 0.01, 0.075), (0, 0.012, 0.0375), dark, bevel=0.004)
    box((0.115, 0.012, 0.064), (0, -0.01, 0.032), leather, bevel=0.005)
    box((0.115, 0.02, 0.012), (0, 0.001, 0.006), dark, bevel=0.005)
    for z in (0.008, 0.056):
        for i in range(12):
            box((0.005, 0.001, 0.0013), (-0.05 + i * 0.0091, -0.0164, z), "#e8c890")
    box((0.028, 0.008, 0.024), (0.052, -0.016, 0.038), dark, bevel=0.003)
    ball(0.0055, (0.052, -0.021, 0.038), "#e8c15a", sides=10, metal=0.7)


# materials


@model("smoke")
def smoke():
    slab(-0.09, 0.09, -0.09, 0.09, 0, 0.17, "#a8483a")
    for z in (0.035, 0.08, 0.125):
        slab(-0.092, 0.092, -0.092, 0.092, z, z + 0.007, "#d8cbb8")
    slab(-0.11, 0.11, -0.11, 0.11, 0.17, 0.2, "#7a746c", 0.006)
    cyl(0.055, 0.07, (0, 0, 0.23), "#c4683c", r2=0.042)
    puffs = [
        (0, 0, 0.29, 0.038),
        (0.015, 0, 0.34, 0.052),
        (0.055, 0.008, 0.4, 0.066),
        (0.04, -0.015, 0.48, 0.078),
        (-0.025, 0.01, 0.53, 0.07),
        (0.1, 0.0, 0.55, 0.085),
        (0.19, 0.01, 0.6, 0.075),
        (0.09, 0.02, 0.63, 0.072),
        (0.26, 0.0, 0.63, 0.052),
    ]
    for i, (x, y, z, r) in enumerate(puffs):
        ball(r, (x, y, z), "#8e949c" if i % 3 == 0 else "#aab0b8", sides=12)


@model("plastic")
def plastic():
    # a bottle, a tub and toy bricks: bright moulded plastic
    lathe(
        [(0, 0), (0.04, 0), (0.043, 0.012), (0.043, 0.13), (0.018, 0.17), (0.016, 0.19), (0, 0.19)],
        "#28b4e0",
        at=(-0.04, 0.012, 0),
    )
    cyl(0.019, 0.022, (-0.04, 0.012, 0.196), "#e83c50")
    lathe(
        [(0, 0), (0.042, 0), (0.055, 0.07), (0.049, 0.07), (0.038, 0.008), (0, 0.008)], "#f8c820", at=(0.05, 0.012, 0)
    )
    torus(0.053, 0.004, (0.05, 0.012, 0.07), "#f8c820")
    for x, y, c in ((-0.028, -0.043, "#e83c50"), (0.037, -0.043, "#48b048")):
        box((0.064, 0.032, 0.03), (x, y, 0.015), c, bevel=0.002)
        for i in (-0.016, 0.016):
            cyl(0.01, 0.01, (x + i, y, 0.034), c)


@model("leather")
def leather():
    # a tanned hide with stitching along one patch
    half = [
        (0.0, 0.3),
        (0.05, 0.27),
        (0.08, 0.2),
        (0.19, 0.25),
        (0.23, 0.2),
        (0.15, 0.12),
        (0.13, 0.0),
        (0.16, -0.11),
        (0.25, -0.19),
        (0.21, -0.25),
        (0.09, -0.2),
        (0.04, -0.25),
        (0.0, -0.27),
    ]
    outline = half + [(-x, y) for x, y in half[-2:0:-1]]
    extrude(outline, 0.014, "#8c4f24", plane="xy", bevel=0.004)
    extrude([(x * 0.86, y * 0.86) for x, y in outline], 0.004, "#a8652f", at=(0, 0, 0.008), plane="xy")
    inner = [(x * 0.77, y * 0.77, 0.0105) for x, y in outline]
    for a, b in zip(inner, inner[1:] + inner[:1], strict=False):
        n = max(1, int(math.dist(a, b) / 0.028))
        for i in range(n):
            p = [a[k] + (b[k] - a[k]) * (i + 0.15) / n for k in range(3)]
            q = [a[k] + (b[k] - a[k]) * (i + 0.7) / n for k in range(3)]
            rod(p, q, 0.0028, "#f0d8a8", 5)
    # a rolled-up length lying on it
    cyl(0.04, 0.26, (0.0, -0.035, 0.05), "#7a421c", axis="x", sides=20)
    for x in (-0.131, 0.131):
        torus(0.022, 0.006, (x, -0.035, 0.05), "#b8763c", axis="x")
        ball(0.008, (x, -0.035, 0.05), "#b8763c", sides=8)


@model("rubber")
def rubber():
    # a heap of rubber bands
    rnd = random.Random(11)
    colours = ["#d8483c", "#c89058", "#2f8f5a", "#3a70c8", "#e8b020"]
    for i in range(11):
        cx, cy = rnd.uniform(-0.018, 0.018), rnd.uniform(-0.018, 0.018)
        a, rx, ry = rnd.uniform(0, math.pi), rnd.uniform(0.038, 0.048), rnd.uniform(0.022, 0.034)
        pts = []
        for k in range(24):
            t = 2 * math.pi * k / 24
            u, v = rx * math.cos(t), ry * math.sin(t)
            pts.append(
                (
                    cx + u * math.cos(a) - v * math.sin(a),
                    cy + u * math.sin(a) + v * math.cos(a),
                    0.004 + i * 0.0024 + 0.003 * math.sin(2 * t + i),
                )
            )
        tube(pts, 0.0028, colours[i % 5], 6, closed=True)


@model("cardboard")
def cardboard():
    brown, inside, dark = "#c0915a", "#a87a48", "#8a6236"
    # open box
    slab(-0.2, 0.2, -0.15, 0.15, 0, 0.012, inside)
    for y in (-0.15, 0.138):
        slab(-0.2, 0.2, y, y + 0.012, 0, 0.22, brown)
    for x in (-0.2, 0.188):
        slab(x, x + 0.012, -0.15, 0.15, 0, 0.22, brown)
    for s in (-1, 1):
        box((0.4, 0.13, 0.01), (0, s * 0.195, 0.262), brown, rot=(s * 45, 0, 0))
        box((0.13, 0.29, 0.01), (s * 0.245, 0, 0.262), inside, rot=(0, -s * 45, 0))
    box((0.06, 0.004, 0.22), (0, -0.152, 0.11), "#d8b888")
    # up arrows printed on the front
    for x in (0.09, 0.14):
        extrude(
            [(-0.008, 0.05), (0.008, 0.05), (0.008, 0.1), (0.02, 0.1), (0, 0.135), (-0.02, 0.1), (-0.008, 0.1)],
            0.004,
            dark,
            at=(x, -0.152, 0),
        )


@model("cotton")
def cotton():
    brown = "#7a5230"
    tube([(0, 0, 0), (0.005, 0, 0.08), (-0.005, 0, 0.17), (0, 0, 0.23)], 0.007, brown)
    bolls = [(0.0, 0.0, 0.26), (-0.085, -0.01, 0.17), (0.085, 0.01, 0.13)]
    for _k, (x, y, z) in enumerate(bolls):
        if x:
            tube([(0, 0, z - 0.07), (x * 0.6, y, z - 0.045), (x, y, z - 0.02)], 0.005, brown)
        for dx, dy, dz in ((0.026, 0, 0), (-0.026, 0, 0), (0, -0.022, 0.004), (0, 0.022, 0), (0, 0, 0.026)):
            ball(0.031, (x + dx, y + dy, z + dz), "#fbfaf4", sides=12)
        for i in range(5):
            a = i * 2 * math.pi / 5 + 0.3
            c, s = math.cos(a), math.sin(a)
            tube(
                [
                    (x, y, z - 0.032),
                    (x + c * 0.038, y + s * 0.038, z - 0.022),
                    (x + c * 0.064, y + s * 0.064, z + 0.01),
                ],
                [0.012, 0.01, 0.001],
                "#8a5c30",
                5,
            )


@model("coal")
def coal():
    spots = [
        (-0.075, -0.025, 0.04, 0.055),
        (0.02, -0.05, 0.038, 0.052),
        (0.085, 0.01, 0.042, 0.058),
        (-0.02, 0.045, 0.045, 0.062),
        (-0.025, -0.002, 0.095, 0.052),
        (0.045, 0.012, 0.09, 0.047),
        (0.005, 0.01, 0.135, 0.04),
        (0.105, -0.075, 0.018, 0.024),
        (-0.115, 0.04, 0.02, 0.028),
    ]
    for i, (x, y, z, r) in enumerate(spots):
        if i == 7:
            x, y = 0.07, -0.062
        if i == 8:
            x = -0.1
        lump(r, (x, y, z), ["#1c1c22", "#2a2a32", "#141418"][i % 3], i + 40, (1.1, 1, 0.85), 0.32)


# tools


@model("nail")
def nail():
    steel = "#9aa4ae"
    cyl(0.0048, 0.074, (0, 0, 0.055), steel, sides=12, metal=0.8)
    cyl(0.0004, 0.018, (0, 0, 0.009), steel, r2=0.0048, sides=12, metal=0.8)
    cyl(0.013, 0.005, (0, 0, 0.0935), steel, sides=20, bevel=0.0012, metal=0.8)
    for z in (0.072, 0.077, 0.082):
        torus(0.0048, 0.0008, (0, 0, z), "#6a747e", sides=12, metal=0.8)


@model("lever")
def lever():
    # a long bar on a pivot, lifting a heavy block at one end
    extrude([(-0.14, 0), (0.06, 0), (-0.04, 0.19)], 0.18, "#e8a020")
    a = math.atan2(0.19, 0.62)
    box((0.96, 0.08, 0.035), (0.0, 0, 0.19), "#8c98a6", bevel=0.006, rot=(0, math.degrees(a), 0), metal=0.4)

    def on(x, lift):
        return (x * math.cos(a) + lift * math.sin(a), 0, 0.19 - x * math.sin(a) + lift * math.cos(a))

    box((0.17, 0.17, 0.17), on(-0.38, 0.1), "#6a6e78", bevel=0.015, rot=(0, math.degrees(a), 0))
    rod(on(0.37, 0), on(0.5, 0), 0.032, "#d03a34", 12)
    # arrow: push down here
    p = on(0.43, 0)
    extrude(
        [(-0.022, 0.2), (0.022, 0.2), (0.022, 0.11), (0.055, 0.11), (0, 0.025), (-0.055, 0.11), (-0.022, 0.11)],
        0.025,
        "#2a9a48",
        at=(p[0], 0, p[2] - 0.012),
    )


@model("hinge")
def hinge():
    brass, dark = "#c8a038", "#7a5c14"
    for s in (-1, 1):
        a = math.radians(18 * s)

        def on(u, z, f=0.0, s=s, a=a):
            return (s * u * math.cos(a) + f * math.sin(a), abs(u * math.sin(a)) - f * math.cos(a), z)

        box((0.038, 0.004, 0.09), on(0.024, 0.045), brass, bevel=0.0012, rot=(0, 0, math.degrees(a) * 1), metal=0.6)
        for z in (0.014, 0.045, 0.076):
            u = 0.031 if z == 0.045 else 0.023
            p, q = on(u, z, 0.0015), on(u, z, 0.0033)
            rod(p, q, 0.0058, dark, 14, metal=0.6)
            box((0.0085, 0.001, 0.0016), on(u, z, 0.0038), "#f0d880", rot=(0, 0, math.degrees(a)))
    for i in range(5):
        cyl(0.0068, 0.0172, (0, -0.001, 0.009 + i * 0.018), brass if i % 2 else "#e0bc50", bevel=0.001, metal=0.6)
    cyl(0.0035, 0.096, (0, -0.001, 0.046), dark, metal=0.6)
    ball(0.0052, (0, -0.001, 0.095), dark, sides=10)


@model("pedal")
def pedal():
    # a bicycle pedal on the end of its crank arm
    for y in (-0.038, 0.038):
        box((0.12, 0.014, 0.026), (0, y, 0.02), DARK, bevel=0.004)
        for x in (-0.042, -0.014, 0.014, 0.042):
            box((0.008, 0.018, 0.008), (x, y, 0.035), "#55575f")
        box((0.055, 0.004, 0.014), (0, y * 1.21, 0.02), "#f89018")
    for x in (-0.056, 0.056):
        box((0.012, 0.09, 0.022), (x, 0, 0.02), DARK, bevel=0.003)
    cyl(0.012, 0.085, (0, 0, 0.02), "#55575f", axis="y")
    rod((0, 0.03, 0.02), (0, 0.075, 0.02), 0.007, STEEL, metal=0.8)
    a, b = (0, 0.072, 0.02), (0.11, 0.072, 0.13)
    rod(a, b, 0.012, STEEL, 12, metal=0.8)
    cyl(0.018, 0.02, a, STEEL, axis="y", metal=0.8)
    cyl(0.048, 0.012, (0.11, 0.083, 0.13), STEEL, axis="y", sides=24, metal=0.8)
    for i in range(20):
        t = i * 2 * math.pi / 20
        box(
            (0.009, 0.008, 0.012),
            (0.11 + 0.051 * math.cos(t), 0.083, 0.13 + 0.051 * math.sin(t)),
            "#8d979f",
            rot=(0, -math.degrees(t) + 90, 0),
        )
    cyl(0.015, 0.03, (0.11, 0.075, 0.13), DARK, axis="y")
