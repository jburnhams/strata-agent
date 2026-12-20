"""The redraw pixel tools as tools of the Redraw kind: each sees the author's drawing, a change it makes is a version of the
artifact, and a rebuild replays it."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from redraw_support import balloons, card, picture
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.svg import Shape

from strataagent import engine, llm
from strataagent.authoring import runner
from strataagent.authoring.kind import KINDS
from strataagent.authoring.kinds import redraw as rk
from strataagent.models import AgentRun, RunEvent
from strataagent.redraw import compare, parts

SHEET = {"id": "sheet", "kind": "rect", "params": {"x": 50, "y": 20, "w": 60, "h": 80}, "fill": "#f5f5f0"}
MODELS = {"author": "author-model", "judge": "judge-model"}


class Author:
    """Scripted `LlmClient`: the author's turns, one list of tool calls each."""

    def __init__(self, steps: list[list[llm.LlmToolCall]]) -> None:
        self.steps = list(steps)

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        return llm.LlmResponse(tool_calls=self.steps.pop(0))

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise AssertionError("no batch in this test")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return None


def _call(i: int, name: str, **args: Any) -> llm.LlmToolCall:
    return llm.LlmToolCall(id=f"a{i}", name=name, arguments=args)


def _run(db: Session, tmp: Path, picture: bytes, steps: list[list[llm.LlmToolCall]]):
    image = tmp / "ref.png"
    image.write_bytes(picture)
    brief = {"image": str(image)}
    res, art = runner.run_authoring(
        db,
        KINDS["redraw"],
        brief,
        models=MODELS,
        llm_client=Author([*steps, [_call(90, "list_shapes")]]),
        root=tmp,
        max_turns=len(steps),
    )
    return res, art


def _answers(s: Session, run_id: int) -> dict[str, dict[str, Any]]:
    rows = s.scalars(
        select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.kind == "tool_result").order_by(RunEvent.seq)
    )
    return {str(json.loads(e.payload_json)["id"]): json.loads(e.payload_json) for e in rows}


def _rebuilt(s: Session, run_id: int, tmp: Path):
    run = s.get_one(AgentRun, run_id)
    return runner.rebuild_session(run, engine.RunSpec.model_validate_json(run.spec_json), s, root=tmp)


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
    ]
    res, _art = _run(db_session, tmp_path, balloons(), steps)
    answers = _answers(db_session, res.run.id)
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
    rebuilt = _rebuilt(db_session, res.run.id, tmp_path)
    assert [s["id"] for s in rebuilt.artifact["shapes"]] == ["balloons"]
    assert rebuilt.state["redraw"].gains is not None


def test_a_shape_in_the_wrong_place_is_found_and_moved(db_session: Session, tmp_path: Path):
    off = {**SHEET, "params": {"x": 56, "y": 15, "w": 60, "h": 80}, "fill": "#101010"}
    steps = [
        [
            _call(1, "write", artifact={"shapes": [off]}),
            _call(2, "check_positions", show=False),
            _call(
                3, "check_positions", ids=["sheet"], apply=True, region={"x": 40, "y": 10, "width": 90, "height": 100}
            ),
            _call(4, "check_positions", ids=["ghost"]),
            _call(5, "check_positions", ids="sheet"),
        ],
        [_call(6, "list_shapes")],
    ]
    res, _art = _run(db_session, tmp_path, picture(), steps)
    answers = _answers(db_session, res.run.id)
    before = json.loads(answers["a2"]["text"])
    assert before["shapes"][0]["move"] == [-6, 5] or before["shapes"][0]["match_after"] > before["shapes"][0]["match"]
    after = json.loads(answers["a3"]["text"])
    assert after["moved"] == ["sheet"]
    assert after["position"]["placed"] > before["position"]["placed"]
    assert answers["a3"]["image_refs"]
    assert answers["a4"]["is_error"]
    assert answers["a5"]["is_error"]
    rebuilt = _rebuilt(db_session, res.run.id, tmp_path)
    assert rebuilt.artifact["shapes"][0]["offset"] != [0.0, 0.0]
    assert rebuilt.version >= 2


def test_one_call_traces_every_part_in_place(db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    if sys.platform == "win32":  # potrace is a POSIX package: a stand-in outline keeps the rest of the path tested
        monkeypatch.setattr(parts, "trace_mask", lambda mask, **_k: "M 0 0 L 4 0 L 4 4 Z" if mask.any() else None)
    all_parts = [
        {"id": "paper", "box": [70, 50, 101, 81], "how": "plain", "white": True},
        {"id": "card", "box": [75, 55, 31, 31], "how": "flat", "colours": 3},
        {"id": "words", "box": [110, 95, 52, 30], "how": "ink"},
        {"id": "dots", "how": "pattern", "colours": 2},
    ]
    steps = [
        [_call(1, "trace_parts", parts=all_parts)],
        [
            _call(2, "trace_parts", parts=[{"id": "card", "box": [75, 55, 31, 31], "how": "flat", "colours": 2}]),
            _call(3, "edit", patch={"edit": [{"id": "dots", "recolour": {"#000000": "#ffffff"}}]}),
            _call(5, "trace_parts", parts=[{"id": "none", "box": [0, 0, 5, 5], "how": "ink"}], show=False),
            _call(6, "trace_parts", parts=[]),
            _call(7, "trace_parts", parts=[{"id": "x", "how": "magic"}]),
            _call(8, "trace_parts", parts=[all_parts[0], all_parts[0]]),
            _call(9, "trace_parts", parts=[{"id": "x", "how": "flat"}]),
        ],
    ]
    res, _art = _run(db_session, tmp_path, card(), steps)
    answers = _answers(db_session, res.run.id)
    first = json.loads(answers["a1"]["text"])
    assert set(first["drawn"]) == {"paper", "card", "words", "dots"}
    assert first["patterns"]["dots"]["copies"] > 20
    assert len(answers["a1"]["image_refs"]) == 2, "the result, and the close-ups"
    for bad in ("a6", "a7", "a8", "a9"):
        assert answers[bad]["is_error"], bad
    assert json.loads(answers["a5"]["text"])["nothing_found"] == ["none"]
    rebuilt = _rebuilt(db_session, res.run.id, tmp_path)
    ids = [s["id"] for s in rebuilt.artifact["shapes"]]
    assert ids[:3] == ["ground", "dots", "paper"], "ground, pattern, sheet: the order they lie in"
    assert ids[-1] == "words"
    assert ids.count("card") == 1, "a part traced again replaces itself"


def test_the_kind_offers_the_pixel_tools_and_only_the_changing_ones_are_replayed():
    kind = KINDS["redraw"]
    assert set(kind.replayed_tools) <= set(rk.PIXEL_TOOLS)
    assert "colours" not in kind.replayed_tools


def test_a_failed_preview_keeps_the_change_and_says_so(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def full(*_a: object, **_k: object) -> bytes:
        raise OSError("disk full")

    monkeypatch.setattr(compare, "side_by_side", full)  # the disk is the external here
    motif = {"kind": "ellipse", "params": {"cx": 0, "cy": 0, "rx": 5, "ry": 7}}
    sheet_box = {"x": 68, "y": 48, "width": 105, "height": 85}
    steps = [[_call(1, "trace_pattern", exclude=[sheet_box], colours=2, motif=motif, id="balloons")]]
    res, art = _run(db_session, tmp_path, balloons(), steps)
    answers = _answers(db_session, res.run.id)
    assert not answers["a1"]["is_error"]
    assert "disk full" in answers["a1"]["text"]
    assert art is None or [s["id"] for s in art["shapes"]] == ["balloons"]


@pytest.mark.skipif(sys.platform == "win32", reason="potrace is a POSIX system package")
def test_retracing_keeps_other_parts_and_a_failed_trace_keeps_the_white_point(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    card_part = {"id": "card", "box": [75, 55, 31, 31], "how": "flat", "colours": 2}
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
            _call(1, "trace_parts", parts=[card_part, title]),
            _call(2, "trace_parts", parts=[card_part]),
            _call(3, "trace_parts", parts=[white, {"id": "bad", "box": [0, 0, 20, 20], "how": "ink"}]),
            _call(4, "colours"),
            _call(5, "list_shapes"),
            _call(8, "trace_parts", parts=[{"id": "card_1", "box": [0, 0, 20, 20], "how": "plain"}]),
            _call(9, "list_shapes"),
        ]
    ]
    res, _art = _run(db_session, tmp_path, card(), steps)
    answers = _answers(db_session, res.run.id)
    assert answers["a3"]["is_error"]
    assert '"clean"' not in answers["a4"]["text"]
    assert '"card_title"' in answers["a5"]["text"]
    # a part named like another part's layer does not delete it
    assert answers["a8"]["is_error"]
    assert '"card_1"' in answers["a9"]["text"]


@pytest.mark.skipif(sys.platform == "win32", reason="potrace is a POSIX system package")
def test_failed_close_ups_are_said_and_the_trace_is_kept(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def full(*_a: object, **_k: object) -> bytes:
        raise OSError("disk full")

    monkeypatch.setattr(parts, "close_ups", full)  # the disk is the external here
    res, _art = _run(
        db_session,
        tmp_path,
        card(),
        [[_call(1, "trace_parts", parts=[{"id": "dots", "how": "pattern", "colours": 2}])]],
    )
    answer = _answers(db_session, res.run.id)["a1"]
    assert not answer["is_error"]
    assert "close_ups_not_shown" in answer["text"]


@pytest.mark.skipif(sys.platform == "win32", reason="potrace is a POSIX system package")
def test_a_part_called_ground_keeps_its_backdrop_and_a_failed_replay_stops(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    res, _art = _run(
        db_session,
        tmp_path,
        card(),
        [[_call(1, "trace_parts", parts=[{"id": "ground", "how": "pattern", "colours": 2}])]],
    )
    rebuilt = _rebuilt(db_session, res.run.id, tmp_path)
    assert [s["id"] for s in rebuilt.artifact["shapes"]] == ["ground-under", "ground"]

    def gone(*_a: object, **_k: object) -> None:
        raise RuntimeError("potrace is not installed on PATH.")

    monkeypatch.setattr(parts, "pattern", gone)
    with pytest.raises(RuntimeError, match="Could not rebuild"):
        _rebuilt(db_session, res.run.id, tmp_path)


def test_a_bad_region_is_said_and_the_tools_reject_nothing_they_cannot_read(db_session: Session, tmp_path: Path):
    steps = [
        [
            _call(1, "colours", region={"x": 0, "y": 0, "width": 0, "height": 5}),
            _call(2, "colours", region="here"),
            _call(3, "compare", region=[1, 2, 3]),
        ]
    ]
    res, _art = _run(db_session, tmp_path, picture(), steps)
    answers = _answers(db_session, res.run.id)
    assert all(answers[k]["is_error"] for k in ("a1", "a2", "a3"))
