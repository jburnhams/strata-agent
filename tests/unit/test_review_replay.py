"""Replaying reviews on stored pull requests and scoring them against the gold findings."""

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.review import bench
from strataagent.reviewdata import golden, replay
from tests.unit.test_review_golden import item, pr


class Matcher:
    """A model that answers the matcher's question with a fixed JSON text and records what it was asked."""

    def __init__(self, text: str) -> None:
        self.text, self.asked = text, []  # type: list[str]

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.asked.append(str(req.messages[0]["content"]))
        return llm.LlmResponse(text=self.text)

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise NotImplementedError

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        raise NotImplementedError


def test_arms_follow_the_review_profiles() -> None:
    table = replay.arms("small")
    assert {"normal", "extended", "normal-similar", "normal-themes"} <= set(table)
    assert table["normal"].passes == 1
    assert table["extended"].passes == 2
    assert table["extended"].max_comments is None
    assert table["normal"].config()["model"] == "small"
    u = table["u-report"]
    assert u.uncapped
    assert u.max_comments is None
    assert u.large_max_comments is None
    assert u.report_findings
    assert table["u-compact-mid"].compaction == (80_000, 4)
    assert "uncapped" in u.config()
    assert "uncapped" not in table["normal"].config()  # an earlier arm keeps its configuration
    assert table["normal"].config()["version"] == replay.ARM_VERSION


def test_clean_text_strips_markup_and_cuts() -> None:
    raw = '<!-- c:1 -->  <img src="x"> **Bug**\n\n  the   lock is  taken twice ' + "x" * 900
    out = replay.clean_text(raw)
    assert out.startswith("**Bug** the lock is taken twice")
    assert len(out) == replay.GOLD_CHARS
    assert "<" not in out


def test_targets_are_stable_filtered_and_limited(db_session: Session) -> None:
    for n in range(1, 9):
        p = pr(db_session, n)
        item(db_session, p, n, "codex", "finding", resolved=True)
    open_pr = pr(db_session, 20, merged=False)
    item(db_session, open_pr, 99, "codex", "finding", resolved=True)
    clean = pr(db_session, 30)
    item(db_session, clean, 100, "codex", "no_issues", kind="comment")
    labels = golden.build(db_session)
    everything = replay.targets(labels)
    assert {lab.number for lab in everything} == {*range(1, 9), 30}  # the open one is not replayed
    assert [lab.number for lab in replay.targets(labels, limit=4)] == [lab.number for lab in everything][:4]
    assert [lab.number for lab in replay.targets(labels)] == [lab.number for lab in everything]  # same seed, same order
    assert [lab.number for lab in replay.targets(labels, seed=8)] != [lab.number for lab in everything]
    assert [lab.number for lab in replay.targets(labels, sets=("clean",))] == [30]
    assert replay.targets(labels, repos={"ada/other"}) == []


def test_gold_rows_leave_out_our_own_and_rejected_findings(db_session: Session) -> None:
    p = pr(db_session, 1)
    a = item(db_session, p, 1, "codex", "finding", resolved=True, body="<b>real</b> bug", path="a.py", line=4)
    item(db_session, p, 2, "codex", "finding", valid="no")
    item(db_session, p, 3, "strata-agent", "finding", resolved=True)
    lab = golden.build(db_session)[0]
    rows = replay.gold_of(lab, {a.id: a.body})
    assert [r["item_id"] for r in rows] == [a.id]
    assert rows[0]["text"] == "real bug"
    assert rows[0]["path"] == "a.py"
    assert replay.target_row(lab, {a.id: a.body})["sets"] == ["findings"]


def test_parse_matches_reads_the_asked_shape_and_refuses_the_rest() -> None:
    assert replay.parse_matches('{"matches": [{"gold": 1, "posted": [0, 2]}]}', 3, 3) == {1: [0, 2]}
    assert replay.parse_matches('```json\n{"matches": []}\n```', 1, 1) == {}
    assert replay.parse_matches('{"matches": [{"gold": 0, "posted": [9]}]}', 1, 1) == {}  # out of range is dropped
    assert replay.parse_matches('{"matches": [{"gold": 0, "posted": [0]}, {"gold": 0, "posted": [1]}]}', 1, 2) == {
        0: [0, 1]
    }
    for bad in (
        "nope",
        "[]",
        '{"matches": 3}',
        '{"matches": [1]}',
        '{"matches": [{"gold": 5, "posted": [0]}]}',
        '{"matches": [{"gold": 0, "posted": []}]}',
    ):
        with pytest.raises(ValueError, match=r"."):
            replay.parse_matches(bad, 1, 1)


def result(
    findings: list[dict[str, Any]], *, status: str = "done", arm: str = "normal", repeat: int = 0, usage: Any = None
) -> dict[str, Any]:
    return {
        "arm": {"name": arm},
        "repo": "ada/app",
        "number": 1,
        "repeat": repeat,
        "status": status,
        "findings": findings,
        "usage": usage or {"cost_usd": 0.02, "turns": 8},
    }


GOLD = [
    {"severity": "high", "path": "a.py", "line": 3, "text": "lock taken twice"},
    {"severity": "low", "path": "b.py", "line": 9, "text": "typo"},
]
FINDINGS = [
    {"file": "a.py", "start_line": 3, "message": "Deadlock. The lock is taken twice."},
    {"file": "c.py", "start_line": 1, "message": "other"},
]


def test_score_one_counts_matched_gold_and_posted() -> None:
    m = Matcher('{"matches": [{"gold": 0, "posted": [0]}]}')
    sc = replay.score_one(m, "small", {"gold": GOLD, "sets": ["findings"]}, result(FINDINGS))
    assert sc["scored"] is True
    assert (sc["gold"], sc["gold_matched"], sc["gold_high"], sc["gold_high_matched"]) == (2, 1, 1, 1)
    assert (sc["posted"], sc["posted_matching"]) == (2, 1)
    assert sc["cost_usd"] == 0.02
    assert "G0 [high] a.py:3 lock taken twice" in m.asked[0]
    assert "P0 a.py:3 Deadlock" in m.asked[0]


def test_score_one_skips_the_call_when_there_is_nothing_to_compare_and_marks_failures() -> None:
    m = Matcher("unused")
    none_posted = replay.score_one(m, "small", {"gold": GOLD, "sets": ["findings"]}, result([]))
    assert (none_posted["scored"], none_posted["gold_matched"]) == (True, 0)
    clean = replay.score_one(m, "small", {"gold": [], "sets": ["clean"]}, result(FINDINGS))
    assert (clean["scored"], clean["posted"]) == (True, 2)
    assert m.asked == []
    failed = replay.score_one(m, "small", {"gold": GOLD, "sets": ["findings"]}, result([], status="failed"))
    assert failed["scored"] is False


def test_report_aggregates_per_arm() -> None:
    def sc(
        arm: str, sets: list[str], gold: int, matched: int, posted: int, posted_matching: int, status: str = "done"
    ) -> dict[str, Any]:
        return {
            "arm": arm, "sets": sets, "gold": gold, "gold_high": gold, "gold_matched": matched, "gold_high_matched": matched,
            "posted": posted, "posted_matching": posted_matching, "status": status, "scored": status != "failed",
            "cost_usd": 0.1, "turns": 10,
        }  # fmt: skip

    rep = replay.report(
        [
            sc("normal", ["findings"], 4, 1, 5, 1),
            sc("normal", ["findings"], 2, 1, 1, 1),
            sc("normal", ["clean"], 0, 0, 3, 0),
            sc("normal", ["findings"], 3, 0, 0, 0, status="failed"),
            sc("extended", ["findings"], 4, 3, 8, 3),
        ]
    )
    n = rep["normal"]
    assert (n["runs"], n["scored"], n["failed"]) == (4, 3, 1)
    assert n["recall"] == round(2 / 6, 3)
    assert n["match_share_of_posted"] == round(2 / 6, 3)
    assert n["clean_posted_per_pr"] == 3.0
    assert n["cost_usd_per_pr"] == 0.1
    assert rep["extended"]["recall"] == 0.75
    assert rep["extended"]["clean_posted_per_pr"] is None


def make_remote(tmp: Path) -> tuple[Path, str, str]:
    """A local repository with a base commit and a head commit on top of it."""
    r = tmp / "remote"
    r.mkdir()
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "a",
        "GIT_AUTHOR_EMAIL": "a@x",
        "GIT_COMMITTER_NAME": "a",
        "GIT_COMMITTER_EMAIL": "a@x",
    }

    def g(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=r, env=env, capture_output=True, text=True, check=True).stdout.strip()

    g("init", "-q", "-b", "main")
    (r / "a.py").write_text("x = 1\n")
    g("add", ".")
    g("commit", "-qm", "base")
    base = g("rev-parse", "HEAD")
    (r / "a.py").write_text("x = 2\n")
    g("commit", "-qam", "head")
    return r, base, g("rev-parse", "HEAD")


def test_checkout_reuses_one_bare_clone_and_holds_both_commits(tmp_path: Path) -> None:
    remote, base, head = make_remote(tmp_path)
    env = replay.git_env("tok", tmp_path)
    if os.name == "posix":
        assert (tmp_path / "askpass.sh").stat().st_mode & 0o100
    repos = tmp_path / "repos"
    repo = replay.checkout(repos, "ada/app", 1, base, head, env, remote=str(remote))
    assert repo.name == "ada_app.git"
    for sha in (base, head):
        assert subprocess.run(["git", "cat-file", "-e", sha], cwd=repo, check=False).returncode == 0
    assert replay.checkout(repos, "ada/app", 1, base, head, env, remote=str(remote)) == repo  # nothing more to fetch
    with pytest.raises(RuntimeError, match="git"):
        replay.checkout(repos, "ada/app", 2, "0" * 40, "1" * 40, env, remote=str(remote))


def test_finished_counts_done_and_skipped_but_not_failed(tmp_path: Path) -> None:
    for name, status in (("a", "done"), ("b", "skipped"), ("c", "failed")):
        (tmp_path / f"{name}.json").write_text(json.dumps({"status": status}))
    (tmp_path / "bad.json").write_text("{")
    assert [replay.finished(tmp_path / f"{n}.json") for n in ("a", "b", "c", "bad", "none")] == [
        True,
        True,
        False,
        False,
        False,
    ]


def test_run_one_writes_a_result_and_records_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    remote, base, head = make_remote(tmp_path)

    class Gh:
        def pull(self, repo: str, number: int) -> Any:
            return SimpleNamespace(base_sha=base, head_sha=head, title="T", body=None)

    calls: list[dict[str, Any]] = []

    def fake_task(_s: Any, **kw: Any) -> dict[str, Any]:
        calls.append(kw)
        assert subprocess.run(["git", "cat-file", "-e", head], cwd=kw["env"]["RB_REPO"], check=False).returncode == 0
        assert json.loads(Path(kw["env"]["RB_PR_JSON"]).read_text())["head"] == head
        return {"findings": [{"file": "a.py", "start_line": 1, "message": "m"}], "usage": {"cost_usd": 0.5, "turns": 7}}

    monkeypatch.setattr(bench, "run_bench_task", fake_task)
    arm = replay.arms("small")["extended"]
    common: dict[str, Any] = {"arm": arm, "repo": "ada/app", "number": 1, "repeat": 0, "out_dir": tmp_path / "out", "repos_dir": tmp_path / "repos", "gh": Gh(), "client": Matcher(""), "session": None, "token": "t", "remote": str(remote)}  # fmt: skip
    row = replay.run_one(**common)
    assert row["status"] == "done"
    assert len(row["findings"]) == 1
    assert (calls[0]["passes"], calls[0]["max_comments"], calls[0]["model"]) == (2, None, "small")
    saved = json.loads(replay.result_path(tmp_path / "out", "extended", "ada/app", 1, 0).read_text())
    assert saved["head"] == head
    assert saved["usage"]["cost_usd"] == 0.5

    monkeypatch.setattr(bench, "run_bench_task", lambda *_a, **_k: {"findings": [], "usage": {"skipped": "too large"}})
    assert replay.run_one(**{**common, "repeat": 1})["status"] == "skipped"

    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("the review did not finish")

    monkeypatch.setattr(bench, "run_bench_task", boom)
    failed = replay.run_one(**{**common, "repeat": 2})
    assert failed["status"] == "failed"
    assert "did not finish" in failed["detail"]


def test_score_dir_scores_new_results_once_and_reports_errors(tmp_path: Path) -> None:
    out = tmp_path / "out"
    target = {"repo": "ada/app", "number": 1, "sets": ["findings"], "gold": GOLD, "fix": None}
    out.mkdir()
    (out / "targets.jsonl").write_text(json.dumps(target) + "\n")
    path = replay.result_path(out, "normal", "ada/app", 1, 0)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(result(FINDINGS)))
    other = replay.result_path(out, "normal", "ada/app", 99, 0)  # a result with no target is left out
    other.write_text(json.dumps({**result(FINDINGS), "number": 99}))
    m = Matcher('{"matches": [{"gold": 1, "posted": [1]}]}')
    scores = replay.score_dir(m, "small", out)
    assert len(scores) == 1
    assert scores[0]["gold_matched"] == 1
    assert path.with_suffix(".score.json").exists()
    assert len(m.asked) == 1
    again = replay.score_dir(m, "small", out)  # already scored: no new call
    assert len(m.asked) == 1
    assert again[0]["gold_matched"] == 1
    bad = replay.score_dir(Matcher("not json"), "small", out, redo=True)
    assert bad[0]["scored"] is False
    assert "no JSON" in bad[0]["error"]
    assert (
        json.loads(path.with_suffix(".score.json").read_text())["scored"] is True
    )  # an error is not saved over a score


def test_score_dir_scores_in_parallel_and_keeps_the_order(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    rows = []
    for n in range(1, 7):
        rows.append({"repo": "ada/app", "number": n, "sets": ["findings"], "gold": GOLD, "fix": None})
        path = replay.result_path(out, "normal", "ada/app", n, 0)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**result(FINDINGS), "number": n}))
    (out / "targets.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    m = Matcher('{"matches": [{"gold": 1, "posted": [1]}]}')
    seen: list[int] = []
    scores = replay.score_dir(m, "small", out, workers=4, progress=lambda i, n: seen.append(i))
    assert [s["number"] for s in scores] == [1, 2, 3, 4, 5, 6]
    assert all(s["gold_matched"] == 1 for s in scores)
    assert len(m.asked) == 6
    assert seen == [1, 2, 3, 4, 5, 6]
    assert all(
        replay.result_path(out, "normal", "ada/app", n, 0).with_suffix(".score.json").exists() for n in range(1, 7)
    )


def test_score_dir_bulk_submits_everything_at_low_priority_then_collects(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    rows = []
    for n in range(1, 5):
        rows.append({"repo": "ada/app", "number": n, "sets": ["findings"], "gold": GOLD, "fix": None})
        path = replay.result_path(out, "normal", "ada/app", n, 0)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**result(FINDINGS), "number": n}))
    (out / "targets.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))

    class Bulk(Matcher):
        def __init__(self) -> None:
            super().__init__('{"matches": [{"gold": 1, "posted": [1]}]}')
            self.sent: list[llm.LlmRequest] = []
            self.polled: dict[int, int] = {}

        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            raise AssertionError("bulk scoring submits, it does not call")

        def submit_async(self, req: llm.LlmRequest) -> int:
            self.sent.append(req)
            return len(self.sent)

        def poll_async(self, job_id: int) -> llm.LlmResponse | None:
            self.polled[job_id] = self.polled.get(job_id, 0) + 1
            if self.polled[job_id] == 1:
                return None  # not yet
            return llm.LlmResponse(text=self.text)

    m = Bulk()
    scores = replay.score_dir(m, "small", out, workers=2, bulk=True, poll_s=0)
    assert len(m.sent) == 4
    assert {r.priority for r in m.sent} == {"low"}
    assert [s["number"] for s in scores] == [1, 2, 3, 4]
    assert all(s["gold_matched"] == 1 for s in scores)


def _bulk_dir(tmp_path: Path, n: int = 4) -> Path:
    out = tmp_path / "out"
    out.mkdir(parents=True)
    rows = []
    for k in range(1, n + 1):
        rows.append({"repo": "ada/app", "number": k, "sets": ["findings"], "gold": GOLD, "fix": None})
        path = replay.result_path(out, "normal", "ada/app", k, 0)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**result(FINDINGS), "number": k}))
    (out / "targets.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return out


def test_score_dir_bulk_submits_every_job_before_it_polls_any(tmp_path: Path) -> None:
    out = _bulk_dir(tmp_path)
    events: list[str] = []

    class Order(Matcher):
        def submit_async(self, req: llm.LlmRequest) -> int:
            events.append("submit")
            return len(events)

        def poll_async(self, job_id: int) -> llm.LlmResponse | None:
            events.append("poll")
            return llm.LlmResponse(text=self.text)

    replay.score_dir(Order('{"matches": []}'), "small", out, workers=2, bulk=True, poll_s=0)
    assert events[:4] == ["submit"] * 4
    assert "submit" not in events[4:]


def test_one_bad_call_is_that_result_s_error_score_and_the_others_go_on(tmp_path: Path) -> None:
    out = _bulk_dir(tmp_path)

    class Flaky(Matcher):
        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            if "#2" in str(req.messages[0]["content"]) or len(self.asked) == 1:
                self.asked.append("x")
                raise ValueError("a malformed reply")  # e.g. a pydantic error out of the client
            self.asked.append("y")
            return llm.LlmResponse(text=self.text)

    scores = replay.score_dir(Flaky('{"matches": []}'), "small", out, workers=1)
    assert len(scores) == 4
    assert sum(1 for s in scores if s["scored"]) == 3
    assert next(s for s in scores if not s["scored"])["error"] == "a malformed reply"
    assert len(list((out / "normal").glob("*.score.json"))) == 3  # the failed one is not written

    class BadBulk(Matcher):
        def submit_async(self, req: llm.LlmRequest) -> int:
            if len(self.asked) == 0:
                self.asked.append("x")
                raise ValueError("bad submit")
            return 7

        def poll_async(self, job_id: int) -> llm.LlmResponse | None:
            raise llm.LlmError("job lost")

    out2 = _bulk_dir(tmp_path / "b")
    scores = replay.score_dir(BadBulk("{}"), "small", out2, workers=2, bulk=True, poll_s=0)
    assert len(scores) == 4
    assert not any(s["scored"] for s in scores)
    assert {s["error"] for s in scores} == {"bad submit", "job lost"}


def test_bulk_job_ids_are_kept_while_collecting_and_a_stalled_job_gives_up(tmp_path: Path) -> None:
    out = _bulk_dir(tmp_path, 2)
    seen: list[dict[str, int]] = []

    class Stall(Matcher):
        def submit_async(self, req: llm.LlmRequest) -> int:
            return 100 + len(self.asked) + (self.asked.append("s") or 0)

        def poll_async(self, job_id: int) -> llm.LlmResponse | None:
            seen.append(json.loads((out / "score-jobs.json").read_text()))
            return None  # never answers

    scores = replay.score_dir(Stall("{}"), "small", out, bulk=True, poll_s=0, wait_s=0)
    assert not any(s["scored"] for s in scores)
    assert all("no answer from job" in s["error"] for s in scores)
    assert len(seen[0]) == 2  # both ids were on disk before the first poll
    assert not (out / "score-jobs.json").exists()  # and are dropped at the end: the next run asks again

    class Resume(Matcher):
        def submit_async(self, req: llm.LlmRequest) -> int:
            raise AssertionError("a job that was already submitted is followed, not submitted again")

        def poll_async(self, job_id: int) -> llm.LlmResponse | None:
            return llm.LlmResponse(text=self.text)

    sp = [replay.result_path(out, "normal", "ada/app", k, 0).with_suffix(".score.json") for k in (1, 2)]
    (out / "score-jobs.json").write_text(json.dumps({str(sp[0]): 5, str(sp[1]): 6}))
    done = replay.score_dir(Resume('{"matches": []}'), "small", out, bulk=True, poll_s=0)
    assert all(s["scored"] for s in done)


def test_store_results_keeps_replays_and_scores_in_the_database_once(tmp_path: Path, db_session: Session) -> None:
    out = tmp_path / "out"
    path = replay.result_path(out, "normal", "ada/app", 1, 0)
    path.parent.mkdir(parents=True)
    row = {**result(FINDINGS), "arm": {"name": "normal", "model": "small"}, "head": "a" * 40, "version": "r1"}
    row["started"], row["finished"] = "2026-12-11T10:00:00+00:00", "2026-12-11T10:05:00+00:00"
    path.write_text(json.dumps(row))
    failed = replay.result_path(out, "extended", "ada/app", 1, 0)
    failed.parent.mkdir(parents=True)
    failed.write_text(json.dumps({**result([], status="failed", arm="extended"), "detail": "boom"}))
    assert replay.store_results(db_session, out) == 2
    assert replay.store_results(db_session, out) == 0  # nothing new: nothing changed
    assert replay.stored_scores(db_session) == []
    path.with_suffix(".score.json").write_text(json.dumps({"scored": True, "arm": "normal", "gold": 2}))
    assert replay.store_results(db_session, out, scorer="small") == 1
    assert replay.stored_scores(db_session) == [{"scored": True, "arm": "normal", "gold": 2}]
    path.write_text(json.dumps({**row, "status": "skipped"}))  # a changed result keeps the stored score
    assert replay.store_results(db_session, out) == 1
    got = {r["arm"]["name"]: r for r in replay.stored_results(db_session)}
    assert got["normal"]["status"] == "skipped"
    assert got["normal"]["score"]["gold"] == 2
    assert got["normal"]["finished"] == "2026-12-11T10:05:00+00:00"
    assert got["extended"]["detail"] == "boom"
    assert [r["arm"]["name"] for r in replay.stored_results(db_session, "extended")] == ["extended"]


def test_job_dir_names_one_replay_and_a_given_scratch_folder_is_kept(tmp_path: Path) -> None:
    d = replay.job_dir(tmp_path, "normal", "ada/app", 7, 1)
    assert d == tmp_path / "work" / "normal" / "ada_app__7__r1"
    assert replay.job_dir(tmp_path, "extended", "ada/app", 7, 1) != d
