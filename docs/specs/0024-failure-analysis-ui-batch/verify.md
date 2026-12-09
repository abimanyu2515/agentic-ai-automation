# Verify: Failure analysis for UI and batch runs · spec 0024 · 2026-12-09
_Steps derived from spec 0024 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

Setup:
- Run `alembic upgrade head` (PostgreSQL) or start on the JSON store, then start the backend.
- One project with a few approved test cases that have scripts, at least two of them made to fail (for example a wrong expected text), and one scenario linked to a Jira issue (or leave `JIRA_*` unset for mock mode).
- To see the pending state, point the `analysis` LLM role at a slow or unreachable model for one pass, then back at a working one.
- Run once with `rag.workflow_retrieval_enabled` off and once on (with a project knowledge base).

## UI / manual
- [ ] Run a failing test case from the UI (workspace) → execution details shows "Analysis running", then the category and root cause appear without a reload → AC-2, AC-13
- [ ] Open the execution history while an analysis runs → the row shows "Analysing", then its category → AC-14
- [ ] Start a batch of 3 with 2 failing (Run Selected on Backend) → the observer says Completed with "2 failure analyses still running"; each failed item shows "Analysing" until its category lands → AC-1, AC-15
- [ ] Open a finished failed run's HTML report → the failure analysis section shows the category and root cause → AC-5
- [ ] A Product Bug analysis → a bug report draft appears under Bug Reports → AC-6
- [ ] The linked Jira issue → one extra comment with category and confidence and "Full analysis in the QA platform", no root cause text → AC-7
- [ ] With the analysis LLM unreachable → the run ends "Test Environment Issue" with the badge gone; no Jira analysis comment → AC-8
- [ ] Tab to the badge and tags → each is announced with its text

## Commands
- [ ] `pytest -q backend/tests/test_failure_analysis_queue.py backend/tests/test_execution_service.py backend/tests/test_log_analysis.py` → all pass → AC-1 to AC-12, AC-16, AC-17
- [ ] With the backend running (`uvicorn backend.main:app --port 8000`), from `backend/`: `ANALYSIS_BASE_URL=http://127.0.0.1:8000 npx playwright test e2e/failure-analysis.spec.ts --project=chromium` → 2 passed (details badge then analysis without a reload; history "Analysing" then the category in place) → AC-13, AC-14
- [ ] `pytest -q backend/tests/test_route_audit.py backend/tests/test_compliance_docs.py` → pass → AC-16, AC-18
- [ ] `GET /projects/<id>/executions?batch_id=<batch>` → only that batch's runs, each with `analysis_status`; with another project's batch id → `[]`; with `batch_id=abc` → 422 → AC-16
- [ ] Post the same failed `completed` webhook twice → the log shows one "Failure analysis queued" line; the category is unchanged after the second → AC-10
- [ ] Queue 6 failures with `FAILURE_ANALYSIS_WORKERS=2` → logs never show more than 2 analyses started and not finished → AC-11
- [ ] Set one run's `analysis_status` to `pending` with `executed_at` 1 hour ago and another 30 hours ago, restart → the first is analysed, the second is `fallback` with the restart note; startup is not delayed → AC-12
- [ ] With retrieval on → the log shows a retrieval stage `analysis` line before each analysis; off → none → AC-3
- [ ] While an analysis runs, write an accessibility report for the same run → after the analysis both are saved → AC-4
- [ ] Run a single test case through the graph (Run with self healing) and fail it → `analysis_status` is `done` → AC-17
- [ ] Fail a UI run with accessibility scanning on, let the analysis finish, then let the deferred accessibility save land → the run is still `done` with its category → AC-4
- [ ] Open a refreshed report → the timeline and screenshots are still there next to the root cause → AC-5
- [ ] Stop the backend while an analysis is queued → it stops without waiting for the LLM → AC-11
- [ ] A batch with a blocked script → its run has `analysis_status` `skipped` and no LLM call logged → AC-9

## Value sources (added by /develop, 2026-12-09)
- [ ] A run whose analysis LLM failed → the history row shows its category plus a "Fallback analysis" tag, and so does the details view → AC-8, AC-13
- [ ] Open the Triage modal of a run still `pending` → its category reads "Analysis running", not "N/A" → AC-13
- [ ] Keep a details view open on a `pending` run for 10 minutes with the analysis LLM unreachable → the badge changes to "Still running, refresh to check" and polling stops → AC-13
- [ ] A `done` run whose saved `confidence` is null → the Jira comment reads "confidence n/a"; with 0.856 it reads "86%" → AC-7
- [ ] `GET /projects/<id>/executions?batch_id=<batch>` on a batch of 3 → rows come back newest first, like the unfiltered list → AC-16
- [ ] Set a `pending` run's `executed_at` to 23 hours ago in a non UTC offset (for example `+05:30`), restart → it is queued, not expired, because ages compare in UTC → AC-12

## Completed message on screen (added by /develop, 2026-12-09)
- [ ] Run a batch with one failing item → under the progress bar the observer shows "Batch execution complete. 1 failure analysis still running." as visible text (`#obs-batch-completed`, `role="status"`), not only in the hidden log card → AC-15
