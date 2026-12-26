# The model kit

A model is a Python program; this builds it, checks it and writes one GLB with physics. The approach is
[USDCraft](https://github.com/NVlabs/USDCraft)'s (program, compile, checks, repair); the code is ours, over the
libraries theirs uses. strata-agent's authoring agent writes these programs; a person approves the result here.

```bash
uv run python -m modelkit model.py --out build/thing   # model.glb, lite.glb, look.png, report.json; exit 1 if a check fails
```

The program is ordinary Python and runs with your rights: run one you did not write in a sandbox.

`lite.glb` has the same parts and joints with each shape simplified (`lite.lighten`, 5 mm): a bicycle goes from
35,000 triangles to 7,000. The full `model.glb` is the one to render (`etch models still NAME --look realistic`).

## Colours

Etch can give a model in other colours, and its parts for that are materials, by name. So give each thing a person might
ask to recolour its own material, named for what it is ("body", "wheels", "lid"), even where two start the same colour,
and use one colour for each name. Keep the fixed things (glass, tyres, metal) in materials of their own. The model itself
declares nothing: which materials are parts, and what each may be, is recorded in Etch.

## The file

Two whole examples: [examples/chest.py](examples/chest.py) and [examples/trolley.py](examples/trolley.py).
`--views '[{"azimuth": 90, "elevation": 0, "mode": "parts", "pose": {"lid_hinge": 1.2}}]'` draws those views instead
of the four (modes: `material`, `clay`, `parts`).

`build() -> Model` and, optionally, `tests(t: Tests)`. Metres, kilograms, radians. Z is up, the front faces -Y, the
model stands on z=0. Everything, joint origins and axes included, is written in that one frame with the joints at rest.

```python
from modelkit import Material, Model, box

WOOD = Material("wood", (0.62, 0.42, 0.24))  # rgb as seen, 0 to 1; roughness, metallic, alpha


def build():
    m = Model("chest")
    base = m.part("base", mass=4)  # kg; 0 is fixed to the world
    base.add(box((0.6, 0.4, 0.3), bevel=0.01), WOOD, at=(0, 0, 0.15), name="trunk")
    lid = m.part("lid", mass=1)
    lid.add(box((0.6, 0.4, 0.05)), WOOD, at=(0, 0, 0.325), name="lid")
    m.joint("hinge", "hinge", "base", "lid", origin=(0, 0.2, 0.3), axis=(-1, 0, 0), lower=0, upper=1.6)
    return m


def tests(t):
    shut = t.bounds("lid")
    with t.pose(hinge=1.2):
        t.check("the lid lifts", t.bounds("lid")[1][2] > shut[1][2] + 0.1)
```

- Shapes: `box(size, bevel)`, `cylinder(radius, length)`, `sphere`, `capsule`, `torus`, `tube(points, radius)`,
  `lathe([(radius, z), ...])`, `extrude(outline, height)`, `union`, `difference`, `intersection`,
  `hull(points)`, `loft([ring, ring, ...])` (flat rings of 3D points, the same number in each), `sweep(outline, path)`.
  Edges: `fillet(mesh, r)` rounds and `chamfer(mesh, size)` cuts every outward edge (anything thinner than twice that
  is lost); `offset(mesh, d)` grows or shrinks; `shell(mesh, thickness)` hollows (open it with `difference`). There
  is no CadQuery, no picking of single edges and no smooth (curved) loft. `part.add(mesh, material, at=, rpy=, name=)`.
- Joints: `hinge` and `slide` (limits, 0 is rest), `spin`, `fixed`. A tree: one parent each.
- Tests: `t.check(name, ok, details)`, `t.pose(joint=value)`, `t.bounds(part)`, `t.distance(a, b)`,
  `t.allow_overlap(a, b, reason)`, `t.allow_loose(part, reason)`.

Every model is also checked for: parts in pieces that do not touch, parts floating free, joints that hold nothing,
parts running into each other at rest or through a joint's travel, not standing on the floor, and over 40,000
triangles.

## Levels of detail

A program may declare `build(detail="full")` and take `"full"`, `"medium"` or `"low"`: fewer curve segments, plainer
bevels and small decoration left out, with the same parts and joints and the same tests passing. A full build also
builds and checks the other two (`medium.glb`, `low.glb`); `--detail low` builds just that one as `model.glb`.

```python
def build(detail="full"):
    sides = {"full": 48, "medium": 24, "low": 10}[detail]
    cylinder(0.05, 0.2, sections=sides)
```

`cylinder`, `tube` and `lathe` take `sections`, as do `capsule` and `torus` (`major_sections`, `minor_sections`);
`sphere` and a `box` bevel take `subdivisions`.

## The GLB

A node per part, nested as the joints hang them, with its mass; under it a node per shape, which collides as its
convex hull (`KHR_physics_rigid_bodies`, a draft; a hollow thing is solid to physics); the joints and their limits,
and a `move` clip that works each joint.

`model.extras` is written as the scene's `extras.strata`. A player that drives a thing reads `vehicle`:
`{kind: "bicycle", forward, frame, steer, crank, rearWheel, frontWheel, pedals, chainRatio, brakeTorque}`, where the
names are parts and `forward` is in the GLB's axes (Y up).
