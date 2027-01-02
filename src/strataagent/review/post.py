"""From a finished review to a posted one: drop what has already been said, render each finding, rewrite the outbound text,
and submit one GitHub review on the head SHA that was read (agent-design `spec/review.md` §7 and §8, `spec/outputs.md` §7b).

Rules, each with its reason:
- One review per head, event `COMMENT`: it never approves and never blocks a merge. A person decides to merge.
- A finding that repeats an existing comment (same file, within three lines, mostly the same words) is held back, whoever
  wrote the existing one: CodeRabbit, a person, or this tool's earlier review. Repeats are what makes a bot tiring.
- `low`-confidence findings are held back unless they are blockers: a hands-off reviewer pays more for a false positive
  than for a miss (agent-design `spec/eval.md`, Suite 3).
- Before posting, the head is read again. If the author pushed while the review ran, nothing is posted: the findings
  describe code that is no longer the PR (the snapshot contract, `spec/review.md` §8). The next poll reviews the new head.
- A review with no findings still posts its summary by default (`post_clean`), so the author can see it ran, what it
  covered and what it could not check (run 7417 ended clean with six failed reads, and nothing said so on the PR).
- GitHub rejects the whole review when one line comment cannot be placed (HTTP 422). The fallback posts the same findings
  in the review body, so a review that was written is never lost to an anchoring detail."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from strata_python.github import ReviewComment, ReviewLineComment

from strataagent.review.findings import Confidence, Finding, ReviewReport
from strataagent.review.outbound import Rewrite, rewrite_outbound

NEAR_LINES = 3
SAME_POINT = 0.3  # share of the finding's words that an existing comment on a nearby line also uses
CONFIDENCE_RANK: dict[Confidence, int] = {"low": 0, "medium": 1, "high": 2}
WORD = re.compile(r"[a-z][a-z0-9_]{3,}")


def _empty_pairs() -> list[tuple[Finding, str]]:
    return []


def _empty_line_comments() -> list[ReviewLineComment]:
    return []


def _empty_rewrites() -> list[Rewrite]:
    return []


@dataclass
class PostPlan:
    """What would be posted, and what was held back and why."""

    body: str
    comments: list[ReviewLineComment] = field(default_factory=_empty_line_comments)
    posted: list[Finding] = field(default_factory=lambda: [])
    file_level: list[str] = field(default_factory=lambda: [])  # rendered findings that go in the body
    held: list[tuple[Finding, str]] = field(default_factory=_empty_pairs)
    rewrites: list[Rewrite] = field(default_factory=_empty_rewrites)

    @property
    def worth_posting(self) -> bool:
        return bool(self.posted)


def _words(text: str) -> set[str]:
    return set(WORD.findall(text.lower()))


def is_repeat(f: Finding, existing: Sequence[ReviewComment]) -> bool:
    """True when an existing line comment makes the same point near the same line."""
    mine = _words(f"{f.title} {f.body}")
    if not mine:
        return False
    for c in existing:
        if c.path != f.path:
            continue
        anchor = c.line if c.line is not None else c.original_line
        if anchor is not None and abs(anchor - f.line) > NEAR_LINES:
            continue
        if len(mine & _words(c.body)) / len(mine) >= SAME_POINT:
            return True
    return False


def render_finding(f: Finding) -> str:
    text = f"**{f.severity} · {f.category}**: {f.title}\n\n{f.body.strip()}\n\n_Checked: {f.evidence.strip()}_"
    if f.suggestion.strip():
        text += f"\n\nSuggested fix: {f.suggestion.strip()}"
    return text


def disclosure_line(model: str, head_sha: str) -> str:
    return (
        f"_Automated review by strata-agent ({model}) of {head_sha[:8]}. It can be wrong: judge each point yourself._"
    )


# Comments one review posts at most (None: no limit). 15 on 2026-12-11, from 10: on ReviewBench's large pull requests recall rose from 23 % at 10
# to 33 % at 20 and 43 % with no limit while precision stayed at 93 to 95 % (docs/review-prompt-changes.md, "Comment limit").
DEFAULT_MAX_COMMENTS = 15


def plan_post(
    report: ReviewReport,
    existing: Sequence[ReviewComment],
    *,
    head_sha: str,
    model: str,
    mention_allow: Sequence[str] = (),
    min_confidence: Confidence = "medium",
    max_comments: int | None = DEFAULT_MAX_COMMENTS,
    prior_fingerprints: Iterable[str] = (),
) -> PostPlan:
    """Choose the findings to post and render them. Pure: nothing is sent."""
    from strataagent.review.followup import finding_fingerprint

    known_fps = set(prior_fingerprints)
    plan = PostPlan(body="")
    ranked = sorted(report.findings, key=lambda f: ({"blocker": 0, "major": 1, "minor": 2}[f.severity], f.path, f.line))
    for f in ranked:
        if CONFIDENCE_RANK[f.confidence] < CONFIDENCE_RANK[min_confidence] and f.severity != "blocker":
            plan.held.append((f, f"{f.confidence} confidence"))
        elif is_repeat(f, existing) or finding_fingerprint(f.path, f.category, f.title) in known_fps:
            plan.held.append((f, "already raised in an existing comment"))
        elif max_comments is not None and len(plan.posted) >= max_comments:
            plan.held.append((f, f"over the limit of {max_comments} comments per review"))
        else:
            text, changes = rewrite_outbound(render_finding(f), mention_allow=mention_allow)
            plan.rewrites += changes
            plan.posted.append(f)
            if f.file_level:
                where, changed = rewrite_outbound(f"{f.path}:{f.line}", mention_allow=mention_allow)
                plan.rewrites += changed
                plan.file_level.append(f"**{where}**\n\n{text}")
                continue
            # GitHub's `line` is the last line of a range and `start_line` the first.
            last = f.end_line if f.end_line is not None and f.end_line > f.line else f.line
            plan.comments.append(ReviewLineComment(f.path, last, text, start_line=f.line if last != f.line else None))
    n, held = len(plan.posted), len(plan.held)
    tail = f" {held} more held back as repeats or low confidence." if held else ""
    # "No findings." only when the review found none: all held back is "no new findings", with the held count after it.
    count = f"{n} finding{'s' if n != 1 else ''} below." if n else ("No new findings." if held else "No findings.")
    summary = f"{report.summary.strip()}\n\n{count}{tail}"
    body, changes = rewrite_outbound(summary, mention_allow=mention_allow, disclosure=disclosure_line(model, head_sha))
    plan.rewrites += changes
    plan.body = "\n\n---\n\n".join([body, *plan.file_level])  # each already passed the outbound check
    return plan


def body_with_findings(
    plan: PostPlan, *, mention_allow: Iterable[str] = (), rewrites: list[Rewrite] | None = None
) -> str:
    """The fallback when GitHub refuses the line comments: the same findings, in the review body. File names come from
    the PR, so they pass the outbound text check too (a file called `@someone.py` would otherwise notify them); what it
    changed is added to `rewrites`."""

    def where(c: ReviewLineComment) -> str:
        text, changed = rewrite_outbound(f"{c.path}:{c.start_line or c.line}", mention_allow=mention_allow)
        if rewrites is not None:
            rewrites.extend(changed)
        return text

    rows = "\n\n".join(f"**{where(c)}**\n\n{c.body}" for c in plan.comments)
    return f"{plan.body}\n\n---\n\n{rows}"
