"""Makes the folder an eryx sandbox builds models from: the kit's compiled wheels, its two pure packages, strata-python,
and `modelkit` itself. It is the whole of what a model's program can import besides the standard library.

    python wheels/site.py OUT                 # OUT is a new folder; wheels from the newest `wheels-*` release
    python wheels/site.py OUT --wheels DIR    # wheels built here
"""

import argparse
import json
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
RELEASES = "https://api.github.com/repos/jburnhams/strata-agent/releases?per_page=50"


def released(into: Path) -> None:
    with urllib.request.urlopen(RELEASES, timeout=60) as reply:
        found = [r for r in json.load(reply) if r["tag_name"].startswith("wheels-")]
    if not found:
        raise SystemExit("no wheels release yet: run the wheels workflow on main")
    for asset in found[0]["assets"]:
        urllib.request.urlretrieve(asset["browser_download_url"], into / asset["name"])  # noqa: S310


def pins() -> list[str]:
    """The pure packages the kit imports, at the versions uv.lock holds."""
    out: list[str] = []
    for group, names in ((["--only-group", "kit"], "trimesh|networkx"), (["--no-default-groups"], "strata-python")):
        argv = ["uv", "export", "--frozen", "--no-hashes", "--no-emit-project", *group]
        text = subprocess.run(argv, cwd=KIT, capture_output=True, text=True, check=True).stdout  # noqa: S603
        out += [f"{m[1]}=={m[2]}" for m in re.finditer(rf"^({names})(?:\[[^]]*\])?==([^ ;\n]+)", text, re.M)]
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--wheels", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as scratch:
        if args.wheels is None:
            released(Path(scratch))
        wheels = sorted((args.wheels or Path(scratch)).rglob("*.whl"))
        if not wheels:
            raise SystemExit(f"no wheels in {args.wheels or 'the release'}")  # a folder without them builds nothing
        for wheel in wheels:
            with zipfile.ZipFile(wheel) as packed:
                packed.extractall(args.out)
    # uv.lock already held these to the release-age rule, with our own packages exempt: do not filter them again.
    argv = ["uv", "pip", "install", "--quiet", "--exclude-newer", "2100-01-01", "--no-deps", "--target", str(args.out)]
    subprocess.run([*argv, *pins()], check=True)  # noqa: S603
    shutil.copytree(KIT / "modelkit", args.out / "modelkit", ignore=shutil.ignore_patterns("__pycache__"))


if __name__ == "__main__":
    main()
