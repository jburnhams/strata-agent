"""A 14 inch laptop: aluminium base with keyboard, trackpad and ports; a thin lid on a hinge along the back."""

from modelkit import Material, Model, Tests, box, cylinder, difference, union

ALU = Material("aluminium", (0.68, 0.70, 0.73), roughness=0.4, metallic=0.8)
DARK_ALU = Material("hinge metal", (0.22, 0.23, 0.25), roughness=0.45, metallic=0.7)
TRAY = Material("keyboard well", (0.12, 0.12, 0.13), roughness=0.7)
KEY = Material("key plastic", (0.04, 0.04, 0.045), roughness=0.6)
PAD = Material("trackpad glass", (0.55, 0.57, 0.60), roughness=0.2, metallic=0.4)
GLASS = Material("bezel glass", (0.015, 0.015, 0.018), roughness=0.08)
SCREEN = Material("display", (0.10, 0.28, 0.55), roughness=0.1)
RUBBER = Material("rubber", (0.06, 0.06, 0.06), roughness=0.9)

W, D = 0.313, 0.221          # footprint
Z0, TOP = 0.0015, 0.013      # underside (on its feet) and top face of the base
AY, AZ = 0.104, TOP + 0.003  # hinge axis
HALF = 0.0025                # half the lid's thickness
SIDEWAYS = (0, 1.5708, 0)
PITCH = 0.0188


def rod(radius, x0, x1):
    return cylinder(radius, x1 - x0).apply_translation((0, 0, 0)), ((x0 + x1) / 2, AY, AZ)


def block(size, at, bevel=0.0):
    return box(size, bevel=bevel).apply_translation(at)


def keys():
    """(x centre, y centre, width, depth) of every key."""
    found = []
    rows = [
        (0.0095, [1.5] + [1] * 13),
        (0.0185, [1] * 13 + [1.5]),
        (0.0185, [1.5] + [1] * 13),
        (0.0185, [1.75] + [1] * 11 + [1.75]),
        (0.0185, [2.25] + [1] * 10 + [2.25]),
        (0.0185, [1, 1, 1, 1.25, 5, 1.25, 1]),  # the arrows follow
    ]
    back = 0.090
    for depth, units in rows:
        x = -14.5 * PITCH / 2
        y = back - depth / 2
        for u in units:
            found.append((x + u * PITCH / 2, y, u * PITCH - 0.0028, depth - 0.0026))
            x += u * PITCH
        if len(units) == 7:
            half = depth / 2
            for i in range(3):
                cx = x + (i + 0.5) * PITCH
                found.append((cx, y - half / 2, PITCH - 0.0028, half - 0.0014))
                if i == 1:
                    found.append((cx, y + half / 2, PITCH - 0.0028, half - 0.0014))
        back -= depth
    return found


def build() -> Model:
    m = Model("laptop")
    base = m.part("base", mass=1.15)

    shell = block((W, D, TOP - Z0), (0, 0, (TOP + Z0) / 2), bevel=0.003)
    cuts = [
        block((0.277, 0.106, 0.003), (0, 0.039, TOP)),      # keyboard well, 1.5 mm deep
        block((0.132, 0.082, 0.0016), (0, -0.060, TOP)),    # trackpad seat
        block((0.040, 0.004, 0.003), (0, -D / 2, TOP)),     # thumb notch
    ]
    ports = [(-1, 0.070, 0.009, 0.0032), (-1, 0.052, 0.009, 0.0032), (-1, 0.032, 0.0036, 0.0036),
             (1, 0.068, 0.015, 0.0055), (1, 0.045, 0.013, 0.0048)]
    cuts += [block((0.012, ln, h), (s * W / 2, y, 0.0072)) for s, y, ln, h in ports]
    base.add(difference(shell, *cuts), ALU, name="base shell")

    for i, (s, y, ln, h) in enumerate(ports):
        base.add(box((0.001, ln, h)), TRAY, at=(s * (W / 2 - 0.0061), y, 0.0072), name=f"port {i + 1}")

    base.add(box((0.277, 0.106, 0.0003)), TRAY, at=(0, 0.039, TOP - 0.00155), name="keyboard plate")
    for i, (x, y, w, d) in enumerate(keys()):
        base.add(box((w, d, 0.0014)), KEY, at=(x, y, TOP - 0.0009), name=f"key {i + 1}")
    base.add(box((0.130, 0.080, 0.0008), bevel=0.0002), PAD, at=(0, -0.060, TOP - 0.0005), name="trackpad")

    for s, side in ((-1, "left"), (1, "right")):
        # speaker perforations beside the keys, set a hair into the deck
        dots = [box((0.0013, 0.0013, 0.0003)).apply_translation((s * (0.1425 + 0.003 * i), -0.008 + 0.0035 * j, TOP))
                for i in range(4) for j in range(28)]
        for n, dot in enumerate(dots):
            base.add(dot, TRAY, name=f"{side} speaker {n + 1}")
        # fixed hinge knuckle and the pin that the lid turns on
        base.add(cylinder(0.0031, 0.014), DARK_ALU, at=(s * 0.118, AY, AZ), rpy=SIDEWAYS, name=f"{side} knuckle")
        base.add(cylinder(0.0012, 0.012), DARK_ALU, at=(s * 0.108, AY, AZ), rpy=SIDEWAYS, name=f"{side} pin")
        for y, end in ((-0.088, "front"), (0.088, "rear")):
            base.add(box((0.030, 0.008, 0.0017), bevel=0.0006), RUBBER, at=(s * 0.125, y, 0.00085),
                     name=f"{end} {side} foot")

    lid = m.part("lid", mass=0.45)
    under = AZ - HALF
    # A flat slab from the front edge back to the axis, then rounded about the axis, so it never dips into the deck.
    slab = union(
        block((W, AY + D / 2, 2 * HALF), (0, (AY - D / 2) / 2, AZ), bevel=0.0012),
        cylinder(HALF, W - 0.002).apply_transform(
            [[0, 0, 1, 0], [0, 1, 0, AY], [-1, 0, 0, AZ], [0, 0, 0, 1]]),
    )
    notches = [block((0.0146, 0.0076, 0.008), (s * 0.118, AY, AZ)) for s in (-1, 1)]
    pocket = block((0.307, 0.203, 0.002), (0, -0.0040, under))  # 1 mm deep
    lid.add(difference(slab, pocket, *notches), ALU, name="lid shell")
    lid.add(cylinder(0.003, 0.222), DARK_ALU, at=(0, AY, AZ), rpy=SIDEWAYS, name="hinge barrel")
    lid.add(box((0.307, 0.203, 0.0008)), GLASS, at=(0, -0.0040, under + 0.0007), name="bezel glass")
    lid.add(box((0.3018, 0.1886, 0.0002)), SCREEN, at=(0, -0.0065, under + 0.00025), name="display")
    lid.add(cylinder(0.0017, 0.0002), TRAY, at=(0, 0.0938, under + 0.00025), name="webcam")
    lid.add(cylinder(0.014, 0.0003), DARK_ALU, at=(0, 0, AZ + HALF), name="logo")

    m.joint("screen_hinge", "hinge", "base", "lid", origin=(0, AY, AZ), axis=(-1, 0, 0), lower=0, upper=2.35)
    return m


def tests(t: Tests) -> None:
    t.allow_overlap("base", "lid", "the two hinge pins run inside the lid's barrel")
    shut = t.bounds("lid")
    t.check("shut, the lid covers the base", abs(shut[0][1] + D / 2) < 0.002 and shut[1][2] < 0.022, f"{shut}")
    for angle in (0.5, 1.57, 2.35):
        with t.pose(screen_hinge=angle):
            low, high = t.bounds("lid")
            t.check(f"at {angle} the lid stays above the deck", low[2] > TOP - 0.0006, f"{low[2]:.4f}")
            t.check(f"at {angle} the screen has risen", high[2] > shut[1][2] + 0.09, f"{high[2]:.3f}")
    with t.pose(screen_hinge=2.35):
        t.check("fully open it leans back", t.bounds("lid")[1][1] > D / 2 + 0.1)
