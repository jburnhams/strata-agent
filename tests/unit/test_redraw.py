"""Unit tests for the redraw library: the drawing model, the image tools' maths, the pairwise judge's parsing."""

import io
import sys
from typing import Any

import pytest
from PIL import Image, ImageDraw
from redraw_support import balloons, picture, png
from strata_python.svg import Drawing, Shape, drawing

from strataagent.redraw import colour, compare, judge, lattice, motifs, overlay, parts
from strataagent.tools import make_complete_tool


def test_drawing_renders_every_kind_and_orders_by_z():
    d = Drawing(width=100, height=80, background="#ffffff")
    d.add(Shape(id="paper", kind="rect", params={"x": 5, "y": 5, "w": 90, "h": 70}, fill="#f0f0f0"))
    d.add(Shape(id="ball", kind="ellipse", params={"cx": 20, "cy": 20, "rx": 4, "ry": 4}, fill="#ff0000"))
    d.add(Shape(id="tri", kind="polygon", params={"points": [[0, 0], [10, 0], [5, 8]]}, fill="#00ff00"))
    d.add(Shape(id="curve", kind="path", params={"d": "M 0 0 L 10 10 Z"}, fill="#0000ff"))
    d.add(
        Shape(
            id="dots",
            kind="tile",
            params={
                "motif": {"kind": "ellipse", "params": {"cx": 0, "cy": 0, "rx": 2, "ry": 2}},
                "origin": [10, 10],
                "a": [20, 0],
                "b": [0, 20],
                "clip": [0, 0, 100, 80],
            },
            fill="#aa0000",
        )
    )
    svg = d.to_svg()
    assert svg.startswith("<svg")
    assert "<use" in svg
    assert "clipPath" in svg
    assert [o["id"] for o in d.outline()] == ["paper", "ball", "tri", "curve", "dots"]
    d.edit("paper", {"z": "front"})
    assert d.outline()[-1]["id"] == "paper"
    assert d.next_id() not in {o["id"] for o in d.outline()}
    d.remove("ball")
    with pytest.raises(KeyError):
        d.find("ball")


@pytest.mark.parametrize(
    "shape",
    [
        Shape(id="x", kind="rect", params={"x": 0, "y": 0, "w": -1, "h": 3}, fill="#000000"),
        Shape(id="x", kind="rect", params={"x": 0, "y": 0, "w": 1, "h": 3}, fill="red"),
        Shape(id="1bad", kind="rect", params={"x": 0, "y": 0, "w": 1, "h": 3}, fill="#000000"),
        Shape(id="x", kind="path", params={"d": "M 0 0 <script>"}, fill="#000000"),
        Shape(id="x", kind="polygon", params={"points": [[0, 0], [1, "a"], [2, 2]]}, fill="#000000"),
        Shape(
            id="x",
            kind="tile",
            params={
                "motif": {"kind": "ellipse", "params": {"cx": 0, "cy": 0, "rx": 1, "ry": 1}},
                "origin": [0, 0],
                "a": [1, 0],
                "b": [0, 1],
                "clip": [0, 0, 5000, 5000],
            },
            fill="#000000",
        ),
    ],
)
def test_drawing_refuses_invalid_shapes(shape: Shape):
    d = Drawing(width=100, height=80)
    with pytest.raises(ValueError, match=r"."):
        d.add(shape)
    assert d.shapes == []


def test_edit_validates_before_mutating():
    d = Drawing(width=100, height=80)
    d.add(Shape(id="a", kind="rect", params={"x": 0, "y": 0, "w": 10, "h": 10}, fill="#000000"))
    d.add(Shape(id="b", kind="rect", params={"x": 0, "y": 0, "w": 10, "h": 10}, fill="#000000"))
    with pytest.raises(ValueError, match=r"."):
        d.edit("a", {"fill": "#112233", "z": "sideways"})
    assert d.find("a").fill == "#000000"
    d.edit("a", {"dx": 3, "dy": 4, "fill": "#112233"})
    assert d.find("a").offset == (3.0, 4.0)
    assert d.find("a").fill == "#112233"


def test_colour_regions_find_the_flat_blobs_and_sample_a_crop():
    regions, left_out = colour.colour_regions(picture(), colours=6)
    assert left_out >= 0
    hexes = {r.colour for r in regions}
    assert any(h.startswith("#f") for h in hexes)  # the sheet is near white
    assert regions[0].share >= regions[-1].share
    sample = colour.sample_colour(picture(), (60, 30, 40, 30))
    assert sample.mean.startswith("#")
    assert sample.dominant


def test_fit_lattice_recovers_the_pitch_of_a_dot_grid():
    im = Image.new("RGB", (240, 160), (230, 230, 230))
    d = ImageDraw.Draw(im)
    for r in range(8):
        for c in range(10):
            x, y = 10 + c * 24, 10 + r * 20
            d.ellipse((x - 3, y - 3, x + 3, y + 3), fill=(120, 30, 30))
    fit = lattice.fit_lattice(png(im))
    assert fit is not None
    assert fit.confidence > 0.5
    pitches = sorted([abs(fit.a[0]) + abs(fit.a[1]), abs(fit.b[0]) + abs(fit.b[1])])
    assert pytest.approx(pitches[0], abs=1.5) == 20
    assert pytest.approx(pitches[1], abs=1.5) == 24


def test_fit_lattice_returns_none_for_a_flat_patch():
    assert lattice.fit_lattice(png(Image.new("RGB", (80, 60), (10, 10, 10)))) is None


def test_compare_shows_three_panels_and_flags_the_worst_cell():
    ref = picture()
    blank = png(Image.new("RGB", (160, 120), (255, 255, 255)))
    out = Image.open(io.BytesIO(compare.side_by_side(ref, blank)))
    assert out.width > 2 * 160 * 0.9
    h = compare.hints(ref, blank)
    assert h.overall > 0
    assert h.worst_cells
    same = compare.hints(ref, ref)
    assert same.overall == 0


SHEET = {"id": "sheet", "kind": "rect", "params": {"x": 50, "y": 20, "w": 60, "h": 80}, "fill": "#f5f5f0"}


@pytest.mark.parametrize(
    ("kind", "params"),
    [
        ("rect", {"x": 0, "y": 0, "w": 1}),
        ("rect", {"x": "a", "y": 0, "w": 1, "h": 1}),
        ("ellipse", {"cx": 0, "cy": 0, "rx": 0, "ry": 1}),
        ("polygon", {"points": [[0, 0], [1, 1]]}),
        ("polygon", {"points": "no"}),
        ("path", {"d": ""}),
        ("path", {}),
        ("tile", {"motif": {"kind": "rect", "params": {}}}),
        ("tile", {"motif": "no", "origin": [0, 0], "a": [1, 0], "b": [0, 1], "clip": [0, 0, 5, 5]}),
        (
            "tile",
            {
                "motif": {"kind": "ellipse", "params": {"cx": 0, "cy": 0, "rx": 1, "ry": 1}},
                "origin": [0, 0],
                "a": [1, 1],
                "b": [2, 2],
                "clip": [0, 0, 5, 5],
            },
        ),
        ("blob", {}),
    ],
)
def test_validate_geometry_names_what_is_wrong(kind: str, params: dict[str, Any]):
    with pytest.raises(ValueError, match=r"."):
        drawing.validate_geometry(kind, params)


def test_drawing_limits_and_edit_errors():
    d = Drawing(width=50, height=50)
    for i in range(drawing.MAX_SHAPES):
        d.add(Shape(id=f"s{i}", kind="rect", params={"x": 0, "y": 0, "w": 1, "h": 1}, fill="#000000"))
    with pytest.raises(ValueError, match=r"."):
        d.add(Shape(id="extra", kind="rect", params={"x": 0, "y": 0, "w": 1, "h": 1}, fill="#000000"))
    with pytest.raises(ValueError, match=r"."):
        d.add(Shape(id="s0", kind="rect", params={"x": 0, "y": 0, "w": 1, "h": 1}, fill="#000000"))
    with pytest.raises(KeyError):
        d.edit("nope", {"fill": "#000000"})
    d.edit("s1", {"z": "back", "params": {"w": 9}, "stroke": "#111111", "stroke_width": 2})
    assert d.outline()[0]["id"] == "s1"
    d.edit("s2", {"z": 3})
    with pytest.raises(ValueError, match=r"."):
        d.edit("s2", {"params": {"w": -1}})


@pytest.mark.parametrize(
    "text", ["no json", "{broken", '{"closer": "C", "good_enough": "yes"}', '{"closer": "A", "good_enough": "maybe"}']
)
def test_verdict_parsing_refuses_incomplete_verdicts(text: str):
    with pytest.raises(ValueError, match="answer"):
        judge.parse_verdict(text)


def test_find_motifs_places_every_copy_with_its_colour():
    found = motifs.find_motifs(balloons(), exclude=[(68, 48, 105, 85)], groups=2)
    assert 30 <= len(found.instances) <= 48
    assert len(found.groups) == 2
    assert 6 <= found.median_w <= 16
    assert not [i for i in found.instances if 75 < i.x < 165 and 55 < i.y < 125]
    assert motifs.find_motifs(png(Image.new("RGB", (60, 60), (200, 200, 200)))).instances == []


def test_scatter_draws_each_copy_and_refuses_bad_ones():
    motif = [
        {"kind": "ellipse", "params": {"cx": 0, "cy": 0, "rx": 5, "ry": 6}},
        {"kind": "path", "params": {"d": "M 0 6 L 0 12"}, "fill": None, "stroke": "#333333", "stroke_width": 1},
    ]
    d = Drawing(width=60, height=60)
    points = [[10, 10], [30, 30, 1.5, "#ff0000"]]
    d.add(Shape(id="b", kind="scatter", params={"motif": motif, "points": points}, fill="#00ff00", opacity=0.5))
    svg = d.to_svg()
    assert 'fill="#00ff00"' in svg
    assert "translate(30 30) scale(1.5)" in svg
    assert 'fill="#ff0000"' in svg
    assert 'stroke="#333333"' in svg
    rect = {"kind": "rect", "params": {"x": 0, "y": 0, "w": 1, "h": 1}, "stroke_width": -1}
    bad: list[dict[str, Any]] = [
        {"motif": [], "points": points},
        {"motif": {"kind": "tile"}, "points": points},
        {"motif": motif, "points": []},
        {"motif": motif, "points": [[1]]},
        {"motif": motif, "points": [[1, 1, 0]]},
        {"motif": motif, "points": [[1, 1, 1, 7]]},
        {"motif": motif, "points": [[1, 1, 1, "red"]]},
        {"motif": [rect], "points": points},
    ]
    for params in bad:
        with pytest.raises(ValueError, match=r"."):
            drawing.validate_shape(Shape(id="x", kind="scatter", params=params))


def test_scores_are_one_for_the_same_picture_and_nothing_for_a_blank():
    ref = overlay.edges(picture())
    assert overlay.score(ref, ref).score == 1.0
    blank = overlay.edges(png(Image.new("RGB", (160, 120), (255, 255, 255))))
    assert overlay.score(ref, blank).score == 0.0
    assert overlay.best_move(ref, blank, "x") is None


PARTS = [
    {"id": "paper", "box": [70, 50, 101, 81], "how": "plain", "white": True},
    {"id": "card", "box": [75, 55, 31, 31], "how": "flat", "colours": 3},
    {"id": "words", "box": [110, 95, 52, 30], "how": "ink"},
    {"id": "dots", "how": "pattern", "colours": 2},
]


@pytest.mark.skipif(sys.platform == "win32", reason="potrace is a POSIX system package")
def test_trace_mask_keeps_holes_unless_only_the_outline_is_wanted():
    im = Image.new("L", (60, 60), 0)
    d = ImageDraw.Draw(im)
    d.ellipse((5, 5, 55, 55), fill=255)
    d.ellipse((20, 20, 40, 40), fill=0)
    mask = motifs.np.asarray(im) > 127
    whole = parts.trace_mask(mask, origin=(10, 10), scale=2)
    rim = parts.trace_mask(mask, origin=(10, 10), scale=2, outline=True)
    assert whole is not None
    assert rim is not None
    assert whole.count("M ") == 2
    assert rim.count("M ") == 1
    assert parts.trace_mask(mask & False, origin=(0, 0), scale=1) is None
    assert parts.close_ups(picture(), [], {}).startswith(b"\x89PNG")


def test_simplifying_an_outline_keeps_its_corners():
    side = [float(v) for v in range(0, 101, 10)]
    square = [(x, 0.0) for x in side] + [(100.0, 100.0)] + [(0.0, 100.0)]
    assert parts.simplify(square, 0.4) == [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    assert parts.simplify(square[:3], 0.4) == square[:3]


def test_a_criteria_entry_without_a_status_is_told_so():
    tool = make_complete_tool(criteria=["c"])
    ctx: Any = None
    answer = tool.handler(ctx, {"status": "done", "summary": "s", "criteria": [{"criterion": "c", "evidence": "e"}]})
    assert answer.is_error
    assert "no 'status' field" in answer.text


def test_scatter_copies_share_one_motif_and_are_bounded():
    motif = {"kind": "path", "params": {"d": "M 0 0 " + "L 1 1 " * 2000}}
    with pytest.raises(ValueError, match="too detailed"):
        drawing.validate_shape(Shape(id="x", kind="scatter", params={"motif": motif, "points": [[0, 0]] * 2000}))
    d = Drawing(width=50, height=50)
    d.add(Shape(id="b", kind="scatter", params={"motif": motif, "points": [[0, 0]] * 20}, fill="#00ff00"))
    assert d.to_svg().count("L 1 1 L 1 1") < 2000
    with pytest.raises(ValueError, match="scale"):
        drawing.validate_shape(Shape(id="y", kind="scatter", params={"motif": motif, "points": [[0, 0, 0.004]]}))
    d.edit("b", {"fill": "#0000ff", "recolour": {"#123456": "#654321"}})
    assert d.find("b").fill == "#0000ff"


def test_small_corners_of_the_tools():
    # a spike past the end of a side is kept; a picture one pixel high has edges to count; empty groups are dropped
    spike = [(0.0, 0.0), (10.0, 0.0), (15.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    assert (15.0, 0.0) in parts.simplify(spike, 0.4)
    assert overlay.edges(png(Image.new("RGB", (100, 1), (0, 0, 0)))).sum() == 0
    same = motifs.find_motifs(balloons(), exclude=[(68, 48, 105, 85)], groups=8)
    assert {i.group for i in same.instances} == set(range(len(same.groups)))
    with pytest.raises(ValueError, match="reason"):
        judge.parse_verdict('{"closer": "A", "good_enough": "yes"}')


def test_settles_only_when_good_enough_and_kept_or_the_same():
    assert judge.settles("better", "yes", True)
    assert judge.settles("same", "yes", False)
    assert not judge.settles("worse", "yes", False)
    assert not judge.settles("unverified", "yes", False)
    assert not judge.settles("same", "no", False)
    assert not judge.settles("same", "unverified", False)
