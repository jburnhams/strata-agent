"""Section sub-agents: a big diagram is drawn a part at a time by child runs, then put together by the parent.

A child draws only its elements, inside a region, on the picture's own coordinates, with the same tools as its parent
(minus the judge, which asks about whole pictures, and `remove_part`/`rollback`, which a child has no use for). It
stops with `Complete` when the code checks of **its** section pass. The parent then applies the child's parts through
`svgsource.change`, the same gate a hand-written part goes through, so a section can neither break the palette or the
word list nor drop an element of the brief, and one failed section leaves the others standing.

The children run one after another inside the parent's tool call, each a `SpawnSubagent`-style child run (visible in
the run tree, charged to the same budget). The parent's ledger keeps the XML that was applied (`applied`), and a replay
applies that XML: a child is never run twice, so a rebuilt drawing is the drawing that was judged."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, cast

from strataagent import engine, llm
from strataagent.diagrams import svgsource
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun
from strataagent.tools import ToolContext, ToolGroup

MAX_SECTIONS = 4
CHILD_TURNS = 10

SECTION_PROMPT = """You draw ONE SECTION of a larger diagram by writing SVG, so it is clean and exact: flat colours, clear shapes.
Another agent draws the rest and puts the sections together, so stay inside your section.

The brief below is your section: its elements (each has an id that your top-level element must use exactly), where they sit
relative to each other, the colours and words you may use, and the region of the picture you keep inside. Coordinates are the
whole picture's, origin top-left, so what you draw lands where you draw it. Do not draw a background.

How to work: draw everything early with `set_part` (one call, `parts` takes several) or `run_script` for repeated shapes, look
at the picture it returns, call `check` (code measures it against your section, including the region) and fix what it says.
When `check` finds nothing, call `Complete` straight away; there is no judge for a section. Use the tags rect circle ellipse
line polyline polygon path text tspan g defs use and gradients; no style element, images or scripts. Extra shapes for an
element are `<id>__name` or inside its `<g id>`."""


@dataclass
class SectionSpec:
    name: str
    ids: list[str]
    region: tuple[int, int, int, int] | None = None
    labels: list[str] = field(default_factory=lambda: [])
    notes: str = ""


def parse_sections(raw: Any, brief: DiagramBrief) -> list[SectionSpec]:
    """The sections a `draw_section` call asks for, checked against the brief. Raises ValueError with the reason."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("Pass 'sections': a list of {name, ids, region?, labels?, notes?}.")
    items = cast(list[Any], raw)
    if len(items) > MAX_SECTIONS:
        raise ValueError(f"At most {MAX_SECTIONS} sections at a time.")
    out: list[SectionSpec] = []
    used: set[str] = set()
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Section {n} must be an object.")
        d = cast(dict[str, Any], item)
        ids = [str(i) for i in cast(list[Any], d.get("ids") or [])]
        clash = sorted(set(ids) & used)
        if clash:
            raise ValueError(f"Section {n} repeats element(s) {', '.join(clash)} of an earlier section.")
        used |= set(ids)
        region: tuple[int, int, int, int] | None = None
        r = d.get("region")
        if r is not None:
            if not isinstance(r, dict):
                raise ValueError(f"Section {n}: region is {{x, y, width, height}}.")
            rd = cast(dict[str, Any], r)
            try:
                region = (int(rd["x"]), int(rd["y"]), int(rd["width"]), int(rd["height"]))
            except (KeyError, TypeError, ValueError) as e:
                raise ValueError(f"Section {n}: region is {{x, y, width, height}}, whole numbers.") from e
            x, y, w, h = region
            if w < 1 or h < 1 or x < 0 or y < 0 or x + w > brief.width or y + h > brief.height:
                raise ValueError(f"Section {n}: the region must lie inside the {brief.width}x{brief.height} picture.")
        spec = SectionSpec(
            name=str(d.get("name") or f"section {n}"),
            ids=ids,
            region=region,
            labels=[str(w) for w in cast(list[Any], d.get("labels") or [])],
            notes=str(d.get("notes") or ""),
        )
        brief.section(spec.ids, region=spec.region, labels=spec.labels, notes=spec.notes)  # raises on a bad section
        out.append(spec)
    return out


@dataclass
class SectionOutcome:
    name: str
    child_run_id: int | None
    status: str
    turns: int = 0
    cost_usd: float = 0.0
    parts: list[tuple[str, str]] = field(default_factory=lambda: [])
    problems: list[str] = field(default_factory=lambda: [])


def _parts_from(source: str, spec: SectionSpec, parent_source: str) -> tuple[list[tuple[str, str]], list[str]]:
    """The top-level parts of a child's drawing (never its background) and any id that would overwrite a part of the
    parent that is not this section's."""
    mine = set(spec.ids)
    root = svgsource.parse(source)
    parent_ids = set(svgsource.element_ids(svgsource.parse(parent_source)))
    parts: list[tuple[str, str]] = []
    problems: list[str] = []
    for el in root:
        if el.attrib.get("data-bg") or svgsource.local(el.tag) in ("defs", "title", "desc"):
            continue
        pid = el.attrib.get("id", "")
        if not pid:
            problems.append("a top-level shape has no id, so it cannot be placed")
            continue
        owned = pid in mine or any(pid.startswith(m + "__") for m in mine)
        if pid in parent_ids and not owned:
            problems.append(f"{pid!r} is already in the drawing and is not this section's")
            continue
        parts.append((pid, svgsource.dump(el)))
    return parts, problems


def run_sections(
    ctx: ToolContext,
    *,
    brief: DiagramBrief,
    sections: list[SectionSpec],
    parent_source: Callable[[], str],
    new_child_tools: Callable[[DiagramBrief], tuple[ToolGroup, Callable[[], str]]],
    client: llm.LlmClient,
    max_turns: int = CHILD_TURNS,
) -> list[SectionOutcome]:
    """Run each section's child to its end, one after another. `new_child_tools(section_brief)` returns the child's tool
    group and a function reading the child's final source. The parts are returned, not applied: the caller applies them."""
    parent = ctx.session.get_one(AgentRun, ctx.run_id)
    parent_spec = engine.RunSpec.model_validate_json(parent.spec_json)
    outcomes: list[SectionOutcome] = []
    for spec in sections:
        refused = engine.ledger_reason(ctx.session, parent, parent_spec, count_turns=False)
        if refused is not None:
            engine.record_budget_stop(ctx.session, parent, refused, "sub_agent_spawn")
            outcomes.append(
                SectionOutcome(spec.name, None, "budget_exhausted", problems=[f"budget_exhausted ({refused})"])
            )
            continue
        sb = brief.section(spec.ids, region=spec.region, labels=spec.labels, notes=spec.notes)
        task = (
            f"Draw this section: {spec.name}.\n{sb.to_text()}\n"
            "Requirements you will be accounted for (use each text exactly in Complete):\n"
            + "\n".join(f"- {c}" for c in sb.criteria())
            + f"\nYou have {max_turns} turns."
        )
        turns = max(1, min(max_turns, parent_spec.budgets.max_turns))
        override = parent_spec.model_copy(
            update={
                "priority": "high",
                "system_prompt": SECTION_PROMPT,
                "template_name": "diagram.draw-section",
                "criteria": sb.criteria(),
                "budgets": parent_spec.budgets.model_copy(update={"max_turns": turns}),
                "context": {**parent_spec.context, "brief": sb.model_dump(mode="json"), "section": True},
            }
        )
        child = engine.spawn_subagent(ctx.session, ctx.run_id, task, mode="isolated", spec_override=override)
        tools, read_source = new_child_tools(sb)
        finished = engine.drive_or_yield(
            ctx.session, child.id, llm_client=client, tools=tools, artifact_root=ctx.artifact_root
        ) or ctx.session.get_one(AgentRun, child.id)
        out = SectionOutcome(spec.name, finished.id, finished.status, finished.turns, round(finished.cost_usd, 6))
        if finished.status != "done":
            out.problems.append(f"the section agent ended as {finished.status!r}, so none of its parts were used")
        else:
            out.parts, out.problems = _parts_from(read_source(), spec, parent_source())
            if not out.parts and not out.problems:
                out.problems.append("the section agent drew nothing")
        outcomes.append(out)
    return outcomes


def outcome_json(o: SectionOutcome) -> dict[str, Any]:
    return {
        "section": o.name,
        "status": o.status,
        "child_run_id": o.child_run_id,
        "turns": o.turns,
        "cost_usd": o.cost_usd,
        "set": [i for i, _ in o.parts],
        "problems": o.problems,
    }


def recorded_parts(text: str) -> list[list[dict[str, str]]]:
    """The XML a recorded `draw_section` result says was applied, one list of `{id, xml}` per section, for a replay."""
    groups = cast(list[list[dict[str, str]]], json.loads(text).get("applied") or [])
    return [[dict(p) for p in group] for group in groups]
