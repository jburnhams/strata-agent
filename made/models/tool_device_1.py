import itertools
import math

from kit import arc, ball, box, cyl, extrude, lathe, mesh, model, rod, star_outline, text, torus, tube

PI = math.pi


def circle(r, n=32, cx=0.0, cy=0.0, sx=1.0, sy=1.0):
    return [(cx + r * sx * math.cos(2 * PI * i / n), cy + r * sy * math.sin(2 * PI * i / n)) for i in range(n)]


def band(outer, inner, depth, colour, at=(0, 0, 0), plane="xz", metal=0.0):
    """A solid between two closed outlines with the same number of points (a slab with a hole)."""
    n, d = len(outer), depth / 2
    to3 = (
        (lambda p, w: (p[0] + at[0], w + at[1], p[1] + at[2]))
        if plane == "xz"
        else (lambda p, w: (p[0] + at[0], p[1] + at[1], w + at[2]))
    )
    v = (
        [to3(p, -d) for p in outer]
        + [to3(p, -d) for p in inner]
        + [to3(p, d) for p in outer]
        + [to3(p, d) for p in inner]
    )
    f = []
    for i in range(n):
        j = (i + 1) % n
        f += [
            (i, j, n + j, n + i),
            (2 * n + i, 3 * n + i, 3 * n + j, 2 * n + j),
            (i, 2 * n + i, 2 * n + j, j),
            (n + i, n + j, 3 * n + j, 3 * n + i),
        ]
    return mesh(v, f, colour, metal=metal)


def disc(r, depth, at, colour, sides=24, metal=0.0):
    """A disc facing the front."""
    return cyl(r, depth, at, colour, axis="y", sides=sides, metal=metal)


@model("abacus")
def abacus():
    wood = "#8d5a44"
    for x in (-0.14, 0.14):
        box((0.025, 0.035, 0.34), (x, 0, 0.17), wood, bevel=0.004)
    for z in (0.012, 0.328, 0.25):
        box((0.29, 0.035, 0.022), (0, 0, z), wood, bevel=0.003)
    for i in range(5):
        x = -0.096 + i * 0.048
        rod((x, 0, 0.012), (x, 0, 0.328), 0.004, "#d7a86e")
        for z in (0.035, 0.058, 0.081, 0.104, 0.165, 0.29, 0.313 if i % 2 else 0.268):
            lathe(
                [(0, -0.011), (0.008, -0.011), (0.022, 0), (0.008, 0.011), (0, 0.011)],
                "#d32f2f",
                at=(x, 0, z),
                sides=12,
            )


@model("accordion")
def accordion():
    red = "#e64a19"
    n = 12

    # fanned bellows: folds spread wider at the top
    def pt(i, z):
        t = i / n
        a = math.radians(-18 + 36 * t)
        r = 0.20 + z
        return (r * math.sin(a), r * math.cos(a) - 0.20)

    for i in range(n):
        depth = 0.075 if i % 2 else 0.06
        x0, z0 = pt(i, 0.0)
        x1, z1 = pt(i + 1, 0.0)
        x2, z2 = pt(i + 1, 0.24)
        x3, z3 = pt(i, 0.24)
        extrude([(x0, z0), (x1, z1), (x2, z2), (x3, z3)], depth * 2, "#ffcc80" if i % 2 else "#bf360c")
    for side, a in ((-1, -18), (1, 18)):
        r = 0.32
        a_r = math.radians(a)
        cx, cz = r * math.sin(a_r) + side * 0.033, r * math.cos(a_r) - 0.20
        box((0.075, 0.175, 0.28), (cx, 0, cz), red, bevel=0.012, rot=(0, a, 0))
        ux, uz = math.sin(a_r), math.cos(a_r)
        vx, vz = math.cos(a_r), -math.sin(a_r)
        if side < 0:
            box((0.05, 0.012, 0.23), (cx, -0.09, cz), "#fafafa", rot=(0, a, 0))
            for k in range(9):
                d = -0.1 + k * 0.025
                box((0.052, 0.004, 0.003), (cx + ux * d, -0.097, cz + uz * d), "#424242", rot=(0, a, 0))
                if k % 7 not in (2, 6):
                    box(
                        (0.028, 0.012, 0.012),
                        (cx + ux * (d + 0.012) + vx * 0.012, -0.099, cz + uz * (d + 0.012) + vz * 0.012),
                        "#212121",
                        rot=(0, a, 0),
                    )
        else:
            for k in range(6):
                for j in range(3):
                    d, e = -0.085 + k * 0.034, -0.018 + j * 0.018
                    ball(0.007, (cx + ux * d + vx * e, -0.09, cz + uz * d + vz * e), "#fafafa", sides=8)


@model("adhesive bandage")
def adhesive_bandage():
    def stadium(h, r):
        return [(h + r * math.cos(t), r * math.sin(t)) for t in [-PI / 2 + PI * i / 12 for i in range(13)]] + [
            (-h + r * math.cos(t), r * math.sin(t)) for t in [PI / 2 + PI * i / 12 for i in range(13)]
        ]

    a = math.radians(35)

    def turn(u, v):
        return (u * math.cos(a) - v * math.sin(a), u * math.sin(a) + v * math.cos(a) + 0.05)

    extrude([turn(*p) for p in stadium(0.05, 0.022)], 0.006, "#dba97a", bevel=0.001)
    extrude(
        [turn(u, v) for u, v in ((-0.02, -0.018), (0.02, -0.018), (0.02, 0.018), (-0.02, 0.018))],
        0.004,
        "#fff3e0",
        at=(0, -0.004, 0),
    )
    for s in (-1, 1):
        for du in (0.032, 0.045, 0.058):
            for dv in (-0.011, 0, 0.011):
                x, z = turn(s * du, dv)
                disc(0.0028, 0.002, (x, -0.0035, z), "#8d5a44", sides=8)


@model("alembic")
def alembic():
    glass = "#b3e5fc"
    # round flask with visible purple liquid in its lower half
    R, zc = 0.08, 0.19
    lathe(
        [(0, zc - R)]
        + [(R * math.cos(math.radians(a)), zc + R * math.sin(math.radians(a))) for a in range(-70, 1, 14)]
        + [(0, zc)],
        "#8e24aa",
    )
    lathe(
        [(R, zc)]
        + [(R * math.cos(math.radians(a)), zc + R * math.sin(math.radians(a))) for a in range(14, 90, 15)]
        + [(0, zc + R)],
        glass,
    )
    torus(R, 0.004, (0, 0, zc), "#ce93d8")
    tube(
        [(0.03, 0, 0.255), (0.07, 0, 0.268), (0.115, 0, 0.245), (0.17, 0, 0.17), (0.2, 0, 0.13)],
        [0.033, 0.028, 0.022, 0.012, 0.01],
        glass,
    )
    torus(0.06, 0.008, (0, 0, 0.133), "#546e7a")
    for k in range(3):
        a = math.radians(90 + 120 * k + 180)
        rod(
            (0.058 * math.cos(a), 0.058 * math.sin(a), 0.135),
            (0.11 * math.cos(a), 0.11 * math.sin(a), 0.0),
            0.008,
            "#546e7a",
        )


@model("anchor")
def anchor():
    c = "#607d8b"
    torus(0.09, 0.028, (0, 0, 0.93), c, axis="y", metal=0.4)
    rod((0, 0, 0.1), (0, 0, 0.84), 0.04, c, metal=0.4)
    rod((-0.22, 0, 0.7), (0.22, 0, 0.7), 0.032, c, metal=0.4)
    for s in (-1, 1):
        ball(0.045, (s * 0.22, 0, 0.7), c, metal=0.4)
    tube(arc((0, 0, 0.42), 0.34, 195, 345, "xz", 24), 0.045, c, metal=0.4)
    for s in (-1, 1):
        a = math.radians(270 + s * 75)
        x, z = 0.34 * math.cos(a), 0.42 + 0.34 * math.sin(a)
        extrude([(x - s * 0.1, z - 0.02), (x + s * 0.06, z + 0.16), (x + s * 0.09, z - 0.07)], 0.06, c, metal=0.4)
    ball(0.065, (0, 0, 0.09), c, metal=0.4)


@model("artist palette")
def artist_palette():
    n = 40
    outer, inner = [], []
    hx, hz = 0.075, -0.005
    for i in range(n):
        t = 2 * PI * i / n
        notch = 1 - 0.2 * math.exp(-(((math.atan2(math.sin(t + 0.75), math.cos(t + 0.75))) / 0.25) ** 2))
        outer.append((0.17 * math.cos(t) * notch, 0.135 * math.sin(t) * notch))
        inner.append((hx + 0.028 * math.cos(t), hz + 0.025 * math.sin(t)))
    band(outer, inner, 0.018, "#e0a45c", at=(0, 0, 0.135))
    for x, z, c in (
        (-0.105, 0.01, "#1e88e5"),
        (-0.09, 0.065, "#e53935"),
        (-0.02, 0.09, "#fdd835"),
        (0.065, 0.07, "#43a047"),
        (-0.055, -0.06, "#fafafa"),
        (0.025, -0.08, "#8e24aa"),
    ):
        ball(0.027, (x, -0.009, 0.135 + z), c, scale=(1, 0.45, 0.9), sides=12)


@model("balance scale")
def balance_scale():
    c, p = "#4e8394", "#b0bec5"
    lathe(
        [(0, 0), (0.11, 0), (0.11, 0.015), (0.06, 0.035), (0.025, 0.05), (0.016, 0.09), (0.016, 0.38), (0, 0.38)],
        c,
        metal=0.3,
    )
    tube([(-0.19, 0, 0.345), (-0.09, 0, 0.375), (0, 0, 0.36), (0.09, 0, 0.375), (0.19, 0, 0.345)], 0.01, c, metal=0.3)
    ball(0.03, (0, 0, 0.36), c, metal=0.3)
    ball(0.018, (0, 0, 0.395), c, metal=0.3)
    for s in (-1, 1):
        x = s * 0.19
        ball(0.014, (x, 0, 0.345), c)
        for k in range(3):
            a = 2 * PI * k / 3 + PI / 2
            rod((x, 0, 0.345), (x + 0.07 * math.cos(a), 0.07 * math.sin(a), 0.14), 0.003, "#546e7a", sides=6)
        lathe(
            [(0, 0.11), (0.04, 0.113), (0.082, 0.14), (0.074, 0.14), (0.038, 0.122), (0, 0.12)],
            p,
            at=(x, 0, 0),
            metal=0.5,
        )


@model("banjo")
def banjo():
    wood = "#8d5a44"
    disc(0.17, 0.08, (0, 0, 0.17), wood, sides=32)
    disc(0.145, 0.012, (0, -0.042, 0.17), "#fff3e0", sides=32)
    torus(0.152, 0.012, (0, -0.045, 0.17), "#cfd8dc", axis="y", sides=32, metal=0.7)
    box((0.05, 0.025, 0.46), (0, -0.04, 0.54), wood)
    box((0.036, 0.006, 0.46), (0, -0.054, 0.54), "#4e342e")
    for z in range(8):
        box((0.04, 0.004, 0.005), (0, -0.058, 0.36 + z * 0.05), "#eceff1")
    extrude([(-0.028, 0.76), (0.028, 0.76), (0.045, 0.9), (0, 0.92), (-0.045, 0.9)], 0.028, wood, at=(0, -0.04, 0))
    for z in (0.8, 0.86):
        for s in (-1, 1):
            rod((s * 0.03, -0.04, z), (s * 0.075, -0.04, z), 0.006, "#cfd8dc")
            ball(0.012, (s * 0.078, -0.04, z), "#eceff1", sides=8)
    box((0.08, 0.015, 0.016), (0, -0.056, 0.12), "#4e342e")
    box((0.035, 0.012, 0.06), (0, -0.056, 0.055), "#cfd8dc")
    for x in (-0.012, -0.004, 0.004, 0.012):
        rod((x, -0.066, 0.06), (x, -0.062, 0.81), 0.0014, "#eceff1", sides=4)


@model("battery")
def battery():
    g = "#8bc34a"
    cyl(0.0125, 0.045, (0, 0, 0.0225), g, sides=24, bevel=0.0015)
    cyl(0.0122, 0.004, (0, 0, 0.0462), "#cfd8dc", sides=24, metal=0.8)
    cyl(0.0045, 0.004, (0, 0, 0.0495), "#cfd8dc", metal=0.8)
    cyl(0.0122, 0.002, (0, 0, 0.0005), "#cfd8dc", sides=24, metal=0.8)
    for a in (0, 180):  # plus and minus on front and back
        s = -1 if a == 0 else 1
        y = s * 0.0126
        box((0.011, 0.0012, 0.0032), (0, y, 0.033), "#ffffff")
        box((0.0032, 0.0012, 0.011), (0, y, 0.033), "#ffffff")
        box((0.011, 0.0012, 0.0032), (0, y, 0.012), "#ffffff")


@model("bell")
def bell():
    y = "#ffc928"
    lathe(
        [
            (0.068, 0.012),
            (0.09, 0),
            (0.094, 0.01),
            (0.07, 0.03),
            (0.056, 0.07),
            (0.05, 0.115),
            (0.038, 0.145),
            (0.018, 0.158),
            (0, 0.16),
        ],
        y,
        sides=28,
        metal=0.35,
    )
    lathe([(0, 0.02), (0.07, 0.012)], "#4e342e", sides=28)
    ball(0.02, (0, 0, 0.004), "#e0a100", metal=0.35)
    rod((0, 0, 0.004), (0, 0, 0.03), 0.006, "#e0a100")
    torus(0.018, 0.007, (0, 0, 0.172), "#e0a100", axis="y", metal=0.35)


@model("bellhop bell")
def bellhop_bell():
    lathe([(0, 0), (0.07, 0), (0.07, 0.014), (0.062, 0.022), (0, 0.022)], "#8d5a44", sides=28)
    lathe(
        [
            (0, 0.02),
            (0.057, 0.02),
            (0.062, 0.028),
            (0.055, 0.03),
            (0.052, 0.05),
            (0.038, 0.068),
            (0.018, 0.078),
            (0, 0.08),
        ],
        "#ffc928",
        sides=28,
        metal=0.35,
    )
    cyl(0.006, 0.022, (0, 0, 0.088), "#b8860b")
    ball(0.013, (0, 0, 0.102), "#ffc928", scale=(1, 1, 0.75), metal=0.35)


@model("bomb")
def bomb():
    ball(0.1, (0, 0, 0.1), "#3c3c3c", sides=24)
    cyl(0.035, 0.04, (0.055, 0, 0.183), "#555555", rot=(0, 35, 0))
    tube([(0.062, 0, 0.195), (0.085, 0, 0.228), (0.115, 0, 0.238), (0.14, 0, 0.228)], 0.007, "#bc8f5f")
    for r, d, c in ((0.052, 0.012, "#fb8c00"), (0.03, 0.02, "#fdd835")):
        extrude(star_outline(8, r, r * 0.45), d, c, at=(0.142, 0, 0.228))


@model("brick")
def brick():
    w, d, h = 0.215, 0.1025, 0.065
    box((w, d, h), (0, 0, h / 2), "#d2492a", bevel=0.004)
    # frogs / core holes on top, mortar speckles on the faces
    for x in (-0.06, 0, 0.06):
        cyl(0.02, 0.002, (x, 0, h + 0.0002), "#7f2410", sides=16)
    for x, z, y in ((-0.08, 0.02, -1), (-0.03, 0.048, -1), (0.04, 0.025, -1), (0.085, 0.045, -1), (0.0, 0.015, -1)):
        ball(0.004, (x, y * d / 2, z), "#a8361c", scale=(1, 0.3, 0.7), sides=8)


@model("calculator")
def calculator():
    box((0.09, 0.018, 0.14), (0, 0, 0.07), "#263238", bevel=0.007)
    box((0.074, 0.004, 0.028), (0, -0.0095, 0.115), "#e8f5e9")
    text("1234", 0.018, 0.001, (0.008, -0.012, 0.115), "#263238")
    for r, c in enumerate(("#42a5f5", "#66bb6a", "#fdd835", "#fb8c00")):
        for k in range(4):
            box((0.015, 0.008, 0.015), (-0.028 + k * 0.0187, -0.01, 0.083 - r * 0.021), c, bevel=0.002)


def camera_body():
    silver, dark = "#b0bec5", "#263238"
    box((0.14, 0.05, 0.062), (0, 0, 0.031), dark, bevel=0.006)
    box((0.142, 0.052, 0.026), (0, 0, 0.073), silver, bevel=0.005)
    box((0.03, 0.012, 0.014), (-0.005, -0.025, 0.073), "#fff3c4")
    box((0.022, 0.012, 0.016), (0.046, -0.025, 0.073), "#37474f")
    cyl(0.009, 0.01, (-0.045, 0, 0.09), "#546e7a")
    cyl(0.012, 0.008, (0.048, 0, 0.089), "#78909c")
    disc(0.037, 0.026, (0, -0.034, 0.04), "#cfd8dc", metal=0.6)
    disc(0.03, 0.02, (0, -0.045, 0.04), dark)
    disc(0.019, 0.006, (0, -0.055, 0.04), "#2f7d91")
    ball(0.005, (-0.006, -0.058, 0.047), "#e1f5fe", scale=(1, 0.3, 1), sides=8)


@model("camera")
def camera():
    camera_body()


@model("camera with flash")
def camera_with_flash():
    camera_body()
    box((0.034, 0.028, 0.03), (-0.018, 0, 0.1), "#37474f", bevel=0.004)
    box((0.028, 0.004, 0.022), (-0.018, -0.015, 0.102), "#ffffff")
    for r, y, c in ((0.047, -0.019, "#fb8c00"), (0.029, -0.022, "#ffeb3b")):
        extrude(star_outline(8, r, r * 0.45), 0.004, c, at=(-0.018, y, 0.11))


@model("carpentry saw")
def carpentry_saw():
    # blade runs left (toe) to right (handle), teeth downward
    teeth = []
    n = 16
    for i in range(n):
        x = -0.3 + i * 0.4 / n
        z = 0.045 - 0.045 * i / n
        teeth += [(x, z), (x + 0.4 / n * 0.75, z - 0.02)]
    extrude([*teeth, (0.1, 0.0), (0.12, 0.11), (-0.3, 0.085)], 0.004, "#cfe0e6", metal=0.4)
    outer = [
        (0.09, -0.015),
        (0.16, -0.02),
        (0.21, -0.04),
        (0.235, -0.01),
        (0.215, 0.04),
        (0.23, 0.11),
        (0.19, 0.145),
        (0.1, 0.125),
    ]
    inner = [
        (0.13, 0.03),
        (0.155, 0.025),
        (0.175, 0.025),
        (0.188, 0.04),
        (0.185, 0.065),
        (0.185, 0.085),
        (0.17, 0.095),
        (0.14, 0.085),
    ]
    band(outer, inner, 0.028, "#c77f45")
    for x, z in ((0.108, 0.015), (0.112, 0.095)):
        disc(0.008, 0.034, (x, 0, z), "#eceff1", sides=10, metal=0.6)


@model("chains")
def chains():
    c = "#6f97a8"
    # one chain hanging in a U: two straight runs joined by a bend of links
    R, top, mid, step = 0.09, 0.36, 0.11, 0.066
    run, bend = top - mid, PI * R
    total = 2 * run + bend
    n = round(total / step)

    def at(d):
        if d < run:
            return (-R, top - d)
        if d < run + bend:
            a = PI + (d - run) / R
            return (R * math.cos(a), mid + R * math.sin(a))
        return (R, mid + d - run - bend)

    path = [at(total * i / n) for i in range(n + 1)]
    for i, (cx, cz) in enumerate(path):
        a, b = path[max(i - 1, 0)], path[min(i + 1, len(path) - 1)]
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        ux, uz = math.cos(ang), math.sin(ang)
        pts = [(0.018 + 0.024 * math.cos(t), 0.024 * math.sin(t)) for t in [-PI / 2 + PI * k / 8 for k in range(9)]]
        pts += [(-u, -v) for u, v in pts]
        if i % 2 == 0:
            p3 = [(cx + u * ux - v * uz, 0, cz + u * uz + v * ux) for u, v in pts]
        else:
            p3 = [(cx + u * ux, v, cz + u * uz) for u, v in pts]
        tube(p3, 0.009, c, closed=True, metal=0.5)


@model("clamp")
def clamp():
    c, s = "#5f8595", "#90a4ae"
    frame = [(0.06, 0.25), (-0.04, 0.26), (-0.075, 0.23), (-0.075, 0.08), (-0.04, 0.05), (0.055, 0.05)]
    for a, b in itertools.pairwise(frame):
        rod((a[0], 0, a[1]), (b[0], 0, b[1]), 0.022, c, metal=0.4)
    for x, z in frame[1:-1]:
        ball(0.022, (x, 0, z), c, metal=0.4)
    cyl(0.026, 0.022, (0.055, 0, 0.233), c, metal=0.4)
    cyl(0.027, 0.04, (0.055, 0, 0.06), c, metal=0.4)
    rod((0.055, 0, 0.0), (0.055, 0, 0.17), 0.01, s, metal=0.7)
    for i in range(7):
        torus(0.011, 0.003, (0.055, 0, 0.09 + i * 0.011), s, sides=12, metal=0.7)
    cyl(0.025, 0.014, (0.055, 0, 0.175), s, metal=0.7)
    rod((-0.005, 0, 0.008), (0.115, 0, 0.008), 0.006, s, metal=0.7)
    for x in (-0.005, 0.115):
        ball(0.011, (x, 0, 0.008), c, metal=0.4)


@model("clapper board")
def clapper_board():
    black, white = "#37383a", "#fafafa"
    box((0.3, 0.02, 0.17), (0, 0, 0.085), black, bevel=0.003)
    for z in (0.11, 0.075):
        box((0.26, 0.003, 0.005), (0, -0.011, z), white)
    box((0.26, 0.003, 0.005), (0, -0.011, 0.045), white)
    for x in (-0.045, 0.045):
        box((0.005, 0.003, 0.035), (x, -0.011, 0.028), white)

    def stick(ang, z0):
        a = math.radians(ang)

        def t(u, v):
            return (-0.15 + u * math.cos(a) - v * math.sin(a), z0 + u * math.sin(a) + v * math.cos(a))

        extrude([t(0, 0), t(0.3, 0), t(0.3, 0.035), t(0, 0.035)], 0.022, black)
        for i in range(5):
            u = 0.025 + i * 0.058
            extrude([t(u, 0), t(u + 0.028, 0), t(u + 0.05, 0.035), t(u + 0.022, 0.035)], 0.025, white)

    stick(0, 0.168)
    stick(17, 0.203)
    box((0.035, 0.028, 0.06), (-0.145, 0, 0.2), "#90a4ae", bevel=0.004)
    disc(0.006, 0.032, (-0.145, 0, 0.208), "#455a64", sides=10)


@model("computer disk")
def computer_disk():
    box((0.15, 0.01, 0.15), (0, 0, 0.075), "#616161", bevel=0.004)
    n = 36
    ["#b2dfdb"] * n
    for i in range(n):
        d = i * 10
        c = "#c5e1e8"
        if 100 <= d < 130 or 280 <= d < 310:
            c = "#fff9c4"
        if 130 <= d < 150 or 310 <= d < 330:
            c = "#f8bbd0"
        a0, a1 = math.radians(d), math.radians(d + 10)
        extrude(
            [(r * math.cos(a), r * math.sin(a)) for r, a in ((0.022, a0), (0.066, a0), (0.066, a1), (0.022, a1))],
            0.004,
            c,
            at=(0, -0.0062, 0.075),
        )
    band(circle(0.024), circle(0.009), 0.006, "#90a4ae", at=(0, -0.0064, 0.075))
    box((0.042, 0.006, 0.03), (0.055, -0.0085, 0.078), "#eeeeee")


@model("computer mouse")
def computer_mouse():
    w = "#e8e8e8"
    ball(0.05, (0, 0, 0.012), w, scale=(0.66, 1.1, 0.5), sides=24)
    box((0.02, 0.03, 0.008), (0, -0.022, 0.0355), "#bdbdbd", bevel=0.003)
    cyl(0.01, 0.009, (0, -0.022, 0.037), "#424242", axis="x", sides=14)
    for a, b in (((0, -0.054, 0.014), (0, -0.038, 0.031)), ((0, -0.008, 0.0368), (0, 0.004, 0.0372))):
        rod(a, b, 0.0012, "#757575", sides=6)
    tube(
        [
            (-0.031, -0.008, 0.019),
            (-0.018, -0.004, 0.032),
            (0, -0.003, 0.0372),
            (0.018, -0.004, 0.032),
            (0.031, -0.008, 0.019),
        ],
        0.001,
        "#757575",
        sides=6,
    )
    tube([(0, -0.052, 0.012), (0, -0.075, 0.006), (0.008, -0.095, 0.004)], 0.0028, "#9e9e9e")


@model("control knobs")
def control_knobs():
    box((0.18, 0.02, 0.18), (0, 0, 0.09), "#bdbdbd", bevel=0.008)
    for (x, z), a in zip(
        ((-0.042, 0.132), (0.042, 0.132), (-0.042, 0.048), (0.042, 0.048)), (-35, 45, 270, 135), strict=False
    ):
        for i in range(11):
            t = math.radians(-45 + i * 27)
            disc(0.0026, 0.004, (x + 0.037 * math.cos(t), -0.0105, z + 0.037 * math.sin(t)), "#424242", sides=6)
        disc(0.03, 0.014, (x, -0.015, z), "#757575")
        disc(0.023, 0.016, (x, -0.028, z), "#37474f")
        r = math.radians(a if a != 270 else 180)
        box(
            (0.022, 0.004, 0.006),
            (x + 0.011 * math.cos(r), -0.037, z + 0.011 * math.sin(r)),
            "#ffffff",
            rot=(0, -math.degrees(r), 0),
        )


@model("crossed swords")
def crossed_swords():
    for s, y in ((-1, -0.006), (1, 0.006)):
        a = math.radians(90 + s * 43)  # direction from grip to tip
        ux, uz = math.cos(a), math.sin(a)

        def t(u, v, ux=ux, uz=uz):
            return (u * ux - v * uz, 0.4 + u * uz + v * ux)

        extrude(
            [t(-0.2, -0.032), t(0.36, -0.032), t(0.45, 0), t(0.36, 0.032), t(-0.2, 0.032)],
            0.012,
            "#b9cfd8",
            at=(0, y, 0),
            metal=0.5,
        )
        extrude([t(-0.19, -0.005), t(0.36, -0.005), t(0.36, 0.005), t(-0.19, 0.005)], 0.015, "#6f97a8", at=(0, y, 0))
        extrude(
            [t(-0.23, -0.1), t(-0.19, -0.1), t(-0.19, 0.1), t(-0.23, 0.1)], 0.028, "#c9962b", at=(0, y, 0), metal=0.6
        )
        g0, g1, p = t(-0.22, 0), t(-0.37, 0), t(-0.39, 0)
        rod((g0[0], y, g0[1]), (g1[0], y, g1[1]), 0.018, "#8d4a32")
        ball(0.028, (p[0], y, p[1]), "#c9962b", metal=0.6)


@model("crutch")
def crutch():
    c, brown = "#7ea3b5", "#a9714b"
    for s in (-1, 1):
        tube([(s * 0.025, 0, 0.42), (s * 0.04, 0, 0.6), (s * 0.09, 0, 0.98), (s * 0.095, 0, 1.2)], 0.017, c, metal=0.4)
    box((0.25, 0.06, 0.06), (0, 0, 1.22), brown, bevel=0.025)
    rod((-0.07, 0, 0.82), (0.07, 0, 0.82), 0.027, brown)
    box((0.085, 0.045, 0.06), (0, 0, 0.43), c, bevel=0.012)
    rod((0, 0, 0.06), (0, 0, 0.44), 0.022, "#b0bec5", metal=0.6)
    for z in (0.3, 0.36):
        disc(0.009, 0.05, (0, 0, z), "#546e7a", sides=8)
    cyl(0.043, 0.08, (0, 0, 0.04), "#616161", r2=0.028)


@model("desktop computer")
def desktop_computer():
    frame, stand = "#90caf9", "#b0bec5"
    box((0.5, 0.03, 0.31), (0, 0.04, 0.29), frame, bevel=0.008)
    box((0.465, 0.004, 0.275), (0, 0.024, 0.29), "#37474f")
    mesh(
        [(-0.2, 0.0215, 0.19), (-0.13, 0.0215, 0.19), (0.04, 0.0215, 0.41), (-0.03, 0.0215, 0.41)],
        [(0, 1, 2, 3)],
        "#546e7a",
    )
    box((0.06, 0.02, 0.13), (0, 0.05, 0.08), stand)
    lathe([(0, 0), (0.1, 0), (0.09, 0.015), (0, 0.02)], stand, at=(0, 0.045, 0))
    box((0.36, 0.13, 0.018), (0, -0.12, 0.009), "#cfd8dc", bevel=0.005)
    for r in range(4):
        for k in range(12):
            box((0.022, 0.022, 0.008), (-0.154 + k * 0.028, -0.163 + r * 0.028, 0.02), "#fafafa")
    box((0.025, 0.075, 0.012), (0, -0.04, 0.006), "#cfd8dc")


@model("dna")
def dna():
    n, h, R = 48, 0.4, 0.09

    def p(i, phase):
        a = 2 * PI * 1.5 * i / n + phase
        return (R * math.cos(a), R * math.sin(a), 0.02 + h * i / n)

    tube([p(i, 0) for i in range(n + 1)], 0.018, "#00bfa5")
    tube([p(i, PI) for i in range(n + 1)], 0.018, "#e880f0")
    cols = ("#8bc34a", "#3d5afe", "#fdd835", "#ff7043")
    for k, i in enumerate(range(2, n, 3)):
        a, b = p(i, 0), p(i, PI)
        m = (0, 0, a[2])
        rod(a, m, 0.009, cols[k % 4])
        rod(m, b, 0.009, cols[(k + 2) % 4])


@model("drop of blood")
def drop_of_blood():
    R = 0.05
    prof = [(0, 0)] + [(R * math.cos(math.radians(a)), R + R * math.sin(math.radians(a))) for a in range(-75, 31, 15)]
    prof += [(0.031, 0.099), (0.019, 0.118), (0.009, 0.135), (0, 0.15)]
    lathe(prof, "#e53935", sides=28)


@model("drum")
def drum():
    cyl(0.17, 0.13, (0, 0, 0.085), "#e53935", sides=32)
    cyl(0.163, 0.004, (0, 0, 0.152), "#fff3e0", sides=32)
    for z in (0.015, 0.155):
        torus(0.171, 0.014, (0, 0, z), "#81d4fa", sides=32)
    for i in range(10):
        a = 2 * PI * (i + 0.5) / 10
        x, y = 0.175 * math.cos(a), 0.175 * math.sin(a)
        rod((x, y, 0.02), (x, y, 0.15), 0.007, "#eceff1", metal=0.6)
    for s in (-1, 1):
        a, b = (s * 0.19, 0.06 + s * 0.008, 0.29 + s * 0.008), (-s * 0.035, -0.04, 0.166)
        rod(a, b, 0.009, "#bf7f45")
        ball(0.014, b, "#bf7f45")


@model("dvd")
def dvd():
    n = 36
    for i in range(n):
        d = i * 10
        c = "#ffd54f"
        if 100 <= d < 130 or 280 <= d < 310:
            c = "#ffab91"
        if 130 <= d < 150 or 310 <= d < 330:
            c = "#c5e1a5"
        a0, a1 = math.radians(d), math.radians(d + 10)
        extrude(
            [(r * math.cos(a), r * math.sin(a)) for r, a in ((0.018, a0), (0.058, a0), (0.058, a1), (0.018, a1))],
            0.003,
            c,
            at=(0, 0, 0.06),
        )
    band(circle(0.019, 36), circle(0.008, 36), 0.004, "#eceff1", at=(0, 0, 0.06))
    band(circle(0.06, 36), circle(0.0575, 36), 0.004, "#f2a65a", at=(0, 0, 0.06))


@model("electric plug")
def electric_plug():
    body, dark = "#616161", "#4a4a4a"
    # prongs point to -x, cable leaves to +x
    cyl(0.028, 0.024, (-0.012, 0, 0.04), body, axis="x", sides=24, bevel=0.003)
    cyl(0.024, 0.03, (0.014, 0, 0.04), body, r2=0.014, axis="x", sides=24)
    for i, x in enumerate((0.031, 0.04, 0.049)):
        cyl(0.013 - i * 0.0015, 0.007, (x, 0, 0.04), dark, axis="x")
    tube([(0.028, 0, 0.04), (0.065, 0, 0.038), (0.085, 0, 0.022), (0.09, 0, 0.006), (0.11, 0, 0.005)], 0.006, dark)
    for z in (0.027, 0.053):
        box((0.036, 0.012, 0.007), (-0.04, 0, z), "#cfd8dc", bevel=0.002, metal=0.8)


@model("fax machine")
def fax_machine():
    body, dark = "#616161", "#37383a"
    # wedge body: low at the front, higher at the back
    side = [(-0.13, 0), (0.13, 0), (0.13, 0.11), (-0.13, 0.045)]
    v = [(x, y, z) for x in (-0.17, 0.17) for y, z in side]
    mesh(v, [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)], body)
    tilt = math.degrees(math.atan2(0.065, 0.26))

    def top(y, lift):
        return 0.0775 + y * 0.25 + lift

    for r in range(4):
        for k in range(3):
            y = -0.085 + r * 0.038
            box((0.026, 0.024, 0.012), (-0.015 + k * 0.037, y, top(y, 0.004)), "#eceff1", bevel=0.003, rot=(tilt, 0, 0))
    for r, c in enumerate(("#8bc34a", "#90a4ae", "#90a4ae")):
        y = -0.072 + r * 0.038
        box((0.035, 0.018, 0.012), (0.12, y, top(y, 0.004)), c, rot=(tilt, 0, 0))
    box((0.11, 0.035, 0.01), (0.025, 0.065, top(0.065, 0.002)), "#8bc34a", rot=(tilt, 0, 0))
    # handset on the left
    for y in (-0.085, 0.065):
        box((0.06, 0.055, 0.04), (-0.11, y, top(y, 0.015)), dark, bevel=0.012, rot=(tilt, 0, 0))
    rod((-0.11, -0.085, top(-0.085, 0.035)), (-0.11, 0.065, top(0.065, 0.035)), 0.018, dark)
    tube([(-0.14, -0.09, 0.07), (-0.18, -0.12, 0.05), (-0.165, -0.14, 0.02), (-0.12, -0.129, 0.02)], 0.006, "#757575")
    # paper standing up out of the back
    box((0.2, 0.004, 0.16), (0.04, 0.115, 0.17), "#fafafa", rot=(-8, 0, 0))
    for k in range(4):
        z = 0.15 + k * 0.025
        box((0.15, 0.002, 0.006), (0.04, 0.1125 + (z - 0.17) * 0.14, z), "#9e9e9e", rot=(-8, 0, 0))


@model("film frames")
def film_frames():
    black = "#333333"
    w = 0.3
    for z in (0.016, 0.164):
        box((w, 0.006, 0.032), (0, 0, z), black)
        for i in range(10):
            box((0.014, 0.008, 0.012), (-0.135 + i * 0.03, 0, z), "#fafafa")
    for x in (-0.147, -0.05, 0.05, 0.147):
        box((0.008, 0.006, 0.13), (x, 0, 0.09), black)
    for x, sky, hill in ((-0.099, "#81d4fa", "#66bb6a"), (0.0, "#ffcc80", "#8d6e63"), (0.099, "#9fa8da", "#43a047")):
        box((0.092, 0.003, 0.12), (x, 0, 0.09), sky)
        extrude(
            [
                (x - 0.044, 0.03),
                (x + 0.044, 0.03),
                (x + 0.044, 0.055),
                (x + 0.012, 0.095),
                (x - 0.02, 0.06),
                (x - 0.044, 0.07),
            ],
            0.005,
            hill,
        )
        disc(0.011, 0.005, (x - 0.018, 0, 0.122), "#fdd835", sides=12)


@model("film projector")
def film_projector():
    body, dark, metal = "#78909c", "#546e7a", "#757575"
    box((0.22, 0.11, 0.15), (0, 0, 0.11), body, bevel=0.015)
    for x in (-0.075, 0.075):
        box((0.04, 0.09, 0.03), (x, 0, 0.02), dark, bevel=0.005)
    cyl(0.038, 0.06, (0.135, 0, 0.11), "#37383a", axis="x")
    cyl(0.043, 0.02, (0.165, 0, 0.11), "#bdbdbd", axis="x")
    cyl(0.03, 0.004, (0.176, 0, 0.11), "#4fc3f7", axis="x")
    disc(0.042, 0.012, (-0.02, -0.056, 0.11), dark)
    for x, z, r in ((-0.11, 0.29, 0.085), (0.07, 0.3, 0.07)):
        rod((x * 0.45, 0, 0.17), (x, 0, z), 0.012, dark)
        for y in (-0.022, 0.022):
            band(circle(r), circle(r * 0.78), 0.008, metal, at=(x, y, z))
            for k in range(3):
                a = PI / 2 + 2 * PI * k / 3
                rod((x, y, z), (x + r * 0.82 * math.cos(a), y, z + r * 0.82 * math.sin(a)), 0.008, metal, sides=8)
        disc(r * 0.6, 0.02, (x, 0.008, z), "#4e342e")
        disc(0.018, 0.064, (x, 0, z), "#bdbdbd", sides=12)


@model("fire extinguisher")
def fire_extinguisher():
    red, black = "#e53935", "#37383a"
    lathe([(0, 0), (0.08, 0), (0.085, 0.02), (0.085, 0.36), (0.072, 0.41), (0.03, 0.44), (0, 0.44)], red, sides=24)
    cyl(0.088, 0.025, (0, 0, 0.012), "#b71c1c", sides=24)
    cyl(0.028, 0.05, (0, 0, 0.455), black)
    box((0.13, 0.025, 0.015), (0.04, 0, 0.525), black, bevel=0.004, rot=(0, -10, 0))
    box((0.12, 0.025, 0.015), (0.04, 0, 0.487), black, bevel=0.004)
    box((0.03, 0.03, 0.06), (0, 0, 0.497), black)
    disc(0.025, 0.02, (0, -0.025, 0.475), "#eceff1", sides=16)
    box((0.003, 0.004, 0.022), (0.005, -0.036, 0.482), "#d32f2f", rot=(0, 35, 0))
    tube([(-0.01, 0, 0.475), (-0.08, 0, 0.485), (-0.125, 0, 0.43), (-0.13, 0, 0.3), (-0.115, 0, 0.17)], 0.013, black)
    cyl(0.026, 0.08, (-0.115, 0, 0.14), black, r2=0.015)
    box((0.026, 0.035, 0.02), (-0.09, 0, 0.17), black)
    box((0.1, 0.008, 0.14), (0, -0.083, 0.21), "#fafafa")
    extrude(
        [
            (0, -0.045),
            (0.028, -0.03),
            (0.032, 0.0),
            (0.018, 0.02),
            (0.012, 0.005),
            (0.002, 0.05),
            (-0.022, 0.015),
            (-0.032, -0.015),
            (-0.025, -0.035),
        ],
        0.004,
        "#fb8c00",
        at=(0, -0.089, 0.21),
    )
    extrude([(0, -0.038), (0.014, -0.022), (0.003, 0.008), (-0.015, -0.02)], 0.004, "#fdd835", at=(0, -0.092, 0.21))


@model("floppy disk")
def floppy_disk():
    extrude([(-0.045, 0), (0.045, 0), (0.045, 0.082), (0.037, 0.09), (-0.045, 0.09)], 0.006, "#616161", bevel=0.001)
    box((0.06, 0.008, 0.044), (0, 0, 0.022), "#fafafa")
    box((0.06, 0.009, 0.008), (0, 0, 0.006), "#039be5")
    box((0.058, 0.008, 0.03), (0.002, 0, 0.0745), "#e0e0e0")
    box((0.015, 0.0095, 0.023), (0.012, 0, 0.0745), "#424242")


@model("flute")
def flute():
    c = "#f6c042"
    a = math.radians(40)
    ux, uz = math.cos(a), math.sin(a)

    def p(d, y=0.0):
        return (d * ux, y, 0.2 + d * uz)

    rod(p(-0.28), p(0.28), 0.022, c, sides=20)
    for d in (-0.28, -0.23, 0.22, 0.28):
        rod(p(d - 0.008), p(d + 0.008), 0.0245, "#8d5a2b", sides=20)
    ball(0.016, p(-0.288), "#4e342e", scale=(0.5, 1, 1), rot=(0, -40, 0))
    for d in (-0.15, -0.1, -0.05, 0.0, 0.05, 0.1, 0.175):
        rod(p(d, -0.018), p(d, -0.0235), 0.0105, "#4e342e")


@model("guitar")
def guitar():
    red = "#e53935"
    # electric guitar, as pictured: double cutaway body, pale scratch plate, angled headstock
    body = [
        (0, 0),
        (0.09, 0.015),
        (0.15, 0.07),
        (0.15, 0.14),
        (0.105, 0.21),
        (0.11, 0.27),
        (0.145, 0.35),
        (0.11, 0.36),
        (0.06, 0.31),
        (0.03, 0.3),
        (-0.03, 0.3),
        (-0.06, 0.34),
        (-0.12, 0.42),
        (-0.15, 0.39),
        (-0.13, 0.29),
        (-0.11, 0.22),
        (-0.15, 0.15),
        (-0.155, 0.08),
        (-0.09, 0.015),
    ]
    extrude(body, 0.05, red, bevel=0.012)
    extrude(
        [
            (-0.06, 0.07),
            (0.04, 0.09),
            (0.09, 0.19),
            (0.07, 0.29),
            (0.03, 0.27),
            (-0.03, 0.27),
            (-0.07, 0.31),
            (-0.08, 0.2),
        ],
        0.008,
        "#fafafa",
        at=(0, -0.025, 0),
    )
    box((0.05, 0.028, 0.45), (0, -0.018, 0.48), "#e9c58c")
    for i in range(11):
        box((0.052, 0.004, 0.004), (0, -0.033, 0.34 + i * 0.033), "#8d8d8d")
    extrude(
        [(-0.025, 0.69), (0.025, 0.69), (0.035, 0.76), (0.075, 0.85), (0.04, 0.87), (-0.02, 0.8)],
        0.022,
        red,
        at=(0, -0.018, 0),
    )
    for i in range(6):
        t = i / 5
        x, z = -0.012 + t * 0.07, 0.755 + t * 0.09
        rod((x, -0.018, z), (x - 0.035, -0.018, z + 0.018), 0.004, "#cfd8dc", sides=6)
        ball(0.008, (x - 0.037, -0.018, z + 0.019), "#cfd8dc", sides=8)
    for z in (0.16, 0.235):
        box((0.075, 0.012, 0.028), (0, -0.032, z), "#37383a", bevel=0.003)
    box((0.07, 0.016, 0.025), (0, -0.031, 0.095), "#cfd8dc")
    for x in (-0.016, -0.0096, -0.0032, 0.0032, 0.0096, 0.016):
        rod((x, -0.041, 0.095), (x, -0.037, 0.71), 0.0011, "#eceff1", sides=4)
    for x, z in ((0.07, 0.08), (0.095, 0.115)):
        disc(0.012, 0.018, (x, -0.03, z), "#eceff1", sides=10)


@model("hammer")
def hammer():
    wood, steel = "#a06a45", "#6f97a8"
    tube([(0, 0, 0), (0, 0, 0.12), (0, 0, 0.31)], [0.024, 0.02, 0.016], wood, sides=12)
    box((0.07, 0.042, 0.055), (0, 0, 0.32), steel, bevel=0.006, metal=0.6)
    cyl(0.02, 0.025, (-0.043, 0, 0.32), steel, axis="x", metal=0.6)
    cyl(0.027, 0.028, (-0.067, 0, 0.32), "#8fb0bf", axis="x", bevel=0.003, metal=0.6)
    for y in (-0.012, 0.012):
        tube(
            [(0.025, y, 0.325), (0.065, y, 0.325), (0.095, y, 0.305), (0.11, y * 0.8, 0.27)],
            [0.018, 0.012, 0.008, 0.003],
            steel,
            metal=0.6,
        )


@model("hammer and pick")
def hammer_and_pick():
    wood, steel = "#a06a45", "#6f97a8"
    for s, y in ((-1, -0.02), (1, 0.02)):
        # s=-1: the hammer, head up-left; s=1: the pick, head up-right
        a = math.radians(90 - s * 40)
        ux, uz = math.cos(a), math.sin(a)

        def t(u, v, y=y, ux=ux, uz=uz):
            return (u * ux - v * uz, y, 0.22 + u * uz + v * ux)

        rod(t(-0.27, 0), t(0.21, 0), 0.022, wood, sides=12)
        if s < 0:
            q = [t(0.165, -0.085), t(0.255, -0.085), t(0.255, 0.085), t(0.165, 0.085)]
            extrude([(x, z) for x, _, z in q], 0.065, steel, at=(0, y, 0), bevel=0.01, metal=0.5)
        else:
            tube(
                [t(0.13, -0.17), t(0.19, -0.1), t(0.21, 0), t(0.19, 0.1), t(0.13, 0.17)],
                [0.003, 0.018, 0.03, 0.018, 0.003],
                steel,
                metal=0.5,
            )
