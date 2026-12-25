import itertools
import math
import random

import bpy
from kit import ball, box, cyl, extrude, lathe, mesh, model, rod, star_outline, text, torus, tube
from mathutils import Vector


def circle(cx, cz, r, n=20, sx=1.0, sz=1.0):
    return [
        (cx + r * sx * math.cos(2 * math.pi * i / n), cz + r * sz * math.sin(2 * math.pi * i / n)) for i in range(n)
    ]


def disc(cx, cz, r, y, colour, depth=0.002, sx=1.0, sz=1.0, n=20):
    return extrude(circle(cx, cz, r, n, sx, sz), depth, colour, at=(0, y, 0))


@model("boomerang")
def boomerang():
    # flat V lying almost on the floor
    pts = [(-0.24, -0.08), (-0.15, -0.012), (-0.06, 0.05), (0.0, 0.075), (0.06, 0.05), (0.15, -0.012), (0.24, -0.08)]
    widths = [0.04, 0.052, 0.062, 0.07, 0.062, 0.052, 0.04]
    top = [(x, y + w / 2) for (x, y), w in zip(pts, widths, strict=False)]
    bot = [(x, y - w / 2) for (x, y), w in zip(pts, widths, strict=False)]
    extrude(top + bot[::-1], 0.014, "#8d4a2b", plane="xy", bevel=0.005)
    for s in (-1, 1):  # yellow tips
        tip = [(s * 0.195, -0.022), (s * 0.245, -0.056), (s * 0.252, -0.104), (s * 0.19, -0.069)]
        extrude(tip, 0.017, "#fbc02d", plane="xy", bevel=0.004)


@model("carousel horse")
def carousel_horse():
    white, mane, saddle, hoof = "#f1ede8", "#7e57c2", "#29b6f6", "#6d5f57"
    cyl(0.03, 1.7, (0, 0, 0.85), "#fbc02d")
    for z in (0.02, 1.68):
        cyl(0.09, 0.04, (0, 0, z), "#e53935")
    for i in range(10):
        torus(0.031, 0.007, (0, 0, 0.15 + i * 0.16), "#ef6c00", rot=(18, 0, 0), sides=12)
    # body along Y, head at -Y
    ball(0.2, (0, 0.02, 0.8), white, scale=(0.7, 1.45, 0.82))
    tube([(0, -0.18, 0.84), (0, -0.29, 0.99), (0, -0.33, 1.12)], [0.11, 0.075, 0.06], white, sides=12)
    ball(0.075, (0, -0.35, 1.14), white)
    tube([(0, -0.36, 1.15), (0, -0.46, 1.06), (0, -0.5, 1.02)], [0.07, 0.048, 0.038], white, sides=12)
    for s in (-1, 1):
        tube([(s * 0.04, -0.32, 1.19), (s * 0.055, -0.31, 1.29)], [0.028, 0.002], white)
        ball(0.014, (s * 0.063, -0.39, 1.15), "#222222")
        # front legs raised and bent, back legs kicked out
        fk = 0.0 if s < 0 else 0.07
        tube(
            [(s * 0.08, -0.18, 0.76), (s * 0.085, -0.36, 0.68 + fk), (s * 0.085, -0.34, 0.5 + fk)],
            [0.06, 0.038, 0.028],
            white,
        )
        cyl(0.036, 0.05, (s * 0.085, -0.338, 0.485 + fk), hoof)
        tube([(s * 0.08, 0.22, 0.76), (s * 0.085, 0.35, 0.58), (s * 0.085, 0.45, 0.44)], [0.07, 0.04, 0.028], white)
        cyl(0.036, 0.05, (s * 0.085, 0.46, 0.425), hoof, rot=(35, 0, 0))
        box((0.02, 0.22, 0.17), (s * 0.135, 0.02, 0.81), saddle, bevel=0.008)
        ball(0.028, (s * 0.147, 0.02, 0.8), "#ec407a")
    for p in [(-0.31, 1.21), (-0.25, 1.15), (-0.22, 1.07), (-0.18, 1.0), (-0.12, 0.95)]:
        ball(0.055, (0, p[0] + 0.02, p[1]), mane, scale=(0.6, 1, 1))
    box((0.2, 0.18, 0.06), (0, 0.02, 0.965), "#ec407a", bevel=0.025)
    tube([(0, 0.28, 0.86), (0, 0.42, 0.88), (0, 0.5, 0.75), (0, 0.52, 0.6)], [0.04, 0.07, 0.055, 0.008], mane)


@model("chess pawn")
def chess_pawn():
    c = "#4d5357"
    lathe(
        [
            (0, 0),
            (0.021, 0),
            (0.022, 0.006),
            (0.018, 0.01),
            (0.019, 0.015),
            (0.013, 0.019),
            (0.0095, 0.03),
            (0.0065, 0.044),
            (0.013, 0.047),
            (0.013, 0.051),
            (0.006, 0.053),
            (0, 0.053),
        ],
        c,
        sides=24,
    )
    ball(0.0115, (0, 0, 0.062), c, sides=20)


@model("crystal ball")
def crystal_ball():
    wood = "#8d5a3b"
    lathe(
        [(0, 0), (0.075, 0), (0.078, 0.012), (0.06, 0.025), (0.048, 0.045), (0.062, 0.062), (0.048, 0.066), (0, 0.066)],
        wood,
        sides=24,
    )
    torus(0.062, 0.006, (0, 0, 0.061), "#d4a24c")
    ball(0.085, (0, 0, 0.138), "#9575cd", sides=28, metal=0.25)
    for x, z, r in [(0.028, 0.165, 0.022), (-0.03, 0.14, 0.012), (0.005, 0.115, 0.009)]:
        y = -math.sqrt(0.085**2 - x * x - (z - 0.138) ** 2) - 0.001
        extrude([(x + a, z + b) for a, b in star_outline(4, r, r * 0.25)], 0.006, "#ffffff", at=(0, y, 0))


@model("flower playing cards")
def flower_cards():
    # a small fanned hand of hanafuda, standing
    def card(dx, y, ang, kind):
        c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))

        def tr(pts):
            return [(dx + u * c + v * s, -u * s + v * c) for u, v in pts]

        def layer(pts, k, colour):
            extrude(tr(pts), 0.0016, colour, at=(0, y - 0.0012 * k, 0))

        def rect(u0, v0, u1, v1):
            return [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]

        layer(rect(-0.018, 0, 0.018, 0.057), 0, "#37383a")
        layer(rect(-0.0155, 0.0025, 0.0155, 0.0545), 1, "#e53935" if kind != 2 else "#f5efe0")
        if kind == 0:  # moon over a black hill
            layer(circle(-0.002, 0.038, 0.01), 2, "#ffffff")
            layer(
                [(-0.0155, 0.0025), (0.0155, 0.0025), (0.0155, 0.022), (0.004, 0.026), (-0.0155, 0.012)], 2, "#2b2b2b"
            )
        else:  # blossoms on a branch
            flower = "#ffffff" if kind == 1 else "#e53935"
            layer([(-0.0155, 0.006), (-0.0155, 0.012), (0.012, 0.042), (0.015, 0.04)], 2, "#4e342e")
            for u, v, r in [(-0.005, 0.034, 0.0075), (0.006, 0.018, 0.0065), (0.006, 0.045, 0.005)]:
                for i in range(5):
                    a = 2 * math.pi * i / 5 + 0.3
                    layer(
                        circle(u + r * 0.65 * math.cos(a), v + r * 0.65 * math.sin(a), r * 0.55, 10),
                        3 + i * 0.1,
                        flower,
                    )
                layer(circle(u, v, r * 0.35, 8), 4, "#fbc02d")

    card(-0.022, 0.0016, -22, 1)
    card(0.022, -0.0016, 22, 2)
    card(0.0, 0.0, 0, 0)


@model("game die")
def game_die():
    s = 0.04
    box((s, s, s), (0, 0, 0), "#eeeeee", bevel=0.006)
    spots = {1: [(0, 0)], 2: [(-1, -1), (1, 1)], 3: [(-1, -1), (0, 0), (1, 1)], 4: [(-1, -1), (1, 1), (-1, 1), (1, -1)]}
    spots[5] = spots[4] + [(0, 0)]
    spots[6] = spots[4] + [(-1, 0), (1, 0)]
    faces = {1: (2, 1), 6: (2, -1), 2: (1, -1), 5: (1, 1), 3: (0, 1), 4: (0, -1)}
    for n, (axis, sign) in faces.items():
        for u, v in spots[n]:
            p = [u * 0.0095, v * 0.0095]
            p.insert(axis, sign * s / 2)
            flat = [1, 1, 1]
            flat[axis] = 0.25
            ball(
                0.0065 if n == 1 else 0.0042, tuple(p), "#e64a19" if n == 1 else "#222222", scale=tuple(flat), sides=12
            )


@model("japanese dolls")
def japanese_dolls():
    box((0.3, 0.14, 0.025), (0, 0, 0.0125), "#c62828", bevel=0.003)
    for i in range(9):
        box((0.014, 0.143, 0.027), (-0.128 + i * 0.032, 0, 0.0125), ["#f5f5f5", "#2e7d32", "#fbc02d"][i % 3])
    for x, robe, sleeve, girl in [(-0.068, "#1a2a80", "#283593", False), (0.068, "#d32f2f", "#ef6c4f", True)]:
        lathe([(0, 0.022), (0.062, 0.022), (0.052, 0.05), (0.028, 0.115), (0.016, 0.13), (0, 0.13)], robe, at=(x, 0, 0))
        for s in (-1, 1):
            tube(
                [(x + s * 0.018, 0, 0.12), (x + s * 0.048, -0.012, 0.075), (x + s * 0.018, -0.044, 0.067)],
                [0.014, 0.024, 0.014],
                sleeve,
            )
        ball(0.033, (x, -0.004, 0.158), "#fbe9e0")
        ball(0.036, (x, 0.006, 0.167), "#1f1b1b", scale=(1.04, 0.95, 1))
        for s in (-1, 1):
            ball(0.0042, (x + s * 0.012, -0.036, 0.158), "#222222", scale=(1.4, 0.6, 0.6))
        ball(0.005, (x, -0.036, 0.142), "#d32f2f", scale=(1.3, 0.6, 0.7))
        tube([(x - 0.018, -0.022, 0.125), (x, -0.038, 0.095), (x + 0.018, -0.022, 0.125)], 0.005, "#ffffff")
        if girl:
            extrude([(x, 0.062), (x - 0.028, 0.1), (x, 0.11), (x + 0.028, 0.1)], 0.005, "#ffe082", at=(0, -0.052, 0))
            cyl(0.02, 0.014, (x, 0.004, 0.202), "#fbc02d", sides=8)
            for k in (-1, 0, 1):
                ball(0.006, (x + k * 0.016, -0.006, 0.214 - abs(k) * 0.003), "#e53935")
        else:
            cyl(0.014, 0.022, (x, 0.008, 0.208), "#1f1b1b")
            box((0.008, 0.008, 0.05), (x, 0.024, 0.228), "#1f1b1b", rot=(-15, 0, 0))
            box((0.01, 0.004, 0.055), (x, -0.045, 0.088), "#d7b377", rot=(10, 0, 0))


def jigsaw_outline(h, tabs):
    """Square of half-size h; tabs = (bottom, right, top, left), +1 knob, -1 hole, 0 straight."""
    corners = [Vector((-h, -h)), Vector((h, -h)), Vector((h, h)), Vector((-h, h))]
    out = []
    for i, t in enumerate(tabs):
        a, b = corners[i], corners[(i + 1) % 4]
        d = (b - a).normalized()
        n = Vector((d.y, -d.x))
        out.append(a)
        if t:
            mid = (a + b) / 2
            r = h * 0.34
            neck = h * 0.2
            out.append(mid - d * neck)
            centre = mid + n * t * r * 1.05
            for k in range(17):
                ang = math.radians(-140 + 280 * k / 16)  # 0 = straight out
                out.append(centre + (n * t * math.cos(ang) + d * math.sin(ang)) * r)
            out.append(mid + d * neck)
    return [(p.x, p.y) for p in out]


@model("jigsaw piece")
def jigsaw_piece():
    # standing upright, as the drawing: knobs right and left, hole top and bottom
    extrude(jigsaw_outline(0.02, (-1, 1, -1, 1)), 0.006, "#64b5f6", bevel=0.0008)


@model("puzzle piece")
def puzzle_piece():
    # lying tilted, green, three knobs and one hole, with a printed cardboard backing
    o = jigsaw_outline(0.025, (1, 1, -1, 1))
    extrude(o, 0.005, "#9e9e9e", plane="xy", rot=(0, 0, 25))
    extrude(o, 0.003, "#43a047", at=(0, 0, 0.0038), plane="xy", rot=(0, 0, 25))


@model("joker")
def joker():
    box((0.064, 0.002, 0.092), (0, 0, 0.046), "#f3efe8", bevel=0.0007)
    y = -0.0015
    for x, z in [(-0.022, 0.079), (0.022, 0.014)]:
        extrude([(x + a, z + b) for a, b in star_outline(5, 0.0065, 0.0028)], 0.002, "#d50032", at=(0, y, 0))
    # three-pointed hat
    for pts, tip, c in [
        ([(-0.014, 0.049), (-0.022, 0.066), (-0.002, 0.056)], (-0.022, 0.064), "#e53935"),
        ([(0.014, 0.049), (0.022, 0.066), (0.002, 0.056)], (0.022, 0.064), "#29b6f6"),
        ([(-0.008, 0.052), (0, 0.076), (0.008, 0.052)], (0, 0.075), "#fbc02d"),
    ]:
        extrude(pts, 0.002, c, at=(0, y, 0))
        disc(tip[0], tip[1], 0.0038, y - 0.0008, "#fbc02d" if c != "#fbc02d" else "#e53935")
    disc(0, 0.04, 0.013, y - 0.0012, "#ffccbc")
    extrude([(-0.015, 0.047), (0.015, 0.047), (0.012, 0.054), (-0.012, 0.054)], 0.002, "#7e57c2", at=(0, y - 0.002, 0))
    for s in (-1, 1):
        disc(s * 0.005, 0.042, 0.0018, y - 0.0028, "#3e2723")
    extrude([(-0.007, 0.036), (0.007, 0.036), (0.004, 0.032), (-0.004, 0.032)], 0.002, "#c62828", at=(0, y - 0.0026, 0))
    extrude(
        [
            (-0.022, 0.028),
            (-0.012, 0.02),
            (-0.006, 0.026),
            (0, 0.014),
            (0.006, 0.026),
            (0.012, 0.02),
            (0.022, 0.028),
            (0, 0.032),
        ],
        0.002,
        "#7e57c2",
        at=(0, y - 0.001, 0),
    )


@model("joystick")
def joystick():
    box((0.17, 0.14, 0.045), (0, 0, 0.0225), "#5f6368", bevel=0.01)
    lathe([(0, 0.043), (0.038, 0.043), (0.03, 0.06), (0.014, 0.068), (0, 0.068)], "#212121", at=(0.012, 0.008, 0))
    rod((0.012, 0.008, 0.06), (0.012, 0.008, 0.15), 0.008, "#90a4ae", metal=0.4)
    ball(0.027, (0.012, 0.008, 0.162), "#f4511e", sides=20)
    cyl(0.017, 0.014, (-0.052, -0.038, 0.048), "#212121")
    cyl(0.013, 0.014, (-0.052, -0.038, 0.055), "#e53935")


@model("kite")
def kite():
    T, L, R, B, C = (0, 0, 0.9), (-0.27, 0, 0.66), (0.27, 0, 0.66), (0, 0, 0.3), (0, -0.04, 0.66)
    for tri, col in [((T, L, C), "#e53935"), ((T, C, R), "#fbc02d"), ((L, B, C), "#7e6bf0"), ((C, B, R), "#fb8c00")]:
        front = [Vector(p) for p in tri]
        back = [p + Vector((0, 0.008, 0)) for p in front]
        mesh(front + back, [(0, 1, 2), (5, 4, 3), (0, 3, 4, 1), (1, 4, 5, 2), (2, 5, 3, 0)], col)
    for a, b in [(T, C), (C, B), (L, C), (C, R)]:
        rod((a[0], a[1], a[2]), (b[0], b[1], b[2]), 0.006, "#8d6e63", sides=6)
    tail = [(0, 0.004, 0.31), (0.09, 0, 0.21), (0.19, 0, 0.2), (0.27, 0, 0.12), (0.37, 0, 0.11), (0.43, 0, 0.02)]
    tube(tail, 0.005, "#b0bec5", sides=6)
    for p, c in zip(tail[1:], ["#8bc34a", "#66bb6a", "#4dd0e1", "#64b5f6", "#b39ddb"], strict=False):
        x, _, z = p
        for s in (-1, 1):
            extrude(
                [
                    (x, z),
                    (x + s * 0.045 - 0.015, z + s * 0.045 + 0.015),
                    (x + s * 0.045 + 0.015, z + s * 0.045 - 0.015),
                ],
                0.01,
                c,
            )


@model("magic wand")
def magic_wand():
    a, b = Vector((-0.11, 0, 0.012)), Vector((0.08, 0, 0.24))
    d = (b - a).normalized()
    rod(a, b, 0.008, "#37383a", sides=12)
    for p0, p1 in [(a - d * 0.004, a + d * 0.045), (b - d * 0.045, b + d * 0.004)]:
        rod(p0, p1, 0.0095, "#eceff1", sides=12)

    def star(x, z, r, y=0.0):
        extrude(
            [(x + u, z + v) for u, v in star_outline(5, r, r * 0.45)], r * 0.35, "#fdd835", at=(0, y, 0), bevel=r * 0.05
        )

    tip = b + d * 0.05
    star(tip.x, tip.z, 0.055)
    # swirl of magic tying the small stars to the wand
    swirl = []
    for i in range(41):
        t = i / 40
        p = a.lerp(b, 0.35 + 0.62 * t)
        ang = t * math.pi * 3.2
        side = Vector((d.z, 0, -d.x))
        swirl.append(p + side * (math.cos(ang) * 0.055) + Vector((0, math.sin(ang) * 0.04, 0)))
    tube(swirl, 0.0035, "#ffe082", sides=6)
    mid = a.lerp(b, 0.35)
    rod(mid, swirl[0], 0.003, "#ffe082", sides=6)
    for i, r in [(10, 0.022), (20, 0.028), (32, 0.02)]:
        star(swirl[i].x, swirl[i].z, r, swirl[i].y)


@model("mahjong red dragon")
def mahjong():
    box((0.03, 0.012, 0.038), (0, 0, 0.019), "#e8dedb", bevel=0.0025)
    box((0.03, 0.008, 0.038), (0, 0.0085, 0.019), "#f9a825", bevel=0.0025)
    red = "#d50000"
    y = -0.0063
    for cx, cz, w, h in [
        (0, 0.0255, 0.021, 0.0028),
        (0, 0.0165, 0.021, 0.0028),
        (-0.0092, 0.021, 0.0028, 0.0118),
        (0.0092, 0.021, 0.0028, 0.0118),
        (0, 0.0195, 0.0032, 0.031),
    ]:
        box((w, 0.0014, h), (cx, y, cz), red)


def matryoshka(x, y, k, body, z0=0.0):
    prof = [
        (0, 0),
        (0.028, 0),
        (0.042, 0.022),
        (0.044, 0.045),
        (0.032, 0.075),
        (0.027, 0.086),
        (0.03, 0.102),
        (0.023, 0.121),
        (0, 0.129),
    ]
    lathe([(r * k, z * k + z0) for r, z in prof], body, at=(x, y, 0), sides=16)
    ball(0.02 * k, (x, y - 0.018 * k, z0 + 0.102 * k), "#ffe0b2", scale=(1, 0.65, 1), sides=10)
    ball(0.02 * k, (x, y - 0.019 * k, z0 + 0.114 * k), "#4e342e", scale=(1.02, 0.66, 0.5), sides=10)
    for s in (-1, 1):
        ball(0.003 * k, (x + s * 0.008 * k, y - 0.031 * k, z0 + 0.102 * k), "#222222", sides=8)
        ball(0.004 * k, (x + s * 0.012 * k, y - 0.0295 * k, z0 + 0.095 * k), "#ef9a9a", scale=(1, 0.5, 0.7), sides=10)
    ball(0.026 * k, (x, y - 0.033 * k, z0 + 0.045 * k), "#fff8e1", scale=(1, 0.5, 1.15), sides=10)
    for dx, dz, c in [(0, 0.05, "#e91e63"), (-0.01, 0.036, "#2e7d32"), (0.01, 0.037, "#fbc02d")]:
        ball(0.008 * k, (x + dx * k, y - 0.045 * k, z0 + dz * k), c, scale=(1, 0.4, 1), sides=10)


@model("nesting dolls")
def nesting_dolls():
    matryoshka(-0.075, 0.01, 1.35, "#d32f2f")
    matryoshka(0.025, -0.005, 1.0, "#00897b")
    matryoshka(0.098, -0.015, 0.7, "#f9a825")
    matryoshka(0.146, -0.02, 0.45, "#3949ab")


@model("playground slide")
def playground_slide():
    frame, bed, rail = "#78909c", "#64b5c6", "#2e7d8c"
    # platform at the back (+Y), chute running down towards -Y
    box((0.55, 0.45, 0.05), (0, 0.5, 1.4), bed, bevel=0.01)
    prof = [(0.29, 1.415), (0.1, 1.32), (-0.45, 0.74), (-0.85, 0.36), (-1.05, 0.27), (-1.3, 0.26)]
    for (y0, z0), (y1, z1) in itertools.pairwise(prof):
        for x0, x1, zz, c in [(-0.23, 0.23, 0.0, bed), (-0.27, -0.22, 0.07, frame), (0.22, 0.27, 0.07, frame)]:
            t = 0.04 if c == bed else 0.11
            v = [
                (x, y, z + zz + dz)
                for y, z in ((y0, z0), (y1, z1))
                for x, dz in ((x0, -t / 2), (x1, -t / 2), (x1, t / 2), (x0, t / 2))
            ]
            mesh(v, [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)], c)
    for s in (-1, 1):
        rod((s * 0.25, -1.15, 0), (s * 0.25, -1.15, 0.28), 0.03, frame)
        rod((s * 0.25, 0.33, 0), (s * 0.25, 0.33, 1.4), 0.03, frame)
        # ladder
        rod((s * 0.22, 1.15, 0), (s * 0.22, 0.7, 1.4), 0.028, frame)
        tube([(s * 0.22, 0.7, 1.4), (s * 0.25, 0.66, 1.85), (s * 0.25, 0.35, 1.85), (s * 0.25, 0.3, 1.45)], 0.025, rail)
    for i in range(1, 7):
        t = i / 7
        rod((-0.22, 1.15 - 0.45 * t, 1.4 * t), (0.22, 1.15 - 0.45 * t, 1.4 * t), 0.025, frame)


@model("roller coaster")
def roller_coaster():
    def path(t):  # x in -4..4: two humps
        x = -4 + 8 * t
        return Vector(
            (
                x,
                0.6 * math.sin(t * math.pi * 1.5),
                1.0 + 2.2 * math.exp(-(((x + 0.3) / 1.7) ** 2)) + 0.5 * math.exp(-(((x - 3.3) / 0.8) ** 2)),
            )
        )

    pts = [path(i / 40) for i in range(41)]
    for off in (-0.3, 0.3):
        tube([p + Vector((0, off, 0)) for p in pts], 0.09, "#e53935")
    tube([p + Vector((0, 0, -0.22)) for p in pts], 0.12, "#b71c1c")
    for i in range(0, 41, 2):
        p = pts[i]
        for off in (-0.3, 0.3):
            rod(p + Vector((0, off, 0)), p + Vector((0, 0, -0.22)), 0.05, "#eceff1", sides=6)
    for i in range(2, 41, 5):
        p = pts[i]
        rod((p.x, p.y, 0), (p.x, p.y, p.z - 0.2), 0.11, "#66bb6a")
    for k, i in enumerate((11, 16, 21)):
        p = pts[i]
        d = (pts[i + 1] - pts[i - 1]).normalized()
        tilt = -math.degrees(math.asin(d.z))
        yaw = math.degrees(math.atan2(d.y, d.x))
        rot = (0, tilt, yaw)
        box((0.82, 0.62, 0.36), (p.x, p.y, p.z + 0.3), "#1e88e5", bevel=0.1, rot=rot)
        box((0.84, 0.64, 0.08), (p.x, p.y, p.z + 0.3), "#fdd835", rot=rot)
        up = Vector((-d.z * d.x, -d.z * d.y, 1 - d.z * d.z)).normalized()
        for s in (-0.18, 0.18):
            h = p + up * 0.6 + d * s
            rod(p + up * 0.3 + d * s, h, 0.08, ["#ff7043", "#8e24aa", "#43a047"][k])
            ball(0.13, tuple(h + up * 0.07), "#ffcc99", sides=10)


@model("slot machine")
def slot_machine():
    body, trim = "#b0b7bc", "#6d747a"
    box((0.6, 0.4, 0.16), (0, -0.02, 0.08), trim, bevel=0.02)
    box((0.54, 0.34, 0.6), (0, 0, 0.45), body, bevel=0.025)
    # arched top
    arch = [
        (-0.27, 0.73),
        *[(0.27 * math.cos(math.radians(a)), 0.73 + 0.25 * math.sin(math.radians(a))) for a in range(180, -1, -10)][
            1:-1
        ],
        (0.27, 0.73),
    ]
    extrude(arch, 0.32, "#fbc02d", bevel=0.012)
    for i, c in enumerate(["#e53935", "#fff3e0", "#e53935", "#fff3e0", "#e53935", "#fff3e0"]):
        a0, a1 = math.radians(i * 30), math.radians(i * 30 + 30)
        extrude(
            [
                (0, 0.75),
                (0.21 * math.cos(a0), 0.75 + 0.19 * math.sin(a0)),
                (0.21 * math.cos(a1), 0.75 + 0.19 * math.sin(a1)),
            ],
            0.01,
            c,
            at=(0, -0.163, 0),
        )
    ball(0.055, (0, 0, 1.0), "#e53935")
    box((0.48, 0.02, 0.26), (0, -0.172, 0.55), trim, bevel=0.008)
    for x in (-0.15, 0, 0.15):
        box((0.135, 0.012, 0.21), (x, -0.182, 0.55), "#ffffff", bevel=0.004)
        text("7", 0.17, 0.008, (x, -0.19, 0.55), "#d50000")
        text("7", 0.17, 0.008, (x + 0.006, -0.19, 0.55), "#d50000")
    box((0.3, 0.05, 0.05), (0, -0.19, 0.27), trim, bevel=0.01)
    box((0.22, 0.02, 0.015), (0, -0.216, 0.27), "#212121")
    cyl(0.045, 0.06, (0.29, 0, 0.45), trim, axis="x")
    tube([(0.3, 0, 0.45), (0.37, 0, 0.47), (0.37, 0, 0.72)], 0.018, "#cfd8dc", metal=0.5)
    ball(0.05, (0.37, 0, 0.75), "#d50032")


@model("teddy bear")
def teddy():
    fur, pale, dark = "#8d5638", "#d7a57a", "#2b1d16"
    ball(0.085, (0, 0, 0.1), fur, scale=(1, 0.88, 1.12))
    ball(0.055, (0, -0.045, 0.095), pale, scale=(1, 0.65, 1.15))
    ball(0.075, (0, -0.005, 0.245), fur, scale=(1.08, 0.95, 0.95))
    ball(0.035, (0, -0.068, 0.228), pale, scale=(1.1, 0.8, 0.85))
    ball(0.012, (0, -0.097, 0.24), dark, scale=(1.3, 0.8, 0.9))
    for s in (-1, 1):
        ball(0.031, (s * 0.062, 0, 0.308), fur, scale=(1, 0.6, 1))
        ball(0.018, (s * 0.062, -0.016, 0.308), pale, scale=(1, 0.4, 1))
        ball(0.009, (s * 0.03, -0.069, 0.262), dark)
        tube(
            [(s * 0.06, 0, 0.16), (s * 0.108, -0.02, 0.115), (s * 0.115, -0.045, 0.07)],
            [0.033, 0.033, 0.028],
            fur,
            sides=10,
        )
        ball(0.03, (s * 0.115, -0.045, 0.07), fur)
        tube([(s * 0.045, -0.01, 0.05), (s * 0.095, -0.11, 0.038)], [0.045, 0.036], fur, sides=12)
        ball(0.043, (s * 0.099, -0.118, 0.045), fur, scale=(1, 0.75, 1.1))
        ball(0.028, (s * 0.101, -0.148, 0.045), pale, scale=(1, 0.3, 1.1))
        extrude([(0, 0.175), (s * 0.05, 0.195), (s * 0.05, 0.155)], 0.015, "#fbc02d", at=(0, -0.072, 0))
    ball(0.016, (0, -0.075, 0.175), "#f9a825")
    extrude([(-0.008, 0.172), (0.008, 0.172), (0.025, 0.125), (0.005, 0.13)], 0.012, "#fbc02d", at=(0, -0.077, 0))


@model("video game")
def video_game():
    # a gamepad, face up and tipped towards the front
    body = "#5f6368"
    outline = [
        (-0.045, 0.045),
        (0.045, 0.045),
        (0.07, 0.038),
        (0.082, 0.01),
        (0.09, -0.05),
        (0.075, -0.064),
        (0.057, -0.055),
        (0.034, -0.022),
        (-0.034, -0.022),
        (-0.057, -0.055),
        (-0.075, -0.064),
        (-0.09, -0.05),
        (-0.082, 0.01),
        (-0.07, 0.038),
    ]
    tilt = math.radians(50)

    def at(x, v, up):  # point on the tipped face
        return (x, v * math.cos(tilt) - up * math.sin(tilt), v * math.sin(tilt) + up * math.cos(tilt))

    rot = (50, 0, 0)
    extrude(outline, 0.03, body, plane="xy", bevel=0.009, rot=rot)
    for w, h in [(0.03, 0.01), (0.01, 0.03)]:
        box((w, h, 0.008), at(-0.052, 0.012, 0.017), "#cfd8dc", rot=rot, bevel=0.0015)
    for dx, dv, c in [(0, 0.014, "#fbc02d"), (0, -0.014, "#43a047"), (-0.014, 0, "#1e88e5"), (0.014, 0, "#e53935")]:
        cyl(0.0075, 0.008, at(0.052 + dx, 0.012 + dv, 0.017), c, rot=rot)
    for x in (-0.022, 0.022):
        cyl(0.012, 0.012, at(x, -0.006, 0.018), "#37383a", rot=rot)
        cyl(0.009, 0.006, at(x, -0.006, 0.026), "#bdbdbd", rot=rot)
    for x in (-0.048, 0.048):
        box((0.03, 0.012, 0.018), at(x, 0.046, 0), "#37383a", bevel=0.003, rot=rot)


@model("water pistol")
def water_pistol():
    # seen side-on: nozzle to -X
    orange, yellow, green = "#fb8c00", "#fdd835", "#43a047"
    box((0.19, 0.04, 0.055), (0, 0, 0.14), orange, bevel=0.01)
    cyl(0.014, 0.06, (-0.115, 0, 0.145), orange, axis="x")
    cyl(0.018, 0.022, (-0.152, 0, 0.145), green, axis="x")
    cyl(0.032, 0.14, (-0.005, 0, 0.198), yellow, axis="x", bevel=0.014)
    for x in (-0.045, 0.035):
        box((0.02, 0.025, 0.02), (x, 0, 0.165), orange)
    box((0.035, 0.035, 0.06), (0.095, 0, 0.175), orange, bevel=0.008)
    cyl(0.012, 0.012, (0.095, 0, 0.208), green)
    extrude([(0.04, 0.125), (0.095, 0.125), (0.125, 0.025), (0.075, 0.015)], 0.036, orange, bevel=0.007)
    tube([(-0.005, 0, 0.115), (-0.002, 0, 0.078), (0.03, 0, 0.07), (0.07, 0, 0.078)], 0.006, orange)
    tube([(0.028, 0, 0.116), (0.02, 0, 0.09)], 0.006, green)
    for i in range(3):
        box((0.035, 0.038, 0.006), (0.085 + i * 0.006, 0, 0.082 - i * 0.02), "#e65100")


@model("yo-yo")
def yoyo():
    for s in (-1, 1):
        cyl(0.03, 0.016, (0, s * 0.012, 0.03), "#d50a2c", axis="y", sides=28, bevel=0.006)
        cyl(0.019, 0.003, (0, s * 0.0205, 0.03), "#ff5f5f", axis="y", sides=24)
        torus(0.021, 0.0015, (0, s * 0.0205, 0.03), "#ffffff", axis="y")
    cyl(0.008, 0.012, (0, 0, 0.03), "#eeeeee", axis="y")
    pts = [
        (0, 0, 0.022),
        (0.018, 0, 0.012),
        (0.035, 0, 0.003),
        (0.055, -0.008, 0.002),
        (0.064, -0.024, 0.002),
        (0.05, -0.036, 0.002),
        (0.02, -0.034, 0.002),
        (-0.01, -0.038, 0.002),
    ]
    tube(pts, 0.0017, "#bcaaa4", sides=6)
    torus(0.008, 0.0017, (-0.018, -0.038, 0.002), "#bcaaa4")


@model("balloon")
def balloon():
    red = "#f44336"
    lathe(
        [
            (0, 0.2),
            (0.012, 0.205),
            (0.05, 0.235),
            (0.1, 0.29),
            (0.125, 0.355),
            (0.118, 0.42),
            (0.085, 0.47),
            (0.045, 0.492),
            (0, 0.5),
        ],
        red,
        sides=24,
    )
    lathe([(0, 0.185), (0.018, 0.185), (0.006, 0.203), (0, 0.203)], red)
    ball(0.02, (-0.055, -0.1, 0.42), "#ffcdd2", scale=(0.8, 0.35, 1.4))
    tube(
        [(0, 0, 0.187), (0.018, 0, 0.15), (-0.012, 0, 0.1), (0.018, 0, 0.05), (0.0, 0, 0.0)], 0.0035, "#64b5f6", sides=6
    )


@model("carp streamer")
def carp_streamer():
    cyl(0.018, 1.5, (-0.4, 0, 0.75), "#fbc02d")
    ball(0.04, (-0.4, 0, 1.52), "#f9a825")

    def carp(z, c, fin, k):
        x0 = -0.3
        # open-mouthed tapering sock flying towards +X
        xs = [0, 0.08, 0.25, 0.45, 0.58, 0.66]
        rs = [0.1, 0.125, 0.12, 0.085, 0.045, 0.04]
        tube([(x0 + x * k, 0, z) for x in xs], [r * k for r in rs], c, sides=14)
        torus(0.1 * k, 0.014 * k, (x0, 0, z), "#eeeeee", axis="x")
        disc_r = 0.082 * k
        cyl(disc_r, 0.006, (x0 - 0.001, 0, z), "#455a64", axis="x")
        rod((-0.4, 0, z), (x0, 0, z + 0.1 * k), 0.004, "#b0bec5")
        rod((-0.4, 0, z), (x0, 0, z - 0.1 * k), 0.004, "#b0bec5")
        for s in (-1, 1):
            ball(0.04 * k, (x0 + 0.09 * k, s * 0.112 * k, z + 0.035 * k), "#ffffff", scale=(1, 0.4, 1))
            ball(0.022 * k, (x0 + 0.085 * k, s * 0.127 * k, z + 0.035 * k), "#212121", scale=(1, 0.4, 1))
            for px, pz in [(0.19, 0.03), (0.19, -0.045), (0.27, -0.005), (0.35, 0.03), (0.35, -0.04)]:
                ball(0.028 * k, (x0 + px * k, s * 0.112 * k, z + pz * k), fin, scale=(1, 0.35, 1))
        extrude(
            [(x0 + 0.62 * k, z), (x0 + 0.8 * k, z + 0.11 * k), (x0 + 0.74 * k, z), (x0 + 0.8 * k, z - 0.11 * k)],
            0.02,
            c,
        )

    carp(1.3, "#0277bd", "#4fc3f7", 1.0)
    carp(0.95, "#f4642a", "#ffca28", 0.85)


@model("coffin")
def coffin():
    def hexa(w):  # outline in xy, head at -Y
        return [
            (-0.2 * w, -1.0),
            (0.2 * w, -1.0),
            (0.36 * w, -0.48),
            (0.22 * w, 0.95),
            (-0.22 * w, 0.95),
            (-0.36 * w, -0.48),
        ]

    extrude(hexa(1.0), 0.36, "#8d4f3a", at=(0, 0, 0.18), plane="xy", bevel=0.012)
    extrude([(x * 1.07, y * 1.02) for x, y in hexa(1.0)], 0.05, "#6d3829", at=(0, -0.0, 0.37), plane="xy", bevel=0.012)
    extrude([(x * 0.82, y * 0.92) for x, y in hexa(1.0)], 0.07, "#b9735a", at=(0, -0.0, 0.42), plane="xy", bevel=0.025)
    for s in (-1, 1):
        a, b = Vector((s * 0.36, -0.48, 0.2)), Vector((s * 0.22, 0.95, 0.2))
        n = Vector((s * 1.43, 0.14, 0)).normalized() * 0.04
        p, q = a.lerp(b, 0.15), a.lerp(b, 0.75)
        tube([p, p + n, q + n, q], 0.018, "#fbc02d", metal=0.4)
    box((0.04, 0.55, 0.015), (0, -0.15, 0.458), "#fbc02d")
    box((0.25, 0.04, 0.015), (0, -0.3, 0.459), "#fbc02d")


@model("confetti ball")
def confetti_ball():
    # kusudama: the ball split open, streamers and paper falling out
    gold = "#fbc02d"
    for s in (-1, 1):
        prof = [
            (0, 0),
            (0.07, 0.004),
            (0.11, 0.03),
            (0.125, 0.07),
            (0.115, 0.075),
            (0.1, 0.04),
            (0.06, 0.018),
            (0, 0.014),
        ]
        # dome with its opening turned down and outwards
        lathe(prof, gold, at=(s * 0.14, 0, 0.5), rot=(180, -s * 38, 0))
        rod((s * 0.14, 0, 0.5), (0, 0, 0.6), 0.004, "#8d6e63")
    ball(0.02, (0, 0, 0.6), "#e53935")
    cols = ["#e53935", "#29b6f6", "#f48fb1", "#e53935", "#29b6f6"]
    starts = [(-0.14, 0.47), (-0.11, 0.47), (0.0, 0.59), (0.11, 0.47), (0.14, 0.47)]
    ends = [-0.19, -0.1, 0.0, 0.09, 0.2]
    for k, ((x, z), e, c) in enumerate(zip(starts, ends, cols, strict=False)):
        y = (k % 3 - 1) * 0.03
        pts = []
        for i in range(13):
            t = i / 12
            pts.append(
                (
                    x + (e - x) * t + 0.028 * math.sin(t * math.pi * 3.5) * min(1, t * 3),
                    y * min(1, t * 3),
                    z - (z - 0.01) * t,
                )
            )
        tube(pts, 0.012, c, sides=6)
    rnd = random.Random(3)
    for _ in range(26):
        x, z = rnd.uniform(-0.24, 0.24), rnd.uniform(0.02, 0.4)
        box(
            (0.024, 0.006, 0.024),
            (x, rnd.uniform(-0.07, 0.07), z),
            rnd.choice(["#e53935", "#fb8c00", "#29b6f6", "#fdd835", "#66bb6a"]),
            rot=(rnd.uniform(-40, 40), rnd.uniform(0, 90), rnd.uniform(-40, 40)),
        )


@model("diya lamp")
def diya():
    lathe(
        [(0, 0), (0.025, 0), (0.05, 0.012), (0.066, 0.034), (0.062, 0.039), (0.054, 0.033), (0.035, 0.022), (0, 0.02)],
        "#a0401c",
        sides=28,
    )
    torus(0.062, 0.005, (0, 0, 0.037), "#ef8f1f", sides=28)
    for i in range(14):
        a = 2 * math.pi * i / 14
        ball(0.005, (0.06 * math.cos(a), 0.06 * math.sin(a), 0.027), "#fdd835" if i % 2 else "#43a047", sides=8)
    cyl(0.052, 0.003, (0, 0, 0.028), "#e8a321", sides=24)
    rod((0.01, 0, 0.028), (0.052, 0, 0.042), 0.004, "#f5f5f5")
    lathe(
        [(0, 0.038), (0.012, 0.048), (0.017, 0.062), (0.012, 0.08), (0.005, 0.096), (0, 0.112)],
        "#ffb300",
        at=(0.052, 0, 0),
    )
    for s in (-1, 1):
        ball(0.008, (0.052, s * 0.012, 0.059), "#fff176", scale=(0.8, 0.6, 1.5))


@model("firecracker")
def firecracker():
    a, b = Vector((-0.06, 0, 0.022)), Vector((0.04, 0, 0.14))
    d = (b - a).normalized()
    rod(a, b, 0.022, "#f4211a", sides=18)
    for t in (0.06, 0.92):
        rod(a.lerp(b, t), a.lerp(b, t + 0.07), 0.0235, "#fbc02d", sides=18)
    rod(b, b + d * 0.004, 0.015, "#8d6e63")
    end = b + d * 0.03 + Vector((0.02, 0, 0.004))
    tube([b, b + d * 0.025, end], 0.0035, "#6d4c41", sides=6)
    for r, inner, c, dep in [(0.036, 0.013, "#ff9800", 0.007), (0.022, 0.009, "#fdd835", 0.012)]:
        extrude([(end.x + u, end.z + v) for u, v in star_outline(8, r, inner)], dep, c)


@model("fireworks")
def fireworks():
    def burst(c, r, cols, n, seed):
        c = Vector(c)
        ball(r * 0.13, tuple(c), "#ffffff", sides=10)
        for i in range(n):
            a = 2 * math.pi * i / n
            ln = r * (1.0 if i % 2 == 0 else 0.68)
            y = 0.22 * r * math.sin(i * 2.4 + seed)
            d = Vector((math.cos(a), y / r, math.sin(a)))
            col = cols[i % len(cols)]
            tube(
                [c, c + d * ln * 0.55 + Vector((0, 0, 0)), c + d * ln + Vector((0, 0, -0.07 * r))],
                [r * 0.012, r * 0.028, r * 0.02],
                col,
                sides=5,
            )
            ball(r * 0.055, tuple(c + d * ln + Vector((0, 0, -0.07 * r))), col, sides=8)

    burst((0, 0, 0.5), 0.3, ["#ff4081", "#ffca28"], 20, 0)
    burst((-0.3, 0.02, 0.22), 0.18, ["#29b6f6", "#7e57c2"], 14, 1)
    burst((0.31, -0.02, 0.24), 0.17, ["#ff7043", "#66bb6a"], 14, 2)


@model("hamsa")
def hamsa():
    blue = "#1e4fd8"
    extrude(
        [
            (-0.038, 0.012),
            (-0.02, 0.0),
            (0.02, 0.0),
            (0.038, 0.012),
            (0.048, 0.05),
            (0.045, 0.082),
            (-0.045, 0.082),
            (-0.048, 0.05),
        ],
        0.012,
        blue,
        bevel=0.003,
    )
    for x, top in [(-0.028, 0.128), (0, 0.142), (0.028, 0.128)]:
        extrude(
            [(x - 0.0136, 0.07), (x + 0.0136, 0.07)]
            + [
                (x + 0.0136 * math.cos(math.radians(a)), top - 0.0136 + 0.0136 * math.sin(math.radians(a)))
                for a in range(0, 181, 20)
            ],
            0.012,
            blue,
            bevel=0.003,
        )
    for s in (-1, 1):
        pts = [
            (0.03, 0.025),
            (0.05, 0.035),
            (0.062, 0.06),
            (0.072, 0.096),
            (0.062, 0.097),
            (0.048, 0.09),
            (0.041, 0.078),
            (0.03, 0.06),
        ]
        o = [(s * x, z) for x, z in pts]
        extrude(o if s > 0 else o[::-1], 0.012, blue, bevel=0.003)
    eye = [
        (-0.03, 0.045),
        (-0.016, 0.058),
        (0, 0.063),
        (0.016, 0.058),
        (0.03, 0.045),
        (0.016, 0.032),
        (0, 0.027),
        (-0.016, 0.032),
    ]
    extrude(eye, 0.004, "#ffffff", at=(0, -0.007, 0))
    disc(0, 0.045, 0.014, -0.01, "#29b6f6")
    disc(0, 0.045, 0.007, -0.012, "#101828")
    disc(-0.004, 0.05, 0.003, -0.0135, "#ffffff")


@model("jack-o-lantern")
def jack():
    R = 0.15

    ball(R, (0, 0, 0.125), "#ef6c00", scale=(0.9, 0.93, 0.83), sides=24)
    for i in range(10):
        a = 2 * math.pi * i / 10 + math.pi / 10
        ball(R, (0.045 * math.cos(a), 0.045 * math.sin(a), 0.125), "#fb8c00", scale=(0.72, 0.72, 0.84), sides=16)
    tube([(0, 0, 0.24), (0.0, 0, 0.29), (-0.025, 0, 0.315)], [0.024, 0.017, 0.015], "#4c7a2a", sides=8)

    def patch(tris):
        # glowing cut-outs following the pumpkin's front: cast rays from the front onto what is built
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()

        def front(x, z):
            hit, where, *_ = bpy.context.scene.ray_cast(dg, Vector((x, -1, z)), Vector((0, 1, 0)))
            return where.y if hit else -0.1

        shells = []
        for tri in tris:
            n = 8
            A, B, C = (Vector(p) for p in tri)
            grid = {}
            verts, faces = [], []
            for i in range(n + 1):
                for j in range(n + 1 - i):
                    p = A + (B - A) * (i / n) + (C - A) * (j / n)
                    grid[i, j] = len(verts)
                    verts.append((p.x, front(p.x, p.y) - 0.004, p.y))
            for i in range(n):
                for j in range(n - i):
                    faces.append((grid[i, j], grid[i + 1, j], grid[i, j + 1]))
                    if j < n - i - 1:
                        faces.append((grid[i + 1, j], grid[i + 1, j + 1], grid[i, j + 1]))
            shells.append((verts, faces))
        # built after all the rays, so no patch is cast onto another
        for verts, faces in shells:
            n = len(verts)
            back = [(x, y + 0.012, z) for x, y, z in verts]
            edges = {}
            for f in faces:
                for i in range(3):
                    e = (f[i], f[(i + 1) % 3])
                    if (e[1], e[0]) in edges:
                        del edges[(e[1], e[0])]
                    else:
                        edges[e] = True
            sides = [(b, a, a + n, b + n) for a, b in edges]
            mesh(verts + back, faces + [tuple(i + n for i in reversed(f)) for f in faces] + sides, "#ffee58")

    tris = [
        [(-0.085, 0.14), (-0.025, 0.14), (-0.055, 0.19)],
        [(0.025, 0.14), (0.085, 0.14), (0.055, 0.19)],
        [(-0.016, 0.11), (0.016, 0.11), (0, 0.138)],
    ]
    xs = [-0.095, -0.062, -0.032, 0, 0.032, 0.062, 0.095]
    top = [0.105, 0.083, 0.094, 0.08, 0.094, 0.083, 0.105]
    bot = [0.103, 0.058, 0.045, 0.05, 0.045, 0.058, 0.103]
    for i in range(6):
        a, b = (xs[i], top[i]), (xs[i + 1], top[i + 1])
        c, d = (xs[i + 1], bot[i + 1]), (xs[i], bot[i])
        tris += [[a, b, c], [a, c, d]]
    patch([[(u * 0.88, v + 0.016) for u, v in t] for t in tris])


@model("mirror ball")
def mirror_ball():
    R, cz = 0.15, 0.16
    ball(R * 0.97, (0, 0, cz), "#3949ab", sides=24)
    rnd = random.Random(1)
    cols = ["#b3e5fc", "#e1f5fe", "#7986cb", "#4fc3f7", "#b39ddb", "#ffffff", "#90caf9"]
    groups = {c: ([], []) for c in cols}
    rows = 14
    for i in range(rows):
        t0, t1 = math.pi * i / rows - math.pi / 2 + 0.012, math.pi * (i + 1) / rows - math.pi / 2 - 0.012
        n = max(6, int(28 * math.cos((t0 + t1) / 2)))
        for k in range(n):
            p0, p1 = 2 * math.pi * k / n + 0.015, 2 * math.pi * (k + 1) / n - 0.015
            v, f = groups[rnd.choice(cols)]
            base = len(v)
            for t, p in ((t0, p0), (t0, p1), (t1, p1), (t1, p0)):
                v.append((R * math.cos(t) * math.cos(p), R * math.cos(t) * math.sin(p), cz + R * math.sin(t)))
            f.append((base, base + 1, base + 2, base + 3))
    for c, (v, f) in groups.items():
        mesh(v, f, c, metal=0.35)
    # hung on a chain from a ceiling plate, so it is a disco ball and not a tree bauble
    cyl(0.03, 0.025, (0, 0, cz + R + 0.008), "#9e9e9e")
    for i in range(5):
        torus(0.017, 0.0045, (0, 0, cz + R + 0.033 + i * 0.026), "#9e9e9e", axis="y" if i % 2 == 0 else "x")
    cyl(0.055, 0.018, (0, 0, cz + R + 0.156), "#757575")
    for x, z, r in [(-0.06, 0.2, 0.04), (0.07, 0.11, 0.025)]:
        y = -math.sqrt(R * R - x * x - (z - cz) ** 2) - 0.003
        extrude([(x + a, z + b) for a, b in star_outline(4, r, r * 0.18)], 0.004, "#ffffff", at=(0, y, 0))


@model("moon viewing ceremony")
def moon_viewing():
    wood, dough = "#8d5a3b", "#f4efe2"
    box((0.62, 0.3, 0.025), (0, 0, 0.0125), "#283593", bevel=0.005)
    # offering stand with a pyramid of dumplings
    cyl(0.04, 0.1, (0.08, -0.04, 0.07), wood, sides=4, rot=(0, 0, 45))
    box((0.17, 0.14, 0.022), (0.08, -0.04, 0.128), wood, bevel=0.003)
    r = 0.025
    z = 0.139 + r * 0.9
    for n in (3, 2, 1):
        for i in range(n):
            for j in range(n):
                ball(r, (0.08 + (i - (n - 1) / 2) * r * 1.85, -0.04 + (j - (n - 1) / 2) * r * 1.85, z), dough, sides=12)
        z += r * 1.45
    # full moon on a post behind
    rod((-0.07, 0.09, 0.02), (-0.07, 0.09, 0.22), 0.01, "#3949ab")
    ball(0.15, (-0.07, 0.09, 0.33), "#ffe866", scale=(1, 0.3, 1), sides=28)
    for x, zz, rr in [(-0.11, 0.36, 0.03), (-0.04, 0.29, 0.02), (-0.02, 0.39, 0.015)]:
        ball(rr, (x, 0.052, zz), "#f4d03f", scale=(1, 0.3, 1))
    # vase of pampas grass
    lathe(
        [(0, 0.02), (0.033, 0.02), (0.042, 0.06), (0.022, 0.11), (0.028, 0.125), (0, 0.125)],
        "#546e7a",
        at=(-0.22, -0.02, 0),
    )
    for dx, top in [(-0.08, 0.34), (-0.035, 0.42), (0.015, 0.37), (0.055, 0.3)]:
        a = Vector((-0.22, -0.02, 0.11))
        b = Vector((-0.22 + dx * 0.5, -0.03, (top + 0.11) / 2 + 0.03))
        c = Vector((-0.22 + dx, -0.04, top))
        tube([a, b, c], 0.004, "#8a9a3b", sides=6)
        tube(
            [c, c + Vector((dx * 0.3, 0, 0.035)), c + Vector((dx * 0.8, 0, 0.04))],
            [0.008, 0.017, 0.003],
            "#d9c49a",
            sides=8,
        )


@model("party popper")
def party_popper():
    tip, mouth = Vector((-0.1, 0, 0.012)), Vector((0.0, 0, 0.12))
    d = (mouth - tip).normalized()
    for i in range(7):
        t0, t1 = i / 7, (i + 1) / 7
        rod_r = [0.006 + 0.052 * t0, 0.006 + 0.052 * t1]
        tube([tip.lerp(mouth, t0), tip.lerp(mouth, t1)], rod_r, "#fbc02d" if i % 2 == 0 else "#ef6c00", sides=18)
    tube([mouth - d * 0.004, mouth + d * 0.003], 0.05, "#6d4c41", sides=18)
    side = Vector((d.z, 0, -d.x))
    for k, (spread, ln, c) in enumerate(
        [
            (-0.8, 0.17, "#e53935"),
            (-0.3, 0.22, "#f48fb1"),
            (0.25, 0.19, "#29b6f6"),
            (0.85, 0.16, "#e53935"),
            (0.0, 0.13, "#66bb6a"),
        ]
    ):
        dirn = (d + side * spread).normalized()
        perp = Vector((dirn.z, 0, -dirn.x))
        y = (k % 3 - 1) * 0.035
        pts = [mouth - d * 0.015]
        for i in range(1, 15):
            t = i / 14
            pts.append(mouth + dirn * ln * t + perp * 0.022 * math.sin(t * math.pi * 3) + Vector((0, y * t, 0)))
        tube(pts, 0.0075, c, sides=6)
    rnd = random.Random(5)
    cols = ["#e53935", "#fb8c00", "#29b6f6", "#fdd835", "#ab47bc"]
    for i in range(20):
        p = mouth + Vector((rnd.uniform(-0.11, 0.2), rnd.uniform(-0.06, 0.06), rnd.uniform(0.0, 0.2)))
        box(
            (0.017, 0.004, 0.017),
            tuple(p),
            cols[i % 5],
            rot=(rnd.uniform(-40, 40), rnd.uniform(0, 90), rnd.uniform(-40, 40)),
        )


@model("performing arts")
def performing_arts():
    def theatre_mask(cx, cz, y, colour, happy):
        R = 0.085

        def front(x, z):
            q = max(0.05, 1 - (x / R) ** 2 - (z / (R * 1.2)) ** 2)
            return y - 0.05 * math.sqrt(q)

        outline = [
            (-0.082, 0.075),
            (-0.04, 0.09),
            (0, 0.086),
            (0.04, 0.09),
            (0.082, 0.075),
            (0.08, 0.0),
            (0.06, -0.055),
            (0.03, -0.09),
            (0, -0.1),
            (-0.03, -0.09),
            (-0.06, -0.055),
            (-0.08, 0.0),
        ]
        rings = [1.0, 0.75, 0.45, 0.001]
        n = len(outline)
        verts = [(cx + u * k, front(u * k, v * k), cz + v * k) for k in rings for u, v in outline]
        faces = [
            (i * n + j, i * n + (j + 1) % n, (i + 1) * n + (j + 1) % n, (i + 1) * n + j)
            for i in range(len(rings) - 1)
            for j in range(n)
        ]
        faces += [tuple((len(rings) - 1) * n + j for j in range(n))]
        back = len(verts)
        verts += [(cx + u, front(u, v) + 0.015, cz + v) for u, v in outline]
        faces += [(j, back + j, back + (j + 1) % n, (j + 1) % n) for j in range(n)]
        faces += [tuple(back + j for j in reversed(range(n)))]
        mesh(verts, faces, colour)

        def stroke(pts, r, c="#263238"):
            tube([(cx + u, front(u, v) - 0.003, cz + v) for u, v in pts], r, c, sides=6)

        for s in (-1, 1):
            if happy:
                stroke([(s * 0.052, 0.022), (s * 0.033, 0.042), (s * 0.014, 0.022)], 0.008)
            else:
                stroke([(s * 0.052, 0.022), (s * 0.033, 0.03), (s * 0.014, 0.022)], 0.008)
                stroke([(s * 0.055, 0.045), (s * 0.012, 0.062)], 0.005)
        if happy:
            stroke(
                [
                    (-0.045, -0.022),
                    (-0.025, -0.052),
                    (0, -0.062),
                    (0.025, -0.052),
                    (0.045, -0.022),
                    (0, -0.032),
                    (-0.045, -0.022),
                ],
                0.008,
            )
        else:
            stroke([(-0.04, -0.06), (-0.022, -0.035), (0, -0.028), (0.022, -0.035), (0.04, -0.06)], 0.009)

    theatre_mask(-0.078, 0.162, 0.0, "#039be5", True)
    theatre_mask(0.066, 0.1, -0.035, "#fbc02d", False)
    tube([(0.138, -0.035, 0.155), (0.168, -0.035, 0.185), (0.15, -0.035, 0.22)], 0.007, "#e53935")


@model("pine decoration")
def pine_decoration():
    # kadomatsu: three cut bamboo stems, pine sprigs, straw-wrapped tub
    lathe([(0, 0), (0.13, 0), (0.14, 0.02), (0.13, 0.13), (0, 0.13)], "#d9b26a", sides=24)
    for z, c in [(0.035, "#8d5a3b"), (0.065, "#8d5a3b"), (0.11, "#c62828")]:
        torus(0.137 if z < 0.1 else 0.132, 0.008, (0, 0, z), c)
    for x, y, h, r in [(0.0, 0.015, 0.55, 0.036), (-0.065, -0.02, 0.43, 0.033), (0.065, -0.025, 0.34, 0.033)]:
        cyl(r, h - 0.1, (x, y, 0.1 + (h - 0.1) / 2), "#8fae3e")
        for zz in (0.22, h - 0.09):
            torus(r, 0.005, (x, y, zz), "#6b8a2a", sides=16)
        # slanted cut showing the pale inside
        v, n = [], 16
        for i in range(n):
            a = 2 * math.pi * i / n
            v.append((x + r * math.cos(a), y + r * math.sin(a), h))
        for i in range(n):
            a = 2 * math.pi * i / n
            v.append((x + r * math.cos(a), y + r * math.sin(a), h + 0.045 - math.sin(a) * 0.04))
        mesh(v, [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)], "#8fae3e")
        mesh(v[n:], [tuple(range(n))], "#ead9a0")
    for i in range(22):
        a = 2 * math.pi * i / 22
        lift = 0.07 if i % 2 else 0.02
        base = Vector((0.06 * math.cos(a), 0.06 * math.sin(a), 0.125))
        end = Vector((0.18 * math.cos(a), 0.17 * math.sin(a), 0.13 + lift))
        tube(
            [base, base.lerp(end, 0.55) + Vector((0, 0, 0.02)), end],
            [0.02, 0.03, 0.002],
            "#2e7d32" if i % 2 else "#1b5e20",
            sides=6,
        )


@model("piñata")
def pinata():
    c = Vector((0, 0, 0.42))
    ball(0.15, tuple(c), "#1e88e5", scale=(1, 0.85, 1))
    for i, col in enumerate(["#f48fb1", "#fdd835", "#f48fb1"]):
        torus(0.085 + 0.028 * i, 0.02, (0, -0.125 + 0.035 * i, 0.42), col, axis="y")
    ball(0.045, (0, -0.135, 0.42), "#29b6f6")
    cols = ["#fdd835", "#e53935", "#8e24aa", "#43a047", "#fb8c00", "#1e88e5", "#ec407a"]
    for i, col in enumerate(cols):
        a = math.pi / 2 + 2 * math.pi * i / 7
        d = Vector((math.cos(a), 0, math.sin(a)))
        cyl_from, cyl_to = c + d * 0.11, c + d * 0.34
        tube([cyl_from, cyl_to], [0.075, 0.004], col, sides=14)
        ribbon = "#f48fb1" if i % 2 else "#4dd0e1"
        for s in (-1, 0, 1):
            side = Vector((-d.z, 0, d.x)) * s * 0.025
            tube(
                [cyl_to - d * 0.01, cyl_to + d * 0.025 + side, cyl_to + d * 0.05 + side * 1.2 + Vector((0, 0, -0.025))],
                0.006,
                ribbon if s else col,
                sides=5,
            )
    rod((0, 0, 0.75), (0, 0, 0.92), 0.004, "#9e9e9e")


@model("prayer beads")
def prayer_beads():
    bead = "#c4513a"
    n, R, r = 34, 0.11, 0.0105
    for i in range(n):
        a = -math.pi / 2 + 2 * math.pi * i / n
        x, y = R * math.cos(a), R * math.sin(a) * 0.85
        ball(r if i else r * 1.6, (x, y, r), bead, sides=12)
    torus_pts = [(R * math.cos(2 * math.pi * i / 68), R * math.sin(2 * math.pi * i / 68) * 0.85, r) for i in range(68)]
    tube(torus_pts, 0.002, "#6d4c41", closed=True, sides=5)
    y0 = -R * 0.85
    ball(0.009, (0, y0 - 0.024, r), "#e0a526")
    rod((0, y0, r), (0, y0 - 0.03, r), 0.003, "#e0a526")
    for k in range(-4, 5):
        tube(
            [(0, y0 - 0.028, r), (k * 0.004, y0 - 0.05, 0.008), (k * 0.008, y0 - 0.085, 0.003)],
            0.0028,
            "#fbc02d",
            sides=5,
        )


@model("present")
def present():
    paper, ribbon = "#f4737a", "#ffd54f"
    box((0.22, 0.22, 0.2), (0, 0, 0.1), paper, bevel=0.005)
    box((0.24, 0.24, 0.05), (0, 0, 0.21), "#ef5f68", bevel=0.006)
    for w, d in [(0.04, 0.224), (0.224, 0.04)]:
        box((w, d, 0.2), (0, 0, 0.1), ribbon)
    for w, d in [(0.04, 0.244), (0.244, 0.04)]:
        box((w, d, 0.054), (0, 0, 0.211), ribbon)
    for s in (-1, 1):
        loop = [(0, 0, 0.24), (s * 0.05, 0, 0.295), (s * 0.095, 0, 0.285), (s * 0.09, 0, 0.25), (s * 0.04, 0, 0.238)]
        tube(loop, 0.012, ribbon, closed=True)
        tube([(0, 0, 0.244), (s * 0.05, -0.075, 0.242)], 0.01, ribbon)
    ball(0.022, (0, 0, 0.247), "#ffb300")
    random.Random(2)
    for x in (-0.078, -0.045, 0.045, 0.078):
        for z in (0.035, 0.09, 0.145):
            zz = z + (0.022 if abs(x) < 0.06 else 0)
            for y in (-0.111, 0.111):
                ball(0.008, (x, y, zz), "#ffffff", scale=(1, 0.3, 1), sides=8)
            for xx in (-0.111, 0.111):
                ball(0.008, (xx, x, zz), "#ffffff", scale=(0.3, 1, 1), sides=8)


@model("red envelope")
def red_envelope():
    red, gold = "#e8170c", "#ffc62e"
    box((0.09, 0.006, 0.165), (0, 0, 0.0825), red, bevel=0.0015)
    extrude(
        [(-0.045, 0.165), (0.045, 0.165), (0.043, 0.147), (0.02, 0.134), (-0.02, 0.134), (-0.043, 0.147)],
        0.003,
        "#b71008",
        at=(0, -0.0035, 0),
    )
    disc(0, 0.078, 0.031, -0.0035, gold, n=32)
    disc(0, 0.078, 0.027, -0.0045, red, n=32)
    text("福", 0.038, 0.003, (0, -0.0065, 0.078), gold)
    for z in (0.008, 0.124):
        box((0.074, 0.002, 0.003), (0, -0.0035, z), gold)
    for x in (-0.037, 0.037):
        box((0.003, 0.002, 0.119), (x, -0.0035, 0.0665), gold)
