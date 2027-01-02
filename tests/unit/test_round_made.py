"""Reviewing the rounds Flashtap made overnight (roundreview/made.py): which rounds are asked for, the kit of exactly
those rounds, and the findings handed back. Flashtap is a real local server; the kit and the review, which need a
Flashtap checkout and a model, are passed in (tests/unit/test_round_review.py runs the review itself)."""

import json
import subprocess
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from strataagent import cli, db
from strataagent.authoring.kinds import round_template as rt
from strataagent.roundreview import findings as fnd
from strataagent.roundreview import harness as rr
from strataagent.roundreview import made
from tests.unit.test_round_triage import _finding, _review_res, _spec  # pyright: ignore[reportPrivateUsage]

DUE = [
    {
        "template_id": "few",
        "version": 2,
        "rounds": [{"level": 0, "seed": 5}],
        "rounds_arg": "0:5",
    },
    {
        "template_id": "many",
        "version": 1,
        "rounds": [{"level": 0, "seed": 11}, {"level": 1, "seed": 12}],
        "rounds_arg": "0:11,1:12",
    },
    {"template_id": "gone", "version": 9, "rounds": [{"level": 0, "seed": 1}], "rounds_arg": "0:1"},
]


@contextmanager
def _flashtap(due: Any = None) -> Generator[tuple[str, list[dict[str, Any]]]]:
    seen: list[dict[str, Any]] = []
    waiting = DUE if due is None else due

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, payload: Any) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            seen.append({"method": "GET", "path": self.path})
            if self.path == "/api/v1/made/reviews/due":
                self._send(200, waiting)
            elif self.path in ("/api/v1/templates/few/versions", "/api/v1/templates/many/versions"):
                tid = self.path.split("/")[4]
                self._send(200, [{"version": 1, "spec": _spec(tid)}, {"version": 2, "spec": _spec(tid)}, "junk"])
            elif self.path == "/api/v1/templates/gone/versions":
                self._send(200, [{"version": 1, "spec": _spec("gone")}])
            else:
                self._send(404, {"detail": "not found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else None
            seen.append({"method": "POST", "path": self.path, "body": body})
            if self.path == "/api/v1/made/reviews":
                self._send(200, {"clean": 1, "minor": 0, "major": 1, "unknown": 0, "dropped": {}})
            else:
                self._send(404, {"detail": "not found"})

        def log_message(self, format: str, *args: Any) -> None:
            del format, args

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}", seen
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


def _fakes(
    kits: list[tuple[str, int, str]], *, unfinished: str = "", issues: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    runs = iter(range(1, 20))

    def kit(tid: str, version: int, _spec: Any, rounds_arg: str, out: Path) -> tuple[Path, list[dict[str, Any]]]:
        kits.append((tid, version, rounds_arg))
        (out / tid).mkdir(parents=True)
        return out / tid, issues or []

    def review(_s: Session, kit_dir: Path, **kw: Any) -> rr.RoundReviewResult:
        assert "very rounds made for play" in kw["extra_notes"][0]
        if kit_dir.name == unfinished:
            return _review_res(next(runs), summary="", cost=0.2)
        found = [fnd.Finding.model_validate({**_finding("major", "ambiguous"), "round": "many-L1-s12"})]
        res = _review_res(next(runs), findings=found if kit_dir.name == "many" else [], cost=0.2)
        res.solver_disagreed = ["many-L1-s12"] if kit_dir.name == "many" else []
        res.not_looked = ["The second model could not look at many-L1-s12: busy"] if kit_dir.name == "many" else []
        return res

    return {"kit_fn": kit, "review_fn": review}


def test_each_template_is_reviewed_on_a_kit_of_its_made_rounds_and_the_findings_go_back(db_session: Session) -> None:
    kits: list[tuple[str, int, str]] = []
    issue = {"round": "many-L0-s11", "severity": "error", "code": "TILE_OVERLAP", "message": "Two tiles overlap."}
    with _flashtap() as (base, seen):
        out = made.review_made(db_session, made.MadeBatchIn(flashtap_url=base), **_fakes(kits, issues=[issue]))
    assert kits == [("many", 1, "0:11,1:12"), ("few", 2, "0:5")]  # most rounds first; `gone` has no such version
    assert out.waiting == 3
    many, few, gone = out.reviews
    assert (many.posted, many.rounds, many.findings, many.run_id) == (True, 2, 2, 1)
    assert many.flashtap["major"] == 1
    assert (few.posted, few.findings) == (True, 1)  # the render check is a finding too
    # Nobody could read its rounds: handed back as a major finding, so Flashtap withdraws them.
    assert (gone.posted, gone.error, gone.findings) == (True, "", 1)
    assert gone.unreviewed == "RuntimeError: Flashtap has no spec for gone@9."
    assert out.spent_usd == pytest.approx(0.4)
    posts = [x["body"] for x in seen if x["method"] == "POST"]
    assert [p[0]["template_id"] for p in posts] == ["many", "few", "gone"]
    (finding,) = posts[2][0]["findings"]
    assert (finding["round"], finding["severity"], finding["category"]) == ("kind", "major", "unreviewed")
    assert "no spec for gone@9" in finding["body"]
    assert posts[2][0]["rounds"] == [{"level": 0, "seed": 1}]
    sent = posts[0][0]
    assert sent["rounds"] == [{"level": 0, "seed": 11}, {"level": 1, "seed": 12}]
    assert (sent["version"], sent["run_id"], sent["solver_disagreed"]) == (1, 1, ["many-L1-s12"])
    assert [(f["round"], f["severity"], f["category"]) for f in sent["findings"]] == [
        ("many-L1-s12", "major", "ambiguous"),
        ("many-L0-s11", "major", "visual"),
    ]
    assert made.render_findings([{"severity": "warning", "message": "m"}])[0] | {"body": ""} == {
        "round": "kind",
        "severity": "minor",
        "category": "visual",
        "title": "Render check: RENDER_ISSUE",
        "body": "",
        "evidence": "review-shots.mjs render check",
    }


def test_an_unfinished_review_is_a_major_finding_and_a_spent_budget_stops_the_run(db_session: Session) -> None:
    kits: list[tuple[str, int, str]] = []
    with _flashtap() as (base, seen):
        out = made.review_made(
            db_session,
            made.MadeBatchIn(flashtap_url=base, max_cost_usd=0.2, limit=2),
            **_fakes(kits, unfinished="many"),
        )
        (post,) = [x["body"][0] for x in seen if x["method"] == "POST"]
    assert (post["template_id"], post["run_id"]) == ("many", 1)
    assert [(f["severity"], f["body"]) for f in post["findings"]] == [("major", "the review did not finish")]
    many, few = out.reviews
    assert (many.unreviewed, many.error) == ("the review did not finish", "")
    assert few.error == "not reviewed: the run's budget was spent"
    assert (out.stopped_reason, kits) == ("budget_cap", [("many", 1, "0:11,1:12")])
    with _flashtap(due={"detail": "no"}) as (base, _), pytest.raises(RuntimeError, match="did not answer"):
        made.review_made(db_session, made.MadeBatchIn(flashtap_url=base))


def test_when_no_template_can_be_reviewed_the_run_has_failed_and_the_rounds_stay_due(db_session: Session) -> None:
    def kit(*_a: Any) -> tuple[Path, list[dict[str, Any]]]:
        raise subprocess.TimeoutExpired("flashtap", 600)

    with _flashtap() as (base, seen):
        out = made.review_made(db_session, made.MadeBatchIn(flashtap_url=base), kit_fn=kit)
        assert not [x for x in seen if x["method"] == "POST"]
        assert all("its rounds stay due" in r.error and not r.unreviewed and not r.posted for r in out.reviews)
        alone = made.review_made(db_session, made.MadeBatchIn(flashtap_url=base, limit=1), kit_fn=kit)
    assert [(r.posted, r.error) for r in alone.reviews] == [(True, "")]  # one failure may be the rounds' own


def test_findings_flashtap_does_not_take_are_an_error_of_the_run(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = rt._http_json  # pyright: ignore[reportPrivateUsage]

    def http(method: str, url: str, *a: Any) -> Any:
        return real(method, url.replace("made/reviews", "nowhere") if method == "POST" else url, *a)

    monkeypatch.setattr(rt, "_http_json", http)
    with _flashtap() as (base, _):
        out = made.review_made(db_session, made.MadeBatchIn(flashtap_url=base), **_fakes([]))
    assert all(r.error and not r.posted for r in out.reviews)


def test_a_bad_entry_is_its_own_error_and_the_others_are_still_reviewed(db_session: Session) -> None:
    kits: list[tuple[str, int, str]] = []
    due = [{"version": "x", "rounds": [{"level": 0, "seed": 1}]}, {**DUE[0], "rounds_arg": ""}, DUE[0]]
    with _flashtap(due=due) as (base, seen):
        out = made.review_made(db_session, made.MadeBatchIn(flashtap_url=base), **_fakes(kits))
        assert len([x for x in seen if x["method"] == "POST"]) == 1
    assert kits == [("few", 2, "0:5")]  # never a sample kit for an entry with no rounds named
    assert [bool(r.error) for r in out.reviews].count(True) == 2
    assert [r.posted for r in out.reviews].count(True) == 1


def test_the_kit_command_is_given_the_exact_rounds(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ran: list[tuple[str, ...]] = []

    class Done:
        returncode, stdout, stderr = 0, "", ""

    def fake_cli(*args: str, **_kw: Any) -> Done:
        ran.append(args)
        return Done()

    monkeypatch.setattr(rt, "flashtap_cli", fake_cli)  # the Flashtap checkout: a true external here
    rt.make_kit({"template_id": "many"}, _spec("many"), tmp_path, shots=False, template_ref="many@1", rounds="0:11")
    assert ran[0][-2:] == ("--rounds", "0:11")
    assert ran[0][:4] == ("kinds", "kit", "--template", "many@1")
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(rt, "make_kit", lambda *a, **kw: seen.append(kw) or (tmp_path, []))
    made._default_make_kit("many", 1, _spec("many"), "0:11", tmp_path)  # pyright: ignore[reportPrivateUsage]
    assert (seen[0]["rounds"], seen[0]["template_ref"], seen[0]["shots"]) == ("0:11", "many@1", True)


def test_the_command_and_the_route(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], client: TestClient
) -> None:
    kits: list[tuple[str, int, str]] = []
    fakes = _fakes(kits)
    monkeypatch.setattr(made, "_default_make_kit", fakes["kit_fn"])
    monkeypatch.setattr(made, "_default_review", fakes["review_fn"])

    @contextmanager
    def session() -> Generator[Session]:
        yield db_session

    monkeypatch.setattr(db, "session", session)
    with _flashtap() as (base, _):
        assert cli.main(["round-review", "--made", "--flashtap-url", base, "--limit", "2"]) == 0
        shown = capsys.readouterr().out
        assert "many@1: 2 rounds, 1 findings, $0.2000 (clean 1, minor 0, major 1, unknown 0)" in shown
        assert "templates waiting=3 reviewed=2 could not be reviewed=0" in shown
        assert (
            "could not look at many-L1-s12: busy" in shown
        )  # or a night without the second model looks like any other
        assert cli.main(["round-review", "--made", "--flashtap-url", base]) == 0  # `gone` could not be read
        shown = capsys.readouterr().out
        assert "gone@9: 1 rounds, 1 findings" in shown
        assert "NOT REVIEWED, handed back as major" in shown
        assert "reviewed=2 could not be reviewed=1" in shown
        assert cli.main(["round-review", "--made", "--flashtap-url", base, "--json"]) == 0
        printed = json.loads(capsys.readouterr().out)
        assert printed["waiting"] == 3
        assert printed["reviews"][0]["not_looked"] == ["The second model could not look at many-L1-s12: busy"]
        monkeypatch.setenv("FLASHTAP_URL", base)
        got = client.post("/api/round-review/made", json={"limit": 1})
        assert got.status_code == 200
        assert got.json()["reviews"][0]["template_id"] == "many"
        assert got.json()["reviews"][0]["not_looked"] == ["The second model could not look at many-L1-s12: busy"]
    with pytest.raises(SystemExit, match="Could not reach Flashtap"):
        cli.main(["round-review", "--made", "--flashtap-url", "http://127.0.0.1:9"])
    assert client.post("/api/round-review/made", json={}).status_code == 502
