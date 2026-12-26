"""A USD Physics asset (as USDCraft's datasets publish them) as a kit model: each rigid body a part, its visual meshes in
their places, its joints kept. Textured assets are refused: the kit has plain materials only."""

import math
from pathlib import Path

import numpy as np
import trimesh
from pxr import Usd, UsdGeom, UsdPhysics, UsdShade

from modelkit.model import Material, Model

_JOINTS = (UsdPhysics.RevoluteJoint, UsdPhysics.PrismaticJoint, UsdPhysics.FixedJoint)


def _srgb(c: float) -> float:
    c = min(max(c, 0.0), 1.0)
    return round(c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055, 4)


def _material(prim: Usd.Prim) -> Material:
    bound = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()[0]
    values: dict[str, object] = {}
    for child in Usd.PrimRange(bound.GetPrim()) if bound else []:
        if child.IsA(UsdShade.Shader):
            shader = UsdShade.Shader(child)
            if shader.GetIdAttr().Get() == "UsdUVTexture":
                raise ValueError("it is textured")
            values |= {i.GetBaseName(): i.Get() for i in shader.GetInputs() if i.Get() is not None}
    rgb = tuple(_srgb(float(c)) for c in values.get("diffuseColor", (0.5, 0.5, 0.5)))  # USD holds linear colour
    rough = round(float(values.get("roughness", 0.6)), 3)
    metal = round(float(values.get("metallic", 0.0)), 3)
    alpha = round(float(values.get("opacity", 1.0)), 3)
    return Material(bound.GetPrim().GetName() if bound else "plain", rgb, rough, metal, alpha)  # type: ignore[arg-type]


def _mesh(prim: Usd.Prim, cache: UsdGeom.XformCache) -> trimesh.Trimesh:
    mesh = UsdGeom.Mesh(prim)
    points = np.array(mesh.GetPointsAttr().Get(), dtype=float)
    counts = mesh.GetFaceVertexCountsAttr().Get()
    indices = list(mesh.GetFaceVertexIndicesAttr().Get())
    faces, at = [], 0
    for n in counts:
        faces += [(indices[at], indices[at + k], indices[at + k + 1]) for k in range(1, n - 1)]
        at += n
    matrix = np.array(cache.GetLocalToWorldTransform(prim))  # row vectors
    if mesh.GetOrientationAttr().Get() == UsdGeom.Tokens.leftHanded or np.linalg.det(matrix[:3, :3]) < 0:
        faces = [f[::-1] for f in faces]
    out = trimesh.Trimesh(points @ matrix[:3, :3] + matrix[3, :3], faces, process=False)
    out.merge_vertices()
    return out


def read(path: Path, name: str) -> Model:
    stage = Usd.Stage.Open(str(path))
    if UsdGeom.GetStageUpAxis(stage) != UsdGeom.Tokens.z or abs(UsdGeom.GetStageMetersPerUnit(stage) - 1) > 1e-6:
        raise ValueError("it is not Z up in metres")
    cache = UsdGeom.XformCache()
    model = Model(name)
    part_of: dict[str, str] = {}
    for prim in Usd.PrimRange(stage.GetDefaultPrim()):
        if not prim.HasAPI(UsdPhysics.RigidBodyAPI):
            continue
        mass = UsdPhysics.MassAPI(prim).GetMassAttr().Get() or 0.0
        part = model.part(prim.GetName(), round(float(mass), 4))
        part_of[str(prim.GetPath())] = part.name
        for child in Usd.PrimRange(prim, Usd.TraverseInstanceProxies()):
            if not child.IsA(UsdGeom.Mesh):
                continue
            image = UsdGeom.Imageable(child)
            if image.ComputePurpose() == UsdGeom.Tokens.guide or image.ComputeVisibility() == "invisible":
                continue
            part.add(_mesh(child, cache), _material(child), name=f"{part.name}-{len(part.visuals) + 1}")
        if not part.visuals:
            raise ValueError(f"{part.name} has nothing to see")
    for prim in stage.Traverse():
        kind = next((k for k in _JOINTS if prim.IsA(k)), None)
        if kind is None:
            continue
        joint = kind(prim)
        if joint.GetExcludeFromArticulationAttr().Get():
            continue  # a loop-closing joint: a tree of nodes cannot hold it
        ends = [joint.GetBody0Rel().GetTargets(), joint.GetBody1Rel().GetTargets()]
        if not all(ends) or any(str(e[0]) not in part_of for e in ends):
            continue  # to the world
        parent, child = (part_of[str(e[0])] for e in ends)
        body = stage.GetPrimAtPath(ends[0][0])
        matrix = cache.GetLocalToWorldTransform(body)
        origin = matrix.Transform(joint.GetLocalPos0Attr().Get())
        axis, lower, upper, what = (0.0, 0.0, 1.0), 0.0, 0.0, "fixed"
        if kind is not UsdPhysics.FixedJoint:
            unit = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}[joint.GetAxisAttr().Get()]
            turn = joint.GetLocalRot0Attr().Get()
            direction = matrix.TransformDir(type(origin)(turn.Transform(type(turn.GetImaginary())(*unit))))
            axis = tuple(float(v) for v in direction)
            low, high = joint.GetLowerLimitAttr().Get(), joint.GetUpperLimitAttr().Get()
            turns = kind is UsdPhysics.RevoluteJoint
            if turns and (low is None or high is None or not math.isfinite(low) or not math.isfinite(high)):
                what = "spin"
            else:
                scale = math.pi / 180 if turns else 1.0  # USD angles are degrees
                what, lower, upper = ("hinge" if turns else "slide"), min(low * scale, 0.0), max(high * scale, 0.0)
                if lower == upper:
                    what = "fixed"
        model.joint(prim.GetName(), what, parent, child, origin=tuple(origin), axis=axis, lower=lower, upper=upper)
    low_z = min(float(p.mesh.bounds[0][2]) for p in model.parts.values())
    both = np.array([p.mesh.bounds for p in model.parts.values()])
    centre = (both[:, 0].min(axis=0) + both[:, 1].max(axis=0)) / 2
    shift = np.array([-centre[0], -centre[1], -low_z])
    for p in model.parts.values():
        for v in p.visuals:
            v.mesh.apply_translation(shift)
    for n, j in model.joints.items():
        model.joints[n] = type(j)(
            j.name, j.kind, j.parent, j.child, tuple(np.array(j.origin) + shift), j.axis, j.lower, j.upper
        )
    return model
