"""Household scissors, 22 cm, lying flat: two crossed halves turning on one pivot screw."""

import math

from modelkit import Material, Model, Tests, box, chamfer, cylinder, difference, extrude, lathe, tube, union

STEEL = Material("stainless steel", (0.74, 0.76, 0.79), roughness=0.28, metallic=1.0)
SCREW = Material("screw steel", (0.5, 0.52, 0.55), roughness=0.35, metallic=1.0)
GRIP = Material("orange plastic", (0.93, 0.36, 0.05), roughness=0.45)

R = 0.0048     # half thickness of the moulded grips; also the plane where the blades slide
T = 0.0025     # blade thickness
HOLE = 0.0027  # pivot hole radius

# Lower half, closed: blade to +X on the +Y side, shank crossing to -Y behind the pivot.
OUTLINE = [
    (0.118, 0.0004), (0.104, 0.0048), (0.075, 0.0081), (0.040, 0.0101), (0.010, 0.0112),
    (-0.004, 0.0105), (-0.013, 0.0066), (-0.030, -0.0032), (-0.046, -0.0110), (-0.055, -0.0165),
    (-0.047, -0.0225), (-0.033, -0.0165), (-0.014, -0.0095), (0.000, -0.0095), (0.010, -0.0052),
    (0.020, -0.0031), (0.118, -0.0006),
]


def steel_half(side, z0, outer):
    """side +1 as drawn, -1 mirrored."""
    blade = extrude([(x, side * y) for x, y in OUTLINE], T).apply_translation((0, 0, z0))
    blade = chamfer(blade, 0.0005)
    return difference(blade, cylinder(HOLE, T + 0.002).apply_translation((0, 0, z0 + T / 2)))


def grip(cx, cy, a, b, neck):
    n = 48
    loop = [(cx + a * math.cos(2 * math.pi * i / n), cy + b * math.sin(2 * math.pi * i / n), R) for i in range(n + 1)]
    return union(tube(loop, R), tube([(x, y, R) for x, y in neck], R))


def build() -> Model:
    m = Model("scissors")
    lower = m.part("lower_half", mass=0.05)
    lower.add(steel_half(1, R - T, "<Z"), STEEL, name="lower blade")
    lower.add(grip(-0.069, -0.022, 0.019, 0.0145, [(-0.038, -0.0142), (-0.048, -0.0185), (-0.056, -0.0140)]),
              GRIP, name="thumb grip")
    # Pivot screw: a post through both blades, a slotted head on top and a nut face underneath.
    lower.add(cylinder(0.0025, T * 2 + 0.0004), SCREW, at=(0, 0, R), name="pivot post")
    head = lathe([(0, 0), (0.0055, 0), (0.0055, 0.001), (0.0051, 0.0014), (0, 0.0014)]).apply_translation((0, 0, R + T))
    slot = box((0.009, 0.0012, 0.001)).apply_translation((0, 0, R + T + 0.0012))
    lower.add(difference(head, slot), SCREW, name="screw head")
    lower.add(cylinder(0.0042, 0.001), SCREW, at=(0, 0, R - T - 0.0005), name="screw nut")

    upper = m.part("upper_half", mass=0.055)
    upper.add(steel_half(-1, R, ">Z"), STEEL, name="upper blade")
    upper.add(grip(-0.075, 0.027, 0.027, 0.016, [(-0.038, 0.0142), (-0.048, 0.0185), (-0.055, 0.0170)]),
              GRIP, name="finger grip")

    m.joint("pivot", "hinge", "lower_half", "upper_half", origin=(0, 0, R), axis=(0, 0, -1), lower=0, upper=0.9)
    return m


def tests(t: Tests) -> None:
    shut = t.bounds("upper_half")
    low = t.bounds("lower_half")
    t.check("about 22 cm long", 0.20 < low[1][0] - min(low[0][0], shut[0][0]) < 0.24, f"{low} {shut}")
    t.check("lies on the table", abs(min(low[0][2], shut[0][2])) < 0.0005, f"{low[0][2]} {shut[0][2]}")
    with t.pose(pivot=0.9):
        opened = t.bounds("upper_half")
        t.check("the upper blade swings out to -Y", opened[0][1] < shut[0][1] - 0.05, f"{opened}")
        t.check("its finger grip swings out to +Y", opened[1][1] > shut[1][1] + 0.02, f"{opened}")
        t.check("it stays flat on the pivot", abs(opened[0][2] - shut[0][2]) < 0.0005 and abs(opened[1][2] - shut[1][2]) < 0.0005)
