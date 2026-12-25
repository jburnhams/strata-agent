"""Key-concept actions the first pass left out, on the same posed figure (kc_actions)."""

from kc_actions import BLUE, BROWN, GREEN, GREY, NAVY, ORANGE, PINK, PURPLE, RED, SKIN, TEAL, WATER, WHITE, WOOD, YELLOW, drop, person
from kit import arc, ball, box, cyl, lathe, model, rod, torus, tube

DOWN = [((s * 0.21, 0, 0.66), (s * 0.23, -0.01, 0.5)) for s in (-1, 1)]


def seat(z=0.3):
    box((0.34, 0.3, 0.06), (0, 0.12, z), WOOD, bevel=0.015)
    for x in (-0.14, 0.14):
        for y in (0.0, 0.24):
            rod((x, y, 0), (x, y, z), 0.022, WOOD)


def sitting(shirt=GREEN, arms=None, **face):
    seat()
    return person(
        shirt,
        NAVY,
        hip=(0, 0.1, 0.39),
        chest=(0, 0.08, 0.69),
        legs=[((s * 0.09, -0.17, 0.38), (s * 0.09, -0.19, 0.05)) for s in (-1, 1)],
        arms=arms or [((s * 0.19, -0.02, 0.54), (s * 0.09, -0.14, 0.44)) for s in (-1, 1)],
        **face,
    )


@model("sit")
def sit():
    sitting()


@model("eat")
def eat():
    sitting(
        RED,
        mouth="open",
        arms=[((-0.22, -0.12, 0.55), (-0.13, -0.3, 0.57)), ((0.24, -0.14, 0.66), (0.08, -0.22, 0.85))],
    )
    rod((0.08, -0.22, 0.85), (0.03, -0.19, 0.93), 0.011, GREY)
    ball(0.035, (0.03, -0.19, 0.93), ORANGE)
    cyl(0.1, 0.05, (-0.13, -0.33, 0.54), WHITE, r2=0.13)


@model("drink")
def drink():
    person(
        BLUE,
        BROWN,
        eyes="shut",
        mouth="o",
        pitch=-10,
        arms=[DOWN[0], ((0.24, -0.16, 0.72), (0.09, -0.23, 0.9))],
    )
    cyl(0.055, 0.14, (0.05, -0.22, 0.93), ORANGE, r2=0.068, rot=(25, -25, 0))


@model("talk")
def talk():
    person(TEAL, NAVY, mouth="open", arms=[DOWN[0], ((0.24, -0.08, 0.66), (0.28, -0.22, 0.78))])
    ball(0.15, (0.34, -0.1, 1.27), WHITE, scale=(1.3, 0.35, 0.85))
    tube([(0.26, -0.11, 1.2), (0.17, -0.13, 1.09)], [0.035, 0.004], WHITE, 8)
    for i in range(3):
        ball(0.022, (0.26 + i * 0.08, -0.17, 1.27), NAVY, sides=8)


@model("sing")
def sing():
    person(PURPLE, PURPLE, dress=True, mouth="yawn", eyes="happy", style="long",
           arms=[((s * 0.2, -0.12, 0.64), (s * 0.04, -0.18, 0.7)) for s in (-1, 1)])
    rod((0.0, -0.2, 0.62), (0.0, -0.22, 0.8), 0.02, NAVY)
    ball(0.05, (0.0, -0.23, 0.83), GREY)


@model("wave")
def wave():
    person(ORANGE, NAVY, mouth="laugh", arms=[DOWN[0], ((0.3, -0.05, 0.86), (0.34, -0.08, 1.07))])

@model("clap")
def clap():
    person(YELLOW, TEAL, eyes="happy", mouth="laugh",
           arms=[((s * 0.22, -0.16, 0.66), (s * 0.04, -0.3, 0.76)) for s in (-1, 1)])

@model("catch")
def catch():
    person(GREEN, NAVY, mouth="open", brows="up",
           arms=[((s * 0.22, -0.18, 0.72), (s * 0.12, -0.34, 0.82)) for s in (-1, 1)])
    ball(0.1, (0, -0.37, 0.95), RED)

@model("jump")
def jump():
    person(RED, BLUE, hip=(0, 0, 0.72), chest=(0, 0, 1.02), mouth="laugh", eyes="happy",
           arms=[((s * 0.29, 0, 1.13), (s * 0.34, -0.02, 1.34)) for s in (-1, 1)],
           legs=[((s * 0.18, -0.12, 0.55), (s * 0.15, 0.02, 0.35)) for s in (-1, 1)])
    cyl(0.28, 0.012, (0, 0, 0.0), GREY, sides=24)
    for s in (-1, 1):
        rod((s * 0.12, -0.02, 0.06), (s * 0.12, -0.02, 0.22), 0.012, GREY)


@model("climb")
def climb():
    person(ORANGE, BROWN, hip=(0, 0, 0.6), chest=(0, 0, 0.9),
           arms=[((-0.24, 0.03, 1.0), (-0.2, 0.12, 1.2)), ((0.25, 0.02, 0.82), (0.2, 0.12, 0.95))],
           legs=[((-0.15, -0.09, 0.45), (-0.11, 0.1, 0.33)), ((0.13, 0.03, 0.34), (0.11, 0.11, 0.09))])
    for x in (-0.2, 0.2):
        rod((x, 0.14, 0), (x, 0.14, 1.5), 0.028, WOOD)
    for i in range(6):
        rod((-0.2, 0.14, 0.05 + i * 0.24), (0.2, 0.14, 0.05 + i * 0.24), 0.022, WOOD)


@model("fall")
def fall():
    person(TEAL, NAVY, hip=(0.08, 0, 0.34), chest=(-0.2, 0, 0.46), neck=(-0.4, -0.04, 0.55), mouth="o", brows="up",
           roll=-35,
           arms=[((-0.32, -0.08, 0.34), (-0.45, -0.1, 0.19)), ((-0.04, -0.08, 0.66), (0.02, -0.1, 0.86))],
           legs=[((0.29, -0.05, 0.47), (0.42, -0.06, 0.66)), ((0.3, 0.05, 0.3), (0.5, 0.05, 0.37))])
    ball(0.1, (0.1, 0, 0.05), YELLOW, scale=(2.2, 0.8, 0.3), rot=(0, -12, 0))


@model("sleep")
def sleep():
    box((0.62, 1.22, 0.14), (0, 0.1, 0.09), WOOD, bevel=0.02)
    box((0.56, 1.16, 0.1), (0, 0.1, 0.2), WHITE, bevel=0.045)
    box((0.44, 0.26, 0.09), (0, 0.54, 0.29), PINK, bevel=0.04)
    ball(0.16, (0, 0.42, 0.42), SKIN, sides=20)
    ball(0.165, (0, 0.47, 0.44), BROWN, sides=18)
    for s in (-1, 1):
        tube([(s * 0.03, 0.34, 0.565), (s * 0.055, 0.32, 0.562), (s * 0.085, 0.345, 0.56)], 0.008, NAVY, 6)
    box((0.6, 0.8, 0.16), (0, -0.1, 0.3), BLUE, bevel=0.07)

@model("dance")
def dance():
    person(PINK, PINK, dress=True, eyes="happy", mouth="laugh", style="bunches", roll=10,
           arms=[((-0.28, 0, 0.9), (-0.22, -0.02, 1.13)), ((0.27, -0.03, 0.72), (0.43, -0.04, 0.8))],
           legs=[((-0.07, 0, 0.28), (-0.06, 0, 0.05)), ((0.24, -0.08, 0.34), (0.38, -0.08, 0.21))])


@model("spin")
def spin():
    person(PURPLE, PURPLE, dress=True, eyes="happy", mouth="laugh", style="long",
           arms=[((s * 0.29, 0, 0.82), (s * 0.45, 0, 0.83)) for s in (-1, 1)])
    cyl(0.2, 0.05, (0, 0, 0.025), TEAL, sides=28)


@model("kick")
def kick():
    person(RED, WHITE, chest=(0, 0.07, 0.8), mouth="open",
           arms=[((-0.26, -0.06, 0.72), (-0.38, -0.12, 0.83)), ((0.25, 0.1, 0.68), (0.32, 0.18, 0.55))],
           legs=[((-0.09, 0.02, 0.28), (-0.1, 0.02, 0.05)), ((0.09, -0.22, 0.39), (0.1, -0.45, 0.27))])
    ball(0.11, (0.1, -0.64, 0.3), YELLOW)


@model("bite")
def bite():
    person(GREEN, BROWN, eyes="happy", mouth="open",
           arms=[((s * 0.25, -0.16, 0.74), (s * 0.09, -0.23, 0.9)) for s in (-1, 1)])
    ball(0.085, (0, -0.24, 0.93), RED)
    rod((0, -0.24, 1.0), (0.02, -0.24, 1.05), 0.01, BROWN)


@model("blow")
def blow():
    person(BLUE, NAVY, eyes="shut", mouth="o", arms=[DOWN[0], ((0.22, -0.2, 0.74), (0.13, -0.32, 0.84))])
    rod((0.13, -0.32, 0.8), (0.1, -0.32, 0.93), 0.012, PURPLE)
    torus(0.04, 0.01, (0.09, -0.32, 0.97), PURPLE, axis="y")
    for x, z, r in ((0.11, 1.03, 0.055), (0.17, 1.13, 0.07), (0.16, 1.25, 0.05)):
        ball(r, (x, -0.32, z), WATER)


@model("wrap")
def wrap():
    person(RED, GREEN, pitch=10, arms=[((s * 0.23, -0.14, 0.6), (s * 0.17, -0.34, 0.62)) for s in (-1, 1)])
    box((0.34, 0.26, 0.2), (0, -0.36, 0.5), YELLOW, bevel=0.012)
    box((0.06, 0.275, 0.215), (0, -0.36, 0.5), PURPLE)
    box((0.355, 0.06, 0.215), (0, -0.36, 0.5), PURPLE)
    for s in (-1, 1):
        torus(0.045, 0.016, (s * 0.045, -0.36, 0.64), PURPLE, axis="y")
    box((0.55, 0.42, 0.04), (0, -0.38, 0.38), WOOD)
    for x in (-0.23, 0.23):
        rod((x, -0.38, 0), (x, -0.38, 0.37), 0.028, WOOD)


@model("swim")
def swim():
    box((1.3, 0.8, 0.2), (0, 0, 0.1), WATER, bevel=0.06)
    person(RED, SKIN, hip=(0.22, 0, 0.19), chest=(-0.07, 0, 0.24), neck=(-0.29, -0.03, 0.38), mouth="open", style="bald",
           arms=[((-0.2, -0.2, 0.32), (-0.45, -0.24, 0.24)), ((0.0, 0.18, 0.5), (-0.22, 0.2, 0.55))],
           legs=[((0.38, -0.08, 0.2), (0.54, -0.09, 0.27)), ((0.38, 0.08, 0.18), (0.55, 0.09, 0.17))])
    for x, z in ((0.55, 0.3), (0.62, 0.25), (0.5, 0.36)):
        drop((x, -0.12, z), 0.025, WHITE)


@model("dive")
def dive():
    box((0.9, 0.7, 0.14), (-0.1, 0, 0.07), WATER, bevel=0.05)
    person(TEAL, SKIN, hip=(0.12, 0, 0.82), chest=(-0.07, 0, 0.6), neck=(-0.17, -0.06, 0.45), style="bald", roll=-130,
           arms=[((-0.2, 0, 0.36), (-0.27, -0.01, 0.17)), ((-0.08, -0.08, 0.35), (-0.22, -0.05, 0.16))],
           legs=[((0.24, -0.06, 1.01), (0.34, -0.06, 1.2)), ((0.26, 0.06, 0.99), (0.38, 0.06, 1.17))])
    for x, z in ((-0.42, 0.22), (-0.1, 0.2), (-0.35, 0.3)):
        drop((x, -0.15, z), 0.028, WHITE)


@model("float")
def float_():
    box((1.3, 0.8, 0.14), (0, 0, 0.07), WATER, bevel=0.05)
    torus(0.24, 0.09, (0.05, 0, 0.2), ORANGE, sides=28)
    person(YELLOW, BLUE, hip=(0.05, 0, 0.17), chest=(-0.19, 0, 0.3), neck=(-0.36, -0.04, 0.42), eyes="shut", roll=-30,
           arms=[((-0.2, -0.24, 0.3), (-0.05, -0.33, 0.27)), ((-0.2, 0.24, 0.3), (-0.05, 0.33, 0.27))],
           legs=[((0.33, -0.08, 0.3), (0.52, -0.09, 0.22)), ((0.33, 0.08, 0.3), (0.52, 0.09, 0.22))])


@model("roll")
def roll():
    person(GREEN, NAVY, hip=(0.02, 0, 0.37), chest=(-0.14, 0, 0.2), neck=(-0.01, -0.1, 0.19), eyes="happy",
           mouth="laugh", roll=100,
           arms=[((-0.2, -0.16, 0.28), (0.02, -0.2, 0.36)), ((-0.18, 0.16, 0.28), (0.04, 0.2, 0.36))],
           legs=[((0.24, -0.09, 0.2), (0.11, -0.09, 0.11)), ((0.24, 0.09, 0.2), (0.11, 0.09, 0.11))])

@model("feed")
def feed():
    person(PINK, BLUE, pitch=10, arms=[((-0.22, -0.02, 0.63), (-0.18, -0.1, 0.55)), ((0.24, -0.14, 0.62), (0.34, -0.3, 0.55))])
    lathe([(0.04, 0.0), (0.12, 0.03), (0.14, 0.1)], RED, (0.46, -0.32, 0))
    ball(0.11, (0.46, -0.32, 0.1), BROWN, scale=(1, 1, 0.45))
    for z, x in ((0.46, 0.38), (0.36, 0.42), (0.26, 0.45)):
        ball(0.022, (x, -0.31, z), BROWN)
    rod((0.34, -0.3, 0.53), (0.46, -0.32, 0.12), 0.004, BROWN)


@model("pour")
def pour():
    person(TEAL, BROWN, pitch=10, arms=[DOWN[0], ((0.25, -0.14, 0.72), (0.18, -0.3, 0.85))])
    cyl(0.085, 0.17, (0.12, -0.32, 0.86), RED, r2=0.1, rot=(0, -55, 0))
    tube([(0.03, -0.32, 0.9), (-0.06, -0.32, 0.8), (-0.08, -0.32, 0.55)], 0.022, WATER, 8)
    cyl(0.09, 0.17, (-0.08, -0.32, 0.47), WHITE, r2=0.11)
    box((0.5, 0.34, 0.04), (0, -0.33, 0.36), WOOD)
    for x in (-0.2, 0.2):
        rod((x, -0.33, 0), (x, -0.33, 0.35), 0.028, WOOD)


@model("spill")
def spill():
    box((0.62, 0.42, 0.05), (0, 0, 0.42), WOOD, bevel=0.01)
    for x in (-0.26, 0.26):
        for y in (-0.16, 0.16):
            rod((x, y, 0), (x, y, 0.42), 0.028, WOOD)
    cyl(0.08, 0.22, (-0.08, 0, 0.525), WHITE, axis="x", r2=0.065)
    ball(0.15, (0.13, -0.01, 0.45), ORANGE, scale=(1.1, 0.9, 0.08))
    tube([(0.24, -0.08, 0.45), (0.33, -0.13, 0.43), (0.34, -0.14, 0.2)], [0.035, 0.028, 0.015], ORANGE, 8)
    for z in (0.11, 0.02):
        drop((0.34, -0.14, z), 0.022, ORANGE)


@model("dig")
def dig():
    person(YELLOW, BLUE, hip=(0.0, 0.03, 0.47), chest=(0, -0.1, 0.74), pitch=8,
           arms=[((-0.17, -0.2, 0.62), (0.04, -0.3, 0.55)), ((0.24, -0.1, 0.55), (0.2, -0.3, 0.42))],
           legs=[((-0.12, -0.08, 0.28), (-0.15, -0.12, 0.05)), ((0.12, 0.08, 0.28), (0.14, 0.14, 0.05))])
    rod((-0.04, -0.29, 0.62), (0.34, -0.32, 0.18), 0.018, WOOD)
    box((0.13, 0.03, 0.16), (0.39, -0.32, 0.12), GREY, rot=(0, -42, 0), bevel=0.01)
    ball(0.17, (0.47, -0.3, 0.0), BROWN, scale=(1.2, 1, 0.55))


@model("knit")
def knit():
    sitting(PURPLE, style="bun", pitch=12,
            arms=[((s * 0.2, -0.07, 0.55), (s * 0.08, -0.22, 0.56)) for s in (-1, 1)])
    for s in (-1, 1):
        rod((s * 0.1, -0.21, 0.55), (-s * 0.09, -0.29, 0.66), 0.01, GREY)
    box((0.18, 0.02, 0.16), (0, -0.26, 0.47), RED, bevel=0.008)
    ball(0.075, (0.28, -0.18, 0.08), RED)
    tube([(0.09, -0.26, 0.42), (0.18, -0.24, 0.2), (0.26, -0.19, 0.11)], 0.007, RED, 6)
