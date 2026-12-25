"""A model that calls everything the kit offers, so both sandboxes are held to the same program. Not a nice object."""

import math

from modelkit import (
    Material,
    Model,
    box,
    capsule,
    chamfer,
    cylinder,
    difference,
    extrude,
    fillet,
    hull,
    intersection,
    lathe,
    loft,
    offset,
    shell,
    sphere,
    sweep,
    torus,
    tube,
    union,
)

STEEL = Material("steel", (0.6, 0.6, 0.65), roughness=0.3, metallic=1.0)
GLASS = Material("glass", (0.8, 0.9, 1.0), alpha=0.4)


class Row:
    def __init__(self):
        self.x = -1.4

    def next(self):
        self.x += 0.2
        return self.x


def shapes():
    square = [(-0.03, -0.03), (0.03, -0.03), (0.03, 0.03), (-0.03, 0.03)]

    def ring(z, r):
        return [(r * math.cos(i * math.pi / 4), r * math.sin(i * math.pi / 4), z) for i in range(8)]

    cube = box((0.06, 0.06, 0.06))
    return [
        ("capsule", capsule(0.03, 0.05)),
        ("chamfer", chamfer(cube, 0.005)),
        ("cylinder", cylinder(0.03, 0.06)),
        ("difference", difference(cube, sphere(0.035))),
        ("extrude", extrude(square, 0.06)),
        ("fillet", fillet(cube, 0.005)),
        ("hull", hull([(0, 0, 0), (0.05, 0, 0), (0, 0.05, 0), (0, 0, 0.05)])),
        ("intersection", intersection(cube, sphere(0.04))),
        ("lathe", lathe([(0, 0), (0.03, 0), (0.02, 0.06), (0, 0.06)])),
        ("loft", loft([ring(0, 0.03), ring(0.06, 0.02)])),
        ("offset", offset(cube, 0.004)),
        ("shell", shell(cube, 0.004)),
        ("sphere", sphere(0.03)),
        ("sweep", sweep(square, [(0, 0, 0), (0, 0, 0.05), (0.02, 0, 0.09)])),
        ("torus", torus(0.03, 0.008)),
        ("tube", tube([(0, 0, 0), (0, 0, 0.06), (0.03, 0, 0.08)], 0.008)),
        ("union", union(cube, sphere(0.038))),
    ]


def build() -> Model:
    m = Model("parity")
    base = m.part("base", mass=0)
    base.add(box((3.6, 0.3, 0.02), bevel=0.004), STEEL, at=(0.3, 0, 0.01), name="plate")
    row = Row()
    for name, mesh in shapes():
        low = mesh.bounds[0][2]
        other = mesh.copy()
        other.apply_translation((row.next(), 0, 0.02 - low))
        base.add(other, STEEL, name=name)
    moved = box((0.05, 0.05, 0.05))
    moved.apply_scale(1.2)
    moved.apply_transform([[1, 0, 0, 1.9], [0, 1, 0, 0], [0, 0, 1, 0.02 + moved.extents[2] / 2], [0, 0, 0, 1]])
    base.add(moved, STEEL, name="moved")
    lid = m.part("lid", mass=0.2)
    lid.add(box((0.1, 0.1, 0.01)), GLASS, at=(1.9, 0, 0.085), name="pane")
    hinge = m.joint("hinge", "hinge", "base", "lid", origin=(1.9, 0.05, 0.08), axis=(-1, 0, 0), lower=0, upper=1.2)
    stone = m.part("stone", mass=0.1)
    stone.add(sphere(0.03), STEEL, at=(-1.45, 0, 0.05), rpy=(0, 0, 0.5))
    m.extras["note"] = {"joint": hinge.name, "on": m.parent_of("lid"), "shapes": len(base.visuals)}
    return m


def tests(t):
    shut = t.bounds("lid")
    with t.pose(hinge=1.0):
        t.check("the lid lifts", t.bounds("lid")[1][2] > shut[1][2])
    t.check("the lid shuts again", t.bounds("lid") == shut)
    t.check("they are apart", t.distance("lid", "stone") > 1, "distance")
    t.check("the joint is there", t.model.joint_of("lid").name == "hinge")
    t.check("a part knows its mass", t.model.parts["stone"].mass == 0.1)
    t.check("this one fails", False, "on purpose")
    t.allow_overlap("base", "lid", "the pane rests on the moved block")
    t.allow_loose("stone", "it lies on the plate")
