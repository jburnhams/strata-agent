"""Building a `ReviewRuntime` from settings and the environment, for the CLI and the poller."""

import dataclasses
import os
from pathlib import Path

from strataagent import settings
from strataagent.review import policy, profiles
from strataagent.review.config import load_config
from strataagent.review.diff import DiffFormat
from strataagent.review.github import ReviewGitHub
from strataagent.review.pipeline import ReviewRuntime


def workroot() -> Path:
    """Where checkouts go: under the app's home, next to the database, and removed when each review ends."""
    return Path(settings.SETTINGS.home()) / "review-work"


def make_runtime(
    *,
    post: bool | None = None,
    model: str | None = None,
    diff_format: DiffFormat | None = None,
    passes: int | None = None,
) -> ReviewRuntime:
    """The runtime for this machine. `GITHUB_TOKEN` (or `GH_TOKEN`) is read by the client; without it only public
    repositories can be read and nothing can be posted."""
    shares_opts = settings.review_tool_shares_options()
    reveal_opts = settings.review_tool_reveal_options()
    cope_opts = settings.review_context_cope_options()
    gh = ReviewGitHub(user_agent="strata-agent-review")
    options = tuple(policy.parse_options(settings.review_profile()))
    configured = ReviewRuntime(
        gh=gh,
        cfg=load_config(),
        workroot=workroot(),
        model=model or settings.review_model(),
        post_reviews=settings.review_post() if post is None else post,
        diff_format=diff_format or settings.review_diff_format(),
        details_url=settings.review_details_url(),
        profile="normal",
        profile_options=options,
        profile_weights=settings.review_profile_weights(),
        passes=settings.review_passes() if passes is None else passes,
        max_comments=settings.review_max_comments(),
        large_prs=settings.review_large(),
        auto_large=settings.review_auto_large(),
        auto_followup=settings.review_auto_followup(),
        effort_free=settings.review_effort_free(),
        effort_paid=settings.review_effort_paid(),
        requested_model="" if model else settings.review_requested_model(),  # `--model` is the caller's own choice
        large_max_comments=settings.review_large_max_comments(),
        report_findings=settings.review_report_findings(),
        compaction=settings.review_compaction(),
        split_chars=settings.review_split_chars(),
        tool_shares=shares_opts[0],
        tool_reveal=reveal_opts[0],
        tool_shares_alts=shares_opts if len(shares_opts) > 1 else [],
        tool_reveal_alts=reveal_opts if len(reveal_opts) > 1 else [],
        context_cope=cope_opts[0],
        context_cope_alts=cope_opts if len(cope_opts) > 1 else [],
        sandbox_engines=settings.review_sandbox_engines(),
        context_limits=settings.review_context_limits(),
        context_route=settings.review_context_route(),
    )
    normal = profiles.PROFILES["normal"]
    configured_normal = (
        configured.passes,
        configured.max_comments,
        configured.large_max_comments,
        configured.split_chars,
    )
    product_normal = (normal.passes, normal.max_comments, normal.large_max_comments, normal.split_chars)
    if options == ("normal",) and configured_normal != product_normal:
        # Existing pass/comment/split customizations are not a canonical named arm: preserve them and exclude them
        # from weighted evidence. Explicit extended or weighted selection intentionally uses the exact profile fields.
        return dataclasses.replace(configured, profile=None, profile_options=(), profile_weights=())
    return configured


def require_token_for_post(rt: ReviewRuntime) -> None:
    if rt.post_reviews and not rt.gh.token:
        raise ValueError("Posting needs a GitHub token: set GITHUB_TOKEN (or GH_TOKEN) in the environment.")


def parse_ref(ref: str) -> tuple[str, int]:
    """`owner/name#123` (or a github.com pull URL) as `("owner/name", 123)`."""
    text = ref.strip().removeprefix("https://github.com/")
    if "/pull/" in text:
        repo, _, rest = text.partition("/pull/")
        number = rest.split("/")[0]
    else:
        repo, _, number = text.partition("#")
    if repo.count("/") != 1 or not number.isdigit():
        raise ValueError(f"{ref!r} is not a pull request: use owner/name#123.")
    return repo, int(number)


def env_has_token() -> bool:
    return bool(os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"))
