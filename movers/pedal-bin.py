"""A 20 litre round kitchen pedal bin: pedal, push rod, hinged lid, lift-out inner bucket with a bail handle."""

import math

from modelkit import Material, Model, Tests, box, cylinder, difference, lathe, sphere, torus, tube, union

STEEL = Material("brushed stainless", (0.72, 0.74, 0.76), roughness=0.32, metallic=1.0)
CHROME = Material("steel rod", (0.55, 0.57, 0.6), roughness=0.25, metallic=1.0)
BLACK = Material("black plastic", (0.06, 0.06, 0.065), roughness=0.55)
GREY = Material("grey plastic", (0.35, 0.37, 0.39), roughness=0.6)

X = (0, math.pi / 2, 0)  # turns a cylinder to lie along X
AXLE_Z = 0.022
HINGE_Y, HINGE_Z = 0.167, 0.466
ROD_Y = 0.155
PEDAL_MAX = 0.14
ROD_MAX = 0.022
LID_PRESS = 1.15  # where the pedal holds it
LID_MAX = 1.75  # opened further by hand, to take the bucket out


def build() -> Model:
    m = Model("pedal_bin")

    body = m.part("body", mass=2.4)
    # Plastic base ring, notched at the front for the pedal arm and at the back for its tail.
    ring = lathe([(0.128, 0.0), (0.148, 0.0), (0.148, 0.050), (0.145, 0.058), (0.128, 0.058), (0.128, 0.0)])
    notches = [box((0.026, 0.05, 0.12)).apply_translation((0, y, 0)) for y in (-0.14, 0.14)]
    body.add(difference(ring, *notches), BLACK, name="base ring")
    shell = lathe([(0.0, 0.055), (0.145, 0.055), (0.145, 0.462), (0.142, 0.462), (0.142, 0.062), (0.0, 0.062)])
    rod_hole = cylinder(0.006, 0.03).apply_translation((0, ROD_Y, 0.058))
    body.add(difference(shell, rod_hole), STEEL, name="shell")
    body.add(torus(0.1435, 0.0022), STEEL, at=(0, 0, 0.4615), name="rolled rim")
    # Bearings for the pedal axle, hung under the floor.
    for x in (-0.045, 0.045):
        boss = box((0.01, 0.018, 0.043)).apply_translation((x, 0, 0.0345))
        bore = cylinder(0.0045, 0.02).apply_transform(_along_x(x, 0, AXLE_Z))
        body.add(difference(boss, bore), BLACK, name=f"pedal bearing {'left' if x < 0 else 'right'}")
    # Rear spine that hides the push rod, with a guide bush at each end.
    spine = difference(
        box((0.03, 0.025, 0.385)).apply_translation((0, 0.1545, 0.2475)),
        box((0.014, 0.014, 0.40)).apply_translation((0, ROD_Y, 0.2475)),
    )
    body.add(spine, BLACK, name="rod cover")
    for i, z in enumerate((0.065, 0.43)):
        bush = difference(
            box((0.016, 0.016, 0.012)).apply_translation((0, ROD_Y, z)),
            cylinder(0.0043, 0.02).apply_translation((0, ROD_Y, z)),
        )
        body.add(bush, GREY, name=f"rod guide {i}")
    # Hinge bracket: two cheeks behind the rim carrying the pin.
    cheeks = []
    for x in (-0.035, 0.035):
        cheeks.append(box((0.01, 0.038, 0.028)).apply_translation((x, 0.157, 0.445)))
        cheeks.append(box((0.01, 0.014, 0.018)).apply_translation((x, HINGE_Y, 0.464)))
    body.add(union(*cheeks), BLACK, name="hinge bracket")
    body.add(cylinder(0.003, 0.082), CHROME, at=(0, HINGE_Y, HINGE_Z), rpy=X, name="hinge pin")

    lid = m.part("lid", mass=0.55)
    dome = lathe([(0.0, 0.466), (0.150, 0.466), (0.150, 0.478), (0.144, 0.484), (0.11, 0.492), (0.06, 0.497), (0.0, 0.499)])
    lid.add(dome, STEEL, name="lid dome")
    bore = cylinder(0.0035, 0.07).apply_transform(_along_x(0, HINGE_Y, HINGE_Z))
    leaf = union(
        box((0.044, 0.032, 0.006)).apply_translation((0, 0.151, HINGE_Z + 0.003)),
        cylinder(0.006, 0.056).apply_transform(_along_x(0, HINGE_Y, HINGE_Z)),
    )
    lid.add(difference(leaf, bore), BLACK, name="hinge leaf")

    pedal = m.part("pedal", mass=0.25)
    pedal.add(box((0.11, 0.056, 0.012), bevel=0.004), STEEL, at=(0, -0.187, 0.044), name="foot pad")
    for i, y in enumerate((-0.202, -0.187, -0.172)):
        pedal.add(box((0.09, 0.006, 0.003), bevel=0.001), BLACK, at=(0, y, 0.0508), name=f"grip strip {i}")
    arm = tube([(0, -0.175, 0.043), (0, -0.14, 0.040), (0, 0, AXLE_Z), (0, 0.04, 0.018), (0, 0.160, 0.018)], 0.006)
    pedal.add(arm, CHROME, name="lever arm")
    pedal.add(cylinder(0.007, 0.03), BLACK, at=(0, 0, AXLE_Z), rpy=X, name="pivot hub")
    pedal.add(cylinder(0.004, 0.104), CHROME, at=(0, 0, AXLE_Z), rpy=X, name="pivot axle")

    rod = m.part("push_rod", mass=0.08)
    bottom, top = 0.024, HINGE_Z - 0.004
    rod.add(cylinder(0.004, top - bottom), CHROME, at=(0, ROD_Y, (top + bottom) / 2), name="rod")
    rod.add(sphere(0.004), CHROME, at=(0, ROD_Y, top), name="rod tip")

    bucket = m.part("bucket", mass=0.45)
    pail = lathe([(0.0, 0.062), (0.128, 0.062), (0.137, 0.44), (0.140, 0.44), (0.140, 0.447), (0.1345, 0.447), (0.1255, 0.065), (0.0, 0.065)])
    holes = [cylinder(0.0033, 0.03).apply_transform(_along_x(x, 0, 0.43)) for x in (-0.137, 0.137)]
    bucket.add(difference(pail, *holes), GREY, name="pail")

    handle = m.part("bucket_handle", mass=0.05)
    r = 0.128
    arc = [(r * math.cos(a), -r * math.sin(a), 0.43) for a in [math.pi * i / 16 for i in range(17)]]
    wire = tube([(0.139, 0, 0.43)] + arc + [(-0.139, 0, 0.43)], 0.0028)
    handle.add(wire, CHROME, name="bail")

    m.joint("pedal_hinge", "hinge", "body", "pedal", origin=(0, 0, AXLE_Z), axis=(1, 0, 0), lower=0, upper=PEDAL_MAX)
    m.joint("rod_slide", "slide", "body", "push_rod", origin=(0, ROD_Y, 0.25), axis=(0, 0, 1), lower=0, upper=ROD_MAX)
    m.joint("lid_hinge", "hinge", "body", "lid", origin=(0, HINGE_Y, HINGE_Z), axis=(-1, 0, 0), lower=0, upper=LID_MAX)
    m.joint("bucket_lift", "slide", "body", "bucket", origin=(0, 0, 0.25), axis=(0, 0, 1), lower=0, upper=0.40)
    m.joint("handle_swing", "hinge", "bucket", "bucket_handle", origin=(0, 0, 0.43), axis=(-1, 0, 0), lower=0, upper=1.57)
    return m


def _along_x(x, y, z):
    return [[0, 0, 1, x], [0, 1, 0, y], [-1, 0, 0, z], [0, 0, 0, 1]]


def tests(t: Tests) -> None:
    # The kit cannot link joints, so posing one alone drives it into the part it works with or is shut in by.
    t.allow_overlap("pedal", "push_rod", "the pedal tail lifts the rod; they move together on the real bin")
    t.allow_overlap("push_rod", "lid", "the rod pushes the lid open; they move together on the real bin")
    t.allow_overlap("lid", "bucket", "the bucket comes out only with the lid open; tested open below")
    t.allow_overlap("lid", "bucket_handle", "the handle lifts only with the lid open; tested open below")
    pad = t.bounds("pedal")
    lid = t.bounds("lid")
    rod = t.bounds("push_rod")
    # One press of the foot works all three together.
    with t.pose(pedal_hinge=PEDAL_MAX, rod_slide=ROD_MAX, lid_hinge=LID_PRESS):
        down = t.bounds("pedal")
        # The pad's underside rests at 38 mm and is the lowest point once pressed.
        t.check("the pedal pad goes down", down[0][2] < 0.038 - 0.025, f"{down[0][2]:.4f}")
        t.check("the pedal stays off the floor", down[0][2] >= -0.001, f"{down[0][2]:.4f}")
        t.check("the rod rises", t.bounds("push_rod")[1][2] > rod[1][2] + 0.02)
        t.check("the lid lifts", t.bounds("lid")[1][2] > lid[1][2] + 0.2)
    # The linkage moved in step: the parts stay in touch and never pass through each other.
    for i in range(5):
        k = i / 4
        phi = PEDAL_MAX * k
        rise = ROD_MAX * math.sin(phi) / math.sin(PEDAL_MAX)
        # Lid angle that rests on the rod's rounded tip, 12 mm in front of the hinge.
        lo, hi = 0.0, 1.5
        for _ in range(40):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if 0.012 * math.tan(mid) - 0.004 / math.cos(mid) + 0.004 < rise else (lo, mid)
        with t.pose(pedal_hinge=phi, rod_slide=rise, lid_hinge=lo):
            a, b = t.distance("pedal", "push_rod"), t.distance("push_rod", "lid")
            t.check(f"linkage in touch at step {i}", abs(a) < 0.0015 and abs(b) < 0.0015, f"pedal-rod {a:.4f}, rod-lid {b:.4f}, lid {lo:.2f}")
    pail = t.bounds("bucket")
    for lift in (0.05, 0.15, 0.25, 0.35, 0.40):
        with t.pose(lid_hinge=LID_MAX, bucket_lift=lift):
            gap = t.distance("bucket", "lid")
            t.check(f"the open lid clears the bucket at {lift}", gap > 0.002, f"{gap:.4f}")
    with t.pose(lid_hinge=LID_MAX, bucket_lift=0.40):
        t.check("the bucket lifts clear of the bin", t.bounds("bucket")[0][2] > t.bounds("body")[1][2] - 0.02)
        t.check("the bucket goes straight up", abs(t.bounds("bucket")[0][0] - pail[0][0]) < 0.001)
    flat = t.bounds("bucket_handle")
    with t.pose(lid_hinge=LID_MAX, handle_swing=1.57):
        gap = t.distance("bucket_handle", "lid")
        t.check("the raised handle clears the open lid", gap > 0.002, f"{gap:.4f}")
        t.check("the handle swings up", t.bounds("bucket_handle")[1][2] > flat[1][2] + 0.1)
