from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent.models import AgentRun
from strataagent.review import reported
from strataagent.review.diff import ReviewDiff, build_diff
from strataagent.review.tools import make_report_findings
from strataagent.tools import ToolContext
from tests.utils.gitfixtures import make_remote


@pytest.fixture
def diff(tmp_path: Path) -> ReviewDiff:
    r = make_remote(tmp_path)
    return build_diff(checkout(r.url, r.head, r.main_tip, tmp_path / "work"))


def finding(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "path": "src/app.py",
        "line": 4,
        "severity": "major",
        "category": "bug",
        "title": "qty is not validated",
        "body": "item.qty can be None here, which raises TypeError.",
        "evidence": "ReadFile src/app.py 1-20; Grep qty",
    }
    base.update(over)
    return base


def new_run(s: Session, parent: int | None = None) -> AgentRun:
    run = AgentRun(
        template_name="t",
        template_version=1,
        status="running",
        priority="high",
        model="m",
        spec_json="{}",
        state_json="{}",
        parent_run_id=parent,
        resolved_model=None,
        pending_llm_job_id=None,
        pipeline_run_id=None,
        stage_name=None,
    )
    s.add(run)
    s.commit()
    return run


def test_findings_are_recorded_with_refs_and_listed_back(db_session: Session, diff: ReviewDiff) -> None:
    run = new_run(db_session)
    text, refused = reported.report(
        db_session, run.id, diff, {"findings": [finding(), finding(line=4, title="another thing wrong")]}
    )
    assert not refused
    assert "recorded F1" in text
    assert "recorded F2" in text
    assert "Held so far (2)" in text
    text, _ = reported.report(db_session, run.id, diff, {"findings": [finding(title="third problem here")]})
    assert "recorded F3" in text
    assert "F1 src/app.py:4" in text


def test_a_bad_finding_is_refused_alone_and_a_repeat_is_not_recorded(db_session: Session, diff: ReviewDiff) -> None:
    run = new_run(db_session)
    text, refused = reported.report(db_session, run.id, diff, {"findings": [finding(path="other.txt"), finding()]})
    assert not refused
    assert "finding 1 not recorded" in text
    assert "recorded F1" in text
    text, refused = reported.report(db_session, run.id, diff, {"findings": [finding()]})
    assert refused
    assert "repeats an earlier finding" in text
    text, refused = reported.report(db_session, run.id, diff, {"findings": [{"path": "x"}]})
    assert refused
    assert "not recorded" in text


def test_a_call_takes_a_few_findings_and_withdraw_drops_one(db_session: Session, diff: ReviewDiff) -> None:
    run = new_run(db_session)
    many = [finding(title=f"problem number {n}") for n in range(reported.BATCH_MAX + 2)]
    text, _ = reported.report(db_session, run.id, diff, {"findings": many})
    assert f"only the first {reported.BATCH_MAX}" in text
    assert f"Held so far ({reported.BATCH_MAX})" in text
    text, _ = reported.report(db_session, run.id, diff, {"withdraw": ["F1", "F99"]})
    assert "withdrew F1" in text
    assert "cannot withdraw F99" in text
    assert f"Held so far ({reported.BATCH_MAX - 1})" in text
    text, _ = reported.report(db_session, run.id, diff, {"findings": "nope"})
    assert "must be a list" in text


def test_the_cap_holds(db_session: Session, diff: ReviewDiff, monkeypatch: pytest.MonkeyPatch) -> None:
    run = new_run(db_session)
    text, refused = reported.report(
        db_session, run.id, diff, {"findings": [finding(), finding(title="a second problem")]}, max_findings=1
    )
    unlimited, _ = reported.report(
        db_session, new_run(db_session).id, diff, {"findings": [finding(), finding(title="a second problem")]}
    )
    assert "recorded F2" in unlimited  # no cap by default
    assert "withdraw a weaker one" in text
    assert not refused


def test_a_continuing_run_sees_and_numbers_after_the_earlier_ones(db_session: Session, diff: ReviewDiff) -> None:
    first = new_run(db_session)
    reported.report(db_session, first.id, diff, {"findings": [finding()]})
    second = new_run(db_session, parent=first.id)
    text, _ = reported.report(db_session, second.id, diff, {"findings": [finding(title="found after the resume")]})
    assert "recorded F2" in text
    assert "Held so far (2)" in text
    out = reported.collect(
        db_session, second, {"status": "done", "summary": "s", "findings": [finding(title="from complete"), finding()]}
    )
    assert [f["title"] for f in out["findings"]] == ["qty is not validated", "found after the resume", "from complete"]


def test_collect_keeps_findings_of_a_run_that_did_not_finish(db_session: Session, diff: ReviewDiff) -> None:
    run = new_run(db_session)
    assert reported.collect(db_session, run, {"error": "budget_exhausted"}) == {"error": "budget_exhausted"}
    reported.report(db_session, run.id, diff, {"findings": [finding()]})
    out = reported.collect(db_session, run, {"error": "budget_exhausted"})
    assert out["error"] == "budget_exhausted"
    assert len(out["findings"]) == 1


def test_the_tool_answers_through_the_handler(db_session: Session, diff: ReviewDiff) -> None:
    run = new_run(db_session)
    spec = make_report_findings(diff)
    ok = spec.handler(ToolContext(session=db_session, run_id=run.id), {"findings": [finding()]})
    assert not ok.is_error
    assert "recorded F1" in ok.text
    bad = spec.handler(ToolContext(session=db_session, run_id=run.id), {"findings": [finding(path="other.txt")]})
    assert bad.is_error


def test_compaction_stubs_old_long_results_and_keeps_recent_ones(db_session: Session, tmp_path: Path) -> None:
    from strataagent import engine

    def turn(i: int) -> list[dict[str, Any]]:
        return [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"c{i}",
                        "type": "function",
                        "function": {"name": "ReadFile", "arguments": f'{{"path": "f{i}.py"}}'},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": f"c{i}", "content": "line\n" * 600},
        ]

    messages: list[dict[str, Any]] = [{"role": "user", "content": "review"}] + [m for i in range(6) for m in turn(i)]
    run = new_run(db_session)
    policy = engine.Compaction(trigger_chars=1000, keep_turns=2, min_chars=200)
    assert (
        engine.compact_history(
            db_session, run.id, messages, engine.Compaction(trigger_chars=10**7), artifact_root=tmp_path
        )
        == 0
    )
    assert engine.compact_history(db_session, run.id, messages, policy, artifact_root=tmp_path) == 4
    tools = [m["content"] for m in messages if m["role"] == "tool"]
    assert tools[0].startswith("[Compacted result of ReadFile(")
    assert "artifact://" in tools[0]
    assert "f0.py" in tools[0]
    assert tools[-1] == "line\n" * 600
    assert tools[-2] == "line\n" * 600
    assert engine.compact_history(db_session, run.id, messages, policy, artifact_root=tmp_path) == 0  # idempotent
    few = [{"role": "user", "content": "x" * 5000}, *turn(0)]
    assert engine.compact_history(db_session, run.id, few, policy, artifact_root=tmp_path) == 0  # fewer turns than kept


def test_compaction_setting_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    from strataagent import settings

    assert settings._compaction("OFF") == "off"
    assert settings._compaction("120000:4") == "120000:4"
    assert settings._compaction("context:200000") == "480000:4"  # 60 % of 200k tokens, four characters a token
    for bad_context in ("context:x", "context:500"):
        with pytest.raises(ValueError, match="review_compaction"):
            settings._compaction(bad_context)
    for bad in ("12", "a:b", "10:1", "5000:0"):
        with pytest.raises(ValueError, match="review_compaction"):
            settings._compaction(bad)


def test_a_carried_on_run_sees_the_findings_reported_before_it(db_session: Session) -> None:
    from strataagent import engine
    from strataagent.review import reported

    first = engine.create_run(db_session, engine.RunSpec(template_name="t"), commit=False)
    reported._add(
        db_session, first.id, reported.FINDING, {"ref": "F1", "finding": {"path": "a.py", "line": 1, "title": "x"}}
    )
    db_session.commit()
    second = engine.continue_run(db_session, first)  # no parent_run_id: the link is `continued_from` in its state
    assert second.parent_run_id is None
    assert reported._chain(db_session, second.id) == [first.id, second.id]
    assert list(reported.recorded(db_session, second.id)) == ["F1"]
    assert reported._next_ref(db_session, second.id) == 2
