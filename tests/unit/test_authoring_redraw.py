"""The Redraw kind: the redraw task's shapes, render and pairwise judge as a keep-revert kind, the reference shown to the
author at the start."""

import io
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from strataagent.authoring.kind import KINDS, ReaderContext
from strataagent.authoring.kinds import redraw as rk
from strataagent.redraw.judge import JudgeFailed, Judgement

SHEET = {"id": "sheet", "kind": "rect", "params": {"x": 10, "y": 10, "w": 60, "h": 40}, "fill": "#cc3322"}


@pytest.fixture
def brief(tmp_path: Path) -> dict[str, Any]:
    path = tmp_path / "ref.png"
    Image.new("RGB", (120, 80), "#336699").save(path)
    return {"image": str(path), "brief": "a red sheet on blue", "criteria": ["A red sheet sits on a blue ground"]}


def test_the_kind_is_keep_revert_and_shows_the_reference_not_its_path(brief: dict[str, Any]):
    kind = KINDS["redraw"]
    assert kind.mode == "keep_revert"
    assert kind.criteria_of(brief) == ["A red sheet sits on a blue ground"]
    assert kind.criteria_of({"image": brief["image"]}) == kind.criteria
    data, media = kind.reference(brief)  # type: ignore[misc]
    assert media == "image/png"
    assert data[:4] == b"\x89PNG"
    said = kind.public(brief)
    assert "image" not in said
    assert said["size"] == "120x80"


def test_a_shape_list_is_checked_and_a_patch_adds_edits_and_removes(brief: dict[str, Any]):
    assert rk.shape_problems({"shapes": [SHEET]}) == []
    assert rk.shape_problems({"shapes": [{"kind": "blob"}]})
    assert rk.shape_problems({"nope": 1})
    art, errs = rk.apply_patch(
        brief,
        {"shapes": [SHEET]},
        {"add": [{"kind": "ellipse", "params": {"cx": 5, "cy": 5, "rx": 3, "ry": 3}, "fill": "#ffffff"}]},
    )
    assert not errs
    assert [s["id"] for s in art["shapes"]] == ["sheet", "s2"]
    art, errs = rk.apply_patch(brief, art, {"edit": [{"id": "sheet", "fill": "#00ff00", "dx": 5}], "remove": ["s2"]})
    assert not errs
    assert [s["id"] for s in art["shapes"]] == ["sheet"]
    assert art["shapes"][0]["fill"] == "#00ff00"
    assert art["shapes"][0]["offset"] == [5.0, 0.0]
    same, errs = rk.apply_patch(brief, art, {"remove": ["missing"]})
    assert same == art
    assert errs
    assert rk.apply_patch(brief, art, {})[1]


def test_the_drawing_renders_as_a_png_and_one_that_cannot_is_a_code_problem(brief: dict[str, Any]):
    data, media = rk.render_png(brief, {"shapes": [SHEET]})
    assert media == "image/png"
    assert data[:4] == b"\x89PNG"
    assert rk.code_checks(brief, {"shapes": [SHEET]}) == []
    bad = {"shapes": [{**SHEET, "fill": "not a colour"}]}
    assert rk.code_checks(brief, bad)


def _ctx() -> ReaderContext:
    return ReaderContext(tool=SimpleNamespace(session=None, run_id=1, artifact_root=None), client=object())


def test_the_judge_reader_asks_the_pairwise_judge_with_the_reference(
    brief: dict[str, Any], monkeypatch: pytest.MonkeyPatch
):
    asked: list[dict[str, Any]] = []

    def fake(_ctx_: Any, **kw: Any) -> Judgement:
        asked.append(kw)
        return Judgement(verdict="better", done="yes", worst_part="edges", reason="closer")

    monkeypatch.setattr(rk.judge, "judge_step", fake)
    monkeypatch.setattr(rk.artifacts, "store_bytes", lambda _s, data, **_k: SimpleNamespace(sha256=f"sha{len(data)}"))
    got = rk.judge_reader(brief, {"shapes": [SHEET]}, "m", None, _ctx())
    assert got["verdict"] == "better"
    assert got["done"] == "yes"
    assert rk.judge_passes(got)[0]
    assert rk.judge_done(got)
    assert asked[0]["rubric"] == ["A red sheet sits on a blue ground"]
    assert asked[0]["previous_sha"] != asked[0]["candidate_sha"]  # the blank drawing against the first draft


def test_a_judge_that_cannot_run_is_an_error_not_a_verdict(brief: dict[str, Any], monkeypatch: pytest.MonkeyPatch):
    def boom(_c: Any, **_k: Any) -> Judgement:
        raise JudgeFailed("no answer")

    monkeypatch.setattr(rk.judge, "judge_step", boom)
    monkeypatch.setattr(rk.artifacts, "store_bytes", lambda _s, data, **_k: SimpleNamespace(sha256="x"))
    with pytest.raises(RuntimeError, match="could not run"):
        rk.judge_reader(brief, {"shapes": []}, "m", None, _ctx())


def test_repeated_judge_complaints_reach_the_legacy_step_once_without_double_formatting(
    brief: dict[str, Any], monkeypatch: pytest.MonkeyPatch
):
    asked: list[dict[str, Any]] = []

    def fake(_ctx_: Any, **kw: Any) -> Judgement:
        asked.append(kw)
        return Judgement(verdict="better", done="yes", worst_part="edges", reason="closer")

    complaint = "the barn has drifted outside the drawing"
    monkeypatch.setattr(rk.judge, "judge_step", fake)
    monkeypatch.setattr(rk.artifacts, "store_bytes", lambda _s, data, **_k: SimpleNamespace(sha256=f"sha{len(data)}"))
    ctx = ReaderContext(
        tool=SimpleNamespace(session=None, run_id=1, artifact_root=None),
        client=object(),
        previous_finding=complaint,
    )
    rk.judge_reader(brief, {"shapes": [SHEET]}, "m", None, ctx)
    assert asked[0]["repeat_note"].count(complaint) == 1
    assert asked[0]["repeat_note"] == complaint


def test_a_text_shape_is_drawn_in_the_bundled_font(brief: dict[str, Any]):
    label = {"id": "label", "kind": "text", "params": {"x": 5, "y": 40, "size": 30, "text": "Hello"}, "fill": "#000000"}
    data, _media = rk.render_png(brief, {"shapes": [label]})
    with Image.open(io.BytesIO(data)) as im:
        assert min(im.convert("L").get_flattened_data()) < 128  # ink on the white ground
    assert rk.code_checks(brief, {"shapes": [label]}) == []
