"""The author's tools for any kind: write, edit, check, one tool for each reader, and `Complete` behind the gate."""

import json
from collections.abc import Callable
from typing import Any, cast

from strataagent import artifacts, clients, llm, sandbox, settings
from strataagent.authoring.diagnostics import REPEATS_RECONSIDER, REPEATS_STALL, same_complaint, shown
from strataagent.authoring.endings import BROKEN_AFTER, REASONS
from strataagent.authoring.kind import Reader, ReaderContext, ToolBinding, Verdict
from strataagent.authoring.session import Session
from strataagent.builtins import keel_builtin_tools
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool

REPLAYED_TOOLS = ("write", "edit", "run_python")


def _err(text: str) -> ToolResult:
    return ToolResult(text="Error: " + text, is_error=True)


def build_tool_group(sess: Session, ctx: ToolContext | None = None) -> ToolGroup:
    kind = sess.kind

    def _answer(extra: dict[str, Any] | None = None, ctx: ToolContext | None = None) -> ToolResult:
        body: dict[str, Any] = {
            "version": sess.version,
            "code_problems": [f"{w}: {m}" for w, m in sess.problems()],
            "still_needed": [x[:200] for x in sess.gate()],
        }
        body.update(extra or {})
        shown = _shown(ctx)
        if shown is not None:
            body["render"] = f"artifact://{shown.sha256}"
            return ToolResult(text=json.dumps(body, ensure_ascii=False), artifacts=[shown], image_refs=[shown.sha256])
        return ToolResult(text=json.dumps(body, ensure_ascii=False))

    def _shown(ctx: ToolContext | None) -> Any:
        """The artifact as a picture, for a kind that has one: the author sees what it has made after every change."""
        if kind.render is None or ctx is None or sess.artifact is None:
            return None
        try:
            data, media = kind.render(sess.brief, sess.artifact)
            return artifacts.store_bytes(
                ctx.session,
                data,
                kind="authoring_render",
                media_type=media,
                produced_by_run_id=ctx.run_id,
                root=ctx.artifact_root,
            )
        except Exception:  # whatever it was, the change stands
            return None

    def _apply_write(artifact: Any) -> list[str]:
        """Set the whole artifact as `write` does; malformed input raises ValueError without a revision."""
        bad = kind.shape_problems(artifact)
        if bad:
            raise ValueError("; ".join(bad))
        if kind.carry is not None and sess.artifact is not None:
            artifact = kind.carry(sess.artifact, artifact)
        sess.set_artifact(json.loads(json.dumps(artifact)))
        sess.record_if_passed()
        return [f"{w}: {m}" for w, m in sess.problems()]

    def _apply_edit(patch: Any) -> list[str]:
        """Change the artifact as `edit` does."""
        if sess.artifact is None:
            raise ValueError("write the artifact first.")
        new, errs = kind.apply_patch(sess.brief, sess.artifact, cast(dict[str, Any], patch or {}))
        if errs:
            raise ValueError("nothing was changed. " + "; ".join(errs))
        sess.set_artifact(new, cast(dict[str, Any], patch))
        sess.record_if_passed()
        return [f"{w}: {m}" for w, m in sess.problems()]

    def handle_write(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            _apply_write(args.get("artifact"))
        except ValueError as e:
            return _err(str(e))
        return _answer(ctx=ctx)

    def handle_edit(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            _apply_edit(args.get("patch") or {})
        except ValueError as e:
            return _err(str(e))
        return _answer(ctx=ctx)

    def handle_check(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if sess.artifact is None:
            return _err("write the artifact first.")
        scores: dict[str, Any] = {}
        if kind.score is not None:
            scores = {k: round(v, 3) for k, (v, _src) in kind.score(sess.brief, sess.artifact, _readings(sess)).items()}
        if kind.check_summary is not None:
            scores.update(kind.check_summary(sess.brief, sess.artifact))
        return _answer({"computed": scores})

    def _reader_tool(r: Reader) -> ToolSpec:
        def handle(ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
            if sess.artifact is None:
                return _err("write the artifact first.")
            # A reader can take minutes (a model, a review run). The step's transaction is open around a tool call, and the
            # database drops one idle for 120 s, so release it first (strata-agent #154 did the same for round reviews).
            ctx.session.commit()
            used = sess.calls.get(r.name, 0)
            # One confirming read past the cap for a run that is converging: at most one complaint was left, and the text
            # has changed since. Without it a last fix goes unread and the whole run is lost.
            confirming = used == r.max_calls and r.name not in sess.readings and _one_left(sess, r.name)
            if used >= r.max_calls and not confirming:
                return _err(f"the most {r.name} readings a run may ask for is {r.max_calls}.")
            fn = sess.reader_fns.get(r.name) or r.run
            model = sess.models.get(r.model_key, "") if r.model_key else ""
            approved = sess.approved if kind.mode == "keep_revert" else None

            candidate = sess.current_hash()  # the text read: a keep-revert judgement changes the current one

            def read(previous: str = "", repeats: int = 0) -> Verdict:
                return (
                    cast(Callable[..., Verdict], fn)(
                        use,
                        sess.artifact,
                        model,
                        approved,
                        ReaderContext(
                            ctx,
                            sess.client or clients.make_client(base_url=settings.models_url()),
                            previous,
                            repeats,
                            candidate=candidate,
                            as_run=r.as_run,
                        ),
                    )
                    if r.wants_context
                    else fn(use, sess.artifact, model, approved)
                )

            extra_calls = 0
            try:
                brief = {**sess.brief, "_sources": {n: sess.sources[n] for n in r.sources if n in sess.sources}}
                # Each reading is a fresh run: told what was asked before, it does not ask for the opposite.
                earlier = sess.asked.get(r.name, [])
                if earlier:
                    brief["_earlier"] = list(earlier)
                use = brief if r.sources or earlier else sess.brief
                verdict = read()
                complaint = r.complaint(verdict)
                repeats = (
                    sess.finding_repeats.get(r.name, 0) + 1
                    if same_complaint(complaint, sess.last_findings.get(r.name, ""))
                    else 0
                )
                if r.repeat_reask and complaint and repeats == REPEATS_RECONSIDER and used + 2 <= r.max_calls:
                    # A repeat is a re-ask by design, not a free re-read: it counts toward the same reader cap.
                    try:
                        verdict = read(sess.last_findings.get(r.name, ""), repeats)
                    except (ValueError, RuntimeError, llm.LlmError):
                        pass  # preserve the first verdict when the optional re-ask fails
                    else:
                        extra_calls = 1
            except ValueError as e:  # the author's text, or an answer the reader got wrong: not a broken tool
                return _err(f"the {r.name} could not run: {e}")
            except (RuntimeError, llm.LlmError) as e:
                failed = sess.broken.get(r.name, 0) + 1
                sess.broken[r.name] = failed
                note = (
                    f" It has failed {failed} times in a row: you may end with Complete(status='blocked') saying so."
                    if failed >= BROKEN_AFTER
                    else ""
                )
                return ToolResult(
                    text=f"Error: the {r.name} could not run: {e}.{note}", is_error=True, record={"broken": failed}
                )
            sess.calls[r.name] = used + 1 + extra_calls
            ok, reasons = r.passes(verdict)
            done = bool(r.done(verdict) if r.done else verdict.get("done")) if kind.mode == "keep_revert" else ok
            complaints = r.complaints_in(verdict)
            repeats = sess.observe_complaints(r.name, complaints)
            finding = sess.last_findings[r.name] if complaints is not None else ""
            detail = {
                **verdict,
                "finding_repeats": repeats,
                "finding": finding,
                "reader_call_count": 1 + extra_calls,
            }
            sess.record_reading(r.name, ok, detail)
            if kind.mode == "keep_revert":
                sess.apply_judgement(kept=ok, done=done)
            sess.record_if_passed()
            # Only now: a result that raised above records nothing, so a rebuild keeps the count. A model outage inside a nested
            # run comes back as an unfinished verdict: it reads as before, and counts as a failure too.
            failed = sess.broken.get(r.name, 0) + 1 if verdict.get("completed") is False else 0
            if failed:
                sess.broken[r.name] = failed
            else:
                sess.broken.pop(r.name, None)
            # The verdict comes first and the text stays short: the ledger keeps a bounded text of each result. What a rebuild must
            # have whole goes in `record`.
            return ToolResult(
                record={
                    "passed": ok,
                    "done": done,
                    "reader_call_count": detail["reader_call_count"],
                    "complaints": complaints,
                    # Kept for a rebuild only: the model is told `passed`.
                    "verdict": verdict.get("verdict"),
                    "broken": failed,
                    "candidate": candidate,
                    **(
                        {
                            "reader_run": verdict.get("reader_run"),
                            "template": r.as_run.template,
                            "template_version": r.as_run.version,
                        }
                        if r.as_run
                        else {}
                    ),
                },
                text=json.dumps(
                    {
                        "passed": ok,
                        "done": done,
                        "reader_call_count": detail["reader_call_count"],
                        # One answer, `passed`: a reader's own verdict beside it read as a second, contradicting one.
                        **({"verdict": verdict.get("verdict")} if kind.mode == "keep_revert" else {}),
                        **(
                            {"advisories": shown([str(p) for p in cast(list[Any], verdict.get("problems") or [])])}
                            if ok and verdict.get("problems")
                            else {}
                        ),
                        "problems": shown(reasons),
                        "calls_left": max(0, r.max_calls - sess.calls[r.name]),
                        "finding_repeats": repeats,
                        "finding": detail["finding"],
                        **(
                            {
                                "note_calls": f"No calls left, but if you fix what is left you may call {r.name} once more."
                            }
                            if not ok and sess.calls[r.name] == r.max_calls and _one_left(sess, r.name)
                            else {}
                        ),
                        "stalled": repeats >= REPEATS_STALL,
                        **(
                            {
                                "note": "The same complaint keeps coming back. Try a different approach, check that it rests on the brief, or end blocked on this complaint if it cannot be met."
                            }
                            if repeats >= REPEATS_RECONSIDER
                            else {}
                        ),
                        "still_needed": [x[:200] for x in sess.gate()],
                    },
                    ensure_ascii=False,
                ),
            )

        return ToolSpec(
            name=r.name,
            description=r.description,
            parameters={"type": "object", "properties": {}},
            handler=handle,
            read_only=False,
        )

    def check_complete(args: dict[str, Any]) -> list[str]:
        if str(args.get("status")) == "done":
            return sess.gate()
        if str(args.get("status")) == "blocked" and sess.state.get("give_up_early"):
            return []  # a kind's tool has filed why no version can pass, so more versions would only cost turns
        if str(args.get("status")) == "blocked" and any(n >= BROKEN_AFTER for n in sess.broken.values()):
            return []  # a reader that will not run: more versions cannot be judged
        tried = len({c.version for c in sess.candidates})
        if str(args.get("status")) in ("failed", "blocked") and tried < kind.min_versions_before_giving_up:
            return [
                f"Only {tried} version(s) tried; give up only after {kind.min_versions_before_giving_up}. Change the text to "
                "answer what a reader listed (any edit that answers it is a try, but never one these instructions forbid), then check and read again."
            ]
        return []

    def check_reason(args: dict[str, Any]) -> list[str]:
        status, reason = str(args.get("status")), args.get("reason")
        if status == "done":
            return []
        if reason is not None and reason not in REASONS:
            return [f"`reason` must be one of {', '.join(REASONS)}."]
        known = sess.state.get("give_up_early") or any(n >= BROKEN_AFTER for n in sess.broken.values())
        if reason is None and status != "budget_exhausted" and not known:
            return [
                f"Say why in `reason`, one of {', '.join(REASONS)}. It is recorded as your word, to show what to fix."
            ]
        return []

    # Replay walks tools in advertised order: the artifact must precede its historical reading.
    specs: list[ToolSpec] = []
    if kind.write_tool:
        specs.append(
            ToolSpec(
                name="write",
                description=f"Set the whole artifact. {kind.artifact_description} Runs the code checks.",
                parameters={
                    "type": "object",
                    "properties": {"artifact": kind.artifact_schema},
                    "required": ["artifact"],
                },
                handler=handle_write,
                read_only=False,
            ),
        )
    if kind.edit_tool:
        specs.append(
            ToolSpec(
                name="edit",
                description=f"Change the artifact. {kind.patch_description} Nothing is applied if any change fails.",
                parameters={"type": "object", "properties": {"patch": kind.patch_schema}, "required": ["patch"]},
                handler=handle_edit,
                read_only=False,
            ),
        )

    specs += _code_tools(sess, handle_write_value=_apply_write, handle_edit_value=_apply_edit)
    specs.extend(
        [
            ToolSpec(
                name="check",
                description="Run the code checks again and show the computed scores and what is still needed for completion.",
                parameters={"type": "object", "properties": {}},
                handler=handle_check,
                read_only=True,
            ),
            *(_reader_tool(r) for r in kind.readers),
        ]
    )
    selected: list[str] = []
    if kind.prepare_session is not None:
        if ctx is None:
            raise ValueError(f"Kind {kind.name} needs a tool context to initialize its domain state.")
        kind.prepare_session(sess, ctx)
    for original in kind.extra_tools(sess) if kind.extra_tools is not None else ():
        binding = (
            original
            if isinstance(original, ToolBinding)
            else ToolBinding(spec=original, replay=original.name in kind.replayed_tools)
        )
        selected.append(binding.group or binding.spec.name)
        specs.append(binding.spec)
        if binding.replay and binding.replay_recorded is not None:
            raise ValueError(
                f"Kind {kind.name}: {binding.spec.name} cannot replay both deterministically and from the record."
            )
        if binding.replay:
            sess.replay_tools.add(binding.spec.name)
        if binding.replay_recorded is not None:
            sess.recorded_tools[binding.spec.name] = binding.replay_recorded
    sess.selected_groups = list(dict.fromkeys(selected))
    complete = make_complete_tool(
        criteria=kind.criteria_of(sess.brief),
        check=lambda args: check_complete(args) + check_reason(args),
        check_every_status=True,
        reasons=list(REASONS),
    )
    builtins = [t for t in keel_builtin_tools() if sess.report_problem or t.name != "ReportProblem"]
    all_specs = [*specs, *builtins, complete]
    names = [t.name for t in all_specs]
    if len(names) != len(set(names)):
        duplicates = sorted({n for n in names if names.count(n) > 1})
        raise ValueError(f"Kind {kind.name}: duplicate tool names: {', '.join(duplicates)}")
    return ToolGroup(all_specs)


def _one_left(sess: Session, name: str) -> bool:
    return len(sess.complaint_counts.get(name, [])) <= 1


def _readings(sess: Session) -> dict[str, dict[str, Any]]:
    return {k: v.detail for k, v in sess.readings.items() if v.hash == sess.current_hash()}


CODE_DOCS = """The artifact, as the kind's tools see it, is reachable from code (these are host functions, so they run with the kind's own
checks and an exception in one is an exception in your code):
- `artifact()` the current artifact (an object, or None before the first write); `brief()` the brief;
- `problems()` the code problems of the current artifact, as sentences;
- `write(artifact)` and `edit(patch)` do exactly what the tools of those names do (a refusal raises ValueError) and return the problems.
Use code for what repeats or is computed (many similar lines, a table, counting); a change made through code is a version like any other."""


def _code_undo(sess: Session) -> Callable[[], None]:
    """Capture task state before a sandbox call; restoring it does not depend on the interpreter."""
    saved = {
        "artifact": sess.artifact,
        "version": sess.version,
        "readings": dict(sess.readings),
        "candidates": list(sess.candidates),
        "passed": sess.passed,
        "passed_version": sess.passed_version,
        "approved": sess.approved,
        "approved_version": sess.approved_version,
        "approved_done": sess.approved_done,
        "last_findings": dict(sess.last_findings),
        "finding_repeats": dict(sess.finding_repeats),
        "complaint_counts": dict(sess.complaint_counts),
        "state": dict(sess.state),
    }

    def undo() -> None:
        # A failed program is not a revision: text, approval, progress and kind-local cache all go back together.
        for name, value in saved.items():
            setattr(sess, name, value)

    return undo


def _code_tools(sess: Session, *, handle_write_value: Any, handle_edit_value: Any) -> list[ToolSpec]:
    """`run_python` and `get_python_docs` when this run was drawn code mode and a sandbox runs here; else none."""
    if sess.code_mode != "python" or not sandbox.available():
        return []
    if sess.code is None:
        sess.code = sandbox.CodeSession()

    def functions(_ctx: ToolContext, _args: dict[str, Any]) -> dict[str, Any]:
        return {
            "artifact": lambda: sess.artifact,
            "brief": lambda: dict(sess.kind.public(sess.brief)),
            "problems": lambda: [f"{w}: {m}" for w, m in sess.problems()],
            "write": handle_write_value,
            "edit": handle_edit_value,
        }

    return sandbox.code_tools(
        sess.code,
        docs=CODE_DOCS,
        functions=functions,
        begin=lambda: _code_undo(sess),
        description="Here `write(artifact)` and `edit(patch)` change the artifact as the tools of those names do.",
    )
