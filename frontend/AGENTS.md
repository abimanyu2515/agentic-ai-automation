# Playwright execution workspace

## Overview

This workspace is a Next.js application and a local Playwright test runner used to execute generated test scripts and present execution artifacts. The Python backend writes a temporary test specification and configuration here, then invokes Playwright from this workspace.

## Key files

| File | Owns |
|---|---|
| `frontend/package.json` | Next.js, React, TypeScript, and Playwright dependencies and scripts |
| `frontend/app/` | Next.js pages and API routes for execution and artifacts |
| `frontend/lib/playwright/execution-engine.ts` | Browser execution coordination |
| `frontend/lib/selenium/` | Selenium JavaScript safety rules (`js-safety.js`, run by Python through `js-safety-cli.js`) and the Mocha harness that supplies the browser (spec 0029). Plain CommonJS, never imported by the app |
| `frontend/lib/script-language.ts` | Which language a script is in (spec 0029), mirroring `backend/services/script_language.py`. Selenium scripts run on the backend: the workspace starts a backend batch for them |
| `frontend/lib/playwright/script-safety.js` | The only copy of the script safety rules (spec 0014). Plain CommonJS, because Python runs it through `script-safety-cli.js` |
| `frontend/lib/playwright/execution-queue.ts` | Execution queue behavior |
| `frontend/components/` | Execution results and artifact presentation |
| `frontend/lib/playwright/object-harvest.js` | Shared element extractor used by reconnaissance, the engine, and the Python runner |
| `frontend/lib/playwright/object-harvest-session.ts` | Harvest timing during a run: settle rule, once per path, deadline, redaction |
| `frontend/lib/playwright/a11y-scan-session.ts` / `a11y-standalone-scan.ts` | Accessibility scans after a run, and standalone scans (spec 0021) |
| `frontend/lib/playwright/visual-capture.ts` / `visual-standalone-scan.ts` | Visual regression screenshots after a run, and standalone checks (spec 0013) |
| `frontend/lib/server/backend.ts` | `backendUrl()` and the webhook secret header for calls to FastAPI. Server side only: never import it from a client component |
| `frontend/lib/server/run-guard.ts` | The only place that decides who may touch a run. Every route under `app/api/` uses it, and `tests/run-guard.test.ts` fails when one does not |
| `frontend/lib/server/run-files.ts` | Where a run's files come from (spec 0026): this app's folder until the run has reported to FastAPI, then FastAPI. Covers screenshots, videos, traces, and reports |
| `frontend/lib/api/client.ts` | Every request of the browser, with one shared session check (`/api/auth/get-session`) after a 401. Typed functions per area sit beside it |
| `frontend/lib/auth/server.ts` | Better Auth (spec 0027): the table mapping onto `users` and `auth_*`, the approval hooks, emails, live sign up notifications, Google and GitHub. Server side only |
| `frontend/lib/auth/email.ts` | Sign in and sign up emails through FastAPI's `POST /api/v1/internal/email` (SMTP), with a development console fallback and no provider key in Next.js |
| `frontend/lib/server/signup-notifications.ts` | Process local sign up notification hub (`publishSignupNotification`, `subscribeSignupNotifications`), shared through `globalThis` |
| `frontend/app/api/notifications/stream/route.ts` | Authenticated SSE stream of new sign up requests for approved, active Admins and Superadmins (`guardDecider`) |
| `frontend/components/shell/signup-notifications.tsx` | Client listener that shows the toast and refreshes pending users while an Admin or Superadmin has the app open |
| `frontend/lib/auth/database.ts` | The database Better Auth uses: PostgreSQL from `DATABASE_URL` when `REPOSITORY_PROVIDER=postgres`, else the same SQLite file as FastAPI |
| `frontend/lib/api/stream.ts` | The live events of a run, with its own reconnect. A page holds at most one run stream |
| `frontend/lib/routes.ts` | Every address of the app, and the safe `?next=` check |
| `frontend/proxy.ts` | Refuses requests for any host but localhost, writes from other websites, and static evidence addresses. Sends pages without a login to `/login`. Do not add a matcher or drop `--hostname 127.0.0.1` from the scripts |
| `frontend/lib/playwright/artifact-path.ts` | Safe paths under `public/artifacts/`. Every route that builds an artifact path from a request uses `artifactPath` |
| `backend/services/playwright_runner.py` | Python side that creates and invokes generated Playwright tests |

## Commands

```bash
# Install dependencies
pnpm install

# Start the workspace development server
pnpm dev

# Build the workspace
pnpm build

# Check types and lint
pnpm typecheck
pnpm lint

# Unit tests (tests/*.test.ts), then browser tests (e2e/*.spec.ts)
pnpm test
pnpm test:e2e
```

## Conventions

* Keep generated test files, reports, videos, traces, and screenshots scoped to their execution ID.
* Preserve the artifact routes because the backend and frontend use them to display reports and browser evidence.
* Keep TypeScript types explicit at API and execution boundaries.
* Treat the Python runner as the owner of subprocess execution. Do not add a second direct subprocess path in the Next.js UI.
* Keep project selection and project target configuration in the backend API. The runner should receive the selected project context rather than infer a demo application.
* The execution queue is process local and allows one active execution at a time. Keep execution metadata scoped by execution ID.

## Gotchas

* The build fails on TypeScript errors. `BACKEND_URL` is fixed in the `/api/v1` rewrite when the app is built, so build again after changing it.
* The execution queue and the stream subscribers live on `globalThis`, so a code reload in `next dev` keeps them. After you change their classes, restart `next dev`, or the old instance stays in use.
* Next.js treats `127.0.0.1` and `localhost` as one host and cuts a redirect between them down to its path. `proxy.ts` uses a `Refresh` header for that move.
* `e2e/global-setup.ts` stops every browser test when FastAPI uses Supabase (`/api/v1/settings/storage` reports a `database` other than `local`), because the tests create data. Start FastAPI on a local database first. Tests that fake every FastAPI answer also run when FastAPI is stopped.
* The browser test config is `playwright.e2e.config.ts`. A file named `playwright.config.ts` here would be picked up by generated runs.
* The workspace uses a `pnpm-lock.yaml`. Prefer pnpm for dependency operations.
* Generated artifacts under `public/artifacts/` can be large and should not be edited as source files.
* `frontend/lib/playwright/object-harvest.js` must stay one plain function expression with no `import`, `export`, or globals, because Python reads its text and embeds it. Never fork a second copy of its element rules.
* Both `completed` webhook payloads carry `logs` (only `[OBJREPO]` lines) and `harvest`. The harvest listener is attached per execution on the shared page and removed in `finally`.
* `frontend/lib/playwright/execution-engine.ts` runs scripts with its own `test()` shim on one shared page, not the Playwright test runner. Declared tests are queued and run one at a time, with cookies and storage cleared between them; running them concurrently made every `page.goto` abort the others (`net::ERR_ABORTED`). After two consecutive tests fail with the same error, the rest are skipped. `slowMo` applies only to headed runs, and strict mode violations are not retried. `expect` is Playwright's own, from `playwright/test`, wrapped in `frontend/lib/playwright/engine-expect.ts`, so a script gets the same verdict here as in the Python runner; never hand write matchers. Web-first assertions wait `EXPECT_TIMEOUT_MS` (15000 ms) unless the script passes its own `timeout`, so a page that confirms after a server-side delay still passes.
* The engine's `expect(...).toBeVisible()` treats a hidden radio or checkbox input as visible once one of its `<label>`s is visible, because styled choices (such as Tricentis price options) hide the native input permanently.
* Scripts run inside the server process. They get a stand-in `process` with only `TARGET_*` values; never put credentials in the real `process.env`, and never compile script text that did not go through `requireSafeScript`. Since spec 0027 the real `process.env` holds `BETTER_AUTH_SECRET`, `DATABASE_URL`, `WORKSPACE_WEBHOOK_SECRET`, and the OAuth secrets, so an escape from the stand-in is worse than before. SMTP credentials stay in the backend `.env`; the Next.js app reaches them only through `POST /api/v1/internal/email` with `WORKSPACE_WEBHOOK_SECRET`.
* `app/api/auth/[...all]` is Better Auth's own handler and the only route exempt from `run-guard`. `proxy.ts` only checks that a session cookie exists; FastAPI and Better Auth check that it is valid.
* Better Auth and FastAPI must point at the same database (`REPOSITORY_PROVIDER`, `DATABASE_URL`, `SQLITE_FALLBACK_URL` in `frontend/.env.local`), or sign in works and every API call answers 401.
* `POST /api/execute` calls `checkRun` for every test case ID and runs the script the backend returns, never the one the browser sent (spec 0015). A failed check means no run. Only a script with no test case ID runs as sent.
* The execution API returns before the browser work finishes. Queue metadata is written to `public/artifacts/active_executions.json` for local recovery, and the active index is pruned.

_Drafted by /audit from the repo, worth a quick human pass. Edit freely: once a line stops matching this draft, later runs treat it as curated and will flag rather than overwrite it._
