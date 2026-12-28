"""`ViewImage`: the base, the head and what differs, as one picture the reviewer sees."""

import io
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent import artifacts
from strataagent.repotools import RepoView
from strataagent.review import images, shares, toolnotes
from strataagent.review.diff import build_diff
from strataagent.tools import ToolContext, ToolResult
from tests.utils.gitfixtures import git


def _png(colour: str, spot: str | None = None, size: tuple[int, int] = (20, 10)) -> bytes:
    im = Image.new("RGB", size, colour)
    if spot:
        im.paste(spot, (2, 3, 6, 7))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def view(tmp_path: Path) -> RepoView:
    repo = tmp_path / "remote"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    for name, data in (("shot.png", _png("white")), ("same.png", _png("blue")), ("gone.png", _png("green"))):
        (repo / name).write_bytes(data)
    (repo / "broken.png").write_bytes(b"version https://git-lfs.github.com/spec/v1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "base")
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "pr")
    (repo / "shot.png").write_bytes(_png("white", "black"))
    (repo / "new.png").write_bytes(_png("red", size=(8, 8)))
    (repo / "gone.png").unlink()
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "pr")
    head = git(repo, "rev-parse", "HEAD")
    return RepoView(co=checkout(repo.as_uri(), head, base, tmp_path / "work"))


def call(view: RepoView, db_session: Session, root: Path, **args: object) -> ToolResult:
    ctx = ToolContext(session=db_session, run_id=None, artifact_root=root)  # pyright: ignore[reportArgumentType]
    return images.make_view_image(view).handler(ctx, dict(args))


def test_a_changed_picture_is_shown_beside_its_base_with_the_differences(
    view: RepoView, db_session: Session, tmp_path: Path
) -> None:
    out = call(view, db_session, tmp_path, path="shot.png")
    assert not out.is_error, out.text
    assert "16 pixels differ (8.00%), within x=2-6, y=3-7" in out.text
    assert len(out.image_refs) == 1
    meta, data = artifacts.read_bytes(db_session, out.image_refs[0], root=tmp_path)
    assert meta.media_type == "image/png"
    with Image.open(io.BytesIO(data)) as sheet:
        assert sheet.size == (20 * 3 + 2 * images.PANEL_GAP, 10 + images.LABEL_HEIGHT)
    assert "no pixel differs" in call(view, db_session, tmp_path, path="same.png").text


def test_one_version_alone_and_pictures_on_one_side_only(view: RepoView, db_session: Session, tmp_path: Path) -> None:
    assert "shot.png at" in call(view, db_session, tmp_path, path="shot.png", at="base").text
    assert "only version" in call(view, db_session, tmp_path, path="new.png").text
    assert "only version" in call(view, db_session, tmp_path, path="gone.png").text
    assert call(view, db_session, tmp_path, path="new.png", at="base").is_error


def test_what_cannot_be_shown_says_why(view: RepoView, db_session: Session, tmp_path: Path) -> None:
    assert "not a picture" in call(view, db_session, tmp_path, path="a.svg").text
    assert call(view, db_session, tmp_path, path="../x.png").is_error
    assert "cannot view broken.png" in call(view, db_session, tmp_path, path="broken.png", at="head").text


def test_it_is_offered_only_for_changed_pictures_and_a_model_that_takes_them(view: RepoView) -> None:
    assert images.changed_images(build_diff(view.co)) == ["gone.png", "new.png", "shot.png"]
    assert images.sees_images("codex/gpt-6-luna")
    assert not images.sees_images("some/text-model")
    now = shares.effective({"ViewImage": 100})
    data = {"repo": "o/r", "number": 1, "head_sha": "a" * 40}
    assert not toolnotes.is_offered("ViewImage", now, data)
    assert toolnotes.is_offered("ViewImage", now, {**data, "view_images": True})
