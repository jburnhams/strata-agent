"""`python -m modelkit model.py --out DIR `: run a model's program, check it, and write `model.glb`, a lighter
`lite.glb` for a browser, `look.png` (four views, or `--views`) and `report.json`. The program is Python and runs with this process's rights: run one you did not write in a sandbox.

A model file defines `build() -> Model` and may define `tests(t: Tests)`. One that declares `build(detail="full")`
can be built at any of `LEVELS`; a full build checks the lighter levels too, so their author hears of them."""

import argparse
import inspect
import json
import runpy
import sys
import traceback
from pathlib import Path
from typing import Any

from modelkit import glb
from modelkit.lite import lighten
from modelkit.look import SHEET, View, sheet, views_from
from modelkit.model import Model
from modelkit.testing import Tests, built_in

LEVELS = ("full", "medium", "low")


def _attempt(names: dict[str, Any], detail: str | None) -> tuple[Model, Tests, list[str], list[str]]:
    """The program built (at `detail`, if it takes one) and checked: model, tests, problems, failed tests."""
    model = names["build"]() if detail is None else names["build"](detail=detail)
    if not isinstance(model, Model):
        raise TypeError("build() must return a Model")
    t = Tests(model)
    if "tests" in names:
        names["tests"](t)
    failed = [f"{n}: {d}" if d else n for n, ok, d in t.results if not ok]
    return model, t, built_in(t), failed


def _frame(model: Model) -> tuple[set[str], set[tuple[str, str, str, str]]]:
    """What may not change between levels: an app holds on to parts and joints by name."""
    return set(model.parts), {(n, j.kind, j.parent, j.child) for n, j in model.joints.items()}


def run(source: Path, out: Path, views: list[View] | None = None, detail: str = "full") -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"ok": False, "problems": [], "failed_tests": [], "facts": {}}
    try:
        names = runpy.run_path(str(source))
        levelled = "detail" in inspect.signature(names["build"]).parameters
        model, t, report["problems"], report["failed_tests"] = _attempt(names, detail if levelled else None)
        lighter: dict[str, Model] = {}
        if levelled and detail == "full":
            for level in LEVELS[1:]:
                other, _, problems, failed = _attempt(names, level)
                if _frame(other) != _frame(model):
                    problems = [*problems, "its parts or joints differ from the full model's"]
                report["problems"] += [f"at {level} detail: {p}" for p in problems]
                report["failed_tests"] += [f"at {level} detail: {f}" for f in failed]
                lighter[level] = other
        if model.parts and all(p.visuals for p in model.parts.values()):
            (out / "model.glb").write_bytes(glb.export(model))
            whole = [p.mesh for p in model.parts.values()]
            low = [float(min(m.bounds[0][i] for m in whole)) for i in range(3)]
            high = [float(max(m.bounds[1][i] for m in whole)) for i in range(3)]
            report["facts"] = {
                "size_m": [round(h - lo, 3) for lo, h in zip(low, high, strict=True)],
                "triangles": sum(len(m.faces) for m in whole),
                "mass_kg": round(sum(p.mass for p in model.parts.values()), 3),
                "parts": {
                    n: {"mass_kg": p.mass, "shapes": [v.name for v in p.visuals]} for n, p in model.parts.items()
                },
                "joints": {
                    n: f"{j.kind} {j.parent}->{j.child} [{j.lower:.3f}, {j.upper:.3f}]" for n, j in model.joints.items()
                },
                "tests": len(t.results),
                # "full" for a program that takes no level, whatever was asked.
                "detail": detail if levelled else "full",
            }
            for level, other in lighter.items():
                if all(p.visuals for p in other.parts.values()):
                    (out / f"{level}.glb").write_bytes(glb.export(other))
                    report["facts"].setdefault("levels", {})[level] = sum(
                        len(p.mesh.faces) for p in other.parts.values()
                    )
            (out / "look.png").write_bytes(sheet(model, views or SHEET))
            (out / "lite.glb").write_bytes(glb.export(lighten(model)))  # last: it changes the model
    except Exception:  # whatever the model's program raised is its author's to read
        report["problems"] = [traceback.format_exc(limit=4)]
    report["ok"] = not report["problems"] and not report["failed_tests"] and bool(report["facts"])
    (out / "report.json").write_text(json.dumps(report, indent=1), "utf-8")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(prog="modelkit")
    ap.add_argument("source", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--views", type=json.loads, help='the views of look.png, as [{"azimuth": 90, "mode": "parts"}]')
    ap.add_argument("--detail", choices=LEVELS, default="full", help="for a program whose build() takes it")
    args = ap.parse_args()
    report = run(args.source, args.out, views_from(args.views) if args.views else None, args.detail)
    print(json.dumps(report, indent=1))
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
