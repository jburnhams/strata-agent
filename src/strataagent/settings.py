"""User settings: one JSON file, `~/.strata-agent/settings.json` (moved with `STRATA_AGENT_HOME`).

`STRATA_AGENT_MODELS_URL`, `STRATA_AGENT_DEFAULT_MODEL`, and `STRATA_AGENT_DEFAULT_PRIORITY` override the file:

  models_url        base URL of the local strata-models service (default: `http://127.0.0.1:8366`).
  default_model     default strata-models model key for new runs (default: `claude-haiku-5-5-api`, the `chat` role's model).
  default_priority  default scheduling priority: `high` (sync), `normal` (batched), or `low` (batched evals).

Pull-request review (`strata-agent review`, see docs/review.md); the GitHub token is `GITHUB_TOKEN` or `GH_TOKEN`, never a setting:

  review_repos        `owner/name` repositories `review poll` watches (comma-separated in the environment).
  review_model        model for the review run (default: the chat role's model).
  review_llm_timeout  seconds one model call may take in a review (default 1800).
  review_post         `true` posts reviews to GitHub; `false` (default) records them without posting (a dry run).
  review_diff_format  `numbered` (each new-file line carries its number) or `unified` (git's own text).

Redraw (`strata-agent redraw`, see docs/still-redraw.md):

  redraw_model        model that draws (default: the chat role's model).
  redraw_judge_model  model that judges each step; a different model from the one that draws, by default the cheaper
                      hosted model with the same role (a larger or paid model needs a stated reason)."""

from typing import Literal, cast

from strata_python.settings import ListSetting, Setting, Settings, boolean, non_empty

Priority = Literal["high", "normal", "low"]
PRIORITIES: tuple[Priority, ...] = ("high", "normal", "low")

SETTINGS = Settings(
    "strata-agent",
    [
        Setting("models_url", default="http://127.0.0.1:8366", normalise=non_empty),
        Setting("default_model", default="claude-haiku-5-5-api", normalise=non_empty),
        Setting("default_priority", default="normal", choices=list(PRIORITIES)),
        ListSetting("review_repos", sep=","),
        Setting("review_model", default="claude-haiku-5-5-api", normalise=non_empty),
        Setting("review_llm_timeout", default="1800", normalise=non_empty),
        Setting("review_post", default="false", normalise=boolean),
        Setting("review_diff_format", default="numbered", choices=["unified", "numbered"]),
        Setting("redraw_model", default="claude-haiku-5-5-api", normalise=non_empty),
        Setting("redraw_judge_model", default="gemini-3.8-flash-api", normalise=non_empty),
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


def review_repos() -> list[str]:
    """Repositories (`owner/name`) the review poller watches."""
    return SETTINGS.get_list("review_repos")


def review_llm_timeout() -> float:
    """Seconds one model call may take during a review. A slow hosted model with a long diff in context took over the 300 s default
    (the strata-models endpoint answered 504), which failed a whole review after 38 good tool calls."""
    return float(SETTINGS.get("review_llm_timeout"))


def review_model() -> str:
    return SETTINGS.get("review_model")


def review_post() -> bool:
    """Whether reviews are posted to GitHub (false: record only)."""
    return SETTINGS.get("review_post") == "true"


def review_diff_format() -> Literal["unified", "numbered"]:
    return cast(Literal["unified", "numbered"], SETTINGS.get("review_diff_format"))


def redraw_model() -> str:
    """Model that draws in a redraw run."""
    return SETTINGS.get("redraw_model")


def redraw_judge_model() -> str:
    """Model that judges each step of a redraw run (a different model from the drawer)."""
    return SETTINGS.get("redraw_judge_model")
