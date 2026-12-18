# Review, feat/supabase-videos-reports, 2026-12-18

**Reviewed by**: Sonnet 5.5 (author on a different model)
**Scope**: 33 files, uncommitted (working tree against HEAD)
**Verdict**: Approve with nits

## Summary
This change finishes spec 0026 task 6. Videos and traces are now run files with range reads. Reports (HTML, PDF, JUnit) are built into a temporary folder, kept as run files, and rebuilt from the database after they expire. It also adds `deflate=True` to the PDF save and makes the run page fall back to the last screenshot. The code is clean and the routes stay thin. I found no blockers or majors. I ran `test_run_files.py`, `test_report_pages.py`, `test_route_audit.py` and `test_compliance_docs.py`: 83 passed. The Playwright and vitest files were not run.

## Minor
### 🟡 Every rebuild repeats full report work, `backend/main.py:3314`
**Problem**: An expired report is built again on each request. The PDF build uses PyMuPDF and runs in a sync route, with no cache or limit on parallel builds.
**Why it matters**: A user with view rights who refreshes a PDF, or a script that polls it, costs CPU each time. The spec asks for "not stored", so this is by design. The risk is load, not correctness.
**Suggested fix**: Optionally cap parallel rebuilds, or keep a short in memory cache. Unconfirmed under load.

### 🟡 A failed rebuild looks like "not found", `backend/main.py:3325`
**Problem**: `_rebuilt_report` catches every exception and answers 404 with the "report not found" text. The error is logged, so it is not silent.
**Why it matters**: A bug in the report engine looks the same as a missing report to the user and to the front end.
**Suggested fix**: Answer 500 or 502 for a build failure, and keep 404 for a missing run.

### 🟡 The removed note uses today's retention setting, `backend/services/run_file_service.py:276`
**Problem**: The text "removed after N days" reads `self.retention_days` from the current config. A file made under a different setting gets the wrong number.
**Why it matters**: The note in a report can state a wrong period after an admin changes the setting. It never wrongly says files are gone.
**Suggested fix**: Work out the days from the file's own `expires_at` minus `created_at`.

### 🟡 Jira upload dropped for runs with only an old PDF path, `backend/services/jira_sync_service.py:469`
**Problem**: The upload now needs a `report_pdf` run file. A run saved before this change has only `pdf_path` and no run file, so it is skipped. Also, `run_files.read(pdf)` is blocking I/O inside an async function. It reads from storage when the local copy is gone (task 8 is not built, so local copies stay for now).
**Why it matters**: Late Jira sync for old runs quietly sends no PDF. Task 8 covers Jira uploads, so I rate this minor.
**Suggested fix**: Fall back to the saved `pdf_path` for old runs, and run the read in a thread when storage can be hit.

### 🟡 A placeholder PDF is now kept and uploaded, `backend/services/report_service.py:1108`
**Problem**: When the PDF build fails, the code writes the bytes `%PDF-1.4 ...` to the file. That behavior was already there. The file is now captured as a run file and uploaded for 7 days.
**Why it matters**: Users get a corrupt PDF, and Jira may get it too.
**Suggested fix**: Leave the PDF out of the built files when the build fails, as the professional engine already does.

### 🟡 Screenshot note position in the PDF is not checked, `backend/services/report_service.py:1024`
**Problem**: The note is drawn at (300, 236), near the AI note at (300, 250) and a heading. I did not render a PDF to check for overlap. The test only checks that the text exists. Unconfirmed.
**Suggested fix**: Open one rebuilt PDF and look at the page.

## Nits
- ⚪ `backend/main.py:3300`, `_available_report` and `_send_recording` call `list_for_run` twice per request (`find_file` then `predates_run_files`). One query would do.
- ⚪ `backend/services/report_service.py:538`, the legacy HTML puts `screenshots_note` in unescaped. The text is built by the app, so this is safe today.

## Strengths
- Reports, videos and traces all go through one `_send_run_file` path, so range reads, 410, 503 and the session release (spec 0022) behave the same for each.
- Ownership is checked first on every new route (`require_project_permission` plus `_require_execution_in_project`). The video and trace file always comes from the saved run, never from the caller. Workspace video and trace names are cut to the base name and checked with `_file_inside`.
- Rebuild writes nothing: it skips the Next.js `report.html` copy, uses a temporary folder, and the test checks that rows, storage and the engine copy are unchanged and that no LLM is called. The professional engine path is deterministic, which I confirmed in `execution_analyzer.py`.
- `predates_run_files` ignores report rows, so an old run that gets a new report keeps its old folder evidence. A test covers it.
- Both side fixes are right and tested: the PDF size test checks `deflate`, and the e2e test covers the last screenshot fallback and its removed note. The fallback relies on `list_for_owner` returning oldest first, which I confirmed.

## Test coverage
Good. `test_run_files.py` covers video and trace ranges, report capture and replacement, the storage fallback and 503, rebuild for both retention paths, the early removal note, the file list addresses, the batch report note, old run reports, and the PDF size. vitest and Playwright changes cover the forwarding routes and the run page. Not covered: a rebuild failure answering 404 (the behavior in the second minor finding) and Jira upload for old runs.
