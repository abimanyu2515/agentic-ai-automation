# Playwright execution workspace

## Overview

This workspace is a Next.js application and a local Playwright test runner used to execute generated test scripts and present execution artifacts. The Python backend writes a temporary test specification and configuration here, then invokes Playwright from this workspace.

## Key files

| File | Owns |
|---|---|
| `backend/playwrightt/package.json` | Next.js, React, TypeScript, and Playwright dependencies and scripts |
| `backend/playwrightt/app/` | Next.js pages and API routes for execution and artifacts |
| `backend/playwrightt/lib/execution-engine.ts` | Browser execution coordination |
| `backend/playwrightt/lib/script-safety.js` | The only copy of the script safety rules (spec 0014). Plain CommonJS, because Python runs it through `script-safety-cli.js` |
| `backend/playwrightt/lib/execution-queue.ts` | Execution queue behavior |
| `backend/playwrightt/components/` | Execution results and artifact presentation |
| `backend/playwrightt/lib/object-harvest.js` | Shared element extractor used by reconnaissance, the engine, and the Python runner |
| `backend/playwrightt/lib/object-harvest-session.ts` | Harvest timing during a run: settle rule, once per path, deadline, redaction |
| `backend/playwrightt/lib/a11y-scan-session.ts` / `a11y-standalone-scan.ts` | Accessibility scans after a run, and standalone scans (spec 0011) |
| `backend/playwrightt/lib/visual-capture.ts` / `visual-standalone-scan.ts` | Visual regression screenshots after a run, and standalone checks (spec 0013) |
| `backend/playwrightt/lib/backend-auth.ts` | Webhook secret header for calls to FastAPI. Server side only: never import it from a client component |
| `backend/playwrightt/proxy.ts` | Refuses requests for any host but localhost, and writes from other websites. The workspace has no login, so do not add a matcher or drop `--hostname 127.0.0.1` from the scripts |
| `backend/playwrightt/app/api/backend/` | Read proxy to FastAPI (spec 0020). Adds the webhook secret on the server and needs no login, so anyone who reaches the workspace reads every project. Safe only while `proxy.ts` and the `127.0.0.1` bind keep it local |
| `backend/playwrightt/lib/artifact-path.ts` | Safe paths under `public/artifacts/`. Every route that builds an artifact path from a request uses `artifactPath` |
| `backend/services/playwright_runner.py` | Python side that creates and invokes generated Playwright tests |

## Commands

```bash
# Install dependencies
pnpm install

# Start the workspace development server
pnpm dev

# Build the workspace
pnpm build
```

## Conventions

* Keep generated test files, reports, videos, traces, and screenshots scoped to their execution ID.
* Preserve the artifact routes because the backend and frontend use them to display reports and browser evidence.
* Keep TypeScript types explicit at API and execution boundaries.
* Treat the Python runner as the owner of subprocess execution. Do not add a second direct subprocess path in the Next.js UI.
* Keep project selection and project target configuration in the backend API. The runner should receive the selected project context rather than infer a demo application.
* The execution queue is process local and allows one active execution at a time. Keep execution metadata scoped by execution ID.
* The browser page never calls FastAPI directly (spec 0020). A new backend read goes through a route under `app/api/backend/` that checks every ID with `isUuid`, builds a fixed path, and calls `forwardGet`. Server code builds backend URLs with `backendUrl()` and sends `workspaceSecretHeaders()`.

## Gotchas

* `next.config.mjs` currently allows TypeScript build errors. Do not treat a successful Next build as a complete type safety check.
* The workspace uses a `pnpm-lock.yaml`. Prefer pnpm for dependency operations.
* Generated artifacts under `public/artifacts/` can be large and should not be edited as source files.
* `lib/object-harvest.js` must stay one plain function expression with no `import`, `export`, or globals, because Python reads its text and embeds it. Never fork a second copy of its element rules.
* Both `completed` webhook payloads carry `logs` (only `[OBJREPO]` lines) and `harvest`. The harvest listener is attached per execution on the shared page and removed in `finally`.
* `lib/execution-engine.ts` runs scripts with its own `test()` shim on one shared page, not the Playwright test runner. Declared tests are queued and run one at a time, with cookies and storage cleared between them; running them concurrently made every `page.goto` abort the others (`net::ERR_ABORTED`). After two consecutive tests fail with the same error, the rest are skipped. `slowMo` applies only to headed runs, and strict mode violations are not retried. `expect` is Playwright's own, from `playwright/test`, wrapped in `lib/engine-expect.ts`, so a script gets the same verdict here as in the Python runner; never hand write matchers. Web-first assertions wait `EXPECT_TIMEOUT_MS` (15000 ms) unless the script passes its own `timeout`, so a page that confirms after a server-side delay still passes.
* The engine's `expect(...).toBeVisible()` treats a hidden radio or checkbox input as visible once one of its `<label>`s is visible, because styled choices (such as Tricentis price options) hide the native input permanently.
* Scripts run inside the server process. They get a stand-in `process` with only `TARGET_*` values; never put credentials in the real `process.env`, and never compile script text that did not go through `requireSafeScript`.
* `POST /api/execute` calls `checkRun` for every test case ID and runs the script the backend returns, never the one the browser sent (spec 0015). A failed check means no run. Only a script with no test case ID runs as sent.
* The execution API returns before the browser work finishes. Queue metadata is written to `public/artifacts/active_executions.json` for local recovery, and the active index is pruned.

_Drafted by /audit from the repo, worth a quick human pass. Edit freely: once a line stops matching this draft, later runs treat it as curated and will flag rather than overwrite it._
