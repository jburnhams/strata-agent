"""A specialist drawing model's own entry in an arm comparison: it draws the whole brief once (no author, no judge), and the result is
checked and scored exactly like an author's approved drawing, so its row can sit next to the agent arms'.

The run it is recorded under is a bare one (no turns, template `diagram.specialist`): the strict scorer needs a parent run to hang its
own on, and the drawing's render is stored as an artifact of it."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session
from strata_python.svg import render

from strataagent import artifacts, engine, llm
from strataagent.diagrams import fidelity, specialist, svgsource, universal
from strataagent.diagrams.arms import ArmRow
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun

TEMPLATE = "diagram.specialist"


def alone(
    s: Session,
    row: ArmRow,
    brief: DiagramBrief,
    *,
    model: str | None,
    run: Callable[..., dict[str, Any]],
    fonts: list[str],
    score_model: str | None,
    client: llm.LlmClient,
    root: Path | None = None,
    experiment: str | None = None,
) -> ArmRow:
    """`row` filled in from `model`'s drawing of `brief`. A drawing that cannot be had or used is a row with `error` (the
    specialist's failure, counted against its arm like an author's that never finished)."""
    spec = engine.RunSpec(
        template_name=TEMPLATE,
        system_prompt="A specialist model's own drawing, recorded for scoring.",
        model=model or "svg-draw",
        priority="high",
        initial_user_message=specialist.brief_prompt(brief),
        budgets=engine.RunBudgets(max_turns=10, max_cost_usd=1.0),  # the scorer child is counted against its root
        context={
            "workload": "diagram",
            "arm": row.arm,
            "brief": brief.model_dump(mode="json"),
            "font_files": fonts,
            **({"experiment": experiment} if experiment else {}),
        },
    )
    parent = engine.create_run(s, spec)
    row.run_id = parent.id
    s.commit()  # a model can take minutes to load and draw: the connection must not sit idle in a transaction meanwhile
    try:
        xml, got = specialist.draft(brief, model=model, run=run)
        text, root_el = svgsource.normalise(
            svgsource.set_parts(svgsource.empty_source(brief), [(specialist.DRAFT_ID, xml)]), brief
        )
    except (ValueError, RuntimeError, TimeoutError) as e:
        row.error = f"the specialist's drawing: {e}"
        _close(s, parent, "failed", {"error": row.error})
        return row
    try:
        report = svgsource.check_source(text, brief, fonts)
        png = render.render_svg_to_png(text, font_files=fonts)
        sha = artifacts.store_bytes(
            s, png, kind="diagram_render", media_type="image/png", produced_by_run_id=parent.id, root=root
        ).sha256
        artifacts.store_text(
            s, text, kind="diagram_svg", media_type="image/svg+xml", produced_by_run_id=parent.id, root=root
        )
    except (
        Exception
    ) as e:  # a drawing that cannot be checked or kept is this arm's failed row, not the end of the comparison
        s.rollback()
        row.error = f"the specialist's drawing could not be checked: {type(e).__name__}: {e}"
        _close(s, parent, "failed", {"error": row.error})
        return row
    row.problems = report.problems
    row.quality = universal.quality(report.findings)
    row.status = "done"
    row.met = not report.problems
    row.seconds = float(got.get("seconds") or 0.0)
    del root_el
    _close(
        s,
        parent,
        "done",
        {
            "model": got.get("model"),
            "render_sha256": sha,
            "quality": row.quality,
            "met": row.met,
            "problems": row.problems,
            "seconds": row.seconds,
        },
    )
    if score_model is not None:
        try:
            row.fidelity = fidelity.score_run(
                s, parent.id, brief, sha, model=score_model, client=client, root=root
            ).score
        except (RuntimeError, ValueError, llm.LlmError) as e:
            row.score_error = str(e)
    return row


def _close(s: Session, run: AgentRun, status: str, outcome: dict[str, Any]) -> None:
    import json

    run.status = status
    run.outcome_json = json.dumps(outcome)
    s.commit()


def row_from_run(s: Session, run: AgentRun, spec: engine.RunSpec, brief: DiagramBrief, repeat: int = 1) -> ArmRow:
    """The row of a specialist run read back from the database (what `alone` recorded, and its score)."""
    import json

    outcome: dict[str, Any] = json.loads(run.outcome_json) if run.outcome_json else {}
    row = ArmRow(
        brief=brief.title, arm=str(spec.context.get("arm") or ""), repeat=repeat, run_id=run.id, status=run.status
    )
    if run.status != "done":
        row.error = str(outcome.get("error") or "the specialist's drawing was not made")
        return row
    row.quality = outcome.get("quality")
    row.met = bool(outcome.get("met"))
    row.problems = list(outcome.get("problems") or [])
    row.seconds = float(outcome.get("seconds") or 0.0)
    got = fidelity.stored(s, run.id, brief)
    row.fidelity = got.score if got is not None else None
    return row
