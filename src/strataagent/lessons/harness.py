"""The lesson run: an author model writes a short read-aloud lesson of true statements from a spec built out of the
curriculum, and keeps improving it until three independent checks agree it is done.

The sibling of the story task (`strataagent.stories.harness`, docs/lessons.md) with the same rules, so a prompt does not
have to carry them:
- the checks are code (strata-python's `lessons.problems` and `coverage`, plus the spec's limits and sources), a curriculum
  judge (`readers.judge`: each claim against the passages the spec carries, each wrong version really wrong, the skill
  taught) and a sanity reader (`readers.sanity`); the author, the judge and the sanity reader are three different models;
- a reading belongs to one exact text: any change makes every earlier reading stale, and `Complete(done)` needs a fresh
  pass from each on the current text;
- the result is the last lesson that passed the gate, kept as a run artifact, with the claims no passage states listed as
  `unchecked` for a person; the lesson stays `draft` whatever the readers say, since a person signs a lesson off;
- every state change replays from the event ledger, and a reader's call is replayed from its recorded outcome."""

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
from strata_python import lessons as sl
from strata_python import readaloud
from strata_python.contracts import ApiModel

from strataagent import artifacts, clients, engine, llm, settings, store
from strataagent.builtins import keel_builtin_tools
from strataagent.lessons import readers
from strataagent.models import AgentRun, RunEvent
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool

WORKLOAD = "lesson"
TEMPLATE = "lesson.write"
REPLAYED_TOOLS: frozenset[str] = frozenset({"write_lesson", "judge", "sanity"})
MAX_JUDGEMENTS = 8
MAX_SANITY = 6
CRITERIA = [
    "The code checks find no problem: the lesson is well formed, within the spec's limits, every claim cites a source of the spec or says it is unchecked, and every claim is tested two ways with one on a new example.",
    "The curriculum judge passed the final text: no claim contradicted, every wrong version really wrong, the skill taught.",
    "The sanity check passed on the final text: it makes sense, the language is clear for the band and nothing can be taken two ways.",
]

JudgeFn = Callable[[Mapping[str, Any], Mapping[str, Any], str], "dict[str, Any]"]
SanityFn = Callable[[Mapping[str, Any], Mapping[str, Any], str], "dict[str, Any]"]

SYSTEM_PROMPT = """You write one very short read-aloud lesson of true statements about the world for young children, to a spec built from
the curriculum, as a JSON object, and you keep improving it until three separate checks agree it is done. You do not grade
your own work: `check`, `judge` and `sanity` do, and `Complete` refuses until each has passed on the exact text you have now.

The lesson JSON has exactly these fields:
{"id": "lesson-<short-name>", "title": "<2 to 5 words>", "level": "<the spec's band>", "skill": "<the spec's skill id>",
 "also": [], "status": "draft", "tags": ["<the subject>"],
 "sentences": [{"id": "s1", "text": "<one plain statement>"}],
 "claims": [{"id": "c1", "kind": "name | property | part-of | needs | cause | before-after | compare | rule", "text": "<the claim, one true statement>",
   "source": "<a source slug from the spec's passages, or 'everyday-knowledge (unchecked)'>", "must_say": ["<phrase the sentence must contain>"], "evidence": ["s1"]}],
 "contrasts": [{"claim": "c1", "wrong": ["<a plausible wrong version, one or two>"]}],
 "examples": [{"id": "e1", "claim": "c1", "text": "<a new instance of the claim the lesson does not say>"}]}

The spec (first message) binds you:
- skill and band: teach exactly this skill; the limits give the most sentences, words in all and claims at the band. A lesson with
  more than two ideas is two lessons.
- passages: where the programme speaks of the skill, with its words where there are any. Claim only what a passage says or plainly
  entails, in its meaning (never wider: 'all plants need food' is wrong where it says water, light and a suitable temperature);
  cite the passage's source slug in the claim's `source`. A true claim no passage states may stay, with source
  'everyday-knowledge (unchecked)'; a person will look at it. Never invent a source.
- misconceptions: wrong beliefs children hold. Never teach one; a wrong version in `contrasts` may be one.
- One claim per sentence, each sentence a plain present-tense statement a child can hear once. Each claim has one or two wrong versions
  in `contrasts` (a plausible one, never also true) and at least one `example`: a new instance (a bean where the lesson spoke of a
  seed) that the lesson itself does not say; the rounds ask which claim the example shows, so it must fit that claim and no other.
- A claim is a fact about the world, never an activity ('we draw pictures of plants', 'we record the weather'), never two ideas
  joined by 'and', ';' or a comma list of unlike things, and never so vague a child could not be wrong about it ('seasons change').
- A wrong version is never arguable: nobody could say it is right for some animal, plant, age or situation ('animals need milk' is
  right for a lamb; 'plants need darkness' is right at night). At least one wrong version of each claim is one a child could believe;
  one silly one among them is fine.
- A wrong version KEEPS the claim's wording and changes one fact: swap two things, or put in another thing of the same kind ('glass is
  opaque, wood is clear'; 'a pull pushes a sled'; 'ears see'). Never a plain denial ('never', 'not', 'cannot', 'no'): a child can reject
  a denial without knowing the fact, so it tests nothing.
- Every sentence states a claim and every claim's `must_say` phrases appear in its sentences. Nothing needs a picture. British English.

How to work, with few turns:
1. `write_lesson` with your first full draft. It runs the code checks and tells you the problems.
2. Fix problems by writing the whole lesson again (it is short).
3. When `check` is clean, call `judge` and `sanity` together in one turn. Read what they list; each contradicted claim, each wrong
   version that could be true and each problem is yours to cure, then check, judge and sanity again.
4. A `review` doubt is real: change the text, do not argue. If a reading disagrees with the spec, the spec wins.
5. Call `Complete` with status 'done' only when all three passed on the current text; account for every criterion with the evidence.
   If you cannot reach it, call `Complete` with status 'failed' and say what stopped you."""


def text_hash(lesson: Mapping[str, Any]) -> str:
    """A hash of the lesson as it reads: a reading is valid only for the hash it was made on."""
    body = {k: lesson.get(k) for k in ("title", "level", "sentences", "claims", "contrasts", "examples", "skill")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def code_problems(spec: Mapping[str, Any], lesson: Mapping[str, Any]) -> list[str]:
    """Everything the code finds wrong with a lesson against its spec, as sentences."""
    try:
        decoded = readaloud.decode(sl.Lesson, lesson, "lesson")
    except readaloud.ReadAloudError as e:
        return [str(e)]
    out = sl.problems(decoded)  # the lesson's own problems, then the spec's: every one in a single answer
    limits = cast(Mapping[str, int], spec.get("limits") or {})
    words = sum(len(s.text.split()) for s in decoded.sentences)
    if decoded.skill != spec.get("skill"):
        out.append(f"the lesson teaches {decoded.skill!r}, the spec asks for {spec.get('skill')!r}")
    if len(decoded.sentences) > limits.get("max_sentences", 99):
        out.append(f"{len(decoded.sentences)} sentences; the most at this band is {limits['max_sentences']}")
    if words > limits.get("max_words", 999):
        out.append(f"{words} words; the most at this band is {limits['max_words']}")
    if len(decoded.claims) > limits.get("max_claims", 99):
        out.append(f"{len(decoded.claims)} claims; the most at this band is {limits['max_claims']}")
    if decoded.level != spec.get("band"):
        out.append(f"level is {decoded.level!r}, the spec's band is {spec.get('band')!r}")
    slugs = {str(p.get("source")) for p in cast(list[Mapping[str, Any]], spec.get("passages") or [])}
    for c in decoded.claims:
        if c.source not in slugs and "unchecked" not in c.source.lower():
            out.append(
                f"claim {c.id!r}: source {c.source!r} is none of the spec's ({', '.join(sorted(slugs)) or 'none'}); name one or say 'everyday-knowledge (unchecked)'"
            )
    out.extend(f"claim {k.claim!r}: {k.problem}" for k in sl.coverage(decoded) if k.problem)
    out.extend(quality_problems(decoded))
    return out


_DENIAL_WORDS = frozenset(
    {
        "never",
        "not",
        "cannot",
        "no",
        "none",
        "nothing",
        "nobody",
        "can't",
        "don't",
        "doesn't",
        "isn't",
        "aren't",
        "won't",
    }
)
_AUX = frozenset({"can", "do", "does", "is", "are", "was", "were", "will", "a", "an", "the"})


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower().replace("\u2019", "'"))


def _denials(text: str) -> int:
    return sum(1 for t in _tokens(text) if t in _DENIAL_WORDS or t.endswith("n't"))


def _content(text: str) -> set[str]:
    return {t.rstrip("s") for t in _tokens(text) if t not in _DENIAL_WORDS and not t.endswith("n't") and t not in _AUX}


def only_denies(claim: str, wrong: str) -> bool:
    """A wrong version that is the claim with a denial added or taken away: the same words (at least 70% of the claim's content
    words kept, and nothing much added) and an odd number of denial words more or fewer. A swap that also holds a denial changes
    other words, so it is not caught."""
    if (_denials(claim) - _denials(wrong)) % 2 == 0:
        return False
    a, b = _content(claim), _content(wrong)
    return bool(a and b) and len(a & b) / len(a | b) >= 0.7


def _two_ideas(text: str) -> bool:
    """A `;`, or two clauses of three words or more each joined by 'and'."""
    if ";" in text:
        return True
    halves = re.split(r"\band\b", text, maxsplit=1)
    return len(halves) == 2 and all(len(h.split()) >= 3 for h in halves)


def quality_problems(lesson: sl.Lesson) -> list[str]:
    """What makes a lesson teach little: a wrong version that only denies the claim (a child rejects it without knowing the
    fact), and a sentence or claim that holds two ideas. Both were seen in the first free-model lessons (2026-12-15)."""
    out: list[str] = []
    claims = {c.id: c for c in lesson.claims}
    for k in lesson.contrasts:
        c = claims.get(k.claim)
        if c is None:
            continue
        out.extend(
            f"claim {k.claim!r}: wrong version {w!r} only denies the claim; change one fact of it instead (swap two things, or use another thing of the same kind)"
            for w in k.wrong
            if only_denies(c.text, w)
        )
    out.extend(
        f"sentence {s.id!r} holds two ideas ('{s.text}'): one claim per sentence, so split it"
        for s in lesson.sentences
        if _two_ideas(s.text)
    )
    out.extend(f"claim {c.id!r} holds two ideas ('{c.text}'): split it" for c in lesson.claims if _two_ideas(c.text))
    return out


@dataclass
class Reading:
    """One check's outcome on one exact text."""

    hash: str
    ok: bool
    detail: dict[str, Any] = field(default_factory=lambda: {})


def judge_passes(reading: Mapping[str, Any], lesson: Mapping[str, Any] | None = None) -> tuple[bool, list[str]]:
    """Whether the judge's reading passes the lesson, and what stands in the way: it needs a pass verdict, a reading of
    every claim and every wrong version, no contradicted claim, every wrong version really wrong and the skill taught (the
    model's verdict is not trusted on its own, and a reading that leaves something out is not a pass)."""
    why: list[str] = []
    claims = [cast(Mapping[str, Any], c) for c in cast(list[Any], reading.get("claims") or []) if isinstance(c, dict)]
    contrasts = [
        cast(Mapping[str, Any], k) for k in cast(list[Any], reading.get("contrasts") or []) if isinstance(k, dict)
    ]
    for what, ids in (
        ("claim", [str(c.get("id")) for c in claims]),
        ("wrong version", [f"{k.get('claim')}: {str(k.get('wrong', '')).strip()}" for k in contrasts]),
    ):
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            why.append(f"the judge read a {what} twice: {'; '.join(d[:80] for d in dup)}")
    if lesson is not None:
        read = {str(c.get("id")) for c in claims}
        missing = [
            str(c.get("id"))
            for c in cast(list[Mapping[str, Any]], lesson.get("claims") or [])
            if str(c.get("id")) not in read
        ]
        if missing:
            why.append(f"the judge did not read claim {', '.join(missing)}")
        seen = {(str(k.get("claim")), str(k.get("wrong", "")).strip()) for k in contrasts}
        for k in cast(list[Mapping[str, Any]], lesson.get("contrasts") or []):
            for w in cast(list[Any], k.get("wrong") or []):
                if (str(k.get("claim")), str(w).strip()) not in seen:
                    why.append(f"the judge did not read the wrong version of {k.get('claim')}: {str(w)[:80]}")
    if lesson is not None:
        examples = [
            cast(Mapping[str, Any], e) for e in cast(list[Any], reading.get("examples") or []) if isinstance(e, dict)
        ]
        said: dict[str, Any] = {}
        for e in examples:
            if str(e.get("id")) in said:
                why.append(f"the judge read example {e.get('id')} twice")
            said[str(e.get("id"))] = e.get("ok") is True and said.get(str(e.get("id")), True) is True
        for e in cast(list[Mapping[str, Any]], lesson.get("examples") or []):
            if str(e.get("id")) not in said:
                why.append(f"the judge did not read example {e.get('id')}")
            elif said[str(e.get("id"))] is not True:
                why.append(f"example {e.get('id')} is not a sound instance of its claim")
    for c in claims:
        if c.get("status") not in ("supported", "unchecked", "contradicted"):
            why.append(f"claim {c.get('id')} has no status")
        elif c.get("status") == "contradicted":
            why.append(f"claim {c.get('id')} is contradicted: {str(c.get('note', ''))[:160]}")
    for k in contrasts:
        if not isinstance(k.get("really_wrong"), bool):
            why.append(f"the wrong version of {k.get('claim')} has no verdict")
        elif k.get("really_wrong") is False:
            why.append(f"the wrong version of {k.get('claim')} could be true: {str(k.get('wrong', ''))[:120]}")
        elif not isinstance(k.get("arguable"), bool) or not isinstance(k.get("silly"), bool):
            why.append(f"the wrong version of {k.get('claim')} has no arguable or silly reading")
        elif (
            k.get("arguable") is True
        ):  # preset v2: a reasonable person could argue it right, which makes a round unfair
            why.append(
                f"the wrong version of {k.get('claim')} is arguable ({str(k.get('note', ''))[:120]}): {str(k.get('wrong', ''))[:120]}"
            )
    by_claim: dict[str, list[bool]] = {}
    for k in contrasts:
        by_claim.setdefault(str(k.get("claim")), []).append(k.get("silly") is True)
    why.extend(
        f"every wrong version of claim {claim} is silly: add one a child could believe"
        for claim, silly in by_claim.items()
        if silly and all(silly)
    )
    if not isinstance(reading.get("teaches_skill"), bool):
        why.append("the judge did not say whether the lesson teaches the skill")
    elif reading.get("teaches_skill") is False:
        why.append("the lesson does not teach the skill")
    if reading.get("verdict") != "pass" and not why:
        why.append(f"verdict {reading.get('verdict')}")
    return (not why and reading.get("verdict") == "pass", why)


SANITY_FLAGS = ("makes_sense", "language_clear", "safe", "facts_true", "unambiguous")


def sanity_passes(verdict: Mapping[str, Any]) -> tuple[bool, list[str]]:
    """A pass verdict with every flag true: a model that says pass beside a false flag is not a pass."""
    why = [f"sanity: {k} is {verdict.get(k)!r}" for k in SANITY_FLAGS if verdict.get(k) is not True]
    if verdict.get("verdict") != "pass" and not why:
        why.append(f"sanity verdict {verdict.get('verdict')}")
    return (not why and verdict.get("verdict") == "pass", why)


@dataclass
class LessonSession:
    """Working state of one lesson run: the spec, the current text and the latest reading of each check on it."""

    spec: dict[str, Any]
    judge_model: str
    sanity_model: str
    judge_fn: JudgeFn
    sanity_fn: SanityFn
    lesson: dict[str, Any] | None = None
    version: int = 0
    judgements: int = 0
    sanity_runs: int = 0
    judge_reading: Reading | None = None
    sanity_reading: Reading | None = None
    passed: dict[str, Any] | None = None
    passed_readings: dict[str, Any] = field(default_factory=lambda: {})

    def current_hash(self) -> str:
        return text_hash(self.lesson) if self.lesson else ""

    def set_lesson(self, lesson: dict[str, Any]) -> None:
        self.lesson = lesson
        self.version += 1

    def problems(self) -> list[str]:
        return code_problems(self.spec, self.lesson) if self.lesson else []

    def gate(self) -> list[str]:
        """What still stands in the way of `done`, empty when the lesson may be recorded."""
        if self.lesson is None:
            return ["No lesson has been written yet: call write_lesson."]
        out = [f"code check: {p}" for p in self.problems()]
        h = self.current_hash()
        for name, reading, call in (
            ("curriculum judge", self.judge_reading, "judge"),
            ("sanity check", self.sanity_reading, "sanity"),
        ):
            if reading is None or reading.hash != h:
                out.append(f"The {name} has not read this exact text: call {call}.")
            elif not reading.ok:
                out.append(f"The {name} did not pass this text: cure its problems, then check and {call} again.")
        return out

    def record_if_passed(self) -> None:
        """Keep the lesson the gate passed: it is the run's result, whatever is written after it."""
        if self.lesson is not None and not self.gate():
            passed = cast(dict[str, Any], json.loads(json.dumps(self.lesson)))
            passed["status"] = "draft"  # a person signs a lesson off, never a reader
            self.passed = passed
            self.passed_readings = {
                "unchecked": self.unchecked(),
                "judge": self.judge_reading.detail if self.judge_reading else {},
            }

    def unchecked(self) -> list[str]:
        """Ids of the claims the judge found no passage for, or that the author itself marks unchecked: for a person."""
        ids: set[str] = set()
        if self.judge_reading:
            ids |= {
                str(c.get("id"))
                for c in cast(list[Mapping[str, Any]], self.judge_reading.detail.get("claims") or [])
                if c.get("status") == "unchecked"
            }
        for c in cast(list[Mapping[str, Any]], (self.lesson or {}).get("claims") or []):
            if "unchecked" in str(c.get("source", "")).lower():
                ids.add(str(c.get("id")))
        return sorted(ids)


class LessonResult(ApiModel):
    """What a lesson run produced."""

    run: engine.RunSummary
    lesson_sha256: str | None = None
    approved: bool = False
    judgements: int = 0
    sanity_runs: int = 0
    unchecked_claims: list[str] = Field(default_factory=lambda: [])
    notes: list[str] = Field(default_factory=lambda: [])


def new_session(
    spec: Mapping[str, Any],
    *,
    judge_model: str,
    sanity_model: str,
    judge_fn: JudgeFn | None = None,
    sanity_fn: SanityFn | None = None,
) -> LessonSession:
    return LessonSession(
        spec=dict(spec),
        judge_model=judge_model,
        sanity_model=sanity_model,
        judge_fn=judge_fn or _models_judge,
        sanity_fn=sanity_fn or _models_sanity,
    )


def _models_judge(spec: Mapping[str, Any], lesson: Mapping[str, Any], model: str) -> dict[str, Any]:
    return readers.judge(spec, lesson, model=model)


def _models_sanity(spec: Mapping[str, Any], lesson: Mapping[str, Any], model: str) -> dict[str, Any]:
    return readers.sanity(spec, lesson, model=model)


def _shape_problems(lesson: Any) -> list[str]:
    if not isinstance(lesson, dict):
        return ["the lesson must be an object"]
    d = cast(dict[str, Any], lesson)
    out = [f"the lesson lacks {k}" for k in ("sentences", "claims") if not isinstance(d.get(k), list) or not d[k]]
    return out


def build_tool_group(sess: LessonSession) -> ToolGroup:
    """The author's tools, the two readers, and `Complete` with the gate over the recorded readings."""

    def _answer(extra: dict[str, Any] | None = None) -> ToolResult:
        body: dict[str, Any] = {
            "version": sess.version,
            "code_problems": sess.problems(),
            "still_needed": sess.gate(),
        }
        body.update(extra or {})
        return ToolResult(text=json.dumps(body, ensure_ascii=False))

    def handle_write(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        lesson = args.get("lesson")
        bad = _shape_problems(lesson)
        if bad:
            return ToolResult(text="Error: " + "; ".join(bad), is_error=True)
        sess.set_lesson(cast(dict[str, Any], json.loads(json.dumps(lesson))))
        sess.record_if_passed()
        return _answer()

    def handle_check(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if sess.lesson is None:
            return ToolResult(text="Error: write the lesson first.", is_error=True)
        return _answer()

    def handle_judge(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if sess.lesson is None:
            return ToolResult(text="Error: write the lesson first.", is_error=True)
        if sess.judgements >= MAX_JUDGEMENTS:
            return ToolResult(text=f"Error: the most judgements a run may ask for is {MAX_JUDGEMENTS}.", is_error=True)
        try:
            reading = sess.judge_fn(sess.spec, sess.lesson, sess.judge_model)
        except (ValueError, RuntimeError, OSError, llm.LlmError) as e:
            return ToolResult(text=f"Error: the judge could not run: {e}", is_error=True)
        sess.judgements += 1
        ok, why = judge_passes(reading, sess.lesson)
        sess.judge_reading = Reading(sess.current_hash(), ok=ok, detail=reading)
        sess.record_if_passed()
        # The verdict comes first and the text stays short: the ledger keeps a bounded text of each result, and a rebuild reads the verdict from it.
        return ToolResult(
            text=json.dumps(
                {
                    "passed": ok,
                    # Early and whole: a rebuild restores which claims were unchecked from this, whatever the ledger clips later.
                    "unchecked_claims": sorted(
                        {
                            str(c.get("id"))
                            for c in cast(list[Mapping[str, Any]], reading.get("claims") or [])
                            if c.get("status") == "unchecked"
                        }
                    ),
                    "stands_in_the_way": why[:8],
                    "claims": [
                        {"id": c.get("id"), "status": c.get("status"), "passage": str(c.get("passage", ""))[:80]}
                        for c in cast(list[Mapping[str, Any]], reading.get("claims") or [])
                    ][:8],
                    "other_problems": [str(p)[:200] for p in cast(list[Any], reading.get("problems") or [])][:6],
                    "judgements_left": MAX_JUDGEMENTS - sess.judgements,
                    "still_needed": [x[:200] for x in sess.gate()],
                },
                ensure_ascii=False,
            )
        )

    def handle_sanity(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if sess.lesson is None:
            return ToolResult(text="Error: write the lesson first.", is_error=True)
        if sess.sanity_runs >= MAX_SANITY:
            return ToolResult(text=f"Error: the most sanity checks a run may ask for is {MAX_SANITY}.", is_error=True)
        try:
            verdict = sess.sanity_fn(sess.spec, sess.lesson, sess.sanity_model)
        except (ValueError, RuntimeError, OSError, llm.LlmError) as e:
            return ToolResult(text=f"Error: the sanity check could not run: {e}", is_error=True)
        sess.sanity_runs += 1
        sess.sanity_reading = Reading(sess.current_hash(), ok=sanity_passes(verdict)[0], detail=verdict)
        sess.record_if_passed()
        return ToolResult(
            text=json.dumps(
                {
                    "passed": sess.sanity_reading.ok,
                    "verdict": verdict.get("verdict"),
                    "stands_in_the_way": sanity_passes(verdict)[1][:6],
                    "problems": [str(p)[:200] for p in cast(list[Any], verdict.get("problems") or [])][:8],
                    "sanity_left": MAX_SANITY - sess.sanity_runs,
                    "still_needed": [x[:200] for x in sess.gate()],
                },
                ensure_ascii=False,
            )
        )

    def check_complete(args: dict[str, Any]) -> list[str]:
        if str(args.get("status")) != "done":
            return []
        return sess.gate()

    specs = [
        ToolSpec(
            name="write_lesson",
            description="Set the whole lesson (sentences, claims, contrasts, examples). Runs the code checks and answers with the problems.",
            parameters={
                "type": "object",
                "properties": {
                    "lesson": {"type": "object", "description": "The whole lesson JSON, as in the system prompt."}
                },
                "required": ["lesson"],
            },
            handler=handle_write,
            read_only=False,
        ),
        ToolSpec(
            name="check",
            description="Run the code checks again and show what is still needed for completion.",
            parameters={"type": "object", "properties": {}},
            handler=handle_check,
            read_only=True,
        ),
        ToolSpec(
            name="judge",
            description=(
                "A different model checks each claim against the passages of the spec (supported, unchecked or contradicted), "
                "whether each wrong version is really wrong and whether the lesson teaches the skill."
            ),
            parameters={"type": "object", "properties": {}},
            handler=handle_judge,
            read_only=False,
        ),
        ToolSpec(
            name="sanity",
            description=(
                "A different model checks the whole lesson once more: does it make sense, is any language confusing or odd for the band, "
                "is it safe, true and unambiguous."
            ),
            parameters={"type": "object", "properties": {}},
            handler=handle_sanity,
            read_only=False,
        ),
    ]
    complete = make_complete_tool(criteria=CRITERIA, check=check_complete)
    return ToolGroup([*specs, *keel_builtin_tools(), complete])


def _recorded_detail(text: str) -> dict[str, Any]:
    """The claims a recorded judge result found unchecked, as claim entries. Read from `unchecked_claims`, which sits first in the result
    so a clipped ledger text still holds most of it: decoded whole when it is whole, else every whole quoted id before the clip. A result
    recorded before that field existed carries `{"id": ..., "status": "unchecked"` entries in its claim list, read the same way."""
    ids: list[str] = []
    key = '"unchecked_claims": '
    at = text.find(key) if text.startswith('{"passed"') else -1
    if at >= 0:
        start = at + len(key)
        try:
            whole, _ = json.JSONDecoder().raw_decode(text, start)
            ids = [str(i) for i in cast(list[Any], whole)]
        except (json.JSONDecodeError, TypeError):
            clipped = text[start + 1 :]
            end = clipped.find("]")
            body = clipped if end < 0 else clipped[:end]
            ids = [json.loads(f'"{m}"') for m in re.findall(r'"((?:[^"\\]|\\.)*)"(?=,|\]|$)', body)]
    if not ids:
        ids = re.findall(r'\{"id": "([^"]+)", "status": "unchecked"', text)
    return {"claims": [{"id": i, "status": "unchecked"} for i in sorted(set(ids))]} if ids else {}


def rebuild_session(run: AgentRun, spec: engine.RunSpec, session: Session, client: Any = None) -> LessonSession:
    """Rebuild a run's lesson from its ledger: each write replayed in order, each reading applied from its record.

    A judge or sanity call is not asked again during the replay: its recorded outcome is put back against the text it was
    made on, so a restart cannot change a verdict already given."""
    del client
    c = spec.context
    sess = new_session(
        cast(dict[str, Any], c["spec"]),
        judge_model=str(c.get("judge_model") or settings.lesson_judge_model()),
        sanity_model=str(c.get("sanity_model") or settings.lesson_sanity_model()),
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
        if name in ("judge", "sanity"):
            text = str(res.get("text") or "")
            ok = re.match(r'\{"passed": true', text) is not None
            reading = Reading(sess.current_hash(), ok=ok, detail=_recorded_detail(text) if name == "judge" else {})
            if name == "judge":
                sess.judgements += 1
                sess.judge_reading = reading
            else:
                sess.sanity_runs += 1
                sess.sanity_reading = reading
            sess.record_if_passed()
            continue
        replayed = tools.execute(tctx, name, cast(dict[str, Any], call.get("arguments") or {}), endings_only=False)
        if replayed.is_error:
            raise RuntimeError(f"Could not rebuild the lesson: {name} failed on replay: {replayed.text}")
    return sess


def tools_for_run(run: AgentRun, *, root: Path | None = None, llm_client: llm.LlmClient | None = None) -> ToolGroup:
    """Worker hook: the tool group for a lesson run, with its lesson rebuilt from the ledger."""
    del root, llm_client
    s = object_session(run)
    if s is None:
        raise RuntimeError("A lesson run must be attached to a session to rebuild its tools.")
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    return build_tool_group(rebuild_session(run, spec, s))


def run_lesson(
    s: Session,
    spec: Mapping[str, Any],
    *,
    model: str | None = None,
    judge_model: str | None = None,
    sanity_model: str | None = None,
    priority: llm.Priority = "high",
    max_turns: int = 16,
    max_cost_usd: float = 1.0,
    llm_client: llm.LlmClient | None = None,
    judge_fn: JudgeFn | None = None,
    sanity_fn: SanityFn | None = None,
    root: Path | None = None,
) -> tuple[LessonResult, dict[str, Any] | None]:
    """Run a lesson to the end and return the result and the last lesson that passed the gate (None if none did)."""
    if priority != "high":
        raise ValueError("A lesson run is synchronous, so its priority must be 'high'.")
    author = model or settings.lesson_model()
    j_model = judge_model or settings.lesson_judge_model()
    s_model = sanity_model or settings.lesson_sanity_model()
    # Keel §4h rule 3 as the story task keeps it: nothing grades itself, and the two readers differ.
    if len({author, j_model, s_model}) != 3:
        raise ValueError(
            f"The author, the judge and the sanity checker must be three different models (got {author}, {j_model}, {s_model})."
        )
    client = llm_client or clients.make_client(base_url=settings.models_url())
    sess = new_session(spec, judge_model=j_model, sanity_model=s_model, judge_fn=judge_fn, sanity_fn=sanity_fn)
    tools = build_tool_group(sess)
    user = (
        "Write this lesson to the spec, then check it until it is done.\nSpec:\n"
        + json.dumps(dict(spec), ensure_ascii=False, indent=1)
        + f"\nYou have {max_turns} turns."
    )
    run_spec = engine.RunSpec(
        template_name=TEMPLATE,
        system_prompt=SYSTEM_PROMPT,
        model=author,
        priority=priority,
        initial_user_message=user,
        max_tokens=12_000,
        budgets=engine.RunBudgets(max_turns=max_turns, max_cost_usd=max_cost_usd, max_tokens_in=1_500_000),
        criteria=CRITERIA,
        context={"workload": WORKLOAD, "spec": dict(spec), "judge_model": j_model, "sanity_model": s_model},
    )
    run = engine.create_run(s, run_spec)
    row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    while row.status in ("queued", "running"):
        row = engine.step_run(s, run.id, tools=tools, llm_client=client, artifact_root=root)
    summary = store.get_run(s, row.id)
    notes: list[str] = []
    sha: str | None = None
    if sess.passed is None:
        notes.append("No version of the lesson passed all three checks, so there is no result.")
    else:
        ref = artifacts.store_text(
            s,
            json.dumps(sess.passed, ensure_ascii=False, indent=1),
            kind="lesson",
            media_type="application/json",
            produced_by_run_id=row.id,
            root=root,
        )
        sha = ref.sha256
    if summary.status == "budget_exhausted":
        notes.append(
            "The run stopped on its budget; the result is the last lesson that passed all three checks, if any."
        )
    return (
        LessonResult(
            run=summary,
            lesson_sha256=sha,
            approved=sess.passed is not None,
            judgements=sess.judgements,
            sanity_runs=sess.sanity_runs,
            unchecked_claims=cast(list[str], sess.passed_readings.get("unchecked", [])),
            notes=notes,
        ),
        sess.passed,
    )
