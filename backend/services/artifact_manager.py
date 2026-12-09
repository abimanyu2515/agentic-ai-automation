import json
import logging
import shutil
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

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


def find_published_screenshot(execution_id: UUID, filename: str) -> Path | None:
    """A screenshot by name from the execution's own folder. The name comes from
    the URL, and on Windows it can hold `..\\`, so the result is checked."""
    folder = PUBLIC_ARTIFACTS_ROOT / str(execution_id) / "screenshots"
    return _file_inside(folder / filename, folder)


def publish_screenshots(result, step_screenshots: list[str] | None) -> None:
    """Copy a run's screenshots into its execution folder and list them on
    `result.screenshots`, as workspace runs do. The failure screenshot comes
    last. Never raises: a copy problem must not change the run's result."""
    sources = [(Path(path), Path(path).name) for path in step_screenshots or []]
    if result.screenshot_path:
        sources.append((Path(result.screenshot_path), "failure-screenshot.png"))
    folder = PUBLIC_ARTIFACTS_ROOT / str(result.id) / "screenshots"
    names: list[str] = []
    for source, name in sources:
        try:
            if not source.is_file():
                continue
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, folder / name)
            names.append(name)
        except OSError:
            logger.warning("Could not copy screenshot: execution_id=%s file=%s", result.id, source, exc_info=True)
    if names:
        result.screenshots = names


def relink_screenshots(old_id: UUID, new_id: UUID) -> None:
    """Move published screenshots when a result takes the caller's execution id.
    Never raises."""
    source = PUBLIC_ARTIFACTS_ROOT / str(old_id) / "screenshots"
    if old_id == new_id or not source.is_dir():
        return
    try:
        shutil.copytree(source, PUBLIC_ARTIFACTS_ROOT / str(new_id) / "screenshots", dirs_exist_ok=True)
        shutil.rmtree(source.parent, ignore_errors=True)
    except OSError:
        logger.warning("Could not move screenshots: from=%s to=%s", old_id, new_id, exc_info=True)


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


def _workspace_run_ids(public_root: Path) -> set[str] | None:
    """The runs the workspace still tracks, or None when its list can't be read."""
    path = public_root / "active_executions.json"
    try:
        return set(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, TypeError):
        return None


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


def _remove_folders_except(root: Path, keep: set[str] | frozenset[str]) -> None:
    if not root.exists():
        return
    for folder in root.iterdir():
        if folder.is_dir() and folder.name not in keep:
            try:
                shutil.rmtree(folder)
            except OSError as exc:
                logger.warning("Failed to remove orphaned run folder %s: %s", folder.name, exc)
