# 0020. Rationale: check login and project access on every read route

## Context

Spec 0009 put a login, a role permission and a project access check on every route that changes data, and listed the read routes as a separate follow up ("GET routes stay open apart from credentials"). On 2026-12-07 a check of the running app showed what that leaves open: without any token, `GET /projects/{id}`, `/requirements`, `/testcases`, `/executions`, `/scenarios` and `/dashboard-metrics` all returned 200 with data. Anyone who can reach the server and knows or guesses a project ID can read requirements, test steps, test data, run results, screenshots, videos, Playwright traces and reports. Traces and screenshots can hold whatever the target application showed during a run.

Of the 77 `GET` routes in `backend/main.py`, 33 have no check at all and 14 check a role permission without checking the project (the token usage routes, `script-heals`, and five object repository reads). The rest already check login, permission and project access, some through `workspace_or_project_permission`, which also accepts the workspace secret for CI.

Three kinds of caller make reads harder than writes. The main UI opens artifacts with plain links, `window.open` and `EventSource`, none of which can send a Bearer header. The workspace page on port 3000 has no login and calls the backend directly from the browser. The workspace server reads settings, runs and harvest settings with no credentials, and quietly turns harvesting off if that read fails. Login already sets an HttpOnly `agentic_access` cookie (SameSite Lax), which `get_current_user` accepts when no Bearer token is sent.

If nothing changes, the project access model that specs 0005 and 0009 built only governs who can change data, not who can see it, and every new read route keeps shipping open.

## Options considered

### Option 1: Fix in place with the spec 0009 dependencies

Add `get_current_user`, `has_permission`, `require_project_access`, `authorize_project` or `workspace_or_project_permission` to each read route, add a helper that finds the project from a record, and extend the route audit to `GET`. Links and streams use the login cookie; the workspace uses its secret, through server side proxy routes for the browser page.

**Pros**:
- Reuses tested helpers and the refusal log; every route reads the same way as its write twin.
- The route audit catches the next open read route at test time.
- No new infrastructure, no schema change.

**Cons**:
- About 40 routes change, each one by hand, so the work is broad.
- Relies on the cookie for header less loads, so a tab opened after the session ends shows 401.

### Option 2: One middleware that guards every `/api/v1` read

A single HTTP middleware requires a login on every `GET` under `/api/v1`, then routes add project checks where they need them.

**Pros**:
- One place turns on the login requirement; a new route can't forget it.
- Small first change.

**Cons**:
- A middleware runs before FastAPI resolves the route, so it can't know the module, the project or the record; project access still has to be added route by route, which is the bulk of the work.
- Two places decide access (middleware and route), and the exceptions (secret routes, login) become path patterns that drift from the code.
- Errors and refusal logs would differ from the spec 0009 dependencies.

### Option 3: A FastAPI router with shared dependencies

Move the project scoped read routes into an `APIRouter(prefix="/api/v1/projects/{project_id}", dependencies=[...])` that checks login and project access once.

**Pros**:
- Project access is declared once for a whole group of routes.

**Cons**:
- Means moving dozens of routes out of `main.py` in the same change as a security fix, a large refactor riding along with it.
- The permission still differs per route (requirements, test cases, executions), so each route still needs its own check.
- Record based routes and the routes with no project in the path don't fit the prefix.

## Rationale

The gap is not a missing mechanism; spec 0009 already built every piece (identity from Bearer or cookie, role permission with the project role first, project access, ownership, the workspace secret, the refusal log, the route audit). What's missing is applying them to reads. Option 1 does exactly that and nothing else, so each route ends up with the same shape as its write twin, which is what a reviewer checks against.

Option 2 looks smaller, but it only solves the login half. Project access and ownership, which are the real cross project leaks, still need route level code, and splitting the decision across a middleware and the routes is how exceptions drift. Option 3 is a reasonable later refactor, but bundling a large move of routes with a security change makes both harder to review and to roll back.

The engineer chose to cover every read route, to require the module's view permission as well as project access (accepting that the seeded Stakeholder loses scenario and test case reads), to filter project lists to accessible projects, and to use the login cookie for links and streams. The cookie choice keeps the existing links working with no new endpoint, and it is safe for reads: a cross site page can make the browser send the cookie but can't read the response. For the workspace, the engineer chose server side proxy routes over a cookie across ports, because a cross port cookie would need CORS with credentials, which AGENTS.md says to keep off while any origin is allowed, and it would need a login on the workspace. Streams check once at connect so long runs aren't cut off, refuse with real HTTP errors so tools and logs see them, and keep the one event rule only for unknown batches so it can't be used to discover batch IDs. No external reader is known, so the checks switch on at once with no setting to forget.

A cross check on another model found eleven gaps in the first draft (the object repository reads, unlisted protected routes, which dependency reads a query `project_id`, a helper for secret plus record routes, reuse of the spec 0009 record helpers, foreign IDs in the workspace call, token usage rows with no project, static media links, the pytest login bypass, and two clarifications), plus soundness notes on stream reconnects, cookie identity across tabs, idle pages, the CORS invariant, framing and the proxy routes. The engineer accepted the recommended fix for each. It also suggested an app level login dependency as a simpler login half; that was not adopted, because secret routes would need opt out markers and the route audit already gives the same guarantee.

Two smaller calls I made: `GET /projects/{id}` needs project access but no module permission, because no seeded role except Superadmin and Admin has `Projects.view`, and requiring it would lock every Tester out of their own project; and token usage without a project filter is limited to accessible projects for non admins rather than refused, so the token usage page keeps working for a Project Manager. The runner up for the second was to require a project filter for non admins, which is simpler but breaks the page's default view.

## Read route inventory (2026-12-07)

From `backend/main.py` on branch `fix/project-members-access`:

- **No check (33)**: `/projects`, `/projects/{id}`, `/projects/{id}/dashboard-metrics`, `/dashboard/all-metrics`, `/external-tools`, `/projects/{id}/releases`, `/releases/{id}/cycles`, `/projects/{id}/cycles`, `/projects/{id}/requirements`, `/projects/{id}/scenarios`, `/projects/{id}/testcases`, `/settings`, `/projects/{id}/testcases/{tid}/execution-stream`, `/projects/{id}/batches/{bid}/stream`, `/projects/{id}/executions`, `/projects/{id}/executions/{eid}`, the eight execution artifact routes (screenshot, screenshot and screenshots by filename, video, trace, pdf, html, junit), the two `/api/artifacts/{eid}` screenshot routes, `/projects/{id}/traces`, `/scenarios/{sid}/notes`, `/testcases/{tid}/notes`, `/projects/{id}/testcases/{tid}`, `/playwright/workspace`, `/executions/{eid}`, `/object-repository/harvest-settings`.
- **Permission but no project check (14)**: the eight `/token-usage/*` routes, `/projects/{id}/testcases/script-heals`, and the object repository reads `/permissions`, `/pages`, `/pages/{page_id}/elements`, `/heals` and `/scan/{scan_id}` (found by the cross check; the first inventory scan missed them because their path is built from the `_OBJREPO` constant).
- **Login but no permission or project check (1)**: `/projects/{id}/script-generation-jobs/{job_id}`.
- **Already protected**: accessibility, visual, knowledge, documents, healing runs, bug reports, chat, agent activity, admin, members, the two gate routes, credentials, and the capture and scan settings routes.

Callers that can't send a Bearer header: the screenshot and video links and the PDF, HTML and JUnit `window.open` calls in `frontend/js/app.js`, the `EventSource` in `app.js`, and the `/api/artifacts/...` screenshot URLs written into saved HTML reports by `report_service.py`. Workspace callers: `app/page.tsx` (browser: projects, test cases, workspace), `lib/execution-engine.ts` (server: settings, harvest settings), `app/api/status/route.ts` (server: executions).
