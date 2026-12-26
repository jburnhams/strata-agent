"""A lighter copy of a model, for a browser that is also running its physics: each shape is simplified on its own, so
parts, joints and masses are exactly the full model's. A shape that is not a closed solid is kept as it is."""

from dataclasses import replace

import manifold3d
import numpy as np
import trimesh

from modelkit.model import Model


def lighten(model: Model, tolerance: float = 0.005) -> Model:
    """Changes `model` in place and returns it. `tolerance` is how far, in metres, a surface may move."""
    for part in model.parts.values():
        for i, visual in enumerate(part.visuals):
            mesh = visual.mesh.copy()
            mesh.merge_vertices(merge_norm=True, merge_tex=True)
            solid = manifold3d.Manifold(
                manifold3d.Mesh(np.asarray(mesh.vertices, np.float32), np.asarray(mesh.faces, np.uint32))
            )
            if solid.status() != manifold3d.Error.NoError or not solid.num_tri():
                continue
            out = solid.simplify(tolerance).to_mesh()
            light = trimesh.Trimesh(np.asarray(out.vert_properties)[:, :3], np.asarray(out.tri_verts), process=False)
            if len(light.faces):  # a shape thinner than the tolerance would vanish
                part.visuals[i] = replace(visual, mesh=light)
    return model
