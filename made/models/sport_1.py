import math

from kit import ball, box, cyl, extrude, lathe, mesh, model, rod, torus, tube
from mathutils import Matrix, Vector

# ---------------------------------------------------------------- helpers


def unit(v):
    return Vector(v).normalized()


def onsphere(pts, R, c):
    return [Vector(c) + unit(p) * R for p in pts]


def circle3(normal, offset=0.0, n=40):
    """Unit-sphere circle in the plane normal.p = offset."""
    nv = unit(normal)
    a = nv.orthogonal().normalized()
    b = nv.cross(a)
    r = math.sqrt(1 - offset * offset)
    return [nv * offset + (a * math.cos(t) + b * math.sin(t)) * r for t in (2 * math.pi * i / n for i in range(n))]


def stitched_ball(R, base, seam, stitch):
    c = (0, 0, R)
    ball(R, c, base, sides=28)
    a, b = 0.7, 0.3
    turn = Matrix.Rotation(math.radians(35), 3, "X") @ Matrix.Rotation(math.radians(25), 3, "Z")

    def p(t):
        return turn @ unit(
            (
                a * math.cos(t) + b * math.cos(3 * t),
                a * math.sin(t) - b * math.sin(3 * t),
                2 * math.sqrt(a * b) * math.sin(2 * t),
            )
        )

    n = 96
    tube(onsphere([p(2 * math.pi * i / n) for i in range(n)], R * 1.002, c), R * 0.018, seam, 6, closed=True)
    m = 40
    for i in range(m):
        t = 2 * math.pi * i / m
        q = p(t)
        along = (p(t + 0.01) - p(t - 0.01)).normalized()
        side = q.cross(along).normalized()
        for s in (-1, 1):
            pts = [q - along * 0.04, q + side * s * 0.07 + along * 0.02, q + side * s * 0.13 + along * 0.065]
            tube(onsphere(pts, R * 1.008, c), R * 0.025, stitch, 5)


def oval_ball(length, R, colour, sides=28):
    """Pointed ball lying along X, resting on z=0. Returns radius function."""

    def rad(x):
        u = max(0.0, 1 - (2 * x / length) ** 2)
        return R * u**0.75

    prof = [(rad(-length / 2 + length * i / 24), -length / 2 + length * i / 24) for i in range(25)]
    prof[0] = (0, -length / 2)
    prof[-1] = (0, length / 2)
    lathe(prof, colour, (0, 0, R), sides=sides, rot=(0, 90, 0))
    return rad


def surf(x, ang, rad, R, lift=1.0):
    """Point on the oval ball; ang from top toward the front."""
    r = rad(x) * lift
    a = math.radians(ang)
    return (x, -r * math.sin(a), R + r * math.cos(a))


def laces(rad, R, half, colour, thick, ang=50, n=7):
    tube([surf(-half + 2 * half * i / 12, ang, rad, R, 1.02) for i in range(13)], thick, colour)
    for i in range(n):
        x = -half * 0.85 + 1.7 * half * i / (n - 1)
        tube([surf(x, ang + d, rad, R, 1.03) for d in (-13, -6, 0, 6, 13)], thick, colour)


def racket(base, lean, frame, grip, rx=0.11, rz=0.14, handle=0.2, shaft=0.18, y=0.0):
    """A strung racket in the XZ plane, butt at `base`, tilted `lean` degrees toward +X."""
    a = math.radians(lean)
    up = Vector((math.sin(a), 0, math.cos(a)))
    side = Vector((math.cos(a), 0, -math.sin(a)))
    o = Vector(base) + Vector((0, y, 0))

    def P(u, v):
        return o + side * u + up * v

    rod(P(0, 0), P(0, handle), 0.017, grip)
    rod(P(0, 0), P(0, 0.02), 0.021, grip)
    cz = handle + shaft + rz
    rod(P(0, handle - 0.01), P(0, handle + shaft * 0.7), 0.009, frame)
    for s in (-1, 1):
        rod(P(0, handle + shaft * 0.6), P(s * rx * 0.5, cz - rz * 0.86), 0.008, frame)
    tube(
        [P(rx * math.cos(t), cz + rz * math.sin(t)) for t in (2 * math.pi * i / 36 for i in range(36))],
        0.01,
        frame,
        closed=True,
    )
    for i in range(-4, 5):
        u = rx * i / 5
        h = rz * math.sqrt(1 - (u / rx) ** 2)
        rod(P(u, cz - h), P(u, cz + h), 0.0022, "#dfe7ea", 5)
    for i in range(-5, 6):
        v = rz * i / 6
        w = rx * math.sqrt(1 - (v / rz) ** 2)
        rod(P(-w, cz + v), P(w, cz + v), 0.0022, "#dfe7ea", 5)


# ---------------------------------------------------------------- balls


@model("american football")
def american_football():
    L, R = 0.29, 0.085
    rad = oval_ball(L, R, "#8d3a22")
    for x in (-0.095, 0.095):
        pts = [surf(x, t, rad, R, 1.01) for t in range(0, 360, 15)]
        tube(pts, 0.006, "#f5f5f5", closed=True)
    laces(rad, R, 0.06, "#f5f5f5", 0.0042)


@model("rugby football")
def rugby_football():
    L, R = 0.29, 0.097

    def rad(x):
        return R * math.sqrt(max(0.0, 1 - (2 * x / L) ** 2)) ** 1.05

    prof = [(rad(-L / 2 * math.cos(math.pi * i / 24)), -L / 2 * math.cos(math.pi * i / 24)) for i in range(25)]
    prof[0], prof[-1] = (0, -L / 2), (0, L / 2)
    lathe(prof, "#d9791c", (0, 0, R), sides=28, rot=(0, 90, 0))
    for ang in (50, 140, 230, 320):
        tube([surf(-L / 2 + 0.006 + (L - 0.012) * i / 20, ang, rad, R, 1.0) for i in range(21)], 0.0025, "#8a4a12")
    laces(rad, R, 0.055, "#6d3308", 0.0042)


@model("baseball")
def baseball():
    stitched_ball(0.037, "#f4f1ec", "#8d8378", "#e64a19")


@model("softball")
def softball():
    stitched_ball(0.049, "#d4ec00", "#7b6a1e", "#d50032")


@model("basketball")
def basketball():
    R = 0.12
    c = (0, 0, R)
    ball(R, c, "#ee6c30", sides=36)
    tilt = Matrix.Rotation(math.radians(20), 3, "X") @ Matrix.Rotation(math.radians(25), 3, "Z")
    lines = [circle3((1, 0, 0), 0, 48), circle3((0, 0, 1), 0, 48), circle3((0, 1, 0), 0.0, 48)]
    lines = lines[:2]
    # the two curved side seams
    for s in (-1, 1):
        lines.append(circle3((0, 1, 0), 0.62 * s, 40))
    for ln in lines:
        tube(onsphere([tilt @ p for p in ln], R * 1.001, c), 0.0028, "#2b2b2b", 6, closed=True)


@model("soccer ball")
def soccer_ball():
    R = 0.11
    c = Vector((0, 0, R))
    ball(R * 0.985, c, "#3a3a3a", sides=32)
    g = (1 + 5**0.5) / 2
    ico = []
    for a in (-1, 1):
        for b in (-g, g):
            ico += [Vector((0, a, b)), Vector((a, b, 0)), Vector((b, 0, a))]
    verts = []  # truncated icosahedron corners
    for p in ico:
        for q in ico:
            if abs((p - q).length - 2) < 1e-4:
                verts.append(p.lerp(q, 1 / 3))
    tilt = Matrix.Rotation(math.radians(25), 3, "X") @ Matrix.Rotation(math.radians(15), 3, "Z")
    centres = [(p.normalized(), 5) for p in ico]
    for i, p in enumerate(ico):
        for j, q in enumerate(ico):
            for k, r in enumerate(ico):
                if i < j < k and all(abs((a - b).length - 2) < 1e-4 for a, b in ((p, q), (q, r), (p, r))):
                    centres.append(((p + q + r).normalized(), 6))
    for n, sides in centres:
        near = sorted(verts, key=lambda v: -v.normalized().dot(n))[:sides]
        a = n.orthogonal().normalized()
        b = n.cross(a)
        near.sort(key=lambda v: math.atan2(v.dot(b), v.dot(a)))
        rim = [n.lerp(v.normalized(), 0.93).normalized() for v in near]
        vs, fs, K = [], [], 4

        def add(p, vs=vs):
            vs.append(c + tilt @ p.normalized() * R * 1.004)
            return len(vs) - 1

        for i in range(sides):
            u, w = rim[i], rim[(i + 1) % sides]
            rows = [
                [add(n.lerp(u, r / K).lerp(n.lerp(w, r / K), s / r if r else 0)) for s in range(r + 1)]
                for r in range(K + 1)
            ]
            for r in range(K):
                for s in range(r + 1):
                    fs.append((rows[r][s], rows[r + 1][s], rows[r + 1][s + 1]))
                    if s < r:
                        fs.append((rows[r][s], rows[r + 1][s + 1], rows[r][s + 1]))
        mesh(vs, fs, "#262626" if sides == 5 else "#f2f2f2")


@model("volleyball")
def volleyball():
    R = 0.105
    c = Vector((0, 0, R))
    ball(R * 0.985, c, "#a89a96", sides=32)
    tilt = Matrix.Rotation(math.radians(30), 3, "X") @ Matrix.Rotation(math.radians(35), 3, "Z")
    X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))
    # six cube faces, three strips each, strip direction cycling as on a real ball
    faces = [(X, Y, Z), (-X, Y, Z), (Y, Z, X), (-Y, Z, X), (Z, X, Y), (-Z, X, Y)]
    n = 10
    for _fi, (nv, u, v) in enumerate(faces):
        for k in range(3):
            v0 = -1 + 2 * k / 3 + 0.035
            v1 = -1 + 2 * (k + 1) / 3 - 0.035
            vs, fs = [], []
            for j in range(4):
                t = v0 + (v1 - v0) * j / 3
                for i in range(n + 1):
                    s = -0.96 + 1.92 * i / n
                    p = nv + u * math.tan(s * math.pi / 4) + v * math.tan(t * math.pi / 4)
                    vs.append(c + tilt @ p.normalized() * R * 1.004)
            for j in range(3):
                for i in range(n):
                    q = j * (n + 1) + i
                    fs.append((q, q + 1, q + n + 2, q + n + 1))
            mesh(vs, fs, "#f4f2f0" if k != 1 else "#e2d8d5")


@model("pool 8 ball")
def pool_ball():
    R = 0.029
    ball(R, (0, 0, R), "#333336", sides=32)
    n = unit((0.12, -1, 0.3))
    a = n.orthogonal().normalized()
    a = Vector((1, 0, 0)) - n * n.x
    a.normalize()
    b = n.cross(a)
    if b.z < 0:
        b = -b
    c = Vector((0, 0, R))

    def on(u, v, lift):
        return c + (n + a * u + b * v).normalized() * R * lift

    def disc(cu, cv, r0, r1, colour, lift):
        vs, fs, m = [], [], 28
        steps = 4
        for k in range(steps + 1):
            r = r0 + (r1 - r0) * k / steps
            for i in range(m):
                t = 2 * math.pi * i / m
                vs.append(on(cu + r * math.cos(t), cv + r * math.sin(t), lift))
        for k in range(steps):
            for i in range(m):
                j = (i + 1) % m
                fs.append((k * m + i, (k + 1) * m + i, (k + 1) * m + j, k * m + j))
        mesh(vs, fs, colour)

    disc(0, 0, 0.001, 0.56, "#f7f7f7", 1.008)
    for cv, rr in ((0.16, 0.12), (-0.14, 0.15)):
        tube(
            [on(rr * math.cos(t), cv + rr * math.sin(t), 1.015) for t in (2 * math.pi * i / 20 for i in range(20))],
            R * 0.045,
            "#1b1b1b",
            6,
            closed=True,
        )


@model("bowling")
def bowling():
    prof = [
        (0, 0),
        (0.028, 0),
        (0.042, 0.02),
        (0.058, 0.08),
        (0.06, 0.115),
        (0.048, 0.165),
        (0.025, 0.225),
        (0.022, 0.26),
        (0.032, 0.31),
        (0.034, 0.34),
        (0.026, 0.37),
        (0, 0.381),
    ]
    for x, y in ((-0.055, 0.05), (0.055, 0.08), (0.148, 0.03)):
        lathe(prof, "#f4f0ec", (x, y, 0))
        for z, r in ((0.235, 0.0232), (0.265, 0.0232)):
            cyl(r + 0.001, 0.012, (x, y, z), "#f4511e", sides=20)
    R = 0.108
    c = Vector((-0.08, -0.095, R))
    ball(R, c, "#55595e", sides=28)
    for d in ((-0.12, -1, 0.55), (0.28, -1, 0.5), (0.1, -1, 0.2)):
        p = c + unit(d) * R * 0.97
        rod(p, p + unit(d) * 0.006, 0.014, "#151515", 14)


# ---------------------------------------------------------------- rackets and sticks


@model("badminton set")
def badminton():
    racket((-0.2, 0, 0.02), 30, "#03a9f4", "#424242", rx=0.1, rz=0.125, handle=0.19, shaft=0.2)
    racket((0.2, 0, 0.02), -30, "#e53935", "#424242", rx=0.1, rz=0.125, handle=0.19, shaft=0.2, y=0.015)
    # shuttlecock standing on its cork, leaning on the left handle
    x, y = -0.15, -0.045
    ball(0.035, (x, y, 0.035), "#fafafa", sides=18)
    cyl(0.035, 0.018, (x, y, 0.052), "#e53935", sides=18)
    lathe([(0.033, 0.058), (0.075, 0.165), (0.072, 0.165), (0.03, 0.06)], "#e1f5fe", (x, y, 0), sides=16)
    for i in range(16):
        t = 2 * math.pi * i / 16
        rod(
            (x + 0.033 * math.cos(t), y + 0.033 * math.sin(t), 0.058),
            (x + 0.076 * math.cos(t), y + 0.076 * math.sin(t), 0.167),
            0.003,
            "#90caf9",
            5,
        )


@model("tennis")
def tennis():
    racket((-0.14, 0, 0.02), 28, "#1e88e5", "#616161", rx=0.13, rz=0.17, handle=0.19, shaft=0.14)
    R = 0.04
    c = Vector((0.06, -0.045, 0.4))
    ball(R, c, "#d4ec2a", sides=24)
    for s in (-1, 1):
        ln = []
        for i in range(32):
            t = 2 * math.pi * i / 32
            ln.append(unit((s * (0.55 + 0.3 * math.cos(2 * t)), math.cos(t) * 0.75, math.sin(t) * 0.75)))
        tube(onsphere(ln, R * 1.005, c), 0.0022, "#ffffff", 5, closed=True)


@model("ping pong")
def ping_pong():
    def paddle(x, lean, face, y):
        a = math.radians(lean)
        pts = []
        for i in range(29):
            t = math.radians(-65 + 310 * i / 28)
            pts.append((0.078 * math.cos(t), 0.178 + 0.082 * math.sin(t)))

        def turn(u, v):
            return (x + u * math.cos(a) + v * math.sin(a), -u * math.sin(a) + v * math.cos(a))

        extrude([turn(u, v) for u, v in pts], 0.012, "#c9a06a", (0, y, 0))
        for dy in (-0.008, 0.008):
            extrude([turn(u * 0.95, 0.182 + (v - 0.182) * 0.95) for u, v in pts], 0.006, face, (0, y + dy, 0))
        extrude(
            [
                turn(*p)
                for p in ((-0.018, 0.0), (0.018, 0.0), (0.014, 0.075), (0.033, 0.11), (-0.033, 0.11), (-0.014, 0.075))
            ],
            0.024,
            "#f2b866",
            (0, y, 0),
            bevel=0.004,
        )

    paddle(-0.06, 30, "#f4511e", 0)
    ball(0.028, (0.075, -0.037, 0.12), "#fafafa", sides=20)


def stick_blade(pts, thick, colour, y=0.0):
    extrude(pts, thick, colour, (0, y, 0), bevel=0.006)


@model("field hockey")
def field_hockey():
    # J-shaped hook head, shaft rising to the right
    stick_blade(
        [
            (-0.17, 0.035),
            (-0.155, 0.01),
            (-0.12, 0.0),
            (-0.06, 0.0),
            (-0.02, 0.025),
            (0.04, 0.12),
            (0.0, 0.14),
            (-0.05, 0.07),
            (-0.08, 0.052),
            (-0.11, 0.055),
            (-0.125, 0.085),
            (-0.165, 0.085),
        ],
        0.035,
        "#ffa726",
    )
    rod((0.02, 0, 0.125), (0.2, 0, 0.41), 0.02, "#ffa726")
    rod((0.2, 0, 0.41), (0.38, 0, 0.695), 0.022, "#616161")
    for k in (0.3, 0.55):
        a, b = Vector((0.02, 0, 0.125)), Vector((0.2, 0, 0.41))
        rod(a.lerp(b, k), a.lerp(b, k + 0.1), 0.022, "#fafafa")
    ball(0.037, (0.04, -0.02, 0.037), "#f5f5f5", sides=20)
    rod((0.04, -0.02, 0.037), (-0.04, 0, 0.03), 0.008, "#f5f5f5")


@model("ice hockey")
def ice_hockey():
    stick_blade(
        [
            (-0.33, 0.012),
            (-0.3, 0.0),
            (-0.04, 0.0),
            (0.02, 0.03),
            (0.07, 0.13),
            (0.03, 0.14),
            (-0.02, 0.075),
            (-0.06, 0.065),
            (-0.31, 0.072),
            (-0.33, 0.055),
        ],
        0.022,
        "#ffa726",
    )
    a, b = Vector((0.045, 0, 0.12)), Vector((0.45, 0, 1.0))
    rod(a, b, 0.02, "#e53935", 8)
    rod(a, a.lerp(b, 0.12), 0.022, "#455a64", 8)
    rod(a.lerp(b, 0.035), a.lerp(b, 0.065), 0.0235, "#fafafa", 8)
    rod(a.lerp(b, 0.93), b, 0.026, "#455a64", 8)
    cyl(0.07, 0.05, (0.1, -0.04, 0.025), "#3c4043", sides=28, bevel=0.006)
    rod((0.06, -0.02, 0.025), (-0.01, 0, 0.035), 0.007, "#3c4043")


@model("lacrosse")
def lacrosse():
    a = math.radians(38)
    up = Vector((math.sin(a), 0, math.cos(a)))
    side = Vector((math.cos(a), 0, -math.sin(a)))
    o = Vector((-0.3, 0, 0.02))

    def P(u, v, y=0.0):
        return o + side * u + up * v + Vector((0, y, 0))

    rod(P(0, 0), P(0, 0.62), 0.017, "#9e9e9e")
    rod(P(0, 0), P(0, 0.14), 0.022, "#424242")
    rod(P(0, 0.57), P(0, 0.66), 0.024, "#616161")
    outline = [
        (-0.015, 0.64),
        (-0.05, 0.71),
        (-0.11, 0.86),
        (-0.12, 0.93),
        (-0.08, 0.975),
        (0.02, 0.985),
        (0.09, 0.955),
        (0.11, 0.9),
        (0.06, 0.74),
        (0.015, 0.64),
    ]
    tube([P(u, v) for u, v in outline], 0.015, "#616161", closed=True)
    # mesh pocket
    for k in range(-3, 4):
        u = k * 0.027
        tube([P(u * 0.3, 0.66), P(u * 0.8, 0.77, 0.02), P(u, 0.87, 0.03), P(u, 0.975, 0.0)], 0.0035, "#eceff1", 5)
    for v, w in ((0.72, 0.045), (0.78, 0.07), (0.84, 0.095), (0.9, 0.11), (0.945, 0.095)):
        y = 0.028 if v < 0.92 else 0.018
        tube(
            [P(-w, v), P(-w / 2, v - 0.008, y), P(0, v - 0.012, y * 1.2), P(w / 2, v - 0.008, y), P(w, v)],
            0.0035,
            "#eceff1",
            5,
        )
    ball(0.045, P(0.005, 0.86, -0.02), "#ff6d00", sides=20)


@model("cricket game")
def cricket():
    for x in (-0.11, 0, 0.11):
        cyl(0.019, 0.71, (x, 0.05, 0.355), "#e8c88a")
    for x in (-0.055, 0.055):
        rod((x - 0.063, 0.05, 0.722), (x + 0.063, 0.05, 0.722), 0.014, "#a1662f")
    # bat leaning against the stumps
    a, b = Vector((-0.32, -0.04, 0.01)), Vector((0.06, 0.024, 0.79))
    d = (b - a).normalized()
    lean = math.degrees(math.atan2(d.x, d.z))
    L = (b - a).length
    mid = a + d * 0.27
    box((0.108, 0.038, 0.54), mid, "#ef8e32", bevel=0.014, rot=(0, lean, 0))
    rod(a + d * 0.52, a + d * 0.62, 0.028, "#b85f14")
    rod(a + d * 0.6, a + d * L, 0.019, "#424242")
    for t in (0.66, 0.75):
        rod(a + d * t, a + d * (t + 0.025), 0.021, "#eeeeee")
    R = 0.055
    c = Vector((0.128, 0.0, R))
    ball(R, c, "#a92314", sides=24)
    for off in (-0.14, 0.0, 0.14):
        tube(onsphere(circle3((1, -0.3, 0.6), off, 32), R * 1.005, c), 0.0022, "#f3d9b0", 5, closed=True)


# ---------------------------------------------------------------- other gear


@model("bow and arrow")
def bow_and_arrow():
    # bow in the XZ plane, belly towards +X, string drawn to -X
    pts = [
        (-0.06, 0, 0.0),
        (-0.01, 0, 0.07),
        (0.12, 0, 0.19),
        (0.2, 0, 0.36),
        (0.18, 0, 0.52),
        (0.165, 0, 0.6),
        (0.18, 0, 0.68),
        (0.2, 0, 0.84),
        (0.12, 0, 1.01),
        (-0.01, 0, 1.13),
        (-0.06, 0, 1.2),
    ]
    radii = [0.012, 0.016, 0.022, 0.027, 0.029, 0.029, 0.029, 0.027, 0.022, 0.016, 0.012]
    tube(pts, radii, "#96602c")
    tube(pts[4:7], 0.034, "#d8a15f")
    nock = (-0.27, 0, 0.6)
    tube([pts[0], nock, pts[-1]], 0.006, "#b0c4cc", 6)
    rod((-0.29, 0, 0.6), (0.43, 0, 0.6), 0.012, "#f2c465")
    rod((0.41, 0, 0.6), (0.47, 0, 0.6), 0.018, "#757575")
    extrude([(0.45, 0.545), (0.56, 0.6), (0.45, 0.655)], 0.018, "#8a8a8a")
    for s in (-1, 1):
        extrude([(-0.27, 0.6), (-0.3, 0.6 + s * 0.065), (-0.17, 0.6 + s * 0.055), (-0.12, 0.6)], 0.008, "#d50032")


@model("boxing glove")
def boxing_glove():
    red, dark = "#d80d2a", "#96101f"
    # cuff
    cyl(0.062, 0.1, (0, 0, 0.05), red, sides=24, bevel=0.012)
    cyl(0.064, 0.018, (0, 0, 0.102), dark, sides=24)
    box((0.07, 0.02, 0.035), (0, -0.058, 0.045), "#ffc400", bevel=0.009)
    # hand
    ball(0.085, (-0.005, 0, 0.19), red, scale=(0.95, 0.85, 1.15), sides=28)
    ball(0.082, (-0.008, -0.01, 0.25), red, scale=(1.05, 0.95, 0.95), sides=28)
    # thumb
    tube(
        [(0.04, -0.02, 0.135), (0.09, -0.035, 0.17), (0.095, -0.045, 0.225), (0.07, -0.05, 0.265)],
        [0.028, 0.038, 0.036, 0.027],
        red,
        14,
    )
    ball(0.027, (0.07, -0.05, 0.265), red)


@model("bullseye")
def bullseye():
    cz = 0.23
    cyl(0.23, 0.035, (0, 0.01, cz), "#8d6e63", axis="y", sides=40)
    for i, r in enumerate((0.225, 0.18, 0.135, 0.09, 0.045)):
        cyl(r, 0.006 + i * 0.002, (0, -0.009 - i * 0.001, cz), "#f4f4f4" if i % 2 else "#f52d28", axis="y", sides=40)
    tip = Vector((0, -0.015, cz))
    d = Vector((0.55, -0.75, 0.36)).normalized()
    rod(tip, tip + d * 0.07, 0.006, "#90a4ae")
    rod(tip + d * 0.06, tip + d * 0.14, 0.013, "#546e7a")
    rod(tip + d * 0.13, tip + d * 0.23, 0.006, "#90a4ae")
    s = d.orthogonal().normalized()
    t = d.cross(s)
    for v in (s, -s, t, -t):
        q = [tip + d * 0.18, tip + d * 0.21 + v * 0.055, tip + d * 0.27 + v * 0.055, tip + d * 0.235]
        w = d.cross(v).normalized() * 0.003
        mesh(
            [p + w for p in q] + [p - w for p in q],
            [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)],
            "#1976d2",
        )


@model("curling stone")
def curling_stone():
    lathe(
        [(0, 0), (0.09, 0), (0.13, 0.015), (0.146, 0.045), (0.146, 0.07), (0.13, 0.1), (0.095, 0.115), (0, 0.115)],
        "#a3a5a6",
        sides=32,
    )
    cyl(0.148, 0.022, (0, 0, 0.058), "#77797b", sides=32)
    cyl(0.085, 0.018, (0, 0, 0.12), "#d80d2a", sides=28, bevel=0.005)
    tube(
        [(-0.03, 0, 0.12), (-0.04, 0, 0.16), (-0.025, 0, 0.185), (0.01, 0, 0.19), (0.115, 0, 0.19)],
        [0.028, 0.024, 0.022, 0.022, 0.022],
        "#f52d28",
        12,
    )
    ball(0.022, (0.115, 0, 0.19), "#f52d28")
    for i in range(14):
        t = 2 * math.pi * i / 14 + 0.1
        ball(0.006, (0.138 * math.cos(t), 0.138 * math.sin(t), 0.088), "#5f6163", sides=8)


@model("diving mask")
def diving_mask():
    def outline(s):
        pts = [
            (-0.085, 0.045),
            (-0.04, 0.052),
            (0.04, 0.052),
            (0.085, 0.045),
            (0.095, 0.01),
            (0.082, -0.035),
            (0.045, -0.048),
            (0.02, -0.035),
            (0.0, -0.015),
            (-0.02, -0.035),
            (-0.045, -0.048),
            (-0.082, -0.035),
            (-0.095, 0.01),
        ]
        return [(u * s, v * s + 0.11) for u, v in pts]

    extrude(outline(1.0), 0.045, "#40a9e8", (0, 0, 0), bevel=0.008)
    extrude(outline(0.8), 0.008, "#d8f4ff", (0, -0.025, 0.022))
    tube([(u, -0.026, v) for u, v in outline(1.0)], 0.01, "#0d6fc4", closed=True)
    rod((-0.055, -0.031, 0.11), (-0.02, -0.031, 0.142), 0.004, "#ffffff")
    ball(0.02, (0, -0.02, 0.083), "#37474f", scale=(1, 1, 1.2))
    # strap round the back
    tube(
        [
            (-0.09, 0.0, 0.12),
            (-0.1, 0.07, 0.12),
            (-0.06, 0.13, 0.12),
            (0, 0.145, 0.12),
            (0.06, 0.13, 0.12),
            (0.1, 0.07, 0.12),
            (0.09, 0.0, 0.12),
        ],
        0.012,
        "#455a64",
    )
    # snorkel
    tube(
        [
            (0.135, 0.01, 0.27),
            (0.125, 0.01, 0.23),
            (0.125, 0.01, 0.075),
            (0.105, 0.0, 0.03),
            (0.06, -0.02, 0.018),
            (0.02, -0.035, 0.022),
        ],
        0.017,
        "#1e88e5",
        12,
    )
    cyl(0.021, 0.035, (0.135, 0.01, 0.275), "#81d4fa", rot=(0, 14, 0))
    rod((0.02, -0.035, 0.022), (-0.02, -0.04, 0.03), 0.02, "#455a64")
    rod((0.085, 0.01, 0.11), (0.128, 0.01, 0.11), 0.01, "#263238")


@model("dumbbell")
def dumbbell():
    cyl(0.018, 0.34, (0, 0, 0.085), "#9e9e9e", axis="x", metal=0.7)
    cyl(0.022, 0.12, (0, 0, 0.085), "#424242", axis="x")
    for s in (-1, 1):
        cyl(0.085, 0.04, (s * 0.09, 0, 0.085), "#232325", axis="x", sides=24, bevel=0.012)
        cyl(0.064, 0.038, (s * 0.133, 0, 0.085), "#232325", axis="x", sides=24, bevel=0.012)
        cyl(0.026, 0.02, (s * 0.165, 0, 0.085), "#616161", axis="x")


@model("fishing pole")
def fishing_pole():
    pts = [
        (-0.45, 0, 0.0),
        (-0.41, 0, 0.3),
        (-0.34, 0, 0.7),
        (-0.22, 0, 1.05),
        (-0.02, 0, 1.32),
        (0.2, 0, 1.42),
        (0.36, 0, 1.38),
    ]
    tube(pts, [0.022, 0.02, 0.018, 0.015, 0.012, 0.009, 0.007], "#44777f")
    tube(pts[:2], 0.034, "#d9b285")
    cyl(0.08, 0.055, (-0.305, 0, 0.36), "#37636b", axis="y", sides=20, bevel=0.01)
    cyl(0.03, 0.075, (-0.305, 0, 0.36), "#b0bec5", axis="y")
    rod((-0.4, 0, 0.36), (-0.32, 0, 0.36), 0.018, "#37636b")
    tube([(-0.305, -0.035, 0.36), (-0.25, -0.05, 0.33), (-0.23, -0.05, 0.3)], 0.009, "#263238")
    for p in pts[2:6]:
        torus(0.02, 0.005, (p[0] + 0.02, 0, p[2] - 0.012), "#263238", axis="y", sides=10)
    rod((0.36, 0, 1.38), (0.36, 0, 0.72), 0.004, "#cfd8dc", 6)
    # hook
    tube([(0.36, 0, 0.74), (0.36, 0, 0.66), (0.375, 0, 0.635), (0.4, 0, 0.64), (0.405, 0, 0.67)], 0.007, "#78909c", 6)
    # caught fish, hanging mouth up
    ball(0.1, (0.36, 0, 0.5), "#2e9fe0", scale=(0.75, 0.42, 1.7), sides=20)
    extrude([(0.36, 0.36), (0.45, 0.25), (0.36, 0.29), (0.27, 0.25)], 0.02, "#1565c0")
    extrude([(0.41, 0.57), (0.49, 0.47), (0.41, 0.42)], 0.015, "#1565c0")
    for y in (-0.036, 0.036):
        ball(0.016, (0.385, y, 0.58), "#ffffff", sides=10)
        ball(0.008, (0.385, y * 1.4, 0.58), "#111111", sides=8)


@model("flag in hole")
def flag_in_hole():
    def blob(s):
        return [
            (
                s * (0.33 + 0.045 * math.sin(3 * t) + 0.03 * math.cos(2 * t)) * math.cos(t),
                s * (0.25 + 0.03 * math.cos(3 * t)) * math.sin(t),
            )
            for t in (2 * math.pi * i / 36 for i in range(36))
        ]

    extrude(blob(1.0), 0.03, "#8fa61f", (0, 0, 0.015), plane="xy")
    extrude(blob(0.78), 0.012, "#bdd41c", (0, 0, 0.033), plane="xy")
    cyl(0.055, 0.008, (0.02, -0.02, 0.041), "#2e2e22", sides=24)
    rod((0.02, -0.02, 0.03), (0.02, -0.02, 0.72), 0.012, "#f5c46a")
    ball(0.018, (0.02, -0.02, 0.725), "#f5c46a")
    extrude([(0.025, 0.71), (0.34, 0.63), (0.025, 0.52)], 0.012, "#ff4a26", (0, -0.02, 0))


@model("flying disc")
def flying_disc():
    # domed disc, tilted toward the viewer
    o = lathe(
        [
            (0, 0.022),
            (0.11, 0.018),
            (0.122, 0.0),
            (0.137, 0.0),
            (0.135, 0.016),
            (0.12, 0.031),
            (0.09, 0.038),
            (0, 0.042),
        ],
        "#1e88e5",
        sides=40,
    )
    parts = [o]
    parts.append(lathe([(0.117, 0.033), (0.092, 0.0395), (0, 0.0435)], "#00c4ea", sides=40))
    for r, z in ((0.075, 0.042), (0.058, 0.0432)):
        parts.append(torus(r, 0.0028, (0, 0, z), "#e1f8ff", sides=40))
    for p in parts:
        p.rotation_euler = (math.radians(22), math.radians(-8), 0)


@model("goal net")
def goal_net():
    w, h, dt, db = 0.9, 1.2, 0.35, 0.7
    red, net = "#ee2b2b", "#d5dde0"
    for x in (-w, w):
        tube([(x, 0, 0), (x, 0, h), (x, dt, h), (x, db, 0.02), (x, 0, 0.02)], 0.04, red)
    rod((-w, 0, h), (w, 0, h), 0.04, red)
    rod((-w, dt, h), (w, dt, h), 0.022, "#9e9e9e")
    rod((-w, db, 0.02), (w, db, 0.02), 0.022, "#9e9e9e")
    n, r = 12, 0.008
    for i in range(1, n):
        x = -w + 2 * w * i / n
        tube([(x, 0, h), (x, dt, h), (x, db, 0.02)], r, net, 4)
    for k in range(1, 8):
        t = k / 8
        y, z = dt + (db - dt) * t, h + (0.02 - h) * t
        rod((-w, y, z), (w, y, z), r, net, 4)
        for x in (-w, w):
            rod((x, 0, h * (1 - t)), (x, y, h * (1 - t)) if h * (1 - t) < z else (x, dt + (db - dt) * t, z), r, net, 4)
    for y in (dt / 2, dt):
        rod((-w, y, h), (w, y, h), r, net, 4)
    for x in (-w, w):
        for y in (0.18, 0.36, 0.52):
            top = h if y <= dt else h * (db - y) / (db - dt)
            rod((x, y, 0.02), (x, y, top), r, net, 4)


@model("ice skate")
def ice_skate():
    white, dark, steel = "#ded6d3", "#474b4f", "#b8bfc4"
    # boot, side on: toe to -X
    extrude(
        [
            (-0.15, 0.075),
            (-0.152, 0.105),
            (-0.125, 0.135),
            (-0.06, 0.15),
            (-0.015, 0.19),
            (0.01, 0.31),
            (0.115, 0.31),
            (0.108, 0.2),
            (0.135, 0.12),
            (0.13, 0.075),
        ],
        0.09,
        white,
        bevel=0.022,
    )
    box((0.29, 0.092, 0.022), (-0.008, 0, 0.074), dark, bevel=0.006)
    box((0.11, 0.096, 0.022), (0.063, 0, 0.305), "#f4efed", bevel=0.008)
    # laces up the slope
    path = [
        (-0.11, 0.145),
        (-0.078, 0.152),
        (-0.046, 0.166),
        (-0.022, 0.192),
        (-0.01, 0.222),
        (-0.003, 0.253),
        (0.004, 0.284),
    ]
    for _i, (x, z) in enumerate(path):
        rod((x, -0.04, z), (x, 0.04, z), 0.007, "#ffffff")
        for y in (-0.043, 0.043):
            ball(0.008, (x + 0.012, y, z - 0.008), dark, sides=8)
    # supports and blade
    for x, wdt in ((-0.085, 0.045), (0.085, 0.055)):
        extrude([(x - wdt / 2, 0.07), (x + wdt / 2, 0.07), (x + wdt / 3, 0.03), (x - wdt / 3, 0.03)], 0.04, steel)
    extrude(
        [
            (-0.185, 0.055),
            (-0.17, 0.018),
            (-0.135, 0.0),
            (0.15, 0.0),
            (0.15, 0.012),
            (0.12, 0.034),
            (-0.125, 0.034),
            (-0.155, 0.045),
            (-0.165, 0.065),
        ],
        0.008,
        steel,
        metal=0.6,
    )


@model("skateboard")
def skateboard():
    def deck(z, th, colour, grow=1.0):
        rows = []
        n = 30
        for i in range(n + 1):
            x = -0.4 + 0.8 * i / n
            e = max(0.0, abs(x) - 0.29) / 0.11
            hw = 0.105 * math.sqrt(max(0.04, 1 - e * e)) * grow
            zz = z + 0.055 * e**1.6
            rows.append([(x, -hw, zz), (x, hw, zz), (x, hw, zz + th), (x, -hw, zz + th)])
        vs = [p for r in rows for p in r]
        fs = []
        for i in range(n):
            a = i * 4
            for k in range(4):
                fs.append((a + k, a + (k + 1) % 4, a + 4 + (k + 1) % 4, a + 4 + k))
        fs += [(0, 3, 2, 1), (n * 4, n * 4 + 1, n * 4 + 2, n * 4 + 3)]
        mesh(vs, fs, colour)

    deck(0.085, 0.018, "#e0b680")
    deck(0.103, 0.004, "#3d3d3f", 0.97)
    for x in (-0.25, 0.25):
        box((0.06, 0.07, 0.014), (x, 0, 0.08), "#9e9e9e")
        box((0.028, 0.04, 0.04), (x, 0, 0.058), "#9e9e9e")
        rod((x, -0.11, 0.038), (x, 0.11, 0.038), 0.01, "#bdbdbd")
        for y in (-0.1, 0.1):
            cyl(0.038, 0.042, (x, y, 0.038), "#ff6a4d", axis="y", sides=20, bevel=0.007)
            cyl(0.014, 0.048, (x, y, 0.038), "#8a8a8a", axis="y")
        for dx in (-0.018, 0.018):
            for y in (-0.022, 0.022):
                cyl(0.007, 0.004, (x + dx, y, 0.108), "#9e9e9e", sides=8)


@model("skis")
def skis():
    # a pair stood upright and crossed, curled tips on top
    for s, y in ((-1, -0.014), (1, 0.014)):
        a = math.radians(17 * s)
        up = Vector((math.sin(a), 0, math.cos(a)))
        side = Vector((math.cos(a), 0, -math.sin(a)))
        o = Vector((-s * 0.26, y, 0.02))
        prof = [(0, 0), (0, 0.04), (0, 0.8), (0, 1.55), (-0.015, 1.64), (-0.055, 1.71), (-0.1, 1.74)]
        width = [0.11, 0.13, 0.1, 0.14, 0.125, 0.085, 0.025]
        vs, fs = [], []
        for (dy, v), w in zip(prof, width, strict=False):
            dy_s = dy * -s if False else dy
            for u, t in ((-w / 2, -0.012), (w / 2, -0.012), (w / 2, 0.012), (-w / 2, 0.012)):
                vs.append(o + side * u + up * v + Vector((0, t + dy_s * (1 if s < 0 else -1), 0)))
        for i in range(len(prof) - 1):
            q = i * 4
            for k in range(4):
                fs.append((q + k, q + (k + 1) % 4, q + 4 + (k + 1) % 4, q + 4 + k))
        n = (len(prof) - 1) * 4
        fs += [(0, 3, 2, 1), (n, n + 1, n + 2, n + 3)]
        mesh(vs, fs, "#1976d2")
        front = -1 if s < 0 else 1
        lean = math.degrees(a)
        yy = Vector((0, front * 0.018, 0))
        box((0.022, 0.006, 1.1), o + up * 0.83 + yy * 0.7, "#81d4fa", rot=(0, lean, 0))
        box((0.075, 0.045, 0.2), o + up * 0.7 + yy * 1.3, "#263238", bevel=0.01, rot=(0, lean, 0))
        box((0.092, 0.05, 0.05), o + up * 0.62 + yy * 1.6, "#cfd8dc", bevel=0.01, rot=(0, lean, 0))
        box((0.092, 0.05, 0.05), o + up * 0.79 + yy * 1.6, "#cfd8dc", bevel=0.01, rot=(0, lean, 0))
