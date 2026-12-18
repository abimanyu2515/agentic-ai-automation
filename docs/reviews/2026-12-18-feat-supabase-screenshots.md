# Review, feat/supabase-screenshots, 2026-12-18

**Reviewed by**: Sonnet 5.5 (author on Opus)
**Scope**: 43 files, branch vs main (commit 36e5e51 against merge base 21ec25a), spec 0026 build plan task 5 only
**Verdict**: Approve with nits

## Summary
The change adds a `run_files` table, a storage layer with a local and a Supabase version, capture of run screenshots at the end of each test case, background upload, seven day expiry, and the file routes and run page messages. The design holds up well. Result saving comes before uploads, ids are fixed before the run so a second run cannot touch the first run's files, and errors never carry addresses or keys. I found no blocker and no major. The findings below are mostly things that will bite when tasks 6 to 8 arrive, plus a few small gaps. The 41 tests in `test_run_files.py` and `test_execution_agent.py` pass, as do the compliance and route audit tests.

I confirmed these by reading the code and by small checks. Where a finding is only a risk I say "suspected".

## Minor
### 🟡 A report fetch from storage holds the request's database session, `backend/services/run_file_service.py:236`
**Problem**: `screenshot_paths` reads rows through the request session (`list_for_run`), then calls `_fetch`, which streams each missing screenshot from Storage while that session, and its pooled connection, stays open. The file routes avoid this with `end_request_session()`, but the report routes do not. Suspected: it cannot happen today, because local copies are never removed yet.
**Why it matters**: The spec says no database session is held during a network call to Storage (spec 0022). Once task 8 removes local copies after 24 hours, every PDF or HTML report of an older run will fetch many files one by one over the internet with a connection held. With the Supabase pool limited to 10, a few reports at once can exhaust it.
**Suggested fix**: Read the rows first, end the request session, then fetch. Or run `_fetch` only outside any request session. Add a test that asserts no session is open while `storage.open` runs.

### 🟡 Local provider: removing local copies in task 8 would delete the only copy, `backend/services/file_storage.py:51`
**Problem**: With `STORAGE_PROVIDER=local`, `LocalFileStorage.upload` does nothing when the source is the target, so a `stored` row has its only copy in `data/run_files`. `LocalFileStorage.open` always raises `StorageObjectMissing`. The spec's rule for task 8 is "remove the local copy of every `stored` file after 24 hours". Applied as written, that deletes every file on the local provider and every screenshot then answers 404.
**Why it matters**: AC-22 says the local option must work the same way. The docstring knows this, but nothing enforces it, and there is no test that would catch it.
**Suggested fix**: When task 8 is built, skip local copy removal for `LocalFileStorage` (for example a `keeps_local_copy` flag on the storage), and add a test for it now so the rule is written down.

### 🟡 `on_item_done` is called without a guard, `backend/services/batch_queue_manager.py:262`
**Problem**: `capture_screenshots` never raises, but the callbacks around it (`keep_screenshots` in `backend/agents/execution_agent.py:240` and `backend/services/execution_service.py:608`) do work outside that safety, for example `artifacts["screenshots"][0]["path"]` and `Path(path)`. An exception there would stop the whole batch loop, losing the results of the remaining test cases. Suspected: today the artifact shape is fixed, so I could not make it fail.
**Why it matters**: AC-8 says storage work must never change a run's result. The comment in the spec says capture never raises, but the wiring does not keep that promise on its own.
**Suggested fix**: Wrap the callback call in the queue manager in a try and log the exception class only, or move the shaping code inside the service's guarded method.

### 🟡 Two runs of one test case through the real queues are not tested, `backend/tests/test_run_files.py`
**Problem**: AC-9 is tested on the service (`test_two_runs_of_one_test_case_keep_their_own_files`) and the graph path has one test, but nothing exercises the batch path in `ExecutionService` (the `on_item_done` capture, `result_ids`, and `queue_uploads` after save), nor `persist_graph_execution` ordering, nor `relink` through `_run_execution`. Confirmed by searching the tests for `on_item_done` and `persist_graph`.
**Why it matters**: These are the wiring points where AC-8 and AC-9 can break, and the tests would not notice.
**Suggested fix**: Add one batch test with two items of the same test case that checks both results keep their own rows, and one that checks uploads are queued only after the result is saved.

### 🟡 `relink` can fail silently on a repeated execution id, `backend/services/run_file_service.py:131`
**Problem**: `change_owner` updates `owner_id`. If the target id already has a file with the same kind and name (a run started again with the same execution id), the unique index rejects the update, the error is only logged, and the files stay under the old id. The new run's screenshot address then answers 404.
**Why it matters**: A confusing missing evidence case with only a warning in the log. Suspected, because I did not find a code path that reuses an execution id today.
**Suggested fix**: Decide what a repeated id means (replace or refuse) and handle the integrity error on purpose, with a test.

### 🟡 The files list hides old runs and treats every error as "not found", `frontend/lib/server/run-files.ts:23`
**Problem**: `savedScreenshotUrls` returns `null` for any non 200 answer, so a 403 or a 503 from FastAPI becomes "Execution not found" (404). It also only lists runs that have rows, so runs from before spec 0026 that still have screenshots on disk now list none, although the single file route still serves them through its `untracked` fallback. Confirmed by reading both paths.
**Why it matters**: A temporary backend outage looks like a missing run, and old runs lose their screenshot list in `/api/artifacts/{id}`.
**Suggested fix**: Pass the status through (503 stays 503). Decide whether pre 0026 runs matter. If they do, `/files` should list untracked files too. If they do not, say so in the docs.

## Nits
- ⚪ `frontend/lib/server/run-files.ts:17`, `encodeURIComponent('..')` returns `..`, so a file name of `..` makes the forwarded address resolve to the run detail address (checked with `new URL`). The caller already may view that run, so it is not a hole, but the file name should be refused if it is `.` or `..`.
- ⚪ `frontend/components/executions/run-page.tsx:223`, the file list query uses the default stale time, so a page left open past the 7 day mark shows "Evidence is not available" instead of "Removed after 7 days" until it refetches. A short `staleTime` or a refetch on image error would fix it.
- ⚪ `backend/main.py:3144`, `Cache-Control: private, max-age=300` means a removed or deleted screenshot can still show for 5 minutes in a browser that has it. The spec's AC-18 says "unreachable at once". Worth a line in `docs/api.md`.
- ⚪ `backend/services/run_file_service.py:112`, a capture again that turns a `stored` row into `skipped` (file now over the size limit) leaves the old object in Storage until expiry. Harmless, but not mentioned in the code.
- ⚪ `backend/services/run_file_service.py:203`, `local_copy` then `FileResponse` can race with the hourly check deleting the file between the two calls, giving a 500 instead of a 410. Small window.

## Strengths
- Ids are fixed before the run starts and files are copied as each test case ends. This is the right place for AC-9, and the same shape is used on the graph, batch, and workspace paths.
- The per file lock covers capture, upload, and expiry, with ordered lock taking in `expire_due`, so no deadlock and no "stored with old content" case.
- Upload threads are detached from the request session through `run_in_context`, and the file routes call `end_request_session()` before streaming.
- The Supabase storage class is careful: private bucket check, the 400 with `statusCode` quirk, no secrets in errors, byte range pass through, and a test that fails if any other module calls Supabase Storage.
- The Next.js side no longer reads old folders for finished runs and has a simple `reported` flag to decide where a run's files live.
- Tests in `test_run_files.py` cover expiry with a moved clock, failed delete retried by the next check, 410 before the hourly check, and cross project refusal.

## Test coverage
Good on the service layer, storage versions, routes, expiry, and the workspace webhook path. Gaps are the batch and graph wiring through the real queues (see the Minor finding above), no test for `relink` with a repeated id, and no test that checks the request session is closed while `_fetch` runs. Frontend tests cover the route forwarding and the note texts (`artifact-routes.test.ts`, `run-files.test.ts`).
