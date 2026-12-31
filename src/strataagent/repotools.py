"""Repository tools any agent can use over a git checkout at one commit: read files (one or several at once), list a folder, search with
`git grep` (context lines, or the whole enclosing function), find a definition, outline a file. Read-only and confined to the tree.

Inputs are lenient where the intent is clear (a list where one name is expected, a folder given to ReadFile, a missing folder answered
with the nearest one that exists) and strict otherwise, with an error that says what to try (a missing file names the closest paths).
The review agent binds them to a pull request's head (`review/tools.py`); the tools themselves know nothing about reviews."""

import ast
import difflib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, cast

from strata_python.gitrepo import Checkout, CheckoutError

from strataagent import repogit, saferegex
from strataagent.tools import ToolContext, ToolResult, ToolSpec

MAX_FILE_BYTES = 2_000_000
DEFAULT_WINDOW = 400
MAX_LINE_CHARS = 400
MAX_RESULT_CHARS = 14_000


@dataclass
class RepoView:
    """What the repository tools read: a git checkout at one commit (`co`), and whether results carry line numbers. A review binds it
    to a pull request's head (`ReviewWorkspace` adds the diff and the checks); another agent can bind it to any checkout. Reads are
    confined to the tree and never write."""

    co: Checkout
    numbered: bool = field(default=True, kw_only=True)


def int_arg(args: dict[str, Any], key: str, default: int) -> int:
    """An integer argument, `default` when it is missing or not a number (the group already coerces numeric strings)."""
    value = args.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def err(text: str) -> ToolResult:
    return ToolResult(text=f"Error: {text}", is_error=True)


def safe_path(root: Path, raw: str) -> tuple[Path, str] | str:
    """The file under `root` that `raw` names and its clean relative path, or a sentence saying why it is refused.
    Refuses absolute paths, `..`, anything under `.git`, and a symlink that leads outside the checkout."""
    text = raw.strip().replace("\\", "/")
    if not text or text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        return "give a path relative to the repository root, like src/app.py."
    rel = PurePosixPath(text)
    if ".." in rel.parts:
        return "paths may not contain '..'."
    if rel.parts and rel.parts[0] == ".git":
        return "the .git folder is not part of the code under review."
    full = (root / rel).resolve()
    base = root.resolve()
    if not full.is_relative_to(base):
        return "that path leads outside the repository."
    if full.relative_to(base).parts[:1] == (".git",):
        return "the .git folder is not part of the code under review."  # a committed symlink can point at it
    return full, str(rel)


# Only the comment a build tool writes (`//#` or `/*#`, not right after a quote), and never the `*/` that closes it.
_SOURCE_MAP = re.compile(r"((?<!['\"`])/[/*][#@] ?sourceMappingURL=data:)(?:(?!\*/)[^\s'\"]){40,}")


def drop_source_map(line: str) -> str:
    """An inline source map is one base64 blob of the whole file: nothing a reader can use, and it fills the result."""
    return _SOURCE_MAP.sub(r"\1[source map left out]", line)


def clip(line: str) -> str:
    line = drop_source_map(line)
    return line if len(line) <= MAX_LINE_CHARS else line[:MAX_LINE_CHARS] + f" [+{len(line) - MAX_LINE_CHARS} chars]"


def clip_around(row: str, rx: "re.Pattern[str] | None") -> str:
    """`clip` for a search result: a long line (minified JSON, a one-line SVG) keeps the part that matched, not its first characters."""
    row = drop_source_map(row)
    if len(row) <= MAX_LINE_CHARS or rx is None:
        return clip(row)
    head = re.match(r"(.*?[:-]\d+[:-])", row)  # `path:line:`
    prefix = head[1] if head else ""
    body = row[len(prefix) :]
    hit = rx.search(body)
    if hit is None or hit.start() < MAX_LINE_CHARS // 2:
        return clip(row)
    start = hit.start() - MAX_LINE_CHARS // 4
    shown = body[start : start + MAX_LINE_CHARS]
    rest = len(body) - start - len(shown)
    return f"{prefix}[{start} chars] {shown}" + (f" [+{rest} chars]" if rest > 0 else "")


MAX_MULTI_CHARS = 20_000  # under the 24,000-character limit above which a result is stored and replaced by a preview


def _chars(line: str, window: tuple[int, int | None]) -> str:
    """Characters `first`..`last` (from 1) of a long line: minified JSON and one-line SVG cannot be read by line numbers."""
    first = max(1, window[0])
    last = first + MAX_LINE_CHARS - 1 if window[1] is None else window[1]
    part = line[first - 1 : min(last, first - 1 + MAX_RESULT_CHARS)]
    rest = len(line) - first + 1 - len(part)
    return part + (f" [+{rest} chars]" if rest > 0 else "")


def _tracked(ws: RepoView, rev: str = "HEAD") -> list[str]:
    """Every file of the checkout, or of another revision."""
    argv = ["ls-files"] if rev == "HEAD" else ["ls-tree", "-r", "--name-only", rev]
    try:
        return [r for r in ws.co.git(*argv, check=False, timeout=30).split("\n") if r]
    except CheckoutError:
        return []


def _suggest_paths(ws: RepoView, rel: str, listed: list[str] | None = None) -> list[str]:
    """Tracked files that look like the path the model asked for: the same file name elsewhere, or a close spelling."""
    listed = _tracked(ws) if listed is None else listed
    base = PurePosixPath(rel).name
    same = [f for f in listed if PurePosixPath(f).name == base]
    close = difflib.get_close_matches(rel, listed, n=3, cutoff=0.6)
    out: list[str] = []
    for f in [*same[:3], *close]:
        if f not in out:
            out.append(f)
    return out[:4]


MAX_MULTI_ITEMS = 12


def _many(args: dict[str, Any], key: str, one: Callable[[dict[str, Any]], ToolResult]) -> ToolResult | None:
    """A call that names several things at once (`paths: [..]`, `names: [..]`): each answered as if asked alone, in order, under one
    size budget, from its first line (a window given beside the list is not applied to every file). Items past the limit, or past the
    budget, are named so the caller asks for them again. An error only when every item failed. None when the call names one thing."""
    raw = args.get(key)
    if not isinstance(raw, list) or not raw:
        return None
    singular = {"paths": "path", "names": "name"}[key]
    items = [i for i in cast(list[Any], raw) if isinstance(i, str)]
    parts: list[str] = []
    used, failed = 0, 0
    skipped: list[str] = []
    for n, item in enumerate(items):
        if n >= MAX_MULTI_ITEMS or used >= MAX_MULTI_CHARS:
            skipped.append(item)
            continue
        res = one({**args, singular: item, key: None, "start_line": None, "end_line": None, "lines": None})
        failed += int(res.is_error)
        text = res.text
        if used + len(text) > MAX_MULTI_CHARS:
            text = (
                text[: max(0, MAX_MULTI_CHARS - used)]
                + "\n[cut: the call's size budget is used; ask for the rest on its own]"
            )
        used += len(text)
        parts.append(f"=== {item}\n{text}")
    if skipped:
        parts.append(f"[not read in this call ({len(skipped)}): {', '.join(skipped)}; ask for them in another call]")
    if not parts:
        return None
    return ToolResult(
        text="\n\n".join(parts),
        is_error=failed == len(items) - len(skipped) and failed > 0,
        truncated=bool(skipped) or used >= MAX_MULTI_CHARS,
    )


def _window(args: dict[str, Any]) -> tuple[int, int | None] | str:
    """(start, end or None) of the lines asked for: `lines` in any of `120-160`, `120:160`, `L120-L160`, `120-`, `120` (also `[120, 160]` or `(120-160)`), else start_line/end_line."""
    raw = args.get("lines")
    window = repogit.parse_window(raw)
    if window is not None:
        return max(1, window[0]), window[1]
    if raw is not None and not (
        isinstance(raw, str) and not raw.strip()
    ):  # the caller's own value, so the message shows what was refused
        return f"lines: {raw!r} is not a window: use `120-160`, `120:160`, `L120-L160`, `120-` or `120`."
    end_arg = args.get("end_line")
    return max(1, int_arg(args, "start_line", 1)), end_arg if isinstance(end_arg, int) and not isinstance(
        end_arg, bool
    ) else None


def _matching_lines(
    ws: RepoView,
    lines: list[str],
    pattern: str,
    flags: int,
    first: int,
    last: int,
    around: int,
    head: str,
    raw: bool = False,
    note: str = "",
) -> ToolResult:
    """Only the lines of `first..last` that match, with `around` lines of context, ranges merged and separated by `--`."""
    found = saferegex.lines(pattern, flags, "\n".join(lines[first - 1 : last]))
    if isinstance(found, str):
        return err(f"match: {found}")
    hits = [first + n - 1 for n in found]
    if not hits:
        return ToolResult(text=f"{head}: no line matches {pattern!r} in lines {first}-{last}.")
    spans: list[list[int]] = []
    for n in hits:
        lo, hi = max(first, n - around), min(last, n + around)
        if spans and lo <= spans[-1][1] + 1:
            spans[-1][1] = hi
        else:
            spans.append([lo, hi])
    marked = set(hits)
    out: list[str] = []
    shown = 0
    used = 0
    for lo, hi in spans:
        group = [
            f"{n:>6}{':' if n in marked else '-'} {clip(lines[n - 1])}"
            if ws.numbered and not raw
            else clip(lines[n - 1])
            for n in range(lo, hi + 1)
        ]
        size = sum(len(r) + 1 for r in group)
        if shown and used + size > MAX_RESULT_CHARS:
            break  # whole groups only: the footer says how many are left
        out += (["--"] if out else []) + group
        used += size
        shown += 1
    cut = shown < len(spans)
    more = f"\n[{len(spans) - shown} more groups of matches: narrow `lines` or the pattern]" if cut else ""
    return ToolResult(
        text=f"{head}: {len(hits)} matching line{'' if len(hits) == 1 else 's'} of {last - first + 1}\n"
        + "\n".join(out)
        + more
        + note,
        truncated=cut,
    )


_NAME = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]{2,}")
MAX_NEAR = 5


def _names(pattern: str) -> list[str]:
    """The identifiers written in a regular expression (escapes such as `\\b` or `\\s` left out), longest first."""
    return sorted(set(_NAME.findall(re.sub(r"\\.", " ", pattern))), key=len, reverse=True)


def _near(lines: list[str], frm: str) -> str:
    """The lines that hold the longest name in an anchor that matched nothing, so that the next call can use one."""
    for name in _names(frm):
        found = [f"  {n}: {clip(t.strip())}" for n, t in enumerate(lines, 1) if name in t]
        if found:
            more = f"\n  [{len(found) - MAX_NEAR} more]" if len(found) > MAX_NEAR else ""
            return f" Lines holding {name!r}:\n" + "\n".join(found[:MAX_NEAR]) + more
    return ""


def _block(lines: list[str], frm: str, to: Any, start: int, ignore_case: bool) -> tuple[int, int | None, str] | str:
    """(first line, last line or None, note) of the block from the first line at or after `start` that matches `frm` to the next line
    that matches `to` (that line included); a sentence when `frm` matches nothing or a pattern is invalid."""
    flags = re.IGNORECASE if ignore_case else 0
    found = saferegex.lines(frm, flags, "\n".join(lines[start - 1 :]))
    if isinstance(found, str):
        return f"from: {found}"
    if not found:
        return f"from: no line matches {frm!r} (from line {start}).{_near(lines, frm)}"
    first = start + found[0] - 1
    if not isinstance(to, str) or not to.strip():
        return first, None, ""
    later = saferegex.lines(to, flags, "\n".join(lines[first:]))
    if isinstance(later, str):
        return f"to: {later}"
    if not later:
        return first, None, f"\n[no line after line {first} matches `to` {to!r}: showing the window]"
    return first, first + later[0], ""


def _expand_globs(ws: RepoView, args: dict[str, Any]) -> dict[str, Any] | ToolResult | None:
    """`path` or `paths` entries with `*` or `?` (`src/**/*.py`, `docs/*.md`) become the files they match at the revision read, as `paths`
    (read by `_many`, which caps the count and the size). None when no entry is a glob."""
    listed = args.get("paths")
    names = [n for n in cast(list[Any], listed) if isinstance(n, str)] if isinstance(listed, list) else []
    if not names:
        names = [str(args.get("path") or args.get("file") or "")]

    def is_glob(n: str) -> bool:
        return "*" in n or "?" in n or len(repogit.expand_braces(n)) > 1

    if not any(is_glob(n) for n in names):
        return None
    rev = "HEAD"
    if not repogit.is_head(args.get("at") or args.get("ref")):
        ref = repogit.resolve_ref(ws.co, args.get("at") or args.get("ref"))
        if isinstance(ref, str):
            return err(ref)
        rev = ref[0]
    try:
        files = [
            f for f in ws.co.git("ls-tree", "-r", "-z", "--name-only", rev, check=False, timeout=30).split("\0") if f
        ]
    except CheckoutError as e:
        return err(str(e))
    out: list[str] = []
    for n in names:
        if not is_glob(n) or n in files:
            out.append(n)
            continue
        rx = glob_regex(n.strip().lstrip("/"))
        out += [f for f in files if rx.match(f) and f not in out]
    if not out:
        return err(f"No file matches {', '.join(names)}.")
    return {**args, "paths": out, "path": None, "file": None}


MAX_READ_BYTES = (
    20_000_000  # ReadFile shows a window, so a large data file costs no more to the reader than a small one
)
_PATH_WINDOW = re.compile(
    r"^(?P<path>.+?)(?:\s*,\s*lines?\s+|:|#)(?P<lines>L?\d+(?:\s*-\s*L?\d+)?(?:\s*[,;]\s*L?\d+(?:\s*-\s*L?\d+)?)*)\s*$"
)


_OPEN_WINDOW = re.compile(r"\d\s*(?:-|:|\.\.|\u2013|to)\s*[\])]?\s*$", re.IGNORECASE)  # `40-`: to the window's end


def _several_windows(args: dict[str, Any]) -> list[str] | None:
    """`lines: "10-20, 40, 55-60"` (or `;`, or a list of strings): each range, when there are two or more, every one a window in any spelling
    `lines` takes, and at least one is a range (`5,9` alone stays the window 5 to 9, and `[5, 9]` too)."""
    raw = args.get("lines")
    if isinstance(raw, list):
        items = cast(list[Any], raw)
        if not all(isinstance(i, str) for i in items):
            return None
        parts = [str(i).strip() for i in items if str(i).strip()]
    elif isinstance(raw, str):
        parts = [p.strip() for p in re.split(r"[;,]", raw) if p.strip()]
    else:
        return None
    windows = [repogit.parse_window(p) for p in parts]
    if len(parts) < 2 or any(w is None for w in windows):
        return None
    out: list[str] = []
    ranged = False
    for part, window in zip(parts, windows, strict=True):
        first, last = cast(tuple[int, int | None], window)
        open_ended = bool(_OPEN_WINDOW.search(part))
        ranged = ranged or last is not None or open_ended
        # A lone number is that one line, not "from here on" as `lines: "40"` is by itself.
        out.append(part if last is not None or open_ended else f"{first}-{first}")
    return out if ranged else None


def _same_file_elsewhere(ws: RepoView, rel: str) -> str | None:
    """The one tracked file a wrong path plainly means: the same folder and name with a sibling extension (`x.tsx` for `x.ts`), or a
    package where a module was asked for (`pictures/__init__.py` for `pictures.py`). None when there is no one such file."""
    asked = PurePosixPath(rel)
    families = ({".ts", ".tsx", ".js", ".jsx", ".mts", ".mjs", ".cjs"}, {".py", ".pyi"}, {".yml", ".yaml"})
    family = next((f for f in families if asked.suffix in f), None)
    if family is None:
        return None
    wanted = [str(asked.with_suffix(s)) for s in family if s != asked.suffix]
    if asked.suffix == ".py":
        wanted.append(str(asked.with_suffix("") / "__init__.py"))
    found = [w for w in wanted if (ws.co.path / w).is_file() and not (ws.co.path / w).is_symlink()]
    return found[0] if len(found) == 1 else None


def make_read_file(ws: RepoView) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        # `offset`/`limit` (other harnesses' read tools) mean a window.
        if (args.get("offset") is not None or args.get("limit") is not None) and not any(
            args.get(k) not in (None, "") for k in ("lines", "start_line", "end_line")
        ):
            start = max(1, int_arg(args, "offset", 1))
            size = int_arg(args, "limit", 0)
            args = {**args, "start_line": start, "end_line": start + size - 1 if size > 0 else None}
        expanded = _expand_globs(ws, args)
        if isinstance(expanded, ToolResult):
            return expanded
        if expanded is not None:
            args = expanded
        many = _many(args, "paths", lambda a: handle(_ctx, a))
        if many is not None:
            return many
        raw_path = str(args.get("path") or args.get("file") or "")
        suffixed = _PATH_WINDOW.match(raw_path)  # `a.json, lines 1-20` and `a.py:10-40,60-70` given as the path
        if suffixed and not (ws.co.path / raw_path).exists():
            args = {**args, "path": suffixed["path"], "file": None, "lines": args.get("lines") or suffixed["lines"]}
        windows = _several_windows(args)
        if windows is not None:
            parts = [handle(_ctx, {**args, "lines": w, "start_line": None, "end_line": None}) for w in windows]
            text = "\n\n".join(p.text for p in parts)
            cut = len(text) > MAX_MULTI_CHARS
            if cut:
                text = text[:MAX_MULTI_CHARS] + "\n[cut: ask for the later ranges on their own]"
            return ToolResult(text=text, is_error=all(p.is_error for p in parts), truncated=cut)
        raw_path = str(args.get("path") or args.get("file") or "")
        if not raw_path:
            sent = ", ".join(sorted(k for k, v in args.items() if v not in (None, "", []))) or "nothing"
            return err(
                f"ReadFile takes `path` or `paths`, relative to the repository root, with `start_line`/`end_line` or `lines`; you sent {sent}."
            )
        got = safe_path(ws.co.path, raw_path)
        if isinstance(got, str):
            return err(got)
        full, rel = got
        at = args.get("at") or args.get("ref")
        old = not repogit.is_head(at)
        if old:  # another revision of the file: the PR's base, a commit, a tag
            ref = repogit.resolve_ref(ws.co, at)
            if isinstance(ref, str):
                return err(ref)
            sha, label = ref
            entry = repogit.tree_entry(ws.co, sha, rel)
            before = repogit.renamed_from(ws.co, sha, rel) if entry is None else None
            if before is not None:  # renamed since: the older version is what was asked for
                res = handle(_ctx, {**args, "path": before, "file": None})
                res.text = f"[{rel} was {before} at {label}]\n{res.text}"
                return res
            if entry is None:
                now = (
                    " It is there at the head (this PR adds or moves it): read it without `at`."
                    if full.is_file()
                    else ""
                )
                return err(f"{rel} does not exist at {label}.{now}")
            if entry[0] == "tree":
                return ListFilesImpl(ws, rel, note=f"{rel} is a folder at {label}, not a file; its entries:\n", rev=sha)
            if entry[1] > MAX_READ_BYTES:
                return err(
                    f"{rel} is {entry[1]:,} bytes at {label}, over the {MAX_READ_BYTES:,}-byte read limit; use Grep."
                )
            data = repogit.show_blob(ws.co, sha, rel, MAX_READ_BYTES)
        else:
            label = ws.co.head_sha[:8]
            if full.is_dir():  # the intent is clear: show what is there
                return ListFilesImpl(ws, rel, note=f"{rel} is a folder, not a file; its entries:\n")
            meant = None if full.is_file() else _same_file_elsewhere(ws, rel)
            if meant is None and not full.is_file() and "/" not in rel:
                named = [f for f in _suggest_paths(ws, rel) if PurePosixPath(f).name == rel]
                meant = named[0] if len(named) == 1 else None
            if meant is not None:
                res = handle(_ctx, {**args, "path": meant, "file": None})
                res.text = f"[{rel} is not a file; this is {meant}]\n{res.text}"
                return res
            if not full.is_file():
                hint = _suggest_paths(ws, rel)
                if rel.split("/")[0] in ("dist", "node_modules") or "/node_modules/" in rel:
                    return err(
                        f"{rel} is not in the repository: it is built or installed. Dependency(name, path), if offered, reads a library's source."
                    )
                return err(
                    f"{rel} is not a file at {ws.co.head_sha[:8]}."
                    + (
                        ""
                        if any(PurePosixPath(f).name == PurePosixPath(rel).name for f in hint)
                        else f" No file in this repository is named {PurePosixPath(rel).name}."
                    )
                    + (f" Did you mean: {', '.join(hint)}?" if hint else " Use ListFiles or Grep to find it.")
                )
            if full.stat().st_size > MAX_READ_BYTES:
                return err(
                    f"{rel} is {full.stat().st_size:,} bytes, over the {MAX_READ_BYTES:,}-byte read limit; use Grep."
                )
            data = full.read_bytes()
        if b"\0" in data[:8000]:
            return err(f"{rel} is a binary file.")
        lines = data.decode("utf-8", errors="replace").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        win = _window(args)
        if isinstance(win, str):
            return err(win)
        start, end_arg = win
        windowed = any(
            args.get(k) is not None for k in ("lines", "start_line", "end_line")
        )  # a batched read carries these keys empty: that is no window, and `match` searches the whole file
        note = ""
        starts = args.get("from")
        if (
            isinstance(starts, str) and starts.strip()
        ):  # a block: from the first line matching `from` to the next matching `to`
            block = _block(
                lines[:end_arg] if end_arg else lines, starts, args.get("to"), start, bool(args.get("ignore_case"))
            )
            if isinstance(block, str):
                return err(block)
            start, block_end, note = block
            end_arg = (
                block_end if block_end is not None else end_arg
            )  # no `to`: the window asked for, else the usual one
            windowed = True
        match = args.get("match") or args.get("grep")
        if isinstance(match, str) and match:
            flags = re.IGNORECASE if args.get("ignore_case") else 0
            try:
                re.compile(match, flags)
            except re.error as e:
                return err(f"match: not a valid regular expression ({e}).")
            around = max(0, min(int_arg(args, "context", 2), 10))
            first = start if windowed else 1
            last = min(len(lines), end_arg or (start + DEFAULT_WINDOW - 1 if windowed else len(lines)))
            if lines and first > len(lines):
                return err(f"{rel} has {len(lines)} lines; the window starts at {first}.")
            return _matching_lines(
                ws, lines, match, flags, first, last, around, f"{rel} @ {label}", bool(args.get("raw")), note
            )
        end = min(len(lines), end_arg if end_arg is not None else start + DEFAULT_WINDOW - 1)
        if start > len(lines) and lines:  # past the end: the intent is clear, show the last window and say so
            asked = start
            start = max(1, len(lines) - DEFAULT_WINDOW + 1)
            end = len(lines)
            note = (
                f"\n[{rel} has {len(lines)} lines; start_line {asked} is past the end, so this is the last {end - start + 1}.]"
                + note
            )
        shown = lines[start - 1 : end]
        plain = bool(args.get("raw")) or not ws.numbered
        chars = repogit.parse_window(args.get("chars"))
        asked = args.get("chars")
        if asked not in (None, "", []) and (chars is None or (chars[1] is not None and chars[1] < max(1, chars[0]))):
            return ToolResult(
                text=f"Error: chars={asked!r} is not a range: give it as `200-600` or `200-`.", is_error=True
            )
        parts = [clip(t) if chars is None else _chars(drop_source_map(t), chars) for t in shown]
        body = "\n".join(t if plain else f"{n:>6}  {t}" for n, t in enumerate(parts, start=start))
        more = f"\n[{len(lines) - end} more lines: pass start_line={end + 1}]" if end < len(lines) else ""
        head = f"{rel} @ {label}, lines {start}-{start + len(shown) - 1} of {len(lines)}"
        text = f"{head}\n{body}{more}{note}"
        return ToolResult(text=text, truncated=bool(more))

    return ToolSpec(
        name="ReadFile",
        aliases={"Path": "path", "file_path": "path", "StartLine": "start_line", "EndLine": "end_line"},
        also_takes=frozenset({"file", "ref", "grep", "offset", "limit"}),
        description=(
            "Read a text file of the repository exactly as it is at the head commit under review, with line numbers. "
            "`path` may be a glob (`src/**/*.py`) to read every file it matches, within a size budget. `lines` may name several ranges (`10-20,80-95`). "
            f"Shows up to {DEFAULT_WINDOW} lines from `start_line`; pass `end_line` for a different window, or `lines` (`120-160`). "
            "`match` (a regular expression) shows only the lines that match, with `context` lines around each (default 2), instead of the "
            "whole window. `from` and `to` (regular expressions) read a block: from the first line matching `from` to the next line matching `to`. "
            "`raw: true` leaves out the line numbers. `at` reads another revision of the file: `base` is the file before this PR, or give a "
            "commit, tag or branch."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path from the repository root."},
                "paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Several files in one call (instead of `path`), read in order. Names may be globs (`src/**/*.py`); at most 12 files, one shared size budget.",
                },
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
                "lines": {
                    "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}],
                    "description": "`120-160`, `120:160`, `L120-L160`, `120-` (to the window's end) or `120`; several windows as `10-20,40,80-95` or a list of them.",
                },
                "match": {
                    "type": "string",
                    "description": "Show only lines matching this regular expression (with context), within `lines` or the whole file.",
                },
                "context": {"type": "integer", "description": "Lines around each `match`, 0 to 10 (default 2)."},
                "from": {
                    "type": "string",
                    "description": "Start at the first line matching this regular expression (instead of `start_line`).",
                },
                "to": {
                    "type": "string",
                    "description": "With `from`: end at the next line matching this one, e.g. `^}` for a function.",
                },
                "raw": {"type": "boolean", "description": "Plain text, without line numbers."},
                "chars": {
                    "type": "string",
                    "description": "Characters of each shown line, for very long lines: `400-1600` (with `lines` naming the line).",
                },
                "ignore_case": {"type": "boolean", "description": "Make `match` case-insensitive."},
                "at": {
                    "type": "string",
                    "description": "Revision to read: `head` (default, the code under review), `base` (before this PR), or a commit sha, tag or branch.",
                },
            },
            "required": [],
        },
        handler=handle,
        read_only=True,
    )


DEFINITION_LINES = 40
DEFINITION_MAX = 4
_DEF_WORDS = r"(def|async def|class|function|func|fn|type|interface|struct|enum|trait|impl|const|let|var|export|public|private|protected|static)"


OUTLINE_MAX = 250
_KW = r"(?:export|default|pub(?:\([a-z]+\))?|public|private|protected|internal|static|async|abstract|final|override|open|data|sealed|unsafe|extern|const)"
_DEF_LINE = re.compile(
    rf"^(?P<indent>[ \t]{{0,8}})(?:{_KW}\s+)*(?P<kw>def|fn|func|function|class|interface|struct|enum|trait|impl|type|module|namespace|object|record|protocol|extension)\b[^\n]*"
)
_METHOD = re.compile(
    r"^(?P<indent>[ \t]{2,8})(?:(?:public|private|protected|static|async|override|final|get|set)\s+)*[A-Za-z_$][\w$]*\s*(?:<[^>\n]*>)?\([^)\n]*\)[^;\n=]*\{\s*$"
)
_NOT_METHOD = ("if", "for", "while", "switch", "catch", "return", "else", "try", "with", "function", "constructor ")


def _py_outline(text: str) -> list[tuple[int, int, int, str]] | None:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    lines = text.split("\n")
    out: list[tuple[int, int, int, str]] = []

    def walk(body: list[ast.stmt], depth: int) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                out.append((node.lineno, node.end_lineno or node.lineno, depth, lines[node.lineno - 1].strip()))
                if depth < 3:
                    walk(node.body, depth + 1)
            elif isinstance(
                node, ast.If | ast.Try | ast.With | ast.For | ast.While
            ):  # a definition under a condition is still one
                for block in (node.body, getattr(node, "orelse", []), *(h.body for h in getattr(node, "handlers", []))):
                    walk(block, depth)

    walk(tree.body, 0)
    return out


def _generic_outline(text: str) -> list[tuple[int, int, int, str]]:
    lines = text.split("\n")
    heads: list[tuple[int, int, str]] = []
    for i, raw in enumerate(lines, start=1):
        m = _DEF_LINE.match(raw)
        if m is None:
            m2 = _METHOD.match(raw)
            if m2 is None or raw.strip().startswith(_NOT_METHOD):
                continue
            m = m2
        indent = len(m.group("indent").expandtabs(2))
        heads.append((i, indent, raw.strip()))
    out: list[tuple[int, int, int, str]] = []
    for n, (line, indent, sig) in enumerate(heads):
        end = len(lines)
        for line2, indent2, _ in heads[n + 1 :]:
            if indent2 <= indent:
                end = line2 - 1
                break
        out.append((line, end, min(indent // 2, 3), sig))
    return out


def make_outline(ws: RepoView) -> ToolSpec:
    """The shape of a file: every function, class, type and method with its signature line and the lines it spans, so a reader asks for the
    ranges it needs instead of the whole file (ReadFile of a whole file was most of what the reviews' tool results held)."""

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        many = _many(args, "paths", lambda a: handle(_ctx, a))
        if many is not None:
            return many
        got = safe_path(ws.co.path, str(args.get("path") or ""))
        if isinstance(got, str):
            return err(got)
        full, rel = got
        if not full.is_file() or full.stat().st_size > MAX_FILE_BYTES:
            hint = _suggest_paths(ws, rel) if not full.is_file() else []
            return err(
                f"{rel} is not a readable text file at {ws.co.head_sha[:8]}."
                + (f" Did you mean: {', '.join(hint)}?" if hint else "")
            )
        data = full.read_bytes()
        if b"\0" in data[:8000]:
            return err(f"{rel} is a binary file.")
        text = data.decode("utf-8", errors="replace")
        entries = (_py_outline(text) if rel.endswith(".py") else None) or _generic_outline(text)
        total = text.count("\n") + (bool(text) and not text.endswith("\n"))  # as ReadFile counts
        if not entries:
            return ToolResult(text=f"{rel}: {total} lines, no definitions found; use ReadFile.")
        rows = [f"{a:>6}-{b:<6} {'  ' * d}{clip(sig)[:200]}" for a, b, d, sig in entries[:OUTLINE_MAX]]
        more = f"\n[{len(entries) - OUTLINE_MAX} more]" if len(entries) > OUTLINE_MAX else ""
        return ToolResult(
            text=f"{rel} @ {ws.co.head_sha[:8]}, {total} lines; start-end then signature\n" + "\n".join(rows) + more
        )

    return ToolSpec(
        name="Outline",
        aliases={"file": "path", "file_path": "path"},
        also_takes=frozenset(),
        description=(
            "The shape of one file at the head commit: each function, class, type and method with its signature and the lines it spans "
            "(`start-end`; nested to three levels, definitions under if/try included). Use it before ReadFile on a file you only need the interface of, then read just the ranges that matter."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path from the repository root."},
                "paths": {"type": "array", "items": {"type": "string"}, "description": "Several files in one call."},
            },
            "required": [],
        },
        handler=handle,
        read_only=True,
    )


def make_definition(ws: RepoView) -> ToolSpec:
    """Where a name is defined, and the lines that follow: a Grep for `def name` plus a ReadFile in one call. The back-test log showed
    most Grep calls were `func X|type X` lookups followed by a read of the file that held it."""

    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        many = _many(args, "names", lambda a: handle(_ctx, a))
        if many is not None:
            return many
        name = str(args.get("name") or "").strip()
        if not name or not all(c.isalnum() or c in "_$." for c in name):
            return err("name is required: a function, class, type or variable name (letters, digits, _ and $).")
        name = name.split(".")[-1]
        pattern = (
            rf"(^|[^A-Za-z0-9_$]){_DEF_WORDS}[^\n]*[^A-Za-z0-9_$.]{name}([^A-Za-z0-9_$]|$)|^\s*{name}\s*(:=|=|\(|:)"
        )
        try:
            # A `.map` file is one line of JSON holding every source: it matches any name and defines none.
            argv = ["grep", "-n", "-I", "--no-color", "-E", "-e", pattern, "--", ":(exclude,glob)**/*.map"]
            out = ws.co.git(*argv, check=False, timeout=30)
        except CheckoutError as e:
            return err(str(e))
        found: list[tuple[str, int, str]] = []
        for row in out.split("\n"):
            parts = row.split(":", 2)
            if len(parts) == 3 and parts[1].isdigit():
                found.append((parts[0], int(parts[1]), parts[2]))
        hits = [(p, n) for p, n, _ in found]
        if not hits:
            return ToolResult(text=f"No definition of {name!r} found at {ws.co.head_sha[:8]}: try Grep.")
        # Tests last: the definition a reviewer wants is the code under test, not a test helper of the same name.
        declares = re.compile(
            rf"\b(def|class|function|func|fn|type|interface|struct|enum|trait|impl|const|let|var)\s+\*?{re.escape(name)}(?![\w$])"
        )
        declared = {(p, n) for p, n, line in found if declares.search(line)}
        hits.sort(key=lambda h: (h not in declared, "test" in h[0].lower(), h[0], h[1]))
        shown: list[str] = []
        for path, line in hits[:DEFINITION_MAX]:
            got = safe_path(ws.co.path, path)
            if isinstance(got, str):
                continue
            full, rel = got
            try:
                lines = full.read_text(encoding="utf-8", errors="replace").split("\n")
            except OSError:
                continue
            chunk = lines[line - 1 : line - 1 + DEFINITION_LINES]
            body = "\n".join(f"{n:>6}  {clip(t)}" for n, t in enumerate(chunk, start=line))
            shown.append(f"{rel}:{line}\n{body}")
        more = (
            f"\n[{len(hits) - DEFINITION_MAX} more matches: pass a Grep with `paths`]"
            if len(hits) > DEFINITION_MAX
            else ""
        )
        text = "\n\n".join(shown) + more
        return ToolResult(text=text[:MAX_RESULT_CHARS], truncated=bool(more))

    return ToolSpec(
        name="Definition",
        aliases={"symbol": "name", "symbols": "names"},
        also_takes=frozenset(),
        description=(
            "Find where a function, class, type or variable is defined at the head commit and read its first lines in the same call "
            f"(up to {DEFINITION_MAX} places, {DEFINITION_LINES} lines each, line-numbered; test files last). Use it instead of a Grep for "
            "`def name` followed by ReadFile. Not a parser: when it finds nothing, use Grep."
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "The identifier, e.g. `parse_findings` or `Checkout`."},
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Several identifiers in one call.",
                },
            },
            "required": [],
        },
        handler=handle,
        read_only=True,
    )


_FILES_WORDS = {"files", "file", "names", "paths", "list", "files_with_matches", "filenames", "l"}
_COUNT_WORDS = {"count", "counts", "number", "numbers", "c"}
MAX_MULTILINE_FILES = 3000
MAX_MULTILINE_BYTES = 500_000  # module-level so a test can lower it


def _globs(value: Any, exclude: bool) -> list[str] | str:
    """pathspecs for `glob`/`exclude` arguments (a string or a list; `!x` in `glob` excludes)."""
    if isinstance(value, str):
        value = [value]
    items = [i for i in cast(list[Any], value) if isinstance(i, str)] if isinstance(value, list) else []
    return repogit.glob_pathspecs([("!" + i.lstrip("!")) if exclude else i for i in items])


def _git_grep(ws: RepoView, argv: list[str]) -> tuple[str, str | None]:
    """(output, error): `git grep` with its exit status read properly (1 is no match, anything else is a message for the caller)."""
    try:
        return ws.co.git("grep", *argv, check=True, timeout=30), None
    except CheckoutError as e:
        text = str(e)
        if "failed (1)" in text:
            return "", None
        return "", text.split(": ", 1)[-1].strip() or "git grep failed"


def _path_filter(pathspec: list[str]) -> Callable[[str], bool]:
    """A test for repository paths against the pathspecs `Grep` builds (`:(glob)x`, `:(exclude,glob)x`, or a plain path, folder or
    wildcard where `*` crosses folders as in git): no pathspec lets everything in."""
    include: list[re.Pattern[str]] = []
    exclude: list[re.Pattern[str]] = []
    for spec in pathspec:
        if spec.startswith(":(exclude,glob)"):
            exclude.append(glob_regex(spec.removeprefix(":(exclude,glob)")))
        elif spec.startswith(":(literal)"):
            include.append(re.compile(re.escape(spec.removeprefix(":(literal)")) + r"\Z"))
        elif spec.startswith(":(glob)"):
            include.append(glob_regex(spec.removeprefix(":(glob)")))
        else:
            base = spec.rstrip("/")
            include.append(re.compile(r"(?:" + re.escape(base).replace(r"\*", ".*") + r")(?:/.*)?\Z"))

    def keep(name: str) -> bool:
        return (not include or any(r.match(name) for r in include)) and not any(r.match(name) for r in exclude)

    return keep


def _multiline_grep(
    ws: RepoView, pattern: str, pathspec: list[str], rev: str, opts: "_GrepOpts", mode: str, limit: int
) -> ToolResult:
    """A pattern that spans lines (`foo(\\n  bar`), like ripgrep's `-U`: `.` does not cross a newline unless the pattern says `(?s)`; each match
    is shown as whole lines from its first line number. The pattern runs in a child process with a time limit (saferegex)."""
    pat = re.escape(pattern) if opts.fixed else pattern
    if opts.word:
        pat = rf"\b(?:{pat})\b"
    flags = re.MULTILINE | (re.IGNORECASE if opts.ignore else 0)
    try:
        re.compile(pat, flags)
    except re.error as e:
        return err(f"pattern: not a valid regular expression ({e}).")
    try:
        listing = ws.co.git("ls-tree", "-r", "-l", "-z", rev, check=False, timeout=30)
    except CheckoutError as e:
        return err(str(e))
    texts: dict[str, str] = {}
    skipped = 0
    wanted = _path_filter(pathspec)
    for entry in listing.split("\0"):
        meta, _, name = entry.partition("\t")
        parts = meta.split()
        if len(parts) < 4 or parts[1] != "blob" or not name or not wanted(name):
            continue
        size = int(parts[3]) if parts[3].isdigit() else 0
        if size > MAX_MULTILINE_BYTES or len(texts) >= MAX_MULTILINE_FILES:
            skipped += 1
            continue
        try:
            if rev == ws.co.head_sha:
                f = ws.co.path / name
                if f.is_symlink() or not f.is_file():
                    continue
                data = f.read_bytes()
            else:
                data = repogit.show_blob(ws.co, rev, name, MAX_MULTILINE_BYTES)
        except (OSError, CheckoutError):
            skipped += 1
            continue
        if b"\0" in data[:8000]:
            continue
        texts[name] = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    note = (
        f"\n[{skipped} files not searched (over {MAX_MULTILINE_BYTES:,} bytes, unreadable or past the first {MAX_MULTILINE_FILES}): narrow `paths` or `glob`]"
        if skipped
        else ""
    )
    found = saferegex.spans(pat, flags, texts.items())
    if isinstance(found, str):
        return err(f"pattern: {found}")
    per_file = {n: spans for n, spans in found.items() if spans}
    if not per_file:
        return ToolResult(text=f"No matches for {pattern!r} (multiline) at {rev[:8]}.{note}", truncated=bool(skipped))
    if mode in ("files", "count"):
        names = sorted(per_file)
        text = "\n".join(n if mode == "files" else f"{n}:{len(per_file[n])}" for n in names[:limit])
        more = f"\n[{len(names) - limit} more files: narrow `paths` or the pattern]" if len(names) > limit else ""
        return ToolResult(text=text + more + note, truncated=bool(more) or bool(skipped))
    rows: list[str] = []
    total = 0
    for name in sorted(per_file):
        text = texts[name]
        for start, end in per_file[name]:
            total += 1
            if total > limit:
                continue
            line = text.count("\n", 0, start) + 1
            if opts.only:
                rows.append(f"{name}:{line}:{clip(text[start:end].split(chr(10))[0])}")
                continue
            sol = text.rfind("\n", 0, start) + 1  # whole lines, from the first line's start to the last line's end
            eol = text.find("\n", end)
            shown = text[sol : len(text) if eol == -1 else eol].split("\n")
            rows += [f"{name}:{line + i}:{clip(t)}" for i, t in enumerate(shown[:6])]
            if len(shown) > 6:
                rows.append(f"{name}:{line + 6}:[+{len(shown) - 6} more lines in this match]")
    more = f"\n[{total - limit} more matches: narrow `paths` or the pattern]" if total > limit else ""
    return ToolResult(text="\n".join(rows)[:MAX_RESULT_CHARS] + more + note, truncated=bool(more) or bool(skipped))


@dataclass
class _GrepOpts:
    fixed: bool
    ignore: bool
    word: bool
    only: bool


_EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
# Formats that can pass git's test for a binary file (no NUL near the start) and are noise in a search. A path or glob that names one
# searches it.
_DOCUMENTS = ("pdf", "ps", "eps")
MAX_ELSEWHERE = 8


def _elsewhere(ws: RepoView, flags: list[str], pattern: str, rev: str, narrowed: bool) -> str:
    """What to say beside "no matches": the files outside `paths`/`glob` that do match, and whether the name in the pattern occurs at
    all, so that a wrong scope or an over-exact expression does not read as "it is not there"."""
    tail = [*([rev] if rev != "HEAD" else []), "--"]

    def files(extra: list[str]) -> list[str]:
        out, problem = _git_grep(ws, ["-I", "--no-color", "-l", *extra, *tail])
        if problem:
            return []
        return [r.removeprefix(f"{rev}:") for r in out.split("\n") if r]

    def listed(names: list[str]) -> str:
        more = f" and {len(names) - MAX_ELSEWHERE} more" if len(names) > MAX_ELSEWHERE else ""
        return ", ".join(names[:MAX_ELSEWHERE]) + more

    if narrowed:
        found = files([*flags, "-e", pattern])
        if found:
            return f" Outside `paths`/`glob` it does match, in: {listed(found)}."
    names = _names(pattern)
    if names and names[0] != pattern:
        found = files(["-F", "-e", names[0]])
        if found:
            return f" The text {names[0]!r} itself occurs in: {listed(found)}; a shorter pattern would show how it is written."
    return ""


def _empty_filters(ws: RepoView, filters: list[tuple[str, list[str]]], rev: str, label: str) -> list[str]:
    """The paths and globs (as asked) that name no file at all, so that one does not read as a search with no hits."""
    empty: list[str] = []
    for asked, specs in filters:
        try:
            found = ws.co.git("diff", "--name-only", _EMPTY_TREE, rev, "--", *specs, check=True, timeout=30)
        except CheckoutError:
            continue  # the search itself reports what git makes of it
        if not found.strip():
            empty.append(asked)
    return empty


PATHSPEC_BATCH = 500


def _narrowed(ws: RepoView, paths: list[str], includes: list[str], rev: str) -> list[str]:
    """The files under `paths` that an include glob names, as literal pathspecs. Git takes several pathspecs as "any of these", so passing
    both would search every `*.py` of the repository as well as all of `paths`."""
    listed = ws.co.git("diff", "--name-only", "-z", _EMPTY_TREE, rev, "--", *paths, check=True, timeout=30)
    wanted = _path_filter(includes)
    return [f":(literal){f}" for f in listed.split("\0") if f and wanted(f)]


def make_grep(ws: RepoView) -> ToolSpec:
    def search(_ctx: ToolContext, args: dict[str, Any], notes: list[str]) -> ToolResult:
        pattern = str(args.get("pattern") or "")
        if not pattern:
            sent = ", ".join(sorted(k for k, v in args.items() if v not in (None, "", []))) or "nothing"
            asked = args.get("paths")
            named = [
                p for p in (cast(list[Any], asked) if isinstance(asked, list) else [asked]) if isinstance(p, str) and p
            ]
            instead = ""
            for p in named[:3]:
                full = ws.co.path / p
                if any(c in p for c in "*?["):
                    instead += f" `{p}` is a glob, used only together with a `pattern`."
                elif safe_path(ws.co.path, p.rstrip("*/") or ".").__class__ is str or not full.exists():
                    instead += f" `{p}` does not exist."
                else:
                    tool = "ListFiles" if full.is_dir() else "ReadFile"
                    instead += f' To see `{p}`, call {tool} with path "{p}".'
            return err(
                f"pattern is required: Grep takes `pattern` (a regular expression) and optionally `paths`; you sent {sent}.{instead}"
            )
        raw_paths = args.get("paths")
        if isinstance(raw_paths, str):
            raw_paths = [raw_paths]
        pathspec: list[str] = []
        filters: list[tuple[str, list[str]]] = []  # each path or include glob as asked, with its pathspecs
        skipped: list[str] = []  # one unusable path does not cost the search over the others
        for item in cast(list[Any], raw_paths) if isinstance(raw_paths, list) else []:
            if not isinstance(item, str):
                continue
            if item.startswith(":"):
                skipped.append(f"{item!r}: pathspec magic (a leading ':') is not allowed")
                continue
            bad = safe_path(ws.co.path, item.rstrip("*/") or ".") if item not in (".", "") else None
            if isinstance(bad, str):
                skipped.append(f"{item!r}: {bad}")
                continue
            expanded = repogit.expand_braces(item)
            filters.append((item, expanded))
            pathspec += expanded
        if skipped and not pathspec:
            return err(f"paths: {'; '.join(skipped)}")
        if skipped:
            notes.append(f"[paths left out: {'; '.join(skipped)}]")
        for key, negate in (("glob", False), ("include", False), ("exclude", True)):
            if args.get(key):
                more_specs = _globs(args[key], negate)
                if isinstance(more_specs, str):
                    return err(more_specs)
                pathspec += more_specs
                if not negate:
                    value = args[key]
                    for one in cast(list[Any], value) if isinstance(value, list) else [value]:
                        includes = [x for x in repogit.glob_pathspecs([one]) if not x.startswith(":(exclude")]
                        if includes:
                            filters.append((str(one), list(includes)))
        rev, label = "HEAD", ws.co.head_sha[:8]
        if not repogit.is_head(args.get("at") or args.get("ref")):
            ref = repogit.resolve_ref(ws.co, args.get("at") or args.get("ref"))
            if isinstance(ref, str):
                return err(ref)
            rev, label = ref
        empty = _empty_filters(ws, filters, ws.co.head_sha if rev == "HEAD" else rev, label)
        if empty:
            named = ", ".join(repr(e) for e in empty)
            if len(empty) == len(filters):  # nothing to search: "No matches" would read as "it is not there"
                # From the revision searched, listed once; no further than the four that are shown.
                listed = _tracked(ws, rev)
                near: list[str] = []
                for e in empty:
                    if len(near) < 4 and not any(c in e for c in "*?[{"):
                        near += [p for p in _suggest_paths(ws, e.rstrip("/"), listed) if p not in near]
                hint = f" Did you mean: {', '.join(near[:4])}?" if near else " Check it with ListFiles."
                return err(
                    f"nothing was searched: no file at {label} matches {named} (a path that is not there).{hint}"
                )
            notes.append(
                f"[no file at {label} matches {named}: nothing was searched there; any results below are from the other paths only]"
            )
        excludes = [x for x in pathspec if x.startswith(":(exclude")]
        includes = [x for x in pathspec if x.startswith(":(glob)")]
        paths = [x for x in pathspec if x not in excludes and x not in includes]
        if paths and includes:
            try:
                files = _narrowed(ws, paths, includes, ws.co.head_sha if rev == "HEAD" else rev)
            except CheckoutError as e:
                return err(f"paths: {e}")
            if not files:
                return ToolResult(text=f"No file under `paths` matches `glob` at {label}: nothing was searched.")
            pathspec = files + excludes
        limit = max(1, min(int_arg(args, "max_matches", 50), 200))
        ignore = bool(args.get("ignore_case")) or args.get("case_sensitive") is False
        mode_word = str(args.get("output") or args.get("mode") or "lines").strip().lower()
        mode = "files" if mode_word in _FILES_WORDS else "count" if mode_word in _COUNT_WORDS else "lines"
        if args.get("files_with_matches") or args.get("files_only"):
            mode = "files"
        if args.get("multiline"):
            opts = _GrepOpts(bool(args.get("fixed")), ignore, bool(args.get("word")), bool(args.get("only_matching")))
            return _multiline_grep(ws, pattern, pathspec, ws.co.head_sha if rev == "HEAD" else rev, opts, mode, limit)
        around = max(0, min(int_arg(args, "context", 0), 10))
        before = max(0, min(int_arg(args, "before", around), 10))
        after = max(0, min(int_arg(args, "after", around), 10))
        whole = bool(args.get("function")) and mode == "lines"
        only = bool(args.get("only_matching")) and mode == "lines"
        if args.get("fixed"):
            kind, pat = "-F", pattern
        elif repogit.needs_pcre(pattern):
            kind, pat = "-P", pattern
        else:
            kind, pat = "-E", pattern
        base = ["-I", "--no-color"]
        base += ["-l"] if mode == "files" else ["-c"] if mode == "count" else ["-n"]
        if mode == "lines":
            base += ["-W"] if whole else [] if only else [f"-B{before}"] * bool(before) + [f"-A{after}"] * bool(after)
            base += ["-o"] if only else []
        base += ["-i"] * ignore + ["-w"] * bool(args.get("word"))
        named = [x for x in pathspec if x not in excludes]
        excludes += [
            f":(exclude,glob)**/*.{kind_}"
            for kind_ in _DOCUMENTS
            if not any(x.lower().rstrip(")").endswith(f".{kind_}") for x in named)
        ]
        batches = [named[i : i + PATHSPEC_BATCH] + excludes for i in range(0, len(named), PATHSPEC_BATCH)] or [excludes]

        def run(flags: list[str], expression: str) -> tuple[str, str | None]:
            found: list[str] = []
            for batch in batches:  # a long list of files is searched in parts: a command line has a limit
                tail = [*([rev] if rev != "HEAD" else []), "--", *batch]
                part, problem = _git_grep(ws, [*base, *flags, "-e", expression, *tail])
                if problem:
                    return "", problem
                if part.strip():
                    found.append(part.rstrip("\n"))
            return ("\n--\n" if before or after or whole else "\n").join(found), None

        out, problem = run([kind], pat)
        if (
            problem and kind == "-P"
        ):  # git built without PCRE: turn the common escapes into classes and use extended syntax
            posix, ci = repogit.to_posix(pattern)
            out, problem = run([*(["-i"] if ci and not ignore else []), "-E"], posix)
        if problem:
            return err(f"pattern: {problem}")
        rows = [r for r in out.split("\n") if r]
        if rev != "HEAD":
            rows = [r[len(rev) + 1 :] if r.startswith(rev + ":") else r for r in rows]
        if not rows:
            flags = [kind, *(["-i"] * ignore), *(["-w"] * bool(args.get("word")))]
            hint = _elsewhere(ws, flags, pat, rev, bool(pathspec))
            return ToolResult(text=f"No matches for {pattern!r} at {label}.{hint}")
        shows: re.Pattern[str] | None = None
        try:  # only to choose which part of a long line to show: a pattern Python reads differently just shows its start
            if not re.search(r"[*+}]\)[*+{]", pattern):  # nested repeats could run for ever here
                shows = re.compile(re.escape(pattern) if args.get("fixed") else pattern, re.IGNORECASE if ignore else 0)
        except re.error:
            pass
        if mode in ("files", "count"):
            rows.sort()
            more = f"\n[{len(rows) - limit} more files: narrow `paths` or the pattern]" if len(rows) > limit else ""
            return ToolResult(text="\n".join(rows[:limit]) + more, truncated=bool(more))
        if before or after or whole:
            # Context or function output is groups of rows (git separates them with `--`): the limit counts matches, not rows, so a
            # group is never cut in the middle and the footer counts what is left.
            groups: list[list[str]] = [[]]
            for r in rows:
                if r == "--":
                    groups.append([])
                else:
                    groups[-1].append(clip_around(r, shows))
            groups = [g for g in groups if g]
            skip = max(0, int_arg(args, "skip", 0))
            if skip and skip >= len(groups):
                return ToolResult(text=f"Only {len(groups)} matches: skip={skip} is past the last.")
            text = "\n--\n".join("\n".join(g) for g in groups[skip : skip + limit])
            left = len(groups) - skip - limit
            more = (
                f"\n[{left} more matches: pass skip={skip + limit}, or narrow `paths` or the pattern]"
                if left > 0
                else ""
            )
            return ToolResult(text=text[:MAX_RESULT_CHARS] + more, truncated=bool(more) or len(text) > MAX_RESULT_CHARS)
        skip = max(0, int_arg(args, "skip", 0))
        kept = [clip_around(r, shows) for r in rows[skip : skip + limit]]
        left = len(rows) - skip - limit
        more = (
            f"\n[{left} more matches: pass skip={skip + limit}, or narrow `paths` or the pattern]" if left > 0 else ""
        )
        if not kept:
            return ToolResult(text=f"Only {len(rows)} matches: skip={skip} is past the last.")
        return ToolResult(text="\n".join(kept) + more, truncated=bool(more))

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        notes: list[str] = []
        result = search(ctx, args, notes)
        if notes and not result.is_error:
            result.text = "\n".join(notes) + "\n" + result.text
        return result

    return ToolSpec(
        name="Grep",
        aliases={
            "match": "pattern",
            "query": "pattern",
            "regex": "pattern",
            "path": "paths",
            "-i": "ignore_case",
            "-A": "after",
            "-B": "before",
            "-C": "context",
            "head_limit": "max_matches",
        },
        also_takes=frozenset({"include", "case_sensitive", "mode", "files_with_matches", "files_only", "ref"}),
        description=(
            "Search the repository at the head commit with a regular expression (`\\d`, `\\w`, `(?i)` and lookahead work; `fixed: true` for "
            "a literal). Returns `path:line:text`. Use it to find callers, definitions and other uses before calling a change wrong. "
            "Narrow with `glob` (`*.py`, `src/**/*.ts`; `!tests/**` leaves out) and `paths` (both: the globbed files under those paths); `ignore_case`, `word`; `output: files` lists "
            "only the files that match and `output: count` counts per file; `only_matching` prints just the matched text; `multiline: true` "
            "lets a pattern span lines; `before`/`after`/`context` show surrounding lines; `at` searches another revision (`base` is "
            "before this PR, or a commit, tag or branch)."
        ),
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Limit to these paths or globs.",
                },
                "glob": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "File globs to search, at any depth when there is no slash (`*.py`, `src/**/*.ts`); a leading `!` leaves matches out (`!**/test_*`).",
                },
                "exclude": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "File globs to leave out (`**/test_*`, `docs/**`); the same as a `!` glob.",
                },
                "fixed": {"type": "boolean"},
                "ignore_case": {"type": "boolean"},
                "word": {"type": "boolean", "description": "Match whole words only."},
                "output": {
                    "type": "string",
                    "description": "`lines` (default), `files` (names of the files that match) or `count` (matches per file).",
                },
                "only_matching": {"type": "boolean", "description": "Print only the matched text, not the whole line."},
                "multiline": {
                    "type": "boolean",
                    "description": "Let the pattern match across line breaks (`.` still stops at a newline unless `(?s)`).",
                },
                "max_matches": {"type": "integer"},
                "skip": {
                    "type": "integer",
                    "description": "Leave out the first matches, to read on after a cut list (`lines` output; not with `multiline`).",
                },
                "context": {
                    "type": "integer",
                    "description": "Lines of context around each match, 0 to 10 (default 0).",
                },
                "before": {"type": "integer", "description": "Lines before each match (overrides `context`)."},
                "after": {"type": "integer", "description": "Lines after each match (overrides `context`)."},
                "function": {
                    "type": "boolean",
                    "description": "Show the whole function or block around each match (git grep -W) instead of one line; use max_matches to keep it short.",
                },
                "at": {
                    "type": "string",
                    "description": "Revision to search: `head` (default), `base` (before this PR), or a commit sha, tag or branch.",
                },
            },
            "required": ["pattern"],
        },
        handler=handle,
        read_only=True,
    )


def ListFilesImpl(ws: RepoView, raw: str, note: str = "", rev: str = "HEAD") -> ToolResult:
    """One folder at the head commit. A folder that does not exist answers with its nearest folder that does (the intent is
    clear: the model is looking for something around there), saying so."""
    raw = raw.strip().strip("/")
    if raw == ".":  # a model reads "the root" as "." as often as "": both mean the root
        raw = ""
    wanted, out = raw, ""
    while True:
        tree = rev
        if raw:
            got = safe_path(ws.co.path, raw)
            if isinstance(got, str):
                return err(got)
            tree = f"{rev}:{got[1]}"
        out = ws.co.git("ls-tree", "-l", tree, check=False)
        if out.strip() or not raw:
            break
        raw = str(PurePosixPath(raw).parent) if "/" in raw else ""
    if not out.strip():
        return err(
            f"{wanted or '.'} is not a folder of the repository at {rev[:8] if rev != 'HEAD' else ws.co.head_sha[:8]}."
        )
    if raw != wanted:
        note += f"{wanted} is not a folder at {rev[:8] if rev != 'HEAD' else ws.co.head_sha[:8]}; the nearest folder that exists is {raw or '.'}:\n"
    rows: list[str] = []
    for line in out.split("\n")[:300]:
        meta, _, name = line.partition("\t")
        parts = meta.split()
        if len(parts) < 4:
            continue
        rows.append(f"{name}/" if parts[1] == "tree" else f"{name}  ({parts[3]} bytes)")
    return ToolResult(text=note + "\n".join(rows))


MAX_FOUND = 200


def glob_regex(pattern: str) -> re.Pattern[str]:
    """A glob over repository paths: `*` and `?` stay inside one folder, `**` crosses folders (`src/**/*.ts`, `**/test_*.py`)."""
    alternatives = repogit.expand_braces(pattern)
    if len(alternatives) > 1:
        return re.compile("|".join(f"(?:{glob_regex(a).pattern})" for a in alternatives))
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
            continue
        if pattern.startswith("**", i):
            out += ".*"
            i += 2
            continue
        out += "[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c)
        i += 1
    return re.compile(out + r"\Z")


def find_files(ws: RepoView, pattern: str, raw: str, rev: str = "HEAD") -> ToolResult:
    """Every file under `raw` (the whole repository when empty) at the head commit whose path, relative to `raw`, matches the glob `pattern`."""
    raw = raw.strip().strip("/")
    spec: list[str] = []
    folder = ""
    if raw and raw != ".":
        got = safe_path(ws.co.path, raw)
        if isinstance(got, str):
            return err(got)
        folder = got[1]  # the cleaned spelling (`./src`, `src//` and the like are `src`)
        spec = ["--", folder]
    try:
        rx = glob_regex(pattern.strip().lstrip("/"))
    except re.error as e:
        return err(f"pattern: {e}")
    rows: list[str] = []
    try:
        listing = ws.co.git("ls-tree", "-r", "-l", rev, *spec, check=False, timeout=30)
    except CheckoutError as e:
        return err(str(e))
    for line in listing.split("\n"):
        meta, _, name = line.partition("\t")
        parts = meta.split()
        rel = name.removeprefix(folder + "/") if folder else name
        if len(parts) >= 4 and rx.match(rel):
            rows.append(f"{name}  ({parts[3]} bytes)")
    note = ""
    if not rows:  # `*clientLog*` for `client-log.ts`: again, ignoring case, `-` and `_`
        loose = glob_regex(re.sub(r"[-_]", "", pattern.strip().lstrip("/").lower()))
        for line in listing.split("\n"):
            meta, _, name = line.partition("\t")
            parts = meta.split()
            rel = name.removeprefix(folder + "/") if folder else name
            if len(parts) >= 4 and loose.match(re.sub(r"[-_]", "", rel.lower())):
                rows.append(f"{name}  ({parts[3]} bytes)")
        if rows:
            note = f"[no exact match for {pattern}; these match ignoring case, `-` and `_`]\n"
    if not rows:  # `**/*name*` for a paper or package kept in a folder of that name: the files under matching folders
        for line in listing.split("\n"):
            meta, _, name = line.partition("\t")
            parts = meta.split()
            folders = (name.removeprefix(folder + "/") if folder else name).split("/")[:-1]
            if len(parts) >= 4 and any(rx.match("/".join(folders[: i + 1])) for i in range(len(folders))):
                rows.append(f"{name}  ({parts[3]} bytes)")
        if rows:
            note = f"[no file name matches {pattern}; these are in folders that match it]\n"
    if not rows:
        return ToolResult(text=f"No file matches {pattern} at {rev[:8] if rev != 'HEAD' else ws.co.head_sha[:8]}.")
    more = len(rows) - MAX_FOUND
    text = note + "\n".join(rows[:MAX_FOUND])
    footer = f"\n[{more} more files match: narrow the pattern or the folder]" if more > 0 else ""
    return ToolResult(text=text + footer, truncated=more > 0)


def make_list_files(ws: RepoView) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        wanted = args.get("pattern")
        if isinstance(wanted, list):  # several patterns: any of them
            globs = [str(g) for g in cast(list[Any], wanted)]
            wanted = "{" + ",".join(globs) + "}" if len(globs) > 1 else "".join(globs)
        pattern = str(wanted or "").strip()
        rev, label = "HEAD", ws.co.head_sha[:8]
        if not repogit.is_head(args.get("at") or args.get("ref")):
            ref = repogit.resolve_ref(ws.co, args.get("at") or args.get("ref"))
            if isinstance(ref, str):
                return err(ref)
            rev, label = ref
        if pattern:
            return find_files(ws, pattern, str(args.get("path") or ""), rev)
        note = f"At {label}:\n" if rev != "HEAD" else ""
        return ListFilesImpl(ws, str(args.get("path") or ""), note=note, rev=rev)

    return ToolSpec(
        name="ListFiles",
        aliases={"dir": "path", "folder": "path", "directory": "path", "glob": "pattern"},
        also_takes=frozenset({"ref"}),
        description=(
            "List one folder of the repository at the head commit (not recursive): files with sizes, folders with a slash. "
            "With `pattern` (a glob such as `src/**/*.ts` or `**/test_*.py`) it instead finds every matching file under `path`, in any folder."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Folder, relative to the root; empty for the root."},
                "pattern": {
                    "type": "string",
                    "description": "Glob of file paths to find in all folders under `path` (`*` stays in a folder, `**` crosses folders).",
                },
                "at": {
                    "type": "string",
                    "description": "Revision to list: `head` (default), `base` (before this PR), or a commit, tag or branch.",
                },
            },
        },
        handler=handle,
        read_only=True,
    )


def repo_tools(view: RepoView) -> list[ToolSpec]:
    """The tools of this module over `view`: ReadFile, Grep, Definition, Outline, ListFiles, History."""
    return [
        make_read_file(view),
        make_grep(view),
        make_definition(view),
        make_outline(view),
        make_list_files(view),
        repogit.make_history(view),
    ]
