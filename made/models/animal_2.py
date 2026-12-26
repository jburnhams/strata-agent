"""Animals and animal things, batch animal_2. Animals face -Y."""

import itertools
import math

import bpy
from kit import arc, box, cyl, extrude, lathe, mesh, model, rod, torus, tube
from kit import ball as _ball
from mathutils import Matrix

BLACK = "#222222"
WHITE = "#f5f5f5"


def ball(r, at, colour, scale=(1, 1, 1), sides=12, rot=(0, 0, 0)):
    return _ball(r, at, colour, scale=scale, sides=sides, rot=rot)


def eyes(x, y, z, r, colour=BLACK, white=None):
    for s in (-1, 1):
        if white:
            ball(r * 1.7, (s * x, y + r * 0.9, z), white, sides=10)
        ball(r, (s * x, y - (r * 0.4 if white else 0), z), colour, sides=8)


def limb(pts, r, colour, sides=8):
    """A tube with rounded joints."""
    radii = r if isinstance(r, list) else [r] * len(pts)
    tube(pts, radii, colour, sides)
    for p, q in zip(pts, radii, strict=False):
        ball(q, p, colour, sides=8)


def legs4(x, yf, yb, top, r, colour, foot=None, footr=None):
    for s in (-1, 1):
        for y in (yf, yb):
            limb([(s * x, y, top), (s * x, y, r * 0.8)], [r * 1.15, r], colour)
            cyl(footr or r * 1.08, r * 1.0, (s * x, y, r * 0.5), foot or colour, sides=10)


def leaf(base, tip, width, colour, thick=0.004):
    """A flat pointed blade from base to tip, widest in the middle (horizontal-ish)."""
    bx, by, bz = base
    tx, ty, tz = tip
    dx, dy = tx - bx, ty - by
    d = math.hypot(dx, dy) or 1
    px, py = -dy / d * width / 2, dx / d * width / 2
    mx, my, mz = (bx + tx) / 2, (by + ty) / 2, (bz + tz) / 2
    ring = [base, (mx + px, my + py, mz), tip, (mx - px, my - py, mz)]
    v = [(x, y, z - thick / 2) for x, y, z in ring] + [(x, y, z + thick / 2) for x, y, z in ring]
    mesh(v, [(0, 1, 2, 3), (7, 6, 5, 4)] + [(i, i + 4, (i + 1) % 4 + 4, (i + 1) % 4) for i in range(4)], colour)


@model("mammoth")
def mammoth():
    fur, dark = "#8d5a44", "#6d4232"
    ball(1.0, (0, 0.2, 1.75), fur, scale=(0.95, 1.35, 1.0))
    ball(0.75, (0, -0.35, 2.15), fur, scale=(1, 1, 1))
    ball(0.65, (0, -1.15, 2.1), fur, scale=(0.95, 0.9, 1.1))
    ball(0.35, (0, -1.1, 2.75), dark)
    legs4(0.55, -0.55, 0.95, 1.5, 0.3, dark)
    limb(
        [(0, -1.6, 2.0), (0, -1.95, 1.45), (0, -1.98, 0.8), (0, -2.1, 0.45), (0, -2.38, 0.45)],
        [0.3, 0.22, 0.16, 0.12, 0.09],
        fur,
    )
    for s in (-1, 1):
        ball(0.34, (s * 0.64, -0.9, 2.2), dark, scale=(0.35, 0.8, 1.1), rot=(0, 0, s * 20))
        tube(
            [
                (s * 0.3, -1.55, 1.75),
                (s * 0.45, -1.9, 1.15),
                (s * 0.55, -2.35, 0.85),
                (s * 0.55, -2.75, 1.0),
                (s * 0.4, -2.9, 1.45),
            ],
            [0.13, 0.12, 0.1, 0.07, 0.025],
            "#f3e3bd",
        )
    eyes(0.36, -1.7, 2.25, 0.07)
    limb([(0, 1.5, 1.9), (0, 1.72, 1.3)], [0.1, 0.07], dark)


@model("microbe")
def microbe():
    green, light = "#21a84a", "#7ddc8a"
    spine = [(-0.3, 0, 0.62), (-0.1, 0, 0.5), (0.05, 0, 0.3), (0.28, 0, 0.18)]
    radii = [0.2, 0.16, 0.17, 0.2]
    limb(spine, radii, green, sides=16)
    for p, r in zip(spine, radii, strict=False):
        ball(r * 0.78, (p[0], -r * 0.42, p[2]), light)
    # spikes all round the outline
    ang = math.radians(-42)
    u = (math.cos(ang), math.sin(ang))
    n = (-u[1], u[0])
    for p, r in zip(spine, radii, strict=False):
        for s in (-1, 1):
            for k in (-0.05, 0.05):
                c = (p[0] + u[0] * k, p[2] + u[1] * k)
                rod(
                    (c[0] + s * n[0] * r * 0.8, 0, c[1] + s * n[1] * r * 0.8),
                    (c[0] + s * n[0] * (r + 0.11), 0, c[1] + s * n[1] * (r + 0.11)),
                    0.018,
                    light,
                    6,
                )
    for end, _r, sg in ((spine[0], 0.2, -1), (spine[-1], 0.2, 1)):
        for d in (-50, 0, 50):
            a = ang + math.radians(d) + (math.pi if sg < 0 else 0)
            rod((end[0], 0, end[2]), (end[0] + math.cos(a) * 0.31, 0, end[2] + math.sin(a) * 0.31), 0.018, light, 6)
    ball(0.085, (-0.27, -0.17, 0.6), "#fbc02d")
    for x, z, r in ((0.02, 0.36, 0.035), (0.18, 0.22, 0.05), (0.3, 0.14, 0.03), (-0.08, 0.47, 0.025)):
        ball(r, (x, -0.17, z), "#0d7a35", sides=10)


@model("monarch butterfly")
def butterfly():
    orange = "#f57c00"
    body = BLACK
    limb([(0, -0.012, 0.012), (0, 0.035, 0.012)], [0.006, 0.0035], body)
    ball(0.0075, (0, -0.02, 0.013), body)
    for s in (-1, 1):
        tube([(s * 0.003, -0.022, 0.017), (s * 0.014, -0.045, 0.028)], 0.0008, body, 5)
        ball(0.0022, (s * 0.014, -0.045, 0.028), body, sides=8)

        def wing(pts, z, s=s):
            extrude([(s * x, y) for x, y in pts], 0.002, BLACK, (0, 0, z), "xy")
            sum(p[0] for p in pts[1:]) / (len(pts) - 1)
            sum(p[1] for p in pts[1:]) / (len(pts) - 1)
            # orange cells radiating from the root
            rx, ry = pts[0]
            edge = pts[1:]
            for a, b in itertools.pairwise(edge):

                def q(p, f):
                    return (rx + (p[0] - rx) * f, ry + (p[1] - ry) * f)

                tri = [q(a, 0.2), q(b, 0.2), q(b, 0.8), q(a, 0.8)]
                mx = sum(p[0] for p in tri) / 4
                my = sum(p[1] for p in tri) / 4
                tri = [(mx + (x - mx) * 0.82, my + (y - my) * 0.95) for x, y in tri]
                extrude([(s * x, y) for x, y in tri], 0.003, orange, (0, 0, z), "xy")
                for f in (0.33, 0.67):
                    e = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
                    w = q(e, 0.9)
                    ball(0.0022, (s * w[0], w[1], z + 0.001), WHITE, scale=(1, 1, 0.6), sides=6)

        wing([(0.002, -0.008), (0.025, -0.05), (0.072, -0.058), (0.085, -0.04), (0.068, -0.008), (0.04, 0.006)], 0.014)
        wing([(0.002, 0.004), (0.045, 0.004), (0.062, 0.022), (0.055, 0.052), (0.03, 0.062), (0.01, 0.042)], 0.012)


@model("monkey")
def monkey():
    brown, tan = "#8d5b3a", "#f3cb91"
    ball(0.13, (0, 0.03, 0.2), brown, scale=(0.95, 0.85, 1.2))
    ball(0.085, (0, -0.06, 0.2), tan, scale=(0.95, 0.5, 1.25))
    ball(0.125, (0, -0.02, 0.43), brown)
    for s in (-1, 1):
        ball(0.055, (s * 0.135, -0.02, 0.44), brown, scale=(0.9, 0.45, 1))
        ball(0.037, (s * 0.14, -0.045, 0.44), tan, scale=(0.9, 0.4, 1))
        ball(0.05, (s * 0.038, -0.11, 0.455), tan, scale=(1, 0.55, 1.1))
        limb([(s * 0.09, -0.01, 0.3), (s * 0.16, -0.06, 0.18), (s * 0.08, -0.14, 0.08)], 0.032, brown)
        ball(0.034, (s * 0.08, -0.15, 0.075), tan)
        limb([(s * 0.08, 0.03, 0.12), (s * 0.17, -0.09, 0.09), (s * 0.13, -0.13, 0.03)], 0.04, brown)
        ball(0.04, (s * 0.13, -0.16, 0.03), tan, scale=(1, 1.4, 0.7))
    ball(0.068, (0, -0.11, 0.395), tan, scale=(1.25, 0.8, 0.85))
    eyes(0.038, -0.142, 0.46, 0.017)
    ball(0.012, (0, -0.167, 0.415), "#6d4232")
    tube(arc((0, -0.162, 0.4), 0.033, 215, 325), 0.005, "#6d4232", 6)
    limb(
        [(0, 0.11, 0.12), (0, 0.24, 0.07), (0, 0.33, 0.17), (0, 0.33, 0.33), (0, 0.27, 0.38), (0, 0.23, 0.32)],
        0.022,
        brown,
    )


@model("moose")
def moose():
    fur, dark, horn = "#6d432e", "#4a2c1e", "#e3a366"
    ball(0.5, (0, 0.2, 1.4), fur, scale=(0.85, 1.55, 0.95))
    ball(0.42, (0, -0.25, 1.6), fur)
    legs4(0.26, -0.35, 0.75, 1.3, 0.11, dark, foot=BLACK)
    limb([(0, -0.45, 1.6), (0, -0.85, 1.95)], [0.3, 0.2], fur)
    limb([(0, -0.9, 2.0), (0, -1.2, 1.85), (0, -1.42, 1.62)], [0.21, 0.15, 0.16], fur)
    ball(0.15, (0, -1.47, 1.58), "#a97a5c", scale=(1.05, 1, 0.85))
    for s in (-1, 1):
        ball(0.028, (s * 0.07, -1.61, 1.6), BLACK)
        limb([(s * 0.13, -0.82, 2.1), (s * 0.3, -0.75, 2.25)], [0.07, 0.02], fur)
        rod((s * 0.1, -0.9, 2.15), (s * 0.42, -0.85, 2.36), 0.055, horn)
        palm = [
            (0.35, 2.3),
            (0.72, 2.3),
            (1.05, 2.5),
            (1.12, 2.92),
            (0.94, 2.67),
            (0.89, 2.98),
            (0.75, 2.66),
            (0.64, 2.94),
            (0.56, 2.62),
            (0.38, 2.82),
            (0.38, 2.52),
        ]
        extrude([(s * x, z) for x, z in palm], 0.09, horn, (0, -0.84, 0), "xz", bevel=0.02)
    eyes(0.16, -1.08, 2.0, 0.035)
    ball(0.09, (0, -1.15, 1.6), dark, scale=(0.6, 0.7, 1.7))
    ball(0.09, (0, 0.95, 1.55), dark)


@model("mosquito")
def mosquito():
    grey, dark = "#616161", "#2f2f2f"
    before = set(bpy.context.scene.collection.objects)
    ball(0.0024, (0, -0.004, 0.012), grey)
    ball(0.0019, (0, -0.0078, 0.0118), dark)
    # the long needle nose, the thing that says mosquito
    tube([(0, -0.009, 0.0112), (0, -0.022, 0.0035)], [0.00065, 0.0003], dark, 6)
    for s in (-1, 1):
        ball(0.001, (s * 0.0014, -0.0088, 0.0125), BLACK, sides=8)
        tube([(s * 0.0006, -0.0085, 0.013), (s * 0.002, -0.012, 0.0165), (s * 0.003, -0.015, 0.016)], 0.00022, dark, 5)
    limb([(0, -0.002, 0.012), (0, 0.006, 0.0115), (0, 0.016, 0.0095)], [0.0021, 0.0019, 0.0007], "#a83232")
    for y in (0.005, 0.009):
        ball(0.00205, (0, y, 0.0112 - (y - 0.005) * 0.2), dark, scale=(1, 0.45, 1))
    for s in (-1, 1):
        leaf((s * 0.001, -0.002, 0.0138), (s * 0.007, 0.013, 0.023), 0.0058, "#b7d7e0", 0.00025)
        for y0, y1 in ((-0.004, -0.013), (-0.002, 0.002), (0.0, 0.017)):
            tube([(s * 0.001, y0, 0.011), (s * 0.006, (y0 + y1) / 2, 0.015), (s * 0.01, y1, 0.0)], 0.00038, dark, 5)
    # side on to the viewer
    bpy.context.view_layer.update()
    for o in set(bpy.context.scene.collection.objects) - before:
        o.data.transform(Matrix.Rotation(math.radians(-70), 4, "Z") @ o.matrix_world)
        o.matrix_world = Matrix()


@model("mouse")
def mouse():
    grey, pink = "#a9a9ad", "#f4a6a6"
    ball(0.028, (0, 0.015, 0.029), grey, scale=(0.95, 1.4, 0.95))
    ball(0.022, (0, -0.025, 0.04), grey, scale=(1, 1.1, 0.95))
    limb([(0, -0.03, 0.038), (0, -0.058, 0.033)], [0.018, 0.005], grey)
    ball(0.0048, (0, -0.063, 0.033), pink)
    for s in (-1, 1):
        ball(0.018, (s * 0.022, -0.016, 0.064), grey, scale=(1, 0.28, 1), rot=(0, 0, s * 15))
        ball(0.012, (s * 0.022, -0.021, 0.064), pink, scale=(1, 0.25, 1), rot=(0, 0, s * 15))
        for dz in (-0.004, 0.004):
            tube([(s * 0.005, -0.053, 0.033), (s * 0.033, -0.056, 0.033 + dz)], 0.00045, "#444444", 5)
        for y in (-0.018, 0.035):
            ball(0.008, (s * 0.018, y, 0.005), pink, scale=(1, 1.5, 0.7))
            limb([(s * 0.016, y, 0.02), (s * 0.018, y, 0.006)], 0.006, grey)
    eyes(0.012, -0.044, 0.045, 0.0038)
    for s in (-1, 1):
        box((0.0028, 0.002, 0.006), (s * 0.0016, -0.052, 0.025), WHITE)
    tube(
        [(0, 0.05, 0.022), (0, 0.075, 0.008), (0.012, 0.098, 0.004), (0.035, 0.1, 0.004), (0.048, 0.085, 0.004)],
        [0.004, 0.0032, 0.0028, 0.0022, 0.0014],
        pink,
    )
    # a bit of cheese in its paws
    extrude([(-0.012, 0.0), (0.012, 0.0), (0.012, 0.014)], 0.012, "#f9c440", (0, -0.06, 0.006), "xz")
    for s in (-1, 1):
        limb([(s * 0.013, -0.028, 0.025), (s * 0.008, -0.055, 0.016)], 0.0045, pink)


@model("nest with eggs")
def nest():
    cols = ["#a8713f", "#8a5a32", "#c08f55"]
    lathe([(0, 0), (0.06, 0), (0.092, 0.025), (0.1, 0.05), (0.075, 0.055), (0.055, 0.022), (0, 0.018)], "#8a5a32")
    for i in range(36):
        a = i * 2.4
        R = 0.066 + 0.031 * ((i * 7) % 5) / 4
        z = 0.012 + 0.047 * ((i * 11) % 9) / 8
        R = min(R, 0.07 + z * 0.55) if z < 0.03 else R
        pts = arc((0, 0, z), R, math.degrees(a), math.degrees(a) + 110, "xy", 8)
        pts = [(x, y, zz + 0.006 * math.sin(j / 8 * 3.14 + i)) for j, (x, y, zz) in enumerate(pts)]
        tube(pts, 0.0038, cols[i % 3], 5)
    for x, y, r in ((-0.026, -0.008, 35), (0.028, -0.012, -40), (0.003, 0.028, 80)):
        ball(0.026, (x, y, 0.039), "#4fc3f7", scale=(0.82, 1.15, 0.85), rot=(0, 0, r))
    rod((-0.035, -0.03, 0.03), (-0.088, -0.07, 0.015), 0.006, "#8a5a32", 6)
    rod((-0.088, -0.07, 0.015), (-0.07, -0.062, 0.018), 0.006, "#8a5a32", 6)
    leaf((-0.075, -0.06, 0.016), (-0.14, -0.08, 0.008), 0.04, "#558b2f")
    leaf((-0.073, -0.063, 0.017), (-0.105, -0.13, 0.012), 0.033, "#689f38")


@model("octopus")
def octopus():
    red, pale = "#f4605c", "#ffb3a7"
    ball(0.16, (0, 0.05, 0.34), red, scale=(1, 1, 1.2), sides=20)
    ball(0.13, (0, -0.02, 0.23), red, scale=(1.05, 1, 0.85))
    eyes(0.062, -0.142, 0.27, 0.022, white=WHITE)
    for i in range(8):
        a = math.radians(22.5 + i * 45)
        c, s = math.cos(a), math.sin(a)
        curl = 1 if i % 2 else -1

        def p(r, z, side=0.0, c=c, s=s):
            return (c * r - s * side, s * r + c * side, z)

        pts = [
            p(0.06, 0.2),
            p(0.16, 0.07),
            p(0.26, 0.032),
            p(0.36, 0.032, 0.02 * curl),
            p(0.42, 0.06, 0.06 * curl),
            p(0.4, 0.12, 0.09 * curl),
        ]
        limb(pts, [0.058, 0.047, 0.035, 0.027, 0.018, 0.011], red)
        for r in (0.22, 0.29, 0.36):
            ball(0.012, p(r, 0.066 - (r - 0.22) * 0.1), pale, scale=(1, 1, 0.5), sides=8)


@model("orangutan")
def orangutan():
    fur, face, skin = "#d9601f", "#7b5548", "#5d4037"
    ball(0.3, (0, 0.05, 0.52), fur, scale=(1, 0.85, 1.2))
    ball(0.17, (0, -0.13, 0.48), "#8d5540", scale=(1, 0.6, 1.2))
    ball(0.2, (0, -0.03, 0.99), fur)
    ball(0.15, (0, -0.15, 0.97), face, scale=(1.2, 0.55, 1.05))
    ball(0.085, (0, -0.21, 0.91), "#b08070", scale=(1.2, 0.8, 0.85))
    eyes(0.047, -0.232, 1.01, 0.022)
    for s in (-1, 1):
        ball(0.012, (s * 0.025, -0.28, 0.93), BLACK)
        ball(0.05, (s * 0.2, -0.04, 1.0), face, scale=(0.5, 0.6, 1))
        limb([(s * 0.22, 0.0, 0.72), (s * 0.44, -0.06, 0.5), (s * 0.4, -0.24, 0.09)], [0.11, 0.085, 0.065], fur)
        ball(0.08, (s * 0.39, -0.28, 0.05), skin, scale=(1, 1.3, 0.65))
        limb([(s * 0.14, 0.05, 0.25), (s * 0.3, -0.24, 0.24), (s * 0.15, -0.3, 0.07)], [0.11, 0.08, 0.06], fur)
        ball(0.075, (s * 0.15, -0.36, 0.05), skin, scale=(1, 1.4, 0.65))
    tube(arc((0, -0.272, 0.9), 0.045, 220, 320), 0.007, "#4a2c24", 6)


@model("orca")
def orca():
    black = "#37424a"
    limb(
        [(0, -2.6, 1.0), (0, -2.1, 1.1), (0, -0.9, 1.15), (0, 0.6, 1.05), (0, 1.8, 0.95), (0, 2.6, 1.15)],
        [0.22, 0.55, 0.8, 0.62, 0.3, 0.14],
        black,
        sides=16,
    )
    ball(0.6, (0, -1.05, 0.76), WHITE, scale=(1.3, 2.4, 0.9), sides=18)
    ball(0.3, (0, -2.05, 0.85), WHITE, scale=(1.55, 1.9, 0.75))
    for s in (-1, 1):
        ball(0.2, (s * 0.54, -1.75, 1.33), WHITE, scale=(0.35, 1.3, 0.7), rot=(-10, 0, -s * 14))
        ball(0.07, (s * 0.53, -2.02, 1.17), BLACK)
        leaf((s * 0.55, -0.9, 0.85), (s * 1.45, 0.0, 0.45), 0.62, black, 0.09)
        leaf((0, 2.5, 1.15), (s * 0.95, 3.15, 1.2), 0.55, black, 0.09)
    extrude(
        [(-0.55, 1.75), (0.1, 3.05), (0.35, 3.1), (0.3, 2.5), (0.5, 1.7)],
        0.12,
        black,
        (0, 0, 0),
        "xy" if False else "xz",
        bevel=0.03,
        rot=(0, 0, 90),
    )


@model("otter")
def otter():
    fur, pale = "#8d5b47", "#d9b89c"
    # floating on its back, head toward the front
    limb([(0, -0.22, 0.1), (0, -0.05, 0.11), (0, 0.2, 0.1), (0, 0.34, 0.08)], [0.09, 0.13, 0.12, 0.07], fur, sides=14)
    ball(0.1, (0, 0.04, 0.17), "#a87560", scale=(0.9, 2.2, 0.55))
    ball(0.1, (0, -0.34, 0.16), fur, scale=(1.05, 1, 1))
    ball(0.075, (0, -0.355, 0.205), pale, scale=(1.05, 1, 0.8))
    ball(0.035, (0, -0.375, 0.268), "#efe0cf", scale=(1.4, 1, 0.75))
    ball(0.016, (0, -0.362, 0.296), BLACK)
    for s in (-1, 1):
        ball(0.015, (s * 0.04, -0.325, 0.263), BLACK)
        ball(0.028, (s * 0.092, -0.31, 0.2), fur)
        for k in (-1, 0, 1):
            tube([(s * 0.025, -0.385, 0.268), (s * 0.1, -0.395 + k * 0.02, 0.268 + k * 0.006)], 0.0018, WHITE, 5)
        limb([(s * 0.09, -0.17, 0.15), (s * 0.075, -0.17, 0.24), (s * 0.028, -0.18, 0.262)], 0.032, fur)
        ball(0.033, (s * 0.025, -0.18, 0.268), "#5d3a2c")
        limb([(s * 0.07, 0.24, 0.11), (s * 0.11, 0.33, 0.2)], 0.035, fur)
        ball(0.045, (s * 0.115, 0.35, 0.225), "#5d3a2c", scale=(0.8, 0.5, 1.2))
    limb([(0, 0.34, 0.08), (0, 0.5, 0.055), (0.06, 0.64, 0.05), (0.14, 0.71, 0.08)], [0.075, 0.055, 0.04, 0.02], fur)


@model("owl")
def owl():
    brown, orange, cream = "#795548", "#e8913c", "#f6cfa0"
    ball(0.12, (0, 0.01, 0.17), brown, scale=(1, 0.9, 1.3), sides=16)
    ball(0.09, (0, -0.052, 0.155), cream, scale=(1, 0.7, 1.3))
    ball(0.115, (0, 0, 0.345), orange, scale=(1.1, 0.95, 0.95), sides=16)
    for s in (-1, 1):
        ball(0.057, (s * 0.05, -0.085, 0.355), cream, scale=(1, 0.5, 1))
        ball(0.033, (s * 0.048, -0.11, 0.357), WHITE, scale=(1, 0.5, 1))
        ball(0.019, (s * 0.046, -0.126, 0.357), BLACK)
        cyl(0.038, 0.09, (s * 0.085, -0.01, 0.45), brown, r2=0, sides=8, rot=(0, s * 30, 0))
        ball(0.09, (s * 0.11, 0.02, 0.18), "#5d4037", scale=(0.4, 0.8, 1.35), rot=(0, -s * 10, 0))
        for k in (-1, 0, 1):
            limb([(s * 0.05, -0.04, 0.035), (s * 0.05 + k * 0.022, -0.1, 0.018)], 0.009, "#f9a825")
        limb([(s * 0.05, -0.02, 0.06), (s * 0.05, -0.045, 0.025)], 0.016, "#f9a825")
    cyl(0.022, 0.055, (0, -0.118, 0.31), "#f9a825", r2=0, sides=8, rot=(180, 0, 0))
    for x, z in ((0, 0.19), (-0.035, 0.155), (0.035, 0.155), (0, 0.12)):
        ball(0.012, (x, -0.116, z), orange, scale=(1.2, 0.5, 0.8))
    rod((-0.19, -0.035, 0.005), (0.19, -0.035, 0.005), 0.018, "#6d4c41")


@model("ox")
def ox():
    fur, dark = "#8d6252", "#4e342e"
    ball(0.5, (0, 0.15, 0.98), fur, scale=(0.95, 1.5, 0.95), sides=16)
    ball(0.45, (0, -0.3, 1.18), fur)
    legs4(0.28, -0.4, 0.65, 0.9, 0.12, dark, foot=BLACK)
    limb([(0, -0.55, 1.2), (0, -0.95, 1.2)], [0.33, 0.24], fur)
    limb([(0, -1.0, 1.28), (0, -1.28, 0.98)], [0.25, 0.17], fur)
    ball(0.175, (0, -1.33, 0.91), "#d7b7a3", scale=(1.1, 0.95, 0.85))
    eyes(0.2, -1.17, 1.28, 0.04)
    for s in (-1, 1):
        ball(0.033, (s * 0.075, -1.49, 0.94), BLACK)
        tube(
            [(s * 0.14, -1.0, 1.45), (s * 0.42, -1.0, 1.52), (s * 0.55, -1.05, 1.74), (s * 0.48, -1.1, 1.94)],
            [0.085, 0.07, 0.05, 0.012],
            "#f2c94c",
        )
        ball(0.13, (s * 0.3, -0.93, 1.3), dark, scale=(1.3, 0.5, 0.6), rot=(0, s * 20, 0))
    tube([(0, 0.85, 1.15), (0, 1.02, 0.95), (0, 1.02, 0.55)], 0.04, fur)
    ball(0.09, (0, 1.02, 0.48), dark, scale=(1, 1, 1.5))


@model("oyster")
def oyster():
    def shell(at, rx, ry, h, colour, inner, rot=(0, 0, 0)):
        n = 28
        rows = [(0.45, 0.0), (0.82, 0.3), (1.0, 1.0), (0.86, 0.9), (0.55, 0.55)]
        verts, faces = [], []
        for f, z in rows:
            for k in range(n):
                t = 2 * math.pi * k / n
                w = 1 + (0.09 if k % 4 < 2 else -0.04) * f
                narrow = 1 - 0.3 * max(0, math.sin(t))
                verts.append((rx * f * w * math.cos(t) * narrow, ry * f * w * math.sin(t), h * z))
        for j in range(len(rows) - 1):
            for k in range(n):
                a, b = j * n + k, j * n + (k + 1) % n
                faces.append((a, b, b + n, a + n))
        faces.append(tuple(reversed(range(n))))
        faces.append(tuple(range((len(rows) - 1) * n, len(rows) * n)))
        o = mesh(verts, faces, colour)
        from kit import mat

        o.data.materials.append(mat(inner))
        for i, p in enumerate(o.data.polygons):
            if i >= 2 * n and i != (len(rows) - 1) * n:
                p.material_index = 1
        o.location = at
        o.rotation_euler = [math.radians(a) for a in rot]

    shell((0, 0, 0), 0.06, 0.075, 0.024, "#8d7b74", "#e8e0dc")
    shell((0, 0.092, 0.05), 0.058, 0.07, 0.02, "#7b6a63", "#d9ccc8", rot=(68, 0, 0))
    ball(0.035, (0, -0.005, 0.015), "#f0ad72", scale=(1, 1.3, 0.35))
    ball(0.017, (0, 0.005, 0.038), "#fbfbff", sides=16)


@model("panda")
def panda():
    black, white = "#333333", "#f4f4f4"
    ball(0.33, (0, 0.05, 0.4), white, scale=(1, 0.9, 1.1), sides=18)
    torus(0.25, 0.11, (0, 0.04, 0.55), black)
    ball(0.27, (0, -0.04, 0.94), white, scale=(1.12, 0.95, 0.95), sides=18)
    for s in (-1, 1):
        ball(0.11, (s * 0.24, -0.02, 1.16), black, scale=(1, 0.6, 1))
        ball(0.085, (s * 0.11, -0.262, 0.96), black, scale=(0.95, 0.5, 1.25), rot=(0, s * 35, 0))
        ball(0.028, (s * 0.1, -0.308, 0.975), WHITE)
        ball(0.016, (s * 0.097, -0.333, 0.975), BLACK)
        limb([(s * 0.27, 0.0, 0.6), (s * 0.3, -0.24, 0.45), (s * 0.11, -0.36, 0.44)], 0.1, black)
        limb([(s * 0.2, -0.05, 0.17), (s * 0.32, -0.38, 0.12)], 0.13, black)
        ball(0.07, (s * 0.33, -0.49, 0.13), "#8a8a8a", scale=(1, 0.4, 1.1))
    ball(0.09, (0, -0.27, 0.855), white, scale=(1.25, 0.9, 0.85))
    ball(0.035, (0, -0.355, 0.88), BLACK, scale=(1.3, 0.8, 0.9))
    rod((0.12, -0.42, 0.18), (-0.14, -0.43, 0.88), 0.028, "#7cb342")
    for t in (0.33, 0.66):
        ball(0.038, (0.12 - 0.26 * t, -0.42 - 0.01 * t, 0.18 + 0.7 * t), "#558b2f", scale=(1, 1, 0.35))
    for tip in ((-0.34, -0.45, 0.93), (-0.06, -0.47, 1.0)):
        leaf((-0.135, -0.43, 0.86), tip, 0.085, "#689f38", 0.012)


@model("parrot")
def parrot():
    green, lime = "#14a44d", "#b5cc18"
    limb([(0, 0.0, 0.3), (0, 0.02, 0.2), (0, 0.07, 0.11)], [0.075, 0.085, 0.045], green, sides=14)
    ball(0.07, (0, -0.03, 0.17), "#7ed07e", scale=(0.9, 0.8, 1.35))
    ball(0.073, (0, -0.02, 0.33), green, sides=14)
    ball(0.058, (0, -0.033, 0.366), "#e53935", scale=(1, 1, 0.75))
    for s in (-1, 1):
        ball(0.026, (s * 0.058, -0.052, 0.335), WHITE, scale=(0.55, 1, 1))
        ball(0.012, (s * 0.071, -0.058, 0.336), BLACK)
        ball(0.07, (s * 0.076, 0.035, 0.19), lime, scale=(0.3, 0.8, 1.45), rot=(28, 0, 0))
        limb([(s * 0.035, -0.01, 0.12), (s * 0.035, -0.015, 0.062)], 0.012, "#fbc02d")
        for dy in (-0.035, 0.028):
            limb([(s * 0.035, -0.015, 0.062), (s * 0.035, -0.015 + dy, 0.048)], 0.009, "#fbc02d")
    limb(
        [(0, -0.075, 0.34), (0, -0.112, 0.33), (0, -0.122, 0.3), (0, -0.108, 0.277)],
        [0.034, 0.028, 0.017, 0.005],
        "#fbc02d",
    )
    limb([(0, -0.072, 0.305), (0, -0.092, 0.29)], [0.02, 0.008], "#444444")
    tube([(0, 0.06, 0.13), (0, 0.13, 0.0), (0, 0.18, -0.09)], [0.035, 0.028, 0.008], green)
    tube([(0, 0.075, 0.12), (0, 0.14, 0.01), (0, 0.17, -0.04)], [0.022, 0.02, 0.008], "#fbc02d")
    rod((-0.14, -0.015, 0.038), (0.14, -0.015, 0.038), 0.015, "#8d6e63")


@model("paw print")
def paw():
    blue = "#1769c2"

    def oval(cx, cy, rx, ry, ang=0.0, n=20):
        c, s = math.cos(ang), math.sin(ang)
        pts = []
        for k in range(n):
            t = 2 * math.pi * k / n
            x, y = rx * math.cos(t), ry * math.sin(t)
            pts.append((cx + x * c - y * s, cy + x * s + y * c))
        extrude(pts, 0.012, blue, (0, 0, 0), "xy", bevel=0.003)

    # mud slab joins the toes into one mark
    extrude(
        [(0.1 * math.cos(k / 32 * 6.2832), 0.105 * math.sin(k / 32 * 6.2832)) for k in range(32)],
        0.014,
        "#b08968",
        (0, 0, -0.01),
        "xy",
        bevel=0.004,
    )
    pad = [
        (-0.052, -0.055),
        (-0.035, -0.066),
        (0, -0.055),
        (0.035, -0.066),
        (0.052, -0.055),
        (0.048, -0.025),
        (0.025, 0.002),
        (0, 0.01),
        (-0.025, 0.002),
        (-0.048, -0.025),
    ]
    extrude(pad, 0.012, blue, (0, 0, 0), "xy", bevel=0.003)
    for x, y, a in ((-0.062, 0.018, 0.45), (-0.024, 0.053, 0.12), (0.024, 0.053, -0.12), (0.062, 0.018, -0.45)):
        oval(x, y, 0.017, 0.025, a)


@model("peacock")
def peacock():
    blue, green, teal = "#1565c0", "#43a047", "#00897b"

    def disc(x, z, r, colour, y):
        cyl(r, 0.008, (x, y, z), colour, axis="y", sides=12)

    cz = 0.52
    fan = [(0.66 * math.cos(math.radians(a)), cz + 0.66 * math.sin(math.radians(a))) for a in range(-18, 199, 8)]
    extrude([*fan, (0, 0.34)], 0.025, green, (0, 0.1, 0), "xz")
    for a in range(-10, 195, 20):
        t = math.radians(a)
        rod((0, 0.085, cz), (0.57 * math.cos(t), 0.085, cz + 0.57 * math.sin(t)), 0.007, "#2e7d32", 6)
    for R, angles in ((0.57, range(-10, 195, 20)), (0.39, range(0, 185, 26))):
        for a in angles:
            t = math.radians(a)
            x, z = R * math.cos(t), cz + R * math.sin(t)
            for y in (0.083, 0.117):
                s = 1 if y < 0.1 else -1
                disc(x, z, 0.055, "#cddc39", y)
                disc(x, z, 0.036, teal, y - s * 0.005)
                disc(x, z - 0.006, 0.019, "#1a237e", y - s * 0.01)
    limb([(0, 0.07, 0.34), (0, -0.04, 0.36)], [0.11, 0.135], blue, sides=14)
    limb([(0, -0.08, 0.4), (0, -0.11, 0.55), (0, -0.11, 0.7)], [0.085, 0.045, 0.042], blue)
    ball(0.063, (0, -0.125, 0.735), blue)
    for s in (-1, 1):
        ball(0.022, (s * 0.048, -0.155, 0.745), WHITE)
        ball(0.012, (s * 0.058, -0.17, 0.745), BLACK)
        ball(0.09, (s * 0.12, -0.02, 0.36), "#c0ca33", scale=(0.3, 1.1, 0.75))
        limb([(s * 0.05, -0.02, 0.28), (s * 0.055, -0.03, 0.02)], 0.015, "#bcaaa4")
        for dx in (-0.035, 0, 0.035):
            limb([(s * 0.055, -0.03, 0.015), (s * 0.055 + dx, -0.1, 0.012)], 0.01, "#bcaaa4")
    cyl(0.022, 0.07, (0, -0.205, 0.72), "#d7ccc8", axis="y", r2=0.022, sides=8)
    for x in (-0.05, 0, 0.05):
        rod((0, -0.12, 0.78), (x, -0.12, 0.87), 0.005, blue, 6)
        ball(0.018, (x, -0.12, 0.875), teal)


@model("penguin")
def penguin():
    black = "#2b2f33"
    limb([(0, 0.02, 0.2), (0, 0.02, 0.45), (0, 0, 0.72)], [0.2, 0.22, 0.14], black, sides=18)
    ball(0.16, (0, -0.07, 0.38), WHITE, scale=(1, 0.95, 1.8), sides=16)
    ball(0.1, (0, -0.075, 0.63), "#ffd54f", scale=(1.05, 0.95, 0.9))
    ball(0.14, (0, -0.01, 0.82), black, sides=16)
    for s in (-1, 1):
        ball(0.055, (s * 0.11, -0.05, 0.78), "#ffa726", scale=(0.55, 0.9, 1.3), rot=(0, -s * 20, 0))
        ball(0.022, (s * 0.07, -0.128, 0.85), WHITE)
        ball(0.012, (s * 0.074, -0.146, 0.85), BLACK)
        ball(0.19, (s * 0.23, 0.02, 0.42), black, scale=(0.18, 0.5, 1.4), rot=(0, -s * 17, 0))
        ball(0.075, (s * 0.09, -0.11, 0.03), "#9e9eae", scale=(0.95, 1.6, 0.4))
        limb([(s * 0.09, -0.02, 0.15), (s * 0.09, -0.08, 0.04)], 0.035, "#9e9eae")
    cyl(0.038, 0.16, (0, -0.2, 0.812), "#424242", axis="y", r2=0.004, sides=8, rot=(0, 0, 180))
    cyl(0.025, 0.13, (0, -0.185, 0.792), "#ff8a65", axis="y", r2=0.004, sides=8, rot=(0, 0, 180))


@model("phoenix")
def phoenix():
    red, orange, yellow = "#e53935", "#fb8c00", "#fdd835"

    def flame(x, y, z, r, h, colour, lean=0.0):
        tube(
            [(x, y, z), (x, y, z + h * 0.25), (x + lean * 0.4, y, z + h * 0.6), (x + lean, y, z + h)],
            [r * 0.6, r, r * 0.6, 0.004],
            colour,
            8,
        )

    cyl(0.2, 0.03, (0, 0, 0.015), orange, sides=16)
    for i in range(9):
        a = i * 0.698
        x, y = 0.15 * math.cos(a), 0.12 * math.sin(a)
        flame(x, y, 0.0, 0.055, 0.17 + 0.05 * (i % 3), orange if i % 2 else red, 0.3 * x)
        flame(x * 0.55, y * 0.55, 0.0, 0.04, 0.13 + 0.03 * (i % 2), yellow, 0.2 * x)
    for k, x in enumerate((-0.05, 0.0, 0.05)):
        tube(
            [(0, 0.02, 0.36), (x, 0.03, 0.22), (x * 2.2, 0.02, 0.1)], [0.035, 0.03, 0.006], yellow if k == 1 else orange
        )
    limb([(0, 0.01, 0.35), (0, -0.01, 0.48)], [0.055, 0.075], red)
    limb([(0, -0.03, 0.5), (0, -0.07, 0.59), (0, -0.04, 0.66)], [0.04, 0.025, 0.028], orange)
    ball(0.043, (0, -0.05, 0.69), red)
    cyl(0.018, 0.065, (0, -0.11, 0.678), yellow, axis="y", r2=0.018, sides=8).scale = (0.6, 1, 0.6)
    for x, h in ((-0.03, 0.09), (0, 0.13), (0.03, 0.09)):
        flame(x * 0.4, -0.035, 0.71, 0.014, h, yellow, x * 2)
    for s in (-1, 1):
        ball(0.011, (s * 0.034, -0.078, 0.7), BLACK)
        wing = [
            (0.03, 0.43),
            (0.18, 0.43),
            (0.32, 0.5),
            (0.4, 0.66),
            (0.4, 0.83),
            (0.34, 0.74),
            (0.31, 0.82),
            (0.27, 0.69),
            (0.22, 0.75),
            (0.2, 0.62),
            (0.13, 0.62),
            (0.04, 0.52),
        ]
        extrude([(s * x, z) for x, z in wing], 0.03, red, (0, 0.01, 0), "xz", bevel=0.005)
        inner = [(0.05, 0.45), (0.18, 0.46), (0.3, 0.53), (0.36, 0.67), (0.25, 0.58), (0.13, 0.55), (0.06, 0.5)]
        extrude([(s * x, z) for x, z in inner], 0.042, orange, (0, 0.01, 0), "xz")


@model("pig nose")
def pig_nose():
    pink, deep = "#ffa4ad", "#e8508c"

    def outline(k, n=36):
        pts = []
        for i in range(n):
            t = 2 * math.pi * i / n
            x = 0.09 * math.copysign(abs(math.cos(t)) ** 0.8, math.cos(t))
            z = 0.064 * math.sin(t)
            if math.sin(t) < 0:
                z += 0.01 * max(0, 1 - abs(math.cos(t)) * 3)
            pts.append((x * k, z * k))
        return pts

    extrude(outline(0.94), 0.07, "#f48fa0", (0, 0.015, 0), "xz", bevel=0.012)
    extrude(outline(1.0), 0.03, pink, (0, -0.025, 0), "xz", bevel=0.01)
    for s in (-1, 1):
        ball(0.02, (s * 0.033, -0.04, -0.002), deep, scale=(0.9, 0.3, 1.4), sides=16)


@model("poodle")
def poodle():
    coat, skin = "#e4e4e4", "#b9b9bd"

    def puff(at, r, colour="#e9e9e9"):
        ball(r, at, colour)
        x, y, z = at
        for i in range(11):
            h = 1 - 2 * (i + 0.5) / 11
            a = i * 2.39996
            q = math.sqrt(1 - h * h) * r * 0.78
            ball(r * 0.42, (x + q * math.cos(a), y + q * math.sin(a), z + h * r * 0.78), colour, sides=6)

    puff((0, -0.11, 0.37), 0.13)
    limb([(0, -0.05, 0.36), (0, 0.17, 0.35)], 0.075, coat)
    for s in (-1, 1):
        for y in (-0.13, 0.18):
            limb([(s * 0.075, y, 0.34), (s * 0.08, y, 0.04)], 0.025, skin)
            puff((s * 0.08, y, 0.085), 0.045)
            ball(0.033, (s * 0.08, y - 0.02, 0.022), coat, scale=(1, 1.35, 0.7))
        puff((s * 0.075, 0.16, 0.34), 0.06)
    limb([(0, -0.15, 0.43), (0, -0.19, 0.57)], 0.045, skin)
    ball(0.078, (0, -0.21, 0.6), skin)
    limb([(0, -0.24, 0.59), (0, -0.37, 0.565)], [0.045, 0.026], skin)
    ball(0.022, (0, -0.392, 0.57), BLACK)
    eyes(0.042, -0.274, 0.62, 0.013)
    puff((0, -0.19, 0.69), 0.065)
    for s in (-1, 1):
        puff((s * 0.09, -0.18, 0.565), 0.05, "#d4d4d6")
    limb([(0, 0.2, 0.38), (0, 0.27, 0.52)], 0.018, skin)
    puff((0, 0.28, 0.55), 0.055)


@model("rabbit")
def rabbit():
    grey, pink = "#b4c2c8", "#f4a6b0"
    ball(0.11, (0, 0.05, 0.13), grey, scale=(1, 1.25, 1), sides=16)
    ball(0.075, (0, -0.04, 0.125), WHITE, scale=(0.95, 0.9, 1.15))
    ball(0.085, (0, -0.09, 0.26), grey, sides=16)
    ball(0.055, (0, -0.135, 0.245), WHITE, scale=(1.2, 0.85, 0.9))
    ball(0.02, (0, -0.172, 0.282), WHITE, scale=(0.8, 0.6, 2))
    ball(0.012, (0, -0.184, 0.26), pink, scale=(1.3, 0.8, 0.8))
    eyes(0.045, -0.165, 0.287, 0.014)
    box((0.022, 0.008, 0.02), (0, -0.175, 0.212), "#fff3d0", bevel=0.003)
    for s in (-1, 1):
        ball(0.032, (s * 0.042, -0.07, 0.43), grey, scale=(0.95, 0.55, 3.4), rot=(0, s * 13, 0))
        ball(0.022, (s * 0.043, -0.085, 0.435), pink, scale=(0.8, 0.4, 3.8), rot=(0, s * 13, 0))
        for dz in (-0.008, 0.012):
            tube([(s * 0.03, -0.178, 0.245), (s * 0.12, -0.175, 0.245 + dz)], 0.0016, "#666666", 5)
        ball(0.06, (s * 0.085, 0.08, 0.085), grey, scale=(0.7, 1.2, 1.1))
        ball(0.035, (s * 0.085, 0.0, 0.025), WHITE, scale=(0.9, 2, 0.7))
        limb([(s * 0.04, -0.08, 0.14), (s * 0.045, -0.11, 0.025)], 0.024, grey)
        ball(0.028, (s * 0.045, -0.125, 0.02), WHITE, scale=(1, 1.3, 0.75))
    ball(0.045, (0, 0.19, 0.15), WHITE)


@model("raccoon")
def raccoon():
    grey, dark, pale = "#9a9a9e", "#3d3d42", "#e6e6e6"
    ball(0.15, (0, 0.06, 0.24), grey, scale=(0.95, 1.55, 0.95), sides=16)
    ball(0.12, (0, 0.14, 0.27), grey)
    for s in (-1, 1):
        for y in (-0.08, 0.2):
            limb([(s * 0.085, y, 0.21), (s * 0.09, y - 0.01, 0.04)], [0.048, 0.03], dark)
            ball(0.036, (s * 0.09, y - 0.035, 0.025), dark, scale=(1, 1.4, 0.65))
    ball(0.11, (0, -0.2, 0.27), pale, scale=(1.15, 0.9, 0.95), sides=16)
    ball(0.095, (0, -0.18, 0.31), grey, scale=(1.05, 0.95, 0.8))
    for s in (-1, 1):
        ball(0.05, (s * 0.062, -0.28, 0.278), dark, scale=(1.3, 0.55, 0.8), rot=(0, s * 25, 0))
        ball(0.017, (s * 0.052, -0.31, 0.283), WHITE)
        ball(0.011, (s * 0.052, -0.325, 0.283), BLACK)
        cyl(0.048, 0.095, (s * 0.09, -0.18, 0.39), dark, r2=0, sides=8, rot=(0, s * 25, 0))
    limb([(0, -0.27, 0.245), (0, -0.355, 0.225)], [0.052, 0.022], pale)
    ball(0.022, (0, -0.378, 0.23), BLACK)
    pts = [
        (0, 0.26, 0.27),
        (0, 0.33, 0.28),
        (0, 0.39, 0.29),
        (0, 0.45, 0.29),
        (0, 0.51, 0.27),
        (0, 0.56, 0.24),
        (0, 0.61, 0.2),
        (0, 0.65, 0.16),
    ]
    r = [0.055, 0.067, 0.07, 0.07, 0.065, 0.056, 0.044, 0.018]
    for i in range(7):
        tube(pts[i : i + 2], r[i : i + 2], dark if i % 2 else grey, 12)


@model("ram")
def ram():
    wool, face, horn = "#e2e2e2", "#8a8a90", "#b98452"
    ball(0.28, (0, 0.1, 0.57), wool, scale=(1, 1.35, 0.95), sides=16)
    for i in range(46):
        h = 1 - 2 * (i + 0.5) / 46
        a = i * 2.39996
        q = math.sqrt(1 - h * h)
        ball(0.095, (0.23 * q * math.cos(a), 0.1 + 0.31 * q * math.sin(a), 0.57 + 0.22 * h), wool, sides=6)
    legs4(0.15, -0.12, 0.33, 0.45, 0.05, face, foot=BLACK)
    ball(0.17, (0, -0.24, 0.77), wool)
    limb([(0, -0.3, 0.84), (0, -0.47, 0.69)], [0.125, 0.085], face)
    ball(0.075, (0, -0.51, 0.66), "#a5a5aa")
    ball(0.1, (0, -0.27, 0.95), wool, scale=(1.2, 1, 0.8))
    for s in (-1, 1):
        ball(0.022, (s * 0.095, -0.43, 0.81), BLACK)
        ball(0.014, (s * 0.032, -0.578, 0.675), BLACK)
        pts, radii = [], []
        for i in range(17):
            t = math.radians(110 - i * 23)
            R = 0.155 * (1 - i / 24)
            pts.append((s * (0.14 + i * 0.008), -0.27 + R * math.cos(t), 0.79 + R * math.sin(t)))
            radii.append(0.062 * (1 - i / 21))
        limb(pts, radii, horn)
    ball(0.075, (0, 0.47, 0.6), wool)


@model("rat")
def rat():
    grey, pink = "#aebfc6", "#f6c3b0"
    ball(0.055, (0, 0.04, 0.066), grey, scale=(0.95, 1.4, 1.05), sides=16)
    limb([(0, 0.0, 0.07), (0, -0.07, 0.08), (0, -0.145, 0.062)], [0.047, 0.031, 0.007], grey)
    ball(0.008, (0, -0.152, 0.062), pink)
    eyes(0.022, -0.096, 0.094, 0.007)
    for s in (-1, 1):
        ball(0.024, (s * 0.032, -0.052, 0.116), grey, scale=(1, 0.3, 1), rot=(0, 0, s * 20))
        ball(0.016, (s * 0.032, -0.059, 0.116), pink, scale=(1, 0.3, 1), rot=(0, 0, s * 20))
        for dz in (-0.008, 0.008):
            tube([(s * 0.008, -0.135, 0.063), (s * 0.055, -0.137, 0.063 + dz)], 0.0008, "#555555", 5)
        limb([(s * 0.028, -0.025, 0.05), (s * 0.03, -0.055, 0.008)], 0.009, grey)
        ball(0.011, (s * 0.03, -0.067, 0.007), pink, scale=(1, 1.7, 0.6))
        ball(0.033, (s * 0.038, 0.07, 0.046), grey, scale=(0.75, 1.2, 1.15))
        ball(0.012, (s * 0.043, 0.047, 0.008), pink, scale=(1, 2.6, 0.65))
    tube(
        [
            (0, 0.11, 0.04),
            (0, 0.16, 0.012),
            (0.04, 0.21, 0.007),
            (0.1, 0.2, 0.007),
            (0.13, 0.14, 0.007),
            (0.14, 0.07, 0.007),
            (0.16, 0.02, 0.012),
        ],
        [0.01, 0.0085, 0.0075, 0.0065, 0.0055, 0.004, 0.0015],
        pink,
    )


@model("rhinoceros")
def rhino():
    skin, dark, horn = "#69a0ad", "#42727e", "#e4e0d0"
    ball(0.75, (0, 0.35, 1.15), skin, scale=(0.95, 1.5, 0.95), sides=18)
    ball(0.6, (0, -0.35, 1.25), skin, sides=16)
    legs4(0.45, -0.4, 1.0, 0.95, 0.22, skin, foot=dark)
    limb([(0, -0.7, 1.3), (0, -1.15, 1.1), (0, -1.55, 0.82), (0, -1.8, 0.74)], [0.46, 0.37, 0.27, 0.23], skin, sides=14)
    tube([(0, -1.82, 0.9), (0, -1.98, 1.15), (0, -1.98, 1.5)], [0.14, 0.085, 0.01], horn)
    tube([(0, -1.48, 1.02), (0, -1.55, 1.19), (0, -1.54, 1.32)], [0.09, 0.05, 0.01], horn)
    eyes(0.31, -1.34, 1.14, 0.055)
    for s in (-1, 1):
        cyl(0.13, 0.42, (s * 0.27, -0.95, 1.63), skin, r2=0.01, sides=10, rot=(0, s * 22, 0))
        ball(0.04, (s * 0.1, -2.01, 0.76), BLACK)
    tube([(0, 1.4, 1.3), (0, 1.57, 1.05), (0, 1.55, 0.7)], 0.05, skin)
    ball(0.09, (0, 1.55, 0.65), dark, scale=(1, 1, 1.5))


@model("rooster")
def rooster():
    body, gold, red, tail, yellow = "#cf7552", "#ffb300", "#d32f2f", "#2e5d34", "#f9c01a"
    ball(0.12, (0, 0.03, 0.27), body, scale=(0.85, 1.25, 0.95), sides=16)
    limb([(0, -0.05, 0.29), (0, -0.11, 0.4), (0, -0.115, 0.47)], [0.085, 0.056, 0.045], gold)
    ball(0.055, (0, -0.125, 0.49), gold)
    for y, z, r in ((-0.15, 0.547, 0.024), (-0.12, 0.557, 0.03), (-0.088, 0.545, 0.024)):
        ball(r, (0, y, z), red, scale=(0.45, 1, 1.1))
    cyl(0.022, 0.065, (0, -0.197, 0.49), yellow, axis="y", r2=0.002, sides=8, rot=(0, 0, 180))
    ball(0.022, (0, -0.165, 0.445), red, scale=(0.7, 0.7, 1.6))
    eyes(0.043, -0.155, 0.505, 0.01)
    for s in (-1, 1):
        ball(0.085, (s * 0.085, 0.045, 0.28), "#8d4a32", scale=(0.4, 1.15, 0.75))
        limb([(s * 0.05, 0.02, 0.19), (s * 0.055, 0.01, 0.02)], 0.014, yellow)
        for dx, dy in ((-0.035, -0.065), (0, -0.08), (0.035, -0.065), (0, 0.04)):
            limb([(s * 0.055, 0.01, 0.014), (s * 0.055 + dx, 0.01 + dy, 0.01)], 0.009, yellow)
    for i, (h, length) in enumerate(((0.62, 0.3), (0.56, 0.35), (0.48, 0.38), (0.38, 0.37), (0.29, 0.34))):
        x = (0, -0.025, 0.025, -0.012, 0.012)[i]
        limb(
            [
                (x, 0.14, 0.3),
                (x, 0.14 + length * 0.4, 0.3 + (h - 0.3) * 0.95 + 0.04),
                (x, 0.1 + length * 0.8, h),
                (x, 0.14 + length, h - 0.11),
            ],
            [0.045, 0.045, 0.035, 0.008],
            tail if i % 2 == 0 else "#3f7a45",
        )


@model("scorpion")
def scorpion():
    tan, dark = "#f2a355", "#c9772f"
    for y, r in ((-0.03, 0.021), (-0.008, 0.023), (0.014, 0.02), (0.032, 0.016)):
        ball(r, (0, y, 0.022), tan if y != 0.014 else dark, scale=(1.15, 0.9, 0.55))
    limb(
        [
            (0, 0.038, 0.022),
            (0, 0.065, 0.028),
            (0, 0.082, 0.052),
            (0, 0.078, 0.082),
            (0, 0.055, 0.098),
            (0, 0.03, 0.096),
        ],
        [0.012, 0.0115, 0.011, 0.0105, 0.01, 0.009],
        tan,
    )
    ball(0.012, (0, 0.023, 0.094), dark)
    tube([(0, 0.02, 0.092), (0, 0.006, 0.082), (0, 0.004, 0.066)], [0.0065, 0.004, 0.0005], "#8d4a1c")
    eyes(0.009, -0.049, 0.029, 0.0036)
    for s in (-1, 1):
        limb([(s * 0.015, -0.035, 0.022), (s * 0.048, -0.05, 0.028), (s * 0.052, -0.082, 0.024)], 0.0065, tan)
        ball(0.016, (s * 0.052, -0.092, 0.024), tan, scale=(1, 1.15, 0.65))
        tube(
            [(s * 0.062, -0.098, 0.024), (s * 0.065, -0.118, 0.024), (s * 0.052, -0.134, 0.024)],
            [0.0075, 0.005, 0.001],
            dark,
        )
        tube(
            [(s * 0.045, -0.1, 0.024), (s * 0.04, -0.115, 0.024), (s * 0.047, -0.13, 0.024)],
            [0.0055, 0.0038, 0.001],
            dark,
        )
        for i, y in enumerate((-0.022, -0.004, 0.014, 0.03)):
            limb(
                [
                    (s * 0.015, y, 0.022),
                    (s * 0.044, y + (i - 1.2) * 0.011, 0.036),
                    (s * 0.06, y + (i - 1.2) * 0.02, 0.003),
                ],
                [0.0045, 0.0038, 0.0025],
                dark,
            )


@model("seal")
def seal():
    skin, pale = "#c3d0d6", "#e3eaed"
    ball(0.42, (0, 0.1, 0.08), "#77797d", scale=(1.15, 1.8, 0.45), sides=14)
    limb(
        [(0, -0.42, 0.74), (0, -0.35, 0.52), (0, -0.12, 0.38), (0, 0.25, 0.34), (0, 0.55, 0.32), (0, 0.75, 0.3)],
        [0.17, 0.22, 0.25, 0.19, 0.1, 0.055],
        skin,
        sides=16,
    )
    ball(0.2, (0, -0.45, 0.8), skin, sides=16)
    ball(0.075, (-0.05, -0.615, 0.745), pale)
    ball(0.075, (0.05, -0.615, 0.745), pale)
    ball(0.033, (0, -0.69, 0.775), BLACK, scale=(1.3, 0.8, 0.8))
    eyes(0.085, -0.622, 0.855, 0.033)
    for s in (-1, 1):
        for dz in (-0.02, 0.025):
            tube([(s * 0.07, -0.68, 0.745), (s * 0.23, -0.66, 0.745 + dz)], 0.004, "#55585c", 5)
        leaf((s * 0.16, -0.22, 0.36), (s * 0.55, -0.4, 0.22), 0.22, "#9fb1ba", 0.04)
        leaf((0, 0.73, 0.3), (s * 0.28, 1.05, 0.37), 0.2, "#9fb1ba", 0.04)


@model("service dog")
def service_dog():
    tan, black, red = "#d99147", "#4a352a", "#e53935"
    limb([(0, -0.17, 0.46), (0, 0.24, 0.45)], [0.14, 0.12], tan, sides=14)
    ball(0.125, (0, 0.1, 0.5), black, scale=(1.05, 1.5, 0.75))
    for s in (-1, 1):
        limb([(s * 0.085, -0.19, 0.44), (s * 0.09, -0.2, 0.03)], [0.048, 0.031], tan)
        limb([(s * 0.085, 0.23, 0.45), (s * 0.095, 0.3, 0.23), (s * 0.095, 0.26, 0.03)], [0.065, 0.032, 0.028], tan)
        for y in (-0.22, 0.24):
            ball(0.042, (s * 0.092, y, 0.025), tan, scale=(1, 1.35, 0.65))
    limb([(0, -0.23, 0.5), (0, -0.33, 0.68)], [0.095, 0.07], tan)
    ball(0.095, (0, -0.36, 0.73), tan)
    limb([(0, -0.4, 0.715), (0, -0.53, 0.69)], [0.058, 0.035], black)
    ball(0.025, (0, -0.565, 0.7), BLACK)
    eyes(0.043, -0.447, 0.755, 0.015)
    for s in (-1, 1):
        cyl(0.045, 0.13, (s * 0.062, -0.34, 0.85), black, r2=0.002, sides=8, rot=(0, s * 14, 0))
    limb([(0, 0.32, 0.48), (0, 0.45, 0.37), (0, 0.54, 0.22)], [0.045, 0.045, 0.015], black)
    # harness: two straps, a saddle and the stiff handle
    for y, R in ((-0.14, 0.14), (0.04, 0.133)):
        torus(R, 0.017, (0, y, 0.462), red, axis="y")
    box((0.2, 0.22, 0.045), (0, -0.05, 0.6), red, bevel=0.015)
    for s in (-1, 1):
        tube([(s * 0.08, -0.12, 0.61), (s * 0.075, 0.12, 0.82), (s * 0.06, 0.3, 0.92)], 0.012, "#333333")
    rod((-0.072, 0.3, 0.92), (0.072, 0.3, 0.92), 0.022, "#00b8e6")


@model("shark")
def shark():
    grey = "#8e979c"
    pts = [(0, -1.5, 0.82), (0, -1.15, 0.85), (0, -0.4, 0.88), (0, 0.4, 0.85), (0, 1.1, 0.82), (0, 1.55, 0.85)]
    limb(pts, [0.06, 0.3, 0.45, 0.33, 0.14, 0.09], grey, sides=16)
    ball(0.36, (0, -0.45, 0.7), WHITE, scale=(1.05, 2.5, 0.74), sides=18)
    extrude(
        [(-0.35, 1.2), (0.3, 1.95), (0.46, 1.98), (0.35, 1.6), (0.4, 1.15)],
        0.07,
        grey,
        (0, 0, 0),
        "xz",
        rot=(0, 0, 90),
        bevel=0.015,
    )
    extrude(
        [(1.45, 0.82), (2.05, 1.65), (2.15, 1.65), (1.82, 0.85), (2.0, 0.3), (1.88, 0.3)],
        0.06,
        grey,
        (0, 0, 0),
        "xz",
        rot=(0, 0, 90),
        bevel=0.012,
    )
    ball(0.2, (0, -1.0, 0.63), "#a62626", scale=(1.6, 1.25, 0.45))
    for s in (-1, 1):
        ball(0.04, (s * 0.265, -1.18, 0.94), BLACK)
        leaf((s * 0.3, -0.45, 0.68), (s * 1.15, 0.15, 0.4), 0.45, grey, 0.06)
        for i in range(5):
            y = -1.17 + i * 0.085
            x = s * (0.305 - 0.04 * ((y + 1.0) / 0.2) ** 2)
            cyl(0.035, 0.09, (x, y, 0.64), WHITE, r2=0.001, sides=6, rot=(180, 0, 0))
        for k in range(3):
            y = -0.66 + k * 0.1
            rod((s * 0.43, y, 0.79), (s * 0.42, y + 0.03, 0.99), 0.012, "#5f686d", 5)


@model("shrimp")
def shrimp():
    # curled in a C, side on: head low on the right, back arched over, tail fan tucked under on the left
    pink, band, deep = "#ff8a65", "#ffccbc", "#e64a19"
    n = 14

    def at(t, r=0.048):
        a = math.radians(-15 + 250 * t)
        return (r * math.cos(a), 0.0, 0.066 + r * math.sin(a))

    for i in range(n):
        t = i / (n - 1)
        r = 0.025 * (1 - 0.68 * t)
        ball(r, at(t), pink, scale=(1, 0.85, 1), sides=16)
        if i < n - 1:
            mid = at((i + 0.5) / (n - 1))
            ball(r * 0.97, mid, band if i % 2 else pink, scale=(1, 0.85, 1), sides=16)
    end = at(1.0)
    for dx, dz in ((0.034, 0.004), (0.028, -0.018), (0.012, -0.03)):
        leaf(end, (end[0] + dx, 0, end[2] + dz), 0.016, deep, 0.004)
    head = at(0)
    tube([head, (head[0] + 0.012, 0, head[2] - 0.03)], [0.022, 0.003], pink, 10)
    for y in (-0.019, 0.019):
        ball(0.0075, (head[0] + 0.008, y, head[2] - 0.006), BLACK)
    for y, lift in ((-0.01, 0.0), (0.01, 0.012)):
        p0, p1, p2 = (head[0] + 0.01, head[2] - 0.022), (0.11, 0.135 + lift), (-0.005, 0.138 + lift)
        whisk = [
            (
                (1 - u) ** 2 * p0[0] + 2 * u * (1 - u) * p1[0] + u * u * p2[0],
                y,
                (1 - u) ** 2 * p0[1] + 2 * u * (1 - u) * p1[1] + u * u * p2[1],
            )
            for u in (i / 16 for i in range(17))
        ]
        tube(whisk, 0.0015, deep, 5)
    for i in range(6):
        t = 0.04 + i * 0.1
        a, b = at(t, 0.03), at(t + 0.04, 0.009)
        for y in (-0.01, 0.01):
            tube([(a[0], y, a[2]), (b[0], y * 1.3, b[2])], 0.0022, deep, 5)


@model("skunk")
def skunk():
    black, white = "#333336", "#f2f2f2"
    ball(0.11, (0, 0.05, 0.17), black, scale=(1, 1.5, 0.95), sides=16)
    for s in (-1, 1):
        tube(
            [(s * 0.035, -0.09, 0.235), (s * 0.055, 0.04, 0.27), (s * 0.045, 0.17, 0.235)], [0.018, 0.027, 0.02], white
        )
        for y in (-0.06, 0.15):
            limb([(s * 0.065, y, 0.14), (s * 0.072, y - 0.01, 0.025)], [0.038, 0.027], black)
            ball(0.03, (s * 0.072, y - 0.028, 0.019), black, scale=(1, 1.4, 0.65))
        ball(0.032, (s * 0.068, -0.155, 0.292), black, scale=(1, 0.6, 1))
    ball(0.085, (0, -0.17, 0.22), black)
    limb([(0, -0.21, 0.205), (0, -0.29, 0.18)], [0.048, 0.022], black)
    ball(0.017, (0, -0.31, 0.184), "#f4a6a6")
    tube(
        [(0, -0.308, 0.2), (0, -0.25, 0.265), (0, -0.19, 0.305), (0, -0.11, 0.285)], [0.008, 0.017, 0.022, 0.028], white
    )
    eyes(0.038, -0.249, 0.235, 0.013, white=None, colour=BLACK)
    for s in (-1, 1):
        ball(0.005, (s * 0.038, -0.263, 0.24), WHITE)
    tail = [(0, 0.17, 0.2), (0, 0.27, 0.27), (0, 0.29, 0.4), (0, 0.22, 0.51), (0, 0.11, 0.55), (0, 0.03, 0.51)]
    limb(tail, [0.05, 0.085, 0.1, 0.095, 0.075, 0.035], black, sides=12)
    for s in (-1, 1):
        tube(
            [
                (s * 0.045, 0.3, 0.28),
                (s * 0.075, 0.33, 0.4),
                (s * 0.06, 0.245, 0.555),
                (s * 0.038, 0.11, 0.61),
                (s * 0.015, 0.035, 0.54),
            ],
            [0.018, 0.035, 0.038, 0.028, 0.012],
            white,
        )


@model("sloth")
def sloth():
    fur, dark, face, wood = "#a8917d", "#6d5648", "#f3e2c7", "#6d8c3a"
    rod((-0.48, 0, 0.82), (0.48, 0, 0.82), 0.04, "#7a6234", 12)
    for x in (-0.44, 0.4):
        leaf((x, 0, 0.84), (x + 0.11, -0.05, 0.93), 0.08, wood, 0.012)
    ball(0.17, (0.04, 0.0, 0.38), fur, scale=(1.25, 0.9, 1.0), sides=16)
    for x0, x1, y in ((-0.08, -0.22, -0.04), (0.16, 0.24, -0.04), (-0.02, -0.09, 0.06), (0.18, 0.37, 0.05)):
        limb([(x0, y, 0.42), (x1, y * 1.3, 0.64), (x1, y * 0.6, 0.84)], [0.07, 0.048, 0.04], fur)
        ball(0.048, (x1, y * 0.4, 0.855), dark)
        for k in (-0.025, 0, 0.025):
            tube(
                [(x1 + k, y * 0.5, 0.86), (x1 + k, 0.035, 0.875), (x1 + k, 0.055, 0.82)],
                [0.01, 0.009, 0.002],
                "#efe4d0",
                5,
            )
    ball(0.13, (-0.2, -0.09, 0.39), fur, sides=16)
    ball(0.105, (-0.2, -0.165, 0.385), face, scale=(1.1, 0.55, 0.95))
    for s in (-1, 1):
        ball(0.04, (-0.2 + s * 0.052, -0.213, 0.39), dark, scale=(1.3, 0.35, 0.75), rot=(0, s * 28, 0))
        ball(0.013, (-0.2 + s * 0.043, -0.228, 0.396), BLACK)
    ball(0.02, (-0.2, -0.228, 0.36), BLACK, scale=(1.4, 0.8, 0.9))
    tube(arc((-0.2, -0.215, 0.348), 0.033, 225, 315), 0.005, BLACK, 5)


@model("snail")
def snail():
    skin, shell, line = "#efc08e", "#a05c45", "#5d3226"
    limb([(0, -0.035, 0.012), (0, 0.02, 0.012), (0, 0.075, 0.008)], [0.013, 0.012, 0.004], skin, sides=12)
    limb([(0, -0.035, 0.012), (0, -0.052, 0.035), (0, -0.056, 0.058)], [0.013, 0.012, 0.013], skin, sides=12)
    for s in (-1, 1):
        limb([(s * 0.006, -0.056, 0.064), (s * 0.015, -0.064, 0.098)], 0.0028, skin)
        ball(0.0055, (s * 0.015, -0.064, 0.1), BLACK)
    tube(arc((0, -0.063, 0.057), 0.007, 230, 310), 0.0012, line, 5)
    ball(0.038, (0, 0.022, 0.055), shell, scale=(0.62, 1, 1), sides=20)
    for s in (-1, 1):
        pts = []
        for i in range(40):
            t = i / 39 * 4.6 * math.pi
            R = 0.031 * (1 - i / 42)
            x = s * (0.0236 * math.sqrt(max(0.05, 1 - (R / 0.038) ** 2)) + 0.0008)
            pts.append((x, 0.022 + R * math.cos(t), 0.055 + R * math.sin(t)))
        tube(pts, 0.0026, line, 5)


@model("snake")
def snake():
    green, belly = "#a5b92e", "#e8e3a8"
    pts, radii = [], []
    n = 40
    for i in range(n):
        t = i / (n - 1)
        a = -math.pi / 2 + t * 3.4 * math.pi
        R = 0.17 - 0.02 * t
        pts.append((R * math.cos(a), R * math.sin(a) * 0.8 + 0.02, 0.035 + 0.045 * max(0, 0.45 - t) * 1.5))
        radii.append(0.008 + 0.036 * min(1, t * 1.8))
    last = pts[-1]
    neck = [(last[0] * 0.55, last[1] * 0.7, 0.08), (0, 0.02, 0.16), (0, 0.03, 0.26), (0, -0.01, 0.33), (0, -0.04, 0.34)]
    limb(pts + neck, [*radii, 0.044, 0.04, 0.036, 0.034, 0.034], green, sides=10)
    for i in range(6, n, 5):
        p = pts[i]
        torus_r = radii[i]
        ball(torus_r * 0.75, (p[0], p[1], p[2] + torus_r * 0.42), "#6f8a1f", scale=(1, 1, 0.8), sides=8)
    ball(0.055, (0, -0.07, 0.35), green, scale=(1.05, 1.35, 0.85))
    for z in (0.17, 0.22, 0.27):
        ball(0.026, (0, -0.012, z), belly, scale=(1.1, 0.6, 0.8))
    eyes(0.034, -0.12, 0.375, 0.012)
    tube([(0, -0.13, 0.335), (0, -0.18, 0.325)], 0.005, "#f4511e", 6)
    for s in (-1, 1):
        tube([(0, -0.175, 0.326), (s * 0.02, -0.215, 0.32)], [0.005, 0.001], "#f4511e", 6)


@model("spider")
def spider():
    grey, dark = "#6e6e72", "#4a4a4e"
    ball(0.02, (0, 0.022, 0.03), grey, scale=(1, 1.15, 0.9), sides=16)
    ball(0.014, (0, -0.008, 0.025), dark)
    for s in (-1, 1):
        ball(0.004, (s * 0.0055, -0.0205, 0.029), WHITE)
        ball(0.0024, (s * 0.0055, -0.0238, 0.029), BLACK)
        ball(0.0018, (s * 0.0025, -0.0195, 0.035), BLACK)
        tube([(s * 0.004, -0.018, 0.021), (s * 0.005, -0.025, 0.012)], [0.0028, 0.0008], dark, 6)
        for ky, fy in ((-0.026, -0.052), (-0.012, -0.022), (0.014, 0.02), (0.028, 0.05)):
            limb(
                [(s * 0.008, -0.01 + (ky * 0.25), 0.025), (s * 0.034, ky, 0.05), (s * 0.052, fy, 0.002)],
                [0.0036, 0.0031, 0.0018],
                grey,
            )


@model("spider web")
def web():
    silk = "#60666c"
    n, cz = 8, 0.3
    ang = [math.radians(22.5 + i * 45) for i in range(n)]
    for a in ang:
        rod((0, 0, cz), (0.3 * math.cos(a), 0, cz + 0.3 * math.sin(a)), 0.005, silk, 6)
    for R in (0.06, 0.12, 0.19, 0.27):
        for i in range(n):
            a, b = ang[i], ang[(i + 1) % n]
            m = a + math.radians(22.5)
            tube(
                [
                    (R * math.cos(a), 0, cz + R * math.sin(a)),
                    (R * 0.84 * math.cos(m), 0, cz + R * 0.84 * math.sin(m)),
                    (R * math.cos(b), 0, cz + R * math.sin(b)),
                ],
                0.0042,
                silk,
                6,
            )


@model("spiral shell")
def spiral_shell():
    # a whelk: whorls winding up to a point, leaning over, a dark seam showing the spiral and a pink mouth
    pale, seam, stripe, inside = "#f6dfbd", "#a5673f", "#dca06a", "#f48fb1"
    before = set(bpy.context.scene.collection.objects)
    n, turns = 130, 4.6
    pts, radii, line, mark = [], [], [], []
    for i in range(n):
        t = i / (n - 1)
        a = -math.pi / 2 + t * turns * 2 * math.pi
        k = (1 - t) ** 1.15
        r = 0.004 + 0.04 * k
        ring = 0.03 * k
        z = 0.155 * (1 - (1 - t) ** 1.6)
        c, s = math.cos(a), math.sin(a)
        pts.append((ring * c, ring * s, z))
        radii.append(r)
        line.append(((ring + r * 0.82) * c, (ring + r * 0.82) * s, z + r * 0.62))
        mark.append(((ring + r * 0.98) * c, (ring + r * 0.98) * s, z - r * 0.05))
    tube(pts, radii, pale, 16)
    tube(line, [r * 0.13 for r in radii], seam, 6)
    tube(mark, [r * 0.08 for r in radii], stripe, 5)
    ball(0.026, (0.012, -0.062, -0.004), inside, scale=(0.95, 0.55, 1.2))
    lip = [
        (0.012 + 0.025 * math.cos(math.radians(d)), -0.072, -0.004 + 0.031 * math.sin(math.radians(d)))
        for d in range(0, 360, 15)
    ]
    tube(lip, 0.0055, "#fff3e0", 8, closed=True)
    bpy.context.view_layer.update()
    for o in set(bpy.context.scene.collection.objects) - before:
        o.data.transform(Matrix.Rotation(math.radians(48), 4, "Y") @ o.matrix_world)
        o.matrix_world = Matrix()


@model("squid")
def squid():
    pink, purple = "#ee7fae", "#9c5cb4"
    limb([(0, 0, 0.3), (0, 0, 0.4), (0, 0, 0.52), (0, 0, 0.62)], [0.075, 0.082, 0.06, 0.012], pink, sides=16)
    for s in (-1, 1):
        extrude([(s * 0.04, 0.5), (s * 0.15, 0.52), (s * 0.02, 0.645)], 0.022, purple, (0, 0, 0), "xz", bevel=0.005)
    ball(0.075, (0, -0.005, 0.27), pink)
    eyes(0.038, -0.07, 0.28, 0.018, white=WHITE)
    for x, z in ((-0.03, 0.42), (0.025, 0.47), (0.0, 0.36)):
        ball(0.012, (x, -0.075, z), "#f7b6d0", scale=(1, 0.5, 1))
    for i in range(8):
        x = -0.056 + i * 0.016
        y = -0.025 if i % 2 else 0.03
        sg = 1 if x > 0 else -1
        limb(
            [
                (x * 0.8, y * 0.7, 0.25),
                (x * 1.8, y * 1.4, 0.15),
                (x * 2.2, y * 2, 0.07),
                (x * 2.7 + sg * 0.012, y * 2.3, 0.045),
                (x * 2.8 + sg * 0.03, y * 2.3, 0.065),
            ],
            [0.02, 0.016, 0.012, 0.008, 0.004],
            purple if i % 3 == 0 else pink,
        )
    for s in (-1, 1):
        limb([(s * 0.05, -0.02, 0.25), (s * 0.14, -0.04, 0.18), (s * 0.18, -0.05, 0.09)], 0.009, pink)
        ball(0.025, (s * 0.185, -0.05, 0.072), purple, scale=(0.8, 0.5, 1.4), rot=(0, -s * 20, 0))


@model("swan")
def swan():
    white, shade, orange = "#eef6fa", "#b9d5e2", "#ff8a65"
    ball(0.22, (0, 0.08, 0.17), white, scale=(0.9, 1.55, 0.72), sides=18)
    tube([(0, 0.32, 0.18), (0, 0.45, 0.24), (0, 0.53, 0.33)], [0.09, 0.05, 0.004], white)
    limb(
        [(0, -0.18, 0.18), (0, -0.3, 0.29), (0, -0.27, 0.43), (0, -0.19, 0.55), (0, -0.21, 0.66), (0, -0.29, 0.68)],
        [0.085, 0.052, 0.038, 0.035, 0.036, 0.04],
        white,
        sides=12,
    )
    ball(0.052, (0, -0.305, 0.675), white, scale=(0.95, 1.2, 0.95))
    tube([(0, -0.34, 0.675), (0, -0.4, 0.645), (0, -0.445, 0.61)], [0.03, 0.02, 0.008], orange)
    ball(0.02, (0, -0.352, 0.683), BLACK, scale=(1.5, 1, 0.8))
    eyes(0.042, -0.33, 0.7, 0.009)
    for s in (-1, 1):
        ball(0.15, (s * 0.165, 0.1, 0.22), white, scale=(0.3, 1.5, 0.72), rot=(10, 0, 0))
        for k in range(3):
            tube(
                [
                    (s * 0.195, -0.02 + k * 0.03, 0.23 - k * 0.04),
                    (s * 0.21, 0.14 + k * 0.02, 0.23 - k * 0.035),
                    (s * 0.17, 0.28, 0.27 - k * 0.025),
                ],
                0.008,
                shade,
                5,
            )


@model("tiger")
def tiger():
    orange, white, black = "#fb8c00", "#fff3e0", "#2b2622"
    limb([(0, -0.45, 0.75), (0, 0.0, 0.72), (0, 0.55, 0.74)], [0.29, 0.26, 0.26], orange, sides=16)
    ball(0.22, (0, -0.05, 0.62), white, scale=(0.95, 2.1, 0.7))
    for s in (-1, 1):
        for y in (-0.45, 0.55):
            limb([(s * 0.17, y, 0.66), (s * 0.19, y - 0.02, 0.09)], [0.11, 0.08], orange)
            ball(0.1, (s * 0.19, y - 0.07, 0.065), white, scale=(1, 1.35, 0.65))
            for z, r in ((0.28, 0.09), (0.42, 0.098)):
                torus(r, 0.015, (s * 0.185, y - 0.012, z), black, sides=14)
    for y, R in ((-0.22, 0.279), (0.0, 0.261), (0.22, 0.261), (0.43, 0.262)):
        for s in (-1, 1):
            a = range(-20, 71, 15)
            tube(
                [
                    (s * R * math.cos(math.radians(t)), y + (t - 25) * 0.0004, 0.73 + R * math.sin(math.radians(t)))
                    for t in a
                ],
                [0.01, 0.022, 0.028, 0.03, 0.028, 0.025, 0.02],
                black,
                6,
            )
    ball(0.29, (0, -0.69, 1.02), orange, scale=(1.1, 0.95, 1), sides=18)
    for s in (-1, 1):
        ball(0.11, (s * 0.24, -0.62, 1.29), orange, scale=(1, 0.55, 1))
        ball(0.06, (s * 0.24, -0.675, 1.29), black, scale=(1, 0.5, 1))
        ball(0.11, (s * 0.085, -0.93, 0.92), white, scale=(1, 0.75, 0.85))
        ball(0.075, (s * 0.135, -0.92, 1.09), white, scale=(1.1, 0.5, 0.85))
        ball(0.038, (s * 0.13, -0.962, 1.08), BLACK)
        for dz, dx in ((0.0, 0.0), (-0.1, 0.01)):
            tube(
                [
                    (s * (0.2 + dx), -0.9, 1.01 + dz),
                    (s * (0.28 + dx), -0.82, 1.03 + dz),
                    (s * (0.31 + dx), -0.7, 1.04 + dz),
                ],
                [0.008, 0.028, 0.02],
                black,
                6,
            )
    ball(0.05, (0, -1.01, 0.98), "#4a2c24", scale=(1.3, 0.8, 0.85))
    for x, top in ((-0.1, 1.24), (0.0, 1.2), (0.1, 1.24)):
        tube([(x * 0.7, -0.955, 1.14), (x, -0.91, 1.21), (x * 1.1, -0.81, top + 0.06)], [0.01, 0.024, 0.012], black, 6)
    tail = [(0, 0.75, 0.8), (0, 1.02, 0.7), (0, 1.2, 0.72), (0, 1.3, 0.88), (0, 1.32, 1.05)]
    limb(tail, 0.065, orange)
    for p in tail[1:]:
        ball(0.07, p, black, scale=(1, 0.75, 0.75))


@model("tropical fish")
def fish():
    yellow, teal, blue = "#fdd835", "#26b7b0", "#1565c0"
    ball(0.05, (0, 0, 0.065), yellow, scale=(0.42, 1.25, 0.95), sides=24)
    ball(0.048, (0, 0.003, 0.082), teal, scale=(0.46, 1.22, 0.65), sides=24)
    for y, h in ((-0.012, 0.036), (0.012, 0.035), (0.034, 0.026)):
        for s in (-1, 1):
            tube(
                [(s * 0.019, y, 0.075), (s * 0.02, y + 0.008, 0.09), (s * 0.012, y + 0.014, 0.075 + h)],
                [0.002, 0.003, 0.001],
                "#c8f4f4",
                5,
            )
    extrude(
        [(0.052, 0.065), (0.098, 0.103), (0.087, 0.065), (0.098, 0.027)], 0.006, blue, (0, 0, 0), "xz", rot=(0, 0, 90)
    )
    extrude([(-0.03, 0.098), (0.04, 0.132), (0.047, 0.095)], 0.005, blue, (0, 0, 0), "xz", rot=(0, 0, 90))
    extrude([(-0.015, 0.033), (0.03, 0.002), (0.043, 0.036)], 0.005, "#c0ca33", (0, 0, 0), "xz", rot=(0, 0, 90))
    for s in (-1, 1):
        ball(0.011, (s * 0.017, -0.038, 0.069), WHITE, scale=(0.6, 1, 1))
        ball(0.0062, (s * 0.023, -0.041, 0.069), BLACK)
        leaf((s * 0.018, -0.008, 0.052), (s * 0.04, 0.025, 0.04), 0.022, "#f9a825", 0.003)
    ball(0.008, (0, -0.061, 0.057), "#ef8a30", scale=(1, 0.8, 0.7))


@model("turkey")
def turkey():
    brown, dark, cream, red, blue = "#8d5a48", "#5a3a30", "#f6ddb0", "#e53935", "#7a9cc0"
    for R, colour, y, th in (
        (0.42, cream, 0.14, 0.02),
        (0.37, dark, 0.125, 0.035),
        (0.26, "#a9714f", 0.11, 0.05),
        (0.19, dark, 0.095, 0.065),
    ):
        pts = []
        for i in range(61):
            a = math.radians(-15 + i * 3.5)
            rr = R * (1 + 0.035 * abs(math.sin(i * math.pi / 5)))
            pts.append((rr * math.cos(a), 0.4 + rr * math.sin(a)))
        extrude([*pts, (0, 0.27)], th, colour, (0, y, 0), "xz")
    ball(0.17, (0, -0.02, 0.3), brown, scale=(1, 1.15, 0.95), sides=16)
    for s in (-1, 1):
        ball(0.12, (s * 0.145, 0.0, 0.31), "#c9977a", scale=(0.35, 1.2, 0.75))
        limb([(s * 0.07, -0.03, 0.18), (s * 0.075, -0.04, 0.02)], 0.018, "#8a8a90")
        for dx in (-0.045, 0, 0.045):
            limb([(s * 0.075, -0.04, 0.015), (s * 0.075 + dx, -0.12, 0.011)], 0.011, "#8a8a90")
    limb([(0, -0.13, 0.35), (0, -0.21, 0.46), (0, -0.2, 0.57)], [0.08, 0.045, 0.038], blue)
    ball(0.058, (0, -0.215, 0.59), blue)
    ball(0.035, (0, -0.205, 0.635), red, scale=(1, 1.2, 0.7))
    cyl(0.025, 0.07, (0, -0.295, 0.58), "#f9a825", axis="y", r2=0.002, sides=8, rot=(0, 0, 180))
    limb([(0, -0.265, 0.585), (0, -0.28, 0.52), (0, -0.255, 0.46)], [0.012, 0.025, 0.032], red)
    eyes(0.045, -0.248, 0.605, 0.012)


@model("turtle")
def turtle():
    skin, shell, rim, line = "#b9cc48", "#6f7f2c", "#8a9a3a", "#4f5c1e"
    lathe([(0, 0.06), (0.15, 0.06), (0.165, 0.078), (0.15, 0.095), (0, 0.095)], rim, sides=24)
    ball(0.14, (0, 0, 0.09), shell, scale=(1, 1, 0.8), sides=24)

    def on(t, a):  # a point on the dome
        return (0.141 * math.sin(t) * math.cos(a), 0.141 * math.sin(t) * math.sin(a), 0.09 + 0.113 * math.cos(t))

    hexa = [on(0.55, i * math.pi / 3) for i in range(6)]
    tube(hexa, 0.0055, line, 6, closed=True)
    for i in range(6):
        tube([on(0.55 + k * 0.23, i * math.pi / 3) for k in range(5)], 0.0055, line, 6)
    ball(0.078, (0, -0.2, 0.12), skin, sides=16)
    limb([(0, -0.12, 0.08), (0, -0.18, 0.11)], 0.048, skin)
    eyes(0.033, -0.27, 0.135, 0.014)
    tube(arc((0, -0.267, 0.113), 0.028, 225, 315), 0.0045, line, 6)
    for s in (-1, 1):
        for y in (-0.095, 0.095):
            limb([(s * 0.095, y, 0.075), (s * 0.135, y * 1.25, 0.03)], [0.046, 0.04], skin)
    tube([(0, 0.14, 0.075), (0, 0.21, 0.06)], [0.026, 0.003], skin)


@model("two-hump camel")
def camel():
    tan, dark, hump = "#f2ad3c", "#c98a3a", "#d9963c"
    ball(0.45, (0, 0.15, 1.35), tan, scale=(0.95, 1.7, 0.9), sides=16)
    for y in (-0.15, 0.52):
        limb([(0, y, 1.6), (0, y, 1.85), (0, y + 0.02, 2.08)], [0.29, 0.22, 0.09], tan, sides=14)
        ball(0.12, (0, y + 0.02, 2.08), hump, scale=(1, 1.1, 0.9))
    for s in (-1, 1):
        for y in (-0.38, 0.7):
            limb([(s * 0.24, y, 1.25), (s * 0.26, y + 0.03, 0.66), (s * 0.26, y, 0.09)], [0.14, 0.075, 0.068], tan)
            ball(0.11, (s * 0.26, y - 0.04, 0.075), dark, scale=(1, 1.3, 0.7))
    limb(
        [(0, -0.5, 1.35), (0, -0.92, 1.25), (0, -1.14, 1.55), (0, -1.15, 1.98)], [0.24, 0.17, 0.13, 0.12], tan, sides=12
    )
    ball(0.19, (0, -1.19, 2.06), tan)
    limb([(0, -1.25, 2.04), (0, -1.52, 1.94)], [0.15, 0.11], tan)
    ball(0.1, (0, -1.56, 1.91), dark, scale=(1.05, 0.9, 0.85))
    ball(0.1, (0, -1.14, 2.22), hump, scale=(1.2, 1.3, 0.7))
    eyes(0.13, -1.34, 2.12, 0.035)
    for s in (-1, 1):
        ball(0.07, (s * 0.17, -1.09, 2.2), dark, scale=(0.7, 0.5, 1.3), rot=(0, s * 35, 0))
    tube([(0, 0.85, 1.4), (0, 1.03, 1.15), (0, 1.03, 0.8)], 0.035, tan)
    ball(0.075, (0, 1.03, 0.74), dark, scale=(1, 1, 1.5))


@model("unicorn")
def unicorn():
    white, mane, grey = "#ededf0", "#ec407a", "#c4c4cc"
    limb([(0, -0.4, 1.12), (0, 0.45, 1.12)], [0.33, 0.33], white, sides=16)
    for s in (-1, 1):
        for y in (-0.42, 0.48):
            limb(
                [(s * 0.19, y, 1.02), (s * 0.2, y + 0.02, 0.55), (s * 0.2, y - 0.01, 0.12)], [0.12, 0.07, 0.065], white
            )
            cyl(0.095, 0.11, (s * 0.2, y - 0.015, 0.055), "#f2c14e", r2=0.075, sides=12)
    limb([(0, -0.5, 1.22), (0, -0.78, 1.72)], [0.23, 0.15], white, sides=12)
    ball(0.2, (0, -0.83, 1.82), white)
    limb([(0, -0.9, 1.8), (0, -1.18, 1.62)], [0.16, 0.11], white, sides=12)
    ball(0.115, (0, -1.2, 1.6), grey)
    eyes(0.165, -0.95, 1.87, 0.038)
    for s in (-1, 1):
        ball(0.022, (s * 0.06, -1.3, 1.62), "#666670")
        cyl(0.065, 0.2, (s * 0.12, -0.76, 2.04), white, r2=0.002, sides=8, rot=(0, s * 20, 0))
    for i, c in enumerate(("#ab47bc", "#42a5f5", "#66bb6a", "#ffca28", "#ff7043")):
        a, b = i / 5, (i + 1) / 5

        def p(t):
            return (0, -0.95 - 0.2 * t, 1.96 + 0.52 * t)

        tube([p(a), p(b)], [0.065 * (1 - a) + 0.005, 0.065 * (1 - b) + 0.005], c, 10)
    for p, r in (
        ((0, -0.83, 2.03), 0.11),
        ((0, -0.68, 1.95), 0.14),
        ((0, -0.58, 1.8), 0.15),
        ((0, -0.5, 1.64), 0.15),
        ((0, -0.4, 1.49), 0.14),
    ):
        ball(r, p, mane, scale=(1.1, 1, 1))
    limb([(0, 0.7, 1.25), (0, 0.98, 1.15), (0, 1.08, 0.85), (0, 1.02, 0.55)], [0.09, 0.16, 0.15, 0.05], mane, sides=12)


@model("water buffalo")
def buffalo():
    skin, dark, horn, muzzle = "#9b9aa6", "#6c6b76", "#a87a5c", "#d5d3da"
    ball(0.55, (0, 0.18, 1.0), skin, scale=(1.05, 1.45, 0.92), sides=18)
    ball(0.46, (0, -0.28, 1.13), skin)
    legs4(0.33, -0.38, 0.7, 0.85, 0.14, skin, foot=dark)
    limb([(0, -0.55, 1.15), (0, -0.95, 1.1)], [0.34, 0.25], skin)
    limb([(0, -1.0, 1.15), (0, -1.32, 0.86)], [0.27, 0.2], skin)
    ball(0.21, (0, -1.37, 0.8), muzzle, scale=(1.2, 0.95, 0.85))
    eyes(0.21, -1.19, 1.17, 0.042)
    for s in (-1, 1):
        ball(0.04, (s * 0.1, -1.56, 0.83), "#44434c")
        limb(
            [
                (s * 0.03, -1.0, 1.4),
                (s * 0.26, -0.99, 1.45),
                (s * 0.55, -0.96, 1.38),
                (s * 0.8, -0.9, 1.44),
                (s * 0.9, -0.84, 1.66),
                (s * 0.77, -0.8, 1.84),
            ],
            [0.13, 0.115, 0.095, 0.075, 0.05, 0.012],
            horn,
        )
        ball(0.15, (s * 0.36, -0.93, 1.18), dark, scale=(1.45, 0.45, 0.6), rot=(0, s * 20, 0))
    tube([(0, 0.93, 1.15), (0, 1.1, 0.9), (0, 1.09, 0.5)], 0.045, skin)
    ball(0.09, (0, 1.09, 0.45), dark, scale=(1, 1, 1.5))


@model("whale")
def whale():
    blue, pale, _line = "#6aa1b0", "#d8edf1", "#8fbcc7"
    limb(
        [(0, -1.8, 0.9), (0, -1.0, 0.95), (0, 0.1, 0.9), (0, 1.2, 0.8), (0, 2.0, 0.95), (0, 2.45, 1.45)],
        [0.6, 0.85, 0.7, 0.38, 0.18, 0.13],
        blue,
        sides=20,
    )
    ball(0.8, (0, -1.1, 0.68), pale, scale=(1.02, 1.75, 0.68), sides=24)
    for s in (-1, 1):
        ball(0.075, (s * 0.77, -1.45, 1.05), BLACK)
        leaf((s * 0.55, -0.6, 0.55), (s * 1.6, 0.15, 0.25), 0.6, blue, 0.1)
        leaf((0, 2.42, 1.45), (s * 1.05, 2.85, 1.75), 0.55, blue, 0.11)
    # spout
    for dx in (-0.35, 0.0, 0.35):
        tube(
            [(0, -0.95, 1.7), (dx * 0.35, -0.95, 2.1), (dx, -0.95, 2.3 - abs(dx) * 0.25)], [0.07, 0.06, 0.04], "#9fdcf0"
        )
        ball(0.09, (dx, -0.95, 2.3 - abs(dx) * 0.25), "#9fdcf0")


@model("wing")
def wing():
    white, shade, mid = "#f2f4f6", "#c3ccd2", "#dde3e7"

    def feather(x0, z0, x1, z1, w, colour, y):
        dx, dz = x1 - x0, z1 - z0
        d = math.hypot(dx, dz)
        px, pz = -dz / d * w / 2, dx / d * w / 2
        pts = [
            (x0 + px * 0.6, z0 + pz * 0.6),
            (x0 + dx * 0.7 + px, z0 + dz * 0.7 + pz),
            (x0 + dx * 0.92 + px * 0.7, z0 + dz * 0.92 + pz * 0.7),
            (x1, z1),
            (x0 + dx * 0.92 - px * 0.7, z0 + dz * 0.92 - pz * 0.7),
            (x0 + dx * 0.7 - px, z0 + dz * 0.7 - pz),
            (x0 - px * 0.6, z0 - pz * 0.6),
        ]
        extrude(pts, 0.025, colour, (0, y, 0), "xz", bevel=0.006)

    bone = [(-0.4, 0.14), (-0.27, 0.37), (-0.08, 0.47), (0.16, 0.54), (0.42, 0.66)]
    ends = [
        (-0.2, -0.04),
        (-0.02, 0.0),
        (0.14, 0.07),
        (0.27, 0.14),
        (0.38, 0.23),
        (0.47, 0.33),
        (0.54, 0.45),
        (0.58, 0.58),
        (0.56, 0.72),
    ]
    for i, (x1, z1) in enumerate(ends):
        t = i / (len(ends) - 1) * (len(bone) - 1)
        k = min(int(t), len(bone) - 2)
        f = t - k
        x0 = bone[k][0] + (bone[k + 1][0] - bone[k][0]) * f
        z0 = bone[k][1] + (bone[k + 1][1] - bone[k][1]) * f
        feather(x0, z0, x1, z1, 0.115, white if i % 2 else mid, i % 2 * 0.012)
        feather(
            x0, z0, x0 + (x1 - x0) * 0.52, z0 + (z1 - z0) * 0.52, 0.11, shade if i % 2 else mid, -0.025 - i % 2 * 0.008
        )
    limb([(x, -0.02, z) for x, z in bone], [0.075, 0.072, 0.062, 0.048, 0.022], white, sides=12)


@model("worm")
def worm():
    pink, band = "#f79a9a", "#f9b8b4"
    pts, radii = [], []
    n = 36
    for i in range(n):
        t = i / (n - 1)
        pts.append((0.022 * math.sin(t * 2.3 * math.pi), -0.08 + 0.17 * t, 0.0085 + 0.03 * max(0, 1 - t * 5)))
        radii.append(0.0085 if t < 0.85 else 0.0085 - (t - 0.85) * 0.035)
    limb(pts, radii, pink, sides=12)
    for i in range(3, n - 4, 3):
        tube(pts[i : i + 2], radii[i] * 1.09, band, 12)
    h = pts[0]
    ball(0.0105, h, pink)
    for s in (-1, 1):
        ball(0.0024, (h[0] + s * 0.0045, h[1] - 0.009, h[2] + 0.004), BLACK)
    tube(arc((h[0], h[1] - 0.0105, h[2] - 0.0005), 0.0035, 220, 320), 0.0007, BLACK, 5)
