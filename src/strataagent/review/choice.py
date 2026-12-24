"""Any review option can be a list of alternatives, one of which each pull request uses, chosen with equal chance: `a|b|c`.

`review_tool_reveal=run_python=brief|` is two alternatives (the second empty, meaning the option's default, here nothing staged); `review_tool_shares=History=50|History=100|`
is three. It is how options are tried on real pull requests over time instead of in evaluation runs: each pull request draws once, from a hash of the
repository, number and option, so every pass, group and follow-up review of it agrees, a re-run decides the same way, and different options draw
independently. The runs record the alternative used in their context, and the split is compared afterwards across many reviews.

A value with no `|` is one alternative: unchanged behaviour."""

import hashlib
from collections.abc import Callable, Mapping
from typing import Any, TypeVar

T = TypeVar("T")

SEP = "|"


def split(value: str) -> list[str]:
    """The alternatives of a value, each stripped; an empty alternative is allowed (the option's default)."""
    return [a.strip() for a in value.split(SEP)]


def index(n: int, data: Mapping[str, Any], key: str) -> int:
    """Which of `n` alternatives this pull request uses for option `key`: 0 when there is one."""
    if n <= 1:
        return 0
    text = f"{data.get('repo')}#{data.get('number')}:choice:{key}"
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big") % n


def fraction(data: Mapping[str, Any], key: str) -> float:
    """A number in [0, 1) fixed by the pull request and the option, for draws that are not equal (`review/context.py`)."""
    text = f"{data.get('repo')}#{data.get('number')}:choice:{key}"
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big") / 2**64


def pick[T](options: list[T], data: Mapping[str, Any], key: str) -> T:
    """The alternative this pull request uses (`options` must not be empty)."""
    return options[index(len(options), data, key)]


def canonical(value: str, one: Callable[[str], str]) -> str:
    """The setting's normal form: each alternative normalised by `one` (which raises ValueError for a bad one), joined again."""
    return SEP.join(one(a) for a in split(value))
