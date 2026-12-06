from sqlalchemy import select
from sqlalchemy.orm import Session
from datetime import datetime, timezone
from backend.database.db_models import AuditLogDB, ProjectDB
from uuid import UUID

def log_audit(
    db: Session,
    user_id: UUID | None,
    project_id: UUID | None,
    action: str,
    module: str,
    field_changes: dict = None
) -> None:
    """Log an audit entry in the database.
    
    Actions: CREATE, UPDATE, DELETE, APPROVE, REJECT, LOGIN, LOGOUT, EXECUTE, UPLOAD
    Modules: PROJECT, REQUIREMENT, SCENARIO, TESTCASE, PLAYWRIGHT, EXECUTION, REPORT, USER, ROLE, PERMISSION
    """
    try:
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
            field_changes=field_changes or {}
        )
        db.add(log_entry)
        db.commit()
    except Exception as e:
        # Prevent audit logging failure from crashing the main transaction
        db.rollback()
        print(f"[AUDIT LOG ERROR] Failed to record audit log: {e}")
