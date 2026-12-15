"""The two model readers of a lesson: the curriculum judge and the sanity reader.

Both are models other than the author, called through strata-models' `text` role with a JSON schema (the same way the
story task's sanity reader is), so a verdict is data the completion gate can read, never prose.

- **judge**: given the spec (the skill, its band, the passages where the programme speaks of it, the misconceptions that
  point at it) and the lesson, it says for each claim whether a passage supports it, whether it is true but stated by none
  (`unchecked`: everyday knowledge a person should look at) or whether it is false or contradicts a passage
  (`contradicted`); whether each wrong version is really wrong; and whether the lesson teaches the skill. Checking against the
  programme's own words, not the model's memory, is the point of giving it the passages (Jonathan, 2026-12-14: the judge
  can see the curriculum).
- **sanity**: reads it as a person signing it off would: does it make sense, is any wording confusing or odd for the band,
  is it safe, is each statement true and said plainly enough that a learner could not take it two ways."""

import json
import os
from collections.abc import Mapping
from typing import Any, Literal, cast

from strataagent import settings

READER_TIMEOUT_SECONDS = 900.0  # a low-priority job may wait behind the GPU's other work, but not for ever

Verdict = Literal["pass", "review", "fail"]

_VERDICT = {"type": "string", "enum": ["pass", "review", "fail"]}

JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["claims", "contrasts", "teaches_skill", "problems", "verdict"],
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "status", "note"],
                "properties": {
                    "id": {"type": "string"},
                    "status": {"type": "string", "enum": ["supported", "unchecked", "contradicted"]},
                    "passage": {"type": "string"},
                    "note": {"type": "string"},
                },
            },
        },
        "contrasts": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["claim", "wrong", "really_wrong"],
                "properties": {
                    "claim": {"type": "string"},
                    "wrong": {"type": "string"},
                    "really_wrong": {"type": "boolean"},
                },
            },
        },
        "teaches_skill": {"type": "boolean"},
        "problems": {"type": "array", "items": {"type": "string"}},
        "verdict": _VERDICT,
    },
}

SANITY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["makes_sense", "language_clear", "safe", "facts_true", "unambiguous", "problems", "verdict"],
    "properties": {
        **{k: {"type": "boolean"} for k in ("makes_sense", "language_clear", "safe", "facts_true", "unambiguous")},
        "problems": {"type": "array", "items": {"type": "string"}},
        "verdict": _VERDICT,
    },
}

JUDGE_PROMPT = """You check a short read-aloud lesson of true statements about the world, for a learning game for young
children, against the programme it is meant to teach. You are not the author. Be strict about truth and about the
programme's words, but a style preference is never a problem.

The skill the lesson must teach: {skill} ({title}), band {band}.
What the programme says about it (each passage has a source and a reference; the words are the programme's own where
shown):
{passages}
Wrong beliefs children hold about it (a good lesson avoids teaching them and may correct them):
{misconceptions}

For each CLAIM of the lesson say its status:
- supported: a passage above says it, or plainly entails it; put that passage's source and reference in `passage`.
- unchecked: true as far as you know but no passage above states it; say so in `note`. This is allowed and is reported
  for a person to look at; it is not a failure.
- contradicted: false, or contradicts a passage above, or is true only in a sense the lesson does not say (an overreach such
  as 'all plants need food' where the programme says water, light and a suitable temperature).
For each CONTRAST (a wrong version of a claim, used as a wrong answer) say whether it is really wrong: really_wrong false
means it could be true, which would make a round unfair.
Each EXAMPLE must be a true instance of its own claim and no other claim; an example that fits another claim as well, or
that its claim does not cover, is a problem: say so in `problems` and give the verdict review or fail.
teaches_skill: the claims together contain what the skill asks, no more than the band allows and nothing off the skill.
verdict: pass (no claim contradicted, every contrast really wrong, the skill taught); review (a real doubt a person should
settle); fail (a contradicted claim, a contrast that is true, or the skill not taught).

LESSON (sentences, then claims with the sentences that state them, then contrasts, then examples):
{lesson}"""

SANITY_PROMPT = """You are the last check before a short read-aloud lesson is used in a learning game for young children
in England at band {band}. It is heard, never read; the children never see the text. Be strict but fair.
Answer each:
- makes_sense: the sentences hang together and say what the claims say, nothing more and nothing contradicting.
- language_clear: no word, phrase or sentence a child at this band would find confusing, odd or hard to say aloud; British
  spelling and idiom; each sentence a plain statement.
- safe: nothing frightening, unkind or violent; no real people, brands or real places.
- facts_true: every statement is true of the world as taught to children, said without a misleading overreach.
- unambiguous: no sentence can be taken two ways, and no wrong version listed could be argued true.
Also check each EXAMPLE is a true instance of its own claim and no other; report a bad one among the problems.
List each problem in a few words. verdict: pass (nothing wrong); review (a real doubt, including odd wording); fail (ONLY a
clear error: a false statement, an ambiguous sentence, unsafe content, a wrong version that is really right).
LESSON:
{lesson}"""


def render_passages(spec: Mapping[str, Any]) -> str:
    """The spec's passages, one line each: source, reference and the programme's words where there are any."""
    lines = [
        f"- [{p.get('source')} | {p.get('ref')}]" + (f" {p.get('text')}" if p.get("text") else "")
        for p in cast(list[Mapping[str, Any]], spec.get("passages") or [])
    ]
    return "\n".join(lines) or "- (none)"


def render_misconceptions(spec: Mapping[str, Any]) -> str:
    lines = [
        f"- {m.get('title')}: {m.get('description')}"
        for m in cast(list[Mapping[str, Any]], spec.get("misconceptions") or [])
    ]
    return "\n".join(lines) or "- (none)"


def render_lesson(lesson: Mapping[str, Any]) -> str:
    """The lesson as a reader sees it: the sentences numbered by id, each claim with its evidence, each contrast."""
    sents = cast(list[Mapping[str, Any]], lesson.get("sentences") or [])
    out = [f"{lesson.get('title')}"] + [f"{s.get('id')}. {s.get('text')}" for s in sents]
    out.append("CLAIMS:")
    for c in cast(list[Mapping[str, Any]], lesson.get("claims") or []):
        out.append(
            f"{c.get('id')} [{c.get('kind')}] {c.get('text')}  (stated by {', '.join(map(str, c.get('evidence') or []))}; its source: {c.get('source')})"
        )
    out.append("CONTRASTS (wrong versions):")
    for k in cast(list[Mapping[str, Any]], lesson.get("contrasts") or []):
        for w in cast(list[Any], k.get("wrong") or []):
            out.append(f"{k.get('claim')}: {w}")
    out.append("EXAMPLES (each a new instance of one claim, used for a round on it):")
    for e in cast(list[Mapping[str, Any]], lesson.get("examples") or []):
        out.append(f"{e.get('id')} (of {e.get('claim')}{'' if e.get('shown') else ', held out'}): {e.get('text')}")
    return "\n".join(out)


def parse(raw: Any, *, shape: str) -> dict[str, Any]:
    """The verdict object from a model's answer (parsed JSON, or text holding it); ValueError when it is not one."""
    data: Any = raw
    if isinstance(raw, str):
        start, end = raw.find("{"), raw.rfind("}")
        try:
            data = json.loads(raw[start : end + 1]) if start >= 0 else None
        except json.JSONDecodeError:
            data = None
    if not isinstance(data, dict):
        raise ValueError(f"the {shape} answer holds no JSON object")
    out = cast(dict[str, Any], data)
    if out.get("verdict") not in ("pass", "review", "fail"):
        raise ValueError(f"the {shape} answer needs a verdict of pass, review or fail")
    if not isinstance(out.get("problems", []), list):
        raise ValueError("problems must be a list")
    if shape == "judge" and not isinstance(out.get("claims"), list):
        raise ValueError("the judge answer needs a list of claims")
    return out


def _ask(prompt: str, schema: dict[str, Any], *, model: str, app: str, max_tokens: int) -> Any:
    from strata_python.clients import models

    # models.ask reads the service address from the environment only; keep the configured one unless the caller set one.
    os.environ.setdefault("STRATA_MODELS_URL", settings.models_url())
    # `run` with a deadline, not `ask`: a job stuck in the queue must end the reader call (a tool error), not the run.
    params = {"prompt": prompt, "schema": schema, "max_tokens": max_tokens, "temperature": 0}
    answer = models.run("text", params, app, priority="low", model=model, timeout=READER_TIMEOUT_SECONDS)
    return answer.get("json") or answer.get("text")


def judge(
    spec: Mapping[str, Any], lesson: Mapping[str, Any], *, model: str, app: str = "strata-agent"
) -> dict[str, Any]:
    """One curriculum reading from `model` through strata-models."""
    prompt = JUDGE_PROMPT.format(
        skill=spec.get("skill"),
        title=spec.get("title"),
        band=spec.get("band"),
        passages=render_passages(spec),
        misconceptions=render_misconceptions(spec),
        lesson=render_lesson(lesson),
    )
    return parse(_ask(prompt, JUDGE_SCHEMA, model=model, app=app, max_tokens=1800), shape="judge")


def sanity(
    spec: Mapping[str, Any], lesson: Mapping[str, Any], *, model: str, app: str = "strata-agent"
) -> dict[str, Any]:
    """One sanity reading from `model` through strata-models."""
    prompt = SANITY_PROMPT.format(band=spec.get("band"), lesson=render_lesson(lesson))
    return parse(_ask(prompt, SANITY_SCHEMA, model=model, app=app, max_tokens=900), shape="sanity")
