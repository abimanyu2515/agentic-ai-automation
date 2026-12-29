# Agents

The platform has **23 agent modules** in `backend/agents/`: 22 classes that extend `BaseAgent`, plus the script recorder in `script_generator_agent.py`, which is built from plain functions. 19 of the `BaseAgent` agents are nodes of the LangGraph `StateGraph` in `backend/graph/workflow.py` (the graph registers 23 nodes in all: `HumanApprovalAgent` runs twice, and `KnowledgeRetrievalAgent` runs once per retrieval stage). `TestDataAgent` and `ApplicationReconnaissanceAgent` run from services instead, and nothing calls `QAAutomationOrchestratorAgent` yet, so 21 `BaseAgent` agents are active. Not every agent uses an LLM. Each `BaseAgent` agent follows a strict contract: read from `WorkflowState`, process, write only its designated fields, return the updated state. The script recorder does not use that contract; it runs from `PlaywrightAgent` and `WorkflowService`.

---

## Base Contract

```python
class BaseAgent(ABC):
    name: str
    display_name: str | None = None  # name shown in the live activity panel

    def report(self, state: WorkflowState, message: str, ai: bool = False) -> None: ...
    def run(self, state: WorkflowState) -> WorkflowState: ...
```

All agents:
- MUST validate preconditions before processing
- MUST log start/completion to `state.logs`
- SHOULD only modify fields within their responsibility domain
- MUST NOT modify other agents' output fields
- RAISE `ValueError` if preconditions are not met

---

## AI Labels and Provenance

Spec 0017. Content an agent writes with an LLM is stored with `ai_provenance`: the model that answered (after any 429 failover), its role, the prompt versions (`<prompt name>@<first 8 hex of sha256>`), and the time. Scenarios use the key `content`; test cases use `steps` (TestCaseAgent), `test_data` (TestDataAgent) and `script` (PlaywrightAgent, the script recorder and script repair); executions use `analysis` (ExecutionAnalysisAgent through the log analyser); bug reports use `draft` (BugReportingAgent). A rule based result has no provenance and no AI label. A person's edit keeps the label and adds `edited_by` and `edited_at`.

---

## Quality Refinement Before Review

Spec 0028. ScenarioAgent, TestCaseAgent (inside each parallel batch), PlaywrightAgent (`_generate_script`), and the bug report drafter in `BugReportService` hand their output to `QualityRefinementService` (`backend/services/quality_refinement/`) before they return it. One batched judge call on the `analysis` role scores every item from 0 to 100 against the artifact's rubric and lists its gaps. Each item below `refinement.target_score` (95) gets a refine call on the generator's own role, and only refined items are scored again. A refined version is kept only when it passes the artifact's checks and scores at least `min_gain` more. The loop stops at the target, at no gain, at `max_iterations` (3), at the time budget (240 seconds), or on an error, and never fails generation.

The kept version's AI label names the refine call that wrote it. The item stores a `quality_report` (a script `script_quality_report`) with the initial score, each round, the final score, the stop reason, and the remaining gaps. Refinement never sets an approval: every item still goes to the same human review. Script repairs are not refined. A script recorded against the live page (the Generate Script button on a Playwright project with a target URL) is refined only when it passed its trial run, and a rewrite is kept only when it scores higher and passes a trial run of its own, so the saved script is always one that worked on the live site. A recording that did not pass is only scored. A script a person edits gets a new score after the save; it is never rewritten. The activity panel shows one line per call, such as "Quality check of 6 test case(s): avg 78 → 94 · 4 refined".

Reviewer decisions, reasons, and edits are stored per project (`GenerationFeedbackService`). The newest ones with a reason or an edit go into the generator and refine prompts in a `<reviewer_feedback>` block, never into the judge prompt.

---

## Personal Data in LLM Calls

Agents never mask anything themselves. Every LLM call goes through `LLMService`, which runs `PromptGuard` from `backend/services/llm_guardrails.py` (spec 0016). Emails, phone numbers, card numbers, IBANs, public IP addresses and the project's vault username and password become placeholders such as `<EMAIL_1>` before the prompt leaves the server, and the answer gets the real values back. An agent therefore sees real values in its results, and a prompt may tell the model to copy a placeholder as written. The agent spans in LangSmith are masked one way: they keep the placeholders.

---

## Live Agent Activity

The "What the agents are doing" panel shows what each agent is working on: its name, the time, one sentence with real numbers, and a ✦ when the step came from an LLM. It is open while agents run and folds when they finish; click its header to see the steps again. It stays open when the work stopped with an error. The logic is in `backend/services/agent_activity.py`.

- `self.report(state, message, ai=False)` logs a step and shows it in the panel. `record_activity(agent, message, ai)` only shows it, for code without a `WorkflowState` or when the log line holds an id.
- Both do nothing when no panel is listening, and a failing panel never fails the agent.
- **Never put credentials, test data values, record ids, or raw exception text in a message.** Use counts, scores, thresholds, seconds, and titles. `self.case_title(state, id)` turns a test case id into its title.
- Pass `ai=True` only when the LLM call succeeded. A fallback result gets no ✦. Never add an LLM call just to write a message.
- Steps where nothing happened stay out, such as a scan that is switched off.

| Panel name | Source |
|---|---|
| Requirement Importer | Requirement import routes (`backend/main.py`) |
| Requirement Analyst | `RequirementAnalystAgent` |
| Feature Mapper | `FeatureInventoryAgent` |
| Knowledge Retriever | `KnowledgeRetrievalAgent` |
| Backlog Planner | `BacklogCreationAgent` |
| QA Strategist | `QAStoryAnalyzerAgent` |
| Scenario Designer | `ScenarioAgent` |
| Test Case Designer | `TestCaseAgent` |
| Evaluator | `EvaluationAgent` |
| Test Data Generator | `TestDataAgent`, `WorkflowService` |
| Application Inspector | `ApplicationReconnaissanceAgent` |
| Script Recorder | `backend/agents/script_generator_agent.py` |
| Script Writer | `PlaywrightAgent` |
| Script Validator | `WorkflowService`, `GroundedPlaywrightScriptService` |
| Test Runner | `ExecutionAgent`, `BatchQueueManager` retries |
| Failure Analyst | `ExecutionAnalysisAgent` |
| Self Healer | `SelfHealingAgent` |
| Accessibility Auditor | `AccessibilityAgent` |
| Visual Comparator | `VisualRegressionAgent` |
| Bug Reporter | `BugReportingAgent`, `BugReportService` |
| Report Writer | `ReportAgent` |

`SupervisorAgent`, `HumanApprovalAgent`, and `JiraSyncAgent` report no steps. Batch and workspace runs report none either. Steps are kept in memory only. How the browser receives them is in [api.md](api.md#get-agent-activity).

---

## Agent Reference

### 1. SupervisorAgent

**File**: `backend/agents/supervisor_agent.py`

The decision engine. Reads `operation` from the workflow config and routes to the correct first agent.

**Routing functions:**

| Function | From Node | Destinations |
|---|---|---|
| `route_start` | START | Any agent based on operation |
| `route_after_requirement_analyst` | RequirementAnalystAgent | FeatureInventoryAgent or END |
| `route_after_backlog_creation` | BacklogCreationAgent | QAStoryAnalyzerAgent or ScenarioAgent |
| `route_after_human_approval_1` | HumanApprovalAgent (Gate 1) | TestCaseAgent or END |
| `route_after_human_approval_2` | HumanApprovalAgent (Gate 2) | PlaywrightAgent or END |
| `route_after_playwright` | PlaywrightAgent | ExecutionAgent or END |

**Framework integration**: None — pure routing logic.

---

### 2. RequirementAnalystAgent

**File**: `backend/agents/requirement_analyst_agent.py`
**Prompt**: `backend/prompts/agents/requirement_analyst/`

Ingests raw requirement text and enriches it via LLM. Extracts:
- Functional requirements
- Non-functional requirements
- Business rules
- Acceptance criteria
- Risks and assumptions

**State writes**: `state.requirement` (enriched with extracted fields)

**Operation**: `INGEST`

---

### 3. FeatureInventoryAgent

**File**: `backend/agents/feature_inventory_agent.py`
**Prompt**: `backend/prompts/agents/feature_inventory/`

Optionally maps requirements to existing feature inventory if RAG is enabled. Helps avoid duplicate scenario generation. It searches the project's own knowledge base through `KnowledgeService.search` (top 3, using `state.project_id`), and skips without failing when the state has no project, the project has no dataset, or the search fails (spec 0006, AC-23).

**State writes**: `state.requirement.feature_mapping`

**Operation**: `INGEST` (optional second stage)

---

### 3a. KnowledgeRetrievalAgent

**File**: `backend/agents/knowledge_retrieval_agent.py`
**Prompts**: `backend/prompts/agents/knowledge_retrieval/` (`grade.md`, `rewrite.md`)

The graded, self correcting retrieval stage (spec 0006). Four graph nodes, one per stage, run only when `RAG_WORKFLOW_RETRIEVAL_ENABLED` is true:

| Node | Feeds | Source types searched | Query |
|---|---|---|---|
| `retrieval_requirements` | RequirementAnalystAgent | `document`, `jira_story` | requirement title, description, acceptance criteria |
| `retrieval_scenarios` | ScenarioAgent | `document`, `jira_story` | same |
| `retrieval_test_cases` | TestCaseAgent | `document`, `jira_story`, `test_case`, `locator` | same |
| `retrieval_analysis` | ExecutionAnalysisAgent (BugReportingAgent reuses it) | `execution_failure`, `defect`, `test_case`, `locator` | up to 5 failed runs (test case title and error), plus the requirement title when present |

Each attempt searches with `RAG_TOP_K`, grades every new chunk in one batched call on the `retrieval` LLM role (`{"relevant": [ids]}`), and keeps the relevant ones. With fewer than `RAG_MIN_RELEVANT_CHUNKS` and attempts left (`RAG_MAX_RETRIEVAL_ATTEMPTS`), it asks the LLM to rewrite the query and searches again. Chunks are deduplicated by chunk ID, then sorted by score and capped at `RAG_TOP_K`. Unparseable grades keep the top `RAG_MIN_RELEVANT_CHUNKS` by score, marked `graded: false`.

It never fails the workflow: RAG disabled, no `project_id`, no dataset, an empty query, a search error, or a busy retrieval role all end with `retrieval_status: skipped` and empty context.

**State writes** (owned only by this agent): `retrieval_status` (`ok`, `empty`, `skipped`), `retrieval_query`, `retrieval_attempts`, `retrieval_sources`, `retrieved_context`

**Tracing** (AC-24): with LangSmith tracing on, every search, grade, and rewrite records a span (`knowledge_retrieval.search`, `.grade`, `.rewrite`) with metadata `stage`, `attempt`, `query`, `source_types`, `returned_source_refs`, and `relevant_count`. On a search span `relevant_count` is the running total before that search; on a grade span it is how many chunks were kept; on a rewrite span it is the total that triggered the rewrite. With tracing off or langsmith not installed, nothing is sent and nothing fails.

**Measuring it** (AC-25): `RetrievalEvalService` (`backend/services/retrieval_eval_service.py`) returns recall@k and MRR for labelled cases; `python -m backend.scripts.eval_retrieval` runs it live.

**Consumers**: ScenarioAgent, TestCaseAgent, RequirementAnalystAgent, ExecutionAnalysisAgent, and BugReportingAgent append a delimited "Project knowledge" block (`backend/agents/knowledge_context.py`) to their prompt when `retrieved_context` is not empty. With no context their prompts are unchanged.

---

### 4. BacklogCreationAgent

**File**: `backend/agents/backlog_creation_agent.py`
**Prompt**: `backend/prompts/agents/backlog_creation/`

Generates agile backlog items (user stories, tasks) from requirements. Populates `state.user_stories` with structured backlog entries.

**State writes**: `state.user_stories`, `state.requirement.backlog`

**Operation**: `BACKLOG`

---

### 5. QAStoryAnalyzerAgent

**File**: `backend/agents/qa_story_analyzer_agent.py`
**Prompt**: `backend/prompts/agents/qa_story_analyzer/`

Analyzes user stories from the backlog for testability, clarity, and completeness. Feeds analysis into the scenario generation phase.

**State writes**: `state.testing_context`

**Operation**: `BACKLOG` (optional sub-step)

---

### 6. ScenarioAgent

**File**: `backend/agents/scenario_agent.py`
**Prompt**: `backend/prompts/agents/scenario_generator/`

Generates test scenarios from a requirement. Uses LLM to produce scenarios with:
- Scenario name / title
- Description
- Priority
- Confidence score

The requirement decides how many scenarios there are. The LLM lists the coverage points (the distinct conditions to test) and says which points each scenario covers; `select_scenarios()` then drops every scenario that adds no coverage. A negative or edge case scenario is never redundant to a happy path one, even for the same point. The agent activity shows how many points were found, left uncovered, and how many extra scenarios were dropped. Coverage is measured against the points the LLM listed, so review stays the final check.

When the requirement already has scenarios, the agent only fills the gaps they leave, and may add none.

**Configurable**: `scenario_count` sets a maximum, never a target (default: none, with a safety ceiling of 25)

**State writes**: `state.generated_scenarios` (appended)

**Operation**: `GENERATE_SCENARIOS`

---

### 7. HumanApprovalAgent

**File**: `backend/agents/human_approval_agent.py`
**Prompt**: (none — system-prompt driven)

A gate agent used twice in the pipeline:

| Gate | Input | Output |
|---|---|---|
| **Gate 1** (after scenarios) | `generated_scenarios` | Approved scenarios → TestCaseAgent. Rejected → END |
| **Gate 2** (after evaluation) | `generated_test_cases` | Approved TCs → PlaywrightAgent. Rejected → END |

In `human_review_enabled=false` mode, auto-approves everything above threshold. Otherwise, records pending approvals for human decision via API. It never sets the stored approval: only a person does, and a run needs it (spec 0015, see [workflow.md](workflow.md#approval-before-every-run)).

**State reads**: `state.pending_approval_ids`
**State writes**: `state.selected_scenario_ids`, `state.human_approved_test_case_ids`

---

### 8. TestCaseAgent

**File**: `backend/agents/test_case_agent.py`
**Prompt**: `backend/prompts/agents/test_case_designer/`

Generates detailed test cases from approved scenarios. Each test case includes:
- Title
- Preconditions
- Step-by-step instructions
- Expected result
- Priority
- Confidence score
- Execution type (Automated / Manual)
- Automation framework classification

**State writes**: `state.generated_test_cases`

**Operation**: `GENERATE_TESTCASES`

---

### 9. EvaluationAgent

**File**: `backend/agents/evaluation_agent.py`
**Prompt**: (self-contained logic)

Evaluates generated test cases for quality. Performs:

| Check | Method | Action |
|---|---|---|
| **Duplicate detection** | Jaccard word overlap on title+expected_result | Marks as `DUPLICATE` if above threshold (default 0.75) |
| **Relevance scoring** | LLM-based relevance to parent scenario | Marks as `NEEDS_REVIEW` if below threshold (default 0.3) |
| **Quality ranking** | Confidence score from TestCaseAgent + relevance | Sorts approved cases by confidence |

| **Groundedness** (spec 0006, AC-26) | One batched LLM judge call on the `analysis` role, given the test cases and `state.retrieved_context` (prompt `backend/prompts/agents/evaluation/groundedness.md`) | Sets `tc.groundedness_score` (0 to 1) and `tc.unsupported_claims`. Runs only when `retrieved_context` is not empty; a failed call, a busy pool, or unusable output leaves them `None` and `[]` with a warning. Never changes `evaluation_status` |

**State writes**: Sets `tc.evaluation_status`, `tc.evaluation_reason`, `tc.groundedness_score`, and `tc.unsupported_claims` for each test case

**Operation**: `GENERATE_TESTCASES` (sub-step, always runs after TestCaseAgent)

---

### 9a. TestDataAgent

**File**: `backend/agents/test_data_agent.py`
**Specification**: [features/TestDataAgent.md](features/TestDataAgent.md)

Creates synthetic test data. It is not a graph node: `WorkflowService` runs it for **Run TestDataAgent** (a requirement), **Generate Test Data** (one test case), and script generation when a test case needs datasets first.

| Mode | When | How |
|---|---|---|
| Requirement | The state does not hold exactly one test case | A rule based plan of 20 rows, with no LLM call |
| Test case | The state holds exactly one test case | Asks the `generation` LLM until it has 20 unique datasets that pass validation, within a limited number of requests |

**State writes**: `state.test_data_report`, `state.test_data_combinations`, `state.generated_test_data`, and in test case mode the test case's `test_data`, `test_data_sets`, and `test_data_profiles`

---

### 9b. ApplicationReconnaissanceAgent

**File**: `backend/agents/application_reconnaissance_agent.py`

Inspects the project's target URL in a live browser, so scripts use controls that exist on the page. It is not a graph node and makes no LLM call. Every inspection needs a project marked as a safe test environment.

| Caller | Method | Purpose |
|---|---|---|
| `WorkflowService` | `inspect_project` | Read only page evidence for data driven scripts |
| `GroundedPlaywrightScriptService` | `inspect_project` | Evidence for script validation batches, refreshed once for a repair. It may submit an invalid login when the test case supplies the data |
| `ObjectRepositoryScanService` | `inspect_urls` | Elements for an object repository scan |

It never loads project credentials. Field values, passwords, query strings, and full page source are left out of the evidence.

A page's `elements` come from the same extractor the recorder uses (`extract_page`, spec 0025), ranked by the selected cases' titles, preconditions, and steps. Each element's selector matches only that element. Elements inside a same origin iframe carry `frame` (the iframe selectors from the page down) and `locator`, the exact `page.frameLocator(...).locator(...)` to write, and script validation accepts a framed locator only with that whole path. Forms, wizard steps, and navigation are still read as before.

The inspection browser runs through the egress proxy (`backend/services/browser_egress_proxy.py`, AC-7): a local proxy on `127.0.0.1` that every connection passes through, each redirect hop and loopback address included. Page files and data calls may come from any public host. A connection to a private, loopback, or link local address is refused, except to the target host (on any port). The proxy looks each host up once per browser session and connects only to the addresses it checked. `RequestPolicy` (`backend/services/browser_request_policy.py`) holds those lookups, and a Playwright route keeps the page itself on the target origin. Service workers are blocked, and only `http` and `https` addresses are opened. A page whose final address after a redirect breaks these rules is reported as an error page and never read. When a load fails because a hop of its own redirect chain was refused, the error page says so, and a refused tracker on another host does not change the reason. If the proxy cannot start, inspection reads no page: each requested address gets the error "The browser's network guard could not start, so no page was read" (AC-26). The activity panel counts what was blocked, without addresses. A step's link is followed only when exactly one visible link has that name.

**State writes**: `state.dom_context`, only when called through `run`

---

### 10. PlaywrightAgent

**File**: `backend/agents/playwright_agent.py`
**Prompt**: `backend/prompts/agents/functional_script_generator/` and `backend/prompts/agents/api_script_generator/`

Generates executable Playwright TypeScript scripts from approved test cases. Uses the QA Automation Orchestrator to classify each test case as:

- **UI Automated** → Generates full Playwright script with locators, assertions, navigation
- **API Automated** → Generates API test script with HTTP calls, payloads, response validation
- **Manual Testing** → Returns human-readable step instructions instead of a script

The prompt includes a feature context built from the requirement (title, description, acceptance criteria, business rules) and the test case's scenario. Live page evidence binds locators only on the pages it lists. On other pages, usually those behind the login, the agent builds accessible locators from the step wording and never writes a test that fails on purpose. Each test starts logged out, so a case that needs an authenticated user logs in first with `TARGET_USERNAME` and `TARGET_PASSWORD`.

Before saving a data-driven script, `WorkflowService` regenerates it once when it finds a TODO or method name used as a selector (for example `page.locator('getByLabel')`), a `page.click(selector)` style action that skips step screenshots, a forced failure or skip, `waitForTimeout`, or no `expect` assertion. The scripted datasets and their one-test-per-dataset layout are unchanged.

A data-driven script covers only the first 5 of the test case's datasets (`_MAX_SCRIPT_DATASETS` in `backend/agents/playwright_agent.py`). The other datasets stay stored on the test case, but they get no generated test and are left out of the field notes the model sees. The script holds its datasets once as an array and runs one template test in a `for (const row of datasets)` loop, each iteration inside `test.describe(row.id)`. Template markers (`__TEST_DATA_NN__`, `__TEST_DATA_ID__`, `__TEST_TYPE__`) become `row.data["field"]`, `row.id` and `row.type`. Inside a template literal's `${...}` expression a quoted marker is bound as code, so `` `#select${'__TEST_DATA_05__'.toLowerCase()}` `` reads the row value instead of becoming literal `${...}` text; the fallback prompt also asks the model to assign a marker to a const before transforming it. For projects marked as a safe test environment, `PlaywrightAgent` gets a `template_recorder` (`generate_data_driven_template` in `backend/agents/script_generator_agent.py`). It records each template on the live app with one sample dataset, then writes the template from the verified trace. If recording fails or omits a marker, the agent falls back to the single LLM call. When that LLM template leaves out a required marker, the agent retries up to twice (`_TEMPLATE_MARKER_RETRIES`). Each retry hands back the rejected script with a note on how to use each missing marker, and the agent fails only when a marker is still missing after the last retry. Both the recorder and the fallback prompt get one note per marker, judged from all datasets: a field joined with `; ` is a list the script loops over (`'__TEST_DATA_NN__'.split('; ')`, one action per item), a product or item field (a list or a single item) is acted on by finding the item's card or row by its visible name and then the button inside it, never by putting the item name into the button's accessible name, an `expected_` field is asserted rather than typed, a field holding only true/false or yes/no values is applied to a checkbox or option, and vault references are login credentials. A field that names a page control rather than holding data (a radio button or element id such as `radio_0`, a selector, or a field named `..._selector`, `..._locator` or `..._xpath`; `names_page_control` in `backend/agents/test_data_agent.py`) gets no marker: requiring one forced the guessed name into a selector such as `input[name="radio_0"]`, which timed out. The step text says which control to use, so the recorder finds it on the page, and the field stays in the dataset rows unused. `TestDataAgent` also drops such fields from new datasets and asks the model not to create them. While recording, the recorder reads the options (labels and values) of every dropdown it picks from and hands them back through `select_options`. The agent links each dropdown to its field through the template's `selectOption('__TEST_DATA_NN__')` line, then replaces each dataset's value with the real option it means: same text ignoring case, spaces and punctuation (`MasterCard` becomes `Master Card`), or a near spelling (`Hotel Cornice` becomes `Hotel Corniche`). Test data is guessed without seeing the app, and `selectOption` matches exactly, so a near miss used to wait 30 seconds and fail. A value with no close option, such as an expiry year the list does not offer, is kept and logged with the real options. A retry after a missing marker repeats the notes for the markers that were left out. `PlaywrightRunner` reads every test in the report, including tests nested in `test.describe`: the run passes only when every test passes, and its error message lists each failing dataset's title and error.

**State writes**: `tc.playwright_script`, `tc.execution_type`, `tc.automation_framework`

**Operation**: `GENERATE_PLAYWRIGHT`

#### Live-verified script generation (Generate Script)

**Files**: `backend/agents/script_generator_agent.py`, `backend/services/page_extractor.py`, `backend/services/page_extractor.js`, `backend/services/browser_request_policy.py`, `backend/services/message_watcher.py`, `backend/services/message_watcher.js`, `backend/services/vanished_checks.py`, `backend/services/script_trial_service.py`

When **Generate Script** (`POST /api/v1/projects/{project_id}/testcases/{test_case_id}/generate-script`) is called for a Playwright project that has a `target_url`, and the test case does not yet hold 20 distinct TestDataAgent datasets, `WorkflowService` calls `generate_accurate_test_script(target_url, steps, test_title)` instead of the data-driven path. A case that already holds its 20 datasets (from **Generate Test Data**) always takes the data-driven path, so its script keeps one test per dataset. That function:

1. Opens a headless Chromium browser in Python Playwright (set `HEADLESS_AGENT=false` to watch it) and navigates to the project's target URL.
2. For each test case step, runs up to 6 micro-actions. Each one waits for the page to settle (the element count holds still for 500 ms, at most 10 seconds), then reads a page outline and the elements most related to the step with `extract_page` (never raw HTML or an editable field's value; see *Typing and read only fields* below). It asks the LLM for an `AgentDecision` (`click`, `fill`, `select_option`, `press`, `assert_visible`, `assert_text`, `show_more` or `done`), and runs it on the page with a 5000 ms timeout. The LLM names an element by its reference, such as `e12`, and the code writes the locator for both the action and the trace, so the LLM can't invent a selector. Every listed element has a selector that Playwright matched to exactly that one element; the others are left out and counted. An action runs only while its selector still matches one element, and a reference from an earlier list is refused. `show_more` adds the next group of elements and uses one micro-action. Open shadow roots and same origin iframes are read too (AC-4). An element in an iframe is acted on, and written, as `page.frameLocator(...).locator(...)`, and each iframe selector on the way must still match one iframe; a framed element gets no object repository key. Iframes from another origin are never read, and the list says how many frames were left out. The recording browser runs through the same egress proxy, so every connection to a private, loopback, or link local address is refused except to the target host, redirect hops included. Service workers are blocked, but the page may move to another site so single sign on works. If a redirect lands the page on a private address, or a load or action fails because a hop of its navigation was refused, recording stops before the page is read. If the proxy cannot start, recording does not start, and the activity panel says why. Actions that work go into the verified trace. When an action fails, its error is sent back to the LLM so it picks another element. A verification step (one that says verify, confirm, check, should, or expected, or has an expected result) must record an `assert_visible` or `assert_text` on the current page. Its first `done` without one is sent back once, and a second `done` is accepted so the step cannot loop.
3. Closes the browser, then asks the LLM to write a TypeScript `@playwright/test` file that uses only the selectors from the verified trace. Assertions come from the trace's assertion entries or an entry's `url`. A control filled or clicked on an earlier page, such as a login field, is never asserted after the page changes, because that check fails whenever the step succeeds. A script that uses a locator missing from the trace is written once more, and if that still happens the code builds the script from the trace itself. A step that recorded nothing, or a verification step with no recorded check, gets a line that fails the test with the reason, so it never passes unchecked (single test path only). The data-driven template recorder follows the trace rules too.

**Vanished messages** (spec 0025). A message such as "Added to cart" can be gone before the LLM has answered. `MessageWatcher` follows the page from the inside while recording and remembers messages (alert and status roles, live regions, message class names), and other short text added to the page. After each page read, the recorder lists the ones that have gone as `"gone": true`, at most 10, when all of these hold:

- it appeared after the last recorded action began, and within 10 seconds of it finishing (opening the page counts as an action)
- it was visible for at least `page_extraction.min_message_visible_ms` (1 second)
- its selector matched exactly one element while it was showing
- it is a message, or it shares a word with the current step

Such a message can only be checked, also from a later step. `assert_text` compares with the text it showed. A new click, fill, select, or key press ends the offer. In the trace, the check goes directly after the action that showed the message, with `vanished: true`, and gets no object repository key. A message that took more than 3 seconds to appear gets a 15 second timeout. `VanishedChecks` then compares the written script or data driven template with the trace: only comments, `console.log` lines, and other vanished checks may stand between the action and the check. A wrong script gets the one shared rewrite, and after that the code puts the recorded line in place. If the action's line is not found, a single script is written from the trace, and a template is kept with a note in the activity panel. The panel also says when a message was too brief to check, or when the watcher could not run. The text is untrusted, masked like other page text, and dropped when the recording ends. Messages inside iframes or shadow DOM, the browser's own `alert()` boxes, and checks that a message goes away are not covered.

**Typing and read only fields** (spec 0025, AC-27 to AC-30). The LLM still chooses `fill`, but the recorder types the value one key at a time, as a person does: `clear()`, then `pressSequentially(value)`. Some sites check a field on each key press (Tricentis shows "Must be a number between 1 and 2000" only then), and `fill` sets the value without key presses. Date, time, `datetime-local`, month, week, color, and range inputs, and values longer than `page_extraction.type_max_chars` (200, counted after login placeholders are resolved), are filled as before; `type_max_chars: 0` fills every value. The live call (`execute_live_playwright_action`) makes this choice once and the trace entry stores it as `typed: true`, so the saved line, `await X.clear(); await X.pressSequentially('...');` on one line, always uses the method that ran. A typed password is written as `process.env.TARGET_PASSWORD`. It is one action: one trace entry and one attempt. If a field keeps none of the typed text, such as letters in a `number` input, the attempt fails with `e7 took none of the typed text`; a field that keeps part of it (at its `maxlength`, or through a mask) is accepted. `VanishedChecks` finds a typed action by its `pressSequentially` statement, whether the two statements share a line or not, and never counts the `clear()` as a misplaced line. A template uses the marker inside the call the trace used.

A visible `input` or `textarea` that is read only or disabled (`readonly`, `aria-readonly="true"`, or `:disabled`, a disabled `fieldset` included) is listed with `"read_only": true` and its `value`, at most 200 characters (`value_cut` marks a longer one). An empty one is listed with `"value": ""`, so a check can wait for the app to write it. An editable text field (an `input` with no type, or `text`, `search`, `email`, `tel`, `url`, or `number`, or a `textarea`) whose value is not empty and still equals the value its page arrived with (`value === defaultValue`) is listed with `"prefilled": true` and its value. Adactin's hotel names are such fields: editable inputs that block typing with a script. A prefilled field is never one the recorder filled or typed into during the recording: each `fill` marks its field in the page (`window.__agenticTyped`) and keeps its `(frame, selector)` for the whole recording, which also covers frameworks that copy typed text into the `value` attribute and fields built again as new elements. Fields whose `autocomplete` is `one-time-code`, `current-password`, or `new-password`, or whose `name` or `id` holds `password`, `pin`, `otp`, `token`, or `secret`, are never prefilled, and at most 20 prefilled fields per page read keep their value, in ranking order. A value counts for ranking, so a step that names "Hotel Creek" finds the field showing it, but it never builds a selector. Password and hidden inputs, and other editable fields, never show a value. `assert_text` on a field listed with a value passes only when the whole value equals the expected text within 5 seconds, and is saved as `toHaveValue('...')`; on a mismatch the LLM is told `e5 holds "..."`. A prefilled field is checked again at the start and when the wait ends: if its value changed since the page loaded, or it was typed into, the attempt fails with `e5 changed since the page loaded` and no value is given. `fill` on a read only field, and `assert_text` on an editable field listed without a value, are refused before anything runs, with the reason. A prefilled field can still be filled; it is then listed without a value. `playwright_agent` and the grounded script service keep `fill`, and saved scripts keep their `fill` lines until they are generated again.

**Site content** (spec 0025, AC-12 to AC-17). Before recording, and before test data generation, `SiteContentService` reads the target URL and the pages the steps name on the same origin, at most 5. It keeps their names (headings, link text, list items) and their fields with dropdown options and rules, never field values. With the project's TinyFetch switch on and a key set, TinyFish reads the pages, if the address may be sent: target origin, public host, no query string, fragment, or user information. A safe test environment project also reads them in the guarded local browser, which supplies the options and rules, and the whole page when TinyFetch did not read it. Any other project goes on without content when TinyFetch is off or fails. After a 401, 402, or 429, TinyFish is not called for `site_reader.pause_seconds` (15 minutes). The content is kept in memory per project for at most 1 hour. Prompts get it as untrusted data inside delimiters (12,000 characters for test data, 3,000 for recording), and it never becomes a selector. The activity panel says who read how many pages, and why TinyFetch did not read one.

**Trial run** (spec 0025). On a project marked as a safe test environment, `ScriptTrialService` runs the new script once before it is saved, from this path and from the data-driven path of one test case (first dataset only). This submits real forms. A failed trial gets one repair through the edit and gates of `ScriptRepairService`, and one more run. The script is saved as `validated`, as `failed` with a redacted reason (it can still be run), or as `unverified` when the trial could not run for a reason outside the script. A trial is never stored as an execution and starts no healing, bug report, or Jira update. If a person changed the script, steps, test data, or expected result meanwhile, their version is kept and the new script is dropped. `script_trial.enabled: false` turns trials off. Bulk generation from requirement test data has no trial, because its cases wait for approval.

The script is saved to `tc.playwright_script`. Projects without a `target_url` keep the data-driven path described above. LLM calls go through `LLMService`, and tests inject a fake generator through `WorkflowService(script_generator=...)`.

---

### 11. ExecutionAgent

**File**: `backend/agents/execution_agent.py`
**Prompt**: `backend/prompts/agents/qa_test_executor/`

Executes Playwright TypeScript tests against the target application. Features:
- Launches Playwright via `npx playwright test`
- Captures screenshots and trace files, and a video when the test case has `record_video` on (off by default)
- Streams real-time logs via callback (`on_log`)
- Determines pass/fail based on exit code and assertion results

**State writes**: `state.execution_results` (appends `ExecutionResult`)

**Operation**: `EXECUTE`

---

### 12. ExecutionAnalysisAgent

**File**: `backend/agents/execution_analysis_agent.py`
**Prompt**: `backend/prompts/agents/execution_analysis/`

The log analyser. It triages **every** non-passed result in `state.execution_results`. The analysis lives in `backend/services/log_analysis_service.py` (`LogAnalysisService`). The batch run (`ExecutionService.start_batch_run`) and the webhook path (`ExecutionService.finalize_execution`) save a failed run with `analysis_status = pending` first and hand it to the failure analysis queue (`backend/services/failure_analysis_queue.py`, spec 0024). The queue runs the `analysis` retrieval stage when workflow retrieval is on, the same `LogAnalysisService`, and a bug draft for a Product Bug, then saves only the analysis fields while the run is still `pending` and refreshes its knowledge entry, reports, and one Jira comment. A blocked script is analysed inline (no LLM call, status `skipped`). So every failed run is triaged, whichever way it ran, and `analysis_status` (`pending`, `done`, `fallback`, `skipped`) says where it stands.

**Evidence** (`backend/services/log_evidence_collector.py`, text only, no images). It is read from the run folder under `frontend/artifacts/`:
- `report.json`: error message, stack, snippet and location, all errors, and the test's stdout and stderr
- `trace.zip`: test steps up to the failing step, console errors and warnings, and failed network requests (method, URL without query string, status; never headers or bodies)
- `error-context.md`: the page snapshot (aria tree) at failure
- `result.timeline`: entries of type `error`

Each section is size-capped. Vault credentials and the test case's test data values are redacted. Artifacts are overwritten when the same test case runs again, so evidence is read right after the run.

**Run history** (`backend/services/run_history.py`). It reads the last 10 earlier runs of the same test case and computes:
- pass/fail counts and outcome flips
- how often the same normalized error signature repeats
- a deterministic `flaky_score` from 0 to 1

**Decides**:
- **Failure category**: exactly one of `Product Bug`, `Test Environment Issue`, `Flaky Test / Automation Issue`. An unrecognized value falls back to `Test Environment Issue`.
- **Flaky override**: a `Product Bug` with confidence below 0.7 on a history with `flaky_score` ≥ 0.5 is reclassified as `Flaky Test / Automation Issue`.
- **Retry and bug candidate**: `suggest_retry`, and `retest_pending_candidate` (only for a Product Bug).
- **LLM failure**: the category falls back to `Test Environment Issue` with `suggest_retry=true`. Evidence and the flaky score are still saved.

**State writes** (per non-passed result):
- `failure_category`, `root_cause_summary`, `trace_analysis`, `screenshot_findings`
- `suggest_retry`, `retest_pending_candidate`
- `failing_step`, `evidence` (quoted log lines), `confidence`, `flaky_score`
- `frontend_error_detected`, `frontend_error_details`, `run_history_summary`

**Operation**: `EXECUTE` (sub-step)

---

### 12a. AccessibilityAgent

**File**: `backend/agents/accessibility_agent.py`
**Service**: `backend/services/accessibility_service.py` (`AccessibilityService`)
**Prompt**: `backend/prompts/agents/accessibility/roles_and_responsibilities.md`
**Spec**: [0021](specs/0021-accessibility-agent/index.md) · guide: [features/accessibility-agent.md](features/accessibility-agent.md)

Checks the pages each test visited against WCAG 2.2 AA with axe-core and stores one accessibility report per run. The runner only records URLs during the test, then scans them in `afterEach` (`frontend/lib/playwright/a11y-scan-session.ts`), so the test's own steps are never slowed.

How a report is built (`AccessibilityService.process`):
- **Findings.** Each axe violation is a `violation` finding, each `incomplete` result a `needs_review` finding. Findings with the same rule and normalized selector merge across pages.
- **Redaction.** Snippets, summaries, and selectors are redacted against vault credentials and test data, `value` attributes are dropped, and snippets are capped at 500 characters.
- **AI guidance.** One structured `analysis` LLM call explains the top `max_llm_findings` findings and suggests a fix. Past the cap, or when the call fails, axe's own text is used (`ai_source: axe_fallback`).
- **Gate.** `off` always passes. `warn` and `block` give `WARN` or `BLOCKED` when a violation is at or above `a11y_block_severity`. A disabled project or failed scan is `NOT_SCANNED`. The settings come from the run's `project_config_snapshot`.

A scan or enrichment error never changes the run's result: the worst case is a saved report with `status: failed`.

**Other entry points**: `ExecutionService.apply_accessibility` (batch runs and the workspace webhook) calls the same service. Standalone scans from the project page run in `AccessibilityScanService` (`backend/services/accessibility_scan_service.py`), outside the graph, with a fixed template spec (`lib/a11y-standalone-scan.ts`).

**State writes**: `state.accessibility_results`.

**Operation**: `EXECUTE` (sub-step, between ExecutionAnalysisAgent and BugReportingAgent). BugReportingAgent then drafts one bug per serious finding signature.

---

### 12b. VisualRegressionAgent

**File**: `backend/agents/visual_regression_agent.py`
**Service**: `backend/services/visual_regression_service.py` (`VisualRegressionService`), diff in `backend/services/visual_diff.py`, triage in `backend/services/visual_triage_service.py`
**Prompt**: `backend/prompts/agents/visual_regression/roles_and_responsibilities.md`
**Spec**: [0013](specs/0013-visual-regression-agent/index.md) · guide: [features/visual-regression-agent.md](features/visual-regression-agent.md)

Compares a full page screenshot of each page a test visited with that page's approved baseline, and stores one visual regression report per captured run. The runner reuses the accessibility URL recorder and captures in `afterEach` (`frontend/lib/playwright/visual-capture.ts`), so the test's own steps are never slowed. It runs only for projects with `visual_enabled` (off by default).

How a report is built (`VisualRegressionService.process`):
- **Baselines.** A page with no active baseline adopts this capture as version 1 (`new`). Approving a change creates the next version. One version per `(project, path, viewport)` is active.
- **Diff.** A deterministic pixel diff with Pillow and numpy, using `visual.pixel_tolerance` per channel and the project's `visual_threshold_percent`, gives `unchanged` or `changed`, with a diff image and changed regions.
- **AI triage.** After the report is saved, one `analysis` vision call per changed page, outside the graph, gives `ai_verdict` and `ai_summary`. It is a hint only.
- **Gate.** Computed when read, from the frozen `visual_gate_mode` and the pages' current reviews.

A capture or processing error never changes the run's result. The worst case is a saved report with `status: failed`.

**Other entry points**: `ExecutionService.apply_visual` (batch runs and the workspace webhook) calls the same service. Standalone checks run in `VisualScanService` (`backend/services/visual_scan_service.py`) with a fixed template spec (`lib/visual-standalone-scan.ts`).

**State writes**: `state.visual_results`.

**Operation**: `EXECUTE` (sub-step, between AccessibilityAgent and BugReportingAgent).

---

### 13. BugReportingAgent

**File**: `backend/agents/bug_reporting_agent.py`
**Service**: `backend/services/bug_report_service.py` (`BugReportService`)
**Prompts**: `backend/prompts/agents/bug_reporting/roles_and_responsibilities.md` (draft), `duplicate_search.md` (Jira search terms)

Replaces DefectManagementAgent. For every failed result triaged as **Product Bug**, it writes a structured bug report **draft**. A person reviews the draft in the Bugs view and submits it to Jira. Nothing reaches Jira without that review unless the project turns on auto-submit.

How a draft is built:
- **Content.** Title, summary, steps to reproduce, expected and actual result, severity and priority come from the `analysis` LLM role. The prompt gets the test case and every triage field: failing step, root cause, evidence, confidence, frontend errors and run history.
- **Fallback.** If the LLM fails, the draft is built deterministically from the test case and the error.
- **Redaction.** Vault credentials and test data values are replaced with `[redacted]`.
- **Dedupe.** One open report covers one error signature (`run_history.error_signature`) per test case. A repeat failure is added to `occurrences`; if that report is already in Jira, the Jira issue also gets a comment.

What happens on submit (`POST .../bug-reports/{id}/submit`):
1. **Duplicate search** in the project's Jira key, among open bugs. It looks first for the label `bugsig_<signature>`, then for LLM-chosen search terms. The JQL is built by the service, never by the LLM.
2. **If a duplicate is found**, the existing issue gets a comment and the report becomes `linked_duplicate`.
3. **Otherwise a Bug is created.** It is labelled `platform_sync`, `bug`, `test_<id>`, `scenario_<id>` and `bugsig_<signature>`. The screenshot and trace are attached, and the bug is linked to the scenario's Story.
4. **Run and test case updated.** The execution gets `jira_bug_id` and `jira_bug_url`; the test case gets `jira_issue_key`, `jira_issue_url` and `jira_sync_status`.
5. **Jira errors** set `submit_failed` with `submit_error`. The report stays editable and can be submitted again.

Report statuses: `draft`, `submit_failed`, `submitted`, `linked_duplicate`, `resolved` (set by the Jira webhook) and `dismissed`.

**Auto-submit**: when the project sets `bug_auto_submit` and the triage confidence is at least `bug_auto_submit_min_confidence` (default 0.85), the draft is submitted at once.

**Other entry points**: the failure analysis queue (spec 0024) drafts for batch and webhook runs after their analysis lands. `POST .../executions/{id}/bug-report` drafts on request for any failed run. The `sync_bug` operation (JiraSyncAgent) drafts, then submits.

**State writes**: `state.bug_report_ids`, `result.bug_report_id`. It writes `result.jira_bug_id` and `result.jira_bug_url` only when auto-submit runs or the report was already filed.

**Operation**: `EXECUTE` (sub-step, between ExecutionAnalysisAgent and ReportAgent)

It reads only the latest result for each test case, so a test case that passed on a heal rerun gets no bug report (spec 0011).

---

### SelfHealingAgent (spec 0011)

**File**: `backend/agents/self_healing_agent.py`
**Services**: `backend/services/object_repository_healing.py` (`LocatorHealingService`, stage 1) and `backend/services/script_repair_service.py` (`ScriptRepairService`, stage 2)
**Prompt**: `backend/prompts/agents/self_healing/roles_and_responsibilities.md` (LLM fallback only). Stage 2 uses PlaywrightAgent's repair prompt with `repair_source_script` and `repair_feedback`.

Runs between ExecutionAgent's analysis and BugReportingAgent, only after a failure. Stage 1 runs when every stored locator of an object repository element failed. Stage 2 runs when the test still fails, stage 1 can do no more, and the log analyser's RCA is `Flaky Test / Automation Issue`. A passed run is never processed.

- **Heal phase.** For each failing key, it first applies the failed run's markers, then reads candidates only from that run's `harvest.json` (pages matching the element's `url_pattern`), redacted like a harvest ingest. It scores them with fixed rules (test id, role, id or name, label or name similarity, placeholder, element type). A score of at least 0.85 with a 0.15 lead is applied; an unclear score from 0.5 asks the `generation` LLM to pick one of the top 5 candidates by index (page text is marked untrusted, and the final confidence is capped at the candidate's score plus 0.2). A confident match is applied: the candidate's locators go first, the old ones stay as backups, the fingerprint moves, and `locators_version` goes up. Those backups last only until the next harvest of the page (usually the rerun's); the heal record keeps the old locators and fingerprint, and revert restores from there. Anything less certain is saved as a suggestion. An element a tester edited is never applied automatically. When a heal is applied, the failed run's evidence is copied to `heal-<attempt>/` and the test case is rerun once.
- **Verify phase.** After the rerun, a heal stays applied when every rerun passed. If the healed key resolved but the test still failed for an automation reason, the heal waits for stage 2. Otherwise the old locators and fingerprint go back and the heal becomes a suggestion.
- **Script repair phase (stage 2).** PlaywrightAgent edits the failing script in place:
  - **Data driven scripts.** The dataset rows are cut out before the LLM call and the same rows are put back after it (`backend/services/data_driven_script.py`), so the model never sees or changes them. The rerun must pass for every scripted dataset.
  - **Inputs.** The repair feedback is built from the RCA (`root_cause_summary`, `failing_step`, `trace_analysis`, up to 8 evidence lines). Run text is wrapped as untrusted data, redacted, and capped at 2000 characters. The page evidence is the run's harvest plus Playwright's snapshot of the page at the failure. The prompt also lists the object repository, including any heal from stage 1.
  - **Gates.** The new script is applied only when it compiles, adds no locator missing from the evidence, uses only known keys, keeps every test, dataset field, and assertion count, adds no skip or swallowed assertion, and leaves the steps, expected result, and test data unchanged. A rejected edit is sent back once with the reasons. If it still fails a gate, it becomes a suggestion with no rerun.
  - **Saving.** An applied fix is saved to the test case (keys only, never rendered) and to the state's copy, then rerun once.
- **Script verify phase.** A fix whose rerun passed stays, along with any heal that waited for it. When the rerun fails, the old script is restored and the fix becomes a suggestion. A second attempt then continues from that fix (`script_repair.max_attempts`, 2). After the last attempt, the waiting heal is put back too.
- **Weekly summary email.** On the first visit that leaves nothing to rerun, if the run recorded any heal or script fix, `HealingReportService` (`backend/services/healing_report_service.py`) queues a summary for the user who started the run and the project owner. Nothing is mailed then. Every Friday at 18:00 (server local time), a background worker sends each recipient one digest of every run queued for them that week: totals, then each run's first and final result per test case and every heal and fix with its outcome. It's off by default: set `HEAL_REPORT_EMAIL_ENABLED=true` with `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, and `SMTP_USE_TLS` in `.env`. `HEAL_REPORT_DAY`, `HEAL_REPORT_TIME`, and `HEAL_REPORT_TIMEZONE` change the schedule. A run is queued once, and a mail error is only logged; a failed recipient gets that week's runs in the next digest.

**State writes**: `heal_results`, `heal_attempts`, `heal_rerun_test_case_ids`, `script_heal_results`, `script_repair_attempts`, `locator_stage_done`, `healing_note`, `markers_applied_result_ids`, `heal_report_status`, the failed result's artifact paths, and the state's copy of a repaired script. It never raises and never changes a result's status.

**Starting it**: healing runs only on the backend run of one test case, started with **Run with self healing** on the Test Cases page or a chat run. Execution Workspace and batch runs never heal.

**Operation**: `EXECUTE` (sub-step, only when routed)

---

### 14. ReportAgent

**File**: `backend/agents/report_agent.py`
**Prompt**: `backend/prompts/agents/qa_reporting/`

Generates execution reports in multiple formats:
- **JUnit XML** — Standard CI/CD integration format
- **JSON report** — Structured execution summary
- **Summary metrics** — Pass/fail counts, duration, coverage

**State writes**: `state.execution_report`

**Operation**: `EXECUTE` (final sub-step)

---

### 15. JiraSyncAgent

**File**: `backend/agents/jira_sync_agent.py`

Bidirectional JIRA synchronization:
- **SYNC_USER_STORY**: Creates/updates JIRA Stories from scenarios
- **SYNC_BUG**: Creates JIRA Bugs from execution failures
- Tracks sync status and last-synced timestamps on entities

**State writes**: Updates `jira_issue_key`, `jira_sync_status`, `jira_last_synced_at` on scenarios and test cases

**Operations**: `SYNC_USER_STORY`, `SYNC_BUG`

---

## Automation Orchestrator

**File**: `backend/agents/automation_orchestrator_agent.py`
**Prompt**: `backend/prompts/agents/automation_orchestrator/`

> **Not in use.** The class exists, but neither the graph nor any service calls it, so no test case is classified today.

A meta-agent designed to run before PlaywrightAgent and classify test cases for the correct automation pathway:

| Classification | Action |
|---|---|
| `UI Automated` | Route to PlaywrightAgent for browser script |
| `API Automated` | Route to API script generator |
| `Manual Testing` | Skip script generation |

Also supports framework selection: Playwright, Selenium, or Cucumber.

---

## Agent Communication Model

```
                    ┌─────────────────────────┐
                    │     WorkflowState        │
                    │                         │
                    │  requirement             │ ◄── RequirementAnalystAgent
                    │  generated_scenarios     │ ◄── ScenarioAgent
                    │  selected_scenario_ids   │ ◄── HumanApprovalAgent (Gate 1)
                    │  generated_test_cases    │ ◄── TestCaseAgent
                    │  └─ evaluation_status    │ ◄── EvaluationAgent
                    │  human_approved_tc_ids   │ ◄── HumanApprovalAgent (Gate 2)
                    │  └─ playwright_script    │ ◄── PlaywrightAgent
                    │  execution_results       │ ◄── ExecutionAgent
                    │  └─ failure_category     │ ◄── ExecutionAnalysisAgent
                    │  └─ jira_bug_id          │ ◄── BugReportService (on submit)
                    │  execution_report        │ ◄── ReportAgent
                    │  logs                    │ ◄── (all agents append)
                    └─────────────────────────┘
```

Each agent reads only what it needs and writes only its slice. No agent modifies another agent's output — this keeps the pipeline deterministic and auditable.
