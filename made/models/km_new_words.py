"""Key concepts that strata-taxonomy gave a concept of their own, after the other made models were built."""

import math

from kit import arc, ball, box, cyl, extrude, lathe, model, rod, torus, tube

WHITE, DARK, STEEL = "#f4f2ec", "#33363c", "#b8c0c8"
RED, BLUE, GREEN, YELLOW, ORANGE = "#d9453b", "#3a76c4", "#4a9e57", "#f2c230", "#e8802c"
BROWN, TAN, WOOD, SEA = "#6b4129", "#d8a86a", "#b07a45", "#5ab4d6"


@model("letter")
def letter():
    """A letter of the alphabet: a chunky capital A."""
    extrude([(-0.3, 0), (-0.09, 0.62), (0.09, 0.62), (0.3, 0), (0.15, 0), (0.1, 0.16), (-0.1, 0.16), (-0.15, 0)], 0.16, RED, bevel=0.015)
    extrude([(-0.055, 0.29), (0.055, 0.29), (0.0, 0.45)], 0.172, WHITE)


@model("knife")
def knife():
    extrude([(-0.05, 0.0), (0.34, 0.0), (0.42, 0.035), (0.36, 0.07), (0.25, 0.095), (-0.05, 0.095)], 0.018, STEEL, plane="xy", metal=0.6)
    box((0.3, 0.09, 0.055), (-0.2, 0.048, 0.015), BROWN, bevel=0.022)
    for x in (-0.27, -0.14):
        cyl(0.014, 0.062, (x, 0.048, 0.015), STEEL, metal=0.6)


@model("pin")
def pin():
    """A safety pin, standing."""
    tube([(-0.3, 0, 0.2), (0.0, 0, 0.245), (0.3, 0, 0.27)], 0.016, STEEL, 10, metal=0.7)
    torus(0.055, 0.016, (-0.33, 0, 0.155), STEEL, axis="y", metal=0.7)
    tube([(-0.3, 0, 0.105), (0.0, 0, 0.065), (0.27, 0, 0.05)], 0.016, STEEL, 10, metal=0.7)
    box((0.11, 0.07, 0.11), (0.3, 0, 0.09), STEEL, bevel=0.03, metal=0.7)
    tube([(0.3, 0, 0.14), (0.3, 0, 0.27)], 0.025, STEEL, 10, metal=0.7)


@model("suitcase")
def suitcase():
    box((0.64, 0.22, 0.46), (0, 0, 0.27), BROWN, bevel=0.05)
    for x in (-0.19, 0.19):
        box((0.07, 0.236, 0.47), (x, 0, 0.27), TAN, bevel=0.012)
    tube([(-0.11, 0, 0.49), (-0.1, 0, 0.58), (0.1, 0, 0.58), (0.11, 0, 0.49)], 0.026, DARK, 10)
    for x in (-0.25, 0.25):
        ball(0.035, (x, 0, 0.04), DARK)


@model("uniform")
def uniform():
    """A blue jacket with gold buttons and a peaked cap above it."""
    extrude([(-0.24, 0), (0.24, 0), (0.22, 0.42), (0.09, 0.5), (0, 0.42), (-0.09, 0.5), (-0.22, 0.42)], 0.16, BLUE, bevel=0.02)
    for s in (-1, 1):
        tube([(s * 0.2, 0, 0.41), (s * 0.31, 0, 0.27), (s * 0.33, 0, 0.09)], 0.058, BLUE, 10)
        ball(0.06, (s * 0.21, 0, 0.42), YELLOW, scale=(1.3, 1, 0.5))
    for z in (0.09, 0.19, 0.29):
        ball(0.022, (0, -0.085, z), YELLOW)
    box((0.47, 0.172, 0.04), (0, 0, 0.035), DARK)
    lathe([(0, 0), (0.11, 0), (0.11, 0.05), (0.15, 0.11), (0.0, 0.14)], BLUE, (0, 0, 0.47), 28)
    cyl(0.112, 0.035, (0, 0, 0.49), DARK, sides=28)
    ball(0.09, (0, -0.1, 0.473), DARK, scale=(1.1, 0.8, 0.14))
    ball(0.022, (0, -0.112, 0.525), YELLOW)


@model("helmet")
def helmet():
    """A cycle helmet."""
    ball(0.32, (0, 0, 0.2), RED, scale=(0.85, 1.1, 0.72), sides=28)
    for x in (-0.11, 0, 0.11):
        z = 0.2 + 0.72 * math.sqrt(0.32**2 - (x / 0.85) ** 2)
        tube([(x, -0.13, z - 0.025), (x, 0, z), (x, 0.13, z - 0.025)], 0.022, DARK, 10)
    torus(0.27, 0.025, (0, 0, 0.2), DARK)
    for s in (-1, 1):
        tube([(s * 0.25, -0.1, 0.2), (s * 0.2, -0.08, 0.02), (0, -0.09, -0.06)], 0.015, DARK, 8)


@model("chocolate")
def chocolate():
    """A bar with its wrapper half off."""
    box((0.4, 0.58, 0.05), (0, 0, 0.025), "#5a321d", bevel=0.01)
    for x in (-0.095, 0.095):
        for y in (0.2, 0.06):
            box((0.16, 0.115, 0.035), (x, y, 0.062), "#6f4026", bevel=0.014)
    box((0.43, 0.32, 0.105), (0, -0.14, 0.045), RED, bevel=0.012)
    box((0.436, 0.05, 0.11), (0, 0.035, 0.045), STEEL, metal=0.7)
    box((0.437, 0.09, 0.111), (0, -0.16, 0.045), YELLOW)


@model("pea")
def pea():
    for x, y, r in ((-0.11, 0.02, 0.11), (0.1, -0.03, 0.12), (0.02, 0.17, 0.1)):
        ball(r, (x, y, r), "#6dbb3c", sides=24)


@model("sausage")
def sausage():
    pts = [(x, 0, 0.1 + 0.5 * x * x) for x in (-0.3, -0.2, -0.1, 0.0, 0.1, 0.2, 0.3)]
    tube(pts, 0.1, "#b0552f", 20)
    for p in (pts[0], pts[-1]):
        ball(0.1, p, "#b0552f", sides=20)
    for s in (-1, 1):
        rod((s * 0.38, 0, 0.175), (s * 0.45, 0, 0.21), 0.018, "#8a3d22")


@model("cart")
def cart():
    """A two-wheeled wooden cart with shafts for the animal that pulls it."""
    box((0.6, 0.36, 0.04), (0, 0, 0.27), WOOD)
    for y in (-0.18, 0.18):
        box((0.6, 0.035, 0.17), (0, y, 0.36), WOOD, bevel=0.006)
    box((0.035, 0.36, 0.17), (-0.3, 0, 0.36), WOOD)
    box((0.035, 0.36, 0.17), (0.3, 0, 0.36), WOOD)
    for y in (-0.15, 0.15):
        box((0.07, 0.04, 0.08), (-0.05, y, 0.228), DARK)
    rod((-0.05, -0.25, 0.2), (-0.05, 0.25, 0.2), 0.022, DARK)
    for y in (-0.235, 0.235):
        torus(0.175, 0.026, (-0.05, y, 0.2), BROWN, axis="y")
        cyl(0.04, 0.06, (-0.05, y, 0.2), BROWN, axis="y")
        for a in range(0, 180, 30):
            c, s = 0.17 * math.cos(math.radians(a)), 0.17 * math.sin(math.radians(a))
            rod((-0.05 - c, y, 0.2 - s), (-0.05 + c, y, 0.2 + s), 0.012, BROWN)
    for y in (-0.13, 0.13):
        rod((0.28, y, 0.27), (0.72, y, 0.2), 0.02, BROWN)


@model("puzzle")
def puzzle():
    """A four-piece jigsaw."""
    for x, y, colour in ((-0.15, 0.15, RED), (0.15, 0.15, BLUE), (-0.15, -0.15, YELLOW), (0.15, -0.15, GREEN)):
        box((0.295, 0.295, 0.06), (x, y, 0.03), colour, bevel=0.008)
    cyl(0.062, 0.062, (0.02, 0.15, 0.031), RED, sides=28)
    cyl(0.062, 0.064, (-0.15, -0.02, 0.031), YELLOW, sides=28)
    cyl(0.062, 0.066, (0.15, 0.02, 0.031), BLUE, sides=28)
    cyl(0.062, 0.062, (-0.02, -0.15, 0.031), GREEN, sides=28)


@model("planet")
def planet():
    """A planet with a ring."""
    ball(0.28, (0, 0, 0.35), ORANGE, sides=32)
    for z, colour in ((0.45, YELLOW), (0.3, "#c9602a")):
        torus(math.sqrt(0.28**2 - (z - 0.35) ** 2) - 0.008, 0.018, (0, 0, z), colour, sides=40)
    for inner, outer, colour in ((0.27, 0.39, TAN), (0.39, 0.47, "#efd9a8")):
        lathe([(inner, -0.008), (outer, -0.008), (outer, 0.008), (inner, 0.008), (inner, -0.008)], colour, (0, 0, 0.35), 48, rot=(14, -16, 0))


@model("island")
def island():
    cyl(0.5, 0.05, (0, 0, 0.025), SEA, sides=40)
    ball(0.33, (0, 0, 0.04), "#efd28c", scale=(1, 0.85, 0.36), sides=28)
    pts = [(-0.04, 0, 0.12), (-0.02, 0, 0.27), (0.03, 0, 0.4), (0.1, 0, 0.49)]
    tube(pts, 0.032, BROWN, 10)
    top = pts[-1]
    for a in range(0, 360, 60):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        leaf = [(top[0] + c * d, s * d, top[2] + h) for d, h in ((0, 0), (0.09, 0.045), (0.18, 0.02), (0.24, -0.06))]
        tube(leaf, 0.026, GREEN, 8)
    for x in (0.06, 0.13):
        ball(0.035, (x, -0.035, 0.46), BROWN)


@model("dinosaur")
def dinosaur():
    """A long-necked dinosaur."""
    skin = "#5fa650"
    ball(0.23, (0, 0, 0.3), skin, scale=(1.35, 0.85, 0.85), sides=28)
    for x in (-0.17, 0.16):
        for y in (-0.11, 0.11):
            cyl(0.058, 0.26, (x, y, 0.13), skin, sides=16)
    neck = [(0.22, 0, 0.34), (0.36, 0, 0.47), (0.42, 0, 0.64), (0.46, 0, 0.74)]
    tube(neck, 0.072, skin, 14)
    ball(0.1, (0.52, 0, 0.76), skin, scale=(1.3, 0.95, 0.9), sides=20)
    for y in (-0.085, 0.085):
        ball(0.022, (0.55, y, 0.79), DARK)
    for a, b, r in (((-0.24, 0, 0.3), (-0.45, 0, 0.23), 0.08), ((-0.45, 0, 0.23), (-0.6, 0, 0.16), 0.052), ((-0.6, 0, 0.16), (-0.72, 0, 0.13), 0.026)):
        rod(a, b, r, skin, 14)
        ball(r, a, skin)
    for x, z in ((-0.18, 0.47), (-0.06, 0.495), (0.06, 0.495), (0.18, 0.47)):
        ball(0.045, (x, 0, z), ORANGE, scale=(1, 0.5, 1))
