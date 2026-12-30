"""`Query`: ask a structured file a question instead of reading it (JSON, JSON Lines, CSV, TSV, TOML, lock files).

Why: reviewers probed large data files with long streaks of `Grep` calls to count rows, find distinct values and check ids, and read whole lock
files to learn which versions moved (problem reports, December 2026). Here the file is loaded into an in-memory SQLite table and asked in SQL,
or summarised, or compared with the PR's base. Nothing is executed from the file and the database is new for each call, read-only by
authorizer and stopped after a few seconds."""

import csv
import difflib
import io
import itertools
import json
import re
import sqlite3
import time
import tomllib
from pathlib import PurePosixPath
from typing import Any, cast

from strata_python.gitrepo import CheckoutError

from strataagent import repogit
from strataagent.repotools import MAX_READ_BYTES, MAX_RESULT_CHARS, RepoView, err, safe_path
from strataagent.tools import ToolContext, ToolResult, ToolSpec

MAX_ROWS = 200
MAX_CELL = 500
SQL_SECONDS = 5.0
MAX_CHANGES = 300

FORMATS = {
    ".json": "json",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".csv": "csv",
    ".tsv": "tsv",
    ".toml": "toml",
    ".lock": "toml",  # uv.lock, poetry.lock, Cargo.lock
}


class Unreadable(Exception):
    """The file cannot be read as data; the message says why."""


def _format(rel: str) -> str:
    name = PurePosixPath(rel).name
    found = FORMATS.get(PurePosixPath(name).suffix.lower())
    if found is None:
        raise Unreadable(f"{rel}: Query reads {', '.join(sorted(FORMATS))} files; use ReadFile or Grep.")
    return found


def parse(rel: str, data: bytes) -> Any:
    kind = _format(rel)
    try:
        text = data.decode("utf-8-sig")
        if kind == "json":
            return json.loads(text)
        if kind == "jsonl":
            return [json.loads(line) for line in text.splitlines() if line.strip()]
        if kind == "toml":
            return tomllib.loads(text)
        csv.field_size_limit(MAX_READ_BYTES)
        return list(csv.DictReader(io.StringIO(text), delimiter="\t" if kind == "tsv" else ","))
    except (ValueError, csv.Error) as e:  # covers bad JSON, TOML and UTF-8
        raise Unreadable(f"{rel} does not parse as {kind}: {e}") from None


def _load(ws: RepoView, rel: str, at: Any) -> bytes:
    """The file at the head, or at another revision (`base`, a commit)."""
    got = safe_path(ws.co.path, rel)
    if isinstance(got, str):
        raise Unreadable(got)
    full, clean = got
    if repogit.is_head(at):
        if not full.is_file():
            raise Unreadable(f"{clean} is not a file at {ws.co.head_sha[:8]}.")
        if full.stat().st_size > MAX_READ_BYTES:
            raise Unreadable(f"{clean} is over the {MAX_READ_BYTES:,}-byte limit.")
        return full.read_bytes()
    ref = repogit.resolve_ref(ws.co, at)
    if isinstance(ref, str):
        raise Unreadable(ref)
    sha, label = ref
    entry = repogit.tree_entry(ws.co, sha, clean)
    if entry is None or entry[0] != "blob":
        raise Unreadable(f"{clean} does not exist at {label}.")
    if entry[1] > MAX_READ_BYTES:
        raise Unreadable(f"{clean} is over the {MAX_READ_BYTES:,}-byte limit at {label}.")
    try:
        return repogit.show_blob(ws.co, sha, clean, MAX_READ_BYTES)
    except CheckoutError as e:
        raise Unreadable(str(e)) from None


def pick(value: Any, pointer: str) -> Any:
    """The node a dot path names (`packages`, `items.0.name`); `*` takes the rest of the path from every child."""
    # `packages."node_modules/x.js"` and `packages['a.b']`: quotes keep a key that has dots in it whole.
    # A quoted empty key is kept: npm's lock files keep the root package under `packages[""]`.
    found = re.finditer(r""""([^"]*)"|'([^']*)'|([^.\[\]"']+)""", pointer.strip())
    parts = [next(g for g in m.groups() if g is not None) for m in found]
    for n, part in enumerate(parts):
        if part == "*":
            children = list(cast(dict[str, Any], value).values()) if isinstance(value, dict) else value
            if not isinstance(children, list):
                raise Unreadable(f"pointer: `*` needs an object or a list at {'.'.join(parts[:n]) or 'the top'}.")
            rest = ".".join(parts[n + 1 :])
            out: list[Any] = []
            for child in children:  # pyright: ignore[reportUnknownVariableType]
                try:
                    out.append(pick(child, rest))
                except Unreadable:
                    continue  # a child without that key has nothing to add
            return out
        if isinstance(value, dict) and part in value:
            value = cast(dict[str, Any], value)[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(cast(list[Any], value)):
            value = cast(list[Any], value)[int(part)]
        else:
            if isinstance(value, dict):
                names: list[str] = [str(k) for k in cast(dict[str, Any], value)]
                near: list[str] = difflib.get_close_matches(part, names, n=5, cutoff=0.4)
                keys = ", ".join([*near, *[k for k in names if k not in near]][:30])
            else:
                keys = _kind(value)
            raise Unreadable(f"pointer: no {part!r} at {'.'.join(parts[:n]) or 'the top'} (there: {keys}).")
    return value


def _has_value(entry: Any) -> bool:
    return isinstance(entry, dict) and any(str(k).lower() == "value" for k in cast(dict[str, Any], entry))


def _columns(value: Any) -> set[str]:
    """The names `rows_of` would give, lower case, without building or serialising the table."""
    if isinstance(value, dict):
        entries = list(cast(dict[str, Any], value).values())
        names = {"key", "value"}
        if 2 * sum(isinstance(v, dict) for v in entries) >= len(entries):  # as `rows_of`
            for v in entries:
                if isinstance(v, dict):
                    names.update(str(k).lower() for k in cast(dict[str, Any], v))
        return names
    names: set[str] = set()
    for item in cast(list[Any], value):
        names.update(str(k).lower() for k in cast(dict[str, Any], item)) if isinstance(item, dict) else names.add(
            "value"
        )
    return names


def rows_of(value: Any) -> tuple[list[str], list[list[Any]]]:
    """A table from any node: a list gives a row each, a scalar one row. An object gives a row per key with `key` and `value`; when every
    least half the values are objects, their fields are columns too (fewer would make columns of one entry's keys that mean nothing)."""
    if isinstance(value, dict):
        entries = cast(dict[str, Any], value)
        alike = 2 * sum(isinstance(v, dict) for v in entries.values()) >= len(entries)
        items: list[Any] = [
            # The whole entry as `value`, unless it has a field of that name in any spelling: SQLite's names ignore case.
            {"key": k, **cast(dict[str, Any], v), **({} if _has_value(v) else {"value": v})}
            if alike and isinstance(v, dict)
            else {"key": k, "value": v}
            for k, v in entries.items()
        ]
    elif isinstance(value, list):
        items = cast(list[Any], value)
    else:
        items = [value]
    records = [cast(dict[str, Any], i) if isinstance(i, dict) else {"value": i} for i in items]
    columns: dict[str, str] = {}  # lower case -> as first written: SQLite's names ignore case
    for record in records:
        for k in record:
            columns.setdefault(str(k).lower(), str(k))
    names = list(columns.values()) or ["value"]

    def cell(v: Any) -> Any:
        if isinstance(v, dict | list):
            return json.dumps(v, ensure_ascii=False)
        if isinstance(v, int) and not -(2**63) <= v < 2**63:
            return str(v)
        return v if v is None or isinstance(v, str | int | float) else str(v)

    table: list[list[Any]] = []
    for record in records:
        lower = {str(k).lower(): v for k, v in record.items()}
        table.append([cell(lower.get(n.lower())) for n in names])
    return names, table


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


_ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


def _authorize(action: int, *_: str | None) -> int:
    return sqlite3.SQLITE_OK if action in _ALLOWED else sqlite3.SQLITE_DENY


def _sql_help(node: Any, columns: list[str], problem: str) -> str:
    """What to do next after a failed SELECT: the columns (not hundreds of them), and where a missing one lives."""
    more = f", and {len(columns) - 30} more" if len(columns) > 30 else ""
    out = f"sql: {problem}. The table here is t({', '.join(columns[:30])}{more}); one SELECT only."
    missing = re.match(r"no such column: (?:\w+\.)?(\w+)", problem)
    if missing and isinstance(node, dict):
        found = (
            str(k)
            for k, v in cast(dict[str, Any], node).items()
            if isinstance(v, list | dict) and missing[1].lower() in _columns(v)
        )
        under = list(itertools.islice(found, 5))
        if under:
            out += f" `{missing[1]}` is a column under `pointer`: {', '.join(under)}."
    if "malformed JSON" in problem:
        out += " Only nested objects and lists are JSON text; a plain string is used as it is, without json_extract."
    return out


def run_sql(columns: list[str], rows: list[list[Any]], sql: str) -> tuple[list[str], list[tuple[Any, ...]], bool]:
    """`sql` over the table `t`: (column names, up to MAX_ROWS rows, whether there were more)."""
    con = sqlite3.connect(":memory:")
    try:
        con.execute(f"CREATE TABLE t ({', '.join(_quote(c) for c in columns)})")
        con.executemany(f"INSERT INTO t VALUES ({', '.join('?' * len(columns))})", rows)  # noqa: S608 - placeholders only
        deadline = time.monotonic() + SQL_SECONDS
        con.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
        con.set_authorizer(_authorize)
        try:
            cur = con.execute(sql)
            got = cur.fetchmany(MAX_ROWS + 1)
        except (sqlite3.Error, sqlite3.Warning) as e:
            raise Unreadable(str(e)) from None
        names = [d[0] for d in cur.description or []]
        return names, got[:MAX_ROWS], len(got) > MAX_ROWS
    finally:
        con.close()


def _show(v: Any) -> str:
    text = "" if v is None else str(v).replace("\n", "\\n").replace("\t", "\\t")
    return text if len(text) <= MAX_CELL else text[:MAX_CELL] + " [cut]"


def _table(names: list[str], rows: list[tuple[Any, ...]]) -> str:
    return "\n".join(["\t".join(names), *("\t".join(_show(v) for v in row) for row in rows)])


def _kind(v: Any) -> str:
    if isinstance(v, dict):
        return f"object of {len(cast(dict[str, Any], v))} keys"
    if isinstance(v, list):
        return f"list of {len(cast(list[Any], v))}"
    return type(v).__name__


def summary(value: Any) -> str:
    out = [_kind(value)]
    if isinstance(value, dict):
        items = list(cast(dict[str, Any], value).items())
        out += [f"  {k}: {_kind(v)}" for k, v in items[:60]]
        if len(items) > 60:
            out.append(f"  [{len(items) - 60} more keys]")
    columns, rows = rows_of(value)
    out.append(f"as table t: {len(rows)} rows, columns {', '.join(columns[:60])}")
    if isinstance(value, list):
        out.append(_table(columns, [tuple(r) for r in rows[:3]]))
    return "\n".join(out)


def _packages(rel: str, doc: Any) -> dict[str, set[str]] | None:
    """name -> versions of a lock file, or None when `doc` is not one."""
    out: dict[str, set[str]] = {}
    if not isinstance(doc, dict):
        return None
    d = cast(dict[str, Any], doc)
    name = PurePosixPath(rel).name
    if name == "package-lock.json" and isinstance(d.get("packages"), dict):
        for where, entry in cast(dict[str, Any], d["packages"]).items():
            if where and isinstance(entry, dict):
                package = str(where).rsplit("node_modules/", 1)[-1]
                version = cast(dict[str, Any], entry).get("version") or cast(dict[str, Any], entry).get("resolved")
                out.setdefault(package, set()).add(str(version or "linked"))
        return out
    if name.endswith(".lock") and isinstance(d.get("package"), list):
        for entry in cast(list[Any], d["package"]):
            if isinstance(entry, dict):
                e = cast(dict[str, Any], entry)
                version = str(e.get("version") or "")
                source = e.get("source")
                git = (
                    str(cast(dict[str, Any], source).get("git") or "")
                    if isinstance(source, dict)
                    else str(source or "")
                )
                if "#" in git:  # a git dependency moves by commit, often under one version number
                    version += f" @{git.rsplit('#', 1)[1][:10]}"
                out.setdefault(str(e.get("name") or "?"), set()).add(version)
        return out
    return None


def changes(rel: str, before: Any, after: Any) -> str:
    """What differs: packages and versions for a lock file, else keys (of an object) or rows (of a list)."""
    old_p, new_p = _packages(rel, before), _packages(rel, after)
    lines: list[str] = []
    if old_p is not None and new_p is not None:
        for n in sorted(old_p.keys() | new_p.keys()):
            was, now = old_p.get(n), new_p.get(n)
            if was is None:
                lines.append(f"added    {n} {', '.join(sorted(now or set()))}")
            elif now is None:
                lines.append(f"removed  {n} {', '.join(sorted(was))}")
            elif was != now:
                lines.append(f"changed  {n} {', '.join(sorted(was))} -> {', '.join(sorted(now))}")
        head = f"{len(lines)} packages differ"
    elif isinstance(before, dict) and isinstance(after, dict):
        a, b = cast(dict[str, Any], before), cast(dict[str, Any], after)
        lines += [f"added    {k}: {_show(json.dumps(b[k], default=str))}" for k in b if k not in a]
        lines += [f"removed  {k}: {_show(json.dumps(a[k], default=str))}" for k in a if k not in b]
        lines += [
            f"changed  {k}: {_show(json.dumps(a[k], default=str))} -> {_show(json.dumps(b[k], default=str))}"
            for k in a
            if k in b and a[k] != b[k]
        ]
        head = f"{len(lines)} keys differ"
    else:

        def seen(v: Any) -> list[str]:
            items = cast(list[Any], v) if isinstance(v, list) else [v]
            return [json.dumps(i, sort_keys=True, ensure_ascii=False, default=str) for i in items]

        old_rows, new_rows = seen(before), seen(after)
        had, has = set(old_rows), set(new_rows)
        lines += [f"added    {_show(r)}" for r in new_rows if r not in had]
        lines += [f"removed  {_show(r)}" for r in old_rows if r not in has]
        head = f"{len(lines)} rows differ ({len(old_rows)} before, {len(new_rows)} after)"
    more = f"\n[{len(lines) - MAX_CHANGES} more: narrow with `pointer`]" if len(lines) > MAX_CHANGES else ""
    return head + "".join("\n" + line for line in lines[:MAX_CHANGES]) + more


def make_query(ws: RepoView) -> ToolSpec:
    def handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        rel = str(args.get("path") or "").strip()
        pointer = str(args.get("pointer") or "")
        sql = str(args.get("sql") or "").strip()
        at = args.get("at") or args.get("ref")
        try:
            _format(rel)
            doc = parse(rel, _load(ws, rel, at))
            if args.get("changes"):
                base = parse(rel, _load(ws, rel, at if not repogit.is_head(at) else "base"))
                head = parse(rel, _load(ws, rel, None))
                text = changes(rel, pick(base, pointer), pick(head, pointer))
            else:
                node = pick(doc, pointer)
                if sql:
                    columns, rows = rows_of(node)
                    try:
                        names, got, more = run_sql(columns, rows, sql)
                    except Unreadable as e:
                        raise Unreadable(_sql_help(node, columns, str(e))) from None
                    # `SELECT *` over an object's entries would print every entry twice (its fields, then `value`).
                    # Only the `value` `rows_of` made up, and only for a plain star over `t`: a real field of that name stays.
                    if (
                        isinstance(node, dict)
                        and re.match(r"(?is)\s*select\s+\*\s+from\s+t\b(?!.*\b(?:select|join)\b)", sql)
                        and not any(map(_has_value, cast(dict[str, Any], node).values()))
                        and len(names) > 2
                        and names[0] == "key"
                        and "value" in names
                    ):
                        drop = names.index("value")
                        names = names[:drop] + names[drop + 1 :]
                        got = [r[:drop] + r[drop + 1 :] for r in got]
                    text = f"{len(got)} row{'' if len(got) == 1 else 's'}" + (
                        " (more: add LIMIT/OFFSET)" if more else ""
                    )
                    text += "\n" + _table(names, got)
                else:
                    text = summary(node)
        except Unreadable as e:
            return err(str(e))
        except RecursionError:
            return err(f"{rel} is nested too deeply to query.")
        cut = len(text) > MAX_RESULT_CHARS
        if cut:
            text = text[:MAX_RESULT_CHARS] + "\n[cut: select fewer columns or rows]"
        return ToolResult(text=text, truncated=cut)

    return ToolSpec(
        name="Query",
        description=(
            "Ask a data file a question instead of reading it: JSON, JSON Lines, CSV, TSV, TOML and lock files (uv, poetry, Cargo, "
            "package-lock). With only `path`: its shape, columns and sample rows. `pointer` picks a node first (`packages`, `items.*.id`). "
            "`sql` is one SQLite SELECT over that node as table `t` (a list: one row per item, its fields as columns; an object: columns `key` "
            "and `value` per entry, plus the entries' fields when most are objects; nested objects and lists are JSON text, so use "
            "json_extract/json_each on them). `changes: true` lists what differs from the PR's base (for a lock file: "
            "packages added, removed and moved). `at` reads another revision."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path from the repository root."},
                "pointer": {"type": "string", "description": "Dot path to the node to query; `*` takes every child."},
                "sql": {"type": "string", "description": "One SELECT over table `t`."},
                "changes": {"type": "boolean", "description": "Compare with the PR's base."},
                "at": {"type": "string", "description": "`head` (default), `base`, or a commit, tag or branch."},
            },
            "required": ["path"],
        },
        handler=handle,
        read_only=True,
    )
