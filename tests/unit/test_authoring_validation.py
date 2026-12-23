"""Small correctness cases for role validation, replay refusal and tool-result normalization."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from diagram_support import make_brief
from sqlalchemy.orm import Session as DbSession

import strataagent.authoring.kinds  # noqa: F401 - registers production kinds for standalone collection
from strataagent import engine
from strataagent.authoring import diagnostics, runner, svg_tools
from strataagent.authoring.kind import KINDS, Kind, ReaderContext, register
from strataagent.authoring.session import Session as AuthoringSession
from strataagent.tools import ToolContext, ToolResult, ToolSpec
from strataagent.vectorise import agent_harness, sweep

MODEL_KIND = KINDS["story"]
TOOL_KIND = Kind(
    name="test_legacy_adapter_validation",
    system_prompt="test legacy adapter behavior",
    criteria=[],
    shape_problems=lambda a: [] if isinstance(a, dict) and isinstance(a.get("text"), str) else ["must be text"],
)


@dataclass
class LegacyArtifact:
    value: dict[str, Any]


def legacy_binding(sess: AuthoringSession, artifact: LegacyArtifact, handler: Any) -> ToolSpec:
    def sync(state: LegacyArtifact, new: Any) -> None:
        state.value = new if isinstance(new, dict) else {}

    spec = ToolSpec(
        name="legacy_change",
        description="Change the real minimal legacy test artifact.",
        parameters={"type": "object", "properties": {}},
        handler=handler,
    )
    return svg_tools.bind_task_tools(sess, artifact, sync, lambda state: state.value, [spec], "legacy")[0].spec


def test_invalid_model_assignments_and_an_empty_artifact_do_not_start() -> None:
    with pytest.raises(ValueError, match="name the author"):
        runner.check_models(MODEL_KIND, {})
    with pytest.raises(ValueError, match="sanity"):
        runner.check_models(MODEL_KIND, {"author": "a", "judge": "j"})
    sess = AuthoringSession(kind=MODEL_KIND, brief={}, models={"author": "a"})
    assert "Nothing has been written yet" in sess.gate()[0]


def test_an_unknown_svg_tool_group_is_rejected(db_session: DbSession, tmp_path: Path) -> None:
    brief = {**make_brief().model_dump(), "_tool_groups": "future-unknown-group"}
    sess = AuthoringSession(kind=KINDS["diagram_svg"], brief=brief, models={"author": "a", "judge": "j"})
    with pytest.raises(ValueError, match="Unknown SVG model tool groups: future-unknown-group"):
        svg_tools.raw_svg_tools(sess)


def test_specialist_selection_exposes_only_the_declared_extra_tool_group() -> None:
    brief = {**make_brief().model_dump(), "_tool_groups": ["specialist_part"]}
    sess = AuthoringSession(kind=KINDS["diagram_svg"], brief=brief, models={"author": "a", "judge": "j"})
    binding = svg_tools.raw_svg_tools(sess)[-1]
    assert binding.spec.name == "specialist_part"
    assert binding.group == "svg-model"
    assert not binding.replay
    assert binding.replay_recorded is None


def test_an_authoring_tools_request_requires_a_live_db_session(db_session: DbSession, tmp_path: Path) -> None:
    run = engine.create_run(db_session, engine.RunSpec(model="m", system_prompt="s", initial_user_message="hi"))
    db_session.expunge(run)
    with pytest.raises(RuntimeError, match="must be attached to a session"):
        runner.tools_for_run(run, root=tmp_path)


def test_rebuilding_does_not_silently_lose_a_reader_source(db_session: DbSession, tmp_path: Path) -> None:
    brief = make_brief().model_dump()
    spec = engine.RunSpec(
        model="m",
        system_prompt="s",
        initial_user_message="hi",
        context={
            "workload": "authoring",
            "kind": "diagram_svg",
            "brief": brief,
            "models": {"author": "a", "judge": "j"},
            "sources": [{"name": "rubric", "sha256": "missing-referenced-source"}],
        },
    )
    run = engine.create_run(db_session, spec)
    with pytest.raises(KeyError):
        runner.rebuild_session(run, spec, db_session, root=tmp_path)


def test_rebuilding_refuses_a_changed_tool_surface(db_session: DbSession, tmp_path: Path) -> None:
    brief = make_brief().model_dump()
    spec = engine.RunSpec(
        model="m",
        system_prompt="s",
        initial_user_message="hi",
        context={
            "workload": "authoring",
            "kind": "diagram_svg",
            "brief": brief,
            "models": {"author": "a", "judge": "j"},
            "tool_groups": ["different-to-the-active-kind"],
        },
    )
    run = engine.create_run(db_session, spec)
    with pytest.raises(RuntimeError, match="tool configuration changed"):
        runner.rebuild_session(run, spec, db_session, root=tmp_path)


def test_a_non_json_verdict_is_not_a_recorded_pass() -> None:
    assert runner._recorded_detail("unexpected plain text") == {}
    assert runner._recorded_detail('["not", "an", "object"]') == {}


def test_ungrounded_or_done_complaints_do_not_drive_a_stall() -> None:
    assert diagnostics.complaint_of({"done": "yes", "worst_part": "everything"}) == ""
    assert diagnostics.complaint_of({"ignored_complaint": True, "worst_part": "unrelated"}) == ""
    assert diagnostics.complaint_of({}) == ""
    assert not diagnostics.same_complaint("missing the tail", "not missing the tail")


def test_legacy_tool_results_report_current_revision_metadata(db_session: DbSession, tmp_path: Path) -> None:
    sess = AuthoringSession(kind=TOOL_KIND, brief={}, models={"author": "test"})
    legacy = LegacyArtifact({})

    def legacy_call(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        legacy.value = {"text": "a valid legacy change"}
        return ToolResult(text='{"version": 999, "approved_version": 999, "unchanged": 7}')

    spec = legacy_binding(sess, legacy, legacy_call)
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    result = spec.handler(ctx, {})
    assert not result.is_error
    data = json.loads(result.text)
    assert data["version"] == sess.version
    assert data["approved_version"] == 0
    assert data["unchanged"] == 7


def test_legacy_json_that_is_not_an_object_is_returned_unchanged(db_session: DbSession, tmp_path: Path) -> None:
    sess = AuthoringSession(kind=TOOL_KIND, brief={}, models={"author": "test"})
    legacy = LegacyArtifact({})

    def legacy_call(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        legacy.value = {"text": "a valid legacy change"}
        return ToolResult(text='[{"version": 999}]')

    spec = legacy_binding(sess, legacy, legacy_call)
    result = spec.handler(ToolContext(session=db_session, run_id=0, artifact_root=tmp_path), {})
    assert not result.is_error
    assert result.text == '[{"version": 999}]'


def test_specialist_tool_uses_the_real_model_boundary_and_fitting_without_changing_artifact(
    db_session: DbSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from strataagent.diagrams import specialist

    calls: list[tuple[str, dict[str, Any], dict[str, Any]]] = []

    def fake_model(role: str, params: dict[str, Any], app: str, **kwargs: Any) -> dict[str, Any]:
        calls.append((role, params, kwargs))
        return {
            "svg": (
                '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24">'
                '<rect x="1" y="1" width="10" height="10" fill="#112233" />'
                "<text>the specialist's unwanted text</text></svg>"
            )
        }

    monkeypatch.setattr(specialist, "runner", lambda: fake_model)
    brief = {**make_brief().model_dump(), "_tool_groups": ["specialist_part"]}
    sess = AuthoringSession(kind=KINDS["diagram_svg"], brief=brief, models={"author": "a", "judge": "j"})
    binding = svg_tools.raw_svg_tools(sess)[-1]
    args = {"request": "a red barn with a door", "id": "hen", "box": {"x": 10, "y": 14, "width": 128, "height": 256}}
    result = binding.spec.handler(ToolContext(session=db_session, run_id=0, artifact_root=tmp_path), args)
    assert not result.is_error
    body = json.loads(result.text)
    assert body["shapes"] == 1
    assert body["xml"].startswith("<g")
    assert 'id="hen"' in body["xml"]
    assert "<text>" not in body["xml"]
    assert "<rect" in body["xml"]
    assert sess.artifact is None
    assert binding.replay_recorded is None
    assert not binding.replay
    assert binding.spec.read_only
    assert len(calls) == 1
    role, params, options = calls[0]
    assert role == specialist.ROLE
    assert params["width"] == 128
    assert params["height"] == 256
    assert params["prompt"] == "a red barn with a door"
    assert options["model"] is None


def test_specialist_rejects_bad_arguments_without_calling_a_model(db_session: DbSession, tmp_path: Path) -> None:
    from strataagent.diagrams import specialist

    def must_not_call() -> Any:
        raise AssertionError("malformed arguments must not reach the model service")

    brief = {**make_brief().model_dump(), "_tool_groups": ["specialist_part"]}
    sess = AuthoringSession(kind=KINDS["diagram_svg"], brief=brief, models={"author": "a", "judge": "j"})
    binding = svg_tools.raw_svg_tools(sess)[-1]
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    from unittest.mock import patch

    with patch.object(specialist, "runner", must_not_call):
        for args in [
            {},
            {"request": "hen", "id": "hen", "box": None},
            {"request": "hen", "id": "hen", "box": {"width": 0, "height": 10}},
            {"request": "hen", "id": "hen", "box": {"x": 0, "y": 0, "width": 0, "height": 10}},
            {"request": "hen", "id": "hen", "box": {"x": 0, "y": 0, "width": 20, "height": -1}},
        ]:
            result = binding.spec.handler(ctx, args)
            assert result.is_error
    assert sess.artifact is None


def test_a_malformed_specialist_result_is_refused_without_changing_the_artifact(
    db_session: DbSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from strataagent.diagrams import specialist

    monkeypatch.setattr(specialist, "runner", lambda: lambda *args, **kwargs: {"svg": "not XML"})
    brief = {**make_brief().model_dump(), "_tool_groups": ["specialist_part"]}
    sess = AuthoringSession(kind=KINDS["diagram_svg"], brief=brief, models={"author": "a", "judge": "j"})
    binding = svg_tools.raw_svg_tools(sess)[-1]
    args = {"request": "hen", "id": "hen", "box": {"x": 0, "y": 0, "width": 32, "height": 32}}
    result = binding.spec.handler(ToolContext(session=db_session, run_id=0, artifact_root=tmp_path), args)
    assert result.is_error
    assert "could not draw" in result.text
    assert sess.artifact is None


def _old_vector(db: DbSession, root: Path) -> tuple[Any, Any, Any]:
    item = next(i for i in sweep.seed_starter_corpus(db, root=root) if i.name == "circle_and_arc")
    row = db.get_one(agent_harness.VectorItem, item.id)
    return item, row, agent_harness.start_vector_session(db, row, policy="clean", root=root)


def test_old_vector_engine_and_source_arguments_are_validated(db_session: DbSession, tmp_path: Path) -> None:
    from strataagent.vectorise import agent_harness

    _item, _row, baseline = _old_vector(db_session, tmp_path)
    run = engine.create_run(db_session, engine.RunSpec(model="m", system_prompt="s", initial_user_message="vector"))
    tools = agent_harness.build_harness_tool_group(baseline)
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    assert tools.execute(ctx, "propose_baseline", {"engine": "unknown"}).is_error

    good_sha = baseline.source_sha256
    baseline.source_sha256 = "incorrect-source-digest"
    mismatch = tools.execute(ctx, "propose_baseline", {"engine": "hatch-field"})
    assert mismatch.is_error
    assert "does not match" in mismatch.text
    baseline.source_sha256 = good_sha

    assert tools.execute(ctx, "inspect_scene", {"sort_by": "unsupported"}).is_error
    assert tools.execute(ctx, "inspect_scene", {"offset": "not-an-integer"}).is_error
    assert tools.execute(ctx, "inspect_scene", {"limit": "not-an-integer"}).is_error
    limited = tools.execute(ctx, "inspect_scene", {"limit": 1, "offset": -5})
    assert not limited.is_error
    assert len(json.loads(limited.text)["regions"]) <= 1
    assert tools.execute(ctx, "rollback", {"version": "invalid-version"}).is_error
    assert tools.execute(ctx, "detect_hatching", {"region_id": ["missing-region"]}).is_error


def test_a_caller_cannot_supply_an_artifact_session_for_another_kind(db_session: DbSession, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="belongs to another kind"):
        runner.run_authoring(
            db_session,
            MODEL_KIND,
            {"subject": "a different task"},
            models={"author": "a", "judge": "j", "sanity": "s"},
            llm_client=object(),  # a wrong-kind session must be rejected before a client is used
            artifact_session=AuthoringSession(kind=TOOL_KIND, brief={}, models={"author": "a"}),
            root=tmp_path,
        )


def test_a_candidate_cannot_be_adopted_into_another_authoring_run(db_session: DbSession) -> None:
    from strataagent.authoring import candidates

    first = AuthoringSession(kind=TOOL_KIND, brief={}, models={"author": "test"})
    first.set_artifact({"text": "first"})
    first.record_if_passed()
    saved, candidates_by_version = candidates.save_run(
        db_session, first, run_id=None, status="done", models={"author": "test"}
    )
    second = AuthoringSession(kind=TOOL_KIND, brief={}, models={"author": "test"})
    second.set_artifact({"text": "second"})
    other, _ = candidates.save_run(db_session, second, run_id=None, status="done", models={"author": "test"})
    with pytest.raises(ValueError, match="belongs to another run"):
        candidates.choose(db_session, other.id, candidates_by_version[1], by="reviewer", adoption="must not happen")
    assert saved.passed_candidate_id == candidates_by_version[1]


def test_invalid_svg_and_structured_artifacts_cannot_be_judged() -> None:
    from strataagent.authoring.kinds import diagram_shapes, diagram_svg

    brief = make_brief().model_dump()
    checked = diagram_svg.code_checks(brief, {"svg": "not a document"})
    assert checked
    assert all(where == "svg" for where, _message in checked)
    rc = ReaderContext(tool=None, client=None)
    with pytest.raises(ValueError, match=r"[Ss][Vv][Gg]"):
        diagram_svg.judge_reader(brief, {"svg": "not a document"}, "model-stub", None, rc)
    with pytest.raises(ValueError, match=r"[Ss]hape"):
        diagram_shapes.judge_reader(brief, {"shapes": ["not-a-shape"]}, "model-stub", None, rc)


def test_normalised_and_negated_complaints_do_not_false_match() -> None:
    assert diagnostics.same_complaint("rough edges around cat", "rough edges around the cat")
    assert not diagnostics.same_complaint("", "rough edges")
    assert not diagnostics.same_complaint("needs a tail", "does not need a tail")
    assert diagnostics.normalise_complaint("Rough_[left], DOORS!") == "rough_[left] doors"
    assert diagnostics.complaint_of({"worst_element": "cat", "worst_part": "rough edges"}) == "cat rough edges"


def test_a_specialist_result_that_is_too_large_is_refused(
    db_session: DbSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from strataagent.diagrams import specialist

    path = "M 0 0 L 1 1 " * 800
    monkeypatch.setattr(
        specialist,
        "runner",
        lambda: lambda *args, **kwargs: {"svg": f'<svg xmlns="http://www.w3.org/2000/svg"><path d="{path}" /></svg>'},
    )
    brief = {**make_brief().model_dump(), "_tool_groups": ["specialist_part"]}
    sess = AuthoringSession(kind=KINDS["diagram_svg"], brief=brief, models={"author": "a", "judge": "j"})
    binding = svg_tools.raw_svg_tools(sess)[-1]
    args = {"request": "hen", "id": "hen", "box": {"x": 0, "y": 0, "width": 32, "height": 32}}
    result = binding.spec.handler(ToolContext(session=db_session, run_id=0, artifact_root=tmp_path), args)
    assert result.is_error
    assert "too large" in result.text
    assert sess.artifact is None


def test_baseline_service_failure_is_reported_and_temp_input_is_removed(
    db_session: DbSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from strataagent import mcp_client

    captured: list[Path] = []

    class UnavailableClient:
        def list_tools(self) -> None:
            return None

        def call_tool(self, _name: str, arguments: dict[str, Any], max_wait_s: float) -> Any:
            del max_wait_s
            captured.append(Path(str(arguments["image"])))
            raise RuntimeError("service unavailable")

    monkeypatch.setattr(mcp_client, "McpHttpClient", lambda *args, **kwargs: UnavailableClient())
    _item, _row, baseline = _old_vector(db_session, tmp_path)
    tools = agent_harness.build_harness_tool_group(baseline)
    result = tools.execute(
        ToolContext(session=db_session, run_id=0, artifact_root=tmp_path), "propose_baseline", {"engine": "hatch-field"}
    )
    assert result.is_error
    assert "service unavailable" in result.text
    assert captured
    assert all(not path.exists() for path in captured)
    assert baseline.baselines == {}


def test_baseline_service_missing_or_unreadable_svg_path_is_not_a_candidate(
    db_session: DbSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import dataclass

    from strataagent import mcp_client

    @dataclass
    class Response:
        text: str

    class ResponseClient:
        def __init__(self, text: str) -> None:
            self.text = text

        def list_tools(self) -> None:
            return None

        def call_tool(self, _name: str, arguments: dict[str, Any], max_wait_s: float) -> Response:
            del max_wait_s
            assert Path(str(arguments["image"])).exists()
            return Response(self.text)

    for text in ("no path in this answer", 'out="missing-baseline-artifact.svg"'):
        monkeypatch.setattr(mcp_client, "McpHttpClient", lambda *args, _text=text, **kwargs: ResponseClient(_text))
        _item, _row, baseline = _old_vector(db_session, tmp_path)
        tools = agent_harness.build_harness_tool_group(baseline)
        result = tools.execute(
            ToolContext(session=db_session, run_id=0, artifact_root=tmp_path),
            "propose_baseline",
            {"engine": "hatch-field"},
        )
        assert result.is_error
        assert baseline.baselines == {}


def test_recorded_section_with_invalid_svg_is_not_committed(db_session: DbSession, tmp_path: Path) -> None:
    from strataagent.diagrams import sections

    brief = make_brief().model_dump()
    sess = AuthoringSession(kind=KINDS["diagram_svg"], brief=brief, models={"author": "a", "judge": "j"})
    assert sections.recorded_parts('{"applied": [[{"id": "broken", "xml": "not XML"}]]}') == [
        [{"id": "broken", "xml": "not XML"}]
    ]
    ctx = ToolContext(session=db_session, run_id=0, artifact_root=tmp_path)
    result = svg_tools._replay_sections(
        sess,
        ctx,
        {},
        {"text": '{"applied": [[{"id": "broken", "xml": "not XML"}]]}'},
    )
    assert result.is_error
    assert "could not be applied" in result.text
    assert "one element" in result.text
    assert sess.artifact is None
    assert sess.candidates == []


def test_duplicate_kinds_and_repeat_readers_without_context_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace

    original = KINDS["diagram_svg"]
    monkeypatch.setitem(KINDS, "diagram_svg", original)
    with pytest.raises(ValueError, match="already registered"):
        register(replace(original, system_prompt="a different kind"))
    assert KINDS["diagram_svg"] is original
    reader = replace(original.readers[0], repeat_reask=True, wants_context=False)
    with pytest.raises(ValueError, match="needs ReaderContext"):
        register(Kind(name="invalid-reader-contract", system_prompt="", criteria=[], mode="gate", readers=[reader]))
    assert "invalid-reader-contract" not in KINDS


def test_vector_tools_cannot_start_without_the_prepared_domain() -> None:
    from strataagent.authoring.kinds.vectorise import shape_problems, vector_tools

    sess = AuthoringSession(
        kind=KINDS["vectorise_scene"], brief={"item_id": 1}, models={"author": "test", "judge": "test"}
    )
    with pytest.raises(RuntimeError, match="must be initialised"):
        vector_tools(sess)
    assert shape_problems({"svg": None})


def test_a_listing_readers_complaints_are_its_reasons_for_refusing():
    listed = diagnostics.complaints_of(lambda v: (v["ok"], v["why"]))
    assert listed(
        {"ok": False, "why": ["Major: the prompt names the answer (r1)", "", "structure score 0.71, below 0.9"]}
    ) == ["major the prompt names the answer r1"]
    assert listed({"ok": True, "why": ["a doubt"]}) == []
    assert listed({"ok": False, "completed": False, "why": ["the reviewer did not finish"]}) is None


def test_a_lesson_readers_own_faults_are_not_complaints_and_its_problems_are_told_apart():
    from strataagent.authoring.kinds import lesson

    why = [
        "the judge did not read claim c2",
        "the judge read a claim twice: c1",
        "the judge read example e1 twice",
        "claim c3 has no status",
        "the wrong version of c1 has no arguable or silly reading",
        "the judge did not say whether the lesson teaches the skill",
    ]
    real = "claim c1 is contradicted: penguins do not fly"
    assert lesson.judge_complaints({"_gate": {"ok": False, "why": [*why, real]}}) == [
        diagnostics.normalise_complaint(real)
    ]
    assert lesson.judge_complaints({"_gate": {"ok": False, "why": why}}) is None  # it says nothing of the lesson
    assert lesson.judge_complaints({"_gate": {"ok": True, "why": []}}) == []
    flags = dict.fromkeys(("makes_sense", "language_clear", "safe", "unambiguous"), True)
    wrong = {**flags, "facts_true": False, "verdict": "fail"}
    assert lesson.sanity_complaints({**wrong, "problems": ["Whales are not fish."]}) == ["whales are not fish"]
    assert len(lesson.sanity_complaints({**wrong, "problems": []})) == 1  # the flag, when it names nothing
    assert lesson.sanity_complaints({**flags, "facts_true": True, "verdict": "pass", "problems": ["a doubt"]}) == []


def test_each_complaint_is_counted_on_its_own():
    counts = diagnostics.recount([], ["the hat is upside down", "the prompt names the answer"])
    assert counts == [("the hat is upside down", 0), ("the prompt names the answer", 0)]
    counts = diagnostics.recount(counts, ["the prompt still names the answer", "a new fault"])
    assert dict(counts) == {"the prompt still names the answer": 1, "a new fault": 0}
    counts = diagnostics.recount(counts, ["the prompt still names the answer"])
    assert counts == [("the prompt still names the answer", 2)]
    # two alike complaints do not both inherit one history, and the exact words have the first claim to it
    near, same = "the prompt still names the right answer", "the prompt still names the answer"
    assert dict(diagnostics.recount(counts, [near, same])) == {same: 3, near: 0}


@pytest.mark.parametrize("name", ["round_spec", "round_template", "story", "lesson"])
def test_every_listing_kind_follows_its_readers_complaints(name: str):
    from strataagent.authoring import kinds  # noqa: F401 - registers them
    from strataagent.authoring.kind import KINDS

    assert all(r.complaints is not None for r in KINDS[name].readers)
