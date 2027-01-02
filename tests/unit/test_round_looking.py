"""A model that is told nothing looks at the boards: what code settles from it, and what the reviewer must."""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent.roundreview import looking
from strataagent.roundreview.kit import Kit


def _round(rid: str, *, step: int = 0, show: str | None = None, drawn: bool = True) -> dict[str, Any]:
    tiles = [("dog", "etch:dog"), ("dig", "etch:dig"), ("sun", "☀️")]
    return {
        "id": rid, "level": step, "shot": f"{rid}.png", "said": [],
        "blind": {"prompt": "Which one is the dog?", "say": "", **({"show": show} if show else {}),
                  "options": [{"id": w, "word": w, "picture": p if drawn else w} for w, p in tiles]},
        "key": {"options": [{"id": w, "correct": w == "dog"} for w, _ in tiles]},
    }  # fmt: skip


def _kit(root: Path, *rounds: dict[str, Any], played: bool = False) -> Kit:
    for r in rounds:
        (root / r["shot"]).write_bytes(b"png")
        (root / f"{r['id']}-played.png").write_bytes(b"png")
    report = [
        {"id": r["id"], "issues": [{"code": "STUCK", "message": "no way on"}], "played": {"pressed": ["sun"], "shot": f"{r['id']}-played.png"}}
        for r in rounds
    ]  # fmt: skip
    if played:
        (root / "render-report.json").write_text(json.dumps({"ok": True, "rounds": report}))
    return Kit(root, {"kind": {}, "rounds": list(rounds)})


TWO_DOGS = [
    {"where": "left", "shows": ["dog"]},
    {"where": "middle", "shows": ["a dog", "hole"]},
    {"where": "right", "shows": ["sun"]},
]
DOUBT = {"picture": 2, "sees": "A green triangle.", "trouble": "It does not look like a road."}


def _look(**said: Any) -> looking.Look:
    return looking.Look.model_validate(said)


def test_two_drawings_of_the_word_asked_for_clash_whatever_each_is_for(tmp_path: Path) -> None:
    kit = _kit(tmp_path, _round("r1"))
    (found,) = looking.findings(kit, {"r1": _look(pictures=TWO_DOGS)})
    assert (found.severity, found.category, found.title) == ("major", "ambiguous", "More than one picture shows “dog”")
    assert found.evidence.endswith("left: dog; middle: a dog, hole")
    assert looking.findings(kit, {"r1": _look(pictures=TWO_DOGS[1:])}) == []


@pytest.mark.parametrize("r", [_round("r1", show="etch:dog"), _round("r1", drawn=False)])
def test_a_round_that_shows_the_thing_as_well_as_asking_for_it_may_have_two(tmp_path: Path, r: dict[str, Any]) -> None:
    assert looking.findings(_kit(tmp_path, r), {"r1": _look(pictures=TWO_DOGS)}) == []


def test_one_of_a_row_left_alone_is_a_doubt_the_reviewer_settles(tmp_path: Path) -> None:
    """Four monkeys drawn as three and one are no broken row: as a finding by code alone it withdrew good rounds."""
    kit = _kit(tmp_path, _round("r1"))
    looks = {"r1": _look(left_alone="the third box", doubts=[DOUBT])}
    assert looking.findings(kit, looks) == []
    assert "D1 (r1, picture 1): the third box One of a row is left alone" in looking.text(looks)
    said = [{"doubt": "D1", "holds": "no", "why": "It is a group to count."}]
    assert looking.gate({"look_check": said}, looks) == ["`look_check` does not settle D2."]
    assert looking.findings(kit, looks, said) == []
    said[0] |= {"holds": "major", "why": "The pattern's last box is alone."}
    (found,) = looking.findings(kit, looks, said)
    assert (found.severity, found.category, found.evidence) == ("major", "visual", "The pattern's last box is alone.")


def test_every_doubt_is_settled_and_only_a_real_one_is_a_finding(tmp_path: Path) -> None:
    kit = _kit(tmp_path, _round("r1"))
    looks = {"r1": _look(doubts=[DOUBT, {"trouble": "The sun is small."}])}
    told = looking.text(looks)
    assert "D1 (r1, picture 2): A green triangle. It does not look like a road." in told
    assert "`look_check` is required" in looking.gate({}, looks)[0]
    said = [{"doubt": "d1", "holds": "major", "why": "No road to see."}]
    assert looking.gate({"look_check": said}, looks) == ["`look_check` does not settle D2."]
    said.append({"doubt": "D2", "holds": "no", "why": "It is as big as the rest."})
    assert looking.gate({"look_check": said}, looks) == []
    (found,) = looking.findings(kit, looks, said)
    assert (found.round, found.title, found.evidence) == ("r1", "It does not look like a road.", "No road to see.")
    said[0]["holds"] = "minor"
    assert [f.severity for f in looking.findings(kit, looks, said)] == ["minor"]
    assert "look_check 1: why" in looking.gate({"look_check": [{"doubt": "D1", "holds": "major"}]}, looks)[0]
    assert looking.gate({}, {"r1": _look()}) == []
    assert looking.text({}) == ""


def test_the_looker_is_told_what_is_asked_and_shown_the_board_before_and_after(tmp_path: Path) -> None:
    kit = _kit(tmp_path, _round("r1"), played=True)
    asked: list[tuple[str, int]] = []

    def look_fn(prompt: str, shots: Sequence[Path], model: str) -> Mapping[str, Any]:
        asked.append((prompt, len(shots)))
        return {"doubts": [DOUBT] * 9}

    assert len(looking.look(kit, kit.rounds[0], look_fn, "m").doubts) == looking.MAX_DOUBTS
    ((prompt, shots),) = asked
    assert shots == 2
    assert '"Which one is the dog?"' in prompt
    assert "the same screen after" in prompt
    assert "dig" not in prompt  # what a tile is for is what it must not be told
    with pytest.raises(ValueError, match="trouble"):
        looking.look(kit, kit.rounds[0], lambda *_: {"doubts": [{"picture": 1}]}, "m")


def test_each_step_is_looked_at_before_any_twice(tmp_path: Path) -> None:
    rounds = [_round(f"r{s}{n}", step=s) for s in range(3) for n in range(4)]
    assert [r["id"] for r in looking.chosen(_kit(tmp_path, *rounds))] == ["r00", "r10", "r20", "r01", "r11", "r21"]


def test_the_picture_is_sent_to_the_model_and_its_json_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from strata_python.clients import models

    sent: list[Any] = []

    def chat(messages: Any, app: str, **kw: Any) -> dict[str, Any]:
        sent.append((messages, kw["model"]))
        return {"text": 'Here:\n```json\n{"left_alone": "a box"}\n```'}

    monkeypatch.setattr(models, "chat", chat)
    shot = tmp_path / "a.png"
    shot.write_bytes(b"png")
    assert looking.models_look("look", [shot], "free:x") == {"left_alone": "a box"}
    ((messages, model),) = sent
    assert model == "free:x"
    assert messages[0]["content"][1]["image_url"]["url"] == "data:image/png;base64,cG5n"


def test_a_review_goes_on_without_the_looker_and_says_so(tmp_path: Path, db_session: Session) -> None:
    from strataagent import llm
    from strataagent.roundreview import harness

    kit = _kit(tmp_path, _round("r1"), _round("r2", step=1))
    (tmp_path / "kit.json").write_text(json.dumps({"kit_version": 1, "guide": "", **kit.doc}))
    asked: list[str] = []

    def down(prompt: str, shots: Sequence[Path], model: str) -> Mapping[str, Any]:
        asked.append(model)
        raise RuntimeError("out of allowance")

    class Silent:
        def complete(self, *_a: Any, **_k: Any) -> Any:
            raise llm.LlmError("stop here")

    res = harness.run_round_review(
        db_session, tmp_path, model="a", solver_model="b", look_fn=down, llm_client=Silent(), root=tmp_path / "art"  # type: ignore[arg-type]
    )  # fmt: skip
    assert asked == ["b"]  # the next round would have failed the same way
    assert res.not_looked == [
        "The second model could not look at r1: out of allowance",
        "So it was not asked about r2.",
    ]
    assert not any("could not look" in n for n in res.notes)  # a note counts against the round


def test_complete_wants_the_doubts_settled_and_reports_the_real_ones(tmp_path: Path, db_session: Session) -> None:
    from strataagent.roundreview import harness
    from strataagent.tools import ToolContext

    sess = harness.ReviewSession(
        kit=_kit(tmp_path, _round("r1")), solver_model="b", looks={"r1": _look(doubts=[DOUBT])}
    )
    group = harness.build_tool_group(sess)
    ctx = ToolContext(session=db_session, run_id=1, artifact_root=tmp_path)
    met = [{"criterion": c, "status": "met", "evidence": "seen"} for c in harness.CRITERIA]
    args = {"status": "done", "summary": "s", "findings": [], "criteria": met}
    told = group.execute(ctx, "Complete", args, endings_only=False).text
    assert "`look_check` is required" in told
    assert '"look_check": [{"doubt": "D1"' in told


def test_only_the_real_doubts_reach_the_saved_report(tmp_path: Path, db_session: Session) -> None:
    from strataagent import engine
    from strataagent.roundreview import harness
    from strataagent.tools import ToolContext

    looks = {"r1": _look(doubts=[DOUBT, {"trouble": "The sun is small."}])}
    sess = harness.ReviewSession(kit=_kit(tmp_path, _round("r1")), solver_model="b", looks=looks)
    sess.tried, sess.seen, sess.solve_failed = {"r1": True}, {"r1"}, True
    spec = engine.RunSpec(template_name="t", system_prompt="s", model="m", priority="high", initial_user_message="u")
    ctx = ToolContext(session=db_session, run_id=engine.create_run(db_session, spec).id, artifact_root=tmp_path)
    args = {
        "status": "done", "summary": "One thing to fix.", "findings": [], "negative_steps": [],
        "criteria": [{"criterion": c, "status": "met", "evidence": "seen"} for c in harness.CRITERIA],
        "level_check": [{"step": 0, "does": "Picks a picture.", "answers_by": "choice", "must_read": "", "manages": True, "why": "It is one tap."}],
        "picture_check": [{"picture": p, "seen": ["thing"]} for p in ("etch:dog", "etch:dig", "☀️")],
        "look_check": [{"doubt": "D1", "holds": "major", "why": "No road to see."}, {"doubt": "D2", "holds": "no", "why": "As big as the rest."}],
    }  # fmt: skip
    res = harness.build_tool_group(sess).execute(ctx, "Complete", args, endings_only=False)
    assert not res.is_error, res.text
    assert sess.done is not None
    assert [f.title for f in sess.done.findings] == ["It does not look like a road."]


def test_a_model_over_its_limit_is_asked_again_before_it_is_given_up() -> None:
    waited: list[float] = []
    replies: list[Any] = [RuntimeError("429"), ValueError("cut off"), {"pictures": []}]

    def ask() -> dict[str, Any]:
        said = replies.pop(0)
        if isinstance(said, Exception):
            raise said
        return said

    assert looking.patiently(ask, waited.append) == {"pictures": []}
    assert waited == list(looking.WAITS)
    replies[:] = [RuntimeError("429")] * 3
    with pytest.raises(RuntimeError, match="429"):
        looking.patiently(ask, waited.append)
