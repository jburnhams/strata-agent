"""The bicycle as separate jointed parts, with a recorded ride and a pedalling loop: the first model that moves.

    python made/motion/bicycle.py OUT.glb

The library's `bicycle` (models/vehicle_1.py) is one joined mesh, so it cannot turn a wheel; this builds the same shapes
as seven nodes, each with its pivot at its axle. `bicycle-ride.json` is 16 seconds of it ridden in Havok (Babylon.js,
headless), world position and quaternion of each part at 30 a second: recorded, so this needs no physics engine.
Not imported into the library. Needs what build.py does (made/README.md).

Joints and mass are written as the draft KHR_physics_rigid_bodies describes them (no viewer reads them yet). Only the
wheels have colliders, and no inertia is given: enough to roll it, not for an engine to tip it over realistically. Tapping
the bicycle starts and stops the pedalling through KHR_interactivity (also unratified)."""

import json
import math
import sys
import tempfile
from pathlib import Path

import numpy as np

SHAPES, PHYSICS = "KHR_implicit_shapes", "KHR_physics_rigid_bodies"
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "models"), str(HERE.parents[1] / "src")]

import bpy  # noqa: E402
import kit  # noqa: E402
from kit import box, cyl, rod, torus  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402
from strata_python.model3d import gltf  # noqa: E402
from vehicle_1 import loft  # noqa: E402


TYRE, GREY, DARK, LIGHT, TEAL = "#2b2b2b", "#9a9a9a", "#454545", "#cfcfcf", "#3f98a6"
R = 0.34
AXLE = R + 0.03
FRONT, REAR = (0, -0.55, AXLE), (0, 0.55, AXLE)
BB, SEAT, HEAD, NECK = (0, 0.08, 0.33), (0, 0.22, 0.82), (0, -0.33, 0.82), (0, -0.37, 0.69)
# Each part's pivot, in Blender's axes (Z up, front -Y), and the part it hangs from.
PIVOT = {
    "frame": (0, 0, 0),
    "fork": NECK,
    "front_wheel": FRONT,
    "rear_wheel": REAR,
    "crank": BB,
    "pedal_r": (0.13, -0.03, 0.23),
    "pedal_l": (-0.13, 0.19, 0.43),
}
PARENT = {
    "fork": "frame",
    "rear_wheel": "frame",
    "crank": "frame",
    "front_wheel": "fork",
    "pedal_r": "crank",
    "pedal_l": "crank",
}
MASS = {"frame": 8, "fork": 2.5, "front_wheel": 1.6, "rear_wheel": 1.9, "crank": 1, "pedal_r": 0.2, "pedal_l": 0.2}
INTERACTIVITY, SELECT = "KHR_interactivity", "KHR_node_selectability"


def wheel(y):
    torus(R, 0.028, (0, y, AXLE), TYRE, axis="x", sides=48)
    torus(R - 0.035, 0.012, (0, y, AXLE), LIGHT, axis="x", sides=48)
    cyl(0.04, 0.12, (0, y, AXLE), GREY, axis="x")
    for i in range(8):
        a = math.pi * i / 8
        d = (R - 0.03) * math.cos(a), (R - 0.03) * math.sin(a)
        rod((0, y - d[0], AXLE - d[1]), (0, y + d[0], AXLE + d[1]), 0.004, GREY, 6)


def frame():
    for a, b in ((BB, SEAT), (BB, NECK), (SEAT, HEAD), (HEAD, NECK)):
        rod(a, b, 0.028, TEAL)
    for x in (0.045, -0.045):
        for a, b in ((REAR, BB), (REAR, (0, 0.2, 0.77))):
            rod((x, a[1], a[2]), (0, b[1], b[2]), 0.018, TEAL)
    rod(SEAT, (0, 0.26, 0.93), 0.018, GREY)
    loft([(0.14, 0.02, 0.92, 0.96), (0.25, 0.05, 0.91, 0.975), (0.38, 0.085, 0.91, 0.97)], TYRE, sides=10)


def fork():
    for x in (0.045, -0.045):
        rod((x, FRONT[1], FRONT[2]), (0, NECK[1], NECK[2]), 0.02, TEAL)
    rod(NECK, HEAD, 0.022, GREY)
    rod(HEAD, (0, -0.31, 0.97), 0.02, GREY)
    rod((-0.28, -0.31, 0.97), (0.28, -0.31, 0.97), 0.018, GREY)
    for x in (0.25, -0.25):
        rod((x - 0.05, -0.31, 0.97), (x + 0.05, -0.31, 0.97), 0.028, TYRE)


def crank():
    torus(0.09, 0.014, (0.05, BB[1], BB[2]), GREY, axis="x")
    cyl(0.045, 0.14, BB, DARK, axis="x")
    for a in (0, math.pi / 2):  # two spokes in the chainring, so that its turning shows
        c, s = 0.09 * math.cos(a), 0.09 * math.sin(a)
        rod((0.05, BB[1] - c, BB[2] - s), (0.05, BB[1] + c, BB[2] + s), 0.008, GREY)
    for side in (1, -1):
        y, z = 0.08 - side * 0.11, 0.33 - side * 0.1
        rod((side * 0.07, BB[1], BB[2]), (side * 0.07, y, z), 0.015, DARK)


def pedal(name):
    return lambda: box((0.11, 0.07, 0.03), PIVOT[name], TYRE, 0.008)


def part(name, make):
    """One node: everything `make` adds, joined, with its origin at the part's pivot."""
    before = set(bpy.data.objects)
    make()
    new = [o for o in bpy.data.objects if o not in before]
    bpy.context.view_layer.update()
    for o in new:
        o.data.transform(o.matrix_world)
        o.matrix_world = Matrix()
    bpy.ops.object.select_all(action="DESELECT")
    for o in new:
        o.select_set(True)
    bpy.context.view_layer.objects.active = new[0]
    bpy.ops.object.join()
    o = bpy.context.view_layer.objects.active
    o.name = o.data.name = name
    o.data.transform(Matrix.Translation(-Vector(PIVOT[name])))
    o.location = PIVOT[name]
    return o


def parts(path):
    kit.reset()
    makes = {
        "frame": frame,
        "fork": fork,
        "front_wheel": lambda: wheel(FRONT[1]),
        "rear_wheel": lambda: wheel(REAR[1]),
        "crank": crank,
        "pedal_r": pedal("pedal_r"),
        "pedal_l": pedal("pedal_l"),
    }
    made = {name: part(name, make) for name, make in makes.items()}
    bpy.context.view_layer.update()
    for child, parent in PARENT.items():
        made[child].parent = made[parent]
        made[child].location = Vector(PIVOT[child]) - Vector(PIVOT[parent])
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", export_yup=True, export_apply=True)


def y_up(p):
    return np.array((p[0], p[2], -p[1]), float)


def mul(a, b):
    (x1, y1, z1, w1), (x2, y2, z2, w2) = a, b
    return np.array(
        (
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        )
    )


def inverse(q):
    return np.array((-q[0], -q[1], -q[2], q[3]))


def turned(q, v):
    return mul(mul(q, np.array((*v, 0.0))), inverse(q))[:3]


class Glb:
    """Just enough of a GLB to add accessors, nodes and extensions to the one Blender wrote."""

    def __init__(self, data):
        self.doc, binary = gltf.split_glb(data)
        self.bin = bytearray(binary)
        self.node = {n["name"]: i for i, n in enumerate(self.doc["nodes"])}

    def accessor(self, values, kind, bounds=False):
        a = np.asarray(values, "<f4")
        self.doc["bufferViews"].append({"buffer": 0, "byteOffset": len(self.bin), "byteLength": a.nbytes})
        self.bin.extend(a.tobytes())
        acc = {"bufferView": len(self.doc["bufferViews"]) - 1, "componentType": 5126, "count": len(a), "type": kind}
        if bounds:
            acc.update(min=[float(a.min())], max=[float(a.max())])
        self.doc["accessors"].append(acc)
        return len(self.doc["accessors"]) - 1

    def clip(self, name, times, tracks):
        at = self.accessor(times, "SCALAR", True)
        samplers, channels = [], []
        for (node, path), values in tracks.items():
            out = self.accessor(values, "VEC3" if path == "translation" else "VEC4")
            samplers.append({"input": at, "output": out, "interpolation": "LINEAR"})
            channels.append({"sampler": len(samplers) - 1, "target": {"node": self.node[node], "path": path}})
        self.doc.setdefault("animations", []).append({"name": name, "samplers": samplers, "channels": channels})

    def child(self, parent, name, **fields):
        self.doc["nodes"].append({"name": name, **fields})
        index = len(self.doc["nodes"]) - 1
        self.doc["nodes"][self.node[parent]].setdefault("children", []).append(index)
        return index

    def physics(self, index, key, value):
        self.doc["nodes"][index].setdefault("extensions", {}).setdefault(PHYSICS, {})[key] = value

    def bytes(self):
        self.doc["buffers"][0]["byteLength"] = len(self.bin)
        return gltf.join_glb(self.doc, bytes(self.bin))


def ride(glb):
    """The recording holds world poses; a glTF channel wants each relative to its parent."""
    record = json.loads((HERE / "bicycle-ride.json").read_text())
    column = {name: i for i, name in enumerate(record["parts"])}
    tracks = {}
    for name, i in column.items():
        moves, turns = [], []
        last = None
        for f in record["frames"]:
            p, q = np.array(f[i][:3]), np.array(f[i][3:])
            if name in PARENT:
                up = f[column[PARENT[name]]]
                pp, pq = np.array(up[:3]), np.array(up[3:])
                p, q = turned(inverse(pq), p - pp), mul(inverse(pq), q)
            if last is not None and np.dot(last, q) < 0:  # the short way round between two keys
                q = -q
            last = q
            moves.append(p)
            turns.append(q)
        tracks[name, "translation"] = moves
        tracks[name, "rotation"] = turns
    glb.clip("Ride", [i / record["fps"] for i in range(len(record["frames"]))], tracks)


def pedalling(glb):
    """On the spot, looping exactly: 5 turns of the crank are 12 of the wheels, and the pedals stay level."""
    steps = 200

    def spin(turns):
        angles = (2 * math.pi * turns * i / steps for i in range(steps + 1))
        return [(math.sin(a / 2), 0, 0, math.cos(a / 2)) for a in angles]

    speeds = {"crank": 5, "front_wheel": 12, "rear_wheel": 12, "pedal_r": -5, "pedal_l": -5}
    tracks = {(name, "rotation"): spin(turns) for name, turns in speeds.items()}
    glb.clip("Pedal", [i / 30 for i in range(steps + 1)], tracks)


def physics(glb):
    for name, mass in MASS.items():
        glb.physics(glb.node[name], "motion", {"mass": mass})
    for name in ("front_wheel", "rear_wheel"):
        tyre = glb.child(name, f"{name}_tyre", rotation=[0, 0, math.sqrt(0.5), math.sqrt(0.5)])
        glb.physics(tyre, "collider", {"geometry": {"shape": 0}, "physicsMaterial": 0})
    fixed = [{"linearAxes": [0, 1, 2], "min": 0, "max": 0}]
    fixed += [{"angularAxes": [axis], "min": 0, "max": 0} for axis in (1, 2)]
    steer = [*fixed, {"angularAxes": [0], "min": -0.87, "max": 0.87}]
    # A joint turns about its attachment frames' X. The fork's is turned to lie along the raked head tube.
    axis = y_up(HEAD) - y_up(NECK)
    axis /= np.linalg.norm(axis)
    quarter = np.array((*np.cross((1, 0, 0), axis), 1 + axis[0]))
    quarter /= np.linalg.norm(quarter)
    for name, parent in PARENT.items():
        turn = {"rotation": quarter.tolist()} if name == "fork" else {}
        offset = (y_up(PIVOT[name]) - y_up(PIVOT[parent])).tolist()
        a = glb.child(parent, f"{name}_on_{parent}", translation=offset, **turn)
        b = glb.child(name, f"{name}_pivot", **turn)
        glb.physics(a, "joint", {"connectedNode": b, "joint": 1 if name == "fork" else 0})
    glb.doc.setdefault("extensions", {})[SHAPES] = {
        "shapes": [{"type": "cylinder", "cylinder": {"height": 0.056, "radiusTop": 0.368, "radiusBottom": 0.368}}]
    }
    glb.doc["extensions"][PHYSICS] = {
        "physicsMaterials": [{"staticFriction": 1.1, "dynamicFriction": 1.0}],
        "physicsJoints": [{"limits": fixed}, {"limits": steer}],
    }


def tap_to_pedal(glb):
    """A behaviour graph: a tap starts the `Pedal` clip, the next stops it. A value may only come from an earlier node."""
    animation = {"type": 2, "value": ["/animations/1"]}

    def number(value):
        return {"type": 1, "value": [value]}

    def to(node):
        return {"node": node, "socket": "in"}

    def remember(value):
        configuration = {"variables": {"value": [0]}}
        return {"declaration": 5, "configuration": configuration, "values": {"0": {"type": 0, "value": [value]}}}

    start = {"animation": animation, "startTime": number(0), "endTime": {"node": 0, "socket": "value"}}
    nodes = [
        {"declaration": 6},
        # Babylon 9.40 does not fire unless a node is named; the frame holds every other part.
        {"declaration": 0, "configuration": {"nodeIndex": {"value": [glb.node["frame"]]}}, "flows": {"out": to(3)}},
        {"declaration": 1, "configuration": {"variable": {"value": [0]}}},
        {
            "declaration": 2,
            "values": {"condition": {"node": 2, "socket": "value"}},
            "flows": {"true": to(5), "false": to(4)},
        },
        {"declaration": 3, "values": {**start, "speed": number(1)}, "flows": {"out": to(6)}},
        {"declaration": 4, "values": {"animation": animation}, "flows": {"out": to(7)}},
        remember(True),
        remember(False),
    ]
    sockets = {"selectedNode": 2, "controllerIndex": 3, "selectionPoint": 4, "selectionRayOrigin": 4, "event": 2}
    on_select = {
        "op": "event/onSelect",
        "extension": SELECT,
        "outputValueSockets": {name: {"type": t} for name, t in sockets.items()},
    }
    ops = ["variable/get", "flow/branch", "animation/start", "animation/stop", "variable/set", "math/Inf"]
    graph = {
        "types": [{"signature": s} for s in ("bool", "float", "ref", "int", "float3")],
        "variables": [{"type": 0, "value": [False]}],
        "declarations": [on_select, *({"op": op} for op in ops)],
        "nodes": nodes,
    }
    glb.doc["extensions"][INTERACTIVITY] = {"graph": 0, "graphs": [graph]}


def main(out):
    with tempfile.TemporaryDirectory() as tmp:
        parts(Path(tmp) / "parts.glb")
        glb = Glb((Path(tmp) / "parts.glb").read_bytes())
    ride(glb)
    pedalling(glb)
    physics(glb)
    tap_to_pedal(glb)
    used = {*glb.doc.get("extensionsUsed", []), SHAPES, PHYSICS, INTERACTIVITY, SELECT}
    glb.doc["extensionsUsed"] = sorted(used)
    Path(out).write_bytes(glb.bytes())


if __name__ == "__main__":
    main(sys.argv[1])
