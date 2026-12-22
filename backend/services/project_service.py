import logging
from uuid import UUID, uuid4
from datetime import datetime, timezone
from backend.models.project import Project
from backend.models.requirement import Requirement
from backend.models.scenario import Scenario
from backend.models.test_case import TestCase
from backend.models.common import Priority
from backend.models.test_case import TestCaseStatus, EvaluationStatus
from backend.models.document import Document
from backend.models.execution_result import ExecutionResult
from backend.repository.project_repository import get_project_repository
from backend.services.ai_provenance import mark_edited
from backend.services.approval_service import approve, clear_approval, normalized_script, reset_approval
from backend.models.quality import MAX_CHANGE_CHARS, ArtifactType, FeedbackDecision
from backend.services.generation_feedback_service import changed_fields, get_generation_feedback_service
logger = logging.getLogger(__name__)


def expire_run_files(execution_ids: list[UUID]) -> None:
    """Spec 0026, AC-18: a deleted run's files are refused from now on and
    removed by the hourly check. Never raises: the run is already deleted.
    Every path that deletes a run calls it, the chat assistant included."""
    from backend.services.run_file_service import RunFileService

    run_files = RunFileService()
    for execution_id in execution_ids:
        try:
            run_files.expire_run(execution_id)
        except Exception:
            logger.exception("Run files were not expired: execution_id=%s", execution_id)


def _content_text(value) -> str:
    """Text as compared for an approval reset (spec 0015, AC-8): without blank lines and
    outer spaces, because the edit form sends every field back on each save."""
    if isinstance(value, list):
        value = "\n".join(str(line) for line in value)
    return "\n".join(line.strip() for line in str(value or "").splitlines() if line.strip())


def _record_review(project_id, artifact_type, item, old_status, new_status, reason, user_id, changes) -> None:
    """Keep a person's decision or edit of a generated item as reviewer feedback
    (spec 0027). A status reset with no edits teaches nothing and is skipped."""
    if project_id is None:
        return
    if new_status != old_status and new_status == "approved":
        decision = FeedbackDecision.APPROVED
    elif new_status != old_status and new_status == "rejected":
        decision = FeedbackDecision.REJECTED
    elif changes:
        decision = FeedbackDecision.EDITED
    else:
        return
    get_generation_feedback_service().record(
        project_id, artifact_type, item.id, decision,
        reason=reason, changes=changes, quality_report=getattr(item, "quality_report", None), user_id=user_id,
    )


def _script_change(before: str, after: str) -> dict[str, str]:
    """The changed lines of a script edit, as a compact before and after."""
    import difflib

    old_lines, new_lines = [], []
    for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0):
        if line.startswith(("---", "+++", "@@")):
            continue
        (old_lines if line.startswith("-") else new_lines).append(line[1:].strip())
    return {
        "before": "\n".join(old_lines)[:MAX_CHANGE_CHARS],
        "after": "\n".join(new_lines)[:MAX_CHANGE_CHARS],
    }


def _in_background(work) -> None:
    """Run `work` on its own thread, keeping the request's attribution (and
    leaving its database session behind, spec 0022)."""
    import threading

    from backend.services.llm_context import run_in_context

    threading.Thread(target=run_in_context(work), name="script-quality", daemon=True).start()


class ProjectService:
    # Spec 0027: injectable so tests score a hand edit with a fake judge, at once.
    quality_refiner = None
    run_in_background = staticmethod(_in_background)

    @property
    def repo(self):
        return get_project_repository()



    def list_projects(self) -> list[Project]:
        return self.repo.list_projects()

    def get_project(self, project_id: UUID) -> Project | None:
        return self.repo.get_project(project_id)

    def create_project(self, name: str, description: str, line_of_business: str = "general", framework: str = "playwright", jira_project_key: str | None = None, target_url: str | None = None, target_username: str | None = None, target_password_enc: str | None = None, owner_id: UUID | None = None, created_by: UUID | None = None) -> Project:
        return self.repo.create_project(
            name, description, line_of_business, framework, jira_project_key,
            target_url, target_username, target_password_enc, owner_id, created_by
        )

    def get_requirements(self, project_id: UUID) -> list[Requirement]:
        return self.repo.get_requirements(project_id)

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
        return self.repo.create_requirement(
            project_id, title, description, priority, business_domain, attachments,
            original_filename, requirement_id, requirement_title, release_id
        )

    def add_requirement(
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
        """Add a new requirement without replacing an existing one.

        `create_requirement` updates the row that already holds the same
        requirement key, so manual and file imports must never reuse a key.
        A missing or taken key is replaced with one unused in the project.
        """
        taken = {
            r.requirement_id
            for r in self.repo.get_requirements(project_id, include_deleted=True)
            if r.requirement_id
        }
        key = self._unique_requirement_key(requirement_id, taken)
        if requirement_id and key != requirement_id and title.startswith(f"{requirement_id}:"):
            title = f"{key}:{title[len(requirement_id) + 1:]}"
        return self.create_requirement(
            project_id, title, description, priority, business_domain, attachments,
            original_filename, key, requirement_title, release_id
        )

    @staticmethod
    def _unique_requirement_key(proposed: str | None, taken: set[str]) -> str:
        import re

        key = (proposed or "").strip()
        if key.lower() in ("", "nan", "none"):
            key = ""
        if key and key not in taken:
            return key
        if key and not re.fullmatch(r"REQ-\d+", key):
            suffix = 2
            while f"{key}-{suffix}" in taken:
                suffix += 1
            return f"{key}-{suffix}"
        numbers = [
            int(match.group(1))
            for match in (re.fullmatch(r"REQ-(\d+)", item) for item in taken)
            if match
        ]
        return f"REQ-{max(numbers, default=0) + 1:03d}"

    def save_requirement(
        self,
        requirement: Requirement,
        priority: str | None = None,
        business_domain: str | None = None,
        attachments: list[str] | None = None
    ) -> None:
        self.repo.save_requirement(requirement, priority, business_domain, attachments)

    def delete_requirement(self, requirement_id: UUID, deleted_by: UUID | None = None) -> bool:
        return self.repo.delete_requirement(requirement_id, deleted_by=deleted_by)

    def get_scenarios_for_requirement(self, requirement_id: UUID) -> list[Scenario]:
        return self.repo.get_scenarios(requirement_id)

    def get_scenarios_for_project(self, project_id: UUID) -> list[Scenario]:
        return self.repo.get_scenarios_for_project(project_id)

    def update_scenario(
        self,
        scenario_id: UUID,
        scenario_name: str | None = None,
        description: str | None = None,
        priority: Priority | None = None,
        approved: bool | None = None,
        rejected: bool | None = None,
        *,
        reviewer: str | None = None,
        editor: str | None = None,
        audit=None,
        project_id: UUID | None = None,
        feedback: str | None = None,
        user_id: UUID | None = None,
    ) -> Scenario | None:
        """`reviewer` names who approves and is required with `approved=True`.
        `audit(action, changes)` records a decision (spec 0015, AC-7). `editor`
        names who changed the text, for its AI label (spec 0017). With `project_id`,
        the decision and edits are kept as reviewer feedback, with `feedback` as the
        reason (spec 0027)."""
        scenario = self.repo.get_scenario(scenario_id)
        if not scenario:
            return None
        old_status = self._scenario_status(scenario)
        before = {"scenario_name": scenario.scenario_name, "description": scenario.description}
        if any(
            new is not None and new != old
            for new, old in ((scenario_name, scenario.scenario_name), (description, scenario.description))
        ):
            mark_edited(scenario, "content", editor)
        if scenario_name is not None:
            scenario.scenario_name = scenario_name
        if description is not None:
            scenario.description = description
        if priority is not None:
            scenario.priority = priority
        if approved is not None:
            if not approved:
                clear_approval(scenario)
            elif not scenario.approved:
                approve(scenario, reviewer)
            if approved:
                scenario.rejected = False
            scenario.approved = approved
            if not approved:
                self.repo.delete_test_cases_for_scenario(scenario_id)
        if rejected is not None:
            scenario.rejected = rejected
            if rejected:
                scenario.approved = False
                clear_approval(scenario)
                self.repo.delete_test_cases_for_scenario(scenario_id)

        updated = self.repo.update_scenario(scenario)
        new_status = self._scenario_status(scenario)
        if updated is not None:
            _record_review(
                project_id, ArtifactType.SCENARIO, scenario, old_status, new_status, feedback, user_id,
                changed_fields(before, {"scenario_name": scenario_name, "description": description}),
            )
        if audit and updated is not None and new_status != old_status:
            from backend.services.activity_feed import audit_with_feed, scenario_decision_feed

            action = {"approved": "APPROVE", "rejected": "REJECT"}.get(new_status, "APPROVAL_RESET")
            # The only place an approve or reject gets its activity feed summary.
            audit_with_feed(
                audit, action,
                {"scenario_id": str(scenario_id), "old_status": old_status, "new_status": new_status},
                scenario_decision_feed(action, scenario),
            )
        return updated

    @staticmethod
    def _scenario_status(scenario: Scenario) -> str:
        return "approved" if scenario.approved else "rejected" if scenario.rejected else "pending"

    def delete_scenario(self, scenario_id: UUID) -> bool:
        return self.repo.delete_scenario(scenario_id)

    def duplicate_scenario(self, scenario_id: UUID) -> Scenario | None:
        orig = self.repo.get_scenario(scenario_id)
        if not orig:
            return None
        dup = Scenario(
            id=uuid4(),
            requirement_id=orig.requirement_id,
            scenario_name=f"{orig.scenario_name} (Copy)",
            description=orig.description,
            priority=orig.priority,
            path_type=orig.path_type,
            confidence=orig.confidence,
            generated_at=datetime.now(timezone.utc)
        )
        self.repo.save_scenarios([dup])
        return dup

    def get_test_cases_for_scenario(self, scenario_id: UUID) -> list[TestCase]:
        return self.repo.get_test_cases(scenario_id)

    def get_test_cases_for_project(self, project_id: UUID) -> list[TestCase]:
        return self.repo.get_test_cases_for_project(project_id)

    def get_test_case(self, test_case_id: UUID) -> TestCase | None:
        return self.repo.get_test_case(test_case_id)

    def delete_execution(self, execution_id: UUID, deleted_by: UUID | None = None) -> bool:
        deleted = self.repo.delete_execution(execution_id, deleted_by)
        if deleted:
            expire_run_files([execution_id])
        return deleted

    def delete_failed_executions(self, project_id: UUID, deleted_by: UUID | None = None) -> int:
        failed = [
            ex.id for ex in self.repo.get_execution_results(project_id)
            if getattr(ex.status, "value", ex.status) in {"failed", "error"}
        ]
        count = self.repo.delete_failed_executions(project_id, deleted_by)
        if count:
            expire_run_files(failed)
        return count

    def update_test_case(
        self,
        test_case_id: UUID,
        title: str | None = None,
        preconditions: list[str] | None = None,
        steps: list[str] | None = None,
        expected_result: str | None = None,
        priority: Priority | None = None,
        status: TestCaseStatus | None = None,
        confidence: float | None = None,
        evaluation_status: EvaluationStatus | None = None,
        evaluation_reason: str | None = None,
        *,
        test_data: dict[str, str] | None = None,
        record_video: bool | None = None,
        reviewer: str | None = None,
        editor: str | None = None,
        audit=None,
        project_id: UUID | None = None,
        feedback: str | None = None,
        user_id: UUID | None = None,
    ) -> TestCase | None:
        """A person's edit or review decision. With `project_id` it is kept as
        reviewer feedback, with `feedback` as the reason (spec 0027). `reviewer` names who approves and is
        required when the status changes to approved. Changing what was approved
        sends the case back to review (spec 0015, AC-7 and AC-8)."""
        tc = self.repo.get_test_case(test_case_id)
        if not tc:
            return None
        old_status = EvaluationStatus(tc.evaluation_status)
        before = {
            "title": tc.title, "preconditions": list(tc.preconditions), "steps": list(tc.steps),
            "expected_result": tc.expected_result, "test_data": dict(tc.test_data),
        }
        content_changed = any(
            new is not None and _content_text(new) != _content_text(old)
            for new, old in (
                (preconditions, tc.preconditions), (steps, tc.steps), (expected_result, tc.expected_result),
            )
        ) or (test_data is not None and test_data != tc.test_data)
        # Spec 0017: an AI-written part changed by a person keeps its label, with the editor.
        if any(
            new is not None and _content_text(new) != _content_text(old)
            for new, old in (
                (title, tc.title), (preconditions, tc.preconditions), (steps, tc.steps),
                (expected_result, tc.expected_result),
            )
        ):
            mark_edited(tc, "steps", editor)
        if test_data is not None and test_data != tc.test_data:
            mark_edited(tc, "test_data", editor)
        if test_data is not None:
            tc.test_data = test_data
        if title is not None:
            tc.title = title
        if preconditions is not None:
            tc.preconditions = preconditions
        if steps is not None:
            tc.steps = steps
        if expected_result is not None:
            tc.expected_result = expected_result
        if priority is not None:
            tc.priority = priority
        if status is not None:
            tc.status = status
        if confidence is not None:
            tc.confidence = confidence
        # A run setting, not content: changing it never resets the approval.
        if record_video is not None:
            tc.record_video = record_video
        # The edit form sends the current status back, so only a new one is a decision.
        if evaluation_status is not None and EvaluationStatus(evaluation_status) != old_status:
            if evaluation_status == EvaluationStatus.APPROVED:
                approve(tc, reviewer)
            else:
                clear_approval(tc)
            tc.evaluation_status = EvaluationStatus(evaluation_status)
        elif content_changed:
            reset_approval(tc)
        if evaluation_reason is not None:
            tc.evaluation_reason = evaluation_reason

        updated = self.repo.update_test_case(tc)
        if updated is not None:
            self._audit_test_case_status(audit, tc, old_status)
            _record_review(
                project_id, ArtifactType.TEST_CASE, tc, old_status.value,
                EvaluationStatus(tc.evaluation_status).value, feedback, user_id,
                changed_fields(before, {
                    "title": title, "preconditions": preconditions, "steps": steps,
                    "expected_result": expected_result, "test_data": test_data,
                }),
            )
        return updated

    @staticmethod
    def _audit_test_case_status(audit, tc: TestCase, old_status: EvaluationStatus) -> None:
        new_status = EvaluationStatus(tc.evaluation_status)
        if audit is None or new_status == old_status:
            return
        if new_status == EvaluationStatus.APPROVED:
            action = "APPROVE"
        elif new_status == EvaluationStatus.REJECTED:
            action = "REJECT"
        elif old_status == EvaluationStatus.APPROVED:
            action = "APPROVAL_RESET"
        else:
            return
        from backend.services.activity_feed import audit_with_feed, test_case_decision_feed

        # The only place an approve or reject gets its activity feed summary.
        audit_with_feed(
            audit, action,
            {"test_case_id": str(tc.id), "old_status": old_status.value, "new_status": new_status.value},
            test_case_decision_feed(action, tc),
        )

    def delete_test_case(self, test_case_id: UUID) -> bool:
        deleted = self.repo.delete_test_case(test_case_id)
        if deleted:
            # Spec 0023: a test case's golden score goes with it in both providers.
            from backend.repository.golden_repository import get_golden_repository

            try:
                get_golden_repository().delete_score(test_case_id)
            except Exception:
                logger.exception("Golden score was not removed: test_case_id=%s", test_case_id)
        return deleted

    def update_project(self, project_id: UUID, name: str, description: str, line_of_business: str = "general") -> Project | None:
        proj = self.repo.get_project(project_id)
        if not proj:
            return None
        proj.name = name
        proj.description = description
        proj.line_of_business = line_of_business
        return self.repo.update_project(proj)

    def delete_project(self, project_id: UUID) -> bool:
        deleted = self.repo.delete_project(project_id)
        if deleted:
            from backend.repository.chat_repository import get_chat_repository

            get_chat_repository().delete_threads_for_project(project_id)
            # Spec 0027: reviewer feedback goes with its project.
            get_generation_feedback_service().delete_project(project_id)

            # Spec 0021, AC-15: accessibility reports are kept until their project is deleted.
            from backend.repository.accessibility_repository import get_accessibility_repository

            try:
                get_accessibility_repository().delete_for_project(project_id)
            except Exception:
                logger.exception("Accessibility reports were not removed: project_id=%s", project_id)

            # Spec 0023: golden cases and scores go with the project.
            from backend.repository.golden_repository import get_golden_repository

            try:
                get_golden_repository().delete_for_project(project_id)
            except Exception:
                logger.exception("Golden dataset was not removed: project_id=%s", project_id)

            # Spec 0013: visual reports, baselines, and their image files go with the project.
            try:
                from backend.services.visual_regression_service import VisualRegressionService

                visual = VisualRegressionService()
                visual.repo.delete_for_project(project_id)
                visual.delete_project_files(project_id)
            except Exception:
                logger.exception("Visual regression data was not removed: project_id=%s", project_id)

            # Spec 0026: its files are refused from now on and removed by the hourly check.
            from backend.services.run_file_service import RunFileService

            try:
                RunFileService().expire_project(project_id)
            except Exception:
                logger.exception("Run files were not expired: project_id=%s", project_id)

            # The target application login goes with the project (docs/compliance/retention.md).
            from backend.services.vault_service import VaultService

            try:
                VaultService().delete_credentials(str(project_id))
            except Exception:
                logger.exception("Project credentials were not removed: project_id=%s", project_id)
        return deleted

    def reset_demo_data(self) -> None:
        """Remove the sample projects. Their run files, active baselines
        included, are refused from now on and removed by the hourly check
        (spec 0026, AC-18)."""
        before = {project.id for project in self.repo.list_projects()}
        self.repo.reset_demo_data()
        removed = before - {project.id for project in self.repo.list_projects()}
        from backend.services.run_file_service import RunFileService

        for project_id in removed:
            try:
                RunFileService().expire_project(project_id)
            except Exception:
                logger.exception("Run files were not expired: project_id=%s", project_id)

    def get_documents(self, project_id: UUID) -> list[Document]:
        return self.repo.get_documents(project_id)

    def get_execution_results(self, project_id: UUID) -> list[ExecutionResult]:
        return self.repo.get_execution_results(project_id)

    def save_execution_result(self, project_id: UUID, result: ExecutionResult) -> None:
        self.repo.save_execution_result(project_id, result)

    def get_execution_results_for_batch(self, project_id: UUID, batch_id: UUID) -> list[ExecutionResult]:
        """Spec 0024, AC-16: one batch's runs in this project, newest first like the full list."""
        results = self.repo.get_execution_results_for_batch(project_id, batch_id)
        return sorted(results, key=lambda result: result.executed_at, reverse=True)

    def get_scenario_notes(self, scenario_id: UUID) -> list[str]:
        return self.repo.get_scenario_notes(scenario_id)

    def add_scenario_note(self, scenario_id: UUID, note: str) -> None:
        self.repo.add_scenario_note(scenario_id, note)

    def get_test_case_notes(self, test_case_id: UUID) -> list[str]:
        return self.repo.get_test_case_notes(test_case_id)

    def add_test_case_note(self, test_case_id: UUID, note: str) -> None:
        self.repo.add_test_case_note(test_case_id, note)

    def update_test_case_script(
        self, test_case_id: UUID, script: str, *, editor: str | None = None, audit=None,
        project_id: UUID | None = None, user_id: UUID | None = None,
    ) -> TestCase | None:
        tc = self.repo.get_test_case(test_case_id)
        if not tc:
            print(f"[DEBUG] test case not found in database: {str(test_case_id)}")
            return None
        # Stored scripts hold object repository keys only, never the injected
        # block (spec 0004, AC-8). Every script save goes through here.
        from backend.services.object_repository_script import strip_block
        from backend.services.script_safety import require_safe_to_save

        stripped = strip_block(script)
        require_safe_to_save(stripped)
        old_status = EvaluationStatus(tc.evaluation_status)
        # Spec 0015, AC-8: a script changed by hand needs approval again.
        script_changed = normalized_script(stripped) != normalized_script(tc.playwright_script)
        before_script = tc.playwright_script
        before_report = getattr(tc, "script_quality_report", None)
        if script_changed:
            reset_approval(tc)
            mark_edited(tc, "script", editor)
            # Spec 0027, AC-8b: the old score described another script.
            tc.script_quality_report = None
        tc.playwright_script = stripped
        updated = self.repo.update_test_case(tc)
        if updated is not None:
            self._audit_test_case_status(audit, tc, old_status)
            # Spec 0027: a hand edit of a generated script teaches later scripts.
            if script_changed and before_script and project_id is not None:
                get_generation_feedback_service().record(
                    project_id, ArtifactType.SCRIPT, tc.id, FeedbackDecision.EDITED,
                    changes={"script": _script_change(before_script, stripped)},
                    quality_report=before_report, user_id=user_id,
                )
            if script_changed and stripped.strip():
                self._score_edited_script(tc.id, stripped)
        return updated

    def _score_edited_script(self, test_case_id: UUID, script: str) -> None:
        """Spec 0027, AC-8b: score a script a person edited, after the save, so
        the save never waits for the judge. Score only: a person's script is
        never rewritten. The score is saved only while the stored script is still
        this one; a later edit has its own. Never raises."""
        from backend.services.quality_refinement import ScriptAdapter, get_quality_refinement_service

        refiner = self.quality_refiner or get_quality_refinement_service()
        if not refiner.enabled_for(ScriptAdapter):
            return
        repo = self.repo

        def still_this_script():
            current = repo.get_test_case(test_case_id)
            if current is None or normalized_script(current.playwright_script) != normalized_script(script):
                return None
            return current

        def score() -> None:
            try:
                from backend.agents.playwright_agent import _looks_like_valid_code

                case = still_this_script()
                if case is None:
                    return
                framework = (case.automation_framework or "playwright").lower()
                adapter = ScriptAdapter(
                    case, framework, looks_valid=lambda candidate: _looks_like_valid_code(candidate, framework),
                )
                report = refiner.score([script], adapter).reports[0]
                # Read again: the judge call took a while, and the script may have changed.
                current = still_this_script() if report is not None else None
                if current is not None:
                    current.script_quality_report = report
                    repo.update_test_case(current)
            except Exception:
                logger.warning("Scoring an edited script failed: test_case_id=%s", test_case_id, exc_info=True)

        self.run_in_background(score)

    def get_execution_result(self, project_id: UUID, execution_id: UUID) -> ExecutionResult | None:
        return self.repo.get_execution_result(project_id, execution_id)

    def parse_swagger_spec(self, file_bytes: bytes, filename: str) -> list[dict]:
        import json
        parsed_blocks = []
        try:
            content_str = file_bytes.decode("utf-8", errors="ignore")
            data = None
            if filename.endswith(".json"):
                data = json.loads(content_str)
            elif filename.endswith((".yaml", ".yml")):
                try:
                    import yaml
                    data = yaml.safe_load(content_str)
                except ImportError:
                    pass
            
            if data and isinstance(data, dict) and "paths" in data:
                paths = data.get("paths", {})
                idx = 1
                for path, methods in paths.items():
                    for method, details in methods.items():
                        if method.lower() not in ["get", "post", "put", "delete", "patch", "options", "head"]:
                            continue
                        
                        summary = details.get("summary") or details.get("description") or f"API Endpoint {method.upper()} {path}"
                        description = f"API Endpoint: {method.upper()} {path}\nSummary: {summary}\n"
                        
                        req_body = details.get("requestBody")
                        if req_body:
                            description += f"Request Body: {json.dumps(req_body)}\n"
                        responses = details.get("responses")
                        if responses:
                            description += f"Responses: {json.dumps(responses)}\n"
                            
                        parsed_blocks.append({
                            "requirement_id": f"API-{idx:03d}",
                            "title": f"API: {method.upper()} {path}",
                            "description": description,
                            "priority": "medium",
                            "business_domain": "API Automation",
                            "requirement_title": f"{method.upper()} {path}"
                        })
                        idx += 1
        except Exception as e:
            print(f"[ERROR] Failed to parse Swagger/OpenAPI spec: {e}")
        return parsed_blocks

    def parse_postman_collection(self, file_bytes: bytes, filename: str) -> list[dict]:
        import json
        parsed_blocks = []
        try:
            content_str = file_bytes.decode("utf-8", errors="ignore")
            data = json.loads(content_str)
            
            is_postman = False
            if isinstance(data, dict):
                info = data.get("info", {})
                schema = info.get("schema", "") if isinstance(info, dict) else ""
                if "postman" in schema or "item" in data:
                    is_postman = True
            
            if not is_postman:
                return []
                
            collection_name = data.get("info", {}).get("name", "Postman Collection") if isinstance(data.get("info"), dict) else "Postman Collection"
            
            def extract_requests(items, folder_path=""):
                if not isinstance(items, list):
                    return
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    name = item.get("name", "Request")
                    current_path = f"{folder_path}/{name}" if folder_path else name
                    
                    if "item" in item:
                        extract_requests(item["item"], current_path)
                    elif "request" in item:
                        req = item.get("request")
                        if not isinstance(req, dict):
                            if isinstance(req, str):
                                req = {"url": req, "method": "GET"}
                            else:
                                continue
                        
                        method = req.get("method", "GET")
                        url_info = req.get("url", "")
                        url_str = ""
                        if isinstance(url_info, dict):
                            url_str = url_info.get("raw", "")
                        elif isinstance(url_info, str):
                            url_str = url_info
                            
                        desc = req.get("description") or f"Execute API Request: {method} {url_str}"
                        if isinstance(desc, dict):
                            desc = desc.get("content", "")
                        
                        body_str = ""
                        body_info = req.get("body")
                        if isinstance(body_info, dict):
                            mode = body_info.get("mode")
                            if mode == "raw":
                                body_str = body_info.get("raw", "")
                            elif mode in ["formdata", "urlencoded"]:
                                params = body_info.get(mode, [])
                                if isinstance(params, list):
                                    body_str = json.dumps({p.get("key"): p.get("value") for p in params if isinstance(p, dict)})
                                    
                        headers = req.get("header", [])
                        headers_str = ""
                        if isinstance(headers, list):
                            headers_str = json.dumps({h.get("key"): h.get("value") for h in headers if isinstance(h, dict)})
                            
                        full_description = (
                            f"Postman Ingestion Source\n"
                            f"Collection: {collection_name}\n"
                            f"Path: {current_path}\n"
                            f"Method: {method}\n"
                            f"URL: {url_str}\n"
                            f"Headers: {headers_str}\n"
                            f"Body: {body_str}\n\n"
                            f"Description:\n{desc}"
                        )
                        
                        parsed_blocks.append({
                            "requirement_id": f"PM-{len(parsed_blocks) + 1:03d}",
                            "title": f"API Request: {name}",
                            "description": full_description,
                            "priority": "medium",
                            "business_domain": "API Ingestion",
                            "requirement_title": f"{method} {name}"
                        })
            
            extract_requests(data.get("item", []))
        except Exception as e:
            print(f"[ERROR] Failed to parse Postman collection: {e}")
        return parsed_blocks

    def parse_requirements_from_file(self, filename: str, file_bytes: bytes) -> list[dict]:
        import re
        import io
        import zipfile
        from pathlib import Path
        import xml.etree.ElementTree as ET

        ext = Path(filename).suffix.lower()
        parsed_blocks = []

        if ext in [".json", ".yaml", ".yml"]:
            # First try Postman collection format
            parsed_blocks = self.parse_postman_collection(file_bytes, filename)
            if not parsed_blocks:
                # Fallback to Swagger/OpenAPI spec
                parsed_blocks = self.parse_swagger_spec(file_bytes, filename)
            if not parsed_blocks:
                text = file_bytes.decode("utf-8", errors="ignore")
                parsed_blocks = self._parse_requirements_from_text(text, filename)
        elif ext in [".xlsx", ".xls"]:
            import pandas as pd

            df = pd.read_excel(io.BytesIO(file_bytes))
            cols = {col.lower().replace(" ", "").replace("_", ""): col for col in df.columns}
            
            id_col = cols.get("requirementid") or cols.get("id")
            desc_col = cols.get("requirement") or cols.get("description") or cols.get("title")
            priority_col = cols.get("priority")
            module_col = cols.get("module") or cols.get("businessdomain") or cols.get("domain")

            if not desc_col:
                desc_col = df.columns[0]

            for idx, row in df.iterrows():
                req_id_val = str(row[id_col]) if (id_col and id_col in df.columns) else f"REQ-{idx+1:03d}"
                desc_val = str(row[desc_col]) if (desc_col and desc_col in df.columns) else ""
                priority_val = str(row[priority_col]).lower() if (priority_col and priority_col in df.columns) else "medium"
                module_val = str(row[module_col]) if (module_col and module_col in df.columns) else "general"

                if not desc_val.strip() or pd.isna(row[desc_col]):
                    continue

                if priority_val not in ["low", "medium", "high"]:
                    priority_val = "medium"

                parsed_blocks.append({
                    "requirement_id": req_id_val,
                    "title": f"{req_id_val}: {desc_val[:50]}...",
                    "description": desc_val,
                    "priority": priority_val,
                    "business_domain": module_val,
                    "requirement_title": desc_val[:50]
                })

        elif ext == ".pdf":
            import PyPDF2

            doc = PyPDF2.PdfReader(io.BytesIO(file_bytes))
            text = "\n".join(page.extract_text() or "" for page in doc.pages)
            parsed_blocks = self._parse_requirements_from_text(text, filename)

        elif ext in [".docx", ".doc"]:
            try:
                with zipfile.ZipFile(io.BytesIO(file_bytes)) as docx_zip:
                    xml_content = docx_zip.read('word/document.xml')
                    root = ET.fromstring(xml_content)
                    
                    namespaces = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
                    paragraphs = []
                    for para in root.findall('.//w:p', namespaces):
                        text_elems = para.findall('.//w:t', namespaces)
                        text = "".join([t.text for t in text_elems if t.text])
                        if text.strip():
                            paragraphs.append(text)
                    full_text = "\n\n".join(paragraphs)
            except Exception:
                full_text = "Failed to parse Word document XML structure."
            parsed_blocks = self._parse_requirements_from_text(full_text, filename)

        else:
            text = file_bytes.decode("utf-8", errors="ignore")
            parsed_blocks = self._parse_requirements_from_text(text, filename)

        return parsed_blocks

    def _parse_requirements_from_text(self, text: str, filename: str) -> list[dict]:
        import re
        pattern = r'(REQ-\d+|Requirement\s+\d+|[A-Z]+-\d+):'
        parts = re.split(pattern, text)
        
        parsed = []
        if len(parts) > 1:
            i = 1
            while i < len(parts):
                req_id = parts[i].strip()
                content = parts[i+1].strip() if i+1 < len(parts) else ""
                description = content
                
                # Guess priority
                priority = "medium"
                if any(k in description.lower() for k in ["high", "critical", "urgent", "must"]):
                    priority = "high"
                elif any(k in description.lower() for k in ["low", "minor", "nice to have"]):
                    priority = "low"
                    
                # Guess line of business / domain
                business_domain = "general"
                for k in ["banking", "finance", "auth", "login", "profile", "billing", "payment", "checkout", "search", "upload", "insurance", "retail", "healthcare"]:
                    if k in description.lower():
                        business_domain = k.capitalize()
                        break
                        
                # Try to extract a clean requirement title from description
                req_title = "Requirement Block"
                title_match = re.search(r'Title\s*\n\s*([^\n]+)', description, re.IGNORECASE)
                if title_match:
                    req_title = title_match.group(1).strip()
                else:
                    first_line = description.split('\n')[0].strip()
                    if first_line:
                        req_title = first_line[:50].strip()
                        
                title = f"{req_id}: {req_title}"
                parsed.append({
                    "requirement_id": req_id,
                    "title": title,
                    "description": description,
                    "priority": priority,
                    "business_domain": business_domain,
                    "requirement_title": req_title
                })
                i += 2
        else:
            # Split by double newline (paragraph blocks)
            blocks = [b.strip() for b in text.split("\n\n") if b.strip()]
            for idx, block in enumerate(blocks):
                if len(block) < 25:
                    continue
                    
                req_id = f"REQ-{idx+1:03d}"
                priority = "medium"
                if any(k in block.lower() for k in ["high", "critical", "urgent"]):
                    priority = "high"
                elif any(k in block.lower() for k in ["low", "minor"]):
                    priority = "low"
                    
                business_domain = "general"
                for k in ["banking", "finance", "auth", "login", "profile", "billing", "payment", "checkout", "search", "upload", "insurance", "retail", "healthcare"]:
                    if k in block.lower():
                        business_domain = k.capitalize()
                        break
                        
                req_title = block[:50].strip() + "..."
                title = f"{req_id}: {req_title}"
                parsed.append({
                    "requirement_id": req_id,
                    "title": title,
                    "description": block,
                    "priority": priority,
                    "business_domain": business_domain,
                    "requirement_title": req_title
                })
                
        if not parsed:
            parsed.append({
                "requirement_id": "REQ-001",
                "title": filename,
                "description": text or "Empty file content",
                "priority": "medium",
                "business_domain": "general",
                "requirement_title": filename
            })
            
        return parsed
