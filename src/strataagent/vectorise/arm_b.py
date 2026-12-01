"""Arm B deterministic hybrid controller (§16, §20 of research spec).

Reconstructs an illustration into a `SceneGraph` by:
1. Extracting connected ink regions.
2. Proposing competing geometric primitives (line, circle, rect) alongside a local contour fallback.
3. Selecting the simplest primitive that meets the active fidelity policy (`clean`, `facsimile`, `abstract`),
   otherwise retaining the local contour fallback.
4. Classifying selective residuals and keeping the best feasible scene."""

import io
from typing import Any

import numpy as np
from PIL import Image
from strata_python.contracts import ApiModel

from strataagent.vectorise.fitters import (
    RegionCandidate,
    RegionMask,
    extract_regions,
    propose_candidates,
    split_region_strokes,
)
from strataagent.vectorise.metrics import VectorMetrics, compute_metrics
from strataagent.vectorise.render import render_svg_to_png
from strataagent.vectorise.residuals import ResidualRecord, classify_residuals
from strataagent.vectorise.scene import PolicyName, SceneComponent, SceneGraph, compile_scene_to_svg

POLICY_MIN_IOU: dict[PolicyName, float] = {
    "clean": 0.78,
    "facsimile": 0.90,
    "abstract": 0.65,
}

POLICY_MIN_REGION_PX: dict[PolicyName, int] = {
    "clean": 4,
    "facsimile": 1,
    "abstract": 8,
}


class ArmBResult(ApiModel):
    """Structured output of one Arm B deterministic vectorisation pass."""

    scene: SceneGraph
    svg: str
    metrics: VectorMetrics
    residuals: list[ResidualRecord]
    decisions: list[dict[str, Any]]
    primitive_count: int
    fallback_count: int


def _select_candidate(candidates: list[RegionCandidate], *, policy: PolicyName) -> tuple[RegionCandidate, str]:
    """Choose the simplest geometric primitive clearing the policy IoU floor, else the best fallback."""
    floor = POLICY_MIN_IOU[policy]
    primitives = [c for c in candidates if c.component.kind != "fallback_svg" and c.local_iou >= floor]
    if primitives:
        # Prefer fewest geometric parameters; break ties by highest local IoU.
        primitives.sort(key=lambda c: (c.param_count, -c.local_iou))
        chosen = primitives[0]
        return (
            chosen,
            f"primitive {chosen.component.kind} cleared {policy} IoU floor ({chosen.local_iou:.2f} >= {floor:.2f})",
        )
    fallback = next((c for c in candidates if c.component.kind == "fallback_svg"), candidates[0])
    return fallback, f"no primitive cleared {policy} IoU floor ({floor:.2f}); kept local contour fallback"


def build_arm_b_session(
    source_png: bytes,
    *,
    policy: PolicyName = "clean",
    ink_threshold: float = 0.5,
) -> tuple[ArmBResult, list[RegionMask], dict[str, list[RegionCandidate]]]:
    """Run Arm B and return `(result, adopted_regions, adopted_proposals)` reconciled with any adopted stroke splits."""
    with Image.open(io.BytesIO(source_png)) as im:
        gray = im.convert("L")
        width, height = gray.size
        arr = np.asarray(gray, dtype=np.float32) / 255.0

    ink_mask = (1.0 - arr) >= ink_threshold
    raw_regions = extract_regions(ink_mask, min_pixels=POLICY_MIN_REGION_PX[policy])

    adopted_regions: list[RegionMask] = []
    adopted_proposals: dict[str, list[RegionCandidate]] = {}
    components: list[SceneComponent] = []
    decisions: list[dict[str, Any]] = []
    primitive_count = 0
    fallback_count = 0

    for region in raw_regions:
        cands = propose_candidates(region, z_order=len(components))
        chosen, reason = _select_candidate(cands, policy=policy)
        if chosen.component.kind == "fallback_svg":
            # Try splitting touching strokes at skeleton junctions so crossing bars can recover clean primitives.
            sub_regions = split_region_strokes(region)
            if len(sub_regions) >= 2:
                sub_picks: list[tuple[RegionMask, list[RegionCandidate], RegionCandidate, str]] = []
                all_primitive = True
                for sub_idx, sub in enumerate(sub_regions):
                    sub_cands = propose_candidates(sub, z_order=len(components) + sub_idx)
                    sub_chosen, sub_reason = _select_candidate(sub_cands, policy=policy)
                    if sub_chosen.component.kind == "fallback_svg":
                        all_primitive = False
                        break
                    sub_picks.append((sub, sub_cands, sub_chosen, sub_reason))
                if all_primitive and sub_picks:
                    for sub, sub_cands, sub_chosen, sub_reason in sub_picks:
                        adopted_regions.append(sub)
                        adopted_proposals[sub.region_id] = sub_cands
                        components.append(sub_chosen.component)
                        primitive_count += 1
                        decisions.append(
                            {
                                "region_id": sub.region_id,
                                "parent_region_id": region.region_id,
                                "chosen": sub_chosen.component.provenance,
                                "kind": sub_chosen.component.kind,
                                "local_iou": sub_chosen.local_iou,
                                "param_count": sub_chosen.param_count,
                                "reason": f"split from {region.region_id}: {sub_reason}",
                            }
                        )
                    continue

        adopted_regions.append(region)
        adopted_proposals[region.region_id] = cands
        components.append(chosen.component)
        if chosen.component.kind == "fallback_svg":
            fallback_count += 1
        else:
            primitive_count += 1
        decisions.append(
            {
                "region_id": region.region_id,
                "chosen": chosen.component.provenance,
                "kind": chosen.component.kind,
                "local_iou": chosen.local_iou,
                "param_count": chosen.param_count,
                "candidates": len(cands),
                "reason": reason,
            }
        )

    scene = SceneGraph(version=1, width=width, height=height, policy=policy, components=components)
    svg = compile_scene_to_svg(scene)
    rendered = render_svg_to_png(svg, width=width, height=height)
    residuals = classify_residuals(source_png, rendered, ink_threshold=ink_threshold)
    scene.ignored_residuals = [r.model_dump(mode="json") for r in residuals if r.action == "ignore"]
    metrics = compute_metrics(source_png, svg, rendered, ink_threshold=ink_threshold)

    res = ArmBResult(
        scene=scene,
        svg=svg,
        metrics=metrics,
        residuals=residuals,
        decisions=decisions,
        primitive_count=primitive_count,
        fallback_count=fallback_count,
    )
    return res, adopted_regions, adopted_proposals


def run_arm_b(
    source_png: bytes,
    *,
    policy: PolicyName = "clean",
    ink_threshold: float = 0.5,
) -> ArmBResult:
    """Run the Arm B deterministic hybrid controller on `source_png` and return its scene, SVG, and metrics."""
    res, _regions, _proposals = build_arm_b_session(source_png, policy=policy, ink_threshold=ink_threshold)
    return res
