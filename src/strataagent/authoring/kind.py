"""What a kind of artifact supplies to the authoring engine, and what the engine does not leave to a kind.

A kind is a definition: the brief, the artifact and how it is patched, the computed checks, the readers (judge, sanity,
anything else that reads the artifact and says pass or not) and what adopting a result means. The harness is
`session.py`, `tools.py` and `runner.py`; none of them names a kind."""

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

Verdict = dict[str, Any]
Artifact = Any
Brief = Mapping[str, Any]
JudgementMode = Literal["gate", "keep_revert"]

# A reader is asked (brief, artifact, model, approved): `approved` is the approved version in keep-revert mode (the
# pairwise judge compares the two) and None otherwise.
ReaderFn = Callable[[Brief, Artifact, str, Artifact | None], Verdict]
# What a verdict means: (passed, reasons it did not). In keep-revert mode, "passed" means the working version is kept.
PassFn = Callable[[Verdict], tuple[bool, list[str]]]


@dataclass(frozen=True)
class Reader:
    """Something outside the author that reads the artifact: a tool the author calls and the gate reads."""

    name: str  # the tool name
    description: str
    run: ReaderFn
    passes: PassFn
    model_key: str | None = None  # a key of the run's `models`; None for a reader that is code or a fixed cheap role
    max_calls: int = 6
    done: Callable[[Verdict], bool] | None = None  # keep-revert: the judge's "done" for the kept version


@dataclass(frozen=True)
class Kind:
    name: str
    system_prompt: str
    criteria: list[str]
    mode: JudgementMode = "gate"
    artifact_description: str = "The whole artifact."
    artifact_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    patch_description: str = "Exact replacements."
    patch_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    canonical: Callable[[Artifact], str] = lambda a: json.dumps(a, sort_keys=True, ensure_ascii=False)
    shape_problems: Callable[[Any], list[str]] = lambda a: [] if a else ["the artifact is empty"]
    apply_patch: Callable[[Brief, Artifact, dict[str, Any]], tuple[Artifact, list[str]]] = lambda b, a, p: (
        a,
        ["this kind has no patch"],
    )
    code_checks: Callable[[Brief, Artifact], list[tuple[str, str]]] = lambda b, a: []
    readers: tuple[Reader, ...] = ()
    score: Callable[[Brief, Artifact, Mapping[str, Verdict]], dict[str, tuple[float, str]]] | None = None
    public: Callable[[Brief], dict[str, Any]] = lambda b: {k: v for k, v in b.items() if not k.startswith("_")}
    default_models: Callable[[], dict[str, str]] = lambda: {}
    min_versions_before_giving_up: int = 0  # a blocked/failed `Complete` is refused until this many versions were tried

    def text_hash(self, artifact: Artifact) -> str:
        return hashlib.sha256(self.canonical(artifact).encode()).hexdigest()[:16]


KINDS: dict[str, Kind] = {}


def register(kind: Kind) -> Kind:
    if kind.name in KINDS and KINDS[kind.name] is not kind:
        raise ValueError(f"A kind named {kind.name} is already registered.")
    names = [r.name for r in kind.readers]
    reserved = {"write", "edit", "check", "Complete"}
    if len(set(names)) != len(names) or reserved & set(names):
        raise ValueError(f"Kind {kind.name}: reader names must be unique and not one of {sorted(reserved)}.")
    if kind.mode == "keep_revert" and len(kind.readers) != 1:
        raise ValueError(f"Kind {kind.name}: a keep-revert kind has exactly one judge.")
    KINDS[kind.name] = kind
    return kind
