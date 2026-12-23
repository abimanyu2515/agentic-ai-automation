# 0029. Selenium scripts in four languages, run like Playwright

**Date**: 2026-12-22
**Status**: Accepted. Built: slice 1 (Python), slice 2 (JavaScript), slice 3 (Java), slice 4 (C#)

## Summary

The test case page could write a Selenium script, but only in Python, and no run path accepted one: the workspace engine refused it, the backend runner only calls `npx playwright test`, and spec 0014 AC-8 said Selenium is never run. This spec lets a project write Selenium scripts in Python (pytest), Java (JUnit 5), JavaScript (selenium-webdriver with Mocha) or C# (NUnit), and run them from **Run with self healing**, from batch runs, and from the workspace, with the same approval gate, live log, result, screenshots, log analysis and bug drafts as a Playwright run.

Each language has a parser based allow-list that checks a script before it runs, and a platform owned harness that supplies the browser. The language of a stored script is read from its text, so the safety check and the runner always agree.

## Requirements

**User stories**:
- As a tester, I want to choose the language my project's Selenium scripts are written in, so that they fit the framework my team already uses.
- As a tester, I want to choose the language per test case when my project needs more than one, and otherwise not see that choice at all.
- As a tester, I want a Selenium script to run like a Playwright script, so that I get the same results, screenshots, and failure analysis.
- As an administrator, I want a Selenium script checked before it runs, so that an approved script can only drive the browser and not the server.

**Acceptance criteria**:
- **AC-1 (project language)**: Project settings have a **Selenium language** (Python, Java, JavaScript, or C#; Python by default) and, below it, a **Choose the language per test case** switch, off by default. With the switch off, the test case page shows no language list and every new Selenium script uses the project language.
- **AC-2 (per test case)**: With the switch on, the project's language list is disabled, and choosing Selenium on a test case shows a **Language** list next to the framework list. The script is written in the language chosen there. FastAPI uses a language sent by the page only while the switch is on. Scripts already written keep their language.
- **AC-3 (runs)**: An approved Selenium script runs from Run with self healing, from a batch run, and from the workspace Run button (which starts a backend batch and opens its page). It saves passed or failed, with step screenshots, a failure screenshot, and the live log.
- **AC-4 (safety)**: A Selenium script that breaks its language's rules ends as `error` with the category `Blocked Script`, is not retried, healed, sent to the LLM, or reported as a bug. Saving one by hand answers 422 with the lines and rules. A language whose check can't run is not run.
- **AC-5 (environment)**: The script's process gets only the `script_environment()` values (spec 0014, AC-1), `TARGET_URL` from the run's project snapshot, and the project's vault credentials as `TARGET_USERNAME` and `TARGET_PASSWORD`.
- **AC-6 (setup)**: A missing tool (pytest and selenium for Python, a JDK and Maven for Java, the .NET SDK for C#) shows on the run as a setup error that names what to install.
- **AC-7 (unchanged)**: Playwright generation and runs are unchanged. Cucumber scripts are still not run.
  **Amendment (2026-12-23): Selenium scripts are repaired too.** A failed Selenium run in any of the four languages whose RCA says automation issue gets spec 0011's script repair (stage 2) in its own language: the script writer edits it with that language's prompt, the edit must keep its tests and assertions and pass that language's safety rules (AC-4), and it is applied, rerun once, and restored when the rerun fails, as for Playwright. An edit that fails a check is saved as `suggested`; when the language's safety check can't run, nothing is saved. Stage 1 (locator heals through object repository keys) is unchanged. The failure analysis LLM call waits `failure_analysis.llm_timeout_seconds` (60 by default, `FAILURE_ANALYSIS_LLM_TIMEOUT_SECONDS`), because an analysis that times out is labelled `Test Environment Issue` and healing never starts.

## Decision

**Chosen option**: one dispatcher (`ScriptRunner`) in front of the existing Playwright runner and one runner per Selenium language, each returning the Playwright runner's result model so the queue, run files, log analysis, and bug reports are unchanged. See [rationale.md](rationale.md).

## Feature design

**Data model**: `projects.selenium_language` (`python|java|javascript|csharp`, default `python`) and `projects.selenium_language_per_test_case` (bool, default false), migration `c5e2a8f1d903`. No test case column: the language of a stored script is detected from its text (`backend/services/script_language.py`, mirrored by `frontend/lib/script-language.ts`).

**Generation**: `PlaywrightAgent(selenium_language=...)` adds `backend/prompts/agents/functional_script_generator/selenium_<language>.md` to the prompt. The written script must be in the asked language (`_looks_like_valid_code`). The object repository `orx` helper exists for Playwright and Selenium Python only.

**Safety**: `backend/services/selenium_safety/` routes by language. Python uses an `ast` allow-list (`python_rules.py`): allowed imports only, no file, process, network, reflection, or dynamic code, no `os` beyond `os.environ` and `os.getenv`, and no browser construction or configuration. `script_safety.require_safe_to_save` and `safety_issues` route Selenium scripts there.

**Runs**: `backend/services/script_runner.py` sends each script to the runner for its kind. `backend/services/selenium_runners/` holds the shared pieces (`common.py`: run folder, environment, process with hard timeout, JUnit XML report) and one runner and harness per language. The Python harness is a `conftest.py` with a `driver` fixture (Chrome, headless from settings, 1280×800), step screenshots after navigation, clicks, and typing, and a failure screenshot. The JavaScript harness is `frontend/lib/selenium/mocha-harness.js`, Mocha root hooks that set the global `driver` the same way; the JavaScript rules are `frontend/lib/selenium/js-safety.js`, run from Python through `js-safety-cli.js`, using the TypeScript parser like the Playwright rules. The Java rules are `selenium_safety/java/SafetyCheck.java`, which parses with the JDK's javac tree API: single type imports from an allow-list (no `*` but static `Assertions`, `Assumptions`, `ExpectedConditions`), no fully qualified names, no `package`, no reflection (`Class`, `.class`, `getClass`), no `Runtime`, `ProcessBuilder`, `Thread`, `System` beyond `getenv`, `out`, and `err`, no `native`, and `@ExtendWith` only with `SeleniumHarness.class`. The C# rules are `selenium_safety/csharp/Program.cs`, which parses with Roslyn: `using` only for allowed namespaces (no `global`, `static`, or alias), no fully qualified or `global::` names, no namespace but a plain name of the script's own, no `typeof`, `GetType`, `Activator`, `dynamic`, `unsafe`, `extern`, or pointers, and `Environment` only for `GetEnvironmentVariable`. Both checkers are built once into `frontend/artifacts/.selenium/` (`SELENIUM_CACHE_ROOT`), keyed by a hash of their sources. The Java runner has Maven download the Selenium and JUnit jars once (`harness/java/pom.xml`) and caches their class path with the compiled harness (`harness/java/harness/SeleniumHarness.java`, a JUnit 5 extension that resolves a `WebDriver` parameter, decorated with an event listener for the step screenshots); each run compiles the script with `javac -proc:none` and runs it with the JUnit console launcher. The C# runner writes the platform's project file (`harness/csharp/SeleniumScript.csproj`, implicit usings off), the `SeleniumTest` base class that supplies `Driver`, and the script into `<run folder>/dotnet`, builds with `dotnet build` (folders above may not change the build), and runs `dotnet test --no-build` with the JUnit XML logger. A Java or C# script that does not compile ends as `error` with the compiler's lines. Their JUnit `<error>` results (any exception that is not an assertion, a timed out wait included) count as failed, like pytest and Mocha. `grep` selects NUnit tests by name; Java ignores it, because the dataset id callers pass can't be part of a Java method name. Video, trace, accessibility scans, visual capture, and object repository harvest are Playwright only.

**Page at failure (2026-12-23 amendment)**: when a test fails, each harness runs the platform's element extractor (`frontend/lib/playwright/object-harvest.js`, passed as `SELENIUM_EXTRACTOR` with the run folder as `SELENIUM_RUN_DIR`) in the browser and writes `[{"url", "elements"}]` to `failure-page.json` in the run folder. The extractor never reads input values. A capture that fails writes nothing and never changes the result. It is a separate file from `harvest.json` on purpose: batch runs and the workflow ingest `harvest.json` into the object repository, and Selenium runs must not. Script repair reads it, redacted like a harvest, as the page evidence for the repair prompt (`ScriptRepairService._repair_one`); the gates for Selenium are `backend/services/selenium_repair_checks.py` (assertion and test counts in code only, skip markers, constant assertions, swallowed failures, early returns) plus `selenium_safety.check`.

**Workspace**: the Next.js engine runs Playwright only and never starts a subprocess. A Selenium script's Run there starts a backend batch (`POST /projects/{id}/batches/execute`) and opens the batch page; in a mixed workspace batch the Selenium cases go to one backend batch after the Playwright ones.

## Slices

1. Settings, switch, Language list, detection, dispatcher, Python end to end.
2. JavaScript.
3. Java.
4. C#.
