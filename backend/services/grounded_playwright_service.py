from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Callable
from uuid import UUID, uuid4

from sqlalchemy.exc import SQLAlchemyError

from backend.agents.application_reconnaissance_agent import (
    ApplicationInspectionError,
    ApplicationReconnaissanceAgent,
)
from backend.agents.playwright_agent import PlaywrightAgent
from backend.models.state import WorkflowState
from backend.models.test_case import EvaluationStatus, ScriptValidationStatus, TestCase
from backend.repository.project_repository import get_project_repository
from backend.services.agent_activity import record_activity
from backend.services.approval_service import keep_current_approval, require_approved
from backend.services.object_repository_service import ObjectRepositoryService
from backend.services.playwright_runner import PlaywrightRunner
from backend.services.playwright_script_validation import validate_playwright_script

logger = logging.getLogger(__name__)


def _report(test_case: TestCase, message: str) -> None:
    """One step in the live activity panel. Issue texts can quote test data, so give counts."""
    record_activity("Script Validator", f'"{test_case.title}": {message}')


class GroundedPlaywrightScriptService:
    _active_projects: set[UUID] = set()
    _active_projects_lock = threading.Lock()

    def __init__(
        self,
        repo=None,
        runner=None,
        inspector=None,
        agent_factory: Callable[[], PlaywrightAgent] | None = None,
    ):
        self._repo = repo
        self.runner = runner or PlaywrightRunner()
        self.inspector = inspector
        self.agent_factory = agent_factory

    @property
    def repo(self):
        return self._repo or get_project_repository()

    @property
    def object_repository(self) -> ObjectRepositoryService:
        return ObjectRepositoryService(project_repo=self.repo)

    def reserve_batch(self, project_id: UUID, test_case_ids: list[UUID]) -> list[TestCase]:
        cases = self._load_approved_cases(project_id, test_case_ids)
        with self._active_projects_lock:
            if project_id in self._active_projects:
                raise ValueError("A script validation batch is already running for this project")
            self._active_projects.add(project_id)
        try:
            for test_case in cases:
                test_case.script_validation_status = ScriptValidationStatus.RUNNING
                test_case.script_validation_attempts = 0
                test_case.script_validation_completed_at = None
                test_case.script_validation_diagnostic = None
                self._save(test_case)
        except Exception:
            with self._active_projects_lock:
                self._active_projects.discard(project_id)
            raise
        return cases

    def run_reserved_batch(self, project_id: UUID, test_case_ids: list[UUID]) -> None:
        try:
            try:
                self._run_batch(project_id, test_case_ids)
            except SQLAlchemyError:
                logger.exception(
                    "Grounded script validation persistence failed: project_id=%s",
                    project_id,
                )
                raise
            except Exception:
                logger.exception(
                    "Grounded script validation batch failed: project_id=%s",
                    project_id,
                )
                cases = [
                    test_case
                    for test_case_id in test_case_ids
                    if (test_case := self.repo.get_test_case(test_case_id)) is not None
                ]
                self._mark_unverified(
                    cases,
                    "The validation batch could not complete safely.",
                )
        finally:
            with self._active_projects_lock:
                self._active_projects.discard(project_id)

    def _save(self, test_case: TestCase) -> None:
        # Validation takes minutes, so an approval withdrawn meanwhile must stay withdrawn (spec 0015).
        keep_current_approval(self.repo, test_case)
        self.repo.update_test_case(test_case)

    def _load_approved_cases(
        self,
        project_id: UUID,
        test_case_ids: list[UUID],
    ) -> list[TestCase]:
        if not test_case_ids:
            raise ValueError("Select at least one approved test case")
        if len(set(test_case_ids)) != len(test_case_ids):
            raise ValueError("Duplicate test case ids are not allowed")
        project = self.repo.get_project(project_id)
        if not project:
            raise ValueError("Selected project was not found")
        if not project.is_safe_test_environment:
            raise ValueError("Project is not marked as a safe test environment")
        if (project.framework or "").casefold() != "playwright":
            raise ValueError("Grounded script validation currently requires Playwright")

        cases = []
        for case_id in test_case_ids:
            test_case = self.repo.get_test_case(case_id)
            if not test_case:
                raise ValueError(f"Test case {case_id} was not found")
            if test_case.evaluation_status != EvaluationStatus.APPROVED:
                raise ValueError(f"Test case {case_id} is not approved")
            scenario = self.repo.get_scenario(test_case.scenario_id)
            if not scenario or scenario.requirement_id not in project.requirements:
                raise ValueError(f"Test case {case_id} does not belong to the selected project")
            cases.append(test_case)
        return cases

    def _run_batch(self, project_id: UUID, test_case_ids: list[UUID]) -> None:
        cases = self._load_approved_cases(project_id, test_case_ids)

        try:
            evidence = self._inspector().inspect_project(
                project_id,
                cases,
                allow_invalid_login_probe=True,
            )
            self._ingest_object_evidence(project_id, evidence)
            if not evidence.get("pages"):
                raise ApplicationInspectionError(
                    "insufficient_evidence",
                    "The selected project returned no page evidence",
                )
        except SQLAlchemyError:
            raise
        except Exception:
            record_activity(
                "Application Inspector",
                f"Live inspection failed; {len(cases)} test case(s) left unverified",
            )
            self._mark_unverified(cases, "The selected site could not be inspected safely.")
            return

        for test_case in cases:
            try:
                requirement = self._requirement_for(test_case)
                self._validate_and_run_case(
                    project_id,
                    requirement,
                    test_case,
                    evidence,
                )
            except Exception as exc:
                if isinstance(exc, SQLAlchemyError):
                    raise
                latest_case = self.repo.get_test_case(test_case.id) or test_case
                latest_case.script_validation_status = ScriptValidationStatus.FAILED
                latest_case.script_validation_completed_at = datetime.now(timezone.utc)
                latest_case.script_validation_diagnostic = (
                    f"Script validation could not complete ({type(exc).__name__})."
                )
                self._save(latest_case)
                _report(latest_case, f"validation stopped ({type(exc).__name__})")

    def _validate_and_run_case(self, project_id, requirement, test_case, evidence) -> None:
        feedback = None
        latest_issues: list[str] = []
        for attempt in (1, 2):
            test_case.script_validation_attempts = attempt
            self._save(test_case)
            state = WorkflowState(
                project_id=project_id,
                requirement=requirement,
                generated_test_cases=[test_case],
                human_approved_test_case_ids=[test_case.id],
                dom_context=evidence,
                repair_feedback=feedback,
            )
            generated_state = self._agent(test_case).run(state)
            test_case = generated_state.generated_test_cases[0]
            unknown_keys: list[str] = []
            if not test_case.playwright_script:
                latest_issues = ["No script was generated"]
            else:
                self._save(test_case)
                unknown_keys = self.object_repository.unknown_keys(project_id, test_case.playwright_script)
                # Validate and run what the runner really receives: the script
                # with the current object repository locators injected.
                rendered = self.object_repository.render_for_test_case(test_case)
                try:
                    latest_issues = validate_playwright_script(
                        rendered,
                        evidence,
                        test_case.expected_result,
                    )
                except RuntimeError:
                    test_case.script_validation_status = ScriptValidationStatus.UNVERIFIED
                    test_case.script_validation_completed_at = datetime.now(timezone.utc)
                    test_case.script_validation_diagnostic = (
                        "The local TypeScript validator is unavailable."
                    )
                    self._save(test_case)
                    _report(test_case, "left unverified: the local TypeScript compiler is unavailable")
                    return

                if unknown_keys:
                    latest_issues = [
                        "The script references object repository keys that do not exist: "
                        + ", ".join(unknown_keys)
                        + "; use only keys listed in the OBJECT REPOSITORY section, as plain quoted strings"
                    ] + latest_issues
                if latest_issues:
                    _report(test_case, f"attempt {attempt}/2: static checks found {len(latest_issues)} issue(s)")
                else:
                    _report(test_case, f"attempt {attempt}/2: static checks passed · running it in Playwright")
                    require_approved([test_case])
                    started = time.perf_counter()
                    result = self.runner.run(
                        rendered,
                        str(uuid4()),
                        project_id=str(project_id),
                    )
                    if result.status != "passed":
                        latest_issues = ["Playwright execution did not pass"]
                    _report(
                        test_case,
                        f"attempt {attempt}/2: Playwright run {result.status} in {time.perf_counter() - started:.1f} s",
                    )

            if not latest_issues:
                test_case.script_validation_status = ScriptValidationStatus.VALIDATED
                test_case.script_validation_completed_at = datetime.now(timezone.utc)
                test_case.script_validation_diagnostic = None
                self._save(test_case)
                _report(test_case, f"validated on attempt {attempt}/2")
                return

            if attempt == 1:
                _report(test_case, "refreshing the page evidence for one repair")
                feedback = (
                    "The first script did not pass these checks: "
                    + "; ".join(latest_issues[:8])
                    + ". Use the refreshed page evidence and preserve the expected result."
                )
                try:
                    evidence = self._inspector().inspect_project(
                        project_id,
                        [test_case],
                        allow_invalid_login_probe=True,
                    )
                    self._ingest_object_evidence(project_id, evidence)
                except ApplicationInspectionError:
                    latest_issues = ["Fresh page evidence was unavailable for the repair"]
                    break

        test_case.script_validation_status = ScriptValidationStatus.FAILED
        test_case.script_validation_completed_at = datetime.now(timezone.utc)
        unknown_keys = self.object_repository.unknown_keys(project_id, test_case.playwright_script)
        test_case.script_validation_diagnostic = self._safe_diagnostic(
            ("Unknown object repository keys: " + ", ".join(unknown_keys)) if unknown_keys
            else "; ".join(latest_issues[:3]) or "Script validation failed.",
            test_case,
        )
        self._save(test_case)
        _report(
            test_case,
            f"failed validation after {test_case.script_validation_attempts} attempt(s) · "
            f"{len(latest_issues)} open issue(s)",
        )

    def _ingest_object_evidence(self, project_id: UUID, evidence: dict) -> None:
        """Feed reconnaissance candidates to the object repository; the prompt evidence stays unchanged."""
        recon_pages = ApplicationReconnaissanceAgent.pop_object_evidence(evidence)
        if not recon_pages:
            return
        try:
            self.object_repository.ingest_evidence(project_id, recon_pages)
        except SQLAlchemyError:
            raise
        except Exception as exc:
            logger.warning("Object repository ingest failed: project_id=%s error=%s", project_id, type(exc).__name__)

    def _requirement_for(self, test_case: TestCase):
        scenario = self.repo.get_scenario(test_case.scenario_id)
        if not scenario:
            raise ValueError("Test case scenario was not found")
        requirement = self.repo.get_requirement(scenario.requirement_id)
        if not requirement:
            raise ValueError("Test case requirement was not found")
        return requirement

    def _mark_unverified(self, cases: list[TestCase], diagnostic: str) -> None:
        completed_at = datetime.now(timezone.utc)
        for test_case in cases:
            test_case.script_validation_status = ScriptValidationStatus.UNVERIFIED
            test_case.script_validation_completed_at = completed_at
            test_case.script_validation_diagnostic = diagnostic
            self._save(test_case)

    @staticmethod
    def _safe_diagnostic(diagnostic: str, test_case: TestCase) -> str:
        safe_diagnostic = diagnostic
        for data_set in [test_case.test_data, *test_case.test_data_sets]:
            for value in data_set.values():
                if value:
                    safe_diagnostic = safe_diagnostic.replace(str(value), "[redacted]")
        return safe_diagnostic[:500]

    def _inspector(self):
        return self.inspector or ApplicationReconnaissanceAgent(repo=self.repo)

    def _agent(self, test_case: TestCase):
        # Cases with TestDataAgent datasets keep one test per dataset.
        return (
            self.agent_factory()
            if self.agent_factory
            else PlaywrightAgent(
                repo=self.repo,
                test_data_template=bool(test_case.test_data_sets),
            )
        )
