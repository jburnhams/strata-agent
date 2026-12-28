"""Revisions, history and the search options of the repository tools (repotools.py, repogit.py)."""

from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent import repogit, repotools, saferegex
from strataagent.review import batching
from strataagent.tools import ToolContext, ToolResult, ToolSpec
from tests.utils.gitfixtures import Remote, make_remote


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return make_remote(tmp_path)


@pytest.fixture
def view(remote: Remote, tmp_path: Path) -> repotools.RepoView:
    return repotools.RepoView(co=checkout(remote.url, remote.head, remote.main_tip, tmp_path / "work"))


def call(spec: ToolSpec, db_session: Session, **args: object) -> ToolResult:
    return spec.handler(ToolContext(session=db_session, run_id=1), dict(args))


# --- ReadFile: another revision, a window as one value, only the matching lines ---


def test_read_file_at_base_shows_the_file_before_the_pr(view: repotools.RepoView, db_session: Session) -> None:
    read = repotools.make_read_file(view)
    now = call(read, db_session, path="src/app.py").text
    before = call(read, db_session, path="src/app.py", at="base").text
    assert "def average" in now
    assert "def average" not in before
    assert f"@ {view.co.base_sha[:8]}" in before
    assert call(read, db_session, path="src/app.py", at="before").text == before  # any word for it
    assert call(read, db_session, path="src/app.py", at="head").text == now


def test_read_file_at_base_finds_a_file_the_pr_moved_away(view: repotools.RepoView, db_session: Session) -> None:
    read = repotools.make_read_file(view)
    assert call(read, db_session, path="docs/old.md").is_error  # renamed by the PR
    old = call(read, db_session, path="docs/old.md", at="base")
    assert not old.is_error
    assert "Some words about the app." in old.text
    renamed = call(read, db_session, path="docs/new.md", at="base")  # by its new name: the old file, and it says so
    assert "[docs/new.md was docs/old.md at" in renamed.text
    missing = call(read, db_session, path="tests/test_app.py", at="base")  # added by the PR
    assert missing.is_error
    assert "does not exist at" in missing.text


def test_read_file_at_a_commit_a_tag_or_nonsense(view: repotools.RepoView, db_session: Session, remote: Remote) -> None:
    read = repotools.make_read_file(view)
    by_sha = call(read, db_session, path="src/app.py", at=view.co.head_sha[:12])
    assert "def average" in by_sha.text
    assert call(read, db_session, path="src/app.py", at=f"{view.co.head_sha}~1").text.count("def average") == 0
    bad = call(read, db_session, path="src/app.py", at="no-such-branch")
    assert bad.is_error
    assert "not a commit" in bad.text
    assert call(read, db_session, path="src/app.py", at="--output=/tmp/x").is_error  # never an option


def test_read_file_takes_a_window_as_one_value_and_only_matching_lines(
    view: repotools.RepoView, db_session: Session
) -> None:
    read = repotools.make_read_file(view)
    for spelled in ("4-5", "4:5", "L4-L5", "4..5", "[4, 5]", "[4-5]", "(4-5)", "lines 4-5", [4, 5]):
        out = call(read, db_session, path="src/app.py", lines=spelled).text
        assert out.splitlines()[0].endswith("lines 4-5 of 13"), spelled
    assert call(read, db_session, path="src/app.py", lines=[4]).text.splitlines()[0].endswith("lines 4-13 of 13")
    assert call(read, db_session, path="src/app.py", lines="4-").text.splitlines()[0].endswith("lines 4-13 of 13")
    for bad in ([1, 2, 3], ["4", "5"], [True, 5], "abc", "[abc]", {"a": 1}):
        out = call(read, db_session, path="src/app.py", lines=bad)
        assert out.is_error, bad  # refused with the caller's own value, not read as the whole file
        assert repr(bad) in out.text or str(bad) in out.text, bad
    only = call(read, db_session, path="src/app.py", match="return", context=0).text
    assert "3 matching lines of 13" in only
    assert "def average" not in only
    assert "     5:     return out" in only
    ctx = call(read, db_session, path="src/app.py", match="items\\[0\\]", context=1).text
    assert "     9:     return items[0]" in ctx
    assert "     8- def first(items):" in ctx
    assert "no line matches" in call(read, db_session, path="src/app.py", match="zzz").text
    assert call(read, db_session, path="src/app.py", match="(").is_error  # a bad pattern is a message
    within = call(read, db_session, path="src/app.py", match="return", lines="1-6").text
    assert "1 matching line of 6" in within


def test_reads_can_ask_for_the_same_file_at_two_revisions(view: repotools.RepoView, db_session: Session) -> None:
    spec = {t.name: t for t in batching.batch_tools([repotools.make_read_file(view)])}["ReadFile"]
    out = call(
        spec,
        db_session,
        reads=[{"path": "src/app.py", "lines": "1-3"}, {"path": "src/app.py", "lines": "1-3", "at": "base"}],
    ).text
    assert "=== src/app.py 1-3\n" in out
    assert "=== src/app.py 1-3 @base" in out
    assert out.count("lines 1-3 of") == 2


# --- Grep ---


def test_grep_at_base_searches_the_code_before_the_pr(view: repotools.RepoView, db_session: Session) -> None:
    grep = repotools.make_grep(view)
    assert "src/app.py:" in call(grep, db_session, pattern="def average", fixed=True).text
    none = call(grep, db_session, pattern="def average", fixed=True, at="base")
    assert none.text.startswith("No matches")
    assert "src/app.py:2:def total" not in call(grep, db_session, pattern="def total", at="base").text.replace(
        "src/app.py:1:", ""
    )
    assert call(grep, db_session, pattern="def total", at="base").text.startswith(
        "src/app.py:1:def total"
    )  # no sha in front


def test_grep_globs_and_output_modes(view: repotools.RepoView, db_session: Session) -> None:
    grep = repotools.make_grep(view)
    files = call(grep, db_session, pattern="def ", output="files").text.splitlines()
    assert files == ["src/app.py", "tests/test_app.py"]
    assert (
        call(grep, db_session, pattern="def ", output="files_with_matches", glob=["*.py", "!tests/**"]).text
        == "src/app.py"
    )
    assert call(grep, db_session, pattern="def ", output="count", glob="src/**/*.py").text == "src/app.py:3"
    assert call(grep, db_session, pattern="def ", exclude="tests/**", output="files").text == "src/app.py"
    assert call(grep, db_session, pattern="def ", glob="*.md").text.startswith("No matches")
    assert call(grep, db_session, pattern="x", glob="../etc").is_error


def test_grep_flags_the_way_ripgrep_has_them(view: repotools.RepoView, db_session: Session) -> None:
    grep = repotools.make_grep(view)
    assert call(grep, db_session, pattern="DEF TOTAL").text.startswith("No matches")
    assert "src/app.py:1:def total" in call(grep, db_session, pattern="DEF TOTAL", ignore_case=True).text
    assert "src/app.py:1:def total" in call(grep, db_session, pattern="(?i)DEF TOTAL").text  # inline flag
    assert call(grep, db_session, pattern="tot", word=True).text.startswith("No matches")
    assert call(grep, db_session, pattern="total", word=True, glob="src/*.py").text.count("\n") >= 1
    only = call(grep, db_session, pattern="def \\w+", only_matching=True, glob="src/*.py").text
    assert only.splitlines()[0] == "src/app.py:1:def total"
    around = call(grep, db_session, pattern="def first", before=1, after=0).text
    assert "src/app.py-7-" in around
    assert "src/app.py-8-" not in around
    digits = call(grep, db_session, pattern="pkg\\d+ = 2", output="count").text
    assert digits == "uv.lock:100"
    assert call(grep, db_session, pattern="[", fixed=False).is_error  # a bad pattern says so, not "no matches"


def test_grep_multiline_spans_line_breaks(view: repotools.RepoView, db_session: Session) -> None:
    grep = repotools.make_grep(view)
    out = call(grep, db_session, pattern="for item in items:\\n\\s+out \\+=", multiline=True, glob="*.py").text
    assert out.splitlines()[0] == "src/app.py:3:    for item in items:"
    assert out.splitlines()[1].startswith("src/app.py:4:")
    assert (
        call(grep, db_session, pattern="for item in items:\\n\\s+out", multiline=True, output="files").text
        == "src/app.py"
    )
    base = call(grep, db_session, pattern="return out\\n\\n\\ndef first", multiline=True, at="base").text
    assert base.startswith("src/app.py:5:")
    assert call(grep, db_session, pattern="nothing\\nhere", multiline=True).text.startswith("No matches")


# --- ListFiles at a revision ---


def test_list_files_at_base(view: repotools.RepoView, db_session: Session) -> None:
    ls = repotools.make_list_files(view)
    assert "old.md" in call(ls, db_session, path="docs", at="base").text
    assert "new.md" not in call(ls, db_session, path="docs", at="base").text
    assert "docs/old.md" in call(ls, db_session, pattern="**/*.md", at="base").text
    assert call(ls, db_session, path="docs", at="head").text.count("new.md") == 1


# --- History ---


def test_history_lists_commits_for_the_repository_and_for_a_path(view: repotools.RepoView, db_session: Session) -> None:
    hist = repogit.make_history(view)
    everything = call(hist, db_session).text
    assert everything.splitlines()[0].startswith("history from")
    assert everything.splitlines()[1].endswith("t: pr")
    assert everything.splitlines()[2].endswith("t: base")
    assert "t: pr" in call(hist, db_session, path="src/app.py").text
    assert "t: base" in call(hist, db_session, path="src/app.py").text
    renamed = call(hist, db_session, path="docs/new.md").text
    assert "t: pr" in renamed
    assert "t: base" in renamed  # followed through the rename
    assert "No commits" in call(hist, db_session, path="nothing/here.py").text


def test_history_scope_search_and_pickaxe(view: repotools.RepoView, db_session: Session) -> None:
    hist = repogit.make_history(view)
    mine = call(hist, db_session, scope="pr").text
    assert "commits of this PR" in mine
    assert mine.count("t: ") == 1
    assert "t: pr" in mine
    before = call(hist, db_session, scope="before").text
    assert before.count("t: ") == 1
    assert "t: base" in before
    assert call(hist, db_session, search="PR").text.count("t: ") == 1  # message, any case
    assert "adding or removing 'average'" in call(hist, db_session, code="average").text
    assert call(hist, db_session, code="average").text.count("t: ") == 1
    assert call(hist, db_session, code="def (total|first)", regex=True).text.count("t: ") == 1  # lines changed matching
    assert call(hist, db_session, limit=1).text.count("t: ") == 1
    assert "showing the newest 1" in call(hist, db_session, limit=1).text
    assert call(hist, db_session, at="base").text.count("t: ") == 1  # from the base


def test_history_shows_one_commit_and_blames_lines(view: repotools.RepoView, db_session: Session) -> None:
    hist = repogit.make_history(view)
    shown = call(hist, db_session, sha=view.co.head_sha).text
    assert shown.startswith(f"commit {view.co.head_sha}")
    assert "+def average(items):" in shown
    only = call(hist, db_session, sha="head", path="src/app.py").text
    assert "docs/new.md" not in only
    assert "+def average(items):" in only
    assert "No change to" in call(hist, db_session, sha="head", path="README.md").text
    blame = call(hist, db_session, path="src/app.py", lines="1-4").text
    assert blame.startswith("blame src/app.py @")
    for spelled in ("[1, 4]", "(1-4)", "lines 1-4", [1, 4]):  # the window spellings ReadFile takes, one parser for both
        assert call(hist, db_session, path="src/app.py", lines=spelled).text == blame, spelled
    assert "def total(items):" in blame
    assert "out += item.price * item.qty" in blame
    old = call(hist, db_session, path="src/app.py", lines="1-4", at="base").text
    assert "item.qty" not in old
    assert call(hist, db_session, path="src/app.py", lines="500-600").is_error


def test_history_refuses_what_is_not_a_repository_path_or_revision(
    view: repotools.RepoView, db_session: Session
) -> None:
    hist = repogit.make_history(view)
    assert call(hist, db_session, path="../x").is_error
    assert call(hist, db_session, path=".git/config").is_error
    assert call(hist, db_session, sha="--output=x").is_error
    assert call(hist, db_session, at="no-such-ref").is_error


def test_ref_words(view: repotools.RepoView) -> None:
    co = view.co
    assert repogit.resolve_ref(co, None) == (co.head_sha, co.head_sha[:8])
    assert repogit.resolve_ref(co, "Base")[0] == co.base_sha
    assert repogit.resolve_ref(co, "merge-base")[0] == co.base_sha
    assert repogit.resolve_ref(co, co.head_sha[:10])[0] == co.head_sha
    assert isinstance(repogit.resolve_ref(co, "a b"), str)
    assert repogit.to_posix(r"(?i)\d+\s\w")[0] == "[0-9]+[[:space:]][[:alnum:]_]"
    assert repogit.needs_pcre(r"\d+")
    assert not repogit.needs_pcre("a.*b|c")


# --- limits and the edges the first review found ---


def test_a_pattern_that_backtracks_for_ever_is_stopped(
    view: repotools.RepoView, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(saferegex, "TIMEOUT_S", 1.0)
    (view.co.path / "evil.txt").write_text("a" * 40 + "!\n")
    read = repotools.make_read_file(view)
    out = call(read, db_session, path="evil.txt", match="(a+)+$")
    assert out.is_error
    assert "took longer" in out.text
    assert (
        call(read, db_session, path="src/app.py", match="return").text.count("matching") == 1
    )  # an ordinary pattern is not slowed
    assert call(read, db_session, path="src/app.py", match="(?P<").is_error


def test_multiline_honours_fixed_word_only_matching_and_says_what_it_skipped(
    view: repotools.RepoView, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    grep = repotools.make_grep(view)
    assert (
        call(grep, db_session, pattern="items[0]", fixed=True, multiline=True, glob="*.py").text
        == "src/app.py:9:    return items[0]"
    )
    assert call(grep, db_session, pattern="tot", word=True, multiline=True, glob="*.py").text.startswith("No matches")
    only = call(grep, db_session, pattern="return \\w+", only_matching=True, multiline=True, glob="src/*.py").text
    assert only.splitlines()[0] == "src/app.py:5:return out"
    capped = call(grep, db_session, pattern="def", multiline=True, output="count", max_matches=1)
    assert capped.truncated
    assert "more files" in capped.text
    monkeypatch.setattr(repotools, "MAX_MULTILINE_BYTES", 10)
    skipped = call(grep, db_session, pattern="def total", multiline=True, glob="*.py")
    assert skipped.truncated
    assert "files not searched" in skipped.text


def test_list_files_at_base_for_a_missing_folder_keeps_the_nearest_folder_note(
    view: repotools.RepoView, db_session: Session
) -> None:
    out = call(repotools.make_list_files(view), db_session, path="nope", at="base").text
    assert out.startswith("At ")
    assert "nearest folder that exists is ." in out


def test_a_shared_at_or_match_stays_in_force_for_reads_that_do_not_override_it(
    view: repotools.RepoView, db_session: Session
) -> None:
    spec = {t.name: t for t in batching.batch_tools([repotools.make_read_file(view)])}["ReadFile"]
    out = call(
        spec,
        db_session,
        at="base",
        reads=[{"path": "src/app.py", "lines": "1-9"}, {"path": "src/app.py", "at": "head", "lines": "10-13"}],
    ).text
    first, second = out.split("=== ")[1:3]
    assert f"@ {view.co.base_sha[:8]}" in first
    assert f"@ {view.co.head_sha[:8]}" in second
    filtered = call(spec, db_session, match="return", context=0, reads=[{"path": "src/app.py"}]).text
    assert "matching" in filtered


def test_history_message_search_is_literal_and_a_bad_code_pattern_is_an_error(
    view: repotools.RepoView, db_session: Session
) -> None:
    hist = repogit.make_history(view)
    assert "No commits" in call(hist, db_session, search="p.").text  # `.` is a dot, not "any character"
    bad = call(hist, db_session, code="[", regex=True)
    assert bad.is_error
    assert "No commits" in call(hist, db_session, code="zzz-never-there").text


def test_a_name_with_non_ascii_letters_is_found_at_base(view: repotools.RepoView, db_session: Session) -> None:
    from tests.utils.gitfixtures import git

    work = view.co.path
    (work / "café.py").write_text("x = 1\n")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "cafe")
    assert repogit.tree_entry(view.co, "HEAD", "café.py") == ("blob", 6)


def test_match_edges_bad_window_default_cap_and_whole_groups_only(
    view: repotools.RepoView, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = repotools.make_read_file(view)
    bad = call(read, db_session, path="src/app.py", match="return", lines="abc")
    assert bad.is_error
    assert "not a window" in bad.text
    (view.co.path / "big.txt").write_text("x\n" * 600)
    capped = call(read, db_session, path="big.txt", match="x", context=0, lines="1-")
    assert "400 matching lines of 400" in capped.text  # the same window a plain read has
    (view.co.path / "spread.txt").write_text(("hit\n" + "pad\n" * 20) * 30)
    monkeypatch.setattr(repotools, "MAX_RESULT_CHARS", 200)
    cut = call(read, db_session, path="spread.txt", match="hit", context=0)
    assert cut.truncated
    assert "more groups of matches" in cut.text


def test_a_missing_pattern_match_names_the_revision_it_searched(view: repotools.RepoView, db_session: Session) -> None:
    out = call(repotools.make_list_files(view), db_session, pattern="**/*.nope", at="base").text
    assert view.co.base_sha[:8] in out
    assert "exclude" in repotools.make_grep(view).parameters["properties"]


# --- ReadFile: a block between two patterns, and plain text ---


def test_read_file_reads_a_block_from_one_pattern_to_the_next(view: repotools.RepoView, db_session: Session) -> None:
    read = repotools.make_read_file(view)
    block = call(read, db_session, path="src/app.py", **{"from": "^def total", "to": "return out"}).text
    assert block.splitlines()[0].endswith("lines 1-5 of 13")
    assert "     5      return out" in block
    assert "def first" not in block
    assert (
        call(read, db_session, path="src/app.py", **{"from": "def first"})
        .text.splitlines()[0]
        .endswith("lines 8-13 of 13")
    )  # no `to`: the usual window
    nothing = call(read, db_session, path="src/app.py", **{"from": "def nothing"})
    assert nothing.is_error
    assert "no line matches" in nothing.text
    unended = call(read, db_session, path="src/app.py", **{"from": "def first", "to": "zzz"}).text
    assert "no line after line 8 matches `to`" in unended
    assert (
        call(read, db_session, path="src/app.py", **{"from": "DEF AVERAGE", "ignore_case": True})
        .text.splitlines()[0]
        .endswith("lines 12-13 of 13")
    )
    assert call(read, db_session, path="src/app.py", **{"from": "def total", "to": "("}).is_error  # a bad `to`
    bounded = call(read, db_session, path="src/app.py", lines="1-3", **{"from": "def total", "to": "return out"}).text
    assert "no line after line 1 matches `to`" in bounded  # the block stays inside the window asked for
    assert "lines 1-3 of 13" in bounded
    noted = call(read, db_session, path="src/app.py", match="def", **{"from": "def first", "to": "zzz"}).text
    assert "no line after line 8 matches `to`" in noted  # the note is not lost beside `match`
    assert call(read, db_session, path="src/app.py", **{"from": "(", "to": "x"}).is_error  # a bad pattern is a message
    both = call(read, db_session, path="src/app.py", **{"from": "def first", "match": "return", "context": 0}).text
    assert "return items[0]" in both
    assert "return out" not in both  # the match runs inside the block's window


def test_read_file_raw_has_no_line_numbers(view: repotools.RepoView, db_session: Session) -> None:
    read = repotools.make_read_file(view)
    plain = call(read, db_session, path="src/app.py", lines="1-2", raw=True).text.splitlines()
    assert plain[1:3] == ["def total(items):", "    out = 0"]
    assert plain[0].endswith("lines 1-2 of 13")
    assert call(read, db_session, path="src/app.py", lines="1-2").text.splitlines()[1].startswith("     1  def total")
    spec = {t.name: t for t in batching.batch_tools([read])}["ReadFile"]
    out = call(spec, db_session, reads=[{"path": "src/app.py", "lines": "1-1", "raw": True}]).text
    assert "\ndef total(items):" in out


def test_read_file_raw_with_match_has_no_line_numbers(view: repotools.RepoView, db_session: Session) -> None:
    read = repotools.make_read_file(view)
    out = call(read, db_session, path="src/app.py", match="def total", context=0, raw=True).text.splitlines()
    assert out[1] == "def total(items):"


def test_batched_reads_advertise_from_to_raw_and_run_them(view: repotools.RepoView, db_session: Session) -> None:
    spec = {t.name: t for t in batching.batch_tools([repotools.make_read_file(view)])}["ReadFile"]
    item = spec.parameters["properties"]["reads"]["items"]["properties"]
    assert {"from", "to", "raw"} <= set(item)
    out = call(spec, db_session, reads=[{"path": "src/app.py", "from": "def first", "to": "return"}]).text
    assert "lines 8-9 of 13" in out


# --- ReadFile: a glob in `path` or `paths` reads every file it matches ---


def test_read_file_path_may_be_a_glob(view: repotools.RepoView, db_session: Session) -> None:
    read = repotools.make_read_file(view)
    out = call(read, db_session, path="**/*.md").text
    assert "=== docs/new.md" in out
    assert "=== README.md" in out
    assert "=== src/app.py" not in out
    mixed = call(
        read, db_session, paths=["src/*.py", "README.md", "docs/*.md"], match="def|Old|sentence", context=0
    ).text
    assert mixed.index("=== src/app.py") < mixed.index("=== README.md") < mixed.index("=== docs/new.md")
    assert "no line matches" in mixed  # README has neither
    none = call(read, db_session, path="src/*.nope")
    assert none.is_error
    assert "No file matches" in none.text


def test_read_file_glob_reads_another_revision_and_is_capped(
    view: repotools.RepoView, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = repotools.make_read_file(view)
    before = call(read, db_session, path="src/*.py", at="base").text
    assert "def average" not in before
    assert view.co.base_sha[:8] in before
    monkeypatch.setattr(repotools, "MAX_MULTI_ITEMS", 2)
    many = call(read, db_session, path="**/*", raw=True)
    assert many.truncated
    assert "not read in this call" in many.text
