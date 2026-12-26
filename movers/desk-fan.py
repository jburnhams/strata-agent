"""A 30 cm (12 in) desk fan: spinning rotor, tilting head, oscillating neck, speed keys, oscillation pull-knob."""

from math import asin, atan2, cos, dist, pi, sin

from modelkit import Material, Model, Tests, box, cylinder, extrude, lathe, union

BODY = Material("white plastic", (0.88, 0.87, 0.83), roughness=0.45)
GREY = Material("grey plastic", (0.32, 0.34, 0.37), roughness=0.5)
BLADE = Material("blue blade plastic", (0.25, 0.55, 0.78), roughness=0.3)
CHROME = Material("chrome wire", (0.75, 0.77, 0.8), roughness=0.25, metallic=1.0)
RUBBER = Material("rubber", (0.06, 0.06, 0.06), roughness=0.9)

AXIS_Z = 0.35  # height of the rotor axle
SWIVEL_Y = 0.045  # the neck stands this far behind the base centre
PIVOT_Z = 0.268  # tilt pin
RIM_R, RIM_Y = 0.178, -0.07
ALONG_Y = (-pi / 2, 0, 0)  # turns a shape's +Z to +Y
FRONT = [(0.030, -0.112), (0.075, -0.111), (0.120, -0.106), (0.158, -0.095), (0.174, -0.083), (RIM_R, RIM_Y)]
REAR = [(0.042, -0.022), (0.085, -0.025), (0.125, -0.032), (0.158, -0.044), (0.174, -0.057), (RIM_R, RIM_Y)]


def bar(part, a, b, thick, material, name):
    """A square wire from a to b: far fewer triangles than a round tube."""
    length = dist(a, b)
    d = [q - p for p, q in zip(a, b)]
    part.add(box((length + thick * 0.6, thick, thick)), material, at=tuple((p + q) / 2 for p, q in zip(a, b)),
             rpy=(0, -asin(d[2] / length), atan2(d[1], d[0])), name=name)


def spokes(part, profile, count, label):
    for i in range(count):
        a = 2 * pi * i / count
        pts = [(r * cos(a), y, AXIS_Z + r * sin(a)) for r, y in profile]
        for k in range(len(pts) - 1):
            bar(part, pts[k], pts[k + 1], 0.0026, CHROME, f"{label} {i}.{k}")


def ring(part, r, y, thick, label, count=48):
    pts = [(r * cos(2 * pi * i / count), y, AXIS_Z + r * sin(2 * pi * i / count)) for i in range(count + 1)]
    for i in range(count):
        bar(part, pts[i], pts[i + 1], thick, CHROME, f"{label} {i}")


def build() -> Model:
    m = Model("desk_fan")

    # Weighted base and neck.
    base = m.part("base", mass=1.8)
    base.add(lathe([(0, 0.004), (0.118, 0.004), (0.120, 0.012), (0.114, 0.026), (0.095, 0.034), (0, 0.034)]), BODY, name="base shell")
    for i in range(4):
        a = pi / 4 + i * pi / 2
        base.add(cylinder(0.012, 0.006), RUBBER, at=(0.085 * cos(a), 0.085 * sin(a), 0.003), name=f"foot {i}")
    base.add(box((0.130, 0.038, 0.010), bevel=0.003), GREY, at=(0, -0.070, 0.035), name="key panel")
    base.add(lathe([(0, 0.030), (0.034, 0.030), (0.024, 0.060), (0.019, 0.090), (0.018, 0.226), (0, 0.226)]), BODY, at=(0, SWIVEL_Y, 0), name="neck")

    # Piano keys: off, 1, 2, 3.
    for i in range(4):
        x = -0.045 + 0.030 * i
        key = m.part(f"key_{i}", mass=0.01)
        key.add(box((0.024, 0.022, 0.012), bevel=0.002), RUBBER if i == 0 else BODY, at=(x, -0.070, 0.043), name="cap")
        for n in range(i):
            key.add(box((0.0025, 0.009, 0.001)), GREY, at=(x + 0.005 * (n - (i - 1) / 2), -0.070, 0.0493), name=f"mark {n}")
        m.joint(f"key_{i}_press", "slide", "base", f"key_{i}", origin=(x, -0.070, 0.043), axis=(0, 0, -1), lower=0, upper=0.005)

    # Swivel yoke: turns on the neck (oscillation) and carries the tilt pin.
    yoke = m.part("yoke", mass=0.15)
    yoke.add(cylinder(0.025, 0.022), GREY, at=(0, SWIVEL_Y, 0.237), name="collar")
    for side, x in (("left", -0.022), ("right", 0.022)):
        yoke.add(box((0.012, 0.024, 0.024)), GREY, at=(x, SWIVEL_Y, 0.258), name=f"{side} ear")
        yoke.add(cylinder(0.012, 0.012), GREY, at=(x, SWIVEL_Y, PIVOT_Z), rpy=(0, pi / 2, 0), name=f"{side} ear top")
    yoke.add(cylinder(0.005, 0.066), CHROME, at=(0, SWIVEL_Y, PIVOT_Z), rpy=(0, pi / 2, 0), name="tilt pin")
    m.joint("oscillate", "hinge", "base", "yoke", origin=(0, SWIVEL_Y, 0.226), axis=(0, 0, 1), lower=-0.78, upper=0.78)

    # Head: motor housing and the wire guard.
    head = m.part("head", mass=1.3)
    head.add(lathe([(0, 0), (0.046, 0), (0.060, 0.014), (0.063, 0.060), (0.058, 0.105), (0.042, 0.135), (0.018, 0.146), (0, 0.147)]), BODY, at=(0, -0.020, AXIS_Z), rpy=ALONG_Y, name="motor housing")
    head.add(cylinder(0.012, 0.032), BODY, at=(0, SWIVEL_Y, PIVOT_Z), rpy=(0, pi / 2, 0), name="tilt boss")
    head.add(box((0.032, 0.024, 0.028)), BODY, at=(0, SWIVEL_Y, PIVOT_Z + 0.014), name="tilt tongue")
    head.add(cylinder(0.048, 0.008), GREY, at=(0, -0.022, AXIS_Z), rpy=ALONG_Y, name="guard mount")
    ring(head, RIM_R, RIM_Y, 0.009, "guard band", 64)
    spokes(head, REAR, 28, "rear spoke")
    spokes(head, FRONT, 36, "front spoke")
    for n, (r, y) in enumerate((FRONT[1], FRONT[2], FRONT[3])):
        ring(head, r, y, 0.003, f"front ring {n}")
    for n, (r, y) in enumerate((REAR[2], REAR[3])):
        ring(head, r, y, 0.003, f"rear ring {n}")
    head.add(cylinder(0.033, 0.006), GREY, at=(0, -0.113, AXIS_Z), rpy=ALONG_Y, name="badge")
    m.joint("tilt", "hinge", "yoke", "head", origin=(0, SWIVEL_Y, PIVOT_Z), axis=(-1, 0, 0), lower=-0.17, upper=0.35)

    # Rotor: shaft, hub and five pitched blades.
    rotor = m.part("rotor", mass=0.25)
    rotor.add(cylinder(0.004, 0.070), CHROME, at=(0, -0.045, AXIS_Z), rpy=ALONG_Y, name="shaft")
    rotor.add(lathe([(0, 0), (0.022, 0.002), (0.031, 0.010), (0.034, 0.040), (0, 0.040)]), GREY, at=(0, -0.092, AXIS_Z), rpy=ALONG_Y, name="hub")
    outline = [(0.028, -0.014), (0.060, -0.030), (0.100, -0.045), (0.130, -0.042), (0.147, -0.022), (0.150, 0.008), (0.138, 0.034), (0.110, 0.046), (0.070, 0.035), (0.028, 0.016)]
    for i in range(5):
        rotor.add(extrude(outline, 0.002), BLADE, at=(0, -0.070, AXIS_Z), rpy=(pi / 2 + 0.36, 2 * pi * i / 5, 0), name=f"blade {i}")
    m.joint("blade_spin", "spin", "head", "rotor", origin=(0, -0.070, AXIS_Z), axis=(0, 1, 0))

    # Pull-up knob on the motor that engages the oscillation.
    knob = m.part("osc_knob", mass=0.02)
    knob.add(cylinder(0.004, 0.026), CHROME, at=(0, 0.070, AXIS_Z + 0.066), name="stem")
    knob.add(cylinder(0.012, 0.014), GREY, at=(0, 0.070, AXIS_Z + 0.083), name="grip")
    m.joint("osc_pull", "slide", "head", "osc_knob", origin=(0, 0.070, AXIS_Z + 0.062), axis=(0, 0, 1), lower=0, upper=0.008)
    return m


def tests(t: Tests) -> None:
    t.allow_overlap("yoke", "head", "the tilt pin runs through the head's boss, between the two ears")
    t.allow_overlap("head", "rotor", "the motor shaft runs through the guard mount into the housing")
    t.allow_overlap("head", "osc_knob", "the knob's stem slides inside the motor housing")
    for i in range(4):
        t.allow_overlap("base", f"key_{i}", "the key travels down into its well in the panel")

    rest = t.bounds("rotor")
    with t.pose(tilt=0.35):
        up = t.bounds("rotor")
        t.check("tilting up lifts the rotor and leans it back", up[0][2] + up[1][2] > rest[0][2] + rest[1][2] + 0.04 and up[0][1] + up[1][1] > rest[0][1] + rest[1][1] + 0.02, f"rest {rest} up {up}")
    with t.pose(tilt=-0.17):
        down = t.bounds("rotor")
    t.check("positive tilt looks up", (up[0][2] + up[1][2]) > (down[0][2] + down[1][2]) + 0.04)
    with t.pose(oscillate=0.78):
        b = t.bounds("rotor")
        t.check("oscillation swings the rotor sideways", abs(b[0][0] + b[1][0]) / 2 > 0.06)
        t.check("oscillation keeps the rotor level", abs((b[0][2] + b[1][2]) / 2 - AXIS_Z) < 0.02)
    still = t.bounds("rotor")
    with t.pose(blade_spin=0.3):
        b = t.bounds("rotor")
        t.check("the blades turn in their own plane", abs(b[0][1] - still[0][1]) < 0.003 and abs(b[1][2] - still[1][2]) > 0.002)
    with t.pose(osc_pull=0.008):
        t.check("the knob pulls up", t.bounds("osc_knob")[1][2] > AXIS_Z + 0.095)
    top = t.bounds("key_2")[1][2]
    with t.pose(key_2_press=0.005):
        t.check("a key goes down", t.bounds("key_2")[1][2] < top - 0.004)
