"""Key-concept people: one posable figure, told apart by dress and props.

"uncle" and "aunt" are deliberately missing: nothing to see tells them from any man or woman."""

import math

from kit import arc, ball, box, cyl, extrude, lathe, mesh, model, rod, star_outline, text, torus, tube

SKIN = "#f1c27d"
DARK = "#263238"
BROWN = "#6d4c41"
GREY = "#cfd8dc"
WHITE = "#f5f5f5"
GOLD = "#fbc02d"
RED = "#d32f2f"
STEEL = "#b0bec5"


class Person:
    """A figure `h` tall standing at x; `hands` are (x, z) or (x, y, z) in fractions of h, the figure's right first."""

    def __init__(
        self,
        h,
        shirt,
        legs,
        x=0.0,
        child=False,
        skirt=False,
        robe=False,
        hands=None,
        sleeve=None,
        shoe="#37474f",
        skin=SKIN,
        smile=True,
        feet=True,
    ):
        self.h, self.x = h, x
        hr = self.hr = h * (0.135 if child else 0.098)
        hz = self.hz = h - hr * 1.08
        neck = self.neck = hz - hr * 0.88
        hip = self.hip = h * (0.34 if child else 0.43)
        w = self.w = h * 0.1
        for s in (-1, 1):
            lx = x + s * w * 0.55
            if not robe and legs:
                bare = skirt
                rod((lx, 0, h * 0.04), (lx, 0, hip + h * 0.03), h * (0.032 if bare else 0.045), skin if bare else legs)
            if feet:
                box((h * 0.085, h * 0.14, h * 0.05), (lx, -h * 0.03, h * 0.025), shoe, bevel=h * 0.015)
        top = self.top = neck - h * 0.005
        if robe:
            cyl(w * 1.85, hip + h * 0.04, (x, 0, h * 0.02 + (hip + h * 0.04) / 2), legs, r2=w * 1.05)
        elif skirt:
            cyl(w * 1.75, hip * 0.6, (x, 0, hip * 0.8), legs, r2=w * 0.85)
        else:
            box((w * 2.05, w * 1.2, h * 0.1), (x, 0, hip + h * 0.02), legs or shirt, bevel=h * 0.02)
        box((w * 2.15, w * 1.25, top - hip - h * 0.03), (x, 0, (top + hip + h * 0.03) / 2), shirt, bevel=h * 0.035)
        hands = hands or [(-0.18, 0.43), (0.18, 0.43)]
        self.hands = []
        for s, p in zip((-1, 1), hands, strict=False):
            hx, hy, hz_ = p if len(p) == 3 else (p[0], 0, p[1])
            hand = (x + hx * h, hy * h, hz_ * h)
            sh = (x + s * w * 1.0, 0, top - h * 0.05)
            rod(sh, hand, h * 0.035, sleeve or shirt)
            ball(h * 0.04, sh, sleeve or shirt, sides=10)
            ball(h * 0.042, hand, skin, sides=10)
            self.hands.append(hand)
        cyl(h * 0.033, h * 0.07, (x, 0, neck), skin)
        ball(hr, (x, 0, hz), skin, sides=20)
        for s in (-1, 1):
            ball(hr * 0.11, (x + s * hr * 0.36, -hr * 0.93, hz + hr * 0.05), DARK, sides=8)
        if smile:
            self.line([(-0.36, -0.34), (-0.18, -0.48), (0, -0.53), (0.18, -0.48), (0.36, -0.34)], 0.05, "#a1362c")

    def face(self, u, v, out=1.0):
        """A point on the front of the head, u and v in head radii."""
        return (self.x + u * self.hr, -math.sqrt(max(0.05, 1 - u * u - v * v)) * self.hr * out, self.hz + v * self.hr)

    def line(self, uv, r, colour, out=1.01):
        tube([self.face(u, v, out) for u, v in uv], self.hr * r, colour, 6)

    def hair(self, colour, low=118, front=72, size=1.09, start=0):
        """A cap over the top and back of the head, down to `low` degrees behind and `low - front` at the face."""
        n, k = 24, 8
        R, verts, faces = self.hr * size, [], []
        for j in range(k + 1):
            for i in range(n):
                a = 2 * math.pi * i / n
                f = max(0.0, -math.sin(a))
                end = math.radians(low - front * min(1, f * 1.25))
                t = math.radians(start) + max(0.02, end - math.radians(start)) * j / k
                verts.append(
                    (self.x + R * math.sin(t) * math.cos(a), R * math.sin(t) * math.sin(a), self.hz + R * math.cos(t))
                )
        for j in range(k):
            for i in range(n):
                a, b = j * n + i, j * n + (i + 1) % n
                faces.append((a, a + n, b + n, b))
        if not start:
            faces.append(tuple(range(n)))
        mesh(verts, faces, colour)

    def glasses(self, colour=DARK, shade=False):
        for s in (-1, 1):
            c = (self.x + s * self.hr * 0.38, -self.hr * 1.03, self.hz + self.hr * 0.06)
            torus(self.hr * 0.27, self.hr * 0.055, c, colour, axis="y", sides=14)
            if shade:
                cyl(self.hr * 0.27, self.hr * 0.08, c, colour, axis="y")
            rod(
                (c[0] + s * self.hr * 0.25, c[1], c[2]),
                (self.x + s * self.hr * 0.98, -self.hr * 0.1, c[2]),
                self.hr * 0.045,
                colour,
                sides=6,
            )
        rod(
            (self.x - self.hr * 0.13, -self.hr * 1.03, self.hz + self.hr * 0.1),
            (self.x + self.hr * 0.13, -self.hr * 1.03, self.hz + self.hr * 0.1),
            self.hr * 0.045,
            colour,
            sides=6,
        )

    def moustache(self, colour):
        for s in (-1, 1):
            ball(
                self.hr * 0.24,
                self.face(s * 0.22, -0.3, 1.02),
                colour,
                scale=(1.3, 0.6, 0.6),
                rot=(0, s * 20, 0),
                sides=10,
            )

    def pigtails(self, colour, tie):
        for s in (-1, 1):
            hr, hz = self.hr, self.hz
            ball(hr * 0.2, (self.x + s * hr * 1.08, 0, hz + hr * 0.15), tie, sides=10)
            tube(
                [
                    (self.x + s * hr * 1.1, 0, hz + hr * 0.15),
                    (self.x + s * hr * 1.45, 0, hz - hr * 0.2),
                    (self.x + s * hr * 1.45, 0, hz - hr * 0.9),
                ],
                [hr * 0.2, hr * 0.36, hr * 0.08],
                colour,
                10,
            )


def girl_figure(h, x, dress, hair="#8d5524", tie=RED, hands=None):
    p = Person(h, dress, dress, x=x, child=True, skirt=True, hands=hands, shoe=RED)
    p.hair(hair)
    p.pigtails(hair, tie)
    return p


@model("girl")
def girl():
    girl_figure(1.15, 0, "#ec407a", tie="#7e57c2", hands=[(-0.22, 0.4), (0.22, 0.4)])


@model("sister")
def sister():
    big = girl_figure(1.35, -0.24, "#7e57c2", tie=GOLD, hands=[(-0.19, 0.4), (0.19, 0.37)])
    girl_figure(
        0.95,
        0.24,
        "#ffb300",
        hair="#8d5524",
        tie="#7e57c2",
        hands=[((big.hands[1][0] - 0.24) / 0.95, big.hands[1][2] / 0.95), (0.21, 0.36)],
    )


@model("twin")
def twin():
    for x in (-0.23, 0.23):
        p = Person(1.15, "#43a047", "#1565c0", x=x, child=True, hands=[(-0.19, 0.4), (0.19, 0.4)], shoe=RED)
        p.hair("#d84315")
        for i in range(3):
            ball(p.hr * 0.28, p.face((i - 1) * 0.3, 0.72, 1.06), "#d84315", sides=8)
        for z in (0.43, 0.52):
            box((0.256, 0.152, 0.035), (x, 0, z * 1.15), WHITE, bevel=0.008)


@model("friend")
def friend():
    # two children side by side, each with an arm round the other, waving with the free one
    a = Person(1.15, "#1e88e5", "#37474f", x=-0.17, child=True, hands=[(-0.27, 0.72), (0.25, 0.08, 0.52)])
    a.hair(BROWN)
    b = Person(1.15, GOLD, "#6a1b9a", x=0.17, child=True, hands=[(-0.25, 0.1, 0.55), (0.27, 0.72)], skin="#a5673f")
    b.hair("#212121", low=125)
    for s in (-1, 1):
        ball(b.hr * 0.4, (0.17 + s * b.hr * 0.7, 0.02, b.hz + b.hr * 0.8), "#212121")
    heart = [
        (
            0.05 * math.sin(t) ** 3,
            0.003 * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)),
        )
        for t in (i * math.tau / 24 for i in range(24))
    ]
    for p in (a, b):
        extrude(heart, 0.012, RED, at=(p.x, -0.075, 0.52))


@model("child")
def child():
    p = Person(1.05, "#fb8c00", "#1e88e5", child=True, hands=[(-0.3, 0.6), (0.22, 0.4)], shoe=RED)
    p.hair(BROWN, front=68)
    p.hair("#2e7d32", low=62, front=8, size=1.16)
    box((p.hr * 1.0, p.hr * 0.6, p.hr * 0.12), (0, -p.hr * 1.15, p.hz + p.hr * 0.68), "#2e7d32", bevel=0.005)
    hx, hy, hz = p.hands[0]
    tube([(hx, hy, hz), (hx - 0.05, 0, hz + 0.25), (hx - 0.02, 0, 1.05)], 0.006, DARK)
    ball(0.15, (hx - 0.02, 0, 1.22), RED, scale=(1, 1, 1.18))
    cyl(0.028, 0.035, (hx - 0.02, 0, 1.045), RED, r2=0.006)


@model("mum")
def mum():
    p = Person(1.68, "#26a69a", "#5c6bc0", skirt=True, hands=[(0.02, -0.14, 0.55), (0.04, -0.13, 0.63)])
    hair = "#5d4037"
    p.hair(hair)
    for s in (-1, 1):
        ball(p.hr * 0.55, (s * p.hr * 0.88, p.hr * 0.2, p.hz - p.hr * 0.55), hair, scale=(0.6, 0.9, 1.8))
    ball(p.hr * 0.95, (0, p.hr * 0.55, p.hz - p.hr * 0.55), hair, scale=(1, 0.65, 1.25))
    # baby in a blanket, cradled across the front
    ball(0.13, (0.02, -0.21, 1.01), "#fff59d", scale=(1.55, 0.8, 0.8), rot=(0, 22, 0))
    ball(0.092, (-0.17, -0.22, 1.12), SKIN)
    ball(0.095, (-0.18, -0.19, 1.14), "#81d4fa", scale=(1, 0.85, 1))
    for s in (-1, 1):
        ball(0.011, (-0.17 + s * 0.03, -0.31, 1.125), DARK, sides=8)


@model("giant")
def giant():
    p = Person(4.6, "#8d6e63", "#4e6b3a", hands=[(-0.25, 0.47), (0.22, 0.34)], shoe="#3e2723", sleeve="#8d6e63")
    p.hair("#a1481f", low=110)
    ball(p.hr * 0.75, p.face(0, -0.75, 0.85), "#a1481f", scale=(1.25, 0.6, 0.8))
    p.moustache("#a1481f")
    p.line([(-0.7, 0.35), (-0.2, 0.22)], 0.08, "#5d2a10", 1.03)
    p.line([(0.2, 0.22), (0.7, 0.35)], 0.08, "#5d2a10", 1.03)
    box((1.04, 0.62, 0.17), (0, 0, p.hip + 0.19), "#3e2723", bevel=0.03)
    box((0.22, 0.06, 0.17), (0, -0.31, p.hip + 0.19), GOLD, bevel=0.01)
    x, _, z = p.hands[0]
    tube([(x + 0.05, 0, z + 0.25), (x, 0, z), (x - 0.45, 0, z - 1.35)], [0.09, 0.11, 0.32], "#6d4c41", 10)
    # a house that only comes up to the giant's shin
    hx = 0.92
    box((0.8, 0.65, 0.55), (hx, -0.1, 0.275), "#fff3e0")
    w, d = 0.47, 0.39
    mesh(
        [
            (hx - w, -0.1 - d, 0.53),
            (hx + w, -0.1 - d, 0.53),
            (hx + w, -0.1 + d, 0.53),
            (hx - w, -0.1 + d, 0.53),
            (hx - w, -0.1, 0.98),
            (hx + w, -0.1, 0.98),
        ],
        [(0, 1, 5, 4), (2, 3, 4, 5), (1, 2, 5), (3, 0, 4), (0, 3, 2, 1)],
        RED,
    )
    box((0.18, 0.04, 0.32), (hx - 0.18, -0.43, 0.16), "#5d4037")
    box((0.2, 0.04, 0.18), (hx + 0.18, -0.43, 0.3), "#4fc3f7")


@model("teacher")
def teacher():
    p = Person(1.7, "#00897b", "#5d4037", x=-0.42, hands=[(-0.2, 0.46), (0.28, -0.02, 0.73)])
    hair = "#4e342e"
    p.hair(hair)
    ball(p.hr * 0.55, (p.x, p.hr * 0.6, p.hz + p.hr * 0.85), hair)
    p.glasses()
    # board on an easel
    box((0.95, 0.05, 0.72), (0.42, 0.08, 1.18), "#a1887f", bevel=0.01)
    box((0.85, 0.03, 0.62), (0.42, 0.055, 1.18), "#1b5e20")
    text("ABC", 0.27, 0.012, (0.43, 0.036, 1.31), WHITE)
    text("1+2=3", 0.19, 0.012, (0.42, 0.036, 1.03), WHITE)
    for x in (0.02, 0.82):
        rod((x, 0.1, 0.0), (x, 0.1, 0.85), 0.025, "#8d6e63")
    rod((0.42, 0.55, 0.0), (0.42, 0.1, 1.45), 0.025, "#8d6e63")
    box((0.9, 0.1, 0.04), (0.42, 0.04, 0.82), "#8d6e63")
    hx, hy, hz = p.hands[1]
    rod((hx - 0.05, hy, hz - 0.03), (0.3, -0.01, 1.42), 0.012, "#ffcc80")


@model("monster")
def monster():
    fur, deep = "#7e57c2", "#5e35b1"
    ball(0.48, (0, 0, 0.72), fur, scale=(1, 0.85, 1.15), sides=20)
    for s in (-1, 1):
        rod((s * 0.24, 0, 0.4), (s * 0.27, 0, 0.1), 0.12, fur)
        ball(0.17, (s * 0.29, -0.08, 0.08), deep, scale=(1, 1.3, 0.55))
        for i in (-1, 0, 1):
            cyl(0.001, 0.11, (s * 0.29 + i * 0.085, -0.31, 0.05), WHITE, axis="y", r2=0.038)
        tube([(s * 0.42, 0, 0.82), (s * 0.66, -0.06, 0.78), (s * 0.72, -0.12, 1.02)], [0.12, 0.09, 0.08], fur, 10)
        ball(0.11, (s * 0.72, -0.12, 1.05), deep)
        for i in (-1, 0, 1):
            tube([(s * 0.72 + i * 0.06, -0.14, 1.1), (s * 0.72 + i * 0.1, -0.17, 1.24)], [0.032, 0.002], WHITE, 8)
        tube([(s * 0.22, 0, 1.18), (s * 0.38, 0, 1.38), (s * 0.34, 0, 1.55)], [0.1, 0.065, 0.004], "#ffe0b2", 10)
        ball(0.115, (s * 0.17, -0.36, 0.98), WHITE)
        ball(0.05, (s * 0.15, -0.46, 0.97), DARK)
        rod((s * 0.04, -0.44, 1.08), (s * 0.3, -0.4, 1.17), 0.028, "#311b92")
    ball(0.27, (0, -0.31, 0.62), "#311b92", scale=(1.15, 0.5, 0.65))
    for i in range(4):
        x = -0.18 + 0.12 * i
        cyl(0.045, 0.1, (x, -0.43, 0.715), WHITE, r2=0.002, rot=(180, 0, 0))
    for x in (-0.12, 0.12):
        cyl(0.05, 0.11, (x, -0.43, 0.525), WHITE, r2=0.002)
    for x, z in ((-0.33, 0.55), (0.34, 0.72), (0.27, 0.42)):
        ball(0.06, (x, -0.29 if z > 0.5 else -0.27, z), "#b39ddb", scale=(1, 0.5, 1))


@model("hero")
def hero():
    p = Person(1.8, "#1565c0", "#1565c0", hands=[(-0.14, 0.45), (0.2, 1.04)], shoe=RED)
    p.hair("#212121", front=70)
    box((p.hr * 1.75, p.hr * 0.16, p.hr * 0.46), (0, -p.hr * 0.92, p.hz + p.hr * 0.07), RED, bevel=0.01)
    for s in (-1, 1):
        ball(p.hr * 0.12, (s * p.hr * 0.36, -p.hr * 1.01, p.hz + p.hr * 0.07), WHITE, sides=8)
        rod((s * 0.099, 0, 0.05), (s * 0.099, 0, 0.36), 0.092, RED)
    box((0.4, 0.24, 0.07), (0, 0, p.hip + 0.07), GOLD, bevel=0.01)
    extrude([(-0.13, 1.33), (0.13, 1.33), (0, 1.11)], 0.03, GOLD, at=(0, -0.12, 0))
    extrude(star_outline(5, 0.055, 0.024), 0.02, RED, at=(0, -0.14, 1.265))
    # cape, flying out behind
    rows = [(1.43, 0.05, 0.2), (1.1, 0.25, 0.3), (0.75, 0.37, 0.43), (0.38, 0.5, 0.52)]
    verts = []
    for dy in (0, 0.03):
        for z, y, w in rows:
            verts += [(-w, y + dy, z), (w, y + dy, z)]
    faces = []
    for i in range(3):
        a = 2 * i
        faces += [
            (a, a + 1, a + 3, a + 2),
            (a + 8, a + 10, a + 11, a + 9),
            (a, a + 2, a + 10, a + 8),
            (a + 1, a + 9, a + 11, a + 3),
        ]
    faces += [(0, 8, 9, 1), (6, 7, 15, 14)]
    mesh(verts, faces, RED)


@model("captain")
def captain():
    navy = "#1a237e"
    p = Person(1.8, navy, "#1a237e", hands=[(-0.2, 0.43), (0.27, -0.08, 0.55)], shoe="#111111")
    p.hair(GREY, low=115)
    ball(p.hr * 0.72, p.face(0, -0.72, 0.85), GREY, scale=(1.2, 0.6, 0.75))
    p.moustache(GREY)
    z = p.hz + p.hr * 0.62
    cyl(p.hr * 1.02, p.hr * 0.3, (0, 0, z), "#111111")
    cyl(p.hr * 1.05, p.hr * 0.45, (0, 0, z + p.hr * 0.37), WHITE, r2=p.hr * 1.35, bevel=0.008)
    ball(p.hr * 0.85, (0, -p.hr * 0.75, z - p.hr * 0.1), "#111111", scale=(1.1, 0.75, 0.16), rot=(12, 0, 0))
    ball(p.hr * 0.2, (0, -p.hr * 1.02, z + p.hr * 0.12), GOLD)
    for x in (-0.07, 0.07):
        for k in range(4):
            ball(0.022, (x, -0.118, 0.9 + k * 0.13), GOLD, sides=8)
    for s in (-1, 1):
        box((0.14, 0.17, 0.04), (s * 0.2, 0, p.top + 0.005), GOLD, bevel=0.01)
    # ship's wheel
    c = (0.54, -0.15, 0.95)
    wood = "#8d4b1f"
    torus(0.23, 0.032, c, wood, axis="y")
    cyl(0.065, 0.08, c, GOLD, axis="y")
    for i in range(8):
        a = math.radians(i * 45)
        tip = (c[0] + 0.33 * math.cos(a), c[1], c[2] + 0.33 * math.sin(a))
        rod(c, tip, 0.018, wood)
        ball(0.033, tip, wood, sides=8)
    rod((c[0], c[1] + 0.05, 0.02), (c[0], c[1] + 0.05, c[2]), 0.05, wood)
    cyl(0.15, 0.05, (c[0], c[1] + 0.05, 0.025), wood)


@model("ghost")
def ghost():
    n, _k = 40, 18
    white = "#f4f7fb"
    profile = [
        (0.45, 0.0),
        (0.37, 0.2),
        (0.32, 0.45),
        (0.3, 0.65),
        (0.3, 0.85),
        (0.28, 1.0),
        (0.23, 1.11),
        (0.14, 1.19),
        (0.001, 1.22),
    ]
    verts, faces = [], []
    for j, (r, z) in enumerate(profile):
        for i in range(n):
            a = math.tau * i / n
            wave = math.cos(a * 7)
            f = max(0.0, 1 - z / 0.6)
            rr = r * (1 + 0.13 * wave * f)
            verts.append((rr * math.cos(a), rr * math.sin(a), z + (0.09 * (1 + wave) if j == 0 else 0)))
    for j in range(len(profile) - 1):
        for i in range(n):
            a, b = j * n + i, j * n + (i + 1) % n
            faces.append((a, b, b + n, a + n))
    faces.append(tuple(range((len(profile) - 1) * n, len(profile) * n)))
    faces.append(tuple(reversed(range(n))))
    mesh(verts, faces, white)
    for s in (-1, 1):
        ball(0.062, (s * 0.11, -0.27, 0.91), "#111111", scale=(0.85, 0.6, 1.3))
        tube([(s * 0.24, 0, 0.72), (s * 0.45, -0.08, 0.72), (s * 0.57, -0.14, 0.87)], [0.11, 0.085, 0.05], white, 12)
        ball(0.052, (s * 0.57, -0.14, 0.87), white)
    ball(0.075, (0, -0.28, 0.69), "#111111", scale=(0.9, 0.55, 1.35))


def old_hair(p, colour):
    p.line([(-0.55, 0.3), (-0.22, 0.34)], 0.07, colour, 1.03)
    p.line([(0.22, 0.34), (0.55, 0.3)], 0.07, colour, 1.03)


def stick(p, hand):
    x, y, z = p.hands[hand]
    tube(
        [(x, y - 0.02, 0.015), (x, y - 0.02, z + 0.02), (x, y + 0.02, z + 0.07), (x, y + 0.09, z + 0.05)],
        0.022,
        "#5d4037",
    )


@model("grandfather")
def grandfather():
    p = Person(1.68, "#8d9a5b", "#6d4c41", hands=[(-0.25, -0.05, 0.47), (0.18, 0.43)])
    p.hair(WHITE, low=122, front=62, start=52, size=1.1)
    for s in (-1, 1):
        ball(p.hr * 0.3, (s * p.hr * 0.98, 0, p.hz + p.hr * 0.05), WHITE)
    p.moustache(WHITE)
    p.glasses()
    old_hair(p, WHITE)
    box((0.07, 0.025, 0.4), (0, -0.1, 1.07), "#fff8e1")
    for k in range(4):
        ball(0.018, (0.055, -0.108, 0.86 + k * 0.11), "#4e342e", sides=8)
    stick(p, 0)


@model("grandmother")
def grandmother():
    p = Person(1.55, "#ad1457", "#546e7a", skirt=True, hands=[(-0.25, -0.05, 0.47), (0.1, -0.13, 0.52)], shoe="#4e342e")
    p.hair(GREY, front=66, size=1.11)
    ball(p.hr * 0.55, (0, p.hr * 0.25, p.hz + p.hr * 1.18), GREY)
    p.glasses("#8d6e63")
    # lilac shawl and a handbag
    cyl(0.29, 0.25, (0, 0, p.top - 0.09), "#b39ddb", r2=0.07, sides=20)
    ball(0.028, (0, -0.19, p.top - 0.13), GOLD)
    x, y, z = p.hands[1]
    box((0.2, 0.09, 0.15), (x, y, z - 0.14), "#5d4037", bevel=0.025)
    tube(arc((x, y, z - 0.07), 0.065, 0, 180), 0.012, "#5d4037")
    stick(p, 0)


def brim_hat(p, colour, band, brim=1.6, crown=0.95, tall=0.85):
    z = p.hz + p.hr * 0.6
    cyl(p.hr * brim, p.hr * 0.13, (p.x, 0, z), colour, sides=24)
    cyl(p.hr * 1.03, p.hr * tall, (p.x, 0, z + p.hr * tall / 2), colour, r2=p.hr * crown * 0.85, bevel=p.hr * 0.18)
    cyl(p.hr * 1.05, p.hr * 0.24, (p.x, 0, z + p.hr * 0.17), band, r2=p.hr * 1.02)


@model("spy")
def spy():
    coat = "#37474f"
    p = Person(1.75, coat, coat, hands=[(-0.11, -0.19, 0.67), (0.11, -0.19, 0.67)], shoe="#111111", smile=False)
    p.hair("#212121")
    p.glasses("#111111", shade=True)
    brim_hat(p, "#263238", "#111111", brim=1.7)
    cyl(0.23, 0.45, (0, 0, 0.62), coat, r2=0.17)
    for s in (-1, 1):
        extrude(
            [(s * 0.04, p.top - 0.08), (s * 0.2, p.top + 0.09), (s * 0.19, p.top - 0.08)],
            0.04,
            "#546e7a",
            at=(0, -0.08, 0),
        )
    # peeking over a newspaper
    for s in (-1, 1):
        box((0.27, 0.018, 0.36), (s * 0.128, -0.36, 1.21), "#eeeeee", rot=(0, 0, s * 9))
        for k in range(5):
            box((0.2, 0.008, 0.017), (s * 0.13, -0.373, 1.09 + k * 0.047), "#757575", rot=(0, 0, s * 9))
        box((0.2, 0.008, 0.05), (s * 0.13, -0.373, 1.345), "#212121", rot=(0, 0, s * 9))


@model("detective")
def detective():
    tweed, dark = "#a1784f", "#6d4c2f"
    p = Person(1.75, tweed, "#4e342e", hands=[(-0.2, 0.43), (0.24, -0.16, 0.66)], shoe="#3e2723")
    p.hair(BROWN)
    cyl(0.25, 0.5, (0, 0, 0.64), tweed, r2=0.18)
    cyl(0.3, 0.27, (0, 0, p.top - 0.11), dark, r2=0.07, sides=20)
    # deerstalker: dome, two peaks, tied ear flaps
    p.hair(tweed, low=68, front=8, size=1.17)
    for s in (-1, 1):
        ball(p.hr * 0.75, (0, s * p.hr * 1.05, p.hz + p.hr * 0.55), dark, scale=(1, 0.95, 0.16), rot=(-s * 14, 0, 0))
        ball(p.hr * 0.5, (s * p.hr * 1.08, 0, p.hz + p.hr * 0.55), dark, scale=(0.3, 0.9, 1))
    ball(p.hr * 0.18, (0, 0, p.hz + p.hr * 1.2), dark)
    x, y, z = p.hands[1]
    rod((x, y, z - 0.02), (x + 0.04, y - 0.02, z + 0.12), 0.028, "#212121")
    c = (x + 0.08, y - 0.03, z + 0.27)
    torus(0.15, 0.028, c, "#212121", axis="y")
    cyl(0.145, 0.012, c, "#b3e5fc", axis="y")


@model("thief")
def thief():
    p = Person(1.72, WHITE, "#212121", hands=[(-0.27, -0.05, 0.53), (0.09, -0.07, 0.82)], shoe="#111111")
    for k in range(4):
        box((0.385, 0.229, 0.055), (0, 0, 0.84 + k * 0.13), "#212121", bevel=0.02)
    p.hair("#212121", low=75, front=20, size=1.13)
    ball(p.hr * 0.22, (0, 0, p.hz + p.hr * 1.18), "#212121")
    box((p.hr * 1.8, p.hr * 0.18, p.hr * 0.46), (0, -p.hr * 0.91, p.hz + p.hr * 0.06), "#111111", bevel=0.012)
    for s in (-1, 1):
        ball(p.hr * 0.13, (s * p.hr * 0.36, -p.hr * 1.01, p.hz + p.hr * 0.06), WHITE, sides=8)
        ball(p.hr * 0.07, (s * p.hr * 0.36, -p.hr * 1.12, p.hz + p.hr * 0.06), DARK, sides=8)
    # swag sack over the shoulder
    sack = "#c8a165"
    ball(0.27, (0.34, 0.16, 1.3), sack, scale=(1, 0.95, 1.05))
    hx, hy, hz = p.hands[1]
    tube([(0.3, 0.12, 1.45), (hx + 0.02, hy + 0.03, hz)], [0.1, 0.035], sack, 10)
    ball(0.055, (hx - 0.02, hy - 0.01, hz - 0.05), sack)
    text("$", 0.3, 0.02, (0.39, -0.105, 1.29), "#2e7d32")


@model("judge")
def judge():
    black = "#212121"
    p = Person(1.72, black, black, robe=True, hands=[(-0.27, -0.08, 0.6), (0.18, 0.45)], sleeve=black)
    wig = "#eeeae0"
    p.hair(wig, low=115, front=62, size=1.12)
    for s in (-1, 1):
        for k in range(5):
            ball(p.hr * 0.34, (s * p.hr * 1.02, -p.hr * 0.05, p.hz + p.hr * (0.25 - k * 0.38)), wig, sides=10)
        box((0.06, 0.025, 0.19), (s * 0.035, -0.115, p.top - 0.1), WHITE, rot=(0, -s * 9, 0))
    for i in range(5):
        ball(p.hr * 0.3, p.face((i - 2) * 0.3, 0.76, 1.08), wig, sides=10)
    x, y, z = p.hands[0]
    rod((x + 0.01, y, z - 0.07), (x - 0.02, y, z + 0.24), 0.024, "#8d5524")
    cyl(0.08, 0.24, (x - 0.02, y, z + 0.27), "#a0622d", axis="x", bevel=0.015)
    for s in (-1, 1):
        cyl(0.083, 0.025, (x - 0.02 + s * 0.07, y, z + 0.27), GOLD, axis="x")


@model("farmer")
def farmer():
    denim, plaid = "#1e5aa8", "#c62828"
    p = Person(1.75, plaid, denim, hands=[(-0.28, -0.05, 0.6), (0.19, 0.44)], shoe="#5d4037")
    p.hair(BROWN)
    brim_hat(p, "#e8c15a", "#8d6e63", brim=1.9, tall=0.75)
    # dungarees: bib and straps
    box((0.27, 0.04, 0.3), (0, -0.11, 0.96), denim, bevel=0.01)
    for s in (-1, 1):
        box((0.05, 0.03, 0.36), (s * 0.11, -0.112, 1.23), denim)
        ball(0.022, (s * 0.11, -0.135, 1.09), GOLD, sides=8)
        rod((s * 0.096, 0, 0.04), (s * 0.096, 0, 0.3), 0.092, "#4e342e")
    x, y, _z = p.hands[0]
    rod((x, y, 0.02), (x, y, 1.55), 0.022, "#a1887f")
    rod((x - 0.12, y, 1.55), (x + 0.12, y, 1.55), 0.02, STEEL)
    for dx in (-0.115, 0, 0.115):
        tube([(x + dx, y, 1.55), (x + dx, y, 1.84)], [0.018, 0.005], STEEL, 8)


@model("nurse")
def nurse():
    blue = "#29b6c6"
    p = Person(1.68, blue, blue, hands=[(-0.14, -0.15, 0.55), (0.04, -0.14, 0.6)], shoe=WHITE)
    hair = "#4e342e"
    p.hair(hair)
    ball(p.hr * 0.55, (0, p.hr * 1.0, p.hz - p.hr * 0.1), hair)
    z = p.hz + p.hr * 0.98
    box((p.hr * 1.45, p.hr * 0.75, p.hr * 0.62), (0, -p.hr * 0.22, z), WHITE, bevel=0.015)
    for size in ((0.45, 0.13), (0.13, 0.45)):
        box((p.hr * size[0], p.hr * 0.06, p.hr * size[1]), (0, -p.hr * 0.61, z), RED)
    # clipboard and a stethoscope
    box((0.25, 0.025, 0.33), (-0.08, -0.265, 1.0), "#8d6e63", bevel=0.008, rot=(-8, 0, 0))
    box((0.2, 0.012, 0.26), (-0.08, -0.281, 0.985), WHITE, rot=(-8, 0, 0))
    box((0.09, 0.03, 0.035), (-0.08, -0.262, 1.165), STEEL)
    for k in range(4):
        box((0.14, 0.008, 0.012), (-0.08, -0.29, 0.915 + k * 0.05), "#607d8b", rot=(-8, 0, 0))
    tube(
        [
            (-0.07, -0.07, p.top + 0.02),
            (-0.09, -0.125, 1.28),
            (0.02, -0.13, 1.19),
            (0.11, -0.125, 1.27),
            (0.07, -0.07, p.top + 0.02),
        ],
        0.014,
        "#37474f",
    )
    cyl(0.038, 0.03, (0.02, -0.14, 1.18), STEEL, axis="y")


@model("angel")
def angel():
    gown = "#fafafa"
    p = Person(1.65, gown, gown, robe=True, feet=False, hands=[(-0.035, -0.17, 0.68), (0.035, -0.17, 0.68)])
    hair = "#f6c945"
    p.hair(hair)
    for s in (-1, 1):
        ball(p.hr * 0.55, (s * p.hr * 0.85, p.hr * 0.25, p.hz - p.hr * 0.55), hair, scale=(0.7, 0.9, 1.6))
        wing = [
            (0.04, 1.3),
            (0.3, 1.6),
            (0.62, 1.78),
            (0.82, 1.72),
            (0.77, 1.5),
            (0.82, 1.42),
            (0.68, 1.25),
            (0.71, 1.15),
            (0.53, 1.02),
            (0.55, 0.91),
            (0.34, 0.9),
            (0.27, 0.75),
            (0.08, 1.02),
        ]
        extrude([(s * u, v) for u, v in wing], 0.07, "#dcebfa", at=(0, 0.16, 0), bevel=0.02)
    torus(p.hr * 0.9, 0.025, (0, 0, p.hz + p.hr * 1.45), GOLD)
    rod((0, p.hr * 0.6, p.hz + p.hr * 0.6), (0, p.hr * 0.88, p.hz + p.hr * 1.45), 0.008, GOLD)
    cyl(0.192, 0.05, (0, 0, p.hip + 0.04), GOLD)


@model("dancer")
def dancer():
    pink, deep = "#f48fb1", "#ec407a"
    p = Person(1.6, deep, None, hands=[(-0.22, 1.02), (0.3, 0.7)], sleeve=SKIN, feet=False)
    # one leg on pointe, the other stretched out to the side and behind
    hip = p.hip + 0.04
    rod((-0.06, 0, hip), (-0.05, 0, 0.11), 0.052, SKIN)
    tube([(-0.05, 0, 0.13), (-0.05, -0.005, 0.0)], [0.056, 0.03], deep, 10)
    tube([(0.07, 0, hip), (0.66, 0.2, 0.52)], [0.06, 0.045], SKIN, 10)
    tube([(0.63, 0.19, 0.53), (0.77, 0.237, 0.47)], [0.052, 0.022], deep, 10)
    hair = "#5d4037"
    p.hair(hair)
    ball(p.hr * 0.55, (0, p.hr * 0.45, p.hz + p.hr * 0.95), hair)
    n = 48
    for z, r, colour in ((p.hip + 0.07, 0.48, pink), (p.hip + 0.025, 0.43, "#f8bbd0")):
        verts = [(0, 0, z + 0.07)]
        for i in range(n):
            a = math.tau * i / n
            rr = r * (1 if i % 2 else 0.9)
            verts.append((rr * math.cos(a), rr * math.sin(a), z - 0.02))
        verts.append((0, 0, z - 0.02))
        faces = []
        for i in range(n):
            a, b = 1 + i, 1 + (i + 1) % n
            faces += [(0, a, b), (n + 1, b, a)]
        mesh(verts, faces, colour)


@model("policeman")
def policeman():
    navy = "#14285a"
    p = Person(1.8, navy, navy, hands=[(-0.2, 0.43), (0.25, -0.08, 0.77)], shoe="#111111")
    p.hair(BROWN)
    z = p.hz + p.hr * 0.55
    lathe(
        [
            (p.hr * 1.14, 0),
            (p.hr * 1.08, p.hr * 0.45),
            (p.hr * 0.82, p.hr * 1.0),
            (p.hr * 0.45, p.hr * 1.33),
            (0, p.hr * 1.45),
        ],
        navy,
        at=(0, 0, z),
    )
    cyl(p.hr * 1.3, p.hr * 0.12, (0, 0, z + p.hr * 0.03), "#111111")
    ball(p.hr * 0.18, (0, 0, z + p.hr * 1.5), STEEL)
    extrude(star_outline(8, p.hr * 0.38, p.hr * 0.22), 0.025, "#eceff1", at=(0, -p.hr * 1.08, z + p.hr * 0.5))
    box((0.41, 0.25, 0.08), (0, 0, p.hip + 0.08), "#111111", bevel=0.01)
    box((0.09, 0.03, 0.065), (0, -0.13, p.hip + 0.08), STEEL)
    extrude(star_outline(6, 0.055, 0.032), 0.025, "#eceff1", at=(0.09, -0.12, 1.32))
    for k in range(3):
        ball(0.018, (0, -0.116, 0.94 + k * 0.13), STEEL, sides=8)
    # raised hand holds a stop sign
    x, y, hz = p.hands[1]
    rod((x, y - 0.02, hz - 0.08), (x, y - 0.02, hz + 0.26), 0.018, WHITE)
    cyl(0.18, 0.035, (x, y - 0.02, hz + 0.42), RED, axis="y", sides=8)
    text("STOP", 0.11, 0.008, (x, y - 0.042, hz + 0.42), WHITE)


@model("knight")
def knight():
    steel, dark = "#b8c4cc", "#78909c"
    p = Person(1.8, steel, steel, hands=[(-0.27, -0.08, 0.53), (0.19, -0.12, 0.55)], shoe=dark, skin=dark, smile=False)
    # great helm with a slit and a plume
    z = p.hz
    lathe(
        [(p.hr * 1.1, -p.hr * 1.05), (p.hr * 1.15, p.hr * 0.55), (p.hr * 0.75, p.hr * 1.05), (0, p.hr * 1.2)],
        steel,
        at=(0, 0, z),
    )
    box((p.hr * 1.55, p.hr * 0.2, p.hr * 0.22), (0, -p.hr * 1.08, z + p.hr * 0.1), "#111111")
    box((p.hr * 0.18, p.hr * 0.2, p.hr * 1.5), (0, -p.hr * 1.11, z - p.hr * 0.3), dark)
    tube(
        [
            (0, 0, z + p.hr * 1.1),
            (0, p.hr * 0.3, z + p.hr * 1.9),
            (0, p.hr * 1.3, z + p.hr * 1.8),
            (0, p.hr * 1.8, z + p.hr * 1.0),
        ],
        [p.hr * 0.18, p.hr * 0.42, p.hr * 0.35, p.hr * 0.06],
        RED,
        12,
    )
    for s in (-1, 1):
        ball(0.105, (s * 0.2, 0, p.top - 0.05), dark)
        ball(0.062, (s * 0.099, -0.035, 0.42), dark)
    box((0.41, 0.245, 0.06), (0, 0, p.hip + 0.09), "#5d4037", bevel=0.01)
    x, y, hz = p.hands[0]
    cyl(0.025, 0.16, (x, y, hz), "#5d4037")
    box((0.22, 0.05, 0.04), (x, y, hz + 0.09), GOLD, bevel=0.008)
    ball(0.035, (x, y, hz - 0.09), GOLD)
    extrude([(-0.045, 0), (0.045, 0), (0.045, 0.7), (0, 0.82), (-0.045, 0.7)], 0.02, "#e8eef2", at=(x, y, hz + 0.1))
    x, y, hz = p.hands[1]
    shield = [(-0.23, 0.24), (0.23, 0.24), (0.22, -0.02), (0.13, -0.2), (0, -0.3), (-0.13, -0.2), (-0.22, -0.02)]
    extrude(shield, 0.05, "#1e50b4", at=(x + 0.03, y - 0.06, hz + 0.08), bevel=0.012)
    box((0.08, 0.02, 0.48), (x + 0.03, y - 0.09, hz + 0.06), GOLD)
    box((0.42, 0.02, 0.08), (x + 0.03, y - 0.092, hz + 0.17), GOLD)


@model("gnome")
def gnome():
    blue, red = "#1976d2", "#e53935"
    for s in (-1, 1):
        ball(0.055, (s * 0.06, -0.035, 0.04), "#5d4037", scale=(1, 1.45, 0.75))
        rod((s * 0.055, 0, 0.05), (s * 0.055, 0, 0.14), 0.04, "#2e7d32")
    cyl(0.145, 0.19, (0, 0, 0.2), blue, r2=0.085, bevel=0.015)
    cyl(0.132, 0.035, (0, 0, 0.17), "#3e2723", r2=0.122)
    box((0.045, 0.025, 0.04), (0, -0.128, 0.17), GOLD)
    for s in (-1, 1):
        rod((s * 0.08, 0, 0.27), (s * 0.16, -0.03, 0.17), 0.033, blue)
        ball(0.033, (s * 0.165, -0.033, 0.16), SKIN)
        ball(0.022, (s * 0.092, -0.01, 0.34), SKIN)
    ball(0.095, (0, 0, 0.35), SKIN)
    tube([(0, -0.07, 0.33), (0, -0.11, 0.27), (0, -0.115, 0.17)], [0.075, 0.06, 0.004], WHITE, 14)
    for s in (-1, 1):
        ball(0.04, (s * 0.038, -0.092, 0.325), WHITE, scale=(1.35, 0.65, 0.65), rot=(0, s * 22, 0))
        ball(0.012, (s * 0.033, -0.09, 0.377), DARK, sides=8)
    ball(0.026, (0, -0.105, 0.348), "#e8967a")
    cyl(0.115, 0.02, (0, 0.005, 0.402), red)
    tube([(0, 0.005, 0.4), (0, 0.01, 0.5), (0, 0.03, 0.59), (0.015, 0.06, 0.66)], [0.105, 0.065, 0.03, 0.004], red, 16)
