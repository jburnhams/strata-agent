"""Stratified synthetic known-vector starter corpus and raster fixture importer (§18 of research spec)."""

import io
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageFilter

from strataagent.vectorise.render import render_svg_to_png


@dataclass(frozen=True)
class SyntheticFixture:
    """One known-vector fixture with ground-truth SVG and scan degradation settings."""

    name: str
    stratum: str
    description: str
    width: int
    height: int
    svg: str
    blur_radius: float = 0.4
    noise_sigma: float = 4.0
    seed: int = 0


def _hatch_lines() -> str:
    lines: list[str] = []
    for offset in range(-180, 260, 14):
        lines.append(f'<line x1="{offset}" y1="40" x2="{offset + 140}" y2="216" stroke="#111" stroke-width="2.2" />')
    return "\n  ".join(lines)


STARTER_FIXTURES: tuple[SyntheticFixture, ...] = (
    SyntheticFixture(
        name="junction_cross",
        stratum="line_art",
        description="Intersecting strokes and T-junctions testing topology preservation",
        width=256,
        height=256,
        svg="""<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <rect width="256" height="256" fill="#ffffff"/>
  <path d="M 32 48 C 96 48 160 208 224 208" fill="none" stroke="#111" stroke-width="5" stroke-linecap="round"/>
  <path d="M 32 208 C 96 208 160 48 224 48" fill="none" stroke="#111" stroke-width="5" stroke-linecap="round"/>
  <line x1="128" y1="24" x2="128" y2="232" stroke="#111" stroke-width="4" stroke-linecap="round"/>
  <line x1="40" y1="128" x2="128" y2="128" stroke="#111" stroke-width="4" stroke-linecap="round"/>
</svg>""",
        seed=1,
    ),
    SyntheticFixture(
        name="near_parallel",
        stratum="line_art",
        description="Close parallel strokes testing tolerance-band collapse",
        width=256,
        height=256,
        svg="""<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <rect width="256" height="256" fill="#ffffff"/>
  <path d="M 28 76 Q 128 36 228 76" fill="none" stroke="#111" stroke-width="4" stroke-linecap="round"/>
  <path d="M 28 92 Q 128 52 228 92" fill="none" stroke="#111" stroke-width="3.5" stroke-linecap="round"/>
  <path d="M 28 156 Q 128 196 228 156" fill="none" stroke="#111" stroke-width="4" stroke-linecap="round"/>
  <path d="M 28 172 Q 128 212 228 172" fill="none" stroke="#111" stroke-width="3.5" stroke-linecap="round"/>
</svg>""",
        seed=2,
    ),
    SyntheticFixture(
        name="hatch_patch",
        stratum="engraving",
        description="Regular diagonal engraving hatching clipped inside a framed patch",
        width=256,
        height=256,
        svg=f"""<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <rect width="256" height="256" fill="#ffffff"/>
  <defs><clipPath id="patch"><rect x="36" y="40" width="184" height="176" rx="12"/></clipPath></defs>
  <g clip-path="url(#patch)">
  {_hatch_lines()}
  </g>
  <rect x="36" y="40" width="184" height="176" rx="12" fill="none" stroke="#111" stroke-width="4"/>
</svg>""",
        seed=3,
    ),
    SyntheticFixture(
        name="circle_and_arc",
        stratum="diagram",
        description="Clean geometric primitives: frame, concentric circle, and arc",
        width=256,
        height=256,
        svg="""<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <rect width="256" height="256" fill="#ffffff"/>
  <rect x="24" y="24" width="208" height="208" fill="none" stroke="#111" stroke-width="4"/>
  <circle cx="128" cy="128" r="72" fill="none" stroke="#111" stroke-width="5"/>
  <circle cx="128" cy="128" r="28" fill="#111"/>
  <path d="M 76 180 A 74 74 0 0 1 180 76" fill="none" stroke="#111" stroke-width="3"/>
</svg>""",
        seed=4,
    ),
    SyntheticFixture(
        name="dots_and_specks",
        stratum="botanical",
        description="Intentional stipple dots and thin stem testing noise vs. feature preservation",
        width=256,
        height=256,
        svg="""<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <rect width="256" height="256" fill="#ffffff"/>
  <path d="M 60 220 C 90 150 150 110 196 44" fill="none" stroke="#111" stroke-width="4.5" stroke-linecap="round"/>
  <circle cx="96" cy="96" r="5" fill="#111"/>
  <circle cx="116" cy="78" r="4.5" fill="#111"/>
  <circle cx="152" cy="148" r="5.5" fill="#111"/>
  <circle cx="176" cy="134" r="4" fill="#111"/>
  <circle cx="132" cy="176" r="5" fill="#111"/>
</svg>""",
        seed=5,
    ),
    SyntheticFixture(
        name="nested_holes",
        stratum="ornament",
        description="Filled ornament with nested holes testing contour winding and topology",
        width=256,
        height=256,
        svg="""<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <rect width="256" height="256" fill="#ffffff"/>
  <path d="M 128 24 L 232 128 L 128 232 L 24 128 Z" fill="#111"/>
  <circle cx="128" cy="128" r="56" fill="#ffffff"/>
  <polygon points="128,84 166,152 90,152" fill="#111"/>
  <circle cx="128" cy="132" r="14" fill="#ffffff"/>
</svg>""",
        seed=6,
    ),
)


def simulate_scan(png_bytes: bytes, *, blur_radius: float = 0.4, noise_sigma: float = 4.0, seed: int = 0) -> bytes:
    """Apply deterministic mild scan degradation (optical blur + paper/sensor grain) to a clean render."""
    with Image.open(io.BytesIO(png_bytes)) as im:
        rgb = im.convert("RGB")
        if blur_radius > 0:
            rgb = rgb.filter(ImageFilter.GaussianBlur(radius=blur_radius))
        arr = np.asarray(rgb, dtype=np.float32)
        if noise_sigma > 0:
            rng = np.random.default_rng(seed)
            noise = rng.normal(0.0, noise_sigma, size=arr.shape).astype(np.float32)
            arr = np.minimum(255.0, np.maximum(0.0, arr + noise))
        out = io.BytesIO()
        Image.fromarray(arr.astype(np.uint8), mode="RGB").save(out, format="PNG", optimize=True)
        return out.getvalue()


def render_fixture_raster(fixture: SyntheticFixture) -> bytes:
    """Render one synthetic fixture SVG and apply its deterministic scan simulation."""
    clean = render_svg_to_png(fixture.svg, width=fixture.width, height=fixture.height)
    return simulate_scan(clean, blur_radius=fixture.blur_radius, noise_sigma=fixture.noise_sigma, seed=fixture.seed)
