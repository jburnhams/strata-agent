import shutil
import time
from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from strata_python import oslib
from strata_python.gitrepo import checkout

from strataagent import repotools
from strataagent.repogit import make_history
from strataagent.review import batching, tools
from strataagent.review.config import CheckSpec
from strataagent.review.diff import build_diff
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec
from tests.utils.gitfixtures import make_remote


@pytest.fixture
def ws(tmp_path: Path) -> tools.ReviewWorkspace:
    r = make_remote(tmp_path)
    co = checkout(r.url, r.head, r.main_tip, tmp_path / "work")
    checks = {
        "ok": CheckSpec(
            argv=["python3", "-c", "import pathlib; print(sorted(p.name for p in pathlib.Path('.').iterdir()))"]
        ),
        "fails": CheckSpec(argv=["python3", "-c", "import sys; print('boom'); sys.exit(3)"]),
        "slow": CheckSpec(argv=["python3", "-c", "import time; time.sleep(30)"], timeout_s=1),
        "missing": CheckSpec(argv=["no-such-program-xyz"]),
    }
    return tools.ReviewWorkspace(co=co, diff=build_diff(co), checks=checks, require_isolation=False)


def call(spec: ToolSpec, db_session: Session, **args: object) -> ToolResult:
    return spec.handler(ToolContext(session=db_session, run_id=1), dict(args))


def test_read_file_numbers_lines_at_the_head(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    out = call(tools.make_read_file(ws), db_session, path="src/app.py", start_line=4, end_line=5)
    assert not out.is_error
    assert out.text.splitlines()[0] == f"src/app.py @ {ws.co.head_sha[:8]}, lines 4-5 of 13"
    assert "     4          out += item.price * item.qty" in out.text
    plain = tools.ReviewWorkspace(co=ws.co, diff=ws.diff, checks={}, numbered=False)
    assert "     4  " not in call(tools.make_read_file(plain), db_session, path="src/app.py").text


def test_read_file_windows_and_says_where_to_continue(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    out = call(tools.make_read_file(ws), db_session, path="uv.lock", end_line=3)
    assert "[97 more lines: pass start_line=4]" in out.text
    assert out.truncated
    past = call(tools.make_read_file(ws), db_session, path="uv.lock", start_line=500)
    assert not past.is_error
    assert "past the end" in past.text
    assert "lines 1-100 of 100" in past.text


@pytest.mark.parametrize(
    ("path", "why"),
    [
        ("/etc/passwd", "relative to the repository root"),
        ("../x", "'..'"),
        ("src/../../x", "'..'"),
        (".git/config", ".git"),
        ("nope.py", "is not a file"),
        ("logo.bin", "binary"),
        ("", "relative to the repository root"),
    ],
)
def test_read_file_refuses_paths_that_leave_or_do_not_exist(
    ws: tools.ReviewWorkspace, db_session: Session, path: str, why: str
) -> None:
    out = call(tools.make_read_file(ws), db_session, path=path)
    assert out.is_error
    assert why in out.text


def test_a_symlink_out_of_the_checkout_is_refused(
    ws: tools.ReviewWorkspace, db_session: Session, tmp_path: Path
) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("token")
    (ws.co.path / "link").symlink_to(secret)
    out = call(tools.make_read_file(ws), db_session, path="link")
    assert out.is_error
    assert "outside the repository" in out.text


def test_a_huge_file_is_refused(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    (ws.co.path / "big.txt").write_bytes(b"x" * (repotools.MAX_READ_BYTES + 1))
    assert "read limit" in call(tools.make_read_file(ws), db_session, path="big.txt").text


def test_grep_finds_matches_with_line_numbers(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    out = call(tools.make_grep(ws), db_session, pattern=r"def (total|average)")
    assert "src/app.py:1:def total(items):" in out.text
    assert "src/app.py:12:def average(items):" in out.text
    assert "No matches" in call(tools.make_grep(ws), db_session, pattern="zzzzz").text
    assert "src/app.py" not in call(tools.make_grep(ws), db_session, pattern="def", paths=["tests"]).text
    fixed = call(tools.make_grep(ws), db_session, pattern="a.b(", fixed=True)
    assert "No matches" in fixed.text


def test_grep_limits_matches_and_refuses_bad_paths(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    out = call(tools.make_grep(ws), db_session, pattern="pkg", max_matches=3)
    assert out.truncated
    assert "[97 more matches" in out.text
    assert call(tools.make_grep(ws), db_session, pattern="x", paths=["../x"]).is_error
    assert "magic" in call(tools.make_grep(ws), db_session, pattern="x", paths=[":(top)src"]).text
    assert call(tools.make_grep(ws), db_session, pattern="").is_error


def test_list_files_shows_the_tree_at_the_head(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    root = call(tools.make_list_files(ws), db_session).text
    assert "src/" in root.splitlines()
    assert "README.md  (7 bytes)" in root
    assert "other.txt" not in root  # only on main
    assert call(tools.make_list_files(ws), db_session, path=".").text == root  # "." is the root too
    assert "app.py" in call(tools.make_list_files(ws), db_session, path="src").text
    near = call(
        tools.make_list_files(ws), db_session, path="nope"
    )  # a folder that is not there answers with the nearest that is
    assert not near.is_error
    assert "nearest folder that exists is ." in near.text
    assert "README.md" in near.text
    assert call(tools.make_list_files(ws), db_session, path="../x").is_error


def test_file_diff_gives_more_context_and_numbers_it(
    ws: tools.ReviewWorkspace, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = call(tools.make_file_diff(ws), db_session, path="src/app.py", context=20)
    assert "     4 +        out += item.price * item.qty" in out.text
    assert "has no changes" in call(tools.make_file_diff(ws), db_session, path="README.md").text
    assert call(tools.make_file_diff(ws), db_session, path="../x").is_error
    monkeypatch.setattr(tools, "MAX_RESULT_CHARS", 200)
    cut = call(tools.make_file_diff(ws), db_session, path="uv.lock", context=60)
    assert cut.truncated
    assert "pass `lines`" in cut.text


def test_run_check_runs_in_a_scratch_copy(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    out = call(tools.make_run_check(ws), db_session, name="ok")
    assert f"check ok at {ws.co.head_sha[:8]}: exit 0" in out.text
    assert "'src'" in out.text
    assert ".git" not in out.text.split("\n", 1)[1]  # the scratch copy has no git metadata
    assert (ws.co.path / ".git").exists()


def test_run_check_reports_failures_timeouts_and_unknown_names(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    assert "exit 3" in call(tools.make_run_check(ws), db_session, name="fails").text
    assert "boom" in call(tools.make_run_check(ws), db_session, name="fails").text
    assert "timed out after 1 s" in call(tools.make_run_check(ws), db_session, name="slow").text
    assert "not installed" in call(tools.make_run_check(ws), db_session, name="missing").text
    unknown = call(tools.make_run_check(ws), db_session, name="nope")
    assert unknown.is_error
    assert "Available: fails, missing, ok, slow" in unknown.text


def test_run_check_is_refused_when_the_network_cannot_be_cut(
    ws: tools.ReviewWorkspace, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools.isolation_prefix.cache_clear()
    real_which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None if name == "unshare" else real_which(name, *a, **k))
    strict = tools.ReviewWorkspace(co=ws.co, diff=ws.diff, checks=ws.checks, require_isolation=True)
    out = call(tools.make_run_check(strict), db_session, name="ok")
    assert out.is_error
    assert "network cannot be cut off" in out.text
    assert "network NOT isolated" in call(tools.make_run_check(ws), db_session, name="ok").text
    tools.isolation_prefix.cache_clear()


def test_review_tools_include_run_check_only_when_checks_exist(ws: tools.ReviewWorkspace) -> None:
    names = [t.name for t in tools.review_tools(ws)]
    assert names == [
        "ReadFile",
        "Grep",
        "Definition",
        "Outline",
        "ListFiles",
        "History",
        "FileDiff",
        "Query",
        "RunCheck",
        "Complete",
    ]
    bare = tools.ReviewWorkspace(co=ws.co, diff=ws.diff, checks={})
    assert "RunCheck" not in [t.name for t in tools.review_tools(bare)]


def test_complete_requires_findings_and_the_gate(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    complete = tools.make_review_complete(ws.diff)
    assert "findings" in complete.parameters["properties"]
    missing = call(complete, db_session, status="done", summary="fine")
    assert missing.is_error
    assert "`findings` is required" in missing.text
    bad = call(complete, db_session, status="done", summary="x", findings=[{"path": "nope.py", "line": 1}])
    assert bad.is_error
    ok = call(complete, db_session, status="done", summary="Clean change.", findings=[])
    assert ok.ending_status == "done"


def test_a_symlink_to_the_git_folder_is_refused(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    (ws.co.path / "meta").symlink_to(ws.co.path / ".git")
    out = call(tools.make_read_file(ws), db_session, path="meta/config")
    assert out.is_error
    assert ".git" in out.text


def test_a_timed_out_check_leaves_no_child_running(
    ws: tools.ReviewWorkspace, db_session: Session, tmp_path: Path
) -> None:
    pidfile = tmp_path / "child.pid"
    parent = tmp_path / "parent.py"
    # The parent starts a grandchild, waits until the grandchild has written its pid (so the test knows it is running
    # before the timeout), then hangs.
    child = tmp_path / "child.py"
    child.write_text(
        f"import os, pathlib, time\npathlib.Path({str(pidfile)!r}).write_text(str(os.getpid()))\ntime.sleep(60)\n"
    )
    parent.write_text(
        "import pathlib, subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, {str(child)!r}])\n"
        f"while not pathlib.Path({str(pidfile)!r}).exists(): time.sleep(0.05)\n"
        "time.sleep(60)\n"
    )
    ws.checks["tree"] = CheckSpec(argv=["python3", str(parent)], timeout_s=3)
    assert "timed out" in call(tools.make_run_check(ws), db_session, name="tree").text
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + 10
    while oslib.pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)  # a bounded poll for the kill to land, not a fixed wait
    assert not oslib.pid_alive(pid)  # the grandchild was stopped with the check


def test_grep_patterns_survive_being_sent_as_a_string(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    grep = batching.batch_tools([tools.make_grep(ws)])[0]
    for patterns in (["def total(", "def average("], '["def total(", "def average("]'):
        out = call(grep, db_session, patterns=patterns, fixed=True)
        assert "def total(" in out.text.split("=== grep def average(")[0]
        assert "def average(" in out.text.split("=== grep def average(")[1]
    mashed = call(grep, db_session, patterns='["def total"], "paths": ["tests"]')
    assert "No matches" in mashed.text
    assert "Error" in call(grep, db_session, patterns="[not json").text


def test_grep_leaves_out_one_bad_path(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    mixed = call(tools.make_grep(ws), db_session, pattern="def", paths=["../x", "src"])
    assert not mixed.is_error
    assert "paths left out" in mixed.text
    assert "src/app.py" in mixed.text
    assert call(tools.make_grep(ws), db_session, pattern="def", paths=["../x"]).is_error


def test_file_diff_lists_the_changed_files_and_narrows_to_lines(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    spec = tools.make_file_diff(ws)
    listed = call(spec, db_session).text
    assert "changed files" in listed
    assert "src/app.py" in listed
    near = call(spec, db_session, path="src/app.py", lines="4", context=0).text
    assert "@@" in near
    assert "no hunk touches" in call(spec, db_session, path="src/app.py", lines="900-950").text
    assert "has no changes since" in call(spec, db_session, path="src/app.py", since="head").text
    assert "@@" in call(spec, db_session, path="src/app.py", since="base").text
    miss = call(spec, db_session, path="src/app.py", since="0123456789")
    assert miss.is_error
    assert ws.co.head_sha[:12] in miss.text


def test_grep_says_where_else_a_scoped_pattern_matches(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    grep = tools.make_grep(ws)
    assert "it does match, in: src/app.py" in call(grep, db_session, pattern="item", paths=["uv.lock"]).text
    near = call(grep, db_session, pattern=r"item\s*=\s*nothing_like_it|qty_total\b").text
    assert near.startswith("No matches")
    exact = call(grep, db_session, pattern=r"price\s*==\s*0").text
    assert "'price' itself occurs in: src/app.py" in exact


def test_an_anchor_that_matches_nothing_suggests_lines(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    out = call(tools.make_read_file(ws), db_session, path="src/app.py", **{"from": r"item:\s+Nothing"})
    assert "Lines holding" in out.text


def test_history_gives_messages_and_patches(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    spec = make_history(ws)
    assert "file" in call(spec, db_session, details=True).text
    assert "diff --git" in call(spec, db_session, path="src/app.py", patch=True, limit=1).text


def test_read_file_at_base_follows_a_rename(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    out = call(tools.make_read_file(ws), db_session, path="docs/new.md", at="base")
    assert not out.is_error
    assert "[docs/new.md was docs/old.md at" in out.text


def test_file_diff_since_with_no_path_lists_only_what_changed_since(
    ws: tools.ReviewWorkspace, db_session: Session
) -> None:
    spec = tools.make_file_diff(ws)
    assert "None of this PR's files changed since" in call(spec, db_session, since=ws.co.head_sha).text
    listed = call(spec, db_session, since=ws.co.base_sha).text
    assert "of this PR's files changed since" in listed
    assert all(f.path in listed for f in ws.diff.files)
    bad = call(spec, db_session, since="no-such-ref")
    assert bad.is_error
    assert "`since`" in bad.text


def test_grep_and_read_file_take_the_names_reviewers_send(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    group = ToolGroup(batching.batch_tools([repotools.make_grep(ws), repotools.make_read_file(ws)]))
    path = ws.diff.files[0].path
    ctx = ToolContext(session=db_session, run_id=1)
    found = group.execute(ctx, "Grep", {"match": ".", "path": path, "max_matches": 1})
    assert not found.is_error
    assert f"{path}:1:" in found.text
    read = group.execute(ctx, "ReadFile", {"Path": path, "StartLine": 1, "EndLine": 1})
    assert not read.is_error
    assert f"{path} @ " in read.text
    assert "you sent caps" in group.execute(ctx, "Grep", {"caps": "x"}).text


def test_a_refusal_for_an_unread_file_carries_the_other_faults_too(
    ws: tools.ReviewWorkspace, db_session: Session
) -> None:
    path = ws.diff.files[0].path
    spec = tools.make_review_complete(ws.diff, reconcile_ids=("T1", "T2"), threads={"T1": path, "T2": path})
    out = spec.handler(
        ToolContext(session=db_session, run_id=1),
        {
            "status": "done",
            "summary": "checked",
            "findings": [],
            "thread_updates": [{"thread_id": "T1", "action": "resolve_fixed", "reply": "it is fixed"}],
        },
    )
    assert out.is_error
    assert "you have not read" in out.text
    assert "missing entries for: T2" in out.text
    bad = call(tools.make_file_diff(ws), db_session, since="..head")
    assert bad.is_error
