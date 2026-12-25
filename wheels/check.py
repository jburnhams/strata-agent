"""Builds every example of the model kit inside eryx, so a wheel or a kit change that only works natively fails here.

python wheels/check.py SITE   # SITE holds the unpacked wheels, trimesh, networkx, strata-python, modelkit
"""

import sys
import tempfile
from pathlib import Path

import eryx  # ty: ignore[unresolved-import]  # pyeryx, installed for this check only

KIT = Path(__file__).resolve().parent.parent
# The helpers no example uses, so they too are run in eryx.
EDGES = """
from modelkit import Material, Model, Tests, box, chamfer, cylinder, difference, fillet, loft, offset, shell, sweep


def build():
    m = Model("block")
    block = difference(box((0.2, 0.1, 0.05)), cylinder(0.02, 0.2))
    ring = [(-0.05, -0.05), (0.05, -0.05), (0.05, 0.05), (-0.05, 0.05)]
    part = m.part("block", mass=1)
    part.add(fillet(block, 0.005), Material("grey", (0.5, 0.5, 0.5)), at=(0, 0, 0.025))
    for mesh in (chamfer(block, 0.005), offset(block, 0.002), shell(block, 0.005), sweep(ring, [(0, 0, 0), (0, 0, 0.1)])):
        assert mesh.is_watertight
    assert loft([[(x, y, z) for x, y in ring] for z in (0, 0.1)]).volume > 0
    return m
"""
BUILD = """
from pathlib import Path
from modelkit.__main__ import run
report = run(Path('/work/model.py'), Path('/work/out'))
print(report['ok'], report.get('problems'), report.get('failed_tests'))
"""


def main(site: str) -> int:
    # trimesh is left out of the pre-imports: modelkit must stand in for bz2 before networkx is imported
    factory = eryx.SandboxFactory(site_packages=site, imports=["numpy", "manifold3d", "fcl", "PIL.Image"])
    failed = 0
    sources = {p.name: p.read_text("utf-8") for p in sorted((KIT / "modelkit/examples").glob("*.py"))}
    for name, source in (sources | {"edges.py": EDGES}).items():
        with tempfile.TemporaryDirectory() as work:
            (Path(work) / "model.py").write_text(source, "utf-8")
            limits = eryx.ResourceLimits(execution_timeout_ms=600_000, max_memory_bytes=2 << 30)
            sandbox = factory.create_sandbox(volumes=[(work, "/work", False)], resource_limits=limits)
            result = sandbox.execute(BUILD)
            said = result.stdout.decode().strip() if isinstance(result.stdout, bytes) else result.stdout.strip()
            print(name, f"{result.duration_ms / 1000:.0f}s", said[:1500])
            failed += not (said.startswith("True") and (Path(work) / "out/model.glb").is_file())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
