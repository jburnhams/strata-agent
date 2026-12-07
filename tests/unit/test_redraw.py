"""Unit tests for the redraw task: drawing model, image tools, pairwise judge and the harness loop."""

import io
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw
from sqlalchemy.orm import Session
from strata_python.testing import run_cli

from strataagent import artifacts, cli, engine, llm, settings, worker
from strataagent.models import AgentRun, RunEvent
from strataagent.redraw import colour, compare, drawing, harness, judge, lattice
from strataagent.redraw.drawing import Drawing, Shape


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

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.models.append(req.model)
        if req.model == settings.redraw_judge_model():
            closer, good = self.verdicts[self.judge_calls]
            self.judge_calls += 1
            return llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id=f"j{self.judge_calls}",
                        name="report_verdict",
                        arguments={"closer": closer, "good_enough": good, "worst_part": "the sheet", "reason": "r"},
                    )
                ]
            )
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


def test_verdict_tool_refuses_incomplete_verdicts():
    spec = judge.make_verdict_tool()
    ctx: Any = None
    assert spec.handler(ctx, {"closer": "C", "good_enough": "yes", "reason": "r"}).is_error
    assert spec.handler(ctx, {"closer": "A", "good_enough": "maybe", "reason": "r"}).is_error
    assert spec.handler(ctx, {"closer": "A", "good_enough": "yes", "reason": " "}).is_error
    ok = spec.handler(ctx, {"closer": "A", "good_enough": "yes", "reason": "r"})
    assert ok.ending_status == "done"


def test_author_and_judge_must_differ(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="both"):
        harness.run_redraw(db_session, _picture(), model="m", judge_model="m", root=tmp_path)
