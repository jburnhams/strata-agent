import importlib
import json
from pathlib import Path

import pytest

from strataagent import cli, db, store
from strataagent.server import app as server_app


def test_doctor_success_and_missing_module(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch):
    assert cli.main(["doctor"]) == 0
    assert "sqlalchemy" in capsys.readouterr().out

    real_import = importlib.import_module

    def fake_import(name: str):
        if name == "uvicorn":
            raise ImportError("no uvicorn")
        return real_import(name)

    monkeypatch.setattr(importlib, "import_module", fake_import)
    assert cli.main(["doctor"]) == 1
    assert "MISSING  uvicorn" in capsys.readouterr().out


def test_run_runs_trace_and_templates_commands(capsys: pytest.CaptureFixture[str], db_env: str):
    assert cli.main(["runs"]) == 0
    assert "no runs yet" in capsys.readouterr().out
    assert cli.main(["templates"]) == 0
    assert "no templates saved yet" in capsys.readouterr().out

    with db.session() as s:
        store.create_template(s, store.TemplateIn(name="vectorise"))
    assert cli.main(["templates"]) == 0
    assert "vectorise@1" in capsys.readouterr().out
    assert cli.main(["templates", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["name"] == "vectorise"

    assert cli.main(["run", "Vectorise plate 1", "--template", "vectorise"]) == 0
    assert "queued run #1" in capsys.readouterr().out
    assert cli.main(["run", "Adhoc task", "--priority", "high", "--json"]) == 0
    rec = json.loads(capsys.readouterr().out)
    assert (rec["id"], rec["priority"]) == (2, "high")

    assert cli.main(["runs"]) == 0
    assert "#2" in capsys.readouterr().out
    assert cli.main(["runs", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 2

    assert cli.main(["trace", "1"]) == 0
    assert "run_started" in capsys.readouterr().out
    assert cli.main(["transcript", "1"]) == 0
    assert "# Run 1" in capsys.readouterr().out
    with pytest.raises(SystemExit, match=r"no run 999|There is no run 999"):
        cli.main(["transcript", "999"])
    with pytest.raises(SystemExit, match="no run 999"):
        cli.main(["trace", "999"])
    with pytest.raises(SystemExit, match="Enter a task prompt"):
        cli.main(["run", "   "])


def test_set_serve_and_openapi_commands(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    assert cli.main(["set", "default_priority"]) == 0
    assert "default_priority = normal" in capsys.readouterr().out
    assert cli.main(["set", "default_model", "claude-opus"]) == 0
    assert "default_model = claude-opus" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="unknown setting"):
        cli.main(["set", "bad_key", "val"])

    called: list[list[str]] = []
    monkeypatch.setattr(server_app, "main", lambda argv: called.append(argv))
    assert cli.main(["serve", "--host", "0.0.0.0", "--port", "9000"]) == 0
    assert called == [["--host", "0.0.0.0", "--port", "9000"]]

    out = tmp_path / "openapi.json"
    assert cli.main(["openapi", "-o", str(out)]) == 0
    assert '"/api/runs/page"' in out.read_text(encoding="utf8")
