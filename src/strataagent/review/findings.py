"""What a review produces, and the completion gate that decides a review may end (agent-design `spec/review.md` §4 to §6a).

A finding is only worth posting if a person can act on it: it must point at a line GitHub will show a comment on, say
what is wrong, and say what the reviewer checked. The gate is deterministic and runs in the harness before the run may
end (`tools.make_complete_tool(check=...)`), so a model that anchors a finding to a line outside the diff is told so and
fixes it, rather than the post stage silently dropping the comment. Judgement (is this real? is it needed at all?) is
the second model's job, not the gate's."""

import copy
from typing import Any, Literal, cast

from pydantic import Field, ValidationError, field_validator
from strata_python.contracts import ApiModel

from strataagent import streaks
from strataagent.review.diff import ReviewDiff

Severity = Literal["blocker", "major", "minor"]
Category = Literal["bug", "security", "tests", "design", "docs", "performance"]
Confidence = Literal["low", "medium", "high"]
MAX_FINDINGS = 15


class Finding(ApiModel):
    """One problem in the PR, anchored to a line of the new file at the head SHA."""

    path: str
    line: int = Field(ge=1)
    end_line: int | None = Field(default=None, ge=1)
    file_level: bool = False  # no line of the diff can carry it: posted in the review body
    severity: Severity
    category: Category
    title: str = Field(min_length=3, max_length=140)
    body: str = Field(min_length=10)
    evidence: str = Field(min_length=5)
    confidence: Confidence = "medium"
    suggestion: str = ""

    @field_validator("title", mode="before")
    @classmethod
    def _short_title(cls, value: Any) -> Any:  # too long a title is cut, not refused: the body holds the rest
        return value[:137].rstrip() + "..." if isinstance(value, str) and len(value) > 140 else value


class ReviewReport(ApiModel):
    """The ending of a review run: a summary and its findings (possibly none)."""

    summary: str
    findings: list[Finding] = Field(default_factory=lambda: cast(list[Finding], []))


def findings_schema(max_findings: int | None = MAX_FINDINGS) -> dict[str, Any]:
    """The `findings` argument of `Complete`: capped at `max_findings`, or with no cap (None: the benchmark measures how many a reviewer finds)."""
    schema = copy.deepcopy(FINDINGS_SCHEMA)
    schema["description"] = schema["description"].replace(
        f"Up to {MAX_FINDINGS} findings", "Every finding" if max_findings is None else f"Up to {max_findings} findings"
    )
    return schema


FINDINGS_SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": (
        f"Up to {MAX_FINDINGS} findings, strongest first; an empty list when the PR is fine. Every `path` must be a file in "
        "<changed_files> whose hunks are shown, and `line` a line of the NEW file that appears in the diff."
    ),
    "items": {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "line": {"type": "integer", "description": "Line in the new file at the head SHA."},
            "end_line": {"type": "integer", "description": "Last line when the finding spans lines (optional)."},
            "file_level": {
                "type": "boolean",
                "description": (
                    "True for a real defect in a changed file that no line of the diff can carry (a binary file, a file whose hunks are "
                    "not shown, or unchanged code the change breaks): it is posted in the review's text with `path` and `line`. "
                    "Otherwise leave it out and anchor to a shown line."
                ),
            },
            "severity": {"type": "string", "enum": ["blocker", "major", "minor"]},
            "category": {"type": "string", "enum": ["bug", "security", "tests", "design", "docs", "performance"]},
            "title": {"type": "string", "description": "One line: what is wrong."},
            "body": {"type": "string", "description": "Why it is wrong and what happens, concretely."},
            "evidence": {
                "type": "string",
                "description": "What you read or ran to be sure (files, lines, check output).",
            },
            "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
            "suggestion": {"type": "string", "description": "The fix, as code or one sentence (optional)."},
        },
        "required": ["path", "line", "severity", "category", "title", "body", "evidence"],
    },
}


def parse_findings(raw: object) -> tuple[list[Finding], list[str]]:
    """The findings in a `Complete` call and the problems with them (a malformed entry is a problem, not a crash)."""
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        streaks.note_shape("findings")
        return [], ["`findings` must be a list (an empty list when there is nothing to report)."]
    found: list[Finding] = []
    problems: list[str] = []
    for n, item in enumerate(cast(list[Any], raw), start=1):
        try:
            found.append(Finding.model_validate(item))
        except ValidationError as e:
            streaks.note_invalid(e, "findings", "*")
            wrong = "; ".join(f"{'.'.join(str(p) for p in x['loc'])}: {x['msg']}" for x in e.errors())
            problems.append(f"finding {n}: {wrong}. Send the finding again with this put right; do not drop it.")
    return found, problems


MAX_SHOWN_RANGES = 20


def shown_lines(anchors: frozenset[int], near: int) -> str:
    """The lines a comment may anchor to, as ranges (`4-12, 30`); when there are many, the ones nearest `near`."""
    ranges: list[tuple[int, int]] = []
    for n in sorted(anchors):
        if ranges and n == ranges[-1][1] + 1:
            ranges[-1] = (ranges[-1][0], n)
        else:
            ranges.append((n, n))
    if not ranges:
        return "none"
    nearest = sorted(ranges, key=lambda r: max(r[0] - near, near - r[1], 0))[:MAX_SHOWN_RANGES]
    text = ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in sorted(nearest))
    return text + (f" (the {MAX_SHOWN_RANGES} ranges nearest line {near})" if len(ranges) > MAX_SHOWN_RANGES else "")


# A line this close to one the diff shows is taken to mean it, so the comment still opens a thread.
SNAP_LINES = 5


def place(diff: ReviewDiff, raw: object) -> None:
    """Put each raw finding of a changed file where a comment can go, in place: a line the diff does not show moves to the nearest
    one it does when that is within `SNAP_LINES` (the body keeps the real line), else the finding is about the file (`file_level`); a
    range that cannot be posted loses its end. Rejecting the whole submission for this cost a turn each time, and sometimes the finding."""
    for item in cast(list[Any], raw) if isinstance(raw, list) else []:
        try:
            f = Finding.model_validate(item)
        except ValidationError:
            continue  # `gate` says what is wrong with it
        target = diff.file(f.path)
        if target is None or f.file_level:
            continue
        entry = cast(dict[str, Any], item)
        if f.line not in target.anchors:
            near = min(target.anchors, key=lambda n: (abs(n - f.line), n), default=None)
            entry.pop("end_line", None)
            if near is None or abs(near - f.line) > SNAP_LINES:
                entry["file_level"] = True
            else:
                entry["line"] = near
                entry["body"] = f"(Line {f.line}.) {f.body}"
        elif f.end_line is not None and (f.end_line < f.line or f.end_line not in target.anchors):
            entry.pop("end_line", None)


def gate(diff: ReviewDiff, args: dict[str, Any], *, max_findings: int | None = MAX_FINDINGS) -> list[str]:
    """Problems that stop `Complete(done)`: empty means the review may end."""
    place(diff, args.get("findings"))
    found, problems = parse_findings(args.get("findings"))
    if max_findings is not None and len(found) > max_findings:
        problems.append(f"{len(found)} findings: report the {max_findings} strongest, not all of them.")
    seen: set[tuple[str, int, str]] = set()
    for n, f in enumerate(found, start=1):
        target = diff.file(f.path)
        if target is None:
            problems.append(f"finding {n}: {f.path!r} is not a changed file (see <changed_files>).")
            continue
        if f.file_level:
            key = (f.path, f.line, f.title.lower())
            if key in seen:
                problems.append(f"finding {n}: repeats an earlier finding at {f.path}:{f.line}.")
            seen.add(key)
            continue
        key = (f.path, f.line, f.title.lower())
        if key in seen:
            problems.append(f"finding {n}: repeats an earlier finding at {f.path}:{f.line}.")
        seen.add(key)
    return problems
