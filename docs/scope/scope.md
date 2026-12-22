# Scope: Project setup and automation

This application helps internal QA teams create projects and turn requirements into automated tests and execution reports.

**Build approach:** Tracer Bullet (carry one working flow through the user interface, API, validation, and persistence).
**Workflow:** Beta (verify the real application, then add focused tests).

_These recommendations keep the build orderly. You can skip any step that does not fit._

## At a glance

| # | Feature | Phase | Status |
|---|---------|-------|--------|
| 1 | Project management | Existing product | existing |
| 2 | Requirement to execution workflow | Existing product | existing |
| 3 | Project creation with target URL | Project setup | done |
| 4 | Role based LLM routing | LLM reliability | done |
| 5 | Object repository | Locator reliability | in-progress |
| 6 | Chat assistant | Assistant | in-progress |
| 7 | Permission checks on data changing routes | Assistant | done |
| 8 | Agentic RAG | Project knowledge | done |
| 9 | Jira knowledge sources | Project knowledge | in-progress |
| 10 | Failure analysis for UI and batch runs | Project knowledge | in-progress |
| 11 | Self healing locators | Locator reliability | in-progress |
| 12 | Batch run identity | Quality checks | in-progress |
| 13 | Visual Regression Agent | Quality checks | done |
| 14 | Approval Enforcement | Quality checks | done |
| 15 | LLM Guardrails | Quality checks | done |
| 16 | AI Transparency | Quality checks | done |
| 17 | Compliance documents | Quality checks | done |
| 18 | SQLite fallback schema sync | Platform reliability | done |
| 19 | Read route access checks | Platform reliability | done |
| 20 | AI accessibility testing agent | Quality checks | in-progress |
| 21 | Golden dataset per project | Quality checks | done |
| 22 | Script containment | Quality checks | done |
| 23 | One database session per request | Platform reliability | done |
| 24 | Next.js frontend and workspace | Frontend platform | in-progress |
| 25 | Dashboard activity feed | Frontend platform | done |
| 26 | Supabase database and run file storage | Platform reliability | done |
| 27 | Live page extractor and TinyFetch | Locator reliability | in-progress |

## Existing product

### 1. Project management · existing
Users can create, select, update, and delete projects, and configure project settings and credentials. Code area: `frontend/index.html`, `frontend/js/app.js`, `frontend/js/api.js`, `backend/main.py`, `backend/services/project_service.py`, and `backend/repository/`.

### 2. Requirement to execution workflow · existing
The application processes requirements through scenario generation, test case creation, script generation, execution, analysis, reporting, and synchronization. Code area: `backend/agents/`, `backend/graph/workflow.py`, and `backend/services/workflow_service.py`.

## Project setup

### 3. Project creation with target URL · done
Let internal QA users provide the target application URL while creating a project, so the project can satisfy its required configuration before it is saved and used for testing.
**Done when:** the create form collects a valid absolute HTTP or HTTPS URL, the request sends it, the backend validates and persists it consistently with the database, invalid input shows a clear error, and the form remains usable with keyboard and assistive technology.
- [x] Design it (spec): `/architect project creation with target URL`
- Spec: [0002](../specs/0002-project-creation-target-url/index.md)
- Code: `backend/main.py`, `backend/schemas/project_dto.py`, `backend/repository/`, `backend/database/`, `frontend/index.html`, `frontend/js/app.js`, `frontend/js/api.js`
- [x] Build it: `/develop project creation with target URL`
  - [x] Wire the target URL form, API payload, validation errors, and readiness response, covering AC-1, AC-2, AC-3, AC-4, AC-6, and AC-10
  - [x] Add authenticated ownership, Projects create permission, Jira key retention, and forbidden field rejection, covering AC-7 and AC-8
  - [x] Enforce owner scoped normalized URL uniqueness in JSON and PostgreSQL with rollback, locking, migration, and conflict responses, covering AC-5 and AC-8
  - [x] Remove the demo URL fallback and add focused backend coverage for validation, conflicts, ownership, and readiness, covering AC-1 through AC-8
  - [x] Add rollback, logging, migration, and browser accessibility coverage, covering AC-8, AC-9, and AC-10
- [x] Verify it: `/check verify project creation with target URL`
- [x] Test it: `/test project creation with target URL`

## LLM reliability

### 4. Role based LLM routing · done
Send test data and script generation to Gemini (rotating between two models, at most two calls at a time, with a pause after rate limits) and every other agent to NVIDIA, so bursts finish instead of exhausting one provider's request limit.
**Done when:** each caller reaches its role's provider, generation calls rotate, queue and recover from 429s without using up retries, unset role values fall back to `LLM_*`, and Master Settings shows both roles without keys.
- [x] Design it (spec): `/architect role based LLM routing`
- Spec: [0003](../specs/0003-role-based-llm-routing/index.md)
- Code: `backend/services/llm.py`, `backend/config/settings.py`, `backend/agents/`, `backend/services/report_service.py`, `backend/services/execution_analyzer.py`, `backend/main.py`, `frontend/`
- [x] Build it: `/develop role based LLM routing`
  - [x] Role config with fallback, and TestDataAgent on Gemini end to end, covering AC-1 and AC-9
  - [x] Every caller on its role, covering AC-1, AC-2 and AC-12
  - [x] Shared role pool with rotation, cap, pacing, 429 failover and deadline, covering AC-3 through AC-8 and AC-13
  - [x] Logging, LangSmith tags, settings endpoints and Master Settings display, covering AC-10 and AC-11
- [x] Verify it: `/check verify role based LLM routing`
- [x] Test it: `/test role based LLM routing`

## Locator reliability

### 5. Object repository · in-progress
Store each project's pages, UI elements, and ordered locators so generated scripts reference elements by name, one locator fix reaches every script, and run feedback shows which locators are going stale.
**Done when:** recon and testers fill the repository, generated scripts use `orx` keys with locators injected at read and run time, runs update element health on both execution paths, the Object Repository view lets permitted users browse, edit, and scan, on both the JSON store and PostgreSQL, and test runs on both runners harvest the pages they visit (add and update only, redacted).
- [x] Design it (spec): `/architect object repository`
- Spec: [0004](../specs/0004-object-repository/index.md)
- Code: `backend/services/`, `backend/repository/`, `backend/database/`, `backend/agents/application_reconnaissance_agent.py`, `backend/agents/playwright_agent.py`, `backend/agents/execution_agent.py`, `backend/services/execution_service.py`, `backend/playwrightt/lib/execution-engine.ts`, `backend/playwrightt/lib/object-harvest.js`, `backend/playwrightt/lib/object-harvest-session.ts`, `backend/main.py`, `frontend/`
- [x] Build it: `/develop object repository`
  - [x] One manual element end to end: tables, both stores, service and create/read API, permissions, render and strip, prompt and key validation, minimal view, covering AC-4, AC-6, AC-7, AC-8, AC-9, AC-11, AC-12, and AC-14
  - [x] Run feedback from both execution paths into element and locator health, covering AC-10
  - [x] Recon ingest with merge rules and locking, plus the Scan now job, covering AC-1, AC-2, AC-3, and AC-15
  - [x] Edit, rename rewrite, delete, the full view, docs, and test coverage, covering AC-4, AC-5, AC-12, and AC-13
  - [x] Harvest during execution: shared extractor, harvest ingest with redaction, Python runner file transport, workspace engine payload, covering AC-16, AC-17, AC-18, AC-19, AC-20, and AC-21
- [ ] Verify it: `/check verify object repository`
- [ ] Test it: `/test object repository`

### 11. Self healing locators · in-progress
When every stored locator for an element fails during a run, find the same element in the run's harvest. Apply confident matches to the object repository and rerun the test case once. Save unsure matches as suggestions a tester can accept or reject. Revert a heal when the rerun still fails.
**Done when:** a renamed element heals and its rerun passes with no bug filed and `Passed after heal` on the run's Self healing card. Unsure matches become suggestions that testers can accept, reject, or revert in the Object Repository view. A failed rerun reverts the heal. Healing can be switched off per project. Everything works the same on the JSON store and PostgreSQL.
- [x] Design it (spec): `/architect self healing locators`
- Spec: [0011](../specs/0011-self-healing-locators/index.md)
- Code: `backend/services/object_repository_healing.py`, `backend/agents/self_healing_agent.py`, `backend/agents/execution_agent.py`, `backend/agents/execution_analysis_agent.py`, `backend/agents/bug_reporting_agent.py`, `backend/agents/report_agent.py`, `backend/agents/supervisor_agent.py`, `backend/graph/workflow.py`, `backend/services/workflow_service.py`, `backend/services/object_repository_service.py`, `backend/services/run_history.py`, `backend/repository/`, `backend/database/`, `backend/models/`, `backend/main.py`, `frontend/js/object-repository.js`, `frontend/js/api.js`, `frontend/js/app.js`, `frontend/index.html`, `frontend/css/styles.css`, `backend/e2e/object-repository.spec.ts`, `backend/services/script_repair_service.py`, `backend/repository/script_heal_store.py`, `backend/repository/postgres_script_heal_store.py`, `backend/models/script_heal.py`, `frontend/js/components.js`, `backend/e2e/script-healing.spec.ts`, `frontend/js/healing-runs.js`, `frontend/js/heal-format.js`, `backend/e2e/healing-card.spec.ts`
- [x] Build it: `/develop self healing locators`
  - [x] One deterministic heal end to end: migration, models and store mappings, config and toggle, marker capture, healing service, agent, graph routing, rerun, latest result rules and report, tracer test, covering AC-1 to AC-5, AC-7, AC-9, AC-11, AC-15
  - [x] LLM fallback, suggestions with the duplicate guard, and the rerun failure revert, covering AC-6, AC-8, AC-10
  - [x] Heal API, permissions, audit, retention, and JSON and PostgreSQL parity, covering AC-12, AC-13, AC-16, AC-17
  - [x] Object Repository view badges, the drawer Healing section, the project Self healing switch, e2e, and docs, covering AC-14
  - [x] Amendment 2026-11-26, script repair from the RCA: script heal store and migration, `ScriptRepairService` with gates, two stage verify, routing, report rows, script heal API, test case view badges and diff, tests, e2e, and docs, covering AC-1, AC-10, AC-11 to AC-21
  - [x] Amendment 2026-12-08, fingerprint conflicts: reject skips the fingerprint check, the automatic apply becomes a suggestion on conflict, AC-32 tests on both stores, and the 409 in the API and feature docs, covering AC-32, AC-7, AC-12, AC-17
  - [x] Amendment 2026-12-08, heal backups and the report surface (build step 23): the Self healing card shows `Passed after heal` and each heal's old and new locator, confidence, and method; a test pins that the rerun harvest clears backups and revert restores from the heal; e2e for the saved card; docs, covering AC-7, AC-11, AC-12, AC-14
- [ ] Verify it: `/check verify self healing locators`
- [ ] Test it: `/test self healing locators`

### 27. Live page extractor and TinyFetch · in-progress
Make generated scripts work on larger sites by replacing the DOM Distiller with an extractor that only offers selectors matching one element, proving each new script with a trial run, and using real site content (read locally, or by TinyFetch when a project allows it) for test data.
**Done when:** at least 8 of 9 benchmark cases pass all 3 runs with no ambiguous selector failure, new scripts on safe projects are saved with their trial result, test data uses names and options the site has, and TinyFetch stays off until a project editor turns it on.
- [x] Design it (spec): `/architect live page extractor and TinyFetch`
- Spec: [0025](../specs/0025-live-page-extractor-and-tinyfetch/index.md)
- Code: `backend/agents/script_generator_agent.py`, `backend/agents/application_reconnaissance_agent.py`, `backend/services/page_extractor.py`, `backend/services/browser_egress_proxy.py`, `backend/services/message_watcher.py`, `backend/services/vanished_checks.py`, `backend/services/script_trial_service.py`, `backend/services/site_content_service.py`, `backend/services/tinyfetch_client.py`, `backend/agents/test_data_agent.py`, `backend/services/`, `backend/scripts/`, `backend/main.py`, `backend/database/`, `frontend/lib/settings.ts`, `docs/compliance/`
- [x] Build it: `/develop live page extractor and TinyFetch`
  - [x] Benchmark baseline, the new extractor in the recorder, and the trial run with one repair, covering AC-1, AC-2, AC-3, AC-5, AC-6, AC-9, AC-10, AC-11, AC-20
  - [x] Checks on messages that have since disappeared, in the recorder and the saved script, covering AC-21, AC-22, AC-23, AC-24, AC-25
  - [x] Frames, shadow DOM, the inspection agent, removing the DOM Distiller, and the egress proxy that checks every redirect hop, then the benchmark pass bar, covering AC-4, AC-7, AC-8, AC-18, AC-26
  - [x] Typing key by key in the recorder, and checking read only field values (tasks 6b to 6d, decided 2026-12-19, for the two failing benchmark cases), covering AC-27, AC-28, AC-29, AC-30
  - [x] Prefilled field values with the recorder's typed marks, and empty read only fields, so Adactin hotel names can be checked (tasks 6e and 6f, decided 2026-12-21), covering AC-29, AC-30
  - [x] Site content read locally for test data and recording, covering AC-14, AC-15, AC-16, AC-17
  - [x] TinyFetch: project switch, client with send rules, and compliance documents, covering AC-12, AC-13, AC-14, AC-19
- [ ] Verify it: `/check verify live page extractor and TinyFetch`
- [ ] Test it: `/test live page extractor and TinyFetch`

## Assistant

### 6. Chat assistant · in-progress
A floating chat button on every screen. The assistant answers questions about the selected project's data, explains how the app works, and proposes generate, run, create, edit, and delete actions that run only after the user confirms each one on a card.
**Done when:** replies stream from any view with project and screen context, threads are saved per user per project on both stores and purged after 90 idle days, every catalog action runs only after confirm with its permission checked (deletes need `DELETE` typed), action cards track live status and refresh the view behind them, and failures, Stop, retry, and rate limits behave as specified.
- [x] Design it (spec): `/architect chat assistant`
- Spec: [0005](../specs/0005-chat-assistant/index.md)
- Code: `backend/services/chat_service.py`, `backend/services/chat_tools.py`, `backend/services/dashboard_metrics.py`, `backend/services/chat_actions.py`, `backend/services/llm.py`, `backend/services/execution_service.py`, `backend/repository/`, `backend/database/`, `backend/prompts/agents/chat_assistant/`, `backend/main.py`, `frontend/js/chat.js`, `frontend/js/api.js`, `frontend/js/app.js`, `frontend/css/styles.css`, `frontend/index.html`
- [x] Build it: `/develop chat assistant`
  - [x] One streamed answer end to end: chat role, streaming LLM call, both stores and migration, access helpers, thread routes, floating panel with Markdown and the open item context line, covering AC-1, AC-2, AC-4 to AC-7, AC-9, AC-21, AC-23 to AC-25, AC-27
  - [x] Answers over project data with read tools, step and size caps, covering AC-8 and AC-9
  - [x] One action end to end (`generate_scenarios`): propose, confirm, status, expiry, audit, view refresh, restart recovery, covering AC-10 to AC-12 and AC-14 to AC-16, AC-22 (release point)
  - [x] The rest of the action catalog plus the typed `DELETE` confirm, with execution start moved into services, covering AC-11, AC-13, and AC-15
  - [x] Failure, Stop, retry, stream cap, rate limit, help mode, retention, the enable flag, tests, and docs, covering AC-1, AC-3, AC-17 to AC-20, AC-24, and AC-26
- [ ] Verify it: `/check verify chat assistant`
- [x] Test it: `/test chat assistant`

### 7. Permission checks on data changing routes · done · from spec 0005
Add `has_permission` checks to the routes that change data without one today (generate scenarios, generate test cases, execute, batch execute, scenario and test case edit and delete), so the UI enforces the same rules the chat assistant does.
**Done when:** each of those routes checks its seeded module and action, and a user without the permission gets 403 in the UI as in chat.
- [x] Design it (spec): `/architect permission checks on data changing routes`
- Spec: [0009](../specs/0009-route-permission-checks/index.md)
- Code: `backend/dependencies/auth_dependencies.py`, `backend/main.py`, `backend/repository/`, `backend/config/settings.py`, `backend/tests/test_route_permissions.py`, `backend/tests/test_route_audit.py`, `backend/tests/conftest.py`, `frontend/js/api.js`, `frontend/js/components.js`, `frontend/js/app.js`, `backend/playwrightt/lib/backend-auth.ts`, `backend/playwrightt/lib/execution-engine.ts`, `backend/playwrightt/app/api/playwright/`, `backend/playwrightt/app/page.tsx`
- [x] Build it: `/develop permission checks on data changing routes`
  - [x] Generate scenarios end to end: login, permission, project access, ownership, refusal log, 403 toast, sign in fixture, grid tests, and the route audit, covering AC-1 to AC-4, AC-10 to AC-12
  - [x] Every other user route, the record based routes, and the global admin routes, covering AC-1 to AC-5 and AC-13
  - [x] Workspace and Jira secrets, the credentials lockdown, the access log mask, the freeze and script fix with the workspace proxy, covering AC-6 to AC-9 and AC-11
  - [x] Hidden buttons, empty audit list, API and setup docs, covering AC-10, AC-12, AC-6, and AC-7
- [x] Verify it: `/check verify permission checks on data changing routes` (accepted 2026-12-07 with three steps not run, see the spec's verify.md)
- [x] Test it: `/test permission checks on data changing routes`

## Project knowledge

### 8. Agentic RAG · done
Give each project its own RAGFlow knowledge base with real file uploads, let the chat assistant search it, and add a graded, self correcting retrieval stage that grounds the scenario, test case, requirement, analysis, and defect agents, with recall and groundedness measured.
**Done when:**
- real files upload into a per project dataset and reach `completed`, and searches and deletes never cross projects
- `search_knowledge` answers in chat
- test cases, failures, and locators are indexed (Jira stories and defects moved to feature 9)
- the retrieval stage feeds all five agents behind its flag and never fails a run
- recall@k, MRR, and groundedness are reported, and LangSmith shows each search, grade, and rewrite

- [x] Design it (spec): `/architect agentic RAG`
- Spec: [0006](../specs/0006-agentic-rag/index.md) · child [0007](../specs/0006-agentic-rag/0007-persist-pending-ragflow-deletes.md) (persist pending RAGFlow deletes)
- Code: `backend/services/retrieval/`, `backend/services/retrieval_eval_service.py`, `backend/scripts/eval_retrieval.py`, `backend/agents/evaluation_agent.py`, `backend/services/knowledge_service.py`, `backend/services/knowledge_indexer.py`, `backend/services/knowledge_sources.py`, `backend/scripts/reindex_project_knowledge.py`, `backend/agents/knowledge_retrieval_agent.py`, `backend/graph/workflow.py`, `backend/agents/supervisor_agent.py`, `backend/services/chat_tools.py`, `backend/models/`, `backend/repository/`, `backend/database/`, `backend/config/`, `backend/main.py`, `frontend/js/app.js`, `frontend/js/api.js`
- [x] Build it: `/develop agentic RAG`
  - [x] Index failed runs from every save path (task 12b, found by `/check verify` on 2026-11-18): the hook in the UI webhook and batch save paths, plus a backfill, covering AC-14 and AC-15
  - [x] One real file end to end into chat: retriever contract, per project dataset, upload route and indexer, real upload UI, `search_knowledge`, covering AC-1 to AC-3, AC-6, AC-11 to AC-13
  - [x] Safe and complete knowledge base: permissions, safe delete, retries and startup sweep, status route, old document migration, project cleanup, settings key, covering AC-2, AC-4 to AC-10
  - [x] Index the rest of the project: `KnowledgeEntry`, hooks, reindex script, the defect source read from Jira, covering AC-14, AC-15, and AC-16 (the Jira parts, once AC-14a, are verified under feature 9)
  - [x] Retrieval stage feeding all five agents: retrieval role, `project_id` on state, the graded loop, graph wiring behind the flag, prompt blocks, feature inventory migration, covering AC-17 to AC-23 and AC-20a
  - [x] Measure and trace: LangSmith spans, retrieval eval, groundedness, covering AC-24 to AC-26
  - [x] Persist pending RAGFlow deletes (spec 0007): a document delete that survives a restart, then every delete path with the resweep, then the status field and the `--pending-deletes` script, covering 0007 AC-1 to AC-13
- [x] Verify it: `/check verify agentic RAG`
- [x] Test it: `/test agentic RAG`

### 9. Jira knowledge sources · in-progress · from spec 0006
Index imported Jira stories and the Jira bugs linked to a project's runs into its knowledge base, and prove it against a working Jira. Split from Agentic RAG on 2026-11-18 because the Jira site was unavailable; the code is already built.
**Done when:**
- an imported Jira story is indexed and found by search, and removed with its requirement
- a linked Jira bug is indexed with its current status, stays when closed, is removed when no link is left, and never shows in another project
- the reindex script indexes stories and linked bug keys once each

- [x] Design it (spec): `/architect agentic RAG`
- Spec: [0008](../specs/0008-jira-knowledge-sources/index.md)
- Code: `backend/services/knowledge_sources.py`, `backend/services/knowledge_indexer.py`, `backend/scripts/reindex_project_knowledge.py`, `backend/main.py` (Jira import, sync bug, and Jira webhook routes), `backend/services/jira_sync_service.py`, `backend/services/chat_actions.py`
- [x] Build it: `/develop jira knowledge sources` (built under spec 0006)
  - [x] Story hook on the Jira import and removal on the chat requirement delete, covering AC-1
  - [x] Defect reader, live link check, and the four enqueue hooks, covering AC-2
  - [x] Reindex script story and defect keys, covering AC-3
- [ ] Verify it: `/check verify jira knowledge sources`
- [ ] Test it: `/test jira knowledge sources`

### 10. Failure analysis for UI and batch runs · in-progress · from spec 0006
Run the AI failure analysis (with its knowledge retrieval stage) on failed runs from the UI and from batch runs, which today are saved without a failure category or root cause summary, so their knowledge entries and reports explain why a run failed.
**Done when:** a failed UI or batch run gets a failure category and root cause summary in the background, its knowledge entry is indexed again with that summary, and a slow or failing LLM never blocks or breaks the saved result.
- [x] Design it (spec): `/architect failure analysis for UI and batch runs`
- Spec: [0024](../specs/0024-failure-analysis-ui-batch/index.md)
- Code: `backend/services/failure_analysis_queue.py`, `backend/services/execution_service.py`, `backend/services/log_analysis_service.py`, `backend/services/failure_analysis_report_section.py`, `backend/services/jira_sync_service.py`, `backend/repository/`, `backend/database/`, `backend/models/execution_result.py`, `backend/main.py`, `frontend/js/analysis-poll.js`, `frontend/js/components.js`, `frontend/js/app.js`, `frontend/js/api.js`
- [x] Build it: `/develop failure analysis for UI and batch runs`
  - [x] Thin thread, UI path: status fields and migration, guarded and targeted saves, the analysis queue and its job (analysis, bug draft, knowledge and report refresh), the webhook enqueue, and the details badge, covering AC-2, AC-4, AC-5, AC-6, AC-8, AC-9, AC-11, AC-13, AC-17
  - [x] Batch path: save then queue, the Completed message, the `batch_id` list filter, the history tag, and the observer tags, covering AC-1, AC-14, AC-15, AC-16
  - [x] Knowledge retrieval in the job, the repeat webhook guard, and the startup sweep, covering AC-3, AC-10, AC-12
  - [x] Jira analysis comment, compliance docs, and spec 0006 corrections, covering AC-7, AC-18
- [ ] Verify it: `/check verify failure analysis for UI and batch runs`
- [ ] Test it: `/test failure analysis for UI and batch runs`

## Quality checks

### 20. AI accessibility testing agent · in-progress
This feature checks every page a test visits, and pages chosen on request, against WCAG 2.2 AA with axe-core. The AI explains each problem and suggests a fix. Serious problems become reviewed Jira bugs, and each run gets a release gate result (pass, warn, or blocked) that CI can read.
**Done when:** a test run produces an accessibility report with AI guidance in execution details and in the HTML and PDF reports, serious findings become deduplicated bug drafts, the gate endpoint returns the run's or batch's status, a standalone scan (with optional login) works from the project page, and a scan failure never changes a run's result.
- [x] Design it (spec): `/architect AI accessibility testing agent`
- Spec: [0021](../specs/0021-accessibility-agent/index.md)
- Code: `backend/playwrightt/lib/a11y-scan-session.ts`, `backend/services/playwright_runner.py`, `backend/services/accessibility_service.py`, `backend/agents/accessibility_agent.py`, `backend/models/accessibility.py`, `backend/repository/accessibility_repository.py`, `backend/repository/postgres_accessibility_repository.py`, `backend/graph/workflow.py`, `backend/main.py`, `backend/services/bug_report_service.py`, `backend/agents/bug_reporting_agent.py`, `backend/services/execution_service.py`, `backend/services/project_configuration.py`, `backend/playwrightt/lib/execution-engine.ts`, `frontend/js/accessibility.js`, `backend/services/accessibility_scan_service.py`, `backend/playwrightt/lib/a11y-standalone-scan.ts`, `backend/services/accessibility_report_section.py`, `backend/templates/components/accessibility_section.html`, `backend/services/report_service.py`
- [x] Build it: `/develop AI accessibility testing agent`
  - [x] Thin thread: axe hook, storage, agent, execution API, and UI section, covering AC-1, AC-2, AC-3, AC-5, AC-8, AC-12, AC-15
  - [x] Project settings and AI guidance, covering AC-4, AC-8, AC-13
  - [x] Bugs, Jira, and element screenshots, covering AC-6, AC-7
  - [x] Batch and workspace paths (including workspace gate settings), plus the batch gate, covering AC-1, AC-2, AC-8, AC-9, AC-13
  - [x] Standalone scan (public pages first, then include login), plus reports, JUnit, and docs, covering AC-10, AC-11, AC-14
- [ ] Verify it: `/check verify AI accessibility testing agent`
- [ ] Test it: `/test AI accessibility testing agent`

### 12. Batch run identity · in-progress · from spec 0021
Give every run its own batch id instead of reusing `test_cycle_id`, so the accessibility batch gate and the batch report work on PostgreSQL, batches can belong to a real test cycle, and the batch picker shows real batches.
**Done when:** backend and workspace batches save a `batch_id` on both stores, a batch can start inside a real cycle, the gate (with `in_progress`) and the guarded batch HTML report read by `batch_id`, the UI groups by it, and old JSON runs are moved over once.
- [x] Design it (spec): `/architect accessibility gate batch identity`
- Spec: [0012](../specs/0012-batch-run-identity/index.md)
- Code: `backend/services/execution_service.py`, `backend/services/accessibility_service.py`, `backend/services/report_service.py`, `backend/repository/`, `backend/database/`, `backend/schemas/accessibility_dto.py`, `backend/main.py`, `backend/playwrightt/app/page.tsx`, `backend/playwrightt/lib/execution-engine.ts`, `frontend/js/api.js`, `frontend/js/app.js`, `frontend/index.html`
- [x] Build it: `/develop batch run identity`
  - [x] Thin thread: column, migration, both stores, backend batch, and gate by `batch_id`, covering AC-1, AC-6, AC-10, AC-11
  - [x] Batch start inside a cycle, the UI picker, and the guarded batch HTML report, covering AC-2, AC-8, AC-9
  - [x] Workspace batches: batch id, webhook, context reuse, and checks on incoming ids, covering AC-3, AC-4, AC-5
  - [x] Gate `in_progress`, the JSON backfill, and docs, covering AC-7, AC-10
  - [x] Report auth and the empty batch gate: Bearer fetch opened as a blob page, escaping, and `batch_running` / `batch_no_runs` answers, covering AC-6, AC-7, AC-8, AC-12, AC-13, AC-14
  - [x] Start a backend batch from the UI: "Run Selected on Backend" with shared script generation, the live observer with its report button, and the untracked stream answer, covering AC-9, AC-15, AC-16, AC-17
- [ ] Verify it: `/check verify batch run identity`
- [ ] Test it: `/test batch run identity`

### 13. Visual Regression Agent · done · from spec 0021
Screenshot the pages each test visits, compare them with approved baselines, let a person approve or reject changes, and give each run a visual release gate. A vision LLM triages changes for the reviewer.
**Done when:** runs on both runners capture visited pages for projects that turn it on, first captures become baselines, changes show a diff and an AI verdict, approve and reject update the baseline and the live gate, standalone checks and baseline revert work, and HTML, PDF, and JUnit reports carry the section.
- [x] Design it (spec): [0013](../specs/0013-visual-regression-agent/index.md)
- Code: `backend/agents/visual_regression_agent.py`, `backend/services/visual_*.py`, `backend/repository/*visual_repository.py`, `backend/playwrightt/lib/visual-*.ts`, `backend/main.py`, `frontend/js/visual.js`
- [x] Build it: slices 1 to 5 (capture, diff, review, gate, triage, standalone checks, reports, PostgreSQL)
- [x] Verify it: `/check verify visual regression agent`
- [x] Test it: `/test visual regression agent`

### 22. Script containment · done
Limit what a generated or hand written Playwright script can reach on the server: only the environment it needs, and one safety check before it runs or is saved. Step 1 of the security chain that ends with spec 0018.
**Done when:** neither runner passes API keys, the database URL or the webhook secret to a script, an unsafe script is refused at run, generation and save with its line and rule, and the built in scan templates still run.
- [x] Design it (spec): [0014](../specs/0014-script-containment/index.md)
- Code: `backend/services/script_environment.py`, `backend/services/script_safety.py`, `backend/playwrightt/lib/script-safety.js`, the Python and workspace runners
- [x] Build it: `/develop script containment`
  - [x] Minimal runner environment in Python and the workspace (AC-1, AC-2)
  - [x] One safety scanner with run time name checks, failing closed (AC-3 to AC-5)
  - [x] Enforcement at run, generation, healing and manual save, trusted scan templates (AC-6 to AC-9)
- [x] Verify it: `/check verify script containment`
- [x] Test it: `/test script containment`

### 14. Approval Enforcement · done · from spec 0015
Make human approval a condition for every run of a test case, and record who approved.
**Done when:** single, batch, chat and workspace runs refuse an unapproved test case, approving needs the approve permission and stores the approver with an audit entry, and a hand edit of an approved test case needs a new approval.
- [x] Design it (spec): [0015](../specs/0015-approval-enforcement/index.md)
- Code: `backend/services/approval_service.py`, `backend/services/project_service.py`, `backend/services/execution_service.py`, `backend/services/workflow_service.py`, `backend/services/chat_actions.py`, `backend/main.py`, `backend/playwrightt/lib/backend-auth.ts`, `backend/playwrightt/app/`, `frontend/js/app.js`, `frontend/js/components.js`
- [x] Build it
- [x] Verify it: `/check verify approval enforcement`
- [x] Test it

### 15. LLM Guardrails · done · from spec 0016
Keep personal data out of what the LLM provider and LangSmith receive, without changing what users see.
**Done when:** every LLM call masks personal data and vault values before sending, answers come back with the real values, LangSmith only holds placeholders, and the input checks refuse oversized prompts and strip hidden characters.
- [x] Design it (spec): [0016](../specs/0016-llm-guardrails/index.md)
- Code: `backend/services/llm_guardrails.py`, `backend/services/llm.py`, `backend/graph/workflow.py`, `backend/agents/knowledge_retrieval_agent.py`, `backend/services/langsmith_tracer.py`, `backend/config/settings.py`
- [x] Build it
- [x] Verify it: `/check verify llm guardrails`
- [x] Test it

### 16. AI Transparency · done · from spec 0017
Tell users when they talk to an AI and which content an AI wrote, and record which model and prompt wrote it.
**Done when:** the chat says it is an AI, AI-written items show a label with model, prompt and editor, Jira bugs and stories and the report say what AI wrote, and the provenance is stored.
- [x] Design it (spec): [0017](../specs/0017-ai-transparency/index.md)
- Code: `backend/services/ai_provenance.py`, `backend/models/ai_provenance.py`, the generating agents and services, `backend/services/project_service.py`, `frontend/js/components.js`, `frontend/js/chat.js`
- [x] Build it
- [x] Verify it: `/check verify ai transparency`
- [x] Test it

### 17. Compliance Documents · done · from spec 0018
Write down what the system is, its risk class, where data goes, which outside services get it, and how long it is kept, so a reviewer can check it against the EU AI Act. Step 5 after specs 0014 to 0017.
**Done when:** `docs/compliance/` holds a risk classification signed off by a person, a system description, a data flow, a provider list and a retention table with its gaps listed, and a test fails when the provider list or retention values drift from the code and settings.
- [x] Design it (spec): [0018](../specs/0018-compliance-documents/index.md)
- [x] Build it: `/develop compliance documents`
  - [x] Table parser, providers.md, and the LLM provider check (AC-5, AC-9, AC-12, AC-13)
  - [x] Network import and fetch scans, internal and target app rows, stray debug script removed (AC-5, AC-7, AC-8)
  - [x] retention.md with Gaps, defect cache constant, and the retention check (AC-6, AC-10)
  - [x] system-description.md with the agents check, data-flow.md, risk-classification.md, README (AC-1 to AC-4, AC-11)
- [x] Verify it: `/check verify compliance documents`
- [x] Test it: `/test compliance documents`

### 21. Golden dataset per project · done
Score each project's test cases against that project's own golden test cases, instead of the one hotel app PDF every project uses today. Surfaced by the golden dataset comparison fix on 2026-12-07.
**Done when:** a project can provide its own golden dataset, the Test Cases match column compares against it, a project without one shows `N/A`, and no project is scored against another project's data.
- Spec: [0023](../specs/0023-golden-dataset-per-project/index.md)
- Code: `backend/models/golden.py`, `backend/repository/golden_repository.py`, `backend/repository/postgres_golden_repository.py`, `backend/services/golden_dataset_service.py`, `backend/services/golden_scoring_service.py`, `backend/services/golden_scoring_jobs.py`, `backend/services/golden_extraction.py`, `backend/services/jira_service.py`, `backend/prompts/agents/golden_dataset/`, `backend/database/`, `backend/main.py`, `frontend/js/golden-dataset.js`, `frontend/js/components.js`, `frontend/js/api.js`, `frontend/js/app.js`, `frontend/index.html`, `frontend/css/styles.css`
- [x] Design it (spec): `/architect golden dataset per project`
- [x] Build it: `/develop golden dataset per project`
  - [x] CSV/XLSX upload to a judged score: store, permissions, preview and confirm, LLM judge, scoring job, column, hotel PDF removed (AC-1 to AC-5, AC-9 to AC-11, AC-15 to AC-21, AC-23, AC-25)
  - [x] Hand edits, CSV template, summary, promote to golden (AC-12, AC-13, AC-14, AC-22, AC-25)
  - [x] JSON, PDF, DOCX, and Jira import with LLM extraction (AC-6, AC-7, AC-8, AC-24)
  - [x] API and compliance docs (AC-26)
- [x] Verify it: `/check verify golden dataset per project`
- [x] Test it: `/test golden dataset per project`

## Platform reliability

### 18. SQLite Fallback Schema Sync · done
Bring an older `local_fallback.db` up to the current model when the app starts, so code that reads a full row stops failing or silently losing data (the audit bug fixed in `ce3d2f2`).
**Done when:** startup on the JSON provider adds every missing column and index to the existing SQLite tables after a backup, keeps all data, stops with a clear error on a column SQLite can't add, and a test fails when a new column or table would break that.
- [x] Design it (spec): [0019](../specs/0019-sqlite-fallback-schema-sync/index.md)
- Code: `backend/database/sqlite_schema_sync.py`, `backend/database/sqlite_schema_baseline.json`, `backend/main.py`, `backend/tests/test_sqlite_schema_sync.py`, `.gitignore`
- [x] Build it: `/develop sqlite fallback schema sync`
  - [x] Column pass with backup, explicit transaction and the SQLite judged addable check, wired into startup (AC-1, AC-3, AC-4, AC-5, AC-6, AC-8, AC-10)
  - [x] Index pass with the unique index skip (AC-2, AC-5)
  - [x] Baseline file, `--write-baseline`, and the lint tests (AC-7)
  - [x] Workaround comments point at spec 0019 (AC-9)
- [x] Verify it: `/check verify sqlite fallback schema sync`
- [x] Test it: `/test sqlite fallback schema sync`

### 19. Read Route Access Checks · done · from spec 0009
Require a login, the module's view permission and project access on every read route, so project data, run artifacts and reports are hidden from people outside the project. Follows spec 0009, which did the same for routes that change data.
**Done when:** every `GET` route answers 401 without a login or the workspace secret, a user outside a project gets 403 or 404 on its data, links, streams and the workspace page keep working, and the route audit fails on a new open read route.
- [x] Design it (spec): [0020](../specs/0020-read-route-access-checks/index.md)
- Code: `backend/main.py`, `backend/dependencies/auth_dependencies.py`, `backend/services/token_usage_service.py`, `backend/tests/test_route_audit.py`, `frontend-legacy/js/app.js`, `frontend-legacy/js/api.js`, `frontend/lib/playwright/execution-engine.ts`, `frontend/app/api/status/route.ts`, `docs/api.md`
- [x] Build it: `/develop read route access checks`
  - [x] Test cases list end to end: the check, the `GET` route audit, the workspace proxy route, grid tests (AC-1, AC-2, AC-8, AC-13, AC-14)
  - [x] Every other project scoped and record based read, the object repository reads, lists, dashboard totals and token usage (AC-2 to AC-6)
  - [x] Global reads and the workspace: settings, external tools, harvest settings, the proxy routes, the secret on workspace calls (AC-7, AC-8)
  - [x] Artifacts, streams and the main UI: cookie loads, checks before streaming, refresh before opening, stream reconnect, Stakeholder and settings views, empty `PENDING_GET` (AC-3, AC-4, AC-9 to AC-12, AC-14)
- [x] Verify it: `/check verify read route access checks` (spec 0020 accepted 2026-12-08)
- [x] Test it: `/test read route access checks`

### 23. One Database Session Per Request · done · from spec 0011 verify
Give each API request one shared database session, so a request never needs two pooled connections at once and the pool can't jam under the browser's startup burst (found 2026-12-08 while verifying spec 0011: the e2e suite hung at startup with every connection held by a request waiting for its second).
**Done when:** a request uses at most one connection through login, permission checks, the repository and every store, work outside a request uses short sessions, streams hold no connection, overload answers 503, a one connection pool test passes, and the two healing e2e specs pass three runs in a row.
- [x] Design it (spec): [0022](../specs/0022-database-session-per-request/index.md)
- Code: `backend/database/request_session.py` (tests in `backend/tests/test_request_session.py`), `backend/dependencies/auth_dependencies.py`, `backend/repository/postgres_project_repository.py`, the 16 `SessionLocal()` sites listed in the spec, `backend/services/llm_context.py`, `backend/main.py`, `backend/tests/`, `docs/api.md`
- [x] Build it: `/develop one database session per request`
  - [x] Request session path: the middleware and holder, `get_db`, the project repository, the 503 handler, streams and child work, and the one connection pool test (AC-1, AC-3 to AC-8, AC-10)
  - [x] Every store on the request session: the 16 `SessionLocal()` sites (plus the healing run and script heal stores and the heal report email lookup), the extended pool test on both providers, the e2e proof, and the 503 in `docs/api.md` (AC-2, AC-4, AC-8, AC-9, AC-10)
- [x] Verify it: `/check verify one database session per request`
- [x] Test it: `/test one database session per request`

## Frontend platform

### 24. Next.js frontend and workspace · in-progress
Move the whole user interface from the HTML and JavaScript served on port 8000 to one Next.js app on port 3000, and move the Playwright execution workspace out of `backend/playwrightt` into that same app. FastAPI keeps login, the database, the agents, and the other backend work.
**Done when:** every old view works as a React page on port 3000 with cookie login, every run path works from `frontend/`, running a script needs a login and a permission, approved visual baselines still apply, and the old UI is deleted with port 8000 redirecting to the new app.
- [x] Design it (spec): `/architect Next.js frontend and workspace`
- Spec: [nextjs-frontend](../specs/nextjs-frontend/index.md)
- Code: `frontend/`, `backend/services/workspace_paths.py`, `backend/services/playwright_runner.py`, `backend/services/report_service.py`, `backend/dependencies/auth_dependencies.py`, `backend/main.py`
- [x] Build it: `/develop Next.js frontend and workspace`
  - [x] Move the folders, guard the run routes, and set up the proxy and tests (tasks 1 to 3), covering AC-1 to AC-4, AC-7, AC-8, AC-15, AC-18, and AC-23
  - [x] Approve the design tokens, then build login, the shell, Projects, and Requirements end to end (tasks 4 and 5), covering AC-5, AC-6, AC-10, AC-12, AC-16, and AC-19 to AC-21
  - [x] Scenarios, test cases, review queues, golden dataset, workspace, executions, bugs, and reports (tasks 6, 6a, 7, and 8), covering AC-9, AC-11, AC-13 to AC-16, and AC-24 to AC-28
  - [x] Test Cases permission fixes: Generate test data on a row checks `Playwright.create`, and the two run buttons follow the rule for buttons that call more than one route (task 6b), covering AC-10
  - [x] Object repository, documents, Jira traceability, dashboards, token utilization, LangSmith, settings, and chat (tasks 9 to 12), covering AC-11 and AC-17
  - [x] Parity and access pass, then cutover (tasks 13 and 14), covering AC-1, AC-11, AC-21 to AC-23
- [ ] Verify it: `/check verify Next.js frontend and workspace`
- [ ] Test it: `/test Next.js frontend and workspace`

### 25. Dashboard activity feed · done
Both dashboards show a "who did what, when" timeline of the project's meaningful events (authoring, approvals, runs, scans, heals, Jira sync, bugs filed), read from `audit_logs` and refreshed every 30 seconds.
**Done when:** every catalog event writes one entry with a summary and actor, both dashboards show the feed with Load more and links, and a user sees only entries from projects they can open, on the JSON provider and PostgreSQL alike.
- [x] Design it (spec): `/architect dashboard activity feed`
- Spec: [dashboard-activity-feed](../specs/dashboard-activity-feed/index.md)
- Code: `backend/services/audit_service.py`, `backend/services/activity_feed.py`, `backend/database/db_models.py`, `backend/database/alembic/`, `backend/main.py`, `backend/services/execution_service.py`, `backend/services/workflow_service.py`, `backend/services/bug_report_service.py`, `backend/services/chat_actions.py`, `frontend/components/dashboard/`, `frontend/lib/api/activity.ts`, `frontend/e2e/activity-feed.spec.ts`, `docs/features/activity-feed.md`
- [x] Build it: `/develop dashboard activity feed`
  - [x] Thread: schema, write path, project feed route, and the project dashboard card with run finish entries (task 1), covering AC-1, AC-3, AC-6 to AC-13
  - [x] Every event: runs and batches, authoring, approvals, and quality events (tasks 2 to 5), covering AC-4 and AC-5
  - [x] All projects feed and card (task 6), covering AC-2 and AC-9
  - [x] Browser test and docs (task 7), covering AC-1, AC-2, and AC-14
- [x] Verify it: `/check verify dashboard activity feed` (2026-12-22: verified on the JSON provider; PostgreSQL skipped by the engineer)
- [ ] Test it: `/test dashboard activity feed` (skipped by the engineer, 2026-12-22)

## Hosting and storage

### 26. Supabase database and run file storage · done
Move the app from local PostgreSQL to Supabase, starting with empty tables, and store every run file (screenshots, videos, traces, visual and accessibility images, reports) in private Supabase Storage for 7 days.
**Done when:** the app runs on Supabase with its schema under Alembic, files from every run path upload in the background and open through the app with today's access checks, files are deleted at 7 days or earlier when space runs out, active visual baselines are kept, expired runs say so, and automated tests never reach Supabase.
- [x] Design it (spec): `/architect supabase database and storage`
- Spec: [0026](../specs/0026-supabase-database-and-storage/index.md)
- Code: `backend/database/db.py`, `backend/database/alembic/`, `backend/services/artifact_manager.py`, `backend/services/report_service.py`, `backend/services/visual_regression_service.py`, `backend/services/accessibility_service.py`, `backend/services/bug_report_service.py`, `backend/main.py`, `backend/tests/conftest.py`, `frontend/app/api/artifacts/`, `frontend/components/evidence.tsx`, `frontend/components/settings/`, `docs/compliance/`
- [x] Build it: `/develop supabase database and run file storage`
  - [x] Keep tests local, then switch the database: connection helper, schema check, backup command, and cutover (tasks 1 to 4), covering AC-1 to AC-6, AC-20, and AC-21
  - [x] Screenshots end to end: capture, upload, reading, expiry, and the removed message (task 5), covering AC-7 to AC-10, AC-13, AC-16, and AC-22
  - [x] Videos, traces, reports, visual images, baselines, and accessibility shots (tasks 6 and 7), covering AC-7, AC-10, AC-14, and AC-17
  - [x] Retries, local cleanup, the space limit, deletions, and bug and Jira evidence (task 8), covering AC-11, AC-12, AC-15, AC-16, and AC-18
  - [x] Storage card and documents (tasks 9 and 10), covering AC-19 and AC-23
- [x] Verify it: `/check verify supabase database and run file storage`
- [x] Test it: `/test supabase database and run file storage`

## Deferred

- Safe handling of the development accounts with known passwords before the app is reachable from other machines (from spec 0026)
- Scheduled backups of the Supabase database, or the Pro plan (from spec 0026)
- Server certificate check on the Supabase connection, and cleanup of RAGFlow datasets left by old projects (from spec 0026)
- SQLite fallback handling for renamed, retyped or dropped columns, or a reset command (from spec 0019)
- Cleanup of old `local_fallback.db.bak-` backups (from spec 0019)
- Wrap the final `create_all` retry failure in `SchemaSyncError` with a clearer message (from spec 0019)
- Move the one scoring run per project guard into the database if the backend runs several workers (from spec 0023)
- Score golden matches automatically after test case generation, once the token cost of a run is measured (from spec 0023)

- Retention limits for executions, run artifacts and screenshots, token usage, and uploaded knowledge files (from spec 0018 gaps)
- Region and DPA columns in the provider list (from spec 0018)
- AI label in the Next.js workspace script editor, and a stored model for accessibility and visual results (from spec 0017)
- Name and address detection in LLM prompts, and masking of screenshots sent for visual triage (from spec 0016)

- A second person rule, so nobody approves their own work (from spec 0015)
- A unique constraint on `role_permissions` (role, permission); the service already stores a repeated ID once (from the admin write fixes, 2026-12-07)
- A one time cleanup of memberships and live placeholder `projects` rows left by projects deleted before `release_deleted_project` (from the admin write fixes, 2026-12-07)

- Accessibility keyboard and focus walk, Phase 2 (from spec 0021)
- Visual regression tablet and mobile viewports, bug drafts from rejected changes, and baseline retention (from spec 0013)
- Accessibility SARIF export, scheduled scans, and change aware page selection (from spec 0021)
- Permission checks on the batch stream and execution read routes (from spec 0012)
- Login and project access on all 33 FastAPI read routes that are open today, after the Next.js cutover. This includes the spec 0012 item above (from spec 0014)
- One run page for backend and workspace runs (from spec 0014)
- A batches table with the planned case count, so workspace batches can report `in_progress` (from spec 0012)

- Chat assistant keyboard and screen reader support (from spec 0005)
- Shared chat locks and rate limits for running more than one worker (from spec 0005)
- Running summary of older chat turns for long threads (from spec 0005)
- Groundedness score on the test case detail view (from spec 0006)
- pgvector retriever for running without RAGFlow (from spec 0006)
- Persistent indexing queue and support for more than one server process (from spec 0006)
- Aria snapshot and live inspect evidence for self healing (from spec 0011)
- Self healing on the batch and webhook execution paths (from spec 0011)
- Merge a healed element with an existing duplicate element (from spec 0011)
- A signed in local read, so test data can use content behind a login (from spec 0025)
- TinyBrowser, if bot protection becomes a real cause of failed recordings (from spec 0025)
- Steps that check a message goes away (from spec 0025)
- Vanished messages inside iframes and shadow DOM (from spec 0025)
- The private address rule for trial runs and normal executions in the Node runner (from spec 0025)
- Typing key by key in scripts from `playwright_agent` and the grounded script service, if they fail on key press checks (from spec 0025)
- Checks of read only values longer than 200 characters, and of read only `select` elements (from spec 0025)
- A manual "Run analysis again" action for fallback analyses (from spec 0024)
- A backfill that analyses recent runs saved before analysis status existed (from spec 0024)
- Jira finish sync for workspace (UI) runs, which have never had it (from spec 0024)

- A retention limit for `audit_logs`, which now grows with every run (from spec dashboard-activity-feed)
- Category filter chips on the activity feed (from spec dashboard-activity-feed)

## Legend

**Feature lifecycle:** `planned` means the feature is queued, `existing` means it predates this workflow, `in-progress` means work is underway, `done` means this workflow built and verified it, and `dropped` means it is no longer active but remains recorded.

**Needs a decision:** Run `/architect` when the feature needs a load bearing decision. This feature needs a spec because URL validation, database constraints, API behavior, and project readiness must remain consistent across existing frontend and backend paths.

**Next step:** The first unticked box is the next recommended action.
