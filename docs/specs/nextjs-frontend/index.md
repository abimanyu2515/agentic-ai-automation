# 0014. Move the frontend and the Playwright workspace into one Next.js app on port 3000

**Date**: 2026-12-04 (updated 2026-12-05: golden dataset comparison, scenario `path_type`, buttons that call more than one route)
**Status**: In Progress

## Summary

The whole user interface moves from plain HTML and JavaScript, served by FastAPI on port 8000, to one Next.js app on port 3000. The Playwright execution workspace moves out of `backend/playwrightt` and becomes part of that same app. FastAPI keeps login, the database, the agents, and every other backend job. The old interface keeps working on port 8000 while the new one is built view by view, and it is removed in one last step once every view matches.

The golden dataset comparison on Test Cases never worked in the old UI (its route never existed, and rows with no match showed a random number). This spec now defines it properly: each project uploads its own reference file (PDF or CSV), and FastAPI scores every test case against it.

## Requirements

**User stories**:
- As a tester, I want one app with one login for requirements, test cases, runs, and the Playwright workspace, so I never switch between two sites.
- As a developer, I want typed components and real routes in place of one 5,890 line script, so a change to one view cannot break another.
- As the person running the server, I want only signed in users with the right permission to run scripts, so moving the workspace into the main app opens no hole.

**Acceptance criteria**:

*Servers and folders*
- **AC-1**: The Next.js app lives in `frontend/` and serves every page on port 3000. `uvicorn` on port 8000 and `pnpm --dir frontend dev` start separately, in two terminals.
- **AC-2**: `backend/playwrightt` is gone from the source. Every run path works from `frontend/`: single run with self healing, backend batch, workspace run, live verified script generation, script validation, object harvest, accessibility scan, and visual check. No source file names `playwrightt`, except docs that record history.
- **AC-3**: Approved visual baselines still work after the move. A page with an approved baseline is compared with it, and asks for no new approval. Evidence of older runs (screenshots, videos, traces) is not moved. Those runs still open, and show "Evidence is not available for this run" where a file is missing.
- **AC-4**: Until cutover, the old UI on port 8000 keeps working, including its links into the workspace. No request to port 8000 can read a file of the new app (its source, `.env.local`, or its artifacts) through the static mount.

*Login and permissions*
- **AC-5**: Login uses only the `agentic_access` and `agentic_refresh` cookies. The new app stores no token in `localStorage` or `sessionStorage`, and keeps none in page memory. A page opened without a login goes to `/login`, then back to the address first asked for.
- **AC-6**: When the access token runs out, the app refreshes it once and repeats the request, and the user notices nothing. Requests that fail together share one refresh. When the refresh fails, a sign in dialog opens over the page and unsaved input stays. Signing in as the same user continues. Signing in as another user reloads the app with empty caches.
- **AC-7**: Every Next.js execution route checks the caller with FastAPI. Starting, pausing, resuming, or stopping a run needs `Executions.create` and access to the project. Reading status, streams, or evidence needs `Executions.view` and access to the project. Without login the answer is 401, without permission 403, and when FastAPI cannot be reached 503. A check that cannot be made never allows the request.
- **AC-8**: The app answers only on `localhost` and `127.0.0.1`, and refuses writes from other origins. Files under `public/artifacts/` cannot be fetched by their static address. The saved browser session of a tested app is stored outside `public/`.
- **AC-9**: Run reports open inside the app with scripts off. A script placed in a report does not run, its screenshots and video still load, and Rerun is a button on the run page.
- **AC-10**: Menu items and buttons a role cannot use are hidden, by the rules in *Permission map*. A 403 from FastAPI shows its reason in a toast and leaves the page as it is.

*Views*
- **AC-11**: Every view in *Route map* exists as a React page and does everything its old view does. Each row of the parity list in [verify.md](verify.md) is checked in both apps before cutover.
- **AC-12**: The project is part of the address. Reloading, sharing a link, and opening two projects in two tabs all work. An unknown project shows "Project not found". A project the user cannot access shows "No access" with the server's reason.
- **AC-13**: Scenario approval and test case approval are review queues across all requirements of the project. They list only items still waiting for a decision, with a requirement filter, and approve or reject for one item or many. A decided item leaves the queue. If some items of a bulk action fail, the rest are still saved, and the failed ones stay selected with their reason.
- **AC-14**: One Executions list shows backend runs and workspace runs, marked by kind, each run once. A backend run or batch opens the observer page. A workspace run opens the workspace run page.
- **AC-15**: The workspace always belongs to a project. With no test case chosen it shows an empty editor and a test case picker. No demo script, and no guessed project or test case.
- **AC-16**: Leaving a page never stops a run, a generation job, or a scan. Coming back shows its current state.
- **AC-17**: The chat assistant is on every signed in page, keeps its state while the user moves between pages, streams replies, and sends the same view context as today (spec 0005).

*Long requests, failures, and looks*
- **AC-18**: Requests that take up to 20 minutes, uploads up to the FastAPI limit, and event streams all work through port 3000. Stream events arrive one by one, not in a lump at the end.
- **AC-19**: When FastAPI is down, pages keep what they show, and a banner names the problem and the start command. It clears by itself within 10 seconds of FastAPI coming back, and the open page refreshes its data.
- **AC-20**: Colors, type, spacing, and component style come from the sample images in `design/`, held as shared tokens (named style values) and used on every page. Light, dark, and midnight themes all work, and the choice is remembered.
- **AC-21**: Every page works from 1024 px wide with no sideways page scroll (wide tables scroll inside themselves), by keyboard alone, and with text contrast that meets WCAG 2.2 AA in every theme.

*Cutover*
- **AC-22**: After cutover FastAPI serves no UI. `http://localhost:8000/` redirects to the app, old hash links such as `/#/executions` land on the matching new page, and every other path outside `/api`, `/docs`, `/redoc`, and `/openapi.json` returns 404. The old frontend files are deleted.
- **AC-23**: `pnpm --dir frontend build` fails on any TypeScript error. The pytest, Vitest, and Playwright browser suites pass.

*Golden dataset and scenario data (added 2026-12-05)*

> **Replaced 2026-12-09 by [spec 0023](../0023-golden-dataset-per-project/index.md).** When `origin/main` was merged, spec 0023's per project golden cases (import, promote, hand edits, LLM scoring) replaced the single golden file below. The six `projects.golden_dataset_*` fields and the `PUT`/`DELETE /golden-dataset` routes are gone (migration `b9f4e1c7d352` drops the columns), and the Next.js Test Cases panel uses `/golden-cases`. AC-24 to AC-27 and the golden parts of this spec are kept as history only.

- **AC-24**: Each project has at most one golden dataset file (its reference test cases), a PDF or a CSV of at most 10 MB. A user with `Projects.edit` and access to the project uploads, replaces, or removes it from the Test Cases page. Other users do not see those controls. No project ever reads a file that is not its own, and there is no default file.
- **AC-25**: An upload that is too big gets 413, a file that is not a real PDF or UTF-8 CSV gets 415, and a file that yields zero test cases gets 422 with the expected layout in the message. In all three cases nothing is saved and the earlier golden file stays in use.
- **AC-26**: When the project has a golden file, the Test Cases table shows a **Golden match** column: the overall score as a badge (green from 80%, amber from 60%, red below), or **No match**. Hover or keyboard focus shows the matched golden ref ID and title, and the title, steps, and expected result scores. Without a golden file the column is not shown. If the project's golden file is missing or unreadable, the page says so above the table and hides the column. A score is never made up: a row with no match shows **No match**, in both apps.
- **AC-27**: Scores follow the edits. After a test case is edited, or the golden file is replaced or removed, the next load of the page shows the new result.
- **AC-28**: Every scenario answer from FastAPI includes `path_type` (`happy_path`, `negative`, `edge_case`, or the type of a test data row, such as `positive` or `boundary`). The Scenarios pages read it to tell positive cases from negative ones, the same way FastAPI does (`PlaywrightAgent._case_outcome`): positive when it matches `/happy|positive/i`, negative for anything else, including an empty or unknown value.

## Decision

**Chosen option**: Option 2: Full React rewrite beside the old UI, in one Next.js app that also holds the workspace.

The workspace moves first and becomes the base of the new app. Views are then rebuilt one by one, and the old UI is removed once the parity list is complete.

| Concern | Choice |
|---|---|
| App | One Next.js 16 App Router app in `frontend/`, React 19, TypeScript |
| API access | The browser calls `/api/v1/*` on port 3000, and a Next.js rewrite (a forwarding rule) sends it to FastAPI |
| Server data | TanStack Query |
| Styling | Tailwind 4 and shadcn, tokens from the sample images |
| Forms | React Hook Form with Zod |
| API types | Written by hand, one typed module per area |
| Charts | Recharts through shadcn charts |
| Markdown in chat | `react-markdown` with `remark-gfm`, raw HTML off |
| Code editor | `@monaco-editor/react`, already installed |
| Toasts, themes | `sonner` and `next-themes` |
| Tests | Vitest for logic, Playwright for the browser, pytest for FastAPI |

**Implementation skills**: `shadcn` (`shadcn-ui/ui`, `.claude/skills/shadcn/`) · `tanstack-query-best-practices` (`deckardger/tanstack-agent-skills`, `.claude/skills/tanstack-query-best-practices/`) · `react-hook-form` (`pproenca/dot-skills`, `.claude/skills/react-hook-form/`) · `zod` (`pproenca/dot-skills`, `.claude/skills/zod/`) · `vitest` (`antfu/skills`, `.claude/skills/vitest/`)

## Rationale

Reasoning and options: see [rationale.md](rationale.md).

## Feature design

### Folder layout

```
frontend/
  app/
    login/
    (app)/                    signed in pages, share the shell (sidebar, top bar, chat)
    api/                      execute, status, stream, artifacts, backend-status
    execution/[id]/           redirect for links in old reports, outside the shell
  components/ui/              shadcn parts
  components/<area>/          parts of one area, e.g. test-cases/
  lib/api/                    client.ts (fetch, refresh, errors), stream.ts, one module per area
  lib/playwright/             the execution engine, queue, harvest, scans
  lib/server/                 run-guard.ts, backend.ts (server only)
  lib/routes.ts               every address, the old hash map, the chat view map
  lib/permissions.ts          the permission map
  e2e/                        browser tests
  playwright.e2e.config.ts
  artifacts/                  runner folders, visual/, sessions/ (ignored by git)
  public/artifacts/           evidence per execution (ignored by git)
  proxy.ts
frontend-legacy/              the old HTML, CSS, and JS, until cutover
```

- The old files move to `frontend-legacy/` **in the same commit** that puts the Next.js app in `frontend/`, and the FastAPI static mount moves with them. Otherwise `StaticFiles(directory="frontend")` would serve `frontend/.env.local`, with the workspace secret in it, on port 8000 (AC-4).
- Python gets its paths from one new module, `backend/services/workspace_paths.py`: `FRONTEND_ROOT`, `ENGINE_ROOT` (`frontend/lib/playwright`), `ARTIFACTS_ROOT`, `PUBLIC_ARTIFACTS_ROOT`, `SESSIONS_ROOT`. They resolve from the file location, never the current folder. Every place listed under *Files that name the old folder* in [rationale.md](rationale.md) uses it.
- `visual.storage_dir` becomes `frontend/artifacts/visual`.
- The engine reads `app_states.json` from `../backend/config/` and `object-harvest.js` from `lib/playwright/`.
- Script validation writes its temporary `.spec.ts` files in `frontend/artifacts/.validation/`. `tsconfig.json` excludes `artifacts`, so a build never compiles them.
- The browser test config is `playwright.e2e.config.ts`, not `playwright.config.ts`, so a generated run can never pick it up. Vitest includes `**/*.test.ts(x)` only and ignores `artifacts/`.

### Data model

One database change, for the golden dataset (AC-24). Everything else that moves is files on disk (the next table).

> **Replaced 2026-12-09 by [spec 0023](../0023-golden-dataset-per-project/index.md).** When `origin/main` was merged, spec 0023's per project golden cases (import, promote, hand edits, LLM scoring) replaced the single golden file below. The six `projects.golden_dataset_*` fields and the `PUT`/`DELETE /golden-dataset` routes are gone (migration `b9f4e1c7d352` drops the columns), and the Next.js Test Cases panel uses `/golden-cases`. AC-24 to AC-27 and the golden parts of this spec are kept as history only.

**Golden dataset fields on `Project`** (all nullable, all `null` when the project has no golden file):

| Field | Type | Meaning |
|---|---|---|
| `golden_dataset_filename` | string, max 255 | The name the user uploaded, for display only |
| `golden_dataset_format` | `pdf` or `csv` | Which parser reads it, and the file extension on disk |
| `golden_dataset_size` | integer, bytes | For display |
| `golden_dataset_case_count` | integer, at least 1 | Golden test cases found when it was uploaded |
| `golden_dataset_uploaded_at` | UTC datetime | Also the cache key (see *Golden dataset*) |
| `golden_dataset_uploaded_by` | user UUID | Who uploaded it |

- The file itself lives at `<rag.storage_root>/<project id>/golden_dataset/golden.<format>` (by default `data/projects/...`, which git already ignores, and no static mount serves). The path is built from the project ID and format, never stored, and never taken from the request.
- JSON store: the new fields are optional on the `Project` model, so old records load as "no golden file". PostgreSQL: one Alembic migration adds six nullable columns to `projects`, plus the mapping in `db_models.py` and `postgres_project_repository.py`. No backfill.
- Soft deleting a project keeps the file. Removing the golden file deletes it from disk and clears all six fields.

**Files on disk that move:**

| Data | From | To |
|---|---|---|
| Visual baselines and reports | `backend/playwrightt/artifacts/visual/` | `frontend/artifacts/visual/` (copied, then compared by file count and size) |
| Runner folders per test case | `backend/playwrightt/artifacts/<test case id>/` | Not moved, new runs write to `frontend/artifacts/` |
| Evidence per execution | `backend/playwrightt/public/artifacts/<execution id>/` | Not moved, new runs write to `frontend/public/artifacts/` |
| Browser session of the tested app | `public/artifacts/<project id>/storage_state.json` | `frontend/artifacts/sessions/<project id>.json` (new, not copied) |

The backend batch queue keeps its own session file in `backend/playwright/artifacts/<batch id>/`. That is a different folder, it is not public, and this spec does not move it.

The build deletes no evidence from the old folder. You can remove it by hand when nobody needs it.

**Browser storage** (hints only, never a source of truth): last project ID, theme, collapsed sidebar, open chat panel and thread, token utilization filters, selected release and cycle per project.

### Route map

| New address | Old view | Notes |
|---|---|---|
| `/login` | login overlay | `?next=` accepts only a path inside this app |
| `/` | start | Redirects, see *Start page rules* |
| `/dashboard` | `dashboard`, no project | All projects, Superadmin and Admin only |
| `/projects` | `project`, `project-start` | Search, select, create, with the target URL rules of spec 0002 |
| `/projects/[projectId]/dashboard` | `dashboard` | Project, release, and cycle scope, releases and cycles, requirement documents, accessibility and visual panels |
| `/projects/[projectId]/requirements` | `requirements` | Create, upload, Jira import, backlog |
| `/projects/[projectId]/scenarios` | `scenarios` | `?requirement=` holds the selected requirement |
| `/projects/[projectId]/scenarios/review` | `scenario-approval` | Review queue (AC-13) |
| `/projects/[projectId]/test-cases` | `testcases` | `?requirement=`, scripts, batches, healing badges |
| `/projects/[projectId]/test-cases/review` | `testcase-approval` | Review queue (AC-13) |
| `/projects/[projectId]/test-data` | `testdatagent` | |
| `/projects/[projectId]/object-repository` | `object-repository` | `?page=` holds the selected page |
| `/projects/[projectId]/documents` | `documents` | Knowledge base (spec 0006) |
| `/projects/[projectId]/jira-traceability` | `jira-traceability` | |
| `/projects/[projectId]/workspace` | `playwright` and the workspace home | `?test_case_id=` or `?test_case_ids=`, `?test_cycle_id=` |
| `/projects/[projectId]/workspace/runs/[executionId]` | workspace `/execution/[id]` | Live view, timeline, evidence |
| `/projects/[projectId]/executions` | `executions` | The combined list (AC-14), healing runs, triage |
| `/projects/[projectId]/executions/[executionId]` | `#/execution/<id>` | Backend run, live or finished |
| `/projects/[projectId]/batches/[batchId]` | `#/execution/BATCH-<id>` | `batchId` without the `BATCH-` prefix |
| `/projects/[projectId]/bugs` | `bugs` | `?report=` opens one report |
| `/projects/[projectId]/reports` | `reports` | Filters, PDF, HTML, JUnit |
| `/projects/[projectId]/executions/[executionId]/report`, `/projects/[projectId]/batches/[batchId]/report` | report tabs | Report in a sandboxed frame (AC-9) |
| `/projects/[projectId]/langsmith` | `langsmith` | |
| `/token-utilization` | `token-utilization` | `?project=` narrows it to one project |
| `/settings/[tab]` | `settings` | `general`, `external-tools`, `project`, `rbac`, `users`, `audit`, `admin`. The project tab takes `?project=`, and deletes the project with `Projects.delete` |
| `/execution/[id]` | links in old reports | Finds the project, then redirects to the run page of its kind |

**Start page rules** for `/`, in order:
1. `?project_id=` present (links from the old UI): redirect to that project's workspace and keep the other parameters.
2. An old hash such as `#/executions` (read in the browser, the server never sees it): go to the matching row above, using the last project. With no last project, go to `/projects`. `#/execution/<id>` goes to `/execution/<id>`.
3. Superadmin and Admin: `/dashboard`. Everyone else: the last project's dashboard if it still opens, else `/projects`.

### Permission map

From the `permissions` list of `GET /api/v1/auth/me`. Superadmin passes every check.

| Item | Permission |
|---|---|
| Projects | any signed in user |
| Dashboard, Requirements, Scenarios, Test cases, Object repository, Reports, Settings | `<Module>.view` |
| Scenario review, Test case review | `Scenarios.edit`, `TestCases.edit` |
| Golden match column | `TestCases.view` |
| Upload, replace, remove golden file | `Projects.edit` |
| Test data | `TestCases.view`, and `TestCases.create` to run |
| Jira traceability | `TestCases.view` |
| Documents | `Knowledge.view` |
| Workspace | `Playwright.view`, and `Executions.create` to run |
| Executions, Bugs | `Executions.view` |
| Token utilization | `TokenUsage.view` |
| LangSmith | Superadmin only, as today |
| Action buttons | The permission of the FastAPI route they call (spec 0009 route map) |
| Generate test data on one test case row | `Playwright.create` (its route, not `TestCases.edit`) |
| Run Selected on Backend | `Executions.create`. Also `Playwright.create` when a selected test case has no script |
| Run Selected Batch | As Run Selected on Backend, plus `Playwright.view` (it opens the workspace) |

**Buttons that call more than one route** (added 2026-12-05). The button is shown when the role holds the permission of the route that does its main job (for the two run buttons, `Executions.create`). A page it opens counts as a route, so without that page's permission the button is hidden. When a step before the main job needs a permission the role lacks, and the current selection needs that step, the button is disabled and its text names what is missing, for example "3 selected test cases have no script, and writing scripts needs `Playwright.create`". A button never starts work that FastAPI then stops partway with a 403. The check reads the same `permissions` list as every other button, so FastAPI still decides.

One intended change: the old menu checked modules named `Execution` and `Project`, which are not in the seed data, so only a Superadmin saw those two items. The new map uses the real names.

### API surface

New in FastAPI:

| Endpoint | Method | Key inputs | Key outputs | Auth | Key errors |
|---|---|---|---|---|---|
| `/api/v1/auth/authorize` | GET | `module`, `action`, and exactly one of `project_id` or `execution_id` | `{project_id}` | login cookie or Bearer | 401, 403, 404, 422 |
| `/` (after cutover) | GET | none | 307 to `playwright.workspace_url` | none | none |
| `/api/v1/projects/{id}/golden-dataset` | PUT | multipart `file` (`.pdf` or `.csv`) | the golden dataset summary (below) | login, `Projects.edit`, project access | 401, 403, 404, 413, 415, 422 |
| `/api/v1/projects/{id}/golden-dataset` | DELETE | none | 204, also when there is no golden file, so a repeat is safe | login, `Projects.edit`, project access | 401, 403, 404 (unknown project) |
| `/api/v1/projects/{id}/testcases/golden-dataset-comparison` | GET | optional `requirement_id` | map of test case ID to result (below), `{}` without a golden file | login, `TestCases.view`, project access | 401, 403, 404, 409 (golden file missing or unreadable) |

Changed in FastAPI:

| Endpoint | Change |
|---|---|
| Every route that answers a `ScenarioResponse`: `POST .../generate-scenarios`, `POST .../generate-backlog`, `GET /projects/{id}/scenarios`, `PUT /projects/{id}/scenarios/{id}`, `POST /projects/{id}/scenarios/duplicate/{id}` | Adds `path_type: string` (AC-28). Already in `backend/schemas/scenario_dto.py`, `resolve_scenario_response`, and `docs/api.md` |
| `GET /api/v1/projects/{id}` and the project list | `ProjectResponse` adds `golden_dataset`, the golden dataset summary, or `null` |

**Golden dataset summary** (the `PUT` answer and `ProjectResponse.golden_dataset`): `{filename, format, size, case_count, uploaded_at, uploaded_by}`. `uploaded_by` is a user ID for the audit trail. The page shows only the filename, case count, and upload date.

### Golden dataset

> **Replaced 2026-12-09 by [spec 0023](../0023-golden-dataset-per-project/index.md).** When `origin/main` was merged, spec 0023's per project golden cases (import, promote, hand edits, LLM scoring) replaced the single golden file below. The six `projects.golden_dataset_*` fields and the `PUT`/`DELETE /golden-dataset` routes are gone (migration `b9f4e1c7d352` drops the columns), and the Next.js Test Cases panel uses `/golden-cases`. AC-24 to AC-27 and the golden parts of this spec are kept as history only.

- **Comparison route path**: the old UI already calls `/testcases/golden-dataset-comparison` and expects a map keyed by test case ID, so the route takes that exact path and shape, and the old column starts working too. Register it next to the script heal routes (around `main.py` line 1881), well before `GET /testcases/{test_case_id}` (around line 3035). A test asserts that a GET of the comparison path returns the comparison map, never a test case lookup error. Unlike `GET /testcases`, it checks login (it is not one of the 33 open read routes).
- **Which test cases**: the same set `GET /projects/{id}/testcases` returns (`project_service.get_test_cases_for_project`), whatever their status. With `requirement_id`, keep those whose scenario's `requirement_id` matches. Each is passed to the matcher as `{test_case_ref_id, title, steps, expected_result}`, and the map key is `str(test_case.id)`.
- **Result per test case**: `{match_found, similarity_percentage, title_similarity, steps_similarity, expected_result_similarity, golden_test_case: {ref_id, title}}` when matched, `{match_found: false, similarity_percentage: 0}` when not. Percentages have one decimal.
- **Matching** keeps today's `GoldenDatasetService.compare_test_case` scoring: an exact ref ID match first, else the golden case with the best title (30%) and steps (70%) similarity above 0.4. The score is title 20%, steps 60%, expected result 20%, by `difflib.SequenceMatcher`. Three rules are pinned down: ref IDs are trimmed and uppercased on both sides before the exact match. When two golden cases share a ref ID, the first in the file wins. The fuzzy match also runs for a test case with no ref ID (today's `if ref_id` guard goes).
- **Golden file missing or unreadable**: when the project fields say there is a golden file but the file is gone or no longer parses, the route logs it and answers 409 `Golden file could not be read, upload it again`. The page shows that message above the table and hides the column. It never shows "No match" on every row for this case.
- **Service shape**: `GoldenDatasetService` stops being a singleton with a default file. It gets `parse(path, format)`, `compare(test_case, golden_cases)`, and a per project cache `{project_id: (uploaded_at, cases)}` behind a lock. A cached entry whose `uploaded_at` differs from the project's is parsed again. Upload and remove drop the entry. Test cases are read fresh on every call, so edits show at once (AC-27).
- **PDF**: today's parser, unchanged (`TC-<number>` blocks; title from "To verify", "To check", or "Test"; numbered steps, at most 10; expected result from keywords).
- **CSV**: UTF-8, a byte order mark is allowed, and `\r\n` or `\n` line ends. Comma separated only. A header row is required with `ref_id`, `title`, `steps`, `expected_result` (any case, any order, extra columns ignored). A missing or repeated required header is a 422 that names the four columns. In `steps`, a cell with line breaks is split on them, else on ` | `. A leading `1.` or `1)` is stripped from each step. A row with neither title nor steps is skipped. An empty `ref_id` becomes `ROW-<n>`, where `n` counts data rows from 1.
- **Upload checks**, in order: read the body in chunks and stop at 10 MB plus one byte (413). The extension, in any case, must be `.pdf` or `.csv`; a missing extension, or content that does not fit it (a PDF starts with `%PDF`, a CSV decodes as UTF-8), is 415. A PDF that PyPDF2 cannot open, or that is encrypted, is 422 `Could not read this PDF`. More than 200 PDF pages or 5,000 CSV rows is 422. Zero test cases found is 422 with the expected layout. The route is a plain `def`, so FastAPI runs the parse in its thread pool.
- **Upload and remove order**: one lock per project around `PUT` and `DELETE`, so two changes to the same project run one after the other. Write to a temp file with a unique name (`golden.<uuid>.new`) and parse it. Then copy the current file, if any, to `golden.bak`, move the new file into place with `os.replace`, and save the six project fields through the repository. If that save fails, move `golden.bak` back, delete the new file, and answer 500. On success, delete `golden.bak` and any golden file of the other format, drop the cache entry, and write an audit row (`GOLDEN_DATASET_UPLOAD` or `GOLDEN_DATASET_DELETE`, entity `PROJECT`, with filename and case count). Remove clears the fields first, then deletes the file.
- **Who sees what**: anyone with `TestCases.view` sees the golden ref IDs and titles in the popover, and the file name in the project answer. That is accepted: the golden file describes the same product the test cases do.
- **Refresh on the page**: after `PUT` or `DELETE`, the page refreshes the project query and the comparison query of that project.
- **The hotel sample**: `Sample-TestCases_HotelApplication.pdf` in the repo root is deleted, together with the service's default path. You upload it once as the hotel project's golden file before that commit (see *Follow-up*).
- **Old UI**: the only change there is in `components.js`. A row with no match shows "No match" in muted text, the random 85 to 99% goes (AC-26), and the column is hidden when the comparison map is empty (no golden file).

`/auth/authorize` calls the existing `authorize_project`, so the rules live in one place. For `execution_id` it finds the project with a new repository method, `get_execution_project_id(execution_id)`, on the JSON and PostgreSQL stores. It changes nothing and writes no audit row. A refusal is logged as in spec 0009.

Next.js routes (all pass `proxy.ts` first):

| Endpoint | Method | Key inputs | Auth | Key errors |
|---|---|---|---|---|
| `/api/v1/*` | any | forwarded to `BACKEND_URL` | FastAPI decides | as FastAPI |
| `/api/execute` | POST | as today, `projectId` now required | `Executions.create` | 400, 401, 403, 404, 503 |
| `/api/status` | GET | exactly one of `id` or `projectId` | `Executions.view`, or the workspace secret header | 400, 401, 403, 404, 503 |
| `/api/status` | PUT | `id`, `action` (`pause`, `resume`, `stop`) | `Executions.create` | 400, 401, 403, 404, 503 |
| `/api/stream` | GET | `id` | `Executions.view` | 400, 401, 403, 404, 503 |
| `/api/artifacts`, `/api/artifacts/[executionId]/**` | GET | execution ID, file name | `Executions.view` | 401, 403, 404, 503 |
| `/api/backend-status` | GET | none | none | always 200 with `{reachable}` |

- **Project of an execution**, in order: the in memory queue, then `metadata.json` in its evidence folder, then FastAPI by `execution_id`. None found: 404. The project sent by the browser is never trusted for an execution that already exists.
- `GET /api/status?projectId=` returns only that project's runs. The queue and current run fields hold only IDs of that project, plus a `busy` flag when another project's run is active. It also returns `workspaceIds` (see *Value sourcing*).
- `lib/server/run-guard.ts` is the only place that checks callers. It forwards the `Cookie` header to `/auth/authorize` with a 5 second timeout. An allowed **view** answer may be reused for 10 seconds for the same cookie, project, and action, because one gallery makes dozens of requests. An answer for `Executions.create` is never reused.
- The secret header is accepted on `GET /api/status` only, for `report_service.py`, which keeps calling `127.0.0.1`. It is compared in constant time, and an empty secret matches nothing.
- The two routes `/api/playwright/script` and `/api/playwright/freeze`, which add the secret today, are removed. The browser calls the FastAPI routes with the user's cookie, so `TestCases.edit` applies. This replaces the last part of spec 0009, AC-9. The engine itself keeps the workspace secret for its own calls (credentials, scan settings, webhook).
- Every engine call uses `backendUrl()`. The hardcoded `127.0.0.1:8000` addresses go.

### Proxy settings

`next.config.mjs`, with the Next.js 16.2 defaults they replace:

| Setting | Value | Why |
|---|---|---|
| `rewrites` | `/api/v1/:path*` to `${BACKEND_URL}/api/v1/:path*` | One origin for the cookies |
| `experimental.proxyTimeout` | 1,800,000 ms | Default 30 seconds. Test case generation may take 20 minutes |
| `experimental.proxyClientMaxBodySize` | `100mb` | Default 10 MB, and a longer body is cut off without an error. FastAPI still enforces its own limit (20 MB for knowledge uploads by default) |
| `compress` | `false` | Compression can hold back stream events, and gains nothing on localhost |
| `typescript.ignoreBuildErrors` | removed | AC-23 |

`proxy.ts` keeps today's host and origin checks with no matcher, and adds:
1. Any path starting with `/artifacts/` returns 404.
2. A page request on `127.0.0.1` redirects to the same address on `localhost`, because cookies belong to one host name. `/api` requests are not redirected.
3. A page request without the `agentic_access` cookie redirects to `/login?next=<path>`. This is only a shortcut. The real check is always FastAPI.

**Testing note**: the rewrite sends FastAPI its own host name. Browsers also send `Sec-Fetch-Site`, so their writes pass the origin check. A script that sends `Origin` without that header gets a 403. Test cookie writes from a real browser page, or send no `Origin`.

### Client behavior

- **Requests**: `lib/api/client.ts` makes every request of the app, to `/api/v1` and to the Next.js routes (`/api/execute`, `/api/status`, and the rest), with typed functions per area. So the shared refresh covers both. Errors carry `status`, `message`, and `detail`, as the old client does.
- **Login**: the client ignores the tokens that `/auth/login` still returns in its body for Bearer clients.
- **Refresh**: one shared refresh at a time, then each failed request is repeated once. Only a 401 triggers it.
- **Keeping media working**: an `<img>`, `<video>`, report frame, or `EventSource` cannot refresh a login by itself, and the token lasts 15 minutes. So the app also refreshes every 10 minutes while the tab is visible, and when it becomes visible again. If one still fails, the app calls `/auth/me` through the client (which refreshes), then retries it once.
- **Several tabs**: logout is announced on a `BroadcastChannel`, and the other tabs show the sign in dialog.
- **Server data**: query keys start with the area and the project ID. A change refreshes the keys it affects. Polling stops when the job ends, or when the tab is hidden or the page is left. Keep today's intervals.
- **Streams**: every stream closes when its page is left. Browsers allow six HTTP/1.1 connections per origin, and all streams now share port 3000, so a page holds at most one run stream, plus the chat reply stream.
- **Dropped streams**: `lib/api/stream.ts` turns off the automatic reconnect of `EventSource`. On an error it shows "Reconnecting", calls `/auth/me` through the client (which refreshes the login), and opens the stream again, up to 3 times with 1, 3, and 10 seconds between. If the login cannot be refreshed, the sign in dialog opens. If the tries run out, it shows "Live updates stopped" with a Retry button and loads the saved state. After a normal end of a run it does not reconnect.
- **Heartbeat**: `/api/stream` sends a comment line every 15 seconds, so a quiet run can be told from a dead connection. Permission is checked when a stream opens, not again while it is open.
- **Dialogs**: shadcn dialogs and toasts replace every `alert`, `confirm`, and `prompt`.
- **Text from tested sites, the LLM, or users** is rendered as React text. `dangerouslySetInnerHTML` is not used.
- **Reports**: an `<iframe sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-downloads">` without `allow-scripts`. `allow-same-origin` is needed so the screenshots get the login cookie, and it is safe only while scripts stay off. The HTML report routes in FastAPI and `/api/artifacts/[executionId]/report` also send `Content-Security-Policy: script-src 'none'; object-src 'none'; base-uri 'self'`, so opening the address directly is safe too.
- **Which report opens**: the FastAPI report (`/api/v1/projects/{id}/executions/{id}/html`, or `/batches/{id}/html`) for every run. If it answers 404, the engine's own file through `/api/artifacts/[executionId]/report`. If both answer 404, "No report for this run". The relative `/api/artifacts/...` image addresses in a report load from port 3000.
- **Rerun** is a button on the run page, and needs `Executions.create`. A backend run uses the same call as **Run with self healing** for its test case. A batch starts a new backend batch with the same test case IDs. A workspace run posts its saved script and metadata to `/api/execute`, as today. `report_service.py` stops writing the rerun button and its script.
- **Auto run**: after **Generate Test Data & Run Tests**, the app passes the start signal in memory. Until cutover the old UI still sends `auto_run=1` in the address. The workspace then loads the test cases and asks "Run these test cases?", and runs only after a click. After cutover the parameter is ignored. A link alone can never start a run.

### Design source

`design/Des_1.png` and `design/Des_2.png`, two dark theme screenshots of a sample dashboard, given by the engineer. Apply their colors and style to every page.

- **Take**: near black page, warm dark cards with a thin border and large rounded corners, periwinkle as the main color, teal, green, amber, and red as supporting colors, pill badges (filled for status, outlined for categories), a colored left edge on metric cards and table rows, a sidebar with small uppercase group labels and an active item in the main color, a clean sans serif with monospace for times, and line, bar, and ring charts in the same colors.
- **Do not take**: the name, logo, menu items, or data of the sample, or features this app does not have (global search, notifications, color picker).
- **Adjust**: the dim grey text may fall below the contrast AC-21 asks for. Measure it, and lighten it where needed.
- **Light theme**: no image shows it. Derive it from the same tokens and show it in task 4.
- **Midnight theme**: from `design/des_4.png`, a deep navy page with blue glass cards and a cyan main color. It is a third choice in the theme menu, a dark theme (every `dark:` style applies), and its tokens pass the same contrast test. Take its colors, a faint page glow, and a card sheen; not its name, data, or watermarks.

### Value sourcing

| Action | Value produced or displayed | Source |
|---|---|---|
| Every project page | Current project | `projectId` in the address, loaded from `GET /api/v1/projects/{id}` |
| Every project page | May the user open it | `/auth/authorize` with the project and the page's own permission from *Permission map*, because that read route has no login check yet. For LangSmith, the `role` from `/auth/me` |
| "No access" page | Reason | The `detail` of the 403: the missing permission, or no access to the project |
| Start page | Last project | `localStorage` hint, set when a project page loads, checked against FastAPI |
| Shell | Name, role, permissions | `GET /api/v1/auth/me` |
| Sign in dialog | Same user or another | `user.id` in the login answer, compared with the cached `/auth/me` ID |
| Run guard | Allowed or not | `GET /api/v1/auth/authorize` with the caller's cookie |
| Run guard | Project of an execution | Queue, then `metadata.json`, then `get_execution_project_id` |
| Scenario review queue | Waiting items | `GET /projects/{id}/scenarios` where `approved` and `rejected` are both false |
| Test case review queue | Waiting items | `GET /projects/{id}/testcases` where `evaluation_status` is `pending` or `needs_review`, and the parent scenario is approved |
| Review actions | Saved decision | Scenario: `{approved: true}` or `{approved: false, rejected: true}`. Test case: `evaluation_status` `approved` or `rejected`. Both through the existing `PUT` routes, one request per item |
| Executions list | Runs | `GET /projects/{id}/executions` merged with `GET /api/status?projectId=`, one row per execution ID. FastAPI wins for a finished run, the queue wins for an active one |
| Executions list | Kind of run | Workspace when its ID is in `workspaceIds`: the queue knows it, or its evidence folder has `metadata.json`, which only the workspace queue writes. Everything else is a backend run, including workspace runs from before the move, whose folder is gone |
| Workspace batch | `batchId` | Made once per batch in the browser, as in spec 0012 |
| Workspace | `test_cycle_id` | `?test_cycle_id=`, else none. No stale value from `localStorage` |
| Report links | Address of the app | `settings.playwright.workspace_url`, with the project ID and execution ID known when the report is built |
| Port 8000 redirect | Address of the app | `settings.playwright.workspace_url` |
| Backend banner | Reachable or not | `/api/backend-status`: any HTTP answer from FastAPI within 2 seconds counts as reachable. Asked after a failed request, then every 5 seconds while down |
| Missing evidence text | File missing | 404 from the evidence route |
| Chat | `view` and item in the context | *Chat view map* below |
| Chat links | Address to open | The server's `link_view` and `link_id`, through *Chat view map* |
| Design tokens | Colors, type, radius, spacing | Sample images in `design/`, confirmed by the engineer in task 4. The other theme is derived from them |
| Scenarios pages | Positive or negative case | `path_type` in each scenario answer, read by `isPositive` in `frontend/lib/scenarios.ts` |
| Test Cases page | Show the Golden match column, and the file name and case count beside the upload button | `golden_dataset` in `GET /api/v1/projects/{id}`, `null` hides the column |
| Test Cases page | Score and match details per row | `GET /testcases/golden-dataset-comparison`, keyed by test case ID. A test case missing from the map shows "No match" |
| Test Cases page | Show upload, replace, remove | `Projects.edit` in the `permissions` of `/auth/me` |
| Test Cases page | Run buttons shown, disabled, or hidden | `Executions.create`, `Playwright.create`, and `Playwright.view` in the `permissions` of `/auth/me`, and whether each selected test case has a script (an empty `playwright_script` in `GET /projects/{id}/testcases`, the same check `writeMissingScripts` in `frontend/lib/test-cases.ts` uses) |
| Golden upload | Which parser | `golden_dataset_format`, from the checked file type |
| Golden upload | Who and when | The signed in user's ID, and the server's UTC time |
| Comparison | Golden test cases | The project's file on disk, parsed and cached by `golden_dataset_uploaded_at` |
| Comparison | Generated test case text | `title`, `steps`, `expected_result`, `test_case_ref_id` of each test case of the project, filtered by `requirement_id` when given |

### Chat view map

The chat service knows a fixed list of view names (`VIEW_ITEM_TYPES` in `chat_service.py`) and drops all others, so the old names stay.

| Page | `view` sent | Item sent |
|---|---|---|
| Both dashboards | `dashboard` | none |
| Projects | `project` | none |
| Requirements | `requirements` | none |
| Scenarios, Scenario review | `scenarios`, `scenario-approval` | open scenario, else the selected requirement |
| Test cases, Test case review | `testcases`, `testcase-approval` | open test case, else the selected requirement |
| Test data | `testdatagent` | none |
| Workspace | `playwright` | chosen test case |
| Run page of either kind | `execution-workspace` | the execution |
| Batch page | `execution-workspace` | none |
| Executions | `executions` | the run whose triage is open |
| Object repository | `object-repository` | selected page |
| Reports and report pages, Jira traceability, LangSmith, Token utilization, Settings | `reports`, `jira-traceability`, `langsmith`, `token-utilization`, `settings` | none |
| Documents, Bugs | nothing, as these names are dropped today | none |

The server sends six `link_view` values back. `requirements`, `executions`, and `playwright` open that page. `scenarios` and `testcases` open that page with `?requirement=<link_id>` when the ID is a requirement of the project. `bugs` opens `?report=<link_id>`.

### Key invariants

- The browser talks only to port 3000. After cutover FastAPI's CORS middleware is removed.
- Next.js holds no signing key and reads no token. FastAPI makes every permission decision.
- `WORKSPACE_WEBHOOK_SECRET` is read only under `lib/server/` and `lib/playwright/`, never in a client component.
- The Python runner stays the only subprocess integration, and `object-harvest.js` stays one shared file.
- The execution queue stays one per process, with one active run. It is kept on `globalThis`, so a code reload in `next dev` does not create a second queue or lose the active run, and the restore from `active_executions.json` runs once per process.
- "Reset demo data" never deletes `artifacts/visual/` or `artifacts/sessions/`. Today it removes every folder there that is not a test case ID, which includes the approved baselines. It also keeps the evidence folder of every run listed in `active_executions.json`, because a run in progress has no FastAPI record yet.

### Security model

- **Who**: signed in users on this machine. `next dev` and `next start` keep `--hostname 127.0.0.1`.
- **Running scripts**: `/api/execute` runs the text it is given, with the rights of the server's user. Login, `Executions.create`, project access, the host check, and the origin check all apply. A user with that permission is trusted with the machine, as before.
- **During the overlap, one user per browser.** The old UI sends its own token from `sessionStorage`, and the new app uses the shared cookie. Signing in as someone else in one of them does not change the other, so an old tab can act as A while its workspace links run as B. `README.md` says to sign out of both before switching users. Cutover ends this.
- **Known gap, accepted for now**: 33 read routes in FastAPI still answer without login. They are no more open than today, because both servers listen on this machine only. A later spec closes them.

### Configuration required

- `frontend/.env.local`: `WORKSPACE_WEBHOOK_SECRET` (the same value as in the root `.env`) and `BACKEND_URL` (optional, default `http://127.0.0.1:8000`). You copy this file by hand from `backend/playwrightt/`.
- `playwright.workspace_url`: keep `http://localhost:3000`. It is now the address of the whole app.

### Critical test scenarios

- Happy path: sign in, create a project, add a requirement, generate scenarios, approve one in the queue, generate test cases and a script, run it in the workspace, open its report, verifies **AC-5**, **AC-11**, **AC-13**, **AC-14**
- Run paths: each path in AC-2 finishes once from the new folder, verifies **AC-2**
- Legacy exposure: `GET http://localhost:8000/.env.local`, `/package.json`, and `/artifacts/` return 404 during the overlap, verifies **AC-4**
- Permission: a Stakeholder posting to `/api/execute` gets 403 and nothing is queued. Without a cookie 401. With FastAPI stopped 503, verifies **AC-7**
- Foreign project: a Tester reads the stream or a screenshot of another project's execution and gets 403, verifies **AC-7**
- Expired login: with both tokens expired and a half filled form, the dialog opens, sign in works, the form still has its text, and Save works, verifies **AC-6**
- Shared refresh: five requests that fail together cause one `/auth/refresh` call, verifies **AC-6**
- Idle gallery: a page left for 20 minutes still loads its screenshots, verifies **AC-6**
- Hostile report: a test case titled `<script>` or `<img onerror>` runs nothing in its report, in the app or at the direct address, verifies **AC-9**
- Long request: a stub FastAPI route that answers after 60 seconds succeeds through port 3000. A 15 MB upload arrives whole. Stream events sent one second apart arrive one second apart, verifies **AC-18**
- Backend restart: stop FastAPI with a form open, see the banner, start it again, and the banner clears with the form intact, verifies **AC-19**
- Baselines: after the copy, an unchanged page passes its visual check with no new approval. After "Reset demo data" the baseline files still exist, verifies **AC-3**
- Golden upload: a CSV with three rows gives `case_count` 3 and the column appears. A Tester without `Projects.edit` sees no upload button and gets 403 from `PUT`. Another project's comparison shows `{}`, verifies **AC-24**, **AC-26**
- Bad golden files: an 11 MB file gets 413, a `.pdf` that is really text gets 415, a CSV with only a header gets 422, and after each the earlier file still scores rows, verifies **AC-25**
- No made up scores: a test case with no golden match shows "No match" in both apps, never a number, verifies **AC-26**
- Fresh scores: edit a test case's steps, or replace the golden file, then reload, and the score changes, verifies **AC-27**
- CSV steps: a cell with line breaks and a cell with ` | ` both split into the same steps, with `1.` stripped, verifies **AC-24**
- Scenario types: a `negative`, a `boundary`, and an empty `path_type` are all shown as negative, a `positive` one as positive, verifies **AC-28**
- Golden races and losses: two uploads to one project at once leave one complete file whose fields match it. A failed field save leaves the old file in use. Deleting the file by hand makes the page show "Golden file could not be read", not "No match" rows. `DELETE` twice answers 204 both times, verifies **AC-24**, **AC-25**, **AC-26**
- Golden matching rules: ` tc-001 ` matches `TC-001`, a duplicate golden ref ID picks the first, and a test case without a ref ID still gets a fuzzy match. The comparison path is never read as a test case ID, verifies **AC-26**
- Golden file checks: `GOLDEN.PDF` is accepted, a file without an extension and an encrypted PDF are refused, a CSV missing `steps` names the four columns, verifies **AC-25**

## Build plan

Ordered for the project's Tracer Bullet approach (carry one working flow through every layer first, then widen). The risky folder move comes first, then one thin thread from login to requirements, then the QA flow view by view. Each task leaves both apps working.

1. Move the folders in one commit: old UI to `frontend-legacy/` with its static mount, `backend/playwrightt` to `frontend/`, engine files to `lib/playwright/`. Add `workspace_paths.py` and use it everywhere. Update `visual.storage_dir`, `.gitignore` (including an exception so images in `docs/specs/nextjs-frontend/design/` are tracked), and the tests that name the old paths. Copy the visual baselines and compare them. Protect `visual/`, `sessions/`, and active runs in the demo reset. Run every path in AC-2, satisfies **AC-1**, **AC-2**, **AC-3**, **AC-4**
2. Guard the execution routes: `/auth/authorize` and `get_execution_project_id` on both stores, `run-guard.ts`, the new `proxy.ts` rules, the session file move, `projectId` required, and `report_service.py` sending the secret. Move the workspace pages to their project addresses with today's look, with a plain `/login` page, the `?project_id=` redirect, and the confirm dialog for `auto_run=1`, so links from the old UI still work, satisfies **AC-4**, **AC-7**, **AC-8**, **AC-15**
3. Set up the proxy and the build: rewrites, time limit, body limit, compression off, type errors on, queue on `globalThis`, `backendUrl()` everywhere, stream heartbeat and reconnect. Add Vitest and move the browser tests to `frontend/e2e` with their own config. Test long requests, uploads, and streams, satisfies **AC-18**, **AC-23**
4. [x] Design tokens: read the images in `design/`, propose tokens for both themes on one sample page (buttons, form, table, card, dialog, badges, chart), and **stop for the engineer's approval** before building any view, satisfies **AC-20**, **AC-21**
5. [x] The first full thread: API client with shared refresh, login page, sign in dialog, shell (sidebar, project picker, release and cycle pickers, theme, user menu), permission map, backend banner, start page rules, then Projects and Requirements end to end with the agent activity panel, satisfies **AC-5**, **AC-6**, **AC-10**, **AC-12**, **AC-16**, **AC-19**
6. [x] Scenarios, Test cases, and Test data, with generation jobs, scripts, healing badges, batches, and both review queues. Scenarios read `path_type` from the answer, satisfies **AC-11**, **AC-13**, **AC-16**, **AC-28**
6a. [x] Golden dataset, one thin thread through every layer: the six project fields (model, Alembic migration, PostgreSQL mapping, `ProjectResponse`), `GoldenDatasetService` per project with the CSV parser and the cache, the `PUT`, `DELETE`, and comparison routes with audit rows, the "No match" fix in the old `components.js`, then the upload control and the Golden match column with its popover on the new Test Cases page. Add the routes to `docs/api.md` and the spec 0009 route map. Delete the root hotel PDF and the default path only after you have uploaded it to the hotel project, satisfies **AC-24**, **AC-25**, **AC-26**, **AC-27**
6b. [x] Permission fixes on Test Cases: the row's **Generate test data** checks `Playwright.create`. The two run buttons follow *Buttons that call more than one route*: hidden without `Executions.create`, the workspace one also without `Playwright.view`, and disabled with the reason when the selection has test cases with no script and the role lacks `Playwright.create`. Add Vitest cases for the rule and one browser test with a custom role, satisfies **AC-10**
7. [x] Workspace restyled with the new tokens: editor, test case picker, batch run, live view, timeline, evidence, in memory auto run, satisfies **AC-11**, **AC-15**, **AC-16**
8. [x] Executions: the combined list, observer pages for runs and batches, healing runs, triage, bugs, reports in the sandboxed frame with the security header, Rerun on the run pages, and report links built from settings, satisfies **AC-9**, **AC-11**, **AC-14**
9. [x] Object repository, Documents, and Jira traceability, satisfies **AC-11**
10. [x] Both dashboards with Recharts, and the accessibility and visual regression panels and run sections, satisfies **AC-11**
11. [x] Token utilization, LangSmith, and all Settings tabs, satisfies **AC-11**
12. [x] Chat panel in the shell: streaming, threads, action cards, view context, links, satisfies **AC-17**
13. [x] Parity and access pass: go through the parity list in both apps, then check keyboard, contrast, and 1024 px on every page in both themes, satisfies **AC-11**, **AC-21**
14. [x] Cutover in one commit: delete `frontend-legacy/`, the static mount, its cache middleware, CORS, `backend/e2e`, `backend/playwright.config.ts`, and `backend/package.json`. Add the port 8000 redirect, ignore `auto_run`, replace the pytest that reads `index.html` with a browser test, and update `README.md`, `docs/api.md`, and `docs/architecture.md`, satisfies **AC-1**, **AC-22**, **AC-23**

## Migration plan

**Strategy**: strangler (build the new app beside the old one, move use over step by step, then retire the old one)

**Phases**:
1. Tasks 1 to 3: the workspace runs from `frontend/` with login. The old UI is still the main app.
2. Tasks 4 to 12: views move one by one. Both UIs use the same FastAPI and the same data, and the login cookie works for both on `localhost`.
3. Task 13: use the new app for daily work, while the old one is still there as a fallback.
4. Task 14: cutover.

**Rollback**: tasks 1, 2, and 14 are one commit each, so each can be reverted alone. The old `backend/playwrightt/artifacts` folder stays on disk, so reverting task 1 finds its files again. Baselines approved after task 1 would need copying back. The only database change is task 6a's six nullable project columns. Reverting its code leaves them unused, and `alembic downgrade` drops them if you want them gone.

**Risks**:
- **A missed path breaks one run type without an error.** The path list in rationale.md, one path module, and running every path in task 1 cover this.
- **New features land in the old UI during the rewrite.** Put new views only in the new app, and add any change to an old view to the parity list.
- **The overlap drags on.** Two UIs cost double work, so cutover is a task in this plan, not a follow up.
- **Open branches that touch `frontend/` or `backend/playwrightt/` will conflict.** Merge or close them before task 1.

## Consequences

**Positive**:
- One app, one login, one address, and links that name their project.
- Running a script needs a login and a permission for the first time.
- The new app never keeps a login token where page scripts can read it.
- The UI gets types, small components, and tests for its tricky logic.

**Negative / tradeoffs**:
- This is a large rewrite of about 19,000 lines, with little new for users until it is done.
- Two UIs exist for the whole build, and the old one still needs urgent fixes.
- The UI and script execution share one process. A crash in the engine takes the pages down with it until `next` restarts.
- Evidence of runs made before the move is no longer shown.
- Every API call takes one more hop, through Next.js. On one machine the delay is small.
- Login is now per browser, not per tab, so two users need two browser profiles.
- A new FastAPI response field needs a matching change in the TypeScript types by hand.
- The golden dataset adds a database migration and file storage to a spec that had none.
- Golden scores come from text similarity, not meaning. A reworded but correct step scores low, and PDF parsing still guesses titles and expected results (and writes placeholder text when it finds none, which is scored as if it were real). CSV is the reliable format.
- Steps are compared by position, so one extra step early in a test case lowers the steps score of every step after it.
- The parsed golden cases are cached in memory per process, keyed by `uploaded_at`. That is right for the single FastAPI process used here. With several workers, each one keeps its own copy, and the key relies on `uploaded_at` reading back the same from the JSON store and PostgreSQL.
- The comparison is computed on every page load. Fuzzy matching is about test cases times golden cases, which is fine for hundreds, and is the first thing to measure if the page gets slow.
- The golden file follows project settings permission (`Projects.edit`), so a Tester who can edit test cases cannot change the reference they are scored against. That is on purpose, but it is one more thing to ask an admin for.

**Neutral**:
- Both servers must run for the app to be useful.
- `backend/playwrightt/AGENTS.md` and `frontend/AGENTS.md` describe folders that no longer exist in that form after task 1.

## Follow-up

- [x] Add the sample images to `docs/specs/nextjs-frontend/design/` (done 2026-12-04. Git ignores PNG files until task 1 adds the exception, so they are only on this machine for now)
- [ ] Close the 33 FastAPI read routes that answer without login, in their own spec, after cutover (they include the execution streams and evidence files)
- [ ] The rule in `frontend/AGENTS.md` against introducing a second frontend framework contradicts this spec. The context files need rewriting after task 1
- [ ] The five installed skills are not in an `## Agent skills` section yet. They belong in `frontend/AGENTS.md`, because they apply only there. Record `shadcn MCP` as declined in the root file
- [ ] Spec 0009, AC-9 describes the two Next.js routes that add the secret. Note there that this spec removes them
- [ ] Merge the backend run page and the workspace run page into one, once both use the new components
- [ ] Check whether the root `package.json` and its lock files are still needed after cutover
- [ ] You upload `Sample-TestCases_HotelApplication.pdf` as the golden file of the hotel project once task 6a's routes work, before the commit that deletes it from the repo root
- [ ] `PyPDF2` stays in `requirements.txt`, because `project_service.py` uses it too. Its successor, `pypdf`, could replace both later
