"""The worker's pool of agent slots (docs/authoring.md, "Slots"): every job, whether a queued run or a pull request review,
is a process of its own that holds one of `size` slots for as long as it lives.

A slot is a locked file under the application's home, and the job's process inherits the lock, so the count stays right
when the worker is restarted under jobs that carry on, and frees itself however a job ends."""

import logging
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

log = logging.getLogger(__name__)

REVIEW = "review"


class Slots:
    def __init__(self, size: int, folder: Path, review_command: Sequence[str] = ()) -> None:
        self.size = size
        self.review_command = list(review_command)
        self._folder = folder
        self._children: list[subprocess.Popen[bytes]] = []
        folder.mkdir(parents=True, exist_ok=True)

    def _lock(self, path: Path) -> int | None:
        """An open descriptor holding `path`'s lock, or None when another process holds it."""
        if sys.platform == "win32":
            raise RuntimeError(
                "The worker's slots are POSIX file locks; run it with --parallel 1 and no review command."
            )
        import fcntl

        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return None
        return fd

    def held(self) -> list[str]:
        """What each taken slot is doing: a run id, or `review`. Looks past `size`, so jobs left by a larger pool count."""
        self._children = [c for c in self._children if c.poll() is None]  # reaps the finished ones
        out: list[str] = []
        for path in sorted(self._folder.glob("slot-*")):
            fd = self._lock(path)
            if fd is None:
                out.append(path.read_text(encoding="utf-8").strip())
            else:
                os.close(fd)
        return out

    def busy(self) -> set[int]:
        return {int(job) for job in self.held() if job.isdigit()}

    def free(self) -> int:
        return max(0, self.size - len(self.held()))

    def _start(self, job: str, command: Sequence[str]) -> bool:
        if not self.free():
            return False
        for n in range(self.size):
            path = self._folder / f"slot-{n}"
            fd = self._lock(path)
            if fd is None:
                continue
            try:
                os.ftruncate(fd, 0)
                os.write(fd, job.encode())
                self._children.append(subprocess.Popen(list(command), pass_fds=(fd,)))  # noqa: S603 - our own command or the operator's
            except OSError as e:
                log.error("could not start %s: %s", job, e)
                return False
            finally:
                os.close(fd)  # the child's copy keeps the lock
            return True
        return False

    def offer(self, run_id: int) -> bool:
        """Start driving `run_id` in a free slot. A run not taken stays queued in the database for a later pass."""
        if run_id in self.busy():
            return False
        return self._start(str(run_id), [sys.executable, "-m", "strataagent.cli", "worker", "--run", str(run_id)])

    def offer_reviews(self, waiting: int, claimed: int) -> int:
        """Start a review job for each waiting pull request a free slot can take; returns how many. `claimed` is how many
        the running jobs have taken: a job that has not claimed one yet is about to, so it counts against `waiting`."""
        if not self.review_command:
            return 0
        starting = max(0, self.held().count(REVIEW) - claimed)
        started = 0
        while started < waiting - starting and self._start(REVIEW, self.review_command):
            started += 1
        return started
