"""Background golden scoring runs (spec 0023, AC-15, AC-16, AC-19).

A run judges a list of test cases against the golden snapshot read once when
it started, saving each score as it lands so the page can poll and fill the
column in. Modelled on `script_generation_jobs.py`.

At most one run per project is running in this process: the check and the
registration happen under one lock, and the worker frees the slot in a
`finally`, so a run that ends `failed` never blocks the next start. The worker
gets ids and plain values only, runs through `run_in_context`, and each repository
call opens its own short session (spec 0022).

Jobs live in memory. A backend restart loses a running job (saved scores
stay), and polling then answers 404. Finished jobs stay readable for an hour.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional
from uuid import UUID, uuid4

from backend.models.golden import GoldenTestCase
from backend.models.test_case import TestCase
from backend.services.llm_context import run_in_context

logger = logging.getLogger(__name__)

RUNNING = "running"
COMPLETED = "completed"
FAILED = "failed"

FINISHED_JOB_TTL_SECONDS = 3600

LoadTestCase = Callable[[UUID], Optional[TestCase]]


@dataclass
class GoldenScoringJob:
    id: UUID
    project_id: UUID
    test_case_ids: list[UUID]
    golden_cases: list[GoldenTestCase]
    fingerprint: str
    status: str = RUNNING
    done: int = 0
    failures: list[dict] = field(default_factory=list)
    error: str = ""
    started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None

    @property
    def total(self) -> int:
        return len(self.test_case_ids)

    def view(self) -> dict:
        return {
            "run_id": str(self.id),
            "status": self.status,
            "total": self.total,
            "done": self.done,
            "failed_count": len(self.failures),
            "failures": list(self.failures),
        }


class RunAlreadyGoing(Exception):
    def __init__(self, run_id: UUID):
        super().__init__(f"A scoring run is already going: {run_id}")
        self.run_id = run_id


class NoGoldenCases(Exception):
    def __init__(self):
        super().__init__("project has no golden cases")


class GoldenScoringJobs:
    def __init__(self, scoring=None, load_test_case: LoadTestCase | None = None,
                 finished_ttl_seconds: float = FINISHED_JOB_TTL_SECONDS):
        self._scoring = scoring
        self._load_test_case = load_test_case
        self._finished_ttl_seconds = finished_ttl_seconds
        self._jobs: dict[UUID, GoldenScoringJob] = {}
        self._running: dict[UUID, UUID] = {}  # project id -> running job id
        self._lock = threading.Lock()

    @property
    def scoring(self):
        if self._scoring is None:
            from backend.services.golden_scoring_service import GoldenScoringService

            self._scoring = GoldenScoringService()
        return self._scoring

    def running_job(self, project_id: UUID) -> Optional[GoldenScoringJob]:
        with self._lock:
            self._prune()
            job_id = self._running.get(project_id)
            return self._jobs.get(job_id) if job_id else None

    def start(
        self,
        project_id: UUID,
        test_case_ids: list[UUID],
        golden_cases: list[GoldenTestCase],
        fingerprint: str,
        before_start: Callable[[GoldenScoringJob], None] | None = None,
    ) -> GoldenScoringJob:
        """Register and start a run. Raises `RunAlreadyGoing` when the project
        has one. `before_start` (the audit entry, AC-25) runs after the check
        and before any thread starts; if it raises, nothing is started."""
        with self._lock:
            self._prune()
            running = self._running.get(project_id)
            if running is not None:
                raise RunAlreadyGoing(running)
            job = GoldenScoringJob(
                id=uuid4(),
                project_id=project_id,
                test_case_ids=list(test_case_ids),
                golden_cases=[case.model_copy(deep=True) for case in golden_cases],
                fingerprint=fingerprint,
            )
            if before_start is not None:
                before_start(job)
            self._jobs[job.id] = job
            if not job.test_case_ids:
                job.status, job.finished_at = COMPLETED, time.time()
                return job
            self._running[project_id] = job.id
        try:
            threading.Thread(
                target=run_in_context(self._run), args=(job,), name=f"golden-scoring-{job.id}", daemon=True
            ).start()
        except Exception:
            with self._lock:
                self._running.pop(project_id, None)
                job.status, job.error, job.finished_at = FAILED, "could not start", time.time()
            raise
        return job

    def start_run(
        self,
        project_id: UUID,
        test_cases: list[TestCase],
        rescore_all: bool = False,
        before_start: Callable[[GoldenScoringJob], None] | None = None,
    ) -> GoldenScoringJob:
        """AC-15: reads the golden set and its fingerprint once, picks the
        test cases to score, and starts the run. Raises `NoGoldenCases` (AC-2)
        or `RunAlreadyGoing` (AC-16)."""
        from backend.models.golden import golden_set_fingerprint

        cases = self.scoring.repo.list_cases(project_id)
        if not cases:
            raise NoGoldenCases()
        if self.running_job(project_id) is not None:
            raise RunAlreadyGoing(self.running_job(project_id).id)
        fingerprint = golden_set_fingerprint(cases)
        ids = self.scoring.needs_scoring(project_id, test_cases, fingerprint, rescore_all)
        return self.start(project_id, ids, cases, fingerprint, before_start=before_start)

    def get(self, project_id: UUID, job_id: UUID) -> Optional[GoldenScoringJob]:
        """The job, or None when it is unknown, expired, or another project's."""
        with self._lock:
            self._prune()
            job = self._jobs.get(job_id)
        if job is None or job.project_id != project_id:
            return None
        return job

    def _run(self, job: GoldenScoringJob) -> None:
        logger.info("Golden scoring run started: run_id=%s project_id=%s total=%s", job.id, job.project_id, job.total)
        try:
            load = self._load_test_case or _default_loader
            for test_case_id in job.test_case_ids:
                error = None
                try:
                    test_case = load(test_case_id)
                    if test_case is None:
                        error = "test case not found"
                    else:
                        score = self.scoring.score_test_case(
                            job.project_id, test_case, job.golden_cases, job.fingerprint
                        )
                        self.scoring.repo.save_score(score)
                except Exception as exc:
                    # AC-19: the case keeps its previous score; the run carries on.
                    error = str(exc) or type(exc).__name__
                with self._lock:
                    job.done += 1
                    if error is not None:
                        job.failures.append({"test_case_id": str(test_case_id), "error": error[:500]})
            with self._lock:
                job.status = COMPLETED
        except Exception as exc:
            logger.exception("Golden scoring run failed: run_id=%s", job.id)
            with self._lock:
                job.status, job.error = FAILED, str(exc)
        finally:
            with self._lock:
                job.finished_at = time.time()
                if self._running.get(job.project_id) == job.id:
                    del self._running[job.project_id]
        logger.info(
            "Golden scoring run finished: run_id=%s status=%s done=%s failed=%s",
            job.id, job.status, job.done, len(job.failures),
        )

    def _prune(self) -> None:
        cutoff = time.time() - self._finished_ttl_seconds
        for job_id in [
            job_id for job_id, job in self._jobs.items()
            if job.finished_at is not None and job.finished_at < cutoff
        ]:
            del self._jobs[job_id]


def _default_loader(test_case_id: UUID) -> Optional[TestCase]:
    from backend.repository.project_repository import get_project_repository

    return get_project_repository().get_test_case(test_case_id)


_jobs: GoldenScoringJobs | None = None
_jobs_lock = threading.Lock()


def get_golden_scoring_jobs() -> GoldenScoringJobs:
    global _jobs
    with _jobs_lock:
        if _jobs is None:
            _jobs = GoldenScoringJobs()
        return _jobs


def set_golden_scoring_jobs(jobs: GoldenScoringJobs | None) -> None:
    global _jobs
    with _jobs_lock:
        _jobs = jobs
