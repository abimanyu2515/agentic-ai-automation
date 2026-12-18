"""Move old run files, reports, and saved project passwords into a dated backup
folder (spec 0026, AC-21). Run it once, with the app stopped, before the app starts
on a new empty database.

    python -m backend.scripts.backup_local_data --dry-run
    python -m backend.scripts.backup_local_data

Deletes nothing, and never opens a database. Everything lands in
`data/backups/<UTC time>/` under its old path, so moving that content back
undoes it. Saved browser sessions and uploaded knowledge files stay where they are.
"""
from __future__ import annotations

import argparse
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

from backend.services.workspace_paths import REPO_ROOT

# Folders whose content moves. The folders themselves stay, because the app expects them.
FOLDERS = (
    "frontend/artifacts",
    "frontend/public/artifacts",
    "data/reports",
    "data/professional_reports",
)
FILES = ("backend/database/vault.json",)
# Under frontend/artifacts: logins of the tested apps, and the script type check's work folder.
KEEP = {"sessions", ".validation", ".gitkeep"}
APP_PORTS = {8000: "the backend", 3000: "the Next.js app"}


def items_to_move(root: Path) -> list[Path]:
    """What a backup moves, as paths relative to `root`."""
    found = []
    for folder in FOLDERS:
        source = root / folder
        if source.is_dir():
            found += sorted(item.relative_to(root) for item in source.iterdir() if item.name not in KEEP)
    return found + [Path(name) for name in FILES if (root / name).is_file()]


def back_up(root: Path, stamp: str) -> tuple[Path, int, list[str]]:
    """Move every item. Returns the backup folder, how many moved, and the failures.
    A failed item stays where it was."""
    target = root / "data" / "backups" / stamp
    moved, failures = 0, []
    for item in items_to_move(root):
        destination = target / item
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            # A rename on one drive, so it is fast and never half done.
            (root / item).rename(destination)
            moved += 1
        except OSError as exc:
            failures.append(f"{item.as_posix()}: {exc.strerror or type(exc).__name__}")
    return target, moved, failures


def running_apps() -> list[str]:
    running = []
    for port, name in APP_PORTS.items():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(1)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                running.append(f"{name} (port {port})")
    return running


def main(argv: list[str] | None = None, root: Path = REPO_ROOT) -> int:
    parser = argparse.ArgumentParser(description="Move old run files, reports, and saved passwords to a backup folder.")
    parser.add_argument("--dry-run", action="store_true", help="only show what would move")
    args = parser.parse_args(argv)

    items = items_to_move(root)
    if not items:
        print("Nothing to back up.")
        return 0
    if args.dry_run:
        for folder in (*FOLDERS, *FILES):
            count = sum(item.as_posix() == folder or item.is_relative_to(folder) for item in items)
            print(f"{folder}: {count} item(s)")
        print("Dry run: nothing was moved.")
        return 0
    running = running_apps()
    if running:
        print(f"Stop {' and '.join(running)} first, then run this again. Nothing was moved.")
        return 1
    target, moved, failures = back_up(root, datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    print(f"Moved {moved} item(s) to {target}")
    for failure in failures:
        print(f"  Left in place, {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
