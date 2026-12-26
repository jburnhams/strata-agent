"""Moon phases, clock faces, card suits and coloured shapes."""

import math

from kit import box, cyl, extrude, mesh, model, torus, tube

# Moon phases. A sphere whose meridians run pole to pole: seen from the front, the meridian at angle t is the
# half-ellipse x = sin(t) * sqrt(R^2 - z^2), which is exactly the shape of a real terminator.
MOON_R = 0.15
MARIA = [
    (-38, 30, 20),
    (5, 42, 14),
    (-52, -5, 15),
    (-12, 8, 12),
    (30, 15, 17),
    (42, -18, 11),
    (-20, -40, 13),
    (15, -52, 8),
    (150, 20, 25),
    (-140, -25, 22),
    (100, 40, 16),
]  # (longitude, latitude, radius) degrees


def _dir(lon, lat):
    a, b = math.radians(lon), math.radians(lat)
    return (math.cos(b) * math.sin(a), -math.cos(b) * math.cos(a), math.sin(b))


def phase(start, lit_span):
    """Lit from longitude `start` (0 = front, +90 = right) eastwards for `lit_span` degrees."""
    lat_n, step = 28, 5
    lons = [start + i * step for i in range(360 // step)]
    lats = [-90 + 180 * j / lat_n for j in range(1, lat_n)]
    n = len(lons)
    verts = [tuple(MOON_R * c for c in _dir(lon, lat)) for lat in lats for lon in lons]
    south, north = len(verts), len(verts) + 1
    verts += [(0, 0, -MOON_R), (0, 0, MOON_R)]
    # flattened into a thick lens, so the terminator still reads true when seen a little from one side
    verts = [(x, y * 0.22, z) for x, y, z in verts]
    groups = {}
    for j in range(lat_n):
        for i in range(n):
            k = (i + 1) % n
            if j == 0:
                f = (south, k, i)
            elif j == lat_n - 1:
                f = ((j - 1) * n + i, (j - 1) * n + k, north)
            else:
                f = ((j - 1) * n + i, (j - 1) * n + k, j * n + k, j * n + i)
            c = _dir(lons[i] + step / 2, -90 + 180 * (j + 0.5) / lat_n)
            lit = (i + 0.5) * step < lit_span
            dark_spot = any(
                sum(p * q for p, q in zip(c, _dir(lon, lat), strict=False)) > math.cos(math.radians(r))
                for lon, lat, r in MARIA
            )
            colour = {
                (True, False): "#ffe9a3",
                (True, True): "#e8bd6a",
                (False, False): "#263f52",
                (False, True): "#1b2d3c",
            }[lit, dark_spot]
            groups.setdefault(colour, []).append(f)
    # one mesh with a material per colour
    first, *rest = groups
    o = mesh(verts, [f for c in groups for f in groups[c]], first)
    from kit import mat

    for c in rest:
        o.data.materials.append(mat(c))
    at = len(groups[first])
    for slot, c in enumerate(rest, 1):
        for p in o.data.polygons[at : at + len(groups[c])]:
            p.material_index = slot
        at += len(groups[c])


# name: (first lit longitude, degrees lit). Waxing is lit on the right, waning on the left.
for _name, _start, _span in [
    ("new moon", 0, 0),
    ("first quarter moon", 0, 180),
    ("last quarter moon", -180, 180),
    ("waxing crescent moon", 40, 180),
    ("waxing gibbous moon", -40, 180),
    ("waning gibbous moon", -140, 180),
    ("waning crescent moon", -220, 180),
]:
    model(_name)(lambda s=_start, w=_span: phase(s, w))


@model("full moon")
def full_moon():
    """A pale lens with smooth grey seas and round, rimmed craters."""
    R, flat = MOON_R, 0.22

    def on(x, z, lift):
        return (x, -flat * math.sqrt(max(R * R - x * x - z * z, 0)) - lift, z)

    n, m = 48, 14
    for side in (-1, 1):
        verts = [
            (
                R * j / m * math.cos(2 * math.pi * i / n),
                side * flat * R * math.sqrt(1 - (j / m) ** 2),
                R * j / m * math.sin(2 * math.pi * i / n),
            )
            for j in range(1, m + 1)
            for i in range(n)
        ]
        verts.append((0, side * flat * R, 0))
        faces = [
            (j * n + i, j * n + (i + 1) % n, (j + 1) * n + (i + 1) % n, (j + 1) * n + i)
            for j in range(m - 1)
            for i in range(n)
        ]
        faces += [(i, (i + 1) % n, len(verts) - 1) for i in range(n)]
        mesh(verts, faces, "#fff0b8" if side < 0 else "#e8d28c")

    def patch(cx, cz, r, colour, lift):
        k, rr = 24, 5
        verts = [
            on(cx + r * j / rr * math.cos(2 * math.pi * i / k), cz + r * j / rr * math.sin(2 * math.pi * i / k), lift)
            for j in range(1, rr + 1)
            for i in range(k)
        ]
        verts.append(on(cx, cz, lift))
        faces = [
            (j * k + i, j * k + (i + 1) % k, (j + 1) * k + (i + 1) % k, (j + 1) * k + i)
            for j in range(rr - 1)
            for i in range(k)
        ]
        faces += [(i, (i + 1) % k, len(verts) - 1) for i in range(k)]
        mesh(verts, faces, colour)

    for i, (cx, cz, r) in enumerate([(-0.05, 0.065, 0.045), (-0.02, 0.035, 0.035), (0.06, 0.05, 0.028)]):
        patch(cx, cz, r, "#e3c987", 0.0012 + i * 0.0004)
    for cx, cz, r in [
        (-0.072, -0.035, 0.03),
        (0.035, -0.055, 0.038),
        (0.075, 0.008, 0.02),
        (0.02, 0.095, 0.017),
        (-0.025, -0.095, 0.018),
        (-0.1, 0.035, 0.014),
        (0.095, -0.055, 0.013),
        (0.0, -0.005, 0.012),
    ]:
        patch(cx, cz, r, "#d8b96e", 0.002)
        rim = [
            on(cx + r * math.cos(2 * math.pi * i / 24), cz + r * math.sin(2 * math.pi * i / 24), 0.002)
            for i in range(24)
        ]
        tube(rim, r * 0.16, "#fffae0", 6, closed=True)


@model("crescent moon")
def crescent_moon():
    """A plump golden sickle, horns to the upper left."""
    n, sides = 36, 12
    verts, faces = [], []
    turn = math.radians(135)  # the opening faces the upper left
    horn = math.radians(62)  # half the angle of the opening
    tx, tz = MOON_R * math.cos(horn), MOON_R * math.sin(horn)
    deep = -0.045  # where the inner curve reaches, past the centre of the outer circle
    cx = (MOON_R**2 - deep**2) / (2 * (tx - deep))
    r = cx - deep
    inner_horn = math.atan2(tz, tx - cx)

    def rot(u, w, y):
        return (u * math.cos(turn) - w * math.sin(turn), y, u * math.sin(turn) + w * math.cos(turn))

    for i in range(1, n):
        f = i / n
        a = horn + (2 * math.pi - 2 * horn) * f
        b = inner_horn + (2 * math.pi - 2 * inner_horn) * f
        ou, ow = MOON_R * math.cos(a), MOON_R * math.sin(a)
        iu, iw = cx + r * math.cos(b), r * math.sin(b)
        thick = 0.026 * math.sin(math.pi * f) ** 0.6
        for k in range(sides):
            t = 2 * math.pi * k / sides
            m = (1 + math.cos(t)) / 2
            verts.append(rot(iu + (ou - iu) * m, iw + (ow - iw) * m, thick * math.sin(t)))
    for i in range(n - 2):
        for k in range(sides):
            j = (k + 1) % sides
            faces.append((i * sides + k, i * sides + j, (i + 1) * sides + j, (i + 1) * sides + k))
    for end, ring, z in [(len(verts), 0, tz), (len(verts) + 1, n - 2, -tz)]:
        verts.append(rot(tx, z, 0))
        faces += [(end, ring * sides + k, ring * sides + (k + 1) % sides) for k in range(sides)]
    mesh(verts, faces, "#ffd23a")


# Clocks
def clock(hour, minute):
    R = 0.15
    brown = "#4e2f24"
    cyl(R, 0.04, (0, 0, 0), "#8fb8ca", axis="y", sides=48)
    torus(R - 0.008, 0.014, (0, -0.02, 0), "#8fb8ca", axis="y", sides=48)
    cyl(R - 0.018, 0.006, (0, -0.021, 0), "#fbfaf5", axis="y", sides=48)  # face front at y = -0.024
    for i in range(12):
        a = math.radians(i * 30)
        main = i % 3 == 0
        size = (0.012, 0.004, 0.012) if main else (0.005, 0.004, 0.013)
        r = R - 0.033
        box(
            size,
            (r * math.sin(a), -0.025, r * math.cos(a)),
            "#56879b" if main else "#9aaab2",
            rot=(0, 0 if main else i * 30, 0),
        )

    def hand(degrees, length, width, y):
        a = math.radians(degrees)  # clockwise from twelve, as seen from the front
        box((width, 0.005, length), (math.sin(a) * length / 2, y, math.cos(a) * length / 2), brown, rot=(0, degrees, 0))
        cyl(width / 2, 0.005, (math.sin(a) * length, y, math.cos(a) * length), brown, axis="y", sides=12)

    hand((hour % 12) * 30 + minute * 0.5, 0.065, 0.017, -0.026)
    hand(minute * 6, 0.108, 0.008, -0.030)
    cyl(0.014, 0.014, (0, -0.029, 0), brown, axis="y", sides=16)


HOURS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]
for _h, _word in enumerate(HOURS, 1):
    model(f"{_word} o’clock")(lambda h=_h: clock(h, 0))
    model(f"{_word}-thirty")(lambda h=_h: clock(h, 30))


# Card suits
BLACK, RED = "#34383c", "#e8202c"


def heart_points(width, height, n=48):
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        u = 16 * math.sin(t) ** 3
        v = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((u * width / 32, (v + 2.5) * height / 29))
    return pts


def stem(top, bottom, colour):
    pts = [
        (-0.012, top),
        (-0.016, bottom + 0.035),
        (-0.028, bottom + 0.014),
        (-0.056, bottom + 0.008),
        (-0.056, bottom),
        (0.056, bottom),
        (0.056, bottom + 0.008),
        (0.028, bottom + 0.014),
        (0.016, bottom + 0.035),
        (0.012, top),
    ]
    extrude(pts, 0.038, colour)


@model("heart suit")
def heart():
    extrude(heart_points(0.21, 0.2), 0.04, RED)


@model("spade suit")
def spade():
    extrude([(u, 0.025 - v) for u, v in heart_points(0.2, 0.18)], 0.04, BLACK, bevel=0.005)
    stem(0.0, -0.13, BLACK)


@model("club suit")
def club():
    for i, (x, z) in enumerate([(0, 0.068), (-0.056, -0.018), (0.056, -0.018)]):
        cyl(0.052, 0.04 + i * 0.0008, (x, 0, z), BLACK, axis="y", sides=32, bevel=0.004)
    cyl(0.028, 0.039, (0, 0, 0.008), BLACK, axis="y", sides=24)
    stem(0.0, -0.125, BLACK)


@model("diamond suit")
def diamond():
    corners = [(0, 0.13), (0.088, 0), (0, -0.13), (-0.088, 0)]
    pts = []
    for (au, av), (bu, bv) in zip(corners, corners[1:] + corners[:1], strict=False):
        for i in range(8):
            t = i / 8
            pinch = 1 - 0.09 * math.sin(math.pi * t)  # gently hollow sides, as on a playing card
            pts.append(((au + (bu - au) * t) * pinch, (av + (bv - av) * t) * pinch))
    extrude(pts, 0.035, RED, bevel=0.004)


# Coloured shapes: thick glossy tiles standing upright
COLOURS = {
    "black": "#353535",
    "blue": "#1976d2",
    "green": "#7cb342",
    "orange": "#ff9800",
    "red": "#f44336",
    "white": "#eeeeee",
    "yellow": "#ffcd2e",
}
for _c in ["black", "blue", "green", "orange", "red", "white"]:
    model(f"{_c} square")(lambda c=COLOURS[_c]: box((0.2, 0.04, 0.2), (0, 0, 0), c, bevel=0.01))
for _c in ["blue", "green", "red", "yellow"]:
    model(f"{_c} circle")(lambda c=COLOURS[_c]: cyl(0.11, 0.04, (0, 0, 0), c, axis="y", sides=48, bevel=0.01))
model("orange diamond")(lambda: box((0.16, 0.04, 0.16), (0, 0, 0), COLOURS["orange"], bevel=0.01, rot=(0, 45, 0)))
