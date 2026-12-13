"""Review options: what a review does beyond the single pass that `pipeline.py` describes, and the named sets of them that
ReviewBench compares (agent-design `data/hypotheses/HYP-REVIEW-*.yaml`, `spec/eval.md` Suite 3).

Everything here is off by default. An option becomes a default only when its arm beat the baseline on recall (paired over the same
pull requests) and, among arms within noise of the best recall, cost the least (`docs/review-prompt-changes.md`, `docs/progress.md`).
`review bench --arm NAME` picks one of `ARMS`; the product reviews with `DEFAULT`."""

from dataclasses import dataclass, field, replace
from typing import Literal

SecondLook = Literal["none", "generic", "coverage"]
Seed = Literal["off", "count", "idf8", "idf"]
LargeMode = Literal["gate", "single", "paged", "paged-risk", "partition"]
Partition = Literal["contiguous", "directory", "linked"]
Roles = Literal["generalist", "global", "global-generic", "grid"]
Regroup = Literal["chunk", "proximity", "contract"]


@dataclass(frozen=True)
class ReviewOptions:
    """One review's configuration. Frozen so an arm cannot be changed by the run that uses it."""

    # Tools beside Definition (HYP-REVIEW-BASE-READ, HYP-REVIEW-SYMBOL-REFERENCES).
    base_read: bool = False
    references: bool = False
    # Unchanged files that mention distinctive names of the diff, put in the first message (HYP-REVIEW-RARE-NAME-CONTEXT):
    # `count` orders candidates by how many names match (the control), `idf8` ignores a name found in more than eight files and
    # weights the rest by 1/files, `idf` weights without the cutoff.
    seed: Seed = "off"
    # Independent passes pooled and deduplicated (HYP-REVIEW-REPEATED-DISCOVERY), and a second look after the first pass
    # (HYP-REVIEW-COVERAGE-PROMPT): `generic` asks again, `coverage` names the changed files the first pass never opened.
    passes: int = 1
    second_look: SecondLook = "none"
    # Candidates the post stage holds for low confidence, looked at again by a fresh reviewer (HYP-REVIEW-APPEAL).
    appeal: bool = False
    # A conditional version check in the prompt (HYP-REVIEW-VERSION-EVIDENCE) and a tool that runs one existing test (HYP-REVIEW-FOCUSED-TEST).
    version_evidence: bool = False
    run_test: bool = False
    # Pull requests over the size gate (HYP-REVIEW-LARGE-*). `gate` skips them (the product today); `single` is one reviewer over the diff
    # fitted to the existing character budget; `paged` and `paged-risk` are one reviewer reading the whole diff a page at a time, in patch
    # order or riskiest files first; `partition` splits the files into groups, each with its own reviewer.
    large: LargeMode = "gate"
    partition: Partition = "contiguous"
    roles: Roles = "generalist"
    regroup: Regroup = "proximity"
    # Characters of diff a reviewer is given in its first message, and the most groups one pull request is split into.
    page_chars: int = 60_000
    # A pull request under the size gate whose diff is longer than this many characters is also read by the large mode (0: only over the gate).
    # To measure where paging or partitioning starts to pay: the groups are about `page_chars` each.
    size_floor: int = 0
    max_groups: int = 8
    # What the post stage posts per review; the pooled arms keep their whole candidate list for a replay at another cap.
    max_comments: int = 10
    # A repository review guide built from the PR's base tree (HYP-REVIEW-REPO-GUIDE): the variant names a folder of guides under
    # `STRATA_REVIEW_GUIDE_DIR`, one file per repository and base commit (`review/guide.py`). Empty: no guide.
    guide: str = ""
    notes: str = field(default="", compare=False)


DEFAULT = ReviewOptions()


# The guide prompts compared (`scripts/review_guides.py` builds them): `none-index` and `excerpts` are the deterministic controls.
GUIDE_VARIANTS = ("index", "excerpts", "conventions", "risks", "coupling")


def _arms() -> dict[str, ReviewOptions]:
    d = DEFAULT
    arms: dict[str, ReviewOptions] = {
        "base": d,
        # Small pull requests.
        "second-generic": replace(d, second_look="generic"),
        "second-coverage": replace(d, second_look="coverage"),
        "repeat2": replace(d, passes=2),
        "repeat3": replace(d, passes=3),
        "references": replace(d, references=True),
        "base-read": replace(d, base_read=True),
        "seed-count": replace(d, seed="count"),
        "seed-idf8": replace(d, seed="idf8"),
        "seed-idf": replace(d, seed="idf"),
        "appeal": replace(d, appeal=True),
        "version": replace(d, version_evidence=True),
        "run-test": replace(d, run_test=True),
        # Large pull requests: every arm lifts the size gate, so each is measured on the PRs the gate skips.
        "large-single": replace(d, large="single"),
        "large-paged": replace(d, large="paged"),
        "large-paged-risk": replace(d, large="paged-risk"),
        "large-contiguous": replace(d, large="partition", partition="contiguous"),
        "large-directory": replace(d, large="partition", partition="directory"),
        "large-linked": replace(d, large="partition", partition="linked"),
    }
    for k in (15, 25, 40):
        arms[f"part-{k}k"] = replace(
            d, large="partition", partition="contiguous", page_chars=k * 1000, size_floor=k * 1000, max_comments=100
        )
        arms[f"paged-{k}k"] = replace(d, large="paged", page_chars=k * 1000, size_floor=k * 1000, max_comments=100)
    for part in ("contiguous", "directory", "linked"):
        arms[f"large-{part}-global"] = replace(d, large="partition", partition=part, roles="global")
        arms[f"large-{part}-global-generic"] = replace(d, large="partition", partition=part, roles="global-generic")
        arms[f"large-{part}-grid"] = replace(d, large="partition", partition=part, roles="grid")
    # The guide arms are uncapped (an eval reviewer has no finding cap); `guide-none` is their control.
    arms["guide-none"] = replace(d, max_comments=100)
    for v in GUIDE_VARIANTS:
        arms[f"guide-{v}"] = replace(d, guide=v, max_comments=100)
    return arms


ARMS: dict[str, ReviewOptions] = _arms()


def named(name: str) -> ReviewOptions:
    try:
        return replace(ARMS[name], notes=name)
    except KeyError:
        raise ValueError(f"unknown review arm {name!r}; known: {', '.join(sorted(ARMS))}") from None
