"""A live review's model, optionally split between models: `review_model` is one model id (`small`) or alternatives (`small|glm-5.3-opencode-go-api`).

Alternatives are chosen with equal chance, once per pull request (`review/choice.py`), so a PR keeps the same id for every pass, follow-up and
resumed review (when the id is a group, a second pass prefers another of its models, `pipeline.pass_stage`; a resumed review is only resumed with the model that started it) and a re-run decides the same way. A model named twice is twice
as likely. It lets a new model be tried on real reviews and compared afterwards by the model each run recorded (`rd_review_runs.config_json`)."""

from collections.abc import Mapping
from typing import Any

from strataagent.review import choice, context


def parse(spec: str) -> list[str]:
    """`small|glm-5.3-opencode-go-api` as ["small", "glm-5.3-opencode-go-api"]; a plain id is [id]. Raises ValueError for an empty alternative."""
    models = choice.split(spec)
    if not all(models):
        raise ValueError(
            "review_model is a model id, or ids separated by | such as small|glm-5.3-opencode-go-api; none may be empty"
        )
    return models


def canonical(spec: str) -> str:
    return choice.SEP.join(parse(spec))


def pick(spec: str, data: Mapping[str, Any]) -> str:
    """The model this pull request's reviews use (`data` has `repo` and `number`): the id itself for a plain spec, else its draw."""
    return choice.pick(parse(spec), data, "model")


def pick_for(rt: Any, data: Mapping[str, Any]) -> str:
    """The model this pull request's reviews use under the runtime `rt`: `pick`, but with `review_context_route` on and the pull request's size in `data`
    (`pr_lines`, `pr_files`) each alternative's chance is scaled by how likely the review is to stay under its limit (`context.weights`). Without a size the
    draw is the equal one, so a caller that does not know it (a status line before the review starts) must not name the model."""
    if data.get("requested_model"):  # a large or follow-up review somebody asked for (dispatcher)
        return str(data["requested_model"])
    models = parse(rt.model)
    size = context.size_of(data) if getattr(rt, "context_route", False) else None
    if size is None or len(models) == 1:
        return choice.pick(models, data, "model")
    return context.pick_weighted(models, context.weights(models, rt.context_limits, size), data, "model")


def routed(rt: Any) -> bool:
    """True when the draw depends on the pull request's size, so a caller without it cannot know the model."""
    return bool(getattr(rt, "context_route", False)) and len(parse(rt.model)) > 1


def label(rt: Any, repo: str, number: int) -> str:
    """The model to name in a status line written before the pull request is sized: the draw, or "" when the draw depends on the size (`routed`)."""
    return "" if routed(rt) else pick(rt.model, {"repo": repo, "number": number})
