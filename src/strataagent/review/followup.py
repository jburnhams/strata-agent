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

import dataclasses
import datetime
import hashlib
import json
import logging
import re
import secrets
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel
from strata_python.github import IssueComment, PullRequest

from strataagent import engine, streaks, thinking
from strataagent.models import AgentRun, PipelineRun, PrReview, PrReviewThread, RunEvent
from strataagent.pipelines import StageStart
from strataagent.repotools import clip
from strataagent.review import findings as findings_mod
from strataagent.review.diff import HEADER, ReviewDiff, hunks_overlapping
from strataagent.review.envelope import SYSTEM_PROMPT
from strataagent.review.github import ReviewGitHub, ReviewThread
from strataagent.review.outbound import Rewrite, rewrite_outbound


def _clip(text: str, n: int) -> str:
    text = text.strip()
    return text if len(text) <= n else text[:n] + f" [+{len(text) - n} chars]"


def _external(nonce: str, text: str) -> str:
    return f'<external nonce="{nonce}">\n{text}\n</external nonce="{nonce}">'


log = logging.getLogger(__name__)

FOLLOWUP_MAX_TURNS = 20
# Where a follow-up review may report new defects: "delta" is the lines of the new commits (blockers anywhere), "anywhere" is any line of the
# diff, with the new commits first. Anthropic found about 59 % of later-round findings were in code there since the first pass
# (prompts `code-review-approaches.md`), which argues for "anywhere"; "delta" keeps a second round from re-litigating the first.
NEW_FINDINGS_SCOPE: Literal["delta", "anywhere"] = "delta"
MAX_STANDING_FIRM_REPLIES = 1
_WORD = re.compile(r"[a-z][a-z0-9_]{2,}")

ThreadAction = Literal["resolve_fixed", "resolve_conceded", "reply_standing_firm", "leave_open"]


class NothingNew(RuntimeError):
    """The follow-up push has no diff and no new replies on open bot threads: skipped with zero tokens."""


@dataclass(frozen=True)
class PriorSession:
    """The most recent review of a PR that finished its agent work, and what it leaves for the next one.

    A review that posted leaves threads on GitHub (`thread_base_sha` is the head it reconciled them at). A review that never posted (the PR was
    pushed to while it ran, or it was a dry run) leaves its findings in `carried`, to be checked against the code now at the head instead of
    being thrown away. `resume_run_id` is its single reviewer run, whose conversation a follow-up can carry on."""

    last_head_sha: str
    prior_rounds: int
    # The head the latest review that settled its threads (posted, or found nothing) was of; "" when no review did. Threads are classified
    # against the changes since then, which is further back than `last_head_sha` when the latest review never posted.
    thread_base_sha: str = ""
    # The findings of the latest review when it was never posted (stale, dry run), as that review recorded them.
    carried: tuple[dict[str, Any], ...] = ()
    # The agent run of that review's one reviewer (not a large pull request's group reviewers), when its conversation can be carried on.
    resume_run_id: int | None = None
    # Files the latest review did not read (its group reviewers were stopped or skipped because the PR was pushed to): they are in scope for
    # the next review whole, as in a first review, not only the changes since.
    unreviewed: tuple[str, ...] = ()
    # The one reviewer was stopped before it was done (the PR was pushed to): what it had read is in its conversation (`resume_run_id`), and
    # without that conversation the next review reads the whole diff.
    cut: bool = False
    # A re-review of the head this review was of: there is no interdiff, only what was said since.
    same_head: bool = False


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
    current_line: int | None = None  # `line` at the head; None for an outdated thread, where `line` is the original one
    code_now: str = ""  # the head's lines around `current_line`, numbered, when the message shows them
    now_lines: tuple[int, int] | None = None  # the first and last line of `code_now`

    def to_state(self) -> dict[str, Any]:
        return {
            "thread_id": self.thread_id,
            "root_comment_id": self.root_comment_id,
            "path": self.path,
            "line": self.line,
            "current_line": self.current_line,
            "now_lines": list(self.now_lines) if self.now_lines else None,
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

FOLLOWUP_RULES = """
Follow-up review rules (this PR was already reviewed at an earlier commit):
1. If there is a <threads_to_reconcile> block, reconcile every thread in it via `thread_updates` in Complete (with no such block there is
   nothing to reconcile and Complete takes no `thread_updates`):
   - If the anchored code changed and now fixes the issue: `resolve_fixed` with a 1-2 sentence matter-of-fact reply
     explaining what the new code does that resolves it. Never resolve a thread without verifying the fix in the code.
   - If the anchored code changed but does NOT fix the issue and the author did not reply: `leave_open` (stay silent;
     do not nag "still not fixed").
   - If the author replied: verify any factual claim against the tree. If the author is right, use `resolve_conceded`
     with a 1-sentence acknowledgement. If the defect still stands and `standing_firm_count` is 0, use
     `reply_standing_firm` once with the concrete failure scenario; if `standing_firm_count` >= 1, use `leave_open`.
2. If there is an <unposted_findings> block (findings of the earlier review that were never posted), check every one against the code now at the
   head, and answer each in `carried_updates` by its `ref`: `still_valid` (give its line in the current file if it moved), `fixed`
   (the new commits changed the code so the defect is gone) or `wrong` (it was mistaken, or the code around it shows it cannot happen).
   Read the code before you decide; a finding is not fixed because its line moved. These are posted as they stand: do not repeat
   them in `findings`.
3. Review new work in <incremental_diff> (or the full <diff> if `rebased="true"`):
   - Report only new substantiated defects in the incremental lines (unless a `blocker` was missed earlier).
   - Do NOT duplicate any finding already listed in <review_state>, <unposted_findings> or <existing_comments>.
   - Use FileDiff(path) or ReadFile(path) only when you need broader PR context beyond the interdiff.
   - Spend turns carefully: aim to finish in 4-6 turns.
"""

FOLLOWUP_SYSTEM_PROMPT = SYSTEM_PROMPT + FOLLOWUP_RULES

CUT_NOTE = (
    "Your review above was stopped before you finished (the pull request was pushed to), so parts of it may not have been read: read what "
    "you had not got to, as well as the new changes."
)

# Said to an agent whose own review of this pull request is in its conversation above (`build_followup_envelope(resume=True)`).
RESUME_INTRO = """<update>
This is the pull request you reviewed above, now at a newer state. What you read earlier may no longer be true: the files, the line
numbers and the diff you were shown are from the earlier head. Read again before you rely on any of it. Your tools now read the
current head. What changed since the earlier head is in the diff below, and the code at each open thread is shown with it
(<code_now>): read further only for what those do not show."""

RETRIGGER_INTRO = """<update>
The review above was asked for again on the same head, with nothing pushed since. Look again with fresh eyes: whatever was said
on the pull request since, and anything the first look missed or got wrong. Report new defects anywhere in the diff, not only
in new lines."""


def scope_of(interdiff: ReviewDiff | None, full: ReviewDiff, unreviewed: Sequence[str]) -> ReviewDiff | None:
    """What a follow-up review reads for new findings: the changes since the last review, and (whole, as the PR first stood) the files that
    review did not get to. None when there is no interdiff (the whole diff is read).

    Only files the PR itself changes: merging the base branch into the PR brings other people's changes into the interdiff, which were
    reviewed where they were made and could take no finding here (the gate anchors to the PR's diff)."""
    if interdiff is None:
        return None
    ours = {f.path for f in full.files}
    interdiff = ReviewDiff(
        base_sha=interdiff.base_sha,
        head_sha=interdiff.head_sha,
        files=[f for f in interdiff.files if f.path in ours],
        fmt=interdiff.fmt,
    )
    if not unreviewed:
        return interdiff
    wanted = set(unreviewed)
    files = [f for f in interdiff.files if f.path not in wanted] + [f for f in full.files if f.path in wanted]
    return ReviewDiff(base_sha=interdiff.base_sha, head_sha=interdiff.head_sha, files=files, fmt=interdiff.fmt)


def followup_turns(data: dict[str, Any]) -> int:
    """The turns a follow-up review may take: the usual few, and a couple more for each earlier finding it has to check against the code."""
    carried = len(cast(list[Any], cast(dict[str, Any], data.get("followup") or {}).get("carried") or []))
    return min(FOLLOWUP_MAX_TURNS + 2 * carried, FOLLOWUP_MAX_TURNS + 14)


def resume_start(s: Session, run_id: int, message: str, *, model: str) -> StageStart:
    """The start of a follow-up review that carries on an earlier review's conversation: its messages (the diff it was given, everything it
    read, its findings), then `message`, what has changed. It keeps the system prompt the conversation was had under, and (when the model is
    still the same) the model that answered it, so a provider that caches the start of a conversation can read it from cache."""
    run = s.get(AgentRun, run_id)
    if run is None:
        raise LookupError(f"the earlier review's agent run {run_id} is gone, so its conversation cannot be carried on")
    old = cast(dict[str, Any], json.loads(run.state_json))
    messages = [dict(m) for m in cast(list[dict[str, Any]], old.get("messages") or [])]
    state: dict[str, Any] = {"resumed_from": run_id}
    engine.cancel_summary(state, messages)  # a review that stopped on its summary turn is asked something else now
    messages.append({"role": "user", "content": message})
    if run.model == model:
        # Where the conversation had got to: the model it moved up to, and how large it is, so it does not go back to one it has outgrown.
        engine.carry_context(old, state)
        for key in (
            "restarts",
            "restart_spent",
            "restarted",
            "summarising",
        ):  # a follow-up is a new review, with its own restarts
            state.pop(key, None)
        if old.get("served_by"):
            state["served_by"] = old["served_by"]
    else:
        state["restart_results"] = old.get("restart_results") or []  # the earlier results stay readable
        for m in messages:  # no other model can take the earlier one's thinking
            thinking.drop(m)
    return StageStart(
        messages=messages,
        system_prompt=str(old.get("effective_system_prompt") or "") or None,
        state=state,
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


# What a review left in its pipeline run: `result.state` is how the post stage ended. These two kinds of ending left findings nobody was shown.
_UNPOSTED = ("stale", "dry_run")
# These ended with the review's threads settled on GitHub (the post stage ran its thread updates), whether or not it posted a review.
_SETTLED = ("posted", "clean", "all_held")
# A conversation longer than this is not carried on: the follow-up would re-read it every turn for little that is not in the findings. About
# 100k tokens; the median review is under half this and the longest seen was 600k characters (a large pull request's group reviewer).
RESUME_MAX_CHARS = 480_000


def _record(s: Session, row: PrReview) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """(the pipeline's data, its post result) of a review row that reached the end of its agent work, or None."""
    if row.pipeline_run_id is None:
        return None
    prun = s.get(PipelineRun, row.pipeline_run_id)
    if prun is None:
        return None
    try:
        data = cast(dict[str, Any], json.loads(prun.state_json or "{}").get("data") or {})
    except ValueError:
        return None
    review = data.get("review")
    result = data.get("result")
    if data.get("pinned") or not isinstance(review, dict) or not isinstance(result, dict):
        return None
    if cast(dict[str, Any], review).get("status") != "done":
        return None
    return data, cast(dict[str, Any], result)


def _reviewer_run(s: Session, row: PrReview, data: dict[str, Any]) -> int | None:
    """The one reviewer's agent run of a finished review, when its conversation is worth and able to be carried on: not a large pull request's
    group reviewers (their conversations are of parts of the diff), done, and not longer than `RESUME_MAX_CHARS`."""
    if data.get("large") or row.pipeline_run_id is None:
        return None
    run = s.scalar(
        select(AgentRun)
        .where(
            AgentRun.pipeline_run_id == row.pipeline_run_id, AgentRun.stage_name == "review", AgentRun.status == "done"
        )
        .order_by(AgentRun.id.desc())
    )
    if run is None or len(run.state_json or "") > RESUME_MAX_CHARS:
        return None
    return run.id


def find_prior_session(
    s: Session, repo: str, number: int, current_head: str, *, same_head: bool = False
) -> PriorSession | None:
    """The latest review of `repo#number` that finished its agent work on an earlier head (with `same_head`, on this one too: a re-review),
    with the review rounds before it. Whether it posted decides what it hands on: a posted review's open threads are on GitHub, an unposted
    one's findings are in the record (`carried`), and the latest review that settled its threads says what the changes are measured from."""
    rows = s.scalars(
        select(PrReview)
        .where(
            PrReview.repo == repo,
            PrReview.number == number,
            PrReview.status.in_(("done", "stale", "replaced")),
        )
        .order_by(PrReview.created.desc(), PrReview.id.desc())
    ).all()
    latest: tuple[PrReview, dict[str, Any], dict[str, Any]] | None = None
    thread_base = ""
    rounds = 0
    for row in rows:
        rec = _record(s, row)
        if rec is None:
            if row.pipeline_run_id is not None or row.status != "done":
                continue  # a review that never reached the end of its agent work has nothing to hand on
            rec = (
                {"head_sha": row.head_sha},
                {"state": "posted"},
            )  # a row made without a pipeline run (an old or hand-made one): taken as posted
        data, result = rec
        head = str(data.get("head_sha") or row.head_sha)
        state = str(result.get("state") or "")
        if state not in (*_SETTLED, *_UNPOSTED) or (head == current_head and not same_head):
            continue
        rounds += 1
        if latest is None:
            latest = (row, data, result)
        if not thread_base and state in _SETTLED:
            thread_base = head
    if latest is None:
        return None
    row, data, result = latest
    head = str(data.get("head_sha") or row.head_sha)
    carried: tuple[dict[str, Any], ...] = ()
    if str(result.get("state") or "") in _UNPOSTED:
        raw = cast(dict[str, Any], data.get("review") or {}).get("findings")
        carried = tuple(cast(list[dict[str, Any]], raw)) if isinstance(raw, list) else ()
    coverage = cast(dict[str, Any], data.get("coverage") or {})
    return PriorSession(
        last_head_sha=head,
        prior_rounds=rounds,
        unreviewed=tuple(str(p) for p in cast(list[Any], coverage.get("unreviewed") or [])),
        cut=bool(coverage.get("cut")),
        thread_base_sha=thread_base,
        carried=carried,
        resume_run_id=_reviewer_run(s, row, data),
        same_head=head == current_head,
    )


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


CODE_NOW_AROUND = 12  # lines shown each side of a thread's line at the head
CODE_NOW_MAX_CHARS = 16_000  # for all the threads of one review; a thread past it is read with a tool


def with_code_now(root: Path, candidates: Sequence[ThreadCandidate]) -> list[ThreadCandidate]:
    """Each thread to reconcile that still has a line at the head, with the code around it: the reviewer then need not find
    and read every anchor again, and `Complete` counts those lines as read."""
    out: list[ThreadCandidate] = []
    used = 0
    for c in candidates:
        shown = c
        if c.kind in ("code_changed", "replied") and c.current_line is not None:
            file = root / c.path
            if file.is_file() and file.resolve().is_relative_to(root.resolve()):
                lines = file.read_text(encoding="utf-8", errors="replace").split("\n")
                if lines and lines[-1] == "":
                    lines.pop()
                first = max(1, c.current_line - CODE_NOW_AROUND)
                last = min(len(lines), c.current_line + CODE_NOW_AROUND)
                block = "\n".join(f"{n:>6}  {clip(lines[n - 1])}" for n in range(first, last + 1))
                if first <= c.current_line <= last and used + len(block) <= CODE_NOW_MAX_CHARS:
                    used += len(block)
                    shown = dataclasses.replace(c, code_now=block, now_lines=(first, last))
        out.append(shown)
    return out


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
                current_line=t.line,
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


_THREAD_ALIASES = {"id": "thread_id", "note": "reply"}
_CARRIED_ALIASES = {"status": "verdict", "state": "verdict"}
_ACTION_ALIASES = {"fixed": "resolve_fixed", "resolve": "resolve_fixed", "resolved": "resolve_fixed"}


def _thread_entry(item: object) -> object:
    """A thread answer as reviewers write it: `id`, `note`, and `status: fixed` or `action: resolve` for `resolve_fixed`."""
    if not isinstance(item, dict):
        return item
    d = dict(cast(dict[str, Any], item))
    for short, full in _THREAD_ALIASES.items():
        if short in d:
            d.setdefault(full, d.pop(short))
    if "action" not in d and "status" in d:
        d["action"] = d.pop("status")
    d["action"] = _ACTION_ALIASES.get(str(d.get("action")), d.get("action"))
    if d["action"] is None:
        del d["action"]
    return d


def parse_thread_updates(raw: object) -> tuple[list[ThreadUpdate], list[str]]:
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        streaks.note_shape("thread_updates")
        return [], ["`thread_updates` must be a list."]
    updates: list[ThreadUpdate] = []
    problems: list[str] = []
    for n, item in enumerate(cast(list[Any], raw), start=1):
        try:
            updates.append(ThreadUpdate.model_validate(_thread_entry(item)))
        except ValidationError as e:
            streaks.note_invalid(e, "thread_updates", "*")
            # Every fault at once: one per refusal costs a turn for each.
            faults = "; ".join(f"{'.'.join(str(p) for p in f['loc'])}: {f['msg']}" for f in e.errors())
            problems.append(f"thread_update {n}: {faults}")
    return updates, problems


CARRIED_UPDATES_SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": "One entry per finding in <unposted_findings>, by its `ref`: whether it still holds at the current head.",
    "items": {
        "type": "object",
        "properties": {
            "ref": {"type": "integer", "description": "The `ref` of the finding in <unposted_findings>."},
            "verdict": {
                "type": "string",
                "enum": ["still_valid", "fixed", "wrong"],
                "description": "still_valid: the defect is in the code now; fixed: the new commits removed it; wrong: it was never a defect.",
            },
            "path": {
                "type": "string",
                "description": "For still_valid: the file's path at the new head, when the file was renamed.",
            },
            "line": {
                "type": "integer",
                "description": "For still_valid: its line in the new file, when it moved (a line the diff shows).",
            },
            "end_line": {
                "type": "integer",
                "description": "For still_valid: the last line of its range, when it moved.",
            },
            "note": {"type": "string", "description": "One sentence: what you read that decided it."},
        },
        "required": ["ref", "verdict", "note"],
    },
}

CARRIED_VERDICTS = ("still_valid", "fixed", "wrong")


def numbered(carried: Sequence[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """The carried findings by `ref` (1, 2, ...): the number the reviewer answers by. A group reviewer of a split follow-up is given only the
    refs of its own files, so every function that takes findings by ref takes this mapping, not a list."""
    return dict(enumerate(carried, start=1))


def _carried_entry(item: dict[str, Any]) -> dict[str, Any]:
    d = dict(item)
    for short, full in _CARRIED_ALIASES.items():
        if short in d:
            d.setdefault(full, d.pop(short))
    ref = d.get("ref")
    if isinstance(ref, str) and ref.strip().isascii() and ref.strip().isdigit():
        d["ref"] = int(ref)
    return d


def _carried_updates(raw: object) -> list[dict[str, Any]]:
    return (
        [_carried_entry(cast(dict[str, Any], x)) for x in cast(list[Any], raw) if isinstance(x, dict)]
        if isinstance(raw, list)
        else []
    )


def _place_carried(full_diff: ReviewDiff, carried: Mapping[int, dict[str, Any]], raw: object) -> None:
    """A finding still valid on a line its changed file's diff does not show, as `findings.place` treats a new one, in place:
    the nearest shown line when close, else about the file. Only for a line the reviewer gave: one left as it was is stale."""
    for item in cast(list[Any], raw) if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        entry = cast(dict[str, Any], item)
        u = _carried_entry(entry)
        ref, line = u.get("ref"), u.get("line")
        if u.get("verdict") != "still_valid" or not isinstance(ref, int) or ref not in carried:
            continue
        kept = apply_carried(carried[ref], u)
        target = full_diff.file(str(kept.get("path") or ""))
        if not isinstance(line, int) or target is None or not target.anchors or kept.get("file_level"):
            continue
        if line in target.anchors:
            continue
        at: int = line
        near = min(target.anchors, key=lambda n: (abs(n - at), n))
        entry.pop("end_line", None)
        if abs(near - at) > findings_mod.SNAP_LINES:
            entry["file_level"] = True
        else:
            entry["line"] = near


def carried_problems(full_diff: ReviewDiff, carried: Mapping[int, dict[str, Any]], raw: Any) -> list[str]:
    """What stops the carried findings' answers from being accepted: one answer per finding, and a kept finding on a line the diff shows."""
    if not carried:
        return []
    if raw is not None and not isinstance(raw, list):
        streaks.note_shape("carried_updates")
        return ["`carried_updates` must be a list."]
    _place_carried(full_diff, carried, cast(object, raw))
    updates = _carried_updates(cast(object, raw))
    problems: list[str] = []
    seen: set[int] = set()
    for n, u in enumerate(updates, start=1):
        ref = u.get("ref")
        if not isinstance(ref, int) or ref not in carried:
            problems.append(f"carried_update {n}: ref {ref!r} is not one of {sorted(carried)} in <unposted_findings>.")
            continue
        if ref in seen:
            problems.append(f"carried_update {n}: duplicate entry for ref {ref}.")
        seen.add(ref)
        if u.get("verdict") not in CARRIED_VERDICTS:
            problems.append(f"carried_update {n}: verdict must be one of {', '.join(CARRIED_VERDICTS)}.")
        if len(str(u.get("note") or "").strip()) < 5:
            problems.append(f"carried_update {n}: `note` says what you read that decided it.")
        if u.get("verdict") != "still_valid":
            continue
        kept = apply_carried(carried[ref], u)
        target = full_diff.file(str(kept.get("path") or ""))
        # A file the message budget elided has no anchors to check against: its answer is taken as given (the post stage still checks the line).
        if target is not None and (kept.get("file_level") or (target.elided is not None and not target.anchors)):
            continue
        if target is None or int(kept.get("line") or 0) not in target.anchors:
            problems.append(
                f"carried_update {n}: finding {ref} is at {kept.get('path')}:{kept.get('line')}, which the diff does not show. Give its "
                "current `line` (a line of the new file the diff shows), or answer `fixed` if the code that held it is gone."
            )
        end = kept.get("end_line")
        if (
            target is not None
            and end is not None
            and (int(end) < int(kept.get("line") or 0) or int(end) not in target.anchors)
        ):
            problems.append(
                f"carried_update {n}: end_line {end} is not a line the diff shows after line {kept.get('line')}."
            )
    missing = sorted(set(carried) - seen)
    if missing:
        problems.append(f"carried_updates missing entries for refs: {', '.join(map(str, missing))}.")
    return problems


def apply_carried(finding: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    """The carried finding as it stands now: as it was found, on the line the reviewer says it moved to."""
    kept = dict(finding)
    if isinstance(update.get("path"), str) and update["path"]:  # a renamed file
        kept["path"] = update["path"]
    if isinstance(update.get("line"), int):
        kept["line"] = update["line"]
        # A moved line takes its range with it; a range the reviewer did not restate no longer fits where it was.
        kept["end_line"] = None
    if isinstance(update.get("end_line"), int):
        kept["end_line"] = update["end_line"]
    if update.get("file_level") is True:
        kept["file_level"], kept["end_line"] = True, None
    return kept


def kept_carried(carried: Mapping[int, dict[str, Any]], raw: object) -> list[dict[str, Any]]:
    """The carried findings the review found still valid, in their original order, on their current lines."""
    kept: list[dict[str, Any]] = []
    for u in sorted(_carried_updates(raw), key=lambda u: int(u.get("ref") or 0)):
        ref = u.get("ref")
        if u.get("verdict") == "still_valid" and isinstance(ref, int) and 1 <= ref <= len(carried):
            kept.append(apply_carried(carried[ref], u))
    return kept


def _scope(full_diff: ReviewDiff, interdiff: ReviewDiff, args: dict[str, Any]) -> None:
    """Hold a follow-up's new findings, other than blockers, to the delta's lines, in place: one outside them goes to
    `out_of_scope`, kept in the record and not posted."""
    raw = args.get("findings")
    if not isinstance(raw, list):
        return
    kept: list[Any] = []
    outside: list[Any] = []
    for item in cast(list[Any], raw):
        found, problems = findings_mod.parse_findings([item])
        if problems or found[0].severity == "blocker" or full_diff.file(found[0].path) is None:
            kept.append(item)  # `gate` judges it against the whole diff
            continue
        findings_mod.place(full_diff, [item])
        placed = findings_mod.parse_findings([item])[0][0]
        inc = interdiff.file(placed.path)
        if inc is None or placed.file_level or placed.line not in inc.anchors:
            outside.append(item)
        else:
            kept.append(item)
    args["findings"] = kept
    if outside:
        args["out_of_scope"] = outside


def gate_followup(
    full_diff: ReviewDiff,
    interdiff: ReviewDiff | None,
    reconcile_ids: Sequence[str],
    args: dict[str, Any],
    carried: Mapping[int, dict[str, Any]] | None = None,
    *,
    max_findings: int | None = findings_mod.MAX_FINDINGS,
    threads: Mapping[str, str] | None = None,
) -> list[str]:
    """Completion gate for a follow-up review: validates new findings, thread reconciliation and the answers about carried findings."""
    if interdiff is not None and NEW_FINDINGS_SCOPE == "delta":
        _scope(full_diff, interdiff, args)
    problems = findings_mod.gate(full_diff, args, max_findings=max_findings)
    problems += carried_problems(full_diff, carried or {}, args.get("carried_updates"))
    expected = set(reconcile_ids)
    updates, u_problems = parse_thread_updates(args.get("thread_updates"))
    problems += u_problems
    seen: set[str] = set()
    valid = ", ".join(f"{i} ({threads[i]})" if threads and i in threads else i for i in reconcile_ids) or "none"
    for n, u in enumerate(updates, start=1):
        if u.thread_id not in expected:
            problems.append(
                f"thread_update {n}: unknown thread_id {u.thread_id!r} (not in <threads_to_reconcile>). Valid ids: {valid}."
            )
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


# What a claim is about: the file, and the line of the new head it is anchored to when one is known.
Claim = tuple[str, int | None]


def claimed_paths(
    args: Mapping[str, Any],
    threads: Mapping[str, str],
    carried: Mapping[int, Mapping[str, Any]],
    lines: Mapping[str, int] | None = None,
) -> dict[str, Claim]:
    """What a follow-up says it has checked on the new head: threads resolved as fixed, and carried findings called fixed or
    still valid. `lines`: each thread's line at the head (none for an outdated thread, whose line is from before)."""
    out: dict[str, Claim] = {}
    updates, _ = parse_thread_updates(args.get("thread_updates"))
    for u in updates:
        if u.action == "resolve_fixed" and u.thread_id in threads:
            out[f"thread {u.thread_id}"] = (threads[u.thread_id], (lines or {}).get(u.thread_id))
    for c in _carried_updates(args.get("carried_updates")):
        ref = c.get("ref")
        if c.get("verdict") in ("fixed", "still_valid") and isinstance(ref, int) and ref in carried:
            kept = apply_carried(dict(carried[ref]), c)
            line = None if kept.get("file_level") else kept.get("line")
            out[f"carried finding {ref}"] = (str(kept.get("path") or ""), line if isinstance(line, int) else None)
    return out


def _hunk_covers(text: str, line: int) -> bool:
    return any(
        start <= line < start + max(size, 1)
        for start, size in (
            (int(m[1]), int(m[2] or 1)) for m in re.finditer(r"(?m)^@@ -\S+ \+(\d+)(?:,(\d+))? @@", text)
        )
    )


def _page_of(path: str, text: str) -> str | None:
    """The part of a diff page that is this file's, or None."""
    lines = text.split("\n")
    mine: list[str] | None = None
    keep = False
    for row in lines:
        m = HEADER.match(row)
        if m is not None:
            keep = (m.group(3) or m.group(4)) == path
            if keep and mine is None:
                mine = []
        if keep and mine is not None:
            mine.append(row)
    return None if mine is None else "\n".join(mine)


def _read_of(name: str, args: Mapping[str, Any], text: str, path: str, line: int | None = None) -> bool:
    """Whether a successful call showed this file at the new head, and `line` of it when one is named: a listing, a read of
    the base, or a slice that stops short of the line does not."""
    named = json.dumps(args, ensure_ascii=False)
    at_head = args.get("at") in (None, "", "head") and not args.get("repo")
    if name == "ReadFile":
        if path not in named or not at_head:
            return False
        if line is None:
            return True
        windows = re.findall(rf"(?m)^{re.escape(path)} @ [^,\n]+, lines (\d+)-(\d+) of (\d+)$", text)
        if windows:  # past the end of a shortened file, reading to its end is reading what is left
            return any(int(a) <= line <= int(b) or (int(b) == int(n) < line) for a, b, n in windows)
        # `match` output: the lines it shows, numbered.
        matched = re.search(rf"(?m)^{re.escape(path)} @ ", text) is not None
        return matched and re.search(rf"(?m)^\s*{line}[:-] ", text) is not None
    if name == "FileDiff":
        if path not in named or not at_head:
            return False
        # The whole change to the file is a look at it wherever the fix went; a chosen slice has to reach the line.
        sliced = args.get("lines") not in (None, "") or args.get("since") or "[cut:" in text
        return line is None or not sliced or _hunk_covers(text, line)
    # A diff page and a directory grep name the file in their own headers and line prefixes. A mention in another file's
    # source text is not a look at this one.
    if name == "DiffPage":
        page = _page_of(path, text)
        return page is not None and (line is None or _hunk_covers(page, line))
    if name == "Grep" and at_head:
        # A list of files or of counts shows no line of any.
        number = r"\d+" if line is None else str(line)
        return re.search(rf"(?m)^{re.escape(path)}[:\-=]{number}[:\-=]", text) is not None
    return False


def sees(name: str, args: Mapping[str, Any], text: str, path: str) -> bool:
    """Whether a successful call showed any of this file's content at the head."""
    return _read_of(name, args, text, path)


def calls_of(s: Session, run_id: int) -> list[tuple[str, dict[str, Any], str, bool]]:
    """(tool, arguments, answer, failed) of each call of this run that has its answer, in order."""
    asked: dict[str, dict[str, Any]] = {}
    out: list[tuple[str, dict[str, Any], str, bool]] = []
    for ev in s.scalars(
        select(RunEvent)
        .where(RunEvent.run_id == run_id, RunEvent.kind.in_(("tool_call", "tool_result")))
        .order_by(RunEvent.id)
    ):
        payload = cast(dict[str, Any], json.loads(ev.payload_json))
        if ev.kind == "tool_call":
            asked[str(payload.get("id"))] = cast(dict[str, Any], payload.get("arguments") or {})
        else:
            args = asked.get(str(payload.get("id")), {})
            text = str(payload.get("read_text") or payload.get("text") or "")
            out.append((str(payload.get("name")), args, text, bool(payload.get("is_error"))))
    return out


def unread_claims(
    s: Session, run_id: int, claims: Mapping[str, Claim], shown: Mapping[str, frozenset[int]]
) -> list[str]:
    """The claims about a place this run never read. A resumed conversation holds the earlier head's reads, which are not this
    run's events, so they do not count. `shown`: the new lines of each file that the run's first message holds."""
    wanted = {
        (path, line)
        for path, line in claims.values()
        if path and not (path in shown and (line is None or line in shown[path]))
    }
    if not wanted:
        return []
    for name, args, text, failed in calls_of(s, run_id):
        if not failed:
            wanted = {(path, line) for path, line in wanted if not _read_of(name, args, text, path, line)}
    out: list[str] = []
    for what, (path, line) in claims.items():
        if (path, line) not in wanted:
            continue
        where = path if line is None else f"line {line} of {path}"
        how = (
            "ReadFile or FileDiff"
            if line is None
            else f'ReadFile path="{path}" lines="{max(1, line - 20)}-{line + 20}", or FileDiff; if the code moved, give its `line`'
        )
        out.append(f"{what}: you have not read {where} at the new head in this run. Read it ({how}), then decide.")
    if len(out) > 1:
        reads = [
            {"path": path} if line is None else {"path": path, "lines": f"{max(1, line - 20)}-{line + 20}"}
            for path, line in claims.values()
            if (path, line) in wanted
        ]
        out.append(f"One call reads them all: ReadFile reads={json.dumps(reads)}")
    return out


UNREAD_MARK = "at the new head in this run. Read it ("
KEPT_NOTE = (
    "Your answers are kept: after reading, call Complete with `status` and `summary` only. Pass `findings`, "
    "`thread_updates` or `carried_updates` only to replace what you sent."
)
_KEPT = ("findings", "thread_updates", "carried_updates", "summary")


def with_kept(s: Session, run_id: int, args: dict[str, Any]) -> dict[str, Any]:
    """`args` of a `Complete`, with what it leaves out taken from the calls refused since one was refused for not having
    read: asking a model to write the whole ending again cost as much as the review's answer."""
    kept: dict[str, Any] = {}
    for name, sent, text, failed in calls_of(s, run_id):
        if name == "Complete" and failed and (kept or UNREAD_MARK in text):
            kept.update({k: sent[k] for k in _KEPT if k in sent})
    return {**kept, **args}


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
    resume: bool = False,
    carried: Mapping[int, dict[str, Any]] | None = None,
    scope_blocks: Sequence[str] | None = None,
) -> str:
    """Compact token-efficient envelope for a follow-up review. A group reviewer of a split follow-up is given its own share: `carried` (its
    refs only), the `candidates` of its files, and `scope_blocks` (its files and the first page of their diff) in place of the whole diff. With `resume` the agent's own review of the earlier state is in its
    conversation, so what it is given is only what changed: the update, the earlier findings to check, the threads and the diff since."""
    n = nonce or secrets.token_hex(6)
    carried = numbered(prior.carried) if carried is None else carried
    active_diff = interdiff if (interdiff is not None and not rebased) else full_diff
    if resume:
        parts = [
            RETRIGGER_INTRO if prior.same_head else RESUME_INTRO,
            *([CUT_NOTE] if prior.cut else []),
            f"Head SHA: {full_diff.head_sha}",
            f"Earlier review: {prior.last_head_sha} (round {prior.prior_rounds + 1}, rebased={'true' if rebased else 'false'})",
            f"Files in scope: {len(active_diff.files)} (PR total: {len(full_diff.files)})",
            "</update>",
            "<followup_rules>",
            FOLLOWUP_RULES.strip(),
            "</followup_rules>",
        ]
    else:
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

    mark = len(parts)  # the findings and threads to answer go here, ahead of the diff: a prompt cut short loses its end
    scope_text = [
        "<scope>",
        *(
            [
                "These files were not read by the earlier review (it was stopped), so they are shown whole, as the pull request changes "
                f"them, not as changes since: {', '.join(prior.unreviewed)}."
            ]
            if prior.unreviewed
            else []
        ),
        f"This PR was previously reviewed at {prior.last_head_sha[:8]}. "
        + (
            "New findings may be on any line of the diff, with the new changes first."
            if NEW_FINDINGS_SCOPE == "anywhere"
            else "Only the new changes (the diff shown) are in scope for new findings (use FileDiff or ReadFile if you need broader PR context)."
        ),
        "</scope>",
    ]
    if scope_blocks is not None:
        if interdiff is not None and not rebased and not prior.same_head:
            parts += scope_text
        parts += list(scope_blocks)
    elif prior.same_head:
        # Nothing was pushed: the diff is the one already read, so it is not sent again; findings may be anywhere in it.
        parts += ["<scope>", "No new commits. New findings may be on any line of the diff you reviewed.", "</scope>"]
        if not resume:
            parts += [
                "<changed_files>",
                full_diff.changed_files_block(),
                "</changed_files>",
                f'<diff format="{full_diff.fmt}">',
                full_diff.render().rstrip("\n"),
                "</diff>",
            ]
    elif interdiff is not None and not rebased:
        parts += [
            *scope_text,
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

    diffs = len(parts)
    if carried:
        rows = [
            "\n".join(
                [
                    f'<finding ref="{i}" at="{c.get("path")}:{c.get("line")}" severity="{c.get("severity")}" '
                    f'category="{c.get("category")}" confidence="{c.get("confidence", "medium")}">',
                    f"{c.get('title')}",
                    f"{c.get('body')}",
                    f"Evidence: {c.get('evidence')}",
                    "</finding>",
                ]
            )
            for i, c in carried.items()
        ]
        parts += [
            f'<unposted_findings found_at="{prior.last_head_sha}">',
            f"The earlier review's findings below were never posted (the pull request was pushed to, or the review was a dry run). "
            f"Their lines are from {prior.last_head_sha[:8]}; the current head is {full_diff.head_sha[:8]}.",
            "\n\n".join(rows),
            "</unposted_findings>",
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
            if c.code_now:
                lines.append(f'<code_now path="{c.path}" at="head">\n{c.code_now}\n</code_now>')
            lines.append("</thread_to_reconcile>")
            blocks.append("\n".join(lines))
        parts += [
            "<threads_to_reconcile>",
            _external(n, "\n\n".join(blocks)),
            "</threads_to_reconcile>",
        ]
    parts[mark:] = parts[diffs:] + parts[mark:diffs]
    anchored = dict.fromkeys(
        [c.path for c in to_reconcile] + [str(c.get("path")) for c in carried.values() if c.get("path")]
    )
    if anchored:
        parts.append(
            "Before you call a thread or an earlier finding fixed (or a finding still valid), read its file at this head in this run "
            f"(ReadFile or FileDiff), unless this message shows its lines (the diff or <code_now>); Complete refuses otherwise. Files: {', '.join(anchored)}."
        )

    if issue_comments:
        recent_ic = "\n".join(f"{ic.author or 'unknown'}: {_clip(ic.body, 300)}" for ic in issue_comments[-5:])
        parts += ["<recent_conversation>", _external(n, recent_ic), "</recent_conversation>"]

    asks: list[str] = []
    if carried:
        asks.append("answer every finding in <unposted_findings> in `carried_updates`")
    if to_reconcile:
        asks.append("reconcile every thread in <threads_to_reconcile> via `thread_updates`")
    asks.append("report any new defects in `findings`")
    todo = f"{', '.join(asks[:-1])} and {asks[-1]}" if len(asks) > 1 else asks[0]
    parts.append(f"{todo[0].upper()}{todo[1:]}, then finish with Complete.")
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
    # Those of `rewrites` whose reply reached GitHub: what is recorded as changed on the way out.
    delivered: list[Rewrite] = field(default_factory=_empty_rewrites)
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
                res.delivered += changes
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
