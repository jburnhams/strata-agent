"""`Dependency`: read the source of a library the repository depends on, at the version its lock file pins.

Why: reviewers could not check how a dependency behaves (a signature, what it raises, a default) and either guessed or reported that they could
not tell (problem reports, December 2026). The version comes from a lock file at the head (`uv.lock`, `poetry.lock`, `package-lock.json`,
`pnpm-lock.yaml`, `Cargo.lock`), the package is fetched once, unpacked into a small git repository of its own and read with the same tools as the checkout.

The lock file is the pull request's, so it is not trusted: files are fetched only from the public registries (over https, no redirects
elsewhere) or from a `jburnhams` GitHub repository, checked against the lock file's hash, unpacked file by file (no links, no paths that leave
the folder, size limits) and never run. A git dependency is fetched with the review's token only when the repository under review is itself
private, so a public pull request cannot have a private repository read into its review."""

import base64
import difflib
import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO, Any, cast

from strata_python.gitrepo import Checkout, CheckoutError, checkout

from strataagent import repotools
from strataagent.repotools import RepoView, err
from strataagent.tools import ToolContext, ToolResult, ToolSpec

log = logging.getLogger(__name__)

HOSTS = frozenset({"files.pythonhosted.org", "registry.npmjs.org", "static.crates.io"})
GIT_OWNER = "jburnhams"
MAX_DOWNLOAD = 60_000_000
MAX_UNPACKED = 250_000_000
MAX_FILE = 20_000_000
MAX_FILES = 30_000
KEEP_S = 14 * 24 * 3600
TIMEOUT_S = 60.0
LOCKS = ("uv.lock", "poetry.lock", "package-lock.json", "pnpm-lock.yaml", "Cargo.lock")
NOT_SOURCE = (".so", ".pyd", ".dll", ".dylib", ".node", ".exe", ".pyc", ".wasm")

Fetch = Callable[[str], bytes]


class Unavailable(Exception):
    """The package cannot be read; the message says why."""


@dataclass(frozen=True)
class Pin:
    """One locked version of one package and where it comes from."""

    ecosystem: str  # python | npm | rust
    name: str
    version: str
    lock: str  # the lock file that pins it
    url: str = ""  # an archive on a registry
    digest: str = ""  # `sha256:<hex>` or `sha512-<base64>`
    git: str = ""  # `https://github.com/owner/repo`
    commit: str = ""
    top: bool = True  # npm: installed at the top of node_modules
    subdirectory: str = ""  # a git dependency's package below the repository root

    def label(self) -> str:
        return f"{self.name} {self.version}" + (f" @{self.commit[:10]}" if self.commit else "")


def normalise(name: str) -> str:
    """PEP 503, and good enough for the others: case, `_` and `.` do not tell packages apart."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _git_source(raw: str) -> tuple[str, str]:
    """(`https://github.com/owner/repo`, commit) from a lock file's git reference, or ('', '')."""
    m = re.search(r"github\.com[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?(?:\?[^#]*)?#([0-9a-f]{40})$", raw)
    return (f"https://github.com/{m[1]}/{m[2]}", m[3]) if m else ("", "")


def _python_pin(lock: str, e: dict[str, Any]) -> Pin:
    source = cast(dict[str, Any], e.get("source") or {})
    git, commit = _git_source(str(source.get("git") or ""))
    wheels = cast(list[dict[str, Any]], e.get("wheels") or [])
    pure = [w for w in wheels if str(w.get("url", "")).endswith("-none-any.whl")]
    sdist = [cast(dict[str, Any], e["sdist"])] if isinstance(e.get("sdist"), dict) else []
    files = [f for f in (*pure, *sdist, *wheels) if f.get("url")]
    chosen = files[0] if files else {}
    return Pin(
        "python",
        str(e.get("name") or ""),
        str(e.get("version") or ""),
        lock,
        url=str(chosen.get("url") or ""),
        digest=str(chosen.get("hash") or ""),
        git=git,
        commit=commit,
        subdirectory=m[1] if (m := re.search(r"[?&]subdirectory=([\w./-]+)", str(source.get("git") or ""))) else "",
    )


# pnpm's lock is YAML that pnpm writes itself, always in one shape, so it is read line by line: no YAML parser for four fields.
_PNPM_PAIR = re.compile(r"(integrity|tarball|commit|repo|path): ('[^']*'|\"[^\"]*\"|[^,{}\s]+)")


def _unquote(text: str) -> str:
    text = text.strip()
    return text[1:-1] if len(text) > 1 and text[0] == text[-1] and text[0] in "'\"" else text


def _pnpm_key(key: str) -> tuple[str, str]:
    """(name, version or URL) of a `packages` key: `name@1.0.0` (v9), `/name@1.0.0(peer@2)` (v6) or `/name/1.0.0_peer@2` (v5)."""
    key = key.removeprefix("/").split("(")[0]
    scope = key[: key.find("/") + 1] if key.startswith("@") else ""
    rest = key[len(scope) :]
    m = re.match(r"([^@/]+)[@/](.*)", rest)
    if m is None:
        return scope + rest, ""
    name, version = scope + m[1], m[2]
    return name, version if "://" in version else version.split("_")[0]


def _pnpm_pins(lock: str, text: str) -> Iterator[Pin]:
    section = key = ""
    entries: dict[str, dict[str, str]] = {}
    direct: set[tuple[str, str]] = set()  # what an importer (a workspace package) depends on itself
    dependency = ""
    for line in text.split("\n"):
        body = line.strip()
        if not body or body.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            section, key = body.partition(":")[0], ""
        elif section == "packages":
            if indent == 2 and body.endswith(":"):
                key = _unquote(body[:-1])
                entries[key] = {}
            elif (
                key and indent == 4
            ):  # deeper lines are the package's own dependencies, which may be named `path` or `version`
                field_, _, value = body.partition(":")
                if field_ in ("name", "version", "integrity", "tarball", "commit", "repo", "path"):
                    entries[key][field_] = _unquote(value)
                elif field_ == "resolution":
                    entries[key].update({k: _unquote(v) for k, v in _PNPM_PAIR.findall(value)})
        elif section in ("importers", "dependencies", "devDependencies", "optionalDependencies"):
            field_, _, value = body.partition(":")
            if value.strip():
                if field_ == "version":
                    direct.add((dependency, _unquote(value).split("(")[0].split("_")[0]))
            else:
                dependency = _unquote(field_)
    for key, e in entries.items():
        name, version = _pnpm_key(key)
        name, version = e.get("name") or name, e.get("version") or version
        where = e.get("tarball", "")
        m = re.search(r"codeload\.github\.com/([\w.-]+)/([\w.-]+)/tar\.gz/([0-9a-f]{40})", where or key)
        git, commit = (f"https://github.com/{m[1]}/{m[2]}", m[3]) if m else ("", "")
        if not git and e.get("commit"):
            git, commit = _git_source(f"{e.get('repo', '')}#{e['commit']}")
        if not name or not version:
            continue
        url = ""
        if not git and (where or e.get("integrity")):
            url = where or f"https://registry.npmjs.org/{name}/-/{name.split('/')[-1]}-{version}.tgz"
        yield Pin(
            "npm",
            name,
            version,
            lock,
            url=url,
            digest=e.get("integrity", ""),
            git=git,
            commit=commit,
            top=not direct or (name, version) in direct,
            subdirectory=e.get("path", "").strip("/"),
        )


def pins_of(lock: str, text: str) -> Iterator[Pin]:
    """Every package one lock file pins; a file that does not parse pins nothing."""
    base = PurePosixPath(lock).name
    if base == "pnpm-lock.yaml":
        yield from _pnpm_pins(lock, text)
        return
    try:
        doc = cast(dict[str, Any], json.loads(text) if base.endswith(".json") else tomllib.loads(text))
        if base == "package-lock.json":
            for where, e in cast(dict[str, dict[str, Any]], doc.get("packages") or {}).items():
                head, sep, name = where.rpartition("node_modules/")
                if not sep or e.get("link"):
                    continue
                resolved = str(e.get("resolved") or "")
                git, commit = _git_source(resolved)
                yield Pin(
                    "npm",
                    str(e.get("name") or name),
                    str(e.get("version") or ""),
                    lock,
                    url="" if git else resolved,
                    digest=str(e.get("integrity") or ""),
                    git=git,
                    commit=commit,
                    top=not head,
                )
            return
        for e in cast(list[dict[str, Any]], doc.get("package") or []):
            name, version = str(e.get("name") or ""), str(e.get("version") or "")
            if base != "Cargo.lock":
                yield _python_pin(lock, e)
                continue
            source = str(e.get("source") or "")
            git, commit = _git_source(source)
            registry = source.startswith("registry+https://github.com/rust-lang/crates.io-index")
            url = f"https://static.crates.io/crates/{name}/{name}-{version}.crate" if registry else ""
            digest = f"sha256:{e.get('checksum')}" if registry and e.get("checksum") else ""
            yield Pin("rust", name, version, lock, url=url, digest=digest, git=git, commit=commit)
    except (ValueError, AttributeError, TypeError, KeyError):
        log.info("%s does not parse as a lock file", lock)


def from_registry(url: str) -> bool:
    """Whether `url` is https on one of the public registries' file hosts, with nothing that would send it elsewhere."""
    try:
        got = urllib.parse.urlsplit(url)
        return got.scheme == "https" and got.hostname in HOSTS and not got.username and not got.port
    except ValueError:
        return False


def lock_urls(text: str) -> Iterator[str]:
    """Every `url` in a uv lock file: each wheel and sdist, not only the one `pins_of` would read, and direct URL sources."""
    for m in re.finditer(r'\b(?:url|registry) = "([^"]*)"', text):
        url = m[1]
        yield url.replace("https://pypi.org/simple", "https://files.pythonhosted.org/simple")


def subdirectory(pin: Pin) -> str:
    return f"#subdirectory={pin.subdirectory}" if pin.subdirectory else ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def download(url: str) -> bytes:
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "strata-agent"}), timeout=TIMEOUT_S) as r:  # noqa: S310 - https to an allowed host only
            data = r.read(MAX_DOWNLOAD + 1)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Unavailable(f"could not fetch {url}: {e}") from None
    if len(data) > MAX_DOWNLOAD:
        raise Unavailable(f"{url} is over {MAX_DOWNLOAD:,} bytes.")
    return data


def _verify(pin: Pin, data: bytes) -> None:
    for item in pin.digest.split():  # npm may list several
        if item.startswith("sha256:") and hashlib.sha256(data).hexdigest() == item[7:]:
            return
        for kind in ("sha512", "sha256", "sha1"):
            if item == f"{kind}-{base64.b64encode(hashlib.new(kind, data).digest()).decode()}":
                return
    raise Unavailable(f"{pin.label()}: the file does not match the hash in {pin.lock}.")


def _members(url: str, data: bytes) -> Iterator[tuple[str, int, Callable[[], IO[bytes]]]]:
    """(path, size, open) of each regular file in a wheel or a gzipped tar."""
    if url.endswith((".whl", ".zip")):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for i in z.infolist():
                if not i.is_dir():
                    yield i.filename, i.file_size, lambda i=i: z.open(i)
        return
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as t:
        for m in t:
            if m.isfile():
                yield m.name, m.size, lambda m=m: cast(IO[bytes], t.extractfile(m))


def unpack(url: str, data: bytes, to: Path) -> None:
    """The archive's source files under `to`. An sdist, npm tarball or crate holds one folder, which is dropped."""
    strip = not url.endswith((".whl", ".zip"))
    total = count = 0
    try:
        for name, size, opened in _members(url, data):
            parts = PurePosixPath(name.replace("\\", "/")).parts
            parts = parts[1:] if strip else parts
            if not parts or parts[0] == "/" or any(p == ".." or p.lower() == ".git" or "\0" in p for p in parts):
                continue
            if size > MAX_FILE or parts[-1].endswith(NOT_SOURCE):
                continue
            total, count = total + size, count + 1
            if total > MAX_UNPACKED or count > MAX_FILES:
                raise Unavailable("the package is too large to unpack.")
            path = to.joinpath(*parts)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with opened() as src, path.open("wb") as out:
                    shutil.copyfileobj(src, out)
            except (FileExistsError, IsADirectoryError, NotADirectoryError):
                continue  # one path is a file and a folder: keep the first
    except (tarfile.TarError, zipfile.BadZipFile, EOFError) as e:
        raise Unavailable(f"the archive could not be read: {e}") from None


def _git(cwd: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    who = ["-c", "user.name=strata-agent", "-c", "user.email=strata-agent@localhost", "-c", "core.autocrlf=false"]
    done = subprocess.run(  # noqa: S603 - fixed arguments
        ["git", *who, "-c", f"core.hooksPath={os.devnull}", *args],  # noqa: S607
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if done.returncode != 0:
        raise Unavailable(f"git {args[0]} failed: {done.stderr.strip()[:300]}")
    return done.stdout.strip()


def prune(cache: Path, keep_s: float) -> None:
    """Delete the folders of a fetch cache not used for `keep_s` seconds (their mtime is touched on each use)."""
    if not cache.is_dir():
        return
    for old in cache.iterdir():
        try:
            if time.time() - old.stat().st_mtime > keep_s:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            continue


@dataclass
class Dependencies:
    """The lock files of one checkout and the packages already fetched for it."""

    ws: RepoView
    cache: Path
    token: Callable[[], str] = lambda: ""
    private: Callable[[], bool] = lambda: False
    fetch: Fetch = download
    _pins: list[Pin] | None = field(default=None, init=False)

    def pins(self) -> list[Pin]:
        if self._pins is None:
            listed = self.ws.co.git("ls-files", "-z", check=False, timeout=30).split("\0")
            found: list[Pin] = []
            for rel in listed:
                if PurePosixPath(rel).name not in LOCKS or "node_modules/" in rel:
                    continue
                got = repotools.safe_path(self.ws.co.path, rel)
                if isinstance(got, str) or not got[0].is_file() or got[0].stat().st_size > MAX_FILE:
                    continue
                found += pins_of(rel, got[0].read_text(encoding="utf-8", errors="replace"))
            self._pins = found
        return self._pins

    def find(self, name: str, version: str, ecosystem: str) -> tuple[Pin, list[str]]:
        """The pin asked for, and the other versions pinned."""
        key = normalise(name)
        named = [p for p in self.pins() if normalise(p.name) == key and (not ecosystem or p.ecosystem == ecosystem)]
        if not named:
            raise Unavailable(self._no_pin(name, key, ecosystem))
        wanted = [p for p in named if not version or p.version == version]
        if not wanted:
            raise Unavailable(f"{name} is pinned at {', '.join(sorted({p.version for p in named}))}, not {version}.")
        pin = sorted(wanted, key=lambda p: (not p.top, p.lock.count("/")))[0]
        return pin, sorted({p.version for p in named} - {pin.version})

    def _no_pin(self, name: str, key: str, ecosystem: str) -> str:
        """Why nothing is pinned under this name, and what to try."""
        elsewhere = sorted({p.ecosystem for p in self.pins() if normalise(p.name) == key})
        if elsewhere:
            return f"no lock file pins {name!r} for {ecosystem}; it is pinned for {', '.join(elsewhere)}: pass that `ecosystem` or none."
        names = {normalise(p.name): p.name for p in self.pins()}
        near = sorted(names[n] for n in names if key in n or (len(n) > 3 and n in key))[:10]
        near += [names[n] for n in difflib.get_close_matches(key, names, 5) if names[n] not in near]
        locks = sorted({p.lock for p in self.pins()})
        if not locks:
            return f"no lock file pins {name!r} (the repository has no {', '.join(LOCKS)}, or none that could be read)."
        return (
            f"no lock file pins {name!r}"
            + (f"; did you mean {', '.join(near)}?" if near else "")
            + f" (read: {', '.join(locks)}). Use the distribution's name as the lock file writes it, which can differ from the import"
            " name; a standard library module is not pinned. Grep the lock file to see what is."
        )

    def view(self, pin: Pin) -> RepoView:
        """The package as a repository to read, fetched on first use."""
        source = pin.git + "#" + pin.commit if pin.git else pin.url + " " + pin.digest
        folder = self.cache / hashlib.sha256(source.encode()).hexdigest()[:24]
        if not (folder / ".git").is_dir():
            self.cache.mkdir(parents=True, exist_ok=True)
            prune(self.cache, KEEP_S)
            tmp = Path(tempfile.mkdtemp(prefix="new-", dir=self.cache))
            try:
                if pin.git:
                    self._clone(pin, tmp / "c")
                    made = tmp / "c"
                else:
                    made = tmp / "c"
                    made.mkdir()
                    self._unpacked(pin, made)
                try:
                    made.rename(folder)
                except OSError:
                    if not (folder / ".git").is_dir():  # not merely another review getting there first
                        raise
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        os.utime(folder)
        head = _git(folder, "rev-parse", "HEAD")
        return RepoView(co=Checkout(path=folder, url="", head_sha=head, base_sha=head), numbered=self.ws.numbered)

    def _unpacked(self, pin: Pin, to: Path) -> None:
        if not from_registry(pin.url):
            raise Unavailable(
                f"{pin.label()} is not from a public registry this tool reads ({pin.url or 'no file in ' + pin.lock})."
            )
        data = self.fetch(pin.url)
        _verify(pin, data)
        unpack(pin.url, data, to)
        _git(to, "init", "-q")
        _git(to, "add", "-A", "-f")
        _git(to, "commit", "-q", "--allow-empty", "-m", pin.label())

    def _clone(self, pin: Pin, to: Path) -> None:
        owner = pin.git.removeprefix("https://github.com/").split("/")[0]
        if owner.lower() != GIT_OWNER:
            raise Unavailable(f"{pin.label()} comes from {pin.git}: only {GIT_OWNER}'s repositories are fetched.")
        token = self.token() if self.private() else ""
        try:
            checkout(pin.git + ".git", pin.commit, pin.commit, to, token=token or None)
        except CheckoutError as e:
            raise Unavailable(f"could not fetch {pin.git}: {e}") from None


def make_dependency(deps: Dependencies) -> ToolSpec:
    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        name = str(args.get("name") or "").strip()
        if not name:
            return err("name is required: the package as the lock file names it.")
        try:
            pin, others = deps.find(
                name, str(args.get("version") or "").strip(), str(args.get("ecosystem") or "").strip()
            )
            view = deps.view(pin)
        except Unavailable as e:
            return err(str(e))
        except (CheckoutError, OSError, subprocess.SubprocessError) as e:
            return err(f"could not read {name}: {e}")
        asked = args.get("paths")
        paths = [str(p) for p in cast(list[Any], asked)] if isinstance(asked, list) else [str(asked or "")]
        paths = [q for p in [str(args.get("path") or ""), *paths] if (q := p.strip().strip("/"))]
        path = paths[0] if paths else ""
        pattern, symbol = str(args.get("pattern") or ""), str(args.get("symbol") or "").strip()
        window = {k: args[k] for k in ("lines", "start_line", "end_line") if args.get(k) not in (None, "")}
        if symbol:
            out = repotools.make_definition(view).handler(ctx, {"name": symbol})
            if out.text.startswith("No definition"):
                out.text = f"No definition of {symbol!r} found in {pin.label()}: search for it with `pattern` instead."
        elif pattern:
            call: dict[str, Any] = {k: args[k] for k in ("context", "ignore_case", "fixed", "function") if k in args}
            grep = repotools.make_grep(view).handler
            out = grep(ctx, {**call, "pattern": pattern, **({"paths": paths} if paths else {})})
            if paths and (out.text.startswith(("No matches", "Error: nothing was searched", "Error: paths:"))):
                # What is wanted is the match, wherever the package keeps it.
                wide = grep(ctx, {**call, "pattern": pattern})
                if not wide.text.startswith("No matches"):
                    wide.text = f"[Nothing under {', '.join(paths)}; this is the whole package.]\n{wide.text}"
                out = wide
            if out.text.startswith("No matches"):
                out.text += (
                    " The whole package was searched: try a shorter or different pattern, `ignore_case`, or `symbol`."
                )
        elif len(paths) > 1:
            out = repotools.make_read_file(view).handler(ctx, {"paths": paths})
        elif path and (view.co.path / path).is_file():
            if args.get("outline"):
                out = repotools.make_outline(view).handler(ctx, {"path": path})
            else:
                out = repotools.make_read_file(view).handler(ctx, {"path": path, **window})
        elif path and not (view.co.path / path).is_dir():
            out = repotools.make_read_file(view).handler(ctx, {"path": path, **window})  # it says what is close by
        else:
            out = repotools.make_list_files(view).handler(ctx, {"path": path})
        also = f"; also pinned: {', '.join(others)} (pass `version`)" if others else ""
        out.text = f"[{pin.label()}, {pin.ecosystem}, from {pin.lock}{also}. Source of a dependency, not of this pull request: cite no lines of it in a finding.]\n{out.text}"
        return out

    return ToolSpec(
        name="Dependency",
        aliases={
            "package": "name",
            "library": "name",
            "query": "pattern",
            "regex": "pattern",
            "match": "pattern",
            "file": "path",
            "definition": "symbol",
        },
        also_takes=frozenset(),
        description=(
            "Read the source of a library the repository depends on, at the version its lock file pins (uv.lock, poetry.lock, "
            "package-lock.json, pnpm-lock.yaml, Cargo.lock). With only `name`: the files at its root. `symbol`: where that function or class is defined. "
            "`pattern`: grep (under `path` or `paths` if given). `path` of a file: read it (`lines`: `10-80`, or `start_line`/`end_line`), "
            "or its shape with `outline: true`. "
            "Python wheels keep the import folder at the root (`httpx/_client.py`); npm packages often ship built files in `dist/`."
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Package name as the lock file has it."},
                "version": {"type": "string", "description": "Only when several versions are pinned."},
                "ecosystem": {"type": "string", "enum": ["python", "npm", "rust"]},
                "symbol": {"type": "string", "description": "A name to find the definition of."},
                "pattern": {"type": "string", "description": "Regular expression to search for."},
                "path": {"type": "string", "description": "File or folder inside the package."},
                "paths": {"type": "array", "items": {"type": "string"}, "description": "Several files or folders."},
                "lines": {"type": "string", "description": "Window of the file, e.g. `120-160`."},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
                "outline": {"type": "boolean"},
                "context": {"type": "integer"},
                "ignore_case": {"type": "boolean"},
                "fixed": {"type": "boolean"},
                "function": {"type": "boolean"},
            },
            "required": ["name"],
        },
        handler=handle,
        read_only=True,
        note_repeats=True,
    )
