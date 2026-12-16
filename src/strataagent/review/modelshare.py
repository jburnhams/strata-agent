"""A live review's model, optionally split between models: `review_model` is one model id (`small`) or alternatives (`small|glm-5.3-opencode-go-api`).

Alternatives are chosen with equal chance, once per pull request (`review/choice.py`), so a PR keeps the same model for every pass, follow-up and
resumed review (a resumed review is only resumed with the model that started it) and a re-run decides the same way. A model named twice is twice
as likely. It lets a new model be tried on real reviews and compared afterwards by the model each run recorded (`rd_review_runs.config_json`)."""

from collections.abc import Mapping
from typing import Any

from strataagent.review import choice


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
