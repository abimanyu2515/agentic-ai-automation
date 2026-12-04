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
- [ ] Every metric, chart, workflow timeline, and activity entry. Create a release and a cycle
- [ ] Requirement documents: show, hide, and open
- [ ] Accessibility scans: start, progress, report, bug link (spec 0011)
- [ ] Visual checks: start, progress, baselines, compare, approve, reject, approve all (spec 0013)

**Requirements**
- [ ] Create, upload a file, import a Jira story, generate the backlog, sync to Jira, agent activity panel

**Scenarios**
- [ ] Requirement search and picker, count, generate with the replace or add choice, agent activity panel
- [ ] Approve, reject, edit, duplicate, delete, notes, Jira sync, bulk approve and reject

**Test cases**
- [ ] Generate and evaluate, edit, delete, notes, approve, reject, bulk actions, golden dataset comparison
- [ ] Framework picker, one script, scripts for all approved cases, validation status, test data for one case
- [ ] Run with self healing, healing badges, script diff, accept, reject, revert
- [ ] Run Selected Batch (workspace) and Run Selected on Backend

**Test data**
- [ ] Run for a requirement, see the dataset and generated cases, then generate scripts and run

**Object repository**
- [ ] Pages and elements: create, edit, rename, delete, locators, scores, health, Scan now, Healing section

**Documents**
- [ ] Upload with type and size errors, index status updates, delete, sources

**Jira traceability**
- [ ] Every link and status shown today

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

- [ ] During the overlap, `GET http://localhost:8000/.env.local` → 404 → AC-4
- [ ] Sign in on `localhost:8000`, then click a workspace link in the old UI → the workspace opens without a second login → AC-4
- [ ] `GET http://localhost:3000/artifacts/<execution id>/report.html` → 404, also when signed in → AC-8
- [ ] Open the app on `http://127.0.0.1:3000` → it moves to `localhost` → AC-5
- [ ] `/login?next=https://example.com` and `/login?next=//example.com` → stay inside the app after sign in → AC-5
- [ ] Sign in, then search `localStorage` and `sessionStorage` for tokens → none → AC-5
- [ ] A run page left open for over 15 minutes → the stream, screenshots, and video still load → AC-6
- [ ] Leave the workspace idle for over 15 minutes, then press Run → it starts, with one `/auth/refresh` call → AC-6
- [ ] Cut the connection of a run stream → "Reconnecting", then live again. Expire both tokens first → the sign in dialog, not an endless retry → AC-6
- [ ] Sign in as A in the old UI and as B in the new app → the old tab still acts as A, and its workspace link runs as B, as documented → AC-4
- [ ] Before cutover, open a link with `auto_run=1` → it asks first, and nothing runs until you click → AC-4
- [ ] A role with `Requirements.view` but no `Dashboard.view` → Requirements opens, and the dashboard says which permission is missing → AC-12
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
