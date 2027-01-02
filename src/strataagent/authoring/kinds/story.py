"""The Story kind: a short read-aloud listening story with questions, written to a spec.

The same story the story task (`strataagent.stories.harness`) writes, as a kind of the authoring engine: the brief is that
task's spec, the artifact the story JSON, a patch the task's own `edit_story` (exact replacements with `where`, plus evidence
updates). The code checks, the blind judge, the sanity reader and the structure reader are the story task's own functions and
pass rules. The one difference is the model rule: the story task requires different models, the engine lets one model fill
every role (Jonathan, 2026-12-18). The structure reader is a cheap fixed role of strata-models and takes no model."""

import json
from collections.abc import Mapping
from typing import Any, cast

from strata_python import stories as ss

from strataagent import settings
from strataagent.authoring.diagnostics import complaints_of
from strataagent.authoring.kind import Kind, Reader, Verdict, no_hiding, register
from strataagent.authoring.kinds import overlay_submit
from strataagent.stories import harness as story_harness
from strataagent.stories import sanity as story_sanity

_FULL = story_harness.SYSTEM_PROMPT
SYSTEM_PROMPT = (
    _FULL[: _FULL.index("How to work, with few turns:")]
    + f"""How to work, with few turns:
1. `write` your first full draft (the whole story JSON as the artifact). It runs the code checks and tells you the problems and the numbered sentences.
2. Fix code problems with `edit` (exact before/after replacements, each with `where`) or write the whole story again.
3. When `check` is clean, call `judge` (a blind reader answers the questions without the keys), `sanity` and `structure` together in one turn.
   They are tools of their own, called by name with no arguments. The checks are limited (judge {story_harness.MAX_JUDGEMENTS}, sanity {story_harness.MAX_SANITY}, structure {story_harness.MAX_STRUCTURE}):
   finish the fixes you can see before asking again, rather than once per small edit. Read their issues; each blocker, each wrong
   answer and each problem is yours to cure, then check, judge, sanity and structure again.
   `structure` reads the events, causes, counts and places back out of the sentences. A cause counts only when the later sentence says
   "because" or "so" outright ("The ice sat in the sun. So it melted."), and every person and thing an event names must be said in its
   own sentence (not only by a pronoun); fix what it lists.
4. A fixed `sanity` doubt is a real doubt about wording or meaning: change the text, do not argue. If a reading disagrees with the
   spec, the spec wins.
5. Call `Complete` with status 'done' only when all four passed on the current text; account for every criterion with the evidence.
   If you cannot reach it, call `Complete` with status 'blocked' and say what stopped you."""
)

CRITERIA = list(story_harness.CRITERIA)


def shape_problems(artifact: Any) -> list[str]:
    return story_harness._shape_problems(artifact)  # pyright: ignore[reportPrivateUsage]


def canonical(artifact: Any) -> str:
    """The whole story: every field is part of the text, so an edit to any of them is a new version (the story task hashed
    only title, paragraphs and questions; the engine would then have dropped an edit to `reading_level_used`)."""
    return json.dumps(artifact, sort_keys=True, ensure_ascii=False)


def apply_patch(brief: Mapping[str, Any], artifact: Any, patch: dict[str, Any]) -> tuple[Any, list[str]]:
    edit: dict[str, Any] = {
        "changes": cast(list[Any], patch.get("changes") or []),
        "evidence_updates": cast(list[Any], patch.get("evidence_updates") or []),
    }
    new, errs = ss.apply_patch(dict(brief), artifact, edit, [{"where": "story"}])
    return (artifact, errs) if errs else (new, [])


def code_checks(brief: Mapping[str, Any], artifact: Any) -> list[tuple[str, str]]:
    return list(ss.code_checks(dict(brief), artifact))


def judge(brief: Mapping[str, Any], artifact: Any, model: str, _approved: Any) -> Verdict:
    """The blind reading, with the story task's gate applied here (it needs the story): no blocker and every question
    answered as the key does."""
    reading = story_harness._models_judge(brief, artifact, model)  # pyright: ignore[reportPrivateUsage]
    if reading is None:
        raise RuntimeError("the judge could not be asked; try again")
    issues = ss.blockers(reading, [])
    wrong = story_harness._wrong_answers(artifact, reading)  # pyright: ignore[reportPrivateUsage]
    why = [f"blocker: {json.dumps(i, ensure_ascii=False)[:240]}" for i in issues]
    why += [f"question {q} was answered differently from the key" for q in wrong]
    return {**reading, "_gate": {"ok": not why, "why": why}}


def judge_passes(v: Verdict) -> tuple[bool, list[str]]:
    gate = cast(dict[str, Any], v.get("_gate") or {})
    return bool(gate.get("ok")), [str(w) for w in cast(list[Any], gate.get("why") or [])]


def sanity(_brief: Mapping[str, Any], artifact: Any, model: str, _approved: Any) -> Verdict:
    return story_sanity.ask(artifact, model=model)


def sanity_passes(v: Verdict) -> tuple[bool, list[str]]:
    return v.get("verdict") == "pass", [str(p)[:200] for p in cast(list[Any], v.get("problems") or [])]


def structure(_brief: Mapping[str, Any], artifact: Any, _model: str, _approved: Any) -> Verdict:
    return story_harness._models_structure(artifact)  # pyright: ignore[reportPrivateUsage]


def structure_passes(v: Verdict) -> tuple[bool, list[str]]:
    score = float(v.get("score") or 0.0)
    why = [str(p)[:200] for p in cast(list[Any], v.get("problems") or [])]
    if score < story_harness.STRUCTURE_PASS:
        why.insert(0, f"structure score {score:.2f}, below {story_harness.STRUCTURE_PASS}")
    return score >= story_harness.STRUCTURE_PASS, why


def record_result(s: Any, sess: Any, run: Any, root: Any) -> dict[str, Any] | None:
    return overlay_submit.record_overlay_result(
        s,
        sess,
        run,
        root,
        overlay_kind="story",
        submission_artifact_kind=overlay_submit.STORY_SUBMISSION_ARTIFACT_KIND,
    )


def default_models() -> dict[str, str]:
    return {
        "author": settings.story_model(),
        "judge": settings.story_judge_model(),
        "sanity": settings.story_sanity_model(),
    }


STORY = register(
    Kind(
        name="story",
        system_prompt=SYSTEM_PROMPT
        + no_hiding(
            "Do not delete an event, a cause or a question, or make a sentence vaguer, only so that a reader has nothing to object to."
        ),
        criteria=CRITERIA,
        artifact_description="The whole story JSON object.",
        artifact_schema={"type": "object"},
        patch_description=(
            "Exact replacements: changes, each with where ('story' or 'q3.prompt', 'q3.key', 'q3.choices'), before (found exactly "
            "once), after and because; optional evidence_updates (id, evidence sentence numbers). Nothing is applied if any fails."
        ),
        patch_schema={
            "type": "object",
            "properties": {
                "changes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {k: {"type": "string"} for k in ("where", "before", "after", "because")},
                        "required": ["where", "before", "after", "because"],
                    },
                },
                "evidence_updates": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "evidence": {"type": "array", "items": {"type": "integer"}},
                        },
                        "required": ["id", "evidence"],
                    },
                },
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
                "A different model reads the story blind (it does not see the keys), answers every question and lists issues. A blocker or a wrong answer fails it.",
                judge,
                judge_passes,
                model_key="judge",
                max_calls=story_harness.MAX_JUDGEMENTS,
                complaints=complaints_of(judge_passes),
            ),
            Reader(
                "sanity",
                "A model checks the story makes sense, the language is clear for the age and every question has one right answer.",
                sanity,
                sanity_passes,
                model_key="sanity",
                max_calls=story_harness.MAX_SANITY,
                complaints=complaints_of(sanity_passes),
            ),
            Reader(
                "structure",
                "A cheap model reads the events, causes, quantities and places back out of the sentences; it must score 0.9 or more.",
                structure,
                structure_passes,
                max_calls=story_harness.MAX_STRUCTURE,
                complaints=complaints_of(structure_passes),
            ),
        ),
    )
)
