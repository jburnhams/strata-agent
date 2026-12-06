"""A real git repository to review: a base branch that moved on after a PR branch was cut, and the PR's head.

Fetched over `file://` like a remote, so the review code runs its real checkout, merge-base and diff against it."""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "tester",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "tester",
    "GIT_CONFIG_GLOBAL": os.devnull,
}

APP_BEFORE = """\
def total(items):
    out = 0
    for item in items:
        out += item.price
    return out


def first(items):
    return items[0]
"""

APP_AFTER = """\
def total(items):
    out = 0
    for item in items:
        out += item.price * item.qty
    return out


def first(items):
    return items[0]


def average(items):
    return total(items) / len(items)
"""


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
        env={**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **GIT_ENV},
    )
    return done.stdout.strip()


@dataclass
class Remote:
    path: Path
    url: str
    base: str  # the commit the PR branch was cut from (the merge-base)
    main_tip: str  # the base branch after it moved on
    head: str  # the PR's head


def make_remote(root: Path) -> Remote:
    repo = root / "remote"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    (repo / "src").mkdir()
    (repo / "docs").mkdir()
    (repo / "src" / "app.py").write_text(APP_BEFORE)
    (repo / "docs" / "old.md").write_text("# Old\n\nSome words about the app.\n")
    (repo / "uv.lock").write_text("".join(f"pkg{i} = 1\n" for i in range(100)))
    (repo / "README.md").write_text("readme\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "base")
    base = git(repo, "rev-parse", "HEAD")

    git(repo, "checkout", "-q", "-b", "pr")
    (repo / "src" / "app.py").write_text(APP_AFTER)
    git(repo, "mv", "docs/old.md", "docs/new.md")
    (repo / "docs" / "new.md").write_text("# Old\n\nSome words about the app.\nAnd one more sentence, added.\n")
    (repo / "uv.lock").write_text("".join(f"pkg{i} = 2\n" for i in range(100)))
    (repo / "logo.bin").write_bytes(b"\x00\x01\x02binary")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text("def test_total():\n    assert True\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "pr")
    head = git(repo, "rev-parse", "HEAD")

    git(repo, "checkout", "-q", "main")
    (repo / "other.txt").write_text("landed on main after the PR branched\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "main moves on")
    main_tip = git(repo, "rev-parse", "HEAD")
    return Remote(path=repo, url=repo.as_uri(), base=base, main_tip=main_tip, head=head)
