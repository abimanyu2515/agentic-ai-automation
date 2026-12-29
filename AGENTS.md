# Agentic AI Automation

## Stack

* **Language and runtime**: Python 3.12 or newer, JavaScript, TypeScript
* **Framework**: FastAPI, LangGraph, Next.js
* **Key dependencies**: LiteLLM, LangGraph, SQLAlchemy, Playwright, pytest
* **Package manager**: pip for Python, pnpm for the `frontend/` app (Next.js app, execution workspace, and auth)
* **Execution workspace**: Next.js 16, React 19, TypeScript, Playwright
* **Auth**: Better Auth in the Next.js app (spec 0027); FastAPI validates its session cookie/token and has no login route
* **Selenium**: multi-language Selenium execution (spec 0029) alongside Playwright; route new run paths through `ScriptRunner`
* **UI data layer**: TanStack Query, Tailwind 4 + shadcn, React Hook Form + Zod (hand-written typed API modules)

## Build approach

Tracer Bullet (carry one working flow through the user interface, API, validation, and persistence).

## Commands

```bash
# Install Python dependencies
pip install -r requirements.txt

# Install Playwright workspace dependencies
pnpm --dir frontend install

# Install browsers for the Python runner and e2e (once)
playwright install chromium

# Start the backend (API only; port 8000 redirects to the app)
uvicorn backend.main:app --reload --port 8000

# Start the app on port 3000, in a second terminal
pnpm --dir frontend dev

# Apply database migrations (PostgreSQL only; the JSON provider creates its tables at startup)
alembic upgrade head

# Build an empty PostgreSQL database (alembic upgrade head cannot build one)
python create_fresh_db.py

# Build the Next.js app. It fails on any TypeScript error
pnpm --dir frontend build

# Check types and lint the Next.js app
pnpm --dir frontend typecheck
pnpm --dir frontend lint

# Run the Next.js unit tests, then its browser tests (start the backend and the app first)
pnpm --dir frontend test
pnpm --dir frontend test:e2e

# Run backend tests
pytest -q
```

## Specs

Feature documentation is stored in `docs/`. Architecture specifications may be added under `docs/specs/`.
Each spec is a numbered folder, `docs/specs/NNNN-title/`, holding `index.md`, `rationale.md`, and `verify.md`. Each number is used once; take the next unused number for a new spec.
EU AI Act and GDPR documents live in `docs/compliance/` (spec 0018). `backend/tests/test_compliance_docs.py` fails when they drift from the code.

## Rules

* Keep the agent contract centered on `WorkflowState`. Each agent validates its inputs, logs its start and completion, updates only its owned fields, and returns the state.
* Keep API routes in `backend/main.py` thin. Put business behavior in services, agents, repositories, or domain models.
* Use the repository abstraction for project, requirement, test case, and execution persistence. The JSON store is the default and PostgreSQL is optional.
* Treat project target URLs, frameworks, and credentials as project data. Do not add a global application URL or demo application fallback.
* Keep credentials in `VaultService` and pass them to runners through environment variables.
* Every route, reads included (spec 0020), checks a signed in user or a webhook secret through `backend/dependencies/auth_dependencies.py`. `backend/tests/test_route_audit.py` fails when one does not.
* Use dependency injection in `backend/graph/workflow.py` so agent and runner tests do not require live LLM or browser calls.
* Use pytest for Python tests and Playwright tests for browser behavior. Keep generated artifacts and local databases out of source changes.
* After any SQLAlchemy database error, roll back and clear the session before another database operation. Do not reuse a failed transaction.
* Settings load from `.env` first, then `backend/config/override.yaml` (written by the settings page), then `backend/config/default_config.yaml`. Keep secrets and per machine values in `.env`.
* Update the relevant documentation when an API route, workflow stage, project setting, or execution behavior changes.
* When a change adds an outbound service, an LLM provider, a retention limit, or a workflow node, update `docs/compliance/` (`providers.md`, `data-flow.md`, `retention.md`, `system-description.md`) in the same change.

## Agent skills

- [supabase](.agents/skills/supabase/): `supabase/agent-skills`, Supabase database, Storage, CLI, logs, and troubleshooting
- [supabase-postgres-best-practices](.agents/skills/supabase-postgres-best-practices/): `supabase/agent-skills`, Postgres schema, migrations, indexes, and slow queries

Declined: vercel React best practices, Next.js best practices, web design guidelines, Vercel agent browser, Playwright MCP, Atlassian Remote MCP, LangSmith Remote MCP, Context7 MCP

## Context files

* [backend/AGENTS.md](backend/AGENTS.md): Backend API, workflow, persistence, agent, and execution conventions
* [backend/database/AGENTS.md](backend/database/AGENTS.md): Database providers, sessions, and migrations
* [backend/repository/AGENTS.md](backend/repository/AGENTS.md): Repository transactions and persistence mappings
* [backend/tests/AGENTS.md](backend/tests/AGENTS.md): Backend test doubles and project configuration fixtures
* [backend/agents/AGENTS.md](backend/agents/AGENTS.md): Workflow agents, prompts, and state contract
* [frontend/AGENTS.md](frontend/AGENTS.md): Next.js and Playwright execution workspace conventions
* [backend/graph/AGENTS.md](backend/graph/AGENTS.md): LangGraph construction, node registration, and routing
* [backend/services/AGENTS.md](backend/services/AGENTS.md): Business services, execution, credentials, and grounded script generation
* [backend/models/AGENTS.md](backend/models/AGENTS.md): Domain models and the WorkflowState contract
* [backend/scripts/AGENTS.md](backend/scripts/AGENTS.md): Operations scripts for backups, schema checks, vault care, and knowledge indexing
* [docs/agents.md](docs/agents.md): full per-agent reference (23 agent modules, contracts, routing)