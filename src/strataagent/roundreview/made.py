"""Review the rounds Flashtap made overnight, before a learner plays them (Flashtap's `docs/night-job.md`).

Flashtap makes each learner's next day of rounds at night and marks some for a review: every round of a template nobody
has answered yet and one in ten of the rest. This is that review, and it is the round review this repo already has
(`harness.run_round_review`: the board as drawn, an attempt before the key, a blind solver), run on a kit that holds
**exactly the made rounds** in place of a sample. Nothing here judges a round; it only carries rounds one way and
findings the other:

1. `GET {flashtap}/api/v1/made/reviews/due`: the rounds waiting, by template and version, each as a step and a seed
   (`rounds_arg` is them as `flashtap kinds kit --rounds` takes them). Nothing of a learner is in it.
2. For each template: its stored spec (`GET /api/v1/templates/{id}/versions`), a kit of those rounds with screenshots
   (`round_template.make_kit(rounds=...)`), and one round review.
3. `POST {flashtap}/api/v1/made/reviews`: the findings, each on a round of the kit or on the kind, with the rounds the
   kit held. Flashtap withdraws a round with a blocker, a major or a doubted key and keeps its template out of the next
   night; that rule is Flashtap's, not ours. A screenshot check that failed goes as a finding too, since a board that
   draws wrongly is what a learner would meet.

Rounds that could not be reviewed (no spec, a kit that could not be made, a review that did not finish) are handed back
with a major finding that says why, so Flashtap withdraws them: no learner meets a round nobody could read, and the run
itself has not failed (the owner, 2027-01-01). Two cases stay due for the next run instead, as errors of the run: rounds
never tried (the budget was spent, or the entry names none), and a run in which several templates were tried and not one
could be reviewed, which says the reviewer is down and nothing about the rounds.
"""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, cast

from pydantic import Field
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import settings
from strataagent.authoring.kinds import round_template as rt
from strataagent.roundreview import harness as rr
from strataagent.roundreview import triage


class MadeBatchIn(ApiModel):
    """Parameters for one run over Flashtap's made rounds."""

    flashtap_url: str | None = None
    limit: int | None = Field(default=None, ge=1, le=500)  # templates, most rounds first
    max_cost_usd: float | None = Field(default=None, ge=0.0)  # across the run
    max_item_cost_usd: float = Field(default=2.0, gt=0.0)
    model: str | None = None
    solver_model: str | None = None
    max_turns: int = Field(default=80, ge=1, le=200)


class MadeReviewOut(ApiModel):
    """What came of one template's made rounds."""

    template_id: str
    version: int
    rounds: int
    run_id: int | None = None
    findings: int = 0
    cost_usd: float = 0.0
    posted: bool = False
    # What Flashtap did with it (its counts: clean, minor, major, unknown), when it was posted.
    flashtap: dict[str, Any] = Field(default_factory=lambda: cast(dict[str, Any], {}))
    unreviewed: str = ""  # why its rounds could not be reviewed; they were handed back as a major finding
    error: str = ""  # a fault of the run: its rounds stay due
    not_looked: list[str] = Field(default_factory=lambda: cast(list[str], []))  # boards the second model never saw


class MadeBatchOut(ApiModel):
    waiting: int  # templates with rounds waiting when the run began
    reviews: list[MadeReviewOut] = Field(default_factory=lambda: cast(list[MadeReviewOut], []))
    spent_usd: float = 0.0
    stopped_reason: str = ""


KitFn = Callable[[str, int, Mapping[str, Any], str, Path], tuple[Path, list[dict[str, Any]]]]
ReviewFn = Callable[..., rr.RoundReviewResult]


def _default_make_kit(
    template_id: str, version: int, spec: Mapping[str, Any], rounds_arg: str, out: Path
) -> tuple[Path, list[dict[str, Any]]]:
    return rt.make_kit(
        {"template_id": template_id},
        dict(spec),
        out,
        shots=True,
        template_ref=f"{template_id}@{version}",
        rounds=rounds_arg,
    )


def _default_review(s: Session, kit_dir: Path, **kw: Any) -> rr.RoundReviewResult:
    return rr.run_round_review(s, kit_dir, **kw)


def _spec_of(base_url: str, template_id: str, version: int) -> dict[str, Any]:
    """The stored spec of one version (`GET /api/v1/templates/{id}/versions`): a made round may be of a version that is
    no longer the live or the latest one."""
    _, got = rt._http_json("GET", f"{base_url}/api/v1/templates/{template_id}/versions")  # pyright: ignore[reportPrivateUsage]
    for v in cast(list[Any], got) if isinstance(got, list) else []:
        if isinstance(v, Mapping) and cast(Mapping[str, Any], v).get("version") == version:
            spec = cast(Mapping[str, Any], v).get("spec")
            if isinstance(spec, Mapping):
                return dict(cast(Mapping[str, Any], spec))
    raise RuntimeError(f"Flashtap has no spec for {template_id}@{version}.")


def render_findings(issues: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The screenshot checks' issues in the shape of a finding, so Flashtap weighs them with the reviewer's."""
    out: list[dict[str, Any]] = []
    for ri in issues:
        said = str(ri.get("message") or "")
        out.append(
            {
                "round": str(ri.get("round") or "kind"),
                "severity": "minor" if str(ri.get("severity") or "error") == "warning" else "major",
                "category": "visual",
                "title": f"Render check: {ri.get('code') or 'RENDER_ISSUE'}",
                "body": said if len(said) >= 10 else f"The browser's check of the board said: {said or 'nothing more'}",
                "evidence": "review-shots.mjs render check",
            }
        )
    return out


def _could_not_review(why: str) -> dict[str, Any]:
    """The finding for rounds nobody could read: on the kind, so that every round asked for is withdrawn."""
    return {
        "round": "kind",
        "severity": "major",
        "category": "unreviewed",
        "title": "Could not be reviewed",
        "body": why,
        "evidence": "strata-agent round-review --made",
    }


def review_made(
    s: Session,
    req: MadeBatchIn,
    *,
    enforce_configured_url: bool = False,
    kit_fn: KitFn | None = None,
    review_fn: ReviewFn | None = None,
) -> MadeBatchOut:
    """Review every made round Flashtap has waiting, a template at a time, and hand each finished review back."""
    base_url = triage.resolve_flashtap_url(req.flashtap_url, enforce_configured=enforce_configured_url)
    reviewer = req.model or settings.round_review_model()
    solver = req.solver_model or settings.round_review_solver_model()
    _, got = rt._http_json("GET", f"{base_url}/api/v1/made/reviews/due")  # pyright: ignore[reportPrivateUsage]
    if not isinstance(got, list):
        raise RuntimeError("Flashtap did not answer with the made rounds waiting for a review.")
    wanted = [cast(Mapping[str, Any], w) for w in cast(list[Any], got) if isinstance(w, Mapping)]
    # Most rounds first: under a limit or a budget, the review that clears the most rounds goes first.
    wanted.sort(key=lambda w: (-len(cast(list[Any], w.get("rounds") or [])), str(w.get("template_id"))))
    out = MadeBatchOut(waiting=len(wanted))
    reviewed = 0
    failed: list[tuple[MadeReviewOut, list[dict[str, Any]]]] = []  # tried and not reviewed, with their rounds

    def hand_back(one: MadeReviewOut, rounds: list[dict[str, Any]], findings: list[dict[str, Any]], **run: Any) -> None:
        body = {"template_id": one.template_id, "version": one.version, "rounds": rounds, "findings": findings, **run}
        try:
            _, kept = rt._http_json("POST", f"{base_url}/api/v1/made/reviews", cast(Any, [body]))  # pyright: ignore[reportPrivateUsage]
        except (ValueError, RuntimeError, OSError) as e:
            one.error = f"{type(e).__name__}: {e}"
            return
        one.findings, one.posted = len(findings), True
        one.flashtap = dict(cast(Mapping[str, Any], kept)) if isinstance(kept, Mapping) else {}

    for w in wanted[: req.limit] if req.limit is not None else wanted:
        # Read leniently: an entry Flashtap sent badly is that template's error, never the end of the run.
        tid, raw_version = str(w.get("template_id") or ""), w.get("version")
        version = int(raw_version) if isinstance(raw_version, int | str) and str(raw_version).isdigit() else -1
        rounds = [
            dict(cast(Mapping[str, Any], r)) for r in cast(list[Any], w.get("rounds") or []) if isinstance(r, Mapping)
        ]
        rounds_arg = str(w.get("rounds_arg") or "")
        one = MadeReviewOut(template_id=tid, version=version, rounds=len(rounds))
        out.reviews.append(one)
        if not tid or version < 0 or not rounds or not rounds_arg:
            # Without its rounds a kit would be a sample, and findings on a sample are not findings on these rounds.
            one.error = "not reviewed: Flashtap's entry names no template, version or rounds"
            continue
        left = None if req.max_cost_usd is None else req.max_cost_usd - out.spent_usd
        if left is not None and left <= 0:
            one.error, out.stopped_reason = "not reviewed: the run's budget was spent", "budget_cap"
            continue
        try:
            spec = _spec_of(base_url, tid, version)
            with tempfile.TemporaryDirectory(prefix=f"made-{tid}-") as d:
                kit_dir, render_issues = (kit_fn or _default_make_kit)(tid, version, spec, rounds_arg, Path(d))
                res = (review_fn or _default_review)(
                    s,
                    kit_dir,
                    model=reviewer,
                    solver_model=solver,
                    max_turns=req.max_turns,
                    max_cost_usd=req.max_item_cost_usd if left is None else min(req.max_item_cost_usd, left),
                    extra_notes=[
                        "These are the very rounds made for play tonight, not a sample: a fault in one is a fault a "
                        "learner would meet tomorrow. Anchor each finding to the round that shows it."
                    ],
                )
            one.run_id, one.cost_usd = res.run.id, float(res.run.cost_usd)
            one.not_looked = list(res.not_looked)
            out.spent_usd += one.cost_usd
        except (KeyError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as e:
            s.rollback()
            one.unreviewed = f"{type(e).__name__}: {e}"
            failed.append((one, rounds))
            continue
        if not res.summary:
            one.unreviewed = "the review did not finish"
            failed.append((one, rounds))
            continue
        reviewed += 1
        hand_back(
            one,
            rounds,
            [*(f.model_dump(mode="json") for f in res.findings), *render_findings(render_issues)],
            run_id=res.run.id,
            model=str(res.run.resolved_model or reviewer),
            solver_disagreed=list(res.solver_disagreed),
        )
    for one, rounds in failed:  # last, when it is known whether the reviewer worked at all
        if not reviewed and len(failed) > 1:
            one.error = f"{one.unreviewed}; no template could be reviewed, so its rounds stay due"
            one.unreviewed = ""
        else:
            hand_back(one, rounds, [_could_not_review(one.unreviewed)], run_id=one.run_id, model=reviewer)
    return out
