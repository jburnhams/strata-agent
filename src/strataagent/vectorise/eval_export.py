"""Export vectorisation corpus items and candidates into `strata-models`'s HTTP evals framework.

Uses `strata-models`'s `PUT /api/evals/datasets/{name}`, `PUT /api/evals/{name}/spec`, and
`PUT /api/evals/{name}/outputs/{candidate}` endpoints so `strata-agent` arms get paired statistics,
Markdown reports, model judges, and blind visual judging without duplicating eval machinery."""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.clients import models as sm
from strata_python.contracts import ApiModel

from strataagent import artifacts, settings
from strataagent.models import VectorCandidate, VectorItem

HttpPutFn = Callable[[str, dict[str, Any]], dict[str, Any]]

VECTORISE_EVAL_METRICS: tuple[str, ...] = (
    "vec_ink_f1",
    "vec_ssim",
    "vec_tone",
    "vec_colour",
    "vec_kb",
    "vec_nodes",
    "failed",
)


class EvalExportSummary(ApiModel):
    """Summary returned after pushing a vectorisation experiment to `strata-models`."""

    experiment: str
    dataset: str
    items: int
    candidates: list[str]
    baseline: str
    recorded_outputs: int


def export_vectorise_eval(
    s: Session,
    *,
    experiment_name: str,
    dataset_name: str | None = None,
    baseline: str | None = None,
    candidates: Sequence[str] | None = None,
    policy: str | None = None,
    base_url: str | None = None,
    root: Path | None = None,
    put_fn: HttpPutFn | None = None,
) -> EvalExportSummary:
    """Export `VectorItem`s and their `VectorCandidate`s to `strata-models` over HTTP."""
    items = list(s.scalars(select(VectorItem).order_by(VectorItem.id.asc())).all())
    if not items:
        raise ValueError("No vectorisation items exist to export; seed or import items first.")
    by_item_id = {it.id: it for it in items}

    cand_q = select(VectorCandidate).order_by(VectorCandidate.id.asc())
    if policy:
        cand_q = cand_q.where(VectorCandidate.preset == policy)
    cand_rows = list(s.scalars(cand_q).all())
    if not cand_rows:
        raise ValueError("No vectorisation candidates exist to export; run a sweep or agent arm first.")

    # Name each candidate uniquely: `backend` if filtered to a single policy, else `backend:preset`.
    grouped: dict[str, list[VectorCandidate]] = {}
    for row in cand_rows:
        if row.item_id not in by_item_id:
            continue
        label = row.backend if policy else f"{row.backend}:{row.preset}"
        if candidates and label not in candidates and row.backend not in candidates:
            continue
        grouped.setdefault(label, []).append(row)

    if not grouped:
        raise ValueError("No candidates matched the requested filter.")

    sorted_labels = sorted(grouped)
    chosen_baseline = baseline or sorted_labels[0]
    if chosen_baseline not in grouped:
        raise ValueError(f"Baseline {chosen_baseline!r} is not among exported candidates {sorted_labels}.")

    ds_name = dataset_name or experiment_name
    ds_items: list[dict[str, Any]] = []
    for it in items:
        src_path = artifacts.artifact_path(s, it.source_sha256, root=root)
        ds_items.append(
            {
                "id": it.name,
                "input": {"image": str(src_path)},
                "tags": {"stratum": it.stratum},
            }
        )

    url = base_url or str(settings.SETTINGS.get("models_url"))
    description = f"Exported from strata-agent ({len(ds_items)} vectorise items)"
    spec_body: dict[str, Any] = {
        "question": f"Vectorisation comparison exported from strata-agent ({experiment_name})",
        "role": "vectorise",
        "dataset": ds_name,
        "metrics": list(VECTORISE_EVAL_METRICS),
        "decision": {"primary": "vec_ink_f1", "baseline": chosen_baseline, "min_effect": 0.01},
        "candidates": [{"name": label, "model": f"strata-agent:{label}"} for label in sorted_labels],
    }

    if put_fn is not None:
        q_ds = urllib.parse.quote(ds_name, safe="")
        q_exp = urllib.parse.quote(experiment_name, safe="")
        put_fn(f"/api/evals/datasets/{q_ds}", {"description": description, "items": ds_items})
        put_fn(f"/api/evals/{q_exp}/spec", spec_body)
    else:
        sm.put_eval_dataset(ds_name, ds_items, description=description, base_url=url)
        sm.put_eval_spec(experiment_name, spec_body, base_url=url)

    recorded_total = 0
    for label in sorted_labels:
        records: list[dict[str, Any]] = []
        for c in grouped[label]:
            item = by_item_id[c.item_id]
            _svg_ref, svg_bytes = artifacts.read_bytes(s, c.svg_sha256, root=root)
            render_path = artifacts.artifact_path(s, c.render_sha256, root=root)
            svg_text = svg_bytes.decode("utf-8")
            metrics_obj: dict[str, Any] = json.loads(c.metrics_json)
            output: dict[str, Any] = {
                "svg": svg_text,
                "path": str(render_path),
                "bytes": len(svg_bytes),
                "metrics": metrics_obj,
            }
            complexity = metrics_obj.get("complexity")
            if isinstance(complexity, dict):
                seg_count: Any = complexity.get("segment_count")  # pyright: ignore[reportUnknownMemberType,reportUnknownVariableType]
                if isinstance(seg_count, int):
                    output["nodes"] = seg_count
            records.append(
                {
                    "item_id": item.name,
                    "output": output,
                    "run_s": round(c.wall_ms / 1000.0, 4),
                }
            )
        if put_fn is not None:
            q_exp = urllib.parse.quote(experiment_name, safe="")
            q_cand = urllib.parse.quote(label, safe="")
            put_fn(f"/api/evals/{q_exp}/outputs/{q_cand}", {"records": records})
        else:
            sm.put_eval_outputs(experiment_name, label, records, base_url=url)
        recorded_total += len(records)

    return EvalExportSummary(
        experiment=experiment_name,
        dataset=ds_name,
        items=len(ds_items),
        candidates=sorted_labels,
        baseline=chosen_baseline,
        recorded_outputs=recorded_total,
    )
