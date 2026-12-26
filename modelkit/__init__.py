"""The model kit: a model is a Python program of named parts, joints and tests; `python -m modelkit model.py --out DIR`
builds it into a GLB with physics, checks it, and reports. The approach is USDCraft's (program, compile, checks,
repair; NVIDIA, Apache-2.0, https://github.com/NVlabs/USDCraft); the code is ours, over the libraries theirs uses
(trimesh, manifold3d, python-fcl). See README.md beside this file.

It also runs in eryx (CPython in WebAssembly), which has no scipy and no bz2, and nothing with OpenCascade, so no
CadQuery: keep it to what builds there."""

import sys
import types

try:
    import bz2  # noqa: F401
except ImportError:  # networkx (trimesh's graph engine) imports it for compressed files, which the kit never reads
    sys.modules["bz2"] = types.SimpleNamespace(BZ2File=None)  # ty: ignore[invalid-assignment]

from modelkit.model import Material, Model, Part
from modelkit.shapes import (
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
from modelkit.testing import Tests

__all__ = [
    "Material",
    "Model",
    "Part",
    "Tests",
    "box",
    "capsule",
    "chamfer",
    "cylinder",
    "difference",
    "extrude",
    "fillet",
    "hull",
    "intersection",
    "lathe",
    "loft",
    "offset",
    "shell",
    "sphere",
    "sweep",
    "torus",
    "tube",
    "union",
]
