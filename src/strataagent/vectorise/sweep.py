"""Phase 0-1 vectorisation corpus store, baseline sweep runner (via Keel pipelines), and Pareto frontier."""

import datetime
import io
import json
import time
from pathlib import Path
from typing import Any

from PIL import Image
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import artifacts, gates, llm, pipelines
from strataagent.models import VectorCandidate, VectorItem
from strataagent.vectorise.backends import ALL_ADAPTERS, TracerAdapter, TracerPreset, get_backend
from strataagent.vectorise.corpus import STARTER_FIXTURES, render_fixture_raster
from strataagent.vectorise.metrics import VectorMetrics, compute_metrics, render_diff_png
from strataagent.vectorise.render import render_svg_to_png


def _utc(dt: datetime.datetime) -> datetime.datetime:
    return dt.replace(tzinfo=datetime.UTC) if dt.tzinfo is None else dt.astimezone(datetime.UTC)


class VectorCandidateRecord(ApiModel):
    """One measured vectorisation candidate for a corpus item."""

    id: int
    item_id: int
    pipeline_run_id: int | None = None
    backend: str
    preset: str
    params: dict[str, Any]
    svg_sha256: str
    render_sha256: str
    diff_sha256: str
    metrics: VectorMetrics
    wall_ms: int
    pareto: bool
    created: datetime.datetime


class VectorItemSummary(ApiModel):
    """Compact corpus item row for the workbench list."""

    id: int
    name: str
    stratum: str
    description: str
    source_sha256: str
    ground_truth_svg_sha256: str | None = None
    width: int
    height: int
    candidate_count: int
    best_iou: float | None = None
    best_segments: int | None = None
    created: datetime.datetime


class VectorItemDetail(ApiModel):
    """Full corpus item with all measured candidates and Pareto flags."""

    item: VectorItemSummary
    candidates: list[VectorCandidateRecord]


class SweepRequest(ApiModel):
    """Optional filter for which backends to run in a baseline sweep (defaults to all available)."""

    backends: list[str] | None = None


def _candidate_record(row: VectorCandidate) -> VectorCandidateRecord:
    return VectorCandidateRecord(
        id=row.id,
        item_id=row.item_id,
        pipeline_run_id=row.pipeline_run_id,
        backend=row.backend,
        preset=row.preset,
        params=json.loads(row.params_json),
        svg_sha256=row.svg_sha256,
        render_sha256=row.render_sha256,
        diff_sha256=row.diff_sha256,
        metrics=VectorMetrics.model_validate_json(row.metrics_json),
        wall_ms=row.wall_ms,
        pareto=row.pareto,
        created=_utc(row.created),
    )


def _item_summary(row: VectorItem, cands: list[VectorCandidateRecord]) -> VectorItemSummary:
    best_iou = max((c.metrics.foreground_iou for c in cands), default=None)
    best_segments = min((c.metrics.complexity.segment_count for c in cands), default=None)
    return VectorItemSummary(
        id=row.id,
        name=row.name,
        stratum=row.stratum,
        description=row.description,
        source_sha256=row.source_sha256,
        ground_truth_svg_sha256=row.ground_truth_svg_sha256,
        width=row.width,
        height=row.height,
        candidate_count=len(cands),
        best_iou=best_iou,
        best_segments=best_segments,
        created=_utc(row.created),
    )


def seed_starter_corpus(s: Session, *, root: Path | None = None) -> list[VectorItemSummary]:
    """Idempotently seed the 6 controlled synthetic known-vector fixtures into the corpus."""
    for fix in STARTER_FIXTURES:
        existing = s.scalars(select(VectorItem).where(VectorItem.name == fix.name)).first()
        if existing is not None:
            continue
        source_png = render_fixture_raster(fix)
        src_ref = artifacts.store_bytes(
            s, source_png, kind="source_raster", media_type="image/png", meta={"fixture": fix.name}, root=root
        )
        gt_ref = artifacts.store_text(
            s,
            fix.svg,
            kind="ground_truth_svg",
            media_type="image/svg+xml",
            meta={"fixture": fix.name},
            root=root,
        )
        row = VectorItem(
            name=fix.name,
            stratum=fix.stratum,
            description=fix.description,
            source_sha256=src_ref.sha256,
            ground_truth_svg_sha256=gt_ref.sha256,
            width=fix.width,
            height=fix.height,
            meta_json=json.dumps({"blur_radius": fix.blur_radius, "noise_sigma": fix.noise_sigma, "seed": fix.seed}),
            created=datetime.datetime.now(datetime.UTC),
        )
        s.add(row)
        s.commit()
    return list_items(s)


def import_raster_item(
    s: Session,
    name: str,
    data: bytes,
    *,
    stratum: str = "real_scan",
    description: str = "",
    max_side: int | None = None,
    root: Path | None = None,
) -> VectorItemSummary:
    """Normalise an uploaded or local raster image to RGB PNG and register it in `vector_items`.

    `max_side` scales a larger picture down first: a page scan is thousands of pixels a side, and every metric, render and
    vision call in a run is paid per pixel."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Item name must not be empty.")
    if max_side is not None and max_side < 16:
        raise ValueError("max_side must be at least 16 pixels.")
    with Image.open(io.BytesIO(data)) as im:
        rgb = im.convert("RGB")
        if max_side is not None and max(rgb.size) > max_side:
            rgb.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        width, height = rgb.size
        buf = io.BytesIO()
        rgb.save(buf, format="PNG", optimize=True)
        png_bytes = buf.getvalue()

    src_ref = artifacts.store_bytes(
        s, png_bytes, kind="source_raster", media_type="image/png", meta={"name": clean_name}, root=root
    )
    existing = s.scalars(select(VectorItem).where(VectorItem.name == clean_name)).first()
    if existing is not None:
        source = s.scalars(
            update(VectorItem)
            .where(VectorItem.id == existing.id)
            .values(id=VectorItem.id)
            .returning(VectorItem.source_sha256)
        ).one()
        # The in-memory value is stale if another import changed the source. Adopt the stored value so the assignment
        # below is a real change that the flush writes; otherwise the older import would leave the newer source in place.
        existing.source_sha256 = source
        if source != src_ref.sha256:
            candidate_ids = list(s.scalars(select(VectorCandidate.id).where(VectorCandidate.item_id == existing.id)))
            gates.supersede(s, candidate_ids)
            s.execute(delete(VectorCandidate).where(VectorCandidate.item_id == existing.id))
            existing.ground_truth_svg_sha256 = None
        existing.source_sha256 = src_ref.sha256
        existing.width = width
        existing.height = height
        existing.stratum = stratum
        existing.description = description
        s.commit()
        return get_item_detail(s, existing.id).item

    row = VectorItem(
        name=clean_name,
        stratum=stratum,
        description=description,
        source_sha256=src_ref.sha256,
        ground_truth_svg_sha256=None,
        width=width,
        height=height,
        meta_json="{}",
        created=datetime.datetime.now(datetime.UTC),
    )
    s.add(row)
    s.commit()
    return _item_summary(row, [])


def list_items(s: Session) -> list[VectorItemSummary]:
    """Return all corpus items ordered by id ascending."""
    items = list(s.scalars(select(VectorItem).order_by(VectorItem.id.asc())))
    out: list[VectorItemSummary] = []
    for item in items:
        rows = list(s.scalars(select(VectorCandidate).where(VectorCandidate.item_id == item.id)))
        out.append(_item_summary(item, [_candidate_record(r) for r in rows]))
    return out


def get_item_detail(s: Session, item_id: int) -> VectorItemDetail:
    """Return one corpus item with all its candidates ordered by Pareto + descending IoU."""
    item = s.get(VectorItem, item_id)
    if item is None:
        raise KeyError(f"There is no vectorisation item #{item_id}.")
    rows = list(s.scalars(select(VectorCandidate).where(VectorCandidate.item_id == item_id)))
    cands = [_candidate_record(r) for r in rows]
    cands.sort(key=lambda c: (not c.pareto, -c.metrics.foreground_iou, c.metrics.complexity.segment_count))
    return VectorItemDetail(item=_item_summary(item, cands), candidates=cands)


def mark_pareto_frontier(s: Session, item_id: int) -> None:
    """Recompute and persist `pareto` flags for all candidates of `item_id` on `(IoU ↑, segments ↓)`."""
    rows = list(s.scalars(select(VectorCandidate).where(VectorCandidate.item_id == item_id)))
    parsed = [(r, VectorMetrics.model_validate_json(r.metrics_json)) for r in rows]
    for r, m in parsed:
        dominated = any(
            other_r.id != r.id
            and other_m.foreground_iou >= m.foreground_iou
            and other_m.complexity.segment_count <= m.complexity.segment_count
            and (
                other_m.foreground_iou > m.foreground_iou
                or other_m.complexity.segment_count < m.complexity.segment_count
            )
            for other_r, other_m in parsed
        )
        r.pareto = not dominated
    s.commit()


def _resolve_adapters(backends: list[str] | None) -> list[TracerAdapter]:
    if backends is None:
        return [a for a in ALL_ADAPTERS if a.available()]
    selected: list[TracerAdapter] = []
    for name in backends:
        adapter = get_backend(name)
        if not adapter.available():
            raise ValueError(f"Vectorisation backend {name!r} is not installed on this machine.")
        selected.append(adapter)
    return selected


def run_baseline_sweep(
    s: Session,
    item_id: int,
    *,
    backends: list[str] | None = None,
    root: Path | None = None,
) -> VectorItemDetail:
    """Run all presets of the requested (or all available) baseline backends on `item_id` via a Keel `PipelineRun`."""
    item = s.get(VectorItem, item_id)
    if item is None:
        raise KeyError(f"There is no vectorisation item #{item_id}.")
    adapters = _resolve_adapters(backends)
    _, source_png = artifacts.read_bytes(s, item.source_sha256, root=root)

    stages: list[pipelines.PipelineStage] = []
    created_ids: list[int] = []

    def make_stage(adapter: TracerAdapter, preset: TracerPreset) -> pipelines.DeterministicStage:
        def fn(session: Session, _state: dict[str, Any], art_root: Path | None) -> dict[str, Any]:
            t0 = time.monotonic()
            svg = adapter.trace(source_png, preset.params)
            rendered = render_svg_to_png(svg, width=item.width, height=item.height)
            metrics = compute_metrics(source_png, svg, rendered)
            diff_png = render_diff_png(source_png, rendered)
            wall_ms = int((time.monotonic() - t0) * 1000)

            svg_ref = artifacts.store_text(
                session,
                svg,
                kind="candidate_svg",
                media_type="image/svg+xml",
                meta={"item_id": item.id, "backend": adapter.name, "preset": preset.name},
                root=art_root,
            )
            ren_ref = artifacts.store_bytes(
                session,
                rendered,
                kind="candidate_render",
                media_type="image/png",
                meta={"item_id": item.id, "backend": adapter.name, "preset": preset.name},
                root=art_root,
            )
            diff_ref = artifacts.store_bytes(
                session,
                diff_png,
                kind="candidate_diff",
                media_type="image/png",
                meta={"item_id": item.id, "backend": adapter.name, "preset": preset.name},
                root=art_root,
            )

            existing = session.scalars(
                select(VectorCandidate).where(
                    VectorCandidate.item_id == item.id,
                    VectorCandidate.backend == adapter.name,
                    VectorCandidate.preset == preset.name,
                )
            ).first()
            if existing is not None:
                existing.params_json = json.dumps(preset.params, sort_keys=True)
                existing.svg_sha256 = svg_ref.sha256
                existing.render_sha256 = ren_ref.sha256
                existing.diff_sha256 = diff_ref.sha256
                existing.metrics_json = metrics.model_dump_json()
                existing.wall_ms = wall_ms
                existing.created = datetime.datetime.now(datetime.UTC)
                session.commit()
                created_ids.append(existing.id)
            else:
                cand = VectorCandidate(
                    item_id=item.id,
                    pipeline_run_id=None,
                    backend=adapter.name,
                    preset=preset.name,
                    params_json=json.dumps(preset.params, sort_keys=True),
                    svg_sha256=svg_ref.sha256,
                    render_sha256=ren_ref.sha256,
                    diff_sha256=diff_ref.sha256,
                    metrics_json=metrics.model_dump_json(),
                    wall_ms=wall_ms,
                )
                session.add(cand)
                session.commit()
                created_ids.append(cand.id)
            return {f"{adapter.name}:{preset.name}": {"iou": metrics.foreground_iou, "wall_ms": wall_ms}}

        return pipelines.DeterministicStage(name=f"{adapter.name}:{preset.name}", fn=fn)

    for adapter in adapters:
        for preset in adapter.presets():
            stages.append(make_stage(adapter, preset))

    pipe = pipelines.Pipeline(name=f"vectorise-sweep:{item.name}", stages=stages)
    pr = pipelines.start_pipeline(
        s,
        pipe,
        initial_input={"item_id": item.id, "backends": [a.name for a in adapters]},
        llm_client=llm.StrataModelsClient(),
        artifact_root=root,
    )
    if pr.status == "failed":
        detail = pr.output_json or f"Baseline sweep pipeline #{pr.id} failed."
        raise RuntimeError(f"Baseline sweep failed: {detail}")
    for cid in created_ids:
        row = s.get(VectorCandidate, cid)
        if row is not None:
            row.pipeline_run_id = pr.id
    s.commit()
    mark_pareto_frontier(s, item.id)
    return get_item_detail(s, item.id)
