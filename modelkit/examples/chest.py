"""A toy chest whose lid opens: parts, a hinge, and a test that works it."""

from modelkit import Material, Model, Tests, box

WOOD = Material("wood", (0.62, 0.42, 0.24), roughness=0.7)
BRASS = Material("brass", (0.83, 0.66, 0.26), roughness=0.35, metallic=1.0)


def build() -> Model:
    m = Model("chest")
    base = m.part("base", mass=4)
    base.add(box((0.6, 0.4, 0.3), bevel=0.012), WOOD, at=(0, 0, 0.15), name="trunk")
    # Set 2 mm into the trunk, so the lock is fixed to it and not floating against its face.
    base.add(box((0.07, 0.014, 0.09), bevel=0.004), BRASS, at=(0, -0.205, 0.23), name="lock")
    lid = m.part("lid", mass=1)
    lid.add(box((0.6, 0.4, 0.05), bevel=0.012), WOOD, at=(0, 0, 0.325), name="board")
    m.joint("lid_hinge", "hinge", "base", "lid", origin=(0, 0.2, 0.3), axis=(-1, 0, 0), lower=0, upper=1.6)
    return m


def tests(t: Tests) -> None:
    shut = t.bounds("lid")
    with t.pose(lid_hinge=1.2):
        t.check("the lid lifts", t.bounds("lid")[1][2] > shut[1][2] + 0.1)
