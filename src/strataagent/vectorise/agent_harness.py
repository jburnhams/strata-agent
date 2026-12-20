"""Phase 6 Agentic Vectorisation Harness (Arms C, D, G, H) on top of Keel Core (§15, §20 of research spec).

Wires the vectorisation domain tools (`inspect_scene`, `propose_reconstructions`, `apply_candidate`,
`classify_residuals`, `rollback`, plus direct `submit_svg` for Arms C/D) into Keel `ToolGroup`s with
visual `image_refs`, frozen completion criteria, and best-state retention, then records the resulting
vectorisation into `VectorCandidate` and recomputes the Pareto frontier."""

import contextlib
import datetime
import hashlib
import json
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

from sqlalchemy import select, update
from sqlalchemy.orm import Session, object_session
from strata_python.contracts import ApiModel
from strata_python.svg import guard as svg_guard
from strata_python.svg import render

from strataagent import artifacts, engine, gates, llm, mcp_client, settings, store
from strataagent.builtins import keel_builtin_tools, make_spawn_subagent_tool
from strataagent.models import AgentRun, PipelineRun, RunEvent, VectorCandidate, VectorItem
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool
from strataagent.vectorise import arm_b, fitters, metrics, residuals, scene, sweep

WORKLOAD = "vectorise"
# State-changing tools whose successful calls are replayed to rebuild a session from the event ledger.
REPLAYED_TOOLS: frozenset[str] = frozenset({"apply_candidate", "split_region", "rollback", "submit_svg"})

ArmId = Literal[
    "arm_c_haiku_direct",
    "arm_d_opus_direct",
    "arm_g_haiku_harness",
    "arm_h_opus_harness",
]

ARM_DEFAULT_MODEL: dict[ArmId, str] = {
    "arm_c_haiku_direct": "claude-haiku-5-5-api",
    "arm_d_opus_direct": "claude-opus-5-5-api",
    "arm_g_haiku_harness": "claude-haiku-5-5-api",
    "arm_h_opus_harness": "claude-opus-5-5-api",
}

DIRECT_ARMS: frozenset[ArmId] = frozenset({"arm_c_haiku_direct", "arm_d_opus_direct"})


class AgentArmRequest(ApiModel):
    """Request body for running an agentic vectorisation arm on a corpus item."""

    arm: ArmId = "arm_g_haiku_harness"
    policy: scene.PolicyName = "clean"
    model: str | None = None
    priority: llm.Priority = "high"
    max_turns: int = 6
    require_approval: bool = False


class AgentArmResult(ApiModel):
    """Outcome of running or queueing an agentic vectorisation arm."""

    arm: ArmId
    item_id: int
    run: engine.RunSummary
    candidate: sweep.VectorCandidateRecord | None = None


class ArmAggregate(ApiModel):
    """Quality/complexity summary for one backend:preset across the corpus."""

    backend: str
    preset: str
    items: int
    pareto_count: int
    mean_iou: float
    mean_ssim: float
    mean_segments: float
    mean_gzip_bytes: float


class PilotReport(ApiModel):
    """Corpus-wide quality/complexity/cost frontier summary across all baselines and agent arms."""

    total_items: int
    total_candidates: int
    arms: list[ArmAggregate]


def _empty_decisions() -> list[dict[str, Any]]:
    return []


def _empty_baselines() -> dict[str, dict[str, Any]]:
    return {}


def _empty_region_history() -> dict[int, tuple[list[fitters.RegionMask], dict[str, list[fitters.RegionCandidate]]]]:
    return {}


@dataclass
class VectorSession:
    """Transactional working state for one agentic vectorisation run (with history and best-state retention)."""

    item_id: int
    item_name: str
    source_png: bytes
    source_sha256: str
    width: int
    height: int
    policy: scene.PolicyName
    regions: list[fitters.RegionMask]
    proposals: dict[str, list[fitters.RegionCandidate]]
    current: scene.SceneGraph
    history: list[scene.SceneGraph]
    best_svg: str
    best_rendered: bytes
    best_metrics: metrics.VectorMetrics
    baselines: dict[str, dict[str, Any]] = field(default_factory=_empty_baselines)
    submitted_direct: bool = False
    decisions: list[dict[str, Any]] = field(default_factory=_empty_decisions)
    region_history: dict[int, tuple[list[fitters.RegionMask], dict[str, list[fitters.RegionCandidate]]]] = field(
        default_factory=_empty_region_history
    )

    def snapshot_catalog(self, version: int) -> None:
        """Record the active regions and proposals alongside `version` so rollback restores them together."""
        self.region_history[version] = (list(self.regions), dict(self.proposals))

    def score_and_track(self, svg: str) -> tuple[bytes, metrics.VectorMetrics, bool]:
        rendered = render.render_svg_to_png(svg, width=self.width, height=self.height)
        m = metrics.compute_metrics(self.source_png, svg, rendered)
        improved = m.foreground_iou > self.best_metrics.foreground_iou or (
            m.foreground_iou >= self.best_metrics.foreground_iou - 0.01
            and m.complexity.segment_count < self.best_metrics.complexity.segment_count
        )
        if improved:
            self.best_svg = svg
            self.best_rendered = rendered
            self.best_metrics = m
        return rendered, m, improved


def _init_session(
    s: Session,
    item: VectorItem,
    *,
    policy: scene.PolicyName,
    root: Path | None,
) -> VectorSession:
    _, source_png = artifacts.read_bytes(s, item.source_sha256, root=root)
    baseline, regions, proposals = arm_b.build_arm_b_session(source_png, policy=policy)
    rendered = render.render_svg_to_png(baseline.svg, width=item.width, height=item.height)
    vs = VectorSession(
        item_id=item.id,
        item_name=item.name,
        source_png=source_png,
        source_sha256=item.source_sha256,
        width=item.width,
        height=item.height,
        policy=policy,
        regions=regions,
        proposals=proposals,
        current=baseline.scene.model_copy(deep=True),
        history=[baseline.scene.model_copy(deep=True)],
        best_svg=baseline.svg,
        best_rendered=rendered,
        best_metrics=baseline.metrics,
    )
    vs.snapshot_catalog(baseline.scene.version)
    return vs


# Most regions or residuals one tool answer lists; the rest are counted.
LIST_LIMIT = 25


def start_vector_session(s: Session, item: VectorItem, *, policy: scene.PolicyName, root: Path | None) -> VectorSession:
    """Load the source and construct its deterministic baseline, for either vector engine."""
    return _init_session(s, item, policy=policy, root=root)


def _region_id(args: dict[str, Any]) -> str:
    """The region a call names. A component's id is `c_` + its region's id, and Haiku passed one (`c_r_001`) as
    `region_id` on a real scan, so both are accepted."""
    return str(args.get("region_id") or "").removeprefix("c_")


def _cand_id(region_id: str, idx: int, cand: fitters.RegionCandidate) -> str:
    return f"{region_id}:{idx}:{cand.component.provenance.replace(':', '_')}"


def build_direct_tool_group(vs: VectorSession) -> ToolGroup:
    """ToolGroup for Arms C & D (direct SVG generation with common validity & render check)."""

    def handle_submit_svg(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        svg = str(args.get("svg") or "").strip()
        try:
            svg_guard.validate_and_measure_svg(svg, pure_vector=True)
        except svg_guard.SvgValidationError as e:
            return ToolResult(text=f"Invalid SVG: {e}", is_error=True)
        rendered = render.render_svg_to_png(svg, width=vs.width, height=vs.height)
        m = metrics.compute_metrics(vs.source_png, svg, rendered)
        if not vs.submitted_direct or m.foreground_iou >= vs.best_metrics.foreground_iou:
            vs.best_svg = svg
            vs.best_rendered = rendered
            vs.best_metrics = m
        vs.submitted_direct = True
        ren_ref = artifacts.store_bytes(
            ctx.session,
            rendered,
            kind="agent_render",
            media_type="image/png",
            produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )
        diff_ref = artifacts.store_bytes(
            ctx.session,
            metrics.render_diff_png(vs.source_png, rendered),
            kind="agent_diff",
            media_type="image/png",
            produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )
        return ToolResult(
            text=json.dumps({"metrics": m.model_dump(mode="json")}, sort_keys=True),
            artifacts=[ren_ref, diff_ref],
            image_refs=[ren_ref.sha256, diff_ref.sha256],
        )

    def check_direct(_args: dict[str, Any]) -> list[str]:
        return [] if vs.submitted_direct else ["Call submit_svg with a valid pure-vector SVG before completing."]

    submit_spec = ToolSpec(
        name="submit_svg",
        description="Validate, render, and score a pure-vector SVG reconstruction of the source illustration.",
        parameters={
            "type": "object",
            "properties": {"svg": {"type": "string", "description": "Complete pure-vector <svg> document"}},
            "required": ["svg"],
        },
        handler=handle_submit_svg,
    )
    complete_spec = make_complete_tool(
        criteria=["A valid pure-vector SVG has been submitted and rendered via submit_svg."],
        check=check_direct,
    )
    return ToolGroup([submit_spec, *keel_builtin_tools(), complete_spec])


def build_harness_tool_group(vs: VectorSession, *, llm_client: llm.LlmClient | None = None) -> ToolGroup:
    """ToolGroup for Arms G & H (candidate-based scene editing + selective residuals + visual feedback)."""

    # --- Baseline comparison: the deterministic controller the agent must beat, served by strata-models over MCP.
    # This is a measured observation, never a scene mutation: the agent's own reconstruction stays its own, so H2/H3
    # compare the agent against the controller rather than against a copy of it.
    _BASELINE_ENGINES: dict[str, str] = {
        "hatch-field": "vectorise-hatch",
        "width-strokes": "vectorise-strokes",
        "hybrid-select": "vectorise-hybrid",
    }

    def _parse_vectorise_out_path(text: str) -> str | None:
        m = re.search(r'\bout="([^"]+)"', text)
        return m.group(1) if m else None

    def handle_propose_baseline(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        engine = str(args.get("engine") or "").strip()
        if engine not in _BASELINE_ENGINES:
            return ToolResult(
                text=(f"Unknown baseline engine {engine!r}: must be one of {', '.join(sorted(_BASELINE_ENGINES))}."),
                is_error=True,
            )
        model_key = _BASELINE_ENGINES[engine]
        # The session holds the source it was built from, checked against its sha: no store read is needed here.
        source_bytes = vs.source_png
        if hashlib.sha256(source_bytes).hexdigest() != vs.source_sha256:
            return ToolResult(text="The session's source image does not match its recorded sha256.", is_error=True)
        with tempfile.NamedTemporaryFile(prefix="agent-baseline-", suffix=".png", delete=False) as tmp:
            tmp.write(source_bytes)
        image_path = tmp.name
        url = f"{settings.models_url().rstrip('/')}/mcp"
        try:
            client = mcp_client.McpHttpClient(url, timeout=60.0, client_name="strata-agent")
            with contextlib.suppress(Exception):
                client.list_tools()  # establishes the session; confirms vectorise_image is served
            result = client.call_tool("vectorise_image", {"image": image_path, "model": model_key}, max_wait_s=600.0)
        except Exception as e:
            return ToolResult(
                text=(
                    f"strata-models MCP call to {model_key!r} failed ({type(e).__name__}: {e}). "
                    f"Is the service running on {url}? The specialist engines are CPU and run as durable MCP Tasks."
                ),
                is_error=True,
            )
        finally:
            with contextlib.suppress(OSError):
                Path(image_path).unlink(missing_ok=True)
        svg_path = _parse_vectorise_out_path(str(getattr(result, "text", "") or ""))
        if not svg_path:
            return ToolResult(
                text=f"strata-models returned no SVG path in: {getattr(result, 'text', '')!r}",
                is_error=True,
            )
        try:
            svg = Path(svg_path).read_text(encoding="utf-8")
        except OSError as e:
            return ToolResult(text=f"Could not read the baseline SVG at {svg_path!r}: {e}", is_error=True)
        rendered = render.render_svg_to_png(svg, width=vs.width, height=vs.height)
        m = metrics.compute_metrics(vs.source_png, svg, rendered)
        ren_ref = artifacts.store_bytes(
            ctx.session,
            rendered,
            kind="agent_render",
            media_type="image/png",
            produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )
        diff_ref = artifacts.store_bytes(
            ctx.session,
            metrics.render_diff_png(vs.source_png, rendered),
            kind="agent_diff",
            media_type="image/png",
            produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )
        vs.baselines[engine] = {
            "model": model_key,
            "svg_sha256": hashlib.sha256(svg.encode("utf-8")).hexdigest(),
            "metrics": m.model_dump(mode="json"),
            "rendered_artifact": ren_ref.sha256,
        }
        return ToolResult(
            text=json.dumps(
                {"baseline": engine, "model": model_key, "metrics": m.model_dump(mode="json")}, sort_keys=True
            ),
            artifacts=[ren_ref, diff_ref],
            image_refs=[ren_ref.sha256, diff_ref.sha256],
        )

    def handle_inspect_scene(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        sort_by = str(args.get("sort_by") or "area_px").strip()
        if sort_by not in ("area_px", "lowest_iou", "iou_gap"):
            return ToolResult(
                text=f"Invalid sort_by {sort_by!r}: must be one of 'area_px', 'lowest_iou', or 'iou_gap'.",
                is_error=True,
            )
        try:
            offset = max(0, int(args.get("offset") or 0))
            limit = max(1, min(50, int(args.get("limit") or LIST_LIMIT)))
        except (TypeError, ValueError):
            return ToolResult(text="Invalid offset/limit: both must be integers.", is_error=True)

        svg = scene.compile_scene_to_svg(vs.current)
        rendered = render.render_svg_to_png(svg, width=vs.width, height=vs.height)
        m = metrics.compute_metrics(vs.source_png, svg, rendered)
        ren_ref = artifacts.store_bytes(
            ctx.session,
            rendered,
            kind="agent_render",
            media_type="image/png",
            produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )
        diff_ref = artifacts.store_bytes(
            ctx.session,
            metrics.render_diff_png(vs.source_png, rendered),
            kind="agent_diff",
            media_type="image/png",
            produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )

        comp_by_rid = {c.id.removeprefix("c_"): c for c in vs.current.components if c.id.startswith("c_")}
        enriched: list[dict[str, Any]] = []
        for r in vs.regions:
            cands = vs.proposals.get(r.region_id) or []
            cur_comp = comp_by_rid.get(r.region_id)
            cur_iou: float | None = None
            best_cid: str | None = None
            best_iou: float | None = None
            if cands:
                best_idx, best_cand = max(enumerate(cands), key=lambda pair: pair[1].local_iou)
                best_cid = _cand_id(r.region_id, best_idx, best_cand)
                best_iou = round(best_cand.local_iou, 4)
                if cur_comp is not None:
                    matched = next(
                        (
                            c
                            for c in cands
                            if c.component.kind == cur_comp.kind and c.component.provenance == cur_comp.provenance
                        ),
                        None,
                    )
                    if matched is not None:
                        cur_iou = round(matched.local_iou, 4)
            iou_gap = round(max(0.0, best_iou - cur_iou), 4) if best_iou is not None and cur_iou is not None else 0.0
            row: dict[str, Any] = {
                "region_id": r.region_id,
                "bbox": list(r.bbox),
                "area_px": r.pixel_count,
                "current_kind": cur_comp.kind if cur_comp is not None else None,
                "current_local_iou": cur_iou,
                "best_candidate_id": best_cid,
                "best_candidate_iou": best_iou,
                "iou_gap": iou_gap,
            }
            enriched.append(row)

        if sort_by == "lowest_iou":
            ordered = sorted(
                enriched,
                key=lambda row: (
                    float(row["current_local_iou"]) if row["current_local_iou"] is not None else 2.0,
                    -int(row["area_px"]),
                ),
            )
        elif sort_by == "iou_gap":
            ordered = sorted(
                enriched,
                key=lambda row: (-(float(row["iou_gap"]) * int(row["area_px"])), -int(row["area_px"])),
            )
        else:
            ordered = sorted(enriched, key=lambda row: -int(row["area_px"]))

        # A scanned engraving has hundreds/thousands of regions: page through them instead of offloading a giant blob,
        # and always surface the top pixel-IoU-impact improvable regions across the entire scene.
        page = ordered[offset : offset + limit]
        listed = {str(row["region_id"]) for row in page}
        top_improvable = sorted(
            (row for row in enriched if float(row["iou_gap"]) >= 0.02),
            key=lambda row: -(float(row["iou_gap"]) * int(row["area_px"])),
        )[:10]

        summary = {
            "scene_version": vs.current.version,
            "policy": vs.policy,
            "region_count": len(vs.regions),
            "sort_by": sort_by,
            "offset": offset,
            "limit": limit,
            "regions_listed": f"{len(page)} of {len(vs.regions)} sorted by {sort_by} (offset={offset})",
            "regions": page,
            "top_improvable_regions": top_improvable,
            "component_count": len(vs.current.components),
            "components": [
                {"id": c.id, "kind": c.kind, "provenance": c.provenance, "bbox": list(c.bbox)}
                for c in vs.current.components
                if c.id.removeprefix("c_") in listed or not c.id.startswith("c_r_")
            ][:limit],
            "metrics": m.model_dump(mode="json"),
            "render_artifact": f"artifact://{ren_ref.sha256}",
            "diff_artifact": f"artifact://{diff_ref.sha256}",
        }
        return ToolResult(
            text=json.dumps(summary, sort_keys=True),
            artifacts=[ren_ref, diff_ref],
            image_refs=[ren_ref.sha256, diff_ref.sha256],
        )

    def _known_regions_hint() -> str:
        known = sorted(vs.proposals)
        sample = ", ".join(known[:10])
        more = f" (+{len(known) - 10} more)" if len(known) > 10 else ""
        return f"Known regions: {sample}{more}."

    def _parse_region_ids(args: dict[str, Any]) -> tuple[list[str], bool, str | None]:
        """Parse single `region_id` or batch `region_ids` (with lenient aliases and `c_r_001` normalisation)."""
        raw_list = args.get("region_ids")
        if raw_list is None:
            raw_list = args.get("regions")
        if raw_list is None:
            raw_list = args.get("ids")

        rids: list[str] = []
        is_batch = raw_list is not None
        if raw_list is not None:
            if not isinstance(raw_list, list) or not raw_list:
                return (
                    [],
                    True,
                    (
                        "Invalid 'region_ids': expected a non-empty list of region ids (e.g. ['r_001', 'r_002']) "
                        f"or pass a single region_id. {_known_regions_hint()}"
                    ),
                )
            for item in cast(list[Any], raw_list):
                raw_s = str(item or "").strip()
                norm = raw_s[2:] if raw_s.startswith("c_r_") else raw_s
                if norm and norm not in rids:
                    rids.append(norm)
        single = _region_id(args)
        if single and single not in rids:
            rids.append(single)

        if not rids:
            return (
                [],
                is_batch,
                (
                    f"Missing region selection: pass region_id (e.g. 'r_001') or region_ids=['r_001', ...]. "
                    f"{_known_regions_hint()}"
                ),
            )
        return rids, is_batch or len(rids) > 1, None

    def handle_propose(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        rids, is_batch, err = _parse_region_ids(args)
        if err is not None:
            return ToolResult(text=err, is_error=True)

        proposals_out: list[dict[str, Any]] = []
        for rid in rids:
            cands = vs.proposals.get(rid)
            if cands is None:
                return ToolResult(text=f"Unknown region_id {rid!r}. {_known_regions_hint()}", is_error=True)
            rows = [
                {
                    "candidate_id": _cand_id(rid, idx, c),
                    "kind": c.component.kind,
                    "provenance": c.component.provenance,
                    "local_iou": c.local_iou,
                    "param_count": c.param_count,
                }
                for idx, c in enumerate(cands)
            ]
            proposals_out.append({"region_id": rid, "candidates": rows})

        if not is_batch:
            return ToolResult(
                text=json.dumps(
                    {
                        "region_id": proposals_out[0]["region_id"],
                        "scene_version": vs.current.version,
                        "candidates": proposals_out[0]["candidates"],
                    },
                    sort_keys=True,
                )
            )
        return ToolResult(
            text=json.dumps({"scene_version": vs.current.version, "proposals": proposals_out}, sort_keys=True)
        )

    def _parse_apply_items(args: dict[str, Any]) -> tuple[list[tuple[str, str]], str | None]:
        """Parse single `(region_id, candidate_id)` or batch `changes` list leniently; return `(items, error)`."""
        raw_changes = args.get("changes")
        if raw_changes is None:
            raw_changes = args.get("updates")
        if raw_changes is None:
            raw_changes = args.get("candidates")

        raw_entries: list[dict[str, Any]] = []
        if raw_changes is not None:
            if not isinstance(raw_changes, list) or not raw_changes:
                return [], (
                    "Invalid 'changes': expected a non-empty list of {region_id, candidate_id} objects "
                    "(or pass a single region_id + candidate_id)."
                )
            for idx, entry in enumerate(cast(list[Any], raw_changes)):
                if not isinstance(entry, dict):
                    return [], (
                        f"Invalid changes[{idx}]: expected an object with 'region_id' and 'candidate_id', "
                        f"got {type(entry).__name__}."
                    )
                raw_entries.append(cast(dict[str, Any], entry))
        if args.get("candidate_id") is not None or (raw_changes is None and args.get("region_id") is not None):
            raw_entries.append({"region_id": args.get("region_id"), "candidate_id": args.get("candidate_id")})

        if not raw_entries:
            return [], (
                "Missing candidate selection: pass either {region_id, candidate_id, expected_version} "
                "or {changes: [{region_id, candidate_id}, ...], expected_version}."
            )

        parsed: list[tuple[str, str]] = []
        for idx, entry in enumerate(raw_entries):
            cid = str(entry.get("candidate_id") or "").strip()
            rid = _region_id(entry)
            # Leniently infer region_id from unambiguous `<region_id>:<idx>:<prov>` candidate_id when omitted.
            if not rid and ":" in cid:
                prefix = cid.split(":", 1)[0]
                if prefix in vs.proposals:
                    rid = prefix
            if not rid or not cid:
                return [], (
                    f"Incomplete change at index {idx}: both 'region_id' and 'candidate_id' are required "
                    f"(got region_id={rid!r}, candidate_id={cid!r})."
                )
            parsed.append((rid, cid))
        return parsed, None

    def handle_apply(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            expected_version = int(args.get("expected_version", -1))
        except (TypeError, ValueError):
            return ToolResult(
                text=(
                    f"Invalid expected_version {args.get('expected_version')!r}: must be an integer. "
                    f"Resubmit with expected_version={vs.current.version}."
                ),
                is_error=True,
            )
        if expected_version != vs.current.version:
            return ToolResult(
                text=(
                    f"Version conflict: expected {expected_version}, current is {vs.current.version}. "
                    f"Resubmit with expected_version={vs.current.version}."
                ),
                is_error=True,
            )

        parsed, parse_err = _parse_apply_items(args)
        if parse_err is not None:
            return ToolResult(text=parse_err, is_error=True)

        # Validate every requested replacement up front so errors are atomic and self-correcting.
        resolved: list[tuple[str, str, fitters.RegionCandidate]] = []
        known_regions = sorted(vs.proposals)
        for rid, cid in parsed:
            cands = vs.proposals.get(rid)
            if cands is None:
                sample = ", ".join(known_regions[:10])
                more = f" (+{len(known_regions) - 10} more)" if len(known_regions) > 10 else ""
                return ToolResult(
                    text=f"Unknown region_id {rid!r}. Known regions: {sample}{more}.",
                    is_error=True,
                )
            valid_cids = [_cand_id(rid, idx, c) for idx, c in enumerate(cands)]
            chosen = next((c for cand_id_s, c in zip(valid_cids, cands, strict=True) if cand_id_s == cid), None)
            if chosen is None:
                return ToolResult(
                    text=f"Unknown candidate_id {cid!r} for region {rid!r}. Valid candidates: {', '.join(valid_cids)}.",
                    is_error=True,
                )
            resolved.append((rid, cid, chosen))

        next_scene = vs.current.model_copy(deep=True)
        next_scene.version = vs.current.version + 1
        applied_summaries: list[dict[str, Any]] = []
        for rid, cid, chosen in resolved:
            target_comp_id = f"c_{rid}"
            replaced = False
            for i, existing in enumerate(next_scene.components):
                if existing.id == target_comp_id:
                    next_scene.components[i] = chosen.component.model_copy(deep=True)
                    replaced = True
                    break
            if not replaced:
                next_scene.components.append(chosen.component.model_copy(deep=True))
            applied_summaries.append(
                {
                    "region_id": rid,
                    "candidate_id": cid,
                    "kind": chosen.component.kind,
                    "provenance": chosen.component.provenance,
                }
            )

        svg = scene.compile_scene_to_svg(next_scene)
        svg_guard.validate_and_measure_svg(svg, pure_vector=True)
        rendered, m, improved = vs.score_and_track(svg)
        vs.current = next_scene
        vs.history.append(next_scene.model_copy(deep=True))
        vs.snapshot_catalog(next_scene.version)
        for rid, cid, _chosen in resolved:
            vs.decisions.append(
                {"action": "apply_candidate", "region_id": rid, "candidate_id": cid, "version": next_scene.version}
            )

        diff_ref = artifacts.store_bytes(
            ctx.session,
            metrics.render_diff_png(vs.source_png, rendered),
            kind="agent_diff",
            media_type="image/png",
            produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )
        return ToolResult(
            text=json.dumps(
                {
                    "scene_version": next_scene.version,
                    "applied": applied_summaries,
                    "improved_best": improved,
                    "metrics": m.model_dump(mode="json"),
                    "diff_artifact": f"artifact://{diff_ref.sha256}",
                },
                sort_keys=True,
            ),
            artifacts=[diff_ref],
            image_refs=[diff_ref.sha256],
        )

    def handle_classify_residuals(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        svg = scene.compile_scene_to_svg(vs.current)
        rendered = render.render_svg_to_png(svg, width=vs.width, height=vs.height)
        recs = residuals.classify_residuals(vs.source_png, rendered)
        # Totals per category, then the largest residuals: a scan gave 3.7 MB of residual records in one answer.
        by_category: dict[str, dict[str, int]] = {}
        for r in recs:
            agg = by_category.setdefault(r.category, {"count": 0, "area_px": 0})
            agg["count"] += 1
            agg["area_px"] += r.area_px
        largest = sorted(recs, key=lambda r: -r.area_px)[:LIST_LIMIT]
        return ToolResult(
            text=json.dumps(
                {
                    "scene_version": vs.current.version,
                    "residual_count": len(recs),
                    "by_category": by_category,
                    "residuals_listed": f"the {len(largest)} largest by area",
                    "residuals": [r.model_dump(mode="json") for r in largest],
                },
                sort_keys=True,
            )
        )

    def handle_split_region(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            expected_version = int(args.get("expected_version", -1))
        except (TypeError, ValueError):
            return ToolResult(
                text=(
                    f"Invalid expected_version {args.get('expected_version')!r}: must be an integer. "
                    f"Resubmit with expected_version={vs.current.version}."
                ),
                is_error=True,
            )
        if expected_version != vs.current.version:
            return ToolResult(
                text=(
                    f"Version conflict: expected {expected_version}, current is {vs.current.version}. "
                    f"Resubmit with expected_version={vs.current.version}."
                ),
                is_error=True,
            )
        rids, is_batch, err = _parse_region_ids(args)
        if err is not None:
            return ToolResult(text=err, is_error=True)

        by_id = {r.region_id: r for r in vs.regions}
        targets: list[fitters.RegionMask] = []
        for rid in rids:
            reg = by_id.get(rid)
            if reg is None:
                return ToolResult(text=f"Unknown region_id {rid!r}. {_known_regions_hint()}", is_error=True)
            targets.append(reg)

        split_map: dict[str, list[fitters.RegionMask]] = {}
        unsplit_rids: list[str] = []
        for reg in targets:
            subs = fitters.split_region_strokes(reg)
            if len(subs) >= 2:
                split_map[reg.region_id] = subs
            else:
                unsplit_rids.append(reg.region_id)

        if not split_map:
            payload: dict[str, Any] = {
                "split": False,
                "scene_version": vs.current.version,
                "reason": "No separable stroke junctions found in the requested region(s).",
            }
            if not is_batch:
                payload["region_id"] = rids[0]
            else:
                payload["region_ids"] = rids
            return ToolResult(text=json.dumps(payload, sort_keys=True))

        next_scene = vs.current.model_copy(deep=True)
        next_scene.version = vs.current.version + 1
        split_comp_ids = {f"c_{rid}" for rid in split_map}
        kept_components = [c for c in next_scene.components if c.id not in split_comp_ids]
        sub_summaries: list[dict[str, Any]] = []
        new_proposals: dict[str, list[fitters.RegionCandidate]] = {}
        all_new_subs: list[fitters.RegionMask] = []

        for rid, subs in split_map.items():
            all_new_subs.extend(subs)
            for sub in subs:
                cands = fitters.propose_candidates(sub, z_order=len(kept_components))
                new_proposals[sub.region_id] = cands
                chosen, _reason = arm_b._select_candidate(cands, policy=vs.policy)  # pyright: ignore[reportPrivateUsage]
                kept_components.append(chosen.component.model_copy(deep=True))
                sub_summaries.append(
                    {
                        "parent_region_id": rid,
                        "region_id": sub.region_id,
                        "bbox": list(sub.bbox),
                        "area_px": sub.pixel_count,
                        "chosen_kind": chosen.component.kind,
                        "provenance": chosen.component.provenance,
                        "local_iou": chosen.local_iou,
                    }
                )

        next_scene.components = kept_components
        svg = scene.compile_scene_to_svg(next_scene)
        svg_guard.validate_and_measure_svg(svg, pure_vector=True)
        rendered, m, improved = vs.score_and_track(svg)

        vs.regions = [r for r in vs.regions if r.region_id not in split_map] + all_new_subs
        for rid in split_map:
            vs.proposals.pop(rid, None)
        vs.proposals.update(new_proposals)
        vs.current = next_scene
        vs.history.append(next_scene.model_copy(deep=True))
        vs.snapshot_catalog(next_scene.version)
        for rid, subs in split_map.items():
            vs.decisions.append(
                {
                    "action": "split_region",
                    "region_id": rid,
                    "sub_regions": [sub.region_id for sub in subs],
                    "version": next_scene.version,
                }
            )

        diff_ref = artifacts.store_bytes(
            ctx.session,
            metrics.render_diff_png(vs.source_png, rendered),
            kind="agent_diff",
            media_type="image/png",
            produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )
        largest_subs = sorted(sub_summaries, key=lambda item: -int(item["area_px"]))[:LIST_LIMIT]
        out_payload: dict[str, Any] = {
            "split": True,
            "scene_version": next_scene.version,
            "sub_region_count": len(sub_summaries),
            "sub_regions_listed": f"the {len(largest_subs)} largest by area",
            "sub_regions": largest_subs,
            "improved_best": improved,
            "metrics": m.model_dump(mode="json"),
            "diff_artifact": f"artifact://{diff_ref.sha256}",
        }
        if not is_batch:
            out_payload["region_id"] = rids[0]
        else:
            out_payload["split_regions"] = list(split_map)
            if unsplit_rids:
                out_payload["unsplit_regions"] = unsplit_rids
        return ToolResult(
            text=json.dumps(out_payload, sort_keys=True),
            artifacts=[diff_ref],
            image_refs=[diff_ref.sha256],
        )

    def handle_detect_hatching(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        rids, is_batch, err = _parse_region_ids(args)
        if err is not None:
            return ToolResult(text=err, is_error=True)
        by_id = {r.region_id: r for r in vs.regions}
        out_rows: list[dict[str, Any]] = []
        for rid in rids:
            reg = by_id.get(rid)
            if reg is None:
                return ToolResult(text=f"Unknown region_id {rid!r}. {_known_regions_hint()}", is_error=True)
            report = fitters.detect_hatch_field(reg)
            if report is None:
                out_rows.append({"region_id": rid, "detected": False})
            else:
                out_rows.append(
                    {
                        "region_id": rid,
                        "detected": True,
                        "line_count": report.line_count,
                        "angle_deg": report.angle_deg,
                        "mean_spacing_px": report.mean_spacing_px,
                        "spacing_cv": report.spacing_cv,
                        "mean_stroke_width": report.mean_stroke_width,
                        "coverage_ratio": report.coverage_ratio,
                    }
                )
        if not is_batch:
            return ToolResult(text=json.dumps(out_rows[0], sort_keys=True))
        return ToolResult(text=json.dumps({"results": out_rows}, sort_keys=True))

    def handle_rollback(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            version = int(args.get("version", -1))
        except (TypeError, ValueError):
            avail = ", ".join(str(h.version) for h in vs.history)
            return ToolResult(
                text=f"Invalid version {args.get('version')!r}: must be an integer. Available versions: {avail}.",
                is_error=True,
            )
        found = next((h for h in vs.history if h.version == version), None)
        if found is None:
            avail = ", ".join(str(h.version) for h in vs.history)
            return ToolResult(text=f"Unknown scene version {version}. Available versions: {avail}.", is_error=True)
        restored = found.model_copy(deep=True)
        restored.version = vs.current.version + 1
        vs.current = restored
        if version in vs.region_history:
            old_regions, old_proposals = vs.region_history[version]
            vs.regions = list(old_regions)
            vs.proposals = dict(old_proposals)
        vs.history.append(restored.model_copy(deep=True))
        vs.snapshot_catalog(restored.version)
        return ToolResult(
            text=json.dumps({"scene_version": restored.version, "restored_from": version}, sort_keys=True)
        )

    domain_specs = [
        ToolSpec(
            name="inspect_scene",
            description=(
                "Inspect current scene version, regions (with current_local_iou, best_candidate_id, iou_gap), "
                "top_improvable_regions ranked by pixel-IoU impact across the whole scene, metrics, and render/diff images. "
                "Supports optional sort_by ('area_px', 'lowest_iou', 'iou_gap'), offset, and limit for paging."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "sort_by": {
                        "type": "string",
                        "enum": ["area_px", "lowest_iou", "iou_gap"],
                        "description": "Ordering for listed regions (default 'area_px').",
                    },
                    "offset": {"type": "integer", "minimum": 0, "description": "Pagination offset (default 0)."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Page size (default 25)."},
                },
            },
            handler=handle_inspect_scene,
            read_only=True,
        ),
        ToolSpec(
            name="propose_reconstructions",
            description=(
                "List competing geometric and contour fallback candidates for one or more regions without mutating. "
                "Pass region_id for one region or region_ids=['r_001', ...] to batch multiple regions in one call."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "region_id": {"type": "string", "description": "Single region id from inspect_scene, e.g. r_001"},
                    "region_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Batch of region ids to inspect in one call.",
                    },
                },
            },
            handler=handle_propose,
            read_only=True,
        ),
        ToolSpec(
            name="apply_candidate",
            description=(
                "Transactionally replace one or more regions' components with proposed candidates at expected_version. "
                "Pass either (region_id, candidate_id) for a single region or changes=[{region_id, candidate_id}, ...] "
                "to apply multiple replacements atomically in order in one turn."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "region_id": {
                        "type": "string",
                        "description": "Single region id (e.g. r_001) when applying one change.",
                    },
                    "candidate_id": {"type": "string", "description": "Candidate id from propose_reconstructions."},
                    "changes": {
                        "type": "array",
                        "description": "Batch of {region_id, candidate_id} replacements applied atomically in order.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "region_id": {"type": "string"},
                                "candidate_id": {"type": "string"},
                            },
                            "required": ["candidate_id"],
                        },
                    },
                    "expected_version": {"type": "integer"},
                },
                "required": ["expected_version"],
            },
            handler=handle_apply,
        ),
        ToolSpec(
            name="classify_residuals",
            description="Classify signed ink residuals into noise, explained boundary, missing structure, or excess.",
            parameters={"type": "object", "properties": {}},
            handler=handle_classify_residuals,
            read_only=True,
        ),
        ToolSpec(
            name="split_region",
            description=(
                "Split one or more connected-component regions at skeleton junctions into separate stroke sub-regions, "
                "re-fitting each stroke with geometric primitives and Potrace/VTracer fallbacks at expected_version. "
                "Pass region_id for one region or region_ids=['r_001', ...] to split multiple regions atomically."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "region_id": {"type": "string", "description": "Single region id from inspect_scene, e.g. r_001"},
                    "region_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Batch of region ids to split atomically in one turn.",
                    },
                    "expected_version": {"type": "integer"},
                },
                "required": ["expected_version"],
            },
            handler=handle_split_region,
        ),
        ToolSpec(
            name="detect_hatching",
            description=(
                "Analyze one or more regions for regular parallel engraving hatch-line fields (angle, spacing, "
                "line count, stroke width, coverage ratio) without mutating the scene. "
                "Pass region_id for one region or region_ids=['r_001', ...] to batch multiple regions in one call."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "region_id": {"type": "string", "description": "Single region id from inspect_scene, e.g. r_001"},
                    "region_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Batch of region ids to analyze in one call.",
                    },
                },
            },
            handler=handle_detect_hatching,
            read_only=True,
        ),
        ToolSpec(
            name="propose_baseline",
            description=(
                "Run one of the deterministic specialist backends (hatch-field, width-strokes, hybrid-select) served by "
                "strata-models on the source illustration and return its measured fidelity, complexity and visual diff. "
                "This is a measured observation of the controller the agent must beat, never a scene mutation: it does "
                "not change the current scene, so H2/H3 compare the agent against the controller rather than against a "
                "copy of it. Requires the strata-models service to be reachable."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "engine": {
                        "type": "string",
                        "enum": ["hatch-field", "width-strokes", "hybrid-select"],
                        "description": "Which deterministic specialist backend to run.",
                    },
                },
                "required": ["engine"],
            },
            handler=handle_propose_baseline,
            read_only=True,
        ),
        ToolSpec(
            name="rollback",
            description="Restore an earlier scene version as a new revision.",
            parameters={
                "type": "object",
                "properties": {"version": {"type": "integer"}},
                "required": ["version"],
            },
            handler=handle_rollback,
        ),
    ]
    specs: list[ToolSpec] = [
        *domain_specs,
        *keel_builtin_tools(),
        make_complete_tool(
            criteria=[
                "Current scene is valid pure-vector SVG and best feasible reconstruction is retained.",
            ]
        ),
    ]
    if llm_client is not None:
        read_only_domain = [s for s in domain_specs if s.read_only]

        def _child_tools(_child: AgentRun) -> ToolGroup:
            return ToolGroup([*read_only_domain, *keel_builtin_tools(), make_complete_tool()])

        specs.append(
            make_spawn_subagent_tool(
                llm_client=llm_client,
                tools_for_child=_child_tools,
                max_depth=1,
            )
        )
    return ToolGroup(specs)


def _record_candidate(
    s: Session,
    vs: VectorSession,
    *,
    arm: ArmId,
    wall_ms: int,
    root: Path | None,
    use_current_scene: bool,
    run: AgentRun,
) -> sweep.VectorCandidateRecord | None:
    if use_current_scene:
        svg_text = scene.compile_scene_to_svg(vs.current)
        rendered_png = render.render_svg_to_png(svg_text, width=vs.width, height=vs.height)
        cand_metrics = metrics.compute_metrics(vs.source_png, svg_text, rendered_png)
    else:
        svg_text = vs.best_svg
        rendered_png = vs.best_rendered
        cand_metrics = vs.best_metrics
    svg_ref = artifacts.store_text(
        s,
        svg_text,
        kind="candidate_svg",
        media_type="image/svg+xml",
        meta={"item_id": vs.item_id, "backend": arm, "preset": vs.policy},
        root=root,
    )
    ren_ref = artifacts.store_bytes(
        s,
        rendered_png,
        kind="candidate_render",
        media_type="image/png",
        meta={"item_id": vs.item_id, "backend": arm, "preset": vs.policy},
        root=root,
    )
    diff_ref = artifacts.store_bytes(
        s,
        metrics.render_diff_png(vs.source_png, rendered_png),
        kind="candidate_diff",
        media_type="image/png",
        meta={"item_id": vs.item_id, "backend": arm, "preset": vs.policy},
        root=root,
    )
    # Serialize replacements for this item, including finalization of the same run by two workers.
    source = s.scalars(
        update(VectorItem)
        .where(VectorItem.id == vs.item_id)
        .values(id=VectorItem.id)
        .returning(VectorItem.source_sha256)
    ).one()
    pipeline = s.get(PipelineRun, run.pipeline_run_id, populate_existing=True) if run.pipeline_run_id else None
    if pipeline is not None and pipeline.pipeline_name != gates.PIPELINE:
        pipeline = None
    if pipeline is not None and pipeline.status != "running":
        s.rollback()
        return None
    if source != vs.source_sha256 or (
        pipeline is not None and engine.RunSpec.model_validate_json(run.spec_json).initial_image_refs[:1] != [source]
    ):
        if pipeline is not None:
            gates.block(s, pipeline, "source_superseded")
        else:
            s.rollback()
        return None

    existing = s.scalars(
        select(VectorCandidate).where(
            VectorCandidate.item_id == vs.item_id,
            VectorCandidate.backend == arm,
            VectorCandidate.preset == vs.policy,
        )
    ).first()
    params_json = json.dumps({"policy": vs.policy, "decisions": len(vs.decisions)}, sort_keys=True)
    if existing is not None:
        if existing.svg_sha256 != svg_ref.sha256 or (pipeline is not None and run.status == "done"):
            gates.supersede(s, [existing.id])
        existing.params_json = params_json
        existing.svg_sha256 = svg_ref.sha256
        existing.render_sha256 = ren_ref.sha256
        existing.diff_sha256 = diff_ref.sha256
        existing.metrics_json = cand_metrics.model_dump_json()
        existing.wall_ms = wall_ms
        existing.created = datetime.datetime.now(datetime.UTC)
        cand = existing
    else:
        cand = VectorCandidate(
            item_id=vs.item_id,
            pipeline_run_id=None,
            backend=arm,
            preset=vs.policy,
            params_json=params_json,
            svg_sha256=svg_ref.sha256,
            render_sha256=ren_ref.sha256,
            diff_sha256=diff_ref.sha256,
            metrics_json=cand_metrics.model_dump_json(),
            wall_ms=wall_ms,
        )
        s.add(cand)
    s.flush()
    cid = cand.id
    if pipeline is not None:
        if run.status == "done":
            gates.open_review(s, pipeline, run.id, cand)
        else:
            gates.mark_blocked(pipeline, "candidate_run_incomplete")
    sweep.mark_pareto_frontier(s, vs.item_id)
    detail = sweep.get_item_detail(s, vs.item_id)
    return next(c for c in detail.candidates if c.id == cid)


def _legacy_run_agent_arm(
    s: Session,
    item_id: int,
    *,
    arm: ArmId = "arm_g_haiku_harness",
    policy: scene.PolicyName = "clean",
    model: str | None = None,
    priority: llm.Priority = "high",
    max_turns: int = 6,
    require_approval: bool = False,
    llm_client: llm.LlmClient | None = None,
    root: Path | None = None,
) -> AgentArmResult:
    """Execute (for `priority='high'`) or submit/park (for `normal`/`low`) one agentic vectorisation arm."""
    item = s.get(VectorItem, item_id)
    if item is None:
        raise KeyError(f"There is no vectorisation item #{item_id}.")
    t0 = time.monotonic()
    vs = _init_session(s, item, policy=policy, root=root)
    is_direct = arm in DIRECT_ARMS
    client = llm_client or llm.StrataModelsClient(base_url=str(settings.SETTINGS.get("models_url")))
    tools = build_direct_tool_group(vs) if is_direct else build_harness_tool_group(vs, llm_client=client)

    resolved_model = model or ARM_DEFAULT_MODEL[arm]
    if is_direct:
        system_prompt = (
            "You are reconstructing a scanned illustration as a compact, pure-vector SVG. "
            "Call submit_svg with a valid <svg> document (no scripts, no embedded images), inspect the metrics, "
            "and then call Complete. Use InspectImage(region=...) to zoom into fine detail if needed, Read/Grep for "
            "any offloaded artifact stubs, and ReportProblem if a tool behaves unexpectedly or lacks a capability you need."
        )
        user_msg = (
            f"Vectorise item '{item.name}' ({item.width}x{item.height}, policy={policy}). "
            f"Source image ref: artifact://{vs.source_sha256}."
        )
    else:
        system_prompt = (
            "You are guiding a deterministic vectorisation harness. Prefer compact geometric primitives over "
            "dense contours when fidelity meets policy. Use inspect_scene, propose_reconstructions, split_region "
            "(to separate touching strokes at skeleton junctions), classify_residuals, apply_candidate, and rollback, "
            "then call Complete. Use InspectImage(region=...) to zoom into fine detail on the source/render/diff "
            "artifacts, Read/Grep for any offloaded artifact stubs, SpawnSubagent to delegate focused read-only "
            "region/residual inspection when helpful, and ReportProblem (report and continue) whenever "
            "a tool behaves unexpectedly or lacks a capability you need."
        )
        user_msg = (
            f"Inspect and refine the Arm B scene for '{item.name}' ({item.width}x{item.height}, policy={policy}). "
            f"Source image ref: artifact://{vs.source_sha256}. "
            f"Initial IoU={vs.best_metrics.foreground_iou:.3f}, segments={vs.best_metrics.complexity.segment_count}."
        )

    spec = engine.RunSpec(
        template_name=arm,
        template_version=1,
        system_prompt=system_prompt,
        model=resolved_model,
        priority=priority,
        initial_user_message=user_msg,
        initial_image_refs=[vs.source_sha256],
        budgets=engine.RunBudgets(max_turns=max_turns),
        inject_promoted_learnings=True,
        context={"workload": WORKLOAD, "item_id": item.id, "arm": arm, "policy": policy},
    )
    pipeline = gates.start_review(s, item.id) if require_approval else None
    run = engine.create_run(
        s, spec, pipeline_run_id=pipeline.id if pipeline else None, stage_name="produce_candidate" if pipeline else None
    )

    run_row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    while run_row.status in ("queued", "running"):
        run_row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)

    cand = finalize_run(s, run_row, vs=vs, root=root, wall_ms=int((time.monotonic() - t0) * 1000))
    return AgentArmResult(arm=arm, item_id=item.id, run=store.get_run(s, run_row.id), candidate=cand)


def run_agent_arm(
    s: Session,
    item_id: int,
    *,
    arm: ArmId = "arm_g_haiku_harness",
    policy: scene.PolicyName = "clean",
    model: str | None = None,
    priority: llm.Priority = "high",
    max_turns: int = 6,
    require_approval: bool = False,
    llm_client: llm.LlmClient | None = None,
    root: Path | None = None,
    use_legacy: bool = False,
) -> AgentArmResult:
    """Run an arm on the common authoring engine; `use_legacy` is the reversible old-engine comparison path."""
    if use_legacy:
        return _legacy_run_agent_arm(
            s,
            item_id,
            arm=arm,
            policy=policy,
            model=model,
            priority=priority,
            max_turns=max_turns,
            require_approval=require_approval,
            llm_client=llm_client,
            root=root,
        )
    from strataagent.authoring.kinds.vectorise import run_agent_arm_on_authoring

    return run_agent_arm_on_authoring(
        s,
        item_id,
        arm=arm,
        policy=policy,
        model=model,
        priority=priority,
        max_turns=max_turns,
        require_approval=require_approval,
        llm_client=llm_client,
        root=root,
    )


def _should_record(vs: VectorSession, arm: ArmId, status: str) -> bool:
    """Whether a finished run produced agent-attributable output worth recording as a candidate.

    A direct arm counts only once it submitted an SVG; a harness arm counts when it finished or applied at least one
    decision. Otherwise `best_svg` is still the Arm B baseline and recording it would credit Arm B's output to the model.
    """
    if status not in engine.TERMINAL_STATUSES:
        return False
    if arm in DIRECT_ARMS:
        return vs.submitted_direct
    return status == "done" or bool(vs.decisions)


def record_authoring_result(
    s: Session,
    vs: VectorSession,
    *,
    arm: ArmId,
    run: AgentRun,
    root: Path | None,
) -> sweep.VectorCandidateRecord | None:
    """Finalize the reconstructed authoring run through the established corpus and approval machinery."""
    pipeline = s.get(PipelineRun, run.pipeline_run_id) if run.pipeline_run_id else None
    if pipeline is not None and pipeline.pipeline_name == gates.PIPELINE and pipeline.status != "running":
        return None
    if not _should_record(vs, arm, run.status):
        if pipeline is not None and pipeline.pipeline_name == gates.PIPELINE:
            gates.block(s, pipeline, "no_candidate")
        return None
    wall_ms = int(max(0.0, (_utc(run.updated) - _utc(run.created)).total_seconds()) * 1000)
    return _record_candidate(
        s,
        vs,
        arm=arm,
        wall_ms=wall_ms,
        root=root,
        use_current_scene=run.status == "done" and arm not in DIRECT_ARMS,
        run=run,
    )


def finalize_run(
    s: Session,
    run: AgentRun,
    *,
    vs: VectorSession | None = None,
    root: Path | None = None,
    wall_ms: int | None = None,
) -> sweep.VectorCandidateRecord | None:
    """Record the best feasible scene of a finished vectorisation run as a `VectorCandidate` (idempotent).

    Called inline by `run_agent_arm` and by the worker when a parked batch run reaches a terminal status. Without `vs`,
    the session is rebuilt from the run's context and replayed from its event ledger.
    """
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    if spec.context.get("workload") != WORKLOAD:
        return None
    if run.status not in engine.TERMINAL_STATUSES:
        return None
    pipeline = s.get(PipelineRun, run.pipeline_run_id) if run.pipeline_run_id else None
    if pipeline is not None and pipeline.pipeline_name == gates.PIPELINE and pipeline.status != "running":
        return None
    arm = _arm_of(spec)
    if vs is None:
        vs = rebuild_session(s, run, spec, root=root)
    if not _should_record(vs, arm, run.status):
        if pipeline is not None and pipeline.pipeline_name == gates.PIPELINE:
            gates.block(s, pipeline, "no_candidate")
        return None
    if wall_ms is None:
        wall_ms = int(max(0.0, (_utc(run.updated) - _utc(run.created)).total_seconds()) * 1000)
    # Respect the agent's final chosen scene when a harness run finishes cleanly (e.g. after a deliberate rollback);
    # keep `best_svg` as the safety net for direct arms and abnormal exits (budget_exhausted / failed / blocked).
    use_current = run.status == "done" and arm not in DIRECT_ARMS
    return _record_candidate(s, vs, arm=arm, wall_ms=wall_ms, root=root, use_current_scene=use_current, run=run)


def _utc(dt: datetime.datetime) -> datetime.datetime:
    return dt.replace(tzinfo=datetime.UTC) if dt.tzinfo is None else dt.astimezone(datetime.UTC)


def _arm_of(spec: engine.RunSpec) -> ArmId:
    arm = str(spec.context.get("arm") or "")
    if arm not in ARM_DEFAULT_MODEL:
        raise ValueError(f"Run context names an unknown vectorisation arm {arm!r}.")
    return arm


def rebuild_session(s: Session, run: AgentRun, spec: engine.RunSpec, *, root: Path | None = None) -> VectorSession:
    """Rebuild a run's `VectorSession` from its context, replaying successful state-changing tool calls in order.

    Proposals and the Arm B baseline are deterministic, so replaying `apply_candidate`, `rollback`, and `submit_svg`
    calls from the append-only event ledger restores the exact scene, history, and best state after a crash, restart,
    or parked-batch resume.
    """
    ctx_d = spec.context
    item = s.get(VectorItem, int(ctx_d["item_id"]))
    if item is None:
        raise KeyError(f"There is no vectorisation item #{ctx_d['item_id']}.")
    policy = cast(scene.PolicyName, str(ctx_d.get("policy") or "clean"))
    vs = _init_session(s, item, policy=policy, root=root)
    arm = _arm_of(spec)
    tools = build_direct_tool_group(vs) if arm in DIRECT_ARMS else build_harness_tool_group(vs)

    events = list(s.scalars(select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.seq.asc())))
    failed_calls: set[str] = set()
    for ev in events:
        if ev.kind == "tool_result":
            payload = cast(dict[str, Any], json.loads(ev.payload_json))
            if payload.get("is_error"):
                failed_calls.add(str(payload.get("id")))
    tctx = ToolContext(session=s, run_id=run.id, artifact_root=root)
    for ev in events:
        if ev.kind != "tool_call":
            continue
        call = cast(dict[str, Any], json.loads(ev.payload_json))
        if str(call.get("id")) in failed_calls or call.get("name") not in REPLAYED_TOOLS:
            continue
        tools.execute(tctx, str(call["name"]), cast(dict[str, Any], call.get("arguments") or {}), endings_only=False)
    return vs


def tools_for_vectorise_run(
    run: AgentRun, *, root: Path | None = None, llm_client: llm.LlmClient | None = None
) -> ToolGroup:
    """Worker hook: the tool group for a vectorisation run, with session state rebuilt from the ledger."""
    s = object_session(run)
    if s is None:
        raise RuntimeError("A vectorisation run must be attached to a session to rebuild its tools.")
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    vs = rebuild_session(s, run, spec, root=root)
    return (
        build_direct_tool_group(vs)
        if _arm_of(spec) in DIRECT_ARMS
        else build_harness_tool_group(vs, llm_client=llm_client)
    )


def build_pilot_report(s: Session) -> PilotReport:
    """Aggregate quality, complexity, and Pareto counts across all corpus items and backends/arms."""
    items = sweep.list_items(s)
    rows = list(s.scalars(select(VectorCandidate)))
    buckets: dict[tuple[str, str], list[tuple[VectorCandidate, metrics.VectorMetrics]]] = {}
    for row in rows:
        key = (row.backend, row.preset)
        buckets.setdefault(key, []).append((row, metrics.VectorMetrics.model_validate_json(row.metrics_json)))

    arms: list[ArmAggregate] = []
    for (backend, preset), entries in sorted(buckets.items()):
        n = len(entries)
        arms.append(
            ArmAggregate(
                backend=backend,
                preset=preset,
                items=n,
                pareto_count=sum(1 for r, _ in entries if r.pareto),
                mean_iou=round(sum(m.foreground_iou for _, m in entries) / n, 4),
                mean_ssim=round(sum(m.ssim for _, m in entries) / n, 4),
                mean_segments=round(sum(m.complexity.segment_count for _, m in entries) / n, 1),
                mean_gzip_bytes=round(sum(m.complexity.gzip_bytes for _, m in entries) / n, 1),
            )
        )
    arms.sort(key=lambda a: (-a.pareto_count, -a.mean_iou, a.mean_segments))
    return PilotReport(total_items=len(items), total_candidates=len(rows), arms=arms)
