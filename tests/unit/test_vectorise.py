"""Unit tests for M3a vectorisation workbench: SVG guard, resvg render, metrics, corpus, backends, sweep, API & CLI."""

import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session
from strata_python.svg import guard as svg_guard
from strata_python.svg import render
from strata_python.testing import run_cli

from strataagent import cli
from strataagent.server.app import create_app
from strataagent.vectorise import backends, corpus, metrics, sweep


def _solid_png(color: tuple[int, int, int], size: tuple[int, int] = (32, 32)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def test_svg_guard_measures_complexity_and_rejects_unsafe_inputs():
    good = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64">'
        '<defs><clipPath id="c"><rect x="0" y="0" width="64" height="64"/></clipPath></defs>'
        '<g clip-path="url(#c)"><path d="M 4 4 L 60 60 C 40 20 20 40 4 4 Z"/>'
        '<circle cx="32" cy="32" r="10"/><use href="#x"/></g></svg>'
    )
    comp = svg_guard.validate_and_measure_svg(good)
    assert (comp.path_count, comp.primitive_count, comp.segment_count) == (1, 2, 6)
    assert (comp.group_count, comp.def_count, comp.use_count, comp.clip_mask_count) == (1, 1, 1, 1)
    assert comp.svg_bytes > 0
    assert comp.gzip_bytes > 0

    for bad in (
        "<svg><unclosed",
        "<html/>",
        "<svg><script>alert(1)</script></svg>",
        '<svg onload="alert(1)"/>',
        "<svg><foreignObject/></svg>",
        '<svg><image href="data:image/png;base64,AA=="/></svg>',
        '<svg><a href="https://example.com/x"/></svg>',
        '<svg><rect fill="url(http://evil/x)"/></svg>',
        "<svg>" + "<g>" * 70 + "</g>" * 70 + "</svg>",
    ):
        with pytest.raises(svg_guard.SvgValidationError):
            svg_guard.validate_and_measure_svg(bad)


def test_render_and_metrics_exact_vs_blank_and_diff_png():
    fix = corpus.STARTER_FIXTURES[3]  # circle_and_arc
    clean = render.render_svg_to_png(fix.svg, width=64, height=64)
    m_same = metrics.compute_metrics(clean, fix.svg, clean)
    assert m_same.foreground_iou == 1.0
    assert m_same.mae == 0.0
    assert m_same.chamfer_px == 0.0
    assert m_same.ssim == pytest.approx(1.0, abs=1e-3)

    blank_svg = '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="#fff"/></svg>'
    blank_png = render.render_svg_to_png(blank_svg, width=64, height=64)
    m_blank = metrics.compute_metrics(clean, blank_svg, blank_png)
    assert m_blank.foreground_iou == 0.0
    assert m_blank.missing_ink_ratio == 1.0
    assert m_blank.chamfer_px > 0.0

    # Both blank + tiny 4x4 SSIM branch
    tiny = _solid_png((255, 255, 255), size=(4, 4))
    m_tiny = metrics.compute_metrics(tiny, blank_svg, tiny)
    assert m_tiny.foreground_iou == 1.0

    diff_bytes = metrics.render_diff_png(clean, blank_png)
    with Image.open(io.BytesIO(diff_bytes)) as im:
        assert im.mode == "RGB"
        assert im.size == (64, 64)

    # Evenly spaced boundary sampling covers the full height when edges exceed max_points
    tall = np.zeros((2000, 3), dtype=np.bool_)
    tall[:, 1] = True
    sampled = metrics._edge_coords(tall, max_points=1200)
    assert len(sampled) == 1200
    assert sampled[0, 0] == 0.0
    assert sampled[-1, 0] == 1999.0


@pytest.mark.skipif(sys.platform == "win32", reason="potrace and rsvg-convert are POSIX system packages")
def test_posix_external_tools_potrace_and_rsvg():
    fix = corpus.STARTER_FIXTURES[5]
    png = corpus.render_fixture_raster(fix)
    pot = backends.get_backend("potrace")
    assert pot.available()
    psvg = pot.trace(png, pot.presets()[0].params)
    assert svg_guard.validate_and_measure_svg(psvg).path_count >= 1
    # The sweep renders every candidate with resvg, which refused potrace's `pt` sizes until they were made unitless.
    assert render.render_svg_to_png(psvg, width=256, height=256)[:8] == b"\x89PNG\r\n\x1a\n"
    assert render.rsvg_convert_available()
    alt = render.render_svg_with_rsvg(fix.svg, width=64, height=64)
    assert alt[:8] == b"\x89PNG\r\n\x1a\n"


def test_backends_audit_and_vtracer_smoke():
    info = backends.list_backends()
    names = [b.name for b in info]
    assert names == ["vtracer", "potrace", "autotrace", "inkvec", "arm_b"]
    vt = backends.get_backend("vtracer")
    assert vt.available()
    assert vt.version()
    png = corpus.render_fixture_raster(corpus.STARTER_FIXTURES[5])
    svg = vt.trace(png, vt.presets()[0].params)
    assert svg_guard.validate_and_measure_svg(svg).path_count >= 1
    with pytest.raises(KeyError):
        backends.get_backend("no-such-backend")


def test_seed_import_and_baseline_sweep_with_pareto(db_session: Session, tmp_path: Path):
    items = sweep.seed_starter_corpus(db_session, root=tmp_path)
    assert len(items) == len(corpus.STARTER_FIXTURES)
    # Idempotent re-seed
    assert len(sweep.seed_starter_corpus(db_session, root=tmp_path)) == len(corpus.STARTER_FIXTURES)

    # Import custom raster + update existing
    imported = sweep.import_raster_item(db_session, "plate_01", _solid_png((255, 255, 255)), root=tmp_path)
    assert imported.stratum == "real_scan"
    updated = sweep.import_raster_item(
        db_session, "plate_01", _solid_png((250, 250, 250)), stratum="plate", root=tmp_path
    )
    assert updated.id == imported.id
    assert updated.stratum == "plate"
    with pytest.raises(ValueError, match="must not be empty"):
        sweep.import_raster_item(db_session, "   ", _solid_png((255, 255, 255)), root=tmp_path)

    # Run vtracer baseline sweep on one fixture
    target_id = items[0].id
    detail = sweep.run_baseline_sweep(db_session, target_id, backends=["vtracer"], root=tmp_path)
    assert len(detail.candidates) == 3
    assert any(c.pareto for c in detail.candidates)
    assert detail.item.best_iou is not None
    assert detail.item.best_iou > 0.5

    # Re-running the same sweep updates candidates in place rather than duplicating
    detail2 = sweep.run_baseline_sweep(db_session, target_id, backends=["vtracer"], root=tmp_path)
    assert len(detail2.candidates) == 3

    # Replacing the source raster invalidates stale candidates and clears ground_truth_svg_sha256
    replaced = sweep.import_raster_item(db_session, items[0].name, _solid_png((240, 240, 240)), root=tmp_path)
    assert replaced.candidate_count == 0
    assert replaced.ground_truth_svg_sha256 is None

    with pytest.raises(KeyError):
        sweep.get_item_detail(db_session, 99999)
    with pytest.raises(KeyError):
        sweep.run_baseline_sweep(db_session, 99999, backends=["vtracer"], root=tmp_path)


def test_vectorise_api_and_cli():
    with TestClient(create_app()) as c:
        b = c.get("/api/vectorise/backends")
        assert b.status_code == 200
        assert any(row["name"] == "vtracer" and row["available"] for row in b.json())

        seeded = c.post("/api/vectorise/items/seed")
        assert seeded.status_code == 200
        assert len(seeded.json()) == len(corpus.STARTER_FIXTURES)

        listed = c.get("/api/vectorise/items")
        assert listed.status_code == 200
        first_id = listed.json()[0]["id"]

        swept = c.post(f"/api/vectorise/items/{first_id}/sweep", json={"backends": ["vtracer"]})
        assert swept.status_code == 200
        assert len(swept.json()["candidates"]) == 3

        got = c.get(f"/api/vectorise/items/{first_id}")
        assert got.status_code == 200
        assert got.json()["item"]["candidate_count"] == 3

    assert run_cli(cli.main, "vectorise", "backends").code == 0
    assert json.loads(run_cli(cli.main, "vectorise", "backends", "--json").stdout)[0]["name"] == "vtracer"
    assert run_cli(cli.main, "vectorise", "seed").code == 0
    assert len(json.loads(run_cli(cli.main, "vectorise", "seed", "--json").stdout)) == len(corpus.STARTER_FIXTURES)
    res = run_cli(cli.main, "vectorise", "sweep", "--item", "circle_and_arc", "--backend", "vtracer")
    assert "circle_and_arc" in res.stdout
    res_json = run_cli(cli.main, "vectorise", "sweep", "--item", "circle_and_arc", "--backend", "vtracer", "--json")
    assert len(json.loads(res_json.stdout)[0]["candidates"]) == 3
    assert run_cli(cli.main, "vectorise", "sweep", "--item", "missing_item", check=False).code != 0


def test_import_scales_a_large_scan_down_and_the_cli_adds_files(tmp_path: Path):
    big = tmp_path / "plate_big.png"
    Image.new("RGB", (2000, 1000), (255, 255, 255)).save(big)
    small = tmp_path / "plate_small.jpg"
    Image.new("RGB", (300, 200), (200, 200, 200)).save(small)
    out = json.loads(run_cli(cli.main, "vectorise", "import", str(big), str(small), "--json").stdout)
    assert [(i["name"], i["width"], i["height"]) for i in out] == [("plate_big", 1024, 512), ("plate_small", 300, 200)]
    named = run_cli(cli.main, "vectorise", "import", str(small), "--name", "punch", "--max-side", "100")
    assert "punch" in named.stdout
    assert "100x67" in named.stdout
    assert run_cli(cli.main, "vectorise", "import", str(tmp_path / "missing.png"), check=False).code != 0
    assert run_cli(cli.main, "vectorise", "import", str(small), "--max-side", "4", check=False).code != 0
