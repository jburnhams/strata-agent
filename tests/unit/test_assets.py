"""The USDCraft-10K pack: an OpenUSD asset read into the kit, and only the picked bytes built."""

import hashlib
from pathlib import Path

import pytest
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade
from strata_python.http import Http
from strata_python.model3d import gltf

from assets import fetch, usd
from modelkit.glb import export


def asset(path: Path, *, textured: bool = False) -> Path:
    """A box on a box with a hinge between them, as the dataset lays one out."""
    stage = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    root = UsdGeom.Xform.Define(stage, "/Asset")
    stage.SetDefaultPrim(root.GetPrim())
    material = UsdShade.Material.Define(stage, "/Asset/Looks/red")
    shader = UsdShade.Shader.Define(stage, "/Asset/Looks/red/s")
    shader.CreateIdAttr("UsdUVTexture" if textured else "UsdPreviewSurface")
    shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0.5, 0.0, 0.0))
    material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
    for name, z in (("frame", 0.5), ("leaf", 1.5)):
        body = UsdGeom.Xform.Define(stage, f"/Asset/Links/{name}")
        body.AddTranslateOp().Set(Gf.Vec3d(0, 0, z))
        UsdPhysics.RigidBodyAPI.Apply(body.GetPrim())
        UsdPhysics.MassAPI.Apply(body.GetPrim()).CreateMassAttr(2.0)
        cube = UsdGeom.Mesh.Define(stage, f"/Asset/Links/{name}/visual")
        corners = [(x, y, z) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)]
        cube.CreatePointsAttr([Gf.Vec3f(*c) for c in corners])
        faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        cube.CreateFaceVertexCountsAttr([4] * 6)
        cube.CreateFaceVertexIndicesAttr([i for f in faces for i in f])
        UsdShade.MaterialBindingAPI.Apply(cube.GetPrim()).Bind(material)
    hinge = UsdPhysics.RevoluteJoint.Define(stage, "/Asset/Joints/hinge")
    hinge.CreateBody0Rel().SetTargets(["/Asset/Links/frame"])
    hinge.CreateBody1Rel().SetTargets(["/Asset/Links/leaf"])
    hinge.CreateAxisAttr("X")
    hinge.CreateLocalPos0Attr(Gf.Vec3f(0, 0, 0.5))
    hinge.CreateLocalRot0Attr(Gf.Quatf(1, 0, 0, 0))
    hinge.CreateLowerLimitAttr(0.0)
    hinge.CreateUpperLimitAttr(90.0)
    stage.GetRootLayer().Save()
    return path


def test_parts_joints_colour_and_size_come_across(tmp_path: Path):
    model = usd.read(asset(tmp_path / "a.usda"), "door")
    assert [p.mass for p in model.parts.values()] == [2.0, 2.0]
    joint = model.joints["hinge"]
    assert (joint.kind, joint.upper) == ("hinge", pytest.approx(1.5707963))
    assert joint.origin == pytest.approx((0, 0, 1))
    red = model.parts["frame"].visuals[0].material.rgb
    assert red[0] == pytest.approx(0.7354, abs=1e-3)  # linear 0.5 as seen
    assert gltf.Glb(export(model)).size == pytest.approx((1, 2, 1))


def test_a_textured_asset_is_refused(tmp_path: Path):
    with pytest.raises(ValueError, match="textured"):
        usd.read(asset(tmp_path / "a.usda", textured=True), "door")


def test_only_the_picked_bytes_are_built(tmp_path: Path, http_server, monkeypatch: pytest.MonkeyPatch):
    data = asset(tmp_path / "a.usdc").read_bytes()
    url = f"/datasets/{fetch.REPO}/resolve/{fetch.REVISION}/rigid/01_door/physx/01_door.usdc"
    http_server.route("GET", url, data)
    real = Http.get
    monkeypatch.setattr(Http, "get", lambda self, u: real(self, u.replace("https://huggingface.co", http_server.url)))
    pick = {"name": "door", "path": "rigid/01_door", "sha256": hashlib.sha256(data).hexdigest()}
    fetch.build(pick, tmp_path, Http("test"))
    assert gltf.Glb((tmp_path / "door.glb").read_bytes()).triangles == 24
    with pytest.raises(ValueError, match="not the file"):
        fetch.build(pick | {"sha256": "0" * 64}, tmp_path, Http("test"))
