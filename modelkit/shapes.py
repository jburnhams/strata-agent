"""Solids a model is made of, as triangle meshes. Metres, Z up, centred on the origin unless said."""

import itertools
from typing import Any

import manifold3d
import numpy as np
import trimesh

Mesh = trimesh.Trimesh
Vec = tuple[float, float, float]


def hull(points: Any) -> Mesh:
    """The convex hull of the points, by manifold3d: trimesh's own needs scipy."""
    solid = manifold3d.Manifold.hull_points(np.asarray(points, dtype=np.float64)).to_mesh()
    return trimesh.Trimesh(np.asarray(solid.vert_properties)[:, :3], np.asarray(solid.tri_verts))


def box(size: Vec, bevel: float = 0.0, subdivisions: int = 2) -> Mesh:
    """A box of full extents `size`; `bevel` rounds its edges by that radius."""
    if bevel <= 0:
        return trimesh.creation.box(extents=size)
    r = min(bevel, min(size) / 2 * 0.99)
    corner = trimesh.creation.icosphere(subdivisions=subdivisions, radius=r).vertices
    half = np.array(size) / 2 - r
    signs = np.array([(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)])
    return hull(np.concatenate([corner + s * half for s in signs]))


def cylinder(radius: float, length: float, sections: int = 32) -> Mesh:
    """A cylinder along Z."""
    return trimesh.creation.cylinder(radius=radius, height=length, sections=sections)


def sphere(radius: float, subdivisions: int = 3) -> Mesh:
    return trimesh.creation.icosphere(subdivisions=subdivisions, radius=radius)


def capsule(radius: float, length: float, sections: int = 24) -> Mesh:
    """A rod along Z with round ends; `length` is between the centres of the ends."""
    m = trimesh.creation.capsule(radius=radius, height=length, count=[sections, sections])
    m.apply_translation(-m.bounds.mean(axis=0))
    return m


def torus(major: float, minor: float, major_sections: int = 48, minor_sections: int = 16) -> Mesh:
    """A ring in the XY plane."""
    return trimesh.creation.torus(
        major_radius=major, minor_radius=minor, major_sections=major_sections, minor_sections=minor_sections
    )


def lathe(profile: list[tuple[float, float]], sections: int = 48) -> Mesh:
    """(radius, z) points turned about Z. Start and end on radius 0 to close it."""
    return trimesh.creation.revolve(np.array(profile, dtype=float), sections=sections)


def extrude(outline: list[tuple[float, float]], height: float) -> Mesh:
    """A flat outline in XY, pushed up from z=0 by `height`."""
    ring = np.array(outline, dtype=float)
    x, y = ring[:, 0], ring[:, 1]
    if float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) < 0:  # clockwise would be read as a hole and give nothing
        ring = ring[::-1]
    cross = manifold3d.CrossSection([ring])
    return _from_manifold(manifold3d.Manifold.extrude(cross, height))


def tube(points: list[Vec], radius: float, sections: int = 16) -> Mesh:
    """A round rod through `points`, with round joins and ends (handles, frames, spouts)."""
    pieces: list[Mesh] = []
    for a, b in itertools.pairwise(points):
        pieces.append(trimesh.creation.cylinder(radius=radius, segment=[a, b], sections=sections))
    for p in points:
        ball = trimesh.creation.icosphere(subdivisions=2, radius=radius)
        ball.apply_translation(p)
        pieces.append(ball)
    return union(*pieces)


def _to_manifold(mesh: Mesh) -> Any:
    solid = manifold3d.Manifold(
        manifold3d.Mesh(np.array(mesh.vertices, dtype=np.float32), np.array(mesh.faces, dtype=np.uint32))
    )
    if solid.status() != manifold3d.Error.NoError:
        raise ValueError(f"not a closed solid, so it cannot be cut or joined: {solid.status()}")
    return solid


def _from_manifold(solid: Any) -> Mesh:
    m = solid.to_mesh()
    return trimesh.Trimesh(np.array(m.vert_properties)[:, :3], np.array(m.tri_verts), process=True)


def union(*meshes: Mesh) -> Mesh:
    out = _to_manifold(meshes[0])
    for m in meshes[1:]:
        out = out + _to_manifold(m)
    return _from_manifold(out)


def difference(base: Mesh, *cuts: Mesh) -> Mesh:
    out = _to_manifold(base)
    for m in cuts:
        out = out - _to_manifold(m)
    return _from_manifold(out)


def intersection(a: Mesh, b: Mesh) -> Mesh:
    return _from_manifold(_to_manifold(a) ^ _to_manifold(b))


def _ball(radius: float, segments: int) -> Any:
    return manifold3d.Manifold.sphere(radius, segments)


def _kept(solid: Any, why: str) -> Mesh:
    if solid.is_empty():
        raise ValueError(why)
    return _from_manifold(solid)


def _eased(mesh: Mesh, radius: float, segments: int) -> Mesh:
    """Shrunk by a ball and grown by it again: the outward edges take the ball's shape, the faces stay put."""
    ball = _ball(radius, segments)
    core = _to_manifold(mesh).minkowski_difference(ball)
    if core.is_empty():
        raise ValueError(f"nothing is left: every part of the shape is thinner than {2 * radius:g} m")
    return _from_manifold(core.minkowski_sum(ball))


def fillet(mesh: Mesh, radius: float) -> Mesh:
    """Every outward edge rounded. What is thinner than twice `radius` is lost, so keep it small."""
    return _eased(mesh, radius, 16)


def chamfer(mesh: Mesh, size: float) -> Mesh:
    """Every outward edge cut flat, `size` along each face. What is thinner than twice `size` is lost."""
    return _eased(mesh, size, 4)  # a ball of four segments is an octahedron


def offset(mesh: Mesh, distance: float) -> Mesh:
    """Grown by `distance` with rounded edges, or shrunk when it is negative."""
    solid = _to_manifold(mesh)
    if distance >= 0:
        return _from_manifold(solid.minkowski_sum(_ball(distance, 16)) if distance else solid)
    return _kept(solid.minkowski_difference(_ball(-distance, 16)), "nothing is left after shrinking that far")


def shell(mesh: Mesh, thickness: float) -> Mesh:
    """Hollow, with walls `thickness` thick inside the old surface; cut an opening with `difference`."""
    solid = _to_manifold(mesh)
    inside = solid.minkowski_difference(_ball(thickness, 16))
    if inside.is_empty():
        raise ValueError(f"no room inside: the shape is thinner than two walls of {thickness:g} m")
    return _from_manifold(solid - inside)


def loft(sections: list[list[Vec]]) -> Mesh:
    """A solid through flat rings of 3D points, each with the same number of points in the same order."""
    rings = np.array(sections, dtype=float)
    if rings.ndim != 3 or len(rings) < 2 or rings.shape[1] < 3:
        raise ValueError("loft takes two or more rings, each of the same three or more points")
    count, n = len(rings), rings.shape[1]
    faces: list[tuple[int, int, int]] = []
    for k in range(count - 1):
        for i in range(n):
            a, b = k * n + i, k * n + (i + 1) % n
            faces += [(a, b, b + n), (a, b + n, a + n)]
    for k, flip in ((0, True), (count - 1, False)):
        ring = rings[k] - rings[k].mean(axis=0)
        u, v = np.linalg.svd(ring)[2][:2]
        flat = np.stack([ring @ u, ring @ v], axis=1)
        x, y = flat[:, 0], flat[:, 1]
        order = np.arange(n) if float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) > 0 else np.arange(n)[::-1]
        for tri in manifold3d.triangulate([flat[order]]):
            a, b, c = (int(order[i]) for i in tri)
            # The cap runs against the sides' edges, whichever way the ring was drawn in its own plane.
            if (order[0] != 0) != flip:
                b, c = c, b
            faces.append((k * n + a, k * n + b, k * n + c))
    out = trimesh.Trimesh(rings.reshape(-1, 3), faces, process=True)
    if out.volume < 0:
        out.invert()
    return _from_manifold(_to_manifold(out))


def sweep(outline: list[tuple[float, float]], path: list[Vec]) -> Mesh:
    """A flat outline carried along `path`, mitred at each bend. The outline's x and y are across the path."""
    points = np.array(path, dtype=float)
    steps = np.diff(points, axis=0)
    steps /= np.linalg.norm(steps, axis=1)[:, None]
    first = steps[0]
    side = np.cross((0.0, 0.0, 1.0) if abs(first[2]) < 0.9 else (1.0, 0.0, 0.0), first)
    side /= np.linalg.norm(side)
    up = np.cross(first, side)
    ring = np.array([x * side + y * up for x, y in outline]) + points[0]
    rings = [ring]
    for i, along in enumerate(steps):
        end = points[i + 1]
        normal = along + steps[i + 1] if i + 1 < len(steps) else along
        ring = ring + along * (((end - ring) @ normal) / (along @ normal))[:, None]
        rings.append(ring)
    return loft(rings)  # ty: ignore[invalid-argument-type]


def place(mesh: Mesh, at: Vec = (0, 0, 0), rpy: Vec = (0, 0, 0)) -> Mesh:
    out = mesh.copy()
    out.apply_transform(trimesh.transformations.euler_matrix(*rpy, axes="sxyz"))
    out.apply_translation(at)
    return out
