"""Key-concept animals, transport and tools the first pass left out."""

import math

from kit import arc, ball, box, cyl, extrude, lathe, mesh, model, rod, text, torus, tube

WHITE, CREAM, DARK, STEEL = "#f4f2ec", "#f3e3c3", "#33363c", "#b8c0c8"
RED, BLUE, GREEN, YELLOW, ORANGE, PINK, PURPLE = "#d9453b", "#3a76c4", "#4a9e57", "#f2c230", "#e8802c", "#e88aa8", "#8a5cb0"
BROWN, TAN, WOOD, GOLD = "#6b4129", "#d8a86a", "#b07a45", "#e0b03a"


def eyes(x, y, z, gap, r=0.022):
    for s in (-1, 1):
        ball(r, (x + s * gap, y, z), DARK, sides=10)


def sitter(body, belly=None, x=0.0):
    """A small four-legged animal sitting, facing front."""
    ball(0.17, (x, 0.02, 0.2), body, scale=(0.95, 1, 1.15), sides=20)
    ball(0.11, (x, -0.11, 0.18), belly or body, scale=(0.8, 0.5, 1.2))
    for s in (-1, 1):
        ball(0.08, (x + s * 0.13, -0.03, 0.08), body, scale=(1, 1.3, 1))
        rod((x + s * 0.06, -0.14, 0.24), (x + s * 0.07, -0.17, 0.035), 0.035, body)
        ball(0.045, (x + s * 0.07, -0.18, 0.035), belly or body, scale=(1, 1.3, 0.8))
    ball(0.15, (x, -0.06, 0.45), body, sides=22)
    ball(0.065, (x, -0.185, 0.41), belly or body, scale=(1.1, 0.8, 0.8))
    ball(0.028, (x, -0.24, 0.43), DARK)
    eyes(x, -0.19, 0.49, 0.062)


@model("pet")
def pet():
    sitter(TAN, CREAM)
    for s in (-1, 1):
        ball(0.07, (s * 0.15, -0.03, 0.49), BROWN, scale=(0.6, 0.8, 1.5), rot=(0, -s * 20, 0))
    torus(0.12, 0.022, (0, -0.05, 0.33), RED)
    ball(0.035, (0, -0.18, 0.31), GOLD)
    tube([(0.05, 0.16, 0.12), (0.22, 0.16, 0.16), (0.3, 0.12, 0.3)], [0.045, 0.035, 0.02], TAN, 8)


@model("squirrel")
def squirrel():
    c = "#c0652b"
    sitter(c, CREAM)
    for s in (-1, 1):
        cyl(0.045, 0.13, (s * 0.085, -0.04, 0.6), c, r2=0, sides=10)
    tube([(0.04, 0.16, 0.1), (0.3, 0.16, 0.16), (0.37, 0.12, 0.42), (0.28, 0.1, 0.66), (0.14, 0.1, 0.66)], [0.05, 0.11, 0.14, 0.11, 0.04], c, 14)
    ball(0.055, (0, -0.22, 0.29), WOOD, scale=(1, 1, 1.25))
    ball(0.057, (0, -0.22, 0.34), BROWN, scale=(1, 1, 0.55))


@model("lamb")
def lamb():
    for i in range(34):
        t, u = i * 2.4, -1 + 2 * (i + 0.5) / 34
        r = math.sqrt(1 - u * u)
        ball(0.085, (0.2 * r * math.cos(t), 0.14 * r * math.sin(t), 0.33 + 0.12 * u), WHITE, sides=10)
    ball(0.19, (0, 0, 0.33), WHITE, scale=(1.2, 0.9, 0.8))
    for x in (-0.13, 0.13):
        for y in (-0.08, 0.08):
            rod((x, y, 0.02), (x, y, 0.24), 0.03, DARK)
    ball(0.11, (-0.29, 0, 0.46), "#4a3f3a", scale=(1, 0.95, 1.05))
    ball(0.075, (-0.27, 0, 0.56), WHITE)
    for s in (-1, 1):
        ball(0.05, (-0.27, s * 0.12, 0.48), "#4a3f3a", scale=(0.6, 1.5, 0.7))
        ball(0.022, (-0.385, s * 0.045, 0.49), WHITE)
        ball(0.011, (-0.403, s * 0.045, 0.49), DARK)
    ball(0.06, (0.27, 0, 0.36), WHITE)


@model("mane")
def mane():
    for r, n, y in ((0.25, 16, 0.02), (0.18, 12, -0.03)):
        for i in range(n):
            a = 2 * math.pi * i / n
            ball(0.09, (r * math.cos(a), y, 0.38 + r * math.sin(a)), "#8d4a1c" if r > 0.2 else "#a85d25", sides=10)
    ball(0.2, (0, -0.06, 0.38), "#e5a84b", scale=(1, 0.75, 1), sides=24)
    ball(0.09, (0, -0.2, 0.31), CREAM, scale=(1.2, 0.8, 0.85))
    ball(0.033, (0, -0.28, 0.35), BROWN)
    eyes(0, -0.195, 0.44, 0.075, 0.025)
    for s in (-1, 1):
        ball(0.055, (s * 0.14, -0.08, 0.56), "#e5a84b")


@model("trunk")
def trunk():
    g = "#9aa1a8"
    ball(0.25, (0, 0.06, 0.62), g, sides=24)
    for s in (-1, 1):
        ball(0.2, (s * 0.32, 0.12, 0.63), g, scale=(1, 0.2, 1.15), sides=18)
    tube([(0, -0.14, 0.58), (0, -0.27, 0.45), (0, -0.3, 0.25), (0, -0.33, 0.11), (0, -0.44, 0.1), (0, -0.48, 0.18)], [0.11, 0.085, 0.066, 0.052, 0.044, 0.038], g, 14)
    eyes(0, -0.175, 0.69, 0.12, 0.028)


@model("horn")
def horn():
    pts, radii = [], []
    for i in range(31):
        t = i / 30
        a = math.radians(200 - 250 * t)
        pts.append((0.3 * math.cos(a), 0.12 * t, 0.32 + 0.3 * math.sin(a)))
        radii.append(0.13 * (1 - t) + 0.012)
    tube(pts, radii, "#d9c49a", 14)


@model("beak")
def beak():
    ball(0.24, (0, 0.05, 0.3), BLUE, sides=24)
    tube([(0, -0.14, 0.31), (0, -0.3, 0.3), (0, -0.45, 0.26)], [0.12, 0.07, 0.008], ORANGE, 14)
    tube([(0, -0.14, 0.23), (0, -0.28, 0.21), (0, -0.37, 0.215)], [0.07, 0.045, 0.008], "#d96a0b", 12)
    eyes(0, -0.14, 0.41, 0.1, 0.032)


@model("insect")
def insect():
    ball(0.13, (0, 0.12, 0.2), GREEN, scale=(0.9, 1.4, 0.8), sides=20)
    ball(0.085, (0, -0.08, 0.2), "#33691e")
    ball(0.075, (0, -0.2, 0.21), GREEN)
    eyes(0, -0.26, 0.24, 0.045, 0.022)
    for s in (-1, 1):
        for y in (-0.1, 0.0, 0.11):
            tube([(s * 0.05, y, 0.18), (s * 0.19, y * 1.4, 0.24), (s * 0.27, y * 1.8, 0.012)], 0.016, DARK, 8)
        tube([(s * 0.03, -0.23, 0.26), (s * 0.09, -0.3, 0.38), (s * 0.15, -0.34, 0.4)], 0.01, DARK, 6)


@model("shell")
def shell():
    for i in range(9):
        a = math.radians(20 + i * 17.5)
        end = (0.36 * math.cos(a), 0, 0.08 + 0.36 * math.sin(a))
        tube([(0, 0, 0.08), (end[0] * 0.6, -0.04, 0.08 + (end[2] - 0.08) * 0.6), end], [0.025, 0.055, 0.062], ("#f4a9a0", "#f8c3b8")[i % 2], 10)
        ball(0.062, end, ("#f4a9a0", "#f8c3b8")[i % 2], sides=10)
    box((0.2, 0.08, 0.09), (0, 0, 0.05), "#f4a9a0", bevel=0.025)


def wheel(x, y, z, r, t=0.05):
    torus(r, t / 2, (x, y, z), DARK, axis="y", sides=32)
    cyl(r * 0.18, t, (x, y, z), STEEL, axis="y")
    for i in range(8):
        a = i * math.pi / 4
        rod((x, y, z), (x + r * math.cos(a), y, z + r * math.sin(a)), 0.006, STEEL)


@model("bike")
def bike():
    for x in (-0.34, 0.34):
        wheel(x, 0, 0.24, 0.23)
    bb, seat, head = (-0.02, 0, 0.22), (-0.11, 0, 0.55), (0.23, 0, 0.53)
    for a, b in ((bb, seat), (bb, head), (seat, head), ((-0.34, 0, 0.24), bb), ((-0.34, 0, 0.24), seat), (head, (0.34, 0, 0.24)), (head, (0.21, 0, 0.66)), (seat, (-0.13, 0, 0.62))):
        rod(a, b, 0.022, RED)
    ball(0.055, (-0.13, 0, 0.63), DARK, scale=(1.6, 0.8, 0.5))
    rod((0.21, -0.13, 0.67), (0.21, 0.13, 0.67), 0.018, DARK)
    torus(0.06, 0.012, bb, DARK, axis="y")


@model("plane")
def plane():
    tube([(-0.5, 0, 0.3), (-0.42, 0, 0.3), (0.3, 0, 0.3), (0.55, 0, 0.36)], [0.03, 0.12, 0.11, 0.035], WHITE, 18)
    ball(0.06, (-0.43, 0, 0.34), BLUE, scale=(1.4, 1.5, 0.9))
    for s in (-1, 1):
        mesh([(-0.16, s * 0.08, 0.27), (0.08, s * 0.08, 0.27), (0.14, s * 0.62, 0.3), (0.02, s * 0.62, 0.3)], [(0, 1, 2, 3)], BLUE)
        mesh([(0.34, s * 0.04, 0.34), (0.5, s * 0.03, 0.35), (0.56, s * 0.22, 0.36), (0.49, s * 0.22, 0.36)], [(0, 1, 2, 3)], BLUE)
        cyl(0.05, 0.16, (-0.06, s * 0.28, 0.22), STEEL, axis="x")
        for i in range(5):
            ball(0.022, (-0.26 + i * 0.1, s * 0.108, 0.33), "#4fb3e8")
    extrude([(0.34, 0), (0.54, 0), (0.6, 0.24), (0.5, 0.24)], 0.025, RED, (0, 0, 0.37))


def wheels(xs, r, width):
    for x in xs:
        for s in (-1, 1):
            cyl(r, 0.07, (x, s * width, r), DARK, axis="y", sides=20)
            cyl(r * 0.45, 0.08, (x, s * width, r), STEEL, axis="y")


@model("van")
def van():
    extrude([(-0.48, 0.09), (0.48, 0.09), (0.48, 0.55), (-0.26, 0.55), (-0.4, 0.38), (-0.48, 0.34)], 0.38, WHITE, bevel=0.035)
    extrude([(-0.385, 0.36), (-0.265, 0.5), (-0.14, 0.5), (-0.14, 0.36)], 0.392, "#4fb3e8")
    box((0.54, 0.392, 0.06), (0.17, 0, 0.27), BLUE)
    wheels((-0.3, 0.3), 0.11, 0.18)


@model("engine")
def engine():
    box((0.55, 0.3, 0.28), (0, 0, 0.3), "#6d7b85", bevel=0.035)
    for i in range(4):
        x = -0.19 + i * 0.127
        cyl(0.055, 0.14, (x, 0, 0.5), STEEL)
        for z in (0.48, 0.52):
            torus(0.058, 0.009, (x, 0, z), "#8d99a6", sides=16)
        ball(0.03, (x, 0, 0.58), RED)
        tube([(x, 0, 0.6), (x, 0.12, 0.66), (x, 0.17, 0.44)], 0.012, DARK, 6)
    cyl(0.15, 0.05, (-0.31, 0, 0.28), DARK, axis="x")
    for z, r in ((0.28, 0.1), (0.44, 0.05)):
        cyl(r, 0.07, (-0.34, 0, z), STEEL, axis="x")
    box((0.5, 0.24, 0.07), (0, 0, 0.13), DARK)


def cog(x, z, r, colour, y=0.0, teeth=12, depth=0.08):
    pts = []
    for i in range(teeth * 4):
        a = 2 * math.pi * i / (teeth * 4)
        k = r if i % 4 < 2 else r * 0.78
        pts.append((k * math.cos(a), k * math.sin(a)))
    extrude(pts, depth, colour, (x, y, z))
    cyl(r * 0.25, depth + 0.03, (x, y, z), DARK, axis="y")


@model("machine")
def machine():
    box((0.82, 0.36, 0.5), (0, 0.06, 0.29), BLUE, bevel=0.035)
    cog(-0.2, 0.33, 0.16, YELLOW, -0.14)
    cog(0.04, 0.2, 0.12, ORANGE, -0.14, 10)
    for i, c in enumerate((RED, GREEN, WHITE)):
        cyl(0.028, 0.04, (0.2 + i * 0.08, -0.13, 0.43), c, axis="y")
    cyl(0.065, 0.25, (0.24, 0.1, 0.66), STEEL)
    cyl(0.085, 0.04, (0.24, 0.1, 0.8), STEEL)
    lathe([(0.05, 0.53), (0.15, 0.72), (0.13, 0.72), (0.035, 0.53)], STEEL, (-0.2, 0.08, 0), 20)


@model("computer")
def computer():
    box((0.64, 0.05, 0.42), (0, 0.12, 0.42), DARK, bevel=0.012)
    box((0.57, 0.02, 0.35), (0, 0.092, 0.42), "#4fb3e8")
    box((0.3, 0.012, 0.2), (-0.07, 0.078, 0.45), WHITE)
    box((0.3, 0.014, 0.035), (-0.07, 0.077, 0.54), BLUE)
    rod((0, 0.13, 0.02), (0, 0.13, 0.23), 0.035, STEEL)
    box((0.26, 0.18, 0.025), (0, 0.13, 0.0125), STEEL)
    box((0.5, 0.18, 0.03), (-0.04, -0.17, 0.015), STEEL, bevel=0.008)
    for i in range(10):
        for j in range(4):
            box((0.036, 0.032, 0.012), (-0.25 + i * 0.046, -0.23 + j * 0.04, 0.035), WHITE)
    ball(0.05, (0.31, -0.17, 0.02), STEEL, scale=(0.8, 1.3, 0.6))


@model("paint")
def paint():
    cyl(0.2, 0.34, (-0.05, 0, 0.17), STEEL, sides=28)
    cyl(0.185, 0.02, (-0.05, 0, 0.34), RED, sides=28)
    tube([(-0.05, -0.17, 0.34), (-0.05, -0.215, 0.3), (-0.05, -0.215, 0.14)], [0.05, 0.035, 0.018], RED, 10)
    box((0.3, 0.015, 0.14), (-0.05, -0.198, 0.12), RED)
    rod((0.2, -0.18, 0.04), (0.52, -0.05, 0.04), 0.026, WOOD)
    box((0.1, 0.09, 0.05), (0.19, -0.185, 0.04), STEEL, rot=(0, 0, 22))
    box((0.13, 0.1, 0.045), (0.09, -0.23, 0.04), RED, rot=(0, 0, 22), bevel=0.012)


@model("pipe")
def pipe():
    tube([(-0.5, 0, 0.09), (0.05, 0, 0.09), (0.18, 0, 0.13), (0.25, 0, 0.25), (0.25, 0, 0.62)], 0.085, GREEN, 18)
    for x, z, ax in ((-0.48, 0.09, "x"), (0.02, 0.09, "x"), (0.25, 0.28, "z"), (0.25, 0.61, "z")):
        cyl(0.105, 0.055, (x, 0, z), "#2e7d32", axis=ax, sides=20)


def hexagon(r):
    return [(r * math.cos(i * math.pi / 3), r * math.sin(i * math.pi / 3)) for i in range(6)]


@model("bolt")
def bolt():
    extrude(hexagon(0.17), 0.11, STEEL, (0, 0, 0.7), plane="xy", metal=0.7)
    cyl(0.075, 0.65, (0, 0, 0.33), STEEL, metal=0.7)
    for i in range(10):
        torus(0.077, 0.013, (0, 0, 0.04 + i * 0.033), "#8d99a6", metal=0.7, sides=20)


@model("screw")
def screw():
    lathe([(0, 0), (0.04, 0.1), (0.05, 0.58), (0.15, 0.68), (0.15, 0.73), (0, 0.73)], STEEL, metal=0.7)
    pts = []
    for i in range(121):
        t = i / 120
        a = t * 8 * 2 * math.pi
        r = 0.04 + 0.02 * min(1, t * 3)
        pts.append((r * math.cos(a), r * math.sin(a), 0.07 + 0.47 * t))
    tube(pts, 0.012, "#8d99a6", 6, metal=0.7)
    for w, d in ((0.18, 0.035), (0.035, 0.18)):
        box((w, d, 0.02), (0, 0, 0.732), DARK)


@model("net")
def net():
    for i in range(9):
        k = -1 + i / 4
        half = 0.32 * math.sqrt(max(0.05, 1 - k * k * 0.9))
        for turn in (0, 1):
            pts = []
            for j in range(11):
                v = -half + 2 * half * j / 10
                u = 0.32 * k
                x, y = (u, v) if turn else (v, u)
                pts.append((x, y, 0.5 - 0.34 * max(0, 1 - (x * x + y * y) / 0.1024)))
            tube(pts, 0.006, WHITE, 5)
    torus(0.32, 0.028, (0, 0, 0.5), BLUE, sides=40)
    tube([(0.31, 0, 0.5), (0.85, 0, 0.5)], 0.028, WOOD, 10)


@model("tool")
def tool():
    box((0.62, 0.26, 0.24), (0, 0, 0.12), RED, bevel=0.03)
    for x in (-0.22, 0.22):
        rod((x, 0, 0.22), (x, 0, 0.42), 0.022, DARK)
    rod((-0.22, 0, 0.42), (0.22, 0, 0.42), 0.028, DARK)
    rod((-0.12, -0.06, 0.2), (-0.12, -0.06, 0.55), 0.024, WOOD)
    box((0.17, 0.07, 0.08), (-0.12, -0.06, 0.57), STEEL, metal=0.6)
    rod((0.13, 0.05, 0.2), (0.16, 0.05, 0.5), 0.028, STEEL)
    torus(0.055, 0.025, (0.167, 0.05, 0.56), STEEL, axis="y", sides=8)


@model("sword")
def sword():
    extrude([(-0.055, 0.3), (0.055, 0.3), (0.055, 0.95), (0, 1.07), (-0.055, 0.95)], 0.025, "#dfe6ec", bevel=0.006, metal=0.6)
    box((0.34, 0.06, 0.06), (0, 0, 0.28), GOLD, bevel=0.012)
    cyl(0.038, 0.2, (0, 0, 0.16), BROWN)
    ball(0.06, (0, 0, 0.05), GOLD)


@model("wire")
def wire():
    pts = []
    for i in range(161):
        t = i / 160
        a = t * 4 * 2 * math.pi
        pts.append((0.22 * math.cos(a) + 0.03 * t, 0.22 * math.sin(a), 0.025 + 0.07 * t))
    pts += [(0.34, -0.06, 0.04), (0.46, -0.2, 0.025)]
    tube(pts, 0.018, "#c0562f", 8)
    tube([(0.46, -0.2, 0.025), (0.54, -0.28, 0.025)], 0.008, "#e8a060", 6)
