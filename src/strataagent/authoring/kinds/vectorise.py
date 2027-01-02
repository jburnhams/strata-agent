"""Agentic vectorisation on the shared authoring lifecycle, with its scene graph kept as domain state.

The original vectorise harness owns region masks, proposals, metrics and final corpus records. This kind owns the
artifact/replay grammar around it. There is no second-model claim here: direct SVG submissions and metric-best scenes
are explicitly deterministic/benchmark results, distinct from the approved drawings of other kinds.
"""

import json
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from sqlalchemy.orm import Session as DbSession
from strata_python.svg import guard as svg_guard
from strata_python.svg import render

from strataagent import clients, engine
from strataagent.authoring import runner
from strataagent.authoring.kind import Kind, ToolBinding, no_hiding, register
from strataagent.authoring.session import Session as AuthoringSession
from strataagent.authoring.svg_tools import bind_task_tools
from strataagent.models import AgentRun, VectorItem
from strataagent.tools import ToolContext
from strataagent.vectorise import agent_harness as v

DIRECT_PROMPT = (
    "You are reconstructing a scanned illustration as a compact, pure-vector SVG. "
    "Call submit_svg with a valid <svg> document (no scripts, no embedded images), inspect the metrics, "
    "and then call Complete. Use InspectImage(region=...) to zoom into fine detail if needed, Read/Grep for "
    "any offloaded artifact stubs, and ReportProblem if a tool behaves unexpectedly or lacks a capability you need."
)
SCENE_PROMPT = (
    "You are guiding a deterministic vectorisation harness. Prefer compact geometric primitives over "
    "dense contours when fidelity meets policy. Use inspect_scene, propose_reconstructions, split_region "
    "(to separate touching strokes at skeleton junctions), classify_residuals, apply_candidate, and rollback, "
    "then call Complete. Use InspectImage(region=...) to zoom into fine detail on the source/render/diff artifacts, "
    "Read/Grep for any offloaded artifact stubs, and ReportProblem whenever a tool behaves unexpectedly or lacks a "
    "capability you need. Its calls are deterministic region operations on the common candidate ledger."
)
SVG_CRITERION = "A valid pure-vector SVG has been submitted and rendered via submit_svg."
SCENE_CRITERION = "Current scene is valid pure-vector SVG and best feasible reconstruction is retained."
DIRECT_ARMS = {"arm_c_haiku_direct", "arm_d_opus_direct"}
SCENE_ARMS = {"arm_g_haiku_harness", "arm_h_opus_harness"}


def arm_for_session(sess: AuthoringSession) -> v.ArmId:
    """Validate the persisted kind/arm combination before an adapter binds its tools."""
    return _arm(sess)


def _arm(sess: AuthoringSession) -> v.ArmId:
    arm = str(
        sess.brief.get("arm") or ("arm_c_haiku_direct" if sess.kind.name == "vectorise_svg" else "arm_g_haiku_harness")
    )
    if sess.kind.name == "vectorise_svg" and arm not in DIRECT_ARMS:
        raise ValueError(f"{arm} is not a direct vectorisation arm")
    if sess.kind.name == "vectorise_scene" and arm not in SCENE_ARMS:
        raise ValueError(f"{arm} is not a scene vectorisation arm")
    return cast(v.ArmId, arm)


def _vector(sess: AuthoringSession, ctx: ToolContext) -> v.VectorSession:
    vs = cast(v.VectorSession | None, sess.state.get("vector_session"))
    if vs is not None:
        return vs
    item_id = int(sess.brief["item_id"])
    item = ctx.session.get(VectorItem, item_id)
    if item is None:
        raise KeyError(f"There is no vectorisation item #{item_id}.")
    policy = cast(v.scene.PolicyName, sess.brief.get("policy", "clean"))
    vs = v.start_vector_session(ctx.session, item, policy=policy, root=ctx.artifact_root)
    sess.state["vector_session"] = vs
    # A scene run starts from the Arm B scene, at the start and again on every rebuild.
    if sess.kind.name == "vectorise_scene" and sess.artifact is None:
        sess.set_artifact(_artifact(vs, direct=False), {"name": "arm_b"}, produced_by="starter")
        sess.record_if_passed()  # as any starter: finishing on it unchanged leaves a passing result
    return vs


def _opening(sess: AuthoringSession) -> tuple[str, list[str]]:
    """The source picture, which the brief names only by its item: a run queued over HTTP has nothing else to see it by."""
    vs = cast(v.VectorSession, sess.state["vector_session"])
    text = f"\nSource picture: '{vs.item_name}' ({vs.width}x{vs.height}, policy={vs.policy}), ref artifact://{vs.source_sha256}."
    return text, [vs.source_sha256]


def _artifact(vs: v.VectorSession, *, direct: bool) -> dict[str, Any]:
    return {
        "svg": vs.best_svg if direct else v.scene.compile_scene_to_svg(vs.current),
        "source_sha256": vs.source_sha256,
        "width": vs.width,
        "height": vs.height,
        **({} if direct else {"scene": vs.current.model_dump(mode="json")}),
    }


def vector_tools(sess: AuthoringSession) -> list[ToolBinding]:
    """Deterministic vector operations; initialisation also restores their region/proposal catalogue on replay."""
    direct = sess.kind.name == "vectorise_svg"
    group_name = "vector-direct" if direct else "vector-domain"
    vs = sess.state.get("vector_session")
    if vs is None:
        raise RuntimeError("Vector domain must be initialised through prepare_session before its tools are bound.")
    old = v.build_direct_tool_group(vs) if direct else v.build_harness_tool_group(vs, llm_client=sess.client)
    names = (
        ("submit_svg",)
        if direct
        else (
            "inspect_scene",
            "propose_reconstructions",
            "apply_candidate",
            "classify_residuals",
            "split_region",
            "detect_hatching",
            "propose_baseline",
            "rollback",
        )
    )

    if not direct and sess.client is not None:
        names = (*names, "SpawnSubagent")

    def sync(_state: v.VectorSession, _previous: Any) -> None:
        # Scene/region/proposal models are authoritative. SVG is an export, never the source of the fitted candidates.
        pass

    def projected(state: v.VectorSession) -> dict[str, Any]:
        return _artifact(state, direct=direct)

    out: list[ToolBinding] = []
    for name in names:
        spec = old.get_spec(name)

        def handler(ctx: ToolContext, args: dict[str, Any], spec: Any = spec) -> Any:
            state = _vector(sess, ctx)
            if not direct and sess.artifact is None:
                sess.set_artifact(_artifact(state, direct=False), {"name": "arm_b"}, produced_by="starter")
            return bind_task_tools(sess, state, sync, projected, [spec], group_name)[0].spec.handler(ctx, args)

        out.append(
            ToolBinding(
                replace(spec, handler=handler), replay=not spec.read_only and name != "SpawnSubagent", group=group_name
            )
        )
    return out


def shape_problems(artifact: Any) -> list[str]:
    if not isinstance(artifact, dict):
        return ['the artifact is an object {"svg": "<document>", with any scene state that produced it}']
    svg = cast(dict[str, Any], artifact).get("svg")
    if not isinstance(svg, str):
        return ['the artifact is an object {"svg": "<document>", with any scene state that produced it}']
    svg = cast(str, artifact["svg"])
    if not svg.strip():
        return ["the SVG document is empty"]
    if "scene" in artifact:
        try:
            v.scene.SceneGraph.model_validate(artifact["scene"])
        except ValueError as e:
            return [str(e)]
    try:
        svg_guard.validate_and_measure_svg(svg, pure_vector=True)
    except svg_guard.SvgValidationError as e:
        return [str(e)]
    return []


def code_checks(_brief: Mapping[str, Any], artifact: Any) -> list[tuple[str, str]]:
    return [("svg", problem) for problem in shape_problems(artifact)]


def _dimensions(brief: Mapping[str, Any], artifact: Any) -> tuple[int, int]:
    if "scene" in artifact:
        scene = v.scene.SceneGraph.model_validate(artifact["scene"])
        return scene.width, scene.height
    if "width" in artifact and "height" in artifact:
        return int(artifact["width"]), int(artifact["height"])
    raise ValueError("The vector artifact has no dimensions; submit it from an existing vectorisation item.")


def render_png(brief: Mapping[str, Any], artifact: Any) -> tuple[bytes, str]:
    width, height = _dimensions(brief, artifact)
    return render.render_svg_to_png(artifact["svg"], width=width, height=height), "image/png"


def record_result(s: DbSession, sess: AuthoringSession, run: AgentRun, root: Path | None) -> None:
    """Carry the original metric-best/approval behavior into generic completion without executing it during replay."""
    if run.status not in engine.TERMINAL_STATUSES:
        return
    ctx = ToolContext(session=s, run_id=run.id, artifact_root=root)
    sess.state["candidate"] = v.record_authoring_result(s, _vector(sess, ctx), arm=_arm(sess), run=run, root=root)
    # For the inline caller the value is already present. For a worker, record_result is called on the reconstructed
    # session after exact replay; no proposal is computed on behalf of an absent model answer.


def _kind(name: str, prompt: str, criterion: str) -> Kind:
    return Kind(
        name=name,
        system_prompt=prompt
        + no_hiding(
            "Do not remove, cover or merge away a detail of the source only so that a metric or a residual no longer shows it."
        ),
        criteria=[criterion],
        mode="gate",
        artifact_description='The vector result as {"svg": ..., "scene"?: ..., "source_sha256": ...}.',
        artifact_schema={"type": "object", "properties": {"svg": {"type": "string"}}, "required": ["svg"]},
        patch_description="Vectorisation uses domain operations: submit_svg or apply_candidate, not arbitrary SVG text patches.",
        canonical=lambda a: json.dumps(a, sort_keys=True, ensure_ascii=False),
        shape_problems=shape_problems,
        code_checks=code_checks,
        render=render_png,
        # This fallback shares the legacy arm models rather than duplicating the ids; supplied arm models still win.
        default_models=lambda: {
            "author": v.ARM_DEFAULT_MODEL["arm_c_haiku_direct" if name == "vectorise_svg" else "arm_g_haiku_harness"]
        },
        extra_tools=vector_tools,
        write_tool=False,  # direct submissions and fitted scene candidates are whole operations, not misleading text edits
        edit_tool=False,
        record_result=record_result,
        prepare_session=_vector,
        opening=_opening,
    )


VECTORISE_SVG = register(_kind("vectorise_svg", DIRECT_PROMPT, SVG_CRITERION))
VECTORISE_SCENE = register(_kind("vectorise_scene", SCENE_PROMPT, SCENE_CRITERION))


def kind_for_arm(arm: v.ArmId) -> Kind:
    if arm in DIRECT_ARMS:
        return VECTORISE_SVG
    if arm in SCENE_ARMS:
        return VECTORISE_SCENE
    raise ValueError(f"unknown vectorisation arm {arm}")


def run_agent_arm_on_authoring(
    s: DbSession,
    item_id: int,
    *,
    arm: v.ArmId,
    policy: v.scene.PolicyName,
    model: str | None,
    priority: str,
    max_turns: int,
    require_approval: bool,
    llm_client: Any,
    root: Path | None,
) -> v.AgentArmResult:
    item = s.get(VectorItem, item_id)
    if item is None:
        raise KeyError(f"There is no vectorisation item #{item_id}.")
    vs = v.start_vector_session(s, item, policy=policy, root=root)
    kind = kind_for_arm(arm)
    direct = arm in DIRECT_ARMS
    models = {"author": model or v.ARM_DEFAULT_MODEL[arm]}
    sess = runner.new_session(kind, {"item_id": item.id, "arm": arm, "policy": policy}, models)
    sess.state["vector_session"] = vs
    client = llm_client or clients.make_client(base_url=v.settings.SETTINGS.get("models_url"))
    if direct:
        user = f"Vectorise item '{item.name}' ({item.width}x{item.height}, policy={policy}). Source image ref: artifact://{vs.source_sha256}."
    else:
        sess.set_artifact(_artifact(vs, direct=False), {"name": "arm_b"}, produced_by="starter")
        sess.record_if_passed()  # as any starter: finishing on it unchanged leaves a passing result
        user = (
            f"Inspect and refine the Arm B scene for '{item.name}' ({item.width}x{item.height}, policy={policy}). "
            f"Source image ref: artifact://{vs.source_sha256}. "
            f"Initial IoU={vs.best_metrics.foreground_iou:.3f}, segments={vs.best_metrics.complexity.segment_count}."
        )
    from strataagent import gates

    pipeline = gates.start_review(s, item.id) if require_approval else None
    result, _ = runner.run_authoring(
        s,
        kind,
        sess.brief,
        models=models,
        llm_client=client,
        priority=cast(Any, priority),
        max_turns=max_turns,
        root=root,
        budgets=engine.RunBudgets(max_turns=max_turns),
        template_name=arm,
        initial_user_message=user,
        initial_image_refs=[vs.source_sha256],
        pipeline_run_id=pipeline.id if pipeline else None,
        stage_name="produce_candidate" if pipeline else None,
        inject_promoted_learnings=True,
        allow_parked=True,
        artifact_session=sess,
        code_mode="off",
    )
    return v.AgentArmResult(arm=arm, item_id=item.id, run=result.run, candidate=sess.state.get("candidate"))
