# Review, fix/project-members-access, 2026-12-07

**Reviewed by**: Sonnet 5.5 (author on Claude)
**Scope**: 40 files, branch vs main
**Verdict**: Approve with nits

## Summary
Implements spec 0020: login, module permission and project ownership checks on read routes, the workspace secret proxy routes, token usage scoping, cookie-based artifact and stream reads, and the frontend refresh and stream reconnect logic. The checks are consistent with the spec's route map, cross project record lookups return 404, and the JSON and Postgres token usage filters agree. I found no blockers or majors. The targeted tests (read route access, route audit, token usage: 79) pass.

## Minor
### 🟡 Workspace proxy routes carry no login, `backend/playwrightt/app/api/backend/projects/route.ts:7`
**Problem**: `/api/backend/projects`, `/projects/{id}/testcases` and `/workspace` forward with the workspace secret and require no login, so anything that can reach port 3000 reads every project.
**Why it matters**: Spec accepts this while bound to 127.0.0.1, but a rebinding or a non-loopback bind turns it into an open read proxy. Responses have no CORS headers, so cross-site reads are blocked.
**Suggested fix**: Document the loopback-only requirement in the workspace docs, and consider a Host header check in `forwardGet`.

### 🟡 Project existence is revealed to non-members, `backend/main.py:844`
**Problem**: `GET /projects/{id}` returns 403 for an existing project and 404 for a missing one, so project IDs can be probed (spec AC-2 asks for exactly this; the record-level 404 invariant does not extend to projects).
**Suggested fix**: Acceptable given UUIDs; note it in the spec's security model.

### 🟡 Stream probe opens a second server-side stream, `frontend/js/api.js:~225`
**Problem**: `probeStreamStatus` fetches the live stream URL and aborts after headers. For a network blip the probe can briefly start a second generator server side that only ends on disconnect detection.
**Suggested fix**: Acceptable; consider a HEAD-like status check route if streams become heavy.

### 🟡 Token usage `/calls` pagination and facets rely on the service-level filter only, `backend/main.py:3044`
**Problem**: Only `token_usage_filters` enforces scoping; any future route that builds `TokenUsageFilters` by hand (like `get_activity_traces`) must remember `project_ids`. `budget_status` was fixed to carry scope, which shows the risk.
**Suggested fix**: Add a test that every `/token-usage` GET route goes through `token_usage_filters` (or note it in AGENTS.md).

## Nits
- ⚪ `backend/main.py:4078`, `mappings =db.query` missing space.
- ⚪ `docs/specs/0020-read-route-access-checks/index.md:4`, status still "Proposed" though implemented.
- ⚪ `backend/dependencies/auth_dependencies.py:~64`, `ALL_PROJECTS_ROLES` defined after its first use inside `require_project_access` (works at call time, reads oddly).
- ⚪ `backend/main.py:~3450`, `GET /executions/{id}` now returns the model dump plus `project_id`; fields the workspace status route reads are all present, but the response no longer carries unknown raw keys.

## Strengths
- Every record-by-ID route resolves the project from the record and returns 404 for foreign records; artifact files stay inside the execution folder and carry `X-Frame-Options: DENY`.
- Proxy routes rebuild fixed backend paths from UUID-validated values (no path injection) and never expose the secret; stream checks run as dependencies before streaming; a failed Bearer never falls back to the cookie.
- Postgres and JSON token usage filters agree (including the empty project set and unassigned rows), and `budget_status` is scoped too.

## Test coverage
`test_read_route_access.py` (434 lines) plus the extended route audit (now covers GET) and CORS credentials check cover the grid of no login, wrong role, foreign project, secret and token scoping. Frontend refresh and reconnect logic has no automated test in the diff (browser tests not run in this review).
