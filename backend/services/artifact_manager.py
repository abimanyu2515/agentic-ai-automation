import logging
import shutil
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

logger = logging.getLogger(__name__)

# One folder per execution, which the reports' screenshot URLs read. The Python
# runner's own folder is per test case, and the next run overwrites it.
PUBLIC_ARTIFACTS_ROOT = Path(__file__).parent.parent / "playwrightt" / "public" / "artifacts"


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
