"""An office chair: gas lift, swivel seat, reclining back, five swivelling twin-wheel castors."""

import math

from modelkit import Material, Model, Tests, box, cylinder, extrude, intersection, lathe, torus, tube, union

PLASTIC = Material("black nylon", (0.09, 0.09, 0.1), roughness=0.5)
RUBBER = Material("tyre", (0.04, 0.04, 0.04), roughness=0.85)
HUBCAP = Material("grey hub", (0.35, 0.36, 0.38), roughness=0.4)
FABRIC = Material("blue fabric", (0.13, 0.22, 0.38), roughness=0.95)
CHROME = Material("chrome", (0.75, 0.77, 0.8), roughness=0.2, metallic=1.0)
STEEL = Material("black steel", (0.14, 0.14, 0.15), roughness=0.4, metallic=0.8)

HALF_PI = math.pi / 2
REACH = 0.32      # hub centre to castor stem
R = 0.03          # castor wheel radius (60 mm)
TRAIL = 0.022     # axle behind the stem
ANGLES = [math.radians(-90 + 72 * i) for i in range(5)]


def stem_xy(i):
    return REACH * math.cos(ANGLES[i]), REACH * math.sin(ANGLES[i])


def build() -> Model:
    m = Model("office_chair")

    # Five-star base with the outer tube of the gas lift.
    base = m.part("base", mass=3.0)
    legs = [tube([(0, 0, 0.128), stem_xy(i) + (0.093,)], 0.022) for i in range(5)]
    bosses = []
    for i in range(5):
        x, y = stem_xy(i)
        # a socket, bored from below for the castor stem
        bosses.append(lathe([(0.0062, 0.071), (0.023, 0.071), (0.023, 0.11), (0.0, 0.116), (0.0, 0.096), (0.0062, 0.096), (0.0062, 0.071)]).apply_translation((x, y, 0)))
    base.add(union(*legs, *bosses), PLASTIC, name="star")
    base.add(lathe([(0.024, 0.095), (0.062, 0.095), (0.055, 0.155), (0.036, 0.17), (0.033, 0.27), (0.024, 0.27), (0.024, 0.095)]), PLASTIC, name="hub and sleeve")

    # Gas piston: slides up out of the sleeve.
    column = m.part("column", mass=0.9)
    column.add(cylinder(0.024, 0.205), CHROME, at=(0, 0, 0.2525), name="piston")
    m.joint("lift", "slide", "base", "column", origin=(0, 0, 0.27), axis=(0, 0, 1), lower=0, upper=0.1)

    # Seat, mechanism and armrests turn on top of the piston.
    seat = m.part("seat", mass=8.0)
    seat.add(box((0.18, 0.25, 0.05), bevel=0.008), STEEL, at=(0, 0, 0.364), name="mechanism")
    seat.add(box((0.38, 0.38, 0.014), bevel=0.004), PLASTIC, at=(0, -0.005, 0.391), name="seat pan")
    seat.add(box((0.48, 0.47, 0.07), bevel=0.03), FABRIC, at=(0, -0.005, 0.43), name="cushion")
    for side, s in (("left", 1), ("right", -1)):
        seat.add(tube([(s * 0.07, 0.02, 0.373), (s * 0.275, 0.02, 0.373), (s * 0.275, 0.02, 0.65)], 0.016), PLASTIC, name=f"{side} arm post")
        seat.add(box((0.075, 0.27, 0.035), bevel=0.014), PLASTIC, at=(s * 0.275, 0.0, 0.66), name=f"{side} arm pad")
    m.joint("swivel", "spin", "column", "seat", origin=(0, 0, 0.355), axis=(0, 0, 1))

    # Backrest reclines about an axis at the rear of the mechanism.
    back = m.part("back", mass=3.0)
    back.add(cylinder(0.014, 0.13), STEEL, at=(0, 0.13, 0.362), rpy=(0, HALF_PI, 0), name="pivot")
    back.add(tube([(0, 0.13, 0.362), (0, 0.255, 0.362), (0, 0.285, 0.40), (0, 0.29, 0.55), (0, 0.272, 0.74)], 0.018), STEEL, name="back bar")
    # plan section bowed round the sitter, trimmed to a rounded outline seen from the front
    xs = [-0.22 + 0.44 * k / 16 for k in range(17)]
    front = [(x, 0.235 - 0.045 * (x / 0.22) ** 2) for x in xs]
    plan = front + [(x, y + 0.05) for x, y in reversed(front)]
    slab = extrude(plan, 0.48)
    slab.apply_translation((0, 0, 0.56 - slab.bounds[0][2]))
    w, h, c = 0.22, 0.24, 0.09
    outline = []
    for cx, cy, a0 in ((w - c, h - c, 0), (-w + c, h - c, 90), (-w + c, -h + c, 180), (w - c, -h + c, 270)):
        outline += [(cx + c * math.cos(math.radians(a0 + 15 * k)), cy + c * math.sin(math.radians(a0 + 15 * k))) for k in range(7)]
    trim = extrude(outline, 0.4)
    trim.apply_translation((0, 0, -0.2 - trim.bounds[0][2]))
    trim.apply_transform([[1, 0, 0, 0], [0, 0, -1, 0.22], [0, 1, 0, 0.80], [0, 0, 0, 1]])
    back.add(intersection(slab, trim), FABRIC, name="back cushion")
    m.joint("recline", "hinge", "seat", "back", origin=(0, 0.13, 0.362), axis=(-1, 0, 0), lower=0, upper=0.35)

    # Height lever under the sitter's right side; lift it to release the gas spring.
    lever = m.part("lever", mass=0.1)
    lever.add(tube([(-0.085, -0.06, 0.355), (-0.19, -0.06, 0.352)], 0.006), STEEL, name="rod")
    lever.add(box((0.055, 0.035, 0.012), bevel=0.004), PLASTIC, at=(-0.21, -0.06, 0.352), name="paddle")
    m.joint("lever_pull", "hinge", "seat", "lever", origin=(-0.088, -0.06, 0.355), axis=(0, 1, 0), lower=0, upper=0.2)

    # Tilt tension knob at the front of the mechanism.
    knob = m.part("knob", mass=0.1)
    grip = union(cylinder(0.022, 0.035), *[box((0.008, 0.052, 0.035)), box((0.052, 0.008, 0.035))])
    knob.add(grip, PLASTIC, at=(0, -0.14, 0.36), rpy=(HALF_PI, 0, 0), name="grip")
    m.joint("tension", "spin", "seat", "knob", origin=(0, -0.123, 0.36), axis=(0, -1, 0))

    for i in range(5):
        x, y = stem_xy(i)
        ay = y + TRAIL
        fork = m.part(f"castor_{i}", mass=0.12)
        fork.add(cylinder(0.0055, 0.033), CHROME, at=(x, y, 0.0785), name="stem")
        fork.add(box((0.016, 0.042, 0.04), bevel=0.005), PLASTIC, at=(x, y + 0.012, 0.045), name="body")
        fork.add(box((0.056, 0.044, 0.007), bevel=0.003), PLASTIC, at=(x, y + 0.015, 0.0655), name="hood")
        fork.add(cylinder(0.004, 0.05), STEEL, at=(x, ay, R), rpy=(0, HALF_PI, 0), name="axle")
        m.joint(f"castor_{i}_swivel", "spin", "base", f"castor_{i}", origin=(x, y, 0.08), axis=(0, 0, 1))
        for side, s in (("a", -1), ("b", 1)):
            name = f"wheel_{i}{side}"
            wheel = m.part(name, mass=0.04)
            at = (x + s * 0.018, ay, R)
            wheel.add(torus(R - 0.007, 0.007), RUBBER, at=at, rpy=(0, HALF_PI, 0), name="tyre")
            wheel.add(cylinder(R - 0.01, 0.012), HUBCAP, at=at, rpy=(0, HALF_PI, 0), name="hub")
            m.joint(f"{name}_roll", "spin", f"castor_{i}", name, origin=at, axis=(1, 0, 0))
    return m


def tests(t: Tests) -> None:
    t.allow_overlap("base", "column", "the gas piston runs inside the sleeve")
    t.allow_overlap("column", "seat", "the piston top is seated in the mechanism's socket")
    t.allow_overlap("seat", "back", "the backrest pivot pin sits in the mechanism")
    t.allow_overlap("seat", "lever", "the lever rod enters the mechanism")
    t.allow_overlap("seat", "knob", "the knob's screw boss seats on the mechanism")
    for i in range(5):
        t.allow_overlap("base", f"castor_{i}", "the castor stem sits in its socket")
        for side in "ab":
            t.allow_overlap(f"castor_{i}", f"wheel_{i}{side}", "the axle runs through the hub")

    for i in range(5):
        for side in "ab":
            low = t.bounds(f"wheel_{i}{side}")[0][2]
            t.check(f"wheel {i}{side} on the floor", abs(low) < 0.002, f"{low:.4f}")

    seat0 = t.bounds("seat")
    with t.pose(lift=0.1):
        t.check("the seat rises 100 mm", abs(t.bounds("seat")[1][2] - seat0[1][2] - 0.1) < 0.003)
    with t.pose(swivel=HALF_PI):
        s = t.bounds("seat")
        t.check("the seat turns", abs((s[1][1] - s[0][1]) - (seat0[1][0] - seat0[0][0])) < 0.01)
        t.check("the seat stays level", abs(s[1][2] - seat0[1][2]) < 0.002)
    back0 = t.bounds("back")
    with t.pose(recline=0.35):
        t.check("the back reclines rearward", t.bounds("back")[1][1] > back0[1][1] + 0.1)
    lever0 = t.bounds("lever")
    with t.pose(lever_pull=0.2):
        t.check("the lever lifts", t.bounds("lever")[1][2] > lever0[1][2] + 0.015)
    w0 = t.bounds("wheel_0a")
    with t.pose(castor_0_swivel=math.pi):
        w = t.bounds("wheel_0a")
        t.check("the castor trails round its stem", w[1][1] < w0[1][1] - 0.035)
        t.check("the wheel stays on the floor", abs(w[0][2]) < 0.002)
    with t.pose(wheel_0a_roll=1.3):
        t.check("the wheel rolls on its axle", abs(t.bounds("wheel_0a")[0][2]) < 0.002)
