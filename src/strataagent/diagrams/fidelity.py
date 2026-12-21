"""An absolute score for a finished diagram, so evaluations can tell good from very good.

The in-run judge is pairwise ("is B closer than A?") and the universal checks measure faults any picture can have, so on
easy and middling briefs every arm meets the brief and the quality is about 1.0. This asks a vision model one question
after the run, outside the author's reach: score the finished picture 0 to 10 on each of the brief's own checks (the
weighted `JudgeSpec.checks`), on each requirement, and on composition, style and polish, naming the main flaw each time.
The scorer is told to be strict and not to give 10 to a picture it would not print as it is.

It runs as a separate evaluation stage. Its `scored_run_id` links it to the finished run without making it a budget
sub-agent. Its words are on the record and links make `rows_from_db` work without repeating it; `arms.tree_cost`
leaves it out, because the cost of measuring is not the cost of drawing. The authoring and judge budget still governs
the drawing, not this scorer: a finished run that used its turn budget can still be scored."""

import json
from pathlib import Path
from typing import Any, cast

from pydantic import Field
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import engine, llm
from strataagent.diagrams import looks
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun
from strataagent.redraw.judge import JudgeFailed
from strataagent.tools import ToolGroup

TEMPLATE = "diagram.fidelity"

PROMPT = """You are a strict examiner scoring one finished diagram. You are shown the picture and what it was meant to be.
Score every item below as an integer from 0 to 10 for the audience the brief names:
10 = you would print it in the book as it is; 8 = good, a small flaw; 6 = acceptable but a person would notice; 4 = weak;
2 = barely there; 0 = absent or wrong. Look at the picture itself, as a person would: is each thing there, does it look
like what it is, is it where and as big as it should be, are the words readable and spelt right, does it read at a
glance. Do not give 10 for effort or for how much there is; do not give a high score because other items were fine.
Name the main flaw of each item in a few words (empty only for 9 or 10).

Answer with one JSON object and nothing else, with a score and a flaw for every item asked:
{"checks": {"<check id>": {"score": 0-10, "flaw": "..."}}, "requirements": [{"score": 0-10, "flaw": "..."}],
 "composition": {"score": 0-10, "flaw": "..."}, "style": {"score": 0-10, "flaw": "..."}, "polish": {"score": 0-10, "flaw": "..."}}
If an item "look" is asked, score how well the picture matches that look as it is described there (its colours, line weight,
corner rounding, text size and spirit), as strictly as the others.
"polish" is how finished it looks: crisp alignment, even spacing, consistent line weights and text, nothing clumsy."""

# How the parts weigh: the brief's own checks first, then its requirements, then the look of the whole.
W_CHECKS, W_REQUIREMENTS, W_LOOK = 0.5, 0.25, 0.25


class Fidelity(ApiModel):
    """The scored picture: `score` in 0 to 1, and the parts it is made of."""

    score: float
    checks: dict[str, float] = Field(default_factory=lambda: {})
    requirements: list[float] = Field(default_factory=lambda: [])
    look: dict[str, float] = Field(default_factory=lambda: {})
    flaws: list[str] = Field(default_factory=lambda: [])
    cost_usd: float = 0.0
    run_id: int | None = None


def task_text(brief: DiagramBrief) -> str:
    """What the scorer is given beside the picture: the brief and the items to score, numbered."""
    lines = [f"The picture is: {brief.title}.", brief.to_text(), "", "Items to score:"]
    if brief.spec is not None:
        lines.append(f"What it is for: {brief.spec.intent}")
        lines += [f"Fact it must not contradict: {f}" for f in brief.spec.facts]
        for c in brief.spec.checks:
            lines.append(f'checks["{c.id}"] (weight {c.weight}): right when {c.look_for}; wrong when {c.fail_if}')
        if brief.spec.composition:
            lines.append(f"composition: {brief.spec.composition}")
        if brief.spec.style:
            lines.append(f"style: {brief.spec.style}")
        lines += [f"Common failure to look for: {f}" for f in brief.spec.common_failures]
    lines += [f"requirements[{n}]: {r}" for n, r in enumerate(brief.requirements)]
    if brief.look:
        lines.append(f'look: {looks.resolve(brief.look).score_item()} (also write "look": {{"score", "flaw"}})')
    if not brief.spec:
        lines.append("composition: where things sit and how the eye moves.")
        lines.append("style: clean and fit for the audience.")
    return "\n".join(lines)


def _score(raw: Any, where: str) -> tuple[float, str]:
    if not isinstance(raw, dict):
        raise ValueError(f"{where} needs a score and a flaw")
    item = cast(dict[str, Any], raw)
    value = item.get("score")
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 10:
        raise ValueError(f"{where} needs a score from 0 to 10")
    return float(value) / 10, str(item.get("flaw") or "").strip()


def parse(text: str, brief: DiagramBrief) -> Fidelity:
    """The scores in a model's answer, combined (a code fence or a sentence around the JSON is tolerated). Raises
    ValueError saying what is missing or out of range."""
    start, end = text.find("{"), text.rfind("}")
    try:
        raw: Any = json.loads(text[start : end + 1]) if start >= 0 else None
    except json.JSONDecodeError:
        raw = None
    if not isinstance(raw, dict):
        raise ValueError("the answer holds no JSON object")
    data = cast(dict[str, Any], raw)
    flaws: list[str] = []

    def take(raw_item: Any, where: str) -> float:
        value, flaw = _score(raw_item, where)
        if flaw:
            flaws.append(f"{where}: {flaw}")
        return value

    checks: dict[str, float] = {}
    spec_checks = brief.spec.checks if brief.spec is not None else []
    given = cast(dict[str, Any], data.get("checks") if isinstance(data.get("checks"), dict) else {})
    for c in spec_checks:
        checks[c.id] = take(given.get(c.id), f"check {c.id}")
    reqs_raw = data.get("requirements")
    reqs_in = cast(list[Any], reqs_raw) if isinstance(reqs_raw, list) else []
    if len(reqs_in) != len(brief.requirements):
        raise ValueError(f"requirements needs {len(brief.requirements)} scores, one per requirement, in order")
    requirements = [take(r, f"requirement {n + 1}") for n, r in enumerate(reqs_in)]
    look = {k: take(data.get(k), k) for k in ("composition", "style", "polish", *(("look",) if brief.look else ()))}
    look_mean = sum(look.values()) / len(look)
    if checks:
        total = sum(c.weight for c in spec_checks)
        by_checks = sum(checks[c.id] * c.weight for c in spec_checks) / total
        req_mean = sum(requirements) / len(requirements) if requirements else by_checks
        score = W_CHECKS * by_checks + W_REQUIREMENTS * req_mean + W_LOOK * look_mean
    else:
        req_mean = sum(requirements) / len(requirements) if requirements else look_mean
        score = 0.7 * req_mean + 0.3 * look_mean
    return Fidelity(
        score=round(score, 4),
        checks={k: round(v, 3) for k, v in checks.items()},
        requirements=[round(v, 3) for v in requirements],
        look={k: round(v, 3) for k, v in look.items()},
        flaws=flaws,
    )


def score_run(
    s: Session,
    run_id: int,
    brief: DiagramBrief,
    render_sha: str,
    *,
    model: str,
    client: llm.LlmClient,
    root: Path | None = None,
) -> Fidelity:
    """Ask `model` to score the render of a finished run as a separately budgeted evaluation stage, with an explicit
    source-run link (one retry on an answer that cannot be read). Raises `JudgeFailed` when it cannot be asked or the
    answer cannot be used."""
    spec = engine.RunSpec(
        template_name=TEMPLATE,
        system_prompt=PROMPT,
        model=model,
        priority="high",
        initial_user_message=task_text(brief),
        initial_image_refs=[render_sha],
        max_tokens=8000,
        budgets=engine.RunBudgets(max_turns=1, max_cost_usd=0.5),
        context={"scored_run_id": run_id},
    )
    cost = 0.0
    problem = "no answer"
    for _attempt in range(2):
        # The scorer is outside the author's turn-budgeted lifecycle. Keeping its source in context, rather than in a
        # parent-run ledger, prevents an already-spent authoring budget from refusing the later evaluation itself.
        child = engine.create_run(s, spec)
        finished = engine.drive_or_yield(s, child.id, llm_client=client, tools=ToolGroup([]), artifact_root=root)
        row: AgentRun = finished or s.get_one(AgentRun, child.id)
        cost += row.cost_usd
        outcome = cast(dict[str, Any], json.loads(row.outcome_json or "{}"))
        if row.status != "done":
            raise JudgeFailed(str(outcome.get("error") or f"the scorer run ended {row.status}"))
        try:
            got = parse(str(outcome.get("summary") or ""), brief)
        except ValueError as e:
            problem = str(e)
            continue
        return got.model_copy(update={"cost_usd": round(cost, 6), "run_id": row.id})
    raise JudgeFailed(problem)


def stored(s: Session, run_id: int, brief: DiagramBrief) -> Fidelity | None:
    """The score a finished run already has (its newest evaluation of that run that answered), or None.

    `scored_run_id` retains lineage for independently budgeted evaluations; older scorer children use `parent_run_id`.
    """
    from sqlalchemy import or_, select

    rows = s.scalars(
        select(AgentRun)
        # The engine's canonical JSON uses compact separators. Check the full context below, so the portable text
        # match cannot select an unrelated id.
        .where(
            or_(
                AgentRun.parent_run_id == run_id,
                AgentRun.spec_json.contains(f'"scored_run_id":{run_id}'),
            ),
            AgentRun.template_name == TEMPLATE,
            AgentRun.status == "done",
        )
        .order_by(AgentRun.id.desc())
    )
    for row in rows:
        if (
            row.parent_run_id != run_id
            and engine.RunSpec.model_validate_json(row.spec_json).context.get("scored_run_id") != run_id
        ):
            continue
        outcome = cast(dict[str, Any], json.loads(row.outcome_json or "{}"))
        try:
            got = parse(str(outcome.get("summary") or ""), brief)
        except ValueError:
            continue
        return got.model_copy(update={"cost_usd": row.cost_usd, "run_id": row.id})
    return None
