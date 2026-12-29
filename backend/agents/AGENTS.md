# Agents

## Overview

You are in the workflow agent area when you change how requirements become scenarios, test cases, scripts, results, or reports. This area owns the 23 agent modules in `backend/agents/` (22 `BaseAgent` agents, with `QAAutomationOrchestratorAgent` unused, plus the plain function script recorder in `script_generator_agent.py`) and their prompts in `backend/prompts/agents/`. You may start with `backend/graph/workflow.py` to see the order, then open the one agent you need.

## Key files

| File | Owns |
|---|---|
| `backend/agents/base.py` | Base contract for every agent |
| `backend/agents/supervisor_agent.py` | Routing choice for the next node |
| `backend/agents/requirement_analyst_agent.py` | Requirement enrichment from raw text |
| `backend/agents/scenario_agent.py` | Scenario creation from requirements |
| `backend/agents/test_case_agent.py` | Test case detail from approved scenarios |
| `backend/agents/evaluation_agent.py` | Duplicate and relevance checks for test cases |
| `backend/agents/human_approval_agent.py` | Approval gates for scenarios and test cases |
| `backend/agents/playwright_agent.py` | Script creation for UI and API paths, and in place script repair (`state.repair_source_script`) |
| `backend/agents/execution_agent.py` | Browser run and result capture |
| `backend/agents/execution_analysis_agent.py` | Log analyser: triages every failed result through `LogAnalysisService` |
| `backend/agents/bug_reporting_agent.py` | Bug report drafts for Product Bug failures (logic in `BugReportService`) |
| `backend/agents/accessibility_agent.py` | One accessibility report per run (logic in `AccessibilityService`); never raises or changes a run's result |
| `backend/agents/visual_regression_agent.py` | One visual regression report per run (logic in `VisualRegressionService`); never raises or changes a run's result |
| `backend/agents/knowledge_retrieval_agent.py` | Searches and grades project knowledge before an LLM agent runs (spec 0006); any problem ends as `skipped`, never a failed workflow |
| `backend/agents/report_agent.py` | Execution reports in JSON and JUnit form |
| `backend/agents/self_healing_agent.py` | Verifies locator heals, repairs automation issue scripts, reruns failed test cases, and queues the summary for the weekly digest email when it finishes. Runs only on the backend run of one test case (**Run with self healing** or chat), never on workspace or batch runs |
| `backend/agents/test_data_agent.py` | Row by row test data for each test case |
| `backend/agents/application_reconnaissance_agent.py` | Live, sanitized DOM inspection of the project target URL for grounded scripts |
| `backend/agents/script_generator_agent.py` | Live browser recording of test steps into scripts and templates. Plain functions, not a `BaseAgent`. The model picks an element by reference (`e12`) and code writes the locator; never let it write a selector, and never add `.first` (spec 0025). A check of a message that has gone joins the trace directly after its action, not at the end, so count what a step did with its own counters, never by slicing the trace. A text `fill` is typed key by key (`clear()` then `pressSequentially`), decided once in `execute_live_playwright_action` and stored as `typed` on the trace entry; `playwright_line` reads `typed` and `read_only` from the entry and never works them out again. Every `fill` marks its field as typed into, in the page and in `_ElementList.typed`, for the whole recording, so the field is never listed as `prefilled` again; pass those marks to every `extract_page` and `execute_live_playwright_action` call |
| `backend/prompts/agents/` | Prompt text for each agent, one folder per agent |

## Conventions

* You may read only the fields your agent needs from `WorkflowState` and update only your owned fields, then return the state
* You may validate preconditions first and raise `ValueError` when input is missing, so failures stay clear and early
* You may log start and completion to `state.logs`, so runs stay easy to trace
* Set `display_name` and describe each meaningful step with `self.report(state, message, ai=False)`, which also feeds the "What the agents are doing" panel. Use counts, scores, and titles (`self.case_title`), never credentials, test data values, record ids, or raw exception text. Pass `ai=True` only after a successful LLM call
* You may keep prompt text in `backend/prompts/agents/` separate from logic, so wording changes stay small and safe
* You may route through `SupervisorAgent` and `backend/graph/workflow.py` instead of calling the next agent directly, so order stays in one place
* You may keep project URL, framework, and credentials as project data from the repository and vault, never as fixed values in prompts
* Wrap a step whose LLM output is stored in `collect_provenance()` from `backend/services/ai_provenance.py`, with the prompt loading inside it, then `stamp(item, "<key>", record.result())` (spec 0017). A rule based result stamps `None`, which drops an older AI label

## Gotchas

* Generators refine their output through `QualityRefinementService` before returning it (spec 0028). Inject `refiner=` and `feedback=` in tests; refinement only changes content fields and never sets an approval. A new generator of reviewed content gets an adapter in `backend/services/quality_refinement/adapters.py`.

* You may find `HumanApprovalAgent` used twice, once after scenarios and once after evaluation, with auto approval when human review is off
* You may find `TestDataAgent` and `ApplicationReconnaissanceAgent` are not graph nodes. `WorkflowService` runs `TestDataAgent`, and `WorkflowService`, `GroundedPlaywrightScriptService`, and object repository scans run reconnaissance
* You may find `EvaluationAgent` marks duplicates by word overlap and low relevance items for review, then sorts the rest by confidence
* You may find `PlaywrightAgent` picks Playwright, Selenium, or Cucumber from the project and test case framework. `QAAutomationOrchestratorAgent` exists, but nothing calls it
* You may find `docs/agents.md` holds the full per agent reference, while this file stays the short local guide you can trust first

## Related specs

* [0001 project specific testing](../../docs/specs/0001-project-specific-testing/index.md)
* [0002 project creation target URL](../../docs/specs/0002-project-creation-target-url/index.md)
* [0010 bug reporting agent](../../docs/specs/0010-bug-reporting-agent/index.md)
* [0011 self healing locators and script repair](../../docs/specs/0011-self-healing-locators/index.md)
* [0017 AI transparency](../../docs/specs/0017-ai-transparency/index.md)

_Drafted by /audit from the repo, worth a quick human pass. Edit freely: once a line stops matching this draft, later runs treat it as curated and will flag rather than overwrite it._
