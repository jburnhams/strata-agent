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
    assert "labels g1:" in text
    assert "gold findings:" in text
    assert out.read_text().count("\n") >= 1
    assert cli.cmd_golden(argparse.Namespace(repo=["ada/app"], out=None, top=5, json=True)) == 0
    assert json.loads(capsys.readouterr().out)["version"] == "g1"
