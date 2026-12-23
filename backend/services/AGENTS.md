# Services

## Overview

Services contain backend business behavior that supports API routes and workflow agents. They coordinate persistence, execution, integrations, credentials, and reporting.

## Key files

| File | Owns |
|---|---|
| `backend/services/workflow_service.py` | Workflow operations and project and requirement ownership checks |
| `backend/services/playwright_runner.py` | Playwright subprocess execution |
| `backend/services/script_safety.py` | Runs the script safety rules in Node (spec 0014); raises when the check is unavailable, never passes the script. `check_any_script` routes Selenium scripts to their language's rules (spec 0029) |
| `backend/services/script_language.py` | Which language a script is in, read from its text (spec 0029); the Selenium languages and `resolve_selenium_language`, the rule for which language a new script is written in |
| `backend/services/script_runner.py` | `ScriptRunner`, the runner every backend run path uses: Playwright to `PlaywrightRunner`, Selenium to the runner for its language, Cucumber refused as blocked (spec 0029) |
| `backend/services/selenium_safety/` | Parser based allow-list per Selenium language (spec 0029); Python uses `ast` (`python_rules.py`), Java the javac tree API (`java/SafetyCheck.java`), C# Roslyn (`csharp/Program.cs`); the Java and C# checkers are built once into `SELENIUM_CACHE_ROOT`. A language without rules raises `ScriptSafetyUnavailable` |
| `backend/services/selenium_runners/` | One runner and one platform harness per Selenium language, and what they share (`common.py`: run folder, environment, process, JUnit XML; `toolchain.py`: the JDK, Maven, and .NET tools and the build-once cache) (spec 0029) |
| `backend/services/approval_service.py` | The approval rule for runs (spec 0015), and the only code that sets or clears `reviewer` and `approved_at` |
| `backend/services/script_environment.py` | The environment variables a script process may see |
| `backend/services/batch_queue_manager.py` | Batch execution queue behavior |
| `backend/services/recovery_manager.py` | Execution recovery behavior |
| `backend/services/vault_service.py` | Encrypted project credential storage |
| `backend/services/grounded_playwright_service.py` | Inspects the target app, generates scripts from that evidence, and validates them |
| `backend/services/playwright_script_validation.py` | Checks generated script locators against inspected page evidence |
| `backend/services/page_extractor.py` / `page_extractor.js` | Lists a live page's elements, most related to the step first, each with a selector that matches only it (spec 0025). Reads a field's value only for a read only or disabled `input` or `textarea` (also when empty), or an editable text field still holding the value its page arrived with (`prefilled`, at most 20 per read). Never a password, hidden, or sensitive looking field, never one the recorder typed into (the `typed` marks passed to `extract_page`), and never uses a value in a selector |
| `backend/services/message_watcher.py` / `message_watcher.js` | Remembers messages that show for a few seconds while a script is recorded, so a step can still check them (spec 0025) |
| `backend/services/vanished_checks.py` | Pure functions that find a vanished message's check in a written script and put it directly after its action (spec 0025). An action of several statements (a typed value) is matched by its last one |
| `backend/services/site_content_service.py` | Reads a project's own pages for test data and recording (spec 0025): names, dropdown options, and field rules, never field values. Local reads only on safe projects, in the guarded browser; TinyFetch only when the project switch is on. Kept in memory per project for 1 hour. Page text reaches a model only through `SiteContent.prompt_block`, inside untrusted delimiters. `apply_site_options` puts real dropdown options into positive datasets. `WorkflowService._site_content` never fails generation |
| `backend/services/tinyfetch_client.py` | The only code that knows the TinyFish address and key (spec 0025). Holds the rules for which page addresses may be sent, never raises, and pauses after a 401, 402, or 429. Never send anything but page addresses, and never log a path, page text, or the key |
| `backend/services/script_trial_service.py` | Runs a new script once before it is saved, with one repair (spec 0025); `save_generated` keeps what a person changed meanwhile |
| `backend/services/locator_resolver.py` | Fallback locator strategy, used only when the primary locator fails |
| `backend/services/llm.py` | The only litellm importer; reports every completion attempt for token usage; runs the guard on every call |
| `backend/services/quality_refinement/` | Scores generated output with an LLM judge and refines it before review (spec 0028): the loop and stop rules (`engine.py`), one adapter per artifact (`adapters.py`). Never raises, never sets an approval. A recorded script's rewrite is kept only after `ScriptTrialService.passes` (the adapter's `verify`); a hand-edited script is scored in the background by `ProjectService._score_edited_script` |
| `backend/services/generation_feedback_service.py` | Stores reviewer decisions, reasons, and edits (spec 0028) and builds the `<reviewer_feedback>` lessons for generator and refine prompts, never the judge. `record` never raises |
| `backend/services/ai_provenance.py` | Which model and prompt wrote stored content (spec 0017): `collect_provenance`, `stamp`, `mark_edited`; `LLMService` and `load_prompt` feed it |
| `backend/services/llm_guardrails.py` | `PromptGuard` (spec 0016): masks personal data and vault values before an LLM call and restores them in the answer; `mask_for_trace` for LangSmith spans |
| `backend/services/token_usage_service.py` | Token usage recording (background writer), pricing, aggregation, budget and UI settings |
| `backend/services/llm_context.py` | Attribution context (agent, operation, project, run) for token usage records |
| `backend/services/agent_activity.py` | Live steps for the "What the agents are doing" panel: `record_activity`, the sink context, the in memory store, and the `X-Activity-Id` middleware |
| `backend/services/navigation_planner.py` | Target agnostic navigation over generic states from `backend/config/app_states.json` |
| `backend/services/chat_service.py` | Chat assistant turn loop (spec 0005): saves messages, streams SSE events, runs read tools, handles action confirm |
| `backend/services/chat_tools.py` | Project scoped read tools the chat model may call |
| `backend/services/chat_actions.py` | Chat action catalog, proposal validation, and `ChatActionExecutor` for confirmed actions |
| `backend/services/script_generation_jobs.py` | In memory background jobs for live verified script generation; the page polls them |
| `backend/services/execution_service.py` | Batch execution runs and their live event logs; triages failed batch and webhook runs before saving |
| `backend/services/log_analysis_service.py` | Log analyser shared by `ExecutionAnalysisAgent`, batch and webhook runs: evidence, history, LLM triage, category rules |
| `backend/services/log_evidence_collector.py` | Bounded, redacted text evidence from `report.json`, `trace.zip` and `error-context.md` |
| `backend/services/run_history.py` | Earlier runs of a test case, error signatures, and the deterministic `flaky_score` |
| `backend/services/bug_report_service.py` | The only place bugs are drafted and filed in Jira: drafts, signature dedupe, redaction, Jira duplicate search, submit, auto-submit |
| `backend/services/dashboard_metrics.py` | Dashboard metric computation, shared by the dashboard and chat tools |
| `backend/services/project_membership.py` | Project memberships (`project_users`) for both stores: `assign_user`, the JSON store placeholder `projects` row, and `release_deleted_project` |
| `backend/services/role_permissions.py` | `replace_role_permissions`: checks every ID, then replaces a role's permission set (the admin permission matrix) |
| `backend/services/golden_dataset_service.py` | Each project's golden cases (spec 0023): upload parsing, row checks, import preview (file and Jira) and confirm, hand edits, promote, the panel list |
| `backend/services/golden_extraction.py` | LLM extraction of golden cases from PDF, DOCX, and Jira issues (spec 0023): document text, chunking, the Jira description flattener, two attempts per chunk |
| `backend/services/golden_scoring_service.py` | Judges a test case against its project's golden cases (shortlist, LLM judge, verdict bands) and reads stored scores for the match column |
| `backend/services/golden_scoring_jobs.py` | In memory golden scoring runs, one per project; the page polls them |
| `backend/services/object_repository_service.py` | Object repository rules: CRUD, recon and harvest ingest (`ingest_recon`), run markers, detection score |
| `backend/services/object_repository_script.py` | Inserts (render) and removes (strip) the `orx` block in scripts, and rewrites recorded selectors to keys |
| `backend/services/object_repository_harvest.py` | Shared extractor loading, harvest parsing, redaction, and path normalization |
| `backend/services/object_repository_matcher.py` | `ObjectKeyResolver`: matches a recorded selector to a stored element by DOM node during generation |
| `backend/services/object_repository_scan.py` | In memory Scan now jobs |
| `backend/services/email_service.py` | Outgoing email; the only `smtplib` importer (`SmtpEmailSender`, `EmailSender` protocol) |
| `backend/services/script_repair_service.py` | Stage 2 of self healing: in place script edits from the RCA, gates, apply, restore, and tester decisions, for Playwright and the four Selenium languages (`script_kind`) |
| `backend/services/selenium_repair_checks.py` | Repair gates for Selenium scripts (spec 0029, AC-7 amendment): assertion and test counts in code only, and edits that skip, swallow, or short cut a check |
| `backend/services/data_driven_script.py` | Pure functions that cut dataset rows out of a script, put them back, and reject edits that check less |
| `backend/services/healing_report_service.py` | Self healing summary: build, render, recipients (the user who ran it and the project owner), `queue` per healed run, and the weekly digest (`send_weekly_digest`, `healing_digest_worker`, Friday 18:00 by default); never raises |
| `backend/services/healing_status.py` | `summarize_healing(state)`: the self healing outcome (running, healed, reverted, suggested, skipped with a reason, not needed, off) sent on the single test case execution stream for the live indicator |
| `backend/services/healing_run_service.py` | Saved self healing runs (id = execution id) for the Execution Workspace: start, stage, finish, and the startup sweep of interrupted runs; run time writes never raise |
| `backend/services/knowledge_service.py` | Per project knowledge base upload and search (spec 0006) |
| `backend/services/knowledge_indexer.py` | Background worker that indexes project knowledge into RAGFlow |
| `backend/services/retrieval/` | Retriever interface, RAGFlow implementation, and test doubles |
| `backend/services/visual_regression_service.py` | Visual regression (spec 0013): baselines, diffs, review, live gate, guarded image reads. Images are run files (spec 0026) |
| `backend/services/visual_diff.py` | Pure pixel diff and triage crops (Pillow and numpy) |
| `backend/services/visual_scan_service.py` | Standalone visual checks, mirroring `AccessibilityScanService` |
| `backend/services/accessibility_service.py` | Turns raw axe results into a stored accessibility report and release gate (spec 0021); `process` never raises |
| `backend/services/accessibility_scan_service.py` | Standalone accessibility scans: same origin paths, one active scan per project, login only on safe test environments |
| `backend/services/redaction.py` | Secret redaction shared by bug reports and accessibility reports |
| `backend/services/object_repository_healing.py` | `LocatorHealingService`, stage 1 of self healing: finds, scores, applies, suggests, and reverts locator heals (spec 0011) |
| `backend/services/project_configuration.py` | Target URL and framework normalization, project readiness, and the configuration snapshot saved with each execution |
| `backend/services/jira_service.py` / `jira_sync_service.py` | Jira REST client, and scenario and execution result sync to Jira |
| `backend/services/knowledge_sources.py` | Reads a project source again when an index job runs and builds the text to index (spec 0006) |
| `backend/services/artifact_manager.py` | Safe lookup of run artifacts on disk, and of the screenshots of runs from before spec 0026 |
| `backend/services/run_file_service.py` | Run files (spec 0026): capture, upload, read, and expiry of screenshots, videos, traces, reports, visual images, and accessibility element screenshots |
| `backend/services/run_file_worker.py` | The upload threads and the hourly check that deletes expired run files |
| `backend/services/file_storage.py` | Local disk or Supabase Storage. The only code that calls Supabase Storage |
| `backend/services/activity_feed.py` | Dashboard activity feed (spec dashboard-activity-feed): the `FEED_EVENTS` catalog, summary wording, and the cursor paginated read. Entries are `audit_logs` rows. Record one through its `record_*` helpers, which never raise, so a feed write never fails the action it describes |
| `backend/services/browser_egress_proxy.py` | Local proxy every inspection and recorder browser connects through (spec 0025). Refuses private addresses on every redirect hop and never looks a host up twice. Launch browsers with `guarded_browser`; when the proxy can't start it raises `NetworkGuardUnavailable` and nothing launches |

## Conventions

* Keep API routes thin and put business behavior in services.
* Use the repository abstraction for project and workflow persistence.
* Inject LLM and runner dependencies so service tests can use local test doubles.
* Resolve credentials through `VaultService` and pass them to runners through environment variables.
* Capture the selected project configuration before queueing execution work.
* Construct `LLMService(role=..., agent="<agent_name>")` so token usage is attributed. New `WorkflowService` operations get `@llm_operation("<name>")`.
* Wrap callables handed to a `ThreadPoolExecutor` with `run_in_context(fn)`; otherwise LLM calls in worker threads lose their project and run attribution, and agent steps never reach the activity panel. The same goes for `threading.Thread` targets.
* `run_in_context` also leaves the request's database session behind (spec 0022, AC-7), so worker thread work gets short sessions of its own. Never hand an ORM object loaded in the request to that work; pass ids and plain values.

## Gotchas

* `playwright_runner.py` is the only direct Playwright subprocess integration. Selenium scripts run only through `selenium_runners/`, reached through `ScriptRunner` (spec 0029). Construct `ScriptRunner`, not `PlaywrightRunner`, in a new run path, or Selenium scripts reach Playwright.
* A Selenium harness writes the page at failure to `failure-page.json`, never `harvest.json`: batch runs and the workflow ingest `harvest.json` into the object repository, and Selenium runs must not. Script repair reads `failure-page.json` for Selenium (`FAILURE_PAGE_FILE`) and `harvest.json` for Playwright.
* Java and C# builds are cached in `frontend/artifacts/.selenium/` by a hash of their platform sources. Changing a harness, a project file, or a checker builds a new entry (the first Java build calls Maven, the first C# build restores from NuGet); never edit a cache entry in place. Keep `ImplicitUsings` off in `SeleniumScript.csproj`: implicit usings would import `System.IO` and `System.Net.Http` past the C# rules.
* A Selenium script's language comes from `detect_script_language`, never from `automation_framework`, which the PostgreSQL repository does not store. `frontend/lib/script-language.ts` mirrors the detection; change both together.
* The Selenium harness supplies the browser, so the safety rules refuse every way of building or configuring a driver. Never let a script create its own driver, and never relax the rules to allow one. The rendered `orx` Python block must pass `selenium_safety` (pinned by `test_selenium_languages.py`).
* The runner refuses an unsafe script with `blocked=True`, and the result gets the category `Blocked Script`. Pass `trusted_script=True` only for the platform's own scan templates. Call `require_safe_to_save` before saving a script from a new path.
* `script-safety.js` holds a hash of `_JS_HELPER` from `object_repository_script.py`. Update both together; `test_script_safety.py` fails otherwise.
* The Python runner's folder is per test case and the next run overwrites it. `RunFileService.capture` copies each run's screenshots, video, and trace as its test case ends and returns the screenshot names for `ExecutionResult.screenshots`. Call `queue_uploads` only after the result is saved. A result that takes the caller's execution id needs `relink`. Read run files through the service, never through a saved path such as `screenshot_path` or `video_path`.
* Reports are run files too. `ReportService` builds them in a temporary folder and saves no path. `rebuild_report` makes an expired one again: it must not call an LLM, capture the file, or write to the run folder.
* Only an active visual baseline has no `expires_at`. Store its image before you save the baseline, call `keep_forever` before you revert to it, and expire the version it replaces after that. A baseline whose image can't be read is a page error. Never adopt a new one in its place.
* Spec 0026, task 8, before you remove local copies: with the local provider a `stored` file has only its local copy, in `data/run_files/`. Skip the removal for `LocalFileStorage`, or every run file is lost. Add a test for it.
* Spec 0026, task 8, before you remove local copies: `RunFileService.screenshot_paths` fetches a missing copy from storage, and the report routes call it with the request's database session open. Read the rows, end the session, then fetch (spec 0022), or a few reports at once can use up the pool.
* Hand edits and review decisions go through `ProjectService.update_test_case`, `update_test_case_script`, or `update_scenario`, which reset approvals and write the audit entry. Code that loads a test case, works for minutes, and saves it calls `keep_current_approval` first, so it can't restore a withdrawn approval.
* A path that generates a script for one test case takes `GenerationStart.of(test_case)` first and saves through `WorkflowService._try_and_save` (or `_save_new_script` when no trial applies), never with `save_test_cases` directly.
* `message_watcher.js` takes its rules (`visible`, `MESSAGES`, `TEXT`, `selectorsOf`) from `page_extractor.js`, which runs first with `maxCandidates: 0`. Change them there, so both agree. The page can call the watcher's binding, so check the type and size of everything it sends, and never log or show a message's text.
* Never persist passwords or use a global application URL in place of the selected project's target URL.
* The chat assistant is a service level loop, not a `WorkflowState` agent. Pass every dependency through its constructor so tests inject an LLM stub and an in memory store.
* The chat model can only propose an action through a `propose_<type>` tool. Nothing runs until the user confirms, and confirm runs the saved `params`, never values the browser sends.
* Every chat tool checks that each ID belongs to the current project and never returns credentials, vault data, passwords, or API keys.
* Script generation jobs live in memory. A backend restart loses running jobs, and polling then reports the job as not found.
* Agent activity steps are shown to the user and kept in memory only. The browser polls them by `X-Activity-Id`, except the single test case run, which sends them as `Activity` events on its execution stream. `Completed` must stay the last event of that stream; chat reads it to see that a run ended.
* Stored scripts hold object repository keys only. Strip happens only in `project_service`'s test case script update; render happens in the `TestCase` response mapper, the workspace responses, and `ExecutionAgent`. Never save a rendered script.
* Only `ExecutionService.finalize_execution` applies `[OBJREPO]` markers, and only `ExecutionService.apply_object_repository_harvest` ingests harvests. A harvest error must never change a run's result or fail a webhook.
* Heals change locators only through `LocatorHealingService`, inside one `ObjectRepositoryStore.mutate`, and never touch a stored script. `locators_version` changes only on tester edits, heals, accepts, and reverts (spec 0011).
* Self healing runs only on the backend run of one test case (`run_execution_and_stream`, started by **Run with self healing** or chat). Workspace and batch runs never heal; the automatic saved run path (spec 0011, AC-25 to AC-28) was reverted.
* Self healing changes a stored script only through `ScriptRepairService`, and only after an automation issue RCA. A `Product Bug` RCA never changes a script. A saved repair holds keys only, and a script whose rerun fails is restored. The LLM never sees or edits the dataset rows of a data driven script. Script heals live in their own store (`script_heal_store.py`), never inside the test case record, so a test case save can't drop them. `WorkflowService` takes the script fields from the store before its post run test case save (spec 0011 amendment).
* The `orx` strategy mapping exists in three places that must agree: the injected block in `object_repository_script.py`, `playwright_locator` in `object_repository_matcher.py`, and the in page match table in `frontend/lib/playwright/object-harvest.js`.
* Every LLM call masks personal data and vault values (spec 0016), and the answer gets the real values back. Don't mask or unmask in agents. A test that captures `completion` messages sees `<EMAIL_1>` style placeholders and an added notice in the system message. A new `@traceable` span takes `process_inputs`/`process_outputs` from `mask_for_trace` (see `_masked_traceable` in `workflow.py`).
* Stored AI content carries `ai_provenance` per part: `content` on scenarios, `steps`, `test_data` and `script` on test cases, `analysis` on executions, `draft` on bug reports, `new_script` and `old_script` on script heals (spec 0017). A new path that writes one of these stamps it inside `collect_provenance()`, and a hand edit passes `editor=` to `ProjectService`. A prompt that skips `load_prompt` calls `note_prompt`.
* Get the retriever with `get_retriever()`. With RAG off it is a `NullRetriever`.
* A user has one membership per project (unique index `uq_project_users_project_id_user_id`). `assign_user` changes the role of an existing membership, and turns a second insert that loses a race into the same role change.
* Memberships live in SQL for both stores, so the project repository never removes them. Deleting a project calls `release_deleted_project`, which removes its memberships and marks the SQL `projects` row deleted (only the placeholder row with the JSON store).
* Golden cases and scores are project data (spec 0023). Every golden read and write takes the `project_id`, and the scorer only sees the test case's own project. The comparison route reads stored scores only; it never calls the LLM.
* A golden score's verdict comes from its score bands, never from the LLM. The judge sees candidates as `C1` to `C3`, never their ref ids, so PII masking cannot garble them.
* Knowledge indexer queue items carry IDs only, and every remote RAGFlow delete is saved as a `KnowledgeRemoteDelete` row before it is sent (spec 0007).