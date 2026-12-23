import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from sqlalchemy.orm import Session

from strataagent import llm
from strataagent.models import RdAnalysis, RdEmbedding, RdHint
from strataagent.reviewdata import cli, hints, replay, studystore


def vec(*xs: float) -> np.ndarray:
    return np.array(xs, dtype=np.float32)


def test_vectors_round_trip_and_a_rerun_changes_nothing(db_session: Session) -> None:
    emb = hints.Embeddings(
        prs={("o/r", 1): vec(1, 0, 0)},
        gold={("o/r", 1): [({"item_id": 7, "text": "x"}, vec(0, 1, 0))]},
    )
    intents = {("o/r", 1): vec(0, 0, 1)}
    assert studystore.save_embeddings(db_session, emb, intents, "bge-m3") == {"diff": 1, "intent": 1, "finding": 1}
    db_session.commit()
    assert studystore.save_embeddings(db_session, emb, intents, "bge-m3") == {"diff": 0, "intent": 0, "finding": 0}
    targets = {("o/r", 1): {"gold": [{"item_id": 7, "text": "x", "severity": "high"}]}}
    got, got_intents = studystore.load_embeddings(db_session, "bge-m3", targets)
    assert np.allclose(got.prs[("o/r", 1)], vec(1, 0, 0))
    assert got.gold[("o/r", 1)][0][0]["text"] == "x"  # whole gold rows, so hints can be written from the stored vectors
    assert studystore.load_embeddings(db_session, "bge-m3", {})[0].prs == {}
    assert np.allclose(got_intents[("o/r", 1)], vec(0, 0, 1))
    assert studystore.load_embeddings(db_session, "other", targets)[0].prs == {}
    changed = hints.Embeddings(prs={("o/r", 1): vec(0.5, 0.5, 0)}, gold={})
    assert studystore.save_embeddings(db_session, changed, {}, "bge-m3")["diff"] == 1  # a changed vector is updated
    assert db_session.query(RdEmbedding).count() == 3


def test_hint_files_are_stored_once_and_updated_when_they_change(db_session: Session, tmp_path: Path) -> None:
    p = hints.hint_path(tmp_path, "similar", "o/some__repo", 5)
    p.parent.mkdir(parents=True)
    p.write_text("first")
    (p.parent / "notes.txt").write_text("not a hint")
    assert studystore.save_hints(db_session, tmp_path) == {"similar": 1, "themes": 0}
    db_session.commit()
    assert studystore.save_hints(db_session, tmp_path) == {"similar": 0, "themes": 0}
    p.write_text("second")
    assert studystore.save_hints(db_session, tmp_path)["similar"] == 1
    row = db_session.query(RdHint).one()
    assert (row.repo, row.number, row.text) == ("o/some__repo", 5, "second")
    assert row.sha == replay.hint_sha("second")


def test_an_analysis_is_added_and_never_overwritten(db_session: Session) -> None:
    studystore.save_analysis(db_session, "router-2026-12-14", "router", "report", {"gold": "high"}, {"f1": 0.05})
    db_session.commit()
    row = db_session.query(RdAnalysis).one()
    assert json.loads(row.params_json) == {"gold": "high"}
    assert json.loads(row.result_json) == {"f1": 0.05}
    with pytest.raises(ValueError, match="already stored"):
        studystore.save_analysis(db_session, "router-2026-12-14", "router", "again", {})


def test_the_store_commands(
    db_session: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.unit.test_review_data_cli import _Same

    monkeypatch.setattr(cli.db, "session", lambda: _Same(db_session))
    out = tmp_path / "out"
    p = hints.hint_path(out, "themes", "o/r", 2)
    p.parent.mkdir(parents=True)
    p.write_text("rules")
    args = argparse.Namespace(out_dir=str(out), repos_dir=None)
    assert cli.cmd_store_hints(args) == 0
    assert "themes: 1 stored" in capsys.readouterr().out
    report = tmp_path / "r.txt"
    report.write_text("the report")
    res = tmp_path / "r.json"
    res.write_text('{"a": 1}')
    a = argparse.Namespace(name="n1", kind="other", file=str(report), param=["x=1"], result=str(res))
    assert cli.cmd_store_analysis(a) == 0
    assert "stored analysis n1" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.cmd_store_analysis(argparse.Namespace(name="n1", kind="other", file=str(report), param=None, result=None))
    with pytest.raises(SystemExit):
        cli.cmd_store_analysis(
            argparse.Namespace(name="n2", kind="other", file=str(report), param=["bad"], result=None)
        )


def test_store_embeddings_embeds_the_targets_and_keeps_the_vectors(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.unit.test_review_data_cli import _Same
    from tests.unit.test_review_golden import item, pr

    monkeypatch.setattr(cli.db, "session", lambda: _Same(db_session))
    p = pr(db_session, 1)
    item(db_session, p, 1, "codex", "finding", resolved=True, body="the lock is taken twice")
    db_session.commit()
    out = tmp_path / "out"
    out.mkdir()
    (out / "targets.jsonl").write_text(
        json.dumps({"repo": p.repo, "number": p.number, "gold": [{"item_id": 1, "severity": "high", "text": "t"}]})
        + "\n"
    )

    def fake(model: str, base_url: str | None = None) -> Any:
        return lambda texts: np.ones((len(texts), 3), dtype=np.float32)

    monkeypatch.setattr(hints, "strata_embedder", fake)
    args = argparse.Namespace(out_dir=str(out), repos_dir=None, embed_model="bge-m3")
    assert cli.cmd_store_embeddings(args) == 0
    assert "intent: 1" in capsys.readouterr().out
    rows = {(r.kind, r.ref): r for r in db_session.query(RdEmbedding)}
    assert set(rows) == {("diff", ""), ("intent", ""), ("finding", "1")}
    assert all(r.model == "bge-m3" and r.dim == 3 and len(r.vector) == 12 for r in rows.values())
    assert np.allclose(studystore.unpack(rows[("finding", "1")].vector), 1 / 3**0.5)  # unit length
    with pytest.raises(SystemExit):
        cli.cmd_store_embeddings(argparse.Namespace(out_dir=str(tmp_path / "none"), repos_dir=None, embed_model="m"))


def test_stored_hints_and_analyses_can_be_read_back(db_session: Session, tmp_path: Path) -> None:
    p = hints.hint_path(tmp_path, "themes", "o/r", 3)
    p.parent.mkdir(parents=True)
    p.write_text("rules")
    studystore.save_hints(db_session, tmp_path)
    studystore.save_analysis(db_session, "a", "other", "rep", {})
    db_session.commit()
    assert studystore.load_hints(db_session) == {("o/r", 3, "themes"): "rules"}
    assert studystore.load_hints(db_session, "similar") == {}
    found = studystore.load_analysis(db_session, "a")
    assert found is not None
    assert found.report == "rep"
    assert studystore.load_analysis(db_session, "b") is None


def test_replay_hints_can_use_the_stored_vectors_and_store_hints_needs_hint_files(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.unit.test_review_data_cli import FakeGh, _labelled_store, _replay_args, _Same
    from tests.unit.test_review_data_cli import Model as _Model

    monkeypatch.setattr(cli.db, "session", lambda: _Same(db_session))
    monkeypatch.setattr(llm, "StrataModelsClient", lambda *a, **k: _Model())
    monkeypatch.setattr(cli, "ReviewGitHub", lambda **_: FakeGh())
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    _labelled_store(db_session)
    assert cli.cmd_replay(_replay_args(tmp_path, dry_run=True)) == 0
    out = tmp_path / "out"
    calls: list[int] = []

    def fake(model: str, base_url: str | None = None) -> Any:
        def run(texts: list[str]) -> np.ndarray:
            calls.append(len(texts))
            return np.ones((len(texts), 3), dtype=np.float32)

        return run

    monkeypatch.setattr(hints, "strata_embedder", fake)
    store = argparse.Namespace(out_dir=str(out), repos_dir=None, embed_model="bge-m3")
    assert cli.cmd_store_embeddings(store) == 0
    calls.clear()
    args = argparse.Namespace(
        out_dir=str(out), repos_dir=None, model="small", kind=None, embed_model="bge-m3", stored_embeddings=True
    )
    assert cli.cmd_replay_hints(args) == 0
    assert calls == []  # nothing was embedded again
    assert "using the 2 stored diff vectors" in capsys.readouterr().out
    other = argparse.Namespace(**{**vars(args), "embed_model": "other-model"})
    assert cli.cmd_replay_hints(other) == 0
    assert calls  # another model has no stored vectors: they are made again
    with pytest.raises(SystemExit, match="no hint files"):
        cli.cmd_store_hints(argparse.Namespace(out_dir=str(tmp_path / "nowhere"), repos_dir=None))
