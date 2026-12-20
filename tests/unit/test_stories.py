"""Unit tests for the story task: the three-check gate, staleness of a reading, the loop and the rebuild after a restart."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from strata_python.testing import run_cli

from strataagent import artifacts, cli, llm, worker
from strataagent.models import AgentRun
from strataagent.stories import harness, sanity

SPEC: dict[str, Any] = {
    "brief": "Mo has two buns on a plate. Mo eats one, so one is left.",
    "english": "British English",
    "item_types": {"detail": "spoken question, 2 or 3 short choices"},
    "key_facts": [
        {"id": "k1", "must_say": ["two buns"], "text": "Mo has two buns."},
        {"id": "k2", "must_say": ["ate"], "text": "Mo eats one."},
    ],
    "limits": {"max_paragraphs": 2, "max_sentences": 6, "max_words_per_choice": 4, "max_words_per_sentence": 8},
    "question_mix": "2 questions: detail and cause",
    "reading_level": "Reception",
    "required_skills": ["cause"],
    "_required_kinds": ["detail"],
}

STORY: dict[str, Any] = {
    "title": "Mo's Buns",
    "reading_level_used": "Reception",
    "paragraphs": ["Mo had two buns. Mo ate one. So one was left."],
    "questions": [
        {
            "id": "q1",
            "kind": "detail",
            "skill": "detail",
            "prompt": "How many buns did Mo have?",
            "choices": ["two buns", "three buns"],
            "key": "two buns",
            "evidence": [1],
        },
        {
            "id": "q2",
            "kind": "detail",
            "skill": "cause",
            "prompt": "Why was one left?",
            "choices": ["Mo ate one", "Mo lost one"],
            "key": "Mo ate one",
            "evidence": [2, 3],
        },
    ],
}


def _reading(blockers: bool = False, wrong: bool = False) -> dict[str, Any]:
    answers = [{"id": "q1", "choice": "two buns"}, {"id": "q2", "choice": "Mo lost one" if wrong else "Mo ate one"}]
    issues = [{"where": "q1", "severity": "blocker", "detail": "ambiguous"}] if blockers else []
    return {
        "answers": answers,
        "issues": issues,
        "key_facts": [{"id": "k1", "stated": True}, {"id": "k2", "stated": True}],
        "reading_level": {"fit": "ok"},
        "scores": dict.fromkeys(
            ("evidence_stated", "reading_level", "brief_fidelity", "narrative", "distractor_quality"), 5
        ),
    }


class Readers:
    """Fake judge and sanity model: answers by script, and records which text each was asked about."""

    def __init__(self, judge: list[dict[str, Any]], sane: list[str]) -> None:
        self.judge = list(judge)
        self.sane = list(sane)
        self.texts: list[str] = []

    def judge_fn(self, _spec: Any, story: Any, _model: str) -> dict[str, Any] | None:
        self.texts.append(json.dumps(story["paragraphs"]))
        return self.judge.pop(0)

    def sanity_fn(self, story: Any, _model: str) -> dict[str, Any]:
        self.texts.append(json.dumps(story["paragraphs"]))
        return {"verdict": self.sane.pop(0), "problems": []}


@pytest.fixture(autouse=True)
def _structure_reads_well(monkeypatch: pytest.MonkeyPatch) -> None:
    """The structure reader is a model call; every test but the structure ones has it pass."""
    monkeypatch.setattr(harness, "_models_structure", lambda _story: {"score": 1.0, "problems": []})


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


def _complete(status: str = "done") -> llm.LlmToolCall:
    return _call(
        99,
        "Complete",
        status=status,
        summary="finished",
        criteria=[{"criterion": c, "status": "met", "evidence": "tool readings"} for c in harness.CRITERIA],
    )


def _run(db_session: Session, tmp_path: Path, steps: list[list[llm.LlmToolCall]], readers: Readers, **kw: Any):
    return harness.run_story(
        db_session,
        SPEC,
        model="author",
        judge_model="judge",
        sanity_model="sane",
        llm_client=Author(steps),
        judge_fn=readers.judge_fn,
        sanity_fn=readers.sanity_fn,
        root=tmp_path,
        max_turns=kw.pop("max_turns", 8),
        **kw,
    )


def test_all_three_checks_pass_and_the_story_is_the_result(db_session: Session, tmp_path: Path):
    readers = Readers([_reading()], ["pass"])
    res, story = _run(
        db_session,
        tmp_path,
        [
            [_call(1, "write_story", story=STORY)],
            [_call(2, "judge"), _call(3, "sanity"), _call(53, "structure")],
            [_complete()],
        ],
        readers,
    )
    assert res.run.status == "done", res
    assert res.approved
    assert story is not None
    assert story["title"] == "Mo's Buns"
    assert res.story_sha256 is not None
    _, data = artifacts.read_bytes(db_session, res.story_sha256, root=tmp_path)
    assert json.loads(data)["questions"][0]["key"] == "two buns"
    assert (res.judgements, res.sanity_runs) == (1, 1)


def test_complete_is_refused_until_both_readers_have_read_the_current_text(db_session: Session, tmp_path: Path):
    # Judge reads text 1; the author then edits; the old reading is stale, so Complete fails and the story is re-read.
    readers = Readers([_reading(), _reading()], ["pass", "pass"])
    edit = _call(
        3,
        "edit_story",
        changes=[
            {"where": "story", "before": "So one was left.", "after": "So one was left there.", "because": "tidy"}
        ],
    )
    res, story = _run(
        db_session,
        tmp_path,
        [
            [_call(1, "write_story", story=STORY)],
            [_call(2, "judge"), _call(4, "sanity"), _call(54, "structure")],
            [edit],
            [_complete()],  # refused: both readings are of the old text
            [_call(5, "judge"), _call(6, "sanity"), _call(56, "structure")],
            [_complete()],
        ],
        readers,
        max_turns=10,
    )
    assert res.run.status == "done"
    assert story is not None
    assert "there" in story["paragraphs"][0]
    assert len(readers.texts) == 4
    assert readers.texts[2] != readers.texts[0]


def test_a_blocker_or_a_wrong_blind_answer_or_a_sanity_doubt_stops_completion(db_session: Session, tmp_path: Path):
    for judge, sane in [(_reading(blockers=True), "pass"), (_reading(wrong=True), "pass"), (_reading(), "review")]:
        readers = Readers([judge], [sane])
        res, story = _run(
            db_session,
            tmp_path,
            [
                [_call(1, "write_story", story=STORY)],
                [_call(2, "judge"), _call(3, "sanity"), _call(53, "structure")],
                [_complete()],
                [_complete("failed")],
            ],
            readers,
            max_turns=6,
        )
        assert story is None
        assert not res.approved
        assert "No version" in res.notes[0]


def test_a_failed_run_with_an_earlier_pass_keeps_the_last_passing_story(db_session: Session, tmp_path: Path):
    readers = Readers([_reading()], ["pass"])
    spoil = _call(
        3,
        "edit_story",
        changes=[{"where": "q1.prompt", "before": "How many", "after": "How many little", "because": "x"}],
    )
    res, story = _run(
        db_session,
        tmp_path,
        [
            [_call(1, "write_story", story=STORY)],
            [_call(2, "judge"), _call(4, "sanity"), _call(54, "structure")],
            [spoil],
            [_complete("failed")],
        ],
        readers,
        max_turns=6,
    )
    assert story is not None
    assert story["questions"][0]["prompt"] == "How many buns did Mo have?"
    assert res.approved


def test_code_problems_are_reported_and_block_completion(db_session: Session, tmp_path: Path):
    bad = json.loads(json.dumps(STORY))
    bad["paragraphs"] = ["Mo had some buns. Mo ate one. So one was left."]  # k1 must say "two buns"
    readers = Readers([_reading()], ["pass"])
    res, story = _run(
        db_session,
        tmp_path,
        [
            [_call(1, "write_story", story=bad)],
            [_call(2, "judge"), _call(3, "sanity"), _call(53, "structure")],
            [_complete()],
            [_complete("failed")],
        ],
        readers,
        max_turns=6,
    )
    assert story is None
    assert not res.approved


def test_tool_errors_are_plain_sentences(db_session: Session, tmp_path: Path):
    sess = harness.new_session(SPEC, judge_model="j", sanity_model="s")
    tools = harness.build_tool_group(sess)
    ctx = harness.ToolContext(session=db_session, run_id=1, artifact_root=tmp_path)
    assert tools.execute(ctx, "edit_story", {"changes": []}, endings_only=False).is_error
    assert tools.execute(ctx, "judge", {}, endings_only=False).is_error
    assert tools.execute(ctx, "write_story", {"story": {"title": "x"}}, endings_only=False).is_error
    ok = tools.execute(ctx, "write_story", {"story": STORY}, endings_only=False)
    assert not ok.is_error
    assert json.loads(ok.text)["sentences"][0].startswith("1. ")
    bad = tools.execute(
        ctx,
        "edit_story",
        {"changes": [{"where": "story", "before": "zzz", "after": "y", "because": "b"}]},
        endings_only=False,
    )
    assert bad.is_error
    assert "nothing was changed" in bad.text.lower()
    assert "check" in {s.name for s in [tools._by_public_name["check"][0]]}
    chk = tools.execute(ctx, "check", {}, endings_only=False)
    assert "computed" in json.loads(chk.text)


def test_readers_and_the_author_must_be_three_different_models(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="three different models"):
        harness.run_story(db_session, SPEC, model="m", judge_model="m", sanity_model="s", root=tmp_path)


def test_a_restarted_worker_rebuilds_the_story_and_its_readings(db_session: Session, tmp_path: Path):
    readers = Readers([_reading()], ["pass"])
    res, _ = _run(
        db_session,
        tmp_path,
        [
            [_call(1, "write_story", story=STORY)],
            [_call(2, "judge"), _call(3, "sanity"), _call(53, "structure")],
            [_complete()],
        ],
        readers,
    )
    run = db_session.get_one(AgentRun, res.run.id)
    group = worker.default_tools_for_run(run, tmp_path)
    assert "judge" in set(group._by_public_name)
    sess = harness.rebuild_session(run, harness.engine.RunSpec.model_validate_json(run.spec_json), db_session)
    assert sess.story is not None
    assert sess.gate() == []
    assert sess.passed is not None
    assert (sess.judgements, sess.sanity_runs) == (1, 1)


def test_a_rebuilt_run_can_still_judge_and_sanity_check_an_edit(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    readers = Readers([_reading()], ["pass"])
    res, _ = _run(
        db_session,
        tmp_path,
        [
            [_call(1, "write_story", story=STORY)],
            [_call(2, "judge"), _call(3, "sanity"), _call(53, "structure")],
            [_complete()],
        ],
        readers,
    )
    run = db_session.get_one(AgentRun, res.run.id)
    later = Readers([_reading()], ["pass"])
    monkeypatch.setattr(harness, "_models_judge", later.judge_fn)
    monkeypatch.setattr(harness, "_models_sanity", later.sanity_fn)
    sess = harness.rebuild_session(run, harness.engine.RunSpec.model_validate_json(run.spec_json), db_session)
    tools = harness.build_tool_group(sess)
    ctx = harness.ToolContext(session=db_session, run_id=run.id)
    edit = {"changes": [{"where": "q1.prompt", "before": "How many", "after": "How many little", "because": "x"}]}
    assert not tools.execute(ctx, "edit_story", edit, endings_only=False).is_error
    assert sess.gate() != []  # the old readings are of the old text
    assert not tools.execute(ctx, "judge", {}, endings_only=False).is_error
    assert not tools.execute(ctx, "sanity", {}, endings_only=False).is_error
    assert not tools.execute(ctx, "structure", {}, endings_only=False).is_error
    assert sess.gate() == []
    assert sess.passed is not None
    assert sess.passed["questions"][0]["prompt"] == "How many little buns did Mo have?"
    assert len(later.texts) == 2


def test_a_write_that_clears_the_last_code_problem_records_the_passing_story():
    readers = Readers([_reading()], ["pass"])
    spec = json.loads(json.dumps(SPEC))
    spec["limits"]["max_sentences"] = 1  # code problem that does not depend on the text's hash
    sess = harness.new_session(
        spec, judge_model="j", sanity_model="s", judge_fn=readers.judge_fn, sanity_fn=readers.sanity_fn
    )
    tools = harness.build_tool_group(sess)
    ctx = harness.ToolContext(session=None, run_id=0)  # type: ignore[arg-type]
    for name, args in (("write_story", {"story": STORY}), ("judge", {}), ("sanity", {}), ("structure", {})):
        assert not tools.execute(ctx, name, args, endings_only=False).is_error
    assert sess.passed is None  # both readings passed, a code problem still blocks
    sess.spec["limits"]["max_sentences"] = 6
    assert not tools.execute(ctx, "write_story", {"story": STORY}, endings_only=False).is_error
    assert sess.passed is not None


def test_a_story_run_must_be_high_priority(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="priority must be 'high'"):
        harness.run_story(db_session, SPEC, model="a", judge_model="j", sanity_model="s", priority="low", root=tmp_path)


def test_sanity_parse_accepts_fenced_json_and_refuses_other_text():
    fenced = '```json\n{"verdict": "pass", "problems": []}\n```'
    assert sanity.parse(fenced)["verdict"] == "pass"
    with pytest.raises(ValueError, match="no JSON object"):
        sanity.parse("looks fine")
    with pytest.raises(ValueError, match="verdict of pass"):
        sanity.parse({"verdict": "great"})
    text, questions = sanity.render(STORY)
    assert "Mo had two buns" in text
    assert "*two buns" in questions


def test_story_command_writes_the_passing_story(db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps(SPEC))
    out = tmp_path / "story.json"
    readers = Readers([_reading()], ["pass"])
    steps = [
        [_call(1, "write_story", story=STORY)],
        [_call(2, "judge"), _call(3, "sanity"), _call(53, "structure")],
        [_complete()],
    ]
    real = harness.run_story

    def fake(s: Session, sp: Any, **kw: Any):
        return real(s, sp, llm_client=Author(steps), judge_fn=readers.judge_fn, sanity_fn=readers.sanity_fn, **kw)

    monkeypatch.setattr(harness, "run_story", fake)
    res = run_cli(
        cli.main, "story", str(spec), "--out", str(out), "--model", "a", "--judge-model", "j", "--sanity-model", "s"
    )
    assert res.code == 0, res.out
    assert json.loads(out.read_text())["title"] == "Mo's Buns"


def test_a_low_structure_score_blocks_completion_until_the_text_reads_better(db_session: Session, tmp_path: Path):
    scores = [
        {"score": 0.6, "problems": ["cause: 'e2' is not said with because or so"]},
        {"score": 1.0, "problems": []},
    ]
    readers = Readers([_reading(), _reading()], ["pass", "pass"])
    steps = [
        [_call(1, "write_story", story=STORY)],
        [_call(2, "judge"), _call(3, "sanity"), _call(4, "structure")],
        [_complete()],
        [
            _call(
                5,
                "edit_story",
                changes=[{"where": "story", "before": "Mo had", "after": "Mo had", "because": "no change"}],
            )
        ],
        [_call(6, "structure")],
        [_complete()],
    ]
    res, story = harness_run_with_structure(db_session, tmp_path, steps, readers, scores)
    assert res.structure_runs == 2
    assert story is not None
    assert res.approved


def harness_run_with_structure(db_session: Session, tmp_path: Path, steps: Any, readers: Readers, scores: Any):
    return harness.run_story(
        db_session,
        SPEC,
        model="author",
        judge_model="judge",
        sanity_model="sane",
        llm_client=Author(steps),
        judge_fn=readers.judge_fn,
        sanity_fn=readers.sanity_fn,
        structure_fn=lambda _story: scores.pop(0),
        root=tmp_path,
        max_turns=10,
    )


def test_the_gate_names_the_structure_reading_until_it_has_passed():
    sess = harness.new_session(SPEC, judge_model="j", sanity_model="s", structure_fn=lambda _s: {"score": 0.5})
    sess.set_story(STORY)
    assert any("structure" in g for g in sess.gate())
    sess.structure_reading = harness.Reading(sess.current_hash(), ok=False)
    assert any("did not pass" in g and "structure" in g for g in sess.gate())
    sess.set_story({**STORY, "title": "Other"})  # a new text: the old reading is stale
    assert any("has not read this exact text: call structure" in g for g in sess.gate())


def test_structure_tool_errors_are_plain_sentences_and_the_reader_is_asked_at_most_six_times():
    sess = harness.new_session(SPEC, judge_model="j", sanity_model="s", structure_fn=lambda _s: {"score": 1.0})
    tools = harness.build_tool_group(sess)
    ctx = harness.ToolContext(session=None, run_id=0)  # type: ignore[arg-type]
    assert "write the story first" in tools.execute(ctx, "structure", {}, endings_only=False).text
    sess.set_story(STORY)
    for _ in range(harness.MAX_STRUCTURE):
        assert not tools.execute(ctx, "structure", {}, endings_only=False).is_error
    assert "most structure readings" in tools.execute(ctx, "structure", {}, endings_only=False).text

    def broken(_story: Any) -> dict[str, Any]:
        raise RuntimeError("the structure reader gave no reading")

    sess2 = harness.new_session(SPEC, judge_model="j", sanity_model="s", structure_fn=broken)
    sess2.set_story(STORY)
    res = harness.build_tool_group(sess2).execute(ctx, "structure", {}, endings_only=False)
    assert res.is_error
    assert "could not run" in res.text


def test_the_structure_reading_is_held_to_the_text(monkeypatch: pytest.MonkeyPatch):
    from strata_python.clients import models

    monkeypatch.undo()  # the autouse stand-in would hide the real function
    seen: dict[str, Any] = {}

    def describe(story: Any, app: str, **kw: Any) -> dict[str, Any] | None:
        seen.update(app=app, **kw)
        return None

    monkeypatch.setattr(models, "describe_story", describe)
    with pytest.raises(RuntimeError, match="no reading"):
        harness._models_structure(STORY)  # pyright: ignore[reportPrivateUsage]
    assert seen["priority"] == "low"
    monkeypatch.setattr(models, "describe_story", lambda *_a, **_k: {"entities": [], "events": []})
    got = harness._models_structure(STORY)  # pyright: ignore[reportPrivateUsage]
    assert got["score"] < harness.STRUCTURE_PASS
    assert got["problems"]


def test_a_clean_write_tells_the_author_to_call_the_checkers_by_name_and_a_dirty_one_does_not():
    readers = Readers([_reading()], ["pass"])
    spec = json.loads(json.dumps(SPEC))
    sess = harness.new_session(
        spec, judge_model="j", sanity_model="s", judge_fn=readers.judge_fn, sanity_fn=readers.sanity_fn
    )
    tools = harness.build_tool_group(sess)
    ctx = harness.ToolContext(session=None, run_id=0)  # type: ignore[arg-type]
    clean = json.loads(tools.execute(ctx, "write_story", {"story": STORY}, endings_only=False).text)
    assert "`judge`, `sanity` and `structure`" in clean["next"]
    assert "Read" not in clean["next"]
    for name in ("judge", "sanity", "structure"):
        assert not tools.execute(ctx, name, {}, endings_only=False).is_error
    done = json.loads(tools.execute(ctx, "check", {}, endings_only=False).text)
    assert "next" not in done  # nothing is still needed
    bad = json.loads(json.dumps(STORY))
    bad["paragraphs"] = ["Mo had some buns. Mo ate one. So one was left."]
    dirty = json.loads(tools.execute(ctx, "write_story", {"story": bad}, endings_only=False).text)
    assert dirty["code_problems"]
    assert "next" not in dirty


def test_the_system_prompt_says_the_checkers_are_tools_not_artifacts_and_that_their_budgets_are_limited():
    text = harness.SYSTEM_PROMPT
    assert "called by name with no arguments" in text
    assert f"judge {harness.MAX_JUDGEMENTS}, sanity {harness.MAX_SANITY}, structure {harness.MAX_STRUCTURE}" in text


def test_a_spec_whose_key_fact_is_longer_than_the_sentence_limit_is_refused_before_any_turn(
    db_session: Session, tmp_path: Path
):
    spec = json.loads(json.dumps(SPEC))
    spec["key_facts"][0]["text"] = "Mo has two buns and then he puts both of them in a bag."  # 14 words, limit 8
    assert harness.spec_problems(spec) == [
        "key fact k1 has 14 words, over the limit of 8 words a sentence: " + spec["key_facts"][0]["text"]
    ]
    with pytest.raises(ValueError, match="The spec cannot be met: key fact k1 has 14 words"):
        harness.run_story(db_session, spec, model="a", judge_model="b", sanity_model="c", root=tmp_path)
    assert harness.spec_problems(SPEC) == []
    no_limit = json.loads(json.dumps(spec))
    del no_limit["limits"]["max_words_per_sentence"]
    assert harness.spec_problems(no_limit) == []
