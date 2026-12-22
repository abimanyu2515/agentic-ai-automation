import logging
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database.db_models import AuditLogDB, ProjectDB

logger = logging.getLogger(__name__)

SUMMARY_MAX_LENGTH = 300


def log_audit(
    db: Session,
    user_id: UUID | None,
    project_id: UUID | None,
    action: str,
    module: str,
    field_changes: dict = None,
    *,
    record_type: str | None = None,
    record_id: str | None = None,
    summary: str | None = None,
    actor_label: str | None = None,
) -> None:
    """Log an audit entry in the database.

    Actions: CREATE, UPDATE, DELETE, APPROVE, REJECT, LOGIN, LOGOUT, EXECUTE, UPLOAD
    Modules: PROJECT, REQUIREMENT, SCENARIO, TESTCASE, PLAYWRIGHT, EXECUTION, REPORT, USER, ROLE, PERMISSION

    The keyword arguments feed the dashboard activity feed (spec
    dashboard-activity-feed). `project_ref` keeps the caller's project id even
    when JSON mode moves `project_id` into `field_changes`.
    """
    try:
        project_ref = project_id
        # Select only the id: an older SQLite `projects` table lacks newer model
        # columns, and loading the full ProjectDB row would fail and drop the entry.
        # Startup syncs those columns (spec 0019); this stays as a guard.
        if project_id is not None and db.execute(
            select(ProjectDB.id).where(ProjectDB.id == project_id)
        ).first() is None:
            # The JSON store keeps no project row, and the foreign key would lose the entry.
            field_changes = {**(field_changes or {}), "project_id": str(project_id)}
            project_id = None
        log_entry = AuditLogDB(
            user_id=user_id,
            project_id=project_id,
            timestamp=datetime.now(timezone.utc),
            action=action.upper(),
            module=module.upper(),
            field_changes=field_changes or {},
            project_ref=project_ref,
            record_type=record_type,
            record_id=None if record_id is None else str(record_id)[:64],
            summary=None if summary is None else summary[:SUMMARY_MAX_LENGTH],
            actor_label=actor_label,
        )
        db.add(log_entry)
        db.commit()
    except Exception as e:
        # Prevent audit logging failure from crashing the main transaction
        db.rollback()
        logger.warning("Failed to record audit log: %s", e)
