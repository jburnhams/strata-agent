"""What a template declares about the work it hands on: the spin-off policy and its continuation edges.

agent-design `spec/keel/outputs.md` §7c: a continuation is an edge from a run's outcome back into the same template
(`target: self`); `spec/orchestration.md` §6 and `spec/keel/pipelines.md` §7f: a run that finds work outside its scope
proposes it in `Complete.report.spun_off`, and the harness (never the run) turns each proposal into a child pipeline
run. A template that enables spin-offs must declare one edge per relation it offers, so what happens to each proposal
is written down beside the template and not decided by code.

This module is leaf-level (models and validation only) so `engine.RunSpec`, the `Complete` tool and the spin-off
driver all read the same declaration.

What this build supports, and what it refuses with a sentence instead of ignoring (agent-design `FEAT-SINKS-CONTINUATIONS`):
- Edges: the two spin-off relations. The approve-then-execute edge is built in for every run granted `AskUser`
  (`clarify.py`), so declaring it here is refused. `on.expr` and non-literal `params` need an expression language
  this app does not have, so they are refused; a literal `params` value is carried to the child as context.
- Carry: `prior_attempt` and `spinoff_report`. The other carry kinds belong to edges this build does not declare.
- `run_as`: `same` (the one authenticated owner). `service` needs a service principal this app does not have yet.
- Approval: the gate binds to the proposal as filed (`report_hash`); `plan_hash` and `none` mean nothing for a
  proposal that cannot change after it is filed, so they are refused."""

from typing import Any, Literal, cast

from pydantic import Field
from strata_python.contracts import ApiModel

from strataagent.principals import PrincipalRule

Relation = Literal["blocks_this", "follows_this"]
CompleteStatus = Literal["done", "failed", "blocked", "budget_exhausted"]
CarryKind = Literal[
    "plan",
    "prior_attempt",
    "resumed_answer",
    "other_replies",
    "approved_action",
    "findings",
    "spinoff_report",
    "artifacts",
]
# The carry kinds a spin-off edge can deliver: the parent's outcome to a follow-on child, the children's reports back to
# a parent that was waiting on them.
SPINOFF_CARRY: frozenset[str] = frozenset({"prior_attempt", "spinoff_report"})

# agent-design `spec/orchestration.md` §11: spun-off tasks per run, spin-off depth, total per originating issue.
DEFAULT_MAX_PER_RUN = 2
DEFAULT_MAX_DEPTH = 0
DEFAULT_MAX_PER_SUBJECT = 8
# Longest title and rationale a proposal may carry: model-written text that reaches a later run's opening message.
MAX_TITLE_CHARS = 200
MAX_RATIONALE_CHARS = 2000
MAX_PATHS = 20


class GateChannel(ApiModel):
    """Where a run's gate questions are also posted (agent-design `ChannelRef`). One type so far: a GitHub pull request
    or issue conversation, `target` being `owner/repo#N`. The model never sees it."""

    type: Literal["github_pr"] = "github_pr"
    target: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+$")


class SpinoffPolicy(ApiModel):
    """`completion.spinoffs`: enables `report.spun_off` on `Complete`. Each entry becomes a child pipeline run."""

    # Proposals one run may make; more than this is refused by `Complete`, so the run sees why and trims its report.
    max_per_run: int = Field(default=DEFAULT_MAX_PER_RUN, ge=0)
    # How deep a chain of spin-offs may go. 0: a spun-off run may not spin off (its proposals stay in its report); 1: it
    # may, but what it spins off may not. A run that was not spun off itself may always propose.
    max_depth: int = Field(default=DEFAULT_MAX_DEPTH, ge=0)
    # The relations this template offers. Each needs a continuation edge declared for it.
    relations: list[Relation] = Field(min_length=1)
    # Open pipeline runs per subject (an issue or pull request), spin-offs included (agent-design `limits.runs_per_subject`,
    # which lives on the pipeline there; this app has no declarative pipelines, so the template carries it).
    max_per_subject: int = Field(default=DEFAULT_MAX_PER_SUBJECT, ge=1)


class AutoGate(ApiModel):
    kind: Literal["auto"]


class ApprovalGate(ApiModel):
    """An edge that waits on a person (a `spinoff_approval` gate)."""

    kind: Literal["approval"]
    # Who may answer: the run's own `answerable_by` when omitted.
    principal_set: list[PrincipalRule] | None = Field(default=None, min_length=1)
    channel: GateChannel | None = None
    bind: Literal["report_hash"] = "report_hash"
    # On expiry the proposal is abandoned. Default: the gate's 7 days.
    expires_after_s: int | None = Field(
        default=None, ge=60, le=366 * 24 * 3600
    )  # a year: past it no deadline can be made


class ContinuationOn(ApiModel):
    terminal: Literal["complete", "suspend"]
    # The parent statuses this edge starts on. Default by relation: `blocked` for blocks_this, `done` for follows_this.
    status: list[CompleteStatus] | None = Field(default=None, min_length=1)
    answer: Literal["approve", "decline", "other"] | None = None
    spinoff: Relation | None = None
    expr: str | None = None


class ContinuationTarget(ApiModel):
    template: Literal["self"]


class Continuation(ApiModel):
    """An edge from this run's outcome back into the same template (`run-spec.schema.json` `Continuation`)."""

    id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,63}$")
    on: ContinuationOn
    target: ContinuationTarget = Field(default_factory=lambda: ContinuationTarget(template="self"))
    params: dict[str, str | int | float | bool] = Field(default_factory=dict)
    carry: list[CarryKind] = Field(default_factory=list[CarryKind])
    gate: AutoGate | ApprovalGate
    run_as: Literal["same", "service"] = "same"


def statuses_for(edge: Continuation) -> list[str]:
    """The parent statuses an edge starts on."""
    if edge.on.status is not None:
        return list(edge.on.status)
    return ["blocked"] if edge.on.spinoff == "blocks_this" else ["done"]


def edge_for(edges: list[Continuation], relation: str) -> Continuation | None:
    """The one edge declared for `relation`."""
    return next((edge for edge in edges if edge.on.spinoff == relation), None)


def check(spinoffs: SpinoffPolicy | None, edges: list[Continuation]) -> None:
    """Refuse a declaration the harness could not honour. Raises `ValueError` with the sentence to show the author."""
    seen: set[str] = set()
    for edge in edges:
        if edge.id in seen:
            raise ValueError(f"Two continuations are named {edge.id!r}; each needs its own name.")
        seen.add(edge.id)
        if edge.on.answer is not None or edge.on.terminal == "suspend":
            raise ValueError(
                f"Continuation {edge.id!r}: the approve-then-execute edge is built in for any run that can ask a question, "
                "so it is not declared here."
            )
        if edge.on.expr is not None:
            raise ValueError(
                f"Continuation {edge.id!r}: `on.expr` needs an expression language this app does not have yet."
            )
        if edge.on.spinoff is None:
            raise ValueError(f"Continuation {edge.id!r}: name the spin-off relation it starts on (`on.spinoff`).")
        if isinstance(edge.gate, ApprovalGate) and edge.gate.channel is not None:
            raise ValueError(
                f"Continuation {edge.id!r}: a spin-off approval is answered at the run page; posting it on a channel is not built yet."
            )
        if edge.run_as != "same":
            raise ValueError(
                f"Continuation {edge.id!r}: `run_as: {edge.run_as}` needs a service principal this app does not have yet."
            )
        unsupported = [kind for kind in edge.carry if kind not in SPINOFF_CARRY]
        if unsupported:
            raise ValueError(
                f"Continuation {edge.id!r}: a spin-off edge carries only {sorted(SPINOFF_CARRY)}, not {sorted(unsupported)}."
            )
        if spinoffs is None:
            raise ValueError(f"Continuation {edge.id!r} is a spin-off edge, so the template must enable `spinoffs`.")
        if edge.on.spinoff not in spinoffs.relations:
            raise ValueError(
                f"Continuation {edge.id!r} starts on {edge.on.spinoff}, which `spinoffs.relations` does not offer."
            )
        # A relation fixes how the proposing run can end (`Complete` refuses the rest), so an edge that starts on any
        # other status could never fire.
        reachable = {"blocked"} if edge.on.spinoff == "blocks_this" else {"done", "blocked"}
        unreachable = sorted(set(statuses_for(edge)) - reachable)
        if unreachable:
            raise ValueError(
                f"Continuation {edge.id!r} starts on {unreachable}, but a {edge.on.spinoff} proposal only goes with a "
                f"run that ends {sorted(reachable)}, so this edge could never start."
            )
    if spinoffs is None:
        return
    for relation in spinoffs.relations:
        matching = [edge for edge in edges if edge.on.spinoff == relation]
        if not matching:
            raise ValueError(f"`spinoffs` offers {relation}, so a continuation must say what happens to one.")
        if len(matching) > 1:
            raise ValueError(f"{relation} has {len(matching)} continuations; a proposal starts exactly one edge.")


def normalise_spinoffs(
    raw: object, policy: SpinoffPolicy, status: str, starts_on: dict[str, list[str]] | None = None
) -> tuple[list[dict[str, Any]], list[str]]:
    """The proposals a `Complete` call made, cleaned, and the sentences for whatever is wrong with them.

    The run is told at once (the tool answers with an error) so it can trim its report; the harness never silently
    drops a proposal that the run believes it filed. Checked here, not in the driver, because a proposal that reaches
    the driver has already ended the run. `starts_on` maps a relation to the statuses its edge starts on (the edge's own
    `on.status`); without it the relation's default applies."""
    if not isinstance(raw, list):
        return [], ["`spun_off` must be a list of proposals."]
    items = cast(list[Any], raw)
    problems: list[str] = []
    if len(items) > policy.max_per_run:
        problems.append(
            f"{len(items)} proposals is more than the {policy.max_per_run} one run may make; keep the ones that matter most."
        )
    proposals: list[dict[str, Any]] = []
    for position, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            problems.append(f"Proposal {position} must be an object with a relation, title and rationale.")
            continue
        entry = cast(dict[str, Any], item)
        relation = entry.get("relation")
        title = str(entry.get("title") or "").strip()
        rationale = str(entry.get("rationale") or "").strip()
        if relation not in policy.relations:
            problems.append(f"Proposal {position}: relation must be one of {list(policy.relations)}.")
        if not title or len(title) > MAX_TITLE_CHARS:
            problems.append(f"Proposal {position}: the title must be one to {MAX_TITLE_CHARS} characters.")
        if not rationale or len(rationale) > MAX_RATIONALE_CHARS:
            problems.append(f"Proposal {position}: the rationale must be one to {MAX_RATIONALE_CHARS} characters.")
        if relation == "blocks_this" and status != "blocked":
            problems.append(
                f"Proposal {position}: work you cannot finish without is a blocks_this proposal, and the run then ends with status 'blocked'."
            )
        elif relation == "follows_this" and status not in ("done", "blocked"):
            problems.append(
                f"Proposal {position}: a follows_this proposal goes with a run that ended 'done' or 'blocked'."
            )
        elif (
            starts_on is not None
            and isinstance(relation, str)
            and relation in starts_on
            and status not in starts_on[relation]
        ):
            problems.append(
                f"Proposal {position}: this template starts a {relation} proposal only when the run ends {starts_on[relation]}."
            )
        paths_raw: object = entry.get("paths") or []
        kinds_raw: object = entry.get("kinds") or []
        if not isinstance(paths_raw, list) or not isinstance(kinds_raw, list):
            problems.append(f"Proposal {position}: paths and kinds must be lists of strings.")
            continue
        paths = [str(p).strip() for p in cast(list[Any], paths_raw) if str(p).strip()]
        kinds = [str(k).strip() for k in cast(list[Any], kinds_raw) if str(k).strip()]
        if len(paths) > MAX_PATHS:
            problems.append(f"Proposal {position}: name at most {MAX_PATHS} paths.")
        if len(kinds) > MAX_PATHS:
            problems.append(f"Proposal {position}: name at most {MAX_PATHS} kinds.")
        proposals.append({"relation": relation, "title": title, "rationale": rationale, "paths": paths, "kinds": kinds})
    return proposals, problems
