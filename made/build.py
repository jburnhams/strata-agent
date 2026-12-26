"""Builds the models in made/models/ into GLB files, checks them and draws a contact sheet.

    python made/build.py [MODULE ...] --out build/ [--sheet sheet.png] [--only NAME]

Needs Python 3.13 with bpy, numpy, pillow and strata-python[model3d] (made/README.md)."""

import argparse
import importlib
import json
import re
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "models"), str(HERE.parent / "src")]

import bpy  # noqa: E402
import kit  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Vector  # noqa: E402
from mathutils.bvhtree import BVHTree  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from strata_python.model3d import gltf  # noqa: E402

from strata_python.model3d import still as thumbs  # noqa: E402

TRIANGLES = 12000


def slug(name, variant=""):
    s = re.sub(r"[^a-z0-9]+", "-", f"{name} {variant}".lower().replace("’", "")).strip("-")
    return s


def loose(objects, tol):
    """How many separate clumps the parts make; parts touch when surfaces cross, come within `tol`, or one encloses
    the other's box."""
    shapes = []
    for o in objects:
        pts = [o.matrix_world @ v.co for v in o.data.vertices]
        tree = BVHTree.FromPolygons(pts, [list(p.vertices) for p in o.data.polygons])
        lo = Vector(min(p[i] for p in pts) for i in range(3))
        hi = Vector(max(p[i] for p in pts) for i in range(3))
        shapes.append((pts, tree, lo, hi))
    group = list(range(len(shapes)))

    def find(i):
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    for i, (pa, ta, la, ha) in enumerate(shapes):
        for j, (pb, tb, lb, hb) in enumerate(shapes[:i]):
            if find(i) == find(j) or any(la[k] > hb[k] + tol or lb[k] > ha[k] + tol for k in range(3)):
                continue
            inside = all(la[k] >= lb[k] and ha[k] <= hb[k] for k in range(3)) or all(
                lb[k] >= la[k] and hb[k] <= ha[k] for k in range(3)
            )
            if (
                inside
                or ta.overlap(tb)
                or any(tb.find_nearest(p, tol)[0] is not None for p in pa)
                or any(ta.find_nearest(p, tol)[0] is not None for p in pb)
            ):
                group[find(i)] = find(j)
    return len({find(i) for i in range(len(shapes))})


def build(fn, path):
    kit.reset()
    fn()
    bpy.context.view_layer.update()
    objects = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.data.polygons]
    for o in objects:  # bake placement in
        o.data.transform(o.matrix_world)
        o.matrix_world.identity()
    pts = [v.co for o in objects for v in o.data.vertices]
    lo = Vector(min(p[i] for p in pts) for i in range(3))
    hi = Vector(max(p[i] for p in pts) for i in range(3))
    move = Vector((-(lo.x + hi.x) / 2, -(lo.y + hi.y) / 2, -lo.z))
    for o in objects:
        o.data.transform(kit.Matrix.Translation(move))
    bpy.context.view_layer.update()
    clumps = loose(objects, (hi - lo).length * 0.006)
    bpy.ops.object.select_all(action="DESELECT")
    for o in objects:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    if len(objects) > 1:
        bpy.ops.object.join()
    layers = bpy.context.view_layer.objects.active.data.uv_layers
    if layers:  # joined onto a part with none, the textured sheets' layer is not the drawn one until said
        layers.active = layers[0]
        layers[0].active_render = True
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", export_yup=True, export_apply=True)
    path.write_bytes(settled(path.read_bytes()))
    glb = gltf.Glb(path.read_bytes())
    return {"triangles": glb.triangles, "size": [round(v, 3) for v in (hi - lo)], "clumps": clumps}


def settled(data):
    """The GLB with each part's triangles in one order. Blender's bevel hands the same triangles back in a different
    order from run to run, and the library takes new bytes for a new model."""
    doc, binary = gltf.split_glb(data)
    out = bytearray(binary)
    for index in {p["indices"] for m in doc["meshes"] for p in m["primitives"] if "indices" in p}:
        a = doc["accessors"][index]
        view = doc["bufferViews"][a["bufferView"]]
        start = view.get("byteOffset", 0) + a.get("byteOffset", 0)
        kind = np.dtype(gltf.COMPONENTS[a["componentType"]])
        faces = np.frombuffer(binary, kind, a["count"], start).reshape(-1, 3)
        turn = (faces.argmin(axis=1)[:, None] + np.arange(3)) % 3  # smallest corner first, the winding kept
        faces = np.take_along_axis(faces, turn, axis=1)
        ordered = faces[np.lexsort(faces.T[::-1])].tobytes()
        out[start : start + len(ordered)] = ordered
    return gltf.join_glb(doc, bytes(out))


def still(path, yaw, pitch):
    thumbs.YAW, thumbs.PITCH = yaw, pitch
    import io

    return Image.open(io.BytesIO(thumbs.draw(gltf.Glb(path.read_bytes()), 240))).convert("RGBA")


def sheet(done, out, columns=3):
    """Each model from the library's own view and from the other side and higher."""
    cell_w, cell_h = 488, 262
    rows = (len(done) + columns - 1) // columns
    page = Image.new("RGBA", (cell_w * columns, cell_h * max(rows, 1)), (224, 226, 228, 255))
    pen = ImageDraw.Draw(page)
    for i, (label, path) in enumerate(done):
        x, y = (i % columns) * cell_w, (i // columns) * cell_h
        page.alpha_composite(still(path, 150.0, -20.0), (x, y))
        page.alpha_composite(still(path, 240.0, -35.0), (x + 240, y))
        pen.text((x + 8, y + 244), label, fill=(0, 0, 0, 255))
        pen.rectangle((x, y, x + cell_w - 1, y + cell_h - 1), outline=(150, 150, 150, 255))
    page.save(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("modules", nargs="*")
    ap.add_argument("--out", type=Path, default=Path("build"))
    ap.add_argument("--sheet", type=Path)
    ap.add_argument("--only", action="append", default=[])
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    failed = 0
    for module in args.modules or sorted(p.stem for p in (HERE / "models").glob("*.py")):
        importlib.import_module(Path(module).stem)
    done, report = [], {}
    for (name, variant), fn in kit.MODELS.items():
        if args.only and name not in args.only:
            continue
        path = args.out / f"{slug(name, variant)}.glb"
        try:
            facts = build(fn, path)
        except Exception:
            traceback.print_exc()
            print(f"FAILED {name} {variant}")
            failed += 1
            continue
        warn = ""
        if facts["clumps"] > 1:
            warn += f"  WARNING {facts['clumps']} separate clumps"
        if facts["triangles"] > TRIANGLES:
            warn += "  WARNING too many triangles"
        print(f"{name} {variant}: {facts['triangles']} tris, size {facts['size']}{warn}")
        report[path.stem] = {"name": name, "variant": variant, **facts}
        done.append((f"{name} {variant}", path))
    # Only a whole build with nothing failed is "all": manifest.py lists the pack from that one.
    whole = not (args.modules or args.only or failed)
    name = "all" if whole else "-".join(Path(m).stem for m in args.modules) or "part"
    (args.out / f"report-{name}.json"[:200]).write_text(json.dumps(report, indent=1))
    if args.sheet:
        sheet(done, args.sheet)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
