"""Immutable deterministic choice records shared by review experiments.

This is allocation and evidence only: time, quotas and eligibility are supplied by
callers. A missing option is a miss, never an instruction to choose another arm.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from fractions import Fraction
from typing import Self

from pydantic import ConfigDict, Field, model_validator
from strata_python.contracts import ApiModel

DIM = 2**64
MAX_OPTIONS = 100


class Option(ApiModel):
    model_config = ConfigDict(frozen=True)
    name: str = Field(min_length=1)
    weight: int = Field(ge=0, le=2**31 - 1)


class Choice(ApiModel):
    model_config = ConfigDict(frozen=True)
    namespace: str = Field(min_length=1, max_length=200)
    subject: tuple[str | int, ...]
    options: tuple[Option, ...] = Field(min_length=1, max_length=MAX_OPTIONS)
    draw: int = Field(ge=0, le=DIM - 1)
    selection: str | None
    never_applied: bool = False
    invited: bool = False
    support: Fraction | None = Field(default=None, ge=0, le=1)
    binding_result: str | None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        names = [option.name for option in self.options]
        if len(set(names)) != len(names) or not all(names):
            raise ValueError("Choice options must have unique names.")
        total = sum(option.weight for option in self.options)
        if self.draw != _hash(self.namespace, self.subject):
            raise ValueError("Choice draw does not match the indexed namespace draw.")
        if self.selection is not None:
            if self.selection not in names:
                raise ValueError("Selection must be from the named options.")
            index = names.index(self.selection)
            lower = sum(option.weight for option in self.options[:index])
            upper = lower + self.options[index].weight
            if self.options[index].weight <= 0 or not lower * DIM <= self.draw * total < upper * DIM:
                raise ValueError("Selection is outside the option's exact draw interval.")
        elif not self.never_applied and total:
            raise ValueError("A named selection cannot be erased when replaying the indexed namespace draw.")
        if self.binding_result is not None and self.never_applied:
            raise ValueError("An explicit never leaves the binding result empty.")
        if self.binding_result is not None and self.binding_result != self.selection:
            raise ValueError("A binding gate cannot invent a different option.")
        if (self.invited or self.support is not None) and self.binding_result is None and self.selection is not None:
            raise ValueError("Support or invitation needs an explicit binding result.")
        return self


def _hash(namespace: str, subject: tuple[str | int, ...]) -> int:
    raw = json.dumps([namespace, list(subject)], separators=(",", ":"), ensure_ascii=False).encode()
    return int.from_bytes(hashlib.sha256(raw).digest()[:8], byteorder="big")


def select(
    namespace: str,
    subject: tuple[str | int, ...],
    options: dict[str, int],
    *,
    never: bool = False,
    invited: bool = False,
    support: Fraction | None = None,
) -> Choice:
    """Draw exactly and preserve all named options, including zero-weight ones."""
    if not namespace or not options or len(options) > MAX_OPTIONS:
        raise ValueError("One to one hundred named options are required.")
    if len(set(options)) != len(options) or any(not name for name in options):
        raise ValueError("Options must have distinct, non-empty names.")
    if any(
        isinstance(weight, bool) or type(weight) is not int or not 0 <= weight < 2**31 for weight in options.values()
    ):
        raise ValueError("Each option has a bounded non-negative integer weight.")
    roster = tuple(Option(name=name, weight=weight) for name, weight in options.items())
    draw = _hash(namespace, subject)
    total = sum(option.weight for option in roster)
    if total == 0:
        return Choice(
            namespace=namespace,
            subject=subject,
            options=roster,
            draw=draw,
            selection=None,
            binding_result=None,
            never_applied=never,
            invited=invited,
            support=support,
        )
    selected: str | None = None
    cumulative = 0
    for option in roster:
        cumulative += option.weight
        if draw * total < cumulative * DIM:
            selected = option.name if option.weight else None
            break
    bound = selected if not never else None
    return Choice(
        namespace=namespace,
        subject=subject,
        options=roster,
        draw=draw,
        selection=selected,
        never_applied=never,
        invited=invited,
        support=support,
        binding_result=bound,
    )


def probability(choice: Choice, name: str) -> Decimal:
    names = [option.name for option in choice.options]
    if name not in names:
        raise ValueError(f"Unknown choice option {name!r}.")
    total = sum(option.weight for option in choice.options)
    if total == 0:
        raise ValueError("Probability is undefined for a zero-total roster.")
    return Decimal(choice.options[names.index(name)].weight) / Decimal(total)


def decode_event(data: dict[str, object]) -> Choice:
    return Choice.model_validate(data)
