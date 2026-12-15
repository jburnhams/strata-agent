import subprocess
import sys
from pathlib import Path

import pytest

from strataagent.review import github
from strataagent.review.github import ReviewGitHub


def script(tmp_path: Path, body: str) -> str:
    """A command (a Python script, so it runs the same on every OS) that runs `body`; paths are written with forward slashes for shlex."""
    path = tmp_path / "token.py"
    path.write_text(f"import sys\n{body}\n")
    return f'"{Path(sys.executable).as_posix()}" "{path.as_posix()}"'


def header(gh: ReviewGitHub) -> str:
    return gh._headers()["Authorization"]  # pyright: ignore[reportPrivateUsage]


def test_the_token_is_renewed_from_the_command_once_it_is_old(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    monkeypatch.setenv(
        "STRATA_AGENT_GITHUB_TOKEN_COMMAND", script(tmp_path, "print('fresh-token-0123456789abcdef review-app[bot]')")
    )
    gh = ReviewGitHub("old-token")
    assert header(gh) == "Bearer old-token"
    clock[0] += github.TOKEN_MAX_AGE_S - 1
    assert header(gh) == "Bearer old-token"  # not old enough yet
    clock[0] += 2
    assert header(gh) == "Bearer fresh-token-0123456789abcdef"
    assert gh.token == "fresh-token-0123456789abcdef"  # what a checkout reads too
    clock[0] += 60
    assert header(gh) == "Bearer fresh-token-0123456789abcdef"  # and not asked for again at once


def test_a_command_that_fails_keeps_the_old_token_and_asks_again_in_a_minute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [0.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    marker = tmp_path / "ran"
    monkeypatch.setenv(
        "STRATA_AGENT_GITHUB_TOKEN_COMMAND",
        script(tmp_path, f"open({marker.as_posix()!r}, 'a').write('x')\nsys.exit(1)"),
    )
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


def test_a_checkout_reads_a_renewed_token_through_fresh_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [0.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    monkeypatch.setenv(
        "STRATA_AGENT_GITHUB_TOKEN_COMMAND", script(tmp_path, "print('fresh-token-0123456789abcdef bot')")
    )
    gh = ReviewGitHub("old-token")
    clock[0] = github.TOKEN_MAX_AGE_S + 5  # no API call since: only the checkout asks
    assert gh.fresh_token() == "fresh-token-0123456789abcdef"


def test_an_installation_token_with_dots_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    """A GitHub App installation token is now about 380 characters with dots in it; the renewal once refused it as "no token" and the
    review posted with an expired one (401 Bad credentials, 22 reviews between 2026-12-12 and 12-14)."""
    token = "ghs_" + "A1b2C3d4" * 6 + ".eyJhbGciOiJ" + "x" * 300 + "." + "Z" * 40
    clock = [0.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    monkeypatch.setenv("STRATA_AGENT_GITHUB_TOKEN_COMMAND", "token-command")
    done = subprocess.CompletedProcess([], 0, stdout=f"{token} review-app[bot]\n")
    monkeypatch.setattr(github.subprocess, "run", lambda *a, **k: done)
    gh = ReviewGitHub("old-token")
    clock[0] = github.TOKEN_MAX_AGE_S + 5
    assert gh.fresh_token() == token


def test_dotted_words_that_are_not_tokens_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [0.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    monkeypatch.setenv("STRATA_AGENT_GITHUB_TOKEN_COMMAND", "token-command")
    done = subprocess.CompletedProcess([], 0, stdout="renewal.failed.retry.later x\n")
    monkeypatch.setattr(github.subprocess, "run", lambda *a, **k: done)
    gh = ReviewGitHub("old-token")
    clock[0] = github.TOKEN_MAX_AGE_S + 5
    assert gh.fresh_token() == "old-token"


@pytest.mark.parametrize("body", ["print('warning: no network')", "print()", "print('x')"])
def test_a_command_that_prints_no_token_leaves_the_old_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str
) -> None:
    clock = [0.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    monkeypatch.setenv("STRATA_AGENT_GITHUB_TOKEN_COMMAND", script(tmp_path, body))
    gh = ReviewGitHub("old-token")
    clock[0] = github.TOKEN_MAX_AGE_S + 5
    assert gh.fresh_token() == "old-token"


def test_a_command_that_does_not_parse_keeps_the_old_token(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [0.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    monkeypatch.setenv("STRATA_AGENT_GITHUB_TOKEN_COMMAND", "echo 'unbalanced")
    gh = ReviewGitHub("old-token")
    clock[0] = github.TOKEN_MAX_AGE_S + 5
    assert gh.fresh_token() == "old-token"
