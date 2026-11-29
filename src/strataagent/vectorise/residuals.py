"""Selective residual analysis and classification (§13 of research spec).

Distinguishes explained boundary variation and incidental scan noise (which should be tolerated/ignored rather
than literally traced) from genuine missing structure or excess geometry."""

import io
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from strata_python.contracts import ApiModel

from strataagent.vectorise.fitters import extract_regions

ResidualCategory = Literal[
    "explained_boundary",
    "missing_structure",
    "excess_geometry",
    "incidental_noise",
    "ambiguous",
]
ResidualAction = Literal["ignore", "refit", "fallback", "ask_agent"]


class ResidualRecord(ApiModel):
    """One classified connected residual component between source ink and rendered vector."""

    id: str
    bbox: tuple[int, int, int, int]
    area_px: int
    sign: Literal["missing", "excess"]
    category: ResidualCategory
    confidence: float
    reason: str
    action: ResidualAction


def _dilate(mask: NDArray[np.bool_], radius: int) -> NDArray[np.bool_]:
    """Square morphological dilation by `radius` pixels in pure NumPy."""
    out = mask.copy()
    h, w = mask.shape
    for _ in range(max(0, radius)):
        cur = out.copy()
        if h > 1:
            out[1:, :] |= cur[:-1, :]
            out[:-1, :] |= cur[1:, :]
        if w > 1:
            out[:, 1:] |= cur[:, :-1]
            out[:, :-1] |= cur[:, 1:]
    return out


def _png_ink_mask(png_bytes: bytes, *, threshold: float, size: tuple[int, int] | None = None) -> NDArray[np.bool_]:
    with Image.open(io.BytesIO(png_bytes)) as im:
        gray = im.convert("L")
        if size is not None and gray.size != size:
            gray = gray.resize(size, Image.Resampling.LANCZOS)
        arr = np.asarray(gray, dtype=np.float32) / 255.0
    return (1.0 - arr) >= threshold


def classify_residuals(
    source_png: bytes,
    rendered_png: bytes,
    *,
    ink_threshold: float = 0.5,
    noise_max_px: int = 6,
    tolerance_px: int = 2,
) -> list[ResidualRecord]:
    """Classify missing (`E > 0`) and excess (`E < 0`) residual components relative to rendered geometry."""
    src_mask = _png_ink_mask(source_png, threshold=ink_threshold)
    h, w = src_mask.shape
    ren_mask = _png_ink_mask(rendered_png, threshold=ink_threshold, size=(w, h))

    missing_mask = src_mask & ~ren_mask
    excess_mask = ~src_mask & ren_mask

    ren_band = _dilate(ren_mask, tolerance_px)
    src_band = _dilate(src_mask, tolerance_px)
    ren_touch = _dilate(ren_mask, 1)
    src_touch = _dilate(src_mask, 1)

    records: list[ResidualRecord] = []
    idx = 0

    for sign_label, rmask, band, touch in (
        ("missing", missing_mask, ren_band, ren_touch),
        ("excess", excess_mask, src_band, src_touch),
    ):
        sign: Literal["missing", "excess"] = "missing" if sign_label == "missing" else "excess"
        for reg in extract_regions(rmask, min_pixels=1):
            idx += 1
            rx, ry, rw, rh = reg.bbox
            band_crop = band[ry : ry + rh, rx : rx + rw]
            touch_crop = touch[ry : ry + rh, rx : rx + rw]
            inside_band = int(np.logical_and(reg.local_mask, band_crop).sum())
            touches_existing = bool(np.logical_and(reg.local_mask, touch_crop).any())
            band_share = inside_band / max(1, reg.pixel_count)

            if reg.pixel_count <= noise_max_px and not touches_existing and band_share < 0.25:
                cat: ResidualCategory = "incidental_noise"
                action: ResidualAction = "ignore"
                conf = 0.85
                reason = f"Isolated {reg.pixel_count}px speck detached from reconstructed strokes."
            elif band_share >= 0.85 and touches_existing:
                cat = "explained_boundary"
                action = "ignore"
                conf = round(band_share, 2)
                reason = f"{int(band_share * 100)}% of pixels lie within {tolerance_px}px of and adjoin existing ink."
            elif sign == "missing":
                if reg.pixel_count >= 20:
                    cat = "missing_structure"
                    action = "fallback"
                    conf = 0.8
                    reason = f"Coherent unexplained ink ({reg.pixel_count}px) outside {tolerance_px}px tolerance band."
                else:
                    cat = "ambiguous"
                    action = "ask_agent"
                    conf = 0.5
                    reason = f"Small unexplained mark ({reg.pixel_count}px); could be intentional detail or noise."
            else:
                cat = "excess_geometry"
                action = "refit"
                conf = 0.75
                reason = f"Unsupported rendered ink ({reg.pixel_count}px) outside source tolerance band."

            records.append(
                ResidualRecord(
                    id=f"res_{idx:03d}",
                    bbox=reg.bbox,
                    area_px=reg.pixel_count,
                    sign=sign,
                    category=cat,
                    confidence=conf,
                    reason=reason,
                    action=action,
                )
            )
    return records
