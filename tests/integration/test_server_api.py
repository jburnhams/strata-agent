"""The real server: the app under uvicorn on a loopback port (`live_app`), answering real HTTP requests,
over the settings file and the SQLite fallback database in the test's home folder, which the CLI shares."""

import json
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from typing import Any

import pytest
from fastapi import FastAPI
from strata_python.testing import CliResult

Cli = Callable[..., CliResult]


@pytest.fixture
def server(live_app: Callable[[FastAPI], AbstractContextManager[str]]) -> Iterator[str]:
    from strataagent.server.app import create_app

    with live_app(create_app()) as base:
        yield base


def call(base: str, method: str, path: str, body: object = None) -> tuple[int, Any]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})  # noqa: S310 - loopback
    try:
        with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 - loopback
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_runs_and_templates_over_http_are_seen_by_the_cli(server: str, cli: Cli):
    status, health = call(server, "GET", "/api/health")
    assert (status, health["ok"], health["version"]) == (200, True, "0.1.0")

    assert call(server, "POST", "/api/templates", {"name": "vectorise"})[0] == 200
    for prompt in ("plate 1", "plate 2", "plate 3"):
        assert (
            call(server, "POST", "/api/runs", {"initial_user_message": prompt, "template_name": "vectorise"})[0] == 200
        )
    assert call(server, "DELETE", "/api/runs/2")[0] == 200
    out = cli("runs").stdout
    assert "#1" in out
    assert "#2" not in out
    assert "#3" in out

    status, page = call(server, "GET", "/api/runs/page?limit=1")
    assert (status, [r["id"] for r in page["items"]], page["next"]) == (200, [3], "3")
    sys_status = call(server, "GET", "/api/system")[1]
    assert (sys_status["runs"], sys_status["templates"]) == (2, 1)


def test_errors_answer_with_the_sentence(server: str):
    status, body = call(server, "POST", "/api/runs", {"initial_user_message": "  "})
    assert (status, body) == (400, {"detail": "Enter a task prompt for the run.", "payload": None})
    assert call(server, "DELETE", "/api/runs/99")[0] == 404
    assert call(server, "PUT", "/api/settings", {"default_priority": "urgent"})[0] == 400


def test_a_reload_on_any_screen_gets_the_app(server: str):
    with urllib.request.urlopen(server + "/settings?tab=appearance", timeout=10) as r:  # noqa: S310 - loopback
        assert r.status == 200
        assert '<base href="./">' in r.read().decode()


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_vectorisation_approval_over_http(server: str, decision: str):
    from strataagent import db, engine, gates
    from strataagent.models import PipelineRun, VectorCandidate
    from strataagent.vectorise import sweep

    with db.session() as s:
        item = sweep.seed_starter_corpus(s)[0]
        detail = sweep.run_baseline_sweep(s, item.id, backends=["vtracer"])
        candidate = s.get_one(VectorCandidate, detail.candidates[0].id)
        pipeline = gates.start_review(s, item.id)
        run = engine.create_run(s, engine.RunSpec(initial_user_message="Vectorise"), pipeline_run_id=pipeline.id)
        gates.open_review(s, pipeline, run.id, candidate)
        pipeline_id = pipeline.id
        s.commit()

    status, rows = call(server, "GET", f"/api/vectorise/items/{item.id}/gates")
    assert status == 200
    (gate,) = rows
    assert gate["state"] == "open"
    path = f"/api/gates/{gate['id']}/replies"
    assert call(server, "POST", path, {"decision": decision, "bound_digest": "0" * 64})[0] == 400
    reply = {"decision": decision, "bound_digest": gate["bound_digest"]}
    status, resolved = call(server, "POST", path, reply)
    assert status == 200
    assert resolved["state"] == "resolved"
    assert resolved["decision"] == decision
    assert call(server, "POST", path, reply) == (200, resolved)
    with db.session() as s:
        pipeline = s.get_one(PipelineRun, pipeline_id)
        assert pipeline.status == ("done" if decision == "approve" else "blocked")
        if decision == "approve":
            assert json.loads(pipeline.output_json or "{}")["svg_sha256"] == gate["bound_digest"]
