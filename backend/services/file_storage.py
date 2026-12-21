"""
Where the content of run files is kept (spec 0026).

`LocalFileStorage` keeps it on this machine, in the same folder capture writes
to. `SupabaseFileStorage` keeps it in a private Supabase Storage bucket and is
the only code that talks to it. Errors carry a class and an HTTP status only,
never an address or the key (AC-4).
"""

from __future__ import annotations

import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, NamedTuple, Protocol

import httpx

from backend.services import workspace_paths


class StorageUnavailable(Exception):
    """Storage could not be reached, or refused the request."""


class StorageObjectMissing(Exception):
    """Storage answered, and has no such object."""


class StoredObject(NamedTuple):
    status_code: int  # 200, 206 for a range, or 416 for a range past the end
    headers: dict[str, str]
    chunks: Iterator[bytes]


class FileStorage(Protocol):
    def prepare(self) -> None:
        """Make storage ready. Raises StorageUnavailable."""

    def upload(self, object_path: str, source: Path, content_type: str) -> None:
        """Store or replace one object."""

    def open(self, object_path: str, byte_range: str | None = None) -> StoredObject:
        """Read one object. `byte_range` is a `Range` header value."""

    def delete(self, object_paths: list[str]) -> None:
        """Delete objects. One that is already gone counts as deleted."""

    def list(self) -> list[ListedObject]:
        """Every object, with when it was made."""


class ListedObject(NamedTuple):
    object_path: str
    created_at: datetime


class LocalFileStorage:
    """The local copy is the stored file, so a `stored` file must keep its
    local copy here. Readers look on disk before they ask storage."""

    def __init__(self, root: Path | None = None):
        self.root = Path(root or workspace_paths.RUN_FILES_ROOT)

    def prepare(self) -> None:
        pass

    def upload(self, object_path: str, source: Path, content_type: str) -> None:
        target = self.root / object_path
        try:
            if source.resolve(strict=True) == target.resolve():
                return
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        except OSError as exc:
            raise StorageUnavailable(type(exc).__name__) from None

    def open(self, object_path: str, byte_range: str | None = None) -> StoredObject:
        raise StorageObjectMissing(object_path)

    def delete(self, object_paths: list[str]) -> None:
        for object_path in object_paths:
            try:
                (self.root / object_path).unlink(missing_ok=True)
            except OSError as exc:
                raise StorageUnavailable(type(exc).__name__) from None

    def list(self) -> list[ListedObject]:
        """Every file below the root, as `{project_id}/{name}`. Capture's
        temporary `.part` files count too, so one left by a crash is removed."""
        listed = []
        try:
            for project in self.root.iterdir() if self.root.is_dir() else []:
                for path in project.iterdir() if project.is_dir() else []:
                    if path.is_file():
                        made = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
                        listed.append(ListedObject(f"{project.name}/{path.name}", made))
        except OSError as exc:
            raise StorageUnavailable(type(exc).__name__) from None
        return listed


_PASSED_ON_HEADERS = ("content-length", "content-range", "accept-ranges", "etag", "last-modified")


class SupabaseFileStorage:
    def __init__(
        self, url: str, secret_key: str, bucket: str, max_file_mb: int, transport: httpx.BaseTransport | None = None,
    ):
        self._bucket = bucket
        self._max_file_bytes = max_file_mb * 1024 * 1024
        self._client = httpx.Client(
            base_url=f"{url.rstrip('/')}/storage/v1",
            headers={"apikey": secret_key},  # never `Authorization`: a secret key is not a JWT
            timeout=httpx.Timeout(60, connect=10),
            transport=transport,
        )
        self._is_ready = False
        self._ready_lock = threading.Lock()

    def prepare(self) -> None:
        """Create the private bucket when it is missing."""
        with self._ready_lock:
            if self._is_ready:
                return
            found = self._send("GET", f"/bucket/{self._bucket}")
            if _status(found) == 404:
                created = self._send("POST", "/bucket", json={
                    "id": self._bucket, "name": self._bucket, "public": False, "file_size_limit": self._max_file_bytes,
                })
                if _status(created) != 409:  # 409: another process made it just now
                    _check(created)
            else:
                _check(found)
                if found.json().get("public") is not False:
                    raise StorageUnavailable("BucketIsNotPrivate")
            self._is_ready = True

    def upload(self, object_path: str, source: Path, content_type: str) -> None:
        self.prepare()
        with open(source, "rb") as content:
            _check(self._send(
                "POST", self._object(object_path), content=content,
                headers={"Content-Type": content_type, "x-upsert": "true"},
            ))

    def open(self, object_path: str, byte_range: str | None = None) -> StoredObject:
        # The bytes are passed on as they come, so they must not be compressed.
        headers = {"Accept-Encoding": "identity"}
        if byte_range:
            headers["Range"] = byte_range
        try:
            response = self._client.send(
                self._client.build_request("GET", self._object(object_path), headers=headers), stream=True,
            )
            if response.status_code >= 400 and response.status_code != 416:
                response.read()
                response.close()
        except httpx.HTTPError as exc:
            raise StorageUnavailable(type(exc).__name__) from None
        status = _status(response)
        if status == 404:
            raise StorageObjectMissing(object_path)
        if status != 416:
            _check(response)
        passed_on = {name: response.headers[name] for name in _PASSED_ON_HEADERS if name in response.headers}

        def chunks() -> Iterator[bytes]:
            try:
                yield from response.iter_raw()
            except httpx.HTTPError as exc:
                raise StorageUnavailable(type(exc).__name__) from None
            finally:
                response.close()

        return StoredObject(response.status_code, passed_on, chunks())

    def delete(self, object_paths: list[str]) -> None:
        if object_paths:
            # An object that is already gone is left out of the answer, not an error.
            _check(self._send("DELETE", f"/object/{self._bucket}", json={"prefixes": object_paths}))

    def list(self) -> list[ListedObject]:
        """Objects sit one folder deep, `{project_id}/{name}`, so each project
        folder is listed in turn. A folder comes back without an id."""
        listed = []
        for folder in self._list_page(""):
            if folder.get("id") is None and folder.get("name"):
                for item in self._list_page(f"{folder['name']}/"):
                    if item.get("id") is not None:
                        made = _parse_time(item.get("created_at"))
                        listed.append(ListedObject(f"{folder['name']}/{item['name']}", made))
        return listed

    def _list_page(self, prefix: str) -> Iterator[dict]:
        offset = 0
        while True:
            response = self._send("POST", f"/object/list/{self._bucket}", json={
                "prefix": prefix, "limit": _LIST_PAGE, "offset": offset,
                "sortBy": {"column": "name", "order": "asc"},
            })
            _check(response)
            items = response.json()
            yield from items
            if len(items) < _LIST_PAGE:
                return
            offset += _LIST_PAGE

    def _object(self, object_path: str) -> str:
        return f"/object/{self._bucket}/{object_path}"

    def _send(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            return self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise StorageUnavailable(type(exc).__name__) from None


_LIST_PAGE = 1000


def _parse_time(value: str | None) -> datetime:
    """When it can't be read, the object counts as new, so it is kept."""
    try:
        made = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(timezone.utc)
    return made if made.tzinfo else made.replace(tzinfo=timezone.utc)


def _status(response: httpx.Response) -> int:
    """Storage reports some errors as a 400 with the real status in the body."""
    if response.status_code == 400:
        try:
            return int(response.json()["statusCode"])
        except (ValueError, KeyError, TypeError):
            pass
    return response.status_code


def _check(response: httpx.Response) -> None:
    if response.status_code >= 400:
        raise StorageUnavailable(f"HTTP {_status(response)}")


_storage: FileStorage | None = None
_storage_lock = threading.Lock()


def get_file_storage() -> FileStorage:
    """The storage named by `storage.provider`. Raises RuntimeError when
    Supabase is chosen without its settings. Startup asks first, so it stops there."""
    global _storage
    with _storage_lock:
        if _storage is None:
            _storage = _configured_storage()
        return _storage


def _configured_storage() -> FileStorage:
    from backend.config.settings import get_settings

    config = get_settings().storage
    if config.provider == "local":
        return LocalFileStorage()
    missing = [name for name, value in (
        ("SUPABASE_URL", config.supabase_url), ("SUPABASE_SECRET_KEY", config.supabase_secret_key),
    ) if not value]
    if missing:
        raise RuntimeError(f"STORAGE_PROVIDER is supabase, but .env has no {' or '.join(missing)}")
    return SupabaseFileStorage(config.supabase_url, config.supabase_secret_key, config.bucket, config.max_file_mb)


def set_file_storage(storage: FileStorage | None) -> None:
    """Swap the storage in tests. None means the configured one."""
    global _storage
    with _storage_lock:
        _storage = storage
