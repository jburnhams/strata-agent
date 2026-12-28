"""`OtherRepo`: a sibling repository read at its default branch, and never a private one into a public review."""

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent.review import siblings
from strataagent.tools import ToolContext, ToolResult
from tests.utils.gitfixtures import git


@pytest.fixture
def remote(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "api"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    (repo / "app.py").write_text("def create_model(name, category):\n    return name\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "api")
    return repo, git(repo, "rev-parse", "HEAD")


def make(tmp_path: Path, remote: tuple[Path, str], *, private: dict[str, bool]) -> siblings.Siblings:
    repo, sha = remote

    def get(path: str) -> dict[str, Any]:
        slug = "/".join(path.split("/")[2:4])
        if slug not in private:
            raise RuntimeError("404")
        if "/commits/" in path:
            return {"sha": sha}
        return {"private": private[slug], "default_branch": "main"}

    return siblings.Siblings("me/web", tmp_path / "cache", get=get, url=lambda _slug: repo.as_uri())


def call(sources: siblings.Siblings, db_session: Session, **args: object) -> ToolResult:
    return siblings.make_other_repo(sources).handler(ToolContext(session=db_session, run_id=1), dict(args))


def test_a_sibling_is_listed_searched_and_read(tmp_path: Path, remote: tuple[Path, str], db_session: Session) -> None:
    sources = make(tmp_path, remote, private={"me/api": False, "me/web": False})
    assert "app.py" in call(sources, db_session, repo="api").text
    assert "app.py:1:" in call(sources, db_session, repo="me/api", pattern="create_model").text
    assert "app.py:1" in call(sources, db_session, repo="api", symbol="create_model").text
    assert "category" in call(sources, db_session, repo="api", path="app.py").text
    out = call(sources, db_session, repo="api", path="app.py", outline=True)
    assert "not this pull request" in out.text
    # A second review reuses the fetched copy.
    again = make(tmp_path, remote, private={"me/api": False, "me/web": False})
    assert "app.py" in call(again, db_session, repo="api").text
    assert len(list((tmp_path / "cache").iterdir())) == 1


def test_a_private_sibling_is_read_only_into_a_private_review(
    tmp_path: Path, remote: tuple[Path, str], db_session: Session
) -> None:
    public = make(tmp_path, remote, private={"me/api": True, "me/web": False})
    refused = call(public, db_session, repo="api")
    assert refused.is_error
    assert "is private" in refused.text
    private = make(tmp_path, remote, private={"me/api": True, "me/web": True})
    assert "app.py" in call(private, db_session, repo="api").text


def test_names_that_are_not_a_sibling_are_refused(
    tmp_path: Path, remote: tuple[Path, str], db_session: Session
) -> None:
    sources = make(tmp_path, remote, private={"me/web": False})
    for name in ("", "other/api", "..", "web", "missing"):
        assert call(sources, db_session, repo=name).is_error, name
