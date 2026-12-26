"""Key-concept words: body parts, clothes and animals."""

import itertools
import math
import random

import bmesh
import bpy
from kit import _add, arc, ball, box, cyl, extrude, lathe, mat, model, rod, torus, tube
from mathutils import Vector

SKIN, SKIN_D, NAIL = "#eab08a", "#c98a68", "#f6c9c0"
LIP, LIP_D, INSIDE = "#d8434e", "#a92c3a", "#4a1520"
TOOTH, PINK = "#fbf7ea", "#ee7f8d"
HAIR, BLACK, WHITE = "#6b4128", "#1d1a1a", "#f5f3ee"
BONE = "#efe6cf"


def E(at, radii, colour, rot=(0, 0, 0), sides=16):
    return ball(1, at, colour, scale=radii, sides=sides, rot=rot)


def limb(points, r, colour, sides=10):
    """A tube with rounded joints."""
    radii = list(r) if isinstance(r, (list, tuple)) else [r] * len(points)
    out = [tube(points, radii, colour, sides)]
    for p, rr in zip(points, radii, strict=False):
        out.append(ball(rr * 0.99, p, colour, sides=sides))
    return out


def flat(parts):
    for p in parts:
        if isinstance(p, list):
            yield from flat(p)
        else:
            yield p


def fuse(parts, colour, voxel, tris=1800, smooth=2):
    """Melt overlapping parts into one smooth skin."""
    bpy.context.view_layer.update()
    bm = bmesh.new()
    for o in flat(parts):
        me = o.data.copy()
        me.transform(o.matrix_world)
        bm.from_mesh(me)
        bpy.data.meshes.remove(me)
        bpy.data.objects.remove(o)
    o = _add(bm, colour, "fused")
    r = o.modifiers.new("r", "REMESH")
    r.mode, r.voxel_size = "VOXEL", voxel
    s = o.modifiers.new("s", "SMOOTH")
    s.iterations, s.factor = smooth, 0.6
    bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    o.modifiers.clear()
    o.data = me
    n = sum(len(p.vertices) - 2 for p in me.polygons)
    if n > tris:
        d = o.modifiers.new("d", "DECIMATE")
        d.ratio = tris / n
        bpy.context.view_layer.update()
        o.data = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
        o.modifiers.clear()
    return o


def paint(o, colour, where):
    me = o.data
    me.materials.append(mat(colour))
    slot = len(me.materials) - 1
    for p in me.polygons:
        if where(p.center):
            p.material_index = slot
    return o


def loft(rings, colour, caps=True):
    bm = bmesh.new()
    vs = [[bm.verts.new(p) for p in r] for r in rings]
    n = len(vs[0])
    for a, b in itertools.pairwise(vs):
        for k in range(n):
            bm.faces.new((a[k], a[(k + 1) % n], b[(k + 1) % n], b[k]))
    if caps:
        bm.faces.new(list(reversed(vs[0])))
        bm.faces.new(vs[-1])
    return _add(bm, colour, "loft")


def ring(z, w, d, cx=0.0, cy=0.0, n=32, p=2.4, wave=0.0, waves=10):
    out = []
    for i in range(n):
        t = 2 * math.pi * i / n
        c, s = math.cos(t), math.sin(t)
        k = 1 + wave * math.sin(t * waves)
        out.append(
            (cx + w * k * math.copysign(abs(c) ** (2 / p), c), cy + d * k * math.copysign(abs(s) ** (2 / p), s), z)
        )
    return out


def surf(c, radii, d, out=1.0):
    t = out / math.sqrt(sum((d[i] / radii[i]) ** 2 for i in range(3)))
    return tuple(c[i] + d[i] * t for i in range(3))


# ---------------------------------------------------------------- hands, arms, feet


def finger_parts(base, tip, r):
    mid = tuple((a + b) / 2 for a, b in zip(base, tip, strict=False))
    return limb([base, mid, tip], [r * 1.08, r, r * 0.9], SKIN)


def open_hand(at, s=1.0):
    """A hand hanging down from a wrist at `at`, palm to the front; thumb on +X."""
    x, y, z = at
    parts = [E((x, y, z - 0.045 * s), (0.043 * s, 0.018 * s, 0.05 * s), SKIN)]
    for dx, ln in ((-0.031, 0.06), (-0.01, 0.078), (0.011, 0.082), (0.032, 0.072)):
        parts.append(
            finger_parts((x + dx * s, y, z - 0.07 * s), (x + dx * 1.3 * s, y, z - (0.075 + ln) * s), 0.0098 * s)
        )
    parts.append(finger_parts((x + 0.028 * s, y, z - 0.03 * s), (x + 0.075 * s, y - 0.005, z - 0.085 * s), 0.012 * s))
    return parts


@model("arm")
def arm():
    parts = [
        limb(
            [(-0.12, 0, 0.62), (-0.04, 0, 0.47), (0.02, 0, 0.36), (0.07, 0, 0.24), (0.11, 0, 0.18)],
            [0.055, 0.042, 0.034, 0.036, 0.022],
            SKIN,
            14,
        )
    ]
    parts.append(open_hand((0.11, 0, 0.19)))
    fuse(parts, SKIN, 0.005, 2400)
    # a short t-shirt sleeve says which end is the shoulder
    tube([(-0.138, 0, 0.655), (-0.075, 0, 0.535)], [0.07, 0.058], "#2f7fd0", 18)
    torus(0.056, 0.008, (-0.077, 0, 0.539), "#1f5f9f", rot=(0, 152, 0))


@model("muscle")
def muscle():
    parts = [
        limb(
            [(-0.29, 0, 0.11), (-0.17, 0, 0.11), (-0.08, 0, 0.12), (0.03, 0, 0.11), (0.12, 0, 0.09)],
            [0.07, 0.062, 0.055, 0.052, 0.05],
            SKIN,
            16,
        ),
        E((-0.09, 0, 0.165), (0.105, 0.065, 0.085), SKIN),
        limb(
            [(0.12, 0, 0.09), (0.11, 0, 0.2), (0.07, 0, 0.3), (0.04, 0, 0.35)], [0.055, 0.052, 0.033, 0.029], SKIN, 14
        ),
        E((0.015, 0, 0.385), (0.052, 0.042, 0.048), SKIN),
    ]
    for i in range(4):
        parts.append(limb([(-0.035, -0.012, 0.345 + i * 0.026), (-0.005, -0.038, 0.35 + i * 0.026)], 0.013, SKIN))
    fuse(parts, SKIN, 0.006, 2600, smooth=1)
    for i in range(3):
        tube([(-0.038, -0.028, 0.358 + i * 0.026), (0.0, -0.05, 0.362 + i * 0.026)], 0.003, SKIN_D, 6)
    tube(
        [(-0.165, -0.057, 0.16), (-0.12, -0.064, 0.125), (-0.06, -0.066, 0.122), (-0.015, -0.058, 0.14)],
        0.004,
        SKIN_D,
        6,
    )
    tube([(-0.33, 0, 0.11), (-0.22, 0, 0.11)], [0.085, 0.076], "#d23b3b", 18)


@model("fist")
def fist():
    # knuckles up and to the front, four fingers curled down into the palm, the thumb across them
    fuse(
        [
            E((0, 0.014, 0.077), (0.048, 0.029, 0.042), SKIN),
            limb([(0, 0.016, 0.055), (0, 0.02, -0.04)], [0.036, 0.029], SKIN, 16),
        ],
        SKIN,
        0.003,
        1400,
    )
    for x, h, r in ((-0.036, 0.11, 0.0118), (-0.012, 0.119, 0.0128), (0.012, 0.117, 0.0126), (0.035, 0.108, 0.0112)):
        limb(
            [
                (x, 0.01, h - 0.012),
                (x, -0.024, h),
                (x, -0.038, h - 0.014),
                (x, -0.036, h - 0.043),
                (x, -0.012, h - 0.05),
            ],
            [r, r * 1.14, r, r * 0.95, r * 0.9],
            SKIN,
            14,
        )
    limb(
        [(0.046, 0.008, 0.045), (0.043, -0.033, 0.06), (0.016, -0.051, 0.067), (-0.012, -0.051, 0.068)],
        [0.019, 0.016, 0.0135, 0.0118],
        SKIN,
        14,
    )
    E((-0.012, -0.0622, 0.069), (0.0085, 0.003, 0.0066), NAIL)


@model("finger")
def finger():
    parts = [
        limb(
            [(0, 0, 0.0), (0, 0, 0.038), (0, -0.002, 0.066), (0, 0, 0.092)], [0.0135, 0.0122, 0.0115, 0.0098], SKIN, 14
        ),
        E((0, 0, 0.038), (0.0133, 0.0133, 0.007), SKIN),
    ]
    fuse(parts, SKIN, 0.0012, 1400)
    for z, r in ((0.035, 0.0128), (0.04, 0.0128), (0.066, 0.0118)):
        tube(arc((0, 0, z), r, 215, 325, "xy", 8), 0.0007, SKIN_D, 6)
    E((0, -0.0086, 0.0845), (0.0072, 0.0028, 0.012), NAIL)
    cyl(0.0138, 0.003, (0, 0, -0.001), SKIN_D, sides=18)


@model("fingernail")
def fingernail():
    fuse([limb([(0, 0, 0), (0, 0, 0.04)], [0.0165, 0.015], SKIN, 16)], SKIN, 0.0012, 1200)
    # one big painted nail covering most of the fingertip
    E((0, -0.0118, 0.033), (0.0112, 0.0062, 0.0205), "#d81b60", sides=24)
    E((-0.0035, -0.0174, 0.039), (0.0022, 0.0012, 0.007), "#ff8ab5")
    tube(
        [
            (0.0118 * math.cos(t), -0.0135, 0.033 + 0.0212 * math.sin(t))
            for t in (math.radians(a) for a in range(180, 361, 15))
        ],
        0.0012,
        SKIN_D,
        6,
    )


@model("toe")
def toe():
    """The front of a foot: five toes, big to little."""
    parts = [
        E((0, 0.03, 0.028), (0.05, 0.05, 0.03), SKIN),
        limb([(0, 0.04, 0.03), (0, 0.085, 0.035)], [0.035, 0.032], SKIN),
    ]
    toes = [
        (-0.033, -0.062, 0.0175),
        (-0.006, -0.052, 0.0115),
        (0.015, -0.043, 0.0108),
        (0.033, -0.033, 0.01),
        (0.049, -0.02, 0.0095),
    ]
    for x, y, r in toes:
        parts.append(limb([(x * 0.8, 0.012, 0.024), (x, y, r)], [r * 1.05, r], SKIN))
    fuse(parts, SKIN, 0.0025, 3000, smooth=1)
    for x, y, r in toes:
        E((x, y + 0.003, r * 1.92), (r * 0.62, r * 0.8, r * 0.22), "#d81b60", rot=(-8, 0, 0))


# ---------------------------------------------------------------- head and face


def lips(z=0.0, gap=0.0, w=0.05, upper=LIP, lower=LIP, y=0.0):
    n = 20
    top, bot, top_r, bot_r = [], [], [], []
    for i in range(n + 1):
        u = -1 + 2 * i / n
        env = max(1 - u * u, 0)
        yy = y - 0.012 * env
        bow = 0.0035 * math.exp(-(((abs(u) - 0.3) / 0.18) ** 2)) - 0.002 * math.exp(-((u / 0.14) ** 2))
        top.append((u * w, yy, z + (0.007 + gap) * env**0.8 + bow))
        bot.append((u * w, yy, z - (0.009 + gap) * env**0.8))
        top_r.append(0.0015 + 0.0072 * env**0.5)
        bot_r.append(0.0015 + 0.0095 * env**0.6)
    tube(top, top_r, upper, 12)
    tube(bot, bot_r, lower, 12)


@model("lip")
def lip():
    lips(z=0.025, gap=0.001, upper=LIP_D)
    E((-0.012, -0.022, 0.0135), (0.01, 0.003, 0.0022), "#f59aa0")


@model("mouth")
def mouth():
    gap = 0.024
    lips(z=0.05, gap=gap, w=0.055)
    n = 20
    inner = [
        (0.055 * (-1 + 2 * i / n), 0.05 + gap * max(1 - (-1 + 2 * i / n) ** 2, 0) ** 0.8 + 0.001) for i in range(n + 1)
    ]
    inner += [(x, 0.1 - z) for x, z in reversed(inner[1:-1])]
    extrude(inner, 0.012, INSIDE, at=(0, 0.002, 0))
    for i in range(-3, 3):
        x = (i + 0.5) * 0.0118
        h = 0.05 + gap * (1 - (x / 0.055) ** 2) ** 0.8 - 0.009
        box((0.0108, 0.008, 0.012), (x, -0.007, h), TOOTH, bevel=0.0025)
        box((0.0095, 0.007, 0.008), (x * 0.9, -0.007, 0.1 - h - 0.002), TOOTH, bevel=0.002)
    E((0, -0.006, 0.037), (0.025, 0.008, 0.011), PINK)


@model("tongue")
def tongue():
    lips(z=0.095, gap=0.012, w=0.048)
    E((0, 0.004, 0.095), (0.039, 0.007, 0.017), INSIDE)
    for i in range(-2, 2):
        box((0.0105, 0.007, 0.01), ((i + 0.5) * 0.0115, -0.008, 0.106), TOOTH, bevel=0.002)
    rows = [
        (0.097, 0.0, 0.021, 0.006),
        (0.084, -0.016, 0.026, 0.007),
        (0.065, -0.028, 0.028, 0.008),
        (0.045, -0.031, 0.028, 0.0075),
        (0.028, -0.03, 0.022, 0.006),
        (0.019, -0.029, 0.011, 0.004),
    ]
    loft([ring(z, w, d, cy=y, n=24, p=2.2) for z, y, w, d in rows], PINK)
    tube([(0, -0.024, 0.085), (0, -0.0362, 0.065), (0, -0.0385, 0.045), (0, -0.0355, 0.03)], 0.0016, "#c4566a", 6)


def eye_pair(z, y, x, r, iris="#4a78b5"):
    for s in (1, -1):
        E((s * x, y, z), (r, r * 0.6, r * 0.75), WHITE, sides=12)
        ball(r * 0.45, (s * x, y - r * 0.5, z), iris, sides=10)
        ball(r * 0.22, (s * x, y - r * 0.9, z), BLACK, sides=8)


@model("head")
def head():
    c, r = (0, 0, 0.17), (0.085, 0.092, 0.11)
    fuse(
        [E(c, r, SKIN, sides=28), limb([(0, 0.012, 0.11), (0, 0.015, 0.02)], [0.042, 0.045], SKIN, 16)],
        SKIN,
        0.006,
        1800,
    )
    eye_pair(0.18, -0.085, 0.032, 0.016)
    for s in (1, -1):
        tube([(s * 0.015, -0.09, 0.204), (s * 0.033, -0.087, 0.21), (s * 0.052, -0.076, 0.204)], 0.0035, HAIR, 6)
        E((s * 0.086, 0.005, 0.165), (0.012, 0.018, 0.028), SKIN)
        E((s * 0.092, 0.001, 0.165), (0.007, 0.01, 0.016), SKIN_D)
    limb([(0, -0.089, 0.175), (0, -0.104, 0.147)], [0.007, 0.012], SKIN)
    tube(
        [(-0.028, -0.077, 0.122), (-0.012, -0.0835, 0.115), (0.012, -0.0835, 0.115), (0.028, -0.077, 0.122)],
        0.005,
        LIP,
        8,
    )
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=28, v_segments=18, radius=1)
    bmesh.ops.scale(bm, vec=(0.092, 0.1, 0.117), verts=bm.verts)
    cut = [
        f
        for f in bm.faces
        if f.calc_center_median().z
        < (0.058 if f.calc_center_median().y < -0.02 else 0.01 if f.calc_center_median().y < 0.04 else -0.05)
    ]
    bmesh.ops.delete(bm, geom=cut, context="FACES")
    _add(bm, HAIR, "hair").location = (0, 0.002, 0.172)


@model("moustache")
def moustache():
    for s in (1, -1):
        pts = [
            (0, 0, 0.042),
            (s * 0.02, -0.006, 0.043),
            (s * 0.042, -0.006, 0.032),
            (s * 0.063, -0.003, 0.025),
            (s * 0.082, 0, 0.03),
            (s * 0.093, 0, 0.045),
            (s * 0.086, 0, 0.056),
        ]
        tube(pts, [0.012, 0.021, 0.018, 0.012, 0.0075, 0.005, 0.002], HAIR, 14)
        for dz in (-0.007, 0.005):
            tube(
                [
                    (s * 0.005, -0.014, 0.045 + dz),
                    (s * 0.022, -0.026, 0.043 + dz),
                    (s * 0.043, -0.022, 0.032 + dz * 0.6),
                    (s * 0.064, -0.014, 0.026 + dz * 0.3),
                ],
                [0.001, 0.0022, 0.0018, 0.0008],
                "#8a5a38",
                6,
            )
    ball(0.012, (0, 0, 0.042), HAIR)


@model("beard")
def beard():
    parts = []
    rows = [
        (0.155, 0.07, 3),
        (0.125, 0.075, 6),
        (0.095, 0.072, 6),
        (0.065, 0.058, 5),
        (0.038, 0.038, 4),
        (0.015, 0.012, 2),
    ]
    for z, w, n in rows[1:]:
        for i in range(n):
            x = -w + 2 * w * i / max(n - 1, 1)
            parts.append(E((x, -0.012 * (1 - (x / 0.09) ** 2), z), (0.026, 0.028, 0.03), HAIR))
    for s in (1, -1):
        parts.append(limb([(s * 0.075, 0.01, 0.2), (s * 0.075, 0, 0.12)], [0.012, 0.025], HAIR))
    parts.append(E((0, 0.004, 0.09), (0.07, 0.028, 0.055), HAIR))
    fuse(parts, HAIR, 0.006, 2400, smooth=1)
    E((0, -0.038, 0.105), (0.024, 0.008, 0.01), INSIDE)
    tube([(-0.022, -0.043, 0.101), (0, -0.047, 0.096), (0.022, -0.043, 0.101)], 0.005, LIP, 8)
    for s in (1, -1):
        tube(
            [(0, -0.043, 0.122), (s * 0.022, -0.045, 0.122), (s * 0.044, -0.034, 0.108), (s * 0.058, -0.026, 0.114)],
            [0.009, 0.012, 0.007, 0.002],
            "#4f2e1c",
            10,
        )
    random.seed(3)
    for _ in range(22):
        x, z = random.uniform(-0.06, 0.06), random.uniform(0.035, 0.085)
        x *= min(1, (z - 0.005) / 0.075)
        tube(
            [(x, -0.035, z + 0.012), (x * 1.05, -0.043, z), (x * 1.1, -0.037, z - 0.016)],
            [0.0015, 0.003, 0.001],
            "#8a5a38",
            6,
        )


@model("wig")
def wig():
    c = "#c2541f"
    lathe([(0, 0), (0.075, 0), (0.07, 0.015), (0.022, 0.03), (0.02, 0.15), (0, 0.16)], "#8d6e63")
    E((0, 0, 0.2), (0.068, 0.073, 0.09), "#f1e8da", sides=20)
    random.seed(1)
    parts = [E((0, 0.012, 0.243), (0.084, 0.086, 0.06), c)]
    for k in range(17):
        a = math.radians(-35 + k * 250 / 16)
        x, y = 0.084 * math.cos(a), 0.012 + 0.084 * math.sin(a)
        pts = [(x * 0.7, y * 0.7, 0.275)]
        for i, z in enumerate((0.24, 0.205, 0.17, 0.135, 0.105)):
            f = 1.08 + i * 0.045 + (0.07 if i % 2 else -0.02)
            pts.append((x * f, y * f, z))
        parts.append(limb(pts, [0.02, 0.024, 0.023, 0.022, 0.019, 0.012], c, 8))
    for x in (-0.055, -0.028, 0.0, 0.028, 0.055):
        parts.append(E((x, -0.064, 0.262 - abs(x) * 0.25), (0.022, 0.018, 0.02), c))
    fuse(parts, c, 0.006, 3800, smooth=1)


@model("jaw")
def jaw():
    def curve(t, z, s=1.0):
        return (0.058 * s * math.sin(t), -0.05 * s * math.cos(t) + 0.0, z)

    n = 22
    pts = [curve(math.radians(-100 + 200 * i / n), 0.018) for i in range(n + 1)]
    parts = [tube(pts, 0.0135, BONE, 12)]
    for s in (1, -1):
        e = curve(math.radians(s * 100), 0.018)
        parts.append(limb([e, (s * 0.06, 0.03, 0.052), (s * 0.062, 0.042, 0.085)], [0.0145, 0.014, 0.008], BONE))
        parts.append(limb([(s * 0.059, 0.022, 0.035), (s * 0.058, 0.012, 0.078)], [0.012, 0.004], BONE))
    fuse(parts, BONE, 0.0025, 2200, smooth=1)
    for i in range(14):
        a = -78 + 156 * i / 13
        t = math.radians(a)
        x, y, _ = curve(t, 0)
        w = 0.0085 if abs(a) < 35 else 0.0105
        box(
            (w, 0.009, 0.019),
            (x, y, 0.037),
            WHITE,
            bevel=0.0028,
            rot=(0, 0, math.degrees(math.atan2(0.05 * math.sin(t), 0.058 * math.cos(t)))),
        )


@model("tummy")
def tummy():
    rows = [
        (0.09, 0.125, 0.085, 0.0),
        (0.14, 0.12, 0.098, -0.012),
        (0.19, 0.11, 0.095, -0.012),
        (0.24, 0.108, 0.076, -0.002),
        (0.28, 0.115, 0.075, 0.0),
    ]
    loft([ring(z, w, d, cy=y) for z, w, d, y in rows], SKIN)
    E((0, -0.109, 0.163), (0.011, 0.005, 0.014), "#9c5f45")
    torus(0.015, 0.0035, (0, -0.108, 0.163), SKIN_D, axis="y")
    # a t-shirt pulled up above it, trousers below
    loft(
        [
            ring(z, w, d)
            for z, w, d in ((0.245, 0.122, 0.092), (0.27, 0.125, 0.09), (0.33, 0.135, 0.088), (0.37, 0.12, 0.075))
        ],
        "#f4c430",
    )
    torus(1, 0.04, (0, 0, 0.247), "#d9a514").scale = (0.122, 0.092, 0.2)
    loft([ring(z, w, d) for z, w, d in ((0.0, 0.128, 0.09), (0.06, 0.132, 0.092), (0.108, 0.128, 0.09))], "#3b6ea5")
    loft([ring(z, 0.131, 0.093) for z in (0.098, 0.115)], "#2a5282")
    ball(0.008, (0, -0.093, 0.106), "#cfd8dc")


# ---------------------------------------------------------------- insides


@model("brain")
def brain():
    base, fold = "#ef9aa9", "#c4667b"
    random.seed(7)
    for s in (1, -1):
        c, r = (s * 0.037, 0, 0.075), (0.038, 0.082, 0.055)
        E(c, r, base, sides=24)
        for k, el in enumerate((-12, 14, 40, 66)):
            pts = []
            for i in range(29):
                az = math.radians(-90 + 180 * i / 28)
                e = math.radians(el + 11 * math.sin(i * 1.25 + k * 2 + s))
                d = (s * math.cos(e) * math.cos(az), math.cos(e) * math.sin(az) * 2, math.sin(e))
                pts.append(surf(c, r, d, 1.01))
            tube(pts, 0.0062, base, 6)
            tube([surf(c, r, (p[0] - c[0], p[1] - c[1], p[2] - c[2] - 0.011), 1.0) for p in pts], 0.0022, fold, 5)
    E((0, 0.058, 0.032), (0.042, 0.034, 0.024), "#d77f91")
    for dz in (-0.008, 0.004):
        torus(1, 0.04, (0, 0.058, 0.032 + dz), fold).scale = (0.041, 0.033, 0.04)
    limb([(0, 0.025, 0.04), (0, 0.04, -0.008)], [0.016, 0.01], "#e8b9a8")


@model("lung")
def lung():
    pink = "#e8838c"
    for s in (1, -1):
        rows = [
            (0.0, 0.05, 0.03, 0.07),
            (0.02, 0.062, 0.038, 0.072),
            (0.08, 0.062, 0.042, 0.066),
            (0.14, 0.05, 0.038, 0.055),
            (0.19, 0.033, 0.028, 0.045),
            (0.215, 0.012, 0.012, 0.04),
        ]
        rings = [ring(z, w, d, cx=s * cx, n=28, p=2.1) for z, w, d, cx in rows]
        # the bottom curves up over the diaphragm
        rings[0] = [(x, y, z + max(0, 0.04 - abs(x)) * 0.9) for x, y, z in rings[0]]
        loft(rings, pink)
        for pts in (
            [(s * 0.012, -0.03, 0.135), (s * 0.05, -0.042, 0.11), (s * 0.09, -0.028, 0.098)],
            [(s * 0.05, -0.042, 0.11), (s * 0.06, -0.044, 0.065), (s * 0.085, -0.034, 0.042)],
            [(s * 0.035, -0.037, 0.12), (s * 0.045, -0.035, 0.162)],
        ):
            tube(pts, 0.0038, "#a84455", 6)
        tube(
            [(0, 0, 0.175), (s * 0.014, -0.022, 0.146), (s * 0.02, -0.032, 0.125)], [0.011, 0.009, 0.006], "#c9d6e3", 10
        )
    tube([(0, 0, 0.17), (0, 0, 0.27)], 0.014, "#c9d6e3", 14)
    for i in range(5):
        torus(0.014, 0.0032, (0, 0, 0.19 + i * 0.017), "#8fa6bd")


@model("spine")
def spine():
    n = 19
    pos = []
    for i in range(n):
        f = i / (n - 1)
        y = 0.032 * math.sin(f * math.pi * 2.3 + 0.4)
        pos.append((y, 0.04 + f * 0.56, 1.25 - 0.55 * f))
    for i, (y, z, s) in enumerate(pos):
        cyl(0.03 * s, 0.022, (0, y, z), BONE, sides=14, bevel=0.005)
        for d in (1, -1):
            tube([(d * 0.02 * s, y + 0.012, z), (d * 0.058 * s, y + 0.024, z)], [0.01 * s, 0.006 * s], BONE, 8)
        tube([(0, y + 0.015, z), (0, y + 0.062 * s, z - 0.018)], [0.012 * s, 0.006 * s], BONE, 8)
        if i < n - 1:
            y2, z2, s2 = pos[i + 1]
            rod((0, y, z), (0, y2, z2), 0.022 * s2, "#7fb2d9", 12)
    cyl(0.034, 0.05, (0, pos[0][0] + 0.008, 0.008), BONE, r2=0.045, sides=10)


@model("rib")
def rib():
    """A rib cage."""
    for i in range(9):
        z = 0.31 - i * 0.031
        w = [0.07, 0.098, 0.118, 0.13, 0.138, 0.14, 0.136, 0.128, 0.115][i]
        for s in (1, -1):
            pts = []
            for k in range(17):
                t = math.radians(k * 180 / 16)  # back (0) to front (180)
                end = 0.9 if i < 7 else (0.72 if i == 7 else 0.6)
                t *= end if i >= 7 else 0.95
                pts.append((s * (0.014 + w * math.sin(t)), 0.08 * math.cos(t), z - 0.04 * (t / math.pi)))
            tube(pts, 0.0072, BONE, 8)
            if i < 7:
                tube([pts[-1], (s * 0.008, -0.079, z - 0.03)], 0.0062, "#cfd8c8", 8)
    for i in range(12):
        cyl(0.018, 0.024, (0, 0.082, 0.03 + i * 0.027), BONE, sides=10, bevel=0.004)
    rod((0, 0.082, 0.03), (0, 0.082, 0.33), 0.012, "#cfd8c8")
    limb([(0, -0.08, 0.3), (0, -0.08, 0.11)], [0.018, 0.011], BONE)


# ---------------------------------------------------------------- clothes


def drape(rows, colour, n=48, p=2.4):
    """Rows of (z, half-width, half-depth, ripple)."""
    return loft([ring(z, w, d, n=n, p=p, wave=a, waves=12) for z, w, d, a in rows], colour)


def band(z0, z1, w, d, colour, n=48, p=2.4):
    return loft([ring(z, w, d, n=n, p=p) for z in (z0, z1)], colour)


@model("skirt")
def skirt():
    rows = [
        (0.0, 0.25, 0.19, 0.09),
        (0.09, 0.215, 0.16, 0.08),
        (0.19, 0.17, 0.125, 0.055),
        (0.29, 0.125, 0.095, 0.02),
        (0.33, 0.112, 0.086, 0.0),
    ]
    o = drape(rows, "#d6336c", n=96, p=2.0)
    paint(o, "#ffffff", lambda c: 0.0 < c.z < 0.09 and False)
    band(0.32, 0.37, 0.117, 0.09, "#7a1f45", p=2.0)
    for z, w, d, a in ((0.028, 0.242, 0.183, 0.087), (0.056, 0.23, 0.173, 0.083)):
        tube(ring(z, w, d, n=96, p=2.0, wave=a, waves=12), 0.0055, "#ffffff", 6, closed=True)


def sleeve_tube(points, radii, colour):
    return tube(points, radii, colour, 16)


@model("jumper")
def jumper():
    c, rib_c = "#2e8b57", "#1e5f3b"
    loft([ring(z, w, 0.075, p=3) for z, w in ((0.0, 0.17), (0.25, 0.165), (0.37, 0.19), (0.45, 0.17), (0.49, 0.07))], c)
    band(0.0, 0.05, 0.178, 0.08, rib_c, p=3)
    for s in (1, -1):
        sleeve_tube([(s * 0.14, 0, 0.415), (s * 0.235, 0, 0.29), (s * 0.29, 0, 0.11)], [0.072, 0.05, 0.037], c)
        sleeve_tube([(s * 0.287, 0, 0.122), (s * 0.3, 0, 0.065)], [0.042, 0.038], rib_c)
    torus(0.066, 0.02, (0, 0, 0.49), rib_c)
    cyl(0.055, 0.006, (0, 0, 0.497), "#123d26", sides=24)
    for i in range(-3, 4):
        x = i * 0.033
        for k in range(3):
            tube(
                [
                    (x - 0.016, -0.0745, 0.25 + k * 0.035),
                    (x, -0.075, 0.232 + k * 0.035),
                    (x + 0.016, -0.0745, 0.25 + k * 0.035),
                ],
                0.004,
                "#f4f1de" if k == 1 else "#e9c46a",
                6,
            )
    for i in range(-12, 13):
        y = -0.08 * (1 - abs(i * 0.0135 / 0.178) ** 3) ** (1 / 3)
        rod((i * 0.0135, y, 0.006), (i * 0.0135, y, 0.044), 0.0028, c, 6)


@model("sleeve")
def sleeve():
    path = [(-0.12, 0, 0.44), (-0.07, 0, 0.35), (-0.01, 0, 0.23), (0.06, 0, 0.11), (0.09, 0, 0.065)]
    sleeve_tube(path, [0.095, 0.07, 0.057, 0.043, 0.038], "#2f7fd0")
    sleeve_tube([(0.085, 0, 0.075), (0.125, 0, 0.012)], [0.046, 0.046], WHITE)
    ball(0.011, (0.108, -0.047, 0.044), "#1f4f80", sides=10)
    # the open armhole and the open cuff
    axis = Vector((-0.05, 0, 0.09)).normalized()
    a = Vector(path[0])
    tube([a - axis * 0.004, a + axis * 0.004], 0.082, "#163a63", 20)
    torus(0.092, 0.008, tuple(a + axis * 0.004), "#1f5f9f", rot=(0, -29, 0))
    b = Vector((0.125, 0, 0.012))
    d = Vector((0.04, 0, -0.063)).normalized()
    tube([b - d * 0.002, b + d * 0.003], 0.036, "#163a63", 20)
    tube([path[0], (-0.07, -0.072, 0.35), (-0.01, -0.059, 0.23), (0.06, -0.044, 0.11)], 0.0035, "#1f5f9f", 6)


@model("belt")
def belt():
    leather = "#7a4a24"
    R, h = 0.14, 0.02
    outer = [ring(z, R, R * 0.75, n=64, p=2) for z in (0.0, 0.04)]
    inner = [ring(z, R - 0.009, R * 0.75 - 0.009, n=64, p=2) for z in (0.04, 0.0)]
    loft(outer + inner + [outer[0]], leather, caps=False)
    y = -R * 0.75
    for x0, z0, x1, z1 in (
        (-0.038, -0.007, 0.038, -0.007),
        (-0.038, 0.047, 0.038, 0.047),
        (-0.038, -0.007, -0.038, 0.047),
        (0.038, -0.007, 0.038, 0.047),
    ):
        rod((x0, y - 0.01, z0), (x1, y - 0.01, z1), 0.0065, "#f2c230", metal=0.6)
    rod((-0.038, y - 0.014, h), (0.028, y - 0.017, h), 0.004, "#f2c230", metal=0.6)
    tube(
        [(-0.02, y - 0.004, h), (0.05, y - 0.008, h), (0.085, y + 0.006, h), (0.11, y + 0.02, h)],
        [0.012, 0.012, 0.012, 0.006],
        "#8f5a2e",
        8,
    )
    for x in (0.055, 0.072, 0.089):
        ball(0.0042, (x, y - 0.016 + max(x - 0.05, 0) * 0.42, h), "#2b180b", sides=8)


@model("pocket")
def pocket():
    denim, dark, stitch = "#4a7ab5", "#2f5685", "#f2b134"
    box((0.19, 0.016, 0.2), (0, 0.01, 0.1), dark, bevel=0.004)
    outline = [(-0.068, 0.155), (-0.068, 0.05), (0, 0.018), (0.068, 0.05), (0.068, 0.155)]
    extrude(outline, 0.014, denim, at=(0, -0.008, 0), bevel=0.003)
    for k in (0.9, 0.8):
        pts = [(x * k, -0.0165, 0.095 + (z - 0.095) * k) for x, z in outline]
        tube(pts, 0.0018, stitch, 6, closed=True)
    for x in (-0.062, 0.062):
        ball(0.005, (x, -0.016, 0.148), "#c8823c", sides=10, metal=0.6)
    # a pencil and a red hanky poking out of it
    rod((0.025, 0.0, 0.1), (0.05, 0.0, 0.215), 0.009, "#ffcc22", 8)
    tube([(0.05, 0, 0.215), (0.0545, 0, 0.236)], [0.009, 0.001], "#e8c39a", 8)
    ball(0.0028, (0.0545, 0, 0.235), BLACK)
    extrude(
        [(-0.055, 0.12), (-0.05, 0.19), (-0.033, 0.168), (-0.018, 0.195), (0.0, 0.12)],
        0.006,
        "#d32f2f",
        at=(0, -0.001, 0),
    )
    box((0.19, 0.022, 0.018), (0, 0.01, 0.2), denim, bevel=0.004)


@model("handkerchief")
def handkerchief():
    n = 16
    s = 0.125

    def pt(u, v, lift=0.0):
        r = math.hypot(u, v)
        z = 0.085 * math.exp(-((r / 0.34) ** 2)) + 0.012 * math.sin(3 * math.atan2(v, u)) * min(r, 1)
        k = 1 - 0.12 * math.exp(-((r / 0.6) ** 2))
        return (u * s * k, v * s * k, z + lift)

    g = [-1 + 2 * i / n for i in range(n + 1)]
    verts = [pt(u, v) for v in g for u in g] + [pt(u, v, -0.005) for v in g for u in g]
    off = (n + 1) ** 2
    bm = bmesh.new()
    vs = [bm.verts.new(p) for p in verts]
    edge = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            q = (a, a + 1, a + n + 2, a + n + 1)
            f = bm.faces.new([vs[k] for k in q])
            f.material_index = 1 if i in (1, n - 2) or j in (1, n - 2) else 0
            bm.faces.new([vs[k + off] for k in reversed(q)])
    edge = (
        list(range(n))
        + [n + j * (n + 1) for j in range(n)]
        + [off - 1 - i for i in range(n)]
        + [(n - j) * (n + 1) for j in range(n)]
    )
    for a, b in zip(edge, edge[1:] + edge[:1], strict=False):
        bm.faces.new((vs[a], vs[b], vs[b + off], vs[a + off]))
    o = _add(bm, "#f7f9fc", "cloth")
    o.data.materials.append(mat("#2b7fd4"))


@model("cloak")
def cloak():
    red, lining = "#b3202c", "#5d1018"

    def sheet(rows, open_deg, colour, shrink=1.0):
        n = 40
        rings = []
        for z, w, d, a in rows:
            r = []
            for i in range(n + 1):
                t = math.radians(-90 + open_deg + (360 - 2 * open_deg) * i / n)
                k = (1 + a * math.sin(i * 1.55)) * shrink
                r.append((w * k * math.cos(t), d * k * math.sin(t), z))
            rings.append(r)
        bm = bmesh.new()
        vs = [[bm.verts.new(p) for p in r] for r in rings]
        for a_, b_ in itertools.pairwise(vs):
            for i in range(n):
                bm.faces.new((a_[i], a_[i + 1], b_[i + 1], b_[i]))
        _add(bm, colour, "sheet")
        return rings

    rows = [
        (0.0, 0.36, 0.27, 0.09),
        (0.35, 0.28, 0.21, 0.08),
        (0.65, 0.22, 0.16, 0.045),
        (0.86, 0.19, 0.11, 0.0),
        (0.93, 0.09, 0.075, 0.0),
    ]
    rings = sheet(rows, 38, red)
    sheet(rows, 38, lining, 0.95)
    for i in (0, -1):
        tube([r[i] for r in rings], 0.016, "#f2c230", 8)
    tube(rings[0], 0.01, red, 8)
    # the hood, standing open at the top
    hood = []
    for y, w, h, cz in (
        (-0.075, 0.125, 0.15, 1.04),
        (0.02, 0.14, 0.165, 1.045),
        (0.09, 0.11, 0.13, 1.02),
        (0.13, 0.03, 0.04, 0.95),
    ):
        hood.append([(w * math.cos(t), y, cz + h * math.sin(t)) for t in (2 * math.pi * i / 28 for i in range(28))])
    loft(hood[::1], red, caps=False)
    loft([[(x * 0.9, y + 0.006, 1.04 + (z - 1.04) * 0.9) for x, y, z in r] for r in hood], lining, caps=False)
    ball(0.033, (0, 0.128, 0.95), red)
    tube(hood[0], 0.014, "#f2c230", 8, closed=True)
    tube([(-0.065, -0.07, 0.915), (0, -0.095, 0.895), (0.065, -0.07, 0.915)], 0.01, "#f2c230", 8)
    ball(0.028, (0, -0.1, 0.89), "#f2c230", metal=0.6)


@model("apron")
def apron():
    c, trim = "#e2483d", "#ffffff"
    outline = [
        (-0.23, 0.02),
        (0.23, 0.02),
        (0.2, 0.42),
        (0.11, 0.46),
        (0.095, 0.66),
        (-0.095, 0.66),
        (-0.11, 0.46),
        (-0.2, 0.42),
    ]
    extrude(outline, 0.016, c, bevel=0.004)
    tube([(x, -0.009, z) for x, z in outline], 0.008, trim, 8, closed=True)
    tube(
        [
            (-0.09, 0, 0.65),
            (-0.085, 0.01, 0.76),
            (-0.04, 0.03, 0.82),
            (0.04, 0.03, 0.82),
            (0.085, 0.01, 0.76),
            (0.09, 0, 0.65),
        ],
        0.012,
        trim,
        8,
    )
    for s in (1, -1):
        tube(
            [(s * 0.19, 0, 0.415), (s * 0.28, 0.01, 0.41), (s * 0.34, 0.03, 0.34), (s * 0.33, 0.03, 0.22)],
            0.012,
            trim,
            8,
        )
    box((0.24, 0.012, 0.14), (0, -0.012, 0.23), "#f6d365", bevel=0.004)
    rod((0, -0.02, 0.165), (0, -0.02, 0.298), 0.003, c)
    # a wooden spoon in the pocket
    rod((0.055, -0.016, 0.22), (0.085, -0.016, 0.39), 0.009, "#b9804a")
    E((0.091, -0.016, 0.42), (0.025, 0.01, 0.038), "#b9804a", rot=(0, 10, 0))


@model("pyjamas")
def pyjamas():
    c, stripe = "#8fc1ee", "#24508f"

    def striped(o, step=0.034):
        return paint(o, stripe, lambda p: int((p.x + 2) / step) % 2 == 0)

    def slab(rows, n=80, cx=0.0):
        return loft([ring(z, w, 0.042, cx=cx, n=n, p=4) for z, w in rows], c)

    # top
    striped(slab([(0.43, 0.155), (0.6, 0.148), (0.72, 0.165), (0.79, 0.15), (0.82, 0.06)], n=120))
    for s in (1, -1):
        tube([(s * 0.12, 0, 0.75), (s * 0.21, 0, 0.64), (s * 0.27, 0, 0.47)], [0.065, 0.045, 0.036], c, 24)
        tube([(s * 0.264, 0, 0.49), (s * 0.28, 0, 0.445)], 0.041, WHITE, 16)
        extrude([(0, 0.815), (s * 0.085, 0.825), (s * 0.07, 0.765), (0.004, 0.74)], 0.014, WHITE, at=(0, -0.044, 0))
    for z in (0.71, 0.63, 0.55, 0.47):
        ball(0.015, (0, -0.048, z), "#ffcc22", sides=10)
    # trousers, laid below the top
    striped(slab([(0.33, 0.14), (0.4, 0.142)], n=120))
    for s in (1, -1):
        striped(
            loft(
                [
                    ring(z, w, 0.04, cx=s * cx, n=48, p=4)
                    for z, w, cx in ((0.03, 0.05, 0.095), (0.22, 0.062, 0.08), (0.34, 0.072, 0.069))
                ],
                c,
            ),
            0.028,
        )
        loft([ring(z, 0.055, 0.044, cx=s * 0.096, p=4) for z in (0.0, 0.04)], WHITE)
    band(0.395, 0.432, 0.147, 0.047, WHITE, p=4)


@model("costume")
def costume():
    """A clown costume: ruff, two colours, pompoms and a pointed hat."""
    red, blue, yellow = "#e53935", "#1e63c4", "#ffca28"
    body = loft(
        [
            ring(z, w, d, p=2.2)
            for z, w, d in ((0.33, 0.15, 0.1), (0.45, 0.14, 0.095), (0.6, 0.13, 0.085), (0.7, 0.09, 0.07))
        ],
        red,
    )
    paint(body, blue, lambda p: p.x > 0)
    for s, c, o in ((-1, red, blue), (1, blue, red)):
        tube([(s * 0.07, 0, 0.37), (s * 0.11, 0, 0.21), (s * 0.12, 0, 0.06)], [0.085, 0.095, 0.042], c, 20)
        torus(0.052, 0.022, (s * 0.12, 0, 0.055), yellow)
        tube([(s * 0.09, 0, 0.66), (s * 0.21, 0, 0.55), (s * 0.29, 0, 0.42)], [0.05, 0.066, 0.033], o, 20)
        torus(0.04, 0.017, (s * 0.292, 0, 0.415), yellow, rot=(0, -s * 32, 0))
        for x, z in ((0.09, 0.52), (0.1, 0.23)):
            y = -0.09 if z > 0.4 else -0.095
            cyl(0.025, 0.012, (s * x, y, z), yellow, axis="y", sides=16)
    for z, y in ((0.6, -0.088), (0.51, -0.096), (0.42, -0.103)):
        ball(0.03, (0, y, z), yellow)
    for z, r, a in ((0.71, 0.155, 0.12), (0.735, 0.12, -0.12)):
        loft(
            [
                ring(z - 0.012, r, r * 0.8, p=2, wave=a, waves=12, n=72),
                ring(z + 0.012, r * 0.85, r * 0.68, p=2, wave=a, waves=12, n=72),
            ],
            WHITE,
        )
    lathe([(0, 0), (0.095, 0), (0.004, 0.2), (0, 0.2)], blue, at=(0, 0, 0.742))
    torus(0.093, 0.014, (0, 0, 0.747), yellow)
    ball(0.033, (0, 0, 0.945), red)
    for z, y in ((0.81, -0.065), (0.87, -0.038)):
        ball(0.016, (0, y, z), yellow)


# ---------------------------------------------------------------- animal parts


@model("tail")
def tail():
    """A fox's brush."""
    path = [
        (-0.22, 0, 0.05),
        (-0.16, 0, 0.06),
        (-0.07, 0, 0.09),
        (0.03, 0, 0.14),
        (0.11, 0, 0.21),
        (0.15, 0, 0.29),
        (0.145, 0, 0.37),
        (0.12, 0, 0.42),
    ]
    radii = [0.022, 0.035, 0.065, 0.085, 0.082, 0.062, 0.032, 0.008]
    o = fuse([limb(path, radii, "#d9641e", 16)], "#d9641e", 0.009, 2400)
    paint(o, WHITE, lambda p: p.z > 0.31 + 0.018 * math.sin(p.x * 180 + p.y * 130))
    random.seed(4)
    for i in range(2, 5):
        _x, _, _z = path[i]
        for k in range(9):
            a = 2 * math.pi * (k + 0.5 * (i % 2)) / 9
            d = (Vector(path[i + 1]) - Vector(path[i - 1])).normalized()
            n = Vector((-d.z, 0, d.x)) * math.cos(a) + Vector((0, 1, 0)) * math.sin(a)
            p = Vector(path[i]) + n * radii[i] * 0.82
            tube([p, p + n * 0.026 + d * 0.055], [0.022, 0.001], "#d9641e", 6)


@model("fur")
def fur():
    """A soft shaggy pelt."""
    random.seed(5)
    cols = ["#8a5a32", "#b07a46", "#d3a266"]
    half = [
        (0.0, -0.15),
        (0.045, -0.14),
        (0.06, -0.095),
        (0.14, -0.13),
        (0.165, -0.1),
        (0.11, -0.045),
        (0.105, 0.04),
        (0.17, 0.095),
        (0.145, 0.13),
        (0.065, 0.1),
        (0.035, 0.14),
        (0.0, 0.145),
    ]
    outline = half + [(-x, y) for x, y in reversed(half[1:-1])]
    extrude(outline, 0.018, cols[0], plane="xy", at=(0, 0, 0.009))
    bm = bmesh.new()
    bm.verts.ensure_lookup_table()

    def inside(x, y):
        hit = False
        for (ax, ay), (bx, by) in zip(outline, outline[1:] + outline[:1], strict=False):
            if (ay > y) != (by > y) and x < ax + (bx - ax) * (y - ay) / (by - ay):
                hit = not hit
        return hit

    for j in range(20):
        for i in range(22):
            x = -0.165 + i * 0.0155 + (j % 2) * 0.0075 + random.uniform(-0.003, 0.003)
            y = -0.145 + j * 0.0152 + random.uniform(-0.003, 0.003)
            if not inside(x, y):
                continue
            # darker down the back, pale at the edges
            c = cols[0] if abs(x) < 0.028 else cols[1] if abs(x) < 0.075 else cols[2]
            dx, dy, h = random.uniform(-0.012, 0.012), random.uniform(0.018, 0.042), random.uniform(0.028, 0.05)
            tube(
                [(x, y - 0.006, 0.016), (x * 1.04 + dx * 0.4, y + dy * 0.25, h), (x * 1.09 + dx, y + dy, h * 0.75)],
                [0.0085, 0.0055, 0.0005],
                c,
                5,
            )
    bm.free()


@model("claw")
def claw():
    """One big hooked claw on the end of a furry toe."""
    fuse(
        [
            limb([(0.06, 0, 0.055), (0.025, 0, 0.052)], [0.034, 0.03], "#8a5a32"),
            E((0.02, 0, 0.05), (0.032, 0.029, 0.03), "#8a5a32"),
        ],
        "#8a5a32",
        0.003,
        1200,
    )
    pts = [
        (0.005, 0, 0.055),
        (-0.03, 0, 0.068),
        (-0.065, 0, 0.066),
        (-0.092, 0, 0.048),
        (-0.106, 0, 0.022),
        (-0.107, 0, -0.002),
    ]
    tube(pts, [0.021, 0.0185, 0.0145, 0.01, 0.0055, 0.0004], "#3b3633", 14)
    tube(
        [(x, -r * 0.92, z + r * 0.35) for (x, _, z), r in zip(pts[1:5], [0.0185, 0.0145, 0.01, 0.0055], strict=False)],
        0.0018,
        "#8d857e",
        6,
    )
    E((0.015, 0, 0.026), (0.03, 0.022, 0.014), "#4a2f22")
    random.seed(2)
    for k in range(20):
        a = 2 * math.pi * k / 20
        p = (0.012, 0.029 * math.cos(a), 0.052 + 0.029 * math.sin(a))
        tube([p, (-0.016, p[1] * 1.15, 0.052 + (p[2] - 0.052) * 1.15)], [0.006, 0.0005], "#a97242", 5)


@model("hoof")
def hoof():
    coat, horn = "#9a5b30", "#3a302a"
    rows = [
        (0.0, 0.064, 0.072, -0.012),
        (0.01, 0.063, 0.07, -0.012),
        (0.075, 0.047, 0.05, 0.0),
        (0.09, 0.044, 0.046, 0.002),
    ]
    loft([ring(z, w, d, cy=y, p=2.1, n=32) for z, w, d, y in rows], horn)
    tube(ring(0.09, 0.044, 0.046, cy=0.002, p=2.1), 0.006, "#b9a48c", 8, closed=True)
    # fetlock and lower leg
    limb(
        [(0, 0.004, 0.092), (0, 0.022, 0.125), (0, 0.035, 0.16), (0, 0.028, 0.23), (0, 0.022, 0.31)],
        [0.042, 0.034, 0.047, 0.031, 0.035],
        coat,
        16,
    )
    random.seed(8)
    for k in range(26):
        a = 2 * math.pi * k / 26
        x, y = math.cos(a), math.sin(a)
        tube(
            [(x * 0.033, 0.014 + y * 0.033, 0.123), (x * 0.05, 0.006 + y * 0.052, 0.087)], [0.008, 0.001], "#e9d9c0", 6
        )


@model("whisker")
def whisker():
    """A cat's muzzle with long whiskers."""
    fur_c = "#e8953a"
    E((0, 0.045, 0.12), (0.082, 0.062, 0.075), fur_c, sides=24)
    for s in (1, -1):
        E((s * 0.028, -0.008, 0.095), (0.035, 0.028, 0.029), WHITE)
        E((s * 0.035, -0.01, 0.152), (0.019, 0.01, 0.016), "#9ccc3c")
        E((s * 0.035, -0.0195, 0.152), (0.005, 0.003, 0.013), BLACK)
        cyl(0.033, 0.065, (s * 0.052, 0.045, 0.205), fur_c, r2=0.001, sides=8, rot=(0, s * 22, 0))
        for k, (z0, z1) in enumerate(((0.106, 0.15), (0.096, 0.1), (0.086, 0.052))):
            root = (s * (0.033 + 0.004 * k), -0.033, z0)
            tube(
                [root, (s * 0.11, -0.045, (z0 + z1) / 2 + 0.012), (s * 0.21, -0.025, z1)],
                [0.0026, 0.002, 0.0006],
                "#ffffff",
                6,
            )
            ball(0.004, root, "#6d5a4a", sides=8)
    E((0, -0.035, 0.11), (0.016, 0.009, 0.01), "#e06c80")
    tube([(0, -0.037, 0.105), (0, -0.036, 0.087), (-0.018, -0.033, 0.078)], 0.0022, "#6d3b30", 6)
    tube([(0, -0.036, 0.087), (0.018, -0.033, 0.078)], 0.0022, "#6d3b30", 6)
    E((0, 0.005, 0.063), (0.032, 0.025, 0.018), WHITE)


@model("fang")
def fang():
    """A snarl: an upper gum with two long fangs."""

    def gum(z, depth, r, colour):
        return tube(
            [(0.075 * math.sin(t), -0.05 * math.cos(t), z) for t in (math.radians(a) for a in range(-85, 86, 10))],
            r,
            colour,
            12,
        )

    gum(0.11, 0, 0.022, "#d9606e")
    for a in (-72, -55, -16, -5.5, 5.5, 16, 55, 72):
        t = math.radians(a)
        x, y = 0.075 * math.sin(t), -0.052 * math.cos(t)
        tube([(x, y, 0.1), (x, y, 0.072 if abs(a) < 30 else 0.078)], [0.0075, 0.006], TOOTH, 8)
    for s in (1, -1):
        t = math.radians(s * 35)
        x, y = 0.075 * math.sin(t), -0.052 * math.cos(t)
        ball(0.0155, (x, y, 0.096), "#d9606e")
        tube(
            [(x, y - 0.004, 0.1), (x * 1.02, y - 0.012, 0.06), (x * 0.98, y - 0.012, 0.028), (x * 0.9, y - 0.006, 0.0)],
            [0.0145, 0.0115, 0.007, 0.0004],
            TOOTH,
            12,
        )


# ---------------------------------------------------------------- birds and insects


def bird_feet(x, y, top, colour, r):
    for s in (1, -1):
        limb([(s * x, y + r, top), (s * x, y, r)], r, colour, 8)
        for a in (-1, 0, 1):
            limb([(s * x, y, r), (s * x + a * r * 3.5, y - r * 6, r * 0.8)], r * 0.7, colour, 6)
        limb([(s * x, y, r), (s * x, y + r * 4, r * 0.8)], r * 0.7, colour, 6)


def bird_eyes(c, radii, d, r, ring_c=None):
    for s in (1, -1):
        dd = (d[0] * s, d[1], d[2])
        if ring_c:
            ball(r * 1.45, surf(c, radii, dd, 0.95), ring_c, sides=10)
        ball(r, surf(c, radii, dd, 1.03), BLACK, sides=8)


@model("pigeon")
def pigeon():
    grey, pale, dark = "#8d99ae", "#b9c2d0", "#2f3440"
    E((0, 0.015, 0.13), (0.062, 0.11, 0.065), grey, rot=(-14, 0, 0), sides=20)
    E((0, -0.04, 0.125), (0.056, 0.062, 0.062), "#9a8fa8")
    limb([(0, -0.05, 0.14), (0, -0.075, 0.19)], [0.043, 0.031], "#3f8f74", 14)
    limb([(0, -0.068, 0.17), (0, -0.076, 0.19)], [0.036, 0.032], "#7d5a9e", 14)
    head, hr = (0, -0.085, 0.22), (0.033, 0.036, 0.033)
    E(head, hr, "#6c7890")
    bird_eyes(head, hr, (0.85, -0.45, 0.15), 0.0058, "#f2952c")
    tube([(0, -0.113, 0.218), (0, -0.148, 0.207)], [0.011, 0.002], "#3a3a40", 8)
    E((0, -0.119, 0.228), (0.009, 0.009, 0.006), WHITE)
    for s in (1, -1):
        E((s * 0.055, 0.035, 0.14), (0.014, 0.09, 0.038), pale, rot=(-14, 0, 0))
        for k, y in enumerate((0.04, 0.072)):
            tube(
                [
                    (s * 0.064, y - 0.012, 0.163 - k * 0.005),
                    (s * 0.069, y + 0.006, 0.138),
                    (s * 0.06, y + 0.025, 0.112),
                ],
                0.006,
                dark,
                6,
            )
        tube([(s * 0.04, 0.09, 0.125), (s * 0.015, 0.17, 0.092)], [0.017, 0.006], "#5a6478", 8)
    loft(
        [
            [(-w, y, z - 0.006), (w, y, z - 0.006), (w, y, z + 0.006), (-w, y, z + 0.006)]
            for y, w, z in ((0.085, 0.025, 0.11), (0.19, 0.04, 0.082))
        ],
        grey,
    )
    box((0.084, 0.022, 0.014), (0, 0.185, 0.083), dark, rot=(-16, 0, 0))
    bird_feet(0.025, -0.005, 0.085, "#e0525a", 0.0055)


@model("wren")
def wren():
    """Tiny, round, brown, with a barred tail cocked straight up."""
    brown, dark, pale = "#96582e", "#4e2c18", "#e0bd8e"
    E((0, 0.003, 0.046), (0.028, 0.035, 0.028), brown, rot=(-10, 0, 0), sides=20)
    E((0, -0.01, 0.04), (0.024, 0.027, 0.022), pale)
    head, hr = (0, -0.025, 0.07), (0.02, 0.021, 0.019)
    E(head, hr, brown)
    E((0, -0.031, 0.062), (0.015, 0.016, 0.011), pale)
    bird_eyes(head, hr, (0.82, -0.55, 0.12), 0.0036)
    tube([(0, -0.043, 0.069), (0, -0.057, 0.069), (0, -0.069, 0.065)], [0.0045, 0.0025, 0.0005], "#5d4030", 8)
    for s in (1, -1):
        tube(
            [
                surf(head, hr, (s * 0.7, -0.7, 0.55), 1.02),
                surf(head, hr, (s, -0.1, 0.55), 1.02),
                surf(head, hr, (s * 0.6, 0.7, 0.3), 1.02),
            ],
            0.0022,
            "#f3dfbd",
            6,
        )
        E((s * 0.026, 0.01, 0.048), (0.006, 0.027, 0.015), "#7a4522", rot=(-22, 0, 0))
        for k in range(3):
            y = 0.004 + k * 0.011
            tube(
                [(s * 0.031, y - 0.003, 0.056 + k * 0.003), (s * 0.031, y + 0.003, 0.043 + k * 0.004)], 0.0017, dark, 5
            )
    tail_pts = [(0, 0.028, 0.058), (0, 0.042, 0.078), (0, 0.047, 0.103)]
    tube(tail_pts, [0.012, 0.01, 0.008], brown, 10)
    ball(0.008, tail_pts[-1], brown, sides=10)
    for y, z, r in ((0.037, 0.07, 0.011), (0.0435, 0.084, 0.01), (0.046, 0.097, 0.0088)):
        torus(r, 0.0016, (0, y, z), dark, rot=(-22, 0, 0))
    bird_feet(0.011, -0.004, 0.028, "#a9764f", 0.0021)


def insect_wing(root, tip, width, colour, vein):
    a, b = Vector(root), Vector(tip)
    d = b - a
    side = d.cross(Vector((0, 0, 1))).normalized()
    n = d.cross(side).normalized() * 0.008
    pts = []
    for i in range(20):
        t = 2 * math.pi * i / 20
        u = 0.5 - 0.5 * math.cos(t)
        pts.append(a + d * u + side * (width * math.sin(t) * (0.45 + 0.75 * u)))
    k = d.length
    n *= k * 0.6
    loft([[p - n for p in pts], [p + n for p in pts]], colour)
    tube([a, a + d * 0.5 + side * width * 0.3, a + d * 0.92], k * 0.008, vein, 5)
    tube([a, a + d * 0.55 - side * width * 0.3, a + d * 0.85 - side * width * 0.25], k * 0.007, vein, 5)


@model("wasp")
def wasp():
    y_c, k = "#ffcb05", "#1c1a17"
    # abdomen: a pointed, striped teardrop behind a very thin waist
    prof = [
        (0.0, 0.0022),
        (0.0013, 0.0034),
        (0.003, 0.0055),
        (0.0045, 0.0066),
        (0.0062, 0.0066),
        (0.0078, 0.006),
        (0.0093, 0.0048),
        (0.0108, 0.0032),
        (0.012, 0.0014),
        (0.0125, 0.0003),
    ]
    cols = [k, y_c, k, y_c, k, y_c, k, y_c, k]
    for i, c in enumerate(cols):
        (y0, r0), (y1, r1) = prof[i], prof[i + 1]
        loft(
            [
                [
                    (r * math.cos(t), 0.003 + y, 0.012 - y * 0.25 + r * math.sin(t))
                    for t in (2 * math.pi * j / 18 for j in range(18))
                ]
                for y, r in ((y0, r0), (y1, r1))
            ],
            c,
        )
    tube([(0, 0.0, 0.0125), (0, 0.0038, 0.012)], 0.0011, k, 8)
    tube([(0, 0.015, 0.0088), (0, 0.0182, 0.0072)], [0.0007, 0.00005], k, 6)
    E((0, -0.0035, 0.013), (0.0042, 0.0052, 0.0042), k)
    for s in (1, -1):
        E((s * 0.0027, -0.0045, 0.0158), (0.0009, 0.003, 0.0012), y_c)
    E((0, -0.0105, 0.0128), (0.0043, 0.0032, 0.0038), y_c)
    E((0, -0.0095, 0.015), (0.0025, 0.0025, 0.0018), k)
    for s in (1, -1):
        E((s * 0.0033, -0.0118, 0.0135), (0.0015, 0.0018, 0.0023), k)
        tube([(s * 0.0012, -0.012, 0.0155), (s * 0.0042, -0.016, 0.02), (s * 0.0075, -0.0205, 0.0175)], 0.00055, k, 6)
        insect_wing((s * 0.002, -0.0035, 0.016), (s * 0.019, 0.01, 0.022), 0.0038, "#cfe6f5", "#5d6b78")
        for y, ky, fy in ((-0.006, -0.0105, -0.014), (-0.0035, -0.003, -0.002), (-0.001, 0.005, 0.01)):
            tube(
                [(s * 0.0022, y, 0.0108), (s * 0.0078, ky, 0.0095), (s * 0.0105, fy, 0.0006)],
                [0.0008, 0.0007, 0.0005],
                "#d99a00",
                6,
            )


@model("gnat")
def gnat():
    """A small slender midge: long dangling legs, two narrow wings, feathery feelers."""
    c, d = "#6d6459", "#35302a"
    limb([(0, 0.0004, 0.0033), (0, 0.0022, 0.0028), (0, 0.0042, 0.0018)], [0.00055, 0.00048, 0.00018], c, 10)
    E((0, -0.0003, 0.0036), (0.00085, 0.0011, 0.00095), d)
    ball(0.00062, (0, -0.0016, 0.0037), c)
    for s in (1, -1):
        ball(0.0003, (s * 0.00048, -0.0019, 0.0039), "#a8322a", sides=10)
        a = (s * 0.00025, -0.002, 0.0041)
        b = (s * 0.0011, -0.0031, 0.0049)
        tube([a, b], 0.00009, d, 5)
        for f in (0.35, 0.6, 0.85):
            p = Vector(a).lerp(Vector(b), f)
            for dz in (-1, 1):
                tube([p, p + Vector((s * 0.0003, -0.0001, dz * 0.00035))], 0.00006, d, 4)
        insect_wing((s * 0.0004, 0.0001, 0.0042), (s * 0.0043, 0.0032, 0.0055), 0.00072, "#dcebf5", "#7b858e")
        for y, ky, fy in ((-0.0008, -0.0022, -0.0033), (0.0, 0.0002, 0.0005), (0.0006, 0.0028, 0.0052)):
            tube([(s * 0.0005, y, 0.0033), (s * 0.0025, ky, 0.0034), (s * 0.0037, fy, 0.0001)], 0.000125, d, 5)
    tube([(0, -0.002, 0.0034), (0, -0.0026, 0.0022)], 0.00011, d, 5)
