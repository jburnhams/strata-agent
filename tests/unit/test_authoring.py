"""The authoring engine with a fake kind: the gate, staleness of a reading, the two judgement modes, the models rule,
the candidate record and the rebuild after a restart (docs/authoring.md)."""

import importlib
import json
import pkgutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from strataagent import engine, llm, settings, worker
from strataagent.authoring import candidates, kinds, runner, tools
from strataagent.authoring.diagnostics import complaints_of
from strataagent.authoring.kind import KINDS, Kind, Reader, Source, ToolBinding, Verdict, register
from strataagent.models import (
    AgentRun,
    Artifact,
    AuthoringCandidate,
    AuthoringChoice,
    AuthoringReading,
    AuthoringRun,
    AuthoringScore,
)
from strataagent.tools import ToolContext, ToolResult, ToolSpec


def _words(a: Any) -> list[str]:
    return str(a.get("text", "")).split()


def _code(_brief: Any, a: Any) -> list[tuple[str, str]]:
    return [("length", f"{len(_words(a))} words; at most 6")] if len(_words(a)) > 6 else []


def _apply(_brief: Any, a: Any, patch: dict[str, Any]) -> tuple[Any, list[str]]:
    before, after = str(patch.get("before")), str(patch.get("after"))
    if str(a["text"]).count(before) != 1:
        return a, [f"{before!r} must occur exactly once"]
    return {"text": str(a["text"]).replace(before, after)}, []


def _read(_b: Any, _a: Any, _model: str, _approved: Any) -> Verdict:
    raise AssertionError("tests pass their own reader functions")


def _pass(v: Verdict) -> tuple[bool, list[str]]:
    return bool(v.get("ok")), list(v.get("problems") or [])


GATE = register(
    Kind(
        name="fake_gate",
        system_prompt="Write a short line.",
        criteria=["The line is short and both readers passed it."],
        shape_problems=lambda a: [] if isinstance(a, dict) and "text" in a else ["needs a text"],
        apply_patch=_apply,
        code_checks=_code,
        readers=(
            Reader("judge", "A judge.", _read, _pass, model_key="judge"),
            Reader("sanity", "A sanity reader.", _read, _pass, model_key="sanity", max_calls=1),
        ),
        score=lambda _b, a, _r: {"brevity": (1.0 / max(1, len(_words(a))), "computed")},
    )
)
REVERT = register(
    Kind(
        name="fake_revert",
        mode="keep_revert",
        system_prompt="Write a short line.",
        criteria=["The approved line is done."],
        shape_problems=lambda a: [] if isinstance(a, dict) and "text" in a else ["needs a text"],
        apply_patch=_apply,
        code_checks=_code,
        readers=(Reader("judge", "A pairwise judge.", _read, _pass, model_key="judge"),),
    )
)
BRIEF = {"about": "a cat", "_hidden": "never shown to a model"}
MODELS = {"author": "a", "judge": "j", "sanity": "s"}


class Author:
    """Scripted `LlmClient`: the author's turns, one list of tool calls each."""

    def __init__(self, steps: list[list[llm.LlmToolCall]]) -> None:
        self.steps = list(steps)
        self.requests: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.requests.append(req)
        return llm.LlmResponse(tool_calls=self.steps.pop(0))

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise AssertionError("no batch in this test")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return None


def _call(i: int, name: str, **args: Any) -> llm.LlmToolCall:
    return llm.LlmToolCall(id=f"a{i}", name=name, arguments=args)


def _complete(kind: Kind, status: str = "done") -> llm.LlmToolCall:
    return _call(
        99,
        "Complete",
        status=status,
        summary="finished",
        criteria=[{"criterion": c, "status": "met", "evidence": "readings"} for c in kind.criteria],
        **({} if status == "done" else {"reason": "readers_disagree"}),
    )


class Readers:
    """Reader doubles that answer by script and note which text each was asked about."""

    def __init__(self, **answers: list[Verdict]) -> None:
        self.answers = {k: list(v) for k, v in answers.items()}
        self.texts: list[tuple[str, str, Any]] = []

    def fns(self) -> dict[str, Any]:
        def make(name: str) -> Any:
            def fn(_b: Any, a: Any, _model: str, approved: Any) -> Verdict:
                self.texts.append((name, a["text"], None if approved is None else approved["text"]))
                return self.answers[name].pop(0)

            return fn

        return {k: make(k) for k in self.answers}


OK: Verdict = {"ok": True}
BAD: Verdict = {"ok": False, "problems": ["too dull"]}


def _run(db: Session, tmp: Path, kind: Kind, steps: list[list[llm.LlmToolCall]], rd: Readers, **kw: Any):
    return runner.run_authoring(
        db,
        kind,
        BRIEF,
        models=kw.pop("models", MODELS),
        llm_client=Author(steps),
        reader_fns=rd.fns(),
        root=tmp,
        max_turns=kw.pop("max_turns", 8),
        **kw,
    )


def test_an_artifact_every_reader_passed_is_the_result_and_every_candidate_is_kept(db_session: Session, tmp_path: Path):
    rd = Readers(judge=[OK], sanity=[OK])
    res, art = _run(
        db_session,
        tmp_path,
        GATE,
        [
            [_call(1, "write", artifact={"text": "the cat sat on the very big warm mat"})],
            [_call(2, "edit", patch={"before": "the very big warm", "after": "a"})],
            [_call(3, "judge"), _call(4, "sanity")],
            [_complete(GATE)],
        ],
        rd,
    )
    assert res.approved
    assert art == {"text": "the cat sat on a mat"}
    assert res.calls == {"judge": 1, "sanity": 1}
    assert [(c.version, c.parent_version, c.produced_by, c.passed) for c in _cands(db_session, res)] == [
        (1, None, "author_write", False),
        (2, 1, "author_patch", True),
    ]
    assert _cands(db_session, res)[0].code_problems == 1  # the first draft was too long
    assert {r.reader for r in db_session.scalars(select(AuthoringReading))} == {"judge", "sanity"}
    row = db_session.get_one(AuthoringRun, res.authoring_run_id)
    assert (row.kind, row.judgement_mode, row.passed_candidate_id) == ("fake_gate", "gate", res.passed_candidate_id)
    assert json.loads(row.models_json) == MODELS  # models are kept with the run, not shown to the models


def _cands(db: Session, res: runner.AuthoringResult) -> list[AuthoringCandidate]:
    return list(
        db.scalars(
            select(AuthoringCandidate)
            .where(AuthoringCandidate.authoring_run_id == res.authoring_run_id)
            .order_by(AuthoringCandidate.version)
        )
    )


def test_an_edit_makes_every_reading_stale_and_completion_is_refused(db_session: Session, tmp_path: Path):
    rd = Readers(judge=[OK], sanity=[OK])
    res, art = _run(
        db_session,
        tmp_path,
        GATE,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge"), _call(3, "sanity")],
            [_call(4, "edit", patch={"before": "sat", "after": "ran"})],
            [_complete(GATE)],
            [_complete(GATE, "failed")],
        ],
        rd,
    )
    # the text that passed is kept as the result even though a later edit spoiled it and the run ended
    assert art == {"text": "the cat sat"}
    assert res.approved
    assert [c.passed for c in _cands(db_session, res)] == [True, False]


def test_a_reader_that_did_not_pass_blocks_done_and_a_run_that_never_passed_has_no_result(
    db_session: Session, tmp_path: Path
):
    rd = Readers(judge=[BAD], sanity=[OK])
    res, art = _run(
        db_session,
        tmp_path,
        GATE,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge"), _call(3, "sanity")],
            [_complete(GATE, "failed")],
        ],
        rd,
    )
    assert art is None
    assert not res.approved
    assert res.artifact_sha256 is None
    assert "No version of the fake_gate passed the gate" in res.notes[0]
    saved = db_session.get_one(AuthoringRun, res.authoring_run_id)
    assert saved.passed_candidate_id is None
    assert (saved.ending_reason, saved.ending_reason_by) == ("readers_disagree", "author")


def test_a_reader_has_a_call_budget_and_a_bad_write_or_edit_changes_nothing(db_session: Session, tmp_path: Path):
    rd = Readers(judge=[OK], sanity=[OK])
    res, _ = _run(
        db_session,
        tmp_path,
        GATE,
        [
            [_call(1, "write", artifact={"nope": 1})],
            [_call(2, "write", artifact={"text": "the cat sat"})],
            [_call(3, "edit", patch={"before": "dog", "after": "cat"})],
            [_call(4, "sanity")],
            [_call(5, "sanity")],
            [_call(6, "judge")],
            [_complete(GATE)],
        ],
        rd,
    )
    assert res.calls == {"sanity": 1, "judge": 1}
    assert res.candidates == 1
    assert res.approved


def test_a_run_one_finding_from_passing_gets_one_confirming_read(db_session: Session, tmp_path: Path):
    one = {"ok": False, "problems": ["the line is flat"]}
    rd = Readers(judge=[OK], sanity=[one, OK])
    res, _ = _run(
        db_session,
        tmp_path,
        GATE,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "sanity")],
            [_call(3, "sanity")],  # nothing changed: no confirming read
            [_call(4, "edit", patch={"before": "sat", "after": "ran"})],
            [_call(5, "sanity")],
            [_call(6, "judge")],  # the confirming read passed, so this completes the gate
            [_call(7, "edit", patch={"before": "ran", "after": "hid"})],
            [_call(8, "sanity")],  # only one, ever
            [_complete(GATE, "failed")],
        ],
        rd,
    )
    assert res.calls == {"sanity": 2, "judge": 1}
    assert res.approved  # the confirming read's pass is what lets the run finish


def test_every_role_needs_a_model_which_may_be_shared_and_the_run_is_synchronous(db_session: Session, tmp_path: Path):
    with pytest.raises(ValueError, match="must name a model for sanity"):
        runner.run_authoring(db_session, GATE, BRIEF, models={"author": "a", "judge": "j"}, root=tmp_path)
    with pytest.raises(ValueError, match="priority"):
        runner.run_authoring(db_session, GATE, BRIEF, models=MODELS, priority="low", root=tmp_path)


def test_one_model_may_fill_every_role(db_session: Session, tmp_path: Path):
    rd = Readers(judge=[OK], sanity=[OK])
    res, _ = _run(
        db_session,
        tmp_path,
        GATE,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge"), _call(3, "sanity")],
            [_complete(GATE)],
        ],
        rd,
        models={"author": "m", "judge": "m", "sanity": "m"},
    )
    assert res.approved


def test_a_kind_can_refuse_to_be_given_up_on_before_enough_versions(db_session: Session, tmp_path: Path):
    kind = register(replace(GATE, name="fake_persistent", min_versions_before_giving_up=2))
    rd = Readers(judge=[], sanity=[])
    client = Author(
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_complete(kind, "failed")],
            [_call(2, "edit", patch={"before": "sat", "after": "ran"})],
            [_complete(kind, "failed")],
        ]
    )
    runner.run_authoring(
        db_session, kind, BRIEF, models=MODELS, llm_client=client, reader_fns=rd.fns(), root=tmp_path, max_turns=6
    )
    seen = " ".join(repr(r) for r in client.requests)
    refused = "Only 1 version" in seen
    assert refused
    assert "Only 2 version" not in seen


def test_sources_are_stored_as_artifacts_named_to_the_author_and_given_only_to_the_readers_that_name_them(
    db_session: Session, tmp_path: Path
):
    seen: list[tuple[str, dict[str, str]]] = []

    def judge(b: Any, _a: Any, _m: str, _ap: Any) -> Verdict:
        seen.append(("judge", dict(b.get("_sources", {}))))
        return OK

    def sanity(b: Any, _a: Any, _m: str, _ap: Any) -> Verdict:
        seen.append(("sanity", dict(b.get("_sources", {"none": ""}))))
        return OK

    base = GATE
    kind = register(
        replace(
            base,
            name="fake_sourced",
            sources=lambda _b: [
                Source("rules", "What counts as short.", "five words at most", provenance={"repo": "other"}),
                Source("unused", "Not for the judge.", "x"),
            ],
            readers=(replace(base.readers[0], sources=("rules",)), base.readers[1]),
        )
    )
    client = Author(
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge"), _call(3, "sanity")],
            [_complete(kind)],
        ]
    )
    res, _ = runner.run_authoring(
        db_session,
        kind,
        BRIEF,
        models=MODELS,
        llm_client=client,
        reader_fns={"judge": judge, "sanity": sanity},
        root=tmp_path,
    )
    assert res.approved
    assert seen == [("judge", {"rules": "five words at most"}), ("sanity", {"none": ""})]
    first = repr(client.requests[0])
    assert "rules (18 characters): What counts as short." in first
    assert "Read(ref=" in first
    assert "five words at most" not in first  # the text is read through the artifact, not put in the message
    stored = db_session.scalars(select(Artifact).where(Artifact.kind == "authoring_source")).all()
    assert {json.loads(a.meta_json)["name"] for a in stored} >= {"rules", "unused"}
    row = db_session.get_one(AgentRun, res.run.id)
    assert {x["name"] for x in json.loads(row.spec_json)["context"]["sources"]} == {"rules", "unused"}
    rebuilt = runner.rebuild_session(
        row, runner.engine.RunSpec.model_validate_json(row.spec_json), db_session, root=tmp_path
    )
    assert rebuilt.sources == {"rules": "five words at most", "unused": "x"}  # a restarted run's readers still get them


def test_the_models_never_see_a_hidden_brief_key_or_a_model_name(db_session: Session, tmp_path: Path):
    client = Author([[_call(1, "write", artifact={"text": "the cat sat"})], [_complete(GATE, "failed")]])
    runner.run_authoring(db_session, GATE, BRIEF, models=MODELS, llm_client=client, root=tmp_path, max_turns=4)
    seen = json.dumps([repr(r) for r in client.requests])
    assert "about" in seen
    assert "never shown" not in seen
    assert '"judge": "j"' not in seen


def test_keep_revert_a_worse_version_is_put_back_and_the_approved_one_is_the_result(
    db_session: Session, tmp_path: Path
):
    rd = Readers(judge=[{"ok": True, "done": True}, BAD])
    res, art = _run(
        db_session,
        tmp_path,
        REVERT,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge")],
            [_call(3, "edit", patch={"before": "sat", "after": "dozed"})],
            [_call(4, "judge")],
            [_complete(REVERT)],
        ],
        rd,
    )
    assert art == {"text": "the cat sat"}
    assert res.approved
    # the pairwise judge was shown the approved version beside the working one
    assert rd.texts == [("judge", "the cat sat", None), ("judge", "the cat dozed", "the cat sat")]
    assert [(c.version, c.produced_by, c.passed) for c in _cands(db_session, res)] == [
        (1, "author_write", True),
        (2, "author_patch", False),
        (3, "revert", False),
    ]


def test_keep_revert_is_not_done_until_the_judge_says_so(db_session: Session, tmp_path: Path):
    rd = Readers(judge=[{"ok": True, "done": False}])
    res, art = _run(
        db_session,
        tmp_path,
        REVERT,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge")],
            [_complete(REVERT)],
            [_complete(REVERT, "failed")],
        ],
        rd,
    )
    assert art is None
    assert not res.approved


def test_candidates_are_scored_proposed_and_a_person_may_choose_another(db_session: Session, tmp_path: Path):
    rd = Readers(judge=[OK, OK], sanity=[OK, OK])
    res, _ = _run(
        db_session,
        tmp_path,
        GATE,
        [
            [_call(1, "write", artifact={"text": "the cat sat on a mat"})],
            [_call(2, "judge"), _call(3, "sanity")],
            [_complete(GATE)],
        ],
        rd,
    )
    choice = db_session.scalars(select(AuthoringChoice)).one()
    assert choice.proposed_candidate_id == res.passed_candidate_id
    other = AuthoringCandidate(
        authoring_run_id=res.authoring_run_id, version=9, parent_version=None, artifact_sha256="x", artifact_json="{}"
    )
    db_session.add(other)
    db_session.commit()
    candidates.choose(db_session, res.authoring_run_id, other.id, by="jonathan", adoption="PR 1")
    got = db_session.scalars(select(AuthoringChoice)).one()
    assert (got.chosen_candidate_id, got.chosen_by, got.adoption) == (other.id, "jonathan", "PR 1")
    assert got.proposed_candidate_id == res.passed_candidate_id


def test_a_restarted_worker_rebuilds_the_artifact_and_its_readings(db_session: Session, tmp_path: Path):
    rd = Readers(judge=[OK], sanity=[OK])
    res, _ = _run(
        db_session,
        tmp_path,
        GATE,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge"), _call(3, "sanity")],
            [_complete(GATE)],
        ],
        rd,
    )
    run = db_session.get_one(AgentRun, res.run.id)
    group = worker.default_tools_for_run(run, tmp_path)
    assert {"write", "edit", "check", "judge", "sanity"} <= set(group._by_public_name)
    sess = runner.rebuild_session(run, runner.engine.RunSpec.model_validate_json(run.spec_json), db_session)
    assert sess.artifact == {"text": "the cat sat"}
    assert sess.gate() == []
    assert sess.passed == {"text": "the cat sat"}
    assert sess.calls == {"judge": 1, "sanity": 1}


def test_an_equivalent_reverted_draft_keeps_its_good_enough_approval():
    sess = runner.new_session(REVERT, BRIEF, MODELS)
    sess.set_artifact({"text": "the cat sat"})
    sess.apply_judgement(kept=True, done=False)  # approved first draft, not ready to finish
    sess.set_artifact({"text": "the cat dozed"})
    sess.apply_judgement(kept=False, done=True)  # equivalent to approved, and approved is good enough
    assert sess.approved_done
    assert sess.gate() == []
    sess.apply_judgement(kept=False, done=False)
    assert sess.approved_done  # a later worse or unverified comparison does not unsettle it


def test_a_reader_repeated_complaint_is_reasked_recorded_and_replayed(db_session: Session, tmp_path: Path):
    seen: list[tuple[str, int]] = []

    def read(_b: Any, _a: Any, _m: str, _approved: Any, rc: Any) -> Verdict:
        seen.append((rc.previous_finding, rc.finding_repeats))
        if len(seen) == 1:
            return {"ok": True, "done": "no", "worst_part": "the edges are rough"}
        return {"ok": False, "done": "no", "worst_part": "the edges are rough"}

    kind = register(
        replace(
            REVERT,
            name="fake_repeated_complaint",
            readers=(
                Reader(
                    "judge",
                    "judge",
                    _read,
                    _pass,
                    model_key="judge",
                    done=lambda v: v.get("done") == "yes",
                    wants_context=True,
                    repeat_reask=True,
                ),
            ),
        )
    )
    rd = Readers()
    rd.fns = lambda: {"judge": read}  # real reader/replay code, with a context-aware external-call double
    res, _ = _run(
        db_session,
        tmp_path,
        kind,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge")],
            [_call(3, "edit", patch={"before": "sat", "after": "dozed"})],
            [_call(4, "judge")],
            [_call(5, "judge")],
            [_complete(kind, "blocked")],
        ],
        rd,
    )
    assert seen == [("", 0), ("", 0), ("the edges are rough", 1), ("", 0)]
    assert res.calls["judge"] == 4  # initial complaint, the repeated complaint and re-ask, then the stalled repeat
    assert res.stalled == "the edges are rough", (res.run.status, res.stalled, res.calls, seen)
    assert res.run.status == "blocked"
    run = db_session.get_one(AgentRun, res.run.id)
    rebuilt = runner.rebuild_session(run, engine.RunSpec.model_validate_json(run.spec_json), db_session)
    assert rebuilt.stalled_finding() == res.stalled
    assert rebuilt.calls["judge"] == 4  # the recorded re-ask was not paid for again


def test_a_finding_that_stands_while_others_come_and_go_is_noticed_and_survives_a_rebuild(
    db_session: Session, tmp_path: Path
):
    kind = register(
        replace(
            GATE,
            name="fake_listed_complaints",
            readers=(replace(GATE.readers[0], complaints=complaints_of(_pass)),),
        )
    )
    stands = "major: the prompt names the answer (r1)"
    long = [
        f"major: fault {i} " + chr(97 + i) * 300 for i in range(7)
    ]  # with these the ledger's text of the result is cut
    rd = Readers(
        judge=[
            {"ok": False, "problems": ["major: the hat is upside down (r2)", stands]},
            {"ok": False, "problems": [stands]},
            {
                "ok": False,
                "completed": False,
                "problems": [],
            },  # an unfinished reading does not clear what stood before it
            {"ok": False, "problems": [*long, stands]},
        ]
    )
    res, _ = _run(
        db_session,
        tmp_path,
        kind,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge")],
            [_call(3, "edit", patch={"before": "sat", "after": "dozed"})],
            [_call(4, "judge")],
            [_call(5, "edit", patch={"before": "dozed", "after": "slept"})],
            [_call(6, "judge")],
            [_call(7, "judge")],
            [_complete(kind, "blocked")],
        ],
        rd,
    )
    assert res.calls["judge"] == 4  # noticed, never re-asked
    assert res.stalled == "major the prompt names the answer r1"
    run = db_session.get_one(AgentRun, res.run.id)
    rebuilt = runner.rebuild_session(run, engine.RunSpec.model_validate_json(run.spec_json), db_session)
    assert rebuilt.stalled_finding() == res.stalled
    counts = dict(rebuilt.complaint_counts["judge"])
    assert (len(counts), counts[res.stalled]) == (8, 2)


def test_a_starter_and_declared_mutating_tool_replay_with_auxiliary_state(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def trace(sess: Any, args: dict[str, Any]) -> ToolResult:
        sess.state.setdefault("traces", []).append(args)
        before = str(sess.artifact["text"])
        sess.set_artifact({"text": before + str(args["suffix"])}, {"suffix": args["suffix"]}, produced_by="trace")
        return ToolResult(text=json.dumps({"version": sess.version}))

    kind = register(
        replace(
            GATE,
            name="fake_declared_starter_and_tools",
            starter=lambda _b: {"text": "seed"},
            starter_name="fixture",
            extra_tools=lambda sess: [
                ToolBinding(
                    ToolSpec(
                        name="trace",
                        description="Append deterministic seed data and record its auxiliary call.",
                        parameters={
                            "type": "object",
                            "properties": {"suffix": {"type": "string"}},
                            "required": ["suffix"],
                        },
                        handler=lambda _ctx, args: trace(sess, args),
                    ),
                    replay=True,
                    group="reference-pixels",
                )
            ],
        )
    )
    res, art = _run(
        db_session,
        tmp_path,
        kind,
        [[_call(1, "trace", suffix="-fitted")], [_call(2, "judge"), _call(3, "sanity")], [_complete(kind)]],
        Readers(judge=[OK], sanity=[OK]),
    )
    assert art == {"text": "seed-fitted"}
    assert [(c.produced_by, c.parent_version) for c in _cands(db_session, res)] == [("starter", None), ("trace", 1)]
    run = db_session.get_one(AgentRun, res.run.id)
    assert engine.RunSpec.model_validate_json(run.spec_json).context["tool_groups"] == ["reference-pixels"]
    rebuilt = runner.rebuild_session(run, engine.RunSpec.model_validate_json(run.spec_json), db_session)
    assert rebuilt.artifact == art
    assert rebuilt.replay_tools == {"trace"}
    assert len(rebuilt.state["traces"]) == 1  # recovered deterministically, not discovered in model history
    monkeypatch.setitem(runner.KINDS, kind.name, replace(kind, extra_tools=lambda _s: []))
    with pytest.raises(RuntimeError, match="tool configuration changed"):
        runner.rebuild_session(run, engine.RunSpec.model_validate_json(run.spec_json), db_session)


def test_a_kind_with_a_repeated_or_reserved_reader_name_is_refused():
    rd = Reader("write", "x", _read, _pass)
    with pytest.raises(ValueError, match="reader names"):
        register(Kind(name="bad", system_prompt="", criteria=[], readers=(rd,)))
    with pytest.raises(ValueError, match="exactly one judge"):
        register(Kind(name="bad2", system_prompt="", criteria=[], mode="keep_revert"))


def test_a_reader_is_asked_with_no_transaction_held_open(db_session: Session, tmp_path: Path):
    seen: list[bool] = []

    def slow(_b: Any, _a: Any, _m: str, _ap: Any) -> Verdict:
        seen.append(db_session.in_transaction())
        return OK

    runner.run_authoring(
        db_session,
        GATE,
        BRIEF,
        models=MODELS,
        llm_client=Author(
            [[_call(1, "write", artifact={"text": "the cat sat"})], [_call(2, "judge")], [_complete(GATE, "failed")]]
        ),
        reader_fns={"judge": slow, "sanity": slow},
        root=tmp_path,
        max_turns=4,
    )
    assert seen == [False]


SCORED = register(
    Kind(
        name="fake_scored",
        system_prompt="Write a short line.",
        criteria=["The line is short and the judge passed it."],
        shape_problems=lambda a: [] if isinstance(a, dict) and "text" in a else ["needs a text"],
        apply_patch=_apply,
        code_checks=_code,
        readers=(Reader("judge", "A judge.", _read, _pass, model_key="judge", max_calls=4),),
        score=lambda _b, a, _r: {"brevity": (1.0 / max(1, len(_words(a))), "computed")},
    )
)


def test_the_proposal_is_the_passing_candidate_with_the_best_total_not_the_best_scoring_one(
    db_session: Session, tmp_path: Path
):
    rd = Readers(judge=[OK, OK, BAD])
    res, art = _run(
        db_session,
        tmp_path,
        SCORED,
        [
            [_call(1, "write", artifact={"text": "the cat sat on a mat"})],
            [_call(2, "judge")],
            [_call(3, "edit", patch={"before": "the cat sat on a mat", "after": "the cat sat"})],
            [_call(4, "judge")],
            [_call(5, "edit", patch={"before": "the cat sat", "after": "cat"})],
            [_call(6, "judge")],
            [_complete(SCORED, "failed")],
        ],
        rd,
    )
    cands = {c.version: c for c in _cands(db_session, res)}
    assert [c.passed for c in cands.values()] == [True, True, False]
    # version 3 scores highest (one word) but did not pass; version 2 beats version 1 (three words against six)
    assert res.passed_candidate_id == cands[2].id
    assert art == {"text": "the cat sat"}
    scores = {c.version: _score(db_session, c) for c in cands.values()}
    assert scores[3] > scores[2] > scores[1]
    assert db_session.scalars(select(AuthoringChoice)).one().proposed_candidate_id == cands[2].id


def _score(db: Session, c: AuthoringCandidate) -> float:
    return sum(x.value for x in db.scalars(select(AuthoringScore).where(AuthoringScore.candidate_id == c.id)))


def test_a_run_a_restarted_worker_finished_is_kept_by_finalize_and_only_once(db_session: Session, tmp_path: Path):
    rd = Readers(judge=[OK], sanity=[OK])
    res, _ = _run(
        db_session,
        tmp_path,
        GATE,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge"), _call(3, "sanity")],
            [_complete(GATE)],
        ],
        rd,
    )
    run = db_session.get_one(AgentRun, res.run.id)
    assert runner.finalize_run(db_session, run, root=tmp_path) is None  # run_authoring already kept it
    db_session.execute(delete(AuthoringReading))
    db_session.execute(delete(AuthoringScore))
    db_session.execute(delete(AuthoringChoice))
    db_session.execute(delete(AuthoringCandidate))
    db_session.execute(delete(AuthoringRun))
    db_session.commit()
    kept = runner.finalize_run(db_session, run, root=tmp_path)
    assert kept is not None
    assert kept.passed_candidate_id is not None
    assert runner.finalize_run(db_session, run, root=tmp_path) is None
    judge = db_session.scalars(select(AuthoringReading).where(AuthoringReading.reader == "judge")).one()
    assert json.loads(judge.detail_json)["passed"] is True  # the recorded summary, not the whole verdict


def test_a_run_saved_while_parked_is_filled_in_when_a_worker_finishes_it(db_session: Session, tmp_path: Path):
    """A low-priority run is saved with no candidates while it waits for a model; the worker that finishes it fills that
    same row in, so whatever points at it (an Etch request) sees the finished run."""
    rd = Readers(judge=[OK], sanity=[OK])
    res, _ = _run(
        db_session,
        tmp_path,
        GATE,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge"), _call(3, "sanity")],
            [_complete(GATE)],
        ],
        rd,
    )
    run = db_session.get_one(AgentRun, res.run.id)
    for table in (AuthoringReading, AuthoringScore, AuthoringChoice, AuthoringCandidate):
        db_session.execute(delete(table))
    parked = db_session.scalars(select(AuthoringRun)).one()
    parked.status, parked.passed_candidate_id = "waiting_llm", None
    db_session.add(AuthoringChoice(authoring_run_id=parked.id, proposed_candidate_id=None))  # as saved while parked
    db_session.commit()
    kept = runner.finalize_run(db_session, run, root=tmp_path)
    assert kept is not None
    assert kept.id == parked.id
    assert kept.status == run.status
    assert kept.passed_candidate_id is not None
    assert db_session.scalars(select(AuthoringRun)).one().id == parked.id
    choice = db_session.scalars(select(AuthoringChoice)).one()  # one row, so a person can still choose later
    assert choice.proposed_candidate_id == kept.passed_candidate_id
    assert runner.finalize_run(db_session, run, root=tmp_path) is None


def test_the_author_command_runs_a_kind_and_refuses_an_unknown_one_or_a_missing_brief(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from strata_python.testing import run_cli

    from strataagent import cli

    brief = tmp_path / "brief.json"
    brief.write_text(json.dumps(BRIEF), encoding="utf-8")
    assert run_cli(cli.main, "author", "no_such_kind", str(brief), check=False).code != 0
    assert run_cli(cli.main, "author", "fake_gate", str(tmp_path / "missing.json"), check=False).code != 0
    real = runner.run_authoring
    rd = Readers(judge=[OK], sanity=[OK])

    def fake(s: Session, kind: Kind, b: dict[str, Any], **kw: Any) -> Any:
        kw.update(
            llm_client=Author(
                [
                    [_call(1, "write", artifact={"text": "the cat sat"})],
                    [_call(2, "judge"), _call(3, "sanity")],
                    [_complete(GATE)],
                ]
            ),
            reader_fns=rd.fns(),
            root=tmp_path,
        )
        return real(s, kind, b, **kw)

    monkeypatch.setattr(runner, "run_authoring", fake)
    done = tmp_path / "done.json"
    got = run_cli(
        cli.main, "author", "fake_gate", str(brief), "--out", str(done), "--models", "author=a", "judge=j", "sanity=s"
    )
    assert got.code == 0, got.out
    assert "approved: every check passed" in got.out
    assert json.loads(done.read_text(encoding="utf-8")) == {"text": "the cat sat"}


def test_edit_check_and_readers_refuse_before_anything_is_written_and_a_failing_reader_is_a_plain_error(
    db_session: Session, tmp_path: Path
):
    def boom(_b: Any, _a: Any, _m: str, _ap: Any) -> Verdict:
        raise RuntimeError("the model is down")

    res, _ = runner.run_authoring(
        db_session,
        SCORED,
        BRIEF,
        models=MODELS,
        llm_client=Author(
            [
                [_call(1, "edit", patch={"before": "a", "after": "b"}), _call(2, "check"), _call(3, "judge")],
                [_call(4, "write", artifact={"text": "the cat sat"})],
                [_call(5, "edit", patch={"before": "dog", "after": "cat"}), _call(6, "check"), _call(7, "judge")],
                [_complete(SCORED, "failed")],
            ]
        ),
        reader_fns={"judge": boom},
        root=tmp_path,
        max_turns=6,
    )
    assert res.candidates == 1
    assert res.calls == {}
    run = db_session.get_one(AgentRun, res.run.id)
    from strataagent.models import RunEvent

    texts = [
        json.loads(e.payload_json).get("text", "")
        for e in db_session.scalars(select(RunEvent).where(RunEvent.run_id == run.id, RunEvent.kind == "tool_result"))
    ]
    assert sum("write the artifact first" in t for t in texts) == 3
    assert any("the judge could not run: the model is down" in t for t in texts)
    assert any("nothing was changed" in t for t in texts)
    assert any('"brevity"' in t for t in texts)  # check reports the computed scores


def test_a_rebuild_that_cannot_replay_a_change_says_so(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    res, _ = _run(
        db_session,
        tmp_path,
        GATE,
        [[_call(1, "write", artifact={"text": "the cat sat"})], [_complete(GATE, "failed")]],
        Readers(judge=[], sanity=[]),
    )
    run = db_session.get_one(AgentRun, res.run.id)
    from dataclasses import replace

    stricter = replace(GATE, shape_problems=lambda _a: ["rules changed"])
    monkeypatch.setitem(runner.KINDS, "fake_gate", stricter)
    with pytest.raises(RuntimeError, match="Could not rebuild"):
        runner.rebuild_session(run, runner.engine.RunSpec.model_validate_json(run.spec_json), db_session)


def test_finalize_ignores_another_workload_and_an_unfinished_run(db_session: Session, tmp_path: Path):
    from strataagent import engine

    other = engine.create_run(
        db_session,
        engine.RunSpec(template_name="x", system_prompt="s", model="m", priority="high", initial_user_message="hi"),
    )
    row = db_session.get_one(AgentRun, other.id)
    assert runner.finalize_run(db_session, row, root=tmp_path) is None
    res, _ = _run(db_session, tmp_path, GATE, [[_complete(GATE, "failed")]], Readers(judge=[], sanity=[]))
    assert res.candidates == 0


def test_a_saved_run_reads_back_with_its_candidates_diffs_readings_and_sources(db_session: Session, tmp_path: Path):
    from strataagent.authoring import saved

    kind = register(
        replace(GATE, name="fake_paged", sources=lambda _b: [Source("rules", "What counts as short.", "five words")])
    )
    rd = Readers(judge=[OK], sanity=[OK])
    res, _ = _run(
        db_session,
        tmp_path,
        kind,
        [
            [_call(1, "write", artifact={"text": "the cat sat on the very big warm mat"})],
            [_call(2, "edit", patch={"before": "the very big warm", "after": "a"})],
            [_call(3, "judge"), _call(4, "sanity")],
            [_complete(kind)],
        ],
        rd,
    )
    rows = saved.list_runs(db_session)
    assert [(r.kind, r.status, r.candidates, r.passed_version, r.run_id) for r in rows][:1] == [
        ("fake_paged", "done", 2, 2, res.run.id)
    ]
    doc = saved.get_run(db_session, res.authoring_run_id)
    assert doc.brief == {"about": "a cat"}  # a hidden key is not shown
    assert doc.source_names == ["rules"]
    first, second = doc.candidate_list
    assert first.text == "the cat sat on the very big warm mat"
    assert first.diff == ""
    assert "-the cat sat on the very big warm mat" in second.diff
    assert "+the cat sat on a mat" in second.diff
    assert second.passed
    assert {(r.reader, r.ok) for r in second.readings} == {("judge", True), ("sanity", True)}
    # a person's choice is read back as versions, not candidate ids
    by_version = {
        c.version: c.id
        for c in db_session.scalars(
            select(AuthoringCandidate).where(AuthoringCandidate.authoring_run_id == res.authoring_run_id)
        )
    }
    choice = db_session.scalars(
        select(AuthoringChoice).where(AuthoringChoice.authoring_run_id == res.authoring_run_id)
    ).one()
    choice.proposed_candidate_id, choice.chosen_candidate_id = by_version[2], by_version[1]
    choice.chosen_by, choice.adoption = "a person", "adopted by hand"
    db_session.flush()
    again = saved.get_run(db_session, res.authoring_run_id)
    assert (again.proposed_version, again.chosen_version, again.adoption) == (2, 1, "adopted by hand")
    assert saved.list_runs(db_session)[0].id == res.authoring_run_id


def test_a_reading_shows_its_summary_findings_and_problems_and_an_unknown_run_is_a_404(client: Any):
    from strataagent.authoring import saved
    from strataagent.models import AuthoringReading

    r = AuthoringReading(
        candidate_id=1,
        reader="review",
        ok=False,
        model="m",
        detail_json=json.dumps(
            {"summary": "s", "problems": ["p"], "findings": [{"severity": "major", "category": "aids", "title": "t"}]}
        ),
    )
    v = saved._reading(r)
    assert (v.summary, v.problems) == ("s", ["p", "major (aids): t"])
    assert candidates.artifact_text('{"toml": "x = 1"}') == "x = 1"
    assert candidates.artifact_text('{"a": 1, "b": "x"}').startswith("{")
    assert client.get("/api/authoring").status_code == 200
    assert isinstance(client.get("/api/authoring").json(), list)
    assert client.get("/api/authoring/99999").status_code == 404


def test_a_kind_can_take_criteria_from_the_brief_show_the_author_its_picture_and_give_a_reader_the_run(
    db_session: Session, tmp_path: Path
):
    seen: list[Any] = []

    def reader(_b: Any, a: Any, _m: str, _approved: Any, rc: Any) -> Verdict:
        seen.append((a["text"], rc.client is not None, rc.tool is not None))
        return {"ok": True, "done": True}

    drawn = register(
        Kind(
            name="fake_visual",
            mode="keep_revert",
            system_prompt="Draw.",
            criteria=[],
            criteria_for=lambda b: [f"The picture shows {b['about']}."],
            render=lambda _b, a: (b"\x89PNG-" + a["text"].encode(), "image/png"),
            shape_problems=lambda a: [] if isinstance(a, dict) and "text" in a else ["needs a text"],
            apply_patch=_apply,
            readers=(Reader("judge", "A judge.", reader, _pass, model_key="judge", wants_context=True),),
        )
    )
    assert drawn.criteria_of(BRIEF) == ["The picture shows a cat."]
    client = Author(
        [
            [_call(1, "write", artifact={"text": "cat"})],
            [_call(2, "judge")],
            [
                _call(
                    99,
                    "Complete",
                    status="done",
                    summary="finished",
                    criteria=[{"criterion": "The picture shows a cat.", "status": "met", "evidence": "judge"}],
                )
            ],
        ]
    )
    res, art = runner.run_authoring(
        db_session, drawn, BRIEF, models={"author": "a", "judge": "j"}, llm_client=client, root=tmp_path, max_turns=6
    )
    assert res.approved
    assert art == {"text": "cat"}
    assert seen == [("cat", True, True)]
    shown = [m for r in client.requests for m in r.messages if "artifact://" in str(m)]
    assert shown  # the answer to the write carried the picture's artifact ref


def test_a_run_drawn_code_mode_can_write_through_code_and_a_rebuild_replays_it(db_session: Session, tmp_path: Path):
    from strataagent import sandbox

    if not sandbox.available() or not sandbox.hosted():
        pytest.skip("no sandbox runner that can call host functions")
    rd = Readers(judge=[OK], sanity=[OK])
    code = (
        'problems = write({"text": "a cat sat"})\n'
        'edit({"before": "sat", "after": "slept"})\n'
        "[artifact()['text'], problems, brief()['about']]"
    )
    res, art = _run(
        db_session,
        tmp_path,
        GATE,
        [
            [_call(1, "run_python", code=code)],
            [_call(2, "judge"), _call(3, "sanity")],
            [_complete(GATE)],
        ],
        rd,
        code_mode="python",
    )
    assert res.approved
    assert art == {"text": "a cat slept"}
    row = db_session.scalars(select(AgentRun).where(AgentRun.id == res.run.id)).one()
    assert json.loads(row.spec_json)["context"]["code_mode"] == "python"
    rebuilt = runner.rebuild_session(row, engine.RunSpec.model_validate_json(row.spec_json), db_session, root=tmp_path)
    assert rebuilt.code_mode == "python"
    assert rebuilt.artifact == {"text": "a cat slept"}
    assert rebuilt.version == 2
    group = tools.build_tool_group(rebuilt)
    ctx = ToolContext(session=db_session, run_id=res.run.id, artifact_root=tmp_path)
    before = (rebuilt.artifact, rebuilt.version, dict(rebuilt.state))
    failed = group.execute(ctx, "run_python", {"code": 'write({"text": "discarded"})\nwrite({})'})
    assert failed.is_error
    assert (rebuilt.artifact, rebuilt.version, rebuilt.state) == before


def test_the_code_mode_is_drawn_from_the_setting_and_a_run_without_it_has_no_code_tool(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "authoring_code_mode", lambda: "off")
    assert runner.draw_code_mode() == "off"
    monkeypatch.setattr(settings, "authoring_code_mode", lambda: "python")
    assert runner.draw_code_mode() == "python"
    monkeypatch.setattr(settings, "authoring_code_mode", lambda: "off|python")
    assert {runner.draw_code_mode() for _ in range(60)} == {"off", "python"}
    with pytest.raises(ValueError, match="off or python"):
        settings._code_mode("off|rust")


def test_report_problem_is_offered_to_a_share_of_runs_and_recorded(monkeypatch: pytest.MonkeyPatch):
    with pytest.raises(ValueError, match="0 to 100"):
        settings._percent("150")
    sess = runner.new_session(GATE, BRIEF, MODELS)
    names = lambda s: {sp.name for sp, _ in tools.build_tool_group(s)._by_public_name.values()}  # noqa: E731
    assert "ReportProblem" not in names(sess)
    sess.report_problem = True
    assert "ReportProblem" in names(sess)


def test_a_kind_with_a_reference_stores_it_and_shows_it_to_the_author_at_the_start(db_session: Session, tmp_path: Path):
    kind = replace(GATE, reference=lambda _b: (b"\x89PNGfake", "image/png"))
    res, _art = _run(db_session, tmp_path, kind, [[_complete(GATE, "blocked")]], Readers(judge=[], sanity=[]))
    row = db_session.scalars(select(AgentRun).where(AgentRun.id == res.run.id)).one()
    refs = json.loads(row.spec_json)["initial_image_refs"]
    assert len(refs) == 1


def test_interleaved_readings_rebuild_against_their_original_artifact_hashes(db_session: Session, tmp_path: Path):
    rd = Readers(judge=[{"ok": True, "done": True}, {"ok": False, "done": False}])
    res, art = _run(
        db_session,
        tmp_path,
        REVERT,
        [
            [_call(1, "write", artifact={"text": "EARLY"})],
            [_call(2, "judge")],
            [_call(3, "edit", patch={"before": "EARLY", "after": "LATER"})],
            [_call(4, "judge")],
            [_complete(REVERT, "blocked")],
        ],
        rd,
    )
    assert art == {"text": "EARLY"}  # rejecting LATER restores the approved EARLY candidate
    original_hashes = [c.artifact_sha256 for c in _cands(db_session, res)]
    run = db_session.get_one(AgentRun, res.run.id)
    rebuilt = runner.rebuild_session(run, engine.RunSpec.model_validate_json(run.spec_json), db_session)
    assert rebuilt.artifact == art
    assert [c.hash for c in rebuilt.candidates] == original_hashes
    assert [c.readings["judge"].hash for c in rebuilt.candidates if "judge" in c.readings] == original_hashes[:2]
    assert [c.readings["judge"].ok for c in rebuilt.candidates if "judge" in c.readings] == [True, False]
    assert rebuilt.approved_version == 1
    assert rebuilt.approved == {"text": "EARLY"}


def test_repeated_question_and_tool_group_misconfigurations_are_refused(db_session: Session, tmp_path: Path):
    reader = Reader("judge", "judge", _read, _pass, wants_context=True)
    with pytest.raises(ValueError, match="repeated-question reader needs ReaderContext"):
        register(
            Kind(
                name="fake_invalid_repeat",
                system_prompt="Write a short line.",
                criteria=["two readers pass"],
                readers=(replace(reader, wants_context=False, repeat_reask=True),),
            )
        )
    kind = register(replace(GATE, name="fake_missing_context", prepare_session=lambda _s, _ctx: None))
    with pytest.raises(ValueError, match="needs a tool context"):
        tools.build_tool_group(runner.new_session(kind, BRIEF, MODELS))

    conflict = ToolBinding(
        ToolSpec(
            name="trace",
            description="test declaration conflict",
            parameters={"type": "object", "properties": {}},
            handler=lambda _ctx, _args: ToolResult(text="t"),
        ),
        replay=True,
        replay_recorded=lambda _ctx, _args, _result: ToolResult(text="recorded"),
    )
    invalid = register(replace(GATE, name="fake_conflicting_replay", extra_tools=lambda _s: [conflict]))
    with pytest.raises(ValueError, match="cannot replay both"):
        tools.build_tool_group(runner.new_session(invalid, BRIEF, MODELS))

    reserved = ToolBinding(
        ToolSpec(
            name="judge",
            description="a duplicate name must not shadow a reader",
            parameters={"type": "object", "properties": {}},
            handler=lambda _ctx, _args: ToolResult(text="t"),
        )
    )
    invalid = register(replace(GATE, name="fake_duplicate_tool", extra_tools=lambda _s: [reserved]))
    with pytest.raises(ValueError, match="duplicate tool names"):
        tools.build_tool_group(runner.new_session(invalid, BRIEF, MODELS))


def test_a_failed_repeat_reask_preserves_the_verdict_and_reader_budget(db_session: Session, tmp_path: Path):
    seen: list[str] = []
    callee = register(
        replace(
            GATE,
            name="fake_reask_failure",
            readers=(replace(GATE.readers[0], repeat_reask=True, wants_context=True), GATE.readers[1]),
        )
    )

    def judge(_brief: Any, _artifact: Any, _model: str, _approved: Any, rc: Any) -> Verdict:
        seen.append(rc.previous_finding)
        if rc.previous_finding:
            raise RuntimeError("re-ask provider unavailable")
        return {**BAD, "worst_element": "cat", "worst_part": "the edges are rough", "problems": ["the edges are rough"]}

    sess = runner.new_session(callee, BRIEF, MODELS, reader_fns={"judge": judge})
    group = tools.build_tool_group(sess)
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    assert not group.execute(ctx, "write", {"artifact": {"text": "cat"}}).is_error
    assert not group.execute(ctx, "judge", {}).is_error
    assert not group.execute(ctx, "edit", {"patch": {"before": "cat", "after": "cat sat"}}).is_error
    response = group.execute(ctx, "judge", {})
    assert not response.is_error
    assert len(seen) == 3
    assert seen[-1] == "cat the edges are rough"
    assert sess.calls["judge"] == 2  # the failed extra attempt is not billed as a completed reader call
    assert sess.finding_repeats["judge"] == 1
    assert not sess.readings["judge"].ok
    refused = group.execute(
        ctx,
        "Complete",
        {
            "status": "done",
            "summary": "not valid",
            "criteria": [{"criterion": c, "status": "met", "evidence": "boundary"} for c in callee.criteria],
        },
    )
    assert refused.is_error


def test_code_undo_restores_artifact_approval_and_auxiliary_state(db_session: Session, tmp_path: Path):
    import copy

    kind = replace(REVERT, name="fake_failed_code_rollback")

    def judge(_brief: Any, artifact: Any, _model: str, _approved: Any) -> Verdict:
        if artifact["text"] == "initial":
            return {"ok": True, "done": True}
        return {"ok": False, "done": False, "worst_element": "cat", "worst_part": "rough edges"}

    sess = runner.new_session(kind, BRIEF, MODELS, reader_fns={"judge": judge})
    sess.code_mode = "python"
    sess.state["domain-cache"] = {"window": "preserved"}
    group = tools.build_tool_group(sess)
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    assert not group.execute(ctx, "write", {"artifact": {"text": "initial"}}).is_error
    assert not group.execute(ctx, "judge", {}).is_error
    for _ in range(3):
        assert not group.execute(ctx, "edit", {"patch": {"before": "initial", "after": "rough"}}).is_error
        assert not group.execute(ctx, "judge", {}).is_error
    assert sess.finding_repeats["judge"] >= 1
    before = (
        copy.deepcopy(sess.artifact),
        copy.deepcopy(sess.approved),
        sess.approved_version,
        sess.approved_done,
        sess.version,
        copy.deepcopy(sess.passed),
        sess.passed_version,
        dict(sess.calls),
        dict(sess.last_findings),
        dict(sess.finding_repeats),
        copy.deepcopy(sess.state),
        [(c.version, copy.deepcopy(c.artifact), c.produced_by) for c in sess.candidates],
    )
    undo = tools._code_undo(sess)
    accepted = group.execute(ctx, "write", {"artifact": {"text": "changed"}})
    assert not accepted.is_error
    rejected = group.execute(ctx, "write", {"artifact": {}})
    assert rejected.is_error
    sess.state["domain-cache"] = {"window": "changed by the failed program"}
    undo()
    after = (
        copy.deepcopy(sess.artifact),
        copy.deepcopy(sess.approved),
        sess.approved_version,
        sess.approved_done,
        sess.version,
        copy.deepcopy(sess.passed),
        sess.passed_version,
        dict(sess.calls),
        dict(sess.last_findings),
        dict(sess.finding_repeats),
        copy.deepcopy(sess.state),
        [(c.version, copy.deepcopy(c.artifact), c.produced_by) for c in sess.candidates],
    )
    assert after == before


def test_every_kind_tells_its_author_not_to_hide_a_problem() -> None:
    names = [m.name for m in pkgutil.iter_modules(kinds.__path__)]
    for name in names:
        importlib.import_module(f"{kinds.__name__}.{name}")
    real = [k for k in KINDS.values() if not k.name.startswith(("fake_", "test_"))]
    assert {"story", "lesson", "redraw", "round_spec", "round_template", "diagram_svg", "diagram_shapes"} <= {
        k.name for k in real
    }
    for kind in real:
        assert "Never get a pass by hiding a problem" in kind.system_prompt, kind.name
        assert "'blocked'" in kind.system_prompt, kind.name


def test_a_reader_that_keeps_failing_lets_the_run_end_blocked_and_earlier_findings_reach_the_next_reading(
    db_session: Session, tmp_path: Path
):
    def broken(_b: Any, _a: Any, _m: str, _approved: Any) -> Verdict:
        raise RuntimeError("no screenshots")

    def session_run(calls: int):
        return runner.run_authoring(
            db_session,
            replace(GATE, min_versions_before_giving_up=3),
            BRIEF,
            models=MODELS,
            llm_client=Author(
                [[_call(1, "write", artifact={"text": "the cat sat"})]]
                + [[_call(2 + n, "judge")] for n in range(calls)]
                + [[_complete(GATE, "blocked")] for _ in range(4)]
            ),
            reader_fns={"judge": broken},
            root=tmp_path,
            max_turns=3 + calls,
        )

    assert session_run(2)[0].run.status == "blocked"
    with pytest.raises(
        IndexError
    ):  # one failure may be a passing one: blocked is refused, and the run asks for more turns
        session_run(1)

    sess = runner.new_session(GATE, BRIEF, MODELS)
    sess.observe_complaints("judge", ["add a verb"])
    sess.observe_complaints("judge", ["too long"])
    assert sess.asked["judge"] == ["add a verb", "too long"]
