# 0023. Golden dataset per project: imported, promoted, and hand written golden cases, judged by an LLM

**Date**: 2026-12-08
**Status**: Proposed

## Summary

Today every project's test cases are scored against one hotel app PDF that sits in the repo, so most scores are meaningless and some projects are judged against another app's data. This spec gives each project its own golden dataset (the reference test cases a team trusts), filled from a file upload (CSV, XLSX, JSON, PDF, DOCX), from Jira, by promoting approved test cases, or by hand. A tester starts a scoring run that uses the LLM to judge each test case against its closest golden case, and the score, verdict, and reason are stored so the Test Cases page only reads them. A project without a golden dataset shows `N/A`, and the shared PDF is deleted.

## Requirements

**User stories**:
- As a tester, I want to load my project's own reference test cases from the file or Jira project we already keep them in, so that generated test cases are judged against our app, not a sample hotel app.
- As a tester, I want to mark a test case I approved as golden, so that good cases become part of the yardstick without retyping them.
- As a tester, I want to start a scoring run and see, per test case, a score, a verdict, and why, so that I know which generated cases to fix.
- As a project manager, I want to see how many golden cases have no matching test case, so that I can see coverage gaps.
- As an admin, I want separate permissions for changing the golden set, so that people who edit test cases cannot quietly change what they are judged against.

**Acceptance criteria**:

*Isolation and the old path*
- **AC-1**: Golden cases and scores belong to one project. Every read and write is scoped by `project_id`; a golden case or score id from another project answers 404. `Sample-TestCases_HotelApplication.pdf`, the PDF parser, and the `get_golden_dataset_service()` singleton are removed. Nothing is loaded at startup.
- **AC-2**: In a project with no golden cases, the Test Cases match column shows `N/A` for every row, the Score button is disabled with the hint "Add golden cases first", and `POST /golden-scoring-runs` answers 422 `project has no golden cases`.

*Importing*
- **AC-3**: `POST /golden-cases/import/preview` with a CSV or XLSX file returns the parsed rows and stores nothing. Headers are matched case insensitively and trimmed: `title`, `steps`, `expected_result` are required columns, `ref_id` and `preconditions` are optional. A missing required column fails the whole preview with 422 naming the columns. In `steps` and `preconditions`, each line of the cell is one item, and a leading `1.`, `2)`, or `-` is stripped. CSV is read as UTF-8 with any BOM stripped, comma separated. XLSX reads the first sheet only, with `data_only=True` (formula results, not formulas). Every cell is converted with `str(value).strip()`, so a numeric `ref_id` becomes text.
- **AC-4**: Each preview row carries `errors` (empty when valid). A row is invalid when it has no title, a title over 200 characters, no steps, no expected result, or a `ref_id` already used by an earlier row in the same file (trimmed, case insensitive). The preview shows invalid rows with their errors; the tester may fix them in the preview. The confirm checks every row again, including duplicate ref ids after the tester's edits, and rows still invalid are skipped and counted.
- **AC-5**: The extension is checked first: one that is not `.csv`, `.xlsx`, `.json`, `.pdf`, or `.docx` answers 415. Then the route reads at most 10 MB plus 1 byte; if more arrived it answers 413. An uploaded file is parsed in memory and never written to disk.
- **AC-6**: A JSON file holds either an array of objects or `{"cases": [...]}`, with the same keys as the CSV columns (`steps` and `preconditions` as arrays of strings). It is parsed without the LLM and goes through the same row checks as AC-4.
- **AC-7**: A PDF or DOCX file is turned into text (PyPDF2, python-docx including table cells), split into chunks of at most 20,000 characters on page or paragraph boundaries (a single paragraph longer than that is split hard at the last whitespace before the limit), and each chunk is sent to the LLM (analysis role) with the extraction prompt. A document needing more than 10 chunks answers 422 `document too large, split it or use CSV`, so a preview request stays bounded. The extractor returns a list of objects with the five fields (`ref_id` may be null), validated against that schema; rows past `max_cases` are dropped with a warning. A chunk whose call fails twice makes the whole preview answer 422 `extraction failed`; partial results are never returned. The rows from all chunks are joined in order and returned in the same preview shape, each with the model and prompt that produced it (`ai_provenance`, spec 0017). A document with no extractable text answers 422 `no text found (scanned PDF?)`.
- **AC-8**: `POST /golden-cases/import/jira/preview` takes a JQL string. The connection is the global `settings.jira` that `JiraService` already uses (spec 0008). When the project has a `jira_project_key`, the panel prefills the JQL with `project = <jira_project_key> AND issuetype = Test`; otherwise the box is empty. The backend calls a new `JiraService.search_issues_all(jql, limit=2000)`, which pages 100 issues at a time, requests only `summary` and `description`, and raises `JiraSearchError(message)` on a non 200 answer (the existing `search_issues` swallows errors). The route maps that error to 422 with Jira's message. Each issue's description (Atlassian Document Format JSON) is flattened to plain text, and each issue becomes one golden case: issues are packed whole into extraction chunks of up to 20,000 characters and sent through the same LLM extraction as AC-7. Each row's `ref_id` and `source_ref` are its Jira key, so a later Merge updates instead of duplicating. When `JiraService` is in mock mode, the route answers 422 `Jira is not configured`. Zero matching issues returns an empty preview (counts 0), and the panel disables Confirm.
- **AC-9**: `POST /golden-cases/import/confirm` takes `mode` (`merge` or `replace`), `source` (`upload` or `jira`), `source_ref` (file name or JQL), and the rows. Every added row gets the request's `source`. **Merge**: a row whose `ref_id` matches an existing golden case (trimmed, case insensitive) updates its content and keeps its existing `source` and `source_test_case_id`; any other row, and every row without a `ref_id`, is added. **Replace**: every golden case of the project is deleted and the rows are inserted. Either mode is all or nothing: PostgreSQL uses one transaction, and the JSON store builds the new list and writes it with one atomic rename under its lock. Rows without a `ref_id` get the next free `GD-001` style id. The response gives `added`, `updated`, `deleted`, `skipped`.
- **AC-10**: Before a Replace, the panel shows a dialog with the counts that will change ("This deletes 214 golden cases (12 added by hand, 30 promoted) and adds 180"), and only a confirmed dialog sends the request.
- **AC-11**: A confirm, manual add, or promote that would leave the project with more than 2,000 golden cases answers 422 and saves nothing. The count is the result of the operation (Replace counts only the new rows; a Merge counts existing plus added), computed under the same lock or transaction as the write.
- **AC-12**: The panel offers "Download CSV template", a CSV with the five headers and one example row, served by `GET /golden-cases/template.csv`.

*Hand edits and promote*
- **AC-13**: A tester can add one golden case, edit one, delete one, and delete all. Delete all needs `?confirm=true` (otherwise 400) and a confirm dialog in the panel. Added cases have `source: manual`; an edit keeps the original `source` and `source_test_case_id` (so the self match skip of AC-17 still applies). An edit may change `ref_id`. A `ref_id` that clashes with another golden case of the project answers 409.
- **AC-14**: Selecting test cases in the Test Cases table and choosing "Promote to golden" stores a frozen copy of each approved one (approved as decided by `approval_service.is_approved()`, spec 0015) (title, preconditions, steps, expected result), with `source: promote`, `source_ref` the test case's ref id, and `source_test_case_id` its id. The golden `ref_id` is the test case's ref id when free, else the next `GD-` id. A test case that is not approved is skipped with the reason "not approved". Promoting a test case that already has a golden copy refreshes that copy. Later edits to the test case do not change the copy.

*Scoring*
- **AC-15**: `POST /golden-scoring-runs` starts a background job and returns its id at once. It considers every test case the Test Cases table shows (`project_service.get_test_cases_for_project`). By default it scores those whose score is missing or stale; with `rescore_all: true` it scores all of them. When nothing needs scoring it answers 202 with `total: 0` and the run is already `completed`. The golden case list and its fingerprint are read once when the run starts and used for every test case in it. `GET /golden-scoring-runs/{run_id}` returns `status` (`running`, `completed`, `failed`), `total`, `done`, `failed_count`, and the failed test case ids with their errors. While a run is going, the page polls and fills scores in as they land.
- **AC-16**: A project has at most one running scoring run. A second start answers 409 with the running job's id, and the page joins that job. The worker releases the project's slot in a `finally`, so a run that ends `failed` never blocks the next start. A run id polled under another project's path answers 404.
- **AC-17**: For each test case, a text shortlist ranks every golden case of the project by text similarity (title 30 percent, steps 70 percent, as today's `calculate_similarity`) and keeps the top 3, skipping any golden case whose `source_test_case_id` is that test case. When the best similarity is below 0.2, or no candidate is left, the score is stored as 0, verdict `no_match`, reason "No similar golden case", with no LLM call.
- **AC-18**: Otherwise one LLM call (analysis role, judge prompt) gets the test case and the up to 3 candidates, labelled `C1`, `C2`, `C3` (never their real ref ids, so PII masking cannot garble them), and returns the label of the best candidate (or null if none is equivalent), a `score` from 0 to 100, and a `reason` of at most 200 characters. The server maps the label back to the golden case and sets the verdict from the score: 80 or more `match`, 60 to 79 `partial`, below 60 `no_match`. A label that is not one of the candidates counts as a failed call.
- **AC-19**: A failed judge call (rate limit wait exceeded, invalid JSON, unknown `ref_id`) is retried once. If it fails again, that test case keeps its previous score, is counted in `failed_count` with its error, and the run carries on. A run with failures ends `completed` with the failures listed. If the backend restarts during a run, scores already saved stay and polling answers 404 `run not found`.
- **AC-20**: A stored score holds the score, verdict, reason, the matched golden case (id, ref id, title), the test case hash and golden set fingerprint at scoring time, the judge's model and prompt, and `scored_at`. A score is **stale** when the test case's current hash or the project's current golden set fingerprint differs. The test case hash covers only title, preconditions, steps, and expected result, so a script, status, or approval change does not make a score stale. Any golden case add, edit, or delete makes every score of the project stale. A stale score still shows, greyed, with a "stale, rescore" marker.
- **AC-21**: `GET /testcases/golden-dataset-comparison` reads stored scores only (no parsing, no LLM). Per test case it returns `status` (`na` when the project has no golden cases, `not_scored`, or `scored`), plus `match_found`, `similarity_percentage`, `verdict`, `reason`, `golden_test_case` (`id`, `ref_id`, `title`), `stale`, `scored_at`, and `ai_provenance`, each null (or false for `match_found` and `stale`) unless `status` is `scored`. The column shows: `N/A` for `na`; `Not scored` for `not_scored`; otherwise the percentage coloured by verdict, with the verdict, reason, and matched golden case on hover.
- **AC-22**: The golden panel shows the golden case count, the average score of scored (not stale) test cases, and the number of golden cases that are not the matched golden case of any non stale `match` or `partial` score (coverage gaps), with a filter to list them. Before any fresh score exists, `average_score` is null and the panel shows "Not scored yet" in place of the average and the gaps.

*Access, transparency, and docs*
- **AC-23**: A new permission resource `GoldenDataset` (`view`, `create`, `edit`, `delete`) is added to the seeder's `MODULES` and shows in the RBAC matrix. Admin and Project Manager get all four, Tester gets `view`, `create`, `edit`, Stakeholder gets `view`; custom roles get none until an admin grants them. The comparison route keeps `TestCases.view`, since it only exposes scores and the Test Cases page must not break for roles without the new grant. Reading golden cases and polling runs needs `GoldenDataset.view`; import, promote, add, and starting a scoring run need `create`; edit needs `edit`; delete one and delete all need `delete`. Every route also checks project access, and `test_route_audit.py` passes.
- **AC-24**: Golden cases extracted by the LLM and every LLM score show the AI label with model and prompt (spec 0017). CSV, XLSX, JSON, promoted, and hand written golden cases carry no AI label.
- **AC-25**: An import confirm, delete all, promote, and scoring run start each write an audit log entry through `log_audit` with module `GOLDEN_DATASET` and action `IMPORT`, `DELETE_ALL`, `PROMOTE`, or `SCORE_RUN`, with the counts in `changes`. The entry is written in the request, before any background thread starts.
- **AC-26**: `docs/api.md`, `docs/compliance/data-flow.md`, `docs/compliance/retention.md`, and `docs/compliance/system-description.md` describe the new routes, the text sent to the analysis provider (golden case, test case, document, and Jira text), and how long golden cases and scores are kept. `test_compliance_docs.py` passes.

## Decision

**Chosen option**: Option 2: Per project golden store with stored, on demand LLM judging (replace the old service directly)

Golden cases become project data in a new repository (JSON and PostgreSQL, like every other store), scoring becomes a background job that stores one judged score per test case, and the read route only reads stored scores. The shared PDF service is removed outright; there is no data in it worth migrating.

## Feature design

**Data model sketch**:

`GoldenTestCase` (`backend/models/golden.py`; table `golden_test_cases`; JSON `backend/database/golden_store.json`)

| Field | Type | Rule |
|---|---|---|
| `id` | UUID | primary key |
| `project_id` | UUID | foreign key to `projects`, `ON DELETE CASCADE`; indexed |
| `ref_id` | str (1 to 50) | trimmed; unique per project, compared case insensitively in the service; DB unique `(project_id, ref_id)` as a backstop |
| `title` | str (1 to 200) | required |
| `preconditions` | list[str] | JSON column, may be empty |
| `steps` | list[str] | JSON column, at least one |
| `expected_result` | str | required |
| `source` | `upload` / `promote` / `manual` / `jira` | required |
| `source_ref` | str, nullable | file name, Jira key, or test case ref id |
| `source_test_case_id` | UUID, nullable | set by promote; not a foreign key, so the copy outlives its test case; indexed |
| `ai_provenance` | dict | JSON; `{}` when no LLM wrote it |
| `created_by` | str | the user's email |
| `created_at`, `updated_at` | datetime (UTC) | `updated_at` changes on every edit |

`GoldenScore` (table `golden_scores`; same JSON store, key `scores`)

| Field | Type | Rule |
|---|---|---|
| `test_case_id` | UUID | primary key; foreign key to `test_cases`, `ON DELETE CASCADE` |
| `project_id` | UUID | foreign key to `projects`, `ON DELETE CASCADE`; indexed |
| `score` | float 0 to 100 | |
| `verdict` | `match` / `partial` / `no_match` | derived from `score` (AC-18) |
| `reason` | str (max 200) | |
| `golden_test_case_id` | UUID, nullable | foreign key to `golden_test_cases`, `ON DELETE SET NULL` |
| `golden_ref_id`, `golden_title` | str, nullable | copies, so a deleted golden case still reads |
| `test_case_hash` | str | see invariants |
| `golden_set_fingerprint` | str | see invariants |
| `ai_provenance` | dict | judge model and prompt; `{}` for a no candidate score |
| `scored_at` | datetime (UTC) | |

Relationships: Project 1:N GoldenTestCase · Project 1:N GoldenScore · TestCase 1:0..1 GoldenScore · GoldenTestCase 1:N GoldenScore (nullable). The JSON store deletes a project's golden cases and scores in `delete_project`, and a test case's score when the test case is deleted, so both providers behave alike.

**State transitions** (scoring job, in memory in `backend/services/golden_scoring_jobs.py`, modelled on `script_generation_jobs.py`): `running → completed` (all cases tried, failures listed) or `running → failed` (an unexpected error outside a single case). Finished jobs stay readable for one hour. A score's freshness is computed, not stored: `fresh` or `stale` (AC-20).

**API surface** (all under `/api/v1/projects/{project_id}`):

| Endpoint | Method | Key inputs | Key outputs | Auth | Key errors |
|---|---|---|---|---|---|
| `/golden-cases` | GET | `gaps_only` (bool), `limit` (default 50, max 500), `offset` | `{items: [GoldenTestCase], total, counts_by_source, summary: {count, average_score (nullable), scored_count, coverage_gaps}}` | `GoldenDataset.view` | 404 |
| `/golden-cases` | POST | ref_id?, title, preconditions[], steps[], expected_result | GoldenTestCase (201) | `GoldenDataset.create` | 409 ref id clash, 422 |
| `/golden-cases/{golden_id}` | PUT | same fields | GoldenTestCase | `GoldenDataset.edit` | 404, 409, 422 |
| `/golden-cases/{golden_id}` | DELETE | | 204 | `GoldenDataset.delete` | 404 |
| `/golden-cases` | DELETE | `confirm=true` | `{deleted}` | `GoldenDataset.delete` | 400 without confirm |
| `/golden-cases/template.csv` | GET | | CSV file | `GoldenDataset.view` | |
| `/golden-cases/import/preview` | POST | multipart `file` | `{rows: [{ref_id, title, preconditions, steps, expected_result, errors[], ai_provenance}], source_ref, counts: {valid, invalid}}` | `GoldenDataset.create` | 413, 415, 422 |
| `/golden-cases/import/jira/preview` | POST | `{jql}` | same as above | `GoldenDataset.create` | 422 |
| `/golden-cases/import/confirm` | POST | `{mode, source, source_ref, rows[]}` | `{added, updated, deleted, skipped}` | `GoldenDataset.create` | 422 cap or bad mode |
| `/golden-cases/promote` | POST | `{test_case_ids: [UUID]}` | `{promoted, refreshed, skipped: [{test_case_id, reason}]}` | `GoldenDataset.create` | 422 cap |
| `/golden-scoring-runs` | POST | `{rescore_all: bool = false}` | `{run_id, total}` (202) | `GoldenDataset.create` | 409 `{run_id}`, 422 no golden cases |
| `/golden-scoring-runs/{run_id}` | GET | | `{status, total, done, failed_count, failures: [{test_case_id, error}]}` | `GoldenDataset.view` | 404 (unknown, expired, or another project's run) |
| `/testcases/golden-dataset-comparison` | GET | | `{<test_case_id>: {status, match_found, similarity_percentage, verdict, reason, golden_test_case, stale, scored_at, ai_provenance}}` | `TestCases.view` | 404 |

Every fixed `/testcases/...` path stays registered before `/testcases/{test_case_id}`, and `/golden-cases/template.csv` and `/golden-cases/import/...` and `/golden-cases/promote` are registered before `/golden-cases/{golden_id}`, so a fixed path is never read as an id. Routes stay thin: they call `GoldenDatasetService` (golden cases, import, promote) and `GoldenScoringService` (shortlist, judge, store), both in `backend/services/`.

**Value sourcing**:

| Action | Value produced / displayed | Source |
|---|---|---|
| Import preview | parsed rows | file bytes (CSV/XLSX/JSON parsers) or LLM extraction (PDF/DOCX/Jira) |
| Import preview | Jira issues | `JiraService` with the global `settings.jira` (spec 0008); new `search_issues_all(jql, limit=2000)` paging `nextPageToken`, 100 per page, fields `summary` and `description` |
| Import preview | "Jira not configured" | `JiraService.mock_mode` |
| Import preview | Jira issue text | summary plus the description flattened from Atlassian Document Format by a small recursive walker |
| Import preview | Jira row `ref_id`, `source_ref` | the issue key |
| Import preview | prefilled JQL | `Project.jira_project_key`; no prefill when it is empty |
| Import confirm | existing ref ids for merge | `GoldenRepository.list(project_id)` |
| Import confirm | auto `ref_id` | the highest `GD-NNN` in the project plus one, zero padded to 3 (grows past 999) |
| Import confirm | `source_ref` | request (file name from preview, or the JQL). Client supplied and not verified; it is a label only |
| Import confirm | row `source` | the request `source` for added rows; the existing value for merged rows |
| Import confirm, promote, add | `created_by` | the signed in user's email |
| Import confirm | `ai_provenance` per row | echoed from the preview row; accepted only when `source` is `jira`, or `upload` with a `source_ref` ending in `.pdf` or `.docx`; otherwise forced to `{}`. A client could still claim provenance it did not get; accepted, since the label only adds disclosure |
| Replace dialog | counts by source | `counts_by_source` from `GET /golden-cases` |
| Promote | approval check | `approval_service.is_approved(test_case)` (spec 0015) |
| Promote | copied fields | the test case at that moment |
| Scoring run | test case set | `project_service.get_test_cases_for_project`, filtered to missing or stale unless `rescore_all` |
| Scoring | shortlist similarity | `difflib.SequenceMatcher` over lowercased title and joined steps |
| Scoring | score, reason, chosen candidate | judge LLM response (`structured_generate`), candidate label `C1` to `C3` mapped back server side |
| Scoring | verdict | derived from score bands (AC-18) |
| Scoring | `test_case_hash` | sha256 of the JSON of `[title, preconditions, steps, expected_result]` |
| Scoring | `golden_set_fingerprint` | sha256 of the sorted `"<id>:<updated_at iso>"` lines of the project's golden cases, computed once at run start; `"empty"` for none |
| Comparison read | `status` | `na` when the project has no golden cases, `not_scored` when no `GoldenScore` row, else `scored` |
| Audit entry | module, action, counts | `GOLDEN_DATASET`; `IMPORT` / `DELETE_ALL` / `PROMOTE` / `SCORE_RUN`; the operation's result counts |
| Comparison read | `stale` | stored hash and fingerprint compared with the current ones |
| Comparison read | `match_found` | `golden_test_case_id` is not null and verdict is not `no_match` |
| Summary | average score | mean `score` of non stale scores |
| Summary | coverage gaps | golden cases not referenced by any non stale `match` or `partial` score |
| AI label | model and prompt | `collect_provenance()` around extraction and judge calls; prompts `backend/prompts/agents/golden_dataset/extract.md` and `judge.md` via `load_prompt` |

**Key invariants**:
- A golden case or score is only ever read or written together with its `project_id`; the scorer only sees golden cases of the test case's own project.
- `ref_id` is unique per project (case insensitive), and a project holds at most 2,000 golden cases, checked inside the confirm, add, and promote transactions.
- The verdict is always derived from the score; the LLM never sets it.
- A test case is never judged against a golden case promoted from itself.
- At most one scoring run per project in this process. The check and the job registration happen under one lock, and the worker releases the slot in a `finally`. Finished jobs are purged lazily (older than one hour) on every start and poll.
- The scoring worker receives only ids, runs through `run_in_context` (so token usage and provenance attribute correctly), and opens its own short database sessions per write; it never uses the request's session (spec 0022).
- The read route never calls the LLM and never parses a file.
- Every LLM call goes through `LLMService(role="analysis")`, so PII masking (spec 0016) and the rate limit pool (spec 0003) apply.
- Imported document and Jira text, and test case and golden text, sit in the prompts inside clearly delimited blocks marked as data, never as instructions, and every LLM answer is validated against its schema (guards against prompt injection). The preview remains the human check.
- Deleting a project or a test case removes its golden cases or score in both providers: `ProjectService.delete_project` and `delete_test_case` call the golden repository (the database also cascades).

**Security model**: `GoldenDataset` permissions as in AC-23 (the comparison read stays on `TestCases.view`), plus project access on every route through `backend/dependencies/auth_dependencies.py`. Uploaded files are never stored. Golden case text, test case text, document text, and Jira text go to the analysis LLM provider after guardrail masking. Golden cases hold test design text, not end user personal data; no new compliance scope. Audit entries per AC-25.

**Configuration required**: none new. Limits live in `backend/config/default_config.yaml` under a new `golden_dataset:` block: `max_upload_mb: 10`, `max_cases: 2000`, `extract_chunk_chars: 20000`, `max_extract_chunks: 10`, `jira_page_size: 100`, `shortlist_size: 3`, `shortlist_min_similarity: 0.2`, `match_threshold: 80`, `partial_threshold: 60`.

**UI (panel inside Test Cases)**: a collapsible "Golden dataset" section above the Test Cases table, showing the summary (count, average, coverage gaps), the buttons Import file, Import from Jira, Add case, Download CSV template, Delete all (each hidden without its permission, using the existing `data-requires` pattern), and the golden case list (ref id, title, source, AI label, edit, delete), paged 50 at a time in the page. Import opens a preview modal: an editable row table with errors highlighted, a Merge or Replace all choice, and Confirm. The Test Cases toolbar gains "Score against golden" (with a "Rescore all" checkbox and a progress count while running) and a "Promote to golden" bulk action on ticked rows. Every control is reachable by keyboard and labelled.

**Critical test scenarios**:
- Happy path: upload a CSV with 3 golden cases, confirm, start a run, poll to `completed`, read the comparison: scores, verdicts, and matched golden ref ids are stored and shown. Verifies **AC-3**, **AC-9**, **AC-15**, **AC-18**, **AC-21**
- Isolation: two projects with different golden sets; scoring project A never shortlists project B's cases; B's golden id under A's path answers 404. Verifies **AC-1**
- No golden set: comparison returns `N/A` data and starting a run answers 422. Verifies **AC-2**
- Stale: edit a test case after scoring, then edit a golden case: the comparison shows `stale: true`; a default run rescores only stale and unscored cases. Verifies **AC-15**, **AC-20**
- Judge failure: a stub LLM that fails twice for one case and works for the rest: the run completes, that case keeps its old score, `failed_count` is 1. Verifies **AC-19**
- Concurrency: two starts in a row: the second answers 409 with the first run id. Verifies **AC-16**
- Self match: promote case X, then score: X's shortlist excludes its own copy. Verifies **AC-14**, **AC-17**
- Replace in one transaction: a replace whose insert fails leaves the old set intact. Verifies **AC-9**
- Cap: a merge that would reach 2,001 cases answers 422 and saves nothing. Verifies **AC-11**
- Permission: a Stakeholder can read the panel and scores but gets 403 on import, promote, run, and delete. Verifies **AC-23**

## Build plan

Tracer Bullet: slice 1 carries one source (CSV and XLSX upload) through the UI, API, validation, both persistence providers, the LLM judge, and the column. Later slices add sources and tools onto the same store.

**Slice 1: CSV/XLSX upload to a judged score (thin thread)**
1. Add `backend/models/golden.py` (`GoldenTestCase`, `GoldenScore`, `GoldenVerdict`, `GoldenSource`, request and response schemas), the `golden_dataset` config block, and one Alembic migration creating both tables with their keys, indexes, and cascades. Satisfies **AC-1**, **AC-20**
2. Add `backend/repository/golden_repository.py` (interface, in memory, JSON with lock and atomic rename) and `postgres_golden_repository.py`, chosen by the same provider setting as `get_project_repository()`. Call it from `ProjectService.delete_project` and `delete_test_case`. Satisfies **AC-1**, **AC-9**, **AC-11**
3. Add `GoldenDataset` to the seeder's `MODULES` and the role grants (Admin and Project Manager all four, Tester view, create, edit, Stakeholder view), idempotent for existing databases. Satisfies **AC-23**
4. Rewrite `backend/services/golden_dataset_service.py` as a per project service: CSV and XLSX parsing (pandas, openpyxl, encoding and cell rules of AC-3), row checks at preview and again at confirm, preview, confirm with merge and replace all or nothing, auto ref ids, the cap. Delete `Sample-TestCases_HotelApplication.pdf`, the PDF regex parser, the singleton and its import in `main.py`, and fix the `backend/services/AGENTS.md` lines that describe them. Satisfies **AC-1**, **AC-3**, **AC-4**, **AC-5**, **AC-9**, **AC-11**
5. Add `backend/services/golden_scoring_service.py` (shortlist, self match skip, `C1` to `C3` candidate labels, judge call through `LLMService(role="analysis")` inside `collect_provenance()`, delimited data blocks, schema check, verdict bands, hash and fingerprint, retry once) and the judge prompt `backend/prompts/agents/golden_dataset/judge.md`. Inject the LLM service so tests use stubs. Satisfies **AC-17**, **AC-18**, **AC-19**, **AC-20**, **AC-24**
6. Add `backend/services/golden_scoring_jobs.py` (in memory jobs holding `project_id`, one per project under a lock released in `finally`, golden snapshot at start, ids only plus `run_in_context` and short sessions, progress, lazy one hour purge). Satisfies **AC-15**, **AC-16**, **AC-19**
7. Add the routes (fixed paths before `{golden_id}`): list with paging and `counts_by_source`, import preview, import confirm, scoring run start and poll, and rewrite `/testcases/golden-dataset-comparison` (still `TestCases.view`) to read stored scores with `status`. Audit entries for confirm and run start, written before the thread starts. Satisfies **AC-2**, **AC-15**, **AC-21**, **AC-23**, **AC-25**
8. Frontend: the Golden dataset panel (list, Import file, preview modal with Merge or Replace and the Replace counts dialog), the Score button with progress polling, and the column states (`N/A`, `Not scored`, score, stale, hover detail). Satisfies **AC-2**, **AC-10**, **AC-15**, **AC-20**, **AC-21**
9. Tests: rewrite `test_golden_dataset_service.py` and `test_golden_dataset_route.py`; add repository tests for both providers and scoring tests with a stub LLM. Satisfies **AC-1** to **AC-5**, **AC-9**, **AC-11**, **AC-15** to **AC-21**, **AC-23**

**Slice 2: hand edits, template, summary**
10. Add, edit, delete one, delete all routes and panel controls; the CSV template route and button; the summary block with the gaps filter. Audit delete all. Satisfies **AC-12**, **AC-13**, **AC-22**, **AC-25**

**Slice 3: promote**
11. The promote route and the "Promote to golden" bulk action; frozen copy, refresh on re-promote, skip not approved. Audit entry. Satisfies **AC-14**, **AC-25**

**Slice 4: JSON, PDF, DOCX**
12. JSON parsing; PDF and DOCX text extraction, chunking (hard split, 10 chunk limit), and LLM extraction with `backend/prompts/agents/golden_dataset/extract.md` (schema checked, all or nothing), provenance on each row, and the AI label in the list. Satisfies **AC-6**, **AC-7**, **AC-24**

**Slice 5: Jira**
13. `JiraService.search_issues_all` raising `JiraSearchError`, the description flattener, the Jira preview route through the same extraction with Jira keys as ref ids, mock mode as "not configured", and the "Import from Jira" control with the JQL prefilled from `jira_project_key`. Satisfies **AC-8**

**Slice 6: docs**
14. Update `docs/api.md`, any remaining `backend/services/AGENTS.md` lines, and `docs/compliance/data-flow.md`, `retention.md`, `system-description.md`; run `test_compliance_docs.py`. Satisfies **AC-26**

## Migration plan

**Strategy**: replace directly (no live data to move). The old service stores nothing; it reads a PDF at startup.
**Phases**:
1. Slice 1 ships the new tables, the new service, and the reworked read route together, and deletes the PDF and the singleton in the same change.
**Rollback**: revert the change and run `alembic downgrade -1`; the tables hold only new data.
**Risks**: after deploy, every project shows `N/A` until its team adds golden cases. The release note should say so.

## Consequences

**Positive**:
- Scores mean something: each project is judged against its own reference cases, and the hotel PDF can no longer leak into other projects.
- The Test Cases page gets faster: it reads stored scores instead of reparsing a PDF and recomputing on every load.
- Coverage gaps become visible for the first time.

**Negative / tradeoffs**:
- Every scoring run spends analysis role tokens (one call per test case with a candidate) and competes with other analysis agents in the same rate limit pool. A run over hundreds of cases takes minutes.
- LLM scores vary a little from run to run, so the same test case can move a few points without any change.
- One fingerprint covers the whole golden set, so fixing a typo in one golden case makes every score stale and the next default run rescores the whole project. Accepted for simplicity; a per golden case fingerprint is the upgrade if runs get expensive.
- A PDF or DOCX longer than 10 chunks (about 200,000 characters) must be split or converted to CSV, because extraction runs inside the preview request.
- LLM extraction from PDF, DOCX, and Jira can misread cases; the preview is the only guard, so a careless confirm stores bad golden cases.
- Scoring jobs live in memory: a restart loses a running job (saved scores stay), and the 409 guard holds only within one backend process.
- Five import formats, Jira, promote, and hand edits is a large surface to keep working.

**Neutral**:
- A new permission resource appears in the RBAC matrix; admins of existing databases get the grants from the seeder.
- Existing projects start with no golden set.

## Follow-up

- [ ] If teams run several backend workers, move the one run per project guard to the database (a persisted run row), which this spec chose not to store.
- [ ] Consider a nightly or post generation scoring trigger once token cost per run is measured.

## Rationale

Reasoning and options: see [rationale.md](rationale.md).
