"""The best case for a starting drawing: a picture drawn in one go from a simple description of the finished picture.

`diagram-overview --drawings` writes, from the agent's own finished drawing, a description of it that keeps only the main shapes, their
layout and their colours (no labels, no detail). Here that description (`brief.overview` of such a corpus) is drawn once, by an LLM or by a
specialist text-to-SVG model, and the author starts from that drawing. The description is taken from a result, so the arm is not a method but
a bound: how good a start could be if the layout were right, and whether the author does better from it than from a blank picture.

`gold:<model>`: a model whose name starts with `svgdraw-` is a specialist; any other is an LLM asked for the SVG."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from sqlalchemy.orm import Session

from strataagent import engine, llm
from strataagent.diagrams import specialist
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup

PREFIX = "gold:"
TEMPLATE = "diagram.gold-draw"
SPECIALIST_MARK = "svgdraw-"

SYSTEM = """You draw a picture in one go as SVG from a short description of it. Follow the description: the main shapes, where they sit on the \
canvas and their colours. Keep it simple: flat shapes, no text, no detail the description does not give. Use only the colours of the palette \
given. Answer with the complete SVG document only (<svg ...>...</svg>), its viewBox the canvas size."""


def is_specialist(model: str) -> bool:
    return model.startswith(SPECIALIST_MARK)


def task_text(brief: DiagramBrief, description: str) -> str:
    palette = ", ".join(f"{role} {value}" for role, value in brief.palette.items())
    return (
        f"Canvas: {brief.width} x {brief.height} pixels, background {brief.background}.\n"
        + (f"Palette: {palette}\n" if palette else "")
        + f"Description:\n{description.strip()}"
    )


def _svg(answer: str) -> str:
    """The SVG document in an answer: when it holds several (a fragment, then the whole), the longest."""
    found = re.findall(r"<svg\b.*?</svg>", answer, re.DOTALL)
    if not found:
        raise ValueError("the model's answer holds no complete SVG document.")
    return max(found, key=len)


def draft(
    s: Session,
    brief: DiagramBrief,
    *,
    model: str,
    client: llm.LlmClient,
    root: Path | None = None,
    experiment: str | None = None,
    run: Callable[..., dict[str, Any]] | None = None,
) -> tuple[str, dict[str, Any]]:
    """(xml, info): the description of the brief (its `overview`) drawn once, fitted to the canvas as the part `draft`. Raises ValueError
    (no description, or a drawing that cannot be used) or RuntimeError (the model could not be asked)."""
    description = brief.overview.strip()
    if not description:
        raise ValueError("the brief has no description to draw from (write one with `diagram-overview --drawings`).")
    box = (0.0, 0.0, float(brief.width), float(brief.height))
    if is_specialist(model):
        got = specialist.ask(description, model=model, run=run or specialist.runner(), size=(brief.width, brief.height))
        xml, _ = specialist.fit(str(got.get("svg") or ""), specialist.DRAFT_ID, box, brief)
        return xml, {"run_ids": [], "description": description}
    spec = engine.RunSpec(
        template_name=TEMPLATE,
        system_prompt=SYSTEM,
        model=model,
        priority="high",
        initial_user_message=task_text(brief, description),
        max_tokens=8000,
        context={"title": brief.title, **({"experiment": experiment} if experiment else {})},
        budgets=engine.RunBudgets(max_turns=1, max_cost_usd=0.5),
    )
    made_ids: list[int] = []
    problem = "no answer"
    for _attempt in range(2):
        made = engine.create_run(s, spec)
        made_ids.append(made.id)
        finished = engine.drive_or_yield(s, made.id, llm_client=client, tools=ToolGroup([]), artifact_root=root)
        row: AgentRun = finished or s.get_one(AgentRun, made.id)
        outcome = cast(dict[str, Any], json.loads(row.outcome_json or "{}"))
        if row.status != "done":
            raise RuntimeError(str(outcome.get("error") or f"the drawing run ended {row.status}"))
        try:
            xml, _ = specialist.fit(_svg(str(outcome.get("summary") or "")), specialist.DRAFT_ID, box, brief)
            return xml, {"run_ids": made_ids, "description": description}
        except ValueError as e:
            problem = str(e)
    raise ValueError(problem)
