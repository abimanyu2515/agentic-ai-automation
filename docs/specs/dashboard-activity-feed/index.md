# 0021. Dashboard activity feed built on the audit log

**Date**: 2026-12-08
**Status**: In Progress

## Summary

Both dashboards get an Activity card: a readable "who did what, when" timeline of the project's meaningful events (requirements added, scenarios and test cases generated, approvals, runs, scans, self heals, Jira sync, bugs filed). Entries are rows in the existing `audit_logs` table, which gains five nullable columns (a project key that works in JSON mode, a link target, a readable summary, and a name for automatic actors). The card polls every 30 seconds and pages back with Load more. Most of the work is adding audit calls at the places that record nothing today.

## Requirements

**User stories**:
- As a QA lead, I want to open the project dashboard and see what my team and the agents did recently, so I know what changed since I last looked.
- As an Admin, I want the same timeline across every project I can open, each entry labelled with its project.
- As a tester, I want to click an entry and land on the run, batch, test cases, or bug it is about.
- As a project member, I must never see activity from a project I cannot open.

**Acceptance criteria**:
- **AC-1**: The project dashboard shows an **Activity** card in its own full width row directly after the Recent executions and Workflow progress row, before the charts. It lists that project's latest 20 feed entries, newest first, described as "Whole project". The release and cycle tabs do not change it.
- **AC-2**: The all projects dashboard shows the Activity card in the half row beside Recent executions. It lists feed entries from every project the caller can access (spec 0020 AC-5 rule) that still exists, newest first, each with its project name. Entries of deleted or inaccessible projects never appear.
- **AC-3**: Each entry shows its summary, its actor, its time, and its category (Authoring, Approvals, Runs, Quality). The actor is the user's full name, else their email, when the entry has a user; else the entry's `actor_label`; else `System`. The time is relative ("5 minutes ago") inside a `<time>` element whose `dateTime` and title carry the exact time. Run and batch finish entries carry an outcome (`passed`, `failed`, `error`) shown as a coloured status.
- **AC-4**: Every event in the *Event catalog* below writes exactly one audit row with `summary`, `project_ref`, `record_type` and `record_id` (when the catalog names them), and either `user_id` or `actor_label` as the catalog says. A single run (no `batch_id`) writes one start and one finish entry; a batch writes one start and one finish (or error) entry, and its member runs write no per run entries. An edit or approval writes a row only when a value actually changed (no op saves write nothing).
- **AC-5**: Only rows whose `(action, module)` pair is in `FEED_EVENTS` **and** whose `summary` is set **and** whose `project_ref` is set appear. Login, logout, users, roles, permissions, project user assignment, object repository page and element edits, golden dataset changes, `APPROVAL_RESET`, and every row written before this release never appear. There is no backfill.
- **AC-6**: **Load more** fetches the next 20 older entries by cursor. No entry is repeated or skipped when new entries arrive between pages. The button is hidden when there are no older entries.
- **AC-7**: While the dashboard is visible, the feed refetches every 30 seconds and on window focus, so new entries appear at the top without a reload. It does not poll while the browser tab is hidden.
- **AC-8**: An entry whose catalog row names a link opens that page (see *Link targets*). A record deleted since the event opens its page's own not found state. An entry with no link is plain text.
- **AC-9**: `GET /projects/{id}/activity` needs a login, `Dashboard.view`, and access to the project: 401, 403, 403, and 404 for a missing project. `GET /dashboard/activity` needs a login and `Dashboard.view`. Both pass the route audit (`backend/tests/test_route_audit.py`).
- **AC-10**: The feed response never contains `field_changes`. A summary never contains credentials, test data values, script text, record ids, or raw exception text (the same rule as `agent_activity.py`).
- **AC-11**: A failed audit write never fails the action it describes: the write rolls back its own session, logs a warning through `logging` (not `print`), and the action returns as it would without the feed.
- **AC-12**: The feed works the same on the JSON provider (SQLite fallback) and PostgreSQL. `project_ref` is set whenever the caller passes a project id, including when `log_audit` moves `project_id` into `field_changes` in JSON mode.
- **AC-13**: The card shows a loading state on first load; "No activity yet. What you and your team do in this project appears here." when empty; a load error with Retry when the first load fails; and when a later poll fails, it keeps the shown entries and adds a small "Couldn't refresh" note until the next success.
- **AC-14**: `docs/api.md` documents both routes, and `docs/features/` (or the dashboard doc that exists) describes the card and the event catalog.

## Decision

**Chosen option**: Option 1: Extend `audit_logs` and read the feed from it.

Add five nullable columns and one index to `audit_logs`, extend `log_audit` with keyword arguments for them, add audit calls at every catalog event that records nothing today, and serve two cursor paginated read routes through a new `backend/services/activity_feed.py`. The Next.js dashboards render one shared `ActivityFeed` card with TanStack Query.

## Feature design

**Data model sketch** (`audit_logs`, existing table; new columns in bold):

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK, existing |
| `user_id` | UUID → `users.id` | yes | existing, N:1, `SET NULL` on delete |
| `project_id` | UUID → `projects.id` | yes | existing, unchanged (empty in JSON mode) |
| `timestamp`, `action`, `module`, `field_changes` | | | existing, unchanged |
| **`project_ref`** | UUID | yes | indexed, **no foreign key**; the caller's project id, always kept |
| **`record_type`** | String(40) | yes | link target kind (see *Link targets*) |
| **`record_id`** | String(64) | yes | link target id as text (batch ids fit) |
| **`summary`** | String(300) | yes | readable line, written by the call site through `feed_summary` |
| **`actor_label`** | String(80) | yes | set only when `user_id` is empty |

- New composite indexes `ix_audit_logs_feed` on `(project_ref, timestamp, id)` and `ix_audit_logs_feed_time` on `(timestamp, id)`.
- PostgreSQL: one Alembic revision. SQLite fallback: the spec 0019 startup sync adds nullable columns and named indexes automatically; refresh `sqlite_schema_baseline.json` with `python -m backend.database.sqlite_schema_sync --write-baseline`.
- No retention change: the feed pages back as far as `audit_logs` keeps rows. `docs/compliance/retention.md` is untouched.

**Write path**:
- `log_audit(db, user_id, project_id, action, module, field_changes=None, *, record_type=None, record_id=None, summary=None, actor_label=None)`. It sets `project_ref = project_id` **before** the JSON mode move, truncates `summary` to 300 characters, and replaces `print` with `logger.warning`.
- `backend/services/activity_feed.py` adds `record_feed_event(project_id, action, module, *, user_id=None, actor_label=None, record_type=None, record_id=None, summary, field_changes=None)`. It opens its own `SessionLocal` (the `default_audit` pattern in `object_repository_healing.py`), calls `log_audit`, and closes; the whole body, session creation included, sits in one `try` that logs a warning and returns. Every **new** call site uses it, so a failed request session is never reused (AGENTS.md rollback rule) and background threads need no session.
- The existing audit lambdas (`_approval_audit` main.py:1772, `_chat_approval_audit` 4902, `_objrepo_audit` 3657, `_script_heal_audit` 2032) and service `default_audit` functions gain a `**feed` passthrough so their callers can add `summary`, `record_type`, `record_id`, `actor_label`.
- `feed_summary(kind, **values)` in `activity_feed.py` holds every summary template, so wording lives in one place. Record names inside a summary are cut to 80 characters.
- Actor labels are constants in `activity_feed.py`: `Jira`, `Self healing`, `Workspace`, `Bug reporting agent`, `Execution agent`.

**Event catalog** (`FEED_EVENTS`: `(action, module)` → category and outcome rule):

| Category | Event | action, module | Summary (template) | Actor | Record | Where (from the code map) |
|---|---|---|---|---|---|---|
| Authoring | Requirement added | `CREATE`, `REQUIREMENT` | Added requirement {title} | user | `requirement` | `create_requirement` main.py:1541 |
| Authoring | Requirements imported from file | `IMPORT`, `REQUIREMENT` | Imported {n} requirements from {filename} | user | `requirement` | `import_requirements` main.py:1586, once after the loop |
| Authoring | Requirement imported from Jira | `IMPORT`, `REQUIREMENT` | Imported requirement {issue_key} from Jira | user | `requirement` | `import_jira_story` main.py:1657 |
| Authoring | Scenarios generated | `GENERATE`, `SCENARIO` | Generated {n} scenarios for {requirement title} | user | `scenario`, no id | `generate_scenarios` main.py:1727 |
| Authoring | Test cases generated | `GENERATE`, `TESTCASE` | Generated {n} test cases for {requirement title} | user | `test_case`, no id | `generate_test_cases` main.py:1861 |
| Authoring | Test case edited | `UPDATE`, `TESTCASE` | Edited test case {custom id} {title} | user | `test_case` | `update_test_case` main.py:2141, only when a non status field was sent |
| Authoring | Script edited | `UPDATE`, `PLAYWRIGHT` | Edited the script of {custom id} | user | `test_case` | `update_test_case_script` main.py:2247 |
| Authoring | Script generated | `GENERATE`, `PLAYWRIGHT` | Generated a {framework} script for {custom id} | user | `test_case` | `generate_playwright_script` main.py:2531; job worker `script_generation_jobs._run` on success |
| Approvals | Scenario approved or rejected | `APPROVE` / `REJECT`, `SCENARIO` | Approved (Rejected) scenario {title} | user | `scenario` | `project_service` status audit (already logged) and chat path |
| Approvals | Test case approved or rejected | `APPROVE` / `REJECT`, `TESTCASE` | Approved (Rejected) test case {custom id} {title} | user | `test_case` | `_audit_test_case_status` (already logged) and chat path |
| Runs | Run started | `RUN_START`, `EXECUTION` | Started a run of {custom id} | user | `execution` | `ExecutionService.start_test_case_run` execution_service.py:248 |
| Runs | Run finished | `RUN_PASS` / `RUN_FAIL` / `RUN_ERROR`, `EXECUTION` | Run of {custom id} passed (failed, stopped with an error) in {duration} | user who started it (backend run), else `Workspace` | `execution` | backend run: `run_execution_and_stream` completion, workflow_service.py:1442 and 1470; workspace run: `finalize_execution` execution_service.py:785 |
| Runs | Batch started | `BATCH_START`, `BATCH` | Started a batch run of {n} test cases | user | `batch_run` | `start_batch_run` execution_service.py:296 |
| Runs | Batch finished | `BATCH_FINISH`, `BATCH` | Batch run finished: {p} passed, {f} failed, {s} skipped | user who started it | `batch_run` | `run()` at execution_service.py:511 |
| Runs | Batch stopped | `BATCH_ERROR`, `BATCH` | Batch run stopped with an error | user who started it | `batch_run` | `run()` at execution_service.py:514 |
| Quality | Scans | `SCAN`, `ACCESSIBILITY` / `VISUAL` / `OBJECT_REPOSITORY` | Ran an accessibility (visual, object repository) scan{, counts from the existing changes dict} | user, else `Execution agent` | none, except object repository → `object_repository` | the three `_default_audit` functions (already logged) |
| Quality | Visual baseline decisions | the approve, reject, approve all, revert actions `visual_regression_service` logs today, `VISUAL` | Approved (Rejected, Reverted) the visual baseline of {page} | user | none | visual_regression_service.py:530 (already logged) |
| Quality | Locator heals | the automatic heal actions and the user accept and reject actions, `OBJECT_REPOSITORY` | Self healing updated a locator on {page} / Accepted (Rejected) a locator heal on {page} | `Self healing` / user | `object_repository` | object_repository_healing.py:321; main.py:3871, 3888 (already logged) |
| Quality | Script heals | the automatic and accept and reject actions, `TESTCASE` | Self healing repaired the script of {custom id} / Accepted (Rejected) a script heal | `Self healing` / user | `test_case` | script_repair_service.py:250; main.py:2059, 2069 (already logged) |
| Quality | Jira sync | `JIRA_CREATE` / `JIRA_UPDATE`, `TESTCASE` | Jira {created issue / marked for retest} {issue_key} for {custom id} | `Jira` | `test_case` | jira_sync_agent.py:230, 279; main.py:4272 (already logged) |
| Quality | Bug filed | `SUBMIT`, `BUG_REPORT` | Filed bug {issue_key} in Jira for {custom id} | user, auto submit `Bug reporting agent` | `bug_report` | `BugReportService.submit` bug_report_service.py:637 |

Catalog rules:
- **Exact names.** `log_audit` uppercases actions, so call sites passing `script_heal_accepted`, `heal_applied` and similar are stored as `SCRIPT_HEAL_ACCEPTED`, `HEAL_APPLIED`. /develop reads every heal, visual, and Jira action name from the code (no renames) and writes `FEED_EVENTS` as an explicit `(action, module)` → `(category, template, actor rule)` table, one entry per pair. Visual approve all reuses `APPROVE` with a list in `field_changes`, so its template says "Approved {n} visual baselines". The two `JIRA_CREATE` sites (jira_sync_agent.py:230 and 279) are distinct cases with their own template, told apart by a `field_changes` key the call site sets. A pytest asserts every `FEED_EVENTS` pair is written by at least one call site (grep based, like the route audit).
- **One summary writer per approval.** `project_service`'s status change audit (`_audit_test_case_status` and the scenario equivalent at project_service.py:188) is the only place that sets `summary` for `APPROVE` / `REJECT`; it fires only on a real status change.
- **Chat is a caller too.** Chat runs (chat_actions.py:734), chat batches (752), chat bug submits (1118) and `_chat_approval_audit` (main.py:4902) pass the chat user's id and the `**feed` values like the routes do.
- **Actors without a user.** Heal, Jira, webhook finish, and auto submit rows always set `actor_label`. `BugReportService.submit` gains `user_id: UUID | None`; `actor == "auto"` → `Bug reporting agent`, otherwise the route (main.py:4435) and chat pass the user id. The agent path at jira_sync_agent.py:263 uses `Jira`.
- **Runs.** Run start and finish rows are written only when the run has no `batch_id`. The new `RUN_*` and `BATCH_*` actions do not collide with any existing `EXECUTE` row.
- **Fallbacks.** No `duration_seconds` (error runs): "Run of {custom id} stopped with an error". Jira returns a duplicate (`duplicate_of_jira_key`): "Linked bug for {custom id} to existing Jira issue {key}". Import count `{n}` is the number of requirements actually created.
- **Changed values only.** Test case and script edits compare the sent fields against the record loaded before the save and write only when at least one value differs; `field_changes["fields"]` lists those names.

**Link targets** (built in the browser from `lib/routes.ts`; `requirement_id` comes from `field_changes["requirement_id"]`, set by the call site):

| `record_type` | Link |
|---|---|
| `execution` | `routes.execution(projectId, record_id)` |
| `batch_run` | `routes.batch(projectId, record_id)` |
| `requirement` | `routes.requirements(projectId)` |
| `scenario` | `routes.scenarios(projectId, { requirement })` |
| `test_case` | `routes.testCases(projectId, { requirement })` |
| `bug_report` | `routes.bugs(projectId, { report: record_id })` |
| `object_repository` | `routes.objectRepository(projectId)` |
| none | plain text |

`requirement_id` is added to `field_changes` by: scenario and test case generation, test case and script edits, script generation, scenario and test case approvals, script heals, and Jira sync rows. When it is missing, a `scenario` or `test_case` link opens the unfiltered list.

**API surface**:

| Endpoint | Method | Key inputs | Key outputs | Auth | Key errors |
|---|---|---|---|---|---|
| `/api/v1/projects/{project_id}/activity` | GET | `cursor`: string (opt), `limit`: int 1 to 50 (opt, default 20) | `ActivityFeedResponse` | `require_project_permission("Dashboard", "view")` | 401, 403, 404 project, 422 bad cursor or limit |
| `/api/v1/dashboard/activity` | GET | `cursor` (opt), `limit` (opt) | `ActivityFeedResponse`, each item with `project` | `get_current_user` + `has_permission("Dashboard", "view")`, then `accessible_project_ids` | 401, 403, 422 |

`ActivityFeedResponse` = `{ items: ActivityItem[], next_cursor: string | null }`.
`ActivityItem` = `{ id, timestamp (ISO 8601 UTC), category: "authoring" | "approvals" | "runs" | "quality", summary, outcome: "passed" | "failed" | "error" | null, actor: { kind: "user" | "source" | "system", name }, project: { id, name }, record: { type, id | null, requirement_id | null } | null }`.

Query: rows where `project_ref` is in the allowed set, `summary IS NOT NULL`, and `(action, module)` matches `FEED_EVENTS` (an `or_` of `and_` pairs, portable to SQLite and PostgreSQL), ordered `timestamp DESC, id DESC`, `limit + 1` rows to decide `next_cursor`. Cursor = URL safe base64 of `"<timestamp>|<id>"`, where the timestamp is normalised to **naive UTC with microseconds** (`YYYY-MM-DDTHH:MM:SS.ffffff`, no offset) on both encode and decode, because SQLite stores naive datetimes and compares them as text. The next page adds `timestamp < t OR (timestamp = t AND id < id)`. One `parse_cursor` function rejects bad base64, a bad timestamp, or a bad UUID with 422; `limit` outside 1 to 50 is 422. Ties within one microsecond are ordered by id, which is not significant. Users for the page load in one `IN` query. Routes stay thin; all of this lives in `activity_feed.py`.

All projects query: when `accessible_project_ids` returns None (Superadmin, Admin), the allowed set is just the existing project ids from `list_projects()`; otherwise their intersection. A second index `ix_audit_logs_feed_time` on `(timestamp, id)` serves this query. `list_projects()` on every poll is accepted at this scale (a handful of projects); revisit if it shows up in profiling.

The all projects route is callable by any role with `Dashboard.view`, returning only that caller's accessible projects (AC-2); the page stays Superadmin and Admin only in the UI. A test covers a Tester calling it.

**Value sourcing**:

| Action | Value | Source |
|---|---|---|
| Read | allowed projects (project feed) | the `project_id` path param, after the permission check |
| Read | allowed projects (all) | `project_service.repo.list_projects()` ids ∩ `accessible_project_ids(user, db)` (None means all existing) |
| Read | `category`, `outcome` | `FEED_EVENTS[(action, module)]`; outcome from the action (`RUN_PASS` → passed, `RUN_FAIL` → failed, `RUN_ERROR` / `BATCH_ERROR` → error, `BATCH_FINISH` → failed when `field_changes["failed"] > 0` else passed) |
| Read | `actor.name` | `users.full_name`, else `users.email` via `user_id`; else `actor_label`; else `System` (a deleted user shows `System`) |
| Read | `project.name` | all projects feed: the `list_projects()` result already loaded; project feed: the project loaded for the 404 check |
| Read | `record.requirement_id` | `field_changes["requirement_id"]`, read on the server only |
| Read | `next_cursor` | the last returned row's `timestamp` and `id`, when `limit + 1` rows came back |
| Write | `summary` record names | values already in scope at each call site (`data.title`, the upload filename, `issue_key`, returned lists' lengths); requirement title for generation events from one `project_service.get_requirement` call; test case `custom_id` and `title` from the loaded test case |
| Write | run duration | `ExecutionResult.duration_seconds`, formatted "12 s" / "3 min" |
| Write | batch counts | `BatchContext.passed`, `failed`, `skipped` at execution_service.py:511 |
| Write | run actor | `requested_by_user_id` (already passed to `run_execution_and_stream`); workspace runs through the webhook have no user → `Workspace` |
| Write | batch actor | new `requested_by_user_id` param on `start_batch_run`, from `user.id` at main.py:2724 |
| Write | script job actor | new `user_id` param on `script_generation_jobs.start`, from main.py:2572 |
| Write | edited fields | `data.model_dump(exclude_unset=True)` keys minus status fields, stored as `field_changes["fields"]` |
| Write | bug submit actor | the route's `user`, passed into `submit`; auto submit path → `Bug reporting agent` |
| UI | relative time | `timestamp` against the browser clock; exact time in the browser's locale |
| UI | link | *Link targets* table, from `record` and the item's project id (path param or `project.id`) |

**Key invariants**:
- A row is a feed entry only when its pair is in `FEED_EVENTS`, `summary` is set, and `project_ref` is set.
- At most one run finish entry per execution id: the backend path and the workspace webhook path never both finish one run (they are separate run kinds); a test guards it.
- `field_changes` never leaves the server through the feed.
- A feed write never raises into its caller.

**Security model**:
- Project feed: login, `Dashboard.view`, project access (spec 0020); refusals log through the existing refusal logger.
- All projects feed: login and `Dashboard.view`; rows filtered to existing projects the caller can access. Superadmin and Admin see all existing projects. The page itself stays Superadmin and Admin only in the UI (nextjs-frontend spec).
- Summaries are user facing text: no credentials, test data values, script text, record ids, or raw exception text. Actor emails are shown, as on the admin audit page.
- No compliance scope beyond the existing audit trail; the feed adds no deletion.

**Configuration required**: none. The 20 per page and 30 second poll are constants in the frontend card (`PAGE_SIZE`, `POLL_MS`).

**Frontend**:
- `frontend/lib/api/activity.ts`: typed `getProjectActivity(projectId, cursor?)` and `getAllActivity(cursor?)` on the shared client.
- `frontend/components/dashboard/activity-feed.tsx`: `ActivityFeed({ projectId? })` with `useInfiniteQuery`, `refetchInterval: 30_000`, `refetchOnWindowFocus: true`, `refetchIntervalInBackground: false`, `maxPages: 5`, query key `keys.activity(projectId ?? 'all')` in `lib/query.ts` (the release and cycle tab is not part of the key; the cache clears on logout like every other key). TanStack Query v5 refetches an infinite query page by page and recomputes each cursor from fresh data, so polling stays consistent; the list still dedupes by `id` when rendering as a guard. An `<ol aria-label="Activity">` of entries; summaries render as plain text (never `dangerouslySetInnerHTML`); Load more as a real button; status colours from the existing design tokens.
- `dashboard-page.tsx`: project dashboard adds a row after the `RecentExecutions` pair; all projects dashboard passes the card as `Metrics` children so it sits beside Recent executions.

**Critical test scenarios**:
- Happy path: approve a test case, run it, and watch both entries appear on the project dashboard within 30 seconds with the right actor and links, verifies **AC-1**, **AC-3**, **AC-4**, **AC-7**, **AC-8**
- Paging: 45 entries, load two more pages while new entries arrive, no duplicates or gaps, button hides at the end, verifies **AC-6**
- Exclusion: login, role change, and a pre existing row without summary never appear, verifies **AC-5**
- JSON mode: on the JSON provider, a project event has empty `project_id` but set `project_ref` and appears, verifies **AC-12**
- Failure: `log_audit` raising on commit leaves the approval response unchanged and logs a warning, verifies **AC-11**
- Auth/permission: no login 401; a Tester outside the project 403; missing project 404; the all projects feed for a Tester omits other projects and deleted ones, verifies **AC-2**, **AC-9**
- Privacy: response items carry no `field_changes`; a run that errors with an exception has a summary without the exception text, verifies **AC-10**
- States: empty project, first load failure with Retry, poll failure keeps entries, verifies **AC-13**

## Build plan

Tracer Bullet: the first slice carries one event (run finished) through schema, write, read route, and the project dashboard card; later slices add events and the second dashboard.

1. Thread: migration and model columns and index; baseline refresh; `log_audit` keyword arguments, `project_ref`, `logging`; `activity_feed.py` with `record_feed_event`, `feed_summary`, `FEED_EVENTS` holding the run finish pairs, the query and cursor; `GET /projects/{id}/activity`; run finish writes on both paths; `lib/api/activity.ts`, query key, `ActivityFeed` card on the project dashboard with polling, Load more, links, and all states; pytest for route, cursor (parse errors, and paging on both SQLite and PostgreSQL), JSON mode, write failure, and the spec 0018 retention drift test still passing, satisfies **AC-1**, **AC-3**, **AC-6**, **AC-7**, **AC-8**, **AC-9**, **AC-10**, **AC-11**, **AC-12**, **AC-13**
2. Remaining runs: run start, batch start, finish, and error, with `requested_by_user_id` threaded into `start_batch_run` (routes and chat); tests for one finish per single run and no per run rows for batch members, satisfies **AC-4**
3. Authoring events: requirement create and imports, scenario and test case generation, test case and script edits, script generation (sync route and job worker with `user_id`), satisfies **AC-4**
4. Approvals: `**feed` passthrough on `_approval_audit` and `_chat_approval_audit`; summaries and records in the status audit, satisfies **AC-4**
5. Quality: summaries and records on the scan, visual, heal, script heal, and Jira audit calls; new bug submit entry with the `user_id` param on `submit`; `FEED_EVENTS` complete with the reachability test; exclusion tests, satisfies **AC-4**, **AC-5**
6. All projects: `GET /dashboard/activity` with the access and existing project filter; card on `/dashboard` with project labels; permission tests, satisfies **AC-2**, **AC-9**
7. Browser test `frontend/e2e/` for the feed on both dashboards, and docs (`docs/api.md`, the dashboard feature doc), satisfies **AC-1**, **AC-2**, **AC-14**

## Consequences

**Positive**:
- One event store: the audit trail gains approvals, runs, and authoring it never had, so compliance improves alongside the feed.
- No new infrastructure; polling reuses TanStack Query.

**Negative / tradeoffs**:
- About 20 call sites change, several in background threads that need a user id threaded through; a missed site means a silent gap in the feed.
- Feed volume shares the `audit_logs` table and its (unbounded) retention; the table now grows with every run.
- Summaries are snapshots: a renamed test case keeps its old name in older entries.
- `audit_logs` has two project columns (`project_id` with a foreign key, `project_ref` without), which a reader must not confuse.
- Polling costs one small query (plus `list_projects()` on the all projects feed) per open dashboard every 30 seconds, for up to five loaded pages.
- `record_feed_event` opens a database connection per event, and `log_audit` runs a project lookup per call in JSON mode; fine at current volume, worth batching if runs grow large.

**Neutral**:
- Spec 0019 sync handles the SQLite side; PostgreSQL needs `alembic upgrade head`.
- The feed starts empty at release (no backfill).

## Follow-up

- [x] Scope row added: feature 24 in `docs/scope/scope.md`.
- [ ] `audit_logs` has no retention limit; if the table grows large, decide a limit in its own spec and add it to `docs/compliance/retention.md` (check whether it is already in the Gaps table).
- [ ] Category filter chips were left out; add a `category` query param later if the feed gets noisy.

## Rationale

Reasoning and options: see [rationale.md](rationale.md).
