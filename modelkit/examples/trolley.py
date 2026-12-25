"""A hand trolley with two wheels that turn: rods, wheels on spin joints, parts that meet without sinking into each other."""

from modelkit import Material, Model, Tests, box, cylinder, torus, tube, union

PAINT = Material("red paint", (0.75, 0.13, 0.1), roughness=0.45)
RUBBER = Material("rubber", (0.08, 0.08, 0.08), roughness=0.9)
STEEL = Material("steel", (0.7, 0.72, 0.75), roughness=0.3, metallic=1.0)
R = 0.1


def build() -> Model:
    m = Model("trolley")
    frame = m.part("frame", mass=5)
    rails = [tube([(x, 0, 0.1), (x, 0, 1.0), (x, 0.08, 1.12)], 0.016) for x in (-0.18, 0.18)]
    frame.add(union(*rails, tube([(-0.18, 0.08, 1.12), (0.18, 0.08, 1.12)], 0.016)), PAINT, name="rails")
    for z in (0.45, 0.8):
        frame.add(box((0.36, 0.012, 0.05)), PAINT, at=(0, 0, z))
    frame.add(box((0.42, 0.24, 0.012), bevel=0.003), PAINT, at=(0, -0.12, 0.006), name="toe plate")
    frame.add(union(*[tube([(x, -0.01, 0.012), (x, 0, 0.12)], 0.012) for x in (-0.18, 0.18)]), PAINT, name="feet")
    frame.add(cylinder(0.01, 0.5), STEEL, at=(0, 0.06, R), rpy=(0, 1.5708, 0), name="axle")
    frame.add(union(*[tube([(x, 0, 0.14), (x, 0.06, R)], 0.012) for x in (-0.18, 0.18)]), PAINT, name="axle arms")
    for side, x in (("left", -0.23), ("right", 0.23)):
        wheel = m.part(f"{side}_wheel", mass=0.7)
        wheel.add(torus(R - 0.022, 0.022), RUBBER, at=(x, 0.06, R), rpy=(0, 1.5708, 0), name="tyre")
        wheel.add(cylinder(R - 0.035, 0.028), STEEL, at=(x, 0.06, R), rpy=(0, 1.5708, 0), name="hub")
        m.joint(f"{side}_spin", "spin", "frame", f"{side}_wheel", origin=(x, 0.06, R), axis=(1, 0, 0))
    return m


def tests(t: Tests) -> None:
    for side in ("left", "right"):
        t.allow_overlap("frame", f"{side}_wheel", "the axle runs through the hub")
    low = t.bounds("left_wheel")[0][2]
    t.check("the wheels and the toe plate stand together", abs(low - t.bounds("frame")[0][2]) < 0.005, f"{low:.3f}")
