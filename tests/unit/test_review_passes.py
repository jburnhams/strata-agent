"""More than one pass over a pull request (review/passes.py, `ReviewRuntime.passes`)."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import engine, llm, settings
from strataagent.models import PipelineRun
from strataagent.review import bench, passes, pipeline
from tests.unit.test_engine import FakeLlm
from tests.unit.test_review_bench import env_for
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import FINDING


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return make_remote(tmp_path)


def done(findings: list[dict[str, Any]], summary: str = "Reviewed.") -> llm.LlmResponse:
    return llm.LlmResponse(
        tool_calls=[
            llm.LlmToolCall(
                id=f"c-{len(findings)}-{summary}",
                name="Complete",
                arguments={"status": "done", "summary": summary, "findings": findings},
            )
        ]
    )


def at(
    line: int, title: str = "average divides by zero for an empty list", path: str = "src/app.py", **over: Any
) -> dict[str, Any]:
    return {**FINDING, "line": line, "title": title, "path": path, **over}


def run(remote: Remote, tmp_path: Path, db: Session, fake: FakeLlm, n: int) -> dict[str, Any]:
    return bench.run_bench_task(
        db, env=env_for(remote, tmp_path), model="test-model", llm_client=fake, workdir=tmp_path / "work", passes=n
    )


def first_message(req: llm.LlmRequest) -> str:
    content = req.messages[0]["content"]
    return content if isinstance(content, str) else json.dumps(content)


def test_one_pass_is_the_product_unchanged(remote: Remote, tmp_path: Path, db_session: Session) -> None:
    fake = FakeLlm([done([at(13)])])
    out = run(remote, tmp_path, db_session, fake, 1)
    assert len(fake.requests) == 1
    assert len(out["findings"]) == 1
    assert "candidates" not in out  # nothing is pooled


def test_two_passes_are_independent_and_a_point_found_twice_is_kept_once(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm(
        [done([at(13)]), done([at(12, "same point, other words"), at(1, "a different point", "tests/test_app.py")])]
    )
    out = run(remote, tmp_path, db_session, fake, 2)
    assert len(out["findings"]) == 2
    assert [c["stage"] for c in out["candidates"]] == [
        "review",
        "pass2",
        "pass2",
    ]  # every candidate kept, with its pass
    assert out["pool"]["merged_away"] == 1
    assert out["pool"]["stages"] == {"review": 1, "pass2": 2}
    # The second pass is a copy of the first: the same opening message and prompt, not a look at the first pass's findings.
    assert first_message(fake.requests[0]) == first_message(fake.requests[1])
    assert fake.requests[0].system == fake.requests[1].system
    assert out["usage"]["turns"] == 2


def test_a_point_two_passes_agree_on_comes_before_one_only_a_pass_saw(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm(
        [
            done([at(1, "only the first saw this", "tests/test_app.py", severity="major"), at(13, "both saw this")]),
            done([at(13, "both saw this, said differently")]),
        ]
    )
    out = run(remote, tmp_path, db_session, fake, 2)
    assert [f["message"].split(".")[0] for f in out["findings"]] == ["both saw this", "only the first saw this"]


def test_a_pass_that_fails_does_not_lose_the_first_pass(remote: Remote, tmp_path: Path, db_session: Session) -> None:
    blocked = llm.LlmResponse(
        tool_calls=[
            llm.LlmToolCall(
                id="b", name="Complete", arguments={"status": "blocked", "summary": "cannot tell", "findings": []}
            )
        ]
    )
    fake = FakeLlm([done([at(13)]), blocked])
    out = run(remote, tmp_path, db_session, fake, 2)
    assert len(out["findings"]) == 1
    assert out["pool"]["stages"] == {"review": 1}  # one pass finished: its review stands as it was


def test_a_third_pass_runs_when_asked(remote: Remote, tmp_path: Path, db_session: Session) -> None:
    fake = FakeLlm([done([at(13)]), done([at(13)]), done([at(1, "third", "tests/test_app.py")])])
    out = run(remote, tmp_path, db_session, fake, 3)
    assert len(fake.requests) == 3
    assert [c["stage"] for c in out["candidates"]] == ["review", "pass2", "pass3"]
    assert len(out["findings"]) == 2


def group_run(
    remote: Remote, tmp_path: Path, db: Session, fake: FakeLlm, n: int, model: str = "small"
) -> dict[str, Any]:
    return bench.run_bench_task(
        db, env=env_for(remote, tmp_path), model=model, llm_client=fake, workdir=tmp_path / "work", passes=n
    )


def served(model: str, line: int = 13) -> llm.LlmResponse:
    return done([at(line)]).model_copy(update={"served_by": model})


def test_each_later_pass_prefers_a_model_of_the_group_no_earlier_pass_ran_on(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    thinking = llm.LlmResponse(text="thinking", served_by="b")
    fake = FakeLlm([served("a"), thinking, served("b"), served("c")])
    group_run(remote, tmp_path, db_session, fake, 3)
    # the second pass stays on the model that answered it, and the third avoids both
    assert [r.model for r in fake.requests] == ["small", "small:-a", "small:b", "small:-a,b"]
    data = json.loads(db_session.scalars(select(PipelineRun)).one().state_json)["data"]
    assert (data["pass2"]["served_by"], data["pass2"]["avoid"]) == ("b", ["a"])


def test_a_group_with_one_usable_model_still_gets_its_second_pass(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm([served("a"), served("a")])
    out = group_run(remote, tmp_path, db_session, fake, 2)
    assert [c["stage"] for c in out["candidates"]] == ["review", "pass2"]


def test_a_named_model_reviews_every_pass(remote: Remote, tmp_path: Path, db_session: Session) -> None:
    fake = FakeLlm(
        [done([at(13)]), done([at(13)])]
    )  # an answer to a named model says no group, so `served_by` is empty
    group_run(remote, tmp_path, db_session, fake, 2, model="test-model")
    assert [r.model for r in fake.requests] == ["test-model", "test-model"]


def test_a_second_pass_carried_on_after_a_failure_still_avoids_the_first_passs_model(db_session: Session) -> None:
    run_ = engine.create_run(db_session, engine.RunSpec(model="small", initial_user_message="go", system_prompt="s"))
    run_.state_json = json.dumps({**json.loads(run_.state_json), "avoid": ["a"]})
    assert json.loads(engine.continue_run(db_session, run_).state_json)["avoid"] == ["a"]


def cand(i: int, stage: str, line: int, **over: Any) -> dict[str, Any]:
    return {"id": i, "stage": stage, "rank": 0, "finding": at(line, f"t{i}", **over)}


def test_pooling_keeps_the_strongest_wording_and_does_not_pool_what_the_post_stage_holds() -> None:
    cands = [
        cand(0, "review", 10, severity="minor", confidence="medium"),
        cand(1, "pass2", 12, severity="major", confidence="high"),  # same point, stronger
        cand(2, "review", 40, confidence="low"),  # held by the post stage: not pooled
        cand(3, "pass2", 80, confidence="low", severity="blocker"),  # a blocker is posted whatever its confidence
    ]
    kept, info = passes.pool(cands)
    assert [f["title"] for f in kept] == ["t1", "t3"]
    assert info == {"candidates": 4, "held": 1, "merged_away": 1}


def test_the_pass_stages_skip_a_follow_up_review_and_a_first_pass_that_did_not_finish() -> None:
    assert pipeline._first_pass_done({"review": {"status": "done"}}) is None  # pyright: ignore[reportPrivateUsage]
    skipped = {"status": "skipped"}
    assert pipeline._first_pass_done({"review": {"status": "blocked"}}) == skipped  # pyright: ignore[reportPrivateUsage]
    assert pipeline._first_pass_done({"review": {"status": "done"}, "followup": {"x": 1}}) == skipped  # pyright: ignore[reportPrivateUsage]


def test_the_passes_setting_is_one_to_three() -> None:
    assert settings._passes(" 2 ") == "2"  # pyright: ignore[reportPrivateUsage]
    for bad in ("0", "4", "two"):
        with pytest.raises(ValueError, match="review_passes is 1, 2 or 3"):
            settings._passes(bad)  # pyright: ignore[reportPrivateUsage]


def test_when_only_the_first_pass_finishes_its_candidates_are_still_recorded(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    blocked = llm.LlmResponse(
        tool_calls=[
            llm.LlmToolCall(id="b", name="Complete", arguments={"status": "blocked", "summary": "x", "findings": []})
        ]
    )
    held = at(1, "held back", "tests/test_app.py", confidence="low")
    fake = FakeLlm([done([at(13), held]), blocked])
    out = run(remote, tmp_path, db_session, fake, 2)
    assert len(out["findings"]) == 1
    assert [c["finding"]["title"] for c in out["candidates"]][
        1
    ] == "held back"  # the held finding is kept for a re-pool
    assert out["pool"]["stages"] == {"review": 2}


def test_a_failed_second_pass_and_a_good_third_pool_the_first_and_third(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    blocked = llm.LlmResponse(
        tool_calls=[
            llm.LlmToolCall(id="b", name="Complete", arguments={"status": "blocked", "summary": "x", "findings": []})
        ]
    )
    fake = FakeLlm([done([at(13)]), blocked, done([at(1, "third pass point", "tests/test_app.py")])])
    out = run(remote, tmp_path, db_session, fake, 3)
    assert len(out["findings"]) == 2
    assert out["pool"]["stages"] == {"review": 1, "pass3": 1}


def test_passes_outside_one_to_three_are_refused(remote: Remote, tmp_path: Path, db_session: Session) -> None:
    for n in (0, 4):
        with pytest.raises(ValueError, match="passes is 1 to 3"):
            run(remote, tmp_path, db_session, FakeLlm([]), n)
