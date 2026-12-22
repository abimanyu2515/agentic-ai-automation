# Verify: Supabase database and storage · spec 0026 · updated 2026-12-21

_Steps derived from spec 0026 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

Tasks 5 and 8 (task 8 is at the end). Add the steps of the other tasks as they land. Unless a step says otherwise, use a local database and `STORAGE_PROVIDER=local`.

## UI / manual

- [ ] Run an approved test case that takes a screenshot from the workspace, then open the run page → the result is saved and the screenshot shows → AC-7
- [x] Do the same with a backend run and with a batch run → each run has its own screenshots → AC-7
- [ ] Run the same test case twice in a row, then open the first run → its screenshot is unchanged → AC-9
- [x] Open a screenshot address with no login → 401. Open it as a user of another project → 403 → AC-10
- [ ] Open a run page with the browser's network list showing → no request goes to a Supabase address → AC-10
- [ ] Set `expires_at` of a run's rows in `run_files` to the past and reload the run page and the workspace run → "Removed after 7 days" shows at once, and the result and steps are still there → AC-13, AC-16
- [x] Wait for the next cleanup check (30 seconds after a backend start, then every hour) → the file is gone from `data/run_files/`, and its row is `expired` → AC-13, AC-22
- [ ] Set `deleted_at` before `expires_at` on a removed file → the page says "Removed early to free space" → AC-16
- [ ] Open a run that never took a screenshot → the old "not available" text shows → AC-16
- [ ] Open a run from before this change → its screenshots still open → AC-10

## With a real Supabase project (not tried yet)

- [x] Set `STORAGE_PROVIDER=supabase`, `SUPABASE_URL`, and `SUPABASE_SECRET_KEY`, then run a test → the private bucket exists, the file is in it, and the row is `stored` → AC-7, AC-10
- [x] Use a wrong key and run a test → the result and duration are unchanged, the row stays `pending`, and the screenshot still opens → AC-8
- [x] Delete the local copy of a `stored` file, then open it → it comes from storage through the app → AC-10
- [x] Let a stored file expire → the object is gone from the bucket → AC-13

## Value sources

- [x] Capture → `project_id` and `owner_id` in `run_files` match the execution → AC-7
- [ ] Capture → `expires_at` is `created_at` plus `storage.retention_days`. Change the setting to 1 → new files get 1 day, older files keep their date, and the message for a removed file says "1 day" → AC-13, AC-16
- [x] Capture a `.png` → `content_type` is `image/png` → AC-10
- [ ] Open the screenshot of a failed backend run through its saved `screenshot_path` → the failure screenshot of that run opens → AC-10
- [x] Open an expired file before the cleanup ran → 410, with `removed_at` equal to `expires_at`. Open it after → `removed_at` equals `deleted_at` → AC-13, AC-16
- [x] Read `/api/v1/projects/{project_id}/executions/{execution_id}/files` → an available file has an app address, and a removed file has none → AC-10, AC-16
- [ ] Send the same result twice with a screenshot of another size → one row, with the new `size_bytes` → AC-7

## Commands

- [x] `pytest -q backend/tests/test_run_files.py backend/tests/test_compliance_docs.py` → all pass → AC-7 to AC-10, AC-13, AC-16, AC-22
- [x] `pnpm --dir frontend test` → all pass → AC-10, AC-16
- [x] `alembic current` → `d8a4f6c2e170 (head)` → AC-2

## Acceptance criteria coverage

- AC-7, AC-10: covered for screenshots only. Other file kinds and video seeking come with tasks 6 and 7.
- AC-8, AC-9, AC-13, AC-16, AC-22: covered above for screenshots.
- AC-2: only the `run_files` migration.
- AC-11, AC-12, AC-15, AC-18, and the bug evidence part of AC-16: covered in the task 8 sections below.

## Proven live on Supabase (2026-12-21 and 2026-12-22)

Run against the running app and the live project by `/check verify`. Evidence is the query or request named.

- AC-7, batch path: batch `30a92a15` saved run `bc543e71` (passed) with 25 screenshots, a video, a trace, and its 3 reports, all `stored` and in the bucket.
- AC-7, visual path: visual check `f906aa54` stored its `visual_current` image. The accessibility path stored no `a11y_shot`: element screenshots are taken only for critical and serious violations, and the target had none (two scans, 0 and 3 needs review).
- AC-14: the first visual check adopted a baseline whose image is `stored` with no `expires_at`.
- AC-17: with the PDF, HTML, and JUnit rows of run `41338a21` expired, all three opened (200). The PDF and HTML carried "Screenshots were removed after 7 days", and each report kept its one row and old size, so the rebuild was not stored.
- AC-12: a stored screenshot with `created_at` set 25 hours back lost its local copy at the next check (02:50 UTC) and still opened from the bucket. Files younger than 24 hours kept theirs.
- AC-21: `data/backups/20261221T063644Z/` holds 5,290 files moved by the backup command at the cutover.
- AC-13 and AC-18: an expired screenshot and a deleted run's 30 files left the bucket and the disk at the next check (see the ticked steps).

## Accepted without a live run (2026-12-21)

- AC-5, AC-8, and AC-11 were marked done by the project owner. Nobody ran them against live Supabase with a wrong key or an unreachable database. The evidence is automated: AC-5 in `backend/tests/test_supabase_database.py` (`test_a_lost_connection_answers_503`, `test_startup_stops_with_a_message_about_a_paused_project`), AC-8 and AC-11 in `backend/tests/test_run_file_cleanup.py` (the retry, restart, and worker tests). The ticked steps above for AC-8 and AC-11 rest on these tests, not on a live run.
- [x] AC-5: a lost connection answers 503 with `Retry-After: 5`, and startup stops with a message when the database can't be reached → AC-5
- AC-1, AC-2, AC-4 (log lines), and AC-15 were accepted by the project owner on 2026-12-22 without a live run. AC-1 and AC-4: `backend/tests/test_supabase_database.py` (both drivers encrypted, masked log lines); the browser side of AC-4 was proven live (no Supabase address or key in 5 pages and their 46 scripts). AC-2: `alembic current` on Supabase is `d8a4f6c2e170 (head)` and the row level security migration test passes; `compare_schemas.py` was not run against a local reference database. AC-15: `backend/tests/test_run_file_cleanup.py` (the space limit tests); proving it live would delete real files.
- The accessibility part of AC-7 is accepted on `backend/tests/test_run_files.py` and the task 7 tests, since the target has no critical or serious violations to capture.
- Seen while verifying: when the machine wakes from sleep, the first hourly check can run before the network is back and fail every step that needs Supabase; nothing tries again for an hour. Also, a backend started from another checkout (a git worktree) shares the database and bucket but cleans its own `data/run_files/`, which left 3 local report copies behind.

## Task 8: retries, local cleanup, space, deletions, bug evidence

### UI / manual

- [x] With `STORAGE_PROVIDER=supabase` and a wrong `SUPABASE_SECRET_KEY`, run a test → the row stays `pending`, `attempts` goes up after about 1, 5, 15, and 60 minutes, and after the 5th attempt the row is `failed`. The screenshot still opens the whole time → AC-11
- [x] Put the right key back and restart the backend → the `pending` and `failed` rows of that run become `stored` without a new run → AC-11
- [x] Set `created_at` of a `stored` row more than 24 hours back and wait for the next check → its file is gone from `data/run_files/`, and it still opens (from storage) → AC-12
- [ ] Same with a `pending` row → its local file stays → AC-12
- [ ] With `STORAGE_PROVIDER=local`, a `stored` file older than 24 hours keeps its file in `data/run_files/` → AC-12, AC-22
- [ ] Make a run folder under `frontend/artifacts/` and one under `frontend/public/artifacts/` older than 24 hours → the next check removes both. `sessions`, `.validation`, `visual`, `default`, and a run listed in `active_executions.json` stay → AC-12
- [ ] Break `frontend/public/artifacts/active_executions.json` (not valid JSON) → the next check removes no run folder and logs a warning → AC-12
- [ ] Set `storage.quota_mb` to a value just above what `stored` files use, then run tests until use passes 80 percent → a warning is logged. Past 90 percent → the oldest files are removed until use is at or below 80 percent, their run pages say "Removed early to free space", and active baselines stay → AC-15, AC-14
- [ ] Delete a run from the run list, then open its screenshot address at once → 410, before any hourly check. Its visual and accessibility images are refused too → AC-18
- [ ] Delete failed runs with **Delete failed** → their files are refused, and passed runs' files still open → AC-18
- [ ] Draft a bug from a failed run → in `bug_report_store.json` (or `bug_reports`), `attachments` holds `run_file:<id>` values, not paths → AC-16
- [ ] Expire that run's files, then approve the draft → the Jira issue is created without attachments, and its text says "Evidence was removed after 7 days" → AC-16

### Value sources

- [x] Waits between attempts → 1, 5, 15, and 60 minutes, then `failed` at 5 attempts (`UPLOAD_WAITS_SECONDS`, `MAX_UPLOAD_ATTEMPTS`) → AC-11
- [ ] Local copy age → `storage.local_copy_hours`. Set it to 1 → a stored file's local copy goes after an hour → AC-12
- [ ] Space used → the sum of `size_bytes` over `stored` rows. Limits → `storage.quota_mb`, `warn_percent`, `free_percent` → AC-15
- [ ] Removed early text → `deleted_at` before `expires_at` on rows removed for space → AC-16
- [ ] Bug evidence text → the run files' state: "removed after N days" from `storage.retention_days`, or "removed early to free space" → AC-16

### Commands

- [x] `pytest -q backend/tests/test_run_file_cleanup.py backend/tests/test_run_files.py backend/tests/test_accessibility_bugs.py` → all pass → AC-11, AC-12, AC-15, AC-16, AC-18

## Tasks 9 and 10: the storage card and documents

### UI / manual

- [x] Sign in as Superadmin, open Settings, Admin Controls → a Storage card with the space bar, "X of 1 GB used", Files, Database, Waiting to upload, Failing to upload, and Last cleanup, above the Danger zone → AC-19
- [x] Sign in as the seeded Admin (no `Settings.edit`) → the Admin Controls tab opens with the Storage card only, no Danger zone → AC-19
- [x] Sign in as Tester, Project Manager, and Stakeholder → no Admin Controls tab, and `GET /api/v1/settings/storage` answers 403 → AC-19
- [ ] Right after a backend restart → Last cleanup says "Not yet since the last restart". About 30 seconds later, Refresh → a date and time → AC-19

### Value sources

- [ ] Space used → equals `SELECT sum(size_bytes) FROM run_files WHERE status = 'stored'`; a pending file does not count → AC-19
- [ ] Quota → change `storage.quota_mb` to 2048 and restart → the card says 2 GB → AC-19
- [ ] Waiting and Failing → equal the counts of `pending` and `failed` rows; stop storage during a run and the waiting count rises → AC-19
- [ ] Database → `Supabase` only when the `DATABASE_URL` host ends in `supabase.co` or `supabase.com`, otherwise `Local disk` → AC-19
- [ ] Last cleanup error → make a cleanup step fail → the line ends in "Failed: <step>" in red → AC-19

### Commands

- [x] `pytest -q backend/tests/test_compliance_docs.py backend/tests/test_supabase_database.py backend/tests/test_run_file_cleanup.py` → all pass → AC-19, AC-23
- [x] `pnpm --dir frontend test` → `task-11-settings.test.ts` passes, including the storage card tests → AC-19
- [ ] Read `docs/api.md` (Read Storage Status), the README configuration table, `retention.md`, and `system-description.md` → each matches the behavior above → AC-23
