"""Features read from the text of a pull request's patches: what kinds of edit it makes, not only how big it is.

Why so many: nobody knows yet which of these predict that a given review configuration will do well, and the patches are
stored (`rd_files`), so each counter is cheap to add and to drop again. Every counter is a count of added (`+`) or removed
(`-`) lines matching a regular expression, per kind of edit from agent-design Suite 3's inventory (signatures, error
handling, concurrency, persistence, security, tests, rollout surfaces). They are crude by design (a regex on a line, no
parse), language-blind where a pattern is common across languages, and listed in `COUNTERS` so a change is one line.
`rate_*` is the count per 100 changed lines, which is what a selector should compare across pull requests of any size.

`unreliable` marks pull requests whose patches are partly missing (a binary or huge file has none), so a row can be left out
rather than read as "no such edits"."""

import re
import statistics
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from strataagent.reviewdata.features import TEST_PATH

# (name, regex, which side): "+" added lines, "-" removed lines, "+-" counted in both under the same name.
COUNTERS: list[tuple[str, str, str]] = [
    ("todo_added", r"\b(TODO|FIXME|HACK|XXX)\b", "+"),
    (
        "debug_print_added",
        r"\b(console\.(log|debug)|print\(|println!?\(|dbg!\(|debugger\b|pdb\.set_trace|breakpoint\(\))",
        "+",
    ),
    (
        "import_added",
        r"^\s*(import\s|from\s+\S+\s+import\s|(const|let|var)\s+\S+\s*=\s*require\(|#include\b|using\s+\S+;|use\s+\S+::)",
        "+",
    ),
    (
        "import_removed",
        r"^\s*(import\s|from\s+\S+\s+import\s|(const|let|var)\s+\S+\s*=\s*require\(|#include\b|using\s+\S+;|use\s+\S+::)",
        "-",
    ),
    (
        "def_added",
        r"^\s*(async\s+)?(def|fn|func|function|public\s+\S+\s+\w+\s*\(|private\s+\S+\s+\w+\s*\(|protected\s+\S+\s+\w+\s*\()",
        "+",
    ),
    (
        "def_removed",
        r"^\s*(async\s+)?(def|fn|func|function|public\s+\S+\s+\w+\s*\(|private\s+\S+\s+\w+\s*\(|protected\s+\S+\s+\w+\s*\()",
        "-",
    ),
    ("class_added", r"^\s*(export\s+)?(abstract\s+)?(class|struct|enum|interface|trait|impl|type)\s+\w+", "+"),
    ("class_removed", r"^\s*(export\s+)?(abstract\s+)?(class|struct|enum|interface|trait|impl|type)\s+\w+", "-"),
    ("decorator_added", r"^\s*(@\w+|#\[\w+)", "+"),
    ("test_def_added", r"^\s*(def\s+test_|(it|test|describe)\s*\(|@Test\b|func\s+Test\w+|#\[test\]|fn\s+test_)", "+"),
    ("test_def_removed", r"^\s*(def\s+test_|(it|test|describe)\s*\(|@Test\b|func\s+Test\w+|#\[test\]|fn\s+test_)", "-"),
    ("assert_added", r"\b(assert\w*|expect\(|should\.|require\.\w+\()", "+"),
    ("assert_removed", r"\b(assert\w*|expect\(|should\.|require\.\w+\()", "-"),
    (
        "test_skip_added",
        r"(@pytest\.mark\.(skip|xfail)|\bskipif?\b|\.skip\(|xit\(|xdescribe\(|@Ignore|t\.Skip\(|#\[ignore\])",
        "+",
    ),
    (
        "error_handling_added",
        r"\b(try|except|catch|finally|raise|throw|throws|rescue|panic!?|Result<|Err\(|\.unwrap\(\)|\.expect\()",
        "+",
    ),
    (
        "error_handling_removed",
        r"\b(try|except|catch|finally|raise|throw|throws|rescue|panic!?|Result<|Err\(|\.unwrap\(\)|\.expect\()",
        "-",
    ),
    (
        "swallowed_error",
        r"(except\s*(Exception)?\s*:\s*(pass|\.\.\.)?\s*$|catch\s*(\([^)]*\))?\s*\{\s*\}|\|\|\s*true\b|2>/dev/null)",
        "+",
    ),
    (
        "null_check_added",
        r"(\bis (not )?None\b|[!=]==?\s*(null|undefined|nil)\b|\?\?|\?\.|\bOptional\b|\bnil\b\s*\{)",
        "+",
    ),
    ("async_added", r"\b(async|await|Promise|asyncio|goroutine|go\s+func|tokio|Future|CompletableFuture|yield)\b", "+"),
    (
        "concurrency_added",
        r"\b(lock|Lock|mutex|Mutex|RwLock|Semaphore|atomic|Atomic|synchronized|thread|Thread|threading|multiprocessing|ThreadPool|channel|chan\b|volatile|race)\b",
        "+",
    ),
    ("retry_timeout_added", r"\b(retry|retries|backoff|timeout|deadline|sleep|rate.?limit|circuit)\w*", "+"),
    ("cache_added", r"\b(cache|memoize|lru_cache|ttl|invalidate)\w*", "+"),
    (
        "serialization_added",
        r"\b(json|yaml|toml|pickle|marshal|serialize|deserialize|protobuf|msgpack|schema|dumps|loads)\b",
        "+",
    ),
    (
        "sql_added",
        r"\b(SELECT|INSERT|UPDATE|DELETE|ALTER\s+TABLE|CREATE\s+(TABLE|INDEX)|DROP\s+(TABLE|COLUMN|INDEX)|JOIN|GROUP\s+BY)\b",
        "+",
    ),
    (
        "migration_destructive",
        r"\b(DROP\s+(TABLE|COLUMN)|drop_(table|column)|remove_column|RENAME\s+(TO|COLUMN)|TRUNCATE)\b",
        "+",
    ),
    (
        "network_added",
        r"\b(https?://|fetch\(|requests\.|httpx|urllib|axios|http\.(Get|Post|Client)|HttpClient|socket|websocket|grpc)\b",
        "+",
    ),
    (
        "filesystem_added",
        r"\b(open\(|os\.path|pathlib|fs\.\w+|readFile|writeFile|File\(|os\.(remove|rename|makedirs)|shutil|unlink|rmtree|tempfile)\b",
        "+",
    ),
    (
        "process_exec_added",
        r"\b(subprocess|os\.system|child_process|exec\(|spawn\(|Runtime\.getRuntime|Command::new|eval\(|shell=True)\b",
        "+",
    ),
    (
        "secret_words_added",
        r"(?i)\b(password|passwd|secret|api[_-]?key|token|credential|private[_-]?key|bearer)\b",
        "+",
    ),
    (
        "auth_words_added",
        r"(?i)\b(auth\w*|permission\w*|role\w*|acl|csrf|cors|oauth|jwt|session|login|principal|allow(ed)?_?list)\b",
        "+",
    ),
    (
        "crypto_words_added",
        r"(?i)\b(hash\w*|encrypt\w*|decrypt\w*|hmac|sha\d+|md5|bcrypt|salt|nonce|random|uuid)\b",
        "+",
    ),
    (
        "logging_added",
        r"\b(log(ger)?\.(debug|info|warn\w*|error|exception)|logging\.|console\.(warn|error)|slog\.|tracing::)",
        "+",
    ),
    ("config_env_added", r"(os\.environ|os\.getenv|process\.env|getenv\(|std::env|ENV\[|System\.getenv|\.env\b)", "+"),
    ("feature_flag_added", r"(?i)\b(feature[_-]?flag|toggle|flag\w*|experiment|rollout)\b", "+"),
    (
        "time_random_added",
        r"\b(datetime|time\.time|Date\.now|new Date|Instant|SystemTime|timezone|utcnow|random\.|Math\.random|rand::)\b",
        "+",
    ),
    (
        "type_annotation_added",
        r"(->\s*\w|:\s*(str|int|float|bool|list|dict|Optional|Any)\b|\bas\s+(any|unknown)\b)",
        "+",
    ),
    (
        "type_escape_added",
        r"(#\s*type:\s*ignore|@ts-ignore|@ts-expect-error|\bas any\b|eslint-disable|noqa|nolint|pyright:\s*ignore|unsafe\b|#\[allow|@SuppressWarnings)",
        "+",
    ),
    ("deprecated_added", r"(?i)\b(deprecat\w+|legacy|obsolete)\b", "+"),
    ("global_state_added", r"^\s*(global\s+\w+|static\s+mut\b|var\s+\w+\s*=\s*\{\}|let\s+mut\s+static)", "+"),
    ("magic_number_added", r"(?<![\w.\"'])(?!0\b|1\b|2\b|10\b|100\b)\d{2,}(\.\d+)?(?![\w\"'])", "+"),
    ("long_line_added", r"^.{121,}$", "+"),
    ("comment_line_added", r"^\s*(#|//|/\*|\*|--|\"\"\"|''')", "+"),
    ("comment_line_removed", r"^\s*(#|//|/\*|\*|--|\"\"\"|''')", "-"),
    ("blank_line_added", r"^\s*$", "+"),
    ("regex_added", r"(re\.(compile|match|search|sub)|new RegExp|Regex::new|Pattern\.compile|/\^.*\$/)", "+"),
    (
        "env_conditional_added",
        r"(?i)\b(if\s+.*(windows|linux|darwin|macos|platform)|process\.platform|sys\.platform|cfg\(target_os)",
        "+",
    ),
    ("version_words_added", r"(?i)\b(version|semver|compat\w*|backward\w*|breaking|since|supported)\b", "+"),
    ("boolean_logic_added", r"(\s(and|or|not)\s|&&|\|\||\bunless\b)", "+"),
    ("loop_added", r"^\s*(for|while|loop)\b|\.(forEach|map|filter|reduce)\(", "+"),
    ("recursion_hint_added", r"(?i)\brecurs\w+", "+"),
    ("return_none_added", r"\breturn\s+(None|null|nil|undefined|false|\[\]|\{\})\s*;?\s*$", "+"),
]
# Counted only in test files: elsewhere an `assert` is a runtime check, not a test (`prod_assert_*` keeps those apart).
_TEST_ONLY = {"test_def_added", "test_def_removed", "assert_added", "assert_removed", "test_skip_added"}
_COMPILED = [(n, re.compile(r, re.M if r.startswith("(?") else 0), side) for n, r, side in COUNTERS]

_CONFIG = re.compile(
    r"\.(ya?ml|toml|ini|cfg|json|xml|properties|env)$|(^|/)(Dockerfile|Makefile|\.gitignore)$|\.github/"
)
_SCHEMA = re.compile(r"(openapi|swagger|\.proto|\.graphql|\.gql|schema\.\w+|\.avsc|\.xsd|\.thrift)", re.I)
_ENTRY = re.compile(
    r"(^|/)(__init__\.py|index\.(ts|js|tsx|jsx)|mod\.rs|lib\.rs|main\.(py|go|rs|ts|js|java)|app\.(py|ts|js)|__main__\.py)$"
)
_SQLFILE = re.compile(r"\.(sql|prisma)$|(^|/)migrations?/", re.I)
_TEMPLATE = re.compile(r"\.(html|jinja2?|j2|hbs|ejs|erb|vue|svelte|tsx|jsx)$")
_BUILD = re.compile(
    r"(^|/)(Makefile|CMakeLists\.txt|build\.gradle(\.kts)?|pom\.xml|setup\.(py|cfg)|pyproject\.toml|package\.json|Cargo\.toml|go\.mod|tsconfig[^/]*\.json|vite\.config\.\w+|webpack\.config\.\w+)$"
)
_DOCKER = re.compile(r"(^|/)(Dockerfile[^/]*|docker-compose[^/]*\.ya?ml|\.dockerignore)$")
_DEPFILE = re.compile(
    r"(^|/)(package\.json|pyproject\.toml|requirements[^/]*\.txt|Cargo\.toml|go\.mod|pom\.xml|Gemfile|composer\.json)$"
)


@dataclass(frozen=True)
class PatchFile:
    path: str
    status: str
    additions: int
    deletions: int
    patch: str
    patch_missing: bool = False
    previous_path: str = ""


def _lines(patch: str) -> tuple[list[str], list[str], list[int]]:
    """Added lines, removed lines (without their marker) and the size of each hunk. GitHub's `patch` has no `---`/`+++` file
    header (it starts at the first `@@`), so a removed line that begins `--` (an SQL comment) is a line, not a header."""
    added: list[str] = []
    removed: list[str] = []
    hunks: list[int] = []
    for ln in patch.split("\n"):
        if ln.startswith("@@"):
            hunks.append(0)
        elif ln.startswith("+"):
            added.append(ln[1:])
            if hunks:
                hunks[-1] += 1
        elif ln.startswith("-"):
            removed.append(ln[1:])
            if hunks:
                hunks[-1] += 1
    return added, removed, hunks


def _signature_changes(added: Iterable[str], removed: Iterable[str]) -> int:
    """Functions whose definition line was removed and re-added with the same name but a different line: a signature edit."""
    name = re.compile(r"^\s*(?:async\s+)?(?:def|fn|func|function)\s+(\w+)")
    old = {m.group(1): ln.strip() for ln in removed if (m := name.match(ln))}
    return sum(1 for ln in added if (m := name.match(ln)) and m.group(1) in old and old[m.group(1)] != ln.strip())


def patch_features(files: list[PatchFile], expected_files: int | None = None) -> dict[str, Any]:
    """The `patch` feature group of a pull request. `expected_files` is the pull request's own file count: when more files
    changed than were fetched (GitHub lists at most 3000, we read 300) the row is `unreliable` and says how many are missing."""
    counts = dict.fromkeys((n for n, _, _ in COUNTERS), 0)
    counts["prod_assert_added"] = counts["prod_assert_removed"] = 0
    all_added: list[str] = []
    all_removed: list[str] = []
    hunks: list[int] = []
    per_file_hunks: list[int] = []
    kinds = {"config": 0, "schema": 0, "entry": 0, "sql": 0, "template": 0, "build": 0, "docker": 0, "dep": 0}
    missing = 0
    for f in files:
        if f.patch_missing:
            missing += 1
            continue
        if not f.patch:  # a pure rename or a mode change: nothing was edited
            continue
        a, r, h = _lines(f.patch)
        all_added += a
        all_removed += r
        hunks += h
        per_file_hunks.append(len(h))
        for key, rx in (
            ("config", _CONFIG),
            ("schema", _SCHEMA),
            ("entry", _ENTRY),
            ("sql", _SQLFILE),
            ("template", _TEMPLATE),
            ("build", _BUILD),
            ("docker", _DOCKER),
            ("dep", _DEPFILE),
        ):
            if rx.search(f.path):
                kinds[key] += 1
        in_test = bool(TEST_PATH.search(f.path))
        for n, rx, side in _COMPILED:
            if n in _TEST_ONLY and not in_test:
                n = f"prod_{n}" if n.startswith("assert_") else None  # type: ignore[assignment]
                if n is None:
                    continue
            lines = a if side == "+" else r
            counts[n] += sum(1 for ln in lines if rx.search(ln))
    changed = len(all_added) + len(all_removed)
    out: dict[str, Any] = {f"n_{k}": v for k, v in counts.items()}
    out.update(
        {
            "patch_files": len(files) - missing,
            "patch_files_missing": missing + max(0, (expected_files or 0) - len(files)),
            "unreliable": missing > 0 or (expected_files or 0) > len(files),
            "patch_lines_added": len(all_added),
            "patch_lines_removed": len(all_removed),
            "hunks": len(hunks),
            "hunk_max": max(hunks, default=0),
            "hunk_median": statistics.median(hunks) if hunks else 0,
            "hunk_stdev": round(statistics.pstdev(hunks), 2) if len(hunks) > 1 else 0.0,
            "hunks_per_file_max": max(per_file_hunks, default=0),
            "net_lines": len(all_added) - len(all_removed),
            "delete_ratio": round(len(all_removed) / changed, 3) if changed else 0.0,
            "signature_changes": _signature_changes(all_added, all_removed),
            "test_assert_balance": counts["assert_added"] - counts["assert_removed"],
            "tests_weakened": counts["assert_removed"] > counts["assert_added"]
            or counts["test_def_removed"] > 0
            or counts["test_skip_added"] > 0,
            **{f"files_{k}": v for k, v in kinds.items()},
        }
    )
    per = 100.0 / changed if changed else 0.0
    for n in counts:
        out[f"rate_{n}"] = round(counts[n] * per, 3)
    return out
