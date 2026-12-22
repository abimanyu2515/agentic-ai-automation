"""Sign up requests (spec 0027).

Better Auth creates a user as `pending`. An Admin or Superadmin approves the
request with a role, or rejects it, which deletes the user (their accounts and
sessions go with it by cascade). Either way the applicant gets an email. A
failed email is logged and never undoes the decision.
"""
import logging
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from backend.database.db_models import AuthAccountDB, AuthSessionDB, RoleDB, UserDB
from backend.services.audit_service import log_audit
from backend.services.email_service import EmailSender

logger = logging.getLogger(__name__)

PENDING = "pending"
APPROVED = "approved"
SUPERADMIN = "Superadmin"


class ApprovalError(ValueError):
    """A request that can't be decided as asked (the route answers 400 or 403)."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class PendingUser:
    id: str
    email: str
    full_name: str | None
    email_verified: bool
    providers: list[str]
    created_at: object


class UserApprovalService:
    def __init__(self, sender: EmailSender | None, app_url: str):
        self.sender = sender
        self.app_url = app_url.rstrip("/")

    def list_pending(self, db: Session) -> list[PendingUser]:
        users = db.query(UserDB).filter(UserDB.approval_status == PENDING).order_by(UserDB.created_at).all()
        providers: dict = {}
        if users:
            rows = db.query(AuthAccountDB.user_id, AuthAccountDB.provider_id).filter(
                AuthAccountDB.user_id.in_([u.id for u in users])
            ).all()
            for user_id, provider_id in rows:
                providers.setdefault(user_id, []).append("email" if provider_id == "credential" else provider_id)
        return [
            PendingUser(
                id=str(u.id), email=u.email, full_name=u.full_name, email_verified=bool(u.email_verified),
                providers=sorted(providers.get(u.id, [])), created_at=u.created_at,
            )
            for u in users
        ]

    def count_pending(self, db: Session) -> int:
        return db.query(UserDB).filter(UserDB.approval_status == PENDING).count()

    def _pending(self, db: Session, user_id: UUID) -> UserDB:
        target = db.query(UserDB).filter(UserDB.id == user_id).first()
        if target is None:
            raise LookupError("User not found")
        if target.approval_status != PENDING:
            raise ApprovalError("This sign up request was already decided")
        return target

    def approve(self, db: Session, actor: UserDB, user_id: UUID, role: str) -> UserDB:
        if role == SUPERADMIN and actor.role != SUPERADMIN:
            raise ApprovalError("Only a Superadmin can approve a Superadmin", status_code=403)
        if db.query(RoleDB.id).filter(RoleDB.name == role).first() is None:
            raise ApprovalError(f"Unknown role: {role}")
        target = self._pending(db, user_id)
        target.approval_status = APPROVED
        target.role = role
        target.is_active = True
        db.commit()
        log_audit(db, actor.id, None, "APPROVE", "USER", {"user_email": target.email, "role": role})
        self._notify(
            target.email,
            "Your account was approved",
            f"Hello {target.full_name or ''},\n\nAn admin approved your account with the {role} role. "
            f"You can sign in now: {self.app_url}/login\n",
        )
        return target

    def reject(self, db: Session, actor: UserDB, user_id: UUID) -> None:
        target = self._pending(db, user_id)
        email, name = target.email, target.full_name
        # The foreign keys cascade on PostgreSQL; SQLite enforces them only
        # when asked, so remove the sign in rows here too.
        db.query(AuthSessionDB).filter(AuthSessionDB.user_id == target.id).delete(synchronize_session=False)
        db.query(AuthAccountDB).filter(AuthAccountDB.user_id == target.id).delete(synchronize_session=False)
        db.delete(target)
        db.commit()
        log_audit(db, actor.id, None, "REJECT", "USER", {"user_email": email})
        self._notify(
            email,
            "Your sign up request",
            f"Hello {name or ''},\n\nAn admin declined your request for an account. "
            "Your details were deleted. Ask your team's admin if you think this is a mistake.\n",
        )

    def _notify(self, to: str, subject: str, text: str) -> None:
        if self.sender is None or not getattr(self.sender, "configured", True):
            logger.warning("Sign up decision email not sent: email is not configured")
            return
        try:
            self.sender.send([to], subject, text)
        except Exception as exc:  # the decision stands either way
            logger.warning("Sign up decision email failed: %s", type(exc).__name__)
