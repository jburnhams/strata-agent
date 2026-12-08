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
