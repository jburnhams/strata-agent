"""Vehicles, batch 1. Front faces -Y, Z up, metres."""

import math

import bpy
from kit import arc, ball, box, cyl, extrude, lathe, mesh, model, rod, text, torus, tube
from mathutils import Matrix

DARK = "#3a3f44"
TYRE = "#2b2b2e"
GREY = "#9aa3a8"
LIGHT = "#d9dde0"
WHITE = "#f4f5f6"
GLASS = "#9fd8f5"
RED = "#e53228"
YELLOW = "#fdc51f"
ORANGE = "#f25a1d"
BLUE = "#1e7fd6"


# ---------- helpers ----------
def wheel(x, y, r, w, hub=LIGHT, z=None):
    z = r if z is None else z
    cyl(r, w, (x, y, z), TYRE, axis="x", sides=18, bevel=r * 0.12)
    cyl(r * 0.55, w * 1.12, (x, y, z), hub, axis="x", sides=14)
    cyl(r * 0.16, w * 1.25, (x, y, z), DARK, axis="x", sides=8)


def axle(y, half, r, w, hub=LIGHT, z=None):
    wheel(half, y, r, w, hub, z)
    wheel(-half, y, r, w, hub, z)
    cyl(r * 0.12, half * 2, (0, y, r if z is None else z), DARK, axis="x", sides=8)


def side(profile, width, colour, bevel=0.03, x=0.0):
    """A side view [(y, z), ...] given width along X."""
    n = len(profile)
    verts = [(x - width / 2, y, z) for y, z in profile] + [(x + width / 2, y, z) for y, z in profile]
    faces = [list(range(n)), list(range(2 * n - 1, n - 1, -1))]
    faces += [[i, i + n, (i + 1) % n + n, (i + 1) % n] for i in range(n)]
    o = mesh(verts, faces, colour)
    if bevel:
        m = o.modifiers.new("b", "BEVEL")
        m.width, m.segments, m.limit_method = bevel, 2, "ANGLE"
        dg = bpy.context.evaluated_depsgraph_get()
        me = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
        o.modifiers.clear()
        o.data = me
    return o


def loft(sections, colour, sides=16, power=2.0):
    """Sections (y, halfwidth, zlow, zhigh), front first; superellipse cross-section."""
    verts = []
    for y, hw, lo, hi in sections:
        cz, hz = (lo + hi) / 2, (hi - lo) / 2
        for k in range(sides):
            t = 2 * math.pi * k / sides
            c, s = math.cos(t), math.sin(t)
            verts.append(
                (hw * math.copysign(abs(c) ** (2 / power), c), y, cz + hz * math.copysign(abs(s) ** (2 / power), s))
            )
    faces = []
    for i in range(len(sections) - 1):
        a, b = i * sides, (i + 1) * sides
        faces += [[a + k, a + (k + 1) % sides, b + (k + 1) % sides, b + k] for k in range(sides)]
    faces.append(list(range(sides)))
    faces.append([(len(sections) - 1) * sides + k for k in range(sides)][::-1])
    return mesh(verts, faces, colour)


def windows(half, ys, z, w, h, colour=GLASS, frame=None):
    for x in (half, -half):
        for y in ys:
            if frame:
                box((0.03, w * 1.18, h * 1.14), (x, y, z), frame, 0.008)
            box((0.05, w, h), (x, y, z), colour, 0.01)


def snapshot():
    return set(bpy.context.scene.collection.objects)


def move_new(before, matrix):
    bpy.context.view_layer.update()
    for o in set(bpy.context.scene.collection.objects) - before:
        o.data = o.data.copy()
        o.data.transform(matrix @ o.matrix_world)
        o.matrix_world = Matrix()


def pose(at=(0, 0, 0), pitch=0.0, yaw=0.0, pivot=(0, 0, 0)):
    """pitch>0 raises the nose (-Y)."""
    p = Matrix.Translation(pivot)
    return (
        Matrix.Translation(at)
        @ Matrix.Rotation(math.radians(yaw), 4, "Z")
        @ p
        @ Matrix.Rotation(math.radians(-pitch), 4, "X")
        @ p.inverted()
    )


def rails(length, gauge, z=0.0, sleeper="#6d5a48"):
    for x in (gauge / 2, -gauge / 2):
        box((0.09, length, 0.1), (x, 0, z + 0.13), "#7d878e")
    n = int(length / 0.55)
    for i in range(n):
        box((gauge + 0.5, 0.22, 0.1), (0, -length / 2 + (i + 0.5) * length / n, z + 0.05), sleeper)


def wing(root_y, chord, tip_y, tip_chord, x0, x1, z, colour, thick=0.12, dz=0.0):
    for s in (1, -1):
        v = []
        for t in (thick / 2, -thick / 2):
            v += [
                (s * x0, root_y, z + t),
                (s * x1, tip_y, z + dz + t * 0.5),
                (s * x1, tip_y + tip_chord, z + dz + t * 0.5),
                (s * x0, root_y + chord, z + t),
            ]
        mesh(v, [[0, 1, 2, 3], [7, 6, 5, 4], [0, 4, 5, 1], [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0]], colour)


def jet(body=LIGHT, accent="#1565c0", wingc="#1e88c8", gear=True):
    """Airliner, about 8 m long, fuselage axis at z=0."""
    loft(
        [
            (-4.0, 0.08, -0.22, -0.08),
            (-3.7, 0.35, -0.42, 0.22),
            (-3.0, 0.55, -0.55, 0.52),
            (-2.0, 0.6, -0.6, 0.6),
            (1.6, 0.6, -0.6, 0.6),
            (3.0, 0.38, -0.2, 0.55),
            (4.0, 0.1, 0.22, 0.45),
        ],
        body,
    )
    wing(-1.1, 1.8, 1.0, 0.6, 0.4, 4.0, -0.2, wingc, 0.16, 0.35)
    wing(2.7, 1.0, 3.7, 0.45, 0.2, 1.7, 0.3, wingc, 0.1, 0.1)
    side([(2.2, 0.4), (3.5, 2.0), (4.2, 2.0), (3.9, 0.35)], 0.14, accent, 0.03)
    for s in (1, -1):
        cyl(0.33, 1.1, (s * 1.5, -0.45, -0.55), GREY, axis="y", sides=14, bevel=0.05)
        cyl(0.23, 0.04, (s * 1.5, -1.01, -0.55), DARK, axis="y", sides=14)
        box((0.1, 0.6, 0.3), (s * 1.5, -0.3, -0.28), GREY)
    windows(0.585, [-1.9 + 0.38 * i for i in range(10)], 0.1, 0.18, 0.2, "#2f6f95")
    ball(0.4, (0, -3.15, 0.27), "#1d4e6b", scale=(1.05, 0.8, 0.5), sides=14)
    for x in (0.601, -0.601):
        box((0.02, 4.4, 0.12), (x, -0.1, -0.2), accent)
    if gear:
        for x, y in ((0, -2.7), (0.75, 0.2), (-0.75, 0.2)):
            rod((x, y, -0.3), (x, y, -1.05), 0.07, GREY)
            wheel(x, y, 0.27, 0.22, z=-1.05)


def runway(length=10.5):
    box((3.4, length, 0.2), (0, 0, -0.1), "#4b5055")
    for i in range(6):
        box((0.18, 0.9, 0.03), (0, -length / 2 + 0.9 + i * 1.7, 0.012), WHITE)
    for x in (-1.2, -0.75, -0.3, 0.3, 0.75, 1.2):
        box((0.22, 1.0, 0.03), (x, -length / 2 + 0.6, 0.015), WHITE)
    for x in (-1.6, 1.6):
        box((0.08, length, 0.03), (x, 0, 0.012), YELLOW)


# ---------- aircraft ----------
@model("aeroplane")
def aeroplane():
    # classic white propeller-nosed light airliner, high-contrast grey wings
    loft(
        [
            (-3.6, 0.12, -0.12, 0.12),
            (-3.2, 0.45, -0.45, 0.4),
            (-2.2, 0.62, -0.6, 0.62),
            (0.5, 0.62, -0.6, 0.62),
            (2.4, 0.3, -0.15, 0.5),
            (3.7, 0.07, 0.2, 0.38),
        ],
        WHITE,
    )
    wing(-1.2, 1.7, -0.3, 0.9, 0.4, 4.3, -0.15, "#7f909c", 0.16, 0.25)
    wing(2.7, 0.9, 3.1, 0.55, 0.15, 1.7, 0.3, "#7f909c", 0.1)
    side([(2.2, 0.4), (3.2, 1.8), (3.8, 1.8), (3.7, 0.3)], 0.12, WHITE, 0.02)
    cyl(0.14, 0.3, (0, -3.68, 0), DARK, axis="y")
    box((2.0, 0.06, 0.18), (0, -3.77, 0), DARK, 0.02, rot=(0, 30, 0))
    windows(0.6, [-1.5 + 0.45 * i for i in range(5)], 0.15, 0.22, 0.24, BLUE)
    ball(0.45, (0, -2.6, 0.33), "#1d4e6b", scale=(1.05, 0.9, 0.55), sides=14)
    for x, y in ((0, -2.5), (0.8, 0), (-0.8, 0)):
        rod((x * 0.6, y, -0.35), (x, y, -0.95), 0.06, GREY)
        wheel(x, y, 0.22, 0.18, z=-0.95)


@model("airplane arrival")
def airplane_arrival():
    runway()
    b = snapshot()
    jet()
    # nose down towards the runway, main wheels about to touch
    move_new(b, pose((0, -0.2, 1.6), pitch=-5, pivot=(0, 0.2, -1.05)))


@model("airplane departure")
def airplane_departure():
    runway()
    b = snapshot()
    jet("#c9d0d6", "#0d47a1", "#1976d2")
    move_new(b, pose((0, -0.3, 3.0), pitch=22, pivot=(0, 0.2, -1.05)))
    # climbing away: two exhaust trails rising from the runway to the engines
    for x in (1.5, -1.5):
        for i in range(17):
            t = i / 16
            ball(0.18 + 0.3 * t, (x * (1 - 0.3 * t), -0.05 + 4.1 * t, 2.42 - 2.22 * t), WHITE, sides=10)


@model("small airplane")
def small_airplane():
    # high-wing light aircraft with a big propeller, cyan wings
    loft(
        [
            (-2.6, 0.28, -0.3, 0.25),
            (-2.0, 0.48, -0.52, 0.4),
            (-1.2, 0.55, -0.55, 0.7),
            (0.3, 0.52, -0.5, 0.7),
            (1.6, 0.26, -0.2, 0.4),
            (3.0, 0.07, 0.05, 0.25),
        ],
        LIGHT,
        power=3,
    )
    cyan = "#18b7e0"
    wing(-1.15, 1.25, -1.0, 0.9, 0.0, 4.0, 0.74, cyan, 0.16)
    wing(2.3, 0.75, 2.5, 0.5, 0.05, 1.5, 0.18, cyan, 0.09)
    side([(1.9, 0.2), (2.7, 1.3), (3.2, 1.3), (3.05, 0.15)], 0.1, cyan, 0.02)
    for s in (1, -1):
        rod((s * 0.45, -0.6, -0.3), (s * 2.1, -0.6, 0.72), 0.05, GREY)
        rod((s * 0.3, -1.3, -0.4), (s * 0.95, -1.3, -0.95), 0.06, GREY)
        wheel(s * 0.95, -1.3, 0.3, 0.2, z=-0.95)
    rod((0, 2.6, 0.1), (0, 2.7, -0.3), 0.04, GREY)
    wheel(0, 2.7, 0.14, 0.1, z=-0.33)
    windows(0.52, [-0.85, -0.25], 0.28, 0.45, 0.38, "#2f6f95")
    box((0.78, 0.08, 0.38), (0, -1.28, 0.45), "#2f6f95", 0.03, rot=(-30, 0, 0))
    cyl(0.2, 0.35, (0, -2.72, -0.02), GREY, axis="y", r2=0.2)
    cyl(0.01, 0.3, (0, -3.0, -0.02), DARK, axis="y", r2=0.16)
    for a in (20, 140, 260):
        t = math.radians(a)
        ball(
            0.5,
            (0.5 * math.cos(t), -2.92, -0.02 + 0.5 * math.sin(t)),
            DARK,
            scale=(1.1, 0.07, 0.2),
            rot=(0, -a, 0),
            sides=10,
        )


@model("helicopter")
def helicopter():
    loft(
        [
            (-1.9, 0.12, 0.85, 1.15),
            (-1.6, 0.6, 0.6, 1.6),
            (-0.9, 0.82, 0.5, 2.0),
            (0.3, 0.8, 0.5, 2.05),
            (1.0, 0.4, 0.95, 1.85),
            (1.3, 0.2, 1.3, 1.7),
        ],
        YELLOW,
    )
    ball(0.75, (0, -1.15, 1.42), "#5ec4ee", scale=(1.02, 0.95, 0.72), sides=18)
    tube([(0, 0.9, 1.5), (0, 3.6, 1.75)], [0.28, 0.1], YELLOW, 10)
    side([(3.2, 1.7), (3.75, 2.55), (4.05, 2.55), (3.85, 1.3), (3.55, 1.3)], 0.1, ORANGE, 0.02)
    box((1.2, 0.4, 0.07), (0, 2.9, 1.7), ORANGE, 0.02)
    cyl(0.07, 0.3, (0.12, 3.7, 1.8), DARK, axis="x")
    for a in (0, 90):
        box((0.04, 0.12, 1.3), (0.24, 3.7, 1.8), DARK, 0.01, rot=(a + 25, 0, 0))
    cyl(0.12, 0.6, (0, -0.1, 2.25), DARK)
    cyl(0.22, 0.15, (0, -0.1, 2.5), GREY)
    for a in (25, 115):
        box((6.4, 0.24, 0.05), (0, -0.1, 2.53), "#565d63", 0.01, rot=(0, 0, a))
    for s in (1, -1):
        tube([(s * 0.85, -1.75, 0.3), (s * 0.85, -1.45, 0.07), (s * 0.85, 1.0, 0.07)], 0.07, "#e89b10")
        for y in (-0.8, 0.5):
            rod((s * 0.45, y, 0.75), (s * 0.85, y, 0.07), 0.055, "#e89b10")
        box((0.04, 0.6, 0.5), (s * 0.81, -0.2, 1.4), "#2f6f95", 0.01)


@model("flying saucer")
def flying_saucer():
    lathe([(0, 0.0), (0.9, 0.05), (2.3, 0.5), (2.5, 0.65), (2.3, 0.78), (1.1, 1.15), (0, 1.2)], "#8f9ba3", sides=32)
    torus(2.45, 0.09, (0, 0, 0.65), "#5d6970", sides=32)
    lathe([(1.0, 1.1), (0.95, 1.55), (0.7, 1.9), (0.35, 2.08), (0, 2.13)], "#4fd9c4", sides=24)
    torus(1.02, 0.09, (0, 0, 1.15), "#5d6970")
    for i in range(10):
        t = 2 * math.pi * i / 10
        ball(0.17, (1.85 * math.cos(t), 1.85 * math.sin(t), 0.93), "#6ff5ee", sides=10)
    lathe([(0, -0.75), (0.95, -0.75), (0.45, 0.08), (0, 0.08)], "#b8fbf7", sides=24)


@model("rocket")
def rocket():
    b = snapshot()
    lathe([(0, 0), (0.55, 0), (0.78, 0.7), (0.85, 1.6), (0.78, 2.5), (0.6, 3.1)], "#cfd9df", sides=24)
    lathe([(0.6, 3.1), (0.38, 3.6), (0.15, 3.95), (0, 4.05)], RED, sides=24)
    torus(0.61, 0.07, (0, 0, 3.1), "#18a9e0")
    torus(0.7, 0.08, (0, 0, 0.42), "#18a9e0")
    torus(0.4, 0.09, (0, -0.8, 2.25), DARK, axis="y")
    cyl(0.36, 0.14, (0, -0.8, 2.25), GLASS, axis="y")
    for a in (0, 120, 240):
        s = snapshot()
        side([(0.6, 1.4), (1.45, 0.45), (1.5, -0.45), (1.0, -0.1), (0.5, 0.1)], 0.16, RED, 0.04)
        move_new(s, Matrix.Rotation(math.radians(a), 4, "Z"))
    lathe([(0, -1.5), (0.3, -0.95), (0.55, -0.4), (0.4, 0.05), (0, 0.05)], ORANGE, sides=12)
    lathe([(0, -1.0), (0.25, -0.45), (0.2, 0.0), (0, 0.0)], YELLOW, at=(0, -0.3, 0), sides=10)
    move_new(b, Matrix.Rotation(math.radians(28), 4, "Y"))


@model("parachute")
def parachute():
    cols = ["#ff7d74", "#f0379c", "#2196f3", "#4fd9a0", "#13bfae", "#f5a623"]
    n, R = len(cols), 2.0

    def pt(a, e):
        return (R * math.cos(e) * math.cos(a), 0.75 * R * math.cos(e) * math.sin(a), 3.0 + R * 0.75 * math.sin(e))

    for i, c in enumerate(cols):
        for half in (0, 1):
            v, f, m, k = [], [], 6, 5
            a0 = 2 * math.pi * i / n + half * math.pi / n
            for r in range(k):
                e = math.radians(12 + r * 77 / (k - 1))
                for j in range(m):
                    a = a0 + (math.pi / n) * j / (m - 1)
                    v.append(pt(a, e))
            for r in range(k - 1):
                for j in range(m - 1):
                    q = r * m + j
                    f.append([q, q + 1, q + m + 1, q + m])
            mesh(v, f, c)
    cyl(0.09, 0.06, pt(0, math.radians(89.5)), DARK)
    ball(0.2, (0, 0, 4.5), WHITE, scale=(1, 0.75, 0.3))
    for i in range(n):
        rod(
            pt(2 * math.pi * i / n, math.radians(12)),
            (0.16 if math.cos(2 * math.pi * i / n) > 0 else -0.16, 0, 0.95),
            0.015,
            DARK,
            6,
        )
    # the person
    box((0.42, 0.25, 0.55), (0, 0, 0.7), RED, 0.08)
    ball(0.19, (0, 0, 1.15), "#f1c08e")
    ball(0.2, (0, 0.02, 1.22), BLUE, scale=(1, 1, 0.75))
    for s in (1, -1):
        rod((s * 0.12, 0, 0.5), (s * 0.18, -0.05, -0.05), 0.09, DARK)
        box((0.16, 0.28, 0.12), (s * 0.18, -0.1, -0.07), TYRE, 0.04)
        rod((s * 0.18, 0, 0.9), (s * 0.34, 0, 1.05), 0.07, RED)
        rod((s * 0.34, 0, 1.05), (s * 0.16, 0, 0.95), 0.05, RED)


# ---------- road ----------
@model("ambulance")
def ambulance():
    side([(-2.6, 0.45), (-2.55, 1.15), (-1.95, 1.35), (-1.45, 2.1), (-0.6, 2.1), (-0.6, 0.45)], 2.0, WHITE, 0.08)
    box((2.1, 3.2, 2.1), (0, 1.0, 1.5), WHITE, 0.12)
    box((2.14, 5.2, 0.28), (0, 0, 1.05), RED)
    box((2.0, 5.3, 0.2), (0, 0, 0.55), DARK, 0.05)
    side([(-1.9, 1.38), (-1.47, 2.0), (-0.8, 2.0), (-0.8, 1.38)], 2.04, GLASS, 0)
    box((1.7, 0.06, 0.75), (0, -1.72, 1.72), GLASS, 0.02, rot=(-33.7, 0, 0))
    for x in (1.06, -1.06):
        for a in (0, 60, 120):
            box((0.05, 0.22, 0.85), (x, 1.0, 1.9), BLUE, rot=(a, 0, 0))
    for a in (90, 30, -30):
        box((0.85, 0.05, 0.22), (0, 2.6, 1.9), BLUE, rot=(0, a, 0))
    box((1.5, 0.35, 0.12), (0, -1.0, 2.14), DARK)
    box((0.6, 0.3, 0.24), (-0.42, -1.0, 2.3), RED, 0.07)
    box((0.6, 0.3, 0.24), (0.42, -1.0, 2.3), BLUE, 0.07)
    for x in (0.7, -0.7):
        box((0.35, 0.08, 0.2), (x, -2.58, 0.85), YELLOW, 0.03)
    for y in (-1.7, 1.7):
        axle(y, 0.98, 0.48, 0.32)


def truck_cab(y0, colour, stripe=None, half=1.1, height=2.6, base=0.7):
    """Flat-fronted lorry cab from y0 (front) to y0+1.8."""
    side(
        [(y0, base), (y0, base + 0.9), (y0 + 0.25, height), (y0 + 1.8, height), (y0 + 1.8, base)],
        half * 2,
        colour,
        0.12,
    )
    box((half * 1.8, 0.06, 0.75), (0, y0 + 0.13, base + 1.33), GLASS, 0.02, rot=(-11.5, 0, 0))
    windows(half, [y0 + 0.85], base + 1.33, 0.85, 0.65)
    box((half * 2.05, 0.2, 0.3), (0, y0 + 0.05, base), DARK, 0.05)
    for x in (0.7 * half, -0.7 * half):
        box((0.32, 0.08, 0.18), (x, y0 - 0.01, base + 0.45), YELLOW, 0.02)
    box((half * 1.0, 0.06, 0.22), (0, y0, base + 0.45), LIGHT)
    if stripe:
        box((half * 2.03, 1.82, 0.22), (0, y0 + 0.9, base + 0.7), stripe)


@model("articulated lorry")
def articulated_lorry():
    # tractor and trailer bent at the fifth wheel
    b = snapshot()
    truck_cab(-2.6, "#d81e1e", DARK, 1.15, 3.2, 0.75)
    box((0.9, 3.2, 0.25), (0, -0.4, 0.75), DARK, 0.04)
    axle(-1.9, 1.08, 0.52, 0.36)
    axle(0.3, 1.08, 0.52, 0.45)
    cyl(0.45, 0.2, (0, 0.3, 1.0), GREY)
    move_new(
        b,
        Matrix.Translation((0, 0.3, 0)) @ Matrix.Rotation(math.radians(-24), 4, "Z") @ Matrix.Translation((0, -0.3, 0)),
    )
    box((2.4, 7.4, 2.4), (0, 3.4, 2.4), LIGHT, 0.06)
    box((2.46, 7.45, 0.18), (0, 3.4, 3.52), "#5c9a2e")
    box((2.46, 7.45, 0.18), (0, 3.4, 1.27), "#5c9a2e")
    for x in (1.21, -1.21):
        for i in range(13):
            box((0.04, 0.13, 2.05), (x, 0.1 + i * 0.55, 2.4), GREY)
    box((1.6, 6.5, 0.22), (0, 3.7, 1.1), DARK)
    for y in (5.0, 6.2):
        axle(y, 1.08, 0.52, 0.45)
    for x in (0.8, -0.8):
        box((0.15, 0.15, 0.9), (x, 1.9, 0.75), GREY)


@model("delivery truck")
def delivery_truck():
    truck_cab(-2.7, WHITE, RED, 1.0, 2.4, 0.6)
    box((1.3, 4.8, 0.25), (0, 0.2, 0.7), DARK)
    box((2.3, 3.4, 2.3), (0, 0.9, 1.97), "#f0a033", 0.08)
    for x in (1.16, -1.16):
        for i in range(7):
            box((0.04, 0.11, 1.95), (x, -0.45 + i * 0.45, 1.97), "#c96d17")
    for z in (0.88, 3.06):
        box((2.36, 3.46, 0.16), (0, 0.9, z), "#c96d17", 0.02)
    for y in (-1.9, 1.7):
        axle(y, 1.0, 0.52, 0.34)


@model("lorry")
def lorry():
    # long rigid three-axle goods lorry: blue cab, open flatbed loaded with cargo
    truck_cab(-3.4, BLUE, None, 1.15, 2.9, 0.7)
    box((1.3, 6.2, 0.45), (0, 0.3, 0.76), DARK)
    box((2.4, 4.9, 0.22), (0, 1.0, 1.15), "#6d747a", 0.03)
    for x in (1.16, -1.16):
        box((0.1, 4.9, 0.55), (x, 1.0, 1.5), "#47525b", 0.02)
    for y in (-1.45, 3.4):
        box((2.4, 0.12, 0.9 if y < 0 else 0.55), (0, y, 1.68 if y < 0 else 1.5), "#47525b", 0.02)
    crates = [
        ((-0.55, -0.7), 1.25, "#b98246"),
        ((0.55, -0.55), 1.0, "#d19a58"),
        ((-0.45, 0.8), 1.05, "#d19a58"),
        ((0.55, 0.85), 1.35, "#b98246"),
        ((0, 2.3), 1.1, "#c78d4e"),
    ]
    for (x, y), h, c in crates:
        w = 1.9 if x == 0 else 1.02
        box((w, 1.2, h), (x, y, 1.25 + h / 2), c, 0.04)
        box((w + 0.03, 0.16, h + 0.03), (x, y, 1.25 + h / 2), "#7a5230")
    for y in (-2.6, 1.6, 2.8):
        axle(y, 1.08, 0.55, 0.38)


@model("pickup truck")
def pickup_truck():
    side(
        [(-2.6, 0.55), (-2.6, 1.15), (-2.35, 1.3), (-1.3, 1.35), (-0.9, 2.15), (0.45, 2.15), (0.5, 0.55)],
        1.9,
        "#ee3b22",
        0.1,
    )
    box((1.9, 2.2, 0.2), (0, 1.5, 0.65), "#ee3b22", 0.04)
    for x in (0.89, -0.89):
        box((0.13, 2.2, 0.75), (x, 1.5, 1.0), "#ee3b22", 0.04)
    box((1.9, 0.13, 0.75), (0, 2.55, 1.0), "#ee3b22", 0.04)
    side([(-1.17, 1.42), (-0.85, 2.03), (0.25, 2.03), (0.25, 1.42)], 1.93, GLASS, 0)
    box((0.04, 0.1, 0.65), (0, -0.3, 1.72), "#ee3b22")
    for x in (0.97, -0.97):
        box((0.03, 0.1, 0.62), (x, -0.3, 1.72), "#ee3b22")
    box((1.65, 0.05, 0.8), (0, -1.11, 1.74), GLASS, 0.02, rot=(-26.5, 0, 0))
    box((1.98, 0.2, 0.3), (0, -2.6, 0.65), LIGHT, 0.06)
    box((1.98, 0.2, 0.3), (0, 2.65, 0.65), LIGHT, 0.06)
    box((0.9, 0.06, 0.3), (0, -2.61, 1.0), DARK)
    for x in (0.7, -0.7):
        box((0.32, 0.08, 0.22), (x, -2.6, 1.05), YELLOW, 0.03)
    for y in (-1.75, 1.6):
        axle(y, 0.95, 0.5, 0.34)


@model("minibus")
def minibus():
    side([(-2.5, 0.45), (-2.5, 1.15), (-1.9, 1.4), (-1.35, 2.35), (2.45, 2.35), (2.5, 0.45)], 2.0, "#eceff1", 0.14)
    box((2.04, 4.9, 0.3), (0, 0, 0.6), "#7e878d", 0.05)
    box((1.75, 0.05, 0.95), (0, -1.65, 1.87), "#2f6f95", 0.02, rot=(-30, 0, 0))
    side([(-1.72, 1.45), (-1.3, 2.15), (-0.75, 2.15), (-0.75, 1.45)], 2.04, "#4f9fcb", 0)
    windows(1.0, [-0.1, 0.9, 1.9], 1.8, 0.88, 0.7, "#4f9fcb", DARK)
    for x in (0.72, -0.72):
        box((0.3, 0.08, 0.2), (x, -2.5, 0.95), YELLOW, 0.03)
        box((0.16, 0.08, 0.4), (x * 1.2, 2.5, 1.1), RED, 0.02)
    box((0.8, 0.06, 0.25), (0, -2.51, 0.9), DARK)
    for y in (-1.65, 1.6):
        axle(y, 0.98, 0.45, 0.3)


@model("bus")
def bus():
    box((2.5, 7.6, 2.7), (0, 0, 1.95), "#f7b500", 0.22)
    box((2.54, 7.64, 1.15), (0, 0, 2.35), "#f3e3b4", 0.05)
    windows(1.26, [-2.85 + 1.14 * i for i in range(6)], 2.35, 0.95, 0.92, "#4f9fcb")
    box((2.2, 0.08, 1.45), (0, -3.82, 2.2), GLASS, 0.03)
    box((0.07, 0.1, 1.45), (0, -3.83, 2.2), DARK)
    box((1.4, 0.1, 0.35), (0, -3.8, 3.05), DARK, 0.03)
    box((2.1, 0.08, 0.7), (0, 3.82, 2.45), GLASS, 0.02)
    box((2.55, 7.65, 0.25), (0, 0, 0.75), DARK, 0.05)
    box((1.3, 0.08, 0.3), (0, -3.81, 1.0), DARK)
    for x in (0.9, -0.9):
        box((0.4, 0.1, 0.22), (x, -3.82, 1.2), WHITE, 0.04)
        box((0.14, 0.25, 0.55), (x * 1.58, -3.6, 2.35), DARK, 0.04)
        rod((x * 1.33, -3.7, 2.7), (x * 1.58, -3.6, 2.55), 0.04, DARK)
    for y in (-2.5, 2.4):
        axle(y, 1.18, 0.58, 0.4)


@model("trolleybus")
def trolleybus():
    box((2.4, 7.2, 2.4), (0, 0, 1.75), "#d8dde1", 0.35)
    box((2.45, 7.25, 0.95), (0, 0, 1.0), "#2196f3", 0.08)
    windows(1.2, [-2.55 + 1.02 * i for i in range(6)], 2.1, 0.86, 0.9, "#4f9fcb", DARK)
    box((2.0, 0.08, 1.2), (0, -3.6, 2.05), GLASS, 0.03)
    for x in (0.8, -0.8):
        box((0.35, 0.1, 0.22), (x, -3.62, 1.0), YELLOW, 0.04)
    for y in (-2.3, 2.3):
        axle(y, 1.14, 0.55, 0.38)
    box((1.2, 2.2, 0.22), (0, 0.6, 3.0), GREY, 0.08)
    for x in (0.35, -0.35):
        rod((x, 1.2, 3.05), (x, 3.6, 4.6), 0.055, DARK)
        rod((x, -3.8, 4.65), (x, 4.8, 4.65), 0.035, "#4e575d")
        ball(0.11, (x, 3.6, 4.6), DARK)
    rod((-0.4, -3.7, 4.65), (0.4, -3.7, 4.65), 0.03, DARK)


@model("fire engine")
def fire_engine():
    truck_cab(-3.3, RED, WHITE, 1.15, 2.8, 0.65)
    box((2.3, 4.8, 1.55), (0, 0.9, 1.55), RED, 0.08)
    box((2.34, 4.82, 0.2), (0, 0.9, 1.35), WHITE)
    for x in (1.16, -1.16):
        for y in (0.0, 1.0):
            box((0.05, 0.85, 0.65), (x, y - 0.2, 1.9), LIGHT, 0.02)
        torus(0.38, 0.09, (x, 1.9, 1.85), YELLOW, axis="x")
        cyl(0.14, 0.1, (x, 1.9, 1.85), DARK, axis="x")
    b = snapshot()
    for x in (0.55, -0.55):
        box((0.12, 5.6, 0.16), (x, 0, 0), LIGHT, 0.02)
        box((0.09, 5.6, 0.1), (x, 0, 0.42), LIGHT, 0.02)
        for i in range(8):
            rod((x, -2.6 + i * 0.74, 0), (x, -2.25 + i * 0.74, 0.42), 0.035, GREY, 6)
    for i in range(15):
        rod((-0.55, -2.7 + i * 0.385, 0), (0.55, -2.7 + i * 0.385, 0), 0.04, GREY, 6)
    move_new(b, pose((0, 0.4, 2.92), pitch=4))
    box((0.8, 0.8, 0.55), (0, 2.5, 2.5), DARK, 0.06)
    for x in (0.6, -0.6):
        box((0.45, 0.35, 0.25), (x, -2.6, 2.9), "#ff6f61", 0.08)
    for y in (-2.4, 1.6, 2.7):
        axle(y, 1.1, 0.55, 0.38)


@model("auto rickshaw")
def auto_rickshaw():
    green = "#1f9d46"
    side([(-0.55, 0.3), (-0.55, 0.45), (1.3, 0.45), (1.3, 0.3)], 1.3, DARK, 0.02)
    box((1.36, 0.75, 0.65), (0, 0.95, 0.72), green, 0.1)
    for x in (0.64, -0.64):
        box((0.09, 0.9, 0.35), (x, 0.3, 0.57), green, 0.03)
    loft([(-1.2, 0.1, 0.5, 0.75), (-0.95, 0.42, 0.42, 1.0), (-0.6, 0.66, 0.35, 1.05)], green, power=3)
    box((1.45, 2.05, 0.26), (0, 0.3, 1.78), YELLOW, 0.11)
    box((1.36, 0.12, 0.75), (0, 1.27, 1.35), YELLOW, 0.04)
    for x in (0.64, -0.64):
        rod((x, -0.6, 1.0), (x, -0.55, 1.75), 0.045, DARK)
        rod((x, 0.55, 0.55), (x, 0.55, 1.75), 0.045, YELLOW)
        box((0.07, 0.35, 0.75), (x, 1.12, 1.38), YELLOW, 0.02)
    box((1.22, 0.04, 0.68), (0, -0.58, 1.36), GLASS, 0.01, rot=(-4, 0, 0))
    box((1.2, 0.35, 0.18), (0, 0.65, 0.86), "#5d4037", 0.06)
    box((0.4, 0.35, 0.16), (0, -0.2, 0.75), "#5d4037", 0.05)
    box((0.2, 0.2, 0.3), (0, -0.2, 0.55), DARK)
    rod((0, -0.75, 0.9), (0, -0.45, 1.12), 0.035, DARK)
    rod((-0.25, -0.45, 1.12), (0.25, -0.45, 1.12), 0.035, DARK)
    ball(0.11, (0, -1.11, 0.73), WHITE, scale=(1, 0.6, 1))
    wheel(0, -1.0, 0.3, 0.18)
    box((0.3, 0.55, 0.1), (0, -1.0, 0.63), green, 0.04)
    rod((0, -1.0, 0.3), (0, -0.95, 0.65), 0.05, DARK)
    axle(0.95, 0.68, 0.32, 0.2)


@model("bicycle")
def bicycle():
    teal = "#3f98a6"
    R = 0.34
    for y in (-0.55, 0.55):
        torus(R, 0.028, (0, y, R + 0.03), TYRE, axis="x", sides=32)
        torus(R - 0.035, 0.012, (0, y, R + 0.03), LIGHT, axis="x", sides=32)
        cyl(0.04, 0.12, (0, y, R + 0.03), GREY, axis="x")
        for i in range(6):
            a = math.pi * i / 6
            d = (R - 0.03) * math.cos(a), (R - 0.03) * math.sin(a)
            rod((0, y - d[0], R + 0.03 - d[1]), (0, y + d[0], R + 0.03 + d[1]), 0.004, GREY, 6)
    front, rear = (0, -0.55, R + 0.03), (0, 0.55, R + 0.03)
    bb, seat, head, neck = (0, 0.08, 0.33), (0, 0.22, 0.82), (0, -0.33, 0.82), (0, -0.37, 0.69)
    for a, b in ((bb, seat), (bb, neck), (seat, head), (head, neck)):
        rod(a, b, 0.028, teal)
    for x in (0.045, -0.045):
        for a, b in ((rear, bb), (rear, (0, 0.2, 0.77))):
            rod((x, a[1], a[2]), (0, b[1], b[2]), 0.018, teal)
        rod((x, front[1], front[2]), (0, neck[1], neck[2]), 0.02, teal)
    rod(seat, (0, 0.26, 0.93), 0.018, GREY)
    loft([(0.14, 0.02, 0.92, 0.96), (0.25, 0.05, 0.91, 0.975), (0.38, 0.085, 0.91, 0.97)], TYRE, sides=10)
    rod(head, (0, -0.31, 0.97), 0.02, GREY)
    rod((-0.28, -0.31, 0.97), (0.28, -0.31, 0.97), 0.018, GREY)
    for x in (0.25, -0.25):
        rod((x - 0.05, -0.31, 0.97), (x + 0.05, -0.31, 0.97), 0.028, TYRE)
    torus(0.09, 0.014, (0.05, 0.08, 0.33), GREY, axis="x")
    cyl(0.045, 0.14, bb, DARK, axis="x")
    for s in (1, -1):
        p = (s * 0.09, 0.08 - s * 0.11, 0.33 - s * 0.1)
        rod((s * 0.07, bb[1], bb[2]), (s * 0.07, p[1], p[2]), 0.015, DARK)
        box((0.11, 0.07, 0.03), (s * 0.13, p[1], p[2]), TYRE, 0.008)


@model("kick scooter")
def kick_scooter():
    blue = "#1976d2"
    box((0.2, 0.68, 0.055), (0, 0.04, 0.14), blue, 0.02)
    box((0.15, 0.5, 0.015), (0, 0.06, 0.172), DARK)
    tube([(0, -0.29, 0.14), (0, -0.38, 0.24), (0, -0.41, 0.3)], 0.035, blue)
    rod((0, -0.41, 0.28), (0, -0.33, 1.0), 0.028, blue)
    rod((0, -0.475, 0.11), (0, -0.405, 0.32), 0.035, GREY)
    rod((0, -0.33, 0.98), (0, -0.325, 1.05), 0.032, GREY)
    rod((-0.24, -0.325, 1.05), (0.24, -0.325, 1.05), 0.022, GREY)
    for x in (0.2, -0.2):
        rod((x - 0.07, -0.325, 1.05), (x + 0.07, -0.325, 1.05), 0.033, TYRE)
    wheel(0, -0.475, 0.11, 0.055, GREY)
    wheel(0, 0.48, 0.11, 0.055, GREY)
    for x in (0.05, -0.05):
        rod((x, 0.34, 0.14), (x, 0.48, 0.11), 0.018, blue)
    tube(arc((0, 0.48, 0.11), 0.14, 35, 140, "yz", 8), 0.022, GREY)
    rod((0, 0.35, 0.15), (0, 0.38, 0.2), 0.025, GREY)


@model("motor scooter")
def motor_scooter():
    y_ = "#fdb515"
    wheel(0, -0.68, 0.26, 0.15)
    wheel(0, 0.62, 0.26, 0.17)
    # rear body, floorboard, leg shield
    loft(
        [(0.02, 0.12, 0.3, 0.62), (0.2, 0.24, 0.3, 0.82), (0.7, 0.25, 0.42, 0.84), (0.98, 0.08, 0.55, 0.72)],
        y_,
        power=2.6,
    )
    box((0.36, 0.6, 0.09), (0, -0.15, 0.29), y_, 0.03)
    box((0.3, 0.45, 0.04), (0, -0.14, 0.345), DARK)
    side([(-0.55, 0.26), (-0.68, 0.95), (-0.58, 1.0), (-0.4, 0.3)], 0.4, y_, 0.05)
    loft(
        [(-0.98, 0.04, 0.52, 0.58), (-0.82, 0.13, 0.52, 0.66), (-0.55, 0.12, 0.52, 0.66), (-0.42, 0.05, 0.5, 0.56)], y_
    )
    for x in (0.1, -0.1):
        rod((x, -0.68, 0.26), (x * 0.6, -0.63, 0.75), 0.028, GREY)
    rod((0, -0.64, 0.95), (0, -0.62, 1.12), 0.05, y_)
    ball(0.13, (0, -0.63, 1.12), y_, scale=(1.1, 0.9, 0.85))
    ball(0.065, (0, -0.74, 1.12), WHITE)
    rod((-0.33, -0.6, 1.13), (0.33, -0.6, 1.13), 0.022, DARK)
    for x in (0.3, -0.3):
        rod((x - 0.05, -0.6, 1.13), (x + 0.05, -0.6, 1.13), 0.035, TYRE)
        rod((x * 0.75, -0.6, 1.13), (x * 0.95, -0.58, 1.3), 0.01, DARK)
        ball(0.045, (x * 0.95, -0.58, 1.31), GREY, scale=(1, 0.4, 0.8))
    box((0.3, 0.68, 0.11), (0, 0.45, 0.88), TYRE, 0.05)
    box((0.14, 0.06, 0.09), (0, 0.96, 0.67), RED, 0.02)
    rod((0.13, 0.15, 0.3), (0.16, 0.85, 0.3), 0.055, GREY)


@model("motorcycle")
def motorcycle():
    r = "#e3262b"
    for y in (-0.75, 0.72):
        wheel(0, y, 0.34, 0.15, GREY)
    for x in (0.11, -0.11):
        rod((x, -0.75, 0.34), (x * 0.8, -0.45, 0.98), 0.035, LIGHT)
        rod((x, 0.72, 0.34), (x * 0.7, 0.15, 0.45), 0.04, DARK)
    box((0.3, 0.55, 0.34), (0, -0.02, 0.45), DARK, 0.08)
    cyl(0.15, 0.36, (0, 0.05, 0.42), GREY, axis="x")
    # faired nose, tank, rising tail
    side(
        [(-0.95, 0.78), (-0.7, 1.05), (-0.42, 0.98), (-0.15, 0.6), (-0.3, 0.32), (-0.55, 0.55), (-0.9, 0.68)],
        0.36,
        r,
        0.06,
    )
    loft([(-0.48, 0.12, 0.7, 0.92), (-0.25, 0.2, 0.62, 1.05), (0.05, 0.18, 0.62, 0.98), (0.18, 0.11, 0.66, 0.8)], r)
    box((0.22, 0.5, 0.1), (0, 0.35, 0.78), TYRE, 0.04)
    side([(0.3, 0.64), (0.55, 0.82), (1.08, 1.02), (0.92, 0.8), (0.55, 0.65)], 0.24, r, 0.04)
    side([(-0.72, 1.03), (-0.55, 1.25), (-0.46, 0.98)], 0.26, "#35505e", 0.02)
    rod((-0.32, -0.45, 1.0), (0.32, -0.45, 1.0), 0.025, DARK)
    box((0.22, 0.06, 0.09), (0, -0.95, 0.8), WHITE, 0.025, rot=(-35, 0, 0))
    tube([(0.16, -0.2, 0.3), (0.19, 0.3, 0.3)], 0.04, GREY)
    tube([(0.19, 0.3, 0.3), (0.2, 0.95, 0.5)], 0.08, LIGHT, 10)
    for x in (0.19, -0.19):
        side([(-0.35, 0.42), (-0.05, 0.72), (0.05, 0.4)], 0.04, r, 0, x)
    box((0.14, 0.34, 0.05), (0, -0.75, 0.72), r, 0.02)


@model("manual wheelchair")
def manual_wheelchair():
    red = "#e53935"
    for s in (1, -1):
        x = s * 0.33
        torus(0.31, 0.03, (x, 0.14, 0.34), "#616e75", axis="x", sides=32)
        torus(0.265, 0.012, (s * 0.39, 0.14, 0.34), LIGHT, axis="x", sides=32)
        for i in range(6):
            a = math.pi * i / 6
            c, d = 0.3 * math.cos(a), 0.3 * math.sin(a)
            rod((x, 0.14 - c, 0.34 - d), (x, 0.14 + c, 0.34 + d), 0.006, GREY, 6)
        for a in (0, 90, 180, 270):
            t = math.radians(a + 45)
            rod(
                (x, 0.14 + 0.27 * math.cos(t), 0.34 + 0.27 * math.sin(t)),
                (s * 0.39, 0.14 + 0.265 * math.cos(t), 0.34 + 0.265 * math.sin(t)),
                0.008,
                GREY,
                6,
            )
        cyl(0.045, 0.12, (x, 0.14, 0.34), DARK, axis="x")
        xi = s * 0.24
        tube(
            [(xi, 0.36, 1.02), (xi, 0.26, 0.94), (xi, 0.2, 0.5), (xi, -0.26, 0.5), (xi, -0.36, 0.17), (xi, -0.5, 0.15)],
            0.022,
            red,
        )
        tube([(xi, 0.2, 0.5), (xi, 0.14, 0.34), (xi, -0.29, 0.4)], 0.02, red)
        rod((xi, 0.36, 1.02), (xi, 0.46, 1.03), 0.03, TYRE)
        box((0.06, 0.34, 0.045), (s * 0.26, 0.02, 0.69), TYRE, 0.015)
        rod((xi, -0.12, 0.5), (s * 0.26, -0.12, 0.68), 0.016, red)
        rod((xi, 0.19, 0.69), (s * 0.26, 0.15, 0.69), 0.016, red)
        wheel(xi, -0.32, 0.08, 0.05, GREY)
        rod((xi, -0.32, 0.08), (xi, -0.29, 0.4), 0.018, DARK)
        box((0.18, 0.13, 0.025), (s * 0.15, -0.5, 0.14), DARK)
    cyl(0.02, 0.66, (0, 0.14, 0.34), DARK, axis="x")
    box((0.48, 0.45, 0.06), (0, -0.04, 0.52), "#455a64", 0.02)
    box((0.48, 0.055, 0.46), (0, 0.235, 0.76), "#455a64", 0.02, rot=(-8, 0, 0))


@model("shopping cart")
def shopping_cart():
    m = "#86aebf"
    top = [(-0.3, -0.5, 0.95), (0.3, -0.5, 0.95), (0.33, 0.42, 1.0), (-0.33, 0.42, 1.0)]
    low = [(-0.22, -0.36, 0.52), (0.22, -0.36, 0.52), (0.26, 0.35, 0.5), (-0.26, 0.35, 0.5)]
    tube(top, 0.022, m, closed=True)
    tube(low, 0.018, m, closed=True)

    def lerp(a, b, t):
        return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))

    for k in range(4):
        j = (k + 1) % 4
        n = 6 if k % 2 else 4
        for i in range(n):
            rod(lerp(top[k], top[j], i / n), lerp(low[k], low[j], i / n), 0.01, m, 6)
        for t in (0.33, 0.66):
            rod(lerp(top[k], low[k], t), lerp(top[j], low[j], t), 0.009, m, 6)
    for i in range(1, 5):
        rod(lerp(low[0], low[1], i / 5), lerp(low[3], low[2], i / 5), 0.008, m, 6)
    for s in (1, -1):
        rod((s * 0.33, 0.42, 1.0), (s * 0.33, 0.55, 1.1), 0.022, m)
        tube([(s * 0.26, 0.35, 0.5), (s * 0.27, 0.42, 0.22), (s * 0.27, -0.4, 0.22)], 0.022, m)
        rod((s * 0.27, 0.42, 0.22), (s * 0.27, 0.42, 0.14), 0.02, DARK)
        rod((s * 0.27, -0.38, 0.22), (s * 0.27, -0.38, 0.14), 0.02, DARK)
        rod((s * 0.22, -0.3, 0.52), (s * 0.27, -0.32, 0.22), 0.018, m)
        wheel(s * 0.27, 0.42, 0.08, 0.05, GREY)
        wheel(s * 0.27, -0.38, 0.08, 0.05, GREY)
    rod((-0.36, 0.55, 1.1), (0.36, 0.55, 1.1), 0.032, RED)
    rod((-0.27, -0.4, 0.22), (0.27, -0.4, 0.22), 0.018, m)


@model("wheel")
def car_wheel():
    b = snapshot()
    lathe(
        [(0.21, -0.11), (0.3, -0.12), (0.335, -0.08), (0.34, 0.08), (0.3, 0.12), (0.21, 0.11), (0.2, 0), (0.21, -0.11)],
        "#46464a",
        sides=36,
    )
    lathe([(0, -0.02), (0.215, -0.02), (0.215, 0.02), (0, 0.02)], DARK, sides=28)
    torus(0.205, 0.022, (0, 0, -0.095), LIGHT, sides=32)
    for i in range(5):
        a = 90 + i * 72
        t = math.radians(a)
        box((0.19, 0.065, 0.05), (0.11 * math.cos(t), 0.11 * math.sin(t), -0.075), LIGHT, 0.012, rot=(0, 0, a))
        cyl(0.014, 0.03, (0.047 * math.cos(t + 0.63), 0.047 * math.sin(t + 0.63), -0.12), DARK)
    cyl(0.075, 0.08, (0, 0, -0.07), LIGHT, bevel=0.01)
    cyl(0.026, 0.04, (0, 0, -0.11), GREY)
    cyl(0.04, 0.09, (0, 0, -0.025), GREY)
    # stand it up, face to the front
    move_new(b, Matrix.Rotation(math.radians(-90), 4, "X"))


@model("stop sign")
def stop_sign():
    def octagon(r):
        return [
            (r * math.cos(math.radians(22.5 + 45 * i)), r * math.sin(math.radians(22.5 + 45 * i))) for i in range(8)
        ]

    extrude(octagon(0.45), 0.05, "#b71c1c", (0, 0, 2.2), bevel=0.008)
    extrude(octagon(0.415), 0.012, WHITE, (0, -0.028, 2.2))
    extrude(octagon(0.385), 0.012, "#f23b30", (0, -0.036, 2.2))
    text("STOP", 0.27, 0.012, (0, -0.045, 2.2), WHITE)
    cyl(0.038, 1.9, (0, 0.05, 0.95), GREY)
    cyl(0.1, 0.05, (0, 0.05, 0.025), DARK)


@model("police car light")
def police_car_light():
    lathe([(0, 0), (0.15, 0), (0.15, 0.025), (0.125, 0.06), (0, 0.06)], "#8fb0bd", sides=28)
    lathe([(0.122, 0.055), (0.122, 0.075), (0.11, 0.08), (0, 0.08)], "#c62828", sides=28)
    lathe([(0.105, 0.075), (0.092, 0.19), (0.072, 0.245), (0.04, 0.27), (0, 0.277)], "#f4433a", sides=28)
    # flash on the front of the dome
    pts = []
    for i in range(16):
        a = math.pi * 2 * i / 16
        rr = (0.085 if i % 4 == 0 else 0.062) if i % 2 == 0 else 0.022
        pts.append((rr * math.cos(a), rr * math.sin(a)))
    extrude(pts, 0.02, "#ffd9cc", (0, -0.1, 0.15), rot=(-6, 0, 0))
    ball(0.02, (0, -0.108, 0.15), WHITE, scale=(1, 0.5, 1))


# ---------- lifts and cableways ----------
def cabin(colour, trim, z, hw=1.1, hl=1.0, h=2.0):
    """A cable car cabin: doors face the front."""
    box((hw * 2, hl * 2, h), (0, 0, z + h / 2), colour, 0.35)
    box((hw * 2.03, hl * 2.03, h * 0.45), (0, 0, z + h * 0.57), LIGHT, 0.06)
    for x in (-0.55 * hw, 0, 0.55 * hw):
        for y in (-hl - 0.03, hl + 0.03):
            box((hw * 0.48, 0.06, h * 0.66), (x, y, z + h * 0.47), colour, 0.02)
            box((hw * 0.34, 0.09, h * 0.42), (x, y, z + h * 0.57), "#4f9fcb", 0.02)
    windows(hw + 0.02, [-0.45 * hl, 0.45 * hl], z + h * 0.57, hl * 0.7, h * 0.36, "#4f9fcb")
    box((hw * 1.7, hl * 1.7, 0.18), (0, 0, z + h + 0.02), trim, 0.07)


@model("aerial tramway")
def aerial_tramway():
    cabin(YELLOW, "#c98f10", 0)
    tube([(0, 0, 2.05), (0, 0, 2.6), (0.35, 0, 3.1), (0.0, 0, 3.5)], 0.11, "#4e6773")
    box((0.9, 0.3, 0.22), (0, 0, 3.55), "#4e6773", 0.05)
    for x in (-0.32, 0.32):
        cyl(0.17, 0.12, (x, 0, 3.74), DARK, axis="y")
    rod((-2.6, 0, 3.94), (2.6, 0, 3.94), 0.06, "#6b757c")


@model("mountain cableway")
def mountain_cableway():
    # a lattice pylon on a rock carries the sloping cable with an orange gondola
    lathe([(0, 0), (1.5, 0), (1.0, 0.7), (0.5, 1.0), (0, 1.05)], "#8a8f93", at=(-2.3, 0, 0), sides=7)
    for sx in (1, -1):
        for sy in (1, -1):
            rod((-2.3 + sx * 0.6, sy * 0.6, 0.45), (-2.3 + sx * 0.2, sy * 0.2, 5.2), 0.08, "#59666e")
    for z0, z1 in ((0.9, 2.3), (2.3, 3.7), (3.7, 5.0)):
        for sy in (1, -1):
            w0, w1 = 0.6 - 0.4 * (z0 - 0.45) / 4.75, 0.6 - 0.4 * (z1 - 0.45) / 4.75
            rod((-2.3 - w0, sy * w0, z0), (-2.3 + w1, sy * w1, z1), 0.04, "#59666e")
            rod((-2.3 + w0, sy * w0, z0), (-2.3 - w1, sy * w1, z1), 0.04, "#59666e")
    box((0.9, 0.7, 0.25), (-2.3, 0, 5.25), "#59666e", 0.05)

    def cz(x):
        return 5.4 + (x + 2.3) * 0.36

    rod((-3.6, 0, cz(-3.6)), (2.8, 0, cz(2.8)), 0.06, DARK)
    b = snapshot()
    cabin(ORANGE, "#b83a10", 0, 0.8, 0.75, 1.65)
    move_new(b, Matrix.Translation((0.7, 0, 3.6)))
    z = cz(0.7)
    rod((0.7, 0, 5.2), (0.7, 0, z), 0.09, "#4e6773")
    for dx in (-0.28, 0.28):
        cyl(0.15, 0.12, (0.7 + dx, 0, cz(0.7 + dx) + 0.13), DARK, axis="y")
    rod((0.4, 0, cz(0.4)), (1.0, 0, cz(1.0)), 0.09, "#4e6773")


@model("elevator")
def elevator():
    blue = "#2163d6"
    box((2.2, 1.6, 0.18), (0, 0, 0.09), DARK, 0.02)
    box((2.2, 0.12, 2.7), (0, 0.74, 1.4), "#b8c2c9")
    for x in (-1.04, 1.04):
        box((0.14, 1.6, 2.7), (x, 0, 1.45), blue, 0.03)
    box((2.22, 1.6, 0.6), (0, 0, 2.95), blue, 0.05)
    for x in (-0.82, 0.82):
        box((0.34, 0.07, 2.4), (x, -0.7, 1.38), LIGHT, 0.01)
    rod((-0.95, 0.66, 1.0), (0.95, 0.66, 1.0), 0.035, GREY)
    # up and down arrows on the header
    for x, s in ((-0.35, 1), (0.35, -1)):
        pts = [(-0.07, -0.19), (0.07, -0.19), (0.07, 0.02), (0.18, 0.02), (0, 0.21), (-0.18, 0.02), (-0.07, 0.02)]
        extrude([(u * s, v * s) for u, v in pts], 0.05, WHITE, (x, -0.81, 2.95))
    # passengers
    for x, y in ((-0.42, 0.1), (0.02, 0.3), (0.45, 0.05)):
        box((0.3, 0.2, 0.65), (x, y, 1.1), "#37474f", 0.08)
        ball(0.14, (x, y, 1.57), "#f1c08e")
        for dx in (-0.07, 0.07):
            rod((x + dx, y, 0.18), (x + dx, y, 0.85), 0.055, "#263238")


# ---------- rail ----------
def coach(length, y0=0.0, z=0.0, body="#f8e6a8", roof="#0f7d6c", band="#4c9a3c", stripe=YELLOW, n=5):
    """Old-style passenger coach; wheel bottoms at z."""
    box((2.3, length, 2.1), (0, y0, z + 1.95), body, 0.1)
    box((2.42, length + 0.12, 0.35), (0, y0, z + 3.08), roof, 0.15)
    box((2.34, length + 0.04, 0.28), (0, y0, z + 1.55), band)
    box((2.34, length + 0.04, 0.22), (0, y0, z + 1.15), stripe)
    box((2.2, length + 0.1, 0.22), (0, y0, z + 0.85), DARK, 0.03)
    step = (length - 0.5) / n
    windows(
        1.16,
        [y0 - length / 2 + 0.25 + step * (i + 0.5) for i in range(n)],
        z + 2.3,
        step * 0.68,
        0.72,
        "#5aa9d6",
        "#47606e",
    )
    for y in (-length / 2 - 0.02, length / 2 + 0.02):
        box((0.7, 0.06, 1.6), (0, y0 + y, z + 1.85), band, 0.02)
        box((0.45, 0.09, 0.55), (0, y0 + y, z + 2.25), "#5aa9d6", 0.02)
    for by in (-length / 2 + 1.1, length / 2 - 1.1):
        box((1.6, 1.5, 0.3), (0, y0 + by, z + 0.58), "#4e5b63", 0.05)
        for dy in (-0.45, 0.45):
            axle(y0 + by + dy, 0.75, 0.36, 0.16, GREY, z + 0.36)


@model("railway car")
def railway_car():
    rails(7.6, 1.5)
    coach(6.4, z=0.17)


@model("mountain railway")
def mountain_railway():
    # short red rack-railway car climbing a steep track up a rocky slope
    ang = 19
    b = snapshot()
    rails(8.4, 1.5)
    for i in range(34):
        box((0.12, 0.13, 0.11), (0, -4.0 + i * 0.243, 0.15), DARK)
    coach(4.6, 0.0, 0.17, "#f8e6a8", "#b3261e", "#d8362c", "#d8362c", 3)
    move_new(b, pose((0, 0, 1.55), pitch=ang))
    t = math.tan(math.radians(ang))
    c = math.cos(math.radians(ang))
    y0, y1 = -4.0, 4.0

    def top(y):
        return 1.55 - y * t + 0.02 / c

    side([(y0, 0), (y0, top(y0)), (y1, max(top(y1), 0.05)), (y1, 0)], 2.3, "#8d8378", 0.05)
    side(
        [(y0 - 0.02, 0), (y0 - 0.02, top(y0) * 0.55), (-1.0, top(-1.0) * 0.6), (1.6, top(1.6) * 0.5), (y1 - 0.4, 0)],
        2.45,
        "#736a60",
        0,
    )
    for x, y, h in ((1.45, 1.6, 1.3), (-1.45, 2.8, 1.0), (1.45, 3.2, 0.8)):
        cyl(0.1, 0.4, (x, y, 0.2), "#6d4c33")
        cyl(0.5, h, (x, y, 0.35 + h / 2), "#2e7d44", r2=0, sides=9)
        box((0.4, 0.15, 0.12), (x * 0.88, y, 0.1), "#736a60")


def nose_train(sections, colour):
    return loft(sections, colour, sides=24, power=3.2)


@model("high-speed train")
def high_speed_train():
    rails(13.0, 1.5)
    nose_train(
        [
            (-6.0, 0.15, 0.75, 0.95),
            (-5.6, 0.6, 0.58, 1.3),
            (-4.6, 0.98, 0.52, 1.85),
            (-3.0, 1.2, 0.5, 2.75),
            (-1.4, 1.25, 0.5, 3.2),
            (6.0, 1.25, 0.5, 3.2),
        ],
        "#eef1f3",
    )
    nose_train(
        [
            (-6.04, 0.16, 0.72, 0.87),
            (-5.6, 0.64, 0.54, 0.98),
            (-4.6, 1.02, 0.48, 1.12),
            (-3.0, 1.235, 0.46, 1.22),
            (-1.4, 1.285, 0.46, 1.25),
            (6.04, 1.285, 0.46, 1.25),
        ],
        "#1565c0",
    )
    ball(1.0, (0, -3.55, 2.22), "#22485f", scale=(0.78, 1.25, 0.34), rot=(29, 0, 0), sides=20)
    windows(1.235, [-0.9 + 0.95 * i for i in range(7)], 2.3, 0.72, 0.55, "#2f6f95")
    for x in (0.56, -0.56):
        ball(0.17, (x, -5.3, 1.04), YELLOW, scale=(1, 1.6, 0.5), rot=(30, 0, 0))
    box((1.8, 9.0, 0.3), (0, 1.2, 0.48), DARK)
    for y in (-3.6, -2.4, 3.4, 4.6):
        axle(y, 0.75, 0.32, 0.18, GREY, 0.5)


@model("light rail")
def light_rail():
    # low-floor tram: two articulated sections, pantograph on the overhead wire
    rails(11.5, 1.5)
    loft(
        [(-5.3, 0.75, 0.55, 1.7), (-5.0, 1.05, 0.38, 2.4), (-4.2, 1.18, 0.35, 3.0), (-0.3, 1.18, 0.35, 3.0)],
        "#e8ecef",
        24,
        5,
    )
    loft([(0.3, 1.18, 0.35, 3.0), (4.6, 1.18, 0.35, 3.0), (5.2, 0.95, 0.45, 2.5)], "#e8ecef", 24, 5)
    box((2.1, 0.75, 2.45), (0, 0, 1.65), "#4e5b63", 0.04)
    box((2.0, 0.08, 1.15), (0, -4.9, 2.12), "#2f6f95", 0.03, rot=(-37, 0, 0))
    windows(1.17, [-3.45, -2.2, -0.95, 1.05, 2.3, 3.55], 2.1, 1.05, 0.9, "#4f9fcb", DARK)
    for y in (-2.2, 2.3):
        for x in (1.2, -1.2):
            box((0.05, 0.9, 1.9), (x, y, 1.4), "#4f9fcb")
            box((0.07, 0.05, 1.9), (x, y, 1.4), DARK)
    for x in (1.19, -1.19):
        for y, ln in ((-2.65, 4.7), (2.55, 4.3)):
            box((0.04, ln, 0.16), (x, y, 0.85), RED)
    for x in (0.55, -0.55):
        box((0.32, 0.1, 0.16), (x, -5.2, 1.2), YELLOW, 0.04)
    for y in (-3.6, -1.4, 1.4, 3.6):
        axle(y, 0.75, 0.3, 0.17, GREY, 0.47)
    box((0.9, 1.4, 0.18), (0, -1.8, 3.05), GREY, 0.05)
    for x in (0.3, -0.3):
        tube([(x, -1.8, 3.1), (x, -1.2, 3.65), (x * 0.3, -1.8, 4.2)], 0.05, DARK)
    rod((-0.7, -1.8, 4.2), (0.7, -1.8, 4.2), 0.05, DARK)
    rod((0, -5.4, 4.28), (0, 5.4, 4.28), 0.035, "#4e575d")


@model("metro")
def metro():
    # red underground train coming out of a round tunnel mouth
    rails(6.4, 1.5)
    red = "#d93a30"
    loft([(-2.9, 1.02, 0.55, 3.0), (-2.65, 1.18, 0.5, 3.2), (2.4, 1.18, 0.5, 3.2)], red, 24, 3.6)
    box((1.9, 0.08, 1.05), (0, -2.9, 2.15), "#8ed0f0", 0.03)
    box((0.62, 0.1, 2.1), (0, -2.91, 1.7), "#a82a22", 0.02)
    box((0.42, 0.12, 0.85), (0, -2.92, 2.2), "#8ed0f0", 0.02)
    box((0.9, 0.1, 0.24), (0, -2.9, 2.87), TYRE, 0.02)
    for x in (-0.2, 0, 0.2):
        ball(0.055, (x, -2.96, 2.87), YELLOW)
    for x in (0.7, -0.7):
        ball(0.14, (x, -2.9, 1.15), "#ffe27a", scale=(1, 0.5, 1))
    box((2.0, 0.2, 0.25), (0, -2.8, 0.62), DARK, 0.04)
    windows(1.17, [-1.9, -0.7, 0.5, 1.7], 2.15, 0.8, 0.8, "#8ed0f0", LIGHT)
    for y in (-1.9, 1.6):
        axle(y, 0.75, 0.34, 0.18, GREY, 0.51)
    ring = arc((0, 1.6, 1.75), 2.15, -38, 218, "xz", 28)
    tube(ring, 0.36, "#4a5a64", 10)
    for x in (-1.7, 1.7):
        box((0.6, 0.72, 0.6), (x, 1.6, 0.3), "#4a5a64", 0.05)
    box((2.3, 0.2, 2.7), (0, 2.45, 1.85), "#111315", 0.6)


@model("monorail")
def monorail():
    beam = "#8aacbd"
    box((0.9, 11.0, 0.7), (0, 0, 2.65), beam, 0.06)
    for y in (-3.6, 3.6):
        box((0.7, 0.8, 2.4), (0, y, 1.2), "#6f8f9f", 0.08)
        box((1.3, 1.0, 0.35), (0, y, 2.2), "#6f8f9f", 0.08)
    loft(
        [
            (-4.7, 0.35, 3.0, 3.7),
            (-4.3, 0.85, 2.75, 4.3),
            (-3.2, 1.15, 2.6, 4.95),
            (3.6, 1.15, 2.6, 4.95),
            (4.4, 0.85, 2.8, 4.5),
        ],
        "#eef1f3",
        24,
        3.4,
    )
    box((2.34, 6.9, 0.55), (0, 0.2, 3.35), "#e23b32", 0.05)
    box((2.36, 6.9, 0.16), (0, 0.2, 4.75), "#e23b32", 0.03)
    windows(1.15, [-2.6 + 1.05 * i for i in range(6)], 4.15, 0.85, 0.75, "#2f6f95", DARK)
    ball(1.0, (0, -3.85, 4.1), "#22485f", scale=(0.82, 0.8, 0.45), rot=(35, 0, 0), sides=20)
    for x in (0.4, -0.4):
        ball(0.14, (x, -4.55, 3.4), YELLOW, scale=(1, 0.7, 0.7))


@model("suspension railway")
def suspension_railway():
    # yellow car hanging under an overhead truss girder on two bogies
    teal = "#2a9d8f"
    for z in (4.0, 5.0):
        box((0.6, 8.6, 0.18), (0, 0, z), teal, 0.02)
    for i in range(8):
        y = -4.2 + i * 1.2
        rod((0, y, 4.0), (0, y + 1.2, 5.0) if i % 2 == 0 and y + 1.2 <= 4.3 else (0, y, 5.0), 0.08, teal)
        rod((0, y, 4.0), (0, y, 5.0), 0.08, teal)
        if i < 7:
            a, b = (4.0, 5.0) if i % 2 == 0 else (5.0, 4.0)
            rod((0, y, a), (0, y + 1.2, b), 0.08, teal)
    for y in (-3.8, 3.8):
        box((2.3, 0.3, 0.3), (-0.95, y, 5.1), teal)
        box((0.3, 0.3, 5.2), (-2.0, y, 2.6), "#1f7a6f", 0.04)
    loft([(-3.0, 0.8, 0.95, 2.6), (-2.6, 1.1, 0.75, 2.9), (2.6, 1.1, 0.75, 2.9), (3.0, 0.8, 0.95, 2.6)], YELLOW, 24, 5)
    box((2.23, 5.3, 0.22), (0, 0, 1.25), "#c98f10")
    windows(1.09, [-2.0, -1.0, 0, 1.0, 2.0], 2.1, 0.75, 0.8, "#4f9fcb", "#6d5b1e")
    box((1.35, 0.1, 0.85), (0, -2.98, 2.05), "#4f9fcb", 0.03)
    for x in (0.55, -0.55):
        ball(0.12, (x, -2.96, 1.3), WHITE, scale=(1, 0.5, 1))
    for y in (-1.7, 1.7):
        box((0.9, 0.9, 0.2), (0, y, 2.95), "#59666e", 0.04)
        # C-shaped hanger round the side of the girder to wheels on the lower chord
        tube([(0, y, 2.95), (0.68, y, 3.4), (0.68, y, 4.2), (0.3, y, 4.25)], 0.13, "#59666e")
        for dy in (-0.3, 0.3):
            cyl(0.19, 0.2, (0.36, y + dy, 4.26), DARK, axis="x")
        box((0.2, 0.8, 0.15), (0.55, y, 4.25), "#59666e")


# ---------- water ----------
def hull(length, beam, depth, colour, z=0.0, stern=0.85, bow_rise=0.0):
    """Pointed bow at -Y, deck at z+depth."""
    h, w = length / 2, beam / 2
    secs = [(-h, 0.04), (-h * 0.82, 0.45), (-h * 0.55, 0.85), (-h * 0.2, 1.0), (h * 0.7, 1.0), (h, stern)]
    verts = []
    for i, (y, f) in enumerate(secs):
        rise = bow_rise * max(0, -y / h) ** 2
        top = z + depth + rise
        keel = z + (depth * 0.55 if i == 0 else depth * 0.15 if i == 1 else 0)
        verts += [
            (-w * f, y, top),
            (-w * f * 0.88, y, keel + (top - keel) * 0.3),
            (-w * f * 0.45, y, keel),
            (w * f * 0.45, y, keel),
            (w * f * 0.88, y, keel + (top - keel) * 0.3),
            (w * f, y, top),
        ]
    faces = []
    for i in range(len(secs) - 1):
        a, b = i * 6, (i + 1) * 6
        faces += [[a + k, a + (k + 1) % 6, b + (k + 1) % 6, b + k] for k in range(6)]
    faces += [list(range(6)), [(len(secs) - 1) * 6 + k for k in range(6)][::-1]]
    return mesh(verts, faces, colour)


def deck_windows(half, ys, z, w, h, colour="#2f6f95"):
    windows(half, ys, z, w, h, colour)


@model("canoe")
def canoe():
    brown, tan = "#a5603f", "#e59a4a"
    secs = [
        (-2.3, 0.02, 0.5, 0.82),
        (-2.0, 0.2, 0.2, 0.66),
        (-1.3, 0.42, 0.04, 0.5),
        (0, 0.5, 0.0, 0.45),
        (1.3, 0.42, 0.04, 0.5),
        (2.0, 0.2, 0.2, 0.66),
        (2.3, 0.02, 0.5, 0.82),
    ]
    m = 9
    verts = []
    for inner in (False, True):
        for y, w, lo, hi in secs:
            wi = max(w - 0.06, 0.005) if inner else w
            lw = lo + 0.07 if inner else lo
            for k in range(m):
                t = math.pi + math.pi * k / (m - 1)
                verts.append((wi * math.cos(t), y, hi + (hi - min(lw, hi - 0.02)) * math.sin(t)))
    faces = []
    n = len(secs)
    for s in (0, 1):
        for i in range(n - 1):
            a, b = s * n * m + i * m, s * n * m + (i + 1) * m
            for k in range(m - 1):
                f = [a + k, a + k + 1, b + k + 1, b + k]
                faces.append(f if s == 0 else f[::-1])
    mesh(verts, faces, brown)
    for k in (0, m - 1):
        outer = [(verts[i * m + k]) for i in range(n)]
        tube(outer, 0.05, tan)
    for y, w in ((-1.0, 0.36), (0.9, 0.39)):
        box((w * 2, 0.2, 0.05), (0, y, 0.37), tan, 0.01)
    # paddle leaning across the gunwale
    rod((0.05, 0.6, 0.3), (0.55, -0.35, 0.72), 0.035, "#f2b04c")
    rod((0.55, -0.35, 0.72), (0.68, -0.6, 0.66), 0.035, "#f2b04c")
    ball(0.28, (0.74, -0.72, 0.4), "#f2b04c", scale=(0.18, 0.62, 1.15), rot=(-28, 0, 0))
    rod((0.66, -0.58, 0.66), (0.72, -0.68, 0.55), 0.035, "#f2b04c")
    ball(0.06, (0.05, 0.6, 0.3), "#f2b04c")


@model("ferry")
def ferry():
    # broad car ferry: open bow doorway with cars, tall stepped superstructure aft
    blue = "#2368a0"
    hull(10.0, 3.8, 1.3, blue, stern=0.97)
    box((3.5, 6.2, 0.2), (0, 0.9, 1.35), LIGHT)
    for x in (1.7, -1.7):
        box((0.18, 6.4, 0.65), (x, 0.9, 1.7), blue, 0.04)
    for x, y, c in ((-0.85, -1.9, RED), (0.85, -1.6, YELLOW), (0, -2.6, "#37a852")):
        box((0.7, 1.15, 0.3), (x, y, 1.65), c, 0.1)
        box((0.6, 0.6, 0.3), (x, y + 0.08, 1.9), GLASS, 0.1)
    for i, (w, ln, z, y) in enumerate(((3.6, 4.6, 1.85, 2.0), (3.1, 3.8, 2.65, 2.2), (2.5, 2.9, 3.4, 2.35))):
        box((w, ln, 0.8 if i < 2 else 0.7), (0, y, z), WHITE if i != 1 else "#cfeaf2", 0.06)
        ys = [y - ln / 2 + 0.35 + 0.5 * k for k in range(int((ln - 0.4) / 0.5))]
        windows(w / 2, ys, z + 0.05, 0.28, 0.28, "#2f6f95")
        box((w * 0.85, 0.06, 0.28), (0, y - ln / 2, z + 0.05), "#2f6f95")
    box((1.6, 1.2, 0.4), (0, 2.0, 3.9), "#8fd0e0", 0.08)
    cyl(0.28, 0.8, (0, 3.2, 4.0), blue, bevel=0.03)
    rod((0, 1.8, 4.0), (0, 1.8, 5.0), 0.05, GREY)


@model("passenger ship")
def passenger_ship():
    # cruise ship: long white decks, blue hull, portholes, one raked red funnel
    hull(11.0, 2.8, 1.5, "#2368a0", bow_rise=0.35)
    box((2.84, 7.6, 0.14), (0, 1.5, 1.45), WHITE)
    for x in (1.38, -1.38):
        for i in range(8):
            cyl(0.14, 0.1, (x, -1.2 + i * 0.75, 0.95), WHITE, axis="x", sides=10)
    decks = ((2.5, 7.4, 1.85, 0.9), (2.2, 6.2, 2.45, 0.8), (1.9, 4.8, 3.05, 0.6), (1.6, 2.2, 3.65, -0.4))
    for w, ln, z, y in decks:
        box((w, ln, 0.62), (0, y, z), WHITE, 0.05)
        box((w + 0.12, ln + 0.2, 0.08), (0, y, z + 0.3), LIGHT)
        windows(w / 2, [y - ln / 2 + 0.3 + 0.42 * k for k in range(int((ln - 0.3) / 0.42))], z, 0.24, 0.24, "#2f6f95")
        box((w * 0.85, 0.06, 0.24), (0, y - ln / 2, z), "#2f6f95")
    side([(1.0, 3.3), (1.45, 4.85), (2.35, 4.85), (2.4, 3.3)], 0.85, "#e23b32", 0.15)
    rod((0, -0.6, 3.9), (0, -0.6, 5.3), 0.05, GREY)
    rod((-0.4, -0.6, 4.8), (0.4, -0.6, 4.8), 0.035, GREY)


@model("ship")
def ship():
    # old ocean liner: black-and-red hull, two tall red funnels with black tops
    hull(11.0, 2.7, 0.8, "#c3121f", stern=0.7)
    hull(11.0, 2.72, 0.75, "#2e3338", z=0.78, stern=0.7)
    box((2.5, 6.8, 0.1), (0, 0.9, 1.55), WHITE)
    for w, ln, z, y in ((2.3, 6.4, 1.9, 0.8), (1.9, 5.0, 2.5, 0.7)):
        box((w, ln, 0.6), (0, y, z), WHITE, 0.05)
        windows(w / 2, [y - ln / 2 + 0.3 + 0.45 * k for k in range(int((ln - 0.3) / 0.45))], z, 0.24, 0.22, "#47606e")
        box((w + 0.15, ln + 0.2, 0.07), (0, y, z + 0.3), LIGHT)
    box((1.6, 0.8, 0.45), (0, -1.6, 3.05), WHITE, 0.08)
    for y in (0.0, 2.0):
        cyl(0.45, 1.7, (0, y, 3.6), "#d3202a")
        cyl(0.47, 0.45, (0, y, 4.6), TYRE)
    for y, z in ((-4.3, 3.9), (4.2, 3.6)):
        rod((0, y, 1.4), (0, y, z), 0.05, "#8d6e50")


@model("motor boat")
def motor_boat():
    # cabin cruiser: white hull with blue and red stripes, cabin with flybridge, outboard
    hull(6.0, 2.2, 0.85, "#bfe4ec", stern=0.9, bow_rise=0.25)
    hull(6.06, 2.26, 0.18, WHITE, z=0.62, stern=0.9, bow_rise=0.25)
    hull(6.08, 2.28, 0.08, RED, z=0.53, stern=0.9, bow_rise=0.2)
    hull(6.1, 2.3, 0.1, BLUE, z=0.43, stern=0.9, bow_rise=0.18)
    side([(-1.0, 0.8), (-0.45, 1.75), (1.4, 1.75), (1.5, 0.8)], 1.6, "#8fd0e0", 0.06)
    side([(-0.75, 1.15), (-0.45, 1.65), (1.1, 1.65), (1.1, 1.15)], 1.64, "#2f6f95", 0)
    for x in (0.81, -0.81):
        for y in (0.0, 0.65):
            box((0.05, 0.07, 0.55), (x, y, 1.4), WHITE)
    box((1.75, 2.2, 0.12), (0, 0.55, 1.8), WHITE, 0.04)
    side([(0.0, 1.85), (0.35, 2.3), (0.55, 2.3), (0.5, 1.85)], 1.1, "#cfeaf2", 0.02)
    for x in (0.95, -0.95):
        tube([(x, -0.9, 0.82), (x * 0.95, -1.0, 1.25), (x * 0.45, -2.45, 1.4), (0, -2.85, 1.42)], 0.025, GREY)
        rod((x * 0.72, -1.75, 0.85), (x * 0.72, -1.75, 1.33), 0.02, GREY)
    box((0.45, 0.5, 0.55), (0, 3.15, 0.95), DARK, 0.12)
    box((0.18, 0.2, 0.8), (0, 3.15, 0.4), GREY)
    box((0.3, 0.35, 0.3), (0, 3.0, 0.75), GREY)
    cyl(0.18, 0.06, (0, 3.32, 0.1), DARK, axis="y")


@model("speedboat")
def speedboat():
    # low, sleek: orange deck, red flash on the hull, raked windscreen, big outboard
    hull(6.2, 2.1, 0.55, ORANGE, stern=0.95, bow_rise=0.12)
    hull(6.24, 2.14, 0.14, "#fdb515", z=0.5, stern=0.95, bow_rise=0.12)
    for x in (1.02, -1.02):
        side([(-1.4, 0.3), (2.9, 0.22), (2.9, 0.45), (0.6, 0.45)], 0.08, "#b3151c", 0, x)
    loft([(-2.6, 0.08, 0.62, 0.72), (-1.6, 0.55, 0.62, 0.9), (-0.5, 0.75, 0.62, 0.98)], "#fdb515", power=2.5)
    side([(-0.75, 0.9), (0.1, 1.45), (0.3, 1.45), (-0.3, 0.9)], 1.45, "#7fd0f5", 0.02)
    box((1.3, 1.6, 0.06), (0, 0.9, 0.66), DARK)
    for x in (0.4, -0.4):
        box((0.5, 0.3, 0.5), (x, 1.2, 0.85), WHITE, 0.1)
    box((1.6, 0.8, 0.22), (0, 2.25, 0.72), "#fdb515", 0.08)
    box((0.55, 0.55, 0.65), (0, 3.3, 0.95), "#455a64", 0.18)
    box((0.2, 0.22, 0.75), (0, 3.3, 0.35), GREY)
    box((0.35, 0.4, 0.3), (0, 3.1, 0.55), DARK)
    cyl(0.2, 0.06, (0, 3.47, 0.08), DARK, axis="y")


@model("sailboat")
def sailboat():
    hull(5.0, 1.6, 0.65, WHITE, stern=0.8, bow_rise=0.15)
    hull(5.04, 1.64, 0.1, RED, z=0.45, stern=0.8, bow_rise=0.15)
    hull(5.02, 1.62, 0.22, "#bfe4ec", z=0.0, stern=0.8)
    box((0.9, 1.3, 0.3), (0, 0.9, 0.75), LIGHT, 0.1)
    rod((0, -0.2, 0.5), (0, -0.2, 6.6), 0.06, "#8d6e50")
    rod((0, -0.2, 1.1), (0, 2.45, 1.1), 0.05, "#8d6e50")

    def sail(a, b, c, colours):
        """Triangle a (top), b, c split into horizontal stripes."""
        n = len(colours)
        for i, col in enumerate(colours):

            def p(q, t):
                return tuple(a[k] + (q[k] - a[k]) * t for k in range(3))

            t0, t1 = max(i / n, 0.02), (i + 1) / n
            v = [p(b, t0), p(c, t0), p(c, t1), p(b, t1)]
            side([(y, z) for _, y, z in v], 0.05, col, 0)

    sail((0, -0.12, 6.4), (0, -0.12, 1.15), (0, 2.4, 1.15), [ORANGE, "#d63a18"] * 3)
    sail((0, -0.28, 6.0), (0, -2.5, 0.85), (0, -0.28, 0.95), ["#ff7a45", "#ffb59a"] * 3)
    side([(-0.2, 6.55), (-0.2, 6.25), (0.4, 6.4)], 0.04, RED, 0)
