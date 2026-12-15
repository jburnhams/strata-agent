import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from sqlalchemy.orm import Session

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
    got, got_intents = studystore.load_embeddings(db_session, "bge-m3")
    assert np.allclose(got.prs[("o/r", 1)], vec(1, 0, 0))
    assert got.gold[("o/r", 1)][0][0] == {"item_id": 7}
    assert np.allclose(got_intents[("o/r", 1)], vec(0, 0, 1))
    assert studystore.load_embeddings(db_session, "other")[0].prs == {}
    changed = hints.Embeddings(prs={("o/r", 1): vec(0.5, 0.5, 0)}, gold={})
    assert studystore.save_embeddings(db_session, changed, {}, "bge-m3")["diff"] == 1  # a changed vector is updated
    assert db_session.query(RdEmbedding).count() == 3


def test_hint_files_are_stored_once_and_updated_when_they_change(db_session: Session, tmp_path: Path) -> None:
    p = hints.hint_path(tmp_path, "similar", "o/some-repo", 5)
    p.parent.mkdir(parents=True)
    p.write_text("first")
    assert studystore.save_hints(db_session, tmp_path) == {"similar": 1, "themes": 0}
    db_session.commit()
    assert studystore.save_hints(db_session, tmp_path) == {"similar": 0, "themes": 0}
    p.write_text("second")
    assert studystore.save_hints(db_session, tmp_path)["similar"] == 1
    row = db_session.query(RdHint).one()
    assert (row.repo, row.number, row.text) == ("o/some-repo", 5, "second")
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
    assert db_session.query(RdEmbedding).count() >= 2
    with pytest.raises(SystemExit):
        cli.cmd_store_embeddings(argparse.Namespace(out_dir=str(tmp_path / "none"), repos_dir=None, embed_model="m"))
