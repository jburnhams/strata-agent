"""What a diagram run was started from, for its page and for judging elsewhere: the starting picture, the steps that came before the author's
first turn (the layout a planner wrote, the descriptions of the parts, the overview, the words a one-go drawing came from) and the parts drawn
on their own. The runs of those steps are recorded like any other run (linked to the author's run, or, for runs made before they were
linked, found by the brief and the experiment)."""

import json
from typing import Any, cast

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel
from strata_python.svg import render

from strataagent import artifacts, engine
from strataagent.diagrams import components, gold, harness, layout, overview
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun

HELPERS = (
    layout.TEMPLATE,
    overview.TEMPLATE,
    overview.TEMPLATE_BACK,
    components.TEMPLATE,
    gold.TEMPLATE,
)
MAX_ANSWER = 6000  # a drawing's SVG text shown as a step's answer is cut here


class PlanStep(ApiModel):
    """One step before the author's first turn: what a model was sent and what it answered."""

    role: str
    model: str
    sent: str
    answer: str


class PlanPart(ApiModel):
    """One element drawn on its own by an agent run of its own."""

    element: str
    run_id: int
    sha256: str | None = None


class RunPlan(ApiModel):
    """The starting picture, the steps before the author's first turn and the parts of one diagram run (all empty for a run that started blank)."""

    start_sha256: str | None = None
    start_model: str = ""
    steps: list[PlanStep] = Field(default_factory=lambda: [])
    parts: list[PlanPart] = Field(default_factory=lambda: [])


def start_document(brief: DiagramBrief, xml: str) -> str:
    """The starting draft (the part `draft`) as a whole SVG document on the brief's canvas; empty stays empty."""
    if not xml or xml.lstrip().startswith("<svg"):
        return xml
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{brief.width}" height="{brief.height}" '
        f'viewBox="0 0 {brief.width} {brief.height}"><rect width="{brief.width}" height="{brief.height}" '
        f'fill="{brief.background}"/>{xml}</svg>'
    )


def _answer(row: AgentRun) -> str:
    return str(cast(dict[str, Any], json.loads(row.outcome_json or "{}")).get("summary") or "")


def _spec(row: AgentRun) -> engine.RunSpec:
    return engine.RunSpec.model_validate_json(row.spec_json)


def steps_before(
    helpers: list[AgentRun], run_id: int, spec: engine.RunSpec, brief: DiagramBrief
) -> list[dict[str, Any]]:
    """The steps before the author's first turn of run `run_id`, oldest first, from `helpers` (the layout, overview, components and gold-draw runs,
    oldest first): each {role, model, sent, answer}."""
    title, name = brief.title, spec.context.get("experiment")
    start = cast(dict[str, Any], spec.context.get("start") or {})
    start_model = str(start.get("model") or "")

    def mine(template: str) -> AgentRun | None:
        """The latest helper run of that template made for this author run: linked to it, else of the same brief and experiment before it."""
        found = [
            r
            for r in helpers
            if r.template_name == template
            and (
                r.parent_run_id == run_id
                or (
                    r.parent_run_id is None
                    and r.id < run_id
                    and _spec(r).context.get("experiment") == name
                    and (_spec(r).context.get("brief", {}).get("title") or _spec(r).context.get("title")) == title
                )
            )
        ]
        return found[-1] if found else None

    steps: list[dict[str, Any]] = []
    if start_model.startswith(layout.PREFIX) or start_model.startswith((components.PREFIX, components.FULL_PREFIX)):
        planner = start_model.partition(":")[2].partition(layout.SPLIT)[0]
        drawer = start_model.partition(layout.SPLIT)[2]
        row = mine(layout.TEMPLATE)
        if row is not None:
            answer = _answer(row)
            steps.append(
                {"role": "layout", "model": planner, "sent": _spec(row).initial_user_message, "answer": answer}
            )
            if drawer and start_model.startswith(layout.PREFIX):
                try:
                    words = layout.description(brief, layout.parse(answer, brief))
                except ValueError:
                    words = ""
                steps.append(
                    {"role": "draw", "model": drawer, "sent": words, "answer": "a first drawing, the start of this arm"}
                )
        part = mine(components.TEMPLATE)
        if part is not None and start_model.startswith((components.PREFIX, components.FULL_PREFIX)):
            steps.append(
                {
                    "role": "components",
                    "model": planner,
                    "sent": _spec(part).initial_user_message,
                    "answer": _answer(part),
                }
            )
    elif start_model.startswith(gold.PREFIX):
        drawn = mine(gold.TEMPLATE)
        if drawn is not None:
            steps.append(
                {
                    "role": "drawn in one go from the description",
                    "model": drawn.model,
                    "sent": _spec(drawn).initial_user_message,
                    "answer": _answer(drawn)[:MAX_ANSWER],
                }
            )
        else:
            steps.append(
                {
                    "role": "drawn in one go from the description",
                    "model": start_model.removeprefix(gold.PREFIX),
                    "sent": "",
                    "answer": "",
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
                        "sent": _spec(r).initial_user_message,
                        "answer": brief.overview.strip(),
                    }
                )
                break
    return steps


def run_plan(s: Session, run_id: int, *, root: Any = None) -> RunPlan:
    """The plan of a diagram run: its starting picture (rendered and stored when first asked for), the steps before its first turn and its parts."""
    row = s.get(AgentRun, run_id)
    if row is None:
        raise KeyError(f"There is no run {run_id}.")
    spec = _spec(row)
    if spec.context.get("workload") != "diagram" or "brief" not in spec.context:
        return RunPlan()
    brief = DiagramBrief.model_validate(spec.context["brief"])
    start = cast(dict[str, Any], spec.context.get("start") or {})
    out = RunPlan(start_model=str(start.get("model") or ""))
    xml = start_document(brief, str(start.get("xml") or ""))
    if xml:
        fonts = [str(f) for f in cast(list[Any], spec.context.get("font_files") or [])]
        png = render.render_svg_to_png(xml, font_files=fonts)
        out.start_sha256 = artifacts.store_bytes(
            s, png, kind="diagram_start_png", media_type="image/png", produced_by_run_id=run_id, root=root
        ).sha256
    helpers = list(
        s.scalars(
            select(AgentRun)
            .where(AgentRun.template_name.in_(HELPERS), AgentRun.id < run_id)
            .where(AgentRun.spec_json.contains(json.dumps(brief.title)[1:-1]) | (AgentRun.parent_run_id == run_id))
            .order_by(AgentRun.id)
        )
    )
    out.steps = [PlanStep.model_validate(x) for x in steps_before(helpers, run_id, spec, brief)]
    children = s.scalars(
        select(AgentRun)
        .where(AgentRun.parent_run_id == run_id, AgentRun.template_name == row.template_name)
        .order_by(AgentRun.id)
    )
    for child in children:
        child_brief = cast(dict[str, Any], _spec(child).context.get("brief") or {})
        elements = cast(list[dict[str, Any]], child_brief.get("elements") or [])
        if child_brief.get("region") is None or len(elements) != 1:
            continue
        ref = harness.latest_approved(s, child.id) or harness.latest_unapproved(s, child.id)
        out.parts.append(
            PlanPart(
                element=str(elements[0].get("id", "")).removeprefix("draft__"),
                run_id=child.id,
                sha256=ref.sha256 if ref else None,
            )
        )
    return out
