"""The `asset_model` kind: a 3D model, with its joints, written as a program (docs/asset-models.md).

The approach and the tools are USDCraft's (https://github.com/NVlabs/USDCraft, Apache-2.0): write a program, compile and
check it, look at renders from any angle and pose, repair, finish. The prompt below is adapted from its generation task
(`usdcraft/generation/prompt.py`, Copyright (c) 2026 NVIDIA Corporation and affiliates, Apache-2.0) and rewritten for our
kit and this engine; its SDK is not used. The kit is this repository's `modelkit/`; the `model_kit_dir` setting names another checkout that has one.

The brief is `{"name": "swing", "brief": "what it is and what should move"}`, with an optional `category` and
`variant`; the artifact is `{"code": "<model.py>"}`. A run that passes hands its model to Etch as a candidate
(`etch_url`), with the program inside the file.
The program is the model's own Python, so it only ever runs in a sandbox: **Monty** (a Python interpreter in Rust; the kit
is offered to it as a host module) or **eryx** (CPython in WebAssembly, with the kit built for it). Both then hand the
model to `asset_host.py`, which checks, exports and draws it natively. Each run draws one from `model_sandbox` and keeps
it in its brief as `_sandbox`, so the two can be compared."""

import base64
import contextlib
import hashlib
import importlib
import json
import logging
import os
import secrets
import signal
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from strata_python import oslib

from strataagent import artifacts, settings
from strataagent.authoring.kind import Kind, Source, no_hiding, register
from strataagent.authoring.session import Session
from strataagent.tools import ToolContext, ToolResult, ToolSpec

logger = logging.getLogger(__name__)
TIMEOUT_S = 600  # the kit's checks grow with the square of the shapes, and a busy machine is several times slower
HOST = Path(__file__).resolve().parent.parent / "asset_host.py"
HOST_MEMORY = 4 << 30
ERYX_TIMEOUT_S = 600  # WebAssembly is several times slower than native, and a busy machine slower again
ERYX_MEMORY = 2 << 30
# Run in the eryx sandbox: the program and its tests, leaving the model as data for `asset_host.py`.
ERYX_BUILD = """
import dataclasses, json, runpy, traceback
try:
    from modelkit import Model, Tests
    names = runpy.run_path("/work/model.py")
    model = names["build"]()
    if not isinstance(model, Model):
        raise TypeError("build() must return a Model")
    t = Tests(model)
    if "tests" in names:
        names["tests"](t)
    data = {"name": model.name, "extras": model.extras, "results": t.results, "loose": list(t.loose),
            "allowed": [list(pair) for pair in t.allowed], "joints": [dataclasses.asdict(j) for j in model.joints.values()],
            "parts": [{"name": p.name, "mass": p.mass, "visuals": [
                {"name": v.name, "v": v.mesh.vertices.tolist(), "f": v.mesh.faces.tolist(),
                 "material": dataclasses.asdict(v.material)} for v in p.visuals]} for p in model.parts.values()]}
    text = json.dumps(data, default=lambda o: o.tolist())  # numpy numbers
except Exception:
    text = json.dumps({"error": traceback.format_exc(limit=4)})
with open("/work/model.json", "w") as f:
    f.write(text)
"""
MAX_CODE = 40_000

SYSTEM_PROMPT = """You write one 3D asset as a Python program for our model kit, and you finish only when you have looked
at it and it is right. Read the kit's reference and the examples (the sources named in the brief, with `Read` and `Grep`)
before you write: use only what they show.

How to work.
1. Design before code. From the brief and ordinary real-world knowledge, list the parts a person would name, their real
   sizes in metres and masses in kg, and how each is supported. Then the behaviour: everything that opens, turns, slides
   or folds on the real thing gets a joint, with the real axis, origin and limits. Do not add joints to make it look
   clever, and do not fuse a part that moves into the one it moves on.
   The program runs in a restricted Python. Import only from `modelkit` and `math`: no numpy, trimesh or other modules.
   No `yield` (return a list instead) and no decorators. Treat a mesh as a shape to pass on: of its own methods there
   are only `copy`, `apply_translation`, `apply_transform`, `apply_scale`, `fix_normals` and `invert`, and `bounds` and
   `extents` to measure it.
2. `write` the whole program as {"code": "..."}. It defines `build() -> Model` and `tests(t)`. In `tests`, pose each
   joint and check what a person would check: the lid lifts, the wheel stays on its axle, the drawer comes forward.
3. Every write or edit is compiled and checked at once, and you are shown four views. `code_problems` are real defects:
   read each, fix the cause in the program. `allow_overlap` and `allow_loose` are for a fit that is real (an axle through
   a hub), with the reason, never to silence a fault.
4. Look. Use `render_candidate` to see the far side, the underside, each joint at both ends of its travel, `parts` mode to
   see that each part is what you named, and `clay` to judge form without colour. Fix what a person would notice: wrong
   proportions, gaps, floating or sunk parts, a shape that does not read as the thing, a joint that swings through
   another part. Passing the checks does not show it looks right or works. A thin rod is cheap as a cylinder, or a hull of two end
   rings; `tube` along many points makes a very heavy mesh that can run out of time.
5. Prefer `edit` for a repair. When it is right, call `Complete`, saying what you looked at, what you corrected and what
   the asset does not simulate (soft parts, chains, gears: the kit has rigid parts and simple joints only).
""" + no_hiding(
    "Do not delete or shrink a part, drop a joint, widen an allowance or weaken a test only so that a check passes."
)


# This checkout: `modelkit/` sits beside `src/`, and its libraries are in the `kit` dependency group. An installed wheel has
# neither, so it needs `model_kit_dir`.
CHECKOUT = Path(__file__).resolve().parents[4]


def kit_dir() -> Path:
    raw = settings.model_kit_dir()
    kit = Path(raw).expanduser().resolve() if raw else CHECKOUT
    if not (kit / "modelkit").is_dir() or _site_packages(kit) is None:
        raise ValueError(
            f"{kit} has no model kit with its .venv: set model_kit_dir to a checkout after `uv sync` (docs/asset-models.md)."
        )
    return kit


def _site_packages(kit: Path) -> Path | None:
    """The kit venv's packages, which the host process loads: it must be the same Python minor version as ours."""
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    places = (kit / ".venv" / "lib" / version / "site-packages", kit / ".venv" / "Lib" / "site-packages")
    return next((p for p in places if p.is_dir()), None)


def site_dir() -> Path:
    raw = settings.model_site_dir()
    site = Path(raw).expanduser().resolve() if raw else None
    if site is None or not (site / "modelkit").is_dir():
        raise ValueError(
            "eryx needs model_site_dir: a folder made by `wheels/site.py` (or set model_sandbox to monty)."
        )
    return site


def prepare_brief(brief: dict[str, Any]) -> dict[str, Any]:
    """Draws this run's sandbox with equal chance from the alternatives (a brief may name its own `_sandbox`)."""
    engine = brief.get("_sandbox") or secrets.choice(settings.model_sandbox().split("|"))
    if engine not in ("monty", "eryx"):
        raise ValueError(f"_sandbox is monty or eryx, not {engine!r}")
    if engine == "eryx":
        site_dir()  # say what is missing before the run starts
    return {**brief, "_sandbox": engine}


def engine_of(brief: Mapping[str, Any]) -> str:
    return str(brief.get("_sandbox") or "monty")  # a run queued before the draw existed


@lru_cache(maxsize=2)
def _factory(site: Path) -> Any:
    """The interpreter with the kit's compiled packages loaded, made once: making it takes far longer than using it.
    trimesh is left out so that `modelkit` can stand in for bz2 before anything imports networkx."""
    try:
        eryx: Any = importlib.import_module("eryx")
    except ImportError as e:
        raise ValueError("asset_model runs the model's program in eryx: `uv sync --extra engines`.") from e
    modules = [m for m in ("numpy", "manifold3d", "fcl", "PIL.Image") if (site / m.split(".")[0]).exists()]
    return eryx.SandboxFactory(site_packages=str(site), imports=modules)


def _run_eryx(site: Path, work: Path) -> str:
    """Runs `work/model.py` into `work/model.json`; what stopped it, or ""."""
    factory = _factory(site)
    eryx: Any = importlib.import_module("eryx")
    limits = eryx.ResourceLimits(execution_timeout_ms=ERYX_TIMEOUT_S * 1000, max_memory_bytes=ERYX_MEMORY)
    box = factory.create_sandbox(volumes=[(str(work), "/work", False)], resource_limits=limits)
    try:
        box.execute(ERYX_BUILD)
    except Exception as e:  # a timeout, too much memory, or the program ending the interpreter
        return "\n".join(str(e).strip().splitlines()[-4:])
    return ""


def _run_host(engine: str, kit: Path, work: Path, views: str) -> str:
    """`asset_host.py` on the kit's libraries, with none of the worker's environment; what stopped it, or ""."""
    path = os.pathsep.join(str(p) for p in (kit, kit / "src", _site_packages(kit)))
    env = {"PYTHONPATH": path, "HOME": str(work), "LC_ALL": "C.UTF-8", "PATH": str(Path(sys.executable).parent)}
    env |= {k: v for k, v in os.environ.items() if k.upper() == "SYSTEMROOT"}  # Windows cannot start without it
    argv = [sys.executable, "-P", str(HOST), engine, str(work), views, str(HOST_MEMORY), str(TIMEOUT_S)]
    # Its own process group: the host starts Monty's worker, and killing only the host would leave that running.
    with subprocess.Popen(  # noqa: S603 - fixed argv; only model.py's text is the model's
        argv,
        cwd=work,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    ) as ran:
        try:
            _, stderr = ran.communicate(timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            return f"it ran longer than {TIMEOUT_S} s"
        finally:
            _kill_group(ran)
    return "\n".join(stderr.strip().splitlines()[-4:]) or f"it stopped with exit {ran.returncode}"


def _kill_group(host: subprocess.Popen[str]) -> None:
    """Kills the host and whatever it started. Windows has no process groups, so there the tree is killed: a venv's python
    is a launcher with the real one as its child, which holds the pipes open, and killing only the launcher would wait
    for a runaway program for ever."""
    if sys.platform == "win32":
        if host.poll() is None:  # a finished one's number may already be someone else's
            oslib.kill_tree(host.pid)
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(host.pid, signal.SIGKILL)


@lru_cache(maxsize=8)
def _build(engine: str, kit: Path, site: Path | None, code: str, views: str) -> tuple[dict[str, Any], bytes, bytes]:
    with tempfile.TemporaryDirectory(prefix="strata-model-") as scratch:
        work = Path(scratch)
        (work / "model.py").write_text(code, "utf-8")
        stopped = _run_eryx(site, work) if site is not None else ""
        if not stopped:
            stopped = _run_host(engine, kit, work, views)
        report = work / "out" / "report.json"
        if not report.is_file() or report.is_symlink():
            return {"ok": False, "problems": [f"the program could not be run: {stopped}"]}, b"", b""
        picture = work / "out" / "look.png"
        drawn = picture.is_file() and not picture.is_symlink()
        glb = work / "out" / "model.glb"
        made = glb.is_file() and not glb.is_symlink()
        return (
            json.loads(report.read_text("utf-8")),
            picture.read_bytes() if drawn else b"",
            glb.read_bytes() if made else b"",
        )


def _built(brief: Mapping[str, Any], artifact: Any, views: str) -> tuple[dict[str, Any], bytes, bytes]:
    engine = engine_of(brief)
    code = str(cast(dict[str, Any], artifact).get("code", ""))
    return _build(engine, kit_dir(), site_dir() if engine == "eryx" else None, code, views)


def build(brief: Mapping[str, Any], artifact: Any, views: str = "") -> tuple[dict[str, Any], bytes]:
    """The kit's report on the program and the picture it drew (empty when the model could not be built)."""
    report, picture, _ = _built(brief, artifact, views)
    return report, picture


def with_program(glb: bytes, program: str, run_id: int) -> bytes:
    """The same GLB with the program that made it in `asset.extras`, so the source goes wherever the model goes."""
    length = struct.unpack_from("<I", glb, 12)[0]  # the JSON chunk's, after the 12-byte header
    doc = json.loads(glb[20 : 20 + length])
    doc["asset"].setdefault("extras", {})["strata"] = {"program": program, "run": run_id}
    text = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode()
    text += b" " * (-len(text) % 4)
    rest = glb[20 + length :]
    header = struct.pack("<4sIIII", b"glTF", 2, 20 + len(text) + len(rest), len(text), 0x4E4F534A)
    return header + text + rest


def record_result(_s: Any, sess: Session, run: Any, _root: Path | None) -> None:
    """Files a passing model in Etch as a candidate, keyed by the run so a retry changes nothing. Etch being down
    raises, which leaves the run `finalizing` for the worker to retry; Etch refusing it is only logged, since the
    same bytes would be refused every time."""
    if sess.passed is None:
        return
    code = str(cast(dict[str, Any], sess.passed)["code"])
    _, _, glb = _built(sess.brief, sess.passed, "")
    if not glb:
        raise ValueError(f"run {run.id}'s passed program did not build again, so there is no model to file")
    body = {
        "name": " ".join(str(sess.brief.get("name") or "").lower().split()),
        "variant": str(sess.brief.get("variant") or ""),
        "category": str(sess.brief.get("category") or "object"),
        "source": f"strata-agent run {run.id}, {sess.models.get('author', '')}; "
        "program in the file (asset.extras.strata)"[:300],
        "key": f"run-{run.id}",
        "glb": base64.b64encode(with_program(glb, code, run.id)).decode(),
    }
    request = urllib.request.Request(  # noqa: S310 - the configured Etch service
        settings.etch_url() + "/api/v1/models",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as reply:  # noqa: S310
            logger.info("run %s filed in Etch as model %s", run.id, json.load(reply)["id"])
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            raise
        logger.error("Etch refused run %s's model (%s): %s", run.id, e.code, e.read()[:500])


def shape_problems(artifact: Any) -> list[str]:
    code = cast(dict[str, Any], artifact).get("code") if isinstance(artifact, dict) else None
    if not isinstance(code, str) or not code.strip():
        return ['the artifact is {"code": "<the whole model.py>"}']
    if len(code) > MAX_CODE:
        return [f"the program is over {MAX_CODE} characters"]
    return []


def apply_patch(_brief: Mapping[str, Any], artifact: Any, patch: dict[str, Any]) -> tuple[Any, list[str]]:
    code = str(cast(dict[str, Any], artifact).get("code", ""))
    edits = patch.get("edits")
    if not isinstance(edits, list) or not edits:
        return artifact, ["pass 'edits': [{'old': text to replace, 'new': its replacement}]"]
    for e in cast(list[Any], edits):
        change = cast(dict[str, Any], e) if isinstance(e, dict) else {}
        old, new = change.get("old"), change.get("new")
        if not isinstance(old, str) or not isinstance(new, str) or code.count(old) != 1:
            found = code.count(old) if isinstance(old, str) and old else 0
            return artifact, [
                f"each 'old' must be in the program exactly once; {str(old)[:60]!r} is there {found} times"
            ]
        code = code.replace(old, new)
    return {"code": code}, shape_problems({"code": code})


def code_checks(brief: Mapping[str, Any], artifact: Any) -> list[tuple[str, str]]:
    report, _ = build(brief, artifact)
    out = [("model", str(p)) for p in report.get("problems", [])]
    return out + [("test", str(t)) for t in report.get("failed_tests", [])]


def render(brief: Mapping[str, Any], artifact: Any) -> tuple[bytes, str]:
    _, picture = build(brief, artifact)
    if not picture:
        raise ValueError("there is no model to draw")
    return picture, "image/png"


def sources(_brief: Mapping[str, Any]) -> list[Source]:
    kit = kit_dir() / "modelkit"
    files = [("kit.md", "the kit's whole reference: shapes, joints, tests, what is checked", kit / "README.md")]
    files += [
        (f"example_{p.stem}.py", "a whole model that passes its checks", p)
        for p in sorted((kit / "examples").glob("*.py"))
    ]
    return [
        Source(
            name,
            why,
            path.read_text("utf-8"),
            provenance={"repo": "jburnhams/strata-agent", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()},
        )
        for name, why, path in files
    ]


VIEW = {
    "type": "object",
    "properties": {
        "azimuth": {"type": "number", "description": "degrees round from the front, towards the model's +X"},
        "elevation": {"type": "number", "description": "degrees above level; negative looks from below"},
        "pose": {"type": "object", "description": "joint name to radians or metres", "additionalProperties": True},
        "mode": {"type": "string", "enum": ["material", "clay", "parts"]},
    },
    "additionalProperties": False,
}


def extra_tools(sess: Session) -> list[ToolSpec]:
    def render_candidate(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        views = args.get("views")
        if sess.artifact is None:
            return ToolResult(text="write the program first", is_error=True)
        if not isinstance(views, list) or not 1 <= len(cast(list[Any], views)) <= 4:
            return ToolResult(text="pass 'views': one to four views", is_error=True)
        report, picture = build(sess.brief, sess.artifact, json.dumps(views, sort_keys=True))
        if not picture:
            return ToolResult(text=json.dumps(report.get("problems", [])), is_error=True)
        ref = artifacts.store_bytes(
            ctx.session,
            picture,
            kind="authoring_render",
            media_type="image/png",
            produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )
        text = json.dumps({"views": views, "facts": report.get("facts", {}), "render": f"artifact://{ref.sha256}"})
        return ToolResult(text=text, artifacts=[ref], image_refs=[ref.sha256])

    return [
        ToolSpec(
            name="render_candidate",
            description="Look at the current program's model from up to four angles, poses or modes (two to a row, in "
            "the order asked). Use it for the far side, the underside and each joint at both ends of its travel.",
            parameters={
                "type": "object",
                "properties": {"views": {"type": "array", "items": VIEW, "minItems": 1, "maxItems": 4}},
                "required": ["views"],
                "additionalProperties": False,
            },
            handler=render_candidate,
            read_only=True,
        )
    ]


KIND = register(
    Kind(
        name="asset_model",
        system_prompt=SYSTEM_PROMPT,
        criteria=[
            "It reads as the thing the brief asks for, at real size, from every side.",
            "Everything that moves on the real thing moves here, on the right axis and within real limits.",
        ],
        artifact_description='The whole program: {"code": "<model.py>"}.',
        artifact_schema={
            "type": "object",
            "properties": {"code": {"type": "string"}},
            "required": ["code"],
            "additionalProperties": False,
        },
        patch_description="Exact replacements in the program; each `old` occurs once.",
        patch_schema={
            "type": "object",
            "properties": {
                "edits": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"old": {"type": "string"}, "new": {"type": "string"}},
                        "required": ["old", "new"],
                    },
                }
            },
            "required": ["edits"],
        },
        shape_problems=shape_problems,
        apply_patch=apply_patch,
        code_checks=code_checks,
        render=render,
        sources=sources,
        prepare_brief=prepare_brief,
        extra_tools=extra_tools,
        record_result=record_result,
        default_models=lambda: {"author": "claude-code/sonnet"},
        code_mode="off",  # the program is the work: a second place to run code would only split it
    )
)
