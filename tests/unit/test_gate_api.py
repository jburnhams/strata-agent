"""The one gate resource: both kinds in one list, one reply path, one cancel (`gate_api.py`)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import clarify, engine, gate_api, gates
from strataagent.models import AgentRun, ClarifyGate, ClarifyReply, PipelineRun, VectorCandidate
from strataagent.vectorise import sweep
from tests.unit.test_approve_action import ask_approval
from tests.unit.test_clarify import parked


def edge_gate(db_session: Session, tmp_path: Path) -> str:
    item = sweep.seed_starter_corpus(db_session, root=tmp_path)[0]
    detail = sweep.run_baseline_sweep(db_session, item.id, backends=["vtracer"], root=tmp_path)
    candidate = db_session.get_one(VectorCandidate, detail.candidates[0].id)
    pipeline = gates.start_review(db_session, item.id)
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="Vectorise"), pipeline_run_id=pipeline.id)
    gates.open_review(db_session, pipeline, run.id, candidate)
    db_session.commit()
    return gates.list_for_item(db_session, item.id)[0].gate_ref


def test_an_id_names_its_kind_and_row_and_a_bad_one_is_unknown(db_session: Session):
    assert gate_api.parse_id(gate_api.clarify_id(7)) == ("c", 7)
    assert gate_api.parse_id(gate_api.edge_id(12)) == ("e", 12)
    for bad in ("7", "gate_x0000000001", "gate_c1"):
        with pytest.raises(KeyError):
            gate_api.parse_id(bad)
    with pytest.raises(KeyError):
        gate_api.get(db_session, gate_api.clarify_id(99))
    with pytest.raises(KeyError):
        gate_api.get(db_session, gate_api.edge_id(99))


def test_both_kinds_are_listed_together_newest_first_and_page_by_cursor(db_session: Session, tmp_path: Path):
    parked(db_session, tmp_path)
    edge = edge_gate(db_session, tmp_path)
    ask_approval(db_session, tmp_path)
    everything = gate_api.list_gates(db_session)
    assert {g.kind for g in everything.items} == {"clarify", "approve_action", "edge_approval"}
    stamps = [(g.created_at.replace(tzinfo=None), g.id) for g in everything.items]
    assert stamps == sorted(stamps, reverse=True)
    ids = [g.id for g in everything.items]
    assert edge in ids
    seen: list[str] = []
    cursor = None
    while True:
        page = gate_api.list_gates(db_session, limit=1, cursor=cursor)
        seen += [g.id for g in page.items]
        cursor = page.next
        if cursor is None:
            break
    assert seen == ids
    assert gate_api.list_gates(db_session, state="resolved").items == []


def test_answerable_by_me_is_what_is_open_and_not_expired(db_session: Session, tmp_path: Path):
    run, _ = parked(db_session, tmp_path)
    mine = gate_api.list_gates(db_session, answerable_by="me").items
    assert [g.run_id for g in mine] == [run.id]
    assert gate_api.list_gates(db_session, answerable_by="me", state="resolved").items == []
    with pytest.raises(ValueError, match="only be 'me'"):
        gate_api.list_gates(db_session, answerable_by="someone")
    with pytest.raises(ValueError, match="not a gate state"):
        gate_api.list_gates(db_session, state="done")


def test_a_clarify_gate_is_answered_through_the_one_reply_path(db_session: Session, tmp_path: Path):
    run, _ = parked(db_session, tmp_path)
    [gate] = gate_api.list_gates(db_session).items
    assert gate.question.text == "Which colour?"
    assert [o.id for o in gate.question.options] == ["o1", "o2"]
    assert gate.principal_set == ["principal"]
    assert gate.bound_digest.startswith("sha256:")
    done = gate_api.reply(
        db_session,
        gate.id,
        gate_api.ReplyRequest(option_id="o2", channel_message_ref="msg-9", bound_digest=gate.bound_digest),
    )
    assert done.state == "resolved"
    assert done.resolution is not None
    assert done.resolution.outcome == "resume"
    [reply] = done.replies
    assert (reply.sender, reply.author.id, reply.channel, reply.acted_on) == ("principal", "owner", "ui", True)
    assert db_session.scalars(select(ClarifyReply.in_reply_to)).one() == "msg-9"
    assert db_session.get_one(AgentRun, run.id).status != "waiting_human"


def test_an_approval_must_name_the_digest_and_yes_executes(db_session: Session, tmp_path: Path):
    ask_approval(db_session, tmp_path)
    [gate] = gate_api.list_gates(db_session).items
    assert gate.kind == "approve_action"
    assert gate.question.action is not None
    assert gate.question.action.target == "origin/main"
    with pytest.raises(ValueError, match="names the digest"):
        gate_api.reply(db_session, gate.id, gate_api.ReplyRequest(option_id="approve"))
    with pytest.raises(ValueError, match="no longer open"):
        gate_api.reply(
            db_session, gate.id, gate_api.ReplyRequest(option_id="approve", bound_digest="sha256:" + "0" * 64)
        )
    done = gate_api.reply(
        db_session, gate.id, gate_api.ReplyRequest(option_id="approve", bound_digest=gate.bound_digest)
    )
    assert done.resolution is not None
    assert done.resolution.outcome == "execute"
    assert done.resolution.run_id is not None


def test_a_decline_and_a_note_are_told_apart_in_the_outcome(db_session: Session, tmp_path: Path):
    ask_approval(db_session, tmp_path)
    [gate] = gate_api.list_gates(db_session).items
    declined = gate_api.reply(
        db_session, gate.id, gate_api.ReplyRequest(option_id="decline", bound_digest=gate.bound_digest)
    )
    assert declined.resolution is not None
    assert declined.resolution.outcome == "decline"
    ask_approval(db_session, tmp_path)
    second = next(g for g in gate_api.list_gates(db_session, state="open").items)
    amended = gate_api.reply(
        db_session,
        second.id,
        gate_api.ReplyRequest(option_id="approve", text="only the docs", bound_digest=second.bound_digest),
    )
    assert amended.resolution is not None
    assert amended.resolution.outcome == "amend"


def test_an_edge_approval_is_answered_and_a_bad_answer_refused(db_session: Session, tmp_path: Path):
    edge = edge_gate(db_session, tmp_path)
    gate = gate_api.get(db_session, edge)
    assert (gate.kind, gate.edge_id, gate.run_id is not None) == ("edge_approval", "review", True)
    for bad, why in (
        (gate_api.ReplyRequest(text="yes"), "`approve` or `reject`"),
        (gate_api.ReplyRequest(option_id="maybe", bound_digest=gate.bound_digest), "`approve` or `reject`"),
        (gate_api.ReplyRequest(option_id="approve", text="ok", bound_digest=gate.bound_digest), "nothing else"),
        (gate_api.ReplyRequest(option_id="approve"), "names the digest"),
    ):
        with pytest.raises(ValueError, match=why):
            gate_api.reply(db_session, edge, bad)
    done = gate_api.reply(db_session, edge, gate_api.ReplyRequest(option_id="reject", bound_digest=gate.bound_digest))
    assert done.state == "resolved"
    assert done.resolution is not None
    assert done.resolution.outcome == "decline"
    pipeline = db_session.get_one(PipelineRun, done.pipeline_run_id or 0)
    assert pipeline.status == "blocked"


def test_cancelling_a_question_fails_its_run_and_repeating_it_is_harmless(db_session: Session, tmp_path: Path):
    run, _ = parked(db_session, tmp_path)
    [gate] = gate_api.list_gates(db_session).items
    cancelled = gate_api.cancel(db_session, gate.id)
    assert cancelled.state == "cancelled"
    assert db_session.get_one(AgentRun, run.id, populate_existing=True).status == "failed"
    assert gate_api.cancel(db_session, gate.id).state == "cancelled"
    assert gate_api.list_gates(db_session, answerable_by="me").items == []
    assert clarify.record(db_session, db_session.get_one(ClarifyGate, 1)).state == "cancelled"


def test_an_answered_question_cannot_be_cancelled(db_session: Session, tmp_path: Path):
    parked(db_session, tmp_path)
    [gate] = gate_api.list_gates(db_session).items
    gate_api.reply(db_session, gate.id, gate_api.ReplyRequest(option_id="o1", bound_digest=gate.bound_digest))
    with pytest.raises(ValueError, match="already resolved"):
        gate_api.cancel(db_session, gate.id)


def test_cancelling_an_edge_approval_blocks_its_pipeline(db_session: Session, tmp_path: Path):
    edge = edge_gate(db_session, tmp_path)
    cancelled = gate_api.cancel(db_session, edge)
    assert cancelled.state == "cancelled"
    assert db_session.get_one(PipelineRun, cancelled.pipeline_run_id or 0).status == "blocked"
    assert gate_api.cancel(db_session, edge).state == "cancelled"
    done = gate_api.reply  # a cancelled approval no longer takes an answer
    with pytest.raises(ValueError, match="no longer open"):
        done(db_session, edge, gate_api.ReplyRequest(option_id="approve", bound_digest=cancelled.bound_digest))
    resolved = edge_gate_resolved(db_session, tmp_path)
    with pytest.raises(ValueError, match="already resolved"):
        gate_api.cancel(db_session, resolved)


def edge_gate_resolved(db_session: Session, tmp_path: Path) -> str:
    item = sweep.seed_starter_corpus(db_session, root=tmp_path)[1]
    detail = sweep.run_baseline_sweep(db_session, item.id, backends=["vtracer"], root=tmp_path)
    candidate = db_session.get_one(VectorCandidate, detail.candidates[0].id)
    pipeline = gates.start_review(db_session, item.id)
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="Vectorise"), pipeline_run_id=pipeline.id)
    gates.open_review(db_session, pipeline, run.id, candidate)
    db_session.commit()
    ref = gates.list_for_item(db_session, item.id)[0].gate_ref
    gate_api.reply(
        db_session,
        ref,
        gate_api.ReplyRequest(option_id="approve", bound_digest=gate_api.get(db_session, ref).bound_digest),
    )
    return ref


def test_the_routes_answer_over_http_with_the_schemas_field_names(client: TestClient, tmp_path: Path):
    from strataagent import db

    with db.session() as s:
        parked(s, tmp_path)
    listed = client.get("/api/gates", params={"answerable_by": "me"}).json()
    [gate] = listed["items"]
    assert client.get(f"/api/gates/{gate['id']}").json()["id"] == gate["id"]
    assert client.get("/api/gates/gate_c0000000999").status_code == 404
    assert client.get("/api/gates", params={"answerable_by": "x"}).status_code == 400
    bare = client.post(f"/api/gates/{gate['id']}/replies", json={"option_id": "o1"})
    assert bare.status_code == 400
    answered = client.post(
        f"/api/gates/{gate['id']}/replies", json={"option_id": "o1", "bound_digest": gate["bound_digest"]}
    ).json()
    assert answered["replies"][0]["from"] == "principal"
    assert client.post(f"/api/gates/{gate['id']}:cancel").status_code == 400


def test_a_cursor_holds_after_the_gate_it_names_is_deleted(db_session: Session, tmp_path: Path):
    for _ in range(3):
        parked(db_session, tmp_path)
    first = gate_api.list_gates(db_session, limit=1)
    assert first.next is not None
    gone = db_session.get_one(ClarifyGate, gate_api.parse_id(first.items[0].id)[1])
    db_session.get_one(AgentRun, gone.run_id).status = "failed"
    db_session.delete(gone)
    db_session.commit()
    rest = gate_api.list_gates(db_session, cursor=first.next)
    assert len(rest.items) == 2
    assert gone.id not in {gate_api.parse_id(g.id)[1] for g in rest.items}
    with pytest.raises(ValueError, match="not a cursor"):
        gate_api.list_gates(db_session, cursor="nonsense")


def test_gates_asked_at_the_same_instant_page_without_a_repeat_or_a_gap(db_session: Session, tmp_path: Path):
    import datetime as dt

    parked(db_session, tmp_path)
    edge = edge_gate(db_session, tmp_path)
    parked(db_session, tmp_path)
    at = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
    for g in db_session.scalars(select(ClarifyGate)):
        g.created = at
    for g in db_session.scalars(select(gates_model())):
        g.opened = at
    db_session.commit()
    ids = [g.id for g in gate_api.list_gates(db_session).items]
    assert ids == sorted(ids, reverse=True)
    assert edge in ids
    seen: list[str] = []
    cursor = None
    while True:
        page = gate_api.list_gates(db_session, limit=1, cursor=cursor)
        seen += [g.id for g in page.items]
        cursor = page.next
        if cursor is None:
            break
    assert seen == ids


def gates_model():
    from strataagent.models import Gate

    return Gate


def test_an_edge_decision_is_a_reply_with_who_and_when(db_session: Session, tmp_path: Path):
    edge = edge_gate(db_session, tmp_path)
    assert gate_api.get(db_session, edge).replies == []
    gate = gate_api.get(db_session, edge)
    done = gate_api.reply(db_session, edge, gate_api.ReplyRequest(option_id="approve", bound_digest=gate.bound_digest))
    [reply] = done.replies
    assert (reply.author.id, reply.option_id, reply.acted_on) == ("owner", "approve", True)
    assert done.resolution is not None
    assert done.resolution.reply_id == reply.id
    cancelled = gate_api.cancel(db_session, edge_gate_two(db_session, tmp_path))
    assert cancelled.replies == []


def edge_gate_two(db_session: Session, tmp_path: Path) -> str:
    item = sweep.seed_starter_corpus(db_session, root=tmp_path)[2]
    detail = sweep.run_baseline_sweep(db_session, item.id, backends=["vtracer"], root=tmp_path)
    candidate = db_session.get_one(VectorCandidate, detail.candidates[0].id)
    pipeline = gates.start_review(db_session, item.id)
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="Vectorise"), pipeline_run_id=pipeline.id)
    gates.open_review(db_session, pipeline, run.id, candidate)
    db_session.commit()
    return gates.list_for_item(db_session, item.id)[0].gate_ref


def test_a_referenced_channel_message_does_not_collide_with_the_polled_comment(db_session: Session, tmp_path: Path):
    from strataagent.models import ClarifyReply as Row

    run, _ = parked(db_session, tmp_path)
    [gate] = gate_api.list_gates(db_session).items
    n = gate_api.parse_id(gate.id)[1]
    import datetime as dt

    db_session.add(
        Row(
            gate_id=n,
            ref="c-77",
            author="bob",
            sender="participant",
            text="blue",
            match="none",
            created=dt.datetime.now(dt.UTC),
            channel="github_pr",
        )
    )
    db_session.commit()
    done = gate_api.reply(
        db_session,
        gate.id,
        gate_api.ReplyRequest(option_id="o1", channel_message_ref="c-77", bound_digest=gate.bound_digest),
    )
    assert done.state == "resolved"
    assert {r.channel for r in done.replies} == {"github_pr", "ui"}
    assert db_session.scalars(select(Row.in_reply_to).where(Row.channel == "ui")).one() == "c-77"
    assert run.id


def test_a_gate_past_its_time_is_expired_not_cancelled(db_session: Session, tmp_path: Path):
    import datetime as dt

    run, _ = parked(db_session, tmp_path)
    [gate] = gate_api.list_gates(db_session).items
    db_session.get_one(ClarifyGate, 1).expires = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)
    db_session.commit()
    with pytest.raises(ValueError, match="already expired"):
        gate_api.cancel(db_session, gate.id)
    assert db_session.get_one(AgentRun, run.id, populate_existing=True).status == "blocked"
    edge = edge_gate(db_session, tmp_path)
    db_session.get_one(gates_model(), 1).expires = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)
    db_session.commit()
    with pytest.raises(ValueError, match="already expired"):
        gate_api.cancel(db_session, edge)


def test_an_approval_stays_an_execute_after_its_run_is_deleted(db_session: Session, tmp_path: Path):
    ask_approval(db_session, tmp_path)
    [gate] = gate_api.list_gates(db_session).items
    done = gate_api.reply(
        db_session, gate.id, gate_api.ReplyRequest(option_id="approve", bound_digest=gate.bound_digest)
    )
    assert done.resolution is not None
    execute_id = done.resolution.run_id
    from strataagent import store

    store.delete_run(db_session, execute_id or 0)
    again = gate_api.get(db_session, gate.id)
    assert again.resolution is not None
    assert (again.resolution.outcome, again.resolution.run_id) == ("execute", None)


def test_a_clarify_reply_without_the_digest_is_refused_and_a_stale_one_too(db_session: Session, tmp_path: Path):
    parked(db_session, tmp_path)
    [gate] = gate_api.list_gates(db_session).items
    with pytest.raises(ValueError, match="names the digest"):
        gate_api.reply(db_session, gate.id, gate_api.ReplyRequest(option_id="o1"))
    with pytest.raises(ValueError, match="no longer open"):
        gate_api.reply(db_session, gate.id, gate_api.ReplyRequest(option_id="o1", bound_digest="sha256:" + "0" * 64))
    assert gate_api.get(db_session, gate.id).state == "open"
