"""The selector experiment on synthetic paired outcomes, where the right answer is known."""

import random
import sys
from typing import Any

import numpy as np
import pytest

from strataagent.reviewdata import router


def score(
    repo: str, number: int, arm: str, *, gold: int, matched: int, posted: int, posted_matching: int, cost: float = 0.1
) -> dict[str, Any]:
    return {
        "repo": repo, "number": number, "arm": arm, "scored": True, "gold": gold, "gold_matched": matched,
        "gold_high": gold, "gold_high_matched": matched, "posted": posted, "posted_matching": posted_matching, "cost_usd": cost,
    }  # fmt: skip


def synthetic(
    n_repos: int = 6, per_repo: int = 24, seed: int = 1
) -> tuple[list[dict[str, Any]], dict[tuple[str, int], dict[str, Any]]]:
    """Two arms. `normal` is cheap and good on small changes; `extended` finds more on large ones (lines >= 300) and costs more."""
    rng = random.Random(seed)  # noqa: S311 - synthetic data
    scores: list[dict[str, Any]] = []
    feats: dict[tuple[str, int], dict[str, Any]] = {}
    for r in range(n_repos):
        for k in range(per_repo):
            repo, number = f"ada/r{r}", k + 1
            big = rng.random() < 0.5
            lines = rng.randint(400, 900) if big else rng.randint(5, 120)
            feats[(repo, number)] = {
                "added": lines,
                "deleted": 0,
                "changed_files": 12 if big else 2,
                "label": "x",
                "draft": False,
                "noise": rng.random(),
            }
            gold = 4
            normal_hit = 1 if big else 3
            extended_hit = 3
            scores.append(
                score(
                    repo,
                    number,
                    "normal",
                    gold=gold,
                    matched=normal_hit,
                    posted=normal_hit + 1,
                    posted_matching=normal_hit,
                    cost=0.05,
                )
            )
            scores.append(
                score(
                    repo,
                    number,
                    "extended",
                    gold=gold,
                    matched=extended_hit,
                    posted=extended_hit + (1 if big else 4),
                    posted_matching=extended_hit,
                    cost=0.12,
                )
            )
    return scores, feats


def data_of(scores: list[dict[str, Any]], feats: dict[tuple[str, int], dict[str, Any]]) -> router.Data:
    return router.build_data(scores, lambda r, n: feats.get((r, n)), lambda r, n: f"2026-12-{(n % 28) + 1:02d}")


def test_numeric_features_keep_only_numbers() -> None:
    assert router.numeric_features({"a": 1, "b": 2.5, "c": True, "d": "owner", "e": [1], "f": {"x": 1}}) == {
        "a": 1.0,
        "b": 2.5,
        "c": 1.0,
    }


def test_f1_and_totals() -> None:
    assert router.f1(3, 1, 2) == pytest.approx(6 / 9)
    assert router.f1(0, 0, 0) == 0.0
    scores, feats = synthetic(2, 3)
    d = data_of(scores, feats)
    t = router.totals(
        d, np.zeros(len(d.prs), dtype=int)
    )  # every pull request on the first arm (`extended`, alphabetical)
    assert t[0] == pytest.approx(float(d.tp[:, 0].sum()))
    assert router.totals(d, np.full(len(d.prs), -1)) == (0.0, 0.0, 0.0)


def test_build_data_averages_repeats_and_leaves_unmeasured_arms_missing() -> None:
    s = [
        score("a/x", 1, "normal", gold=2, matched=1, posted=2, posted_matching=1),
        score("a/x", 1, "normal", gold=2, matched=2, posted=3, posted_matching=2),
        score("a/x", 2, "extended", gold=1, matched=1, posted=1, posted_matching=1),
        {**score("a/x", 3, "normal", gold=1, matched=0, posted=0, posted_matching=0), "scored": False},
    ]
    d = router.build_data(s, lambda r, n: {"added": n * 10}, lambda r, n: "2026-12-01")
    assert d.arms == ["extended", "normal"]
    assert d.prs == [("a/x", 1), ("a/x", 2)]  # the unscored run is not a row
    assert d.tp[0, 1] == 1.5  # mean over the two repeats
    assert np.isnan(d.tp[0, 0])  # extended was not run on #1
    assert d.fp[0, 1] == pytest.approx(1.0)
    assert d.fn[0, 1] == pytest.approx(0.5)
    assert d.names == ["added"]
    assert d.measured.tolist() == [[False, True], [True, False]]


def test_group_folds_deal_whole_groups_in_a_stable_order() -> None:
    groups = [f"g{i}" for i in range(7)]
    a = router.group_folds(groups, 3)
    assert a == router.group_folds(list(reversed(groups)), 3)
    assert sorted(g for f in a for g in f) == groups
    assert len(a) == 3
    assert len(router.group_folds(["only"], 5)) == 1


def test_best_fixed_picks_the_arm_with_the_best_aggregate() -> None:
    scores, feats = synthetic()
    d = data_of(scores, feats)
    # extended: tp 3 each, fp mostly 4 on small; normal: tp 1 on big, 3 on small -> extended wins on recall, normal on precision
    best = d.arms[router.best_fixed(d)]
    n = router.f1(*router.totals(d, np.full(len(d.prs), d.arms.index("normal"))))
    e = router.f1(*router.totals(d, np.full(len(d.prs), d.arms.index("extended"))))
    assert best == ("normal" if n >= e else "extended")


def test_rules_send_large_changes_to_the_dearer_arm() -> None:
    scores, feats = synthetic()
    d = data_of(scores, feats)
    p = router.Rules()
    p.fit(d)
    chosen = p.choose(d)
    big = d.features[:, d.names.index("added")] >= router.RULES_LINES
    assert all(d.arms[c] == "extended" for c in chosen[big])
    assert all(d.arms[c] == "normal" for c in chosen[~big])


def test_cold_start_and_unmeasured_arms_fall_back_to_the_fixed_arm() -> None:
    scores, feats = synthetic(3, 6)
    d = data_of(scores, feats)
    d.features[:] = np.nan  # no features at all
    for p in (router.Rules(), router.Ridge()):
        p.fit(d)
        assert (p.choose(d) == p.fixed).all()
    d2 = data_of(scores, feats)
    d2.tp[0, d2.arms.index("normal")] = np.nan  # normal was never measured on the first pull request
    d2.fp[0, d2.arms.index("normal")] = np.nan
    d2.fn[0, d2.arms.index("normal")] = np.nan
    p = router.Fixed()
    p.fit(d2)
    p.fixed = d2.arms.index("normal")
    assert p.choose(d2)[0] == d2.arms.index("extended")


def test_ridge_learns_the_arm_by_size_interaction() -> None:
    scores, feats = synthetic(8, 30)
    d = data_of(scores, feats)
    ridge = router.Ridge()
    ridge.fit(d)
    chosen = ridge.choose(d)
    big = d.features[:, d.names.index("added")] >= router.RULES_LINES
    assert np.mean([d.arms[c] == "extended" for c in chosen[big]]) > 0.8
    assert np.mean([d.arms[c] == "normal" for c in chosen[~big]]) > 0.8


def test_experiment_on_unseen_repositories_beats_fixed_and_stays_under_the_oracle() -> None:
    scores, feats = synthetic(8, 30)
    d = data_of(scores, feats)
    res = router.run_experiment(d, folds=4, boot=200)
    unseen = res["unseen_repos"]
    assert unseen["_meta"]["repositories"] == 8
    assert unseen["ridge"]["f1"] > unseen["fixed"]["f1"]
    assert unseen["ridge"]["f1_vs_fixed"] > 0
    lo, hi = unseen["ridge"]["f1_vs_fixed_ci95"]
    assert lo <= unseen["ridge"]["f1_vs_fixed"] <= hi
    assert unseen["rules"]["f1"] > unseen["fixed"]["f1"]
    assert unseen["oracle"]["f1"] >= unseen["ridge"]["f1"] - 1e-9
    assert sum(unseen["ridge"]["arm_counts"].values()) == unseen["_meta"]["pull_requests"]
    fwd = res["forward_in_time"]
    assert fwd["_meta"]["test_rows"] >= 1
    assert "fixed" in fwd


def test_experiment_with_one_repository_or_few_rows_reports_what_it_can() -> None:
    scores, feats = synthetic(1, 30)
    res = router.run_experiment(data_of(scores, feats), boot=20)
    assert "unseen_repos" not in res  # one repository cannot be held out
    assert "forward_in_time" in res
    tiny = router.run_experiment(data_of(*synthetic(1, 2)), boot=5)
    assert tiny == {}


def test_a_margin_keeps_the_fixed_arm_unless_the_advantage_is_clear() -> None:
    scores, feats = synthetic(6, 20)
    d = data_of(scores, feats)
    p = router.Ridge()
    p.fit(d)
    free = p.choose(d)
    p.margin = 1e9
    held = p.choose(d)
    assert (held == p.fixed).all()
    assert not (free == p.fixed).all()


def test_time_split_and_repo_splits_partition_the_rows() -> None:
    d = data_of(*synthetic(4, 10))
    ((tr, te),) = router.time_split(d, 0.25)
    assert len(tr) + len(te) == len(d.prs)
    assert max(d.created[i] for i in tr) <= min(d.created[i] for i in te)
    for tr_, te_ in router.repo_splits(d, 2):
        assert not {d.repos[i] for i in tr_} & {d.repos[i] for i in te_}


def test_load_scores_reads_score_files(tmp_path: Any) -> None:
    import json

    (tmp_path / "normal").mkdir()
    (tmp_path / "normal" / "a__1__r0.score.json").write_text(json.dumps({"arm": "normal"}))
    (tmp_path / "normal" / "a__1__r0.json").write_text(json.dumps({"not": "a score"}))
    assert router.load_scores(tmp_path) == [{"arm": "normal"}]


@pytest.mark.skipif(
    sys.platform == "darwin", reason="XGBoost is not installed on macOS (no CPU wheel; the plain one needs libomp)"
)
def test_boosted_policy_learns_the_interaction() -> None:
    d = data_of(*synthetic(8, 30))
    p = router.Boosted()
    p.fit(d)
    chosen = p.choose(d)
    big = d.features[:, d.names.index("added")] >= router.RULES_LINES
    assert np.mean([d.arms[c] == "extended" for c in chosen[big]]) > 0.7
    assert "xgboost" in [q.name for q in router.available_policies()]


def test_gold_high_counts_only_the_findings_a_reviewer_is_for() -> None:
    score = {
        "repo": "a/b",
        "number": 1,
        "arm": "normal",
        "scored": True,
        "gold": 4,
        "gold_matched": 1,
        "gold_high": 2,
        "gold_high_matched": 2,
        "posted": 3,
        "posted_matching": 1,
    }
    both = {"cost_usd": 0.0}
    high = router.build_data([{**score, **both}], lambda r, n: {}, lambda r, n: "2026-12-01", names=[])
    every = router.build_data([{**score, **both}], lambda r, n: {}, lambda r, n: "2026-12-01", names=[], gold="all")
    assert (high.tp[0, 0], high.fn[0, 0]) == (2.0, 0.0)  # both high findings found
    assert (every.tp[0, 0], every.fn[0, 0]) == (1.0, 3.0)  # one of four gold findings matched, all four counted
    assert high.fp[0, 0] == every.fp[0, 0] == 2.0
    assert (high.gold, every.gold) == ("high", "all")
    assert high.subset([0]).gold == "high"  # a saved report says what it measured
