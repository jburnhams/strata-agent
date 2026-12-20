"""The agentic harness's `propose_baseline` tool: it runs one of the deterministic specialist backends served by
strata-models over MCP and records a *measured observation* of the controller the agent has to beat, never a scene
mutation. potrace and the network are faked here (unit tests run no external processes)."""

import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw
from strata_python.svg import render

from strataagent.vectorise import agent_harness as ah
from strataagent.vectorise import metrics, scene
from strataagent.vectorise.agent_harness import VectorSession


def _plate(path):
    im = Image.new("RGB", (96, 64), (240, 238, 232))
    ImageDraw.Draw(im).rectangle((12, 10, 84, 54), outline=(20, 20, 20), width=4)
    im.save(path)
    return str(path)


def _fake_result(svg_path: str):
    return SimpleNamespace(
        text=f'<vectorise job="job-1" model="vectorise-hybrid" engine="hybrid-select" width="96" height="64" out="{svg_path}"/>'
    )


def _session(tmp_path, monkeypatch):
    # A tiny source artifact + session, the same shape the harness gets from a run.
    source = tmp_path / "source.png"
    Image.new("RGB", (96, 64), (240, 238, 232)).save(source)
    source_bytes = source.read_bytes()
    import hashlib

    sha = hashlib.sha256(source_bytes).hexdigest()
    # Minimal VectorSession: score_and_track needs source_png/width/height/best_*.
    vs = VectorSession(
        item_id=1,
        item_name="plate",
        source_png=source_bytes,
        source_sha256=sha,
        width=96,
        height=64,
        policy="clean",
        regions=[],
        proposals={},
        current=scene.SceneGraph(version=1, width=96, height=64, components=[]),
        history=[],
        best_svg="",
        best_rendered=render.render_svg_to_png("<svg xmlns='http://www.w3.org/2000/svg' width='96' height='64'/>"),
        best_metrics=metrics.compute_metrics(
            source_bytes,
            "<svg xmlns='http://www.w3.org/2000/svg' width='96' height='64'/>",
            render.render_svg_to_png("<svg xmlns='http://www.w3.org/2000/svg' width='96' height='64'/>"),
        ),
    )
    return vs, sha


class _FakeMcpClient:
    def __init__(self, url, **kw):
        self.url = url
        self.calls = []

    def list_tools(self):
        return []

    def call_tool(self, name, args, **kw):
        self.calls.append((name, args))
        assert name == "vectorise_image"
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="64"><rect width="96" height="64" fill="#ffffff"/></svg>'
        p = Path(args["image"]).parent / "baseline.svg"
        p.write_text(svg, encoding="utf-8")
        return _fake_result(str(p))


def _ctx(tmp_path, vs, db_session):
    # A run always has its database session and its run row: the handler stores its render and diff artifacts through both.
    from strataagent.models import AgentRun
    from strataagent.tools import ToolContext

    run = AgentRun(
        template_name="vectorise",
        template_version=1,
        status="running",
        priority="high",
        model="test",
        spec_json="{}",
        state_json="{}",
        resolved_model=None,
        pending_llm_job_id=None,
        parent_run_id=None,
        pipeline_run_id=None,
        stage_name=None,
    )
    db_session.add(run)
    db_session.commit()
    return ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path / "artifacts")


def test_propose_baseline_records_a_measured_observation_and_does_not_mutate_the_scene(
    monkeypatch, tmp_path, db_session
):
    vs, _sha = _session(tmp_path, monkeypatch)
    before = vs.current.version
    fake = _FakeMcpClient("http://example/mcp")
    monkeypatch.setattr("strataagent.vectorise.agent_harness.mcp_client.McpHttpClient", lambda url, **kw: fake)
    monkeypatch.setattr("strataagent.settings.models_url", lambda: "http://example:8366")

    # Reach the handler by building the group and pulling it out of domain_specs.
    group = ah.build_harness_tool_group(vs)
    spec = next(spec for spec, _ov in group._by_public_name.values() if spec.name == "propose_baseline")
    res = spec.handler(_ctx(tmp_path, vs, db_session), {"engine": "hybrid-select"})
    assert res.is_error is False
    assert json.loads(res.text)["baseline"] == "hybrid-select"
    assert "metrics" in json.loads(res.text)
    assert vs.current.version == before  # observation only: the agent's scene is untouched
    assert "hybrid-select" in vs.baselines
    assert fake.calls
    assert fake.calls[0][1]["model"] == "vectorise-hybrid"
    assert res.image_refs
    assert len(res.image_refs) == 2


def test_propose_baseline_rejects_an_unknown_engine(monkeypatch, tmp_path, db_session):
    vs, _ = _session(tmp_path, monkeypatch)
    monkeypatch.setattr("strataagent.settings.models_url", lambda: "http://example:8366")
    group = ah.build_harness_tool_group(vs)
    spec = next(spec for spec, _ov in group._by_public_name.values() if spec.name == "propose_baseline")
    res = spec.handler(_ctx(tmp_path, vs, db_session), {"engine": "potrace"})
    assert res.is_error is True
    assert "Unknown baseline engine" in res.text


def test_propose_baseline_reports_an_unreachable_service(monkeypatch, tmp_path, db_session):
    vs, _ = _session(tmp_path, monkeypatch)
    monkeypatch.setattr("strataagent.settings.models_url", lambda: "http://example:8366")

    class _Boom:
        def __init__(self, *a, **k):
            pass

        def list_tools(self):
            raise RuntimeError("connection refused")

    monkeypatch.setattr("strataagent.vectorise.agent_harness.mcp_client.McpHttpClient", _Boom)
    group = ah.build_harness_tool_group(vs)
    spec = next(spec for spec, _ov in group._by_public_name.values() if spec.name == "propose_baseline")
    res = spec.handler(_ctx(tmp_path, vs, db_session), {"engine": "hatch-field"})
    assert res.is_error is True
    assert "MCP call to 'vectorise-hatch' failed" in res.text
    assert "Is the service running" in res.text
