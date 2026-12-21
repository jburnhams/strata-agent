"""Run the shared SVG authoring kind as an arm of the existing diagram comparison.

The adapter keeps the comparison's result and scoring contract without asking a model to repeat a recorded reading.
Author and judge models, briefs, answer/input limits and run-tree accounting match the legacy SVG-source comparison arm;
the authoring lifecycle remains separately visible in ``RunSpec.context`` and the authoring candidate tables.
"""

import importlib
import json
import re
from pathlib import Path
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.svg import SvgValidationError, render
from strata_python.svg import guard as svg_guard

from strataagent import artifacts, engine, llm, settings, store
from strataagent.authoring import runner
from strataagent.authoring.diagnostics import REPEATS_STALL
from strataagent.authoring.kind import KINDS
from strataagent.authoring.kinds import diagram_svg
from strataagent.diagrams import harness, svgsource, universal
from strataagent.diagrams.brief import DiagramBrief
from strataagent.diagrams.checks import CheckReport
from strataagent.models import AgentRun, AuthoringCandidate, AuthoringReading, AuthoringRun, RunEvent

ARM = "author_svg"
TEMPLATE = "diagram_arm.author_svg"
KIND = "diagram_svg"


def _saved(s: Session, run_id: int) -> AuthoringRun | None:
    return s.scalars(select(AuthoringRun).where(AuthoringRun.run_id == run_id)).first()


def _brief_and_fonts(run: AgentRun) -> tuple[DiagramBrief, list[str]]:
    context = engine.RunSpec.model_validate_json(run.spec_json).context
    if context.get("kind") != KIND:
        raise ValueError(f"Run {run.id} is not a shared {KIND} run.")
    brief = cast(dict[str, Any], context["brief"])
    return DiagramBrief.model_validate(brief), diagram_svg.font_files_for_brief(brief)


def _normalised(brief: DiagramBrief, fonts: list[str], artifact: Any) -> tuple[str, CheckReport]:
    if not isinstance(artifact, dict):
        raise ValueError("The authoring candidate has no SVG document.")
    svg = cast(dict[str, Any], artifact).get("svg")
    if not isinstance(svg, str) or not svg.strip():
        raise ValueError("The authoring candidate has no SVG document.")
    text, _root = svgsource.normalise(svg, brief)
    svg_guard.validate_and_measure_svg(text, pure_vector=True)
    return text, svgsource.check_source(text, brief, fonts)


def _drawing(
    s: Session, saved: AuthoringRun, brief: DiagramBrief, fonts: list[str], approved: Any
) -> tuple[str, CheckReport, bool] | None:
    """Return SVG/report/unapproved; the replay's current approval first, then the least-wrong persisted drawing."""
    if approved is not None:
        text, report = _normalised(brief, fonts, approved)
        return text, report, False
    rows = s.scalars(
        select(AuthoringCandidate)
        .where(AuthoringCandidate.authoring_run_id == saved.id)
        .order_by(AuthoringCandidate.version)
    )
    best: tuple[int, str, CheckReport] | None = None
    for candidate in rows:
        try:
            text, report = _normalised(brief, fonts, json.loads(candidate.artifact_json))
        except (ValueError, TypeError, KeyError, SvgValidationError):
            continue
        if brief.elements and len(report.missing) >= len(brief.elements):
            continue
        wrong = len(report.problems) + len(report.missing)
        if best is None or wrong <= best[0]:
            best = wrong, text, report
    return (best[1], best[2], True) if best is not None else None


def _judge_stats(s: Session, saved: AuthoringRun, status: str) -> tuple[int, str]:
    """Count model judgements, including re-asks; recovery mirrors the last model verdict, never a stale complaint."""
    counts: list[int] = []
    latest: dict[str, Any] | None = None
    events = s.scalars(
        select(RunEvent).where(RunEvent.run_id == saved.run_id, RunEvent.kind == "tool_result").order_by(RunEvent.seq)
    )
    for event in events:
        payload = cast(dict[str, Any], json.loads(event.payload_json))
        if payload.get("name") != "judge" or payload.get("is_error"):
            continue
        text = str(payload.get("text") or "")
        detail: dict[str, Any] | None = None
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict) and "passed" in parsed:
                detail = cast(dict[str, Any], parsed)
        except ValueError:
            pass
        if detail is not None and detail.get("verdict") == "reverted":
            continue  # a computed position regression reverts locally; no second model produced a verdict
        if detail is None and re.search(r'"verdict"\s*:\s*"reverted"(?:\s*[,}])', text):
            continue  # retain that distinction even when the bounded ledger clipped the rest of a local reversion
        latest = detail
        if detail is None:
            # The compact result puts this prefix first, so a bounded ledger can retain it even when later text is invalid.
            match = re.search(r'"reader_call_count"\s*:\s*(\d+)', text)
            counts.append(int(match.group(1)) if match else 1)
        else:
            counts.append(int(detail.get("reader_call_count") or 1))
    stalled = ""
    if status == "blocked":
        if latest is not None:
            stalled = str(latest.get("finding") or "") if latest.get("stalled") else ""
        else:
            # Only an unavailable latest result needs a structured-row fallback; historical stalls cannot beat a later verdict.
            latest_reading = s.scalars(
                select(AuthoringReading)
                .join(AuthoringCandidate, AuthoringReading.candidate_id == AuthoringCandidate.id)
                .where(AuthoringCandidate.authoring_run_id == saved.id, AuthoringReading.reader == "judge")
                .order_by(AuthoringCandidate.version.desc(), AuthoringReading.id.desc())
            ).first()
            if latest_reading is not None:
                detail = cast(dict[str, Any], json.loads(latest_reading.detail_json))
                if int(detail.get("finding_repeats") or 0) >= REPEATS_STALL:
                    stalled = str(detail.get("finding") or "")
    return sum(counts), stalled


def _result(
    s: Session, run: AgentRun, saved: AuthoringRun, *, root: Path | None, notes: list[str] | None
) -> harness.DiagramResult:
    """Read a comparable result from the candidate/readings tables, never from a fresh model call."""
    brief, fonts = _brief_and_fonts(run)
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    # Approval and passing are different: a kept drawing may still need work before Complete(done). The live runner's
    # result carries the latter; only the replay retains the current approved drawing in every terminal case.
    rebuilt = runner.rebuild_session(run, spec, s, client=None, root=root)
    judgements, stalled = _judge_stats(s, saved, run.status)
    selected = _drawing(s, saved, brief, fonts, rebuilt.approved)
    svg_sha: str | None = None
    render_sha: str | None = None
    problems: list[str] = []
    quality: float | None = None
    unapproved = False
    out_notes = list(notes or [])
    if selected is None:
        if not out_notes:
            out_notes.append("No drawing was approved by the judge, and none was drawn, so there is no result.")
    else:
        text, report, unapproved = selected
        problems = list(report.problems)
        quality = universal.quality(report.findings)
        svg_sha = artifacts.store_bytes(
            s,
            text.encode(),
            kind=harness.UNAPPROVED_KIND if unapproved else "diagram_svg",
            media_type="image/svg+xml",
            produced_by_run_id=run.id,
            root=root,
        ).sha256
        rendered = render.render_svg_to_png(text, font_files=fonts)
        render_sha = artifacts.store_bytes(
            s, rendered, kind="diagram_render", media_type="image/png", produced_by_run_id=run.id, root=root
        ).sha256
        if unapproved and not any("UNAPPROVED" in note for note in out_notes):
            out_notes.append(
                "UNAPPROVED: the judge approved no drawing, so the result is the drawn version the code checks find least wrong."
            )
    if run.status == "budget_exhausted" and not any("budget" in note for note in out_notes):
        out_notes.append("The run stopped on its budget; any passing candidate remains the result.")
    if stalled and not any("Blocked on a repeated complaint" in note for note in out_notes):
        out_notes.append(f"Blocked on a repeated complaint: {stalled}")
    return harness.DiagramResult(
        run=store.get_run(s, run.id),
        svg_sha256=svg_sha,
        render_sha256=render_sha,
        judgements=judgements,
        judge_cost_usd=harness.judge_cost(s, run.id),
        approved=selected is not None and not unapproved,
        stalled=stalled,
        unapproved=unapproved,
        problems=problems,
        quality=quality,
        notes=out_notes,
    )


def run_diagram(
    s: Session,
    brief: DiagramBrief,
    *,
    model: str | None = None,
    judge_model: str | None = None,
    allow_paid: bool = False,
    font_files: list[str] | None = None,
    max_turns: int = 30,
    max_cost_usd: float = 1.0,
    llm_client: llm.LlmClient | None = None,
    root: Path | None = None,
    experiment: str | None = None,
    experiment_repeat: int | None = None,
    experiment_attempt: int | None = None,
) -> harness.DiagramResult:
    """Run the shared raw-SVG kind under the same model, font and budget choices as the legacy comparison arm."""
    importlib.import_module("strataagent.authoring.kinds")
    fonts = harness.resolve_fonts(brief, font_files)
    harness.check_fonts(brief, fonts)
    author_name = model or settings.diagram_model()
    judge_name = judge_model or settings.diagram_judge_model()
    # agent-design §4h rule 3 applies to both comparison paths: the judge must not be the authoring model.
    if judge_name == author_name:
        raise ValueError(
            f"The judge and the author are both {judge_name}: pick a different judge model (--judge-model or the "
            "diagram_judge_model setting)."
        )
    for role, name in (("author", author_name), ("judge", judge_name)):
        if not allow_paid and not harness.is_free_group(name):
            raise ValueError(
                f"The {role} model {name!r} is not in a free group: use a `free:<model>` id (or `free`, `free-small`...), "
                "or pass allow_paid / --allow-paid to spend money on purpose."
            )
    persisted_brief = {**brief.model_dump(mode="json"), "_font_files": fonts}
    user = (
        "Draw this diagram.\n"
        + brief.to_text()
        + "\nRequirements you will be accounted for (use each text exactly in Complete):\n"
        + "\n".join(f"- {c}" for c in brief.criteria())
        + f"\nYou have {max_turns} turns."
    )
    res, _artifact = runner.run_authoring(
        s,
        KINDS[KIND],
        persisted_brief,
        models={"author": author_name, "judge": judge_name},
        max_turns=max_turns,
        max_cost_usd=max_cost_usd,
        llm_client=llm_client,
        root=root,
        code_mode="off",
        initial_user_message=user,
        inject_promoted_learnings=True,
        budgets=engine.RunBudgets(max_turns=max_turns, max_cost_usd=max_cost_usd, max_tokens_in=harness.MAX_TOKENS_IN),
        template_name=TEMPLATE,
        experiment=experiment,
        experiment_repeat=experiment_repeat,
        experiment_attempt=experiment_attempt,
    )
    run = s.get_one(AgentRun, res.run.id)
    return _result(s, run, s.get_one(AuthoringRun, res.authoring_run_id), root=root, notes=res.notes)


def finalize(s: Session, run_id: int, *, root: Path | None = None) -> harness.DiagramResult:
    """Rebuild the comparison result of a finished shared run from its persisted candidate and reading records."""
    run = s.get_one(AgentRun, run_id)
    saved = _saved(s, run_id)
    if saved is None:
        runner.finalize_run(s, run, root=root)
        saved = _saved(s, run_id)
    if saved is None:
        raise ValueError(f"No authoring result was saved for run {run_id}.")
    return _result(s, run, saved, root=root, notes=None)
