from datetime import datetime, timezone
from uuid import UUID, uuid4
import logging
import threading
from functools import wraps
from sqlalchemy.orm import scoped_session
from sqlalchemy import select, func, update, delete
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from backend.models.project import Project
from backend.models.requirement import Requirement, RequirementSource
from backend.models.scenario import Scenario
from backend.models.test_case import TestCase
from backend.models.document import Document
from backend.models.knowledge import KnowledgeEntry
from backend.models.execution_result import (
    ANALYSIS_BUG_FIELDS,
    ANALYSIS_OWNED_FIELDS,
    FINAL_ANALYSIS_STATUSES,
    AnalysisStatus,
    ExecutionResult,
)
from backend.models.release import Release
from backend.models.test_cycle import TestCycle
from backend.repository.project_repository import ProjectRepository
from backend.repository.project_repository import ProjectURLConflictError
from backend.database.db import SessionLocal
from backend.database.request_session import current_session
from backend.database.db_models import (
    ProjectDB, RequirementDB, ScenarioDB, TestCaseDB, 
    ExecutionDB, ReportDB, DocumentDB, KnowledgeEntryDB, ScenarioNoteDB, TestCaseNoteDB,
    ReleaseDB, TestCycleDB, KnowledgeRemoteDeleteDB
)
from backend.models.knowledge import (
    REMOTE_DELETE_DATASET,
    REMOTE_DELETE_DOCUMENT,
    REMOTE_DELETE_ERROR_CHARS,
    KnowledgeRemoteDelete,
)

logger = logging.getLogger("backend.repository.postgres_project_repository")


_call_depth = threading.local()


def _rollback_on_database_errors(repository_class):
    """Wrap every public method: roll back on a database error, and, outside a
    request, release the thread's scoped session when the outermost call
    returns. Without the release a read leaves its connection idle in
    transaction on that worker thread, and concurrent page loads use up the
    pool (QueuePool limit reached). Inside a request the repository uses the
    request session (spec 0022), which only the request closes."""

    def wrap_method(method):
        @wraps(method)
        def wrapped(self, *args, **kwargs):
            depth = getattr(_call_depth, "value", 0)
            _call_depth.value = depth + 1
            try:
                return method(self, *args, **kwargs)
            except SQLAlchemyError:
                try:
                    self.rollback()
                except Exception:
                    logger.exception("Failed to recover PostgreSQL repository session")
                raise
            finally:
                _call_depth.value = depth
                if depth == 0 and not self._in_explicit_transaction():
                    self._release()

        return wrapped

    for name, method in vars(repository_class).items():
        if callable(method) and not name.startswith("_") and name != "rollback":
            setattr(repository_class, name, wrap_method(method))
    return repository_class


TARGET_URL_UNIQUE_INDEX = "uq_projects_owner_target_url"


def _is_target_url_conflict(exc: IntegrityError) -> bool:
    """True only when the owner scoped target URL index rejected the write."""
    diag = getattr(getattr(exc, "orig", None), "diag", None)
    constraint = getattr(diag, "constraint_name", None)
    if constraint:
        return constraint == TARGET_URL_UNIQUE_INDEX
    return TARGET_URL_UNIQUE_INDEX in str(getattr(exc, "orig", exc))


def _provenance_out(item) -> dict:
    """ai_provenance as plain JSON for the column (spec 0017)."""
    return {
        key: value.model_dump(mode="json") if hasattr(value, "model_dump") else value
        for key, value in (getattr(item, "ai_provenance", None) or {}).items()
    }


def _report_out(report) -> dict | None:
    """A quality report as plain JSON for its column (spec 0028)."""
    return report.model_dump(mode="json") if report is not None else None


def _get_val(x):
    if x is None:
        return None
    return x.value if hasattr(x, "value") else x

def _document_from_db(d) -> Document:
    return Document(
        id=d.id,
        project_id=d.project_id,
        filename=d.filename,
        original_filename=d.original_filename,
        mime_type=d.mime_type,
        size=d.size,
        uploaded_at=d.uploaded_at,
        storage_path=d.storage_key,  # Expose storage_key as path for models
        embedding_status=d.embedding_status,
        vector_collection=d.vector_collection,
        remote_doc_id=getattr(d, "remote_doc_id", None),
        error=getattr(d, "error", None),
        metadata=d.metadata_json,
    )


# The fallback session outside a request: one per thread, released after the
# outermost call (spec 0022, AC-3).
db_session = scoped_session(SessionLocal)

# session.info key: set while begin_transaction() is open on that session. It
# lives on the session, not the shared repository object every thread reads.
EXPLICIT_TRANSACTION = "explicit_transaction"


def _min_confidence(row) -> float:
    value = getattr(row, "bug_auto_submit_min_confidence", None)
    return 0.85 if value is None else float(value)


def _self_healing_enabled(row) -> bool:
    value = getattr(row, "self_healing_enabled", None)
    return True if value is None else bool(value)
def _a11y_fields(row) -> dict:
    """Spec 0021, AC-13: the project's accessibility settings, defaulting a missing
    or unknown stored value instead of failing the whole project load."""
    enabled = getattr(row, "a11y_enabled", None)
    mode = getattr(row, "a11y_gate_mode", None)
    severity = getattr(row, "a11y_block_severity", None)
    return {
        "a11y_enabled": True if enabled is None else bool(enabled),
        "a11y_gate_mode": mode if mode in ("off", "warn", "block") else "warn",
        "a11y_block_severity": severity if severity in ("critical", "serious") else "serious",
    }


def _selenium_fields(row) -> dict:
    """Spec 0029: the project's Selenium language, defaulting an unknown stored value."""
    from backend.services.script_language import normalize_selenium_language

    return {
        "selenium_language": normalize_selenium_language(getattr(row, "selenium_language", None)),
        "selenium_language_per_test_case": bool(getattr(row, "selenium_language_per_test_case", False) or False),
    }


def _visual_fields(row) -> dict:
    """Spec 0013, AC-12: the project's visual regression settings, defaulting a
    missing or unknown stored value instead of failing the whole project load."""
    from backend.models.visual import clean_mask_selectors

    mode = getattr(row, "visual_gate_mode", None)
    try:
        threshold = float(getattr(row, "visual_threshold_percent", None))
    except (TypeError, ValueError):
        threshold = 0.1
    masks = getattr(row, "visual_mask_selectors", None)
    return {
        "visual_enabled": bool(getattr(row, "visual_enabled", False) or False),
        "visual_gate_mode": mode if mode in ("off", "warn", "block") else "warn",
        "visual_threshold_percent": threshold if 0.0 <= threshold <= 100.0 else 0.1,
        "visual_mask_selectors": clean_mask_selectors(masks if isinstance(masks, list) else []),
    }


@_rollback_on_database_errors
class PostgresProjectRepository(ProjectRepository):
    @property
    def session(self):
        """The request session inside a request (spec 0022), else this
        thread's fallback scoped session."""
        session = current_session()
        return session if session is not None else db_session()

    def _in_explicit_transaction(self) -> bool:
        session = current_session()
        if session is None:
            registry = getattr(db_session, "registry", None)
            if registry is not None and not registry.has():
                return False  # never open a fallback session just to ask
            session = db_session()
        return bool(getattr(session, "info", {}).get(EXPLICIT_TRANSACTION))

    @staticmethod
    def _release() -> None:
        """Drop the thread's fallback session. The request session is never
        removed here: only the request closes it."""
        if current_session() is None:
            db_session.remove()

    def begin_transaction(self) -> None:
        session = self.session
        session.info[EXPLICIT_TRANSACTION] = True
        if not session.in_transaction():
            session.begin()

    def commit(self) -> None:
        session = self.session
        getattr(session, "info", {}).pop(EXPLICIT_TRANSACTION, None)
        if session.in_transaction():
            session.commit()
        self._release()

    def rollback(self) -> None:
        session = self.session
        getattr(session, "info", {}).pop(EXPLICIT_TRANSACTION, None)
        if session.in_transaction():
            session.rollback()
        self._release()

    def _flush_or_commit(self) -> None:
        session = self.session
        if not self._in_explicit_transaction():
            try:
                session.commit()
            except Exception as e:
                session.rollback()
                raise e
            finally:
                self._release()
        else:
            session.flush()

    def list_projects(self, include_deleted: bool = False) -> list[Project]:
        session = self.session
        stmt = select(ProjectDB)
        if not include_deleted:
            stmt = stmt.where(ProjectDB.is_deleted.is_(False))
        db_projects = session.scalars(stmt).all()
        return [
            Project(
                id=p.id,
                owner_id=p.owner_id,
                created_by=p.created_by,
                name=p.name,
                description=p.description,
                line_of_business=p.line_of_business,
                framework=p.framework,
                jira_project_key=p.jira_project_key,
                target_url=getattr(p, "target_url", None),
                target_username=getattr(p, "target_username", None),
                target_password_enc=getattr(p, "target_password_enc", None),
                is_safe_test_environment=getattr(p, "is_safe_test_environment", False),
                site_reader_enabled=bool(getattr(p, "site_reader_enabled", False)),
                rag_dataset_id=getattr(p, "rag_dataset_id", None),
                bug_auto_submit=bool(getattr(p, "bug_auto_submit", False)),
                bug_auto_submit_min_confidence=_min_confidence(p),
                self_healing_enabled=_self_healing_enabled(p),
                **_selenium_fields(p),
                **_a11y_fields(p),
                **_visual_fields(p),
                created_at=p.created_at,
                requirements=[r.id for r in p.requirements if include_deleted or not r.is_deleted],
                is_deleted=p.is_deleted,
            )
            for p in db_projects
        ]

    def get_project(self, project_id: UUID, include_deleted: bool = False) -> Project | None:
        session = self.session
        stmt = select(ProjectDB).where(ProjectDB.id == project_id)
        if not include_deleted:
            stmt = stmt.where(ProjectDB.is_deleted.is_(False))
        p = session.scalar(stmt)
        if not p:
            return None
        return Project(
            id=p.id,
            owner_id=p.owner_id,
            created_by=p.created_by,
            name=p.name,
            description=p.description,
            line_of_business=p.line_of_business,
            framework=p.framework,
            jira_project_key=p.jira_project_key,
            target_url=getattr(p, "target_url", None),
            target_username=getattr(p, "target_username", None),
            target_password_enc=getattr(p, "target_password_enc", None),
            is_safe_test_environment=getattr(p, "is_safe_test_environment", False),
            site_reader_enabled=bool(getattr(p, "site_reader_enabled", False)),
            rag_dataset_id=getattr(p, "rag_dataset_id", None),
            bug_auto_submit=bool(getattr(p, "bug_auto_submit", False)),
            bug_auto_submit_min_confidence=_min_confidence(p),
            self_healing_enabled=_self_healing_enabled(p),
            **_selenium_fields(p),
            **_a11y_fields(p),
            **_visual_fields(p),
            created_at=p.created_at,
            requirements=[r.id for r in p.requirements if include_deleted or not r.is_deleted],
            is_deleted=p.is_deleted,
        )

    def create_project(self, name: str, description: str, line_of_business: str = "general", framework: str = "playwright", jira_project_key: str | None = None, target_url: str | None = None, target_username: str | None = None, target_password_enc: str | None = None, owner_id: UUID | None = None, created_by: UUID | None = None) -> Project:
        from datetime import datetime, timezone
        from uuid import uuid4
        from backend.services.project_configuration import normalize_target_url
        session = self.session
        created_at = datetime.now(timezone.utc)
        proj_id = uuid4()
        normalized_url = normalize_target_url(target_url)
        if owner_id is not None and normalized_url is not None:
            conflict = session.scalar(
                select(ProjectDB.id).where(
                    ProjectDB.owner_id == owner_id,
                    ProjectDB.target_url == normalized_url,
                    ProjectDB.is_deleted.is_(False),
                )
            )
            if conflict:
                raise ProjectURLConflictError(conflict)
        db_proj = ProjectDB(
            id=proj_id,
            owner_id=owner_id,
            created_by=created_by,
            name=name,
            description=description,
            line_of_business=line_of_business,
            framework=framework,
            jira_project_key=jira_project_key,
            target_url=normalized_url,
            target_username=target_username,
            target_password_enc=target_password_enc,
            created_at=created_at
        )
        session.add(db_proj)
        try:
            self._flush_or_commit()
        except IntegrityError as exc:
            self.rollback()
            if not _is_target_url_conflict(exc):
                raise
            # A concurrent request won the race. Report the winner, read on a clean session.
            raise ProjectURLConflictError(
                self._find_url_conflict(owner_id, normalized_url)
            ) from exc
        return Project(
            id=proj_id,
            owner_id=owner_id,
            created_by=created_by,
            name=name,
            description=description,
            line_of_business=line_of_business,
            framework=framework,
            jira_project_key=jira_project_key,
            target_url=normalized_url,
            target_username=target_username,
            target_password_enc=target_password_enc,
            created_at=created_at,
            requirements=[]
        )

    def update_project(self, project: Project) -> Project | None:
        from backend.services.project_configuration import normalize_target_url

        session = self.session
        stmt = select(ProjectDB).where(ProjectDB.id == project.id, ProjectDB.is_deleted.is_(False))
        db_proj = session.scalar(stmt)
        if not db_proj:
            return None
        db_proj.name = project.name
        db_proj.description = project.description
        db_proj.line_of_business = project.line_of_business
        db_proj.framework = project.framework
        db_proj.jira_project_key = project.jira_project_key
        project.target_url = normalize_target_url(project.target_url)
        db_proj.target_url = project.target_url
        db_proj.target_username = project.target_username
        db_proj.target_password_enc = project.target_password_enc
        db_proj.is_safe_test_environment = project.is_safe_test_environment
        db_proj.site_reader_enabled = project.site_reader_enabled
        db_proj.bug_auto_submit = project.bug_auto_submit
        db_proj.bug_auto_submit_min_confidence = project.bug_auto_submit_min_confidence
        db_proj.self_healing_enabled = project.self_healing_enabled
        db_proj.selenium_language = project.selenium_language
        db_proj.selenium_language_per_test_case = project.selenium_language_per_test_case
        db_proj.a11y_enabled = project.a11y_enabled
        db_proj.a11y_gate_mode = project.a11y_gate_mode
        db_proj.a11y_block_severity = project.a11y_block_severity
        db_proj.visual_enabled = project.visual_enabled
        db_proj.visual_gate_mode = project.visual_gate_mode
        db_proj.visual_threshold_percent = project.visual_threshold_percent
        db_proj.visual_mask_selectors = list(project.visual_mask_selectors)
        owner_id = db_proj.owner_id
        try:
            self._flush_or_commit()
        except IntegrityError as exc:
            self.rollback()
            if not _is_target_url_conflict(exc):
                raise
            raise ProjectURLConflictError(
                self._find_url_conflict(owner_id, project.target_url, exclude_id=project.id)
            ) from exc
        return project

    def _find_url_conflict(
        self, owner_id: UUID | None, target_url: str | None, exclude_id: UUID | None = None
    ) -> UUID | None:
        """Look up the active project holding this owner scoped URL, after a rollback."""
        if owner_id is None or target_url is None:
            return None
        stmt = select(ProjectDB.id).where(
            ProjectDB.owner_id == owner_id,
            ProjectDB.target_url == target_url,
            ProjectDB.is_deleted.is_(False),
        )
        if exclude_id is not None:
            stmt = stmt.where(ProjectDB.id != exclude_id)
        try:
            return self.session.scalar(stmt)
        except SQLAlchemyError:
            self.rollback()
            logger.warning("Could not read the conflicting project after a URL conflict")
            return None
        finally:
            if not self._in_explicit_transaction():
                self._release()

    def delete_project(self, project_id: UUID, deleted_by: UUID | None = None) -> bool:
        session = self.session
        now = datetime.now(timezone.utc)
        stmt = select(ProjectDB).where(ProjectDB.id == project_id, ProjectDB.is_deleted.is_(False))
        db_proj = session.scalar(stmt)
        if not db_proj:
            return False
        
        db_proj.is_deleted = True
        db_proj.deleted_at = now
        db_proj.deleted_by = deleted_by
        # Cascade soft-deletes
        for req in db_proj.requirements:
            req.is_deleted = True
            req.deleted_at = now
            req.deleted_by = deleted_by
            for sc in req.scenarios:
                sc.is_deleted = True
                sc.deleted_at = now
                sc.deleted_by = deleted_by
                for tc in sc.test_cases:
                    tc.is_deleted = True
                    tc.deleted_at = now
                    tc.deleted_by = deleted_by
        
        self._flush_or_commit()
        return True

    def get_requirements(self, project_id: UUID, include_deleted: bool = False) -> list[Requirement]:
        session = self.session
        stmt = select(RequirementDB).where(RequirementDB.project_id == project_id)
        if not include_deleted:
            stmt = stmt.where(RequirementDB.is_deleted.is_(False))
        db_reqs = session.scalars(stmt).all()
        return [
            Requirement(
                id=r.id,
                title=r.title,
                description=r.description,
                source=RequirementSource(r.source),
                uploaded_at=r.uploaded_at,
                original_filename=r.original_filename,
                requirement_id=r.requirement_id,
                requirement_title=r.requirement_title,
                priority=r.priority,
                business_domain=r.business_domain,
                attachments=r.attachments,
                feature_mapping=r.feature_mapping,
                jira_issue_key=r.jira_issue_key,
                jira_issue_url=r.jira_issue_url,
                jira_sync_status=r.jira_sync_status,
                jira_last_synced_at=r.jira_last_synced_at,
                release_id=r.release_id
            )
            for r in db_reqs
        ]

    def create_requirement(
        self,
        project_id: UUID,
        title: str,
        description: str,
        priority: str,
        business_domain: str,
        attachments: list[str] | None = None,
        original_filename: str | None = None,
        requirement_id: str | None = None,
        requirement_title: str | None = None,
        release_id: UUID | None = None
    ) -> Requirement:
        session = self.session
        uploaded_at = datetime.now(timezone.utc)
        
        # Check if a requirement with the same project_id and requirement_id already exists
        db_req = None
        if requirement_id:
            stmt = select(RequirementDB).where(
                RequirementDB.project_id == project_id,
                RequirementDB.requirement_id == requirement_id
            )
            db_req = session.scalar(stmt)
            
        if db_req:
            # Update the existing requirement
            db_req.title = title
            db_req.description = description
            db_req.priority = priority
            db_req.business_domain = business_domain
            db_req.attachments = attachments or []
            db_req.original_filename = original_filename
            db_req.requirement_title = requirement_title
            db_req.release_id = release_id
            db_req.uploaded_at = uploaded_at
            db_req.is_deleted = False
            db_req.deleted_at = None
            db_req.deleted_by = None
            req_id = db_req.id
        else:
            # Create new requirement
            from uuid import uuid4
            req_id = uuid4()
            db_req = RequirementDB(
                id=req_id,
                project_id=project_id,
                release_id=release_id,
                title=title,
                description=description,
                source="manual",
                uploaded_at=uploaded_at,
                original_filename=original_filename,
                requirement_id=requirement_id,
                requirement_title=requirement_title,
                priority=priority,
                business_domain=business_domain,
                attachments=attachments or []
            )
            session.add(db_req)
            
        # Extract attributes BEFORE flush/commit so we don't trigger DetachedInstanceError afterwards
        feature_mapping = getattr(db_req, "feature_mapping", None)
        jira_issue_key = getattr(db_req, "jira_issue_key", None)
        jira_issue_url = getattr(db_req, "jira_issue_url", None)
        jira_sync_status = getattr(db_req, "jira_sync_status", None)
        jira_last_synced_at = getattr(db_req, "jira_last_synced_at", None)

        self._flush_or_commit()
        return Requirement(
            id=req_id,
            title=title,
            description=description,
            source=RequirementSource("manual"),
            uploaded_at=uploaded_at,
            original_filename=original_filename,
            requirement_id=requirement_id,
            requirement_title=requirement_title,
            priority=priority,
            business_domain=business_domain,
            attachments=attachments or [],
            feature_mapping=feature_mapping,
            jira_issue_key=jira_issue_key,
            jira_issue_url=jira_issue_url,
            jira_sync_status=jira_sync_status,
            jira_last_synced_at=jira_last_synced_at,
            release_id=release_id
        )

    def save_requirement(
        self,
        requirement: Requirement,
        priority: str | None = None,
        business_domain: str | None = None,
        attachments: list[str] | None = None
    ) -> None:
        session = self.session
        stmt = select(RequirementDB).where(RequirementDB.id == requirement.id, RequirementDB.deleted_at.is_(None))
        db_req = session.scalar(stmt)
        if not db_req:
            db_req = RequirementDB(
                id=requirement.id,
                title=requirement.title,
                description=requirement.description,
                source=_get_val(requirement.source),
                uploaded_at=requirement.uploaded_at,
                original_filename=requirement.original_filename,
                requirement_id=requirement.requirement_id,
                requirement_title=requirement.requirement_title,
                priority=priority or _get_val(requirement.priority) or "medium",
                business_domain=business_domain or requirement.business_domain or "general",
                attachments=attachments if attachments is not None else (requirement.attachments or []),
                feature_mapping=requirement.feature_mapping,
                jira_issue_key=requirement.jira_issue_key,
                jira_issue_url=requirement.jira_issue_url,
                jira_sync_status=requirement.jira_sync_status,
                jira_last_synced_at=requirement.jira_last_synced_at,
                release_id=requirement.release_id
            )
            session.add(db_req)
        else:
            db_req.title = requirement.title
            db_req.description = requirement.description
            db_req.source = _get_val(requirement.source)
            db_req.uploaded_at = requirement.uploaded_at
            db_req.original_filename = requirement.original_filename
            db_req.requirement_id = requirement.requirement_id
            db_req.requirement_title = requirement.requirement_title
            db_req.feature_mapping = requirement.feature_mapping
            db_req.jira_issue_key = requirement.jira_issue_key
            db_req.jira_issue_url = requirement.jira_issue_url
            db_req.jira_sync_status = requirement.jira_sync_status
            db_req.jira_last_synced_at = requirement.jira_last_synced_at
            db_req.release_id = requirement.release_id
            if priority is not None:
                db_req.priority = priority
            if business_domain is not None:
                db_req.business_domain = business_domain
            if attachments is not None:
                db_req.attachments = attachments
        self._flush_or_commit()

    def get_scenarios_for_project(self, project_id: UUID) -> list[Scenario]:
        session = self.session
        stmt = (
            select(ScenarioDB)
            .join(RequirementDB, ScenarioDB.requirement_id == RequirementDB.id)
            .where(RequirementDB.project_id == project_id, ScenarioDB.is_deleted.is_(False), RequirementDB.is_deleted.is_(False))
        )
        db_scs = session.scalars(stmt).all()
        return [Scenario.model_validate(s, from_attributes=True) for s in db_scs]

    def get_test_cases_for_project(self, project_id: UUID) -> list[TestCase]:
        session = self.session
        stmt = (
            select(TestCaseDB)
            .join(ScenarioDB, TestCaseDB.scenario_id == ScenarioDB.id)
            .join(RequirementDB, ScenarioDB.requirement_id == RequirementDB.id)
            .where(RequirementDB.project_id == project_id, TestCaseDB.is_deleted.is_(False), ScenarioDB.is_deleted.is_(False), RequirementDB.is_deleted.is_(False))
        )
        db_tcs = session.scalars(stmt).all()
        return [TestCase.model_validate(tc, from_attributes=True) for tc in db_tcs]

    def get_scenarios(self, requirement_id: UUID, include_deleted: bool = False) -> list[Scenario]:
        session = self.session
        stmt = select(ScenarioDB).where(ScenarioDB.requirement_id == requirement_id)
        if not include_deleted:
            stmt = stmt.where(ScenarioDB.is_deleted.is_(False))
        db_scenarios = session.scalars(stmt).all()
        return [Scenario.model_validate(s, from_attributes=True) for s in db_scenarios]

    def save_scenarios(self, scenarios: list[Scenario]) -> None:
        session = self.session
        
        # Get the requirement_id from the first scenario (all scenarios in batch should have same requirement)
        if scenarios:
            requirement_id = scenarios[0].requirement_id
            
            # Get the current max ref_id for this requirement once before the loop
            max_stmt = select(func.max(ScenarioDB.scenario_ref_id)).where(
                ScenarioDB.requirement_id == requirement_id,
                ScenarioDB.is_deleted == False,
                ScenarioDB.scenario_ref_id.isnot(None)
            )
            max_ref = session.scalar(max_stmt)
            
            print(f"[save_scenarios] Max ref_id for requirement {requirement_id}: {max_ref}")
            
            if max_ref and max_ref.startswith("US"):
                # Extract number from existing ref_id (e.g., "US03" -> 3)
                try:
                    current_max = int(max_ref[2:])
                    print(f"[save_scenarios] Extracted current_max: {current_max}")
                except ValueError:
                    current_max = 0
                    print(f"[save_scenarios] Failed to parse max_ref, defaulting to 0")
            else:
                current_max = 0
                print(f"[save_scenarios] No valid max_ref found, starting from 0")
        else:
            current_max = 0
            print(f"[save_scenarios] No scenarios provided, starting from 0")
        
        for s in scenarios:
            stmt = select(ScenarioDB).where(ScenarioDB.id == s.id)
            db_sc = session.scalar(stmt)
            if not db_sc:
                # Auto-generate scenario_ref_id if not provided (US01, US02, etc.)
                if not s.scenario_ref_id:
                    current_max += 1
                    s.scenario_ref_id = f"US{current_max:02d}"
                    print(f"[save_scenarios] Generated ref_id {s.scenario_ref_id} for scenario '{s.scenario_name}'")
                
                db_sc = ScenarioDB(
                    id=s.id,
                    requirement_id=s.requirement_id,
                    scenario_ref_id=s.scenario_ref_id,
                    scenario_name=s.scenario_name,
                    description=s.description,
                    priority=_get_val(s.priority),
                    confidence=s.confidence,
                    ai_provenance=_provenance_out(s),
                    quality_report=_report_out(s.quality_report),
                    approved=s.approved,
                    rejected=s.rejected,
                    path_type=s.path_type,
                    tags=s.tags,
                    reviewer=s.reviewer,
                    approved_at=s.approved_at,
                    generated_at=s.generated_at,
                    jira_issue_key=s.jira_issue_key,
                    jira_issue_id=s.jira_issue_id,
                    jira_issue_url=s.jira_issue_url,
                    jira_sync_status=s.last_jira_sync_status or s.jira_sync_status,
                    jira_last_synced_at=s.last_jira_sync_at or s.jira_last_synced_at,
                    last_jira_sync_error=s.last_jira_sync_error,
                    jira_sync_retry_count=s.jira_sync_retry_count
                )
                session.add(db_sc)
            else:
                db_sc.scenario_name = s.scenario_name
                db_sc.description = s.description
                db_sc.priority = _get_val(s.priority)
                db_sc.confidence = s.confidence
                db_sc.ai_provenance = _provenance_out(s)
                db_sc.quality_report = _report_out(s.quality_report)
                db_sc.approved = s.approved
                db_sc.rejected = s.rejected
                db_sc.path_type = s.path_type
                db_sc.tags = s.tags
                db_sc.reviewer = s.reviewer
                db_sc.approved_at = s.approved_at
                db_sc.generated_at = s.generated_at
                db_sc.jira_issue_key = s.jira_issue_key
                db_sc.jira_issue_id = s.jira_issue_id
                db_sc.jira_issue_url = s.jira_issue_url
                db_sc.jira_sync_status = s.last_jira_sync_status or s.jira_sync_status
                db_sc.jira_last_synced_at = s.last_jira_sync_at or s.jira_last_synced_at
                db_sc.last_jira_sync_error = s.last_jira_sync_error
                db_sc.jira_sync_retry_count = s.jira_sync_retry_count
                db_sc.is_deleted = False
        self._flush_or_commit()

    def delete_requirement(self, requirement_id: UUID, deleted_by: UUID | None = None) -> bool:
        session = self.session
        requirement = session.scalar(
            select(RequirementDB).where(
                RequirementDB.id == requirement_id,
                RequirementDB.is_deleted.is_(False),
            )
        )
        if requirement is None:
            return False
        now = datetime.now(timezone.utc)
        requirement.is_deleted = True
        requirement.deleted_at = now
        requirement.deleted_by = deleted_by
        for scenario in requirement.scenarios:
            if scenario.is_deleted:
                continue
            scenario.is_deleted = True
            scenario.deleted_at = now
            scenario.deleted_by = deleted_by
            for test_case in scenario.test_cases:
                if not test_case.is_deleted:
                    test_case.is_deleted = True
                    test_case.deleted_at = now
                    test_case.deleted_by = deleted_by
        self._flush_or_commit()
        return True

    def update_scenario(self, scenario: Scenario) -> Scenario | None:
        session = self.session
        stmt = select(ScenarioDB).where(ScenarioDB.id == scenario.id, ScenarioDB.is_deleted.is_(False))
        db_sc = session.scalar(stmt)
        if not db_sc:
            return None
        db_sc.scenario_name = scenario.scenario_name
        db_sc.description = scenario.description
        db_sc.priority = _get_val(scenario.priority)
        db_sc.confidence = scenario.confidence
        db_sc.ai_provenance = _provenance_out(scenario)
        db_sc.quality_report = _report_out(scenario.quality_report)
        db_sc.approved = scenario.approved
        db_sc.rejected = scenario.rejected
        db_sc.path_type = scenario.path_type
        db_sc.tags = scenario.tags
        db_sc.reviewer = scenario.reviewer
        db_sc.approved_at = scenario.approved_at
        db_sc.generated_at = scenario.generated_at
        db_sc.jira_issue_key = scenario.jira_issue_key
        db_sc.jira_issue_id = scenario.jira_issue_id
        db_sc.jira_issue_url = scenario.jira_issue_url
        db_sc.jira_sync_status = scenario.last_jira_sync_status or scenario.jira_sync_status
        db_sc.jira_last_synced_at = scenario.last_jira_sync_at or scenario.jira_last_synced_at
        db_sc.last_jira_sync_error = scenario.last_jira_sync_error
        db_sc.jira_sync_retry_count = scenario.jira_sync_retry_count
        self._flush_or_commit()
        return scenario

    def delete_scenario(self, scenario_id: UUID, deleted_by: UUID | None = None) -> bool:
        session = self.session
        now = datetime.now(timezone.utc)
        stmt = select(ScenarioDB).where(ScenarioDB.id == scenario_id, ScenarioDB.is_deleted.is_(False))
        db_sc = session.scalar(stmt)
        if not db_sc:
            return False
        db_sc.is_deleted = True
        db_sc.deleted_at = now
        db_sc.deleted_by = deleted_by
        for tc in db_sc.test_cases:
            tc.is_deleted = True
            tc.deleted_at = now
            tc.deleted_by = deleted_by
        self._flush_or_commit()
        return True

    def clear_scenarios_for_requirement(self, requirement_id: UUID) -> None:
        session = self.session
        now = datetime.now(timezone.utc)
        stmt = select(ScenarioDB).where(ScenarioDB.requirement_id == requirement_id, ScenarioDB.is_deleted.is_(False))
        db_scenarios = session.scalars(stmt).all()
        for s in db_scenarios:
            s.is_deleted = True
            s.deleted_at = now
            for tc in s.test_cases:
                tc.is_deleted = True
                tc.deleted_at = now
        self._flush_or_commit()

    def get_test_cases(self, scenario_id: UUID, include_deleted: bool = False) -> list[TestCase]:
        session = self.session
        stmt = select(TestCaseDB).where(TestCaseDB.scenario_id == scenario_id)
        if not include_deleted:
            stmt = stmt.where(TestCaseDB.is_deleted.is_(False))
        db_tcs = session.scalars(stmt).all()
        return [TestCase.model_validate(tc, from_attributes=True) for tc in db_tcs]

    def save_test_cases(self, test_cases: list[TestCase]) -> None:
        session = self.session
        for tc in test_cases:
            stmt = select(TestCaseDB).where(TestCaseDB.id == tc.id)
            db_tc = session.scalar(stmt)
            if not db_tc:
                # Auto-generate test_case_ref_id if not provided (US01-TC01, US01-TC02, etc.)
                if not tc.test_case_ref_id:
                    # Get the parent scenario's ref_id
                    scenario_stmt = select(ScenarioDB).where(ScenarioDB.id == tc.scenario_id)
                    scenario = session.scalar(scenario_stmt)
                    scenario_ref = scenario.scenario_ref_id if scenario and scenario.scenario_ref_id else "US00"
                    
                    # Get count of existing test cases for this scenario
                    count_stmt = select(func.count(TestCaseDB.id)).where(
                        TestCaseDB.scenario_id == tc.scenario_id,
                        TestCaseDB.is_deleted == False
                    )
                    existing_count = session.scalar(count_stmt) or 0
                    tc.test_case_ref_id = f"{scenario_ref}-TC{existing_count + 1:02d}"
                
                db_tc = TestCaseDB(
                    id=tc.id,
                    scenario_id=tc.scenario_id,
                    test_case_ref_id=tc.test_case_ref_id,
                    title=tc.title,
                    preconditions=tc.preconditions,
                    steps=tc.steps,
                    expected_result=tc.expected_result,
                    priority=_get_val(tc.priority),
                    status=_get_val(tc.status),
                    confidence=tc.confidence,
                    evaluation_status=_get_val(tc.evaluation_status),
                    evaluation_reason=tc.evaluation_reason,
                    playwright_script=tc.playwright_script,
                    reviewer=tc.reviewer,
                    approved_at=tc.approved_at,
                    generated_at=tc.generated_at,
                    is_frozen=tc.is_frozen,
                    record_video=tc.record_video,
                    jira_issue_key=tc.jira_issue_key,
                    jira_issue_url=tc.jira_issue_url,
                    jira_sync_status=tc.jira_sync_status,
                    jira_last_synced_at=tc.jira_last_synced_at,
                    test_data=tc.test_data,
                    test_data_sets=tc.test_data_sets,
                    test_data_profiles=tc.test_data_profiles,
                    script_validation_status=_get_val(tc.script_validation_status),
                    script_validation_attempts=tc.script_validation_attempts,
                    script_validation_completed_at=tc.script_validation_completed_at,
                    script_validation_diagnostic=tc.script_validation_diagnostic,
                    groundedness_score=tc.groundedness_score,
                    unsupported_claims=tc.unsupported_claims,
                    ai_provenance=_provenance_out(tc),
                    quality_report=_report_out(tc.quality_report),
                    script_quality_report=_report_out(tc.script_quality_report),
                )
                session.add(db_tc)
            else:
                db_tc.title = tc.title
                db_tc.preconditions = tc.preconditions
                db_tc.steps = tc.steps
                db_tc.expected_result = tc.expected_result
                db_tc.priority = _get_val(tc.priority)
                db_tc.status = _get_val(tc.status)
                db_tc.confidence = tc.confidence
                db_tc.evaluation_status = _get_val(tc.evaluation_status)
                db_tc.evaluation_reason = tc.evaluation_reason
                db_tc.playwright_script = tc.playwright_script
                db_tc.reviewer = tc.reviewer
                db_tc.approved_at = tc.approved_at
                db_tc.generated_at = tc.generated_at
                db_tc.is_frozen = tc.is_frozen
                db_tc.record_video = tc.record_video
                db_tc.jira_issue_key = tc.jira_issue_key
                db_tc.jira_issue_url = tc.jira_issue_url
                db_tc.jira_sync_status = tc.jira_sync_status
                db_tc.jira_last_synced_at = tc.jira_last_synced_at
                db_tc.test_data = tc.test_data
                db_tc.test_data_sets = tc.test_data_sets
                db_tc.test_data_profiles = tc.test_data_profiles
                db_tc.script_validation_status = _get_val(tc.script_validation_status)
                db_tc.script_validation_attempts = tc.script_validation_attempts
                db_tc.script_validation_completed_at = tc.script_validation_completed_at
                db_tc.script_validation_diagnostic = tc.script_validation_diagnostic
                db_tc.groundedness_score = tc.groundedness_score
                db_tc.unsupported_claims = tc.unsupported_claims
                db_tc.ai_provenance = _provenance_out(tc)
                db_tc.quality_report = _report_out(tc.quality_report)
                db_tc.script_quality_report = _report_out(tc.script_quality_report)
                db_tc.is_deleted = False
        self._flush_or_commit()

    def update_test_case(self, test_case: TestCase) -> TestCase | None:
        session = self.session
        stmt = select(TestCaseDB).where(TestCaseDB.id == test_case.id, TestCaseDB.is_deleted.is_(False))
        db_tc = session.scalar(stmt)
        if not db_tc:
            return None
        db_tc.title = test_case.title
        db_tc.preconditions = test_case.preconditions
        db_tc.steps = test_case.steps
        db_tc.expected_result = test_case.expected_result
        db_tc.priority = _get_val(test_case.priority)
        db_tc.status = _get_val(test_case.status)
        db_tc.confidence = test_case.confidence
        db_tc.evaluation_status = _get_val(test_case.evaluation_status)
        db_tc.evaluation_reason = test_case.evaluation_reason
        db_tc.playwright_script = test_case.playwright_script
        db_tc.reviewer = test_case.reviewer
        db_tc.approved_at = test_case.approved_at
        db_tc.generated_at = test_case.generated_at
        db_tc.is_frozen = test_case.is_frozen
        db_tc.record_video = test_case.record_video
        db_tc.jira_issue_key = test_case.jira_issue_key
        db_tc.jira_issue_url = test_case.jira_issue_url
        db_tc.jira_sync_status = test_case.jira_sync_status
        db_tc.jira_last_synced_at = test_case.jira_last_synced_at
        db_tc.test_data = test_case.test_data
        db_tc.test_data_sets = test_case.test_data_sets
        db_tc.test_data_profiles = test_case.test_data_profiles
        db_tc.script_validation_status = _get_val(test_case.script_validation_status)
        db_tc.script_validation_attempts = test_case.script_validation_attempts
        db_tc.script_validation_completed_at = test_case.script_validation_completed_at
        db_tc.script_validation_diagnostic = test_case.script_validation_diagnostic
        db_tc.groundedness_score = test_case.groundedness_score
        db_tc.unsupported_claims = test_case.unsupported_claims
        db_tc.ai_provenance = _provenance_out(test_case)
        db_tc.quality_report = _report_out(test_case.quality_report)
        db_tc.script_quality_report = _report_out(test_case.script_quality_report)
        self._flush_or_commit()
        return test_case

    def get_test_case(self, test_case_id: UUID, include_deleted: bool = False) -> TestCase | None:
        session = self.session
        stmt = select(TestCaseDB).where(TestCaseDB.id == test_case_id)
        if not include_deleted:
            stmt = stmt.where(TestCaseDB.is_deleted.is_(False))
        db_tc = session.scalar(stmt)
        if not db_tc:
            return None
        return TestCase.model_validate(db_tc, from_attributes=True)

    def delete_test_case(self, test_case_id: UUID, deleted_by: UUID | None = None) -> bool:
        session = self.session
        stmt = select(TestCaseDB).where(TestCaseDB.id == test_case_id, TestCaseDB.is_deleted.is_(False))
        db_tc = session.scalar(stmt)
        if not db_tc:
            return False
        db_tc.is_deleted = True
        db_tc.deleted_at = datetime.now(timezone.utc)
        db_tc.deleted_by = deleted_by
        self._flush_or_commit()
        return True

    def delete_test_cases_for_scenario(self, scenario_id: UUID) -> None:
        session = self.session
        stmt = select(TestCaseDB).where(TestCaseDB.scenario_id == scenario_id, TestCaseDB.is_deleted.is_(False))
        db_tcs = session.scalars(stmt).all()
        now = datetime.now(timezone.utc)
        for tc in db_tcs:
            tc.is_deleted = True
            tc.deleted_at = now
        self._flush_or_commit()

    def delete_execution(self, execution_id: UUID, deleted_by: UUID | None = None) -> bool:
        session = self.session
        stmt = select(ExecutionDB).where(ExecutionDB.id == execution_id)
        db_ex = session.scalar(stmt)
        if not db_ex:
            return False
        session.delete(db_ex)
        self._flush_or_commit()
        return True

    def delete_failed_executions(self, project_id: UUID, deleted_by: UUID | None = None) -> int:
        session = self.session
        stmt = select(ExecutionDB).where(
            ExecutionDB.project_id == project_id,
            # The same as the JSON store: a run with no verdict (error) counts as failed.
            ExecutionDB.status.in_(('failed', 'error'))
        )
        db_execs = session.scalars(stmt).all()
        for ex in db_execs:
            session.delete(ex)
        self._flush_or_commit()
        return len(db_execs)

    def get_documents(self, project_id: UUID) -> list[Document]:
        session = self.session
        stmt = select(DocumentDB).where(DocumentDB.project_id == project_id)
        db_docs = session.scalars(stmt).all()
        return [_document_from_db(d) for d in db_docs]

    def get_document(self, project_id: UUID, document_id: UUID) -> Document | None:
        session = self.session
        stmt = select(DocumentDB).where(DocumentDB.project_id == project_id, DocumentDB.id == document_id)
        d = session.scalar(stmt)
        if not d:
            return None
        return _document_from_db(d)

    def save_document(self, document: Document) -> None:
        session = self.session
        stmt = select(DocumentDB).where(DocumentDB.id == document.id)
        db_doc = session.scalar(stmt)
        if not db_doc:
            db_doc = DocumentDB(
                id=document.id,
                project_id=document.project_id,
                filename=document.filename,
                original_filename=document.original_filename,
                mime_type=document.mime_type,
                size=document.size,
                uploaded_at=document.uploaded_at,
                storage_provider="local",
                storage_key=document.storage_path,
                embedding_status=document.embedding_status,
                vector_collection=document.vector_collection,
                remote_doc_id=document.remote_doc_id,
                error=document.error,
                metadata_json=document.metadata
            )
            session.add(db_doc)
        else:
            db_doc.filename = document.filename
            db_doc.original_filename = document.original_filename
            db_doc.mime_type = document.mime_type
            db_doc.size = document.size
            db_doc.uploaded_at = document.uploaded_at
            db_doc.storage_key = document.storage_path
            db_doc.embedding_status = document.embedding_status
            db_doc.vector_collection = document.vector_collection
            db_doc.remote_doc_id = document.remote_doc_id
            db_doc.error = document.error
            db_doc.metadata_json = document.metadata
        self._flush_or_commit()

    def delete_document(self, project_id: UUID, document_id: UUID) -> bool:
        session = self.session
        stmt = select(DocumentDB).where(DocumentDB.project_id == project_id, DocumentDB.id == document_id)
        db_doc = session.scalar(stmt)
        if not db_doc:
            return False
        session.delete(db_doc)
        self._flush_or_commit()
        return True

    def find_documents_by_remote_ids(self, project_id: UUID, remote_ids: list[str]) -> list[Document]:
        ids = [r for r in remote_ids if r]
        if not ids:
            return []
        session = self.session
        stmt = select(DocumentDB).where(DocumentDB.project_id == project_id, DocumentDB.remote_doc_id.in_(ids))
        return [_document_from_db(d) for d in session.scalars(stmt).all()]

    def set_project_rag_dataset(self, project_id: UUID, dataset_id: str) -> str | None:
        """Write the dataset ID only while the field is empty (one conditional
        UPDATE), then return the stored value. Never saves a whole Project."""
        session = self.session
        session.execute(
            update(ProjectDB)
            .where(ProjectDB.id == project_id, ProjectDB.rag_dataset_id.is_(None))
            .values(rag_dataset_id=dataset_id)
        )
        self._flush_or_commit()
        return self.session.scalar(select(ProjectDB.rag_dataset_id).where(ProjectDB.id == project_id))

    # ------------------------------------------------------------ knowledge entries

    @staticmethod
    def _knowledge_entry_from_db(e: KnowledgeEntryDB) -> KnowledgeEntry:
        return KnowledgeEntry(
            id=e.id,
            project_id=e.project_id,
            source_type=e.source_type,
            source_ref=e.source_ref,
            title=e.title,
            remote_doc_id=e.remote_doc_id,
            content_hash=e.content_hash,
            status=e.status,
            error=e.error,
            indexed_at=e.indexed_at,
        )

    def _knowledge_entry_row(self, project_id: UUID, source_type: str, source_ref: str):
        return self.session.scalar(
            select(KnowledgeEntryDB).where(
                KnowledgeEntryDB.project_id == project_id,
                KnowledgeEntryDB.source_type == source_type,
                KnowledgeEntryDB.source_ref == source_ref,
            )
        )

    def get_knowledge_entry(self, project_id: UUID, source_type: str, source_ref: str) -> KnowledgeEntry | None:
        row = self._knowledge_entry_row(project_id, source_type, source_ref)
        return self._knowledge_entry_from_db(row) if row else None

    def save_knowledge_entry(self, entry: KnowledgeEntry) -> None:
        row = self._knowledge_entry_row(entry.project_id, entry.source_type, entry.source_ref)
        if row is None:
            row = KnowledgeEntryDB(
                id=entry.id,
                project_id=entry.project_id,
                source_type=entry.source_type,
                source_ref=entry.source_ref,
            )
            self.session.add(row)
        row.title = entry.title[:500]
        row.remote_doc_id = entry.remote_doc_id
        row.content_hash = entry.content_hash
        row.status = entry.status
        row.error = entry.error
        row.indexed_at = entry.indexed_at
        self._flush_or_commit()

    def delete_knowledge_entry(self, project_id: UUID, source_type: str, source_ref: str) -> bool:
        row = self._knowledge_entry_row(project_id, source_type, source_ref)
        if row is None:
            return False
        self.session.delete(row)
        self._flush_or_commit()
        return True

    def list_knowledge_entries(self, project_id: UUID) -> list[KnowledgeEntry]:
        stmt = select(KnowledgeEntryDB).where(KnowledgeEntryDB.project_id == project_id)
        return [self._knowledge_entry_from_db(e) for e in self.session.scalars(stmt).all()]

    def find_knowledge_entries_by_remote_ids(self, project_id: UUID, remote_ids: list[str]) -> list[KnowledgeEntry]:
        ids = [r for r in remote_ids if r]
        if not ids:
            return []
        stmt = select(KnowledgeEntryDB).where(
            KnowledgeEntryDB.project_id == project_id, KnowledgeEntryDB.remote_doc_id.in_(ids)
        )
        return [self._knowledge_entry_from_db(e) for e in self.session.scalars(stmt).all()]

    # ------------------------------------------------------------ pending remote deletes (spec 0007)

    @staticmethod
    def _remote_delete_from_db(r: KnowledgeRemoteDeleteDB) -> KnowledgeRemoteDelete:
        return KnowledgeRemoteDelete(
            id=r.id,
            project_id=r.project_id,
            kind=r.kind,
            dataset_id=r.dataset_id,
            remote_doc_id=r.remote_doc_id,
            reason=r.reason,
            attempts=r.attempts or 0,
            last_error=r.last_error,
            created_at=r.created_at,
            last_attempt_at=r.last_attempt_at,
        )

    def _dataset_delete_row(self, dataset_id: str):
        return self.session.scalar(
            select(KnowledgeRemoteDeleteDB).where(
                KnowledgeRemoteDeleteDB.kind == REMOTE_DELETE_DATASET,
                KnowledgeRemoteDeleteDB.dataset_id == dataset_id,
            )
        )

    def _existing_remote_delete(self, row: KnowledgeRemoteDelete):
        """The row that already covers this target: the AC-2 duplicate or absorb answer.
        Returns (found, value): value is the existing row, or None when absorbed."""
        dataset_row = self._dataset_delete_row(row.dataset_id)
        if row.kind == REMOTE_DELETE_DATASET:
            return (True, self._remote_delete_from_db(dataset_row)) if dataset_row is not None else (False, None)
        if dataset_row is not None:
            return True, None
        existing = self.session.scalar(
            select(KnowledgeRemoteDeleteDB).where(
                KnowledgeRemoteDeleteDB.kind == REMOTE_DELETE_DOCUMENT,
                KnowledgeRemoteDeleteDB.dataset_id == row.dataset_id,
                KnowledgeRemoteDeleteDB.remote_doc_id == row.remote_doc_id,
            )
        )
        return (True, self._remote_delete_from_db(existing)) if existing is not None else (False, None)

    def add_remote_delete(self, row: KnowledgeRemoteDelete) -> KnowledgeRemoteDelete | None:
        found, value = self._existing_remote_delete(row)
        if found:
            return value
        session = self.session
        if row.kind == REMOTE_DELETE_DATASET:
            # A dataset delete covers every document in it (AC-2), in the same transaction.
            session.execute(
                delete(KnowledgeRemoteDeleteDB).where(
                    KnowledgeRemoteDeleteDB.kind == REMOTE_DELETE_DOCUMENT,
                    KnowledgeRemoteDeleteDB.dataset_id == row.dataset_id,
                )
            )
        session.add(
            KnowledgeRemoteDeleteDB(
                id=row.id,
                project_id=row.project_id,
                kind=row.kind,
                dataset_id=row.dataset_id,
                remote_doc_id=row.remote_doc_id,
                reason=row.reason,
                attempts=row.attempts,
                last_error=(row.last_error or None) and row.last_error[:REMOTE_DELETE_ERROR_CHARS],
                created_at=row.created_at,
                last_attempt_at=row.last_attempt_at,
            )
        )
        try:
            self._flush_or_commit()
        except IntegrityError:
            # A racing insert won the partial unique index: roll back, then return its row.
            self.rollback()
            found, value = self._existing_remote_delete(row)
            if not found:
                raise
            return value
        return row

    def get_remote_delete(self, row_id: UUID) -> KnowledgeRemoteDelete | None:
        row = self.session.get(KnowledgeRemoteDeleteDB, row_id)
        return self._remote_delete_from_db(row) if row is not None else None

    def get_dataset_delete(self, dataset_id: str) -> KnowledgeRemoteDelete | None:
        row = self._dataset_delete_row(dataset_id)
        return self._remote_delete_from_db(row) if row is not None else None

    def list_remote_deletes(self, project_id: UUID | None = None) -> list[KnowledgeRemoteDelete]:
        stmt = select(KnowledgeRemoteDeleteDB).order_by(KnowledgeRemoteDeleteDB.created_at)
        if project_id is not None:
            stmt = stmt.where(KnowledgeRemoteDeleteDB.project_id == project_id)
        return [self._remote_delete_from_db(r) for r in self.session.scalars(stmt).all()]

    def record_remote_delete_failure(self, row_id: UUID, error: str, at: datetime) -> None:
        # One atomic UPDATE, so the server and the script never lose an attempt.
        self.session.execute(
            update(KnowledgeRemoteDeleteDB)
            .where(KnowledgeRemoteDeleteDB.id == row_id)
            .values(
                attempts=KnowledgeRemoteDeleteDB.attempts + 1,
                last_error=(error or "")[:REMOTE_DELETE_ERROR_CHARS],
                last_attempt_at=at,
            )
        )
        self._flush_or_commit()

    def remove_remote_delete(self, row_id: UUID) -> bool:
        result = self.session.execute(delete(KnowledgeRemoteDeleteDB).where(KnowledgeRemoteDeleteDB.id == row_id))
        removed = (result.rowcount or 0) > 0
        self._flush_or_commit()
        return removed

    # Triage fields written by the log analyser (ExecutionAnalysisAgent and
    # LogAnalysisService) and Jira sync; mapped the same way on read and write.
    _EXECUTION_TRIAGE_FIELDS = (
        "failure_category",
        "root_cause_summary",
        "trace_analysis",
        "screenshot_findings",
        "suggest_retry",
        "retest_pending_candidate",
        "failing_step",
        "evidence",
        "confidence",
        "flaky_score",
        "frontend_error_detected",
        "frontend_error_details",
        "run_history_summary",
        "jira_bug_id",
        "jira_bug_url",
        "bug_report_id",
        "heal_rerun_of",
    )

    @staticmethod
    def _heal_ids_out(result: ExecutionResult):
        return [str(heal_id) for heal_id in result.heal_ids] if result.heal_ids is not None else None

    def _to_execution_result(self, ex: ExecutionDB) -> ExecutionResult:
        return ExecutionResult(
            id=ex.id,
            test_case_id=ex.test_case_id,
            status=ex.status,
            duration_seconds=ex.duration_seconds,
            error_message=ex.error_message,
            screenshot_path=ex.screenshot_path,
            video_path=ex.video_path,
            trace_path=ex.trace_path,
            browser_version=ex.browser_version,
            executed_at=ex.executed_at,
            test_cycle_id=ex.test_cycle_id,
            batch_id=ex.batch_id,
            timeline=ex.timeline,
            screenshots=ex.screenshots,
            project_config_snapshot=ex.project_config_snapshot,
            heal_ids=getattr(ex, "heal_ids", None),
            ai_provenance=getattr(ex, "ai_provenance", None) or {},
            analysis_status=getattr(ex, "analysis_status", None),
            analyzed_at=getattr(ex, "analyzed_at", None),
            **{field: getattr(ex, field) for field in self._EXECUTION_TRIAGE_FIELDS},
        )

    def get_execution_results(self, project_id: UUID) -> list[ExecutionResult]:
        session = self.session
        stmt = select(ExecutionDB).where(ExecutionDB.project_id == project_id)
        return [self._to_execution_result(ex) for ex in session.scalars(stmt).all()]

    def get_execution_result(self, project_id: UUID, execution_id: UUID) -> ExecutionResult | None:
        session = self.session
        stmt = select(ExecutionDB).where(ExecutionDB.project_id == project_id, ExecutionDB.id == execution_id)
        ex = session.scalar(stmt)
        return self._to_execution_result(ex) if ex else None

    def get_execution_project_id(self, execution_id: UUID) -> UUID | None:
        return self.session.scalar(select(ExecutionDB.project_id).where(ExecutionDB.id == execution_id))

    def get_execution_results_for_batch(self, project_id: UUID, batch_id: UUID) -> list[ExecutionResult]:
        stmt = (
            select(ExecutionDB)
            .where(ExecutionDB.project_id == project_id, ExecutionDB.batch_id == batch_id)
            .order_by(ExecutionDB.executed_at)
        )
        return [self._to_execution_result(ex) for ex in self.session.scalars(stmt).all()]

    def save_execution_result(self, project_id: UUID, result: ExecutionResult) -> None:
        session = self.session
        stmt = select(ExecutionDB).where(ExecutionDB.id == result.id)
        db_ex = session.scalar(stmt)
        
        # Validate test_cycle_id exists in database before using it
        test_cycle_id_to_use = None
        if result.test_cycle_id:
            stmt_cycle = select(TestCycleDB).where(TestCycleDB.id == result.test_cycle_id)
            db_cycle = session.scalar(stmt_cycle)
            if db_cycle:
                test_cycle_id_to_use = result.test_cycle_id
            else:
                print(f"[Repository] test_cycle_id {result.test_cycle_id} not found in test_cycles table, setting to None")
        
        if not db_ex:
            db_ex = ExecutionDB(
                id=result.id,
                test_case_id=result.test_case_id,
                project_id=project_id,
                test_cycle_id=test_cycle_id_to_use,
                batch_id=result.batch_id,
                status=result.status.value,
                duration_seconds=result.duration_seconds,
                error_message=result.error_message,
                screenshot_path=result.screenshot_path,
                video_path=result.video_path,
                trace_path=result.trace_path,
                browser_version=result.browser_version,
                executed_at=result.executed_at,
                timeline=result.timeline,
                screenshots=result.screenshots,
                project_config_snapshot=result.project_config_snapshot,
                heal_ids=self._heal_ids_out(result),
                ai_provenance=_provenance_out(result),
                analysis_status=_get_val(result.analysis_status),
                analyzed_at=result.analyzed_at,
                **{field: getattr(result, field) for field in self._EXECUTION_TRIAGE_FIELDS},
            )
            session.add(db_ex)
        else:
            db_ex.status = result.status.value
            db_ex.duration_seconds = result.duration_seconds
            db_ex.error_message = result.error_message
            db_ex.screenshot_path = result.screenshot_path
            db_ex.video_path = result.video_path
            db_ex.trace_path = result.trace_path
            db_ex.browser_version = result.browser_version
            db_ex.executed_at = result.executed_at
            db_ex.test_cycle_id = test_cycle_id_to_use
            # Spec 0012: a saved batch id never changes.
            if db_ex.batch_id is None:
                db_ex.batch_id = result.batch_id
            db_ex.timeline = result.timeline
            db_ex.screenshots = result.screenshots
            # Spec 0024: a stale copy (null or pending status) never undoes a
            # final analysis. Keep the stored analysis fields, and the stored
            # bug fields when the incoming ones are empty.
            keep_analysis = (
                db_ex.analysis_status in FINAL_ANALYSIS_STATUSES
                and _get_val(result.analysis_status) in (None, AnalysisStatus.PENDING.value)
            )
            provenance = _provenance_out(result)
            for field in self._EXECUTION_TRIAGE_FIELDS:
                if keep_analysis and field in ANALYSIS_OWNED_FIELDS:
                    continue
                if keep_analysis and field in ANALYSIS_BUG_FIELDS and getattr(result, field) is None:
                    continue
                setattr(db_ex, field, getattr(result, field))
            if keep_analysis:
                stored = dict(db_ex.ai_provenance or {})
                if "analysis" in stored:
                    provenance["analysis"] = stored["analysis"]
                else:
                    provenance.pop("analysis", None)
            else:
                db_ex.analysis_status = _get_val(result.analysis_status)
                db_ex.analyzed_at = result.analyzed_at
            db_ex.ai_provenance = provenance
            db_ex.heal_ids = self._heal_ids_out(result)
            # The snapshot is immutable: keep the first one, only fill it when missing.
            if db_ex.project_config_snapshot is None:
                db_ex.project_config_snapshot = result.project_config_snapshot
        self._flush_or_commit()

    @staticmethod
    def _analysis_value(field: str, value):
        if field == "analysis_status":
            return _get_val(value)
        if field == "bug_report_id" and value is not None and not isinstance(value, UUID):
            return UUID(str(value))
        return value

    def save_execution_analysis(self, project_id: UUID, execution_id: UUID, fields: dict) -> bool:
        """Spec 0024, AC-4: write only the analysis owned fields, and only while
        the stored status is still `pending`. False when the run is gone or no
        longer pending. `ai_provenance` is merged by key, never replaced."""
        session = self.session
        stmt = (
            select(ExecutionDB)
            .where(ExecutionDB.project_id == project_id, ExecutionDB.id == execution_id)
            .with_for_update()
        )
        db_ex = session.scalar(stmt)
        if db_ex is None or db_ex.analysis_status != AnalysisStatus.PENDING.value:
            self._flush_or_commit()
            return False
        for field, value in fields.items():
            if field == "ai_provenance":
                merged = dict(db_ex.ai_provenance or {})
                for key, item in (value or {}).items():
                    merged[key] = item.model_dump(mode="json") if hasattr(item, "model_dump") else item
                db_ex.ai_provenance = merged
            elif field in ANALYSIS_OWNED_FIELDS:
                setattr(db_ex, field, self._analysis_value(field, value))
        self._flush_or_commit()
        return True

    def save_execution_bug_fields(self, project_id: UUID, execution_id: UUID, fields: dict) -> bool:
        """Spec 0024, AC-6: write the bug fields only, with no status condition."""
        session = self.session
        stmt = select(ExecutionDB).where(ExecutionDB.project_id == project_id, ExecutionDB.id == execution_id)
        db_ex = session.scalar(stmt)
        if db_ex is None:
            self._flush_or_commit()
            return False
        for field, value in fields.items():
            if field in ANALYSIS_BUG_FIELDS:
                setattr(db_ex, field, self._analysis_value(field, value))
        self._flush_or_commit()
        return True

    def get_pending_analysis_executions(self) -> list[tuple[UUID, UUID, datetime]]:
        """Spec 0024, AC-12: (project_id, execution_id, executed_at) of every
        run still `pending`, oldest first."""
        stmt = (
            select(ExecutionDB.project_id, ExecutionDB.id, ExecutionDB.executed_at)
            .where(ExecutionDB.analysis_status == AnalysisStatus.PENDING.value)
            .order_by(ExecutionDB.executed_at)
        )
        rows = [(row[0], row[1], row[2]) for row in self.session.execute(stmt).all()]
        self._flush_or_commit()
        return rows

    def get_scenario_notes(self, scenario_id: UUID) -> list[str]:
        session = self.session
        stmt = select(ScenarioNoteDB).where(ScenarioNoteDB.scenario_id == scenario_id)
        db_notes = session.scalars(stmt).all()
        return [n.note for n in db_notes]

    def add_scenario_note(self, scenario_id: UUID, note: str) -> None:
        session = self.session
        timestamp = datetime.now().strftime("%Y-%m-%d %I:%M %p")
        formatted = f"[{timestamp}] {note}"
        db_note = ScenarioNoteDB(scenario_id=scenario_id, note=formatted)
        session.add(db_note)
        self._flush_or_commit()

    def get_test_case_notes(self, test_case_id: UUID) -> list[str]:
        session = self.session
        stmt = select(TestCaseNoteDB).where(TestCaseNoteDB.test_case_id == test_case_id)
        db_notes = session.scalars(stmt).all()
        return [n.note for n in db_notes]

    def add_test_case_note(self, test_case_id: UUID, note: str) -> None:
        session = self.session
        timestamp = datetime.now().strftime("%Y-%m-%d %I:%M %p")
        formatted = f"[{timestamp}] {note}"
        db_note = TestCaseNoteDB(test_case_id=test_case_id, note=formatted)
        session.add(db_note)
        self._flush_or_commit()

    def get_requirement(self, requirement_id: UUID) -> Requirement | None:
        session = self.session
        stmt = select(RequirementDB).where(RequirementDB.id == requirement_id, RequirementDB.deleted_at.is_(None))
        r = session.scalar(stmt)
        if not r:
            return None
        return Requirement(
            id=r.id,
            title=r.title,
            description=r.description,
            source=RequirementSource(r.source),
            uploaded_at=r.uploaded_at,
            original_filename=r.original_filename,
            requirement_id=r.requirement_id,
            requirement_title=r.requirement_title,
            priority=r.priority,
            business_domain=r.business_domain,
            attachments=r.attachments,
            release_id=r.release_id
        )

    def get_requirement_project_id(self, requirement_id: UUID) -> UUID | None:
        session = self.session
        stmt = select(RequirementDB.project_id).where(
            RequirementDB.id == requirement_id,
            RequirementDB.is_deleted.is_(False),
        )
        return session.scalar(stmt)

    def get_scenario(self, scenario_id: UUID) -> Scenario | None:
        session = self.session
        stmt = select(ScenarioDB).where(ScenarioDB.id == scenario_id, ScenarioDB.deleted_at.is_(None))
        s = session.scalar(stmt)
        if not s:
            return None
        return Scenario.model_validate(s, from_attributes=True)

    def get_report_by_execution(self, execution_id: UUID) -> dict | None:
        session = self.session
        stmt = select(ReportDB).where(ReportDB.execution_id == execution_id)
        rep = session.scalar(stmt)
        if not rep:
            return None
        return {
            "id": str(rep.id),
            "project_id": str(rep.project_id),
            "execution_id": str(rep.execution_id),
            "junit_path": rep.junit_path,
            "html_path": rep.html_path,
            "pdf_path": rep.pdf_path,
            "created_at": rep.created_at.isoformat()
        }

    def save_report(self, project_id: UUID, execution_id: UUID, report_payload: dict) -> dict:
        session = self.session
        stmt = select(ReportDB).where(ReportDB.execution_id == execution_id)
        db_rep = session.scalar(stmt)
        if not db_rep:
            db_rep = ReportDB(
                id=report_payload.get("id") or uuid4(),
                project_id=project_id,
                execution_id=execution_id,
                junit_path=report_payload.get("junit_path"),
                html_path=report_payload.get("html_path"),
                pdf_path=report_payload.get("pdf_path"),
                jira_attachment_id=report_payload.get("jira_attachment_id"),
                jira_last_uploaded_at=report_payload.get("jira_last_uploaded_at")
            )
            session.add(db_rep)
            rep_id = db_rep.id
            created_at = db_rep.created_at
        else:
            db_rep.junit_path = report_payload.get("junit_path")
            db_rep.html_path = report_payload.get("html_path")
            db_rep.pdf_path = report_payload.get("pdf_path")
            db_rep.jira_attachment_id = report_payload.get("jira_attachment_id")
            db_rep.jira_last_uploaded_at = report_payload.get("jira_last_uploaded_at")
            rep_id = db_rep.id
            created_at = db_rep.created_at
        self._flush_or_commit()
        return {
            "id": str(rep_id),
            "project_id": str(project_id),
            "execution_id": str(execution_id),
            "junit_path": report_payload.get("junit_path"),
            "html_path": report_payload.get("html_path"),
            "pdf_path": report_payload.get("pdf_path"),
            "jira_attachment_id": report_payload.get("jira_attachment_id"),
            "jira_last_uploaded_at": report_payload.get("jira_last_uploaded_at") if report_payload.get("jira_last_uploaded_at") else (created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at)),
            "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at)
        }

    def list_releases(self, project_id: UUID) -> list[Release]:
        session = self.session
        stmt = select(ReleaseDB).where(ReleaseDB.project_id == project_id)
        db_releases = session.scalars(stmt).all()
        return [
            Release(
                id=r.id,
                project_id=r.project_id,
                name=r.name,
                description=r.description,
                status=r.status,
                start_date=r.start_date,
                end_date=r.end_date
            )
            for r in db_releases
        ]

    def create_release(self, project_id: UUID, name: str, description: str | None = None, status: str = "Active", start_date: datetime | None = None, end_date: datetime | None = None) -> Release:
        from uuid import uuid4
        session = self.session
        release_id = uuid4()
        db_release = ReleaseDB(
            id=release_id,
            project_id=project_id,
            name=name,
            description=description,
            status=status,
            start_date=start_date,
            end_date=end_date
        )
        session.add(db_release)
        self._flush_or_commit()
        return Release(
            id=release_id,
            project_id=project_id,
            name=name,
            description=description,
            status=status,
            start_date=start_date,
            end_date=end_date
        )

    def get_release(self, release_id: UUID) -> Release | None:
        session = self.session
        stmt = select(ReleaseDB).where(ReleaseDB.id == release_id)
        r = session.scalar(stmt)
        if not r:
            return None
        return Release(
            id=r.id,
            project_id=r.project_id,
            name=r.name,
            description=r.description,
            status=r.status,
            start_date=r.start_date,
            end_date=r.end_date
        )

    def list_test_cycles(self, release_id: UUID) -> list[TestCycle]:
        session = self.session
        stmt = select(TestCycleDB).where(TestCycleDB.release_id == release_id)
        db_cycles = session.scalars(stmt).all()
        return [
            TestCycle(
                id=c.id,
                release_id=c.release_id,
                name=c.name,
                description=c.description,
                status=c.status,
                created_at=c.created_at
            )
            for c in db_cycles
        ]

    def create_test_cycle(self, release_id: UUID, name: str, description: str | None = None, status: str = "Active") -> TestCycle:
        from uuid import uuid4
        from datetime import datetime, timezone
        session = self.session
        cycle_id = uuid4()
        created_at = datetime.now(timezone.utc)
        db_cycle = TestCycleDB(
            id=cycle_id,
            release_id=release_id,
            name=name,
            description=description,
            status=status,
            created_at=created_at
        )
        session.add(db_cycle)
        self._flush_or_commit()
        return TestCycle(
            id=cycle_id,
            release_id=release_id,
            name=name,
            description=description,
            status=status,
            created_at=created_at
        )

    def get_test_cycle(self, cycle_id: UUID) -> TestCycle | None:
        session = self.session
        stmt = select(TestCycleDB).where(TestCycleDB.id == cycle_id)
        c = session.scalar(stmt)
        if not c:
            return None
        return TestCycle(
            id=c.id,
            release_id=c.release_id,
            name=c.name,
            description=c.description,
            status=c.status,
            created_at=c.created_at
        )

    def reset_demo_data(self) -> None:
        session = self.session
        try:
            # Find projects to delete matching sample names
            projects = session.query(ProjectDB).all()
            projects_to_delete = []
            for p in projects:
                name_lower = p.name.lower()
                if any(k in name_lower for k in ["bank", "vehicle", "tricentis", "adactin"]):
                    projects_to_delete.append(p)

            project_ids = [p.id for p in projects_to_delete]
            
            if project_ids:
                # 1. Delete associated ProjectUsers
                from backend.database.db_models import ProjectUserDB
                session.query(ProjectUserDB).filter(ProjectUserDB.project_id.in_(project_ids)).delete(synchronize_session=False)

                # 2. Releases
                releases = session.query(ReleaseDB).filter(ReleaseDB.project_id.in_(project_ids)).all()
                release_ids = [r.id for r in releases]

                # 3. TestCycles
                cycle_ids = []
                if release_ids:
                    cycles = session.query(TestCycleDB).filter(TestCycleDB.release_id.in_(release_ids)).all()
                    cycle_ids = [c.id for c in cycles]

                # 4. Requirements
                reqs = session.query(RequirementDB).filter(RequirementDB.project_id.in_(project_ids)).all()
                req_ids = [r.id for r in reqs]

                # 5. Scenarios
                scenario_ids = []
                if req_ids:
                    scenarios = session.query(ScenarioDB).filter(ScenarioDB.requirement_id.in_(req_ids)).all()
                    scenario_ids = [s.id for s in scenarios]

                # 6. TestCases
                tc_ids = []
                if scenario_ids:
                    tcs = session.query(TestCaseDB).filter(TestCaseDB.scenario_id.in_(scenario_ids)).all()
                    tc_ids = [t.id for t in tcs]

                # 7. Executions
                exec_ids = []
                if tc_ids:
                    execs = session.query(ExecutionDB).filter(ExecutionDB.test_case_id.in_(tc_ids)).all()
                    exec_ids = [e.id for e in execs]

                # Deletes:
                if scenario_ids:
                    session.query(ScenarioNoteDB).filter(ScenarioNoteDB.scenario_id.in_(scenario_ids)).delete(synchronize_session=False)
                if tc_ids:
                    session.query(TestCaseNoteDB).filter(TestCaseNoteDB.test_case_id.in_(tc_ids)).delete(synchronize_session=False)
                if exec_ids:
                    session.query(ReportDB).filter(ReportDB.execution_id.in_(exec_ids)).delete(synchronize_session=False)
                    session.query(ExecutionDB).filter(ExecutionDB.id.in_(exec_ids)).delete(synchronize_session=False)
                if tc_ids:
                    session.query(TestCaseDB).filter(TestCaseDB.id.in_(tc_ids)).delete(synchronize_session=False)
                if scenario_ids:
                    session.query(ScenarioDB).filter(ScenarioDB.id.in_(scenario_ids)).delete(synchronize_session=False)
                if req_ids:
                    session.query(RequirementDB).filter(RequirementDB.id.in_(req_ids)).delete(synchronize_session=False)
                if cycle_ids:
                    session.query(TestCycleDB).filter(TestCycleDB.id.in_(cycle_ids)).delete(synchronize_session=False)
                if release_ids:
                    session.query(ReleaseDB).filter(ReleaseDB.id.in_(release_ids)).delete(synchronize_session=False)
                
                session.query(DocumentDB).filter(DocumentDB.project_id.in_(project_ids)).delete(synchronize_session=False)
                session.query(ProjectDB).filter(ProjectDB.id.in_(project_ids)).delete(synchronize_session=False)

            # Clean orphaned entries
            all_projects = session.query(ProjectDB).all()
            all_project_ids = [p.id for p in all_projects]
            if all_project_ids:
                session.query(ReleaseDB).filter(~ReleaseDB.project_id.in_(all_project_ids)).delete(synchronize_session=False)
                session.query(RequirementDB).filter(~RequirementDB.project_id.in_(all_project_ids)).delete(synchronize_session=False)
                session.query(DocumentDB).filter(~DocumentDB.project_id.in_(all_project_ids)).delete(synchronize_session=False)
            else:
                session.query(ReleaseDB).delete(synchronize_session=False)
                session.query(RequirementDB).delete(synchronize_session=False)
                session.query(DocumentDB).delete(synchronize_session=False)

            all_releases = session.query(ReleaseDB).all()
            all_release_ids = [r.id for r in all_releases]
            if all_release_ids:
                session.query(TestCycleDB).filter(~TestCycleDB.release_id.in_(all_release_ids)).delete(synchronize_session=False)
            else:
                session.query(TestCycleDB).delete(synchronize_session=False)

            all_requirements = session.query(RequirementDB).all()
            all_req_ids = [r.id for r in all_requirements]
            if all_req_ids:
                session.query(ScenarioDB).filter(~ScenarioDB.requirement_id.in_(all_req_ids)).delete(synchronize_session=False)
            else:
                session.query(ScenarioDB).delete(synchronize_session=False)

            all_scenarios = session.query(ScenarioDB).all()
            all_scenario_ids = [s.id for s in all_scenarios]
            if all_scenario_ids:
                session.query(TestCaseDB).filter(~TestCaseDB.scenario_id.in_(all_scenario_ids)).delete(synchronize_session=False)
                session.query(ScenarioNoteDB).filter(~ScenarioNoteDB.scenario_id.in_(all_scenario_ids)).delete(synchronize_session=False)
            else:
                session.query(TestCaseDB).delete(synchronize_session=False)
                session.query(ScenarioNoteDB).delete(synchronize_session=False)

            all_testcases = session.query(TestCaseDB).all()
            all_tc_ids = [t.id for t in all_testcases]
            if all_tc_ids:
                session.query(ExecutionDB).filter(~ExecutionDB.test_case_id.in_(all_tc_ids)).delete(synchronize_session=False)
                session.query(TestCaseNoteDB).filter(~TestCaseNoteDB.test_case_id.in_(all_tc_ids)).delete(synchronize_session=False)
            else:
                session.query(ExecutionDB).delete(synchronize_session=False)
                session.query(TestCaseNoteDB).delete(synchronize_session=False)

            all_executions = session.query(ExecutionDB).all()
            all_exec_ids = [e.id for e in all_executions]
            if all_exec_ids:
                session.query(ReportDB).filter(~ReportDB.execution_id.in_(all_exec_ids)).delete(synchronize_session=False)
            else:
                session.query(ReportDB).delete(synchronize_session=False)

            session.commit()
        except Exception as e:
            session.rollback()
            raise e
