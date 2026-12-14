# Changelog

All notable changes to the Agentic AI Automation Platform are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **Delete a project**: Master Settings, **Project Settings** has a **Delete project** section for roles with `Projects.delete`. It asks for the project's name first. Deleting now also removes the project's saved login from the vault and writes an audit entry.
- **Token Utilization, cost by period**: the page shows the cost, tokens and calls of today, yesterday, this and last week, and this and last month, whatever date range is chosen (`GET /api/v1/token-usage/periods`).
- **Video per test case**: runs no longer record video by default. Turn on **Record video** in a test case's details to save a video of each of its runs, passed or failed, on the backend, in batches, and in the workspace.
  - Alembic migration `c5d8f2a1b746` adds `record_video` to test cases, off for existing ones too.
- **Compliance documents** (spec 0018): `docs/compliance/` says what the system is, its proposed EU AI Act risk class (limited risk, awaiting sign off), where data goes, which outside services receive it, and how long data is kept, with the stores that have no deletion yet.
  - `backend/tests/test_compliance_docs.py` fails when a new outbound client, LLM provider, retention limit or workflow node is not reflected in those documents.
  - Removed the stray `backend/_debug_test_case.py` script.
- **AI transparency** (spec 0017): users can tell what an AI wrote, and which model and prompt wrote it.
  - The chat is titled "AI Assistant" and always says "AI can make mistakes. Check important results."
  - Scenarios, test cases, scripts, bug drafts, failure analysis and script repairs show an "AI" label with the model, prompt version and time on hover, and "edited by <name>" after a hand edit.
  - Jira bugs say whether AI drafted them and whether a person reviewed them; Jira stories say AI generated the scenario. Reports say when AI rewrote the step text.
  - Alembic migration `f2b7d4a9c613` adds `ai_provenance` to scenarios, test cases, executions and script heals.
- **LLM guardrails** (spec 0016): personal data no longer leaves the server in LLM prompts or LangSmith traces.
  - Every `LLMService` call replaces emails, phone numbers, card numbers, IBANs, public IP addresses and the project's vault username and password with placeholders such as `<EMAIL_1>`, and puts the real values back in answers, structured results, chat text and chat tool calls.
  - LangSmith agent spans and per call traces hold placeholders only. A call that masked something logs and traces the counts per type, never the values.
  - Invisible characters that can hide instructions are removed from prompts, and prompts over 500,000 characters are refused.
  - On by default. `LLM_PII_MASKING`, `LLM_PII_ALLOWED_EMAIL_DOMAINS` and `LLM_MAX_PROMPT_CHARS` change it.
- **Approval enforcement** (spec 0015): no test case runs until a person approved it. This covers single, batch, chat and workspace runs, which answer `409 APPROVAL_REQUIRED`.
  - Approving and rejecting needs the `approve` permission. Tester does not have it by default.
  - The approver's name and the time are stored and shown, and each decision writes an audit entry.
  - A hand edit of an approved test case's steps, preconditions, expected result, test data, or script sends it back to review.
  - The 20 test cases of a test data run wait for review instead of approving themselves.
  - Test cases approved earlier stay approved and show no approver.
- **Visual Regression Agent** (spec 0013, guide: `docs/features/visual-regression-agent.md`): screenshots the pages each test visits and compares them with approved baselines.
  - Off by default, turned on per project. Each run captures every visited page at 1280×800 after the test, on the Python runner and the workspace engine, reusing the accessibility URL recorder. Project mask selectors blank out dynamic or sensitive elements.
  - A page's first capture becomes its baseline. Later captures go through a deterministic pixel diff and come out `unchanged` or `changed`, with a diff image.
  - A vision LLM (`analysis` role) labels changed pages as a likely bug, an intended change, or noise. The label is a hint only.
  - Review in execution details (side by side, diff, and slider views): approve makes the capture the next baseline version, reject keeps the baseline. Baselines can be reverted from the project dashboard.
  - Release gate computed on read, so CI can poll again after a review: `GET /api/v1/projects/{id}/visual/gate`.
  - Standalone **Run visual check** on the project dashboard, with the same page checklist and optional login as the accessibility scan.
  - HTML and PDF reports gain a Visual Regression section with diff thumbnails, and JUnit files gain a `testsuite name="visual"`.
  - `LLMService.structured_generate` accepts `images` for vision calls.
  - Alembic migration `a3e7c1f9d052` adds `visual_reports`, `visual_baselines`, and the project's visual settings.
- **Batch run identity** (spec 0012): every run of a batch now carries its own `batch_id`, separate from `test_cycle_id`, so a run can belong to a batch, a real test cycle, both, or neither.
  - **Run Selected on Backend** in the test cases view generates any missing scripts, starts a backend batch in the selected test cycle, and opens a live observer that links to the batch report when it finishes.
  - `POST /api/v1/projects/{id}/batches/execute` takes an optional `?test_cycle_id=` and returns the `batch_id`. `GET .../batches/{batch_id}/html` builds the batch report, and `GET .../batches/{batch_id}/stream` streams the batch's events.
  - Workspace batches send one `batch_id` per batch run and no longer invent a test cycle id. The batch picker and the accessibility batch gate group runs by `batch_id`, and the gate reports `in_progress` while a backend batch is still running.
  - Existing JSON runs whose `test_cycle_id` matched no cycle are moved to `batch_id` once. Alembic migration `c2a8f5e17b49` adds `executions.batch_id` and its index.
- **Accessibility Agent** (spec 0021, guide: `docs/features/accessibility-agent.md`): checks pages against WCAG 2.2 AA with axe-core, explains each problem with AI, and gives each run a release gate.
  - Every test run scans the pages it visits, on the Python runner and the workspace engine, without slowing the test. A scan failure never changes a run's result.
  - Findings are merged by rule and element, redacted, and explained by one `analysis` LLM call, with axe's text as the fallback.
  - Release gate (`PASS`, `WARN`, `BLOCKED`, `NOT_SCANNED`) per run and per batch: `GET /api/v1/projects/{id}/accessibility/gate`, readable by CI with the workspace secret.
  - Project settings `a11y_enabled`, `a11y_gate_mode`, and `a11y_block_severity`, copied into each run's snapshot.
  - Serious findings become deduplicated **Accessibility Issue** bug drafts with element screenshots and Jira labels.
  - Standalone scans from the project dashboard (**Run accessibility scan**), with a page checklist, custom paths, and an optional login for safe test environments: `POST /api/v1/projects/{id}/accessibility/scans`, `GET .../accessibility/scan-pages`, `GET .../accessibility/reports[/{report_id}]`.
  - HTML and PDF reports (both engines) gain an Accessibility section, and JUnit files gain a `testsuite name="accessibility"`. The professional engine's JUnit root is now `testsuites`.
  - Alembic migrations `e5a9c2d4b711`, `a7d3e9b1c540`, `f1c7b3e8d204`, and `b8e2d6f4a913` (one active standalone scan per project).
- **Bug Reporting Agent**: replaces DefectManagementAgent. Every Product Bug failure gets a structured bug report draft, which a person reviews before it goes to Jira.
  - New `BugReportService` drafts the report from all triage evidence: steps, expected and actual results, severity, priority, evidence and environment. Text is redacted against vault credentials and test data, and drafting falls back to a deterministic draft when the LLM fails.
  - A repeat failure with the same error signature adds an occurrence instead of a new draft.
  - On submit, the service searches Jira for a duplicate by signature label and by LLM-chosen search terms, using JQL it builds itself. It then comments on the duplicate, or creates a Bug, attaches the screenshot and trace, and links the bug to the Story.
  - Optional per-project auto-submit above a confidence threshold (`bug_auto_submit`, `bug_auto_submit_min_confidence`).
  - Batch and webhook runs draft reports too (`ExecutionService._triage`).
  - New routes under `/api/v1/projects/{id}/bug-reports` and `POST .../executions/{id}/bug-report`. The Jira webhook marks resolved reports.
  - New **Bug Reports** view, and a **Report bug** / **View bug report** button in the triage modal.
  - Alembic migration `c3f8a1d7e925`: the `bug_reports` table, `executions.bug_report_id`, and the project auto-submit columns.
- **Log analyser upgrade (ExecutionAnalysisAgent)**: failure triage now reads real run evidence instead of only the error message.
  - New `LogEvidenceCollector` reads these from the run's artifacts, redacted and size-capped:
    - `report.json`: full error, stack, snippet, stdout/stderr
    - `trace.zip`: test steps, failing step, console errors, failed network calls
    - `error-context.md`: page snapshot
  - New `run_history`: flaky detection from the test's last 10 runs (outcome flips, repeated error signatures, `flaky_score`).
  - New `LogAnalysisService` shared by the agent, batch runs and workspace webhook runs, so every failed run is triaged.
  - New `ExecutionResult` fields: `failing_step`, `evidence`, `confidence`, `flaky_score`, `frontend_error_detected`, `frontend_error_details`, `run_history_summary`.
  - Triage modal and execution report show failing step, confidence, flaky score and quoted evidence. The execution table shows a "flaky" chip.
  - Alembic migration `b7e2c4f91a30`.

### Changed
- Token Utilization: "Usage over time" has a **Monthly** interval, which replaces **Automatic**.
- `sync_execution_finished` no longer creates a Jira bug for every failed run, including flaky and environment failures. Bugs are filed only from reviewed bug reports.
- The `sync_bug` operation goes through `BugReportService`.

### Fixed
- Token Utilization no longer hides earlier usage: **Today** is not remembered for the next visit, hourly bars over several days show their date, and days, weeks, months and the budget month start at midnight in the user's time zone instead of UTC.
- `migrate_to_postgres` copies the token usage history of the JSON provider.
- PostgreSQL now stores `trace_analysis` and `screenshot_findings`, and the execution list returns `timeline` and `screenshots`.
- The execution detail endpoint returns triage fields, so the report's "AI Execution Triaging Findings" panel is no longer always empty.
- The analysis LLM response no longer drops `frontend_error_detected` / `frontend_error_details`.

## [1.3.0] - 2026-07-30

### Added
- **LangSmith Tracing Integration**: Complete observability for all agent executions
  - Unified hierarchical trace showing all agents in one view
  - Automatic LLM call tracing with prompts, completions, and token usage
  - Environment variable configuration in `backend/graph/workflow.py`
  - Test script `test_all_agents_trace.py` for verification
  - Dashboard access at https://smith.langchain.com
  - See [docs/features/langsmith-tracing.md](docs/features/langsmith-tracing.md)

- **Jira HTML Report Attachments**: Execution reports attached to bug tickets
  - HTML reports automatically uploaded to JIRA defect tickets
  - Enhanced traceability with screenshots + full execution report
  - Graceful error handling if report unavailable
  - Modified `backend/agents/jira_sync_agent.py` (lines 314-323)
  - Filename format: `execution_report_{execution_id}.html`

### Changed
- **Documentation Reorganization**: Moved all markdown files to organized `docs/` structure
  - Created subdirectories: `features/`, `guides/`, `implementation-reports/`
  - Added comprehensive `docs/README.md` index
  - Updated architecture documentation with v1.3.0 features
  - Cleaned up project root directory

### Fixed
- LangSmith environment variables now properly exported to `os.environ`
- Test script field errors corrected (Scenario `requirement_id`, TestCase `evaluation_reason`)

## [1.2.0] - 2026-07-15

### Added
- **Professional Report Engine**: Enhanced HTML report generation
  - Modern responsive design with Chart.js visualizations
  - Pass/fail metrics and execution timeline
  - Screenshot gallery and execution details
  - See [docs/features/professional-reporting.md](docs/features/professional-reporting.md)

- **Enhanced Analytics Dashboard**: Improved metrics and visualizations
  - Real-time execution status tracking
  - Pass rate trends and coverage analysis
  - Priority distribution charts

### Changed
- Report generation logic centralized in `ReportAgent`
- Improved artifact management for screenshots and traces

## [1.1.0] - 2026-06-30

### Added
- **Naming Convention System**: Standardized User Story and Test Case IDs
  - Format: `US{sequence:02d}` for User Stories
  - Format: `US{sequence:02d}-TC{test_case_sequence:02d}` for Test Cases
  - Automatic ID generation and sequencing
  - See [docs/features/naming-convention.md](docs/features/naming-convention.md)

- **Filtering Improvements**: US/TC filtering in UI and API
  - Filter by status, priority, execution result
  - Search by ID or title
  - See [docs/features/filtering.md](docs/features/filtering.md)

- **Locator Fallback Strategy**: Hierarchical locator resolution (spec only)
  - Priority-based fallback chain
  - Multiple locator strategy support
  - See [docs/features/locator-fallback.md](docs/features/locator-fallback.md)

### Changed
- UI navigation restructured for better user experience
- Test case table enhanced with sortable columns

## [1.0.0] - 2026-06-01

### Initial Release
- **Multi-Agent LangGraph Pipeline**: 16 specialized agents
  - SupervisorAgent, ScenarioAgent, TestCaseAgent, EvaluationAgent
  - PlaywrightAgent, ExecutionAgent, ExecutionAnalysisAgent
  - DefectManagementAgent, ReportAgent, JiraSyncAgent
  - RequirementAnalystAgent, BacklogCreationAgent, QAStoryAnalyzerAgent
  - HumanApprovalAgent, FeatureInventoryAgent, AutomationOrchestratorAgent

- **Multi-Provider LLM Support**: OpenAI, Ollama, Anthropic, Gemini, Groq via LiteLLM

- **Requirement Ingestion**: Parse PDF, DOCX, XLSX, CSV; import JIRA stories

- **AI Test Generation**:
  - Scenario generation from requirements
  - Detailed test case creation
  - Playwright TypeScript script generation

- **Quality Evaluation**:
  - Duplicate detection using Jaccard similarity
  - Relevance scoring and confidence ranking

- **Human Review Gates**: Approve/reject scenarios and test cases

- **Test Execution**: Playwright test runner with real-time logs, screenshots, videos

- **Execution Analysis**: Root cause analysis, flakiness detection, failure categorization

- **JIRA Integration**:
  - Sync scenarios as Stories
  - Raise Bugs from failures
  - Bi-directional status sync

- **Dashboard Analytics**: Pass rates, coverage trends, defect tracking

- **RBAC**: Admin, Manager, Engineer, Viewer roles

- **Encrypted Vault**: Secure credential storage

- **RAG Support**: Optional RAGFlow/Chroma knowledge base

- **Audit Logging**: Complete mutation tracking

---

## Version History Summary

| Version | Release Date | Key Features |
|---------|--------------|--------------|
| **1.3.0** | 2026-07-30 | LangSmith tracing, Jira report attachments, docs reorganization |
| **1.2.0** | 2026-07-15 | Professional reporting engine, enhanced analytics |
| **1.1.0** | 2026-06-30 | Naming conventions, filtering, locator fallback spec |
| **1.0.0** | 2026-06-01 | Initial release with core multi-agent pipeline |

---

## Upgrade Notes

### 1.2.0 → 1.3.0
- **LangSmith Configuration**: Add to `.env`:
  ```env
  LANGSMITH_TRACING=true
  LANGSMITH_API_KEY=<your_api_key>
  LANGSMITH_ENDPOINT=https://api.smith.langchain.com
  LANGSMITH_PROJECT=My Project
  ```
- No database migrations required
- No breaking API changes
- Documentation moved to `docs/` directory (update internal links if needed)

### 1.1.0 → 1.2.0
- Report generation improved, no configuration changes needed
- Artifact storage structure unchanged

### 1.0.0 → 1.1.0
- Naming convention migration script provided for existing data
- UI routes updated for better navigation

---

## Future Roadmap

### Planned for 1.4.0
- [ ] Locator fallback integration (currently spec-only)
- [ ] Advanced flakiness detection with ML
- [ ] Multi-browser execution support (Firefox, Safari)
- [ ] Test data management enhancements

### Under Consideration
- [ ] Visual regression testing integration
- [ ] Performance testing capabilities
- [ ] API test generation
- [ ] Mobile testing support (Appium integration)
- [ ] Enhanced RAG with semantic search
- [ ] Real-time collaborative test authoring

---

## Contributing

For contribution guidelines, see [CONTRIBUTING.md](CONTRIBUTING.md) (TBD).

## Support

For issues, questions, or feature requests, contact the development team or open an issue in the repository.
