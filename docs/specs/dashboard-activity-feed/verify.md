# 0021. Dashboard activity feed: how to verify

Start the backend (`uvicorn backend.main:app --reload --port 8000`) and the app (`pnpm --dir frontend dev`). Run once on the JSON provider and once on PostgreSQL (`alembic upgrade head` first).

1. **Thread (AC-1, AC-3, AC-7, AC-8, AC-12)**: sign in as an Admin, open a project dashboard, then in another tab run one approved test case. Within 30 seconds the Activity card shows "Started a run of …" and "Run of … passed in …" with your name, a relative time with the exact time on hover, and a coloured outcome. Click it: the execution page opens. Switch the release tab: the card does not change.
2. **Events (AC-4, AC-5)**: import requirements from a file, generate scenarios and test cases, edit a test case title, approve and reject, run a batch, file a bug to Jira. Each shows exactly one entry (two for a batch). Sign out and in, change a role: nothing new appears.
3. **Paging (AC-6)**: with more than 40 entries, press Load more twice while a batch runs; no entry repeats or is missing, and the button disappears at the end.
4. **All projects (AC-2, AC-9)**: on `/dashboard` the card sits beside Recent executions with project names. As a Tester assigned to one project, `GET /api/v1/dashboard/activity` returns only that project; `GET /api/v1/projects/<other>/activity` returns 403; without a login, 401.
5. **States (AC-13)**: a new project shows the empty message; stop the backend and wait 30 seconds: the entries stay with a "Couldn't refresh" note.
6. **Privacy (AC-10)**: the JSON of both routes has no `field_changes` key; force a run error and check its summary has no exception text.
7. **Tests**: `pytest -q` (route audit included), `pnpm --dir frontend test`, `pnpm --dir frontend test:e2e`.

## Verify: every event (tasks 2 to 5) · updated 2026-12-22
_Steps derived from the spec's acceptance criteria and its Value sourcing table. `/check verify` runs these; `/test` locks the durable ones._

### UI / manual
- [ ] Run one approved test case with **Run** → the card shows "Started a run of US01-TC01" and then "Run of US01-TC01 passed in 12 s", both with your name; clicking either opens that execution → AC-4, AC-8
- [ ] Run a batch of three test cases → exactly two entries, "Started a batch run of 3 test cases" and "Batch run finished: p passed, f failed, s skipped" (green when nothing failed, red otherwise); no per run entries; clicking opens the batch → AC-4, AC-8
- [ ] Start the same batch from chat → the entries name the chat user, not System → AC-4 (batch actor)
- [ ] Add a requirement by hand → "Added requirement {title}"; import a file of N requirements → one entry, "Imported N requirements from {file}"; import a Jira story → "Imported requirement {key} from Jira" → AC-4
- [ ] Generate scenarios, then test cases, for one requirement → "Generated n scenarios for {requirement title}" and "Generated n test cases for …"; clicking opens the list filtered to that requirement → AC-4, AC-8
- [ ] Save a test case without changing anything, then change only its status → no entry. Change its title → one "Edited test case {id} {title}" entry → AC-4 (changed values only)
- [ ] Save a script with only whitespace changes → no entry; change it → "Edited the script of {id}" → AC-4
- [ ] Generate a script from the Test Cases page (background job) → "Generated a Playwright script for {id}" by you, once it finishes → AC-4 (job actor)
- [ ] Approve and then reject a scenario and a test case, from the page and from chat → one Approvals entry per decision, with the person who decided; edit an approved test case (approval reset) → no Approvals entry → AC-4, AC-5
- [ ] Run an accessibility scan, a visual check, and an object repository scan → one Quality entry each, with page or element counts → AC-4
- [ ] Approve, approve all, reject, and revert visual baselines → "Approved the visual baseline of /path", "Approved n visual baselines", and so on → AC-4
- [ ] Run with self healing so a locator and a script are healed → "Self healing updated a locator on {page}" and "Self healing repaired the script of {id}", shown as Self healing; accept or reject a suggested heal → your name → AC-3, AC-4
- [ ] File a bug for a failed run → "Filed bug {key} in Jira for {id}" by you; with auto submit on → shown as Bug reporting agent; a Jira duplicate → "Linked bug for {id} to existing Jira issue {key}" → AC-3, AC-4
- [ ] Resolve that Jira issue (webhook) → "Jira marked {key} for retest on {id}", shown as Jira, on both the JSON provider and PostgreSQL → AC-4, AC-12
- [ ] Sign out and in, change a role, edit an object repository element, change the golden dataset → nothing new appears → AC-5

### Commands
- [ ] `pytest -q backend/tests/test_activity_feed_events.py backend/tests/test_activity_feed.py` → all pass → AC-4, AC-5, AC-11
- [ ] `pytest -q` → all pass (route audit and compliance docs included) → AC-9

### Acceptance-criteria coverage
- AC-3 (actor rules) · steps on heals and bugs
- AC-4 (one entry per catalog event) · every UI step above
- AC-5 (exclusions, no reset entries) · approvals and exclusion steps, `test_every_catalog_pair_has_a_writer`, `test_excluded_events_never_appear_even_with_a_summary`
- AC-8 (links) · run, batch, and generation steps
- AC-11 (a failed write never fails the action) · `test_a_feed_helper_that_fails_never_raises`
- AC-12 (both stores) · Jira retest step

## Verify: all projects feed (task 6) · updated 2026-12-22
_Adds the one value source step 4 above does not cover. `/check verify` runs these; `/test` locks the durable ones._

### UI / manual
- [ ] As an Admin, make an entry in two projects, then delete one of them → on `/dashboard` the deleted project's entries are gone and the other project's entries stay; `GET /api/v1/dashboard/activity` returns none from the deleted project → AC-2

### Commands
- [ ] `pytest -q backend/tests/test_activity_feed.py -k all_projects` → all pass (Admin sees every project, Tester sees only theirs, deleted project drops out, paging, 401, 422) → AC-2, AC-6, AC-9

### Acceptance-criteria coverage
- AC-2 (existing, accessible projects only) · deleted project step, step 4 above, `test_a_deleted_project_drops_out_of_the_all_projects_feed`
- AC-9 (login and `Dashboard.view`) · step 4 above, `test_the_all_projects_feed_refuses_without_a_login`

## Verify: browser test and docs (task 7) · updated 2026-12-22
_The browser test fakes every FastAPI answer, so it needs only the app. The test setup refuses a backend on Supabase: stop FastAPI or start it on a local database first._

### Commands
- [ ] `pnpm --dir frontend exec playwright test -c playwright.e2e.config.ts e2e/activity-feed.spec.ts` → 4 tests pass: project card in its own row with entries, links, Load more, and tabs that leave it alone; polling and the "Couldn't refresh" note; the empty and Retry states; the all projects card beside Recent executions with project names → AC-1, AC-2, AC-3, AC-6, AC-7, AC-8, AC-13

### Docs
- [ ] `docs/api.md` documents `GET /api/v1/projects/{id}/activity` and `GET /api/v1/dashboard/activity`, and both are in the route permission table → AC-14
- [ ] `docs/features/activity-feed.md` describes the card and its event catalog matches `FEED_EVENTS` in `backend/services/activity_feed.py` → AC-14

### Known, not from this feature
- `e2e/task-10-dashboard.spec.ts`, the dark theme accessibility check at 1024 px, fails on colour contrast of the green success pills. It fails the same way without this feature's changes.

### Acceptance-criteria coverage
- AC-1 (project card placement, tabs) · browser test 1
- AC-2 (all projects card placement, project names) · browser test 4, plus the task 6 steps
- AC-14 (docs) · the two docs steps

## Verify run · 2026-12-22 · closed by the engineer
_`/check verify` ran against a local backend on the JSON provider, driving the real app on port 3000._
- Met at runtime: AC-1, AC-2, AC-3, AC-5, AC-6, AC-7, AC-9, AC-10, AC-13; AC-4 for requirements, imports, generation, edits, approvals, runs, batches, scans, and visual decisions; AC-8 for every link type.
- Skipped by the engineer: AC-12 on PostgreSQL. Run `pytest -q backend/tests/test_activity_feed.py backend/tests/test_activity_feed_events.py` with `TEST_DATABASE_URL` set to a local PostgreSQL to prove it.
- Not exercised at runtime (pytest only): Jira, bug filing, heals, and chat started runs; the deleted record state of AC-8 (the JSON provider keeps a deleted run readable).
- The feature was marked done on the same day; `/test` was skipped.
