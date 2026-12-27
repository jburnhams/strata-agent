from pathlib import Path

import pytest
from strata_python.gitrepo import Checkout, checkout

from strataagent.review.diff import (
    DEFAULT_GENERATED,
    ReviewDiff,
    _parse_section,  # pyright: ignore[reportPrivateUsage]
    big_data,
    build_diff,
    counted_size,
    elide_prose,
    number_lines,
    parse_prose,
)
from strataagent.review.findings import gate
from tests.utils.gitfixtures import Remote, git, make_remote


@pytest.fixture
def co(tmp_path: Path) -> Checkout:
    r: Remote = make_remote(tmp_path)
    return checkout(r.url, r.head, r.main_tip, tmp_path / "work")


def test_the_diff_starts_at_the_merge_base_not_the_base_tip(co: Checkout) -> None:
    diff = build_diff(co)
    paths = [f.path for f in diff.files]
    assert "other.txt" not in paths  # landed on main after the branch: not the PR's change
    assert paths == ["docs/new.md", "logo.bin", "src/app.py", "tests/test_app.py", "uv.lock"]
    assert diff.base_sha == co.base_sha != ""


def test_files_carry_status_and_counts(co: Checkout) -> None:
    by = {f.path: f for f in build_diff(co).files}
    assert by["docs/new.md"].status == "R"
    assert by["docs/new.md"].old_path == "docs/old.md"
    assert by["tests/test_app.py"].status == "A"
    assert by["logo.bin"].status == "B"
    assert (by["src/app.py"].added, by["src/app.py"].removed) == (5, 1)


def test_anchors_are_the_new_file_lines_the_diff_shows(co: Checkout) -> None:
    app = build_diff(co).file("src/app.py")
    assert app is not None
    assert 4 in app.anchors  # the changed line
    assert 1 in app.anchors  # context around it (five lines either side)
    assert app.changed == frozenset({4, 10, 11, 12, 13})
    assert 14 not in app.anchors  # past the end of the file


def test_a_lockfile_is_elided_visibly_and_has_no_anchors(co: Checkout) -> None:
    diff = build_diff(co)
    lock = diff.file("uv.lock")
    assert lock is not None
    assert lock.elided is not None
    assert "generated-file pattern" in lock.elided
    assert lock.anchors == frozenset()
    text = diff.render()
    assert "[hunks elided: 200 changed lines" in text
    assert "pkg5 = 2" not in text
    assert "uv.lock (+100 -100) [elided]" in diff.changed_files_block()


def test_a_big_file_is_elided_by_the_per_file_cap(co: Checkout) -> None:
    diff = build_diff(co, per_file_cap=5)
    app = diff.file("src/app.py")
    assert app is not None
    assert "exceeds the per-file limit of 5 lines" in (app.elided or "")


def test_fit_elides_the_largest_files_until_the_diff_fits(co: Checkout) -> None:
    diff = build_diff(co, generated=())
    before = diff.size_chars
    cut = diff.fit(before // 2)
    assert cut[0] == "uv.lock"  # the biggest goes first
    assert diff.size_chars <= before // 2
    assert diff.fit(0)
    assert all(f.elided is not None for f in diff.files if f.status != "B")
    assert diff.fit(0) == []  # nothing left to cut


def test_binary_files_keep_gits_own_line(co: Checkout) -> None:
    logo = build_diff(co).file("logo.bin")
    assert logo is not None
    assert "Binary files" in logo.header
    assert logo.anchors == frozenset()


def test_numbered_format_prefixes_new_lines_and_blanks_deleted_ones(co: Checkout) -> None:
    text = build_diff(co, fmt="numbered").render()
    assert "     4 +        out += item.price * item.qty" in text
    assert "       -        out += item.price\n" in text
    plain = build_diff(co, fmt="unified").render()
    assert "+        out += item.price * item.qty" in plain
    assert "     4 +" not in plain


def test_number_lines_follows_each_hunk_start() -> None:
    hunks = "@@ -1,2 +10,3 @@\n a\n+b\n c\n\\ No newline at end of file\n"
    assert number_lines(hunks) == "@@ -1,2 +10,3 @@\n    10  a\n    11 +b\n    12  c\n\\ No newline at end of file\n"


def test_a_pr_that_changes_nothing_has_no_files(tmp_path: Path) -> None:
    r = make_remote(tmp_path)
    same = checkout(r.url, r.base, r.base, tmp_path / "w2")
    diff = build_diff(same)
    assert diff.files == []
    assert diff.render() == ""
    assert diff.anchorable("src/app.py", 1) is False


def test_quoted_paths_and_source_lines_that_look_like_headers(tmp_path: Path) -> None:
    r: Remote = make_remote(tmp_path)
    repo = r.path
    odd = repo / "café x.txt"
    odd.write_text("++counter\n--flag\nplain\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "odd names")
    head = git(repo, "rev-parse", "HEAD")
    co = checkout(r.url, head, r.main_tip, tmp_path / "work2")
    diff = build_diff(co)
    f = diff.file("café x.txt")
    assert f is not None  # the quoted header was understood, not stored whole
    assert f.added == 3  # `++counter` is an added line, not a `+++` header


def test_big_json_is_left_out_but_can_be_commented_on_and_does_not_count(tmp_path: Path) -> None:
    r: Remote = make_remote(tmp_path)
    co = checkout(r.url, r.head, r.main_tip, tmp_path / "work")
    diff = build_diff(co)
    lines, files = diff.counted_size()
    assert files == len(diff.files) - 1  # the lockfile
    assert lines == sum(f.added + f.removed for f in diff.files) - 200


def test_counted_size_leaves_out_big_data_and_generated_files() -> None:
    files = [
        ("games/examples.json", 4939, 0),
        ("data/min.json", 2, 50_000),
        ("package-lock.json", 900, 0),
        ("package.json", 4, 200),
        ("src/app.py", 900, 90_000),
    ]
    assert counted_size(files) == (904, 2)
    assert big_data("a/b.JSONL", 301, 0)
    assert not big_data("a/b.json", 300, 20_000)


def test_a_left_out_json_file_keeps_its_anchors(co: Checkout) -> None:
    text = "diff --git a/x.json b/x.json\n--- a/x.json\n+++ b/x.json\n@@ -0,0 +1,400 @@\n" + "+1\n" * 400
    f = _parse_section(text.rstrip("\n").split("\n"), DEFAULT_GENERATED, 800)
    assert f.elided is not None
    assert "left out on purpose" in f.elided
    assert 400 in f.anchors
    assert not f.counted
    finding = {
        "path": "x.json",
        "line": 7,
        "title": "a title",
        "body": "the body of it",
        "severity": "minor",
        "confidence": "high",
    }
    finding.update(evidence="read it", category="bug")
    assert gate(ReviewDiff("a", "b", [f]), {"findings": [finding]}) == []


def test_big_changes_to_tables_text_and_pages_are_left_out_and_small_ones_and_source_are_not() -> None:
    for name in ("a.csv", "a.tsv", "a.txt", "a.html", "a.svg", "a.dat", "a.asm", "a.htm", "a.orig"):
        assert big_data(name, 301, 0), name
        assert not big_data(name, 3, 500), name
    assert not big_data("a.md", 5000, 500_000)
    assert not big_data("a.py", 5000, 500_000)


def test_a_large_prose_change_can_be_left_out_as_a_note_that_keeps_its_anchors(co: Checkout) -> None:
    text = "diff --git a/d.md b/d.md\n--- a/d.md\n+++ b/d.md\n@@ -1,1 +1,4 @@\n # Title\n+## Part\n+one\n+two"
    f = _parse_section(text.split("\n"), DEFAULT_GENERATED, 800)
    diff = ReviewDiff("a", "b", [f])
    elide_prose(diff, "outline:10", lambda _p: "# Title\n## Part\none\ntwo\n")
    assert f.hunks is None
    assert f.elided is not None
    assert 'lines 2-4 under "Part", starting: ## Part' in f.elided
    assert 3 in f.anchors
    assert f.counted
    with pytest.raises(ValueError, match="style:chars"):
        parse_prose("nope")
    assert parse_prose("") is None
