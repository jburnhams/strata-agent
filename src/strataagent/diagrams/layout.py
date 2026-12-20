"""A layout sketch as the author's starting drawing: one model call turns the brief into where each element goes, in simple shapes.

The specialist models' drawings are poor on their own (a fidelity score of 0.02 to 0.07) yet an author that starts from one beats an author
that starts from a blank page, which suggests a rough first arrangement is worth more than the quality of its pieces: the briefs are long,
and placing everything at once is the hard part. This is that arrangement alone, asked for as plainly as possible: one block per brief
element, a rectangle, an ellipse, a triangle or a line at the position the brief's relations ask for, in the brief's colours, with no
detail and no words. It becomes the part `draft`, as a specialist's drawing does, and the author refines or replaces it.

The model sees only what the author sees (the brief's elements, labels, relations and requirements), never the judge's specification."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import engine, llm
from strataagent.diagrams import specialist
from strataagent.diagrams.brief import HEX, DiagramBrief
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup

TEMPLATE = "diagram.layout"
PREFIX = "layout:"  # an arm `svg:monty_xml@layout:<model>` starts from this model's layout sketch; `layout:<model>+<specialist>`:
# the specialist draws the picture from the layout's description, and the author starts from that
SPLIT = "+"
SHAPES = ("rect", "ellipse", "triangle", "line")

SYSTEM = """You plan where things go in a picture, before anyone draws it. You are given a brief: the canvas, the things the picture \
must contain (each with an id), the words it prints, and how the things must sit relative to each other. Answer with the layout only.

Answer with one JSON object and nothing else: {"blocks": [{"id": "<element id>", "shape": "rect" | "ellipse" | "triangle" | "line", \
"x": <left>, "y": <top>, "w": <width>, "h": <height>, "fill": "<a palette role>"}]}.

Rules:
- One block per element of the brief, with that element's id, and no other block. Use the simplest shape that stands for it. A block is \
a box on the canvas; for a line, x and y are one end and w and h the vector to the other.
- Everything inside the canvas, in pixels, origin top-left. Leave room around the blocks for the words the picture prints.
- Satisfy every relation of the brief (left of, above, inside, near...): the boxes themselves must show it.
- Give things the size they have in life relative to each other, and use the canvas well: a layout with everything small in a corner is wrong.
- No detail, no decoration, no text: the arrangement and the rough size and colour of each thing is the whole answer.
- fill is one of the palette roles listed, chosen for what the thing is."""


class Block(ApiModel):
    id: str
    shape: str = "rect"
    x: float
    y: float
    w: float  # a line's vector may point left or up: the sign is kept for it
    h: float
    fill: str = ""


def task_text(brief: DiagramBrief) -> str:
    """The brief as the layout model reads it: what the author sees, nothing of the judge's specification."""
    out = [
        f"Picture: {brief.title.strip()}",
        f"Canvas: {brief.width} x {brief.height} pixels, background {brief.background}.",
    ]
    if brief.palette:
        out.append("Palette roles: " + ", ".join(f"{role} {value}" for role, value in brief.palette.items()))
    out.append("Elements:")
    out += [f"- {e.id}: {e.what}" for e in brief.elements]
    if brief.labels:
        out.append("Words the picture prints (leave room): " + "; ".join(brief.labels))
    if brief.relations:
        out.append("Relations:")
        out += [f"- {r.a} {r.relation} {r.b}" for r in brief.relations]
    out.append("Requirements:")
    out += [f"- {q}" for q in brief.requirements]
    return "\n".join(out)


def parse(text: str, brief: DiagramBrief) -> list[Block]:
    """The blocks of an answer, lenient where the intent is clear (a fence around the JSON, a block for an unknown id is dropped, a
    missing block is not invented) and strict otherwise: ValueError says what to change."""
    found = re.search(r"\{.*\}", text, re.DOTALL)
    if found is None:
        raise ValueError("the layout answer holds no JSON object.")
    try:
        raw = cast(dict[str, Any], json.loads(found.group(0)))
    except json.JSONDecodeError as e:
        raise ValueError(f"the layout answer is not valid JSON ({e}).") from e
    items = cast(list[Any], raw.get("blocks") or [])
    ids = {e.id for e in brief.elements}
    blocks: list[Block] = []
    seen: set[str] = set()
    for item in items:
        try:
            block = Block.model_validate(item)
        except ValueError:
            continue
        if block.shape not in SHAPES:
            block = block.model_copy(
                update={"shape": "rect"}
            )  # a shape the prompt does not offer is drawn as the box it is
        if block.shape != "line" and block.w <= 0:
            continue  # a box with no width cannot be drawn
        if block.id in ids and block.id not in seen:
            seen.add(block.id)
            blocks.append(block)
    if not blocks:
        raise ValueError("the layout answer places none of the brief's elements.")
    return blocks


def _colour(brief: DiagramBrief, fill: str) -> str:
    if fill in brief.palette:
        return brief.palette[fill]
    if HEX.match(fill):
        return fill  # snapped to the palette when the draft is fitted
    return brief.palette.get("ink") or next(iter(brief.palette.values()), "#888888")  # as `specialist._snap` does


def to_svg(brief: DiagramBrief, blocks: list[Block]) -> str:
    """The blocks as one SVG document the size of the canvas: each a single simple shape in its palette colour."""
    w, h = brief.width, brief.height
    parts: list[str] = []
    for b in blocks:
        x = min(max(b.x, 0.0), w - 1.0)
        y = min(max(b.y, 0.0), h - 1.0)
        bw = min(abs(b.w), w - x)
        bh = min(abs(b.h), h - y) if b.shape != "line" else b.h
        colour = _colour(brief, b.fill)
        if b.shape == "ellipse":
            parts.append(
                f'<ellipse cx="{x + bw / 2:.1f}" cy="{y + bh / 2:.1f}" rx="{bw / 2:.1f}" ry="{bh / 2:.1f}" fill="{colour}"/>'
            )
        elif b.shape == "triangle":
            parts.append(
                f'<polygon points="{x + bw / 2:.1f},{y:.1f} {x + bw:.1f},{y + bh:.1f} {x:.1f},{y + bh:.1f}" fill="{colour}"/>'
            )
        elif b.shape == "line":
            parts.append(
                f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{min(max(x + b.w, 0.0), w):.1f}" y2="{min(max(y + b.h, 0.0), h):.1f}" '
                f'stroke="{colour}" stroke-width="4" fill="none"/>'
            )
        else:
            parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(bw, 1):.1f}" height="{max(bh, 1):.1f}" rx="6" fill="{colour}"/>'
            )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">{"".join(parts)}</svg>'
    )


def _where(brief: DiagramBrief, b: Block) -> str:
    cx, cy = (b.x + b.w / 2) / brief.width, (b.y + b.h / 2) / brief.height
    across = "on the left" if cx < 0.34 else "on the right" if cx > 0.66 else "in the middle"
    down = "at the top" if cy < 0.34 else "at the bottom" if cy > 0.66 else "halfway down"
    return f"{down}, {across}"


def description(brief: DiagramBrief, blocks: list[Block]) -> str:
    """The layout as words for a text-to-SVG model: each element with where it sits and how big it is, nothing about labels or detail."""
    what = {e.id: e.what.strip().rstrip(".") for e in brief.elements}
    area = brief.width * brief.height
    parts = [brief.title.strip().rstrip(".") + "."]
    for b in blocks:
        size = "large" if abs(b.w * b.h) > 0.12 * area else "small" if abs(b.w * b.h) < 0.02 * area else "medium"
        parts.append(f"{what[b.id]}, {size}, {_where(brief, b)}.")
    return " ".join(parts)


def draft(
    s: Session,
    brief: DiagramBrief,
    *,
    model: str,
    client: llm.LlmClient,
    root: Path | None = None,
    experiment: str | None = None,
    specialist_model: str | None = None,
    run: Callable[..., dict[str, Any]] | None = None,
) -> tuple[str, dict[str, Any]]:
    """(xml, answer): with `specialist_model`, that model's drawing from the layout's description (`run` asks it), else `model`'s layout of the whole brief as the group `<g id="draft">` at the canvas's own scale, from one run of the
    layout template (a standard run, so its cost and answer are kept), one retry on an answer that cannot be read. Raises ValueError
    (what cannot be used) or RuntimeError (the model could not be asked)."""
    spec = engine.RunSpec(
        template_name=TEMPLATE,
        system_prompt=SYSTEM,
        model=model,
        priority="high",
        initial_user_message=task_text(brief),
        max_tokens=4000,
        context={"brief": brief.model_dump(mode="json"), **({"experiment": experiment} if experiment else {})},
        budgets=engine.RunBudgets(max_turns=1, max_cost_usd=0.5),
    )
    problem = "no answer"
    made_ids: list[int] = []
    for _attempt in range(2):
        made = engine.create_run(s, spec)
        made_ids.append(made.id)
        finished = engine.drive_or_yield(s, made.id, llm_client=client, tools=ToolGroup([]), artifact_root=root)
        row: AgentRun = finished or s.get_one(AgentRun, made.id)
        outcome = cast(dict[str, Any], json.loads(row.outcome_json or "{}"))
        if row.status != "done":
            raise RuntimeError(str(outcome.get("error") or f"the layout run ended {row.status}"))
        answer = str(outcome.get("summary") or "")
        try:
            blocks = parse(answer, brief)
        except ValueError as e:
            problem = str(e)
            continue
        box = (0.0, 0.0, float(brief.width), float(brief.height))
        if specialist_model is not None:
            s.commit()  # the specialist may take minutes to load and draw: the connection must not sit idle in a transaction meanwhile
            got = specialist.ask(
                description(brief, blocks),
                model=specialist_model or None,
                run=run or specialist.runner(),
                size=(brief.width, brief.height),
            )
            xml, _shapes = specialist.fit(str(got.get("svg") or ""), specialist.DRAFT_ID, box, brief)
        else:
            xml, _shapes = specialist.fit(to_svg(brief, blocks), specialist.DRAFT_ID, box, brief)
        return xml, {"blocks": [b.model_dump() for b in blocks], "run_id": row.id, "run_ids": made_ids}
    raise ValueError(problem)
