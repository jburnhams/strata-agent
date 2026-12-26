"""Builds the `usdcraft` pack from NVIDIA's USDCraft-10K (Apache-2.0) at one revision.

    uv run python -m assets.fetch --out build/usdcraft [NAME ...]
    etch models import usdcraft --folder build/usdcraft

`picks.toml` names the assets; each download is checked against its SHA-256."""

import argparse
import hashlib
import sys
import tempfile
import tomllib
import urllib.parse
from pathlib import Path
from typing import Any

from strata_python.http import Http

from assets import usd
from modelkit import glb

HERE = Path(__file__).resolve().parent
REPO = "nvidia/USDCraft-10K"
REVISION = "d4abf76754be6d6def5b08f5a001afb1aee9a8e2"


def slug(name: str) -> str:
    return name.replace(" ", "-")


def build(pick: dict[str, Any], out: Path, http: Http) -> None:
    folder = pick["path"]
    title = folder.rsplit("/", 1)[1]
    url = f"https://huggingface.co/datasets/{REPO}/resolve/{REVISION}/{urllib.parse.quote(f'{folder}/physx/{title}.usdc')}"
    data = http.get(url).raise_for_status().body
    if hashlib.sha256(data).hexdigest() != pick["sha256"]:
        raise ValueError("the download is not the file that was picked")
    with tempfile.TemporaryDirectory() as scratch:
        source = Path(scratch) / "asset.usdc"
        source.write_bytes(data)
        model = usd.read(source, pick["name"])
    if "vehicle" in pick:
        model.extras["vehicle"] = pick["vehicle"]
    (out / f"{slug(pick['name'])}.glb").write_bytes(glb.export(model))


def main() -> None:
    ap = argparse.ArgumentParser(prog="assets.fetch")
    ap.add_argument("names", nargs="*")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    picks = tomllib.loads((HERE / "picks.toml").read_text("utf-8"))["picks"]
    http = Http("strata-agent", min_interval=0.1)
    failed = 0
    for pick in picks:
        if args.names and pick["name"] not in args.names:
            continue
        try:
            build(pick, args.out, http)
            print(f"{pick['name']}: built")
        except (ValueError, OSError, RuntimeError) as err:
            failed += 1
            print(f"{pick['name']}: {err}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
