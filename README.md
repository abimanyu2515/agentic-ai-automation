# Agentic AI Automation — AI-Powered Test Automation Platform

An enterprise-grade AI test automation platform that uses a **LangGraph-powered multi-agent system** to ingest requirements, generate test scenarios, create test cases, produce Playwright automation scripts, execute them, and report results — all orchestrated through a FastAPI backend with a Next.js frontend.

---

## Table of Contents

- [Architecture Overview](#architecture-overview)
- [Key Features](#key-features)
- [Tech Stack](#tech-stack)
- [Getting Started](#getting-started)
- [Configuration](#configuration)
- [Project Structure](#project-structure)
- [API Summary](#api-summary)
- [Multi-Agent Pipeline](#multi-agent-pipeline)
- [Testing](#testing)
- [Documentation](#documentation)

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────┐
│            Next.js app on port 3000 (frontend/)              │
│   React pages · Recharts · Monaco · Playwright run engine    │
└───────────────────────────┬─────────────────────────────────┘
                            │ HTTP / JSON, proxied by Next.js
┌───────────────────────────▼─────────────────────────────────┐
│                  FastAPI Backend (main.py)                   │
│         REST API · Better Auth sessions · RBAC              │
└───────┬──────────┬──────────┬──────────┬───────────────────┘
        │          │          │          │
┌───────▼──┐ ┌─────▼─────┐ ┌─▼────────┐ ┌▼──────────────┐
│ Services │ │  Agents   │ │  Models  │ │  Repository   │
│   (18)   │ │   (17)    │ │  (13)    │ │  (Abstract)   │
└──────────┘ └─────┬─────┘ └──────────┘ └───┬───────────┘
                   │                         │
          ┌────────▼────────┐       ┌────────▼────────┐
          │  LangGraph      │       │  JSON File      │
          │  StateGraph     │       │  / PostgreSQL   │
          └─────────────────┘       └─────────────────┘
```

The platform is built on a **LangGraph state machine** where each agent owns a slice of `WorkflowState`. The supervisor agent routes execution based on operation type, and services orchestrate graph invocations from the API layer.

---

## Key Features

- **Multi-Provider LLM Support** — OpenAI, Ollama, Anthropic Claude, Gemini, Groq via LiteLLM
- **Requirement Ingestion** — Parse PDF, DOCX, XLSX, CSV files; import JIRA stories
- **AI Scenario Generation** — Generate test scenarios from requirements with configurable count
- **AI Test Case Generation** — Create detailed test cases with steps, preconditions, expected results
- **Quality Evaluation** — Duplicate detection (Jaccard similarity), relevance scoring, confidence ranking
- **Human Review Gates** — Approve/reject scenarios and test cases before automation. No test case runs until a person approved it
- **Playwright Script Generation** — Auto-generate TypeScript Playwright scripts for approved test cases
- **Test Execution** — Run Playwright tests with real-time streaming logs, screenshots, traces, and optional video per test case
- **Execution Analysis** — Root cause analysis, flakiness detection, failure categorization
- **JIRA Integration** — Sync scenarios as Stories, raise Bugs from failures, bi-directional status sync
- **Dashboard Analytics** — Pass rates, coverage, trends, defect tracking, priority distribution
- **RBAC** — Admin, Manager, Engineer, Viewer roles with permission-based access
- **Encrypted Vault** — Secure credential storage for target application logins
- **Run File Storage** — Screenshots, videos, traces, and reports of runs kept on this machine or in private Supabase Storage, deleted after 7 days or earlier when space runs out; admins see usage on the Storage card in Settings (spec 0026)
- **RAG Support** — Optional RAGFlow / Chroma knowledge base for context-aware processing
- **LangSmith Tracing** — Full observability of LLM calls, agent decisions, and execution paths
- **AI Transparency** — AI-written scenarios, test cases, scripts, bug drafts and analyses are labelled with the model and prompt that wrote them, and the chat says it is an AI (spec 0017)
- **Audit Logging** — Sign ins, user and role changes, approvals, script and locator healing decisions, and chat actions logged with user, action, and timestamp

---

## Tech Stack

| Layer | Technology |
|---|---|
| **API Framework** | FastAPI 0.116 |
| **Python** | 3.12+ |
| **LLM Integration** | LiteLLM 1.90 (multi-provider) |
| **Workflow Engine** | LangGraph 1.2 (StateGraph) |
| **Tracing / Observability** | LangSmith 0.9 |
| **Database (Primary)** | JSON file store (PostgreSQL via SQLAlchemy optional) |
| **Auth** | Better Auth in Next.js (email and password, Google, GitHub; auth emails through the backend's SMTP settings). FastAPI reads its sessions and keeps RBAC (spec 0027) |
| **File Parsing** | PyMuPDF, pandas (XLSX/CSV), python-docx |
| **Test Automation** | Playwright 1.61 (TypeScript, Next.js runner) |
| **RAG / Vector DB** | RAGFlow / Chroma / Qdrant |
| **JIRA Integration** | Atlassian REST API via httpx |
| **Frontend** | Next.js 16, React 19, TypeScript, Recharts, Monaco Editor |
| **Database Migrations** | Alembic |
| **Testing** | pytest, pytest-cov |

---

## Getting Started

### Prerequisites

- Python 3.12+
- Node.js 18+ (for Playwright test runner)
- An LLM provider: OpenAI key, or Ollama running locally

### Installation

```bash
# 1. Clone the repository
git clone <repo-url>
cd Agentic-AI-Automation

# 2. Create and activate virtual environment
python -m venv .venv
.venv\Scripts\activate   # Windows
# source .venv/bin/activate  # Linux/Mac

# 3. Install Python dependencies
pip install -r requirements.txt

# 4. Set up environment
cp .env.example .env
# Edit .env with your LLM provider and API keys
# Add BETTER_AUTH_SECRET to .env (and the same value to frontend/.env.local). The server does not start without it. Generate a value with:
python -c "import secrets; print(secrets.token_urlsafe(48))"
# Optional: set SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, SMTP_FROM, and SMTP_USE_TLS in .env
# for sign in emails, approval emails, and the weekly healing digest. Without SMTP the Next.js app
# prints sign in links to its console in development, and nothing is sent.
# Add VAULT_ENCRYPTION_KEY to .env too. The server does not start without it. Generate a value with:
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Upgrading with an existing backend/database/vault.json? Stop the app, then run once:
python -m backend.scripts.rekey_vault

# 5. Install Playwright browser
npx playwright install chromium
# or: pip install playwright && playwright install chromium

# 6. Run the server
uvicorn backend.main:app --reload --port 8000
```

FastAPI serves only the API. Start the app in a second terminal:

```bash
pnpm --dir frontend install
cp frontend/.env.example frontend/.env.local
# Set WORKSPACE_WEBHOOK_SECRET and BETTER_AUTH_SECRET to the same values as in the backend .env
# Set REPOSITORY_PROVIDER and DATABASE_URL to the backend's values, so Better Auth uses the same database
pnpm --dir frontend dev
```

The app is available at `http://localhost:3000`. Every page, and the Playwright run engine, lives there. The browser talks only to port 3000, which forwards API calls to FastAPI. `http://localhost:8000/` redirects to the app (old links such as `/#/executions` land on the matching page), and every other path on port 8000 outside `/api`, `/docs`, `/redoc`, and `/openapi.json` answers 404.

The app reports when FastAPI is unavailable. Without a matching `WORKSPACE_WEBHOOK_SECRET` in both `.env` and `frontend/.env.local`, run results are not saved, project credentials are not read, and auth emails cannot reach the backend's SMTP route (the backend answers `401`, or `503` when the backend value is empty). Login uses cookies, one login per browser, so two users need two browser profiles. Starting a run needs `Executions.create` and access to the project. The engine runs the scripts it is given, so the app listens on `127.0.0.1` only and answers only requests for `localhost` or `127.0.0.1`. Opening it from another machine does not work.

`BACKEND_URL` in `frontend/.env.local` changes where the workspace finds FastAPI (default `http://127.0.0.1:8000`). Its value is fixed when you run `pnpm --dir frontend build`, so build again after you change it.

### Quick Start

1. Open `http://localhost:3000` in your browser
2. Sign in. On a local database (SQLite or a local PostgreSQL) development accounts are seeded on start:
   - Email: `admin@agenticai.com`
   - Password: `admin123`

   On Supabase nobody is seeded. Set `INITIAL_SUPERADMIN_EMAIL` in `frontend/.env.local`, then sign up with that address at `/signup`: it becomes the first Superadmin. Everyone after that signs up and waits until an Admin or Superadmin approves them under **Settings → Users**.
3. Create a new project workspace
4. Add requirements manually or import from file
5. Generate scenarios, then test cases
6. Approve and execute automated tests

---

## Configuration

Configuration uses a layered approach:

1. **`backend/config/default_config.yaml`** — Default values (committed to repo)
2. **`.env`** — Secrets and environment-specific overrides (never committed)
3. **`backend/config/override.yaml`** — Runtime overrides via Settings UI (auto-generated)

Key environment variables (`.env`):

| Variable | Description | Default |
|---|---|---|
| `LLM_PROVIDER` | LLM provider (openai, ollama, groq, anthropic, gemini) | openai |
| `LLM_MODEL` | Model name | gpt-4o-mini |
| `LLM_API_KEY` | API key | — |
| `LLM_API_BASE` | API base URL (required for Ollama) | — |
| `GENERATION_LLM_PROVIDER` | Provider for test data and script generation | `LLM_PROVIDER` |
| `GENERATION_LLM_MODELS` | Comma separated models, used in turn | `LLM_MODEL` |
| `GENERATION_LLM_API_KEY` / `GENERATION_LLM_API_BASE` | Key and base URL for generation | `LLM_API_KEY`; base only when the provider matches `LLM_PROVIDER` |
| `GENERATION_LLM_MAX_CONCURRENT` | Generation calls in flight at once | 2 |
| `GENERATION_LLM_MIN_INTERVAL_SECONDS` | Minimum gap between calls to one model | 0 |
| `GENERATION_LLM_COOLDOWN_SECONDS` | Pause for a model after a 429 when the provider gives no `Retry-After` | 60 |
| `GENERATION_LLM_MAX_WAIT_SECONDS` | Longest a call waits for a slot or model before failing | 180 |
| `ANALYSIS_LLM_PROVIDER` / `ANALYSIS_LLM_MODEL` | Provider and model for every other agent | `LLM_PROVIDER` / `LLM_MODEL` |
| `ANALYSIS_LLM_API_KEY` / `ANALYSIS_LLM_API_BASE` | Key and base URL for analysis | as for generation |
| `ANALYSIS_LLM_MAX_CONCURRENT` / `_COOLDOWN_SECONDS` / `_MAX_WAIT_SECONDS` | Analysis limits | 2 / 60 / 180 |
| `LLM_PII_MASKING` | Replace personal data with placeholders before LLM calls and LangSmith traces, and put it back in answers (spec 0016) | true |
| `LLM_PII_ALLOWED_EMAIL_DOMAINS` | Comma separated email domains that stay readable, such as test account domains | — |
| `LLM_MAX_PROMPT_CHARS` | Refuse a prompt longer than this; 0 turns the limit off | 500000 |
| `LANGSMITH_TRACING` | Enable LangSmith tracing | false |
| `LANGSMITH_API_KEY` | LangSmith API key | — |
| `RAG_ENABLED` | Enable RAG knowledge base | false |
| `RAGFLOW_API_BASE` | RAGFlow API URL | http://localhost:9380 |
| `RAGFLOW_API_KEY` | RAGFlow API key | — |
| `RAG_STORAGE_ROOT` | Where uploaded knowledge base files are saved | data/projects |
| `RAG_UPLOAD_MAX_MB` / `RAG_UPLOAD_TYPES` | Largest upload and allowed extensions | 20 / pdf,docx,txt,md,csv,xlsx |
| `RAG_PARSE_POLL_SECONDS` / `RAG_PARSE_TIMEOUT_SECONDS` | How often to check RAGFlow parsing, and when to give up | 5 / 600 |
| `RAG_INDEX_RETRY_DELAYS` | Seconds to wait before each retry of a failed RAGFlow call | 10,60,300 |
| `RAG_DELETE_RESWEEP_MINUTES` | Minutes between replays of RAGFlow deletes that have not succeeded yet | 30 |
| `RAG_WORKFLOW_RETRIEVAL_ENABLED` | Run the graded retrieval stage before the scenario, test case, requirement analyst, and execution analysis agents (read on every run) | false |
| `RAG_TOP_K` / `RAG_MAX_RETRIEVAL_ATTEMPTS` / `RAG_MIN_RELEVANT_CHUNKS` | Chunks kept per stage, search attempts, and relevant chunks wanted before the stage stops rewriting the query | 8 / 2 / 2 |
| `RETRIEVAL_LLM_PROVIDER` / `_MODEL` / `_API_KEY` / `_API_BASE` | Retrieval role that grades chunks and rewrites weak queries; each unset value falls back to the analysis role | analysis role |
| `RETRIEVAL_LLM_MAX_CONCURRENT` / `_COOLDOWN_SECONDS` / `_MAX_WAIT_SECONDS` | Retrieval role limits | 2 / 30 / 20 |
| `REPOSITORY_PROVIDER` | Database provider (json or postgresql) | json |
| `DATABASE_URL` | PostgreSQL connection string. For Supabase use the session pooler address (port 5432) with `?sslmode=require` | — |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | Most connections of one backend process. Use 5 and 5 with Supabase | 10 / 20 |
| `STORAGE_PROVIDER` | Where run files (screenshots, videos, traces, reports, visual and accessibility images) are stored: `local` (`data/run_files/`) or `supabase` (a private Supabase Storage bucket). Either way they are deleted after 7 days, or earlier above 90 percent of `storage.quota_mb`. Limits live under `storage:` in `backend/config/default_config.yaml` | local |
| `SUPABASE_URL` / `SUPABASE_SECRET_KEY` | Your Supabase project address and secret key, needed when `STORAGE_PROVIDER` is `supabase`. The backend does not start without them then. Keep them in `.env`; they never reach the browser or a test script | — |
| `TEST_DATABASE_URL` | Optional local PostgreSQL for pytest. Without it the tests use a temporary SQLite file. A Supabase address is refused | — |
| `SCHEMA_REFERENCE_URL` | Only for `python -m backend.scripts.compare_schemas`: a fresh local database to compare `DATABASE_URL` with | — |
| `JIRA_BASE_URL` | JIRA instance URL | — |
| `JIRA_EMAIL` | JIRA account email | — |
| `JIRA_API_TOKEN` | JIRA API token | — |
| `BETTER_AUTH_SECRET` | Required, in `.env` and the same value in `frontend/.env.local`. Private random value, at least 32 characters, that signs session cookies (spec 0027). The server does not start without it. Changing it signs everyone out | — |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USERNAME` / `SMTP_PASSWORD` / `SMTP_FROM` / `SMTP_USE_TLS` | Outgoing mail server for the weekly self healing digest, sign in emails (confirm and reset links), sign up request notices, and approve or reject decisions. The Next.js app sends auth emails through the backend's internal route, so these live only in the root `.env`. Without `SMTP_HOST` and `SMTP_FROM` the Next.js app prints links to its console in development, and nothing is sent | - / 587 / - / - / - / true |
| `APP_URL` | Address of the app, used in the decision emails | `http://localhost:3000` |
| `VAULT_ENCRYPTION_KEY` | Required. Private Fernet key that encrypts the project logins in `backend/database/vault.json`. The server does not start without it. Generate one with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. A vault from before this setting: stop the app and run `python -m backend.scripts.rekey_vault` once. Losing or changing the key makes saved logins unreadable | — |
| `WORKSPACE_WEBHOOK_SECRET` | Shared secret for the Playwright workspace (run results, credentials, script freeze and save). Same value in `frontend/.env.local`. Empty means those routes return 503 | — |
| `JIRA_WEBHOOK_SECRET` | Secret for `POST /api/v1/webhooks/jira`, sent as `?secret=` in the Jira webhook URL or an `X-Webhook-Secret` header. Empty means 503 | — |

Settings can also be modified at runtime via the **Settings** panel in the UI or the `/api/v1/settings` endpoint.

---

## Project Structure

```
Agentic-AI-Automation/
├── backend/
│   ├── main.py                  # FastAPI application + all routes
│   ├── agents/                  # 23 agent modules (22 BaseAgent agents; 19 run as graph nodes)
│   │   ├── base.py              # Abstract BaseAgent
│   │   ├── supervisor_agent.py  # Routing and orchestration
│   │   ├── scenario_agent.py    # Test scenario generation
│   │   ├── test_case_agent.py   # Test case generation
│   │   ├── evaluation_agent.py  # Quality evaluation
│   │   ├── human_approval_agent.py
│   │   ├── playwright_agent.py  # Script generation
│   │   ├── execution_agent.py   # Test execution
│   │   ├── execution_analysis_agent.py
│   │   ├── bug_reporting_agent.py
│   │   ├── report_agent.py
│   │   ├── requirement_analyst_agent.py
│   │   ├── feature_inventory_agent.py
│   │   ├── backlog_creation_agent.py
│   │   ├── jira_sync_agent.py
│   │   ├── qa_story_analyzer_agent.py
│   │   └── automation_orchestrator_agent.py
│   ├── api/                     # (reserved for future route modules)
│   ├── config/
│   │   ├── settings.py          # Configuration loader
│   │   └── app_states.json      # Target app state definitions
│   ├── database/
│   │   ├── db.py                # SQLAlchemy engine + session
│   │   ├── db_models.py         # ORM models
│   │   ├── db_seeder.py         # Default data seeder
│   │   ├── alembic/             # Database migrations
│   │   ├── vault.json           # Encrypted credential vault
│   │   └── project_store.json   # JSON file database
│   ├── dependencies/
│   │   └── auth_dependencies.py # Auth middleware
│   ├── graph/
│   │   └── workflow.py          # LangGraph StateGraph definition
│   ├── models/                  # Pydantic domain models (13)
│   ├── prompts/agents/          # Agent system prompts (24 agent dirs)
│   ├── repository/
│   │   ├── project_repository.py    # Abstract + JSON implementation
│   │   └── postgres_project_repository.py
│   ├── schemas/                 # API DTOs
│   ├── services/                # Business logic (18 services)
│   ├── tests/                   # Test suite (18 test files)
│   └── utils/                   # Utilities (crypto, pom_parser, prompts)
├── frontend/                    # Next.js app on port 3000
│   ├── app/                     # Pages and the workspace API routes
│   ├── components/              # React components
│   ├── lib/api/                 # Typed API client with a shared session check
│   ├── lib/auth/                # Better Auth: server config, database, emails, browser client
│   ├── lib/playwright/          # Run engine, queue, harvest, scans
│   ├── tests/                   # Vitest unit tests
│   └── e2e/                     # Playwright browser tests
├── docs/                        # Documentation
├── scratch/                     # Utility/debug scripts
├── data/                        # RAG document storage
└── .env.example                 # Environment template
```

---

## API Summary

| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/projects` | List all projects |
| POST | `/api/v1/projects` | Create project |
| GET | `/api/v1/projects/{id}` | Get project details |
| PUT | `/api/v1/projects/{id}` | Update project |
| DELETE | `/api/v1/projects/{id}` | Delete project |
| GET | `/api/v1/projects/{id}/requirements` | List requirements |
| POST | `/api/v1/projects/{id}/requirements` | Create requirement |
| POST | `/api/v1/projects/{id}/requirements/import` | Import file |
| POST | `/api/v1/projects/{id}/requirements/import-jira` | Import JIRA story |
| POST | `/api/v1/projects/{id}/requirements/{rid}/generate-scenarios` | Generate scenarios |
| POST | `/api/v1/projects/{id}/requirements/{rid}/generate-backlog` | Generate backlog |
| POST | `/api/v1/projects/{id}/requirements/{rid}/generate-testcases` | Generate test cases |
| GET | `/api/v1/projects/{id}/scenarios` | List scenarios |
| PUT | `/api/v1/projects/{id}/scenarios/{sid}` | Update scenario |
| DELETE | `/api/v1/projects/{id}/scenarios/{sid}` | Delete scenario |
| GET | `/api/v1/projects/{id}/testcases` | List test cases |
| PUT | `/api/v1/projects/{id}/testcases/{tc_id}` | Update test case |
| DELETE | `/api/v1/projects/{id}/testcases/{tc_id}` | Delete test case |
| PUT | `/api/v1/projects/{id}/testcases/{tc_id}/script` | Update Playwright script |
| POST | `/api/v1/projects/{id}/executions` | Execute test |
| GET | `/api/v1/projects/{id}/dashboard-metrics` | Dashboard analytics |
| GET | `/api/v1/settings` | Read settings |
| PUT | `/api/v1/settings` | Save settings |
| GET | `/api/v1/auth/me` | The signed in user, role, and permissions |
| GET | `/api/v1/admin/users/pending` | Sign up requests waiting for approval |
| POST | `/api/v1/admin/users/{id}/approve` | Approve a sign up request with a role |
| POST | `/api/v1/admin/users/{id}/reject` | Reject a sign up request (deletes the account) |

Full API reference: [docs/api.md](docs/api.md)

---

## Multi-Agent Pipeline

The core intelligence lives in a **LangGraph StateGraph** with 15 agent nodes:

```
START → SupervisorAgent
         ├── RequirementAnalystAgent → FeatureInventoryAgent → END
         ├── BacklogCreationAgent → QAStoryAnalyzerAgent → ScenarioAgent
         ├── ScenarioAgent → HumanApprovalAgent (Gate 1)
         │        └── (rejected → END / approved → continue)
         ├── TestCaseAgent → EvaluationAgent → HumanApprovalAgent (Gate 2)
         │        └── (rejected → END / approved → continue)
         ├── PlaywrightAgent → (END / continue to execution)
         └── ExecutionAgent → ExecutionAnalysisAgent
                  → DefectManagementAgent → ReportAgent → END
```

Each agent reads `WorkflowState`, performs its task, and writes only its designated fields. The supervisor routes based on operation type (`INGEST`, `BACKLOG`, `GENERATE_SCENARIOS`, `GENERATE_TESTCASES`, `GENERATE_PLAYWRIGHT`, `EXECUTE`, `SYNC_USER_STORY`, `SYNC_BUG`).

Agent details: [docs/agents.md](docs/agents.md)

---

## Testing

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=backend

# Run specific test file
pytest backend/tests/test_scenario_agent.py -v

# Run tests matching a keyword
pytest -k "playwright"
```

The test suite covers agents (with mock LLM responses via `mock_response=` parameter), services, API endpoints, workflows, and integration scenarios.

---

## Documentation

### Core Documentation
- [**Architecture**](docs/architecture.md) - Complete system architecture and design patterns
- [**Agents**](docs/agents.md) - Multi-agent pipeline and responsibilities
- [**Workflow**](docs/workflow.md) - LangGraph state machine and routing
- [**API Reference**](docs/api.md) - REST API endpoints and schemas

### Feature Documentation
- [**LangSmith Tracing**](docs/features/langsmith-tracing.md) - Unified observability and monitoring
- [**Professional Reporting**](docs/features/professional-reporting.md) - Enhanced HTML reports
- [**Naming Convention**](docs/features/naming-convention.md) - User Story and Test Case IDs
- [**Locator Fallback**](docs/features/locator-fallback.md) - Hierarchical locator resolution

### Guides
- [**Adactin Reference**](docs/guides/adactin-reference.md) - Test application guide
- [**Report Debugging**](docs/guides/report-debugging.md) - Troubleshooting reports
- [**Navigation Verification**](docs/guides/navigation-verification.md) - UI testing guide

### Implementation Reports
- [**Implementation Summary**](docs/implementation-reports/implementation-summary.md) - Overall status
- [**Professional Report Implementation**](docs/implementation-reports/professional-report-implementation.md) - Report engine details

**Full documentation index**: [docs/README.md](docs/README.md)

---

## Recent Updates (v1.3.0)

### LangSmith Tracing Integration ✨
- **Unified Observability**: All agents, LLM calls, and state transitions traced in one hierarchical view
- **Environment Configuration**: Automated setup in `backend/graph/workflow.py`
- **Dashboard Access**: View complete execution traces at https://smith.langchain.com
- **Captured Metrics**: Agent duration, LLM prompts/completions, token usage, errors
- **Documentation**: [LangSmith Tracing Guide](docs/features/langsmith-tracing.md)

### Jira HTML Report Attachments 🐛
- **Enhanced Traceability**: HTML execution reports automatically attached to JIRA bug tickets
- **Complete Context**: Screenshots + full HTML report provide comprehensive failure analysis
- **Seamless Integration**: Works alongside existing JIRA defect management workflow
- **Graceful Degradation**: Continues workflow if report file unavailable
- **Implementation**: Modified `backend/agents/jira_sync_agent.py` (lines 314-323)

---

## Testing

### Run Tests
```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=backend

# Run specific test file
pytest backend/tests/test_scenario_agent.py -v

# Run LangSmith tracing test
python test_all_agents_trace.py
```

### Verify LangSmith Tracing
```bash
# Generate complete agent hierarchy trace
python test_all_agents_trace.py

# View trace in LangSmith dashboard:
# 1. Open https://smith.langchain.com
# 2. Select project "My Project"
# 3. Look for trace "Complete_Workflow_Test"
```

The test suite covers agents (with mock LLM responses), services, API endpoints, workflows, and integration scenarios.

---

## License

Proprietary. All rights reserved.
