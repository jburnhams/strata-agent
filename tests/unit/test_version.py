import importlib
from importlib.metadata import PackageNotFoundError

import strataagent


def test_version_comes_from_the_installed_package_metadata():
    assert strataagent.__version__ == importlib.metadata.version("strata-agent")


def test_version_falls_back_when_the_package_was_never_installed(monkeypatch):
    def missing(_name):
        raise PackageNotFoundError

    monkeypatch.setattr("importlib.metadata.version", missing)
    try:
        assert importlib.reload(strataagent).__version__ == "0+unknown"
    finally:
        monkeypatch.undo()
        importlib.reload(strataagent)
