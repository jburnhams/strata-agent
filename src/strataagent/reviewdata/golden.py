"""Labels for each pull request from what its reviewers said and what became of it: the sets the selector is scored on.

Three sets come out of the store (agent-design `spec/eval.md`, Suite 3, "Added 2026-10-19" and "Learning which review
configuration to use"); none needs a model call, because the judging already happened (`triage.py`):

* **findings**: pull requests where a third-party reviewer raised something real. A finding is *confirmed* when the judge
  did not call it invalid and it was dealt with (its code changed before the merge, see `acted.py`, or the author
  replied); *plausible* when the judge called it valid and nothing shows what became of it; *rejected* when the judge
  called it invalid. The gold findings of a pull request are its confirmed and plausible ones, each with the reviewer,
  severity, category and location, so a replayed review can be scored against them with the match rule of Suite 3.
* **clean**: merged pull requests that third-party reviewers read and raised nothing real in: one gave a clean verdict,
  or at least two read it (a summary, walkthrough or review text) with no finding between them. A configuration that
  posts on these is over-tiering them.
* **needed_a_fix**: merged pull requests that a later merged fix changed the same lines of, in hand-written code (`features.is_code`: not tests, docs, config or lockfiles), within `FIX_WINDOW_DAYS`, or
  that a later pull request reverts by number. This is the signal of `risk.md` §8a, taken from the store alone. The
  lines are compared through the hunk headers of the stored patches (the earlier pull request's new-side ranges against
  the later one's old-side ranges, `LINE_SLACK` lines either way), which is approximate when other changes landed in
  between. A fix that only shares a file is recorded in `fix` as `same_files` but is not a member of the set: nearly
  every active file is touched again within weeks, so that signal separates nothing.

Why the thread outcome only counts together with the judge: a resolved thread can be a click to tidy up, an unresolved one
can be a point fixed in a later commit with no reply, and the judge reads the hunk alone. Each signal is kept on its own in
the output (`outcome`, `valid`), and the confirmed/plausible/rejected grade is one way of combining them, versioned in
`LABEL_VERSION` so a different rule is a new version, never a silent change.

Our own reviewer's findings are labelled the same way but marked `own`, and left out of the gold findings: scoring a
configuration against its own earlier output would reward repeating itself."""

import datetime
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.models import RdFile, RdItem, RdPr
from strataagent.reviewdata.acted import acted_on
from strataagent.reviewdata.features import is_code

LABEL_VERSION = (
    "g2"  # g2 (2026-12-22): a merged pull request's thread is `addressed` by a code change, no longer by being resolved
)
FIX_WINDOW_DAYS = 14
LINE_SLACK = 3
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.M)
READ = ("finding", "review_text", "no_issues", "summary")  # an item that shows a reviewer looked at the pull request
OWN_REVIEWERS = frozenset({"strata-agent"})  # our reviewer's login: kept out of the gold findings
_FIX_TITLE = re.compile(r"\b(fix(es|ed)?|bug|hotfix|regression|revert|repair|broken|crash)\b", re.I)
_REVERT_TITLE = re.compile(r"^\s*revert\b.*?#(\d+)", re.I)
_REVERT_ANY = re.compile(r"\brevert\w*\b.*?#(\d+)", re.I)


@dataclass
class GoldFinding:
    item_id: int
    reviewer: str
    kind: str
    grade: str  # confirmed | plausible | rejected
    outcome: str  # addressed | engaged | claimed | ignored
    valid: str
    severity: str
    category: str
    path: str
    line: int | None
    own: bool

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class PrLabels:
    pr_id: int
    repo: str
    number: int
    merged: bool
    findings: list[GoldFinding] = field(default_factory=list[GoldFinding])
    reviewers: list[str] = field(default_factory=list[str])  # third parties that read it
    clean_by: list[str] = field(default_factory=list[str])  # reviewers that found nothing
    sets: list[str] = field(default_factory=list[str])  # findings, clean, needed_a_fix
    fix: dict[str, Any] | None = None  # the later pull request that fixed or reverted it, and how sure

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": LABEL_VERSION,
            "pr_id": self.pr_id,
            "repo": self.repo,
            "number": self.number,
            "merged": self.merged,
            "sets": self.sets,
            "reviewers": self.reviewers,
            "clean_by": self.clean_by,
            "findings": [f.as_dict() for f in self.findings],
            "fix": self.fix,
        }


def outcome(it: RdItem) -> str:
    """What became of a thread: `addressed` (its code changed before the merge), `engaged` (the author answered), `claimed` (resolved, but the
    code did not change) or `ignored`. Where the change is not known (`acted.py`: not merged, or no line to look at) a resolved or outdated
    thread stands in for it. Only an inline comment has a thread; a review or a comment is `ignored` here."""
    if it.kind != "inline":
        return "ignored"
    acted = acted_on(it)
    if acted is not None:
        return "addressed" if acted else "engaged" if it.author_replied else "claimed" if it.resolved else "ignored"
    if it.resolved or it.outdated:
        return "addressed"
    return "engaged" if it.author_replied else "ignored"


def grade(it: RdItem) -> str:
    """confirmed, plausible or rejected, from the judge's `valid` and the thread's outcome (see the module note)."""
    if it.valid == "no":
        return "rejected"
    if outcome(it) in ("addressed", "engaged"):
        return "confirmed"
    return "plausible" if it.valid == "yes" else "rejected"


def _utc(t: datetime.datetime) -> datetime.datetime:
    """A time as UTC-aware: SQLite hands back naive times, Postgres aware ones."""
    return t if t.tzinfo else t.replace(tzinfo=datetime.UTC)


Ranges = dict[str, tuple[list[tuple[int, int]], list[tuple[int, int]]]]  # path -> (old-side ranges, new-side ranges)


def hunk_ranges(patch: str) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """The line ranges a patch's hunks cover on the old side and on the new side (start, end inclusive)."""
    old: list[tuple[int, int]] = []
    new: list[tuple[int, int]] = []
    for m in _HUNK.finditer(patch):
        a, b, c, d = m.group(1), m.group(2), m.group(3), m.group(4)
        old.append((int(a), int(a) + max(int(b) if b is not None else 1, 1) - 1))
        new.append((int(c), int(c) + max(int(d) if d is not None else 1, 1) - 1))
    return old, new


def _overlap(xs: list[tuple[int, int]], ys: list[tuple[int, int]]) -> bool:
    return any(x0 - LINE_SLACK <= y1 and y0 - LINE_SLACK <= x1 for x0, x1 in xs for y0, y1 in ys)


def _later_fix(prs: list[RdPr], files: dict[int, Ranges]) -> dict[int, dict[str, Any]]:
    """For each merged pull request, the earliest later merged pull request in the same repository that fixes it: one that
    names it in a revert title (`revert`), or whose title reads as a fix and that changes lines the earlier one changed
    within the window (`lines`), else shares only a file with it (`same_files`, weak)."""
    by_repo: dict[str, list[RdPr]] = defaultdict(list)
    for p in prs:
        if p.merged_at:
            by_repo[p.repo].append(p)
    out: dict[int, dict[str, Any]] = {}
    weak: dict[int, dict[str, Any]] = {}
    window = datetime.timedelta(days=FIX_WINDOW_DAYS)
    for repo_prs in by_repo.values():
        repo_prs.sort(
            key=lambda p: _utc(p.merged_at) if p.merged_at else datetime.datetime.min.replace(tzinfo=datetime.UTC)
        )
        number_of = {p.number: p for p in repo_prs}
        for i, later in enumerate(repo_prs):
            if later.merged_at is None:
                continue
            m = _REVERT_TITLE.match(later.title) or (
                _REVERT_ANY.search(later.title) if "revert" in later.title.lower() else None
            )
            if m and int(m.group(1)) in number_of:
                tgt = number_of[int(m.group(1))]
                if tgt.id != later.id and tgt.id not in out:
                    out[tgt.id] = {"pr": later.number, "how": "revert", "sure": "strong", "files": []}
            if not _FIX_TITLE.search(later.title):
                continue
            lf = files.get(later.id, {})
            if not lf:
                continue
            for earlier in repo_prs[:i]:
                if earlier.id in out or earlier.id == later.id or earlier.merged_at is None:
                    continue
                if _utc(later.merged_at) - _utc(earlier.merged_at) > window:
                    continue
                ef = files.get(earlier.id, {})
                shared = sorted(set(lf) & set(ef))
                if not shared:
                    continue
                hit = [p for p in shared if is_code(p) and _overlap(lf[p][0], ef[p][1])]
                if hit:
                    out[earlier.id] = {"pr": later.number, "how": "lines", "sure": "medium", "files": hit[:5]}
                elif earlier.id not in weak:
                    weak[earlier.id] = {"pr": later.number, "how": "same_files", "sure": "weak", "files": shared[:5]}
    return {**weak, **out}  # a lines or revert hit replaces a weak one


def build(s: Session, *, repos: set[str] | None = None) -> list[PrLabels]:
    """The labels of every pull request that a reviewer other than its author has read (and the ones a later fix names)."""
    pq = select(RdPr)
    if repos:
        pq = pq.where(RdPr.repo.in_(repos))
    prs = list(s.scalars(pq))
    by_id = {p.id: p for p in prs}
    items: dict[int, list[RdItem]] = defaultdict(list)
    for it in s.scalars(select(RdItem).where(RdItem.pr_id.in_(by_id))):
        items[it.pr_id].append(it)
    files: dict[int, Ranges] = defaultdict(dict)
    for pid, path, patch in s.execute(select(RdFile.pr_id, RdFile.path, RdFile.patch).where(RdFile.pr_id.in_(by_id))):
        files[pid][path] = hunk_ranges(patch)
    fixes = _later_fix(prs, files)

    out: list[PrLabels] = []
    for p in prs:
        mine = [i for i in items.get(p.id, []) if i.reviewer != p.author]
        third = [i for i in mine if i.reviewer not in OWN_REVIEWERS]
        lab = PrLabels(pr_id=p.id, repo=p.repo, number=p.number, merged=p.merged_at is not None)
        lab.reviewers = sorted({i.reviewer for i in third if i.cls in READ})
        for it in mine:
            if it.cls != "finding":
                continue
            lab.findings.append(
                GoldFinding(
                    item_id=it.id,
                    reviewer=it.reviewer,
                    kind=it.kind,
                    grade=grade(it),
                    outcome=outcome(it),
                    valid=it.valid,
                    severity=it.severity,
                    category=it.category,
                    path=it.path,
                    line=it.line,
                    own=it.reviewer in OWN_REVIEWERS,
                )
            )
        gold = [f for f in lab.findings if not f.own and f.grade in ("confirmed", "plausible")]
        # Who may have raised something real: anyone with a finding not rejected, and any reviewer whose review text could hold
        # findings of its own (a review body is not read for them), so neither can make a pull request look clean.
        found_by = {f.reviewer for f in lab.findings if not f.own and f.grade != "rejected"}
        found_by |= {i.reviewer for i in third if i.cls == "review_text"}
        lab.clean_by = sorted({i.reviewer for i in third if i.cls == "no_issues"})
        readers_without_findings = [r for r in lab.reviewers if r not in found_by]
        if gold:
            lab.sets.append("findings")
        elif lab.merged and (lab.clean_by or len(readers_without_findings) >= 2):
            lab.sets.append("clean")
        fix = fixes.get(p.id)
        if fix and lab.merged:
            lab.fix = fix
            if fix["how"] != "same_files":
                lab.sets.append("needed_a_fix")
        if lab.sets or lab.reviewers or mine:
            out.append(lab)
    return out


def summary(labels: list[PrLabels]) -> dict[str, Any]:
    """Counts for a report: pull requests per set, gold findings by grade and reviewer, how often each reviewer's findings were acted on."""
    sets: dict[str, int] = defaultdict(int)
    grades: dict[str, int] = defaultdict(int)
    per: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for lab in labels:
        for st in lab.sets:
            sets[st] += 1
        for f in lab.findings:
            if f.own:
                continue
            grades[f.grade] += 1
            per[f.reviewer][f.grade] += 1
    reviewers: list[dict[str, Any]] = [
        {
            "reviewer": who,
            **dict(g),
            "total": sum(g.values()),
            "confirmed_share": round(g.get("confirmed", 0) / max(1, sum(g.values())), 3),
        }
        for who, g in per.items()
    ]
    reviewers.sort(key=lambda r: -int(r["total"]))
    return {
        "version": LABEL_VERSION,
        "pull_requests": len(labels),
        "sets": dict(sets),
        "gold_findings": dict(grades),
        "reviewers": reviewers,
    }


def dump(labels: list[PrLabels], fh: Any) -> int:
    """One JSON object per line, one line per labelled pull request."""
    for lab in labels:
        fh.write(json.dumps(lab.as_dict(), sort_keys=True) + "\n")
    return len(labels)
