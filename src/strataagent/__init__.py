"""strataagent: Strata agent platform (Keel Core) on top of strata-models."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("strata-agent")  # pyproject.toml is the one place the version lives
except PackageNotFoundError:
    __version__ = "0+unknown"  # running from a source tree that was never installed
