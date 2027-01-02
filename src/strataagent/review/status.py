"""What the poller shows on a PR while it reviews it: a 👀 reaction and one conversation comment it edits as the review goes, then rewrites
with the outcome. Everything here is best effort: whatever goes wrong is logged and never fails the review. The calls are made on the
review's own thread (a progress edit is one request after the first write, at most every 20 s)."""

import dataclasses
import datetime
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, cast

from strataagent.acp_agents import is_agent_id, reviewer_label
from strataagent.review.github import ReviewGitHub
from strataagent.tools import ToolContext, ToolResult, ToolSpec

log = logging.getLogger(__name__)

MARKER = "<!-- strata-agent-review-status -->"
CHECK_NAME = "strata-agent review"  # the check run on the PR's Checks tab
MAX_ANNOTATIONS = 50  # GitHub accepts this many annotations in one create or update call
_LEVELS = {"blocker": "failure", "major": "warning", "minor": "notice"}  # a finding's severity as an annotation level


def annotation_level(severity: str) -> str:
    return _LEVELS.get(severity, "notice")


MIN_GAP_S = 20.0  # progress edits are spaced out: a review makes a tool call every few seconds


@dataclass
class Usage:
    """What the review's model calls took, by token type (from the run records), for the final comment."""

    tokens_in: int = 0
    tokens_out: int = 0
    cache_read: int = 0
    cache_write: int = 0
    cost_usd: float = 0.0
    list_cost_usd: float | None = None  # at the list price; None counts as cost_usd
    turns: int = 0
    models: str = ""  # the models that answered (a size group such as `small` is resolved to one)
    friction: str = ""  # `Errors (retries): tool ...` (review/friction.py); empty when it could not be counted
    effective_cost_usd: float | None = None  # what was paid, plans counted at their value; None while not known

    def line(self, seconds: float | None) -> str:
        """`tokens_in` is the whole prompt, so the cached parts are shown inside it, not beside it."""
        parts = [
            f"{self.tokens_in:,} input ({self.cache_read:,} cache read, {self.cache_write:,} cache write)",
            f"{self.tokens_out:,} output",
        ]
        listed = self.cost_usd if self.list_cost_usd is None else self.list_cost_usd
        answered = [m.strip() for m in self.models.split(",") if m.strip()]
        if self.cost_usd <= 0 and listed <= 0 and answered and all(is_agent_id(m) for m in answered):
            cost = "$0 (on a plan)"
        elif self.cost_usd <= 0 and listed <= 0:
            cost = "cost not reported"  # a model on a plan answers with no price
        elif abs(listed - self.cost_usd) < 1e-9:
            cost = _dollars(self.cost_usd)
        else:  # a freebie or discount: what was charged, and what the same review costs at the list price
            charged, at_list = _dollars(self.cost_usd), _dollars(listed)
            if charged == at_list:  # unequal but equal when rounded: say more, so the two do not read as the same
                charged, at_list = f"${self.cost_usd:.6f}", f"${listed:.6f}"
            cost = f"{charged} charged, {at_list} at list price"
        if (
            self.effective_cost_usd and abs(self.effective_cost_usd - self.cost_usd) > 1e-9
        ):  # a plan's use, not a charge
            cost += f", about {_dollars(self.effective_cost_usd)} paid"
        who = f" — {self.models}" if self.models else ""
        when = f" — {_duration(seconds)}" if seconds is not None else ""
        text = f"Tokens: {' · '.join(parts)} — {cost} — {self.turns} turn{'s' if self.turns != 1 else ''}{when}{who}"
        return f"{text}\n\n{self.friction}" if self.friction else text


def _dollars(usd: float) -> str:
    return f"${usd:.4f}" if usd < 0.1 else f"${usd:.2f}"


def _duration(seconds: float) -> str:
    whole = max(0, round(seconds))
    minutes, secs = divmod(whole, 60)
    return f"{minutes} min {secs} s" if minutes else f"{secs} s"


@dataclass
class ReviewStatus:
    gh: ReviewGitHub
    repo: str
    number: int
    head_sha: str
    model: str
    prior_head_sha: str = ""
    clock: Callable[[], float] = time.monotonic
    wall: Callable[[], datetime.datetime] = lambda: datetime.datetime.now(
        datetime.UTC
    )  # the time printed on each update
    calls: int = 0
    annotations_sent: int = field(default=0, init=False)  # how many a check run was written with
    details_base: str = ""  # this app's address as a reader reaches it (settings.review_details_url): '' for no links
    _last_edit: float = field(default=0.0, init=False)

    _comment_id: int = field(default=0, init=False)
    _check_id: int = field(default=0, init=False)
    _check_dead: bool = field(default=False, init=False)
    _run_id: int = field(default=0, init=False)
    _started: float | None = field(default=None, init=False)
    _followup_mode: str = field(default="", init=False)
    _waiting: bool = field(default=False, init=False)  # set by `not_reviewing` for a head that waits to be asked

    @property
    def by(self) -> str:
        """`automated, <model>`, or just `automated` where the model is not known yet (a head queued or skipped before its pull request was sized, with
        review_context_route on: the model is drawn once the size is known)."""
        return f"automated, {self.model}" if self.model else "automated"

    @property
    def tag(self) -> str:
        return f" ({self.model})" if self.model else ""

    @property
    def _upsert_marker(self) -> str:
        """Follow-up reviews get a new comment per head SHA so they appear at the bottom of the PR timeline
        without overwriting the earlier review's status comment, while retries/progress still edit in place."""
        if self._is_followup and self._waiting:
            return (
                "<!-- strata-agent-review-waiting -->"  # one comment for every push nobody asked about, not one a push
            )
        if self._is_followup:
            return f"<!-- strata-agent-review-head:{self.head_sha} -->"  # the whole SHA: two heads sharing a short prefix must not share a comment
        return MARKER

    def _write(self, text: str) -> bool:
        """Write the comment; True when it was written (False: logged, and the review goes on)."""
        prefix = f"{MARKER}\n{self._upsert_marker}" if self._is_followup else MARKER
        body = f"{prefix}\n{text}\n\n{self._stamp()}"
        try:
            if self._comment_id:  # after the first write an edit is one request
                self.gh.edit_comment(self.repo, self._comment_id, body)
            else:
                self._comment_id = self.gh.upsert_comment(self.repo, self.number, self._upsert_marker, body)
                self._waiting = False
        except Exception as e:  # the comment is a courtesy: nothing it hits may fail the review
            log.warning("could not write the review status on %s#%s: %s", self.repo, self.number, e)
            return False
        return True

    def _check(
        self,
        status: str,
        title: str,
        summary: str,
        *,
        conclusion: str = "",
        text: str = "",
        annotations: list[dict[str, Any]] | None = None,
        details_url: str = "",
    ) -> None:
        """Show the same on the PR's Checks tab: create the check run, or update it once there is one. Best effort like the comment, and
        switched off for the rest of the process after a 403: the app has no Checks permission (yet), and every call would fail the same."""
        if self.gh.checks_off or (self._check_dead and status == "in_progress"):
            return
        output: dict[str, Any] = {"title": title[:255]}
        if text:
            output["text"] = text[:65000]
        if annotations:
            output["annotations"] = annotations[:MAX_ANNOTATIONS]
            if len(annotations) > MAX_ANNOTATIONS:
                summary += f"\n\n{len(annotations) - MAX_ANNOTATIONS} more comments are in the review (a check shows 50 annotations)."
        output["summary"] = f"{summary[:64800]}\n\n{self._stamp()}"  # the stamp is last, whatever was added above
        try:
            if self._check_id:
                self.gh.update_check_run(
                    self.repo,
                    self._check_id,
                    status=status,
                    output=output,
                    conclusion=conclusion,
                    details_url=details_url,
                )
            else:
                self._close_orphans()  # an attempt that stopped without finishing leaves its check "in progress" for ever
                self._check_id = self.gh.create_check_run(
                    self.repo,
                    self.head_sha,
                    CHECK_NAME,
                    status=status,
                    output=output,
                    conclusion=conclusion,
                    details_url=details_url,
                )
            self.annotations_sent += len(output.get("annotations", []))
        except Exception as e:
            if "Resource not accessible by integration" in str(
                e
            ):  # the missing permission, not a rate limit (which is also a 403)
                self.gh.checks_off = True
                log.warning("the review app cannot write check runs (grant Checks: Read & write): %s", e)
            else:
                log.warning("could not write the check run on %s@%s: %s", self.repo, self.head_sha[:8], e)
                if not self._check_id and status == "in_progress":
                    self._check_dead = True  # a failed create may still have made the run: no more creates until the one that completes it

    def _stamp(self) -> str:
        """The line that ends every update: when the poller last wrote this status, so a status that has stopped changing is visibly stale."""
        return f"<sub>Updated {self.wall().astimezone(datetime.UTC):%Y-%m-%d %H:%M:%S} UTC</sub>"

    def _close_orphans(self) -> None:
        """Complete the earlier, never-finished check runs of this review on the same commit: a stopped pass (a kill, an expired token) cannot, and
        the Checks tab would show a review "in progress" long after a newer attempt took over. Best effort, and only before the first create."""
        try:
            for old in self.gh.open_check_runs(self.repo, self.head_sha, CHECK_NAME):
                self.gh.update_check_run(
                    self.repo,
                    old,
                    status="completed",
                    conclusion="neutral",
                    output={
                        "title": "Stopped before it finished",
                        "summary": "This attempt stopped without finishing; a newer attempt of the review took over.",
                    },
                )
        except Exception as e:
            log.warning("could not close earlier check runs on %s@%s: %s", self.repo, self.head_sha[:8], e)

    @property
    def _head(self) -> str:
        return f"`{self.head_sha[:8]}`"

    @property
    def _prior(self) -> str:
        return f"`{self.prior_head_sha[:8]}`"

    @property
    def _is_followup(self) -> bool:
        return bool(self.prior_head_sha)

    def start(self) -> None:
        try:
            self.gh.add_eyes(self.repo, self.number)
        except Exception as e:
            log.warning("could not react to %s#%s: %s", self.repo, self.number, e)
        self._last_edit = self._started = self.clock()
        if self._is_followup:
            self._write(
                f"👀 Follow-up review of {self._head} (since {self._prior}, {self.by}). "
                "Checking changes and open threads."
            )
            self._check(
                "in_progress",
                f"Follow-up review of {self.head_sha[:8]}",
                f"Automated follow-up review by strata-agent{self.tag} is checking the changes since {self._prior} and the open threads.",
            )
        else:
            self._write(f"👀 Reviewing {self._head} ({self.by}). Reading the diff.")
            self._check(
                "in_progress",
                f"Reviewing {self.head_sha[:8]}",
                f"Automated review by strata-agent{self.tag} is reading the diff.",
            )

    def followup_plan(
        self,
        *,
        rebased: bool,
        files: int,
        added: int,
        removed: int,
        threads_replied: int = 0,
        threads_changed: int = 0,
        prior_head_sha: str = "",
        carried: int = 0,
        resumed: bool = False,
        same_head: bool = False,
        reviewers: int = 1,
    ) -> None:
        """Record and publish how a follow-up review is running (incremental diff vs rebase fallback, plus thread count, the earlier review's
        findings it is checking, and whether it carries on that review's conversation)."""
        if prior_head_sha and not self.prior_head_sha:
            self.prior_head_sha = prior_head_sha
        if rebased:
            self._followup_mode = f"full diff after rebase from {self._prior}"
            scope = f"full diff after rebase/force-push since {self._prior} ({files} file{'s' if files != 1 else ''})"
        elif files > 0 and not same_head:
            self._followup_mode = f"incremental from {self._prior}"
            scope = (
                f"incremental diff `{self.prior_head_sha[:8]}..{self.head_sha[:8]}` "
                f"({files} file{'s' if files != 1 else ''}, +{added}/-{removed})"
            )
        elif same_head:
            self._followup_mode = "asked again on the same head"
            scope = f"asked again on the same head ({files} file{'s' if files != 1 else ''})"
        else:
            self._followup_mode = f"thread replies since {self._prior}"
            scope = f"no code changes since {self._prior}"
        total_threads = threads_replied + threads_changed
        if total_threads and rebased:
            # After a force-push every open thread reads as "code changed" (the diff cannot say which lines moved): the count is, but not the split.
            threads_part = f"reconciling {total_threads} open thread{'s' if total_threads != 1 else ''} against the rewritten history"
        elif total_threads:
            reasons: list[str] = []
            if threads_replied:
                reasons.append(f"{threads_replied} replied")
            if threads_changed:
                reasons.append(f"{threads_changed} code changed")
            threads_part = (
                f"reconciling {total_threads} open thread{'s' if total_threads != 1 else ''} ({', '.join(reasons)})"
            )
        else:
            threads_part = "no open threads to reconcile"
        if carried:
            threads_part += f"; checking {carried} finding{'s' if carried != 1 else ''} of the earlier review that {'was' if carried == 1 else 'were'} never posted"
        if resumed:
            threads_part += "; carrying on the earlier review's conversation"
        if reviewers > 1:
            threads_part += f"; split between {reviewers} reviewers"
        self._last_edit = self.clock()
        self._write(f"👀 Follow-up review of {self._head} ({self.by}): {scope}; {threads_part}.")
        self._check("in_progress", f"Follow-up review of {self.head_sha[:8]}", f"{scope}; {threads_part}.")

    def _live_url(self) -> str:
        """The review agent's run page, once the agent run exists (its first tool call tells us which run it is): a reader can follow the
        review there while it runs, and read the transcript afterwards."""
        return f"{self.details_base}/runs/{self._run_id}" if self.details_base and self._run_id else ""

    def tool_used(self, name: str, args: dict[str, Any], run_id: int = 0) -> None:
        self.calls += 1
        first_link = bool(run_id) and not self._run_id and bool(self.details_base)
        if run_id:
            self._run_id = run_id
        if not first_link and self.clock() - self._last_edit < MIN_GAP_S:
            return  # the first time the run is known the link goes up at once, whatever the gap
        self._last_edit = self.clock()
        target = str(args.get("path") or args.get("pattern") or "")[:80]
        latest = f" Latest: {name} {target}".rstrip()
        url = self._live_url()
        link = f"\n\n[Follow the review: transcript, tokens and events]({url})" if url else ""
        if self._is_followup:
            mode = self._followup_mode or f"since {self._prior}"
            self._write(
                f"👀 Follow-up review of {self._head} ({mode}, {self.by}). "
                f"{self.calls} tool calls so far.{latest}{link}"
            )
            title = f"Follow-up review of {self.head_sha[:8]}"
        else:
            self._write(f"👀 Reviewing {self._head} ({self.by}). {self.calls} tool calls so far.{latest}{link}")
            title = f"Reviewing {self.head_sha[:8]}"
        self._check("in_progress", title, f"{self.calls} tool calls so far.{latest}", details_url=url)

    def queued(self, ahead: int) -> bool:
        """The PR is in the review queue: say so, so a PR the poller has seen is never silent while it waits for a free slot. The head is
        the one seen now; the review is of whichever head the PR has when it is taken."""
        where = "it is next" if ahead <= 0 else f"{ahead} PR{'s' if ahead != 1 else ''} ahead of it"
        text = (
            f"⏳ Queued for review ({self._head} now; {where}). "
            "A free reviewer takes it and reviews the latest head at that point."
        )
        return self._write(text)

    def not_reviewing(self, reason: str) -> bool:
        """The PR was seen and will not be reviewed (yet): say so in the status comment, so a PR the poller has looked at is never silent."""
        why = reason.rstrip(".")
        self._waiting = "run on request only" in reason
        if reason == "a draft":
            why = "it is a draft; it will be reviewed once it is marked ready for review"
        elif reason == "authored by a bot":
            why = "it is authored by a bot"
        elif reason == "from a fork":
            why = "it comes from a fork (a review runs checks on the code)"
        elif reason.startswith("head committed before the review start"):
            why = "its latest commit is from before automatic review started; a new push will be reviewed"
        elif reason.startswith("the PR is "):
            why = reason.replace("the PR is", "it is", 1)
        if self._is_followup:
            text = f"Not running follow-up review of {self._head} (since {self._prior}, automated): {why}."
        else:
            text = f"Not reviewing {self._head} (automated): {why}."
        written = self._write(text)
        summary = (
            f"Not running a follow-up review of {self.head_sha[:8]}: {why}."
            if self._is_followup
            else f"Not reviewing {self.head_sha[:8]}: {why}."
        )
        self._check("completed", "Not reviewing", summary, conclusion="skipped")
        self._clear_eyes()  # a crashed earlier attempt at this PR may have left its 👀
        return written

    def _clear_eyes(self) -> None:
        try:
            self.gh.remove_eyes(self.repo, self.number)
        except Exception as e:
            log.warning("could not remove the reaction on %s#%s: %s", self.repo, self.number, e)

    def finish(
        self,
        status: str,
        detail: str,
        findings: int,
        posted: int,
        usage: Usage | None = None,
        *,
        threads_resolved: int = 0,
        threads_replied: int = 0,
        result: dict[str, Any] | None = None,
        details_url: str = "",
        detail_passes: int = 0,
        retry_pending: bool = True,
    ) -> bool:
        """Rewrite the comment with the outcome (and what the review took, when it ran) and take the 👀 off."""
        if usage is not None:
            self.model = reviewer_label(self.model, usage.models.split(", "))
        head = self._head
        thread_parts: list[str] = []
        if threads_resolved:
            thread_parts.append(f"{threads_resolved} thread{'s' if threads_resolved != 1 else ''} resolved")
        if threads_replied:
            thread_parts.append(f"{threads_replied} thread repl{'ies' if threads_replied != 1 else 'y'}")
        thread_tail = f" ({', '.join(thread_parts)})" if thread_parts else ""
        if self._is_followup:
            mode = self._followup_mode or f"since {self._prior}"
            if status == "done" and posted:
                text = (
                    f"Follow-up review of {head} ({mode}, {self.by}): "
                    f"{posted} comment{'s' if posted != 1 else ''} posted in the review above{thread_tail}."
                )
            elif status == "done" and thread_parts:
                text = f"Follow-up review of {head} ({mode}, {self.by}): {', '.join(thread_parts)}; no new comments."
            elif status == "done":
                text = f"Follow-up review of {head} ({mode}, {self.by}): nothing to post" + (
                    f" ({findings} finding(s) held back)." if findings else "."
                )
            elif status in ("skipped", "stale"):
                text = f"No follow-up review of {head} (since {self._prior}, automated): {detail or status}."
            else:
                text = (
                    f"The follow-up review of {head} (since {self._prior}) did not finish ({detail[:200] or status})."
                )
                if "infra_failure" in detail:
                    text += _OUTAGE_RETRY if retry_pending else _OUTAGE_GAVE_UP
        else:
            if status == "done" and posted:
                text = f"Reviewed {head} ({self.by}): {posted} comment{'s' if posted != 1 else ''} posted in the review above{thread_tail}."
            elif status == "done" and thread_parts:
                text = f"Reviewed {head} ({self.by}): {', '.join(thread_parts)}; no new comments."
            elif status == "done":
                text = f"Reviewed {head} ({self.by}): nothing to post" + (
                    f" ({findings} finding(s) held back)." if findings else "."
                )
            elif status == "stale" and detail.startswith("PR is now open"):
                text = f"Not reviewed {head}: {detail}. The newer head is reviewed by the next poll; this comment is updated then."
            elif status in ("skipped", "stale"):
                text = f"Not reviewed {head}: {detail if detail not in ('', 'stale') else 'the PR moved on'}."
            else:
                text = f"The review of {head} did not finish ({detail[:200] or status})."
                if "infra_failure" in detail:
                    text += _OUTAGE_RETRY if retry_pending else _OUTAGE_GAVE_UP
        if usage is not None and usage.turns:
            took = None if self._started is None else self.clock() - self._started  # no duration when start() never ran
            text += f"\n\n{usage.line(took)}"
        details_url = details_url or self._live_url()  # the run the first tool call named, when the caller has none
        if details_url:
            first = f" (the first of {detail_passes} passes)" if detail_passes > 1 else ""
            text += f"\n\n[Run details{first}: transcript, tokens and events]({details_url})"
        written = self._write(text)
        self._finish_check(status, detail, findings, posted, text, result or {}, details_url)
        self._clear_eyes()
        return written

    def _finish_check(
        self,
        status: str,
        detail: str,
        findings: int,
        posted: int,
        text: str,
        result: dict[str, Any],
        details_url: str = "",
    ) -> None:
        """Complete the check run. Never `failure`: a review is advice, and a red check would hold up a merge; findings are `neutral` with
        annotations on their lines, a clean review is `success`, and a head that was not reviewed is `skipped`. `details_url` is the
        check's "Details" link."""
        head = self.head_sha[:8]
        raw: list[Any] = cast(list[Any], result.get("annotations") or [])
        annotations: list[dict[str, Any]] = [cast(dict[str, Any], a) for a in raw if isinstance(a, dict)]
        body = str(result.get("body") or "")
        if status == "done" and posted:
            title, conclusion = f"{posted} comment{'s' if posted != 1 else ''} on {head}", "neutral"
        elif status == "done" and not findings:
            title, conclusion = f"Nothing to flag on {head}", "success"
        elif status == "done":
            title, conclusion = f"{findings} finding{'s' if findings != 1 else ''} held back on {head}", "neutral"
        elif status in ("skipped", "stale"):
            title, conclusion = "Not reviewed", "skipped"
        else:
            title, conclusion = f"Review of {head} did not finish", "neutral"
        self._check(
            "completed",
            title,
            text,
            conclusion=conclusion,
            text=body if status == "done" else "",
            annotations=annotations if status == "done" and posted else None,
            details_url=details_url,
        )


# The poller asks again for a review lost to a model-service outage only `dispatcher.INFRA_RETRIES` times; after that nobody does, so the comment says so.
_OUTAGE_RETRY = " It will be tried again."
_OUTAGE_GAVE_UP = " It was tried again and still could not finish for lack of a service it depends on; run it again from the Reviews page or mention this bot with `re-review` in a comment."


def watch_tools(tools: list[ToolSpec], status: ReviewStatus) -> list[ToolSpec]:
    """The same tools, each reporting its use to the status after it ran."""

    def wrap(spec: ToolSpec) -> ToolSpec:
        inner = spec.handler

        def handler(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
            result = inner(ctx, args)
            status.tool_used(spec.name, args, int(getattr(ctx, "run_id", 0) or 0))
            return result

        return dataclasses.replace(spec, handler=handler)

    return [wrap(t) for t in tools]
