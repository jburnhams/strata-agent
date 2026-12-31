"""`RunCode`: run the pull request's tests, or a few lines that try its code, in a box that can reach nothing.

Why: reviewers could say what code looks like it does, not what it does; problem reports asked to run a test or a short program
(December 2026). This runs the pull request's code, so it is treated as hostile:

- Every command runs under `bwrap` with its own namespaces: no network (a loopback only, so a test may talk to itself), no home folder, a
  cleared environment (no tokens), the system and the toolchains read-only, and only the box's own folders writable. The host's services,
  the live database's socket included, are not there.
- Memory, processes and CPU are capped with a systemd scope; each file and the whole call have a size and time limit. Where the
  host cannot set all of the first three, `RunCode` is not offered (agent-design `spec/review.md` §2b).
- Nothing a command could write is read back by the host, or used by it as a mount source: each of the box's folders is bound on its own, so
  from inside it is a mount point that cannot be swapped for a link, and bwrap itself starts with an empty environment (`/proc/1/environ`).
- Each call gets a new copy of the checkout, and the host never runs anything in that copy (no git: a `.git/config` the code wrote would
  make it run programs).
- Installing dependencies needs the network, so it runs apart and runs no code of the pull request: lock files are refused if they name
  any host but the public registries or a `jburnhams` repository, `.npmrc` and `.cargo` folders are taken out of the copy (both can name
  programs to run), uv installs without building, npm with scripts off, cargo only fetches. What has to be built (the project itself and
  `jburnhams` git dependencies, fetched by the host) is built afterwards with the network off.
- Downloads and installs are kept per box, so nothing one pull request's code wrote reaches another's.
"""

import contextlib
import functools
import logging
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Generator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, cast

from strataagent.repotools import RepoView, err
from strataagent.review import dependency
from strataagent.tools import ToolContext, ToolResult, ToolSpec

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT_S = 120
MAX_TIMEOUT_S = 600
INSTALL_TIMEOUT_S = 600
TAIL_CHARS = 12_000
BACKENDS = "hatchling editables setuptools wheel"
HEAD_CHARS = 3_000
FILE_LIMIT = 2_000_000_000
MEMORY = "4G"
TASKS = "512"
MAX_FILES = 10
MAX_FILE_CHARS = 100_000


def _probe(argv: list[str]) -> bool:
    try:
        return subprocess.run(argv, capture_output=True, timeout=30).returncode == 0  # noqa: S603 - fixed arguments
    except (OSError, subprocess.SubprocessError):
        return False


def can_box() -> str:
    """Why this machine cannot box a command ('' when it can): bwrap present and allowed to make namespaces (Linux only)."""
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        return "bwrap is not installed"
    return "" if _namespaces(bwrap) else "bwrap may not make namespaces"


@functools.cache
def _namespaces(bwrap: str) -> bool:
    return _probe([bwrap, "--unshare-all", "--ro-bind", "/", "/", "--die-with-parent", "true"])


# Printed from inside a scope: the limits its own control group actually has. `systemd-run` accepts a limit whose controller was
# not delegated to the user's manager and then does not apply it, so its success proves nothing.
_READ_LIMITS = (
    r'd=/sys/fs/cgroup$(sed -n "s/^0:://p" /proc/self/cgroup); '
    'for f in memory.max pids.max cpu.max; do printf "%s " "$f"; cat "$d/$f" || echo; done'
)


def limits_set(report: str) -> list[str]:
    """Which of memory, process and CPU limits are not set, from `_READ_LIMITS`' output."""
    values = {words[0]: words[1] for line in report.splitlines() if len(words := line.split()) > 1}
    names = {"memory.max": "memory", "pids.max": "process", "cpu.max": "CPU"}
    return [name for file, name in names.items() if values.get(file, "max") == "max"]


@functools.cache
def _scope_of(run: str) -> tuple[tuple[str, ...], str]:
    """(the prefix that caps a command's memory, processes and CPU, '') or ((), why there is none)."""
    prefix = [run, "--user", "--scope", "--quiet", "--collect", "-p", f"MemoryMax={MEMORY}", "-p", "MemorySwapMax=0"]
    prefix += ["-p", f"TasksMax={TASKS}", "-p", "CPUQuota=400%", "--"]
    try:
        done = subprocess.run(  # noqa: S603 - fixed arguments
            [*prefix, "/bin/sh", "-c", _READ_LIMITS], capture_output=True, text=True, timeout=30, env=_host_env()
        )
    except (OSError, subprocess.SubprocessError) as e:
        return (), f"systemd-run failed: {e}"
    if done.returncode != 0:
        return (), f"systemd-run cannot make a scope: {done.stderr.strip()[-200:]}"
    unset = limits_set(done.stdout)
    if unset:
        return (), f"a scope does not get its {', '.join(unset)} limit (controller not delegated, or no cgroup v2)"
    return tuple(prefix), ""


def _scope() -> tuple[list[str], str]:
    run = shutil.which("systemd-run")
    if run is None:
        return [], "systemd-run is not installed"
    prefix, why = _scope_of(run)
    return list(prefix), why


def unavailable() -> str:
    """Why `RunCode` is not offered on this machine ('' when it is): it needs the box and all of its limits."""
    return can_box() or _scope()[1]


def available() -> bool:
    return not unavailable()


def _host_env() -> dict[str, str]:
    """All that bwrap and systemd-run are started with: no token is in the environment of any process in the box."""
    return {k: os.environ[k] for k in ("PATH", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}


def _where(argv: list[str]) -> str:
    """A path a toolchain prints about itself, asked from a neutral folder so no project file picks the version."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed arguments
            argv, capture_output=True, text=True, timeout=60, cwd=tempfile.gettempdir()
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


@dataclass(frozen=True)
class Tools:
    """The host's toolchains, bound read-only into the box."""

    uv: str = ""
    node: str = ""  # the install prefix (`bin/node`, `bin/npm`)
    rust: str = ""  # the sysroot (`bin/cargo`)

    def binds(self) -> list[str]:
        return [p for p in (self.uv, self.node, self.rust) if p]

    def path(self) -> str:
        found = [str(Path(self.uv).parent)] if self.uv else []
        found += [f"{p}/bin" for p in (self.node, self.rust) if p]
        return ":".join([*found, "/usr/bin", "/bin"])


@functools.cache
def toolchains() -> Tools:
    uv = shutil.which("uv") or ""
    if uv and "shims" in uv:  # a version manager's shim needs its own config: take the binary behind it
        uv = _where(["mise", "which", "uv"]) or ""
    node = _where(["node", "-p", "process.execPath"])
    return Tools(
        uv=os.path.realpath(uv) if uv else "",
        node=str(Path(node).parent.parent) if node else "",
        rust=_where(["rustc", "--print", "sysroot"]),
    )


@dataclass
class RunBox:
    """One review's box: a folder beside its checkout with the installed dependencies and the fresh copy each call runs in."""

    ws: RepoView
    root: Path  # the box
    deps: dependency.Dependencies  # fetches the git dependencies

    def _bwrap(self, argv: list[str], *, network: bool, cwd: str, extra: list[str], tools: Tools) -> list[str]:
        box = [shutil.which("bwrap") or "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
        if network:
            box.append("--share-net")
        box += ["--ro-bind", "/usr", "/usr"]
        for name in ("bin", "sbin", "lib", "lib64"):
            host = Path("/", name)
            if host.is_symlink():
                box += ["--symlink", os.readlink(host), str(host)]
            elif host.is_dir():
                box += ["--ro-bind", str(host), str(host)]
        for etc in (
            "ssl",
            "ca-certificates",
            "pki",
            "alternatives",
            "ld.so.cache",
            "passwd",
            "group",
            "nsswitch.conf",
            "hosts",
        ):
            box += ["--ro-bind-try", f"/etc/{etc}", f"/etc/{etc}"]
        if network:
            resolv = os.path.realpath("/etc/resolv.conf")
            box += ["--ro-bind-try", resolv, "/etc/resolv.conf"]
        box += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/tmp/home"]  # noqa: S108 - the box's own /tmp
        for path in tools.binds():
            box += ["--ro-bind", path, path]
        env = {"HOME": "/tmp/home", "PATH": tools.path(), "LANG": "C.UTF-8", "CI": "1"}  # noqa: S108
        for key, value in env.items():
            box += ["--setenv", key, value]
        box += extra
        return [*box, "--chdir", cwd, "--", *argv]

    @contextlib.contextmanager
    def _locked(self) -> Generator[None]:
        """One command at a time in a box: the reviewers of one pull request share it."""
        import fcntl  # Linux only, as the box is: the module is imported everywhere

        (self.root / "state").mkdir(parents=True, exist_ok=True)
        with (self.root / "lock").open("w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def _fresh_copy(self) -> Path:
        """A new copy of the checkout in a new folder: nothing an earlier command left can be in it."""
        for old in self.root.glob("work-*"):
            shutil.rmtree(old, ignore_errors=True)
        work = Path(tempfile.mkdtemp(prefix="work-", dir=self.root))
        ignore = shutil.ignore_patterns(".git", "node_modules", ".venv")
        shutil.copytree(self.ws.co.path, work, symlinks=True, ignore=ignore, dirs_exist_ok=True)
        return work

    def _run(self, argv: list[str], timeout: float) -> tuple[int | None, str]:
        """(exit code, or None when stopped for time; the output). Output goes to a file so a flood cannot fill memory."""
        prefix = _scope()[0]
        limit = shutil.which("prlimit")
        if limit:
            prefix = [*prefix, limit, f"--fsize={FILE_LIMIT}", "--core=0", "--"]
        with tempfile.TemporaryFile() as out:
            proc = subprocess.Popen(  # noqa: S603 - the command runs inside bwrap
                [*prefix, *argv],
                stdout=out,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                env=_host_env(),
            )
            try:
                code: int | None = proc.wait(timeout)
            except subprocess.TimeoutExpired:
                code = None
            finally:
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, 9)  # bwrap dies with it, and takes what it started
                proc.wait()
            size = out.seek(0, os.SEEK_END)
            out.seek(0)
            if size <= HEAD_CHARS + TAIL_CHARS:
                return code, out.read().decode(errors="replace")
            head = out.read(HEAD_CHARS).decode(errors="replace")
            out.seek(size - TAIL_CHARS)
            return code, f"{head}\n[... {size - HEAD_CHARS - TAIL_CHARS:,} bytes left out ...]\n" + out.read().decode(
                errors="replace"
            )

    # -- installing -------------------------------------------------------------------------------------------------

    def _projects(self, work: Path) -> list[tuple[str, str]]:
        """(lock file name, folder) of every lock file whose dependencies are installed."""
        found: list[tuple[str, str]] = []
        for name in ("uv.lock", "package-lock.json", "Cargo.lock"):
            for path in sorted(work.rglob(name)):
                rel = path.relative_to(work)
                if "node_modules" not in rel.parts and path.is_file() and not path.is_symlink():
                    found.append((name, rel.parent.as_posix()))
        return found[:6]

    def _refusal(self, work: Path, lock: str, folder: str) -> str:
        """Why this lock file may not be installed with the network on ('' when it may)."""
        text = (work / folder / lock).read_text(encoding="utf-8", errors="replace")
        owned = re.compile(rf"github\.com[/:]{dependency.GIT_OWNER}/", re.IGNORECASE)
        for source in re.findall(r'git\+[^"\s]+|\bgit = "[^"]*"', text):
            if not owned.search(source):
                return f"{lock} names {source}"
        for source in re.findall(r'"((?:registry|sparse)\+[^"]*)"', text):
            if source != "registry+https://github.com/rust-lang/crates.io-index":
                return f"{lock} names {source}"
        for url in dependency.lock_urls(text):
            if lock == "uv.lock" and not dependency.from_registry(url):
                return f"{lock} names {url}"
        for pin in dependency.pins_of(lock, text):
            if pin.url and not dependency.from_registry(pin.url):
                return f"{lock} takes {pin.name} from {pin.url}"
        return ""

    def _mounts(self, work: Path, projects: list[tuple[str, str]], *, offline: bool) -> tuple[list[str], str]:
        """The binds of the box's state over the copy and the environment that points the tools at it; the first venv ('' without)."""
        state = self.root / "state"
        binds = ["--bind", str(work), "/work"]
        for name in ("python", "uv-cache", "cargo", "npm-cache"):
            (state / name).mkdir(exist_ok=True)
            binds += ["--bind", str(state / name), f"/box/{name}"]
        env = {
            "UV_PYTHON_INSTALL_DIR": "/box/python",
            "UV_CACHE_DIR": "/box/uv-cache",
            "UV_LINK_MODE": "copy",
            "CARGO_HOME": "/box/cargo",
            "npm_config_cache": "/box/npm-cache",
        }
        if offline:
            env.update(UV_OFFLINE="1", UV_NO_SYNC="1", UV_FROZEN="1", UV_PYTHON_DOWNLOADS="never")
            env.update(CARGO_NET_OFFLINE="true", npm_config_offline="true")
        venv = ""
        for lock, folder in projects:
            slot = _slot(folder)
            if lock == "package-lock.json":
                (state / f"node-{slot}").mkdir(exist_ok=True)
                binds += ["--bind", str(state / f"node-{slot}"), str(PurePosixPath("/work", folder, "node_modules"))]
            elif lock == "uv.lock":
                (state / f"venv-{slot}").mkdir(exist_ok=True)
                binds += ["--bind", str(state / f"venv-{slot}"), f"/box/venv-{slot}"]
                venv = venv or f"/box/venv-{slot}"
        if venv:
            env.update(VIRTUAL_ENV=venv, UV_PROJECT_ENVIRONMENT=venv)
        for key, value in env.items():
            binds += ["--setenv", key, value]
        return binds, venv

    def _boxed(self, argv: list[str], binds: list[str], folder: str, *, network: bool) -> tuple[int | None, str]:
        cwd = str(PurePosixPath("/work", folder))
        box = self._bwrap(argv, network=network, cwd=cwd, extra=binds, tools=toolchains())
        return self._run(box, INSTALL_TIMEOUT_S)

    def _install_one(self, work: Path, lock: str, folder: str) -> tuple[str, Callable[[], list[str]] | None]:
        """Install one lock file's dependencies with the network on; what happened, and what is left to build with it off."""
        tools = toolchains()
        why = self._refusal(work, lock, folder)
        if why:
            return f"not installed: {why} (only public registries and {dependency.GIT_OWNER} repositories)", None
        binds, _ = self._mounts(work, [(lock, folder)], offline=False)

        def online(*argv: str) -> str:
            code, out = self._boxed(list(argv), binds, folder, network=True)
            return "" if code == 0 else f"{Path(argv[0]).name} {argv[1]} failed: {out.strip()[-800:]}"

        if lock == "package-lock.json":
            failed = online(
                f"{tools.node}/bin/npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--git=/usr/bin/git"
            )
            return failed or f"installed from {lock}", None
        if lock == "Cargo.lock":
            return online(f"{tools.rust}/bin/cargo", "fetch", "--locked") or f"installed from {lock}", None
        text = (work / folder / lock).read_text(encoding="utf-8", errors="replace")
        git = [p for p in dependency.pins_of(lock, text) if p.git]
        venv = f"/box/venv-{_slot(folder)}"
        sync = [tools.uv, "sync", "--frozen", "--no-config", "--no-install-project", "--no-install-workspace"]
        sync += ["--no-install-local", "--no-build", "--all-extras", "--all-groups"]
        sync += [word for p in git for word in ("--no-install-package", p.name)]
        failed = online(*sync)
        if failed:
            return failed, None
        # The build backends go into the box's cache now, so that what needs building can be built with the network off.
        backends = online(
            "/bin/sh",
            "-c",
            f"{tools.uv} venv -q /tmp/b && {tools.uv} pip install -q --no-config --python /tmp/b {BACKENDS}",
        )
        sources: list[str] = []
        unread: list[str] = []
        more: list[str] = []
        for n, pin in enumerate(git):
            try:
                view = self.deps.view(pin)
            except (dependency.Unavailable, OSError) as e:
                unread.append(f"{pin.name} ({e})")
                continue
            at = f"/gitdeps/{_slot(folder)}-{n}"
            more += ["--ro-bind", str(view.co.path), at]
            sources.append(at + (f"/{pin.subdirectory}" if pin.subdirectory else ""))

        def build_offline() -> list[str]:
            return self._build(work, lock, folder, venv, sources, more)

        notes = f"installed from {lock}"
        if backends:  # carry on: what needs no build is installed, and the reviewer is told why the rest is not
            notes += f"; build backends not installed ({backends})"
        if unread:
            notes += f"; git dependencies not fetched: {'; '.join(unread)}"
        return notes, build_offline

    def _build(self, work: Path, lock: str, folder: str, venv: str, sources: list[str], more: list[str]) -> list[str]:
        """Build the git dependencies and the project with the network off; what could not be."""
        tools = toolchains()
        offline, _ = self._mounts(work, [(lock, folder)], offline=True)
        build = [tools.uv, "pip", "install", "--no-config", "--no-deps", "--offline", "--python", f"{venv}/bin/python"]
        notes: list[str] = []
        if sources:  # copied first: the checkouts are read-only and a build writes beside its sources
            copies = " && ".join(f"cp -r /gitdeps/{_slot(folder)}-{n} /tmp/g{n}" for n in range(len(sources)))
            paths = " ".join(shlex.quote(s.replace(f"/gitdeps/{_slot(folder)}-", "/tmp/g")) for s in sources)  # noqa: S108
            code, out = self._boxed(
                ["/bin/sh", "-c", f"{copies} && {shlex.join(build)} {paths}"], [*offline, *more], folder, network=False
            )
            if code != 0:
                notes.append(f"git dependencies not built: {out.strip()[-500:]}")
        if (work / folder / "pyproject.toml").is_file():
            code, out = self._boxed([*build, "-e", "."], offline, folder, network=False)
            if code != 0:
                notes.append("the project itself is not installed (it is on PYTHONPATH)")
        return notes

    def install(self) -> str:
        """Install the lock files' dependencies once per box; what happened, a line each."""
        done = self.root / "installed"  # outside every folder a command can write
        if done.is_file():
            return done.read_text()
        work = self._fresh_copy()
        for path in [*work.rglob(".npmrc"), *work.rglob(".cargo")]:  # both can name programs for the tool to run
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        # Every step with the network first: the builds run the pull request's code, which could rewrite a lock file not yet read.
        fetched = [(folder, *self._install_one(work, lock, folder)) for lock, folder in self._projects(work)]
        said = ["; ".join([f"{folder}: {note}", *(build() if build else [])]) for folder, note, build in fetched]
        text = "\n".join(said) or "no lock file (uv.lock, package-lock.json, Cargo.lock): nothing installed"
        done.write_text(text)
        return text

    # -- running ----------------------------------------------------------------------------------------------------

    def run(self, command: str, files: dict[str, str], folder: str, timeout: float) -> ToolResult:
        with self._locked():
            installed = self.install()
            work = self._fresh_copy()  # after the install: its builds could have written to theirs
            projects = self._projects(work)
            for rel, content in files.items():
                path = work / rel
                try:  # a name the system refuses (too long, say) fails on the first look at it
                    # the copy holds the pull request's links: a write must not follow one out of it
                    if path.is_symlink():
                        return err(f"files: {rel!r} is a symbolic link in the repository: write to another path.")
                    if not path.resolve().is_relative_to(work.resolve()):
                        return err(f"files: {rel!r} goes through a symbolic link that leads outside the repository.")
                    if path.is_dir():
                        return err(f"files: {rel!r} is a folder: name a file in it.")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(content)
                except (FileExistsError, NotADirectoryError):
                    return err(f"files: {rel!r} cannot be written: a folder on its way is a file.")
                except (OSError, ValueError) as e:
                    return err(f"files: {rel!r} cannot be written: {getattr(e, 'strerror', None) or e}.")
            at = (work / folder).resolve()
            if not at.is_relative_to(work.resolve()):
                return err(f"folder: {folder!r} leads outside the repository.")
            if not at.is_dir():
                why = "is a file, not a folder" if at.is_file() else "does not exist"
                return err(f"folder: {folder!r} {why} in the repository.")
            binds, venv = self._mounts(work, projects, offline=True)
            tools = toolchains()
            roots = [PurePosixPath("/work", f) for _, f in projects] + [PurePosixPath("/work")]
            paths = dict.fromkeys(str(p) for root in roots for p in (root, root / "src"))
            binds += ["--setenv", "PYTHONPATH", ":".join(paths)]
            if venv:
                binds += ["--setenv", "PATH", f"{venv}/bin:{tools.path()}"]
            started = time.monotonic()
            code, out = self._run(
                self._bwrap(
                    # pipefail: `pytest | tail` must not report tail's success for the tests' failure
                    ["/bin/bash", "-o", "pipefail", "-c", command],
                    network=False,
                    cwd=str(PurePosixPath("/work", folder)),
                    extra=binds,
                    tools=tools,
                ),
                timeout,
            )
            took = time.monotonic() - started
        ended = f"exit {code}" if code is not None else f"stopped after {timeout:.0f} s"
        if code == 141 and "|" in command:  # 128 + SIGPIPE, which pipefail now shows
            # not proof: a command can exit 141 itself, and with pipefail a later stage's 141 hides an earlier failure
            ended += (
                " (SIGPIPE: often only a reader such as `head` stopping early, but a command can fail this way too and an "
                "earlier failure in the pipe can be hidden behind it: run without the cut to be sure)"
            )
        notes = "" if all("installed from" in line for line in installed.splitlines()) else f"setup:\n{installed}\n"
        return ToolResult(text=f"{ended} in {took:.1f} s\n{notes}{out.strip() or '(no output)'}")


def _slot(folder: str) -> str:
    return "root" if folder == "." else folder.replace("/", "_")


def box_of(checkout: Path) -> Path:
    """The box beside a review's checkout: removed with it."""
    return checkout.with_name(checkout.name + "-box")


def _bad_file(path: str, content: str) -> str:
    """Why a file of `files` is refused before the box is made ('' when it is not)."""
    if not path.strip() or not PurePosixPath(path).parts:
        return "names no file"
    if "\0" in path:
        return "holds a NUL character"
    if path.startswith("/"):
        return "is an absolute path"
    if ".." in PurePosixPath(path).parts:
        return "contains '..'"
    if len(content) > MAX_FILE_CHARS:
        return f"holds {len(content):,} characters, over the {MAX_FILE_CHARS:,} limit"
    return ""


def make_run_code(box: RunBox) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        command = str(args.get("command") or "").strip()
        if not command:
            return err("command is required, e.g. `pytest -q tests/test_x.py` or `npm test -- x`.")
        given: Any = args.get("files") or {}
        if not isinstance(given, dict) or len(cast(dict[str, Any], given)) > MAX_FILES:
            return err(f"files is an object of at most {MAX_FILES} paths to contents.")
        files = {str(k): str(v) for k, v in cast(dict[str, Any], given).items()}
        bad = [f"{k!r} {why}" for k, v in files.items() if (why := _bad_file(k, v))]
        if bad:
            return err(f"files: {'; '.join(bad)}. Paths are relative to the repository root.")
        folder = str(args.get("folder") or ".").strip("/") or "."
        asked = args.get("timeout_s")
        timeout = min(MAX_TIMEOUT_S, max(1, asked)) if isinstance(asked, int) else DEFAULT_TIMEOUT_S
        try:
            return box.run(command, files, folder, timeout)
        except OSError as e:
            log.warning("RunCode could not run", exc_info=True)
            return err(f"the box could not run: {e}")

    return ToolSpec(
        name="RunCode",
        description=(
            "Run a shell command on the pull request's code in an isolated box: run its tests, or write a few lines in `files` that try "
            "the behaviour you doubt and run them. No network and no services (tests that need a database fail unless they start one). "
            "Dependencies from uv.lock, package-lock.json and Cargo.lock are installed (the first call takes longer; npm install "
            "scripts are not run). Each call starts from a fresh copy of the pull request's head, so put everything a check needs in one "
            "call. A pipe fails when any command in it fails (`pipefail`). Python: `python`, `pytest`; Node: `npm`, `node`; Rust: `cargo`."
        ),
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Run with bash from `folder`."},
                "files": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "Files to write first: path in the repository -> content.",
                },
                "folder": {"type": "string", "description": "Folder to run in; the repository root by default."},
                "timeout_s": {
                    "type": "integer",
                    "description": f"Default {DEFAULT_TIMEOUT_S}, at most {MAX_TIMEOUT_S}.",
                },
            },
            "required": ["command"],
        },
        handler=handle,
    )
