"""Key-concept food, home things and clothes the first pass left out."""

import math

from kit import arc, ball, box, cyl, extrude, lathe, mesh, model, rod, text, torus, tube

WHITE, CREAM, DARK, STEEL = "#f4f2ec", "#f3e3c3", "#33363c", "#b8c0c8"
RED, BLUE, GREEN, YELLOW, ORANGE, PINK, PURPLE = "#d9453b", "#3a76c4", "#4a9e57", "#f2c230", "#e8802c", "#e88aa8", "#8a5cb0"
BROWN, TAN, WOOD, CRUST, GOLD = "#6b4129", "#d8a86a", "#b07a45", "#b9782f", "#e0b03a"


def plate(r=0.3, colour=WHITE, at=(0, 0, 0)):
    x, y, z = at
    lathe([(0, 0), (r * 0.62, 0), (r, 0.045), (r * 0.94, 0.05), (r * 0.6, 0.02), (0, 0.02)], colour, (x, y, z), 32)


def bowl(colour=BLUE, fill=None, r=0.25, at=(0, 0, 0)):
    x, y, z = at
    lathe([(0, 0), (r * 0.5, 0), (r * 0.9, r * 0.35), (r, r * 0.75), (r * 0.92, r * 0.76), (r * 0.8, r * 0.4), (0, r * 0.2)], colour, at, 28)
    if fill:
        cyl(r * 0.88, r * 0.1, (x, y, z + r * 0.62), fill, sides=28)


def mug(colour=RED, fill=BROWN, at=(0, 0, 0)):
    x, y, z = at
    lathe([(0, 0), (0.14, 0), (0.15, 0.3), (0.13, 0.3), (0.12, 0.04), (0, 0.04)], colour, at, 24)
    cyl(0.128, 0.02, (x, y, z + 0.25), fill, sides=24)
    tube(arc((x + 0.14, y, z + 0.16), 0.085, -80, 80, "xz"), 0.025, colour, 8)


def teacup(fill):
    plate(0.24)
    lathe([(0, 0.02), (0.07, 0.02), (0.15, 0.17), (0.135, 0.17), (0.06, 0.05), (0, 0.05)], WHITE, (0, 0, 0), 24)
    cyl(0.128, 0.015, (0, 0, 0.15), fill, sides=24)
    tube(arc((0.13, 0, 0.11), 0.05, -100, 80, "xz"), 0.014, WHITE, 8)


@model("tea")
def tea():
    teacup("#c77d33")
    tube([(0.08, -0.05, 0.16), (0.12, -0.13, 0.19), (0.17, -0.19, 0.09)], 0.005, WHITE, 6)
    box((0.08, 0.012, 0.09), (0.17, -0.2, 0.05), YELLOW)


@model("coffee")
def coffee():
    mug(WHITE, "#4a2a18")
    for x in (-0.3, 0.3):
        ball(0.055, (x, -0.1, 0.035), "#5b3119", scale=(0.8, 1.2, 0.65))


def fried_egg(x, y, z):
    ball(0.12, (x, y, z), WHITE, scale=(1, 0.9, 0.16))
    ball(0.045, (x, y, z + 0.015), YELLOW, scale=(1, 1, 0.6))


def sausage_at(x, y, z, turn=0.0):
    a = math.radians(turn)
    pts = [(x + math.cos(a) * u - math.sin(a) * v, y + math.sin(a) * u + math.cos(a) * v, z) for u, v in ((-0.14, 0), (-0.07, 0.025), (0, 0.032), (0.07, 0.025), (0.14, 0))]
    tube(pts, 0.045, "#a8502c", 12)
    for p in (pts[0], pts[-1]):
        ball(0.045, p, "#a8502c")


@model("breakfast")
def breakfast():
    plate(0.36)
    fried_egg(-0.13, 0.08, 0.04)
    sausage_at(0.1, -0.12, 0.065, 20)
    box((0.2, 0.18, 0.03), (0.13, 0.11, 0.045), CRUST, bevel=0.01, rot=(0, 0, 15))
    box((0.165, 0.145, 0.032), (0.13, 0.11, 0.048), CREAM, rot=(0, 0, 15))
    for i in range(14):
        ball(0.022, (-0.2 + (i % 5) * 0.04, -0.1 - (i // 5) * 0.035, 0.045), "#c8552b")


@model("lunch")
def lunch():
    box((0.62, 0.44, 0.1), (0, 0, 0.05), BLUE, bevel=0.035)
    for s in (0.0, 0.05):
        extrude([(-0.14, 0.0), (0.14, 0.0), (0.0, 0.2)], 0.035, CREAM, (-0.13, -0.05 + s, 0.1))
        extrude([(-0.14, 0.0), (0.14, 0.0), (0.0, 0.2)], 0.012, GREEN, (-0.13, -0.026 + s, 0.1))
    ball(0.1, (0.17, 0.05, 0.18), RED)
    rod((0.17, 0.05, 0.27), (0.19, 0.05, 0.32), 0.012, BROWN)
    box((0.62, 0.05, 0.4), (0, 0.24, 0.26), BLUE, rot=(-12, 0, 0), bevel=0.02)


@model("sugar")
def sugar():
    bowl(BLUE, WHITE, 0.24)
    for x, y, z in ((-0.06, 0, 0.2), (0.07, 0.04, 0.2), (0.01, -0.06, 0.23), (0.32, -0.12, 0.045), (0.36, 0.03, 0.045)):
        box((0.09, 0.09, 0.08), (x, y, z), WHITE, bevel=0.012, rot=(0, 0, x * 200))
    box((0.5, 0.3, 0.01), (0.24, -0.05, 0.0), "#cfd8dc")


@model("juice")
def juice():
    lathe([(0, 0), (0.11, 0), (0.15, 0.4), (0.14, 0.4), (0, 0.4)], ORANGE, (0, 0, 0), 24)
    torus(0.147, 0.012, (0, 0, 0.4), WHITE)
    rod((-0.02, 0, 0.38), (0.11, 0, 0.6), 0.016, RED)
    cyl(0.11, 0.03, (-0.15, -0.02, 0.4), "#ffb13b", axis="y", sides=24)
    torus(0.1, 0.014, (-0.15, -0.02, 0.4), ORANGE, axis="y")


@model("toast")
def toast():
    shape = [(-0.22, 0), (0.22, 0), (0.22, 0.3), (0.27, 0.36), (0.22, 0.45), (0.08, 0.47), (-0.08, 0.47), (-0.22, 0.45), (-0.27, 0.36), (-0.22, 0.3)]
    extrude(shape, 0.09, CRUST, (0, 0, 0), bevel=0.012)
    extrude([(x * 0.84, z * 0.86 + 0.03) for x, z in shape], 0.11, "#e8b764")
    box((0.13, 0.025, 0.11), (0.01, -0.065, 0.26), "#ffe27a", bevel=0.012, rot=(0, 12, 0))


@model("soup")
def soup():
    bowl(WHITE, "#d9641f", 0.28)
    torus(0.27, 0.016, (0, 0, 0.2), BLUE)
    for x, y in ((-0.08, 0.04), (0.07, -0.07), (0.1, 0.08)):
        ball(0.03, (x, y, 0.19), GREEN, scale=(1, 0.7, 0.4))
    tube([(0.06, -0.05, 0.19), (0.24, -0.05, 0.27), (0.42, -0.05, 0.36)], [0.02, 0.018, 0.028], STEEL, 8)


@model("jelly")
def jelly():
    plate(0.34)
    lathe([(0, 0.02), (0.22, 0.02), (0.2, 0.1), (0.17, 0.2), (0.1, 0.27), (0, 0.28)], "#e23b4e", (0, 0, 0), 14)
    ball(0.04, (0, 0, 0.3), GREEN)


@model("vegetable")
def vegetable():
    cyl(0.085, 0.42, (-0.16, 0, 0.09), ORANGE, axis="y", r2=0.01)
    for x in (-0.04, 0, 0.04):
        tube([(-0.16, -0.2, 0.09), (-0.16 + x, -0.32, 0.12 + abs(x))], [0.02, 0.012], GREEN, 6)
    cyl(0.05, 0.16, (0.12, 0.02, 0.08), "#8bc34a")
    for x, z in ((0, 0.23), (-0.08, 0.18), (0.08, 0.18), (0, 0.16)):
        ball(0.09, (0.12 + x, 0.02, z), "#2e7d32")
    ball(0.11, (0.04, -0.2, 0.1), RED)
    tube([(0.04, -0.2, 0.2), (0.06, -0.2, 0.25)], 0.014, GREEN, 6)


@model("biscuit")
def biscuit():
    cyl(0.28, 0.07, (0, 0, 0.3), "#d69a4e", axis="y", sides=32, bevel=0.025)
    for i in range(14):
        a = 2 * math.pi * i / 14
        ball(0.04, (0.27 * math.cos(a), 0, 0.3 + 0.27 * math.sin(a)), "#d69a4e", scale=(1, 0.85, 1))
    for x, z in ((0, 0.3), (-0.11, 0.39), (0.11, 0.39), (-0.11, 0.21), (0.11, 0.21)):
        ball(0.022, (x, -0.037, z), "#8a5a24", scale=(1, 0.4, 1))


@model("picnic")
def picnic():
    box((0.95, 0.75, 0.03), (0, 0, 0.015), "#e05a4f")
    for i in (-1, 0, 1):
        box((0.1, 0.75, 0.032), (i * 0.28, 0, 0.016), WHITE)
        box((0.95, 0.08, 0.034), (0, i * 0.23, 0.017), WHITE)
    box((0.34, 0.22, 0.17), (-0.2, 0.12, 0.115), WOOD, bevel=0.025)
    tube(arc((-0.2, 0.12, 0.2), 0.14, 0, 180, "xz"), 0.018, BROWN, 8)
    plate(0.14, WHITE, (0.2, -0.1, 0.03))
    extrude([(-0.09, 0), (0.09, 0), (0, 0.13)], 0.05, CREAM, (0.2, -0.1, 0.05))
    cyl(0.055, 0.22, (0.27, 0.17, 0.14), ORANGE)
    cyl(0.03, 0.05, (0.27, 0.17, 0.27), WHITE)


@model("peanut")
def peanut():
    for x, r in ((-0.17, 0.13), (0.17, 0.15)):
        ball(r, (x, 0, 0.17), "#d9a75f", scale=(1.1, 1, 1), sides=14)
    cyl(0.075, 0.3, (0, 0, 0.17), "#d9a75f", axis="x")
    for x, z in ((-0.18, 0.21), (-0.07, 0.15), (0.08, 0.22), (0.2, 0.14), (0.14, 0.18)):
        ball(0.018, (x, -0.155, z), "#a87536", scale=(1, 0.5, 1.6))


@model("rice")
def rice():
    bowl(RED, None, 0.26)
    ball(0.22, (0, 0, 0.17), WHITE, scale=(1, 1, 0.55), sides=24)
    for i in range(70):
        a, r = i * 2.4, 0.2 * math.sqrt(i / 70)
        ball(0.022, (r * math.cos(a), r * math.sin(a), 0.175 + 0.115 * math.sqrt(1 - (r / 0.22) ** 2)), "#fffdf2", scale=(1.3, 0.6, 0.6), rot=(0, 0, i * 47), sides=6)


@model("pudding")
def pudding():
    plate(0.34)
    lathe([(0, 0.02), (0.2, 0.02), (0.21, 0.09), (0.19, 0.19), (0.12, 0.27), (0, 0.29)], "#6b3a22", sides=24)
    ball(0.17, (0, 0, 0.21), WHITE, scale=(1.1, 1.1, 0.55))
    for x, y in ((-0.13, -0.08), (0.1, -0.12), (0.14, 0.07), (-0.08, 0.13)):
        ball(0.055, (x, y, 0.21), WHITE)
    ball(0.06, (0, 0, 0.33), RED)


@model("cereal")
def cereal():
    box((0.3, 0.13, 0.46), (-0.2, 0.12, 0.23), ORANGE, bevel=0.01)
    ball(0.085, (-0.2, 0.052, 0.27), YELLOW, scale=(1, 0.2, 1))
    torus(0.04, 0.018, (-0.2, 0.036, 0.27), CRUST, axis="y")
    bowl(BLUE, WHITE, 0.22, (0.17, -0.08, 0))
    for i in range(16):
        a, r = i * 2.4, 0.16 * math.sqrt(i / 16)
        torus(0.026, 0.012, (0.17 + r * math.cos(a), -0.08 + r * math.sin(a), 0.155), CRUST)


@model("chips")
def chips():
    for i in range(18):
        x = -0.15 + (i % 6) * 0.06
        y = -0.05 + (i // 6) * 0.05
        h = 0.26 + ((i * 7) % 5) * 0.035
        box((0.04, 0.04, h), (x, y, 0.2 + h / 2 - 0.05), "#f6c344", rot=(0, x * 60, 0))
    extrude([(-0.15, 0), (0.15, 0), (0.22, 0.28), (-0.22, 0.28)], 0.19, RED, (0, 0, 0), bevel=0.02)
    box((0.3, 0.195, 0.07), (0, 0, 0.14), WHITE)


@model("money")
def money():
    for i in range(3):
        box((0.56, 0.3, 0.025), (-0.1, 0.02 * i, 0.015 + i * 0.026), "#66bb6a", rot=(0, 0, i * 5))
    cyl(0.09, 0.028, (-0.1, 0.04, 0.09), "#c8e6c9")
    for x, n in ((0.28, 6), (0.44, 3)):
        for i in range(n):
            cyl(0.09, 0.028, (x, -0.12, 0.015 + i * 0.03), GOLD, metal=0.6)


@model("bag")
def bag():
    extrude([(-0.26, 0), (0.26, 0), (0.21, 0.38), (-0.21, 0.38)], 0.2, PURPLE, bevel=0.04)
    for y in (-0.07, 0.07):
        tube(arc((0, y, 0.36), 0.12, 0, 180, "xz"), 0.022, BROWN, 8)


@model("page")
def page():
    box((0.42, 0.02, 0.56), (0, 0, 0.29), WHITE)
    for i in range(8):
        w = 0.32 if i % 4 != 3 else 0.2
        box((w, 0.008, 0.022), (-0.16 + w / 2, -0.012, 0.5 - i * 0.053), "#607d8b")


@model("rope")
def rope():
    pts = []
    for i in range(121):
        t = i / 120 * 3 * 2 * math.pi
        r = 0.27 - 0.004 * t
        pts.append((r * math.cos(t), r * math.sin(t), 0.04 + 0.011 * t))
    pts += [(0.34, -0.1, 0.05), (0.4, -0.28, 0.04)]
    tube(pts, 0.035, "#c9a066", 10)
    for k in (-1, 0, 1):
        tube([(0.4, -0.28, 0.04), (0.42 + k * 0.04, -0.37, 0.03)], [0.022, 0.006], "#b58a50", 6)


@model("brush")
def brush():
    box((0.34, 0.14, 0.09), (-0.12, 0, 0.19), WOOD, bevel=0.035)
    tube([(0.02, 0, 0.19), (0.2, 0, 0.2), (0.38, 0, 0.19)], [0.04, 0.03, 0.045], WOOD, 12)
    for i in range(8):
        for j in (-1, 0, 1):
            cyl(0.014, 0.15, (-0.26 + i * 0.04, j * 0.04, 0.08), "#4e342e", sides=6)


@model("string")
def string():
    ball(0.2, (0, 0, 0.2), RED, sides=24)
    for k in range(6):
        torus(0.202, 0.009, (0, 0, 0.2), "#ef8a80", axis="y", rot=(k * 17, k * 29, k * 31), sides=36)
    tube([(0.1, -0.13, 0.06), (0.24, -0.2, 0.012), (0.36, -0.08, 0.012), (0.46, -0.2, 0.012)], 0.012, RED, 8)


@model("card")
def card():
    box((0.36, 0.02, 0.5), (0, 0, 0.26), WHITE, bevel=0.008)
    extrude([(0, -0.1), (0.075, 0), (0, 0.1), (-0.075, 0)], 0.012, RED, (0, -0.012, 0.26))
    for x, z in ((-0.12, 0.43), (0.12, 0.09)):
        extrude([(0, -0.035), (0.026, 0), (0, 0.035), (-0.026, 0)], 0.012, RED, (x, -0.012, z))


@model("tv")
def tv():
    box((0.8, 0.08, 0.48), (0, 0, 0.36), DARK, bevel=0.015)
    box((0.73, 0.02, 0.41), (0, -0.042, 0.36), "#4fb3e8")
    ball(0.1, (0.16, -0.05, 0.45), YELLOW, scale=(1, 0.08, 1))
    extrude([(-0.35, 0), (0.35, 0), (0.1, 0.16), (-0.08, 0.08), (-0.2, 0.14)], 0.012, GREEN, (0, -0.056, 0.16))
    rod((0, 0, 0.02), (0, 0, 0.13), 0.03, DARK)
    box((0.34, 0.2, 0.025), (0, 0, 0.0125), DARK)


@model("chain")
def chain():
    for i in range(6):
        flat = i % 2
        o = torus(0.085, 0.025, (0, 0, 0), STEEL, axis="y" if flat else "z", sides=20, metal=0.6)
        o.scale = (1.35, 1, 1)
        o.location = (-0.45 + i * 0.18, 0, 0.11)


@model("fan")
def fan():
    cyl(0.17, 0.04, (0, 0, 0.02), BLUE)
    rod((0, 0, 0.02), (0, 0, 0.36), 0.028, STEEL)
    cyl(0.07, 0.13, (0, 0.04, 0.45), BLUE, axis="y")
    for r in (0.29, 0.18):
        torus(r, 0.01, (0, -0.07, 0.45), STEEL, axis="y", sides=32)
    for i in range(8):
        a = i * math.pi / 4
        rod((0, -0.07, 0.45), (0.29 * math.cos(a), -0.07, 0.45 + 0.29 * math.sin(a)), 0.007, STEEL)
    for i in range(3):
        a = i * 2 * math.pi / 3 + 0.4
        ball(0.12, (0.13 * math.cos(a), -0.03, 0.45 + 0.13 * math.sin(a)), "#90caf9", scale=(1, 0.12, 0.6), rot=(0, -math.degrees(a), 0))
    ball(0.045, (0, -0.075, 0.45), BLUE)


@model("tray")
def tray():
    box((0.75, 0.48, 0.03), (0, 0, 0.015), WOOD)
    for y in (-0.23, 0.23):
        box((0.75, 0.03, 0.08), (0, y, 0.05), BROWN, bevel=0.008)
    for x in (-0.36, 0.36):
        box((0.03, 0.48, 0.13), (x, 0, 0.075), BROWN, bevel=0.008)
        box((0.034, 0.18, 0.035), (x, 0, 0.1), "#2b1a10")


@model("fork")
def fork():
    tube([(0, 0, 0.0), (0, 0, 0.26), (0, 0, 0.4)], [0.045, 0.022, 0.026], STEEL, 10, metal=0.7)
    box((0.18, 0.03, 0.06), (0, 0, 0.43), STEEL, bevel=0.012, metal=0.7)
    for x in (-0.072, -0.024, 0.024, 0.072):
        tube([(x, 0, 0.45), (x, 0, 0.66)], [0.016, 0.008], STEEL, 8, metal=0.7)


@model("cup")
def cup():
    mug(BLUE, BLUE)


@model("tape")
def tape():
    lathe([(0.12, -0.06), (0.26, -0.06), (0.26, 0.06), (0.12, 0.06), (0.12, -0.06)], "#d9b06a", (0, 0, 0.26), 36, rot=(90, 0, 0))
    torus(0.125, 0.018, (0, -0.06, 0.26), WOOD, axis="y")
    mesh([(0.2, -0.06, 0.06), (0.52, -0.06, 0.02), (0.52, 0.06, 0.02), (0.2, 0.06, 0.06)], [(0, 1, 2, 3)], "#ecd09a")
    box((0.1, 0.12, 0.05), (0.14, 0, 0.04), "#d9b06a")


@model("poster")
def poster():
    box((0.55, 0.02, 0.75), (0, 0, 0.39), "#90caf9")
    ball(0.11, (0.12, -0.012, 0.58), YELLOW, scale=(1, 0.1, 1))
    extrude([(-0.27, 0), (0.27, 0), (0.27, 0.2), (0.08, 0.38), (-0.05, 0.22), (-0.14, 0.3), (-0.27, 0.16)], 0.014, GREEN, (0, -0.012, 0.03))
    for x in (-0.24, 0.24):
        for z in (0.04, 0.74):
            ball(0.028, (x, -0.022, z), RED)


@model("barrel")
def barrel():
    profile = [(0, 0), (0.22, 0), (0.27, 0.13), (0.29, 0.3), (0.27, 0.47), (0.22, 0.6), (0, 0.6)]
    lathe(profile, WOOD, sides=20)
    for r, z in ((0.245, 0.06), (0.288, 0.2), (0.288, 0.4), (0.245, 0.54)):
        torus(r, 0.016, (0, 0, z), DARK, sides=20)


@model("comb")
def comb():
    box((0.7, 0.05, 0.11), (0, 0, 0.27), PINK, bevel=0.022)
    for i in range(22):
        box((0.015, 0.035, 0.2), (-0.32 + i * 0.0305, 0, 0.14), PINK)


@model("clothes")
def clothes():
    for i, c in enumerate((BLUE, YELLOW, RED)):
        z = 0.06 + i * 0.11
        box((0.6 - i * 0.04, 0.45, 0.1), (0, 0, z), c, bevel=0.035)
    torus(0.08, 0.018, (0, -0.06, 0.335), WHITE)
    for s in (-1, 1):
        box((0.06, 0.34, 0.015), (s * 0.19, 0, 0.334), "#b0322a")


def shirt(colour, sleeve=1.0):
    pts = [(-0.18, 0), (0.18, 0), (0.18, 0.34), (0.28 + 0.06 * sleeve, 0.27), (0.36 + 0.08 * sleeve, 0.4), (0.2, 0.55), (0.07, 0.57), (0, 0.5), (-0.07, 0.57), (-0.2, 0.55), (-0.36 - 0.08 * sleeve, 0.4), (-0.28 - 0.06 * sleeve, 0.27), (-0.18, 0.34)]
    extrude(pts, 0.1, colour, bevel=0.018)


@model("jacket")
def jacket():
    pts = [(-0.21, 0), (0.21, 0), (0.21, 0.36), (0.3, 0.02), (0.42, 0.05), (0.34, 0.46), (0.2, 0.56), (0.07, 0.58), (-0.07, 0.58), (-0.2, 0.56), (-0.34, 0.46), (-0.42, 0.05), (-0.3, 0.02), (-0.21, 0.36)]
    extrude(pts, 0.12, GREEN, bevel=0.02)
    box((0.015, 0.02, 0.5), (0, -0.063, 0.26), DARK)
    for z in (0.12, 0.24, 0.36):
        ball(0.022, (0.04, -0.065, z), CREAM)
    for s in (-1, 1):
        extrude([(0, 0.42), (s * 0.11, 0.56), (s * 0.02, 0.58)], 0.02, "#2e6b3a", (0, -0.065, 0))
        box((0.11, 0.02, 0.03), (s * 0.11, -0.065, 0.14), "#2e6b3a")


@model("collar")
def collar():
    shirt("#90caf9")
    for s in (-1, 1):
        extrude([(0, 0.48), (s * 0.16, 0.42), (s * 0.13, 0.6), (s * 0.02, 0.57)], 0.04, WHITE, (0, -0.07, 0))


@model("trousers")
def trousers():
    pts = [(-0.21, 0), (-0.05, 0), (0, 0.4), (0.05, 0), (0.21, 0), (0.18, 0.64), (-0.18, 0.64)]
    extrude(pts, 0.11, "#37566e", bevel=0.018)
    box((0.37, 0.13, 0.055), (0, 0, 0.625), "#263c4f", bevel=0.01)
    ball(0.018, (0, -0.07, 0.625), GOLD)


@model("underwear")
def underwear():
    pts = [(-0.3, 0.32), (0.3, 0.32), (0.3, 0.2), (0.11, 0.0), (-0.11, 0.0), (-0.3, 0.2)]
    extrude(pts, 0.14, WHITE, bevel=0.035)
    box((0.6, 0.155, 0.055), (0, 0, 0.3), BLUE, bevel=0.012)


@model("slipper")
def slipper():
    ball(0.2, (0, 0, 0.05), BROWN, scale=(1.8, 1, 0.28), sides=24)
    ball(0.19, (-0.11, 0, 0.11), PINK, scale=(1.2, 1, 0.75), sides=24)
    ball(0.13, (0.11, 0, 0.1), "#7a2f49", scale=(1.2, 1.05, 0.28))
    ball(0.065, (-0.2, 0, 0.26), WHITE)


@model("necklace")
def necklace():
    pts = []
    for i in range(22):
        a = 2 * math.pi * i / 22
        pts.append((0.26 * math.cos(a), 0, 0.42 + 0.26 * math.sin(a)))
    for p in pts:
        ball(0.04, p, WHITE, metal=0.3)
    extrude([(0, -0.1), (0.07, 0), (0, 0.06), (-0.07, 0)], 0.05, RED, (0, 0, 0.08), bevel=0.01)
