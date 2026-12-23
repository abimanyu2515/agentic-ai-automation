# 0014. Script containment: what a generated test script may reach

**Date**: 2026-12-04
**Status**: Accepted

## Summary

Generated and hand written Playwright scripts run on the server. Before this spec they could read every server secret and use any Node module. This spec gives a script only the environment it needs, and checks each script against one set of safety rules before it runs.

- **Minimal environment.** Both runners pass system basics, the run's settings and the project's `TARGET_*` values. API keys, the database URL and the webhook secret are never passed.
- **Safety check.** `frontend/lib/playwright/script-safety.js` parses a script and refuses modules, files, processes, other environment variables and code built from text. Python uses the same file through `backend/services/script_safety.py`.
- **Enforcement.** An unsafe script is not run and not saved, and the reason names the line and the rule.

## Requirements

**Acceptance criteria**:
- **AC-1 (Python runner environment).** The Playwright process gets only the names in `backend/services/script_environment.py`, the names in `playwright.env_passthrough` (empty by default), the run's scan settings, and `TARGET_URL`, `TARGET_USERNAME` and `TARGET_PASSWORD`.
- **AC-2 (workspace environment).** A script in the workspace engine gets a frozen stand-in `process` with only `TARGET_*` values. Credentials are no longer written into the server's `process.env`. Scripts run in strict mode.
- **AC-3 (rules).** One scanner decides whether a script is safe. Each violation has a line, a column, a rule and a message.

  | Rule | Refuses |
  |---|---|
  | `blocked-import` | Any module except `test`, `expect` and types from `@playwright/test`; `import()`, `import.meta` |
  | `process-access` | Any use of `process` except `process.env.TARGET_*` |
  | `blocked-global` | `require`, `eval`, `Function`, `globalThis`, `Reflect`, server side `fetch`, and every other Node global that is not listed as allowed |
  | `code-escape` | `constructor`, `prototype`, `__proto__` and similar property names |
  | `file-access` | Uploads from disk, file `path` options, `saveAs`, `file:` addresses, saved login files |
  | `custom-browser` | Starting a browser, `launchOptions`, `executablePath`, CDP sessions |
  | `internal-property` | Underscore names, which is where Playwright keeps its file system and connection |
  | `indirect-call` | Taking a checked method such as `setInputFiles` off its object |
  | `blocked-syntax` | `with`, `namespace` and `module` blocks |

  A screenshot may be saved under a plain image name, such as `page.screenshot({ path: 'step.png' })`. Folders and other file types are refused. The user chose this on 2026-12-04, because generated scripts often contain the line.

- **AC-4 (names built at run time).** A property name known only at run time, such as `row[field]`, is checked when the script runs. The check is added to the script text without moving any line. It fails the test like any other error, so the normal retry and triage apply.
- **AC-5 (fail closed).** When the check cannot run, the script does not run.
- **AC-6 (runs).** Both runners check the exact script they are about to run. A blocked run ends as `error` with the category `Blocked Script`, is not retried, healed or sent to the LLM, and files no bug.
- **AC-7 (generation and healing).** A generated script with a violation gets the one regeneration it already has where that path has one, and is never saved as the test case's script if it is still unsafe. Grounded validation is the exception: it keeps the script with the status `failed` and the reason, and the runner refuses it. An unsafe script repair is not applied.
- **AC-8 (manual save).** Saving an unsafe Playwright script returns 422 with the lines and rules. Selenium and Cucumber scripts are saved as before, because they are never run. *Amended by spec 0029:* Selenium scripts now run, so each is checked by its language's rules and an unsafe one returns 422 the same way. Cucumber scripts are still saved as before, because they are never run.
- **AC-9 (platform scripts).** The built in accessibility and visual scan templates are marked as trusted and skip the check.

## Build status

| Part | Status |
|---|---|
| AC-1, AC-2 (environment) | Done |
| AC-3, AC-4, AC-5 (scanner) | Done. Dry run on 2026-12-04: 0 of 17 stored scripts refused |
| AC-6 to AC-9 (enforcement) | Done |

## Out of scope

- A container or a separate user for script processes.
- Limits on which addresses a script may open.
- Requiring approval before a run.
