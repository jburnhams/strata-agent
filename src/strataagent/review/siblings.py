"""`OtherRepo`: read another repository of the same owner, such as the service whose API the pull request calls.

Why: a contract that lives in a sibling repository could only be guessed at from the caller's side, and four reviews ended saying so (problem
reports, December 2026). The repository's default branch is fetched once per commit and read with the same tools as the checkout.

A private repository is read only when the repository under review is itself private, so that nothing private can be quoted into a public
review. Only the reviewed repository's owner is read."""

import logging
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from strata_python.gitrepo import Checkout, CheckoutError, checkout

from strataagent import repotools
from strataagent.repotools import RepoView, err
from strataagent.review.dependency import Unavailable
from strataagent.tools import ToolContext, ToolResult, ToolSpec

log = logging.getLogger(__name__)

KEEP_S = 3 * 24 * 3600
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}\Z")

# `get(path)` is the GitHub REST API: the JSON at that path.
Get = Callable[[str], dict[str, Any]]


@dataclass
class Siblings:
    repo: str  # the repository under review, `owner/name`
    cache: Path
    get: Get
    token: Callable[[], str] = lambda: ""
    url: Callable[[str], str] = lambda slug: f"https://github.com/{slug}.git"
    _views: dict[str, tuple[RepoView, str]] = field(default_factory=dict[str, tuple[RepoView, str]], init=False)

    def _info(self, slug: str) -> dict[str, Any]:
        try:
            return self.get(f"/repos/{slug}")
        except Exception as e:
            raise Unavailable(f"{slug} cannot be read: no such repository, or no access to it.") from e

    def view(self, name: str) -> tuple[RepoView, str]:
        """The sibling's default branch as a checkout, and `owner/name@sha`."""
        owner, mine = self.repo.split("/", 1)
        name = name.removeprefix(f"{owner}/")
        if not _NAME.match(name) or name in (".", ".."):
            raise Unavailable(f"`repo` is the name of a repository of {owner}, such as {mine!r}, not {name!r}.")
        if name.lower() == mine.lower():
            raise Unavailable("that is the repository under review: use ReadFile and Grep.")
        if name in self._views:
            return self._views[name]
        slug = f"{owner}/{name}"
        info = self._info(slug)
        private = info.get("private") is not False
        if private:
            own = self._info(self.repo)
            if own.get("private") is not True:
                raise Unavailable(
                    f"{slug} is private and {self.repo} is public: its contents are not read into a public review."
                )
        branch = str(info.get("default_branch") or "main")
        try:
            sha = str(self.get(f"/repos/{slug}/commits/{branch}")["sha"])
        except Exception as e:
            raise Unavailable(f"the head of {slug}'s {branch} cannot be read.") from e
        self._prune()
        dest = self.cache / f"{owner}-{name}-{sha[:16]}"
        if not (dest / ".git").is_dir():
            self.cache.mkdir(parents=True, exist_ok=True)
            fresh = Path(tempfile.mkdtemp(prefix="fetch-", dir=self.cache))
            try:
                checkout(self.url(slug), sha, "", fresh, token=self.token() if private else None)
                try:
                    fresh.rename(dest)
                except OSError:  # another review fetched it first
                    if not (dest / ".git").is_dir():
                        raise
            finally:
                shutil.rmtree(fresh, ignore_errors=True)
        dest.touch()
        co = Checkout(
            path=dest, url=self.url(slug), head_sha=sha, base_sha=sha, token=self.token() if private else None
        )
        got = (RepoView(co=co), f"{slug}@{sha[:8]}")
        self._views[name] = got
        return got

    def _prune(self) -> None:
        if not self.cache.is_dir():
            return
        for old in self.cache.iterdir():
            try:
                if time.time() - old.stat().st_mtime > KEEP_S:
                    shutil.rmtree(old, ignore_errors=True)
            except OSError:
                continue


def make_other_repo(siblings: Siblings) -> ToolSpec:
    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        name = str(args.get("repo") or "").strip()
        if not name:
            return err("repo is required: the name of another repository of the same owner.")
        try:
            view, label = siblings.view(name)
        except Unavailable as e:
            return err(str(e))
        except (CheckoutError, OSError, subprocess.SubprocessError) as e:
            return err(f"could not fetch {name}: {e}")
        path = str(args.get("path") or "").strip().strip("/")
        pattern, symbol = str(args.get("pattern") or ""), str(args.get("symbol") or "").strip()
        if symbol:
            out = repotools.make_definition(view).handler(ctx, {"name": symbol})
        elif pattern:
            call = {k: args[k] for k in ("context", "ignore_case", "fixed", "function", "glob") if k in args}
            out = repotools.make_grep(view).handler(
                ctx, {**call, "pattern": pattern, **({"paths": [path]} if path else {})}
            )
        elif path and (view.co.path / path).is_file():
            if args.get("outline"):
                out = repotools.make_outline(view).handler(ctx, {"path": path})
            else:
                window = {k: args[k] for k in ("lines",) if args.get(k)}
                out = repotools.make_read_file(view).handler(ctx, {"path": path, **window})
        else:
            out = repotools.make_list_files(view).handler(ctx, {"path": path})
        out.text = f"[{label}, default branch. Another repository, not this pull request: cite no lines of it in a finding.]\n{out.text}"
        return out

    return ToolSpec(
        name="OtherRepo",
        description=(
            "Read another repository of the same owner at its default branch, for a contract this repository relies on (an API's "
            "routes and schemas, a shared library). With only `repo`: the files at its root. `symbol`: where a function or class is "
            "defined. `pattern`: grep (under `path` or `glob` if given). `path` of a file: read it (`lines`: `10-80`), or its shape "
            "with `outline: true`."
        ),
        parameters={
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Repository name, e.g. `strata-etch`."},
                "symbol": {"type": "string"},
                "pattern": {"type": "string"},
                "path": {"type": "string"},
                "glob": {"type": "string"},
                "lines": {"type": "string"},
                "outline": {"type": "boolean"},
                "context": {"type": "integer"},
                "ignore_case": {"type": "boolean"},
                "fixed": {"type": "boolean"},
                "function": {"type": "boolean"},
            },
            "required": ["repo"],
        },
        handler=handle,
        read_only=True,
    )
