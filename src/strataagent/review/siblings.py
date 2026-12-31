"""`repo` on the reading tools: read another repository of the same owner, such as the service whose API the pull request calls.

Why: a contract that lives in a sibling repository could only be guessed at from the caller's side, and four reviews ended saying so (problem
reports, December 2026). The repository's default branch is fetched once per commit and read with the same tools as the checkout.

A private repository is read only when the repository under review is itself private, so that nothing private can be quoted into a public
review, or when the owner has listed it as safe to read (`private_readable` in review.json). Only the reviewed repository's owner is read."""

import contextlib
import logging
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

from strata_python.gitrepo import Checkout, CheckoutError, checkout

from strataagent import repotools
from strataagent.repotools import RepoView, err, safe_path
from strataagent.review.dependency import Unavailable, prune
from strataagent.tools import ToolContext, ToolResult, ToolSpec

log = logging.getLogger(__name__)

KEEP_S = 3 * 24 * 3600
_REF = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./@+-]{0,199}\Z")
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
    readable: list[str] = field(default_factory=list[str])  # private `owner/name`s a public review may read
    _views: dict[tuple[str, str], tuple[RepoView, str]] = field(
        default_factory=dict[tuple[str, str], tuple[RepoView, str]], init=False
    )

    def _info(self, slug: str) -> dict[str, Any]:
        try:
            return self.get(f"/repos/{slug}")
        except Exception as e:
            raise Unavailable(f"{slug} cannot be read: no such repository, or no access to it.") from e

    def _sha(self, slug: str, branch: str, ref: str) -> str:
        """The commit `ref` names (a commit, tag or branch, a version with or without its `v`), else the default branch's head."""
        if not ref:
            try:
                return str(self.get(f"/repos/{slug}/commits/{branch}")["sha"])
            except Exception as e:
                raise Unavailable(f"the head of {slug}'s {branch} cannot be read.") from e
        if _REF.match(ref) and ".." not in ref:
            for word in (ref, ref.removeprefix("v") if ref.startswith("v") else f"v{ref}"):
                with contextlib.suppress(Exception):
                    return str(self.get(f"/repos/{slug}/commits/{word}")["sha"])
        raise Unavailable(
            f"{slug} has no commit, tag or branch {ref!r}: omit `at` for its default branch, or use Dependency (if offered) for "
            "the version this repository's lock file pins."
        )

    def seen(self) -> list[tuple[str, RepoView]]:
        """The sibling repositories already read in this review, by name."""
        return [(name, held[0]) for (name, _), held in self._views.items()]

    def view(self, name: str, ref: str = "") -> tuple[RepoView, str]:
        """The sibling at `ref` (its default branch when empty) as a checkout, and `owner/name@sha` with what was asked for."""
        owner, mine = self.repo.split("/", 1)
        name = name.removeprefix(f"{owner}/")
        if not _NAME.match(name) or name in (".", ".."):
            raise Unavailable(f"`repo` is the name of a repository of {owner}, such as {mine!r}, not {name!r}.")
        if name.lower() == mine.lower():
            raise Unavailable("that is the repository under review: use ReadFile and Grep.")
        if (name, ref) in self._views:
            return self._views[name, ref]
        slug = f"{owner}/{name}"
        try:
            info = self._info(slug)
        except Unavailable as e:  # `listory` for `strata-listory`: the reviewed repository's own prefix
            prefix, dash, _ = mine.partition("-")
            if not dash or name.startswith(f"{prefix}-"):
                raise
            longer = f"{prefix}-{name}"
            try:
                return self.view(longer, ref)
            except Unavailable:
                raise e from None
        private = info.get("private") is not False
        # GitHub redirects a renamed or transferred repository, so a listed name is only trusted when it is still the one that answers.
        listed = str(info.get("full_name") or "").lower() == slug.lower() and slug.lower() in {
            r.lower() for r in self.readable
        }
        if private and not listed:
            own = self._info(self.repo)
            if own.get("private") is not True:
                raise Unavailable(
                    f"{slug} is private and {self.repo} is public: its contents are not read into a public review."
                )
        branch = str(info.get("default_branch") or "main")
        sha = self._sha(slug, branch, ref)
        prune(self.cache, KEEP_S)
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
        got = (RepoView(co=co), f"{slug}@{sha[:8]}, {ref or 'default branch'}")
        self._views[name, ref] = got
        return got


FACTORIES: dict[str, Callable[[RepoView], ToolSpec]] = {
    "ReadFile": repotools.make_read_file,
    "Grep": repotools.make_grep,
    "Definition": repotools.make_definition,
    "Outline": repotools.make_outline,
    "ListFiles": repotools.make_list_files,
}

SAYS = (
    "`repo` (a repository name) searches another repository of the same owner at its default branch instead, for a contract this "
    "one relies on (an API's routes and schemas, a shared library)."
)


def with_repo(spec: ToolSpec, siblings: Siblings) -> ToolSpec:
    """`spec` (one of `FACTORIES`) with a `repo` argument that answers it from a sibling repository."""

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        name = str(args.get("repo") or "").strip()
        rest = {k: v for k, v in args.items() if k != "repo"}
        owner, mine = siblings.repo.split("/", 1)
        if name.removeprefix(f"{owner}/").lower() in ("", mine.lower()):
            own = spec.handler(ctx, rest)
            path = str(rest.get("path") or "")
            if own.is_error and path and "is not a file at" in own.text:
                # Only repositories this review has already read: a hint must not fetch or reveal anything new.
                there: list[str] = []  # once each, however many refs of it were read
                for other, held in siblings.seen():
                    where = safe_path(held.co.path, path)
                    if other not in there and not isinstance(where, str) and where[0].is_file():
                        there.append(other)
                if there:
                    own.text += f' It is in {", ".join(there)}: pass repo="{there[0]}".'
            return own
        ref = str(rest.pop("at", None) or rest.pop("ref", None) or "").strip()
        rest.pop("ref", None)
        if ref.lower() in ("head", "latest"):
            ref = ""
        if ref.lower() == "base":
            return err(
                f"`base` is a revision of the pull request, not of {name}: omit `at`, or give a tag or commit of {name}."
            )
        try:
            view, label = siblings.view(name, ref)
        except Unavailable as e:
            return err(str(e))
        except (CheckoutError, OSError, subprocess.SubprocessError) as e:
            return err(f"could not fetch {name}: {e}")
        out = FACTORIES[spec.name](view).handler(ctx, rest)
        out.text = (
            f"[{label}. Another repository, not this pull request: cite no lines of it in a finding.]\n{out.text}"
        )
        return out

    params = dict(spec.parameters)
    params["properties"] = {
        **cast(dict[str, Any], params["properties"]),
        "repo": {
            "type": "string",
            "description": "Another repository of the same owner, e.g. `strata-etch` (a private one only when the repository under review is private or the owner has allowed it); `at` then takes its tags and commits.",
        },
    }
    return replace(spec, description=f"{spec.description} {SAYS}", parameters=params, handler=handle)
