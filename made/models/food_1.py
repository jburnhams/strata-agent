import math
import random

import bpy
from kit import ball, box, cyl, extrude, lathe, mesh, model, rod, torus, tube
from mathutils import Matrix, Vector

TAU = 2 * math.pi


def oval(rx, ry, n=24, cx=0.0, cy=0.0):
    return [(cx + rx * math.cos(TAU * i / n), cy + ry * math.sin(TAU * i / n)) for i in range(n)]


def turned(o, rot, at=(0, 0, 0)):
    """Rigidly turn a finished part about the origin, then shift it."""
    bpy.context.view_layer.update()
    m = Matrix.Translation(at)
    for a, ax in zip(rot, "XYZ", strict=False):
        m = Matrix.Translation(at) @ Matrix.Rotation(math.radians(a), 4, ax) @ Matrix.Translation(-Vector(at)) @ m
    o.data.transform(m @ o.matrix_world)
    o.matrix_world = Matrix()
    return o


def group(parts, m):
    bpy.context.view_layer.update()
    for o in parts:
        o.data.transform(m @ o.matrix_world)
        o.matrix_world = Matrix()


def made(fn):
    """Run fn and return the parts it added."""
    before = set(bpy.context.scene.collection.objects)
    fn()
    return [o for o in bpy.context.scene.collection.objects if o not in before]


def seg(a, b, r, colour, sides=8):
    return rod(a, b, r, colour, sides)


@model("avocado")
def avocado():
    def half(s):
        return [
            (x * s, z * s)
            for x, z in (
                (0, -0.06),
                (0.025, -0.055),
                (0.041, -0.038),
                (0.045, -0.015),
                (0.038, 0.008),
                (0.027, 0.03),
                (0.022, 0.048),
                (0.013, 0.06),
                (0, 0.064),
                (-0.013, 0.06),
                (-0.022, 0.048),
                (-0.027, 0.03),
                (-0.038, 0.008),
                (-0.045, -0.015),
                (-0.041, -0.038),
                (-0.025, -0.055),
            )
        ]

    extrude(half(1), 0.034, "#56682a", (0, 0.008, 0), bevel=0.012)
    extrude(half(0.93), 0.008, "#a8b52e", (0, -0.009, 0))
    extrude(half(0.8), 0.006, "#eef08c", (0, -0.0135, 0))
    ball(0.022, (0, -0.015, -0.018), "#7b4a36", scale=(1, 0.75, 1.08))
    ball(0.006, (-0.008, -0.031, -0.01), "#c4795c", scale=(1, 0.5, 1.3))


@model("baby bottle")
def baby_bottle():
    lathe(
        [
            (0, 0),
            (0.03, 0.002),
            (0.034, 0.012),
            (0.034, 0.045),
            (0.03, 0.06),
            (0.034, 0.075),
            (0.034, 0.105),
            (0.026, 0.118),
            (0, 0.118),
        ],
        "#eef0e6",
    )
    for z in (0.035, 0.055, 0.085):
        box((0.018, 0.004, 0.003), (0, -0.0335 if z != 0.055 else -0.03, z), "#6f9aa8")
    cyl(0.031, 0.026, (0, 0, 0.128), "#29a9e8", bevel=0.004)
    for i in range(14):
        a = TAU * i / 14
        box(
            (0.004, 0.004, 0.022),
            (0.031 * math.cos(a), 0.031 * math.sin(a), 0.128),
            "#1583c4",
            rot=(0, 0, math.degrees(a)),
        )
    lathe(
        [
            (0, 0.14),
            (0.022, 0.14),
            (0.02, 0.148),
            (0.01, 0.155),
            (0.008, 0.166),
            (0.012, 0.172),
            (0.009, 0.179),
            (0, 0.181),
        ],
        "#f5a623",
    )


@model("bacon")
def bacon():
    def strip(y0, phase, z):
        n = 24
        bands = [
            (-0.022, -0.014, "#a82a1c"),
            (-0.014, -0.006, "#f7d3bd"),
            (-0.006, 0.006, "#d8462a"),
            (0.006, 0.012, "#f7d3bd"),
            (0.012, 0.022, "#c23420"),
        ]
        for a, b, col in bands:
            verts, faces = [], []
            for i in range(n + 1):
                x = -0.11 + 0.22 * i / n
                h = z + 0.011 * math.sin(i / n * TAU * 2.5 + phase)
                w = y0 + 0.004 * math.sin(i / n * TAU * 1.5 + phase)
                verts += [(x, w + a, h), (x, w + b, h), (x, w + b, h + 0.006), (x, w + a, h + 0.006)]
            for i in range(n):
                k = i * 4
                for j in range(4):
                    faces.append((k + j, k + (j + 1) % 4, k + 4 + (j + 1) % 4, k + 4 + j))
            faces += [(0, 3, 2, 1), tuple(n * 4 + j for j in range(4))]
            mesh(verts, faces, col)

    strip(-0.021, 0.0, 0.012)
    strip(0.022, 0.0, 0.012)


@model("bagel")
def bagel():
    # leaning back so the hole faces the viewer
    def make():
        o = torus(0.043, 0.024, (0, 0, 0), "#d9891f", sides=36)
        o.data.transform(Matrix.Diagonal((1, 1, 0.85, 1)))
        rnd = random.Random(3)
        for i in range(56):
            a = TAU * i / 56 + rnd.uniform(-0.05, 0.05)
            t = math.radians(rnd.uniform(45, 135))
            r = 0.043 + 0.0238 * math.cos(t)
            z = 0.0206 * math.sin(t)
            ball(
                0.0032,
                (r * math.cos(a), r * math.sin(a), z),
                "#fff0c4",
                scale=(1.3, 0.8, 0.6),
                sides=6,
                rot=(0, 0, rnd.uniform(0, 180)),
            )

    group(made(make), Matrix.Rotation(math.radians(58), 4, "X"))


@model("banana")
def banana():
    # an upright, half-peeled banana
    tube([(0.012, 0, 0.0), (0.006, 0, 0.012)], 0.008, "#6d4c22")
    tube(
        [(0.006, 0, 0.01), (-0.008, 0, 0.035), (-0.012, 0, 0.065), (-0.008, 0, 0.09)],
        [0.012, 0.024, 0.026, 0.025],
        "#ffc21c",
        sides=10,
    )
    tube(
        [(-0.009, 0, 0.085), (-0.004, 0, 0.12), (0.006, 0, 0.15), (0.014, 0, 0.17), (0.018, 0, 0.178)],
        [0.021, 0.021, 0.019, 0.014, 0.004],
        "#ffefc0",
        sides=12,
    )
    for a in (200, 340, 90):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        path = [(0.022, 0.085), (0.038, 0.105), (0.055, 0.095), (0.064, 0.065), (0.066, 0.042)]
        widths = [0.018, 0.019, 0.016, 0.01, 0.002]
        verts, faces = [], []
        for (r, z), w in zip(path, widths, strict=False):
            for dr, t in ((0, -1), (0, 1), (0.005, 1), (0.005, -1)):
                verts.append((-0.01 + (r + dr) * c - t * w * s, (r + dr) * s + t * w * c, z + dr * 0.4))
        for i in range(len(path) - 1):
            k = i * 4
            for j in range(4):
                faces.append((k + j, k + (j + 1) % 4, k + 4 + (j + 1) % 4, k + 4 + j))
        faces += [(0, 3, 2, 1), tuple((len(path) - 1) * 4 + j for j in range(4))]
        mesh(verts, faces, "#ffcf2e")


@model("beans")
def beans():
    # a shallow dish heaped with glossy kidney beans, each with its curve and pale eye
    lathe([(0, 0), (0.05, 0), (0.085, 0.026), (0.079, 0.028), (0.048, 0.008), (0, 0.008)], "#e8d3b0", sides=36)

    def bean(x, y, z, turn, tilt, col):
        o = ball(0.015, (0, 0, 0), col, scale=(1.65, 1, 0.75), sides=18)
        for v in o.data.vertices:
            u = v.co.x / 0.025
            v.co.y += 0.011 * u * u - 0.004
        eye = tube(
            [(-0.009, -0.001, 0.0113), (0, -0.0035, 0.0118), (0.009, -0.001, 0.0113)],
            [0.0008, 0.0019, 0.0008],
            "#fbe3bd",
            6,
        )
        group(
            [o, eye],
            Matrix.Translation((x, y, z))
            @ Matrix.Rotation(math.radians(turn), 4, "Z")
            @ Matrix.Rotation(math.radians(tilt), 4, "Y"),
        )

    cols = ["#9c2a17", "#7d1f12", "#b4391f"]
    for i in range(10):
        a = TAU * i / 10
        bean(0.05 * math.cos(a), 0.05 * math.sin(a), 0.022, math.degrees(a) + 90, 8, cols[i % 3])
    for i in range(5):
        a = TAU * i / 5 + 0.3
        bean(0.024 * math.cos(a), 0.024 * math.sin(a), 0.032, math.degrees(a) + 65, -14, cols[(i + 1) % 3])
    bean(0.0, 0.0, 0.047, 20, 6, cols[2])


def mug(cx=0.0, handle=1):
    def make():
        lathe([(0, 0), (0.043, 0), (0.043, 0.012), (0.04, 0.014), (0, 0.014)], "#d5dcdc", sides=16)
        lathe([(0, 0.012), (0.039, 0.012), (0.039, 0.115), (0, 0.115)], "#f2a20c", sides=16)
        for i in range(8):
            a = TAU * (i + 0.5) / 8
            rod(
                (0.0385 * math.cos(a), 0.0385 * math.sin(a), 0.022),
                (0.0385 * math.cos(a), 0.0385 * math.sin(a), 0.095),
                0.004,
                "#ffc233",
            )
        lathe([(0.038, 0.11), (0.043, 0.112), (0.043, 0.122), (0.038, 0.124)], "#e4eaea", sides=16)
        lathe([(0, 0.113), (0.042, 0.113), (0.045, 0.128), (0.035, 0.142), (0, 0.146)], "#fff3d2", sides=16)
        for x, y, z, r in (
            (-0.022, -0.01, 0.138, 0.018),
            (0.012, 0.012, 0.142, 0.022),
            (0.025, -0.018, 0.133, 0.016),
            (-0.012, -0.036, 0.124, 0.011),
        ):
            ball(r, (x, y, z), "#fff3d2", sides=12)
        tube(
            [
                (handle * x, 0, z)
                for x, z in ((0.038, 0.1), (0.064, 0.096), (0.069, 0.065), (0.062, 0.038), (0.038, 0.03))
            ],
            0.007,
            "#d5dcdc",
        )

    parts = made(make)
    group(parts, Matrix.Translation((cx, 0, 0)))
    return parts


@model("beer mug")
def beer_mug():
    mug()


@model("bell pepper")
def bell_pepper():
    for i in range(4):
        a = TAU * i / 4 + TAU / 8
        x, y = 0.017 * math.cos(a), 0.017 * math.sin(a)
        lathe(
            [(0, 0.004), (0.015, 0), (0.028, 0.018), (0.03, 0.05), (0.032, 0.072), (0.022, 0.087), (0, 0.084)],
            "#6fae2f" if i % 2 else "#63a12a",
            at=(x, y, 0),
            sides=14,
        )
    tube([(0, 0, 0.075), (0, 0, 0.098), (0.006, 0, 0.11), (0.018, 0, 0.115)], [0.012, 0.007, 0.006, 0.006], "#c5cf5a")


@model("bento box")
def bento_box():
    dark = "#54585c"
    box((0.22, 0.16, 0.008), (0, 0, 0.004), dark)
    for y in (-0.077, 0.077):
        box((0.22, 0.008, 0.042), (0, y, 0.021), dark, bevel=0.002)
    for x in (-0.106, 0.106):
        box((0.008, 0.16, 0.042), (x, 0, 0.021), dark, bevel=0.002)
    box((0.005, 0.15, 0.04), (-0.022, 0, 0.02), dark)
    box((0.13, 0.005, 0.04), (0.042, 0, 0.02), dark)
    box((0.005, 0.078, 0.04), (0.045, 0.038, 0.02), dark)
    box((0.08, 0.146, 0.028), (-0.063, 0, 0.022), "#fdfaf0", bevel=0.008)
    ball(0.014, (-0.063, 0, 0.036), "#e53935", scale=(1, 1, 0.55))
    for i in range(4):  # salmon / sausages
        box((0.058, 0.013, 0.022), (0.011, 0.014 + i * 0.017, 0.018), "#c4432a" if i % 2 else "#e66a35", bevel=0.005)
    box((0.052, 0.068, 0.012), (0.076, 0.039, 0.014), "#f6e3c8")
    ball(0.018, (0.072, 0.048, 0.027), "#4a2a22", scale=(1, 1, 0.6))
    ball(0.016, (0.082, 0.026, 0.027), "#ee5a36", scale=(1.3, 0.8, 0.6))
    for x, y, c in (
        (-0.002, -0.022, "#e8912c"),
        (0.022, -0.028, "#7cb342"),
        (0.006, -0.052, "#d98a3a"),
        (0.027, -0.056, "#a8612c"),
        (0.026, -0.012, "#c4432a"),
    ):
        ball(0.014, (x, y, 0.018), c, sides=10)
    for y in (-0.024, -0.054):
        cyl(0.014, 0.05, (0.074, y, 0.022), "#fbc531", axis="x", sides=14)
        torus(0.007, 0.0018, (0.0995, y, 0.022), "#d98a10", axis="x", sides=12)
        box((0.048, 0.004, 0.003), (0.074, y, 0.0362), "#e59a1c")


@model("beverage box")
def beverage_box():
    box((0.064, 0.044, 0.105), (0, 0, 0.0525), "#63d27c", bevel=0.003)
    box((0.004, 0.0445, 0.1), (0.031, 0, 0.0525), "#0fa63c")
    mesh(
        [
            (-0.032, -0.022, 0.104),
            (0.032, -0.022, 0.104),
            (0.032, 0.022, 0.104),
            (-0.032, 0.022, 0.104),
            (-0.032, 0, 0.122),
            (0.032, 0, 0.122),
        ],
        [(0, 1, 5, 4), (2, 3, 4, 5), (1, 2, 5), (3, 0, 4)],
        "#c9f2d0",
    )
    box((0.064, 0.005, 0.009), (0, 0, 0.125), "#63d27c")
    cyl(0.022, 0.003, (-0.002, -0.0225, 0.055), "#ffffff", axis="y", sides=20)
    for x, z, r, c in (
        (-0.01, 0.058, 0.008, "#7e57c2"),
        (0.006, 0.062, 0.009, "#e53935"),
        (0.002, 0.048, 0.009, "#fb8c00"),
    ):
        ball(r, (x, -0.0235, z), c, scale=(1, 0.3, 1), sides=10)
    tube([(0.008, -0.008, 0.105), (0.008, -0.008, 0.15), (0.042, -0.008, 0.16)], 0.004, "#ffca1a")


@model("birthday cake")
def birthday_cake():
    cyl(0.105, 0.008, (0, 0, 0.004), "#e8e8ee", sides=28)
    cyl(0.09, 0.07, (0, 0, 0.042), "#f3b25e", sides=28, bevel=0.006)
    cyl(0.092, 0.008, (0, 0, 0.04), "#fff1d6", sides=28)
    cyl(0.093, 0.018, (0, 0, 0.074), "#fff6e2", sides=28, bevel=0.006)
    for i in range(14):
        a = TAU * i / 14
        rod(
            (0.09 * math.cos(a), 0.09 * math.sin(a), 0.078),
            (0.09 * math.cos(a), 0.09 * math.sin(a), 0.062 - 0.008 * (i % 3)),
            0.007,
            "#fff6e2",
        )
    for i in range(8):
        a = TAU * (i + 0.5) / 8
        cyl(0.012, 0.022, (0.067 * math.cos(a), 0.067 * math.sin(a), 0.092), "#f0442c", r2=0.002, sides=10)
    for x, y, c in (
        (-0.028, 0, "#4fa8e8"),
        (0.002, -0.015, "#f0609a"),
        (0.03, 0.006, "#f0609a"),
        (0, 0.028, "#4fa8e8"),
    ):
        cyl(0.0065, 0.058, (x, y, 0.11), c, sides=10)
        rod((x, y, 0.137), (x, y, 0.144), 0.0012, "#333333")
        lathe([(0, 0), (0.007, 0.006), (0.006, 0.012), (0, 0.024)], "#ffb300", at=(x, y, 0.142), sides=10)


@model("blueberries")
def blueberries():
    def berry(at, col, face):
        ball(0.009, at, col)
        d = Vector(face).normalized()
        c = Vector(at) + d * 0.0088
        u = d.orthogonal().normalized()
        v = d.cross(u)
        pts = [c + (u * math.cos(TAU * i / 6) + v * math.sin(TAU * i / 6)) * 0.0028 for i in range(6)]
        tube(pts, 0.0008, "#1e2460", sides=5, closed=True)
        ball(0.0016, tuple(c), "#1e2460", sides=8)

    berry((-0.0075, -0.002, 0.009), "#5566d0", (-0.3, -1, 0.3))
    berry((0.0095, 0.001, 0.009), "#4653bd", (0.5, -0.8, 0.6))
    berry((0.0005, 0.008, 0.021), "#333f9e", (0.1, -0.7, 0.8))


@model("bottle with popping cork")
def bottle_popping():
    def make():
        lathe(
            [
                (0, 0),
                (0.045, 0.004),
                (0.047, 0.015),
                (0.047, 0.17),
                (0.035, 0.2),
                (0.017, 0.23),
                (0.015, 0.29),
                (0, 0.29),
            ],
            "#2c7a35",
        )
        lathe([(0.048, 0.055), (0.048, 0.14)], "#f7ecc0")
        cyl(0.018, 0.003, (0, -0.048, 0.098), "#e8a020", axis="y")
        lathe([(0.018, 0.232), (0.0165, 0.285), (0.019, 0.287), (0.019, 0.295), (0, 0.296)], "#e9b53c")
        # foam spraying out of the neck to the cork
        for x, z, r in (
            (0, 0.303, 0.016),
            (-0.012, 0.318, 0.012),
            (0.01, 0.322, 0.014),
            (-0.002, 0.338, 0.012),
            (0.02, 0.336, 0.007),
            (-0.022, 0.332, 0.007),
            (0.004, 0.353, 0.009),
        ):
            ball(r, (x, 0, z), "#ffe566", sides=10)
        cyl(0.013, 0.028, (0.006, 0, 0.37), "#c8864a", rot=(0, 18, 0), bevel=0.003)
        ball(0.017, (0.01, 0, 0.385), "#c8864a", scale=(1, 1, 0.6), rot=(0, 18, 0))

    group(made(make), Matrix.Rotation(math.radians(-32), 4, "Y"))


@model("bowl with spoon")
def bowl_with_spoon():
    lathe(
        [
            (0, 0),
            (0.035, 0),
            (0.06, 0.018),
            (0.075, 0.055),
            (0.077, 0.064),
            (0.071, 0.064),
            (0.066, 0.045),
            (0.045, 0.018),
            (0, 0.012),
        ],
        "#5cb3ff",
        sides=28,
    )
    lathe([(0, 0.05), (0.068, 0.05)], "#1b7fe0", sides=28)
    ball(0.022, (0.012, 0, 0.052), "#aab2ba", scale=(1.25, 0.9, 0.3), rot=(0, -35, 0), metal=0.6)
    tube([(0.022, 0, 0.056), (0.06, 0, 0.078), (0.11, 0, 0.118)], [0.0045, 0.005, 0.008], "#b9c0c8", metal=0.6)


@model("bread")
def bread():
    def shape(s):
        right = [(0.052, 0.008), (0.054, 0.07), (0.068, 0.082), (0.068, 0.104), (0.05, 0.122), (0.02, 0.128)]
        pts = [(-0.046, 0.0), (0.046, 0.0)] + right + [(-x, z) for x, z in reversed(right)]
        return [(x * s, (z - 0.062) * s + 0.062) for x, z in pts]

    extrude(shape(1), 0.16, "#e08818", (0, 0.004, 0), bevel=0.006)
    extrude(shape(0.9), 0.006, "#ffedc4", (0, -0.0775, 0))
    box((0.09, 0.135, 0.008), (0, 0.006, 0.126), "#f2a72c", bevel=0.003)


@model("broccoli")
def broccoli():
    tube([(0, 0, 0), (0, 0, 0.045), (0, 0, 0.075)], [0.022, 0.019, 0.022], "#b5cf2e", sides=10)
    rnd = random.Random(5)
    heads = [(-0.05, 0, 0.09), (0.05, 0, 0.09), (0, -0.038, 0.098), (0, 0.042, 0.095), (0, 0, 0.125)]
    for i, (x, y, z) in enumerate(heads):
        tube([(0, 0, 0.042), (x * 0.75, y * 0.75, z - 0.012)], [0.014, 0.01], "#a5c226")
        col = "#4f8a22" if i % 2 else "#3d7a24"
        ball(0.025, (x, y, z), col, sides=10)
        for k in range(16):
            d = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-0.3, 1))).normalized()
            ball(0.012, tuple(Vector((x, y, z)) + d * 0.021), col if k % 3 else "#689f2a", sides=6)


@model("brown mushroom")
def brown_mushroom():
    lathe([(0, 0), (0.018, 0), (0.022, 0.01), (0.017, 0.04), (0.015, 0.058), (0, 0.058)], "#e8d4ac")
    lathe([(0, 0.052), (0.046, 0.05), (0.05, 0.058), (0.045, 0.076), (0.03, 0.092), (0, 0.099)], "#9c5a3c", sides=24)
    lathe([(0, 0.049), (0.043, 0.0505)], "#c4a678", sides=24)
    ball(0.009, (-0.022, -0.027, 0.084), "#c4805e", scale=(1.4, 0.7, 0.5), rot=(35, 0, -35))


@model("bubble tea")
def bubble_tea():
    # milk tea in an open-looking cup: pearls sit proud of the wall so they show
    lathe([(0, 0), (0.033, 0), (0.042, 0.1), (0, 0.1)], "#d8a878")
    lathe([(0.042, 0.1), (0.045, 0.132), (0, 0.132)], "#bfe6ee")
    cyl(0.048, 0.008, (0, 0, 0.135), "#35c48a", sides=24, bevel=0.002)
    lathe([(0, 0.138), (0.042, 0.138), (0.035, 0.15), (0, 0.154)], "#6fe0ae", sides=24)
    rnd = random.Random(2)
    for row, (z, n) in enumerate(((0.012, 12), (0.027, 11), (0.043, 7))):
        for i in range(n):
            a = TAU * (i + 0.5 * row) / n + rnd.uniform(-0.1, 0.1)
            zz = z + rnd.uniform(-0.003, 0.003)
            r = 0.033 + 0.09 * zz
            ball(0.0065, (r * math.cos(a), r * math.sin(a), zz), "#4a2c20", sides=8)
    tube([(-0.006, 0, 0.1), (0.022, 0, 0.21)], 0.008, "#9a72d0", sides=12)


@model("burrito")
def burrito():
    def make():
        lathe([(0, -0.09), (0.022, -0.086), (0.033, -0.065), (0.036, 0.075), (0, 0.075)], "#f0c078", sides=20)
        lathe([(0.0, -0.093), (0.024, -0.089), (0.035, -0.066), (0.038, 0.0), (0.0365, 0.005)], "#b9bfc4", sides=10)
        torus(0.033, 0.006, (0, 0, 0.075), "#f6cf8c")
        rnd = random.Random(8)
        cols = ["#7a3b1e", "#f5f0dc", "#6fae2f", "#e53935", "#ffc21c", "#5a2a18"]
        for i in range(30):
            a, r = rnd.uniform(0, TAU), 0.027 * math.sqrt(rnd.random())
            ball(0.0085, (r * math.cos(a), r * math.sin(a), 0.075 + rnd.uniform(0, 0.007)), cols[i % 6], sides=8)
        for x, y in ((-0.012, -0.022), (0.02, -0.01)):
            ball(0.008, (x, y, 0.082), "#6fae2f", sides=8)

    group(made(make), Matrix.Rotation(math.radians(42), 4, "Z") @ Matrix.Rotation(math.radians(-62), 4, "Y"))


@model("butter")
def butter():
    box((0.19, 0.1, 0.008), (0, 0, 0.004), "#7fb4c4", bevel=0.003)
    box((0.174, 0.086, 0.004), (0, 0, 0.009), "#d6eef2")
    box((0.1, 0.055, 0.042), (0.028, 0, 0.031), "#ffc61a", bevel=0.004)
    box((0.096, 0.051, 0.003), (0.028, 0, 0.0525), "#ffe06a")
    box((0.014, 0.055, 0.042), (-0.04, 0, 0.031), "#ffd84a", bevel=0.003)
    box((0.014, 0.055, 0.042), (-0.062, 0, 0.022), "#ffe47a", bevel=0.003, rot=(0, -28, 0))


@model("candy")
def candy():
    ball(0.02, (0, 0, 0.02), "#f4505c", sides=24)
    for tilt in (-55, 0, 55):
        o = torus(0.0196, 0.0016, (0, 0, 0), "#ffb3b8", axis="x", sides=24)
        o.data.transform(Matrix.Rotation(math.radians(30), 4, "Z"))
        x = tilt / 55 * 0.009
        o.data.transform(Matrix.Diagonal((1, math.sqrt(1 - (x / 0.0198) ** 2), math.sqrt(1 - (x / 0.0198) ** 2), 1)))
        o.location = (x, 0, 0.02)
    for s in (-1, 1):
        outline = [
            (s * x, z)
            for x, z in (
                (0.018, -0.003),
                (0.044, -0.02),
                (0.04, -0.008),
                (0.046, 0),
                (0.04, 0.008),
                (0.044, 0.02),
                (0.018, 0.003),
            )
        ]
        extrude(outline, 0.006, "#e4e6ea", (0, 0, 0.02))
        ball(0.005, (s * 0.021, 0, 0.02), "#cfd3d8", sides=10)


@model("canned food")
def canned_food():
    cyl(0.04, 0.108, (0, 0, 0.054), "#ffb300", sides=28)
    for z in (0.006, 0.104):
        cyl(0.042, 0.012, (0, 0, z), "#b7bcc0", sides=28, metal=0.5, bevel=0.002)
    lathe([(0, 0.1102), (0.032, 0.111), (0.035, 0.1135), (0.038, 0.111)], "#dfe2e4", sides=28)
    torus(0.008, 0.0018, (0, -0.012, 0.113), "#8d9399")

    # label panel wrapped on the front
    def panel(r, half, z0, z1, col):
        n = 10
        pts = [
            (r * math.sin(a), -r * math.cos(a)) for a in (math.radians(-half + 2 * half * i / n) for i in range(n + 1))
        ]
        pts += [(0.97 * x, 0.97 * y) for x, y in reversed(pts)]
        extrude(pts, z1 - z0, col, (0, 0, (z0 + z1) / 2), plane="xy")

    panel(0.0412, 48, 0.022, 0.09, "#6e9a2a")
    panel(0.042, 42, 0.027, 0.085, "#efe3a0")
    cyl(0.015, 0.004, (0, -0.0415, 0.05), "#ff5722", axis="y", sides=20)
    panel(0.043, 30, 0.071, 0.079, "#6e9a2a")


@model("cherry")
def cherry():
    ball(0.012, (0, 0, 0.012), "#e8404a", scale=(1, 1, 0.95), sides=20)
    tube([(0, 0, 0.0215), (0.0005, 0, 0.034), (0.003, 0, 0.046)], 0.0012, "#4e7a3a")
    ball(0.002, (0.003, 0, 0.046), "#3e5e2c", sides=8)


@model("chestnut")
def chestnut():
    prof = [
        (0, 0),
        (0.014, 0.0005),
        (0.022, 0.006),
        (0.024, 0.016),
        (0.021, 0.026),
        (0.013, 0.033),
        (0.005, 0.037),
        (0, 0.042),
    ]
    lathe(prof, "#8c220e", sides=24)
    lathe([(0, -0.0003), (0.0145, 0.0002), (0.0225, 0.0062), (0.0236, 0.01)], "#c67a2a", sides=24)
    for a in (-145, -115, -90, -65, -35, 35, 90, 145):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        tube([(r * c, r * s, z) for r, z in prof[3:7]], [0.0006, 0.0011, 0.0009, 0.0004], "#57241a", sides=5)
    cyl(0.0035, 0.008, (0, 0, 0.042), "#e0a040", r2=0.0005, sides=8)


@model("chopsticks")
def chopsticks():
    for s in (-1, 1):
        a = Vector((s * 0.0035, -0.115, 0.004))
        b = Vector((s * 0.022, 0.115, 0.004))
        m = a.lerp(b, 0.72)
        tube([a, m], [0.0022, 0.0038], "#d5142a", sides=8)
        tube([m, b], [0.0041, 0.0046], "#474d52", sides=8)
    box((0.045, 0.018, 0.008), (0, -0.085, -0.002), "#e9e4d8", bevel=0.003)


@model("clinking beer mugs")
def clinking_beer_mugs():
    for s in (-1, 1):
        parts = mug(0, handle=s)
        group(parts, Matrix.Translation((s * 0.062, s * 0.002, 0)) @ Matrix.Rotation(math.radians(-s * 13), 4, "Y"))
    for x, z, a in ((-0.028, 0.19, -35), (0, 0.2, 0), (0.028, 0.19, 35)):
        box((0.006, 0.006, 0.028), (x, 0, z), "#e53935", rot=(0, a, 0))
    for x in (-0.028, 0, 0.028):
        rod((0, 0, 0.14), (x, 0, 0.19 if x else 0.2), 0.0012, "#fff3d2")


@model("clinking glasses")
def clinking_glasses():
    for s in (-1, 1):

        def make():
            lathe([(0, 0), (0.033, 0), (0.032, 0.004), (0.006, 0.01), (0.004, 0.08), (0, 0.08)], "#cfd8dc")
            lathe([(0, 0.075), (0.01, 0.08), (0.024, 0.105), (0.028, 0.14), (0.027, 0.162), (0, 0.162)], "#ffd42a")
            lathe([(0.027, 0.162), (0.025, 0.195), (0.022, 0.195), (0.0235, 0.163)], "#e3f2f6")
            torus(0.0245, 0.0022, (0, 0, 0.195), "#b0c4cc")
            for x, z in ((-0.008, 0.12), (0.006, 0.135), (-0.002, 0.15)):
                ball(0.0035, (x, -0.027, z), "#fff6c0", sides=8)

        group(made(make), Matrix.Translation((s * 0.057, 0, 0)) @ Matrix.Rotation(math.radians(-s * 10), 4, "Y"))


@model("coconut")
def coconut():
    # a whole hairy coconut with its three eyes, and a cut half with thick white flesh in front of it
    R = 0.062
    shell, fibre = "#8a5130", "#5c2e18"
    rnd = random.Random(4)

    def hairs(count, lo, hi):
        for _ in range(count):
            a, d = rnd.uniform(0, TAU), math.radians(rnd.uniform(lo, hi))
            pts = [
                Vector((math.cos(d + e) * math.cos(a), math.cos(d + e) * math.sin(a), math.sin(d + e))) * R * 1.005
                for e in (-0.11, 0, 0.11)
            ]
            tube(pts, [0.0003, 0.0016, 0.0003], fibre if rnd.random() < 0.6 else "#b07c52", sides=5)

    def whole():
        ball(R, (0, 0, 0), shell, sides=32)
        hairs(150, -75, 75)
        for x, z in ((-0.014, 0.022), (0.014, 0.022), (0, 0.0)):
            ball(0.0075, (x, -math.sqrt(R * R - x * x - z * z), z), "#2e1408", scale=(1, 0.45, 1))

    def half():
        prof = [(0, -R)] + [
            (R * math.cos(a), R * math.sin(a)) for a in (math.radians(d) for d in (-72, -54, -36, -18, 0))
        ]
        lathe(prof, shell, sides=32)
        lathe([(R, 0), (0.056, 0.004)], "#4e2816", sides=32)
        lathe([(0.056, 0.004), (0.05, 0.008), (0.033, 0.006)], "#ffffff", sides=32)
        lathe([(0.033, 0.006), (0.024, -0.012), (0, -0.018)], "#e3e8ea", sides=32)
        hairs(90, -70, -10)

    group(made(whole), Matrix.Translation((-0.048, 0.055, 0.02)))
    group(made(half), Matrix.Translation((0.042, -0.02, 0)) @ Matrix.Rotation(math.radians(62), 4, "X"))


def rice_mound(cx, cy, z, rx, ry, h, seed):
    ball(1, (cx, cy, z), "#f4f2ec", scale=(rx, ry, h), sides=20)
    rnd = random.Random(seed)
    for i in range(70):
        a = rnd.uniform(0, TAU)
        e = math.asin(rnd.random())
        p = (cx + rx * math.cos(e) * math.cos(a), cy + ry * math.cos(e) * math.sin(a), z + h * math.sin(e))
        ball(
            0.0048, p, "#ffffff" if i % 4 else "#dddcd4", scale=(1.5, 1, 0.8), sides=6, rot=(0, 0, rnd.uniform(0, 180))
        )


@model("cooked rice")
def cooked_rice():
    lathe([(0, 0), (0.033, 0), (0.033, 0.014), (0, 0.014)], "#7aa4ae", sides=28)
    lathe(
        [(0, 0.012), (0.038, 0.012), (0.062, 0.032), (0.072, 0.065), (0.066, 0.065), (0.055, 0.04), (0, 0.04)],
        "#a8d0d8",
        sides=28,
    )
    torus(0.069, 0.004, (0, 0, 0.066), "#7aa4ae", sides=28)
    rice_mound(0, 0, 0.06, 0.063, 0.063, 0.045, 1)


@model("cookie")
def cookie():
    def make():
        lathe([(0, 0), (0.038, 0), (0.044, 0.005), (0.042, 0.011), (0.03, 0.015), (0, 0.016)], "#e8993f", sides=24)
        lathe([(0.0405, -0.0005), (0.0448, 0.005), (0.043, 0.008)], "#b86a1c", sides=24)
        for x, y in (
            (0.0, 0.026),
            (0.022, 0.012),
            (-0.016, 0.01),
            (-0.028, -0.01),
            (0.004, -0.006),
            (0.027, -0.014),
            (-0.006, -0.029),
            (0.016, 0.03),
        ):
            z = 0.0158 - 0.005 * ((x * x + y * y) / 0.0013)
            ball(0.0065, (x, y, z), "#5d3220", scale=(1.1, 0.95, 0.6), sides=8, rot=(0, 0, x * 4000))
        for x, y in ((-0.01, 0.028), (0.012, 0.01), (-0.018, -0.022), (0.016, -0.028)):
            ball(0.005, (x, y, 0.0135), "#ffc878", scale=(1.3, 1, 0.45), sides=8)

    group(made(make), Matrix.Rotation(math.radians(55), 4, "X"))


@model("cooking")
def cooking():
    # a frying pan with an egg in it, as the picture shows
    lathe([(0, 0), (0.1, 0), (0.122, 0.032), (0.113, 0.032), (0.097, 0.01), (0, 0.01)], "#4a4d50", sides=28)
    lathe([(0, 0.0108), (0.096, 0.0108)], "#66696d", sides=28)
    rnd = [1.0, 1.08, 1.12, 1.0, 0.92, 0.96, 1.1, 1.14, 1.02, 0.94, 0.98, 1.06]
    extrude(
        [(0.058 * r * math.cos(TAU * i / 12), 0.058 * r * math.sin(TAU * i / 12)) for i, r in enumerate(rnd)],
        0.006,
        "#ffffff",
        (0, 0, 0.014),
        plane="xy",
        bevel=0.002,
    )
    ball(0.027, (0.006, 0.004, 0.017), "#ff9800", scale=(1, 1, 0.6))
    ball(0.006, (-0.004, -0.006, 0.0325), "#ffd27a", scale=(1.3, 1, 0.4), sides=8)
    a = math.radians(-50)
    d = Vector((math.cos(a), math.sin(a), 0))
    z = Vector((0, 0, 0.027))
    tube([d * 0.112 + z, d * 0.155 + z], 0.009, "#2c2e30")
    tube([d * 0.15 + z, d * 0.245 + z], [0.013, 0.015], "#222426", sides=10)


@model("croissant")
def croissant():
    n = 7
    for i in range(n):
        k = i - 3
        a = math.radians(90 + k * 27)
        r = [0.033, 0.028, 0.02, 0.012][abs(k)]
        c = Vector((0.07 * math.cos(a), 0.07 * math.sin(a), 0))
        t = Vector((-math.sin(a), math.cos(a), 0))
        half = [0.02, 0.021, 0.021, 0.022][abs(k)]
        z = Vector((0, 0, r * 0.95))
        ends = [c - t * half * 1.15 + z, c - t * half * 0.6 + z, c + z, c + t * half * 0.6 + z, c + t * half * 1.15 + z]
        radii = [r * 0.55, r * 0.93, r, r * 0.93, r * 0.55]
        if abs(k) == 3:
            tip = c + t * (0.04 if k > 0 else -0.04) + Vector((0, 0, 0.006))
            if k > 0:
                ends[-2:] = [c + t * 0.022 + z * 0.8, tip]
                radii[-2:] = [r * 0.7, 0.003]
            else:
                ends[:2] = [tip, c - t * 0.022 + z * 0.8]
                radii[:2] = [0.003, r * 0.7]
        tube(ends, radii, "#f2a12c" if i % 2 else "#d97f14", sides=14)


@model("cucumber")
def cucumber():
    pts = [
        (-0.11, 0.028, 0.026),
        (-0.098, 0.031, 0.026),
        (-0.06, 0.038, 0.026),
        (0, 0.044, 0.026),
        (0.06, 0.038, 0.026),
        (0.098, 0.031, 0.026),
        (0.11, 0.028, 0.026),
    ]
    radii = [0.008, 0.019, 0.025, 0.026, 0.025, 0.019, 0.008]
    tube(pts, radii, "#3f8a24", sides=14)
    rnd = random.Random(6)
    for _i in range(40):
        x, a = rnd.uniform(-0.085, 0.085), rnd.uniform(-2.8, 0.2) + math.pi / 2 * 0.3
        y = 0.044 - 0.013 * (x / 0.09) ** 2
        ball(
            0.0028,
            (x, y + 0.0245 * math.cos(a + math.pi / 2), 0.026 + 0.0245 * math.sin(a + math.pi / 2)),
            "#8cc63f",
            sides=6,
        )

    def slice_(x, y, z, tilt):
        def make():
            cyl(0.027, 0.01, (0, 0, 0), "#2f7a1e", sides=22)
            cyl(0.0235, 0.011, (0, 0, 0), "#e6f4a8", sides=22)
            cyl(0.0125, 0.0115, (0, 0, 0), "#c8e070", sides=18)
            for k in range(6):
                a = TAU * k / 6
                ball(
                    0.0028,
                    (0.008 * math.cos(a), 0.008 * math.sin(a), 0.0057),
                    "#fbfbdc",
                    scale=(1.4, 1, 0.5),
                    sides=6,
                    rot=(0, 0, math.degrees(a)),
                )

        group(made(make), Matrix.Translation((x, y, z)) @ Matrix.Rotation(math.radians(tilt), 4, "X"))

    slice_(-0.048, 0.0, 0.006, 0)
    slice_(-0.012, -0.006, 0.012, 14)
    slice_(0.034, 0.008, 0.025, 72)


@model("cup with straw")
def cup_with_straw():
    # a takeaway soft-drink cup: red and white, domed lid, bent striped straw
    def r(z):
        return 0.031 + 0.013 * z / 0.12

    lathe([(0, 0), (r(0), 0), (r(0.035), 0.035)], "#e53935", sides=32)
    lathe([(r(0.035), 0.035), (r(0.08), 0.08)], "#ffffff", sides=32)
    lathe([(r(0.08), 0.08), (r(0.12), 0.12), (0, 0.12)], "#e53935", sides=32)
    lathe(
        [(0.043, 0.118), (0.047, 0.118), (0.047, 0.126), (0.04, 0.128), (0.03, 0.14), (0, 0.142)], "#eceff1", sides=32
    )
    pts = [Vector((0, 0, 0.13)), Vector((0.012, 0, 0.19)), Vector((0.052, 0, 0.206))]
    k = 0
    for a, b, n in ((pts[0], pts[1], 6), (pts[1], pts[2], 4)):
        for i in range(n):
            seg(a.lerp(b, i / n), a.lerp(b, (i + 1) / n), 0.0058, "#1e88e5" if k % 2 else "#ffffff", 10)
            k += 1
    ball(0.0058, pts[1], "#1e88e5", sides=10)


@model("cupcake")
def cupcake():
    lathe([(0, 0), (0.026, 0), (0.036, 0.04), (0, 0.04)], "#b8ecfa", sides=24)
    for i in range(16):
        a = TAU * i / 16
        rod(
            (0.0265 * math.cos(a), 0.0265 * math.sin(a), 0.002),
            (0.036 * math.cos(a), 0.036 * math.sin(a), 0.039),
            0.0025,
            "#3fb6ee",
            sides=6,
        )
    lathe([(0, 0.038), (0.04, 0.04), (0.042, 0.047), (0.033, 0.053), (0, 0.054)], "#f0a84a", sides=24)
    tiers = [(0.029, 0.057, 0.0105), (0.02, 0.069, 0.0095), (0.01, 0.079, 0.0085)]
    for R, z, r in tiers:
        torus(R, r, (0, 0, z), "#ffedc2", sides=22)
        cyl(R, r * 1.6, (0, 0, z), "#ffedc2")
    cyl(0.01, 0.018, (0, 0, 0.09), "#ffedc2", r2=0.001)
    cols = ["#f06292", "#4fc3f7", "#ffb300", "#8bc34a", "#ab47bc"]
    n = 0
    for R, z, r in tiers:
        count = int(R * 500)
        for i in range(count):
            a = TAU * (i + R * 30) / count
            p = R + r * 0.65
            ball(
                0.0028,
                (p * math.cos(a), p * math.sin(a), z + r * 0.78),
                cols[n % 5],
                scale=(1.6, 0.8, 0.8),
                sides=6,
                rot=(0, 0, n * 47),
            )
            n += 1
    ball(0.006, (0, 0, 0.101), "#e53950", sides=10)


def plate():
    lathe([(0, 0), (0.075, 0), (0.115, 0.014), (0.11, 0.018), (0.08, 0.009), (0, 0.009)], "#e4e6e8", sides=32)


@model("curry rice")
def curry_rice():
    plate()
    ball(1, (0.012, -0.012, 0.01), "#d9820f", scale=(0.085, 0.07, 0.015), sides=24)
    rice_mound(-0.026, 0.022, 0.015, 0.053, 0.043, 0.038, 9)
    for x, y, c, r in (
        (0.05, -0.02, "#f4511e", 0.014),
        (0.015, -0.055, "#ffca58", 0.015),
        (-0.03, -0.048, "#f4511e", 0.012),
        (0.065, 0.014, "#ffca58", 0.012),
        (0.038, -0.048, "#7b4a1e", 0.012),
        (-0.055, -0.028, "#ffca58", 0.011),
    ):
        box((r * 1.5, r * 1.4, r), (x, y, 0.024), c, bevel=r * 0.3, rot=(0, 0, x * 900))


@model("custard")
def custard():
    plate()
    lathe([(0, 0.008), (0.078, 0.009), (0, 0.0115)], "#e89a1c", sides=32)
    lathe([(0, 0.01), (0.063, 0.01), (0.047, 0.072), (0, 0.072)], "#ffd978", sides=28)
    lathe([(0.0485, 0.064), (0.047, 0.073), (0.042, 0.079), (0, 0.08)], "#c96a0c", sides=28)
    for i, a in enumerate((-160, -120, -75, -40, 10, 70, 130)):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        z = 0.052 - 0.007 * (i % 3)
        r = 0.063 - 0.016 * (z - 0.01) / 0.062
        tube([(0.048 * c, 0.048 * s, 0.069), (r * c, r * s, z)], [0.007, 0.005], "#c96a0c")


@model("doughnut")
def doughnut():
    def make():
        R, r = 0.033, 0.019
        torus(R, r, (0, 0, 0), "#f0a838", sides=32)
        n, m = 40, 9
        verts, faces = [], []
        for i in range(n):
            a = TAU * i / n
            wob = 12 * math.sin(a * 7)
            for j in range(m):
                t = math.radians(-8 - wob + (196 + 2 * wob) * j / (m - 1))
                rr = r + 0.0016
                verts.append(
                    ((R + rr * math.cos(t)) * math.cos(a), (R + rr * math.cos(t)) * math.sin(a), rr * math.sin(t))
                )
        for i in range(n):
            k = (i + 1) % n
            for j in range(m - 1):
                faces.append((i * m + j, k * m + j, k * m + j + 1, i * m + j + 1))
        mesh(verts, faces, "#855348")
        cols = ["#f8a0c0", "#4fc3f7", "#ffd54f", "#ff5a5a", "#ffffff"]
        rnd = random.Random(12)
        for i in range(34):
            a = TAU * i / 34 + rnd.uniform(-0.05, 0.05)
            t = math.radians([55, 100, 130][i % 3] + rnd.uniform(-12, 12))
            p = R + (r + 0.0028) * math.cos(t)
            c = Vector((p * math.cos(a), p * math.sin(a), (r + 0.0028) * math.sin(t)))
            d = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), 0)).normalized() * 0.0045
            tube([c - d, c + d], 0.0017, cols[i % 5], sides=6)

    group(made(make), Matrix.Rotation(math.radians(50), 4, "X"))
