"""Export the drawings of diagram runs (an experiment's, as `--experiment` tags them) as files for blind judging elsewhere: one folder
per arm with each brief's final SVG and its render as a PNG, and a manifest with each brief's spec and each drawing's scores. strata-models'
`scripts/evals/diagram_arms_blind.py` turns the folder into an eval dataset and recorded candidates, so people can judge specialists, the
agent and the agent started from a specialist's drawing side by side, with the spec shown."""

import json
import re
from pathlib import Path
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.svg import render

from strataagent import artifacts, engine
from strataagent.diagrams import arms, fidelity, harness, specialist_eval, svg_harness
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun, Artifact


def label(arm: str) -> str:
    """A folder-safe name for an arm: `agent`, `specialist-<model>`, `agent+<model>` (an author started from that model's drawing)."""
    kind, _, model = arm.partition("@")
    model = re.sub(r"[^a-z0-9.-]+", "-", model.removeprefix("svgdraw-").lower()).strip("-")
    if kind.startswith(arms.SPECIALIST_PREFIX):
        who = re.sub(r"[^a-z0-9.-]+", "-", kind.removeprefix(arms.SPECIALIST_PREFIX).removeprefix("svgdraw-").lower())
        return f"specialist-{who.strip('-')}"
    name = "agent" if kind in ("svg", "svg:monty_xml") else re.sub(r"[^a-z0-9.-]+", "-", kind.lower()).strip("-")
    return f"{name}+{model}" if model else name


def _arm(spec: engine.RunSpec) -> str | None:
    """The arm name of a run, as `compare` names it (`svg:monty_xml`, `svg:monty_xml@<model>`, `specialist:<model>`), or None for a run
    that is not a diagram arm."""
    ctx = spec.context
    if ctx.get("workload") != "diagram":
        return None
    if str(ctx.get("arm", "")).startswith(arms.SPECIALIST_PREFIX):
        return str(ctx["arm"])
    profile = str(ctx.get("profile") or "")
    name = f"svg:{profile}" if profile else "svg"
    started = ctx.get("start")
    return name + "@" + str(started.get("model") or "") if started else name


def _drawing(s: Session, run: AgentRun, fonts: list[str], root: Path | None) -> tuple[str, bytes] | None:
    """(svg text, png) of a run's final drawing, or None when it has none: a specialist's stored drawing, or the last drawing an author's
    judge approved, rendered here (no replay of the run: it is only its picture that is wanted)."""
    if run.template_name == specialist_eval.TEMPLATE:
        ref = s.scalars(
            select(Artifact).where(Artifact.produced_by_run_id == run.id, Artifact.kind == "diagram_svg")
        ).first()
    else:
        ref = harness.latest_approved(s, run.id)
    if ref is None:
        return None
    text = artifacts.read_bytes(s, ref.sha256, root=root)[1].decode("utf-8")
    return text, render.render_svg_to_png(text, font_files=fonts)


def export(
    s: Session, experiments: list[str], out: Path, briefs: dict[str, str], *, root: Path | None = None
) -> dict[str, Any]:
    """Write every finished drawing of the experiments' runs under `out/<arm label>/<brief stem>.{svg,png}` (the latest run of an arm
    on a brief wins) and `out/manifest.json`. `briefs` maps a brief's title to its stem (corpus file name). Returns the manifest."""
    out.mkdir(parents=True, exist_ok=True)
    specs: dict[str, Any] = {}
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    runs = s.scalars(
        select(AgentRun)
        .where(
            AgentRun.parent_run_id.is_(None),
            AgentRun.template_name.in_([harness.TEMPLATE, svg_harness.TEMPLATE, specialist_eval.TEMPLATE]),
            AgentRun.status.in_(["done", "budget_exhausted"]),
        )
        .order_by(AgentRun.id)
    ).all()
    for run in runs:
        spec = engine.RunSpec.model_validate_json(run.spec_json)
        name = spec.context.get("experiment")
        arm = _arm(spec)
        stem = briefs.get(str(spec.context.get("brief", {}).get("title", "")))
        if name not in experiments or arm is None or stem is None:
            continue
        brief = DiagramBrief.model_validate(spec.context["brief"])
        fonts = [str(f) for f in cast(list[Any], spec.context.get("font_files") or [])]
        got = _drawing(s, run, fonts, root)
        got_fidelity = fidelity.stored(s, run.id, brief)
        spent = arms.tree_cost(s, run.id)
        s.commit()  # nothing is held open while the next drawing renders
        if got is None:
            continue
        svg, png = got
        folder = out / label(arm)
        folder.mkdir(exist_ok=True)
        (folder / f"{stem}.svg").write_text(svg, encoding="utf-8")
        (folder / f"{stem}.png").write_bytes(png)
        specs[stem] = brief.model_dump(mode="json")
        latest[(label(arm), stem)] = {  # the latest run of an arm on a brief wins
            "arm": label(arm),
            "brief": stem,
            "run_id": run.id,
            "experiment": name,
            "fidelity": got_fidelity.score if got_fidelity is not None else None,
            "seconds": spent.seconds,
            "steps": spent.steps,
        }
    manifest = {"briefs": specs, "drawings": [latest[k] for k in sorted(latest)]}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest
