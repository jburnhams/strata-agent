"""A reader that is a run (Keel `tools-and-agents.md` §4k clause 3): declared by template, recorded against the text it
read, and replayed from the record."""

import json
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import db, engine
from strataagent.authoring import runner
from strataagent.authoring.kind import Reader, ReaderContext, RunReader, Verdict, as_child, register
from strataagent.authoring.kinds import round_spec, round_template
from strataagent.authoring.kinds.round_spec import ROUND_SPEC
from strataagent.authoring.kinds.round_template import ROUND_REVIEW, ROUND_TEMPLATE
from strataagent.models import AgentRun, RunEvent
from strataagent.roundreview import harness
from strataagent.tools import ToolContext
from tests.unit.test_authoring import REVERT, Readers, _call, _complete, _run

AS_RUN = RunReader("fake.review", 3, "nothing else can tell", 0.5, 1000)


def test_the_round_review_is_declared_by_template_on_both_round_kinds() -> None:
    assert (ROUND_REVIEW.template, ROUND_REVIEW.version) == (harness.TEMPLATE, harness.TEMPLATE_VERSION)
    for kind in (ROUND_TEMPLATE, ROUND_SPEC):
        (review,) = [r for r in kind.readers if r.name == "review"]
        assert review.as_run == ROUND_REVIEW


@pytest.mark.parametrize("module", [round_template, round_spec])
def test_a_round_kinds_review_asks_for_the_run_as_the_authors_child(
    module: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class Asked(Exception):
        pass

    seen: dict[str, Any] = {}

    def run_round_review(_s: Any, _kit: Any, **kw: Any) -> Any:
        seen.update(kw)
        raise Asked

    @contextmanager
    def session() -> Generator[object]:
        yield object()

    monkeypatch.setattr(db, "session", session)
    monkeypatch.setattr(harness, "run_round_review", run_round_review)
    monkeypatch.setattr(module, "make_kit", lambda *a, **k: (tmp_path, []))
    rc = ReaderContext(
        tool=ToolContext(session=cast(Session, object()), run_id=77), client=None, as_run=ROUND_REVIEW, candidate="abc"
    )
    with pytest.raises(Asked):
        module.review({}, {}, "haiku", None, rc)
    assert (seen["parent_run_id"], seen["reader_of"]) == (77, "abc")
    assert (seen["max_cost_usd"], seen["max_tokens_in"]) == (ROUND_REVIEW.max_cost_usd, ROUND_REVIEW.max_tokens_in)


def test_a_run_reader_says_why_and_takes_the_run_that_asked() -> None:
    with pytest.raises(ValueError, match="says why"):
        Reader("judge", "judge", lambda *a: {}, lambda v: (True, []), as_run=AS_RUN)
    assert as_child(None) == {}


def test_a_run_readers_allowance_is_added_without_raising_the_authors_own_limits() -> None:
    budgets = engine.RunBudgets(max_cost_usd=1.0, max_tokens_in=10)
    got = runner.with_reader_allowance(ROUND_TEMPLATE, budgets)
    (review,) = [r for r in ROUND_TEMPLATE.readers if r.name == "review"]
    assert (got.max_cost_usd, got.max_tokens_in) == (1.0, 10)
    assert got.reader_cost_usd == (review.max_calls + 1) * ROUND_REVIEW.max_cost_usd
    assert got.reader_tokens_in == (review.max_calls + 1) * ROUND_REVIEW.max_tokens_in


def test_a_run_readers_verdict_is_recorded_with_its_text_and_replayed_without_it(
    db_session: Session, tmp_path: Path
) -> None:
    asked: list[dict[str, Any]] = []

    def read(_b: Any, _a: Any, _m: str, _approved: Any, rc: Any) -> Verdict:
        asked.append(as_child(rc))
        child = engine.create_run(
            rc.tool.session, engine.RunSpec(initial_user_message="r"), parent_run_id=asked[-1]["parent_run_id"]
        )
        return {"ok": True, "done": "yes", "reader_run": child.id}

    def passes(v: Verdict) -> tuple[bool, list[str]]:
        return bool(v["ok"]), []

    kind = register(
        replace(
            REVERT,
            name="fake_run_reader",
            readers=(
                Reader(
                    "judge",
                    "judge",
                    read,
                    passes,
                    model_key="judge",
                    done=lambda v: v.get("done") == "yes",
                    wants_context=True,
                    as_run=AS_RUN,
                ),
            ),
        )
    )
    rd = Readers()
    rd.fns = lambda: {"judge": read}
    res, _ = _run(
        db_session,
        tmp_path,
        kind,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge")],
            [_complete(kind)],
        ],
        rd,
    )
    run = db_session.get_one(AgentRun, res.run.id)
    (event,) = [
        e
        for e in db_session.scalars(select(RunEvent).where(RunEvent.run_id == run.id, RunEvent.kind == "tool_result"))
        if json.loads(e.payload_json)["id"] == "a2"
    ]
    record = json.loads(event.payload_json)["record"]
    assert asked[0]["parent_run_id"] == run.id
    assert asked[0]["reader_of"] == record["candidate"]
    assert asked[0]["max_cost_usd"] == AS_RUN.max_cost_usd
    assert (record["template"], record["template_version"]) == ("fake.review", 3)
    assert db_session.get_one(AgentRun, record["reader_run"]).parent_run_id == run.id

    spec = engine.RunSpec.model_validate_json(run.spec_json)
    assert runner.rebuild_session(run, spec, db_session).gate() == []
    assert len(asked) == 1  # the stored verdict was applied, the reader not asked again

    # A provider may give a later call the same id: each reading is still checked against its own result.
    for e in db_session.scalars(select(RunEvent).where(RunEvent.run_id == run.id)):
        body = json.loads(e.payload_json)
        if e.kind in ("tool_call", "tool_result") and body.get("id") == "a1":
            body["id"] = "a2"
            e.payload_json = json.dumps(body)
    db_session.commit()
    assert runner.rebuild_session(run, spec, db_session).gate() == []

    payload = json.loads(event.payload_json)
    payload["record"]["candidate"] = "of another text"
    event.payload_json = json.dumps(payload)
    db_session.commit()
    with pytest.raises(RuntimeError, match="of another text"):
        runner.rebuild_session(run, spec, db_session)


def test_two_readings_of_different_texts_under_one_call_id_rebuild(db_session: Session, tmp_path: Path) -> None:
    texts: list[str] = []

    def keep(_b: Any, _a: Any, _m: str, _approved: Any, rc: Any) -> Verdict:
        texts.append(rc.candidate)
        return {"ok": True, "done": "yes" if len(texts) > 1 else "no"}

    reader = Reader(
        "judge",
        "judge",
        keep,
        lambda v: (bool(v["ok"]), []),
        model_key="judge",
        done=lambda v: v.get("done") == "yes",
        wants_context=True,
        as_run=AS_RUN,
    )
    kind = register(replace(REVERT, name="fake_run_reader_twice", readers=(reader,)))
    rd = Readers()
    rd.fns = lambda: {"judge": keep}
    res, _ = _run(
        db_session,
        tmp_path,
        kind,
        [
            [_call(1, "write", artifact={"text": "the cat sat"})],
            [_call(2, "judge")],
            [_call(3, "write", artifact={"text": "the dog sat"})],
            [_call(4, "judge")],
            [_complete(kind)],
        ],
        rd,
    )
    assert len(set(texts)) == 2
    for e in db_session.scalars(select(RunEvent).where(RunEvent.run_id == res.run.id)):
        body = json.loads(e.payload_json)
        if e.kind in ("tool_call", "tool_result") and body.get("id") == "a4":
            body["id"] = "a2"
            e.payload_json = json.dumps(body)
    db_session.commit()
    run = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    assert runner.rebuild_session(run, spec, db_session).gate() == []
    assert len(texts) == 2


def test_a_run_queued_before_its_reader_was_a_run_gets_the_readers_room_when_it_resumes(db_session: Session) -> None:
    spec = engine.RunSpec(
        initial_user_message="write",
        budgets=engine.RunBudgets(max_cost_usd=1.0),
        context={"kind": "round_template", "brief": {"request": "count to three"}, "models": {"author": "a"}},
    )
    run = engine.create_run(db_session, spec)
    runner.rebuild_session(run, spec, db_session)
    stored = engine.RunSpec.model_validate_json(run.spec_json).budgets
    assert (stored.max_cost_usd, stored.reader_cost_usd) == (1.0, 10.0)
