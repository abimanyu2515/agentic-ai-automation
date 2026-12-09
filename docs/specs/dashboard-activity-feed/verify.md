# 0021. Dashboard activity feed: how to verify

Start the backend (`uvicorn backend.main:app --reload --port 8000`) and the app (`pnpm --dir frontend dev`). Run once on the JSON provider and once on PostgreSQL (`alembic upgrade head` first).

1. **Thread (AC-1, AC-3, AC-7, AC-8, AC-12)**: sign in as an Admin, open a project dashboard, then in another tab run one approved test case. Within 30 seconds the Activity card shows "Started a run of …" and "Run of … passed in …" with your name, a relative time with the exact time on hover, and a coloured outcome. Click it: the execution page opens. Switch the release tab: the card does not change.
2. **Events (AC-4, AC-5)**: import requirements from a file, generate scenarios and test cases, edit a test case title, approve and reject, run a batch, file a bug to Jira. Each shows exactly one entry (two for a batch). Sign out and in, change a role: nothing new appears.
3. **Paging (AC-6)**: with more than 40 entries, press Load more twice while a batch runs; no entry repeats or is missing, and the button disappears at the end.
4. **All projects (AC-2, AC-9)**: on `/dashboard` the card sits beside Recent executions with project names. As a Tester assigned to one project, `GET /api/v1/dashboard/activity` returns only that project; `GET /api/v1/projects/<other>/activity` returns 403; without a login, 401.
5. **States (AC-13)**: a new project shows the empty message; stop the backend and wait 30 seconds: the entries stay with a "Couldn't refresh" note.
6. **Privacy (AC-10)**: the JSON of both routes has no `field_changes` key; force a run error and check its summary has no exception text.
7. **Tests**: `pytest -q` (route audit included), `pnpm --dir frontend test`, `pnpm --dir frontend test:e2e`.
