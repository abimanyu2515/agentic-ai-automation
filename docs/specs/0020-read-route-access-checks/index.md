# 0020. Check login and project access on every read route

**Date**: 2026-12-07
**Status**: Accepted

## Summary

Spec 0009 protected every route that changes data, but the read routes were left for later. Today 33 of the 77 read (GET) routes answer anyone who can reach the server: project details, requirements, test cases, runs, screenshots, videos, traces and reports. Fourteen more check the role permission but not the project. This spec applies the same rule to reads: you need a login (or the workspace secret), the module's view permission, and access to the project. The browser keeps working because links and live streams use the login cookie the app already sets, and the workspace page reaches the backend through its own server routes that add the secret.

## Requirements

**User stories**:
- As a project manager, I want my project's requirements, test cases and run artifacts hidden from people outside the project, so a URL or a guessed ID reveals nothing.
- As a Tester assigned to one project, I must not be able to read another project's data by editing a URL.
- As the person running the server, I want an unauthenticated request to read nothing except the login routes.
- As a user of the app and the workspace, I want screenshots, videos, reports, live run logs and the workspace page to keep working after the checks go in.

**Acceptance criteria**:
- **AC-1**: Every `GET` route returns 401 without a valid login (a Bearer token, or the `agentic_access` cookie when no Bearer token is sent). The only exceptions are routes that accept the workspace secret instead (AC-8, the existing gate and capture settings routes, `GET /projects/{id}/credentials`), and the allow list in the route audit (AC-14), which starts empty for `GET`.
- **AC-2**: A project scoped read checks the module and action in the *Read route map* below and project access (Superadmin, Admin, project owner, or a project assignment). A user without the permission gets 403 with the existing `Access Denied: Role '<role>' does not have '<action>' permission for '<module>'` message. A user without project access gets 403. A project that doesn't exist returns 404.
- **AC-3**: Every requirement, scenario, test case, release, batch, execution, job, object repository page, element or scan named in the path or query must belong to that project. If it doesn't, the route returns 404 for that record type and reads nothing. An artifact file is served only from the folder of an execution that belongs to the project. One exception keeps the workspace page working: in `GET /playwright/workspace?test_case_ids=a,b,c`, an ID that is unknown or belongs to another project is skipped silently, as today; a single foreign `test_case_id` is 404.
- **AC-4**: Routes with no `project_id` in the path (`/scenarios/{id}/notes`, `/testcases/{id}/notes`, `/releases/{id}/cycles`, `/executions/{id}`, `/api/artifacts/{execution_id}/screenshot(s)/{filename}`, and `/playwright/workspace?project_id=`) resolve the project from the record or the query, then apply AC-2 and AC-3 to it. A record that doesn't exist returns 404.
- **AC-5**: `GET /projects` returns only the projects the caller can access: all of them for Superadmin, Admin and the workspace secret, otherwise the ones the user owns or is assigned to. `GET /dashboard/all-metrics` needs `Dashboard.view` and counts only those same projects.
- **AC-6**: The token usage routes keep `TokenUsage.view`. With a `project_id` filter, the caller also needs access to that project (403 otherwise). Without one, a caller who isn't Superadmin or Admin sees only the usage of projects they can access, and never rows with no project (chat help and other global calls). This applies to `/summary`, `/periods`, `/timeseries`, `/breakdown`, `/calls`, `/facets` and `/export.csv`. `/pricing` and `/settings` are global configuration and need only `TokenUsage.view`.
- **AC-7**: `GET /settings` and `GET /external-tools` need `Settings.view`. `GET /settings` and `GET /object-repository/harvest-settings` also accept the workspace secret.
- **AC-8**: These routes accept a valid `X-Webhook-Secret` or a signed in user who passes AC-2 to AC-4: `GET /projects`, `GET /projects/{id}/testcases`, `GET /projects/{id}/executions`, `GET /executions/{id}`, `GET /playwright/workspace`, `GET /settings` and `GET /object-repository/harvest-settings`. The workspace server sends the secret on every one of these calls. The workspace browser page never calls the backend directly: it calls new workspace API routes that add the secret on the server, so the secret never reaches the browser. The workspace page still lists projects and test cases, loads scripts, runs them, shows run status, and keeps harvesting on.
- **AC-9**: Reads the browser makes without a Bearer header use the login cookie under the same rules: screenshot and video links, PDF, HTML and JUnit opened in a new tab, screenshots inside a saved HTML report, and the two live streams. A Bearer token that fails never falls back to the cookie.
- **AC-10**: The single run and batch streams check login, permission, project access and ownership once, before streaming starts, and answer 401, 403 or 404 as plain HTTP errors. An open stream keeps running until `Completed` even if the token expires meanwhile. For an unknown batch, a foreign batch, or a batch from before a restart, the batch stream keeps today's rule: one event, then end. When a stream errors before its run finished, the page asks the stream URL for its status with `fetch`. Only on 401 does it refresh the login once, clear the shown log, and reopen the stream (a reopened stream sends every event again from the start). If the refresh fails, or the status is 403 or 404, it shows "Your session ended, sign in again" or the backend's reason. A plain network drop does not trigger a refresh.
- **AC-11**: Before the main UI opens a PDF, HTML report, JUnit file, video or screenshot in a new tab, it refreshes the login when the access token expires within 60 seconds, so the tab gets a valid cookie. This covers `window.open` calls and the static screenshot and video links (one delegated click handler on links to `/api/v1/projects/`). The tab opens first, synchronously, then the refresh runs, then the tab's location is set, so popup blockers allow it (the pattern of `openAuthorizedReport`). The page also refreshes when it becomes visible again (`visibilitychange`) and the token expires within 60 seconds, so images in a page left open keep loading.
- **AC-12**: A role without `Settings.view` doesn't load settings at startup and sees no error. A role without `Scenarios.view` or `TestCases.view` (the seeded Stakeholder) doesn't see those tabs and gets no error toast while the app loads. Any other 403 on a read shows the backend's reason in a toast, as spec 0009 AC-10 does for writes.
- **AC-13**: Every refusal on a read writes one warning log line, in the format of spec 0009 AC-11 (user ID, role, method, path without the query string, module and action, project ID, reason code `no_login`, `no_permission`, `no_project_access` or `bad_secret`). It never includes a secret, token, cookie or request body.
- **AC-14**: The pytest route audit also covers `GET`. It fails when a `GET` route has no identity dependency (a user dependency, a secret dependency, or `workspace_or_project_permission`), unless it's on the explicit `GET` allow list, which starts empty.

## Decision

**Chosen option**: Option 1: Fix in place with the dependencies spec 0009 introduced.

Add the checks route by route with the existing helpers (`get_current_user`, `has_permission`, `require_project_access`, `authorize_project`, `workspace_or_project_permission`), add one helper that resolves the project from a record for reads, and extend the route audit to `GET`. The browser keeps working through the existing login cookie, and the workspace through the existing secret.

## Rationale

Reasoning and options: see [rationale.md](rationale.md).

## Feature design

**Data model sketch**: no schema change and no seed change. Reads reuse the seeded `view` permissions. The seeded Stakeholder role keeps its grants, so it loses scenario and test case reads it has today (see Consequences).

**Read route map** (all paths under `/api/v1` unless shown; "access" means project access; "owns" means the AC-3 check; "secret" means `X-Webhook-Secret` is also accepted):

| Route | Permission | Extra checks |
|---|---|---|
| `/projects` | login | filtered to accessible projects (AC-5); secret |
| `/projects/{project_id}` | login | access (no module, no role has `Projects.view`) |
| `/projects/{project_id}/dashboard-metrics` | `Dashboard.view` | access |
| `/dashboard/all-metrics` | `Dashboard.view` | counts accessible projects only (AC-5) |
| `/projects/{project_id}/requirements` | `Requirements.view` | access |
| `/projects/{project_id}/scenarios` | `Scenarios.view` | access |
| `/scenarios/{scenario_id}/notes` | `Scenarios.view` | project from scenario (AC-4) |
| `/projects/{project_id}/testcases` | `TestCases.view` | access; secret |
| `/projects/{project_id}/testcases/{test_case_id}` | `TestCases.view` | access, owns test case |
| `/projects/{project_id}/testcases/script-heals` | `TestCases.view` | access (permission already checked today) |
| `/testcases/{test_case_id}/notes` | `TestCases.view` | project from test case (AC-4) |
| `/playwright/workspace?project_id=` | `TestCases.view` | project from query, owns every test case named; secret |
| `/projects/{project_id}/script-generation-jobs/{job_id}` | `Playwright.view` | access, owns job (login already checked today) |
| `/projects/{project_id}/releases` | `Executions.view` | access |
| `/projects/{project_id}/cycles` | `Executions.view` | access |
| `/releases/{release_id}/cycles` | `Executions.view` | project from release (AC-4) |
| `/projects/{project_id}/executions` | `Executions.view` | access; secret |
| `/projects/{project_id}/executions/{execution_id}` | `Executions.view` | access, owns execution |
| `/executions/{execution_id}` | `Executions.view` | project from execution (AC-4); secret |
| `/projects/{project_id}/executions/{execution_id}/screenshot`, `/screenshot/{filename}`, `/screenshots/{filename}`, `/video`, `/trace`, `/pdf`, `/html`, `/junit` | `Executions.view` | access, owns execution, file inside that execution's folder |
| `/api/artifacts/{execution_id}/screenshot/{filename}`, `/screenshots/{filename}` | `Executions.view` | project from execution (AC-4), file inside its folder |
| `/projects/{project_id}/traces` | `Executions.view` | access |
| `/projects/{project_id}/object-repository/permissions`, `/pages` | `ObjectRepository.view` | access (permission already checked today) |
| `/projects/{project_id}/object-repository/pages/{page_id}/elements` | `ObjectRepository.view` | access, owns page |
| `/projects/{project_id}/object-repository/heals` | `ObjectRepository.view` | access |
| `/projects/{project_id}/object-repository/scan/{scan_id}` | `ObjectRepository.view` | access, owns scan |
| `/projects/{project_id}/testcases/{test_case_id}/execution-stream` | `Executions.view` | access, owns test case; checked before streaming (AC-10) |
| `/projects/{project_id}/batches/{batch_id}/stream` | `Executions.view` | access; checked before streaming; unknown or foreign batch keeps the one event rule (AC-10) |
| `/token-usage/summary`, `/periods`, `/timeseries`, `/breakdown`, `/calls`, `/facets`, `/export.csv` | `TokenUsage.view` (unchanged) | access to a `project_id` filter; otherwise limited to accessible projects and no rows without a project, for non admins (AC-6) |
| `/token-usage/pricing`, `/token-usage/settings` | `TokenUsage.view` (unchanged) | none (global configuration) |
| `/settings` | `Settings.view` | secret |
| `/external-tools` | `Settings.view` | none |
| `/object-repository/harvest-settings` | `Settings.view` | secret |
| `/auth/me` | login | unchanged |

**Already protected, unchanged** (each already checks login, the module permission and project access, or a secret; listed so the map covers all 77 read routes):
- Accessibility: `/projects/{id}/executions/{eid}/accessibility`, `/accessibility/reports`, `/accessibility/reports/{rid}`, `/accessibility/reports/{rid}/screenshots/{name}`, `/accessibility/scan-pages`.
- Visual: `/projects/{id}/executions/{eid}/visual`, `/visual/reports`, `/visual/reports/{rid}`, `/visual/reports/{rid}/images/{kind}/{page_id}`, `/visual/baselines`, `/visual/baselines/{bid}/image`, `/visual/scan-pages`.
- Gates (secret or user): `/projects/{id}/accessibility/gate`, `/projects/{id}/visual/gate`.
- Knowledge: `/projects/{id}/documents`, `/projects/{id}/knowledge/status`.
- Healing runs: `/projects/{id}/healing-runs`, `/healing-runs/{eid}`.
- Bug reports: `/projects/{id}/bug-reports`, `/bug-reports/{rid}`.
- Batch report: `/projects/{id}/batches/{bid}/html` (`Executions.view`, access, and another project's batch is 404).
- Chat: `/projects/{id}/chat/threads`, `/chat/threads/{tid}/messages`, `/chat/messages/{mid}/action`. Agent activity: `/projects/{id}/agent-activity/{aid}`.
- Members and admin: `/projects/{id}/users` (fixed on 2026-12-07), `/admin/users`, `/admin/roles`, `/admin/permissions`, `/admin/audit-logs` (global `Users.view`, `Roles.view`, `Permissions.view`, `Settings.view`).
- Secret only: `/projects/{id}/credentials`, `/accessibility/scan-settings`, `/visual/capture-settings`.

**New and changed helpers**:
- Record lookups: extend the spec 0009 helpers `_project_of_scenario` and `_project_of_test_case` (`backend/main.py`) with `_project_of_release`, `_project_of_execution` and `_project_of_job`. Each returns the project ID through the parent chain, or None for a missing record or a broken chain, which the route turns into 404. The route then calls `authorize_project` for the module and action in the map. No parallel helper.
- `workspace_or_signed_in()`: a body less form of the existing `workspace_or_user` dependency. It returns the existing `Caller` (`user` is None for a valid `X-Webhook-Secret`, else the signed in user), checking no permission itself. Used by the secret routes that have no `project_id` to check against: `GET /projects`, `GET /executions/{id}` (the route resolves the execution's project and authorizes a user caller), `GET /settings` and `GET /object-repository/harvest-settings` (the route checks `Settings.view` for a user caller). The marker `workspace_or_user = True` keeps the route audit happy.
- `GET /playwright/workspace` uses the existing `workspace_or_project_permission("TestCases", "view")`, which reads `project_id` from the query on that route (`has_permission` reads only path parameters, so it would check the global role).
- `accessible_project_ids(user, db)`: `None` (meaning all) for Superadmin, Admin and the workspace secret, otherwise the IDs the user owns plus the IDs in `ProjectUserDB`. Used by `GET /projects`, `GET /dashboard/all-metrics` and the token usage filters.
- Token usage: `TokenUsageFilters` gains `project_ids: list[UUID] | None` and `exclude_unassigned: bool`. `token_usage_filters` sets them from `accessible_project_ids` for a non admin without a `project_id`.
- Streams: the stream routes take their checks as normal FastAPI dependencies, which run before `StreamingResponse` starts, so a refusal is a plain HTTP error.
- Artifact responses (screenshots, video, trace, PDF, HTML, JUnit) send `X-Frame-Options: DENY`, so another local page can't frame them with the user's cookie.

**Workspace changes** (`backend/playwrightt/`):
- New server routes `app/api/backend/projects/route.ts`, `app/api/backend/projects/[projectId]/testcases/route.ts` and `app/api/backend/workspace/route.ts` forward the GET to the backend with the header from `lib/backend-auth.ts`, and pass the status and body back unchanged. Each forwards one fixed backend path only, never a path taken from the request, and answers 400 when `projectId` or a test case ID is not a UUID, so the routes can't become an open read proxy.
- `app/page.tsx` calls those routes instead of `getBackendUrl()`.
- `lib/execution-engine.ts` (settings, harvest settings) and `app/api/status/route.ts` (executions) send the secret header.

**Main UI changes** (`frontend/js/`):
- `loadSettings()` runs only when the user has `Settings.view` (from the permissions `loadMyPermissions()` already loads).
- `enforceUIPermissions()` hides the scenario and test case views for a role without `Scenarios.view` or `TestCases.view`, and the load path skips those requests.
- One helper, `openWithFreshLogin(url)`, used by every `window.open` and by a delegated click handler on links to `/api/v1/projects/`: it opens the tab synchronously, calls the existing shared refresh in `api.js` when the access token in `sessionStorage` expires within 60 seconds, then sets the tab's location. A `visibilitychange` listener runs the same refresh check.
- `EventSource` streams get the AC-10 `onerror` flow: only while the run isn't finished, probe the stream URL's status with `fetch`, refresh once on 401, clear the shown log, reopen.

**Value sourcing**:
| Action | Value produced or displayed | Source |
|---|---|---|
| Any read | The caller's identity | Bearer header, else the `agentic_access` cookie (`_presented_token`), else `X-Webhook-Secret` where the map allows it |
| Project scoped read | The role used for the permission check | `check_permission`: the project role from `ProjectUserDB`, else the global `UserDB.role` (spec 0005) |
| Record based read | The project to check | The record's parent chain: notes → scenario or test case → requirement → project; release → project; execution → `project_id` column |
| `GET /projects`, `/dashboard/all-metrics`, token usage | The accessible project set | `accessible_project_ids`: `projects.owner_id` plus `project_users.project_id` for the user |
| Token usage without a filter | Which usage rows a non admin sees | Token usage records filtered by the accessible project set |
| Artifact files | Which folder a filename may come from | The execution's artifact folder, resolved through `artifact_path` as today |
| Refresh before opening a tab | When the access token expires | The `exp` claim of the access token in `sessionStorage` (decoded in the browser, not verified) |
| Workspace server calls | The secret | `WORKSPACE_WEBHOOK_SECRET`, read by `lib/backend-auth.ts` on the server |

**Key invariants**:
- No `GET` route reads project data before identity, permission, access and ownership are checked.
- A refusal never reveals whether a record exists in another project: a foreign record is 404, the same as a missing one.
- The workspace secret never reaches a browser.
- Writes keep the cross origin check from spec 0009. Reads don't need it (`refuse_cross_origin_write` already returns early for `GET`, `HEAD` and `OPTIONS` in `auth_dependencies.py`), because a cross site page can't read a response the browser fetched with the cookie.
- That last point holds only while CORS keeps `allow_credentials=False`. A test fails if it is ever turned on while `allow_origins` contains `*`.
- `GET /projects/{id}` needs project access but no module permission, on purpose: no seeded role except Superadmin and Admin has `Projects.view`, and requiring it would lock every Tester out of their own project.

**Security model**: roles and project access follow the existing RBAC (spec 0005 `check_permission`, project role before global role, Superadmin always allowed). The workspace secret holder can read every project, which matches today's local only workspace bound to `127.0.0.1`. The new workspace proxy routes have no login either, so any process on the machine can read every project through them: the same trust level as the workspace today, accepted while it stays bound to `127.0.0.1`. Secrets live in `.env` only and are compared in constant time.

**Configuration required**: none new. `WORKSPACE_WEBHOOK_SECRET` (spec 0009) must be set for both the backend and the workspace, as today.

**Critical test scenarios** (the no login and refusal tests turn off the test login with `monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)`, as `test_route_permissions.py` does, because `get_current_user` otherwise returns a Superadmin under pytest when no token is sent):
- Happy path: a Tester assigned to project A lists its test cases, opens a run's PDF in a new tab through the cookie, and watches a live run stream, verifies **AC-2**, **AC-9**, **AC-10**.
- No login: every `GET` route without a token or cookie returns 401, driven by the route list, verifies **AC-1**, **AC-14**.
- Cross project: a Tester of project A reads project B's requirements, a run's video, and a test case note by ID, and gets 403 or 404, verifies **AC-2**, **AC-3**, **AC-4**.
- Lists: a Tester sees only project A in `GET /projects`, dashboard totals and token usage, verifies **AC-5**, **AC-6**.
- Workspace: with the secret set, the workspace page loads projects and test cases through its own routes and a run finishes with harvesting on; with a wrong secret the backend answers 401 and logs `bad_secret`, verifies **AC-8**, **AC-13**.
- Stream past expiry: a stream opened with a token that expires mid run keeps streaming to `Completed`; a reconnect after expiry refreshes, clears the log and reopens without duplicate lines; a network drop doesn't trigger a refresh, verifies **AC-10**.
- Object repository: a Tester of project A reads project B's pages, elements and heals and gets 403 or 404, verifies **AC-2**, **AC-3**.
- Media link after idle: with an access token expiring in 30 seconds, clicking a video link opens a tab that loads, verifies **AC-11**.
- Stakeholder: signs in with no error toast, sees no scenarios or test case tabs, verifies **AC-12**.

## Build plan

Tracer Bullet: the first slice carries one read path through every layer (backend check, route audit, main UI, workspace), then the rest of the routes follow the same pattern.

1. Thin thread: protect `GET /projects/{id}/testcases` with `workspace_or_project_permission("TestCases", "view")`; extend the route audit to `GET` with a `PENDING_GET` list holding every other open read route; add the workspace proxy route for test cases and switch `page.tsx` to it; add grid tests (no login, wrong role, other project, missing project, secret), satisfies **AC-1**, **AC-2**, **AC-8**, **AC-13**, **AC-14**.
2. The remaining project scoped list and detail routes in the map (project, dashboard metrics, requirements, scenarios, test case detail, script heals, script generation jobs, releases, cycles, traces, executions, execution detail, the five object repository reads), each removed from `PENDING_GET`, satisfies **AC-2**, **AC-3**.
3. Record based routes: the `_project_of_*` helpers, `workspace_or_signed_in()`, the notes routes, release cycles, `/executions/{id}`, `/playwright/workspace` with its skip rule for foreign IDs, satisfies **AC-4**, **AC-3**.
4. Lists and totals: `accessible_project_ids`, `GET /projects`, `GET /dashboard/all-metrics`, the token usage filters, satisfies **AC-5**, **AC-6**.
5. Global reads: `GET /settings`, `GET /external-tools`, `GET /object-repository/harvest-settings` with `workspace_or_permission`, satisfies **AC-7**.
6. Workspace: the projects and workspace proxy routes, `page.tsx`, and the secret on the engine and status calls; a workspace run with harvesting checked end to end, satisfies **AC-8**.
7. Artifacts and streams: the execution artifact routes, `/api/artifacts`, both streams checked before streaming, with the cookie, and `X-Frame-Options: DENY` on artifact responses, satisfies **AC-3**, **AC-4**, **AC-9**, **AC-10**.
8. Main UI: settings load gated by permission, hidden scenario and test case views, `openWithFreshLogin` with the delegated link handler and the `visibilitychange` check, the stream reconnect flow; a browser test as Tester and as Stakeholder, satisfies **AC-10**, **AC-11**, **AC-12**.
9. Empty `PENDING_GET`; add the CORS credentials test; update `docs/api.md` with the read route map and the setup notes for the workspace, satisfies **AC-14**.

Slice order note: step 1 moves only `GET /projects/{id}/testcases` behind the secret, together with its proxy route and the `page.tsx` change. `/projects` and `/playwright/workspace` stay open until step 6, and `/settings` and harvest settings until step 5, which must add the secret to `execution-engine.ts` in the same slice, or harvesting silently turns off.

## Consequences

**Positive**:
- Project data, run artifacts and reports are readable only by people with access, closing the gap spec 0009 left open.
- One rule for reads and writes: the role and project checks mean the same thing everywhere.
- The route audit stops a new open read route from shipping.

**Negative / tradeoffs**:
- The seeded Stakeholder role loses scenario and test case reads it has today, because it has no `Scenarios.view` or `TestCases.view`. An admin can grant them per project if stakeholders need them.
- Anything outside the app that read these routes without a login now gets 401. None is known; CI already uses the gate routes with the secret.
- A tab opened long after its link (or reloaded after the refresh token expires) shows 401 until the user signs in again.
- The workspace secret still reads every project. That is acceptable only while the workspace stays bound to `127.0.0.1`.
- About 45 routes change in one feature, so the build is broad, even if each change is small.
- The cookie belongs to the browser, while the Bearer token belongs to one tab (`sessionStorage`). If user B signs in in another tab, the cookie becomes B's, and links opened from user A's tab load as B. That is accepted: one person per browser profile is the normal case, and nothing written uses the cookie identity without the cross origin check.

**Neutral**:
- No schema, seed or migration change.
- A saved HTML report opened from disk (`file://`) never loaded its `/api/artifacts/...` screenshots, so that is not a regression.
- An app level login dependency for every route was considered for the login half and not adopted: secret routes would need opt out markers, and the route audit already guarantees the same.
- FastAPI's own `/docs` and `/openapi.json` stay open; they describe the API but hold no project data.

## Follow-up

- [ ] Decide whether `/docs` and `/openapi.json` should need a login outside development.
- [ ] Revisit the Stakeholder grants (`Scenarios.view`, `TestCases.view`) after this ships, if stakeholders ask for them.
- [x] Enroll this spec as a feature in `docs/scope/` (feature 19).

## Migration plan

**Strategy**: big bang, switched on at once (no setting). The checks apply as soon as it's deployed.
**Phases**:
1. Deploy the backend, workspace and main UI changes together, so the workspace proxy routes and the secret headers exist when the backend starts refusing.
**Rollback**: revert the feature's merge commit. No data changes, so nothing else needs undoing.
**Risks**: a workspace started without `WORKSPACE_WEBHOOK_SECRET`, or with a different value, can't list projects or test cases and runs with harvesting off. Startup already warns when the backend secret is empty (spec 0009 AC-8).
