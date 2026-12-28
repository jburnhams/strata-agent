"""`Dependency` over a real checkout with lock files; only the registry download is faked."""

import base64
import hashlib
import io
import json
import os
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import CheckoutError, checkout

from strataagent.repotools import RepoView
from strataagent.review import dependency
from strataagent.tools import ToolContext, ToolResult
from tests.utils.gitfixtures import git

WHEEL = "https://files.pythonhosted.org/p/demo-1.2-py3-none-any.whl"
TGZ = "https://registry.npmjs.org/left/-/left-1.0.0.tgz"


def _wheel() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("demo/__init__.py", "def pad(text, width=8):\n    return text.ljust(width)\n")
        z.writestr("demo/fast.so", "binary")
        z.writestr("../escape.py", "no")
        z.writestr(".git/hooks/post-commit", "no")
    return out.getvalue()


def _tgz() -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        data = b"export const left = 1;\n"
        info = tarfile.TarInfo("package/index.js")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo("package/link")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
    return out.getvalue()


WHEEL_BYTES, TGZ_BYTES = _wheel(), _tgz()  # once: an archive carries the time it was made


@pytest.fixture
def ws(tmp_path: Path) -> RepoView:
    repo = tmp_path / "remote"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    digest = hashlib.sha256(WHEEL_BYTES).hexdigest()
    (repo / "uv.lock").write_text(
        f'[[package]]\nname = "demo"\nversion = "1.2"\nsource = {{ registry = "https://pypi.org/simple" }}\n'
        f'wheels = [{{ url = "{WHEEL}", hash = "sha256:{digest}" }}]\n\n'
        '[[package]]\nname = "evil"\nversion = "1"\nwheels = [{ url = "https://attacker.example/e.whl" }]\n\n'
        f'[[package]]\nname = "theirs"\nversion = "1"\nsource = {{ git = "https://github.com/someone/x#{"a" * 40}" }}\n\n'
        f'[[package]]\nname = "wrong"\nversion = "1"\nwheels = [{{ url = "{WHEEL}", hash = "sha256:00" }}]\n'
    )
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(TGZ_BYTES).digest()).decode()
    (repo / "web").mkdir()
    (repo / "web" / "package-lock.json").write_text(
        json.dumps({"packages": {"node_modules/left": {"version": "1.0.0", "resolved": TGZ, "integrity": integrity}}})
    )
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "c")
    head = git(repo, "rev-parse", "HEAD")
    return RepoView(co=checkout(repo.as_uri(), head, head, tmp_path / "work"))


def deps_for(ws: RepoView, tmp_path: Path, fetched: list[str]) -> dependency.Dependencies:
    def fetch(url: str) -> bytes:
        fetched.append(url)
        return {WHEEL: WHEEL_BYTES, TGZ: TGZ_BYTES}[url]

    return dependency.Dependencies(ws, tmp_path / "cache", fetch=fetch)


def test_the_locked_version_is_fetched_once_and_read(ws: RepoView, tmp_path: Path, db_session: Session) -> None:
    fetched: list[str] = []
    tool = dependency.make_dependency(deps_for(ws, tmp_path, fetched))

    def ask(**args: object) -> ToolResult:
        out = tool.handler(ToolContext(session=db_session, run_id=1), dict(args))
        assert not out.is_error, out.text
        return out

    listed = ask(name="Demo").text
    assert listed.startswith("[demo 1.2, python, from uv.lock.")
    assert "demo/" in listed
    assert "def pad(text, width=8):" in ask(name="demo", symbol="pad").text
    assert "demo/__init__.py:2:" in ask(name="demo", pattern="ljust").text
    assert "return text.ljust" in ask(name="demo", path="demo/__init__.py", lines="2-2").text
    assert "def pad" in ask(name="demo", path="demo/__init__.py", outline=True).text
    assert "export const left" in ask(name="left", path="index.js").text
    assert fetched == [WHEEL, TGZ]
    cache = tmp_path / "cache"
    kept = sorted(p.name for folder in cache.iterdir() for p in folder.rglob("*") if ".git" not in p.parts)
    assert kept == ["__init__.py", "demo", "index.js"]  # no binary, link or path that left the folder
    assert not (tmp_path / "escape.py").exists()
    assert not (cache / "escape.py").exists()


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("evil", "not from a public registry"),
        ("theirs", "only jburnhams's repositories"),
        ("wrong", "does not match the hash"),
        ("dem", "did you mean demo"),
    ],
)
def test_refusals_say_why(ws: RepoView, tmp_path: Path, db_session: Session, name: str, why: str) -> None:
    tool = dependency.make_dependency(deps_for(ws, tmp_path, []))
    out = tool.handler(ToolContext(session=db_session, run_id=1), {"name": name})
    assert out.is_error
    assert why in out.text


def test_lock_files_are_read_for_what_they_pin() -> None:
    cargo = (
        '[[package]]\nname = "serde"\nversion = "1.0.1"\n'
        'source = "registry+https://github.com/rust-lang/crates.io-index"\nchecksum = "ab"\n'
    )
    (pin,) = dependency.pins_of("Cargo.lock", cargo)
    assert (pin.url, pin.digest) == ("https://static.crates.io/crates/serde/serde-1.0.1.crate", "sha256:ab")
    npm = json.dumps(
        {
            "packages": {
                "node_modules/a/node_modules/@s/b": {
                    "version": "2",
                    "resolved": "git+ssh://git" + "@github.com/jburnhams/b.git#" + "c" * 40,
                }
            }
        }
    )
    (pin,) = dependency.pins_of("package-lock.json", npm)
    assert (pin.name, pin.git, pin.commit, pin.top) == ("@s/b", "https://github.com/jburnhams/b", "c" * 40, False)
    assert list(dependency.pins_of("uv.lock", "not toml [")) == []


def test_a_tarball_cannot_write_outside_its_folder(tmp_path: Path) -> None:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for name in ("package/../../up.py", "../../up.py", "/abs/up.py", "package/ok.py"):
            info = tarfile.TarInfo(name)
            info.size = 1
            t.addfile(info, io.BytesIO(b"x"))
    to = tmp_path / "a" / "b"
    to.mkdir(parents=True)
    dependency.unpack(TGZ, out.getvalue(), to)
    written = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file())
    assert all(p.startswith("a/b/") for p in written)
    assert "a/b/ok.py" in written


def test_a_download_is_bounded_and_follows_no_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    class Opener:
        def __init__(self, body: bytes) -> None:
            self.body = body

        def open(self, *_a: object, **_k: object) -> io.BytesIO:
            if not self.body:
                raise urllib.error.HTTPError(WHEEL, 302, "moved", cast(Any, None), None)
            return io.BytesIO(self.body)

    for body, why in ((b"ok", ""), (b"x" * 9, "over 8 bytes"), (b"", "could not fetch")):
        monkeypatch.setattr(urllib.request, "build_opener", lambda *_, body=body: Opener(body))
        monkeypatch.setattr(dependency, "MAX_DOWNLOAD", 8)
        if why:
            with pytest.raises(dependency.Unavailable, match=why):
                dependency.download(WHEEL)
        else:
            assert dependency.download(WHEEL) == b"ok"
    assert dependency._NoRedirect().redirect_request(None, None, 302, "", {}, "") is None  # pyright: ignore[reportPrivateUsage]


def test_arguments_versions_and_broken_archives(
    ws: RepoView, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    deps = deps_for(ws, tmp_path, [])
    tool = dependency.make_dependency(deps)

    def ask(**args: object) -> str:
        return tool.handler(ToolContext(session=db_session, run_id=1), dict(args)).text

    assert "name is required" in ask()
    assert "is pinned at 1.2, not 9" in ask(name="demo", version="9")
    with pytest.raises(dependency.Unavailable, match="could not be read"):
        dependency.unpack(TGZ, b"not a tar", tmp_path / "x")
    monkeypatch.setattr(dependency, "MAX_FILES", 0)
    with pytest.raises(dependency.Unavailable, match="too large"):
        dependency.unpack(TGZ, TGZ_BYTES, tmp_path / "y")
    assert not dependency.from_registry("https://[")


def test_a_git_dependency_is_cloned_with_the_token_only_for_a_private_repository(
    ws: RepoView, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tokens: list[str | None] = []

    def clone(url: str, head: str, base: str, to: Path, *, token: str | None = None) -> None:
        tokens.append(token)
        if "gone" in url:
            raise CheckoutError("not found")
        git(tmp_path, "init", "-q", str(to))
        git(to, "commit", "-q", "--allow-empty", "-m", "c")

    monkeypatch.setattr(dependency, "checkout", clone)
    for private, repo in ((False, "a"), (True, "b")):
        deps = dependency.Dependencies(ws, tmp_path / "cache", token=lambda: "t", private=lambda p=private: p)
        pin = dependency.Pin(
            "python", repo, "1", "uv.lock", git=f"https://github.com/jburnhams/{repo}", commit="a" * 40
        )
        deps.view(pin)
    assert tokens == [None, "t"]
    with pytest.raises(dependency.Unavailable, match="could not fetch"):
        deps.view(
            dependency.Pin("python", "g", "1", "uv.lock", git="https://github.com/jburnhams/gone", commit="b" * 40)
        )
    old = tmp_path / "cache" / "old"
    old.mkdir()
    os.utime(old, (0, 0))
    deps.view(dependency.Pin("python", "c", "1", "uv.lock", git="https://github.com/jburnhams/c", commit="c" * 40))
    assert not old.exists()
