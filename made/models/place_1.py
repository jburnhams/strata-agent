import itertools
import math
import random

from kit import ball, box, cyl, extrude, lathe, mesh, model, rod, star_outline, text, torus, tube

WHITE, GLASS, DARK = "#f4f1ea", "#7fb8d0", "#3a3f45"
STONE, STONE2, BRICK, ROOF = "#cfdbe6", "#93a7ba", "#c0392b", "#b5482f"


def block(x0, x1, y0, y1, z0, z1, c, bevel=0.0):
    return box((x1 - x0, y1 - y0, z1 - z0), ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), c, bevel)


def gable(w, d, h, at, c, gable_c=None):
    """Triangular prism roof, ridge along Y (gable faces the front)."""
    x, y, z = at
    extrude([(-w / 2, 0), (w / 2, 0), (0, h)], d, gable_c or c, at=(x, y, z))
    if gable_c:
        slope = math.atan2(h, w / 2)
        length = math.hypot(w / 2, h) * 1.1
        t = w * 0.03
        for s in (-1, 1):
            box(
                (length, d * 1.12, t),
                (x + s * w * 0.262, y, z + h * 0.476 + t * 0.6),
                c,
                rot=(0, s * math.degrees(slope), 0),
            )


def hip(w, d, h, at, c, top=0.0):
    """Four-sided roof; `top` is the fraction of the base left at the top."""
    x, y, z = at
    a, b = w / 2, d / 2
    ta, tb = a * top, max(b * top, 0.001)
    ta = max(ta, 0.001)
    v = [
        (x - a, y - b, z),
        (x + a, y - b, z),
        (x + a, y + b, z),
        (x - a, y + b, z),
        (x - ta, y - tb, z + h),
        (x + ta, y - tb, z + h),
        (x + ta, y + tb, z + h),
        (x - ta, y + tb, z + h),
    ]
    mesh(v, [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)], c)


def windows(xs, zs, y, w, h, c=GLASS):
    """Panes on a face looking -Y at depth y."""
    for x in xs:
        for z in zs:
            box((w, 0.12, h), (x, y, z), c)


def side_windows(ys, zs, x, w, h, c=GLASS):
    for yy in ys:
        for z in zs:
            box((0.12, w, h), (x, yy, z), c)


def all_round(W, D, xs, ys, zs, w, h, c=GLASS):
    windows(xs, zs, -D / 2, w, h, c)
    windows(xs, zs, D / 2, w, h, c)
    side_windows(ys, zs, -W / 2, w, h, c)
    side_windows(ys, zs, W / 2, w, h, c)


def door(x, y, w, h, c="#8d5a3b", z=0.0):
    box((w, 0.16, h), (x, y, z + h / 2), c)
    ball(w * 0.07, (x + w * 0.3, y - 0.1, z + h * 0.48), "#e8b931", sides=8)


def pine(x, y, h, c="#2e7d46", z=0.0):
    cyl(h * 0.05, h * 0.25, (x, y, z + h * 0.12), "#6d4c35", sides=8)
    for _i, (r, zz) in enumerate([(0.3, 0.35), (0.24, 0.57), (0.17, 0.78)]):
        cyl(h * r, h * 0.34, (x, y, z + h * zz), c, r2=0, sides=10)


def tree(x, y, h, c="#5aa63c", z=0.0):
    cyl(h * 0.05, h * 0.5, (x, y, z + h * 0.25), "#7a5236", sides=8)
    ball(h * 0.27, (x, y, z + h * 0.68), c, scale=(1, 1, 1.2), sides=10)


def person(x, y, h, shirt="#f39c12", z=0.0):
    for s in (-1, 1):
        rod((x + s * h * 0.07, y, z), (x + s * h * 0.05, y, z + h * 0.45), h * 0.045, "#2c4a70")
        rod((x + s * h * 0.11, y, z + h * 0.72), (x + s * h * 0.19, y, z + h * 0.45), h * 0.035, shirt)
    cyl(h * 0.12, h * 0.34, (x, y, z + h * 0.6), shirt)
    ball(h * 0.1, (x, y, z + h * 0.85), "#e0a679", sides=10)
    ball(h * 0.12, (x, y, z + h * 0.9), "#ffd21f", scale=(1, 1, 0.6), sides=10)


def column(x, y, z0, z1, r, c=WHITE):
    cyl(r, z1 - z0, (x, y, (z0 + z1) / 2), c, sides=12)
    box((r * 2.8, r * 2.8, r * 0.8), (x, y, z0 + r * 0.4), c)
    box((r * 2.8, r * 2.8, r * 0.8), (x, y, z1 - r * 0.4), c)


def temple_front(W, D, ncol):
    for i in range(3):
        block(
            -W / 2 - 0.9 + i * 0.3,
            W / 2 + 0.9 - i * 0.3,
            -D / 2 - 0.9 + i * 0.3,
            D / 2 + 0.6,
            i * 0.3,
            (i + 1) * 0.3,
            STONE2 if i == 0 else STONE,
        )
    block(-W / 2 + 0.3, W / 2 - 0.3, -D / 2 + 1.6, D / 2, 0.9, 6.0, "#6f879c")
    for i in range(ncol):
        column(-W / 2 + 0.7 + i * (W - 1.4) / (ncol - 1), -D / 2 + 0.6, 0.9, 6.0, 0.38)
    block(-W / 2, W / 2, -D / 2, D / 2, 6.0, 6.8, STONE, 0.05)


@model("bank")
def bank():
    W, D = 10, 7
    temple_front(W, D, 4)
    gable(W + 0.6, D, 3.0, (0, 0, 6.8), STONE, None)
    extrude(
        [(-W / 2 - 0.3, 0), (0, 3.05), (W / 2 + 0.3, 0), (W / 2 + 0.3, 0.3), (0, 3.4), (-W / 2 - 0.3, 0.3)],
        D + 0.3,
        STONE2,
        at=(0, 0, 6.75),
    )
    cyl(1.15, 0.3, (0, -D / 2 - 0.05, 7.95), "#1f5fa8", axis="y", sides=24)
    text("$", 1.9, 0.2, (0, -D / 2 - 0.25, 7.95), "#ffffff")
    door(0, -D / 2 + 1.55, 1.8, 3.2, DARK, 0.9)


@model("classical building")
def classical():
    W, D = 13, 8
    temple_front(W, D, 6)
    gable(W + 0.4, D, 2.8, (0, 0, 6.8), STONE, None)
    extrude(
        [(-W / 2 - 0.3, 0), (0, 2.85), (W / 2 + 0.3, 0), (W / 2 + 0.3, 0.35), (0, 3.25), (-W / 2 - 0.3, 0.35)],
        D + 0.4,
        "#7890a5",
        at=(0, 0, 6.75),
    )
    extrude([(-4.6, 0.35), (4.6, 0.35), (0, 2.25)], 0.1, STONE2, at=(0, -D / 2 - 0.02, 6.8))
    for x in (-3.8, 0, 3.8):
        box((1.3, 0.2, 3), (x, -D / 2 + 1.55, 2.4), DARK)


@model("barber pole")
def barber():
    silver = "#c9ced4"
    for z0, z1 in [(0, 0.1), (0.72, 0.8)]:
        cyl(0.13, z1 - z0, (0, 0, (z0 + z1) / 2), silver, sides=24, bevel=0.015, metal=0.7)
    lathe([(0.11, 0), (0.07, -0.06), (0.03, -0.09), (0, -0.095)][::-1], silver, metal=0.7)
    ball(0.09, (0, 0, 0.83), silver, sides=16, metal=0.7)
    # helical stripes: a finely cut cylinder coloured by angle and height
    n, m, r, z0, z1 = 32, 36, 0.1, 0.09, 0.73
    cols = {"#f7f7f7": [], "#d32f2f": [], "#1e73d8": []}
    for j in range(m):
        for i in range(n):
            phase = ((i + j) % 16) / 16 * 4
            c = ["#d32f2f", "#f7f7f7", "#1e73d8", "#f7f7f7"][int(phase)]
            cols[c].append((i, j))
    for c, cells in cols.items():
        v, f = [], []
        for i, j in cells:
            k = len(v)
            for di, dj in [(0, 0), (1, 0), (1, 1), (0, 1)]:
                a = 2 * math.pi * (i + di) / n
                v.append((r * math.cos(a), r * math.sin(a), z0 + (z1 - z0) * (j + dj) / m))
            f.append((k, k + 1, k + 2, k + 3))
        mesh(v, f, c)
    box((0.14, 0.05, 0.1), (0, 0.13, 0.05), DARK)


def disc(rx, ry, h, at, c, sides=32):
    o = cyl(1, h, at, c, sides=sides)
    o.scale = (rx, ry, 1)
    return o


@model("beach with umbrella")
def beach():
    disc(1.9, 1.5, 0.2, (0, 0, 0.1), "#f2c27b")
    extrude(
        [(-1.9, 0.0), (-1.6, -0.82), (-0.9, -1.33), (0, -1.5), (-0.25, -1.0), (-0.9, -0.6), (-1.2, 0.2), (-1.5, 0.9)],
        0.06,
        "#29b6d8",
        at=(0, 0, 0.22),
        plane="xy",
    )
    rod((0.1, 0.1, 0.15), (0.47, 0.1, 2.15), 0.035, "#8d6e63")
    cx, cz, R, n = 0.45, 1.55, 1.15, 12
    for k in range(n):
        v = [(cx + 0.02, 0.1, cz + 0.6)]
        for ang in (k, k + 0.5, k + 1):
            a = 2 * math.pi * ang / n
            v.append((cx + R * 0.65 * math.cos(a), 0.1 + R * 0.65 * math.sin(a), cz + 0.42))
        for ang in (k, k + 0.5, k + 1):
            a = 2 * math.pi * ang / n
            v.append((cx + R * math.cos(a), 0.1 + R * math.sin(a), cz + (0.08 if ang % 1 == 0 else 0.0)))
        mesh(v, [(0, 1, 2), (0, 2, 3), (1, 4, 5, 2), (2, 5, 6, 3)], "#ef5045" if k % 2 == 0 else "#fafafa")
    ball(0.06, (cx + 0.02, 0.1, 2.17), "#ef5045", sides=8)
    extrude(star_outline(5, 0.3, 0.13), 0.07, "#ff8f00", at=(0.1, -0.85, 0.22), plane="xy")


@model("bridge")
def bridge():
    disc(3.2, 2.6, 0.01, (0, 0, -1), "#000000") if False else None
    stone, L = "#b08d6a", 6.0
    for y0, y1 in [(-1.0, 1.0)]:
        out = (
            [(-L, 0), (-4.2, 0)]
            + [(4.2 * math.cos(a), 2.2 * math.sin(a)) for a in [math.pi * (1 - i / 16) for i in range(1, 16)]]
            + [(4.2, 0), (L, 0), (L, 2.2)]
        )
        out += [(L * (1 - i / 8), 2.2 + 1.0 * math.sin(math.pi * i / 8)) for i in range(1, 8)] + [(-L, 2.2)]
        extrude(out, y1 - y0, stone)

    def top(x):
        return 2.2 + 1.0 * math.sin(math.pi * (L - x) / (2 * L))

    xs = [-L + 0.15 + i * (2 * L - 0.3) / 12 for i in range(13)]
    for y in (-0.9, 0.9):
        for x in xs:
            rod((x, y, top(x) - 0.1), (x, y, top(x) + 0.8), 0.09, "#6d4c35")
        tube([(x, y, top(x) + 0.8) for x in xs], 0.13, "#6d4c35")
    for x in (-5.1, 5.1):
        block(x - 0.9, x + 0.9, -1.4, 1.4, -0.35, 0.15, "#5a9e48", 0.1)
    block(-4.4, 4.4, -1.6, 1.6, -0.35, -0.15, "#3b9ad9")


def suspension(deck_c, tower_c, night):
    water = "#14213d" if night else "#3b9ad9"
    disc(7.5, 2.4, 0.3, (0, 0, 0.15), water, 40)
    block(-7.6, 7.6, -0.8, 0.8, 1.6, 2.0, deck_c)
    for x in (-3.4, 3.4):
        for y in (-0.7, 0.7):
            block(x - 0.2, x + 0.2, y - 0.15, y + 0.15, 0.2, 6.2, tower_c)
        for z in (3.3, 4.7, 6.0):
            block(x - 0.14, x + 0.14, -0.7, 0.7, z - 0.15, z + 0.15, tower_c)
        block(x - 0.5, x + 0.5, -1.1, 1.1, 0.2, 0.7, "#8a8f96")
    for y in (-0.75, 0.75):
        pts = [(-7.4, y, 2.0)]
        pts += [(x, y, 2.0 + 4.2 * ((-x - 3.4) / -4.0 + 1) ** 2) for x in (-6.0, -4.7)] if False else []
        pts += [(-5.4, y, 3.4), (-3.4, y, 6.2)]
        pts += [(x, y, 2.4 + 3.8 * (x / 3.4) ** 2) for x in (-2.55, -1.7, -0.85, 0, 0.85, 1.7, 2.55)]
        pts += [(3.4, y, 6.2), (5.4, y, 3.4), (7.4, y, 2.0)]
        tube(pts, 0.07, tower_c, 6)
        for x, _, z in pts:
            if 2.45 < z < 6:
                rod((x, y, 1.9), (x, y, z), 0.03, tower_c, 6)
        if night:
            for x, _, z in pts:
                ball(0.14, (x, y, z), "#ffe066", sides=8)
            for i in range(15):
                ball(0.1, (-7 + i, y * 1.06, 2.05), "#ffe066", sides=8)
    if night:
        random.seed(3)
        for x in (-3.4, 3.4):
            for i in range(5):
                disc(0.45 - i * 0.05, 0.08, 0.03, (x, -1.25 - i * 0.22, 0.31), "#ffb74d", 8)
        extrude(
            [(math.cos(a) * 0.8, math.sin(a) * 0.8) for a in [math.radians(100 + i * 16) for i in range(11)]]
            + [
                (0.45 * math.cos(a) + 0.25, 0.65 * math.sin(a) + 0.02)
                for a in [math.radians(250 - i * 14) for i in range(11)]
            ],
            0.2,
            "#fff3b0",
            at=(0, 0.2, 7.2),
        )
        rod((0, 0.75, 2.4), (0, 0.2, 6.5), 0.03, "#26324f")


@model("bridge at night")
def bridge_night():
    suspension("#8e2f24", "#d8442f", True)


@model("building construction")
def building_construction():
    steel, yellow = "#b5533c", "#f7a81b"
    block(-6, 7, -3.5, 3.5, 0, 0.3, "#b8a58a")
    xs, ys = (1.0, 3.4, 5.8), (-1.8, 1.8)
    for x in xs:
        for y in ys:
            block(x - 0.14, x + 0.14, y - 0.14, y + 0.14, 0.2, 8.4 if x < 5 else 6, steel)
    for z in (2.6, 5.2, 7.8):
        x1 = xs[-1] if z < 6 else xs[1]
        for y in ys:
            block(xs[0], x1, y - 0.11, y + 0.11, z - 0.14, z + 0.14, steel)
        for x in xs:
            if x <= x1:
                block(x - 0.11, x + 0.11, ys[0], ys[1], z - 0.14, z + 0.14, steel)
    block(1.0, 5.8, -1.8, 1.8, 2.7, 2.9, "#9aa0a6")
    # tower crane
    mx = -3.5
    for dx in (-0.45, 0.45):
        for dy in (-0.45, 0.45):
            rod((mx + dx, dy, 0.2), (mx + dx, dy, 11), 0.1, yellow, 6)
    for i in range(9):
        z = 0.4 + i * 1.18
        for dy in (-0.45, 0.45):
            rod((mx - 0.45, dy, z), (mx + 0.45, dy, z + 1.18), 0.06, yellow, 6)
            rod((mx - 0.45, dy, z), (mx + 0.45, dy, z), 0.06, yellow, 6)
        for dx in (-0.45, 0.45):
            rod((mx + dx, -0.45, z), (mx + dx, 0.45, z + 1.18), 0.06, yellow, 6)
    block(mx - 2.8, mx + 7.6, -0.3, 0.3, 11, 11.35, yellow)
    rod((mx, 0, 11), (mx, 0, 13.2), 0.16, yellow)
    rod((mx, 0, 13.1), (mx + 7.2, 0, 11.3), 0.07, yellow, 6)
    rod((mx, 0, 13.1), (mx - 2.6, 0, 11.3), 0.07, yellow, 6)
    block(mx - 2.9, mx - 1.6, -0.55, 0.55, 10.2, 11.05, "#6b7076")
    block(mx + 0.4, mx + 1.5, -0.6, -0.1, 10.0, 11.1, "#f4f1ea")
    hx = mx + 7.0
    rod((hx, -0.1, 11.1), (hx, -2.6, 11.1), 0.12, yellow)
    rod((hx, -2.6, 11.15), (hx, -2.6, 8.0), 0.04, DARK, 6)
    for s in (-1, 1):
        rod((hx, -2.6, 8.0), (hx + s * 1.3, -2.6, 6.9), 0.035, DARK, 6)
    block(hx - 1.9, hx + 1.9, -2.75, -2.45, 6.6, 6.95, "#d32f2f")
    ball(0.22, (hx, -2.6, 8.1), DARK, sides=8)


@model("bus stop")
def bus_stop():
    frame = "#4a5058"
    block(-2.0, 2.0, -0.9, 0.9, 0, 0.12, "#b9bcc0")
    for x in (-1.5, 0.9):
        for y in (-0.5, 0.6):
            rod((x, y, 0.1), (x, y, 2.5), 0.05, frame)
    block(-1.75, 1.15, -0.75, 0.8, 2.45, 2.6, "#1e88e5", 0.03)
    block(-1.5, 0.9, 0.57, 0.63, 0.5, 2.2, "#a8d4e6")
    block(-1.53, -1.47, -0.1, 0.6, 0.5, 2.2, "#a8d4e6")
    block(-1.2, 0.6, 0.15, 0.55, 0.55, 0.65, "#8d5a3b")
    for x in (-1.0, 0.4):
        rod((x, 0.35, 0.1), (x, 0.35, 0.6), 0.04, frame)
    rod((1.65, -0.4, 0.1), (1.65, -0.4, 3.0), 0.06, frame)
    cyl(0.45, 0.1, (1.65, -0.4, 3.2), "#1e88e5", axis="y", sides=24)
    # bus pictogram
    box((0.46, 0.06, 0.44), (1.65, -0.47, 3.22), WHITE, 0.06)
    box((0.36, 0.04, 0.17), (1.65, -0.51, 3.28), "#1e88e5")
    for s in (-1, 1):
        box((0.1, 0.06, 0.12), (1.65 + s * 0.14, -0.47, 2.97), WHITE)
        ball(0.035, (1.65 + s * 0.13, -0.51, 3.07), "#1e88e5", sides=8)
    box((0.5, 0.08, 0.7), (1.65, -0.45, 1.8), WHITE)
    for i in range(5):
        box((0.38, 0.04, 0.04), (1.65, -0.5, 2.05 - i * 0.12), DARK)


@model("camping")
def camping():
    disc(2.6, 2.0, 0.15, (0, 0, 0.075), "#7cb342")
    extrude([(-1.2, 0), (1.2, 0), (0, 1.5)], 1.8, "#f59f2a", at=(-0.6, 0.15, 0.14))
    extrude([(-0.6, 0), (0.6, 0), (0, 1.1)], 0.06, "#6b3a1f", at=(-0.6, -0.77, 0.14))
    extrude([(-0.6, 0), (-0.2, 0), (0, 1.1)], 0.06, "#d97b14", at=(-0.6, -0.81, 0.14))
    rod((-0.6, -0.85, 1.66), (-0.6, 1.15, 1.66), 0.035, "#6d4c35")
    pine(0.9, 0.9, 2.8, "#2e7d46", 0.1)
    pine(1.9, 0.2, 2.2, "#43a047", 0.1)
    pine(-1.6, 1.2, 2.0, "#388e3c", 0.1)
    for a in (20, 80, 140):
        c, s = 0.38 * math.cos(math.radians(a)), 0.38 * math.sin(math.radians(a))
        rod((1.2 - c, -1.0 - s, 0.2), (1.2 + c, -1.0 + s, 0.2), 0.07, "#6d4c35")
    for r, h, c, dx in [(0.25, 0.7, "#f4511e", 0), (0.15, 0.55, "#ffa000", 0.1), (0.1, 0.4, "#ffe082", -0.07)]:
        cyl(r, h, (1.2 + dx, -1.0 - (0.0 if dx == 0 else 0.12), 0.22 + h / 2), c, r2=0, sides=10)
    for k in range(8):
        a = k * math.pi / 4
        ball(0.1, (1.2 + 0.45 * math.cos(a), -1.0 + 0.45 * math.sin(a), 0.18), "#90959c", sides=8)


@model("church")
def church():
    wall, roof = "#e8e0da", "#8d6257"
    block(-3, 3, -3, 5, 0, 4.2, wall)
    gable(6.0, 8.0, 2.6, (0, 1, 4.2), roof, wall)
    block(-1.5, 1.5, -4.2, -1.8, 0, 7.2, wall)
    gable(3.0, 2.4, 1.6, (0, -3.0, 7.2), roof, wall)
    hip(1.4, 1.4, 2.0, (0, -3.0, 8.2), roof)
    block(-0.11, 0.11, -3.11, -2.89, 9.9, 11.8, "#5d4037")
    block(-0.55, 0.55, -3.11, -2.89, 11.0, 11.25, "#5d4037")
    extrude(
        [(-0.7, 0), (0.7, 0)]
        + [(0.7 * math.cos(a), 1.7 + 0.7 * math.sin(a)) for a in [math.pi * i / 10 for i in range(11)]],
        0.15,
        "#8d5a3b",
        at=(0, -4.22, 0),
    )
    cyl(0.65, 0.16, (0, -4.22, 4.6), "#6d4c41", axis="y")
    cyl(0.48, 0.2, (0, -4.24, 4.6), "#64a9e0", axis="y")
    for x in (-2.25, 2.25):
        box((0.8, 0.14, 1.6), (x, -3.02, 2.0), "#b07fd0")
        cyl(0.4, 0.14, (x, -3.02, 2.8), "#b07fd0", axis="y")
    side_windows((-0.6, 1.4, 3.4), (2.2,), -3, 0.8, 1.8, "#64a9e0")
    side_windows((-0.6, 1.4, 3.4), (2.2,), 3, 0.8, 1.8, "#64a9e0")


@model("circus tent")
def circus():
    red, white, n, R = "#e8431f", "#fbf5ee", 16, 5.0
    for k in range(n):
        c = red if k % 2 == 0 else white
        a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n

        def P(r, a, z):
            return (r * math.cos(a), r * math.sin(a), z)

        mesh([P(R, a0, 0), P(R, a1, 0), P(R, a1, 3.14), P(R, a0, 3.14)], [(0, 1, 2, 3)], c)
        mesh([P(R * 1.08, a0, 2.95), P(R * 1.08, a1, 2.95), P(2.4, a1, 4.3), P(2.4, a0, 4.3)], [(0, 1, 2, 3)], c)
        mesh([P(2.4, a0, 4.3), P(2.4, a1, 4.3), P(0, 0, 7)], [(0, 1, 2)], c)
        am = (a0 + a1) / 2
        mesh(
            [P(R * 1.08, a0, 2.96), P(R * 1.08, am, 2.45), P(R * 1.08, a1, 2.96)],
            [(0, 1, 2)],
            "#c62828" if k % 2 == 0 else "#ffb300",
        )
    cyl(R, 0.1, (0, 0, 0.05), "#8a2a12", sides=16)
    extrude([(-1.4, 0), (1.4, 0), (0, 2.7)], 0.1, "#5a1a0c", at=(0, -R * 0.98, 0))
    rod((0, 0, 6.8), (0, 0, 8.6), 0.07, "#6d4c35")
    extrude([(0, 0), (1.3, 0.35), (0, 0.8)], 0.06, "#ff7a1a", at=(0.03, 0, 7.75))


def skyline(wall_cols, win_cols, sunset):
    block(-6.2, 6.2, -2.4, 2.4, 0, 0.3, "#4b5560")
    spec = [
        (-4.8, 0.6, 2.0, 5.5),
        (-3.0, -0.6, 1.8, 8.5),
        (-1.0, 0.8, 2.0, 11.5),
        (0.9, -0.7, 1.7, 7.0),
        (2.8, 0.6, 2.0, 10.0),
        (4.8, -0.4, 1.8, 6.0),
        (-4.3, -1.4, 1.4, 3.2),
        (3.8, -1.6, 1.4, 3.6),
    ]
    random.seed(11)
    for i, (x, y, w, h) in enumerate(spec):
        d = 1.5
        block(x - w / 2, x + w / 2, y - d / 2, y + d / 2, 0.2, h, wall_cols[i % len(wall_cols)])
        z = 0.9
        while z < h - 0.4:
            for dx in (-w * 0.28, 0, w * 0.28):
                box((w * 0.17, 0.08, 0.34), (x + dx, y - d / 2, z), random.choice(win_cols))
            for dy in (-0.35, 0.35):
                for s in (-1, 1):
                    box((0.08, 0.28, 0.34), (x + s * w / 2, y + dy, z), random.choice(win_cols))
            z += 0.75
    rod((-1.0, 0.8, 11.3), (-1.0, 0.8, 13.0), 0.08, DARK)
    block(2.2, 3.4, 0.2, 1.0, 9.9, 10.6, wall_cols[0])


@model("cityscape")
def cityscape():
    skyline(["#34697a", "#1f4e61", "#5c93a3", "#2c5a6c"], ["#d9f4fa", "#a9dbe8"], False)


@model("cityscape at dusk")
def cityscape_dusk():
    skyline(["#4a2c6d", "#6a3d93", "#35245a", "#8b4a9c"], ["#ffd54f", "#ffd54f", "#ff9e57", "#5d4a80"], True)
    block(-6.2, 6.2, 2.0, 2.3, 0.2, 1.4, "#e86a4a")
    extrude(
        [(3.0 * math.cos(a), 3.0 * math.sin(a)) for a in [math.pi * i / 24 for i in range(25)]],
        0.2,
        "#ff8a2a",
        at=(-3.2, 2.15, 4.0),
    )
    block(-6.2, -0.2, 2.05, 2.28, 1.3, 4.0, "#e86a4a")


@model("construction")
def construction():
    yellow, black = "#ffd21f", "#222427"
    for x in (-1.0, 1.0):
        cyl(0.09, 1.3, (x, 0, 0.65), "#c5c9ce")
        block(x - 0.18, x + 0.18, -0.35, 0.35, 0, 0.1, "#8d9298")
        cyl(0.13, 0.08, (x, 0, 1.34), DARK)
        cyl(0.19, 0.14, (x, 0, 1.52), "#ff8f00", axis="y")
        cyl(0.1, 0.18, (x, 0, 1.52), "#ffe0b2", axis="y")
        rod((x, 0, 1.3), (x, 0, 1.4), 0.04, DARK)
    for z in (1.05, 0.55):
        block(-1.35, 1.35, -0.14, -0.07, z - 0.16, z + 0.16, yellow)
        block(-1.35, 1.35, -0.08, 0.02, z - 0.16, z + 0.16, yellow)
        for i in range(6):
            x = -1.3 + i * 0.47
            extrude(
                [(x, z - 0.16), (x + 0.22, z - 0.16), (x + 0.42, z + 0.16), (x + 0.2, z + 0.16)],
                0.025,
                black,
                at=(0, -0.15, 0),
            )


@model("convenience store")
def store():
    block(-4, 4, -2.5, 2.5, 0, 3.6, "#e8eaec")
    for z, c in [(2.85, "#1ea35a"), (3.2, WHITE), (3.55, "#1e88e5")]:
        block(-4.15, 4.15, -2.7, 2.65, z - 0.17, z + 0.18, c)
    block(-4.1, 4.1, -2.6, 2.6, 3.7, 3.9, "#9aa0a6")
    windows((-2.7, 2.7), (1.45,), -2.52, 2.0, 2.0)
    windows((-0.55, 0.55), (1.2,), -2.54, 0.95, 2.3, "#2e7fb0")
    for x in (-3.3, -2.7, -2.1, 2.1, 2.7, 3.3):
        cyl(0.16, 0.5, (x, -2.8, 0.85), ["#e53935", "#fb8c00", "#43a047"][int(abs(x) * 10) % 3])
    for x in (-2.7, 2.7):
        block(x - 1.0, x + 1.0, -3.1, -2.45, 0, 0.62, "#8d5a3b")
    rod((-2.8, -1, 3.8), (-2.8, -1, 4.6), 0.15, "#6b7076")
    box((2.6, 0.5, 2.0), (-2.6, -1, 5.4), "#f26522", 0.1)
    text("24", 1.6, 0.1, (-2.6, -1.3, 5.4), "#ffffff")


@model("department store")
def department():
    block(-6, 2.5, -3, 3, 0, 9, "#c9a99a")
    block(-6.2, 2.7, -3.2, 3.2, 9, 9.5, "#8d6e63")
    block(2.5, 6.5, -2.6, 2.6, 0, 6.2, "#d7c3b8")
    block(2.5, 6.7, -2.8, 2.8, 6.2, 6.6, "#8d6e63")
    windows((-3.2, -1.9, -0.6), (5.6,), -3, 0.8, 4.6, "#3f6f7d")
    windows((-5.2, 1.6), (4.0, 5.6, 7.2), -3, 0.6, 1.0, "#5d4a45")
    windows((3.5, 4.6, 5.7), (3.2, 4.8), -2.6, 0.7, 0.9, "#5d4a45")
    side_windows((-1.8, 0, 1.8), (4.0, 5.6, 7.2), -6, 0.8, 1.0, "#5d4a45")
    windows((-4.6, -2.9, -0.4, 1.3), (1.1,), -3.02, 1.4, 1.7)
    windows((4.0, 5.5), (1.1,), -2.62, 1.2, 1.7)
    windows((-1.65,), (1.1,), -3.03, 0.9, 2.1, DARK)
    block(-6.1, 2.6, -3.7, -3.0, 2.2, 2.55, "#2f6f7a")
    block(2.6, 6.6, -3.2, -2.6, 2.2, 2.5, "#2f6f7a")
    rod((4.5, -1, 6.5), (4.5, -1, 7.0), 0.15, DARK)
    box((3.0, 0.3, 1.7), (4.5, -1, 7.7), "#f9a825", 0.05)
    tube([(3.4, -1.2, 7.4), (4.1, -1.2, 8.0), (4.9, -1.2, 7.5), (5.6, -1.2, 8.0)], 0.17, "#d32f2f")


@model("derelict house")
def derelict():
    wall, roof, hole = "#b7a18f", "#6d4a3c", "#2a211d"
    block(-3, 3, -2.5, 2.5, 0, 3.6, wall)
    extrude([(-3, 0), (3, 0), (0, 2.4)], 5.0, wall, at=(0, 0, 3.6))
    ang = math.degrees(math.atan2(2.4, 3))
    box((4.3, 5.6, 0.22), (-1.65, 0, 4.9), roof, rot=(0, -ang, 0))
    # right slope: broken into pieces with a hole showing rafters
    box((2.0, 5.6, 0.22), (0.78, 0, 5.6), roof, rot=(0, ang, 0))
    box((2.4, 1.9, 0.22), (2.35, -1.85, 4.35), roof, rot=(0, ang + 6, 0))
    box((2.4, 1.5, 0.22), (2.35, 2.05, 4.35), roof, rot=(0, ang, 0))
    for y in (-0.6, 0.4):
        rod((1.2, y, 5.15), (3.3, y, 3.5), 0.09, "#4e342e")
    block(1.2, 1.9, 0.9, 1.6, 4.4, 6.2, "#8d5a4a")
    for x, z, w, h, _tilt in [(-1.8, 1.9, 1.1, 1.3, 0), (1.8, 1.9, 1.1, 1.3, 0), (0, 4.2, 0.9, 0.9, 0)]:
        box((w, 0.12, h), (x, -2.52, z), hole)
        box((w * 1.35, 0.14, 0.2), (x, -2.6, z + 0.15), "#8d6e4a", rot=(0, 25, 0))
        box((w * 1.3, 0.14, 0.18), (x + 0.05, -2.64, z - 0.2), "#a1825a", rot=(0, -20, 0))
    box((1.2, 0.12, 2.2), (0, -2.52, 1.1), hole)
    box((0.9, 0.15, 2.1), (0.25, -2.65, 1.05), "#6d4c35", rot=(0, 9, 0))
    for pts in [
        [(-2.9, 3.4), (-2.4, 2.9), (-2.65, 2.5), (-2.2, 2.1)],
        [(2.9, 0.2), (2.4, 0.8), (2.7, 1.1), (2.55, 1.5)],
    ]:
        tube([(x, -2.52, z) for x, z in pts], 0.06, hole, 5)
    for x, y, s in [(-2.8, -2.8, 0.45), (-2.2, -2.9, 0.3), (2.7, -2.8, 0.4), (3.1, -2.2, 0.55), (-3.1, -1.5, 0.5)]:
        ball(s, (x, y, 0.2), "#7d8a3e", scale=(1, 1, 0.8), sides=8)


@model("desert")
def desert():
    sand = "#eaa85a"
    disc(5, 3.6, 0.4, (0, 0, 0.2), sand, 40)
    # long rounded dunes with a curving crest, lit on one side and shaded on the other
    n = 14
    for x, y, w, h, d in [(-2.0, 1.0, 2.7, 1.6, 1.3), (1.4, 1.9, 2.4, 1.1, 1.0), (-0.9, -1.7, 2.1, 0.55, 0.9)]:
        rows = []
        for i in range(n + 1):
            u = 2 * i / n - 1
            f = math.cos(u * math.pi / 2) ** 0.8 if abs(u) < 1 else 0.0
            px = x + u * w
            crest = y + 0.55 * d * math.sin(u * math.pi)
            top = 0.38 + h * f
            rows.append(
                [
                    (px, y - d * f, 0.35),
                    (px, (y - d * f + crest) / 2, 0.38 + h * f * 0.4),
                    (px, crest, top),
                    (px, (y + d * f + crest) / 2, 0.38 + h * f * 0.7),
                    (px, y + d * f, 0.35),
                ]
            )
        v = [p for row in rows for p in row]
        for lane, colour in [(0, "#f3bb6c"), (1, "#f3bb6c"), (2, "#cf7a34"), (3, "#cf7a34")]:
            mesh(v, [(i * 5 + lane, i * 5 + 5 + lane, i * 5 + 6 + lane, i * 5 + 1 + lane) for i in range(n)], colour)
    green = "#3f9b45"
    for x, y, k in [(1.9, -0.7, 1.25), (-3.6, -0.6, 0.65)]:

        def P(dx, z, x=x, y=y, k=k):
            return (x + dx * k, y, 0.3 + z * k)

        tube([P(0, 0), P(0, 3.0), P(0, 3.25)], [0.36 * k, 0.36 * k, 0.18 * k], green, 10)
        tube([P(0, 1.2), P(-0.85, 1.2), P(-0.85, 1.7), P(-0.85, 2.3)], [0.24 * k] * 3 + [0.16 * k], green)
        tube([P(0, 1.7), P(0.8, 1.7), P(0.8, 2.1), P(0.8, 2.7)], [0.22 * k] * 3 + [0.14 * k], green)


@model("desert island")
def island():
    disc(3.6, 3.0, 0.3, (0, 0, 0.15), "#1e90e0", 40)
    disc(2.7, 2.2, 0.08, (0, 0, 0.32), "#8fdcf5", 40)
    ball(2.0, (0, 0, 0.3), "#f4cd84", scale=(1, 0.8, 0.35), sides=24)
    pts = [(0.2, 0, 0.8), (0.55, 0, 1.8), (0.6, 0, 2.7), (0.35, 0, 3.5), (0.05, 0, 4.0)]
    tube(pts, [0.27, 0.23, 0.2, 0.17, 0.15], "#a9702f")
    for p, r in zip(pts[1:4], (0.25, 0.22, 0.19), strict=False):
        torus(r - 0.04, 0.05, p, "#7a4e1e", sides=10)
    top = (0.05, 0, 4.0)
    for k in range(7):
        a = 2 * math.pi * k / 7 + 0.3
        c, s = math.cos(a), math.sin(a)
        v = []
        prof = [(0, 0, 0.05), (0.5, 0.45, 0.3), (1.1, 0.45, 0.4), (1.7, 0.05, 0.3), (2.1, -0.6, 0.02)]
        for d, z, w in prof:
            for side, dz in ((-w, -0.1), (0, 0.05), (w, -0.1)):
                v.append((top[0] + c * d - s * side, top[1] + s * d + c * side, top[2] + z + dz))
        f = []
        for i in range(len(prof) - 1):
            for j in range(2):
                q = i * 3 + j
                f.append((q, q + 3, q + 4, q + 1))
        mesh(v, f, "#4f9e2f" if k % 2 else "#72b83a")
    for dx, dy in [(-0.2, -0.1), (0.15, -0.2), (0.05, 0.2)]:
        ball(0.18, (top[0] + dx, top[1] + dy, 3.85), "#6d3f1c", sides=8)
    ball(0.25, (-1.1, -0.6, 0.72), "#a8a29a", scale=(1, 1, 0.6), sides=8)


def chimney(x, y, h):
    z, i = 0, 0
    while z < h:
        cyl(0.6 - 0.02 * i, 0.9, (x, y, z + 0.45), WHITE if i % 2 and z > h - 3.8 else "#c8233a", r2=0.58 - 0.02 * i)
        z += 0.9
        i += 1
    cyl(0.6, 0.2, (x, y, z), "#8b1a28")
    for dx, dz, r in [(0.0, 0.45, 0.42), (-0.4, 0.95, 0.52), (-1.0, 1.35, 0.62)]:
        ball(r, (x + dx, y, z + dz), "#e6e9ec", sides=10)


@model("factory")
def factory():
    block(-6, 1.5, -3, 3, 0, 4, "#e0442f")
    for x in (-6, -3.5, -1):
        extrude([(0, 0), (2.5, 0), (0, 1.2)], 6, "#b02a22", at=(x, 0, 4))
    chimney(-4.5, 1.6, 8.0)
    chimney(-1.6, 1.6, 8.6)
    block(1.5, 6, -3.2, 3.2, 0, 7.6, "#9aa0a6")
    block(1.4, 6.1, -3.3, 3.3, 7.6, 8.0, "#6b7076")
    windows((2.8, 4.7), (6.2, 4.6), -3.2, 1.3, 1.2, "#c4e4ee")
    windows((3.7,), (1.2,), -3.22, 2.2, 2.4, "#4a5058")
    windows((-4.8, -3.0, -1.2), (2.4,), -3, 1.0, 1.0, "#ffd27a")
    door(0.4, -3.02, 1.1, 1.8, "#5a2019")


@model("ferris wheel")
def ferris():
    R, cz, silver = 6.0, 8.0, "#cfd4da"
    for y in (-0.5, 0.5):
        torus(R, 0.13, (0, y, cz), silver, axis="y", sides=48)
        torus(R * 0.55, 0.08, (0, y, cz), silver, axis="y", sides=32)
        for k in range(16):
            a = 2 * math.pi * k / 16
            rod((0, y, cz), (R * math.cos(a), y, cz + R * math.sin(a)), 0.06, silver, 6)
    cyl(0.7, 1.5, (0, 0, cz), "#7e57c2", axis="y")
    cols = ["#e53935", "#fb8c00", "#fdd835", "#43a047", "#1e88e5", "#8e44ad", "#ec5f98", "#00acc1"]
    for k in range(8):
        a = 2 * math.pi * k / 8 + math.pi / 8
        x, z = R * math.cos(a), cz + R * math.sin(a)
        rod((x, -0.55, z), (x, 0.55, z), 0.08, DARK, 6)
        rod((x, 0, z), (x, 0, z - 0.45), 0.07, DARK, 6)
        box((1.3, 0.85, 0.7), (x, 0, z - 1.0), cols[k], 0.15)
        cyl(0.85, 0.3, (x, 0, z - 0.5), cols[k], r2=0.15, sides=12)
    for y in (-1.0, 1.0):
        for s in (-1, 1):
            rod((s * 3.2, y, 0.2), (0, y, cz), 0.22, "#8e6fd8", 8)
        rod((-1.8, y, 3.6), (1.8, y, 3.6), 0.14, "#8e6fd8")
    rod((0, -1.05, cz), (0, 1.05, cz), 0.25, "#5e35b1")
    block(-4.2, 4.2, -1.6, 1.6, 0, 0.4, "#5e35b1")


@model("flag")
def flag():
    rod((-0.95, 0, 0), (-0.95, 0, 2.5), 0.035, "#5d6066")
    ball(0.07, (-0.95, 0, 2.53), "#e8b931", sides=10)
    cyl(0.25, 0.1, (-0.95, 0, 0.05), "#8d9298")
    n = 24
    for c, z0, z1 in [("#f2545b", 2.1, 2.42), ("#ffffff", 1.78, 2.1), ("#55aaf5", 1.46, 1.78)]:
        xs = [-0.93 + 1.9 * i / n for i in range(n + 1)]

        def wave(x):
            return 0.09 * math.sin((x + 0.93) * 4.6)

        for i in range(n):
            a, b = xs[i], xs[i + 1]
            v = []
            for y in (-0.012, 0.012):
                v += [
                    (a, y + wave(a) * 0.9, z0 + wave(a) * 0.5),
                    (b, y + wave(b) * 0.9, z0 + wave(b) * 0.5),
                    (b, y + wave(b) * 0.9, z1 + wave(b) * 0.5),
                    (a, y + wave(a) * 0.9, z1 + wave(a) * 0.5),
                ]
            mesh(v, [(0, 1, 2, 3), (5, 4, 7, 6), (0, 4, 5, 1), (3, 2, 6, 7), (1, 5, 6, 2), (4, 0, 3, 7)], c)


@model("fountain")
def fountain():
    stone, water, foam = "#d8d2cb", "#4fbdee", "#bfeaff"
    lathe(
        [(0, 0), (1.9, 0), (2.4, 0.5), (2.5, 0.55), (2.45, 0.68), (2.22, 0.65), (2.05, 0.35), (0, 0.35)],
        stone,
        sides=32,
    )
    cyl(2.12, 0.14, (0, 0, 0.45), water, sides=32)
    lathe(
        [
            (0, 0.3),
            (0.45, 0.3),
            (0.22, 0.8),
            (0.2, 1.35),
            (0.4, 1.5),
            (1.1, 1.75),
            (1.12, 1.87),
            (0.98, 1.87),
            (0, 1.72),
        ],
        stone,
        sides=24,
    )
    cyl(1.0, 0.06, (0, 0, 1.82), water, sides=24)
    # a plume that bursts into the top bowl, which spills over in sheets into the pool
    tube([(0, 0, 1.8), (0, 0, 2.7), (0, 0, 3.55)], [0.24, 0.15, 0.13], foam, 10)
    ball(0.26, (0, 0, 3.6), foam, sides=12)
    for k in range(8):
        a = 2 * math.pi * k / 8
        c, s = math.cos(a), math.sin(a)

        def P(d, z, c=c, s=s):
            return (c * d, s * d, z)

        tube(
            [P(0, 3.5), P(0.35, 3.92), P(0.72, 3.85), P(1.0, 3.45), P(1.15, 2.95)],
            [0.12, 0.12, 0.11, 0.08, 0.025],
            foam if k % 2 else water,
            6,
        )
        ball(0.085, P(1.15, 2.92), foam, scale=(1, 1, 1.4), sides=8)
    for k in range(14):
        a = 2 * math.pi * (k + 0.5) / 14
        c, s = math.cos(a), math.sin(a)

        def P(d, z, c=c, s=s):
            return (c * d, s * d, z)

        tube(
            [P(1.0, 1.86), P(1.2, 1.82), P(1.34, 1.4), P(1.38, 0.48)],
            [0.1, 0.11, 0.09, 0.13],
            water if k % 2 else foam,
            6,
        )


@model("fuel pump")
def pump():
    red, black = "#f44336", "#33363b"
    block(-0.55, 0.55, -0.4, 0.4, 0, 0.12, "#8d9298")
    box((0.85, 0.55, 1.7), (0, 0, 0.95), red, 0.08)
    box((0.62, 0.06, 0.42), (0, -0.28, 1.45), "#e8f1f4", 0.02)
    for i in range(2):
        box((0.42, 0.03, 0.06), (0, -0.32, 1.54 - i * 0.16), DARK)
    cyl(0.2, 0.05, (0, -0.28, 0.72), WHITE, axis="y", sides=24)
    extrude(
        [(0.085 * math.cos(a), 0.085 * math.sin(a)) for a in [math.radians(150 + i * 20) for i in range(13)]]
        + [(0, 0.17)],
        0.03,
        "#111111",
        at=(0, -0.31, 0.7),
    )
    box((0.95, 0.62, 0.14), (0, 0, 1.85), "#c62828", 0.04)
    tube(
        [
            (0.4, 0, 0.55),
            (0.62, -0.02, 0.35),
            (0.8, -0.03, 0.5),
            (0.78, -0.03, 0.9),
            (0.66, -0.03, 1.15),
            (0.66, -0.03, 1.35),
        ],
        0.04,
        black,
    )
    box((0.15, 0.12, 0.3), (0.66, -0.03, 1.45), red, 0.03)
    tube([(0.66, -0.03, 1.55), (0.68, -0.03, 1.7), (0.83, -0.03, 1.8), (0.93, -0.03, 1.68)], 0.035, "#aab0b6")
    block(0.4, 0.64, -0.08, 0.03, 1.33, 1.42, black)


@model("headstone")
def headstone():
    g, dark = "#a8abae", "#5e6266"
    block(-0.55, 0.55, -0.22, 0.22, 0, 0.13, "#8c8f92", 0.015)
    block(-0.46, 0.46, -0.16, 0.16, 0.12, 0.27, "#b4b7ba", 0.015)
    extrude(
        [(-0.38, 0), (0.38, 0)]
        + [(0.38 * math.cos(a), 0.78 + 0.3 * math.sin(a)) for a in [math.pi * i / 16 for i in range(17)]],
        0.18,
        g,
        at=(0, 0, 0.26),
        bevel=0.02,
    )
    for z, w in [(0.95, 0.4), (0.82, 0.5), (0.69, 0.34)]:
        box((w, 0.02, 0.045), (0, -0.095, z), dark)


@model("hindu temple")
def hindu():
    a, b, c = "#d9581f", "#f08a3c", "#a63d18"
    block(-4, 4, -3.5, 3.5, 0, 0.6, c)
    block(-3, 3, -2.6, 3, 0.6, 3.6, a)
    block(-3.3, 3.3, -2.9, 3.3, 3.6, 4.0, b)
    z, w = 4.0, 5.6
    for i in range(7):
        block(-w / 2, w / 2, 0.2 - w / 2, 0.2 + w / 2, z, z + 0.55, a if i % 2 else b)
        block(-w / 2 - 0.15, w / 2 + 0.15, 0.05 - w / 2, 0.35 + w / 2, z + 0.55, z + 0.75, c)
        for x in (-w * 0.32, 0, w * 0.32):
            ball(w * 0.075, (x, 0.2 - w / 2, z + 0.3), "#f7c04a", scale=(1, 0.6, 1.4), sides=8)
        z += 0.75
        w *= 0.83
    lathe([(0, 0), (0.7, 0), (1.0, 0.35), (0.8, 0.7), (0.25, 0.9), (0, 0.9)], a, at=(0, 0.2, z))
    lathe([(0, 0), (0.25, 0), (0.4, 0.25), (0.12, 0.5), (0.22, 0.65), (0, 1.3)], "#f2b632", at=(0, 0.2, z + 0.85))
    # entrance porch
    block(-1.5, 1.5, -3.5, -2.5, 0.6, 2.9, b)
    hip(3.5, 1.6, 1.2, (0, -3.0, 2.9), c, 0.3)
    block(-0.6, 0.6, -3.55, -3.4, 0.6, 2.4, "#4e2a1a")
    for x in (-1.2, -0.85, 0.85, 1.2, -2.6, -2.0, 2.0, 2.6):
        y = -3.55 if abs(x) < 1.5 else -2.65
        cyl(0.13, 2.2, (x, y, 1.75), "#f7c04a", sides=8)
    for i in range(3):
        block(-1.0 - i * 0.1, 1.0 + i * 0.1, -4.4 + i * 0.3, -3.4, i * 0.2, (i + 1) * 0.2, "#c9772e")


def red_cross(x, y, z, s):
    box((s * 0.34, 0.16, s), (x, y, z), "#d8142f")
    box((s, 0.16, s * 0.34), (x, y, z), "#d8142f")


@model("hospital")
def hospital():
    _W, _D = 14, 6
    block(-7, 7, -3, 3, 0, 8, "#c3d6dd")
    block(-7.2, 7.2, -3.2, 3.2, 8, 8.4, "#6e9fae")
    block(-2.6, 2.6, -3.5, 1, 0, 10, "#f4f7f8")
    block(-2.8, 2.8, -3.7, 1.2, 10, 10.4, "#6e9fae")
    for x in (-6, -4.4, 3.4, 5.0):
        windows((x + 0.3,), (2.0, 4.2, 6.4), -3, 0.95, 1.3, "#47606e")
    side_windows((-1.6, 1.0), (2.0, 4.2, 6.4), -7, 1.1, 1.3, "#47606e")
    side_windows((-1.6, 1.0), (2.0, 4.2, 6.4), 7, 1.1, 1.3, "#47606e")
    box((3.0, 0.2, 3.0), (0, -3.55, 8.3), WHITE)
    red_cross(0, -3.68, 8.3, 2.5)
    windows((-1.3, 1.3), (4.2, 5.8), -3.5, 1.7, 0.8, "#47606e")
    block(-2.8, 2.8, -4.6, -3.4, 2.7, 3.1, "#6e9fae")
    for x in (-2.4, 2.4):
        rod((x, -4.4, 0), (x, -4.4, 2.8), 0.14, WHITE)
    windows((-0.75, 0.75), (1.2,), -3.52, 1.3, 2.4)
    block(-7.3, 7.3, -4.7, -3, -0.2, 0.05, "#8a9aa0")


@model("hot springs")
def hot_springs():
    water = "#4fc3d9"
    disc(1.9, 1.5, 0.25, (0, 0, 0.125), water, 36)
    random.seed(5)
    for k in range(22):
        a = 2 * math.pi * k / 22
        ball(
            0.33,
            (1.95 * math.cos(a), 1.55 * math.sin(a), 0.2),
            ["#8f8a83", "#a9a39a", "#77726c"][k % 3],
            scale=(random.uniform(0.9, 1.2), random.uniform(0.9, 1.2), random.uniform(0.7, 1.0)),
            sides=8,
        )
    # three rising steam wisps, the hot-spring sign
    for x, h in [(-0.8, 1.7), (0, 2.2), (0.8, 1.7)]:
        pts, rs = [], []
        for i in range(13):
            t = i / 12
            pts.append((x + 0.24 * math.sin(t * 2 * math.pi), 0.1, 0.15 + h * t))
            rs.append(0.06 + 0.13 * math.sin(math.pi * min(0.95, max(0.08, t))))
        tube(pts, rs, "#ef5350", 10)


@model("hotel")
def hotel():
    wall, trim = "#e8c9a0", "#b98f7a"
    block(-5, 5, -2.5, 2.5, 0, 11, wall)
    for x in (-4.2, 4.2):
        block(x - 1.2, x + 1.2, -2.9, 2.7, 0, 11.4, "#f6e1bf")
        block(x - 1.35, x + 1.35, -3.05, 2.85, 11.4, 11.8, trim)
    block(-5, 5, -2.7, 2.7, 11, 11.4, trim)
    extrude(
        [(2.6 * math.cos(a), 1.8 * math.sin(a)) for a in [math.pi * i / 16 for i in range(17)]],
        0.8,
        "#f6e1bf",
        at=(0, -2.2, 11.3),
    )
    zs = (3.9, 5.6, 7.3, 9.0)
    for x in (-4.7, -3.7, 3.7, 4.7):
        windows((x,), zs, -2.9, 0.55, 1.0, "#3f8fb5")
    for x in (-2.4, 2.4):
        windows((x,), zs, -2.5, 0.8, 1.0, "#3f8fb5")
    side_windows((-1.4, 0, 1.4), zs, -5.4, 0.7, 1.0, "#3f8fb5")
    side_windows((-1.4, 0, 1.4), zs, 5.4, 0.7, 1.0, "#3f8fb5")
    red = "#e53935"
    box((3.4, 0.2, 5.0), (0, -2.55, 7.0), WHITE)
    for x in (-1.0, 1.0):
        box((0.75, 0.25, 4.2), (x, -2.7, 7.0), red)
    box((1.6, 0.25, 0.8), (0, -2.7, 7.0), red)
    block(-3.0, 3.0, -4.0, -2.4, 2.5, 3.1, red)
    for x in (-2.7, 2.7):
        rod((x, -3.8, 0), (x, -3.8, 2.6), 0.13, trim)
    windows((-0.65, 0.65), (1.15,), -2.52, 1.2, 2.3, "#4fb3e8")
    windows((-4.2, 4.2), (1.3,), -2.92, 1.6, 1.8, "#3f8fb5")


def cottage(x, y, s=1.0, wall="#f7ecd9", roof="#e8622c", chim=True, z=0.0):
    block(x - 3 * s, x + 3 * s, y - 2.5 * s, y + 2.5 * s, z, z + 3.4 * s, wall)
    gable(6 * s, 5 * s, 2.7 * s, (x, y, z + 3.4 * s), roof, wall)
    if chim:
        block(x - 2.2 * s, x - 1.4 * s, y + 0.4 * s, y + 1.2 * s, z + 3.4 * s, z + 6.0 * s, "#a85a32")
    door(x, y - 2.52 * s, 1.2 * s, 2.3 * s, "#c46a35", z)
    for dx in (-1.9, 1.9):
        box((1.3 * s, 0.14 * s, 1.3 * s), (x + dx * s, y - 2.5 * s, z + 1.9 * s), WHITE)
        for px in (-0.29, 0.29):
            box((0.45 * s, 0.14 * s, 1.0 * s), (x + (dx + px) * s, y - 2.55 * s, z + 1.9 * s), GLASS)
    cyl(0.45 * s, 0.14 * s, (x, y - 2.5 * s, z + 4.4 * s), GLASS, axis="y")
    for side in (-3, 3):
        box((0.12, 1.2 * s, 1.2 * s), (x + side * s, y, z + 1.9 * s), GLASS)


@model("house")
def house():
    cottage(0, 0)
    block(-1.0, 1.0, -3.3, -2.4, 0, 0.2, "#9aa0a6")


@model("house with garden")
def house_garden():
    disc(6, 5, 0.3, (0, 0, 0.15), "#8bc34a", 36)
    cottage(0.7, 0.5, 0.85, z=0.25)
    tree(-3.6, 1.4, 6.8, "#b4cc1f", 0.2)
    block(0.1, 1.3, -4.7, -1.6, 0.25, 0.34, "#cfc3b0")
    random.seed(2)
    for x in (-3.4, -2.6, -1.8, -1.0, 2.4, 3.2, 4.0):
        ball(0.5, (x, -2.6, 0.55), "#5a8f2f", sides=8)
        for dx in (-0.2, 0.22):
            ball(0.14, (x + dx, -3.05, 0.75 + dx * 0.4), random.choice(["#ffd21f", "#ef5da8", "#ffffff"]), sides=8)


@model("houses")
def houses():
    cottage(-4.2, 4.0, 0.9, "#f2e2d2", "#d9652f")
    cottage(3.8, 4.6, 0.8, "#f7ecd9", "#b5542f")
    cottage(0.2, -1.8, 1.0, "#efdfd6", "#8d4f3a", False)
    block(-7.2, 6.4, -4.6, 6.8, -0.15, 0.05, "#a8c686")


@model("hut")
def hut():
    # round mud walls, a tall pointed straw roof, a big open doorway and a window
    cyl(2.0, 2.4, (0, 0, 1.2), "#c9784a", sides=24)
    cyl(2.08, 0.25, (0, 0, 0.12), "#9c5530", sides=24)
    straw, dark = "#e0b04c", "#b9852f"
    lathe([(0, 2.3), (2.75, 2.2), (1.7, 3.5), (0.7, 4.6), (0.12, 5.2), (0, 5.25)], straw, sides=32)
    for k in range(40):
        a = 2 * math.pi * k / 40
        c, s = math.cos(a), math.sin(a)
        rod((2.6 * c, 2.6 * s, 2.35), (2.85 * c, 2.85 * s, 1.95 + 0.14 * (k % 2)), 0.1, dark if k % 2 else straw, 5)
        rod((2.7 * c, 2.7 * s, 2.3), (0.12 * c, 0.12 * s, 5.2), 0.035, dark, 4)
    tube([(0, 0, 5.1), (0, 0, 5.65)], [0.16, 0.05], dark, 6)
    block(-0.65, 0.65, -2.1, -1.7, 0, 1.55, "#3a2018")
    cyl(0.65, 0.4, (0, -1.9, 1.55), "#3a2018", axis="y", sides=24)
    a = math.radians(-35)
    at = (2.0 * math.cos(a), 2.0 * math.sin(a), 1.35)
    cyl(0.34, 0.12, at, "#3a2018", axis="x", rot=(0, 0, -35))
    torus(0.36, 0.07, (2.06 * math.cos(a), 2.06 * math.sin(a), 1.35), "#8a5a34", axis="x", rot=(0, 0, -35))


def eaves(w, d, h, z, c="#37576b", y=0.0):
    hip(w, d, h, (0, y, z), c, 0.55)
    block(-w / 2, w / 2, y - d / 2, y + d / 2, z - 0.12, z + 0.02, "#26414f")
    for sx in (-1, 1):
        for sy in (-1, 1):
            tube(
                [(sx * w * 0.42, y + sy * d * 0.42, z + 0.12), (sx * w * 0.54, y + sy * d * 0.54, z + 0.35)],
                [0.16, 0.05],
                c,
                6,
            )


@model("japanese castle")
def castle():
    hip(12, 9, 3.2, (0, 0, 0), "#9b948c", 0.8)
    random.seed(8)
    for row in range(5):
        z = 0.35 + row * 0.6
        t = 1 - 0.2 * z / 3.2
        x = -5.6 * t + (row % 2) * 0.4
        while x < 5.6 * t:
            ball(
                0.38,
                (x, -4.5 * t, z),
                random.choice(["#b9b2a8", "#7d776f", "#cfc8bd"]),
                scale=(1.1, 0.35, 0.75),
                sides=8,
            )
            x += 0.85
    z = 3.2
    for w, d, h in [(8.4, 6.2, 2.0), (6.2, 4.8, 1.8), (4.2, 3.4, 1.7)]:
        block(-w / 2, w / 2, -d / 2, d / 2, z, z + h, "#f4f4f0")
        n = int(w // 1.3)
        windows([-w / 2 + (i + 0.5) * w / n for i in range(n)], (z + h * 0.45,), -d / 2, 0.45, 0.6, DARK)
        z += h
        eaves(w + 2.0, d + 1.8, 1.0, z)
        z += 0.7
    hip(3.4, 2.8, 1.5, (0, 0, z + 0.2), "#37576b", 0.1)
    gable(2.2, 0.3, 0.9, (0, -2.6, 6.2), "#37576b", "#f4f4f0")
    for s in (-1, 1):
        tube([(s * 0.3, 0, z + 1.6), (s * 0.7, 0, z + 1.85), (s * 0.55, 0, z + 2.4)], [0.2, 0.17, 0.06], "#f2b632")
    block(-0.5, 0.5, -0.15, 0.15, z + 1.5, z + 1.75, "#26414f")


def postal_mark(x, y, z, s, c):
    box((s, 0.12, s * 0.16), (x, y, z + s * 0.42), c)
    box((s, 0.12, s * 0.16), (x, y, z + s * 0.12), c)
    box((s * 0.18, 0.12, s * 0.62), (x, y, z - s * 0.2), c)


@model("japanese post office")
def jp_post():
    red = "#ec2f0c"
    block(-3, 6, -2.5, 2.5, 0, 5.4, "#eceff1")
    block(-3.1, 6.1, -2.6, 2.6, 5.4, 5.8, "#6b7076")
    windows((-1.8, -0.2, 1.4, 3.0, 4.6), (4.3,), -2.5, 1.2, 1.3, "#5ba9bb")
    block(-3.2, 6.2, -3.3, -2.4, 2.8, 3.4, "#ff5a1f")
    windows((-1.6, 0.4, 4.2), (1.4,), -2.52, 1.6, 2.2, "#465a66")
    windows((2.3,), (1.4,), -2.54, 1.3, 2.4, "#5ba9bb")
    block(-5.6, -3.4, -2.8, -2.0, 0, 8.0, WHITE)
    block(-5.62, -3.38, -2.82, -1.98, 0, 2.6, red)
    postal_mark(-4.5, -2.85, 5.6, 1.7, red)
    block(-5.62, -3.38, -2.82, -1.98, 7.4, 8.02, red)
    # pillar post box
    box((0.9, 0.7, 1.5), (4.3, -3.6, 1.15), red, 0.15)
    rod((4.3, -3.6, 0), (4.3, -3.6, 0.5), 0.16, DARK)
    box((0.55, 0.08, 0.1), (4.3, -3.97, 1.55), DARK)
    postal_mark(4.3, -3.97, 1.0, 0.45, WHITE)
    block(-5.8, 6.3, -4.2, 2.7, -0.2, 0.03, "#8d9298")


@model("kaaba")
def kaaba():
    disc(11, 10, 0.3, (0, 0, 0.15), "#e6e1d8", 48)
    block(-5.3, 5.3, -4.8, 4.8, 0.2, 0.8, "#cfc8bc")
    block(-5, 5, -4.5, 4.5, 0.7, 11, "#2b2d31")
    block(-5.06, 5.06, -4.56, 4.56, 7.6, 9.1, "#f0a81e")
    block(-5.09, 5.09, -4.59, 4.59, 7.75, 7.9, "#7a5410")
    block(-5.09, 5.09, -4.59, 4.59, 8.8, 8.95, "#7a5410")
    for i in range(9):
        x = -4.2 + i * 1.05
        for y in (-4.6, 4.6):
            box((0.7, 0.06, 0.45), (x, y, 8.35), "#fbd56b", 0.02)
        if i < 8:
            for sx in (-5.1, 5.1):
                box((0.06, 0.7, 0.45), (sx, -3.7 + i * 1.05, 8.35), "#fbd56b", 0.02)
        box((0.4, 0.08, 0.6), (x, -4.55, 6.6), "#c99418")
    block(0.9, 3.0, -4.62, -4.45, 1.6, 5.4, "#f0a81e")
    block(1.15, 2.75, -4.68, -4.55, 1.8, 5.1, "#8a6212")
    block(1.9, 2.0, -4.72, -4.6, 1.8, 5.1, "#fbd56b")


@model("lighthouse")
def lighthouse():
    ball(3.0, (0, 0, 0), "#7d7a76", scale=(1, 0.9, 0.3), sides=12)
    cols = ["#e53935", WHITE, "#e53935", WHITE, "#e53935"]
    z, r = 0.6, 1.6
    for c in cols:
        cyl(r, 1.6, (0, 0, z + 0.8), c, r2=r - 0.14, sides=24)
        z += 1.6
        r -= 0.14
    block(-0.35, 0.35, -1.68, -1.3, 0.7, 1.9, DARK)
    windows((0,), (4.6,), -1.26, 0.35, 0.55, DARK)
    windows((0,), (7.4,), -1.03, 0.35, 0.55, DARK)
    cyl(1.35, 0.25, (0, 0, z + 0.1), DARK, sides=24)
    cyl(0.7, 1.1, (0, 0, z + 0.75), "#ffe45c", sides=16)
    for k in range(8):
        a = 2 * math.pi * k / 8
        rod(
            (0.72 * math.cos(a), 0.72 * math.sin(a), z + 0.2),
            (0.72 * math.cos(a), 0.72 * math.sin(a), z + 1.35),
            0.06,
            DARK,
            6,
        )
        rod(
            (1.25 * math.cos(a), 1.25 * math.sin(a), z + 0.15),
            (1.25 * math.cos(a), 1.25 * math.sin(a), z + 0.75),
            0.05,
            DARK,
            6,
        )
    torus(1.25, 0.06, (0, 0, z + 0.75), DARK)
    cyl(0.95, 0.9, (0, 0, z + 1.75), "#c62828", r2=0.05)
    ball(0.18, (0, 0, z + 2.25), DARK, sides=8)
    mesh(
        [(0.7, 0, z + 0.75), (3.8, -0.6, z + 0.1), (3.8, 0.6, z + 0.1), (3.8, 0.6, z + 1.4), (3.8, -0.6, z + 1.4)],
        [(0, 1, 2), (0, 2, 3), (0, 3, 4), (0, 4, 1), (1, 4, 3, 2)],
        "#fff6b8",
    )


def heart(s):
    return [
        (
            s * 16 * math.sin(t) ** 3 / 16,
            s * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)) / 16,
        )
        for t in [2 * math.pi * i / 32 for i in range(32)]
    ]


@model("love hotel")
def love_hotel():
    pink, deep = "#ff8fc8", "#e0338a"
    block(-5, 5, -2.5, 2.5, 0, 9, pink)
    for x in (-4.2, 4.2):
        block(x - 1.2, x + 1.2, -2.9, 2.7, 0, 9.6, "#f66ab0")
        block(x - 1.35, x + 1.35, -3.05, 2.85, 9.6, 10.0, deep)
        windows((x - 0.5, x + 0.5), (3.9, 5.6, 7.3), -2.9, 0.5, 1.0, "#7b3f8f")
        windows((x,), (1.3,), -2.92, 1.4, 1.7, "#7b3f8f")
    block(-5, 5, -2.7, 2.7, 9, 9.45, deep)
    extrude(
        [(3 * math.cos(a), 2.0 * math.sin(a)) for a in [math.pi * i / 16 for i in range(17)]],
        0.9,
        "#ffb6dc",
        at=(0, -2.1, 9.3),
    )
    extrude(heart(2.0), 0.4, "#ffffff", at=(0, -2.6, 6.6))
    extrude(heart(1.65), 0.3, "#e8005f", at=(0, -2.9, 6.6))
    extrude(heart(0.7), 0.3, "#e8005f", at=(0, -2.5, 10.1))
    block(-3.0, 3.0, -3.9, -2.4, 2.8, 3.4, "#b0207a")
    for x in (-2.6, 2.6):
        rod((x, -3.7, 0), (x, -3.7, 2.9), 0.14, deep)
    windows((-0.65, 0.65), (1.2,), -2.52, 1.15, 2.4, "#8e24aa")
    side_windows((-1.2, 1.2), (3.9, 5.6, 7.3), -5.4, 0.8, 1.0, "#7b3f8f")
    side_windows((-1.2, 1.2), (3.9, 5.6, 7.3), 5.4, 0.8, 1.0, "#7b3f8f")


# ---- maps and globes: rough coastlines as (longitude, latitude)
def poly(s):
    return [tuple(map(float, p.split(","))) for p in s.split()]


LAND = [
    # north america
    poly(
        "-168,66 -156,71 -128,70 -95,72 -80,73 -62,60 -55,52 -66,44 -76,35 -81,25 -84,30 -97,27 -97,21 -87,21 -83,10 -78,8 "
        "-86,12 -105,20 -115,30 -124,40 -125,49 -135,58 -150,61 -165,54 -162,60"
    ),
    poly("-112,30 -96,28 -88,21 -81,11 -74,11 -76,4 -86,7 -95,13 -107,19"),
    # south america
    poly("-80,9 -62,11 -50,0 -35,-6 -39,-18 -48,-27 -58,-36 -65,-42 -69,-55 -75,-50 -71,-30 -70,-18 -81,-5 -77,7"),
    # greenland
    poly("-55,60 -42,61 -20,72 -20,82 -45,83 -68,78 -55,70"),
    # africa
    poly("-17,15 -16,28 -6,36 10,37 20,32 32,31 43,12 51,12 40,-4 40,-16 33,-28 20,-35 12,-18 9,-1 9,4 -8,4"),
    # europe + asia
    poly(
        "-10,36 -9,44 -2,44 -4,48 8,55 5,61 15,69 28,71 45,68 70,73 100,77 140,73 170,70 180,65 163,60 156,51 143,59 "
        "135,55 141,47 129,35 122,40 122,30 108,21 109,12 104,9 100,13 104,1 98,8 94,18 87,22 80,13 77,8 72,20 67,25 57,25 "
        "59,22 52,16 43,12 35,28 36,36 27,37 23,37 19,42 13,45 18,40 12,42 4,43 -5,36"
    ),
    poly("-5,50 1,51 -1,55 -3,58 -6,58 -3,53"),
    poly("130,31 135,34 141,36 142,45 140,41 136,37"),
    # australia and islands
    poly("114,-22 122,-17 131,-12 137,-12 136,-17 142,-11 146,-19 153,-27 150,-37 141,-39 131,-31 115,-34"),
    poly("95,5 106,-6 103,-1"),
    poly("109,1 117,7 119,1 116,-4 110,-3"),
    poly("131,-1 141,-3 150,-10 141,-9 135,-4"),
    poly("105,-6 115,-8 114,-9 105,-8"),
    poly("172,-34 178,-38 174,-42 167,-46 171,-42 175,-39"),
    poly("43,-13 50,-15 47,-25 44,-22"),
    # antarctica
    poly("-180,-90 -180,-74 -90,-72 -60,-64 -40,-78 0,-70 90,-66 180,-74 180,-90"),
]


def is_land(lon, lat):
    for p in LAND:
        inside = False
        for (x0, y0), (x1, y1) in zip(p, p[1:] + p[:1], strict=False):
            if (y0 > lat) != (y1 > lat) and lon < x0 + (lat - y0) * (x1 - x0) / (y1 - y0):
                inside = not inside
        if inside:
            return True
    return False


def land_colour(lon, lat):
    if lat < -62 or (lat > 72 and -70 < lon < -15):
        return "#f2f6f8"
    if (
        ((lon - 8) / 27) ** 2 + ((lat - 22) / 9) ** 2 < 1
        or ((lon - 47) / 11) ** 2 + ((lat - 23) / 9) ** 2 < 1
        or ((lon - 133) / 13) ** 2 + ((lat + 25) / 7) ** 2 < 1
    ):
        return "#d9cc7e"
    return "#69c767"


def stand(cz, r):
    wood = "#8d5a3b"
    cyl(r * 0.55, r * 0.12, (0, 0, r * 0.06), wood, sides=24, bevel=r * 0.03)
    cyl(r * 0.1, cz - r, (0, 0, (cz - r) / 2 + r * 0.08), wood)
    ball(r * 0.14, (0, 0, cz - r), "#d4a63a", sides=10)


def globe(lon0, lat0=8):
    R, cz = 0.2, 0.3
    nu, nv = 80, 40
    groups = {}
    la0 = math.radians(lat0)

    def point(i, j):
        lon = -180 + 360 * i / nu
        lat = -90 + 180 * j / nv
        a, b = math.radians(lon - lon0), math.radians(lat)
        x, y, z = math.cos(b) * math.sin(a), -math.cos(b) * math.cos(a), math.sin(b)
        # tip the pole towards the viewer
        y, z = y * math.cos(la0) + z * math.sin(la0), -y * math.sin(la0) + z * math.cos(la0)
        return (R * x, R * y, cz + R * z)

    for j in range(nv):
        for i in range(nu):
            lon, lat = -180 + 360 * (i + 0.5) / nu, -90 + 180 * (j + 0.5) / nv
            c = land_colour(lon, lat) if is_land(lon, lat) else "#1e7be8"
            cell = [point(i, j), point(i + 1, j), point(i + 1, j + 1), point(i, j + 1)]
            if j == 0:
                cell = [cell[0], cell[2], cell[3]]
            if j == nv - 1:
                cell = [cell[0], cell[1], cell[2]]
            groups.setdefault(c, []).append(cell)
    for c, cells in groups.items():
        v, f = [], []
        for cell in cells:
            f.append(tuple(range(len(v), len(v) + len(cell))))
            v += cell
        mesh(v, f, c)
    stand(cz, R)


@model("globe showing americas")
def g_am():
    globe(-90)


@model("globe showing europe-africa")
def g_eu():
    globe(0, 10)


@model("globe showing asia-australia")
def g_as():
    globe(100, 2)


@model("globe with meridians")
def g_mer():
    R, cz, blue = 0.2, 0.3, "#08a6ee"
    ball(R * 0.95, (0, 0, cz), "#f5fbff", sides=32)
    for k in range(4):
        torus(R * 0.965, 0.008, (0, 0, cz), blue, axis="x", sides=40, rot=(0, 0, k * 45))
    for lat in (-50, -25, 0, 25, 50):
        a = math.radians(lat)
        torus(R * 0.965 * math.cos(a), 0.008, (0, 0, cz + R * 0.965 * math.sin(a)), blue, sides=40)
    stand(cz, R * 0.97)


@model("world map")
def world_map():
    panels = 4

    def fold(x):
        return 0.05 * (1 - abs(((x + 0.6) / 0.3) % 2 - 1))

    nx, nz = 96, 52
    groups = {}
    for i in range(nx):
        for j in range(nz):
            lon, lat = -180 + 360 * (i + 0.5) / nx, -65 + 145 * (j + 0.5) / nz
            panel = int(i // (nx / panels))
            if is_land(lon, lat):
                c = "#66c063" if panel % 2 == 0 else "#52a852"
            else:
                c = "#4fb6ee" if panel % 2 == 0 else "#2d96d6"
            x0, x1 = -0.6 + 1.2 * i / nx, -0.6 + 1.2 * (i + 1) / nx
            z0, z1 = 0.78 * j / nz, 0.78 * (j + 1) / nz
            groups.setdefault(c, []).append(
                [(x0, fold(x0), z0), (x1, fold(x1), z0), (x1, fold(x1), z1), (x0, fold(x0), z1)]
            )
    for c, cells in groups.items():
        v, f = [], []
        for cell in cells:
            f.append(tuple(range(len(v), len(v) + 4)))
            v += cell
        mesh(v, f, c)
    for k in range(panels):
        a, b = -0.6 + 0.3 * k, -0.3 + 0.3 * k
        v = [(x, fold(x) + d, z) for d in (0.003, 0.014) for x, z in [(a, 0), (b, 0), (b, 0.78), (a, 0.78)]]
        mesh(v, [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (2, 3, 7, 6), (1, 2, 6, 5), (3, 0, 4, 7)], "#e8e2d0")


@model("map")
def folded_map():
    _w, h = 0.3, 0.55
    ys = [0.1, 0.0, 0.1, 0.0]
    zs = [0.0, 0.08, 0.0, 0.08]
    xs = [-0.45, -0.15, 0.15, 0.45]
    for k in range(3):
        a, b = k, k + 1
        v = []
        for d in (0.0, 0.02):
            v += [
                (xs[a], ys[a] + d, zs[a]),
                (xs[b], ys[b] + d, zs[b]),
                (xs[b], ys[b] + d, zs[b] + h),
                (xs[a], ys[a] + d, zs[a] + h),
            ]
        mesh(
            v,
            [(0, 1, 2, 3), (5, 4, 7, 6), (0, 4, 5, 1), (3, 2, 6, 7), (1, 5, 6, 2), (4, 0, 3, 7)],
            "#f3e6c4" if k != 1 else "#dfcc9c",
        )

    def on(x, z, off=0.006):
        k = min(2, max(0, int((x + 0.45) / 0.3)))
        t = (x - xs[k]) / 0.3
        return (x, ys[k] + (ys[k + 1] - ys[k]) * t - off, zs[k] + (zs[k + 1] - zs[k]) * t + z)

    def line(pts, r, c):
        out = []
        for (x0, z0), (x1, z1) in itertools.pairwise(pts):
            out += [on(x0 + (x1 - x0) * i / 12, z0 + (z1 - z0) * i / 12) for i in range(12)]
        out.append(on(*pts[-1]))
        tube(out, r, c, 6)

    line([(-0.42, 0.12), (-0.25, 0.18), (-0.15, 0.32), (0.05, 0.3), (0.15, 0.42), (0.42, 0.46)], 0.012, "#4aa3df")
    line([(-0.38, 0.45), (-0.28, 0.33), (-0.05, 0.14), (0.2, 0.18), (0.3, 0.28)], 0.008, "#d9442f")
    for x0, x1 in [(-0.45, -0.15), (-0.15, 0.15), (0.15, 0.45)]:
        line(
            [
                (x0, 0),
                (x1, 0),
            ],
            0.008,
            "#3a3f45",
        )
        line([(x0, h), (x1, h)], 0.008, "#3a3f45")
    for x in xs:
        line([(x, 0), (x, h)], 0.008, "#3a3f45")
    p = on(0.3, 0.3)
    cyl(0.001, 0.09, (p[0], p[1] - 0.01, p[2] + 0.04), "#d9442f", r2=0.035)
    ball(0.045, (p[0], p[1] - 0.01, p[2] + 0.11), "#d9442f", sides=10)


@model("map of japan")
def map_japan():
    s = 0.05

    def tf(pts):
        return [((x - 137) * s, (y - 36.5) * s) for x, y in pts]

    box((0.98, 0.04, 0.98), (0, 0, 0.0), "#1e86ff", 0.01)
    lands = [
        # Hokkaido
        "140,42 141,41.6 141.2,42.6 143.3,42 143.8,43 145.8,43.3 145,44.2 143,44.3 141.9,45.5 141.6,44 140.3,43.3 139.8,42.6",
        # Honshu
        "131,34 132.5,35.4 135.5,35.6 136.8,37.3 137.4,36.8 138.6,37.7 140,39 140,40.8 141.4,41.4 142,39.6 141,38.3 141,36.8 "
        "140.8,35.7 139.8,35 138.8,34.7 138,34.7 136.8,34.4 135.7,33.5 135,34.6 133,34.4 131.5,34",
        # Shikoku
        "132.2,33.3 133,34 134.6,34.2 134.3,33.4 133.2,33.4 132.7,32.8",
        # Kyushu
        "129.7,33.4 131,33.9 132,33 131.4,31.4 130.6,31 130.2,31.3 130.3,32.6 129.6,32.7",
    ]
    for p in lands:
        extrude(tf(poly(p)), 0.04, "#8fdc7a", at=(0, -0.035, -0.015))
    for x, y in [(128, 27.8), (129.5, 28.3), (130.5, 30.4), (138.4, 38), (129.3, 34.4)]:
        cyl(0.018, 0.04, ((x - 137) * s, -0.035, (y - 36.5) * s - 0.015), "#8fdc7a", axis="y", sides=8)


@model("moai")
def moai():
    g, d = "#8f8784", "#6a6361"
    block(-1.2, 1.2, -0.9, 0.9, 0, 0.45, d, 0.06)
    block(-1.0, 1.0, -0.6, 0.6, 0.4, 1.4, g, 0.25)
    # long head, slightly narrower chin
    block(-0.7, 0.7, -0.62, 0.55, 1.35, 4.5, g, 0.2)
    block(-0.78, 0.78, -0.85, 0.3, 3.55, 3.95, g, 0.08)  # heavy brow
    for x in (-0.36, 0.36):
        block(x - 0.25, x + 0.25, -0.66, -0.55, 3.2, 3.55, "#4d4745")
    mesh(
        [
            (-0.15, -0.6, 3.6),
            (0.15, -0.6, 3.6),
            (-0.3, -0.6, 2.35),
            (0.3, -0.6, 2.35),
            (-0.14, -0.9, 3.6),
            (0.14, -0.9, 3.6),
            (-0.28, -1.08, 2.35),
            (0.28, -1.08, 2.35),
        ],
        [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)],
        "#a39b97",
    )
    block(-0.42, 0.42, -0.76, -0.55, 1.95, 2.12, d, 0.04)
    block(-0.36, 0.36, -0.74, -0.55, 1.72, 1.9, d, 0.04)
    block(-0.45, 0.45, -0.75, -0.3, 1.35, 1.65, g, 0.1)
    for x in (-0.82, 0.82):
        block(x - 0.16, x + 0.16, -0.2, 0.3, 2.3, 3.75, d, 0.08)


def dome(x, y, z, r, c="#fcbb18"):
    lathe(
        [
            (0, 0),
            (r * 0.9, 0),
            (r * 1.08, r * 0.35),
            (r, r * 0.7),
            (r * 0.7, r * 1.05),
            (r * 0.25, r * 1.3),
            (0, r * 1.5),
        ],
        c,
        at=(x, y, z),
        sides=20,
    )


def crescent(x, y, z, r, c="#f7b500"):
    outer = [(r * math.cos(a), r * math.sin(a)) for a in [math.radians(60 + i * 20) for i in range(13)]]
    inner = [
        (r * 0.35 + r * 0.75 * math.cos(a), r * 0.15 + r * 0.75 * math.sin(a))
        for a in [math.radians(275 - i * 17) for i in range(11)]
    ]
    extrude(outer + inner[1:-1], r * 0.3, c, at=(x, y, z))


@model("mosque")
def mosque():
    wall, trim = "#f6dca8", "#b8863f"
    block(-4.5, 4.5, -3, 3, 0, 4, wall)
    block(-4.65, 4.65, -3.15, 3.15, 4, 4.35, trim)
    cyl(2.3, 0.9, (0, 0, 4.7), wall, sides=20)
    dome(0, 0, 5.1, 2.4)
    rod((0, 0, 8.6), (0, 0, 9.3), 0.09, trim)
    crescent(0, 0, 9.8, 0.65)
    for x in (-3.4, 3.4):
        dome(x, -1.8, 4.3, 0.7)
    for x in (-5.15, 5.15):
        cyl(0.65, 8.0, (x, -2.0, 4.0), wall, sides=12)
        for z in (5.6, 8.0):
            cyl(0.95, 0.3, (x, -2.0, z), trim, sides=12)
        cyl(0.5, 1.4, (x, -2.0, 8.7), wall, sides=12)
        dome(x, -2.0, 9.35, 0.6)
        rod((x, -2.0, 10.1), (x, -2.0, 10.7), 0.06, trim)
        ball(0.14, (x, -2.0, 10.75), "#f7b500", sides=8)

    def arch(w, h):
        return [(-w, 0), (w, 0), (w, h), (w * 0.6, h + w * 0.7), (0, h + w * 1.15), (-w * 0.6, h + w * 0.7), (-w, h)]

    extrude(arch(1.4, 2.0), 0.2, trim, at=(0, -3.05, 0))
    extrude(arch(1.0, 1.7), 0.2, "#6d4a2a", at=(0, -3.15, 0))
    for x in (-3.3, -2.2, 2.2, 3.3):
        extrude(arch(0.32, 1.0), 0.15, "#8a5e2e", at=(x, -3.03, 1.2))


@model("motorway")
def motorway():
    block(-9, 9, -14, 14, 0, 0.3, "#6da544")
    block(-5.6, 5.6, -14, 14, 0.25, 0.42, "#565b61")
    for x in (-5.2, 5.2, -0.22, 0.22):
        block(x - 0.07, x + 0.07, -14, 14, 0.4, 0.45, "#ffffff" if abs(x) > 1 else "#ffd21f")
    for x in (-2.7, 2.7):
        for i in range(7):
            block(x - 0.09, x + 0.09, -13.2 + i * 4, -11.2 + i * 4, 0.4, 0.45, "#ffffff")
    for x in (-6.1, 6.1):
        rod((x, 1.0, 0.2), (x, 1.0, 7.4), 0.18, "#b4bac0")
    block(-6.2, 6.2, 0.9, 1.1, 6.9, 7.1, "#b4bac0")
    block(-4.0, 4.0, 0.65, 0.95, 4.8, 7.6, "#14905c")
    block(-3.6, 3.6, 0.6, 0.7, 6.9, 7.1, "#ffffff")
    for x in (-2.0, 2.0):
        extrude(
            [(-0.25, 1.0), (0.25, 1.0), (0.25, 0.2), (0.65, 0.2), (0, -0.55), (-0.65, 0.2), (-0.25, 0.2)],
            0.1,
            "#ffffff",
            at=(x, 0.62, 5.6),
        )
    for x, y, c in [(-3.9, -6, "#e53935"), (1.4, 5, "#1e88e5")]:
        block(x - 0.75, x + 0.75, y - 1.3, y + 1.3, 0.75, 1.35, c, 0.2)
        block(x - 0.65, x + 0.65, y - 0.7, y + 0.6, 1.3, 1.85, "#bfe3f0", 0.2)
        for dx in (-0.7, 0.7):
            for dy in (-0.8, 0.8):
                cyl(0.35, 0.25, (x + dx, y + dy, 0.75), "#222427", axis="x", sides=12)


@model("national park")
def park():
    disc(6, 4.6, 0.5, (0, 0, 0.25), "#6fae3e", 40)
    for x, y, r, h in [(-2.6, 1.8, 2.3, 4.6), (2.5, 2.0, 2.1, 3.8), (0.2, 2.8, 1.7, 3.0)]:
        cyl(r, h, (x, y, 0.45 + h / 2), "#7f9096", r2=0.15, sides=9)
        cyl(r * 0.36 + 0.02, h * 0.34, (x, y, 0.45 + h * 0.835), "#f4f8fa", r2=0.16, sides=9)
    extrude(
        [
            (-0.5, 2.4),
            (0.0, 1.7),
            (-0.9, 0.6),
            (-0.2, -0.6),
            (-1.6, -2.2),
            (-1.0, -4.4),
            (0.9, -4.45),
            (0.4, -2.3),
            (1.3, -0.6),
            (0.4, 0.7),
            (1.0, 1.7),
            (0.3, 2.4),
        ],
        0.08,
        "#2aaee6",
        at=(0, 0, 0.52),
        plane="xy",
    )
    for x, y, h in [
        (-3.8, -0.3, 2.2),
        (-3.0, -1.2, 1.7),
        (-4.5, -1.3, 1.6),
        (-2.3, 0.1, 1.6),
        (3.3, -0.2, 2.3),
        (4.3, -1.0, 1.7),
        (2.6, -1.1, 1.5),
        (-3.3, -2.5, 1.4),
        (4.0, 0.9, 1.6),
    ]:
        pine(x, y, h, "#1f7a43", 0.45)
    # a deer on the meadow
    x, y, brown = 2.3, -2.8, "#a9652f"
    ball(0.45, (x, y, 1.25), brown, scale=(1.3, 0.65, 0.7), sides=10)
    for dx in (-0.4, 0.4):
        for dy in (-0.15, 0.15):
            rod((x + dx, y + dy, 0.45), (x + dx, y + dy, 1.2), 0.07, brown, 6)
    rod((x - 0.45, y, 1.35), (x - 0.75, y, 1.85), 0.12, brown, 8)
    ball(0.18, (x - 0.85, y, 1.92), brown, scale=(1.4, 0.9, 0.9), sides=8)
    for dy in (-0.1, 0.1):
        tube(
            [(x - 0.75, y + dy, 2.0), (x - 0.7, y + dy * 2.5, 2.3), (x - 0.85, y + dy * 3.5, 2.5)], 0.035, "#5d4037", 5
        )


@model("office building")
def office():
    wall = "#dfe3e6"
    block(-4, 4, -3, 3, 0, 15, wall)
    block(-4.2, 4.2, -3.2, 3.2, 15, 15.5, "#9aa0a6")
    block(-2, 2, -1.5, 1.5, 15.4, 16.6, "#b9bec3")
    zs = [3.6 + i * 1.9 for i in range(6)]
    all_round(8, 6, (-3.0, -1.0, 1.0, 3.0), (-2.0, 0, 2.0), zs, 1.3, 1.2, "#4f8593")
    windows((-3.0, 3.0), (1.3,), -3, 1.3, 1.5, "#4f8593")
    windows((-0.6, 0.6), (1.1,), -3.02, 1.05, 2.2, "#3d5c6b")
    block(-1.8, 1.8, -4.0, -2.9, 2.35, 2.65, "#6b7076")
    for x in (-4.0, 4.0):
        for y in (-3.0, 3.0):
            block(x - 0.3, x + 0.3, y - 0.3, y + 0.3, 0, 15, "#b9bec3")


def horn(x, y, z, s):
    gold = "#f7b500"
    torus(0.45 * s, 0.11 * s, (x, y, z), gold, axis="y")
    tube(
        [
            (x, y, z - 0.45 * s),
            (x + 0.5 * s, y, z - 0.42 * s),
            (x + 0.95 * s, y, z - 0.2 * s),
            (x + 1.2 * s, y, z + 0.15 * s),
        ],
        [0.1 * s, 0.12 * s, 0.2 * s, 0.36 * s],
        gold,
        12,
    )
    rod((x - 0.45 * s, y, z), (x - 0.75 * s, y, z + 0.2 * s), 0.08 * s, "#c62828")


@model("post office")
def post_office():
    wall, roof = "#ffd978", "#c8472d"
    block(-5.5, 5.5, -2.5, 2.5, 0, 4.0, wall)
    block(-5.7, 5.7, -2.7, 2.7, 4.0, 4.5, roof)
    block(-2.3, 2.3, -2.9, 2.6, 0, 5.0, "#ffe7a8")
    gable(4.8, 5.6, 2.0, (0, -0.15, 5.0), roof, "#ffe7a8")
    horn(-0.3, -3.05, 5.55, 1.1)
    for x in (-4.0, 4.0):
        windows((x,), (1.8,), -2.5, 1.8, 1.7, "#5ba9bb")
        block(x - 1.15, x + 1.15, -3.2, -2.45, 2.8, 3.15, "#1565c0")
    windows((-1.45, 1.45), (1.7,), -2.9, 0.8, 1.8, "#5ba9bb")
    windows((0,), (1.4,), -2.92, 1.4, 2.8, "#2f6f7a")
    box((3.6, 0.2, 0.7), (0, -2.95, 3.6), WHITE)
    text("POST", 0.65, 0.1, (0, -3.1, 3.6), "#c62828")
    box((0.8, 0.7, 1.2), (3.0, -3.4, 0.9), "#d32f2f", 0.2)
    rod((3.0, -3.4, 0), (3.0, -3.4, 0.4), 0.15, DARK)
    box((0.45, 0.08, 0.09), (3.0, -3.76, 1.2), DARK)
    block(-5.8, 5.8, -4.0, 2.7, -0.2, 0.03, "#9aa0a6")


@model("railway track")
def track():
    block(-1.9, 1.9, -6, 6, 0, 0.25, "#8d8780", 0.08)
    for i in range(15):
        y = -5.6 + i * 0.8
        block(-1.35, 1.35, y - 0.17, y + 0.17, 0.22, 0.4, "#6d4527", 0.02)
    for x in (-0.75, 0.75):
        for w, z0, z1 in [(0.09, 0.38, 0.44), (0.035, 0.43, 0.54), (0.065, 0.53, 0.62)]:
            block(x - w, x + w, -6, 6, z0, z1, "#c3c9cf")


@model("school")
def school():
    wall, roof = "#f9c46b", "#b7361f"
    block(-7, 7, -2.5, 2.5, 0, 4.6, wall)
    hip(14.8, 5.8, 1.8, (0, 0, 4.6), roof, 0.6)
    block(-2.6, 2.6, -3.1, 2.6, 0, 6.2, "#fcd58c")
    gable(5.4, 5.9, 2.4, (0, -0.25, 6.2), roof, "#fcd58c")
    cyl(1.0, 0.2, (0, -3.2, 5.6), DARK, axis="y", sides=24)
    cyl(0.85, 0.26, (0, -3.22, 5.6), "#ffffff", axis="y", sides=24)
    rod((0, -3.4, 5.6), (0, -3.4, 6.25), 0.07, "#111111", 6)
    rod((0, -3.4, 5.6), (0.45, -3.4, 5.35), 0.09, "#111111", 6)
    windows((-5.8, -3.9, 3.9, 5.8), (1.3, 3.2), -2.5, 1.2, 1.3, "#5ba9bb")
    windows((-1.7, 1.7), (1.7, 3.6), -3.1, 0.8, 1.3, "#5ba9bb")
    door(-0.45, -3.12, 0.9, 2.4)
    door(0.45, -3.12, 0.9, 2.4)
    block(-1.4, 1.4, -4.1, -3.0, 0, 0.25, "#9aa0a6")
    rod((-8.0, -2.8, 0), (-8.0, -2.8, 7.0), 0.08, "#b4bac0")
    extrude([(0, 0), (1.5, 0.45), (0, 0.9)], 0.06, "#1e88e5", at=(-7.95, -2.8, 6.0))
    block(-8.3, 7.4, -4.2, 2.8, -0.15, 0.03, "#8fbf5a")


@model("shinto shrine")
def torii():
    red, black = "#e53a1e", "#26282c"
    for x in (-2.3, 2.3):
        cyl(0.32, 4.6, (x, 0, 2.3), red, r2=0.27)
        cyl(0.42, 0.55, (x, 0, 0.27), black)
    block(-3.0, 3.0, -0.18, 0.18, 3.5, 3.9, red)
    block(-0.2, 0.2, -0.14, 0.14, 3.85, 4.6, red)
    for dz, h, c, ext in [(4.5, 0.32, red, 3.2), (4.8, 0.3, black, 3.55)]:
        top = [(x, dz + 0.45 * (abs(x) / ext) ** 2.5) for x in [-ext + i * ext / 8 for i in range(17)]]
        extrude(top + [(x, z + h) for x, z in reversed(top)], 0.55 if c == black else 0.42, c)
    block(-3.0, 3.0, -1.0, 1.0, -0.15, 0.03, "#c9c2b4")


@model("stadium")
def stadium():
    n = 40

    def ring(r0, z0, r1, z1, c, pick=None):
        groups = {}
        for k in range(n):
            a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n

            def P(r, a, z):
                return (r * 1.3 * math.cos(a), r * math.sin(a), z)

            groups.setdefault(pick(k) if pick else c, []).append(
                [P(r0, a0, z0), P(r0, a1, z0), P(r1, a1, z1), P(r1, a0, z1)]
            )
        for col, cells in groups.items():
            v, f = [], []
            for cell in cells:
                f.append(tuple(range(len(v), len(v) + 4)))
                v += cell
            mesh(v, f, col)

    ring(30, 0, 30, 11, "#a7a09b", lambda k: "#a7a09b" if k % 2 else "#756d69")
    ring(30, 11, 28, 11, "#e8e8e8")
    for i in range(4):
        r = 28 - i * 3
        z = 11 - i * 2.4
        ring(r, z, r - 3, z - 1.2, None, lambda k: "#f0432a" if k % 4 else "#f4f1ea")
        ring(r - 3, z - 1.2, r - 3, z - 2.4, "#b82d1a")
    disc(16 * 1.3, 16, 1.4, (0, 0, 0.7), "#4caf3a", n)
    for x, y, w, d in [(0, 0, 0.5, 18), (0, 9, 26, 0.5), (0, -9, 26, 0.5), (-13, 0, 0.5, 18), (13, 0, 0.5, 18)]:
        box((w, d, 0.2), (x, y, 1.45), "#ffffff")
    torus(4, 0.25, (0, 0, 1.45), "#ffffff", sides=24)
    for a in (40, 140, 220, 320):
        x, y = 30 * 1.3 * math.cos(math.radians(a)), 30 * math.sin(math.radians(a))
        rod((x, y, 0), (x, y, 19), 0.6, "#8a9096")
        box((6, 1.2, 3.5), (x, y, 19.5), "#e9eef2", 0.3, rot=(0, 0, a + 90))


@model("station")
def station():
    block(-5, 4.5, -7, 7, 0, 0.3, "#8d8780")
    for i in range(16):
        y = -6.6 + i * 0.88
        block(-4.1, -0.9, y - 0.18, y + 0.18, 0.28, 0.45, "#6d4527")
    for x in (-3.3, -1.7):
        block(x - 0.08, x + 0.08, -7, 7, 0.43, 0.65, "#c3c9cf")
    # platform with a shelter
    block(0, 4.5, -7, 7, 0.2, 1.3, "#c5c9ce")
    block(0.05, 0.4, -7, 7, 1.28, 1.34, "#ffd21f")
    for y in (-0.5, 2.8, 6.0):
        rod((3.4, y, 1.3), (3.4, y, 4.9), 0.14, DARK)
    block(1.0, 4.6, -1.4, 6.8, 4.8, 5.15, "#c0392b", 0.05)
    block(2.6, 3.4, 1.0, 2.4, 1.3, 1.9, "#8d5a3b")
    rod((2.2, -4.5, 1.3), (2.2, -4.5, 3.6), 0.1, DARK)
    box((1.5, 0.3, 1.1), (2.2, -4.5, 4.0), "#33363b", 0.06)
    for i in range(3):
        box((1.1, 0.06, 0.1), (2.2, -4.68, 4.3 - i * 0.28), "#ffd21f")
    # the train
    x = -2.5
    for dx in (-0.8, 0.8):
        for y in (-3.6, -2.2, 2.6, 4.0):
            cyl(0.42, 0.2, (x + dx, y, 1.06), "#222427", axis="x", sides=14)
    block(x - 0.9, x + 0.9, -4.0, 4.6, 0.9, 1.3, DARK)
    block(x - 1.25, x + 1.25, -4.4, 5.0, 1.2, 2.4, "#ffc61a", 0.12)
    block(x - 1.25, x + 1.25, -4.4, 5.0, 2.35, 3.7, "#f4f1ea", 0.25)
    block(x - 1.1, x + 1.1, -4.1, 4.7, 3.6, 3.95, "#9aa0a6", 0.15)
    box((1.9, 0.12, 1.1), (x, -4.42, 2.9), "#3f7f9d", 0.04)
    for dx in (-0.75, 0.75):
        ball(0.2, (x + dx, -4.4, 1.75), "#ffffff", sides=10)
    side_windows((-2.8, -1.2, 0.4, 2.0, 3.6), (2.95,), x + 1.25, 1.1, 0.85, "#3f7f9d")
    side_windows((-2.8, -1.2, 0.4, 2.0, 3.6), (2.95,), x - 1.25, 1.1, 0.85, "#3f7f9d")


@model("statue of liberty")
def liberty():
    g, d, stone = "#5fbfa0", "#3f9a80", "#c9bda6"
    block(-2.2, 2.2, -2.2, 2.2, 0, 1.0, "#a89c86")
    block(-1.5, 1.5, -1.5, 1.5, 0.9, 3.6, stone)
    block(-1.8, 1.8, -1.8, 1.8, 3.5, 3.9, "#a89c86")
    lathe(
        [
            (0, 3.85),
            (1.25, 3.85),
            (1.0, 5.0),
            (0.78, 6.6),
            (0.72, 7.6),
            (0.9, 8.1),
            (0.5, 8.5),
            (0.25, 8.65),
            (0, 8.65),
        ],
        g,
        sides=14,
    )
    for k in range(7):
        a = math.pi * (1.1 + 0.13 * k)
        rod((1.15 * math.cos(a), 1.15 * math.sin(a), 3.9), (0.7 * math.cos(a), 0.7 * math.sin(a), 6.8), 0.09, d, 6)
    ball(0.48, (0, 0, 9.0), g, scale=(1, 0.95, 1.1), sides=14)
    for x in (-0.16, 0.16):
        ball(0.06, (x, -0.44, 9.08), "#245a4a", sides=8)
    torus(0.45, 0.09, (0, 0, 9.32), d, sides=20)
    for k in range(7):
        a = math.radians(-10 + k * 200 / 6)
        rod(
            (0.4 * math.cos(a), 0, 9.3 + 0.3 * math.sin(a)),
            (1.15 * math.cos(a), 0, 9.3 + 1.05 * math.sin(a)),
            0.001,
            g,
            6,
        ) if False else None
        tube(
            [
                (0.35 * math.cos(a), -0.05, 9.3 + 0.35 * math.sin(a)),
                (1.15 * math.cos(a), -0.05, 9.3 + 1.1 * math.sin(a)),
            ],
            [0.11, 0.015],
            g,
            6,
        )
    # raised right arm with torch
    tube([(-0.7, 0, 7.8), (-1.35, 0, 8.6), (-1.6, 0, 10.0), (-1.65, 0, 10.6)], [0.33, 0.27, 0.19, 0.16], g)
    cyl(0.13, 0.55, (-1.65, 0, 10.8), d)
    cyl(0.2, 0.3, (-1.65, 0, 11.15), "#e2b93b", r2=0.38)
    lathe([(0, 0), (0.28, 0.05), (0.34, 0.35), (0.12, 0.7), (0, 1.0)], "#ff9d1f", at=(-1.65, 0, 11.25), sides=10)
    ball(0.17, (-1.65, -0.15, 11.6), "#ffe14d", scale=(1, 1, 1.5), sides=8)
    # tablet held in the left arm
    tube([(0.65, 0, 7.8), (1.15, -0.2, 6.9), (0.7, -0.75, 6.9)], [0.3, 0.23, 0.17], g)
    box((0.75, 0.22, 1.3), (0.72, -0.85, 7.2), d, 0.04, rot=(0, 18, 0))


def magen(x, y, z, r, c="#ffc51a"):
    for turn in (90, 270):
        pts = [
            (x + r * math.cos(math.radians(turn + i * 120)), y, z + r * math.sin(math.radians(turn + i * 120)))
            for i in range(3)
        ]
        tube(pts, r * 0.11, c, 6, closed=True)


@model("synagogue")
def synagogue():
    wall, tower, roof = "#e3c4a8", "#c9a184", "#8d5f57"
    block(-3.2, 3.2, -2.5, 3.5, 0, 6.0, wall)
    extrude(
        [(3.2 * math.cos(a), 2.2 * math.sin(a)) for a in [math.pi * i / 20 for i in range(21)]],
        6.0,
        roof,
        at=(0, 0.5, 6.0),
    )
    extrude(
        [(2.9 * math.cos(a), 1.95 * math.sin(a)) for a in [math.pi * i / 20 for i in range(21)]],
        0.3,
        wall,
        at=(0, -2.5, 5.95),
    )
    for x in (-4.1, 4.1):
        block(x - 1.1, x + 1.1, -3.0, -0.8, 0, 7.8, tower)
        block(x - 1.3, x + 1.3, -3.2, -0.6, 7.8, 8.2, roof)
        cyl(0.85, 0.9, (x, -1.9, 8.6), wall)
        dome(x, -1.9, 9.0, 0.95, roof)
        ball(0.2, (x, -1.9, 10.5), "#ffc51a", sides=8)
        for z in (3.0, 5.6):
            box((0.55, 0.14, 1.4), (x, -3.02, z), "#5c6f94")
            cyl(0.275, 0.14, (x, -3.02, z + 0.7), "#5c6f94", axis="y")
    cyl(1.55, 0.2, (0, -2.66, 5.2), "#4a3a52", axis="y", sides=24)
    magen(0, -2.85, 5.2, 1.25)
    for x in (-1.3, 0, 1.3):
        box((0.85, 0.16, 2.0), (x, -2.55, 1.0), "#7a4a35")
        cyl(0.425, 0.16, (x, -2.55, 2.0), "#7a4a35", axis="y")
    block(-5.4, 5.4, -4.0, 3.7, -0.15, 0.03, "#b8b2a8")


@model("tokyo tower")
def tokyo():
    red, white = "#e8361c", "#f6f4ef"
    levels = [(0, 6.0), (4, 3.9), (8, 2.6), (12, 1.75), (16, 1.2), (20, 0.8), (24, 0.5)]
    for i, ((z0, a), (z1, b)) in enumerate(itertools.pairwise(levels)):
        c = red if i % 2 == 0 else white

        def P(s, sx, sy, z):
            return (s * sx, s * sy, z)

        corners = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        for k, (sx, sy) in enumerate(corners):
            tx, ty = corners[(k + 1) % 4]
            rod(P(a, sx, sy, z0), P(b, sx, sy, z1), 0.28 - i * 0.025, c, 6)
            rod(P(a, sx, sy, z0), P(b, tx, ty, z1), 0.1, c, 4)
            rod(P(a, tx, ty, z0), P(b, sx, sy, z1), 0.1, c, 4)
            rod(P(b, sx, sy, z1), P(b, tx, ty, z1), 0.14, c, 4)
    block(-3.4, 3.4, -3.4, 3.4, 7.4, 8.8, white)
    block(-3.45, 3.45, -3.45, 3.45, 7.9, 8.35, "#3b5568")
    block(-1.5, 1.5, -1.5, 1.5, 17.5, 18.6, white)
    z = 23.8
    for i, r in enumerate((0.4, 0.32, 0.24, 0.16)):
        cyl(r, 2.0, (0, 0, z + 1.0), white if i % 2 else red, sides=8)
        z += 2.0
