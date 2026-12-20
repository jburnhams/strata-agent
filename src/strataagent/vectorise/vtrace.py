"""Tracing with vtracer, kept apart so the backends and the fitters can both use it."""

from __future__ import annotations

from typing import Any

import vtracer  # pyright: ignore[reportMissingTypeStubs]


def trace_png(source_png: bytes, **params: Any) -> str:
    """Trace PNG bytes to SVG with vtracer's `Config` API (vtracer 1.0 dropped `convert_raw_image_to_svg`).

    The presets keep their old `colormode` spelling (recorded in earlier runs); it maps to vtracer's `clustering`.
    """
    options = dict(params)
    mode = options.pop("colormode", None)
    if mode is not None and "clustering" not in options:
        options["clustering"] = "binary" if mode == "binary" else "color-cluster"
    return vtracer.convert_bytes(source_png, vtracer.Config(**options), format="png")
