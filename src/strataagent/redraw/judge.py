"""A second model that judges a redraw step: is the new drawing closer to the reference than the previous one?

Design: agent-design `spec/keel/tools-and-agents.md` §4h. A judge is a sub-agent: it gets its own run under the
drawing run, so its model calls count in the run tree's shared budget (`engine.ledger_reason`) and its reasons are
in the event ledger a person can read. Four rules from §4h are enforced here, in code, so no prompt has to remember
them: the judge is blind (it is shown pictures and a rubric, never the author's argument for its own work), it
compares pairwise (never a score), a verdict that decides a keep or a revert is asked in both orders and a
disagreement is `unverified`, and it never ends the drawing run (its verdict is data the harness acts on)."""

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import Field
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import engine, llm
from strataagent.models import AgentRun
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec

Verdict = Literal["better", "worse", "same", "unverified"]
Done = Literal["yes", "no", "unverified"]

JUDGE_TEMPLATE = "redraw.judge"

JUDGE_PROMPT = """You judge a redrawing of a picture. You are shown three images in this order: the REFERENCE, then
drawing A, then drawing B. The reference may be soft, grainy or colour-shifted; the aim is a clean redraw that reads as the
same picture, not a copy of the noise. Judge by looking, as a person would.

Decide which of A and B is closer to the reference and a better clean redraw of it: the right things in the right places,
the right colours, the right proportions, clean shapes and edges. Answer "same" only when you honestly cannot tell them apart.
Then say what most needs work in the one that is closer, and whether it is already good enough to stop (nothing large is
still wrong). Judge only what you see; never assume a drawing is better because it is more detailed or because it is B.

Finish by calling report_verdict once. Keep the reason to two sentences."""


class Judgement(ApiModel):
    """The outcome of judging one step."""

    verdict: Verdict
    done: Done
    worst_part: str = ""
    reason: str = ""
    cost_usd: float = 0.0
    child_run_ids: list[int] = Field(default_factory=lambda: [])


def make_verdict_tool() -> ToolSpec:
    """The judge's only ending: a structured pairwise verdict."""

    def _handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        closer = str(args.get("closer") or "")
        good = str(args.get("good_enough") or "")
        reason = str(args.get("reason") or "").strip()
        if closer not in ("A", "B", "same"):
            return ToolResult(text="Error: closer must be 'A', 'B' or 'same'.", is_error=True)
        if good not in ("yes", "no"):
            return ToolResult(text="Error: good_enough must be 'yes' or 'no'.", is_error=True)
        if not reason:
            return ToolResult(text="Error: give a reason in one or two sentences.", is_error=True)
        return ToolResult(text="Verdict recorded.", ending_status="done", ending_payload=dict(args))

    return ToolSpec(
        name="report_verdict",
        use="finish",
        description="Report which drawing is closer to the reference and a better clean redraw. Call once, last.",
        parameters={
            "type": "object",
            "properties": {
                "closer": {"type": "string", "enum": ["A", "B", "same"]},
                "good_enough": {
                    "type": "string",
                    "enum": ["yes", "no"],
                    "description": "Whether the closer drawing is good enough to stop: nothing large is still wrong.",
                },
                "worst_part": {
                    "type": "string",
                    "description": "What most needs work in the closer drawing, in words.",
                },
                "reason": {"type": "string", "description": "Why, in one or two sentences."},
            },
            "required": ["closer", "good_enough", "worst_part", "reason"],
        },
        handler=_handle,
    )


def _ask(
    ctx: ToolContext,
    *,
    reference_sha: str,
    a_sha: str,
    b_sha: str,
    rubric: list[str],
    model: str,
    client: llm.LlmClient,
) -> tuple[dict[str, Any] | None, int, float]:
    """One judge run: its ending payload (None if it did not finish), its run id and its cost."""
    criteria = "\n".join(f"- {c}" for c in rubric) or "- It reads as the same picture, redrawn cleanly."
    task = (
        "Image 1 is the REFERENCE, image 2 is drawing A, image 3 is drawing B.\n"
        f"What the redraw has to get right:\n{criteria}"
    )
    spec = engine.RunSpec(
        template_name=JUDGE_TEMPLATE,
        system_prompt=JUDGE_PROMPT,
        model=model,
        priority="high",
        initial_user_message=task,
        initial_image_refs=[reference_sha, a_sha, b_sha],
        budgets=engine.RunBudgets(max_turns=3, max_cost_usd=0.5),
    )
    child = engine.create_run(ctx.session, spec, parent_run_id=ctx.run_id)
    finished: AgentRun | None = engine.drive_or_yield(
        ctx.session,
        child.id,
        llm_client=client,
        tools=ToolGroup([make_verdict_tool()]),
        artifact_root=ctx.artifact_root,
    )
    row = finished or ctx.session.get_one(AgentRun, child.id)
    if row.status != "done" or not row.outcome_json:
        return None, row.id, row.cost_usd
    return json.loads(row.outcome_json), row.id, row.cost_usd


def judge_step(
    ctx: ToolContext,
    *,
    reference_sha: str,
    previous_sha: str,
    candidate_sha: str,
    rubric: list[str],
    model: str,
    client: llm.LlmClient,
    root: Path | None = None,
) -> Judgement:
    """Judge `candidate` against `previous` for closeness to the reference, in both orders (§4h rule 4).

    Both orders must name the same drawing, or both say they are the same; anything else is `unverified`, which the
    caller treats as "keep the previous version" so a coin-flip judge cannot move the drawing."""
    del root
    first, id1, cost1 = _ask(
        ctx,
        reference_sha=reference_sha,
        a_sha=previous_sha,
        b_sha=candidate_sha,
        rubric=rubric,
        model=model,
        client=client,
    )
    second, id2, cost2 = _ask(
        ctx,
        reference_sha=reference_sha,
        a_sha=candidate_sha,
        b_sha=previous_sha,
        rubric=rubric,
        model=model,
        client=client,
    )
    ids = [id1, id2]
    cost = round(cost1 + cost2, 6)
    if first is None or second is None:
        return Judgement(
            verdict="unverified",
            done="unverified",
            reason="The judge did not finish.",
            cost_usd=cost,
            child_run_ids=ids,
        )

    def pick(payload: dict[str, Any], candidate_is: str) -> str:
        closer = str(payload["closer"])
        return "same" if closer == "same" else ("candidate" if closer == candidate_is else "previous")

    p1, p2 = pick(first, "B"), pick(second, "A")
    if p1 != p2:
        verdict: Verdict = "unverified"
    else:
        verdict = {"candidate": "better", "previous": "worse", "same": "same"}[p1]  # type: ignore[assignment]
    both_good = first.get("good_enough") == "yes" and second.get("good_enough") == "yes"
    both_not = first.get("good_enough") == "no" and second.get("good_enough") == "no"
    done: Done = "yes" if both_good else ("no" if both_not else "unverified")
    return Judgement(
        verdict=verdict,
        done=done,
        worst_part=str(first.get("worst_part") or second.get("worst_part") or ""),
        reason=str(first.get("reason") or "")
        if verdict != "unverified"
        else f"Order 1: {first.get('reason')} Order 2: {second.get('reason')}",
        cost_usd=cost,
        child_run_ids=ids,
    )


def spend_note(session: Session, run_id: int) -> float:
    """Total cost of the judge runs under one drawing run, for a summary."""
    total = 0.0
    for child in session.query(AgentRun).filter(
        AgentRun.parent_run_id == run_id, AgentRun.template_name == JUDGE_TEMPLATE
    ):
        total += child.cost_usd
    return round(total, 6)
