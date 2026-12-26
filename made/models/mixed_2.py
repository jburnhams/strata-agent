import math
import random

import bpy
from kit import arc, ball, box, cyl, extrude, lathe, mesh, model, rod, star_outline, text, torus, tube
from mathutils import Matrix

GOLD, SILVER, BRONZE = "#f6c026", "#c9ced3", "#d9822b"


def circle(r, n=24, c=(0, 0), sx=1.0, sy=1.0):
    return [
        (c[0] + r * sx * math.cos(2 * math.pi * i / n), c[1] + r * sy * math.sin(2 * math.pi * i / n)) for i in range(n)
    ]


@model("red paper lantern")
def lantern():
    prof = (
        [(0.05, 0)] + [(0.05 + 0.09 * math.sin(math.pi * i / 14), 0.3 * i / 14) for i in range(1, 14)] + [(0.05, 0.3)]
    )
    lathe(prof, "#d32f2f", sides=20)
    for i in (2, 4, 6, 8, 10, 12):
        z = 0.3 * i / 14
        torus(0.05 + 0.09 * math.sin(math.pi * i / 14), 0.0035, (0, 0, z), "#ff8f00" if i in (6, 8) else "#8e1b1b")
    for z in (-0.012, 0.312):
        cyl(0.058, 0.032, (0, 0, z), "#37474f", bevel=0.004)
    tube(arc((0, 0, 0.325), 0.035, 0, 180, "xz"), 0.004, "#37474f")
    rod((0, 0, 0.358), (0, 0, 0.45), 0.003, "#5d4037")
    rod((0, 0, -0.025), (0, 0, -0.06), 0.008, GOLD)
    cyl(0.022, 0.05, (0, 0, -0.078), GOLD, r2=0.008)


@model("sparkler")
def sparkler():
    rod((0, 0, 0), (0, 0, 0.16), 0.0045, "#8d6e63")
    rod((0, 0, 0.14), (0, 0, 0.27), 0.007, "#78909c")
    c = (0, 0, 0.27)
    ball(0.022, c, "#fff8e1")
    rnd = random.Random(3)
    n = 22
    for i in range(n):
        z = 1 - 2 * (i + 0.5) / n
        a = i * 2.39996
        s = math.sqrt(1 - z * z)
        d = (s * math.cos(a), s * math.sin(a), z)
        L = rnd.uniform(0.07, 0.125)
        end = tuple(c[k] + d[k] * L for k in range(3))
        tube([c, end], [0.004, 0.0012], "#ffca28" if i % 2 else "#fff3c4", 5)
        if i % 3 == 0:
            extrude(star_outline(4, 0.02, 0.005), 0.004, "#ffe082", at=end)
        else:
            ball(0.006, end, "#ff9800", sides=6)


@model("tanabata tree")
def tanabata():
    lathe([(0, 0), (0.09, 0), (0.11, 0.12), (0, 0.12)], "#8d6e63")
    stem = [(0, 0, 0.1), (0.0, 0, 0.45), (0.03, 0, 0.8), (0.1, 0, 1.1), (0.2, 0, 1.28)]
    tube(stem, [0.024, 0.022, 0.018, 0.012, 0.006], "#7cb342")
    for p in stem[1:3]:
        torus(0.022, 0.006, p, "#558b2f")
    branches = [
        [(0.0, 0, 0.55), (-0.18, -0.02, 0.75), (-0.36, -0.02, 0.8)],
        [(0.02, 0, 0.72), (0.2, -0.04, 0.85), (0.38, -0.04, 0.84)],
        [(0.03, 0, 0.85), (-0.12, 0.03, 1.08), (-0.3, 0.03, 1.15)],
        [(0.07, 0, 1.0), (0.22, 0.02, 1.12), (0.4, 0.02, 1.12)],
    ]
    for b in [*branches, stem[2:]]:
        tube(b, [0.01] * (len(b) - 1) + [0.004], "#7cb342")
        for p in (b[-1], b[-2]):
            for dx, dz, ang in ((-0.06, 0.03, 30), (0.06, 0.035, -30), (0.015, 0.075, -80)):
                ball(0.075, (p[0] + dx, p[1], p[2] + dz), "#8bc34a", scale=(1, 0.12, 0.24), rot=(0, ang, 0), sides=8)
    cols = ["#e53935", "#fbc02d", "#4fc3f7", "#ec407a", "#ffffff", "#ff9800"]
    spots = [branches[0][1], branches[0][2], branches[1][1], branches[1][2], branches[2][2], branches[3][2]]
    for col, p in zip(cols, spots, strict=False):
        rod(p, (p[0], p[1] - 0.02, p[2] - 0.07), 0.0025, "#616161")
        box((0.065, 0.006, 0.18), (p[0], p[1] - 0.02, p[2] - 0.155), col)


@model("ticket")
def ticket():
    w, h = 0.07, 0.036
    pts = (
        [(-w, -h), (w, -h)]
        + [(w - 0.01 * math.sin(a), 0.01 * -math.cos(a)) for a in [math.pi * i / 8 for i in range(9)]]
        + [(w, h), (-w, h)]
    )
    pts += [(-w + 0.01 * math.sin(a), 0.01 * math.cos(a)) for a in [math.pi * i / 8 for i in range(9)]]
    extrude(pts, 0.003, "#fbc02d")
    f = -0.0022
    for i in range(6):
        cyl(0.0033, 0.001, (0.025, f, -0.03 + 0.012 * i), "#fff8e1", axis="y")
    for z, x, L in ((0.016, -0.028, 0.05), (0.002, -0.022, 0.062)):
        box((L, 0.001, 0.007), (x, f, z), "#5d4037")
    for i, t in enumerate((2, 1, 3, 1, 2, 3, 1, 2, 1, 3)):
        box((0.001 * t, 0.001, 0.014), (-0.052 + 0.005 * i, f, -0.019), "#8d6e22")
    box((0.022, 0.001, 0.022), (0.047, f, 0.012), "#a1822a")
    box((0.022, 0.001, 0.004), (0.047, f, -0.012), "#5d4037")
    box((0.016, 0.001, 0.004), (0.044, f, -0.02), "#5d4037")


def heart(r, at, col, depth):
    pts = []
    for i in range(24):
        t = 2 * math.pi * i / 24
        pts.append(
            (
                r / 16 * 16 * math.sin(t) ** 3,
                r / 16 * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)),
            )
        )
    extrude(pts, depth, col, at=at)


@model("wedding")
def wedding():
    # a chapel with a bell tower and hearts, as the picture shows
    box((2.2, 1.4, 1.1), (0.4, 0, 0.55), "#eeeeee")
    mesh(
        [
            (-0.8, -0.85, 1.08),
            (1.65, -0.85, 1.08),
            (1.65, 0.85, 1.08),
            (-0.8, 0.85, 1.08),
            (-0.8, 0, 1.75),
            (1.65, 0, 1.75),
        ],
        [(0, 1, 5, 4), (2, 3, 4, 5), (1, 2, 5), (3, 0, 4), (3, 2, 1, 0)],
        "#f06292",
    )
    box((0.85, 0.9, 2.3), (-0.75, -0.35, 1.15), "#f5f5f5")
    cyl(0.72, 0.9, (-0.75, -0.35, 2.73), "#f06292", r2=0, sides=4, rot=(0, 0, 45))
    ball(0.07, (-0.75, -0.35, 3.19), GOLD)
    cyl(0.25, 0.06, (-0.75, -0.8, 1.8), "#546e7a", axis="y")
    lathe([(0, 0), (0.16, 0), (0.11, 0.08), (0.08, 0.2), (0, 0.24)], GOLD, at=(-0.75, -0.85, 1.68), sides=12)

    def arch(x, y, w, h, col, d=0.06):
        extrude(
            [(-w, 0), (w, 0)] + [(w * math.cos(a), h + w * math.sin(a)) for a in [math.pi * i / 10 for i in range(11)]],
            d,
            col,
            at=(x, y, 0),
        )

    arch(-0.75, -0.81, 0.27, 0.62, "#ec407a")
    arch(-0.75, -0.84, 0.19, 0.6, "#8d6e63")
    for x in (0.1, 0.65, 1.2):
        arch(x, -0.71, 0.14, 0.62, "#80cbc4")
    for x, z, r in ((0.45, 2.55, 0.42), (1.25, 2.05, 0.28)):
        heart(r, (x, -0.2, z), "#e91e63", 0.14)
        rod((x, -0.2, z - r * 0.7), (x, -0.2, 1.4), 0.015, "#f8bbd0")


@model("wrapped gift")
def gift():
    box((0.24, 0.24, 0.2), (0, 0, 0.1), "#fb8c00", bevel=0.004)
    box((0.26, 0.26, 0.05), (0, 0, 0.215), "#ffb300", bevel=0.005)
    R = "#e53935"
    box((0.05, 0.246, 0.202), (0, 0, 0.101), R)
    box((0.246, 0.05, 0.202), (0, 0, 0.101), R)
    box((0.052, 0.266, 0.054), (0, 0, 0.216), R)
    box((0.266, 0.052, 0.054), (0, 0, 0.216), R)
    for s in (-1, 1):
        pts = [
            (0, 0, 0.245),
            (s * 0.05, 0, 0.32),
            (s * 0.115, 0, 0.32),
            (s * 0.12, 0, 0.27),
            (s * 0.06, 0, 0.245),
            (0, 0, 0.248),
        ]
        tube(pts, 0.014, R)
        tube(
            [(0, 0, 0.247), (s * 0.05, -0.08, 0.25), (s * 0.08, -0.135, 0.24), (s * 0.09, -0.14, 0.18)],
            0.012,
            "#c62828",
        )
    ball(0.028, (0, 0, 0.255), R)


def hourglass(done):
    wood = "#b5754a"
    for z in (0.012, 0.268):
        cyl(0.085, 0.024, (0, 0, z), wood, bevel=0.005, sides=24)
    for a in (90, 210, 330):
        x, y = 0.073 * math.cos(math.radians(a)), 0.073 * math.sin(math.radians(a))
        rod((x, y, 0.02), (x, y, 0.26), 0.006, "#8d5a36")
    # the glass is drawn as thin ribs and rims so the sand inside shows
    prof = [(0.052, 0.024), (0.056, 0.06), (0.04, 0.105), (0.008, 0.14), (0.04, 0.175), (0.056, 0.22), (0.052, 0.256)]
    for a in (0, 60, 120, 180, 240, 300):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        tube([(r * c, r * s, z) for r, z in prof], 0.0035, "#81d4fa", 6)
    for r, z in ((0.056, 0.06), (0.056, 0.22), (0.009, 0.14)):
        torus(r, 0.004, (0, 0, z), "#81d4fa")
    sand = "#f2b705"
    if done:
        lathe([(0, 0.024), (0.05, 0.024), (0.052, 0.055), (0.035, 0.075), (0, 0.108)], sand)
    else:
        lathe([(0, 0.14), (0.008, 0.14), (0.037, 0.172), (0.049, 0.2), (0, 0.19)], sand)
        rod((0, 0, 0.04), (0, 0, 0.145), 0.0035, sand)
        lathe([(0, 0.024), (0.046, 0.024), (0, 0.062)], sand)


@model("hourglass done")
def hg_done():
    hourglass(True)


@model("hourglass not done")
def hg_not():
    hourglass(False)


def dial(y, z, r, ticks=12):
    for i in range(ticks):
        a = 2 * math.pi * i / ticks
        k = 1.0 if i % 3 == 0 else 0.55
        box(
            (r * 0.05, 0.002, r * 0.18 * k),
            (r * 0.82 * math.sin(a), y, z + r * 0.82 * math.cos(a)),
            "#455a64",
            rot=(0, math.degrees(a), 0),
        )


@model("stopwatch")
def stopwatch():
    r = 0.035
    cyl(r, 0.016, (0, 0, r), "#b0bec5", axis="y", sides=32, bevel=0.003)
    cyl(r * 0.82, 0.003, (0, -0.008, r), "#ffffff", axis="y", sides=32)
    torus(r * 0.84, 0.002, (0, -0.009, r), "#78909c", axis="y", sides=32)
    dial(-0.01, r, r * 0.78)
    rod((0, -0.011, r), (0, -0.011, r + 0.022), 0.0012, "#212121")
    ball(0.0035, (0, -0.011, r), "#e53935")
    cyl(0.005, 0.01, (0, 0, 2 * r + 0.003), "#90a4ae")
    cyl(0.0095, 0.008, (0, 0, 2 * r + 0.011), "#607d8b", bevel=0.0015)
    torus(0.009, 0.0018, (0, 0, 2 * r + 0.022), "#90a4ae", axis="y")
    a = math.radians(42)
    d = (math.sin(a), 0, math.cos(a))
    rod((d[0] * 0.03, 0, r + d[2] * 0.03), (d[0] * 0.043, 0, r + d[2] * 0.043), 0.003, "#90a4ae")
    cyl(0.006, 0.006, (d[0] * 0.044, 0, r + d[2] * 0.044), "#607d8b", rot=(0, 42, 0))


@model("timer clock")
def timer_clock():
    out = [(-0.065, 0), (0.065, 0)] + [
        (0.062 * math.cos(a), 0.075 + 0.062 * math.sin(a)) for a in [math.pi * i / 16 for i in range(17)]
    ]
    extrude(out, 0.06, "#80cbc4", bevel=0.008)
    cyl(0.05, 0.006, (0, -0.031, 0.072), "#ffffff", axis="y", sides=32)
    torus(0.05, 0.003, (0, -0.033, 0.072), "#607d8b", axis="y", sides=32)
    dial(-0.035, 0.072, 0.048)
    box((0.02, 0.018, 0.064), (0, -0.041, 0.072), "#cfd8dc", bevel=0.008)
    box((0.003, 0.002, 0.026), (0, -0.0505, 0.083), "#455a64")
    extrude([(-0.009, 0.014), (0.009, 0.014), (0, -0.004)], 0.006, "#e53935", at=(0, -0.031, 0.122))


@model("coin")
def coin():
    r = 0.0125
    cyl(r, 0.0028, (0, 0, r), "#f9b612", axis="y", sides=32, metal=0.6)
    for s in (-1, 1):
        y = s * 0.0016
        torus(r * 0.9, 0.0007, (0, y, r), "#ffd54f", axis="y", sides=32, metal=0.6)
        C = "#ffe082"
        extrude([(-0.0065, 0.0022), (0.0065, 0.0022), (0, 0.0062)], 0.001, C, at=(0, y, r))
        for x in (-0.0045, -0.0015, 0.0015, 0.0045):
            box((0.0015, 0.001, 0.0065), (x, y, r - 0.0012), C)
        box((0.0125, 0.001, 0.0016), (0, y, r - 0.0049), C)
        box((0.0125, 0.001, 0.001), (0, y, r + 0.0022), C)


@model("credit card")
def credit_card():
    w, h, r = 0.0428, 0.027, 0.004
    pts = []
    for cx, cy, a0 in ((w - r, h - r, 0), (-w + r, h - r, 90), (-w + r, -h + r, 180), (w - r, -h + r, 270)):
        pts += [
            (cx + r * math.cos(math.radians(a0 + i * 22.5)), cy + r * math.sin(math.radians(a0 + i * 22.5)))
            for i in range(5)
        ]
    extrude(pts, 0.0016, "#fbc02d", at=(0, 0, h))
    box((0.0856, 0.0022, 0.011), (0, 0, h + 0.013), "#37474f")
    box((0.072, 0.001, 0.01), (-0.003, -0.0009, h - 0.004), "#ffffff")
    tube(
        [
            (-0.035 + 0.0022 * i, -0.0016, h - 0.004 + 0.0028 * math.sin(i * 1.9) * (1 if i < 12 else 0.3))
            for i in range(19)
        ],
        0.0005,
        "#263238",
        5,
    )
    box((0.018, 0.001, 0.004), (0.028, -0.0009, h - 0.017), "#fff3c4")
    box((0.03, 0.001, 0.003), (-0.022, -0.0009, h - 0.017), "#8d6e22")


def wad(symbol, main, dark, ink, at=(0, 0, 0)):
    """A banded stack of notes standing on its long edge."""
    x0, y0, z0 = at
    w, h = 0.156, 0.072
    for i in range(5):
        y = y0 + (i - 2) * 0.0042
        dx = (0, 0.002, -0.0015, 0.0015, 0)[i]
        box((w, 0.0038, h), (x0 + dx, y, z0 + h / 2), main if i % 2 == 0 else dark)
    f = y0 - 0.0108
    for z in (0.008, h - 0.008):
        box((w - 0.014, 0.001, 0.0028), (x0, f, z0 + z), dark)
    for x in (-w / 2 + 0.008, w / 2 - 0.008):
        box((0.0028, 0.001, h - 0.014), (x0 + x, f, z0 + h / 2), dark)
    cyl(0.019, 0.001, (x0 + 0.043, f, z0 + h / 2), dark, axis="y", sides=24)
    text(symbol, 0.052, 0.0016, (x0 - 0.043, f - 0.0006, z0 + h / 2), ink)
    box((0.03, 0.025, h + 0.003), (x0, y0, z0 + h / 2), "#ffe0a3")


@model("dollar banknote")
def dollar():
    wad("$", "#66bb6a", "#2e7d32", "#ffffff")


@model("euro banknote")
def euro():
    wad("€", "#29b6f6", "#1565c0", "#ffffff")


@model("pound banknote")
def pound():
    wad("£", "#b39ddb", "#5e35b1", "#ffffff")


@model("yen banknote")
def yen():
    wad("¥", "#f4b860", "#8d6e4f", "#ffffff")


@model("money bag")
def money_bag():
    C = "#f6bd27"
    lathe(
        [
            (0, 0),
            (0.11, 0),
            (0.15, 0.04),
            (0.155, 0.1),
            (0.125, 0.17),
            (0.07, 0.225),
            (0.038, 0.255),
            (0.045, 0.275),
            (0.07, 0.31),
            (0.055, 0.318),
            (0.03, 0.29),
            (0, 0.29),
        ],
        C,
        sides=20,
    )
    torus(0.042, 0.011, (0, 0, 0.258), "#a1662f")
    tube([(0.03, -0.042, 0.258), (0.055, -0.07, 0.22), (0.06, -0.095, 0.19)], 0.007, "#a1662f")
    text("$", 0.17, 0.012, (0, -0.154, 0.095), "#6d4c41")


@model("money with wings")
def money_wings():
    wad("$", "#66bb6a", "#2e7d32", "#ffffff")
    for s in (-1, 1):
        for i, (L, ang) in enumerate(((0.12, 48), (0.105, 27), (0.085, 7), (0.062, -13))):
            a = math.radians(ang)
            x0, z0 = s * 0.072, 0.05 - i * 0.006
            cx, cz = x0 + s * math.cos(a) * L / 2, z0 + math.sin(a) * L / 2
            ball(
                L / 2,
                (cx, 0.002 + i * 0.001, cz),
                "#eceff1" if i % 2 == 0 else "#cfd8dc",
                scale=(1, 0.14, 0.24),
                rot=(0, -s * ang, 0),
                sides=12,
            )


def medal_ribbon(left, right, top=0.13, bottom=0.056):
    for s, col in ((-1, left), (1, right)):
        extrude(
            [(s * 0.034, top), (s * 0.008, top), (-s * 0.006, bottom), (s * 0.016, bottom)],
            0.003,
            col,
            at=(0, s * 0.0008, 0),
        )


def place_medal(col, rim, number=None):
    medal_ribbon("#2196f3", "#1565c0")
    box((0.026, 0.007, 0.01), (0.0, 0, 0.056), col, bevel=0.002, metal=0.5)
    cyl(0.028, 0.006, (0, 0, 0.028), col, axis="y", sides=32, bevel=0.001, metal=0.5)
    torus(0.0245, 0.0022, (0, -0.0032, 0.028), rim, axis="y", sides=32, metal=0.5)
    if number == "1":
        extrude(
            [
                (-0.011, -0.014),
                (0.011, -0.014),
                (0.011, -0.009),
                (0.004, -0.009),
                (0.004, 0.015),
                (-0.002, 0.015),
                (-0.012, 0.007),
                (-0.008, 0.002),
                (-0.003, 0.006),
                (-0.003, -0.009),
                (-0.011, -0.009),
            ],
            0.003,
            rim,
            at=(0, -0.0035, 0.028),
        )
    elif number:
        text(number, 0.038, 0.003, (0, -0.0038, 0.028), rim)
    else:
        extrude(star_outline(5, 0.018, 0.0078), 0.003, rim, at=(0, -0.0035, 0.028))


@model("1st place medal")
def m1():
    place_medal(GOLD, "#e8710a", "1")


@model("2nd place medal")
def m2():
    place_medal(SILVER, "#6b747c", "2")


@model("3rd place medal")
def m3():
    place_medal(BRONZE, "#8c3b10", "3")


@model("medal")
def medal():
    place_medal(BRONZE if False else "#f7a928", "#ef6c00")


@model("military medal")
def military():
    for x, col in ((-0.012, "#1565c0"), (-0.0075, "#eeeeee"), (0, "#d50f2f"), (0.0075, "#eeeeee"), (0.012, "#1565c0")):
        box((0.01 if x == 0 else 0.005, 0.004, 0.05), (x, 0, 0.09), col)
    box((0.034, 0.006, 0.006), (0, 0, 0.117), "#b08d2f", metal=0.5)
    extrude([(-0.015, 0.068), (0.015, 0.068), (0.003, 0.052), (-0.003, 0.052)], 0.006, "#b08d2f", metal=0.5)
    torus(0.0055, 0.0018, (0, 0, 0.049), "#d4af37", axis="y", metal=0.5)
    extrude(star_outline(5, 0.032, 0.0135), 0.006, "#d4a017", at=(0, 0, 0.014), bevel=0.001, metal=0.5)
    extrude(star_outline(5, 0.019, 0.008), 0.003, "#ffe082", at=(0, -0.004, 0.014), metal=0.5)


def strip(path, width, col, y=0.0, thick=0.003):
    """A flat fabric ribbon along a path of (x, z) or (x, z, y) points."""
    n = len(path)
    edges = []
    for i, p in enumerate(path):
        a, b = path[max(i - 1, 0)], path[min(i + 1, n - 1)]
        dx, dz = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dz) or 1
        nx, nz = -dz / L * width / 2, dx / L * width / 2
        py = y + (p[2] if len(p) > 2 else 0)
        edges.append(((p[0] + nx, py, p[1] + nz), (p[0] - nx, py, p[1] - nz)))
    verts, faces = [], []
    for a, b in edges:
        verts += [a, b, (b[0], b[1] + thick, b[2]), (a[0], a[1] + thick, a[2])]
    for i in range(n - 1):
        o = 4 * i
        for k in range(4):
            faces.append((o + k, o + (k + 1) % 4, o + 4 + (k + 1) % 4, o + 4 + k))
    faces += [(3, 2, 1, 0), tuple(4 * (n - 1) + k for k in range(4))]
    mesh(verts, faces, col)


@model("reminder ribbon")
def reminder():
    loop = [(0.022 * math.cos(math.radians(a)), 0.09 + 0.026 * math.sin(math.radians(a))) for a in range(-10, 191, 20)]
    path = (
        [(-0.034, 0.0, -0.004), (-0.01, 0.032, -0.004), (0.012, 0.062, -0.003)]
        + [(x, z, 0.0) for x, z in loop]
        + [(-0.012, 0.062, 0.003), (0.01, 0.032, 0.004), (0.034, 0.0, 0.004)]
    )
    strip(path, 0.022, "#fbc02d")


@model("ribbon")
def bow():
    P, D = "#ec407a", "#c2185b"
    for s in (-1, 1):
        pts = [
            (0, 0.11),
            (s * 0.04, 0.14),
            (s * 0.085, 0.155),
            (s * 0.095, 0.11),
            (s * 0.085, 0.067),
            (s * 0.04, 0.08),
            (0, 0.108),
        ]
        strip([(x, z, 0) for x, z in pts], 0.03, P, y=-0.006, thick=0.02)
        extrude(
            [(0, 0.115), (s * 0.075, 0.148), (s * 0.082, 0.11), (s * 0.075, 0.075), (0, 0.105)],
            0.005,
            D,
            at=(0, 0.008, 0),
        )
        extrude(
            [(s * 0.002, 0.11), (s * 0.025, 0.11), (s * 0.075, 0.012), (s * 0.05, 0.022), (s * 0.038, 0.0)],
            0.006,
            P,
            at=(0, s * 0.002, 0),
        )
    box((0.035, 0.03, 0.04), (0, -0.002, 0.11), D, bevel=0.01)


@model("rosette")
def rosette():
    c = 0.11
    for n, R, r, col, y, off in (
        (8, 0.068, 0.04, "#ff6f00", 0.012, 22.5),
        (8, 0.063, 0.038, "#ffb300", 0.0, 0),
        (8, 0.034, 0.026, "#ffca28", -0.012, 22.5),
        (6, 0.02, 0.013, "#ffffff", -0.022, 0),
    ):
        for i in range(n):
            a = math.radians(off + i * 360 / n)
            cyl(r, 0.012, (R * math.cos(a), y, c + R * math.sin(a)), col, axis="y", bevel=0.003, sides=14)
        cyl(R, 0.012, (0, y + 0.001, c), col, axis="y")
    ball(0.016, (0, -0.028, c), "#fdd835", scale=(1, 0.7, 1))


@model("trophy")
def trophy():
    box((0.11, 0.11, 0.05), (0, 0, 0.025), "#795548", bevel=0.004)
    box((0.055, 0.004, 0.022), (0, -0.056, 0.025), GOLD, metal=0.5)
    lathe(
        [
            (0, 0.048),
            (0.04, 0.048),
            (0.016, 0.065),
            (0.011, 0.11),
            (0.03, 0.128),
            (0.055, 0.15),
            (0.07, 0.2),
            (0.075, 0.26),
            (0.067, 0.26),
            (0.06, 0.2),
            (0.04, 0.155),
            (0, 0.145),
        ],
        "#ffc107",
        metal=0.6,
        sides=24,
    )
    torus(0.072, 0.006, (0, 0, 0.26), "#ffd54f", metal=0.6)
    for s in (-1, 1):
        tube(
            [
                (s * 0.066, 0, 0.245),
                (s * 0.11, 0, 0.245),
                (s * 0.115, 0, 0.21),
                (s * 0.095, 0, 0.175),
                (s * 0.052, 0, 0.152),
            ],
            0.008,
            "#f9a825",
            metal=0.6,
        )


SKIN, BROWN, SHIRT = "#f9c22e", "#5d4037", "#455a64"


def person(h, shirt, legs, hair, long_hair=False, skirt=False, child=False, fringe=False):
    """A standing figure `h` tall; children have a bigger head and shorter legs."""
    hr = h * (0.13 if child else 0.085)
    hz = h - hr * 1.06
    neck = hz - hr * 0.85
    hip = h * (0.36 if child else 0.46)
    w = h * 0.1
    for s in (-1, 1):
        x = s * w * 0.55
        rod((x, 0, h * 0.04), (x, 0, hip + 0.03), h * (0.03 if skirt else 0.042), SKIN if skirt or child else legs)
        box((h * 0.085, h * 0.14, h * 0.05), (x, -h * 0.025, h * 0.025), "#37474f", bevel=h * 0.015)
        if child:
            rod((x, 0, hip * 0.62), (x, 0, hip + 0.02), h * 0.05, legs)
    if skirt:
        cyl(w * 1.65, hip * 0.55, (0, 0, hip * 0.82), legs, r2=w * 0.8, sides=16)
    else:
        box((w * 2.0, w * 1.15, h * 0.09), (0, 0, hip + h * 0.02), legs, bevel=h * 0.02)
    top = neck - h * 0.01
    box((w * 2.1, w * 1.2, top - hip - h * 0.03), (0, 0, (top + hip + h * 0.03) / 2), shirt, bevel=h * 0.035)
    for s in (-1, 1):
        sh = (s * w * 1.0, 0, top - h * 0.04)
        hand = (s * w * 1.75, 0, hip + h * 0.0)
        rod(sh, hand, h * 0.033, shirt)
        ball(h * 0.038, hand, SKIN, sides=10)
    cyl(h * 0.032, h * 0.06, (0, 0, neck), SKIN)
    ball(hr, (0, 0, hz), SKIN, sides=20)
    # hair: a cap over the top and back of the head, leaving the face clear
    _rings, n, k = [], 24, 9
    verts, faces = [], []
    for j in range(k + 1):
        for i in range(n):
            a = 2 * math.pi * i / n
            front = max(0.0, -math.sin(a))
            low = math.radians(118) - math.radians(72 if not fringe else 78) * min(1, front * 1.25)
            t = max(0.02, low * j / k)
            R = hr * 1.09
            verts.append((R * math.sin(t) * math.cos(a), R * math.sin(t) * math.sin(a), hz + R * math.cos(t)))
    for j in range(k):
        for i in range(n):
            a, b = j * n + i, j * n + (i + 1) % n
            faces.append((a, a + n, b + n, b))
    faces.append(tuple(range(n)))
    mesh(verts, faces, hair)
    if long_hair:
        box((hr * 1.9, hr * 0.55, hr * 2.0), (0, hr * 0.68, hz - hr * 0.75), hair, bevel=hr * 0.22)
        for s in (-1, 1):
            ball(hr * 0.5, (s * hr * 0.9, hr * 0.1, hz - hr * 0.55), hair, scale=(0.55, 0.9, 1.9), sides=12)
    if child:
        for i in range(4):
            ball(
                hr * 0.3,
                (hr * (-0.45 + 0.3 * i), -hr * 0.72, hz + hr * 0.68),
                hair,
                scale=(0.8, 0.7, 0.55),
                sides=8,
                rot=(0, 25, 0),
            )
    for s in (-1, 1):
        ball(hr * 0.11, (s * hr * 0.36, -hr * 0.93, hz + hr * 0.02), BROWN, scale=(1, 0.6, 1.2), sides=8)
    tube(
        [
            (hr * 0.34 * math.sin(a), -hr * 0.93 + hr * 0.02 * abs(a), hz - hr * 0.22 - hr * 0.2 * math.cos(a))
            for a in (-1.0, -0.5, 0, 0.5, 1.0)
        ],
        hr * 0.04,
        BROWN,
        6,
    )


@model("boy")
def boy():
    person(1.15, "#e53935", "#1e88e5", BROWN, child=True)


@model("man")
def man():
    person(1.8, "#1e88e5", "#37474f", "#4e342e")


@model("woman")
def woman():
    person(1.68, "#8e24aa", "#3949ab", "#4e342e", long_hair=True, skirt=True)


@model("keycap 10")
def keycap():
    def frustum(b, t, z0, z1, col):
        v = [(sx * w, sy * w, z) for w, z in ((b, z0), (t, z1)) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        mesh(v, [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)], col)

    frustum(0.0095, 0.0076, 0, 0.008, "#546e7a")
    box((0.0148, 0.0148, 0.0014), (0, 0, 0.0085), "#90a4ae", bevel=0.0005)
    text("10", 0.0115, 0.0008, (0, 0, 0.0094), "#ffffff", rot=(0, 0, 0))
    tip = Matrix.Rotation(math.radians(72), 4, "X")
    bpy.context.view_layer.update()
    for o in list(bpy.context.scene.objects):
        o.data.transform(tip @ o.matrix_world)
        o.matrix_world = Matrix()


@model("thumbs up")
def thumbs_up():
    C, D = "#fbc02d", "#f9b21d"
    box((0.055, 0.04, 0.085), (0.004, 0, 0.052), C, bevel=0.015)
    for i in range(4):
        z = 0.022 + 0.0205 * i
        rod((-0.005, -0.01, z), (0.037, -0.01, z), 0.0105, C if i % 2 else D)
        for x in (-0.005, 0.037):
            ball(0.0105, (x, -0.01, z), C if i % 2 else D, sides=10)
    tube(
        [(-0.02, 0, 0.055), (-0.022, 0, 0.09), (-0.012, 0, 0.122), (-0.008, 0, 0.145)],
        [0.019, 0.017, 0.014, 0.0125],
        C,
        12,
    )
    ball(0.0125, (-0.008, 0, 0.145), C, sides=12)
    box((0.032, 0.042, 0.055), (-0.038, 0, 0.04), C, bevel=0.012)


@model("tooth")
def tooth():
    W = "#f1f3f5"
    n = 24
    # (half width, height, cusp height) from the neck up to the biting surface
    loft = [
        (0.0036, 0.0105, 0),
        (0.0046, 0.0128, 0),
        (0.0057, 0.0162, 0),
        (0.0058, 0.0188, 0.0004),
        (0.0048, 0.0204, 0.0012),
        (0.0026, 0.0204, 0.0009),
    ]
    verts = []
    for r, z, cusp in loft:
        for i in range(n):
            t = 2 * math.pi * i / n
            c, q = math.cos(t), math.sin(t)
            verts.append(
                (
                    r * math.copysign(abs(c) ** 0.65, c),
                    0.85 * r * math.copysign(abs(q) ** 0.65, q),
                    z - cusp * math.cos(4 * t),
                )
            )
    faces = [
        (j * n + i, j * n + (i + 1) % n, (j + 1) * n + (i + 1) % n, (j + 1) * n + i)
        for j in range(len(loft) - 1)
        for i in range(n)
    ]
    top = len(verts)
    verts.append((0, 0, 0.0194))
    faces += [((len(loft) - 1) * n + i, (len(loft) - 1) * n + (i + 1) % n, top) for i in range(n)]
    faces.append(tuple(range(n - 1, -1, -1)))
    mesh(verts, faces, W)
    for s in (-1, 1):
        tube(
            [(s * 0.0024, 0, 0.0125), (s * 0.0034, 0, 0.006), (s * 0.0027, 0, 0.0005)], [0.0028, 0.0019, 0.0006], W, 12
        )


@model("burnt-out candle")
def burnt():
    lathe(
        [(0, 0), (0.042, 0), (0.062, 0.022), (0.065, 0.027), (0.056, 0.027), (0.04, 0.01), (0, 0.01)],
        "#607d8b",
        sides=24,
    )
    wax = "#f7e6bc"
    lathe(
        [
            (0, 0.008),
            (0.047, 0.01),
            (0.048, 0.018),
            (0.035, 0.024),
            (0.034, 0.048),
            (0.037, 0.056),
            (0.028, 0.055),
            (0.015, 0.047),
            (0, 0.047),
        ],
        wax,
        sides=24,
    )
    for a, L in ((200, 0.028), (255, 0.04), (300, 0.018), (40, 0.03), (130, 0.022)):
        x, y = 0.035 * math.cos(math.radians(a)), 0.035 * math.sin(math.radians(a))
        tube([(x, y, 0.054), (x * 1.04, y * 1.04, 0.054 - L)], [0.0055, 0.0065], "#fff3d6")
        ball(0.0065, (x * 1.04, y * 1.04, 0.054 - L), "#fff3d6", sides=8)
    tube([(0, 0, 0.045), (0, 0, 0.07), (0.005, 0, 0.083), (0.014, 0, 0.087)], 0.0032, "#212121")


@model("pear core")
def pear_core():
    F, S = "#f5e6b8", "#a4c639"
    lathe([(0, 0), (0.016, 0.001), (0.026, 0.01), (0.022, 0.018), (0, 0.018)], S)
    lathe(
        [
            (0, 0.016),
            (0.022, 0.018),
            (0.027, 0.028),
            (0.026, 0.038),
            (0.015, 0.045),
            (0.018, 0.05),
            (0.011, 0.058),
            (0.015, 0.063),
            (0.009, 0.072),
            (0.012, 0.077),
            (0.009, 0.086),
            (0, 0.086),
        ],
        F,
        sides=14,
    )
    lathe([(0, 0.084), (0.012, 0.085), (0.01, 0.096), (0.004, 0.103), (0, 0.103)], S)
    tube([(0, 0, 0.101), (0.001, 0, 0.114), (0.006, 0, 0.124)], 0.0024, "#6d4c41")
    for s in (-1, 1):
        ball(0.0042, (s * 0.0075, -0.0262, 0.031), "#4e342e", scale=(0.8, 0.5, 1.35), sides=10, rot=(0, -s * 18, 0))


@model("poster: animals in the forest")
def poster():
    box((0.62, 0.008, 0.42), (0, 0, 0.21), "#ffffff")
    box((0.58, 0.002, 0.2), (0, -0.0045, 0.3), "#b3e0f7")
    box((0.58, 0.002, 0.18), (0, -0.0045, 0.11), "#8ccf5a")
    y = -0.007

    def disc(x, z, rx, rz, col, dy=0.0):
        extrude(circle(1, 14, sx=rx, sy=rz), 0.003, col, at=(x, y + dy, z))

    def flat(pts, col, dy=0.0):
        extrude(pts, 0.003, col, at=(0, y + dy, 0))

    for x in (-0.22, 0.0, 0.21):
        flat([(x - 0.008, 0.19), (x + 0.008, 0.19), (x + 0.008, 0.31), (x - 0.008, 0.31)], "#8d6e63")
        for dx, dz in ((-0.027, 0.0), (0.027, 0.0), (0, 0.028)):
            disc(x + dx, 0.31 + dz, 0.036, 0.036, "#43a047", -0.001 - abs(dx) * 0.01 - dz * 0.02)
    # a deer
    disc(-0.14, 0.13, 0.05, 0.028, "#a9713f")
    disc(-0.09, 0.172, 0.022, 0.019, "#a9713f", -0.001)
    for x in (-0.175, -0.155, -0.125, -0.105):
        flat([(x - 0.005, 0.075), (x + 0.005, 0.075), (x + 0.005, 0.125), (x - 0.005, 0.125)], "#8d5a30", 0.0005)
    flat([(-0.11, 0.135), (-0.085, 0.165), (-0.105, 0.17), (-0.128, 0.142)], "#a9713f", -0.0005)
    for s in (-1, 1):
        flat(
            [
                (-0.09 + s * 0.004, 0.185),
                (-0.09 + s * 0.012, 0.185),
                (-0.09 + s * 0.028, 0.222),
                (-0.09 + s * 0.022, 0.224),
            ],
            "#5d4037",
            0.0003,
        )
    # a fox
    disc(0.07, 0.085, 0.038, 0.022, "#ef6c00")
    disc(0.033, 0.11, 0.022, 0.019, "#ef6c00", -0.001)
    for dx in (-0.016, 0.006):
        flat([(0.026 + dx, 0.122), (0.04 + dx, 0.122), (0.033 + dx, 0.148)], "#ef6c00", -0.0015)
    flat([(0.095, 0.085), (0.15, 0.13), (0.14, 0.085), (0.11, 0.072)], "#ef6c00", 0.0005)
    disc(0.142, 0.118, 0.012, 0.012, "#ffffff", -0.001)
    disc(0.022, 0.108, 0.004, 0.004, "#212121", -0.003)
    # a white rabbit
    disc(0.21, 0.09, 0.03, 0.025, "#ffffff")
    disc(0.19, 0.122, 0.019, 0.018, "#ffffff", -0.001)
    for dx in (-0.009, 0.009):
        disc(0.19 + dx, 0.155, 0.006, 0.022, "#ffffff", -0.0005)
    disc(0.184, 0.125, 0.0035, 0.0035, "#212121", -0.003)
    disc(-0.02, 0.048, 0.06, 0.018, "#4fc3f7")


@model("whole balloon")
def balloon():
    prof = (
        [(0, 0.22)]
        + [
            (
                0.14 * math.sin(math.pi * i / 16) * (0.84 + 0.16 * i / 16),
                0.22 + 0.34 * (1 - math.cos(math.pi * i / 16)) / 2,
            )
            for i in range(1, 16)
        ]
        + [(0, 0.56)]
    )
    lathe(prof, "#f44336", sides=24)
    cyl(0.022, 0.028, (0, 0, 0.212), "#d32f2f", r2=0.006)
    ball(0.028, (-0.052, -0.1, 0.47), "#ffab91", scale=(0.7, 0.3, 1.2), rot=(0, 35, 0), sides=10)
    tube([(0.018 * math.sin(i / 16 * 3 * math.pi), 0, 0.205 - 0.205 * i / 16) for i in range(17)], 0.0035, "#9e9e9e", 6)


@model("whole flower")
def flower():
    G = "#43a047"
    tube([(0, 0.008, 0), (0.008, 0.008, 0.1), (0, 0.008, 0.2), (0, 0.008, 0.28)], 0.008, G)
    for s, z in ((1, 0.09), (-1, 0.13)):
        ball(0.05, (s * 0.046, 0.008, z + 0.022), "#66bb6a", scale=(1, 0.18, 0.42), rot=(0, -s * 35, 0))
    c = 0.3
    for i in range(8):
        a = math.radians(90 + 45 * i)
        ball(
            0.04,
            (0.052 * math.cos(a), 0, c + 0.052 * math.sin(a)),
            "#ff69b4",
            scale=(1, 0.22, 0.56),
            rot=(0, -(90 + 45 * i), 0),
        )
    ball(0.033, (0, -0.008, c), "#ffb300", scale=(1, 0.55, 1))


@model("whole pear")
def whole_pear():
    lathe(
        [
            (0, 0.006),
            (0.015, 0),
            (0.033, 0.006),
            (0.042, 0.025),
            (0.04, 0.043),
            (0.029, 0.06),
            (0.021, 0.077),
            (0.018, 0.09),
            (0.012, 0.099),
            (0, 0.102),
        ],
        "#b4c943",
        sides=24,
    )
    tube([(0, 0, 0.099), (0.001, 0, 0.114), (0.007, 0, 0.126)], 0.0026, "#6d4c41")
