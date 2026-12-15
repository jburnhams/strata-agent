"""Unit tests for the lesson task: the three-check gate, staleness of a reading, the code checks against the spec, the loop
and the rebuild after a restart."""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from strata_python.testing import run_cli

from strataagent import artifacts, cli, llm, settings, worker
from strataagent.lessons import harness, readers
from strataagent.models import AgentRun

SPEC: dict[str, Any] = {
    "skill": "science.biology.animal_diets",
    "title": "Describe what animals eat",
    "band": "L1.1",
    "form": "conceptual",
    "description": "Name carnivores, herbivores and omnivores.",
    "passages": [
        {"source": "england-nc-science", "ref": "Year 2 Living things, p. 10", "authority": "statute", "text": ""},
        {
            "source": "england-nc-2013-ks1",
            "ref": "uk_ks1.y2",
            "authority": "",
            "text": "Identify that most living things live in habitats.",
        },
    ],
    "misconceptions": [],
    "transfer_forms": ["unusual-mammal-whale-or-bat"],
    "limits": {"max_sentences": 6, "max_words": 60, "max_claims": 4},
    "also": [],
}

LESSON: dict[str, Any] = {
    "id": "lesson-animal-diets",
    "title": "What animals eat",
    "level": "L1.1",
    "sentences": [
        {"id": "s1", "text": "A carnivore eats meat."},
        {"id": "s2", "text": "A herbivore eats plants."},
        {"id": "s3", "text": "An omnivore eats both plants and meat."},
    ],
    "tags": ["science"],
    "skill": "science.biology.animal_diets",
    "claims": [
        {
            "id": "c1",
            "kind": "name",
            "text": "A carnivore eats meat.",
            "source": "england-nc-science",
            "must_say": ["meat"],
            "evidence": ["s1"],
        },
        {
            "id": "c2",
            "kind": "name",
            "text": "A herbivore eats plants.",
            "source": "england-nc-science",
            "must_say": ["plants"],
            "evidence": ["s2"],
        },
        {
            "id": "c3",
            "kind": "name",
            "text": "An omnivore eats both plants and meat.",
            "source": "everyday-knowledge (unchecked)",
            "must_say": ["both"],
            "evidence": ["s3"],
        },
    ],
    "contrasts": [
        {"claim": "c1", "wrong": ["A carnivore eats plants."]},
        {"claim": "c2", "wrong": ["A herbivore eats meat."]},
        {"claim": "c3", "wrong": ["An omnivore eats only plants."]},
    ],
    "examples": [
        {"id": "e1", "claim": "c1", "text": "A tiger is a carnivore."},
        {"id": "e2", "claim": "c2", "text": "A rabbit is a herbivore."},
        {"id": "e3", "claim": "c3", "text": "A pig is an omnivore."},
    ],
    "status": "draft",
}


def _judge(*, contradicted: bool = False, true_wrong: bool = False, verdict: str = "pass") -> dict[str, Any]:
    return {
        "claims": [
            {"id": "c1", "status": "supported", "passage": "england-nc-science", "note": ""},
            {"id": "c2", "status": "unchecked", "note": "the passage says less"},
            {"id": "c3", "status": "contradicted" if contradicted else "unchecked", "note": "no passage"},
        ],
        "contrasts": [
            {
                "claim": "c1",
                "wrong": "A carnivore eats plants.",
                "really_wrong": not true_wrong,
                "arguable": False,
                "silly": False,
            },
            {"claim": "c2", "wrong": "A herbivore eats meat.", "really_wrong": True, "arguable": False, "silly": False},
            {
                "claim": "c3",
                "wrong": "An omnivore eats only plants.",
                "really_wrong": True,
                "arguable": False,
                "silly": False,
            },
        ],
        "examples": [{"id": f"e{i}", "ok": True, "note": ""} for i in (1, 2, 3)],
        "teaches_skill": True,
        "problems": [],
        "verdict": verdict,
    }


class Readers:
    """Fake judge and sanity model: answers by script, and records which text each was asked about."""

    def __init__(self, judge: list[dict[str, Any]], sane: list[str]) -> None:
        self.judge = list(judge)
        self.sane = list(sane)
        self.texts: list[str] = []

    def judge_fn(self, _spec: Any, lesson: Any, _model: str) -> dict[str, Any]:
        self.texts.append(json.dumps(lesson["sentences"]))
        return self.judge.pop(0)

    def sanity_fn(self, _spec: Any, lesson: Any, _model: str) -> dict[str, Any]:
        self.texts.append(json.dumps(lesson["sentences"]))
        return {"verdict": self.sane.pop(0), "problems": [], **dict.fromkeys(harness.SANITY_FLAGS, True)}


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


def _run(db_session: Session, tmp_path: Path, steps: list[list[llm.LlmToolCall]], rd: Readers, **kw: Any):
    return harness.run_lesson(
        db_session,
        SPEC,
        model="author",
        judge_model="judge",
        sanity_model="sane",
        llm_client=Author(steps),
        judge_fn=rd.judge_fn,
        sanity_fn=rd.sanity_fn,
        root=tmp_path,
        max_turns=kw.pop("max_turns", 8),
        **kw,
    )


def test_a_lesson_that_passes_every_check_is_the_result_with_its_unchecked_claims(db_session: Session, tmp_path: Path):
    rd = Readers([_judge()], ["pass"])
    res, lesson = _run(
        db_session,
        tmp_path,
        [[_call(1, "write_lesson", lesson=LESSON)], [_call(2, "judge"), _call(3, "sanity")], [_complete()]],
        rd,
    )
    assert res.run.status == "done", res
    assert res.approved
    assert lesson is not None
    assert lesson["status"] == "draft"  # a person signs a lesson off, never a reader
    assert res.unchecked_claims == ["c2", "c3"]
    assert res.lesson_sha256 is not None
    _, data = artifacts.read_bytes(db_session, res.lesson_sha256, root=tmp_path)
    assert json.loads(data)["claims"][0]["source"] == "england-nc-science"


def test_code_problems_come_from_the_spec_and_the_lesson_itself():
    assert harness.code_problems(SPEC, LESSON) == []
    other = {**SPEC, "skill": "science.other"}
    assert any("the spec asks for" in p for p in harness.code_problems(other, LESSON))
    tight = {**SPEC, "limits": {"max_sentences": 2, "max_words": 5, "max_claims": 2}}
    found = " ".join(harness.code_problems(tight, LESSON))
    assert "3 sentences" in found
    assert "words" in found
    assert "3 claims" in found
    assert any("level is" in p for p in harness.code_problems({**SPEC, "band": "L0.2"}, LESSON))
    lonely = json.loads(json.dumps(LESSON))
    lonely["claims"][0]["source"] = "invented-source"
    assert any("none of the spec's" in p for p in harness.code_problems(SPEC, lonely))
    no_example = json.loads(json.dumps(LESSON))
    no_example["examples"] = []
    assert any("held-out" in p or "fewer than two" in p for p in harness.code_problems(SPEC, no_example))
    assert harness.code_problems(SPEC, {"id": "x"})  # a malformed lesson is a problem, not a crash


def test_a_contradicted_claim_or_a_true_wrong_version_or_a_doubt_stops_completion(db_session: Session, tmp_path: Path):
    for judge, sane in [(_judge(contradicted=True), "pass"), (_judge(true_wrong=True), "pass"), (_judge(), "review")]:
        rd = Readers([judge], [sane])
        res, lesson = _run(
            db_session,
            tmp_path,
            [
                [_call(1, "write_lesson", lesson=LESSON)],
                [_call(2, "judge"), _call(3, "sanity")],
                [_complete()],
                [_complete("failed")],
            ],
            rd,
        )
        assert not res.approved
        assert lesson is None


def test_judge_passes_needs_a_pass_verdict_and_names_what_stands_in_the_way():
    assert harness.judge_passes(_judge(), LESSON) == (True, [])
    ok, why = harness.judge_passes(_judge(contradicted=True, verdict="pass"))
    assert not ok
    assert "c3 is contradicted" in why[0]
    ok, why = harness.judge_passes({**_judge(), "verdict": "review"})
    assert not ok
    assert why == ["verdict review"]
    ok, why = harness.judge_passes({**_judge(), "teaches_skill": False})
    assert not ok
    assert "does not teach" in why[0]


def test_a_sanity_pass_beside_a_false_flag_is_not_a_pass():
    ok = {"verdict": "pass", "problems": [], **dict.fromkeys(harness.SANITY_FLAGS, True)}
    assert harness.sanity_passes(ok) == (True, [])
    passed, why = harness.sanity_passes({**ok, "facts_true": False})
    assert not passed
    assert "facts_true" in why[0]
    assert not harness.sanity_passes({**ok, "verdict": "review"})[0]
    assert not harness.sanity_passes({"verdict": "pass"})[0]


def test_a_judge_reading_that_repeats_an_entry_or_faults_an_example_is_not_a_pass():
    full = _judge()
    twice = {**full, "claims": [*full["claims"], full["claims"][0]]}
    ok, why = harness.judge_passes(twice, LESSON)
    assert not ok
    assert any("twice" in w for w in why)
    bad = {**full, "examples": [{"id": "e1", "ok": False, "note": "fits c2 too"}, *full["examples"][1:]]}
    assert any("example e1" in w for w in harness.judge_passes(bad, LESSON)[1])
    assert any("example e3" in w for w in harness.judge_passes({**full, "examples": full["examples"][:2]}, LESSON)[1])


def test_unchecked_claims_survive_a_restart_even_when_the_ledger_clips_the_result():
    text = json.dumps({"passed": True, "unchecked_claims": ["c1", "c2"], "stands_in_the_way": [], "claims": []})
    assert harness._recorded_detail(text[:60] + "...") == {
        "claims": [{"id": "c1", "status": "unchecked"}, {"id": "c2", "status": "unchecked"}]
    }  # pyright: ignore[reportPrivateUsage]
    assert harness._recorded_detail('{"passed": true, "claims": []}') == {}  # pyright: ignore[reportPrivateUsage]


def test_a_repeated_example_reading_is_not_a_pass():
    full = _judge()
    twice = {**full, "examples": [*full["examples"], {"id": "e1", "ok": False, "note": "later"}]}
    ok, why = harness.judge_passes(twice, LESSON)
    assert not ok
    assert any("example e1 twice" in w for w in why)
    assert any("example e1 is not" in w for w in why)  # a later fault is not masked by an earlier ok


def test_recorded_judge_results_give_back_their_unchecked_claims_whole_clipped_or_old():
    whole = '{"passed": true, "unchecked_claims": ["c1", "weird]id"], "stands_in_the_way": []}'
    got = harness._recorded_detail(whole)  # pyright: ignore[reportPrivateUsage]
    assert [c["id"] for c in got["claims"]] == ["c1", "weird]id"]
    clipped = '{"passed": true, "unchecked_claims": ["c1", "c2", "c3'
    assert [c["id"] for c in harness._recorded_detail(clipped)["claims"]] == ["c1", "c2"]  # pyright: ignore[reportPrivateUsage]
    old = '{"passed": true, "stands_in_the_way": [], "claims": [{"id": "c4", "status": "unchecked", "passage": ""}, {"id": "c5", "status": "supported"}]}'
    assert [c["id"] for c in harness._recorded_detail(old)["claims"]] == ["c4"]  # pyright: ignore[reportPrivateUsage]
    assert harness._recorded_detail('{"passed": true, "claims": []}') == {}  # pyright: ignore[reportPrivateUsage]


def test_a_judge_reading_that_leaves_something_out_is_not_a_pass():
    full = _judge()
    short = {**full, "claims": full["claims"][:2]}
    ok, why = harness.judge_passes(short, LESSON)
    assert not ok
    assert any("claim c3" in w for w in why)
    ok, why = harness.judge_passes({**full, "contrasts": full["contrasts"][:1]}, LESSON)
    assert not ok
    assert any("wrong version of c2" in w for w in why)
    no_flag = {k: v for k, v in full.items() if k != "teaches_skill"}
    assert not harness.judge_passes(no_flag, LESSON)[0]
    bare = {**full, "contrasts": [{"claim": "c1", "wrong": "A carnivore eats plants."}, *full["contrasts"][1:]]}
    assert not harness.judge_passes(bare, LESSON)[0]


def test_code_problems_gather_the_lessons_own_and_the_specs_together():
    bad = {**LESSON, "claims": [{**LESSON["claims"][0], "evidence": ["s9"]}, *LESSON["claims"][1:]]}
    both = harness.code_problems({**SPEC, "band": "L0.2"}, bad)
    assert any("level is" in p for p in both)
    assert len(both) >= 2


def test_the_title_and_level_are_part_of_what_a_reading_is_valid_for():
    assert harness.text_hash(LESSON) != harness.text_hash({**LESSON, "title": "Other"})
    assert harness.text_hash(LESSON) != harness.text_hash({**LESSON, "level": "L0.3"})


def test_an_edit_makes_every_reading_stale(db_session: Session, tmp_path: Path):
    rd = Readers([_judge(), _judge()], ["pass", "pass"])
    changed = json.loads(json.dumps(LESSON))
    changed["sentences"][0]["text"] = "A carnivore eats only meat."
    changed["claims"][0]["text"] = "A carnivore eats only meat."
    res, lesson = _run(
        db_session,
        tmp_path,
        [
            [_call(1, "write_lesson", lesson=LESSON)],
            [_call(2, "judge"), _call(3, "sanity")],
            [_call(4, "write_lesson", lesson=changed)],
            [_complete()],  # refused: both readings are of the old text
            [_call(5, "judge"), _call(6, "sanity")],
            [_complete()],
        ],
        rd,
        max_turns=10,
    )
    assert res.run.status == "done"
    assert lesson is not None
    assert "only meat" in lesson["sentences"][0]["text"]
    assert len(rd.texts) == 4
    assert rd.texts[2] != rd.texts[0]


def test_tool_errors_are_plain_sentences_and_readers_have_a_budget():
    rd = Readers([], [])
    sess = harness.new_session(SPEC, judge_model="j", sanity_model="s", judge_fn=rd.judge_fn, sanity_fn=rd.sanity_fn)
    tools = harness.build_tool_group(sess)
    ctx = harness.ToolContext(session=None, run_id=0)  # type: ignore[arg-type]
    for name in ("check", "judge", "sanity"):
        res = tools.execute(ctx, name, {}, endings_only=False)
        assert res.is_error
        assert "write the lesson first" in res.text
    assert tools.execute(ctx, "write_lesson", {"lesson": {"id": "x"}}, endings_only=False).is_error

    def boom(*_a: Any) -> dict[str, Any]:
        raise ValueError("no answer")

    sess.judge_fn = boom
    sess.sanity_fn = boom
    assert not tools.execute(ctx, "write_lesson", {"lesson": LESSON}, endings_only=False).is_error
    assert "could not run" in tools.execute(ctx, "judge", {}, endings_only=False).text
    assert "could not run" in tools.execute(ctx, "sanity", {}, endings_only=False).text
    sess.judgements = harness.MAX_JUDGEMENTS
    sess.sanity_runs = harness.MAX_SANITY
    assert "most judgements" in tools.execute(ctx, "judge", {}, endings_only=False).text
    assert "most sanity checks" in tools.execute(ctx, "sanity", {}, endings_only=False).text


def test_readers_and_the_author_must_be_three_different_models(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="three different models"):
        harness.run_lesson(db_session, SPEC, model="a", judge_model="a", sanity_model="b", root=tmp_path)
    with pytest.raises(ValueError, match="priority"):
        harness.run_lesson(
            db_session, SPEC, model="a", judge_model="b", sanity_model="c", priority="low", root=tmp_path
        )


def test_a_restarted_worker_rebuilds_the_lesson_and_its_readings(db_session: Session, tmp_path: Path):
    rd = Readers([_judge()], ["pass"])
    res, _ = _run(
        db_session,
        tmp_path,
        [[_call(1, "write_lesson", lesson=LESSON)], [_call(2, "judge"), _call(3, "sanity")], [_complete()]],
        rd,
    )
    run = db_session.get_one(AgentRun, res.run.id)
    group = worker.default_tools_for_run(run, tmp_path)
    assert "judge" in set(group._by_public_name)
    sess = harness.rebuild_session(run, harness.engine.RunSpec.model_validate_json(run.spec_json), db_session)
    assert sess.lesson is not None
    assert sess.gate() == []
    assert sess.passed is not None
    assert (sess.judgements, sess.sanity_runs) == (1, 1)
    # c2 cites a passage, so only the recorded judge result says it is unchecked: it survives the restart
    assert sess.unchecked() == ["c2", "c3"]
    assert sess.passed_readings["unchecked"] == ["c2", "c3"]


def test_reader_answers_are_parsed_from_json_or_fenced_text_and_refused_otherwise():
    got = readers.parse('```json\n{"verdict": "pass", "problems": [], "claims": []}\n```', shape="judge")
    assert got["verdict"] == "pass"
    with pytest.raises(ValueError, match="no JSON object"):
        readers.parse("looks fine", shape="sanity")
    with pytest.raises(ValueError, match="verdict"):
        readers.parse({"verdict": "maybe"}, shape="sanity")
    with pytest.raises(ValueError, match="list of claims"):
        readers.parse({"verdict": "pass"}, shape="judge")
    with pytest.raises(ValueError, match="problems"):
        readers.parse({"verdict": "pass", "problems": "x"}, shape="sanity")


def test_the_sanity_reader_sees_the_numbered_lesson_and_its_examples():
    shown = readers.render_lesson(LESSON)
    prompt = readers.SANITY_PROMPT.format(band=SPEC["band"], lesson=shown)
    assert "s1. A carnivore eats meat." in prompt
    assert "c3 [name] An omnivore eats both plants and meat." in prompt
    assert "c1: A carnivore eats plants." in prompt
    assert "e3 (of c3, held out): A pig is an omnivore." in prompt
    assert "held out is not already said" in prompt


def test_the_judge_is_the_judge_lesson_role_with_the_spec_and_lesson_as_context(monkeypatch: pytest.MonkeyPatch):
    from strata_python.clients import models

    seen: dict[str, Any] = {}

    def run(role: str, params: Any, app: str, priority: str = "normal", model: Any = None, timeout: Any = None):
        seen.update(role=role, params=params, model=model, timeout=timeout, url=os.environ.get("STRATA_MODELS_URL"))
        return {"json": _judge()}

    monkeypatch.setattr(models, "run", run)  # the models client is the true external here
    monkeypatch.setenv("STRATA_MODELS_URL", "http://elsewhere.invalid")
    got = readers.judge(SPEC, LESSON, model="m")
    assert got["verdict"] == "pass"
    assert seen["role"] == "judge-lesson"
    assert seen["params"]["preset"] == "lesson-judge-v2"
    assert seen["params"]["context"]["lesson"]["id"] == LESSON["id"]
    assert seen["timeout"] == readers.READER_TIMEOUT_SECONDS
    assert seen["url"] == settings.models_url()  # the configured service for the call...
    assert os.environ["STRATA_MODELS_URL"] == "http://elsewhere.invalid"  # ...and the environment as it was after


def test_lesson_specs_then_lesson_commands(db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cur = tmp_path / "cur"
    nodes = cur / "subjects/science/bio/nodes.json"
    nodes.parent.mkdir(parents=True)
    nodes.write_text(
        json.dumps(
            {
                "skills": [
                    {
                        "id": "science.biology.animal_diets",
                        "title": "Diets",
                        "band": "L1.1",
                        "knowledge_form": "conceptual",
                        "description": "d",
                        "provenance": [{"source": "england-nc-science", "ref": "p. 1"}],
                    },
                    {"id": "maths.x", "title": "X", "band": "L1.1", "knowledge_form": "procedural", "description": "d"},
                ]
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "specs"
    result = run_cli(cli.main, "lesson-specs", str(cur), "--out", str(out), "--subject", "science")
    assert result.code == 0, result.out
    assert [p.name for p in out.iterdir()] == ["science.biology.animal_diets.json"]
    spec = json.loads(next(out.iterdir()).read_text(encoding="utf-8"))
    assert spec["limits"]["max_claims"] == 4
    assert run_cli(cli.main, "lesson-specs", str(tmp_path / "typo"), "--out", str(out), check=False).code != 0

    rd = Readers([_judge()], ["pass"])
    real = harness.run_lesson

    def fake(s: Session, sp: Any, **kw: Any) -> Any:
        kw.update(
            llm_client=Author(
                [[_call(1, "write_lesson", lesson=LESSON)], [_call(2, "judge"), _call(3, "sanity")], [_complete()]]
            ),
            judge_fn=rd.judge_fn,
            sanity_fn=rd.sanity_fn,
            root=tmp_path,
        )
        assert sp["skill"] == "science.biology.animal_diets"
        assert sp["limits"]["max_claims"] == 4
        return real(s, SPEC, **kw)

    monkeypatch.setattr(harness, "run_lesson", fake)
    done = tmp_path / "done"
    got = run_cli(
        cli.main,
        "lesson",
        str(next(out.iterdir())),
        "--out",
        str(done),
        "--model",
        "a",
        "--judge-model",
        "b",
        "--sanity-model",
        "c",
    )
    assert got.code == 0, got.out
    assert json.loads((done / "science.biology.animal_diets.json").read_text(encoding="utf-8"))["status"] == "draft"


def test_quality_problems_refuse_denials_and_two_idea_sentences():
    bad = {
        **LESSON,
        "sentences": [
            {"id": "s1", "text": "A carnivore eats meat; a herbivore eats plants."},
            *LESSON["sentences"][1:],
        ],
        "contrasts": [{"claim": "c1", "wrong": ["A carnivore never eats meat."]}, *LESSON["contrasts"][1:]],
    }
    found = " ".join(harness.code_problems(SPEC, bad))
    assert "only denies the claim" in found
    assert "holds two ideas" in found
    swap = {**LESSON, "contrasts": [{"claim": "c1", "wrong": ["A carnivore eats plants."]}, *LESSON["contrasts"][1:]]}
    assert "only denies" not in " ".join(harness.code_problems(SPEC, swap))


@pytest.mark.parametrize(
    ("claim", "wrong", "denies"),
    [
        ("A carnivore eats meat.", "A carnivore never eats meat.", True),
        ("A carnivore eats meat.", "A carnivore can\u2019t eat meat.", True),
        ("Bats are not birds.", "Bats are birds.", True),
        ("Bats are not birds.", "Bats never fly.", False),
        ("Glass is clear.", "Glass is not clear, wood is.", False),
        ("Glass is clear, wood is opaque.", "Glass is opaque, wood is clear.", False),
        ("A pull can start a sled moving.", "A pull pushes a sled away from you.", False),
    ],
)
def test_only_denies(claim: str, wrong: str, denies: bool):
    assert harness.only_denies(claim, wrong) is denies


def test_two_ideas_in_a_claim_or_a_sentence():
    assert harness._two_ideas("A carnivore eats meat and a herbivore eats plants.")  # pyright: ignore[reportPrivateUsage]
    assert harness._two_ideas("Cats purr; dogs bark.")  # pyright: ignore[reportPrivateUsage]
    assert not harness._two_ideas("Eyes see, ears hear and noses smell.")  # pyright: ignore[reportPrivateUsage]
    assert not harness._two_ideas("An omnivore eats both plants and meat.")  # pyright: ignore[reportPrivateUsage]


def test_an_arguable_wrong_version_or_all_silly_ones_do_not_pass():
    spec_lesson = json.loads(json.dumps(LESSON))
    reading = _judge()
    reading["contrasts"][0] = {**reading["contrasts"][0], "arguable": True, "note": "a lamb needs milk"}
    ok, why = harness.judge_passes(reading, spec_lesson)
    assert not ok
    assert any("arguable" in w for w in why)
    reading = _judge()
    reading["contrasts"][0] = {**reading["contrasts"][0], "silly": True}
    ok, why = harness.judge_passes(reading, spec_lesson)
    assert not ok
    assert any("is silly" in w for w in why)
    assert harness.judge_passes(_judge(), spec_lesson)[0]


def test_one_silly_wrong_version_among_several_is_fine_and_a_missing_reading_is_not_a_pass():
    reading = _judge()
    reading["contrasts"][0] = {**reading["contrasts"][0], "silly": True}
    reading["contrasts"].append(
        {"claim": "c1", "wrong": "A carnivore eats leaves.", "really_wrong": True, "arguable": False, "silly": False}
    )
    lesson = json.loads(json.dumps(LESSON))
    lesson["contrasts"][0]["wrong"].append("A carnivore eats leaves.")
    assert harness.judge_passes(reading, lesson)[0]
    del reading["contrasts"][1]["arguable"]
    ok, why = harness.judge_passes(reading, lesson)
    assert not ok
    assert any("no arguable or silly reading" in w for w in why)
