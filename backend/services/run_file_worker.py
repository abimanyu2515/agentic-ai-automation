"""
Background work on run files (spec 0026): two upload threads, and the hourly
check that removes files at the end of their time.

Upload jobs carry the file id only. One backend process runs this worker.
Several would need a shared lock first.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Callable
from uuid import UUID

from backend.services.run_file_service import RunFileService

logger = logging.getLogger(__name__)

UPLOAD_THREADS = 2
FIRST_CHECK_SECONDS = 30
DAILY = timedelta(hours=24)


class RunFileWorker:
    def __init__(self, service_factory: Callable[[], RunFileService] = RunFileService):
        self._service_factory = service_factory
        self._lock = threading.Lock()
        self._executor: ThreadPoolExecutor | None = None
        self._timers: set[threading.Timer] = set()
        # Files with an upload queued, running, or waiting for its next attempt.
        # Any other `pending` file lost its job, and the hourly check queues it (AC-11).
        self._tracked: set[UUID] = set()

    def start(self) -> None:
        """Raises when storage is not configured, which stops startup. The
        bucket is made in the background: when that fails the app still runs,
        files stay on this machine, and the next upload tries again. Every file
        not uploaded before a restart is queued again (AC-11)."""
        self._submit(self._service_factory().storage.prepare)
        self._submit(self._queue_waiting)

    def enqueue(self, file_id: UUID) -> None:
        """Queue one upload. A file that already has one is left alone."""
        with self._lock:
            if file_id in self._tracked:
                return
            self._tracked.add(file_id)
        self._submit(self._upload, file_id)

    def shutdown(self) -> None:
        """Never waits. A file that was not uploaded stays `pending`."""
        with self._lock:
            executor, self._executor = self._executor, None
            timers, self._timers = self._timers, set()
            self._tracked.clear()
        for timer in timers:
            timer.cancel()
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    def _queue_waiting(self) -> None:
        for file_id in self._service_factory().retry_uploads(with_pending=True):
            self.enqueue(file_id)

    def _upload(self, file_id: UUID) -> None:
        waiting = False
        try:
            wait = self._service_factory().upload(file_id)
            waiting = wait is not None and self._retry_later(file_id, wait)
        finally:
            # An error upload() did not expect (a lost database, say) ends here
            # too: the file is no longer tracked, so the hourly check queues it.
            if not waiting:
                with self._lock:
                    self._tracked.discard(file_id)

    def _retry_later(self, file_id: UUID, seconds: float) -> bool:
        """False when the worker was shut down meanwhile; startup queues the file again."""
        def fire() -> None:
            with self._lock:
                self._timers.discard(timer)
            self._submit(self._upload, file_id)

        timer = threading.Timer(seconds, fire)
        timer.daemon = True
        with self._lock:
            if self._executor is None:
                return False
            self._timers.add(timer)
        timer.start()
        return True

    def _submit(self, job: Callable, *args) -> None:
        from backend.services.llm_context import run_in_context

        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=UPLOAD_THREADS, thread_name_prefix="run-files")
            self._executor.submit(run_in_context(self._run), job, *args)

    @staticmethod
    def _run(job: Callable, *args) -> None:
        try:
            job(*args)
        except Exception as exc:
            # The class only: a message could name the storage address.
            logger.warning("Run file job failed: job=%s error=%s", getattr(job, "__name__", "job"), type(exc).__name__)


_worker: RunFileWorker | None = None
_worker_lock = threading.Lock()


def get_run_file_worker() -> RunFileWorker:
    global _worker
    with _worker_lock:
        if _worker is None:
            _worker = RunFileWorker()
        return _worker


def set_run_file_worker(worker: RunFileWorker | None) -> None:
    """Swap the worker in tests. None means a new default one."""
    global _worker
    with _worker_lock:
        _worker = worker


# The last hourly check, for the storage card. Kept in memory only.
_last_cleanup: dict[str, object] = {"at": None, "error": None}


def last_cleanup() -> tuple[datetime | None, str | None]:
    return _last_cleanup["at"], _last_cleanup["error"]


def run_cleanup(service: RunFileService, *, daily: bool) -> list[str]:
    """One hourly check, in the order of spec 0026. Each step runs even when an
    earlier one failed. Returns the names of the steps that failed."""

    def retry() -> None:
        # `pending` files too: the worker skips those it still tracks, and
        # queues those whose job ended without a result or a wait (AC-11).
        worker = get_run_file_worker()
        for file_id in service.retry_uploads(with_pending=True):
            worker.enqueue(file_id)

    steps: list[tuple[str, Callable[[], object]]] = [
        ("expire", service.expire_due),
        ("free space", service.free_space),
        ("retry uploads", retry),
        ("local copies", service.remove_local_copies),
        ("run folders", service.remove_old_run_folders),
    ]
    if daily:
        steps.append(("daily check", service.remove_orphans))
    failed = []
    for name, step in steps:
        try:
            done = step()
            if isinstance(done, int) and done:
                logger.info("Run file cleanup, %s: %s", name, done)
        except Exception as exc:
            failed.append(name)
            logger.warning("Run file cleanup step failed and will run again: step=%s error=%s", name, type(exc).__name__)
    _last_cleanup["at"] = datetime.now(timezone.utc)
    _last_cleanup["error"] = f"Failed: {', '.join(failed)}" if failed else None
    return failed


async def run_file_cleanup_worker(service_factory: Callable[[], RunFileService] = RunFileService) -> None:
    """Started with the app. The first check catches up after downtime, and
    runs the daily step too."""
    from backend.config.settings import get_settings

    await asyncio.sleep(FIRST_CHECK_SECONDS)
    last_daily: datetime | None = None
    while True:
        now = datetime.now(timezone.utc)
        daily = last_daily is None or now - last_daily >= DAILY
        try:
            await asyncio.to_thread(run_cleanup, service_factory(), daily=daily)
            if daily:
                last_daily = now
        except Exception as exc:
            logger.warning("Run file cleanup failed and will run again: error=%s", type(exc).__name__)
        await asyncio.sleep(get_settings().storage.cleanup_interval_minutes * 60)
