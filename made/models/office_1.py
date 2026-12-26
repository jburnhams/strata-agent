import math
import random

from kit import ball, box, cyl, extrude, lathe, mesh, model, rod, text, torus, tube

WHITE, PAPER, GREY, DGREY, INK = "#f5f5f5", "#fafafa", "#b0bec5", "#455a64", "#212121"
RED, BLUE, LBLUE, YELLOW, GREEN, ORANGE = "#f44336", "#1976d2", "#64b5f6", "#ffca28", "#7cb342", "#ffa000"
STEEL, GOLD, BROWN = "#90a4ae", "#ffc107", "#8d5a3b"


# ---------- helpers (front = -Y; on a face at depth y, decorations sit slightly proud) ----------
def slab(x, z, w, h, y, colour, t=0.002, rot=0, bevel=0.0):
    """A flat patch centred (x, z) on the plane y, facing front."""
    return box((w, t, h), (x, y, z), colour, rot=(0, rot, 0), bevel=bevel)


def line(a, b, r, colour, y):
    return rod((a[0], y, a[1]), (b[0], y, b[1]), r, colour, sides=6)


def poly(pts, y, colour, t=0.002):
    return extrude(pts, t, colour, at=(0, y, 0))


def lines(x0, x1, zs, y, colour=GREY, th=0.006):
    for z in zs:
        slab((x0 + x1) / 2, z, x1 - x0, th, y, colour)


def rrect(w, h, r, cx=0, cz=0, n=4):
    out = []
    for sx, sz, a in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        for i in range(n + 1):
            t = math.radians(a + 90 * i / n)
            out.append((cx + sx * (w / 2 - r) + r * math.cos(t), cz + sz * (h / 2 - r) + r * math.sin(t)))
    return out


def card(w, h, t, colour, x=0, z=0, y=0, r=0.008):
    return extrude(rrect(w, h, r, x, z), t, colour, at=(0, y, 0))


def sheet_frame(w, h, x=0, z=0, y=0, colour=LBLUE, fill=PAPER, t=0.006):
    card(w, h, t, colour, x, z, y, 0.006)
    slab(x, z, w - 0.014, h - 0.014, y - t / 2, fill)


def arrow(cx, cz, s, y, down=True, colour=RED):
    d = 1 if down else -1
    pts = [(-0.4, 1), (0.4, 1), (0.4, 0), (1, 0), (0, -1), (-1, 0), (-0.4, 0)]
    extrude([(cx + u * s, cz + d * v * s) for u, v in pts], s * 0.6, colour, at=(0, y, 0), bevel=s * 0.06)


# ---------- books ----------
def book(cover, spine=DGREY, w=0.16, h=0.22, d=0.045):
    c = 0.006
    for y in (-d / 2 + c / 2, d / 2 - c / 2):
        box((w, c, h), (0, y, 0), cover, bevel=0.002)
    box((w - 0.012, d - c, h - 0.016), (-0.002, 0, 0), "#fff8e1")
    box((0.022, d + 0.002, h + 0.002), (-w / 2 + 0.009, 0, 0), spine, bevel=0.006)
    return -d / 2


@model("blue book")
def blue_book():
    y = book("#0288d1", "#37474f")
    slab(-0.047, 0, 0.004, 0.214, y, "#01579b")


@model("closed book")
def closed_book():
    y = book("#e53935", "#546e7a", 0.17, 0.24, 0.05)
    slab(-0.05, 0, 0.005, 0.232, y, "#b71c1c")
    box((0.012, 0.004, 0.04), (0.035, -0.002, -0.132), GOLD)


@model("green book")
def green_book():
    y = book("#8bc34a", "#546e7a")
    slab(-0.047, 0, 0.004, 0.214, y, "#558b2f")


@model("orange book")
def orange_book():
    y = book("#ff9800", "#546e7a")
    slab(-0.047, 0, 0.004, 0.214, y, "#e65100")


@model("ledger")
def ledger():
    y = book("#ffca28", "#f9a825", 0.17, 0.23, 0.045)
    for i in range(7):
        z = -0.084 + i * 0.028
        torus(0.014, 0.0028, (-0.085, y + 0.012, z), STEEL, axis="z", sides=16, metal=0.6)
    for x in (0.005, 0.035):
        slab(x, 0, 0.0015, 0.18, y, "#e69500")


@model("notebook")
def notebook():
    y = book("#263238", "#546e7a")
    rnd = random.Random(4)
    for i in range(9):
        for j in range(14):
            x = -0.033 + i * 0.012 + rnd.uniform(-0.003, 0.003)
            z = -0.095 + j * 0.0146 + rnd.uniform(-0.003, 0.003)
            slab(x, z, rnd.uniform(0.004, 0.008), rnd.uniform(0.003, 0.006), y, "#eceff1", rot=rnd.uniform(0, 180))
    card(0.07, 0.034, 0.005, WHITE, 0.012, 0.045, y - 0.001)


@model("notebook with decorative cover")
def deco_notebook():
    y = book("#e9b04f", "#a1745a")
    x = 0.012
    pts = [
        (-0.04, -0.01),
        (-0.03, -0.022),
        (-0.012, -0.017),
        (0, -0.023),
        (0.012, -0.017),
        (0.03, -0.022),
        (0.04, -0.01),
        (0.04, 0.01),
        (0.03, 0.022),
        (0.012, 0.017),
        (0, 0.023),
        (-0.012, 0.017),
        (-0.03, 0.022),
        (-0.04, 0.01),
    ]
    poly([(x + u, 0.045 + v) for u, v in pts], y - 0.001, "#fff8e1", 0.004)
    for sx in (-0.026, 0.05):
        line((sx, -0.092), (sx, 0.092), 0.0018, "#8d5a3b", y - 0.001)
    for sz in (-0.092, 0.092):
        line((-0.026, sz), (0.05, sz), 0.0018, "#8d5a3b", y - 0.001)
    for sx in (-0.026, 0.05):
        for sz in (-0.092, 0.092):
            ball(0.006, (sx, y - 0.001, sz), "#8d5a3b", sides=8)


@model("open book")
def open_book():
    # lies leaning back so the two pages face the viewer
    def page(u0, u1, z, yoff, colour, t):
        n = 10
        xs = [u0 + (u1 - u0) * i / n for i in range(n + 1)]

        def depth(x):
            a = abs(x) / 0.17
            return yoff - 0.035 * math.sin(math.pi * min(a, 1) ** 0.6) * 0.8

        v, f = [], []
        for x in xs:
            d = depth(x)
            v += [(x, d, -z), (x, d, z), (x, d + t, z), (x, d + t, -z)]
        for i in range(n):
            a, b = i * 4, (i + 1) * 4
            for k in range(4):
                f.append((a + k, a + (k + 1) % 4, b + (k + 1) % 4, b + k))
        f += [(0, 1, 2, 3), (n * 4, n * 4 + 1, n * 4 + 2, n * 4 + 3)]
        mesh(v, f, colour)
        return depth

    for s in (-1, 1):
        page(s * 0.001, s * 0.18, 0.12, 0.016, "#1e88e5", 0.008)
        d = page(s * 0.001, s * 0.168, 0.11, 0.0, PAPER, 0.018)
        for k in range(10):
            z = 0.085 - k * 0.019
            tube([(s * x, d(s * x) - 0.001, z) for x in (0.02, 0.045, 0.07, 0.095, 0.12, 0.147)], 0.0022, STEEL, 5)
    rod((0, 0.012, -0.122), (0, 0.012, 0.11), 0.008, DGREY)


# ---------- office objects ----------
@model("ballot box with ballot")
def ballot():
    box((0.3, 0.26, 0.2), (0, 0, 0.1), "#1565c0", bevel=0.006)
    box((0.32, 0.28, 0.035), (0, 0, 0.21), "#1e9be8", bevel=0.006)
    box((0.19, 0.03, 0.004), (0, 0, 0.228), "#0d2f6b")
    box((0.14, 0.006, 0.13), (0.012, 0, 0.28), PAPER, rot=(0, 14, 0))
    for i in range(3):
        box((0.09, 0.009, 0.008), (0.022 - i * 0.008, 0, 0.32 - i * 0.028), GREY, rot=(0, 14, 0))
    cyl(0.018, 0.012, (-0.09, -0.134, 0.17), "#cfd8dc", axis="y")


def chart_board(w=0.3, h=0.3, fill=WHITE, frame=GREY):
    card(w, h, 0.016, frame, r=0.006)
    slab(0, 0, w - 0.014, h - 0.014, -0.008, fill)
    return -0.009


def grid(y, n=6, colour="#cfd8dc"):
    for i in range(1, n):
        v = -0.143 + 0.286 * i / n
        slab(v, 0, 0.003, 0.29, y, colour)
        slab(0, v, 0.29, 0.003, y - 0.0003, colour)


@model("bar chart")
def bar_chart():
    y = chart_board()
    for i in range(1, 6):
        slab(0, -0.143 + 0.286 * i / 6, 0.29, 0.003, y, "#b0bec5")
    for x, h, c in ((-0.08, 0.17, "#8bc34a"), (0.0, 0.12, RED), (0.08, 0.24, "#039be5")):
        box((0.042, 0.04, h), (x, -0.026, -0.14 + h / 2), c, bevel=0.003)
    slab(0, -0.14, 0.29, 0.007, y - 0.002, STEEL)


def trend(pts, colour, y):
    tube([(x, y - 0.006, z) for x, z in pts], 0.009, colour, 8)
    for x, z in pts:
        ball(0.009, (x, y - 0.006, z), colour, sides=8)


@model("chart decreasing")
def chart_down():
    y = chart_board()
    grid(y)
    trend([(-0.135, 0.13), (-0.06, 0.01), (-0.01, 0.065), (0.135, -0.13)], "#0288d1", y)


@model("chart increasing")
def chart_up():
    y = chart_board()
    grid(y)
    trend([(-0.135, -0.13), (-0.06, -0.01), (-0.01, -0.065), (0.135, 0.13)], "#e53935", y)


@model("chart increasing with yen")
def chart_yen():
    y = chart_board(fill="#7cb342", frame="#558b2f")
    trend(
        [(-0.12, -0.11), (-0.065, -0.05), (-0.03, -0.075), (0.02, -0.02), (0.05, -0.055), (0.09, 0.0), (0.12, 0.11)],
        WHITE,
        y,
    )
    cx, z = -0.055, 0.05
    for a, b in (
        ((-0.038, 0.065), (0, 0.015)),
        ((0.038, 0.065), (0, 0.015)),
        ((0, 0.015), (0, -0.05)),
        ((-0.03, 0.01), (0.03, 0.01)),
        ((-0.03, -0.018), (0.03, -0.018)),
    ):
        line((cx + a[0], z + a[1]), (cx + b[0], z + b[1]), 0.0075, WHITE, y - 0.004)


@model("black nib")
def black_nib():
    # nib pointing down
    out = [(0, -0.11), (0.012, -0.09), (0.055, -0.005), (0.04, 0.05), (-0.04, 0.05), (-0.055, -0.005), (-0.012, -0.09)]
    extrude(out, 0.016, "#90b4c2", bevel=0.003, metal=0.5)
    line((0, -0.105), (0, -0.02), 0.0025, INK, -0.009)
    cyl(0.009, 0.019, (0, 0, -0.02), INK, axis="y")
    cyl(0.046, 0.022, (0, 0, 0.058), GOLD, metal=0.6, sides=24)
    lathe([(0, 0.065), (0.043, 0.065), (0.052, 0.17), (0.046, 0.18), (0, 0.18)], "#37373a", sides=24)


@model("bookmark")
def bookmark():
    out = [(-0.035, -0.11), (0, -0.075), (0.035, -0.11), (0.035, 0.06), (0.014, 0.1), (-0.014, 0.1), (-0.035, 0.06)]
    extrude(out, 0.006, RED, bevel=0.001)
    torus(0.008, 0.003, (0, -0.001, 0.078), "#ffcdd2", axis="y")
    star = [
        (
            (0.02 if i % 2 == 0 else 0.009) * math.cos(math.radians(90 + 36 * i)),
            (0.02 if i % 2 == 0 else 0.009) * math.sin(math.radians(90 + 36 * i)),
        )
        for i in range(10)
    ]
    poly(star, -0.004, "#fff3e0")
    tube(
        [
            (0, -0.005, 0.078),
            (-0.004, -0.008, 0.11),
            (0.012, -0.004, 0.14),
            (0.032, 0, 0.142),
            (0.022, 0.003, 0.118),
            (0, 0.005, 0.078),
        ],
        0.0035,
        "#a1562f",
        8,
    )


@model("bookmark tabs")
def bookmark_tabs():
    sheet_frame(0.17, 0.24, 0.008, -0.01, 0.006)
    sheet_frame(0.17, 0.24, -0.008, 0.01, 0.0)
    lines(-0.07, 0.04, [0.08 - i * 0.027 for i in range(5)], -0.004)
    for z, c in ((0.085, RED), (0.045, YELLOW), (0.005, GREEN), (-0.035, "#0288d1")):
        poly(
            [(0.064, z - 0.013), (0.11, z - 0.013), (0.102, z), (0.11, z + 0.013), (0.064, z + 0.013)], -0.005, c, 0.005
        )


def date_face(y, z0):
    text("July", 0.062, 0.004, (0, y, z0 + 0.082), WHITE)
    text("17", 0.14, 0.004, (0, y, z0 - 0.04), INK)


@model("calendar")
def calendar():
    # a desk block calendar: red month header over a big date
    card(0.24, 0.25, 0.04, "#cfd8dc", r=0.014)
    slab(0, -0.035, 0.22, 0.16, -0.02, WHITE, 0.004)
    card(0.24, 0.085, 0.046, RED, 0, 0.083, r=0.014)
    date_face(-0.024, 0.0)
    for x in (-0.085, 0.085):
        torus(0.016, 0.005, (x, -0.004, 0.128), WHITE, axis="x")


@model("tear-off calendar")
def tear_calendar():
    for i in range(6):
        box((0.23, 0.008, 0.25), ((i % 2) * 0.003, 0.012 + i * 0.008, -i * 0.004), ("#eeeeee", "#b0bec5")[i % 2])
    card(0.24, 0.26, 0.012, WHITE, r=0.006)
    card(0.24, 0.09, 0.05, "#e53935", 0, 0.095, 0.022, r=0.012)
    slab(0, 0.085, 0.235, 0.075, -0.005, RED, 0.006)
    text("July", 0.062, 0.004, (0, -0.009, 0.082), WHITE)
    text("17", 0.135, 0.004, (0, -0.008, -0.035), INK)
    for x in (-0.08, 0.08):
        ball(0.012, (x, -0.008, 0.118), "#81d4fa", sides=10)
    # a page torn half away at the bottom corner
    poly([(0.05, -0.13), (0.12, -0.065), (0.063, -0.075)], -0.01, "#cfd8dc", 0.008)


@model("spiral calendar")
def spiral_calendar():
    card(0.28, 0.22, 0.018, WHITE, r=0.01)
    card(0.28, 0.06, 0.022, RED, 0, 0.082, r=0.01)
    for i in range(8):
        torus(0.017, 0.0035, (-0.113 + i * 0.0323, 0, 0.113), "#4fa8b8", axis="x", sides=16, metal=0.5)
    slab(0, -0.028, 0.25, 0.14, -0.01, "#1e88e5")
    for i in range(7):
        for j in range(4):
            c = WHITE if (i, j) in ((0, 3), (1, 3), (6, 0)) else "#90caf9"
            slab(-0.105 + i * 0.035, -0.079 + j * 0.034, 0.029, 0.028, -0.011, c, 0.003)


def files(front, z_top):
    """Tabbed cards standing in a row behind a front at y=0."""
    for y, c, tx, dz in ((0.05, "#7cb342", 0.075, 0.035), (0.025, "#ffa726", 0.02, 0.022), (0.0, YELLOW, -0.07, 0.008)):
        box((0.23, 0.008, z_top + dz - 0.005), (0, y, (z_top + dz + 0.005) / 2), "#ffe082" if c == YELLOW else c)
        card(0.07, 0.032, 0.008, "#0288d1" if tx == 0.02 else (RED if tx < 0 else c), tx, z_top + dz + 0.01, y - 0.0012)


@model("card file box")
def card_file_box():
    box((0.27, 0.012, 0.13), (0, -0.04, 0.065), "#37474f", bevel=0.003)
    box((0.27, 0.012, 0.13), (0, 0.09, 0.065), "#37474f", bevel=0.003)
    for x in (-0.129, 0.129):
        box((0.012, 0.14, 0.13), (x, 0.025, 0.065), "#37474f", bevel=0.003)
    box((0.26, 0.14, 0.012), (0, 0.025, 0.006), "#37474f")
    files(0, 0.14)
    box((0.25, 0.03, 0.03), (0, -0.02, 0.118), "#ffe082")
    card(0.08, 0.042, 0.008, "#cfd8dc", 0, 0.065, -0.049)
    slab(0, 0.065, 0.055, 0.02, -0.054, WHITE)


@model("card index")
def card_index():
    # a rotary card file
    for x in (-0.11, 0.11):
        cyl(0.045, 0.022, (x, 0, 0.09), DGREY, axis="x")
        tube([(x, -0.075, 0.006), (x, -0.04, 0.085), (x, 0, 0.09), (x, 0.04, 0.085), (x, 0.075, 0.006)], 0.012, DGREY)
    rod((-0.11, 0, 0.09), (0.11, 0, 0.09), 0.012, STEEL, metal=0.6)
    for y in (-0.07, 0.07):
        rod((-0.11, y, 0.012), (0.11, y, 0.012), 0.009, DGREY)
    for i in range(11):
        a = -100 + i * 20
        if a == 0:
            continue
        t = math.radians(a)
        box(
            (0.18, 0.004, 0.08),
            (0, 0.045 * math.sin(t), 0.09 + 0.045 * math.cos(t)),
            WHITE if i % 2 else "#b2dfdb",
            rot=(-a, 0, 0),
        )
    card(0.17, 0.12, 0.006, "#b2ebf2", 0, 0.17, -0.004)
    card(0.042, 0.048, 0.004, "#e1f5fe", -0.048, 0.18, -0.008)
    ball(0.011, (-0.048, -0.01, 0.188), BLUE, scale=(1, 0.3, 1))
    ball(0.016, (-0.048, -0.01, 0.166), BLUE, scale=(1, 0.3, 0.7))
    lines(-0.012, 0.065, (0.195, 0.175, 0.155), -0.008, "#607d8b")


@model("card index dividers")
def dividers():
    for y, c, tx, tc, dz in (
        (0.05, "#8bc34a", 0.075, "#8bc34a", 0.05),
        (0.028, "#ffa726", 0.02, "#0288d1", 0.028),
        (0.0, "#ffd54f", -0.07, RED, 0.0),
    ):
        card(0.25, 0.17, 0.006, c, 0, dz, y)
        card(0.075, 0.04, 0.009, tc, tx, 0.092 + dz, y)
    for y in (0.014, 0.039):
        box((0.23, 0.025, 0.04), (0, y, -0.04), "#fff8e1")


@model("clipboard")
def clipboard():
    card(0.23, 0.31, 0.012, "#b5793f", r=0.016)
    slab(0, -0.012, 0.18, 0.25, -0.007, PAPER, 0.004)
    lines(-0.065, 0.065, [0.065 - i * 0.033 for i in range(6)], -0.01)
    card(0.11, 0.035, 0.02, "#78aab8", 0, 0.13, -0.012)
    torus(0.018, 0.006, (0, -0.012, 0.163), "#78aab8", axis="y")


def lean(parts_fn, ang=42):
    """Build upright along Z, then tip the whole thing to the right in the front plane."""
    import bpy
    from mathutils import Matrix

    before = set(bpy.context.scene.objects)
    parts_fn()
    bpy.context.view_layer.update()
    turn = Matrix.Rotation(math.radians(ang), 4, "Y")
    for o in set(bpy.context.scene.objects) - before:
        o.data.transform(turn @ o.matrix_world)
        o.matrix_world.identity()
        o.location = (0, 0, 0)
        o.rotation_euler = (0, 0, 0)


@model("crayon")
def crayon():
    def f():
        r = 0.014
        cyl(r, 0.12, (0, 0, 0), "#ef5350", sides=20)
        for z in (-0.042, 0.042):
            cyl(r * 1.05, 0.007, (0, 0, z), INK, sides=20)
        cyl(r, 0.016, (0, 0, -0.067), "#c62828", sides=20)
        cyl(r * 0.85, 0.024, (0, 0, 0.071), "#c62828", r2=0.004, sides=20)
        cyl(r * 0.6, 0.085, (0, -r * 0.55, 0), "#c62828", sides=12)

    lean(f)


@model("eraser")
def eraser():
    def f():
        box((0.038, 0.024, 0.075), (0, 0, 0.0), "#ff9bb3", bevel=0.006)
        box((0.012, 0.025, 0.072), (0.016, 0, 0), "#d16b8c", bevel=0.004)

    lean(f, 40)
    rnd = random.Random(2)
    # crumbs trailing from the rubbing end
    pts = [(-0.027, -0.033), (-0.033, -0.036), (-0.039, -0.035), (-0.045, -0.038), (-0.051, -0.037)]
    for x, z in pts:
        ball(rnd.uniform(0.0038, 0.0052), (x, 0, z), "#f48fb1", sides=8)


@model("fountain pen")
def fountain_pen():
    def f():
        lathe([(0, -0.035), (0.0085, -0.035), (0.0105, 0.03), (0.0105, 0.07), (0.008, 0.082), (0, 0.082)], "#37373a")
        lathe([(0, -0.06), (0.005, -0.06), (0.0075, -0.036), (0, -0.036)], "#1c1c1e")
        for z in (-0.034, 0.025):
            cyl(0.0113, 0.005, (0, 0, z), GOLD, metal=0.6)
        extrude(
            [(0, -0.09), (0.0065, -0.07), (0.0045, -0.058), (-0.0045, -0.058), (-0.0065, -0.07)],
            0.004,
            "#b0c4ce",
            metal=0.6,
        )
        line((0, -0.086), (0, -0.07), 0.0008, INK, -0.0025)
        tube([(0.008, 0, 0.074), (0.017, 0, 0.074), (0.017, 0, 0.022)], 0.0028, GOLD, metal=0.6)
        ball(0.004, (0.017, 0, 0.022), GOLD, metal=0.6, sides=8)

    lean(f)


@model("pen")
def pen():
    def f():
        cyl(0.0085, 0.11, (0, 0, 0.01), "#1565c0")
        cyl(0.0092, 0.035, (0, 0, -0.028), "#0d47a1")
        cyl(0.0095, 0.005, (0, 0, -0.008), YELLOW)
        cyl(0.002, 0.022, (0, 0, -0.056), "#b0bec5", r2=0.0085, metal=0.6)
        ball(0.0022, (0, 0, -0.067), INK, sides=8)
        ball(0.0085, (0, 0, 0.065), "#1565c0", sides=12)
        tube([(0.006, 0, 0.066), (0.015, 0, 0.064), (0.015, 0, 0.015)], 0.0028, "#64b5f6", metal=0.4)

    lean(f)


@model("pencil")
def pencil():
    def f():
        r = 0.011
        cyl(r, 0.11, (0, 0, 0.005), "#ffc107", sides=6)
        cyl(r * 0.25, 0.11, (0, -r * 0.82, 0.005), "#ff8f00", sides=6)
        cyl(r, 0.016, (0, 0, 0.067), "#90caca", sides=18, metal=0.5)
        cyl(r, 0.022, (0, 0, 0.085), "#ef6c75", sides=18, bevel=0.003)
        cyl(0.0035, 0.022, (0, 0, -0.061), "#ffe0a3", r2=r, sides=6)
        cyl(0.0003, 0.012, (0, 0, -0.077), "#37474f", r2=0.0037, sides=6)

    lean(f, -42)


def mirrored():
    """Turn the whole model left to right, so the mailbox's mouth shows in the library's view."""
    import bpy
    from mathutils import Matrix

    bpy.context.view_layer.update()
    for o in list(bpy.context.scene.objects):
        o.data.transform(Matrix.Scale(-1, 4, (1, 0, 0)) @ o.matrix_world)
        o.data.flip_normals()
        o.matrix_world.identity()


def mailbox(open_door, raised):
    body = "#1976d2"
    _w, r = 0.14, 0.14 / 2
    L = 0.32
    # profile in (y, z) -> built along X so the side with the flag faces front
    prof = (
        [(-r, 0.0)]
        + [(r * math.cos(math.radians(a)), 0.07 + r * math.sin(math.radians(a))) for a in range(180, -1, -15)]
        + [(r, 0.0)]
    )
    n = len(prof)
    v = [(x, y, 0.1 + z) for x in (-L / 2, L / 2) for y, z in prof]
    f = [tuple(range(n)), tuple(range(2 * n - 1, n - 1, -1))]
    f += [(i, i + n, (i + 1) % n + n, (i + 1) % n) for i in range(n)]
    mesh(v, f, body)
    box((0.05, 0.05, 0.11), (0.02, 0, 0.05), "#a1644a")

    def arch(x, s, colour, t):
        vv = [(xx, y * s, 0.17 + (z - 0.07) * s) for xx in (x - t / 2, x + t / 2) for y, z in prof]
        mesh(vv, f, colour)

    if open_door:
        arch(-L / 2, 0.86, "#3e2723", 0.008)
        # door swung down and forward from its bottom hinge
        vv = [(-L / 2 - (z) * 1.0, y, 0.1 - 0.002 + dz) for dz in (0, 0.012) for y, z in prof]
        mesh(vv, f, "#1565c0")
    else:
        for x in (-L / 2 + 0.035,):
            tube([(x, y * 1.01, 0.17 + (z - 0.07) * 1.01) for y, z in prof[1:-1]], 0.004, "#0d47a1")
        ball(0.014, (-L / 2, 0, 0.215), "#cfd8dc", sides=10)
    fx, fz, y = 0.02, 0.17, -r - 0.008
    cyl(0.022, 0.018, (fx, y + 0.002, fz), "#eceff1", axis="y")
    if raised:
        box((0.022, 0.01, 0.15), (fx, y - 0.006, fz + 0.065), RED, bevel=0.002)
        box((0.07, 0.01, 0.045), (fx + 0.04, y - 0.006, fz + 0.118), RED, bevel=0.002)
    else:
        box((0.12, 0.01, 0.022), (fx + 0.055, y - 0.006, fz), RED, bevel=0.002)
        box((0.03, 0.01, 0.055), (fx + 0.105, y - 0.006, fz - 0.018), RED, bevel=0.002)


@model("closed mailbox with lowered flag")
def mb_cl():
    mailbox(False, False)
    mirrored()


@model("closed mailbox with raised flag")
def mb_cr():
    mailbox(False, True)
    mirrored()


@model("open mailbox with lowered flag")
def mb_ol():
    mailbox(True, False)
    mirrored()


@model("open mailbox with raised flag")
def mb_or():
    mailbox(True, True)
    # a letter sticking out of the open mouth, turned to face the front
    box((0.1, 0.006, 0.075), (-0.19, -0.02, 0.15), PAPER)
    for a, b in (((-0.238, 0.185), (-0.19, 0.147)), ((-0.142, 0.185), (-0.19, 0.147))):
        line(a, b, 0.004, LBLUE, -0.024)
    for a, b in (
        ((-0.238, 0.115), (-0.142, 0.115)),
        ((-0.238, 0.115), (-0.238, 0.185)),
        ((-0.142, 0.115), (-0.142, 0.185)),
    ):
        line(a, b, 0.003, LBLUE, -0.024)
    mirrored()


def envelope_at(x=0, z=0, seal=True, w=0.23, h=0.155):
    card(w, h, 0.012, "#4fa8e8", x, z, 0, 0.008)
    y = -0.006
    slab(x, z, w - 0.016, h - 0.016, y, WHITE)
    a, b = w / 2 - 0.01, h / 2 - 0.01
    if seal:
        for s in (-1, 1):
            line((x + s * a, z + b), (x + s * 0.012, z - 0.012), 0.0045, "#4fa8e8", y - 0.001)
            line((x + s * a, z - b), (x + s * 0.042, z + 0.004), 0.0045, "#4fa8e8", y - 0.001)
        line((x - 0.012, z - 0.012), (x + 0.012, z - 0.012), 0.0045, "#4fa8e8", y - 0.001)


@model("envelope")
def envelope():
    envelope_at()


@model("e-mail")
def email():
    envelope_at()
    text("E", 0.135, 0.022, (0, -0.016, 0), "#1565c0")


@model("envelope with arrow")
def env_arrow():
    envelope_at()
    arrow(0, 0.118, 0.045, 0, True)


@model("incoming envelope")
def incoming():
    def f():
        envelope_at()

    lean(f, 10)
    for z, x0 in ((0.035, -0.185), (0.005, -0.175), (-0.025, -0.165)):
        rod((x0, 0, z), (-0.105, 0, z), 0.0055, STEEL)


@model("file cabinet")
def cabinet():
    box((0.46, 0.5, 0.72), (0, 0, 0.36), "#546e7a", bevel=0.01)
    for z in (0.19, 0.535):
        box((0.41, 0.02, 0.32), (0, -0.252, z), "#37474f", bevel=0.008)
        box((0.14, 0.014, 0.07), (0, -0.266, z + 0.06), "#cfd8dc", bevel=0.004)
        box((0.1, 0.006, 0.036), (0, -0.274, z + 0.06), WHITE)
        tube(
            [(-0.06, -0.26, z - 0.03), (-0.06, -0.29, z - 0.04), (0.06, -0.29, z - 0.04), (0.06, -0.26, z - 0.03)],
            0.012,
            "#90a4ae",
            metal=0.5,
        )


@model("file folder")
def folder():
    back = [(-0.16, -0.11), (0.11, -0.11), (0.11, 0.09), (-0.005, 0.09), (-0.03, 0.12), (-0.16, 0.12)]
    extrude(back, 0.008, "#f0a830", at=(0, 0.02, 0))
    box((0.23, 0.005, 0.16), (-0.025, 0.014, 0.015), PAPER)
    # open front flap leaning forward
    v = [(-0.16, 0.02, -0.11), (0.11, 0.02, -0.11), (0.165, -0.055, 0.05), (-0.09, -0.055, 0.05)]
    mesh(
        v + [(x, y + 0.008, z) for x, y, z in v],
        [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)],
        "#ffd966",
    )


@model("identification card")
def id_card():
    card(0.24, 0.155, 0.008, "#b2ebf2", r=0.012)
    y = -0.005
    slab(0, 0.056, 0.236, 0.036, y, "#4a90a4", 0.003)
    card(0.07, 0.086, 0.004, "#e1f5fe", -0.065, -0.018, y)
    ball(0.018, (-0.065, y - 0.003, -0.002), BLUE, scale=(1, 0.25, 1))
    extrude(
        [(-0.093, -0.058), (-0.037, -0.058), (-0.044, -0.03), (-0.065, -0.022), (-0.086, -0.03)],
        0.006,
        BLUE,
        at=(0, y - 0.002, 0),
    )
    for z, x1 in ((0.012, 0.09), (-0.018, 0.065), (-0.048, 0.08)):
        lines(-0.012, x1, [z], y, "#546e7a", 0.009)


def tray(out):
    c, lt = "#e8934f", "#ffcc80"
    box((0.32, 0.24, 0.014), (0, 0, 0.007), c)
    box((0.32, 0.014, 0.06), (0, -0.113, 0.03), c, bevel=0.003)
    box((0.32, 0.014, 0.13), (0, 0.113, 0.065), "#6d4331", bevel=0.003)
    for s in (-1, 1):
        poly_pts = [(-0.12, 0), (0.12, 0), (0.12, 0.13), (-0.12, 0.06)]
        x = s * 0.153
        v = [(x + dx, y, z) for dx in (-0.007, 0.007) for y, z in poly_pts]
        mesh(v, [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)], "#a0603c")
        rod((x, -0.115, 0.062), (x, 0.115, 0.13), 0.008, lt)
    rod((-0.16, -0.113, 0.062), (0.16, -0.113, 0.062), 0.008, lt)
    card(0.09, 0.02, 0.006, lt, 0, 0.035, -0.121)
    if out:
        for i in range(3):
            box((0.25, 0.18, 0.008), (0.004 * (i % 2), 0, 0.018 + i * 0.008), ("#ffffff", "#eceff1")[i % 2])
        arrow(0, 0.19, 0.055, 0.0, False)
        rod((0, 0, 0.035), (0, 0, 0.15), 0.004, RED)
    else:
        for i, x in enumerate((-0.008, 0.008, 0.0)):
            box((0.24, 0.17, 0.006), (x, -0.004 * i, 0.017 + i * 0.008), ("#ffffff", "#dfe6ea")[i % 2])
        arrow(0, 0.178, 0.055, 0.108, True)  # its tip rests on the back wall


@model("inbox tray")
def inbox():
    tray(False)


@model("outbox tray")
def outbox():
    tray(True)


@model("label")
def label():
    # a price tag: pointed end, hole, string and two lines of writing
    def turn(u, w):
        a = math.radians(-20)
        return (u * math.cos(a) - w * math.sin(a), u * math.sin(a) + w * math.cos(a))

    out = [turn(*p) for p in ((-0.09, 0.0), (-0.045, 0.048), (0.1, 0.048), (0.1, -0.048), (-0.045, -0.048))]
    extrude(out, 0.008, "#ffd08a", bevel=0.002)
    for w, a, b in ((0.016, -0.02, 0.078), (-0.016, -0.02, 0.055)):
        p, q = turn(a, w), turn(b, w)
        rod((p[0], -0.0045, p[1]), (q[0], -0.0045, q[1]), 0.0045, "#6d4c41")
    hx, hz = turn(-0.055, 0.0)
    torus(0.01, 0.0035, (hx, -0.005, hz), "#8d5a3b", axis="y")
    string = [
        (hx, -0.007, hz),
        (hx - 0.035, -0.006, hz + 0.012),
        (hx - 0.062, -0.004, hz + 0.05),
        (hx - 0.045, 0, hz + 0.082),
        (hx - 0.015, 0.004, hz + 0.062),
        (hx - 0.012, 0.006, hz + 0.025),
        (hx, 0.004, hz),
    ]
    tube(string, 0.0028, "#e53935", 6)


def clip(cx, cz, ang, colour, y=0.0, s=1.0):
    pts = [(0.008, -0.01), (0.008, 0.028)]
    pts += [
        (-0.001 + 0.009 * math.cos(math.radians(a)), 0.028 + 0.009 * math.sin(math.radians(a)))
        for a in range(30, 180, 30)
    ]
    pts += [(-0.01, -0.03)]
    pts += [
        (0.003 + 0.013 * math.cos(math.radians(a)), -0.03 + 0.013 * math.sin(math.radians(a)))
        for a in range(210, 360, 30)
    ]
    pts += [(0.016, 0.036)]
    pts += [
        (0.0005 + 0.0155 * math.cos(math.radians(a)), 0.036 + 0.0155 * math.sin(math.radians(a)))
        for a in range(30, 180, 30)
    ]
    pts += [(-0.015, -0.012)]
    c, sn = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    tube([(cx + s * (x * c + z * sn), y, cz + s * (-x * sn + z * c)) for x, z in pts], 0.0022 * s, colour, 8, metal=0.5)


@model("paperclip")
def paperclip():
    clip(0, 0, -38, "#5b9bb0", s=1.0)


@model("linked paperclips")
def linked():
    clip(-0.015, -0.008, 35, "#4a8da3", 0.0)
    clip(0.017, 0.006, 35, "#8cc3d4", 0.002)


@model("memo")
def memo():
    sheet_frame(0.19, 0.25)
    y = -0.004
    for k, (z, x1) in enumerate(
        ((0.09, 0.0), (0.055, 0.01), (0.02, 0.0), (-0.015, -0.01), (-0.05, -0.02), (-0.085, -0.02))
    ):
        tube([(-0.07 + (x1 + 0.07) * i / 12, y, z + 0.004 * math.sin(i * 2.1 + k)) for i in range(13)], 0.0025, GREY, 5)

    def f():
        cyl(0.017, 0.14, (0, 0, 0), "#ffc107", sides=6)
        cyl(0.017, 0.018, (0, 0, 0.078), "#90caca", sides=14)
        cyl(0.017, 0.028, (0, 0, 0.099), "#ef6c75", sides=14, bevel=0.004)
        cyl(0.005, 0.03, (0, 0, -0.084), "#ffe0a3", r2=0.017, sides=6)
        cyl(0.0005, 0.016, (0, 0, -0.106), INK, r2=0.0053, sides=6)

    import bpy

    before = set(bpy.context.scene.objects)
    lean(f, 36)
    for o in set(bpy.context.scene.objects) - before:
        o.location = (0.05, -0.022, -0.005)


@model("musical score")
def score():
    sheet_frame(0.3, 0.24, colour=GREY)
    y = -0.004
    for z in (-0.056, -0.028, 0.0, 0.028, 0.056):
        lines(-0.13, 0.13, [z], y, DGREY, 0.0045)
    # treble clef
    pts = [
        (-0.008, -0.078),
        (-0.022, -0.09),
        (-0.008, -0.1),
        (0.006, -0.088),
        (0.003, -0.05),
        (-0.008, 0.01),
        (-0.014, 0.065),
        (-0.002, 0.098),
        (0.012, 0.085),
        (0.008, 0.058),
        (-0.018, 0.028),
        (-0.036, -0.004),
        (-0.028, -0.038),
        (0.0, -0.05),
        (0.028, -0.038),
        (0.032, -0.012),
        (0.012, 0.004),
        (-0.01, -0.006),
        (-0.012, -0.022),
        (0.002, -0.03),
    ]
    tube([(x - 0.06, y - 0.006, z) for x, z in pts], 0.0065, INK)
    for x, z in ((0.025, -0.028), (0.085, 0.014)):
        ball(0.016, (x, y - 0.002, z), INK, scale=(1.2, 0.4, 0.85), rot=(0, -20, 0))
        line((x + 0.016, z), (x + 0.016, z + 0.075), 0.0035, INK, y - 0.003)
    line((0.041, 0.047), (0.101, 0.089), 0.008, INK, y - 0.003)


@model("newspaper")
def newspaper():
    box((0.33, 0.012, 0.24), (0, 0.01, -0.006), "#cfd8dc", bevel=0.004)
    box((0.32, 0.012, 0.24), (0, 0, 0), "#eeeeee", bevel=0.003)
    y = -0.007
    lines(-0.14, 0.14, [0.096], y, DGREY, 0.02)
    cyl(0.022, 0.004, (0, y, 0.096), WHITE, axis="y")
    torus(0.015, 0.0025, (0, y - 0.002, 0.096), DGREY, axis="y")
    lines(-0.14, 0.14, [0.064], y, GREY, 0.01)
    lines(-0.14, -0.01, [0.04 - i * 0.016 for i in range(4)], y)
    slab(-0.075, -0.064, 0.13, 0.08, y, "#b0bec5")
    for x, z, w, h in ((-0.1, -0.055, 0.04, 0.025), (-0.085, -0.082, 0.02, 0.03), (-0.04, -0.06, 0.045, 0.03)):
        ball(0.5, (x, y - 0.001, z), "#607d8b", scale=(w, 0.003, h), sides=10)
    lines(0.01, 0.14, [0.04 - i * 0.017 for i in range(9)], y)


@model("package")
def package():
    box((0.3, 0.26, 0.22), (0, 0, 0.11), "#b9854f", bevel=0.004)
    box((0.302, 0.262, 0.014), (0, 0, 0.218), "#dba56a", bevel=0.003)
    box((0.07, 0.264, 0.004), (0, 0, 0.227), "#ffe0b2")
    box((0.07, 0.004, 0.08), (0, -0.132, 0.19), "#ffe0b2")
    for x in (-0.115, -0.08):
        arrow(x, 0.05, 0.015, -0.131, False, "#5d4037")
    lines(-0.135, -0.062, [0.025], -0.131, "#5d4037", 0.007)
    box((0.07, 0.004, 0.045), (0.08, -0.131, 0.055), "#eceff1")


@model("page facing up")
def page_up():
    f = [(-0.095, -0.13), (0.095, -0.13), (0.095, 0.085), (0.05, 0.13), (-0.095, 0.13)]
    extrude(f, 0.006, LBLUE)
    poly([(u * 0.93, v * 0.95) for u, v in f], -0.003, PAPER)
    poly([(0.047, 0.127), (0.047, 0.082), (0.093, 0.082)], -0.006, "#90caf9", 0.004)
    lines(-0.062, 0.062, [0.05 - i * 0.033 for i in range(5)], -0.005)


@model("page with curl")
def page_curl():
    sheet_frame(0.18, 0.24, 0, 0.012)
    lines(-0.06, 0.06, [0.095 - i * 0.03 for i in range(4)], -0.004)
    lines(-0.06, 0.02, [-0.025], -0.004)
    # bottom edge rolled forward and up, running wider to the right
    cyl(0.022, 0.2, (0.012, -0.018, -0.108), "#64b5f6", axis="x", sides=20)
    for x in (-0.089, 0.113):
        torus(0.012, 0.003, (x, -0.018, -0.108), PAPER, axis="x")


@model("placard")
def placard():
    box((0.05, 0.03, 0.5), (0, 0.015, 0.25), "#b9855f", bevel=0.004)
    box((0.44, 0.025, 0.3), (0, -0.01, 0.4), "#f0f0f0", bevel=0.006)
    text("HELLO!", 0.105, 0.006, (0, -0.025, 0.44), "#d32f2f")
    for z, w in ((0.355, 0.34), (0.31, 0.26)):
        box((w, 0.004, 0.02), (0, -0.0235, z), "#455a64")


@model("postbox")
def postbox():
    box((0.05, 0.05, 0.16), (0, 0, 0.07), "#607d8b")
    box((0.3, 0.2, 0.36), (0, 0, 0.32), "#e53935", bevel=0.012)
    box((0.33, 0.23, 0.05), (0, 0, 0.515), "#c62828", bevel=0.018)
    box((0.24, 0.02, 0.025), (0, -0.1, 0.43), "#5d1010")
    box((0.25, 0.012, 0.13), (0, -0.102, 0.23), "#b71c1c", bevel=0.004)
    # letter going into the slot
    box((0.19, 0.008, 0.11), (0, -0.113, 0.375), PAPER)
    for a, b in (
        ((-0.09, 0.425), (0, 0.365)),
        ((0.09, 0.425), (0, 0.365)),
        ((-0.09, 0.325), (0.09, 0.325)),
        ((-0.09, 0.325), (-0.09, 0.425)),
        ((0.09, 0.325), (0.09, 0.425)),
    ):
        line(a, b, 0.005, LBLUE, -0.117)


@model("pushpin")
def pushpin():
    # the classic push pin, leaning, its point stuck in a scrap of paper
    red, dark = "#f44336", "#d32f2f"
    lean = math.radians(28)

    def part(profile, colour, metal=0.0):
        o = lathe(profile, colour, sides=24, metal=metal)
        o.rotation_euler = (0, lean, 0)

    part([(0, 0.0), (0.0022, 0.012), (0.0022, 0.034), (0, 0.034)], "#90a4ae", 0.6)
    part([(0, 0.032), (0.019, 0.032), (0.019, 0.04), (0.012, 0.043), (0, 0.043)], red)
    part([(0, 0.041), (0.0105, 0.041), (0.0085, 0.055), (0.0105, 0.07), (0, 0.07)], dark)
    part([(0, 0.069), (0.015, 0.069), (0.016, 0.077), (0.013, 0.081), (0, 0.081)], red)
    box((0.07, 0.05, 0.002), (0.004, 0, 0.0), "#fafafa")


@model("receipt")
def receipt():
    w = 0.07
    xs = [-w + i * w / 6 for i in range(13)]
    top = [(x, 0.15 if i % 2 else 0.133) for i, x in enumerate(xs)]
    bot = [(x, -0.15 if i % 2 else -0.133) for i, x in enumerate(xs)]
    out = bot + top[::-1]
    extrude(out, 0.004, "#64b5f6")
    poly([(u * 0.91, v * 0.95) for u, v in out], -0.002, PAPER)
    y = -0.0035
    cyl(0.017, 0.003, (0, y, 0.095), "#64b5c8", axis="y")
    lines(-0.048, 0.048, [0.055, 0.032], y, "#90a4ae", 0.007)
    for z in (0.002, -0.022, -0.046):
        lines(-0.048, 0.006, [z], y, "#90a4ae", 0.007)
        lines(0.026, 0.048, [z], y, "#90a4ae", 0.007)
    for i in range(10):
        slab(-0.045 + i * 0.01, -0.075, 0.005, 0.005, y, DGREY)
    lines(0.0, 0.048, [-0.1], y, DGREY, 0.009)


@model("roll of paper")
def paper_roll():
    lathe([(0.018, 0), (0.06, 0), (0.06, 0.11), (0.018, 0.11), (0.018, 0)], "#eceff1", sides=32)
    lathe([(0.0165, 0.004), (0.02, 0.004), (0.02, 0.112), (0.0165, 0.112), (0.0165, 0.004)], "#5b8c99", sides=24)
    for r in (0.033, 0.047):
        torus(r, 0.0012, (0, 0, 0.11), GREY, sides=32)
    # loose end peeling off the front
    pts = [(0.06 * math.sin(math.radians(a)), -0.061 * math.cos(math.radians(a))) for a in range(-10, 46, 8)]
    pts += [(0.058, -0.052), (0.078, -0.058)]
    v = [(x, y - dy, z) for x, y in pts for z, dy in ((0.002, 0), (0.108, 0))]
    n = len(pts)
    mesh(
        v + [(x, y - 0.003, z) for x, y, z in v],
        [
            f
            for i in range(n - 1)
            for a in [2 * i]
            for f in [
                (a, a + 2, a + 3, a + 1),
                (a + 2 * n, a + 1 + 2 * n, a + 3 + 2 * n, a + 2 + 2 * n),
                (a, a + 2 * n, a + 2 + 2 * n, a + 2),
                (a + 1, a + 3, a + 3 + 2 * n, a + 1 + 2 * n),
            ]
        ]
        + [(0, 1, 1 + 2 * n, 2 * n), (2 * n - 2, 4 * n - 2, 4 * n - 1, 2 * n - 1)],
        WHITE,
    )


@model("rolled-up newspaper")
def rolled():
    def f():
        cyl(0.045, 0.3, (0, 0, 0), "#e8e8e8", sides=24)
        for z in (-0.15, 0.15):
            for r in (0.014, 0.027, 0.039):
                torus(r, 0.003, (0, 0, z), "#78909c", sides=24)
        for z in (-0.03, -0.015):
            torus(0.047, 0.004, (0, 0, z), "#c98d5b")
        # printed columns round the front
        for z0 in (0.085, -0.095):
            for a in range(-60, 61, 20):
                t = math.radians(a)
                box((0.009, 0.004, 0.07), (0.045 * math.sin(t), -0.045 * math.cos(t), z0), "#90a4ae", rot=(0, 0, a))
        box((0.05, 0.006, 0.02), (0, -0.045, 0.033), "#455a64")
        # outer flap edge
        box((0.006, 0.012, 0.3), (0.036, -0.03, 0), "#bdbdbd", rot=(0, 0, 50))

    lean(f, -55)


@model("scroll")
def scroll():
    box((0.17, 0.006, 0.23), (0, 0, 0), "#ffdda8")
    for z, x in ((0.125, 0.0), (-0.125, 0.012)):
        cyl(0.024, 0.19, (x, -0.008, z), "#f3c583", axis="x", sides=20)
        for s in (-1, 1):
            cyl(0.014, 0.02, (x + s * 0.103, -0.008, z), BROWN, axis="x")
            ball(0.015, (x + s * 0.114, -0.008, z), "#6d4326", sides=10)
    for k, z in enumerate([0.075 - i * 0.025 for i in range(7)]):
        tube(
            [
                (-0.062 + 0.12 * i / 14 - (0.02 if k == 6 else 0) * i / 14, -0.004, z + 0.0025 * math.sin(i * 2.3 + k))
                for i in range(15)
            ],
            0.0025,
            "#b08a5a",
            5,
        )


@model("spiral notepad")
def notepad():
    box((0.17, 0.02, 0.22), (0, 0.004, 0), "#4fa8c8", bevel=0.003)
    box((0.166, 0.018, 0.214), (0, -0.002, -0.001), PAPER, bevel=0.002)
    lines(-0.083, 0.083, [0.065 - i * 0.027 for i in range(6)], -0.011, "#81c7e8", 0.0035)
    poly([(0.083, -0.065), (0.083, -0.108), (0.035, -0.108)], -0.012, "#b0bec5", 0.003)
    for i in range(6):
        x = -0.065 + i * 0.026
        for dx in (-0.004, 0.004):
            torus(0.017, 0.0026, (x + dx, -0.002, 0.11), "#3d8fa6", axis="x", sides=16, metal=0.4)
