"""Project memberships (`project_users`) for every repository provider.

Memberships live in SQL and their foreign key points at the SQL `projects`
table. With PostgreSQL that row always exists. With the JSON store a project
lives only in the JSON file, and the SQLite fallback enforces foreign keys, so
a membership could never be saved.
"""
from sqlalchemy.orm import Session

from backend.database.db_models import ProjectDB


def ensure_project_row(db: Session, project) -> None:
    """Make sure `projects` has a row for this project before a membership
    points at it. For a JSON store project this adds a placeholder holding only
    the id and name; the JSON store stays the source of truth for the project."""
    if db.get(ProjectDB, project.id) is None:
        db.add(ProjectDB(id=project.id, name=project.name))
        db.flush()
