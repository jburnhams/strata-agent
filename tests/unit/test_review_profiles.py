"""Review profiles and the comment-limit setting."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent import llm, settings
from strataagent.review import bench, post
from strataagent.review.profiles import PROFILES, profile
from tests.unit.test_engine import FakeLlm
from tests.unit.test_review_bench import env_for
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import FINDING


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return make_remote(tmp_path)


def test_the_two_profiles_are_the_product_and_the_best_measured_recall() -> None:
    assert (PROFILES["normal"].passes, PROFILES["normal"].max_comments) == (1, post.DEFAULT_MAX_COMMENTS)
    assert (PROFILES["extended"].passes, PROFILES["extended"].max_comments) == (2, None)
    assert (PROFILES["normal"].large_max_comments, PROFILES["extended"].large_max_comments) == (None, None)
    with pytest.raises(ValueError, match="unknown review profile 'deluxe'"):
        profile("deluxe")


def test_the_comment_limit_setting_is_a_number_or_none() -> None:
    assert settings._max_comments(" 20 ") == "20"  # pyright: ignore[reportPrivateUsage]
    for off in ("none", "NONE"):
        assert settings._max_comments(off) == "none"  # pyright: ignore[reportPrivateUsage]
    for bad in ("0", "off", "101", "-1", "many"):
        with pytest.raises(ValueError, match="review_max_comments"):
            settings._max_comments(bad)  # pyright: ignore[reportPrivateUsage]


def many(n: int) -> list[dict[str, Any]]:
    return [{**FINDING, "line": 1 + i, "title": f"problem number {i}"} for i in range(n)]


def complete(findings: list[dict[str, Any]]) -> llm.LlmResponse:
    return llm.LlmResponse(
        tool_calls=[
            llm.LlmToolCall(
                id=f"c{len(findings)}",
                name="Complete",
                arguments={"status": "done", "summary": "Reviewed.", "findings": findings},
            )
        ]
    )


def run(remote: Remote, tmp_path: Path, db: Session, fake: FakeLlm, **kw: Any) -> dict[str, Any]:
    return bench.run_bench_task(
        db, env=env_for(remote, tmp_path), model="test-model", llm_client=fake, workdir=tmp_path / "work", **kw
    )


def test_a_benchmark_review_posts_at_most_the_limit_unless_the_limit_is_lifted(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    # The fixture's diff has few changed lines, so the limit is lowered to show it: four findings, two allowed.
    findings = many(4)
    capped = run(remote, tmp_path, db_session, FakeLlm([complete(findings)]), max_comments=2)
    assert len(capped["findings"]) == 2
    assert capped["usage"]["held"] == 2
    assert capped["max_comments"] == 2
    uncapped = run(remote, tmp_path, db_session, FakeLlm([complete(findings)]), max_comments=None)
    assert len(uncapped["findings"]) == 4
    assert uncapped["max_comments"] is None


def test_the_bench_command_takes_a_profile(
    remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from strataagent import cli

    seen: dict[str, Any] = {}

    def fake_run(_s: Session, **kw: Any) -> dict[str, Any]:
        seen.update(kw)
        return {"findings": []}

    monkeypatch.setattr(bench, "run_bench_task", fake_run)
    monkeypatch.setattr(llm, "StrataModelsClient", lambda *a, **k: FakeLlm([]))
    env = {**env_for(remote, tmp_path), "RB_OUT": str(tmp_path / "out.json")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert cli.main(["review", "bench", "--profile", "extended"]) == 0
    assert (seen["passes"], seen["max_comments"], seen["split_chars"]) == (2, None, 0)
    assert cli.main(["review", "bench", "--profile", "extended", "--split-chars", "0"]) == 0
    assert seen["split_chars"] == 0
    assert cli.main(["review", "bench"]) == 0
    assert seen["split_chars"] == 0
    assert (seen["passes"], seen["max_comments"]) == (1, 15)
    assert (seen["large_prs"], seen["large_max_comments"]) == (True, None)
    assert cli.main(["review", "bench", "--no-large", "--large-max-comments", "30"]) == 0
    assert (seen["large_prs"], seen["large_max_comments"]) == (False, 30)
    assert cli.main(["review", "bench", "--large-max-comments", "0"]) == 0
    assert seen["large_max_comments"] is None
    assert cli.main(["review", "bench", "--profile", "extended", "--passes", "1", "--max-comments", "20"]) == 0
    assert (seen["passes"], seen["max_comments"]) == (1, 20)
    assert seen["model"] == "free"  # evals run on the free group, not the review_model setting
    assert cli.main(["review", "bench", "--model", "free:muse-ember-1.1-api"]) == 0
    assert seen["model"] == "free:muse-ember-1.1-api"
    assert cli.main(["review", "bench", "--model", "claude-haiku-5-5-api", "--allow-paid"]) == 0
    assert seen["model"] == "claude-haiku-5-5-api"  # a paid model only when asked for
    assert seen["effort"] == ""  # the model's own, whatever the review_effort_* settings say
    assert cli.main(["review", "bench", "--effort", "none"]) == 0
    assert seen["effort"] == "none"
    assert json.loads((tmp_path / "out.json").read_text()) == {"findings": []}
