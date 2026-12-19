"""
Background work on run files (spec 0026): two upload threads, and the check that
removes files at the end of their time.

Upload jobs carry the file id only. One backend process runs this worker.
Several would need a shared lock first.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable
from uuid import UUID

from backend.services.run_file_service import RunFileService

logger = logging.getLogger(__name__)

UPLOAD_THREADS = 2
FIRST_CHECK_SECONDS = 30


class RunFileWorker:
    def __init__(self, service_factory: Callable[[], RunFileService] = RunFileService):
        self._service_factory = service_factory
        self._lock = threading.Lock()
        self._executor: ThreadPoolExecutor | None = None

    def start(self) -> None:
        """Raises when storage is not configured, which stops startup. The
        bucket is made in the background: when that fails the app still runs,
        files stay on this machine, and the next upload tries again."""
        self._submit(self._service_factory().storage.prepare)

    def enqueue(self, file_id: UUID) -> None:
        self._submit(self._service_factory().upload, file_id)

    def shutdown(self) -> None:
        """Never waits. A file that was not uploaded stays `pending`."""
        with self._lock:
            executor, self._executor = self._executor, None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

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


async def run_file_cleanup_worker(service_factory: Callable[[], RunFileService] = RunFileService) -> None:
    """Started with the app. The first check catches up after downtime."""
    from backend.config.settings import get_settings

    await asyncio.sleep(FIRST_CHECK_SECONDS)
    while True:
        try:
            removed = await asyncio.to_thread(service_factory().expire_due)
            if removed:
                logger.info("Run file cleanup removed %s expired file(s)", removed)
        except Exception as exc:
            logger.warning("Run file cleanup failed and will run again: error=%s", type(exc).__name__)
        await asyncio.sleep(get_settings().storage.cleanup_interval_minutes * 60)
