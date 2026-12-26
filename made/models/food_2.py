"""Food and drink, batch food_2."""

import itertools
import math
import random

import bmesh
import kit
from kit import arc, ball, box, cyl, extrude, lathe, mesh, model, torus, tube
from kit import mat as kit_mat
from mathutils import Vector

# ---- local helpers ----


def loft(path, radii, colour, sides=14, squash=(1, 1)):
    """A smooth tapering body along a polyline with closed ends; `squash` flattens the section (side, other)."""
    pts = [Vector(p) for p in path]
    verts, faces = [], []
    side = None
    for i, p in enumerate(pts):
        along = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        if side is None:
            side = Vector((0, 1, 0)) if abs(along.y) < 0.9 else Vector((1, 0, 0))
        side = (side - along * side.dot(along)).normalized()
        other = along.cross(side)
        for k in range(sides):
            t = 2 * math.pi * k / sides
            verts.append(p + side * math.cos(t) * radii[i] * squash[0] + other * math.sin(t) * radii[i] * squash[1])
    for i in range(len(pts) - 1):
        for k in range(sides):
            a, b = i * sides + k, i * sides + (k + 1) % sides
            faces.append((a, b, b + sides, a + sides))
    faces.append(tuple(reversed(range(sides))))
    faces.append(tuple(range((len(pts) - 1) * sides, len(pts) * sides)))
    return mesh(verts, faces, colour)


def leaf(base, tip, width, colour, up=(0, 0, 1), bend=0.0, thick=0.002, n=8):
    """A pointed leaf blade with thickness from `base` to `tip`, broad across, bowed towards `up` by `bend`."""
    base, tip, up = Vector(base), Vector(tip), Vector(up).normalized()
    along = tip - base
    across = along.cross(up).normalized()
    normal = across.cross(along).normalized()
    path, radii = [], []
    for i in range(n + 1):
        t = i / n
        path.append(base + along * t + normal * bend * math.sin(math.pi * t))
        radii.append(max(width / 2 * math.sin(math.pi * (0.08 + 0.9 * t)), 0.0008))
    verts, faces = [], []
    for p, r in zip(path, radii, strict=False):
        verts += [p + across * r, p + normal * thick, p - across * r, p - normal * thick]
    for i in range(n):
        for k in range(4):
            a, b = i * 4 + k, i * 4 + (k + 1) % 4
            faces.append((a, b, b + 4, a + 4))
    faces += [(3, 2, 1, 0), tuple(range(n * 4, n * 4 + 4))]
    return mesh(verts, faces, colour)


def circle(r, n=24, cx=0.0, cy=0.0, a0=0.0):
    return [
        (cx + r * math.cos(a0 + 2 * math.pi * i / n), cy + r * math.sin(a0 + 2 * math.pi * i / n)) for i in range(n)
    ]


def wavy(r, amp, lobes, n=96):
    return [
        ((r + amp * abs(math.sin(lobes * a / 2))) * math.cos(a), (r + amp * abs(math.sin(lobes * a / 2))) * math.sin(a))
        for a in (2 * math.pi * i / n for i in range(n))
    ]


def sector(r, a0, a1, n=8, centre=(0, 0)):
    cx, cy = centre
    return [(cx, cy)] + [
        (
            cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
            cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / n)),
        )
        for i in range(n + 1)
    ]


# ---- models ----


@model("ear of corn")
def corn():
    n = 20
    zs = [0.02 + 0.17 * i / n for i in range(n + 1)]

    def radius(z):
        return 0.027 * max(0.2, 1 - max(0, (z - 0.09) / 0.105) ** 2) * (0.85 if z < 0.035 else 1)

    loft([(0, 0, z) for z in zs], [radius(z) * 0.93 for z in zs], "#f9a825", sides=16)
    for row in range(15):
        z = 0.03 + 0.0107 * row
        r = radius(z)
        for k in range(14):
            a = 2 * math.pi * (k + 0.5 * (row % 2)) / 14
            ball(
                0.0066 * (r / 0.027) ** 0.5,
                (r * math.cos(a), r * math.sin(a), z),
                "#ffd21f" if (row + k) % 3 else "#ffe35a",
                sides=5,
            )
    for a, h, col in ((0, 0.15, "#558b2f"), (180, 0.14, "#689f38"), (80, 0.11, "#33691e"), (-100, 0.075, "#7cb342")):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        leaf((0.008 * c, 0.008 * s, 0.01), (0.05 * c, 0.05 * s, h), 0.055, col, up=(c, s, 0.3), bend=0.012)
    cyl(0.012, 0.035, (0, 0, 0.012), "#7cb342", sides=10)


@model("egg")
def egg():
    # a cream egg standing in a blue egg cup: without the cup a bare oval reads as a potato or a ball
    cup = "#3f7fd0"
    lathe(
        [
            (0, 0),
            (0.019, 0),
            (0.02, 0.004),
            (0.008, 0.009),
            (0.007, 0.016),
            (0.019, 0.022),
            (0.0235, 0.037),
            (0.0215, 0.037),
            (0.017, 0.026),
            (0, 0.022),
        ],
        cup,
        sides=32,
    )
    torus(0.0225, 0.0014, (0, 0, 0.037), "#ffffff", sides=32)
    prof = [(0, 0)]
    for i in range(1, 16):
        t = math.pi * i / 16
        z = 0.029 * (1 - math.cos(t))
        prof.append((0.022 * math.sin(t) * (1 + 0.12 * math.cos(t)), z))
    prof.append((0, 0.058))
    lathe(prof, "#fbead0", at=(0, 0, 0.022), sides=24)


@model("eggplant")
def eggplant():
    path = [
        (0.11, 0, 0.040),
        (0.102, 0, 0.040),
        (0.085, 0, 0.040),
        (0.055, 0, 0.040),
        (0.02, 0, 0.043),
        (-0.02, 0, 0.052),
        (-0.055, 0, 0.065),
        (-0.085, 0, 0.080),
        (-0.1, 0, 0.09),
    ]
    loft(path, [0.010, 0.028, 0.039, 0.042, 0.037, 0.029, 0.023, 0.019, 0.013], "#7b2d8e", sides=18)
    base = Vector((-0.098, 0, 0.089))
    ball(0.019, base, "#6a9c2c", scale=(0.9, 1, 1), sides=12)
    for k in range(5):
        a = 2 * math.pi * k / 5 + 0.3
        out = Vector((0, math.cos(a), math.sin(a)))
        tip = base + Vector((0.045, 0, -0.022)) + out * 0.027
        leaf(base + out * 0.012, tip, 0.018, "#7cb342", up=out + Vector((0.4, 0, 0.3)), bend=0.008)
    tube([base, base + Vector((-0.018, 0, 0.010)), base + Vector((-0.028, 0, 0.026))], [0.008, 0.007, 0.006], "#558b2f")


@model("falafel")
def falafel():
    lathe([(0, 0), (0.07, 0), (0.105, 0.016), (0.1, 0.019), (0.068, 0.006), (0, 0.006)], "#eeeeee", sides=32)
    cyl(0.072, 0.004, (0, 0, 0.007), "#f2c261", sides=32)
    rnd = random.Random(3)

    def fritter(c, r):
        ball(r, c, "#8d4a25", sides=12)
        for _ in range(28):
            d = Vector((rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1))).normalized()
            ball(r * 0.17, Vector(c) + d * r * 0.93, rnd.choice(["#a85d2a", "#6d3618", "#b36b30"]), sides=6)

    fritter((0.035, 0.022, 0.035), 0.029)
    fritter((-0.028, 0.035, 0.035), 0.029)
    fritter((0.042, -0.032, 0.033), 0.027)
    fritter((0.012, 0.022, 0.072), 0.027)
    # one cut in half, its green inside facing up and forward
    c = Vector((-0.033, -0.032, 0.027))
    tilt = math.radians(48)
    up = Vector((0, -math.sin(tilt), math.cos(tilt)))
    lathe([(0, -0.028), (0.016, -0.025), (0.027, -0.012), (0.031, 0), (0, 0)], "#8d4a25", at=c, rot=(48, 0, 0))
    cyl(0.026, 0.003, c + up * 0.001, "#9ccc4a", rot=(48, 0, 0), sides=20)
    u, v = Vector((1, 0, 0)), up.cross(Vector((1, 0, 0)))
    for _ in range(22):
        a, d = rnd.uniform(0, 6.3), 0.021 * math.sqrt(rnd.random())
        ball(
            0.0035,
            c + up * 0.0025 + (u * math.cos(a) + v * math.sin(a)) * d,
            rnd.choice(["#558b2f", "#dce775"]),
            sides=6,
        )


@model("fish cake with swirl")
def narutomaki():
    extrude(wavy(0.033, 0.005, 16), 0.014, "#f4f1ee", at=(0, 0, 0.038), bevel=0.001)
    pts, radii = [], []
    for i in range(70):
        t = i / 69
        a = math.radians(90 + 830 * t)
        r = 0.002 + 0.024 * t
        pts.append((r * math.cos(a), -0.007, 0.038 + r * math.sin(a)))
        radii.append(0.0022 + 0.0016 * t)
    tube(pts, radii, "#ec5f95", sides=8)
    tube([(p[0], 0.007, p[2]) for p in pts], radii, "#ec5f95", sides=8)


@model("fizzy drink")
def fizzy():
    lathe([(0, 0), (0.028, 0), (0.029, 0.008), (0, 0.008)], "#cfe3ea", sides=28)
    lathe([(0, 0.008), (0.029, 0.008), (0.038, 0.108), (0, 0.108)], "#9c4a1a", sides=28)
    lathe([(0.038, 0.106), (0.042, 0.135), (0.0395, 0.135), (0.036, 0.107)], "#cfe3ea", sides=28)
    torus(0.0408, 0.0022, (0, 0, 0.135), "#eef7fa", sides=28)
    torus(0.0355, 0.004, (0, 0, 0.108), "#f1d9b0", sides=28)
    for x, y in ((-0.018, -0.012), (0.004, -0.022)):
        box((0.02, 0.02, 0.018), (x, y, 0.11), "#d6f1fb", bevel=0.004, rot=(12, 15, 25 + x * 900))
    tube([(0.006, 0.006, 0.05), (0.018, 0.01, 0.17), (0.046, 0.012, 0.182)], 0.0048, "#e53935", sides=10)
    rnd = random.Random(5)
    for _ in range(26):  # bubbles seen through the glass
        z = rnd.uniform(0.018, 0.1)
        a = rnd.uniform(0, 6.283)
        r = 0.029 + 0.009 * (z - 0.008) / 0.1
        ball(rnd.uniform(0.0015, 0.0033), (r * math.cos(a), r * math.sin(a), z), "#f6d9a8", sides=6)


@model("flatbread")
def flatbread():
    lathe([(0, 0), (0.095, 0), (0.11, 0.008), (0.104, 0.017), (0, 0.017)], "#d9994a", sides=32)
    lathe([(0, 0.014), (0.1, 0.0155), (0.085, 0.022), (0.04, 0.025), (0, 0.025)], "#f7d59a", sides=32)
    for x, y, half in ((-0.045, 0.012, 0.045), (-0.008, 0.0, 0.06), (0.032, -0.012, 0.055), (0.062, -0.022, 0.03)):
        d = Vector((0.65, 0.76, 0))
        c = Vector((x, y, 0.0245))
        tube(
            [c - d * half + Vector((0, 0, -0.003)), c + Vector((0, 0, 0.001)), c + d * half + Vector((0, 0, -0.003))],
            [0.002, 0.0055, 0.002],
            "#a5642e",
            sides=8,
        )


@model("fondue")
def fondue():
    # burner stand
    torus(0.07, 0.006, (0, 0, 0.006), "#3d3d42", sides=32)
    for k in range(4):
        a = math.radians(45 + 90 * k)
        c, s = math.cos(a), math.sin(a)
        tube(
            [(0.07 * c, 0.07 * s, 0.006), (0.082 * c, 0.082 * s, 0.045), (0.06 * c, 0.06 * s, 0.092)], 0.006, "#3d3d42"
        )
    torus(0.06, 0.005, (0, 0, 0.092), "#3d3d42", sides=32)
    for a in (0, 90):
        tube([(-0.07, 0, 0.006), (0.07, 0, 0.006)], 0.005, "#3d3d42") if a == 0 else tube(
            [(0, -0.07, 0.006), (0, 0.07, 0.006)], 0.005, "#3d3d42"
        )
    lathe([(0, 0.006), (0.028, 0.006), (0.028, 0.03), (0.01, 0.034), (0, 0.034)], "#9e9e9e")
    loft([(0, 0, z) for z in (0.033, 0.045, 0.062, 0.08, 0.095)], [0.008, 0.018, 0.013, 0.006, 0.001], "#ff8f00")
    loft([(0, -0.008, z) for z in (0.035, 0.046, 0.066)], [0.005, 0.012, 0.001], "#ffe04a")
    # pot
    lathe(
        [(0, 0.092), (0.068, 0.092), (0.092, 0.11), (0.102, 0.17), (0.095, 0.17), (0.086, 0.15), (0, 0.15)],
        "#e4521b",
        sides=32,
    )
    torus(0.099, 0.005, (0, 0, 0.17), "#ff7a33", sides=32)
    cyl(0.092, 0.008, (0, 0, 0.156), "#ffd54f", sides=32)
    tube([(-0.095, 0, 0.145), (-0.165, 0, 0.152)], 0.013, "#b23c10")
    for bx, by, hx, hy, col in (
        (-0.03, -0.02, -0.14, -0.05, "#42a5f5"),
        (0.025, -0.03, 0.12, -0.09, "#e53935"),
        (0.035, 0.025, 0.14, 0.05, "#43a047"),
    ):
        a, b = Vector((bx, by, 0.155)), Vector((hx, hy, 0.265))
        tube([a, b], 0.0028, "#b0bec5", sides=8)
        tube([a.lerp(b, 0.7), b], 0.0065, col, sides=8)
        box((0.022, 0.022, 0.02), (bx, by, 0.164), "#e8b46a", bevel=0.004, rot=(10, 8, 30))


def fork(x):
    silver = "#b8c0c6"
    loft(
        [(x, y, z) for y, z in ((-0.1, 0.005), (-0.085, 0.005), (-0.03, 0.005), (0.012, 0.006), (0.03, 0.007))],
        [0.005, 0.009, 0.0055, 0.0045, 0.007],
        silver,
        sides=12,
        squash=(0.5, 1),
    )
    extrude(
        [
            (x - 0.007, 0.028),
            (x + 0.007, 0.028),
            (x + 0.0135, 0.045),
            (x + 0.0135, 0.056),
            (x - 0.0135, 0.056),
            (x - 0.0135, 0.045),
        ],
        0.004,
        silver,
        at=(0, 0, 0.0075),
        plane="xy",
        bevel=0.001,
    )
    for k in range(4):
        px = x - 0.0105 + 0.007 * k
        extrude(
            [(px - 0.0026, 0.054), (px + 0.0026, 0.054), (px + 0.0022, 0.088), (px, 0.104), (px - 0.0022, 0.088)],
            0.0035,
            silver,
            at=(0, 0, 0.0075),
            plane="xy",
        )


def knife(x):
    silver = "#b8c0c6"
    loft(
        [(x, y, 0.005) for y in (-0.1, -0.085, -0.03, -0.004, 0.006)],
        [0.005, 0.0095, 0.007, 0.0055, 0.005],
        silver,
        sides=12,
        squash=(0.55, 1),
    )
    extrude(
        [
            (x - 0.006, 0.004),
            (x + 0.006, 0.004),
            (x + 0.008, 0.02),
            (x + 0.008, 0.07),
            (x + 0.004, 0.096),
            (x - 0.003, 0.108),
            (x - 0.009, 0.096),
            (x - 0.012, 0.06),
            (x - 0.011, 0.028),
            (x - 0.006, 0.018),
        ],
        0.0035,
        "#d5dbe0",
        at=(0, 0, 0.005),
        plane="xy",
        bevel=0.001,
    )


@model("fork and knife")
def fork_knife():
    fork(-0.026)
    knife(0.026)


@model("fork and knife with plate")
def fork_knife_plate():
    fork(-0.115)
    knife(0.118)
    lathe([(0, 0), (0.06, 0), (0.095, 0.014), (0.092, 0.017), (0.064, 0.008), (0, 0.008)], "#f5f5f5", sides=36)
    torus(0.062, 0.0018, (0, 0, 0.008), "#90a4ae", sides=36)
    torus(0.0915, 0.0022, (0, 0, 0.0158), "#5c8fd6", sides=36)


@model("fortune cookie")
def fortune_cookie():
    # a folded wafer: two puffed horns bent down from a pinched middle, the paper slip coming out
    n = 24
    path, radii = [], []
    for i in range(n + 1):
        t = i / n
        a = math.radians(-35 + 250 * t)
        path.append((0.03 * math.cos(a), 0, 0.03 * math.sin(a)))
        pinch = 1 - 0.38 * math.exp(-(((t - 0.5) / 0.085) ** 2))
        radii.append((0.001 + 0.02 * math.sin(math.pi * t) ** 0.6) * pinch)
    loft(path, radii, "#f4b44a", sides=18, squash=(1, 0.95))
    tube([(0, -0.009, 0.033), (0.001, -0.0135, 0.04), (0, -0.004, 0.0425), (0, 0.009, 0.033)], 0.0022, "#b96d1c")
    box((0.052, 0.015, 0.0012), (0.016, -0.004, 0.0), "#fdfdfd", rot=(12, 18, -20))
    box((0.02, 0.002, 0.0016), (0.033, -0.01, -0.0055), "#e57373", rot=(12, 18, -20))


@model("french fries")
def fries():
    def ring(w, d, z, dip=0.0):
        pts = []
        for i in range(24):
            a = 2 * math.pi * i / 24
            c, s = math.cos(a), math.sin(a)
            x = w * math.copysign(abs(c) ** 0.6, c)
            y = d * math.copysign(abs(s) ** 0.6, s)
            front = max(0, -s)
            pts.append((x, y, z - dip * front + (dip * 0.6 * abs(c) ** 2 if dip else 0)))
        return pts

    rings = [
        ring(0.025, 0.014, 0),
        ring(0.042, 0.024, 0.085, 0.02),
        ring(0.039, 0.021, 0.084, 0.02),
        ring(0.024, 0.013, 0.012),
    ]
    verts = [v for r in rings for v in r]
    faces = [
        (a * 24 + k, a * 24 + (k + 1) % 24, (a + 1) * 24 + (k + 1) % 24, (a + 1) * 24 + k)
        for a in range(3)
        for k in range(24)
    ]
    faces += [tuple(reversed(range(24))), tuple(range(72, 96))]
    mesh(verts, faces, "#e32b22")
    cyl(0.011, 0.002, (0, -0.0195, 0.04), "#ffd21f", axis="y", sides=20)
    rnd = random.Random(11)
    for row, y in enumerate((-0.011, -0.001, 0.009)):
        for k in range(7):
            x = -0.027 + 0.009 * k + rnd.uniform(-0.002, 0.002)
            h = rnd.uniform(0.075, 0.11) + 0.006 * row
            lean = x * 0.8 + rnd.uniform(-0.006, 0.006)
            a, b = Vector((x * 0.5, y * 0.7, 0.02)), Vector((x + lean * 0.6, y + rnd.uniform(-0.004, 0.004), 0.02 + h))
            d = b - a
            box(
                (0.0068, 0.0068, d.length),
                (a + b) / 2,
                rnd.choice(["#ffc928", "#ffd84d", "#f7b500"]),
                rot=(-math.degrees(math.atan2(d.y, d.z)), math.degrees(math.atan2(d.x, d.z)), rnd.uniform(-20, 20)),
            )


@model("fried shrimp")
def fried_shrimp():
    # one breaded prawn, curled, lying on a small plate with its red tail fan up
    lathe([(0, 0), (0.055, 0), (0.08, 0.01), (0.077, 0.013), (0.055, 0.006), (0, 0.006)], "#f2f2f2", sides=32)
    path, radii = [], []
    for i in range(17):
        t = i / 16
        a = math.radians(160 - 250 * t)
        path.append((0.01 + 0.036 * math.cos(a), 0.036 * math.sin(a) * 0.85, 0.024))
        radii.append(0.02 - 0.009 * t**2 if i else 0.012)
    loft(path, radii, "#f2a81d", sides=14)
    rnd = random.Random(2)
    for i, p in enumerate(path):
        for _ in range(7):
            d = Vector((rnd.gauss(0, 1), rnd.gauss(0, 1), abs(rnd.gauss(0, 1)))).normalized()
            ball(
                rnd.uniform(0.0035, 0.0055),
                Vector(p) + d * radii[i] * 0.92,
                rnd.choice(["#ffc21c", "#f7ae18", "#e89412"]),
                sides=5,
            )
    end = Vector(path[-1])
    away = (end - Vector(path[-2])).normalized()
    loft([end - away * 0.006, end + away * 0.014], [0.0095, 0.006], "#ff8a50", sides=10)
    base = end + away * 0.01
    side = away.cross(Vector((0, 0, 1))).normalized()
    for k, col in ((-1, "#e53935"), (0, "#ff5722"), (1, "#e53935")):
        leaf(
            base,
            base + away * 0.026 + side * k * 0.022 + Vector((0, 0, 0.042 - 0.008 * abs(k))),
            0.02,
            col,
            up=(away.x, away.y, 0.5),
            bend=0.004,
        )


@model("garlic")
def garlic():
    lathe(
        [(0, 0.002), (0.016, 0.002), (0.028, 0.012), (0.027, 0.028), (0.016, 0.04), (0.006, 0.05), (0, 0.052)],
        "#e8d9dd",
        sides=20,
    )
    for k in range(7):
        a = 2 * math.pi * k / 7 - math.pi / 2
        c, s = math.cos(a), math.sin(a)
        path = [
            (r * c, r * s, z)
            for r, z in (
                (0.004, 0.003),
                (0.012, 0.008),
                (0.018, 0.018),
                (0.018, 0.028),
                (0.011, 0.041),
                (0.003, 0.054),
                (0.001, 0.062),
            )
        ]
        loft(path, [0.003, 0.009, 0.0145, 0.0145, 0.009, 0.004, 0.001], "#f6eef0" if k % 2 else "#dcc0cd", sides=12)
    loft([(0, 0, 0.045), (0.001, 0, 0.065), (0.004, 0, 0.078)], [0.006, 0.0038, 0.0035], "#c9ad8f", sides=8)
    rnd = random.Random(4)
    for k in range(16):
        a = 2 * math.pi * k / 16
        tube(
            [
                (0.007 * math.cos(a), 0.007 * math.sin(a), 0.003),
                (0.017 * math.cos(a), 0.017 * math.sin(a), rnd.uniform(-0.002, 0.001)),
            ],
            0.0009,
            "#b89468",
            sides=4,
        )


@model("ginger root")
def ginger():
    skin = "#d29c60"

    def knob(path, radii):
        loft(path, radii, skin, sides=12, squash=(0.85, 1))
        ball(radii[-1], path[-1], skin, sides=12)
        for i in range(1, len(path) - 1):
            d = (Vector(path[i + 1]) - Vector(path[i - 1])).normalized()
            torus_at = Vector(path[i])
            a = math.degrees(math.atan2(d.y, d.x))
            tube(
                [
                    torus_at
                    + Vector(
                        (-math.sin(math.radians(a)) * math.cos(t), math.cos(math.radians(a)) * math.cos(t), math.sin(t))
                    )
                    * radii[i]
                    * (0.86 + 0.13 * abs(math.cos(t)))
                    for t in (math.pi * j / 8 for j in range(9))
                ],
                0.0011,
                "#a9743f",
                sides=5,
            )

    knob(
        [(-0.055, 0, 0), (-0.03, 0.002, 0.002), (0, 0, 0), (0.03, 0.003, 0.001), (0.055, 0, 0.002)],
        [0.017, 0.022, 0.019, 0.021, 0.014],
    )
    knob([(-0.025, 0, 0), (-0.033, -0.022, 0), (-0.045, -0.043, 0)], [0.016, 0.015, 0.012])
    knob([(0.01, 0, 0), (0.022, 0.024, 0.002), (0.022, 0.048, 0.002)], [0.016, 0.015, 0.011])
    knob([(0.03, 0, 0), (0.048, -0.022, 0), (0.062, -0.034, 0)], [0.015, 0.013, 0.01])
    knob([(-0.04, 0, 0), (-0.062, 0.02, 0), (-0.072, 0.03, 0)], [0.013, 0.012, 0.009])
    # a fresh cut end showing the pale inside
    d = Vector((-0.012, -0.021, 0)).normalized()
    end = Vector((-0.045, -0.043, 0)) + d * 0.011
    for r, col, off in ((0.0105, "#ffe58f", 0.0), (0.005, "#f5cd55", 0.0015)):
        tube([end - d * 0.004 + d * off, end + d * (0.001 + off)], r, col, sides=14)


@model("grape")
def grape():
    # a small bunch: rows of berries narrowing downwards, as in the reference picture
    rows = [(0.118, 4, 0.03), (0.098, 7, 0.038), (0.077, 6, 0.033), (0.055, 5, 0.025), (0.034, 3, 0.015), (0.015, 1, 0)]
    for i, (z, count, r) in enumerate(rows):
        for k in range(count):
            a = 2 * math.pi * k / count + i * 0.6
            ball(
                0.0155,
                (r * math.cos(a), r * 0.75 * math.sin(a), z),
                ["#7b3296", "#5e2378", "#9448ad"][(i + k) % 3],
                sides=12,
            )
        if i < 5:
            ball(0.016, (0, 0, z - 0.004), "#4a1a60", sides=12)
    tube([(0, 0, 0.115), (0.002, 0, 0.148), (-0.018, 0, 0.164)], [0.0055, 0.0045, 0.004], "#6d8b2f")
    leaf((0.001, 0, 0.14), (0.052, -0.008, 0.138), 0.04, "#558b2f", up=(0, -0.5, 1), bend=0.007)


def apple_body(colour):
    lathe(
        [
            (0, 0.006),
            (0.012, 0.0),
            (0.028, 0.006),
            (0.039, 0.025),
            (0.041, 0.045),
            (0.035, 0.063),
            (0.022, 0.072),
            (0.008, 0.069),
            (0, 0.064),
        ],
        colour,
        sides=24,
    )


@model("green apple")
def green_apple():
    apple_body("#8bc53f")
    tube([(0, 0, 0.062), (0.002, 0, 0.08), (-0.006, 0, 0.092)], 0.0028, "#5d4037")
    leaf((0.002, 0, 0.073), (0.042, 0, 0.09), 0.024, "#2e7d32", up=(0, -0.45, 1), bend=0.004)
    ball(0.006, (-0.02, -0.031, 0.055), "#e6ee9c", scale=(0.6, 0.35, 1.2), rot=(-25, -20, 0), sides=10)


@model("honey pot")
def honey_pot():
    lathe(
        [
            (0, 0),
            (0.038, 0),
            (0.052, 0.018),
            (0.056, 0.045),
            (0.05, 0.07),
            (0.038, 0.083),
            (0.042, 0.096),
            (0.035, 0.096),
            (0.033, 0.084),
            (0, 0.084),
        ],
        "#d9801c",
        sides=32,
    )
    torus(0.0545, 0.003, (0, 0, 0.033), "#9c5313", sides=32)
    torus(0.0385, 0.005, (0, 0, 0.096), "#a85a14", sides=32)
    cyl(0.036, 0.006, (0, 0, 0.096), "#ffbf12", sides=32)
    # honey spilling over the rim: flat tongues that lie on the pot's side
    outer = [
        (0.1, 0.043),
        (0.098, 0.043),
        (0.09, 0.0445),
        (0.083, 0.038),
        (0.07, 0.05),
        (0.045, 0.056),
        (0.033, 0.0545),
    ]

    def side_radius(z):
        for (za, ra), (zb, rb) in itertools.pairwise(outer):
            if zb <= z <= za:
                return rb + (ra - rb) * (z - zb) / (za - zb)
        return outer[-1][1]

    for centre, half, low in ((-108, 17, 0.042), (-60, 13, 0.066), (50, 16, 0.062), (165, 19, 0.056)):
        cols, rows = 12, 12
        verts, faces = [], []
        for depth in (0.0048, 0.0002):
            for j in range(rows + 1):
                for i in range(cols + 1):
                    w = i / cols * 2 - 1
                    bottom = low + (0.092 - low) * (1 - math.sqrt(max(0, 1 - w * w)) ** 1.5)
                    z = 0.099 - (0.099 - bottom) * j / rows
                    a = math.radians(centre + half * w)
                    r = side_radius(z) + depth
                    verts.append((r * math.cos(a), r * math.sin(a), z))
        m = (cols + 1) * (rows + 1)

        def at(i, j, k=0, m=m, cols=cols):
            return k * m + j * (cols + 1) + i

        for j in range(rows):
            for i in range(cols):
                for k in (0, 1):
                    faces.append((at(i, j, k), at(i + 1, j, k), at(i + 1, j + 1, k), at(i, j + 1, k)))
            for i in (0, cols):
                faces.append((at(i, j), at(i, j + 1), at(i, j + 1, 1), at(i, j, 1)))
        for i in range(cols):
            for j in (0, rows):
                faces.append((at(i, j), at(i + 1, j), at(i + 1, j, 1), at(i, j, 1)))
        mesh(verts, faces, "#ffbf12")
    # wooden dipper standing in the pot
    a, b = Vector((0.0, 0.008, 0.085)), Vector((0.05, 0.018, 0.165))
    tube([a, b], 0.0045, "#a0642c")
    ball(0.006, b, "#a0642c", sides=10)


@model("hot beverage")
def hot_beverage():
    lathe([(0, 0), (0.042, 0), (0.072, 0.012), (0.07, 0.015), (0.042, 0.007), (0, 0.007)], "#cfd8dc", sides=32)
    lathe(
        [(0, 0.007), (0.024, 0.007), (0.038, 0.025), (0.044, 0.07), (0.039, 0.07), (0.034, 0.03), (0, 0.02)],
        "#f5f5f5",
        sides=32,
    )
    torus(0.0415, 0.0026, (0, 0, 0.07), "#78a5b5", sides=32)
    cyl(0.039, 0.006, (0, 0, 0.061), "#5d3a28", sides=32)
    torus(0.018, 0.0022, (0.004, 0, 0.0645), "#a9774f", sides=20)
    tube(arc((0.042, 0, 0.044), 0.02, 105, -115), 0.0047, "#f5f5f5")
    for x0, h in ((-0.016, 0.052), (0.004, 0.066), (0.022, 0.046)):
        pts = [(x0 + 0.006 * math.sin(i / 10 * 2 * math.pi), 0.004, 0.062 + h * i / 10) for i in range(11)]
        tube(pts, [0.0036 * math.sin(math.pi * (i + 0.8) / 12) for i in range(11)], "#dfe6ea", sides=6)


@model("hot dog")
def hot_dog():
    xs = [-0.085 + 0.17 * i / 16 for i in range(17)]

    def fat(i, r):
        return r * max(0.35, math.sin(math.pi * (i + 0.7) / 17.4) ** 0.35)

    for side in (-1, 1):
        loft([(x, side * 0.02, 0.022 + 3 * x * x) for x in xs], [fat(i, 0.022) for i in range(17)], "#f0ad45", sides=14)
    loft([(x, 0, 0.012 + 3 * x * x) for x in xs], [fat(i, 0.016) for i in range(17)], "#d98a2e", sides=12)
    sx = [-0.103 + 0.206 * i / 18 for i in range(19)]
    loft(
        [(x, 0, 0.038 + 2.6 * x * x) for x in sx],
        [0.0155 * max(0.45, math.sin(math.pi * (i + 0.5) / 19) ** 0.25) for i in range(19)],
        "#c4492a",
        sides=14,
    )
    pts = []
    for i in range(61):
        x = -0.082 + 0.164 * i / 60
        y = 0.0085 * math.sin(i / 60 * 10 * math.pi)
        r = 0.0155
        pts.append((x, y, 0.038 + 2.6 * x * x + math.sqrt(r * r - y * y) + 0.001))
    tube(pts, 0.0033, "#ffd600", sides=8)


@model("hot pepper")
def hot_pepper():
    path = [
        (0.052, 0, 0.085),
        (0.05, 0, 0.074),
        (0.047, 0, 0.055),
        (0.037, 0, 0.035),
        (0.02, 0, 0.019),
        (-0.002, 0, 0.012),
        (-0.026, 0, 0.012),
        (-0.048, 0, 0.022),
        (-0.062, 0, 0.037),
    ]
    loft(path, [0.012, 0.018, 0.0185, 0.017, 0.015, 0.013, 0.01, 0.006, 0.001], "#e82c14", sides=16)
    loft([(0.052, 0, 0.08), (0.0525, 0, 0.09), (0.053, 0, 0.095)], [0.018, 0.013, 0.004], "#7ca31f", sides=10)
    tube([(0.053, 0, 0.092), (0.056, 0, 0.11), (0.046, 0, 0.122)], [0.0048, 0.004, 0.0042], "#689018")
    tube([(0.038, -0.0175, 0.058), (0.028, -0.017, 0.04), (0.015, -0.0145, 0.027)], [0.001, 0.0028, 0.001], "#ffb39c")


@model("ice")
def ice():
    # a little heap of clear ice cubes in a melt puddle
    def cube(c, size, rot):
        box((size, size, size), c, "#a9def5", bevel=size * 0.2, rot=rot)
        from mathutils import Euler

        m = Euler([math.radians(a) for a in rot]).to_matrix()
        # one glint on the front and one on the top
        box(
            (size * 0.09, size * 0.02, size * 0.42),
            Vector(c) + m @ Vector((-size * 0.26, -size * 0.5, size * 0.04)),
            "#ffffff",
            rot=rot,
        )
        box(
            (size * 0.42, size * 0.09, size * 0.02),
            Vector(c) + m @ Vector((-size * 0.02, size * 0.24, size * 0.5)),
            "#ffffff",
            rot=rot,
        )

    cube((-0.021, 0.002, 0.019), 0.038, (0, 0, 14))
    cube((0.021, -0.002, 0.019), 0.038, (0, 0, -20))
    cube((0.001, 0.002, 0.052), 0.036, (8, -7, 38))
    for x, y, r in [(0.0, -0.008, 0.036), (-0.03, -0.022, 0.016), (0.035, 0.008, 0.02)]:
        ball(r, (x, y, 0.001), "#63b9ea", scale=(1.25, 0.9, 0.06), sides=20)


@model("ice cream")
def ice_cream():
    glass = "#a9ccd8"
    lathe(
        [
            (0, 0),
            (0.033, 0),
            (0.033, 0.004),
            (0.008, 0.012),
            (0.007, 0.036),
            (0.02, 0.043),
            (0.048, 0.062),
            (0.055, 0.085),
            (0.05, 0.085),
            (0.042, 0.066),
            (0, 0.055),
        ],
        glass,
        sides=28,
    )
    torus(0.0528, 0.003, (0, 0, 0.085), "#d5ecf3", sides=28)
    torus(0.01, 0.003, (0, 0, 0.037), "#d5ecf3", sides=16)
    ball(0.04, (0, 0, 0.096), "#ffe6ae", sides=20)
    rnd = random.Random(8)
    for k in range(18):
        a = 2 * math.pi * k / 18
        ball(rnd.uniform(0.0085, 0.0115), (0.035 * math.cos(a), 0.035 * math.sin(a), 0.086), "#fbdc98", sides=8)
    ball(0.012, (0.003, -0.004, 0.142), "#d5162c", sides=14)
    tube([(0.003, -0.004, 0.15), (0.008, -0.004, 0.166), (0.022, -0.004, 0.176)], 0.0017, "#4c7a22", sides=6)


@model("joint of meat")
def joint():
    # a roast leg joint: plump at one end, narrowing to a bare bone with a two-knobbed end
    path = [
        (-0.11, 0, 0.066),
        (-0.098, 0, 0.066),
        (-0.07, 0, 0.066),
        (-0.03, 0, 0.064),
        (0.01, 0, 0.062),
        (0.04, 0, 0.066),
        (0.065, 0, 0.075),
    ]
    loft(path, [0.025, 0.05, 0.066, 0.064, 0.045, 0.028, 0.02], "#9a4a22", sides=20)
    # cut face: pink meat, pale fat edge and the round of bone
    for r, col, x in (
        (0.043, "#f3d9b8", -0.1055),
        (0.036, "#d9646a", -0.108),
        (0.013, "#fff3dc", -0.1105),
        (0.006, "#c9907a", -0.1125),
    ):
        cyl(r, 0.008, (x, 0, 0.066), col, axis="x", sides=24)
    tube([(0.055, 0, 0.072), (0.12, 0, 0.098)], 0.0105, "#f6ecd2")
    for y in (-0.01, 0.01):
        ball(0.015, (0.124, y, 0.1), "#f6ecd2", sides=12)
    for x, r in ((-0.06, 0.0662), (-0.025, 0.0642)):
        torus(r, 0.0028, (x, 0, 0.0655), "#6d2f13", axis="x", sides=28)


@model("kiwi fruit")
def kiwi():
    # half a kiwi, cut face tipped up towards the front, beside its other half
    tilt = 62
    t = math.radians(tilt)
    up = Vector((0, -math.sin(t), math.cos(t)))
    u, v = Vector((1, 0, 0)), up.cross(Vector((1, 0, 0)))
    c = Vector((0, 0, 0.03))
    lathe(
        [(0, -0.038), (0.016, -0.035), (0.027, -0.022), (0.031, 0), (0, 0)], "#8a5a30", at=c, rot=(tilt, 0, 0), sides=32
    )
    cyl(0.0285, 0.002, c + up * 0.0006, "#9bc31c", rot=(tilt, 0, 0), sides=32)
    cyl(0.02, 0.002, c + up * 0.0012, "#c6dc46", rot=(tilt, 0, 0), sides=28)
    cyl(0.0095, 0.002, c + up * 0.0018, "#f3f0b8", rot=(tilt, 0, 0), sides=20)
    for k in range(18):
        a = 2 * math.pi * k / 18
        d = u * math.cos(a) + v * math.sin(a)
        ball(0.0021, c + up * 0.0022 + d * (0.0145 if k % 2 else 0.0165), "#20180c", sides=6)
        tube([c + up * 0.0018 + d * 0.0095, c + up * 0.0018 + d * 0.0135], 0.0007, "#f3f0b8", sides=4)
    rnd = random.Random(1)
    for _ in range(70):  # fuzz
        a, z = rnd.uniform(0, 6.283), rnd.uniform(-0.033, -0.004)
        r = math.sqrt(max(0, 1 - (z / 0.039) ** 2)) * 0.0308
        p = c + u * r * math.cos(a) + v * r * math.sin(a) + up * z
        ball(0.0014, p, "#a67844", sides=4)


@model("leafy green")
def leafy_green():
    loft([(0, 0, 0), (0, 0, 0.02), (0, 0, 0.06)], [0.018, 0.024, 0.012], "#dcedc8", sides=14)
    rnd = random.Random(6)
    leaves = [(k * 72 + 30, 0.05, 0.2, 0.085, "#4a8c1c") for k in range(5)]
    leaves += [(k * 90 - 90, 0.022, 0.215, 0.07, "#7cb342") for k in range(4)]
    for a, reach, h, width, col in leaves:
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        base = Vector((0.01 * c, 0.01 * s, 0.015))
        tip = Vector((reach * c, reach * s, h + rnd.uniform(-0.015, 0.015)))
        out = Vector((c, s, 0.1))
        leaf(base, tip, width, col, up=out, bend=0.022, n=10)
        # pale midrib lying on the outer face
        along = tip - base
        across = along.cross(out).normalized()
        normal = across.cross(along).normalized()
        pts = [
            base + along * t + normal * (0.022 * math.sin(math.pi * t) + 0.002)
            for t in (i / 8 * 0.85 for i in range(9))
        ]
        tube(pts, [0.007 - 0.0007 * i for i in range(9)], "#e8f5d0", sides=6)
        for t in (0.35, 0.55):
            p = base + along * t + normal * (0.022 * math.sin(math.pi * t) + 0.0022)
            for side in (-1, 1):
                tube([p, p + along * 0.14 + across * side * width * 0.27], [0.0028, 0.001], "#e8f5d0", sides=4)


@model("lemon")
def lemon():
    path = [(x, 0, 0.03) for x in (-0.051, -0.045, -0.039, -0.028, -0.014, 0, 0.014, 0.028, 0.039, 0.045, 0.051)]
    loft(path, [0.003, 0.0065, 0.015, 0.025, 0.0295, 0.031, 0.0295, 0.025, 0.015, 0.0065, 0.003], "#ffd414", sides=24)
    cyl(0.004, 0.005, (-0.052, 0, 0.03), "#7a8b22", axis="x", sides=8)
    leaf((-0.05, 0, 0.031), (-0.082, -0.012, 0.058), 0.034, "#6b8e23", up=(0.2, -0.8, 0.6), bend=0.006)


@model("lime")
def lime():
    # a whole small lime half behind, and a cut half showing its segments
    r = 0.03
    c = Vector((0.012, 0, r))
    tilt = 68
    t = math.radians(tilt)
    up = Vector((0, -math.sin(t), math.cos(t)))
    u, v = Vector((1, 0, 0)), up.cross(Vector((1, 0, 0)))
    dome = (
        [(0, -0.033)]
        + [(r * math.sin(math.radians(a)), -0.033 * math.cos(math.radians(a))) for a in (18, 36, 54, 72, 90)]
        + [(0, 0)]
    )
    lathe(dome, "#5a9e1e", at=c, rot=(tilt, 0, 0), sides=28)
    cyl(0.027, 0.002, c + up * 0.0006, "#eaf7c4", rot=(tilt, 0, 0), sides=28)
    for k in range(8):
        a0 = math.radians(k * 45 + 4)
        pts = [c + up * 0.0019]
        for i in range(5):
            a = a0 + math.radians(37) * i / 4
            pts.append(c + up * 0.0019 + (u * math.cos(a) + v * math.sin(a)) * 0.0235)
        mid = a0 + math.radians(18.5)
        shift = (u * math.cos(mid) + v * math.sin(mid)) * 0.0022
        top = [p + shift for p in pts]
        verts = top + [p - up * 0.002 for p in top]
        faces = [tuple(range(6)), tuple(range(11, 5, -1))]
        faces += [(i, i + 6, (i + 1) % 6 + 6, (i + 1) % 6) for i in range(6)]
        mesh(verts, faces, "#a5d52f")
    whole = [(x, 0.012, 0.022) for x in (-0.062, -0.058, -0.048, -0.034, -0.02, -0.01, -0.005)]
    loft(whole, [0.003, 0.009, 0.019, 0.0225, 0.019, 0.01, 0.003], "#6aad24", sides=20)


@model("lollipop")
def lollipop():
    cz = 0.135
    cyl(0.045, 0.012, (0, 0, cz), "#ff5fa2", axis="y", sides=40, bevel=0.003)
    for start, col in ((0, "#ffd522"), (120, "#29c5e8"), (240, "#ffffff")):
        for y in (-0.0065, 0.0065):
            pts, radii = [], []
            for i in range(48):
                t = i / 47
                a = math.radians(start + 420 * t)
                rr = 0.002 + 0.039 * t
                pts.append((rr * math.cos(a), y, cz + rr * math.sin(a)))
                radii.append(0.0014 + 0.0026 * t)
            tube(pts, radii, col, sides=6)
    torus(0.0435, 0.004, (0, 0, cz), "#ff5fa2", axis="y", sides=40)
    tube([(0, 0, cz - 0.04), (0, 0, 0)], 0.0042, "#e8b56a")


@model("mango")
def mango():
    path = [
        (-0.064, 0, 0.040),
        (-0.058, 0, 0.041),
        (-0.045, 0, 0.043),
        (-0.02, 0, 0.049),
        (0.008, 0, 0.053),
        (0.032, 0, 0.052),
        (0.05, 0, 0.049),
        (0.06, 0, 0.047),
        (0.064, 0, 0.046),
    ]
    radii = [0.004, 0.017, 0.03, 0.044, 0.05, 0.044, 0.030, 0.016, 0.004]

    def smooth(values, i, t):  # Catmull-Rom between values[i] and values[i + 1]
        p0, p1, p2, p3 = (values[min(max(i + k, 0), len(values) - 1)] for k in (-1, 0, 1, 2))
        return 0.5 * (
            2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (3 * p1 - p0 - 3 * p2 + p3) * t**3
        )

    points = [Vector(q) for q in path]
    spans = [(i, j / 4) for i in range(len(path) - 1) for j in range(4)] + [(len(path) - 2, 1)]
    o = loft(
        [smooth(points, i, t) for i, t in spans],
        [max(0.003, smooth(radii, i, t)) for i, t in spans],
        "#ff9d1e",
        sides=36,
        squash=(0.85, 1),
    )
    # ripening colours: a red shoulder above, green-gold below, with the faces cut along the colour edges
    o.data.materials.append(kit_mat("#e0331f"))
    o.data.materials.append(kit_mat("#b8a316"))
    bm = bmesh.new()
    bm.from_mesh(o.data)
    for z0, slope in ((0.074, -0.25), (0.028, 0.2)):
        bmesh.ops.bisect_plane(
            bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces), plane_co=(0, 0, z0), plane_no=(-slope, 0, 1)
        )
    for f in bm.faces:
        x, _, z = f.calc_center_median()
        f.material_index = 1 if z > 0.074 - 0.25 * x else 2 if z < 0.028 + 0.2 * x else 0
    bm.to_mesh(o.data)
    bm.free()
    tube([(0.058, 0, 0.055), (0.066, 0, 0.07), (0.064, 0, 0.082)], 0.0035, "#6d4c2f")
    leaf((0.064, 0, 0.074), (-0.03, -0.004, 0.122), 0.042, "#3f7f28", up=(0, -0.6, 1), bend=0.006)


@model("mate")
def mate():
    lathe(
        [
            (0, 0),
            (0.025, 0.001),
            (0.043, 0.016),
            (0.049, 0.038),
            (0.044, 0.062),
            (0.033, 0.077),
            (0.036, 0.088),
            (0.029, 0.088),
            (0.027, 0.078),
            (0, 0.076),
        ],
        "#7d5347",
        sides=32,
    )
    lathe(
        [(0.033, 0.075), (0.039, 0.079), (0.039, 0.092), (0.033, 0.095), (0.029, 0.09), (0.029, 0.084)],
        "#c3c9cd",
        sides=32,
        metal=0.3,
    )
    cyl(0.03, 0.006, (0, 0, 0.084), "#8a9a22", sides=28)
    rnd = random.Random(9)
    for _ in range(60):
        a, d = rnd.uniform(0, 6.283), 0.027 * math.sqrt(rnd.random())
        ball(
            rnd.uniform(0.0018, 0.0032),
            (d * math.cos(a), d * math.sin(a), 0.087),
            rnd.choice(["#6e8b1f", "#a3b13a", "#5b7a1a"]),
            sides=4,
        )
    tube([(-0.006, 0, 0.078), (0.028, 0, 0.142), (0.038, 0, 0.152), (0.056, 0, 0.154)], 0.0042, "#cfd6da", metal=0.3)
    torus(0.0055, 0.0022, (0.017, 0, 0.121), "#b08d3e", axis="x", sides=12, rot=(0, 28, 0))


@model("melon")
def melon():
    r = 0.085
    ball(r, (0, 0, r), "#8bbf4e", sides=28)
    rnd = random.Random(12)

    def on(theta, phi, lift=1.002):
        return Vector(
            (math.sin(theta) * math.cos(phi), math.sin(theta) * math.sin(phi), math.cos(theta))
        ) * r * lift + Vector((0, 0, r))

    # the pale raised netting of a cantaloupe / musk melon
    for k in range(14):
        phase = rnd.uniform(0, 6)
        tube(
            [
                on(th, 2 * math.pi * k / 14 + 0.11 * math.sin(th * 9 + phase))
                for th in (0.12 + 2.9 * i / 20 for i in range(21))
            ],
            0.0021,
            "#e3efb8",
            sides=4,
        )
    for j in range(1, 8):
        phase = rnd.uniform(0, 6)
        tube(
            [
                on(math.pi * j / 8 + 0.09 * math.sin(7 * ph + phase), ph, 1.003)
                for ph in (2 * math.pi * i / 42 for i in range(42))
            ],
            0.0017,
            "#e3efb8",
            sides=4,
            closed=True,
        )
    tube([(0, 0, 2 * r - 0.004), (0.002, 0, 2 * r + 0.022)], 0.007, "#55802a")
    tube([(-0.026, 0, 2 * r + 0.02), (0.03, 0, 2 * r + 0.025)], 0.0065, "#55802a")


@model("milk")
def milk():
    # a milk bottle with a red cap beside a full glass
    glass = "#c5dde8"
    white = "#ffffff"
    b = -0.04
    lathe(
        [(0, 0), (0.033, 0), (0.036, 0.008), (0.036, 0.105), (0.03, 0.125), (0.018, 0.142), (0.017, 0.16), (0, 0.16)],
        white,
        at=(b, 0.01, 0),
        sides=32,
    )
    lathe(
        [(0, 0.158), (0.021, 0.158), (0.021, 0.175), (0.018, 0.178), (0, 0.178)], "#e53935", at=(b, 0.01, 0), sides=24
    )
    cyl(0.0367, 0.04, (b, 0.01, 0.062), "#4a90e2", sides=32)
    kit.text("MILK", 0.022, 0.002, (b, -0.0272, 0.062), white)
    g = 0.035
    lathe([(0, 0), (0.026, 0), (0.0265, 0.008), (0, 0.008)], glass, at=(g, -0.008, 0), sides=32)
    lathe([(0, 0.008), (0.0265, 0.008), (0.031, 0.082), (0, 0.082)], white, at=(g, -0.008, 0), sides=32)
    lathe([(0.031, 0.08), (0.0335, 0.106), (0.0315, 0.106), (0.029, 0.081)], glass, at=(g, -0.008, 0), sides=32)
    torus(0.0325, 0.0018, (g, -0.008, 0.106), "#eef7fb", sides=32)


@model("moon cake")
def moon_cake():
    lathe([(0, 0), (0.038, 0), (0, 0.001)], "#c9761b")
    extrude(wavy(0.04, 0.0055, 14), 0.028, "#e8992c", at=(0, 0, 0.015), plane="xy", bevel=0.002)
    cyl(0.038, 0.004, (0, 0, 0.0305), "#c96f17", sides=32)
    pale = "#f4b446"
    torus(0.0355, 0.0022, (0, 0, 0.0325), pale, sides=36)
    torus(0.009, 0.0022, (0, 0, 0.0325), pale, sides=20)
    ball(0.0045, (0, 0, 0.0325), pale, scale=(1, 1, 0.6), sides=10)
    for k in range(8):
        a = 2 * math.pi * k / 8
        ball(
            0.009,
            (0.022 * math.cos(a), 0.022 * math.sin(a), 0.032),
            pale,
            scale=(1.15, 0.68, 0.38),
            rot=(0, 0, math.degrees(a)),
            sides=10,
        )
    for k in range(14):
        a = 2 * math.pi * (k + 0.5) / 14
        tube(
            [(0.0405 * math.cos(a), 0.0405 * math.sin(a), 0.004), (0.0405 * math.cos(a), 0.0405 * math.sin(a), 0.027)],
            0.0014,
            "#c9761b",
            sides=5,
        )


@model("oden")
def oden():
    lathe(
        [(0, 0), (0.045, 0), (0.05, 0.008), (0.09, 0.055), (0.083, 0.055), (0.048, 0.018), (0, 0.018)],
        "#2f4858",
        sides=32,
    )
    torus(0.0865, 0.004, (0, 0, 0.055), "#e9e4d8", sides=32)
    cyl(0.074, 0.006, (0, 0, 0.043), "#d9a441", sides=32)

    def skewer(a, b):
        tube([a, b], 0.0032, "#d8a35a", sides=6)

    # konnyaku triangle with its crosshatch, standing on a stick
    extrude(
        [(-0.036, 0), (0.036, 0), (0, 0.062)], 0.015, "#8d7b72", at=(-0.038, 0.012, 0.045), bevel=0.002, rot=(0, -12, 0)
    )
    for k in (-1, 0, 1):
        for sgn in (-1, 1):
            tube(
                [
                    (-0.038 + k * 0.011 - 0.006, 0.0035, 0.058 + sgn * 0.008),
                    (-0.038 + k * 0.011 + 0.006, 0.0035, 0.058 - sgn * 0.008),
                ],
                0.0011,
                "#5d4c45",
                sides=4,
            )
    skewer((-0.042, 0.012, 0.03), (-0.022, 0.012, 0.132))
    # round egg / daikon ball
    ball(0.028, (0.012, -0.006, 0.066), "#f3a93c", sides=18)
    skewer((0.012, -0.006, 0.045), (0.02, -0.006, 0.125))
    # tube of chikuwa fish cake, toasted stripes
    a, b = Vector((0.02, -0.034, 0.045)), Vector((0.078, -0.01, 0.112))
    tube([a, b], 0.0165, "#f7e2a8", sides=16)
    d = (b - a).normalized()
    for t in (0.3, 0.55, 0.8):
        p = a.lerp(b, t)
        tube([p - d * 0.004, p + d * 0.004], 0.0172, "#c9822f", sides=16)
    tube([b - d * 0.002, b + d * 0.001], 0.007, "#a8702c", sides=12)
    skewer(a.lerp(b, 0.9), b + d * 0.035)


@model("olive")
def olive():
    # two green olives hanging from their sprig
    def fruit(c, tilt):
        ball(0.0105, c, "#bfca33", scale=(0.92, 0.92, 1.38), rot=(0, tilt, 0), sides=18)

    fruit((-0.013, 0, 0.016), 22)
    fruit((0.011, -0.004, 0.012), -14)
    twig = [(-0.03, 0, 0.052), (-0.01, 0, 0.042), (0.008, 0, 0.038), (0.024, 0, 0.042)]
    tube(twig, [0.0023, 0.002, 0.0016, 0.001], "#7a8f7a", sides=6)
    tube([(-0.01, 0, 0.042), (-0.0085, 0, 0.028)], 0.0011, "#7a8f7a", sides=5)
    tube([(0.008, 0, 0.038), (0.009, -0.003, 0.024)], 0.0011, "#7a8f7a", sides=5)
    leaf((0.006, 0, 0.039), (0.046, -0.004, 0.022), 0.015, "#1b7a43", up=(0, -1, 0.5), bend=0.003)
    leaf((0.008, 0.001, 0.039), (0.045, 0, 0.062), 0.014, "#66b08a", up=(0, -1, 0.3), bend=0.003)


@model("orange slice")
def orange_slice():
    # a half-moon wedge of orange standing on its rind
    R = 0.042

    def half(r, z0, n=24):
        return [
            (r * math.cos(math.radians(180 + 180 * i / n)), z0 + r * math.sin(math.radians(180 + 180 * i / n)))
            for i in range(n + 1)
        ]

    extrude(half(R, R), 0.022, "#f57c00", bevel=0.0025)
    extrude(half(R - 0.005, R - 0.0008), 0.0236, "#fff0cc")
    for k in range(5):
        a0, a1 = 180 + 36 * k + 2.5, 180 + 36 * (k + 1) - 2.5
        mid = math.radians((a0 + a1) / 2)
        centre = (0.004 * math.cos(mid), R - 0.003 + 0.004 * math.sin(mid))
        extrude(sector(R - 0.0125, a0, a1, centre=centre), 0.025, "#ffa21a", bevel=0.001)


@model("pancakes")
def pancakes():
    lathe([(0, 0), (0.07, 0), (0.1, 0.012), (0.096, 0.015), (0.07, 0.006), (0, 0.006)], "#e8eef2", sides=36)
    z = 0.006
    for _i, (dx, dy) in enumerate(((0, 0), (0.004, -0.002), (-0.003, 0.002), (0.002, 0.001))):
        lathe([(0, 0), (0.062, 0), (0.069, 0.005), (0.067, 0.011)], "#ffe2a0", at=(dx, dy, z), sides=32)
        lathe([(0.067, 0.011), (0.06, 0.015), (0, 0.016)], "#eda12d", at=(dx, dy, z), sides=32)
        z += 0.0155
    syrup = "#b9610f"
    extrude(
        [
            ((0.042 + 0.008 * math.sin(5 * a)) * math.cos(a), (0.042 + 0.008 * math.sin(5 * a)) * math.sin(a))
            for a in (2 * math.pi * i / 40 for i in range(40))
        ],
        0.004,
        syrup,
        at=(0.002, 0, z + 0.001),
        plane="xy",
    )
    for a, low in ((-100, 0.03), (-55, 0.048), (-145, 0.052), (30, 0.04)):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        pts = [(r * c, r * s, h) for r, h in ((0.038, z + 0.001), (0.063, z + 0.001), (0.07, z - 0.007), (0.0705, low))]
        tube(pts, [0.007, 0.0065, 0.0055, 0.005], syrup)
        ball(0.0062, pts[-1], syrup, sides=10)
    box((0.028, 0.028, 0.012), (0.0, 0, z + 0.008), "#ffe25a", bevel=0.0025, rot=(0, 0, 25))


@model("pea pod")
def pea_pod():
    xs = [-0.06 + 0.12 * i / 16 for i in range(17)]

    def lift(x):
        return 0.012 + 8 * x * x

    # open pod: a back wall, a lower lip cupping the peas, and the peas sitting in the opening
    for dy, dz, width, depth, col in (
        (0.006, 0.006, 0.02, 0.008, "#4f8f22"),
        (-0.003, -0.007, 0.011, 0.012, "#7cb82f"),
    ):
        path = [Vector((x, dy, lift(x) + dz)) for x in xs]
        verts, faces = [], []
        for i, p in enumerate(path):
            f = max(0.08, math.sin(math.pi * i / 16) ** 0.6)
            for k in range(12):
                a = 2 * math.pi * k / 12
                verts.append(p + Vector((0, math.cos(a) * depth * f, math.sin(a) * width * f)))
        for i in range(16):
            for k in range(12):
                a, b = i * 12 + k, i * 12 + (k + 1) % 12
                faces.append((a, b, b + 12, a + 12))
        faces += [tuple(range(11, -1, -1)), tuple(range(192, 204))]
        mesh(verts, faces, col)
    for i in range(5):
        x = -0.034 + 0.017 * i
        ball(0.0093 - 0.0006 * abs(i - 2), (x, -0.002, lift(x) + 0.004), "#a5d64c", sides=14)
    tube([(x, -0.0095, lift(x) - 0.006) for x in xs], 0.0017, "#b5dd6a", sides=6)
    tube(
        [
            (0.052, 0.005, lift(0.052) + 0.004),
            (0.06, 0.004, lift(0.06) + 0.003),
            (0.068, 0.002, lift(0.06) + 0.008),
            (0.07, 0.002, lift(0.06) + 0.02),
        ],
        0.0025,
        "#4f8f22",
        sides=6,
    )
