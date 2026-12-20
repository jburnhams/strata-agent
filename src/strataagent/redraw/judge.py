"""A second model that judges a redraw step: is the new drawing closer to the reference than the previous one?

Design: agent-design `spec/keel/tools-and-agents.md` §4h. A judge is a sub-agent: it gets its own run under the
drawing run, so its model calls count in the run tree's shared budget (`engine.ledger_reason`) and its reasons are
in the event ledger a person can read. Four rules from §4h are enforced here, in code, so no prompt has to remember
them: the judge is blind (it is shown pictures and a rubric, never the author's argument for its own work), it
compares pairwise (never a score), a verdict that decides a keep or a revert is asked in both orders and a
disagreement is `unverified`, and it never ends the drawing run (its verdict is data the harness acts on)."""

import json
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import Field
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import engine, llm
from strataagent.authoring.diagnostics import RECONSIDER
from strataagent.models import AgentRun
from strataagent.tools import ToolContext, ToolGroup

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

Answer with one JSON object and nothing else:
{"closer": "A" | "B" | "same", "good_enough": "yes" | "no", "worst_part": "what most needs work", "reason": "why, in two sentences at most"}"""


def settles(verdict: object, done: object, kept: bool) -> bool:
    """Whether a verdict makes the approved drawing "good enough to stop". A kept step that is good enough does. So does a step
    judged "same" (the judge could not tell it from the approved drawing) that is good enough: the approved drawing is, then,
    and reverting the step does not take that back. A worse or unverified step says nothing about the approved drawing."""
    return done == "yes" and (kept or verdict == "same")


class Judgement(ApiModel):
    """The outcome of judging one step."""

    verdict: Verdict
    done: Done
    worst_part: str = ""
    # A judge with no reference (a diagram judged against its brief) also names the shape that most needs work.
    worst_element: str = ""
    reason: str = ""
    # With a citing judge: the requirement line the complaint rests on, and the complaint when it cited none (not counted).
    citation: str = ""
    ungrounded: str = ""
    cost_usd: float = 0.0
    child_run_ids: list[int] = Field(default_factory=lambda: [])


class JudgeFailed(RuntimeError):
    """The second model could not be asked, or did not answer in the shape asked: no verdict, so nothing is decided."""


def parse_verdict(text: str) -> dict[str, Any]:
    """The verdict object in a model's answer (a code fence or a sentence around it is tolerated)."""
    start, end = text.find("{"), text.rfind("}")
    try:
        raw: Any = json.loads(text[start : end + 1]) if start >= 0 else None
    except json.JSONDecodeError:
        raw = None
    if not isinstance(raw, dict):
        raise ValueError("the answer holds no JSON object")
    data = cast(dict[str, Any], raw)
    if data.get("closer") not in ("A", "B", "same") or data.get("good_enough") not in ("yes", "no"):
        raise ValueError("the answer needs closer A, B or same and good_enough yes or no")
    if not str(data.get("reason") or "").strip() or not isinstance(data.get("worst_part", ""), str):
        raise ValueError("the answer needs a reason in words, and worst_part as text")
    return data


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def ground(payload: dict[str, Any], rubric: list[str]) -> dict[str, Any]:
    """A verdict from a judge that has to cite: a complaint (good_enough "no") counts only when its `citation` is a line of the
    rubric it was given (copied, case and spacing aside; a quoted part of a line of at least 12 characters also counts). A complaint
    that cites nothing the judge was told is dropped: it is recorded as `ungrounded`, its worst_part is cleared and the order's
    good_enough becomes "yes" (nothing in the brief is broken)."""
    cited = _norm(str(payload.get("citation") or ""))
    lines = [_norm(r) for r in rubric]
    grounded = bool(cited) and any(cited == line or (len(cited) >= 12 and cited in line) for line in lines)
    if payload.get("good_enough") == "no" and not grounded:
        return {
            **payload,
            "good_enough": "yes",
            "ungrounded": str(payload.get("worst_part") or payload.get("reason") or ""),
            "worst_part": "",
            "worst_element": "",
            "citation": "",
        }
    return payload


def _ask(
    ctx: ToolContext,
    *,
    reference_sha: str | None,
    a_sha: str,
    b_sha: str,
    rubric: list[str],
    model: str,
    client: llm.LlmClient,
    prompt: str = JUDGE_PROMPT,
    template: str = JUDGE_TEMPLATE,
    context: str = "",
    cite: bool = False,
    repeat_note: str = "",
) -> tuple[dict[str, Any], int, float]:
    """One verdict from one model call, kept as a child run so its cost and words are on the record; one retry.

    With a `reference_sha` the judge compares two drawings to a reference picture; without one (a diagram drawn to a
    written brief) the `rubric` is all it has to go on, and `context` says what the picture is meant to show."""
    criteria = "\n".join(f"- {c}" for c in rubric) or "- It reads as the same picture, redrawn cleanly."
    if reference_sha is None:
        task = (
            "Image 1 is drawing A, image 2 is drawing B.\n"
            + (f"{context}\n" if context else "")
            + f"What the picture has to get right:\n{criteria}"
        )
        images = [a_sha, b_sha]
    else:
        task = (
            "Image 1 is the REFERENCE, image 2 is drawing A, image 3 is drawing B.\n"
            f"What the redraw has to get right:\n{criteria}"
        )
        images = [reference_sha, a_sha, b_sha]
    if repeat_note:
        task += "\n" + repeat_note
    spec = engine.RunSpec(
        template_name=template,
        system_prompt=prompt,
        model=model,
        priority="high",
        initial_user_message=task,
        initial_image_refs=images,
        # Room for a thinking model to think and still answer.
        max_tokens=8000,
        budgets=engine.RunBudgets(max_turns=1, max_cost_usd=0.5),
    )
    cost = 0.0
    problem = "no answer"
    for _attempt in range(2):
        child = engine.create_run(ctx.session, spec, parent_run_id=ctx.run_id)
        finished = engine.drive_or_yield(
            ctx.session, child.id, llm_client=client, tools=ToolGroup([]), artifact_root=ctx.artifact_root
        )
        row: AgentRun = finished or ctx.session.get_one(AgentRun, child.id)
        cost += row.cost_usd
        outcome = cast(dict[str, Any], json.loads(row.outcome_json or "{}"))
        if row.status != "done":
            raise JudgeFailed(str(outcome.get("error") or f"the judge run ended {row.status}"))
        try:
            verdict = parse_verdict(str(outcome.get("summary") or ""))
            return (ground(verdict, rubric) if cite else verdict), row.id, cost
        except ValueError as e:
            problem = str(e)
    raise JudgeFailed(problem)


def judge_step(
    ctx: ToolContext,
    *,
    reference_sha: str | None,
    previous_sha: str,
    candidate_sha: str,
    rubric: list[str],
    model: str,
    client: llm.LlmClient,
    root: Path | None = None,
    prompt: str = JUDGE_PROMPT,
    template: str = JUDGE_TEMPLATE,
    context: str = "",
    cite: bool = False,
    repeat_note: str = "",
) -> Judgement:
    """Judge `candidate` against `previous` in both orders. A repeated complaint may add the reconsidering instruction
    once; this is still two ordered calls, never another second-model architecture.

    Both orders must name the same drawing, or both say they are the same; anything else is `unverified`, which the
    caller treats as "keep the previous version" so a coin-flip judge cannot move the drawing. A judge that cannot be
    asked raises `JudgeFailed`: that is not a verdict, so nothing is reverted."""
    del root
    first, id1, cost1 = _ask(
        ctx,
        reference_sha=reference_sha,
        a_sha=previous_sha,
        b_sha=candidate_sha,
        rubric=rubric,
        model=model,
        client=client,
        prompt=prompt,
        template=template,
        context=context,
        cite=cite,
        repeat_note=(RECONSIDER.format(finding=repeat_note) if repeat_note else ""),
    )
    second, id2, cost2 = _ask(
        ctx,
        reference_sha=reference_sha,
        a_sha=candidate_sha,
        b_sha=previous_sha,
        rubric=rubric,
        model=model,
        client=client,
        prompt=prompt,
        template=template,
        context=context,
        cite=cite,
        repeat_note=(RECONSIDER.format(finding=repeat_note) if repeat_note else ""),
    )
    ids = [id1, id2]
    cost = round(cost1 + cost2, 6)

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
        worst_element=str(first.get("worst_element") or second.get("worst_element") or ""),
        citation="" if both_good else str(first.get("citation") or second.get("citation") or ""),
        ungrounded=str(first.get("ungrounded") or second.get("ungrounded") or ""),
        reason=str(first.get("reason") or "")
        if verdict != "unverified"
        else f"Order 1: {first.get('reason')} Order 2: {second.get('reason')}",
        cost_usd=cost,
        child_run_ids=ids,
    )


def spend_note(session: Session, run_id: int, template: str = JUDGE_TEMPLATE) -> float:
    """Total cost of the judge runs under one drawing run, for a summary."""
    total = 0.0
    for child in session.query(AgentRun).filter(AgentRun.parent_run_id == run_id, AgentRun.template_name == template):
        total += child.cost_usd
    return round(total, 6)
