"""A free-standing oak chest of three drawers, 0.83 x 0.46 x 0.80 m, each drawer on wooden runners."""

from math import pi

from modelkit import Material, Model, Tests, box, lathe

OAK = Material("oak", (0.60, 0.42, 0.24), roughness=0.6)
OAK_FRONT = Material("oak front", (0.68, 0.49, 0.29), roughness=0.55)
PINE = Material("pine", (0.80, 0.66, 0.45), roughness=0.75)
BRASS = Material("brass", (0.83, 0.66, 0.26), roughness=0.35, metallic=1.0)

TRAVEL = 0.30
INNER = 0.382          # half the width between the sides
OPENING = 0.641 / 3    # three equal openings between bottom board and top
RAIL = 0.018
FLOORS = [0.098 + i * (OPENING + RAIL) for i in range(3)]  # floor of each opening
NAMES = ["bottom", "middle", "top"]


def slab(part, mat, x, y, z, name, bevel=0.0015):
    """A board given by its extents."""
    part.add(box((x[1] - x[0], y[1] - y[0], z[1] - z[0]), bevel=bevel), mat,
             at=((x[0] + x[1]) / 2, (y[0] + y[1]) / 2, (z[0] + z[1]) / 2), name=name)


def build() -> Model:
    m = Model("chest of drawers")
    case = m.part("carcass", mass=26)
    for side, s in (("left", -1), ("right", 1)):
        slab(case, OAK, sorted((s * INNER, s * 0.400)), (-0.22, 0.22), (0, 0.775), f"{side} side")
    slab(case, OAK, (-0.415, 0.415), (-0.235, 0.228), (0.775, 0.800), "top", bevel=0.005)
    slab(case, OAK, (-INNER, INNER), (-0.22, 0.22), (0.080, 0.098), "bottom board")
    slab(case, OAK, (-INNER, INNER), (-0.200, -0.182), (0, 0.080), "plinth")
    slab(case, PINE, (-INNER, INNER), (0.212, 0.220), (0.098, 0.775), "back panel", bevel=0)
    for i, z in enumerate(FLOORS[1:], 1):
        slab(case, OAK, (-INNER, INNER), (-0.22, -0.14), (z - RAIL, z), f"rail under {NAMES[i]} drawer")
    for i, z in enumerate(FLOORS):
        for side, s in (("left", -1), ("right", 1)):
            # behind the drawer front, running back to the back panel
            slab(case, PINE, sorted((s * 0.362, s * INNER)), (-0.200, 0.212), (z, z + 0.012),
                 f"{NAMES[i]} {side} runner", bevel=0)

    knob = lathe([(0, 0), (0.010, 0), (0.008, 0.012), (0.017, 0.018), (0.017, 0.024), (0.010, 0.029), (0, 0.030)])
    for i, z in enumerate(FLOORS):
        name = f"{NAMES[i]}_drawer"
        d = m.part(name, mass=4)
        slab(d, OAK_FRONT, (-0.380, 0.380), (-0.220, -0.202), (z + 0.002, z + OPENING - 0.002), "front", bevel=0.003)
        low, high = z + 0.012, z + 0.175  # the sides stand on the runners
        for side, s in (("left", -1), ("right", 1)):
            slab(d, PINE, sorted((s * 0.358, s * 0.370)), (-0.202, 0.190), (low, high), f"{side} side")
        slab(d, PINE, (-0.358, 0.358), (0.178, 0.190), (low, high), "back")
        slab(d, PINE, (-0.360, 0.360), (-0.203, 0.180), (z + 0.018, z + 0.024), "base", bevel=0)
        for side, x in (("left", -0.22), ("right", 0.22)):
            d.add(knob, BRASS, at=(x, -0.219, z + OPENING / 2), rpy=(pi / 2, 0, 0), name=f"{side} knob")
        m.joint(f"{NAMES[i]}_slide", "slide", "carcass", name, origin=(0, -0.22, z + OPENING / 2),
                axis=(0, -1, 0), lower=0, upper=TRAVEL)
    return m


def tests(t: Tests) -> None:
    for n in NAMES:
        part = f"{n}_drawer"
        shut = t.bounds(part)
        with t.pose(**{f"{n}_slide": TRAVEL}):
            out = t.bounds(part)
            t.check(f"the {n} drawer comes forward", abs(shut[0][1] - out[0][1] - TRAVEL) < 0.002)
            t.check(f"the {n} drawer stays level", abs(out[0][2] - shut[0][2]) < 0.001)
            t.check(f"the {n} drawer stays on its runners", out[1][1] > -0.200 + 0.08, f"rear at {out[1][1]:.3f}")
            t.check(f"the {n} drawer still rests on the carcass", t.distance(part, "carcass") < 0.001)
