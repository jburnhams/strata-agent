"""Structural contracts of the SVG-backed artifact kinds, using the real drawing and SVG guards."""

from typing import Any, cast

import pytest
from diagram_support import label, make_brief, rect
from sqlalchemy.orm import Session

from strataagent import engine
from strataagent.authoring import runner, tools
from strataagent.authoring.kind import Kind
from strataagent.authoring.kinds import vectorise
from strataagent.authoring.kinds.diagram_shapes import DIAGRAM_SHAPES

BRIEF = make_brief(font_family="Geist").model_dump()
RECT = {"id": "hen", "kind": "rect", "params": {"x": 10, "y": 10, "w": 20, "h": 20}, "fill": "#f0e0c0"}


def test_structured_drawing_patches_are_transactional() -> None:
    current: Any = {"shapes": []}
    unchanged, problems = DIAGRAM_SHAPES.apply_patch(BRIEF, current, {})
    assert unchanged == current
    assert problems == ["pass 'add', 'edit' and/or 'remove'"]
    unchanged, problems = DIAGRAM_SHAPES.apply_patch(BRIEF, current, {"edit": [{"id": "hen", "dx": 4}]})
    assert unchanged == current
    assert "hen" in problems[0]

    current, problems = DIAGRAM_SHAPES.apply_patch(BRIEF, current, {"add": [RECT]})
    assert not problems
    moved, problems = DIAGRAM_SHAPES.apply_patch(BRIEF, current, {"edit": [{"id": "hen", "params": {"x": 14}}]})
    assert not problems
    assert moved["shapes"][0]["params"]["x"] == 14
    removed, problems = DIAGRAM_SHAPES.apply_patch(BRIEF, moved, {"remove": ["hen"]})
    assert not problems
    assert removed == {"shapes": []}


def test_structured_drawing_checks_and_render_use_the_same_drawing() -> None:
    raw = {"shapes": [RECT]}
    assert DIAGRAM_SHAPES.code_checks(BRIEF, {"shapes": "invalid"})
    complete = [
        rect("barn", 180, 45, 70, 70, "#b04030"),
        rect("hen", 35, 55, 50, 55, "#f0e0c0"),
        label("label_hen", "hen", 36, 138),
        label("label_barn", "barn", 190, 140),
    ]
    assert DIAGRAM_SHAPES.code_checks(BRIEF, {"shapes": complete}) == []
    assert DIAGRAM_SHAPES.canonical(raw).startswith('{"shapes":')
    assert DIAGRAM_SHAPES.render is not None
    png, media = DIAGRAM_SHAPES.render(BRIEF, raw)
    assert png.startswith(b"\x89PNG")
    assert media == "image/png"


def test_vector_configuration_and_svg_validation_fail_loudly() -> None:
    with pytest.raises(ValueError, match="unknown vectorisation arm"):
        vectorise.kind_for_arm(cast("Any", "arm_unknown"))
    assert vectorise.kind_for_arm("arm_c_haiku_direct") is vectorise.VECTORISE_SVG
    assert vectorise.kind_for_arm("arm_h_opus_harness") is vectorise.VECTORISE_SCENE
    with pytest.raises(ValueError, match="is not a direct vectorisation arm"):
        vectorise.arm_for_session(
            runner.new_session(vectorise.VECTORISE_SVG, {"arm": "arm_h_opus_harness"}, {"author": "a"})
        )
    with pytest.raises(ValueError, match="is not a scene vectorisation arm"):
        vectorise.arm_for_session(
            runner.new_session(vectorise.VECTORISE_SCENE, {"arm": "arm_c_haiku_direct"}, {"author": "a"})
        )
    assert vectorise.shape_problems([])
    assert vectorise.shape_problems({"svg": ""}) == ["the SVG document is empty"]
    assert vectorise.shape_problems({"svg": "<script>alert(1)</script>"})
    with pytest.raises(ValueError, match="no dimensions"):
        vectorise.render_png({}, {"svg": '<svg xmlns="http://www.w3.org/2000/svg"/>'})


@pytest.mark.parametrize(
    ("kind", "arm"),
    [
        (vectorise.VECTORISE_SVG, "arm_c_haiku_direct"),
        (vectorise.VECTORISE_SCENE, "arm_g_haiku_harness"),
    ],
)
def test_vector_default_models_use_the_canonical_arm_defaults(kind: Kind, arm: vectorise.v.ArmId) -> None:
    assert kind.default_models() == {"author": vectorise.v.ARM_DEFAULT_MODEL[arm]}


def test_nonterminal_vector_completion_cannot_record_a_result(db_session: Session) -> None:
    run = engine.create_run(
        db_session,
        engine.RunSpec(template_name="test.vector", system_prompt="test", model="test", initial_user_message="test"),
    )
    assert run.status == "queued"
    session = runner.new_session(vectorise.VECTORISE_SVG, {"arm": "arm_c_haiku_direct"}, {"author": "a"})
    vectorise.record_result(db_session, session, run, None)
    assert session.state == {}


def test_rendering_a_direct_vector_submission_uses_its_measured_dimensions() -> None:
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><rect width="4" height="3" fill="#123456"/></svg>'
    png, media = vectorise.render_png({}, {"svg": svg, "width": 4, "height": 3})
    assert png.startswith(b"\x89PNG")
    assert media == "image/png"


def test_vector_scene_dimensions_and_schema_errors_follow_the_serialized_scene() -> None:
    graph = vectorise.v.scene.SceneGraph(width=4, height=3)
    svg = vectorise.v.scene.compile_scene_to_svg(graph)
    assert vectorise.shape_problems({"svg": svg, "scene": "not a scene"})
    artifact = {"svg": svg, "scene": graph.model_dump(mode="json")}
    png, media = vectorise.render_png({}, artifact)
    assert png.startswith(b"\x89PNG")
    assert media == "image/png"


def test_vector_replay_requires_the_referenced_source_item(db_session: Session, tmp_path: Any) -> None:
    session = runner.new_session(vectorise.VECTORISE_SVG, {"item_id": 987654}, {"author": "a"})
    ctx = vectorise.ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    with pytest.raises(KeyError, match="no vectorisation item"):
        tools.build_tool_group(session, ctx)


def test_bad_structural_patch_does_not_destroy_an_existing_drawing() -> None:
    initial = {"shapes": [RECT]}
    unchanged, errors = DIAGRAM_SHAPES.apply_patch(BRIEF, initial, {"edit": [{}]})
    assert unchanged == initial
    assert errors
    invalid = {**RECT, "fill": "not-a-colour"}
    unchanged, errors = DIAGRAM_SHAPES.apply_patch(BRIEF, initial, {"add": [invalid]})
    assert unchanged == initial
    assert errors
