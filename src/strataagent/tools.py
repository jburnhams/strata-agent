"""Keel Core tool surface: typed tools, `ToolGroup` grants/overrides, tolerant input normalisation, artifact offloading,
and deterministic pre-completion gates (including the frozen acceptance-criteria check)."""

import copy
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import ValidationError
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import streaks
from strataagent.artifacts import ArtifactRef, format_stub, preview_text, store_text
from strataagent.continuations import MAX_PATHS, SpinoffPolicy, normalise_spinoffs

ToolUse = Literal["during", "finish", "both"]
Visibility = Literal["loaded", "hidden"]


def _empty_refs() -> list[ArtifactRef]:
    return []


def _empty_strs() -> list[str]:
    return []


def _empty_str_dict() -> dict[str, str]:
    return {}


def _empty_any_dict() -> dict[str, Any]:
    return {}


def _empty_allowed() -> dict[str, list[Any]]:
    return {}


class PendingMcpTask(ApiModel):
    """The saved identity and polling schedule of an acknowledged MCP task."""

    server: str
    tool: str
    task_id: str
    arguments_digest: str
    ttl_ms: int | None
    deadline: float
    poll_at: float


@dataclass
class ToolContext:
    """Execution context handed to every tool handler."""

    session: Session
    run_id: int
    artifact_root: Path | None = None
    durable_mcp: bool = False
    mcp_polled: bool = False
    pending_mcp: PendingMcpTask | None = None
    # Tools with a `brief` that have given their full description in this run. The engine keeps it in the run's state: a `ToolGroup` is built again
    # whenever a run is resumed, and would give the description again.
    described: set[str] = field(default_factory=set[str])
    # The turn offers only ending tools (the last one): a tool must not send the model off to read or look. Passed in because
    # the run's stored state is written only when the step ends.
    endings_only: bool = False
    # Nothing is waiting on this run, so a tool that drives a sub-agent may let it go back to `queued` for want of plan
    # allowance and return `pending_child`; the call is then made again, with `resume_child`, when the child is due.
    may_defer: bool = False
    resume_child: int | None = None


@dataclass
class ToolResult:
    """Normalised result returned by a tool handler."""

    text: str
    artifacts: list[ArtifactRef] = field(default_factory=_empty_refs)
    image_refs: list[str] = field(default_factory=_empty_strs)
    pinned_image_refs: list[str] = field(default_factory=_empty_strs)
    # Audio the tool made or played (artifact sha256s, audio/*): never sent to the model, kept in the ledger so the run's
    # transcript can play what the agent heard (the same way image_refs show what it saw).
    audio_refs: list[str] = field(default_factory=_empty_strs)
    is_error: bool = False
    pending_mcp: PendingMcpTask | None = None
    # The sub-agent this call waits for (run id): the engine parks the run and repeats the call later.
    pending_child: int | None = None
    outcome: Literal["unknown"] | None = None
    # An MCP tool asked for input that no one gave, so strata-python cancelled the call (see `mcp_client`). The
    # run detail shows this as a cancelled request, not a plain failure, because the call may have done part of its work.
    input_cancelled: bool = False
    truncated: bool = False
    ending_status: str | None = None
    ending_payload: dict[str, Any] | None = None
    # Set by a tool that opened a clarify gate (`AskUser`): the engine parks the run as `waiting_human` until it is answered.
    waiting_gate_id: int | None = None
    normalisations: int = 0
    # What a rebuild of the run needs from this call, kept whole in the ledger event (its `text` is clipped there). Never sent to the model.
    record: dict[str, Any] | None = None
    # The fields a validator refused, as `streaks.note_invalid` recorded them; empty for any other failure.
    invalid: list[str] = field(default_factory=_empty_strs)
    # The arguments the call ran with, once normalised; None for a call refused before that.
    args: dict[str, Any] | None = None
    # Optional per-call override for read-only classification (e.g. deferred MCP CallMcpTool forwarding readOnlyHint).
    read_only: bool | None = None


# How long a parked task waits before its result is fetched again after a local storage failure.
RESULT_RETRY_DELAY_S = 30.0


def unknown_mcp_outcome() -> ToolResult:
    return ToolResult(
        text="Outcome unknown. The MCP task may still be running or may have ended. "
        "Do not report it as done or failed, and do not call the tool again because that may repeat the work.",
        outcome="unknown",
    )


ToolHandler = Callable[[ToolContext, dict[str, Any]], ToolResult]


@dataclass
class ToolSpec:
    """Definition of one callable tool."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler
    use: ToolUse = "during"
    aliases: dict[str, str] = field(default_factory=_empty_str_dict)
    # Most tools only look, so that is the default. A tool that writes, records something in the session or ends the run says
    # `read_only=False`: it is then replayed when a run is rebuilt, withheld from read-only sub-agents and called one at a time.
    read_only: bool = True
    no_spill: bool = False
    follows_mcp_tasks: bool = False
    allow_on_final_turn: bool = False
    # The tool parks the run for a person (`AskUser`), so it must be the only call in its turn, like an ending tool.
    parks_run: bool = False
    # Budget admission point this tool is checked at, when it is not an ordinary tool start (`sub_agent_spawn` for
    # SpawnSubagent). The engine records a refusal under this name, so the event says which point refused.
    admission: str | None = None
    # A short entry shown as the tool's description until it is first used: the first result then carries the full `description`
    # (progressive disclosure, so a tool that is rarely used costs a line of context, not its whole manual).
    brief: str | None = None
    # Safe to run beside other calls of the same turn although it writes (appends a report, records an answer to its own item).
    # A `read_only` tool is always safe. Agents over ACP only make calls side by side for tools marked so (`ToolGroup.parallel_names`).
    parallel: bool = False
    # A reading tool whose identical repeat may be answered with a short note while the earlier answer is still in the conversation
    # (`engine._shown_before`). Opt in only: never for a tool that runs code or has effects.
    note_repeats: bool = False
    # When set, an argument that is neither declared nor listed here (nor an alias) was not used, and the answer says so: a call
    # that quietly did something else than asked cost a turn or a wrong conclusion. None: the tool is not checked.
    also_takes: frozenset[str] | None = None


def _ignored_note(spec: ToolSpec, args: dict[str, Any]) -> str:
    """What to tell the model about arguments the tool does not take, or ''."""
    if spec.also_takes is None:
        return ""
    takes: dict[str, Any] = spec.parameters.get("properties") or {}
    unknown = sorted(
        k for k, v in args.items() if k not in takes and k not in spec.also_takes and v not in (None, "", [])
    )
    if not unknown:
        return ""
    return f"\n[{spec.name} ignored {', '.join(f'`{k}`' for k in unknown)}: it takes {', '.join(f'`{k}`' for k in takes)}.]"


# The most items one call of a `with_many` tool takes, so one turn cannot run a tool without limit.
MAX_MANY = 20
MAX_LABEL = 400  # of each value in a heading
# Fewer for a tool that shows a picture per item: they all land in the next turn's context.
MAX_MANY_IMAGES = 8


def _labelled(value: Any) -> str:
    """A value as it heads its answer. A cut is said outright: a reviewer read a silently cut answer back as what it had
    sent, and reported four coins accepted where it had given six."""
    text = str(value)
    return text if len(text) <= MAX_LABEL else f"{text[:MAX_LABEL]}… (cut here)"


def with_many(spec: ToolSpec, list_name: str, keys: tuple[str, ...], *, limit: int = MAX_MANY) -> ToolSpec:
    """`spec` that also takes several items in one call, under `list_name`: a list of the values of `keys[0]` when it is the only key,
    else of objects holding `keys`. Each item runs as its own call would, with the call's other arguments shared by all of them, and
    the answers come back together. One item on its own is asked as before. An agent that makes one call a turn spends one turn on the lot.
    """
    props = cast(dict[str, Any], spec.parameters["properties"])
    scalar = len(keys) == 1
    needed = [k for k in cast(list[str], spec.parameters.get("required") or []) if k in keys]
    items: dict[str, Any] = (
        props[keys[0]]
        if scalar
        else {"type": "object", "properties": {k: props[k] for k in keys}, **({"required": needed} if needed else {})}
    )
    parameters = {
        **spec.parameters,
        "properties": {**props, list_name: {"type": "array", "items": items, "maxItems": limit}},
        # Either the single form or the list satisfies the call, so the handler checks what each item needs.
        "required": [k for k in cast(list[str], spec.parameters.get("required") or []) if k not in keys],
    }

    def ask(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        # The schema can no longer require these (the list stands in for them), so a call with neither is refused here.
        missing = [k for k in needed if k not in args]
        if missing:
            return ToolResult(
                text=f"Error: pass {', '.join(f'`{k}`' for k in missing)}, or `{list_name}`.", is_error=True
            )
        return spec.handler(ctx, args)

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        given = args.get(list_name)
        rest = {k: v for k, v in args.items() if k != list_name}
        if given is None or given == []:
            return ask(ctx, _normalise_args(spec, rest)[0])
        many = cast(list[Any], given) if isinstance(given, list) else [given]
        if any(k in rest for k in keys):  # both forms: the single one is one more item, never silently dropped
            many = [rest[keys[0]] if scalar else {k: rest[k] for k in keys if k in rest}, *many]
        if len(many) > limit:
            return ToolResult(text=f"Error: `{list_name}` takes at most {limit} items, got {len(many)}.", is_error=True)
        shared = {k: v for k, v in rest.items() if k not in keys}
        results: list[tuple[str, ToolResult]] = []
        normalised = 0
        for item in many:
            if not scalar and not isinstance(item, dict):
                results.append(
                    (repr(item), ToolResult(text=f"Error: each of `{list_name}` is an object.", is_error=True))
                )
                continue
            one: dict[str, Any] = {keys[0]: item} if scalar else cast(dict[str, Any], item)
            one_args, count = _normalise_args(spec, {**shared, **one})
            normalised += count
            label = ", ".join(_labelled(one_args[k]) for k in keys[:2] if k in one_args)
            results.append((label, ask(ctx, one_args)))
        return ToolResult(
            text="\n\n".join(f"## {n}. {label}\n{r.text}" for n, (label, r) in enumerate(results, 1)),
            artifacts=[a for _, r in results for a in r.artifacts],
            image_refs=[i for _, r in results for i in r.image_refs],
            pinned_image_refs=[i for _, r in results for i in r.pinned_image_refs],
            audio_refs=[i for _, r in results for i in r.audio_refs],
            # One bad item is told in its own answer; the call as a whole failed only when nothing in it worked.
            is_error=all(r.is_error for _, r in results),
            truncated=any(r.truncated for _, r in results),
            normalisations=normalised + sum(r.normalisations for _, r in results),
        )

    return replace(
        spec,
        parameters=parameters,
        handler=handle,
        description=f"{spec.description} For several at once, pass `{list_name}`.",
    )


@dataclass
class ToolOverride:
    """Per-tool overrides inside a `ToolGroup` (Keel §0a / §4b): visibility, rename, fixed args, narrowed enums."""

    rename: str | None = None
    description: str | None = None
    visibility: Visibility = "loaded"
    fixed_args: dict[str, Any] = field(default_factory=_empty_any_dict)
    allowed_values: dict[str, list[Any]] = field(default_factory=_empty_allowed)


def _coerce_scalar(value: Any, expected_type: str | None) -> tuple[Any, bool]:
    if not isinstance(value, str) or expected_type is None:
        return value, False
    stripped = value.strip()
    if (expected_type == "array" and stripped.startswith("[")) or (
        expected_type == "object" and stripped.startswith("{")
    ):
        try:  # a list or object sent as a JSON string
            parsed: Any = json.loads(stripped)
        except ValueError:
            return value, False
        return parsed, True
    if expected_type == "integer":
        try:
            return int(stripped), True
        except ValueError:
            return value, False
    if expected_type == "number":
        try:
            return float(stripped), True
        except ValueError:
            return value, False
    if expected_type == "boolean":
        low = stripped.lower()
        if low in ("true", "false"):
            return low == "true", True
    return value, False


def _normalise_args(spec: ToolSpec, raw: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Apply declared parameter aliases and unambiguous stringified-scalar coercions without hiding unknown keys."""
    props: dict[str, Any] = spec.parameters.get("properties") or {}
    out: dict[str, Any] = {}
    count = 0
    for k, v in raw.items():
        target = spec.aliases.get(k, k)
        if target != k and target not in raw:
            count += 1
        elif target != k:
            target = k
        expected = props.get(target, {}).get("type") if isinstance(props.get(target), dict) else None
        coerced, changed = _coerce_scalar(v, expected)
        if changed:
            count += 1
        out[target] = coerced
    return out, count


class ToolGroup:
    """A granted set of tools with per-tool overrides, structural enforcement, and oversized-result offloading."""

    def __init__(
        self,
        specs: list[ToolSpec] | None = None,
        *,
        overrides: dict[str, ToolOverride] | None = None,
        max_result_chars: int = 24_000,
    ) -> None:
        self._overrides: dict[str, ToolOverride] = dict(overrides or {})
        self._by_public_name: dict[str, tuple[ToolSpec, ToolOverride]] = {}
        self.max_result_chars = max_result_chars
        # Keyed by a server's key: polls an acknowledged task on that server by its saved identity, for a run whose
        # new catalog no longer exposes the tool the task was started with.
        self.task_pollers: dict[str, Callable[[ToolContext, dict[str, Any]], ToolResult]] = {}
        for spec in specs or []:
            self.add(spec, self._overrides.get(spec.name))

    def add(self, spec: ToolSpec, override: ToolOverride | None = None) -> None:
        ov = override or ToolOverride()
        public = ov.rename or spec.name
        if public in self._by_public_name:
            raise ValueError(f"Duplicate tool name in ToolGroup: {public}")
        self._by_public_name[public] = (spec, ov)

    def get_spec(self, name: str) -> ToolSpec:
        """Return a tool's resolved definition, for adapters and inspection without mutating its grant."""
        return self._by_public_name[name][0]

    def ending_names(self) -> set[str]:
        """Names of granted tools allowed to end a run (`use` in `finish` | `both`)."""
        return {
            name
            for name, (spec, ov) in self._by_public_name.items()
            if ov.visibility != "hidden" and spec.use in ("finish", "both")
        }

    def finish_only_names(self) -> set[str]:
        """Names of granted tools that can only end a run (`use` = `finish`, such as `Complete`)."""
        return {name for name, (spec, _ov) in self._by_public_name.items() if spec.use == "finish"}

    def parking_names(self) -> set[str]:
        """Names of granted tools that park the run for a person (`ToolSpec.parks_run`)."""
        return {
            name for name, (spec, ov) in self._by_public_name.items() if spec.parks_run and ov.visibility != "hidden"
        }

    def admission_point(self, public_name: str) -> str | None:
        """The budget admission point a granted tool declares (`ToolSpec.admission`), or None for a tool start."""
        entry = self._by_public_name.get(public_name)
        return entry[0].admission if entry is not None else None

    def is_read_only(self, public_name: str) -> bool:
        """Whether `public_name` is a granted read-only tool (used for Keel §7a `unread` tracking)."""
        entry = self._by_public_name.get(public_name)
        return entry is not None and entry[0].read_only

    def notes_repeats(self, public_name: str) -> bool:
        """Whether `public_name` is a granted tool whose unchanged answer need not be shown twice (`ToolSpec.note_repeats`)."""
        entry = self._by_public_name.get(public_name)
        return entry is not None and entry[0].note_repeats

    def parallel_names(self) -> list[str]:
        """The loaded tools whose calls may be made side by side in one turn."""
        return [
            public
            for public, (spec, ov) in self._by_public_name.items()
            if ov.visibility == "loaded"
            and (spec.read_only or spec.parallel)
            and not spec.parks_run
            and spec.use not in ("finish", "both")
        ]

    def is_final_turn_bookkeeping(self, public_name: str) -> bool:
        """Whether `public_name` is a non-ending tool permitted on the budget-steered final turn."""
        entry = self._by_public_name.get(public_name)
        return entry is not None and entry[0].allow_on_final_turn and entry[0].use not in ("finish", "both")

    def advertised_schemas(
        self, *, endings_only: bool = False, allow_final_turn_bookkeeping: bool = True
    ) -> list[dict[str, Any]]:
        """OpenAI-format tool definitions visible to the model (hiding `hidden` tools and `fixed_args`)."""
        schemas: list[dict[str, Any]] = []
        for public, (spec, ov) in self._by_public_name.items():
            if ov.visibility != "loaded":
                continue
            if (
                endings_only
                and spec.use not in ("finish", "both")
                and not (allow_final_turn_bookkeeping and spec.allow_on_final_turn)
            ):
                continue
            params = copy.deepcopy(spec.parameters)
            props = params.get("properties")
            if isinstance(props, dict):
                props_d = cast(dict[str, Any], props)
                for fixed_key in ov.fixed_args:
                    props_d.pop(fixed_key, None)
                for key, allowed in ov.allowed_values.items():
                    if key in props_d and isinstance(props_d[key], dict):
                        cast(dict[str, Any], props_d[key])["enum"] = list(allowed)
            req = params.get("required")
            if isinstance(req, list):
                params["required"] = [r for r in cast(list[str], req) if r not in ov.fixed_args]
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": public,
                        # The same on every turn: a tool list that changed would lose the prompt cache and any thinking sent back
                        # (thinking.py), so a `brief` stays brief and the full text comes with the first result (`execute`).
                        "description": ov.description or spec.brief or spec.description,
                        "parameters": params,
                    },
                }
            )
        return schemas

    def execute(
        self,
        ctx: ToolContext,
        name: str,
        raw_args: dict[str, Any],
        *,
        endings_only: bool = False,
        allow_final_turn_bookkeeping: bool = True,
    ) -> ToolResult:
        """Execute a tool call with structural grant/override checks and oversized-result artifact offloading."""
        entry = self._by_public_name.get(name)
        if ctx.pending_mcp is not None and (entry is None or not entry[0].follows_mcp_tasks):
            poller = self.task_pollers.get(ctx.pending_mcp.server) if entry is None else None
            if poller is not None:
                return poller(ctx, raw_args)
            return unknown_mcp_outcome()
        if entry is None:
            return ToolResult(text=f"Error: tool '{name}' is not granted in this run.", is_error=True)
        spec, ov = entry
        if ov.visibility == "hidden":
            return ToolResult(text=f"Error: tool '{name}' is not available.", is_error=True)
        if (
            endings_only
            and spec.use not in ("finish", "both")
            and not (allow_final_turn_bookkeeping and spec.allow_on_final_turn)
        ):
            return ToolResult(
                text=f"Error: budget exhausted; only ending tools ({', '.join(sorted(self.ending_names()))}) are allowed.",
                is_error=True,
            )

        args, norm_count = _normalise_args(spec, raw_args)
        # Fixed arguments are injected harness-side and cannot be overridden by model output.
        for k, v in ov.fixed_args.items():
            args[k] = v
        for k, allowed in ov.allowed_values.items():
            if k in args and args[k] not in allowed:
                return ToolResult(
                    text=f"Error: argument '{k}' must be one of {allowed}, got {args[k]!r}.",
                    is_error=True,
                    normalisations=norm_count,
                )

        invalid: set[str] = set()
        try:
            with streaks.collecting() as invalid:
                try:
                    result = spec.handler(ctx, args)
                except ValidationError as e:
                    streaks.note_invalid(e)
                    raise
        except Exception as e:
            if ctx.pending_mcp is not None:
                if isinstance(e, OSError):
                    # A local failure while processing a finished task (e.g. storing its image) says nothing about the
                    # task: the server still holds the result, so keep the handle parked and fetch it again on a later poll.
                    return ToolResult(
                        text="Waiting to store the finished MCP task result; it will be fetched again.",
                        pending_mcp=ctx.pending_mcp.model_copy(update={"poll_at": time.time() + RESULT_RETRY_DELAY_S}),
                    )
                return unknown_mcp_outcome()
            return ToolResult(
                text=f"Error executing '{name}': {e}",
                is_error=True,
                normalisations=norm_count,
                invalid=sorted(invalid),
                args=args,
            )

        result.normalisations += norm_count
        result.args = args
        if result.is_error:
            result.invalid = sorted(invalid)
        if len(result.text) > self.max_result_chars and result.ending_status is None and not spec.no_spill:
            total_lines = len(result.text.splitlines())
            ref = store_text(
                ctx.session,
                result.text,
                kind="tool_output",
                produced_by_run_id=ctx.run_id,
                meta={"tool": name, "lines": total_lines},
                root=ctx.artifact_root,
                commit=ctx.pending_mcp is None,
            )
            result.artifacts.append(ref)
            result.text = format_stub(ref, preview_text(result.text), total_lines=total_lines)
        # After the spill, so the note is never stored away with a long answer.
        result.text += _ignored_note(spec, {k: v for k, v in args.items() if k not in ov.fixed_args})
        if spec.brief and name not in ctx.described and not result.is_error:
            # After the spill above, so a long result's stub still carries the description instead of storing it away with the text.
            ctx.described.add(name)
            result.text += f"\n\n[{name}: full description, shown once]\n{spec.description}"
        return result


def make_complete_tool(
    *,
    criteria: list[str] | None = None,
    check: Callable[[dict[str, Any]], list[str]] | None = None,
    spinoffs: SpinoffPolicy | None = None,
    starts_on: dict[str, list[str]] | None = None,
    check_every_status: bool = False,
    reasons: list[str] | None = None,
) -> ToolSpec:
    """Keel's structured `Complete` ending tool with frozen acceptance-criteria and deterministic post-checks."""
    frozen = list(criteria or [])

    def _handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        status = str(args.get("status") or "")
        summary = str(args.get("summary") or "").strip()
        # Every problem that can be seen from these arguments goes back at once, so one call can fix them all.
        errors: list[str] = []
        if status not in ("done", "failed", "blocked", "budget_exhausted"):
            errors.append("status must be one of 'done', 'failed', 'blocked', 'budget_exhausted'.")
        if not summary:
            errors.append("summary must be non-empty.")
        if errors:
            if check is not None and status not in ("failed", "blocked", "budget_exhausted"):
                errors += check(args)
            return ToolResult(text="Error: " + "\n- ".join(errors), is_error=True)

        if status == "done" and frozen:
            reported = args.get("criteria")
            if not isinstance(reported, list):
                return ToolResult(
                    text=f"Error: status='done' requires a 'criteria' list covering all {len(frozen)} frozen criteria.",
                    is_error=True,
                )
            by_text: dict[str, dict[str, Any]] = {}
            for item in cast(list[Any], reported):
                if isinstance(item, dict):
                    item_d = cast(dict[str, Any], item)
                    if isinstance(item_d.get("criterion"), str):
                        by_text[item_d["criterion"]] = item_d
            problems: list[str] = []
            for req in frozen:
                rec = by_text.get(req)
                if rec is None:
                    problems.append(f"missing criterion: {req!r}")
                elif rec.get("status") is None:
                    problems.append(
                        f"the entry for {req!r} has no 'status' field: add status 'met', 'not_met' or 'not_verified' to it"
                    )
                elif rec.get("status") != "met":
                    problems.append(f"criterion not met ({rec.get('status')!r}): {req!r}")
                elif not str(rec.get("evidence") or "").strip():
                    problems.append(f"missing evidence for criterion: {req!r}")
            if problems:
                return ToolResult(
                    text="Complete(done) rejected by criteria gate:\n- " + "\n- ".join(problems),
                    is_error=True,
                )

        if spinoffs is None:
            # Not offered, so never stored: a raw entry would reach the filing code unchecked.
            args = {k: v for k, v in args.items() if k != "spun_off"}
        elif "spun_off" in args:
            proposals, problems = normalise_spinoffs(args["spun_off"], spinoffs, status, starts_on)
            if problems:
                return ToolResult(text="Complete rejected:\n- " + "\n- ".join(problems), is_error=True)
            args = {**args, "spun_off": proposals}

        if (status == "done" or check_every_status) and check is not None:
            check_errors = check(args)
            if check_errors:
                return ToolResult(
                    text=f"Complete({status}) rejected by verification check:\n- " + "\n- ".join(check_errors),
                    is_error=True,
                )

        return ToolResult(
            text=f"Completed with status={status}.",
            ending_status=status,
            ending_payload=dict(args),
        )

    props: dict[str, Any] = {
        "status": {"type": "string", "enum": ["done", "failed", "blocked", "budget_exhausted"]},
        "summary": {"type": "string", "description": "Concise human-readable summary of the outcome."},
    }
    required = ["status", "summary"]
    if reasons:
        props["reason"] = {
            "type": "string",
            "enum": reasons,
            "description": "When the status is not 'done': the one class that says why.",
        }
    if frozen:
        props["criteria"] = {
            "type": "array",
            "description": "One entry per frozen acceptance criterion (verbatim text, status, evidence).",
            "items": {
                "type": "object",
                "properties": {
                    "criterion": {"type": "string", "enum": frozen},
                    "status": {"type": "string", "enum": ["met", "not_met", "not_verified"]},
                    "evidence": {"type": "string"},
                },
                "required": ["criterion", "status", "evidence"],
            },
        }
        required.append("criteria")

    if spinoffs is not None and spinoffs.max_per_run > 0:
        props["spun_off"] = {
            "type": "array",
            "maxItems": spinoffs.max_per_run,
            "description": (
                "Work you found outside your scope that you did NOT do. Each entry is a proposal the harness turns into "
                "its own run; you never start it. `blocks_this`: you cannot finish without it, so end with status "
                "'blocked' and this run is picked up again with its report. `follows_this`: you finished your own scope "
                "and something else also needs doing. A proposal is not a way to hand off your own task: do what is in "
                "scope first."
            ),
            "items": {
                "type": "object",
                "properties": {
                    "relation": {"type": "string", "enum": list(spinoffs.relations)},
                    "title": {"type": "string", "description": "What needs doing, in one line."},
                    "rationale": {"type": "string", "description": "Why this run did not do it."},
                    "paths": {
                        "type": "array",
                        "items": {"type": "string"},
                        "maxItems": MAX_PATHS,
                        "description": "Where the work is, as best you know.",
                    },
                    "kinds": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_PATHS},
                },
                "required": ["relation", "title", "rationale"],
            },
        }

    # The criteria are frozen at spawn and the gate matches them verbatim, so the model must see their exact text:
    # without it, a trial run on Haiku invented its own criteria and status='done' was refused by the gate.
    description = "Finish the run with a structured status and summary."
    if frozen:
        listed = "\n".join(f"- {c}" for c in frozen)
        description += (
            " status='done' needs one `criteria` entry per acceptance criterion below, with `criterion` copied"
            f" verbatim, status 'met' and evidence:\n{listed}"
        )
    return ToolSpec(
        name="Complete",
        description=description,
        parameters={"type": "object", "properties": props, "required": required},
        handler=_handle,
        use="finish",
        read_only=False,
    )
