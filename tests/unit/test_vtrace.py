from __future__ import annotations

import io

from PIL import Image, ImageDraw

from strataagent.vectorise.backends import VTracerAdapter
from strataagent.vectorise.vtrace import trace_png


def _square_png() -> bytes:
    image = Image.new("RGB", (32, 32), "white")
    ImageDraw.Draw(image).rectangle((8, 8, 23, 23), fill="black")
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def test_trace_png_makes_svg_with_the_old_colormode_spelling():
    for mode in ("binary", "color"):
        svg = trace_png(_square_png(), colormode=mode, mode="spline", filter_speckle=1)
        assert svg.lstrip().startswith("<?xml") or "<svg" in svg
        assert "<path" in svg


def test_every_vtracer_preset_traces():
    adapter = VTracerAdapter()
    for preset in adapter.presets():
        assert "<svg" in adapter.trace(_square_png(), preset.params), preset.name


def test_clustering_wins_over_colormode():
    svg = trace_png(_square_png(), colormode="color", clustering="binary")
    assert "<path" in svg
