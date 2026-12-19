"""The author's tools for any kind: write, edit, check, one tool for each reader, and `Complete` behind the gate."""

import json
from collections.abc import Callable
from typing import Any, cast

from strataagent import artifacts, llm, settings
from strataagent.authoring.kind import Reader, ReaderContext, Verdict
from strataagent.authoring.session import Session
from strataagent.builtins import keel_builtin_tools
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool

REPLAYED_TOOLS = ("write", "edit")


def _err(text: str) -> ToolResult:
    return ToolResult(text="Error: " + text, is_error=True)


def build_tool_group(sess: Session) -> ToolGroup:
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

    def handle_write(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        artifact = args.get("artifact")
        bad = kind.shape_problems(artifact)
        if bad:
            return _err("; ".join(bad))
        sess.set_artifact(json.loads(json.dumps(artifact)))
        sess.record_if_passed()
        return _answer(ctx=ctx)

    def handle_edit(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        if sess.artifact is None:
            return _err("write the artifact first.")
        patch = cast(dict[str, Any], args.get("patch") or {})
        new, errs = kind.apply_patch(sess.brief, sess.artifact, patch)
        if errs:
            return _err("nothing was changed. " + "; ".join(errs))
        sess.set_artifact(new, patch)
        sess.record_if_passed()
        return _answer(ctx=ctx)

    def handle_check(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if sess.artifact is None:
            return _err("write the artifact first.")
        scores: dict[str, Any] = {}
        if kind.score is not None:
            scores = {k: round(v, 3) for k, (v, _src) in kind.score(sess.brief, sess.artifact, _readings(sess)).items()}
        return _answer({"computed": scores})

    def _reader_tool(r: Reader) -> ToolSpec:
        def handle(ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
            if sess.artifact is None:
                return _err("write the artifact first.")
            # A reader can take minutes (a model, a review run). The step's transaction is open around a tool call, and the
            # database drops one idle for 120 s, so release it first (strata-agent #154 did the same for round reviews).
            ctx.session.commit()
            used = sess.calls.get(r.name, 0)
            if used >= r.max_calls:
                return _err(f"the most {r.name} readings a run may ask for is {r.max_calls}.")
            fn = sess.reader_fns.get(r.name) or r.run
            model = sess.models.get(r.model_key, "") if r.model_key else ""
            approved = sess.approved if kind.mode == "keep_revert" else None
            try:
                brief = {**sess.brief, "_sources": {n: sess.sources[n] for n in r.sources if n in sess.sources}}
                use = brief if r.sources else sess.brief
                verdict: Verdict = (
                    cast(Callable[..., Verdict], fn)(
                        use,
                        sess.artifact,
                        model,
                        approved,
                        ReaderContext(ctx, sess.client or llm.StrataModelsClient(base_url=settings.models_url())),
                    )
                    if r.wants_context
                    else fn(use, sess.artifact, model, approved)
                )
            except (ValueError, RuntimeError, llm.LlmError) as e:
                return _err(f"the {r.name} could not run: {e}")
            sess.calls[r.name] = used + 1
            ok, reasons = r.passes(verdict)
            done = bool(r.done(verdict) if r.done else verdict.get("done")) if kind.mode == "keep_revert" else ok
            sess.record_reading(r.name, ok, verdict)
            if kind.mode == "keep_revert":
                sess.apply_judgement(kept=ok, done=done and ok)
            sess.record_if_passed()
            # The verdict comes first and the text stays short: the ledger keeps a bounded text of each result, and a
            # rebuild reads the verdict from it.
            return ToolResult(
                text=json.dumps(
                    {
                        "passed": ok,
                        "done": done,
                        "problems": [x[:240] for x in reasons][:8],
                        "calls_left": r.max_calls - sess.calls[r.name],
                        "still_needed": [x[:200] for x in sess.gate()],
                    },
                    ensure_ascii=False,
                )
            )

        return ToolSpec(
            name=r.name, description=r.description, parameters={"type": "object", "properties": {}}, handler=handle
        )

    def check_complete(args: dict[str, Any]) -> list[str]:
        if str(args.get("status")) == "done":
            return sess.gate()
        tried = len({c.version for c in sess.candidates})
        if str(args.get("status")) in ("failed", "blocked") and tried < kind.min_versions_before_giving_up:
            return [
                f"Only {tried} version(s) tried; give up only after {kind.min_versions_before_giving_up}. Change the text to "
                "answer what a reader listed (an edit that removes or rewrites the line it names is a try), then check and read again."
            ]
        return []

    specs = [
        ToolSpec(
            name="write",
            description=f"Set the whole artifact. {kind.artifact_description} Runs the code checks.",
            parameters={"type": "object", "properties": {"artifact": kind.artifact_schema}, "required": ["artifact"]},
            handler=handle_write,
        ),
        ToolSpec(
            name="edit",
            description=f"Change the artifact. {kind.patch_description} Nothing is applied if any change fails.",
            parameters={"type": "object", "properties": {"patch": kind.patch_schema}, "required": ["patch"]},
            handler=handle_edit,
        ),
        ToolSpec(
            name="check",
            description="Run the code checks again and show the computed scores and what is still needed for completion.",
            parameters={"type": "object", "properties": {}},
            handler=handle_check,
            read_only=True,
        ),
        *(_reader_tool(r) for r in kind.readers),
    ]
    complete = make_complete_tool(criteria=kind.criteria_of(sess.brief), check=check_complete, check_every_status=True)
    return ToolGroup([*specs, *keel_builtin_tools(), complete])


def _readings(sess: Session) -> dict[str, dict[str, Any]]:
    return {k: v.detail for k, v in sess.readings.items() if v.hash == sess.current_hash()}
