"""The Lesson kind: a short read-aloud lesson of true statements, written to a spec built from the curriculum.

The same lesson the lesson task (`strataagent.lessons.harness`) writes, expressed as a kind of the authoring engine: the
brief is that task's spec, the artifact is the lesson JSON, the code checks and the two readers (curriculum judge and
sanity) are the lesson task's own functions and pass rules. The one difference is the model rule: the lesson task requires
three different models, the engine lets one model fill every role (Jonathan, 2026-12-18)."""

import json
import re
from collections.abc import Mapping
from typing import Any, cast

from strataagent import settings
from strataagent.authoring.diagnostics import complaints_of
from strataagent.authoring.kind import Kind, Reader, Verdict, no_hiding, register
from strataagent.authoring.kinds import overlay_submit
from strataagent.lessons import harness as lesson_harness
from strataagent.lessons import readers as lesson_readers

_FULL = lesson_harness.SYSTEM_PROMPT
SYSTEM_PROMPT = (
    _FULL[: _FULL.index("How to work, with few turns:")]
    + """How to work, with few turns:
1. `write` your first full draft (the whole lesson JSON as the artifact). It runs the code checks and tells you the problems.
2. Fix problems with `edit` (exact replacements in the lesson JSON text, each `before` found once) or write the whole lesson again.
3. When `check` is clean, call `judge` and `sanity` together in one turn. Read what they list; each contradicted claim, each wrong
   version that could be true and each problem is yours to cure, then check, judge and sanity again.
4. A `review` doubt is real: change the text, do not argue. If a reading disagrees with the spec, the spec wins.
5. Call `Complete` with status 'done' only when all three passed on the current text; account for every criterion with the evidence.
   If you cannot reach it, call `Complete` with status 'blocked' and say what stopped you."""
)

CRITERIA = list(lesson_harness.CRITERIA)


def shape_problems(artifact: Any) -> list[str]:
    return [] if isinstance(artifact, dict) and artifact else ["the artifact is the lesson JSON object"]


def canonical(artifact: Any) -> str:
    return json.dumps(artifact, indent=1, sort_keys=True, ensure_ascii=False)


def apply_patch(_brief: Mapping[str, Any], artifact: Any, patch: dict[str, Any]) -> tuple[Any, list[str]]:
    text = canonical(artifact)
    changes = cast(list[dict[str, Any]], patch.get("changes") or [])
    if not changes:
        return artifact, ["give at least one change"]
    errs: list[str] = []
    for i, c in enumerate(changes, 1):
        before, after = str(c.get("before", "")), str(c.get("after", ""))
        n = text.count(before) if before else 0
        if n != 1:
            errs.append(f"change {i}: `before` must occur exactly once in the lesson JSON (found {n})")
        else:
            text = text.replace(before, after)
    if errs:
        return artifact, errs
    try:
        out: Any = json.loads(text)
    except json.JSONDecodeError as e:
        return artifact, [f"the edit leaves the lesson as invalid JSON: {e}"]
    if not isinstance(out, dict):
        return artifact, ["the edit leaves the lesson as something other than a JSON object"]
    return cast(dict[str, Any], out), []


def code_checks(brief: Mapping[str, Any], artifact: Any) -> list[tuple[str, str]]:
    out = [("lesson", p) for p in lesson_harness.code_problems(brief, artifact)]
    if isinstance(artifact, dict) and cast(dict[str, Any], artifact).get("status") != "draft":
        out.append(("lesson", 'status must be "draft": a person signs a lesson off, never a reader'))
    return out


def judge(brief: Mapping[str, Any], artifact: Any, model: str, _approved: Any) -> Verdict:
    """The reading, with the lesson task's gate applied here (it needs the lesson, which a pass rule is not given): that
    every claim, wrong version and example was read, and the rest."""
    reading = lesson_readers.judge(brief, artifact, model=model)
    ok, why = lesson_harness.judge_passes(reading, artifact)
    return {**reading, "_gate": {"ok": ok, "why": why}}


def judge_passes(v: Verdict) -> tuple[bool, list[str]]:
    gate = v.get("_gate")
    if isinstance(gate, dict):
        g = cast(dict[str, Any], gate)
        return bool(g.get("ok")), [str(w) for w in cast(list[Any], g.get("why") or [])]
    return lesson_harness.judge_passes(v)


# What the judge left out or read twice is a fault of the reading: it keeps the gate shut, but the author cannot cure it by editing.
_UNREAD = re.compile(
    r"^the judge (did not|read an? .* twice|read example )|^(claim|the wrong version of) .* has no (status|verdict|arguable or silly reading)$"
)


def judge_complaints(v: Verdict) -> list[str] | None:
    def of_the_work(verdict: Verdict) -> tuple[bool, list[str]]:
        ok, why = judge_passes(verdict)
        return ok, [w for w in why if not _UNREAD.match(w)]

    ok, _ = judge_passes(v)
    return complaints_of(of_the_work)(v) or ([] if ok else None)  # nothing but its own gaps: it did not finish


def sanity(brief: Mapping[str, Any], artifact: Any, model: str, _approved: Any) -> Verdict:
    return lesson_readers.sanity(brief, artifact, model=model)


def sanity_passes(v: Verdict) -> tuple[bool, list[str]]:
    return lesson_harness.sanity_passes(v)


def sanity_complaints(v: Verdict) -> list[str] | None:
    """The problems it named: a failed flag alone would make two different faults look like one that keeps coming back."""

    def named(verdict: Verdict) -> tuple[bool, list[str]]:
        ok, flags = sanity_passes(verdict)
        return ok, [str(p) for p in cast(list[Any], verdict.get("problems") or []) if str(p).strip()] or flags

    return complaints_of(named)(v)


def record_result(s: Any, sess: Any, run: Any, root: Any) -> dict[str, Any] | None:
    return overlay_submit.record_overlay_result(
        s,
        sess,
        run,
        root,
        overlay_kind="spoken_lesson",
        submission_artifact_kind=overlay_submit.LESSON_SUBMISSION_ARTIFACT_KIND,
    )


def default_models() -> dict[str, str]:
    return {
        "author": settings.lesson_model(),
        "judge": settings.lesson_judge_model(),
        "sanity": settings.lesson_sanity_model(),
    }


LESSON = register(
    Kind(
        name="lesson",
        system_prompt=SYSTEM_PROMPT
        + no_hiding(
            "Do not drop a claim, an example or a wrong version the spec asks for, or make a statement vaguer, only so that a reader has nothing to object to."
        ),
        criteria=CRITERIA,
        artifact_description="The whole lesson JSON object.",
        artifact_schema={"type": "object"},
        patch_description="Exact replacements in the lesson JSON text (keys sorted alphabetically, indented one space): changes, each with before (found once) and after.",
        patch_schema={
            "type": "object",
            "properties": {
                "changes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"before": {"type": "string"}, "after": {"type": "string"}},
                        "required": ["before", "after"],
                    },
                }
            },
            "required": ["changes"],
        },
        canonical=canonical,
        default_models=default_models,
        shape_problems=shape_problems,
        apply_patch=apply_patch,
        code_checks=code_checks,
        prepare_session=overlay_submit.prepare_session,
        record_result=record_result,
        drafts=True,
        readers=(
            Reader(
                "judge",
                "A different model checks each claim against the spec's passages, each wrong version, the examples and the skill.",
                judge,
                judge_passes,
                model_key="judge",
                max_calls=lesson_harness.MAX_JUDGEMENTS,
                complaints=judge_complaints,
            ),
            Reader(
                "sanity",
                "A model checks the lesson makes sense, is clear for the band, safe, true and unambiguous.",
                sanity,
                sanity_passes,
                model_key="sanity",
                max_calls=lesson_harness.MAX_SANITY,
                complaints=sanity_complaints,
            ),
        ),
    )
)
