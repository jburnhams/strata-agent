"""`OtherRepo`: a sibling repository read at its default branch, and a private one into a public review only when the owner listed it."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session
from strata_python.gitrepo import Checkout

from strataagent.repotools import RepoView
from strataagent.review import batching, config, pipeline, runtime, siblings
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
        return {"private": private[slug], "default_branch": "main", "full_name": slug}

    return siblings.Siblings("me/web", tmp_path / "cache", get=get, url=lambda _slug: repo.as_uri())


def call(sources: siblings.Siblings, db_session: Session, tool: str = "ListFiles", **args: object) -> ToolResult:
    view = RepoView(co=Checkout(path=Path.cwd(), url="", head_sha="a" * 40, base_sha=""))
    spec = siblings.with_repo(siblings.FACTORIES[tool](view), sources)
    return spec.handler(ToolContext(session=db_session, run_id=1), dict(args))


def test_a_sibling_is_listed_searched_and_read(tmp_path: Path, remote: tuple[Path, str], db_session: Session) -> None:
    sources = make(tmp_path, remote, private={"me/api": False, "me/web": False})
    assert "app.py" in call(sources, db_session, repo="api").text
    assert "app.py:1:" in call(sources, db_session, "Grep", repo="me/api", pattern="create_model").text
    assert "app.py:1" in call(sources, db_session, "Definition", repo="api", name="create_model").text
    assert "category" in call(sources, db_session, "ReadFile", repo="api", path="app.py").text
    out = call(sources, db_session, "Outline", repo="api", path="app.py")
    assert "not this pull request" in out.text
    # A second review reuses the fetched copy.
    again = make(tmp_path, remote, private={"me/api": False, "me/web": False})
    assert "app.py" in call(again, db_session, repo="api").text
    assert len(list((tmp_path / "cache").iterdir())) == 1


def test_a_name_without_the_family_prefix_is_found(
    tmp_path: Path, remote: tuple[Path, str], db_session: Session
) -> None:
    sources = make(tmp_path, remote, private={"me/strata-api": False, "me/strata-web": False})
    sources.repo = "me/strata-web"
    out = call(sources, db_session, repo="api")
    assert "app.py" in out.text
    assert "me/strata-api@" in out.text
    assert "me/nothing cannot be read" in call(sources, db_session, repo="nothing").text


def test_a_private_sibling_is_read_only_into_a_private_review(
    tmp_path: Path, remote: tuple[Path, str], db_session: Session
) -> None:
    public = make(tmp_path, remote, private={"me/api": True, "me/web": False})
    refused = call(public, db_session, repo="api")
    assert refused.is_error
    assert "is private" in refused.text
    private = make(tmp_path, remote, private={"me/api": True, "me/web": True})
    assert "app.py" in call(private, db_session, repo="api").text


def test_a_public_review_reads_a_private_sibling_the_owner_listed(
    tmp_path: Path, remote: tuple[Path, str], db_session: Session
) -> None:
    sources = make(tmp_path, remote, private={"me/api": True, "me/web": False})
    sources.readable = ["me/other"]
    assert "is private" in call(sources, db_session, repo="api").text
    sources.readable = ["Me/API"]
    assert "app.py" in call(sources, db_session, repo="api").text


def test_a_listed_name_that_redirects_elsewhere_stays_private(
    tmp_path: Path, remote: tuple[Path, str], db_session: Session
) -> None:
    sources = make(tmp_path, remote, private={"me/api": True, "me/web": False})
    sources.readable = ["me/api"]
    was = sources.get
    sources.get = lambda path: {**was(path), "full_name": "other/api"}
    assert "is private" in call(sources, db_session, repo="api").text


def test_the_list_in_review_json_reaches_the_reading_tools(
    tmp_path: Path, remote: tuple[Path, str], db_session: Session
) -> None:
    config.config_path().parent.mkdir(parents=True, exist_ok=True)
    config.config_path().write_text('{"private_readable": ["me/api"]}', encoding="utf-8")
    sources = pipeline.siblings_for(runtime.make_runtime(), "me/web")
    github = make(tmp_path, remote, private={"me/api": True, "me/web": False})  # GitHub itself is what is stood in for
    sources.get, sources.url = github.get, github.url
    assert "app.py" in call(sources, db_session, repo="api").text
    with pytest.raises(ValidationError, match="private_readable"):
        config.ReviewConfig.model_validate({"private_readable": ["api"]})


def test_a_batched_read_takes_repo_on_one_item(tmp_path: Path, remote: tuple[Path, str], db_session: Session) -> None:
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine" / "app.py").write_text("own file\n")
    view = RepoView(co=Checkout(path=tmp_path / "mine", url="", head_sha="a" * 40, base_sha=""))
    sources = make(tmp_path, remote, private={"me/api": False, "me/web": False})
    [read] = batching.batch_tools([siblings.with_repo(siblings.FACTORIES["ReadFile"](view), sources)])
    assert "repo" in read.parameters["properties"]["reads"]["items"]["properties"]
    ctx = ToolContext(session=db_session, run_id=1)
    out = read.handler(ctx, {"reads": [{"path": "app.py"}, {"path": "app.py", "repo": "api"}]})
    assert "own file" in out.text
    assert "=== api:app.py" in out.text
    assert "create_model" in out.text
    [plain] = batching.batch_tools([siblings.FACTORIES["ReadFile"](view)])
    refused = plain.handler(ctx, {"reads": [{"path": "app.py", "repo": "api"}]})
    assert refused.is_error
    assert "not available here" in refused.text


def test_names_that_are_not_a_sibling_are_refused(
    tmp_path: Path, remote: tuple[Path, str], db_session: Session
) -> None:
    sources = make(tmp_path, remote, private={"me/web": False})
    for name in ("other/api", "..", "missing"):
        assert call(sources, db_session, repo=name).is_error, name
    # No `repo`, or the repository under review by name, is the checkout itself.
    assert not call(sources, db_session, repo="web").is_error


def test_a_tag_or_version_reads_the_sibling_there_and_says_so(
    tmp_path: Path, remote: tuple[Path, str], db_session: Session
) -> None:
    repo, sha = remote
    git(repo, "tag", "v1.2.0")
    asked: list[str] = []

    def get(path: str) -> dict[str, Any]:
        asked.append(path)
        if "/commits/" not in path:
            return {"private": False, "default_branch": "main"}
        if path.endswith(("/main", "/v1.2.0")):
            return {"sha": sha}
        raise RuntimeError("404")

    sources = siblings.Siblings("me/web", tmp_path / "cache", get=get, url=lambda _slug: repo.as_uri())
    out = call(sources, db_session, "ReadFile", repo="api", at="1.2.0", path="app.py")
    assert not out.is_error
    assert f"me/api@{sha[:8]}, 1.2.0" in out.text
    assert "/repos/me/api/commits/v1.2.0" in asked
    missing = call(sources, db_session, "ReadFile", repo="api", at="9.9", path="app.py")
    assert missing.is_error
    assert "no commit, tag or branch '9.9'" in missing.text
    assert "revision of the pull request" in call(sources, db_session, repo="api", at="base").text


def test_a_missing_path_names_the_sibling_that_has_it_once(
    tmp_path: Path, remote: tuple[Path, str], db_session: Session
) -> None:
    repo, _ = remote
    (repo / "only_there.py").write_text("x = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "one more")
    sources = make(tmp_path, (repo, git(repo, "rev-parse", "HEAD")), private={"me/api": False, "me/web": False})
    call(sources, db_session, "ReadFile", repo="api", path="only_there.py")
    call(sources, db_session, "ReadFile", repo="api", at="v1", path="only_there.py")
    out = call(sources, db_session, "ReadFile", path="only_there.py")
    assert out.text.endswith('It is in api: pass repo="api".')
