"""How a review copes with the context it grows into, and which model a pull request is drawn for given how large its review is likely to be.

`review_context_limits` names the context each review model is trusted with (a policy below the window: Haiku 5.5 is billed five times above 100k
tokens). A review's measured context (from each model answer) is held under it by `review_context_cope`: `compact` stubs old tool results, `switch` moves
the rest of the run to the next model up the limits (larger limit), `compact+switch` does the first and then the second when compaction keeps being
needed. Both settings take `a|b|c` alternatives like the other review options: each pull request draws one, once, and the runs record it.

Routing: how large a review will get is only weakly predictable from what is known before it starts (the lines and files changed explain about a tenth
of the variation, `strata-agent review-data peak-fit` refits it from the store), so it scales a model's chance of being drawn instead of choosing for it:
a model whose limit the review is likely to exceed is drawn less often, never excluded."""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

from strataagent import engine, llm
from strataagent.review import choice

COPES = ("off", "compact", "switch", "compact+switch")
DEFAULT_LIMITS = "small-fast=100000,claude-haiku-5-5-api=100000,glm-5.3-opencode-go-api=150000,small=200000"  # small-fast is Haiku for now
DEFAULT_LIMIT = 150_000  # a model the table does not name
LONG_FACTOR = 2  # `LongContext`: how much more a drawn review is trusted with, up to
LONG_MAX = 320_000
FLOOR = 0.05  # no model is ever drawn with less than this share of its equal chance


# Predicted ln(peak context tokens) of a review, fitted on 441 finished reviews (2026-12-11 to 12-17) of the pull request's lines and files
# changed; `SHIFT` adds a model's own habit (GLM reads about 1.5 times as much as the others). Version it when refitted.
VERSION = "ctx1"
COEF = {"const": 10.0984, "lines": 0.0851, "files": 0.1293}
SHIFT = {"glm": 0.382}
SIGMA = 0.5947


def parse_limits(text: str) -> list[tuple[str, int]]:
    """`model=tokens` pairs, comma separated, as the ladder of models from the smallest limit up. Raises ValueError for a bad pair."""
    out: list[tuple[str, int]] = []
    for part in (p.strip() for p in text.split(",") if p.strip()):
        name, _, tokens = part.rpartition("=")
        if not name or not tokens.strip().isdigit() or int(tokens) < 1000:
            raise ValueError(
                f"review_context_limits is `model=tokens` pairs such as claude-haiku-5-5-api=100000, not {part!r}"
            )
        out.append((name.strip(), int(tokens)))
    if len({n for n, _ in out}) != len(out):
        raise ValueError("review_context_limits names a model twice")
    return sorted(out, key=lambda p: p[1])


def canonical_limits(text: str) -> str:
    return ",".join(f"{n}={t}" for n, t in parse_limits(text))


def parse_cope(spec: str) -> list[str]:
    """`compact|switch|off` as alternatives; each must be one of `COPES`. Raises ValueError otherwise."""
    alts = choice.split(spec)
    bad = [a for a in alts if a not in COPES]
    if bad:
        raise ValueError(
            f"review_context_cope is one of {', '.join(COPES)} (or alternatives separated by |), not {bad[0]!r}"
        )
    return alts


def canonical_cope(spec: str) -> str:
    return choice.SEP.join(parse_cope(spec))


def lengthened(limits: list[tuple[str, int]], model: str) -> list[tuple[str, int]]:
    """`limits` for a review that drew `LongContext`: every model's doubled (never lowered), so it compacts or switches later."""
    named = {**dict(limits), base_of(model): limit_of(model, limits)}
    return sorted(((n, max(t, min(t * LONG_FACTOR, LONG_MAX))) for n, t in named.items()), key=lambda p: p[1])


def base_of(model: str) -> str:
    """The model a spec asks for, without its fallback (`glm-5.3-opencode-go-api>free`) or its preference (`free:glm`)."""
    return model.split(">")[0].strip()


def limit_of(model: str, limits: list[tuple[str, int]]) -> int:
    """The context `model` is trusted with: its entry in `limits`, else `DEFAULT_LIMIT`."""
    name = base_of(model)
    return next((t for n, t in limits if n == name), DEFAULT_LIMIT)


def ladder_above(model: str, limits: list[tuple[str, int]]) -> list[engine.ContextRung]:
    """The models with a larger limit than `model`, smallest first: where a run switches to."""
    own = limit_of(model, limits)
    return [engine.ContextRung(model=n if llm.is_group(n) else f"{n}>free", limit=t) for n, t in limits if t > own]


def policy_for(model: str, cope: str, limits: list[tuple[str, int]]) -> engine.ContextPolicy | None:
    """The run's context policy, or None for `off`."""
    if cope == "off":
        return None
    return engine.ContextPolicy(
        cope=cast(engine.CopeName, cope),
        limit=limit_of(model, limits),
        ladder=ladder_above(model, limits) if "switch" in cope else [],
    )


@dataclass(frozen=True)
class Size:
    """What is known about a pull request before its review starts."""

    lines: int
    files: int


def size_of(data: Mapping[str, Any]) -> Size | None:
    """The pull request's size from a pipeline's data (`pr_lines`, `pr_files`), or None when it is not known."""
    lines, files = data.get("pr_lines"), data.get("pr_files")
    if not isinstance(lines, int) or not isinstance(files, int) or (lines <= 0 and files <= 0):
        return None
    return Size(lines, files)


def predict(size: Size, model: str) -> float:
    """The expected ln(peak context tokens) of a review of this pull request by `model`."""
    shift = next((v for k, v in SHIFT.items() if k in base_of(model)), 0.0)
    return COEF["const"] + COEF["lines"] * math.log1p(size.lines) + COEF["files"] * math.log1p(size.files) + shift


def fits(size: Size, model: str, limit: int) -> float:
    """The chance a review of this pull request by `model` stays under `limit` (a log-normal around the prediction)."""
    z = (math.log(limit) - predict(size, model)) / SIGMA
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def weights(models: list[str], limits: list[tuple[str, int]], size: Size | None) -> list[float]:
    """The share each alternative is drawn with: equal without a size, else its chance of fitting (never below `FLOOR`)."""
    if size is None:
        return [1.0] * len(models)
    return [max(FLOOR, fits(size, m, limit_of(m, limits))) for m in models]


def pick_weighted(options: list[str], weight: list[float], data: Mapping[str, Any], key: str) -> str:
    """One of `options`, drawn by `weight` from the same hash `choice.index` uses, so a pull request keeps its draw."""
    if len(options) == 1:
        return options[0]
    u = choice.fraction(data, key) * sum(weight)
    acc = 0.0
    for option, w in zip(options, weight, strict=True):
        acc += w
        if u < acc:
            return option
    return options[-1]


def fit(rows: list[tuple[int, int, bool, int]]) -> dict[str, Any] | None:
    """Refit the predictor by least squares on `(lines, files, glm, peak)` of finished reviews: ln(peak) on ln(1+lines), ln(1+files) and a GLM
    indicator. Returns the coefficients (as `COEF`/`SHIFT`), the residual sigma, R squared and the number of reviews; None with too few to fit."""
    rows = [r for r in rows if r[3] > 0]
    n, k = len(rows), 4
    if n < 12:
        return None
    x = [[1.0, math.log1p(r[0]), math.log1p(r[1]), 1.0 if r[2] else 0.0] for r in rows]
    y = [math.log(r[3]) for r in rows]
    a = [
        [sum(x[i][p] * x[i][q] for i in range(n)) for q in range(k)] + [sum(x[i][p] * y[i] for i in range(n))]
        for p in range(k)
    ]
    for c in range(k):  # Gauss-Jordan with partial pivoting
        piv = max(range(c, k), key=lambda r: abs(a[r][c]))
        if abs(a[piv][c]) < 1e-9:
            return None  # a column is constant (no GLM reviews yet, say): nothing to separate
        a[c], a[piv] = a[piv], a[c]
        a[c] = [v / a[c][c] for v in a[c]]
        for r in range(k):
            if r != c:
                a[r] = [v - a[r][c] * w for v, w in zip(a[r], a[c], strict=True)]
    beta = [a[i][k] for i in range(k)]
    resid = [y[i] - sum(beta[j] * x[i][j] for j in range(k)) for i in range(n)]
    mean = sum(y) / n
    total = sum((v - mean) ** 2 for v in y)
    sse = sum(e * e for e in resid)
    return {
        "version": VERSION,
        "coef": {"const": round(beta[0], 4), "lines": round(beta[1], 4), "files": round(beta[2], 4)},
        "shift": {"glm": round(beta[3], 4)},
        "sigma": round(math.sqrt(sse / max(1, n - k)), 4),
        "r2": round(1 - sse / total, 3) if total else 0.0,
        "n": n,
    }
