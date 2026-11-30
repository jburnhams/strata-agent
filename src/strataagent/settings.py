"""User settings: one JSON file, `~/.strata-agent/settings.json` (moved with `STRATA_AGENT_HOME`).

`STRATA_AGENT_MODELS_URL`, `STRATA_AGENT_DEFAULT_MODEL`, and `STRATA_AGENT_DEFAULT_PRIORITY` override the file:

  models_url        base URL of the local strata-models service (default: `http://127.0.0.1:8366`).
  default_model     default strata-models model key for new runs (default: `claude-haiku-5-5-api`, the `chat` role's model).
  default_priority  default scheduling priority: `high` (sync), `normal` (batched), or `low` (batched evals)."""

from typing import Literal, cast

from strata_python.settings import Setting, Settings, non_empty

Priority = Literal["high", "normal", "low"]
PRIORITIES: tuple[Priority, ...] = ("high", "normal", "low")

SETTINGS = Settings(
    "strata-agent",
    [
        Setting("models_url", default="http://127.0.0.1:8366", normalise=non_empty),
        Setting("default_model", default="claude-haiku-5-5-api", normalise=non_empty),
        Setting("default_priority", default="normal", choices=list(PRIORITIES)),
    ],
)


def models_url() -> str:
    """Configured base URL for `strata-models`."""
    return SETTINGS.get("models_url")


def default_model() -> str:
    """Default model/role name when a run does not specify one."""
    return SETTINGS.get("default_model")


def default_priority() -> Priority:
    """Default run priority (`high`, `normal`, or `low`)."""
    return cast(Priority, SETTINGS.get("default_priority"))
