"""Unit tests for the redraw task: drawing model, image tools, pairwise judge and the harness loop."""

import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw
from sqlalchemy.orm import Session
from strata_python.svg import Drawing, Shape, drawing
from strata_python.testing import run_cli

from strataagent import artifacts, cli, engine, llm, retrospective, settings, store, worker
from strataagent.models import AgentRun, ProblemReport, RunEvent
from strataagent.redraw import colour, compare, harness, judge, lattice, motifs, overlay, parts
from strataagent.tools import make_complete_tool


def _png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _picture() -> bytes:
    """A small stand-in for a still: patterned ground, a plain sheet, a dark panel."""
    im = Image.new("RGB", (160, 120), (200, 170, 120))
    d = ImageDraw.Draw(im)
    for y in range(6, 120, 20):
        for x in range(6, 160, 24):
            d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(150, 40, 40))
    d.rectangle((50, 20, 110, 100), fill=(245, 245, 240))
    d.rectangle((60, 30, 100, 60), fill=(20, 40, 90))
    return _png(im)


# --- drawing ---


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


# --- image tools ---


def test_colour_regions_find_the_flat_blobs_and_sample_a_crop():
    regions, left_out = colour.colour_regions(_picture(), colours=6)
    assert left_out >= 0
    hexes = {r.colour for r in regions}
    assert any(h.startswith("#f") for h in hexes)  # the sheet is near white
    assert regions[0].share >= regions[-1].share
    sample = colour.sample_colour(_picture(), (60, 30, 40, 30))
    assert sample.mean.startswith("#")
    assert sample.dominant


def test_fit_lattice_recovers_the_pitch_of_a_dot_grid():
    im = Image.new("RGB", (240, 160), (230, 230, 230))
    d = ImageDraw.Draw(im)
    for r in range(8):
        for c in range(10):
            x, y = 10 + c * 24, 10 + r * 20
            d.ellipse((x - 3, y - 3, x + 3, y + 3), fill=(120, 30, 30))
    fit = lattice.fit_lattice(_png(im))
    assert fit is not None
    assert fit.confidence > 0.5
    pitches = sorted([abs(fit.a[0]) + abs(fit.a[1]), abs(fit.b[0]) + abs(fit.b[1])])
    assert pytest.approx(pitches[0], abs=1.5) == 20
    assert pytest.approx(pitches[1], abs=1.5) == 24


def test_fit_lattice_returns_none_for_a_flat_patch():
    assert lattice.fit_lattice(_png(Image.new("RGB", (80, 60), (10, 10, 10)))) is None


def test_compare_shows_three_panels_and_flags_the_worst_cell():
    ref = _picture()
    blank = _png(Image.new("RGB", (160, 120), (255, 255, 255)))
    out = Image.open(io.BytesIO(compare.side_by_side(ref, blank)))
    assert out.width > 2 * 160 * 0.9
    h = compare.hints(ref, blank)
    assert h.overall > 0
    assert h.worst_cells
    same = compare.hints(ref, ref)
    assert same.overall == 0


# --- judge and harness loop ---


class AuthorAndJudge:
    """Scripted `LlmClient`: the author model draws then asks for a judgement then completes; the judge answers by
    `verdicts`, one `(closer, good_enough)` per judge call, in the order the calls come."""

    def __init__(self, verdicts: list[tuple[str, str]], author_steps: list[list[llm.LlmToolCall]]) -> None:
        self.verdicts = list(verdicts)
        self.author_steps = list(author_steps)
        self.judge_calls = 0
        self.models: list[str] = []
        self.findings: list[dict[str, str]] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.models.append(req.model)
        if req.system == retrospective.PROMPT:
            return llm.LlmResponse(text=json.dumps({"findings": self.findings}))
        if req.system == judge.JUDGE_PROMPT:
            assert not req.tools  # one plain question, no tools
            closer, good = self.verdicts[self.judge_calls]
            self.judge_calls += 1
            verdict = {"closer": closer, "good_enough": good, "worst_part": "the sheet", "reason": "r"}
            return llm.LlmResponse(text=f"```json\n{json.dumps(verdict)}\n```")
        return llm.LlmResponse(tool_calls=self.author_steps.pop(0))

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise AssertionError("no batch in this test")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return None


def _call(i: int, name: str, **args: Any) -> llm.LlmToolCall:
    return llm.LlmToolCall(id=f"a{i}", name=name, arguments=args)


def _complete() -> llm.LlmToolCall:
    return _call(
        9,
        "Complete",
        status="done",
        summary="done",
        criteria=[{"criterion": harness.DEFAULT_CRITERIA[0], "status": "met", "evidence": "judge said good enough"}],
    )


SHEET = {"id": "sheet", "kind": "rect", "params": {"x": 50, "y": 20, "w": 60, "h": 80}, "fill": "#f5f5f0"}


def test_judge_keeps_a_better_drawing_and_completion_needs_good_enough(db_session: Session, tmp_path: Path):
    # Both orders agree the candidate is closer (B first, then A), and both say it is good enough.
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [
            [_call(1, "add_shape", **SHEET)],
            [_call(2, "judge")],
            [_complete()],
        ],
    )
    res = harness.run_redraw(db_session, _picture(), llm_client=client, root=tmp_path, max_turns=8)
    assert res.run.status == "done", res
    assert res.svg_sha256 is not None
    assert res.judgements == 1
    _, svg = artifacts.read_bytes(db_session, res.svg_sha256, root=tmp_path)
    assert b'id="sheet"' in svg
    assert client.judge_calls == 2
    assert settings.redraw_model() in client.models


def test_disagreeing_orders_keep_the_previous_drawing(db_session: Session, tmp_path: Path):
    # Order 1 says B (the candidate); order 2 says B too, which is the *previous* drawing: a position-biased judge.
    client = AuthorAndJudge(
        [("B", "yes"), ("B", "yes")],
        [[_call(1, "add_shape", **SHEET)], [_call(2, "judge")], [_call(3, "list_shapes")], [_call(4, "list_shapes")]],
    )
    res = harness.run_redraw(db_session, _picture(), llm_client=client, root=tmp_path, max_turns=4, max_cost_usd=2.0)
    assert res.svg_sha256 is None  # nothing was ever approved
    assert any("No drawing was approved" in n for n in res.notes)


def test_a_worse_verdict_reverts_the_working_drawing(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "no"), ("A", "no"), ("A", "no"), ("B", "no")],
        [
            [_call(1, "add_shape", **SHEET)],
            [_call(2, "judge")],
            [_call(3, "add_shape", id="bad", kind="rect", params={"x": 0, "y": 0, "w": 160, "h": 120}, fill="#000000")],
            [_call(4, "judge")],
            [_call(5, "list_shapes")],
        ],
    )
    res = harness.run_redraw(db_session, _picture(), llm_client=client, root=tmp_path, max_turns=5)
    assert res.svg_sha256 is not None
    _, svg = artifacts.read_bytes(db_session, res.svg_sha256, root=tmp_path)
    assert b'id="sheet"' in svg
    assert b'id="bad"' not in svg
    assert res.run.status == "budget_exhausted"
    assert any("last drawing the judge approved" in n for n in res.notes)


def test_complete_is_refused_until_the_judge_says_done(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "no"), ("A", "no")],
        [[_call(1, "add_shape", **SHEET)], [_call(2, "judge")], [_complete()], [_call(3, "list_shapes")]],
    )
    res = harness.run_redraw(db_session, _picture(), llm_client=client, root=tmp_path, max_turns=4)
    assert res.run.status != "done"


def test_batch_add_is_atomic_and_tools_report_errors(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [],
        [
            [
                _call(
                    1,
                    "add_shape",
                    shapes=[SHEET, {"id": "oops", "kind": "rect", "params": {"x": 0, "y": 0, "w": -5, "h": 1}}],
                ),
                _call(2, "colours"),
                _call(3, "sample_colour", region=[60, 30, 20, 20]),
                _call(4, "fit_lattice"),
                _call(5, "rollback", version="x"),
            ],
            [_call(6, "list_shapes")],
            [_call(7, "list_shapes")],
        ],
    )
    res = harness.run_redraw(db_session, _picture(), llm_client=client, root=tmp_path, max_turns=2)
    texts = [
        json.loads(e.payload_json)["text"]
        for e in db_session.query(RunEvent).filter(RunEvent.run_id == res.run.id, RunEvent.kind == "tool_result")
    ]
    assert "Nothing was added" in texts[0]
    assert any("version must be an integer" in t for t in texts)
    listed = [t for t in texts if t.startswith('{"version"')]
    assert listed
    assert json.loads(listed[-1])["shapes"] == []


def test_session_is_rebuilt_from_the_ledger_without_asking_the_judge_again(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[_call(1, "add_shape", **SHEET)], [_call(2, "judge")], [_complete()]],
    )
    res = harness.run_redraw(db_session, _picture(), llm_client=client, root=tmp_path, max_turns=8)
    run = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    rebuilt = harness.rebuild_session(db_session, run, spec, root=tmp_path, client=client)
    assert [s.id for s in rebuilt.approved.shapes] == ["sheet"]
    assert rebuilt.approved_done is True
    assert client.judge_calls == 2  # replay used the recorded verdict
    group = worker.default_tools_for_run(run, tmp_path, llm_client=client)
    assert group.is_read_only("colours")
    assert not group.is_read_only("add_shape")


def test_cli_redraw_writes_the_approved_svg(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    ref = tmp_path / "ref.png"
    ref.write_bytes(_picture())
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")],
        [[_call(1, "add_shape", **SHEET)], [_call(2, "judge")], [_complete()]],
    )
    monkeypatch.setattr(llm, "StrataModelsClient", lambda *a, **k: client)  # type: ignore[arg-type]
    out = tmp_path / "out.svg"
    r = run_cli(cli.main, "redraw", str(ref), "--out", str(out), "--max-turns", "8")
    assert r.code == 0, r.stderr
    assert 'id="sheet"' in out.read_text()
    missing = run_cli(cli.main, "redraw", str(tmp_path / "nope.png"), check=False)
    assert missing.code != 0


def test_every_tool_answers_good_and_bad_calls_in_words(db_session: Session, tmp_path: Path):
    tile = {
        "id": "dots",
        "kind": "tile",
        "params": {
            "motif": {"kind": "ellipse", "params": {"cx": 0, "cy": 0, "rx": 2, "ry": 2}},
            "origin": [8, 8],
            "a": [24, 0],
            "b": [0, 20],
            "clip": [0, 0, 160, 120],
        },
        "fill": "#962828",
    }
    steps = [
        [
            _call(1, "add_shape", **SHEET, at=0),
            _call(2, "add_shape", **tile),
            _call(3, "add_shape"),
            _call(4, "add_shape", kind="rect"),
            _call(5, "edit_shape", id="sheet", fill="#ffffff", dx=1, dy=2),
            _call(6, "edit_shape", changes=[{"id": "dots", "opacity": 0.5}, {"id": "ghost", "fill": "#000000"}]),
            _call(7, "edit_shape"),
            _call(8, "remove_shape", ids=["dots"]),
            _call(9, "remove_shape", id="ghost"),
            _call(10, "list_shapes"),
            _call(11, "compare"),
            _call(12, "compare", region={"x": 50, "y": 20, "width": 60, "height": 80}),
            _call(13, "colours", region=[50, 20, 60, 80], colours=4),
            _call(14, "colours", region="nonsense"),
            _call(15, "sample_colour", region={"x": 0, "y": 0, "width": 0, "height": 5}),
            _call(16, "fit_lattice", region=[0, 0, 80, 60]),
            _call(17, "rollback", version=1),
            _call(18, "rollback", version=99),
        ],
        [_call(19, "list_shapes")],
        [_call(20, "list_shapes")],
        [_call(21, "list_shapes")],
    ]
    res = harness.run_redraw(
        db_session, _picture(), llm_client=AuthorAndJudge([], steps), root=tmp_path, max_turns=3, max_cost_usd=2.0
    )
    texts = [
        json.loads(e.payload_json)["text"]
        for e in db_session.query(RunEvent).filter(RunEvent.run_id == res.run.id, RunEvent.kind == "tool_result")
    ]
    joined = "\n".join(texts)
    assert "Nothing was added" in joined
    assert "Nothing was changed" in joined
    assert "Nothing was removed" in joined
    assert "region must be" in joined
    assert "width > 0" in joined
    assert len(texts) >= 19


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


def test_judge_unfinished_and_same_verdicts(db_session: Session, tmp_path: Path):
    # A judge that answers "same" both ways: no change, and it never counts as better.
    client = AuthorAndJudge(
        [("same", "no"), ("same", "yes")],
        [[_call(1, "add_shape", **SHEET)], [_call(2, "judge")], [_call(3, "list_shapes")], [_call(4, "list_shapes")]],
    )
    res = harness.run_redraw(db_session, _picture(), llm_client=client, root=tmp_path, max_turns=4)
    assert res.svg_sha256 is None
    assert res.judgements == 1
    assert res.judge_cost_usd >= 0


@pytest.mark.parametrize(
    "text", ["no json", "{broken", '{"closer": "C", "good_enough": "yes"}', '{"closer": "A", "good_enough": "maybe"}']
)
def test_verdict_parsing_refuses_incomplete_verdicts(text: str):
    with pytest.raises(ValueError, match="answer"):
        judge.parse_verdict(text)


def test_author_and_judge_must_differ(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="both"):
        harness.run_redraw(db_session, _picture(), model="m", judge_model="m", root=tmp_path)


# --- the smarter tools, failures and the after-run analysis ---


def _balloons() -> bytes:
    """A pale ground with a grid of dots in two colours and a sheet lying on it."""
    im = Image.new("RGB", (240, 180), (190, 186, 180))
    d = ImageDraw.Draw(im)
    for row, y in enumerate(range(15, 180, 30)):
        for x in range(15, 240, 30):
            d.ellipse((x - 5, y - 7, x + 5, y + 7), fill=(160, 60, 60) if row % 2 else (60, 60, 160))
    d.rectangle((70, 50, 170, 130), fill=(150, 150, 150))
    return _png(im)


def test_find_motifs_places_every_copy_with_its_colour():
    found = motifs.find_motifs(_balloons(), exclude=[(68, 48, 105, 85)], groups=2)
    assert 30 <= len(found.instances) <= 48
    assert len(found.groups) == 2
    assert 6 <= found.median_w <= 16
    assert not [i for i in found.instances if 75 < i.x < 165 and 55 < i.y < 125]
    assert motifs.find_motifs(_png(Image.new("RGB", (60, 60), (200, 200, 200)))).instances == []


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


def _results(s: Session, run_id: int) -> list[dict[str, Any]]:
    rows = s.query(RunEvent).filter(RunEvent.run_id == run_id, RunEvent.kind == "tool_result").order_by(RunEvent.seq)
    return [json.loads(e.payload_json) for e in rows]


def test_one_call_traces_a_wallpaper_and_a_white_point_cleans_colours(db_session: Session, tmp_path: Path):
    motif = {"kind": "ellipse", "params": {"cx": 0, "cy": 0, "rx": 5, "ry": 7}}
    sheet_box = {"x": 68, "y": 48, "width": 105, "height": 85}
    inside = {"x": 90, "y": 70, "width": 40, "height": 30}
    steps = [
        [
            _call(1, "set_white_point", region=inside),
            _call(2, "sample_colour", regions=[sheet_box], points=[[15, 15]]),
            _call(3, "colours"),
            _call(4, "trace_pattern", exclude=[sheet_box], colours=2),
            _call(5, "trace_pattern", exclude=[sheet_box], colours=2, motif=motif, id="balloons"),
            _call(6, "compare", regions=[sheet_box, {"x": 0, "y": 0, "width": 40, "height": 40}]),
            _call(7, "set_white_point"),
            _call(8, "set_white_point", region=sheet_box, target="white"),
            _call(9, "trace_pattern", region=inside),
            _call(10, "trace_pattern", motif={"kind": "nope"}),
            _call(11, "trace_pattern", exclude="all"),
            _call(12, "sample_colour", points="here"),
            _call(15, "trace_pattern", exclude=[sheet_box], colours=2, motif=motif, id="again", fills=["#112233"]),
        ],
        [_call(13, "list_shapes")],
        [_call(14, "list_shapes")],
    ]
    res = harness.run_redraw(
        db_session,
        _balloons(),
        llm_client=AuthorAndJudge([], steps),
        root=tmp_path,
        max_turns=2,
        retrospect=False,
    )
    answers = {r["id"]: r for r in _results(db_session, res.run.id)}
    assert "gains" in answers["a1"]["text"]
    assert len(json.loads(answers["a2"]["text"])["samples"]) == 2
    assert '"clean"' in answers["a3"]["text"]
    assert "call again with 'motif'" in answers["a4"]["text"]
    assert json.loads(answers["a5"]["text"])["added"] == ["balloons"]
    assert answers["a5"]["image_refs"], "a change shows its result"
    assert answers["a6"]["image_refs"]
    for bad in ("a7", "a8", "a10", "a11", "a12", "a15"):
        assert answers[bad]["is_error"], bad
    assert "No copies" in answers["a9"]["text"]
    # a restart rebuilds the traced shape and the white point from the ledger
    run = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    rebuilt = harness.rebuild_session(db_session, run, spec, root=tmp_path, client=None)
    assert [x.id for x in rebuilt.drawing.shapes] == ["balloons"]
    assert rebuilt.gains is not None


class _Judge:
    """A second model that answers from a list (text, or an error to raise); the author is scripted as usual."""

    def __init__(self, author: AuthorAndJudge, answers: list[Any]) -> None:
        self.author, self.answers = author, answers

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if req.system != judge.JUDGE_PROMPT:
            return self.author.complete(req)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return llm.LlmResponse(text=answer)

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise AssertionError("no batch in this test")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return None


@pytest.mark.parametrize("answers", [[llm.LlmError("a large model")], ["I like B", "still prose"]])
def test_a_judge_that_cannot_answer_reverts_nothing(db_session: Session, tmp_path: Path, answers: list[Any]):
    author = AuthorAndJudge(
        [], [[_call(1, "add_shape", **SHEET)], [_call(2, "judge")]] + [[_call(3, "list_shapes")]] * 12
    )
    res = harness.run_redraw(
        db_session, _picture(), llm_client=_Judge(author, list(answers)), root=tmp_path, max_turns=8, retrospect=False
    )
    results = _results(db_session, res.run.id)
    judged = next(r for r in results if r["name"] == "judge")
    assert judged["is_error"]
    assert "could not run" in judged["text"]
    assert '"sheet"' in next(r for r in results if r["name"] == "list_shapes")["text"]
    assert res.judgements == 0


def _finding(**kw: str) -> dict[str, str]:
    return {
        "subject_kind": "tool",
        "subject_name": "sample_colour",
        "priority": "note",
        "problem": "p",
        "expected": "e",
    } | kw


def test_every_finished_run_is_analysed_and_findings_are_filed(db_session: Session, tmp_path: Path):
    author = AuthorAndJudge([], [[_call(1, "sample_colour")], [_call(2, "sample_colour")], [_call(3, "list_shapes")]])
    author.findings = [
        _finding(priority="impairment", problem="one at a time", expected="a list"),
        _finding(subject_kind="odd", subject_name="", priority="urgent"),
        _finding(problem="", expected=""),
    ]
    res = harness.run_redraw(db_session, _picture(), llm_client=author, root=tmp_path, max_turns=2)
    assert res.run.status in ("budget_exhausted", "failed")
    assert [f.subject_kind for f in res.findings] == ["tool", "capability"]
    filed = db_session.query(ProblemReport).filter(ProblemReport.run_id == res.run.id).order_by(ProblemReport.id)
    assert [r.subject_name for r in filed] == ["sample_colour", "run"]
    counted = retrospective.signals(db_session, res.run.id)
    assert counted["longest_streak"] == {"tool": "sample_colour", "calls": 2}
    assert "CALL sample_colour" in retrospective.transcript(db_session, res.run.id)
    with pytest.raises(KeyError):
        retrospective.analyse(db_session, 999, client=author, model="m")


def test_a_long_record_is_cut_in_the_middle_and_a_bad_analysis_is_an_error(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    author = AuthorAndJudge([], [[_call(1, "colours")], [_call(2, "list_shapes")]])
    res = harness.run_redraw(db_session, _picture(), llm_client=author, root=tmp_path, max_turns=1, retrospect=False)
    monkeypatch.setattr(retrospective, "MAX_TRANSCRIPT_CHARS", 40)
    assert "characters left out" in retrospective.transcript(db_session, res.run.id)
    prose = AuthorAndJudge([], [])
    monkeypatch.setattr(prose, "complete", lambda req: llm.LlmResponse(text="nothing to say"))
    with pytest.raises(ValueError, match="findings"):
        retrospective.analyse(db_session, res.run.id, client=prose, model="m", artifact_root=tmp_path)


def test_retrospective_command_prints_what_was_found(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    ref = tmp_path / "ref.png"
    ref.write_bytes(_picture())
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")], [[_call(1, "add_shape", **SHEET)], [_call(2, "judge")], [_complete()]]
    )
    client.findings = [_finding(subject_name="colours", expected="better")]
    monkeypatch.setattr(llm, "StrataModelsClient", lambda *a, **k: client)  # type: ignore[arg-type]
    first = run_cli(cli.main, "redraw", str(ref), "--max-turns", "8")
    assert "tool:colours: better" in first.stdout
    assert "would help: better" in run_cli(cli.main, "retrospective", "1").stdout
    assert '"subject_name": "colours"' in run_cli(cli.main, "retrospective", "1", "--json").stdout
    client.findings = []
    assert "Nothing found." in run_cli(cli.main, "retrospective", "1").stdout
    assert run_cli(cli.main, "retrospective", "999", check=False).code != 0


# --- positions ---


def test_a_shape_in_the_wrong_place_is_found_and_moved(db_session: Session, tmp_path: Path):
    off = {**SHEET, "params": {"x": 56, "y": 15, "w": 60, "h": 80}, "fill": "#101010"}
    steps = [
        [
            _call(1, "add_shape", **off),
            _call(2, "check_positions", show=False),
            _call(
                3, "check_positions", ids=["sheet"], apply=True, region={"x": 40, "y": 10, "width": 90, "height": 100}
            ),
            _call(4, "check_positions", ids=["ghost"]),
            _call(5, "check_positions", ids="sheet"),
        ],
        [_call(6, "list_shapes")],
        [_call(7, "list_shapes")],
    ]
    res = harness.run_redraw(
        db_session, _picture(), llm_client=AuthorAndJudge([], steps), root=tmp_path, max_turns=2, retrospect=False
    )
    answers = {r["id"]: r for r in _results(db_session, res.run.id)}
    before = json.loads(answers["a2"]["text"])
    assert before["shapes"][0]["move"] == [-6, 5] or before["shapes"][0]["match_after"] > before["shapes"][0]["match"]
    after = json.loads(answers["a3"]["text"])
    assert after["moved"] == ["sheet"]
    assert after["position"]["placed"] > before["position"]["placed"]
    assert answers["a3"]["image_refs"]
    assert answers["a4"]["is_error"]
    assert answers["a5"]["is_error"]
    run = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    rebuilt = harness.rebuild_session(db_session, run, spec, root=tmp_path, client=None)
    assert rebuilt.drawing.find("sheet").offset != (0.0, 0.0)


def test_scores_are_one_for_the_same_picture_and_nothing_for_a_blank():
    ref = overlay.edges(_picture())
    assert overlay.score(ref, ref).score == 1.0
    blank = overlay.edges(_png(Image.new("RGB", (160, 120), (255, 255, 255))))
    assert overlay.score(ref, blank).score == 0.0
    assert overlay.best_move(ref, blank, "x") is None


# --- tracing the parts ---


def _card() -> bytes:
    """Dots on a ground, a sheet, a two-colour panel on it and some dark strokes."""
    im = Image.open(io.BytesIO(_balloons())).convert("RGB")
    d = ImageDraw.Draw(im)
    d.rectangle((70, 50, 170, 130), fill=(225, 222, 215))
    d.rectangle((75, 55, 105, 85), fill=(30, 60, 120))
    d.ellipse((82, 62, 98, 78), fill=(220, 180, 60))
    for x in (115, 128, 141, 154):
        d.line((x, 100, x, 120), fill=(25, 25, 35), width=3)
    return _png(im)


PARTS = [
    {"id": "paper", "box": [70, 50, 101, 81], "how": "plain", "white": True},
    {"id": "card", "box": [75, 55, 31, 31], "how": "flat", "colours": 3},
    {"id": "words", "box": [110, 95, 52, 30], "how": "ink"},
    {"id": "dots", "how": "pattern", "colours": 2},
]


def test_one_call_traces_every_part_in_place(db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    if sys.platform == "win32":  # potrace is a POSIX package: a stand-in outline keeps the rest of the path tested
        monkeypatch.setattr(parts, "trace_mask", lambda mask, **_k: "M 0 0 L 4 0 L 4 4 Z" if mask.any() else None)
    steps = [
        [_call(1, "trace_parts", parts=PARTS)],
        [
            _call(2, "trace_parts", parts=[{"id": "card", "box": [75, 55, 31, 31], "how": "flat", "colours": 2}]),
            _call(3, "edit_shape", id="dots", recolour={"#000000": "#ffffff"}),
            _call(4, "edit_shape", id="paper", recolour={"#000000": "#ffffff"}),
            _call(5, "trace_parts", parts=[{"id": "none", "box": [0, 0, 5, 5], "how": "ink"}], show=False),
            _call(6, "trace_parts", parts=[]),
            _call(7, "trace_parts", parts=[{"id": "x", "how": "magic"}]),
            _call(8, "trace_parts", parts=[PARTS[0], PARTS[0]]),
            _call(9, "trace_parts", parts=[{"id": "x", "how": "flat"}]),
        ],
        [_call(10, "list_shapes")],
        [_call(11, "list_shapes")],
    ]
    res = harness.run_redraw(
        db_session, _card(), llm_client=AuthorAndJudge([], steps), root=tmp_path, max_turns=3, retrospect=False
    )
    answers = {r["id"]: r for r in _results(db_session, res.run.id)}
    first = json.loads(answers["a1"]["text"])
    assert set(first["drawn"]) == {"paper", "card", "words", "dots"}
    assert first["patterns"]["dots"]["copies"] > 20
    assert len(answers["a1"]["image_refs"]) == 2, "the result, and the close-ups"
    for bad in ("a4", "a6", "a7", "a8", "a9"):
        assert answers[bad]["is_error"], bad
    assert json.loads(answers["a5"]["text"])["nothing_found"] == ["none"]
    run = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    rebuilt = harness.rebuild_session(db_session, run, spec, root=tmp_path, client=None)
    ids = [x.id for x in rebuilt.drawing.shapes]
    assert ids[:3] == ["ground", "dots", "paper"], "ground, pattern, sheet: the order they lie in"
    assert ids[-1] == "words"
    assert ids.count("card") == 1, "a part traced again replaces itself"
    # The close-ups stay in view: they are pinned, not dropped after one turn.
    state = json.loads(run.state_json)
    assert any(m.get("pinned_images") and "Pinned" in str(m.get("content")) for m in state["messages"])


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
    assert parts.close_ups(_picture(), [], {}).startswith(b"\x89PNG")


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


# --- what the review found ---


def test_a_failed_preview_keeps_the_change_and_says_so(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def full(*_a: object, **_k: object) -> bytes:
        raise OSError("disk full")

    monkeypatch.setattr(compare, "side_by_side", full)  # the disk is the external here
    steps = [
        [_call(1, "add_shape", **SHEET), _call(2, "check_positions", apply=True)],
        [_call(3, "list_shapes")],
        [_call(4, "list_shapes")],
    ]
    res = harness.run_redraw(
        db_session, _picture(), llm_client=AuthorAndJudge([], steps), root=tmp_path, max_turns=2, retrospect=False
    )
    answers = {r["id"]: r for r in _results(db_session, res.run.id)}
    assert not answers["a1"]["is_error"]
    assert "disk full" in answers["a1"]["text"]


@pytest.mark.skipif(sys.platform == "win32", reason="potrace is a POSIX system package")
def test_retracing_keeps_other_parts_and_a_failed_trace_keeps_the_white_point(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    card = {"id": "card", "box": [75, 55, 31, 31], "how": "flat", "colours": 2}
    title = {"id": "card_title", "box": [70, 50, 101, 81], "how": "plain"}
    real = parts.ink

    def broken(png: bytes, part: parts.Part) -> list[Shape]:
        if part.id == "bad":
            raise RuntimeError("potrace is not installed on PATH.")
        return real(png, part)

    monkeypatch.setattr(parts, "ink", broken)
    white = {"id": "w", "box": [70, 50, 101, 81], "how": "plain", "white": True}
    steps = [
        [
            _call(1, "trace_parts", parts=[card, title]),
            _call(2, "trace_parts", parts=[card]),
            _call(3, "trace_parts", parts=[white, {"id": "bad", "box": [0, 0, 20, 20], "how": "ink"}]),
            _call(4, "colours"),
            _call(5, "list_shapes"),
            _call(8, "trace_parts", parts=[{"id": "card_1", "box": [0, 0, 20, 20], "how": "plain"}]),
            _call(9, "list_shapes"),
        ],
        [_call(6, "list_shapes")],
        [_call(7, "list_shapes")],
    ]
    res = harness.run_redraw(
        db_session, _card(), llm_client=AuthorAndJudge([], steps), root=tmp_path, max_turns=2, retrospect=False
    )
    answers = {r["id"]: r for r in _results(db_session, res.run.id)}
    assert answers["a3"]["is_error"]
    assert '"clean"' not in answers["a4"]["text"]
    assert '"card_title"' in answers["a5"]["text"]
    # a part named like another part's layer does not delete it
    assert answers["a8"]["is_error"]
    assert '"card_1"' in answers["a9"]["text"]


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
    assert overlay.edges(_png(Image.new("RGB", (100, 1), (0, 0, 0)))).sum() == 0
    same = motifs.find_motifs(_balloons(), exclude=[(68, 48, 105, 85)], groups=8)
    assert {i.group for i in same.instances} == set(range(len(same.groups)))
    with pytest.raises(ValueError, match="reason"):
        judge.parse_verdict('{"closer": "A", "good_enough": "yes"}')


def test_an_unfinished_run_is_not_analysed_and_a_finished_one_only_once(db_session: Session, tmp_path: Path):
    author = AuthorAndJudge([], [[_call(1, "list_shapes")], [_call(2, "list_shapes")], [_call(3, "list_shapes")]])
    res = harness.run_redraw(db_session, _picture(), llm_client=author, root=tmp_path, max_turns=1)
    run = db_session.get_one(AgentRun, res.run.id)
    assert retrospective.analysed(db_session, run.id)
    assert harness.analyse_once(db_session, run, client=author, root=tmp_path) == []
    queued = engine.create_run(db_session, engine.RunSpec.model_validate_json(run.spec_json))
    with pytest.raises(ValueError, match="not finished"):
        retrospective.analyse(db_session, queued.id, client=author, model="m")
    # the worker analyses a parked redraw when it ends
    queued.status = "failed"
    db_session.commit()
    author.findings = []
    worker.step_one(db_session, queued.id, llm_client=author, artifact_root=tmp_path)
    assert not retrospective.analysed(db_session, queued.id), "an already finished run is only summarised"
    worker._finish(db_session, queued, tmp_path, author)  # pyright: ignore[reportPrivateUsage]
    assert retrospective.analysed(db_session, queued.id)


@pytest.mark.skipif(sys.platform == "win32", reason="potrace is a POSIX system package")
def test_failed_close_ups_are_said_and_the_trace_is_kept(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def full(*_a: object, **_k: object) -> bytes:
        raise OSError("disk full")

    monkeypatch.setattr(parts, "close_ups", full)  # the disk is the external here
    steps = [[_call(1, "trace_parts", parts=PARTS)], [_call(2, "list_shapes")], [_call(3, "list_shapes")]]
    res = harness.run_redraw(
        db_session, _card(), llm_client=AuthorAndJudge([], steps), root=tmp_path, max_turns=2, retrospect=False
    )
    answer = _results(db_session, res.run.id)[0]
    assert not answer["is_error"]
    assert "close_ups_not_shown" in answer["text"]


@pytest.mark.skipif(sys.platform == "win32", reason="potrace is a POSIX system package")
def test_a_part_called_ground_keeps_its_backdrop_and_a_failed_replay_stops(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    pattern = {"id": "ground", "how": "pattern", "colours": 2}
    steps = [[_call(1, "trace_parts", parts=[pattern])], [_call(2, "list_shapes")], [_call(3, "list_shapes")]]
    res = harness.run_redraw(
        db_session, _card(), llm_client=AuthorAndJudge([], steps), root=tmp_path, max_turns=2, retrospect=False
    )
    run = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    rebuilt = harness.rebuild_session(db_session, run, spec, root=tmp_path, client=None)
    assert [x.id for x in rebuilt.drawing.shapes] == ["ground-under", "ground"]

    def gone(*_a: object, **_k: object) -> None:
        raise RuntimeError("potrace is not installed on PATH.")

    monkeypatch.setattr(parts, "pattern", gone)
    with pytest.raises(RuntimeError, match="Could not rebuild"):
        harness.rebuild_session(db_session, run, spec, root=tmp_path, client=None)


def test_a_run_lists_what_it_was_given_and_what_was_accepted(db_session: Session, tmp_path: Path):
    client = AuthorAndJudge(
        [("B", "yes"), ("A", "yes")], [[_call(1, "add_shape", **SHEET)], [_call(2, "judge")], [_complete()]]
    )
    res = harness.run_redraw(db_session, _picture(), llm_client=client, root=tmp_path, max_turns=8, retrospect=False)
    assert [p.label for p in store.run_pictures(db_session, res.run.id)] == ["Original", "Final drawing"]
    child = store.list_child_runs(db_session, res.run.id)[0]
    assert [p.label for p in store.run_pictures(db_session, child.id)] == ["Original", "Drawing A", "Drawing B"]
    with pytest.raises(KeyError):
        store.run_pictures(db_session, 999)


def test_the_accepted_order_is_the_runs_own_even_for_a_drawing_stored_before(db_session: Session, tmp_path: Path):
    other = {**SHEET, "id": "other", "params": {"x": 10, "y": 10, "w": 20, "h": 20}}

    def once() -> int:
        client = AuthorAndJudge(
            [("B", "no"), ("A", "no")] * 3,
            [
                [_call(1, "add_shape", **SHEET), _call(2, "judge")],
                [_call(3, "add_shape", **other), _call(4, "judge")],
                [_call(5, "remove_shape", id="other"), _call(6, "judge")],
                [_call(7, "list_shapes")],
                [_call(8, "list_shapes")],
            ],
        )
        return harness.run_redraw(
            db_session, _picture(), llm_client=client, root=tmp_path, max_turns=9, retrospect=False
        ).run.id

    first, second = once(), once()
    for run_id in (first, second):  # X, Y, then X again: the run's drawing is X, in both runs
        accepted = store.accepted_drawings(db_session, run_id)
        assert len(accepted) == 3
        assert accepted[0] == accepted[2] != accepted[1]
        latest = harness.latest_approved(db_session, run_id)
        assert latest is not None
        assert latest.sha256 == accepted[0]
        labels = [p.label for p in store.run_pictures(db_session, run_id)]
        assert labels == ["Original", "Final drawing", "Accepted drawing 1"]


def test_a_same_verdict_that_is_good_enough_settles_the_approved_drawing(db_session: Session, tmp_path: Path):
    # The first step is kept but not good enough; a later step the judge cannot tell from it ("same") is good enough, so the
    # approved drawing is, and Complete is not refused because that step was reverted.
    client = AuthorAndJudge(
        [("B", "no"), ("A", "no"), ("same", "yes"), ("same", "yes")],
        [
            [_call(1, "add_shape", **SHEET)],
            [_call(2, "judge")],
            [_call(3, "add_shape", id="dot", kind="rect", params={"x": 1, "y": 1, "w": 2, "h": 2}, fill="#111111")],
            [_call(4, "judge")],
            [_complete()],
        ],
    )
    res = harness.run_redraw(db_session, _picture(), llm_client=client, root=tmp_path, max_turns=8)
    assert res.run.status == "done", res
    _, svg = artifacts.read_bytes(db_session, str(res.svg_sha256), root=tmp_path)
    assert b'id="sheet"' in svg
    assert b'id="dot"' not in svg


def test_settles_only_when_good_enough_and_kept_or_the_same():
    assert judge.settles("better", "yes", True)
    assert judge.settles("same", "yes", False)
    assert not judge.settles("worse", "yes", False)
    assert not judge.settles("unverified", "yes", False)
    assert not judge.settles("same", "no", False)
    assert not judge.settles("same", "unverified", False)
