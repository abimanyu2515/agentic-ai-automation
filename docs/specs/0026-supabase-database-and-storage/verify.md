# Verify: Supabase database and storage · spec 0026 · updated 2026-12-18

_Steps derived from spec 0026 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

Task 5 only (screenshots end to end). Add the steps of the other tasks as they land. Unless a step says otherwise, use a local database and `STORAGE_PROVIDER=local`.

## UI / manual

- [ ] Run an approved test case that takes a screenshot from the workspace, then open the run page → the result is saved and the screenshot shows → AC-7
- [ ] Do the same with a backend run and with a batch run → each run has its own screenshots → AC-7
- [ ] Run the same test case twice in a row, then open the first run → its screenshot is unchanged → AC-9
- [ ] Open a screenshot address with no login → 401. Open it as a user of another project → 403 → AC-10
- [ ] Open a run page with the browser's network list showing → no request goes to a Supabase address → AC-10
- [ ] Set `expires_at` of a run's rows in `run_files` to the past and reload the run page and the workspace run → "Removed after 7 days" shows at once, and the result and steps are still there → AC-13, AC-16
- [ ] Wait for the next cleanup check (30 seconds after a backend start, then every hour) → the file is gone from `data/run_files/`, and its row is `expired` → AC-13, AC-22
- [ ] Set `deleted_at` before `expires_at` on a removed file → the page says "Removed early to free space" → AC-16
- [ ] Open a run that never took a screenshot → the old "not available" text shows → AC-16
- [ ] Open a run from before this change → its screenshots still open → AC-10

## With a real Supabase project (not tried yet)

- [ ] Set `STORAGE_PROVIDER=supabase`, `SUPABASE_URL`, and `SUPABASE_SECRET_KEY`, then run a test → the private bucket exists, the file is in it, and the row is `stored` → AC-7, AC-10
- [ ] Use a wrong key and run a test → the result and duration are unchanged, the row stays `pending`, and the screenshot still opens → AC-8
- [ ] Delete the local copy of a `stored` file, then open it → it comes from storage through the app → AC-10
- [ ] Let a stored file expire → the object is gone from the bucket → AC-13

## Value sources

- [ ] Capture → `project_id` and `owner_id` in `run_files` match the execution → AC-7
- [ ] Capture → `expires_at` is `created_at` plus `storage.retention_days`. Change the setting to 1 → new files get 1 day, older files keep their date, and the message for a removed file says "1 day" → AC-13, AC-16
- [ ] Capture a `.png` → `content_type` is `image/png` → AC-10
- [ ] Open the screenshot of a failed backend run through its saved `screenshot_path` → the failure screenshot of that run opens → AC-10
- [ ] Open an expired file before the cleanup ran → 410, with `removed_at` equal to `expires_at`. Open it after → `removed_at` equals `deleted_at` → AC-13, AC-16
- [ ] Read `/api/v1/projects/{project_id}/executions/{execution_id}/files` → an available file has an app address, and a removed file has none → AC-10, AC-16
- [ ] Send the same result twice with a screenshot of another size → one row, with the new `size_bytes` → AC-7

## Commands

- [ ] `pytest -q backend/tests/test_run_files.py backend/tests/test_compliance_docs.py` → all pass → AC-7 to AC-10, AC-13, AC-16, AC-22
- [ ] `pnpm --dir frontend test` → all pass → AC-10, AC-16
- [ ] `alembic current` → `d8a4f6c2e170 (head)` → AC-2

## Acceptance criteria coverage

- AC-7, AC-10: covered for screenshots only. Other file kinds and video seeking come with tasks 6 and 7.
- AC-8, AC-9, AC-13, AC-16, AC-22: covered above for screenshots.
- AC-2: only the `run_files` migration.
