# Verify: Next.js frontend · spec 0014 · written 2026-12-04

_The parity list for AC-11, plus the checks that are easy to miss. Do each parity row in the old app and the new app, and compare. Before you build a view, read its old code and add any behavior missing here. If an old view changes during the rewrite, add a row._

## Parity list

**Shell**
- [ ] Sidebar shows the same items per role, except the two fixes in *Permission map*. Ctrl+B and the button collapse it, and the choice is remembered
- [ ] Project picker with search, Exit Project, release and cycle pickers, theme switch, user name and role, Logout
- [ ] Create Requirement button in the top bar, hidden without `Requirements.create`

**Projects**
- [ ] Search, select, and create with target URL and line of business. Missing, invalid, and duplicate URLs show the spec 0002 errors on the right field

**Dashboard**
- [ ] All projects view for Superadmin and Admin. Project, release, and cycle scope for a project
- [ ] Every metric, chart, and workflow timeline. Create a release and a cycle. The activity feed, the trend badges, and the health footer are dropped on purpose (see task 10, *Intended changes*)
- [ ] ~~Requirement documents: show, hide, and open~~ Dropped on purpose: the old section showed hardcoded samples for one project ID and opened nothing (see task 10, *Intended changes*)
- [ ] Accessibility scans: start, progress, report, bug link (spec 0011)
- [ ] Visual checks: start, progress, baselines, compare, approve, reject, approve all (spec 0013)

**Requirements**
- [ ] Create, upload a file, import a Jira story, generate the backlog, sync to Jira, agent activity panel

**Scenarios**
- [ ] Requirement search and picker, count, generate with the replace or add choice, agent activity panel
- [ ] Approve, reject, edit, duplicate, delete, notes, Jira sync, bulk approve and reject
- [ ] Positive and negative cases are told apart by `path_type`, including test data types such as `positive` and `boundary` (AC-28)

**Test cases**
- [ ] Generate and evaluate, edit, delete, notes, approve, reject, bulk actions
- [x] Golden dataset: upload a PDF and a CSV, replace, remove, the Golden match column and its popover, "No match" rows (never a made up number, in both apps), and no upload button without `Projects.edit` (AC-24 to AC-27). The old column never worked before 2026-12-05, so compare both apps after task 6a, not against the old behavior
- [ ] Framework picker, one script, scripts for all approved cases, validation status, test data for one case
- [ ] Run with self healing, healing badges, script diff, accept, reject, revert
- [ ] Run Selected Batch (workspace) and Run Selected on Backend

**Test data**
- [ ] Run for a requirement, see the dataset and generated cases, then generate scripts and run

**Object repository**
- [ ] Pages and elements: create, edit, rename, delete, locators, scores, health, Scan now, Healing section
- [ ] Four cards: Scan the site (live status), Add a page, Review elements that need attention (counts, opens the first broken page, then one to review, then the first suggestion), Healed by self healing (count and the latest key)
- [ ] Pages list: search by name or pattern, five rows until **Show all**, health bar, detection score (90% green, 70% amber, else red, "Not run yet"), status badge, delete page with the count of scripts that still reference it
- [ ] Elements: health chips with counts (empty ones disabled), search by key, text, or Playwright call, expand a row for locators in order and the Healing section, copy the key, "edited" tag
- [ ] Element dialog: key preview, type, description, up to 5 locators that move up and down, accessible name for `role`, **Exact match** for `role`, `label`, `text`, the Playwright preview, the rename toast with the count of rewritten scripts, server errors joined with "; "
- [ ] Heal decisions in the dialog: Accept and Reject a suggestion, Revert (asks first) an applied or accepted heal

**Documents**
- [ ] Upload with type and size errors, index status updates, delete, sources
- [ ] Drop or choose a file (PDF, DOCX, TXT, MD, CSV, XLSX). The status line says "Uploading", then "uploaded. Indexing runs in the background", or "Upload failed:" with FastAPI's reason. The list asks again every 5 seconds while a file is Pending or Indexing, and shows the indexing error under a Failed badge

**Jira traceability**
- [ ] Every link and status shown today
- [ ] One card per scenario of the chosen requirement: name, Jira key as a link (new tab) or "Not Linkable", and the status (Done, In Progress, Sync Pending or Pending, Sync Failed or Failed, else the raw word), from the last sync result first. No sync button here, as before

**Workspace**
- [ ] Open from one test case, from a batch, and with none chosen. Edit, save, freeze, and upload test data
- [ ] Run, pause, resume, stop, rerun, queue, live view, timeline, logs, screenshots, video, trace

**Executions**
- [ ] List, delete one, delete all failed, triage details, open a bug report, healing runs section
- [ ] Observer page live and finished, for a single run, a healing run, an interrupted run, and a batch. A batch that is no longer tracked shows its message (spec 0012)

**Bugs**
- [ ] Review, edit, and submit a draft to Jira. Duplicates and errors show as today

**Reports**
- [ ] All filters and clear, PDF, HTML, JUnit, and the batch report

**LangSmith and token utilization**
- [ ] LangSmith traces
- [ ] Usage and cost charts, breakdowns, call log, export, budget, and pricing

**Settings**
- [ ] General (with LLM roles and no keys shown), external tools, project settings with masked passwords, roles and permissions, users, audit logs, admin reset

**Chat**
- [ ] Open state and thread kept, streamed replies, stop, retry, threads, action cards, typed `DELETE`, result links, context line

## Checks that are easy to miss

- [x] During the overlap, `GET http://localhost:8000/.env.local` → 404 → AC-4
- [ ] Sign in on `localhost:8000`, then click a workspace link in the old UI → the workspace opens without a second login → AC-4
- [x] `GET http://localhost:3000/artifacts/<execution id>/report.html` → 404, also when signed in → AC-8
- [x] Open the app on `http://127.0.0.1:3000` → it moves to `localhost` → AC-5
- [x] `/login?next=https://example.com` and `/login?next=//example.com` → stay inside the app after sign in → AC-5
- [x] Sign in, then search `localStorage` and `sessionStorage` for tokens → none → AC-5
- [ ] A run page left open for over 15 minutes → the stream, screenshots, and video still load → AC-6
- [ ] Leave the workspace idle for over 15 minutes, then press Run → it starts, with one `/auth/refresh` call → AC-6
- [ ] Cut the connection of a run stream → "Reconnecting", then live again. Expire both tokens first → the sign in dialog, not an endless retry → AC-6
- [ ] Sign in as A in the old UI and as B in the new app → the old tab still acts as A, and its workspace link runs as B, as documented → AC-4
- [ ] Before cutover, open a link with `auto_run=1` → it asks first, and nothing runs until you click → AC-4
- [x] A role with `Requirements.view` but no `Dashboard.view` → Requirements opens, and the dashboard says which permission is missing → AC-12
- [ ] Use "Reset demo data" during a workspace run → its evidence folder is still there → AC-3
- [ ] Rerun a backend run, a batch, and a workspace run → each starts a new run of the same kind → AC-9
- [ ] Change a file under `frontend/lib/playwright/` in dev mode during a run → no second queue, and the run is still listed → AC-16
- [ ] Open a workspace link with `auto_run=1` after cutover → nothing runs → AC-22
- [ ] Open `http://localhost:8000/#/executions` after cutover → the Executions page of the last project → AC-22

## Run paths from the new folder (AC-2)

_Run each path once for real, with both servers started and a project whose target app is reachable. New files must land under `frontend/`, and nothing new under `backend/playwrightt/`._

- [ ] Workspace run: open a test case in the workspace and press **Execute Script** → it finishes, and its evidence is in `frontend/public/artifacts/<execution id>/` → AC-2
- [ ] Single run: press **Run with self healing** on a test case whose locator is broken → it runs, tries to heal, and reruns, and its files are in `frontend/artifacts/<test case id>/` → AC-2
- [ ] Backend batch: select two test cases and press **Run Selected on Backend** → both finish, and the batch report opens → AC-2
- [ ] Live verified script generation: generate a script for an approved test case → the job ends with a script checked against the live app → AC-2
- [ ] Script validation: during that generation, the type check runs → no "module not found" error, and no `.spec.ts` file is left in `frontend/artifacts/.validation/` → AC-2
- [ ] Object harvest: after a workspace run and a single run → the pages they visited are in the object repository, with no `[OBJREPO-HARVEST]` warning in the log → AC-2
- [ ] Accessibility scan: start a scan from the dashboard → it finishes with a report → AC-2
- [ ] Visual check: start a check on a page with an approved baseline → it is compared with that baseline, and asks for no new approval → AC-2, AC-3
- [ ] `git grep -n playwrightt -- ':!docs' ':!backend/database'` → only the `.gitignore` entry for the old folder, and `testdata-implemention-summary.md`, which records history → AC-2

## Value sourcing

- [ ] The run guard answer comes from FastAPI: remove `Executions.create` from the role, and the next run gets 403 without a new login → AC-7
- [ ] The project of an execution is not taken from the browser: ask for another project's execution from your own project's page → 403 → AC-7
- [ ] Chat sends the old view names: open Test cases and check that the request has `testcases` → AC-17
- [ ] Report links use `playwright.workspace_url`: change it, build a report, and its link changes → AC-9

## Scenarios and test cases (task 6, updated 2026-12-05)

_Steps for the Scenarios and Test cases pages and their review queues. `e2e/scenarios.spec.ts` and `e2e/test-cases.spec.ts` lock most of them with a made up FastAPI. Do the manual ones with both servers and a real project._

### UI / manual
- [ ] Open Scenarios, choose a requirement → the address gets `?requirement=`, reload keeps it, and a link to a requirement of another release still opens → AC-12
- [ ] Generate scenarios on a requirement that has some → it asks Add or Replace. Leave the page while it runs and come back → the button still says Generating, and the new scenarios show when it ends → AC-11, AC-16
- [ ] Open the scenario review queue → only scenarios that are neither approved nor rejected, from every requirement, each with its requirement named → AC-13
- [ ] Bulk approve in a queue where one item fails (a role without access to it) → the others are saved and leave, the failed one stays selected with its reason → AC-13
- [ ] Reject an approved scenario → it asks first, because its test cases are deleted → AC-11
- [ ] Open Test cases → only test cases of approved scenarios of the chosen requirement show. A requirement whose approved scenarios all have an approved test case → Generate is off and says why → AC-11
- [ ] Generate and evaluate test cases, then leave and come back → still running, and the activity panel shows the agents' steps → AC-16
- [ ] Open the test case review queue → test cases with `pending` or `needs_review` whose scenario is approved, across requirements, with requirement and scenario named → AC-13
- [ ] Edit a test case: empty steps are refused, blank lines are dropped, and a score of 95 is saved as 0.95 → AC-11
- [ ] Generate a script with each framework choice → the job is followed until it ends, and the row shows the validation badge → AC-11
- [ ] On a project that is not a safe test environment → the script check button is off and says why. Turn the setting on, run the check → it asks first, then counts finished scripts and lists each status, attempts, and diagnostic → AC-11
- [ ] A test case with a suggested script repair → "Script suggestion" badge, the diff marks removed and added lines in text (not only color), Accept works, and Revert asks first → AC-11
- [ ] **Run with self healing** → opens `/projects/<id>/executions/<execution id>`, which offers the old observer until task 8 → AC-11, AC-14
- [ ] Select test cases without scripts and press **Run Selected Batch** → the missing scripts are written first (progress in the button), then the workspace opens with `test_case_ids` and the chosen cycle → AC-11, AC-15
- [ ] **Run Selected on Backend** with a cycle chosen → the batch counts toward that cycle, and `/projects/<id>/batches/<batch id>` opens → AC-11
- [ ] **Generate test data** on one test case → 20 data sets show in its row, in a table that scrolls inside itself → AC-11
- [x] A role with only the view permissions → no checkbox, decision, edit, delete, script, run, or comment control on either page → AC-10
- [ ] A custom role with `TestCases.edit` but no `Playwright.create` → no **Generate test data** on any row → AC-10
- [ ] A custom role with `Executions.create` and `Playwright.view` but no `Playwright.create`: select test cases that all have scripts → both run buttons work. Add one without a script → both are disabled and name `Playwright.create`, and nothing was written or started → AC-10
- [ ] The same role without `Playwright.view` → **Run Selected Batch** is hidden, **Run Selected on Backend** still shows → AC-10
- [ ] Both pages and both queues at 1024 px in both themes, by keyboard alone → no sideways page scroll, focus visible, and a decided row hands the focus to the list → AC-21

### Commands
- [x] `pnpm --dir frontend test` → `tests/scenarios.test.ts` and `tests/test-cases.test.ts` pass → AC-23
- [x] `pnpm --dir frontend exec playwright test -c playwright.e2e.config.ts e2e/scenarios.spec.ts e2e/test-cases.spec.ts` with the app running → 16 pass, including axe at 1024 px in both themes → AC-10, AC-13, AC-16, AC-21
- [x] `pnpm --dir frontend build` → passes, and lists `/projects/[projectId]/test-cases` and `/test-cases/review` → AC-23

### Value sourcing
- [ ] Scenario review queue reads `approved` and `rejected` from `GET /projects/{id}/scenarios`: approve one in the old UI, reload the queue → it is gone → AC-13
- [ ] Test case review queue reads `evaluation_status` and the parent scenario: un-approve the scenario of a waiting test case → the test case leaves the queue → AC-13
- [ ] Review actions save through the `PUT` routes, one request per item: watch the network panel during a bulk approve of three → three `PUT` requests with `{evaluation_status: "approved"}` → AC-13
- [ ] Positive or negative comes from `path_type`: a scenario with `boundary` and one with an empty value both show Negative, `positive` shows Positive → AC-28
- [ ] The safe environment switch comes from `is_safe_test_environment` in `GET /projects/{id}`: change it in settings, reload Test cases → the script check follows → AC-11
- [ ] The batch cycle comes from the chosen cycle, not a stored one: choose no cycle → the workspace address has no `test_cycle_id` → AC-15

### Acceptance criteria coverage
- AC-10 · role with view only, both pages, and the three custom role steps for buttons that call more than one route · AC-11 · every step above · AC-12 · requirement in the address · AC-13 · both queues and bulk partial failure · AC-15 · workspace batch link · AC-16 · generation goes on after leaving · AC-21 · 1024 px, keyboard, axe · AC-23 · unit tests and build · AC-28 · `path_type`

## Test data page (task 6, added 2026-12-05)

_Steps for `/projects/<id>/test-data`, the old `#/testdatagent` view. `e2e/test-data.spec.ts` locks most of them with a made up FastAPI. Do the manual ones with both servers and a real project._

### UI / manual
- [ ] Open the old `http://localhost:8000/#/testdatagent` link with a last project → it lands on `/projects/<id>/test-data` → AC-11
- [ ] Choose a requirement, press **Run TestDataAgent** → the activity panel shows the agent's steps, then a card with "Generated and saved 20 test data rows and approved test cases", the positive, negative, and boundary counts, the assumptions, and a table of 20 rows that scrolls inside itself → AC-11
- [ ] **Download generated CSV** → a file `test-data-<requirement id>.csv` with the same rows → AC-11
- [ ] Open Test cases for that requirement → the 20 new test cases are there and approved. Write their scripts and run them from there, as the page text says → AC-11
- [ ] Start a run, open another page, come back → the button still says "Generating test data and cases", and the result shows when it ends → AC-16
- [ ] A run that fails (stop FastAPI's LLM key, or a requirement the agent cannot read) → a "TestDataAgent failed" box with the server's reason, and no toast as well → AC-11
- [x] A role without `TestCases.create` → no run button. The **TestDataAgent** link on Test cases is hidden too → AC-10
- [ ] The page at 1024 px in both themes, by keyboard alone → the table region takes focus and scrolls, no sideways page scroll → AC-21

### Commands
- [x] `pnpm --dir frontend test` → `tests/test-data.test.ts` passes → AC-23
- [x] `pnpm --dir frontend exec playwright test -c playwright.e2e.config.ts e2e/test-data.spec.ts` with the app running → 2 pass, including axe → AC-10, AC-16, AC-21
- [x] `pnpm --dir frontend build` → passes, and lists `/projects/[projectId]/test-data` → AC-23

### Value sourcing
- [ ] Rows, header, and CSV come from `test_data_report.sample_dataset` of `POST .../generate-testdata-tests?generate_scripts=false`: an answer with 19 rows or 19 test case IDs shows the "Expected 20" error, not a short table → AC-11
- [ ] Columns come from `header`, else the keys of the first row: an answer without `header` still shows every column → AC-11
- [ ] Counts come from `coverage_summary`: an answer without it shows 0 for each, never a guess → AC-11
- [ ] Each result belongs to its requirement: run for one requirement, switch to another → no result card there → AC-11

### Acceptance criteria coverage
- AC-10 · run button and link hidden without `TestCases.create` · AC-11 · every UI step · AC-16 · run goes on after leaving · AC-21 · 1024 px, keyboard, axe · AC-23 · unit test and build

## Golden dataset (task 6a, replaced 2026-12-09 by spec 0023)

The single golden file of task 6a was replaced by spec 0023's per project golden cases when `origin/main` was merged. Its own checks live in `docs/specs/0023-golden-dataset-per-project/verify.md`. These check the Next.js panel ported to it.

### UI / manual
- [ ] Signed in with `GoldenDataset.create`, open Test Cases, download the **Template**, fill three rows, and **Import** it → the preview dialog counts valid and invalid rows, **Merge** stores them, and the summary shows 3 golden cases
- [ ] **Score test cases** → "Scoring n of m" shows while the run polls, then the **Golden match** column shows each score (green from 80, amber from 60, red below) with the verdict and reason on hover or keyboard focus
- [ ] Edit a scored test case → its badge says **stale** until it is scored again
- [ ] Click **Score test cases** in two tabs → the second follows the run already going instead of failing
- [ ] **Delete all** asks first, then the column hides. A project with no golden cases shows no column, never a column of "N/A"
- [ ] Sign in as a user without `GoldenDataset.create` or `GoldenDataset.delete` → no Import, Score, or Delete all buttons. Without `GoldenDataset.view` → no panel

### Commands
- [x] `pytest -q backend/tests/test_golden_dataset_route.py backend/tests/test_golden_dataset_service.py backend/tests/test_golden_scoring.py backend/tests/test_golden_repository.py` → pass
- [ ] `alembic upgrade head` then `alembic heads` → one head, `b9f4e1c7d352`, and `projects` has no `golden_dataset_*` columns
- [x] `pnpm --dir frontend test` and `pnpm --dir frontend build` → pass → AC-23

### Acceptance criteria coverage
- AC-24 · upload and permission steps, migration command · AC-25 · the four refused uploads · AC-26 · badge, popover, No match, unreadable file, old UI · AC-27 · edit, replace, and remove steps

## Golden panel parity and failure analysis (added 2026-12-09)

_The parts of spec 0023 and spec 0024 the old UI had and the Next.js pages lacked. `e2e/analysis-and-golden.spec.ts` locks each step marked with its test; the AC numbers below are those of spec 0023 (golden) and spec 0024 (analysis)._

### UI / manual
- [ ] On Test Cases, the button is now **Import file**; a PDF or DOCX shows "Reading the document" while the AI reads it → spec 0023 AC-7
- [ ] **Import from Jira** on a project with a Jira key → the query box holds `project = <key> AND issuetype = Test`; without a key it is empty; an empty query says "Enter a JQL query." → spec 0023 AC-8
- [ ] In the preview, fix a row with an error (for example add its steps) → its problem clears and the counts update before you confirm; **Merge** stores the fixed row with `source: jira` and the Jira key as `source_ref` → spec 0023 AC-4, AC-8, AC-9
- [ ] Choose **Replace** → a dialog says "This deletes N golden cases (x added by hand, y promoted) and adds M." and nothing is sent until you confirm → spec 0023 AC-10
- [ ] **Add case** with no title → "Title is required" in the dialog; a full case is added with `source: manual`; editing one with a ref ID another case uses shows the 409 message in the dialog → spec 0023 AC-13
- [ ] **Show golden cases** → the list pages 25 at a time; **Only coverage gaps** stays off until something is scored; Edit and Delete show only with `GoldenDataset.edit` and `GoldenDataset.delete` → spec 0023 AC-13, AC-22, AC-23
- [ ] With no golden cases, **Score test cases** shows disabled with the hint "Add golden cases first" → spec 0023 AC-2
- [ ] Select test cases, **Promote to golden** → the toast counts promoted, refreshed, and skipped (not approved); a role with only `GoldenDataset.create` can still select rows → spec 0023 AC-14
- [ ] Open a failed run whose analysis is pending → "Analysis running", then the category and root cause appear within about 5 seconds of it landing, with no reload; a `fallback` run shows **Fallback analysis** beside its category → spec 0024 AC-13
- [ ] Leave a run pending for 10 minutes → the badge reads "Still running, refresh to check" and polling stops; hide the tab → no requests while hidden → spec 0024 AC-13
- [ ] Executions list → a pending failed row shows **Analysing** in place of a category, and changes in place when it lands (scroll and open dialogs stay) → spec 0024 AC-14
- [ ] Batch page → reads `GET /executions?batch_id=<id>` only, and each failed run shows **Analysing** until its analysis lands → spec 0024 AC-15, AC-16

### Commands
- [x] `pnpm --dir frontend exec playwright test --config playwright.e2e.config.ts e2e/analysis-and-golden.spec.ts` → 7 pass
- [x] `pnpm --dir frontend test` (`tests/analysis.test.ts`, `tests/golden.test.ts`) and `pnpm --dir frontend build` → pass → AC-23

## Workspace (task 7, added 2026-12-05)

_Steps for `/projects/<id>/workspace` and `/projects/<id>/workspace/runs/<execution id>`, and the new **Generate test data and run** button on Test data. `e2e/workspace.spec.ts` and `e2e/test-data.spec.ts` lock most of them._

### UI / manual
- [x] Open the workspace with no test case → an empty editor, the **Test case** picker, four count cards (Runs, Queued, Running, Completed), and no demo script → AC-15
- [ ] Choose a test case, edit, **Save changes** (a "Script saved" toast), **Freeze script** (a Frozen badge, Save turns off) → AC-11
- [ ] Tick **Send test data with the run**, upload a `.csv`, press **Execute Script** → the run starts and appears under **Recent runs** with a Running badge and a colored left edge → AC-11
- [ ] In **Recent runs**: pause, resume, and stop a run by their labeled icon buttons, and rerun a finished one → AC-11
- [ ] Open a run → the Results, Browser, Timeline, and Evidence tabs. Move between them with the arrow keys, Home, and End → AC-11, AC-21
- [ ] Open a run page while it is live → the Browser tab shows the newest screenshot at once, then live frames → AC-11, AC-16
- [ ] Open an old run whose evidence folder is gone → its screenshots and video show "Evidence is not available for this run" → AC-3
- [x] A role without `Executions.create` → no Execute Script, Run selected batch, Rerun, pause, or stop. Without `TestCases.edit` → no Save or Freeze → AC-10
- [ ] Test data with `TestCases.create`, `Executions.create`, and `Playwright.view` → **Generate test data and run** writes the cases and scripts in one call, opens the workspace with the 20 test cases, and asks "Run these test cases?". Cancel → nothing runs. Reload → it does not ask again → AC-11, AC-16
- [ ] Press **Generate test data and run**, then open another page before it ends → a toast with **Open workspace** when it is ready, and the page you are on stays → AC-16
- [ ] Both pages at 1024 px in both themes, by keyboard alone → no sideways page scroll, the runs table scrolls inside itself → AC-21

### Value sourcing
- [ ] Run lists and counts: from `GET /api/status?projectId=`. Another project's runs never show
- [ ] Status badge and edge: from `metadata.status`. An unknown status shows its own name, never "Passed"
- [ ] Browser view before a live frame: from the run's newest saved screenshot (`artifacts.screenshots`)
- [ ] Ask to run: from the in memory offer, or `auto_run=1` until cutover. Open the same `test_case_ids` link in a new tab → no question
- [ ] Workspace cycle after **Generate test data and run**: the cycle chosen in the top bar, else no `test_cycle_id`
- [x] Hidden buttons: from the `permissions` of `/auth/me`

### Commands
- [x] `pnpm --dir frontend test` → `tests/auto-run.test.ts` passes → AC-11
- [x] `pnpm --dir frontend exec playwright test -c playwright.e2e.config.ts e2e/workspace.spec.ts e2e/test-data.spec.ts` with both servers → 9 pass, including axe → AC-10, AC-11, AC-15, AC-21
- [x] `pnpm --dir frontend build` → passes → AC-23

### Acceptance criteria coverage
- AC-3 · missing evidence text · AC-10 · hidden buttons · AC-11 · every UI step · AC-15 · empty workspace · AC-16 · generate and run goes on after leaving · AC-21 · tabs by keyboard, 1024 px, axe · AC-23 · tests and build

## Executions, runs, reports, and bugs (task 8, added 2026-12-05)

_Steps for `/projects/<id>/executions`, `/executions/<id>`, `/batches/<id>`, the two `/report` pages, `/bugs`, and `/reports`. `e2e/executions.spec.ts` and `backend/tests/test_report_pages.py` lock most of them._

### UI / manual
- [ ] Executions with a backend run, a batch, and a workspace run that is still going → one row each, newest first, each marked **Backend** or **Workspace**. **Open** goes to the backend run page or the workspace run page by kind. A batch run also has a **Batch** link → AC-14
- [ ] A failed run → its failure category, a **flaky** badge from 50%, its Jira key, **Triage** (category, confidence, flaky score with flips, root cause, evidence as plain text) and **Report bug**, which drafts one and opens Bugs at it → AC-11
- [ ] **Delete** one run and **Delete failed runs** ask first, then the rows go. A role without `Executions.delete` sees neither → AC-10, AC-11
- [ ] Self healing runs: a running one polls every 5 seconds and shows first, never hidden by the five row limit. When it ends, its run appears in the history below → AC-11
- [ ] Start **Run with self healing** on Test cases → the run page shows it live: progress with its stage, counts, application state, the healing card, and the agent steps. Leave and come back → it shows where the run is now → AC-14, AC-16
- [ ] A finished backend run → the step strip, triage, the defect card, evidence, and **Rerun**, which starts a new run of the same test case. A healing run shows its saved healing card. An interrupted run with no result says so → AC-11
- [ ] An old run whose screenshot or video file is gone → "Evidence is not available for this run" → AC-3
- [ ] A backend batch → progress with "n of m test cases", time left, counts, its saved runs, **Batch report**, and **Rerun** with the same test cases. After a FastAPI restart → "This server is not following the batch live" and its saved runs → AC-11, AC-14
- [ ] Give a test case the title `<script>document.title='x'</script>`, run it, open **Report** on its run page → the report shows in a frame, the title stays, and opening the frame's address directly runs nothing either → AC-9
- [ ] A workspace run whose FastAPI report is missing → **Report** on the workspace run page shows the engine's own report. Neither one → "No report for this run" → AC-9
- [ ] A run report has no Rerun button. Its **Open the run** link opens the run page of its kind in the app → AC-9
- [ ] With `REPORT_ENGINE=professional` (the engine most installs run), run a test case once and open **Report** → the professional report has an **Open the run** link to `playwright.workspace_url` plus `/execution/<id>`, and it opens that run page → AC-9
- [x] Bugs: the status filters, `?report=<id>` opens one report even outside the filter, edit and **Save draft**, **Submit to Jira** saves first and toasts the Jira key, **Dismiss** asks for an optional reason. A submitted report and a role without `Executions.edit` see read only fields and no buttons → AC-11
- [ ] Reports: the user story, test case, and status filters and **Clear**, the four totals, the run picker with batches grouped, **View the HTML report** in the app, **Download PDF** and **Download JUnit XML** for a single run only → AC-11
- [ ] All five pages at 1024 px in both themes, by keyboard alone → no sideways page scroll, wide tables scroll inside themselves → AC-21

### Value sourcing
- [ ] List rows: `GET /projects/{id}/executions` merged with `GET /api/status?projectId=`, one per ID. A run still in the queue shows the queue's status, a finished one FastAPI's
- [ ] Kind: **Workspace** only when the ID is in `workspaceIds` (the queue knows it, or its evidence folder has `metadata.json`). Delete a workspace run's evidence folder → it shows as **Backend**
- [ ] Cycle: the list shows the cycle chosen in the top bar, and **Show every run** shows all
- [ ] Live run: the stream of `GET /testcases/{test_case_id}/execution-stream`, the test case taken from the saved healing run, never from the address
- [ ] Batch rerun: the test case IDs of the batch's saved runs, and their cycle when they all share one, else none
- [ ] Report: the FastAPI report first, then `/api/artifacts/{id}/report`. Its link: `playwright.workspace_url` plus `/execution/{id}`. Change `workspace_url` → a new report links there

### Commands
- [x] `pytest -q backend/tests/test_report_pages.py` → 6 pass: both HTML routes send `script-src 'none'`, and the legacy and professional run reports have no script and link from settings → AC-9
- [x] `pnpm --dir frontend test` → `tests/executions.test.ts` passes (merge, kind, triage, stages, live events, healing card, report filters, batches) → AC-11, AC-14
- [x] `pnpm --dir frontend exec playwright test -c playwright.e2e.config.ts e2e/executions.spec.ts` with the app running → 13 pass, including axe in both themes → AC-9, AC-11, AC-14, AC-16, AC-21
- [x] `pnpm --dir frontend build` → passes → AC-23

### Acceptance criteria coverage
- AC-3 · missing evidence text · AC-9 · frame without scripts, security header, no rerun script, link from settings · AC-10 · hidden delete and edit · AC-11 · every UI step · AC-14 · one list by kind, run and batch pages · AC-16 · live pages pick up after leaving · AC-21 · 1024 px, keyboard, axe · AC-23 · tests and build

## Object repository, Documents, and Jira traceability (task 9, added 2026-12-05)

_The old views are `frontend-legacy/js/object-repository.js`, `renderDocuments` and `DocumentsTable`, and `renderJiraTraceability`. Behavior is the same as there, with the changes listed under *Intended changes*._

### UI / manual
- [ ] Object repository: open a page, reload → the same page is open, from `?page=` → AC-11, AC-12
- [ ] Press **Scan now**, go to Requirements, come back → the scan still shows its progress, then "Scan finished: N pages, …", and the pages list refreshes → AC-16
- [ ] **Review** with a broken element → the page of the first broken element opens, filtered to **Broken**. With only a suggestion waiting → its page opens with the element expanded → AC-11
- [ ] Rename an element used by two scripts → "Saved. 2 test case scripts now use the new key." and the scripts use the new key → AC-11
- [ ] Accept a suggestion in the element dialog → the toast, and the dialog now offers **Revert**. Revert asks first → AC-11
- [ ] A role whose object repository `actions` are only `view` → no Scan, Add a page, Add element, Edit, or Delete buttons → AC-10
- [ ] Documents: upload an `.exe` → "Upload failed:" with FastAPI's 415 reason, and nothing is added. Upload a file over the knowledge limit → the 413 reason → AC-11
- [ ] Upload a PDF → it shows as Indexing…, then Indexed without a reload → AC-11, AC-16
- [ ] A role with `Knowledge.view` only → no upload area and no delete buttons → AC-10
- [ ] Jira traceability: a scenario whose `jira_issue_url` is `javascript:…` → its key shows as plain text, not a link → AC-11
- [ ] Each of the three pages at 1024 px in both themes, by keyboard alone: no sideways page scroll, the element dialog keeps focus inside and closes with Escape → AC-21

### Intended changes from the old views
- The Documents upload and delete controls are hidden without `Knowledge.create` and `Knowledge.delete` (the old view showed them to everyone, AC-10)
- The scan ID is kept while the app is open, so a scan in progress shows again after you leave the page (AC-16). The old view lost it
- A Jira link is shown only for an `http` or `https` address
- Heals are sorted newest first in the browser, so the Healed card never depends on the server's order
- An empty locator value is refused in the dialog with "Enter what this locator looks for."

### Value sourcing
- [ ] Object repository buttons: the `actions` of `GET /object-repository/permissions`, not the role's permission list. Remove `ObjectRepository.edit` from the role → Edit goes on the next load
- [ ] Health counts and the score: `counts` and `score` of each page in `GET /object-repository/pages`. Elements, and the client side health filter: `GET /pages/{id}/elements?limit=500`
- [ ] Review card: page `counts`, plus `GET /heals?status=suggested`. Healed card: `GET /heals?status=applied`, matched to a page by the first part of `key`
- [ ] Documents: `GET /projects/{id}/documents`. Status from `embedding_status`, error from `error`
- [ ] Jira traceability: `GET /projects/{id}/scenarios` filtered by `requirement_id`, status from `last_jira_sync_status`, then `jira_sync_status`. Requirement from `?requirement=`, else the first of the chosen release

### Commands
- [x] `pnpm --dir frontend test` → `tests/task-9-views.test.ts` passes (Playwright calls, scores, page status, heal decisions, Review target, search, Jira status and links, document status and sizes) → AC-11
- [x] `pnpm --dir frontend exec playwright test -c playwright.e2e.config.ts e2e/task-9-views.spec.ts` with the app running → 8 pass, including the view only roles and axe in both themes → AC-10, AC-11, AC-21
- [x] `pnpm --dir frontend build` → passes → AC-23

### Acceptance criteria coverage
- AC-10 · hidden object repository and document actions · AC-11 · every UI step · AC-12 · `?page=` survives a reload · AC-16 · scan and indexing pick up after leaving · AC-21 · 1024 px, keyboard, axe · AC-23 · tests and build

## Dashboards, accessibility scans, and visual checks (task 10, added 2026-12-07)

_The old views are `renderDashboardMetrics` and `renderWorkflowTimeline` in `frontend-legacy/js/app.js`, plus `frontend-legacy/js/accessibility.js` and `visual.js`. Behavior is the same as there, with the changes listed under *Intended changes*._

### UI / manual
- [ ] Project dashboard: the seven metric cards, Execution status, Execution summary, Execution trend, Scenario approval, Recent executions, Workflow progress, Requirement distribution, Test case priority, and Defect status all show the same numbers as the old dashboard for the same project → AC-11
- [ ] Choose a release and a cycle in the top bar, then press **Release** and **Test cycle** → the subtitle names the release or cycle, and the numbers match the old dashboard's Release Info and Test Cycle Info tabs → AC-11
- [x] With no release in the project, press **Release** → "No release chosen, showing the whole project", and the whole project's numbers → AC-11
- [x] Sign in as Superadmin or Admin, open `/dashboard` → "All projects, combined", the summary names "All projects (combined)", and no scan panels show. As a Tester → "Only administrators see all projects together." → AC-10, AC-11
- [ ] A role without `Executions.view` → Workflow progress still shows, with Automated execution as Pending → AC-11
- [ ] **Run accessibility scan**: the pages of the project are ticked, a wildcard pattern is disabled with its reason, a path on another site is refused, more pages than the limit disables the start button → AC-11
- [ ] Start a scan, go to Requirements, come back → it still shows Running, then its row with gate, status, pages, and findings, without a reload → AC-11, AC-16
- [ ] **View** a scan → focus moves to its heading. Open a violation → its element screenshot loads. A finding with a bug report has **Open bug report**, which opens Bugs with that report → AC-11
- [ ] **Run visual check**, then **View** it → counts, one row per page, **Approve all N changes** when changes wait. **Review** a changed page → Side by side, Diff, and Slider all show images. Approve → the toast, and the gate updates → AC-11
- [ ] Reject a change → "Change rejected. The baseline is unchanged." → AC-11
- [ ] **Baselines** → Show and Hide each image. **Revert to vN** on a baseline at v2 or later → the toast, and the version goes down → AC-11
- [ ] A role without `Executions.edit` → both start buttons are disabled with the reason, and no Approve, Reject, Approve all, or Revert buttons → AC-10
- [ ] A finished backend run page → Accessibility and Visual regression sections below the evidence, with the same reports as the old execution details. A run from before scanning existed → "This execution has no accessibility report…" → AC-11
- [ ] Leave an image open for 20 minutes, then open another finding's screenshot → it still loads (the login is refreshed) → AC-6
- [x] The dashboard at 1024 px in both themes, by keyboard alone: no sideways page scroll, the scan dialog keeps focus inside and closes with Escape → AC-21

### Intended changes from the old views
- The trend badges on the metric cards ("+2% change", "+N this week") are gone. FastAPI sends no trend, and the old badges were made up from the counts
- The health footer (LangSmith, Jira, RAG store, Playwright, database) is gone. Every dot always said "Connected" or "Healthy", whatever the real state
- The Requirement documents section is gone. It showed hardcoded sample cards for one project ID, and **open** did nothing. Real knowledge documents are on the Documents page
- The Recent activity feed is gone. It listed only the actions of the current tab, and lost them on reload. A real feed needs a source first (for example the audit log), which is a decision for `/architect`
- The first metric card says **Requirements**, not "No of documents uploaded", because it counts requirements. "Execution Percentage" is now **Execution coverage**
- The scope tabs fall back to the whole project, and say so, when no release or cycle is chosen. The old tabs showed unfiltered numbers under a release label
- Workflow progress shows only on a project dashboard. On the all projects dashboard there is no one project to follow
- Images (element screenshots, visual captures, baselines) load by their address with the login cookie, not as blobs with a token. A failed image refreshes the login once and tries again

### Value sourcing
- [x] Metric cards, charts, summary, and recent runs: `GET /projects/{id}/dashboard-metrics?scope=&id=`, or `GET /dashboard/all-metrics` on `/dashboard`. Fail rate: 100 minus `passRatio`, "0%" with no runs
- [ ] Scope ID: the release or cycle chosen in the top bar (`release:<project>` and `cycle:<project>` in `localStorage`, checked against `GET /projects/{id}/releases` and `GET /releases/{id}/cycles`)
- [ ] Workflow progress: `GET /projects/{id}/requirements`, `/scenarios` (`approved`), `/testcases` (`playwright_script` not empty), and `/executions`. A 403 counts as an empty list
- [ ] Scan panels: `GET /accessibility/reports?source=scan` and `GET /visual/reports?source=scan`, asked every 3 seconds while one is queued or running. Baselines: `GET /visual/baselines`
- [ ] Start, approve, reject, approve all, and revert buttons: `Executions.edit` in the `permissions` of `/auth/me`. FastAPI still decides
- [ ] Run page sections: `GET /executions/{id}/accessibility` and `GET /executions/{id}/visual`

### Commands
- [x] `pnpm --dir frontend test` → `tests/task-10-dashboard.test.ts` passes (workflow steps, rates, scope fallback, chart rows, scan coverage, typed paths, visual words) → AC-11
- [x] `pnpm --dir frontend exec playwright test -c playwright.e2e.config.ts e2e/task-10-dashboard.spec.ts` with the app running → 7 pass, including read only roles and axe in both themes → AC-10, AC-11, AC-21
- [x] `pnpm --dir frontend build` → passes → AC-23

### Acceptance criteria coverage
- AC-6 · images refresh the login once · AC-10 · read only scans, Admin only `/dashboard` · AC-11 · every UI step · AC-16 · a scan keeps going after you leave · AC-21 · 1024 px, keyboard, axe · AC-23 · tests and build

## Token utilization, LangSmith, and Settings (task 11, added 2026-12-08)

_The old views are `frontend-legacy/js/token-utilization.js`, and the LangSmith and Settings views in `frontend-legacy/js/app.js`. Behavior is the same as there, with the changes listed under *Intended changes*._

### UI / manual
- [ ] `/token-utilization`: the KPI cards (calls, tokens, cost, average latency, error rate) show the same numbers as the old page for the same range and filters, with the change against the previous period under each → AC-11
- [ ] Change the range, the bucket, and the split. Reload → the choices are kept, except **Today**, which goes back to the range before it. Choose a project → `?project=` is in the address, and a copied link opens the same view → AC-11
- [ ] Press an agent or model in the breakdown table → it becomes a filter. Sort a column → the arrow and order change. Open a call row → its detail shows below it. Page through the calls → AC-11
- [ ] Turn on automatic refresh → the numbers update every 30 seconds without a flash of empty cards → AC-11
- [ ] **Export CSV** → a CSV file downloads, with the filters you chose → AC-11
- [ ] With an unpriced model in the data → the alert names it. The budget card shows month to date, projected, and its state; edit the budget and threshold, save → the toast and the new values → AC-11
- [ ] Pricing: override one model's input and output price, save, then **Reset** it → it goes back to the LiteLLM price. A negative or empty price shows its message and saves nothing → AC-11
- [ ] A role with `TokenUsage.view` but not `TokenUsage.edit` → no budget edit and no pricing edit. A role without `TokenUsage.view` → the page is not in the menu, and the address shows no access → AC-10
- [x] `/projects/{id}/langsmith` as Superadmin → provider, model, totals, and one row per agent match the old LangSmith view. Any other role → no access → AC-10, AC-11
- [ ] Settings, General: change the LLM model and the workflow mode, save, reload → kept, and `backend/config/override.yaml` has them. The LLM key field starts empty; leaving it empty keeps the saved key → AC-11
- [ ] Settings, External tools: add a tool from a preset, edit it, delete it after the confirm dialog → AC-11
- [ ] Settings, Project: pick a project, change the accessibility gate, visual threshold, and mask selectors (more than 20 is refused), save → kept after reload. Leave the password empty → the stored password is unchanged → AC-11
- [ ] Settings, Roles and permissions: tick a permission for a role, save → the matrix keeps it after reload → AC-11
- [ ] Settings, Users: create a user, reset a password, deactivate and activate, map a user to a project. Each uses a dialog, never a browser prompt → AC-11
- [x] Settings, Audit log: the latest 100 entries, with the project and the changed fields → AC-11
- [ ] Settings, Admin: **Reset demo data** asks first, then sends you to the start page with a fresh project list → AC-11
- [x] Sign in as Tester → only the tabs that role may open show. Open a hidden tab by its address → no access, naming the missing permissions → AC-10
- [x] `/token-utilization`, `/settings/general`, and `/settings/users` at 1024 px in both themes, by keyboard alone: no sideways page scroll, dialogs keep focus and close with Escape → AC-21

### Intended changes from the old views
- Roles and permissions rows come from the list FastAPI sends, not a fixed list in the page
- The bucket list is Hourly, Daily, Weekly and Monthly. Until one is chosen, the bucket fits the range (changed 2026-12-14: **Automatic** is no longer an option)
- Settings tabs a role cannot use are hidden, not shown and then refused
- Browser `prompt` and `alert` calls are replaced by dialogs and toasts (new user, password reset, project mapping, deletes, reset demo data)
- Mapping a user to a project uses a project picker, not a typed project ID
- The LLM key and project password fields start empty, because FastAPI never sends them back
- Charts use the five design chart colors in facet order, and every series after the fifth is muted
- Call rows expand in place to show their detail, instead of a separate panel
- Budget and pricing edits are hidden without `TokenUsage.edit`
- After a demo data reset you land on the start page, with cached data cleared

### Value sourcing
- [ ] KPIs, deltas, budget: `GET /token-usage/summary` with the range and filters. Cost by period: `GET /token-usage/periods`. Timeline: `GET /token-usage/timeseries`. Tables: `GET /token-usage/breakdown?group_by=` and `GET /token-usage/calls`. Filter options and color order: `GET /token-usage/facets`
- [ ] Prices: `GET /token-usage/pricing`. Budget and overrides saved with `PUT /token-usage/settings`. Export: `GET /token-usage/export.csv`
- [x] Saved choices: `token_utilization_prefs` in `localStorage`. Project filter: `?project=`
- [x] LangSmith: `GET /projects/{id}/traces`
- [ ] General: `GET` and `PUT /settings`. External tools: `/external-tools`. Project tab: `GET`, `PUT`, and `DELETE /projects/{id}`
- [ ] Roles and permissions: `GET /admin/roles` and `/admin/permissions`. Users: `/admin/users`. Audit: `GET /admin/audit-logs`. Reset: `POST /admin/reset-demo-data`
- [ ] Which tabs and buttons show: the `permissions` of `/auth/me`. FastAPI still decides

### Commands
- [x] `pnpm --dir frontend test` → `tests/task-11-settings.test.ts` passes (prefs, ranges, formats, colors, sorting, budget, price overrides, tab access, form schemas, masks) → AC-11
- [x] `pnpm --dir frontend exec playwright test -c playwright.e2e.config.ts e2e/task-11-settings.spec.ts` with the app running → 17 pass, including hidden tabs and axe in both themes → AC-10, AC-11, AC-21
- [x] `pnpm --dir frontend build` → passes → AC-23
- [x] Read only check against the real FastAPI through port 3000 as Superadmin → the answers of settings, token usage, admin, and traces match the new types

### Acceptance criteria coverage
- AC-10 · hidden tabs and edits, Superadmin only LangSmith · AC-11 · every UI step · AC-21 · 1024 px, keyboard, axe · AC-23 · tests and build

## Chat panel (task 12, added 2026-12-08)

_The old panel is `frontend-legacy/js/chat.js`, with its context in `getChatContext` of `frontend-legacy/js/app.js`. Behavior follows spec 0005, with the view names of the *Chat view map*._

### UI / manual
- [ ] With `CHAT_ENABLED` true, a round chat button shows at the bottom right of every signed in page. With it false, there is no button → AC-17
- [ ] Open the panel on Scenarios, send a message, then click Requirement, Test Cases, and Executions in the menu → the conversation stays, and the line above the input changes with the page → AC-17
- [ ] Reload the page with the panel open → it opens again on the same thread, loaded from the server. Delete that thread in another tab and reload → the panel shows a new chat → AC-17
- [ ] A reply streams in word by word, and the input shows Stop while it does. Stop ends it, and the reply shows "Reply interrupted." with Retry → AC-17
- [ ] Ask about the project so a read tool runs → "Looking up test cases…" shows until the text starts → AC-17
- [ ] A reply with `**bold**`, a list, and a link renders as Markdown. A `<script>` or an `<img>` in a reply runs and loads nothing, and the link opens in a new tab → AC-17
- [ ] Ask the assistant to delete a requirement → the card names "Delete requirement" and the requirement, Run stays off until you type `DELETE`, then the card goes Running → Done with "Open requirements" → AC-17
- [ ] After that action is Done, the Requirement page shows the list without the deleted one, with no reload → AC-17
- [ ] Ask for a change, then send another message before clicking Run → the first card shows "Expired, ask again" → AC-17
- [ ] Conversations list: newest first, Load more after 20, a click opens one, the trash button deletes one → AC-17
- [ ] Exit the project (no project chosen) → the panel says "Need help getting started?", and a message goes to `/api/v1/chat/help` → AC-17
- [ ] Expand widens the panel, and the size is remembered after a reload. Escape closes the panel and puts the focus back on the chat button → AC-21
- [ ] Toasts show above the chat button, not under it → AC-21
- [ ] Panel open in both themes, at 1024 px: no sideways page scroll, text readable, every control reachable by Tab → AC-21

### Value sourcing (what each message is about)
- [ ] Scenarios with no row open → the request has `{view: "scenarios", item_type: "requirement", item_id: <chosen requirement>}`, and the line reads `About: requirement '<ID>: <title>'` → AC-17
- [ ] Expand a scenario, then a second one, then collapse the second → the item is the second, then the first. Open Edit on the first → it stays the item while the dialog is open → AC-17
- [ ] Scenario review and Test case review send `scenario-approval` and `testcase-approval`, with the filter requirement when no row is open, and no item when the filter is "All" → AC-17
- [ ] Test Cases sends `testcases`, and an expanded row sends `test_case` with its ID → AC-17
- [ ] Test data sends `testdatagent` with no item → AC-17
- [ ] Workspace with a chosen test case sends `playwright` and `test_case`. With none chosen, no item → AC-17
- [ ] A backend run page and a workspace run page both send `execution-workspace` with the run's ID. A batch page sends no item → AC-17
- [ ] Executions sends `executions`, and the run whose Triage dialog is open while it is open → AC-17
- [ ] Object repository sends `object-repository` with the selected page, and the line names the page → AC-17
- [ ] Documents and Bug Reports send no `view_context` at all (the server drops those names) → AC-17
- [ ] Dashboards, Projects, Reports, Jira traceability, LangSmith, Token utilization, and Settings send `dashboard`, `project`, `reports`, `jira-traceability`, `langsmith`, `token-utilization`, `settings`, with no item → AC-17
- [ ] A finished card with `link_view` `scenarios` or `testcases` and a requirement of the project opens that page with `?requirement=`. `bugs` opens `?report=<id>` → AC-17

### Intended changes
- Markdown goes through `react-markdown` with raw HTML off (spec 0014, *Decision*), not `marked` and `DOMPurify`. Single line breaks inside a paragraph no longer become `<br>`.
- The `playwright` link on a finished card reads "Open the workspace" (it was "Open the script"), because it opens the workspace page.
- The line above the input names the review queues and Test data "Scenario review", "Test case review", and "Test Data", since they have no menu item of their own.

### Commands
- [x] `pnpm --dir frontend test` → passes, with `tests/chat.test.ts` (stream parser, view map, context line, links, card text, open rows) → AC-17
- [x] `pnpm --dir frontend test:e2e chat.spec.ts` → 5 pass: safe Markdown and view context, state across pages and reload, typed DELETE with result and link, help mode, chat turned off. Includes an axe scan of the open panel → AC-17, AC-21
- [x] `pnpm --dir frontend build` → passes → AC-23

### Acceptance criteria coverage
- AC-17 · every UI and value sourcing step · AC-21 · size, Escape, toasts, 1024 px, keyboard, axe · AC-23 · tests and build

## Parity and access pass (task 13, added 2026-12-08)

_A code comparison of every old view with its new page, and a browser sweep of every page at 1024 px in both themes. The manual rows of the parity list above still want a pass in both apps with real data before cutover. `/check verify` runs them._

### What the pass changed
- The "This page has not moved yet" stand in is gone (`components/shell/old-view.tsx`, `oldViewOf`, `oldAppUrl`). Every view has its own page, so an unknown address now shows "Page not found" inside the shell
- **Generate test data** on one test case refuses an answer for another test case, or one without 20 different data sets, and checks that 20 were saved, as the old view did (`checkTestCaseData` in `lib/test-data.ts`)
- The script editor in the workspace no longer traps the keyboard. Tab moves on, `Ctrl+M` switches Tab back to typing tabs, and the editor shows a focus ring (WCAG 2.1.2)
- Charts show a focus ring when they take the keyboard focus (Recharts makes each chart focusable)

### Differences found and kept on purpose
- Name and role sit in the user menu, and **Create Requirement** shows only its icon (with its name for screen readers) below 1280 px, so the top bar fits at 1024 px
- The cycle picker is hidden until the project has a release, instead of shown disabled
- Buttons follow the *Permission map*, which is stricter than the old UI in places: approving needs `<Module>.edit` and `<Module>.approve`, **Generate test data** on a row needs `Playwright.create`, creating a project needs `Projects.create`, and **Draft Scenarios** needs `Scenarios.create`
- Edits use dialogs instead of inline fields. The fields are the same
- The workspace picks one test case from the project (AC-15). The old workspace home with its requirement filter and per case buttons is not rebuilt. **Generate script** and **Run with self healing** live on Test cases
- Jira keys are sent in capitals on import
- Requirements sync to Jira as a whole, behind a confirm dialog. A scenario syncs on its own only once approved

### UI / manual
- [x] Open `/projects/<id>/nothing` and `/nothing` → "Page not found" in the shell, with no link to the old app → AC-11
- [x] In the workspace, click into the script, press Tab → the focus moves to the next control. Press `Ctrl+M`, then Tab → a tab is typed → AC-21
- [x] **Generate test data** on a row, with FastAPI answering 19 rows → a toast says it did not get 20 different data sets, and nothing is shown as generated → AC-11

### Commands
- [x] `pnpm --dir frontend test:e2e access-pass.spec.ts` with the app running → 66 pass: every page of the route map, the two not found pages, and login, at 1024 px in both themes. Each has no sideways page scroll, no axe finding at WCAG 2.2 AA (contrast included), a skip link that moves the focus to the content, a Tab walk where every stop is visible with a focus ring and nothing traps the focus, and no uncaught error → AC-11, AC-21
- [x] `pnpm --dir frontend test` → 160 pass, including `checkTestCaseData` → AC-11, AC-23
- [ ] `pnpm --dir frontend test:e2e workspace.spec.ts` with both servers → 2 of 6 fail since spec 0015: `/api/execute` asks FastAPI to approve the script, and these tests use a made up test case that FastAPI does not know. They need a real approved test case seeded first
- [x] `pnpm --dir frontend build` → passes. Next 16 keeps `next dev` output in `.next/dev`, so the build did not break the running dev server (checked 2026-12-08). It rewrites `next-env.d.ts`, so restore that file afterwards

### Acceptance criteria coverage
- AC-11 · old view stand in removed, per case test data checks, the parity notes above · AC-21 · the access sweep over every page in both themes · AC-23 · unit tests and typecheck
