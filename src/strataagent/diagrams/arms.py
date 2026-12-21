"""Which way of drawing wins: the same briefs through the shape arm and the SVG arm, side by side.

Not decided by argument (Jonathan, 2026-12-14): a model that writes SVG directly may beat tools that abstract over it,
or not. This runs each brief through each arm `runs` times and reports, per arm, the share of runs that **met the brief**
(the run ended `done` and the code checks find nothing wrong on the approved drawing) with what each cost. It is the
seed of the strata-models `diagram` role evals (docs/diagrams.md): the primary metric is the same, the pairing is by
brief, and cost and turns are guards, never the score. The judge's own agreement with a person's look is a separate
check this does not make."""

import json
import statistics
from collections.abc import Callable, Collection, Generator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from threading import Lock
from typing import Any, Literal, cast

from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import artifacts, llm, settings
from strataagent.diagrams import authoring_arm, components, fidelity, gold, harness, layout, profiles, specialist
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun, RunEvent

# An arm is "shapes", "svg" (the full legacy toolset), "svg:<profile>" or the shared-authoring "author_svg".
Arm = str


def split_start(arm: str) -> tuple[str, str | None]:
    """`svg:monty_xml@svgdraw-omnisvg-4b` is the arm `svg:monty_xml` whose author starts from a drawing by that specialist model
    (`@` alone: the role's default model); an arm without `@` has no starting drawing."""
    base, at, model = arm.partition("@")
    return base, (model or "") if at else None


SPECIALIST_PREFIX = "specialist:"


def parse_arm(arm: str) -> tuple[Literal["shapes", "svg", "author_svg"], str | None]:
    """The legacy or shared harness arm and its optional profile. Raises ValueError for one that does not exist. A specialist
    arm (`specialist:<model>`: the model's own drawing, no author) is not a harness arm: see `specialist_model`."""
    base, start = split_start(arm)
    if base == authoring_arm.ARM:
        if start is not None:
            raise ValueError("A starting drawing is not supported for the author_svg arm.")
        return authoring_arm.ARM, None
    if base == "shapes":
        if start is not None:
            raise ValueError("A starting drawing is for the svg arms: the shapes arm draws from nothing.")
        return "shapes", None
    if base == "svg":
        return "svg", None
    if base.startswith("svg:"):
        profiles.get(base.removeprefix("svg:"))
        return "svg", base.removeprefix("svg:")
    raise ValueError(
        f"There is no arm {arm!r}: use shapes, svg, author_svg, svg:<profile> ({', '.join(profiles.PROFILES)}), "
        "svg:<profile>@<model> (the author starts from that specialist model's drawing), or specialist:<model> "
        "(that model alone)."
    )


def specialist_model(arm: str) -> str | None:
    """The model of a `specialist:<model>` arm (empty: the role's default), None for any other arm."""
    return arm.removeprefix(SPECIALIST_PREFIX) if arm.startswith(SPECIALIST_PREFIX) else None


LADDER: tuple[Arm, ...] = tuple(f"svg:{n}" for n in profiles.LADDER)


class ArmRow(ApiModel):
    """One run of one arm on one brief."""

    brief: str
    arm: Arm
    repeat: int
    run_id: int | None = None
    status: str = ""
    met: bool = False
    problems: list[str] = Field(default_factory=lambda: [])
    quality: float | None = None  # the universal-checks quality of the approved drawing (svg arms)
    # The absolute score of the approved drawing by a strict vision model against the brief's own checks (fidelity.py),
    # 0 to 1: what separates a drawing that meets the brief from a good one. None when it was not scored.
    fidelity: float | None = None
    judgements: int = 0
    turns: int = 0
    cost_usd: float = 0.0  # charged: 0 on the free groups
    # What the whole run tree (author, judge, section sub-agents) would cost at list price, its tokens and wall time:
    # the cost that means something on a free group, where the charge is always 0.
    list_cost_usd: float = 0.0
    tokens: int = 0
    seconds: float = 0.0
    steps: int = 0  # agent turns over the whole run tree (author, judge verdicts, section sub-agents)
    tool_calls: int = 0  # tool calls the author made over the tree
    tier: int | None = None  # the brief's difficulty tier, when it comes from a corpus folder
    # The run failed on infrastructure (the model service timed out or was unreachable) after `INFRA_RETRIES` retries: it
    # says nothing about the arm, so it is left out of the arm's denominators instead of counting as a miss.
    infra: bool = False
    error: str = ""
    # The scorer could not score a run that did run: not the arm's failure, so it is not `error` (which leaves the run out of the
    # arm's means); the run keeps its cost and quality and has no fidelity.
    score_error: str = ""
    # The judge approved no drawing: the row is the drawn version the code checks like best, so it is a result to compare and
    # never a met brief.
    unapproved: bool = False
    # The author stopped on a complaint the judge kept repeating (no progress): not a met brief, and not a miss of the same kind.
    stalled: str = ""


class ArmSummary(ApiModel):
    arm: Arm
    runs: int
    met: int
    met_share: float
    mean_cost_usd: float
    mean_turns: float
    mean_judgements: float
    mean_quality: float | None = None  # over the runs that have a drawing (svg arms)
    mean_fidelity: float | None = None  # over the runs that were scored (a run with no drawing scores 0)
    mean_list_cost_usd: float = 0.0  # per run, the whole tree at list price
    mean_tokens: int = 0
    mean_seconds: float = 0.0
    mean_steps: float = 0.0
    mean_tool_calls: float = 0.0
    list_cost_per_met_usd: float | None = None  # total list cost over the briefs met: what one success costs
    on_frontier: bool = False  # no other arm is at least as good on met share and quality and cheaper
    failed_to_run: int
    infra_failures: int = 0  # runs left out because the model service failed, not the arm


INFRA_RETRIES = 2


def _require_free_scorer(name: str, allow_paid: bool) -> None:
    """The scorer spends one model call per run, so like the author and judge it must be on a free group unless paid is asked for."""
    if not allow_paid and not harness.is_free_group(name):
        raise ValueError(
            f"The scoring model {name!r} is not in a free group: use a `free:<model>` id (or `free`, `free-small`...), "
            "or pass allow_paid / --allow-paid to spend money on purpose."
        )


def _infra_failure(res: harness.DiagramResult) -> str | None:
    """The error of a run that failed on infrastructure, or before the author took a single turn (a model that cannot be used
    for the role, a tool group that cannot be built): nothing was drawn, so it says nothing about the arm. Else None."""
    outcome: dict[str, Any] = res.run.outcome or {}
    if res.run.status == "failed" and (outcome.get("failure_kind") == "infra_failure" or res.run.turns == 0):
        return str(outcome.get("error") or "infrastructure failure")
    return None


class TreeCost(ApiModel):
    list_usd: float = 0.0
    tokens: int = 0
    seconds: float = 0.0
    steps: int = 0
    tool_calls: int = 0
    runs: int = 0


def tree_cost(s: Session, run_id: int) -> TreeCost:
    """The cost of a run and every run below it (judge verdicts, section sub-agents) at list price, in tokens and in seconds
    from the first start to the last update. A run whose list cost was not recorded counts what it was charged."""
    seen: list[AgentRun] = []
    frontier = [run_id]
    while frontier:
        found = list(
            s.scalars(select(AgentRun).where(AgentRun.id.in_(frontier), AgentRun.template_name != fidelity.TEMPLATE))
        )
        seen += found
        frontier = list(s.scalars(select(AgentRun.id).where(AgentRun.parent_run_id.in_([r.id for r in found]))))
    if not seen:
        return TreeCost()
    start = min(r.created for r in seen)
    end = max(r.updated for r in seen)
    return TreeCost(
        list_usd=round(sum(r.list_cost_usd if r.list_cost_usd is not None else r.cost_usd for r in seen), 6),
        tokens=sum(r.tokens_in + r.tokens_out for r in seen),
        seconds=round((end - start).total_seconds(), 1),
        steps=sum(r.turns for r in seen),
        tool_calls=int(
            s.scalar(
                select(func.count())
                .select_from(RunEvent)
                .where(RunEvent.run_id.in_([r.id for r in seen]), RunEvent.kind == "tool_result")
            )
            or 0
        ),
        runs=len(seen),
    )


def compare(
    s: Session,
    briefs: Sequence[DiagramBrief],
    *,
    arms: Sequence[Arm] = ("shapes", "svg"),
    runs: int = 1,
    model: str | None = None,
    judge_model: str | None = None,
    allow_paid: bool = False,
    font_files: list[str] | None = None,
    max_turns: int = 30,
    max_cost_usd: float = 1.0,
    llm_client: llm.LlmClient | None = None,
    root: Path | None = None,
    retrospect: bool = False,
    workers: int = 1,
    session_factory: Callable[[], AbstractContextManager[Session]] | None = None,
    skip: Collection[tuple[str, str, int]] = (),
    score: bool = True,
    score_model: str | None = None,
    specialist_run: Callable[..., dict[str, Any]] | None = None,
    experiment: str | None = None,
    judge_cites: bool = False,
    judge_review: bool | None = None,
    attempts: Mapping[tuple[str, str, int], int] | None = None,
) -> list[ArmRow]:
    """Run every brief through every arm `runs` times. Arms alternate within a brief so a service that slows down or
    rate limits does not favour one arm. A run that cannot start or breaks is a row with `error` and `met` False (it
    counts against its arm), never a reason to stop the comparison.

    `workers` runs that many at once, each on its own database session from `session_factory` (required above 1); the
    rows come back in the order the runs were listed, whatever order they finished in. `skip` is `(brief title, arm,
    repeat)` triples already done, left out of the plan (resuming). `score` has a strict vision model score each approved
    drawing against the brief's own checks afterwards (`fidelity.py`; `score_model` defaults to the judge model); a run
    with no drawing at all scores 0 (one the judge approved nothing in is scored on its best-checking version, flagged `unapproved`).

    A `specialist:<model>` arm is that specialist model's own drawing of the brief (no author, no judge), checked and scored like
    the others; `svg:<profile>@<model>` has the author start from such a drawing. `specialist_run` asks the models (default: the
    strata-models service). `experiment` tags every run with that name in its context (see `rows_from_db`). `attempts`
    supplies a previous comparison's highest root-launch attempt per planned repeat, so resumptions keep repeat identity
    and make each replacement's attempt distinct, rather than renumbering by completion order."""
    planned_attempts = dict(attempts or {})
    attempts_lock = Lock()

    def next_attempt(row: ArmRow) -> int:
        # The ID belongs to the root launch, not the inner engine's model/validator retries. Every caller receives the
        # next integer, even if two workers finish brief-column-repeat cells out of order.
        key = (row.brief, row.arm, row.repeat)
        with attempts_lock:
            planned_attempts[key] = planned_attempts.get(key, 0) + 1
            return planned_attempts[key]

    shared_arms = {a for a in arms if split_start(a)[0] == authoring_arm.ARM}
    if judge_review is True and any(split_start(a)[0] != "svg" and a not in shared_arms for a in arms):
        raise ValueError(
            "--judge-review is for svg and shared-authoring arms: a shapes arm has no source to review. Leave the shapes arms out (or leave the flag unset: the svg arms review, the shapes arm judges pairwise)."
        )
    if judge_review is False and shared_arms:
        raise ValueError("--no-judge-review cannot change the shared authoring kind's reviewer; leave the flag unset.")
    if judge_cites and any(split_start(a)[0] != "svg" for a in arms):
        raise ValueError(
            "--judge-cites is for legacy svg arms: a shapes or shared-authoring arm has no citing-judge option."
        )
    if score:
        _require_free_scorer(score_model or judge_model or settings.diagram_judge_model(), allow_paid)
    plan = [
        ArmRow(brief=brief.title, arm=arm, repeat=repeat)
        for brief in briefs
        for repeat in range(1, runs + 1)
        for arm in arms
        if (brief.title, arm, repeat) not in skip
    ]
    by_title = {b.title: b for b in briefs}

    def one(row: ArmRow, db_session: Session) -> ArmRow:
        start_xml: str | None = None
        layout_runs: list[int] = []
        start_model = split_start(row.arm)[1]
        author_brief = by_title[row.brief]  # what the author reads (a gold arm takes the description out of it)

        def _run(kind: Literal["shapes", "svg", "author_svg"], profile: str | None) -> harness.DiagramResult:
            attempt = next_attempt(row)
            if kind == authoring_arm.ARM:
                return authoring_arm.run_diagram(
                    db_session,
                    author_brief,
                    model=model,
                    judge_model=judge_model,
                    allow_paid=allow_paid,
                    font_files=font_files,
                    max_turns=max_turns,
                    max_cost_usd=max_cost_usd,
                    llm_client=llm_client,
                    root=root,
                    experiment=experiment,
                    experiment_repeat=row.repeat,
                    experiment_attempt=attempt,
                )
            return harness.run_diagram(
                db_session,
                author_brief,
                arm=kind,
                profile=profile,
                model=model,
                judge_model=judge_model,
                judge_cites=judge_cites,
                judge_review=judge_review,
                allow_paid=allow_paid,
                font_files=font_files,
                max_turns=max_turns,
                max_cost_usd=max_cost_usd,
                llm_client=llm_client,
                root=root,
                retrospect=retrospect,
                start_xml=start_xml,
                start_model=start_model or None,
                experiment=experiment,
                experiment_repeat=row.repeat,
                experiment_attempt=attempt,
            )

        alone = specialist_model(row.arm)
        if alone is not None:
            from strataagent.diagrams import specialist_eval  # imports ArmRow from here

            try:
                return specialist_eval.alone(
                    db_session,
                    row,
                    by_title[row.brief],
                    model=alone or None,
                    run=specialist_run or specialist.runner(),
                    fonts=harness.resolve_fonts(by_title[row.brief], font_files),
                    score_model=(score_model or judge_model or settings.diagram_judge_model()) if score else None,
                    client=llm_client or llm.StrataModelsClient(base_url=settings.models_url()),
                    root=root,
                    experiment=experiment,
                )
            except (ValueError, RuntimeError, KeyError, TimeoutError, OSError, llm.LlmError) as e:
                row.error = str(e)  # the arm could not start: a row with an error, not the end of the comparison
                return row
        try:
            kind, profile = parse_arm(row.arm)
            if start_model is not None and start_model.startswith(layout.PREFIX):
                db_session.commit()  # the model may take a while: no transaction held open meanwhile
                planner, _, drawer = start_model.removeprefix(layout.PREFIX).partition(layout.SPLIT)
                start_xml, planned = layout.draft(
                    db_session,
                    by_title[row.brief],
                    model=planner,
                    specialist_model=drawer or None,
                    run=specialist_run or (specialist.runner() if drawer else None),
                    client=llm_client or llm.StrataModelsClient(base_url=settings.models_url()),
                    root=root,
                    experiment=experiment,
                )
                layout_runs = [int(i) for i in cast(list[Any], planned.get("run_ids") or [])]
            elif start_model is not None and start_model.startswith(gold.PREFIX):
                db_session.commit()
                start_xml, drawn = gold.draft(
                    db_session,
                    by_title[row.brief],
                    model=start_model.removeprefix(gold.PREFIX),
                    client=llm_client or llm.StrataModelsClient(base_url=settings.models_url()),
                    root=root,
                    experiment=experiment,
                    run=specialist_run
                    or (specialist.runner() if gold.is_specialist(start_model.removeprefix(gold.PREFIX)) else None),
                )
                layout_runs = [int(i) for i in cast(list[Any], drawn.get("run_ids") or [])]
                author_brief = author_brief.model_copy(
                    update={"overview": ""}
                )  # the author never reads the description
            elif start_model is not None and start_model.startswith((components.PREFIX, components.FULL_PREFIX)):
                db_session.commit()
                full = start_model.startswith(components.FULL_PREFIX)
                planner, _, drawer = start_model.removeprefix(
                    components.PREFIX if not full else components.FULL_PREFIX
                ).partition("+")
                whole = by_title[row.brief]
                part_runs: list[int] = []

                def draw_part(sub: DiagramBrief) -> str | None:
                    """One part's own agent run on its one-element brief; its final drawing (approved, else the best it had)."""
                    done = harness.run_diagram(
                        db_session,
                        sub,
                        arm=cast(Literal["shapes", "svg"], kind),
                        profile=profile,
                        model=model,
                        judge_model=judge_model,
                        judge_cites=judge_cites,
                        judge_review=judge_review,
                        allow_paid=allow_paid,
                        font_files=font_files,
                        max_turns=components.PART_TURNS,
                        max_cost_usd=max_cost_usd,
                        llm_client=llm_client,
                        root=root,
                        retrospect=False,
                        experiment=experiment,
                    )
                    part_runs.append(done.run.id)
                    ref = harness.latest_approved(db_session, done.run.id) or harness.latest_unapproved(
                        db_session, done.run.id
                    )
                    return artifacts.read_bytes(db_session, ref.sha256, root=root)[1].decode("utf-8") if ref else None

                try:
                    start_xml, built = components.assemble(
                        db_session,
                        whole,
                        planner=planner,
                        drawer=drawer,
                        client=llm_client or llm.StrataModelsClient(base_url=settings.models_url()),
                        root=root,
                        experiment=experiment,
                        full=full,
                        run=specialist_run or (specialist.runner() if drawer else None),
                        draw_part=None if drawer else draw_part,
                    )
                except (ValueError, RuntimeError) as e:
                    if part_runs:  # no author run exists to link them to: name them, so their cost is not lost
                        raise type(e)(f"{e} (part agent runs made: {part_runs})") from e
                    raise
                layout_runs = [int(i) for i in cast(list[Any], built.get("run_ids") or [])] + part_runs
            elif start_model is not None:
                from strataagent.diagrams import specialist_eval  # imports ArmRow from here

                start_xml = specialist_eval.stored_draft(db_session, by_title[row.brief], start_model, root=root)
                if start_xml is None:  # none stored yet: ask the model
                    db_session.commit()  # which may take minutes to load: no transaction held open meanwhile
                    start_xml, _ = specialist.draft(
                        by_title[row.brief], model=start_model or None, run=specialist_run or specialist.runner()
                    )
            res = _run(kind, profile)
            for _ in range(INFRA_RETRIES):
                if _infra_failure(res) is None:
                    break
                row.run_id = res.run.id
                res = _run(kind, profile)
        except (ValueError, RuntimeError, KeyError, TimeoutError, llm.LlmError) as e:
            row.error = str(e)
            return row
        down = _infra_failure(res)
        if down is not None:
            row.run_id, row.error, row.infra, row.status = res.run.id, down, True, res.run.status
            return row
        for made in (
            layout_runs
        ):  # the layout calls are part of what the arm cost: link them to the author's run for `tree_cost`
            if (layout_row := db_session.get(AgentRun, made)) is not None:
                layout_row.parent_run_id = res.run.id
        db_session.commit()
        row.run_id = res.run.id
        row.status = res.run.status
        row.problems = res.problems
        row.quality = res.quality
        row.judgements = res.judgements
        row.turns = res.run.turns
        row.cost_usd = res.run.cost_usd
        spent = tree_cost(db_session, res.run.id)
        row.list_cost_usd, row.tokens, row.seconds = spent.list_usd, spent.tokens, spent.seconds
        row.steps, row.tool_calls = spent.steps, spent.tool_calls
        row.met = res.run.status == "done" and res.approved and not res.problems and not res.stalled
        row.unapproved = res.unapproved
        row.stalled = res.stalled
        if score:
            _score(row, res, db_session)
        return row

    def _score(row: ArmRow, res: harness.DiagramResult, db_session: Session) -> None:
        if res.render_sha256 is None:
            row.fidelity = 0.0
            return
        name = score_model or judge_model or settings.diagram_judge_model()
        client = llm_client or llm.StrataModelsClient(base_url=settings.models_url())
        try:
            row.fidelity = fidelity.score_run(
                db_session, res.run.id, by_title[row.brief], res.render_sha256, model=name, client=client, root=root
            ).score
        except (RuntimeError, ValueError, llm.LlmError) as e:  # the scorer failing is not the arm's fault
            row.score_error = str(e)

    @contextmanager
    def shared() -> Generator[Session]:
        try:
            yield s
        except DBAPIError:
            s.rollback()  # the connection is gone: the session starts clean for the next attempt
            raise

    def with_db_retries(row: ArmRow, fresh: Callable[[], AbstractContextManager[Session]]) -> ArmRow:
        """`one(row)`, asked again (INFRA_RETRIES times) when the database cut the connection (a transaction left idle too long, a
        restart): that says nothing about the arm, so past the retries it is an infra row. Each attempt has a session clean of the
        last (a new one in parallel runs; the shared one after a rollback in serial runs). A cut after the author's run was made
        (the row has its `run_id`) is not asked again, which would pay for the whole run twice: the row is an infra row that keeps
        the run id, and the run can be read back with `rows_from_db`."""
        attempt = 0
        while True:
            try:
                with fresh() as own:
                    return one(row, own)
            except DBAPIError as e:
                attempt += 1
                if row.run_id is not None or attempt > INFRA_RETRIES:
                    row.error, row.infra = f"{type(e).__name__}: {str(e).splitlines()[0]}", True
                    return row

    if workers <= 1:
        return [with_db_retries(row, shared) for row in plan]
    if session_factory is None:
        raise ValueError("Running more than one at once needs a session_factory: each run has its own session.")

    def in_own_session(row: ArmRow) -> ArmRow:
        try:  # a worker that breaks is a row that did not run, not the end of the comparison
            return with_db_retries(row, session_factory)
        except Exception as e:
            row.error = f"{type(e).__name__}: {e}"
            return row

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(in_own_session, plan))


def summarise(rows: Sequence[ArmRow], *, tier: int | None = None) -> list[ArmSummary]:
    """Per arm: how many runs met the brief, the mean quality, and what that cost (mean list cost, tokens and seconds per
    run, and the list cost of one success), over the rows of one difficulty `tier` when given. Quality and cost are
    reported together on purpose: `on_frontier` marks the arms nothing else beats on both."""
    chosen = [r for r in rows if tier is None or r.tier == tier]
    out: list[ArmSummary] = []
    for arm in dict.fromkeys(r.arm for r in chosen):
        mine = [r for r in chosen if r.arm == arm and not r.infra]  # an infrastructure failure is not a miss
        ran = [r for r in mine if not r.error]
        met = sum(1 for r in mine if r.met)
        total = sum(r.list_cost_usd for r in ran)
        out.append(
            ArmSummary(
                arm=arm,
                runs=len(mine),
                met=met,
                met_share=round(met / len(mine), 3) if mine else 0.0,
                mean_cost_usd=round(statistics.fmean(r.cost_usd for r in ran), 4) if ran else 0.0,
                mean_turns=round(statistics.fmean(r.turns for r in ran), 1) if ran else 0.0,
                mean_judgements=round(statistics.fmean(r.judgements for r in ran), 1) if ran else 0.0,
                mean_quality=round(statistics.fmean(r.quality for r in ran if r.quality is not None), 3)
                if any(r.quality is not None for r in ran)
                else None,
                mean_list_cost_usd=round(total / len(ran), 5) if ran else 0.0,
                mean_tokens=round(statistics.fmean(r.tokens for r in ran)) if ran else 0,
                mean_seconds=round(statistics.fmean(r.seconds for r in ran), 1) if ran else 0.0,
                mean_steps=round(statistics.fmean(r.steps for r in ran), 1) if ran else 0.0,
                mean_tool_calls=round(statistics.fmean(r.tool_calls for r in ran), 1) if ran else 0.0,
                mean_fidelity=round(statistics.fmean(r.fidelity for r in ran if r.fidelity is not None), 3)
                if any(r.fidelity is not None for r in ran)
                else None,
                list_cost_per_met_usd=round(total / met, 5) if met else None,
                failed_to_run=len(mine) - len(ran),
                infra_failures=sum(1 for r in chosen if r.arm == arm and r.infra),
            )
        )
    mark_frontier(out)
    return out


def mark_frontier(summaries: Sequence[ArmSummary]) -> None:
    """Set `on_frontier`: an arm is off it when another is at least as good on met share and on mean fidelity (the strict
    score, when every arm was scored; else mean quality, an arm with neither counts as 0) and no dearer per run, and
    strictly better on one of the three."""

    # Fidelity and quality are different scales: the fidelity axis is used only when every arm was scored, else quality for all.
    scored = bool(summaries) and all(x.mean_fidelity is not None for x in summaries)

    def key(x: ArmSummary) -> tuple[float, float, float]:
        better = (x.mean_fidelity or 0.0) if scored else (x.mean_quality or 0.0)
        return x.met_share, better, -x.mean_list_cost_usd

    for x in summaries:
        x.on_frontier = not any(
            all(b >= a for a, b in zip(key(x), key(y), strict=True)) and key(y) != key(x)
            for y in summaries
            if y is not x
        )


def comparison_attempts(s: Session, *, experiment: str | None = None) -> dict[tuple[str, str, int], int]:
    """Highest recorded root-launch attempt per `(brief, arm, repeat)`, including unfinished roots."""
    from strataagent import engine
    from strataagent.diagrams import svg_harness

    latest: dict[tuple[str, str, int], tuple[int, int]] = {}
    for run in s.scalars(
        select(AgentRun).where(
            AgentRun.parent_run_id.is_(None),
            AgentRun.template_name.in_([harness.TEMPLATE, svg_harness.TEMPLATE, authoring_arm.TEMPLATE]),
        )
    ):
        spec = engine.RunSpec.model_validate_json(run.spec_json)
        if experiment is not None and spec.context.get("experiment") != experiment:
            continue
        marker = _experiment_marker(spec.context)
        if marker is None:
            continue
        repeat, attempt = marker
        key = (
            str(spec.context.get("brief", {}).get("title", "")),
            _comparison_arm(run, spec.context),
            repeat,
        )
        if (attempt, run.id) > latest.get(key, (0, 0)):
            latest[key] = (attempt, run.id)
    return {key: attempt for key, (attempt, _run_id) in latest.items()}


def _experiment_marker(context: Mapping[str, Any]) -> tuple[int, int] | None:
    repeat = context.get("experiment_repeat")
    attempt = context.get("experiment_attempt")
    if repeat is None and attempt is None:
        return None
    if (
        isinstance(repeat, bool)
        or not isinstance(repeat, int)
        or repeat < 1
        or isinstance(attempt, bool)
        or not isinstance(attempt, int)
        or attempt < 1
    ):
        raise ValueError("experiment_repeat and experiment_attempt must both be positive integers")
    return repeat, attempt


def _comparison_arm(run: AgentRun, context: Mapping[str, Any]) -> str:
    from strataagent.diagrams import svg_harness

    if run.template_name == authoring_arm.TEMPLATE:
        arm = authoring_arm.ARM
    elif context.get("arm") == svg_harness.ARM:
        profile = str(context.get("profile") or "")
        arm = f"svg:{profile}" if profile else "svg"
    else:
        arm = "shapes"
    if started := context.get("start"):
        arm += "@" + str(started.get("model") or "")
    return arm


def _comparison_runs(s: Session, *, experiment: str | None) -> tuple[list[AgentRun], dict[int, int]]:
    """Select one terminal attempt per explicit repeat while preserving old, unlabeled ordinals as a fallback."""
    from strataagent import engine
    from strataagent.diagrams import specialist_eval, svg_harness

    runs = list(
        s.scalars(
            select(AgentRun)
            .where(
                AgentRun.parent_run_id.is_(None),
                AgentRun.template_name.in_(
                    [harness.TEMPLATE, svg_harness.TEMPLATE, specialist_eval.TEMPLATE, authoring_arm.TEMPLATE]
                ),
                AgentRun.status.in_(["done", "failed", "budget_exhausted", "blocked"]),
            )
            .order_by(AgentRun.id)
        )
    )
    chosen: dict[tuple[str, str, int], AgentRun] = {}
    chosen_attempts: dict[tuple[str, str, int], tuple[int, int]] = {}
    repeats: dict[int, int] = {}
    labeled: set[int] = set()
    for run in runs:
        spec = engine.RunSpec.model_validate_json(run.spec_json)
        if experiment is not None and spec.context.get("experiment") != experiment:
            continue
        marker = _experiment_marker(spec.context)
        if marker is None:
            continue
        repeat, attempt = marker
        labeled.add(run.id)
        key = (
            str(spec.context.get("brief", {}).get("title", "")),
            _comparison_arm(run, spec.context),
            repeat,
        )
        if (attempt, run.id) > chosen_attempts.get(key, (0, 0)):
            chosen[key] = run
            chosen_attempts[key] = (attempt, run.id)
            repeats[run.id] = repeat
    # Earlier attempts remain in the run store for audit and resume accounting, but are not extra planned samples.
    # Exclude every explicitly tagged root from the legacy ordinal fallback, not just the selected root.
    return [*chosen.values(), *[run for run in runs if run.id not in labeled]], repeats


def rows_from_db(s: Session, *, root: Path | None = None, experiment: str | None = None) -> list[ArmRow]:
    """The rows of every finished diagram run in the database, rebuilt from the runs themselves: for a comparison that was
    stopped before it wrote its file, or one to re-read with the cost measures. The arm and brief come from the run's own
    context; `met` and `quality` from `finalize`, as in `compare`. `experiment` keeps only the runs tagged with that name."""
    from strataagent import engine
    from strataagent.diagrams import specialist_eval, svg_harness

    rows: list[ArmRow] = []
    seen: dict[tuple[str, str], int] = {}
    runs, attempts_by_root = _comparison_runs(s, experiment=experiment)
    runs.sort(key=lambda run: run.id)
    for run in runs:
        spec = engine.RunSpec.model_validate_json(run.spec_json)
        if experiment is not None and spec.context.get("experiment") != experiment:
            continue
        brief = str(spec.context.get("brief", {}).get("title", ""))
        if run.template_name == specialist_eval.TEMPLATE:
            arm_name = str(spec.context.get("arm") or "")
            k = seen[(brief, arm_name)] = seen.get((brief, arm_name), 0) + 1
            rows.append(
                specialist_eval.row_from_run(s, run, spec, DiagramBrief.model_validate(spec.context["brief"]), k)
            )
            continue
        profile = str(spec.context.get("profile") or "")
        shared = run.template_name == authoring_arm.TEMPLATE
        arm = (
            authoring_arm.ARM
            if shared
            else "shapes"
            if spec.context.get("arm") != svg_harness.ARM
            else (f"svg:{profile}" if profile else "svg")
        )
        started = spec.context.get("start")
        if started:
            arm += "@" + str(started.get("model") or "")
        n = seen[(brief, arm)] = seen.get((brief, arm), 0) + 1
        row = ArmRow(brief=brief, arm=arm, repeat=attempts_by_root.get(run.id, n), run_id=run.id, status=run.status)
        outcome: dict[str, Any] = json.loads(run.outcome_json) if run.outcome_json else {}
        if run.status == "failed" and (outcome.get("failure_kind") == "infra_failure" or run.turns == 0):
            row.infra, row.error = True, str(outcome.get("error") or "infrastructure failure")
            rows.append(row)
            continue
        try:
            res = authoring_arm.finalize(s, run.id, root=root) if shared else harness.finalize(s, run.id, root=root)
        except (ValueError, RuntimeError, KeyError) as e:
            row.error = str(e)
        else:
            row.problems, row.quality, row.judgements = res.problems, res.quality, res.judgements
            row.turns, row.cost_usd = res.run.turns, res.run.cost_usd
            row.met = res.run.status == "done" and res.approved and not res.problems and not res.stalled
            row.unapproved = res.unapproved
            row.stalled = res.stalled
            if res.render_sha256 is None:
                row.fidelity = 0.0
            else:
                try:
                    got = fidelity.stored(s, run.id, DiagramBrief.model_validate(spec.context["brief"]))
                except (
                    KeyError,
                    ValueError,
                ):  # a run from before the brief was kept in its context: no score to read back
                    got = None
                row.fidelity = got.score if got is not None else None
        spent = tree_cost(s, run.id)
        row.list_cost_usd, row.tokens, row.seconds = spent.list_usd, spent.tokens, spent.seconds
        row.steps, row.tool_calls = spent.steps, spent.tool_calls
        rows.append(row)
    return rows


def score_unscored(
    s: Session,
    *,
    model: str | None = None,
    client: llm.LlmClient | None = None,
    root: Path | None = None,
    only: Collection[int] | None = None,
    allow_paid: bool = False,
) -> list[tuple[int, float | None, str]]:
    """Score the finished diagram runs that have no fidelity yet (runs from before scoring, or whose scorer failed):
    `(run id, score, error)` for each one tried. A run with no drawing at all is not asked about, it scores 0 in the tables; one the judge
    approved nothing in is scored on its unapproved fallback drawing. `only` limits it to those run ids. The scorer must be on a free group unless `allow_paid`; a run whose brief cannot be read
    is reported as an error for that run and the rest go on."""
    from strataagent import engine
    from strataagent.diagrams import specialist_eval, svg_harness

    name = model or settings.diagram_judge_model()
    _require_free_scorer(name, allow_paid)
    ask = client or llm.StrataModelsClient(base_url=settings.models_url())
    done: list[tuple[int, float | None, str]] = []
    runs = s.scalars(
        select(AgentRun)
        .where(
            AgentRun.parent_run_id.is_(None),
            AgentRun.template_name.in_(
                [harness.TEMPLATE, svg_harness.TEMPLATE, specialist_eval.TEMPLATE, authoring_arm.TEMPLATE]
            ),
            AgentRun.status.in_(["done", "budget_exhausted", "blocked", "failed"]),
        )
        .order_by(AgentRun.id)
    )
    for run in runs:
        if only is not None and run.id not in only:
            continue
        try:
            brief = DiagramBrief.model_validate(engine.RunSpec.model_validate_json(run.spec_json).context["brief"])
            if fidelity.stored(s, run.id, brief) is not None:
                continue
            if run.template_name == specialist_eval.TEMPLATE:
                sha = json.loads(run.outcome_json or "{}").get("render_sha256")
            elif run.template_name == authoring_arm.TEMPLATE:
                sha = authoring_arm.finalize(s, run.id, root=root).render_sha256
            else:
                sha = harness.finalize(s, run.id, root=root).render_sha256
            if sha is None:
                continue
            got = fidelity.score_run(s, run.id, brief, sha, model=name, client=ask, root=root)
        except (RuntimeError, ValueError, KeyError, llm.LlmError) as e:
            done.append((run.id, None, str(e)))
        else:
            done.append((run.id, got.score, ""))
    return done
