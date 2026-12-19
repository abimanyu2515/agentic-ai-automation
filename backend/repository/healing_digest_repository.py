"""
Weekly self healing digest queue (spec 0011 amendment, AC-22 to AC-24).

SelfHealingAgent no longer emails on every run. Each finished run's summary is
queued here, and the weekly digest worker mails everything queued once a week
(Friday evening by default), then removes what it delivered.

`HealingDigestStore` is the interface. `InMemoryHealingDigestStore` is for tests.
`JsonHealingDigestStore` keeps the queue in `backend/database/healing_digest_store.json`
under one process lock and writes through a temp file plus an atomic rename.

The file holds:
    entries: [{id, queued_at, project_id, recipients: [email], report: {...}}]
    last_sent_slot: ISO time of the last weekly slot that was handled, or null

Entries hold no scripts, credentials, or passwords (the report never carries them).
"""

import json
import os
import tempfile
import threading
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path

HEALING_DIGEST_STORE_PATH = Path(__file__).parent.parent / "database" / "healing_digest_store.json"


class HealingDigestStore(ABC):
    @abstractmethod
    def add(self, entry: dict) -> None:
        """Queue one run's summary."""

    @abstractmethod
    def list_entries(self) -> list[dict]:
        """Every queued summary, oldest first."""

    @abstractmethod
    def mark_delivered(self, delivered: dict[str, set[str]]) -> None:
        """Drop the delivered recipients ({entry id: lower case emails}) from each
        entry, and remove entries with no recipient left."""

    @abstractmethod
    def get_last_sent_slot(self) -> datetime | None:
        pass

    @abstractmethod
    def set_last_sent_slot(self, slot: datetime) -> None:
        pass


def _apply_delivered(entries: list[dict], delivered: dict[str, set[str]]) -> list[dict]:
    kept = []
    for entry in entries:
        done = delivered.get(entry["id"])
        if done:
            entry = {**entry, "recipients": [r for r in entry["recipients"] if r.strip().lower() not in done]}
        if entry["recipients"]:
            kept.append(entry)
    return kept


class InMemoryHealingDigestStore(HealingDigestStore):
    def __init__(self):
        self.entries: list[dict] = []
        self.last_sent_slot: datetime | None = None

    def add(self, entry: dict) -> None:
        self.entries.append(entry)

    def list_entries(self) -> list[dict]:
        return list(self.entries)

    def mark_delivered(self, delivered: dict[str, set[str]]) -> None:
        self.entries = _apply_delivered(self.entries, delivered)

    def get_last_sent_slot(self) -> datetime | None:
        return self.last_sent_slot

    def set_last_sent_slot(self, slot: datetime) -> None:
        self.last_sent_slot = slot


class JsonHealingDigestStore(HealingDigestStore):
    _file_lock = threading.Lock()

    def __init__(self, path: Path | str | None = None):
        self.path = Path(path or HEALING_DIGEST_STORE_PATH)

    def add(self, entry: dict) -> None:
        with self._file_lock:
            data = self._load()
            data["entries"].append(entry)
            self._store(data)

    def list_entries(self) -> list[dict]:
        with self._file_lock:
            return list(self._load()["entries"])

    def mark_delivered(self, delivered: dict[str, set[str]]) -> None:
        with self._file_lock:
            data = self._load()
            data["entries"] = _apply_delivered(data["entries"], delivered)
            self._store(data)

    def get_last_sent_slot(self) -> datetime | None:
        with self._file_lock:
            value = self._load().get("last_sent_slot")
        return datetime.fromisoformat(value) if value else None

    def set_last_sent_slot(self, slot: datetime) -> None:
        with self._file_lock:
            data = self._load()
            data["last_sent_slot"] = slot.isoformat()
            self._store(data)

    def _load(self) -> dict:
        if not self.path.exists():
            return {"entries": [], "last_sent_slot": None}
        text = self.path.read_text(encoding="utf-8")
        if not text.strip():
            return {"entries": [], "last_sent_slot": None}
        # A damaged file raises rather than being read as empty, so queued
        # summaries are never silently overwritten.
        raw = json.loads(text)
        return {"entries": list(raw.get("entries") or []), "last_sent_slot": raw.get("last_sent_slot")}

    def _store(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".healing_digest_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2)
            os.replace(tmp, self.path)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise


_store: HealingDigestStore | None = None
_store_lock = threading.Lock()


def get_healing_digest_store() -> HealingDigestStore:
    """The digest queue. JSON only for now, whatever the repository provider."""
    global _store
    with _store_lock:
        if _store is None:
            _store = JsonHealingDigestStore()
        return _store
