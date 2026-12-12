"""More than one independent pass over a pull request: pooling what the passes found.

ReviewBench (agent-design `data/hypotheses/HYP-REVIEW-REPEATED-DISCOVERY.yaml`) found that a second independent pass raises recall and that a
third adds nothing more, so `ReviewRuntime.passes` is how many passes run. Every pass sees the same opening message, prompt, model and tools;
what they report is pooled here, before the post stage, as one ordinary review.

Every finding of every pass is first kept as a *candidate* with the pass it came from, so a run can be re-pooled (another distance, another cap)
from what it stored without new model calls. Dropping happens only in `pool`, and it says what it dropped."""

from collections import defaultdict
from typing import Any

from strataagent.review.findings import parse_findings

SEVERITY_RANK = {"blocker": 0, "major": 1, "minor": 2}
CONFIDENCE_RANK = {"low": 0, "medium": 1, "high": 2}

# Two findings in one file this many lines apart (from the first of the group) are one point reported twice.
NEAR = 3


def candidates_of(stages: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    """Every finding of every finished pass, in pass order, each with its pass and its position. Nothing is dropped here."""
    out: list[dict[str, Any]] = []
    for stage, outcome in stages:
        found, _ = parse_findings(outcome.get("findings"))
        for i, f in enumerate(found):
            out.append({"id": len(out), "stage": stage, "rank": i, "finding": f.model_dump(mode="json")})
    return out


def postable(c: dict[str, Any], min_confidence: str = "medium") -> bool:
    """The post stage holds a finding below `min_confidence` back unless it is a blocker, so it takes no part in pooling."""
    f = c["finding"]
    return CONFIDENCE_RANK[f["confidence"]] >= CONFIDENCE_RANK[min_confidence] or f["severity"] == "blocker"


def proximity_groups(cands: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Candidates in the same file within `NEAR` lines of the group's first line, in order."""
    groups: list[list[dict[str, Any]]] = []
    by_file: dict[str, list[list[dict[str, Any]]]] = defaultdict(list)
    for c in cands:
        f = c["finding"]
        for g in by_file[f["path"]]:
            if abs(g[0]["finding"]["line"] - f["line"]) <= NEAR:
                g.append(c)
                break
        else:
            g = [c]
            by_file[f["path"]].append(g)
            groups.append(g)
    return groups


def _best(group: list[dict[str, Any]]) -> dict[str, Any]:
    """The group's strongest wording: the most severe, then the most confident, then the earliest."""
    return min(
        group,
        key=lambda c: (SEVERITY_RANK[c["finding"]["severity"]], -CONFIDENCE_RANK[c["finding"]["confidence"]], c["id"]),
    )


def pool(cands: list[dict[str, Any]], min_confidence: str = "medium") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The findings that survive pooling, and what it did.

    Candidates in one file within `NEAR` lines of a point's first line are one point, kept once with the strongest wording. The result lists
    points that more passes saw first, then by severity, then in pass order. No cap is applied here, and the post stage then orders what it
    takes by severity, file and line before its own comment limit (`post.DEFAULT_MAX_COMMENTS`, `review_max_comments`), so the order matters only to what a reader of the stored
    candidates sees; at the cap, agreement does not decide what is posted. The distance is measured from the first line of the group, in pass
    order, as it was in the measured runs; two different defects within three lines of each other are one point."""
    held = [c for c in cands if postable(c, min_confidence)]
    groups = proximity_groups(held)

    def key(g: list[dict[str, Any]]) -> tuple[int, int, int]:
        best = _best(g)
        return (-len({c["stage"] for c in g}), SEVERITY_RANK[best["finding"]["severity"]], best["id"])

    out = [dict(_best(g)["finding"]) for g in sorted(groups, key=key)]
    info = {"candidates": len(cands), "held": len(cands) - len(held), "merged_away": len(held) - len(groups)}
    return out, info
