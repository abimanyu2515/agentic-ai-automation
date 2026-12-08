# Verify: Golden dataset per project · spec 0023 · 2026-12-08
_Steps derived from spec 0023 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

Setup:
- Run `alembic upgrade head` (PostgreSQL) or start on the JSON store, then start the backend.
- Use two projects, A and B, each with a few generated test cases (some approved). Sign in as a Project Manager, and keep a Stakeholder login for the permission checks.
- Leave the `JIRA_*` env vars unset for mock mode, or point project A at a test Jira project.
- A small CSV with 3 golden cases that reword three of project A's test cases.

## UI / manual
- [x] Open Test Cases in a project with no golden cases → every row shows `N/A`, Score is disabled with "Add golden cases first" → AC-2
- [x] Download CSV template → five headers and one example row → AC-12
- [x] Import the CSV → the preview lists 3 rows; edit one title; Confirm with Merge → the panel shows 3 golden cases, source upload, no AI label → AC-3, AC-9, AC-24
- [x] Import a CSV with one row missing steps and two rows sharing a ref id → those rows show their errors; Confirm → the response counts them as skipped → AC-4
- [x] Import again with Replace all → the dialog states how many cases (by source) will be deleted and added; cancel changes nothing → AC-10
- [x] Score against golden → a progress count runs and scores fill in; hover a score → verdict, reason, matched golden ref id, model and prompt → AC-15, AC-18, AC-21, AC-24
- [x] Edit a scored test case → its score greys out with "stale, rescore". Run Score again (no Rescore all) → only stale and unscored cases are scored → AC-15, AC-20
- [x] Summary shows the count, average, and coverage gaps; the gaps filter lists golden cases no test case matched → AC-22
- [x] Tick two test cases (one approved, one not) → Promote to golden → one promoted, one skipped "not approved". Score → the promoted test case is not matched to its own copy → AC-14, AC-17
- [x] Add, edit, and delete a golden case by hand; Delete all asks for confirmation → AC-13
- [x] Import a DOCX test plan → the preview rows carry the AI label; confirm → the list shows the AI label → AC-7, AC-24
- [x] Import from Jira → the JQL box is prefilled with the project's key and `issuetype = Test`; preview rows have Jira keys as source → AC-8
- [x] Open project B → its panel is empty and its column shows `N/A` → AC-1
- [x] Tab through the panel, preview modal, and Score controls → every control is reachable and named

## Commands
- [ ] `pytest -q backend/tests/test_golden_dataset_service.py backend/tests/test_golden_dataset_route.py backend/tests/test_golden_scoring.py backend/tests/test_golden_repository.py` → all pass → AC-1 to AC-25
- [x] `pytest -q backend/tests/test_route_audit.py backend/tests/test_compliance_docs.py` → pass → AC-23, AC-26
- [x] `git ls-files | grep Sample-TestCases` → nothing; `grep -rn get_golden_dataset_service backend` → nothing → AC-1
- [x] `GET /projects/<A>/golden-cases/<golden id of B>` → 404 → AC-1
- [x] `POST .../golden-scoring-runs` in a project with no golden cases → 422 → AC-2
- [x] Upload an 11 MB file → 413; upload a `.txt` → 415; upload a CSV without a `steps` column → 422 naming `steps` → AC-3, AC-5
- [x] Upload a JSON file with `{"cases": [...]}` → preview rows with no AI label → AC-6
- [x] Upload a scanned (image only) PDF → 422 "no text found" → AC-7
- [x] Import confirm that would take the project past 2,000 cases → 422, count unchanged → AC-11
- [x] `DELETE .../golden-cases` without `confirm=true` → 400 → AC-13
- [x] Start two scoring runs quickly → the second answers 409 with the first `run_id` → AC-16
- [x] With a stub LLM that fails twice for one case → the run ends `completed`, `failed_count` 1, that case keeps its old score → AC-19
- [x] A test case with no golden case above 0.2 similarity → score 0, `no_match`, empty `ai_provenance`, and the stub LLM was not called → AC-17
- [ ] As a Stakeholder: `GET` golden cases and the comparison succeed; import, promote, run start, and delete answer 403 → AC-23
- [x] The audit log has entries for import confirm, delete all, promote, and run start (module `GOLDEN_DATASET`) → AC-25
- [x] With a stub that makes the worker raise outside a single case → the run ends `failed`, and a new start succeeds (no lingering 409) → AC-16
- [x] As a custom role with `TestCases.view` but no `GoldenDataset` grant → the Test Cases page loads and the comparison answers 200 → AC-23
- [x] Upload a PDF over 10 chunks of text → 422 "document too large"; a Jira JQL with a syntax error → 422 with Jira's message → AC-7, AC-8

## Added by /develop, Slice 1 · 2026-12-08
- [x] Sign in as a Stakeholder on project A → `GET /golden-cases` answers 200, `GET /testcases/golden-dataset-comparison` answers 403 (it stays on `TestCases.view`, which a Stakeholder lacks) → AC-23
- [x] Upload `cases.txt` to the import preview → 415; upload a CSV over 10 MB → 413, and nothing is stored → AC-5
- ~~Upload a `.pdf` or `.docx` before Slice 4 lands → 422 "PDF and DOCX import is not available yet"~~ (superseded by Slices 4 and 5: PDF and DOCX now go through LLM extraction, see below)
- [x] Start a scoring run, restart the backend while it runs → polling the run answers 404 "run not found"; scores saved before the restart still show in the column → AC-19

## Added by /develop, Slices 4 to 6 · 2026-12-08
### UI / manual
- [x] Import a DOCX whose test cases sit in a table → the preview rows hold the table text (steps and expected results from the cells), each with the AI label, and the note "These rows were read from the source by AI" shows → AC-7, AC-24
- [x] Import a PDF → the Import file button reads "Reading the document…" until the preview opens; the confirmed cases show source File and the AI label; edit one → it keeps the label, marked as edited by you → AC-7, AC-24
- [x] With an empty `JIRA_API_TOKEN`, open Import from Jira and Preview → the dialog shows "Jira is not configured" and nothing opens → AC-8
- [x] On a project with no `jira_project_key`, open Import from Jira → the JQL box is empty → AC-8
- [x] Preview a JQL that finds no issues → the preview says "Nothing was found to import" and Confirm is disabled → AC-8
- [x] Import the same JQL twice with Merge → the second confirm reports updated, not added; each case's ref id and source ref are its Jira key, and the source shows Jira → AC-8, AC-9
- [x] Import from Jira with Replace on a project with hand written cases → the dialog names the counts it deletes before anything is sent → AC-10
### Commands
- [x] With a stub LLM that fails twice on one chunk, `GoldenDatasetService(extractor=GoldenExtractor(llm=stub)).preview_upload("a.docx", data)` → `GoldenImportError` 422 "extraction failed", and no rows come back → AC-7
- [x] `GoldenExtractor(config=ExtractionConfig(chunk_chars=1000, max_chunks=2)).extract_document(["x " * 400] * 3)` → `ExtractionError` "document too large, split it or use CSV" before any LLM call → AC-7
- [x] A stub extractor answer with more than `max_cases` rows → the preview keeps the first `max_cases` and `warnings` names how many were dropped → AC-7
- [x] A Jira extraction answer naming an issue label that is not in the chunk (for example `I9`) → retried once, then 422 "extraction failed" → AC-8
- [x] `JiraService.search_issues_all` against a Jira that answers 400 → `JiraSearchError` carrying Jira's `errorMessages`; the route answers 422 with that text → AC-8
- [x] `adf_to_text` on a description with paragraphs, a bullet list, and a hard break → plain text with line breaks and `- ` list items → AC-8
- [x] `pytest -q backend/tests/test_compliance_docs.py` → pass; `docs/api.md` has the Golden Dataset section with the Jira preview route → AC-26
### Value sourcing
- [x] Jira issue text: an issue whose description is ADF JSON and one whose description is a plain string → both reach the extraction prompt as text → AC-8
- [x] Jira row `ref_id` and `source_ref`: confirm a Jira preview → each stored case's `source_ref` is its own key, not the JQL → AC-8
- [x] Prefilled JQL: set `jira_project_key` to `QA` → the box reads `project = QA AND issuetype = Test` → AC-8
- [x] `ai_provenance` per row: confirm a `.docx` preview → kept; confirm the same rows with `source_ref` ending in `.csv` → dropped to `{}` → AC-24
