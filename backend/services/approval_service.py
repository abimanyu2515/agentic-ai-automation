"""Human approval (spec 0015): the one rule for what may run, and who approved it.

A test case may run only when its `evaluation_status` is `approved`. A frozen
script is a locked script, not an approval. `approve` and `clear_approval` are
the only code that sets or clears `reviewer` and `approved_at`."""

from datetime import datetime, timezone
from uuid import UUID

from backend.models.test_case import EvaluationStatus

APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
# The `reviewer` column is String(100) in both tables.
REVIEWER_MAX_LENGTH = 100
_NAMES_IN_MESSAGE = 5


class ApprovalRequiredError(ValueError):
    """A run or a script generation was asked for before a person approved the test case."""

    status_code = 409

    def __init__(self, test_cases):
        self.test_cases = list(test_cases)
        names = ", ".join(f"'{case.title}'" for case in self.test_cases[:_NAMES_IN_MESSAGE])
        extra = len(self.test_cases) - _NAMES_IN_MESSAGE
        if extra > 0:
            names += f" and {extra} more"
        super().__init__(f"Approval required before running: {names}")

    def as_detail(self) -> dict:
        return {
            "code": APPROVAL_REQUIRED,
            "detail": str(self),
            "test_cases": [{"id": str(case.id), "title": case.title} for case in self.test_cases],
        }


def is_approved(test_case) -> bool:
    return test_case.evaluation_status == EvaluationStatus.APPROVED


def require_approved(test_cases) -> None:
    unapproved = [case for case in test_cases if not is_approved(case)]
    if unapproved:
        raise ApprovalRequiredError(unapproved)


SCRIPT_REQUIRED = "SCRIPT_REQUIRED"


class ScriptRequiredError(ValueError):
    """A run was asked for a test case with no script. Checked before anything
    is queued, so the run never starts and then fails out of sight."""

    status_code = 409

    def __init__(self, test_case):
        self.test_case = test_case
        super().__init__(f"'{test_case.title}' has no script to run. Generate one first")

    def as_detail(self) -> dict:
        return {
            "code": SCRIPT_REQUIRED,
            "detail": str(self),
            "test_cases": [{"id": str(self.test_case.id), "title": self.test_case.title}],
        }


def has_script(test_case) -> bool:
    """A script of only spaces or newlines is no script."""
    return bool((getattr(test_case, "playwright_script", None) or "").strip())


def require_script(test_case) -> None:
    if not has_script(test_case):
        raise ScriptRequiredError(test_case)


def reviewer_name(user) -> str:
    """How an approver is shown. The audit log holds the exact user ID."""
    name = (getattr(user, "full_name", None) or "").strip() or (getattr(user, "email", None) or "").strip()
    return name[:REVIEWER_MAX_LENGTH]


def reviewer_name_for_id(user_id: UUID | None) -> str:
    """The same name for callers that hold only the ID, such as a confirmed chat action."""
    from backend.database.request_session import data_session
    from backend.database.db_models import UserDB

    if user_id is None:
        return ""
    with data_session() as db:
        try:
            return reviewer_name(db.get(UserDB, UUID(str(user_id))))
        except Exception:
            db.rollback()
            raise


def approve(item, reviewer: str | None) -> None:
    """Record an approval on a scenario or test case. Nobody approves anonymously."""
    if not (reviewer or "").strip():
        raise ValueError("An approval needs a reviewer")
    item.reviewer = reviewer.strip()[:REVIEWER_MAX_LENGTH]
    item.approved_at = datetime.now(timezone.utc)


def clear_approval(item) -> None:
    item.reviewer = None
    item.approved_at = None


def keep_current_approval(repo, test_case) -> None:
    """Call before saving a copy that was loaded before long work, such as script
    generation. An approval given or withdrawn meanwhile stays as it is now, and
    so does the video setting."""
    current = repo.get_test_case(test_case.id)
    if current is None or current is test_case:
        return
    test_case.evaluation_status = current.evaluation_status
    test_case.reviewer = current.reviewer
    test_case.approved_at = current.approved_at
    test_case.record_video = current.record_video


def normalized_script(script: str | None) -> str:
    """A script as compared for changes: without the injected `orx` block, line
    ending differences, or blank lines around it."""
    from backend.services.object_repository_script import strip_block

    return "\n".join(line.rstrip() for line in strip_block(script or "").splitlines()).strip()


def reset_approval(test_case) -> bool:
    """Send an approved test case back to review. True when it was approved."""
    if not is_approved(test_case):
        return False
    test_case.evaluation_status = EvaluationStatus.NEEDS_REVIEW
    clear_approval(test_case)
    return True
