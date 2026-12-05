"""
Golden dataset per project (spec 0014, AC-24 to AC-27).

Each project may hold one reference file of test cases, a PDF or a CSV. It lives
at <rag.storage_root>/<project id>/golden_dataset/golden.<format>. The path is
built from the project ID and format, never stored, never taken from a request.
Generated test cases are scored against it with difflib.

There is no default file. A project without a golden file gets an empty
comparison, and a project whose file is gone or broken gets a 409.
"""
from __future__ import annotations

import csv
import io
import logging
import os
import re
import shutil
import threading
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import BinaryIO, Callable
from uuid import UUID, uuid4

logger = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 200
MAX_CSV_ROWS = 5000
MAX_STEPS = 10
READ_CHUNK = 64 * 1024
FORMATS = ("pdf", "csv")
CSV_COLUMNS = ("ref_id", "title", "steps", "expected_result")
UNREADABLE_DETAIL = "Golden file could not be read, upload it again"
EXPECTED_LAYOUT = (
    "No test cases found. A PDF needs TC-<number> blocks, each with a title "
    "(\"To verify ...\"), numbered steps, and an expected result. A CSV needs a "
    "header row with ref_id, title, steps, expected_result."
)

AuditFn = Callable[[str, dict], None]


class GoldenDatasetError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


# ---------------------------------------------------------------- parsing


def parse(path: Path, fmt: str) -> list[dict]:
    """Golden cases from a file on disk. Raises GoldenDatasetError (415, 422)."""
    data = Path(path).read_bytes()
    if fmt == "pdf":
        return parse_pdf(data)
    if fmt == "csv":
        return parse_csv(data)
    raise GoldenDatasetError(415, "Upload a .pdf or .csv file.")


def parse_pdf(data: bytes) -> list[dict]:
    import PyPDF2

    if not data.startswith(b"%PDF"):
        raise GoldenDatasetError(415, "This file is not a real PDF.")
    try:
        reader = PyPDF2.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise GoldenDatasetError(422, "Could not read this PDF")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise GoldenDatasetError(422, f"The PDF has more than {MAX_PDF_PAGES} pages.")
        text = "".join(page.extract_text() or "" for page in reader.pages)
    except GoldenDatasetError:
        raise
    except Exception as exc:
        raise GoldenDatasetError(422, "Could not read this PDF") from exc
    return _extract_pdf_cases(text)


def _extract_pdf_cases(text: str) -> list[dict]:
    """The parser from before spec 0014, unchanged: TC-<number> blocks."""
    text = re.sub(r"\s+", " ", text.replace("\n", " "))
    cases: list[dict] = []
    for match in re.finditer(r"TC-\s*(\d+)\s+(.*?)(?=TC-\s*\d+|$)", text, re.DOTALL):
        ref_id = f"TC-{match.group(1)}"
        content = match.group(2).strip()

        title = ""
        title_match = re.search(r"(To\s+verify\s+[^.]+|To\s+check\s+[^.]+|Test\s+[^.]+)", content, re.IGNORECASE)
        if title_match:
            title = title_match.group(1).strip()

        steps = []
        for step_match in re.finditer(r"(\d+\.\s*[^.]+\.)", content):
            step = re.sub(r"\s+", " ", step_match.group(1).strip())
            if len(step) > 10 and "URL:" not in step:
                steps.append(step)

        expected = ""
        for keyword in ("should", "must", "expected", "successfully", "display", "shown", "page", "message"):
            expected_match = re.search(f"({keyword}[^.]+\\.)", content, re.IGNORECASE)
            if expected_match:
                expected = expected_match.group(1).strip()
                break

        if title or steps or expected:
            cases.append({
                "ref_id": ref_id,
                "title": title or f"Test case {ref_id}",
                "steps": steps[:MAX_STEPS],
                "expected_result": expected or "Expected behavior defined in test case",
            })
    return cases


_STEP_NUMBER = re.compile(r"^\s*\d+\s*[.)]\s*")


def _split_steps(cell: str) -> list[str]:
    parts = re.split(r"\r\n|\r|\n", cell) if re.search(r"[\r\n]", cell) else cell.split(" | ")
    steps = [_STEP_NUMBER.sub("", part).strip() for part in parts]
    return [step for step in steps if step]


def parse_csv(data: bytes) -> list[dict]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise GoldenDatasetError(415, "This file is not a UTF-8 CSV.") from exc

    rows = csv.reader(io.StringIO(text, newline=""), delimiter=",")
    header = next(rows, None)
    columns = [name.strip().lower() for name in (header or [])]
    index: dict[str, int] = {}
    for required in CSV_COLUMNS:
        if columns.count(required) != 1:
            raise GoldenDatasetError(
                422, f"The CSV needs a header row with each of these columns once: {', '.join(CSV_COLUMNS)}."
            )
        index[required] = columns.index(required)

    def cell(row: list[str], name: str) -> str:
        position = index[name]
        return row[position].strip() if position < len(row) else ""

    cases: list[dict] = []
    data_row = 0
    for row in rows:
        if not any(value.strip() for value in row):
            continue
        data_row += 1
        if data_row > MAX_CSV_ROWS:
            raise GoldenDatasetError(422, f"The CSV has more than {MAX_CSV_ROWS} rows.")
        title = cell(row, "title")
        steps = _split_steps(cell(row, "steps"))
        if not title and not steps:
            continue
        cases.append({
            "ref_id": cell(row, "ref_id") or f"ROW-{data_row}",
            "title": title,
            "steps": steps,
            "expected_result": cell(row, "expected_result"),
        })
    return cases


# ---------------------------------------------------------------- matching


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _norm_ref(value) -> str:
    return str(value or "").strip().upper()


def compare(test_case: dict, golden_cases: list[dict]) -> dict:
    """Score one test case ({test_case_ref_id, title, steps, expected_result})."""
    golden = None
    ref_id = _norm_ref(test_case.get("test_case_ref_id"))
    if ref_id:
        # First in the file wins when two golden cases share a ref ID.
        golden = next((g for g in golden_cases if _norm_ref(g["ref_id"]) == ref_id), None)

    title = test_case.get("title") or ""
    steps = list(test_case.get("steps") or [])
    if golden is None:
        best, best_score = None, 0.4
        steps_text = " ".join(steps)
        for candidate in golden_cases:
            score = (
                _similarity(title, candidate["title"]) * 0.3
                + _similarity(steps_text, " ".join(candidate["steps"])) * 0.7
            )
            if score > best_score:
                best, best_score = candidate, score
        golden = best

    if golden is None:
        return {"match_found": False, "similarity_percentage": 0.0}

    title_sim = _similarity(title, golden["title"])
    golden_steps = golden["steps"]
    count = max(len(steps), len(golden_steps))
    step_sims = [
        _similarity(steps[i] if i < len(steps) else "", golden_steps[i] if i < len(golden_steps) else "")
        for i in range(count)
    ]
    steps_sim = sum(step_sims) / len(step_sims) if step_sims else 0.0
    expected_sim = _similarity(test_case.get("expected_result") or "", golden["expected_result"])
    overall = title_sim * 0.2 + steps_sim * 0.6 + expected_sim * 0.2
    return {
        "match_found": True,
        "similarity_percentage": round(overall * 100, 1),
        "title_similarity": round(title_sim * 100, 1),
        "steps_similarity": round(steps_sim * 100, 1),
        "expected_result_similarity": round(expected_sim * 100, 1),
        "golden_test_case": {"ref_id": golden["ref_id"], "title": golden["title"]},
    }


# ---------------------------------------------------------------- service


def summary(project) -> dict | None:
    """The golden dataset summary of a project, or None without a golden file."""
    fmt = getattr(project, "golden_dataset_format", None)
    if not fmt:
        return None
    return {
        "filename": project.golden_dataset_filename,
        "format": fmt,
        "size": project.golden_dataset_size,
        "case_count": project.golden_dataset_case_count,
        "uploaded_at": project.golden_dataset_uploaded_at,
        "uploaded_by": project.golden_dataset_uploaded_by,
    }


def _set_fields(project, values: dict | None) -> None:
    values = values or {}
    for name in ("filename", "format", "size", "case_count", "uploaded_at", "uploaded_by"):
        setattr(project, f"golden_dataset_{name}", values.get(name))


class GoldenDatasetService:
    def __init__(self, repo=None, storage_root: Path | str | None = None):
        self._repo = repo
        self._storage_root = Path(storage_root) if storage_root else None
        self._cache: dict[UUID, tuple[datetime, list[dict]]] = {}
        self._cache_lock = threading.Lock()
        self._project_locks: dict[UUID, threading.Lock] = {}
        self._locks_lock = threading.Lock()

    @property
    def repo(self):
        if self._repo is None:
            from backend.repository.project_repository import get_project_repository

            self._repo = get_project_repository()
        return self._repo

    @property
    def storage_root(self) -> Path:
        if self._storage_root is not None:
            return self._storage_root
        from backend.config.settings import get_settings

        return Path(get_settings().rag.storage_root)

    def folder(self, project_id: UUID) -> Path:
        return self.storage_root / str(project_id) / "golden_dataset"

    def file_path(self, project_id: UUID, fmt: str) -> Path:
        if fmt not in FORMATS:
            raise ValueError(f"unknown golden dataset format: {fmt}")
        return self.folder(project_id) / f"golden.{fmt}"

    def _lock_for(self, project_id: UUID) -> threading.Lock:
        with self._locks_lock:
            return self._project_locks.setdefault(project_id, threading.Lock())

    def _drop_cache(self, project_id: UUID) -> None:
        with self._cache_lock:
            self._cache.pop(project_id, None)

    # ---- upload and remove

    def upload(self, project, stream: BinaryIO, original_filename: str, user_id: UUID | None,
               audit: AuditFn | None = None) -> dict:
        """Check, parse, and store the project's golden file (AC-24, AC-25).
        Raises GoldenDatasetError 413, 415, 422, or 500. On any error the earlier file stays."""
        with self._lock_for(project.id):
            folder = self.folder(project.id)
            folder.mkdir(parents=True, exist_ok=True)
            temp = folder / f"golden.{uuid4().hex}.new"
            try:
                size = 0
                with open(temp, "wb") as out:
                    while chunk := stream.read(READ_CHUNK):
                        size += len(chunk)
                        if size > MAX_BYTES:
                            raise GoldenDatasetError(413, "The golden file is larger than 10 MB.")
                        out.write(chunk)

                extension = Path(original_filename or "").suffix.lower().lstrip(".")
                if extension not in FORMATS:
                    raise GoldenDatasetError(415, "Upload a .pdf or .csv file.")
                cases = parse(temp, extension)
                if not cases:
                    raise GoldenDatasetError(422, EXPECTED_LAYOUT)

                target = self.file_path(project.id, extension)
                backup = folder / "golden.bak"
                had_previous = target.exists()
                if had_previous:
                    shutil.copy2(target, backup)
                os.replace(temp, target)

                previous = summary(project)
                values = {
                    "filename": Path(original_filename).name[:255],
                    "format": extension,
                    "size": size,
                    "case_count": len(cases),
                    "uploaded_at": datetime.now(timezone.utc),
                    "uploaded_by": user_id,
                }
                _set_fields(project, values)
                try:
                    saved = self.repo.update_project(project)
                    if saved is None:
                        raise RuntimeError("project not found while saving its golden dataset")
                except Exception as exc:
                    logger.exception("Golden dataset save failed: project=%s", project.id)
                    _set_fields(project, previous)
                    if had_previous:
                        os.replace(backup, target)
                    else:
                        target.unlink(missing_ok=True)
                    raise GoldenDatasetError(500, "The golden file could not be saved. Try again.") from exc

                backup.unlink(missing_ok=True)
                for other in FORMATS:
                    if other != extension:
                        self.file_path(project.id, other).unlink(missing_ok=True)
                self._drop_cache(project.id)
                logger.info("Golden dataset uploaded: project=%s format=%s cases=%s", project.id, extension, len(cases))
                if audit:
                    audit("GOLDEN_DATASET_UPLOAD", {"filename": values["filename"], "case_count": len(cases)})
                return summary(project)
            finally:
                temp.unlink(missing_ok=True)

    def remove(self, project, audit: AuditFn | None = None) -> None:
        """Clear the six fields, then delete the file. Safe to repeat."""
        with self._lock_for(project.id):
            previous = summary(project)
            if previous is not None:
                _set_fields(project, None)
                self.repo.update_project(project)
            for fmt in FORMATS:
                self.file_path(project.id, fmt).unlink(missing_ok=True)
            self._drop_cache(project.id)
            if previous is not None:
                logger.info("Golden dataset removed: project=%s", project.id)
                if audit:
                    audit("GOLDEN_DATASET_DELETE", {"filename": previous["filename"], "case_count": previous["case_count"]})

    # ---- comparison

    def golden_cases(self, project) -> list[dict] | None:
        """The parsed golden cases, cached by uploaded_at. None without a golden file.
        Raises GoldenDatasetError 409 when the file is missing or no longer parses."""
        fmt = getattr(project, "golden_dataset_format", None)
        if not fmt:
            return None
        uploaded_at = project.golden_dataset_uploaded_at
        with self._cache_lock:
            cached = self._cache.get(project.id)
        if cached and cached[0] == uploaded_at:
            return cached[1]
        try:
            cases = parse(self.file_path(project.id, fmt), fmt)
            if not cases:
                raise GoldenDatasetError(422, EXPECTED_LAYOUT)
        except (OSError, GoldenDatasetError, ValueError) as exc:
            logger.warning("Golden file unreadable: project=%s format=%s error=%s", project.id, fmt, exc)
            raise GoldenDatasetError(409, UNREADABLE_DETAIL) from exc
        with self._cache_lock:
            self._cache[project.id] = (uploaded_at, cases)
        return cases

    def compare_project(self, project, test_cases: list[dict]) -> dict[str, dict]:
        """Map of test case ID to result. {} without a golden file (AC-26)."""
        golden = self.golden_cases(project)
        if golden is None:
            return {}
        return {str(tc["id"]): compare(tc, golden) for tc in test_cases}
