"""Tuppence, the robot postie of Post Island: small, round and eager, with two bright headlamps so it is always clear
which way she faces, and a satchel of post on her back. Drawn to be read from above and behind, about 70 cm tall."""

import math

from modelkit import Material, Model, Tests, box, cylinder, difference, sphere, torus, tube

TEAL = Material("teal shell", (0.13, 0.66, 0.62), roughness=0.45)
DARK = Material("dark teal", (0.07, 0.36, 0.38), roughness=0.55)
CREAM = Material("cream face", (0.98, 0.94, 0.84), roughness=0.6)
LAMP = Material("headlamp", (1.0, 0.9, 0.45), roughness=0.2)
BRASS = Material("brass", (0.95, 0.72, 0.25), roughness=0.4)
RED = Material("post red", (0.86, 0.17, 0.17), roughness=0.5)
LEATHER = Material("satchel", (0.62, 0.36, 0.18), roughness=0.8)
PAPER = Material("letters", (0.99, 0.98, 0.95), roughness=0.9)
TYRE = Material("tyre", (0.16, 0.17, 0.2), roughness=0.9)

X = (0, math.pi / 2, 0)  # turns a cylinder to lie along X
Y = (math.pi / 2, 0, 0)  # and this one along Y
R = 0.25  # her round body
MIDDLE = 0.35
SECTIONS = {"full": 40, "medium": 24, "low": 12}
ROUND = {"full": 4, "medium": 3, "low": 2}


def build(detail: str = "full") -> Model:
    n, k = SECTIONS[detail], ROUND[detail]
    m = Model("robot_postie")
    body = m.part("body", mass=14)
    body.add(sphere(R, subdivisions=k), TEAL, at=(0, 0, MIDDLE), name="body")
    body.add(torus(0.232, 0.014, major_sections=n, minor_sections=8), DARK, at=(0, 0, MIDDLE - 0.08), name="seam")
    # The face: a cream patch set into the front, two headlamps on it and a smile under them.
    face = sphere(0.2, subdivisions=k).apply_scale((0.95, 0.5, 0.68)).apply_translation((0, -0.165, MIDDLE + 0.055))
    body.add(face, CREAM, name="face")
    for side in (-1, 1):
        x, hand = side * 0.088, "right" if side < 0 else "left"
        body.add(cylinder(0.066, 0.06, sections=n), DARK, at=(x, -0.243, MIDDLE + 0.085), rpy=Y, name=f"{hand} lamp rim")
        body.add(sphere(0.053, subdivisions=max(2, k - 1)), LAMP, at=(x, -0.262, MIDDLE + 0.085), name=f"{hand} lamp")
        body.add(sphere(0.02, subdivisions=2), DARK, at=(x, -0.304, MIDDLE + 0.085), name=f"{hand} pupil")
        # Stubby arms, held a little forward as if about to go.
        arm = tube([(side * 0.22, 0, MIDDLE), (side * 0.295, -0.03, MIDDLE - 0.05), (side * 0.3, -0.085, MIDDLE - 0.1)], 0.026, sections=max(8, n // 3))
        body.add(arm, DARK, name=f"{hand} arm")
        body.add(sphere(0.045, subdivisions=max(2, k - 1)), BRASS, at=(side * 0.3, -0.1, MIDDLE - 0.11), name=f"{hand} hand")
        # Wheels under her, so she trundles.
        body.add(cylinder(0.1, 0.07, sections=n), TYRE, at=(side * 0.13, 0, 0.1), rpy=X, name=f"{hand} wheel")
        body.add(cylinder(0.05, 0.09, sections=n), BRASS, at=(side * 0.13, 0, 0.1), rpy=X, name=f"{hand} hub")
    body.add(box((0.2, 0.05, 0.06)), DARK, at=(0, 0, 0.115), name="axle")
    if detail != "low":
        curve = [(0.05 * math.cos(math.pi * i / 10), -0.03 - 0.03 * math.sin(math.pi * i / 10)) for i in range(11)]
        smile = [(x, -0.165 - 0.1 * math.sqrt(1 - (x / 0.19) ** 2 - (z / 0.136) ** 2), MIDDLE + 0.055 + z) for x, z in curve]
        body.add(tube(smile, 0.007, sections=8), DARK, name="smile")
    # A postie's cap with a peak over the lamps.
    cap = difference(sphere(0.165, subdivisions=max(2, k - 1)).apply_scale((1, 1, 0.75)), box((0.5, 0.5, 0.3)).apply_translation((0, 0, -0.15)))
    body.add(cap.apply_translation((0, 0.01, MIDDLE + 0.195)), RED, name="cap")
    body.add(cylinder(0.17, 0.022, sections=n), DARK, at=(0, 0.01, MIDDLE + 0.2), name="cap band")
    peak = cylinder(0.12, 0.014, sections=n).apply_scale((1, 0.8, 1)).apply_translation((0, -0.14, MIDDLE + 0.196))
    body.add(peak, DARK, name="cap peak")
    body.add(sphere(0.026, subdivisions=2), BRASS, at=(0, -0.146, MIDDLE + 0.245), name="cap badge")
    # The satchel, with letters looking out of it.
    body.add(box((0.27, 0.12, 0.2), bevel=0.018), LEATHER, at=(0, 0.275, MIDDLE - 0.01), name="satchel")
    body.add(box((0.285, 0.022, 0.12), bevel=0.008), LEATHER, at=(0, 0.338, MIDDLE + 0.03), name="flap")
    body.add(box((0.045, 0.018, 0.045)), BRASS, at=(0, 0.354, MIDDLE - 0.018), name="buckle")
    for x, up, lean in ((-0.06, 0.12, 0.12), (0.05, 0.13, -0.1)):
        body.add(box((0.12, 0.012, 0.12)), PAPER, at=(x, 0.27, MIDDLE + up), rpy=(0, lean, 0), name=f"letter {'one' if x < 0 else 'two'}")
    return m


def tests(t: Tests) -> None:
    low, high = t.bounds("body")
    t.check("about 70 cm tall", 0.6 < high[2] - low[2] < 0.8, f"{high[2] - low[2]:.3f}")
    t.check("she fits a one metre square", all(b - a < 0.8 for a, b in zip(low[:2], high[:2], strict=True)))
    t.check("her lamps are at the front", low[1] < -0.29, f"{low[1]:.3f}")
