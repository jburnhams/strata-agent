"""Etch's drawing requests: a request becomes an ordinary authoring run, and every status is read from that run."""

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from strataagent import engine, settings
from strataagent.authoring import runner
from strataagent.diagrams import looks
from strataagent.etch import service
from strataagent.etch.adapter import compile_brief
from strataagent.etch.contract import DrawingDefinition
from strataagent.models import AgentRun, AuthoringCandidate, AuthoringRun

TOKEN = "s3cret-token"
FREE = "free-author-model"
JUDGE = "free-judge-model"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect id="hen" width="9" height="9"/></svg>'


def request_body(key: str = "k1", **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "version": 1,
        "target": "etch:hen",
        "idempotency_key": key,
        "definition": {
            "version": 1,
            "key": "hen",
            "picture": {
                "kind": "illustration",
                "elements": [{"id": "hen", "what": "a small brown hen"}],
                "relations": ["hen is left of barn"],
                "labels": [],
                "forbidden": ["text"],
                "canvas": {"width": 256, "height": 256},
                "alt": "A small brown hen",
            },
        },
        "models": {"author": FREE, "judge": JUDGE},
        "budget": {"max_attempts": 2},
    }
    body.update(over)
    return body


def write_config(**over: Any) -> None:
    config = {"enabled": True, "auth_token": TOKEN, "allowed_models": [FREE, JUDGE], **over}
    home = Path(settings.SETTINGS.home())
    home.mkdir(parents=True, exist_ok=True)
    (home / service.CONFIG_FILE).write_text(json.dumps(config), encoding="utf-8")


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Stand in for the model-driven part: record what would be run and make the rows a parked run leaves."""
    calls: list[dict[str, Any]] = []

    def fake_run_authoring(s: Session, kind: Any, brief: dict[str, Any], **kw: Any) -> tuple[Any, None]:
        calls.append({"kind": kind.name, "brief": brief, **kw})
        run = engine.create_run(s, engine.RunSpec(initial_user_message="draw"))
        saved = AuthoringRun(
            kind=kind.name,
            brief_sha256="0" * 64,
            brief_json=json.dumps(brief),
            models_json=json.dumps(kw["models"]),
            judgement_mode="keep_revert",
            run_id=run.id,
            status="running",
        )
        s.add(saved)
        s.commit()
        return type("R", (), {"authoring_run_id": saved.id})(), None

    monkeypatch.setattr(runner, "run_authoring", fake_run_authoring)
    return calls


def finish(
    drawing_id: str,
    *,
    passed: bool,
    status: str = "done",
    cost: float = 0.0,
    artifact: dict[str, Any] | None = None,
    finalised: bool = True,
) -> None:
    from sqlalchemy import select

    from strataagent import db
    from strataagent.models import EtchRequest

    with db.session() as s:
        row = s.scalars(select(EtchRequest).where(EtchRequest.uuid == drawing_id)).one()
        saved = s.get_one(AuthoringRun, row.authoring_run_id)
        agent = s.get_one(AgentRun, saved.run_id)
        agent.status, agent.cost_usd = status, cost
        saved.status = status if finalised else saved.status
        if passed:
            cand = AuthoringCandidate(
                authoring_run_id=saved.id,
                version=1,
                parent_version=None,
                artifact_sha256="1" * 64,
                artifact_json=json.dumps(artifact or {"svg": SVG}),
                passed=True,
            )
            s.add(cand)
            s.flush()
            saved.passed_candidate_id = cand.id
        s.commit()


@pytest.fixture
def api(db_env: str, started: list[dict[str, Any]]) -> Iterator[TestClient]:
    from strataagent.server.app import create_app

    write_config()
    with TestClient(create_app()) as c:
        yield c


def test_the_service_is_off_until_configured_and_never_open_without_a_token_or_models(client: TestClient):
    assert client.post("/api/etch/drawings", json=request_body()).status_code in (404, 405)
    write_config(auth_token="")
    with pytest.raises(ValueError, match="auth token"):
        service.configuration()
    write_config(allowed_models=[])
    with pytest.raises(ValueError, match="allowed_models"):
        service.configuration()


def test_every_route_needs_the_bearer_token(api: TestClient):
    assert api.post("/api/etch/drawings", json=request_body()).status_code == 401
    assert api.get("/api/etch/drawings/x", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_a_request_starts_one_low_priority_free_authoring_run_and_is_idempotent(
    api: TestClient, started: list[dict[str, Any]]
):
    first = api.post("/api/etch/drawings", json=request_body(), headers=AUTH)
    assert first.status_code == 202
    body = first.json()
    assert body["status"] == "running"
    assert body["live_candidate"] is False
    assert body["candidate"] is None
    assert len(started) == 1
    assert started[0]["priority"] == "low"
    assert started[0]["allow_parked"] is True
    assert started[0]["kind"] == "diagram_svg"
    assert started[0]["models"] == {"author": FREE, "judge": JUDGE}
    assert started[0]["max_cost_usd"] == 0.001
    again = api.post("/api/etch/drawings", json=request_body(), headers=AUTH)
    assert again.json()["id"] == body["id"]
    assert len(started) == 1
    clash = api.post("/api/etch/drawings", json=request_body(target="etch:other"), headers=AUTH)
    assert clash.status_code == 400
    assert "different drawing" in clash.text


def test_only_allowed_free_models_are_accepted(api: TestClient, started: list[dict[str, Any]]):
    bad = request_body("k2", models={"author": "paid-model", "judge": JUDGE})
    response = api.post("/api/etch/drawings", json=bad, headers=AUTH)
    assert response.status_code == 400
    assert "not in the allowed models" in response.text
    group = request_body("k3", models={"author": "free", "judge": JUDGE})
    assert api.post("/api/etch/drawings", json=group, headers=AUTH).status_code == 400  # a group, but not allowed here
    for selector in ("default", "auto", "http://x/y", "free:", "paid:model"):
        bad_selector = request_body("k4", models={"author": selector, "judge": JUDGE})
        assert api.post("/api/etch/drawings", json=bad_selector, headers=AUTH).status_code == 422
    assert started == []


def test_the_free_group_is_accepted_when_the_allow_list_names_it(db_env: str, started: list[dict[str, Any]]):
    from strataagent.server.app import create_app

    write_config(allowed_models=["free", "free:some-model", "free-small"])
    with TestClient(create_app()) as c:
        body = request_body("kg", models={"author": "free", "judge": "free:some-model"})
        assert c.post("/api/etch/drawings", json=body, headers=AUTH).status_code == 202
    assert started[0]["models"] == {"author": "free", "judge": "free:some-model"}
    with TestClient(create_app()) as c:
        body = request_body("kh", models={"author": "free-small", "judge": "free"})
        assert c.post("/api/etch/drawings", json=body, headers=AUTH).status_code == 202
    assert started[0]["max_cost_usd"] == 0.001


def test_a_finished_run_reports_its_passing_candidate_and_it_can_be_consumed_once(api: TestClient):
    drawing = api.post("/api/etch/drawings", json=request_body(), headers=AUTH).json()["id"]
    finish(drawing, passed=True)
    done = api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()
    assert done["status"] == "succeeded"
    from sqlalchemy import select

    from strataagent import db
    from strataagent.models import EtchRequest

    with db.session() as s:
        row = s.scalars(select(EtchRequest).where(EtchRequest.uuid == drawing)).one()
        assert done["agent_run_id"] == s.get_one(AuthoringRun, row.authoring_run_id).run_id
    assert done["candidate"]["svg"] == SVG
    assert done["candidate"]["state"] == "candidate_unapproved"
    assert done["live_candidate"] is False
    receipt = {"picture_id": "etch-pic-9", "candidate_id": 4, "svg_sha256": done["candidate"]["svg_sha256"]}
    ok = api.post(f"/api/etch/drawings/{drawing}/consume", json=receipt, headers=AUTH)
    assert ok.status_code == 200
    assert ok.json()["consumed"] is True
    assert api.post(f"/api/etch/drawings/{drawing}/consume", json=receipt, headers=AUTH).status_code == 200
    other = api.post(f"/api/etch/drawings/{drawing}/consume", json={**receipt, "candidate_id": 5}, headers=AUTH)
    assert other.status_code == 400
    assert "different receipt" in other.text
    wrong = api.post(f"/api/etch/drawings/{drawing}/consume", json={**receipt, "svg_sha256": "f" * 64}, headers=AUTH)
    assert wrong.status_code == 400


def test_a_run_that_cost_money_is_never_consumed(api: TestClient):
    drawing = api.post("/api/etch/drawings", json=request_body(), headers=AUTH).json()["id"]
    finish(drawing, passed=True, cost=0.02)
    status = api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()
    receipt = {"picture_id": "p", "candidate_id": 1, "svg_sha256": status["candidate"]["svg_sha256"]}
    assert status["cost_usd"] == 0.02
    assert "cost money" in api.post(f"/api/etch/drawings/{drawing}/consume", json=receipt, headers=AUTH).text


def test_a_run_within_a_requested_cost_ceiling_is_consumed_and_one_over_it_is_not(api: TestClient):
    over = request_body("k-cap", budget={"max_attempts": 2, "max_cost_usd": 0.05})
    drawing = api.post("/api/etch/drawings", json=over, headers=AUTH).json()["id"]
    finish(drawing, passed=True, cost=0.03)
    status = api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()
    receipt = {"picture_id": "p", "candidate_id": 1, "svg_sha256": status["candidate"]["svg_sha256"]}
    assert api.post(f"/api/etch/drawings/{drawing}/consume", json=receipt, headers=AUTH).status_code == 200
    dear = api.post(
        "/api/etch/drawings", json=request_body("k-dear", budget={"max_cost_usd": 0.05}), headers=AUTH
    ).json()["id"]
    finish(dear, passed=True, cost=0.07)
    again = api.get(f"/api/etch/drawings/{dear}", headers=AUTH).json()
    receipt = {"picture_id": "q", "candidate_id": 1, "svg_sha256": again["candidate"]["svg_sha256"]}
    assert (
        "over the request's $0.05 ceiling"
        in api.post(f"/api/etch/drawings/{dear}/consume", json=receipt, headers=AUTH).text
    )


def test_a_cost_ceiling_above_a_dollar_is_refused(api: TestClient):
    response = api.post("/api/etch/drawings", json=request_body("k-big", budget={"max_cost_usd": 5}), headers=AUTH)
    assert response.status_code == 422


def test_a_failed_drawing_retries_within_its_attempts_and_no_further(api: TestClient, started: list[dict[str, Any]]):
    drawing = api.post("/api/etch/drawings", json=request_body(), headers=AUTH).json()["id"]
    assert api.post(f"/api/etch/drawings/{drawing}/retry", json={}, headers=AUTH).status_code == 400  # still running
    finish(drawing, passed=False, status="failed")
    failed = api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()
    assert failed["status"] == "failed"
    assert failed["failure_code"] == "failed"
    retried = api.post(f"/api/etch/drawings/{drawing}/retry", json={}, headers=AUTH)
    assert retried.status_code == 202
    assert retried.json()["attempt"] == 2
    assert len(started) == 2
    finish(drawing, passed=False, status="budget_exhausted")
    assert "used all its attempts" in api.post(f"/api/etch/drawings/{drawing}/retry", json={}, headers=AUTH).text


def test_a_finished_run_whose_candidates_are_not_kept_yet_is_still_running_not_failed(api: TestClient):
    drawing = api.post("/api/etch/drawings", json=request_body(), headers=AUTH).json()["id"]
    finish(drawing, passed=False, finalised=False)  # the agent run ended; the worker has not kept its candidates yet
    assert api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()["status"] == "running"
    finish(drawing, passed=True)
    assert api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()["status"] == "succeeded"


def test_a_done_run_with_no_passing_version_is_a_failure_not_a_candidate(api: TestClient):
    drawing = api.post("/api/etch/drawings", json=request_body(), headers=AUTH).json()["id"]
    finish(drawing, passed=False)
    status = api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()
    assert status["status"] == "failed"
    assert status["failure_code"] == "no_passing_candidate"
    assert status["candidate"] is None


def test_cancel_stops_a_running_drawing_and_an_unknown_one_is_a_404(api: TestClient):
    drawing = api.post("/api/etch/drawings", json=request_body(), headers=AUTH).json()["id"]
    cancelled = api.post(f"/api/etch/drawings/{drawing}/cancel", headers=AUTH)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert api.get("/api/etch/drawings/missing", headers=AUTH).status_code == 404


def test_the_brief_keeps_elements_labels_forbidden_content_and_relations_for_the_judge():
    definition = DrawingDefinition.model_validate(request_body()["definition"])
    kind, brief = compile_brief(definition, authoring_kind="diagram_shapes", look="storybook")
    assert kind.name == "diagram_shapes"
    assert brief["width"] == 256
    assert [e["id"] for e in brief["elements"]] == ["hen"]
    assert "Forbidden: text" in brief["requirements"]
    assert "Relation: hen is left of barn" in brief["requirements"]
    from strataagent.etch.adapter import REALISM

    assert set(REALISM) <= set(
        brief["requirements"]
    )  # the brief is also judged on touching, merged outlines, cropping, plausibility
    assert brief["relations"] == []  # "barn" is no element, so the relation stays a judge criterion
    assert "storybook" in brief["spec"]["style"]
    body = request_body()["definition"]
    body["picture"]["elements"].append({"id": "barn", "what": "a red barn"})
    _, two = compile_brief(DrawingDefinition.model_validate(body), authoring_kind="diagram_svg")
    assert two["relations"][0]["relation"] == "left_of"
    with pytest.raises(ValueError, match="only diagram_svg or diagram_shapes"):
        compile_brief(definition, authoring_kind="round_spec")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"elements": []}, "At least one"),
        ({"elements": [{"id": "a", "what": "x", "extra": 1}]}, "exactly an id and what"),
        ({"elements": [{"id": " ", "what": "x"}]}, "nonempty"),
        ({"elements": [{"id": "a", "what": "x"}, {"id": "a", "what": "y"}]}, "unique"),
        ({"relations": []}, "explicit"),
        ({"relations": [" "]}, "nonempty"),
        ({"canvas": {"width": 10, "height": 256}}, "bounded canvas"),
    ],
)
def test_the_picture_spec_is_bounded(change: dict[str, Any], message: str):
    body = request_body()["definition"]
    body["picture"].update(change)
    with pytest.raises(ValueError, match=message):
        DrawingDefinition.model_validate(body)


def test_a_service_disabled_after_startup_refuses_every_request(api: TestClient):
    write_config(enabled=False)
    response = api.get("/api/etch/drawings/x", headers=AUTH)
    assert response.status_code == 503


def test_a_consumed_drawing_cannot_be_cancelled_or_retried_and_an_unfinished_one_is_not_consumable(api: TestClient):
    drawing = api.post("/api/etch/drawings", json=request_body(), headers=AUTH).json()["id"]
    receipt = {"picture_id": "p", "candidate_id": 1, "svg_sha256": "a" * 64}
    assert "Only a succeeded" in api.post(f"/api/etch/drawings/{drawing}/consume", json=receipt, headers=AUTH).text
    finish(drawing, passed=True)
    sha = api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()["candidate"]["svg_sha256"]
    api.post(f"/api/etch/drawings/{drawing}/consume", json={**receipt, "svg_sha256": sha}, headers=AUTH)
    assert "cannot be cancelled" in api.post(f"/api/etch/drawings/{drawing}/cancel", headers=AUTH).text
    assert "Only a failed or cancelled" in api.post(f"/api/etch/drawings/{drawing}/retry", json={}, headers=AUTH).text


def test_a_non_ascii_authorization_header_is_a_401_not_a_crash(api: TestClient):
    response = api.get("/api/etch/drawings/x", headers={"Authorization": "Bearer caf\xe9".encode("latin-1")})
    assert response.status_code == 401


def test_repeated_relations_and_forbidden_lines_do_not_break_the_brief():
    body = request_body()["definition"]
    body["picture"]["relations"] = ["hen is left of barn", "hen is left of barn"]
    body["picture"]["forbidden"] = ["text", "text"]
    _, brief = compile_brief(DrawingDefinition.model_validate(body), authoring_kind="diagram_svg")
    assert brief["requirements"].count("Forbidden: text") == 1


def test_a_passing_shapes_run_yields_the_svg_it_draws(api: TestClient, started: list[dict[str, Any]]):
    body = request_body("shapes", authoring_kind="diagram_shapes")
    drawing = api.post("/api/etch/drawings", json=body, headers=AUTH).json()["id"]
    assert started[0]["kind"] == "diagram_shapes"
    finish(
        drawing,
        passed=True,
        artifact={
            "shapes": [{"id": "hen", "kind": "rect", "params": {"x": 4, "y": 4, "w": 20, "h": 20}, "fill": "#cc3300"}]
        },
    )
    done = api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()
    assert done["status"] == "succeeded"
    assert done["candidate"]["svg"].startswith("<svg")
    assert "<rect" in done["candidate"]["svg"]


def test_a_concurrent_identical_submission_returns_the_winner_and_stops_its_own_run(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, started: list[dict[str, Any]]
):
    from sqlalchemy import select

    from strataagent import db
    from strataagent.etch.contract import SubmitDrawing
    from strataagent.models import EtchRequest

    original = service._start

    def racing(s: Session, request: SubmitDrawing, config: Any) -> int:
        run_id = original(s, request, config)
        winner = request.model_dump(mode="json")
        with db.session() as other:  # another request commits the same key between our check and our insert
            other.add(
                EtchRequest(
                    uuid="w" * 32,
                    target=request.target,
                    idempotency_key=request.idempotency_key,
                    request_digest=service._digest(service._canonical(winner)),
                    request_json=service._canonical(winner),
                    authoring_kind=request.authoring_kind,
                    created=service._now(),
                    updated=service._now(),
                    authoring_run_id=run_id,
                )
            )
            other.commit()
        return original(s, request, config)

    monkeypatch.setattr(service, "_start", racing)
    response = api.post("/api/etch/drawings", json=request_body("race"), headers=AUTH)
    assert response.status_code == 202
    assert response.json()["id"] == "w" * 32
    with db.session() as s:
        assert len(s.scalars(select(EtchRequest)).all()) == 1


def test_a_look_strata_agent_knows_styles_the_drawing_and_one_it_does_not_changes_nothing_else():
    definition = DrawingDefinition.model_validate(request_body()["definition"])
    _, styled = compile_brief(definition, authoring_kind="diagram_svg", look="child-vivid")
    assert styled["look"] == "child-vivid"
    assert styled["palette"]["ink"]  # the look's colour roles joined the palette
    assert styled["background"] == looks.resolve("child-vivid").ground
    _, lenient = compile_brief(definition, authoring_kind="diagram_svg", look="Kids")
    assert lenient["look"] == "child-vivid"
    _, plain = compile_brief(definition, authoring_kind="diagram_svg", look="noto")  # an imported set: provenance only
    assert plain["look"] == ""
    assert "Look: noto." in plain["spec"]["style"]
    own = request_body()["definition"]
    own["background"] = "#ffeedd"
    _, kept = compile_brief(DrawingDefinition.model_validate(own), authoring_kind="diagram_svg", look="educational")
    assert kept["look"] == "educational"
    assert kept["background"] == "#ffeedd"  # Etch's own background wins over the look's ground


def test_a_verdict_given_in_etch_is_kept_with_the_run_that_drew_the_picture(api: TestClient):
    drawing = api.post("/api/etch/drawings", json=request_body(), headers=AUTH).json()["id"]
    url = f"/api/etch/drawings/{drawing}/verdict"
    approved = {"verdict": "approved", "svg_sha256": "0" * 64}
    assert api.post(url, json=approved).status_code == 401
    early = api.post(url, json=approved, headers=AUTH)
    assert (early.status_code, "Only a succeeded" in early.text) == (400, True)
    finish(drawing, passed=True)
    other = api.post(url, json=approved, headers=AUTH)  # said of a picture this drawing no longer has
    assert (other.status_code, "SVG hash" in other.text) == (400, True)
    seen = api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()["candidate"]["svg_sha256"]
    rejected = {"verdict": "rejected", "svg_sha256": seen}
    assert api.post(url, json=rejected, headers=AUTH).status_code == 422  # a rejection says why
    said = api.post(url, json={**rejected, "reason": "looks_wrong", "note": "two beaks"}, headers=AUTH)
    assert said.status_code == 200, said.text
    run_id = api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()["authoring_run_id"]
    (kept,) = api.get(f"/api/authoring/{run_id}").json()["verdicts"]
    assert (kept["version"], kept["verdict"], kept["reason"], kept["note"], kept["source"]) == (
        1,
        "rejected",
        "looks_wrong",
        "two beaks",
        "etch",
    )
    assert api.post("/api/etch/drawings/nope/verdict", json=approved, headers=AUTH).status_code == 404


def test_an_acp_model_is_queued_for_the_worker_and_takes_no_turn_in_the_request(
    db_env: str, started: list[dict[str, Any]]
):
    from sqlalchemy import select

    from strataagent import db
    from strataagent.server.app import create_app

    write_config(allowed_models=["acp-small"])
    with TestClient(create_app()) as c:
        body = request_body("ka", models={"author": "acp-small", "judge": "acp-small"})
        response = c.post("/api/etch/drawings", json=body, headers=AUTH)
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "running"
    assert started == []
    with db.session() as s:
        run = s.scalars(select(AgentRun)).one()
        saved = s.scalars(select(AuthoringRun)).one()
    assert (run.status, saved.status, saved.run_id) == ("queued", "queued", run.id)


def test_a_drawing_in_a_transparent_look_is_handed_back_without_its_ground(api: TestClient):
    look = {"name": "child-vivid", "title": "Child vivid", "licence": "CC0"}
    body = api.post("/api/etch/drawings", json=request_body("kt", look=look), headers=AUTH).json()
    ground = '<rect data-bg="1" width="256" height="256" fill="#ffffff" />'
    finish(body["id"], passed=True, artifact={"svg": SVG.replace("</svg>", "") + ground + "</svg>"})
    got = api.get(f"/api/etch/drawings/{body['id']}", headers=AUTH).json()
    candidate = got["candidate"]
    assert "data-bg" not in candidate["svg"]
    assert "<svg" in candidate["svg"]
    assert candidate["svg_sha256"] == hashlib.sha256(candidate["svg"].encode()).hexdigest()
    assert candidate["svg_bytes"] == len(candidate["svg"].encode())

    for key, over in (
        ("kp", {"look": {**look, "name": "educational"}}),
        ("kb", {"look": look, "definition": {**request_body()["definition"], "background": "#ff0000"}}),
    ):
        body = api.post("/api/etch/drawings", json=request_body(key, **over), headers=AUTH).json()
        finish(body["id"], passed=True, artifact={"svg": SVG.replace("</svg>", "") + ground + "</svg>"})
        got = api.get(f"/api/etch/drawings/{body['id']}", headers=AUTH).json()
        assert "data-bg" in got["candidate"]["svg"], key


def test_a_look_adds_its_requirements_to_the_brief():
    definition = DrawingDefinition.model_validate(request_body()["definition"])
    _, brief = compile_brief(definition, authoring_kind="diagram_svg", look="child-vivid")
    assert set(looks.LOOKS["child-vivid"].requirements) <= set(brief["requirements"])
    assert not brief["spec"]["style"].startswith("Flat")


def test_a_run_that_passed_nothing_hands_over_its_best_attempt(api: TestClient):
    from sqlalchemy import select

    from strataagent import db
    from strataagent.models import EtchRequest

    body = api.post("/api/etch/drawings", json=request_body("kbest"), headers=AUTH).json()
    finish(body["id"], passed=False, status="blocked")
    with db.session() as s:
        row = s.scalars(select(EtchRequest).where(EtchRequest.uuid == body["id"])).one()
        for version, problems in ((1, 0), (2, 3)):
            s.add(
                AuthoringCandidate(
                    authoring_run_id=row.authoring_run_id,
                    version=version,
                    parent_version=None,
                    artifact_sha256=str(version) * 64,
                    artifact_json=json.dumps({"svg": SVG.replace("</svg>", f"<title>v{version}</title></svg>")}),
                    code_problems=problems,
                    passed=False,
                )
            )
        s.commit()
    got = api.get(f"/api/etch/drawings/{body['id']}", headers=AUTH).json()
    assert (got["status"], got["failure_code"], got["candidate"]["version"]) == ("succeeded", "best_attempt", 1)


STRONG = "strong-author-model"


@pytest.fixture
def grading(db_env: str, started: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from strataagent.server.app import create_app

    write_config(allowed_models=[FREE, JUDGE, STRONG])
    for name, value in (("etch_grade_model", "grader"), ("etch_draft_author", FREE), ("etch_redraw_author", STRONG)):
        monkeypatch.setenv(f"STRATA_AGENT_{name.upper()}", value)
    with TestClient(create_app()) as c:
        yield c


def graded(drawing_id: str, score: int) -> None:
    from sqlalchemy import select

    from strataagent import db
    from strataagent.models import AuthoringReading

    finish(drawing_id, passed=True)
    with db.session() as s:
        cand = s.scalars(select(AuthoringCandidate).order_by(AuthoringCandidate.id.desc())).first()
        assert cand is not None
        s.add(AuthoringReading(candidate_id=cand.id, reader="judge", ok=True, detail_json=json.dumps({"grade": score})))
        s.commit()


def fetch(api: TestClient, drawing: str) -> dict[str, Any]:
    return api.get(f"/api/etch/drawings/{drawing}", headers=AUTH).json()


def test_a_draft_graded_well_is_the_drawing(grading: TestClient, started: list[dict[str, Any]]):
    drawing = grading.post("/api/etch/drawings", json=request_body(), headers=AUTH).json()["id"]
    assert started[0]["brief"]["_grade"] == "grader"
    graded(drawing, 7)
    assert fetch(grading, drawing)["status"] == "succeeded"
    assert len(started) == 1


def test_a_draft_graded_low_is_drawn_again_once_by_the_stronger_author(
    grading: TestClient, started: list[dict[str, Any]]
):
    drawing = grading.post("/api/etch/drawings", json=request_body(), headers=AUTH).json()["id"]
    graded(drawing, 6)
    again = fetch(grading, drawing)
    assert again["status"] == "running"
    assert started[1]["models"] == {"author": STRONG, "judge": JUDGE}
    assert started[1]["brief"]["_single"] is True
    assert "_grade" not in started[1]["brief"]
    finish(drawing, passed=True, artifact={"svg": SVG.replace('width="9"', 'width="8"')})
    done = fetch(grading, drawing)
    assert done["status"] == "succeeded"
    assert 'width="8"' in done["candidate"]["svg"]
    assert done["attempt"] == 1
    assert len(started) == 2


def test_a_draft_that_passed_nothing_is_drawn_again_and_kept_if_that_fails_too(
    grading: TestClient, started: list[dict[str, Any]]
):
    drawing = grading.post("/api/etch/drawings", json=request_body(), headers=AUTH).json()["id"]
    graded(drawing, 3)
    assert fetch(grading, drawing)["status"] == "running"
    finish(drawing, passed=False, status="failed")
    done = fetch(grading, drawing)
    assert done["status"] == "succeeded"
    assert done["candidate"]["svg"] == SVG
    other = grading.post("/api/etch/drawings", json=request_body("k9"), headers=AUTH).json()["id"]
    finish(other, passed=False)
    assert fetch(grading, other)["status"] == "running"
    assert len(started) == 4


def test_only_the_draft_author_is_graded_and_only_with_an_allowed_redraw_author(
    grading: TestClient, started: list[dict[str, Any]]
):
    body = request_body("k2", models={"author": JUDGE, "judge": JUDGE})
    assert grading.post("/api/etch/drawings", json=body, headers=AUTH).status_code == 202
    write_config()  # the redraw author is no longer allowed
    assert grading.post("/api/etch/drawings", json=request_body("k3"), headers=AUTH).status_code == 202
    assert all("_grade" not in call["brief"] for call in started)
