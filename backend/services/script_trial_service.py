"""Trial run of a newly generated script (spec 0025, AC-9 to AC-11, AC-20).

A new script runs once on the project's own test site before it is saved. A
failed trial gets one repair and one more trial. The result is saved with the
script as `validated`, `failed`, or `unverified`.

A trial is not an execution: no result is stored, nothing is healed, and no bug
report or Jira update is made. Its artifacts are deleted. It only ever runs on a
project marked as a safe test environment, for a test case a person approved.

`ScriptTrialService` never saves. `save_generated` does, and keeps what a person
changed while the script was being generated.
"""

from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from uuid import UUID, uuid4

from sqlalchemy.exc import SQLAlchemyError

from backend.models.execution_result import ExecutionResult, ExecutionStatus
from backend.models.test_case import ScriptValidationStatus, TestCase
from backend.services import object_repository_harvest as harvest
from backend.services.agent_activity import record_activity
from backend.services.ai_provenance import stamp
from backend.services.approval_service import is_approved, keep_current_approval, normalized_script
from backend.services.data_driven_script import DatasetLoopError, mask_datasets
from backend.services.playwright_runner import ARTIFACTS_ROOT, PlaywrightRunner, PlaywrightRunResult
from backend.services.redaction import clean, secret_patterns
from backend.services.script_repair_service import (
    ScriptRepairService,
    build_feedback,
    dom_context_from_harvest,
    failure_page,
)

logger = logging.getLogger(__name__)

ACTIVITY_NAME = "Script Trial"
MAX_REASON_CHARS = 400

PASSED, FAILED, SCRIPT_ERROR, NOT_RUN = "passed", "failed", "script error", "not run"

# The test started, but its browser did not. Playwright reports that as a failed test.
_NO_BROWSER = re.compile(r"Executable doesn't exist|browserType\.launch|Host system is missing dependencies", re.IGNORECASE)
# The site could not be reached, which no script change can fix.
_NO_CONNECTION = re.compile(
    r"net::ERR_(?:NAME_NOT_RESOLVED|INTERNET_DISCONNECTED|CONNECTION_\w+|ADDRESS_UNREACHABLE|PROXY_\w+|TUNNEL_\w+|NETWORK_\w+)"
)
# The script's own fault when no test ran. A missing package is the workspace's fault.
_SCRIPT_ERROR = re.compile(
    r"SyntaxError|ReferenceError|TypeError|Unexpected token|has already been declared|is not defined"
    r"|duplicate test title|did not expect test|No test found in the generated script"
)


@dataclass(frozen=True)
class GenerationStart:
    """The parts of a test case a script is generated from, as they were when generation started."""

    values: tuple

    @classmethod
    def of(cls, test_case: TestCase) -> "GenerationStart":
        return cls(cls._values(test_case.model_copy(deep=True)))

    @staticmethod
    def _values(test_case: TestCase) -> tuple:
        return (
            normalized_script(test_case.playwright_script), test_case.steps, test_case.preconditions,
            test_case.test_data, test_case.test_data_sets, test_case.expected_result,
        )

    def matches(self, test_case: TestCase) -> bool:
        return self.values == self._values(test_case)


@dataclass(frozen=True)
class _Trial:
    outcome: str
    reason: str = ""
    feedback: str = ""
    dom_context: dict | None = None


def set_result(
    test_case: TestCase, status: ScriptValidationStatus, attempts: int = 0, reason: str | None = None
) -> None:
    test_case.script_validation_status = status
    test_case.script_validation_attempts = attempts
    test_case.script_validation_completed_at = datetime.now(timezone.utc) if attempts else None
    test_case.script_validation_diagnostic = reason


def save_generated(repo, test_case: TestCase, started: GenerationStart) -> TestCase:
    """Save a generated script, unless a person changed the test case meanwhile (AC-20).

    Returns the test case as it is now stored.
    """
    current = repo.get_test_case(test_case.id)
    if current is not None and current is not test_case:
        if not started.matches(current):
            record_activity(
                ACTIVITY_NAME,
                f'"{current.title}": the test case was changed while its script was being generated, '
                "so your version is kept and the new script is dropped",
            )
            return current
        keep_current_approval(repo, test_case)
        if not is_approved(test_case) and test_case.script_validation_status != ScriptValidationStatus.UNVERIFIED:
            set_result(test_case, ScriptValidationStatus.UNVERIFIED, reason=_NOT_APPROVED)
    repo.save_test_cases([test_case])
    return test_case


_NOT_APPROVED = "Not tried: the test case is not approved"


class ScriptTrialService:
    """Inject `runner`, `repair`, and `artifacts_root` in tests."""

    def __init__(
        self,
        project_repo,
        runner=None,
        repair: ScriptRepairService | None = None,
        artifacts_root: Path | None = None,
        enabled: bool | None = None,
        compiler: Callable[[str], list[str]] | None = None,
    ):
        self.repo = project_repo
        self._runner = runner
        self._repair = repair
        self.artifacts_root = Path(artifacts_root or ARTIFACTS_ROOT)
        self._enabled = enabled
        self._compiler = compiler

    @property
    def enabled(self) -> bool:
        if self._enabled is not None:
            return self._enabled
        from backend.config.settings import get_settings

        return get_settings().script_trial.enabled

    @property
    def runner(self):
        if self._runner is None:
            from backend.config.settings import get_settings

            # No accessibility scan and no screenshots: both belong to real executions.
            self._runner = PlaywrightRunner(timeout_seconds=get_settings().playwright.timeout)
        return self._runner

    # ----------------------------------------------------------- entry point

    def check(self, project, requirement, test_case: TestCase, started: GenerationStart) -> None:
        """Try the script in `test_case`, repair it once if it fails, and set its validation fields.

        Saves nothing. Only a database error is raised.
        """
        try:
            self._check(project, requirement, test_case, started)
        except SQLAlchemyError:
            raise
        except Exception as exc:
            logger.exception("Script trial stopped: test_case_id=%s", test_case.id)
            self._not_tried(test_case, f"The trial run stopped after an error ({type(exc).__name__})")

    def passes(self, project, test_case: TestCase, script: str, started: GenerationStart) -> bool:
        """Spec 0027, AC-8a: run a refined version of a script once, on the same
        terms as a trial. True only when it passed. No repair, no validation
        fields set, and `test_case` keeps its own script. Only a database error
        is raised."""
        if not self.enabled:
            return False
        title = f'"{test_case.title}"'
        original = test_case.playwright_script
        try:
            if self._blocker(project, test_case, started):
                return False
            record_activity(ACTIVITY_NAME, f"{title}: running the refined script once on the target app")
            test_case.playwright_script = script
            passed = self._try(project, test_case).outcome == PASSED
        except SQLAlchemyError:
            raise
        except Exception:
            logger.exception("Trial of a refined script stopped: test_case_id=%s", test_case.id)
            passed = False
        finally:
            test_case.playwright_script = original
        record_activity(
            ACTIVITY_NAME,
            f"{title}: the refined script "
            + ("passed its trial run" if passed else "did not pass its trial run, so the recorded one is kept"),
        )
        return passed

    def _check(self, project, requirement, test_case: TestCase, started: GenerationStart) -> None:
        if not self.enabled:
            set_result(test_case, ScriptValidationStatus.UNVERIFIED)
            return
        blocker = self._blocker(project, test_case, started)
        if blocker:
            self._not_tried(test_case, blocker)
            return

        title = f'"{test_case.title}"'
        record_activity(ACTIVITY_NAME, f"{title}: running the new script once on the target app")
        first_script = test_case.playwright_script
        first_provenance = (test_case.ai_provenance or {}).get("script")
        first = self._try(project, test_case)
        if first.outcome == PASSED:
            self._validated(test_case, 1)
            return
        if first.outcome == NOT_RUN:
            self._not_tried(test_case, first.reason)
            return

        record_activity(ACTIVITY_NAME, f"{title}: the trial run failed · repairing the script once")
        # Approval can be withdrawn at any time; the repair and the second run stop then (spec 0015).
        blocker = self._blocker(project, test_case, started)
        if blocker:
            self._not_tried(test_case, blocker)
            return
        repaired, provenance, note = self._repaired(project, requirement, test_case, first)
        if repaired is None:
            record_activity(ACTIVITY_NAME, f"{title}: {note}; the first script is kept")
            self._failed(test_case, 1, first.reason)
            return

        test_case.playwright_script = repaired
        stamp(test_case, "script", provenance)
        second = None
        try:
            blocker = self._blocker(project, test_case, started)
            if not blocker:
                second = self._try(project, test_case)
        finally:
            if second is None or second.outcome != PASSED:
                test_case.playwright_script = first_script
                stamp(test_case, "script", first_provenance)
        if blocker:
            self._not_tried(test_case, blocker)
        elif second.outcome == PASSED:
            record_activity(ACTIVITY_NAME, f"{title}: the repaired script is used", ai=True)
            self._validated(test_case, 2)
        else:
            self._failed(test_case, 2, first.reason)

    def _blocker(self, project, test_case: TestCase, started: GenerationStart) -> str | None:
        """Why the script may not be tried now, or None."""
        if project is None or not project.target_url:
            return "Not tried: the project has no target URL"
        # The target could have changed since generation started, so the switch is read again.
        current_project = self.repo.get_project(project.id)
        if current_project is None or not getattr(current_project, "is_safe_test_environment", False):
            return "Not tried: the project is not marked as a safe test environment"
        current = self.repo.get_test_case(test_case.id)
        if current is None or not is_approved(current):
            return _NOT_APPROVED
        if current is not test_case and not started.matches(current):
            return "Not tried: the test case was changed while its script was being generated"
        return None

    # ----------------------------------------------------------- one run

    def _try(self, project, test_case: TestCase) -> _Trial:
        from backend.services.object_repository_service import ObjectRepositoryService

        script = test_case.playwright_script or ""
        rendered = ObjectRepositoryService(project_repo=self.repo).render_for_test_case(test_case) or script
        dataset = f"TD-{test_case.id.hex[:8].upper()}-01"
        run_id = f"trial-{uuid4()}"
        patterns = secret_patterns(project.id, test_case)
        try:
            try:
                run = self.runner.run(
                    rendered, run_id=run_id, project_id=str(project.id), target_url=project.target_url,
                    # The id holds only letters, digits, and hyphens, so it needs no escaping.
                    grep=dataset if dataset in script else None,
                )
            except Exception as exc:
                logger.warning("Script trial could not start: test_case_id=%s error=%s", test_case.id, type(exc).__name__)
                return _Trial(NOT_RUN, "The trial run could not start. Check that Node.js and Playwright are installed")
            outcome = self._outcome(run, rendered)
            error = clean(run.error_message or "", patterns)
            if outcome == PASSED:
                return _Trial(PASSED)
            if outcome == NOT_RUN:
                return _Trial(NOT_RUN, self._not_run_reason(run))
            return self._failure(project, test_case, run, run_id, outcome, error)
        finally:
            shutil.rmtree(self.artifacts_root / run_id, ignore_errors=True)

    def _outcome(self, run: PlaywrightRunResult, script: str) -> str:
        error = run.error_message or ""
        if run.status == "passed":
            return PASSED
        if run.blocked or run.status == "skipped" or _NO_BROWSER.search(error) or _NO_CONNECTION.search(error):
            return NOT_RUN
        if run.tests_run:
            return FAILED
        return SCRIPT_ERROR if _SCRIPT_ERROR.search(error) or self._compile_issues(script) else NOT_RUN

    def _compile_issues(self, script: str) -> list[str]:
        try:
            if self._compiler is not None:
                return self._compiler(script)
            from backend.services.playwright_script_validation import _compile_typescript

            return _compile_typescript(script)
        except Exception:
            return []  # the compiler is unavailable, so nothing names the script

    @staticmethod
    def _not_run_reason(run: PlaywrightRunResult) -> str:
        error = run.error_message or ""
        if run.blocked:
            return "Not tried: the script safety check did not allow the run"
        if run.status == "skipped":
            return "The trial run skipped every test"
        if _NO_BROWSER.search(error):
            return "The trial run could not start its browser"
        if _NO_CONNECTION.search(error):
            return "The trial run could not reach the target app"
        return "The trial run did not start any test"

    def _failure(
        self, project, test_case: TestCase, run: PlaywrightRunResult, run_id: str, outcome: str, error: str
    ) -> _Trial:
        """What the repair needs, read before the run's artifacts are deleted. All of it is redacted."""
        from backend.config.settings import get_settings
        from backend.services.log_evidence_collector import LogEvidenceCollector

        secrets = self._secrets(project.id, test_case)
        # Never saved: the collector and the feedback builder read runs in this shape.
        result = ExecutionResult(
            test_case_id=test_case.id, status=ExecutionStatus.FAILED, error_message=error, trace_path=run.trace_path,
            failure_category="New script failed its trial run",
        )
        collector = LogEvidenceCollector(self.artifacts_root)
        evidence = collector.collect(result, secrets)
        result.failing_step = evidence.failing_action or None
        result.root_cause_summary = (
            "The script did not load" if outcome == SCRIPT_ERROR else "The new script failed its first run"
        )
        pages = dom_context_from_harvest(
            harvest.read_harvest_file(self.artifacts_root / run_id), secrets,
            get_settings().object_repository.harvest_max_pages,
        )
        at_failure = failure_page(collector.failure_snapshot(result, secrets))
        if at_failure:
            pages["pages"].append(at_failure)
        feedback = clean(build_feedback(result), secret_patterns(project.id, test_case))
        reason = " ".join(error.split())[:MAX_REASON_CHARS] or f"The run ended with status {run.status}"
        return _Trial(outcome, reason, feedback, pages)

    @staticmethod
    def _secrets(project_id: UUID, test_case: TestCase) -> list:
        from backend.services.vault_service import VaultService

        secrets = harvest.values_from_test_data(test_case)
        try:
            secrets.extend(VaultService().get_credentials(str(project_id)))
        except Exception:
            logger.warning("Trial redaction could not load vault credentials: project_id=%s", project_id)
        return secrets

    # ----------------------------------------------------------- repair

    def _repaired(self, project, requirement, test_case: TestCase, trial: _Trial):
        """(script, provenance, "") for an edit that passed every gate, else (None, None, why)."""
        script = test_case.playwright_script
        try:
            masked = mask_datasets(script)
        except DatasetLoopError as exc:
            return None, None, f"the script can't be repaired safely: {exc}"
        repair = self._repair or ScriptRepairService(project_repo=self.repo)
        proposal = repair.propose(
            project.id, requirement, test_case, script, script, masked, trial.dom_context or {"pages": []},
            trial.feedback, agent="script_generator_agent",
        )
        if not proposal.script:
            return None, None, "the repair found no safe change"
        if proposal.issues:
            return None, None, f"the repair did not pass {len(proposal.issues)} check(s)"
        from backend.services.script_safety import require_safe_to_save

        try:
            require_safe_to_save(proposal.script)
        except ValueError:
            return None, None, "the repair did not pass the safety check"
        return proposal.script, proposal.provenance, ""

    # ----------------------------------------------------------- results

    @staticmethod
    def _validated(test_case: TestCase, attempts: int) -> None:
        set_result(test_case, ScriptValidationStatus.VALIDATED, attempts)
        record_activity(ACTIVITY_NAME, f'"{test_case.title}": the script passed its trial run')

    @staticmethod
    def _failed(test_case: TestCase, attempts: int, reason: str) -> None:
        set_result(test_case, ScriptValidationStatus.FAILED, attempts, f"Trial run failed: {reason}")
        record_activity(
            ACTIVITY_NAME, f'"{test_case.title}": the script failed its trial run · saved with the reason'
        )

    @staticmethod
    def _not_tried(test_case: TestCase, reason: str) -> None:
        set_result(test_case, ScriptValidationStatus.UNVERIFIED, reason=reason)
        record_activity(ACTIVITY_NAME, f'"{test_case.title}": {reason[0].lower()}{reason[1:]}')
