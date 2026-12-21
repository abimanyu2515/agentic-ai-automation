"""
Run files from capture to removal (spec 0026).

Capture copies a file to `data/run_files/` and adds a `run_files` row, so the
next run of the same test case can't change it (AC-9). `run_file_worker.py`
uploads it later and runs `expire_due`. Every reader of a run's screenshots,
video, trace, and reports, and of visual and accessibility images, goes through
this service, never through a saved path.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import threading
import weakref
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable
from uuid import UUID, uuid4

from backend.models.run_file import (
    KIND_SCREENSHOT, KIND_TRACE, KIND_VIDEO, OWNER_ACCESSIBILITY_REPORT, OWNER_EXECUTION, OWNER_VISUAL_BASELINE,
    OWNER_VISUAL_REPORT, REPORT_KINDS, TRACE_FILE, VIDEO_FILE, RunFile, RunFileSource, RunFileState, RunFileStatus,
)
from backend.repository.run_file_repository import RunFileRepository
from backend.services import workspace_paths
from backend.services.file_storage import (
    FileStorage, LocalFileStorage, StorageObjectMissing, StorageUnavailable, get_file_storage,
)

logger = logging.getLogger(__name__)

FAILURE_SCREENSHOT = "failure-screenshot.png"
_CONTENT_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".webm": "video/webm", ".zip": "application/zip",
    ".html": "text/html", ".pdf": "application/pdf", ".xml": "application/xml",
}
_EXPIRE_GROUP = 100
# AC-11: the waits after the 1st to 4th failed upload. The 5th makes the file `failed`.
UPLOAD_WAITS_SECONDS = (60, 5 * 60, 15 * 60, 60 * 60)
MAX_UPLOAD_ATTEMPTS = len(UPLOAD_WAITS_SECONDS) + 1

# One lock per file covers capture, upload, and removal, so content captured
# during an upload is never marked stored. An unused lock disappears.
_locks: weakref.WeakValueDictionary = weakref.WeakValueDictionary()
_locks_guard = threading.Lock()


def _lock(file_id: UUID) -> threading.Lock:
    with _locks_guard:
        lock = _locks.get(file_id)
        if lock is None:
            lock = threading.Lock()
            _locks[file_id] = lock
        return lock


def _owner_exists(file: RunFile) -> bool:
    """Whether the run, report, or baseline a file belongs to, and its project,
    still exist. True when that can't be read, so nothing is lost by mistake."""
    try:
        from backend.repository.accessibility_repository import get_accessibility_repository
        from backend.repository.project_repository import get_project_repository
        from backend.repository.visual_repository import get_visual_repository

        projects = get_project_repository()
        if projects.get_project(file.project_id) is None:
            return False
        if file.owner_type == OWNER_EXECUTION:
            return (
                projects.get_execution_result(file.project_id, file.owner_id) is not None
                and not projects.is_execution_deleted(file.project_id, file.owner_id)
            )
        if file.owner_type == OWNER_VISUAL_REPORT:
            return get_visual_repository().get(file.owner_id) is not None
        if file.owner_type == OWNER_VISUAL_BASELINE:
            return get_visual_repository().get_baseline(file.owner_id) is not None
        if file.owner_type == OWNER_ACCESSIBILITY_REPORT:
            return get_accessibility_repository().get(file.owner_id) is not None
    except Exception as exc:
        logger.warning("Could not check a run file's owner: file_id=%s error=%s", file.id, type(exc).__name__)
    return True


def backend_run_sources(artifacts: dict) -> list[RunFileSource]:
    """What a backend run leaves behind, from `ArtifactManager.package()`: its
    steps, then the failure screenshot, the video, and the trace."""
    steps = [Path(path) for path in artifacts.get("step_screenshots") or []]
    final = artifacts.get("screenshots") or []
    sources = [RunFileSource(KIND_SCREENSHOT, path, path.name) for path in steps]
    for kind, path, name in (
        (KIND_SCREENSHOT, final[0]["path"] if final else None, FAILURE_SCREENSHOT),
        (KIND_VIDEO, artifacts.get("video"), VIDEO_FILE),
        (KIND_TRACE, artifacts.get("trace"), TRACE_FILE),
    ):
        if path:
            sources.append(RunFileSource(kind, Path(path), name))
    return sources


class RunFileService:
    def __init__(
        self,
        repo: RunFileRepository | None = None,
        storage: FileStorage | None = None,
        root: Path | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self.repo = repo or RunFileRepository()
        self._storage = storage
        self._root = root
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    @property
    def storage(self) -> FileStorage:
        return self._storage or get_file_storage()

    @property
    def root(self) -> Path:
        return self._root or workspace_paths.RUN_FILES_ROOT

    @property
    def _config(self):
        from backend.config.settings import get_settings

        return get_settings().storage

    @property
    def retention_days(self) -> int:
        return self._config.retention_days

    # ------------------------------------------------------------ capture

    def capture(
        self, project_id: UUID, owner_id: UUID, sources: Iterable[RunFileSource], owner_type: str = OWNER_EXECUTION,
    ) -> list[str]:
        """Copy a run's files and return the names of the screenshots that were
        kept, for `ExecutionResult.screenshots`. Never raises: a copy problem must
        not change the run's result (AC-8). Nothing is uploaded until
        `queue_uploads`, which callers use after the run is saved."""
        kept: list[tuple[str, str]] = []
        for kind, source, name in sources:
            try:
                if (kind, name) not in kept and source.is_file() and self._capture(
                    project_id, owner_type, owner_id, kind, name, source,
                ):
                    kept.append((kind, name))
            except Exception as exc:
                logger.warning(
                    "Could not keep a run file: %s_id=%s kind=%s file=%s error=%s",
                    owner_type, owner_id, kind, name, type(exc).__name__,
                )
        return [name for kind, name in kept if kind == KIND_SCREENSHOT]

    def store(
        self, project_id: UUID, owner_type: str, owner_id: UUID, kind: str, name: str, content: bytes,
        *, expires: bool = True,
    ) -> bool:
        """Keep a file made in memory. Unlike `capture` this raises, because an
        active baseline (`expires=False`) must not be saved without its image.
        False when the file was kept before and has since been removed."""
        return self._capture(project_id, owner_type, owner_id, kind, name, content, expires=expires)

    def _capture(
        self, project_id: UUID, owner_type: str, owner_id: UUID, kind: str, name: str, source: Path | bytes,
        *, expires: bool = True,
    ) -> bool:
        size = len(source) if isinstance(source, bytes) else source.stat().st_size
        # Too large for storage: served from this machine until it expires.
        status = RunFileStatus.SKIPPED if size > self._config.max_file_mb * 1024 * 1024 else RunFileStatus.PENDING
        known = self.repo.find(owner_type, owner_id, kind, name)
        if known is None:
            now = self._clock()
            file_id = uuid4()
            extension = Path(name).suffix.lower()
            file = RunFile(
                id=file_id, project_id=project_id, owner_type=owner_type, owner_id=owner_id, kind=kind,
                file_name=name, object_path=f"{project_id}/{file_id}{extension}",
                content_type=_CONTENT_TYPES[extension], size_bytes=size, status=status,
                created_at=now, expires_at=now + timedelta(days=self.retention_days) if expires else None,
            )
            local = self.root / file.object_path
            self._copy(source, local)
            try:
                added = self.repo.add(file)
            except Exception:
                local.unlink(missing_ok=True)
                raise
            if added:
                return True
            # The same webhook arrived twice at once, and the other one was first.
            local.unlink(missing_ok=True)
            known = self.repo.find(owner_type, owner_id, kind, name)
            if known is None:
                return False
        with _lock(known.id):
            known = self.repo.get(known.id)
            if known is None or self.state(known) != RunFileState.AVAILABLE:
                return False
            self._copy(source, self.root / known.object_path)
            self.repo.replace_content(known.id, size, status)
        return True

    @staticmethod
    def _copy(source: Path | bytes, target: Path) -> None:
        """Through a temporary name, so a reader never sees half a file."""
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(f"{target.name}.{uuid4().hex}.part")
        try:
            if isinstance(source, bytes):
                partial.write_bytes(source)
            else:
                shutil.copyfile(source, partial)
            os.replace(partial, target)
        finally:
            partial.unlink(missing_ok=True)

    def relink(self, old_id: UUID, new_id: UUID) -> None:
        """The result took the caller's execution id, so its files do too. Never raises."""
        if old_id == new_id:
            return
        try:
            self.repo.change_owner(OWNER_EXECUTION, old_id, new_id)
        except Exception as exc:
            logger.warning("Could not move run files: from=%s to=%s error=%s", old_id, new_id, type(exc).__name__)

    def queue_uploads(self, owner_id: UUID, owner_type: str = OWNER_EXECUTION) -> None:
        """Upload the owner's new files in the background. Call it after the
        run, report, or baseline is saved. Never raises."""
        try:
            from backend.services.run_file_worker import get_run_file_worker

            for file in self.repo.list_for_owner(owner_type, owner_id):
                if file.status == RunFileStatus.PENDING:
                    get_run_file_worker().enqueue(file.id)
        except Exception as exc:
            logger.warning("Could not queue run files: %s_id=%s error=%s", owner_type, owner_id, type(exc).__name__)

    # ------------------------------------------------------------ upload and removal

    def upload(self, file_id: UUID) -> float | None:
        """One attempt. A failed file stays `pending`, is served locally, and the
        answer is the seconds to wait before the next attempt (AC-11). After
        `MAX_UPLOAD_ATTEMPTS` it is `failed`, and the hourly check tries again."""
        file = self.repo.get(file_id)
        if file is None or file.status != RunFileStatus.PENDING:
            return None
        # Before the file's lock: freeing space takes the locks of other files.
        if not self._make_room(file):
            return None
        with _lock(file_id):
            file = self.repo.get(file_id)
            if file is None or file.status != RunFileStatus.PENDING or self.state(file) != RunFileState.AVAILABLE:
                return None
            try:
                self.storage.upload(file.object_path, self.root / file.object_path, file.content_type)
            except (StorageUnavailable, OSError) as exc:
                error = str(exc) if isinstance(exc, StorageUnavailable) else type(exc).__name__
                self.repo.record_upload_error(file_id, error, MAX_UPLOAD_ATTEMPTS)
                logger.warning("Run file upload failed: file_id=%s attempt=%s error=%s", file_id, file.attempts + 1, error)
                if file.attempts + 1 >= MAX_UPLOAD_ATTEMPTS:
                    return None
                return UPLOAD_WAITS_SECONDS[file.attempts]
            self.repo.mark_stored(file_id)
        return None

    def retry_uploads(self, *, with_pending: bool = False) -> list[UUID]:
        """The files to upload again: `failed` ones, and `skipped` baselines that
        now fit, set back to `pending`. With `with_pending`, every `pending` one as
        well: at startup, and in the hourly check, where the worker skips those
        it still tracks."""
        waiting = [file.id for file in self.repo.list_by_status(RunFileStatus.PENDING)] if with_pending else []
        max_bytes = self._config.max_file_mb * 1024 * 1024
        return waiting + [file.id for file in self.repo.list_retryable(max_bytes) if self.repo.requeue(file.id)]

    # ------------------------------------------------------------ space (AC-15)

    @property
    def quota_bytes(self) -> int:
        return self._config.quota_mb * 1024 * 1024

    def storage_usage(self) -> dict[str, int]:
        """Space used, the quota, and files waiting or failing, for the storage card (AC-19)."""
        return {
            "used_bytes": self.repo.stored_bytes(),
            "quota_bytes": self.quota_bytes,
            "pending": self.repo.count_by_status(RunFileStatus.PENDING),
            "failed": self.repo.count_by_status(RunFileStatus.FAILED),
        }

    def _percent_of_quota(self, percent: int) -> int:
        return self.quota_bytes * percent // 100

    def _make_room(self, file: RunFile) -> bool:
        """Free space when this file would take use above the limit. False, and
        the file `skipped`, when active baselines alone are above it."""
        limit = self._percent_of_quota(self._config.free_percent)
        if self.repo.stored_bytes() + file.size_bytes <= limit:
            return True
        self.free_space(force=True)
        if self.repo.stored_bytes(baselines_only=True) > limit:
            self.repo.mark_skipped(file.id)
            logger.warning("Run file not uploaded: active baselines fill the storage quota, file_id=%s", file.id)
            return False
        return True

    def free_space(self, *, force: bool = False) -> int:
        """Above `warn_percent` of the quota, log a warning. Above `free_percent`
        (or when an upload needs room), delete the oldest files that expire, one
        at a time, until use is back at `warn_percent`. Active baselines stay."""
        used = self.repo.stored_bytes()
        target = self._percent_of_quota(self._config.warn_percent)
        if used > target:
            logger.warning(
                "Run files use %s%% of the storage quota", round(used * 100 / self.quota_bytes),
            )
        if used <= target or (not force and used <= self._percent_of_quota(self._config.free_percent)):
            return 0
        removed = 0
        while used > target:
            oldest = self.repo.oldest_stored_with_expiry(self._clock(), _EXPIRE_GROUP)
            progress = False
            for file in oldest:
                if used <= target:
                    break
                with _lock(file.id):
                    current = self.repo.get(file.id)
                    if (
                        current is None or current.status != RunFileStatus.STORED
                        or self.state(current) != RunFileState.AVAILABLE
                    ):
                        continue
                    self.storage.delete([current.object_path])
                    (self.root / current.object_path).unlink(missing_ok=True)
                    # Before `expires_at`, so readers say it was removed to free space.
                    self.repo.mark_expired([current.id], self._clock())
                used -= current.size_bytes
                removed += 1
                progress = True
            if not progress:
                break
        if removed:
            logger.info("Run file cleanup removed %s file(s) early to free space", removed)
        return removed

    # ------------------------------------------------------------ local copies (AC-12)

    def remove_local_copies(self) -> int:
        """Delete the local copy of each file stored longer than `local_copy_hours`.
        Not with local storage: there the local copy is the stored file."""
        if isinstance(self.storage, LocalFileStorage):
            return 0
        cutoff = self._clock() - timedelta(hours=self._config.local_copy_hours)
        removed = 0
        for file in self.repo.list_stored_before(cutoff):
            with _lock(file.id):
                current = self.repo.get(file.id)
                local = self.root / file.object_path
                if current is not None and current.status == RunFileStatus.STORED and local.is_file():
                    local.unlink(missing_ok=True)
                    removed += 1
        return removed

    def remove_old_run_folders(self) -> int:
        """The folders runs left behind, once they are `local_copy_hours` old."""
        from backend.services.artifact_manager import remove_old_run_folders

        return remove_old_run_folders(self._clock() - timedelta(hours=self._config.local_copy_hours))

    # ------------------------------------------------------------ daily check

    def remove_orphans(self) -> int:
        """Delete stored objects older than a day that have no row, and `expired`
        rows whose run, report, baseline, or project is gone."""
        cutoff = self._clock() - timedelta(hours=24)
        old = [item.object_path for item in self.storage.list() if item.created_at < cutoff]
        known = self.repo.known_object_paths(old)
        orphans = [path for path in old if path not in known]
        for start in range(0, len(orphans), _EXPIRE_GROUP):
            self.storage.delete(orphans[start:start + _EXPIRE_GROUP])
        owners: dict[tuple[str, UUID], bool] = {}
        gone = []
        for file in self.repo.list_by_status(RunFileStatus.EXPIRED):
            key = (file.owner_type, file.owner_id)
            if key not in owners:
                owners[key] = _owner_exists(file)
            if not owners[key]:
                gone.append(file.id)
        for start in range(0, len(gone), _EXPIRE_GROUP):
            self.repo.delete_rows(gone[start:start + _EXPIRE_GROUP])
        return len(orphans) + len(gone)

    def keep_forever(self, file: RunFile) -> bool:
        """A baseline is active again. False when its image is already removed."""
        with _lock(file.id):
            return self.repo.set_expiry(file.id, None, self._clock())

    def expire_after_retention(self, file: RunFile) -> None:
        """A baseline was replaced: its image goes after the retention days."""
        now = self._clock()
        with _lock(file.id):
            self.repo.set_expiry(file.id, now + timedelta(days=self.retention_days), now)

    def expire_now(self, file: RunFile) -> None:
        """Refuse the file from now on. The hourly check removes it."""
        now = self._clock()
        with _lock(file.id):
            self.repo.set_expiry(file.id, now, now)

    def expire_project(self, project_id: UUID) -> None:
        """The same for every file of a deleted project, active baselines included."""
        self.repo.expire_project(project_id, self._clock())

    def expire_run(self, execution_id: UUID) -> None:
        """A run was deleted (AC-18): its files, and those of its visual and
        accessibility reports, are refused from now on."""
        from backend.repository.accessibility_repository import get_accessibility_repository
        from backend.repository.visual_repository import get_visual_repository

        now = self._clock()
        owners = [(OWNER_EXECUTION, execution_id)]
        for owner_type, repository in (
            (OWNER_VISUAL_REPORT, get_visual_repository()), (OWNER_ACCESSIBILITY_REPORT, get_accessibility_repository()),
        ):
            report = repository.get_by_execution(execution_id)
            if report is not None:
                owners.append((owner_type, report.id))
        for owner_type, owner_id in owners:
            self.repo.expire_owner(owner_type, owner_id, now)

    def expire_due(self) -> int:
        """Delete every file whose time has passed (AC-13), in groups. When a
        delete fails, that group stays as it is for the next check."""
        removed = 0
        while due := self.repo.list_due(now := self._clock(), _EXPIRE_GROUP):
            with ExitStack() as locks:
                for file in sorted(due, key=lambda item: item.id):
                    locks.enter_context(_lock(file.id))
                # A baseline can become active again just before its lock was taken (AC-14).
                still_due = {file.id for file in self.repo.list_due(now, _EXPIRE_GROUP)}
                due = [file for file in due if file.id in still_due]
                if not due:
                    continue
                self.storage.delete([file.object_path for file in due])
                for file in due:
                    (self.root / file.object_path).unlink(missing_ok=True)
                self.repo.mark_expired([file.id for file in due], self._clock())
            removed += len(due)
        return removed

    # ------------------------------------------------------------ read

    def list_for_run(self, execution_id: UUID) -> list[RunFile]:
        return self.repo.list_for_owner(OWNER_EXECUTION, execution_id)

    def predates_run_files(self, execution_id: UUID) -> bool:
        """True for a run from before spec 0026, whose evidence is only in its old
        folder. Reports don't count: an old run may get a new one."""
        return all(file.kind in REPORT_KINDS for file in self.list_for_run(execution_id))

    def find_file(self, execution_id: UUID, kind: str) -> RunFile | None:
        """The run's video, trace, or one of its reports. A run has one of each."""
        return next((file for file in self.list_for_run(execution_id) if file.kind == kind), None)

    def list_for(self, owner_type: str, owner_id: UUID) -> list[RunFile]:
        return self.repo.list_for_owner(owner_type, owner_id)

    def find(self, owner_type: str, owner_id: UUID, kind: str, name: str) -> RunFile | None:
        return self.repo.find(owner_type, owner_id, kind, name)

    def find_screenshot(self, execution_id: UUID, name: str) -> RunFile | None:
        return self.repo.find(OWNER_EXECUTION, execution_id, KIND_SCREENSHOT, name)

    def find_saved_screenshot(self, execution_id: UUID, saved_path: str | None) -> RunFile | None:
        """The file behind a saved `screenshot_path`. Backend runs keep theirs
        under one fixed name."""
        if not saved_path:
            return None
        name = re.split(r"[\\/]", saved_path)[-1]
        return self.find_screenshot(execution_id, name) or self.find_screenshot(execution_id, FAILURE_SCREENSHOT)

    def state(self, file: RunFile) -> RunFileState:
        return file.state(self._clock())

    def local_copy(self, file: RunFile) -> Path | None:
        path = self.root / file.object_path
        return path if path.is_file() else None

    def read(self, file: RunFile) -> bytes:
        """The whole content of a small file. Raises StorageUnavailable or StorageObjectMissing."""
        local = self.local_copy(file)
        return local.read_bytes() if local else b"".join(self.storage.open(file.object_path).chunks)

    def removed_screenshots(self, execution_id: UUID) -> set[str]:
        """The names of the run's screenshots that were deleted. Never raises."""
        return {file.file_name for file in self._removed(execution_id, KIND_SCREENSHOT)}

    def removed_note(self, owner_id: UUID, kind: str, owner_type: str = OWNER_EXECUTION) -> str | None:
        """Why files of this kind are gone, to follow "was" or "were" in a report
        (AC-16, AC-17). None when none was removed. Never raises."""
        removed = self._removed(owner_id, kind, owner_type)
        if not removed:
            return None
        if all(self.state(file) == RunFileState.REMOVED_SPACE for file in removed):
            return "removed early to free space"
        return f"removed after {self.retention_days} {'day' if self.retention_days == 1 else 'days'}"

    def _removed(self, owner_id: UUID, kind: str, owner_type: str = OWNER_EXECUTION) -> list[RunFile]:
        try:
            return [
                file for file in self.repo.list_for_owner(owner_type, owner_id)
                if file.kind == kind and self.state(file) != RunFileState.AVAILABLE
            ]
        except Exception as exc:
            logger.warning("Could not read run files: %s_id=%s error=%s", owner_type, owner_id, type(exc).__name__)
            return []

    def screenshot_paths(self, execution_id: UUID) -> dict[str, Path]:
        """The run's screenshots as files on disk, by name, for the reports. A
        screenshot that is only in storage is fetched first. Never raises."""
        paths: dict[str, Path] = {}
        try:
            if self.predates_run_files(execution_id):
                from backend.services.artifact_manager import list_untracked_screenshots

                return list_untracked_screenshots(execution_id)
            for file in self.list_for_run(execution_id):
                if file.kind == KIND_SCREENSHOT and self.state(file) == RunFileState.AVAILABLE:
                    path = self.local_copy(file) or self._fetch(file)
                    if path:
                        paths[file.file_name] = path
        except Exception as exc:
            logger.warning("Could not read screenshots: execution_id=%s error=%s", execution_id, type(exc).__name__)
        return paths

    def _fetch(self, file: RunFile) -> Path | None:
        target = self.root / file.object_path
        partial = target.with_name(f"{target.name}.{uuid4().hex}.part")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(partial, "wb") as out:
                for chunk in self.storage.open(file.object_path).chunks:
                    out.write(chunk)
            os.replace(partial, target)
            return target
        except (StorageUnavailable, StorageObjectMissing):
            return None
        finally:
            partial.unlink(missing_ok=True)
