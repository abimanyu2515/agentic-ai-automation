# Verify: AI transparency · spec 0017 · 2026-12-05

## Commands
- [x] `pytest -q backend/tests/test_ai_provenance.py` passes: collector, 429 failover model, prompt hashes, worker threads, agents, hand edits, Jira story text, report line, SQL mapping. → AC-2, AC-3, AC-4, AC-6
- [x] `pytest -q backend/tests/test_bug_reports.py backend/tests/test_log_analysis.py` passes: labelled LLM drafts and analyses, unlabelled fallbacks, Jira bug text (reviewed, edited, auto-filed, rules). → AC-2, AC-3, AC-6
- [x] `npx playwright test e2e/ai-transparency.spec.ts --project=chromium` in `backend/` passes: chat title and notice, AI pills with model and prompt on hover, the edited label, the "model not recorded" label. → AC-1, AC-4, AC-5
- [x] `npx playwright test e2e/approval-enforcement.spec.ts --project=chromium` still passes.
- [x] `alembic upgrade head`, `downgrade -1` and `upgrade head` again on the development database.
- [x] `pytest -q` is green.

## Fake provider
A local OpenAI compatible endpoint, called through real litellm, with a throwaway JSON store.

- [x] ScenarioAgent and TestCaseAgent store the model and `scenario_prompt@…` / `test_case_prompt@…`. A hand edit of the steps records the editor. A bug draft's Jira line reads "Drafted by AI (gpt-4o). Reviewed and filed by Priya Reviewer." Nothing was sent to Jira. → AC-2, AC-4, AC-6

## UI / manual
- [x] Generate scenarios, test cases and a script with a real LLM, and check the labels and hover text in the app. → AC-5
- [x] Submit a bug to a real Jira project and read the description there. → AC-6
- [x] Open the HTML and PDF report of a run with the legacy report engine and read the step text note. → AC-6
