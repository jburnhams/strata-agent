"""What a model is held to: checks every model gets, and the ones its author writes from how the thing is used."""

from collections.abc import Iterator
from contextlib import contextmanager
from itertools import combinations

import numpy as np
import trimesh
from trimesh.collision import CollisionManager, mesh_to_BVH, mesh_to_convex
from trimesh.constants import tol

from modelkit.model import Model


def _convex(mesh: trimesh.Trimesh) -> bool:
    """`mesh.is_convex`, counting its bodies with networkx: trimesh asks scipy first, and eryx has none."""
    if not mesh.is_watertight:
        return False
    bodies = trimesh.graph.connected_components(
        mesh.face_adjacency, nodes=np.arange(len(mesh.faces)), engine="networkx"
    )
    flat = (mesh.area_faces > tol.zero)[mesh.face_adjacency].all(axis=1)
    return len(bodies) == 1 and bool(
        flat.any() and mesh.face_adjacency_projections[flat].max() < tol.planar * mesh.scale
    )


_SOLIDS: dict[int, object] = {}


class _Meshes(CollisionManager):
    def _get_fcl_obj(self, mesh: trimesh.Trimesh) -> object:
        # The checks ask about the same shape hundreds of times, and building its tree costs far more than the question.
        key = hash(mesh)  # of its vertices and faces
        found = _SOLIDS.get(key)
        if found is None:
            found = _SOLIDS[key] = mesh_to_convex(mesh) if _convex(mesh) else mesh_to_BVH(mesh)
        return found


TOUCH = 0.002  # closer than this is touching
DEEP = 0.004  # further into each other than this is a collision
TRIANGLES = 40_000


class Tests:
    __test__ = False  # not a pytest class

    def __init__(self, model: Model) -> None:
        self.model = model
        self.current: dict[str, float] = {}
        self.results: list[tuple[str, bool, str]] = []
        self.allowed: set[frozenset[str]] = set()
        self.loose: set[str] = set()

    def check(self, name: str, ok: bool, details: str = "") -> bool:
        self.results.append((name, bool(ok), details))
        return bool(ok)

    def allow_overlap(self, a: str, b: str, reason: str) -> None:
        if not reason.strip():
            raise ValueError("say why the overlap is meant")
        self.allowed.add(frozenset((a, b)))

    def allow_loose(self, part: str, reason: str) -> None:
        """A part that rests on or beside the rest without a joint (a lid lying on a pot)."""
        if not reason.strip():
            raise ValueError("say why the part is loose")
        self.loose.add(part)

    @contextmanager
    def pose(self, **joints: float) -> Iterator[None]:
        unknown = set(joints) - set(self.model.joints)
        if unknown:
            raise ValueError(f"no joint called {', '.join(sorted(unknown))}")
        before = dict(self.current)
        self.current.update(joints)
        try:
            yield
        finally:
            self.current = before

    def bounds(self, part: str) -> tuple[tuple[float, ...], tuple[float, ...]]:
        low, high = self.model.posed(part, self.current).bounds
        return tuple(float(v) for v in low), tuple(float(v) for v in high)

    def distance(self, a: str, b: str) -> float:
        """The space between two parts; 0 when they touch or cross."""
        one, other = _Meshes(), _Meshes()
        one.add_object(a, self.model.posed(a, self.current))
        other.add_object(b, self.model.posed(b, self.current))
        if one.in_collision_other(other):
            return 0.0
        return float(max(one.min_distance_other(other), 0.0))


def _depth(a: trimesh.Trimesh, b: trimesh.Trimesh) -> float:
    one = _Meshes()
    one.add_object("a", a)
    hit, contacts = one.in_collision_single(b, return_data=True)
    return max((float(c.depth) for c in contacts), default=0.0) if hit else 0.0


def _touching(a: trimesh.Trimesh, b: trimesh.Trimesh) -> bool:
    if np.any(a.bounds[0] > b.bounds[1] + TOUCH) or np.any(b.bounds[0] > a.bounds[1] + TOUCH):
        return False
    one, other = _Meshes(), _Meshes()
    one.add_object("a", a)
    other.add_object("b", b)
    if one.in_collision_other(other) or one.min_distance_other(other) <= TOUCH:
        return True
    # One wholly inside the other has no surfaces that meet.
    return bool(np.all(a.bounds[0] >= b.bounds[0]) and np.all(a.bounds[1] <= b.bounds[1])) or bool(
        np.all(b.bounds[0] >= a.bounds[0]) and np.all(b.bounds[1] <= a.bounds[1])
    )


def clumps(meshes: list[trimesh.Trimesh]) -> list[set[int]]:
    """The indices of the meshes that hang together."""
    groups = [{i} for i in range(len(meshes))]
    for i, j in combinations(range(len(meshes)), 2):
        a = next(g for g in groups if i in g)
        if j not in a and _touching(meshes[i], meshes[j]):
            b = next(g for g in groups if j in g)
            a |= b
            groups.remove(b)
    return groups


def poses(model: Model) -> list[dict[str, float]]:
    """Rest, then each moving joint on its own at its ends and between."""
    out: list[dict[str, float]] = [{}]
    for j in model.joints.values():
        if j.kind in ("hinge", "slide"):
            out += [{j.name: q} for q in (j.lower, j.lower / 2, j.upper / 2, j.upper) if q]
        elif j.kind == "spin":
            out += [{j.name: q} for q in (np.pi / 4, np.pi / 2, np.pi)]
    return out


def built_in(t: Tests) -> list[str]:
    """What is wrong with any model, whatever it is."""
    model = t.model
    problems: list[str] = []
    empty = [p.name for p in model.parts.values() if not p.visuals]
    if not model.parts or empty:
        return [f"parts with no shapes: {', '.join(empty)}" if empty else "the model has no parts"]
    for part in model.parts.values():
        groups = clumps([v.mesh for v in part.visuals])
        if len(groups) > 1:
            named = " / ".join(", ".join(sorted(part.visuals[i].name for i in g)) for g in groups)
            problems.append(f"part {part.name} is in {len(groups)} pieces that do not touch: {named}")
    names = list(model.parts)
    whole = [model.parts[n].mesh for n in names]
    groups = clumps(whole)
    main = max(groups, key=len)
    held = {j.child for j in model.joints.values()} | {j.parent for j in model.joints.values()}
    adrift = [names[i] for g in groups if g is not main for i in g if names[i] not in t.loose and names[i] not in held]
    if adrift:
        problems.append(f"floating, touching nothing and on no joint: {', '.join(sorted(adrift))}")
    for j in model.joints.values():
        if not _touching(model.parts[j.parent].mesh, model.parts[j.child].mesh):
            problems.append(f"joint {j.name}: {j.child} does not touch {j.parent}, so nothing holds it")
    jointed = {frozenset((j.parent, j.child)) for j in model.joints.values()}
    seen: set[frozenset[str]] = set()
    for pose in poses(model):
        meshes = {n: model.posed(n, pose) for n in names}
        for a, b in combinations(names, 2):
            pair = frozenset((a, b))
            if pair in seen or pair in t.allowed or (pair in jointed and not pose):
                continue
            # Jointed parts may sit in each other at the pivot, so they are held only to what they did at rest.
            extra = _depth(model.posed(a, {}), model.posed(b, {})) if pair in jointed else 0.0
            depth = _depth(meshes[a], meshes[b])
            if depth > max(DEEP, extra + DEEP):
                seen.add(pair)
                at = ", ".join(f"{k}={v:.2f}" for k, v in pose.items()) or "rest"
                problems.append(f"{a} and {b} run {depth * 1000:.0f} mm into each other at {at}")
    low = min(float(m.bounds[0][2]) for m in whole)
    if abs(low) > TOUCH:
        problems.append(f"the lowest point is at z={low:.3f}; stand the model on z=0")
    triangles = sum(len(m.faces) for m in whole)
    if triangles > TRIANGLES:
        problems.append(f"{triangles} triangles, over the {TRIANGLES} budget")
    return problems
