"""The model kit: what it refuses, what it finds wrong, and what goes into the GLB."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from strata_python import colours
from strata_python.model3d import gltf

from modelkit import (
    Material,
    Model,
    box,
    capsule,
    chamfer,
    cylinder,
    difference,
    extrude,
    fillet,
    hull,
    intersection,
    lathe,
    loft,
    offset,
    shell,
    sphere,
    sweep,
    torus,
    tube,
    union,
)
from modelkit.__main__ import run
from modelkit.glb import export
from modelkit.lite import lighten
from modelkit.look import View, picture, sheet
from modelkit.testing import Tests, built_in, clumps

WOOD = Material("wood", (0.6, 0.4, 0.2))
CHEST = """
from modelkit import Material, Model, box
WOOD = Material("wood", (0.6, 0.4, 0.2))
def build():
    m = Model("chest")
    m.part("base", mass=4).add(box((0.6, 0.4, 0.3), bevel=0.01), WOOD, at=(0, 0, 0.15))
    m.part("lid", mass=1).add(box((0.6, 0.4, 0.05)), WOOD, at=(0, 0, 0.325))
    m.joint("hinge", "hinge", "base", "lid", origin=(0, 0.2, 0.3), axis=(-1, 0, 0), lower=0, upper=1.6)
    return m
def tests(t):
    shut = t.bounds("lid")
    with t.pose(hinge=1.2):
        t.check("the lid lifts", t.bounds("lid")[1][2] > shut[1][2] + 0.1)
"""


def two_parts(gap: float = 0.0) -> Model:
    m = Model("thing")
    m.part("base", mass=1).add(box((1, 1, 1)), WOOD, at=(0, 0, 0.5))
    m.part("top", mass=1).add(box((1, 1, 1)), WOOD, at=(0, 0, 1.5 + gap))
    return m


def test_a_model_is_built_checked_and_written(tmp_path: Path):
    source = tmp_path / "model.py"
    source.write_text(CHEST, "utf-8")
    report = run(source, tmp_path / "out")
    assert report["ok"], report
    assert (tmp_path / "out" / "lite.glb").is_file()
    assert report["facts"]["mass_kg"] == 5
    data = (tmp_path / "out" / "model.glb").read_bytes()
    doc, _ = gltf.split_glb(data)
    joint = doc["extensions"]["KHR_physics_rigid_bodies"]["physicsJoints"][0]
    assert {"angularAxes": [0], "min": 0, "max": 1.6} in joint["limits"]
    assert doc["animations"][0]["name"] == "move"
    size = gltf.Glb(data).size
    assert size == pytest.approx((0.6, 0.35, 0.4), abs=1e-4)


def test_the_command_exits_1_when_something_is_wrong(tmp_path: Path):
    source = tmp_path / "model.py"
    source.write_text("def build():\n    raise RuntimeError('no')\n", "utf-8")
    done = subprocess.run(
        [sys.executable, "-m", "modelkit", str(source), "--out", str(tmp_path / "o")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert "RuntimeError: no" in json.loads(done.stdout)["problems"][0]


def test_floating_and_colliding_parts_are_found():
    assert any("floating" in p for p in built_in(Tests(two_parts(gap=0.5))))
    assert any("run" in p for p in built_in(Tests(two_parts(gap=-0.5))))
    assert built_in(Tests(two_parts())) == []
    allowed = Tests(two_parts(gap=-0.5))
    allowed.allow_overlap("base", "top", "a plug in a socket")
    assert built_in(allowed) == []


def test_a_part_in_pieces_and_a_model_off_the_floor_are_found():
    m = Model("thing")
    m.part("base", mass=1).add(box((1, 1, 1)), WOOD, at=(0, 0, 2)).add(box((1, 1, 1)), WOOD, at=(5, 0, 2))
    problems = " ".join(built_in(Tests(m)))
    assert "2 pieces" in problems
    assert "stand the model on z=0" in problems
    assert built_in(Tests(Model("nothing"))) == ["the model has no parts"]


def test_joints_are_a_tree_with_sound_limits():
    m = two_parts()
    with pytest.raises(ValueError, match="lower <= 0"):
        m.joint("j", "hinge", "base", "top", lower=1, upper=2)
    with pytest.raises(ValueError, match="no part"):
        m.joint("j", "spin", "base", "lid")
    m.joint("j", "slide", "base", "top", origin=(0, 0, 1), axis=(0, 0, 2), lower=0, upper=1)
    with pytest.raises(ValueError, match="already hangs"):
        m.joint("k", "spin", "base", "top")
    with pytest.raises(ValueError, match="loop"):
        m.joint("k", "spin", "top", "base")
    t = Tests(m)
    with t.pose(j=0.5):
        assert t.bounds("top")[0][2] == pytest.approx(1.5)
        assert t.distance("base", "top") == pytest.approx(0.5, abs=1e-6)
    doc, _ = gltf.split_glb(export(m))
    assert doc["animations"][0]["channels"][0]["target"]["path"] == "translation"


def test_every_shape_is_a_mesh():
    cup = difference(cylinder(0.05, 0.1), cylinder(0.04, 0.1))
    meshes = [
        sphere(0.1),
        capsule(0.02, 0.1),
        torus(0.1, 0.02),
        tube([(0, 0, 0), (0, 0, 0.1), (0.1, 0, 0.1)], 0.01),
        lathe([(0, 0), (0.1, 0), (0, 0.2)]),
        extrude([(0, 0), (1, 0), (0, 1)], 0.5),
        union(box((1, 1, 1)), sphere(0.6)),
        intersection(box((1, 1, 1)), sphere(0.6)),
        cup,
        hull([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]),
    ]
    assert all(len(m.faces) for m in meshes)


def test_a_shape_wholly_inside_a_solid_one_touches_it():
    assert len(clumps([box((1, 1, 1)), box((0.2, 0.2, 0.2))])) == 1


def test_edges_are_rounded_and_cut_and_the_faces_stay():
    block = difference(box((0.2, 0.1, 0.05)), cylinder(0.02, 0.2))
    for eased in (fillet(block, 0.005), chamfer(block, 0.005)):
        assert eased.is_watertight
        assert eased.volume < block.volume
        assert eased.extents == pytest.approx(block.extents, abs=1e-6)


def test_a_shape_is_grown_shrunk_and_hollowed():
    cube = box((0.1, 0.1, 0.1))
    assert offset(cube, 0.01).extents == pytest.approx([0.12] * 3, abs=1e-6)
    assert offset(cube, -0.01).extents == pytest.approx([0.08] * 3, abs=1e-6)
    assert offset(cube, 0).volume == pytest.approx(cube.volume)
    assert shell(cube, 0.01).volume == pytest.approx(0.1**3 - 0.08**3, rel=0.02)
    for too_far in (lambda: fillet(cube, 0.06), lambda: offset(cube, -0.06), lambda: shell(cube, 0.06)):
        with pytest.raises(ValueError, match=r"thinner|left"):
            too_far()


def test_lofts_and_sweeps_are_closed_solids():
    square = [(-0.1, -0.1), (0.1, -0.1), (0.1, 0.1), (-0.1, 0.1)]
    for turn in (square, square[::-1]):
        frustum = loft([[(x, y, 0) for x, y in turn], [(x / 2, y / 2, 0.3) for x, y in turn]])
        assert frustum.volume == pytest.approx(0.3 / 3 * (0.04 + 0.01 + 0.02))
    # A concave outline: the caps must not fill its notch.
    ell = [(0, 0), (0.2, 0), (0.2, 0.1), (0.1, 0.1), (0.1, 0.2), (0, 0.2)]
    assert loft([[(x, y, z) for x, y in ell] for z in (0, 1)]).volume == pytest.approx(0.03)
    rail = sweep([(-0.01, -0.01), (0.01, -0.01), (0.01, 0.01), (-0.01, 0.01)], [(0, 0, 0), (0, 0, 1), (1, 0, 1)])
    assert rail.is_watertight
    assert rail.volume == pytest.approx(0.02 * 0.02 * 2)
    with pytest.raises(ValueError, match="rings"):
        loft([[(0, 0, 0), (1, 0, 0), (0, 1, 0)]])


def test_a_lighter_copy_has_fewer_triangles_and_the_same_size():
    m = Model("ball")
    m.part("ball", mass=1).add(sphere(0.5), WOOD, at=(0, 0, 0.5))
    full = gltf.Glb(export(m))
    light = gltf.Glb(export(lighten(m, 0.01)))
    assert light.triangles < full.triangles / 2
    assert light.size == pytest.approx(full.size, abs=0.03)


@pytest.mark.parametrize("name", ["chest", "trolley"])
def test_the_examples_pass_their_own_checks(tmp_path: Path, name: str):
    source = Path(__file__).parents[2] / "modelkit" / "examples" / f"{name}.py"
    report = run(source, tmp_path, [View(90, 0, mode="parts"), View(mode="clay")])
    assert report["ok"], report
    assert (tmp_path / "look.png").stat().st_size > 1000


def test_a_view_of_a_joint_or_mode_there_is_not_is_refused():
    with pytest.raises(ValueError, match="no joint"):
        picture(two_parts(), View(pose={"x": 1}))
    with pytest.raises(ValueError, match="mode"):
        picture(two_parts(), View(mode="x"))
    with pytest.raises(ValueError, match="no views"):
        sheet(two_parts(), [])


def test_each_shape_collides_as_its_hull_and_a_vehicle_is_named():
    m = two_parts()
    m.extras["vehicle"] = {"kind": "bicycle", "frame": "base"}
    doc, _ = gltf.split_glb(export(m))
    shapes = [n for n in doc["nodes"] if "collider" in n.get("extensions", {}).get("KHR_physics_rigid_bodies", {})]
    assert all(
        n["extensions"]["KHR_physics_rigid_bodies"]["collider"]["geometry"] == {"node": i, "convexHull": True}
        for i, n in enumerate(doc["nodes"])
        if n in shapes
    )
    assert len(shapes) == 2
    assert doc["scenes"][0]["extras"]["strata"]["vehicle"]["frame"] == "base"


LEVELLED = """
from modelkit import Material, Model, cylinder
WOOD = Material("wood", (0.6, 0.4, 0.2))
def build(detail="full"):
    m = Model("post")
    sides = {"full": 48, "medium": 24, "low": 8}[detail]
    m.part("post", mass=1).add(cylinder(0.1, 1.0, sections=sides), WOOD, at=(0, 0, 0.5))
    if detail == "low" and EXTRA:
        m.part("cap", mass=1).add(cylinder(0.1, 0.1), WOOD, at=(0, 0, 1.04))
        m.joint("on", "fixed", "post", "cap", origin=(0, 0, 1.0))
    return m
EXTRA = False
"""


def test_a_program_with_levels_is_built_at_each(tmp_path: Path):
    source = tmp_path / "post.py"
    source.write_text(LEVELLED, "utf-8")
    report = run(source, tmp_path / "full")
    assert report["ok"], report
    levels = report["facts"]["levels"]
    assert levels["low"] < levels["medium"] < report["facts"]["triangles"]
    assert (tmp_path / "full" / "low.glb").is_file()
    low = run(source, tmp_path / "low", detail="low")
    assert low["ok"]
    assert low["facts"]["detail"] == "low"
    assert low["facts"]["triangles"] == levels["low"]


def test_a_level_with_other_parts_is_a_problem(tmp_path: Path):
    source = tmp_path / "post.py"
    source.write_text(LEVELLED.replace("EXTRA = False", "EXTRA = True"), "utf-8")
    report = run(source, tmp_path / "out")
    assert not report["ok"]
    assert "at low detail: its parts or joints differ from the full model's" in report["problems"]


def test_a_plain_program_has_only_its_full_detail(tmp_path: Path):
    source = tmp_path / "chest.py"
    source.write_text(CHEST, "utf-8")
    report = run(source, tmp_path / "out", detail="low")
    assert report["facts"]["detail"] == "full"


def test_shapes_take_their_segment_counts():
    assert len(sphere(1, subdivisions=1).faces) < len(sphere(1).faces)
    assert len(capsule(1, 1, sections=8).faces) < len(capsule(1, 1).faces)
    assert len(torus(1, 0.2, 12, 6).faces) < len(torus(1, 0.2).faces)
    assert len(box((1, 1, 1), bevel=0.1, subdivisions=1).faces) < len(box((1, 1, 1), bevel=0.1).faces)


def test_a_material_is_a_part_etch_can_recolour():
    """Etch repaints by material name (`strata_python.colours`), so two materials of one colour stay apart."""
    m = Model("cart")
    body = m.part("body", mass=1)
    body.add(box((1, 1, 1)), Material("body", (0.8, 0.1, 0.1)), at=(0, 0, 0.5), name="tub")
    body.add(box((0.2, 0.2, 0.2)), Material("handle", (0.8, 0.1, 0.1)), at=(0, 0, 1.1), name="grip")
    painted = colours.recolour_glb(
        export(m), [colours.Part(id="body", default="#cc1a1a", materials=["body"])], {"body": "#0000ff"}
    )
    base = {x["name"]: x["pbrMetallicRoughness"]["baseColorFactor"] for x in gltf.Glb(painted).doc["materials"]}
    assert base["body"][2] > base["body"][0]  # blue now
    assert base["handle"][0] > 0.5
