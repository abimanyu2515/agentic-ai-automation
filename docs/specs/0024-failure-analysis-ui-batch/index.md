# 0024. Failure analysis for UI and batch runs: one background queue, knowledge retrieval, and refreshed outputs

**Date**: 2026-12-09
**Status**: In Progress

## Summary

Failed runs from the UI (the workspace webhook) and from batches already get an AI failure analysis, but it happens at the wrong moment: batches wait on the LLM before saving, and UI runs index their knowledge entry and build their report before the analysis lands, so both miss the root cause. This spec moves every UI and batch analysis onto one small background queue (a list of jobs worked through by two helper threads), adds the project knowledge lookup the graph already uses, and refreshes the knowledge entry, the reports, the bug draft, and a short Jira comment once the analysis is saved. A new `analysis_status` field lets the UI show "Analysis running" until the result arrives, and a startup sweep picks up any analysis a restart interrupted.

## Requirements

**User stories**:
- As a QA engineer, I want a failed UI or batch run to explain why it failed, so that I can tell a product bug from a flaky script without reading the logs myself.
- As a QA engineer running a batch, I want the batch to finish and save its results at runner speed, so that a slow LLM never holds up my results or my release gate.
- As a QA lead, I want the knowledge base and the reports to carry the failure analysis, so that later analyses, chat answers, and shared reports can use it.
- As a QA engineer, I want to see that an analysis is still running, so that an empty root cause doesn't look like a broken feature.

**Acceptance criteria**:
- **AC-1**: A failed or errored batch run is saved with `analysis_status = pending` before any analysis LLM call, and the batch loop moves on to the next item (save, accessibility, visual, report, Jira finish sync) without waiting for that analysis.
- **AC-2**: A failed or errored UI run (workspace `completed` webhook) is saved with `analysis_status = pending`, its analysis is queued on the shared queue (not FastAPI `BackgroundTasks`), and the webhook answers without waiting for it.
- **AC-3**: When `rag.workflow_retrieval_enabled` is on, each queued analysis first runs the `analysis` knowledge retrieval stage for that run and passes the retrieved context to `LogAnalysisService.analyze`. When it is off, no retrieval call is made and the analysis still runs. A retrieval problem ends as `skipped` retrieval and never stops the analysis.
- **AC-4**: A successful analysis saves the triage fields, `analysis_status = done`, and `analyzed_at`, writing only the analysis owned fields, and only while the stored status is still `pending` (a conditional write). Fields another writer saved on the same run meanwhile (accessibility, visual) are still there afterwards, and a later whole object save by another writer never puts a final status back to `pending` or null.
- **AC-5**: After the analysis is saved (status `done` or `fallback`), the run's `execution_failure` knowledge entry is queued again and its indexed text carries the category and root cause, and the run's HTML, JSON, and JUnit reports are compiled again, still holding the timeline and screenshots, and now showing the category and root cause. When the conditional write changed nothing, these refreshes are skipped. The first report of a `pending` run says "Analysis running" in its failure analysis section instead of an empty category.
- **AC-6**: A run whose analysis says Product Bug gets a bug report draft (with the retrieved context, as the graph does), and the draft's `bug_report_id`, `jira_bug_id`, and `jira_bug_url` are saved on the run.
- **AC-7**: After an analysis whose conditional write moved the run from `pending` to `done`, when the run's scenario has a linked Jira issue, exactly one Jira comment is posted, with the text `AI failure analysis: <category> (confidence <N>%). Full analysis in the QA platform.` (confidence as a whole percent, `n/a` when null; no link). The comment never contains the root cause summary, evidence, or any page text. No comment is posted for `fallback` or `skipped`, and a run analysed again never posts a second one. A Jira error is logged and never changes the run or its analysis.
- **AC-8**: When the analysis LLM call fails, the run keeps today's fallback fields (Test Environment Issue, suggest retry), gets `analysis_status = fallback` and `analyzed_at`, and is not retried. AC-5 still applies.
- **AC-9**: A run with a blocked script gets `analysis_status = skipped`, `analyzed_at`, and today's blocked root cause, set inline before its first save, with no LLM call. A passed or skipped run keeps `analysis_status` null (the passed branch of `analyze` never sets it).
- **AC-10**: A repeated `completed` webhook for a run already saved with any non null `analysis_status` queues nothing and keeps the saved analysis fields and status (the repeat never blanks them). The repeat still compiles the report and queues the knowledge entry as today (intended). A failed run whose saved copy has a null status is queued.
- **AC-11**: The queue runs at most `failure_analysis.workers` analyses at once (default 2), across UI runs, batches, and the startup sweep. Enqueuing an id already in flight does nothing and returns false. Each job runs under `run_in_context`, uses its own repository, rolls back and clears the session after any SQL error before its next step, and releases its database session when it ends, on success or error. App shutdown cancels queued jobs and does not wait for running ones.
- **AC-12**: At startup, after the knowledge service starts, a run still `pending` and younger than `failure_analysis.sweep_max_age_hours` (default 24, ages compared in UTC) is queued again, oldest first. An older one becomes `fallback` with `analyzed_at` now and the root cause "Analysis was interrupted by a restart and not run again.", and gets no Jira comment. The sweep runs in a background thread and never delays or fails startup; when the columns are missing (database not migrated) it logs once and stops. Running the sweep twice (reload, several workers) analyses each run once.
- **AC-13**: The execution details view shows an "Analysis running" badge while `analysis_status` is `pending`, polls the detail route every 5 seconds, and shows the category and root cause without a page reload once the status changes. A `fallback` run shows a "Fallback analysis" tag next to its category. Polling pauses while the tab is hidden, stops when the status is not `pending`, on a 401, 403, or 404, or when the view closes, keeps going on a 5xx, and after 10 minutes stops and replaces the badge with "Still running, refresh to check".
- **AC-14**: The execution history list shows an "Analysing" tag instead of an empty category for a `pending` row, and refreshes every 5 seconds while at least one visible row is `pending`, up to 10 minutes, updating only the rows that changed (scroll and open rows stay as they are). The same pause and stop rules as AC-13 apply.
- **AC-15**: The live batch observer's Completed message reads "Batch execution complete. N failure analyses still running." (singular for 1, no suffix for 0), a count taken when the event is sent. Each failed item shows "Analysing" until its analysis lands, matched by `test_case_id`, by polling the list route filtered by `batch_id` every 5 seconds until none is pending or 10 minutes pass, with the AC-13 pause and stop rules.
- **AC-16**: `GET /api/v1/projects/{project_id}/executions?batch_id=<uuid>` returns only that batch's runs in that project. A batch id from another project returns an empty list. A malformed id answers 422. The route keeps its current permission check.
- **AC-17**: Graph runs (single run, self healing reruns, chat) also set `analysis_status` and `analyzed_at`, through the same code in `LogAnalysisService`.
- **AC-18**: `docs/compliance/data-flow.md` records the Jira analysis comment and that analysis retrieval now runs for UI and batch failures. Spec 0006's stale lines about UI and batch runs are corrected. `test_compliance_docs.py` and `test_route_audit.py` pass.

## Decision

**Chosen option**: Option 2: one in process analysis queue with a status field.

Every UI and batch failure is saved first as `pending`, then analysed by a bounded in process queue that runs the knowledge retrieval stage, writes only the analysis fields, and refreshes knowledge, reports, bug draft, and Jira.

## Rationale

Reasoning and options: see [rationale.md](rationale.md).

## Feature design

**Data model sketch** (existing `ExecutionResult`, both stores; no new entity):

| Field | Type | Null | Notes |
|---|---|---|---|
| `analysis_status` | string enum `pending` · `done` · `fallback` · `skipped` | yes | null for passed and skipped runs and for runs saved before this change |
| `analyzed_at` | timestamp with time zone (UTC) | yes | set when the status leaves `pending` |

- PostgreSQL: one Alembic migration adds both columns nullable, as a plain `String(16)` (not a native PostgreSQL enum, which is hard to change later) and `DateTime(timezone=True)`, plus an index on `(analysis_status, executed_at)` for the startup sweep. Write it to be safe when the columns already exist, because the test run creates ORM tables in the dev database before Alembic (follow how earlier migrations check with the inspector). No backfill.
- JSON store: the keys simply appear on new and updated runs. The SQLite fallback picks up the columns through the spec 0019 schema sync; refresh `sqlite_schema_baseline.json` if its test asks.
- Add `AnalysisStatus` as a `str` enum in `backend/models/execution_result.py`.

**State transitions** (`analysis_status`, failed or errored runs only):
- (unsaved) → `pending`: the webhook or batch saves a failed run.
- (unsaved) → `skipped`: the run's script was blocked (inline `analyze`, no queue entry).
- `pending` → `done`: the LLM analysis succeeded.
- `pending` → `fallback`: the LLM call failed, or the startup sweep found it older than the limit.
- `pending` → `pending`: the startup sweep queues it again (still young).
- `done`, `fallback`, `skipped` are final for this feature. No route changes them.
- Graph runs go straight from null to `done`, `fallback`, or `skipped` inside `analyze` (they never sit in `pending`).

**Components**:

| Piece | Where | Owns |
|---|---|---|
| `FailureAnalysisQueue` | new `backend/services/failure_analysis_queue.py` | process wide singleton (`get_failure_analysis_queue()`, `set_failure_analysis_queue()` for tests, like the knowledge indexer), created under a module lock. A `ThreadPoolExecutor` with `failure_analysis.workers` threads and an in flight set of execution ids guarded by the same lock. `enqueue(project_id, execution_id) -> bool` never raises, submits `run_in_context(job)`, and returns false when the id is already in flight. An id leaves the set in the job's `finally`. `shutdown()` calls `executor.shutdown(wait=False, cancel_futures=True)` and is called from the app's shutdown hook |
| Job body | `FailureAnalysisQueue._run_job` (calls `ExecutionService` built on a fresh `get_project_repository()`, never a request's) | read the run and test case → retrieval (AC-3) → `analyze` → conditional targeted save → if it changed a row: bug draft and a second targeted save of the bug fields → knowledge queue → report compile → Jira comment. Each step in its own `try`, so one failure never skips the rest; after a SQLAlchemy error the step rolls back and clears the session before the next. `release_repository_session(repo)` (from `knowledge_indexer`) in `finally` |
| Retrieval | job body | builds a minimal `WorkflowState(project_id, execution_results=[result], generated_test_cases=[case])`, runs `KnowledgeRetrievalAgent(stage="analysis")`, takes `state.retrieved_context`; the same context goes to `draft_from_execution` |
| Status writer | `LogAnalysisService.analyze` | sets `analysis_status` and `analyzed_at` for failed, errored, and blocked runs on every path (AC-8, AC-9, AC-17); the passed and skipped branch leaves them untouched |
| Targeted save | new `save_execution_analysis(project_id, execution_id, fields: dict) -> bool` on both project repositories and every test fake | updates only the fields it is given, from the owned lists below, and only when the stored `analysis_status` is `pending`; returns false when the run is gone or no longer `pending`. A second method, `save_execution_bug_fields(project_id, execution_id, fields) -> bool`, writes the bug fields with no status condition; the job calls it only after its own conditional write succeeded |
| Guard on the whole object save | `save_execution_result` on both repositories | when the stored `analysis_status` is final (`done`, `fallback`, `skipped`) and the incoming one is null or `pending`, keep the stored analysis owned fields (and stored bug fields when the incoming ones are null). This stops a stale copy from an accessibility or visual background save from undoing the analysis |
| Report refresh | job body | reads the run back, rebuilds `_raw_payload` from the stored `timeline` and `screenshots` (logs and console are not stored, so the refreshed report omits only those), and calls `ReportService.compile_reports_with_engine_selection` directly. It never calls `emit_execution_completed`, which would fire every other listener again |
| Startup sweep | `FailureAnalysisQueue.sweep_pending()`, started from `on_startup` after `knowledge_service.on_startup()`, in a daemon thread | uses a new repository read `get_pending_analysis_executions()` returning `(project_id, execution_id, executed_at)`, oldest first. The JSON store scans every project's runs (fine in the background thread). Ages compare after normalizing `executed_at` to UTC. Expiry uses the same conditional targeted save, so a double sweep is safe |
| Jira comment | new plain (not `async`) `sync_execution_analysis(project_id, scenario_id, execution_id)` in `jira_sync_service.py` | called directly from the worker thread, no `schedule` helper, no retries (one attempt, logged through `log_sync_event`). Uses `get_jira_client()` and `scenario.jira_issue_key`, takes `project_id` from the job instead of scanning projects |

**Analysis owned fields** (written by the first targeted save): `failure_category`, `root_cause_summary`, `trace_analysis`, `screenshot_findings`, `suggest_retry`, `retest_pending_candidate`, `failing_step`, `evidence`, `confidence`, `flaky_score`, `frontend_error_detected`, `frontend_error_details`, `run_history_summary`, `ai_provenance["analysis"]` (merged into the stored map, never replacing other keys), `analysis_status`, `analyzed_at`.

**Bug fields** (written by the second targeted save, after `draft_from_execution`, which only sets them in memory and leaves saving to its caller): `bug_report_id`, `jira_bug_id`, `jira_bug_url`.

**Path changes**:
- **Batch** (`ExecutionService.start_batch_run`): drop the inline `_triage` call. A blocked item still goes through `analysis_service.analyze` inline before its save (no LLM call, it fills the blocked root cause and `skipped`). Any other failed or errored item is built with `analysis_status = pending`, saved, and, after the existing per item steps (accessibility, visual, report, Jira finish sync), enqueued. Replace the "Analysing failure logs" and "Triage complete" events with "Failure analysis queued for <title>". The final event reads "Batch execution complete." and, when N > 0, " N failure analyses still running." (singular for 1). N counts this batch's enqueued ids still in the queue's in flight set at that moment; blocked items are never counted.
- **Webhook** (`ExecutionService.finalize_execution`): read the saved copy once (it already reads it for `batch_id`). If the saved copy has a non null `analysis_status`, copy its analysis owned fields and bug fields onto the new result and enqueue nothing (AC-10). Otherwise a blocked run is analysed inline as in the batch, and any other failed run is saved `pending` and enqueued at the very end of `finalize_execution`, after `apply_accessibility`, `apply_visual`, and the event are scheduled. Deferred accessibility and visual saves can still land after the job; the guard on `save_execution_result` keeps the analysis safe from them. Both the `BackgroundTasks` branch and the inline `_triage` branch go away; `triage_saved_execution` is removed.
- **Reports**: the report renderer shows "Analysis running" in the failure analysis section when `analysis_status` is `pending`.
- **Graph** (`ExecutionAnalysisAgent`): unchanged apart from the status fields `analyze` now sets.

**API surface**:

| Endpoint | Method | Key inputs | Key outputs | Auth | Key errors |
|---|---|---|---|---|---|
| `/api/v1/projects/{project_id}/executions` | GET | `batch_id`: UUID, optional query | list of `ExecutionResult`, now with `analysis_status`, `analyzed_at`; filtered to the batch when given (via `get_execution_results_for_batch`) | existing `workspace_or_project_permission("Executions", "view")` | 401, 403, 422 malformed `batch_id` |
| `/api/v1/projects/{project_id}/executions/{execution_id}` | GET | unchanged | `execution` object gains `analysis_status`, `analyzed_at` in its `include` set | existing `require_project_permission("Executions", "view")` | 401, 403, 404 |
| `/api/v1/projects/{project_id}/executions/webhook` (the existing `completed` event) | POST | unchanged | unchanged | existing webhook secret | unchanged |

No new write route. No manual "run analysis again" route (out of scope).

**Value sourcing**:

| Action | Value produced / displayed | Source |
|---|---|---|
| Save failed run (both paths) | `analysis_status = pending` | derived: run status failed or error and not blocked |
| Save failed run | `skipped` | derived: `failure_category == BLOCKED_SCRIPT` (batch item `script_blocked`) |
| Queue job | project id, execution id | the saving path's `project_id` and `result.id` |
| Queue job | test case context | `repo.get_test_case(result.test_case_id)`; none when missing (analysis still runs) |
| Retrieval on or off | flag | `rag.workflow_retrieval_enabled` setting (spec 0006) |
| Retrieval | retrieved context | `KnowledgeRetrievalAgent(stage="analysis")` output, `state.retrieved_context` |
| Analysis | triage fields | `LogAnalysisService.analyze` (LLM role `analysis`, spec 0003) or its fallback |
| Analysis | `analyzed_at` | server UTC clock when `analyze` returns |
| Repeat webhook check | saved status | `repo.get_execution_result(project_id, exec_id).analysis_status` |
| Knowledge refresh | entry text | `queue_knowledge_source(project_id, "execution_failure", id)`; the formatter reads the saved category and summary (spec 0006) |
| Report refresh | report content | `ReportService.compile_reports_with_engine_selection(project_id, saved_result)` with the run read back after the targeted save |
| Report refresh | timeline and screenshots | `_raw_payload` rebuilt from the stored `timeline` and `screenshots` columns |
| Bug draft | bug fields | `draft_from_execution(project_id, result, case, retrieved_context)`, saved by `save_execution_bug_fields` |
| Analysis evidence | report, error context, trace text | `LogEvidenceCollector` reads the artifact files at the stored paths when the job starts (it does not use `_raw_payload`) |
| Jira comment | issue key | `scenario.jira_issue_key` via `test_case.scenario_id`; no key → no comment |
| Jira comment | category, confidence | the saved `failure_category`, `confidence` (shown as a whole percent, "n/a" when null) |
| Startup sweep | candidate runs | `get_pending_analysis_executions()` across all projects |
| Startup sweep | age limit | `failure_analysis.sweep_max_age_hours` compared with `executed_at` |
| Batch Completed message | N still running | snapshot when the event is sent: this batch's enqueued ids still in the queue's in flight set |
| UI badge and polling | status | `analysis_status` from the detail route or list route |
| UI polling | interval and cap | fixed in the frontend: 5 s, 10 minutes |
| Observer polling | batch id | the `BATCH-<batch_id>` route the observer already carries (spec 0012, `frontend/js/app.js`) |
| Observer item match | which item a row belongs to | `test_case_id` of each list row against the observer's item |
| List with `batch_id` | rows and order | `get_execution_results_for_batch(project_id, batch_id)`, newest first like the unfiltered list, no limit (a batch is bounded) |
| Display labels | badge text | `pending` → "Analysing" (list, observer) or "Analysis running" (details); `fallback` → "Fallback analysis"; `done`, `skipped`, null → no tag |

**Key invariants**:
- A failed UI or batch run is always saved before its analysis starts. The analysis can only add to a saved run, never decide whether it is saved.
- The queue writes only through `save_execution_analysis` (conditional on `pending`) and `save_execution_bug_fields`; it never calls `save_execution_result`.
- A final `analysis_status` (`done`, `fallback`, `skipped`) is never reset to null or `pending`: not by a webhook repeat, not by a stale whole object save (the guard in `save_execution_result`).
- Each run is analysed and refreshed, and gets a Jira comment, at most once: only the job whose conditional write changed the row runs the refreshes.
- No job raises out of the queue. Every step logs its own failure and the job continues to the next step.
- Jobs take ids only, never ORM objects from a request, and run under `run_in_context` (`backend/services/AGENTS.md`).
- Every job ends with `release_repository_session(repo)` (from `knowledge_indexer`) (spec 0022; see the pool exhaustion history).
- The Jira comment carries category and confidence only (spec 0016: page text stays on the server).
- Run status (passed, failed, error) is never changed by anything in this feature.

**Security model**:
- No new write route. Reads keep their current checks (spec 0020); the `batch_id` filter runs inside the already authorized project, and `get_execution_results_for_batch` filters by project, so another project's batch returns nothing.
- `batch_id` is typed `UUID | None` in the route, so a bad value answers 422 before any work (backend `AGENTS.md`).
- The analysis prompt keeps today's credential redaction (`_secrets`) and LLM guardrails (spec 0016). Retrieval reads only the run's own project knowledge base.
- Compliance: the new outbound content is the Jira comment (category and confidence). The analysis LLM provider and RAGFlow are already listed; they now see UI and batch failures as graph failures already do. No new retention.

**Configuration required** (`backend/config/default_config.yaml`, with env overrides through the existing settings loader):
- `failure_analysis.workers` (`FAILURE_ANALYSIS_WORKERS`): queue worker threads, default 2, minimum 1.
- `failure_analysis.sweep_max_age_hours` (`FAILURE_ANALYSIS_SWEEP_MAX_AGE_HOURS`): startup sweep age limit, default 24.
- `failure_analysis.llm_timeout_seconds` (`FAILURE_ANALYSIS_LLM_TIMEOUT_SECONDS`): how long one analysis LLM call may take, default 60, above 0 (added 2026-12-23, spec 0029 AC-7 amendment). A call that times out leaves the run a `Test Environment Issue`.

**Observability**:
- Log at INFO: `Failure analysis queued: execution_id=… queue_depth=…`, `started`, and `finished: status=… seconds=…`. WARNING for each step that fails inside a job, with the step name and execution id, never the root cause text.
- Startup sweep logs one line: requeued count and expired count.

**Critical test scenarios**:
- Happy path, UI: webhook posts a failed run with a stub LLM → response returns with the run `pending` → the queue finishes → run is `done` with category, the refreshed knowledge entry text contains the root cause, the recompiled HTML still has the timeline and now the category. Verifies **AC-2**, **AC-4**, **AC-5**.
- Batch speed: a 3 item batch where the stub LLM blocks until released → all 3 runs are saved `pending` and the batch emits "Batch execution complete. 3 failure analyses still running." while the LLM is still blocked. Verifies **AC-1**, **AC-15**.
- Lost update guards: while the job runs, another writer sets an accessibility field → still set after the job; after the job, a stale whole object save with `analysis_status = pending` → stored status stays `done` with its category. Verifies **AC-4**.
- Bug draft: Product Bug analysis → `bug_report_id` is stored on the run after the job. Verifies **AC-6**.
- Late duplicate: the conditional write returns false (status already final) → no report compile, no knowledge queue, no Jira comment. Verifies **AC-5**, **AC-7**.
- Blocked batch item → saved `skipped` with the blocked root cause, stub LLM not called, nothing enqueued. Verifies **AC-9**.
- LLM failure: stub raises → `fallback`, no second call, no Jira comment, knowledge and report still refreshed. Verifies **AC-8**, **AC-7**.
- Retrieval flag: on → stub retrieval agent called once with stage `analysis` and its context reaches `analyze`; off → not called. Verifies **AC-3**.
- Repeat webhook: second `completed` for a `done` run → no enqueue, category unchanged. Verifies **AC-10**.
- Concurrency: 6 jobs, 2 workers, a stub LLM that counts concurrent calls → never more than 2; enqueuing the same id twice runs it once; the session release stub is called once per job. Verifies **AC-11**.
- Startup sweep: one pending run 1 hour old, one 30 hours old → the first is queued, the second is `fallback` with the restart note; running the sweep twice analyses the first once; a repository raising "column missing" → one log line, startup continues. Verifies **AC-12**.
- Shutdown: queue `shutdown()` with a blocked job returns at once and cancels queued jobs. Verifies **AC-11**.
- Jira: `done` run with linked scenario → one comment with category and confidence and no summary text; Jira client raising → run unchanged. Verifies **AC-7**.
- Auth: list route with another project's `batch_id` → empty list; malformed → 422; anonymous → 401. Verifies **AC-16**.
- Graph run: `ExecutionAnalysisAgent` on a failed result → `done` and `analyzed_at` set. Verifies **AC-17**.
- Browser: execution details shows the badge, then the category without reload (stubbed slow LLM). Verifies **AC-13**, **AC-14**.

## Build plan

Tracer Bullet: the first slice carries one UI failure all the way from webhook to queue to status to the details view; later slices thicken it.

1. [x] Thin thread, UI path end to end: `AnalysisStatus` enum and the two fields on `ExecutionResult`, the migration with the sweep index, both repository mappings, `save_execution_analysis` and `save_execution_bug_fields` on both stores and every fake repository the tests use, and the final status guard in `save_execution_result`; `LogAnalysisService.analyze` sets status and `analyzed_at`; `FailureAnalysisQueue` with config, lock, in flight set, `run_in_context`, session release, shutdown hook, and the job body (analyze, conditional save, bug draft and bug fields save, knowledge queue, report compile with rebuilt payload); `finalize_execution` analyses blocked runs inline, saves `pending`, and enqueues at its end instead of `BackgroundTasks`; report renderer "Analysis running"; detail route exposes the two fields; execution details badge, fallback tag, and polling. Satisfies **AC-2**, **AC-4**, **AC-5**, **AC-6**, **AC-8**, **AC-9**, **AC-11**, **AC-13**, **AC-17**.
2. [x] Batch path: remove the inline `_triage`, analyse blocked items inline, save `pending`, enqueue after the per item steps, new events and Completed message; `batch_id` query filter on the list route; history list tag and observer per item tag with polling. Satisfies **AC-1**, **AC-14**, **AC-15**, **AC-16**.
3. [x] Knowledge retrieval in the job, behind `rag.workflow_retrieval_enabled`. Satisfies **AC-3**.
4. [x] Resilience: repeat webhook guard in `finalize_execution` (carry saved analysis fields, no enqueue); `get_pending_analysis_executions` on both stores and the startup sweep thread. Satisfies **AC-10**, **AC-12**.
5. [x] Jira analysis comment (`sync_execution_analysis`) called from the job on `done`; update `docs/compliance/data-flow.md` (and `system-description.md` where it describes failure analysis); correct spec 0006 lines on UI and batch runs and tick its Follow-up; update the `ExecutionAnalysisAgent` docstring and `docs/agents.md`. Satisfies **AC-7**, **AC-18**.
6. [x] Tests per the critical scenarios above (pytest with a stub LLM, fake queue executor, and fake Jira client; one Playwright check for the badge). Satisfies **AC-1** to **AC-18**.

## Consequences

**Positive**:
- A slow or failing LLM can no longer delay a batch or a saved result; batches finish at runner speed.
- Knowledge entries and reports for UI and batch failures carry the root cause, so spec 0006's retrieval and chat get better context over time.
- One analysis code path for UI, batch, and restart recovery, with a hard cap on concurrent LLM calls and database sessions.
- The UI can tell "still running" from "never analysed" from "LLM failed".

**Negative / tradeoffs**:
- The batch HTML report, accessibility gate, and Jira finish comment are produced before the analysis lands; the root cause shows up only in the recompiled report and the follow up Jira comment. A Jira issue now gets two comments for a failed batch run.
- The queue lives in memory. A restart loses in flight work; the sweep recovers it, but runs older than 24 hours end as `fallback` without a real analysis.
- Analysis owned fields now have two writers (`save_execution_result` for first saves and graph runs, `save_execution_analysis` for the queue) plus a guard in `save_execution_result`. Adding a triage field later means updating the owned field list in all three places.
- A queued analysis reads whatever artifact files are at the stored paths when it starts. If the same test case runs again first and replaces them, the analysis sees the newer files; a missing file logs a warning and the analysis runs on what remains.
- A refreshed report rebuilds only the stored timeline and screenshots; the raw runner logs and console lines that the first compile had are not stored, so the refreshed report leaves them out.
- With retrieval on, each failure costs the retrieval grading calls plus the analysis call.
- Polling adds a request every 5 seconds per open view while analyses run.

**Neutral**:
- One nullable migration, no backfill; old runs keep a null status and show no badge.
- `triage_saved_execution` and the `BackgroundTasks` branch of `finalize_execution` are removed.
- Webhook runs still get no Jira finish sync (only the new analysis comment); that gap predates this spec.

## Follow-up

- [ ] Consider a manual "Run analysis again" action for `fallback` runs (needs a write route and permission).
- [ ] Consider a backfill script that analyses recent old runs with a null status, if the knowledge base needs them.
- [ ] The workspace webhook path has never called `sync_execution_finished`; decide whether UI runs should get the Jira finish sync too.
- [ ] Clean up the stack trace `print` calls in `report_service._on_execution_completed`; they will run more often once reports are recompiled per analysis.
- [x] At build time, confirm how `queue_knowledge_source` treats a second entry for the same run while the first is still indexing. If it drops the second as a duplicate, make the refresh replace or follow it, so AC-5's root cause reaches the index. (Checked 2026-12-09: `KnowledgeIndexer.enqueue_source` never dedupes; each job reads the run when it executes and changed content replaces the remote document, so the refresh reaches the index.)
- [ ] `/sync`: add the queue and `save_execution_analysis` rule to `backend/AGENTS.md` and `backend/services/AGENTS.md`.
