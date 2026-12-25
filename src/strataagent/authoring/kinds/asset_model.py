"""The `asset_model` kind: a 3D model, with its joints, written as a program (docs/asset-models.md).

The approach and the tools are USDCraft's (https://github.com/NVlabs/USDCraft, Apache-2.0): write a program, compile and
check it, look at renders from any angle and pose, repair, finish. The prompt below is adapted from its generation task
(`usdcraft/generation/prompt.py`, Copyright (c) 2026 NVIDIA Corporation and affiliates, Apache-2.0) and rewritten for our
kit and this engine; its SDK is not used. The kit is strata-threedee's `modelkit`, named by the `model_kit_dir` setting.

The brief is `{"name": "swing", "brief": "what it is and what should move"}`; the artifact is `{"code": "<model.py>"}`.
The program is the model's own Python, so it is only ever run in a sandbox with no network, no home and the kit
read-only: eryx (CPython in WebAssembly) when `model_kit_dir` is a folder made by strata-threedee's `wheels/site.py`,
bubblewrap when it is a checkout with its `.venv`."""

import hashlib
import importlib
import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from strataagent import artifacts, settings
from strataagent.authoring.kind import Kind, Source, no_hiding, register
from strataagent.authoring.session import Session
from strataagent.tools import ToolContext, ToolResult, ToolSpec

TIMEOUT_S = 180  # a model is small; this is for a slow machine drawing four views
ERYX_TIMEOUT_S = 600  # WebAssembly is several times slower than native, and a busy machine slower again
ERYX_MEMORY = 2 << 30
# Run in the eryx sandbox, with the views (JSON, or "") set before it.
ERYX_BUILD = """
import json
from pathlib import Path
from modelkit.__main__ import run
from modelkit.look import views_from
run(Path("/work/model.py"), Path("/work/out"), views_from(json.loads(VIEWS)) if VIEWS else None)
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
2. `write` the whole program as {"code": "..."}. It defines `build() -> Model` and `tests(t)`. In `tests`, pose each
   joint and check what a person would check: the lid lifts, the wheel stays on its axle, the drawer comes forward.
3. Every write or edit is compiled and checked at once, and you are shown four views. `code_problems` are real defects:
   read each, fix the cause in the program. `allow_overlap` and `allow_loose` are for a fit that is real (an axle through
   a hub), with the reason, never to silence a fault.
4. Look. Use `render_candidate` to see the far side, the underside, each joint at both ends of its travel, `parts` mode to
   see that each part is what you named, and `clay` to judge form without colour. Fix what a person would notice: wrong
   proportions, gaps, floating or sunk parts, a shape that does not read as the thing, a joint that swings through
   another part. Passing the checks does not show it looks right or works.
5. Prefer `edit` for a repair. When it is right, call `Complete`, saying what you looked at, what you corrected and what
   the asset does not simulate (soft parts, chains, gears: the kit has rigid parts and simple joints only).
""" + no_hiding(
    "Do not delete or shrink a part, drop a joint, widen an allowance or weaken a test only so that a check passes."
)


def kit_dir() -> Path:
    raw = settings.model_kit_dir()
    if not raw:
        raise ValueError(
            "asset_model needs the model kit: set model_kit_dir to a strata-threedee checkout after `uv sync`."
        )
    kit = Path(raw).expanduser().resolve()
    if not (kit / "modelkit").is_dir() or ((kit / "pyproject.toml").exists() and in_eryx(kit)):
        raise ValueError(
            f"{kit} is neither a folder made by strata-threedee's `wheels/site.py` "
            "nor a checkout with its .venv (run `uv sync` there)."
        )
    return kit


def in_eryx(kit: Path) -> bool:
    return not (kit / ".venv" / "bin" / "python").exists()


@lru_cache(maxsize=2)
def _factory(kit: Path) -> Any:
    """The interpreter with the kit's compiled packages loaded, made once: making it takes far longer than using it.
    trimesh is left out so that `modelkit` can stand in for bz2 before anything imports networkx."""
    try:
        eryx: Any = importlib.import_module("eryx")
    except ImportError as e:
        raise ValueError("asset_model runs the model's program in eryx: `uv sync --extra engines`.") from e
    modules = [m for m in ("numpy", "manifold3d", "fcl", "PIL.Image") if (kit / m.split(".")[0]).exists()]
    return eryx.SandboxFactory(site_packages=str(kit), imports=modules)


def _run_eryx(kit: Path, work: Path, views: str) -> str:
    """Builds `work/model.py` into `work/out`; what stopped it, or ""."""
    factory = _factory(kit)
    eryx: Any = importlib.import_module("eryx")
    limits = eryx.ResourceLimits(execution_timeout_ms=ERYX_TIMEOUT_S * 1000, max_memory_bytes=ERYX_MEMORY)
    box = factory.create_sandbox(volumes=[(str(work), "/work", False)], resource_limits=limits)
    try:
        box.execute(f"VIEWS = {views!r}\n{ERYX_BUILD}")
    except Exception as e:  # a timeout, too much memory, or the program ending the interpreter
        return "\n".join(str(e).strip().splitlines()[-4:])
    return ""


def _run_bwrap(kit: Path, work: Path, views: str) -> str:
    try:
        ran = subprocess.run(  # noqa: S603 - fixed argv; only model.py's text is the model's
            sandbox(kit, work, views), capture_output=True, text=True, timeout=TIMEOUT_S, check=False
        )
    except subprocess.TimeoutExpired:
        return f"it ran longer than {TIMEOUT_S} s"
    return "\n".join(ran.stderr.strip().splitlines()[-4:]) or f"it stopped with exit {ran.returncode}"


def _follow(path: Path, bound: list[Path]) -> list[str]:
    """The `--symlink` arguments that make the way to `path`'s real file exist inside the sandbox. uv links a venv's Python
    through an alias folder (cpython-3.13 -> cpython-3.13.x), so binding the real folder alone is not enough."""
    links: list[str] = []
    for _ in range(40):  # the kernel's own limit on a chain of links
        link = next((p for p in [*reversed(path.parents), path] if p.is_symlink()), None)
        if link is None:
            break
        target = os.readlink(link)
        if not any(link.is_relative_to(folder) for folder in bound):  # a link inside a bound folder is already there
            links += ["--symlink", target, str(link)]
        path = Path(os.path.normpath(link.parent / target)) / path.relative_to(link)
    return links


def sandbox(kit: Path, work: Path, views: str) -> list[str]:
    """The argv that builds `work/model.py` into `work/out`. Only the kit, its venv and that venv's Python are visible."""
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise ValueError("asset_model runs the model's program only inside bubblewrap, which is not installed.")
    python = kit / ".venv" / "bin" / "python"
    # /etc/alternatives: a system Python is often linked through it.
    readable = [Path("/usr"), Path("/etc/alternatives"), kit / "modelkit", kit / "src", kit / ".venv"]
    links: list[str] = []
    for name in ("bin", "sbin", "lib", "lib32", "lib64"):
        path = Path("/") / name
        if path.is_symlink():
            links += ["--symlink", os.readlink(path), str(path)]
        elif path.is_dir():
            readable.append(path)
    system = [Path("/") / n for n in ("bin", "sbin", "lib", "lib32", "lib64")]
    real = python.resolve()
    if not any(real.is_relative_to(folder) for folder in (*readable, *system)):
        # Where uv keeps the interpreter the venv links to. Never "/": for one that shallow, only the file itself.
        readable.append(real.parents[1] if len(real.parents) > 2 else real)
    # Followed only once everything bound is known: a link cannot be made inside a read-only bind.
    links += _follow(python, [*readable, *system])
    binds = [a for p in readable if p.exists() for a in ("--ro-bind", str(p), str(p))]
    extra = ["--views", views] if views else []
    return [
        bwrap,
        *["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"],  # noqa: S108 - first, or it would hide a kit under /tmp
        *binds,
        *links,
        *["--bind", str(work), "/work"],
        *["--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--chdir", "/work"],
        *["--setenv", "PYTHONPATH", str(kit), "--setenv", "HOME", "/tmp", "--setenv", "LC_ALL", "C.UTF-8"],  # noqa: S108
        *[str(python), "-m", "modelkit", "model.py", "--out", "out", *extra],
    ]


@lru_cache(maxsize=8)
def _build(kit: Path, code: str, views: str) -> tuple[dict[str, Any], bytes]:
    with tempfile.TemporaryDirectory(prefix="strata-model-") as scratch:
        work = Path(scratch)
        (work / "model.py").write_text(code, "utf-8")
        stopped = (_run_eryx if in_eryx(kit) else _run_bwrap)(kit, work, views)
        report = work / "out" / "report.json"
        # The program could write in `work`: a link left there must not be read from out here.
        if not report.is_file() or report.is_symlink():
            return {"ok": False, "problems": [f"the program could not be run: {stopped}"]}, b""
        picture = work / "out" / "look.png"
        drawn = picture.is_file() and not picture.is_symlink()
        return json.loads(report.read_text("utf-8")), picture.read_bytes() if drawn else b""


def build(artifact: Any, views: str = "") -> tuple[dict[str, Any], bytes]:
    """The kit's report on the program and the picture it drew (empty when the model could not be built)."""
    return _build(kit_dir(), str(cast(dict[str, Any], artifact).get("code", "")), views)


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


def code_checks(_brief: Mapping[str, Any], artifact: Any) -> list[tuple[str, str]]:
    report, _ = build(artifact)
    out = [("model", str(p)) for p in report.get("problems", [])]
    return out + [("test", str(t)) for t in report.get("failed_tests", [])]


def render(_brief: Mapping[str, Any], artifact: Any) -> tuple[bytes, str]:
    _, picture = build(artifact)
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
            provenance={"repo": "jburnhams/strata-threedee", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()},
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
        report, picture = build(sess.artifact, json.dumps(views, sort_keys=True))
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
        extra_tools=extra_tools,
        default_models=lambda: {"author": "claude-code/sonnet"},
        code_mode="off",  # the program is the work: a second place to run code would only split it
    )
)
