# Verify: Approval enforcement · spec 0015 · 2026-12-04

Setup: start the backend and the workspace with the same `WORKSPACE_WEBHOOK_SECRET`. Sign in as a Tester and as a Project Manager of the same project.

## Commands
- [x] `pytest -q backend/tests/test_approval_enforcement.py` passes. → AC-1 to AC-8, AC-11
- [x] `pytest -q backend/tests/test_chat_action_catalog.py` passes. → AC-2, AC-6, AC-7
- [x] `pytest -q backend/tests/test_test_data_workflow.py backend/tests/test_workflow_service_langgraph.py` passes. → AC-5, AC-9, AC-10
- [x] `npx playwright test e2e/approval-enforcement.spec.ts --project=chromium` in `backend/` passes. → AC-2, AC-6, AC-7, AC-10
- [x] `pytest -q` is green and `pnpm --dir backend/playwrightt build` succeeds.

## Real servers and browser runs
Done on a throwaway copy of the app with its own database and a small local page.

- [x] A single run, a backend batch and a workspace run of unapproved test cases answer 409, and no run is saved. → AC-2, AC-4
- [x] A Tester gets 403 on approve. A Project Manager approves, and the name and time are stored. → AC-6, AC-7
- [x] The same three runs pass after the approval. A changed script is refused in the workspace. → AC-2, AC-4
- [x] A Tester edits a step. The test case goes back to `needs_review`, all three runs are refused again, and the audit log has the approvals and the reset. → AC-7, AC-8
- [x] The workspace page names the unapproved test cases and disables Run, also with `auto_run=1`. The editor of an approved test case is read only. → AC-4

## UI / manual
- [x] Run TestDataAgent with a real requirement, approve some of the 20 test cases, generate their scripts, and run them. → AC-5, AC-10
- [x] Approve and run a test case from chat with a real LLM. → AC-2, AC-6
