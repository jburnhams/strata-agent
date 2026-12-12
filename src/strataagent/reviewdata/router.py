# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportMissingImports=false
"""Which review configuration for which pull request: the selector experiment of agent-design Suite 3 ("Learning which
review configuration to use"), on the paired outcomes `replay.py` produces.

The question is whether anything beats always using the best fixed configuration. Each pull request has been reviewed under
several arms; each (pull request, arm) outcome is counted against the pull request's gold findings as true positives
(gold findings the review matched), false positives (posted findings that matched none: a ceiling on false positives,
since gold is only what others raised) and false negatives (gold findings missed). Policies choose an arm per pull request
from its features alone, and are compared on the aggregate F1 of what they would have posted.

Policies (all see the same features, and only features known before a review starts):

* **fixed**: the arm with the best aggregate F1 on the training pull requests.
* **rules**: a hand-written router (`RULES_LINES`, `RULES_FILES`): the dearer arm for large changes, the cheaper for the rest.
* **ridge**: regularised regression of each outcome (TP, FP, FN) on the features, the arm, and arm-by-feature interactions
  (shared strength through the shared terms), the penalty chosen by repository-grouped cross-validation on the training set.
* **xgboost**: shallow gradient-boosted trees of each outcome on the features and the arm, when `xgboost` is installed.
* **oracle**: the best measured arm per pull request, which no policy can know: the ceiling, and optimistic with one run
  per arm because noise in a single run is counted as signal.

A learned policy picks, among the arms measured for that pull request, the one with the largest
`2·TP - q·(2·TP + FP + FN)` predicted, where `q` is the training F1 of the fixed arm: the choice that raises aggregate F1
exactly when the expected term is positive (F1 maximisation, Dinkelbach), so per-pull-request F1 never has to be averaged,
which would misjudge a clean pull request. It falls back to the fixed arm when features are missing or the predicted
advantage over the fixed arm is not above `margin` (the cold start of the design). An arm not measured for a pull request is
missing, never guessed.

**Evaluation** holds out whole repositories (repository-grouped folds: unseen repositories) and, separately, the most recent
pull requests (a forward-in-time split: familiar repositories), and reports the paired difference against the fixed arm with a
bootstrap over repositories as the unit, since pull requests of one repository are not independent. A small or negative
advantage keeps the fixed arm."""

import hashlib
import json
import random
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import numpy as np

RULES_LINES = 300  # changed lines from which the rules router picks the dearer arm
RULES_FILES = 8
Counts = tuple[float, float, float]  # TP, FP, FN


@dataclass
class Data:
    """Outcomes and features of the pull requests that have at least one measured arm."""

    prs: list[tuple[str, int]]
    repos: list[str]
    created: list[str]
    arms: list[str]
    features: np.ndarray  # n x d, NaN where unknown
    names: list[str]
    tp: np.ndarray  # n x A, NaN where the arm was not measured for that pull request
    fp: np.ndarray
    fn: np.ndarray
    cost: np.ndarray
    notes: list[str] = field(default_factory=lambda: [])
    gold: str = (
        "high"  # which gold findings the outcomes count (`build_data`), kept so a saved report says what it measured
    )

    def subset(self, idx: list[int]) -> "Data":
        i = np.array(idx, dtype=int)
        return Data(
            [self.prs[k] for k in idx],
            [self.repos[k] for k in idx],
            [self.created[k] for k in idx],
            self.arms,
            self.features[i],
            self.names,
            self.tp[i],
            self.fp[i],
            self.fn[i],
            self.cost[i],
            self.notes,
            self.gold,
        )

    @property
    def measured(self) -> np.ndarray:
        return ~np.isnan(self.tp)


# ---- building the data ---------------------------------------------------------------------------------------------


def numeric_features(rec: dict[str, Any]) -> dict[str, float]:
    """The numeric (and boolean) entries of a feature record: strings, lists and groups are identifiers or labels, left out
    so that no model can learn a repository or an author by name."""
    out: dict[str, float] = {}
    for k, v in rec.items():
        if isinstance(v, (bool, int, float)):
            out[k] = float(v)
    return out


def build_data(
    scores: list[dict[str, Any]],
    feats: Callable[[str, int], dict[str, Any] | None],
    created: Callable[[str, int], str],
    *,
    names: list[str] | None = None,
    gold: str = "high",
) -> Data:
    """One row per pull request with its features and, per arm, the mean outcome over the repeats scored. `feats` gives a
    stored feature record by (repo, number) (None: unknown), `names` limits the features used (default: every numeric one
    seen). `gold` is which gold findings count: `high` (the judge's high and medium ones: what a reviewer is for) or `all` (nits too)."""
    arms = sorted({s["arm"] for s in scores if s.get("scored")})
    by_pr: dict[tuple[str, int], dict[str, list[dict[str, Any]]]] = {}
    for s in scores:
        if s.get("scored"):
            by_pr.setdefault((s["repo"], int(s["number"])), {}).setdefault(s["arm"], []).append(s)
    prs = sorted(by_pr)
    recs = {k: numeric_features(feats(*k) or {}) for k in prs}
    if names is None:
        names = sorted({n for r in recs.values() for n in r})
    n, a = len(prs), len(arms)
    tp, fp, fn, cost = (np.full((n, a), np.nan) for _ in range(4))
    for i, k in enumerate(prs):
        for j, arm in enumerate(arms):
            rows = by_pr[k].get(arm)
            if not rows:
                continue
            total, hit = ("gold_high", "gold_high_matched") if gold == "high" else ("gold", "gold_matched")
            tp[i, j] = float(np.mean([r[hit] for r in rows]))
            fn[i, j] = float(np.mean([r[total] - r[hit] for r in rows]))
            fp[i, j] = float(np.mean([r["posted"] - r["posted_matching"] for r in rows]))
            cost[i, j] = float(np.mean([r.get("cost_usd", 0.0) for r in rows]))
    x = np.full((n, len(names)), np.nan)
    for i, k in enumerate(prs):
        for c, name in enumerate(names):
            if name in recs[k]:
                x[i, c] = recs[k][name]
    return Data(prs, [k[0] for k in prs], [created(*k) for k in prs], arms, x, names, tp, fp, fn, cost, gold=gold)


# ---- objective and policies ----------------------------------------------------------------------------------------


def f1(tp: float, fp: float, fn: float) -> float:
    d = 2 * tp + fp + fn
    return 2 * tp / d if d else 0.0


def totals(d: Data, choice: np.ndarray) -> Counts:
    """Aggregate TP, FP, FN when each pull request takes the arm `choice[i]` (an index; -1: nothing posted, all gold missed
    is not assumed: such a row is left out)."""
    tp = fp = fn = 0.0
    for i, j in enumerate(choice):
        if j < 0 or np.isnan(d.tp[i, j]):
            continue
        tp, fp, fn = tp + d.tp[i, j], fp + d.fp[i, j], fn + d.fn[i, j]
    return tp, fp, fn


def best_fixed(d: Data) -> int:
    """The arm with the best aggregate F1 over the pull requests that measured every arm it is compared on (all arms that
    any pull request measured, on the pull requests where it is measured)."""
    best, best_f = 0, -1.0
    full = d.measured.all(axis=1)
    rows = np.where(full)[0] if full.any() else np.arange(len(d.prs))
    for j in range(len(d.arms)):
        m = rows[~np.isnan(d.tp[rows, j])]
        value = f1(float(d.tp[m, j].sum()), float(d.fp[m, j].sum()), float(d.fn[m, j].sum())) if len(m) else -1.0
        if value > best_f:
            best, best_f = j, value
    return best


class Policy:
    name = "policy"

    def fit(self, train: Data) -> None:
        self.fixed = best_fixed(train)
        arm = train.arms[self.fixed]
        col = self.fixed
        m = ~np.isnan(train.tp[:, col])
        self.q = f1(float(train.tp[m, col].sum()), float(train.fp[m, col].sum()), float(train.fn[m, col].sum()))
        self.arm = arm

    def choose(self, test: Data) -> np.ndarray:
        return np.array([self._pick(test, i) for i in range(len(test.prs))], dtype=int)

    def _pick(self, test: Data, i: int) -> int:
        return self._available(test, i, self.fixed)

    @staticmethod
    def _available(test: Data, i: int, want: int) -> int:
        """`want` if the pull request measured it, else its first measured arm (none: -1)."""
        if test.measured[i, want]:
            return want
        got = np.where(test.measured[i])[0]
        return int(got[0]) if len(got) else -1


class Fixed(Policy):
    name = "fixed"


class Rules(Policy):
    """A hand-written router: the arm with the most passes for a change over `RULES_LINES` lines or `RULES_FILES` files, the
    cheapest otherwise. The cheapest and dearest arm are the ones with the lowest and highest mean training cost."""

    name = "rules"

    def fit(self, train: Data) -> None:
        super().fit(train)
        mean_cost = np.nanmean(train.cost, axis=0) if len(train.prs) else np.zeros(len(train.arms))
        self.cheap, self.dear = int(np.nanargmin(mean_cost)), int(np.nanargmax(mean_cost))
        self.cols = {n: i for i, n in enumerate(train.names)}

    def _pick(self, test: Data, i: int) -> int:
        lines = self._get(test, i, ("added", "deleted"))
        files = self._get(test, i, ("changed_files", "files"))
        if lines is None and files is None:
            return self._available(test, i, self.fixed)  # cold start
        big = (lines is not None and lines >= RULES_LINES) or (files is not None and files >= RULES_FILES)
        return self._available(test, i, self.dear if big else self.cheap)

    def _get(self, test: Data, i: int, keys: tuple[str, ...]) -> float | None:
        vals = [test.features[i, self.cols[k]] for k in keys if k in self.cols]
        vals = [v for v in vals if not np.isnan(v)]
        return float(sum(vals)) if vals else None


def standardise(train_x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Medians (to fill gaps), means and spreads of the training features; constant columns get spread 1."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # a column with no value at all
        med = np.nanmedian(train_x, axis=0) if len(train_x) else np.zeros(train_x.shape[1])
    med = np.where(np.isnan(med), 0.0, med)
    filled = np.where(np.isnan(train_x), med, train_x)
    mu = filled.mean(axis=0) if len(filled) else med
    sd = filled.std(axis=0) if len(filled) else np.ones_like(med)
    return med, mu, np.where(sd < 1e-9, 1.0, sd)


def _design(x: np.ndarray, arm: np.ndarray, n_arms: int) -> np.ndarray:
    """[1, arm one-hot, features, arm x features]: the shared terms carry strength across arms."""
    n = len(x)
    onehot = np.zeros((n, n_arms))
    onehot[np.arange(n), arm] = 1.0
    inter = (onehot[:, :, None] * x[:, None, :]).reshape(n, -1)
    return np.hstack([np.ones((n, 1)), onehot, x, inter])


def _ridge(phi: np.ndarray, y: np.ndarray, lam: float, free: int) -> np.ndarray:
    """Ridge weights, the first `free` columns (intercept and arm terms) unpenalised."""
    pen = np.full(phi.shape[1], lam)
    pen[:free] = 0.0
    return np.linalg.solve(phi.T @ phi + np.diag(pen) + 1e-9 * np.eye(phi.shape[1]), phi.T @ y)


class _Learned(Policy):
    """A policy that predicts TP, FP and FN of each arm from the features and picks by the F1 decision rule."""

    margin = 0.0

    def _predict(self, x: np.ndarray, arm: np.ndarray) -> np.ndarray:  # pragma: no cover - overridden
        raise NotImplementedError

    def _rows(self, d: Data) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Stacked (features, arm, targets, group) of every measured (pull request, arm)."""
        idx = np.argwhere(d.measured)
        x = d.features[idx[:, 0]]
        y = np.stack([d.tp[idx[:, 0], idx[:, 1]], d.fp[idx[:, 0], idx[:, 1]], d.fn[idx[:, 0], idx[:, 1]]], axis=1)
        return x, idx[:, 1], y, idx[:, 0]

    def _prep(self, train: Data) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        self.med, self.mu, self.sd = standardise(train.features)
        x, arm, y, g = self._rows(train)
        return self._scale(x), arm, y, g

    def _scale(self, x: np.ndarray) -> np.ndarray:
        return (np.where(np.isnan(x), self.med, x) - self.mu) / self.sd

    def _pick(self, test: Data, i: int) -> int:
        if np.isnan(test.features[i]).all() or test.features.shape[1] == 0:
            return self._available(test, i, self.fixed)  # cold start: no features
        arms = np.where(test.measured[i])[0]
        if len(arms) == 0:
            return -1
        x = self._scale(np.repeat(test.features[i : i + 1], len(arms), axis=0))
        pred = self._predict(x, arms)
        value = 2 * pred[:, 0] - self.q * (2 * pred[:, 0] + pred[:, 1] + pred[:, 2])
        best = int(np.argmax(value))
        if self.fixed in arms:
            at_fixed = float(value[arms.tolist().index(self.fixed)])
            if float(value[best]) - at_fixed <= self.margin:
                return self.fixed  # not enough predicted advantage over the fixed arm
        return int(arms[best])


class Ridge(_Learned):
    name = "ridge"
    GRID = (0.1, 1.0, 10.0, 100.0, 1000.0)

    def fit(self, train: Data) -> None:
        super().fit(train)
        x, arm, y, g = self._prep(train)
        self.n_arms = len(train.arms)
        phi = _design(x, arm, self.n_arms)
        free = 1 + self.n_arms
        self.lam = self._choose_lambda(phi, y, g, train, free)
        self.w = np.stack([_ridge(phi, y[:, k], self.lam, free) for k in range(3)], axis=1)

    def _choose_lambda(self, phi: np.ndarray, y: np.ndarray, g: np.ndarray, train: Data, free: int) -> float:
        """The penalty with the least held-out squared error over repository-grouped folds of the training set."""
        repos = np.array([train.repos[k] for k in g])
        folds = group_folds(sorted(set(repos.tolist())), 3, seed=1)
        if len(folds) < 2:
            return 10.0
        best, best_e = self.GRID[0], float("inf")
        for lam in self.GRID:
            err = 0.0
            for held in folds:
                test = np.isin(repos, list(held))
                if not test.any() or test.all():
                    continue
                for k in range(3):
                    w = _ridge(phi[~test], y[~test, k], lam, free)
                    err += float(((phi[test] @ w - y[test, k]) ** 2).sum())
            if err < best_e:
                best, best_e = lam, err
        return best

    def _predict(self, x: np.ndarray, arm: np.ndarray) -> np.ndarray:
        return np.clip(_design(x, arm, self.n_arms) @ self.w, 0.0, None)


class Boosted(_Learned):
    """Shallow gradient-boosted trees (XGBoost, its native API: no scikit-learn needed) of TP, FP and FN on the features and
    the arm index."""

    name = "xgboost"
    PARAMS: ClassVar[dict[str, Any]] = {
        "max_depth": 2,
        "eta": 0.1,
        "subsample": 0.8,
        "nthread": 1,
        "seed": 1,
        "objective": "reg:squarederror",
    }
    ROUNDS = 80

    def fit(self, train: Data) -> None:
        super().fit(train)
        import xgboost as xgb

        x, arm, y, _ = self._prep(train)
        z = np.hstack([x, arm[:, None].astype(float)])
        self.models = [
            xgb.train(self.PARAMS, xgb.DMatrix(z, label=y[:, k]), num_boost_round=self.ROUNDS) for k in range(3)
        ]

    def _predict(self, x: np.ndarray, arm: np.ndarray) -> np.ndarray:
        import xgboost as xgb

        z = xgb.DMatrix(np.hstack([x, arm[:, None].astype(float)]))
        return np.clip(np.stack([m.predict(z) for m in self.models], axis=1), 0.0, None)


def available_policies() -> list[Policy]:
    out: list[Policy] = [Fixed(), Rules(), Ridge()]
    try:
        import xgboost  # noqa: F401  # pyright: ignore[reportUnusedImport]

        out.append(Boosted())
    except ImportError:
        pass
    return out


# ---- evaluation ----------------------------------------------------------------------------------------------------


def group_folds(groups: list[str], k: int, seed: int = 0) -> list[set[str]]:
    """Whole groups (repositories) dealt into at most `k` folds, in an order fixed by a hash so it is stable."""
    ordered = sorted(groups, key=lambda g: hashlib.sha1(f"{seed}:{g}".encode()).hexdigest())  # noqa: S324 - an ordering, not security
    k = max(1, min(k, len(ordered)))
    folds: list[set[str]] = [set() for _ in range(k)]
    for i, g in enumerate(ordered):
        folds[i % k].add(g)
    return [f for f in folds if f]


def oracle_choice(d: Data, q: float) -> np.ndarray:
    """The measured arm with the best realised `2·TP - q·(...)` per pull request: the ceiling no policy can know."""
    out = np.full(len(d.prs), -1, dtype=int)
    value = 2 * d.tp - q * (2 * d.tp + d.fp + d.fn)
    for i in range(len(d.prs)):
        if d.measured[i].any():
            out[i] = int(np.nanargmax(value[i]))
    return out


def evaluate_split(
    d: Data, splits: list[tuple[list[int], list[int]]], policies: list[Policy] | None = None
) -> dict[str, np.ndarray]:
    """Fit every policy on each split's training rows and collect, for the held-out rows of all splits, the arm each one
    chose (an index into `d.arms`, -1 if nothing was measured). The oracle is added."""
    pols = policies if policies is not None else available_policies()
    choices: dict[str, np.ndarray] = {p.name: np.full(len(d.prs), -2, dtype=int) for p in pols}
    choices["oracle"] = np.full(len(d.prs), -2, dtype=int)
    for tr, te in splits:
        if not tr or not te:
            continue
        train, test = d.subset(tr), d.subset(te)
        for p in pols:
            p.fit(train)
            choices[p.name][te] = p.choose(test)
        q = f1(*totals(train, np.full(len(train.prs), best_fixed(train))))
        choices["oracle"][te] = oracle_choice(test, q)
    return choices


def summarise(d: Data, choices: dict[str, np.ndarray], *, boot: int = 1000, seed: int = 3) -> dict[str, Any]:
    """Aggregate F1, precision, recall, cost and arm frequency per policy on the rows it chose for, and the paired difference
    against `fixed` with a repository-clustered bootstrap interval."""
    out: dict[str, Any] = {}
    base = choices["fixed"]
    rows_ok = np.array([all(c[i] >= 0 for c in choices.values()) for i in range(len(d.prs))])
    for name, c in choices.items():
        t = totals(d, np.where(rows_ok, c, -1))
        prec = t[0] / (t[0] + t[1]) if t[0] + t[1] else 0.0
        rec = t[0] / (t[0] + t[2]) if t[0] + t[2] else 0.0
        freq = {d.arms[j]: int(((c == j) & rows_ok).sum()) for j in range(len(d.arms))}
        cost = float(sum(d.cost[i, c[i]] for i in range(len(c)) if rows_ok[i] and not np.isnan(d.cost[i, c[i]])))
        out[name] = {
            "f1": round(f1(*t), 4),
            "precision_floor": round(prec, 4),
            "recall": round(rec, 4),
            "cost_per_pr": round(cost / max(1, int(rows_ok.sum())), 4),
            "arm_counts": freq,
        }
    repos = sorted(set(d.repos))
    rng = random.Random(seed)  # noqa: S311 - a bootstrap
    idx_by_repo = {r: [i for i, x in enumerate(d.repos) if x == r and rows_ok[i]] for r in repos}
    for name, c in choices.items():
        if name == "fixed":
            continue
        diffs: list[float] = []
        for _ in range(boot):
            pick = [rng.choice(repos) for _ in repos]
            rows = [i for r in pick for i in idx_by_repo[r]]
            if not rows:
                continue
            m = np.full(len(d.prs), -1, dtype=int)
            m2 = np.full(len(d.prs), -1, dtype=int)
            for i in rows:
                m[i], m2[i] = c[i], base[i]
            diffs.append(f1(*totals(d, m)) - f1(*totals(d, m2)))
        diffs.sort()
        out[name]["f1_vs_fixed"] = round(out[name]["f1"] - out["fixed"]["f1"], 4)
        out[name]["f1_vs_fixed_ci95"] = (
            [round(diffs[int(0.025 * len(diffs))], 4), round(diffs[int(0.975 * len(diffs)) - 1], 4)] if diffs else None
        )
    out["_meta"] = {"pull_requests": int(rows_ok.sum()), "repositories": len(repos), "arms": d.arms, "gold": d.gold}
    return out


def repo_splits(d: Data, folds: int = 5) -> list[tuple[list[int], list[int]]]:
    """Leave-repositories-out splits: each fold's repositories are the held-out set."""
    out: list[tuple[list[int], list[int]]] = []
    for held in group_folds(sorted(set(d.repos)), folds):
        te = [i for i, r in enumerate(d.repos) if r in held]
        tr = [i for i, r in enumerate(d.repos) if r not in held]
        out.append((tr, te))
    return out


def time_split(d: Data, share: float = 0.2) -> list[tuple[list[int], list[int]]]:
    """Train on the earliest pull requests, test on the latest `share` of them (familiar repositories, later time)."""
    order = sorted(range(len(d.prs)), key=lambda i: d.created[i])
    cut = max(1, int(len(order) * (1 - share)))
    return [(order[:cut], order[cut:])]


def run_experiment(d: Data, *, folds: int = 5, boot: int = 1000) -> dict[str, Any]:
    """Both holdouts, summarised: `unseen_repos` (repository-grouped folds) and `forward_in_time`."""
    out: dict[str, Any] = {}
    if len(set(d.repos)) >= 2:
        out["unseen_repos"] = summarise(d, evaluate_split(d, repo_splits(d, folds)), boot=boot)
    if len(d.prs) >= 5:
        te = time_split(d)[0][1]
        res = summarise(d, evaluate_split(d, time_split(d)), boot=boot)
        res["_meta"]["test_rows"] = len(te)
        out["forward_in_time"] = res
    return out


def load_scores(out_dir: Path) -> list[dict[str, Any]]:
    """Every `.score.json` under a replay folder."""
    return [json.loads(p.read_text()) for p in sorted(out_dir.glob("*/*.score.json"))]
