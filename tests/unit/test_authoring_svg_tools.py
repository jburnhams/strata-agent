"""Selected SVG tool groups: the legacy handlers now go through the same revision ledger as write/edit."""

import datetime
import json
from pathlib import Path
from typing import Any

import pytest
from diagram_support import make_brief
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import artifacts, engine, llm
from strataagent.authoring import runner, tools
from strataagent.authoring.kind import KINDS
from strataagent.authoring.kinds.diagram_shapes import DIAGRAM_SHAPES
from strataagent.authoring.kinds.diagram_svg import DIAGRAM_SVG
from strataagent.authoring.kinds.redraw import REDRAW
from strataagent.models import AgentRun, AuthoringCandidate, RunEvent
from strataagent.tools import ToolContext

NS = 'xmlns="http://www.w3.org/2000/svg"'
GOOD = (
    f"<svg {NS}>"
    '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>'
    '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'
    '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'
    '<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text>'
    "</svg>"
)
BRIEF = make_brief(font_family="Instrument Sans").model_dump()
MODELS = {"author": "a", "judge": "j"}


def test_svg_starter_shapes_and_reference_tools_are_selected_from_the_kind(db_session: Session, tmp_path: Path):
    k = KINDS["diagram_svg"]
    s = runner.new_session(k, BRIEF, MODELS)
    group = tools.build_tool_group(s)
    names = {entry["function"]["name"] for entry in group.advertised_schemas()}
    assert {"get_svg", "set_part", "render", "compare", "lint", "measure"} <= names
    assert "write" in names
    assert "edit" in names
    assert "specialist_part" not in names  # a measured alternative, not silently a default
    row = engine.create_run(
        db_session,
        engine.RunSpec(template_name="test.svg", system_prompt="Draw", model="test", initial_user_message="test"),
    )
    ctx = ToolContext(session=db_session, run_id=row.id, artifact_root=tmp_path)
    result = group.execute(ctx, "write", {"artifact": {"svg": GOOD}})
    assert not result.is_error
    part = group.execute(
        ctx,
        "set_part",
        {"id": "hen", "xml": '<g id="hen"><rect x="41" y="80" width="40" height="40" fill="#f0e0c0"/></g>'},
    )
    assert not part.is_error
    assert s.version == 2
    assert s.candidates[-1].produced_by == "set_part"
    assert 'x="41"' in s.artifact["svg"]
    read_back = json.loads(group.execute(ctx, "get_svg", {}).text)
    assert read_back["version"] == 2
    assert read_back["svg"] == s.artifact["svg"]


class Scripted:
    def __init__(self, steps: list[list[llm.LlmToolCall]]):
        self.steps = list(steps)

    def complete(self, _request: llm.LlmRequest) -> llm.LlmResponse:
        return llm.LlmResponse(tool_calls=self.steps.pop(0))

    def submit_async(self, _request: llm.LlmRequest) -> int:
        raise AssertionError("this test is synchronous")

    def poll_async(self, _job_id: int) -> llm.LlmResponse | None:
        return None


def _call(name: str, arguments: dict[str, Any]) -> llm.LlmToolCall:
    return llm.LlmToolCall(id=name, name=name, arguments=arguments)


def _done(kind: str, criteria: list[str]) -> llm.LlmToolCall:
    return _call(
        "Complete",
        {
            "status": "done",
            "summary": "finished",
            "criteria": [{"criterion": c, "status": "met", "evidence": "render and reader"} for c in criteria],
        },
    )


def _approve(_brief: Any, _artifact: Any, _model: str, _approved: Any, _rc: Any) -> dict[str, Any]:
    return {"ok": True, "verdict": "better", "done": "yes", "worst_part": "", "reason": "the draft is good"}


def test_structured_diagram_operations_record_and_replay_candidates(db_session: Session, tmp_path: Path):
    res, art = runner.run_authoring(
        db_session,
        DIAGRAM_SHAPES,
        BRIEF,
        models=MODELS,
        llm_client=Scripted(
            [
                [
                    _call(
                        "add_shape",
                        {
                            "id": "barn",
                            "kind": "rect",
                            "params": {"x": 170, "y": 40, "w": 100, "h": 80},
                            "fill": "#b04030",
                        },
                    )
                ],
                [
                    _call(
                        "add_shape",
                        {
                            "id": "hen",
                            "kind": "rect",
                            "params": {"x": 40, "y": 80, "w": 40, "h": 40},
                            "fill": "#f0e0c0",
                        },
                    )
                ],
                [_call("edit_shape", {"id": "hen", "dx": 1})],
                [
                    _call(
                        "add_shape",
                        {
                            "shapes": [
                                {
                                    "id": "hen_label",
                                    "kind": "text",
                                    "params": {"x": 40, "y": 140, "size": 14, "text": "hen"},
                                    "fill": "#202020",
                                },
                                {
                                    "id": "barn_label",
                                    "kind": "text",
                                    "params": {"x": 190, "y": 140, "size": 14, "text": "barn"},
                                    "fill": "#202020",
                                },
                            ]
                        },
                    )
                ],
                [_call("judge", {})],
                [_done(DIAGRAM_SHAPES.name, DIAGRAM_SHAPES.criteria_of(BRIEF))],
            ]
        ),
        reader_fns={"judge": _approve},
        root=tmp_path,
    )
    assert art is not None
    assert [(c.version, c.produced_by) for c in res_candidates(db_session, res)] == [
        (1, "add_shape"),
        (2, "add_shape"),
        (3, "edit_shape"),
        (4, "add_shape"),
    ]
    rebuilt = runner.rebuild_session(
        db_session.get_one(AgentRun, res.run.id),
        engine.RunSpec.model_validate_json(db_session.get_one(AgentRun, res.run.id).spec_json),
        db_session,
    )
    assert rebuilt.artifact == art
    assert [(s["id"], s["offset"]) for s in art["shapes"]] == [
        ("barn", [0.0, 0.0]),
        ("hen", [1.0, 0.0]),
        ("hen_label", [0.0, 0.0]),
        ("barn_label", [0.0, 0.0]),
    ]


def res_candidates(db: Session, res: Any) -> list[Any]:
    return list(
        db.scalars(
            select(AuthoringCandidate)
            .where(AuthoringCandidate.authoring_run_id == res.authoring_run_id)
            .order_by(AuthoringCandidate.version)
        )
    )


def test_reference_tracing_starts_a_candidate_and_replays_without_LLMs(db_session: Session, tmp_path: Path):
    source = tmp_path / "sheet.png"
    Image.new("RGB", (120, 80), "#336699").save(source)
    brief = {"image": str(source), "brief": "a blue sheet", "criteria": ["A blue sheet fills the frame"]}
    res, art = runner.run_authoring(
        db_session,
        REDRAW,
        brief,
        models=MODELS,
        llm_client=Scripted(
            [
                [_call("trace_parts", {"parts": [{"id": "ground", "box": [0, 0, 120, 80], "how": "plain"}]})],
                [_call("judge", {})],
                [_done(REDRAW.name, REDRAW.criteria_of(brief))],
            ]
        ),
        reader_fns={"judge": _approve},
        root=tmp_path,
    )
    assert art is not None
    assert len(art["shapes"]) == 1
    assert art["shapes"][0]["kind"] == "rect"
    assert art["shapes"][0]["fill"] == "#336699"
    run = db_session.get_one(AgentRun, res.run.id)
    assert engine.RunSpec.model_validate_json(run.spec_json).context["tool_groups"] == ["reference"]
    rebuilt = runner.rebuild_session(run, engine.RunSpec.model_validate_json(run.spec_json), db_session)
    assert rebuilt.artifact == art
    assert len(rebuilt.state["redraw"].drawing.shapes) == 1


def test_recorded_section_replays_without_a_model_client(db_session: Session, tmp_path: Path):
    brief = {
        **BRIEF,
        "_tool_groups": ["draw_section"],
        "_start_xml": '<g id="draft"><rect width="300" height="120" fill="#fff"/></g>',
    }
    context = {"workload": "authoring", "kind": "diagram_svg", "brief": brief, "models": MODELS}
    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="test.svg-section",
            system_prompt="Draw",
            model="test",
            initial_user_message="test",
            context=context,
        ),
    )
    parent = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    session = runner.new_session(DIAGRAM_SVG, brief, MODELS)
    group = tools.build_tool_group(session)
    recording = json.dumps(
        {
            "applied": [
                [
                    {
                        "id": "barn",
                        "xml": '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>',
                    }
                ]
            ]
        }
    )
    call = {"id": "s1", "name": "draw_section", "arguments": {"sections": [{"name": "Barn", "ids": ["barn"]}]}}
    db_session.flush()
    seq = 1
    for kind, payload in [
        ("tool_call", call),
        ("tool_result", {"id": "s1", "is_error": False, "text": recording}),
    ]:
        db_session.add(
            RunEvent(
                run_id=run.id,
                seq=seq,
                kind=kind,
                payload_json=json.dumps(payload),
                created=datetime.datetime.now(datetime.UTC),
            )
        )
        seq += 1
    db_session.flush()
    rebuilt = runner.rebuild_session(
        run, engine.RunSpec.model_validate_json(run.spec_json), db_session, client=None, root=tmp_path
    )
    assert rebuilt.candidates[0].produced_by == "starter"
    assert rebuilt.candidates[1].produced_by == "draw_section"
    assert rebuilt.artifact["svg"].count('<rect id="barn"') == 1
    # A live section is never faked or delegated to another provider: with no client, the existing mechanism refuses it.
    assert group.get_spec("draw_section").handler(parent, call["arguments"]).is_error


def test_unknown_svg_tool_groups_are_refused(db_session: Session, tmp_path: Path):
    session = runner.new_session(DIAGRAM_SVG, {**BRIEF, "_tool_groups": ["unknown"]}, MODELS)
    with pytest.raises(ValueError, match="Unknown SVG model tool groups"):
        tools.build_tool_group(session, ToolContext(session=db_session, run_id=0, artifact_root=tmp_path))


def test_live_section_commits_before_subsequent_reads(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from strataagent.diagrams import sections

    session = runner.new_session(DIAGRAM_SVG, {**BRIEF, "_tool_groups": ["draw_section"]}, MODELS)
    session.client = Scripted([])
    group = tools.build_tool_group(session)
    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="test.live-svg-section",
            system_prompt="draw",
            model="test",
            initial_user_message="draw",
            context={"workload": "authoring", "kind": DIAGRAM_SVG.name, "brief": session.brief, "models": MODELS},
        ),
    )
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)

    def child_result(*_args: Any, **_kwargs: Any) -> list[Any]:
        # The paid child is external to this tool handler; existing section tests run its real authoring path.
        return [
            sections.SectionOutcome(
                name="Barn",
                child_run_id=None,
                status="done",
                parts=[("barn", '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>')],
            )
        ]

    monkeypatch.setattr(sections, "run_sections", child_result)
    result = group.execute(ctx, "draw_section", {"sections": [{"name": "Barn", "ids": ["barn"]}]})
    assert not result.is_error, result.text
    assert session.version == 1
    assert [candidate.produced_by for candidate in session.candidates] == ["draw_section"]
    assert '<rect id="barn"' in session.artifact["svg"]
    shown = json.loads(group.execute(ctx, "get_svg", {}).text)
    assert session.artifact["svg"] == shown["svg"]
    assert shown["version"] == 1


def test_bad_recorded_sections_and_unavailable_models_make_no_common_revision(db_session: Session, tmp_path: Path):
    session = runner.new_session(DIAGRAM_SVG, {**BRIEF, "_tool_groups": ["draw_section"]}, MODELS)
    group = tools.build_tool_group(session)
    session.set_artifact({"svg": GOOD})
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    args = {"sections": [{"name": "Barn", "ids": ["barn"]}]}
    invalid = session.recorded_tools["draw_section"](ctx, args, {"text": "not JSON"})
    assert invalid.is_error
    assert session.version == 1
    malformed = json.dumps({"applied": [[{"id": "barn", "xml": "unterminated"}]]})
    invalid = session.recorded_tools["draw_section"](ctx, args, {"text": malformed})
    assert invalid.is_error
    assert session.version == 1
    assert session.artifact == {"svg": GOOD}
    assert group.execute(ctx, "draw_section", args).is_error
    assert session.version == 1


@pytest.mark.parametrize(
    ("name", "args", "fails"),
    [
        ("get_svg", {}, False),
        ("list_parts", {}, False),
        (
            "set_part",
            {"id": "barn", "xml": '<rect id="barn" x="30" y="30" width="20" height="20" fill="#b04030"/>'},
            False,
        ),
        ("remove_part", {"ids": ["not-a-real-part"]}, True),
        ("render", {}, False),
        ("compare", {}, False),
        ("lint", {}, False),
        ("measure", {}, False),
    ],
)
def test_the_full_selected_raw_svg_surface(
    db_session: Session, tmp_path: Path, name: str, args: dict[str, Any], fails: bool
):
    session = runner.new_session(DIAGRAM_SVG, BRIEF, MODELS)
    session.set_artifact({"svg": GOOD})
    group = tools.build_tool_group(session)
    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="test.svg-surface", system_prompt="test", model="test", initial_user_message="test"
        ),
    )
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    response = group.execute(ctx, name, args)
    assert response.is_error is fails, response.text
    assert session.version == (2 if name == "set_part" and not fails else 1)
    assert session.artifact["svg"]


def test_reference_colours_and_positions_read_the_actual_reference(db_session: Session, tmp_path: Path):
    picture = tmp_path / "reference.png"
    Image.new("RGB", (120, 80), "#336699").save(picture)
    brief = {"image": str(picture), "brief": "blue paper", "criteria": ["blue paper fills the frame"]}
    session = runner.new_session(REDRAW, brief, MODELS)
    group = tools.build_tool_group(session)
    run = engine.create_run(
        db_session,
        engine.RunSpec(template_name="test.reference", system_prompt="test", model="test", initial_user_message="test"),
    )
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    specs = {entry["function"]["name"]: entry["function"]["parameters"] for entry in group.advertised_schemas()}
    assert {"sample_colour", "check_positions"} <= specs.keys()
    for name, args in [
        ("colours", {}),
        ("sample_colour", {"x": 0, "y": 0}),
        ("check_positions", {"items": [{"id": "paper", "x": 0, "y": 0}]}),
    ]:
        result = group.execute(ctx, name, args)
        assert not result.is_error, result.text


def test_a_malformed_recorded_section_fails_rebuild_instead_of_changing_approved_history(
    db_session: Session, tmp_path: Path
):
    import datetime

    from strataagent.models import RunEvent

    brief = {**BRIEF, "_tool_groups": ["draw_section"]}
    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="test.section.replay",
            system_prompt="test",
            model="test",
            initial_user_message="test",
            context={"workload": "authoring", "kind": "diagram_svg", "brief": brief, "models": MODELS},
        ),
    )
    for seq, kind, payload in [
        (1, "tool_call", {"id": "s1", "name": "draw_section", "arguments": {}}),
        (2, "tool_result", {"id": "s1", "is_error": False, "text": "not JSON"}),
    ]:
        db_session.add(
            RunEvent(
                run_id=run.id,
                seq=seq,
                kind=kind,
                payload_json=json.dumps(payload),
                created=datetime.datetime.now(datetime.UTC),
            )
        )
    db_session.flush()
    with pytest.raises(RuntimeError, match="recorded draw_section"):
        runner.rebuild_session(run, engine.RunSpec.model_validate_json(run.spec_json), db_session, root=tmp_path)


def test_an_svg_first_draft_starts_the_shared_artifact_ledger() -> None:
    from strataagent.authoring import svg_tools
    from strataagent.authoring.session import Session as AuthoringSession

    first_draft = (
        f'<g {NS} id="draft"><rect id="draft__sketch" x="10" y="10" width="20" height="20" fill="#202020" /></g>'
    )
    authoring = AuthoringSession(kind=KINDS["diagram_svg"], brief={**BRIEF, "_start_xml": first_draft}, models=MODELS)
    assert not any("starter" in candidate.produced_by for candidate in authoring.candidates)
    svg_tools.raw_svg_tools(authoring)
    assert authoring.artifact is not None
    assert "draft__sketch" in authoring.artifact["svg"]
    assert authoring.version == 1
    assert authoring.candidates[0].produced_by == "starter"


def test_structured_drawing_compiles_and_renders_through_the_kind() -> None:
    artifact = {
        "shapes": [{"id": "hen", "kind": "rect", "params": {"x": 10, "y": 10, "w": 20, "h": 20}, "fill": "#f0e0c0"}]
    }
    data, media_type = DIAGRAM_SHAPES.render(BRIEF, artifact)
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    assert media_type == "image/png"


def test_large_recorded_sections_rebuild_from_the_spilled_result_not_truncated_text(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from strataagent.diagrams import sections

    brief = {**BRIEF, "_tool_groups": ["draw_section"]}
    session = runner.new_session(DIAGRAM_SVG, brief, MODELS, reader_fns={"judge": _approve})
    session.client = Scripted([])
    group = tools.build_tool_group(session)
    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="test.large-svg-section",
            system_prompt="draw",
            model="test",
            initial_user_message="draw",
            context={
                "workload": "authoring",
                "kind": DIAGRAM_SVG.name,
                "brief": brief,
                "models": MODELS,
                "tool_groups": list(session.selected_groups),
            },
        ),
    )

    def section_results(*_args: Any, **_kwargs: Any) -> list[Any]:
        return [
            sections.SectionOutcome(
                name="Barn and hen",
                child_run_id=None,
                status="done",
                parts=[
                    (
                        "barn",
                        '<g id="barn"><rect x="170" y="40" width="100" height="80" fill="#b04030"/><title>'
                        + "barn " * 350
                        + "</title></g>",
                    ),
                    (
                        "hen",
                        '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/><title>'
                        + "hen " * 350
                        + "</title></g>",
                    ),
                ],
            )
        ]

    monkeypatch.setattr(sections, "run_sections", section_results)
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    args = {"sections": [{"name": "Barn and hen", "ids": ["barn", "hen"]}]}
    actual = group.execute(ctx, "draw_section", args)
    assert not actual.is_error, actual.text
    assert session.version == 1
    assert session.artifact["svg"].count('<g id="barn">') == 1
    assert session.artifact["svg"].count('<g id="hen">') == 1
    assert len(actual.text) > engine.TOOL_TEXT_EVENT_CHARS

    tool_outputs = [
        ref for ref in actual.artifacts if ref.kind == "tool_output" and ref.meta.get("tool") == "draw_section"
    ]
    assert len(tool_outputs) == 1
    full = tool_outputs[0]
    (stored,) = [
        row
        for row in db_session.query(artifacts.Artifact).filter_by(produced_by_run_id=run.id).all()
        if row.sha256 == full.sha256
    ]
    assert stored.kind == "tool_output"
    stored_bytes = artifacts.read_bytes(db_session, full.sha256, root=tmp_path)[1].decode()
    assert [part["id"] for group in json.loads(stored_bytes)["applied"] for part in group] == ["barn", "hen"]
    assert len(stored_bytes) > engine.TOOL_TEXT_EVENT_CHARS


def test_engine_bounded_events_replay_large_sections_without_repeating_model_calls(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from strataagent.diagrams import sections

    monkeypatch.setattr(
        sections,
        "run_sections",
        lambda *_args, **_kwargs: [
            sections.SectionOutcome(
                name="barn",
                child_run_id=None,
                status="done",
                parts=[
                    (
                        "barn",
                        '<g id="barn"><rect width="40" height="40" fill="#b04030"/><title>'
                        + "barn " * 350
                        + "</title></g>",
                    )
                ],
            ),
            sections.SectionOutcome(
                name="hen",
                child_run_id=None,
                status="done",
                parts=[
                    (
                        "hen",
                        '<g id="hen"><rect width="40" height="40" fill="#f0e0c0"/><title>'
                        + "hen " * 350
                        + "</title></g>",
                    )
                ],
            ),
        ],
    )
    brief = {**BRIEF, "_tool_groups": ["draw_section"]}
    authored = runner.new_session(DIAGRAM_SVG, brief, MODELS, reader_fns={"judge": _approve})
    authored.client = Scripted([])
    group = tools.build_tool_group(authored)
    spec = engine.RunSpec(
        template_name="test.large-section",
        system_prompt="draw",
        model="test",
        initial_user_message="draw",
        context={
            "workload": "authoring",
            "kind": "diagram_svg",
            "brief": brief,
            "models": MODELS,
            "tool_groups": list(authored.selected_groups),
        },
    )
    run = engine.create_run(db_session, spec)
    client = Scripted(
        [[_call("draw_section", {"sections": [{"name": "barn", "ids": ["barn"]}, {"name": "hen", "ids": ["hen"]}]})]]
    )
    engine.step_run(db_session, run.id, tools=group, llm_client=client, artifact_root=tmp_path)
    assert authored.version == 2
    original = authored.artifact

    persisted = next(
        json.loads(event.payload_json)
        for event in db_session.scalars(select(RunEvent).where(RunEvent.run_id == run.id)).all()
        if event.kind == "tool_result" and json.loads(event.payload_json).get("name") == "draw_section"
    )
    assert len(persisted["text"]) <= engine.TOOL_TEXT_EVENT_CHARS + 1
    assert not persisted["text"].startswith('{"applied":')
    spilled = [artifacts.read_bytes(db_session, sha, root=tmp_path) for sha in persisted["artifacts"]]
    text, data = next((ref, body) for ref, body in spilled if ref.meta.get("tool") == "draw_section")
    assert text.produced_by_run_id == run.id
    assert len(data) > engine.TOOL_TEXT_EVENT_CHARS
    assert [part["id"] for group in json.loads(data)["applied"] for part in group] == ["barn", "hen"]

    monkeypatch.setattr(
        sections,
        "run_sections",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("no section composition on replay")),
    )
    rebuilt = runner.rebuild_session(run, spec, db_session, client=None, root=tmp_path)
    assert rebuilt.artifact == original
    assert [c.produced_by for c in rebuilt.candidates] == ["draw_section", "draw_section"]


def test_missing_full_output_artifact_is_a_replay_error_not_a_fake_draft(db_session: Session, tmp_path: Path):
    session = runner.new_session(DIAGRAM_SVG, {**BRIEF, "_tool_groups": ["draw_section"]}, MODELS)
    tools.build_tool_group(session)
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    result = session.recorded_tools["draw_section"](
        ctx,
        {},
        {"text": '<artifact kind="tool_output">truncated</artifact>…', "artifacts": ["f" * 64]},
    )
    assert result.is_error
    assert "no artifact" in result.text
    assert session.artifact is None
    assert session.candidates == []


@pytest.mark.parametrize("foreign_provenance", ["tool", "run"])
def test_section_replay_refuses_an_artifact_from_another_tool_or_run(
    db_session: Session, tmp_path: Path, foreign_provenance: str
):
    brief = {**BRIEF, "_tool_groups": ["draw_section"]}
    session = runner.new_session(DIAGRAM_SVG, brief, MODELS)
    tools.build_tool_group(session)
    original = engine.create_run(
        db_session, engine.RunSpec(model="test", system_prompt="test", initial_user_message="test")
    )
    other = engine.create_run(
        db_session, engine.RunSpec(model="test", system_prompt="test", initial_user_message="test")
    )
    full_text = json.dumps(
        {
            "applied": [
                [
                    {
                        "id": "barn",
                        "xml": '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>',
                    }
                ]
            ]
        }
    )
    stored = artifacts.store_text(
        db_session,
        full_text,
        kind="tool_output",
        media_type="application/json",
        produced_by_run_id=other.id if foreign_provenance == "run" else original.id,
        meta={"tool": "another_tool" if foreign_provenance == "tool" else "draw_section"},
        root=tmp_path,
    )
    outcome = session.recorded_tools["draw_section"](
        ToolContext(session=db_session, run_id=original.id, artifact_root=tmp_path),
        {},
        {"text": "<artifact>truncated event text</artifact>…", "artifacts": [stored.sha256]},
    )
    assert outcome.is_error
    assert session.artifact is None
    assert session.candidates == []


def test_reused_svg_and_shape_sessions_keep_domain_state_and_sync_latest_artifacts(db_session: Session, tmp_path: Path):
    from strataagent.authoring import svg_tools

    run = engine.create_run(db_session, engine.RunSpec(model="test", system_prompt="test", initial_user_message="test"))
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)

    raw = runner.new_session(DIAGRAM_SVG, BRIEF, MODELS)
    svg_tools.raw_svg_tools(raw)
    legacy_svg = raw.state["svg_source_session"]
    group = tools.build_tool_group(raw)
    assert not group.execute(ctx, "write", {"artifact": {"svg": GOOD}}).is_error
    second = svg_tools.raw_svg_tools(raw)
    assert raw.state["svg_source_session"] is legacy_svg
    assert json.loads(group.get_spec("get_svg").handler(ctx, {}).text)["svg"] == GOOD
    assert second

    structured = runner.new_session(DIAGRAM_SHAPES, BRIEF, MODELS)
    svg_tools.diagram_shape_tools(structured)
    legacy_shapes = structured.state["diagram_shape_session"]
    shape_group = tools.build_tool_group(structured)
    artifact = {
        "shapes": [{"id": "hen", "kind": "rect", "params": {"x": 10, "y": 10, "w": 20, "h": 20}, "fill": "#f0e0c0"}]
    }
    assert not shape_group.execute(ctx, "write", {"artifact": artifact}).is_error
    svg_tools.diagram_shape_tools(structured)
    assert structured.state["diagram_shape_session"] is legacy_shapes
    listed = shape_group.get_spec("list_shapes").handler(ctx, {}).text
    assert "hen" in listed
