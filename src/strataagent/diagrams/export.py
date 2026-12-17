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
from strataagent.diagrams import arms, fidelity, harness, layout, overview, specialist_eval, svg_harness
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun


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
    if ctx.get("arm") != svg_harness.ARM:
        return "shapes"
    profile = str(ctx.get("profile") or "")
    name = f"svg:{profile}" if profile else "svg"
    started = ctx.get("start")
    return name + "@" + str(started.get("model") or "") if started else name


def _drawing(s: Session, run: AgentRun, fonts: list[str], root: Path | None) -> tuple[str, bytes, bool] | None:
    """(svg text, png, unapproved) of a run's final drawing, or None when it has none: a specialist's stored drawing, or the last
    drawing an author's judge approved, rendered here (no replay of the run: it is only its picture that is wanted). A run the
    judge approved nothing in gives its stored best-checking version, flagged unapproved."""
    unapproved = False
    if run.template_name == specialist_eval.TEMPLATE:
        shas = specialist_eval.svg_shas(s, run)
        sha = shas[0] if shas else None
    else:
        ref = harness.latest_approved(s, run.id)
        if ref is None:
            ref = harness.latest_unapproved(s, run.id)
            unapproved = ref is not None
        sha = ref.sha256 if ref is not None else None
    if sha is None:
        return None
    text = artifacts.read_bytes(s, sha, root=root)[1].decode("utf-8")
    return text, render.render_svg_to_png(text, font_files=fonts), unapproved


def _answer(row: AgentRun) -> str:
    return str(cast(dict[str, Any], json.loads(row.outcome_json or "{}")).get("summary") or "")


def _steps(
    s: Session, helpers: list[AgentRun], run_id: int, spec: engine.RunSpec, brief: DiagramBrief
) -> list[dict[str, Any]]:
    """What came before the author's first turn, as steps (role, model, what was sent, what answered) for the eval's Outputs tab: the layout
    the planner wrote and the words a specialist drew from, or the overview a brief was written with (forward from the spec, or backwards from
    a finished drawing). `helpers` are the layout and overview runs, oldest first."""
    title, name = brief.title, spec.context.get("experiment")
    start = spec.context.get("start")
    steps: list[dict[str, Any]] = []
    if start and str(start.get("model") or "").startswith(layout.PREFIX):
        planner, _, drawer = str(start["model"]).removeprefix(layout.PREFIX).partition(layout.SPLIT)
        found = [
            r
            for r in helpers
            if r.template_name == layout.TEMPLATE
            and r.id < run_id
            and engine.RunSpec.model_validate_json(r.spec_json).context.get("experiment") == name
            and engine.RunSpec.model_validate_json(r.spec_json).context.get("brief", {}).get("title") == title
        ]
        if found:
            row = found[-1]
            answer = _answer(row)
            steps.append(
                {
                    "role": "layout",
                    "model": planner,
                    "sent": engine.RunSpec.model_validate_json(row.spec_json).initial_user_message,
                    "answer": answer,
                    "run_s": None,
                }
            )
            if drawer:
                try:
                    words = layout.description(brief, layout.parse(answer, brief))
                except ValueError:
                    words = ""
                steps.append(
                    {
                        "role": "draw",
                        "model": drawer,
                        "sent": words,
                        "answer": "a first drawing, the left picture of this arm's start",
                    }
                )
    elif brief.overview.strip():
        for r in helpers:
            if (
                r.template_name in (overview.TEMPLATE, overview.TEMPLATE_BACK)
                and _answer(r).strip() == brief.overview.strip()
            ):
                steps.append(
                    {
                        "role": "overview, written backwards from a finished drawing"
                        if r.template_name == overview.TEMPLATE_BACK
                        else "overview, written with the spec",
                        "model": r.model,
                        "sent": engine.RunSpec.model_validate_json(r.spec_json).initial_user_message,
                        "answer": brief.overview.strip(),
                    }
                )
                break
    return steps


def export(
    s: Session,
    experiments: list[str],
    out: Path,
    briefs: dict[str, str],
    *,
    root: Path | None = None,
    rename: dict[tuple[str, str], str] | None = None,
) -> dict[str, Any]:
    """Write every finished drawing of the experiments' runs under `out/<arm label>/<brief stem>.{svg,png}` (the latest run of an arm
    on a brief wins) and `out/manifest.json`. `briefs` maps a brief's title to its stem (corpus file name). Returns the manifest. An arm
    that began from a picture (a specialist's, or a layout sketch) also gets `<stem>.start.svg/.png` beside its drawing, and each drawing
    lists the steps before the author's first turn. `rename` maps (experiment, arm label) to another label, so one arm of the same kind in
    two experiments (the plain agent with and without an overview in its brief) stays two arms."""
    out.mkdir(parents=True, exist_ok=True)
    specs: dict[str, Any] = {}
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    # Plain values first: a commit below expires every loaded object, and each drawing renders with no transaction open.
    todo = [
        (r.id, r.template_name, r.spec_json)
        for r in s.scalars(
            select(AgentRun)
            .where(
                AgentRun.parent_run_id.is_(None),
                AgentRun.template_name.in_([harness.TEMPLATE, svg_harness.TEMPLATE, specialist_eval.TEMPLATE]),
                AgentRun.status.in_(["done", "budget_exhausted", "blocked", "failed"]),
            )
            .order_by(AgentRun.id)
        )
    ]
    skipped: list[dict[str, Any]] = []
    helpers = list(
        s.scalars(
            select(AgentRun)
            .where(AgentRun.template_name.in_([layout.TEMPLATE, overview.TEMPLATE, overview.TEMPLATE_BACK]))
            .order_by(AgentRun.id)
        )
    )
    s.commit()
    for run_id, _template, spec_json in todo:
        spec = engine.RunSpec.model_validate_json(spec_json)
        name = spec.context.get("experiment")
        arm = _arm(spec)
        stem = briefs.get(str(spec.context.get("brief", {}).get("title", "")))
        if name not in experiments or arm is None or stem is None:
            continue
        try:
            brief = DiagramBrief.model_validate(spec.context["brief"])
            fonts = [str(f) for f in cast(list[Any], spec.context.get("font_files") or [])]
            run = s.get_one(AgentRun, run_id)
            got = _drawing(s, run, fonts, root)
            got_fidelity = fidelity.stored(s, run_id, brief)
            spent = arms.tree_cost(s, run_id)
            steps = _steps(s, helpers, run_id, spec, brief)
            started = cast(dict[str, Any], spec.context.get("start") or {})
            start_xml = str(started.get("xml") or "")
            if start_xml and not start_xml.lstrip().startswith(
                "<svg"
            ):  # the start is the part `draft`: put it on the brief's canvas
                start_xml = (
                    f'<svg xmlns="http://www.w3.org/2000/svg" width="{brief.width}" height="{brief.height}" '
                    f'viewBox="0 0 {brief.width} {brief.height}"><rect width="{brief.width}" height="{brief.height}" '
                    f'fill="{brief.background}"/>{start_xml}</svg>'
                )
            start_png = render.render_svg_to_png(start_xml, font_files=fonts) if start_xml else None
        except (
            KeyError,
            ValueError,
            OSError,
            RuntimeError,
        ) as e:  # one unreadable drawing is a line in the manifest, not the end of the export
            skipped.append({"arm": label(arm), "brief": stem, "run_id": run_id, "error": str(e)})
            s.rollback()
            continue
        s.commit()  # nothing is held open while the next drawing renders
        if got is None:
            continue
        svg, png, unapproved = got
        arm_label = (rename or {}).get((str(name), label(arm)), label(arm))
        folder = out / arm_label
        folder.mkdir(exist_ok=True)
        (folder / f"{stem}.svg").write_text(svg, encoding="utf-8")
        (folder / f"{stem}.png").write_bytes(png)
        if start_xml and start_png is not None:
            (folder / f"{stem}.start.svg").write_text(start_xml, encoding="utf-8")
            (folder / f"{stem}.start.png").write_bytes(start_png)
        specs[stem] = brief.model_copy(update={"overview": ""}).model_dump(mode="json")
        latest[(arm_label, stem)] = {  # the latest run of an arm on a brief wins
            "arm": arm_label,
            "start": bool(start_xml),
            "before": steps,
            "brief": stem,
            "run_id": run_id,
            "experiment": name,
            "unapproved": unapproved,  # the judge approved nothing: this is the best-checking version it drew
            "fidelity": got_fidelity.score if got_fidelity is not None else None,
            "seconds": spent.seconds,
            "steps": spent.steps,
        }
    manifest = {"briefs": specs, "drawings": [latest[k] for k in sorted(latest)], "skipped": skipped}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest
