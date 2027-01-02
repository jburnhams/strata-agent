"""Unit tests for the round review task: the kit as the reviewer sees it (no answer in the blind view), trying a round
before its key, the gate that insists every round was tried and looked at, and the findings it ends with."""

import base64
import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from strata_python.clients import models as sm

from strataagent import artifacts, llm
from strataagent.roundreview import findings, harness, saved, shapes
from strataagent.roundreview import kit as kitlib

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


LEVELS = [
    {
        "step": n,
        "does": "counts up to 5 foxes",
        "answers_by": "choice",
        "must_read": "",
        "manages": True,
        "why": "one more tile",
    }
    for n in (0, 1)
]


def _round(rid: str, level: int, answer: str = "n3") -> dict[str, Any]:
    ids = ["n3", "n4", "n1"]
    return {
        "id": rid,
        "level": level,
        "seed": 11,
        "mechanic": "select_one",
        "blind": {
            "prompt": "How many foxes are there?",
            "say": "How many foxes are there?",
            "show": "noto:fox noto:fox noto:fox",
            "options": [{"id": i, "picture": i[1], "word": i[1], "caption": ""} for i in ids],
        },
        "key": {
            "kind": "choose",
            "answer": answer,
            "options": [
                {"id": i, "correct": i == answer, "feedback": "Yes!" if i == answer else f"No, that's {i[1]}.",
                 "distractor": "" if i == answer else "random", "reveal": ""}
                for i in ids
            ],
            "done_feedback": "",
        },
        "said": [
            {"line": "How many foxes are there?", "before_answer": True, "clips": ["audio/q.wav"], "seconds": 1.4},
            {"line": "Yes!", "before_answer": False, "clips": [], "seconds": None},
        ],
        "shot": f"shots/{rid}.png",
        "url": f"review/round?mode=counting&seed=11&level={level}",
    }  # fmt: skip


def _place_round() -> dict[str, Any]:
    return {
        "id": "order-x-s1",
        "level": None,
        "seed": 1,
        "mechanic": "sequence",
        "blind": {
            "prompt": "Put them in order",
            "say": "Put them in order",
            "pieces": [{"id": "p1", "picture": "1", "word": "1"}, {"id": "p2", "picture": "2", "word": "2"}],
            "places": [{"id": "a", "picture": "", "word": "first"}, {"id": "b", "picture": "", "word": "second"}],
        },
        "key": {
            "kind": "place",
            "places": [{"id": "a", "word": "first", "takes": ["p1"], "holds": 1},
                       {"id": "b", "word": "second", "takes": ["p2"], "holds": 1}],
            "done_feedback": "Well done!",
        },
        "said": [],
        "shot": "shots/order-x-s1.png",
        "url": "review/round?mode=order&seed=1",
    }  # fmt: skip


@pytest.fixture
def kit_dir(tmp_path: Path) -> Path:
    root = tmp_path / "kit"
    (root / "audio").mkdir(parents=True)
    (root / "shots").mkdir()
    (root / "audio" / "q.wav").write_bytes(b"RIFF")
    rounds = [_round("counting-L0-s11", 0), _round("counting-L1-s11", 1, "n4"), _place_round()]
    rounds[1]["said"][0]["clips"] = ["audio/q2.wav"]
    (root / "audio" / "q2.wav").write_bytes(b"RIFF")
    for r in rounds:
        (root / r["shot"]).write_bytes(PNG)
    doc = {
        "kit_version": 1,
        "guide": "Flashtap guide",
        "kind": {
            "mode": "counting", "name": "Counting", "description": "Count", "mechanic": "select_one",
            "skills": [{"id": "s", "role": "primary", "title": "Count", "description": "Count a set"}],
            "levels": [{"level": 0, "says": "to 5", "heard": False, "unaided": False},
                       {"level": 1, "says": "to 10", "heard": True, "unaided": False}],
        },
        "rounds": rounds,
    }  # fmt: skip
    (root / "kit.json").write_text(json.dumps(doc), encoding="utf-8")
    return root


def _session(kit_dir: Path, **kw: Any) -> harness.ReviewSession:
    return harness.ReviewSession(
        kit=kitlib.load(kit_dir),
        solver_model="solver",
        audio=kw.get("audio", True),
        listen_fn=kw.get("listen", lambda p: "how many foxes are there"),
        solve_fn=kw.get(
            "solve", lambda prompt, model, shot: {"answer": "n3", "sure": True, "also_possible": [], "reason": "3"}
        ),
    )


def _run(sess: harness.ReviewSession, tool: str, db_session: Session, tmp_path: Path, **args: Any):
    from strataagent import engine
    from strataagent.tools import ToolContext

    run = engine.create_run(
        db_session,
        engine.RunSpec(template_name="t", system_prompt="s", model="m", priority="high", initial_user_message="u"),
    )  # screenshots are artifacts of a run
    group = harness.build_tool_group(sess)
    return group.execute(
        ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path), tool, args, endings_only=False
    )


def test_the_blind_view_has_no_answer_and_names_the_steps_aids(kit_dir: Path) -> None:
    k = kitlib.load(kit_dir)
    text = kitlib.render_blind(k, k.rounds[1])
    assert "How many foxes are there?" in text
    assert "aids taken away: heard" in text
    assert "Yes!" not in text
    assert "No, that's" not in text
    assert "n4: picture" in text
    assert "Lines said before any answer: 'How many foxes are there?'" in text


def test_attempts_are_judged_for_choose_and_place_rounds_and_a_bad_answer_is_refused(kit_dir: Path) -> None:
    k = kitlib.load(kit_dir)
    assert kitlib.judge(k.rounds[0], "n3") == (True, "Yes!")
    assert kitlib.judge(k.rounds[0], "n4") == (False, "No, that's 4.")
    with pytest.raises(ValueError, match="not one of this round's tiles"):
        kitlib.judge(k.rounds[0], "zz")
    assert kitlib.judge(k.rounds[2], {"a": ["p1"], "b": ["p2"]})[0] is True
    assert kitlib.judge(k.rounds[2], {"a": ["p2"], "b": ["p1"]})[0] is False


def test_a_kit_with_no_kit_json_or_another_version_is_refused(tmp_path: Path, kit_dir: Path) -> None:
    with pytest.raises(ValueError, match=r"no kit\.json"):
        kitlib.load(tmp_path / "nothing")
    doc = json.loads((kit_dir / "kit.json").read_text())
    doc["kit_version"] = 9
    (kit_dir / "kit.json").write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="kit version"):
        kitlib.load(kit_dir)


def test_the_key_is_shown_only_after_an_attempt_and_the_first_attempt_is_the_one_kept(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    sess = _session(kit_dir)
    assert _run(sess, "ShowKey", db_session, tmp_path, round="counting-L0-s11").is_error
    first = _run(sess, "Attempt", db_session, tmp_path, round="counting-L0-s11", answer="n4")
    assert json.loads(first.text)["right"] is False
    again = _run(sess, "Attempt", db_session, tmp_path, round="counting-L0-s11", answer="n3")
    assert json.loads(again.text) == {"right": True, "said": "Yes!", "first_attempt_right": False}
    assert "Right answer: n3" in _run(sess, "ShowKey", db_session, tmp_path, round="counting-L0-s11").text
    assert _run(sess, "ShowRound", db_session, tmp_path, round="nope").is_error


def test_screenshot_listen_and_solve_record_what_the_gate_reads(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    sess = _session(kit_dir)
    shot = _run(sess, "Screenshot", db_session, tmp_path, round="counting-L0-s11")
    assert shot.image_refs
    assert "counting-L0-s11" in sess.seen
    heard = json.loads(_run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11").text)
    assert heard == [{"line": "How many foxes are there?", "heard": "how many foxes are there", "seconds": 1.4}]
    assert sess.listens == 1
    assert (
        json.loads(_run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11", line="yes").text)[0]["clip"]
        is None
    )
    assert _run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11", line="zebra").is_error
    solved = json.loads(_run(sess, "Solve", db_session, tmp_path, round="counting-L0-s11").text)
    assert solved["agrees_with_key"] is True
    disagree = _session(
        kit_dir, solve=lambda p, m, shot: {"answer": "n1", "sure": False, "also_possible": ["n3"], "reason": "?"}
    )
    assert (
        json.loads(_run(disagree, "Solve", db_session, tmp_path, round="counting-L1-s11").text)["agrees_with_key"]
        is False
    )


def test_the_gate_wants_every_round_tried_and_seen_and_speech_and_a_second_opinion_used(kit_dir: Path) -> None:
    sess = _session(kit_dir)
    ids = {r["id"] for r in sess.kit.rounds}
    why = findings.gate({"findings": []}, round_ids=ids, untried=sess.untried(), unseen=sess.unseen(), more=sess.more())
    assert any("not tried every round" in w for w in why)
    assert any("screenshot" in w for w in why)
    assert any("Listen to" in w for w in why)
    assert any("Solve at least 1" in w for w in why)
    sess.tried.update(dict.fromkeys(ids, True))
    sess.seen |= ids
    sess.listened |= {"counting-L0-s11", "counting-L1-s11"}
    sess.solves["counting-L0-s11"] = {}
    assert (
        findings.gate({"findings": []}, round_ids=ids, untried=sess.untried(), unseen=sess.unseen(), more=sess.more())
        == []
    )
    sess.solves.clear()
    sess.solve_failed = True  # a solver that cannot run (a rate limit) does not hold the review up
    assert sess.more() == []


def test_findings_must_name_a_round_of_the_kit_or_the_kind_and_not_repeat() -> None:
    f = {"round": "counting-L0-s11", "severity": "major", "category": "gives_away", "title": "The answer is always first",
         "body": "The right tile is first in every sampled round.", "evidence": "n3 first in all three"}  # fmt: skip
    ids = {"counting-L0-s11"}
    assert (
        findings.gate(
            {"findings": [f, {**f, "round": "kind", "title": "Another"}]}, round_ids=ids, untried=[], unseen=[]
        )
        == []
    )
    bad = findings.gate(
        {"findings": [{**f, "round": "elsewhere"}, f, f, {"round": "kind"}]}, round_ids=ids, untried=[], unseen=[]
    )
    assert any("elsewhere" in b for b in bad)
    assert any("repeats" in b for b in bad)
    assert any("finding 4" in b for b in bad)


class Reviewer:
    """Scripted `LlmClient`: the reviewer's turns, one list of tool calls each."""

    def __init__(self, steps: list[list[llm.LlmToolCall]]) -> None:
        self.steps = list(steps)

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        return llm.LlmResponse(tool_calls=self.steps.pop(0))

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise AssertionError("no batch in this test")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return None


def _c(i: int, name: str, **a: Any) -> llm.LlmToolCall:
    return llm.LlmToolCall(id=f"c{i}", name=name, arguments=a)


def test_a_review_is_refused_until_the_gate_passes_then_ends_with_its_findings(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    ids = ["counting-L0-s11", "counting-L1-s11", "order-x-s1"]
    answers = {"counting-L0-s11": "n3", "counting-L1-s11": "n4", "order-x-s1": {"a": ["p1"], "b": ["p2"]}}
    finding = {"round": "counting-L1-s11", "severity": "minor", "category": "level", "title": "Step 1 barely harder", "too_hard": False,
               "body": "Step 1 adds one number and a tile, so it asks little more than step 0.", "evidence": "L0 to 5, L1 to 10"}  # fmt: skip
    done = _c(9, "Complete", status="done", summary="Sound, one small level point.", findings=[finding], negative_steps=[1], level_check=LEVELS,
              criteria=[{"criterion": c, "status": "met", "evidence": "tools"} for c in harness.CRITERIA])  # fmt: skip
    steps = [
        [_c(1, "Complete", status="done", summary="Fine.", findings=[], criteria=done.arguments["criteria"])],  # too early
        [c for i, r in enumerate(ids) for c in (_c(10 + i, "Attempt", round=r, answer=answers[r]), _c(20 + i, "Screenshot", round=r))],
        [_c(30, "Listen", round="counting-L0-s11"), _c(32, "Listen", round="counting-L1-s11"), _c(31, "Solve", round="counting-L0-s11")],
        [done],
    ]  # fmt: skip
    res = harness.run_round_review(
        db_session, kit_dir, model="reviewer", solver_model="solver", llm_client=Reviewer(steps), look_fn=lambda prompt, shots, model: {}, root=tmp_path,
        listen_fn=lambda p: "how many foxes are there", audio=True,
        solve_fn=lambda prompt, model, shot: {"answer": "n3", "sure": True, "also_possible": [], "reason": "3"},
        max_turns=8,
    )  # fmt: skip
    assert res.run.status == "done", res
    assert [f.title for f in res.findings] == ["Step 1 barely harder"]
    assert res.summary.startswith("Sound")
    assert res.rounds == 3
    assert res.solver_disagreed == []
    assert "Step 1 barely harder" in harness.to_markdown(res)
    assert "[minor]" in harness.to_markdown(res)
    assert res.negative_steps == [1]
    assert "Steps that ask a negative question: 1." in harness.to_markdown(res)

    # what the reviewer heard is in the ledger to play, as what it saw is
    from strataagent import engine

    heard = [e.payload["audio_refs"] for e in engine.list_events(db_session, res.run.id) if e.payload.get("audio_refs")]
    assert len(heard) == 2
    assert all(len(refs) == 1 for refs in heard)

    # the review is kept with its kit, every board and every clip, for the Round reviews page
    rows = saved.list_reviews(db_session, root=tmp_path)
    assert [(r.kind, r.rounds, r.findings, r.minor) for r in rows] == [("counting", 3, 1, 1)]
    doc = saved.get_review(db_session, res.run.id, root=tmp_path)
    assert doc.finding_list[0].title == "Step 1 barely harder"
    assert doc.dossier["mode"] == "counting"
    first = doc.round_list[0]
    assert first.shot
    assert first.tried_right is True
    assert first.solver
    assert first.solver["agrees_with_key"] is True
    said = first.said[0]
    assert said.before_answer
    assert said.heard == "how many foxes are there"
    assert len(said.clips) == 1
    _, wav = artifacts.read_bytes(db_session, said.clips[0], root=tmp_path)
    assert wav == b"RIFF"
    assert "Yes!" not in first.seen
    assert "Right answer: n3" in first.key
    with pytest.raises(KeyError, match="no saved round review"):
        saved.get_review(db_session, 99999, root=tmp_path)
    # a review kept before kits were (findings only) is skipped, not an error
    old = artifacts.store_text(
        db_session, json.dumps({"summary": "old", "findings": []}), kind="round-review",
        media_type="application/json", produced_by_run_id=res.run.id, root=tmp_path,
    )  # fmt: skip
    assert old.sha256
    assert [r.run_id for r in saved.list_reviews(db_session, root=tmp_path)] == [res.run.id]


def test_a_blocked_review_says_why_and_keeps_what_it_found(kit_dir: Path, db_session: Session, tmp_path: Path) -> None:
    finding = {"round": "kind", "severity": "blocker", "category": "visual", "title": "The round never appears",
               "body": "A learner meets nothing to tap.", "evidence": "the screenshot could not be made"}  # fmt: skip
    blocked = _c(1, "Complete", status="blocked", summary="No round loads.", findings=[finding],
                 criteria=[{"criterion": c, "status": "unmet", "evidence": "nothing loads"} for c in harness.CRITERIA])  # fmt: skip
    res = harness.run_round_review(
        db_session, kit_dir, model="reviewer", solver_model="solver", llm_client=Reviewer([[blocked]]), look_fn=lambda prompt, shots, model: {}, root=tmp_path,
        max_turns=2,
    )  # fmt: skip
    assert res.summary == ""
    assert [f.title for f in res.findings] == ["The round never appears"]
    assert any("No round loads." in n for n in res.notes)


def test_the_reviewer_and_the_solver_must_differ(kit_dir: Path, db_session: Session, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="different models"):
        harness.run_round_review(db_session, kit_dir, model="m", solver_model="m", root=tmp_path)


def test_a_round_with_pictured_things_a_run_and_a_premise_is_rendered_whole(kit_dir: Path) -> None:
    k = kitlib.load(kit_dir)
    r = _round("x-L9-s1", 9)
    r["blind"].update(
        lead=["First", "Second"], run=["1", "?", "3"], hear="one", exposure_ms=900, peeks=1, read_aloud=True,
        say_on_hover=True, say="Say it differently", clock={"hour": 3}, tries=2,
    )  # fmt: skip
    r["blind"]["options"][0]["clock"] = {"hour": 4}
    r["blind"]["pictures"] = ["picture:compass"]
    text = kitlib.render_blind(k, r)
    assert "Pictures above the question: picture:compass" in text
    for want in ("Premise shown", "'?' is the gap", "Tapping the big picture says: 'one'", "900 ms", "read aloud in turn",
                 "hovered", "Said aloud (differs", "Drawn (clock)", "Tries allowed: 2", "clock={"):  # fmt: skip
        assert want in text
    assert "Right arrangement" in kitlib.render_key(k.rounds[2])
    assert "Well done!" in kitlib.render_key(k.rounds[2])
    assert "After a wrong arrangement" not in kitlib.render_key(k.rounds[2])
    missed = {**k.rounds[2], "key": {**k.rounds[2]["key"], "miss": "Start with one."}}
    assert "then: 'Start with one.'" in kitlib.render_key(missed)
    with pytest.raises(ValueError, match="takes"):
        kitlib.judge(k.rounds[2], "p1")
    assert k.file("../kit.json") is None
    assert k.file("audio/missing.wav") is None


def test_tool_errors_say_what_to_do(kit_dir: Path, db_session: Session, tmp_path: Path) -> None:
    sess = _session(kit_dir, listen=lambda p: (_ for _ in ()).throw(RuntimeError("no gpu")))
    (kit_dir / "shots" / "counting-L1-s11.png").unlink()
    assert "no screenshot" in _run(sess, "Screenshot", db_session, tmp_path, round="counting-L1-s11").text
    assert "tile" in _run(sess, "Attempt", db_session, tmp_path, round="counting-L0-s11", answer="zz").text
    assert "could not listen" in _run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11").text
    (kit_dir / "audio" / "q2.wav").unlink()
    assert "[file missing]" in _run(sess, "Listen", db_session, tmp_path, round="counting-L1-s11").text
    rows = json.loads(_run(sess, "ListRounds", db_session, tmp_path).text)
    assert [r["round"] for r in rows] == ["counting-L0-s11", "counting-L1-s11", "order-x-s1"]
    failing = _session(kit_dir, solve=lambda p, m, shot: (_ for _ in ()).throw(ValueError("rate limit")))
    said = _run(failing, "Solve", db_session, tmp_path, round="counting-L0-s11").text
    assert "solver could not run" in said
    assert "nothing about the round" in said  # or the reviewer marks the round down for it
    assert failing.solve_failed
    sess.listens = harness.MAX_LISTENS
    sess.transcripts.clear()
    assert "most listens" in _run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11").text
    full = _session(kit_dir)
    full.solves = {f"r{i}": {} for i in range(harness.MAX_SOLVES)}
    assert "most solves" in _run(full, "Solve", db_session, tmp_path, round="counting-L0-s11").text
    # a solver that names a tile the round does not have disagrees with the key rather than breaking the review
    odd = _session(
        kit_dir, solve=lambda p, m, shot: {"answer": "zz", "sure": False, "also_possible": [], "reason": "?"}
    )
    assert (
        json.loads(_run(odd, "Solve", db_session, tmp_path, round="counting-L0-s11").text)["agrees_with_key"] is False
    )


def test_the_markdown_report_lists_findings_and_the_solvers_disagreements(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    from strataagent import engine, store

    run = engine.create_run(
        db_session,
        engine.RunSpec(template_name="t", system_prompt="s", model="m", priority="high", initial_user_message="u"),
    )
    res = harness.RoundReviewResult(run=store.get_run(db_session, run.id), kind="counting", rounds=3, summary="Fine.",
                                    solver_disagreed=["counting-L1-s11"])  # fmt: skip
    md = harness.to_markdown(res)
    assert "No findings." in md
    assert "disagreed with the key on: counting-L1-s11" in md
    assert "did not finish" in harness.to_markdown(res.model_copy(update={"summary": ""}))


def test_the_models_readers_call_the_speech_and_text_roles(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from strata_python.clients import models

    from strataagent.lessons import readers

    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    monkeypatch.setattr(
        models, "transcribe", lambda path, app, **kw: {"segments": [{"text": " how many "}, {"text": "foxes"}]}
    )
    assert harness.models_listen(wav) == "how many foxes"
    monkeypatch.setattr(readers, "_ask", lambda prompt, schema, **kw: 'noise {"answer": "n3", "sure": true} noise')
    assert harness.models_solve("p", "solver", None)["answer"] == "n3"
    monkeypatch.setattr(readers, "_ask", lambda prompt, schema, **kw: "no json")
    with pytest.raises(ValueError, match="no JSON"):
        harness.models_solve("p", "solver", None)


def test_the_cli_reviews_a_kit_and_writes_json_and_markdown(
    kit_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from strata_python.testing import run_cli

    from strataagent import cli

    real = harness.run_round_review
    ids = ["counting-L0-s11", "counting-L1-s11", "order-x-s1"]
    answers = {"counting-L0-s11": "n3", "counting-L1-s11": "n4", "order-x-s1": {"a": ["p1"], "b": ["p2"]}}
    done = _c(9, "Complete", status="done", summary="Fine.", findings=[], negative_steps=[], level_check=LEVELS,
              criteria=[{"criterion": c, "status": "met", "evidence": "tools"} for c in harness.CRITERIA])  # fmt: skip
    steps = [
        [c for i, r in enumerate(ids) for c in (_c(10 + i, "Attempt", round=r, answer=answers[r]), _c(20 + i, "Screenshot", round=r))],
        [_c(30, "Listen", round="counting-L0-s11"), _c(32, "Listen", round="counting-L1-s11"), _c(31, "Solve", round="counting-L0-s11")],
        [done],
    ]  # fmt: skip

    given: list[Any] = []
    note_file = tmp_path / "notes.txt"
    note_file.write_text("  from a file  \n", encoding="utf-8")

    def fake(s: Session, kit: Any, **kw: Any) -> Any:
        given.append(kw["extra_notes"])
        kw.update(
            llm_client=Reviewer(steps), look_fn=lambda prompt, shots, model: {}, root=tmp_path, listen_fn=lambda p: "x",
            solve_fn=lambda prompt, model, shot: {"answer": "n3", "sure": True, "also_possible": [], "reason": "3"},
        )  # fmt: skip
        return real(s, kit, **kw)

    monkeypatch.setattr(harness, "run_round_review", fake)
    out = tmp_path / "out"
    got = run_cli(
        cli.main,
        "round-review",
        str(kit_dir),
        "--out",
        str(out),
        "--model",
        "a",
        "--solver-model",
        "b",
        "--audio",
        "--note",
        "be brief",
        "--note-file",
        str(note_file),
    )
    assert got.code == 0, got.out
    assert given == [["be brief", "from a file"]]
    missing = run_cli(cli.main, "round-review", str(kit_dir), "--note-file", str(tmp_path / "typo.txt"), check=False)
    assert missing.code != 0
    assert "--note-file" in missing.out
    assert "counting: run #" in got.out
    assert "findings=0" in got.out
    assert json.loads((out / "counting.json").read_text(encoding="utf-8"))["summary"] == "Fine."
    assert (out / "counting.md").read_text(encoding="utf-8").startswith("# Round review: counting")
    assert run_cli(cli.main, "round-review", str(tmp_path / "nokit"), check=False).code != 0


def test_the_round_reviews_routes_list_nothing_and_refuse_an_unknown_run(client: Any) -> None:
    assert client.get("/api/round-reviews").json() == []
    assert client.get("/api/round-reviews/12345").status_code == 404


def test_listening_is_credited_only_for_a_question_line_that_was_really_heard(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    failing = _session(kit_dir, listen=lambda p: (_ for _ in ()).throw(sm.Unavailable("rate limit")))
    assert "could not listen" in _run(failing, "Listen", db_session, tmp_path, round="counting-L0-s11").text
    assert not failing.listened  # the speech model never answered
    sess = _session(kit_dir)
    _run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11", line="yes")  # after the answer, no clip
    assert not sess.listened
    (kit_dir / "audio" / "q2.wav").unlink()
    _run(sess, "Listen", db_session, tmp_path, round="counting-L1-s11")  # the file is gone
    assert not sess.listened
    _run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11")
    assert sess.listened == {"counting-L0-s11"}


def test_a_solver_that_is_rate_limited_waives_the_second_opinion(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    sess = _session(kit_dir, solve=lambda p, m, shot: (_ for _ in ()).throw(sm.JobFailed("503")))
    assert "solver could not run" in _run(sess, "Solve", db_session, tmp_path, round="counting-L0-s11").text
    assert sess.solve_failed
    assert not any("Solve" in w for w in sess.more())


def test_done_needs_the_findings_argument_even_when_empty_and_a_shotless_round_is_unseen(
    kit_dir: Path,
) -> None:
    sess = _session(kit_dir)
    ids = {r["id"] for r in sess.kit.rounds}
    why = findings.gate({}, round_ids=ids, untried=[], unseen=[])
    assert any("`findings` is required" in w for w in why)
    assert not findings.gate({"findings": []}, round_ids=ids, untried=[], unseen=[])
    (kit_dir / "shots" / "counting-L1-s11.png").unlink()
    assert "counting-L1-s11" in sess.unseen()


def test_a_place_round_takes_each_piece_once() -> None:
    r = _place_round()
    assert kitlib.judge(r, {"a": ["p1"], "b": ["p2"]})[0] is True
    assert kitlib.judge(r, {"a": ["p1"], "b": ["p1"]})[0] is False
    assert kitlib.judge(r, {"a": "p1", "b": "p2"})[0] is True  # a lone piece named without a list
    r["key"]["places"][0]["holds"] = 2
    r["key"]["places"][0]["takes"] = ["p1", "p2"]
    assert kitlib.judge(r, {"a": ["p1", "p1"], "b": ["p2"]})[0] is False


def test_audio_is_off_by_default_with_no_listen_tool_gate_or_prompt_text(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    sess = _session(kit_dir, audio=False)
    assert sess.more()[0].startswith("Solve")  # no Listen demand
    assert "Listen" in harness.system_prompt(True, words=False)
    assert "Listen" not in harness.system_prompt(False, words=False)
    assert "not report voice quality" in harness.system_prompt(False, words=False)
    assert "ShowWords" not in harness.system_prompt(False, words=False)
    assert harness.system_prompt(False, words=True).count("ShowWords") == 2
    assert _run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11").is_error  # no such tool
    assert not _run(_session(kit_dir), "Listen", db_session, tmp_path, round="counting-L0-s11").is_error


def test_recorded_sounds_and_clips_under_half_a_second_are_not_listened_to_nor_demanded(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    sess = _session(kit_dir)
    for r in sess.kit.rounds[:2]:
        r["said"][0]["source"] = "recorded"
    note = json.loads(_run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11").text)[0]["note"]
    assert "pre-recorded" in note
    assert not sess.listened
    assert sess.listens == 0
    sess.kit.rounds[0]["said"][0]["source"] = "generated"
    sess.kit.rounds[0]["said"][0]["seconds"] = 0.16
    note = json.loads(_run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11").text)[0]["note"]
    assert "under 0.5 s" in note
    assert sess.listens == 0
    # such lines do not count as something the reviewer must listen to
    assert harness._listenable({"clips": ["a"], "before_answer": True, "source": "recorded", "seconds": 2}) is False  # pyright: ignore[reportPrivateUsage]
    assert harness._listenable({"clips": ["a"], "before_answer": True, "seconds": 0.2}) is False  # pyright: ignore[reportPrivateUsage]
    assert harness._listenable({"clips": ["a"], "before_answer": True, "seconds": 1.2}) is True  # pyright: ignore[reportPrivateUsage]


def test_notes_reach_the_reviewer_at_every_level(kit_dir: Path) -> None:
    k = kitlib.load(kit_dir)
    k.doc["notes"] = ["kit-wide"]
    k.kind["levels"][1]["notes"] = ["step only"]
    k.rounds[1]["notes"] = ["round only"]
    block = kitlib.notes_block(k, ["from the command line"])
    assert block.index("command line") < block.index("kit-wide") < block.index("Step 1: step only")
    text = kitlib.render_blind(k, k.rounds[1])
    assert "Note: round only" in text
    assert "Step note: step only" in text
    assert kitlib.notes_block(kitlib.load(kit_dir)) == ""
    k.rounds[1]["said"][0]["source"] = "recorded"
    assert "[pre-recorded: known correct]" in kitlib.render_blind(k, k.rounds[1])


def test_every_tool_that_takes_a_round_refuses_an_unknown_one(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    sess = _session(kit_dir)
    for tool in ("ShowRound", "Screenshot", "Listen", "Attempt", "ShowKey", "Solve"):
        got = _run(sess, tool, db_session, tmp_path, round="nope", answer="n3")
        assert got.is_error
        assert "no round of this kit" in got.text


def test_findings_parse_refuses_a_non_list_and_the_gate_caps_how_many_are_reported() -> None:
    assert findings.parse(None) == ([], [])
    assert findings.parse("none")[1]
    one = {"round": "kind", "severity": "minor", "category": "other", "title": "title", "body": "a body long enough", "evidence": "seen in a round",
           "confidence": "low", "suggestion": ""}  # fmt: skip
    many = [{**one, "title": f"title {i}"} for i in range(findings.MAX_FINDINGS + 1)]
    why = findings.gate({"findings": many}, round_ids=set(), untried=[], unseen=[])
    assert any("strongest" in w for w in why)


def test_a_solve_is_asked_once_per_round_and_only_a_done_complete_is_gated(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    calls: list[str] = []

    def solver(prompt: str, model: str, shot: Path | None) -> dict[str, Any]:
        calls.append(model)
        return {"answer": "n3", "sure": True, "also_possible": [], "reason": "3"}

    sess = _session(kit_dir, solve=solver)
    for _ in range(2):
        _run(sess, "Solve", db_session, tmp_path, round="counting-L0-s11")
    assert calls == ["solver"]
    assert _run(sess, "Complete", db_session, tmp_path, status="blocked", summary="x", criteria=[]).is_error is False


def test_a_clip_with_no_recorded_duration_is_still_listened_to_and_the_solver_never_sees_notes(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    seen: list[str] = []

    def solver(prompt: str, model: str, shot: Path | None) -> dict[str, Any]:
        assert shot is not None  # a picture's id alone says nothing of what it shows
        assert shot.suffix == ".png"
        assert "The board is attached" in prompt
        seen.append(prompt)
        return {"answer": "n3", "sure": True, "also_possible": [], "reason": "3"}

    sess = _session(kit_dir, solve=solver)
    sess.kit.rounds[0]["said"][0]["seconds"] = None
    assert harness._listenable(sess.kit.rounds[0]["said"][0])  # pyright: ignore[reportPrivateUsage]
    heard = json.loads(_run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11").text)
    assert heard[0]["heard"]
    assert sess.listened == {"counting-L0-s11"}
    sess.kit.rounds[0]["notes"] = ["the first tile is meant to be right"]
    sess.kit.kind["levels"][0]["notes"] = ["step 0 is deliberately easy"]
    assert "meant to be right" in kitlib.render_blind(sess.kit, sess.kit.rounds[0])
    assert "meant to be right" in kitlib.notes_block(sess.kit)
    _run(sess, "Solve", db_session, tmp_path, round="counting-L0-s11")
    assert "meant to be right" not in seen[0]
    assert "deliberately easy" not in seen[0]


def test_no_transaction_is_held_open_while_the_solver_or_the_speech_model_runs(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    """A slow model call inside an open transaction is ended by the server's idle-in-transaction timeout."""
    open_during: list[str] = []

    def solve(prompt: str, model: str, shot: Path | None) -> dict[str, Any]:
        open_during.append(f"solve:{db_session.in_transaction()}")
        return {"answer": "n3", "sure": True, "also_possible": [], "reason": "3"}

    def listen(p: Path) -> str:
        open_during.append(f"listen:{db_session.in_transaction()}")
        return "how many foxes are there"

    sess = _session(kit_dir, solve=solve, listen=listen)
    _run(sess, "Listen", db_session, tmp_path, round="counting-L0-s11")
    _run(sess, "Solve", db_session, tmp_path, round="counting-L0-s11")
    assert open_during == ["listen:False", "solve:False"]


def test_show_words_is_offered_only_with_a_word_list_and_filters_its_rows(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    assert "ShowWords" not in [s.name for s, _ in harness.build_tool_group(_session(kit_dir))._by_public_name.values()]
    doc = json.loads((kit_dir / "kit.json").read_text(encoding="utf-8"))
    doc["words"] = {
        "how": "Propose a change as a words finding.",
        "table": "| word | picture | category | level | where | other names |\n| --- | --- | --- | --- | --- | --- |\n"
        "| nut | noto:peanuts | food | 0 | a starting word | peanut |\n| ship | noto:ship | vehicles | 0 | x | |",
    }
    (kit_dir / "kit.json").write_text(json.dumps(doc), encoding="utf-8")
    sess = _session(kit_dir)
    both = _run(sess, "ShowWords", db_session, tmp_path).text
    assert "Propose a change" in both
    assert "| nut |" in both
    assert "| ship |" in both
    only = _run(sess, "ShowWords", db_session, tmp_path, contains="nut").text
    assert "| nut |" in only
    assert "| ship |" not in only
    assert "| word |" in only
    assert "No word matches" in _run(sess, "ShowWords", db_session, tmp_path, contains="zzz").text


def test_a_words_finding_carries_a_word_change_and_the_markdown_shows_it() -> None:
    f = findings.Finding.model_validate(
        {
            "round": "kind",
            "severity": "minor",
            "category": "words",
            "title": "Nut is shown as peanuts",
            "body": "The picture is peanuts.",
            "evidence": "word table row nut",
            "word_change": {"word": "nut", "change": "picture", "detail": "a walnut picture"},
        }
    )
    assert f.word_change is not None
    assert f.word_change.change == "picture"
    res = harness.RoundReviewResult.model_construct(run=None, kind="k", rounds=1, summary="s", findings=[f])
    assert "Word change: nut, picture: a walnut picture" in harness.to_markdown(res)


def test_a_checked_round_is_judged_and_shown_without_places() -> None:
    """`verifier_check` templates (paint mixing, beat tapping) have an answer and parameters, not places or tiles."""
    r = {
        "key": {
            "kind": "verifier_check",
            "answer": "blue+yellow",
            "key": {"distractors": {"blue+red": "one_paint_right"}},
            "done_feedback": "",
        }
    }
    assert kitlib.judge(r, ["yellow", "blue"]) == (True, "")
    assert kitlib.judge(r, "blue+red") == (False, "Not yet. (one_paint_right)")
    assert kitlib.judge(r, "red+yellow") == (False, "Not yet.")
    assert kitlib.render_key(r).startswith("Right answer: blue+yellow")


def test_a_template_boards_data_is_shown_without_its_names_and_capped() -> None:
    k = kitlib.Kit(Path("."), {"kind": {"name": "Mix"}, "rounds": []})
    stimulus = {"mode": "mix_colours", "mechanic": "mix_paints", "empty": {}, "mixer": {"title": "Mix"}}
    r = {"id": "r1", "mechanic": "mix_paints", "blind": {"prompt": "p", "say": "p", "stimulus": stimulus}, "said": []}
    assert 'On the board: {"mixer": {"title": "Mix"}}' in kitlib.render_blind(k, r)
    r["blind"] = {"prompt": "p", "say": "p", "stimulus": {"board": "x" * 5000}}
    line = next(x for x in kitlib.render_blind(k, r).splitlines() if x.startswith("On the board: "))
    assert len(line) == len("On the board: ") + kitlib.MAX_STIMULUS


def test_a_round_its_generator_marks_is_marked_by_it_and_never_called_wrong_without_it():
    r: dict[str, Any] = {
        "id": "r1",
        "key": {
            "kind": "verifier_check",
            "answer": None,
            "key": {"count": 11},
            "generator": {"ref": "g", "version": 1},
            "example": {"count": 11},
            "done_feedback": "Yes!",
        },
    }
    seen: list[tuple[str, Any]] = []

    def mark(rid: str, response: Any) -> dict[str, Any]:
        seen.append((rid, response))
        ok = response == {"count": 11}
        board = {} if ok else {"message": "Count them again.", "item_messages": [None, "One too many."]}
        return {"correct": ok, "score": float(ok), "reason": "" if ok else "miscount", "feedback": board}

    assert kitlib.judge(r, {"count": 11}, mark) == (True, "Yes!")
    assert kitlib.judge(r, '{"count": 12}', mark) == (
        False,
        f"Not yet. Count them again. One too many.{kitlib.MARKER_CODE}miscount]",
    )
    assert seen[0] == ("r1", {"count": 11})
    # An older Flashtap sends no board words: the reason code is still not shown.
    older = lambda rid, response: {"correct": False, "reason": "miscount"}  # noqa: E731
    assert kitlib.judge(r, {"count": 12}, older) == (False, f"Not yet.{kitlib.MARKER_CODE}miscount]")
    # A right answer written as text reaches the marker in the board's shape.
    assert kitlib.judge(r, {"count": "11"}, mark) == (True, "Yes!")
    with pytest.raises(ValueError, match="shape the board sends"):
        kitlib.judge(r, {"count": 1}, lambda rid, response: {"correct": False, "reason": "invalid_value"})
    assert kitlib.judge(r, {"count": 11})[1].startswith(kitlib.NOT_MARKED)
    with pytest.raises(ValueError, match="JSON object"):
        kitlib.judge(r, "11", mark)
    old = {"id": "r1", "key": {"kind": "verifier_check", "answer": None, "key": {}}}  # a kit made before marking
    assert kitlib.judge(old, "11")[1].startswith(kitlib.NOT_MARKED)
    assert 'Right answer: {"count": 11}' in kitlib.render_key(r)


def test_the_attempt_of_an_unmarked_round_is_neither_right_nor_wrong(
    kit_dir: Path, monkeypatch: pytest.MonkeyPatch, db_session: Session, tmp_path: Path
):
    k = kitlib.load(kit_dir)
    r = k.rounds[0]
    r["key"] = {"kind": "verifier_check", "answer": None, "key": {}, "generator": {"ref": "g", "version": 1}}
    r["blind"]["response_shape"] = {"count": "<number>"}
    assert '{"count": "<number>"}' in kitlib.render_blind(k, r)
    assert kitlib.judge(r, {"count": 1}, lambda _i, _a: {"correct": False, "reason": "answered"})[1].startswith(
        kitlib.NOT_MARKED
    )

    def missing(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("No Flashtap checkout")

    monkeypatch.setattr("strataagent.authoring.kinds.round_template.flashtap_cli", missing)
    with pytest.raises(ValueError, match="could not mark"):
        harness.flashtap_mark(kit_dir, r["id"], {"count": 1})
    monkeypatch.setattr(harness, "flashtap_mark", lambda *_a: {"correct": False, "score": 0.0, "reason": "answered"})
    sess = _session(kit_dir)
    sess.kit.rounds[0].update(r)
    got = _run(sess, "Attempt", db_session, tmp_path, round=r["id"], answer={"count": 1})
    assert json.loads(got.text)["right"] is None
    assert json.loads(got.text)["first_attempt_right"] is None
    assert sess.tried == {r["id"]: None}


def test_an_answer_in_the_wrong_shape_is_refused_and_a_tile_may_be_named_by_its_word() -> None:
    marked = {"id": "r1", "key": {"kind": "verify", "generator": "g", "answer": "blue+yellow", "example": {"ids": []}}}
    assert kitlib.judge(marked, "yellow+blue")[0]
    with pytest.raises(ValueError, match="JSON object"):
        kitlib.judge(marked, "r3")
    tiles = {
        "blind": {"options": [{"id": "a", "word": "Cat"}, {"id": "b", "word": "dog"}]},
        "key": {"kind": "choose", "options": [{"id": "a", "correct": True, "feedback": "Yes!"}]},
    }
    assert kitlib.judge(tiles, "cat") == (True, "Yes!")


def test_answers_written_another_way_are_read() -> None:
    clock = {"key": {"kind": "choose", "options": [{"id": "t_0825", "correct": True, "feedback": "Yes."}]}}
    for said in ("8:25", {"hours": 8, "minutes": 25}, {"clock": {"hours": 8, "minutes": 25}}):
        assert kitlib.judge(clock, said) == (True, "Yes.")
    order = {
        "blind": {"pieces": [{"id": "t0", "word": "di"}, {"id": "t1", "word": "gg"}]},
        "key": {"kind": "order", "answer": "t0+t1"},
    }
    assert kitlib.judge(order, "di+gg")[0]
    game = {"key": {"kind": "sort", "generator": {"ref": "strata.maths.game_engine"}}}
    marked = lambda rid, response: {"correct": False, "reason": "tampered"}  # noqa: E731
    assert "played on its board" in kitlib.judge({"id": "g", **game}, {"events": []}, marked)[1]
    placed = {
        "blind": {"pieces": [{"id": "p1", "word": "one"}, {"id": "apple", "word": "pear"}]},
        "key": {"kind": "place", "places": [{"id": "a", "holds": 1, "takes": ["p1"]}]},
    }
    assert kitlib.judge(placed, {"a": ["one"]})[0]
    placed["blind"]["pieces"][0]["picture"] = "noto:one"
    placed["blind"]["pieces"][1]["picture"] = "noto:pear"
    assert kitlib.judge(placed, {"a": ["noto:one"]})[0]  # the round as shown names each piece by its picture too
    assert not kitlib.judge(placed, {"a": ["noto:pear"]})[0]
    assert kitlib.judge(placed, {"a": [" ONE "]})[0]
    assert kitlib.judge(
        {**placed, "blind": {"pieces": [{"id": "p1", "word": "1", "picture": "noto:one"}]}}, {"a": [" One"]}
    )[0]

    spelt = {
        "blind": {"pieces": [{"id": "l1", "word": "l"}, {"id": "l2", "word": "l"}, {"id": "x0", "word": "z"},
                             {"id": "t0", "word": "x0"}]},
        "key": {"kind": "place", "places": [{"id": "a", "holds": 1, "takes": ["l1", "l2"]},
                                            {"id": "b", "holds": 1, "takes": ["l1", "l2"]},
                                            {"id": "c", "holds": 1, "takes": ["t0"]}]},
    }  # fmt: skip
    assert kitlib.judge(spelt, {"a": ["l"], "b": ["l"], "c": ["t0"]})[0]
    assert not kitlib.judge(spelt, {"a": ["l"], "b": ["l"], "c": ["x0"]})[0]  # the piece x0, not the word
    assert kitlib.judge(spelt, {"a": [" L "], "b": ["l1"], "c": ["t0"]})[0]  # l1 is kept for where it was named
    sort = {"blind": {"options": [{"id": "a", "word": "apple"}]}, "key": {"kind": "sort", "answer": "a"}}
    assert kitlib.judge(sort, "apple")[0]
    with pytest.raises(kitlib.WrongShape):
        kitlib.judge(placed, "one")
    canvas = {"kind": "canvas", "events": [{"type": "stroke", "points": [["200", "300"]]}]}
    assert shapes.fit(canvas, canvas, {})["events"][0]["points"] == [[200, 300]]
    exact = {"kind": "canvas", "events": [{"at": ["200.5", "300"]}]}
    assert shapes.fit(exact, exact, {})["events"][0]["at"] == [200.5, 300]


def test_a_piece_named_by_its_picture_gives_way_to_an_id_and_to_a_word() -> None:
    def board(*pieces: dict[str, str]) -> dict[str, Any]:
        return {
            "blind": {"pieces": list(pieces)},
            "key": {"kind": "place", "places": [{"id": "a", "holds": 1, "takes": ["p1", "p2"]},
                                                {"id": "b", "holds": 1, "takes": ["p1"]}]},
        }  # fmt: skip

    crossed = board({"id": "p1", "word": "other", "picture": "cat"}, {"id": "p2", "word": "cat", "picture": "dog"})
    assert kitlib.judge(crossed, {"a": ["cat"], "b": ["other"]})[0]  # the word cat, before the picture of one
    same = board({"id": "p1", "word": "x", "picture": "noto:cat"}, {"id": "p2", "word": "y", "picture": "noto:cat"})
    assert kitlib.judge(same, {"a": ["noto:cat"], "b": ["p1"]})[0]  # p1 is kept for where it was named
    an_id = board({"id": "p1", "word": "x", "picture": "z9"}, {"id": "z9", "word": "y", "picture": "noto:dog"})
    assert not kitlib.judge(an_id, {"a": ["z9"], "b": ["p1"]})[0]  # the piece z9, not the picture
    heard = board(*({"id": i, "word": w, "picture": "noto:speaker-high-volume"} for i, w in (("p1", "x"), ("p2", "y"))))
    assert not kitlib.judge(heard, {"a": ["noto:speaker-high-volume"], "b": ["p1"]})[0]  # it names no piece


def test_two_refused_shapes_unlock_the_key_and_say_nothing_of_it(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    answer = {"answer": "p1", "sure": True, "also_possible": [], "reason": "?"}
    sess = _session(kit_dir, solve=lambda p, m, shot: dict(answer))
    said = _run(sess, "Solve", db_session, tmp_path, round="order-x-s1").text
    assert json.loads(said)["agrees_with_key"] is None  # not an arrangement, so no disagreement
    for _ in range(2):
        assert "Attempt the round first" in _run(sess, "ShowKey", db_session, tmp_path, round="order-x-s1").text
        assert "place id" in _run(sess, "Attempt", db_session, tmp_path, round="order-x-s1", answer="p1").text
    assert "Right arrangement" in _run(sess, "ShowKey", db_session, tmp_path, round="order-x-s1").text
    assert sess.tried["order-x-s1"] is None
    # an unknown tile is a slip of another kind and unlocks nothing
    for _ in range(2):
        _run(sess, "Attempt", db_session, tmp_path, round="counting-L0-s11", answer="zz")
    assert "Attempt the round first" in _run(sess, "ShowKey", db_session, tmp_path, round="counting-L0-s11").text


def test_a_marker_that_fails_unlocks_nothing_and_disagrees_with_nothing(
    kit_dir: Path, db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("No Flashtap checkout")

    monkeypatch.setattr("strataagent.authoring.kinds.round_template.flashtap_cli", missing)
    solved = {"answer": {"count": 1}, "sure": True, "also_possible": [], "reason": "?"}
    sess = _session(kit_dir, solve=lambda p, m, shot: dict(solved))
    r = sess.kit.rounds[0]
    r["key"] = {"kind": "verifier_check", "answer": None, "key": {}, "generator": {"ref": "g", "version": 1}}
    r["blind"]["response_shape"] = {"count": "<number>"}
    for _ in range(3):
        got = _run(sess, "Attempt", db_session, tmp_path, round=r["id"], answer={"count": 1})
        assert "could not mark" in got.text
    assert "Attempt the round first" in _run(sess, "ShowKey", db_session, tmp_path, round=r["id"]).text
    assert json.loads(_run(sess, "Solve", db_session, tmp_path, round=r["id"]).text)["agrees_with_key"] is None


def test_the_markers_code_is_kept_apart_from_what_a_learner_hears(
    kit_dir: Path, db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sess = _session(kit_dir)
    monkeypatch.setattr(kitlib, "judge", lambda r, a, m=None: (False, f"Not yet.{kitlib.MARKER_CODE}extra]"))
    got = json.loads(_run(sess, "Attempt", db_session, tmp_path, round="counting-L0-s11", answer="n3").text)
    assert got["said"] == "Not yet."
    assert got["marker_code_not_shown_to_learners"] == "extra"


def test_a_review_names_its_negative_steps_and_reports_one_that_breaks_a_rule() -> None:
    tiles = {0: 4, 1: 2, 2: 3, 3: 0}

    def finding(category: str, severity: str = "major") -> dict[str, Any]:
        return {"round": "kind", "severity": severity, "category": category, "title": "Asked too early",
                "body": "The step asks for the odd one out.", "evidence": "every round of it"}  # fmt: skip

    def why(steps: Any, *found: dict[str, Any], held_out: bool = False) -> str:
        args = {"findings": list(found), "negative_steps": steps}
        return " ".join(findings.negative_gate(args, tiles=tiles, held_out=held_out))

    assert "required" in " ".join(findings.negative_gate({"findings": []}, tiles=tiles))
    assert "list of step numbers" in why("2")
    assert "list of step numbers" in why([True])
    assert not why([])
    assert not why([2, 3])  # three things, and a board with no tiles to count
    assert "no sampled round" in why([7])
    assert "first step never" in why([0])
    assert "first step never" in why([0], finding("level", "minor"))  # a minor does not hold the kind back
    assert not why([0], finding("level"))
    assert not why([0], held_out=True)  # a second form has no first step
    assert "fewer than 3" in why([1])
    assert not why([1], finding("ambiguous"))


def test_the_reviewer_is_told_the_two_rules_for_a_negative_question() -> None:
    told = harness.system_prompt(False, words=False)
    assert "A first step never asks a negative question" in told
    assert "at least three things in view" in told


def test_the_reviewer_is_told_what_earlier_reviews_took_for_faults() -> None:
    told = harness.system_prompt(False, words=False)
    assert "`/m.ʌ.d@60/`" in told
    assert "is no fault in the category `level`" in told


def test_what_code_counted_is_in_a_review_that_found_nothing(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    doc = json.loads((kit_dir / "kit.json").read_text())
    first = doc["rounds"][0]
    first["blind"]["stimulus"] = {"items": [{"name": n, "kind": "person"} for n in ("Hal", "Ann", "Ben")]}
    doc["rounds"] = [first]
    (kit_dir / "kit.json").write_text(json.dumps(doc))
    sess = _session(kit_dir, audio=False)
    _run(sess, "Attempt", db_session, tmp_path, round=first["id"], answer="n3")
    _run(sess, "Screenshot", db_session, tmp_path, round=first["id"])
    _run(sess, "Solve", db_session, tmp_path, round=first["id"])
    args = {"status": "done", "summary": "Fine.", "findings": [], "negative_steps": [],
            "criteria": [{"criterion": c, "status": "met", "evidence": "tools"} for c in harness.CRITERIA]}  # fmt: skip
    assert "level_check" in _run(sess, "Complete", db_session, tmp_path, **args).text
    assert sess.done is None
    _run(sess, "Complete", db_session, tmp_path, **args, level_check=LEVELS[:1])
    assert sess.done is not None
    assert [f.title for f in sess.done.findings] == ["Only printed names tell the things apart"]
    assert sess.done.level_check[0].manages


def test_the_first_refusal_lays_out_everything_a_review_must_send(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    sess = _session(kit_dir, audio=False)
    first = _run(sess, "Complete", db_session, tmp_path, status="done", summary="Fine.").text
    want = json.loads(first.split("(add your findings): ", 1)[1])
    assert [c["criterion"] for c in want["criteria"]] == list(harness.CRITERIA)
    assert [x["step"] for x in want["level_check"]] == [0, 1]
    assert "picture_check" not in want  # its tiles are numbers
    again = _run(sess, "Complete", db_session, tmp_path, status="done", summary="Fine.").text
    assert "add your findings" not in again


def test_the_board_after_a_browser_played_it_can_be_seen_and_does_not_stand_for_the_first_look(
    kit_dir: Path, db_session: Session, tmp_path: Path
) -> None:
    rid = "counting-L0-s11"
    sess = _session(kit_dir, audio=False)
    assert "Played in a browser" not in _run(sess, "ShowRound", db_session, tmp_path, round=rid).text
    assert "no picture" in _run(sess, "Screenshot", db_session, tmp_path, round=rid, played=True).text
    (kit_dir / "shots" / "after.png").write_bytes(PNG)
    report = {"rounds": [{"id": rid, "played": {"pressed": ["A", "B", "Check"], "shot": "shots/after.png"}}]}
    (kit_dir / "render-report.json").write_text(json.dumps(report), encoding="utf-8")
    assert "Pressed: A | B | Check." in _run(sess, "ShowRound", db_session, tmp_path, round=rid).text
    assert "after it was played" in _run(sess, "Screenshot", db_session, tmp_path, round=rid, played=True).text
    assert rid not in sess.seen


def test_a_tile_named_by_its_picture_is_that_tile() -> None:
    """A solver that answered "concept-1194" for the tile `frost` was counted as disagreeing with the key."""

    def tile(oid: str, picture: str, word: str) -> dict[str, Any]:
        return {"id": oid, "picture": picture, "word": word}

    r: dict[str, Any] = {
        "blind": {"options": [tile("frost", "concept-1194", "frost"), tile("glass", "glass-of-milk", "glass")]},
        "key": {
            "kind": "choose",
            "options": [
                {"id": "frost", "correct": True, "feedback": "Yes!"},
                {"id": "glass", "correct": False, "feedback": "No."},
            ],
        },
    }
    assert kitlib.judge(r, "Concept-1194") == (True, "Yes!")
    assert kitlib.judge(r, "glass-of-milk") == (False, "No.")
    r["blind"]["options"][1]["picture"] = "concept-1194"  # the same picture twice names neither
    with pytest.raises(ValueError, match="not one of this round's tiles"):
        kitlib.judge(r, "concept-1194")
    r["blind"]["options"][1]["picture"] = "frost"  # a word is read before a picture
    assert kitlib.judge(r, "frost") == (True, "Yes!")


def test_the_reviewer_is_told_that_a_picture_saying_its_name_is_no_give_away() -> None:
    told = " ".join(harness.system_prompt(False, words=False).split())
    # Both conditions are held: the skill still has to be done, and a name said by the question is still a fault.
    assert (
        "A picture that says its own name gives nothing away when the learner must still do the skill to know which name"
        " is right: read a printed word that is never said, or work a new word out from its sounds. It does when the"
        " question or a cue says the answer's name aloud in a round that credits reading"
    ) in told
    assert "report it only by naming the tiles one letter rules out" in told
    assert "never by asking for the names to be silent" in told


def test_a_count_is_held_to_the_number_its_own_drawing_is_meant_to_show() -> None:
    """Asked which group has seven, the wrong tiles rightly show other numbers: the first wording had them reported."""
    said = " ".join(harness.system_prompt(False, words=False).split())
    rule = said[said.index("A count read off a picture") : said.index("A handful of seeds")]
    assert "if your own two counts differ, you cannot tell, and it is no finding" in rule
    assert "compare them with the number that this drawing is meant to show" in rule
    assert "a wrong tile of six is right to show six" in rule
    assert "the number the round says" not in rule
