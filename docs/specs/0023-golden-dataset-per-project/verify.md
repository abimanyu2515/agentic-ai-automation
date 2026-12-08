# Verify: Golden dataset per project · spec 0023 · 2026-12-08
_Steps derived from spec 0023 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

Setup:
- Run `alembic upgrade head` (PostgreSQL) or start on the JSON store, then start the backend.
- Use two projects, A and B, each with a few generated test cases (some approved). Sign in as a Project Manager, and keep a Stakeholder login for the permission checks.
- Leave the `JIRA_*` env vars unset for mock mode, or point project A at a test Jira project.
- A small CSV with 3 golden cases that reword three of project A's test cases.

## UI / manual
- [ ] Open Test Cases in a project with no golden cases → every row shows `N/A`, Score is disabled with "Add golden cases first" → AC-2
- [ ] Download CSV template → five headers and one example row → AC-12
- [ ] Import the CSV → the preview lists 3 rows; edit one title; Confirm with Merge → the panel shows 3 golden cases, source upload, no AI label → AC-3, AC-9, AC-24
- [ ] Import a CSV with one row missing steps and two rows sharing a ref id → those rows show their errors; Confirm → the response counts them as skipped → AC-4
- [ ] Import again with Replace all → the dialog states how many cases (by source) will be deleted and added; cancel changes nothing → AC-10
- [ ] Score against golden → a progress count runs and scores fill in; hover a score → verdict, reason, matched golden ref id, model and prompt → AC-15, AC-18, AC-21, AC-24
- [ ] Edit a scored test case → its score greys out with "stale, rescore". Run Score again (no Rescore all) → only stale and unscored cases are scored → AC-15, AC-20
- [ ] Summary shows the count, average, and coverage gaps; the gaps filter lists golden cases no test case matched → AC-22
- [ ] Tick two test cases (one approved, one not) → Promote to golden → one promoted, one skipped "not approved". Score → the promoted test case is not matched to its own copy → AC-14, AC-17
- [ ] Add, edit, and delete a golden case by hand; Delete all asks for confirmation → AC-13
- [ ] Import a DOCX test plan → the preview rows carry the AI label; confirm → the list shows the AI label → AC-7, AC-24
- [ ] Import from Jira → the JQL box is prefilled with the project's key and `issuetype = Test`; preview rows have Jira keys as source → AC-8
- [ ] Open project B → its panel is empty and its column shows `N/A` → AC-1
- [ ] Tab through the panel, preview modal, and Score controls → every control is reachable and named

## Commands
- [ ] `pytest -q backend/tests/test_golden_dataset_service.py backend/tests/test_golden_dataset_route.py backend/tests/test_golden_scoring.py backend/tests/test_golden_repository.py` → all pass → AC-1 to AC-25
- [ ] `pytest -q backend/tests/test_route_audit.py backend/tests/test_compliance_docs.py` → pass → AC-23, AC-26
- [ ] `git ls-files | grep Sample-TestCases` → nothing; `grep -rn get_golden_dataset_service backend` → nothing → AC-1
- [ ] `GET /projects/<A>/golden-cases/<golden id of B>` → 404 → AC-1
- [ ] `POST .../golden-scoring-runs` in a project with no golden cases → 422 → AC-2
- [ ] Upload an 11 MB file → 413; upload a `.txt` → 415; upload a CSV without a `steps` column → 422 naming `steps` → AC-3, AC-5
- [ ] Upload a JSON file with `{"cases": [...]}` → preview rows with no AI label → AC-6
- [ ] Upload a scanned (image only) PDF → 422 "no text found" → AC-7
- [ ] Import confirm that would take the project past 2,000 cases → 422, count unchanged → AC-11
- [ ] `DELETE .../golden-cases` without `confirm=true` → 400 → AC-13
- [ ] Start two scoring runs quickly → the second answers 409 with the first `run_id` → AC-16
- [ ] With a stub LLM that fails twice for one case → the run ends `completed`, `failed_count` 1, that case keeps its old score → AC-19
- [ ] A test case with no golden case above 0.2 similarity → score 0, `no_match`, empty `ai_provenance`, and the stub LLM was not called → AC-17
- [ ] As a Stakeholder: `GET` golden cases and the comparison succeed; import, promote, run start, and delete answer 403 → AC-23
- [ ] The audit log has entries for import confirm, delete all, promote, and run start (module `GOLDEN_DATASET`) → AC-25
- [ ] With a stub that makes the worker raise outside a single case → the run ends `failed`, and a new start succeeds (no lingering 409) → AC-16
- [ ] As a custom role with `TestCases.view` but no `GoldenDataset` grant → the Test Cases page loads and the comparison answers 200 → AC-23
- [ ] Upload a PDF over 10 chunks of text → 422 "document too large"; a Jira JQL with a syntax error → 422 with Jira's message → AC-7, AC-8
