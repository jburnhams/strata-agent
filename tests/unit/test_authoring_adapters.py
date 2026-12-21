"""Behavior of the shared legacy-to-authoring tool adapter at its revision boundary."""

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from strataagent.authoring import runner, svg_tools, tools
from strataagent.authoring.kind import Kind
from strataagent.authoring.session import Session
from strataagent.tools import ToolContext, ToolResult, ToolSpec

ADAPTER_KIND = Kind(
    name="test_adapter_boundary",
    system_prompt="change an artifact",
    criteria=[],
    shape_problems=lambda a: [] if isinstance(a, dict) and isinstance(a.get("text"), str) else ["must be text"],
)


@dataclass
class LegacyArtifact:
    """The smallest real legacy-state shape the adapter uses: its artifact text lives outside the common Session."""

    value: dict[str, Any]


def sync(state: LegacyArtifact, artifact: Any) -> None:
    state.value = artifact if isinstance(artifact, dict) else {}


def artifact_of(state: LegacyArtifact) -> Any:
    return state.value


def session() -> Session:
    return Session(kind=ADAPTER_KIND, brief={}, models={"author": "test"})


def bind(sess: Session, state: LegacyArtifact, handler: Any, *, read_only: bool = False) -> ToolSpec:
    return svg_tools.bind_task_tools(
        sess,
        state,
        sync,
        artifact_of,
        [
            ToolSpec(
                name="change",
                description="change the legacy artifact",
                parameters={"type": "object", "properties": {}},
                handler=handler,
                read_only=read_only,
            )
        ],
        "test-group",
    )[0].spec


def test_failed_or_invalid_legacy_changes_do_not_create_candidates(db_session: Any, tmp_path: Any) -> None:
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    sess, state = session(), LegacyArtifact({"text": "old"})
    sess.set_artifact(state.value)

    def refuse(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        return ToolResult(text="refused by the legacy task", is_error=True)

    before = bind(sess, state, refuse)
    assert before.handler(ctx, {}).is_error
    assert state.value == {"text": "old"}
    assert (sess.version, len(sess.candidates)) == (1, 1)

    def invalid(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        state.value = {"bad": "shape"}
        return ToolResult(text="handled")

    invalid_handler = bind(sess, state, invalid)
    before_candidates = list(sess.candidates)
    result = invalid_handler.handler(ctx, {})
    assert result.is_error
    assert result.text == "Error: must be text"
    assert (state.value, sess.artifact, sess.version) == ({"text": "old"}, {"text": "old"}, 1)
    assert sess.candidates == before_candidates


def test_successful_legacy_result_variants_share_one_revision_transaction(db_session: Any, tmp_path: Any) -> None:
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    sess, state = session(), LegacyArtifact({})

    def change(text: str, result: str) -> ToolSpec:
        def handler(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
            state.value = {"text": text}
            return ToolResult(text=result)

        return bind(sess, state, handler)

    special = change("first", "non-JSON result").handler(ctx, {})
    assert not special.is_error
    assert sess.version == 1
    assert special.text == "non-JSON result"
    structured = change("second", '{"version": 0, "approved_version": 0}').handler(ctx, {})
    assert structured.text == '{"version": 2, "approved_version": 0}'
    malformed = change("third", '{"unterminated":').handler(ctx, {})
    assert malformed.text == '{"unterminated":'
    assert sess.version == 3
    assert sess.candidates[-1].produced_by == "change"
    sequence = change("fourth", "[1, 2]").handler(ctx, {})
    assert sequence.text == "[1, 2]"
    assert sess.version == 4


def test_recording_readers_and_an_empty_selected_section_do_not_create_revisions(
    db_session: Any, tmp_path: Any
) -> None:
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    sess, state = session(), LegacyArtifact({"text": "unchanged"})
    sess.set_artifact(state.value)

    def read(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        return ToolResult(text='{"note": "inspection"}')

    result = bind(sess, state, read, read_only=True).handler(ctx, {})
    assert not result.is_error
    assert (sess.version, len(sess.candidates)) == (1, 1)

    from strataagent.authoring.kinds.diagram_svg import DIAGRAM_SVG

    empty = runner.new_session(
        DIAGRAM_SVG, {"title": "blank diagram", "requirements": ["Draw a barn"]}, {"author": "test"}
    )
    result = svg_tools._replay_sections(empty, ctx, {"sections": []}, {"text": '{"applied": []}'})
    assert not result.is_error
    assert empty.version == 0
    assert empty.candidates == []


def test_replay_filters_private_brief_metadata_and_reports_invalid_briefs(db_session: Any, tmp_path: Any) -> None:
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    from strataagent.authoring.kinds.diagram_svg import DIAGRAM_SVG

    private = runner.new_session(
        DIAGRAM_SVG,
        {
            "title": "blank diagram",
            "requirements": ["Draw a barn"],
            "_tool_groups": ["svg", "svg-model"],
            "_sources": {"curriculum": "private tool metadata is not part of a diagram brief"},
        },
        {"author": "test"},
    )
    result = svg_tools._replay_sections(
        private,
        ctx,
        {"sections": []},
        {
            "text": json.dumps(
                {
                    "applied": [
                        [
                            {
                                "id": "barn",
                                "xml": '<g id="barn"><rect x="10" y="10" width="20" height="20" fill="#f0e0c0" /></g>',
                            }
                        ]
                    ]
                }
            )
        },
    )
    assert not result.is_error
    assert private.version == 1
    assert private.artifact is not None
    assert 'id="barn"' in private.artifact["svg"]

    malformed = runner.new_session(
        DIAGRAM_SVG,
        {"title": "blank diagram", "requirements": ["Draw a barn"], "width": "unbounded"},
        {"author": "test"},
    )
    rejected = svg_tools._replay_sections(malformed, ctx, {"sections": []}, {"text": '{"applied": []}'})
    assert rejected.is_error
    assert "DiagramBrief" in rejected.text
    assert malformed.candidates == []


def test_adapter_initialization_rejects_a_kind_that_requires_a_real_tool_context() -> None:
    def prepare(_sess: Session, _ctx: ToolContext) -> None:
        return None

    kind = Kind(
        name="test_adapter_context_required",
        system_prompt="initialize",
        criteria=[],
        prepare_session=prepare,
    )
    sess = Session(kind=kind, brief={}, models={"author": "test"})
    with pytest.raises(ValueError, match="needs a tool context"):
        tools.build_tool_group(sess)


def test_a_render_error_does_not_discard_the_valid_draft(db_session: Session, tmp_path: Path):
    def failing_preview(_brief: Any, _artifact: Any) -> tuple[bytes, str]:
        raise OSError("optional preview unavailable")

    kind = replace(ADAPTER_KIND, name="test_unavailable_preview", render=failing_preview)
    sess = Session(kind=kind, brief={}, models={"author": "test"})
    tools_group = tools.build_tool_group(sess)
    context = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    result = tools_group.execute(context, "write", {"artifact": {"text": "a valid draft"}})
    assert not result.is_error
    assert sess.artifact == {"text": "a valid draft"}
    assert len(sess.candidates) == 1
    assert sess.candidates[0].artifact == {"text": "a valid draft"}
