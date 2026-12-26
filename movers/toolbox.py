"""A 19 inch steel toolbox: hinged lid, fold-down carry handle, two front flip latches."""

from modelkit import Material, Model, Tests, box, cylinder, difference, tube, union

RED = Material("red painted steel", (0.72, 0.08, 0.06), roughness=0.38, metallic=0.35)
STEEL = Material("zinc plated steel", (0.72, 0.74, 0.77), roughness=0.3, metallic=1.0)
GRIP = Material("black plastic", (0.05, 0.05, 0.055), roughness=0.7)

L, D = 0.48, 0.20            # length (X), depth (Y)
H, LH = 0.150, 0.050         # body height, lid height
T = 0.0015                   # wall as modelled
TOP = H + LH
HY = D / 2 + 0.005           # lid hinge axis, just behind the back wall
HZ = TOP + 0.0102            # handle pivot height
LY, LZ = -D / 2 - 0.0062, 0.128  # latch pivot
LATCHES = (("left", -0.15), ("right", 0.15))
X_AXIS = (0, 1.5708, 0)


def build() -> Model:
    m = Model("toolbox")

    base = m.part("base", mass=2.2)
    shell = difference(box((L, D, H), bevel=0.0025),
                       box((L - 2 * T, D - 2 * T, H)).apply_translation((0, 0, T)))
    base.add(shell, RED, at=(0, 0, H / 2), name="body")
    # pressed stiffening rib on the front
    base.add(box((0.40, 0.003, 0.016), bevel=0.001), RED, at=(0, -D / 2 - 0.0008, 0.06), name="front rib")

    lid = m.part("lid", mass=0.9)
    cap = difference(box((L, D, LH), bevel=0.0025),
                     box((L - 2 * T, D - 2 * T, LH)).apply_translation((0, 0, -T)))
    lid.add(cap, RED, at=(0, 0, H + LH / 2), name="cover")

    # piano hinge in five knuckles: base, lid, base, lid, base
    seg = 0.088
    for i in range(5):
        x = (i - 2) * (seg + 0.001)
        part, z = (base, H - 0.0015) if i % 2 == 0 else (lid, H + 0.0015)
        part.add(cylinder(0.005, seg), STEEL, at=(x, HY, H), rpy=X_AXIS, name=f"knuckle {i}")
        part.add(box((seg, 0.006, 0.003)), STEEL, at=(x, D / 2 + 0.002, z), name=f"hinge leaf {i}")

    # handle brackets on the lid
    for side, x in (("left", -0.087), ("right", 0.087)):
        lid.add(box((0.012, 0.024, 0.017), bevel=0.003), STEEL, at=(x, 0, TOP + 0.008), name=f"{side} handle bracket")

    handle = m.part("handle", mass=0.18)
    bar = tube([(-0.087, 0, HZ), (-0.072, 0, HZ), (-0.072, -0.055, HZ), (0.072, -0.055, HZ),
                (0.072, 0, HZ), (0.087, 0, HZ)], 0.005)
    handle.add(bar, STEEL, name="bail")
    handle.add(cylinder(0.01, 0.11), GRIP, at=(0, -0.055, HZ), rpy=X_AXIS, name="grip")

    for side, x in LATCHES:
        for dx in (-0.018, 0.018):
            base.add(box((0.005, 0.0105, 0.012), bevel=0.001), STEEL, at=(x + dx, -D / 2 - 0.0047, LZ),
                     name=f"{side} latch ear {'a' if dx < 0 else 'b'}")
        # keeper on the lid that the latch hooks over
        lid.add(box((0.022, 0.005, 0.008), bevel=0.001), STEEL, at=(x, -D / 2 - 0.0019, 0.162), name=f"{side} keeper")
        latch = m.part(f"{side}_latch", mass=0.04)
        latch.add(cylinder(0.0022, 0.037), STEEL, at=(x, LY, LZ), rpy=X_AXIS, name="pin")
        latch.add(cylinder(0.004, 0.030), STEEL, at=(x, LY, LZ), rpy=X_AXIS, name="barrel")
        latch.add(box((0.030, 0.003, 0.042)), STEEL, at=(x, LY - 0.0008, LZ + 0.021), name="flap")
        latch.add(box((0.030, 0.0077, 0.004)), STEEL, at=(x, -0.10485, 0.1683), name="hook")
        m.joint(f"{side}_latch_hinge", "hinge", "base", f"{side}_latch", origin=(x, LY, LZ),
                axis=(1, 0, 0), lower=0, upper=2.2)

    m.joint("lid_hinge", "hinge", "base", "lid", origin=(0, HY, H), axis=(-1, 0, 0), lower=0, upper=1.9)
    m.joint("handle_pivot", "hinge", "lid", "handle", origin=(0, 0, HZ), axis=(-1, 0, 0), lower=0, upper=1.5708)
    return m


def tests(t: Tests) -> None:
    t.allow_overlap("lid", "handle", "the ends of the handle bail turn inside the two brackets")
    for side, _ in LATCHES:
        t.allow_overlap("base", f"{side}_latch", "the latch pin runs through its two ears")

    shut = t.bounds("lid")
    flat = t.bounds("handle")
    with t.pose(handle_pivot=1.5708):
        up = t.bounds("handle")
        t.check("the handle stands up", up[1][2] > flat[1][2] + 0.04, f"{up[1][2]:.3f}")
    open_latches = {f"{side}_latch_hinge": 2.2 for side, _ in LATCHES}
    for side, _ in LATCHES:
        was = t.bounds(f"{side}_latch")
        with t.pose(**open_latches):
            now = t.bounds(f"{side}_latch")
            t.check(f"the {side} latch flips forward", now[0][1] < was[0][1] - 0.02, f"{now[0][1]:.3f}")
    with t.pose(lid_hinge=1.2, **open_latches):
        now = t.bounds("lid")
        t.check("the lid lifts", now[1][2] > shut[1][2] + 0.1, f"{now[1][2]:.3f}")
