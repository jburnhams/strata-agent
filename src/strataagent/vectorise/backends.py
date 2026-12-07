"""Interchangeable Phase 1 baseline tracer adapters (VTracer, Potrace, AutoTrace, Inkvec)."""

import io
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Protocol

import vtracer  # pyright: ignore[reportMissingTypeStubs]
from PIL import Image
from strata_python.contracts import ApiModel

from strataagent.vectorise.arm_b import run_arm_b
from strataagent.vectorise.scene import PolicyName


class TracerPreset(ApiModel):
    """Named parameter preset for one vectorisation backend."""

    name: str
    params: dict[str, Any]


class BackendInfo(ApiModel):
    """Phase 0 backend audit entry describing availability, version, and presets."""

    name: str
    available: bool
    version: str | None = None
    presets: list[TracerPreset]


class TracerAdapter(Protocol):
    """Common adapter interface for conventional and specialist vectorisation backends."""

    name: str

    def available(self) -> bool: ...

    def version(self) -> str | None: ...

    def presets(self) -> list[TracerPreset]: ...

    def trace(self, source_png: bytes, params: dict[str, Any]) -> str: ...


def _cmd_version(exe: str, flag: str = "--version") -> str | None:
    try:
        proc = subprocess.run([exe, flag], capture_output=True, text=True, timeout=5, check=False)  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return None
    text = (proc.stdout or proc.stderr).strip()
    return text.splitlines()[0].strip() if text else None


class VTracerAdapter:
    """Rust VTracer (R02) via prebuilt Python wheel — always available across Linux/macOS/Windows."""

    name = "vtracer"

    def available(self) -> bool:
        return True

    def version(self) -> str | None:
        from importlib.metadata import version

        return f"vtracer {version('vtracer')}"

    def presets(self) -> list[TracerPreset]:
        return [
            TracerPreset(
                name="default",
                params={"colormode": "binary", "mode": "spline", "filter_speckle": 4, "corner_threshold": 60},
            ),
            TracerPreset(
                name="tight",
                params={
                    "colormode": "binary",
                    "mode": "spline",
                    "filter_speckle": 1,
                    "corner_threshold": 45,
                    "length_threshold": 3.5,
                },
            ),
            TracerPreset(
                name="smooth",
                params={
                    "colormode": "binary",
                    "mode": "spline",
                    "filter_speckle": 8,
                    "corner_threshold": 75,
                    "length_threshold": 6.0,
                },
            ),
        ]

    def trace(self, source_png: bytes, params: dict[str, Any]) -> str:
        return vtracer.convert_raw_image_to_svg(source_png, img_format="png", **params)


class PotraceAdapter:  # pragma: no cover - POSIX tool; the Linux leg runs it, Windows has none of these binaries
    """Selinger's Potrace (R01) via `potrace` CLI on PATH."""

    name = "potrace"

    def available(self) -> bool:
        return shutil.which("potrace") is not None

    def version(self) -> str | None:
        exe = shutil.which("potrace")
        return _cmd_version(exe) if exe else None

    def presets(self) -> list[TracerPreset]:
        return [
            TracerPreset(name="default", params={"turdsize": 2, "alphamax": 1.0, "opttolerance": 0.2}),
            TracerPreset(name="tight", params={"turdsize": 1, "alphamax": 0.6, "opttolerance": 0.05}),
            TracerPreset(name="smooth", params={"turdsize": 6, "alphamax": 1.2, "opttolerance": 0.5}),
        ]

    def trace(self, source_png: bytes, params: dict[str, Any]) -> str:
        exe = shutil.which("potrace")
        if exe is None:
            raise RuntimeError("potrace is not installed on PATH.")
        # Potrace takes PBM/PGM/BMP; convert to 1-bit PBM deterministically at threshold 128.
        with Image.open(io.BytesIO(source_png)) as im:
            gray = im.convert("L")
            w, h = gray.size
            pbm = gray.point([0 if i < 128 else 255 for i in range(256)], mode="1")
            buf = io.BytesIO()
            pbm.save(buf, format="PPM")
            pbm_bytes = buf.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            in_path = Path(tmp) / "in.pbm"
            out_path = Path(tmp) / "out.svg"
            in_path.write_bytes(pbm_bytes)
            cmd = [
                exe,
                "-s",
                "-W",
                f"{w}pt",
                "-H",
                f"{h}pt",
                "-t",
                str(int(params.get("turdsize", 2))),
                "-a",
                str(float(params.get("alphamax", 1.0))),
                "-O",
                str(float(params.get("opttolerance", 0.2))),
                "-o",
                str(out_path),
                str(in_path),
            ]
            subprocess.run(cmd, check=True, capture_output=True, timeout=30)  # noqa: S603
            # Potrace writes `width="256.000000pt"`; resvg-py rejects `pt` sizes ("SVG has an invalid size"), and the
            # viewBox already maps one unit to one source pixel, so the unitless size is the same picture.
            return re.sub(r'(width|height)="([0-9.]+)pt"', r'\1="\2"', out_path.read_text(encoding="utf-8"))


class AutoTraceAdapter:  # pragma: no cover - POSIX tool; the Linux leg runs it, Windows has none of these binaries
    """AutoTrace (R03) via `autotrace` CLI on PATH (outline & centerline modes)."""

    name = "autotrace"

    def available(self) -> bool:
        return shutil.which("autotrace") is not None

    def version(self) -> str | None:
        exe = shutil.which("autotrace")
        return _cmd_version(exe) if exe else None

    def presets(self) -> list[TracerPreset]:
        return [
            TracerPreset(name="outline", params={"centerline": False}),
            TracerPreset(name="centerline", params={"centerline": True}),
        ]

    def trace(self, source_png: bytes, params: dict[str, Any]) -> str:
        exe = shutil.which("autotrace")
        if exe is None:
            raise RuntimeError("autotrace is not installed on PATH.")
        with tempfile.TemporaryDirectory() as tmp:
            in_path = Path(tmp) / "in.png"
            out_path = Path(tmp) / "out.svg"
            in_path.write_bytes(source_png)
            cmd = [exe, "--output-format", "svg", "--output-file", str(out_path)]
            if params.get("centerline"):
                cmd.append("--centerline")
            cmd.append(str(in_path))
            subprocess.run(cmd, check=True, capture_output=True, timeout=30)  # noqa: S603
            return out_path.read_text(encoding="utf-8")


class InkvecAdapter:  # pragma: no cover - POSIX tool; the Linux leg runs it, Windows has none of these binaries
    """Inkvec (R16) via `inkvec` CLI on PATH."""

    name = "inkvec"

    def available(self) -> bool:
        return shutil.which("inkvec") is not None

    def version(self) -> str | None:
        exe = shutil.which("inkvec")
        return _cmd_version(exe) if exe else None

    def presets(self) -> list[TracerPreset]:
        return [TracerPreset(name="default", params={})]

    def trace(self, source_png: bytes, params: dict[str, Any]) -> str:
        exe = shutil.which("inkvec")
        if exe is None:
            raise RuntimeError("inkvec is not installed on PATH.")
        with tempfile.TemporaryDirectory() as tmp:
            in_path = Path(tmp) / "in.png"
            out_path = Path(tmp) / "out.svg"
            in_path.write_bytes(source_png)
            subprocess.run([exe, str(in_path), "-o", str(out_path)], check=True, capture_output=True, timeout=30)  # noqa: S603
            return out_path.read_text(encoding="utf-8")


class ArmBAdapter:
    """Arm B deterministic hybrid controller (geometric fitters + selective residuals + local contour fallback)."""

    name = "arm_b"

    def available(self) -> bool:
        return True

    def version(self) -> str | None:
        return "arm-b-v1"

    def presets(self) -> list[TracerPreset]:
        return [
            TracerPreset(name="clean", params={"policy": "clean"}),
            TracerPreset(name="facsimile", params={"policy": "facsimile"}),
            TracerPreset(name="abstract", params={"policy": "abstract"}),
        ]

    def trace(self, source_png: bytes, params: dict[str, Any]) -> str:
        raw_policy = str(params.get("policy", "clean"))
        policy: PolicyName = raw_policy if raw_policy in ("clean", "facsimile", "abstract") else "clean"  # pyright: ignore[reportAssignmentType]
        return run_arm_b(source_png, policy=policy).svg


ALL_ADAPTERS: tuple[TracerAdapter, ...] = (
    VTracerAdapter(),
    PotraceAdapter(),
    AutoTraceAdapter(),
    InkvecAdapter(),
    ArmBAdapter(),
)


def get_backend(name: str) -> TracerAdapter:
    """Look up a registered tracer adapter by name, raising KeyError if unknown."""
    for adapter in ALL_ADAPTERS:
        if adapter.name == name:
            return adapter
    raise KeyError(f"Unknown vectorisation backend {name!r}.")


def list_backends() -> list[BackendInfo]:
    """Return Phase 0 availability and version audit for all registered backends."""
    return [
        BackendInfo(
            name=a.name,
            available=a.available(),
            version=a.version() if a.available() else None,
            presets=a.presets(),
        )
        for a in ALL_ADAPTERS
    ]
