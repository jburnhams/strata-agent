"""The working state of one authoring run: the artifact, the latest reading of each reader on it and the gate.

Two judgement modes (agent-design §4j). `gate`: `Complete(done)` needs every reader to have passed the exact current
text. `keep_revert`: one pairwise judge decides whether the working version becomes the approved one or the approved one
is put back, and the gate holds the approved version's code checks and the judge's last "done"."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from strataagent.authoring.diagnostics import REPEATS_STALL, recount
from strataagent.authoring.kind import Artifact, Kind, Reader, ReaderFn

EARLIER_KEPT = 8  # complaints of a reader that its next reading is told of


@dataclass
class Reading:
    """One reader's outcome on one exact text."""

    hash: str
    ok: bool
    detail: dict[str, Any] = field(default_factory=lambda: {})


@dataclass
class CandidateRec:
    """A version of the artifact, kept whether or not it passed."""

    version: int
    parent_version: int | None
    artifact: Artifact
    hash: str
    patch: dict[str, Any] | None
    produced_by: str
    readings: dict[str, Reading] = field(default_factory=lambda: {})
    problems: int = 0
    passed: bool = False


def _copy(x: Any) -> Any:
    return json.loads(json.dumps(x))


def _any_dict() -> dict[str, Any]:
    return {}


def _str_list() -> list[str]:
    return []


def _str_set() -> set[str]:
    return set()


@dataclass
class Session:
    kind: Kind
    brief: dict[str, Any]
    models: dict[str, str]
    reader_fns: dict[str, ReaderFn] = field(default_factory=lambda: {})  # test doubles, by reader name
    sources: dict[str, str] = field(default_factory=lambda: {})  # the kind's source texts by name, for the readers
    artifact: Artifact | None = None
    version: int = 0
    calls: dict[str, int] = field(default_factory=lambda: {})
    readings: dict[str, Reading] = field(default_factory=lambda: {})
    candidates: list[CandidateRec] = field(default_factory=lambda: [])
    passed: Artifact | None = None
    passed_version: int | None = None
    approved: Artifact | None = None
    approved_version: int | None = None
    approved_done: bool = False
    report_problem: bool = (
        False  # ReportProblem is offered (a share of runs, drawn for the run, recorded in its context)
    )
    code_mode: str = "off"  # `python`: the author is given `run_python` (drawn for the run, recorded in its context)
    state: dict[str, Any] = field(default_factory=lambda: {})  # a kind's own working state for its extra tools
    code: Any = None  # the sandbox's CodeSession, opened with the tools
    client: Any = None  # the run's model client, for a reader that needs the run (`Reader.wants_context`)
    selected_groups: list[str] = field(
        default_factory=_str_list
    )  # kind-selected group names, frozen in the run context
    replay_tools: set[str] = field(default_factory=_str_set)  # extra mutating tools explicitly declared deterministic
    recorded_tools: dict[str, Any] = field(default_factory=_any_dict)  # model tools restored from their stored results
    last_findings: dict[str, str] = field(default_factory=_any_dict)  # last complaint of a progress-tracking reader
    complaint_counts: dict[str, list[tuple[str, int]]] = field(
        default_factory=_any_dict
    )  # every live complaint, its repeats
    finding_repeats: dict[str, int] = field(default_factory=_any_dict)  # 0 first time, 1 a repeat, >=2 may stop stalled

    asked: dict[str, list[str]] = field(default_factory=_any_dict)  # everything each reader has asked for, oldest first
    broken: dict[str, int] = field(default_factory=_any_dict)  # failures in a row of a reader that could not run

    def reader(self, name: str) -> Reader:
        return next(r for r in self.kind.readers if r.name == name)

    def current_hash(self) -> str:
        return self.kind.text_hash(self.artifact) if self.artifact is not None else ""

    def problems(self, artifact: Artifact | None = None) -> list[tuple[str, str]]:
        a = self.artifact if artifact is None else artifact
        return self.kind.code_checks(self.brief, a) if a is not None else []

    def _record(self, artifact: Artifact, patch: dict[str, Any] | None, produced_by: str) -> None:
        parent = self.version or None
        self.artifact = artifact
        self.version += 1
        self.readings = {}
        self.candidates.append(
            CandidateRec(
                self.version,
                parent,
                _copy(artifact),
                self.kind.text_hash(artifact),
                patch,
                produced_by,
                problems=len(self.problems()),
            )
        )

    def observe_complaints(self, name: str, complaints: list[str] | None) -> int:
        """Track each of a reader's complaints from reading to reading, without using it to loosen the completion gate. Answers with the longest
        run of repeats, whose complaint becomes the reader's `last_findings`. None (the reading did not finish) leaves what was counted as it is."""
        if complaints is None:
            return 0
        history = self.asked.setdefault(name, [])
        history.extend(c for c in complaints if c not in history)
        del history[:-EARLIER_KEPT]
        counted = recount(self.complaint_counts.get(name, []), complaints)
        worst, repeats = max(counted, key=lambda c: c[1], default=("", 0))
        self.complaint_counts[name] = counted
        self.last_findings[name], self.finding_repeats[name] = worst, repeats
        return repeats

    def stalled_finding(self) -> str:
        """The complaint a blocked run was allowed to stop on, if any; never itself a pass."""
        name, repeats = next(
            ((name, repeats) for name, repeats in self.finding_repeats.items() if repeats >= REPEATS_STALL),
            ("", 0),
        )
        return self.last_findings.get(name, "") if repeats else ""

    def set_artifact(
        self, artifact: Artifact, patch: dict[str, Any] | None = None, *, produced_by: str | None = None
    ) -> None:
        """One atomic revision, preserving its operation and parent. Kinds' mutating tools must use this seam."""
        if self.artifact is not None and self.kind.text_hash(artifact) == self.current_hash():
            return  # the same text: its readings still stand
        self._record(
            artifact,
            patch,
            produced_by or ("author_patch" if patch is not None else "author_write"),
        )

    def current_candidate(self) -> CandidateRec | None:
        return self.candidates[-1] if self.candidates and self.candidates[-1].version == self.version else None

    def record_reading(self, name: str, ok: bool, detail: Mapping[str, Any]) -> None:
        r = Reading(self.current_hash(), ok, dict(detail))
        self.readings[name] = r
        cand = self.current_candidate()
        if cand is not None:
            cand.readings[name] = r

    def apply_judgement(self, *, kept: bool, done: bool) -> None:
        """Keep-revert mode: keep the working version as the approved one, or put the approved one back."""
        if kept:
            self.approved, self.approved_version, self.approved_done = _copy(self.artifact), self.version, done
        elif self.approved is not None:
            # An equivalent attempt that says the approved artifact is good enough preserves its completion even though
            # the operation is reverted. 'worse'/'unverified' passes done=False and cannot clear an earlier completion.
            self.approved_done = self.approved_done or done
            back = _copy(self.approved)
            self._record(back, None, "revert")

    def gate(self) -> list[str]:
        """What still stands in the way of `done`, empty when the artifact may be recorded."""
        if self.kind.mode == "keep_revert":
            if self.approved is None:
                return ["No version has been approved yet: write one, then call the judge."]
            out = [f"code check, {w}: {m}" for w, m in self.problems(self.approved)]
            if not self.approved_done:
                out.append("The judge has not said the approved version is done.")
            return out
        if self.artifact is None:
            return ["Nothing has been written yet: call write."]
        out = [f"code check, {w}: {m}" for w, m in self.problems()]
        h = self.current_hash()
        for r in self.kind.readers:
            got = self.readings.get(r.name)
            if got is None or got.hash != h:
                out.append(f"The {r.name} has not read this exact text: call {r.name}.")
            elif not got.ok:
                out.append(f"The {r.name} did not pass this text: fix what it lists, then check and {r.name} again.")
        return out

    def record_if_passed(self) -> None:
        """Keep what the gate passed: it is the run's result, whatever is written after it."""
        if self.gate():
            return
        if self.kind.mode == "keep_revert":
            self.passed, self.passed_version = _copy(self.approved), self.approved_version
        else:
            self.passed, self.passed_version = _copy(self.artifact), self.version
        for c in self.candidates:
            if c.version == self.passed_version:
                c.passed = True
