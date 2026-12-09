import json
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from strataagent.review import bench
from tests.unit.test_engine import FakeLlm
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import FINDING, REPO, read_then_complete


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return make_remote(tmp_path)


def env_for(remote: Remote, tmp_path: Path) -> dict[str, str]:
    """The files and variables of AGENT_CONTRACT.md, with the benchmark's PR being the fixture's."""
    pr = tmp_path / "pr.json"
    pr.write_text(
        json.dumps(
            {
                "repo": f"https://github.com/{REPO}",
                "pr_number": 7,
                "base": remote.main_tip,
                "head": remote.head,
                "nwo": REPO,
                "title": "Weight the total by quantity",
                "body": "Totals ignored qty.",
            }
        )
    )
    return {"RB_PR_JSON": str(pr), "RB_REPO": str(remote.path), "RB_AGENT": "strata-agent"}


def test_a_task_is_reviewed_by_the_production_pipeline_and_exported_in_the_contract_shape(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    out = bench.run_bench_task(
        db_session,
        env=env_for(remote, tmp_path),
        model="test-model",
        llm_client=FakeLlm(read_then_complete([FINDING])),
        workdir=tmp_path / "work",
    )
    assert out["pr"] == {
        "repo": f"https://github.com/{REPO}",
        "pr_number": 7,
        "base": remote.main_tip,
        "head": remote.head,
    }
    assert out["agent"] == "strata-agent"
    [f] = out["findings"]
    assert (f["file"], f["start_line"], f["end_line"], f["producer"]) == ("src/app.py", 13, 13, "strata-agent")
    assert FINDING["title"] in f["message"]
    assert "ZeroDivisionError" in f["message"]


def test_a_review_with_no_findings_is_an_empty_list_not_a_failure(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    out = bench.run_bench_task(
        db_session,
        env=env_for(remote, tmp_path),
        model="test-model",
        llm_client=FakeLlm(read_then_complete([])),
        workdir=tmp_path / "work",
    )
    assert out["findings"] == []


def test_the_command_says_which_contract_variables_are_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    from strataagent import cli

    for name in ("RB_PR_JSON", "RB_REPO", "RB_OUT"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(SystemExit) as e:
        cli.main(["review", "bench"])
    assert "RB_PR_JSON, RB_REPO, RB_OUT" in str(e.value)


def test_two_findings_on_one_line_are_kept_apart_when_one_is_held(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    from strataagent import llm

    low = {**FINDING, "title": "a weaker second point on the same line", "confidence": "low", "severity": "minor"}
    turns = read_then_complete([FINDING, low])
    assert isinstance(turns[0], llm.LlmResponse)
    assert isinstance(turns[1], llm.LlmResponse)
    turns[0].usage = llm.LlmUsage(tokens_in=100, tokens_out=20, cache_read=50, cache_write=17, cost_usd=0.01)
    turns[1].usage = llm.LlmUsage(tokens_in=120, tokens_out=30, cache_read=60, cache_write=23, cost_usd=0.02)
    out = bench.run_bench_task(
        db_session,
        env=env_for(remote, tmp_path),
        model="test-model",
        llm_client=FakeLlm(turns),
        workdir=tmp_path / "work",
    )
    assert [f["message"].startswith(FINDING["title"]) for f in out["findings"]] == [True]
    assert out["usage"]["held"] == 1
    assert out["model"] == "test-model"
    assert out["usage"]["prompt_tokens"] == 220
    assert out["usage"]["completion_tokens"] == 50
    assert out["usage"]["total_tokens"] == 270
    assert out["usage"]["cost_usd"] == pytest.approx(0.03)
    # The efficiency half of the composite score reads these (agent-eval in the results repository).
    assert out["usage"]["turns"] == 2
    assert out["usage"]["cache_write_tokens"] == 40


def test_the_command_writes_the_findings_file(
    remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from strataagent import cli, llm

    monkeypatch.setattr(llm, "StrataModelsClient", lambda *a, **k: FakeLlm(read_then_complete([FINDING])))  # type: ignore[arg-type]
    out_file = tmp_path / "findings.json"
    for k, v in {**env_for(remote, tmp_path), "RB_OUT": str(out_file)}.items():
        monkeypatch.setenv(k, v)
    assert cli.main(["review", "bench"]) == 0
    assert [f["file"] for f in json.loads(out_file.read_text())["findings"]] == ["src/app.py"]
