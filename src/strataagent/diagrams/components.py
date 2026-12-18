"""The picture built from its parts: each self-contained thing is described in detail, drawn on its own, and the author assembles them.

A brief's elements (a hen, a barn, a row of ducks) are drawn all at once by one author, who also has to place them, label them and make
the relations hold. Here a planner first places each element in a box (`layout.py`), a model then writes a detailed sub-specification of each
element on its own (its shapes, proportions and colours: nothing about its neighbours or labels), each element is drawn separately, and the
pieces are put in their boxes as the part `draft` that the author starts from. The drawer of a part is either a specialist text-to-SVG model
(its drawing fitted into the box) or a full agent run of its own (the author model and judge on a one-element brief that stays in the box).

`parts:<planner>[+<specialist>]` writes the sub-specifications from the brief the author reads; `partsfull:<planner>[+<specialist>]` writes
them from the whole brief, the judge's specification included (the answer key: an upper bound, not a method)."""

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from sqlalchemy.orm import Session

from strataagent import engine, llm
from strataagent.diagrams import layout, specialist, svgsource
from strataagent.diagrams.brief import DiagramBrief, Element
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup

TEMPLATE = "diagram.components"
PREFIX = "parts:"
FULL_PREFIX = "partsfull:"
MAX_WORDS = 120
PART_TURNS = 8  # a part agent's own turns: one thing on its own is a small task
MARGIN = 0.08  # how far past its block's box a part may reach, as a share of the box

SYSTEM = f"""You break a picture into the things that are drawn one at a time. You are given a brief: the canvas, the elements of the \
picture (each with an id), the colour roles, the words it prints and what it must show. For every element write a self-contained description \
that a person who sees nothing else could draw it from: what it is, its shape and proportions, its pose or state, which colour role each \
part takes, and the few details that make it recognisable. At most {MAX_WORDS} words each.

Rules:
- One entry per element id of the brief, in the brief's own words and no other. An element that stands for several things (five ducks) \
describes one of them and says how many.
- Leave out where it sits, its neighbours, the background and every printed word: the arrangement is decided elsewhere.
- Use the palette's role names for colours.
Answer with one JSON object and nothing else: {{"components": [{{"id": "<element id>", "description": "<the description>"}}]}}."""


def _norm(text: str) -> str:
    return text.strip()


def parse(text: str, brief: DiagramBrief) -> dict[str, str]:
    """{element id: description} of an answer, for the brief's own elements only. ValueError says what is wrong."""
    found = re.search(r"\{.*\}", text, re.DOTALL)
    if found is None:
        raise ValueError("the components answer holds no JSON object.")
    try:
        raw = cast(dict[str, Any], json.loads(found.group(0)))
    except json.JSONDecodeError as e:
        raise ValueError(f"the components answer is not valid JSON ({e}).") from e
    ids = {e.id for e in brief.elements}
    out: dict[str, str] = {}
    for item in cast(list[Any], raw.get("components") or []):
        if isinstance(item, dict):
            d = cast(dict[str, Any], item)
            if str(d.get("id")) in ids and _norm(str(d.get("description") or "")):
                out.setdefault(str(d["id"]), _norm(str(d["description"])))
    if not out:
        raise ValueError("the components answer describes none of the brief's elements.")
    return out


def sub_specs(
    s: Session,
    brief: DiagramBrief,
    *,
    model: str,
    client: llm.LlmClient,
    root: Path | None = None,
    experiment: str | None = None,
    full: bool = False,
) -> tuple[dict[str, str], list[int]]:
    """({element id: description}, run ids): one stored run of the components template (a retry on an answer that cannot be read).
    With `full` the model reads the whole brief, the judge's specification included. Raises ValueError or RuntimeError."""
    sent = brief.model_dump_json(indent=1, exclude_defaults=True) if full else layout.task_text(brief)
    spec = engine.RunSpec(
        template_name=TEMPLATE,
        system_prompt=SYSTEM,
        model=model,
        priority="high",
        initial_user_message=sent,
        max_tokens=4000,
        context={"title": brief.title, "full": full, **({"experiment": experiment} if experiment else {})},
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
            raise RuntimeError(str(outcome.get("error") or f"the components run ended {row.status}"))
        try:
            return parse(str(outcome.get("summary") or ""), brief), made_ids
        except ValueError as e:
            problem = str(e)
    raise ValueError(problem)


def part_id(element_id: str) -> str:
    """The id a part is drawn under inside the draft (`draft__hen`), short enough to be an element id (32 characters). A long element id
    is cut and given a hash of the whole, so two long ids that start alike still get two parts."""
    whole = f"draft__{element_id}"
    if len(whole) <= 32:
        return whole
    return f"draft__{hashlib.sha256(element_id.encode()).hexdigest()[:6]}_{element_id[:18]}"


def box_of(brief: DiagramBrief, block: layout.Block) -> tuple[int, int, int, int]:
    """The (x, y, width, height) a block's part is drawn in: the block's box with a margin, kept on the canvas (a line's box spans its ends)."""
    x0, x1 = sorted((block.x, block.x + block.w))
    y0, y1 = sorted((block.y, block.y + block.h))
    mx, my = (x1 - x0) * MARGIN + 4, (y1 - y0) * MARGIN + 4
    left, top = max(0.0, x0 - mx), max(0.0, y0 - my)
    right, bottom = min(float(brief.width), x1 + mx), min(float(brief.height), y1 + my)
    return int(left), int(top), max(8, int(right - left)), max(8, int(bottom - top))


def part_brief(brief: DiagramBrief, element: Element, description: str, box: tuple[int, int, int, int]) -> DiagramBrief:
    """The brief of one part's own agent: only that element (under its draft id), its detailed description as what it is, the picture's canvas,
    palette and look, no labels or relations, and a requirement to stay in its box."""
    pid = part_id(element.id)
    x, y, w, h = box
    return brief.model_copy(
        update={
            "title": f"{brief.title} (part: {element.id})",
            "elements": [Element(id=pid, what=description)],
            "relations": [],
            "labels": [],
            "requirements": [
                f"{pid}: {description}",
                f"Everything stays inside x {x}-{x + w}, y {y}-{y + h}.",
                "No background and no text: only this one thing.",
            ],
            "overview": "",
            "spec": None,
            "region": box,
        }
    )


def parts_of(source: str, pid: str) -> str:
    """The part `pid` (and its extra shapes `pid__...`) of a part agent's drawing as XML, its background and defs left out. Empty: none."""
    root = svgsource.parse(source)
    keep: list[str] = []
    for el in root:
        if el.attrib.get("data-bg") or svgsource.local(el.tag) in ("defs", "title", "desc"):
            continue
        eid = el.attrib.get("id", "")
        if eid == pid or eid.startswith(pid + "__"):
            keep.append(re.sub(r' xmlns(?::\w+)?="[^"]*"', "", svgsource.dump(el)))
    return "".join(keep)


DrawPart = Callable[
    [DiagramBrief], str | None
]  # a part agent: the sub-brief in, its drawing's SVG out (None: nothing usable)


def assemble(
    s: Session,
    brief: DiagramBrief,
    *,
    planner: str,
    drawer: str,
    client: llm.LlmClient,
    root: Path | None = None,
    experiment: str | None = None,
    full: bool = False,
    run: Callable[..., dict[str, Any]] | None = None,
    draw_part: DrawPart | None = None,
) -> tuple[str, dict[str, Any]]:
    """(xml, info): the part `draft` of the brief's elements, each drawn on its own in its planned box. `drawer` is a specialist model
    (drawn through `run`) or "" for a part agent per element (`draw_part`). `info` lists the layout and component run ids, the descriptions and
    the elements that could not be drawn (left to the author). Raises ValueError (nothing usable) or RuntimeError (a model could not be asked)."""
    _sketch, planned = layout.draft(s, brief, model=planner, client=client, root=root, experiment=experiment)
    blocks = [layout.Block.model_validate(b) for b in cast(list[Any], planned["blocks"])]
    s.commit()
    described, spec_runs = sub_specs(
        s, brief, model=planner, client=client, root=root, experiment=experiment, full=full
    )
    s.commit()
    by_id = {e.id: e for e in brief.elements}
    parts: list[str] = []
    missing: list[str] = []
    failures: list[str] = []
    for block in blocks:
        element, what = by_id.get(block.id), described.get(block.id)
        if element is None or what is None:
            missing.append(block.id)
            continue
        box = box_of(brief, block)
        xml = ""
        try:
            if drawer:
                got = specialist.ask(what, model=drawer, run=run or specialist.runner(), size=(box[2], box[3]))
                xml, _ = specialist.fit(
                    str(got.get("svg") or ""), part_id(element.id), cast(Any, tuple(float(v) for v in box)), brief
                )
            elif draw_part is not None:
                drawn = draw_part(part_brief(brief, element, what, box))
                xml = parts_of(drawn, part_id(element.id)) if drawn else ""
        except (ValueError, RuntimeError, KeyError, TimeoutError, OSError, llm.LlmError) as e:
            xml = ""
            failures.append(f"{block.id}: {e}")
        if xml:
            parts.append(xml)
        else:
            missing.append(block.id)
    if not parts:
        raise ValueError("no part could be drawn." + (f" The first failure: {failures[0][:300]}" if failures else ""))
    missing += [e.id for e in brief.elements if e.id not in {b.id for b in blocks}]
    info: dict[str, Any] = {
        "run_ids": cast(list[int], planned.get("run_ids") or []) + spec_runs,
        "blocks": planned["blocks"],
        "components": described,
        "missing": missing,
    }
    return f'<g id="{specialist.DRAFT_ID}">{"".join(parts)}</g>', info
