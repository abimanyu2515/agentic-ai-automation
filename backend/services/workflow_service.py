import logging
import re
import threading
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from backend.agents.scenario_agent import ScenarioAgent
from backend.agents.test_data_agent import TestDataAgent
from backend.agents.evaluation_agent import EvaluationAgent
from backend.services.script_language import resolve_selenium_language
from backend.models.state import WorkflowState
from backend.models.scenario import Scenario
from backend.models.test_case import EvaluationStatus, ScriptValidationStatus, TestCase
from backend.models.common import Priority
from backend.agents.playwright_agent import PlaywrightAgent
from backend.agents.execution_agent import ExecutionAgent
from backend.models.execution_result import ExecutionResult
from backend.models.requirement import Requirement
from backend.agents.execution_analysis_agent import ExecutionAnalysisAgent
from backend.agents.bug_reporting_agent import BugReportingAgent
from backend.agents.self_healing_agent import SelfHealingAgent
from backend.agents.accessibility_agent import AccessibilityAgent
from backend.repository.project_repository import get_project_repository
from backend.services.ai_provenance import collect_provenance, stamp
from backend.services.knowledge_indexer import queue_defect_keys, queue_knowledge_source
from backend.services.approval_service import (
    clear_approval, is_approved, keep_current_approval, require_approved, reset_approval,
)
from backend.services.agent_activity import activity_sink, record_activity, script_size
from backend.services.llm_context import llm_operation
from backend.services.script_safety import (
    ScriptSafetyUnavailable,
    UnsafeScriptError,
    require_safe_to_save,
    safety_issues,
)
from backend.services.script_trial_service import GenerationStart, ScriptTrialService, save_generated, set_result
from backend.services.playwright_script_validation import (
    validate_playwright_script,
    validate_step_order,
)

logger = logging.getLogger(__name__)

NOT_APPROVED_FOR_SCRIPT = "Playwright script generation rejected: Test case is not approved"

# A locator call whose argument is a comment or TODO note instead of a selector.
_PLACEHOLDER_LOCATOR = re.compile(
    r"""\.(?:locator|getByText|getByLabel|getByPlaceholder|getByTestId|getByRole)\(\s*"""
    r"""(['"`])\s*(?://\s|TODO\b)[^'"`]*\1"""
)
# page.locator('getByLabel') - a locator method name passed as a CSS selector.
_METHOD_AS_SELECTOR = re.compile(
    r"""\.locator\(\s*(['"`])\s*(?:page\.)?(?:getBy\w+|locator)\b"""
)
# Selector-string actions bypass the runner's Locator screenshot hooks.
_PAGE_SELECTOR_ACTION = re.compile(
    r"""\bpage\.(?:click|fill|type|check|uncheck|selectOption|press)\(\s*['"`]"""
)
_FORCED_FAILURE = re.compile(
    r"""expect\(\s*false\s*\)|\btest\.(?:skip|fixme|fail)\("""
)


_test_data_generation_locks: dict[UUID, threading.Lock] = {}
_test_case_generation_locks: dict[tuple[UUID, UUID], threading.Lock] = {}
_test_data_generation_locks_guard = threading.Lock()


def _test_data_generation_lock(project_id: UUID) -> threading.Lock:
    with _test_data_generation_locks_guard:
        lock = _test_data_generation_locks.get(project_id)
        if lock is None:
            lock = threading.Lock()
            _test_data_generation_locks[project_id] = lock
        return lock


def _test_case_generation_lock(
    project_id: UUID,
    test_case_id: UUID,
) -> threading.Lock:
    key = (project_id, test_case_id)
    with _test_data_generation_locks_guard:
        lock = _test_case_generation_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _test_case_generation_locks[key] = lock
        return lock



class WorkflowService:
    def __init__(
        self, inspector=None, script_generator=None, template_recorder=None, trial_service=None, site_content=None,
        quality_refiner=None, script_refine_llm=None,
    ):
        # Read only page inspector for grounded script generation; injectable for tests.
        self.inspector = inspector
        # Live-browser script generator coroutine; injectable so tests skip the browser and LLM.
        self.script_generator = script_generator
        # Live-browser data-driven template coroutine; injectable for the same reason.
        self.template_recorder = template_recorder
        # Runs each new script once before it is saved (spec 0025); injectable for the same reason.
        self.trial_service = trial_service
        # Reads the project's pages for test data and recording (spec 0025); injectable for the same reason.
        self.site_content = site_content
        # Scores and refines recorded scripts (spec 0028); injectable so tests skip the LLM.
        self.quality_refiner = quality_refiner
        self.script_refine_llm = script_refine_llm

    @property
    def repo(self):
        return get_project_repository()

    def _site_content(self, project, test_cases: list[TestCase], limit: int) -> tuple[str, list[dict]]:
        """The site content prompt block and the site's fields, or ("", []) without content.

        Never fails generation: a reader problem means generation goes on without it (AC-14).
        """
        from backend.services import site_content_service

        service = self.site_content or site_content_service.get_site_content_service()
        try:
            # The stored project, so a TinyFetch switch turned off meanwhile counts (AC-12).
            content = service.read(self.repo.get_project(project.id) or project, test_cases)
        except Exception as exc:
            logger.warning("Site content read failed: project_id=%s error=%s", project.id, type(exc).__name__)
            record_activity(
                site_content_service.ACTIVITY_AGENT,
                "Site content: could not be read. Generation goes on without it",
            )
            return "", []
        if content is None:
            return "", []
        return content.prompt_block(limit), [field.model_dump() for field in content.fields()]

    @llm_operation("ingest_requirement")
    def ingest_requirement(self, project_id: UUID, requirement: Requirement) -> Requirement:
        """Orchestrate requirement ingestion, LLM enrichment, and optional feature mapping via LangGraph."""
        from backend.graph.workflow import build_graph
        from backend.models.operation import WorkflowOperation

        local_graph = build_graph()
        state = WorkflowState(project_id=project_id, requirement=requirement)
        state.add_log("Starting requirement ingestion via LangGraph")

        config = {"configurable": {"operation": WorkflowOperation.INGEST}}
        raw_result = local_graph.invoke(state, config)
        final_state = WorkflowState(**raw_result)

        return final_state.requirement

    @llm_operation("generate_scenarios")
    def generate_scenarios(
        self,
        project_id: UUID,
        requirement_id: UUID,
        count: int | None = None,
        mode: str = "append",
        ignore_ids: frozenset[UUID] = frozenset(),
    ) -> list[Scenario]:
        """Write the scenarios the requirement needs. `count` is only a maximum.

        `append` fills the gaps the existing scenarios leave, and may add none.
        `ignore_ids` are existing scenarios the caller is about to delete, so they count as gone.
        """
        project = self.repo.get_project(project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")

        requirements = self.repo.get_requirements(project_id)
        requirement = next((r for r in requirements if r.id == requirement_id), None)
        if not requirement:
            raise ValueError(f"Requirement {requirement_id} not found in project {project_id}")

        # New LangGraph-based Orchestration:
        from backend.graph.workflow import build_graph
        from backend.models.operation import WorkflowOperation
        
        existing = [] if mode == "replace" else [
            s for s in self.repo.get_scenarios(requirement_id) if s.id not in ignore_ids
        ]
        scenario_agent = ScenarioAgent(scenario_count=count, existing_scenarios=existing)
        local_graph = build_graph(scenario_agent=scenario_agent)
        
        state = WorkflowState(project_id=project_id, requirement=requirement)
        state.add_log("Starting scenario generation from service via LangGraph")
        
        config = {"configurable": {"operation": WorkflowOperation.GENERATE_SCENARIOS}}
        raw_result = local_graph.invoke(state, config)
        final_state = WorkflowState(**raw_result)
        
        # Persist scenarios
        if mode == "replace":
            self.repo.clear_scenarios_for_requirement(requirement_id)
        self.repo.save_scenarios(final_state.generated_scenarios)
        return final_state.generated_scenarios

    @llm_operation("generate_backlog")
    def generate_backlog(self, project_id: UUID, requirement_id: UUID) -> list[Scenario]:
        """Orchestrate backlog generation from scenarios via LangGraph."""
        project = self.repo.get_project(project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")

        requirements = self.repo.get_requirements(project_id)
        requirement = next((r for r in requirements if r.id == requirement_id), None)
        if not requirement:
            raise ValueError(f"Requirement {requirement_id} not found in project {project_id}")

        scenarios = self.repo.get_scenarios(requirement_id)
        if not scenarios:
            raise ValueError("No scenarios found. Cannot generate backlog items.")

        from backend.graph.workflow import build_graph
        from backend.models.operation import WorkflowOperation

        local_graph = build_graph()
        state = WorkflowState(project_id=project_id, requirement=requirement, generated_scenarios=scenarios)
        state.add_log("Starting backlog creation via LangGraph")

        config = {"configurable": {"operation": WorkflowOperation.BACKLOG}}
        raw_result = local_graph.invoke(state, config)
        final_state = WorkflowState(**raw_result)

        return final_state.generated_scenarios

    @llm_operation("generate_test_cases")
    def generate_test_cases(self, project_id: UUID, requirement_id: UUID) -> list[TestCase]:
        project = self.repo.get_project(project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")

        requirements = self.repo.get_requirements(project_id)
        requirement = next((r for r in requirements if r.id == requirement_id), None)
        if not requirement:
            raise ValueError(f"Requirement {requirement_id} not found in project {project_id}")

        scenarios = self.repo.get_scenarios(requirement_id)
        # Business rule check: only approved scenarios can proceed to test case generation
        approved_scenarios = [s for s in scenarios if s.approved]
        if not approved_scenarios:
            raise ValueError("Cannot generate test cases: no approved scenarios exist for this requirement")

        # Approved test cases are final: their scenarios are never sent to the LLM again.
        open_scenarios = [s for s in approved_scenarios if not self._has_kept_test_case(s.id)]
        if not open_scenarios:
            raise ValueError(
                "Nothing to generate: every approved scenario already has an approved test case, "
                "or one with a script that waits for review. "
                "Reject or delete a test case to generate it again."
            )

        # New LangGraph-based Orchestration:
        from backend.graph.workflow import build_graph
        from backend.models.operation import WorkflowOperation
        from backend.agents.test_case_agent import TestCaseAgent
        
        local_graph = build_graph(test_case_agent=TestCaseAgent(max_workers=5))
        state = WorkflowState(project_id=project_id, requirement=requirement, generated_scenarios=open_scenarios)
        state.add_log("Starting test case generation and evaluation steps from service via LangGraph")
        
        config = {"configurable": {"operation": WorkflowOperation.GENERATE_TESTCASES}}
        raw_result = local_graph.invoke(state, config)
        final_state = WorkflowState(**raw_result)

        # Replace existing cases only after generation succeeds, so failures preserve them.
        replaced = []
        replaced_scenario_ids = set()
        for scenario in open_scenarios:
            # Generation can take minutes, so a case may have been approved meanwhile. Keep it.
            if self._has_kept_test_case(scenario.id):
                continue
            replaced_scenario_ids.add(scenario.id)
            replaced += self.repo.get_test_cases(scenario.id)
            self.repo.delete_test_cases_for_scenario(scenario.id)
        new_cases = [c for c in final_state.generated_test_cases if c.scenario_id in replaced_scenario_ids]
        self.repo.save_test_cases(new_cases)
        # Knowledge (spec 0006, AC-15): replaced cases leave the index, approved new ones join it.
        for case in replaced:
            queue_knowledge_source(project_id, "test_case", case.id, remove=True)
        # Their bug keys, read before the delete, are checked for a remaining link (AC-14a).
        queue_defect_keys(project_id, [case.jira_issue_key for case in replaced])
        self._queue_test_cases(project_id, new_cases)
        return new_cases

    def _has_kept_test_case(self, scenario_id: UUID) -> bool:
        """True when generating again would lose approved work. A case sent back to
        review by a hand edit keeps its script, so it counts too (spec 0015, AC-9)."""
        return any(
            case.is_frozen
            or is_approved(case)
            or (case.evaluation_status == EvaluationStatus.NEEDS_REVIEW and bool(case.playwright_script))
            for case in self.repo.get_test_cases(scenario_id)
        )

    @staticmethod
    def _queue_test_cases(project_id: UUID, test_cases) -> None:
        """The indexer keeps only the approved ones (spec 0006, AC-14)."""
        for case in test_cases or []:
            queue_knowledge_source(project_id, "test_case", case.id)

    @llm_operation("generate_test_data")
    def generate_test_data_test_cases(
        self,
        project_id: UUID,
        requirement_id: UUID,
        generate_scripts: bool = True,
    ) -> tuple[dict, list[TestCase]]:
        with _test_data_generation_lock(project_id):
            return self._generate_test_data_test_cases(
                project_id,
                requirement_id,
                generate_scripts,
            )

    @llm_operation("generate_test_data")
    def generate_test_data_for_test_case(
        self,
        project_id: UUID,
        requirement_id: UUID,
        test_case_id: UUID,
    ) -> tuple[dict, TestCase]:
        with _test_case_generation_lock(project_id, test_case_id):
            with _test_data_generation_lock(project_id):
                return self._generate_test_data_for_test_case(
                    project_id,
                    requirement_id,
                    test_case_id,
                )

    def _generate_test_data_for_test_case(
        self,
        project_id: UUID,
        requirement_id: UUID,
        test_case_id: UUID,
    ) -> tuple[dict, TestCase]:
        repo = self.repo
        project = repo.get_project(project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")
        if (project.framework or "").lower() != "playwright":
            raise ValueError(
                "Per-test-case test-data execution currently requires the Playwright framework"
            )

        requirement = next(
            (item for item in repo.get_requirements(project_id) if item.id == requirement_id),
            None,
        )
        if not requirement:
            raise ValueError(f"Requirement {requirement_id} not found in project {project_id}")

        test_case = repo.get_test_case(test_case_id)
        if not test_case:
            raise ValueError(f"Test case {test_case_id} not found")
        if (test_case.automation_framework or "").lower() != "playwright":
            raise ValueError(
                "Per-test-case test-data execution requires a Playwright test case"
            )
        scenario = repo.get_scenario(test_case.scenario_id)
        if not scenario or scenario.requirement_id != requirement_id:
            raise ValueError(
                f"Test case {test_case_id} does not belong to requirement {requirement_id}"
            )

        reserved_test_data = []
        for related_scenario in repo.get_scenarios_for_project(project_id):
            for related_case in repo.get_test_cases(related_scenario.id):
                if related_case.id == test_case.id:
                    continue
                if related_case.test_data:
                    reserved_test_data.append(related_case.test_data)
                else:
                    legacy_test_data = TestDataAgent._scenario_test_data(
                        related_scenario
                    )
                    if legacy_test_data:
                        reserved_test_data.append({
                            key: value
                            for key, value in legacy_test_data.items()
                            if key not in {
                                "test_data_id",
                                "targeted_validation_rule",
                                "expected_result",
                                "test_type",
                                "expected_outcome",
                            }
                        })
                reserved_test_data.extend(related_case.test_data_sets)

        from backend.services.site_content_service import TEST_DATA_CHARS

        site_block, site_fields = self._site_content(project, [test_case], TEST_DATA_CHARS)
        state = WorkflowState(
            project_id=project_id,
            requirement=requirement,
            generated_scenarios=[scenario],
            generated_test_cases=[test_case],
            human_approved_test_case_ids=[test_case.id],
            testing_context={
                "reserved_test_data": reserved_test_data,
                "application_context": {
                    "name": getattr(project, "name", None),
                    "target_url": getattr(project, "target_url", None),
                },
                "site_content": site_block,
                "site_fields": site_fields,
            },
        )
        previous_test_data_sets = [
            dict(dataset) for dataset in test_case.test_data_sets
        ]
        previous_playwright_script = test_case.playwright_script
        state = TestDataAgent().run(state)
        if len(state.generated_test_data) != 20:
            raise ValueError(
                "TestDataAgent must generate exactly 20 datasets for the selected test case"
            )
        fingerprints = {
            tuple(sorted(dataset.items()))
            for dataset in test_case.test_data_sets
        }
        if len(test_case.test_data_sets) != 20 or len(fingerprints) != 20:
            raise ValueError(
                "TestDataAgent must return 20 distinct datasets for the selected test case"
            )
        test_case.test_data = test_case.test_data_sets[0]
        datasets_unchanged = (
            previous_test_data_sets == test_case.test_data_sets
        )
        # Data-driven scripts loop over their datasets, so match on the dataset ids.
        script_matches_datasets = (
            bool(previous_playwright_script)
            and all(
                f"TD-{test_case.id.hex[:8].upper()}-{index:02d}"
                in previous_playwright_script
                for index in range(1, 21)
            )
        )
        test_case.playwright_script = (
            previous_playwright_script
            if datasets_unchanged and script_matches_datasets
            else None
        )
        if test_case.playwright_script is None:
            stamp(test_case, "script", None)
        keep_current_approval(repo, test_case)
        repo.save_test_cases([test_case])

        return state.test_data_report or {}, test_case

    @llm_operation("generate_test_data_script")
    def generate_test_data_script_for_test_case(
        self,
        project_id: UUID,
        requirement_id: UUID,
        test_case_id: UUID,
    ) -> TestCase:
        with _test_case_generation_lock(project_id, test_case_id):
            repo = self.repo
            project = repo.get_project(project_id)
            if not project:
                raise ValueError(f"Project {project_id} not found")
            if (project.framework or "").lower() != "playwright":
                raise ValueError(
                    "Per-test-case script generation currently requires the Playwright framework"
                )

            requirement = next(
                (item for item in repo.get_requirements(project_id) if item.id == requirement_id),
                None,
            )
            if not requirement:
                raise ValueError(
                    f"Requirement {requirement_id} not found in project {project_id}"
                )
            test_case = repo.get_test_case(test_case_id)
            if not test_case:
                raise ValueError(f"Test case {test_case_id} not found")
            scenario = repo.get_scenario(test_case.scenario_id)
            if not scenario or scenario.requirement_id != requirement_id:
                raise ValueError(
                    f"Test case {test_case_id} does not belong to requirement {requirement_id}"
                )
            # Spec 0015, AC-5: generation opens the target site, so it needs an approval.
            if not is_approved(test_case):
                raise ValueError(NOT_APPROVED_FOR_SCRIPT)
            fingerprints = {
                tuple(sorted(dataset.items()))
                for dataset in test_case.test_data_sets
            }
            if len(test_case.test_data_sets) != 20 or len(fingerprints) != 20:
                raise ValueError(
                    "Generate 20 unique datasets for this test case before creating its script"
                )

            started = GenerationStart.of(test_case)
            dom_context = self._read_only_page_evidence(project, test_case)
            template_recorder = self._live_template_recorder(project, test_case)
            previous_script = test_case.playwright_script
            repair_feedback = None
            for attempt in (1, 2):
                state = WorkflowState(
                    project_id=project_id,
                    requirement=requirement,
                    generated_scenarios=[scenario],
                    generated_test_cases=[test_case],
                    human_approved_test_case_ids=[test_case.id],
                    dom_context=dom_context,
                    repair_feedback=repair_feedback,
                )
                PlaywrightAgent(
                    repo=repo,
                    max_workers=1,
                    test_data_template=True,
                    template_recorder=template_recorder,
                ).run(state)
                if not test_case.playwright_script:
                    raise ValueError(
                        f"PlaywrightAgent did not generate a script for '{test_case.title}'"
                    )
                issues = self._script_issues(test_case.playwright_script, dom_context)
                unknown_keys = self._object_repository().unknown_keys(project_id, test_case.playwright_script)
                if unknown_keys:
                    issues.append(
                        "The script references object repository keys that do not exist: "
                        + ", ".join(unknown_keys)
                        + "; use only keys listed in the OBJECT REPOSITORY section, as plain quoted strings"
                    )
                record_activity(
                    "Script Validator",
                    f'"{test_case.title}": static checks, attempt {attempt}/2: '
                    + (f"{len(issues)} issue(s)" if issues else "no issues")
                    + (" · sending them back for one repair" if issues and attempt == 1 else "")
                    + (" · saved for review" if issues and attempt == 2 else ""),
                )
                if not issues or attempt == 2:
                    break
                logger.info(
                    "Repairing generated script: test_case_id=%s issue_count=%s",
                    test_case.id,
                    len(issues),
                )
                repair_feedback = (
                    "The first script did not pass these checks: "
                    + "; ".join(issues[:8])
                    + ". Keep locators from the live page evidence on the pages it lists."
                )
            try:
                require_safe_to_save(test_case.playwright_script)
            except UnsafeScriptError:
                test_case.playwright_script = previous_script
                raise
            return self._try_and_save(project_id, project, requirement, test_case, started)

    def _object_repository(self):
        from backend.services.object_repository_service import ObjectRepositoryService

        return ObjectRepositoryService(project_repo=self.repo)

    def _flag_unknown_keys(self, project_id: UUID, test_case: TestCase) -> None:
        """Set the validation diagnostic when the script uses keys the repository lacks (AC-7)."""
        unknown = self._object_repository().unknown_keys(project_id, test_case.playwright_script)
        if unknown:
            test_case.script_validation_status = ScriptValidationStatus.UNVERIFIED
            test_case.script_validation_diagnostic = (
                "Unknown object repository keys: " + ", ".join(unknown)
            )[:500]

    def _try_and_save(
        self, project_id: UUID, project, requirement, test_case: TestCase, started: GenerationStart,
        *, score_recorded: bool = False,
    ) -> TestCase:
        """Run a new script once, then save it with the result (spec 0025, AC-9 to AC-11, AC-20).

        `score_recorded` judges a recorded script after its trial (spec 0028,
        AC-8a), so a script the trial repaired is the one scored and refined.
        """
        trial = self.trial_service or ScriptTrialService(self.repo)
        trial.check(project, requirement, test_case, started)
        if score_recorded:
            self._refine_recorded_script(project_id, project, test_case, trial, started)
        return self._save_new_script(project_id, test_case, started)

    def _refine_recorded_script(
        self, project_id: UUID, project, test_case: TestCase, trial: ScriptTrialService, started: GenerationStart,
    ) -> None:
        """Spec 0028, AC-8a: a recorded script that passed its trial is refined,
        and a rewrite replaces it only when it scores higher and passes a trial
        run of its own, so the saved script is still verified on the live page.
        A script that did not pass (or was not tried) has nothing to verify a
        rewrite against, so it is only scored. A new report always replaces the
        old one, which described another script; with the check off, the old one
        is cleared."""
        from backend.agents.playwright_agent import _looks_like_valid_code
        from backend.models.quality import ArtifactType
        from backend.services.generation_feedback_service import get_generation_feedback_service
        from backend.services.llm import LLMService
        from backend.services.quality_refinement import (
            RefinementContext,
            ScriptAdapter,
            get_quality_refinement_service,
        )

        refiner = self.quality_refiner or get_quality_refinement_service()
        framework = (test_case.automation_framework or "playwright").lower()
        recorded = test_case.playwright_script or ""
        verified = test_case.script_validation_status == ScriptValidationStatus.VALIDATED
        adapter = ScriptAdapter(
            test_case, framework,
            looks_valid=lambda candidate: _looks_like_valid_code(candidate, framework),
            verify=lambda candidate: trial.passes(project, test_case, candidate, started),
        )
        if verified:
            refine_llm = self.script_refine_llm or LLMService(role="generation", agent="script_generator_agent")
            lessons = get_generation_feedback_service().lessons(project_id, ArtifactType.SCRIPT)
            outcome = refiner.optimize([recorded], adapter, refine_llm, RefinementContext(lessons=lessons))
        else:
            outcome = refiner.score([recorded], adapter)
        report = outcome.reports[0]
        test_case.script_quality_report = report
        if report is None:
            return
        if outcome.items[0] != recorded:
            test_case.playwright_script = outcome.items[0]
            stamp(test_case, "script", outcome.provenance[0])
        below = "" if report.final_score >= report.target_score else f" · below target {report.target_score:.0f}"
        if report.best_iteration:
            how = f"refined and passed its trial run · scored {report.initial_score:.0f} → {report.final_score:.0f}"
        elif verified:
            how = f"scored {report.final_score:.0f} of 100 · no rewrite scored higher and passed a trial run, so the recorded script is kept"
        else:
            how = (
                f"scored {report.final_score:.0f} of 100 · score only, because the recorded script did not pass "
                "a trial run to check a rewrite against"
            )
        record_activity("Script Quality Judge", f'"{test_case.title}": recorded script {how}{below}', True)

    def _save_new_script(self, project_id: UUID, test_case: TestCase, started: GenerationStart) -> TestCase:
        if test_case.script_validation_status == ScriptValidationStatus.UNVERIFIED:
            self._flag_unknown_keys(project_id, test_case)
        saved = save_generated(self.repo, test_case, started)
        if saved is test_case:
            self._report_saved_script(test_case)
        return saved

    @staticmethod
    def _report_saved_script(test_case: TestCase) -> None:
        outcome = {
            ScriptValidationStatus.VALIDATED: "passed its trial run",
            ScriptValidationStatus.FAILED: "failed its trial run",
        }.get(test_case.script_validation_status, "not validated by a full run yet")
        record_activity(
            "Script Validator",
            f'"{test_case.title}": script saved ({script_size(test_case.playwright_script or "")}) · '
            f"{outcome}"
            + (" · uses unknown object repository keys" if (test_case.script_validation_diagnostic or "").startswith("Unknown object repository keys") else ""),
        )

    def _ingest_object_evidence(self, project_id: UUID, evidence: dict | None) -> None:
        """Feed reconnaissance candidates to the object repository, keeping the prompt evidence unchanged."""
        from backend.agents.application_reconnaissance_agent import ApplicationReconnaissanceAgent

        recon_pages = ApplicationReconnaissanceAgent.pop_object_evidence(evidence)
        if not recon_pages:
            return
        try:
            self._object_repository().ingest_evidence(project_id, recon_pages)
        except SQLAlchemyError:
            raise
        except Exception as exc:
            logger.warning(
                "Object repository ingest failed: project_id=%s error=%s",
                project_id,
                type(exc).__name__,
            )

    def _object_key_resolver(self, project_id: UUID, secrets: list | None = None):
        """Matches live elements to object repository keys while a script is recorded.

        With harvesting on, the resolver also snapshots each new page where it
        misses and ingests it like a run harvest (adds and updates only), so
        the first generation writes keys even on an empty repository. secrets
        are redacted on top of the vault credentials (test data values).

        Returns None when the repository can't be read, or when it is empty and
        harvesting is off, so the generator keeps raw selectors. The repository
        is loaded here, outside the generator's event loop.
        """
        from backend.services.object_repository_matcher import ObjectKeyResolver
        from backend.services.object_repository_service import _settings

        try:
            repository = self._object_repository().load(project_id)
            settings = _settings()
        except SQLAlchemyError:
            raise
        except Exception as exc:
            logger.warning(
                "Object repository load for script generation failed: project_id=%s error=%s",
                project_id,
                type(exc).__name__,
            )
            return None
        if not settings.harvest_enabled:
            if not any(page.active_elements() for page in repository.active_pages()):
                return None
            return ObjectKeyResolver(repository)
        return ObjectKeyResolver(
            repository,
            harvest=self._generation_harvest(project_id, secrets or []),
            harvest_budget_seconds=settings.harvest_page_budget_ms / 1000,
            max_pages=settings.harvest_max_pages,
        )

    def _generation_harvest(self, project_id: UUID, secrets: list):
        """Ingest one page the script generator visited; returns the reloaded repository."""
        from backend.services.object_repository_harvest import clean_elements

        redact: list = list(secrets)
        try:
            from backend.services.vault_service import VaultService

            redact.extend(VaultService().get_credentials(str(project_id)))
        except Exception:
            logger.warning("Generation harvest redaction could not load vault credentials: project_id=%s", project_id)

        def harvest(path: str, elements: list):
            service = self._object_repository()
            counts = service.ingest_recon(project_id, path, clean_elements(elements, redact), mark_missing=False)
            logger.info(
                "Object repository harvest during generation: project_id=%s path=%s added=%s updated=%s",
                project_id,
                path,
                counts["added"],
                counts["updated"],
            )
            return service.load(project_id)

        return harvest

    def _live_template_recorder(self, project, test_case: TestCase | None = None):
        """Records data-driven templates by running one dataset on the target app.

        Recording submits real forms, so only projects marked as a safe test
        environment get a recorder. Returns None otherwise, and PlaywrightAgent
        then writes templates from read only page evidence.
        """
        if not (getattr(project, "is_safe_test_environment", False) and project.target_url):
            return None
        import asyncio

        from backend.services.vault_service import VaultService

        recorder = self.template_recorder
        if recorder is None:
            from backend.agents.script_generator_agent import generate_data_driven_template

            recorder = generate_data_driven_template
        from backend.services.site_content_service import RECORDING_CHARS

        # Login steps need the project's credentials; the recorder keeps them out of prompts.
        username, password = VaultService().get_credentials(str(project.id))
        site_block, _ = self._site_content(project, [test_case] if test_case else [], RECORDING_CHARS)

        def record(**kwargs) -> str:
            # One resolver per recording, so it redacts that dataset's values.
            sample_data = kwargs.get("sample_data") or {}
            resolver = self._object_key_resolver(project.id, secrets=list(sample_data.values()))
            extra = {"object_resolver": resolver} if resolver is not None else {}
            if site_block:
                extra["site_content"] = site_block
            return asyncio.run(recorder(username=username, password=password, **extra, **kwargs))

        return record

    def _read_only_page_evidence(self, project, test_case: TestCase) -> dict | None:
        """Inspect the project's target app without submitting anything.

        Only projects marked as a safe test environment are inspected. When
        inspection is not allowed or fails, scripts are generated without
        evidence, as before.
        """
        if not getattr(project, "is_safe_test_environment", False):
            record_activity(
                "Application Inspector",
                "Skipped live inspection: the project is not marked as a safe test environment",
            )
            return None
        inspector = self.inspector
        if inspector is None:
            from backend.agents.application_reconnaissance_agent import (
                ApplicationReconnaissanceAgent,
            )
            inspector = ApplicationReconnaissanceAgent(repo=self.repo)
        try:
            evidence = inspector.inspect_project(
                project.id,
                [test_case],
                allow_invalid_login_probe=False,
            )
        except SQLAlchemyError:
            raise
        except Exception as exc:
            logger.warning(
                "Page inspection for script generation failed: project_id=%s error=%s",
                project.id,
                type(exc).__name__,
            )
            record_activity(
                "Application Inspector",
                "Live inspection failed; the script is written without page evidence",
            )
            return None
        self._ingest_object_evidence(project.id, evidence)
        return evidence if evidence.get("pages") else None

    @staticmethod
    def _script_issues(script: str, dom_context: dict | None) -> list[str]:
        """Defects worth one regeneration: placeholders, method names used as
        selectors, selector-string actions, forced failures, fixed sleeps,
        compile errors, no assertion, and safety violations.

        "Locator not observed" findings are not used here. Inspection never logs
        in, so the evidence covers only pre-login pages; repairing against it
        replaced valid checkout locators with TODO placeholders.
        """
        # Spec 0014, AC-7: first, so a full list never pushes them out of the feedback.
        try:
            issues = safety_issues(script)
        except ScriptSafetyUnavailable:
            issues = []
        placeholders = _PLACEHOLDER_LOCATOR.findall(script)
        if placeholders:
            issues.append(
                f"{len(placeholders)} locator calls contain a comment or TODO instead of a "
                "selector; replace each with the most likely real locator for that control"
            )
        misused = _METHOD_AS_SELECTOR.findall(script)
        if misused:
            issues.append(
                f"{len(misused)} locator() calls receive a Playwright method name as the "
                "selector; call page.getByRole/getByLabel/getByPlaceholder directly instead"
            )
        if _PAGE_SELECTOR_ACTION.search(script):
            issues.append(
                "Actions call page.click/page.fill with a selector string; act through "
                "Locator objects such as page.getByRole(...).click()"
            )
        if _FORCED_FAILURE.search(script):
            issues.append(
                "The script fails or skips on purpose; perform every step with the best "
                "accessible locator instead"
            )
        if "waitForTimeout(" in script:
            issues.append("The script uses waitForTimeout; wait on the expected outcome instead")
        if "test(" in script and "expect(" not in script:
            issues.append("Script does not assert the expected result")
        if not dom_context:
            return issues
        # A control used after its multi-step form step was left is hidden and
        # times out; the step map comes from evidence, so it is safe to repair.
        issues.extend(validate_step_order(script, dom_context))
        try:
            found = validate_playwright_script(script, dom_context)
        except RuntimeError:
            # The local TypeScript compiler is unavailable; skip those checks.
            return issues
        asserts_checked = any(issue.startswith("Script does not assert") for issue in issues)
        return issues + sorted({
            issue for issue in found
            if issue.startswith("TypeScript")
            or (issue.startswith("Script does not assert") and not asserts_checked)
        })

    def _generate_test_data_test_cases(
        self,
        project_id: UUID,
        requirement_id: UUID,
        generate_scripts: bool,
    ) -> tuple[dict, list[TestCase]]:
        """Generate one test case per TestDataAgent row. New and changed cases wait for
        review; scripts are written only for approved ones (spec 0015, AC-10)."""
        repo = self.repo
        project = repo.get_project(project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")
        if generate_scripts and (project.framework or "").lower() != "playwright":
            raise ValueError("Automatic test-data execution currently requires the Playwright framework")

        requirement = next(
            (item for item in repo.get_requirements(project_id) if item.id == requirement_id),
            None,
        )
        if not requirement:
            raise ValueError(f"Requirement {requirement_id} not found in project {project_id}")

        test_data_state = TestDataAgent().run(WorkflowState(project_id=project_id, requirement=requirement))
        rows = test_data_state.generated_test_data
        if len(rows) != 20:
            raise ValueError(
                f"TestDataAgent must generate exactly 20 rows; generated {len(rows)}"
            )

        priority_by_type = {
            "positive": Priority.HIGH,
            "boundary": Priority.HIGH,
            "invalid": Priority.MEDIUM,
            "missing_optional": Priority.MEDIUM,
            "workflow": Priority.LOW,
        }
        existing_by_data_id: dict[str, tuple[Scenario, TestCase]] = {}
        existing_scenarios = sorted(
            (
                scenario
                for scenario in repo.get_scenarios(requirement_id)
                if "test_data_agent" in scenario.tags
            ),
            key=lambda scenario: scenario.generated_at,
            reverse=True,
        )
        for scenario in existing_scenarios:
            data_id = next(
                (tag for tag in scenario.tags if tag.startswith("TD-")),
                None,
            )
            if not data_id:
                continue
            existing_cases = repo.get_test_cases(scenario.id)
            if existing_cases:
                candidate = (scenario, max(existing_cases, key=lambda case: case.generated_at))
                existing = existing_by_data_id.get(data_id)
                if (
                    existing is None
                    or (
                        candidate[1].playwright_script
                        and not existing[1].playwright_script
                    )
                ):
                    existing_by_data_id[data_id] = candidate

        scenarios: list[Scenario] = []
        generated_cases: list[TestCase] = []
        new_scenarios: list[Scenario] = []
        row_scenarios: list[Scenario] = []
        for row in rows:
            data_id = row["test_data_id"]
            existing = existing_by_data_id.get(data_id)
            if existing:
                scenario, case = existing
                row_scenarios.append(scenario)
                old_test_data = case.test_data
                old_expected_result = case.expected_result
                old_steps = case.steps
                case.title = scenario.scenario_name
                case.steps = [scenario.description]
                case.test_data = {
                    key: value
                    for key, value in row.items()
                    if key not in {"test_data_id", "expected_result", "test_type"}
                }
                case.expected_result = row["expected_result"]
                if old_test_data != case.test_data or old_expected_result != case.expected_result:
                    case.playwright_script = None
                    case.evaluation_status = EvaluationStatus.NEEDS_REVIEW
                elif old_steps != case.steps:
                    reset_approval(case)
                if not is_approved(case):
                    clear_approval(case)
                generated_cases.append(case)
                continue

            scenario = Scenario(
                requirement_id=requirement_id,
                scenario_name=f"Test data {data_id}: {row['test_type']}",
                description=(
                    f"Exercise the requirement with the generated input data "
                    f"{data_id}: {row}. Expected result: {row['expected_result']}."
                ),
                priority=priority_by_type.get(row["test_type"], Priority.MEDIUM),
                confidence=1.0,
                approved=True,
                reviewer="TestDataAgent automatic run",
                path_type=row["test_type"],
                tags=["test_data_agent", data_id],
            )
            case = TestCase(
                scenario_id=scenario.id,
                title=scenario.scenario_name,
                steps=[scenario.description],
                expected_result=row["expected_result"],
                priority=scenario.priority,
            )
            row_scenarios.append(scenario)
            new_scenarios.append(scenario)
            generated_cases.append(case)

        case_state = WorkflowState(
            project_id=project_id,
            requirement=requirement,
            generated_scenarios=row_scenarios,
            generated_test_cases=generated_cases,
        )
        cases_by_scenario = {
            case.scenario_id: case for case in case_state.generated_test_cases
        }
        if len(cases_by_scenario) != len(rows):
            raise ValueError(
                "Test-data conversion did not create exactly one test case for each row"
            )

        for row, scenario in zip(rows, row_scenarios):
            case = cases_by_scenario.get(scenario.id)
            if case is None:
                raise ValueError(
                    f"Test-data conversion did not return a case for {row['test_data_id']}"
                )
            case.test_data = {
                key: value
                for key, value in row.items()
                if key not in {"test_data_id", "expected_result", "test_type"}
            }
            case.expected_result = row["expected_result"]
            # An unchanged case that a person already approved or rejected keeps that decision.
            if case.evaluation_status in (EvaluationStatus.PENDING, EvaluationStatus.NEEDS_REVIEW):
                case.evaluation_status = EvaluationStatus.NEEDS_REVIEW
                case.evaluation_reason = "Generated from TestDataAgent output. Review it before it runs."

        if new_scenarios:
            repo.save_scenarios(new_scenarios)
        repo.save_test_cases(case_state.generated_test_cases)
        record_activity(
            "Test Data Generator",
            f"Saved {len(generated_cases)} test case(s), one per row: {len(new_scenarios)} new, "
            f"{len(generated_cases) - len(new_scenarios)} updated · "
            f"{sum(not is_approved(case) for case in generated_cases)} waiting for review",
        )

        if generate_scripts:
            cases_missing_scripts = [
                case for case in case_state.generated_test_cases
                if is_approved(case) and not case.playwright_script
            ]
            if cases_missing_scripts:
                script_state = WorkflowState(
                    project_id=project_id,
                    requirement=requirement,
                    generated_scenarios=row_scenarios,
                    generated_test_cases=cases_missing_scripts,
                )
                script_state = PlaywrightAgent(
                    repo=repo,
                    max_workers=5,
                    test_data_template=True,
                ).run(script_state)
                cases_by_id = {
                    case.id: case for case in script_state.generated_test_cases
                }
                case_state.generated_test_cases = [
                    cases_by_id.get(case.id, case)
                    for case in case_state.generated_test_cases
                ]
            approved_cases = [case for case in case_state.generated_test_cases if is_approved(case)]
            if any(not case.playwright_script for case in approved_cases):
                raise ValueError("PlaywrightAgent did not generate scripts for every approved test-data case")
            for case in approved_cases:
                require_safe_to_save(case.playwright_script)
                self._flag_unknown_keys(project_id, case)
            if approved_cases:
                repo.save_test_cases(approved_cases)

        self._queue_test_cases(project_id, case_state.generated_test_cases)
        return test_data_state.test_data_report, case_state.generated_test_cases

    @llm_operation("generate_script")
    def generate_playwright_script(
        self,
        project_id: UUID,
        test_case_id: UUID,
        automation_framework: str = "Playwright",
        selenium_language: str | None = None,
    ) -> TestCase:
        test_case = self.repo.get_test_case(test_case_id)
        if not test_case:
            raise ValueError(f"TestCase {test_case_id} not found")

        scenario = self.repo.get_scenario(test_case.scenario_id)
        if not scenario:
            raise ValueError(f"Scenario {test_case.scenario_id} not found for TestCase {test_case_id}")

        requirement = self.repo.get_requirement(scenario.requirement_id)
        if not requirement:
            raise ValueError(f"Requirement {scenario.requirement_id} not found for Scenario {scenario.id}")

        # Human approval gate: PlaywrightAgent must reject requests for unapproved test cases.
        if not is_approved(test_case):
            raise ValueError(NOT_APPROVED_FOR_SCRIPT)

        project = self.repo.get_project(project_id)
        if (
            project is not None
            and (automation_framework or "").lower() == "playwright"
            and (project.framework or "playwright").lower() == "playwright"
        ):
            # Saved TestDataAgent datasets take the data-driven path, so the
            # script keeps one test per dataset instead of LLM-chosen values.
            if project.target_url and not self._has_full_test_data(test_case):
                return self._generate_live_verified_script(
                    project, requirement, test_case, automation_framework
                )
            return self._generate_data_driven_script(
                project_id, requirement.id, test_case, automation_framework
            )

        started = GenerationStart.of(test_case)
        test_case.automation_framework = automation_framework
        state = WorkflowState(
            project_id=project_id,
            requirement=requirement,
            generated_test_cases=[test_case],
            human_approved_test_case_ids=[test_case.id]
        )
        language = resolve_selenium_language(project, selenium_language)
        state = PlaywrightAgent(repo=self.repo, selenium_language=language).run(state)
        updated_tc = state.generated_test_cases[0]
        require_safe_to_save(updated_tc.playwright_script)
        # No trial: this path has no target URL, or writes for another framework.
        set_result(updated_tc, ScriptValidationStatus.UNVERIFIED)
        return self._save_new_script(project_id, updated_tc, started)

    def _generate_live_verified_script(
        self,
        project,
        requirement: Requirement,
        test_case: TestCase,
        automation_framework: str,
    ) -> TestCase:
        """Build a TypeScript Playwright script by running the steps on the live target app."""
        import asyncio

        project_id = project.id
        started = GenerationStart.of(test_case)

        from backend.services.vault_service import VaultService

        script_generator = self.script_generator
        if script_generator is None:
            from backend.agents.script_generator_agent import generate_accurate_test_script

            script_generator = generate_accurate_test_script

        # Login steps need the project's credentials; the generator keeps them out of prompts.
        username, password = VaultService().get_credentials(str(project_id))
        # Elements the object repository stores are written as orx keys, so runs feed their health.
        from backend.services.object_repository_harvest import values_from_test_data

        resolver = self._object_key_resolver(project_id, secrets=values_from_test_data(test_case))
        extra = {"object_resolver": resolver} if resolver is not None else {}
        from backend.services.site_content_service import RECORDING_CHARS

        site_block, _ = self._site_content(project, [test_case], RECORDING_CHARS)
        if site_block:
            extra["site_content"] = site_block
        with collect_provenance() as provenance:
            script = asyncio.run(
                script_generator(
                    project.target_url,
                    list(test_case.steps),
                    test_case.title,
                    username=username,
                    password=password,
                    **extra,
                )
            )
        require_safe_to_save(script)
        test_case.automation_framework = automation_framework
        test_case.playwright_script = script
        stamp(test_case, "script", provenance.result())
        return self._try_and_save(project_id, project, requirement, test_case, started, score_recorded=True)

    @staticmethod
    def _has_full_test_data(test_case: TestCase) -> bool:
        """True when the case holds the 20 distinct TestDataAgent datasets."""
        fingerprints = {
            tuple(sorted(dataset.items()))
            for dataset in test_case.test_data_sets
        }
        return len(test_case.test_data_sets) == 20 and len(fingerprints) == 20

    def _generate_data_driven_script(
        self,
        project_id: UUID,
        requirement_id: UUID,
        test_case: TestCase,
        automation_framework: str,
    ) -> TestCase:
        """Build a Playwright script with one test per TestDataAgent dataset.

        Runs TestDataAgent first when the case does not yet hold 20
        distinct datasets, so every generated script carries them.
        """
        if test_case.automation_framework != automation_framework:
            test_case.automation_framework = automation_framework
            self.repo.save_test_cases([test_case])
        if not self._has_full_test_data(test_case):
            self.generate_test_data_for_test_case(project_id, requirement_id, test_case.id)
        return self.generate_test_data_script_for_test_case(
            project_id, requirement_id, test_case.id
        )


# Global stream event log buffer
active_execution_events = {}


def persist_graph_execution(
    repo,
    project_id: UUID,
    test_case: TestCase,
    scenario_id: UUID,
    final_state: WorkflowState,
    result: ExecutionResult,
    old_result_id: UUID,
    *,
    background_tasks=None,
) -> None:
    """Save what an EXECUTE graph run produced (spec 0011, AC-11).

    `result` is the run's latest result; `old_result_id` is the id it had in the
    graph, before a caller moved its own execution id onto it. Saves the test
    case status and every result, then applies the latest result's markers and
    harvest, indexes a failure, compiles reports, and starts the Jira sync."""
    from backend.services.execution_service import ExecutionService
    from backend.services.jira_sync_service import run_with_background_tasks, sync_execution_finished
    from backend.services.knowledge_sources import FAILED_EXECUTION_STATUSES
    from backend.services.object_repository_harvest import read_harvest_file
    from backend.services.playwright_runner import ARTIFACTS_ROOT
    from backend.services.report_service import ReportService
    from backend.services.run_file_service import RunFileService

    # Spec 0011, AC-21: script repair saves the script itself during the run,
    # so the script fields come from the store, never from the caller's copy.
    final_case = next((tc for tc in final_state.generated_test_cases if tc.id == test_case.id), None)
    if final_case is not None:
        test_case.status = final_case.status
    stored_case = repo.get_test_case(test_case.id)
    if stored_case is not None:
        # Only the run status is this run's to change. The caller's copy would undo
        # edits and approval decisions made while it ran (spec 0015, AC-3).
        stored_case.status = test_case.status
        test_case.playwright_script = stored_case.playwright_script
        test_case.script_validation_status = stored_case.script_validation_status
        test_case.script_validation_diagnostic = stored_case.script_validation_diagnostic
    repo.update_test_case(stored_case or test_case)
    for earlier in final_state.execution_results:
        if earlier is not result:
            repo.save_execution_result(project_id, earlier)
    repo.save_execution_result(project_id, result)
    # Spec 0026, AC-8: the results are saved, so their files may upload now.
    for saved in final_state.execution_results:
        RunFileService().queue_uploads(saved.id)
    # Knowledge (spec 0006, AC-15): a failed run, with its analysis, joins the index.
    if getattr(result.status, "value", result.status) in FAILED_EXECUTION_STATUSES:
        queue_knowledge_source(project_id, "execution_failure", result.id)
    # A bug linked by the defect agent is indexed from Jira (AC-14a).
    queue_defect_keys(project_id, [result.jira_bug_id])

    # Element and locator health from the run's [OBJREPO] markers (spec 0004, AC-10).
    # ExecutionAgent keyed them by result id; self healing may already have
    # applied the failed attempt's markers (spec 0011, AC-7).
    if str(old_result_id) not in final_state.markers_applied_result_ids:
        ExecutionService().apply_object_repository_markers(
            project_id, result.id, final_state.run_marker_lines.get(str(old_result_id), [])
        )

    # Pages the run visited, written by the runner to its run directory (AC-18).
    # After a heal rerun the directory holds the rerun's harvest.
    ExecutionService().apply_object_repository_harvest(
        project_id, test_case.id, result.id, read_harvest_file(ARTIFACTS_ROOT / str(test_case.id))
    )

    # Compile reports, respecting the report engine feature flag.
    ReportService(repo).compile_reports_with_engine_selection(project_id, result)

    # Trigger execution finished JIRA sync asynchronously
    run_with_background_tasks(background_tasks, sync_execution_finished, scenario_id, result.id)


@llm_operation("execute_test_case")
def run_execution_and_stream(workflow_service: WorkflowService, project_id: UUID, test_case_id: UUID, execution_id: UUID = None, background_tasks = None, project_config: dict | None = None, requested_by_user_id: UUID | None = None) -> None:
    events = []
    active_execution_events[str(test_case_id)] = events

    def log_activity(agent, message, ai):
        """A step for the "What the agents are doing" panel, sent on the same stream."""
        if events and events[-1]["status"] == "Completed":
            return  # the stream has ended, and readers expect that event to be the last one
        events.append({
            "status": "Activity",
            "activity": {
                "seq": sum("activity" in event for event in events) + 1,
                "agent": agent, "message": message, "ai": ai,
                "at": datetime.now(timezone.utc).isoformat(),
            },
        })

    with activity_sink(log_activity):
        _run_execution(
            workflow_service, project_id, test_case_id, execution_id, background_tasks, project_config,
            requested_by_user_id, events,
        )


def _run_execution(
    workflow_service, project_id, test_case_id, execution_id, background_tasks, project_config,
    requested_by_user_id, events,
) -> None:
    from backend.services.activity_feed import record_run_finished
    from backend.services.run_file_service import RunFileService
    from backend.services.healing_run_service import HealingRunService
    from backend.services.healing_status import STAGE_PROGRESS, count_results, summarize_healing

    tc_id_str = str(test_case_id)
    # Spec 0011: the saved run the Execution Workspace lists. Its writes never raise.
    healing_runs = HealingRunService()
    # The final self healing outcome, once it was reported.
    reported_summary: dict | None = None
    # Sent with every event, for the progress bar and the counters of the live view.
    progress = {
        "stage": "queued", "progress": STAGE_PROGRESS["queued"],
        "passed_count": 0, "failed_count": 0, "skipped_count": 0,
    }

    def show_stage(stage: str) -> None:
        # A rerun goes back through earlier stages; the bar never does.
        progress.update(stage=stage, progress=max(progress["progress"], STAGE_PROGRESS[stage]))

    def enter_stage(stage: str) -> None:
        show_stage(stage)
        healing_runs.set_stage(project_id, execution_id, stage)

    def log_event(status, timeline, log, screenshot=None, artifact=None, healing=None):
        event = {
            "status": status,
            "timeline": timeline,
            "log": log,
            "screenshot": screenshot,
            "artifact": artifact,
            **progress,
        }
        if healing is not None:
            # Spec 0011: the self healing indicator in the live run view reads this.
            event["healing"] = healing
        events.append(event)

    test_case = None  # read by the error path's feed entry
    try:
        log_event("Queued", "Queued in runner pipeline", "Waiting for runner slot allocation...")
        log_event("Preparing Environment", "Preparing execution runner environment", "Initiating process group for Playwright...")
        
        test_case = workflow_service.repo.get_test_case(test_case_id)
        if not test_case:
            raise ValueError(f"TestCase {test_case_id} not found")

        if project_config is None:
            # ExecutionService captures this at accept time (spec 0001). A direct
            # caller still gets the readiness check and a snapshot.
            from backend.services.project_configuration import capture_project_snapshot
            project = workflow_service.repo.get_project(project_id)
            if project is None:
                raise ValueError(f"Project {project_id} not found")
            project_config = capture_project_snapshot(project)

        scenario = workflow_service.repo.get_scenario(test_case.scenario_id)
        if not scenario:
            raise ValueError(f"Scenario {test_case.scenario_id} not found")

        # Trigger execution started JIRA sync asynchronously
        from backend.services.jira_sync_service import run_with_background_tasks, sync_execution_started, sync_execution_finished
        run_with_background_tasks(background_tasks, sync_execution_started, scenario.id)

        requirement = workflow_service.repo.get_requirement(scenario.requirement_id)
        if not requirement:
            raise ValueError(f"Requirement {scenario.requirement_id} not found")

        enter_stage("running_test")
        log_event("Running", "Running Playwright TypeScript tests", "npx playwright test --reporter=json --trace=on")

        # Spec 0015, AC-3: the approval may have been withdrawn after the run was queued.
        require_approved([test_case])

        state = WorkflowState(
            project_id=project_id,
            requirement=requirement,
            generated_test_cases=[test_case],
        )
        
        import re
        from backend.services.playwright_runner import ARTIFACTS_ROOT
        
        known_screenshots = set()

        # Spec 0011, AC-1: heal only when both the global and the project switch are on.
        from backend.config.settings import get_settings
        project_for_healing = workflow_service.repo.get_project(project_id)
        state.healing_enabled = bool(
            get_settings().object_repository.healing.enabled
            and getattr(project_for_healing, "self_healing_enabled", True)
        )
        # Spec 0011 amendment: the summary email goes to this user and the project owner.
        state.requested_by_user_id = requested_by_user_id

        def report_healing_outcome(current_state: WorkflowState) -> dict:
            """Emit the final self healing outcome once per run (spec 0011)."""
            nonlocal reported_summary
            summary = summarize_healing(current_state)
            first_report = reported_summary is None
            reported_summary = summary
            if first_report:
                log_event(
                    "Self Healing",
                    f"Self healing: {summary['outcome'].replace('_', ' ')}",
                    summary["message"],
                    healing=summary,
                )
                if summary["outcome"] == "skipped":
                    record_activity("Self Healer", summary["message"])
            return summary

        def on_log_callback(log_line: str):
            timeline_msg = None
            timeline_match = re.search(r"\[Timeline\]\s*([^:\n]+)(?::\s*(.+))?", log_line, re.IGNORECASE)
            if timeline_match:
                title = timeline_match.group(1).strip()
                desc = timeline_match.group(2).strip() if timeline_match.group(2) else ""
                timeline_msg = f"{title}: {desc}" if desc else title
            
            screenshot_file = None
            try:
                run_dir = ARTIFACTS_ROOT / tc_id_str
                if run_dir.exists():
                    pngs = list(run_dir.glob("*.png")) + list(run_dir.glob("**/*.png"))
                    for png in pngs:
                        png_str = str(png)
                        if png_str not in known_screenshots:
                            known_screenshots.add(png_str)
                            screenshot_file = png_str
                            break
            except Exception:
                pass

            log_event("Running", timeline_msg, log_line, screenshot=screenshot_file)

        class LoggingExecutionAnalysisAgent(ExecutionAnalysisAgent):
            def run(self, state: WorkflowState) -> WorkflowState:
                enter_stage("analyzing")
                log_event("Execution Analysis", "Analyzing execution failure", "Identifying root cause and flakiness...")
                return super().run(state)

        class LoggingSelfHealingAgent(SelfHealingAgent):
            def run(self, state: WorkflowState) -> WorkflowState:
                from backend.services.object_repository_healing import find_heal_targets
                from backend.services.script_repair_service import pending_script_verification

                def log_phase(phase: str, timeline: str, log: str) -> None:
                    enter_stage(phase)
                    log_event("Self Healing", timeline, log, healing={"outcome": "running", "phase": phase})

                if pending_script_verification(state):
                    log_phase("verify_script", "Checking the repaired script", "Comparing the rerun with the script fix...")
                elif state.heal_results and not state.heal_rerun_test_case_ids:
                    log_phase("verify_locators", "Checking the healed locators", "Comparing the rerun with the heal...")
                elif not find_heal_targets(state):
                    log_phase("repair_script", "Repairing the script", "Using the failure analysis to fix the script...")
                else:
                    log_phase("heal_locators", "Healing broken locators", "Looking for the failed elements in the run's harvest...")
                state = super().run(state)
                if state.heal_rerun_test_case_ids:
                    enter_stage("rerun")
                    count = len(state.heal_rerun_test_case_ids)
                    log_event(
                        "Self Healing", "Rerunning with the fix",
                        f"Rerunning {count} test case(s) once to check the change...",
                        healing={**summarize_healing(state), "outcome": "running", "phase": "rerun"},
                    )
                if state.heal_report_status and state.heal_report_status.startswith("queued"):
                    log_event("Self Healing", "Queued for the weekly healing summary", f"Summary report {state.heal_report_status}")
                return state

        class LoggingBugReportingAgent(BugReportingAgent):
            def run(self, state: WorkflowState) -> WorkflowState:
                # Self healing is finished once bug reporting starts.
                show_stage("reporting")
                report_healing_outcome(state)
                log_event("Bug Report", "Drafting bug report", "Writing a bug report draft for product defects...")
                return super().run(state)

        # New LangGraph-based Orchestration:
        from backend.graph.workflow import build_graph
        from backend.models.operation import WorkflowOperation
        
        class CountingExecutionAgent(ExecutionAgent):
            def run(self, state: WorkflowState) -> WorkflowState:
                state = super().run(state)
                progress.update(count_results(state))
                return state

        exec_agent = CountingExecutionAgent(
            on_log=on_log_callback, project_id=project_id, repo=workflow_service.repo, project_config=project_config,
        )
        class LoggingAccessibilityAgent(AccessibilityAgent):
            def run(self, state: WorkflowState) -> WorkflowState:
                log_event("Accessibility", "Checking accessibility", "Building the accessibility report from the axe scan...")
                return super().run(state)

        from backend.agents.visual_regression_agent import VisualRegressionAgent

        class LoggingVisualRegressionAgent(VisualRegressionAgent):
            def run(self, state: WorkflowState) -> WorkflowState:
                log_event("Visual Regression", "Comparing screenshots", "Comparing page screenshots with approved baselines...")
                return super().run(state)

        bug_reporting_agent = LoggingBugReportingAgent()
        accessibility_agent = LoggingAccessibilityAgent()
        visual_regression_agent = LoggingVisualRegressionAgent()
        local_graph = build_graph(
            execution_agent=exec_agent,
            execution_analysis_agent=LoggingExecutionAnalysisAgent(),
            accessibility_agent=accessibility_agent,
            visual_regression_agent=visual_regression_agent,
            bug_reporting_agent=bug_reporting_agent,
            self_healing_agent=LoggingSelfHealingAgent(project_id=project_id, repo=workflow_service.repo),
        )
        
        config = {"configurable": {"operation": WorkflowOperation.EXECUTE}}
        raw_result = local_graph.invoke(state, config)
        final_state = WorkflowState(**raw_result)
        
        # Spec 0011, AC-11: a heal rerun appends a second result. The latest one
        # is the run's result and takes the caller's execution_id; the earlier
        # attempt is saved too, under its own id.
        latest = final_state.latest_results()
        if not latest:
            raise ValueError("The run produced no execution result")
        result = latest[0]
        old_result_id = result.id
        if execution_id:
            if result.bug_report_id and result.id != execution_id:
                bug_reporting_agent.bug_report_service.relink_execution(result.bug_report_id, result.id, execution_id)
            accessibility_agent.accessibility_service.relink_execution(result.id, execution_id)
            visual_regression_agent.visual_service.relink_execution(result.id, execution_id)
            RunFileService().relink(result.id, execution_id)
            if result.id != execution_id:
                # Spec 0021: accessibility bugs drafted in this run point at the run too.
                a11y_bug_ids = {
                    f.bug_report_id
                    for report in final_state.accessibility_results
                    if report.execution_id == result.id
                    for f in report.findings
                    if f.bug_report_id
                }
                for bug_id in a11y_bug_ids:
                    bug_reporting_agent.bug_report_service.relink_execution(bug_id, result.id, execution_id)
            result.id = execution_id

        persist_graph_execution(
            workflow_service.repo, project_id, test_case, scenario.id, final_state, result, old_result_id,
            background_tasks=background_tasks,
        )

        # Spec 0011: the final self healing outcome, including why it was skipped.
        show_stage("reporting")
        healing_summary = report_healing_outcome(final_state)

        log_event("Reporting", "Finalizing execution report", "Exporting JUnit XML and JSON report format...")

        # Saved before `Completed`, so a page that reloads on that event sees the result.
        healing_runs.finish(project_id, execution_id, healing_summary, result.status.value)
        # Dashboard activity feed: one finish entry per single run. Never raises.
        record_run_finished(
            project_id, result.id, test_case, result.status.value, result.duration_seconds,
            user_id=requested_by_user_id,
        )
        show_stage("completed")
        
        log_event(
            "Completed", 
            "Execution completed successfully", 
            result.error_message or "All steps passed.",
            screenshot=result.screenshot_path,
            artifact={
                "duration": result.duration_seconds,
                "status": result.status.value,
                "screenshot": result.screenshot_path,
                "video": result.video_path,
                "trace": result.trace_path,
                "failure_category": result.failure_category,
                "root_cause_summary": result.root_cause_summary,
                "jira_bug_id": result.jira_bug_id,
                "jira_bug_url": result.jira_bug_url,
                "bug_report_id": str(result.bug_report_id) if result.bug_report_id else None
            },
            healing=healing_summary,
        )
    except Exception as exc:
        summary = reported_summary or {
            "outcome": "skipped", "message": "The run stopped with an error before self healing could finish.",
            "locator_heals": [], "script_heals": [],
        }
        healing_runs.finish(project_id, execution_id, summary, "error")
        if execution_id is not None and test_case is not None:
            # The summary never carries the exception text (AC-10).
            record_run_finished(project_id, execution_id, test_case, "error", None, user_id=requested_by_user_id)
        show_stage("completed")
        if not (progress["passed_count"] or progress["failed_count"] or progress["skipped_count"]):
            progress["failed_count"] = 1  # the run stopped before the test had a result
        log_event("Completed", "Execution completed with error", str(exc), healing=summary)
