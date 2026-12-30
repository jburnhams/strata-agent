"""Per-machine review configuration, kept outside any repository: `~/.strata-agent/review.json` (moved with
`STRATA_AGENT_HOME`).

The checks a review may run (a compile, a type check, the tests) are named here and not read from the PR's own files,
because the PR is untrusted: a repository that names its own "check" could run anything on this machine. A check is an
argument list with no shell, run in a scratch copy of the checkout (`tools.run_check`).

    {
      "mention_allow": ["ada"],
      "private_readable": ["octo/notes"],
      "repos": {
        "octo/app": {
          "conventions": "Docstrings say why, not what. Tests use real files, never mocks.",
          "checks": {
            "compile": {"argv": ["python", "-m", "compileall", "-q", "src"], "timeout_s": 120},
            "types":   {"argv": ["uv", "run", "--frozen", "pyright", "src"], "timeout_s": 600, "env_pass": ["UV_CACHE_DIR"]}
          }
        }
      }
    }
"""

import json
from pathlib import Path
from typing import Annotated

from pydantic import Field, StringConstraints
from strata_python.contracts import ApiModel

from strataagent import settings


class CheckSpec(ApiModel):
    """One check the reviewer may run: no shell, a timeout, and only the listed environment variables passed in."""

    argv: list[str] = Field(min_length=1)
    timeout_s: int = Field(default=300, ge=1, le=3600)
    description: str = ""
    env_pass: list[str] = Field(default_factory=lambda: [])


class RepoConfig(ApiModel):
    conventions: str = ""  # added to the review's opening message, for this repository only
    checks: dict[str, CheckSpec] = Field(default_factory=lambda: {})


class ReviewConfig(ApiModel):
    mention_allow: list[str] = Field(default_factory=lambda: [])
    # Logins allowed to trigger the bot by @mention on a PR (defaults to the repo owner when empty).
    tag_allow: list[str] = Field(default_factory=lambda: [])
    require_isolation: bool = True  # refuse a check when the network cannot be cut off (see `tools.isolation_prefix`)
    # Private repositories (`owner/name`) that the owner says hold nothing sensitive: a review of a public repository
    # may read them with `repo`, although what it reads could then be quoted in public.
    private_readable: list[Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")]] = Field(
        default_factory=lambda: []
    )
    repos: dict[str, RepoConfig] = Field(default_factory=lambda: {})

    def for_repo(self, repo: str) -> RepoConfig:
        return self.repos.get(repo, RepoConfig())


def config_path() -> Path:
    return Path(settings.SETTINGS.home()) / "review.json"


def load_config(path: Path | None = None) -> ReviewConfig:
    """The configuration, or the defaults (no checks, nobody mentioned) when the file does not exist. A file that
    exists and is wrong raises, rather than quietly running a review without the checks its owner asked for."""
    target = path or config_path()
    if not target.exists():
        return ReviewConfig()
    return ReviewConfig.model_validate(json.loads(target.read_text(encoding="utf-8")))
