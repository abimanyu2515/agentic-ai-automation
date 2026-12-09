# Old frontend

## Overview

The frontend is a vanilla HTML, CSS, and JavaScript single page application served by the FastAPI backend. It manages authentication, project selection, requirement and test case workflows, execution streams, dashboards, settings, and artifact links through the API client.

## Key files

| File | Owns |
|---|---|
| `frontend-legacy/index.html` | Page layout, navigation, forms, modals, and view containers |
| `frontend-legacy/js/app.js` | Main application state, event handlers, project selection, rendering, and workflow actions |
| `frontend-legacy/js/api.js` | Authenticated API requests and endpoint wrappers |
| `frontend-legacy/js/components.js` | Shared HTML rendering helpers and reusable tables |
| `frontend-legacy/js/token-utilization.js` | Token Utilization view: usage and cost charts, breakdowns, call log, budget and pricing |
| `frontend-legacy/js/chat.js` | Chat assistant floating button and panel (spec 0005) |
| `frontend-legacy/js/chat-context.js` | Pure open item bookkeeping per list view, sent to chat as view context |
| `frontend-legacy/js/object-repository.js` | Object repository view |
| `frontend-legacy/js/bug-reports.js` | Bugs view: review, edit, and submit bug report drafts to Jira |
| `frontend-legacy/js/accessibility.js` / `frontend-legacy/js/visual.js` | Accessibility and visual regression sections of execution details, and their scan panels on the project page |
| `frontend-legacy/js/agent-activity.js` | "What the agents are doing" panel: `start` polls the steps of a request, `follow` takes steps from an open stream |
| `frontend-legacy/js/sidebar-toggle.js` | Sidebar open/close button, Ctrl+B shortcut, and the collapsed state hint in `localStorage` |
| `frontend-legacy/js/healing-runs.js` | Self healing runs section of the Execution Workspace page, and the healing card of the live and finished run views |
| `frontend-legacy/js/golden-dataset.js` | Golden dataset panel of the Test Cases page (spec 0023): import preview, hand edits, promote, and scoring runs it polls |
| `frontend-legacy/css/styles.css` | Global layout, themes, forms, tables, and dashboard styling |

## Conventions

* Keep API access in `frontend-legacy/js/api.js` and use the shared `request` helper for authentication and error handling.
* Scope project data requests with the selected project ID.
* Keep escaped user supplied values rendered with `escapeHTML`.
* Store the active project ID in `localStorage` only as a selection hint. Reload the project from the backend before using it.
* Preserve the existing single page view and modal patterns rather than introducing a second frontend framework.
* Treat the backend project target URL as the source of truth. Do not add demo application URLs as frontend defaults.
* The chat panel lives outside the view panels, so switching views never resets it. Its open state and active thread are `localStorage` hints only; always load the thread from the server.
* Modules import each other with a `?v=N` cache busting query. Bump it when you change the imported file.
* Every `API.<name>` call must exist on the client in `api.js`; `backend/tests/test_frontend_api_calls.py` fails otherwise, since the frontend has no unit test runner.
* Bump `?v=N` in every file that imports the module, never just one; mismatched queries load two copies of the module. A changed `app.js` also needs its `?v=N` bumped in `index.html`.
* A view that starts agents has an `agent-activity-layout` wrapper in `index.html` with a `<view>-agent-activity` mount. Call `this.activityPanel(view).start(...)`, pass the returned `id` to the API call, and call `finish(succeeded)` in `finally`. Starting again for the same project and requirement joins the open run.
* Open a backend file in a new tab (PDF, report, video, screenshot) with `openWithFreshLogin`, so the tab gets a valid login cookie (spec 0020).
* The backend checks the project role first, and the page only knows the global role. A project read a role may lack passes `{ quietForbidden: true }` and treats a 403 as empty, rather than skipping on `hasPermission`.
* A control that needs a permission carries `data-requires="Module.action"`. If a table renders it after login, also list the permission in `PERMISSION_GATED_ACTIONS` in `app.js`.

## Gotchas

* The frontend is served by FastAPI and is not the primary source for the Next.js execution workspace.
* Execution status is streamed and rendered asynchronously. Do not assume a request response contains the final execution result.
* Project settings include credentials, but passwords must remain masked and must not be rendered into normal API responses.

_Drafted by /audit from the repo, worth a quick human pass. Edit freely: once a line stops matching this draft, later runs treat it as curated and will flag rather than overwrite it._
