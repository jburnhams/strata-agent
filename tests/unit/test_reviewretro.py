"""Which finished PR reviews get a retrospective (`reviewretro.py`): the picks, the daily allowance, and the worker step."""

import datetime
import json
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent import engine, llm, retrospective, reviewretro, settings, worker
from strataagent.models import AgentRun, ProblemReport, RunEvent

NOW = datetime.datetime.now(datetime.UTC)


def _review(
    s: Session, status: str = "done", *, errors: tuple[str, ...] = (), template: str = reviewretro.TEMPLATE
) -> int:
    run = engine.create_run(
        s, engine.RunSpec(template_name=template, model="m", system_prompt="s", initial_user_message="u")
    )
    run.status = status
    for i, text in enumerate(errors):
        payload = {"name": "ReadFile", "text": text, "is_error": True}
        s.add(RunEvent(run_id=run.id, seq=i, kind="tool_result", payload_json=json.dumps(payload), created=NOW))
    s.commit()
    return run.id


class Reader:
    """A scripted model that finds one thing in whatever record it is given."""

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.calls += 1
        finding = {
            "subject_kind": "tool",
            "subject_name": "ReadFile",
            "priority": "impairment",
            "problem": "line ranges in list form are refused",
            "expected": "accept them",
        }
        return llm.LlmResponse(text=json.dumps({"findings": [finding]}))

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise AssertionError("no batch here")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return None


def test_two_runs_that_hit_the_same_refusal_have_the_same_signature() -> None:
    a = reviewretro.signature("ReadFile", "Error: lines '[340, 380]' is not a range 12")
    b = reviewretro.signature("ReadFile", "Error: lines '[1, 30]' is not a range 99")
    assert a == b
    assert a != reviewretro.signature("Grep", "Error: lines '[1, 30]' is not a range 99")


def test_failed_reviews_come_first_then_new_errors_then_the_random_share(db_session: Session) -> None:
    failed = _review(db_session, "failed")
    new = _review(db_session, errors=("Error: bad lines '[1, 2]'",))
    clean = _review(db_session)
    other_template = _review(db_session, "failed", template="diagram.draw-svg")
    picked = reviewretro.pick(db_session, per_day=10, random_percent=0)
    assert [i for i, _ in picked] == [failed, new]
    assert picked[0][1] == "ended failed"
    assert picked[1][1].startswith("new error: ReadFile:")
    everyone = reviewretro.pick(db_session, per_day=10, random_percent=100)
    assert [i for i, _ in everyone] == [failed, new, clean]  # the random share takes the rest, never another template
    assert other_template not in {i for i, _ in everyone}


def test_an_error_an_analysed_review_already_showed_is_not_new_and_a_pass_picks_one_run_per_new_error(
    db_session: Session,
) -> None:
    seen = _review(db_session, errors=("Error: bad lines '[1, 2]'",))
    retrospective.analyse(db_session, seen, client=Reader(), model="m")
    same = _review(db_session, errors=("Error: bad lines '[8, 9]'",))
    twin_a = _review(db_session, errors=("Error: another refusal 7",))
    twin_b = _review(db_session, errors=("Error: another refusal 8",))
    picked = [i for i, _ in reviewretro.pick(db_session, per_day=10, random_percent=0)]
    assert same not in picked
    assert len({twin_a, twin_b} & set(picked)) == 1


def test_the_daily_allowance_counts_the_analyses_already_made(db_session: Session) -> None:
    ids = [_review(db_session, "failed") for _ in range(4)]
    assert len(reviewretro.pick(db_session, per_day=3, random_percent=0)) == 3
    retrospective.analyse(db_session, ids[3], client=Reader(), model="m")
    assert len(reviewretro.pick(db_session, per_day=3, random_percent=0)) == 2
    assert reviewretro.pick(db_session, per_day=1, random_percent=0) == []
    # an analysed review is not picked again, and an old one is not picked at all
    assert ids[3] not in [i for i, _ in reviewretro.pick(db_session, per_day=10, random_percent=0)]
    old = db_session.get_one(AgentRun, ids[0])
    old.created = NOW - datetime.timedelta(days=reviewretro.RECENT_DAYS + 1)
    db_session.commit()
    assert ids[0] not in [i for i, _ in reviewretro.pick(db_session, per_day=10, random_percent=0)]


def test_the_random_share_is_a_stable_part_of_the_runs() -> None:
    chosen = [reviewretro.randomly(i, 10) for i in range(1, 1000)]
    assert 40 < sum(chosen) < 180
    assert chosen == [reviewretro.randomly(i, 10) for i in range(1, 1000)]
    assert not any(reviewretro.randomly(i, 0) for i in range(100))
    assert all(reviewretro.randomly(i, 100) for i in range(100))


def test_the_worker_step_analyses_what_is_picked_and_the_reports_are_the_reviews(db_session: Session) -> None:
    failed = _review(db_session, "failed")
    reader = Reader()
    step = reviewretro.AutoRetrospect()
    assert step(db_session, reader) == [failed]
    assert reader.calls == 1
    report = db_session.query(ProblemReport).filter(ProblemReport.run_id == failed).one()
    assert report.template_name == reviewretro.TEMPLATE
    assert step(db_session, reader) == []  # looked at a moment ago: not again for a few minutes


def test_the_worker_step_is_off_without_the_setting_or_a_client_and_waits_after_a_failure(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _review(db_session, "failed")
    _review(db_session, "failed")  # the first is spent by the failed analysis below: it was started
    assert reviewretro.AutoRetrospect()(db_session, None) == []
    monkeypatch.setattr(settings, "review_retrospect", lambda: False)
    assert reviewretro.AutoRetrospect()(db_session, Reader()) == []
    monkeypatch.setattr(settings, "review_retrospect", lambda: True)

    class Down(Reader):
        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            raise RuntimeError("the models service is down")

    clock = [0.0]
    step = reviewretro.AutoRetrospect(clock=lambda: clock[0], backoff_s=600)
    assert step(db_session, Down()) == []
    assert step.next_at == 600.0
    clock[0] = 300.0
    reader = Reader()
    assert step(db_session, reader) == []  # still waiting
    assert reader.calls == 0
    clock[0] = 601.0
    assert len(step(db_session, reader)) == 1


def test_a_thread_of_its_own_does_the_work_when_the_worker_has_a_session_factory(db_session: Session) -> None:
    from contextlib import contextmanager

    failed = _review(db_session, "failed")

    @contextmanager
    def same_session():
        yield db_session

    reader = Reader()
    step = reviewretro.AutoRetrospect(session_factory=same_session)
    assert step(db_session, reader) == []  # returns at once
    assert step.thread is not None
    step.thread.join(timeout=20)
    assert reader.calls == 1
    assert retrospective.analysed(db_session, failed)


def test_the_worker_pass_runs_the_step(db_session: Session) -> None:
    seen: list[Any] = []
    worker.tick(db_session, llm_client=Reader(), review_retrospect=lambda s, c: seen.append(c))
    assert len(seen) == 1


def test_the_settings_are_whole_numbers_and_a_percent() -> None:
    assert settings.review_retrospect_per_day() == 30
    assert settings.review_retrospect_random() == 3
    assert settings.review_retrospect_model().startswith("free:")
    for name, bad in (
        ("review_retrospect_per_day", "-1"),
        ("review_retrospect_random", "101"),
        ("review_retrospect_random", "x"),
    ):
        with pytest.raises(ValueError, match=r"whole number|percent"):
            settings.SETTINGS.save({name: bad})


def test_a_manual_retrospective_of_another_kind_of_run_does_not_use_up_the_reviews_allowance(
    db_session: Session,
) -> None:
    other = _review(db_session, "failed", template="diagram.draw-svg")
    retrospective.analyse(db_session, other, client=Reader(), model="m")
    _review(db_session, "failed")
    assert len(reviewretro.pick(db_session, per_day=1, random_percent=0)) == 1


def test_an_analysis_spec_is_read_once_however_many_passes_look(db_session: Session) -> None:
    done = _review(db_session, "failed")
    retrospective.analyse(db_session, done, client=Reader(), model="m")
    _review(db_session, "failed")
    known: dict[int, int | None] = {}
    first = reviewretro.pick(db_session, per_day=10, random_percent=0, known=known)
    assert list(known.values()) == [done]
    known[next(iter(known))] = done  # what a later pass finds already parsed
    assert reviewretro.pick(db_session, per_day=10, random_percent=0, known=known) == first


def test_a_finding_without_expected_is_kept_and_one_without_a_problem_is_not() -> None:
    answer = '{"findings": [{"problem": "Grep refused a list"}, {"body": "a bug in the code", "expected": "fix it"}]}'
    found = retrospective._parse(answer)
    assert [f.problem for f in found] == ["Grep refused a list"]
    assert found[0].expected == ""
