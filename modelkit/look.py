"""Pictures of a model for the one writing it: from any side, at any pose, as painted, as clay or a colour per part.
Drawn with the library's own still renderer, so what the author sees is what the library will show."""

import io
from dataclasses import dataclass, field, replace
from typing import Any

from PIL import Image
from strata_python.model3d import gltf
from strata_python.model3d import still as thumbs

from modelkit import glb
from modelkit.model import Material, Model, Part

MODES = ("material", "clay", "parts")
PART_COLOURS = [(0.85, 0.2, 0.2), (0.2, 0.55, 0.85), (0.3, 0.7, 0.3), (0.95, 0.7, 0.15), (0.6, 0.35, 0.75)]
PART_COLOURS += [(0.1, 0.7, 0.7), (0.95, 0.45, 0.65), (0.55, 0.4, 0.25)]


@dataclass(frozen=True)
class View:
    azimuth: float = 30.0  # degrees round from the front, towards the model's +X
    elevation: float = 20.0  # degrees above level
    pose: dict[str, float] = field(default_factory=lambda: {})
    mode: str = "material"


SHEET = [View(0, 5), View(90, 5), View(35, 25), View(180, 35)]  # front, side, three-quarter, back from above


def _seen(model: Model, view: View) -> Model:
    if view.mode not in MODES:
        raise ValueError(f"a view's mode is one of {', '.join(MODES)}")
    unknown = set(view.pose) - set(model.joints)
    if unknown:
        raise ValueError(f"there is no joint called {sorted(unknown)[0]}")
    whole = Model(model.name)
    for i, (name, part) in enumerate(model.parts.items()):
        move = model.transform(name, view.pose)
        visuals = []
        for v in part.visuals:
            mesh = v.mesh.copy()
            mesh.apply_transform(move)
            material = v.material
            if view.mode == "clay":
                material = Material("clay", (0.72, 0.7, 0.66))
            elif view.mode == "parts":
                material = Material(name, PART_COLOURS[i % len(PART_COLOURS)])
            visuals.append(replace(v, mesh=mesh, material=material))
        whole.parts[name] = Part(name, part.mass, visuals)
    return whole


def picture(model: Model, view: View, size: int = 480) -> bytes:
    data = glb.export(_seen(model, view))
    # The GLB is Y up with the front to +Z, so the camera's yaw is measured from 180 (straight at the front).
    right, up, forward = thumbs.camera(180.0 - view.azimuth, -view.elevation)
    return thumbs.draw(gltf.Glb(data), size, view=(right, up, forward))


def sheet(model: Model, views: list[View], size: int = 480) -> bytes:
    """The views side by side, two to a row, on a plain ground."""
    if not views:
        raise ValueError("no views")
    across = 1 if len(views) == 1 else 2
    page = Image.new("RGB", (across * size, -(-len(views) // across) * size), (226, 228, 231))
    for i, view in enumerate(views):
        with Image.open(io.BytesIO(picture(model, view, size))) as im:
            page.paste(im, ((i % across) * size, (i // across) * size), im.convert("RGBA"))
    out = io.BytesIO()
    page.save(out, "PNG")
    return out.getvalue()


def views_from(raw: list[dict[str, Any]]) -> list[View]:
    return [View(**v) for v in raw]
