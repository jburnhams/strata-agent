import itertools
import math
import random

import bmesh
from kit import _add, arc, ball, box, cyl, extrude, lathe, model, rod, star_outline, torus, tube
from mathutils import Vector

WHITE, LIGHT, SHADE = "#eef2f4", "#dfe6ea", "#b9cbd2"
GREY, DARK = "#8d9aa8", "#5f6b7a"
RAIN, ICE = "#4fc3f7", "#90caf9"
GOLD, YELLOW, ORANGE, RED = "#ffb300", "#fdd835", "#ff7a1a", "#e53935"


def cut_ball(r, at, colour, floor, scale=(1, 1, 1), sides=16):
    """A blob with everything below z=floor sliced off flat."""
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=sides, v_segments=10, radius=r)
    bmesh.ops.scale(bm, vec=scale, verts=bm.verts)
    bmesh.ops.translate(bm, vec=at, verts=bm.verts)
    res = bmesh.ops.bisect_plane(
        bm,
        geom=list(bm.verts) + list(bm.edges) + list(bm.faces),
        plane_co=(0, 0, floor),
        plane_no=(0, 0, 1),
        clear_inner=True,
    )
    edges = [e for e in res["geom_cut"] if isinstance(e, bmesh.types.BMEdge)]
    if edges:
        bmesh.ops.holes_fill(bm, edges=edges)
    return _add(bm, colour, "puff")


def cloud(x=0.0, y=0.0, z=0.0, s=1.0, colour=WHITE, under=SHADE):
    """About 1.0*s wide, flat bottom at z."""
    puffs = [(-0.30, 0.14, 0.19), (0.04, 0.27, 0.28), (0.32, 0.13, 0.19), (-0.12, 0.10, 0.2), (0.18, 0.09, 0.2)]
    for i, (px, pz, r) in enumerate(puffs):
        cut_ball(r * s, (x + px * s, y + (i % 2) * 0.01 * s, z + pz * s), colour, z + 0.06 * s, (1, 0.75, 1))
    # darker flat underside
    for px, r in ((-0.3, 0.19), (0.0, 0.23), (0.3, 0.19)):
        cut_ball(r * s, (x + px * s, y, z + 0.09 * s), under, z, (1.05, 0.76, 0.6))
    cut_ball(0.23 * s, (x, y, z + 0.085 * s), under, z, (1.6, 0.73, 0.45))


def drop(x, y, z, r, colour=RAIN, tilt=0.0):
    prof = [(0, -r), (0.7 * r, -0.72 * r), (r, 0), (0.85 * r, 0.6 * r), (0.45 * r, 1.4 * r), (0, 2.3 * r)]
    return lathe(prof, colour, (x, y, z), sides=12, rot=(0, tilt, 0))


def bolt(x, y, ztop, s, depth, colour=YELLOW):
    pts = [(0.02, 0), (0.2, 0), (0.08, -0.2), (0.19, -0.2), (-0.1, -0.58), (-0.01, -0.29), (-0.13, -0.29)]
    extrude([(u * s, v * s) for u, v in pts], depth, colour, (x, y, ztop), bevel=0.008 * s)


def flake(x, y, z, r, th, colour, branches=True):
    for k in range(3):
        a = k * 60 + 90
        box((2 * r, th, r * 0.16), (x, y, z), colour, rot=(0, -a, 0))
    if branches:
        for k in range(6):
            a = math.radians(k * 60 + 90)
            d = Vector((math.cos(a), 0, math.sin(a)))
            base = Vector((x, y, z)) + d * r * 0.58
            for side in (-1, 1):
                b = a + side * math.radians(48)
                tip = base + Vector((math.cos(b), 0, math.sin(b))) * r * 0.36
                rod(base, tip, r * 0.065, colour, 6)


def star(x, y, z, r, depth, colour=YELLOW, points=5, inner=0.48, rot=(0, 0, 0)):
    extrude(star_outline(points, r, r * inner), depth, colour, (x, y, z), bevel=min(depth * 0.3, r * 0.08), rot=rot)


def disc(x, y, z, r, depth, colour, sides=32):
    cyl(r, depth, (x, y, z), colour, axis="y", sides=sides, bevel=min(depth * 0.3, r * 0.1))


def sun(x, y, z, r, rays=10, depth=None, colour=YELLOW, ray=GOLD):
    depth = depth or r * 0.45
    disc(x, y, z, r, depth, colour)
    for k in range(rays):
        a = math.radians(90 + k * 360 / rays)
        pts = [
            (r * 0.93 * math.cos(a - 0.2), r * 0.93 * math.sin(a - 0.2)),
            (r * 1.55 * math.cos(a), r * 1.55 * math.sin(a)),
            (r * 0.93 * math.cos(a + 0.2), r * 0.93 * math.sin(a + 0.2)),
        ]
        extrude(pts, depth * 0.55, ray, (x, y, z))


def cone_peak(cx, cy, rad, h, colour, snow=None, snowfrac=0.35, sides=9, seed=1, top=0.0, z0=0.0, jag=0.12):
    """A faceted mountain; the snow cap follows the same facets with a zigzag edge."""
    rng = random.Random(seed)
    ks = [1 + rng.uniform(-jag, jag) for _ in range(sides)]
    ang = [2 * math.pi * k / sides + 0.2 for k in range(sides)]

    def ring(f, grow=1.0, dz=None):
        out = []
        for k in range(sides):
            rr = (rad * (1 - f) + top * f) * ks[k] * grow
            zz = z0 + h * f + (dz[k] if dz else 0)
            out.append((cx + rr * math.cos(ang[k]), cy + rr * math.sin(ang[k]), zz))
        return out

    def solid(rings):
        bm = bmesh.new()
        vs = [[bm.verts.new(p) for p in r] for r in rings]
        for a, b in itertools.pairwise(vs):
            for k in range(sides):
                j = (k + 1) % sides
                bm.faces.new((a[k], a[j], b[j], b[k]))
        bm.faces.new(list(reversed(vs[0])))
        bm.faces.new(vs[-1])
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
        _add(bm, col, "peak")

    col = colour
    solid([ring(0), ring(1)])
    if snow:
        col = snow
        f = 1 - snowfrac
        dz = [(-1) ** k * h * 0.07 for k in range(sides)]
        g = 1.05 if sides > 12 else 1.0
        solid([ring(f, g + 0.04, dz), ring((f + 1) / 2, g + 0.07), ring(1.012, g + 0.05)])


def pine(x, y, z, h, colour="#2e6b34"):
    cyl(h * 0.06, h * 0.25, (x, y, z + h * 0.12), "#5d4037", sides=8)
    cyl(h * 0.28, h * 0.6, (x, y, z + h * 0.45), colour, r2=0, sides=9)
    cyl(h * 0.21, h * 0.5, (x, y, z + h * 0.75), colour, r2=0, sides=9)


def rock(at, r, colour, scale=(1, 1, 1), seed=1, sub=1, jag=0.25):
    rng = random.Random(seed)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=sub + 1, radius=r)
    for v in bm.verts:
        v.co *= 1 + rng.uniform(-jag, jag)
        v.co = Vector((v.co.x * scale[0], v.co.y * scale[1], v.co.z * scale[2])) + Vector(at)
    return _add(bm, colour, "rock")


def flame_shape(outline, depth, colour, at):
    return extrude(outline, depth, colour, at, bevel=depth * 0.3)


@model("cloud")
def plain_cloud():
    cloud(s=0.8)


@model("cloud with lightning")
def cloud_lightning():
    cloud(z=0.4, s=0.8, colour="#c3ced6", under="#8fa3b0")
    bolt(-0.02, 0, 0.45, 0.75, 0.06)


@model("cloud with lightning and rain")
def cloud_lightning_rain():
    cloud(z=0.45, s=0.8, colour=GREY, under=DARK)
    bolt(0.01, 0, 0.5, 0.75, 0.06)
    for x, z in ((-0.29, 0.33), (-0.17, 0.14), (0.23, 0.17), (0.34, 0.34)):
        drop(x, 0, z, 0.038, tilt=12)


@model("cloud with rain")
def cloud_rain():
    cloud(z=0.45, s=0.8)
    for i, x in enumerate((-0.26, -0.13, 0.0, 0.13, 0.26)):
        drop(x, 0, 0.3 - (i % 2) * 0.16, 0.042, tilt=15)


@model("cloud with snow")
def cloud_snow():
    cloud(z=0.5, s=0.8)
    for x, z in ((-0.27, 0.34), (0.0, 0.34), (0.27, 0.34), (-0.135, 0.14), (0.135, 0.14)):
        flake(x, 0, z, 0.09, 0.02, "#5aa9e6")


def tail(start, end, r0, r1, colour, sides=14):
    tube(
        [Vector(start).lerp(Vector(end), i / 4) for i in range(5)],
        [r0 + (r1 - r0) * i / 4 for i in range(5)],
        colour,
        sides,
    )


@model("comet")
def comet():
    head = Vector((-0.32, 0, 0.14))
    d = Vector((0.77, 0, 0.64))
    s = Vector((-0.64, 0, 0.77))
    # an icy nucleus in a round glowing coma, bigger than the root of the tail
    ball(0.2, head, "#4fc3f7", sides=20)
    ball(0.14, head + Vector((-0.04, -0.1, -0.03)), "#e1f5fe")
    ball(0.075, head + Vector((-0.07, -0.21, -0.055)), "#ffffff", sides=12)
    # the tail: long curving streaks that spread away from the head
    for off, ln, r, col, y in (
        (0.0, 1.15, 0.165, "#b3e5fc", 0.02),
        (0.07, 0.98, 0.105, "#64b5f6", 0.0),
        (-0.07, 0.9, 0.105, "#64b5f6", 0.0),
        (0.02, 0.78, 0.055, "#ffffff", -0.13),
        (-0.04, 0.62, 0.04, "#e1f5fe", -0.14),
    ):
        pts = [
            head + d * (ln * t) + s * (off * (0.8 + 1.8 * t * t)) + Vector((0, y, 0)) for t in (0, 0.25, 0.5, 0.75, 1)
        ]
        tube(pts, [r, r * 0.95, r * 0.72, r * 0.4, 0.003], col, 12)


@model("cyclone")
def cyclone():
    pts, radii = [], []
    n = 90
    for i in range(n + 1):
        t = i / n
        a = t * math.pi * 5.6
        r = 0.035 + 0.4 * t
        pts.append((r * math.cos(a), 0, r * math.sin(a)))
        radii.append(0.028 + 0.026 * math.sin(math.pi * min(t * 1.1, 1)) - 0.012 * max(0, t - 0.9) * 10)
    tube(pts, radii, "#1e88f5", 10)
    ball(radii[-1], pts[-1], "#1e88f5", sides=10)


@model("droplet")
def droplet():
    prof = [
        (0, 0),
        (0.045, 0.008),
        (0.078, 0.033),
        (0.096, 0.07),
        (0.1, 0.105),
        (0.092, 0.148),
        (0.07, 0.198),
        (0.042, 0.252),
        (0.018, 0.3),
        (0, 0.34),
    ]
    lathe(prof, "#4fc3f7", sides=24)
    pts = [
        (r * math.cos(math.radians(a)), r * math.sin(math.radians(a)), z)
        for r, a, z in ((0.078, -100, 0.165), (0.093, -103, 0.13), (0.1, -100, 0.095), (0.094, -92, 0.064))
    ]
    tube(pts, [0.005, 0.013, 0.013, 0.006], "#e1f5fe", 8)


@model("fire")
def fire():
    for a in (25, 85, 145):
        cyl(0.055, 0.62, (0, 0, 0.055 + (a % 60) * 0.0006), "#6d4c41", axis="x", sides=10, rot=(0, 0, a))
        for s in (-1, 1):
            r = math.radians(a)
            cyl(
                0.045,
                0.012,
                (s * 0.31 * math.cos(r), s * 0.31 * math.sin(r), 0.055 + (a % 60) * 0.0006),
                "#d7a86e",
                axis="x",
                sides=10,
                rot=(0, 0, a),
            )

    def tongue(x, y, z, r, h, lean, col):
        prof = [0.55, 1.0, 0.92, 0.66, 0.4, 0.18, 0.02]
        pts = [(x + lean * math.sin(i / 6 * math.pi) - lean * 0.6 * (i / 6) ** 3, y, z + h * i / 6) for i in range(7)]
        tube(pts, [r * p for p in prof], col, 10)

    tongue(0, 0.02, 0.07, 0.15, 0.62, 0.06, "#f4511e")
    tongue(-0.14, 0.0, 0.07, 0.09, 0.42, -0.07, ORANGE)
    tongue(0.14, 0.0, 0.07, 0.09, 0.36, 0.07, ORANGE)
    tongue(0.02, -0.11, 0.07, 0.095, 0.36, -0.04, "#ffa000")
    tongue(0.0, -0.18, 0.07, 0.055, 0.22, 0.02, "#ffeb3b")


@model("flame")
def flame():
    outer = [
        (0.0, 0),
        (0.13, 0.02),
        (0.22, 0.1),
        (0.25, 0.22),
        (0.23, 0.33),
        (0.17, 0.42),
        (0.13, 0.36),
        (0.09, 0.39),
        (0.12, 0.5),
        (0.08, 0.63),
        (-0.05, 0.74),
        (-0.02, 0.6),
        (-0.07, 0.5),
        (-0.17, 0.4),
        (-0.24, 0.27),
        (-0.24, 0.15),
        (-0.18, 0.06),
        (-0.09, 0.01),
    ]
    flame_shape(outer, 0.13, "#f4511e", (0, 0, 0))
    flame_shape([(u * 0.68, v * 0.66) for u, v in outer], 0.17, "#ff9800", (0, 0, 0.012))
    flame_shape([(u * 0.4, v * 0.42) for u, v in outer], 0.21, "#ffeb3b", (0, 0, 0.022))


@model("fog")
def fog():
    # a house and trees half hidden behind drifting bands of mist
    box((0.34, 0.24, 0.3), (-0.12, 0.08, 0.15), "#b0705a")
    extrude([(-0.21, 0), (0.21, 0), (0, 0.19)], 0.28, "#6d4c41", (-0.12, 0.08, 0.3))
    box((0.07, 0.01, 0.13), (-0.12, -0.045, 0.065), "#4e342e")
    for x, y, h in ((0.27, 0.1, 0.62), (0.45, -0.02, 0.45), (-0.47, 0.02, 0.5)):
        pine(x, y, 0.0, h, "#56806a")

    def wisp(x, y, z, half, r, colour):
        n = 10
        pts = [(x - half + 2 * half * i / n, y, z + 0.018 * math.sin(i * 1.3)) for i in range(n + 1)]
        tube(pts, [r * (0.25 + 0.75 * math.sin(math.pi * (i + 0.6) / (n + 1.2))) for i in range(n + 1)], colour, 10)

    wisp(-0.12, -0.17, 0.08, 0.55, 0.055, WHITE)
    wisp(0.2, -0.19, 0.22, 0.46, 0.04, LIGHT)
    wisp(-0.25, -0.15, 0.36, 0.4, 0.033, WHITE)
    wisp(0.25, -0.1, 0.49, 0.36, 0.028, LIGHT)
    wisp(0.1, 0.25, 0.3, 0.55, 0.045, "#cfdde2")


@model("glowing star")
def glowing_star():
    star(0, 0, 0, 0.3, 0.1, YELLOW, inner=0.52)
    for k in range(5):
        a = math.radians(-90 + k * 72)
        d = Vector((math.cos(a), 0, math.sin(a)))
        rod(d * 0.13, d * 0.25, 0.012, GOLD)
        tube([d * 0.23, d * 0.39], [0.014, 0.036], GOLD, 8)
        b = a + math.radians(36)
        e = Vector((math.cos(b), 0, math.sin(b)))
        rod(e * 0.24, e * 0.34, 0.006, "#fff59d")


@model("high voltage")
def high_voltage():
    pts = [(0.14, 0.9), (0.42, 0.9), (0.14, 0.56), (0.33, 0.56), (-0.3, 0.0), (-0.06, 0.4), (-0.27, 0.4)]
    extrude(pts, 0.12, YELLOW, bevel=0.025)
    extrude([(0.18, 0.84), (0.27, 0.84), (-0.04, 0.47), (-0.14, 0.47)], 0.135, "#fff59d")


@model("landslide")
def landslide():
    face = [
        (-0.62, 0.0),
        (0.55, 0.0),
        (0.55, 0.62),
        (0.42, 0.85),
        (0.3, 0.8),
        (0.14, 0.55),
        (0.02, 0.5),
        (-0.2, 0.26),
        (-0.45, 0.1),
    ]
    extrude(face, 0.55, "#78716b", bevel=0.03)
    extrude(
        [
            (0.14, 0.53),
            (0.31, 0.79),
            (0.42, 0.83),
            (0.38, 0.55),
            (0.45, 0.3),
            (0.2, 0.0),
            (-0.55, 0.02),
            (-0.2, 0.25),
            (0.02, 0.49),
        ],
        0.58,
        "#8d6e53",
    )
    rng = random.Random(7)
    spots = [
        (0.18, 0.6, 0.085),
        (0.02, 0.49, 0.11),
        (-0.12, 0.35, 0.075),
        (-0.27, 0.24, 0.12),
        (-0.45, 0.12, 0.09),
        (-0.64, 0.09, 0.12),
        (-0.8, 0.055, 0.07),
        (-0.05, 0.3, 0.06),
    ]
    for i, (x, z, r) in enumerate(spots):
        y = -0.29 if i % 2 == 0 else rng.uniform(-0.25, -0.05)
        rock((x, y, z), r, ("#9e9e9e", "#6d6560", "#b0a89f")[i % 3], seed=i + 3)
    rock((-0.73, -0.2, 0.06), 0.07, "#9e9e9e", seed=20)
    rock((0.1, -0.31, 0.28), 0.08, "#b0a89f", seed=21)


@model("meteor")
def meteor():
    head = Vector((-0.3, 0, 0.2))
    d = Vector((0.75, 0, 0.62))
    s = Vector((-0.62, 0, 0.75))
    ball(0.19, head + d * 0.04, ORANGE)
    rock(head - d * 0.08 + Vector((0, -0.06, 0)), 0.16, "#7b3f36", seed=5, sub=2, jag=0.1)
    for u, v, r in ((-0.05, 0.02, 0.035), (0.05, -0.05, 0.025), (-0.01, -0.09, 0.02), (0.03, 0.07, 0.022)):
        ball(r, head - d * 0.08 + Vector((u, -0.205, v)), "#4e2620", scale=(1, 0.5, 1), sides=8)
    for off, ln, r, col in (
        (0.0, 0.95, 0.15, "#f4511e"),
        (0.13, 0.75, 0.08, RED),
        (-0.13, 0.7, 0.08, RED),
        (0.05, 0.55, 0.07, GOLD),
        (-0.07, 0.45, 0.06, YELLOW),
    ):
        a = head + s * off + d * 0.05
        y = Vector((0, -0.1 if col in (GOLD, YELLOW) else 0, 0))
        tail(a + y, a + d * ln + s * off * 0.9 + y, r, 0.004, col, 10)


@model("milky way")
def milky_way():
    rock((-0.22, 0, 0.02), 0.25, "#37343c", (1.3, 0.8, 0.6), seed=2)
    rock((0.14, 0.03, 0.0), 0.2, "#46424c", (1.5, 0.8, 0.55), seed=8)
    pts = [
        (-0.35, 0, 0.08),
        (-0.3, 0, 0.28),
        (-0.14, 0, 0.42),
        (0.02, 0, 0.55),
        (0.1, 0, 0.72),
        (0.26, 0, 0.84),
        (0.44, 0, 0.92),
    ]
    tube(pts, [0.06, 0.1, 0.14, 0.11, 0.15, 0.11, 0.015], "#3949ab", 14)
    tube([(x + 0.01, -0.07, z) for x, y, z in pts], [0.02, 0.055, 0.085, 0.07, 0.095, 0.065, 0.01], "#9575cd", 10)
    tube([(x + 0.02, -0.135, z) for x, y, z in pts], [0.008, 0.018, 0.035, 0.028, 0.04, 0.025, 0.005], "#e1bee7", 8)
    for i, (x, z, r, y) in enumerate(
        (
            (-0.3, 0.3, 0.05, -0.15),
            (-0.08, 0.43, 0.07, -0.18),
            (0.01, 0.62, 0.04, -0.14),
            (0.15, 0.73, 0.065, -0.18),
            (0.3, 0.88, 0.04, -0.13),
            (-0.2, 0.45, 0.03, -0.12),
            (0.2, 0.67, 0.035, -0.15),
            (-0.27, 0.19, 0.03, -0.12),
        )
    ):
        star(x, y - 0.03, z, r * 1.5, 0.025, ("#fff59d", "#ffffff", "#ffd54f")[i % 3])
        rod((x, y - 0.03, z), (x, -0.05, z), 0.008, "#9575cd", 6)


def crescent(r, n=20):
    """A crescent opening up and right."""
    # inner circle centre (dx, dz), and where the two circles cross
    dx, dz = 0.42 * r, 0.3 * r
    d = math.hypot(dx, dz)
    ri = 0.78 * r
    base = math.atan2(dz, dx)
    half = math.acos((r * r + d * d - ri * ri) / (2 * r * d))
    out = [
        (r * math.cos(a), r * math.sin(a))
        for a in (base + half + (2 * math.pi - 2 * half) * i / (n * 2) for i in range(n * 2 + 1))
    ]
    p0, p1 = out[-1], out[0]
    a0 = math.atan2(p0[1] - dz, p0[0] - dx)
    a1 = math.atan2(p1[1] - dz, p1[0] - dx)
    while a1 > a0:
        a1 -= 2 * math.pi
    for i in range(1, n):
        a = a0 + (a1 - a0) * i / n
        out.append((dx + ri * math.cos(a), dz + ri * math.sin(a)))
    return out


@model("moon")
def moon():
    extrude(crescent(0.3), 0.11, "#ffe082")
    for x, z, r in ((-0.2, 0.02, 0.035), (-0.09, -0.18, 0.045), (0.08, -0.23, 0.022), (-0.15, 0.16, 0.022)):
        disc(x, -0.056, z, r, 0.008, "#f2c14e", 14)


@model("mount fuji")
def mount_fuji():
    cone_peak(0, 0, 0.7, 0.78, "#3f6fb5", "#ffffff", 0.4, sides=18, top=0.13, seed=3, jag=0.02)
    cyl(0.085, 0.012, (0, 0, 0.792), "#8fa9c9", sides=18)
    for i, (x, y, r) in enumerate(
        (
            (-0.55, -0.42, 0.15),
            (-0.35, -0.55, 0.12),
            (0.45, -0.48, 0.16),
            (0.62, -0.33, 0.12),
            (0.22, -0.62, 0.1),
            (-0.63, -0.25, 0.1),
        )
    ):
        cut_ball(r, (x, y, 0.06), LIGHT if i % 2 else WHITE, 0.0, (1.4, 0.9, 0.7), 12)


@model("mountain")
def mountain():
    cyl(0.78, 0.05, (0, 0, 0.025), "#6fa843", sides=24)
    cone_peak(0.06, 0.08, 0.55, 0.85, "#8d6450", snow="#f7fafc", snowfrac=0.34, sides=10, seed=11, z0=0.03, jag=0.14)
    cone_peak(-0.3, -0.06, 0.4, 0.54, "#a98268", snow="#f7fafc", snowfrac=0.28, sides=8, seed=4, z0=0.03, jag=0.14)
    cone_peak(0.38, -0.08, 0.35, 0.42, "#6d4c41", sides=7, seed=9, z0=0.03, jag=0.18)
    for x, y, h in (
        (-0.6, -0.25, 0.2),
        (-0.45, -0.45, 0.15),
        (0.55, -0.38, 0.22),
        (0.42, -0.53, 0.15),
        (0.66, -0.18, 0.16),
        (-0.05, -0.6, 0.12),
    ):
        pine(x, y, 0.04, h)


@model("night with stars")
def night_with_stars():
    box((1.0, 0.36, 0.05), (0, 0, 0.025), "#14213d")
    towers = [
        (-0.36, 0.16, 0.34, "#1e4a8a"),
        (-0.18, 0.17, 0.55, "#4a7fa8"),
        (0.02, 0.18, 0.72, "#23386e"),
        (0.21, 0.17, 0.46, "#1e4a8a"),
        (0.39, 0.15, 0.6, "#2b3f7c"),
    ]
    for i, (x, w, h, col) in enumerate(towers):
        y = 0.04 if i % 2 else -0.04
        box((w, 0.18, h), (x, y, 0.04 + h / 2), col)
        for row in range(int((h - 0.08) / 0.085)):
            for c in (-1, 0, 1):
                if (row * 3 + c + i) % 4:
                    box((0.028, 0.012, 0.04), (x + c * 0.045, y - 0.092, 0.11 + row * 0.085), "#ffe57f")
    extrude(crescent(0.13), 0.05, "#fff3b0", (0.27, 0.02, 0.85), bevel=0.012)
    rod((0.21, 0.04, 0.46), (0.21, 0.02, 0.76), 0.006, "#23386e", 6)
    for x, z, r, bx, bz in (
        (-0.38, 0.62, 0.065, -0.36, 0.36),
        (-0.21, 0.82, 0.05, -0.18, 0.57),
        (0.0, 0.94, 0.055, 0.02, 0.74),
        (0.44, 0.76, 0.04, 0.42, 0.62),
    ):
        rod((bx, 0, bz), (x, 0, z), 0.006, "#23386e", 6)
        star(x, 0, z, r, 0.03, "#ffd54f")


@model("rain cloud")
def rain_cloud():
    cloud(z=0.34, s=0.8, colour="#6f7d8c", under="#4a5666")
    for x in (-0.28, -0.14, 0.0, 0.14, 0.28):
        drop(x, 0, 0.17, 0.045, "#2196f3")


def band(r0, r1, depth, colour, a0=0, a1=180, at=(0, 0, 0), n=36):
    outer = [
        (r1 * math.cos(math.radians(a0 + (a1 - a0) * i / n)), r1 * math.sin(math.radians(a0 + (a1 - a0) * i / n)))
        for i in range(n + 1)
    ]
    inner = [(u * r0 / r1, v * r0 / r1) for u, v in outer]
    extrude(outer + inner[::-1], depth, colour, at)


@model("rainbow")
def rainbow():
    cols = ["#f4511e", "#ff9800", "#fdd835", "#8bc34a", "#29b6f6", "#7e6cf0"]
    for i, c in enumerate(cols):
        r1 = 0.6 - i * 0.055
        band(r1 - 0.056, r1, 0.11 - (i % 2) * 0.004, c)


def annulus(r0, r1, th, colour, at, rot, n=48):
    prof = [(r0, -th / 2), (r1, -th / 2), (r1, th / 2), (r0, th / 2), (r0, -th / 2)]
    lathe(prof, colour, at, sides=n, rot=rot)


@model("ringed planet")
def ringed_planet():
    r = 0.25
    tilt = (14, -18, 0)
    cols = ["#d98a4e", "#f0b36d", "#e59a5c", "#f7d194", "#eaa866", "#a8c9a0", "#f2bd7c", "#d98a4e"]
    for i, c in enumerate(cols):
        a0, a1 = -90 + i * 22.5, -90 + (i + 1) * 22.5
        prof = [(max(0, r * math.cos(math.radians(a))), r * math.sin(math.radians(a))) for a in (a0, (a0 + a1) / 2, a1)]
        prof = [(0 if p[0] < 1e-6 else p[0], p[1]) for p in prof]
        lathe(prof, c, sides=28, rot=tilt)
    # spoke disc hidden inside the planet out to the inner ring, so the rings are held
    annulus(0.2, 0.33, 0.006, "#8d7a66", (0, 0, 0), tilt)
    annulus(0.32, 0.4, 0.02, "#7fc3e8", (0, 0, 0), tilt)
    annulus(0.41, 0.46, 0.02, "#b3dcf2", (0, 0, 0), tilt)
    annulus(0.39, 0.42, 0.008, "#5d8fb0", (0, 0, 0), tilt)


@model("rock")
def plain_rock():
    rock((0, 0, 0.2), 0.3, "#8d827a", (1.15, 0.9, 0.85), seed=12, sub=1, jag=0.22)
    rock((0.2, -0.08, 0.12), 0.18, "#726963", seed=5)
    rock((-0.17, -0.1, 0.24), 0.17, "#a1968c", seed=15)


@model("shooting star")
def shooting_star():
    c = Vector((-0.22, 0, 0.25))
    d = Vector((0.72, 0, 0.69))
    s = Vector((-0.69, 0, 0.72))
    star(c.x, -0.02, c.z, 0.27, 0.11, YELLOW, rot=(0, 0, 0))
    for off, ln, r, col in ((0.0, 0.88, 0.075, "#fff3b0"), (0.11, 0.7, 0.04, "#d9c8b8"), (-0.11, 0.7, 0.04, "#b39ddb")):
        a = c + s * off * 0.6 + Vector((0, 0.03, 0))
        tail(a, a + d * ln + s * off * 1.3, r, 0.003, col, 8)


def alpine(peaks, base, snowfrac, trees=True):
    for x, y, rad, h, col, seed in peaks:
        cone_peak(x, y, rad, h, col, "#ffffff", snowfrac, sides=8, seed=seed, z0=0.03, jag=0.18)
    cyl(0.78, 0.05, (0, 0, 0.025), base, sides=24)


@model("snow-capped mountain")
def snow_capped():
    alpine(
        [
            (-0.15, 0.08, 0.55, 0.85, "#7b8791", 2),
            (0.28, 0.02, 0.46, 0.64, "#90a4b4", 6),
            (-0.42, -0.08, 0.33, 0.38, "#6d7780", 8),
        ],
        "#7cb342",
        0.4,
    )
    for x, y, h in (
        (-0.6, -0.27, 0.19),
        (-0.48, -0.42, 0.14),
        (0.58, -0.32, 0.22),
        (0.44, -0.5, 0.16),
        (0.05, -0.6, 0.11),
        (-0.2, -0.56, 0.13),
    ):
        pine(x, y, 0.04, h)


@model("snowy mountain")
def snowy():
    cone_peak(-0.18, 0, 0.5, 0.88, "#546e7a", "#f4f8fb", 0.7, sides=8, seed=21, jag=0.12)
    cone_peak(0.26, -0.02, 0.45, 0.66, "#546e7a", "#f4f8fb", 0.66, sides=8, seed=17, jag=0.12)
    for _i, (x, y, r) in enumerate(((-0.5, -0.25, 0.14), (-0.2, -0.45, 0.17), (0.18, -0.43, 0.15), (0.5, -0.27, 0.13))):
        cut_ball(r, (x, y, 0.02), "#e3eef5", 0.0, (1.5, 1, 0.6), 12)


@model("snowflake")
def snowflake():
    flake(0, 0, 0, 0.4, 0.045, "#81c7f5", branches=False)
    for k in range(6):
        a = math.radians(k * 60 + 90)
        d = Vector((math.cos(a), 0, math.sin(a)))
        for at, ln in ((0.19, 0.11), (0.29, 0.085)):
            base = d * at
            for side in (-1, 1):
                b = a + side * math.radians(55)
                rod(base, base + Vector((math.cos(b), 0, math.sin(b))) * ln, 0.022, "#a9dcfa", 6)
        ball(0.038, d * 0.4, "#e1f5fe", scale=(1, 0.8, 1), sides=8)
    cyl(0.1, 0.065, (0, 0, 0), "#d6f0ff", axis="y", sides=6)


@model("snowman without snow")
def snowman():
    w, k = "#e8eaed", "#2b2b2b"
    ball(0.36, (0, 0, 0.33), w, sides=20)
    ball(0.25, (0, 0, 0.81), w, sides=20)
    for x in (-0.085, 0.085):
        ball(0.03, (x, -0.232, 0.87), k, sides=8)
    tube([(0, -0.22, 0.81), (0, -0.42, 0.79)], [0.042, 0.003], "#fb8c00", 10)
    tube(
        [
            (x, -math.sqrt(max(0, 0.25**2 - x * x - (z - 0.81) ** 2)), z)
            for x, z in ((-0.1, 0.745), (-0.05, 0.71), (0, 0.7), (0.05, 0.71), (0.1, 0.745))
        ],
        0.012,
        k,
        6,
    )
    for z in (0.52, 0.39, 0.26):
        ball(0.033, (0, -math.sqrt(0.36**2 - (z - 0.33) ** 2), z), k, sides=8)
    cyl(0.23, 0.03, (0, 0, 1.025), k, sides=24)
    cyl(0.155, 0.27, (0, 0, 1.17), "#424242", sides=24)
    cyl(0.159, 0.055, (0, 0, 1.065), "#c62828", sides=24)
    for s in (-1, 1):
        tube([(s * 0.3, 0, 0.5), (s * 0.5, 0, 0.64), (s * 0.66, 0, 0.73)], [0.028, 0.022, 0.014], "#5d4037", 8)
        rod((s * 0.52, 0, 0.652), (s * 0.55, 0, 0.8), 0.014, "#5d4037", 6)


def twinkle(x, y, z, r, depth, colour):
    pts = []
    for q in range(4):
        a = math.radians(q * 90)
        rr = r if q % 2 else r * 0.72
        pts.append((rr * math.cos(a), rr * math.sin(a)))
        b = a + math.pi / 4
        pts.append((r * 0.2 * math.cos(b), r * 0.2 * math.sin(b)))
    extrude(pts, depth, colour, (x, y, z), bevel=depth * 0.2)


@model("sparkles")
def sparkles():
    twinkle(0.1, 0, 0.3, 0.32, 0.07, YELLOW)
    twinkle(-0.21, 0, 0.14, 0.18, 0.05, "#fbc02d")
    twinkle(-0.15, 0, 0.52, 0.12, 0.04, GOLD)


@model("star")
def plain_star():
    outline = star_outline(5, 0.3, 0.15)
    n = len(outline)
    bm = bmesh.new()
    rim_f = [bm.verts.new((u, -0.025, v)) for u, v in outline]
    rim_b = [bm.verts.new((u, 0.025, v)) for u, v in outline]
    f, b = bm.verts.new((0, -0.095, 0)), bm.verts.new((0, 0.095, 0))
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((rim_f[i], rim_f[j], f))
        bm.faces.new((rim_b[j], rim_b[i], b))
        bm.faces.new((rim_f[i], rim_b[i], rim_b[j], rim_f[j]))
    _add(bm, "#fdcf2e", "star")


@model("sun")
def the_sun():
    sun(0, 0, 0, 0.27, rays=12, depth=0.13, colour="#ffca28", ray="#ffa000")
    face = "#6d3b17"
    for x in (-0.095, 0.095):
        ball(0.03, (x, -0.066, 0.045), face, scale=(1, 0.5, 1), sides=10)
        tube(arc((x, -0.07, 0.065), 0.05, 140, 40), 0.009, face, 6)
    tube([(0.0, -0.068, 0.045), (-0.02, -0.078, -0.02), (0.025, -0.072, -0.035)], 0.012, "#e65100", 8)
    tube(arc((0, -0.068, -0.02), 0.12, 230, 310), 0.014, face, 8)
    for x in (-0.16, 0.16):
        ball(0.04, (x, -0.06, -0.045), "#ff8a65", scale=(1, 0.25, 0.7), sides=10)


@model("sun behind cloud")
def sun_cloud():
    sun(-0.17, 0.1, 0.45, 0.2, rays=10)
    cloud(x=0.08, y=-0.03, z=0.08, s=0.75)


@model("sun behind large cloud")
def sun_large_cloud():
    sun(-0.27, 0.15, 0.55, 0.15, rays=10)
    cloud(x=0.07, y=-0.04, z=0.05, s=1.05)


@model("sun behind rain cloud")
def sun_rain_cloud():
    sun(-0.2, 0.11, 0.7, 0.18, rays=10)
    cloud(x=0.07, y=-0.03, z=0.34, s=0.72, colour="#a9b7c2", under="#738696")
    for i, x in enumerate((-0.12, 0.07, 0.26)):
        drop(x, -0.03, 0.2 - (i % 2) * 0.12, 0.048, "#29a3ef", 14)


@model("sun behind small cloud")
def sun_small_cloud():
    sun(0, 0.06, 0.45, 0.28, rays=10)
    cloud(x=0.2, y=-0.11, z=0.18, s=0.52)


def half_disc(r, depth, colour, at, n=24):
    extrude(
        [(r * math.cos(math.pi * i / n), r * math.sin(math.pi * i / n)) for i in range(n + 1)],
        depth,
        colour,
        at,
        bevel=0.008,
    )


def rising(z, r, rays, length, y=0.0):
    half_disc(r, 0.11, "#fff176", (0, y, z))
    half_disc(r * 1.14, 0.08, "#ffb300", (0, y, z))
    for k in range(rays):
        a = 14 + k * (152 / (rays - 1))
        band(
            r * 1.1,
            r * length * (1 if k % 2 == 0 else 0.84),
            0.045,
            "#ffca28" if k % 2 == 0 else "#ff8f00",
            a - 5,
            a + 5,
            (0, y, z),
            2,
        )


@model("sunrise")
def sunrise():
    cyl(0.55, 0.09, (0, 0, 0.045), "#26b5d8", sides=32)
    rising(0.085, 0.22, 9, 2.1, 0.08)
    for _i, (w, y) in enumerate(((0.36, -0.08), (0.27, -0.19), (0.17, -0.3), (0.08, -0.4))):
        box((w, 0.05, 0.016), (0, y, 0.093), "#fff59d")
    for x, y in ((-0.35, -0.15), (0.33, -0.22), (0.38, 0.0), (-0.3, 0.1)):
        box((0.14, 0.03, 0.012), (x, y, 0.092), "#d6f6ff")


@model("sunrise over mountains")
def sunrise_mountains():
    cyl(0.68, 0.06, (0, 0, 0.03), "#3e2430", sides=28)
    rising(0.24, 0.23, 9, 2.2, 0.1)
    box((0.2, 0.08, 0.22), (0, 0.1, 0.15), "#5d3440")
    for x, y, rad, h, col, seed in (
        (-0.34, -0.02, 0.34, 0.55, "#6d3b47", 3),
        (0.35, -0.02, 0.34, 0.5, "#6d3b47", 5),
        (-0.13, -0.15, 0.25, 0.27, "#4a2733", 7),
        (0.15, -0.17, 0.24, 0.24, "#4a2733", 9),
    ):
        cone_peak(x, y, rad, h, col, sides=7, seed=seed, z0=0.03, jag=0.2)


@model("sunset")
def sunset():
    box((1.0, 0.4, 0.05), (0, 0, 0.025), "#5b1a3a")
    # the low sun, sinking behind the skyline
    disc(0.17, 0.1, 0.5, 0.29, 0.07, "#ff9800")
    disc(0.17, 0.064, 0.5, 0.23, 0.012, "#ffd54f")
    towers = [
        (-0.36, 0.17, 0.4, "#c2482f"),
        (-0.17, 0.18, 0.68, "#9c2746"),
        (0.03, 0.17, 0.34, "#e0663a"),
        (0.22, 0.18, 0.46, "#7b1d48"),
        (0.4, 0.15, 0.3, "#a93245"),
    ]
    for i, (x, w, h, col) in enumerate(towers):
        y = 0.02 if i % 2 else -0.05
        box((w, 0.16, h), (x, y, 0.04 + h / 2), col)
        for row in range(int((h - 0.06) / 0.08)):
            for c in (-1, 0, 1):
                if (row * 3 + c + i) % 5:
                    box((0.028, 0.012, 0.04), (x + c * 0.047, y - 0.082, 0.1 + row * 0.08), "#ffcc66")


@model("tornado")
def tornado():
    prof = [(0.03, 0.02), (0.06, 0.16), (0.09, 0.32), (0.16, 0.5), (0.27, 0.66), (0.36, 0.8)]

    def shift(z):
        return 0.07 * math.sin(z * 8.5)

    def radius(z):
        for (r0, z0), (r1, z1) in itertools.pairwise(prof):
            if z <= z1:
                return r0 + (r1 - r0) * (z - z0) / (z1 - z0)
        return prof[-1][0]

    zs = [0.02 + 0.78 * i / 24 for i in range(25)]
    tube([(shift(z), 0, z) for z in zs], [radius(z) * 0.78 for z in zs], "#b6c5cd", 18)
    n = 260
    pts, radii = [], []
    for i in range(n + 1):
        t = i / n
        z = 0.04 + 0.76 * t
        a = t * math.pi * 2 * 8
        r = radius(z) * 0.86
        pts.append((shift(z) + r * math.cos(a), r * math.sin(a), z))
        radii.append(0.012 + 0.035 * t)
    tube(pts, radii, "#e4ecf0", 6)
    ball(0.33, (shift(0.8), 0, 0.81), "#d3dee3", scale=(1, 1, 0.2), sides=20)
    ball(0.2, (shift(0.8), 0, 0.85), "#eef2f4", scale=(1, 1, 0.3), sides=16)
    for x, y, r in ((0.0, 0, 0.07), (-0.09, -0.02, 0.05), (0.11, 0.02, 0.055), (0.03, -0.08, 0.045)):
        cut_ball(r, (x + shift(0.02), y, 0.02), "#a9b8bf", 0.0, (1, 1, 0.8), 10)


@model("umbrella with rain drops")
def umbrella():
    R, H, z0, n = 0.52, 0.27, 0.66, 8

    def point(a, t, sag):
        r = R * t
        return (r * math.cos(a), r * math.sin(a), z0 + H * (1 - t * t) + sag)

    for k in range(n):
        bm = bmesh.new()
        a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
        rows = []
        for j in range(1, 6):
            t = j / 5
            rows.append(
                [
                    bm.verts.new(
                        point(
                            a0 + (a1 - a0) * i / 4,
                            t * (1 - 0.1 * math.sin(math.pi * i / 4) * (j == 5)),
                            0.015 * math.sin(math.pi * i / 4) * t,
                        )
                    )
                    for i in range(5)
                ]
            )
        top = bm.verts.new((0, 0, z0 + H))
        for i in range(4):
            bm.faces.new((top, rows[0][i], rows[0][i + 1]))
        for a, b in itertools.pairwise(rows):
            for i in range(4):
                bm.faces.new((a[i], b[i], b[i + 1], a[i + 1]))
        bmesh.ops.solidify(bm, geom=list(bm.faces), thickness=0.012)
        _add(bm, "#5546d8" if k % 2 else "#8d7cf2", "panel")
        rod(point(a0, 0.97, -0.008), point(a0, 1.04, -0.012), 0.01, "#37474f", 6)
    pole = "#4f7f86"
    rod((0, 0, 0.14), (0, 0, z0 + H + 0.08), 0.017, pole)
    tube([(0, 0, 0.16), *arc((0.085, 0, 0.12), 0.085, 180, 360)], 0.028, "#35646b", 10)
    for a, t in ((-90, 0.62), (-35, 0.85), (-145, 0.85), (20, 0.5), (160, 0.5), (90, 0.75)):
        x, y, z = point(math.radians(a), t, 0.01)
        drop(x, y, z + 0.036, 0.036, "#4fc3f7")
    drop(-0.24, -0.1, 1.08, 0.033)
    drop(0.22, -0.05, 1.12, 0.033)


@model("volcano")
def volcano():
    base, mouth, h = 0.7, 0.2, 0.55
    cone_peak(0, 0, base, h, "#6d544a", sides=32, top=mouth, jag=0.0)
    lava, hot = "#ff5722", "#ffa000"
    cyl(mouth * 0.93, 0.03, (0, 0, h + 0.008), hot, sides=32)
    torus(mouth * 0.95, 0.03, (0, 0, h + 0.008), lava, sides=32)
    # broad flows lying on the slope
    for deg, ln, wide in ((-95, 0.95, 0.1), (-40, 0.6, 0.075), (-150, 0.72, 0.08), (30, 0.8, 0.08), (140, 0.65, 0.08)):
        pts, radii = [], []
        for i in range(9):
            f = ln * i / 8
            a = math.radians(deg) + 0.11 * math.sin(i * 1.4)
            rr = mouth + (base - mouth) * f + 0.004
            pts.append((rr * math.cos(a), rr * math.sin(a), h * (1 - f) + 0.006))
            radii.append(wide * 0.5 * (1 - 0.4 * i / 8))
        tube(pts, radii, lava, 10)
        ball(wide * 0.42, pts[-1], lava, sides=10)
    cyl(0.12, 0.26, (0, 0, h + 0.14), hot, r2=0.05, sides=12)
    for x, z, r in ((-0.17, 0.74, 0.04), (0.19, 0.72, 0.035), (-0.11, 0.86, 0.028), (0.12, 0.85, 0.03)):
        rod((0, 0, h + 0.05), (x, 0, z), 0.012, hot)
        ball(r, (x, 0, z), lava, sides=10)
    rod((0, 0, h + 0.2), (0, 0, 0.95), 0.03, "#8d8684")
    for x, y, z, r in ((0, 0, 0.98, 0.11), (-0.11, 0.02, 1.07, 0.1), (0.1, 0.02, 1.11, 0.12), (0.02, 0, 1.19, 0.11)):
        ball(r, (x, y, z), "#9e9896", sides=12)


@model("water wave")
def water_wave():
    body = [
        (-0.68, 0.0),
        (0.66, 0.0),
        (0.45, 0.07),
        (0.27, 0.19),
        (0.19, 0.34),
        (0.21, 0.46),
        (0.29, 0.52),
        (0.39, 0.51),
        (0.43, 0.45),
        (0.47, 0.56),
        (0.4, 0.68),
        (0.25, 0.75),
        (0.07, 0.75),
        (-0.11, 0.66),
        (-0.26, 0.48),
        (-0.4, 0.27),
        (-0.53, 0.12),
    ]
    extrude(body, 0.34, "#1b6fa8", bevel=0.035)
    extrude(
        [
            (-0.42, 0.04),
            (0.22, 0.04),
            (0.08, 0.2),
            (0.07, 0.4),
            (0.15, 0.55),
            (0.3, 0.6),
            (0.2, 0.66),
            (0.03, 0.63),
            (-0.12, 0.5),
            (-0.25, 0.27),
        ],
        0.36,
        "#35c4ea",
    )
    crest = [(-0.23, 0.5), (-0.11, 0.66), (0.07, 0.755), (0.25, 0.755), (0.4, 0.685), (0.475, 0.56), (0.44, 0.45)]
    for y in (-0.13, 0.0, 0.13):
        tube([(x, y, z) for x, z in crest], [0.012, 0.035, 0.05, 0.052, 0.05, 0.04, 0.012], "#eefaff", 8)
    for x, z, r in ((0.44, 0.45, 0.045), (0.46, 0.55, 0.05), (0.37, 0.69, 0.05)):
        for y in (-0.09, 0.07):
            ball(r, (x, y, z), "#ffffff", sides=8)


@model("wind face")
def wind_face():
    skin, line, hair, blue = "#b3e5fc", "#1976d2", "#e8f7ff", "#4fc3f7"
    ball(0.25, (-0.25, 0, 0.3), skin, sides=20)
    ball(0.14, (-0.11, -0.09, 0.22), skin, sides=16)  # puffed cheek
    ball(0.075, (-0.12, -0.19, 0.22), "#81c4f0", scale=(1, 0.5, 0.8), sides=10)
    ball(0.055, (-0.01, -0.03, 0.31), skin, scale=(1.4, 1, 0.9), sides=10)  # nose
    torus(0.04, 0.02, (0.025, -0.07, 0.21), line, axis="x", sides=14, rot=(0, 0, -30))
    cyl(0.04, 0.09, (-0.01, -0.06, 0.21), skin, axis="x", sides=12, rot=(0, 0, -25))
    ball(0.03, (-0.13, -0.21, 0.37), line, scale=(1.2, 0.6, 0.8), sides=10)
    tube([(-0.2, -0.19, 0.41), (-0.13, -0.215, 0.43), (-0.06, -0.19, 0.41)], 0.014, line, 8)
    for x, y, z, r in (
        (-0.27, 0, 0.55, 0.11),
        (-0.4, 0, 0.48, 0.13),
        (-0.46, 0, 0.33, 0.12),
        (-0.45, 0, 0.18, 0.1),
        (-0.14, 0, 0.54, 0.075),
        (-0.33, -0.12, 0.49, 0.08),
    ):
        ball(r, (x, y, z), hair, sides=12)

    def swirl(cx, cz, r, turns, a0, direction, start):
        pts = [start]
        for i in range(25):
            t = i / 24
            a = math.radians(a0 + direction * 360 * turns * t)
            rr = r * (1 - 0.75 * t)
            pts.append((cx + rr * math.cos(a), -0.07, cz + rr * math.sin(a)))
        tube(pts, 0.02, blue, 8)

    swirl(0.3, 0.35, 0.1, 1.3, -90, 1, (0.03, -0.07, 0.21))
    swirl(0.21, 0.09, 0.065, 1.2, 90, -1, (0.03, -0.07, 0.21))
    tube(
        [(0.03, -0.07, 0.21), (0.2, -0.07, 0.19), (0.36, -0.07, 0.2), (0.46, -0.07, 0.17)],
        [0.02, 0.022, 0.018, 0.008],
        blue,
        8,
    )
