# System description

## What the system does

Agentic AI Automation turns software requirements into tested software. A team imports requirements (typed in, uploaded, or read from Jira), and a workflow of agents built with LangGraph writes test scenarios, test cases, test data, and Playwright scripts with a large language model. The scripts run in a browser against the team's own application, and further agents analyse failures, draft bug reports, check accessibility and visual changes, and propose repairs for broken locators and scripts. A chat assistant answers questions about the project.

The system tests software. It makes no decision about a person: not about employment, education, credit, access to services, law enforcement, or anything else listed in Annex III of the EU AI Act. See [risk-classification.md](risk-classification.md).

## Who uses it

- **QA engineers and testers** of the organisation run the workflow, review what the agents write, and run tests.
- **Leads and project owners** approve test cases and manage projects, members, and credentials.
- **Administrators** manage users, roles, and settings.

Users are the organisation's own staff, signed in with an account (spec 0009). People whose data may appear in the system without being users: people named in requirements or Jira stories, and test accounts of the application under test.

## Where people stay in control

- **Approval before every run (spec 0015).** A test case runs only after a person with the approve permission approved it. Every run path checks this when it queues and again when it starts. Editing an approved case sends it back to review. The approver's name and time are stored and each decision writes an audit entry.
- **Approval gates in the workflow.** `human_approval_agent_1` and `human_approval_agent_2` apply the decisions a person recorded on scenarios and on test cases; the graph does not pass rejected items on.
- **Reviewed drafts.** Bug report drafts, script repairs, and Jira issues are drafts a person accepts or rejects.
- **Golden case imports (spec 0023).** Golden cases the LLM reads from a PDF, DOCX, or Jira issues are shown in an editable preview, and nothing is stored until a person confirms it.
- **Automatic refinement before review (spec 0028).** Before a person sees them, generated scenarios, test cases, scripts, and bug drafts are scored by an LLM judge and refined up to a set number of rounds (default 3, target 95 of 100). Refinement never approves, rejects, or runs anything; every item still waits for the same human review, and its score, rounds, and remaining gaps are shown to the reviewer. Reviewer decisions and reasons are stored per project and added to later generation prompts. An admin can switch it off globally or per artifact.
- **AI labels (spec 0017).** The chat says it is an AI. Every AI written item is labelled and records the model and prompt version that produced it, and who edited it.

## Guardrails

- **Script containment (spec 0014).** Generated scripts run without the server's environment and secrets, and can reach only what they need.
- **LLM guardrails (spec 0016).** Every LLM call passes through one guard that masks personal data and vault values before the prompt leaves the server (on by default; test domains, allowed domains, and the project's own host stay readable, see [providers.md](providers.md)), removes invisible characters that can hide instructions, and refuses an oversized prompt. LangSmith traces receive the masked text only.
- **Outside page reader (spec 0025).** TinyFish, an outside service, reads a project's public pages only after a project editor switches it on. It is off by default, each change writes an audit entry, and it receives page addresses only. Page text is passed to the LLM as untrusted data.
- **Credentials** live encrypted in the vault and reach a run only through environment variables.
- **Sign in (spec 0027).** Better Auth in the Next.js app handles sign up, sign in with email and password, Google, or GitHub, email confirmation, and password reset; auth emails use the backend's SMTP settings. Anyone can ask for an account, but nobody signs in until an Admin or Superadmin approves the request on the Users tab of Settings and gives it a role; a rejected request is deleted. Open Admin and Superadmin pages also get a live in-app notice and pending count while a new request waits. FastAPI checks every request against the same sessions and keeps roles and permissions.
- **Run file limit (spec 0026).** Screenshots, videos, traces, reports, and visual and accessibility images of runs are deleted after 7 days, or earlier when they fill the storage quota. Only approved visual baselines in use are kept. Files can live on this machine or in a private Supabase Storage bucket, and the database can be a hosted Supabase one. Only the backend holds the Supabase address and key; browsers read files through the app with the usual login and project checks. Admins and Superadmins see space used, files waiting or failing to upload, and the last cleanup on the Storage card in Settings.

Where data goes and which outside services receive it: [data-flow.md](data-flow.md) and [providers.md](providers.md).

## Agents

One row per node of the workflow graph in `backend/graph/workflow.py`. `backend/tests/test_compliance_docs.py` fails when a node is added or removed without changing this table.

| Node | What it does | Uses an LLM |
|---|---|---|
| `supervisor_agent` | Routes the workflow and checks preconditions before each stage | No |
| `requirement_analyst_agent` | Parses and enriches imported requirements | Yes, optional |
| `feature_inventory_agent` | Finds existing features related to a requirement in the knowledge base | No |
| `backlog_creation_agent` | Writes epics, features, and user stories from requirements | Yes |
| `qa_story_analyzer_agent` | Extracts risks, test strategy, and scope from user stories | Yes |
| `jira_sync_agent` | Creates and updates Jira stories and issues from workflow results | No |
| `retrieval_requirements` | Searches the project knowledge base before requirement analysis | Yes, to grade results |
| `retrieval_scenarios` | Searches the project knowledge base before scenario writing | Yes, to grade results |
| `retrieval_test_cases` | Searches the project knowledge base before test case writing | Yes, to grade results |
| `retrieval_analysis` | Searches the project knowledge base before failure analysis (graph runs here; UI and batch failures through the failure analysis queue, spec 0024) | Yes, to grade results |
| `scenario_agent` | Writes test scenarios from a requirement | Yes |
| `human_approval_agent_1` | Applies the review decisions a person recorded on scenarios | No |
| `test_case_agent` | Writes test cases from approved scenarios | Yes |
| `evaluation_agent` | Scores test cases for relevance and completeness and flags duplicates | Yes |
| `human_approval_agent_2` | Applies the approval decisions a person recorded on test cases | No |
| `playwright_agent` | Writes Playwright scripts for approved test cases | Yes |
| `execution_agent` | Runs approved scripts in a browser against the project's target application | No |
| `execution_analysis_agent` | Classifies each failure as product bug, test error, or environment issue (UI and batch failures get the same analysis in a background queue, spec 0024) | Yes |
| `bug_reporting_agent` | Drafts a bug report for each product bug, for a person to review | Yes |
| `accessibility_agent` | Stores the accessibility scan of each run and explains findings | Yes, optional |
| `visual_regression_agent` | Compares run screenshots with baselines and triages the largest changes | Yes, optional (screenshots) |
| `self_healing_agent` | Repairs failed locators and scripts and reruns them, for a person to accept | Yes |
| `report_agent` | Summarises the run | Yes, optional |

## LLM use outside the workflow

These features call the LLM from a service, not from a node of the workflow graph.

| Feature | What it does | Who acts on it |
|---|---|---|
| Chat assistant (spec 0005) | Answers questions about the project and proposes actions | A person confirms each action |
| Golden dataset extraction (spec 0023) | Reads the test cases in an uploaded PDF or DOCX file, or in the Jira issues a JQL query finds, as golden case rows (`golden_dataset_agent`, analysis role) | A person checks and edits the preview, then confirms it; each extracted case carries the AI label |
| Golden dataset scoring (spec 0023) | Judges each test case against the closest golden cases of its own project and gives a score and a reason; the verdict comes from the score, not from the LLM (`golden_dataset_agent`, analysis role) | A person starts each scoring run; scores inform review and never block a run |
