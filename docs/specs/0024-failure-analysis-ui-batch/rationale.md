# 0024. Rationale: failure analysis for UI and batch runs

Decision record for [index.md](index.md). `/develop` builds from the index; this file explains why.

## Context

> ⚠️ Premise note: the scope row (feature 10) and spec 0006 say UI and batch runs are saved without a failure category or root cause summary because they never run the analysis. The code says otherwise: both paths call `LogAnalysisService` through `ExecutionService._triage`. The real gaps are timing and refresh, not a missing call. The spec is framed around those gaps, and spec 0006's lines are corrected as part of the build (AC-18).

How it works today:

- **Batch runs** (`ExecutionService.start_batch_run`) analyse each failed item inline, inside the batch loop, before saving it. The saved run, its knowledge entry, and its report therefore have the analysis, but every failure holds the loop for one LLM call (plus provider retries and model rotation under spec 0003). A batch with many failures, or a slow provider, delays every later item's save, accessibility report, visual report, report compile, and Jira finish sync, and the release gates that read them.
- **UI runs** (the workspace `completed` webhook, `finalize_execution`) save the run first and analyse it in a FastAPI `BackgroundTasks` job after the response. The knowledge entry is queued and the report is compiled (via `emit_execution_completed`) right after the first save, before the analysis lands, and nothing queues or compiles them again. So the knowledge base and the report hold the error but not the root cause. The background job also reads the run, then saves the whole object back, which can overwrite fields another background job (accessibility, visual) saved in between.
- **Neither path** runs the `analysis` knowledge retrieval stage that graph runs get (spec 0006, AC-17), so their analyses never see past failures, defects, or locators.
- **Nothing records whether an analysis is pending.** A failed run with an empty category could be waiting, could be from before the analyser existed, or could have lost its job to a restart. The UI cannot tell these apart.

Forces: the team is small and runs a single FastAPI process with the JSON store by default and PostgreSQL optional; there is no job broker. Background work has caused database pool exhaustion before (fixed through spec 0022), so any new background worker must release its session. Spec 0016 keeps page derived text on the server, and the root cause summary can quote page text. The engineer wants a slow or failing LLM to never block or break a saved result (the scope row's done criterion).

## Options considered

### Option 1: Fix in place, keep the current shapes

Keep batch analysis inline; keep the webhook's `BackgroundTasks` job. Add the retrieval call to `_triage`, and at the end of `triage_saved_execution` queue the knowledge entry and compile the report again.

**Pros**:
- Smallest diff; no new component, no migration.
- The batch's first save already includes the analysis, so its batch report and Jira finish comment show the root cause.

**Cons**:
- Batches still wait on the LLM for every failure; adding retrieval makes each wait longer.
- `BackgroundTasks` has no concurrency limit, and chat started batches have no request to attach tasks to.
- The whole object save in the background job can still lose another writer's fields.
- No pending state, so the UI and restart recovery stay blind.

### Option 2: One in process analysis queue with a status field (chosen)

Both paths save the failed run as `pending`, then enqueue it on a process wide queue with a small fixed worker pool. A job runs retrieval, the analysis, a targeted save of the analysis fields only, and the refreshes (bug draft, knowledge, reports, Jira). A startup sweep queues again any `pending` run a restart left behind, within an age limit.

**Pros**:
- A slow LLM never delays a save or a batch; batches finish at runner speed.
- One code path for UI, batch, and recovery, with a hard cap on concurrent LLM calls and database sessions.
- The targeted save removes the lost update risk.
- The status field gives the UI an honest "running" state and lets recovery find stranded work.

**Cons**:
- New moving part (the queue) plus one migration and one new repository write.
- In memory: a crash loses in flight jobs; the sweep recovers young ones only.
- Batch report and Jira finish comment are produced before the analysis; the analysis reaches Jira as a second comment.

### Option 3: A durable job queue on a broker (Celery, RQ, or a database backed job table)

Store each analysis as a durable job, worked by separate worker processes.

**Pros**:
- Survives restarts and crashes with no sweep logic; retries and visibility come with the tool.
- Scales across processes and machines.

**Cons**:
- New infrastructure to run and monitor (a broker, worker processes), or a hand built job table with locking, for a single process app.
- Must work on both the JSON store and PostgreSQL; a broker adds a third state store.
- Far beyond the measured load (a few failures per batch, one process).

## Rationale

Option 2 removes the two real faults, the LLM blocking batches and the refresh happening before the analysis, with the smallest component that also fixes concurrency and gives the UI a truthful state. Option 1 leaves the batch blocking in place, which is exactly the "slow LLM never blocks the saved result" criterion the scope row sets, and keeps an unbounded background pool next to a history of pool exhaustion. Option 3 buys durability the app doesn't need yet: a single process, a JSON default store, and a startup sweep that recovers what a restart drops are enough. If the app later runs several workers or processes, the queue's `enqueue(project_id, execution_id)` interface is the seam to swap in a durable backend without touching the two paths.

The engineer chose each part of the shape: background analysis for batches (not inline, not after the whole batch), retrieval behind the existing `rag.workflow_retrieval_enabled` flag (one switch for graph and these paths, off until the recall eval passes), a shared queue with two workers, a status field instead of guessing from an empty category, a startup sweep limited to 24 hours so a long outage doesn't fire a burst of LLM calls, no automatic retry (LLMService already retries and rotates models, so another attempt mostly repeats the failure), a Jira comment with category and confidence only (spec 0016), a `batch_id` filter on the existing list route for the observer (no longer lived streams), and no requeue on a repeated webhook.

Decisions made in writing this spec (the engineer did not weigh in on these):

- **Queue implementation**: a `ThreadPoolExecutor` behind a small singleton with an in flight id set. Runner up: a hand rolled worker thread over `queue.Queue`; the executor gives the same result with less code. The singleton follows the knowledge indexer's `get_`/`set_` pattern so tests inject a synchronous fake.
- **Why a queue and not a semaphore** (raised by the cross check): `BackgroundTasks` for the webhook plus a daemon thread per batch, sharing a `threading.Semaphore(workers)`, would also cap concurrency with less code. The queue is kept because it is the one place for the in flight dedupe, the startup sweep's entry point, shutdown cancellation, and a single test seam (`set_failure_analysis_queue`). With a semaphore those four would be spread over three call sites.
- **Conditional write on `pending`** plus a final status guard in `save_execution_result` (added after the cross check): the targeted save alone protects other writers' fields from the analysis, but not the analysis from a stale whole object save by a deferred accessibility or visual job. The guard closes that, and the condition makes late or doubled jobs (sweep after a reload) harmless and keeps the Jira comment to one.
- **Targeted save** (`save_execution_analysis`) rather than read then save the whole run. Runner up: keep the whole object save and accept the race; rejected because accessibility and visual background jobs write the same run in the same window.
- **Retrieval call**: run `KnowledgeRetrievalAgent(stage="analysis")` on a minimal `WorkflowState`. Runner up: extract a retrieval service from the agent; more churn in spec 0006 code for no behavior gain.
- **Status written inside `LogAnalysisService.analyze`**, so graph runs get it too (AC-17). Runner up: set it only in the queue; that leaves graph runs with a null status and breaks the "null means old or passed" meaning.
- **Jira comment only on `done`**: a fallback category is a default, not a finding, and would mislead in Jira.
- **Repeat webhook guard carries the saved analysis fields** onto the new result, because `finalize_execution` builds a fresh object and would otherwise blank them on save.
- **Polling at 5 seconds with a 10 minute cap**: analyses typically take seconds to a minute; the cap stops a forgotten tab from polling forever.
- **Unknown `batch_id` returns an empty list, not 404**: the list route is a filter, and spec 0020's 404 rule is for reads that name one record.

Not chosen as part of this spec: a manual reanalysis action, a backfill of old runs, and the Jira finish sync for webhook runs. All are in the index Follow-up.
