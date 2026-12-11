"""Preflight features of a pull request, computed from what GitHub lists about it before any reviewer starts.

Why a version: the selector learns from these rows, so a row says which definition made it (`VERSION`); changing a
definition means a new version and a recompute, never an edit in place. This first version is Git-only (diff geometry,
languages, file kinds, process); graph, test and history features need a checkout and come later (agent-design
`spec/eval.md`, Suite 3 "Feature inventory"). Counts are raw; shares are over eligible lines so a lockfile does not
read as a large change."""

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, cast

VERSION = "f1"

_LANGUAGES: dict[str, str] = {
    "py": "python", "pyi": "python", "ts": "typescript", "tsx": "typescript", "js": "javascript", "jsx": "javascript",
    "mjs": "javascript", "cjs": "javascript", "java": "java", "kt": "kotlin", "go": "go", "rs": "rust", "c": "c",
    "h": "c", "cc": "cpp", "cpp": "cpp", "hpp": "cpp", "cs": "csharp", "rb": "ruby", "php": "php", "swift": "swift",
    "sh": "shell", "bash": "shell", "sql": "sql", "html": "web", "css": "web", "scss": "web", "vue": "web",
    "svelte": "web", "md": "docs", "rst": "docs", "txt": "docs", "json": "config", "yaml": "config", "yml": "config",
    "toml": "config", "ini": "config", "cfg": "config", "xml": "config", "gradle": "config", "tf": "config",
}  # fmt: skip
_LOCK = re.compile(
    r"(^|/)(package-lock\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|uv\.lock|poetry\.lock|Cargo\.lock|go\.sum|[^/]*\.lock)$"
)
_GENERATED = re.compile(
    r"(\.min\.(js|css)|\.map|\.snap|\.generated\.[a-z]+|_pb2\.py|\.pb\.go|(^|/)dist/|(^|/)vendor/|(^|/)node_modules/)$|(^|/)(dist|vendor|node_modules)/"
)
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec|e2e)/|(^|/)test_[^/]*$|[._-](test|spec)\.[a-z]+$|_test\.(go|py)$")
_DOC = re.compile(r"(^|/)(docs?|documentation)/|\.(md|rst|adoc)$", re.I)
_MIGRATION = re.compile(r"(^|/)(migrations?|alembic)/")
_CI = re.compile(r"(^|/)(\.github/|\.gitlab-ci|Dockerfile|docker-compose|Jenkinsfile|\.circleci/)")
_DEPS = re.compile(
    r"(^|/)(package\.json|pyproject\.toml|requirements[^/]*\.txt|Cargo\.toml|go\.mod|pom\.xml|build\.gradle(\.kts)?)$"
)


def as_dict(x: object) -> dict[str, Any]:
    """`x` when it is a JSON object, else an empty one: GitHub answers null for what is absent."""
    return cast(dict[str, Any], x) if isinstance(x, dict) else {}


def as_list(x: object) -> list[Any]:
    return cast(list[Any], x) if isinstance(x, list) else []


@dataclass(frozen=True)
class FileChange:
    path: str
    additions: int
    deletions: int
    change: str = "MODIFIED"  # GitHub's PatchStatus: ADDED, DELETED, MODIFIED, RENAMED, COPIED, CHANGED


def language(path: str) -> str:
    base = path.rsplit("/", 1)[-1]
    if base in ("Dockerfile", "Makefile"):
        return "config"
    return _LANGUAGES.get(base.rsplit(".", 1)[-1].lower(), "other") if "." in base else "other"


_ASSET = re.compile(
    r"\.(png|jpe?g|gif|svg|ico|webp|pdf|csv|tsv|txt|lock|log|zip|gz|woff2?|ttf|mp[34]|wav|bin|dat)$|(^|/)(LICENSE|NOTICE|CODEOWNERS)$",
    re.I,
)


def _is_source(path: str) -> bool:
    """Code in a language we know, or in one we do not (an unknown extension that is not an asset or data file)."""
    return not TEST_PATH.search(path) and language(path) not in ("docs", "config") and not _ASSET.search(path)


def is_code(path: str) -> bool:
    """Hand-written code: not a test, document, config, asset, lockfile or generated file."""
    return _is_source(path) and not _DOC.search(path) and not _LOCK.search(path) and not _GENERATED.search(path)


def _entropy(counts: Counter[str]) -> float:
    total = sum(counts.values())
    return round(-sum(c / total * math.log2(c / total) for c in counts.values() if c > 0), 3) if total else 0.0


def pr_features(
    files: list[FileChange],
    *,
    title: str,
    body_chars: int,
    draft: bool,
    commits: int,
    labels: list[str],
    changed_files: int | None = None,
) -> dict[str, Any]:
    """The `f1` feature record. `changed_files` is GitHub's own count when the file list was cut short (`files_listed`
    then says how many the other numbers rest on)."""
    eligible = [f for f in files if not _LOCK.search(f.path) and not _GENERATED.search(f.path)]
    lines = sum(f.additions + f.deletions for f in eligible)
    by_lang: Counter[str] = Counter()
    for f in eligible:
        by_lang[language(f.path)] += f.additions + f.deletions
    code_lang = Counter({k: v for k, v in by_lang.items() if k not in ("docs", "config", "other")})
    dirs: Counter[str] = Counter()
    for f in eligible:
        dirs[f.path.split("/", 1)[0] if "/" in f.path else "."] += f.additions + f.deletions

    def share(pred: Any) -> float:
        n = sum(f.additions + f.deletions for f in eligible if pred(f.path))
        return round(n / lines, 3) if lines else 0.0

    def count(pred: Any) -> int:
        return sum(1 for f in files if pred(f.path))

    largest = max((f.additions + f.deletions for f in eligible), default=0)
    return {
        "version": VERSION,
        "added": sum(f.additions for f in eligible),
        "deleted": sum(f.deletions for f in eligible),
        "lines": lines,
        "files_listed": len(files),
        "files": changed_files if changed_files is not None else len(files),
        "eligible_files": len(eligible),
        "largest_file_share": round(largest / lines, 3) if lines else 0.0,
        "dirs": len(dirs),
        "top_dir_share": round(max(dirs.values()) / lines, 3) if lines and dirs else 0.0,
        "languages": len(code_lang),
        "language_entropy": _entropy(code_lang),
        "dominant_language": code_lang.most_common(1)[0][0] if code_lang else "",
        "lock_or_generated_files": len(files) - len(eligible),
        "test_share": share(TEST_PATH.search),
        "doc_share": share(_DOC.search),
        "migration_files": count(_MIGRATION.search),
        "ci_files": count(_CI.search),
        "dependency_files": count(_DEPS.search),
        "added_files": sum(1 for f in files if f.change == "ADDED"),
        "deleted_files": sum(1 for f in files if f.change == "DELETED"),
        "renamed_files": sum(1 for f in files if f.change in ("RENAMED", "COPIED")),
        "source_without_test": bool(count(_is_source)) and not count(TEST_PATH.search),
        "title_chars": len(title),
        "body_chars": body_chars,
        "draft": draft,
        "commits": commits,
        "labels": len(labels),
    }
