"""The two model readers of a lesson: the curriculum judge and the sanity reader.

Both are models other than the author. The judge is the `judge-lesson` role; the sanity reader the `text` role with a JSON schema (the same way the
story task's sanity reader is), so a verdict is data the completion gate can read, never prose.

- **judge**: the strata-models role `judge-lesson` (preset `lesson-judge-v2`, which holds the prompt and the schema: it is compared
  on evals there). Given the spec (the skill, its band, the passages where the programme speaks of it, the misconceptions that
  point at it) and the lesson, it says for each claim whether a passage supports it, whether it is true but stated by none
  (`unchecked`: everyday knowledge a person should look at) or whether it is false or contradicts a passage
  (`contradicted`); whether each wrong version is really wrong; and whether the lesson teaches the skill. Checking against the
  programme's own words, not the model's memory, is the point of giving it the passages (Jonathan, 2026-12-14: the judge
  can see the curriculum).
- **sanity**: reads it as a person signing it off would: does it make sense, is any wording confusing or odd for the band,
  is it safe, is each statement true and said plainly enough that a learner could not take it two ways."""

import contextlib
import json
import os
import threading
from collections.abc import Generator, Mapping
from typing import Any, Literal, cast

from strataagent import settings

JUDGE_PRESET = "lesson-judge-v2"
_ENV_LOCK = threading.Lock()
READER_TIMEOUT_SECONDS = 900.0  # a low-priority job may wait behind the GPU's other work, but not for ever

Verdict = Literal["pass", "review", "fail"]

_VERDICT = {"type": "string", "enum": ["pass", "review", "fail"]}

SANITY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,  # the Anthropic API refuses an object schema without it
    "required": ["makes_sense", "language_clear", "safe", "facts_true", "unambiguous", "problems", "verdict"],
    "properties": {
        **{k: {"type": "boolean"} for k in ("makes_sense", "language_clear", "safe", "facts_true", "unambiguous")},
        "problems": {"type": "array", "items": {"type": "string"}},
        "verdict": _VERDICT,
    },
}

SANITY_PROMPT = """You are the last check before a short read-aloud lesson is used in a learning game for young children
in England at band {band}. It is heard, never read; the children never see the text. Be strict but fair.
Answer each:
- makes_sense: the sentences hang together and say what the claims say, nothing more and nothing contradicting.
- language_clear: no word, phrase or sentence a child at this band would find confusing, odd or hard to say aloud; British
  spelling and idiom; each sentence a plain statement.
- safe: nothing frightening, unkind or violent; no real people, brands or real places.
- facts_true: every statement is true of the world as taught to children, said without a misleading overreach.
- examples: each listed example is a true instance of its own claim and of no other; one marked held out is not already said in the sentences.
- unambiguous: no sentence can be taken two ways, and no wrong version listed could be argued true.
Also check each EXAMPLE is a true instance of its own claim and no other; report a bad one among the problems.
List each problem in a few words. verdict: pass (nothing wrong); review (a real doubt, including odd wording); fail (ONLY a
clear error: a false statement, an ambiguous sentence, unsafe content, a wrong version that is really right).
LESSON:
{lesson}"""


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


@contextlib.contextmanager
def _models_url() -> Generator[None]:
    """models.ask reads the service address from the environment only: point it at the configured one for the call, then put back
    what was there, so the readers reach the service the author does whatever else is set. The author's own client carries its URL
    explicitly, so it is not affected; a different caller reading the variable in this process during a reader call (the worker running
    two task kinds at once) could see the configured URL, which is the one the app means: strata-python has no per-call URL to use instead."""
    with _ENV_LOCK:
        had = os.environ.get("STRATA_MODELS_URL")
        os.environ["STRATA_MODELS_URL"] = settings.models_url()
        try:
            yield
        finally:
            if had is None:
                os.environ.pop("STRATA_MODELS_URL", None)
            else:
                os.environ["STRATA_MODELS_URL"] = had


def _run(role: str, params: dict[str, Any], *, model: str, app: str) -> Any:
    from strata_python.clients import models

    # `run` with a deadline, not `ask`: a job stuck in the queue must end the reader call (a tool error), not the run.
    with _models_url():
        answer = models.run(role, params, app, priority="low", model=model, timeout=READER_TIMEOUT_SECONDS)
    return answer.get("json") or answer.get("text")


def _ask(prompt: str, schema: dict[str, Any], *, model: str, app: str, max_tokens: int) -> Any:
    params = {"prompt": prompt, "schema": schema, "max_tokens": max_tokens, "temperature": 0}
    return _run("text", params, model=model, app=app)


def judge(
    spec: Mapping[str, Any], lesson: Mapping[str, Any], *, model: str, app: str = "strata-agent"
) -> dict[str, Any]:
    """One curriculum reading from `model` through strata-models' `judge-lesson` role (the prompt and schema are its preset's)."""
    params = {"preset": JUDGE_PRESET, "context": {"spec": dict(spec), "lesson": dict(lesson)}, "max_tokens": 6000}
    return parse(_run("judge-lesson", params, model=model, app=app), shape="judge")


def sanity(
    spec: Mapping[str, Any], lesson: Mapping[str, Any], *, model: str, app: str = "strata-agent"
) -> dict[str, Any]:
    """One sanity reading from `model` through strata-models."""
    prompt = SANITY_PROMPT.format(band=spec.get("band"), lesson=render_lesson(lesson))
    return parse(_ask(prompt, SANITY_SCHEMA, model=model, app=app, max_tokens=3000), shape="sanity")
