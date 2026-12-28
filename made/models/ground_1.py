"""Small things for a game board's ground, sea and sky, in metres at the size they are on a board of 1 m squares."""

import math
import random

from kit import ball, box, cyl, extrude, model, tube
from plant_1 import blade

STEM = "#4f8f22"
GREENS = ("#3f8a24", "#5aa832", "#8cc63f")


def stalk(x, y, height, lean=(0.0, 0.0), colour=STEM, r=0.004):
    top = (x + lean[0], y + lean[1], height)
    tube([(x, y, 0), (x + lean[0] * 0.4, y + lean[1] * 0.4, height * 0.6), top], r, colour, 5)
    return top


def foot(colour=GREENS[0], r=0.022):
    ball(r, (0, 0, 0.004), colour, scale=(1, 1, 0.35), sides=8)


def blades(n, length, width, lift, colour, seed, spread=0.015, rise=(0.8, 2.6)):
    rng = random.Random(seed)
    for i in range(n):
        a = 2 * math.pi * i / n + rng.uniform(-0.3, 0.3)
        d = (math.cos(a), math.sin(a), rng.uniform(*rise))
        base = (math.cos(a) * spread, math.sin(a) * spread, 0.002)
        blade(base, d, length * rng.uniform(0.7, 1.15), width, colour, lift=lift, shape="grass", n=4)


@model("grass tuft", "short")
def short_grass():
    foot()
    blades(9, 0.085, 0.018, -0.25, GREENS[0], 1)


@model("grass tuft", "tall")
def tall_grass():
    foot()
    blades(7, 0.15, 0.016, -0.2, GREENS[1], 2, rise=(1.8, 4))


@model("grass tuft", "wispy")
def wispy_grass():
    foot(GREENS[1])
    blades(8, 0.13, 0.008, -0.45, GREENS[2], 3)
    for x, y, h in ((0.01, 0.012, 0.14), (-0.015, 0.0, 0.12), (0.0, -0.015, 0.16)):
        ball(0.008, stalk(x, y, h, (x, y), GREENS[2], 0.0025), "#d9c56a", scale=(0.8, 0.8, 2), sides=6)


def petals(centre, n, length, width, colour, tilt=0.25, shape="petal"):
    for i in range(n):
        a = 2 * math.pi * i / n
        blade(centre, (math.cos(a), math.sin(a), tilt), length, width, colour, shape=shape, n=4)


def leaves(n, length, width, seed, colour=GREENS[1]):
    blades_at = random.Random(seed)
    for i in range(n):
        a = 2 * math.pi * i / n + blades_at.uniform(-0.3, 0.3)
        blade((0, 0, 0.006), (math.cos(a), math.sin(a), 0.35), length, width, colour, lift=-0.2, n=4)


def flowers(heads, head, seed):
    foot()
    leaves(5, 0.05, 0.026, seed)
    for x, y, h in heads:
        head(stalk(x * 0.4, y * 0.4, h, (x * 0.6, y * 0.6)))


THREE = ((0.04, 0.01, 0.085), (-0.03, 0.03, 0.065), (-0.005, -0.04, 0.052))


def daisy_head(top):
    petals(top, 10, 0.032, 0.012, "#ffffff")
    ball(0.011, top, "#ffc61a", scale=(1, 1, 0.7), sides=8)


def buttercup_head(top):
    petals(top, 5, 0.026, 0.024, "#ffd51f", tilt=0.6)
    ball(0.006, top, "#e08a12", sides=6)


def poppy_head(top):
    petals(top, 5, 0.036, 0.038, "#e8332a", tilt=0.55)
    ball(0.01, (top[0], top[1], top[2] + 0.006), "#2a1c24", sides=8)


def cornflower_head(top):
    petals(top, 9, 0.028, 0.012, "#3f6fe0", tilt=0.45, shape="notch")
    ball(0.008, top, "#2c3f9c", sides=6)


def pink_head(top):
    petals(top, 6, 0.027, 0.02, "#ff7fb0", tilt=0.35, shape="notch")
    ball(0.008, top, "#fff0a0", sides=6)


@model("daisy clump")
def daisy_clump():
    flowers(THREE, daisy_head, 4)


@model("buttercup clump")
def buttercup_clump():
    flowers(THREE, buttercup_head, 5)


@model("poppy clump")
def poppy_clump():
    flowers(((0.035, 0.0, 0.12), (-0.035, 0.02, 0.085)), poppy_head, 6)


@model("cornflower clump")
def cornflower_clump():
    flowers(THREE, cornflower_head, 7)


@model("pink wildflower clump")
def pink_clump():
    flowers(THREE, pink_head, 8)


@model("bluebell clump")
def bluebell_clump():
    foot()
    blades(6, 0.08, 0.016, -0.2, GREENS[0], 9, rise=(1.5, 3))
    for side in (-1, 1):
        stalk(side * 0.008, 0, 0.12, (side * 0.04, 0))
        for t, z in ((0.04, 0.115), (0.025, 0.09), (0.014, 0.066)):
            x = side * (t + 0.012)
            cyl(0.015, 0.024, (x, -0.004, z - 0.012), "#6a5be0", r2=0.005, sides=7)


@model("lavender clump")
def lavender_clump():
    foot()
    blades(7, 0.06, 0.01, -0.2, "#7fa878", 10)
    for x, y, h in ((0.0, 0.0, 0.15), (0.035, 0.015, 0.115), (-0.033, 0.01, 0.125), (0.005, -0.035, 0.1)):
        top = stalk(x * 0.3, y * 0.3, h, (x, y), r=0.003)
        for i, r in enumerate((0.012, 0.011, 0.009, 0.006)):
            ball(r, (top[0], top[1], top[2] - 0.033 + i * 0.015), "#9a6fd6", sides=6)


@model("dandelion clump")
def dandelion_clump():
    foot()
    leaves(6, 0.07, 0.018, 11, GREENS[0])
    top = stalk(0.01, 0, 0.11, (0.02, 0))
    ball(0.028, top, "#f4f4ea", sides=10)
    low = stalk(-0.008, 0.008, 0.06, (-0.035, 0.015))
    petals(low, 12, 0.026, 0.008, "#ffb81c", tilt=0.5)
    ball(0.009, low, "#ffa000", sides=6)


@model("clover patch")
def clover_patch():
    foot()
    for x, y, h in ((0.0, 0.0, 0.045), (0.045, 0.02, 0.032), (-0.04, 0.025, 0.036), (0.01, -0.045, 0.028)):
        top = stalk(x * 0.4, y * 0.4, h, (x * 0.6, y * 0.6), r=0.003)
        for i in range(3):
            a = 2 * math.pi * i / 3 + x * 40
            blade(top, (math.cos(a), math.sin(a), 0.15), 0.028, 0.028, GREENS[1], shape="notch", n=4)
    ball(0.016, stalk(-0.01, -0.01, 0.07, (-0.02, -0.02), r=0.003), "#f6e9f0", sides=8)


@model("fern clump")
def fern_clump():
    foot()
    for i in range(5):
        a = 2 * math.pi * i / 5 + 0.4
        d = (math.cos(a), math.sin(a))
        mid = [(d[0] * 0.11 * t, d[1] * 0.11 * t, 0.16 * t * (1.25 - t)) for t in (0.0, 0.3, 0.6, 0.85, 1.0)]
        tube(mid, 0.003, STEM, 5)
        for x, y, z in mid[1:4]:
            for s in (-1, 1):
                side = (-d[1] * s + d[0] * 0.5, d[0] * s + d[1] * 0.5, 0.1)
                blade((x, y, z), side, 0.032, 0.014, GREENS[0], n=4)


@model("leafy sprig")
def leafy_sprig():
    foot()
    leaves(7, 0.065, 0.036, 12, "#77bd3a")
    leaves(4, 0.045, 0.028, 13, "#a3d65c")


def cap(x, y, height, r, colour, spots):
    cyl(r * 0.38, height, (x, y, height / 2), "#f3e6cc", sides=8)
    ball(r, (x, y, height), colour, scale=(1, 1, 0.62), sides=12)
    for i in range(spots):
        a = 2 * math.pi * i / spots
        ball(r * 0.17, (x + math.cos(a) * r * 0.62, y + math.sin(a) * r * 0.62, height + r * 0.45), "#fff8ea", sides=6)


@model("toadstool clump")
def toadstool_clump():
    foot()
    cap(0.015, 0, 0.055, 0.036, "#d8352c", 5)
    cap(-0.03, 0.018, 0.032, 0.022, "#d8352c", 3)
    blades(5, 0.045, 0.009, -0.2, GREENS[0], 14, spread=0.035)


@model("button mushroom clump")
def button_clump():
    foot()
    cap(0.0, 0.0, 0.035, 0.025, "#c98a4e", 0)
    cap(0.034, -0.015, 0.022, 0.017, "#dca86b", 0)
    cap(-0.024, -0.02, 0.018, 0.013, "#dca86b", 0)


@model("pebble cluster", "grey")
def grey_pebbles():
    for x, y, r, c in ((0.0, 0.0, 0.04, "#b9b2a3"), (0.048, 0.022, 0.022, "#97928a"), (-0.03, -0.035, 0.017, "#d5cfc2")):
        ball(r, (x, y, r * 0.4), c, scale=(1.15, 0.9, 0.55), sides=9, rot=(0, 0, x * 900))


@model("pebble cluster", "sandy")
def sandy_pebbles():
    for x, y, r, c in ((0.0, 0.0, 0.03, "#cfa878"), (0.035, -0.02, 0.022, "#b98a5e"), (-0.028, 0.022, 0.018, "#e6cda2")):
        ball(r, (x, y, r * 0.4), c, scale=(1.2, 0.95, 0.55), sides=9, rot=(0, 0, y * 900))
    blades(4, 0.05, 0.008, -0.3, GREENS[2], 15, spread=0.04)


def lump(name, variant, colour, seed):
    @model(name, variant)
    def build():
        rng = random.Random(seed)
        ball(0.07, (0, 0, 0), colour, scale=(1.2, 0.8, 0.8), sides=9)
        for _ in range(2):
            at = (rng.uniform(-0.06, 0.06), rng.uniform(-0.03, 0.01), rng.uniform(-0.03, 0.03))
            ball(rng.uniform(0.028, 0.045), at, colour, sides=7)


lump("cliff stone", "dark", "#5b3a22", 16)
lump("cliff stone", "light", "#c9a06a", 17)


def boat(variant, sail):
    @model("toy sailing boat", variant)
    def build():
        ball(0.5, (0, 0, 0), "#b5533c", scale=(1, 0.38, 0.24), sides=20)
        box((0.72, 0.24, 0.04), (0, 0, 0.11), "#e2b06f", bevel=0.015)
        cyl(0.018, 0.78, (0, 0, 0.5), "#6b5b4a", sides=8)
        extrude([(0.03, 0.19), (0.38, 0.19), (0.03, 0.86)], 0.012, sail)
        extrude([(-0.03, 0.19), (-0.28, 0.21), (-0.03, 0.66)], 0.012, "#f4f1e8")
        extrude([(0, 0.89), (-0.14, 0.85), (0, 0.81)], 0.01, "#e8332a")


boat("white sail", "#ffffff")
boat("yellow sail", "#ffd95c")


# The game turns each wing about the body, so body and wings are models of their own. Heads are to the front (-y).
@model("seagull body")
def gull_body():
    ball(0.045, (0, 0, 0), "#ffffff", scale=(0.8, 1.9, 0.75), sides=12)
    ball(0.028, (0, -0.085, 0.025), "#ffffff", sides=10)
    cyl(0.002, 0.04, (0, -0.122, 0.022), "#ffb81c", axis="y", r2=0.01, sides=7)
    for s in (-1, 1):
        ball(0.006, (s * 0.02, -0.098, 0.034), "#1c1917", sides=6)
    blade((0, 0.06, 0.005), (0, 1, 0.1), 0.07, 0.06, "#e8eef2", shape="petal", n=4)


@model("seagull wing")
def gull_wing():
    blade((-0.11, 0, 0), (1, 0, 0), 0.22, 0.085, "#e8eef2", n=8)
    ball(0.022, (0.085, 0, 0), "#7d8894", scale=(1.6, 0.8, 0.25), sides=8)


def wing(variant, colour, spot):
    @model("butterfly wing", variant)
    def build():
        blade((-0.045, -0.004, 0), (1, -0.45, 0), 0.1, 0.066, colour, shape="petal", n=6)
        blade((-0.045, 0.006, 0), (1, 0.6, 0), 0.072, 0.052, colour, shape="petal", n=5)
        ball(0.011, (0.018, -0.032, 0), spot, scale=(1, 1, 0.3), sides=8)


wing("pink", "#ff8fb1", "#ffffff")
wing("yellow", "#ffd23d", "#e8552a")
wing("blue", "#5fb4f0", "#22357a")


@model("butterfly body")
def butterfly_body():
    ball(0.012, (0, 0, 0), "#3a2b22", scale=(0.8, 2.6, 0.8), sides=8)
    for s in (-1, 1):
        tube([(0, -0.022, 0), (s * 0.018, -0.05, 0.014)], 0.0015, "#3a2b22", 4)
        ball(0.004, (s * 0.018, -0.05, 0.014), "#3a2b22", sides=5)
