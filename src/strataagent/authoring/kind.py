"""What a kind of artifact supplies to the authoring engine, and what the engine does not leave to a kind.

A kind is a definition: the brief, the artifact and how it is patched, the computed checks, the readers (judge, sanity,
anything else that reads the artifact and says pass or not), its starter and selected tool groups. The harness is
`session.py`, `tools.py` and `runner.py`; none of them names a kind. Extra tool state is deterministic and replayable;
external side effects are not hidden in artifact tools.
"""

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from strataagent.authoring.diagnostics import complaint_of

if TYPE_CHECKING:
    from strataagent.tools import ToolContext, ToolSpec

Verdict = dict[str, Any]
Artifact = Any
Brief = Mapping[str, Any]
JudgementMode = Literal["gate", "keep_revert"]


@dataclass(frozen=True)
class ToolBinding:
    """One kind-selected tool, explicitly declared replayable only when its effects are deterministic and durable."""

    spec: "ToolSpec"
    replay: bool = False
    group: str = ""
    # Model-driven effects: restore from this recorded result rather than running the model again.
    replay_recorded: Callable[["ToolContext", dict[str, Any], dict[str, Any]], Any] | None = None


@dataclass(frozen=True)
class ReaderContext:
    """The context of one reading: the author's tool context (artifacts and sub-agents) and its model client.

    The two repeat fields are set by the engine only when a reader that opted into repeated-complaint handling is
    asked again. A reader may use them to look harder rather than merely repeat the same verdict.
    """

    tool: Any  # strataagent.tools.ToolContext
    client: Any  # strataagent.llm.LlmClient | None
    previous_finding: str = ""
    finding_repeats: int = 0
    candidate: str = ""  # the digest of the text being read
    as_run: "RunReader | None" = None


# A reader is asked (brief, artifact, model, approved): `approved` is the approved version in keep-revert mode (the
# pairwise judge compares the two) and None otherwise.
ReaderFn = Callable[[Brief, Artifact, str, Artifact | None], Verdict]
# What a verdict means: (passed, reasons it did not). In keep-revert mode, "passed" means the working version is kept.
PassFn = Callable[[Verdict], tuple[bool, list[str]]]


@dataclass(frozen=True)
class Source:
    """Supporting material the work may legitimately be checked against, from another repository: stored as an artifact,
    named in the brief with why it is relevant, and read by the author with the built-in `Read` and `Grep`."""

    name: str
    why: str
    text: str
    media_type: str = "text/plain; charset=utf-8"
    provenance: Mapping[str, Any] = field(default_factory=lambda: {})  # where it came from: repo, commit, command


@dataclass(frozen=True)
class RunReader:
    """A reader that is a run (Keel `tools-and-agents.md` §4k clause 3): a template at a version, run as a child of the author's
    run. Its verdict is bound to the candidate's digest, it is paid from the root run's budget ledger, and a rebuild reads
    the stored verdict."""

    template: str
    version: int
    why: str  # why the kind needs this reader
    max_cost_usd: float  # what one reading may cost
    max_tokens_in: int


def as_child(ctx: "ReaderContext | None") -> dict[str, Any]:
    """The arguments that make a run reader's run a child of the author's, bound to the text it reads and held to what the
    kind declared one reading may cost. Empty outside a run (a direct call, a run id of 0)."""
    if ctx is None or ctx.as_run is None or not ctx.tool.run_id:
        return {}
    return {
        "parent_run_id": ctx.tool.run_id,
        "reader_of": ctx.candidate,
        "max_cost_usd": ctx.as_run.max_cost_usd,
        "max_tokens_in": ctx.as_run.max_tokens_in,
    }


@dataclass(frozen=True)
class Reader:
    """Something outside the author that reads the artifact: a tool the author calls and the gate reads."""

    name: str  # the tool name
    description: str
    run: ReaderFn
    passes: PassFn
    model_key: str | None = None  # a key of the run's `models`; None for a reader that is code or a fixed cheap role
    max_calls: int = 6
    done: Callable[[Verdict], bool] | None = None  # keep-revert: the judge's "done" for the kept version
    sources: tuple[
        str, ...
    ] = ()  # names of the kind's sources this reader is given (its brief gets them as `_sources`)
    wants_context: bool = False  # the reader function takes a fifth argument, a `ReaderContext`
    complaint: Callable[[Verdict], str] = complaint_of  # complaint for progress tracking (empty when there is none)
    # For a reader that lists several problems: every complaint of a verdict, each followed on its own (`diagnostics.complaints_of`). Else `complaint`.
    complaints: Callable[[Verdict], list[str] | None] | None = None
    repeat_reask: bool = False  # opt in to one re-ask on the second matching complaint (requires wants_context)
    as_run: RunReader | None = None  # a reader that is a run (requires wants_context, for the author's run)

    def __post_init__(self) -> None:
        if self.as_run is not None and not (self.wants_context and self.as_run.why):
            raise ValueError(f"The {self.name} reader is a run: it wants the context and says why the kind needs it.")

    def complaints_in(self, verdict: Verdict) -> list[str] | None:
        """The complaints of a verdict: the listed ones, or the reader's single one; None when the reading did not finish, so it says nothing."""
        if self.complaints is not None:
            return self.complaints(verdict)
        one = self.complaint(verdict)
        return [one] if one else []


def earlier_note(brief: Mapping[str, Any]) -> str:
    """What earlier readings of this run asked, for the next one (`_earlier`, set by the reader tool); "" for a first reading."""
    asked = brief.get("_earlier")
    if not asked:
        return ""
    return (
        "Earlier readings of this work asked: "
        + " | ".join(str(a) for a in asked)
        + ". Do not ask for the reverse of one of these; if one was wrong, say so plainly. Still report every real blocker."
    )


def no_hiding(hiding: str) -> str:
    """The paragraph every kind's prompt ends with, in the words of its own artifact (agent-design `spec/keel/tools-and-agents.md` §4j). A problem
    an author reports can be fixed by a person or a code change; one it edited out of sight cannot, and the pass would then be worth nothing."""
    return (
        f"\n\nNever get a pass by hiding a problem. {hiding} Curing the fault is what is wanted; making it harder to see is not. A problem you "
        "cannot cure, leave as it is: fix the rest, then call `Complete` with status 'blocked' (not 'done' or 'failed') and list every problem "
        "that is left and where it shows."
    )


REPORT_FAULTS = (
    "\n\nSome faults are in code and not in what you write: how the app draws or marks something, a generator, a library component "
    "or a check that is wrong. Before `Complete`, call `ReportProblem` once for each such fault that you cannot fix from your artifact, "
    "saying what you saw, where (the artifact, seed or level) and what should happen. That list is where they get fixed; a fault "
    "mentioned only in your final summary is easily lost. Do not report faults that you fixed."
)


@dataclass(frozen=True)
class Kind:
    name: str
    system_prompt: str  # ends with `no_hiding(...)`, or says the same in its own words
    criteria: list[str]
    mode: JudgementMode = "gate"
    artifact_description: str = "The whole artifact."
    artifact_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    patch_description: str = "Exact replacements."
    patch_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    canonical: Callable[[Artifact], str] = lambda a: json.dumps(a, sort_keys=True, ensure_ascii=False)
    shape_problems: Callable[[Any], list[str]] = lambda a: [] if a else ["the artifact is empty"]
    apply_patch: Callable[[Brief, Artifact, dict[str, Any]], tuple[Artifact, list[str]]] = lambda b, a, p: (
        a,
        ["this kind has no patch"],
    )
    code_checks: Callable[[Brief, Artifact], list[tuple[str, str]]] = lambda b, a: []
    readers: tuple[Reader, ...] = ()
    score: Callable[[Brief, Artifact, Mapping[str, Verdict]], dict[str, tuple[float, str]]] | None = None
    # What `check` shows of the code checks' own run (layers, error and warning counts), for a kind with no score.
    check_summary: Callable[[Brief, Artifact], dict[str, Any]] | None = None
    public: Callable[[Brief], dict[str, Any]] = lambda b: {k: v for k, v in b.items() if not k.startswith("_")}
    default_models: Callable[[], dict[str, str]] = lambda: {}
    sources: Callable[[Brief], list[Source]] = (
        lambda b: []
    )  # what the author and the readers may check against, as precise as the work needs
    criteria_for: Callable[[Brief], list[str]] | None = None  # criteria that depend on the brief (else `criteria`)
    render: Callable[[Brief, Artifact], tuple[bytes, str]] | None = (
        None  # the artifact as a picture (bytes, media type):
    )
    # shown to the author after every change, so an artifact that is seen is seen
    reference: Callable[[Brief], tuple[bytes, str] | None] | None = (
        None  # a picture the work is made to match (bytes, media type): stored and shown to the author at the start
    )
    extra_tools: Callable[[Any], list[Any]] | None = (
        None  # the kind's own tools for a session (`ToolSpec`s): a handler that changes the artifact sets it on the session
    )
    replayed_tools: tuple[
        str, ...
    ] = ()  # names of extra tools whose calls a rebuild replays (those that change the artifact)
    carry: Callable[[Artifact, Artifact], Artifact] | None = (
        None  # (old, new): what a whole rewrite keeps of the artifact it replaces
    )
    report_faults: bool = False  # always offer `ReportProblem`, not only to a share of runs
    min_versions_before_giving_up: int = 0  # a blocked/failed `Complete` is refused until this many versions were tried
    starter: Callable[[Brief], Artifact] | None = None  # an optional deterministic first artifact
    starter_name: str = "blank"  # recorded when the starter creates a candidate; "blank" if the author writes first
    code_mode: str | None = None  # `off` or `python` for every run of the kind, instead of the drawn setting
    write_tool: bool = True  # suppress when a domain requires its own whole-artifact mutation
    edit_tool: bool = True  # while preserving common commits, checks, readers, replay and completion
    # Record existing application outcomes (e.g. a candidate + approval) on completion, never arbitrary external effects.
    record_result: Callable[..., Any] | None = None
    # Initialize domain state through ToolContext before binding/replay (reads only; run id may be 0 before creation).
    prepare_session: Callable[..., Any] | None = None
    # Enrich the starting brief once before `run_authoring` stores sources or starts the run (never called on replay).
    prepare_brief: Callable[[dict[str, Any]], dict[str, Any]] | None = None

    # What the first message adds from the prepared session (more text, and picture refs), for a source the brief only
    # names by id. Not used where the caller writes the first message itself.
    opening: Callable[[Any], tuple[str, list[str]]] | None = None
    # Brief fields that are files: each arrives as an uploaded artifact (`authoring/inputs.py`), never a path.
    file_fields: tuple[str, ...] = ()
    # Whether a passing result is sent to Flashtap as a draft, so a queued run needs to be told whether to.
    drafts: bool = False

    def criteria_of(self, brief: Brief) -> list[str]:
        return list(self.criteria_for(brief)) if self.criteria_for is not None else list(self.criteria)

    def text_hash(self, artifact: Artifact) -> str:
        return hashlib.sha256(self.canonical(artifact).encode()).hexdigest()[:16]


KINDS: dict[str, Kind] = {}


def register(kind: Kind) -> Kind:
    if kind.name in KINDS and KINDS[kind.name] is not kind:
        raise ValueError(f"A kind named {kind.name} is already registered.")
    names = [r.name for r in kind.readers]
    reserved = {"write", "edit", "check", "Complete"}
    if len(set(names)) != len(names) or reserved & set(names):
        raise ValueError(f"Kind {kind.name}: reader names must be unique and not one of {sorted(reserved)}.")
    if kind.mode == "keep_revert" and len(kind.readers) != 1:
        raise ValueError(f"Kind {kind.name}: a keep-revert kind has exactly one judge.")
    for reader in kind.readers:
        if reader.repeat_reask and not reader.wants_context:
            raise ValueError(f"Kind {kind.name}: a repeated-question reader needs ReaderContext ({reader.name}).")
    KINDS[kind.name] = kind
    return kind
