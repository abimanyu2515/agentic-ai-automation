# Review, spec 0026 Supabase database and storage (merged on main), 2026-12-21

**Reviewed by**: Sonnet 5.5 (author on Opus)
**Scope**: 136 files, range `8c90cc0^..HEAD` (12 commits, already merged), `data/professional_reports` excluded
**Verdict**: Changes requested

## Summary
The change moves the app to a Supabase database and adds a run file service: capture, background upload, 7 day expiry, space limit, local copy cleanup, baselines that never expire, and a storage card. The design is careful. Results are saved before uploads, ids are fixed before a run, secrets stay out of errors, and the connection helper handles both drivers. I found no blocker. There are three majors: a pending upload can stall until a restart, two delete paths skip the run file expiry (AC-18), and the failed run delete expires files of runs that are not deleted on PostgreSQL. I ran `test_run_file_cleanup.py`, `test_supabase_database.py`, `test_route_audit.py` and `test_compliance_docs.py`: 100 passed. I did not run the frontend tests or touch live Supabase.

The two earlier reviews (tasks 5 and 6) had no blockers or majors, only minors. Status of those minors is at the end.

## Major
### 🟠 A pending upload can stall until the next restart, `backend/services/run_file_service.py:245`
**Problem**: `upload()` only catches `StorageUnavailable` and `OSError` around the storage call. Anything else escapes: a database error in `repo.get` or `mark_stored` (line 268, after a good upload), and a failed delete inside `_make_room` (line 253, which calls `free_space` and `storage.delete`). The worker (`run_file_worker.py:366`) only logs the exception class. No attempt is recorded, no retry timer is set, and the row stays `pending`. The hourly check does not help: `run_cleanup` calls `retry_uploads()` without `with_pending`, so it only requeues `failed` and `skipped` rows (`run_file_worker.py:406`, `run_file_service.py:271`). Only a restart queues `pending` rows.
**Why it matters**: AC-11 wants a failed upload tried again with growing waits. The database and storage are both on Supabase, so one outage hits both calls at once, and every file captured during it can sit `pending` for as long as the backend stays up. The files stay served from the local copy, so nothing is lost, but they are never uploaded, local copies are never removed for them (only `stored` rows), and the card shows a growing "Waiting to upload" count with no explanation.
**Suggested fix**: Treat any exception in `upload()` as a failed attempt (record it, return a wait). Also let the hourly check requeue `pending` rows that have no job in flight, for example rows older than the longest wait. Add a test where `repo.get` or `storage.delete` raises.

### 🟠 Two delete paths skip the run file expiry (AC-18), `backend/services/chat_actions.py:1019`
**Problem**: AC-18 says deleting a run or project makes its files unreachable at once and deletes them at the next check. The expiry was added to `ProjectService.delete_execution`, `delete_failed_executions` and `delete_project` only. The chat assistant calls `self.repo.delete_execution(...)` directly (`chat_actions.py:1019` and `:1056`), and the demo reset (`main.py:5213`, `repo.reset_demo_data()`) deletes sample projects with no `expire_project` call.
**Why it matters**: A run deleted through chat keeps its files reachable for up to 7 days on the JSON provider, because `_require_execution_in_project` (`main.py:2350`) calls `get_execution_result`, which ignores `is_deleted`. On PostgreSQL the row is gone, so the routes answer 404, but the files stay in storage and count against the quota until age expiry. For the demo reset the leak is permanent: active baselines of the removed projects have no `expires_at`, so nothing ever deletes them, and the daily sweep only looks at `expired` rows.
**Suggested fix**: Put the expiry in one place that every delete path uses (the repository delete, or a small helper the chat actions and the reset call). Add tests for the chat delete and the demo reset.

### 🟠 Deleting failed runs expires files of runs that are not deleted on PostgreSQL, `backend/services/project_service.py:244`
**Problem**: The new code builds its list from statuses `failed` and `error` (matching the JSON repository). The PostgreSQL repository deletes only `status == 'failed'` (`postgres_project_repository.py:1003`). `ExecutionStatus.ERROR` is a separate status (`execution_result.py:26`). So on PostgreSQL, "Delete failed runs" expires the files of every `error` run, which stays in the project.
**Why it matters**: Production now runs on PostgreSQL (Supabase). Those runs remain in the list and open, but their screenshots, video, trace and reports are removed within the hour and the page says "Removed after 7 days". It is silent loss of evidence the user did not ask to delete. The route in `main.py:2426` has the same status mismatch for knowledge and healing cleanup, so the problem pre dates this change, but this change adds file loss to it.
**Suggested fix**: Have the repository return the ids it actually deleted, and expire exactly those. Add a PostgreSQL style test where an `error` run survives and keeps its files (the existing test at `test_run_file_cleanup.py:418` uses the JSON store).

## Minor
### 🟡 The 10 connection limit (AC-3) is only a warning, `backend/database/db.py:120`
**Problem**: The defaults are pool 10 plus overflow 20 (`default_config.yaml:70-72`). With a Supabase address and no `DB_POOL_SIZE` and `DB_MAX_OVERFLOW` in `.env`, the process may open 30 connections and only logs a warning.
**Why it matters**: The Free plan session pooler is small. A missing `.env` line breaks other clients, and the limit is a hard acceptance criterion.
**Suggested fix**: Clamp pool size plus overflow to 10 when the host is Supabase, and log that it did.

### 🟡 A failed step can leave a never expiring baseline row, `backend/services/visual_regression_service.py:659`
**Problem**: Three places save an image row with no expiry before the database change that makes it a baseline: `_keep_baseline` then `promote_baseline` (lines 659 to 660), `_keep_baseline` then `adopt_baseline` (438 to 443), and `keep_forever` then `revert_baseline` (686 to 689). If the second step raises, the row stays with `expires_at` empty.
**Why it matters**: Such a row is never selected by cleanup or by the space limit, so it holds quota forever. It is a rare failure, so I rate it minor.
**Suggested fix**: On failure of the second step, call `expire_now` on the new row (or, for revert, restore the old expiry). A short test per place.

### 🟡 One locked file can stop a whole cleanup group, `backend/services/run_file_service.py:447`
**Problem**: In `expire_due` and `free_space`, `unlink(missing_ok=True)` can raise `PermissionError` on Windows while a video is being streamed. The exception comes after the storage delete and before `mark_expired`, so the group stays due and the same error repeats every hour, and later groups never run.
**Suggested fix**: Catch `OSError` around the local unlink, log the class, and go on to `mark_expired`.

### 🟡 A failed daily step waits a day, `backend/services/run_file_worker.py:442`
**Problem**: `run_cleanup` never raises, so `last_daily = now` is set even when the daily step failed. The failure shows on the card, but the step is not tried again for 24 hours.
**Suggested fix**: Keep `last_daily` unchanged when `"daily check"` is in the returned failures.

### 🟡 A new Supabase project from `alembic upgrade head` would have 36 tables without row level security, `backend/database/alembic/versions/d8a4f6c2e170_add_run_files.py:49`
**Problem**: The migration secures only `run_files` and `alembic_version`. The other tables got row level security by hand when the live project was set up, and the AC-6 test only covers new migrations.
**Why it matters**: A rebuild of the Supabase project (the Free plan has no backups, per the spec) leaves the tables open unless someone turns the Data API off. The spec relies on that setting.
**Suggested fix**: Add one migration that enables row level security on every `public` table, or add it to the cutover checklist.

### 🟡 The daily check loads every expired row, `backend/services/run_file_service.py:385`
**Problem**: `list_by_status(EXPIRED)` returns all expired rows, which are kept as long as their run exists, and checks each owner with separate lookups. The list only grows.
**Why it matters**: Each lookup crosses the internet. After months the daily step gets slow and ties up pooled connections.
**Suggested fix**: Page through the rows, or limit the check to owners not checked in the last week.

### 🟡 A bug approved during a short storage outage loses its evidence without a note, `backend/services/bug_report_service.py:906`
**Problem**: `_read_attachment` raises `StorageUnavailable` for a stored file with no local copy. `_attach` catches it, logs, and moves on. The evidence note (`_removed_evidence_note`) only covers files that are expired, not files that could not be read.
**Suggested fix**: Retry once, or stop the approval with a 503, or add a line saying the evidence could not be attached.

### 🟡 A response can stay open if the stream never starts, `backend/services/file_storage.py:169`
**Problem**: `open()` returns a started HTTP response and a generator whose `finally` closes it. If the caller drops the generator before the first `next()` (for example a request that ends early), the `finally` never runs.
**Suggested fix**: Close the response from a `StreamingResponse` background task, or wrap it in a small object with `close()`.

### 🟡 Deleted runs on the JSON provider can still rebuild reports, `backend/main.py:2350`
**Problem**: `_require_execution_in_project` ignores `is_deleted`, so a soft deleted run passes, its expired report is rebuilt, and screenshots answer 410. PostgreSQL hard deletes, so this is the JSON provider only, and it was true before this change.
**Suggested fix**: Use `is_execution_deleted` in that helper.

### 🟡 Minors from the earlier reviews that are still open
- `run_file_service.py:222` `relink` still only logs when the new id already has a file with the same name (task 5 review).
- `run_file_service.py:500` the removed note still uses today's `retention_days`, not the file's own expiry minus creation time (task 6 review).
- `main.py:3171` `Cache-Control: private, max-age=300` lets a removed file show for 5 minutes in a browser that has it (task 5 nit, AC-18 says at once).
- `frontend/lib/server/run-files.ts:18` a file name of `..` is still not refused.

Fixed since those reviews: the `on_item_done` guard, skipping local copy removal for `LocalFileStorage`, 500 for a failed rebuild, the Jira fallback to the saved PDF path, and ending the request session before a rebuild.

## Nits
- ⚪ `frontend/components/settings/admin-tab.tsx:47`, the card text says "7 days" and "Above 90%" as fixed words, while both come from settings. Send `retention_days` and the percents from the storage route.
- ⚪ `backend/main.py:429`, the worker starts (and queues pending files in a thread) before `seed_database`. If the table is missing, only a warning is logged and pending files are not queued until the next restart.
- ⚪ `backend/services/run_file_service.py:458`, `predates_run_files` is true for a new run that captured no file at all, so it also checks the old folders. Harmless.

## Strengths
- The connection helper (`db.py`) is one place for the app, Alembic and scripts, handles both drivers, never logs the password, and has a precise outage check that does not turn other database errors into 503.
- The per file lock covers capture, upload, expiry and local copy removal, with ordered lock taking in `expire_due`, and baselines are protected twice (never selected for space, and a re check under the lock before delete).
- Baseline handling follows AC-14: a baseline that cannot be read gives `baseline_missing` or `baseline_unavailable` and never adopts a new one, and revert refuses an older image that is gone.
- Safe defaults in cleanup: if the workspace run list cannot be read, no folder is removed; a run folder with recent writes stays; an owner that cannot be read keeps its rows.
- Test isolation (AC-20) is strong: `conftest.py` forces local services before settings load, refuses a Supabase test address, and the browser setup fails closed.

## Test coverage
Good for the service, storage versions, routes, expiry with a moved clock, retries, local copy removal, the space limit, the daily sweep, the storage route roles, the connection helper and the migration scan. Gaps: no test where `upload()` raises something other than a storage error (finding 1), no test for the chat delete path or the demo reset (finding 2), no PostgreSQL style test for the failed run delete with an `error` run (finding 3), none for the failed second step of baseline adopt, promote and revert, and none for the Windows locked file case. The runtime checks for AC-4, AC-5, AC-8, AC-11 and AC-13 deletion were not exercised live, and finding 1 sits right on AC-11.
