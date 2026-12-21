import json
import logging
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

from backend.models.run_file import (
    KIND_SCREENSHOT, KIND_TRACE, KIND_VIDEO, TRACE_FILE, VIDEO_FILE, RunFileSource,
)
from backend.services.workspace_paths import PUBLIC_ARTIFACTS_ROOT, SESSIONS_ROOT, VALIDATION_ROOT

logger = logging.getLogger(__name__)


def _file_inside(path: Path, root: Path) -> Path | None:
    """`path` resolved, when it is a file inside `root`. Resolving first means
    `..` and links cannot lead out of the folder."""
    try:
        resolved = path.resolve()
        if resolved.is_relative_to(root.resolve()) and resolved.is_file():
            return resolved
    except (OSError, ValueError):
        pass
    return None


def find_run_artifact(saved_path: str | None) -> Path | None:
    """The file behind an execution's saved screenshot, video, or trace path,
    or None when it is missing or outside the two artifact folders."""
    from backend.services.playwright_runner import ARTIFACTS_ROOT

    if not saved_path:
        return None
    for root in (ARTIFACTS_ROOT, PUBLIC_ARTIFACTS_ROOT):
        found = _file_inside(Path(saved_path), root)
        if found:
            return found
    return None


def _screenshot_folder(execution_id: UUID) -> Path:
    return PUBLIC_ARTIFACTS_ROOT / str(execution_id) / "screenshots"


def find_untracked_screenshot(execution_id: UUID, filename: str) -> Path | None:
    """A screenshot of a run with no `run_files` rows: one from before spec 0026.
    The name comes from the URL, and on Windows it can hold `..\\`, so the
    result is checked."""
    folder = _screenshot_folder(execution_id)
    return _file_inside(folder / filename, folder)


def list_untracked_screenshots(execution_id: UUID) -> dict[str, Path]:
    """The same, for every screenshot of such a run, in the order they were taken."""
    folder = _screenshot_folder(execution_id)
    if not folder.is_dir():
        return {}
    files = [path for path in folder.glob("*.png") if not path.name.startswith("live-")]
    return {path.name: path for path in sorted(files, key=lambda path: path.stat().st_mtime)}


def workspace_run_sources(execution_id: UUID, payload: dict) -> list[RunFileSource]:
    """The files a workspace run reported in its webhook. Only names count, and
    only files in the run's own folder. Live preview frames are never evidence
    (spec 0026, AC-7)."""
    sources = []
    for name in payload.get("screenshots") or []:
        path = find_untracked_screenshot(execution_id, name) if isinstance(name, str) else None
        if path and not path.name.startswith("live-"):
            sources.append(RunFileSource(KIND_SCREENSHOT, path, path.name))
    for kind, name in ((KIND_VIDEO, VIDEO_FILE), (KIND_TRACE, TRACE_FILE)):
        saved = payload.get(f"{kind}_path")
        folder = PUBLIC_ARTIFACTS_ROOT / str(execution_id) / kind
        path = _file_inside(folder / re.split(r"[\\/]", saved)[-1], folder) if isinstance(saved, str) else None
        if path:
            sources.append(RunFileSource(kind, path, name))
    return sources


class ArtifactManager:
    def __init__(self):
        self.screenshots = []
        self.step_screenshots = []
        self.video = None
        self.trace = None
        self.logs = []
        self.console = []
        self.timeline = []

    def collect_screenshot(self, name: str, path: str) -> None:
        self.screenshots.append({"name": name, "path": path})

    def collect_video(self, path: str) -> None:
        self.video = path

    def collect_trace(self, path: str) -> None:
        self.trace = path

    def collect_console(self, message: str) -> None:
        self.console.append(message)

    def collect_logs(self, message: str) -> None:
        self.logs.append(message)

    def collect_timeline(self, event: str, event_type: str = "info", details: Optional[str] = None) -> None:
        from datetime import datetime
        self.timeline.append({
            "timestamp": datetime.now().isoformat(),
            "event": event,
            "type": event_type,
            "details": details
        })

    def package(self) -> dict[str, Any]:
        return {
            "screenshots": self.screenshots,
            "step_screenshots": self.step_screenshots,
            "video": self.video,
            "trace": self.trace,
            "logs": self.logs,
            "console": self.console,
            "timeline": self.timeline
        }


# Folders of ARTIFACTS_ROOT that belong to no single test case. `visual` holds
# the approved baselines (spec 0014, AC-3).
_KEPT_RUN_FOLDERS = frozenset({"visual", SESSIONS_ROOT.name, VALIDATION_ROOT.name})


# Statuses of a workspace run that has ended (frontend/lib/playwright/execution-queue.ts).
_FINISHED_WORKSPACE_STATUSES = frozenset({"completed", "failed", "stopped"})


def _workspace_run_ids(public_root: Path, *, unfinished_only: bool = False) -> set[str] | None:
    """The runs the workspace still tracks, or None when its list can't be read.
    The workspace keeps its last 50 runs there, finished ones too, so
    `unfinished_only` drops runs whose status says they ended. A run with no
    readable status counts as unfinished."""
    path = public_root / "active_executions.json"
    try:
        active = json.loads(path.read_text(encoding="utf-8"))
        ids = set(active)
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, TypeError):
        return None
    if unfinished_only and isinstance(active, dict):
        ids = {run_id for run_id in ids if _workspace_run_status(active[run_id]) not in _FINISHED_WORKSPACE_STATUSES}
    return ids


def _workspace_run_status(execution: Any) -> str | None:
    metadata = execution.get("metadata") if isinstance(execution, dict) else None
    return metadata.get("status") if isinstance(metadata, dict) else None


def remove_orphaned_run_folders(execution_ids: set[str], test_case_ids: set[str]) -> None:
    """Delete the run folders of executions and test cases that no longer exist.
    A workspace run in progress has no execution record yet, so its evidence
    stays. When the workspace's list can't be read, all evidence stays."""
    from backend.services.playwright_runner import ARTIFACTS_ROOT

    workspace_ids = _workspace_run_ids(PUBLIC_ARTIFACTS_ROOT)
    if workspace_ids is None:
        logger.warning("The workspace run list can't be read, so no execution evidence was removed")
    else:
        _remove_folders_except(PUBLIC_ARTIFACTS_ROOT, {"default"} | execution_ids | workspace_ids)
    _remove_folders_except(ARTIFACTS_ROOT, _KEPT_RUN_FOLDERS | test_case_ids)


def remove_old_run_folders(cutoff: datetime) -> int:
    """Spec 0026, AC-12: delete run folders nothing has written to since
    `cutoff`. Their files were captured when each run ended. A workspace run in
    progress, saved browser sessions, and baselines stay. When the workspace's
    run list can't be read, every folder stays."""
    from backend.services.playwright_runner import ARTIFACTS_ROOT

    workspace_ids = _workspace_run_ids(PUBLIC_ARTIFACTS_ROOT, unfinished_only=True)
    if workspace_ids is None:
        logger.warning("The workspace run list can't be read, so no run folder was removed")
        return 0
    return (
        _remove_folders_older(PUBLIC_ARTIFACTS_ROOT, {"default"} | workspace_ids, cutoff)
        + _remove_folders_older(ARTIFACTS_ROOT, _KEPT_RUN_FOLDERS, cutoff)
    )


def _last_written(folder: Path) -> datetime:
    """The newest time anything in the folder changed, the folder itself included."""
    newest = folder.stat().st_mtime
    for path in folder.rglob("*"):
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:
            continue
    return datetime.fromtimestamp(newest, timezone.utc)


def _remove_folders_older(root: Path, keep: set[str] | frozenset[str], cutoff: datetime) -> int:
    if not root.exists():
        return 0
    removed = 0
    for folder in root.iterdir():
        if not folder.is_dir() or folder.name in keep:
            continue
        try:
            # A run that started a moment ago writes to its folder: it stays.
            if _last_written(folder) >= cutoff:
                continue
            shutil.rmtree(folder)
            removed += 1
        except OSError as exc:
            logger.warning("Failed to remove old run folder %s: %s", folder.name, type(exc).__name__)
    return removed


def _remove_folders_except(root: Path, keep: set[str] | frozenset[str]) -> None:
    if not root.exists():
        return
    for folder in root.iterdir():
        if folder.is_dir() and folder.name not in keep:
            try:
                shutil.rmtree(folder)
            except OSError as exc:
                logger.warning("Failed to remove orphaned run folder %s: %s", folder.name, exc)
