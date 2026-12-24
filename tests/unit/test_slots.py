"""The worker's agent slots: one process each, counted by locks that outlive the worker."""

import sys
import time
from pathlib import Path

import pytest

from strataagent import slots

if sys.platform == "win32":  # the worker's slots are file locks
    pytest.skip("slots need POSIX file locks", allow_module_level=True)


def _sleeper(marker: Path) -> list[str]:
    return [
        sys.executable,
        "-c",
        f"import time, pathlib\nwhile not pathlib.Path({str(marker)!r}).exists(): time.sleep(0.02)",
    ]


def _until_free(pool: slots.Slots, free: int) -> None:
    end = time.monotonic() + 20
    while pool.free() != free:
        assert time.monotonic() < end, pool.held()
        time.sleep(0.02)


def test_reviews_fill_the_free_slots_and_a_new_worker_still_counts_them(tmp_path: Path):
    stop = tmp_path / "stop"
    pool = slots.Slots(2, tmp_path / "slots", _sleeper(stop))
    assert pool.offer_reviews(waiting=5, claimed=0) == 2
    assert pool.held() == ["review", "review"]
    assert not pool.offer(7)
    restarted = slots.Slots(2, tmp_path / "slots", _sleeper(stop))
    assert restarted.free() == 0
    stop.touch()
    _until_free(restarted, 2)


def test_a_review_job_that_has_not_claimed_yet_is_not_started_twice(tmp_path: Path):
    stop = tmp_path / "stop"
    pool = slots.Slots(3, tmp_path / "slots", _sleeper(stop))
    assert pool.offer_reviews(waiting=1, claimed=0) == 1
    assert pool.offer_reviews(waiting=1, claimed=0) == 0
    assert pool.offer_reviews(waiting=1, claimed=1) == 1
    stop.touch()
    _until_free(pool, 3)


def test_no_review_command_leaves_the_queue_alone(tmp_path: Path):
    assert slots.Slots(2, tmp_path).offer_reviews(waiting=3, claimed=0) == 0


def test_a_run_takes_one_slot_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    stop = tmp_path / "stop"
    command = _sleeper(stop)
    real = slots.subprocess.Popen

    def popen(_args: list[str], **kw: object) -> object:
        return real(command, pass_fds=kw["pass_fds"])  # pyright: ignore[reportArgumentType, reportCallIssue]

    monkeypatch.setattr(slots.subprocess, "Popen", popen)
    pool = slots.Slots(2, tmp_path / "slots")
    assert pool.offer(7)
    assert not pool.offer(7)
    assert pool.busy() == {7}
    stop.touch()
    _until_free(pool, 2)
