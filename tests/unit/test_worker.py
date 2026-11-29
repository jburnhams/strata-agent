import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import cli, settings, store, worker


def test_worker_tick_and_step_one_over_real_strata_models_http(
    db_session: Session, http_server: ScriptedServer, capsys: pytest.CaptureFixture[str]
):
    http_server.route(
        "POST",
        "/v1/chat/completions",
        {
            "model": "claude-haiku-5-5-20261101",
            "choices": [{"finish_reason": "stop", "message": {"content": "sync answer"}}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 10, "cost_usd": 0.0001},
        },
        once=True,
    )
    http_server.route("POST", "/api/jobs/bulk", {"ids": [77]}, once=True)
    http_server.route(
        "GET",
        "/api/jobs/77",
        {
            "id": 77,
            "status": "done",
            "result": {
                "text": "batch answer",
                "resolved_model": "claude-haiku-5-5-20261101",
                "batch_id": "msgbatch_77",
                "usage": {"tokens_in": 40, "tokens_out": 8, "cost_usd": 0.00005},
            },
        },
        once=True,
    )
    settings.SETTINGS.save({"models_url": http_server.url})

    r_sync = store.create_run_from_input(db_session, store.RunCreateIn(initial_user_message="hi sync", priority="high"))
    r_batch = store.create_run_from_input(
        db_session, store.RunCreateIn(initial_user_message="hi batch", priority="normal", criteria=["Done"])
    )

    pass1 = worker.tick(db_session)
    by_id = {r.id: r for r in pass1}
    assert by_id[r_sync.id].status == "done"
    assert by_id[r_batch.id].status == "waiting_llm"
    assert by_id[r_batch.id].pending_llm_job_id == 77

    # Second tick polls job 77 -> resumes batched run (nudges for Complete since criteria was set, then we check step_one 404).
    http_server.route("POST", "/api/jobs/bulk", {"ids": [78]}, once=True)
    pass2 = worker.tick(db_session)
    assert len(pass2) == 1
    assert pass2[0].id == r_batch.id

    with pytest.raises(KeyError, match="no run 999"):
        worker.step_one(db_session, 999)

    # CLI worker --once and run --execute
    http_server.route(
        "POST",
        "/v1/chat/completions",
        {
            "model": "claude-haiku-5-5-20261101",
            "choices": [{"finish_reason": "stop", "message": {"content": "cli answer"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost_usd": 0.0},
        },
        once=True,
    )
    assert cli.main(["run", "cli sync", "--priority", "high", "--execute", "--json"]) == 0
    ran = json.loads(capsys.readouterr().out)
    assert ran["status"] == "done"

    assert cli.main(["worker", "--once", "--json"]) == 0
    assert isinstance(json.loads(capsys.readouterr().out), list)
    assert cli.main(["worker", "--once"]) == 0


def test_server_step_and_worker_tick_routes(client: TestClient, http_server: ScriptedServer):
    http_server.route(
        "POST",
        "/v1/chat/completions",
        {
            "model": "claude-haiku-5-5-20261101",
            "choices": [{"finish_reason": "stop", "message": {"content": "http answer"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost_usd": 0.0},
        },
    )
    client.put("/api/settings", json={"models_url": http_server.url})
    created = client.post("/api/runs", json={"initial_user_message": "step me", "priority": "high"}).json()
    stepped = client.post(f"/api/runs/{created['id']}/step").json()
    assert stepped["status"] == "done"

    client.post("/api/runs", json={"initial_user_message": "tick me", "priority": "high"})
    ticked = client.post("/api/worker/tick").json()
    assert len(ticked) == 1
    assert ticked[0]["status"] == "done"
