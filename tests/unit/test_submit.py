"""Queueing authoring on the service (`POST /api/authoring`, `strata-agent submit`) and the worker's parallel slots."""

import json
import threading
from contextlib import nullcontext
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy.orm import Session

from strataagent import cli, service, worker
from strataagent.authoring import submit


def _queued(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    class Run:
        id = 7

    def fake(_s: Any, kind: Any, brief: dict[str, Any], **kw: Any) -> tuple[Any, None]:
        seen.update(kw, kind=kind.name, brief=brief)
        return Run(), None

    monkeypatch.setattr(submit.runner, "queue_authoring", fake)

    def get_run(_s: Any, run_id: int) -> int:
        return run_id

    monkeypatch.setattr(submit.store, "get_run", get_run)
    monkeypatch.setenv("FLASHTAP_URL", "http://flashtap.test")
    return seen


def test_submit_takes_the_services_flashtap_and_ignores_the_callers(monkeypatch: pytest.MonkeyPatch):
    seen = _queued(monkeypatch)
    body = submit.SubmitIn(
        kind="round_template",
        brief={"template_id": "t", "flashtap_url": "http://evil.test", "_x": 1},
        models={"author": "a"},
        max_minutes=2,
    )
    assert submit.submit(cast(Session, None), body) == 7
    assert seen["brief"] == {"template_id": "t", "_flashtap_url": "http://flashtap.test"}
    assert seen["models"]["author"] == "a"
    assert set(seen["models"]) >= {"author", "review", "sanity"}
    assert seen["max_seconds"] == 120


def test_submit_without_a_draft_names_no_flashtap(monkeypatch: pytest.MonkeyPatch):
    seen = _queued(monkeypatch)
    submit.submit(cast(Session, None), submit.SubmitIn(kind="round_template", brief={}, draft=False, version="live"))
    assert seen["brief"] == {"_flashtap_url": "", "base_version": "live"}


def test_slots_drive_side_by_side_and_take_no_more_than_their_size():
    started = threading.Barrier(3, timeout=10)
    release = threading.Event()
    driven: list[int] = []

    def drive(_s: Session, run_id: int) -> None:
        driven.append(run_id)
        started.wait()
        release.wait(10)

    slots = worker.Slots(2, lambda: nullcontext(cast(Session, None)), drive)
    assert slots.offer(1)
    assert not slots.offer(1)
    assert slots.offer(2)
    assert not slots.offer(3)
    started.wait()
    assert slots.busy() == {1, 2}
    release.set()
    slots.close()
    assert slots.busy() == set()
    assert sorted(driven) == [1, 2]


def test_a_failed_drive_frees_its_slot():
    def drive(_s: Session, _run_id: int) -> None:
        raise RuntimeError("boom")

    slots = worker.Slots(1, lambda: nullcontext(cast(Session, None)), drive)
    assert slots.offer(1)
    slots.close()
    assert slots.busy() == set()


def test_the_submit_command_posts_the_brief_and_waits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    calls: list[tuple[str, dict[str, object] | None]] = []

    def call(url: str, body: dict[str, object] | None = None) -> dict[str, Any]:
        calls.append((url, body))
        run = {"id": 7, "status": "queued" if body is not None else "done", "model": "m"}
        return run if body is not None else {"run": run}

    monkeypatch.setattr(service, "call", call)
    brief = tmp_path / "brief.json"
    brief.write_text(json.dumps({"template_id": "t"}), encoding="utf-8")
    argv = ["submit", "round_template", str(brief), "--url", "http://svc/", "--wait", "--poll-s", "0"]
    assert cli.main(argv) == 0
    assert [url for url, _ in calls] == ["http://svc/api/authoring", "http://svc/api/runs/7"]
    assert calls[0][1] is not None
    assert calls[0][1]["brief"] == {"template_id": "t"}
    assert "run #7 done" in capsys.readouterr().out


def test_the_service_address_must_be_http():
    with pytest.raises(service.ServiceError):
        service.call("file:///etc/passwd")
