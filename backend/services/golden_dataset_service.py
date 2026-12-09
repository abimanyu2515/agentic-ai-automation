"""
Golden dataset per project (spec 0023): parsing, row checks, import preview
and confirm, and the golden case list.

Every project keeps its own golden cases in the golden repository; nothing is
loaded at startup and no project is ever compared with another's data.

An import is two steps. `preview` parses an uploaded file in memory, checks
every row, and stores nothing. `confirm` checks the (possibly edited) rows
again, skips the invalid ones, and writes the rest with Merge or Replace all
or nothing, inside the repository's `mutate` so the 2,000 case cap is checked
against the set it writes over.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import PurePath
from typing import Callable, Iterable
from uuid import UUID

from backend.models.golden import (
    REF_ID_MAX,
    TITLE_MAX,
    GoldenCaseInput,
    GoldenImportConfirm,
    GoldenImportPreview,
    GoldenImportResult,
    GoldenPromoteRequest,
    GoldenPromoteResult,
    GoldenPromoteSkip,
    GoldenRow,
    GoldenSource,
    GoldenTestCase,
)
from backend.repository.golden_repository import GoldenRepository, get_golden_repository

SUPPORTED_EXTENSIONS = (".csv", ".xlsx", ".json", ".pdf", ".docx")
REQUIRED_COLUMNS = ("title", "steps", "expected_result")
OPTIONAL_COLUMNS = ("ref_id", "preconditions")
_ITEM_PREFIX = re.compile(r"^\s*(?:\d+\s*[.)]|-)\s*")
_GD_ID = re.compile(r"^GD-(\d+)$", re.IGNORECASE)
# Extensions whose preview rows come from the LLM, so their provenance is kept (AC-24).
_LLM_EXTENSIONS = (".pdf", ".docx")


class GoldenImportError(Exception):
    """An import request the route answers with `status_code` and `detail`."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class GoldenCapExceeded(GoldenImportError):
    def __init__(self, max_cases: int, would_have: int):
        super().__init__(
            422, f"A project can hold at most {max_cases} golden cases; this would leave {would_have}"
        )


@dataclass(frozen=True)
class GoldenLimits:
    max_upload_bytes: int = 10 * 1024 * 1024
    max_cases: int = 2000

    @classmethod
    def from_settings(cls) -> "GoldenLimits":
        from backend.config.settings import get_settings

        config = get_settings().golden_dataset
        return cls(max_upload_bytes=config.max_upload_mb * 1024 * 1024, max_cases=config.max_cases)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def extension_of(filename: str) -> str:
    return PurePath(filename or "").suffix.lower()


def check_extension(filename: str) -> str:
    """AC-5: the extension is checked before anything is read."""
    extension = extension_of(filename)
    if extension not in SUPPORTED_EXTENSIONS:
        raise GoldenImportError(
            415, f"Unsupported file type {extension or '(none)'}; use CSV, XLSX, JSON, PDF, or DOCX"
        )
    return extension


def read_limited(stream, max_bytes: int) -> bytes:
    """AC-5: reads at most `max_bytes` plus 1 byte; more than the limit answers 413."""
    data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise GoldenImportError(413, f"File is larger than {max_bytes // (1024 * 1024)} MB")
    return data


def _cell(value) -> str:
    return "" if value is None else str(value).strip()


def split_items(text: str) -> list[str]:
    """AC-3: each line is one item; a leading `1.`, `2)`, or `-` is stripped."""
    items = []
    for line in (text or "").splitlines():
        item = _ITEM_PREFIX.sub("", line, count=1).strip()
        if item:
            items.append(item)
    return items


def _items(value) -> list[str]:
    if isinstance(value, list):
        return [item for item in (_cell(v) for v in value) if item]
    return split_items(_cell(value))


def _row_from_mapping(values: dict) -> GoldenRow:
    ref_id = _cell(values.get("ref_id"))
    return GoldenRow(
        ref_id=ref_id or None,
        title=_cell(values.get("title")),
        preconditions=_items(values.get("preconditions")),
        steps=_items(values.get("steps")),
        expected_result=_cell(values.get("expected_result")),
    )


def _rows_from_table(header: list, records: Iterable[list]) -> list[GoldenRow]:
    names = [_cell(name).lower() for name in header]
    missing = [column for column in REQUIRED_COLUMNS if column not in names]
    if missing:
        raise GoldenImportError(422, f"Missing required columns: {', '.join(missing)}")
    index = {name: names.index(name) for name in (*REQUIRED_COLUMNS, *OPTIONAL_COLUMNS) if name in names}
    rows = []
    for record in records:
        record = list(record)
        if not any(_cell(value) for value in record):
            continue
        values = {name: record[i] if i < len(record) else None for name, i in index.items()}
        rows.append(_row_from_mapping(values))
    return rows


def parse_csv(data: bytes) -> list[GoldenRow]:
    """AC-3: UTF-8 with any BOM stripped, comma separated."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise GoldenImportError(422, "The CSV file is not UTF-8 text")
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader, None)
    if header is None:
        raise GoldenImportError(422, f"Missing required columns: {', '.join(REQUIRED_COLUMNS)}")
    return _rows_from_table(header, reader)


def parse_xlsx(data: bytes) -> list[GoldenRow]:
    """AC-3: the first sheet only, formula results rather than formulas."""
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise GoldenImportError(422, "The XLSX file could not be read")
    try:
        sheet = workbook.worksheets[0]
        records = sheet.iter_rows(values_only=True)
        header = next(records, None)
        if header is None:
            raise GoldenImportError(422, f"Missing required columns: {', '.join(REQUIRED_COLUMNS)}")
        return _rows_from_table(list(header), records)
    finally:
        workbook.close()


def parse_json(data: bytes) -> list[GoldenRow]:
    """AC-6: an array of objects, or `{"cases": [...]}`, with the CSV column keys."""
    try:
        raw = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise GoldenImportError(422, "The JSON file could not be read")
    if isinstance(raw, dict):
        raw = raw.get("cases")
    if not isinstance(raw, list) or not all(isinstance(item, dict) for item in raw):
        raise GoldenImportError(422, 'The JSON file must hold an array of objects or {"cases": [...]}')
    rows = []
    for item in raw:
        values = {str(k).strip().lower(): v for k, v in item.items()}
        rows.append(_row_from_mapping(values))
    return rows


def check_rows(rows: list[GoldenRow]) -> list[GoldenRow]:
    """AC-4: sets `errors` on every row. A ref id already used by an earlier
    row of the same list (trimmed, case insensitive) is an error."""
    seen: set[str] = set()
    checked = []
    for row in rows:
        row = row.model_copy(deep=True)
        row.ref_id = (row.ref_id or "").strip() or None
        row.title = (row.title or "").strip()
        row.expected_result = (row.expected_result or "").strip()
        row.steps = [s.strip() for s in row.steps if s and s.strip()]
        row.preconditions = [p.strip() for p in row.preconditions if p and p.strip()]
        errors = []
        if not row.title:
            errors.append("Title is required")
        elif len(row.title) > TITLE_MAX:
            errors.append(f"Title is longer than {TITLE_MAX} characters")
        if not row.steps:
            errors.append("At least one step is required")
        if not row.expected_result:
            errors.append("Expected result is required")
        if row.ref_id:
            key = row.ref_id.lower()
            if len(row.ref_id) > REF_ID_MAX:
                errors.append(f"Ref id is longer than {REF_ID_MAX} characters")
            elif key in seen:
                errors.append(f"Ref id {row.ref_id} is used by an earlier row")
            seen.add(key)
        row.errors = errors
        checked.append(row)
    return checked


def next_gd_ref(existing_refs: Iterable[str]) -> Callable[[], str]:
    """Hands out `GD-001` style ids after the highest one already used."""
    highest = 0
    taken = set()
    for ref in existing_refs:
        taken.add(ref.lower())
        match = _GD_ID.match(ref or "")
        if match:
            highest = max(highest, int(match.group(1)))
    counter = [highest]

    def take() -> str:
        while True:
            counter[0] += 1
            ref = f"GD-{counter[0]:03d}"
            if ref.lower() not in taken:
                taken.add(ref.lower())
                return ref

    return take


def _allowed_provenance(source: str, source_ref: str) -> bool:
    """Value sourcing: provenance is echoed only for LLM extracted rows."""
    if source == GoldenSource.JIRA.value:
        return True
    return source == GoldenSource.UPLOAD.value and extension_of(source_ref) in _LLM_EXTENSIONS


def _row_source_ref(row: GoldenRow, source: GoldenSource, request_ref: str | None) -> str | None:
    """AC-8: a Jira row's source ref is its own Jira key; any other row takes
    the request's (the file name or the JQL)."""
    if source == GoldenSource.JIRA and row.source_ref and row.source_ref.strip():
        return row.source_ref.strip()
    return request_ref


class GoldenDatasetService:
    def __init__(
        self,
        repo: GoldenRepository | None = None,
        limits: GoldenLimits | None = None,
        extractor=None,
        jira=None,
    ):
        self._repo = repo
        self._limits = limits
        self._extractor = extractor
        self._jira = jira

    @property
    def extractor(self):
        if self._extractor is None:
            from backend.services.golden_extraction import GoldenExtractor

            self._extractor = GoldenExtractor()
        return self._extractor

    @property
    def jira(self):
        if self._jira is None:
            from backend.services.jira_service import JiraService

            self._jira = JiraService()
        return self._jira

    @property
    def repo(self) -> GoldenRepository:
        return self._repo or get_golden_repository()

    @property
    def limits(self) -> GoldenLimits:
        return self._limits or GoldenLimits.from_settings()

    # --- Reading ---------------------------------------------------------

    def list_cases(self, project_id: UUID) -> list[GoldenTestCase]:
        return self.repo.list_cases(project_id)

    @staticmethod
    def counts_by_source(cases: list[GoldenTestCase]) -> dict[str, int]:
        counts = {source.value: 0 for source in GoldenSource}
        for case in cases:
            counts[case.source.value] += 1
        return counts

    def list_view(
        self, project_id: UUID, test_cases: list, *, gaps_only: bool = False, limit: int = 50, offset: int = 0,
        scoring=None,
    ) -> dict:
        """The panel's list: a page of golden cases, the total, counts by
        source, and the summary (AC-22). `gaps_only` lists only coverage gaps."""
        if scoring is None:
            from backend.services.golden_scoring_service import GoldenScoringService

            scoring = GoldenScoringService(repo=self.repo)
        cases = self.repo.list_cases(project_id)
        summary, gaps = scoring.summary(cases, test_cases, self.repo.list_scores(project_id))
        listed = [case for case in cases if case.id in gaps] if gaps_only and summary["scored_count"] else cases
        return {
            "items": [case.model_dump(mode="json") for case in listed[offset:offset + limit]],
            "total": len(listed),
            "counts_by_source": self.counts_by_source(cases),
            "summary": summary,
        }

    # --- Import ----------------------------------------------------------

    def preview_upload(self, filename: str, data: bytes) -> GoldenImportPreview:
        """AC-3 to AC-7: parse in memory and check every row; stores nothing.
        CSV, XLSX, and JSON are parsed without the LLM; PDF and DOCX rows come
        from LLM extraction and carry its provenance."""
        from backend.services.golden_extraction import ExtractionError, docx_segments, pdf_segments

        extension = check_extension(filename)
        source_ref = PurePath(filename).name
        if extension == ".csv":
            return self._preview(parse_csv(data), source_ref)
        if extension == ".xlsx":
            return self._preview(parse_xlsx(data), source_ref)
        if extension == ".json":
            return self._preview(parse_json(data), source_ref)
        try:
            segments = pdf_segments(data) if extension == ".pdf" else docx_segments(data)
            result = self.extractor.extract_document(segments)
        except ExtractionError as exc:
            raise GoldenImportError(422, exc.detail)
        return self._preview(result.rows, source_ref, result.warnings)

    def preview_jira(self, jql: str) -> GoldenImportPreview:
        """AC-8: the issues a JQL finds, one golden case each, through the same
        LLM extraction. Each row's ref id and source ref are its Jira key."""
        from backend.config.settings import get_settings
        from backend.services.golden_extraction import ExtractionError
        from backend.services.jira_service import JiraSearchError

        jql = (jql or "").strip()
        if not jql:
            raise GoldenImportError(422, "Enter a JQL query")
        jira = self.jira
        if getattr(jira, "mock_mode", False):
            raise GoldenImportError(422, "Jira is not configured")
        try:
            issues = jira.search_issues_all(
                jql, limit=self.limits.max_cases, page_size=get_settings().golden_dataset.jira_page_size,
            )
        except JiraSearchError as exc:
            raise GoldenImportError(422, exc.message)
        if not issues:
            return self._preview([], jql)
        try:
            result = self.extractor.extract_jira(issues)
        except ExtractionError as exc:
            raise GoldenImportError(422, exc.detail)
        return self._preview(result.rows, jql, result.warnings)

    @staticmethod
    def _preview(rows: list[GoldenRow], source_ref: str, warnings: list[str] | None = None) -> GoldenImportPreview:
        checked = check_rows(rows)
        invalid = sum(1 for row in checked if row.errors)
        return GoldenImportPreview(
            rows=checked,
            source_ref=source_ref,
            counts={"valid": len(checked) - invalid, "invalid": invalid},
            warnings=list(warnings or []),
        )

    def confirm(self, project_id: UUID, request: GoldenImportConfirm, user_email: str) -> GoldenImportResult:
        """AC-9, AC-11: Merge or Replace, all or nothing, rows checked again."""
        checked = check_rows(request.rows)
        valid = [row for row in checked if not row.errors]
        skipped = len(checked) - len(valid)
        keep_provenance = _allowed_provenance(request.source, request.source_ref)
        source = GoldenSource(request.source)
        source_ref = request.source_ref.strip() or None
        max_cases = self.limits.max_cases

        def apply(current: list[GoldenTestCase]):
            result = GoldenImportResult(skipped=skipped)
            now = _utc_now()
            if request.mode == "replace":
                result.deleted = len(current)
                cases: list[GoldenTestCase] = []
            else:
                cases = list(current)
            by_ref = {case.ref_id.strip().lower(): i for i, case in enumerate(cases)}
            new_rows = []
            for row in valid:
                provenance = row.ai_provenance if keep_provenance else {}
                index = by_ref.get(row.ref_id.lower()) if row.ref_id else None
                if index is not None:
                    cases[index] = cases[index].model_copy(update={
                        "title": row.title,
                        "preconditions": row.preconditions,
                        "steps": row.steps,
                        "expected_result": row.expected_result,
                        "ai_provenance": provenance,
                        "updated_at": now,
                    })
                    result.updated += 1
                else:
                    new_rows.append((row, provenance))
            take = next_gd_ref([case.ref_id for case in cases] + [r.ref_id for r, _ in new_rows if r.ref_id])
            for row, provenance in new_rows:
                cases.append(GoldenTestCase(
                    project_id=project_id,
                    ref_id=row.ref_id or take(),
                    title=row.title,
                    preconditions=row.preconditions,
                    steps=row.steps,
                    expected_result=row.expected_result,
                    source=source,
                    source_ref=_row_source_ref(row, source, source_ref),
                    ai_provenance=provenance,
                    created_by=user_email,
                    created_at=now,
                    updated_at=now,
                ))
                result.added += 1
            if len(cases) > max_cases:
                raise GoldenCapExceeded(max_cases, len(cases))
            return cases, result

        return self.repo.mutate(project_id, apply)

    # --- Hand edits (AC-13) ----------------------------------------------

    @staticmethod
    def _checked_input(body: GoldenCaseInput) -> GoldenRow:
        row = check_rows([GoldenRow(**body.model_dump())])[0]
        if row.errors:
            raise GoldenImportError(422, "; ".join(row.errors))
        return row

    @staticmethod
    def _ref_taken(cases: list[GoldenTestCase], ref_id: str, except_id: UUID | None = None) -> bool:
        key = ref_id.strip().lower()
        return any(case.ref_id.strip().lower() == key and case.id != except_id for case in cases)

    def add_case(self, project_id: UUID, body: GoldenCaseInput, user_email: str) -> GoldenTestCase:
        """A hand written golden case: `source: manual`, no AI label."""
        row = self._checked_input(body)
        max_cases = self.limits.max_cases

        def apply(current: list[GoldenTestCase]):
            if row.ref_id and self._ref_taken(current, row.ref_id):
                raise GoldenImportError(409, f"Ref id {row.ref_id} is already used by another golden case")
            if len(current) + 1 > max_cases:
                raise GoldenCapExceeded(max_cases, len(current) + 1)
            now = _utc_now()
            case = GoldenTestCase(
                project_id=project_id,
                ref_id=row.ref_id or next_gd_ref(c.ref_id for c in current)(),
                title=row.title,
                preconditions=row.preconditions,
                steps=row.steps,
                expected_result=row.expected_result,
                source=GoldenSource.MANUAL,
                created_by=user_email,
                created_at=now,
                updated_at=now,
            )
            return [*current, case], case

        return self.repo.mutate(project_id, apply)

    def update_case(self, project_id: UUID, golden_id: UUID, body: GoldenCaseInput, user_email: str) -> GoldenTestCase:
        """An edit keeps `source` and `source_test_case_id` (so the self match
        skip still applies) and may change `ref_id`. An LLM extracted case
        keeps its label, marked as edited by this person (spec 0017)."""
        row = self._checked_input(body)

        def apply(current: list[GoldenTestCase]):
            index = next((i for i, case in enumerate(current) if case.id == golden_id), None)
            if index is None:
                raise GoldenImportError(404, "Golden case not found")
            ref_id = row.ref_id or current[index].ref_id
            if self._ref_taken(current, ref_id, except_id=golden_id):
                raise GoldenImportError(409, f"Ref id {ref_id} is already used by another golden case")
            case = current[index].model_copy(update={
                "ref_id": ref_id,
                "title": row.title,
                "preconditions": row.preconditions,
                "steps": row.steps,
                "expected_result": row.expected_result,
                "updated_at": _utc_now(),
            })
            from backend.services.ai_provenance import mark_edited

            mark_edited(case, "content", user_email)
            updated = list(current)
            updated[index] = case
            return updated, case

        return self.repo.mutate(project_id, apply)

    def delete_case(self, project_id: UUID, golden_id: UUID) -> None:
        def apply(current: list[GoldenTestCase]):
            kept = [case for case in current if case.id != golden_id]
            if len(kept) == len(current):
                raise GoldenImportError(404, "Golden case not found")
            return kept, None

        self.repo.mutate(project_id, apply)

    def delete_all(self, project_id: UUID) -> int:
        return self.repo.mutate(project_id, lambda current: ([], len(current)))

    # --- Promote (AC-14) -------------------------------------------------

    def promote(
        self, project_id: UUID, request: GoldenPromoteRequest, test_cases: list, user_email: str,
    ) -> GoldenPromoteResult:
        """Stores a frozen copy of each approved test case. `test_cases` are the
        project's own; an id outside them answers 404 before anything is
        written. A test case that already has a golden copy refreshes it."""
        from backend.services.approval_service import is_approved

        by_id = {tc.id: tc for tc in test_cases}
        wanted = list(dict.fromkeys(request.test_case_ids))
        missing = [str(tid) for tid in wanted if tid not in by_id]
        if missing:
            raise GoldenImportError(404, f"Test case not found: {', '.join(missing)}")
        max_cases = self.limits.max_cases

        def apply(current: list[GoldenTestCase]):
            result = GoldenPromoteResult()
            cases = list(current)
            copy_of = {case.source_test_case_id: i for i, case in enumerate(cases) if case.source_test_case_id}
            now = _utc_now()
            fresh: list[tuple] = []
            for tid in wanted:
                tc = by_id[tid]
                if not is_approved(tc):
                    result.skipped.append(GoldenPromoteSkip(test_case_id=tid, reason="not approved"))
                    continue
                row = check_rows([GoldenRow(
                    title=tc.title,
                    preconditions=list(tc.preconditions or []),
                    steps=list(tc.steps or []),
                    expected_result=tc.expected_result or "",
                )])[0]
                if row.errors:
                    result.skipped.append(GoldenPromoteSkip(test_case_id=tid, reason="; ".join(row.errors)))
                    continue
                content = {
                    "title": row.title,
                    "preconditions": row.preconditions,
                    "steps": row.steps,
                    "expected_result": row.expected_result,
                }
                index = copy_of.get(tid)
                if index is not None:
                    cases[index] = cases[index].model_copy(update={
                        **content, "source_ref": tc.test_case_ref_id or None, "updated_at": now,
                    })
                    result.refreshed += 1
                else:
                    fresh.append((tc, content))
            taken = {case.ref_id.strip().lower() for case in cases}
            take = next_gd_ref(case.ref_id for case in cases)
            for tc, content in fresh:
                tc_ref = (tc.test_case_ref_id or "").strip()
                if tc_ref and len(tc_ref) <= REF_ID_MAX and tc_ref.lower() not in taken:
                    ref_id = tc_ref
                else:
                    ref_id = take()
                taken.add(ref_id.lower())
                cases.append(GoldenTestCase(
                    project_id=project_id,
                    ref_id=ref_id,
                    **content,
                    source=GoldenSource.PROMOTE,
                    source_ref=tc_ref or None,
                    source_test_case_id=tc.id,
                    created_by=user_email,
                    created_at=now,
                    updated_at=now,
                ))
                result.promoted += 1
            if len(cases) > max_cases:
                raise GoldenCapExceeded(max_cases, len(cases))
            return cases, result

        return self.repo.mutate(project_id, apply)


def template_csv() -> str:
    """AC-12: the five import headers and one example row."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(["ref_id", "title", "preconditions", "steps", "expected_result"])
    writer.writerow([
        "GD-001",
        "Sign in with a valid account",
        "1. A user account exists\n2. The user is signed out",
        "1. Open the sign in page\n2. Enter the email and password\n3. Select Sign in",
        "The dashboard opens and shows the user's name",
    ])
    return buffer.getvalue()
