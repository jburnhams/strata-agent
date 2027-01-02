from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient
from strata_python.testing import assert_openapi_current

from strataagent import __version__, artifacts, db, settings
from strataagent.server import app as server_app
from strataagent.server.app import create_app

OPENAPI = Path(__file__).parents[2] / "web" / "openapi.json"


def test_the_committed_schema_is_what_the_server_answers():
    assert_openapi_current(create_app, OPENAPI)


def test_landing_page_and_built_static_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, db_env: str):
    monkeypatch.setattr(server_app, "STATIC", str(tmp_path / "no_static"))
    with TestClient(create_app()) as c:
        assert "strata-agent" in c.get("/").text
        assert c.get("/api/health").json()["ok"] is True

    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<h1>built react app</h1>", encoding="utf8")
    (static / "assets" / "main.js").write_text("console.log(1)", encoding="utf8")
    monkeypatch.setattr(server_app, "STATIC", str(static))
    with TestClient(create_app()) as c:
        assert c.get("/").text == '<base href="./"><h1>built react app</h1>'
        assert "console.log(1)" in c.get("/assets/main.js").text
        assert '<base href="../">' in c.get("/runs/42").text
        assert c.get("/api/nope").json() == {"detail": "no such endpoint"}


def test_templates_runs_events_and_artifacts_api(client: TestClient):
    assert client.get("/api/templates").json() == []
    tpl = client.post("/api/templates", json={"name": "vectorise", "description": "Plate trace"}).json()
    assert (tpl["name"], tpl["version"]) == ("vectorise", 1)
    assert client.post("/api/templates", json={"name": "  "}).status_code == 400

    assert client.get("/api/runs").json() == []
    r1 = client.post("/api/runs", json={"initial_user_message": "plate 1", "template_name": "vectorise"}).json()
    r2 = client.post("/api/runs", json={"initial_user_message": "plate 2", "priority": "high"}).json()
    assert r1["status"] == "queued"
    assert client.get(f"/api/runs/{r1['id']}").json()["id"] == r1["id"]
    assert client.get("/api/runs/999").status_code == 404

    page = client.get("/api/runs/page", params={"limit": 1}).json()
    assert [item["id"] for item in page["items"]] == [r2["id"]]
    assert page["next"] == str(r2["id"])
    rest = client.get("/api/runs/page", params={"after": page["next"], "limit": 5}).json()
    assert ([item["id"] for item in rest["items"]], rest["next"]) == ([r1["id"]], None)

    events = client.get(f"/api/runs/{r1['id']}/events").json()
    assert len(events) == 1
    assert events[0]["kind"] == "run_started"
    trace = client.get(f"/api/runs/{r1['id']}/trace")
    assert trace.status_code == 200
    assert "run_started" in trace.text
    transcript = client.get(f"/api/runs/{r1['id']}/transcript")
    assert transcript.status_code == 200
    assert transcript.headers["content-type"].startswith("text/markdown")
    assert f"# Run {r1['id']}" in transcript.text
    assert client.get(f"/api/runs/{r1['id']}/transcript?max_result_chars=-1").status_code == 422
    assert client.get("/api/runs/99999/transcript").status_code == 404

    with db.session() as s:
        ref = artifacts.store_bytes(s, b"SVGDATA", kind="svg", media_type="image/svg+xml")
    assert client.get(f"/api/artifacts/{ref.sha256}").json()["kind"] == "svg"
    raw = client.get(f"/api/artifacts/{ref.sha256}/raw")
    assert raw.status_code == 200
    assert raw.content == b"SVGDATA"
    assert client.get(f"/api/artifacts/{'0' * 64}").status_code == 404

    assert client.delete(f"/api/runs/{r2['id']}").json()["id"] == r2["id"]
    assert client.delete(f"/api/runs/{r2['id']}").status_code == 404
    assert client.delete(f"/api/templates/{tpl['id']}").json()["id"] == tpl["id"]
    assert client.delete(f"/api/templates/{tpl['id']}").status_code == 404

    sys_info = client.get("/api/system").json()
    assert sys_info["version"] == __version__
    assert (sys_info["runs"], sys_info["templates"], sys_info["artifacts"]) == (1, 0, 1)


def test_settings_roundtrip_and_server_main(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    assert client.get("/api/settings").json() == {
        "models_url": "http://127.0.0.1:8366",
        "llm_backend": "strata-models",
        "review_llm_backend": "",
        "acp_models": "*=google-ai-plan/gemini-helium",
        "acp_google_plan": "Google AI Pro",
        "acp_list_prices": "haiku=claude-haiku-5-5-api,sonnet=claude-sonnet-5-5-api,opus=claude-opus-5-5-api,gemini-3.8-flash=gemini-3.8-flash-api,gemini-4-hydrogen=gemini-4-hydrogen-api,gemini-4-neon=gemini-4-neon-api",
        "acp_command": "opencode",
        "acp_agy_command": "agy",
        "acp_claude_command": "claude-agent-acp",
        "acp_codex_command": "codex-acp",
        "acp_groups": settings.SETTINGS.get("acp_groups"),
        "acp_reserve_percent": "10",
        "acp_explore_percent": "2",
        "cache_retention": "claude-*=300",
        "acp_concurrency": "",
        "service_url": "http://127.0.0.1:8360",
        "worker_parallel": "1",
        "worker_review_command": "",
        "default_model": "claude-haiku-5-5-api",
        "default_priority": "normal",
        "review_repos": [],
        "redraw_model": "claude-haiku-5-5-api",
        "redraw_judge_model": "gemini-3.8-flash-api",
        "diagram_model": "free:muse-ember-1.1-api",
        "diagram_judge_model": "free:nemotron-3.5-super-vl-free-opencode",
        "diagram_retrospective_model": "free:muse-ember-1.1-api",
        "diagram_font": "",
        "model_kit_dir": "",
        "model_site_dir": "",
        "model_sandbox": "monty|eryx",
        "sandbox_runner": "auto",
        "review_sandbox_runner": "",
        "story_model": "free:muse-ember-1.1-api",
        "story_judge_model": "free:iceman-contributor-free-opencode-api",
        "story_sanity_model": "free:gemini-3.8-flash-api",
        "lesson_model": "free:muse-ember-1.1-api",
        "lesson_judge_model": "free",
        "lesson_sanity_model": "free:gemini-3.8-flash-api",
        "round_review_model": "free:muse-ember-1.1-api",
        "round_review_solver_model": "free:gemini-3.8-flash-api",
        "retrospective_model": "gemini-3.8-flash-api",
        "cluster_reports": "true",
        "review_retrospect": "true",
        "review_retrospect_model": "free:muse-ember-1.1-api",
        "review_retrospect_per_day": "30",
        "review_retrospect_random": "3",
        "cluster_similarity": "0.85",
        "cluster_merge_similarity": "0.8",
        "cluster_title_model": "claude-haiku-5-5-api",
        "authoring_model": "claude-sonnet-5-5-api",
        "round_spec_review_model": "claude-haiku-5-5-api",
        "round_spec_review_solver_model": "free:nemotron-3.5-super-vl-free-opencode",
        "round_spec_sanity_model": "free:gemini-3.8-flash-api",
        "etch_url": "http://127.0.0.1:8376",
        "etch_one_reply_author": "acp-sonnet-low",
        "authoring_flashtap_dir": "~/code/github/flashtap",
        "authoring_code_mode": "off|python",
        "authoring_report_problem_share": "15",
        "review_model": "small",
        "review_llm_timeout": "1800",
        "stranded_after_s": "3600",
        "review_post": "false",
        "review_settle": "120",
        "review_passes": "1",
        "review_profile": "normal",
        "review_profile_weights": "75,25",
        "review_max_comments": "15",
        "review_large": "true",
        "review_large_max_comments": "none",
        "review_report_findings": "false",
        "review_tool_reveal": "",
        "review_tool_shares": "",
        "review_context_limits": "",
        "review_context_restarts": "0|1",
        "review_context_route": "false",
        "review_split_chars": "0",
        "review_data_model": "small",
        "github_gateway_url": "",
        "review_workers": "12",
        "review_diff_format": "numbered",
        "review_auto_large": "false",
        "review_auto_followup": "false",
        "review_effort_free": "medium",
        "review_effort_paid": "low",
        "review_requested_model": "free",
        "review_details_url": "",
        "review_since": "",
    }
    assert client.put("/api/settings", json={"default_priority": "asap"}).status_code == 400
    assert client.put("/api/settings", json={"default_model": "claude-opus", "default_priority": "high"}).json() == {
        "models_url": "http://127.0.0.1:8366",
        "llm_backend": "strata-models",
        "review_llm_backend": "",
        "acp_models": "*=google-ai-plan/gemini-helium",
        "acp_google_plan": "Google AI Pro",
        "acp_list_prices": "haiku=claude-haiku-5-5-api,sonnet=claude-sonnet-5-5-api,opus=claude-opus-5-5-api,gemini-3.8-flash=gemini-3.8-flash-api,gemini-4-hydrogen=gemini-4-hydrogen-api,gemini-4-neon=gemini-4-neon-api",
        "acp_command": "opencode",
        "acp_agy_command": "agy",
        "acp_claude_command": "claude-agent-acp",
        "acp_codex_command": "codex-acp",
        "acp_groups": settings.SETTINGS.get("acp_groups"),
        "acp_reserve_percent": "10",
        "acp_explore_percent": "2",
        "cache_retention": "claude-*=300",
        "acp_concurrency": "",
        "service_url": "http://127.0.0.1:8360",
        "worker_parallel": "1",
        "worker_review_command": "",
        "default_model": "claude-opus",
        "default_priority": "high",
        "review_repos": [],
        "redraw_model": "claude-haiku-5-5-api",
        "redraw_judge_model": "gemini-3.8-flash-api",
        "diagram_model": "free:muse-ember-1.1-api",
        "diagram_judge_model": "free:nemotron-3.5-super-vl-free-opencode",
        "diagram_retrospective_model": "free:muse-ember-1.1-api",
        "diagram_font": "",
        "model_kit_dir": "",
        "model_site_dir": "",
        "model_sandbox": "monty|eryx",
        "sandbox_runner": "auto",
        "review_sandbox_runner": "",
        "story_model": "free:muse-ember-1.1-api",
        "story_judge_model": "free:iceman-contributor-free-opencode-api",
        "story_sanity_model": "free:gemini-3.8-flash-api",
        "lesson_model": "free:muse-ember-1.1-api",
        "lesson_judge_model": "free",
        "lesson_sanity_model": "free:gemini-3.8-flash-api",
        "round_review_model": "free:muse-ember-1.1-api",
        "round_review_solver_model": "free:gemini-3.8-flash-api",
        "retrospective_model": "gemini-3.8-flash-api",
        "cluster_reports": "true",
        "review_retrospect": "true",
        "review_retrospect_model": "free:muse-ember-1.1-api",
        "review_retrospect_per_day": "30",
        "review_retrospect_random": "3",
        "cluster_similarity": "0.85",
        "cluster_merge_similarity": "0.8",
        "cluster_title_model": "claude-haiku-5-5-api",
        "authoring_model": "claude-sonnet-5-5-api",
        "round_spec_review_model": "claude-haiku-5-5-api",
        "round_spec_review_solver_model": "free:nemotron-3.5-super-vl-free-opencode",
        "round_spec_sanity_model": "free:gemini-3.8-flash-api",
        "etch_url": "http://127.0.0.1:8376",
        "etch_one_reply_author": "acp-sonnet-low",
        "authoring_flashtap_dir": "~/code/github/flashtap",
        "authoring_code_mode": "off|python",
        "authoring_report_problem_share": "15",
        "review_model": "small",
        "review_llm_timeout": "1800",
        "stranded_after_s": "3600",
        "review_post": "false",
        "review_settle": "120",
        "review_passes": "1",
        "review_profile": "normal",
        "review_profile_weights": "75,25",
        "review_max_comments": "15",
        "review_large": "true",
        "review_large_max_comments": "none",
        "review_report_findings": "false",
        "review_tool_reveal": "",
        "review_tool_shares": "",
        "review_context_limits": "",
        "review_context_restarts": "0|1",
        "review_context_route": "false",
        "review_split_chars": "0",
        "review_data_model": "small",
        "github_gateway_url": "",
        "review_workers": "12",
        "review_diff_format": "numbered",
        "review_auto_large": "false",
        "review_auto_followup": "false",
        "review_effort_free": "medium",
        "review_effort_paid": "low",
        "review_requested_model": "free",
        "review_details_url": "",
        "review_since": "",
    }

    runs: list[tuple[str, int, str]] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port, log_level: runs.append((host, port, log_level)))
    server_app.main(["--host", "127.0.0.1", "--port", "8360"])
    assert runs == [("127.0.0.1", 8360, "warning")]
