"""An interior four-panel door (838 x 1981 x 44 mm) in its lining, with butt hinges, lever handles and a latch."""

from modelkit import Material, Model, Tests, box, cylinder, extrude, lathe, tube

OAK = Material("oak", (0.66, 0.46, 0.27), roughness=0.55)
OAK_PANEL = Material("oak panel", (0.71, 0.51, 0.31), roughness=0.55)
PAINT = Material("white paint", (0.9, 0.89, 0.86), roughness=0.45)
STEEL = Material("satin steel", (0.68, 0.69, 0.71), roughness=0.35, metallic=1.0)

W, H, T = 0.838, 1.981, 0.044
X = W / 2
Z0 = 0.018                      # underside of the leaf: 6 mm over the threshold
Z1 = Z0 + H
YF, YB = -0.0575, -0.0135       # front and back faces of the shut leaf
YC = (YF + YB) / 2
XJ = X + 0.003                  # inner face of each jamb: 3 mm gap
ZHEAD = Z1 + 0.003
ZH = 1.0                        # handle height
XS = X - 0.057                  # spindle: 57 mm backset
PIN_X, PIN_Y = -X - 0.0015, -0.0645
HINGES = (0.29, 1.07, 1.80)     # centres of the three 100 mm butts
HALF = 1.5708


def block(part, mat, x0, x1, y0, y1, z0, z1, name=None, bevel=0.0):
    part.add(box((x1 - x0, y1 - y0, z1 - z0), bevel=bevel), mat,
             at=((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), name=name)


def ring(r_in, r_out, h):
    return lathe([(r_in, 0), (r_out, 0), (r_out, h), (r_in, h), (r_in, 0)])


def build() -> Model:
    m = Model("door")
    frame = m.part("frame", mass=0)  # built into the wall

    # Lining: hinge jamb, latch jamb (with the latch pocket left open), head, threshold.
    D = 0.0575
    block(frame, PAINT, -XJ - 0.032, -XJ, -D, D, 0, ZHEAD, "hinge jamb")
    a, b = XJ, XJ + 0.032
    py0, py1, pz0, pz1 = YC - 0.0075, YC + 0.009, ZH - 0.013, ZH + 0.013
    block(frame, PAINT, a, b, -D, D, 0, pz0, "latch jamb low")
    block(frame, PAINT, a, b, -D, D, pz1, ZHEAD, "latch jamb high")
    block(frame, PAINT, a, b, -D, py0, pz0, pz1)
    block(frame, PAINT, a, b, py1, D, pz0, pz1)
    block(frame, PAINT, a + 0.012, b, py0, py1, pz0, pz1)
    block(frame, PAINT, -XJ - 0.032, XJ + 0.032, -D, D, ZHEAD, ZHEAD + 0.032, "head")
    block(frame, OAK, -XJ, XJ, -D, D, 0, 0.012, "threshold", bevel=0.003)

    # Stops the leaf shuts against, 1 mm behind it.
    s0, s1 = YB + 0.001, YB + 0.017
    block(frame, PAINT, -XJ, -XJ + 0.012, s0, s1, 0.012, ZHEAD, "hinge stop")
    block(frame, PAINT, XJ - 0.012, XJ, s0, s1, 0.012, ZHEAD, "latch stop")
    block(frame, PAINT, -XJ + 0.012, XJ - 0.012, s0, s1, ZHEAD - 0.012, ZHEAD, "head stop")

    # Architraves on both faces, set back 6 mm from the lining edge.
    i, o, top = XJ + 0.006, XJ + 0.076, ZHEAD + 0.006
    for side, y0, y1 in (("front", -D - 0.018, -D), ("back", D, D + 0.018)):
        block(frame, PAINT, -o, -i, y0, y1, 0, top, f"{side} architrave left", bevel=0.005)
        block(frame, PAINT, i, o, y0, y1, 0, top, f"{side} architrave right", bevel=0.005)
        block(frame, PAINT, -o, o, y0, y1, top, top + 0.07, f"{side} architrave head", bevel=0.005)

    # Strike plate round the latch hole.
    sx = XJ - 0.0012
    block(frame, STEEL, sx, XJ, YC - 0.014, YC + 0.016, pz1, pz1 + 0.018, "strike top")
    block(frame, STEEL, sx, XJ, YC - 0.014, YC + 0.016, pz0 - 0.018, pz0, "strike bottom")
    block(frame, STEEL, sx, XJ, YC - 0.014, py0, pz0, pz1)
    block(frame, STEEL, sx, XJ, py1, YC + 0.016, pz0, pz1)

    # ---- the leaf: stiles, rails, muntin and raised panels ----
    door = m.part("door", mass=25)
    stile = 0.11
    block(door, OAK, -X, -X + stile, YF, YB, Z0, Z1, "hinge stile")
    # Lock stile, built round the latch mortise and the spindle hole.
    l0 = X - stile
    mz0, mz1 = ZH - 0.0113, ZH + 0.0113
    block(door, OAK, l0, X, YF, YB, Z0, mz0, "lock stile low")
    block(door, OAK, l0, X, YF, YB, mz1, Z1, "lock stile high")
    block(door, OAK, l0, XS - 0.007, YF, YB, mz0, mz1)
    block(door, OAK, XS - 0.007, XS + 0.007, YF, YB, mz0, ZH - 0.007)
    block(door, OAK, XS - 0.007, XS + 0.007, YF, YB, ZH + 0.007, mz1)
    block(door, OAK, XS + 0.007, X - 0.048, YF, YB, mz0, mz1)
    block(door, OAK, X - 0.048, X, YF, YC - 0.0063, mz0, mz1)
    block(door, OAK, X - 0.048, X, YC + 0.0063, YB, mz0, mz1)

    rails = (("bottom rail", Z0, Z0 + 0.22), ("lock rail", 0.90, 1.10), ("top rail", Z1 - 0.11, Z1))
    for name, z0, z1 in rails:
        block(door, OAK, -X + stile, l0, YF, YB, z0, z1, name)
    for row, z0, z1 in (("lower", Z0 + 0.22, 0.90), ("upper", 1.10, Z1 - 0.11)):
        block(door, OAK, -0.05, 0.05, YF, YB, z0, z1, f"{row} muntin")
        for col, x0, x1 in (("left", -X + stile, -0.05), ("right", 0.05, l0)):
            block(door, OAK_PANEL, x0, x1, YC - 0.007, YC + 0.007, z0, z1, f"{row} {col} panel")
            for face, y0, y1 in (("front", YC - 0.017, YC - 0.007), ("back", YC + 0.007, YC + 0.017)):
                block(door, OAK_PANEL, x0 + 0.035, x1 - 0.035, y0, y1, z0 + 0.035, z1 - 0.035,
                      f"{row} {col} {face} field", bevel=0.008)

    # Latch faceplate on the leading edge.
    block(door, STEEL, X, X + 0.001, YC - 0.012, YC + 0.012, mz1, mz1 + 0.018, "faceplate top")
    block(door, STEEL, X, X + 0.001, YC - 0.012, YC + 0.012, mz0 - 0.018, mz0, "faceplate bottom")
    block(door, STEEL, X, X + 0.001, YC - 0.012, YC - 0.0063, mz0, mz1)
    block(door, STEEL, X, X + 0.001, YC + 0.0063, YC + 0.012, mz0, mz1)

    door.add(ring(0.0105, 0.026, 0.009), STEEL, at=(XS, YF, ZH), rpy=(HALF, 0, 0), name="front rose")
    door.add(ring(0.0105, 0.026, 0.009), STEEL, at=(XS, YB, ZH), rpy=(-HALF, 0, 0), name="back rose")

    # ---- butt hinges: five knuckles each, 1, 3, 5 on the jamb, 2 and 4 on the leaf ----
    for n, zc in enumerate(HINGES):
        za = zc - 0.05
        block(frame, STEEL, -XJ, -XJ + 0.0013, -0.056, -0.025, za, za + 0.1, f"jamb leaf {n}")
        block(door, STEEL, -X - 0.0013, -X, -0.056, -0.025, za, za + 0.1, f"door leaf {n}")
        for k in range(5):
            z0, z1 = za + 0.02 * k + 0.00025, za + 0.02 * (k + 1) - 0.00025
            if k % 2 == 0:
                block(frame, STEEL, -XJ, -XJ + 0.0013, PIN_Y, -0.0555, z0, z1)
                frame.add(cylinder(0.0065, z1 - z0), STEEL, at=(PIN_X, PIN_Y, (z0 + z1) / 2))
            else:
                block(door, STEEL, -X - 0.0013, -X, PIN_Y, -0.0555, z0, z1)
                door.add(ring(0.0038, 0.0065, z1 - z0), STEEL, at=(PIN_X, PIN_Y, z0))
        frame.add(cylinder(0.0035, 0.106), STEEL, at=(PIN_X, PIN_Y, zc), name=f"pin {n}")

    # ---- handle: two levers on one square spindle ----
    handle = m.part("handle", mass=0.6)
    handle.add(box((0.008, T, 0.008)), STEEL, at=(XS, YC, ZH), name="spindle")
    for face, y, d in (("front", YF, -1), ("back", YB, 1)):
        out = y + d * 0.05
        handle.add(tube([(XS, y, ZH), (XS, out, ZH)], 0.01), STEEL, name=f"{face} neck")
        handle.add(tube([(XS, out, ZH), (XS - 0.115, out, ZH)], 0.0095), STEEL, name=f"{face} lever")

    # ---- latch bolt: flat on the catching side, slanted on the closing side ----
    latch = m.part("latch", mass=0.05)
    nose = [(X - 0.035, YC - 0.006), (X + 0.011, YC - 0.006), (X + 0.011, YC - 0.002),
            (X, YC + 0.006), (X - 0.035, YC + 0.006)]
    latch.add(extrude(nose, 0.022), STEEL, at=(0, 0, ZH - 0.011), name="bolt")

    m.joint("door_hinge", "hinge", "frame", "door", origin=(PIN_X, PIN_Y, ZH), axis=(0, 0, -1),
            lower=0, upper=1.75)
    m.joint("handle_turn", "hinge", "door", "handle", origin=(XS, YC, ZH), axis=(0, -1, 0),
            lower=0, upper=0.75)
    m.joint("latch_slide", "slide", "door", "latch", origin=(X, YC, ZH), axis=(-1, 0, 0),
            lower=0, upper=0.011)
    return m


def tests(t: Tests) -> None:
    shut = t.bounds("door")
    with t.pose(door_hinge=1.57, latch_slide=0.011):
        b = t.bounds("door")
        t.check("the door swings out to the front", b[0][1] < shut[0][1] - 0.7, f"{b[0][1]:.3f}")
        t.check("it stays at its hinge side", b[1][0] < -X + 0.1, f"{b[1][0]:.3f}")
        t.check("it stays level", abs(b[0][2] - shut[0][2]) < 0.001)
    rest = t.bounds("handle")
    with t.pose(handle_turn=0.75):
        t.check("the lever presses down", t.bounds("handle")[0][2] < rest[0][2] - 0.05)
    bolt = t.bounds("latch")
    t.check("the bolt is at handle height", abs((bolt[0][2] + bolt[1][2]) / 2 - ZH) < 0.001, f"{bolt}")
    t.check("the bolt reaches past the jamb face", bolt[1][0] > XJ + 0.005)
    with t.pose(latch_slide=0.011):
        t.check("the bolt draws back into the leaf", t.bounds("latch")[1][0] <= X + 0.0005)
