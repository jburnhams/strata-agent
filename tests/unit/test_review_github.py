import stat
from pathlib import Path

import pytest

from strataagent.review import github
from strataagent.review.github import ReviewGitHub


def script(tmp_path: Path, body: str) -> str:
    path = tmp_path / "token.sh"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def header(gh: ReviewGitHub) -> str:
    return gh._headers()["Authorization"]  # pyright: ignore[reportPrivateUsage]


def test_the_token_is_renewed_from_the_command_once_it_is_old(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    monkeypatch.setenv("STRATA_AGENT_GITHUB_TOKEN_COMMAND", script(tmp_path, "echo fresh-token review-app[bot]"))
    gh = ReviewGitHub("old-token")
    assert header(gh) == "Bearer old-token"
    clock[0] += github.TOKEN_MAX_AGE_S - 1
    assert header(gh) == "Bearer old-token"  # not old enough yet
    clock[0] += 2
    assert header(gh) == "Bearer fresh-token"
    assert gh.token == "fresh-token"  # what a checkout reads too
    clock[0] += 60
    assert header(gh) == "Bearer fresh-token"  # and not asked for again at once


def test_a_command_that_fails_keeps_the_old_token_and_asks_again_in_a_minute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [0.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    marker = tmp_path / "ran"
    monkeypatch.setenv("STRATA_AGENT_GITHUB_TOKEN_COMMAND", script(tmp_path, f"echo x >> {marker}; exit 1"))
    gh = ReviewGitHub("old-token")
    clock[0] = github.TOKEN_MAX_AGE_S + 1
    assert header(gh) == "Bearer old-token"
    assert marker.read_text().count("x") == 1
    assert header(gh) == "Bearer old-token"  # inside the minute: the command is not run again
    assert marker.read_text().count("x") == 1
    clock[0] += 61
    header(gh)
    assert marker.read_text().count("x") == 2


def test_without_a_command_the_token_is_never_renewed(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [0.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    monkeypatch.delenv("STRATA_AGENT_GITHUB_TOKEN_COMMAND", raising=False)
    gh = ReviewGitHub("pat")
    clock[0] = 10 * github.TOKEN_MAX_AGE_S
    assert header(gh) == "Bearer pat"
