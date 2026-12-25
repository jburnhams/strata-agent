"""A garden wheelbarrow: steel tray, tubular frame, one pneumatic wheel that turns on its axle. Front (wheel) faces -Y."""

import math

from modelkit import Material, Model, Tests, box, cylinder, difference, hull, torus, tube, union

GREEN = Material("green paint", (0.13, 0.36, 0.2), roughness=0.45)
BLACK = Material("black paint", (0.12, 0.12, 0.13), roughness=0.5)
RUBBER = Material("rubber", (0.05, 0.05, 0.05), roughness=0.9)
STEEL = Material("zinc steel", (0.68, 0.7, 0.73), roughness=0.35, metallic=1.0)
YELLOW = Material("yellow paint", (0.93, 0.7, 0.08), roughness=0.45)

R = 0.19          # wheel radius (a 15 inch pneumatic wheel)
TYRE = 0.045      # tyre section radius
AY = -0.50        # axle position
PIPE = 0.016      # 32 mm frame tube
ACROSS = (0, math.pi / 2, 0)  # turns a Z axis onto X

# Tray: (height, half width, front y, back y) at the floor and at the lip.
LOW = (0.36, 0.215, -0.30, 0.22)
TOP = (0.64, 0.335, -0.63, 0.35)
WALL = 0.004


def outline(half, front, back, r, n=6):
    """A rounded rectangle, anticlockwise."""
    pts = []
    for cx, cy, start in ((half - r, back - r, 0), (-half + r, back - r, 90), (-half + r, front + r, 180), (half - r, front + r, 270)):
        for i in range(n + 1):
            a = math.radians(start + 90 * i / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def section(z, inset=0.0):
    f = (z - LOW[0]) / (TOP[0] - LOW[0])
    half, front, back = (LOW[i] + f * (TOP[i] - LOW[i]) for i in (1, 2, 3))
    return outline(half - inset, front + inset, back - inset, 0.07 - inset)


def loft(z0, z1, inset=0.0):
    """Between two rounded rectangles; both are convex, so the hull of their corners is the loft."""
    return hull([(x, y, z) for z in (z0, z1) for x, y in section(z, inset)])


def build() -> Model:
    m = Model("wheelbarrow")

    frame = m.part("frame", mass=6.5)
    pipes = []
    for s in (-1, 1):
        # One side rail: from the axle, flat under the tray, then up and back to the handle.
        pipes.append(tube([(s * 0.078, AY - 0.025, R - 0.012), (s * 0.078, AY, R), (s * 0.19, -0.23, 0.344),
                           (s * 0.20, 0.19, 0.344), (s * 0.275, 0.74, 0.60), (s * 0.28, 0.80, 0.615)], PIPE))
        # Leg: a bent loop with a foot flat on the ground.
        pipes.append(tube([(s * 0.198, 0.11, 0.344), (s * 0.235, 0.20, PIPE), (s * 0.235, 0.34, PIPE),
                           (s * 0.224, 0.30, 0.395)], PIPE))
        # Stay holding up the sloped front of the tray.
        pipes.append(tube([(s * 0.16, -0.30, 0.302), (s * 0.16, -0.456, 0.479)], 0.011))
    # Cross members.
    pipes.append(tube([(-0.19, -0.23, 0.344), (0.19, -0.23, 0.344)], 0.013))
    pipes.append(tube([(-0.20, 0.17, 0.344), (0.20, 0.17, 0.344)], 0.013))
    pipes.append(tube([(-0.222, 0.167, 0.15), (0.222, 0.167, 0.15)], 0.011))
    frame.add(union(*pipes), BLACK, name="tubes")
    frame.add(cylinder(0.009, 0.19), STEEL, at=(0, AY, R), rpy=ACROSS, name="axle")
    for s, side in ((-1, "left"), (1, "right")):
        frame.add(cylinder(0.016, 0.012), STEEL, at=(s * 0.097, AY, R), rpy=ACROSS, name=f"{side} axle nut")
        frame.add(tube([(s * 0.273, 0.70, 0.5814), (s * 0.275, 0.74, 0.60), (s * 0.28, 0.80, 0.615),
                        (s * 0.2815, 0.815, 0.6188)], 0.022), RUBBER, name=f"{side} grip")

    tray = m.part("tray", mass=5.0)
    pan = difference(loft(LOW[0], TOP[0]), loft(LOW[0] + WALL, TOP[0] + 0.001, WALL))
    tray.add(pan, GREEN, name="pan")
    lip = section(TOP[0], WALL / 2)
    ring = [(x, y, TOP[0]) for x, y in lip]
    tray.add(tube(ring + ring[:2], 0.009), GREEN, name="rolled lip")
    m.joint("tray_bolts", "fixed", "frame", "tray", origin=(0, 0, LOW[0]))

    wheel = m.part("wheel", mass=2.5)
    centre = (0, AY, R)
    wheel.add(torus(R - TYRE, TYRE), RUBBER, at=centre, rpy=ACROSS, name="tyre")
    holes = [cylinder(0.022, 0.1).apply_translation((0.063 * math.cos(a), 0.063 * math.sin(a), 0))
             for a in (i * 2 * math.pi / 5 for i in range(5))]
    disc = difference(cylinder(0.11, 0.04), cylinder(0.02, 0.1), *holes)
    wheel.add(disc, YELLOW, at=centre, rpy=ACROSS, name="rim")
    wheel.add(difference(cylinder(0.03, 0.12), cylinder(0.009, 0.14)), STEEL, at=centre, rpy=ACROSS, name="hub")
    wheel.add(cylinder(0.005, 0.03), STEEL, at=(0.028, AY, R + 0.095), name="valve")
    m.joint("wheel_spin", "spin", "frame", "wheel", origin=centre, axis=(1, 0, 0))
    return m


def tests(t: Tests) -> None:
    t.allow_overlap("frame", "wheel", "the axle runs through the hub bore")
    t.allow_overlap("frame", "tray", "the tray is bolted down onto the rails and front stays")
    rest = t.bounds("wheel")
    t.check("the wheel stands on the ground", abs(rest[0][2]) < 0.004, f"{rest[0][2]:.4f}")
    t.check("the legs stand on the ground", abs(t.bounds("frame")[0][2]) < 0.004, f"{t.bounds('frame')[0][2]:.4f}")
    for angle in (0.6, math.pi / 2, math.pi):
        with t.pose(wheel_spin=angle):
            now = t.bounds("wheel")
            mid = [(now[0][i] + now[1][i]) / 2 for i in (1, 2)]
            t.check(f"the wheel stays on its axle at {angle:.1f}", abs(mid[0] - AY) < 0.01 and abs(mid[1] - R) < 0.01, str(mid))
            t.check(f"the wheel stays upright at {angle:.1f}", now[1][0] - now[0][0] < 0.125)
    t.check("the tray is above the wheel", t.bounds("tray")[1][2] > rest[1][2] + 0.2)
