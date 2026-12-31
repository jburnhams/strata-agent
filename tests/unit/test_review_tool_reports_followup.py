"""Faults agents reported against the review tools (2026-12-31): repeats, follow-up reads, `Dependency`, arguments, unread files."""

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent import engine, llm
from strataagent.repotools import RepoView
from strataagent.review import dependency, followup, tools
from strataagent.review.diff import build_diff
from strataagent.tools import ToolContext, ToolGroup, ToolResult
from tests.unit.test_engine import FakeLlm
from tests.utils.gitfixtures import git, make_remote


@pytest.fixture
def ws(tmp_path: Path) -> tools.ReviewWorkspace:
    r = make_remote(tmp_path)
    co = checkout(r.url, r.head, r.main_tip, tmp_path / "work")
    return tools.ReviewWorkspace(co=co, diff=build_diff(co), checks={})


def turn(name: str, args: dict[str, Any], call_id: str) -> llm.LlmResponse:
    return llm.LlmResponse(tool_calls=[llm.LlmToolCall(id=call_id, name=name, arguments=args)])


def drive(
    db_session: Session, tmp_path: Path, group: ToolGroup, client: FakeLlm
) -> tuple[list[str], dict[str, Any], str]:
    run = engine.create_run(db_session, engine.RunSpec(priority="high", initial_user_message="go"))
    engine.drive_run(db_session, run.id, llm_client=client, tools=group, artifact_root=tmp_path)
    messages = json.loads(run.state_json)["messages"]
    answers = [str(m["content"]) for m in messages if m.get("role") == "tool"]
    return answers, json.loads(run.outcome_json or "{}"), run.status


def test_a_narrower_read_of_lines_already_shown_is_noted(
    ws: tools.ReviewWorkspace, db_session: Session, tmp_path: Path
) -> None:
    group = ToolGroup(tools.review_tools(ws))
    client = FakeLlm(
        [
            turn("ReadFile", {"path": "uv.lock", "start_line": 1, "end_line": 60}, "a"),
            turn("ReadFile", {"path": "uv.lock", "start_line": 10, "end_line": 50}, "b"),
            turn("ReadFile", {"path": "uv.lock", "start_line": 40, "end_line": 80}, "c"),
            turn("Complete", {"status": "done", "summary": "ok", "findings": []}, "d"),
        ]
    )
    answers, _, _ = drive(db_session, tmp_path, group, client)
    assert (
        answers[1]
        == "[Already shown at turn 1, these lines, unchanged, are part of what was read then. Read it there.]"
    )
    assert answers[2].startswith("uv.lock @ ")  # partly new lines are shown


class Held(FakeLlm):
    """A client that is handed each turn's results as they come, as an agent over ACP is."""

    def __init__(self, responses: list[llm.LlmResponse | Exception]) -> None:
        super().__init__(responses)
        self.handed: list[str] = []

    def holding(self, run_id: int) -> bool:
        return True

    def settle(self, run_id: int, messages: list[dict[str, Any]], *, over: bool) -> None:
        if messages[-1]["role"] == "tool":
            self.handed.append(str(messages[-1]["content"]))


def test_an_agent_that_holds_its_conversation_is_handed_the_note_once(
    ws: tools.ReviewWorkspace, db_session: Session, tmp_path: Path
) -> None:
    read = {"path": "uv.lock"}
    client = Held(
        [
            turn("ReadFile", read, "a"),
            turn("ReadFile", read, "b"),
            turn("ReadFile", read, "c"),
            turn("Complete", {"status": "done", "summary": "ok", "findings": []}, "d"),
        ]
    )
    answers, _, _ = drive(db_session, tmp_path, ToolGroup(tools.review_tools(ws)), client)
    assert client.handed[1].startswith("[Already shown at turn 1")
    assert "Ask again" in client.handed[1]
    assert client.handed[2].startswith("uv.lock @ ")  # asked again after the note: it may have dropped the first
    assert client.handed[:3] == answers[:3]  # what it holds is what the next request carries


def test_an_ending_refused_for_an_unread_line_need_not_be_written_again(
    ws: tools.ReviewWorkspace, db_session: Session, tmp_path: Path
) -> None:
    group = ToolGroup(
        tools.review_tools(ws, reconcile_ids=("T1",), threads={"T1": "src/app.py"}, thread_lines={"T1": 13})
    )
    update = [{"thread_id": "T1", "action": "resolve_fixed", "reply": "it is guarded now"}]
    client = FakeLlm(
        [
            turn("Complete", {"status": "done", "summary": "fixed", "findings": [], "thread_updates": update}, "a"),
            turn("ReadFile", {"path": "src/app.py", "start_line": 1, "end_line": 5}, "b"),  # stops short of line 13
            turn("Complete", {"status": "done"}, "c"),
            turn("ReadFile", {"path": "src/app.py", "start_line": 10, "end_line": 13}, "d"),
            turn("Complete", {"status": "done"}, "e"),
        ]
    )
    answers, outcome, status = drive(db_session, tmp_path, group, client)
    assert "you have not read line 13 of src/app.py" in answers[0]
    assert "Your answers are kept" in answers[0]
    assert "you have not read line 13" in answers[2]
    assert status == "done"
    assert outcome["thread_updates"] == update
    assert outcome["summary"] == "fixed"


HEAD = "src/a.py @ 0123abcd, lines 1-20 of 80\n     1  x"


@pytest.mark.parametrize(
    ("name", "args", "text", "read"),
    [
        ("ReadFile", {"path": "src/a.py"}, HEAD, False),  # stops short of line 30
        ("ReadFile", {"path": "src/a.py"}, HEAD.replace("1-20", "25-40"), True),
        ("ReadFile", {"path": "src/a.py"}, HEAD.replace("1-20 of 80", "1-20 of 20"), True),  # the file got shorter
        ("ReadFile", {"path": "src/a.py"}, "src/a.py @ 0123abcd: 1 matching line of 80\n    30: x", True),
        ("ReadFile", {"path": "src/a.py"}, "src/a.py @ 0123abcd: 1 matching line of 80\n     3: x", False),
        ("Grep", {"pattern": "x"}, "src/a.py:30:x", True),
        ("Grep", {"pattern": "x"}, "src/a.py:3:x", False),
        ("Grep", {"pattern": "x", "output": "files"}, "src/a.py", False),
        ("FileDiff", {"path": "src/a.py"}, "@@ -1 +1 @@\n x", True),  # the whole change, wherever the fix is
        ("FileDiff", {"path": "src/a.py", "lines": "1-5"}, "@@ -1,5 +1,5 @@\n x", False),
        ("FileDiff", {"path": "src/a.py", "since": "abc"}, "@@ -28,5 +28,5 @@\n x", True),
        ("DiffPage", {"page": 2}, "diff --git a/src/a.py b/src/a.py\n@@ -1,3 +1,3 @@", False),
    ],
)
def test_a_read_has_to_reach_the_anchored_line(name: str, args: dict[str, Any], text: str, read: bool) -> None:
    assert followup._read_of(name, args, text, "src/a.py", 30) is read  # pyright: ignore[reportPrivateUsage]


def test_changed_files_never_shown_are_asked_for_once(
    ws: tools.ReviewWorkspace, db_session: Session, tmp_path: Path
) -> None:
    done = {"status": "done", "summary": "ok", "findings": []}
    client = FakeLlm([turn("Complete", done, "a"), turn("Complete", done, "b")])
    group = ToolGroup(tools.review_tools(ws, not_shown=frozenset({"src/app.py"})))
    answers, _, status = drive(db_session, tmp_path, group, client)
    assert "src/app.py" in answers[0]
    assert status == "done"

    read = FakeLlm([turn("FileDiff", {"path": "src/app.py"}, "a"), turn("Complete", done, "b")])
    answers, _, status = drive(
        db_session, tmp_path, ToolGroup(tools.review_tools(ws, not_shown=frozenset({"src/app.py"}))), read
    )
    assert status == "done"
    assert not any("have not opened" in a for a in answers)


def test_the_last_turn_is_not_refused_for_unread_files(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    group = ToolGroup(tools.review_tools(ws, not_shown=frozenset({"src/app.py"})))
    done: dict[str, Any] = {"status": "done", "summary": "ok", "findings": []}
    assert "src/app.py" in group.execute(ToolContext(session=db_session, run_id=1), "Complete", done).text
    last = group.execute(ToolContext(session=db_session, run_id=1, endings_only=True), "Complete", done)
    assert not last.is_error


def test_an_argument_a_tool_does_not_take_is_named(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    group = ToolGroup(tools.review_tools(ws))
    ctx = ToolContext(session=db_session, run_id=1)
    out = group.execute(ctx, "ReadFile", {"path": "uv.lock", "depth": 2})
    assert "[ReadFile ignored `depth`: it takes `path`" in out.text
    assert "lines 5-7 of 100" in group.execute(ctx, "ReadFile", {"path": "uv.lock", "offset": 5, "limit": 3}).text
    assert "ignored" not in group.execute(ctx, "Grep", {"pattern": "DEF", "-i": True, "head_limit": 2}).text
    assert "def " in group.execute(ctx, "Definition", {"symbol": "total"}).text


PNPM_V9 = """lockfileVersion: '9.0'

importers:

  .:
    dependencies:
      left:
        specifier: ^1.0.0
        version: 1.0.0(react@19.0.0)

packages:

  left@1.0.0:
    resolution: {integrity: sha512-aaa}

  '@scope/kit@2.1.0':
    resolution: {integrity: sha512-bbb}

  own@https://codeload.github.com/jburnhams/own/tar.gz/COMMIT:
    resolution: {tarball: https://codeload.github.com/jburnhams/own/tar.gz/COMMIT}
    version: 0.1.0

snapshots:

  left@1.0.0: {}
""".replace("COMMIT", "c" * 40)


def test_a_pnpm_lock_is_read() -> None:
    pins = {p.name: p for p in dependency.pins_of("web/pnpm-lock.yaml", PNPM_V9)}
    assert pins["left"].url == "https://registry.npmjs.org/left/-/left-1.0.0.tgz"
    assert (pins["left"].digest, pins["left"].top) == ("sha512-aaa", True)
    assert pins["@scope/kit"].url == "https://registry.npmjs.org/@scope/kit/-/kit-2.1.0.tgz"
    assert not pins["@scope/kit"].top
    assert (pins["own"].git, pins["own"].commit, pins["own"].version) == (
        "https://github.com/jburnhams/own",
        "c" * 40,
        "0.1.0",
    )
    nested = "lockfileVersion: '9.0'\npackages:\n\n  own@1.0.0:\n    resolution: {integrity: sha512-x}\n    dependencies:\n      path: 0.12.7\n      version: 2.0.0\n"
    [pin] = dependency.pins_of("pnpm-lock.yaml", nested)
    assert (pin.version, pin.subdirectory) == ("1.0.0", "")
    for key, name, version in (
        ("/@scope/kit@2.1.0(react@19.0.0)", "@scope/kit", "2.1.0"),
        ("/@scope/kit/2.1.0_react@19.0.0", "@scope/kit", "2.1.0"),
        ("/left/1.0.0", "left", "1.0.0"),
    ):
        text = f"lockfileVersion: 6\npackages:\n\n  {key}:\n    resolution: {{integrity: sha512-x}}\n"
        [pin] = dependency.pins_of("pnpm-lock.yaml", text)
        assert (pin.name, pin.version) == (name, version)


def test_dependency_takes_the_usual_spellings_and_searches_wider(tmp_path: Path, db_session: Session) -> None:
    repo = tmp_path / "remote"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    (repo / "uv.lock").write_text('[[package]]\nname = "demo"\nversion = "1.2"\n')
    (repo / "other.txt").write_text("second file\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "c")
    head = git(repo, "rev-parse", "HEAD")
    ws = RepoView(co=checkout(repo.as_uri(), head, head, tmp_path / "work"))

    class Unpacked(dependency.Dependencies):
        def view(self, pin: dependency.Pin) -> RepoView:  # the download and unpack are tested in test_review_dependency
            return ws

    group = ToolGroup([dependency.make_dependency(Unpacked(ws, tmp_path / "cache"))])

    def ask(**args: Any) -> ToolResult:
        return group.execute(ToolContext(session=db_session, run_id=1), "Dependency", args)

    assert 'name = "demo"' in ask(package="demo", path="uv.lock", start_line=2, end_line=2).text
    assert "version" not in ask(package="demo", path="uv.lock", start_line=2, end_line=2).text.split("lines 2-2")[1]
    both = ask(name="demo", paths=["uv.lock", "other.txt"]).text
    assert 'name = "demo"' in both
    assert "second file" in both
    assert "uv.lock:2:" in ask(name="demo", query="demo").text
    wider = ask(name="demo", pattern="demo", path="nowhere.py").text
    assert "this is the whole package" in wider
    assert "uv.lock:2:" in wider
    assert "shorter or different pattern" in ask(name="demo", pattern="zzz_absent").text
    assert "`pattern` instead" in ask(name="demo", symbol="zzz_absent").text
    assert "did you mean demo" in ask(name="dmeo").text
    assert "pinned for python" in ask(name="demo", ecosystem="npm").text


def test_a_later_range_of_a_long_read_counts_as_read(
    ws: tools.ReviewWorkspace, db_session: Session, tmp_path: Path
) -> None:
    # The `tool_result` event clips a long answer; the second range's header is past the clip.
    (ws.co.path / "src/app.py").write_text("".join(f"line_{n} = '{'x' * 80}'\n" for n in range(1, 201)))
    group = ToolGroup(
        tools.review_tools(ws, reconcile_ids=("T1",), threads={"T1": "src/app.py"}, thread_lines={"T1": 150})
    )
    update = [{"thread_id": "T1", "action": "resolve_fixed", "reply": "it is guarded now"}]
    client = FakeLlm(
        [
            turn("ReadFile", {"path": "src/app.py", "lines": "1-60,140-160"}, "a"),
            turn("Complete", {"status": "done", "summary": "fixed", "findings": [], "thread_updates": update}, "b"),
        ]
    )
    answers, outcome, status = drive(db_session, tmp_path, group, client)
    assert len(answers[0]) > 2000
    assert status == "done", answers[1]
    assert outcome["thread_updates"] == update


def test_a_thread_is_shown_its_code_at_the_head(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("".join(f"line_{n}\n" for n in range(1, 101)))
    thread = followup.ThreadCandidate(
        thread_id="T1",
        root_comment_id=1,
        path="a.py",
        line=50,
        current_line=50,
        at_sha="abc",
        root_body="guard it",
        kind="code_changed",
    )
    outdated = dataclasses.replace(thread, thread_id="T2", current_line=None)
    gone = dataclasses.replace(thread, thread_id="T3", path="gone.py")
    got = followup.with_code_now(tmp_path, [thread, outdated, gone])
    assert got[0].now_lines == (38, 62)
    assert "    50  line_50" in got[0].code_now
    assert [c.now_lines for c in got[1:]] == [None, None]


def test_a_refusal_for_several_unread_places_gives_one_call(db_session: Session) -> None:
    claims: dict[str, followup.Claim] = {"thread T1": ("a.py", 50), "thread T2": ("b.py", None)}
    out = followup.unread_claims(db_session, 999, claims, {})
    assert out[-1] == 'One call reads them all: ReadFile reads=[{"path": "a.py", "lines": "30-70"}, {"path": "b.py"}]'
