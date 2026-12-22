# Verify: Quality refinement before review · spec 0027 · 2026-12-22
_Steps derived from spec 0027 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

Setup:
- Run `alembic upgrade head` (PostgreSQL) or start on the JSON store, then start the backend and the app.
- One project with a target URL and one requirement. Sign in as a Project Manager. Keep the default `refinement` settings.

## UI / manual
- [ ] Generate scenarios → each row shows a quality badge; hover it → initial and final score, rounds, stop reason → AC-1, AC-10, AC-12
- [ ] The activity panel shows "Quality check of N scenario(s): avg … → …", with no content → AC-11
- [ ] Approve the scenarios and generate test cases → badges on every test case; every one is still "Needs review" → AC-7, AC-12
- [ ] Expand a waiting test case → Reject with feedback → type a reason → Reject → the row is rejected → AC-14
- [ ] `GET /api/v1/projects/<id>/generation-feedback` → the rejection with its reason and quality score → AC-13, AC-17
- [ ] Generate test cases again → the LangSmith trace or the logged prompt of the test case designer holds the reason inside `<reviewer_feedback>`; the judge prompt does not → AC-16
- [ ] Approve a test case and generate its script → "Script quality" badge beside the AI script label → AC-8, AC-12
- [ ] On a safe test environment, generate a script with the Generate Script button → the activity panel shows the trial run, then either "refined and passed its trial run · scored A → B" or that no rewrite scored higher and passed → the saved script is one that passed a trial run → AC-8a
- [ ] Edit that script by hand and save → the Script quality badge disappears; refresh after about half a minute → a new score, the script unchanged → AC-8b
- [ ] Draft a bug from a failed run → the bug panel shows a quality badge → AC-10, AC-12
- [ ] Settings → Quality refinement → set Refinement Off → save → generate again → no badge and no judge calls in the token usage page → AC-6, AC-18
- [ ] Settings → set target score 120 → save → refused → AC-18

## Commands
- [ ] `pytest -q backend/tests/test_quality_refinement.py` → all pass → AC-1 to AC-17, AC-8b
- [ ] `pytest -q backend/tests/test_workflow_service_langgraph.py backend/tests/test_script_trial.py` → pass → AC-8a
- [ ] `pytest -q backend/tests/test_route_audit.py backend/tests/test_compliance_docs.py backend/tests/test_sqlite_schema_sync.py` → pass → AC-17, AC-19
- [ ] `pnpm --dir frontend test` and `pnpm --dir frontend build` → pass → AC-12, AC-14, AC-18
