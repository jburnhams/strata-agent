"""A household aluminium stepladder: five treads and a top cap (1.50 m), rear frame on a top hinge, two jointed spreaders."""

from math import asin, atan2, cos, hypot, pi, radians, sin, sqrt, tan

from modelkit import Material, Model, Tests, box, cylinder, difference

ALU = Material("aluminium", (0.74, 0.76, 0.78), roughness=0.38, metallic=1.0)
STEEL = Material("zinc steel", (0.5, 0.52, 0.55), roughness=0.35, metallic=1.0)
PLASTIC = Material("red plastic", (0.72, 0.1, 0.07), roughness=0.55)
RUBBER = Material("black rubber", (0.06, 0.06, 0.06), roughness=0.9)

LEAN = radians(16)      # climbing frame from the vertical when open
REAR_LEAN = radians(11)  # the rear frame stands steeper, so closed its feet do not reach below the front ones
H = 1.44                # height of the top hinge pin
D = 0.045               # rail centre line to the hinge pin, square to the rail
TREADS = (0.25, 0.50, 0.75, 1.00, 1.25)
SPREAD_Z = 0.765        # spreader pivots: folded, the bars stand up between the third and fourth treads
FOLD = LEAN + REAR_LEAN         # closed: the two frames are parallel


def front_x(z):
    return 0.24 - 0.07 * z / 1.46


def rear_x(z):
    return 0.19 - 0.05 * z / 1.46


def front_y(z):
    return -D / cos(LEAN) + (z - H) * tan(LEAN)


def rear_y(z):
    return D / cos(REAR_LEAN) - (z - H) * tan(REAR_LEAN)


# length of each spreader half: they lie flat, end to end, when open
HALF = (rear_y(SPREAD_Z) - front_y(SPREAD_Z)) / 2
KNEE_Y = (rear_y(SPREAD_Z) + front_y(SPREAD_Z)) / 2


def strut(part, side, xf, y_of, z0, z1, w, d, name):
    """A rectangular tube from height z0 to z1 along a splayed, leaning line."""
    p0 = (side * xf(z0), y_of(z0), z0)
    p1 = (side * xf(z1), y_of(z1), z1)
    v = [b - a for a, b in zip(p0, p1)]
    n = sqrt(sum(c * c for c in v))
    rpy = (asin(-v[1] / n), atan2(v[0], v[2]), 0)
    mid = tuple((a + b) / 2 for a, b in zip(p0, p1))
    part.add(box((w, d, n), bevel=0.004), ALU, at=mid, rpy=rpy, name=name)


def build() -> Model:
    m = Model("stepladder")
    front = m.part("front_frame", mass=4.6)
    rear = m.part("rear_frame", mass=2.2)

    along_x = (0, pi / 2, 0)
    for label, s in (("left", -1), ("right", 1)):
        strut(front, s, front_x, front_y, 0.025, 1.47, 0.025, 0.06, f"{label} front rail")
        strut(rear, s, rear_x, rear_y, 0.025, 1.45, 0.022, 0.035, f"{label} rear rail")
        front.add(box((0.036, 0.075, 0.045), bevel=0.007), RUBBER,
                  at=(s * front_x(0.022), front_y(0.022), 0.0225), name=f"{label} front foot")
        rear.add(box((0.034, 0.048, 0.042), bevel=0.007), RUBBER,
                 at=(s * rear_x(0.021), rear_y(0.021), 0.021), name=f"{label} rear foot")
        front.add(box((0.006, 0.06, 0.045), bevel=0.002), STEEL,
                  at=(s * front_x(H), -0.018, H), name=f"{label} hinge plate")
        rear.add(box((0.008, 0.05, 0.024), bevel=0.002), STEEL,
                 at=(s * rear_x(H), 0.017, H), name=f"{label} hinge lug")

    for i, z in enumerate(TREADS, 1):
        y = front_y(z - 0.012)
        half = front_x(z - 0.012) - 0.009
        front.add(box((2 * half, 0.08, 0.024), bevel=0.004), ALU, at=(0, y, z - 0.012), name=f"tread {i}")
        for k, dy in enumerate((-0.024, 0.0, 0.024)):
            front.add(box((2 * half - 0.05, 0.008, 0.003)), RUBBER, at=(0, y + dy, z + 0.001), name=f"grip {i}.{k}")

    for i, z in enumerate((0.28, 0.62, 1.18), 1):
        rear.add(box((2 * rear_x(z), 0.012, 0.035), bevel=0.003), ALU, at=(0, rear_y(z), z), name=f"rear brace {i}")

    cap = difference(box((0.39, 0.175, 0.04), bevel=0.01),
                     box((0.12, 0.10, 0.02), bevel=0.004).copy().apply_translation((-0.09, 0, 0.02)),
                     box((0.12, 0.10, 0.02), bevel=0.004).copy().apply_translation((0.09, 0, 0.02)))
    front.add(cap, PLASTIC, at=(0, -0.012, 1.483), name="top cap")
    front.add(cylinder(0.007, 2 * front_x(H) + 0.012), STEEL, at=(0, 0, H), rpy=along_x, name="hinge pin")

    m.joint("top_hinge", "hinge", "front_frame", "rear_frame", origin=(0, 0, H), axis=(-1, 0, 0),
            lower=0, upper=FOLD)

    # Spreaders: two flat bars a side, riveted to the rails and to each other at the knee.
    a_y, b_y, z = front_y(SPREAD_Z), rear_y(SPREAD_Z), SPREAD_Z
    for label, s in (("left", -1), ("right", 1)):
        f = m.part(f"{label}_front_spreader", mass=0.12)
        f.add(box((0.004, HALF + 0.016, 0.02), bevel=0.0015), STEEL, at=(s * 0.182, (a_y + KNEE_Y) / 2, z), name="bar")
        f.add(cylinder(0.006, 0.013), STEEL, at=(s * 0.1865, a_y, z), rpy=along_x, name="rail rivet")
        f.add(cylinder(0.005, 0.008), STEEL, at=(s * 0.1800, KNEE_Y, z), rpy=along_x, name="knee rivet")
        r = m.part(f"{label}_rear_spreader", mass=0.12)
        r.add(box((0.004, HALF + 0.016, 0.02), bevel=0.0015), STEEL, at=(s * 0.177, (b_y + KNEE_Y) / 2, z), name="bar")
        inner = rear_x(z) + 0.006
        r.add(cylinder(0.006, 0.178 - inner), STEEL, at=(s * (0.178 + inner) / 2, b_y, z), rpy=along_x,
              name="rail rivet")
        m.joint(f"{label}_front_spreader_hinge", "hinge", "front_frame", f"{label}_front_spreader",
                origin=(s * 0.182, a_y, z), axis=(1, 0, 0), lower=0, upper=spreader_angles(FOLD)[0])
        m.joint(f"{label}_rear_spreader_hinge", "hinge", "rear_frame", f"{label}_rear_spreader",
                origin=(s * 0.177, b_y, z), axis=(-1, 0, 0), lower=0, upper=spreader_angles(FOLD)[1])
    return m


def spreader_angles(fold):
    """Joint values that keep the two halves joined at the knee (which rises) for a given fold of the rear frame."""
    ay, az = front_y(SPREAD_Z), SPREAD_Z
    y, z = rear_y(SPREAD_Z), SPREAD_Z - H
    by, bz = y * cos(fold) + z * sin(fold), H - y * sin(fold) + z * cos(fold)
    dy, dz = by - ay, bz - az
    span = hypot(dy, dz)
    rise = sqrt(max(HALF**2 - (span / 2) ** 2, 0))
    ky, kz = ay + dy / 2 - dz / span * rise, az + dz / 2 + dy / span * rise
    front = atan2(kz - az, ky - ay)
    rear = pi - fold - atan2(kz - bz, ky - by)
    return max(front, 0), max(rear, 0)


def pose(fold):
    f, r = spreader_angles(fold)
    q = {"top_hinge": fold}
    for side in ("left", "right"):
        q[f"{side}_front_spreader_hinge"] = f
        q[f"{side}_rear_spreader_hinge"] = r
    return q


def tests(t: Tests) -> None:
    t.allow_overlap("front_frame", "rear_frame", "the hinge pin runs through the rear frame's lugs")
    for side in ("left", "right"):
        t.allow_overlap("front_frame", f"{side}_front_spreader", "rivet through the front rail")
        t.allow_overlap("rear_frame", f"{side}_rear_spreader", "rivet through the rear rail")
        t.allow_overlap(f"{side}_front_spreader", f"{side}_rear_spreader", "knee rivet joins the two halves")
    top = t.bounds("front_frame")[1][2]
    t.check("real size: about 1.5 m tall", 1.45 < top < 1.55, f"{top:.3f}")
    front_toe = t.bounds("front_frame")[0][1]
    t.check("open, the feet stand well apart", t.bounds("rear_frame")[1][1] - front_toe > 0.75)
    for fold in (0, FOLD / 4, FOLD / 2, 3 * FOLD / 4, FOLD):
        with t.pose(**pose(fold)):
            for side in ("left", "right"):
                gap = t.distance(f"{side}_front_spreader", f"{side}_rear_spreader")
                t.check(f"{side} spreader stays joined at fold {fold:.2f}", gap < 0.002, f"{gap:.4f}")
                for half in ("front", "rear"):
                    low, high = t.bounds(f"{side}_{half}_spreader")
                    for top in TREADS[2:4]:
                        back_edge = front_y(top - 0.012) + 0.04
                        clear = low[2] > top or high[2] < top - 0.024 or low[1] > back_edge
                        t.check(f"{side} {half} spreader clears the tread at {top} m, fold {fold:.2f}", clear,
                                f"z {low[2]:.3f}..{high[2]:.3f}, y from {low[1]:.3f}")
    with t.pose(**pose(FOLD)):
        apart = t.bounds("rear_frame")[0][1] - front_toe
        t.check("closed, the rear feet come in beside the front feet", 0 < apart < 0.13, f"{apart:.3f}")
        low = t.bounds("rear_frame")[0][2]
        t.check("closed, the rear feet do not go through the floor", low > -0.006, f"{low:.3f}")
