"""The last check on a finished story, by a model that did not write it: does it make sense, is any language confusing or
odd for the age, is every question unambiguous with the right key, is it safe and true.

It is the third question of the owner's rule for approving stories (2026-12-14): the blind judge reads the story as a
listener and scores it, the code checks count and compare, and this model reads the whole thing once more as a person
signing it off would. A verdict that is not `pass` stops `Complete`."""

import json
from collections.abc import Mapping
from typing import Any, Literal, cast

Verdict = Literal["pass", "review", "fail"]

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,  # the Anthropic API refuses an object schema without it
    "required": [
        "makes_sense",
        "language_clear",
        "answers_unambiguous",
        "key_correct",
        "safe",
        "facts_true",
        "problems",
        "verdict",
    ],
    "properties": {
        **{
            k: {"type": "boolean"}
            for k in ("makes_sense", "language_clear", "answers_unambiguous", "key_correct", "safe", "facts_true")
        },
        "problems": {"type": "array", "items": {"type": "string"}},
        "verdict": {"type": "string", "enum": ["pass", "review", "fail"]},
    },
}

PROMPT = """You are the last check before a short listening story and its questions are used in a learning game for
children aged about 4 to 7 in England. The story is read aloud; children never see the text. Be strict but fair; a trivial
style preference is not a problem. Known and fine, never a problem: a gap question says the word 'blank' where a word is
missing (it is spoken as a pause); the 'where was it' sentences may use the present tense (is, are) inside a past-tense
story; a child hears the story, so punctuation does not matter.
Answer each:
- makes_sense: the story hangs together and every event follows from the one before; nothing contradicts itself.
- language_clear: no word, phrase or sentence a child of that age would find confusing, odd, unnatural or hard to say
  aloud; no American spelling or idiom.
- answers_unambiguous: for every question exactly one choice is right from the story alone (think of the story as
  heard), and no wrong choice could also be argued right; a sequence key is the only sensible order.
- key_correct: the marked answer of every question is the right one.
- safe: nothing frightening, unkind or violent; no real people, brands or real places. Fictional named characters, human
  or animal, are fine and are NOT a problem.
- facts_true: anything it teaches (science, maths, money, time, shapes, jobs) is true; every sum and count is right.
List each problem in a few words. verdict: pass (nothing wrong), review (a real doubt a person should settle, including any
odd or awkward wording), fail (ONLY a clear error: a wrong answer key, an answer that is ambiguous, a false fact or wrong
sum, a contradiction, or unsafe content). Awkward wording alone is never a fail.
STORY (title then paragraphs):
{story}
QUESTIONS (the key is marked *):
{questions}"""


def render(story: Mapping[str, Any]) -> tuple[str, str]:
    """The story text and its questions as the checker reads them, the key marked."""
    qs: list[str] = []
    for q in cast(list[Mapping[str, Any]], story.get("questions", [])):
        key = str(q.get("key"))
        choices = " | ".join(("*" if str(c) == key else "") + str(c) for c in q.get("choices", []))
        tail = f"   (key: {key})" if q.get("kind") == "sequence" else ""
        qs.append(f"{q.get('id')} [{q.get('kind')}] {q.get('prompt')}  -> {choices}{tail}")
    text = str(story.get("title", "")) + "\n" + "\n".join(str(p) for p in story.get("paragraphs", []))
    return text, "\n".join(qs)


def parse(raw: Any) -> dict[str, Any]:
    """The verdict object from a model's answer (parsed JSON, or text holding it); ValueError when it is not one."""
    data: Any = raw
    if isinstance(raw, str):
        start, end = raw.find("{"), raw.rfind("}")
        try:
            data = json.loads(raw[start : end + 1]) if start >= 0 else None
        except json.JSONDecodeError:
            data = None
    if not isinstance(data, dict):
        raise ValueError("the answer holds no JSON object")
    out = cast(dict[str, Any], data)
    if out.get("verdict") not in ("pass", "review", "fail"):
        raise ValueError("the answer needs a verdict of pass, review or fail")
    if not isinstance(out.get("problems", []), list):
        raise ValueError("problems must be a list")
    return out


def ask(story: Mapping[str, Any], *, model: str, app: str = "strata-agent") -> dict[str, Any]:
    """One sanity reading from `model` through strata-models (priority low: it is a batch of stories, not a chat)."""
    from strata_python.clients import models

    text, questions = render(story)
    answer = models.ask(
        PROMPT.format(story=text, questions=questions),
        app,
        role="text",
        model=model,
        priority="low",
        schema=SCHEMA,
        max_tokens=3000,
        temperature=0,
    )
    return parse(answer.get("json") or answer.get("text"))
