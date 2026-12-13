"""Review profiles: named settings of how much one review spends and how much it may post.

`normal` is the product (one pass, up to 15 comments). `extended` is two independent passes pooled and no limit on comments, for about twice the cost: each part raised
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
    # A diff over this many characters is split between reviewers instead of read (twice): 0, never, in both profiles. 18000 was measured as the
    # same recall as two passes at a quarter to a third more turns (docs/review.md, "Mid-size pull requests"), so no profile uses it.
    split_chars: int = 0


PROFILES: dict[str, Profile] = {
    "normal": Profile(passes=1, max_comments=DEFAULT_MAX_COMMENTS, large_max_comments=DEFAULT_LARGE_MAX_COMMENTS),
    "extended": Profile(passes=2, max_comments=None, large_max_comments=None),
}


def profile(name: str) -> Profile:
    try:
        return PROFILES[name]
    except KeyError:
        raise ValueError(f"unknown review profile {name!r}: use one of {', '.join(PROFILES)}") from None
