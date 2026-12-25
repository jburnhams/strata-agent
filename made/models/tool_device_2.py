import itertools
import math

from kit import arc, ball, box, cyl, extrude, lathe, mesh, model, rod, text, torus, tube
from mathutils import Matrix, Vector

STEEL, DSTEEL, WOOD = "#8aaab8", "#4f7a8a", "#a0663f"
GOLD, DGOLD = "#ffc928", "#e0a010"
DARK, GREY, LGREY, WHITE, RED = "#424242", "#757575", "#cfd4d8", "#f5f5f5", "#e53935"


def ring(outer, inner, start, end, depth, colour, at=(0, 0, 0), plane="xz", n=24, metal=0.0):
    """A flat annular sector with square section."""
    cx, cy, cz = at

    def pts(r, a, b):
        return [
            (r * math.cos(math.radians(a + (b - a) * i / n)), r * math.sin(math.radians(a + (b - a) * i / n)))
            for i in range(n + 1)
        ]

    o, i_ = pts(outer, start, end), pts(inner, start, end)
    d = depth / 2
    verts, faces = [], []
    for k in range(n + 1):
        for (u, v), w in ((o[k], -d), (o[k], d), (i_[k], d), (i_[k], -d)):
            verts.append((cx + u, cy + w, cz + v) if plane == "xz" else (cx + u, cy + v, cz + w))
    for k in range(n):
        a, b = 4 * k, 4 * (k + 1)
        for j in range(4):
            faces.append((a + j, a + (j + 1) % 4, b + (j + 1) % 4, b + j))
    faces += [(0, 3, 2, 1), tuple(4 * n + j for j in range(4))]
    return mesh(verts, faces, colour, metal=metal)


def turned(parts, angle, at=(0, 0, 0)):
    """Turn finished parts about the Y axis through `at` (degrees; positive leans the top to +X)."""
    import bpy

    bpy.context.view_layer.update()
    c = Matrix.Translation(Vector(at))
    m = c @ Matrix.Rotation(math.radians(angle), 4, "Y") @ c.inverted()
    for o in parts:
        o.matrix_world = m @ o.matrix_world
    bpy.context.view_layer.update()


def made(fn):
    """Run `fn` and return the objects it created."""
    import bpy

    before = set(bpy.context.scene.collection.objects)
    fn()
    return [o for o in bpy.context.scene.collection.objects if o not in before]


@model("hammer and wrench")
def hammer_and_wrench():
    def hammer():
        cyl(0.014, 0.25, (0, 0, -0.02), WOOD, sides=12, bevel=0.004)
        box((0.085, 0.036, 0.036), (0.005, 0, 0.115), STEEL, bevel=0.005, metal=0.5)
        cyl(0.022, 0.025, (-0.05, 0, 0.115), DSTEEL, axis="x", metal=0.5)
        tube([(0.045, 0, 0.115), (0.07, 0, 0.108), (0.085, 0, 0.09)], [0.015, 0.01, 0.003], DSTEEL)

    def wrench():
        y = 0.018
        box((0.026, 0.012, 0.23), (0, y, -0.015), STEEL, bevel=0.004, metal=0.5)
        ring(0.022, 0.009, 0, 360, 0.012, STEEL, (0, y, -0.135))
        ring(0.046, 0.021, 125, 415, 0.016, STEEL, (0, y, 0.135))

    turned(made(hammer), -45)
    turned(made(wrench), 45)


@model("harp")
def harp():
    g, o = "#f5ae35", "#d98a1c"
    tube([(-0.3, 0, 0), (-0.32, 0, 1.45)], 0.045, g, 10)
    neck = [(-0.32, 0, 1.45), (-0.18, 0, 1.5), (0.0, 0, 1.32), (0.18, 0, 1.25), (0.34, 0, 1.38)]
    tube(neck, 0.05, g, 10)
    tube([(-0.3, 0, 0.05), (0.34, 0, 1.38)], [0.085, 0.045], o, 10)
    box((0.34, 0.2, 0.08), (-0.25, 0, 0.0), g, bevel=0.02)
    for i in range(7):
        x = -0.23 + i * 0.075
        bottom = 0.05 + (x + 0.3) / 0.64 * 1.33
        top = 1.45 if x < -0.2 else (1.42 if x < -0.12 else (1.34 if x < 0.05 else 1.29))
        rod((x, 0, bottom), (x, 0, top), 0.006, "#607d8b", 6)
        ball(0.016, (x, -0.045, top), DSTEEL, sides=8)


@model("headphone")
def headphone():
    tube(arc((0, 0, 0.1), 0.095, 0, 180, n=20), 0.012, "#616161", 10)
    tube(arc((0, 0, 0.102), 0.095, 50, 130, n=10), 0.017, DARK, 10)
    for s in (-1, 1):
        rod((s * 0.095, 0, 0.1), (s * 0.092, 0, 0.045), 0.01, "#616161")
        cyl(0.048, 0.035, (s * 0.092, 0, 0.035), "#616161", axis="x", sides=20, bevel=0.01)
        cyl(0.042, 0.024, (s * 0.067, 0, 0.035), "#2e2e2e", axis="x", sides=20, bevel=0.01)


@model("hook")
def hook():
    pts = [(0, 0, 0.17), (0, 0, 0.14), (0.012, 0, 0.115), (0.038, 0, 0.09), (0.05, 0, 0.055)]
    pts += arc((0, 0, 0.05), 0.05, 0, -190, n=16)
    radii = [0.014] * (len(pts) - 5) + [0.013, 0.011, 0.009, 0.007, 0.004]
    tube(pts, radii, GOLD, 12, metal=0.4)
    torus(0.026, 0.01, (0, 0, 0.195), GOLD, axis="y", metal=0.4)


@model("key")
def key():
    def build():
        ring(0.035, 0.012, 0, 360, 0.012, GOLD, (0, 0, 0.08), metal=0.4)
        box((0.02, 0.01, 0.11), (0, 0, -0.005), GOLD, bevel=0.002, metal=0.4)
        box((0.04, 0.014, 0.012), (0, 0, 0.042), DGOLD, bevel=0.003, metal=0.4)
        extrude(
            [
                (0.008, -0.015),
                (0.028, -0.022),
                (0.018, -0.03),
                (0.028, -0.04),
                (0.018, -0.046),
                (0.026, -0.058),
                (0.008, -0.072),
                (-0.008, -0.058),
                (-0.008, -0.05),
            ],
            0.008,
            GOLD,
            metal=0.4,
        )

    turned(made(build), 45)


@model("keyboard")
def keyboard():
    box((0.44, 0.16, 0.022), (0, 0, 0), "#b0bec5", bevel=0.008)
    rows = [(14, 0.052), (14, 0.024), (13, -0.004), (12, -0.032)]
    for n, y in rows:
        w = 0.41 / n
        for i in range(n):
            box((w * 0.8, 0.022, 0.012), (-0.205 + w * (i + 0.5), y, 0.014), WHITE)
    for x, w in [(-0.18, 0.045), (-0.125, 0.045), (0, 0.19), (0.125, 0.045), (0.18, 0.045)]:
        box((w, 0.018, 0.012), (x, -0.058, 0.014), WHITE, bevel=0.002)


@model("ladder")
def ladder():
    for x in (-0.22, 0.22):
        box((0.06, 0.05, 1.8), (x, 0, 0.9), WOOD, bevel=0.008)
    for i in range(6):
        box((0.4, 0.07, 0.05), (0, 0, 0.17 + i * 0.29), "#e8a862", bevel=0.008)


@model("laptop")
def laptop():
    box((0.34, 0.23, 0.018), (0, 0, 0), "#90a4ae", bevel=0.006)
    for r in range(5):
        for i in range(12):
            box((0.02, 0.018, 0.005), (-0.138 + i * 0.0251, 0.085 - r * 0.024, 0.01), WHITE)
    box((0.09, 0.055, 0.003), (0, -0.072, 0.0095), "#b0d4e3")
    t = math.radians(15)
    up = Vector((0, math.sin(t), math.cos(t)))
    hinge = Vector((0, 0.11, 0.008))
    c = hinge + up * 0.11
    box((0.34, 0.012, 0.225), c, "#90a4ae", bevel=0.004, rot=(-15, 0, 0))
    front = Vector((0, -math.cos(t), math.sin(t)))
    box((0.31, 0.004, 0.195), c + front * 0.007, "#1f4e5f", rot=(-15, 0, 0))


@model("level slider")
def level_slider():
    box((0.11, 0.03, 0.24), (0, 0, 0), "#b8bdc1", bevel=0.012)
    box((0.01, 0.006, 0.2), (0, -0.015, 0), "#212121")
    for i in range(11):
        for x in (-0.028, 0.028):
            box((0.022 if i % 5 else 0.03, 0.004, 0.004), (x, -0.0155, -0.09 + i * 0.018), DARK)
    box((0.014, 0.02, 0.014), (0, -0.022, 0.03), "#555555")
    box((0.064, 0.022, 0.026), (0, -0.037, 0.03), "#1b1b1b", bevel=0.007)
    box((0.05, 0.003, 0.004), (0, -0.049, 0.03), WHITE)


@model("light bulb")
def light_bulb():
    lathe(
        [
            (0, 0.052),
            (0.018, 0.052),
            (0.02, 0.064),
            (0.03, 0.08),
            (0.042, 0.1),
            (0.047, 0.122),
            (0.042, 0.145),
            (0.028, 0.162),
            (0, 0.17),
        ],
        "#ffd600",
    )
    for i in range(5):
        cyl(0.02 if i % 2 == 0 else 0.022, 0.009, (0, 0, 0.012 + i * 0.009), STEEL if i % 2 == 0 else DSTEEL, metal=0.5)
    lathe([(0, -0.004), (0.01, -0.002), (0.018, 0.009), (0, 0.009)], DARK)
    # filament drawn on the front of the glass, following its surface
    prof = [(0.018, 0.052), (0.02, 0.064), (0.03, 0.08), (0.042, 0.1), (0.047, 0.122), (0.042, 0.145), (0.028, 0.162)]

    def on_glass(x, z):
        for (r0, z0), (r1, z1) in itertools.pairwise(prof):
            if z0 <= z <= z1:
                r = r0 + (r1 - r0) * (z - z0) / (z1 - z0)
                return (x, -math.sqrt(max(r * r - x * x, 0)), z)

    def line(pts, r, colour):
        out = []
        for (x0, z0), (x1, z1) in itertools.pairwise(pts):
            out += [on_glass(x0 + (x1 - x0) * k / 4, z0 + (z1 - z0) * k / 4) for k in range(4)]
        tube([*out, on_glass(*pts[-1])], r, colour, 6)

    line(
        [
            (-0.009, 0.058),
            (-0.007, 0.092),
            (-0.015, 0.116),
            (-0.007, 0.128),
            (0, 0.112),
            (0.007, 0.128),
            (0.015, 0.116),
            (0.007, 0.092),
            (0.009, 0.058),
        ],
        0.0024,
        "#fff8e1",
    )


def chain_link(at, angle, colour):
    def build():
        w, h = 0.033, 0.035
        x, y, z = at
        pts = arc((x, y, z + h), w, 0, 180, n=10) + arc((x, y, z - h), w, 180, 360, n=10)
        tube(pts, 0.012, colour, 10, closed=True, metal=0.5)

    turned(made(build), angle, at)


@model("link")
def link():
    # a single chain loop (the meaning: one link of a chain)
    def build():
        pts = arc((0, 0, 0.045), 0.045, 0, 180, n=14) + arc((0, 0, -0.045), 0.045, 180, 360, n=14)
        tube(pts, 0.017, STEEL, 12, closed=True, metal=0.5)

    turned(made(build), 45)


def padlock(x=0.0):
    box((0.11, 0.05, 0.09), (x, 0, 0), "#e3a712", bevel=0.012, metal=0.3)
    box((0.112, 0.052, 0.03), (x, 0, 0.022), "#f4bf1c", bevel=0.006, metal=0.3)
    pts = [(x - 0.033, 0, 0.035), *arc((x, 0, 0.078), 0.033, 180, 0, n=14), (x + 0.033, 0, 0.035)]
    tube(pts, 0.011, STEEL, 12, metal=0.6)
    cyl(0.012, 0.006, (x, -0.026, -0.006), "#4e342e", axis="y")
    extrude([(-0.005, -0.008), (0.005, -0.008), (0.009, -0.03), (-0.009, -0.03)], 0.006, "#4e342e", (x, -0.026, 0))


@model("locked")
def locked():
    padlock()


@model("locked with key")
def locked_with_key():
    padlock()
    # key standing in the keyhole, shaft running back into the lock, bow facing front
    rod((0, -0.02, -0.012), (0, -0.085, -0.012), 0.007, GOLD, metal=0.5)
    for y, h in ((-0.036, 0.014), (-0.048, 0.01)):
        box((0.006, 0.008, h), (0, y, -0.012 - h / 2 - 0.003), GOLD, metal=0.5)
    cyl(0.012, 0.007, (0, -0.064, -0.012), DGOLD, axis="y")
    ring(0.03, 0.012, 0, 360, 0.011, "#ffd54f", (0.025, -0.089, -0.012), metal=0.5)


@model("locked with pen")
def locked_with_pen():
    padlock()

    def pen():
        y = -0.038
        cyl(0.012, 0.13, (0, y, 0.02), "#333333", sides=14)
        cyl(0.0135, 0.012, (0, y, -0.035), GOLD, metal=0.5)
        cyl(0.0135, 0.012, (0, y, 0.085), GOLD, metal=0.5)
        cyl(0.012, 0.022, (0, y, 0.102), "#222222", r2=0.005)
        box((0.006, 0.006, 0.065), (0, y - 0.015, 0.06), GOLD, metal=0.5)
        box((0.006, 0.012, 0.008), (0, y - 0.011, 0.089), GOLD)
        cyl(0.004, 0.025, (0, y, -0.057), DSTEEL, r2=0.012)
        cyl(0.0008, 0.03, (0, y, -0.083), STEEL, r2=0.009, sides=8, metal=0.6)

    turned(made(pen), 40, (-0.01, 0, 0.0))


@model("long drum")
def long_drum():
    lathe([(0, 0), (0.12, 0), (0.11, 0.05), (0.075, 0.16), (0.07, 0.22), (0, 0.22)], "#ef8a22")
    lathe([(0, 0.22), (0.07, 0.22), (0.13, 0.31), (0.165, 0.42), (0.17, 0.52), (0, 0.52)], "#8d5a34")
    cyl(0.175, 0.03, (0, 0, 0.53), "#e8a13c", bevel=0.006)
    cyl(0.165, 0.014, (0, 0, 0.55), "#fff0cf")
    torus(0.074, 0.014, (0, 0, 0.22), "#d9822b")
    n = 14
    for i in range(n):
        a, b, c = (2 * math.pi * (i + k) / n for k in (0, 0.5, 1))

        def top(t):
            return (0.174 * math.cos(t), 0.174 * math.sin(t), 0.52)

        low = (0.14 * math.cos(b), 0.14 * math.sin(b), 0.33)
        tube([top(a), low, top(c)], 0.006, "#3e2723", 5)
    torus(0.14, 0.008, (0, 0, 0.33), "#f2b84b")


def horn(profile, colour, x=0.0, z=0.0):
    """A lathe lying along X (profile z is x)."""
    return lathe(profile, colour, (x, 0, z), 24, (0, 90, 0))


@model("loudspeaker")
def loudspeaker():
    # public-address horn: mouth to the left
    horn([(0, -0.13), (0.145, -0.15), (0.155, -0.13), (0.07, 0.04), (0.05, 0.05), (0, 0.05)], "#e0e0e0")
    horn([(0, -0.155), (0.13, -0.155), (0.135, -0.145), (0, -0.12)], "#90a4ae")
    cyl(0.04, 0.05, (-0.155, 0, 0), WHITE, axis="x", bevel=0.008)
    cyl(0.072, 0.12, (0.095, 0, 0), RED, axis="x", bevel=0.012)
    cyl(0.076, 0.025, (0.07, 0, 0), WHITE, axis="x")
    box((0.045, 0.04, 0.11), (0.1, 0, -0.11), "#c62828", bevel=0.01, rot=(0, -14, 0))
    box((0.014, 0.025, 0.045), (0.07, 0, -0.085), DARK, bevel=0.004)


@model("low battery")
def low_battery():
    cyl(0.055, 0.22, (0, 0, 0), "#9fb1ba", sides=24, bevel=0.008)
    cyl(0.057, 0.012, (0, 0, 0.098), STEEL, sides=24)
    cyl(0.057, 0.012, (0, 0, -0.098), STEEL, sides=24)
    cyl(0.02, 0.018, (0, 0, 0.117), LGREY, metal=0.5, bevel=0.003)
    cyl(0.0565, 0.05, (0, 0, -0.065), RED, sides=24)
    box((0.045, 0.008, 0.012), (0, -0.055, 0.025), WHITE)
    box((0.012, 0.008, 0.045), (0, -0.055, 0.025), WHITE)
    box((0.035, 0.008, 0.01), (0, -0.056, -0.065), WHITE)


@model("magnet")
def magnet():
    ring(0.11, 0.05, 90, 270, 0.045, RED, (0, 0, 0))
    for z in (0.08, -0.08):
        box((0.066, 0.045, 0.06), (0.032, 0, z), RED)
        box((0.045, 0.045, 0.06), (0.087, 0, z), LGREY, metal=0.4)


def magnifier(angle):
    def build():
        torus(0.065, 0.012, (0, 0, 0.07), "#78909c", axis="y", metal=0.5, sides=28)
        cyl(0.062, 0.008, (0, 0, 0.07), "#b3e5fc", axis="y", sides=28)
        tube(arc((0, -0.006, 0.07), 0.043, 100, 165, n=8), 0.004, WHITE, 6)
        cyl(0.012, 0.03, (0, 0, -0.008), STEEL, metal=0.5)
        cyl(0.019, 0.11, (0, 0, -0.07), "#505050", bevel=0.007)

    turned(made(build), angle)


@model("magnifying glass tilted left")
def magnifier_left():
    # as in the picture: lens up-left, handle down to the right
    magnifier(-45)


@model("magnifying glass tilted right")
def magnifier_right():
    magnifier(45)


@model("maracas")
def maracas():
    for s, z in ((-1, 0.025), (1, 0.0)):

        def build(s=s, z=z):
            x = s * 0.062
            rod((x, 0, z - 0.14), (x, 0, z + 0.02), 0.013, "#e8a862")
            ball(0.017, (x, 0, z - 0.14), "#e8a862", sides=10)
            lathe([(0, 0), (0.022, 0.004), (0.045, 0.03), (0.055, 0.06)], "#ef8a22", (x, 0, z))
            lathe([(0.055, 0.06), (0.054, 0.085)], "#fdd835", (x, 0, z))
            lathe([(0.054, 0.085), (0.043, 0.11), (0.022, 0.128), (0, 0.133)], "#7cb342", (x, 0, z))
            for dx in (-0.028, 0.0, 0.028):
                y = -math.sqrt(0.055**2 - dx**2)
                ball(0.011, (x + dx, y, z + 0.072), "#e64a19", scale=(1, 0.4, 1), sides=8)

        turned(made(build), s * 22, (s * 0.062, 0, z))


@model("megaphone")
def megaphone():
    def build():
        horn([(0.105, -0.16), (0.03, 0.15)], RED)
        horn([(0, -0.085), (0.075, -0.158), (0.105, -0.16)], "#2f7585")
        horn([(0, 0.15), (0.03, 0.15)], RED)
        torus(0.107, 0.011, (-0.158, 0, 0), "#b0dde4", axis="x", sides=28)
        cyl(0.036, 0.03, (0.15, 0, 0), "#b0dde4", axis="x")
        cyl(0.018, 0.035, (0.175, 0, 0), "#2f7585", axis="x")
        torus(0.022, 0.007, (0.05, 0, -0.07), "#b0dde4", axis="y")

    turned(made(build), 20)


@model("microphone")
def microphone():
    def build():
        lathe([(0, -0.11), (0.014, -0.11), (0.017, -0.095), (0.026, 0.055), (0, 0.055)], "#505050")
        cyl(0.033, 0.016, (0, 0, 0.058), "#2b2b2b", bevel=0.004)
        ball(0.045, (0, 0, 0.098), "#9e9e9e", sides=14, metal=0.6)
        torus(0.045, 0.004, (0, 0, 0.098), "#616161")
        box((0.012, 0.008, 0.03), (0, -0.022, 0.005), "#111111", bevel=0.002)

    turned(made(build), 45)


@model("microscope")
def microscope():
    b = "#7fa6b8"
    box((0.2, 0.14, 0.028), (0, 0, 0.014), b, bevel=0.01)
    tube([(0.06, 0, 0.02), (0.085, 0, 0.08), (0.085, 0, 0.16), (0.06, 0, 0.21), (0.02, 0, 0.23)], 0.022, b, 12)
    box((0.11, 0.09, 0.012), (-0.02, 0, 0.1), DSTEEL, bevel=0.003)
    box((0.07, 0.03, 0.02), (0.05, 0, 0.095), DSTEEL)
    a, c = Vector((-0.035, 0, 0.17)), Vector((0.045, 0, 0.28))
    d = (c - a).normalized()
    rod(a, c, 0.028, "#e8eaed", 16)
    rod(c - d * 0.005, c + d * 0.04, 0.018, DARK, 14)
    rod(a - d * 0.03, a + d * 0.005, 0.017, DSTEEL, 12)
    rod(a - d * 0.045, a - d * 0.028, 0.01, DARK, 10)
    cyl(0.022, 0.025, (0.085, -0.028, 0.13), DARK, axis="y")


def phone(x=0.0):
    box((0.075, 0.012, 0.155), (x, 0, 0), "#555555", bevel=0.005)
    box((0.066, 0.004, 0.14), (x, -0.0055, 0), "#101010")
    cols = ["#e8b96f", "#fb8c00", "#ff80ab", "#0288d1", "#00bfa5", "#81d4fa"]
    for r in range(6):
        for i in range(4):
            if (r == 4 and i > 1) or r == 5:
                continue
            box((0.011, 0.003, 0.011), (x - 0.0225 + i * 0.015, -0.008, 0.052 - r * 0.017), cols[(r * 4 + i) % 6])
    for i in range(4):
        box((0.011, 0.003, 0.011), (x - 0.0225 + i * 0.015, -0.008, -0.055), cols[(i + 3) % 6])
    box((0.02, 0.003, 0.003), (x, -0.008, 0.064), GREY)


@model("mobile phone")
def mobile_phone():
    phone()


@model("mobile phone with arrow")
def mobile_phone_with_arrow():
    # arrow and phone are two separate pieces, as in the picture
    phone(0.045)
    extrude(
        [
            (-0.07, -0.012),
            (-0.035, -0.012),
            (-0.035, -0.03),
            (-0.002, 0),
            (-0.035, 0.03),
            (-0.035, 0.012),
            (-0.07, 0.012),
        ],
        0.012,
        "#90a4ae",
    )


@model("mouse trap")
def mouse_trap():
    # box trap propped open on a stick, with cheese under it (as pictured)
    w, wd = "#c98650", "#a0663f"

    # crate: open face to the front, tipped back and resting on its rear bottom edge
    def part(size, c, colour):
        t = math.radians(-22)
        pivot = Vector((0, 0.08, 0))
        p = Matrix.Rotation(t, 3, "X") @ (Vector(c) - pivot) + pivot
        box(size, p, colour, bevel=0.003, rot=(-22, 0, 0))
        return p

    part((0.2, 0.17, 0.014), (0, -0.005, 0.163), w)
    part((0.2, 0.17, 0.014), (0, -0.005, 0.007), "#5d4037")
    part((0.014, 0.17, 0.17), (-0.097, -0.005, 0.085), wd)
    part((0.014, 0.17, 0.17), (0.097, -0.005, 0.085), wd)
    part((0.2, 0.014, 0.17), (0, 0.075, 0.085), "#6d4c41")
    t = Matrix.Rotation(math.radians(-22), 3, "X")
    lip = t @ (Vector((-0.07, -0.085, 0.158)) - Vector((0, 0.08, 0))) + Vector((0, 0.08, 0))
    rod((lip.x, lip.y, -0.052), lip, 0.008, GOLD)
    box((0.24, 0.29, 0.014), (0, -0.04, -0.055), "#d7b98e", bevel=0.004)
    # cheese wedge on the board, under the raised mouth
    y0 = -0.13
    v = [
        (-0.01, y0, -0.05),
        (0.065, y0, -0.05),
        (0.065, y0, -0.005),
        (-0.01, y0 + 0.05, -0.05),
        (0.065, y0 + 0.05, -0.05),
        (0.065, y0 + 0.05, -0.005),
    ]
    mesh(v, [(0, 1, 2), (3, 5, 4), (0, 3, 4, 1), (1, 4, 5, 2), (2, 5, 3, 0)], "#ffd54f")
    for x, z in ((0.035, -0.038), (0.054, -0.028), (0.053, -0.045)):
        ball(0.006, (x, y0, z), "#f9a825", sides=8)
    # crate's rear edge rests on a small block so nothing floats
    box((0.2, 0.03, 0.062), (0, 0.08, -0.025), wd)


@model("movie camera")
def movie_camera():
    b = "#555555"
    box((0.2, 0.09, 0.12), (0, 0, 0), b, bevel=0.012)
    for x, r in ((-0.055, 0.058), (0.062, 0.065)):
        cyl(r, 0.035, (x, 0, 0.055 + r), "#444444", axis="y", sides=24, bevel=0.005)
        cyl(r * 0.5, 0.042, (x, 0, 0.055 + r), "#707070", axis="y")
        cyl(r * 0.14, 0.048, (x, 0, 0.055 + r), "#222222", axis="y")
    cyl(0.028, 0.045, (0.115, 0, 0), "#333333", axis="x")
    cyl(0.03, 0.055, (0.155, 0, 0), b, r2=0.055, axis="x", sides=20)
    cyl(0.043, 0.004, (0.183, 0, 0), "#81d4fa", axis="x")
    cyl(0.018, 0.03, (-0.11, 0, 0.01), DARK, axis="x")
    cyl(0.028, 0.02, (-0.132, 0, 0.01), "#333333", axis="x")
    box((0.085, 0.006, 0.04), (-0.025, -0.046, -0.005), "#2b2b2b", bevel=0.002)
    ball(0.008, (0.055, -0.046, 0.008), RED, sides=8)
    ball(0.008, (0.055, -0.046, -0.02), "#43a047", sides=8)
    box((0.06, 0.05, 0.03), (0, 0, -0.07), "#333333")


@model("musical keyboard")
def musical_keyboard():
    box((0.36, 0.2, 0.03), (0, 0, -0.012), STEEL, bevel=0.006)
    for i in range(7):
        box((0.046, 0.175, 0.02), (-0.144 + i * 0.048, -0.008, 0.01), WHITE, bevel=0.003)
    for i in (0, 1, 3, 4, 5):
        box((0.028, 0.105, 0.028), (-0.12 + i * 0.048, 0.027, 0.028), "#151515", bevel=0.003)
    box((0.36, 0.022, 0.045), (0, 0.092, 0.012), "#151515", bevel=0.004)


def note_head(x, z, c):
    ball(0.035, (x, 0, z), c, scale=(1.15, 0.6, 0.8), rot=(0, -20, 0))


NOTE = "#546e7a"


@model("musical note")
def musical_note():
    # beamed pair, as pictured
    for x, z in ((-0.075, 0.0), (0.065, 0.025)):
        note_head(x, z, NOTE)
        box((0.016, 0.022, 0.17), (x + 0.031, 0, z + 0.088), NOTE)
    extrude([(-0.052, 0.145), (0.104, 0.173), (0.104, 0.21), (-0.052, 0.182)], 0.022, NOTE)


@model("musical notes")
def musical_notes():
    # three separate notes (intentionally separate pieces)
    for x, z in ((-0.11, 0.05), (0.0, -0.01), (0.11, 0.035)):
        note_head(x, z, NOTE)
        box((0.012, 0.02, 0.15), (x + 0.033, 0, z + 0.075), NOTE)
        tube(
            [(x + 0.033, 0, z + 0.148), (x + 0.048, 0, z + 0.12), (x + 0.07, 0, z + 0.095), (x + 0.066, 0, z + 0.06)],
            [0.012, 0.012, 0.009, 0.003],
            NOTE,
            8,
        )


@model("muted speaker")
def muted_speaker():
    cyl(0.04, 0.07, (-0.075, 0, 0), DSTEEL, axis="x", bevel=0.008)
    horn([(0.035, -0.045), (0.1, 0.05)], "#78909c")
    horn([(0, 0.02), (0.085, 0.048), (0.1, 0.05)], "#263238")
    torus(0.1, 0.01, (0.05, 0, 0), "#b0cfe0", axis="x", sides=28)
    ball(0.03, (0.025, 0, 0), STEEL, scale=(0.6, 1, 1))
    rod((-0.11, -0.11, 0.12), (0.09, -0.11, -0.12), 0.014, RED)
    # short stay holding the slash to the speaker
    rod((-0.01, -0.11, 0.0), (-0.01, -0.03, 0.0), 0.006, RED)


@model("net with handle")
def net_with_handle():
    R, cx, cz = 0.14, -0.08, 0.1
    blue = "#1e88e5"
    torus(R, 0.012, (cx, 0, cz), STEEL, axis="y", sides=28, metal=0.5)

    # bag bulging backwards
    def pt(a, f):
        return (
            cx + R * math.cos(f * math.pi / 2) * math.cos(a),
            0.17 * math.sin(f * math.pi / 2),
            cz + R * math.cos(f * math.pi / 2) * math.sin(a) - 0.05 * f * f,
        )

    for i in range(14):
        a = 2 * math.pi * i / 14
        tube([pt(a, k / 6) for k in range(7)], 0.0035, blue, 5)
    for f in (0.25, 0.5, 0.75, 0.92):
        tube([pt(2 * math.pi * i / 28, f) for i in range(28)], 0.0035, blue, 5, closed=True)
    d = Vector((1, 0, -1)).normalized()
    s = Vector((cx, 0, cz)) + d * R
    rod(s, s + d * 0.06, 0.016, STEEL, metal=0.5)
    rod(s + d * 0.05, s + d * 0.27, 0.018, WOOD)
    ball(0.019, s + d * 0.27, WOOD, sides=10)


@model("nut and bolt")
def nut_and_bolt():
    def build():
        cyl(0.055, 0.045, (0, 0, 0.11), "#a9d4da", sides=6, bevel=0.005, metal=0.3)
        cyl(0.025, 0.2, (0, 0, -0.005), STEEL, metal=0.5)
        for i in range(11):
            torus(0.025, 0.0045, (0, 0, -0.095 + i * 0.013), DSTEEL, sides=14)
        ring(0.05, 0.026, 0, 360, 0.04, "#a9d4da", (0, 0, -0.035), plane="xy", n=6, metal=0.3)

    turned(made(build), -45)


@model("oil drum")
def oil_drum():
    c, _d = "#2586c4", "#1c6398"
    cyl(0.29, 0.86, (0, 0, 0.43), c, sides=28)
    for z in (0.012, 0.29, 0.57, 0.848):
        torus(0.292, 0.018, (0, 0, z), "#4fb3e0", sides=32)
    cyl(0.27, 0.012, (0, 0, 0.862), "#a8bac4", sides=28, metal=0.4)
    cyl(0.04, 0.025, (0.14, -0.08, 0.875), DSTEEL)
    cyl(0.025, 0.02, (-0.12, 0.1, 0.875), DSTEEL)


@model("old key")
def old_key():
    def build():
        m, z = 0.6, "#8a9ea8"
        # trefoil-like bow of three rings
        for x, h in ((0, 0.12), (-0.025, 0.083), (0.025, 0.083)):
            torus(0.022, 0.008, (x, 0, h), z, axis="y", metal=m)
        cyl(0.012, 0.014, (0, 0, 0.055), DSTEEL, metal=m)
        rod((0, 0, 0.065), (0, 0, -0.1), 0.0085, z, metal=m)
        for h in (0.043, 0.03):
            cyl(0.013, 0.007, (0, 0, h), DSTEEL, metal=m)
        extrude(
            [
                (0.004, -0.05),
                (0.042, -0.05),
                (0.042, -0.064),
                (0.025, -0.064),
                (0.025, -0.074),
                (0.042, -0.074),
                (0.042, -0.092),
                (0.004, -0.092),
            ],
            0.008,
            z,
            metal=m,
        )

    turned(made(build), 45)


@model("optical disk")
def optical_disk():
    ring(0.06, 0.008, 0, 360, 0.003, "#d5dde2", n=36, metal=0.4)
    cols = ["#b2ebf2", "#f8bbd0", "#fff59d", "#b2ebf2", "#f8bbd0", "#fff59d"]
    for s, col in zip((20, 40, 60, 200, 220, 240), cols, strict=False):
        ring(0.057, 0.022, s, s + 20, 0.0046, col, n=4)
    ring(0.022, 0.0075, 0, 360, 0.0055, "#90a4ae", n=36)


@model("pager")
def pager():
    box((0.09, 0.025, 0.058), (0, 0, 0), "#505050", bevel=0.008)
    box((0.07, 0.004, 0.028), (0, -0.0125, 0.008), "#9ccc65", bevel=0.001)
    text("1998", 0.022, 0.002, (0, -0.0152, 0.008), "#263238")
    for i, c in enumerate((RED, "#222222", "#222222", "#7cb342")):
        x = -0.027 + i * 0.018
        box((0.014, 0.006, 0.009), (x, -0.013, -0.017), c, bevel=0.002)
    for x, s in ((-0.009, -1), (0.009, 1)):
        extrude([(s * 0.003, 0), (-s * 0.002, 0.003), (-s * 0.002, -0.003)], 0.001, WHITE, (x, -0.0163, -0.017))


@model("paint palette")
def paint_palette():
    # kidney-shaped wooden board, standing, with a real thumb hole
    n = 48
    outer, inner = [], []
    hx, hz = 0.07, -0.045
    for i in range(n):
        a = 2 * math.pi * i / n
        notch = 1 - 0.28 * math.exp(-((((a - math.radians(325) + math.pi) % (2 * math.pi) - math.pi) / 0.28) ** 2))
        outer.append((0.17 * math.cos(a) * notch, 0.135 * math.sin(a) * notch))
        inner.append((hx + 0.026 * math.cos(a), hz + 0.026 * math.sin(a)))
    verts = [(u, y, v) for y in (-0.008, 0.008) for loop in (outer, inner) for u, v in loop]
    faces = []
    for i in range(n):
        j = (i + 1) % n
        o0, i0, o1, i1 = 0, n, 2 * n, 3 * n
        faces += [
            (o0 + i, o0 + j, i0 + j, i0 + i),
            (o1 + i, i1 + i, i1 + j, o1 + j),
            (o0 + i, o1 + i, o1 + j, o0 + j),
            (i0 + i, i0 + j, i1 + j, i1 + i),
        ]
    mesh(verts, faces, "#d9a066")
    spots = [
        (-0.11, -0.015, RED),
        (-0.09, 0.06, "#fb8c00"),
        (-0.025, 0.09, "#fdd835"),
        (0.055, 0.08, "#43a047"),
        (0.115, 0.035, "#1e88e5"),
        (-0.06, -0.07, "#8e24aa"),
        (0.005, -0.09, WHITE),
    ]
    for x, z, c in spots:
        ball(0.025, (x, -0.008, z), c, scale=(1, 0.4, 0.9), sides=12)


@model("paintbrush")
def paintbrush():
    def build():
        lathe([(0, 0.0), (0.011, 0.0), (0.0095, 0.05), (0.016, 0.14), (0.014, 0.17), (0, 0.19)], "#1976d2")
        cyl(0.0125, 0.05, (0, 0, -0.022), STEEL, metal=0.6)
        torus(0.0128, 0.0025, (0, 0, -0.012), DSTEEL)
        lathe([(0, -0.125), (0.008, -0.11), (0.022, -0.08), (0.017, -0.055), (0.012, -0.045), (0, -0.045)], "#f59b23")
        lathe([(0, -0.128), (0.0085, -0.11), (0.0115, -0.1), (0, -0.098)], "#8d4a1c")

    turned(made(build), 45)
