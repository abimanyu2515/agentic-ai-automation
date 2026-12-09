"""PostgreSQL visual regression store (spec 0013).

Each call uses its own short lived session. Any failure rolls the session back
and closes it before the error is raised, so a failed transaction is never reused.
"""

from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from backend.database.request_session import data_session
from backend.database.db_models import VisualBaselineDB, VisualReportDB
from backend.models.visual import VisualBaseline, VisualReport, VisualReportStatus, VisualSource
from backend.repository.visual_repository import ActiveVisualScanExists, VisualRepository

_ACTIVE = (VisualReportStatus.QUEUED.value, VisualReportStatus.RUNNING.value)

_REPORT_COLUMNS = (
    "project_id", "source", "execution_id", "batch_id", "test_case_id", "status", "error",
    "login_status", "viewport", "gate_mode", "threshold_percent", "scanned", "pages", "counts",
    "truncated", "created_by", "created_at", "finished_at",
)
_REPORT_JSON = {"pages", "counts"}
_BASELINE_COLUMNS = (
    "project_id", "path_key", "url", "viewport", "version", "image_file", "width", "height",
    "active", "source_report_id", "approved_by", "approved_at",
)


def _report(row: VisualReportDB) -> VisualReport:
    return VisualReport.model_validate({"id": row.id, **{name: getattr(row, name) for name in _REPORT_COLUMNS}})


def _report_columns(report: VisualReport) -> dict:
    as_json = report.model_dump(mode="json", include=_REPORT_JSON)
    plain = report.model_dump(exclude={"id", *_REPORT_JSON})
    values = {**plain, **as_json}
    for name in ("source", "gate_mode", "status"):
        values[name] = getattr(values[name], "value", values[name])
    return {name: values[name] for name in _REPORT_COLUMNS}


def _baseline(row: VisualBaselineDB) -> VisualBaseline:
    return VisualBaseline.model_validate({"id": row.id, **{name: getattr(row, name) for name in _BASELINE_COLUMNS}})


def _baseline_columns(baseline: VisualBaseline) -> dict:
    values = baseline.model_dump(exclude={"id"})
    return {name: values[name] for name in _BASELINE_COLUMNS}


def _key(project_id, path_key, viewport):
    return (
        VisualBaselineDB.project_id == project_id,
        VisualBaselineDB.path_key == path_key,
        VisualBaselineDB.viewport == viewport,
    )


class PostgresVisualRepository(VisualRepository):
    @contextmanager
    def _session(self):
        # The request's session inside a request, else a short one (spec 0022).
        with data_session() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    # ---- reports -------------------------------------------------------
    def get(self, report_id):
        with self._session() as session:
            row = session.get(VisualReportDB, report_id)
            return _report(row) if row else None

    def get_by_execution(self, execution_id):
        with self._session() as session:
            row = session.scalar(select(VisualReportDB).where(VisualReportDB.execution_id == execution_id))
            return _report(row) if row else None

    def save(self, report):
        columns = _report_columns(report)
        with self._session() as session:
            row = session.get(VisualReportDB, report.id)
            if row is None:
                session.add(VisualReportDB(id=report.id, **columns))
            else:
                for name, value in columns.items():
                    setattr(row, name, value)
        return report

    def list_reports(self, project_id, source=None, limit=20, offset=0):
        with self._session() as session:
            where = [VisualReportDB.project_id == project_id]
            if source is not None:
                where.append(VisualReportDB.source == VisualSource(source).value)
            total = session.scalar(select(func.count()).select_from(VisualReportDB).where(*where)) or 0
            stmt = (
                select(VisualReportDB).where(*where)
                .order_by(VisualReportDB.created_at.desc()).offset(offset).limit(limit)
            )
            return [_report(row) for row in session.scalars(stmt).all()], int(total)

    def list_by_batch(self, project_id, batch_id):
        if not batch_id:
            return []
        with self._session() as session:
            stmt = (
                select(VisualReportDB)
                .where(VisualReportDB.project_id == project_id, VisualReportDB.batch_id == batch_id)
                .order_by(VisualReportDB.created_at)
            )
            return [_report(row) for row in session.scalars(stmt).all()]

    def list_active_scans(self, project_id=None):
        with self._session() as session:
            where = [VisualReportDB.source == VisualSource.SCAN.value, VisualReportDB.status.in_(_ACTIVE)]
            if project_id is not None:
                where.append(VisualReportDB.project_id == project_id)
            stmt = select(VisualReportDB).where(*where).order_by(VisualReportDB.created_at)
            return [_report(row) for row in session.scalars(stmt).all()]

    def save_new_scan(self, report):
        """The partial unique index `uq_visual_reports_active_scan` refuses a second
        queued or running check, even across worker processes (AC-9)."""
        try:
            with self._session() as session:
                session.add(VisualReportDB(id=report.id, **_report_columns(report)))
        except IntegrityError as exc:
            raise ActiveVisualScanExists(str(report.project_id)) from exc
        return report

    # ---- baselines -----------------------------------------------------
    def get_baseline(self, baseline_id):
        with self._session() as session:
            row = session.get(VisualBaselineDB, baseline_id)
            return _baseline(row) if row else None

    def get_active_baseline(self, project_id, path_key, viewport):
        with self._session() as session:
            row = session.scalar(
                select(VisualBaselineDB).where(*_key(project_id, path_key, viewport), VisualBaselineDB.active.is_(True))
            )
            return _baseline(row) if row else None

    def list_baselines(self, project_id, *, active_only=True, path_key=None):
        with self._session() as session:
            where = [VisualBaselineDB.project_id == project_id]
            if active_only:
                where.append(VisualBaselineDB.active.is_(True))
            if path_key is not None:
                where.append(VisualBaselineDB.path_key == path_key)
            stmt = select(VisualBaselineDB).where(*where).order_by(
                VisualBaselineDB.path_key, VisualBaselineDB.viewport, VisualBaselineDB.version.desc(),
            )
            return [_baseline(row) for row in session.scalars(stmt).all()]

    @staticmethod
    def _next_version(session, project_id, path_key, viewport) -> int:
        newest = session.scalar(select(func.max(VisualBaselineDB.version)).where(*_key(project_id, path_key, viewport)))
        return int(newest or 0) + 1

    def adopt_baseline(self, baseline):
        try:
            with self._session() as session:
                active = session.scalar(
                    select(VisualBaselineDB).where(
                        *_key(baseline.project_id, baseline.path_key, baseline.viewport),
                        VisualBaselineDB.active.is_(True),
                    )
                )
                if active is not None:
                    return _baseline(active), False
                version = self._next_version(session, baseline.project_id, baseline.path_key, baseline.viewport)
                saved = baseline.model_copy(update={"version": version, "active": True})
                session.add(VisualBaselineDB(id=saved.id, **_baseline_columns(saved)))
            return saved, True
        except IntegrityError:
            # Another run adopted the page first (`uq_visual_baselines_active`).
            winner = self.get_active_baseline(baseline.project_id, baseline.path_key, baseline.viewport)
            if winner is None:
                raise
            return winner, False

    def promote_baseline(self, baseline):
        with self._session() as session:
            session.execute(
                update(VisualBaselineDB)
                .where(*_key(baseline.project_id, baseline.path_key, baseline.viewport), VisualBaselineDB.active.is_(True))
                .values(active=False)
            )
            session.flush()
            version = self._next_version(session, baseline.project_id, baseline.path_key, baseline.viewport)
            saved = baseline.model_copy(update={"version": version, "active": True})
            session.add(VisualBaselineDB(id=saved.id, **_baseline_columns(saved)))
        return saved

    def revert_baseline(self, project_id, path_key, viewport):
        with self._session() as session:
            active = session.scalar(
                select(VisualBaselineDB).where(*_key(project_id, path_key, viewport), VisualBaselineDB.active.is_(True))
            )
            if active is None:
                return None
            target = session.scalar(
                select(VisualBaselineDB)
                .where(*_key(project_id, path_key, viewport), VisualBaselineDB.version < active.version)
                .order_by(VisualBaselineDB.version.desc()).limit(1)
            )
            if target is None:
                return None
            active.active = False
            session.flush()
            target.active = True
            session.flush()
            return _baseline(target)

    def delete_for_project(self, project_id):
        with self._session() as session:
            reports = session.execute(delete(VisualReportDB).where(VisualReportDB.project_id == project_id))
            baselines = session.execute(delete(VisualBaselineDB).where(VisualBaselineDB.project_id == project_id))
            return int(reports.rowcount or 0) + int(baselines.rowcount or 0)
