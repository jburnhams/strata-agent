"""What the poller shows on a PR while it reviews it: a 👀 reaction and one conversation comment it edits as the review goes, then rewrites
with the outcome. Everything here is best effort: a GitHub error is logged and never fails or slows the review itself."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from strata_python.http import HttpError

from strataagent.review.github import ReviewGitHub
from strataagent.tools import ToolContext, ToolResult, ToolSpec

log = logging.getLogger(__name__)

MARKER = "<!-- strata-agent-review-status -->"
MIN_GAP_S = 20.0  # progress edits are spaced out: a review makes a tool call every few seconds


@dataclass
class ReviewStatus:
    gh: ReviewGitHub
    repo: str
    number: int
    head_sha: str
    model: str
    clock: Callable[[], float] = time.monotonic
    calls: int = 0
    _last_edit: float = field(default=0.0, init=False)

    def _write(self, text: str) -> None:
        try:
            self.gh.upsert_comment(self.repo, self.number, MARKER, f"{MARKER}\n{text}")
        except (HttpError, KeyError, ValueError) as e:  # the comment is a courtesy
            log.warning("could not write the review status on %s#%s: %s", self.repo, self.number, e)

    @property
    def _head(self) -> str:
        return f"`{self.head_sha[:8]}`"

    def start(self) -> None:
        try:
            self.gh.add_eyes(self.repo, self.number)
        except HttpError as e:
            log.warning("could not react to %s#%s: %s", self.repo, self.number, e)
        self._last_edit = self.clock()
        self._write(f"👀 Reviewing {self._head} (automated, {self.model}). Reading the diff.")

    def tool_used(self, name: str, args: dict[str, Any]) -> None:
        self.calls += 1
        if self.clock() - self._last_edit < MIN_GAP_S:
            return
        self._last_edit = self.clock()
        target = str(args.get("path") or args.get("pattern") or "")[:80]
        latest = f" Latest: {name} {target}".rstrip()
        self._write(f"👀 Reviewing {self._head} (automated, {self.model}). {self.calls} tool calls so far.{latest}")

    def finish(self, status: str, detail: str, findings: int, posted: int) -> None:
        """Rewrite the comment with the outcome and take the 👀 off."""
        head = self._head
        if status == "done" and posted:
            text = f"Reviewed {head} (automated, {self.model}): {posted} comment{'s' if posted != 1 else ''} posted in the review above."
        elif status == "done":
            text = f"Reviewed {head} (automated, {self.model}): nothing to post" + (
                f" ({findings} finding(s) held back)." if findings else "."
            )
        elif status in ("skipped", "stale"):
            text = f"Not reviewed {head}: {detail or status}."
        else:
            text = f"The review of {head} did not finish ({detail[:200] or status})."
            if "infra_failure" in detail:
                text += " It will be tried again."
        self._write(text)
        try:
            self.gh.remove_eyes(self.repo, self.number)
        except HttpError as e:
            log.warning("could not remove the reaction on %s#%s: %s", self.repo, self.number, e)


def watch_tools(tools: list[ToolSpec], status: ReviewStatus) -> list[ToolSpec]:
    """The same tools, each reporting its use to the status after it ran."""

    def wrap(spec: ToolSpec) -> ToolSpec:
        inner = spec.handler

        def handler(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
            result = inner(ctx, args)
            status.tool_used(spec.name, args)
            return result

        return ToolSpec(
            name=spec.name,
            description=spec.description,
            parameters=spec.parameters,
            handler=handler,
            use=spec.use,
            aliases=spec.aliases,
            read_only=spec.read_only,
            no_spill=spec.no_spill,
            follows_mcp_tasks=spec.follows_mcp_tasks,
            allow_on_final_turn=spec.allow_on_final_turn,
            admission=spec.admission,
        )

    return [wrap(t) for t in tools]
