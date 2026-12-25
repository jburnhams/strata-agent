"""The story run: an author model writes and edits a short listening story until four independent checks agree it is done.

A third kind of task on Keel Core, after vectorisation and redraw (docs/stories.md). Where the fixed loop in strata-python
(`stories.best_of_n`: write once, then up to N judged edits) stops when it runs out of rounds, this one lets the author
iterate, but never lets it grade its own work: the checks are tools run by other code or other models, and the
completion gate reads their record, not the author's say-so.

Rules this module enforces so a prompt does not have to:
- the four checks are code (`stories.code_checks`, the same ones the fixed loop and the pack use), a blind judge
  (strata-models' `judge-story`, answer keys hidden), a sanity reading (`sanity.py`) and a structure reading (`describe-story`
  held to the text, scoring 0.9 or more as the pack export asks), the judge and the sanity model
  being different models from the author and from each other;
- a reading belongs to one exact text: any change to the story makes every earlier reading stale, and `Complete(done)`
  needs a fresh reading of the current text from each, with no blocker, every blind answer matching its key and a pass;
- the result is the last story that passed the gate, kept as a run artifact; a run that ends without one says so and
  has no result, so an unchecked draft can never be the deliverable;
- every state change is replayable from the event ledger (a worker that restarts rebuilds the story; a judge or sanity
  call is replayed from its recorded outcome, never asked again)."""

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session
from strata_python import stories as ss
from strata_python.contracts import ApiModel

from strataagent import artifacts, clients, engine, llm, settings, store
from strataagent.builtins import keel_builtin_tools
from strataagent.models import AgentRun, RunEvent
from strataagent.stories import sanity
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool

WORKLOAD = "story"
TEMPLATE = "story.write"
REPLAYED_TOOLS: frozenset[str] = frozenset({"write_story", "edit_story", "judge", "sanity", "structure"})
MAX_JUDGEMENTS = 8
MAX_SANITY = 6
MAX_STRUCTURE = 6
STRUCTURE_PASS = 0.9  # the score Flashtap's pack export asks of a reading before it keeps one
CRITERIA = [
    "Every key fact is stated in its required words and the code checks find no problem.",
    "The blind judge answered every question as the key does and reported no blocker, on the final text.",
    "The sanity check passed on the final text: it makes sense, the language is clear for the age and every question has one right answer.",
    "The structure reading of the final text scores 0.9 or more: its events, causes, quantities and places can be read back from the sentences.",
]

JudgeFn = Callable[[Mapping[str, Any], Mapping[str, Any], str], "dict[str, Any] | None"]
SanityFn = Callable[[Mapping[str, Any], str], "dict[str, Any]"]
StructureFn = Callable[[Mapping[str, Any]], "dict[str, Any]"]

SYSTEM_PROMPT = (
    """You write one very short read-aloud story for children, with listening questions, to a spec, as a JSON
object, and you keep improving it until four separate checks agree it is done. You do not grade your own work: `check`,
`judge`, `sanity` and `structure` do, and `Complete` refuses until each has passed on the exact text you have now.

The story JSON has exactly these fields:
{"title": "<2 to 5 words>", "reading_level_used": "<the level, in a few words>",
 "paragraphs": ["<paragraph 1>", "..."],
 "questions": [{"id": "q1", "kind": "detail | gap | order | sequence", "skill": "detail | cause | missing-word | order | sequence | vocabulary | inference",
  "prompt": "<the spoken question>", "choices": ["<choice>", "<choice>"], "key": "<the correct choice; for a sequence the cards in
  the right order joined with ' > '>", "evidence": [<sentence numbers>]}]}

The spec (in the first message) binds you:
- brief: what the story is about; nothing in it may be dropped and no new main event added. key_facts: each stated outright in its own
  short sentence (inside the words-per-sentence limit from your first draft: plain words, the subject named, no articles dropped to squeeze it),
  unchanged, using at least one of its must_say words literally. reading_level, limits and english (British) as given.
- item_types and question_mix say which questions the set must contain: a "detail" question has 2 or 3 short spoken choices; a "gap"
  repeats a story sentence with one word replaced by "blank" and 2 or 3 words to pick from (every wrong word fits the grammar); an
  "order" asks which happened first, two choices; a "sequence" has 3 or 4 short event cards and its key is their order joined with " > ".
  A "cause" question (skill "cause") needs the cause stated outright next to its effect ("The coat dripped. So the bowl went plink.").
- Past tense, each character named once. Nothing may need a picture. The child hears the story once or twice and cannot look back.
- Questions: each answerable by listening alone and settled by one sentence (give its number; sentences are numbered from 1 across
  the whole story). Choices in one question are written alike, every wrong choice is false in the story, none sound alike spoken,
  none longer than the limit.

How to work, with few turns:
1. `write_story` with your first full draft. It runs the code checks and tells you the problems and the numbered sentences.
2. Fix code problems with `edit_story` (exact before/after replacements) or write the whole story again.
3. When `check` is clean, call `judge` (a blind reader answers the questions without the keys), `sanity` and `structure` together in one turn.
   They are tools of their own, called by name with no arguments, in the tool list beside `write_story`; `Read` and `Grep` open artifacts
   by a ref and cannot run them (there is no artifact to open here). The checks are limited, and each result says how many are left
   (judge {MAX_JUDGEMENTS}, sanity {MAX_SANITY}, structure {MAX_STRUCTURE}): finish the fixes you can see before asking again, rather than once per small edit.
   Read their issues; each blocker, each wrong answer and each problem is yours to cure, then check, judge, sanity and structure again.
   `structure` reads the events, causes, counts and places back out of the sentences. A cause counts only when the later sentence says
   "because" or "so" outright ("The ice sat in the sun. So it melted."), and every person and thing an event names must be said in its
   own sentence (not only by a pronoun); fix what it lists.
4. A fixed `sanity` doubt is a real doubt about wording or meaning: change the text, do not argue. If a reading disagrees with the
   spec, the spec wins.
5. Call `Complete` with status 'done' only when all four passed on the current text; account for every criterion with the evidence.
   If you cannot reach it, call `Complete` with status 'failed' and say what stopped you.""".replace(
        "{MAX_JUDGEMENTS}", str(MAX_JUDGEMENTS)
    )
    .replace("{MAX_SANITY}", str(MAX_SANITY))
    .replace("{MAX_STRUCTURE}", str(MAX_STRUCTURE))
)


def text_hash(story: Mapping[str, Any]) -> str:
    """A hash of the story as it reads (title, paragraphs, questions): a reading is valid only for the hash it was made on."""
    body = {k: story.get(k) for k in ("title", "paragraphs", "questions")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


@dataclass
class Reading:
    """One check's outcome on one exact text."""

    hash: str
    ok: bool
    detail: dict[str, Any] = field(default_factory=lambda: {})


@dataclass
class StorySession:
    """Working state of one story run: the spec, the current text and the latest reading of each check on it."""

    spec: dict[str, Any]
    judge_model: str
    sanity_model: str
    judge_fn: JudgeFn
    sanity_fn: SanityFn
    structure_fn: StructureFn
    story: dict[str, Any] | None = None
    version: int = 0
    judgements: int = 0
    sanity_runs: int = 0
    structure_runs: int = 0
    judge_reading: Reading | None = None
    sanity_reading: Reading | None = None
    structure_reading: Reading | None = None
    passed: dict[str, Any] | None = None

    def current_hash(self) -> str:
        return text_hash(self.story) if self.story else ""

    def set_story(self, story: dict[str, Any]) -> None:
        self.story = story
        self.version += 1

    def problems(self) -> list[tuple[str, str]]:
        return ss.code_checks(self.spec, self.story) if self.story else []

    def gate(self) -> list[str]:
        """What still stands in the way of `done`, empty when the story may be recorded."""
        if self.story is None:
            return ["No story has been written yet: call write_story."]
        out = [f"code check, {w}: {m}" for w, m in self.problems()]
        h = self.current_hash()
        if self.judge_reading is None or self.judge_reading.hash != h:
            out.append("The blind judge has not read this exact text: call judge.")
        elif not self.judge_reading.ok:
            out.append("The blind judge did not pass this text: cure its issues, then check and judge again.")
        if self.sanity_reading is None or self.sanity_reading.hash != h:
            out.append("The sanity check has not read this exact text: call sanity.")
        elif not self.sanity_reading.ok:
            out.append("The sanity check did not pass this text: cure its problems, then check and sanity again.")
        if self.structure_reading is None or self.structure_reading.hash != h:
            out.append("The structure reading has not read this exact text: call structure.")
        elif not self.structure_reading.ok:
            out.append(
                "The structure reading did not pass this text: fix what it lists, then check and structure again."
            )
        return out

    def record_if_passed(self) -> None:
        """Keep the story the gate passed: it is the run's result, whatever is written after it."""
        if self.story is not None and not self.gate():
            self.passed = json.loads(json.dumps(self.story))


class StoryResult(ApiModel):
    """What a story run produced."""

    run: engine.RunSummary
    story_sha256: str | None = None
    approved: bool = False
    judgements: int = 0
    sanity_runs: int = 0
    structure_runs: int = 0
    notes: list[str] = Field(default_factory=lambda: [])


def new_session(
    spec: Mapping[str, Any],
    *,
    judge_model: str,
    sanity_model: str,
    judge_fn: JudgeFn | None = None,
    sanity_fn: SanityFn | None = None,
    structure_fn: StructureFn | None = None,
) -> StorySession:
    return StorySession(
        spec=dict(spec),
        judge_model=judge_model,
        sanity_model=sanity_model,
        judge_fn=judge_fn or _models_judge,
        sanity_fn=sanity_fn or _models_sanity,
        structure_fn=structure_fn or _models_structure,
    )


def _models_judge(spec: Mapping[str, Any], story: Mapping[str, Any], model: str) -> dict[str, Any] | None:
    from strata_python import stories as _ss
    from strata_python.clients import models

    # `judge_story` fixes max_tokens at 3500, which a verbose model (Haiku) overruns: an empty answer, "finish max_tokens". The
    # same call with room for it (strata-python has no parameter for it, so its private one is used).
    return models._story_answer(  # pyright: ignore[reportPrivateUsage]
        "judge", _ss.blind_context(dict(spec), dict(story)), "strata-agent", "low", model, None, max_tokens=8000
    )


def _models_sanity(story: Mapping[str, Any], model: str) -> dict[str, Any]:
    return sanity.ask(story, model=model)


def _models_structure(story: Mapping[str, Any]) -> dict[str, Any]:
    """Ask strata-models' `describe-story` role (a cheap model) to read the story's structure, then hold the reading to the
    text with strata-python's own checks, the ones Flashtap's pack export applies: the score and the problems found."""
    from strata_python.clients import models

    reading = models.describe_story(story, "strata-agent", priority="low")
    if reading is None:
        raise RuntimeError("the structure reader gave no reading")
    _, problems = ss.structure_checks(story, reading)
    return {"score": ss.structure_score(story, reading), "problems": list(problems)}


def _numbered(story: Mapping[str, Any]) -> list[str]:
    return [f"{i}. {s}" for i, s in enumerate(ss.sentences(list(story.get("paragraphs", []))), start=1)]


def _wrong_answers(story: Mapping[str, Any], reading: Mapping[str, Any]) -> list[str]:
    """Ids of the questions the blind judge did not answer as the key does (or did not answer at all)."""
    got = {str(a.get("id")): a for a in cast(list[Mapping[str, Any]], reading.get("answers") or [])}
    out: list[str] = []
    for q in cast(list[Mapping[str, Any]], story.get("questions", [])):
        a = got.get(str(q.get("id")))
        if a is None or not ss.same_answer(q.get("kind"), str(a.get("choice", "")), str(q.get("key", ""))):
            out.append(str(q.get("id")))
    return out


def _shape_problems(story: Any) -> list[str]:
    if not isinstance(story, dict):
        return ["the story must be an object"]
    s = cast(dict[str, Any], story)
    out: list[str] = []
    if not isinstance(s.get("paragraphs"), list) or not s["paragraphs"]:
        out.append("paragraphs must be a list of text")
    if not isinstance(s.get("questions"), list) or not s["questions"]:
        out.append("questions must be a list")
    for q in cast(list[Any], s.get("questions") or []):
        if not isinstance(q, dict):
            out.append("each question must be an object")
            continue
        qd = cast(dict[str, Any], q)
        for k in ("id", "kind", "prompt", "choices", "key", "evidence", "skill"):
            if k not in qd:
                out.append(f"question {qd.get('id', '?')} lacks {k}")
    return out


def build_tool_group(sess: StorySession) -> ToolGroup:
    """The author's tools, the two readers, and `Complete` with the gate over the recorded readings."""

    def _answer(story: dict[str, Any], extra: dict[str, Any] | None = None) -> ToolResult:
        probs = sess.problems()
        body: dict[str, Any] = {
            "version": sess.version,
            "sentences": _numbered(story),
            "code_problems": [f"{w}: {m}" for w, m in probs],
            "still_needed": sess.gate(),
        }
        if not probs and body["still_needed"]:
            # Said where the model is looking: runs on weaker models went to `Read` here instead of calling the checkers.
            body["next"] = (
                "Code checks are clean. Now call the tools `judge`, `sanity` and `structure` (no arguments) in one turn."
            )
        body.update(extra or {})
        return ToolResult(text=json.dumps(body, ensure_ascii=False))

    def handle_write(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        story = args.get("story")
        bad = _shape_problems(story)
        if bad:
            return ToolResult(text="Error: " + "; ".join(bad), is_error=True)
        sess.set_story(cast(dict[str, Any], json.loads(json.dumps(story))))
        # A write can clear the last code problem without changing the text the readings were made on.
        sess.record_if_passed()
        return _answer(sess.story or {})

    def handle_edit(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        if sess.story is None:
            return ToolResult(text="Error: write the story first.", is_error=True)
        edit: dict[str, Any] = {
            "changes": cast(list[Any], args.get("changes") or []),
            "evidence_updates": cast(list[Any], args.get("evidence_updates") or []),
        }
        # The author may remove or merge a sentence: it is the owner of the story (the fixed loop's reviewer issue says so).
        new, errs = ss.apply_patch(sess.spec, sess.story, edit, [{"where": "story"}])
        if errs:
            return ToolResult(text="Error: nothing was changed. " + "; ".join(errs), is_error=True)
        sess.set_story(new)
        sess.record_if_passed()
        return _answer(sess.story or {})

    def handle_check(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if sess.story is None:
            return ToolResult(text="Error: write the story first.", is_error=True)
        computed = ss.computed_scores(sess.spec, sess.story)
        return _answer(sess.story, {"computed": {k: (None if v is None else round(v, 2)) for k, v in computed.items()}})

    def handle_judge(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if sess.story is None:
            return ToolResult(text="Error: write the story first.", is_error=True)
        if sess.judgements >= MAX_JUDGEMENTS:
            return ToolResult(text=f"Error: the most judgements a run may ask for is {MAX_JUDGEMENTS}.", is_error=True)
        reading = sess.judge_fn(sess.spec, sess.story, sess.judge_model)
        if reading is None:
            return ToolResult(text="Error: the judge could not be asked; try again.", is_error=True)
        sess.judgements += 1
        issues = ss.blockers(reading, [])
        cand = ss.score_candidate(sess.spec, sess.story, reading, round=sess.version, parent=None)
        wrong = _wrong_answers(sess.story, reading)
        answers_ok = not wrong
        sess.judge_reading = Reading(
            sess.current_hash(), ok=not issues and answers_ok, detail={"blockers": issues, "total": cand.total}
        )
        sess.record_if_passed()
        minors = [
            {k: str(v)[:160] for k, v in i.items()}
            for i in cast(list[dict[str, Any]], reading.get("issues") or [])
            if i not in issues
        ][:6]
        # The verdict comes first and the text stays short: the ledger keeps a bounded text of each result, and a rebuild reads the verdict from it.
        return ToolResult(
            text=json.dumps(
                {
                    "passed": sess.judge_reading.ok,
                    "blind_answers_match_keys": answers_ok,
                    "questions_answered_differently_from_the_key": wrong,
                    "blockers": [{k: str(v)[:240] for k, v in i.items()} for i in issues][:8],
                    "other_issues": minors,
                    "total": round(cand.total, 3),
                    "judgements_left": MAX_JUDGEMENTS - sess.judgements,
                    "still_needed": [x[:200] for x in sess.gate()],
                },
                ensure_ascii=False,
            )
        )

    def handle_sanity(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if sess.story is None:
            return ToolResult(text="Error: write the story first.", is_error=True)
        if sess.sanity_runs >= MAX_SANITY:
            return ToolResult(text=f"Error: the most sanity checks a run may ask for is {MAX_SANITY}.", is_error=True)
        try:
            verdict = sess.sanity_fn(sess.story, sess.sanity_model)
        except (ValueError, RuntimeError, llm.LlmError) as e:
            return ToolResult(text=f"Error: the sanity check could not run: {e}", is_error=True)
        sess.sanity_runs += 1
        sess.sanity_reading = Reading(sess.current_hash(), ok=verdict.get("verdict") == "pass", detail=verdict)
        sess.record_if_passed()
        return ToolResult(
            text=json.dumps(
                {
                    "verdict": verdict.get("verdict"),
                    "problems": [str(p)[:200] for p in cast(list[Any], verdict.get("problems") or [])][:8],
                    "sanity_left": MAX_SANITY - sess.sanity_runs,
                    "still_needed": [x[:200] for x in sess.gate()],
                },
                ensure_ascii=False,
            )
        )

    def handle_structure(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if sess.story is None:
            return ToolResult(text="Error: write the story first.", is_error=True)
        if sess.structure_runs >= MAX_STRUCTURE:
            return ToolResult(
                text=f"Error: the most structure readings a run may ask for is {MAX_STRUCTURE}.", is_error=True
            )
        try:
            got = sess.structure_fn(sess.story)
        except (ValueError, RuntimeError, llm.LlmError) as e:
            return ToolResult(text=f"Error: the structure reading could not run: {e}", is_error=True)
        sess.structure_runs += 1
        score = float(got.get("score") or 0.0)
        sess.structure_reading = Reading(sess.current_hash(), ok=score >= STRUCTURE_PASS, detail=got)
        sess.record_if_passed()
        return ToolResult(
            text=json.dumps(
                {
                    "passed": sess.structure_reading.ok,
                    "score": round(score, 2),
                    "problems": [str(p)[:200] for p in cast(list[Any], got.get("problems") or [])][:8],
                    "structure_left": MAX_STRUCTURE - sess.structure_runs,
                    "still_needed": [x[:200] for x in sess.gate()],
                },
                ensure_ascii=False,
            )
        )

    def check_complete(args: dict[str, Any]) -> list[str]:
        if str(args.get("status")) != "done":
            return []
        return sess.gate()

    story_prop: dict[str, Any] = {"type": "object", "description": "The whole story JSON, as in the system prompt."}
    specs = [
        ToolSpec(
            name="write_story",
            description="Set the whole story (title, paragraphs, questions). Runs the code checks and answers with the numbered sentences.",
            parameters={"type": "object", "properties": {"story": story_prop}, "required": ["story"]},
            handler=handle_write,
            read_only=False,
        ),
        ToolSpec(
            name="edit_story",
            description=(
                "Change the story by exact replacements. Each change: where ('story' or 'q3.prompt', 'q3.key', 'q3.choices'), before "
                "(text found exactly once), after, because. Nothing is applied if any change fails."
            ),
            parameters={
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
            handler=handle_edit,
            read_only=False,
        ),
        ToolSpec(
            name="check",
            description="Run the code checks again and show the computed scores and what is still needed for completion.",
            parameters={"type": "object", "properties": {}},
            handler=handle_check,
            read_only=True,
        ),
        ToolSpec(
            name="judge",
            description=(
                "A different model reads the story blind (it does not see the keys), answers every question and lists issues. A blocker "
                "or a wrong answer means the text is not done."
            ),
            parameters={"type": "object", "properties": {}},
            handler=handle_judge,
            read_only=False,
        ),
        ToolSpec(
            name="sanity",
            description=(
                "A different model checks the whole story once more: does it make sense, is any language confusing or odd for the age, "
                "is every question unambiguous with the right key, is it safe and true."
            ),
            parameters={"type": "object", "properties": {}},
            handler=handle_sanity,
            read_only=False,
        ),
    ]
    specs.append(
        ToolSpec(
            name="structure",
            description=(
                "A cheap reader pulls the events, causes, counts and places out of the sentences and the program holds that reading "
                "to the text. It must score 0.9 or more; its problems say which sentence to change (usually a cause with no "
                "'because' or 'so', or an actor named only by a pronoun)."
            ),
            parameters={"type": "object", "properties": {}},
            handler=handle_structure,
            read_only=False,
        )
    )
    complete = make_complete_tool(criteria=CRITERIA, check=check_complete)
    return ToolGroup([*specs, *keel_builtin_tools(), complete])


def rebuild_session(run: AgentRun, spec: engine.RunSpec, session: Session, client: Any = None) -> StorySession:
    """Rebuild a run's story from its ledger: story changes replayed in order, each reading applied from its record.

    A judge or sanity call is not asked again during the replay: its recorded outcome is put back against the text it
    was made on, so a restart cannot change a verdict already given. The rebuilt session keeps the real readers, so the
    author can still judge and sanity-check any text it changes after the restart."""
    del client
    c = spec.context
    sess = new_session(
        cast(dict[str, Any], c["spec"]),
        judge_model=str(c.get("judge_model") or settings.story_judge_model()),
        sanity_model=str(c.get("sanity_model") or settings.story_sanity_model()),
    )
    tools = build_tool_group(sess)
    events = list(session.scalars(select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.seq.asc())))
    results: dict[str, dict[str, Any]] = {}
    for ev in events:
        if ev.kind == "tool_result":
            payload = cast(dict[str, Any], json.loads(ev.payload_json))
            results[str(payload.get("id"))] = payload
    tctx = ToolContext(session=session, run_id=run.id)
    for ev in events:
        if ev.kind != "tool_call":
            continue
        call = cast(dict[str, Any], json.loads(ev.payload_json))
        name = str(call.get("name"))
        res = results.get(str(call.get("id")))
        if res is None or res.get("is_error") or name not in REPLAYED_TOOLS:
            continue
        if name in ("judge", "sanity", "structure"):
            text = str(res.get("text") or "")
            ok = (
                re.match(r'\{"passed": true', text) is not None
                if name in ("judge", "structure")
                else re.match(r'\{"verdict": "pass"', text) is not None
            )
            reading = Reading(sess.current_hash(), ok=ok)
            if name == "judge":
                sess.judgements += 1
                sess.judge_reading = reading
            elif name == "structure":
                sess.structure_runs += 1
                sess.structure_reading = reading
            else:
                sess.sanity_runs += 1
                sess.sanity_reading = reading
            sess.record_if_passed()
            continue
        replayed = tools.execute(tctx, name, cast(dict[str, Any], call.get("arguments") or {}), endings_only=False)
        if replayed.is_error:
            raise RuntimeError(f"Could not rebuild the story: {name} failed on replay: {replayed.text}")
    return sess


def tools_for_run(run: AgentRun, *, root: Path | None = None, llm_client: llm.LlmClient | None = None) -> ToolGroup:
    """Worker hook: the tool group for a story run, with its story rebuilt from the ledger."""
    del root, llm_client
    s = object_session(run)
    if s is None:
        raise RuntimeError("A story run must be attached to a session to rebuild its tools.")
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    return build_tool_group(rebuild_session(run, spec, s))


def spec_problems(spec: Mapping[str, Any]) -> list[str]:
    """What makes a spec impossible to meet, found before a run is spent on it. A key fact must be stated "unchanged" in its own sentence
    (the author's prompt, the judge's rule), so a fact longer than the words-per-sentence limit can never be met: the code check passes
    on its `must_say` words, then the judge asks for the whole fact and the code check refuses the sentence, until the run's turns are
    gone (run 911, 2026-12-14: five facts of 13 to 16 words against a limit of 10; learning 4). The spec's maker shortens them."""
    limits = cast(Mapping[str, Any], spec.get("limits") or {})
    limit = limits.get("max_words_per_sentence")
    if not limit:
        return []
    facts = cast(list[Mapping[str, Any]], spec.get("key_facts") or [])
    return [
        f"key fact {f.get('id', '?')} has {len(str(f.get('text', '')).split())} words, over the limit of {limit} words a sentence: {f.get('text')}"
        for f in facts
        if len(str(f.get("text", "")).split()) > limit
    ]


def run_story(
    s: Session,
    spec: Mapping[str, Any],
    *,
    model: str | None = None,
    judge_model: str | None = None,
    sanity_model: str | None = None,
    priority: llm.Priority = "high",
    max_turns: int = 24,
    max_cost_usd: float = 1.0,
    llm_client: llm.LlmClient | None = None,
    judge_fn: JudgeFn | None = None,
    sanity_fn: SanityFn | None = None,
    structure_fn: StructureFn | None = None,
    root: Path | None = None,
) -> tuple[StoryResult, dict[str, Any] | None]:
    """Run a story to the end and return the result and the last story that passed the gate (None if none did)."""
    if priority != "high":
        # Only a high-priority run is stepped synchronously; normal/low park as waiting_llm and the loop below would
        # stop with the run still pending and its passing text held only in this process.
        raise ValueError("A story run is synchronous, so its priority must be 'high'.")
    if bad := spec_problems(spec):
        raise ValueError("The spec cannot be met: " + "; ".join(bad))
    author = model or settings.story_model()
    j_model = judge_model or settings.story_judge_model()
    s_model = sanity_model or settings.story_sanity_model()
    # Keel §4h rule 3 as the redraw task keeps it: nothing grades itself, and the two readers differ.
    if len({author, j_model, s_model}) != 3:
        raise ValueError(
            f"The author, the judge and the sanity checker must be three different models (got {author}, {j_model}, {s_model})."
        )
    client = llm_client or clients.make_client(base_url=settings.models_url())
    sess = new_session(
        spec,
        judge_model=j_model,
        sanity_model=s_model,
        judge_fn=judge_fn,
        sanity_fn=sanity_fn,
        structure_fn=structure_fn,
    )
    tools = build_tool_group(sess)
    public = ss.public_spec(spec)
    user = (
        "Write this story to the spec, then check it until it is done.\nSpec:\n"
        + json.dumps(public, ensure_ascii=False, indent=1)
        + f"\nYou have {max_turns} turns."
    )
    run_spec = engine.RunSpec(
        template_name=TEMPLATE,
        system_prompt=SYSTEM_PROMPT,
        model=author,
        priority=priority,
        initial_user_message=user,
        max_tokens=16_000,
        budgets=engine.RunBudgets(max_turns=max_turns, max_cost_usd=max_cost_usd, max_tokens_in=2_000_000),
        criteria=CRITERIA,
        context={
            "workload": WORKLOAD,
            "spec": dict(spec),
            "judge_model": j_model,
            "sanity_model": s_model,
        },
    )
    run = engine.create_run(s, run_spec)
    row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    while row.status in ("queued", "running"):
        row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    summary = store.get_run(s, row.id)
    notes: list[str] = []
    sha: str | None = None
    if sess.passed is None:
        notes.append("No version of the story passed all four checks, so there is no result.")
    else:
        ref = artifacts.store_text(
            s,
            json.dumps(sess.passed, ensure_ascii=False, indent=1),
            kind="story",
            media_type="application/json",
            produced_by_run_id=row.id,
            root=root,
        )
        sha = ref.sha256
    if summary.status == "budget_exhausted":
        notes.append("The run stopped on its budget; the result is the last story that passed all four checks, if any.")
    return (
        StoryResult(
            run=summary,
            story_sha256=sha,
            approved=sess.passed is not None,
            judgements=sess.judgements,
            sanity_runs=sess.sanity_runs,
            structure_runs=sess.structure_runs,
            notes=notes,
        ),
        sess.passed,
    )
