"""Parts and the joints between them. Everything is written in one frame, the model at rest: metres, Z up, the front
toward -Y. (USDCraft places each child in its joint's own frame; one frame is easier to write and to check.)"""

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import trimesh

from modelkit import shapes
from modelkit.shapes import Mesh, Vec

KINDS = ("hinge", "spin", "slide", "fixed")


@dataclass(frozen=True)
class Material:
    """`rgb` is what you see (sRGB, 0 to 1); `alpha` below 1 is see-through."""

    name: str
    rgb: Vec
    roughness: float = 0.6
    metallic: float = 0.0
    alpha: float = 1.0


@dataclass
class Visual:
    name: str
    mesh: Mesh
    material: Material


@dataclass
class Part:
    name: str
    mass: float  # kg; 0 means fixed to the world
    visuals: list[Visual] = field(default_factory=lambda: [])

    def add(
        self, mesh: Mesh, material: Material, *, at: Vec = (0, 0, 0), rpy: Vec = (0, 0, 0), name: str = ""
    ) -> "Part":
        name = name or f"{self.name}-{len(self.visuals) + 1}"
        if any(v.name == name for v in self.visuals):
            raise ValueError(f"part {self.name} already has a shape called {name}")
        placed = shapes.place(mesh, at, rpy)
        if not len(placed.faces) or not np.isfinite(placed.vertices).all():
            raise ValueError(f"{name}: the shape is empty or not finite")
        self.visuals.append(Visual(name, placed, material))
        return self

    @property
    def mesh(self) -> Mesh:
        return trimesh.util.concatenate([v.mesh for v in self.visuals])


@dataclass(frozen=True)
class Joint:
    """`child` moves on `parent` about (hinge, spin) or along (slide) `axis` through `origin`. Radians or metres."""

    name: str
    kind: str
    parent: str
    child: str
    origin: Vec
    axis: Vec
    lower: float = 0.0
    upper: float = 0.0


class Model:
    def __init__(self, name: str) -> None:
        self.name = name
        self.parts: dict[str, Part] = {}
        self.joints: dict[str, Joint] = {}
        # What a player needs beyond physics, written as the GLB scene's `extras.strata` (README: vehicle).
        self.extras: dict[str, Any] = {}

    def part(self, name: str, mass: float) -> Part:
        if name in self.parts:
            raise ValueError(f"there is already a part called {name}")
        if not mass >= 0:
            raise ValueError("mass is in kg, and not negative")
        self.parts[name] = Part(name, mass)
        return self.parts[name]

    def joint(
        self,
        name: str,
        kind: str,
        parent: str,
        child: str,
        *,
        origin: Vec = (0, 0, 0),
        axis: Vec = (0, 0, 1),
        lower: float = 0.0,
        upper: float = 0.0,
    ) -> Joint:
        if kind not in KINDS:
            raise ValueError(f"a joint is one of {', '.join(KINDS)}, not {kind!r}")
        if name in self.joints:
            raise ValueError(f"there is already a joint called {name}")
        for p in (parent, child):
            if p not in self.parts:
                raise ValueError(f"joint {name}: there is no part called {p!r}")
        if any(j.child == child for j in self.joints.values()):
            raise ValueError(f"joint {name}: {child} already hangs from a joint")
        up: str | None = parent
        while up is not None:
            if up == child:
                raise ValueError(f"joint {name}: that makes a loop")
            up = self.parent_of(up)
        length = float(np.linalg.norm(axis))
        if not length > 1e-9:
            raise ValueError(f"joint {name}: axis has no length")
        if kind in ("hinge", "slide") and not (lower <= 0 <= upper and lower < upper):
            raise ValueError(f"joint {name}: a {kind} needs lower <= 0 <= upper (rest is 0)")
        unit = tuple(float(a) / length for a in axis)
        self.joints[name] = Joint(name, kind, parent, child, tuple(origin), unit, lower, upper)  # type: ignore[arg-type]
        return self.joints[name]

    def parent_of(self, part: str) -> str | None:
        return next((j.parent for j in self.joints.values() if j.child == part), None)

    def joint_of(self, part: str) -> Joint | None:
        return next((j for j in self.joints.values() if j.child == part), None)

    def transform(self, part: str, pose: dict[str, float]) -> np.ndarray:
        """Where `part` is when the joints stand at `pose`, as a 4x4 applied to its rest geometry."""
        joint = self.joint_of(part)
        if joint is None:
            return np.eye(4)
        q = pose.get(joint.name, 0.0)
        local = np.eye(4)
        if joint.kind == "slide":
            local[:3, 3] = np.array(joint.axis) * q
        elif joint.kind != "fixed":
            local = trimesh.transformations.rotation_matrix(q, joint.axis, joint.origin)
        return self.transform(joint.parent, pose) @ local

    def posed(self, part: str, pose: dict[str, float]) -> Mesh:
        mesh = self.parts[part].mesh.copy()
        mesh.apply_transform(self.transform(part, pose))
        return mesh
