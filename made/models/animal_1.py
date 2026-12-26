"""Animals, batch animal_1. Each is drawn in convenient units (front -Y, Z up) and scaled to its real size."""

import math

import bpy
from kit import ball, box, cyl, extrude, lathe, mesh, model, torus, tube
from mathutils import Vector

BLACK, WHITE = "#1d1a1a", "#f5f3ee"


def thing(name, size):
    """Register a model whose largest dimension is `size` metres."""

    def register(fn):
        def build():
            fn()
            bpy.context.view_layer.update()
            obs = [o for o in bpy.context.scene.collection.objects if o.type == "MESH"]
            pts = [o.matrix_world @ v.co for o in obs for v in o.data.vertices]
            f = size / max(max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3))
            for o in obs:
                o.location = o.location * f
                o.scale = o.scale * f

        model(name)(build)
        return fn

    return register


def E(at, radii, colour, rot=(0, 0, 0), sides=14):
    """Ellipsoid with the given half-sizes."""
    return ball(1, at, colour, scale=radii, sides=sides, rot=rot)


def surf(c, radii, d, out=1.0):
    """The point on an (unturned) ellipsoid's surface in direction d."""
    t = out / math.sqrt(sum((d[i] / radii[i]) ** 2 for i in range(3)))
    return tuple(c[i] + d[i] * t for i in range(3))


def patch(c, radii, d, size, colour, thick=0.3, sides=8):
    """A flat round spot lying on an ellipsoid; size is a radius or (u, v)."""
    p = surf(c, radii, d)
    n = Vector([(p[i] - c[i]) / radii[i] ** 2 for i in range(3)]).normalized()
    u, v = size if isinstance(size, tuple) else (size, size)
    e = n.to_track_quat("Z", "Y").to_euler()
    return E(p, (u, v, min(u, v) * thick), colour, rot=[math.degrees(a) for a in e], sides=sides)


def eyes(c, radii, d, r, colour=BLACK, white=None):
    """A pair of eyes on a head ellipsoid, at direction d and its mirror."""
    for s in (1, -1):
        dd = (d[0] * s, d[1], d[2])
        if white:
            ball(r * 1.5, surf(c, radii, dd, 0.96), white, sides=10)
            ball(r, surf(c, radii, dd, 0.96 + r * 1.0 / max(radii)), colour, sides=8)
        else:
            ball(r, surf(c, radii, dd), colour, sides=8)


def limb(points, r, colour, sides=8):
    """A tube with rounded joints."""
    radii = r if isinstance(r, (list, tuple)) else [r] * len(points)
    tube(points, list(radii), colour, sides)
    for p, rr in zip(points, radii, strict=False):
        ball(rr * 0.99, p, colour, sides=sides)


def cone(a, b, r, colour, sides=8, tip=0.0):
    """A spike from a (radius r) to b."""
    return tube([a, b], [r, max(tip, r * 0.04)], colour, sides)


def legs4(x, yf, yb, top, r, colour, foot=None, footr=None, bend=0.0):
    for s in (1, -1):
        for y, b in ((yf, -bend), (yb, bend)):
            limb([(s * x, y, top), (s * x, y + b, top * 0.5), (s * x, y, r * 0.8)], [r * 1.35, r, r * 0.9], colour)
            if foot:
                cyl(footr or r * 1.05, r * 1.1, (s * x, y, r * 0.55), foot, sides=10)


# ---------------------------------------------------------------- insects and crawlers


@thing("ant", 0.012)
def ant():
    c, d = "#4d4d52", "#2f2f34"
    E((0, 1.25, 1.15), (0.75, 1.0, 0.7), c)
    for y, s in ((0.95, 0.72), (1.45, 0.69)):
        torus(s * 0.96, 0.07, (0, y, 1.15), "#77777d", axis="y")
    E((0, 0.05, 1.0), (0.3, 0.5, 0.3), d)
    ball(0.15, (0, 0.5, 1.05), d)
    head, hr = (0, -0.85, 1.25), (0.68, 0.55, 0.6)
    E(head, hr, c)
    limb([(0, -0.4, 1.05), (0, -0.7, 1.15)], 0.18, d)
    eyes(head, hr, (0.55, -0.7, 0.2), 0.15)
    for s in (1, -1):
        limb([(s * 0.25, -1.05, 1.7), (s * 0.55, -1.3, 2.35), (s * 0.85, -1.9, 2.2)], 0.065, d)
        for y, ky, fy in ((-0.25, -0.75, -1.2), (0.05, 0.1, 0.2), (0.35, 0.95, 1.5)):
            limb([(s * 0.15, y, 0.95), (s * 0.95, ky, 1.15), (s * 1.35, fy, 0.08)], [0.11, 0.09, 0.07], d)
        cone((s * 0.2, -1.3, 1.0), (s * 0.05, -1.65, 0.85), 0.09, d)


def six_legs(colour, hips, spread, z, r):
    for s in (1, -1):
        for y, ky, fy in hips:
            limb(
                [(s * 0.3, y, z), (s * spread * 0.75, ky, z + 0.15), (s * spread, fy, r)], [r * 1.4, r, r * 0.8], colour
            )


@thing("beetle", 0.025)
def beetle():
    g, o = "#0fae4b", "#6b7a32"
    six_legs(o, [(-0.5, -0.9, -1.4), (0.2, 0.3, 0.4), (0.7, 1.3, 1.9)], 1.7, 0.6, 0.1)
    E((0, 0.45, 0.8), (1.0, 1.35, 0.55), "#4c5a20")
    for s in (1, -1):
        E((s * 0.2, 0.5, 0.92), (0.82, 1.28, 0.65), g)
        for _k, x in enumerate((0.45, 0.72)):
            pts = []
            for y in (-0.3, 0.2, 0.7, 1.2):
                q = 1 - ((x - 0.2) / 0.82) ** 2 - ((y - 0.5) / 1.28) ** 2
                pts.append((s * x, y, 0.92 + 0.65 * math.sqrt(max(q, 0.02))))
            tube(pts, 0.04, "#7fe08f", 6)
    tube([(0, -0.6, 1.35), (0, 0, 1.54), (0, 0.6, 1.57), (0, 1.3, 1.38), (0, 1.75, 1.0)], 0.035, "#0a5c2a", 6)
    E((0, -0.8, 0.9), (0.72, 0.45, 0.45), "#0c8f3e")
    head, hr = (0, -1.3, 0.8), (0.42, 0.35, 0.3)
    E(head, hr, o)
    eyes(head, hr, (0.75, -0.6, 0.35), 0.11)
    for s in (1, -1):
        limb([(s * 0.2, -1.5, 0.95), (s * 0.55, -1.9, 1.35), (s * 0.95, -2.0, 1.3)], 0.055, o)
        ball(0.13, (s * 0.98, -2.0, 1.3), "#4c5a20", sides=8)


@thing("bug", 0.05)
def bug():
    """A caterpillar, as the picture shows."""
    g, d = "#b5d334", "#35401a"
    path = [
        (1.75, 0.38, 0.42),
        (1.15, 0.5, 0.5),
        (0.5, 0.56, 0.58),
        (-0.15, 0.56, 0.6),
        (-0.75, 0.56, 0.75),
        (-1.15, 0.55, 1.25),
    ]
    for i, (y, r, z) in enumerate(path):
        E((0, y, z), (r, r * 0.95, r), g)
        if i < 5:
            for s in (1, -1):
                patch((0, y, z), (r, r * 0.95, r), (s, 0, 0.25), 0.13, d)
                patch((0, y, z), (r, r * 0.95, r), (s, 0, -0.35), 0.07, "#f7931e")
                if i != 4:
                    E((s * 0.28, y, 0.1), (0.15, 0.17, 0.14), "#7f9a1e", sides=8)
    head, hr = (0, -1.4, 1.95), (0.6, 0.55, 0.58)
    E(head, hr, g)
    eyes(head, hr, (0.45, -0.85, 0.15), 0.13)
    tube([(-0.17, -1.9, 1.75), (0, -1.94, 1.68), (0.17, -1.9, 1.75)], 0.035, d, 6)
    for s in (1, -1):
        limb([(s * 0.22, -1.4, 2.45), (s * 0.38, -1.45, 2.85), (s * 0.6, -1.6, 3.0)], 0.06, d)


def flat_wing(outline, z, colour, depth=0.05, s=1):
    return extrude([(s * x, y) for x, y in outline], depth, colour, at=(0, 0, z), plane="xy")


@thing("butterfly", 0.09)
def butterfly():
    blue, dark, light = "#1ea7f0", "#20242c", "#8fe0ff"
    fore = [
        (0.08, -0.35),
        (0.5, -1.25),
        (1.35, -1.75),
        (2.15, -1.7),
        (2.3, -1.15),
        (1.85, -0.35),
        (1.1, 0.05),
        (0.08, 0.1),
    ]
    hind = [(0.08, -0.05), (1.0, 0.0), (1.65, 0.4), (1.75, 1.05), (1.35, 1.6), (0.75, 1.65), (0.3, 1.1), (0.08, 0.5)]

    def shrink(o, k):
        cx, cy = sum(p[0] for p in o) / len(o), sum(p[1] for p in o) / len(o)
        return [(cx + (x - cx) * k, cy + (y - cy) * k) for x, y in o]

    lift = 22
    for s in (1, -1):
        parts = []
        for outline in (fore, hind):
            parts.append(flat_wing(outline, 0, dark, 0.07, s))
            parts.append(flat_wing(shrink(outline, 0.74), 0, blue, 0.11, s))
            parts.append(flat_wing(shrink(outline, 0.36), 0, light, 0.13, s))
            n = len(outline)
            for i in range(1, n - 2):
                (ax, ay), (bx, by) = shrink(outline, 0.87)[i], shrink(outline, 0.87)[i + 1]
                for t in (0.25, 0.75):
                    parts.append(ball(0.065, (s * (ax + (bx - ax) * t), ay + (by - ay) * t, 0.035), WHITE, sides=8))
        for o in parts:
            o.data.transform(o.matrix_basis)
            o.matrix_basis.identity()
            o.rotation_euler = (0, math.radians(-s * lift), 0)
    E((0, 0.45, 0), (0.14, 0.75, 0.14), dark)
    E((0, -0.35, 0.03), (0.19, 0.35, 0.19), dark)
    ball(0.21, (0, -0.8, 0.05), dark)
    for s in (1, -1):
        ball(0.07, (s * 0.13, -0.95, 0.12), WHITE, sides=8)
        limb([(s * 0.08, -0.9, 0.18), (s * 0.35, -1.6, 0.5), (s * 0.6, -2.0, 0.6)], 0.035, dark)
        ball(0.09, (s * 0.6, -2.0, 0.6), dark, sides=8)
        for y in (-0.5, -0.2, 0.1):
            limb([(s * 0.08, y, -0.05), (s * 0.4, y - 0.1, -0.25), (s * 0.5, y - 0.15, -0.55)], 0.03, dark)


@thing("cockroach", 0.045)
def cockroach():
    c, d, light = "#8a3f28", "#5a2a1c", "#b5603c"
    six_legs(d, [(-0.5, -1.0, -1.6), (0.1, 0.35, 0.3), (0.6, 1.4, 2.2)], 1.7, 0.4, 0.08)
    E((0, 0.5, 0.5), (0.75, 1.5, 0.3), d)
    for s in (1, -1):
        E((s * 0.22, 0.65, 0.6), (0.52, 1.45, 0.28), c, rot=(0, 0, s * 4))
    E((0, -0.85, 0.62), (0.72, 0.52, 0.28), light)
    E((0, -0.85, 0.82), (0.4, 0.3, 0.12), d)
    head, hr = (0, -1.45, 0.5), (0.35, 0.3, 0.23)
    E(head, hr, d)
    eyes(head, hr, (0.8, -0.5, 0.35), 0.1)
    for s in (1, -1):
        limb(
            [(s * 0.15, -1.65, 0.6), (s * 0.7, -2.5, 1.1), (s * 1.5, -2.7, 1.1), (s * 2.1, -2.2, 0.7)],
            [0.05, 0.045, 0.04, 0.03],
            d,
        )
        cone((s * 0.3, 1.85, 0.5), (s * 0.55, 2.45, 0.4), 0.09, d)


@thing("cricket", 0.03)
def cricket():
    """Drawn brown in the reference."""
    c, d, light = "#8a5a48", "#5f3b30", "#c2957c"
    E((0, 0.6, 0.95), (0.42, 1.15, 0.42), c, rot=(6, 0, 0))
    E((0, 0.75, 1.2), (0.36, 1.25, 0.22), d, rot=(8, 0, 0))
    E((0, -0.5, 1.1), (0.45, 0.45, 0.47), light)
    head, hr = (0, -1.05, 1.25), (0.45, 0.42, 0.55)
    E(head, hr, light)
    eyes(head, hr, (0.7, -0.6, 0.3), 0.17)
    for s in (1, -1):
        limb([(s * 0.15, -1.15, 1.65), (s * 0.45, -1.7, 2.7), (s * 0.7, -0.8, 3.2), (s * 0.85, 0.4, 3.0)], 0.035, d, 6)
        limb([(s * 0.18, -0.68, 0.92), (s * 0.8, -1.2, 0.75), (s * 0.95, -1.6, 0.08)], [0.11, 0.08, 0.07], light)
        limb([(s * 0.3, -0.15, 0.8), (s * 0.95, -0.2, 0.7), (s * 1.2, -0.35, 0.08)], [0.11, 0.08, 0.07], light)
        hip, knee = Vector((s * 0.4, 0.5, 0.85)), Vector((s * 0.85, 1.65, 2.25))
        (hip + knee) / 2
        limb([hip, hip.lerp(knee, 0.35), knee], [0.17, 0.25, 0.09], c)
        limb([knee, (s * 1.0, 2.3, 0.1), (s * 1.1, 2.75, 0.08)], [0.09, 0.07, 0.06], d)
        cone((s * 0.1, 1.4, 0.95), (s * 0.25, 2.4, 0.7), 0.07, d)


@thing("fly", 0.012)
def fly():
    g, d, w = "#5c6064", "#33363a", "#bfe3ea"
    E((0, 0.8, 1.15), (0.55, 0.85, 0.5), d, rot=(-10, 0, 0))
    for y, r in ((0.65, 0.52), (1.05, 0.46)):
        torus(r * 0.97, 0.05, (0, y, 1.15 - (y - 0.8) * 0.17), g, axis="y")
    E((0, -0.15, 1.3), (0.55, 0.6, 0.55), g)
    head, hr = (0, -0.9, 1.3), (0.55, 0.4, 0.45)
    E(head, hr, d)
    for s in (1, -1):
        E((s * 0.4, -1.1, 1.45), (0.36, 0.32, 0.4), "#8c1f1a")
        ball(0.08, (s * 0.42, -1.4, 1.6), WHITE, sides=8)
        limb([(s * 0.12, -1.25, 1.55), (s * 0.3, -1.5, 2.1)], 0.035, d)
        for y, ky, fy in ((-0.45, -0.85, -1.3), (-0.1, 0.0, 0.0), (0.25, 0.85, 1.4)):
            limb([(s * 0.3, y, 1.0), (s * 0.9, ky, 1.0), (s * 1.15, fy, 0.07)], [0.09, 0.07, 0.06], g)
        E((s * 0.95, 0.75, 1.95), (0.55, 1.2, 0.035), w, rot=(8, -s * 14, -s * 36))
        tube([(s * 0.3, -0.15, 1.75), (s * 0.95, 0.75, 2.0), (s * 1.4, 1.4, 2.1)], 0.028, g, 6)
    limb([(0, -1.2, 1.05), (0, -1.45, 0.7)], [0.1, 0.14], d)


@thing("lady beetle", 0.01)
def lady_beetle():
    red, d = "#e8211d", "#26262a"
    six_legs("#55585c", [(-0.55, -0.95, -1.45), (0.1, 0.15, 0.2), (0.6, 1.15, 1.7)], 1.75, 0.45, 0.11)
    c, r = (0, 0.3, 0.6), (1.2, 1.35, 0.95)
    E(c, r, red, sides=24)
    tube(
        [surf(c, r, (0, math.cos(a), math.sin(a)), 1.0) for a in [math.radians(t) for t in range(10, 171, 16)]],
        0.045,
        d,
        6,
    )
    for s in (1, -1):
        for dx, dy, sz in ((0.55, -0.55, 0.23), (0.95, 0.15, 0.27), (0.45, 0.55, 0.25), (0.6, -0.05, 0.17)):
            z = 0.8 if sz > 0.2 else 1.3
            if sz < 0.2:
                dx, dy, z = 0.28, -0.05, 1.0
            patch(c, r, (s * dx, dy, z * (0.55 if dx > 0.8 else 1)), sz, d, sides=12)
    head, hr = (0, -1.05, 0.7), (0.65, 0.5, 0.48)
    E(head, hr, d)
    eyes(head, hr, (0.45, -0.8, 0.35), 0.11, colour=BLACK, white=WHITE)
    for s in (1, -1):
        limb([(s * 0.25, -1.3, 1.05), (s * 0.55, -1.75, 1.45)], 0.05, d)
        ball(0.11, (s * 0.55, -1.75, 1.45), d, sides=8)


# ---------------------------------------------------------------- sea and reptiles


@thing("blowfish", 0.3)
def blowfish():
    c, b, fin = "#eda866", "#fbeed8", "#8a6655"
    C, R = (0, 0, 1.5), (1.2, 1.35, 1.15)
    E(C, R, c, sides=24)
    E((0, -0.03, 1.22), (1.14, 1.3, 0.9), b, sides=24)
    n = 70
    for i in range(n):
        z = 1 - 2 * (i + 0.5) / n
        a = i * 2.39996
        d = (math.cos(a) * math.sqrt(1 - z * z), math.sin(a) * math.sqrt(1 - z * z), z)
        if (d[1] < -0.6 and d[2] > -0.45) or d[1] > 0.93:
            continue
        base = surf(C, R, d, 0.94) if d[2] > -0.2 else surf((0, -0.03, 1.22), (1.14, 1.3, 0.9), d, 0.94)
        tip = tuple(base[k] + d[k] * 0.42 for k in range(3))
        cone(base, tip, 0.11, "#c4824a" if d[2] > -0.2 else "#e9d4b0", 6)
    for s in (1, -1):
        ball(0.3, surf(C, R, (s * 0.6, -0.72, 0.3), 0.95), "#f6c21c")
        ball(0.17, surf(C, R, (s * 0.6, -0.72, 0.3), 1.14), BLACK, sides=10)
        E((s * 1.28, 0.1, 1.3), (0.12, 0.45, 0.35), fin, rot=(0, 0, s * 35))
    torus(0.17, 0.09, surf(C, R, (0, -1, -0.08), 1.0), "#d9707a", axis="y", sides=14)
    extrude([(1.1, 1.5), (2.05, 2.15), (1.85, 1.5), (2.05, 0.85)], 0.12, fin, plane="xz", rot=(0, 0, 90))
    extrude([(-0.2, 2.5), (0.3, 3.05), (0.75, 2.4)], 0.1, fin, plane="xz", rot=(0, 0, 90))


@thing("crab", 0.18)
def crab():
    o, d, light = "#ff5a0a", "#d8400a", "#ff8a2a"
    c, r = (0, 0, 0.95), (1.3, 0.85, 0.6)
    E(c, r, o, sides=20)
    E((0, -0.1, 0.78), (1.05, 0.72, 0.42), light)
    for s in (1, -1):
        for y, ly in ((-0.25, -0.55), (0.15, 0.1), (0.45, 0.75), (0.65, 1.35)):
            limb([(s * 0.9, y, 0.85), (s * 1.75, ly, 1.1), (s * 2.15, ly * 1.15, 0.08)], [0.17, 0.13, 0.04], d)
        limb([(s * 0.95, -0.45, 0.9), (s * 1.75, -0.95, 1.05), (s * 1.5, -1.3, 1.65)], [0.2, 0.19, 0.2], o)
        E((s * 1.45, -1.35, 2.0), (0.48, 0.3, 0.5), o)
        cone((s * 1.7, -1.35, 2.2), (s * 1.45, -1.4, 2.95), 0.24, o)
        cone((s * 1.2, -1.35, 2.2), (s * 0.95, -1.4, 2.75), 0.19, light)
        limb([(s * 0.35, -0.65, 1.3), (s * 0.42, -0.78, 1.85)], 0.09, d)
        ball(0.2, (s * 0.42, -0.8, 1.95), WHITE, sides=10)
        ball(0.12, (s * 0.42, -0.96, 1.97), BLACK, sides=8)
    tube([(-0.25, -0.84, 0.9), (0, -0.87, 0.8), (0.25, -0.84, 0.9)], 0.04, "#8a2400", 6)


@thing("lobster", 0.35)
def lobster():
    red, d, light = "#f5231c", "#b8140f", "#ff6a3c"
    E((0, -0.15, 0.65), (0.55, 0.95, 0.45), red)
    head, hr = (0, -1.0, 0.7), (0.4, 0.45, 0.35)
    E(head, hr, red)
    eyes(head, hr, (0.55, -0.6, 0.65), 0.13)
    for i, (y, w, z) in enumerate(
        ((0.75, 0.47, 0.6), (1.12, 0.42, 0.55), (1.46, 0.36, 0.48), (1.77, 0.3, 0.4), (2.04, 0.25, 0.32))
    ):
        E((0, y, z), (w, 0.27, w * 0.7), red if i % 2 == 0 else light)
    for a in (-55, -28, 0, 28, 55):
        t = math.radians(a)
        E((math.sin(t) * 0.42, 2.15 + math.cos(t) * 0.38, 0.22), (0.2, 0.45, 0.08), d, rot=(0, 0, -a))
    for s in (1, -1):
        limb([(s * 0.35, -0.65, 0.65), (s * 1.0, -1.05, 0.55), (s * 1.05, -1.75, 0.6)], [0.16, 0.14, 0.17], d)
        E((s * 1.1, -2.2, 0.62), (0.4, 0.6, 0.27), red)
        limb([(s * 1.3, -2.55, 0.62), (s * 1.28, -3.0, 0.62), (s * 0.98, -3.3, 0.62)], [0.22, 0.14, 0.03], red)
        limb([(s * 0.92, -2.55, 0.62), (s * 0.75, -2.85, 0.62), (s * 0.82, -3.12, 0.62)], [0.16, 0.1, 0.02], light)
        for y in (-0.35, 0.05, 0.45, 0.8):
            limb([(s * 0.4, y, 0.55), (s * 1.0, y + 0.15, 0.6), (s * 1.3, y + 0.35, 0.05)], [0.09, 0.07, 0.04], d)
        limb([(s * 0.15, -1.35, 0.85), (s * 0.45, -2.2, 1.4), (s * 0.4, -1.2, 1.9), (s * 0.7, 0.3, 1.8)], 0.035, d, 6)


@thing("crocodile", 2.5)
def crocodile():
    g, d, belly = "#6f8f2e", "#4c6620", "#c9d27a"
    E((0, 0, 0.6), (0.65, 1.3, 0.42), g)
    E((0, -0.05, 0.45), (0.55, 1.15, 0.3), belly)
    limb(
        [(0, 0.9, 0.6), (0, 1.8, 0.45), (0.25, 2.6, 0.3), (0.75, 3.15, 0.22), (1.3, 3.25, 0.18)],
        [0.45, 0.3, 0.2, 0.11, 0.04],
        g,
        10,
    )
    E((0, -1.45, 0.68), (0.48, 0.55, 0.34), g)
    E((0, -2.3, 0.66), (0.28, 0.85, 0.17), g)
    E((0, -2.25, 0.4), (0.25, 0.8, 0.11), belly)
    E((0, -1.9, 0.52), (0.22, 0.45, 0.1), "#8a3030")
    for s in (1, -1):
        for y in (-3.0, -2.75, -2.5, -2.25, -2.0):
            cone((s * (0.2 if y > -2.9 else 0.13), y, 0.62), (s * (0.22 if y > -2.9 else 0.15), y, 0.4), 0.06, WHITE, 6)
        ball(0.2, (s * 0.27, -1.55, 0.98), g)
        ball(0.11, (s * 0.33, -1.69, 1.02), "#f4d03f", sides=8)
        ball(0.05, (s * 0.36, -1.79, 1.03), BLACK, sides=8)
        ball(0.09, (s * 0.12, -3.05, 0.78), d, sides=8)
        for y in (-0.75, 0.75):
            limb([(s * 0.45, y, 0.55), (s * 0.95, y + 0.1, 0.4), (s * 1.02, y - 0.15, 0.1)], [0.25, 0.17, 0.12], g)
            for t in (-0.14, 0.02, 0.18):
                cone((s * 1.02, y - 0.15, 0.09), (s * (1.02 + t), y - 0.52, 0.06), 0.08, d, 6)
    for _i, y in enumerate((-0.9, -0.55, -0.2, 0.15, 0.5, 0.85)):
        for x in (-0.22, 0.22):
            z = 0.6 + 0.42 * math.sqrt(1 - (x / 0.65) ** 2 - (y / 1.3) ** 2)
            cone((x, y, z - 0.07), (x, y + 0.08, z + 0.17), 0.13, d, 6)
    for y, x, z in ((1.3, 0, 0.93), (1.65, 0, 0.8), (2.05, 0.08, 0.64), (2.45, 0.2, 0.49), (2.85, 0.48, 0.37)):
        cone((x, y, z - 0.1), (x, y + 0.08, z + 0.15), 0.1, d, 6)


@thing("lizard", 0.25)
def lizard():
    g, d, y_ = "#14a83c", "#0b7a2a", "#c9e04a"
    spine = [
        (0, -2.0, 0.55),
        (0, -1.55, 0.55),
        (0, -1.15, 0.48),
        (0, -0.5, 0.48),
        (0.05, 0.3, 0.46),
        (0, 0.9, 0.4),
        (-0.3, 1.6, 0.28),
        (-0.2, 2.3, 0.18),
        (0.35, 2.65, 0.13),
        (0.85, 2.4, 0.11),
        (0.8, 1.95, 0.1),
    ]
    limb(spine, [0.15, 0.36, 0.25, 0.45, 0.46, 0.27, 0.18, 0.13, 0.09, 0.06, 0.035], g, 12)
    head, hr = (0, -1.65, 0.6), (0.43, 0.55, 0.31)
    E(head, hr, g)
    eyes(head, hr, (0.75, -0.35, 0.55), 0.14, white="#e9f27a")
    for y, z in ((-0.9, 0.9), (-0.45, 0.95), (0.05, 0.94), (0.55, 0.86), (1.0, 0.64)):
        E((0.02, y, z - 0.02), (0.14, 0.17, 0.07), "#f08a24" if y < 0.5 else y_, sides=8)
    for s in (1, -1):
        for y, ey, fy in ((-0.75, -0.55, -1.1), (0.65, 1.0, 0.65)):
            foot = Vector((s * 1.15, fy, 0.09))
            limb([(s * 0.25, y, 0.45), (s * 0.85, ey, 0.42), foot], [0.19, 0.13, 0.09], g)
            for a in (-60, -20, 20, 60):
                t = math.radians(a)
                tip = foot + Vector((s * math.sin(t + 0.6) * 0.42, -math.cos(t + 0.6) * 0.42, -0.02))
                limb([foot, tip], [0.065, 0.05], d, 6)


@thing("dolphin", 2.2)
def dolphin():
    """Leaping: the body is arched."""
    b, belly = "#2fa8dc", "#eaf6fb"
    path = [
        (0, -1.75, 1.15),
        (0, -1.3, 1.55),
        (0, -0.55, 1.9),
        (0, 0.3, 1.85),
        (0, 1.05, 1.4),
        (0, 1.55, 0.75),
        (0, 1.72, 0.35),
    ]
    rad = [0.3, 0.45, 0.56, 0.52, 0.34, 0.17, 0.11]
    limb(path, rad, b, 16)
    under = [(0, y - 0.01, z - r * 0.22) for (_, y, z), r in zip(path, rad, strict=False)]
    under = [(0, -1.74, 1.06), (0, -1.22, 1.43), (0, -0.52, 1.74), (0, 0.25, 1.7), (0, 0.96, 1.29), (0, 1.47, 0.7)]
    limb(under, [0.26, 0.4, 0.49, 0.45, 0.28, 0.12], belly, 14)
    limb([(0, -1.8, 1.1), (0, -2.15, 0.88), (0, -2.45, 0.72)], [0.23, 0.14, 0.1], b, 10)
    limb([(0, -1.82, 0.98), (0, -2.38, 0.64)], [0.12, 0.07], belly, 8)
    for s in (1, -1):
        ball(0.085, (s * 0.37, -1.55, 1.42), BLACK, sides=8)
        ball(0.03, (s * 0.43, -1.6, 1.46), WHITE, sides=6)
        E((s * 0.62, -0.6, 1.4), (0.42, 0.22, 0.06), b, rot=(0, s * 35, s * 35))
        E((s * 0.33, 1.83, 0.24), (0.45, 0.22, 0.065), b, rot=(0, -s * 8, s * 32))
    extrude([(-0.5, 2.3), (0.15, 3.05), (0.55, 3.1), (0.35, 2.75), (0.45, 2.2)], 0.1, b, plane="xz", rot=(0, 0, 90))


@thing("jellyfish", 0.3)
def jellyfish():
    b, light, d = "#22b4ff", "#a5e4ff", "#1273e6"
    lathe(
        [(0, 2.45), (0.9, 2.25), (1.22, 2.1), (1.25, 2.3), (1.12, 2.8), (0.8, 3.2), (0.4, 3.42), (0, 3.48)], b, sides=24
    )
    lathe([(0, 2.05), (0.6, 2.1), (0.85, 2.35), (0, 2.6)], light, sides=16)
    E((-0.45, -0.65, 3.02), (0.3, 0.16, 0.16), "#e8f9ff", rot=(-30, 0, -35), sides=10)
    for i in range(14):
        a = i * math.tau / 14
        ball(0.19, (1.12 * math.cos(a), 1.12 * math.sin(a), 2.17), light, sides=8)
    for i in range(8):
        a = i * math.tau / 8 + 0.2
        pts = []
        for k in range(9):
            t = k / 8
            r = 0.9 + 0.2 * t + 0.16 * math.sin(t * 8 + i)
            pts.append(
                (r * math.cos(a + 0.2 * math.sin(t * 6)), r * math.sin(a + 0.2 * math.sin(t * 6)), 2.2 - 2.1 * t)
            )
        tube(pts, [0.085 - 0.055 * k / 8 for k in range(9)], d if i % 2 else b, 6)
    for i in range(4):
        a = i * math.tau / 4
        pts = [
            (
                0.25 * math.cos(a) + 0.15 * math.sin(k * 1.7 + i),
                0.25 * math.sin(a) + 0.15 * math.cos(k * 1.7),
                2.25 - k * 0.3,
            )
            for k in range(6)
        ]
        tube(pts, [0.17, 0.16, 0.14, 0.11, 0.08, 0.04], light, 8)


# ---------------------------------------------------------------- birds


def bird_feet(x, y, top, colour, r=0.07, z=0.0, web=False):
    for s in (1, -1):
        limb([(s * x, y + 0.05, top), (s * x, y, z + r)], r, colour)
        if web:
            extrude(
                [(-0.08, 0.1), (-0.32, -0.45), (0, -0.35), (0.32, -0.45), (0.08, 0.1)],
                r * 1.2,
                colour,
                at=(s * x, y, z + r * 0.6),
                plane="xy",
            )
        else:
            for a in (-0.25, 0, 0.25):
                limb([(s * x, y, z + r), (s * x + a, y - 0.35 + abs(a) * 0.3, z + r * 0.8)], r * 0.75, colour, 6)
            limb([(s * x, y, z + r), (s * x, y + 0.2, z + r * 0.8)], r * 0.75, colour, 6)


def wing(root, outline, colour, s, lift=20, thick=0.09, sweep=0.0):
    """A spread wing: outline is (span, chord) from the shoulder, mirrored by s and raised by `lift` degrees."""
    o = extrude([(s * x, y) for x, y in outline], thick, colour, plane="xy")
    o.location = root
    o.rotation_euler = (0, math.radians(-s * lift), math.radians(s * sweep))
    return o


@thing("baby chick", 0.09)
def baby_chick():
    y, w, o = "#ffc40c", "#f5ad00", "#ff8a0a"
    E((0, 0.05, 1.05), (0.8, 0.8, 0.75), y, sides=20)
    head, hr = (0, -0.08, 2.0), (0.64, 0.62, 0.62)
    E(head, hr, y, sides=20)
    eyes(head, hr, (0.45, -0.85, 0.22), 0.11)
    cone((0, -0.63, 1.9), (0, -1.02, 1.85), 0.18, o)
    for s in (1, -1):
        E((s * 0.85, 0.1, 1.05), (0.17, 0.45, 0.3), w, rot=(0, -s * 38, 0))
    bird_feet(0.33, -0.05, 0.5, o, 0.08)
    cone((0, 0.65, 1.2), (0, 1.12, 1.5), 0.25, y)


@thing("hatching chick", 0.1)
def hatching_chick():
    y, shell, _inner = "#ffc40c", "#eceae6", "#cfccc6"
    n = 24
    prof = [(0.001, 0.0), (0.5, 0.08), (0.85, 0.35), (1.02, 0.75)]
    lathe([(0, 0), *prof[1:], (1.08, 1.1), (0.98, 1.1), (0.9, 0.7), (0.6, 0.3), (0, 0.2)], shell, sides=n)
    verts, faces = [], []
    for i in range(n):
        a, b, m = i * math.tau / n, (i + 1) * math.tau / n, (i + 0.5) * math.tau / n
        k = len(verts)
        for r in (1.08, 0.98):
            verts += [
                (r * math.cos(a), r * math.sin(a), 1.08),
                (r * math.cos(b), r * math.sin(b), 1.08),
                (r * math.cos(m), r * math.sin(m), 1.45 if i % 2 == 0 else 1.25),
            ]
        faces += [
            (k, k + 1, k + 2),
            (k + 3, k + 5, k + 4),
            (k, k + 2, k + 5, k + 3),
            (k + 2, k + 1, k + 4, k + 5),
            (k, k + 3, k + 4, k + 1),
        ]
    for i in range(n):
        mesh(verts[i * 6 : i * 6 + 6], [tuple(j - i * 6 for j in f) for f in faces[i * 5 : i * 5 + 5]], shell)
    E((0, 0, 0.9), (0.84, 0.84, 0.7), y)
    head, hr = (0, -0.02, 1.8), (0.76, 0.74, 0.72)
    E(head, hr, y, sides=20)
    eyes(head, hr, (0.42, -0.85, 0.2), 0.12)
    cone((0, -0.7, 1.75), (0, -1.12, 1.68), 0.19, "#ff8a0a")
    for s in (1, -1):
        E((s * 0.95, -0.1, 1.4), (0.34, 0.2, 0.13), y, rot=(0, s * 25, 0))
    for a in (-0.15, 0.15):
        cone((a * 0.5, 0, 2.45), (a * 2, -0.05, 2.75), 0.09, y)


def songbird(body, wing_c, tail_c, beak, legs, z=0.0):
    c, r = (0, 0.05, z + 1.15), (0.6, 0.82, 0.62)
    E(c, r, body, rot=(-12, 0, 0), sides=18)
    head, hr = (0, -0.55, z + 1.8), (0.48, 0.48, 0.47)
    E(head, hr, body, sides=18)
    eyes(head, hr, (0.7, -0.65, 0.2), 0.085, white=WHITE if body == "#4d4d52" else None)
    cone((0, -0.96, z + 1.76), (0, -1.42, z + 1.66), 0.17, beak)
    tail = extrude([(-0.2, 0), (-0.42, 0.95), (0, 0.75), (0.42, 0.95), (0.2, 0)], 0.12, tail_c, plane="xy")
    tail.location, tail.rotation_euler = (0, 0.6, z + 1.25), (math.radians(30), 0, 0)
    for s in (1, -1):
        E((s * 0.56, 0.15, z + 1.2), (0.13, 0.55, 0.32), wing_c, rot=(10, 0, s * 3))
        cone((s * 0.55, 0.4, z + 1.2), (s * 0.4, 1.15, z + 1.45), 0.2, wing_c)
    bird_feet(0.24, -0.05, z + 0.7, legs, 0.065, z)


@thing("bird", 0.18)
def bird():
    songbird("#2fb2e8", "#0d77b8", "#1590cc", "#ff8a1f", "#ff8a1f")


@thing("black bird", 0.3)
def black_bird():
    songbird("#4d4d52", "#202024", "#2a2a2e", "#ff8a1f", "#c96a1a", z=0.36)
    limb([(-1.3, 0.05, 0.2), (0, -0.05, 0.22), (1.3, 0.02, 0.28)], [0.2, 0.19, 0.15], "#7a5232", 10)
    limb([(0.8, 0.0, 0.3), (1.25, -0.2, 0.65)], [0.1, 0.06], "#7a5232")
    E((1.33, -0.25, 0.75), (0.25, 0.14, 0.07), "#5f8c34", rot=(0, -35, -20))


@thing("chicken", 0.45)
def chicken():
    w, g, red, o = "#f1efec", "#cfccc7", "#ee4b45", "#f5a623"
    E((0, 0.2, 1.3), (0.7, 0.95, 0.68), w, sides=20)
    limb([(0, -0.3, 1.4), (0, -0.72, 1.9), (0, -0.82, 2.25)], [0.52, 0.36, 0.3], w, 12)
    head, hr = (0, -0.88, 2.4), (0.4, 0.44, 0.4)
    E(head, hr, w)
    eyes(head, hr, (0.8, -0.5, 0.2), 0.075)
    cone((0, -1.25, 2.38), (0, -1.68, 2.25), 0.17, o)
    for y, z, r in ((-1.1, 2.8, 0.14), (-0.88, 2.9, 0.17), (-0.64, 2.79, 0.15)):
        E((0, y, z), (0.09, r, r), red)
    for s in (1, -1):
        E((s * 0.09, -1.18, 2.05), (0.09, 0.11, 0.2), red)
        E((s * 0.65, 0.3, 1.35), (0.14, 0.6, 0.36), g, rot=(12, 0, 0))
    for x, dz in ((0, 0.25), (-0.22, 0), (0.22, 0)):
        limb([(x * 0.5, 0.8, 1.5), (x, 1.3, 1.9 + dz), (x * 1.2, 1.45, 2.3 + dz)], [0.3, 0.2, 0.04], w if x == 0 else g)
    bird_feet(0.3, 0.1, 0.8, o, 0.08)


@thing("duck", 0.55)
def duck():
    """A mallard drake."""
    green, brown, tan, grey, o = "#10924a", "#7d5248", "#c29a80", "#63676b", "#ff6d14"
    E((0, 0.3, 1.0), (0.66, 1.05, 0.58), tan, sides=20)
    E((0, -0.2, 1.02), (0.6, 0.6, 0.57), brown, sides=18)
    limb([(0, -0.45, 1.2), (0, -0.7, 1.65), (0, -0.72, 2.0)], [0.33, 0.24, 0.25], green, 12)
    torus(0.25, 0.055, (0, -0.64, 1.56), WHITE, rot=(22, 0, 0))
    head, hr = (0, -0.8, 2.12), (0.39, 0.45, 0.37)
    E(head, hr, green)
    eyes(head, hr, (0.75, -0.55, 0.3), 0.07)
    E((0, -1.34, 1.98), (0.2, 0.32, 0.08), "#ffc20e", rot=(8, 0, 0))
    for s in (1, -1):
        E((s * 0.6, 0.38, 1.12), (0.14, 0.72, 0.34), brown, rot=(8, 0, 0))
        E((s * 0.62, 0.65, 1.08), (0.14, 0.46, 0.16), "#2b63b8", rot=(8, 0, 0))
        cone((s * 0.45, 0.8, 1.15), (s * 0.12, 1.65, 1.35), 0.22, grey)
    cone((0, 1.1, 1.1), (0, 1.7, 1.5), 0.3, "#2c2c2e")
    bird_feet(0.3, 0.1, 0.6, o, 0.085, web=True)


@thing("goose", 0.9)
def goose():
    w, g, o = "#f3f2ef", "#c9d0d3", "#ff8a14"
    E((0, 0.35, 1.45), (0.66, 1.1, 0.6), w, sides=20)
    limb(
        [(0, -0.3, 1.45), (0, -0.82, 1.85), (0, -0.82, 2.55), (0, -0.62, 3.1), (0, -0.78, 3.45)],
        [0.45, 0.24, 0.17, 0.165, 0.2],
        w,
        12,
    )
    head, hr = (0, -0.88, 3.52), (0.25, 0.36, 0.25)
    E(head, hr, w)
    eyes(head, hr, (0.85, -0.4, 0.25), 0.055)
    limb([(0, -1.15, 3.5), (0, -1.65, 3.36)], [0.16, 0.06], o)
    ball(0.11, (0, -1.17, 3.6), o, sides=8)
    for s in (1, -1):
        E((s * 0.6, 0.45, 1.58), (0.13, 0.75, 0.34), g, rot=(8, 0, 0))
        cone((s * 0.45, 0.9, 1.6), (s * 0.12, 1.8, 1.85), 0.22, g)
    cone((0, 1.15, 1.5), (0, 1.75, 1.8), 0.32, w)
    bird_feet(0.3, 0.2, 1.0, o, 0.09, web=True)


@thing("dodo", 1.0)
def dodo():
    b, d, light, o = "#7ea6b3", "#557985", "#dbe3e4", "#f2a61d"
    E((0, 0.25, 1.35), (0.85, 1.0, 0.82), b, sides=20)
    limb([(0, -0.25, 1.55), (0, -0.65, 2.15), (0, -0.7, 2.6)], [0.55, 0.36, 0.38], b, 12)
    head, hr = (0, -0.8, 2.72), (0.5, 0.52, 0.48)
    E(head, hr, "#a9c4cc")
    eyes(head, hr, (0.75, -0.55, 0.3), 0.09, white=WHITE)
    limb([(0, -1.15, 2.68), (0, -1.65, 2.6), (0, -1.98, 2.45)], [0.27, 0.19, 0.21], "#d8cfa8", 10)
    limb([(0, -1.98, 2.45), (0, -2.14, 2.24), (0, -2.02, 2.06)], [0.2, 0.13, 0.03], o)
    for s in (1, -1):
        E((s * 0.8, 0.25, 1.4), (0.16, 0.55, 0.36), d, rot=(15, 0, 0))
        limb([(s * 0.83, 0.55, 1.35), (s * 0.7, 0.95, 1.2)], [0.12, 0.05], d)
    for x, y, z in ((0, 1.35, 2.0), (-0.28, 1.35, 1.75), (0.28, 1.35, 1.75)):
        limb([(0, 1.0, 1.6), (x, y, z), (x * 1.2, y - 0.25, z + 0.22)], [0.24, 0.17, 0.07], light)
    bird_feet(0.35, 0.15, 0.75, o, 0.13)


@thing("flamingo", 1.3)
def flamingo():
    p, d, light = "#f06fa4", "#d4447f", "#ffa3c6"
    E((0, 0.3, 2.35), (0.5, 0.85, 0.45), p, rot=(-10, 0, 0), sides=18)
    limb(
        [(0, -0.3, 2.45), (0, -0.85, 2.7), (0, -0.82, 3.2), (0, -0.35, 3.6), (0, -0.45, 4.05), (0, -0.8, 4.1)],
        [0.25, 0.15, 0.12, 0.11, 0.12, 0.18],
        p,
        12,
    )
    head, hr = (0, -0.85, 4.1), (0.2, 0.27, 0.2)
    E(head, hr, p)
    eyes(head, hr, (0.85, -0.4, 0.25), 0.05)
    limb([(0, -1.05, 4.08), (0, -1.32, 3.98)], [0.13, 0.1], light)
    limb([(0, -1.32, 3.98), (0, -1.45, 3.78), (0, -1.4, 3.6)], [0.1, 0.07, 0.02], "#2a2326")
    for s in (1, -1):
        E((s * 0.45, 0.42, 2.42), (0.12, 0.68, 0.27), d, rot=(-8, 0, 0))
        cone((s * 0.3, 0.8, 2.45), (s * 0.08, 1.65, 2.2), 0.2, d)
    limb([(0.15, 0.25, 2.05), (0.15, 0.4, 1.15), (0.15, 0.2, 0.08)], [0.08, 0.07, 0.055], d)
    for a in (-0.22, 0, 0.22):
        limb([(0.15, 0.2, 0.08), (0.15 + a, -0.18, 0.05)], 0.05, d, 6)
    limb(
        [(-0.15, 0.25, 2.05), (-0.15, -0.3, 1.45), (-0.05, 0.4, 1.25), (0.05, 0.6, 1.05)], [0.08, 0.065, 0.05, 0.04], d
    )


@thing("dove", 0.6)
def dove():
    """Flying, wings out, with an olive sprig."""
    w, g = "#f4f4f1", "#c4c7ca"
    E((0, 0.15, 1.0), (0.45, 0.85, 0.42), w, sides=18)
    head, hr = (0, -0.65, 1.33), (0.33, 0.35, 0.32)
    E(head, hr, w)
    limb([(0, -0.3, 1.1), (0, -0.6, 1.3)], 0.29, w, 12)
    eyes(head, hr, (0.75, -0.55, 0.25), 0.06)
    cone((0, -0.93, 1.3), (0, -1.22, 1.23), 0.1, "#e8a33c")
    out = [
        (0, -0.4),
        (0.8, -0.55),
        (1.7, -0.25),
        (2.0, 0.15),
        (1.55, 0.2),
        (1.7, 0.45),
        (1.2, 0.45),
        (1.25, 0.75),
        (0.7, 0.6),
        (0, 0.5),
    ]
    for s in (1, -1):
        wing((s * 0.3, 0.1, 1.15), out, w if s > 0 else g, s, 28)
    fan = extrude(
        [(-0.18, 0), (-0.55, 0.9), (-0.2, 0.8), (0, 1.0), (0.2, 0.8), (0.55, 0.9), (0.18, 0)], 0.09, g, plane="xy"
    )
    fan.location = (0, 0.85, 1.0)
    limb([(-0.55, -1.1, 1.05), (0, -1.15, 1.25), (0.5, -1.12, 1.45)], 0.03, "#5c7027", 6)
    for x, z, a in ((-0.5, 1.18, -40), (-0.3, 1.04, 30), (0.25, 1.46, -35), (0.38, 1.3, 30), (0.6, 1.49, 25)):
        E((x, -1.13, z), (0.19, 0.04, 0.08), "#7d9440", rot=(0, a, 0), sides=8)


@thing("eagle", 1.9)
def eagle():
    br, d, w, y = "#74504a", "#53362f", "#f5f3ee", "#ffb514"
    E((0, 0.15, 1.45), (0.55, 0.8, 0.62), br, rot=(-30, 0, 0), sides=18)
    limb([(0, -0.25, 1.75), (0, -0.55, 2.2)], [0.42, 0.33], w, 12)
    head, hr = (0, -0.62, 2.3), (0.36, 0.42, 0.34)
    E(head, hr, w)
    eyes(head, hr, (0.72, -0.62, 0.22), 0.07, white=y)
    limb([(0, -0.95, 2.3), (0, -1.28, 2.26), (0, -1.42, 2.08), (0, -1.34, 1.96)], [0.18, 0.14, 0.09, 0.02], y)
    out = [
        (0, -0.35),
        (1.0, -0.6),
        (2.1, -0.5),
        (2.7, -0.25),
        (2.3, -0.05),
        (2.65, 0.15),
        (2.15, 0.25),
        (2.4, 0.55),
        (1.8, 0.5),
        (1.2, 0.75),
        (0, 0.6),
    ]
    for s in (1, -1):
        wing((s * 0.35, 0.05, 1.75), out, d, s, 30, 0.12)
        wing((s * 0.35, -0.03, 1.82), [(0, -0.3), (1.0, -0.5), (1.6, -0.35), (0.9, 0.15), (0, 0.3)], br, s, 30, 0.15)
        limb([(s * 0.25, 0.0, 1.1), (s * 0.3, -0.2, 0.6)], [0.19, 0.1], y)
        for a in (-0.18, 0, 0.18):
            limb(
                [(s * 0.3, -0.2, 0.6), (s * 0.3 + a, -0.55, 0.45), (s * 0.3 + a, -0.62, 0.28)],
                [0.08, 0.06, 0.015],
                y,
                6,
            )
    fan = extrude([(-0.25, 0), (-0.6, 0.9), (-0.2, 1.05), (0.2, 1.05), (0.6, 0.9), (0.25, 0)], 0.11, w, plane="xy")
    fan.location, fan.rotation_euler = (0, 0.55, 1.15), (math.radians(-35), 0, 0)


# ---------------------------------------------------------------- objects


@thing("bone", 0.22)
def bone():
    c = "#f7e3ad"
    tube(
        [(-1.3, 0, 0.35), (-0.8, 0, 0.35), (0, 0, 0.35), (0.8, 0, 0.35), (1.3, 0, 0.35)],
        [0.3, 0.22, 0.2, 0.22, 0.3],
        c,
        14,
    )
    for x in (-1.45, 1.45):
        for y in (-0.3, 0.3):
            ball(0.38, (x, y, 0.35), c, sides=16)


@thing("empty nest", 0.18)
def empty_nest():
    cols = ["#a8753f", "#8a5c30", "#c49558", "#754c28"]
    lathe(
        [(0, 0), (0.75, 0.05), (1.2, 0.45), (1.3, 0.8), (1.0, 0.85), (0.8, 0.45), (0.45, 0.28), (0, 0.25)],
        "#7d5530",
        sides=24,
    )
    for i in range(46):
        a0 = i * 2.39996
        ring = i % 4
        R, z = ((1.2, 0.8), (1.28, 0.55), (1.0, 0.86), (1.0, 0.25))[ring]
        pts = []
        for k in range(6):
            a = a0 + k * 0.36
            rr = R + 0.11 * math.sin(k * 1.9 + i)
            pts.append((rr * math.cos(a), rr * math.sin(a), z + 0.1 * math.sin(k * 1.3 + i * 0.7)))
        tube(pts, [0.035, 0.06, 0.065, 0.06, 0.05, 0.02], cols[(i * 3 + i // 4) % 4], 5)
    for i in range(12):
        a = i * 0.9
        tube(
            [(0.75 * math.cos(a), 0.75 * math.sin(a), 0.38), (0.6 * math.cos(a + 1.5), 0.6 * math.sin(a + 1.5), 0.32)],
            0.035,
            cols[i % 4],
            5,
        )


@thing("feather", 0.25)
def feather():
    """Standing on its quill, leaning."""
    base, dark, tip = "#b0763a", "#6e4630", "#c9955a"

    def lean(z):
        return 0.16 * z * z

    def vane(z):
        t = (z - 0.7) / 2.7
        return 0.62 * math.sin(math.pi * min(max(t * 0.82 + 0.09, 0), 1)) ** 0.7 * (1 - max(t - 0.75, 0) * 3.4)

    zs = [0.7 + 2.7 * i / 30 for i in range(31)]
    for s in (1, -1):
        for i in range(30):
            z0, z1 = zs[i], zs[i + 1]
            w0, w1 = vane(z0), vane(z1)
            if (i in (9, 19) and s > 0) or (i in (6, 15) and s < 0):
                w0 *= 0.7
            col = dark if (i // 3) % 3 == 1 else (tip if i > 23 else base)
            if i < 4:
                col = "#ead9bd"
            outline = [
                (lean(z0), z0),
                (lean(z0 + 0.2) + s * max(w0, 0.02), z0 + 0.2),
                (lean(z1 + 0.2) + s * max(w1, 0.02), z1 + 0.2),
                (lean(z1), z1),
            ]
            extrude(outline, 0.07, col)
    pts = [(lean(z), 0, z) for z in [0, 0.5, 1.0, 1.6, 2.2, 2.8, 3.3, 3.55]]
    tube(pts, [0.035, 0.075, 0.07, 0.065, 0.06, 0.05, 0.04, 0.015], "#e6ddcf", 8)


@thing("footprint", 0.3)
def footprint():
    """Two shoe prints, as in the picture: an outlined sole and heel each."""
    ink = "#26221f"
    for s, y0 in ((-1, 0.55), (1, -0.15)):
        x0 = s * 0.6
        sole = [
            (0, 1.75),
            (0.3, 1.65),
            (0.45, 1.3),
            (0.4, 0.8),
            (0.25, 0.35),
            (0.27, 0.0),
            (-0.27, 0.0),
            (-0.26, 0.4),
            (-0.4, 0.85),
            (-0.45, 1.3),
            (-0.3, 1.65),
        ]
        heel = [(-0.27, -0.06), (0.27, -0.06), (0.27, -0.45), (0.17, -0.68), (0, -0.75), (-0.17, -0.68), (-0.27, -0.45)]
        for outline in (sole, heel):
            tube([(x0 + x, y0 + y, 0.09) for x, y in outline], 0.095, ink, 8, closed=True)
            extrude([(x0 + x, y0 + y) for x, y in outline], 0.08, "#4a423c", at=(0, 0, 0.05), plane="xy")


# ---------------------------------------------------------------- mammals


def ears_round(c, radii, d, r, colour, inner=None):
    for s in (1, -1):
        p = surf(c, radii, (d[0] * s, d[1], d[2]), 1.0)
        p = (p[0] * 1.04, p[1], p[2] + r * 0.45)
        E(p, (r, r * 0.45, r), colour)
        if inner:
            E((p[0], p[1] - r * 0.36, p[2]), (r * 0.62, r * 0.18, r * 0.62), inner, sides=10)


def ears_point(x, y, z, h, r, colour, inner=None, lean=0.25):
    for s in (1, -1):
        cone((s * x, y, z), (s * (x + h * lean), y, z + h), r, colour, 10)
        if inner:
            cone(
                (s * x, y - r * 0.55, z + h * 0.15),
                (s * (x + h * lean * 0.85), y - r * 0.2, z + h * 0.82),
                r * 0.55,
                inner,
                8,
            )


@thing("badger", 0.8)
def badger():
    g, d, w = "#a3a3a6", "#35353a", WHITE
    E((0, 0.2, 1.0), (0.72, 1.2, 0.62), g, sides=20)
    E((0, 0.1, 0.78), (0.6, 1.0, 0.45), d)
    head, hr = (0, -1.1, 1.05), (0.5, 0.55, 0.43)
    E(head, hr, w, sides=18)
    cone((0, -1.3, 1.0), (0, -2.0, 0.85), 0.33, w, 12, tip=0.11)
    ball(0.13, (0, -2.02, 0.87), d)
    for s in (1, -1):
        limb(
            [(s * 0.17, -1.9, 0.98), (s * 0.29, -1.55, 1.24), (s * 0.36, -1.15, 1.37), (s * 0.34, -0.75, 1.35)],
            [0.05, 0.13, 0.17, 0.1],
            d,
        )
        ball(0.065, (s * 0.37, -1.55, 1.32), BLACK, sides=8)
        ball(0.022, (s * 0.39, -1.61, 1.35), w, sides=6)
    ears_round(head, hr, (0.75, 0.3, 0.7), 0.16, d, w)
    legs4(0.45, -0.55, 0.85, 0.8, 0.17, d)
    limb([(0, 1.25, 1.1), (0, 1.65, 0.95), (0, 1.9, 0.75)], [0.28, 0.2, 0.08], g)
    ball(0.11, (0, 1.9, 0.75), w)


@thing("bear", 1.8)
def bear():
    c, d, m = "#7d5345", "#5e3d33", "#f0a257"
    E((0, 0.3, 1.45), (0.85, 1.25, 0.82), c, sides=20)
    E((0, -0.35, 1.7), (0.75, 0.7, 0.75), c, sides=18)
    head, hr = (0, -1.15, 2.2), (0.66, 0.6, 0.6)
    E(head, hr, c, sides=20)
    E((0, -1.67, 2.02), (0.36, 0.34, 0.27), m)
    E((0, -1.98, 2.1), (0.16, 0.09, 0.12), BLACK)
    tube([(-0.14, -1.94, 1.9), (0, -1.99, 1.86), (0.14, -1.94, 1.9)], 0.025, BLACK, 6)
    eyes(head, hr, (0.45, -0.82, 0.3), 0.085)
    ears_round(head, hr, (0.7, 0.0, 0.72), 0.25, c, "#bb8b72")
    legs4(0.52, -0.45, 1.05, 1.3, 0.28, c, d, 0.31)
    ball(0.2, (0, 1.54, 1.65), d)


@thing("beaver", 0.9)
def beaver():
    """Sitting up with its flat tail behind."""
    c, d, m = "#a5754f", "#76503a", "#d8b08a"
    E((0, 0.2, 0.95), (0.72, 0.75, 0.88), c, rot=(-15, 0, 0), sides=20)
    E((0, -0.2, 0.92), (0.52, 0.45, 0.65), m, rot=(-15, 0, 0))
    head, hr = (0, -0.25, 1.95), (0.55, 0.52, 0.5)
    E(head, hr, c, sides=20)
    E((0, -0.7, 1.82), (0.34, 0.24, 0.24), m)
    E((0, -0.92, 1.93), (0.14, 0.09, 0.1), BLACK)
    for s in (1, -1):
        box((0.11, 0.06, 0.24), (s * 0.063, -0.86, 1.55), WHITE, bevel=0.015)
        limb([(s * 0.5, -0.05, 1.35), (s * 0.38, -0.55, 1.12), (s * 0.12, -0.68, 1.18)], [0.2, 0.13, 0.1], d)
        E((s * 0.48, -0.25, 0.14), (0.24, 0.5, 0.14), d)
        E((s * 0.55, 0.15, 0.5), (0.3, 0.42, 0.42), c)
    eyes(head, hr, (0.55, -0.75, 0.3), 0.075)
    ears_round(head, hr, (0.7, 0.2, 0.7), 0.15, d)
    limb([(0, 0.7, 0.45), (0, 1.15, 0.18)], [0.22, 0.14], d)
    E((0, 1.7, 0.12), (0.52, 0.8, 0.1), "#5b4038", sides=20)
    for k in (-0.3, 0, 0.3):
        for s in (1, -1):
            tube([(k - 0.18 * s, 1.35, 0.22), (k + 0.18 * s, 2.05, 0.215)], 0.022, "#8a675a", 4)


@thing("bison", 3.0)
def bison():
    body, mane, d, h = "#8a6054", "#553831", "#3c2824", "#f0dcae"
    E((0, 0.6, 1.55), (0.72, 1.2, 0.7), body, rot=(-6, 0, 0), sides=20)
    E((0, -0.35, 1.9), (0.92, 0.95, 1.02), mane, sides=20)
    head, hr = (0, -1.4, 1.65), (0.55, 0.5, 0.62)
    E(head, hr, body)
    E((0, -1.55, 2.12), (0.55, 0.42, 0.32), mane)
    E((0, -1.75, 1.3), (0.34, 0.32, 0.3), "#a67c6d")
    for s in (1, -1):
        ball(0.06, (s * 0.15, -2.03, 1.38), BLACK, sides=8)
        limb([(s * 0.42, -1.45, 2.05), (s * 0.82, -1.45, 2.12), (s * 0.9, -1.48, 2.55)], [0.14, 0.1, 0.02], h)
        E((s * 0.62, -1.3, 1.85), (0.2, 0.08, 0.11), body)
    eyes(head, hr, (0.55, -0.78, 0.2), 0.08)
    cone((0, -1.65, 1.15), (0, -1.55, 0.5), 0.27, mane)
    for s in (1, -1):
        limb([(s * 0.48, -0.55, 1.45), (s * 0.45, -0.55, 0.18)], [0.3, 0.16], mane)
        limb([(s * 0.43, 1.3, 1.45), (s * 0.43, 1.45, 0.75), (s * 0.43, 1.35, 0.18)], [0.28, 0.17, 0.13], body)
        for y in (-0.55, 1.35):
            cyl(0.19, 0.22, (s * 0.44, y, 0.11), d, sides=10)
    limb([(0, 1.7, 1.75), (0, 2.0, 1.45), (0, 2.05, 1.0)], [0.09, 0.06, 0.05], body)
    E((0, 2.06, 0.85), (0.13, 0.13, 0.25), mane)


@thing("black cat", 0.6)
def black_cat():
    """Walking, tail up."""
    c, pink = "#434347", "#c98a8a"
    E((0, 0.3, 1.2), (0.45, 0.95, 0.45), c, sides=18)
    head, hr = (0, -0.85, 1.85), (0.55, 0.48, 0.47)
    E(head, hr, c, sides=20)
    limb([(0, -0.4, 1.3), (0, -0.75, 1.7)], 0.3, c, 12)
    eyes(head, hr, (0.45, -0.86, 0.15), 0.085, colour=BLACK, white="#cbe36a")
    ears_point(0.3, -0.85, 2.17, 0.45, 0.2, c, pink)
    ball(0.055, (0, -1.34, 1.74), pink, sides=8)
    for s in (1, -1):
        for dz in (0.04, -0.08):
            tube([(s * 0.15, -1.3, 1.69 + dz * 0.4), (s * 0.75, -1.25, 1.69 + dz * 1.8)], 0.012, "#dddddd", 4)
        for y, b in ((-0.3, -0.14), (0.95, 0.16)):
            limb([(s * 0.27, y, 1.15), (s * 0.28, y + b * s, 0.13)], [0.2, 0.12], c)
            E((s * 0.28, y + b * s - 0.08, 0.1), (0.15, 0.2, 0.1), c)
    limb(
        [(0, 1.15, 1.35), (0, 1.55, 1.7), (0, 1.62, 2.25), (0, 1.4, 2.6), (0, 1.2, 2.6)],
        [0.15, 0.13, 0.12, 0.11, 0.1],
        c,
    )


@thing("cat", 0.45)
def cat():
    """Sitting upright, ginger."""
    c, stripe, w, pink = "#ffbe1f", "#f08a0c", "#fff4dc", "#ff9d9d"
    E((0, 0.25, 0.85), (0.6, 0.65, 0.85), c, rot=(-14, 0, 0), sides=20)
    E((0, -0.18, 0.95), (0.34, 0.3, 0.55), w, rot=(-12, 0, 0))
    head, hr = (0, -0.12, 2.05), (0.8, 0.65, 0.62)
    E(head, hr, c, sides=24)
    for s in (1, -1):
        E((s * 0.16, -0.7, 1.86), (0.2, 0.13, 0.14), w)
        for dz in (0.06, -0.1):
            tube([(s * 0.25, -0.79, 1.86 + dz * 0.4), (s * 1.0, -0.66, 1.86 + dz * 1.8)], 0.014, "#5a4330", 4)
        E((s * 0.5, 0.25, 0.45), (0.28, 0.5, 0.42), c)
        E((s * 0.5, -0.12, 0.11), (0.18, 0.3, 0.11), w)
        limb([(s * 0.24, -0.25, 1.15), (s * 0.24, -0.45, 0.14)], [0.17, 0.13], c)
        E((s * 0.24, -0.52, 0.11), (0.17, 0.22, 0.11), w)
        for z in (0.12, -0.08):
            patch(head, hr, (s * 0.93, -0.3, z), (0.2, 0.05), stripe)
    for x in (-0.2, 0, 0.2):
        patch(head, hr, (x, -0.62, 0.72), (0.05, 0.19), stripe)
    eyes(head, hr, (0.38, -0.88, 0.1), 0.095)
    E((0, -0.83, 1.93), (0.09, 0.05, 0.055), pink)
    ears_point(0.45, -0.12, 2.45, 0.58, 0.29, c, pink, lean=0.3)
    limb([(0, 0.85, 0.3), (0.6, 0.85, 0.18), (0.95, 0.35, 0.16), (0.9, -0.25, 0.18)], [0.17, 0.17, 0.16, 0.14], c)
    ball(0.145, (0.9, -0.25, 0.18), stripe)


@thing("boar", 1.5)
def boar():
    c, d, m = "#855a50", "#553730", "#b08478"
    E((0, 0.3, 1.2), (0.7, 1.15, 0.72), c, sides=20)
    head, hr = (0, -0.95, 1.3), (0.56, 0.62, 0.55)
    E(head, hr, c)
    limb([(0, -1.2, 1.2), (0, -1.95, 0.95)], [0.4, 0.23], c, 12)
    cyl(0.25, 0.14, (0, -2.02, 0.93), m, axis="y", sides=14, rot=(14, 0, 0))
    for s in (1, -1):
        ball(0.055, (s * 0.09, -2.1, 0.94), BLACK, sides=8)
        limb([(s * 0.22, -1.7, 0.88), (s * 0.45, -1.92, 0.92), (s * 0.48, -1.94, 1.27)], [0.09, 0.07, 0.01], "#fff1cf")
    eyes(head, hr, (0.6, -0.65, 0.42), 0.075)
    ears_point(0.36, -0.75, 1.65, 0.55, 0.2, d, m, lean=0.5)
    for _i, y in enumerate((-0.8, -0.5, -0.2, 0.1, 0.4, 0.7, 1.0)):
        z = 1.2 + 0.72 * math.sqrt(max(1 - ((y - 0.3) / 1.15) ** 2, 0.15))
        if y < -0.55:
            z = max(z, 1.82)
        cone((0, y, z - 0.16), (0, y + 0.3, z + 0.3), 0.19, d)
    legs4(0.42, -0.45, 1.0, 0.9, 0.16, d, BLACK)
    limb([(0, 1.4, 1.4), (0, 1.7, 1.2), (0, 1.75, 0.95)], [0.07, 0.05, 0.04], c)
    cone((0, 1.75, 1.05), (0, 1.85, 0.6), 0.12, d)


@thing("camel", 2.8)
def camel():
    """Two humps."""
    c, d, light = "#f2ae38", "#c07f22", "#ffd27a"
    E((0, 0.4, 2.0), (0.55, 1.15, 0.6), c, sides=20)
    for y in (0.0, 0.85):
        lathe([(0.48, 0), (0.4, 0.3), (0.26, 0.58), (0.1, 0.72), (0, 0.75)], c, at=(0, y, 2.35), sides=14)
    limb([(0, -0.45, 1.95), (0, -1.05, 1.95), (0, -1.35, 2.45), (0, -1.45, 3.05)], [0.36, 0.25, 0.19, 0.18], c, 12)
    head, hr = (0, -1.6, 3.15), (0.28, 0.42, 0.28)
    E(head, hr, c)
    E((0, -1.98, 3.05), (0.23, 0.33, 0.2), light)
    for s in (1, -1):
        ball(0.04, (s * 0.1, -2.27, 3.11), d, sides=8)
        cone((s * 0.19, -1.4, 3.35), (s * 0.34, -1.33, 3.65), 0.1, d)
    eyes(head, hr, (0.82, -0.45, 0.35), 0.065)
    for s in (1, -1):
        for y, b in ((-0.3, -0.05), (1.15, 0.16)):
            limb([(s * 0.34, y, 1.85), (s * 0.34, y + b, 0.95), (s * 0.34, y, 0.14)], [0.24, 0.11, 0.095], c)
            E((s * 0.34, y - 0.05, 0.1), (0.17, 0.22, 0.1), d)
    limb([(0, 1.45, 2.15), (0, 1.7, 1.7), (0, 1.72, 1.25)], [0.08, 0.05, 0.045], c)
    E((0, 1.72, 1.15), (0.09, 0.09, 0.2), d)


@thing("chipmunk", 0.25)
def chipmunk():
    """Sitting up with an acorn."""
    c, d, light = "#c4855a", "#5d3a2c", "#f7d9ae"
    body, br = (0, 0.1, 0.85), (0.55, 0.6, 0.78)
    E(body, br, c, sides=20)
    E((0, -0.22, 0.82), (0.38, 0.33, 0.62), light)
    head, hr = (0, -0.22, 1.85), (0.52, 0.55, 0.47)
    E(head, hr, c, sides=20)
    E((0, -0.66, 1.72), (0.26, 0.2, 0.19), light)
    ball(0.075, (0, -0.86, 1.8), d, sides=10)
    eyes(head, hr, (0.62, -0.65, 0.3), 0.09)
    ears_point(0.3, -0.1, 2.18, 0.34, 0.15, c, light)
    for s in (1, -1):
        for x, colour in ((0.55, d), (0.75, light), (0.95, d)):
            tube(
                [
                    surf(body, br, (s * x, math.cos(a), math.sin(a)), 1.0)
                    for a in [math.radians(t) for t in (-30, -10, 10, 30, 50, 65)]
                ],
                0.042,
                colour,
                6,
            )
        tube(
            [surf(head, hr, (s * 0.8, y, z), 1.0) for y, z in ((-0.75, 0.32), (-0.3, 0.48), (0.2, 0.55), (0.7, 0.5))],
            0.035,
            d,
            6,
        )
        limb([(s * 0.38, -0.2, 1.22), (s * 0.3, -0.55, 0.95), (s * 0.12, -0.66, 1.04)], [0.15, 0.09, 0.08], c)
        E((s * 0.42, 0.05, 0.48), (0.25, 0.45, 0.42), c)
        E((s * 0.36, -0.3, 0.1), (0.15, 0.38, 0.1), c)
    E((0, -0.7, 1.1), (0.16, 0.16, 0.19), "#9c5a28")
    E((0, -0.7, 1.25), (0.19, 0.19, 0.09), d)
    path = [(0, 0.55, 0.35), (0, 1.15, 0.45), (0, 1.3, 1.05), (0, 1.05, 1.6), (0, 1.15, 2.05), (0, 1.5, 2.15)]
    limb(path, [0.18, 0.34, 0.4, 0.38, 0.32, 0.16], c, 12)
    for s in (1, -1):
        tube(
            [
                (s * r * 0.9, y + 0.05, z)
                for (_, y, z), r in zip(path, [0.18, 0.34, 0.4, 0.38, 0.32, 0.16], strict=False)
            ],
            0.06,
            d,
            6,
        )


@thing("elephant", 5.0)
def elephant():
    g, d, w, pink = "#a9a9ad", "#8a8a90", "#fff6dc", "#c4a6a8"
    E((0, 0.45, 2.05), (1.0, 1.45, 1.05), g, sides=24)
    head, hr = (0, -1.15, 2.6), (0.75, 0.68, 0.8)
    E(head, hr, g, sides=20)
    limb(
        [(0, -1.6, 2.5), (0, -2.05, 1.9), (0, -2.15, 1.15), (0, -2.15, 0.6), (0, -2.45, 0.45), (0, -2.65, 0.65)],
        [0.38, 0.28, 0.2, 0.16, 0.13, 0.11],
        g,
        12,
    )
    for s in (1, -1):
        E((s * 1.05, -0.9, 2.65), (0.62, 0.12, 0.82), d, rot=(0, s * 8, -s * 18), sides=18)
        E((s * 1.05, -1.0, 2.62), (0.45, 0.08, 0.62), pink, rot=(0, s * 8, -s * 18))
        limb([(s * 0.34, -1.6, 2.15), (s * 0.45, -2.1, 1.65), (s * 0.47, -2.5, 1.75)], [0.13, 0.1, 0.02], w)
        for y in (-0.4, 1.3):
            limb([(s * 0.6, y, 1.8), (s * 0.6, y, 0.25)], [0.42, 0.33], g, 12)
            cyl(0.35, 0.35, (s * 0.6, y, 0.175), g, sides=14)
            for a in (-0.45, 0, 0.45):
                ball(0.09, (s * 0.6 + math.sin(a) * 0.34, y - math.cos(a) * 0.34, 0.1), w, sides=8)
    eyes(head, hr, (0.55, -0.78, 0.12), 0.09)
    limb([(0, 1.8, 2.35), (0, 2.05, 1.8), (0, 2.05, 1.2)], [0.1, 0.06, 0.05], g)
    E((0, 2.05, 1.08), (0.1, 0.1, 0.2), "#55555a")


@thing("ewe", 1.3)
def ewe():
    wool, d = "#f4f2ee", "#77777c"
    E((0, 0.3, 1.35), (0.68, 0.95, 0.62), wool, sides=20)
    for i in range(34):
        z = 1 - 2 * (i + 0.5) / 34
        a = i * 2.39996
        dd = (math.cos(a) * math.sqrt(1 - z * z), math.sin(a) * math.sqrt(1 - z * z), z)
        ball(0.27, surf((0, 0.3, 1.35), (0.62, 0.9, 0.56), dd), wool, sides=10)
    head, hr = (0, -0.98, 1.8), (0.36, 0.4, 0.45)
    E(head, hr, "#e9e3da")
    for x, y, z, r in (
        (0, -0.93, 2.24, 0.25),
        (-0.22, -0.88, 2.14, 0.2),
        (0.22, -0.88, 2.14, 0.2),
        (0, -0.68, 2.08, 0.3),
    ):
        ball(r, (x, y, z), wool, sides=10)
    eyes(head, hr, (0.55, -0.78, 0.2), 0.065)
    tube([(-0.1, -1.36, 1.68), (0, -1.385, 1.6), (0.1, -1.36, 1.68)], 0.025, BLACK, 6)
    tube([(0, -1.385, 1.6), (0, -1.34, 1.5)], 0.025, BLACK, 6)
    for s in (1, -1):
        E((s * 0.52, -0.9, 1.93), (0.28, 0.1, 0.12), d, rot=(0, s * 28, 0))
    legs4(0.36, -0.2, 0.85, 1.0, 0.12, d, "#4a4a4e")
    ball(0.25, (0, 1.3, 1.45), wool, sides=10)


@thing("goat", 1.2)
def goat():
    c, d, w, h = "#b5855a", "#4f342a", "#f3eadc", "#8a6650"
    E((0, 0.35, 1.45), (0.52, 0.95, 0.55), c, sides=20)
    limb([(0, -0.3, 1.55), (0, -0.75, 2.15)], [0.36, 0.25], c, 12)
    head, hr = (0, -0.9, 2.3), (0.36, 0.42, 0.4)
    E(head, hr, d)
    E((0, -1.25, 2.12), (0.23, 0.33, 0.21), w)
    ball(0.055, (0, -1.57, 2.17), d, sides=8)
    eyes(head, hr, (0.65, -0.65, 0.3), 0.065, white=w)
    cone((0, -1.2, 2.0), (0, -1.15, 1.4), 0.17, d)
    for s in (1, -1):
        limb(
            [(s * 0.18, -0.85, 2.6), (s * 0.3, -0.68, 3.02), (s * 0.42, -0.3, 3.12), (s * 0.5, -0.05, 2.9)],
            [0.13, 0.1, 0.07, 0.02],
            h,
        )
        E((s * 0.55, -0.82, 2.33), (0.3, 0.1, 0.11), c, rot=(0, s * 18, 0))
    legs4(0.31, -0.3, 0.95, 1.2, 0.12, c, d, 0.14)
    for s in (1, -1):
        for y in (-0.3, 0.95):
            limb([(s * 0.31, y, 0.5), (s * 0.31, y, 0.15)], 0.125, d)
    cone((0, 1.2, 1.7), (0, 1.55, 2.15), 0.17, d)


@thing("giraffe", 5.0)
def giraffe():
    y, brown, d, m = "#ffbe1f", "#b5651d", "#6e3f1f", "#ffe3a3"
    body, br = (0, 0.4, 2.45), (0.5, 0.9, 0.55)
    E(body, br, y, rot=(0, 0, 0), sides=20)
    a, b = Vector((0, -0.2, 2.7)), Vector((0, -1.05, 4.75))
    limb([a, b], [0.34, 0.17], y, 12)
    head, hr = (0, -1.2, 4.9), (0.26, 0.38, 0.26)
    E(head, hr, y)
    E((0, -1.55, 4.8), (0.19, 0.26, 0.17), m)
    eyes(head, hr, (0.8, -0.45, 0.35), 0.065)
    for s in (1, -1):
        ball(0.035, (s * 0.09, -1.78, 4.86), d, sides=8)
        limb([(s * 0.11, -1.1, 5.08), (s * 0.15, -1.05, 5.45)], 0.05, y)
        ball(0.09, (s * 0.15, -1.05, 5.46), d, sides=8)
        cone((s * 0.2, -1.05, 4.98), (s * 0.6, -1.0, 5.12), 0.11, y)
    for i in range(9):
        p = a.lerp(b, i / 8)
        r = 0.34 - 0.17 * i / 8
        cone((0, p.y + r * 0.75, p.z + r * 0.3), (0, p.y + r + 0.16, p.z + r * 0.45 + 0.08), 0.12, brown)
    for i in range(6):
        p = a.lerp(b, 0.12 + i * 0.15)
        r = 0.34 - 0.17 * (0.12 + i * 0.15)
        for s in (1, -1):
            dy = 0.06 if (i % 2) == (s > 0) else -0.06
            E((s * r * 0.93, p.y + dy, p.z), (0.045, r * 0.55, r * 0.62), brown, rot=(22, 0, 0), sides=7)
        E((0, p.y - r * 0.93, p.z - r * 0.4 + 0.1), (r * 0.4, 0.05, r * 0.5), brown, rot=(22, 0, 0), sides=7)
    for s in (1, -1):
        for dy, dz in (
            (-0.6, 0.25),
            (-0.45, -0.45),
            (0.0, 0.05),
            (0.12, 0.65),
            (0.55, -0.35),
            (0.65, 0.35),
            (-0.1, -0.7),
        ):
            patch(body, br, (s, dy * 0.9, dz * 0.8), 0.17, brown, sides=7)
    for dx, dy in ((0, -0.2), (-0.35, 0.3), (0.35, 0.35), (0, 0.65)):
        patch(body, br, (dx, dy, 1), 0.16, brown, sides=7)
    for s in (1, -1):
        for yy, bb in ((-0.1, -0.05), (0.95, 0.18)):
            limb([(s * 0.3, yy, 2.3), (s * 0.3, yy + bb, 1.2), (s * 0.3, yy, 0.2)], [0.2, 0.095, 0.08], y)
            E((s * 0.3, yy + bb * 0.6, 1.55), (0.05 + 0.09, 0.14, 0.18), brown, sides=7)
            cyl(0.11, 0.22, (s * 0.3, yy, 0.11), d, sides=10)
    limb([(0, 1.25, 2.6), (0, 1.5, 2.1), (0, 1.55, 1.4)], [0.07, 0.045, 0.035], y)
    E((0, 1.55, 1.25), (0.09, 0.09, 0.25), d)


@thing("gorilla", 1.6)
def gorilla():
    """Knuckle-walking."""
    c, d, face, silver = "#54565a", "#3a3b3f", "#87878c", "#8e9095"
    E((0, -0.15, 1.9), (0.95, 0.75, 0.85), c, rot=(25, 0, 0), sides=20)
    E((0, 0.65, 1.35), (0.68, 0.75, 0.62), silver, rot=(30, 0, 0), sides=18)
    head, hr = (0, -0.85, 2.65), (0.5, 0.48, 0.52)
    E(head, hr, d, sides=18)
    E((0, -0.85, 3.05), (0.22, 0.38, 0.32), d)
    E((0, -1.23, 2.6), (0.34, 0.14, 0.3), face)
    E((0, -1.3, 2.42), (0.29, 0.2, 0.2), face)
    E((0, -1.3, 2.76), (0.39, 0.13, 0.09), d)
    for s in (1, -1):
        ball(0.065, (s * 0.15, -1.37, 2.65), BLACK, sides=8)
        ball(0.04, (s * 0.07, -1.5, 2.48), BLACK, sides=8)
        E((s * 0.5, -0.8, 2.68), (0.1, 0.1, 0.14), face)
        limb([(s * 0.8, -0.4, 2.25), (s * 1.12, -0.6, 1.3), (s * 0.95, -0.9, 0.28)], [0.42, 0.3, 0.24], c, 12)
        E((s * 0.95, -0.98, 0.18), (0.27, 0.32, 0.18), d)
        limb([(s * 0.45, 0.85, 1.25), (s * 0.7, 0.55, 0.75), (s * 0.62, 0.85, 0.22)], [0.38, 0.25, 0.18], c, 10)
        E((s * 0.62, 0.68, 0.14), (0.22, 0.4, 0.14), d)
    tube([(-0.15, -1.47, 2.33), (0, -1.51, 2.36), (0.15, -1.47, 2.33)], 0.022, BLACK, 6)


@thing("guide dog", 1.0)
def guide_dog():
    """A golden retriever in a harness with its rigid handle."""
    y, d, harness, teal = "#ffbb18", "#c98708", "#7a5348", "#27b5c4"
    E((0, 0.35, 1.45), (0.46, 0.95, 0.5), y, sides=20)
    E((0, -0.3, 1.5), (0.47, 0.45, 0.55), y)
    limb([(0, -0.45, 1.65), (0, -0.85, 2.25)], [0.34, 0.25], y, 12)
    head, hr = (0, -0.95, 2.4), (0.38, 0.42, 0.36)
    E(head, hr, y, sides=18)
    limb([(0, -1.2, 2.32), (0, -1.65, 2.25)], [0.22, 0.16], y, 12)
    ball(0.11, (0, -1.78, 2.3), BLACK, sides=10)
    eyes(head, hr, (0.55, -0.75, 0.38), 0.065)
    for s in (1, -1):
        E((s * 0.42, -0.82, 2.33), (0.09, 0.2, 0.38), d, rot=(0, -s * 20, 0))
    torus(0.31, 0.06, (0, -0.64, 1.95), teal, rot=(36, 0, 0))
    for yy, rr in ((-0.28, 0.54), (0.35, 0.49)):
        ring = [
            (0.47 * math.cos(math.radians(t)) * (rr / 0.49), yy, 1.45 + rr * math.sin(math.radians(t)))
            for t in range(0, 360, 20)
        ]
        tube(ring, 0.065, harness, 6, closed=True)
    for s in (1, -1):
        tube([(s * 0.47, -0.28, 1.6), (s * 0.48, 0.35, 1.55)], 0.07, harness, 6)
        tube([(s * 0.42, -0.25, 1.75), (s * 0.27, 0.45, 2.75), (s * 0.18, 0.75, 2.85)], 0.04, "#c9ccd0", 8)
    tube([(-0.2, 0.75, 2.85), (0.2, 0.75, 2.85)], 0.075, "#55585e", 8)
    legs4(0.28, -0.3, 0.95, 1.3, 0.12, y, bend=0.08)
    for s in (1, -1):
        for yy in (-0.3, 0.95):
            E((s * 0.28, yy - 0.08, 0.1), (0.14, 0.2, 0.1), y)
    limb([(0, 1.2, 1.6), (0, 1.65, 1.8), (0, 1.85, 2.2)], [0.16, 0.11, 0.05], y)


@thing("hamster", 0.14)
def hamster():
    c, w, pink = "#f2a558", "#ffe6c8", "#ff9fae"
    E((0, 0.3, 0.8), (0.75, 0.95, 0.72), c, sides=20)
    E((0, 0.0, 0.62), (0.62, 0.75, 0.5), w)
    head, hr = (0, -0.6, 1.3), (0.68, 0.58, 0.6)
    E(head, hr, c, sides=24)
    for s in (1, -1):
        E((s * 0.36, -0.86, 1.08), (0.4, 0.34, 0.3), w, sides=16)
        ball(0.09, (s * 0.33, -1.13, 1.42), BLACK, sides=10)
        for dz in (0.05, -0.1):
            tube([(s * 0.3, -1.16, 1.14 + dz * 0.4), (s * 0.98, -1.0, 1.14 + dz * 1.8)], 0.014, "#7a5a40", 4)
        E((s * 0.28, -0.75, 0.55), (0.14, 0.2, 0.11), pink)
        E((s * 0.4, -0.45, 0.19), (0.16, 0.27, 0.15), pink)
        E((s * 0.45, 0.55, 0.19), (0.18, 0.3, 0.15), pink)
    patch(head, hr, (0, -0.85, 0.5), (0.09, 0.27), w, sides=12)
    E((0, -1.2, 1.24), (0.1, 0.07, 0.07), pink)
    box((0.14, 0.06, 0.17), (0, -1.16, 0.96), "#ffffff", bevel=0.015)
    ears_round(head, hr, (0.7, 0.1, 0.72), 0.24, c, pink)
    ball(0.15, (0, 1.25, 0.75), w)


@thing("hedgehog", 0.25)
def hedgehog():
    c, d, face, pink = "#80574b", "#5e3d34", "#ffd9c2", "#f59aa0"
    C, R = (0, 0.3, 0.8), (0.8, 1.05, 0.68)
    E(C, R, c, sides=20)
    n = 150
    for i in range(n):
        z = 1 - 2 * (i + 0.5) / n
        a = i * 2.39996
        dd = (math.cos(a) * math.sqrt(1 - z * z), math.sin(a) * math.sqrt(1 - z * z), z)
        if z < -0.35 or (dd[1] < -0.55 and z < 0.65):
            continue
        base = surf(C, R, dd, 0.92)
        v = Vector((dd[0], dd[1] + 0.8, dd[2] + 0.15)).normalized()
        cone(base, tuple(Vector(base) + v * 0.42), 0.1, d if i % 3 else "#a87a68", 5)
    E((0, -0.45, 0.65), (0.5, 0.55, 0.45), face)
    cone((0, -0.75, 0.66), (0, -1.45, 0.6), 0.3, face, 12, tip=0.08)
    ball(0.11, (0, -1.46, 0.61), BLACK, sides=10)
    for s in (1, -1):
        ball(0.075, (s * 0.26, -0.99, 0.82), BLACK, sides=8)
        E((s * 0.42, -0.62, 1.02), (0.17, 0.09, 0.18), face)
        E((s * 0.42, -0.7, 1.02), (0.1, 0.05, 0.11), pink)
        for y in (-0.4, 0.75):
            limb([(s * 0.4, y, 0.45), (s * 0.45, y - 0.12, 0.1)], 0.13, face)


@thing("hippopotamus", 3.5)
def hippopotamus():
    c, d, m, pink = "#8c6258", "#6b4940", "#b0877c", "#d98f8f"
    E((0, 0.45, 1.35), (0.9, 1.35, 0.85), c, sides=24)
    head, hr = (0, -0.95, 1.55), (0.68, 0.6, 0.6)
    E(head, hr, c)
    E((0, -1.65, 1.22), (0.72, 0.55, 0.48), m, sides=20)
    E((0, -1.6, 0.92), (0.6, 0.48, 0.22), m)
    tube([(x, -1.65 - 0.55 * math.sqrt(1 - (x / 0.72) ** 2), 1.03) for x in (-0.55, -0.3, 0, 0.3, 0.55)], 0.035, d, 6)
    for s in (1, -1):
        E((s * 0.3, -2.02, 1.52), (0.16, 0.16, 0.12), m)
        ball(0.065, (s * 0.3, -2.14, 1.58), BLACK, sides=8)
        ball(0.19, (s * 0.38, -1.25, 1.97), c)
        ball(0.085, (s * 0.41, -1.42, 2.02), BLACK, sides=8)
        cone((s * 0.45, -0.8, 1.98), (s * 0.65, -0.75, 2.38), 0.17, c, 10, tip=0.06)
        cone((s * 0.47, -0.89, 2.08), (s * 0.62, -0.83, 2.29), 0.08, pink, 8, tip=0.03)
        cone((s * 0.32, -2.08, 0.98), (s * 0.32, -2.14, 1.14), 0.07, WHITE, 8)
    legs4(0.55, -0.4, 1.25, 1.0, 0.27, c, d, 0.3)
    limb([(0, 1.7, 1.55), (0, 1.95, 1.15)], [0.11, 0.05], c)


@thing("kangaroo", 1.6)
def kangaroo():
    c, d, light = "#c5704a", "#8f4a32", "#f0c3a0"
    E((0, 0.1, 1.75), (0.45, 0.55, 0.85), c, rot=(28, 0, 0), sides=18)
    E((0, -0.14, 1.72), (0.3, 0.38, 0.62), light, rot=(28, 0, 0))
    limb([(0, -0.25, 2.25), (0, -0.62, 2.75)], [0.27, 0.19], c, 12)
    head, hr = (0, -0.72, 2.9), (0.28, 0.33, 0.27)
    E(head, hr, c)
    limb([(0, -0.85, 2.87), (0, -1.28, 2.74)], [0.19, 0.1], c, 10)
    ball(0.085, (0, -1.33, 2.77), BLACK, sides=8)
    eyes(head, hr, (0.75, -0.55, 0.3), 0.055)
    ears_point(0.14, -0.62, 3.08, 0.55, 0.13, c, light, lean=0.35)
    for s in (1, -1):
        limb([(s * 0.34, -0.2, 2.1), (s * 0.4, -0.55, 1.7), (s * 0.3, -0.85, 1.6)], [0.14, 0.09, 0.07], c)
        E((s * 0.4, 0.35, 1.15), (0.22, 0.52, 0.42), c, rot=(-30, 0, 0))
        limb([(s * 0.42, 0.05, 0.95), (s * 0.42, 0.65, 0.45), (s * 0.42, 0.45, 0.2)], [0.2, 0.11, 0.09], c)
        limb([(s * 0.42, 0.5, 0.12), (s * 0.42, -0.45, 0.1)], [0.12, 0.09], d)
    limb([(0, 0.45, 1.25), (0, 1.15, 0.55), (0, 1.85, 0.2), (0, 2.6, 0.13)], [0.3, 0.21, 0.13, 0.05], c, 12)


@thing("koala", 0.7)
def koala():
    """Clinging to a branch, with leaves."""
    g, w, d, leaf = "#939396", "#e9e6e2", "#37373c", "#5f9a3a"
    cyl(0.27, 3.4, (0, -0.35, 1.7), "#8a6342", sides=12)
    limb([(0, -0.35, 2.55), (-0.75, -0.6, 3.05)], [0.13, 0.07], "#8a6342")
    for x, z, a in ((-0.85, 3.2, -35), (-0.95, 2.95, 25), (-0.65, 3.25, -75)):
        E((x, -0.62, z), (0.3, 0.06, 0.13), leaf, rot=(0, a, 0))
    E((0, 0.3, 1.35), (0.65, 0.58, 0.8), g, sides=20)
    # the head sits to one side of the trunk so the face shows
    head, hr = (0.28, -0.45, 2.4), (0.68, 0.55, 0.57)
    E((0.15, 0.0, 2.05), (0.5, 0.45, 0.5), g)
    E(head, hr, g, sides=24)
    for s in (1, -1):
        p = (head[0] + s * 0.67, head[1] + 0.05, head[2] + 0.42)
        ball(0.33, p, g)
        E((p[0], p[1] - 0.27, p[2]), (0.23, 0.11, 0.23), w)
    patch(head, hr, (0, -1, -0.5), (0.3, 0.2), w, sides=14)
    E(surf(head, hr, (0, -1, -0.02), 1.0), (0.17, 0.12, 0.27), d)
    eyes(head, hr, (0.55, -0.8, 0.16), 0.072)
    for s in (1, -1):
        limb([(s * 0.5, 0.2, 1.8), (s * 0.52, -0.35, 1.7), (s * 0.18, -0.64, 1.72)], [0.22, 0.17, 0.13], g)
        limb([(s * 0.48, 0.25, 0.95), (s * 0.55, -0.3, 0.85), (s * 0.16, -0.64, 0.8)], [0.27, 0.2, 0.14], g)


def spots(body, br, dirs, size, colour):
    for d in dirs:
        patch(body, br, d, size, colour, sides=7)


@thing("leopard", 1.9)
def leopard():
    y, d, w = "#ffbc18", "#4a3018", "#fff0c4"
    body, br = (0, 0.3, 1.3), (0.48, 1.15, 0.5)
    E(body, br, y, sides=20)
    E((0, 0.2, 1.1), (0.36, 0.9, 0.34), w)
    limb([(0, -0.55, 1.45), (0, -0.95, 1.8)], [0.36, 0.28], y, 12)
    head, hr = (0, -1.12, 1.92), (0.45, 0.43, 0.4)
    E(head, hr, y, sides=20)
    E((0, -1.5, 1.77), (0.25, 0.18, 0.18), w)
    E((0, -1.68, 1.85), (0.09, 0.05, 0.06), "#c4665a")
    eyes(head, hr, (0.45, -0.85, 0.28), 0.07)
    ears_round(head, hr, (0.7, 0.15, 0.75), 0.17, y, d)
    for x, z in ((0, 0.9), (-0.35, 0.75), (0.35, 0.75), (-0.8, 0.15), (0.8, 0.15), (-0.75, -0.3), (0.75, -0.3)):
        patch(head, hr, (x, -0.5, z), 0.06, d, sides=6)
    for s in (1, -1):
        for yy, zz in (
            (-0.75, 0.3),
            (-0.55, -0.15),
            (-0.3, 0.55),
            (-0.1, 0.05),
            (0.15, 0.45),
            (0.3, -0.25),
            (0.48, 0.2),
            (0.65, 0.6),
            (0.72, -0.1),
        ):
            patch(body, br, (s * 0.8, yy * 1.6, zz), 0.095, d, sides=7)
            patch(body, br, (s * 0.8, yy * 1.6, zz), 0.045, "#d98a10", thick=0.9, sides=6)
    for x, yy in ((0, -0.45), (-0.2, 0), (0.2, 0.25), (0, 0.6), (-0.18, 0.85), (0.22, -0.2)):
        patch(body, br, (x, yy, 0.6), 0.09, d, sides=7)
    for s in (1, -1):
        for yy, b in ((-0.45, -0.2), (1.05, 0.2)):
            limb(
                [(s * 0.28, yy, 1.2), (s * 0.3, yy + b * s * 0.7, 0.65), (s * 0.3, yy + b * s, 0.15)],
                [0.22, 0.14, 0.12],
                y,
            )
            E((s * 0.3, yy + b * s - 0.08, 0.11), (0.16, 0.23, 0.11), y)
            for zz, k in ((0.8, 0.55), (0.45, 0.8)):
                ball(0.05, (s * (0.3 + (0.17 if zz > 0.6 else 0.12)), yy + b * s * k, zz), d, sides=6)
    tail = [(0, 1.35, 1.45), (0, 1.85, 1.15), (0, 2.25, 1.1), (0, 2.55, 1.4), (0, 2.6, 1.75)]
    limb(tail, [0.13, 0.11, 0.1, 0.1, 0.09], y)
    for p in tail[1:4]:
        torus(0.1, 0.035, p, d, axis="y", sides=10)
    ball(0.1, tail[-1], d)


@thing("lion", 2.2)
def lion():
    """Lying down, head up."""
    y, mane, dark, w = "#ffc229", "#8a5440", "#5e382a", "#ffdf9a"
    E((0, 0.55, 0.7), (0.65, 1.15, 0.58), y, sides=20)
    E((0, -0.35, 1.0), (0.6, 0.55, 0.7), y)
    head, hr = (0, -0.85, 1.9), (0.55, 0.45, 0.55)
    E((0, -0.55, 1.85), (0.82, 0.42, 0.82), mane, sides=20)
    for i in range(16):
        a = i * math.tau / 16
        ball(
            0.26,
            (0.76 * math.cos(a), -0.6 + 0.08 * (i % 2), 1.87 + 0.76 * math.sin(a)),
            mane if i % 2 else dark,
            sides=10,
        )
    E(head, hr, y, sides=20)
    for s in (1, -1):
        E((s * 0.15, -1.28, 1.66), (0.2, 0.15, 0.15), w)
        ball(0.17, (s * 0.52, -0.82, 2.45), y)
        ball(0.095, (s * 0.52, -0.96, 2.45), dark, sides=8)
        limb([(s * 0.38, -0.45, 0.85), (s * 0.42, -0.75, 0.22), (s * 0.42, -1.45, 0.18)], [0.26, 0.19, 0.17], y)
        E((s * 0.42, -1.55, 0.17), (0.2, 0.24, 0.17), y)
        E((s * 0.62, 0.95, 0.5), (0.3, 0.55, 0.48), y)
        limb([(s * 0.72, 1.15, 0.2), (s * 0.78, 0.3, 0.14)], [0.18, 0.14], y)
    eyes(head, hr, (0.42, -0.87, 0.18), 0.075)
    E((0, -1.37, 1.79), (0.16, 0.08, 0.1), dark)
    tube([(0, -1.41, 1.72), (0, -1.43, 1.6)], 0.022, dark, 6)
    tube([(-0.14, -1.39, 1.56), (0, -1.43, 1.6), (0.14, -1.39, 1.56)], 0.022, dark, 6)
    limb([(0, 1.6, 0.5), (0.45, 1.95, 0.18), (1.0, 1.7, 0.14), (1.2, 1.1, 0.14)], [0.11, 0.09, 0.08, 0.08], y)
    E((1.21, 0.95, 0.16), (0.16, 0.26, 0.16), mane)
