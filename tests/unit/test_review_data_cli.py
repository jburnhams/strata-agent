"""The `review-data` commands, run in-process over a real database; GitHub's GraphQL and the model are the externals."""

import argparse
import json
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.models import RdItem, RdPr, RdSync
from strataagent.reviewdata import cli, collect
from tests.unit.test_review_data import FakeGraphQL, node
from tests.unit.test_review_golden import item, pr


class FakeGh:
    token = "t"

    def __init__(self, nodes: list[dict[str, Any]]) -> None:
        self.gql = FakeGraphQL(nodes)

    def _graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        if "diskUsage" in query:
            return {"repository": {"diskUsage": 5, "languages": {"edges": []}, "root": {"entries": []}}}
        return self.gql(query, variables)

    def _pages(self, path: str, params: dict[str, Any], max_items: int = 0) -> list[dict[str, Any]]:
        return [
            {
                "filename": "src/app.py",
                "status": "modified",
                "additions": 2,
                "deletions": 0,
                "changes": 2,
                "patch": "@@ -1 +1,3 @@\n+import json\n+x = 1\n",
            }
        ]

    def owned_repos(self) -> list[dict[str, Any]]:
        return [
            {"full_name": "ada/app", "pushed_at": "2026-12-01"},
            {"full_name": "ada/old", "pushed_at": "2025-01-01", "archived": True},
            {"full_name": "ada/fork", "fork": True},
            {"full_name": "ada/skipme"},
            {"full_name": "bob/other"},
        ]


class Model:
    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        return llm.LlmResponse(
            text='{"cls": "finding", "severity": "low", "category": "style", "valid": "unclear", "findings": 1, "reason": "r"}'
        )

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise NotImplementedError

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        raise NotImplementedError


@pytest.fixture
def gh(monkeypatch: pytest.MonkeyPatch, db_session: Session) -> FakeGh:
    fake = FakeGh([node(1)])
    monkeypatch.setattr(cli, "ReviewGitHub", lambda **_: fake)
    monkeypatch.setattr(cli.db, "session", lambda: _Same(db_session))
    monkeypatch.setattr(cli.llm, "StrataModelsClient", lambda *a, **k: Model())
    return fake


class _Same:
    """Hands the test's own session to the command, which closes nothing."""

    def __init__(self, s: Session) -> None:
        self.s = s

    def __enter__(self) -> Session:
        return self.s

    def __exit__(self, *a: object) -> None:
        return None


def ns(**kw: Any) -> argparse.Namespace:
    base: dict[str, Any] = {
        "repo": ["ada/app"],
        "full": True,
        "model": None,
        "limit": 0,
        "workers": 2,
        "retry_errors": False,
        "fetch_limit": 0,
        "top": 5,
        "json": False,
        "offline": False,
        "spend": 0,
        "recompute": False,
    }
    return argparse.Namespace(**{**base, **kw})


def test_repos_for_expands_owners_keeps_archived_and_drops_forks_and_skips(gh: FakeGh) -> None:
    got = cli.repos_for(gh, ["ada/*", "-ada/skipme", "ada/app", "carol/x"])  # type: ignore[arg-type]
    assert sorted(got) == ["ada/app", "ada/old", "carol/x"]
    assert cli.repos_for(gh, ["ada/app"]) == ["ada/app"]  # type: ignore[arg-type]


def test_update_collects_fetches_judges_and_recomputes(
    gh: FakeGh, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.cmd_update(ns()) == 0
    out = capsys.readouterr().out
    assert "collected 1 pull requests" in out
    assert "fetched patches for 1" in out
    assert "judged" in out
    pr = db_session.scalars(select(RdPr)).one()
    assert pr.files_fetched
    feat = json.loads(pr.features_json)
    assert feat["n_import_added"] == 1
    assert "history" in feat["groups"]
    assert "repo" in feat["groups"]
    assert {i.cls for i in db_session.scalars(select(RdItem))} >= {"finding", "skipped"}


def test_collect_survives_an_unreadable_repository(
    gh: FakeGh, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(cli.collect, "collect_repo", broken)
    assert cli.cmd_collect(ns()) == 0
    assert "ada/app: failed: RuntimeError: boom" in capsys.readouterr().err


def test_stats_prints_and_dumps_json(gh: FakeGh, db_session: Session, capsys: pytest.CaptureFixture[str]) -> None:
    cli.cmd_update(ns())
    capsys.readouterr()
    assert cli.cmd_stats(ns()) == 0
    text = capsys.readouterr().out
    assert "1 pull requests" in text
    assert "findings by reviewer:" in text
    assert cli.cmd_stats(ns(json=True)) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["pull_requests"] == 1
    assert data["by_class"]["finding"] == 1


def test_features_offline_recompute_needs_no_github(
    gh: FakeGh, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    collect.collect_repo(db_session, gh.gql, "ada/app")
    assert cli.cmd_features(ns(offline=True, recompute=True)) == 0
    assert "fetched patches for 0 pull requests; computed features for 1" in capsys.readouterr().out


def test_features_without_a_token_exits(gh: FakeGh) -> None:
    gh.token = ""
    with pytest.raises(SystemExit):
        cli.cmd_features(ns())
    with pytest.raises(SystemExit):
        cli.cmd_collect(ns())


def test_parser_registers_the_commands() -> None:
    p = argparse.ArgumentParser()
    cli.add_parser(p.add_subparsers(dest="cmd"))
    a = p.parse_args(["review-data", "features", "--offline", "--recompute"])
    assert a.fn is cli.cmd_features
    assert a.offline
    assert a.recompute
    assert p.parse_args(["review-data", "update", "--repo", "a/b", "--fetch-limit", "3"]).fetch_limit == 3


def test_budget_left_reads_the_graphql_allowance_and_trusts_when_unknown() -> None:
    class G:
        def __init__(self, left: Any) -> None:
            self.left = left

        def _get_json(self, path: str) -> Any:
            if self.left == "boom":
                raise RuntimeError("down")
            return {"resources": {"graphql": {"remaining": self.left}}}

    assert cli.budget_left(G(5000)) is True  # type: ignore[arg-type]
    capped = G(5000)
    assert cli.budget_left(capped, 300) is True  # type: ignore[arg-type]
    capped.left = 4600  # 400 spent since the first look, over the 300 cap
    assert cli.budget_left(capped, 300) is False  # type: ignore[arg-type]
    assert cli.budget_left(capped, 0) is True  # type: ignore[arg-type]  # no cap
    assert cli.budget_left(G(cli.RESERVE)) is False  # type: ignore[arg-type]
    assert cli.budget_left(G(None)) is True  # type: ignore[arg-type]
    assert cli.budget_left(G("boom")) is True  # type: ignore[arg-type]


def test_collect_stops_without_a_watermark_when_the_allowance_runs_out(
    gh: FakeGh, db_session: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def spent(_gh: Any, _spend: int = 0) -> bool:
        return False

    monkeypatch.setattr(cli, "budget_left", spent)
    assert cli.cmd_collect(ns()) == 0
    assert "allowance is nearly spent" in capsys.readouterr().err
    assert db_session.scalars(select(RdPr)).all() == []
    s = collect.collect_repo(db_session, gh._graphql, "ada/app", full=True, ok=lambda: False)  # type: ignore[arg-type]
    assert s.prs == 0
    assert db_session.scalars(select(RdSync)).all() == []  # no watermark: the next run walks it again


def test_a_rate_limit_error_ends_the_run_instead_of_hammering(
    gh: FakeGh, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[str] = []

    def limited(_s: Any, _g: Any, repo: str, **_k: Any) -> Any:
        calls.append(repo)
        raise RuntimeError("GitHub GraphQL error: [{'type': 'RATE_LIMIT'}]")

    monkeypatch.setattr(cli.collect, "collect_repo", limited)
    assert cli.cmd_collect(ns(repo=["ada/app", "ada/other"])) == 0
    assert calls == ["ada/app"]


def test_golden_prints_a_summary_and_writes_lines(
    gh: FakeGh, db_session: Session, tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.cmd_update(ns())
    capsys.readouterr()
    out = tmp_path / "labels.jsonl"
    assert cli.cmd_golden(argparse.Namespace(repo=None, out=str(out), top=5, json=False)) == 0
    text = capsys.readouterr().out
    assert "labels g2:" in text
    assert "gold findings:" in text
    assert out.read_text().count("\n") >= 1
    assert cli.cmd_golden(argparse.Namespace(repo=["ada/app"], out=None, top=5, json=True)) == 0
    assert json.loads(capsys.readouterr().out)["version"] == "g2"


def _replay_args(tmp_path: Any, **kw: Any) -> argparse.Namespace:
    base: dict[str, Any] = {
        "arm": ["normal"],
        "large": False,
        "min_gold": 0,
        "prs": None,
        "only_hinted": False,
        "set": None,
        "repo": None,
        "limit": 0,
        "seed": 7,
        "repeats": 1,
        "workers": 2,
        "dry_run": False,
        "out_dir": str(tmp_path / "out"),
        "repos_dir": None,
        "model": "small",
    }
    return argparse.Namespace(**{**base, **kw})


def _labelled_store(db_session: Session) -> None:
    from tests.unit.test_review_golden import item, pr

    for n in (1, 2):
        p = pr(db_session, n)
        item(db_session, p, n, "codex", "finding", resolved=True, body="the lock is taken twice")
    db_session.commit()


def test_replay_writes_targets_and_runs_one_subprocess_per_missing_result(
    gh: FakeGh, db_session: Session, tmp_path: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import subprocess

    _labelled_store(db_session)
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    assert cli.cmd_replay(_replay_args(tmp_path, dry_run=True)) == 0
    assert "2 pull requests, 2 replays to run" in capsys.readouterr().out
    targets = [json.loads(line) for line in (tmp_path / "out" / "targets.jsonl").read_text().splitlines()]
    assert {t["number"] for t in targets} == {1, 2}
    assert targets[0]["gold"][0]["text"] == "the lock is taken twice"

    ran: list[list[str]] = []
    homes: list[dict[str, str]] = []

    def fake_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        ran.append(cmd)
        homes.append(kw["env"])
        number = cmd[cmd.index("--number") + 1]
        if number == "2":
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        from strataagent.reviewdata import replay

        path = replay.result_path(tmp_path / "out", "normal", "ada/app", 1, 0)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"status": "done", "repo": "ada/app", "number": 1, "repeat": 0, "arm": {"name": "normal"}})
        )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    monkeypatch.setenv("STRATA_DB_LIVE", "1")
    assert cli.cmd_replay(_replay_args(tmp_path)) == 0
    assert len(ran) == 2
    from strataagent.reviewdata import replay as _replay

    assert [r["status"] for r in _replay.stored_results(db_session)] == ["done"]  # kept in the database
    assert not _replay.job_dir(
        tmp_path / "out", "normal", "ada/app", 1, 0
    ).exists()  # finished: its working folder is gone
    assert _replay.job_dir(
        tmp_path / "out", "normal", "ada/app", 2, 0
    ).exists()  # failed: kept, a rerun carries on from it
    assert all("STRATA_DB_LIVE" not in e for e in homes)  # a replay never sees the live database
    assert all(e["STRATA_AGENT_HOME"] for e in homes)
    captured = capsys.readouterr()
    assert "#2 [normal] failed: boom" in captured.err
    ran.clear()
    assert cli.cmd_replay(_replay_args(tmp_path)) == 0
    assert len(ran) == 1  # the finished result is not redone, the failed one is tried again


def test_replay_refuses_an_unknown_arm_and_a_missing_token(
    gh: FakeGh, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    with pytest.raises(SystemExit, match="unknown arm"):
        cli.cmd_replay(_replay_args(tmp_path, arm=["nope"]))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="token"):
        cli.cmd_replay(_replay_args(tmp_path))


def test_replay_one_refuses_the_live_database_and_otherwise_writes_the_row(
    gh: FakeGh, db_session: Session, tmp_path: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = argparse.Namespace(
        arm="normal", repo="ada/app", number=1, repeat=0, out_dir=str(tmp_path / "out"), repos_dir=None, model="small"
    )
    monkeypatch.setenv("STRATA_DB_LIVE", "1")
    with pytest.raises(SystemExit, match="live database"):
        cli.cmd_replay_one(args)
    monkeypatch.delenv("STRATA_DB_LIVE")
    monkeypatch.setattr(cli, "ReviewGitHub", lambda *a, **k: object())
    seen: dict[str, Any] = {}

    def fake_run_one(**kw: Any) -> dict[str, Any]:
        seen.update(kw)
        return {"status": "done", "findings": [{}], "detail": ""}

    monkeypatch.setattr(cli.replay, "run_one", fake_run_one)
    assert cli.cmd_replay_one(args) == 0
    assert seen["arm"].name == "normal"
    assert seen["repo"] == "ada/app"
    assert "ada/app#1 [normal] done: 1 finding(s)" in capsys.readouterr().out


def test_replay_score_prints_the_report(
    gh: FakeGh, tmp_path: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from strataagent.reviewdata import replay

    out = tmp_path / "out"
    target = {
        "repo": "ada/app",
        "number": 1,
        "sets": ["findings"],
        "gold": [{"severity": "high", "path": "a", "line": 1, "text": "t"}],
    }
    out.mkdir()
    (out / "targets.jsonl").write_text(json.dumps(target) + "\n")
    path = replay.result_path(out, "normal", "ada/app", 1, 0)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "arm": {"name": "normal"},
                "repo": "ada/app",
                "number": 1,
                "repeat": 0,
                "status": "done",
                "findings": [{"file": "a", "start_line": 1, "message": "m"}],
                "usage": {"cost_usd": 0.1, "turns": 5},
            }
        )
    )
    monkeypatch.setattr(
        cli.llm,
        "StrataModelsClient",
        lambda *a, **k: type(
            "M",
            (),
            {"complete": lambda self, req: cli.llm.LlmResponse(text='{"matches": [{"gold": 0, "posted": [0]}]}')},
        )(),
    )
    ns_ = argparse.Namespace(
        out_dir=str(out), repos_dir=None, model=None, arm=None, redo=False, workers=2, bulk=False, json=False
    )
    assert cli.cmd_replay_score(ns_) == 0
    text = capsys.readouterr().out
    assert "normal: 1/1 scored" in text
    assert "recall of gold findings 1.0" in text
    ns_.json = True
    ns_.redo = True
    assert cli.cmd_replay_score(ns_) == 0
    assert json.loads(capsys.readouterr().out)["normal"]["recall"] == 1.0


def test_router_prints_the_experiment_and_refuses_an_empty_folder(
    gh: FakeGh, db_session: Session, tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.unit.test_review_golden import pr
    from tests.unit.test_review_router import synthetic

    args = argparse.Namespace(
        out_dir=str(tmp_path / "none"), features="all", gold="high", folds=3, boot=20, json=False, repos_dir=None
    )
    with pytest.raises(SystemExit, match="no scored replays"):
        cli.cmd_router(args)
    scores, feats = synthetic(4, 10)
    for (repo, number), rec in feats.items():
        p = pr(db_session, number, repo=repo)
        p.features_json = json.dumps(rec)
    db_session.commit()
    out = tmp_path / "out"
    for s in scores:
        d = out / s["arm"]
        d.mkdir(parents=True, exist_ok=True)
        stem = f"{s['repo'].replace('/', '_')}__{s['number']}__r0"
        (d / f"{stem}.json").write_text(
            json.dumps(
                {"arm": {"name": s["arm"]}, "repo": s["repo"], "number": s["number"], "repeat": 0, "status": "done"}
            )
        )
        (d / f"{stem}.score.json").write_text(json.dumps(s))
    args = argparse.Namespace(
        out_dir=str(out), features="all", gold="high", folds=3, boot=20, json=False, repos_dir=None
    )
    assert cli.cmd_router(args) == 0
    text = capsys.readouterr().out
    assert "unseen_repos:" in text
    assert "forward_in_time:" in text
    assert "ridge" in text
    assert "oracle" in text
    args.features, args.json = "cheap", True
    assert cli.cmd_router(args) == 0
    assert "unseen_repos" in json.loads(capsys.readouterr().out)


def test_router_defaults_to_high_gold_and_the_flag_reaches_the_report(
    gh: FakeGh, db_session: Session, tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.unit.test_review_golden import pr
    from tests.unit.test_review_router import synthetic

    top = argparse.ArgumentParser()
    cli.add_parser(top.add_subparsers(dest="cmd"))
    assert top.parse_args(["review-data", "router"]).gold == "high"
    assert top.parse_args(["review-data", "router", "--gold", "all"]).gold == "all"
    scores, feats = synthetic(4, 10)
    for (repo, number), rec in feats.items():
        p = pr(db_session, number, repo=repo)
        p.features_json = json.dumps(rec)
    db_session.commit()
    out = tmp_path / "out"
    for s in scores:
        d = out / s["arm"]
        d.mkdir(parents=True, exist_ok=True)
        stem = f"{s['repo'].replace('/', '_')}__{s['number']}__r0"
        (d / f"{stem}.json").write_text(
            json.dumps(
                {"arm": {"name": s["arm"]}, "repo": s["repo"], "number": s["number"], "repeat": 0, "status": "done"}
            )
        )
        (d / f"{stem}.score.json").write_text(json.dumps(s))
    for gold in ("high", "all"):
        args = top.parse_args(
            ["review-data", "router", "--out-dir", str(out), "--boot", "20", "--folds", "3", "--gold", gold]
        )
        assert cli.cmd_router(args) == 0
        assert f"gold {gold}" in capsys.readouterr().out


def test_replay_prs_file_restricts_the_run_and_reports_the_missing(
    gh: FakeGh, db_session: Session, tmp_path: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _labelled_store(db_session)
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    wanted = tmp_path / "prs.json"
    wanted.write_text(json.dumps([["ada/app", 2], ["ada/app", 99]]))
    assert cli.cmd_replay(_replay_args(tmp_path, dry_run=True, prs=str(wanted))) == 0
    out = capsys.readouterr().out
    assert "1 pull requests, 1 replays to run" in out
    assert "1 of the 2 pull requests" in out  # the one that is not in the store is counted, not dropped silently


def test_replay_only_hinted_runs_the_hint_arms_only_where_a_hint_exists(
    gh: FakeGh, db_session: Session, tmp_path: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from strataagent.reviewdata import hints

    _labelled_store(db_session)
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    hp = hints.hint_path(tmp_path / "out", "similar", "ada/app", 1)
    hp.parent.mkdir(parents=True)
    hp.write_text("an earlier finding")
    args = _replay_args(tmp_path, dry_run=True, arm=["normal-similar"], only_hinted=True)
    assert cli.cmd_replay(args) == 0
    assert "2 pull requests, 1 replays to run" in capsys.readouterr().out


def test_replay_hints_writes_the_hint_files_and_reports_how_many(
    gh: FakeGh, db_session: Session, tmp_path: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import numpy as np

    from strataagent.reviewdata import hints

    _labelled_store(db_session)
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    assert cli.cmd_replay(_replay_args(tmp_path, dry_run=True)) == 0
    seen: list[str] = []

    def fake_embedder(model: str, base_url: str | None = None) -> Any:
        seen.append(model)
        return lambda texts: np.ones((len(texts), 3))

    monkeypatch.setattr(hints, "strata_embedder", fake_embedder)
    args = argparse.Namespace(
        out_dir=str(tmp_path / "out"),
        repos_dir=None,
        model="small",
        kind=None,
        embed_model="bge-m3",
        stored_embeddings=False,
    )
    assert cli.cmd_replay_hints(args) == 0
    assert seen == ["bge-m3"]
    assert "similar:" in capsys.readouterr().out
    assert list((tmp_path / "out" / "hints" / "cache").glob("themes-rules-*.json"))


def test_acted_reads_the_merged_code_and_one_unreadable_pull_request_does_not_stop_the_rest(
    gh: FakeGh, db_session: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    broken, read = pr(db_session, 1), pr(db_session, 2, days=-1)
    broken.files_fetched = read.files_fetched = True
    kw: dict[str, Any] = {"commit_sha": "b" * 40, "original_line": 1, "resolved": True}
    unread = item(db_session, broken, 1, "bot", "finding", **{**kw, "commit_sha": "c" * 40})
    clicked = item(db_session, read, 2, "bot", "finding", **kw)
    db_session.commit()

    def files(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        if variables["p0"].startswith("c"):
            raise RuntimeError("boom")
        blob = {"text": "x = 1\n", "isBinary": False, "isTruncated": False}
        return {"repository": {k: blob for i in range(2) for k in (f"c{i}", f"f{i}")}}

    monkeypatch.setattr(gh, "_graphql", files)
    assert cli.cmd_acted(ns(limit=0)) == 0
    got = capsys.readouterr()
    assert "ada/app#1: RuntimeError: boom" in got.err
    assert "findings looked at: none 1" in got.out
    assert (unread.acted, clicked.acted) == ("", "none")  # the failed one is tried again next time
