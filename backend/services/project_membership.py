"""Project memberships (`project_users`) for every repository provider.

Memberships live in SQL and their foreign key points at the SQL `projects`
table. With PostgreSQL that row always exists. With the JSON store a project
lives only in the JSON file, and the SQLite fallback enforces foreign keys, so
a membership needs a placeholder `projects` row first.

The SQLite fallback is built with `create_all`, which never adds columns to an
existing table, so an older install has fewer `projects` columns than the
model. The placeholder is therefore written column by column against the live
table, never through the full `ProjectDB` model. Startup now adds the missing
columns (spec 0019, `backend/database/sqlite_schema_sync.py`), but this stays
as a guard for a file that has not been synced yet.
table, never through the full `ProjectDB` model.
"""
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import column, insert, inspect, select, table, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from backend.database.db_models import ProjectDB, ProjectUserDB, RoleDB, UserDB


def _projects_table(names):
    """A lightweight `projects` table holding only these columns, typed as in the model."""
    model = ProjectDB.__table__.c
    return table("projects", *(column(name, model[name].type) for name in names))


def _placeholder_values(project) -> dict:
    now = datetime.now(timezone.utc)
    return {
        "id": project.id,
        "name": project.name[:200],
        "description": "",
        "line_of_business": "general",
        "framework": getattr(project, "framework", None) or "playwright",
        "created_at": now,
        "updated_at": now,
        "is_deleted": False,
    }


def _insert_placeholder(db: Session, project) -> None:
    """Insert the placeholder row; a row with the same id already there wins."""
    live = {col["name"] for col in inspect(db.connection()).get_columns("projects")}
    values = {name: value for name, value in _placeholder_values(project).items() if name in live}
    projects = _projects_table(values)
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        statement = sqlite.insert(projects).values(**values).on_conflict_do_nothing(index_elements=["id"])
    elif dialect == "postgresql":
        statement = postgresql.insert(projects).values(**values).on_conflict_do_nothing(index_elements=["id"])
    else:
        statement = insert(projects).values(**values)
    db.execute(statement)


def ensure_project_row(db: Session, project) -> None:
    """Make sure `projects` has a row for this project before a membership
    points at it. The JSON store stays the source of truth for the project."""
    ids = _projects_table(["id"])
    if db.execute(select(ids.c.id).where(ids.c.id == project.id)).first() is None:
        _insert_placeholder(db, project)


def _membership(db: Session, project_id: UUID, user_id: UUID) -> ProjectUserDB | None:
    return db.query(ProjectUserDB).filter(
        ProjectUserDB.project_id == project_id,
        ProjectUserDB.user_id == user_id,
    ).first()


def _change_role(db: Session, membership: ProjectUserDB, role_id: UUID) -> tuple[str, dict]:
    old_role_id = membership.role_id
    membership.role_id = role_id
    db.commit()
    return "UPDATE", {"role_id": {"old": str(old_role_id), "new": str(role_id)}}


def assign_user(db: Session, project, user_id: UUID, role_id: UUID) -> tuple[str, dict]:
    """Add the user to the project with this role, or change their role.
    Returns the audit action and field changes. Raises `LookupError` when the
    user or role does not exist. Rolls back on a database error.

    A user has one membership per project (the unique index on `project_users`).
    When another request adds the same user first, this one changes that
    membership's role instead of failing."""
    try:
        if db.get(UserDB, user_id) is None:
            raise LookupError("User not found")
        if db.get(RoleDB, role_id) is None:
            raise LookupError("Role not found")
        ensure_project_row(db, project)
        existing = _membership(db, project.id, user_id)
        if existing:
            return _change_role(db, existing, role_id)
        db.add(ProjectUserDB(project_id=project.id, user_id=user_id, role_id=role_id))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            # A membership added meanwhile means its project row exists too
            # (the foreign key), so the rolled back placeholder is not needed.
            added_meanwhile = _membership(db, project.id, user_id)
            if added_meanwhile is None:
                raise
            return _change_role(db, added_meanwhile, role_id)
        return "CREATE", {"user_id": str(user_id), "role_id": str(role_id)}
    except SQLAlchemyError:
        db.rollback()
        raise


def release_deleted_project(db: Session, project_id: UUID) -> None:
    """After a project is deleted, remove its memberships and mark its SQL
    `projects` row deleted. With the JSON store that row is only a placeholder
    the repository never touches; with PostgreSQL it is already marked, so the
    update finds nothing. Only live columns are written (older SQLite files).
    Rolls back on a database error."""
    try:
        db.query(ProjectUserDB).filter(ProjectUserDB.project_id == project_id).delete()
        live = {col["name"] for col in inspect(db.connection()).get_columns("projects")}
        if "is_deleted" in live:
            values = {"is_deleted": True}
            if "deleted_at" in live:
                values["deleted_at"] = datetime.now(timezone.utc)
            projects = _projects_table(["id", *values])
            db.execute(
                update(projects)
                .where(projects.c.id == project_id, projects.c.is_deleted.is_(False))
                .values(**values)
            )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
