"""The review hypotheses' arms (`review/arms.py`): each one's stages, tools and briefs, run through the production pipeline with a scripted model."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.review import bench, pipeline
from strataagent.review.arms import ARMS, DEFAULT, named
from tests.unit.test_engine import FakeLlm
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import FINDING, REPO

from .test_review_bench import env_for


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return make_remote(tmp_path)


def call(tool: str, **args: Any) -> llm.LlmToolCall:
    return llm.LlmToolCall(id=f"c-{tool}-{len(str(args))}", name=tool, arguments=args)


def done(findings: list[dict[str, Any]], summary: str = "Reviewed.") -> llm.LlmResponse:
    return llm.LlmResponse(tool_calls=[call("Complete", status="done", summary=summary, findings=findings)])


def reads(*paths: str) -> llm.LlmResponse:
    return llm.LlmResponse(tool_calls=[call("ReadFile", path=p) for p in paths])


def at(line: int, title: str = "average divides by zero for an empty list", path: str = "src/app.py") -> dict[str, Any]:
    return {**FINDING, "line": line, "title": title, "path": path}


def run(remote: Remote, tmp_path: Path, db: Session, fake: FakeLlm, arm: str | Any, **kw: Any) -> dict[str, Any]:
    options = named(arm) if isinstance(arm, str) else arm
    return bench.run_bench_task(
        db,
        env=env_for(remote, tmp_path),
        model="test-model",
        llm_client=fake,
        workdir=tmp_path / "work",
        options=options,
        **kw,
    )


def text_of(req: llm.LlmRequest, index: int = 0) -> str:
    content = req.messages[index]["content"]
    return content if isinstance(content, str) else json.dumps(content)


def test_every_named_arm_is_an_option_set_and_the_default_changes_nothing() -> None:
    assert named("base") == replace(DEFAULT, notes="base")
    assert {"second-coverage", "repeat3", "references", "base-read", "seed-idf8", "large-linked-global"} <= set(ARMS)
    with pytest.raises(ValueError, match="unknown review arm"):
        named("nope")
    assert [
        s.name for s in pipeline.build_pipeline(pipeline.ReviewRuntime(gh=None, cfg=None, workroot=Path("."))).stages
    ] == ["context", "review", "post"]  # type: ignore[arg-type]


def test_the_coverage_second_look_names_the_changed_files_the_first_pass_never_opened(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm([reads("src/app.py"), done([]), done([at(13, "second look finds it")])])
    out = run(remote, tmp_path, db_session, fake, "second-coverage")
    second = text_of(fake.requests[-1])
    assert "<unopened_files>" in second
    unopened = second.split("<unopened_files>")[1].split("</unopened_files>")[0]
    assert "src/app.py" not in unopened  # opened by the first pass
    assert "tests/test_app.py" in unopened  # only seen inline in the diff
    assert [f["message"].split(".")[0] for f in out["findings"]] == ["second look finds it"]
    assert out["stages"]["second"]["findings"] == 1


def test_the_generic_second_look_names_nothing_and_a_clean_first_pass_is_still_asked_again(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm([done([]), done([])])
    run(remote, tmp_path, db_session, fake, "second-generic")
    second = text_of(fake.requests[-1])
    assert "<second_look>" in second
    assert "unopened_files" not in second
    assert "(no findings)" in second


def test_with_every_file_opened_the_coverage_arm_falls_back_to_the_generic_look(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm([reads("src/app.py", "tests/test_app.py", "docs/new.md", "uv.lock"), done([]), done([])])
    run(remote, tmp_path, db_session, fake, "second-coverage")
    assert "unopened_files" not in text_of(fake.requests[-1])


def test_independent_passes_are_pooled_and_a_point_found_twice_is_kept_once(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm(
        [done([at(13)]), done([at(12, "same point, other words"), at(1, "a different point", "tests/test_app.py")])]
    )
    out = run(remote, tmp_path, db_session, fake, replace(DEFAULT, passes=2))
    assert len(out["findings"]) == 2
    assert [c["stage"] for c in out["candidates"]] == ["review", "pass2", "pass2"]  # every candidate kept with its pass
    assert out["regroup"]["merged_away"] == 1
    # The second pass is independent: it gets the first message unchanged.
    assert text_of(fake.requests[0]) == text_of(fake.requests[1])


def test_a_pass_that_fails_does_not_lose_the_first_pass(remote: Remote, tmp_path: Path, db_session: Session) -> None:
    fake = FakeLlm([done([at(13)]), llm.LlmResponse(text="no tool call")] * 1 + [llm.LlmResponse(text="x")] * 40)
    out = run(remote, tmp_path, db_session, fake, replace(DEFAULT, passes=2, notes="p2"))
    assert len(out["findings"]) == 1


def test_base_read_shows_the_code_before_the_pr_and_a_rename_by_its_new_name(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    call("BaseRead", path="src/app.py"),
                    call("BaseRead", path="docs/new.md"),
                    call("BaseRead", path="tests/test_app.py"),
                ]
            ),
            done([]),
        ]
    )
    run(remote, tmp_path, db_session, fake, "base-read")
    assert "BaseRead" in [t["function"]["name"] for t in fake.requests[0].tools]
    results = "\n".join(str(m["content"]) for m in fake.requests[1].messages if m["role"] == "tool")
    assert "out += item.price\n" in results or "out += item.price" in results
    assert "item.qty" not in results.split("docs/old.md")[0]  # the base, not the head
    assert "renamed to docs/new.md" in results
    assert "tests/test_app.py is not a file at the base" in results or "not a file at the base" in results


def test_references_lists_uses_with_the_defining_file_first_and_says_it_is_a_text_match(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    call("References", name="total"),
                    call("References", path="src/app.py", line=1),
                    call("References", name="nothing_here_at_all"),
                ]
            ),
            done([]),
        ]
    )
    run(remote, tmp_path, db_session, fake, "references")
    results = [str(m["content"]) for m in fake.requests[1].messages if m["role"] == "tool"]
    assert "Definitions of total" in results[0]
    assert "src/app.py" in results[0]
    assert "Lexical whole-word matches" in results[0]
    assert "Definitions of total" in results[1]  # the symbol read from a place that names it
    assert "No whole-word match" in results[2]
    assert "not a symbol index" in results[2]


@pytest.mark.parametrize("arm", ["seed-count", "seed-idf8", "seed-idf"])
def test_seeding_puts_unchanged_files_that_mention_names_of_the_diff_in_the_first_message(
    remote: Remote, tmp_path: Path, db_session: Session, arm: str
) -> None:
    fake = FakeLlm([done([])])
    out = run(remote, tmp_path, db_session, fake, arm)
    first = text_of(fake.requests[0])
    assert "seed" in out
    assert out["seed"]["names"] >= 1
    assert ("<related_unchanged_files>" in first) == bool(out["seed"]["files"])


def test_the_appeal_looks_again_only_at_what_the_post_stage_would_hold(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    low = {**at(13, "a doubtful point"), "confidence": "low"}
    fake = FakeLlm([done([low]), done([{**at(13, "a doubtful point"), "confidence": "medium"}])])
    out = run(remote, tmp_path, db_session, fake, "appeal")
    assert "<dropped_candidates>" in text_of(fake.requests[1])
    assert out["restored"] == 1
    assert len(out["findings"]) == 1


def test_an_appeal_with_nothing_held_back_makes_no_second_run(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm([done([at(13)])])
    out = run(remote, tmp_path, db_session, fake, "appeal")
    assert len(fake.requests) == 1
    assert len(out["findings"]) == 1


def test_version_evidence_changes_only_the_system_prompt(remote: Remote, tmp_path: Path, db_session: Session) -> None:
    fake = FakeLlm([done([])])
    run(remote, tmp_path, db_session, fake, "version")
    assert "Versions. A finding that depends on a version" in fake.requests[0].system


@pytest.fixture
def tiny_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 1)


def test_the_gate_still_skips_a_large_pr_for_the_default_arm(
    remote: Remote, tmp_path: Path, db_session: Session, tiny_gate: None
) -> None:
    out = run(remote, tmp_path, db_session, FakeLlm([]), "base")
    assert out["usage"].get("skipped")


def test_a_paged_reader_gets_the_manifest_and_first_page_and_a_tool_for_the_rest(
    remote: Remote, tmp_path: Path, db_session: Session, tiny_gate: None
) -> None:
    arm = replace(named("large-paged"), page_chars=500)
    fake = FakeLlm([llm.LlmResponse(tool_calls=[call("DiffPage", page=2)]), done([at(13)])])
    out = run(remote, tmp_path, db_session, fake, arm)
    first = text_of(fake.requests[0])
    assert "<diff_page 1 of" in first
    assert "M src/app.py" in first
    assert "DiffPage" in [t["function"]["name"] for t in fake.requests[0].tools]
    assert "DiffPage" in fake.requests[0].system
    assert "<diff_page 2 of" in "\n".join(str(m["content"]) for m in fake.requests[1].messages if m["role"] == "tool")
    assert [f["file"] for f in out["findings"]] == ["src/app.py"]
    assert out["large"]["mode"] == "paged"


def test_the_risk_order_puts_a_file_that_changes_a_contract_before_tests_and_prose(
    remote: Remote, tmp_path: Path, db_session: Session, tiny_gate: None
) -> None:
    arm = replace(named("large-paged-risk"), page_chars=10_000)
    fake = FakeLlm([done([])])
    run(remote, tmp_path, db_session, fake, arm)
    first = text_of(fake.requests[0])
    page = first.split("<diff_page 1")[1]
    assert page.index("src/app.py") < page.index("tests/test_app.py") < page.index("docs/new.md")


def test_a_partition_gives_each_group_its_own_reviewer_and_a_global_pass_reads_their_reports(
    remote: Remote, tmp_path: Path, db_session: Session, tiny_gate: None
) -> None:
    arm = replace(named("large-contiguous-global"), page_chars=700, max_groups=3)
    fake = FakeLlm(
        [
            done([at(4, "in group one", "docs/new.md")], "group one summary"),
            done([], "group two summary"),
            done([at(12, "a break across groups")]),
        ]
    )
    out = run(remote, tmp_path, db_session, fake, arm)
    n_groups = len(out["large"]["groups"])
    assert n_groups >= 2
    systems = [r.system for r in fake.requests]
    assert "You are reviewer 1 of" in systems[0]
    assert "whole-PR reviewer" in systems[-1]
    final = text_of(fake.requests[-1])
    assert "<group_reports>" in final and "group one summary" in final
    assert "<changed_definitions>" in final
    assert "BaseRead" in [t["function"]["name"] for t in fake.requests[-1].tools]
    # Findings of every stage are kept as candidates, and the policy decides what is posted.
    assert {c["stage"] for c in out["candidates"]} == {"w1", "global"}
    assert out["regroup"]["policy"] == "proximity"


def test_a_group_reviewer_cannot_anchor_a_finding_in_another_groups_file(
    remote: Remote, tmp_path: Path, db_session: Session, tiny_gate: None
) -> None:
    arm = replace(named("large-contiguous"), page_chars=700, max_groups=3)
    wrong = at(1, "wrong group", "tests/test_app.py")
    fake = FakeLlm([done([wrong])] + [done([])] * 10)
    run(remote, tmp_path, db_session, fake, arm)
    tool_results = "\n".join(str(m["content"]) for r in fake.requests for m in r.messages if m["role"] == "tool")
    assert "is not a changed file" in tool_results
