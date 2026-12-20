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

from strataagent import engine, llm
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
    assert len(rebuilt.runtime["redraw_session"].drawing.shapes) == 1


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
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)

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
