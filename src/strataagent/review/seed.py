"""Seed a review with the unchanged files that mention distinctive names of the diff (agent-design
`data/hypotheses/HYP-REVIEW-RARE-NAME-CONTEXT.yaml`; the ranking follows the public OhMyBug client described in `SRC-OHMYBUG-CALLER-SELECTION`).

A reviewer that is shown the changed code and then asked "does this break a caller?" has to go and find the callers. This puts the most
likely ones in the first message. Three rankings of the same candidate files, so the cutoff and the weighting are measured apart:
- `count`: files with the most matching names first (the control);
- `idf8`: names found in more than eight candidate files are ignored, and each remaining match weighs 1 / (files that have the name);
- `idf`: the same weighting with no cutoff.
Candidates, windows, tie-break (path) and the character cap are the same in all three."""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Literal

from strata_python.gitrepo import Checkout, CheckoutError

from strataagent.review.diff import ReviewDiff

Mode = Literal["count", "idf8", "idf"]
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{3,}")
CUTOFF = 8
MAX_NAMES = 120
MAX_FILES = 8
WINDOW = 6
PER_NAME_HITS = 2
MAX_CHARS = 14_000
MAX_FILE_CHARS = 2_200
_STOP = frozenset(
    "self this none null true false return import from class def function const let var public private protected static async await "
    "export default else elif while for if try except catch finally throw raise yield with new delete typeof void int str string bool "
    "float double long char byte list dict set map array object type types interface enum struct trait impl func fn pub mod use using "
    "namespace package extends implements super lambda assert print println log error errors test tests args kwargs data value values "
    "name names path file files text line lines item items key keys result results index count size length init main".split()
)
_DEF = re.compile(
    r"\b(?:def|class|function|func|fn|interface|struct|enum|trait|type|const|let|var|record)\s+([A-Za-z_][A-Za-z0-9_]{3,})"
)
_SKIP_SUFFIX = (
    ".lock",
    ".min.js",
    ".map",
    ".svg",
    ".png",
    ".jpg",
    ".gif",
    ".snap",
    ".sum",
    ".woff",
    ".woff2",
    ".pdf",
    ".ico",
)


@dataclass
class Seed:
    """What the seeding chose, kept on the run so a miss can be traced to the ranking or to the cutoff."""

    text: str = ""
    names: int = 0
    candidates: int = 0
    cut_names: list[str] = field(default_factory=lambda: [])
    files: list[str] = field(default_factory=lambda: [])

    def info(self) -> dict[str, object]:
        return {
            "names": self.names,
            "candidates": self.candidates,
            "cut_names": self.cut_names[:30],
            "files": self.files,
        }


def diff_names(diff: ReviewDiff) -> list[str]:
    """Names on the diff's changed lines, definitions and names on removed lines first (a contract that changed), most specific first."""
    defined: dict[str, int] = defaultdict(int)
    removed: dict[str, int] = defaultdict(int)
    other: dict[str, int] = defaultdict(int)
    for f in diff.files:
        if f.hunks is None:
            continue
        for line in f.hunks.split("\n"):
            if not line or line[0] not in "+-" or line.startswith(("+++", "---")):
                continue
            for m in _DEF.finditer(line):
                defined[m.group(1)] += 2
            for n in IDENT.findall(line):
                if n.lower() in _STOP or n.isdigit():
                    continue
                (removed if line[0] == "-" else other)[n] += 1
    order: dict[str, tuple[int, int, int]] = {}
    for n in {*defined, *removed, *other}:
        order[n] = (0 if n in defined else 1 if n in removed else 2, -len(n), -(defined[n] + removed[n] + other[n]))
    return sorted(order, key=lambda n: (order[n], n))[:MAX_NAMES]


def _files_with(co: Checkout, name: str, skip: set[str]) -> list[str]:
    try:
        out = co.git(
            "grep", "-l", "-I", "-w", "-F", "--no-color", "-e", name, check=False, timeout=30, max_bytes=2_000_000
        )
    except CheckoutError:
        return []
    return [p for p in out.split("\n") if p and p not in skip and not p.endswith(_SKIP_SUFFIX)]


def rank_files(per_name: dict[str, list[str]], mode: Mode) -> tuple[list[tuple[str, float, list[str]]], list[str]]:
    """Candidate files best first with their score and the names that matched, and the names the cutoff dropped."""
    score: dict[str, float] = defaultdict(float)
    matched: dict[str, list[str]] = defaultdict(list)
    cut: list[str] = []
    for name, files in per_name.items():
        if not files:
            continue
        if mode == "idf8" and len(files) > CUTOFF:
            cut.append(name)
            continue
        weight = 1.0 if mode == "count" else 1.0 / len(files)
        for f in files:
            score[f] += weight
            matched[f].append(name)
    ranked = sorted(score, key=lambda f: (-round(score[f], 9), f))
    return [(f, score[f], matched[f]) for f in ranked], cut


def build_seed(co: Checkout, diff: ReviewDiff, mode: Mode) -> Seed:
    """The related-files block for the first message, built without any model call."""
    changed = {f.path for f in diff.files} | {f.old_path for f in diff.files if f.old_path}
    names = diff_names(diff)
    per_name = {n: _files_with(co, n, changed) for n in names}
    ranked, cut = rank_files(per_name, mode)
    seed = Seed(names=len(names), candidates=len({f for fs in per_name.values() for f in fs}), cut_names=cut)
    blocks: list[str] = []
    used = 0
    for path, _score, hit_names in ranked[:MAX_FILES]:
        excerpt = _excerpt(co, path, hit_names)
        if not excerpt:
            continue
        block = f"{path} (mentions: {', '.join(hit_names[:6])})\n{excerpt}"
        if used + len(block) > MAX_CHARS:
            break
        used += len(block)
        blocks.append(block)
        seed.files.append(path)
    if blocks:
        seed.text = (
            "<related_unchanged_files>\n"
            "Unchanged files that mention names this diff adds or changes, chosen by a text match (they may be unrelated; Grep and "
            "ReadFile find more). Check whether the change breaks how they use those names.\n\n"
            + "\n\n".join(blocks)
            + "\n</related_unchanged_files>"
        )
    return seed


def _excerpt(co: Checkout, path: str, hit_names: list[str]) -> str:
    try:
        raw = co.git("show", f"{co.head_sha}:{path}", check=False, timeout=30, max_bytes=400_000)
    except CheckoutError:
        return ""
    lines = raw.split("\n")
    wanted: dict[int, None] = {}
    for n in hit_names[:6]:
        pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(n)}(?![A-Za-z0-9_])")
        hits = [i for i, row in enumerate(lines) if pat.search(row)][:PER_NAME_HITS]
        for i in hits:
            for j in range(max(0, i - WINDOW // 2), min(len(lines), i + WINDOW // 2 + 1)):
                wanted[j] = None
    out: list[str] = []
    prev = -2
    for j in sorted(wanted):
        if j != prev + 1 and out:
            out.append("   ...")
        text = lines[j] if len(lines[j]) <= 200 else lines[j][:200] + " [+]"
        out.append(f"{j + 1:>6}  {text}")
        prev = j
        if sum(len(x) for x in out) > MAX_FILE_CHARS:
            out.append("   [cut]")
            break
    return "\n".join(out)


def test_stem(path: str) -> str:  # pragma: no cover - helper for tools that pair tests with sources
    return PurePosixPath(path).stem
