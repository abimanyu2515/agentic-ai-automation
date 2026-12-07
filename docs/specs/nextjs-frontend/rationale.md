# Rationale: 0014. Move the frontend and the Playwright workspace into one Next.js app

## Context

> ⚠️ Premise note: a full rewrite of a working UI is a known way to lose months and features. The usual failure is one big switch at the end. This spec accepts the rewrite only because it runs beside the old UI, each task leaves both apps working, and cutover waits for a checked parity list. If the work has to stop halfway, tasks 1 to 3 are still worth having alone: they give the workspace a login and a better home.

The product has two web interfaces today. The main one is about 19,000 lines of plain HTML, CSS, and JavaScript served by FastAPI on port 8000. Its main script is 5,890 lines long, builds pages from HTML strings, and wires buttons through functions on `window`. The other is the Playwright workspace, a Next.js app on port 3000 inside `backend/playwrightt`, with its own look and no login. Users jump between them in new tabs, with IDs in the address.

The workspace is also where browser runs really happen. The Python runner starts Playwright inside that folder, reads shared scripts from it, and stores evidence there. So the folder is both a web app and a runtime dependency of the backend, and its path is written into many Python files.

Security adds pressure. `/api/execute` runs any script it receives. Today it is protected only by answering on localhost and refusing writes from other origins. The login cookies added on 2026-12-04 were built for this move: scripts cannot read them, and FastAPI refuses cookie writes that do not come from the same origin.

Doing nothing keeps two looks, a workspace without login, and a main script where every change risks another view. New features (healing, accessibility, visual checks) have each added to it.

## Options considered

### Option 1: Fix in place

Keep both apps. Split `app.js` into modules, add login to the workspace, and share some styles.

**Pros**:
- Least work, and no risk of losing features
- The security gap could close quickly

**Cons**:
- Still two interfaces, with no types or component model
- Does not meet the goal of one frontend on port 3000

### Option 2: Full React rewrite beside the old UI, in one app with the workspace (chosen)

Move the workspace to `frontend/` first and build the new UI around it. Rebuild each view in React while the old UI keeps working, then remove it.

**Pros**:
- Ends with one app, one login, and one set of components
- The riskiest change, the folder move, is proven first and alone
- It can stop after any task with both apps working

**Cons**:
- The most work, and two UIs to look after meanwhile
- The UI and the script engine share one process

### Option 3: Next.js shell around the old views

Next.js owns login, layout, and routes. The old JavaScript views mount inside React and are rewritten later.

**Pros**:
- Port 3000 becomes the real address much sooner
- Views can be rewritten in any order

**Cons**:
- The old views own the page, read hash routes, and depend on global functions and one shared app object. Making them live inside React is real work that is then thrown away
- "Later" often never comes, and the result is two styles for good

### Option 4: Two Next.js apps under `frontend/`

A UI app and a separate workspace app, sharing a package.

**Pros**:
- A crash in the engine does not take the UI down
- The app that can run scripts stays small

**Cons**:
- Two servers, two ports, and shared login plumbing, which goes against the request
- More setup than an app used on one machine needs

## Rationale

The goal is one frontend, so Options 1 and 4 miss it. Between 2 and 3, the shape of the old code decides. Most of its views are methods of one large object that edits the page directly, so they cannot be lifted out one at a time without the adapter work that Option 3 throws away. Option 2 puts that effort into the final code, and the side by side build removes the main danger of a rewrite.

**The folder move comes first** because it carries the risk that is hardest to see. A missed path breaks one run type, without an error on any page. Doing it alone, with today's UI still working, makes any failure easy to trace. It is also needed first, since the new app lives in that folder.

**The browser calls FastAPI through Next.js** because the cookie rules need one origin. Calling port 8000 directly would mean allowing credentials in CORS and loosening a check that was just added. Loading data in server components was the runner up, but most of these pages poll, stream, or refresh after a change, and a server render cannot easily pass a refreshed cookie back to the browser.

**FastAPI decides permissions, even for Next.js routes.** Checking the token inside Next.js would copy the signing key and the role rules to a second place, and roles per project live in the database. One small `authorize` route reuses the function the other project routes use. Its price is one local call per request, and a short reuse of view answers keeps that low.

**Reports run without scripts** because they contain text captured from tested sites and from users. On the same origin as the login cookie, one missed escape would let a page under test act as the signed in user. A frame with `allow-same-origin` but no scripts keeps screenshots loading with the cookie. A full sandbox was the runner up, but the browser would then treat the report as another site and hold back the cookie for its images.

**The two artifact folders stay**, as the engineer chose, with two protections. Static addresses under `/artifacts/` are closed, since nothing links to them and they would skip the login check. The saved browser session, which holds live logins of the tested app, moves out of `public/`.

**Start fresh on evidence, but keep baselines.** Old runs store full paths into the old folder, and moving their evidence would need path mapping for data of falling value. Baselines are different: a person approved each one, and they take about 4 MB.

**Smaller calls**:
- *Types by hand*, not generated. Many routes return plain dicts, so generated types would be `unknown` exactly where help is needed. Runner up: generation, once the backend declares response models.
- *`react-markdown`*, not `marked` with DOMPurify. It builds React elements and ignores raw HTML, so there is no cleaning step to get wrong.
- *Queue on `globalThis`*. In `next dev` a code change can load a module twice, and a second queue would break the rule of one active run.
- *`authorize` as a GET*. It changes nothing, so it needs no origin check and no entry in the write route audit.
- *The old view names stay in chat context*. Renaming them would change the chat service and saved threads for no gain.

## Golden dataset comparison (update 2026-12-05)

### Context

The parity list named "golden dataset comparison" on Test Cases, but it never worked. The old UI calls `GET /projects/{id}/testcases/golden-dataset-comparison`, a route that has never existed in FastAPI (not even in the first commit). The error is swallowed, and every row with no match showed a random number from 85 to 99% (`components.js`, line 527). `GoldenDatasetService` existed but nothing called it. It read one fixed file, `Sample-TestCases_HotelApplication.pdf` in the repo root, for every project, which is the kind of demo application fallback `AGENTS.md` rules out. So there was no behavior to copy, only an intent: compare generated test cases with a known good set.

### Options considered

**Drop it from the parity list.** Least work, and removes a fake number. Con: you need the comparison to judge generated test cases, so dropping it loses a real quality signal.

**Pick one of the project's Documents as the golden file.** Reuses the upload code. Con: the file would be indexed into RAGFlow and quoted by chat as if it were product knowledge, and a document delete would silently remove the golden file.

**Own upload per project, stored beside the knowledge files but outside the index (chosen).** One file per project, managed from the Test Cases page. Con: a small new storage path and six project fields, so one migration in a spec that had none.

For formats, PDF only keeps today's guessing parser, and CSV or XLSX only would force converting existing PDFs. PDF and CSV keeps old files working and gives an exact path. For matching, an LLM judge would rate rewording better, but costs tokens on every page load and gives different scores each time. Exact ref ID only would match almost nothing, since generated IDs look like `US01-TC01`. Storing scores on each test case would go stale when the golden file changes.

### Rationale

- *Own upload, not a Document*: the golden file is a measuring stick, not knowledge. Keeping it out of RAG keeps chat answers clean and its lifecycle separate.
- *Fields on `Project`, not a new entity*: there is one golden file per project, and the project record already carries per project settings (visual and accessibility). A new entity pays off only if versions or several files are ever needed.
- *`Projects.edit` for upload*: your choice. It makes the reference a project setting that testers cannot move to improve their own scores.
- *Keep today's matching and the old route path*: both already exist, are cheap and repeatable, and the old route path makes the old column work with no change but the "No match" fix, so the parity row can be checked in both apps.
- *On request with a cache keyed by upload time*: scores always match the current test cases, and the cache is invalidated by a value that changes on every upload, so it cannot go stale. Per process memory is enough, because FastAPI runs as one process here.
- *Reject a file with zero cases*: saving it would show "No match" on every row and look like bad generation, not a bad file.
- *CSV steps split on line breaks, else ` | `*: your choice, so both spreadsheet cells and hand typed lines work.
- *Delete the hotel PDF*: it stays available as the hotel project's own upload, but no code path can fall back to it.

### `path_type` in scenario answers

Not a decision, a recorded change. `Scenario.path_type` was always stored and used by the agents, but `ScenarioResponse` left it out, so neither UI could tell positive cases from negative ones without guessing from the name. It is now in the answer and in `docs/api.md`. It is a free string, not an enum, because test data rows reuse it for their own types (`positive`, `boundary`, `invalid`).

## Evidence

### Size of the old UI (2026-12-04)

| Part | Size |
|---|---|
| `js/app.js` | 5,890 lines |
| `css/styles.css` | 3,967 lines |
| `index.html` | 1,644 lines |
| Other JavaScript | 12 files, about 7,300 lines |
| API client | about 127 methods |
| Routed views | 18, plus 2 that nothing links to |
| Inline `style` attributes | about 690 |
| Workspace (`app`, `components`, `lib`) | about 6,700 lines, no TypeScript errors reported |

### Files that name the old folder

Found with `git grep playwrightt` on 2026-12-04. Run it again in task 1.

- **Config**: `backend/config/default_config.yaml`, `backend/config/settings.py` (`visual.storage_dir`), `.gitignore`, and a comment in the root example env file
- **Services**: `playwright_runner.py` (artifact root, harvest, accessibility and visual modules, working folder), `artifact_manager.py`, `object_repository_harvest.py`, `accessibility_scan_service.py`, `visual_scan_service.py`, `playwright_script_validation.py`, `report_service.py` (several places), `script_repair_service.py` (an error message)
- **Routes**: the demo reset in `backend/main.py`
- **Tests**: `backend/tests/test_preservation_properties.py`, and the browser tests `engine-expect`, `object-harvest-session`, `workspace-artifact-routes`, and `workspace-local-only`
- **Old UI**: an error message in `frontend/js/app.js`
- **Docs**: the root and nested `AGENTS.md` files and `README.md`
- **Relative paths inside the workspace that a name search does not find**: `lib/app-state-resolver.ts` (`../config/app_states.json`), and every `process.cwd()` path in `execution-engine.ts`, `execution-queue.ts`, and `artifact-path.ts`

### Addresses written into code

- `127.0.0.1:8000` or port 8000: `execution-engine.ts` (six places), `app/page.tsx`, `app/api/status/route.ts`
- `localhost:3000` or `127.0.0.1:3000`: `report_service.py` (the status call, two links, and the rerun script)

### Next.js proxy defaults

Read from the installed Next.js 16.2.6: rewrites stop after 30 seconds without an answer, request bodies are cut at 10 MB when a `proxy.ts` exists (with a log line, not an error), and compression is on.

### FastAPI read routes without login

33 of 72 GET routes have no login, permission, or secret check in their signature. They include projects, requirements, scenarios, test cases, executions, both event streams, screenshots, videos, traces, HTML and PDF reports, and settings. The scope already lists part of this as deferred from spec 0012.
