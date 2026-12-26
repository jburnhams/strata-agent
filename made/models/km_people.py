"""Key-concept people and body parts the first pass left out. A body part that reads as something else on its own is
shown where it is: on the figure, with a red ring round it."""

import math

from kc_people import BROWN, DARK, GOLD, GREY, RED, SKIN, STEEL, WHITE, Person, girl_figure
from kit import arc, ball, box, cyl, extrude, lathe, model, rod, star_outline, torus, tube

BLUE, NAVY, GREEN, PINK, PURPLE = "#1e88e5", "#37474f", "#43a047", "#ec407a", "#7e57c2"
BONE = "#f1ead9"


def man(h=1.7, shirt=BLUE, legs=NAVY, x=0.0, hair=BROWN, hands=None, **kw):
    p = Person(h, shirt, legs, x=x, hands=hands, **kw)
    p.hair(hair)
    return p


def woman(h=1.62, dress=PURPLE, x=0.0, hair=BROWN, hands=None, **kw):
    p = Person(h, dress, dress, x=x, skirt=True, hands=hands, **kw)
    p.hair(hair, low=132)
    return p


def child(h=1.0, shirt=GREEN, x=0.0, hair=BROWN, hands=None, **kw):
    p = Person(h, shirt, NAVY, x=x, child=True, hands=hands, **kw)
    p.hair(hair)
    return p


def crown(p, colour=GOLD, size=1.0):
    r, z = p.hr * 0.72 * size, p.hz + p.hr * 0.78
    cyl(r, p.hr * 0.45, (p.x, 0, z + p.hr * 0.2), colour, sides=16)
    for i in range(6):
        a = i * math.pi / 3
        cyl(p.hr * 0.17, p.hr * 0.55, (p.x + r * 0.85 * math.cos(a), r * 0.85 * math.sin(a), z + p.hr * 0.65), colour, r2=0, sides=8)


@model("family")
def family():
    man(1.7, x=-0.45, hands=[(-0.18, 0.43), (0.16, 0.4)])
    woman(1.6, x=0.45, hands=[(-0.16, 0.4), (0.18, 0.43)])
    child(1.0, x=0.0, hands=[(-0.2, 0.55), (0.2, 0.55)])
    box((1.3, 0.35, 0.04), (0, 0, 0.0), GREEN, bevel=0.01)


def cradle(p, shawl=WHITE):
    ball(0.13, (p.x, -0.2, p.h * 0.6), shawl, scale=(1.5, 0.8, 0.8))
    ball(0.085, (p.x + 0.15, -0.23, p.h * 0.64), SKIN)
    for s in (-1, 1):
        ball(0.01, (p.x + 0.15 + s * 0.03, -0.31, p.h * 0.65), DARK)


@model("baby")
def baby():
    ball(0.26, (0, 0, 0.28), WHITE, scale=(1, 0.85, 1.05))
    for s in (-1, 1):
        tube([(s * 0.2, -0.05, 0.36), (s * 0.32, -0.18, 0.28)], [0.07, 0.05], PINK, 10)
        ball(0.055, (s * 0.33, -0.19, 0.27), SKIN)
        tube([(s * 0.13, -0.1, 0.12), (s * 0.24, -0.35, 0.08)], [0.09, 0.06], WHITE, 10)
        ball(0.065, (s * 0.25, -0.38, 0.08), SKIN)
        ball(0.025, (s * 0.09, -0.265, 0.72), DARK, sides=8)
        ball(0.04, (s * 0.27, 0, 0.69), SKIN)
    ball(0.28, (0, 0, 0.69), SKIN, sides=24)
    tube([(0, -0.05, 0.96), (0.02, -0.08, 1.02), (0.07, -0.07, 1.0)], [0.03, 0.022, 0.012], BROWN, 8)
    torus(0.045, 0.018, (0, -0.3, 0.6), BLUE, axis="y")
    ball(0.028, (0, -0.28, 0.6), GOLD)


@model("dad")
def dad():
    p = man(1.7, hands=[(-0.14, 0.52), (0.14, 0.52)])
    p.moustache(BROWN)
    cradle(p)


@model("brother")
def brother():
    big = child(1.3, BLUE, -0.22, hands=[(-0.19, 0.4), (0.2, 0.36)])
    child(0.9, RED, 0.24, hands=[((big.hands[1][0] - 0.24) / 0.9, big.hands[1][2] / 0.9), (0.21, 0.36)])


@model("doctor")
def doctor():
    p = woman(1.65, WHITE, hands=[(-0.18, 0.43), (0.08, 0.55)])
    tube([(-0.06, -0.08, p.neck), (-0.06, -0.13, p.h * 0.65), (0, -0.14, p.h * 0.6), (0.06, -0.13, p.h * 0.65), (0.06, -0.08, p.neck)], 0.012, DARK, 8)
    cyl(0.04, 0.03, (0, -0.15, p.h * 0.58), STEEL, axis="y")
    for w, d in ((0.09, 0.03), (0.03, 0.09)):
        box((w, 0.02, d), (0.09, -0.12, p.h * 0.66), RED)


@model("uncle")
def uncle():
    p = man(1.7, "#00897b", hands=[(-0.2, 0.43), (0.2, 0.42)])
    p.moustache(BROWN)
    child(0.9, RED, 0.5)
    box((0.95, 0.3, 0.03), (0.22, 0, 0), GREEN)


@model("aunt")
def aunt():
    woman(1.62, "#00897b")
    child(0.9, GOLD, 0.5)
    box((0.95, 0.3, 0.03), (0.22, 0, 0), GREEN)


@model("son")
def son():
    p = man(1.7, x=-0.22, hands=[(-0.18, 0.43), (0.19, 0.34)])
    child(0.95, RED, 0.3, hands=[((p.hands[1][0] - 0.3) / 0.95, p.hands[1][2] / 0.95), (0.2, 0.36)])


@model("daughter")
def daughter():
    p = woman(1.62, x=-0.24, hands=[(-0.18, 0.43), (0.2, 0.34)])
    girl_figure(0.95, 0.32, PINK, hands=[((p.hands[1][0] - 0.32) / 0.95, p.hands[1][2] / 0.95), (0.21, 0.36)])


@model("fairy")
def fairy():
    p = girl_figure(1.1, 0, "#f48fb1", tie=GOLD, hands=[(-0.22, 0.45), (0.25, 0.6)])
    for s in (-1, 1):
        for z, r in ((0.68, 0.2), (0.45, 0.13)):
            ball(r, (s * (r + 0.05), 0.11, z), "#b3e5fc", scale=(1.1, 0.12, 0.85), rot=(0, -s * 25, 0))
    h = p.hands[1]
    rod(h, (h[0] + 0.1, h[1], h[2] + 0.25), 0.012, GOLD)
    extrude(star_outline(5, 0.08, 0.035), 0.03, GOLD, (h[0] + 0.11, h[1], h[2] + 0.29))


@model("queen")
def queen():
    p = Person(1.65, "#8e24aa", "#8e24aa", robe=True)
    p.hair(BROWN, low=140)
    crown(p)
    torus(0.1, 0.022, (0, -0.06, p.neck - 0.04), WHITE)


@model("king")
def king():
    p = Person(1.7, RED, RED, robe=True, hands=[(-0.18, 0.43), (0.24, 0.5)])
    p.hair(GREY)
    ball(p.hr * 0.55, p.face(0, -0.72, 0.95), GREY, scale=(1.3, 0.7, 1.1))
    crown(p)
    torus(0.17, 0.045, (0, 0, p.neck - 0.06), WHITE)
    h = p.hands[1]
    rod((h[0], h[1], h[2] - 0.35), (h[0], h[1], h[2] + 0.4), 0.02, GOLD)
    ball(0.055, (h[0], h[1], h[2] + 0.43), GOLD)


@model("prince")
def prince():
    p = child(1.15, BLUE)
    crown(p, size=0.75)
    tube([(-0.12, -0.08, p.top - 0.02), (0.1, -0.09, p.hip + 0.04)], 0.025, RED, 8)


@model("princess")
def princess():
    p = Person(1.15, "#f06292", "#f06292", child=True, robe=True)
    p.hair("#f9a825", low=142)
    crown(p, size=0.7)


@model("pirate")
def pirate():
    p = Person(1.7, WHITE, DARK, hands=[(-0.18, 0.43), (0.24, 0.5)])
    p.hair(DARK)
    for i in (-1, 1):
        box((0.04, 0.02, 0.42), (i * 0.06, -0.115, p.h * 0.6), RED)
    cyl(p.hr * 1.5, 0.03, (0, 0, p.hz + p.hr * 0.75), DARK)
    ball(p.hr, (0, 0, p.hz + p.hr * 0.75), DARK, scale=(1.1, 0.7, 0.8))
    ball(0.03, (0, -p.hr * 0.75, p.hz + p.hr * 1.1), WHITE)
    ball(p.hr * 0.24, p.face(-0.36, 0.05, 1.03), DARK, scale=(1, 0.4, 1))
    p.line([(-0.9, 0.3), (-0.36, 0.08), (0.7, 0.55)], 0.05, DARK, 1.03)
    h = p.hands[1]
    rod((h[0], h[1], h[2] - 0.06), (h[0], h[1], h[2] + 0.06), 0.022, BROWN)
    tube([(h[0], h[1], h[2] + 0.05), (h[0] + 0.08, h[1], h[2] + 0.3), (h[0] + 0.2, h[1], h[2] + 0.48)], [0.03, 0.028, 0.006], STEEL, 4)


@model("soldier")
def soldier():
    olive = "#6b7b3a"
    p = Person(1.72, olive, "#56632f", hands=[(-0.14, 0.45), (0.1, 0.62)], shoe=DARK)
    ball(p.hr * 1.18, (0, 0, p.hz + p.hr * 0.45), "#4b5a2a", scale=(1, 1, 0.7))
    cyl(p.hr * 1.3, 0.02, (0, 0, p.hz + p.hr * 0.4), "#4b5a2a")
    box((0.33, 0.19, 0.05), (0, 0, p.hip + 0.04), DARK)


@model("artist")
def artist():
    p = woman(1.6, "#fb8c00", hands=[(-0.17, 0.55), (0.24, 0.62)])
    ball(p.hr * 1.05, (p.hr * 0.25, 0, p.hz + p.hr * 0.85), RED, scale=(1.1, 1, 0.4))
    h, q = p.hands
    ball(0.16, (h[0] - 0.02, -0.06, h[2]), "#c8a066", scale=(1.2, 0.25, 0.85))
    for i, c in enumerate((RED, GOLD, BLUE, GREEN)):
        ball(0.028, (h[0] - 0.12 + i * 0.07, -0.1, h[2] + 0.04 - (i % 2) * 0.08), c)
    rod((q[0], q[1], q[2] - 0.08), (q[0] + 0.06, q[1] - 0.02, q[2] + 0.2), 0.012, BROWN)
    ball(0.028, (q[0] + 0.07, q[1] - 0.02, q[2] + 0.23), BLUE, scale=(1, 1, 1.6))


@model("scientist")
def scientist():
    p = man(1.68, WHITE, NAVY, hair=GREY, hands=[(-0.18, 0.43), (0.2, 0.6)])
    p.glasses()
    h = p.hands[1]
    lathe([(0, 0), (0.09, 0.0), (0.095, 0.02), (0.03, 0.14), (0.03, 0.22), (0.04, 0.23)], "#cfe8f3", (h[0], h[1] - 0.03, h[2] - 0.03))
    lathe([(0, 0), (0.094, 0.0), (0.097, 0.022), (0.06, 0.08), (0, 0.08)], "#66bb6a", (h[0], h[1] - 0.03, h[2] - 0.032))


@model("witch")
def witch():
    p = Person(1.6, "#4a148c", "#311b92", robe=True, hands=[(-0.18, 0.43), (0.24, 0.5)], skin="#aed581")
    p.hair("#ef6c00", low=140)
    cyl(p.hr * 1.8, 0.025, (0, 0, p.hz + p.hr * 0.75), DARK, sides=24)
    cyl(p.hr * 0.95, p.hr * 2.4, (0, 0, p.hz + p.hr * 1.9), DARK, r2=0, sides=24)
    h = p.hands[1]
    rod((h[0], h[1], 0.25), (h[0], h[1], h[2] + 0.45), 0.02, BROWN)
    cyl(0.11, 0.28, (h[0], h[1], 0.14), "#d4a017", r2=0.03)


@model("driver")
def driver():
    p = man(1.0, RED, child=True, hands=[(-0.14, 0.45), (0.14, 0.45)])
    cyl(p.hr * 0.8, 0.07, (0, 0, p.hz + p.hr * 0.95), NAVY)
    torus(0.17, 0.028, (0, -0.2, 0.46), DARK, axis="y", sides=28)
    for a in (90, 210, 330):
        rod((0, -0.2, 0.46), (0.17 * math.cos(math.radians(a)), -0.2, 0.46 + 0.17 * math.sin(math.radians(a))), 0.018, DARK)


def ring(at, r, axis="y"):
    torus(r, r * 0.13, at, "#e53935", axis=axis, sides=28)


def shown(at, r, hands=None, shorts=False):
    """A child 1.2 m tall with a ring round one place: `at(p)` gives its centre in metres, `hands` are fractions of
    the height."""
    p = Person(1.2, BLUE, SKIN if shorts else NAVY, child=True, hands=hands or [(-0.24, 0.42), (0.24, 0.42)])
    p.hair(BROWN)
    if shorts:
        box((0.27, 0.17, 0.16), (0, 0, p.hip - 0.02), NAVY, bevel=0.02)
    ring(at(p), r)
    return p


def bust(at=None, r=0.0):
    ball(0.3, (0, 0, 0.55), SKIN, scale=(1, 0.95, 1.08), sides=28)
    cyl(0.11, 0.18, (0, 0, 0.2), SKIN)
    ball(0.26, (0, 0.02, 0.0), BLUE, scale=(1.35, 0.9, 0.5))
    ball(0.315, (0, 0.05, 0.63), BROWN, scale=(1, 0.97, 0.95), sides=24)
    for s in (-1, 1):
        ball(0.07, (s * 0.3, 0.02, 0.54), SKIN, scale=(0.6, 1, 1.2))
        ball(0.035, (s * 0.11, -0.278, 0.58), DARK, sides=10)
        tube([(s * 0.06, -0.285, 0.66), (s * 0.11, -0.29, 0.685), (s * 0.17, -0.265, 0.67)], 0.012, BROWN, 6)
    ball(0.035, (0, -0.295, 0.5), "#e8a87c")
    tube([(-0.08, -0.26, 0.42), (0, -0.275, 0.39), (0.08, -0.26, 0.42)], 0.013, "#a1362c", 6)
    if at:
        ring(at, r)


@model("forehead")
def forehead():
    bust((0, -0.3, 0.74), 0.11)


@model("cheek")
def cheek():
    bust((0.17, -0.3, 0.47), 0.09)


@model("chin")
def chin():
    bust((0, -0.29, 0.3), 0.085)


@model("eyebrow")
def eyebrow():
    bust((0.11, -0.31, 0.675), 0.085)


@model("eyelid")
def eyelid():
    bust()
    ball(0.055, (0.11, -0.27, 0.595), "#e8a87c", scale=(1.1, 0.55, 0.75))
    ring((0.11, -0.32, 0.6), 0.09)


@model("eye")
def eye():
    ball(0.3, (0, 0, 0.3), WHITE, sides=32)
    ball(0.15, (0, -0.22, 0.3), "#2e86c1", scale=(1, 0.62, 1), sides=24)
    ball(0.075, (0, -0.29, 0.3), "#111111", scale=(1, 0.6, 1), sides=20)
    ball(0.025, (-0.045, -0.33, 0.35), WHITE, scale=(1, 0.4, 1))


@model("ear")
def ear():
    pink = "#e8a87c"
    ball(0.3, (0, 0, 0.45), SKIN, scale=(0.72, 0.28, 1.05), sides=24)
    ball(0.14, (-0.03, 0, 0.16), SKIN, scale=(0.9, 0.55, 1))
    tube([(-0.14, -0.08, 0.3), (-0.16, -0.085, 0.55), (-0.04, -0.09, 0.7), (0.11, -0.085, 0.62), (0.13, -0.08, 0.44), (0.02, -0.085, 0.28)], 0.04, pink, 10)
    tube([(-0.04, -0.09, 0.56), (0.04, -0.095, 0.48), (-0.02, -0.09, 0.38)], 0.028, pink, 10)
    ball(0.045, (-0.09, -0.08, 0.38), "#9c5b45", scale=(0.8, 0.5, 1))


@model("nose")
def nose():
    tube([(0, 0.0, 0.7), (0, -0.14, 0.42), (0, -0.24, 0.26)], [0.07, 0.1, 0.13], SKIN, 16)
    ball(0.07, (0, 0.0, 0.7), SKIN)
    ball(0.15, (0, -0.24, 0.23), SKIN)
    for s in (-1, 1):
        ball(0.1, (s * 0.14, -0.14, 0.19), SKIN)
        ball(0.04, (s * 0.09, -0.29, 0.115), "#8d4a3a", scale=(1, 1.1, 0.5))


def hand_parts(z=0.0):
    ball(0.17, (0, 0, z + 0.33), SKIN, scale=(1, 0.45, 1.1))
    cyl(0.1, 0.22, (0, 0, z + 0.11), SKIN)
    for x, h in ((-0.12, 0.26), (-0.04, 0.32), (0.04, 0.3), (0.12, 0.23)):
        tube([(x, 0, z + 0.42), (x * 1.18, 0, z + 0.42 + h)], [0.042, 0.037], SKIN, 10)
        ball(0.037, (x * 1.18, 0, z + 0.42 + h), SKIN)
    tube([(-0.12, 0, z + 0.27), (-0.29, -0.01, z + 0.47)], [0.06, 0.04], SKIN, 10)
    ball(0.04, (-0.29, -0.01, z + 0.47), SKIN)


@model("hand")
def hand():
    hand_parts()


@model("palm")
def palm():
    hand_parts()
    ring((0, -0.1, 0.32), 0.13)


@model("thumb")
def thumb():
    hand_parts()
    ring((-0.24, -0.02, 0.43), 0.1)


@model("wrist")
def wrist():
    hand_parts()
    torus(0.11, 0.022, (0, 0, 0.14), "#e53935", sides=28)


@model("foot")
def foot():
    ball(0.13, (0, 0.14, 0.11), SKIN, scale=(0.9, 1, 0.85))
    tube([(0, 0.11, 0.1), (0, -0.2, 0.08)], [0.11, 0.1], SKIN, 16)
    ball(0.12, (0, -0.2, 0.07), SKIN, scale=(1.25, 0.9, 0.55))
    tube([(0, 0.12, 0.14), (0, 0.16, 0.46)], [0.1, 0.085], SKIN, 16)
    for i, r in enumerate((0.06, 0.042, 0.038, 0.034, 0.03)):
        x = -0.11 + i * 0.058 + (0.008 if i else 0)
        ball(r, (x, -0.29 + i * 0.012, r * 0.95), SKIN, scale=(1, 1.3, 1))


@model("leg")
def leg():
    box((0.26, 0.22, 0.2), (0, 0.02, 0.98), NAVY, bevel=0.05)
    tube([(0, 0, 0.92), (0, -0.04, 0.52), (0, 0.02, 0.09)], [0.11, 0.08, 0.05], SKIN, 16)
    ball(0.075, (0, 0.01, 0.07), SKIN)
    tube([(0, 0.02, 0.06), (0, -0.19, 0.04)], [0.06, 0.045], SKIN, 12)


@model("heel")
def heel():
    ball(0.13, (0, 0.14, 0.11), SKIN, scale=(0.9, 1, 0.85))
    tube([(0, 0.11, 0.1), (0, -0.2, 0.08)], [0.11, 0.09], SKIN, 16)
    ball(0.1, (0, -0.22, 0.07), SKIN, scale=(1.3, 1, 0.65))
    tube([(0, 0.12, 0.14), (0, 0.16, 0.46)], [0.1, 0.085], SKIN, 16)
    ring((0.1, 0.16, 0.11), 0.13, axis="x")


@model("hair")
def hair():
    bust()
    ball(0.33, (0, 0.1, 0.55), BROWN, scale=(1.12, 0.85, 1.2), sides=24)
    for s in (-1, 1):
        tube([(s * 0.25, -0.05, 0.75), (s * 0.36, -0.02, 0.45), (s * 0.3, -0.04, 0.15)], [0.09, 0.09, 0.05], BROWN, 12)
    ball(0.2, (-0.08, -0.14, 0.82), BROWN, scale=(1.3, 0.8, 0.55))


@model("shoulder")
def shoulder():
    shown(lambda p: (0.12, -0.11, p.top - 0.05), 0.1)


@model("neck")
def neck():
    shown(lambda p: (0, -0.08, p.neck), 0.09)


@model("elbow")
def elbow():
    shown(lambda p: (p.hands[1][0] * 0.62 + 0.03, -0.06, (p.top - 0.06 + p.hands[1][2]) / 2), 0.085)


@model("knee")
def knee():
    shown(lambda p: (0.065, -0.09, p.hip * 0.55), 0.075, shorts=True)


@model("ankle")
def ankle():
    shown(lambda p: (0.065, -0.1, 0.09), 0.07, shorts=True)


@model("skin")
def skin():
    hand_parts()
    ball(0.17, (0.3, 0.0, 0.62), "#dff3ff", scale=(1, 0.2, 1))
    torus(0.17, 0.025, (0.3, -0.01, 0.62), DARK, axis="y", sides=28)
    ball(0.13, (0.3, -0.03, 0.62), SKIN, scale=(1, 0.2, 1))
    for x, z in ((0.26, 0.66), (0.33, 0.68), (0.3, 0.6), (0.36, 0.57), (0.24, 0.56)):
        ball(0.012, (x, -0.06, z), "#c9825a")
    rod((0.19, -0.01, 0.49), (0.08, -0.04, 0.3), 0.028, BROWN)


@model("heart")
def heart():
    pts = []
    for i in range(40):
        t = 2 * math.pi * i / 40
        pts.append((0.022 * 16 * math.sin(t) ** 3, 0.022 * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))))
    extrude(pts, 0.22, "#e53935", (0, 0, 0.4), bevel=0.012)
    ball(0.05, (-0.17, -0.12, 0.52), "#ff8a80", scale=(1.3, 0.4, 0.9))


def skull_parts(z=0.0):
    ball(0.27, (0, 0, z + 0.42), BONE, scale=(1, 1.02, 0.95), sides=28)
    box((0.27, 0.24, 0.18), (0, -0.08, z + 0.17), BONE, bevel=0.05)
    for s in (-1, 1):
        ball(0.08, (s * 0.1, -0.23, z + 0.39), DARK, scale=(1, 0.6, 1.1))
    ball(0.035, (0, -0.27, z + 0.28), DARK, scale=(1, 0.5, 1.3))
    for x in (-0.07, -0.023, 0.023, 0.07):
        box((0.01, 0.02, 0.09), (x, -0.2, z + 0.14), DARK)


@model("skull")
def skull():
    skull_parts()


@model("skeleton")
def skeleton():
    ball(0.13, (0, 0, 1.22), BONE, sides=20)
    box((0.12, 0.11, 0.08), (0, -0.04, 1.11), BONE, bevel=0.025)
    for s in (-1, 1):
        ball(0.035, (s * 0.048, -0.115, 1.23), DARK)
        rod((0, 0, 0.96), (s * 0.18, 0, 0.98), 0.025, BONE)
        tube([(s * 0.18, 0, 0.98), (s * 0.27, 0, 0.74), (s * 0.31, -0.03, 0.52)], 0.025, BONE, 8)
        ball(0.045, (s * 0.32, -0.03, 0.49), BONE, scale=(1, 0.6, 1.2))
        tube([(s * 0.07, 0, 0.6), (s * 0.1, 0, 0.33), (s * 0.11, 0, 0.05)], 0.03, BONE, 8)
        ball(0.055, (s * 0.12, -0.05, 0.035), BONE, scale=(1, 1.6, 0.6))
        for p in ((s * 0.18, 0, 0.98), (s * 0.27, 0, 0.74), (s * 0.1, 0, 0.33)):
            ball(0.038, p, BONE)
    rod((0, 0, 0.6), (0, 0, 1.12), 0.028, BONE)
    for i, w in enumerate((0.13, 0.14, 0.12, 0.09)):
        torus(w, 0.018, (0, -0.02, 0.93 - i * 0.065), BONE, sides=20)
    torus(0.085, 0.035, (0, 0, 0.6), BONE, sides=18)
