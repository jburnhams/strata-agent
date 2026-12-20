"""A layout overview written with the specification: where things go in broad terms, as part of the brief the author reads.

A brief's specification is long, and an author that places every element at once from it draws a worse picture than one that starts from a
rough arrangement and refines it (a specialist's poor drawing, used as the start, beat a blank page). The overview is that arrangement in
words, written by the model that reads the whole specification, the judge's part included, and then handed to the author as one more part of
the brief: the picture's reading order and focus, which things sit where, roughly how big each is. It states no check, no fact and no
judging criterion, only the plan, so it does not give the answer key away.

`diagram-overview` adds it to every brief of a corpus folder (written to another folder; the corpus itself is changed by hand)."""

import json
from pathlib import Path
from typing import Any, cast

from sqlalchemy.orm import Session

from strataagent import engine, llm
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup

TEMPLATE = "diagram.overview"
TEMPLATE_BACK = "diagram.overview.back"
MAX_WORDS = 160

SYSTEM = f"""You write the layout overview of a picture that someone else will draw. You are given the whole brief: the canvas, the \
elements (with ids), the labels, how things must sit, the requirements, and the detailed specification of a good picture (what it is for, \
facts, checks, composition, style).

Write the overview in plain words, in at most {MAX_WORDS} words, as a plan for the arrangement of the whole picture: where the main things \
go on the canvas (top, bottom, left, right, centre, and roughly how much of the width or height each takes), the reading order and the \
focus, what sits in front of what, and where the labels go. Name each element by its id. Leave out colour, style, detail and how to draw \
anything, and do not list checks, facts or what to avoid: it is a layout, not a specification. Answer with the overview text only."""


SYSTEM_BACK = f"""You are given the finished SVG drawing of a picture. Describe its layout so that someone could redraw its broad shape from the \
description alone: where the main shapes sit on the canvas (top, bottom, left, right, centre, and roughly how much of the width and height \
each takes, in pixels of the canvas), their basic forms (rectangle, circle, line, blob), their main colours, what sits in front of what, and \
the reading order. Write plain words, at most {MAX_WORDS} words. Leave out every detail, every text and label (do not mention what the \
labels say), small marks and decoration. Answer with the description only."""


def ask(
    s: Session,
    brief: DiagramBrief,
    *,
    model: str,
    client: llm.LlmClient,
    root: Path | None = None,
    experiment: str | None = None,
    drawing: str | None = None,
) -> str:
    """The overview of `brief` by `model`, from one stored run of the overview template (one retry on an empty answer). With `drawing` (a
    finished SVG) it is written backwards from that drawing alone instead. Raises RuntimeError when the model cannot be asked or says
    nothing."""
    spec = engine.RunSpec(
        template_name=TEMPLATE_BACK if drawing else TEMPLATE,
        system_prompt=SYSTEM_BACK if drawing else SYSTEM,
        model=model,
        priority="high",
        initial_user_message=(
            f"Canvas {brief.width} x {brief.height}.\n\n{drawing}"
            if drawing
            else brief.model_copy(update={"overview": ""}).model_dump_json(indent=1, exclude_defaults=True)
        ),
        max_tokens=2000,
        context={"title": brief.title, **({"experiment": experiment} if experiment else {})},
        budgets=engine.RunBudgets(max_turns=1, max_cost_usd=0.5),
    )
    for _attempt in range(2):
        made = engine.create_run(s, spec)
        finished = engine.drive_or_yield(s, made.id, llm_client=client, tools=ToolGroup([]), artifact_root=root)
        row: AgentRun = finished or s.get_one(AgentRun, made.id)
        outcome = cast(dict[str, Any], json.loads(row.outcome_json or "{}"))
        if row.status != "done":
            raise RuntimeError(str(outcome.get("error") or f"the overview run ended {row.status}"))
        text = str(outcome.get("summary") or "").strip()
        if text:
            return text
    raise RuntimeError("the model wrote no overview.")


def add_to_corpus(
    s: Session,
    src: Path,
    out: Path,
    *,
    model: str,
    client: llm.LlmClient,
    tiers: set[str] | None = None,
    experiment: str | None = None,
    drawings: Path | None = None,
) -> list[str]:
    """Write every brief of the corpus folder `src` (optionally only the tiers, by file name) to `out` with its overview, and copy the index;
    returns the titles done. A brief that already has an overview keeps it. With `drawings` (a folder of `<brief>.svg` files, the finished
    drawings of an earlier run) the overview is written backwards from the drawing, and a brief with no drawing is left out: the upper bound of
    what a good overview could give."""
    out.mkdir(parents=True, exist_ok=True)
    if (src / "index.json").is_file():
        (out / "index.json").write_text((src / "index.json").read_text())
    done: list[str] = []
    for f in sorted(src.glob("*.json")):
        if f.name == "index.json" or (tiers and f.name[1:2] not in tiers):
            continue
        raw = cast(dict[str, Any], json.loads(f.read_text()))
        brief = DiagramBrief.model_validate(raw)
        svg = drawings / f"{f.stem}.svg" if drawings else None
        if svg is not None and not svg.is_file():
            continue
        if not brief.overview.strip():
            raw["overview"] = ask(
                s, brief, model=model, client=client, experiment=experiment, drawing=svg.read_text() if svg else None
            )
            s.commit()
        (out / f.name).write_text(json.dumps(raw, indent=1) + "\n")
        done.append(brief.title)
    return done
