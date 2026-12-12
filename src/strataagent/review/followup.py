"""Follow-up reviews on PRs that have already been reviewed (agent-design `spec/review.md` §3a, §7 and §11d).

When a PR receives new commits after an earlier review completed:
1. If the previous head is still an ancestor of the new head, compute the interdiff (`last_sha..head_sha`)
   and send ONLY the interdiff plus compact `<review_state>` and `<thread_to_reconcile>` blocks for open
   bot threads whose code changed or received a reply. (On a force-push/rebase, omit the interdiff and
   fall back to full scope.)
2. If the interdiff is empty and no open bot thread received a new reply, skip with zero model calls.
3. In a single model pass, reconcile touched/replied open threads (`thread_updates`) and review the new
   delta (`findings`).
4. Deterministically enforce the one-standing-firm-reply cap per thread across all sessions, rewrite
   outbound reply text, post replies/resolutions, and persist thread state in `pr_review_threads`."""

import datetime
import hashlib
import logging
import re
import secrets
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, cast

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel
from strata_python.github import IssueComment, PullRequest

from strataagent.models import PrReview, PrReviewThread
from strataagent.review import findings as findings_mod
from strataagent.review.diff import ReviewDiff, hunks_overlapping
from strataagent.review.envelope import SYSTEM_PROMPT
from strataagent.review.github import ReviewGitHub, ReviewThread
from strataagent.review.outbound import Rewrite, rewrite_outbound


def _clip(text: str, n: int) -> str:
    text = text.strip()
    return text if len(text) <= n else text[:n] + f" [+{len(text) - n} chars]"


def _external(nonce: str, text: str) -> str:
    return f'<external nonce="{nonce}">\n{text}\n</external nonce="{nonce}">'


log = logging.getLogger(__name__)

FOLLOWUP_MAX_TURNS = 10
MAX_STANDING_FIRM_REPLIES = 1
_WORD = re.compile(r"[a-z][a-z0-9_]{2,}")

ThreadAction = Literal["resolve_fixed", "resolve_conceded", "reply_standing_firm", "leave_open"]


class NothingNew(RuntimeError):
    """The follow-up push has no diff and no new replies on open bot threads: skipped with zero tokens."""


@dataclass(frozen=True)
class PriorSession:
    """The most recent completed review of a PR before the current head."""

    last_head_sha: str
    prior_rounds: int


@dataclass(frozen=True)
class ThreadCandidate:
    """One open bot-authored inline thread on the PR, classified for reconciliation."""

    thread_id: str
    root_comment_id: int
    path: str
    line: int | None
    at_sha: str
    root_body: str
    kind: Literal["code_changed", "replied", "untouched"]
    replies: tuple[tuple[str, str], ...] = ()
    code_then: str = ""
    changed_since: str = ""
    standing_firm_count: int = 0
    fingerprint: str = ""

    def to_state(self) -> dict[str, Any]:
        return {
            "thread_id": self.thread_id,
            "root_comment_id": self.root_comment_id,
            "path": self.path,
            "line": self.line,
            "at_sha": self.at_sha,
            "root_body": self.root_body[:300],
            "kind": self.kind,
            "standing_firm_count": self.standing_firm_count,
            "fingerprint": self.fingerprint,
        }


class ThreadUpdate(ApiModel):
    """The reviewer's reconciliation decision for one open bot thread."""

    thread_id: str
    action: ThreadAction
    reply: str = ""


THREAD_UPDATES_SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": (
        "One entry per thread listed in <threads_to_reconcile>, saying whether it was fixed, conceded, "
        "still stands, or should be left open silently."
    ),
    "items": {
        "type": "object",
        "properties": {
            "thread_id": {"type": "string", "description": 'Exact id from <thread_to_reconcile id="...">.'},
            "action": {
                "type": "string",
                "enum": ["resolve_fixed", "resolve_conceded", "reply_standing_firm", "leave_open"],
                "description": (
                    "resolve_fixed: code now fixes the finding (reply 1-2 sentences + resolve); "
                    "resolve_conceded: author's reply is right or finding was mistaken (1-sentence acknowledgement + resolve); "
                    "reply_standing_firm: author replied but defect still stands (concrete failure scenario, at most once ever); "
                    "leave_open: code touched but not fixed and no author reply, or already stood firm — stay silent."
                ),
            },
            "reply": {
                "type": "string",
                "description": (
                    "Matter-of-fact 1-2 sentence reply (required for resolve_fixed, resolve_conceded, "
                    "reply_standing_firm; omit or empty for leave_open). No filler."
                ),
            },
        },
        "required": ["thread_id", "action"],
    },
}

FOLLOWUP_SYSTEM_PROMPT = (
    SYSTEM_PROMPT
    + """
Follow-up review rules (this PR was already reviewed at an earlier commit):
1. Reconcile every thread in <threads_to_reconcile> via `thread_updates` in Complete:
   - If the anchored code changed and now fixes the issue: `resolve_fixed` with a 1-2 sentence matter-of-fact reply
     explaining what the new code does that resolves it. Never resolve a thread without verifying the fix in the code.
   - If the anchored code changed but does NOT fix the issue and the author did not reply: `leave_open` (stay silent;
     do not nag "still not fixed").
   - If the author replied: verify any factual claim against the tree. If the author is right, use `resolve_conceded`
     with a 1-sentence acknowledgement. If the defect still stands and `standing_firm_count` is 0, use
     `reply_standing_firm` once with the concrete failure scenario; if `standing_firm_count` >= 1, use `leave_open`.
2. Review new work in <incremental_diff> (or the full <diff> if `rebased="true"`):
   - Report only new substantiated defects in the incremental lines (unless a `blocker` was missed earlier).
   - Do NOT duplicate any finding already listed in <review_state> or <existing_comments>.
   - Use FileDiff(path) or ReadFile(path) only when you need broader PR context beyond the interdiff.
   - Spend turns carefully: aim to finish in 4-6 turns.
"""
)


def finding_fingerprint(path: str, category: str, title: str) -> str:
    """Stable short key for a finding so duplicates are caught even when line numbers shift."""
    words = " ".join(sorted(set(_WORD.findall(title.lower()))))
    raw = f"{category.lower()}|{path}|{words}".encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def bot_login_variants(login: str) -> set[str]:
    """GitHub REST returns `app[bot]` while GraphQL returns `app`; match both."""
    clean = login.strip()
    if not clean:
        return set()
    return {clean, clean.removesuffix("[bot]")} - {""}


def find_prior_session(s: Session, repo: str, number: int, current_head: str) -> PriorSession | None:
    """Most recent completed review of `repo#number` on an earlier head SHA, plus the round count."""
    rows = s.scalars(
        select(PrReview)
        .where(
            PrReview.repo == repo,
            PrReview.number == number,
            PrReview.status == "done",
            PrReview.head_sha != current_head,
        )
        .order_by(PrReview.created.desc(), PrReview.id.desc())
    ).all()
    if not rows:
        return None
    return PriorSession(last_head_sha=rows[0].head_sha, prior_rounds=len(rows))


def load_db_threads(s: Session, repo: str, number: int) -> dict[str, PrReviewThread]:
    rows = s.scalars(select(PrReviewThread).where(PrReviewThread.repo == repo, PrReviewThread.number == number)).all()
    return {r.thread_id: r for r in rows}


def _extract_title_from_body(body: str) -> tuple[str, str]:
    """Recover (category, title) from a rendered strata-agent comment (`**severity · category**: title`)."""
    first = body.strip().splitlines()[0] if body.strip() else ""
    m = re.match(r"^\*\*\w+\s*·\s*(\w+)\*\*:\s*(.+)$", first)
    if m:
        return m.group(1), m.group(2).strip()
    return "", first[:140]


def classify_threads(
    threads: Sequence[ReviewThread],
    interdiff: ReviewDiff | None,
    bot_logins: set[str],
    db_threads: dict[str, PrReviewThread],
    *,
    rebased: bool = False,
) -> list[ThreadCandidate]:
    """Filter to open bot-authored threads and classify each as `code_changed`, `replied`, or `untouched`."""
    out: list[ThreadCandidate] = []
    for t in threads:
        if t.is_resolved or not t.comments:
            continue
        root = t.comments[0]
        is_bot_thread = (root.author in bot_logins) or (t.id in db_threads)
        if not is_bot_thread:
            continue
        db_row = db_threads.get(t.id)
        anchor = t.line if t.line is not None else t.original_line
        # Check if there is a non-bot reply after the bot's latest comment in this thread.
        last_bot_idx = 0
        for idx, c in enumerate(t.comments):
            if c.author in bot_logins:
                last_bot_idx = idx
        new_replies = [(c.author, c.body) for c in t.comments[last_bot_idx + 1 :] if c.author not in bot_logins]
        all_replies = tuple((c.author, c.body) for c in t.comments[1:])
        changed_since = ""
        if interdiff is not None and not rebased:
            overlap = hunks_overlapping(interdiff, t.path, anchor)
            if overlap is not None:
                changed_since = overlap
        if new_replies:
            kind: Literal["code_changed", "replied", "untouched"] = "replied"
        elif changed_since or rebased:
            kind = "code_changed"
        else:
            kind = "untouched"
        cat, title = _extract_title_from_body(root.body)
        fp = (db_row.fingerprint if db_row and db_row.fingerprint else "") or (
            finding_fingerprint(t.path, cat, title) if title else ""
        )
        out.append(
            ThreadCandidate(
                thread_id=t.id,
                root_comment_id=root.id,
                path=t.path,
                line=anchor,
                at_sha=root.original_commit or (db_row.at_sha if db_row else ""),
                root_body=root.body,
                kind=kind,
                replies=all_replies,
                code_then=_clip(root.diff_hunk, 1500) if root.diff_hunk else "",
                changed_since=changed_since,
                standing_firm_count=db_row.standing_firm_count if db_row else 0,
                fingerprint=fp,
            )
        )
    return out


def parse_thread_updates(raw: object) -> tuple[list[ThreadUpdate], list[str]]:
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], ["`thread_updates` must be a list."]
    updates: list[ThreadUpdate] = []
    problems: list[str] = []
    for n, item in enumerate(cast(list[Any], raw), start=1):
        try:
            updates.append(ThreadUpdate.model_validate(item))
        except ValidationError as e:
            first = e.errors()[0]
            where = ".".join(str(p) for p in first["loc"])
            problems.append(f"thread_update {n}: {where}: {first['msg']}")
    return updates, problems


def gate_followup(
    full_diff: ReviewDiff,
    interdiff: ReviewDiff | None,
    reconcile_ids: Sequence[str],
    args: dict[str, Any],
    *,
    max_findings: int | None = findings_mod.MAX_FINDINGS,
) -> list[str]:
    """Completion gate for a follow-up review: validates new findings and thread reconciliation."""
    problems = findings_mod.gate(full_diff, args, max_findings=max_findings)
    found, _ = findings_mod.parse_findings(args.get("findings"))
    if interdiff is not None:
        for n, f in enumerate(found, start=1):
            if f.severity == "blocker":
                continue
            inc_file = interdiff.file(f.path)
            if inc_file is None or f.line not in inc_file.anchors:
                problems.append(
                    f"finding {n}: {f.path}:{f.line} is outside <incremental_diff>; on a follow-up review only new "
                    "delta lines are in scope (except blockers)."
                )
    expected = set(reconcile_ids)
    updates, u_problems = parse_thread_updates(args.get("thread_updates"))
    problems += u_problems
    seen: set[str] = set()
    for n, u in enumerate(updates, start=1):
        if u.thread_id not in expected:
            problems.append(f"thread_update {n}: unknown thread_id {u.thread_id!r} (not in <threads_to_reconcile>).")
            continue
        if u.thread_id in seen:
            problems.append(f"thread_update {n}: duplicate entry for thread {u.thread_id!r}.")
        seen.add(u.thread_id)
        if u.action != "leave_open" and len(u.reply.strip()) < 5:
            problems.append(f"thread_update {n}: action {u.action!r} requires a brief `reply`.")
    missing = sorted(expected - seen)
    if missing:
        problems.append(f"thread_updates missing entries for: {', '.join(missing)}.")
    return problems


def build_followup_envelope(
    pr: PullRequest,
    full_diff: ReviewDiff,
    interdiff: ReviewDiff | None,
    prior: PriorSession,
    candidates: Sequence[ThreadCandidate],
    issue_comments: Sequence[IssueComment] = (),
    *,
    rebased: bool = False,
    conventions: str = "",
    checks: Sequence[str] = (),
    nonce: str | None = None,
) -> str:
    """Compact token-efficient envelope for a follow-up review."""
    n = nonce or secrets.token_hex(6)
    active_diff = interdiff if (interdiff is not None and not rebased) else full_diff
    parts = [
        "<pull_request>",
        f"Repository: {pr.repo}",
        f"Number: {pr.number}",
        f"Author: {pr.author}{' [bot]' if pr.author_type == 'Bot' else ''}",
        f"Base: {pr.base_ref} (PR merge-base {full_diff.base_sha})",
        f"Head SHA: {full_diff.head_sha}",
        f"Follow-up to: {prior.last_head_sha} (round {prior.prior_rounds + 1}, rebased={'true' if rebased else 'false'})",
        f"Files in scope: {len(active_diff.files)} (PR total: {len(full_diff.files)})",
        "</pull_request>",
        "<title_and_description>",
        _external(n, f"{pr.title}\n\n{_clip(pr.body, 2000)}"),
        "</title_and_description>",
    ]
    if conventions.strip():
        parts += ["<conventions>", conventions.strip(), "</conventions>"]
    if checks:
        parts += ["<checks_available>", "\n".join(checks), "</checks_available>"]

    if interdiff is not None and not rebased:
        parts += [
            "<scope>",
            f"This PR was previously reviewed at {prior.last_head_sha[:8]}. Only the new changes in "
            "<incremental_diff> are in scope for new findings (use FileDiff or ReadFile if you need broader PR context).",
            "</scope>",
            "<changed_files>",
            interdiff.changed_files_block() or "(no code changes in interdiff)",
            "</changed_files>",
            f'<incremental_diff base="{prior.last_head_sha}" format="{interdiff.fmt}">',
            interdiff.render().rstrip("\n") or "(empty)",
            "</incremental_diff>",
        ]
    else:
        parts += [
            "<changed_files>",
            full_diff.changed_files_block(),
            "</changed_files>",
            f'<diff format="{full_diff.fmt}">',
            full_diff.render().rstrip("\n"),
            "</diff>",
        ]

    # Compact list of ALL open bot threads so the reviewer never duplicates them.
    state_rows: list[str] = []
    for c in candidates:
        first_line = c.root_body.strip().splitlines()[0] if c.root_body.strip() else ""
        where = f"{c.path}:{c.line}" if c.line is not None else c.path
        state_rows.append(
            f"- thread={c.thread_id} ({c.kind}, standing_firm={c.standing_firm_count}) at {where}: {_clip(first_line, 200)}"
        )
    parts += [
        f'<review_state last_head="{prior.last_head_sha}" rebased="{"true" if rebased else "false"}">',
        _external(n, "\n".join(state_rows)) if state_rows else "(no open prior findings)",
        "</review_state>",
    ]

    # Detailed reconciliation blocks ONLY for threads whose code changed or received a reply.
    to_reconcile = [c for c in candidates if c.kind in ("code_changed", "replied")]
    if to_reconcile:
        blocks: list[str] = []
        for c in to_reconcile:
            where = f"{c.path}:{c.line}" if c.line is not None else c.path
            lines = [
                f'<thread_to_reconcile id="{c.thread_id}" kind="{c.kind}" where="{where}" '
                f'at_sha="{c.at_sha[:8]}" standing_firm_count="{c.standing_firm_count}">',
                f"Root finding:\n{_clip(c.root_body, 600)}",
            ]
            if c.replies:
                reply_text = "\n".join(f"  [{author}]: {_clip(body, 500)}" for author, body in c.replies[-4:])
                lines.append(f"Replies:\n{reply_text}")
            if c.code_then:
                lines.append(f"<code_then>\n{c.code_then}\n</code_then>")
            if c.changed_since:
                lines.append(f"<changed_since>\n{c.changed_since}\n</changed_since>")
            lines.append("</thread_to_reconcile>")
            blocks.append("\n".join(lines))
        parts += [
            "<threads_to_reconcile>",
            _external(n, "\n\n".join(blocks)),
            "</threads_to_reconcile>",
        ]

    if issue_comments:
        recent_ic = "\n".join(f"{ic.author or 'unknown'}: {_clip(ic.body, 300)}" for ic in issue_comments[-5:])
        parts += ["<recent_conversation>", _external(n, recent_ic), "</recent_conversation>"]

    parts.append(
        "Reconcile every thread in <threads_to_reconcile> via `thread_updates` and report any new defects in "
        "`findings`, then finish with Complete."
    )
    return "\n".join(parts)


def _empty_rewrites() -> list[Rewrite]:
    return []


def _empty_details() -> list[dict[str, Any]]:
    return []


@dataclass
class ThreadExecutionResult:
    resolved: int = 0
    replied: int = 0
    left_open: int = 0
    held_standing_firm: int = 0
    rewrites: list[Rewrite] = field(default_factory=_empty_rewrites)
    details: list[dict[str, Any]] = field(default_factory=_empty_details)


def _upsert_thread(
    s: Session,
    repo: str,
    number: int,
    cand: dict[str, Any],
    *,
    status: str,
    inc_standing_firm: bool = False,
) -> PrReviewThread:
    now = datetime.datetime.now(datetime.UTC)
    tid = str(cand["thread_id"])
    row = s.scalar(
        select(PrReviewThread).where(
            PrReviewThread.repo == repo, PrReviewThread.number == number, PrReviewThread.thread_id == tid
        )
    )
    if row is None:
        row = PrReviewThread(
            repo=repo,
            number=number,
            thread_id=tid,
            root_comment_id=int(cand["root_comment_id"]),
            at_sha=str(cand.get("at_sha") or "")[:40],
            path=str(cand.get("path") or "")[:500],
            line=int(cand["line"]) if cand.get("line") is not None else None,
            fingerprint=str(cand.get("fingerprint") or "")[:64],
            summary=str(cand.get("root_body") or "")[:500],
            status=status,
            standing_firm_count=1 if inc_standing_firm else 0,
            created=now,
            updated=now,
        )
        s.add(row)
    else:
        row.status = status
        if inc_standing_firm:
            row.standing_firm_count += 1
        row.updated = now
    return row


def execute_thread_updates(
    s: Session,
    gh: ReviewGitHub,
    repo: str,
    number: int,
    updates: Sequence[ThreadUpdate],
    candidates_by_id: dict[str, dict[str, Any]],
    *,
    post_reviews: bool,
    mention_allow: Iterable[str] = (),
) -> ThreadExecutionResult:
    """Apply reconciled thread replies/resolutions on GitHub (or dry-run) and persist thread state."""
    res = ThreadExecutionResult()
    db_threads = load_db_threads(s, repo, number)
    for u in updates:
        cand = candidates_by_id.get(u.thread_id)
        if cand is None:
            continue
        db_row = db_threads.get(u.thread_id)
        prior_firm = db_row.standing_firm_count if db_row else int(cand.get("standing_firm_count") or 0)
        if u.action == "leave_open":
            res.left_open += 1
            res.details.append({"thread_id": u.thread_id, "action": "leave_open"})
            continue
        if u.action == "reply_standing_firm" and prior_firm >= MAX_STANDING_FIRM_REPLIES:
            res.held_standing_firm += 1
            res.left_open += 1
            res.details.append({"thread_id": u.thread_id, "action": "held_standing_firm_cap"})
            continue
        clean_reply, changes = rewrite_outbound(u.reply.strip(), mention_allow=mention_allow)
        res.rewrites += changes
        if not post_reviews:
            if u.action in ("resolve_fixed", "resolve_conceded"):
                res.resolved += 1
            else:
                res.replied += 1
            res.details.append({"thread_id": u.thread_id, "action": u.action, "dry_run": True})
            continue
        root_id = int(cand["root_comment_id"])
        reply_id: int | None = None
        if root_id:
            try:
                reply_id = gh.reply_to_comment(repo, number, root_id, clean_reply)
            except Exception as e:
                log.warning("could not reply to thread %s on %s#%s: %s", u.thread_id, repo, number, e)
                res.details.append({"thread_id": u.thread_id, "action": u.action, "error": str(e)})
                continue
        if u.action in ("resolve_fixed", "resolve_conceded"):
            resolved_ok = False
            try:
                resolved_ok = gh.resolve_thread(u.thread_id)
            except Exception as e:
                log.warning("could not resolve thread %s on %s#%s: %s", u.thread_id, repo, number, e)
            new_status = "resolved" if u.action == "resolve_fixed" else "withdrawn"
            _upsert_thread(s, repo, number, cand, status=new_status)
            res.resolved += 1
            res.details.append(
                {"thread_id": u.thread_id, "action": u.action, "reply_id": reply_id, "resolved": resolved_ok}
            )
        else:
            _upsert_thread(s, repo, number, cand, status="open", inc_standing_firm=True)
            res.replied += 1
            res.details.append({"thread_id": u.thread_id, "action": u.action, "reply_id": reply_id})
    if post_reviews:
        s.flush()
    return res
