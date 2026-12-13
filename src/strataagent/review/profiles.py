"""Review profiles: named settings of how much one review spends and how much it may post.

`normal` is the product (one pass, up to 15 comments). `extended` is two independent passes pooled and no limit on comments, for about twice the cost (a diff over 18,000 characters is split between reviewers instead of read twice, `split_chars`): each part raised
recall on ReviewBench (agent-design `HYP-REVIEW-REPEATED-DISCOVERY`; docs/review-prompt-changes.md), the two together not yet measured as one run. For now only `review bench`
takes a profile; the poller and `review run` follow the settings (`review_passes`, `review_max_comments`)."""

from dataclasses import dataclass

from strataagent.review.pipeline import DEFAULT_LARGE_MAX_COMMENTS
from strataagent.review.post import DEFAULT_MAX_COMMENTS


@dataclass(frozen=True)
class Profile:
    passes: int
    max_comments: int | None  # None: no limit
    large_max_comments: int | None  # for a pull request over the size limits (review/large.py)
    split_chars: int = 0  # a diff over this many characters is split between reviewers instead of read twice (0: never)


# Where two passes give way to a split between reviewers: the size breakdown of ReviewBench's 57 small PRs (agent-design EVAL-REVIEWBENCH-PASSES).
EXTENDED_SPLIT_CHARS = 18_000

PROFILES: dict[str, Profile] = {
    "normal": Profile(passes=1, max_comments=DEFAULT_MAX_COMMENTS, large_max_comments=DEFAULT_LARGE_MAX_COMMENTS),
    "extended": Profile(passes=2, max_comments=None, large_max_comments=None, split_chars=EXTENDED_SPLIT_CHARS),
}


def profile(name: str) -> Profile:
    try:
        return PROFILES[name]
    except KeyError:
        raise ValueError(f"unknown review profile {name!r}: use one of {', '.join(PROFILES)}") from None
