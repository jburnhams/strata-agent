"""Runs outside the sandbox, on the kit's own libraries: finishes a model (checks, export, pictures) from what the sandbox
produced. A script, run by `kinds/asset_model.py` as its own process so a huge mesh cannot take the worker with it:

    python asset_host.py monty|eryx WORK VIEWS MEMORY SECONDS

`monty`: WORK/model.py runs in Monty here, and `modelkit` is offered to it as a host module, so it can reach only what is
listed below. `eryx`: the program has already run in eryx, which left its parts, joints and test results in
WORK/model.json; that file is the sandbox's and is read as untrusted data.
"""

# The kit is not a dependency of this package: it comes from `model_kit_dir` at run time.
# pyright: reportMissingImports=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportUnknownParameterType=false, reportMissingParameterType=false
# pyright: reportUnknownLambdaType=false

import ast
import json
import signal
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

MAX_JSON = 50 << 20
# What a program may call on the host's objects. Anything not here does not exist for it.
MESH_METHODS = {"copy", "apply_translation", "apply_transform", "apply_scale", "fix_normals", "invert"}
MODEL_METHODS = {"part", "joint", "parent_of", "joint_of", "transform", "posed"}
TEST_METHODS = ("check", "bounds", "distance", "allow_overlap", "allow_loose")
# Monty cannot use a host object in `with`, so `t.pose()` is wrapped in a class inside the sandbox.
PRELUDE = """
class _With:
    def __init__(self, cm): self.cm = cm
    def __enter__(self): _enter(self.cm)
    def __exit__(self, *a): _exit(self.cm)
class _Tests:
    def __init__(self, t): self.t, self.model = t, t.model
    def pose(self, **joints): return _With(self.t.pose(**joints))
""" + "".join(f"    def {n}(self, *a, **k): return self.t.{n}(*a, **k)\n" for n in TEST_METHODS)


def monty_names(source: str, pool_of: list[Any], seconds: float) -> dict[str, Callable[..., Any]]:
    """`build` and `tests` that run the program in Monty and hand back the kit's own objects."""
    import modelkit  # ty: ignore
    import pydantic_monty as pm
    import trimesh  # ty: ignore

    def wrap(value: Any) -> Any:
        if isinstance(value, (list, tuple)):
            return type(value)(wrap(v) for v in value)
        if isinstance(value, dict):
            return {k: wrap(v) for k, v in value.items()}
        if hasattr(value, "tolist"):  # numpy: Monty has none, so a program gets plain numbers
            return value.tolist()
        if isinstance(value, trimesh.Trimesh):
            return Host(value, lazy_attrs=("bounds", "extents"), allowed_methods=MESH_METHODS)
        if isinstance(value, modelkit.Model):
            return Host(value, lazy_attrs=("name", "parts", "joints", "extras"), allowed_methods=MODEL_METHODS)
        if isinstance(value, modelkit.Part):
            return Host(value, lazy_attrs=("name", "mass", "visuals", "mesh"), allowed_methods={"add"})
        if isinstance(value, modelkit.Tests):
            return Host(value, lazy_attrs=("model",), allowed_methods={*TEST_METHODS, "pose"})
        if type(value).__module__.startswith("modelkit."):  # Material, Visual, Joint: plain data
            return Host(value, eager_attrs="all")
        if hasattr(value, "__enter__"):
            return Host(value)
        return value

    class Host(pm.ClassInstance):
        def convert_value(self, name: str, value: Any) -> Any:
            return wrap(value)

    def host(function: Callable[..., Any]) -> Callable[..., Any]:
        return lambda *a, **k: wrap(function(*a, **k))

    functions = {
        "_enter": lambda cm: cm.__enter__() and None,
        "_exit": lambda cm: cm.__exit__(None, None, None) and None,
    }
    module = pm.ExternalModule({n: host(getattr(modelkit, n)) for n in modelkit.__all__})
    session: list[Any] = []

    def feed(code: str, **kwargs: Any) -> Any:
        return session[0].feed_run(code, external_lookup=functions, **kwargs)

    def build() -> Any:
        pool = pm.Monty()
        pool_of.append(pool)
        checkout = pool.__enter__().checkout(
            external_modules={"modelkit": module},
            # The duration limit is the worker's own, so it stops an endless program even if nothing is left to kill it.
            limits={
                "max_feed_duration_secs": seconds,
                "max_memory": 512 << 20,
                "max_recursion_depth": 200,
                "max_suspensions": 1_000_000,
            },
        )
        pool_of.append(checkout)
        session.append(checkout.__enter__())
        feed(PRELUDE)
        feed(source)
        model = feed("_model = build()\n_model")
        if isinstance(model, modelkit.Model):
            # The program sees its own copy of `extras` (a plain dict), so what it put there is brought back.
            model.extras = feed("_model.extras")
        return model

    def tests(t: Any) -> None:
        feed("tests(_Tests(_t))", inputs={"_t": wrap(t)})

    defined = any(isinstance(n, ast.FunctionDef) and n.name == "tests" for n in ast.parse(source).body)
    return {"build": build, "tests": tests} if defined else {"build": build}


def eryx_names(dump: Path) -> dict[str, Callable[..., Any]]:
    """`build` and `tests` that rebuild, from the sandbox's JSON, the model and test results it ran."""
    import modelkit  # ty: ignore
    import numpy as np
    import trimesh  # ty: ignore
    from modelkit.model import Visual  # ty: ignore

    if dump.is_symlink() or dump.stat().st_size > MAX_JSON:
        raise ValueError("the sandbox's model file is not usable (a link, or too large)")
    data: dict[str, Any] = {}

    def plain(values: dict[str, Any]) -> dict[str, Any]:
        return {k: tuple(v) if isinstance(v, list) else v for k, v in values.items()}

    def build() -> Any:
        data.update(json.loads(dump.read_text("utf-8")))
        if "error" in data:
            raise RuntimeError(data["error"])
        model = modelkit.Model(str(data["name"]))
        model.extras = data["extras"]
        for p in data["parts"]:
            part = model.part(p["name"], p["mass"])
            for v in p["visuals"]:
                mesh = trimesh.Trimesh(np.array(v["v"], dtype=float), np.array(v["f"], dtype=int), process=False)
                if not len(mesh.faces) or not np.isfinite(mesh.vertices).all():
                    raise ValueError(f"{v['name']}: the shape is empty or not finite")
                part.visuals.append(Visual(str(v["name"]), mesh, modelkit.Material(**plain(v["material"]))))
        for j in data["joints"]:
            model.joint(**plain(j))
        return model

    def tests(t: Any) -> None:
        t.results = [(str(n), bool(ok), str(d)) for n, ok, d in data["results"]]
        t.allowed = {frozenset(pair) for pair in data["allowed"]}
        t.loose = set(data["loose"])

    return {"build": build, "tests": tests}


def main() -> None:
    engine, work, views, memory = sys.argv[1], Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])
    seconds = float(sys.argv[5])
    if sys.platform != "win32":
        # This process's lifetime, held even if the worker that would kill it at the time limit has itself died.
        signal.alarm(int(seconds) + 30)
    try:
        import resource  # not on Windows

        resource.setrlimit(resource.RLIMIT_DATA, (memory, memory))
    except (ImportError, ValueError, OSError):
        pass
    import modelkit.__main__ as kit  # ty: ignore
    from modelkit.look import views_from  # ty: ignore

    opened: list[Any] = []
    names = monty_names((work / "model.py").read_text("utf-8"), opened, seconds) if engine == "monty" else None
    # The kit's own `run` checks, exports, draws and reports; only where `build` and `tests` come from is ours.
    kit.runpy = SimpleNamespace(run_path=lambda _source: names or eryx_names(work / "model.json"))
    try:
        kit.run(work / "model.py", work / "out", views_from(json.loads(views)) if views else None)
    finally:
        for thing in reversed(opened):
            thing.__exit__(None, None, None)


if __name__ == "__main__":
    main()
