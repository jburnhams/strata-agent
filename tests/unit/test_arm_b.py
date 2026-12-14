"""Unit tests for M3b: SceneGraph, geometric fitters, selective residual classifier, and Arm B controller."""

import io
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from sqlalchemy.orm import Session
from strata_python.svg import guard as svg_guard
from strata_python.svg import render

from strataagent.vectorise import arm_b, backends, corpus, fitters, residuals, scene, sweep


def _png_from_mask(mask: np.ndarray) -> bytes:
    h, w = mask.shape
    rgb = np.full((h, w, 3), 255, dtype=np.uint8)
    rgb[mask] = (17, 17, 17)
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def test_scene_graph_compilation_and_param_counts():
    sg = scene.SceneGraph(
        version=1,
        width=128,
        height=128,
        policy="clean",
        components=[
            scene.SceneComponent(
                id="c_line",
                z_order=0,
                kind="line",
                bbox=(10, 10, 80, 4),
                params={"x1": 10, "y1": 12, "x2": 90, "y2": 12},
                stroke="#111",
                stroke_width=3.0,
            ),
            scene.SceneComponent(
                id="c_disk",
                z_order=1,
                kind="circle",
                bbox=(20, 20, 20, 20),
                params={"cx": 30, "cy": 30, "r": 10, "filled": True},
                fill="#111",
                stroke=None,
            ),
            scene.SceneComponent(
                id="c_ring",
                z_order=2,
                kind="circle",
                bbox=(40, 40, 40, 40),
                params={"cx": 60, "cy": 60, "r": 18, "filled": False},
                fill=None,
                stroke="#111",
                stroke_width=3.0,
            ),
            scene.SceneComponent(
                id="c_rect_f",
                z_order=3,
                kind="rect",
                bbox=(5, 50, 20, 20),
                params={"x": 5, "y": 50, "w": 20, "h": 20, "filled": True},
                fill="#111",
                stroke=None,
            ),
            scene.SceneComponent(
                id="c_rect_s",
                z_order=4,
                kind="rect",
                bbox=(5, 80, 30, 20),
                params={"x": 5, "y": 80, "w": 30, "h": 20, "filled": False},
                fill=None,
                stroke="#111",
                stroke_width=2.0,
            ),
            scene.SceneComponent(
                id="c_ell",
                z_order=5,
                kind="ellipse",
                bbox=(70, 80, 30, 16),
                params={"cx": 85, "cy": 88, "rx": 15, "ry": 8, "filled": False},
                fill=None,
                stroke="#111",
                stroke_width=2.0,
            ),
            scene.SceneComponent(
                id="c_poly",
                z_order=6,
                kind="polyline",
                bbox=(90, 10, 20, 20),
                params={"points": [[90, 10], [100, 20], [110, 10]]},
                fill=None,
                stroke="#111",
                stroke_width=2.0,
            ),
            scene.SceneComponent(
                id="c_fb",
                z_order=7,
                kind="fallback_svg",
                bbox=(0, 0, 10, 10),
                params={"offset_x": 0, "offset_y": 0, "paths": [{"d": "M 1 1 L 5 5 Z"}], "segment_count": 3},
                fill="#111",
                stroke=None,
            ),
        ],
    )
    svg = scene.compile_scene_to_svg(sg)
    comp = svg_guard.validate_and_measure_svg(svg)
    assert comp.primitive_count >= 7
    assert comp.path_count == 1
    assert scene.scene_param_count(sg) > 30


def test_fitters_recover_line_circle_and_rect_primitives():
    # Filled circle + line + filled rect in one image
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160">'
        '<rect width="160" height="160" fill="#fff"/>'
        '<circle cx="40" cy="40" r="18" fill="#111"/>'
        '<rect x="100" y="20" width="40" height="30" fill="#111"/>'
        '<line x1="20" y1="100" x2="140" y2="145" stroke="#111" stroke-width="6" stroke-linecap="round"/>'
        "</svg>"
    )
    png = render.render_svg_to_png(svg, width=160, height=160)
    res = arm_b.run_arm_b(png, policy="clean")
    kinds = {c.kind for c in res.scene.components}
    assert "circle" in kinds
    assert "rect" in kinds
    assert "line" in kinds
    assert res.primitive_count == 3
    assert res.metrics.foreground_iou > 0.85
    assert fitters.estimate_mean_width(np.zeros((8, 8), dtype=np.bool_)) == 0.0
    box = np.zeros((16, 16), dtype=np.bool_)
    box[4:12, 4:12] = True
    assert fitters.estimate_mean_width(box) > 2.0


def test_selective_residual_classifier_separates_noise_boundary_missing_and_excess():
    src = np.zeros((128, 128), dtype=np.bool_)
    ren = np.zeros((128, 128), dtype=np.bool_)

    # Shared bar with 1px boundary shift (explained_boundary)
    src[20:28, 10:60] = True
    ren[21:29, 10:60] = True

    # Isolated 2x2 speck (incidental_noise)
    src[5:7, 110:112] = True

    # Large missing block (missing_structure)
    src[70:90, 20:40] = True

    # Small unexplained 10px mark (ambiguous)
    src[100:102, 100:105] = True

    # Unsupported excess block (excess_geometry)
    ren[70:85, 80:95] = True

    recs = residuals.classify_residuals(_png_from_mask(src), _png_from_mask(ren))
    cats = {r.category for r in recs}
    assert "incidental_noise" in cats
    assert "explained_boundary" in cats
    assert "missing_structure" in cats
    assert "ambiguous" in cats
    assert "excess_geometry" in cats

    # A separate parallel stroke 2px away from a rendered stroke must NOT be swallowed as explained_boundary
    p_src = np.zeros((64, 64), dtype=np.bool_)
    p_ren = np.zeros((64, 64), dtype=np.bool_)
    p_src[20, 10:50] = True
    p_src[22, 10:50] = True  # separate parallel 1px stroke, 2px away
    p_ren[20, 10:50] = True
    p_recs = residuals.classify_residuals(_png_from_mask(p_src), _png_from_mask(p_ren))
    assert len(p_recs) == 1
    assert p_recs[0].category == "missing_structure"

    # A 7px stroke is preserved under clean and facsimile policies rather than dropped
    small = np.zeros((64, 64), dtype=np.bool_)
    small[30, 20:27] = True
    res_small = arm_b.run_arm_b(_png_from_mask(small), policy="facsimile")
    assert len(res_small.scene.components) == 1


def test_arm_b_beats_or_matches_fixtures_and_runs_in_sweep(db_session: Session, tmp_path: Path):
    # dots_and_specks has 5 circles + 1 curved stem: Arm B recovers circles as primitives and falls back on stem
    dots_png = corpus.render_fixture_raster(corpus.STARTER_FIXTURES[4])
    res = arm_b.run_arm_b(dots_png, policy="clean")
    assert res.primitive_count >= 4
    assert res.metrics.foreground_iou > 0.75

    # circle_and_arc: Arm B recovers frame/circles as primitives
    circ_png = corpus.render_fixture_raster(corpus.STARTER_FIXTURES[3])
    res_c = arm_b.run_arm_b(circ_png, policy="clean")
    assert res_c.primitive_count >= 2
    assert res_c.metrics.foreground_iou > 0.75

    # End-to-end through ArmBAdapter and baseline sweep Pareto comparison
    adapter = backends.get_backend("arm_b")
    assert adapter.available()
    assert adapter.version() == "arm-b-v1"
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    circle_item = next(i for i in items if i.name == "circle_and_arc")
    detail = sweep.run_baseline_sweep(db_session, circle_item.id, backends=["vtracer", "arm_b"], root=tmp_path)
    assert len(detail.candidates) == 6
    assert any(c.backend == "arm_b" for c in detail.candidates)
    assert any(c.pareto for c in detail.candidates)


def test_split_region_strokes_and_potrace_fallback():
    # A '+' cross is one connected component; split_region_strokes separates it into 2 crossing strokes.
    cross = np.zeros((96, 96), dtype=np.bool_)
    cross[44:52, 12:84] = True  # horizontal bar
    cross[12:84, 44:52] = True  # vertical bar
    regions = fitters.extract_regions(cross, min_pixels=4)
    assert len(regions) == 1
    subs = fitters.split_region_strokes(regions[0])
    assert len(subs) == 2

    # Arm B uses split_region_strokes automatically on a cross, recovering 2 clean line primitives instead of fallback!
    res = arm_b.run_arm_b(_png_from_mask(cross), policy="clean")
    assert res.primitive_count == 2
    assert res.fallback_count == 0
    assert res.metrics.foreground_iou > 0.85

    # Single straight bar has no junctions -> split_region_strokes returns it unchanged.
    bar = np.zeros((64, 64), dtype=np.bool_)
    bar[28:34, 8:56] = True
    bar_reg = fitters.extract_regions(bar, min_pixels=4)[0]
    assert len(fitters.split_region_strokes(bar_reg)) == 1

    # propose_candidates always offers vtracer fallback.
    cands = fitters.propose_candidates(regions[0])
    provs = {c.component.provenance for c in cands}
    assert "fallback:vtracer" in provs


@pytest.mark.skipif(sys.platform == "win32", reason="potrace is a POSIX system package")
def test_potrace_fallback_on_posix():
    cross = np.zeros((96, 96), dtype=np.bool_)
    cross[44:52, 12:84] = True
    cross[12:84, 44:52] = True
    regions = fitters.extract_regions(cross, min_pixels=4)
    assert backends.PotraceAdapter().available()
    cands = fitters.propose_candidates(regions[0])
    assert any(c.component.provenance == "fallback:potrace" for c in cands)


def test_multi_junction_collinear_merge_and_hatch_detection():
    # junction_cross has multiple junctions: vertical bar (y=24..232) must merge into a single full-height stroke.
    jc = next(f for f in corpus.STARTER_FIXTURES if f.name == "junction_cross")
    jc_png = corpus.render_fixture_raster(jc)
    with Image.open(io.BytesIO(jc_png)) as im:
        jc_mask = (1.0 - np.asarray(im.convert("L"), dtype=np.float32) / 255.0) >= 0.5
    jc_reg = fitters.extract_regions(jc_mask, min_pixels=4)[0]
    jc_subs = fitters.split_region_strokes(jc_reg)
    assert any(s.bbox[3] >= 200 and s.bbox[2] <= 12 for s in jc_subs)
    assert fitters.detect_hatch_field(jc_reg) is None

    # hatch_patch has regular ~51.5-deg parallel diagonal hatch lines inside a frame.
    hp = next(f for f in corpus.STARTER_FIXTURES if f.name == "hatch_patch")
    hp_png = corpus.render_fixture_raster(hp)
    with Image.open(io.BytesIO(hp_png)) as im:
        hp_mask = (1.0 - np.asarray(im.convert("L"), dtype=np.float32) / 255.0) >= 0.5
    hp_reg = fitters.extract_regions(hp_mask, min_pixels=4)[0]
    report = fitters.detect_hatch_field(hp_reg)
    assert report is not None
    assert report.line_count >= 10
    assert 45.0 <= report.angle_deg <= 58.0
    assert 8.0 <= report.mean_spacing_px <= 15.0

    # Arm B selects fitter:hatch_field under clean policy (closing agent-reported Problem #1).
    hp_res = arm_b.run_arm_b(hp_png, policy="clean")
    assert hp_res.primitive_count == 1
    assert hp_res.fallback_count == 0
    assert hp_res.scene.components[0].kind == "hatch"
    assert hp_res.metrics.foreground_iou >= 0.80
    assert hp_res.metrics.complexity.primitive_count >= 15
    assert hp_res.metrics.complexity.segment_count <= 250

    # Nearly-horizontal hatch lines alternating slightly above/below 0 deg (179 deg vs 1 deg) must average near 0 deg.
    horiz_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="120" viewBox="0 0 160 120">'
        '<rect width="160" height="120" fill="#fff"/>'
        '<rect x="16" y="16" width="128" height="88" fill="none" stroke="#111" stroke-width="3"/>'
        '<line x1="16" y1="30" x2="144" y2="32" stroke="#111" stroke-width="2.5"/>'
        '<line x1="16" y1="46" x2="144" y2="44" stroke="#111" stroke-width="2.5"/>'
        '<line x1="16" y1="60" x2="144" y2="62" stroke="#111" stroke-width="2.5"/>'
        '<line x1="16" y1="76" x2="144" y2="74" stroke="#111" stroke-width="2.5"/>'
        '<line x1="16" y1="90" x2="144" y2="92" stroke="#111" stroke-width="2.5"/>'
        "</svg>"
    )
    horiz_png = render.render_svg_to_png(horiz_svg, width=160, height=120)
    with Image.open(io.BytesIO(horiz_png)) as im:
        h_mask = (1.0 - np.asarray(im.convert("L"), dtype=np.float32) / 255.0) >= 0.5
    h_reg = fitters.extract_regions(h_mask, min_pixels=4)[0]
    h_report = fitters.detect_hatch_field(h_reg)
    assert h_report is not None
    assert h_report.line_count >= 5
    assert min(h_report.angle_deg, 180.0 - h_report.angle_deg) <= 5.0


def test_bezier_stroke_fitter_recovers_curved_strokes():
    # near_parallel has 4 close curved strokes: Arm B recovers all 4 as cubic Bézier primitives (closing Problem #2).
    np_fix = next(f for f in corpus.STARTER_FIXTURES if f.name == "near_parallel")
    np_png = corpus.render_fixture_raster(np_fix)
    np_res = arm_b.run_arm_b(np_png, policy="clean")
    assert len(np_res.scene.components) == 4
    assert all(c.kind == "bezier" for c in np_res.scene.components)
    assert all(c.provenance == "fitter:bezier" for c in np_res.scene.components)
    assert np_res.fallback_count == 0
    assert np_res.metrics.foreground_iou >= 0.80
    assert np_res.metrics.complexity.segment_count <= 10

    # dots_and_specks curved stem is also recovered as bezier -> 100% geometric primitives, 0 fallbacks.
    dots_fix = next(f for f in corpus.STARTER_FIXTURES if f.name == "dots_and_specks")
    dots_png = corpus.render_fixture_raster(dots_fix)
    dots_res = arm_b.run_arm_b(dots_png, policy="clean")
    assert any(c.kind == "bezier" for c in dots_res.scene.components)
    assert dots_res.fallback_count == 0
    assert dots_res.metrics.foreground_iou >= 0.80

    # SceneGraph param count + SVG compilation + translation for bezier components.
    bz = np_res.scene.components[0]
    assert scene.component_param_count(bz) == 9
    shifted = fitters._translate_component(bz, 5.0, -3.0)
    assert shifted.params["x0"] == pytest.approx(float(bz.params["x0"]) + 5.0)
    assert shifted.params["y3"] == pytest.approx(float(bz.params["y3"]) - 3.0)

    # Edge cases: tiny skeleton / tiny region return empty / None.
    assert fitters._longest_skeleton_path(np.zeros((8, 8), dtype=np.bool_)) == []
    tiny = fitters.RegionMask(
        region_id="tiny",
        bbox=(0, 0, 4, 4),
        pixel_count=4,
        local_mask=np.ones((4, 4), dtype=np.bool_),
    )
    assert fitters._fit_bezier(tiny, "c_tiny", 0) is None
