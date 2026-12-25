"""Key-concept places, nature, materials, toys, animals, transport, tools and shapes the first pass left out. A place is
one small scene on its own patch of ground."""

import math

from kc_actions import person
from kit import arc, ball, box, cyl, extrude, lathe, mesh, model, rod, star_outline, text, torus, tube

WHITE, CREAM, DARK, STEEL = "#f4f2ec", "#f3e3c3", "#33363c", "#b8c0c8"
RED, BLUE, GREEN, YELLOW, ORANGE, PINK, PURPLE = "#d9453b", "#3a76c4", "#4a9e57", "#f2c230", "#e8802c", "#e88aa8", "#8a5cb0"
BROWN, TAN, WOOD, LEAF, GRASS, WATER, ROAD = "#6b4129", "#d8a86a", "#b07a45", "#2e7d32", "#7cb342", "#4fb3e8", "#5f676e"


def ground(colour=GRASS, w=1.2, d=1.0):
    box((w, d, 0.05), (0, 0, 0.0), colour, bevel=0.015)


def tree(x, y, h=0.5):
    cyl(h * 0.07, h * 0.45, (x, y, h * 0.22), BROWN)
    ball(h * 0.27, (x, y, h * 0.66), LEAF, scale=(1, 1, 1.2), sides=12)


def house(x, y, w, h, wall=CREAM, roof=RED, door=True):
    box((w, w * 0.8, h), (x, y, h / 2), wall)
    extrude([(-w * 0.6, 0), (w * 0.6, 0), (0, w * 0.45)], w * 0.9, roof, (x, y, h - 0.005))
    if door:
        box((w * 0.2, 0.02, h * 0.55), (x, y - w * 0.4, h * 0.27), BROWN)


def windows(x, y, w, z, cols=2, colour=WATER):
    for i in range(cols):
        box((w / (cols * 2), 0.02, w / (cols * 2)), (x - w / 2 + w * (i + 0.5) / cols, y, z), colour)


def room(floor=WOOD, wall=CREAM):
    box((1.1, 0.9, 0.05), (0, 0, 0), floor)
    box((1.1, 0.05, 0.75), (0, 0.45, 0.375), wall)
    box((0.05, 0.9, 0.75), (-0.55, 0, 0.375), "#e8d3a8")


@model("wall")
def wall():
    box((1.0, 0.16, 0.66), (0, 0, 0.33), "#d9d2c5")
    for row in range(6):
        off = 0.08 if row % 2 else 0
        for i in range(6 if row % 2 else 7):
            a = max(-0.5, -0.56 + off + i * 0.16)
            b = min(0.5, -0.56 + off + i * 0.16 + 0.145)
            if b - a > 0.02:
                box((b - a, 0.19, 0.092), ((a + b) / 2, 0, 0.056 + row * 0.108), "#b5523b", bevel=0.008)


@model("kitchen")
def kitchen():
    room("#cfd8dc")
    box((0.62, 0.26, 0.3), (-0.2, 0.3, 0.17), BLUE)
    box((0.64, 0.28, 0.04), (-0.2, 0.3, 0.34), WHITE)
    for x in (-0.38, -0.24):
        torus(0.05, 0.012, (x, 0.27, 0.368), DARK)
    cyl(0.07, 0.1, (-0.38, 0.27, 0.43), RED)
    box((0.22, 0.26, 0.6), (0.34, 0.3, 0.32), WHITE, bevel=0.025)
    rod((0.27, 0.16, 0.32), (0.27, 0.16, 0.5), 0.014, STEEL)


@model("garden")
def garden():
    ground(GRASS)
    for x in (-0.54, -0.36, -0.18, 0.0, 0.18, 0.36, 0.54):
        box((0.07, 0.025, 0.24), (x, 0.46, 0.14), WHITE)
    box((1.12, 0.015, 0.035), (0, 0.475, 0.15), WHITE)
    tree(-0.34, 0.2, 0.62)
    for i, (x, y) in enumerate(((0.1, -0.1), (0.3, 0.05), (0.42, -0.25), (0.14, 0.24), (-0.14, -0.28), (-0.38, -0.18))):
        rod((x, y, 0), (x, y, 0.13), 0.012, LEAF)
        c = (RED, YELLOW, PINK, PURPLE)[i % 4]
        for a in range(5):
            t = a * 2 * math.pi / 5
            ball(0.035, (x + 0.042 * math.cos(t), y + 0.042 * math.sin(t), 0.14), c, scale=(1, 1, 0.5))
        ball(0.026, (x, y, 0.152), ORANGE)


def car(x, y, colour=RED):
    box((0.2, 0.11, 0.055), (x, y, 0.08), colour, bevel=0.02)
    box((0.1, 0.1, 0.05), (x - 0.01, y, 0.125), WATER, bevel=0.015)
    for dx in (-0.06, 0.06):
        cyl(0.032, 0.13, (x + dx, y, 0.056), DARK, axis="y")


@model("road")
def road():
    ground(GRASS)
    box((1.2, 0.5, 0.02), (0, 0, 0.03), ROAD)
    for x in (-0.45, -0.15, 0.15, 0.45):
        box((0.16, 0.025, 0.012), (x, 0, 0.042), WHITE)
    car(-0.25, -0.12)
    tree(0.3, 0.38, 0.35)


def bench(x, y):
    box((0.3, 0.1, 0.025), (x, y, 0.12), WOOD)
    box((0.3, 0.025, 0.09), (x, y + 0.06, 0.19), WOOD)
    for dx in (-0.12, 0.12):
        box((0.025, 0.1, 0.12), (x + dx, y, 0.065), DARK)
        box((0.025, 0.025, 0.1), (x + dx, y + 0.055, 0.15), DARK)


@model("park")
def park():
    ground(GRASS)
    cyl(0.24, 0.015, (0.24, -0.14, 0.03), WATER, sides=28)
    tree(-0.38, 0.28, 0.66)
    tree(0.36, 0.32, 0.5)
    bench(-0.2, -0.2)
    ball(0.05, (0.2, -0.14, 0.07), WHITE, scale=(1.3, 1, 0.8))
    ball(0.028, (0.15, -0.14, 0.12), WHITE)
    ball(0.018, (0.12, -0.14, 0.115), ORANGE, scale=(1.6, 1, 0.6))


@model("city")
def city():
    ground(ROAD)
    for x, y, w, h, c in ((-0.38, 0.2, 0.24, 0.85, BLUE), (-0.08, 0.28, 0.24, 1.15, STEEL), (0.24, 0.18, 0.26, 0.68, ORANGE), (0.46, 0.3, 0.18, 0.95, PURPLE), (-0.3, -0.2, 0.24, 0.45, RED), (0.16, -0.2, 0.3, 0.34, CREAM)):
        box((w, w, h), (x, y, h / 2), c)
        for k in range(int(h / 0.16)):
            windows(x, y - w / 2, w, 0.1 + k * 0.15, 3, "#fff59d")


@model("pool")
def pool():
    ground("#e0d3b8")
    box((0.78, 0.6, 0.02), (0, 0, 0.032), WATER)
    for y in (-0.33, 0.33):
        box((0.9, 0.06, 0.09), (0, y, 0.06), WHITE, bevel=0.015)
    for x in (-0.42, 0.42):
        box((0.06, 0.6, 0.09), (x, 0, 0.06), WHITE, bevel=0.015)
    for x in (0.24, 0.38):
        tube([(x, -0.22, 0.05), (x, -0.26, 0.24), (x, -0.36, 0.24), (x, -0.4, 0.03)], 0.012, STEEL, 8)
    torus(0.09, 0.035, (-0.15, 0.05, 0.065), RED)


def books(x, y, z, n, w=0.36):
    at = x - w / 2
    for i in range(n):
        t, h = 0.035 + (i % 3) * 0.008, 0.12 + (i * 7 % 4) * 0.012
        box((t, 0.11, h), (at + t / 2, y, z + h / 2), (RED, BLUE, GREEN, YELLOW, PURPLE)[i % 5])
        at += t + 0.004


@model("library")
def library():
    room("#a1887f")
    for x in (-0.27, 0.27):
        box((0.46, 0.02, 0.68), (x, 0.41, 0.36), BROWN)
        for k in range(3):
            box((0.46, 0.14, 0.025), (x, 0.35, 0.06 + k * 0.21), WOOD)
            books(x, 0.35, 0.07 + k * 0.21, 8, 0.4)
    box((0.3, 0.2, 0.03), (0.1, -0.1, 0.2), WOOD)
    for x in (-0.02, 0.22):
        box((0.03, 0.16, 0.18), (x, -0.1, 0.1), WOOD)
    for s in (-1, 1):
        box((0.11, 0.13, 0.012), (0.1 + s * 0.056, -0.1, 0.23), WHITE, rot=(0, -s * 10, 0))


@model("bathroom")
def bathroom():
    room("#b3e5fc", "#e1f5fe")
    box((0.62, 0.32, 0.18), (-0.2, 0.25, 0.14), WHITE, bevel=0.07)
    box((0.5, 0.22, 0.02), (-0.2, 0.25, 0.225), WATER, bevel=0.008)
    for x, y in ((-0.32, 0.22), (-0.24, 0.27), (-0.17, 0.21)):
        ball(0.045, (x, y, 0.25), WHITE)
    cyl(0.07, 0.15, (0.34, 0.18, 0.1), WHITE, r2=0.1)
    torus(0.085, 0.022, (0.34, 0.18, 0.19), "#cfd8dc")
    box((0.2, 0.1, 0.2), (0.34, 0.37, 0.28), WHITE, bevel=0.025)
    box((0.2, 0.02, 0.24), (0.1, 0.415, 0.52), STEEL, bevel=0.008)


@model("tower")
def tower():
    ground()
    cyl(0.22, 0.95, (0, 0, 0.47), "#bdaa8b", r2=0.18, sides=20)
    cyl(0.25, 0.1, (0, 0, 0.98), "#bdaa8b", sides=20)
    for i in range(10):
        a = i * 2 * math.pi / 10
        box((0.08, 0.08, 0.1), (0.21 * math.cos(a), 0.21 * math.sin(a), 1.07), "#bdaa8b", rot=(0, 0, math.degrees(a)))
    cyl(0.2, 0.34, (0, 0, 1.2), RED, r2=0, sides=20)
    box((0.11, 0.03, 0.18), (0, -0.215, 0.11), BROWN)
    for z in (0.45, 0.7):
        box((0.06, 0.03, 0.11), (0, -0.2, z), DARK)


@model("farm")
def farm():
    ground()
    house(-0.25, 0.2, 0.42, 0.34, "#c0392b", "#7a2e22")
    cyl(0.11, 0.6, (0.16, 0.28, 0.3), STEEL)
    ball(0.11, (0.16, 0.28, 0.6), RED, scale=(1, 1, 0.7))
    for x in (0.02, 0.2, 0.38, 0.54):
        box((0.025, 0.025, 0.14), (x, -0.38, 0.08), WOOD)
    for z in (0.08, 0.13):
        box((0.56, 0.015, 0.018), (0.28, -0.38, z), WOOD)
    ball(0.11, (0.3, -0.14, 0.16), WHITE, scale=(1.4, 0.9, 0.9))
    ball(0.065, (0.47, -0.16, 0.22), WHITE)
    ball(0.04, (0.51, -0.18, 0.2), PINK)
    ball(0.05, (0.27, -0.2, 0.21), DARK, scale=(1.3, 0.7, 0.8))
    for x in (0.21, 0.39):
        for y in (-0.19, -0.09):
            rod((x, y, 0.02), (x, y, 0.12), 0.022, WHITE)


def stall(x, colour):
    box((0.34, 0.26, 0.2), (x, 0, 0.1), WOOD)
    for dx in (-0.16, 0.16):
        rod((x + dx, 0.11, 0.1), (x + dx, 0.11, 0.55), 0.015, BROWN)
        rod((x + dx, -0.11, 0.1), (x + dx, -0.11, 0.47), 0.015, BROWN)
    for i in range(5):
        box((0.076, 0.36, 0.025), (x - 0.152 + i * 0.076, 0, 0.53), (colour, WHITE)[i % 2], rot=(19, 0, 0))
    for i in range(8):
        ball(0.04, (x - 0.11 + (i % 4) * 0.073, -0.06 + (i // 4) * 0.09, 0.23), (RED, ORANGE, GREEN, YELLOW)[(i + int(x > 0)) % 4])


@model("market")
def market():
    ground("#cfc3ad")
    stall(-0.27, RED)
    stall(0.27, BLUE)


@model("playground")
def playground():
    ground("#e0c48f")
    for x in (-0.52, -0.1):
        for y in (-0.14, 0.14):
            rod((x, y, 0), (x, 0, 0.55), 0.022, RED)
    rod((-0.52, 0, 0.55), (-0.1, 0, 0.55), 0.022, RED)
    for x in (-0.4, -0.22):
        rod((x, 0, 0.55), (x, 0, 0.17), 0.007, DARK)
    box((0.22, 0.1, 0.025), (-0.31, 0, 0.165), BLUE)
    box((0.16, 0.18, 0.025), (0.16, 0.16, 0.38), YELLOW)
    mesh([(0.09, 0.08, 0.39), (0.23, 0.08, 0.39), (0.23, -0.36, 0.04), (0.09, -0.36, 0.04)], [(0, 1, 2, 3)], BLUE)
    for x in (0.09, 0.23):
        rod((x, 0.08, 0.39), (x, -0.36, 0.05), 0.014, YELLOW)
        rod((x, 0.22, 0.0), (x, 0.22, 0.38), 0.016, YELLOW)
    for z in (0.1, 0.19, 0.28):
        rod((0.09, 0.22, z), (0.23, 0.22, z), 0.011, YELLOW)


@model("zoo")
def zoo():
    ground()
    for x in (-0.48, -0.16, 0.16, 0.48):
        box((0.05, 0.05, 0.55), (x, -0.4, 0.28), BROWN)
    box((1.02, 0.06, 0.14), (0, -0.4, 0.62), WOOD, bevel=0.015)
    text("ZOO", 0.13, 0.02, (0, -0.44, 0.62), WHITE)
    ball(0.16, (-0.2, 0.15, 0.26), "#9e9e9e", scale=(1.3, 0.9, 1))
    ball(0.12, (0.03, 0.1, 0.36), "#9e9e9e")
    tube([(0.12, 0.06, 0.34), (0.19, 0.02, 0.2), (0.24, 0.0, 0.1)], [0.05, 0.035, 0.025], "#9e9e9e", 10)
    for x in (-0.31, -0.09):
        for y in (0.08, 0.22):
            cyl(0.045, 0.2, (x, y, 0.11), "#9e9e9e")
    tree(0.4, 0.28, 0.5)


def columns(z0, n=4):
    for i in range(n):
        x = -0.36 + i * 0.72 / (n - 1)
        cyl(0.05, 0.46, (x, -0.2, z0 + 0.23), WHITE)


@model("museum")
def museum():
    for i in range(3):
        box((1.0 - i * 0.07, 0.66 - i * 0.07, 0.04), (0, 0, 0.02 + i * 0.04), "#cfc9bd")
    box((0.82, 0.3, 0.46), (0, 0.11, 0.35), "#e8e2d4")
    columns(0.12)
    box((0.92, 0.6, 0.07), (0, 0, 0.615), WHITE)
    extrude([(-0.46, 0), (0.46, 0), (0, 0.22)], 0.6, "#e8e2d4", (0, 0, 0.645))
    box((0.16, 0.03, 0.3), (0, -0.045, 0.27), BROWN)


def awning(z, w, colour):
    n = 7
    for i in range(n):
        box((w / n, 0.18, 0.025), (-w / 2 + w * (i + 0.5) / n, -0.34, z), (colour, WHITE)[i % 2], rot=(22, 0, 0))


def shopfront(wall_colour, awning_colour):
    ground("#cfc3ad")
    box((0.82, 0.5, 0.62), (0, 0, 0.33), wall_colour)
    box((0.86, 0.54, 0.06), (0, 0, 0.66), BROWN)
    box((0.42, 0.02, 0.28), (-0.14, -0.255, 0.22), "#b3e5fc")
    box((0.17, 0.02, 0.36), (0.26, -0.255, 0.2), BROWN)
    awning(0.45, 0.82, awning_colour)


@model("restaurant")
def restaurant():
    shopfront(CREAM, RED)
    cyl(0.16, 0.03, (0, -0.25, 0.85), WHITE, axis="y", sides=28)
    rod((-0.05, -0.28, 0.76), (-0.05, -0.28, 0.94), 0.014, DARK)
    for dx in (-0.075, -0.025):
        rod((dx, -0.28, 0.9), (dx, -0.28, 0.95), 0.007, DARK)
    rod((0.05, -0.28, 0.76), (0.05, -0.28, 0.88), 0.014, DARK)
    ball(0.028, (0.05, -0.28, 0.91), DARK, scale=(1, 0.4, 1.8))


@model("cafe")
def cafe():
    shopfront("#d7ccc8", GREEN)
    cyl(0.1, 0.16, (0, -0.12, 0.79), WHITE)
    cyl(0.085, 0.02, (0, -0.12, 0.87), BROWN)
    torus(0.05, 0.018, (0.12, -0.12, 0.79), WHITE, axis="y")
    cyl(0.11, 0.06, (-0.25, -0.38, 0.19), RED)
    rod((-0.25, -0.38, 0.0), (-0.25, -0.38, 0.17), 0.016, DARK)


@model("ceiling")
def ceiling():
    room()
    box((1.1, 0.9, 0.05), (0, 0, 0.775), "#90caf9")
    rod((0, 0, 0.75), (0, 0, 0.6), 0.008, DARK)
    cyl(0.12, 0.1, (0, 0, 0.56), YELLOW, r2=0.04)


@model("stairs")
def stairs():
    for i in range(6):
        h = 0.1 * (i + 1)
        box((0.14, 0.5, h), (-0.35 + i * 0.14, 0, h / 2), WOOD)
        box((0.15, 0.51, 0.02), (-0.35 + i * 0.14, 0, h), BROWN)


@model("ball")
def ball_toy():
    ball(0.25, (0, 0, 0.25), RED, sides=28)
    torus(0.248, 0.022, (0, 0, 0.25), YELLOW, sides=40)
    torus(0.248, 0.022, (0, 0, 0.25), WHITE, axis="x", sides=40)


@model("slide")
def slide():
    box((0.24, 0.28, 0.03), (0.2, 0, 0.55), YELLOW)
    mesh([(0.09, -0.12, 0.56), (0.09, 0.12, 0.56), (-0.55, 0.12, 0.05), (-0.55, -0.12, 0.05)], [(0, 1, 2, 3)], RED)
    for y in (-0.13, 0.13):
        tube([(0.09, y, 0.6), (-0.45, y, 0.16), (-0.6, y, 0.08)], 0.022, BLUE, 8)
        rod((0.31, y, 0), (0.31, y, 0.7), 0.022, BLUE)
        rod((0.45, y, 0), (0.31, y, 0.55), 0.018, BLUE)
    for i in range(1, 4):
        t = i / 4
        rod((0.45 - 0.14 * t, -0.13, 0.55 * t), (0.45 - 0.14 * t, 0.13, 0.55 * t), 0.015, BLUE)


@model("toy")
def toy():
    for x, z, c, letter in ((-0.14, 0.12, RED, "A"), (0.14, 0.12, BLUE, "B"), (0.0, 0.36, YELLOW, "C")):
        box((0.24, 0.24, 0.24), (x, 0, z), c, bevel=0.025)
        text(letter, 0.15, 0.015, (x, -0.125, z), WHITE)


@model("piano")
def piano():
    box((0.82, 0.3, 0.55), (0, 0.1, 0.35), "#24201e", bevel=0.015)
    box((0.82, 0.22, 0.07), (0, -0.13, 0.33), "#24201e")
    for i in range(14):
        box((0.049, 0.18, 0.02), (-0.338 + i * 0.052, -0.14, 0.374), WHITE)
        if i % 7 not in (2, 6):
            box((0.03, 0.1, 0.025), (-0.312 + i * 0.052, -0.1, 0.39), "#111111")
    for x in (-0.37, 0.37):
        box((0.06, 0.06, 0.3), (x, -0.2, 0.15), "#24201e")


@model("maze")
def maze():
    box((0.92, 0.92, 0.03), (0, 0, 0.015), CREAM)
    s = 0.14
    walls = [(0, 0, 6, 0), (0, 6, 6, 6), (0, 1, 0, 6), (6, 0, 6, 5), (1, 0, 1, 2), (1, 2, 3, 2), (2, 1, 5, 1), (5, 1, 5, 3), (4, 2, 4, 4), (2, 3, 4, 3), (1, 3, 1, 5), (1, 5, 3, 5), (3, 4, 3, 5), (4, 4, 4, 5), (4, 5, 6, 5), (5, 4, 6, 4), (2, 3, 2, 4)]
    for x0, y0, x1, y1 in walls:
        w, d = abs(x1 - x0) * s + 0.035, abs(y1 - y0) * s + 0.035
        box((w, d, 0.1), (((x0 + x1) / 2 - 3) * s, ((y0 + y1) / 2 - 3) * s, 0.08), GREEN)
    ball(0.045, (-0.35, -0.35, 0.075), RED)


@model("doll")
def doll():
    cyl(0.24, 0.34, (0, 0, 0.3), PINK, r2=0.08)
    for s in (-1, 1):
        rod((s * 0.07, 0, 0.14), (s * 0.07, 0, 0.04), 0.035, CREAM)
        ball(0.055, (s * 0.075, -0.03, 0.04), RED, scale=(1, 1.4, 0.7))
        rod((s * 0.08, 0, 0.42), (s * 0.24, 0, 0.3), 0.032, CREAM)
        ball(0.038, (s * 0.25, 0, 0.29), CREAM)
        ball(0.08, (s * 0.2, 0.02, 0.62), ORANGE)
        ball(0.022, (s * 0.065, -0.17, 0.64), DARK)
        ball(0.026, (s * 0.11, -0.155, 0.58), RED, scale=(1, 0.3, 1))
    ball(0.18, (0, 0, 0.62), CREAM, sides=24)
    ball(0.19, (0, 0.04, 0.66), ORANGE)
    torus(0.085, 0.02, (0, 0, 0.45), WHITE)


@model("stick")
def stick():
    tube([(-0.5, 0, 0.05), (-0.2, 0.02, 0.06), (0.1, -0.02, 0.05), (0.5, 0.01, 0.06)], [0.045, 0.042, 0.038, 0.026], BROWN, 8)
    tube([(-0.15, 0.01, 0.058), (-0.02, -0.14, 0.09)], [0.028, 0.012], BROWN, 8)
    tube([(0.2, -0.015, 0.053), (0.32, 0.12, 0.08)], [0.022, 0.01], BROWN, 8)


@model("sea")
def sea():
    box((1.1, 0.85, 0.14), (0, 0, 0.07), "#1976d2", bevel=0.04)
    for row, y in enumerate((-0.27, -0.02, 0.23)):
        pts = [(-0.5 + i * 0.05, y + 0.035 * math.sin(i * 1.25 + row * 2), 0.15) for i in range(21)]
        tube(pts, 0.028, WATER, 8)
    for x, y in ((-0.2, -0.27), (0.25, 0.23)):
        ball(0.05, (x, y, 0.17), WHITE, scale=(2, 0.7, 0.6))
    extrude([(0, 0), (0.18, 0), (0, 0.28)], 0.02, WHITE, (0.1, 0.02, 0.2))
    extrude([(-0.1, 0), (0.22, 0), (0.17, 0.07), (-0.06, 0.07)], 0.1, RED, (0.06, 0.02, 0.13))


@model("hole")
def hole():
    box((0.9, 0.8, 0.06), (0, 0, 0.03), GRASS, bevel=0.015)
    cyl(0.25, 0.02, (0, 0, 0.066), "#3e2a1c", sides=32)
    cyl(0.17, 0.022, (0, 0.035, 0.07), "#150d08", sides=32)
    torus(0.26, 0.035, (0, 0, 0.07), BROWN, sides=32)
    ball(0.16, (0.34, 0.2, 0.08), BROWN, scale=(1, 1, 0.6))


@model("field")
def field():
    box((1.2, 0.95, 0.04), (0, 0, 0.02), "#8d6e43")
    for i in range(8):
        y = -0.4 + i * 0.11
        rod((-0.55, y, 0.04), (0.55, y, 0.04), 0.022, "#a9803f")
        for k in range(14):
            ball(0.028, (-0.52 + k * 0.08, y, 0.085), ("#c9b037", GRASS)[(i // 4) % 2], scale=(0.8, 0.8, 1.7), sides=8)


@model("forest")
def forest():
    ground("#558b2f")
    for i, (x, y, h) in enumerate(((-0.4, 0.3, 0.7), (-0.05, 0.34, 0.85), (0.34, 0.28, 0.65), (-0.24, 0.02, 0.6), (0.18, 0.04, 0.75), (-0.42, -0.26, 0.45), (0.04, -0.25, 0.5), (0.42, -0.2, 0.55))):
        if i % 2:
            tree(x, y, h)
        else:
            cyl(h * 0.05, h * 0.3, (x, y, h * 0.15), BROWN)
            for k in range(3):
                cyl(h * (0.25 - k * 0.05), h * 0.3, (x, y, h * (0.38 + k * 0.2)), "#1b5e20", r2=0, sides=10)


@model("branch")
def branch():
    tube([(-0.55, 0, 0.12), (-0.2, 0, 0.22), (0.15, 0, 0.26), (0.5, 0, 0.42)], [0.07, 0.055, 0.04, 0.012], BROWN, 10)
    for a, b in (((-0.2, 0, 0.22), (0.02, -0.02, 0.48)), ((0.15, 0, 0.26), (0.4, -0.02, 0.16)), ((-0.35, 0, 0.18), (-0.34, -0.02, 0.42))):
        rod(a, b, 0.018, BROWN)
        for dx, dz in ((0, 0.04), (-0.06, -0.01), (0.06, -0.01)):
            ball(0.055, (b[0] + dx, b[1], b[2] + dz), LEAF, scale=(0.75, 0.3, 1.2), rot=(0, dx * 600, 0))


@model("sand")
def sand():
    lathe([(0, 0), (0.45, 0), (0.3, 0.09), (0.13, 0.26), (0, 0.32)], "#e8c983", sides=28)
    cyl(0.085, 0.14, (0.4, -0.25, 0.07), RED, r2=0.11)
    tube(arc((0.4, -0.25, 0.14), 0.1, 0, 180, "xz"), 0.01, WHITE, 6)
    rod((-0.34, -0.2, 0.1), (-0.52, -0.3, 0.4), 0.018, BLUE)
    box((0.14, 0.02, 0.14), (-0.3, -0.18, 0.05), BLUE, rot=(20, -30, 25), bevel=0.008)


@model("lake")
def lake():
    ground(GRASS, 1.2, 1.0)
    cyl(0.4, 0.015, (0.05, -0.04, 0.032), WATER, sides=36)
    for x, y, h in ((-0.45, 0.3, 0.45), (0.42, 0.34, 0.5), (-0.12, 0.4, 0.35)):
        tree(x, y, h)
    for x, y in ((-0.34, -0.18), (-0.3, -0.24), (-0.39, -0.25)):
        rod((x, y, 0), (x, y, 0.2), 0.008, LEAF)
        ball(0.018, (x, y, 0.2), BROWN, scale=(1, 1, 2))
    ball(0.055, (0.1, -0.08, 0.06), YELLOW, scale=(1.3, 1, 0.7))
    ball(0.035, (0.16, -0.08, 0.11), YELLOW)


@model("bubble")
def bubble():
    ball(0.28, (0, 0, 0.3), "#bfe9ff", sides=32)
    tube(arc((0, -0.245, 0.3), 0.14, 100, 180, "xz"), 0.022, WHITE, 8)
    ball(0.035, (0.09, -0.265, 0.2), WHITE, scale=(1, 0.4, 1))


@model("root")
def root():
    cyl(0.14, 0.04, (0, 0, 0.66), LEAF)
    cyl(0.05, 0.14, (0, 0, 0.72), GRASS)
    tube([(0, 0, 0.66), (0.02, 0, 0.4), (-0.02, 0, 0.2), (0.01, 0, 0.0)], [0.07, 0.045, 0.025, 0.006], "#a9825a", 10)
    for z, s, l in ((0.56, -1, 0.3), (0.5, 1, 0.34), (0.36, -1, 0.24), (0.3, 1, 0.22)):
        tube([(0, 0, z), (s * l * 0.6, 0, z - 0.08), (s * l, 0, z - 0.22)], [0.03, 0.018, 0.006], "#a9825a", 8)


@model("log")
def log():
    cyl(0.18, 0.85, (0, 0, 0.18), BROWN, axis="x", sides=14)
    for x in (-0.428, 0.428):
        for r, c in ((0.165, TAN), (0.11, "#c29256"), (0.055, TAN)):
            cyl(r, 0.006 + (0.17 - r) * 0.04, (x, 0, 0.18), c, axis="x", sides=20)
    cyl(0.055, 0.14, (0.12, 0, 0.37), BROWN)


@model("crystal")
def crystal():
    ball(0.3, (0, 0, 0.0), "#8d8d8d", scale=(1.2, 1, 0.3), sides=10)
    for x, y, h, r, tilt, c in ((0, 0, 0.55, 0.11, 0, "#b388ff"), (-0.18, 0.02, 0.34, 0.08, -24, "#9575cd"), (0.19, 0.0, 0.38, 0.085, 22, "#ce93d8"), (0.06, -0.15, 0.22, 0.06, 10, "#d1c4e9")):
        lathe([(0, 0), (r, 0), (r, h * 0.7), (0, h)], c, (x, y, 0.02), 6, rot=(0, tilt, 0))


@model("water")
def water():
    lathe([(0, 0), (0.15, 0), (0.19, 0.44), (0.175, 0.44), (0.14, 0.03), (0, 0.03)], "#dff3ff", (0, 0, 0), 28)
    lathe([(0, 0.03), (0.142, 0.03), (0.172, 0.36), (0, 0.36)], "#29a3e8", (0, 0, 0), 28)
    tube([(0.26, 0, 0.82), (0.12, 0, 0.72), (0.04, 0, 0.52), (0.02, 0, 0.34)], [0.035, 0.035, 0.028, 0.028], "#29a3e8", 10)


@model("paper")
def paper():
    for i in range(6):
        box((0.44, 0.58, 0.012), (0, 0, 0.01 + i * 0.013), WHITE, rot=(0, 0, (i % 3 - 1) * 5))
    for i in range(5):
        box((0.34, 0.012, 0.004), (0, 0.18 - i * 0.09, 0.086), "#90a4ae")


def ingots(colour):
    def ingot(x, z):
        mesh(
            [(x - 0.16, -0.09, z), (x + 0.16, -0.09, z), (x + 0.16, 0.09, z), (x - 0.16, 0.09, z), (x - 0.12, -0.06, z + 0.11), (x + 0.12, -0.06, z + 0.11), (x + 0.12, 0.06, z + 0.11), (x - 0.12, 0.06, z + 0.11)],
            [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)],
            colour,
            metal=0.7,
        )

    ingot(-0.17, 0)
    ingot(0.17, 0)
    ingot(0, 0.11)


@model("silver")
def silver():
    ingots("#dfe6ec")


@model("metal")
def metal():
    for i in range(4):
        cyl(0.05, 0.75, (-0.18 + (i % 3) * 0.11, 0, 0.05 + (i // 3) * 0.095), STEEL, axis="y", metal=0.8)
    box((0.24, 0.55, 0.03), (0.28, 0, 0.015), "#8d99a6", metal=0.8)
    torus(0.1, 0.035, (0.28, -0.05, 0.065), "#78909c", sides=6, metal=0.8)


@model("steam")
def steam():
    ball(0.24, (0, 0, 0.22), RED, scale=(1, 1, 0.85), sides=24)
    cyl(0.11, 0.05, (0, 0, 0.43), DARK)
    tube([(0.2, 0, 0.24), (0.34, 0, 0.32), (0.4, 0, 0.42)], [0.06, 0.042, 0.032], RED, 10)
    tube(arc((0, 0, 0.36), 0.2, 15, 165, "xz"), 0.028, DARK, 8)
    for x, z, r in ((0.43, 0.47, 0.055), (0.48, 0.56, 0.08), (0.44, 0.69, 0.1), (0.53, 0.81, 0.12)):
        ball(r, (x, 0, z), WHITE, sides=14)


@model("oil")
def oil():
    ball(0.24, (-0.06, 0, 0.14), "#2e7d32", scale=(1.15, 1, 0.6), sides=20)
    tube([(0.12, 0, 0.18), (0.34, 0, 0.3), (0.52, 0, 0.4)], [0.05, 0.028, 0.016], "#2e7d32", 8)
    torus(0.11, 0.025, (-0.24, 0, 0.26), "#2e7d32", axis="y")
    cyl(0.06, 0.06, (-0.05, 0, 0.29), YELLOW)
    ball(0.035, (0.54, 0, 0.27), "#3a2f0b")
    cyl(0.033, 0.07, (0.54, 0, 0.32), "#3a2f0b", r2=0)
    ball(0.13, (0.54, 0, 0.0), "#3a2f0b", scale=(1.3, 1, 0.1))


@model("straw")
def straw():
    lathe([(0, 0), (0.13, 0), (0.17, 0.34), (0.155, 0.34), (0.12, 0.03), (0, 0.03)], "#dff3ff", sides=24)
    tube([(-0.05, 0, 0.05), (0.08, 0, 0.56), (0.24, 0, 0.66)], 0.03, RED, 10)
    for t in (0.25, 0.45, 0.65, 0.85):
        torus(0.031, 0.008, (-0.05 + 0.13 * t, 0, 0.05 + 0.51 * t), WHITE, rot=(0, 14, 0), sides=12)


@model("wool")
def wool():
    for x, c in ((-0.17, "#e57373"), (0.2, "#64b5f6")):
        ball(0.19, (x, 0, 0.19), c, sides=24)
        for k in range(5):
            torus(0.19, 0.014, (x, 0, 0.19), c, axis="y", rot=(k * 23, k * 31, k * 37), sides=32)
    for s in (-1, 1):
        rod((s * 0.3, -0.16, 0.04), (-s * 0.12, -0.02, 0.55), 0.011, WOOD)
        ball(0.026, (s * 0.3, -0.16, 0.04), WOOD)


@model("gold")
def gold():
    ingots("#f5c542")


@model("circle")
def circle():
    torus(0.3, 0.055, (0, 0, 0.36), RED, axis="y", sides=48)


@model("triangle")
def triangle():
    extrude([(-0.36, 0), (0.36, 0), (0, 0.62)], 0.1, GREEN, bevel=0.012)


@model("arrow")
def arrow():
    extrude([(-0.42, 0.14), (0.08, 0.14), (0.08, 0.02), (0.42, 0.24), (0.08, 0.46), (0.08, 0.34), (-0.42, 0.34)], 0.1, RED, bevel=0.012)


@model("stripe")
def stripe():
    for i in range(7):
        box((0.7, 0.1, 0.085), (0, 0, 0.045 + i * 0.085), (BLUE, WHITE)[i % 2])


@model("spiral")
def spiral():
    pts = []
    for i in range(121):
        t = i / 120 * 3.25 * 2 * math.pi
        r = 0.03 + 0.34 * i / 120
        pts.append((r * math.cos(t), 0, 0.41 + r * math.sin(t)))
    tube(pts, 0.032, PURPLE, 10)


@model("cube")
def cube():
    box((0.45, 0.45, 0.45), (0, 0, 0.225), ORANGE, bevel=0.012)
