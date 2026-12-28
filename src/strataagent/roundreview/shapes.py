"""Read an answer that says the right thing in the wrong shape.

A solver or reviewer writes "3" for 3, "10 - 2 = 8" for its tiles, the thing's name for its side, or only the blank of a
bond. The board could send none of those, so the marker calls them wrong and a round looks disputed when it is not. This
changes the writing only, never what was answered: the key is not read, only the shape of an example and the stimulus.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, cast

_SUM = re.compile(r"\s*\d+(\s*[-+=\u2212]\s*\d+)+\s*")
_WORDS = {"add": "+", "plus": "+", "subtract": "\u2212", "minus": "\u2212", "take": "\u2212", "-": "\u2212"}


def _with_sign(step: dict[str, Any]) -> dict[str, Any]:
    """A step whose sign is written as a story word ("eaten") gets the sign its own numbers name, if only one does."""
    op, left, result = step.get("op"), step.get("left"), step.get("result")
    if not isinstance(op, str) or op in ("+", "\u2212") or not isinstance(left, list) or not isinstance(result, int):
        return step
    numbers = cast("list[Any]", left)
    if len(numbers) < 2 or not all(isinstance(n, int) for n in numbers):
        return step
    first, rest = cast("int", numbers[0]), sum(cast("list[int]", numbers[1:]))
    signs = [sign for sign, value in (("+", first + rest), ("\u2212", first - rest)) if value == result]
    return {**step, "op": signs[0]} if len(signs) == 1 else step


def _numbers(value: Any) -> Any:
    if isinstance(value, list):
        return [_numbers(v) for v in cast("list[Any]", value)]
    if isinstance(value, str) and re.fullmatch(r"\s*-?\d+(\.\d+)?\s*", value):
        return float(value) if "." in value else int(value)
    return value


def _like(value: Any, example: Any) -> Any:
    if isinstance(example, bool):
        return value
    if isinstance(example, int) and isinstance(value, str) and re.fullmatch(r"\s*-?\d+\s*", value):
        return int(value)
    if isinstance(example, str) and isinstance(value, str):
        return _WORDS.get(value.strip().lower(), value) if example in ("+", "\u2212") else value
    if isinstance(example, list) and isinstance(value, list):
        got, want = cast("list[Any]", value), cast("list[Any]", example)
        if (
            want
            and all(isinstance(x, str) for x in want)
            and len(got) == 1
            and isinstance(got[0], str)
            and (" " in got[0] or _SUM.fullmatch(got[0]))
        ):
            text = got[0]
            tokens = re.findall(r"\d+|[^\s\d]", text) if _SUM.fullmatch(text) else text.split()
            return [_WORDS.get(t, t) for t in tokens]
        return [_like(v, want[min(i, len(want) - 1)]) for i, v in enumerate(got)] if want else got
    if isinstance(example, dict) and isinstance(value, dict):
        want_map = cast("dict[str, Any]", example)
        out = {k: _like(v, want_map.get(k)) for k, v in cast("dict[str, Any]", value).items()}
        return _with_sign(out)
    return value


def _paint_ids(stimulus: Mapping[str, Any]) -> dict[str, str]:
    mixer = stimulus.get("mixer")
    paints = cast("Mapping[str, Any]", mixer).get("paints") if isinstance(mixer, Mapping) else None
    out: dict[str, str] = {}
    for p in cast("list[Any]", paints or []):
        if isinstance(p, Mapping):
            paint = cast("Mapping[str, Any]", p)
            name = paint.get("label") or paint.get("name") or paint.get("word")
            if isinstance(name, str) and isinstance(paint.get("id"), str):
                out[name.casefold()] = cast("str", paint["id"])
    return out


def _renamed(value: Any, names: Mapping[str, str]) -> Any:
    if isinstance(value, str):
        return names.get(value.strip().casefold(), value)
    if isinstance(value, list):
        return [_renamed(v, names) for v in cast("list[Any]", value)]
    return value


def fit(response: Mapping[str, Any], example: Any, stimulus: Mapping[str, Any]) -> dict[str, Any]:
    """`response` written the way the board would send it, as far as that can be told."""
    out: dict[str, Any] = dict(response)
    if not isinstance(example, Mapping):
        return out
    shape = cast("Mapping[str, Any]", example)
    if set(shape) == {"answer", "events"} and "answer" not in out:
        out = {"answer": out, "events": []}
    if paints := _paint_ids(stimulus):  # a paint said by its name ("Blue") is that paint's id
        out = {key: _renamed(v, paints) for key, v in out.items()}
    kind = stimulus.get("kind")
    if out.get("kind") == "canvas" and isinstance(events := out.get("events"), list):  # "200" is where 200 is
        out["events"] = [
            {key: _numbers(v) if key in ("at", "points") else v for key, v in cast("dict[str, Any]", e).items()}
            if isinstance(e, dict)
            else e
            for e in cast("list[Any]", events)
        ]
    if kind == "comparison_count" and isinstance(side := out.get("side"), str) and side not in ("a", "b", "same"):
        for name, ids in zip("ab", cast("list[list[str]]", stimulus.get("ids") or []), strict=False):
            if side in ids:
                out["side"] = name
    if kind == "part_whole" and isinstance(rows := out.get("rows"), list):
        filled: list[Any] = []
        for row, asked in zip(cast("list[Any]", rows), cast("list[Any]", stimulus.get("rows") or []), strict=False):
            parts = cast("list[Any]", cast("Mapping[str, Any]", asked).get("parts") or [])
            blanks = parts.count(None)
            if isinstance(row, list) and len(cast("list[Any]", row)) == blanks < len(parts):
                given = iter(cast("list[Any]", row))
                row = [next(given) if p is None else p for p in parts]
            filled.append(row)
        # A row the board does not have is kept, so the marker still sees it.
        out["rows"] = [*filled, *cast("list[Any]", rows)[len(filled) :]]
    return cast("dict[str, Any]", _like(out, dict(shape)))
