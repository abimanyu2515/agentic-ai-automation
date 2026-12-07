"""Replacing the permission set of a role (the admin permission matrix)."""
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.database.db_models import PermissionDB, RoleDB, RolePermissionDB


def replace_role_permissions(db: Session, role_id: UUID, permission_ids: list[UUID]) -> RoleDB:
    """Give the role exactly these permissions. Every ID is checked before the
    old set is deleted, so a bad request changes nothing. Raises `LookupError`
    for an unknown role or permission. Rolls back on a database error."""
    try:
        role = db.get(RoleDB, role_id)
        if role is None:
            raise LookupError("Role not found")
        wanted = set(permission_ids)
        known = {pid for (pid,) in db.query(PermissionDB.id).filter(PermissionDB.id.in_(wanted))}
        if known != wanted:
            raise LookupError("Permission not found")
        db.query(RolePermissionDB).filter(RolePermissionDB.role_id == role_id).delete()
        for permission_id in dict.fromkeys(permission_ids):
            db.add(RolePermissionDB(role_id=role_id, permission_id=permission_id))
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    return role
