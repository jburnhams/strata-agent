"""Actions: one posed figure caught mid-action, with at most one essential prop."""

import math

import bpy
from kit import arc, ball, box, cyl, extrude, lathe, mesh, model, rod, text, torus, tube
from mathutils import Matrix, Vector

SKIN, SKIN2, SKIN3 = "#f1c29c", "#c98e62", "#8d5a3b"
HAIR, DARK, WHITE = "#5a3a22", "#2b2220", "#ffffff"
RED, BLUE, GREEN, YELLOW = "#d9453b", "#3a76c4", "#4a9e57", "#f2c230"
ORANGE, PURPLE, TEAL, PINK = "#e8802c", "#8a5cb0", "#2a9d9a", "#e88aa8"
NAVY, BROWN, TAN, WOOD, GREY, METAL = "#2f4468", "#7a4f30", "#c8a066", "#b07a45", "#8d949c", "#b8bec6"
WATER, MOUTH = "#4fb3e8", "#6e1f25"


def V(p):
    return Vector(p)


def moved(objs, matrix):
    for o in objs:
        o.data.transform(matrix @ o.matrix_basis)
        o.matrix_basis = Matrix()


def since(before):
    return [o for o in bpy.context.scene.collection.objects if o.name not in before]


def names():
    return {o.name for o in bpy.context.scene.collection.objects}


def head(c, skin=SKIN, hair=HAIR, eyes="dot", mouth="smile", brows=None, pitch=0, yaw=0, roll=0, style="short", r=0.17):
    """A big head with a readable face. Positive pitch looks down."""
    before = names()
    ball(r, (0, 0, 0), skin, sides=20)
    if style != "bald":
        ball(r * 1.05, (0, r * 0.17, r * 0.14), hair, scale=(1, 0.94, 0.95), sides=18)
        if style == "long":
            ball(r * 0.85, (0, r * 0.5, -r * 0.45), hair, scale=(1.15, 0.6, 1.15))
        if style == "bun":
            ball(r * 0.45, (0, r * 0.45, r * 0.98), hair)
        if style == "bunches":
            for s in (-1, 1):
                ball(r * 0.42, (s * r * 1.08, r * 0.15, 0), hair)

    def f(x, z, out=0.0):  # a point on the face
        return (x * r, -math.sqrt(max(1 - x * x - z * z, 0.05)) * r - out * r, z * r)

    for s in (-1, 1):
        ex = s * 0.34
        if eyes == "dot":
            ball(r * 0.11, f(ex, 0.05), DARK, scale=(0.9, 0.6, 1.15), sides=10)
        elif eyes == "happy":
            tube(
                [
                    f(ex + 0.16 * math.cos(a), 0.0 + 0.14 * math.sin(a), 0.03)
                    for a in (i * math.pi / 8 for i in range(9))
                ],
                r * 0.045,
                DARK,
                6,
            )
        elif eyes == "shut":
            tube(
                [
                    f(ex + 0.16 * math.cos(a), 0.1 - 0.1 * math.sin(a), 0.03)
                    for a in (i * math.pi / 8 for i in range(9))
                ],
                r * 0.045,
                DARK,
                6,
            )
        elif eyes == "squeeze":
            tube(
                [f(ex + s * 0.16, 0.17, 0.03), f(ex - s * 0.12, 0.06, 0.04), f(ex + s * 0.16, -0.05, 0.03)],
                r * 0.05,
                DARK,
                6,
            )
        if brows == "cross":
            tube([f(s * 0.14, 0.18, 0.06), f(s * 0.52, 0.36, 0.05)], r * 0.065, DARK, 6)
        elif brows == "sad":
            tube([f(s * 0.14, 0.34, 0.05), f(s * 0.52, 0.2, 0.05)], r * 0.055, DARK, 6)
        elif brows == "up":
            tube([f(s * 0.18, 0.34, 0.04), f(s * 0.34, 0.4, 0.05), f(s * 0.5, 0.34, 0.04)], r * 0.045, DARK, 6)
    ball(r * 0.1, f(0, -0.15, 0.02), skin, sides=8)

    def curve(cz, w, h, thick=0.055):
        tube([f(w * (i / 4 - 1), cz + h * (i / 4 - 1) ** 2, 0.035) for i in range(9)], r * thick, MOUTH, 6)

    if mouth == "smile":
        curve(-0.48, 0.3, 0.14)
    elif mouth == "frown":
        curve(-0.36, 0.34, -0.22, 0.07)
    elif mouth == "flat":
        curve(-0.45, 0.2, 0)
    elif mouth == "laugh":
        pts = [
            f(0.42 * math.cos(a), -0.34 + 0.44 * math.sin(a), 0.06)
            for a in (math.pi + i * math.pi / 10 for i in range(11))
        ]
        mesh(pts, [list(range(len(pts)))[::-1]], MOUTH)
        tube([pts[0], pts[-1]], r * 0.05, WHITE, 6)
        tube(pts, r * 0.04, MOUTH, 6)
    elif mouth in ("open", "yawn", "o"):
        w, h = {"open": (0.3, 0.27), "yawn": (0.25, 0.33), "o": (0.13, 0.13)}[mouth]
        ball(r, f(0, -0.45), MOUTH, scale=(w, 0.16, h), sides=14)
    elif mouth == "tongue":
        curve(-0.42, 0.3, 0.1)
        ball(r, f(0, -0.6, 0.12), "#e0607a", scale=(0.17, 0.2, 0.27), sides=10)
    m = (
        Matrix.Translation(V(c))
        @ Matrix.Rotation(math.radians(yaw), 4, "Z")
        @ Matrix.Rotation(math.radians(roll), 4, "Y")
        @ Matrix.Rotation(math.radians(pitch), 4, "X")
    )
    moved(since(before), m)


def limb(a, b, c, r, colour):
    tube([a, b, c], [r * 1.12, r, r * 0.85], colour, 10)
    ball(r * 1.12, a, colour, sides=10)
    ball(r, b, colour, sides=10)


def person(
    shirt=RED,
    trousers=NAVY,
    hip=(0, 0, 0.5),
    chest=(0, 0, 0.8),
    neck=None,
    arms=None,
    legs=None,
    skin=SKIN,
    shoes=DARK,
    toe=(0, -1, 0),
    dress=False,
    **face,
):
    """arms and legs: two (elbow/knee, hand/foot) pairs, the -x one first. Returns the shoulders."""
    hip, chest = V(hip), V(chest)
    up = (chest - hip).normalized()
    top = chest + up * 0.05
    tube([hip, (hip + chest) / 2, top], [0.115, 0.11, 0.12], shirt, 14)
    ball(0.12, top, shirt)
    ball(0.118, hip, trousers)
    if dress:
        tube([hip + up * 0.1, hip - up * 0.14], [0.11, 0.19], shirt, 16)
    arms = arms or [((s * 0.21, 0, 0.66), (s * 0.23, -0.01, 0.5)) for s in (-1, 1)]
    legs = legs or [((s * 0.08, 0, 0.28), (s * 0.09, 0, 0.05)) for s in (-1, 1)]
    shoulders = []
    for s, (elbow, hand) in zip((-1, 1), arms, strict=False):
        sh = chest + V((s * 0.125, 0, 0.02))
        shoulders.append(sh)
        limb(sh, V(elbow), V(hand), 0.042, shirt)
        ball(0.048, hand, skin, sides=10)
    for s, (knee, foot) in zip((-1, 1), legs, strict=False):
        limb(hip + V((s * 0.065, 0, -0.01)), V(knee), V(foot), 0.058, trousers)
        ball(0.065, V(foot) + V(toe) * 0.035, shoes, scale=(1, 1.45, 0.75), sides=12)
    n = V(neck) if neck else top + up * 0.24
    rod(top, n, 0.05, skin)
    head(n, skin, **face)
    return shoulders


def drop(at, r=0.025, colour=WATER, rot=(0, 0, 0)):
    lathe([(0, -r), (r * 0.75, -r * 0.7), (r, 0), (r * 0.65, r * 0.9), (0, r * 2.1)], colour, at, 10, rot)


@model("stand")
def stand():
    person(GREEN, BROWN, mouth="smile")


@model("walk")
def walk():
    person(
        TEAL,
        NAVY,
        hip=(0, 0, 0.5),
        chest=(0, -0.03, 0.8),
        legs=[((-0.08, -0.14, 0.3), (-0.09, -0.24, 0.07)), ((0.08, 0.08, 0.28), (0.09, 0.23, 0.09))],
        arms=[((-0.2, 0.09, 0.66), (-0.21, 0.17, 0.54)), ((0.2, -0.09, 0.66), (0.21, -0.19, 0.56))],
    )


@model("run")
def run():
    person(
        RED,
        NAVY,
        hip=(0, 0.04, 0.52),
        chest=(0, -0.13, 0.78),
        shoes=WHITE,
        mouth="open",
        legs=[((-0.08, -0.25, 0.43), (-0.09, -0.21, 0.16)), ((0.08, 0.21, 0.34), (0.09, 0.46, 0.45))],
        arms=[((-0.22, 0.11, 0.75), (-0.22, 0.02, 0.93)), ((0.22, -0.3, 0.64), (0.2, -0.43, 0.84))],
    )


@model("march")
def march():
    person(
        RED,
        NAVY,
        shoes=DARK,
        mouth="flat",
        style="bald",
        legs=[((-0.09, -0.27, 0.51), (-0.09, -0.27, 0.23)), ((0.09, 0, 0.28), (0.09, 0, 0.05))],
        arms=[((-0.22, 0.05, 0.66), (-0.22, 0.16, 0.54)), ((0.22, -0.2, 0.75), (0.22, -0.42, 0.8))],
    )
    # tall parade hat with plume and gold buttons
    cyl(0.14, 0.24, (0, 0.01, 1.32), DARK, bevel=0.03)
    torus(0.14, 0.016, (0, 0.01, 1.23), YELLOW)
    ball(0.05, (0, -0.02, 1.5), WHITE, scale=(1, 1, 1.7))
    for z in (0.62, 0.71, 0.8):
        ball(0.022, (0, -0.115, z), YELLOW, sides=8)


@model("crouch")
def crouch():
    person(
        ORANGE,
        BLUE,
        hip=(0, 0.1, 0.24),
        chest=(0, -0.04, 0.48),
        eyes="dot",
        mouth="smile",
        legs=[((s * 0.17, -0.17, 0.35), (s * 0.12, -0.02, 0.05)) for s in (-1, 1)],
        arms=[((s * 0.23, -0.14, 0.35), (s * 0.13, -0.28, 0.17)) for s in (-1, 1)],
    )


@model("kneel")
def kneel():
    person(
        PURPLE,
        TEAL,
        hip=(0, 0.02, 0.39),
        chest=(0, 0, 0.69),
        toe=(0, 1, 0),
        style="long",
        legs=[((s * 0.09, -0.02, 0.065), (s * 0.1, 0.3, 0.05)) for s in (-1, 1)],
        arms=[((s * 0.18, -0.09, 0.56), (s * 0.025, -0.2, 0.66)) for s in (-1, 1)],
    )
    box((0.42, 0.62, 0.04), (0, 0.08, -0.005), RED, bevel=0.015)


@model("crawl")
def crawl():
    person(
        YELLOW,
        YELLOW,
        hip=(0, 0.2, 0.34),
        chest=(0, -0.13, 0.37),
        neck=(0, -0.34, 0.53),
        shoes=SKIN,
        toe=(0, 1, 0),
        style="bald",
        mouth="smile",
        legs=[((-0.11, 0.11, 0.07), (-0.11, 0.42, 0.06)), ((0.11, 0.24, 0.07), (0.12, 0.52, 0.11))],
        arms=[((-0.17, -0.2, 0.21), (-0.17, -0.3, 0.05)), ((0.17, -0.08, 0.21), (0.17, -0.11, 0.05))],
    )
    tube(arc((0, -0.34, 0.73), 0.04, -90, 180, "yz"), 0.012, HAIR, 6)


@model("laugh")
def laugh():
    person(
        YELLOW,
        BLUE,
        chest=(0, 0.05, 0.8),
        eyes="happy",
        mouth="laugh",
        pitch=-12,
        style="bunches",
        arms=[((s * 0.27, -0.02, 0.64), (s * 0.07, -0.13, 0.62)) for s in (-1, 1)],
    )


@model("cry")
def cry():
    person(
        BLUE,
        GREY,
        eyes="squeeze",
        mouth="open",
        brows="sad",
        pitch=6,
        arms=[((s * 0.27, -0.14, 0.82), (s * 0.16, -0.2, 0.98)) for s in (-1, 1)],
    )
    for s in (-1, 1):
        for x, z, r in ((0.09, 0.99, 0.028), (0.12, 0.92, 0.034), (0.16, 0.85, 0.03)):
            drop((s * x, -0.185, z), r)
        tube(
            [(s * 0.06, -0.16, 1.06), (s * 0.09, -0.18, 0.99), (s * 0.12, -0.185, 0.92), (s * 0.16, -0.185, 0.85)],
            0.014,
            WATER,
            6,
        )
    ball(0.3, (0, -0.02, 0.0), WATER, scale=(1, 0.85, 0.04))


@model("frown")
def frown():
    person(
        PURPLE,
        DARK,
        mouth="frown",
        brows="cross",
        pitch=4,
        arms=[((-0.21, -0.1, 0.66), (0.1, -0.17, 0.72)), ((0.21, -0.1, 0.66), (-0.1, -0.19, 0.68))],
    )


@model("shout")
def shout():
    person(
        ORANGE,
        NAVY,
        chest=(0, -0.05, 0.79),
        mouth="open",
        brows="up",
        pitch=-8,
        arms=[((s * 0.28, -0.14, 0.82), (s * 0.13, -0.24, 0.98)) for s in (-1, 1)],
    )
    for s in (-1, 1):  # hands cupped round the mouth
        ball(0.075, (s * 0.135, -0.22, 0.99), SKIN, scale=(0.35, 0.9, 1.1), rot=(0, 0, s * 25))


@model("yawn")
def yawn():
    person(
        "#8fc3e8",
        "#8fc3e8",
        chest=(0, 0.03, 0.8),
        eyes="shut",
        mouth="yawn",
        pitch=-10,
        shoes=PINK,
        arms=[((-0.31, 0, 0.99), (-0.34, -0.02, 1.27)), ((0.2, -0.14, 0.79), (0.04, -0.22, 0.96))],
    )


@model("cough")
def cough():
    person(
        GREEN,
        GREY,
        chest=(0, -0.1, 0.78),
        eyes="squeeze",
        mouth="o",
        pitch=14,
        brows="sad",
        arms=[((-0.24, -0.23, 0.77), (-0.035, -0.33, 0.93)), ((0.19, -0.1, 0.65), (0.05, -0.2, 0.68))],
    )
    torus(0.11, 0.035, (0, -0.075, 0.87), RED)
    for x, y, z in ((-0.09, -0.4, 0.92), (-0.15, -0.46, 0.96), (-0.17, -0.45, 0.87)):
        ball(0.028, (x, y, z), "#dfe8ee", sides=8)


@model("sneeze")
def sneeze():
    person(
        TEAL,
        BROWN,
        chest=(0, -0.11, 0.77),
        eyes="squeeze",
        mouth="open",
        pitch=18,
        arms=[((-0.3, -0.02, 0.7), (-0.33, 0.1, 0.83)), ((0.25, -0.2, 0.69), (0.19, -0.33, 0.76))],
    )
    box((0.13, 0.03, 0.13), (0.19, -0.35, 0.79), WHITE, bevel=0.012, rot=(15, 20, 0))
    for x, y, z, r in (
        (0, -0.45, 0.91, 0.03),
        (-0.08, -0.53, 0.88, 0.035),
        (0.07, -0.55, 0.85, 0.028),
        (0, -0.63, 0.82, 0.032),
        (-0.14, -0.62, 0.8, 0.022),
        (0.12, -0.66, 0.77, 0.022),
        (-0.04, -0.73, 0.74, 0.025),
    ):
        drop((x, y, z), r, rot=(-60, 0, 0))


def note(x, y, z, colour):
    ball(0.045, (x, y, z), colour, scale=(1.2, 0.8, 0.85), rot=(0, -20, 0))
    rod((x + 0.045, y, z), (x + 0.045, y, z + 0.17), 0.011, colour)
    tube([(x + 0.045, y, z + 0.17), (x + 0.1, y, z + 0.12), (x + 0.1, y, z + 0.07)], 0.014, colour, 6)


@model("whistle")
def whistle():
    person(
        GREEN,
        BROWN,
        mouth="o",
        eyes="happy",
        brows="up",
        roll=8,
        arms=[((s * 0.2, 0.09, 0.66), (s * 0.08, 0.13, 0.53)) for s in (-1, 1)],
    )
    note(0.23, -0.18, 0.98, PURPLE)
    note(0.33, -0.2, 1.17, BLUE)
    note(-0.36, -0.18, 1.06, RED)


@model("read")
def read():
    person(
        RED,
        BLUE,
        hip=(0, 0.05, 0.14),
        chest=(0, 0.05, 0.44),
        neck=(0, 0.02, 0.73),
        pitch=17,
        style="long",
        legs=[((s * 0.25, -0.17, 0.13), (-s * 0.06, -0.27 - 0.04 * s, 0.07)) for s in (-1, 1)],
        arms=[((s * 0.25, -0.04, 0.29), (s * 0.19, -0.26, 0.37)) for s in (-1, 1)],
    )
    for s in (-1, 1):  # open book, covers toward the front
        m = Matrix.Translation((0, -0.29, 0.42)) @ Matrix.Rotation(math.radians(-25), 4, "X")
        m = m @ Matrix.Rotation(math.radians(s * 18), 4, "Z")
        parts = [
            box((0.24, 0.025, 0.29), (s * 0.12, 0, 0), GREEN),
            box((0.22, 0.03, 0.27), (s * 0.115, 0.024, 0), WHITE),
        ]
        parts += [box((0.15, 0.006, 0.012), (s * 0.115, 0.041, z), GREY) for z in (0.08, 0.04, 0, -0.04, -0.08)]
        moved(parts, m)
    rod((0, -0.35, 0.29), (0, -0.23, 0.55), 0.024, GREEN)


def table(at, w, d, h, colour=WOOD):
    x, y = at
    box((w, d, 0.04), (x, y, h - 0.02), colour, bevel=0.008)
    for sx in (-1, 1):
        for sy in (-1, 1):
            rod(
                (x + sx * (w / 2 - 0.04), y + sy * (d / 2 - 0.04), 0),
                (x + sx * (w / 2 - 0.04), y + sy * (d / 2 - 0.04), h - 0.02),
                0.022,
                colour,
            )


def pencil(tip, end, colour, r=0.022):
    tip, end = V(tip), V(end)
    d = (end - tip).normalized()
    tube([tip, tip + d * 0.02, tip + d * 0.075], [0.002, r * 0.35, r], DARK, 8)
    tube([tip + d * 0.05, tip + d * 0.075, end], [r * 0.7, r, r], colour, 8)
    ball(r * 1.15, end, PINK, sides=8)


def seated(shirt, trousers, **kw):
    person(
        shirt,
        trousers,
        hip=(0, 0.2, 0.4),
        chest=(0, 0.14, 0.69),
        neck=(0, 0.09, 0.97),
        legs=[((s * 0.1, -0.05, 0.4), (s * 0.1, -0.05, 0.06)) for s in (-1, 1)],
        **kw,
    )
    box((0.3, 0.27, 0.05), (0, 0.24, 0.31), RED, bevel=0.01)
    box((0.3, 0.04, 0.34), (0, 0.38, 0.5), RED, bevel=0.015)
    for sx in (-1, 1):
        for sy in (-1, 1):
            rod((sx * 0.12, 0.24 + sy * 0.11, 0), (sx * 0.12, 0.24 + sy * 0.12, 0.31), 0.02, RED)


@model("write")
def write():
    seated(
        BLUE,
        GREY,
        pitch=20,
        mouth="flat",
        arms=[((-0.24, -0.02, 0.57), (-0.16, -0.17, 0.57)), ((0.24, -0.02, 0.58), (0.1, -0.18, 0.62))],
    )
    table((0, -0.27), 0.68, 0.36, 0.55)
    box((0.32, 0.25, 0.012), (-0.02, -0.26, 0.556), WHITE)
    for i, w in enumerate((0.24, 0.22, 0.2, 0.1)):
        box((w, 0.014, 0.004), (-0.14 + w / 2, -0.19 - i * 0.045, 0.564), BLUE)
    pencil((0.05, -0.33, 0.565), (0.15, -0.11, 0.8), YELLOW, 0.028)


@model("draw")
def draw():
    person(
        YELLOW,
        PURPLE,
        style="bunches",
        mouth="smile",
        yaw=-25,
        arms=[((-0.22, 0, 0.65), (-0.24, -0.03, 0.5)), ((0.3, -0.13, 0.75), (0.34, -0.25, 0.77))],
    )
    # easel beside the child, paper facing the front
    x = 0.55
    box((0.52, 0.03, 0.48), (x, -0.24, 0.79), WOOD, bevel=0.008)
    box((0.45, 0.012, 0.41), (x, -0.26, 0.79), WHITE)
    for a, b in (
        ((x - 0.2, -0.22, 0.65), (x - 0.3, -0.28, 0)),
        ((x + 0.2, -0.22, 0.65), (x + 0.3, -0.28, 0)),
        ((x, -0.22, 1.0), (x, 0.12, 0)),
    ):
        rod(a, b, 0.022, WOOD)
    y = -0.27
    tube(
        [
            (x - 0.13, y, 0.64),
            (x - 0.13, y, 0.8),
            (x - 0.02, y, 0.9),
            (x + 0.09, y, 0.8),
            (x + 0.09, y, 0.64),
            (x - 0.13, y, 0.64),
        ],
        0.012,
        RED,
        6,
    )
    tube([(x - 0.13, y, 0.8), (x + 0.09, y, 0.8)], 0.012, RED, 6)
    cyl(0.045, 0.012, (x + 0.14, y, 0.93), ORANGE, axis="y")
    pencil((0.32, -0.27, 0.72), (0.37, -0.23, 0.9), BLUE, 0.028)


@model("cut")
def cut():
    person(
        ORANGE,
        BLUE,
        pitch=14,
        mouth="flat",
        arms=[((-0.26, -0.14, 0.62), (-0.27, -0.33, 0.7)), ((0.26, -0.1, 0.62), (0.2, -0.3, 0.6))],
    )
    y = -0.35
    before = names()
    # paper with a slit, held in one hand; big scissors in the other
    box((0.25, 0.012, 0.15), (-0.12, y, 0.8), WHITE)
    box((0.25, 0.012, 0.15), (-0.12, y, 0.635), WHITE)
    box((0.1, 0.012, 0.03), (-0.195, y, 0.715), WHITE)
    pivot = V((0.05, y - 0.03, 0.71))
    for s in (-1, 1):
        tip = pivot + V((-0.2, 0, s * 0.075))
        tube([tip, pivot + V((-0.05, 0, s * 0.03)), pivot], [0.004, 0.022, 0.022], METAL, 8, metal=0.6)
        loop = pivot + V((0.14, 0, -s * 0.065))
        rod(pivot, loop + V((-0.04, 0, s * 0.012)), 0.018, RED)
        torus(0.047, 0.018, loop, RED, axis="y")
    ball(0.025, pivot + V((0, -0.02, 0)), DARK, sides=8)
    c = V((0.0, -0.35, 0.71))
    moved(since(before), Matrix.Translation(c) @ Matrix.Scale(1.35, 4) @ Matrix.Translation(-c))
    rod((0.2, -0.3, 0.6), pivot + V((0.17, 0, -0.085)), 0.025, SKIN)


@model("fold")
def fold():
    person(
        TEAL,
        GREY,
        pitch=16,
        style="long",
        arms=[((-0.27, -0.09, 0.66), (-0.25, -0.31, 0.77)), ((0.27, -0.09, 0.66), (0.25, -0.31, 0.77))],
    )
    table((0, -0.42), 0.76, 0.34, 0.42)
    # a towel held by its top corners, doubling over onto the table
    box((0.52, 0.025, 0.34), (0, -0.35, 0.61), PINK, bevel=0.01, rot=(8, 0, 0))
    box((0.52, 0.26, 0.035), (0, -0.46, 0.435), PINK, bevel=0.012)
    for z in (0.53, 0.57):
        box((0.53, 0.028, 0.018), (0, -0.362 + (z - 0.61) * -0.14, z), WHITE, rot=(8, 0, 0))


@model("carry")
def carry():
    person(
        GREEN,
        BROWN,
        chest=(0, 0.05, 0.8),
        mouth="flat",
        legs=[((-0.09, -0.08, 0.29), (-0.1, -0.15, 0.06)), ((0.09, 0.05, 0.28), (0.1, 0.1, 0.07))],
        arms=[((s * 0.27, -0.07, 0.6), (s * 0.23, -0.29, 0.54)) for s in (-1, 1)],
    )
    carton((0, -0.3, 0.66), 0.44, 0.3, 0.3)


def carton(at, w, d, h):
    _x, _y, _z = at
    box((w, d, h), at, TAN, bevel=0.012)
    box((0.08, d + 0.006, h + 0.006), at, "#8f6a3c")


@model("push")
def push():
    person(
        BLUE,
        DARK,
        hip=(0, 0.19, 0.46),
        chest=(0, -0.05, 0.69),
        neck=(0, -0.13, 0.95),
        mouth="flat",
        brows="cross",
        legs=[((-0.09, 0.02, 0.29), (-0.09, 0.1, 0.06)), ((0.09, 0.34, 0.27), (0.1, 0.52, 0.06))],
        arms=[((s * 0.22, -0.18, 0.62), (s * 0.18, -0.36, 0.67)) for s in (-1, 1)],
    )
    carton((0, -0.62, 0.4), 0.58, 0.48, 0.8)


@model("pull")
def pull():
    person(
        RED,
        NAVY,
        hip=(0, -0.12, 0.45),
        chest=(0, -0.33, 0.69),
        neck=(0, -0.37, 0.96),
        mouth="flat",
        brows="cross",
        legs=[((-0.09, 0.02, 0.27), (-0.09, 0.14, 0.06)), ((0.09, -0.18, 0.25), (0.1, 0.0, 0.06))],
        arms=[((-0.21, -0.16, 0.6), (-0.04, 0.0, 0.55)), ((0.21, -0.1, 0.57), (0.03, 0.1, 0.52))],
    )
    # leaning away from the load, hauling on a taut rope
    tube([(-0.09, -0.07, 0.57), (0, 0.05, 0.535), (0.02, 0.62, 0.36)], 0.022, "#d9b56a", 8)
    carton((0, 0.82, 0.24), 0.46, 0.4, 0.42)


@model("drag")
def drag():
    person(
        GREEN,
        BROWN,
        hip=(0, -0.14, 0.47),
        chest=(0, -0.3, 0.72),
        neck=(0, -0.38, 0.98),
        mouth="open",
        legs=[((-0.09, -0.31, 0.3), (-0.1, -0.39, 0.06)), ((0.09, -0.02, 0.27), (0.1, 0.11, 0.09))],
        arms=[((-0.22, -0.11, 0.62), (-0.08, 0.1, 0.46)), ((0.22, -0.11, 0.62), (0.08, 0.1, 0.46))],
    )
    # a heavy sack, neck in both hands, bottom on the ground
    tube([(0, 0.08, 0.47), (0, 0.21, 0.38), (0, 0.42, 0.21), (0, 0.66, 0.17)], [0.06, 0.05, 0.2, 0.17], TAN, 14)
    ball(0.175, (0, 0.66, 0.17), TAN)
    torus(0.065, 0.018, (0, 0.2, 0.39), BROWN, axis="y", rot=(-37, 0, 0))


@model("throw")
def throw():
    person(
        YELLOW,
        BLUE,
        chest=(0, 0.02, 0.8),
        mouth="open",
        shoes=RED,
        legs=[((-0.1, -0.13, 0.3), (-0.11, -0.21, 0.06)), ((0.1, 0.09, 0.28), (0.12, 0.2, 0.07))],
        arms=[((-0.26, -0.2, 0.83), (-0.29, -0.39, 0.91)), ((0.34, 0.13, 0.92), (0.36, 0.21, 1.17))],
    )
    ball(0.095, (0.37, 0.22, 1.29), RED)
    torus(0.095, 0.014, (0.37, 0.22, 1.29), WHITE, axis="x")


@model("knock")
def knock():
    person(
        PURPLE, GREY, yaw=20, arms=[((-0.2, 0, 0.65), (-0.22, -0.02, 0.5)), ((0.3, -0.04, 0.73), (0.38, -0.08, 0.94))]
    )
    # a front door beside the child
    x = 0.69
    box((0.5, 0.08, 1.5), (x, 0.0, 0.75), WHITE, bevel=0.01)
    box((0.4, 0.1, 1.4), (x, -0.006, 0.71), RED, bevel=0.008)
    for z in (0.37, 1.07):
        box((0.25, 0.115, 0.45), (x, -0.008, z), "#a92f28", bevel=0.01)
    ball(0.04, (x + 0.14, -0.08, 0.73), YELLOW, metal=0.7)
    ball(0.055, (0.425, -0.085, 0.95), SKIN)


@model("sweep")
def sweep():
    person(
        PINK,
        NAVY,
        chest=(0, -0.06, 0.79),
        style="bunches",
        pitch=14,
        arms=[((-0.22, -0.18, 0.72), (0.07, -0.24, 0.76)), ((0.26, -0.11, 0.6), (0.19, -0.25, 0.54))],
    )
    rod((-0.0, -0.22, 0.88), (0.39, -0.32, 0.18), 0.024, WOOD)
    box((0.22, 0.09, 0.07), (0.41, -0.33, 0.16), RED, bevel=0.015, rot=(0, -30, 0))
    for i in range(7):
        x = -0.09 + i * 0.03
        rod((0.41 + x * 0.87, -0.33, 0.14 + x * 0.5), (0.47 + x * 1.3, -0.34, 0.012), 0.019, YELLOW, 6)
    ball(0.12, (0.66, -0.34, 0.015), "#8a7f72", scale=(1, 0.9, 0.4), sides=10)
    for x, y, r in ((0.57, -0.38, 0.035), (0.72, -0.3, 0.045), (0.65, -0.42, 0.03)):
        ball(r, (x, y, 0.035), "#a99c8b", sides=7)


@model("hug")
def hug():
    for s, shirt, hair, skin, style in ((-1, RED, HAIR, SKIN, "short"), (1, BLUE, "#d9a441", SKIN2, "long")):
        x = s * 0.15
        person(
            shirt,
            NAVY if s < 0 else PURPLE,
            hip=(x, 0, 0.5),
            chest=(x * 0.75, 0, 0.8),
            neck=(s * 0.145, -0.01 * s, 1.08),
            skin=skin,
            hair=hair,
            style=style,
            eyes="happy",
            roll=-s * 14,
            yaw=-s * 20,
            legs=[((x - 0.07, 0, 0.28), (x - 0.08, 0, 0.05)), ((x + 0.07, 0, 0.28), (x + 0.08, 0, 0.05))],
            arms=[
                ((s * 0.04, -0.21 * 1.0, 0.7 + 0.08 * s), (-s * 0.22, -0.11, 0.69 + 0.08 * s)),
                ((s * 0.04, 0.19, 0.7 + 0.08 * s), (-s * 0.22, 0.12, 0.69 + 0.08 * s)),
            ],
        )


@model("whisper")
def whisper():
    person(
        PURPLE,
        GREY,
        hip=(-0.27, 0, 0.5),
        chest=(-0.21, 0, 0.8),
        neck=(-0.17, 0, 1.07),
        yaw=48,
        roll=8,
        eyes="happy",
        mouth="o",
        style="long",
        legs=[((-0.34, 0, 0.28), (-0.35, 0, 0.05)), ((-0.2, 0, 0.28), (-0.19, 0, 0.05))],
        arms=[((-0.4, -0.02, 0.66), (-0.42, -0.03, 0.5)), ((0.01, -0.24, 0.87), (0.02, -0.14, 1.03))],
    )
    ball(0.085, (0.022, -0.135, 1.05), SKIN, scale=(0.45, 0.8, 1.1), rot=(0, 0, 30))
    person(
        GREEN,
        BROWN,
        hip=(0.24, 0, 0.5),
        chest=(0.23, 0, 0.8),
        neck=(0.21, 0, 1.06),
        skin=SKIN2,
        hair=DARK,
        mouth="o",
        brows="up",
        yaw=-8,
        legs=[((0.17, 0, 0.28), (0.16, 0, 0.05)), ((0.31, 0, 0.28), (0.32, 0, 0.05))],
    )


@model("wash")
def wash():
    person(
        YELLOW,
        BLUE,
        hip=(0, 0.08, 0.5),
        chest=(0, 0.03, 0.8),
        pitch=14,
        eyes="happy",
        arms=[((s * 0.24, -0.11, 0.64), (s * 0.04, -0.29, 0.7)) for s in (-1, 1)],
    )
    cyl(0.07, 0.55, (0, -0.37, 0.275), WHITE)
    lathe([(0, 0.52), (0.13, 0.53), (0.25, 0.65), (0.22, 0.66), (0.12, 0.57), (0, 0.565)], WHITE, (0, -0.35, 0))
    cyl(0.205, 0.01, (0, -0.35, 0.625), WATER)
    tube(
        [(0, -0.57, 0.64), (0, -0.57, 0.86), (0, -0.52, 0.9), (0, -0.39, 0.86), (0, -0.37, 0.81)],
        0.028,
        METAL,
        metal=0.7,
    )
    rod((0, -0.37, 0.81), (0, -0.33, 0.62), 0.018, WATER)
    for x, y, z, r in (
        (-0.09, -0.3, 0.74, 0.045),
        (0.09, -0.29, 0.75, 0.05),
        (-0.04, -0.33, 0.77, 0.035),
        (0.05, -0.34, 0.69, 0.04),
        (-0.13, -0.33, 0.67, 0.05),
        (0.14, -0.37, 0.66, 0.045),
        (-0.14, -0.29, 0.79, 0.028),
        (0.13, -0.29, 0.79, 0.028),
    ):
        ball(r, (x, y, z), "#eaf7ff", sides=10)


@model("splash")
def splash():
    person(
        RED,
        NAVY,
        hip=(0, 0, 0.53),
        chest=(0, 0, 0.83),
        mouth="laugh",
        eyes="happy",
        shoes=YELLOW,
        legs=[((s * 0.17, -0.06, 0.35), (s * 0.17, 0, 0.11)) for s in (-1, 1)],
        arms=[((s * 0.31, -0.02, 0.83), (s * 0.43, -0.03, 1.02)) for s in (-1, 1)],
    )
    ball(0.54, (0, 0, 0.012), WATER, scale=(1, 0.8, 0.05))
    for s in (-1, 1):
        for x, y, z, bend in ((0.3, -0.12, 0.34, 0.1), (0.42, 0.05, 0.27, 0.12), (0.24, 0.2, 0.3, 0.05)):
            tube(
                [(s * 0.18, y * 0.3, 0.02), (s * (x - 0.02), y * 0.8, z * 0.75), (s * (x + bend * 0.5), y, z)],
                [0.055, 0.028, 0.008],
                WATER,
                8,
            )
            drop((s * (x + bend), y * 1.2, z + 0.08), 0.033, rot=(0, s * 40, 0))


@model("lick")
def lick():
    person(
        TEAL,
        BROWN,
        eyes="happy",
        mouth="tongue",
        style="bunches",
        pitch=4,
        arms=[((-0.2, 0, 0.65), (-0.22, -0.02, 0.5)), ((0.23, -0.17, 0.69), (0.07, -0.3, 0.79))],
    )
    lathe([(0, 0), (0.063, 0.17), (0.07, 0.18), (0, 0.18)], TAN, (0.02, -0.29, 0.7))
    ball(0.085, (0.02, -0.29, 0.9), PINK)
    torus(0.062, 0.024, (0.02, -0.29, 0.88), PINK)
    ball(0.02, (0.02, -0.29, 0.99), RED, sides=8)


@model("chew")
def chew():
    person(
        GREEN,
        GREY,
        eyes="happy",
        mouth="flat",
        yaw=10,
        arms=[((-0.2, 0, 0.65), (-0.22, -0.02, 0.5)), ((0.27, -0.15, 0.69), (0.19, -0.27, 0.8))],
    )
    for s in (-1, 1):  # full round cheeks
        ball(0.06, (s * 0.095 + 0.01, -0.12, 1.02), "#f0a58c")
    # a sandwich with a bite out of it
    bite = [
        (-0.09, -0.08),
        (0.09, -0.08),
        (0.09, 0.02),
        (0.055, 0.015),
        (0.04, 0.05),
        (0.005, 0.045),
        (-0.01, 0.09),
        (-0.09, 0.09),
    ]
    for y, colour, d in (
        (-0.34, "#e2b36b", 0.035),
        (-0.308, GREEN, 0.03),
        (-0.285, RED, 0.02),
        (-0.26, "#e2b36b", 0.035),
    ):
        extrude(bite, d, colour, at=(0.17, y, 0.87), bevel=0.004)


@model("sniff")
def sniff():
    person(
        BLUE,
        BROWN,
        chest=(0, -0.05, 0.79),
        eyes="shut",
        mouth="smile",
        pitch=8,
        style="long",
        arms=[((-0.24, -0.16, 0.66), (-0.06, -0.3, 0.77)), ((0.24, -0.16, 0.66), (0.03, -0.3, 0.72))],
    )
    tube([(0.0, -0.3, 0.6), (-0.01, -0.31, 0.78), (0.0, -0.3, 0.93)], 0.018, GREEN, 8)
    ball(0.055, (0.08, -0.31, 0.72), GREEN, scale=(1.4, 0.3, 0.7), rot=(0, -30, 0))
    c = V((0.0, -0.29, 0.97))
    for k in range(7):
        a = 2 * math.pi * k / 7
        ball(0.055, c + V((0.075 * math.cos(a), 0.075 * math.sin(a), 0.0)), RED, scale=(1, 1, 0.5), sides=10)
    ball(0.05, c + V((0, 0, 0.012)), YELLOW)


@model("scratch")
def scratch():
    # a sitting dog scratching behind its ear with a hind foot
    fur, dark = "#d79a4e", "#8a5a2c"
    tube([(0, 0.16, 0.17), (0, -0.04, 0.34), (0, -0.11, 0.46)], [0.17, 0.14, 0.11], fur, 16)
    ball(0.17, (0, 0.16, 0.17), fur)
    dog_head((0, -0.16, 0.6), fur, dark, roll=24, eyes="shut")
    for x in (-0.09, 0.05):
        tube([(x, -0.1, 0.38), (x, -0.19, 0.04)], [0.06, 0.042], fur, 10)
        ball(0.055, (x, -0.21, 0.035), WHITE, scale=(1, 1.3, 0.65))
    tube([(-0.12, 0.14, 0.16), (-0.2, -0.02, 0.06), (-0.17, -0.1, 0.035)], [0.09, 0.06, 0.045], fur, 10)
    # raised hind leg
    tube([(0.12, 0.13, 0.17), (0.36, -0.03, 0.3), (0.21, -0.12, 0.6)], [0.09, 0.06, 0.042], fur, 10)
    ball(0.06, (0.2, -0.125, 0.62), WHITE, scale=(1, 1, 1.2))
    tube([(0, 0.3, 0.1), (0.04, 0.42, 0.05), (0.14, 0.48, 0.1)], [0.05, 0.04, 0.025], fur, 8)


def dog_head(c, fur, dark, roll=0, eyes="dot", tongue=False):
    before = names()
    ball(0.14, (0, 0, 0), fur)
    ball(0.08, (0, -0.13, -0.04), WHITE, scale=(1, 1.15, 0.8))
    ball(0.034, (0, -0.22, -0.01), DARK)
    for s in (-1, 1):
        if eyes == "dot":
            ball(0.022, (s * 0.06, -0.125, 0.045), DARK, sides=8)
        else:
            tube([(s * 0.035, -0.135, 0.045), (s * 0.065, -0.135, 0.028), (s * 0.095, -0.11, 0.045)], 0.009, DARK, 6)
        ball(0.075, (s * 0.135, 0.0, 0.01), dark, scale=(0.5, 0.8, 1.45), rot=(0, -s * 22, 0))
    if tongue:
        ball(0.06, (0, -0.14, -0.1), MOUTH, scale=(0.9, 1, 0.7))
        tube([(0, -0.14, -0.09), (0, -0.2, -0.12), (0, -0.215, -0.24)], [0.028, 0.042, 0.035], "#ee6f86", 10)
        ball(0.036, (0, -0.215, -0.24), "#ee6f86", scale=(1, 0.6, 1))
    moved(since(before), Matrix.Translation(V(c)) @ Matrix.Rotation(math.radians(roll), 4, "Y"))


@model("pant")
def pant():
    # a standing dog with its tongue hanging out
    fur, dark = "#9b6a43", "#4f3424"
    tube([(0, -0.17, 0.38), (0, 0.25, 0.37)], [0.15, 0.13], fur, 16)
    ball(0.15, (0, -0.17, 0.38), fur)
    ball(0.13, (0, 0.25, 0.37), fur)
    tube([(0, -0.19, 0.42), (0, -0.3, 0.57)], [0.1, 0.085], fur, 12)
    dog_head((0, -0.34, 0.63), fur, dark, tongue=True)
    for x in (-0.09, 0.09):
        for y in (-0.19, 0.24):
            tube([(x, y, 0.35), (x, y, 0.04)], [0.06, 0.038], fur, 10)
            ball(0.05, (x, y - 0.02, 0.033), WHITE, scale=(1, 1.3, 0.65))
    tube([(0, 0.34, 0.42), (0, 0.45, 0.55), (0, 0.45, 0.66)], [0.045, 0.035, 0.02], fur, 8)


def chef_hat(z=1.19, y=0.0):
    cyl(0.12, 0.12, (0, y, z + 0.03), WHITE)
    for x, dy in ((-0.08, 0), (0.08, 0), (0, -0.06), (0, 0.07), (0, 0)):
        ball(0.095, (x, y + dy, z + 0.13), WHITE)


@model("cook")
def cook():
    person(
        WHITE,
        DARK,
        mouth="smile",
        arms=[((-0.24, -0.1, 0.65), (-0.19, -0.27, 0.7)), ((0.2, 0, 0.66), (0.24, -0.05, 0.52))],
    )
    chef_hat()
    torus(0.07, 0.025, (0, -0.02, 0.87), RED)
    # stove with a frying pan and a fried egg
    box((0.54, 0.34, 0.55), (-0.12, -0.45, 0.275), METAL, bevel=0.02)
    box((0.4, 0.02, 0.26), (-0.12, -0.622, 0.22), DARK, bevel=0.006)
    for x in (-0.27, -0.12, 0.03):
        cyl(0.028, 0.03, (x, -0.625, 0.47), DARK, axis="y")
    cyl(0.15, 0.014, (-0.12, -0.45, 0.555), ORANGE)
    lathe([(0, 0), (0.14, 0), (0.17, 0.055), (0.155, 0.055), (0.13, 0.015), (0, 0.015)], DARK, (-0.12, -0.45, 0.562))
    rod((-0.14, -0.31, 0.61), (-0.19, -0.25, 0.69), 0.028, DARK)
    ball(0.1, (-0.11, -0.46, 0.58), WHITE, scale=(1.1, 0.95, 0.14))
    ball(0.042, (-0.1, -0.47, 0.592), YELLOW, scale=(1, 1, 0.7))


@model("stir")
def stir():
    person(
        PINK,
        PURPLE,
        style="bunches",
        pitch=14,
        mouth="smile",
        arms=[((-0.29, -0.12, 0.63), (-0.22, -0.34, 0.66)), ((0.27, -0.14, 0.75), (0.08, -0.31, 0.86))],
    )
    table((0, -0.43), 0.66, 0.34, 0.45)
    lathe(
        [(0, 0), (0.11, 0), (0.22, 0.09), (0.245, 0.19), (0.215, 0.19), (0.18, 0.09), (0, 0.075)],
        BLUE,
        (0, -0.42, 0.45),
    )
    cyl(0.205, 0.02, (0, -0.42, 0.6), "#f3dc8a")
    tube(arc((0.02, -0.42, 0.615), 0.11, 20, 290, "xy"), 0.016, "#e8b84a", 6)
    rod((-0.03, -0.43, 0.56), (0.09, -0.3, 0.92), 0.028, WOOD)
    ball(0.05, (-0.035, -0.435, 0.59), WOOD, scale=(1, 0.7, 1.2))


@model("bake")
def bake():
    person(
        TEAL,
        BROWN,
        mouth="smile",
        eyes="happy",
        arms=[((s * 0.27, -0.09, 0.64), (s * 0.24, -0.3, 0.66)) for s in (-1, 1)],
    )
    chef_hat()
    box((0.17, 0.02, 0.26), (0, -0.115, 0.62), WHITE, bevel=0.006)
    for s in (-1, 1):  # oven gloves
        ball(0.075, (s * 0.25, -0.31, 0.66), RED, scale=(0.9, 1.1, 0.9))
    box((0.56, 0.3, 0.03), (0, -0.37, 0.68), DARK, bevel=0.008)
    for x in (-0.17, 0, 0.17):
        lathe([(0, 0), (0.048, 0), (0.068, 0.07), (0, 0.07)], PINK if x else BLUE, (x, -0.39, 0.69), 12)
        ball(0.076, (x, -0.39, 0.765), "#c9853c", scale=(1, 1, 0.75))
        ball(0.022, (x, -0.39, 0.828), RED, sides=8)


@model("chop")
def chop():
    person(
        RED,
        NAVY,
        chest=(0, -0.04, 0.8),
        brows="cross",
        mouth="flat",
        hair=DARK,
        yaw=8,
        arms=[((0.02 - 0.3, -0.12, 0.92), (0.14, -0.26, 1.09)), ((0.36, -0.05, 0.95), (0.22, -0.25, 1.17))],
        legs=[((s * 0.15, -0.02, 0.28), (s * 0.2, 0, 0.05)) for s in (-1, 1)],
    )
    rod((0.08, -0.26, 1.02), (0.42, -0.25, 1.42), 0.028, WOOD)
    extrude(
        [(-0.03, -0.05), (0.07, -0.11), (0.14, -0.09), (0.14, 0.09), (0.07, 0.11), (-0.03, 0.05)],
        0.06,
        METAL,
        at=(0.41, -0.23, 1.4),
        rot=(0, 42, 0),
        metal=0.6,
    )
    # log standing on a stump, split at the top
    cyl(0.17, 0.25, (0.35, -0.22, 0.125), BROWN)
    cyl(0.15, 0.012, (0.35, -0.22, 0.253), TAN)
    for s in (-1, 1):
        cyl(0.06, 0.28, (0.35 + s * 0.065, -0.22, 0.39), "#8d5f38", rot=(0, s * 9, 0))
        cyl(0.052, 0.01, (0.35 + s * 0.087, -0.22, 0.533), "#e3c08a", rot=(0, s * 9, 0))


@model("snore")
def snore():
    # asleep in bed, mouth open, Zs rising
    box((0.66, 1.25, 0.16), (0, 0, 0.22), WOOD, bevel=0.02)
    box((0.62, 1.2, 0.12), (0, 0, 0.34), WHITE, bevel=0.04)
    box((0.68, 0.07, 0.68), (0, 0.65, 0.34), WOOD, bevel=0.025)
    box((0.68, 0.07, 0.42), (0, -0.65, 0.21), WOOD, bevel=0.025)
    box((0.46, 0.3, 0.12), (0, 0.42, 0.44), "#dbe9f7", bevel=0.055)
    head((0, 0.34, 0.58), eyes="shut", mouth="open", pitch=-48, r=0.18)
    ball(0.3, (0, -0.19, 0.39), BLUE, scale=(1.02, 1.55, 0.54))
    box((0.6, 0.12, 0.06), (0, 0.18, 0.48), WHITE, bevel=0.025)
    for x, y, z, s in ((0.14, 0.27, 0.92, 0.17), (0.28, 0.33, 1.1, 0.23), (0.45, 0.4, 1.33, 0.3)):
        text("Z", s, 0.04, (x, y, z), PURPLE)


@model("hatch")
def hatch():
    # a chick coming out of a cracked egg, a piece of shell on its head
    shell = "#f4ead2"
    n, R = 24, 0.2

    def cup(zs, rim):
        rows = []
        for z in zs:
            rows.append(
                [
                    (
                        R * math.sqrt(max(1 - ((z - 0.23) / 0.25) ** 2, 0)) * math.cos(2 * math.pi * k / n),
                        R * math.sqrt(max(1 - ((z - 0.23) / 0.25) ** 2, 0)) * math.sin(2 * math.pi * k / n),
                        z,
                    )
                    for k in range(n)
                ]
            )
        rows.append([(x, y, z + rim[k % len(rim)]) for k, (x, y, z) in enumerate(rows[-1])])
        return rows

    rows = cup((0.0, 0.03, 0.09, 0.16, 0.22), (0.085, 0.0))
    verts = [p for row in rows for p in row]
    faces = [
        (i * n + k, i * n + (k + 1) % n, (i + 1) * n + (k + 1) % n, (i + 1) * n + k)
        for i in range(len(rows) - 1)
        for k in range(n)
    ]
    faces.append(tuple(range(n))[::-1])
    mesh(verts, faces, shell)
    yellow = "#ffd633"
    ball(0.16, (0, 0, 0.21), yellow)
    ball(0.13, (0, -0.02, 0.42), yellow)
    for s in (-1, 1):
        ball(0.022, (s * 0.05, -0.138, 0.45), DARK, sides=8)
        ball(0.07, (s * 0.17, -0.04, 0.3), yellow, scale=(1.3, 0.6, 0.6), rot=(0, -s * 30, 0))
    cyl(0.045, 0.085, (0, -0.175, 0.405), ORANGE, axis="y", r2=0.045, sides=4)
    cyl(0.0, 0.06, (0, -0.24, 0.405), ORANGE, axis="y", r2=0.045, sides=4)
    # shell cap
    k = 16
    ring = [
        (0.11 * math.cos(2 * math.pi * i / k), 0.11 * math.sin(2 * math.pi * i / k), 0.52 - (0.04 if i % 2 else 0))
        for i in range(k)
    ]
    mid = [(x * 0.75, y * 0.75, 0.575) for x, y, _ in ring]
    v = ring + mid + [(0, 0, 0.605)]
    f = [(i, (i + 1) % k, k + (i + 1) % k, k + i) for i in range(k)]
    f += [(k + i, k + (i + 1) % k, 2 * k) for i in range(k)]
    mesh(v, f, shell)
    for x, y, a in ((0.13, -0.05, 25), (-0.13, -0.06, -40)):
        extrude(
            [(-0.07, 0), (-0.03, 0.05), (0, 0.02), (0.035, 0.07), (0.07, 0)],
            0.016,
            shell,
            at=(x, y, 0.008),
            plane="xy",
            rot=(0, 0, a),
        )


@model("melt")
def melt():
    # a snowman slumping into its own puddle
    snow = "#f6fbff"
    ball(0.52, (0.03, -0.03, 0.02), WATER, scale=(1.05, 0.9, 0.05))
    ball(0.2, (-0.34, -0.2, 0.02), WATER, scale=(1.3, 1, 0.12))
    ball(0.3, (0, 0, 0.11), snow, scale=(1.15, 1.05, 0.55))
    ball(0.21, (0.03, -0.01, 0.31), snow, scale=(1, 1, 0.78))
    ball(0.15, (0.09, -0.02, 0.51), snow, scale=(1.05, 1, 0.88), rot=(0, 18, 0))
    for s in (-1, 1):
        ball(0.022, (0.09 + s * 0.055, -0.155, 0.54 - s * 0.018), DARK, sides=8)
    tube([(0.09, -0.16, 0.5), (0.13, -0.26, 0.45), (0.14, -0.29, 0.39)], [0.032, 0.018, 0.003], ORANGE, 10)
    for i in range(5):
        ball(0.016, (0.035 + i * 0.027, -0.15, 0.46 - (0.015 if i in (0, 4) else 0.03) - i * 0.006), DARK, sides=6)
    for z in (0.34, 0.26):
        ball(0.022, (0.03, -0.215, z), DARK, sides=8)
    cyl(0.14, 0.02, (0.17, -0.01, 0.62), DARK, rot=(0, 30, 0))
    cyl(0.095, 0.14, (0.215, -0.01, 0.695), DARK, rot=(0, 30, 0))
    rod((-0.16, 0, 0.3), (-0.46, -0.05, 0.19), 0.017, BROWN)
    rod((0.2, 0, 0.3), (0.43, -0.08, 0.07), 0.017, BROWN)
    for x, z in ((-0.17, 0.27), (0.21, 0.29), (-0.08, 0.45)):
        drop((x, -0.15 if x > -0.1 else -0.11, z), 0.034)


@model("drip")
def drip():
    # a tap letting drops fall into a puddle
    brass = "#c99a3c"
    cyl(0.1, 0.05, (0, 0.31, 0.62), brass, axis="y", metal=0.6)
    tube([(0, 0.3, 0.62), (0, 0.04, 0.62), (0, -0.05, 0.59), (0, -0.08, 0.5)], 0.065, brass, 12, metal=0.6)
    cyl(0.078, 0.05, (0, -0.08, 0.49), brass, metal=0.6)
    rod((0, 0.1, 0.62), (0, 0.1, 0.77), 0.028, brass, metal=0.6)
    for a in ((1, 0), (0, 1)):
        rod((-0.11 * a[0], 0.1 - 0.11 * a[1], 0.77), (0.11 * a[0], 0.1 + 0.11 * a[1], 0.77), 0.022, RED)
    ball(0.035, (0, 0.1, 0.78), RED)
    drop((0, -0.08, 0.42), 0.038)
    drop((0, -0.08, 0.26), 0.048)
    drop((0, -0.08, 0.11), 0.04)
    ball(0.24, (0, -0.08, 0.012), WATER, scale=(1, 0.9, 0.06))
    torus(0.11, 0.012, (0, -0.08, 0.027), "#bfe8fb")
    # wall plate and stem so the tap stands
    box((0.34, 0.04, 0.82), (0, 0.35, 0.41), "#cfd8dc", bevel=0.01)
    box((0.34, 0.5, 0.012), (0, 0.11, 0.0), "#cfd8dc")
