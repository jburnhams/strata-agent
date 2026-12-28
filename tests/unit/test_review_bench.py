import datetime
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.models import PipelineRun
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
    assert out["diff_chars"] > 0  # the size of the pull request, for bench/bysize.py
    assert out["files"] >= 1


@pytest.mark.parametrize("model", ["test-model", "free"])
def test_the_effort_asked_for_reaches_every_call_and_the_record(
    model: str, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm(read_then_complete([FINDING]))
    out = bench.run_bench_task(
        db_session,
        env=env_for(remote, tmp_path),
        model=model,
        llm_client=fake,
        workdir=tmp_path / "work",
        effort="high",
    )
    assert {r.reasoning_effort for r in fake.requests} == {"high"}
    assert out["effort"] == "high"
    assert 0 <= out["usage"]["resend_thinking_runs"] <= out["usage"]["agent_runs"] == 1
    assert out["usage"]["thinking_sent_runs"] == 0  # the fake returns no thinking, whatever the draw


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


def test_a_review_lost_to_a_restart_is_asked_again_when_the_service_is_back(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    from strataagent import llm

    inner = FakeLlm(read_then_complete([FINDING]))
    seen: list[int] = []

    class Restarting:
        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            if not seen:
                seen.append(1)
                raise llm.LlmInfrastructureError("strata-models is not reachable: Remote end closed connection")
            return inner.complete(req)

        def submit_async(self, req: llm.LlmRequest) -> int:
            return inner.submit_async(req)

        def poll_async(self, job_id: int) -> llm.LlmResponse | None:
            return inner.poll_async(job_id)

    waits: list[float] = []
    out = bench.run_bench_task(
        db_session,
        env=env_for(remote, tmp_path),
        model="test-model",
        llm_client=Restarting(),
        workdir=tmp_path / "work",
        sleep=waits.append,
    )
    assert len(out["findings"]) == 1
    assert waits == [bench.INFRA_RETRY_WAIT_S]


def test_a_failure_that_is_not_infrastructure_is_not_asked_again_and_retries_are_bounded(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    from strataagent import llm

    class Broken:
        def __init__(self, error: llm.LlmError) -> None:
            self.error, self.calls = error, 0

        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            self.calls += 1
            raise self.error

        def submit_async(self, req: llm.LlmRequest) -> int:
            raise self.error

        def poll_async(self, job_id: int) -> llm.LlmResponse | None:
            raise self.error

    waits: list[float] = []
    own = Broken(llm.LlmError("HTTP 400: bad request"))
    with pytest.raises(RuntimeError, match="did not finish"):
        bench.run_bench_task(
            db_session,
            env=env_for(remote, tmp_path),
            model="m",
            llm_client=own,
            workdir=tmp_path / "w1",
            sleep=waits.append,
        )
    assert waits == []  # the reviewer's own failure fails the task at once

    infra = Broken(llm.LlmInfrastructureError("strata-models is not reachable: closed connection"))
    with pytest.raises(RuntimeError, match="did not finish"):
        bench.run_bench_task(
            db_session,
            env=env_for(remote, tmp_path),
            model="m",
            llm_client=infra,
            workdir=tmp_path / "w2",
            sleep=waits.append,
        )
    assert len(waits) == bench.dispatcher.INFRA_RETRIES  # asked again a bounded number of times, then the task fails


def test_a_benchmark_prices_the_reviewer_at_the_list_price_not_at_what_a_freebie_charged(db_session: Session) -> None:
    from strataagent.models import AgentRun, PipelineRun
    from strataagent.review.bench import model_usage

    now = datetime.datetime.now(datetime.UTC)
    pr = PipelineRun(
        pipeline_name="review",
        status="done",
        current_stage=0,
        state_json="{}",
        input_json="{}",
        output_json="{}",
        created=now,
        updated=now,
    )
    db_session.add(pr)
    db_session.commit()
    for charged, listed in ((0.0, 0.02), (0.01, None)):  # a free-now run and an older run with no list cost
        db_session.add(
            AgentRun(
                template_name="t", template_version=1, status="done", priority="high", model="m", spec_json="{}",
                state_json="{}", pipeline_run_id=pr.id, cost_usd=charged, list_cost_usd=listed,
                resolved_model=None, pending_llm_job_id=None, parent_run_id=None, stage_name=None,
            )
        )  # fmt: skip
    db_session.commit()
    usage = model_usage(db_session, pr.id)
    assert usage["cost_usd"] == 0.03  # the benchmark's figure: list price (an older run counts what it was charged)
    assert usage["charged_cost_usd"] == 0.01


class _Killed(BaseException):
    """The process dying in the middle of a model call."""


class _DiesOnSecondCall(FakeLlm):
    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        if self.requests:
            self.requests.append(req)
            raise _Killed
        return super().complete(req)


def test_a_task_cut_off_in_its_own_database_is_carried_on_not_reviewed_again(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    env = env_for(remote, tmp_path)
    responses = read_then_complete([FINDING])
    with pytest.raises(_Killed):
        bench.run_bench_task(
            db_session,
            env=env,
            model="test-model",
            llm_client=_DiesOnSecondCall([responses[0]]),
            workdir=tmp_path / "work",
        )
    db_session.rollback()
    # The dead process still holds its lease on the model call (an hour); nothing else drives this database, so it is cleared.
    again = FakeLlm(responses[1:])
    out = bench.run_bench_task(db_session, env=env, model="test-model", llm_client=again, workdir=tmp_path / "work")
    assert len(out["findings"]) == 1
    assert len(again.requests) == 1  # only the answer the kill cut off: the first read was not asked for again
    assert len(db_session.scalars(select(PipelineRun)).all()) == 1
