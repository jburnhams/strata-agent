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
    path = f"/api/gates/{gate['gate_ref']}/replies"
    assert call(server, "POST", path, {"option_id": decision, "bound_digest": "sha256:" + "0" * 64})[0] == 400
    assert call(server, "POST", path, {"option_id": decision})[0] == 400  # an approval names the digest it approves
    status, waiting = call(server, "GET", "/api/gates?answerable_by=me")
    assert [g["id"] for g in waiting["items"]] == [gate["gate_ref"]]
    reply = {"option_id": decision, "bound_digest": f"sha256:{gate['bound_digest']}"}
    status, resolved = call(server, "POST", path, reply)
    assert status == 200
    assert resolved["state"] == "resolved"
    assert resolved["resolution"]["outcome"] == ("continue" if decision == "approve" else "decline")
    assert call(server, "POST", path, reply) == (200, resolved)
    assert call(server, "GET", "/api/gates?answerable_by=me")[1]["items"] == []
    with db.session() as s:
        pipeline = s.get_one(PipelineRun, pipeline_id)
        assert pipeline.status == ("done" if decision == "approve" else "blocked")
        if decision == "approve":
            assert json.loads(pipeline.output_json or "{}")["svg_sha256"] == gate["bound_digest"]


def test_a_question_is_read_and_answered_over_http_and_the_run_resumes(server: str, cli: Cli):
    from strataagent import clarify, db
    from strataagent.models import AgentRun

    created = json.loads(cli("run", "Paint the sky", "--ask-user", "--json").stdout)
    run_id = created["id"]
    # The model's own call is not scripted here (it needs strata-models), so park the run as the engine does.
    with db.session() as s:
        gate = clarify.open_gate(s, run_id, "Which colour?", "The brief says both.", ["Blue", "Grey"])
        s.get_one(AgentRun, run_id).status = "waiting_human"
        s.commit()
        digest = gate.bound_digest

    status, questions = call(server, "GET", f"/api/runs/{run_id}/questions")
    assert status == 200
    assert [(q["state"], q["question"], [o["label"] for o in q["options"]]) for q in questions] == [
        ("open", "Which colour?", ["Blue", "Grey"])
    ]
    assert call(server, "GET", "/api/runs/99/questions")[0] == 404

    stale = call(
        server, "POST", f"/api/questions/{questions[0]['id']}/replies", {"bound_digest": "0" * 64, "option_id": "o1"}
    )
    assert stale == (400, {"detail": "This question is no longer open for that answer.", "payload": None})
    assert call(server, "GET", f"/api/runs/{run_id}")[1]["status"] == "waiting_human"

    status, answered = call(
        server,
        "POST",
        f"/api/questions/{questions[0]['id']}/replies",
        {"bound_digest": digest, "option_id": "o2", "text": "darker"},
    )
    assert (status, answered["state"], answered["option_id"], answered["answer"]) == (200, "resolved", "o2", "darker")
    assert call(server, "GET", f"/api/runs/{run_id}")[1]["status"] == "queued"


def test_a_spinoff_is_listed_and_approved_over_http_and_its_child_starts(server: str):
    from strataagent import db, spinoffs
    from strataagent.models import AgentRun, PipelineRun

    template = {
        "name": "docs",
        "spinoffs": {"relations": ["follows_this"]},
        "continuations": [
            {
                "id": "follow",
                "on": {"terminal": "complete", "spinoff": "follows_this"},
                "gate": {"kind": "approval"},
                "carry": ["prior_attempt"],
            }
        ],
    }
    assert call(server, "POST", "/api/templates", template)[0] == 200
    status, run = call(server, "POST", "/api/runs", {"initial_user_message": "Fix the parser", "template_name": "docs"})
    assert status == 200
    # The model's own call is not scripted here, so end the run as `Complete` would, with one proposal.
    with db.session() as s:
        row = s.get_one(AgentRun, run["id"])
        row.status = "done"
        row.outcome_json = json.dumps(
            {
                "status": "done",
                "summary": "ok",
                "spun_off": [
                    {"relation": "follows_this", "title": "Update the docs", "rationale": "Out of scope", "paths": []}
                ],
            }
        )
        s.commit()
        spinoffs.advance_template(s, s.get_one(PipelineRun, row.pipeline_run_id))

    status, listed = call(server, "GET", f"/api/runs/{run['id']}/spinoffs")
    assert status == 200
    [proposal] = listed
    assert (proposal["title"], proposal["gate_state"], proposal["child_status"]) == (
        "Update the docs",
        "open",
        "waiting",
    )
    [gate] = call(server, "GET", "/api/gates?answerable_by=me")[1]["items"]
    assert (gate["id"], gate["kind"]) == (proposal["gate_ref"], "spinoff_approval")

    path = f"/api/gates/{gate['id']}/replies"
    stale = call(server, "POST", path, {"option_id": "approve", "bound_digest": "sha256:" + "0" * 64})
    assert stale[0] == 400
    status, resolved = call(server, "POST", path, {"option_id": "approve", "bound_digest": gate["bound_digest"]})
    assert (status, resolved["state"]) == (200, "resolved")
    [started] = call(server, "GET", f"/api/runs/{run['id']}/spinoffs")[1]
    assert started["child_status"] == "running"
    assert call(server, "GET", f"/api/runs/{started['child_run_id']}")[0] == 200
