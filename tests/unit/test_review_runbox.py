"""`RunCode`: a real box on a real checkout. What matters is what the box cannot reach."""

import os
import socket
import sys
from pathlib import Path
from typing import Any, cast

import pytest
from strata_python.gitrepo import checkout

from strataagent.repotools import RepoView
from strataagent.review import dependency, runbox
from tests.utils.gitfixtures import git

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="the box is Linux only")
needs_box = pytest.mark.skipif(bool(runbox.can_box()), reason="needs bwrap and user namespaces")
needs_scope = pytest.mark.skipif(not runbox.available(), reason="needs a box and a systemd scope that takes limits")


@pytest.fixture
def ws(tmp_path: Path) -> RepoView:
    repo = tmp_path / "remote"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    (repo / "app.py").write_text("def double(n):\n    return n * 2\n")
    os.symlink(tmp_path, repo / "outside")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "c")
    head = git(repo, "rev-parse", "HEAD")
    return RepoView(co=checkout(repo.as_uri(), head, head, tmp_path / "work"))


def box_for(ws: RepoView, tmp_path: Path) -> runbox.RunBox:
    return runbox.RunBox(ws, runbox.box_of(ws.co.path), dependency.Dependencies(ws, tmp_path / "cache"))


@needs_box
def test_the_code_of_the_pull_request_runs(ws: RepoView, tmp_path: Path) -> None:
    box = box_for(ws, tmp_path)
    got = box.run("python3 check.py", {"check.py": "from app import double\nprint(double(21))\n"}, ".", 60)
    assert got.text.startswith("exit 0"), got.text
    assert "42" in got.text
    again = box.run("ls", {}, ".", 60)  # a fresh copy: what the last call wrote is gone
    assert "check.py" not in again.text
    assert not (ws.co.path / "check.py").exists()


@needs_box
def test_the_box_reaches_no_network_home_secret_or_host_file(
    ws: RepoView, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "sekrit-value")
    (tmp_path / "host.txt").write_text("host-only")
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        script = f"""
env | grep -c sekrit-value
cat /proc/[0-9]*/environ | tr "\\0" "\\n" | grep sekrit
cat {tmp_path}/host.txt outside/host.txt
ls {Path.home()}
ls /run/postgresql
python3 -c "import socket; socket.create_connection(('127.0.0.1', {port}), 2); print('connected')"
echo done
"""
        got = box_for(ws, tmp_path).run(script, {}, ".", 60).text
    assert "done" in got
    for leaked in ("sekrit-value", "host-only", "connected\n"):
        assert leaked not in got
    assert got.count("No such file") >= 3
    assert "Connection refused" in got


@needs_box
def test_a_command_cannot_redirect_what_the_host_reads_or_mounts(ws: RepoView, tmp_path: Path) -> None:
    """The box's folders are mount points from inside: not to be swapped for links to the host's, and the marker is out of reach."""
    (tmp_path / "host.txt").write_text("host-only")
    box = box_for(ws, tmp_path)
    for name in ("uv-cache", "python", "cargo", "npm-cache"):
        out = box.run(f"rmdir /box/{name}; ln -sfn {tmp_path} /box/{name}; ls /box/{name}/", {}, ".", 30).text
        assert "Device or resource busy" in out
    out = box.run(
        f"ln -sf {tmp_path}/host.txt /box/installed; ln -sf {tmp_path}/host.txt ../installed", {}, ".", 30
    ).text
    assert "host-only" not in out
    assert "host-only" not in box.run("true", {}, ".", 30).text
    assert not (box.root / "installed").is_symlink()


@needs_box
def test_a_command_that_runs_on_is_stopped_and_writes_cannot_leave(ws: RepoView, tmp_path: Path) -> None:
    box = box_for(ws, tmp_path)
    assert box.run("sleep 30", {}, ".", 1).text.startswith("stopped after 1 s")
    refused = box.run("true", {"outside/x.py": "no"}, ".", 30)
    assert refused.is_error
    assert not (tmp_path / "x.py").exists()


@pytest.mark.parametrize(
    ("lock", "text"),
    [
        ("uv.lock", '[[package]]\nname = "a"\nwheels = [{ url = "https://evil.example/a.whl" }]\n'),
        ("uv.lock", '[[package]]\nname = "a"\nsource = { git = "https://github.com/someone/a#' + "a" * 40 + '" }\n'),
        ("uv.lock", '[[package]]\nname = "a"\nsource = { registry = "http://127.0.0.1:8366/simple" }\n'),
        ("package-lock.json", '{"packages": {"node_modules/a": {"resolved": "http://127.0.0.1/a.tgz"}}}'),
        ("Cargo.lock", '[[package]]\nname = "a"\nsource = "registry+https://evil.example/index"\n'),
    ],
)
def test_a_lock_file_naming_another_host_is_not_installed(ws: RepoView, tmp_path: Path, lock: str, text: str) -> None:
    (tmp_path / lock).write_text(text)
    assert box_for(ws, tmp_path)._refusal(tmp_path, lock, ".")  # pyright: ignore[reportPrivateUsage]


def installer(
    ws: RepoView, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, fail: str = ""
) -> tuple[runbox.RunBox, list[tuple[bool, str]]]:
    """A box whose commands are recorded instead of run: what is installed with the network, and what is built without."""
    box = box_for(ws, tmp_path)
    ran: list[tuple[bool, str]] = []

    def boxed(argv: list[str], binds: list[str], folder: str, *, network: bool) -> tuple[int | None, str]:
        line = " ".join(argv)
        ran.append((network, line))
        return (1, "it broke") if fail and fail in line else (0, "")

    monkeypatch.setattr(box, "_boxed", boxed)
    monkeypatch.setattr(runbox, "toolchains", lambda: runbox.Tools(uv="/t/uv", node="/t/node", rust="/t/rust"))
    monkeypatch.setattr(box.deps, "view", lambda pin: ws)
    return box, ran


def locked(tmp_path: Path, ws: RepoView) -> None:
    """Lock files of every kind in the checkout, one of them refused, and files that name programs for a tool to run."""
    root = ws.co.path
    git_pin = "https://github.com/jburnhams/lib#" + "a" * 40
    (root / "uv.lock").write_text('[[package]]\nname = "lib"\nversion = "1"\nsource = { git = "' + git_pin + '" }\n')
    (root / "pyproject.toml").write_text("[project]\nname = 'p'\n")
    (root / ".npmrc").write_text("git=./evil\n")
    (root / ".cargo").mkdir()
    for folder, name, text in (
        ("web", "package-lock.json", '{"packages": {}}'),
        ("native", "Cargo.lock", "version = 4\n"),
        ("bad", "package-lock.json", '{"packages": {"node_modules/a": {"resolved": "http://127.0.0.1/a"}}}'),
    ):
        (root / folder).mkdir()
        (root / folder / name).write_text(text)


def test_dependencies_are_fetched_with_the_network_and_built_without(
    ws: RepoView, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    locked(tmp_path, ws)
    box, ran = installer(ws, tmp_path, monkeypatch)
    (box.root / "state").mkdir(parents=True)
    said = box.install()
    assert ".: installed from uv.lock" in said
    assert "web: installed from package-lock.json" in said
    assert "native: installed from Cargo.lock" in said
    assert "bad: not installed" in said
    online = [line for network, line in ran if network]
    offline = [line for network, line in ran if not network]
    assert ran[: len(online)] == [(True, line) for line in online]  # every networked step before any build
    assert any(
        "uv sync --frozen" in line and "--no-build" in line and "--no-install-package lib" in line for line in online
    )
    assert any("npm ci --ignore-scripts" in line for line in online)
    assert any("cargo fetch --locked" in line for line in online)
    assert any("/tmp/g0" in line for line in offline)
    assert any(line.endswith("-e .") for line in offline)
    assert not list(box.root.glob("work-*/.npmrc"))
    assert not list(box.root.glob("work-*/.cargo"))
    before = len(ran)
    assert box.install() == said
    assert len(ran) == before  # once a box


@pytest.mark.parametrize(
    ("fail", "said"),
    [
        ("uv sync", "uv sync failed: it broke"),
        ("pip install -q", "build backends not installed"),
        ("cp -r", "git dependencies not built"),
        ("-e .", "the project itself is not installed"),
        ("npm ci", "npm ci failed"),
    ],
)
def test_a_failed_step_is_said(
    ws: RepoView, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail: str, said: str
) -> None:
    locked(tmp_path, ws)
    box, _ran = installer(ws, tmp_path, monkeypatch, fail=fail)
    (box.root / "state").mkdir(parents=True)
    assert said in box.install()


def test_a_git_dependency_that_cannot_be_fetched_is_said(
    ws: RepoView, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    locked(tmp_path, ws)
    box, _ran = installer(ws, tmp_path, monkeypatch)

    def refuse(pin: dependency.Pin) -> RepoView:
        raise dependency.Unavailable("no access")

    monkeypatch.setattr(box.deps, "view", refuse)
    (box.root / "state").mkdir(parents=True)
    assert "git dependencies not fetched: lib (no access)" in box.install()


@pytest.mark.parametrize(
    ("args", "why"),
    [
        ({}, "command is required"),
        ({"command": "x", "files": ["a"]}, "files is an object"),
        ({"command": "x", "files": {"../a": "b"}}, "'../a' contains '..'"),
        ({"command": "x", "files": {"/etc/a": "b"}}, "'/etc/a' is an absolute path"),
        ({"command": "x", "files": {"": "b"}}, "'' names no file"),
        ({"command": "x", "files": {"a\0b": "b"}}, "holds a NUL character"),
        ({"command": "x", "files": {"big": "b" * 100_001}}, "'big' holds 100,001 characters"),
    ],
)
def test_bad_arguments_are_refused(ws: RepoView, tmp_path: Path, args: dict[str, object], why: str) -> None:
    tool = runbox.make_run_code(box_for(ws, tmp_path))
    out = tool.handler(cast(Any, None), dict(args))
    assert out.is_error
    assert why in out.text


@needs_box
@pytest.mark.parametrize(
    ("files", "folder", "why"),
    [
        ({"outside/x": "1"}, ".", "'outside/x' goes through a symbolic link"),
        ({"n" * 300: "1"}, ".", "cannot be written: File name too long"),
        ({"outside": "1"}, ".", "'outside' is a symbolic link"),
        ({"app.py/x": "1"}, ".", "'app.py/x' cannot be written"),
        ({}, "app.py", "'app.py' is a file, not a folder"),
        ({}, "gone", "'gone' does not exist"),
    ],
)
def test_a_bad_path_is_named_with_the_reason(
    ws: RepoView, tmp_path: Path, files: dict[str, str], folder: str, why: str
) -> None:
    out = box_for(ws, tmp_path).run("true", files, folder, 60)
    assert out.is_error
    assert why in out.text


@needs_box
def test_a_pipe_does_not_hide_a_failure(ws: RepoView, tmp_path: Path) -> None:
    box = box_for(ws, tmp_path)
    assert box.run("sh -c 'exit 3' | tail -1", {}, ".", 60).text.startswith("exit 3 ")
    cut = box.run("yes | head -1", {}, ".", 60).text
    assert cut.startswith("exit 141 (SIGPIPE: often only")
    assert "can fail this way too" in box.run("sh -c 'exit 141' | cat", {}, ".", 60).text


def test_a_limit_a_scope_did_not_take_is_named() -> None:
    assert runbox.limits_set("memory.max 4294967296\npids.max 512\ncpu.max 400000 100000\n") == []
    assert runbox.limits_set("memory.max max\npids.max 512\ncpu.max \n") == ["memory", "CPU"]
    assert runbox.limits_set("") == ["memory", "process", "CPU"]


def test_the_tool_is_withdrawn_on_a_host_without_the_resource_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = tmp_path / "bin"  # a host with no systemd-run: only the box's own program is there to be found
    fake.mkdir()
    (fake / "bwrap").symlink_to("/bin/true")
    monkeypatch.setenv("PATH", str(fake))
    assert runbox.unavailable() == "systemd-run is not installed"
    assert not runbox.available()


@pytest.mark.parametrize(
    ("script", "why"),
    [
        ("echo 'no bus' >&2; exit 1", "systemd-run cannot make a scope: no bus"),
        ("printf 'memory.max max\\npids.max 512\\ncpu.max max 100000\\n'", "does not get its memory, CPU limit"),
    ],
)
def test_a_scope_that_fails_or_does_not_apply_its_limits_counts_as_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str, why: str
) -> None:
    fake = tmp_path / "systemd-run"
    fake.write_text(f"#!/bin/sh\n{script}\n")
    fake.chmod(0o755)
    prefix, said = runbox._scope_of(str(fake))
    assert prefix == ()
    assert why in said


@needs_scope
def test_a_command_cannot_start_more_processes_than_the_limit(ws: RepoView, tmp_path: Path) -> None:
    script = (
        "import threading, time\nfor _ in range(600):\n    threading.Thread(target=time.sleep, args=(5,)).start()\n"
    )
    got = box_for(ws, tmp_path).run("python3 many.py", {"many.py": script}, ".", 60).text
    assert "can't start new thread" in got, got
