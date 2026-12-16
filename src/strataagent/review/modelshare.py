"""A live review's model, optionally split between models: `review_model` is one model id (`small`) or weighted ids (`small=50,glm-5.3-opencode-go-api=50`).

With weights, each pull request draws its model from a hash of the repository and number, so a PR keeps the same model for every pass, follow-up
and resumed review (a resumed review is only resumed with the model that started it), a re-run decides the same way, and the split is
stable between restarts. It is the same idea as `review/shares.py` for tools: it lets a new model be tried on a share of real reviews and
compared afterwards by the model each run recorded. A weight of 0 never draws that model; weights are relative, not percentages."""

import hashlib
from collections.abc import Mapping
from typing import Any


def parse(spec: str) -> list[tuple[str, int]]:
    """`small=50,glm-5.3-opencode-go-api=50` as [("small", 50), ("glm-5.3-opencode-go-api", 50)]; a plain id is [(id, 1)]. Raises ValueError for anything else."""
    parts = [p.strip() for p in spec.replace(";", ",").split(",") if p.strip()]
    if not parts:
        raise ValueError("review_model needs a model id, or weighted ids such as small=50,glm-5.3-opencode-go-api=50")
    if len(parts) == 1 and "=" not in parts[0]:
        return [(parts[0], 1)]
    out: list[tuple[str, int]] = []
    for part in parts:
        model, sep, weight = part.rpartition("=")
        model = model.strip()
        if not sep or not model:
            raise ValueError(
                f"review_model with several models is model=weight pairs such as small=50,glm-5.3-opencode-go-api=50, not {part!r}"
            )
        try:
            n = int(weight.strip().removesuffix("%").strip())
        except ValueError:
            raise ValueError(f"review_model: {model}'s weight is a whole number, not {weight!r}") from None
        if n < 0:
            raise ValueError(f"review_model: {model}'s weight is not negative, not {weight!r}")
        out.append((model, n))
    if not any(n > 0 for _, n in out):
        raise ValueError("review_model: at least one model needs a weight above 0")
    return out


def canonical(spec: str) -> str:
    """The setting's normal form: a plain id stays as it is; weighted ids are kept in the order given."""
    parsed = parse(spec)
    if len(parsed) == 1 and "=" not in spec:
        return parsed[0][0]
    return ",".join(f"{m}={n}" for m, n in parsed)


def pick(spec: str, data: Mapping[str, Any]) -> str:
    """The model this pull request's reviews use (`data` has `repo` and `number`): the id itself for a plain spec, else the weighted draw."""
    parsed = parse(spec)
    if len(parsed) == 1:
        return parsed[0][0]
    text = f"{data.get('repo')}#{data.get('number')}:model"
    total = sum(n for _, n in parsed)
    at = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big") % total
    for model, n in parsed:
        if at < n:
            return model
        at -= n
    raise AssertionError("unreachable: the draw is below the total weight")
