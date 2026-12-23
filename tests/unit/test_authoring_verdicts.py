"""A person's verdict on authored work: what is kept, what it chooses, and what is refused."""

import json
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.authoring import candidates, saved, verdicts
from strataagent.models import AuthoringCandidate, AuthoringChoice, AuthoringRun, AuthoringVerdict


def make_run(s: Session, *, passed: bool = True, choice: bool = True, artifact: Any = None) -> AuthoringRun:
    run = AuthoringRun(
        kind="lesson", brief_sha256="0" * 64, brief_json="{}", models_json="{}", judgement_mode="gate", status="done"
    )
    s.add(run)
    s.flush()
    cands = [
        AuthoringCandidate(
            authoring_run_id=run.id,
            version=v,
            parent_version=None,
            artifact_sha256=str(v),
            artifact_json=json.dumps(artifact or {"text": f"line one\nversion {v}\n"}),
        )
        for v in (1, 2)
    ]
    s.add_all(cands)
    s.flush()
    if passed:
        run.passed_candidate_id = cands[1].id
    if choice:
        s.add(
            AuthoringChoice(
                authoring_run_id=run.id, proposed_candidate_id=run.passed_candidate_id, adoption="draft saved"
            )
        )
    s.commit()
    return run


def say(s: Session, run: AuthoringRun, verdict: str, **kw: Any) -> verdicts.VerdictOut:
    body = verdicts.VerdictIn.model_validate({"verdict": verdict, **kw})
    return verdicts.record(s, run.id, body, version=body.version, source=body.source)


def test_the_newest_verdict_stands_and_decides_what_was_chosen(db_session: Session) -> None:
    run = make_run(db_session)
    assert saved.list_runs(db_session)[0].verdict is None
    first = say(db_session, run, "approved", source="flashtap")
    assert (first.version, first.reason, first.source) == (2, "", "flashtap")  # the version that passed
    doc = saved.get_run(db_session, run.id)
    assert (doc.chosen_version, doc.adoption) == (2, "draft saved")  # what adopting it did is left as it was
    say(db_session, run, "rejected", reason="incorrect", note="  Penguins do not fly. ")
    doc = saved.get_run(db_session, run.id)
    assert (doc.verdict, doc.verdict_reason, doc.chosen_version) == ("rejected", "incorrect", None)
    assert [(v.verdict, v.note) for v in doc.verdicts] == [("rejected", "Penguins do not fly."), ("approved", "")]
    row = saved.list_runs(db_session)[0]
    assert (row.verdict, row.verdict_reason) == ("rejected", "incorrect")


def test_a_retry_adds_nothing(db_session: Session) -> None:
    run = make_run(db_session)
    a = say(db_session, run, "edited", reason="unclear", final_text="x")
    b = say(db_session, run, "edited", reason="unclear", final_text="x")
    assert a.id == b.id
    assert len(list(db_session.scalars(select(AuthoringVerdict)))) == 1


def test_a_late_retry_does_not_overrule_what_was_said_since(db_session: Session) -> None:
    run = make_run(db_session)
    first = say(db_session, run, "approved", request_id="one")
    say(db_session, run, "rejected", reason="incorrect", request_id="two")
    assert say(db_session, run, "approved", request_id="one").id == first.id  # its answer was lost the first time
    doc = saved.get_run(db_session, run.id)
    assert (doc.verdict, doc.chosen_version, len(doc.verdicts)) == ("rejected", None, 2)
    with pytest.raises(ValueError, match="already used"):
        say(db_session, run, "edited", reason="unclear", request_id="one")
    say(db_session, run, "approved", request_id="three")  # a mind really changed back
    assert saved.get_run(db_session, run.id).verdict == "approved"


def test_an_edit_keeps_what_it_became_and_shows_the_change(db_session: Session) -> None:
    run = make_run(db_session, choice=False)  # a run saved before choices were
    say(db_session, run, "edited", version=1, reason="unclear", final_text="line one\nversion one\n")
    doc = saved.get_run(db_session, run.id)
    assert (doc.proposed_version, doc.chosen_version) == (2, 1)
    assert "-version 1\n+version one" in doc.verdicts[0].diff
    assert "final_text" not in doc.verdicts[0].model_dump()


def test_the_same_json_laid_out_another_way_is_not_an_edit() -> None:
    artifact = json.dumps({"a": 1, "b": [2]})
    assert candidates.edit_diff(artifact, '{"b": [2],\n "a": 1}') == ""
    assert '+ "a": 3' in candidates.edit_diff(artifact, '{"b": [2], "a": 3}')


def test_an_edited_last_line_without_a_newline_stays_two_lines() -> None:
    diff = candidates.edit_diff(json.dumps({"text": "a\nold"}), "a\nnew")
    assert diff.splitlines()[-2:] == ["-old", "+new"]


def test_what_cannot_be_judged_is_refused(db_session: Session) -> None:
    run = make_run(db_session, passed=False)
    with pytest.raises(ValueError, match="name the version"):
        say(db_session, run, "approved")
    with pytest.raises(KeyError, match="no version 7"):
        say(db_session, run, "approved", version=7)
    with pytest.raises(ValueError, match="needs a reason"):
        say(db_session, run, "edited")
    with pytest.raises(KeyError, match="No AuthoringRun 999"):
        verdicts.record(db_session, 999, verdicts.VerdictBody(verdict="approved"), version=None, source="app")


def test_the_route_records_and_says_what_is_missing(client: Any) -> None:
    assert client.post("/api/authoring/99999/verdicts", json={"verdict": "approved"}).status_code == 404
    refused = client.post("/api/authoring/1/verdicts", json={"verdict": "rejected"})
    assert (refused.status_code, "needs a reason" in refused.text) == (422, True)
    # only Etch's own route, behind its token, may say a verdict came from Etch
    assert client.post("/api/authoring/1/verdicts", json={"verdict": "approved", "source": "etch"}).status_code == 422
