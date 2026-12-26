"""Builds the moving models our agent wrote (the `movers` pack), one GLB each, for `etch models import movers --folder`.

python movers/build.py OUT [NAME ...]
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main(out: Path, names: list[str]) -> int:
    out.mkdir(parents=True, exist_ok=True)
    failed: list[str] = []
    for source in sorted(HERE.glob("*.py")):
        if source.name == "build.py" or (names and source.stem not in names):
            continue
        with tempfile.TemporaryDirectory() as work:
            argv = [sys.executable, "-m", "modelkit", str(source), "--out", work]
            ran = subprocess.run(argv, cwd=HERE.parent, capture_output=True, text=True, check=False)  # noqa: S603
            if ran.returncode:
                failed.append(source.stem)
                print(f"{source.stem}: failed\n{ran.stdout[-1500:]}{ran.stderr[-1500:]}")
            else:
                shutil.copy(Path(work) / "model.glb", out / f"{source.stem}.glb")
                print(source.stem)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve(), sys.argv[2:]))
