"""A model as one GLB: a node for each part, nested as the joints hang them, with the draft glTF physics extensions
(KHR_physics_rigid_bodies) for mass, convex hull colliders and joints, and a `move` clip that works each
joint through its range so a viewer can show what moves."""

from typing import Any

import numpy as np
import trimesh
from strata_python.model3d import gltf

from modelkit.model import Joint, Material, Model

PHYSICS = "KHR_physics_rigid_bodies"
SURFACE = {"staticFriction": 0.6, "dynamicFriction": 0.5, "restitution": 0.2}
CREASE = np.radians(35)  # smoother than this is one surface, sharper is an edge


def _up(v: Any) -> list[float]:
    """Z up (the kit) to Y up (glTF)."""
    x, y, z = (float(a) for a in v)
    return [round(x, 6), round(z, 6), round(-y, 6)]


_SMOOTH: dict[int, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}


def _all_up(v: np.ndarray) -> np.ndarray:
    """`_up` for many points at once."""
    return (np.round(np.asarray(v, dtype=np.float64)[:, [0, 2, 1]], 6) * (1, 1, -1)).astype(np.float32)


def _surface(mesh: trimesh.Trimesh) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The mesh's points, normals and faces with its creases kept sharp. Every view and copy of a model is written
    from the same shapes, so each is worked out once."""
    key = hash(mesh)
    found = _SMOOTH.get(key)
    if found is None:
        smooth = trimesh.graph.smooth_shade(mesh, angle=CREASE)
        # Each corner's face normal, weighted by the corner's angle: trimesh wants scipy for this and logs without it.
        normals = np.zeros_like(smooth.vertices)
        weighted = smooth.face_normals[:, None, :] * smooth.face_angles[:, :, None]
        np.add.at(normals, smooth.faces.reshape(-1), weighted.reshape(-1, 3))
        normals /= np.maximum(np.linalg.norm(normals, axis=1), 1e-12)[:, None]
        faces = np.array(smooth.faces, dtype=np.uint32).reshape(-1)
        found = _SMOOTH[key] = (np.array(smooth.vertices), normals, faces)
    return found


def _linear(c: float) -> float:
    return round(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4, 5)


class _Buffer:
    def __init__(self) -> None:
        self.data = bytearray()
        self.views: list[dict[str, Any]] = []
        self.accessors: list[dict[str, Any]] = []

    def add(self, array: np.ndarray, kind: str, component: int, *, bounds: bool = False) -> int:
        while len(self.data) % 4:
            self.data.append(0)
        raw = array.tobytes()
        self.views.append({"buffer": 0, "byteOffset": len(self.data), "byteLength": len(raw)})
        self.data += raw
        a: dict[str, Any] = {
            "bufferView": len(self.views) - 1,
            "componentType": component,
            "count": len(array),
            "type": kind,
        }
        if bounds:
            a["min"] = np.atleast_2d(array.T).min(axis=1).tolist()
            a["max"] = np.atleast_2d(array.T).max(axis=1).tolist()
        self.accessors.append(a)
        return len(self.accessors) - 1


def _quaternion_to(axis: list[float]) -> list[float]:
    """The turn that takes +X onto `axis`: KHR joints are limited about their frame's own axes."""
    m = trimesh.geometry.align_vectors([1, 0, 0], axis)
    w, x, y, z = trimesh.transformations.quaternion_from_matrix(m)
    return [round(float(v), 6) for v in (x, y, z, w)]


def _limits(j: Joint) -> list[dict[str, Any]]:
    lock = {"min": 0.0, "max": 0.0}
    if j.kind == "slide":
        return [
            {"linearAxes": [0], "min": j.lower, "max": j.upper},
            {"linearAxes": [1, 2], **lock},
            {"angularAxes": [0, 1, 2], **lock},
        ]
    out: list[dict[str, Any]] = [{"linearAxes": [0, 1, 2], **lock}]
    if j.kind == "fixed":
        return [*out, {"angularAxes": [0, 1, 2], **lock}]
    out.append({"angularAxes": [1, 2], **lock})
    if j.kind == "hinge":
        out.append({"angularAxes": [0], "min": round(j.lower, 6), "max": round(j.upper, 6)})
    return out


def _clip(
    buffer: _Buffer, model: Model, node_of: dict[str, int], origins: dict[str, list[float]]
) -> dict[str, Any] | None:
    moving = [j for j in model.joints.values() if j.kind != "fixed"]
    if not moving:
        return None
    steps = 24
    times = buffer.add(np.linspace(0, 3, steps + 1, dtype=np.float32), "SCALAR", 5126, bounds=True)
    channels: list[dict[str, Any]] = []
    samplers: list[dict[str, Any]] = []
    for j in moving:
        swing = (1 - np.cos(np.linspace(0, 2 * np.pi, steps + 1))) / 2  # there and back
        q = (
            np.linspace(0, 2 * np.pi, steps + 1)
            if j.kind == "spin"
            else swing * (j.upper if j.upper > -j.lower else j.lower)
        )
        axis = np.array(_up(j.axis))
        if j.kind == "slide":
            rest = np.array(origins[j.child]) - np.array(origins[j.parent])
            values = (rest + axis * q[:, None]).astype(np.float32)
            out, path = buffer.add(values, "VEC3", 5126), "translation"
        else:
            values = np.concatenate([axis * np.sin(q / 2)[:, None], np.cos(q / 2)[:, None]], axis=1).astype(np.float32)
            out, path = buffer.add(values, "VEC4", 5126), "rotation"
        samplers.append({"input": times, "output": out, "interpolation": "LINEAR"})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": node_of[j.child], "path": path}})
    return {"name": "move", "channels": channels, "samplers": samplers}


def export(model: Model) -> bytes:
    buffer = _Buffer()
    materials: list[dict[str, Any]] = []
    index_of: dict[Material, int] = {}
    meshes: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = []
    node_of: dict[str, int] = {}
    # A part's node sits at its joint, so turning the node turns the part where it should.
    origins = {n: _up(j.origin) if (j := model.joint_of(n)) else [0.0, 0.0, 0.0] for n in model.parts}

    def material(m: Material) -> int:
        if m not in index_of:
            entry: dict[str, Any] = {
                "name": m.name,
                "pbrMetallicRoughness": {
                    "baseColorFactor": [*(_linear(c) for c in m.rgb), m.alpha],
                    "metallicFactor": m.metallic,
                    "roughnessFactor": m.roughness,
                },
            }
            if m.alpha < 1:
                entry["alphaMode"] = "BLEND"
            index_of[m] = len(materials)
            materials.append(entry)
        return index_of[m]

    for name, part in model.parts.items():
        origin = np.array(origins[name])
        children: list[int] = []
        for v in part.visuals:
            vertices, facing, faces = _surface(v.mesh)
            points = (_all_up(vertices) - origin).astype(np.float32)
            normals = _all_up(facing)
            primitive = {
                "attributes": {
                    "POSITION": buffer.add(points, "VEC3", 5126, bounds=True),
                    "NORMAL": buffer.add(normals, "VEC3", 5126),
                },
                "indices": buffer.add(faces, "SCALAR", 5125),
                "material": material(v.material),
            }
            meshes.append({"name": v.name, "primitives": [primitive]})
            # Each shape is its own node and collides as its convex hull, so a wheel rolls.
            geometry = {"node": len(nodes), "convexHull": True}
            nodes.append(
                {
                    "name": v.name if v.name != name else f"{v.name}-shape",
                    "mesh": len(meshes) - 1,
                    "extensions": {PHYSICS: {"collider": {"geometry": geometry, "physicsMaterial": 0}}},
                }
            )
            children.append(len(nodes) - 1)
        node: dict[str, Any] = {"name": name, "children": children}
        if part.mass:
            node["extensions"] = {PHYSICS: {"motion": {"mass": part.mass}}}
        node_of[name] = len(nodes)
        nodes.append(node)

    roots: list[int] = []
    for name in model.parts:
        parent = model.parent_of(name)
        node = nodes[node_of[name]]
        offset = [round(a - b, 6) for a, b in zip(origins[name], origins[parent] if parent else [0, 0, 0], strict=True)]
        if any(offset):
            node["translation"] = offset
        if parent:
            nodes[node_of[parent]]["children"].append(node_of[name])
        else:
            roots.append(node_of[name])

    joints: list[dict[str, Any]] = []
    for j in model.joints.values():
        turn = _quaternion_to(_up(j.axis))
        at_child = len(nodes)
        nodes.append({"name": f"{j.name}-child", "rotation": turn})
        nodes[node_of[j.child]]["children"].append(at_child)
        offset = [round(a - b, 6) for a, b in zip(_up(j.origin), origins[j.parent], strict=True)]
        joints.append({"limits": _limits(j)})
        nodes.append(
            {
                "name": j.name,
                "translation": offset,
                "rotation": turn,
                "extensions": {PHYSICS: {"joint": {"connectedNode": at_child, "joint": len(joints) - 1}}},
            }
        )
        nodes[node_of[j.parent]]["children"].append(len(nodes) - 1)

    physics: dict[str, Any] = {"physicsMaterials": [SURFACE]}
    if joints:
        physics["physicsJoints"] = joints
    doc: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "strata-agent modelkit"},
        "scene": 0,
        "scenes": [{"nodes": roots, **({"extras": {"strata": model.extras}} if model.extras else {})}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "extensionsUsed": [PHYSICS],
        "extensions": {PHYSICS: physics},
    }
    clip = _clip(buffer, model, node_of, origins)
    if clip:
        doc["animations"] = [clip]
    doc["buffers"] = [{"byteLength": len(buffer.data)}]
    doc["bufferViews"], doc["accessors"] = buffer.views, buffer.accessors
    return gltf.join_glb(doc, bytes(buffer.data))
