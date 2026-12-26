"""Parts for building the library's own models with Blender's `bpy` (made/README.md).

One function per model, registered with `@model("name")`. Metres, Z up, the model's front faces -Y, roughly centred on
the origin; `build.py` stands it on the floor. Colours are "#rrggbb"."""

import itertools
import math

import bmesh
import bpy
from mathutils import Matrix, Vector

MODELS = {}  # (name, variant) -> function
_materials = {}


def model(name, variant=""):
    def register(fn):
        if (name, variant) in MODELS:
            raise ValueError(f"{name!r} {variant!r} is registered twice")
        MODELS[(name, variant)] = fn
        return fn

    return register


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    _materials.clear()


def _linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def mat(colour, metal=0.0, rough=0.7):
    key = (colour, metal, rough)
    if key not in _materials:
        m = bpy.data.materials.new(colour)
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        h = colour.lstrip("#")
        b.inputs["Base Color"].default_value = (*(_linear(int(h[i : i + 2], 16) / 255) for i in (0, 2, 4)), 1)
        b.inputs["Metallic"].default_value = metal
        b.inputs["Roughness"].default_value = rough
        _materials[key] = m
    return _materials[key]


def image_mat(path):
    """A material showing the PNG at `path`; give the faces UVs (see `mesh(uvs=...)`)."""
    m = bpy.data.materials.new(str(path))
    m.use_nodes = True
    t = m.node_tree.nodes.new("ShaderNodeTexImage")
    t.image = bpy.data.images.load(str(path))
    t.image.pack()
    m.node_tree.links.new(t.outputs["Color"], m.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    return m


def _add(bm, colour, name="part", metal=0.0, material=None):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(material or mat(colour, metal, 0.35 if metal else 0.7))
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def place(o, at=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1)):
    """Move/turn/scale a part (rot in degrees, XYZ). Returns it."""
    o.location = at
    o.rotation_euler = [math.radians(a) for a in rot]
    o.scale = scale
    return o


def mesh(verts, faces, colour="#888888", uvs=None, material=None, metal=0.0):
    """Any shape. `uvs`, if given, is one list of (u, v) per face."""
    bm = bmesh.new()
    vs = [bm.verts.new(v) for v in verts]
    layer = bm.loops.layers.uv.new() if uvs else None
    for i, f in enumerate(faces):
        face = bm.faces.new([vs[j] for j in f])
        if layer:
            for loop, uv in zip(face.loops, uvs[i], strict=False):
                loop[layer].uv = uv
    if uvs:  # keep the winding given: recalculating would be wrong for a flat two-sided sheet
        me = bpy.data.meshes.new("sheet")
        bm.to_mesh(me)
        bm.free()
        me.materials.append(material or mat(colour))
        o = bpy.data.objects.new("sheet", me)
        bpy.context.scene.collection.objects.link(o)
        return o
    return _add(bm, colour, material=material, metal=metal)


def box(size, at, colour, bevel=0.0, rot=(0, 0, 0), metal=0.0):
    """A box of size (x, y, z) centred at `at`; `bevel` rounds its edges."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    if bevel:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=2, affect="EDGES", profile=0.5)
    return place(_add(bm, colour, "box", metal), at, rot)


def cyl(r, h, at, colour, axis="z", r2=None, sides=16, bevel=0.0, rot=(0, 0, 0), metal=0.0):
    """A cylinder (or cone when `r2` differs; r2=0 is a point) centred at `at` along `axis`; r is the -axis end."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=sides, radius1=r, radius2=r if r2 is None else r2, depth=h)
    if bevel:
        rims = [e for e in bm.edges if len(e.link_faces) == 2 and e.calc_face_angle(0) > 1]
        bmesh.ops.bevel(bm, geom=rims, offset=bevel, segments=2, affect="EDGES", profile=0.5)
    turn = {"z": Matrix(), "x": Matrix.Rotation(math.pi / 2, 4, "Y"), "y": Matrix.Rotation(-math.pi / 2, 4, "X")}[axis]
    bmesh.ops.transform(bm, matrix=turn, verts=bm.verts)
    return place(_add(bm, colour, "cyl", metal), at, rot)


def ball(r, at, colour, scale=(1, 1, 1), sides=16, rot=(0, 0, 0), metal=0.0):
    """A sphere, or an egg/blob shape via `scale`."""
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=sides, v_segments=max(sides // 2 + 2, 6), radius=r)
    bmesh.ops.scale(bm, vec=scale, verts=bm.verts)
    return place(_add(bm, colour, "ball", metal), at, rot)


def tube(points, r, colour, sides=8, closed=False, metal=0.0):
    """A round pipe along a polyline, capped. `r` is one radius or one per point (taper)."""
    pts = [Vector(p) for p in points]
    radii = list(r) if isinstance(r, (list, tuple)) else [r] * len(pts)
    bm = bmesh.new()
    rings, side = [], None
    for i, p in enumerate(pts):
        before = pts[i - 1] if i or closed else p
        after = pts[(i + 1) % len(pts)] if i < len(pts) - 1 or closed else p
        along = ((after - p).normalized() + (p - before).normalized()).normalized()
        if side is None:
            side = along.orthogonal().normalized()
        side = (side - along * side.dot(along)).normalized()
        other = along.cross(side)
        turns = (2 * math.pi * k / sides for k in range(sides))
        rings.append([bm.verts.new(p + (side * math.cos(t) + other * math.sin(t)) * radii[i]) for t in turns])
    pairs = list(itertools.pairwise(rings)) + ([(rings[-1], rings[0])] if closed else [])
    for a, b in pairs:
        for k in range(sides):
            bm.faces.new((a[k], a[(k + 1) % sides], b[(k + 1) % sides], b[k]))
    if not closed:
        bm.faces.new(list(reversed(rings[0])))
        bm.faces.new(rings[-1])
    return _add(bm, colour, "tube", metal)


def rod(a, b, r, colour, sides=10, metal=0.0):
    return tube([a, b], r, colour, sides, metal=metal)


def arc(centre, radius, start, end, plane="xz", n=16):
    """Points along an arc (degrees) in a plane, for `tube` and `extrude`."""
    out = []
    for i in range(n + 1):
        t = math.radians(start + (end - start) * i / n)
        u, v = radius * math.cos(t), radius * math.sin(t)
        x, y, z = centre
        out.append({"xz": (x + u, y, z + v), "xy": (x + u, y + v, z), "yz": (x, y + u, z + v)}[plane])
    return out


def torus(R, r, at, colour, axis="z", sides=24, rot=(0, 0, 0), metal=0.0):
    plane = {"z": "xy", "y": "xz", "x": "yz"}[axis]
    o = tube(arc((0, 0, 0), R, 0, 360, plane, sides)[:-1], r, colour, 8, closed=True, metal=metal)
    return place(o, at, rot)


def lathe(profile, colour, at=(0, 0, 0), sides=20, rot=(0, 0, 0), metal=0.0):
    """Spin a list of (radius, z) points, bottom to top, round the Z axis: cups, vases, bottles, bells, lamps.
    A radius of 0 closes that end; for a hollow vessel go up the outside, then down the inside."""
    bm = bmesh.new()
    rings = []
    for r, z in profile:
        if r <= 1e-9:
            rings.append([bm.verts.new((0, 0, z))])
        else:
            turns = (2 * math.pi * k / sides for k in range(sides))
            rings.append([bm.verts.new((r * math.cos(t), r * math.sin(t), z)) for t in turns])
    for a, b in itertools.pairwise(rings):
        for k in range(sides):
            j = (k + 1) % sides
            if len(a) > 1 and len(b) > 1:
                bm.faces.new((a[k], a[j], b[j], b[k]))
            elif len(a) > 1:
                bm.faces.new((a[k], a[j], b[0]))
            elif len(b) > 1:
                bm.faces.new((a[0], b[j], b[k]))
    return place(_add(bm, colour, "lathe", metal), at, rot)


def extrude(outline, depth, colour, at=(0, 0, 0), plane="xz", bevel=0.0, rot=(0, 0, 0), metal=0.0):
    """A flat 2D outline [(u, v), ...] given thickness `depth`. plane "xz" faces the front (u right, v up);
    "xy" lies on the floor."""
    bm = bmesh.new()
    d = depth / 2
    to3 = (lambda u, v, w: (u, w, v)) if plane == "xz" else (lambda u, v, w: (u, v, w))
    front = [bm.verts.new(to3(u, v, -d)) for u, v in outline]
    back = [bm.verts.new(to3(u, v, d)) for u, v in outline]
    bm.faces.new(front)
    bm.faces.new(list(reversed(back)))
    for i in range(len(outline)):
        j = (i + 1) % len(outline)
        bm.faces.new((front[i], back[i], back[j], front[j]))
    if bevel:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        rims = [e for e in bm.edges if len(e.link_faces) == 2 and e.calc_face_angle(0) > 1]
        bmesh.ops.bevel(bm, geom=rims, offset=bevel, segments=2, affect="EDGES", profile=0.5)
    return place(_add(bm, colour, "extrude", metal), at, rot)


def star_outline(points, outer, inner, turn=90):
    return [
        ((outer if i % 2 == 0 else inner) * math.cos(a), (outer if i % 2 == 0 else inner) * math.sin(a))
        for i in range(points * 2)
        for a in [math.radians(turn + i * 180 / points)]
    ]


def text(s, size, depth, at, colour, rot=(90, 0, 0)):
    """Solid lettering, centred; by default it stands facing the front."""
    c = bpy.data.curves.new("t", "FONT")
    c.body, c.size, c.extrude = s, size, depth / 2
    c.align_x = c.align_y = "CENTER"
    c.resolution_u = 2
    tmp = bpy.data.objects.new("t", c)
    bpy.context.scene.collection.objects.link(tmp)
    me = bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(tmp)
    me.materials.append(mat(colour))
    o = bpy.data.objects.new("text", me)
    bpy.context.scene.collection.objects.link(o)
    return place(o, at, rot)


def mirror(o, axis="x"):
    """A copy of a part reflected through the origin plane across `axis` (the other leg, ear, wheel...)."""
    bpy.context.view_layer.update()
    me = o.data.copy()
    flip = Matrix.Scale(-1, 4, {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[axis])
    me.transform(flip @ o.matrix_world)
    me.flip_normals()
    new = bpy.data.objects.new(o.name, me)
    bpy.context.scene.collection.objects.link(new)
    return new
