"""Whether a finding was acted on, read from the code: the anchored lines, the named symbol, and the cases that cannot be told."""

import re
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent.models import RdFile, RdItem, RdPr
from strataagent.reviewdata import acted
from tests.unit.test_review_golden import item, pr

SEEN, HEAD = "b" * 40, "a" * 40
BEFORE = """import os


def load(path):
    with open(path) as f:
        return f.read()


def other():
    return 1


def far():
    x = 1
    y = 2
    return x + y
"""


class Files:
    """GitHub's answer for (commit, path): the text, None for no such file, or the blob's own fields."""

    def __init__(self, files: dict[tuple[str, str], Any], commits: tuple[str, ...] = (SEEN, HEAD)) -> None:
        self.files, self.commits, self.queries = files, commits, 0

    def __call__(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        self.queries += 1
        assert (variables["owner"], variables["name"]) == ("ada", "app")
        repo: dict[str, Any] = {}
        for i in re.findall(r"f(\d+): object", query):
            sha, _, path = variables[f"p{i}"].partition(":")
            assert path not in query  # a path travels as a variable
            repo[f"c{i}"] = {"__typename": "Commit"} if variables[f"c{i}"] in self.commits else None
            got = self.files.get((sha, path))
            repo[f"f{i}"] = {"text": got, "isBinary": False, "isTruncated": False} if isinstance(got, str) else got
        return {"repository": repo}


def finding(s: Session, p: RdPr, gid: int, line: int | None, **kw: Any) -> RdItem:
    return item(s, p, gid, "bot", "finding", **{"commit_sha": SEEN, "original_line": line, "line": 999, **kw})


def settle(s: Session, files: Files) -> None:
    for p in s.query(RdPr):
        p.files_fetched = True
    s.flush()
    for p, items in acted.pending(s):
        acted.settle(s, files, p, items)
    s.flush()


def test_the_lines_the_named_symbol_and_neither(db_session: Session) -> None:
    p = pr(db_session, 1)
    after = BEFORE.replace("open(path)", "open(path, encoding='utf-8')")
    at_line = finding(db_session, p, 1, 5)
    named = finding(db_session, p, 2, 16, body="`load()` reads with the platform's encoding, and `x` is fine")
    elsewhere = finding(db_session, p, 3, 16, body="`far` adds the wrong things", resolved=True, outdated=True)
    settle(db_session, Files({(SEEN, "a.py"): BEFORE, (HEAD, "a.py"): after}))
    assert [i.acted for i in (at_line, named, elsewhere)] == ["lines", "symbol", "none"]
    assert [acted.acted_on(i) for i in (at_line, named, elsewhere)] == [True, True, False]  # a click is not a change
    assert acted.pending(db_session) == []  # looked at once per head
    p.head_sha = "c" * 40
    db_session.flush()
    assert len(acted.pending(db_session)) == 1


def test_a_line_added_above_and_a_removed_file_count_and_whitespace_does_not(db_session: Session) -> None:
    guarded = BEFORE.replace("    with open", "    if not path:\n        return ''\n    with open")
    assert acted.judge(BEFORE, guarded, (6, 6), "") == "lines"
    assert acted.judge(BEFORE, None, (6, 6), "") == "lines"
    assert acted.judge(BEFORE, BEFORE.replace("x = 1", "x = 1  "), (14, 14), "") == "none"
    assert acted.judge(BEFORE, BEFORE + "\n\nz = 1\n", (5, 5), "") == "none"


def test_what_cannot_be_told_is_unknown_never_ignored(db_session: Session) -> None:
    p = pr(db_session, 1)
    removed_side = finding(db_session, p, 1, 5, anchor_side="LEFT")
    no_line = finding(db_session, p, 2, None)
    gone = finding(db_session, p, 3, 5, commit_sha="d" * 40)
    binary = finding(db_session, p, 4, 5, path="b.bin")
    big = {"text": None, "isBinary": False, "isTruncated": True}
    settle(db_session, Files({(SEEN, "a.py"): BEFORE, (HEAD, "a.py"): BEFORE, (SEEN, "b.bin"): big}))
    assert [i.acted for i in (removed_side, no_line, gone, binary)] == ["unknown"] * 4
    assert acted.acted_on(gone) is None


def test_a_renamed_file_is_followed_and_nothing_pushed_since_needs_no_request(db_session: Session) -> None:
    p = pr(db_session, 1)
    row = RdFile(pr_id=p.id, path="new.py", previous_path="a.py", status="renamed", additions=0, deletions=0, patch="")
    db_session.add(row)
    moved = finding(db_session, p, 1, 5)
    settle(db_session, Files({(SEEN, "a.py"): BEFORE, (HEAD, "new.py"): BEFORE}))
    assert moved.acted == "none"  # moved, not changed
    last = pr(db_session, 2)
    at_head = finding(db_session, last, 2, 5, commit_sha=HEAD)
    files = Files({})
    settle(db_session, files)
    assert (at_head.acted, files.queries) == ("none", 0)


def test_a_missing_file_is_a_deletion_only_when_the_pull_request_removed_it(db_session: Session) -> None:
    p = pr(db_session, 1)
    early = finding(db_session, p, 1, 5)
    assert acted.pending(db_session) == []  # its files are not stored yet: a rename would read as a deletion
    removed = RdFile(pr_id=p.id, path="a.py", status="removed", additions=0, deletions=9, patch="")
    db_session.add(removed)
    own = finding(db_session, p, 2, 5, path="own.py")  # added and dropped, or renamed, inside the pull request
    settle(db_session, Files({(SEEN, "a.py"): BEFORE, (HEAD, "a.py"): None, (SEEN, "own.py"): BEFORE}))
    assert (early.acted, own.acted) == ("lines", "unknown")


def test_a_signature_over_several_lines_does_not_end_the_symbol() -> None:
    before = "def load(\n    path,\n) -> str:\n    with open(path) as f:\n        return f.read()\n\n\ndef other():\n    return 1\n"
    pad = "\n" * 9 + "z = 1\n"
    changed = before.replace("return f.read()", "return f.read().strip()")
    assert acted.judge(before + pad, changed + pad, (19, 19), "`load` keeps the newline") == "symbol"
    assert acted.judge(before + pad, before.replace("return 1", "return 2") + pad, (19, 19), "`load` is slow") == "none"


def test_only_merged_pull_requests_are_looked_at(db_session: Session) -> None:
    finding(db_session, pr(db_session, 1, merged=False), 1, 5)
    item(db_session, pr(db_session, 2), 2, "bot", "no_issues", kind="comment")
    assert acted.pending(db_session) == []


@pytest.mark.parametrize(
    ("hunk", "line"),
    [
        ("@@ -1,2 +10,4 @@ def f():\n a\n-b\n+c\n+d", 12),
        ("@@ -1,2 +10,4 @@\n a\n-b", None),  # left on a removed line
        ("@@ -1 +1 @@\n" + "+x\n" * 2000, None),  # cut when it was stored: the last line is not the anchor
        ("", None),
    ],
)
def test_older_rows_take_the_line_from_the_hunk(db_session: Session, hunk: str, line: int | None) -> None:
    it = finding(db_session, pr(db_session, 1), 1, None, diff_hunk=hunk)
    assert acted.anchor(it) == (None if line is None else (line, line))


def test_a_range_keeps_its_start(db_session: Session) -> None:
    assert acted.anchor(finding(db_session, pr(db_session, 1), 1, 9, original_start_line=4)) == (4, 9)
