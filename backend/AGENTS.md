# Backend

## Overview

The backend exposes the FastAPI application and coordinates the requirement to execution workflow. It combines LangGraph agents, domain models, services, repository implementations, encrypted project credentials, and Playwright execution.

## Key files

| File | Owns |
|---|---|
| `backend/main.py` | FastAPI startup, authentication, project routes, workflow routes, and execution routes |
| `backend/graph/workflow.py` | LangGraph state machine construction and agent routing |
| `backend/services/workflow_service.py` | Service entry points for generation, script creation, and execution |
| `backend/agents/` | Agents that read and update their assigned `WorkflowState` fields |
| `backend/prompts/agents/` | Prompt text for each agent, one folder per agent |
| `backend/repository/` | JSON and PostgreSQL persistence through one repository interface |
| `backend/services/playwright_runner.py` | The only direct Playwright subprocess integration |
| `backend/services/vault_service.py` | Encrypted project credential storage |
| `backend/dependencies/auth_dependencies.py` | Login, role permission, project access, and webhook secret checks for routes (specs 0009 and 0020) |
| `backend/tests/` | pytest tests with stub LLM services and fake browser runners |
| `backend/agents/self_healing_agent.py` | Two stage locator and script healing between execution analysis and reruns |
| `backend/config/settings.py` | Settings load: `.env` > `override.yaml` > `default_config.yaml`; LLM role pools (spec 0003) |

## Commands

```bash
# Run backend tests
pytest -q

# Run one test file
pytest -q backend/tests/test_api.py

# Start the API
uvicorn backend.main:app --reload --port 8000
```

## Conventions

* Agents implement `BaseAgent.run(state: WorkflowState) -> WorkflowState`.
* Agents must validate preconditions, log start and completion, and raise `ValueError` for invalid workflow state.
* `WorkflowService` validates project and requirement ownership before invoking a graph operation.
* Project settings own `target_url` and `framework`. Credentials belong in the vault and are resolved with the project ID.
* Use `get_project_repository()` rather than constructing a repository inside application logic.
* Use injected agents, LLM services, and runners in tests. Do not require a live provider or browser for unit tests.
* Keep route response models in `backend/schemas/` and domain objects in `backend/models/`.
* Capture the selected project configuration before queueing work. Persist its normalized URL, framework, project ID, and credential reference with each execution result. Never persist passwords.

## Gotchas

* The default repository provider is JSON. The SQLAlchemy database also exists for authentication and optional PostgreSQL persistence.
* Playwright scripts are generated and executed through the Next.js app in `frontend/`. Runtime artifacts are rooted under `frontend/artifacts/`. Take these paths from `backend/services/workspace_paths.py`.
* A project URL must come from the selected project. `backend/config/default_config.yaml` intentionally has an empty global Playwright URL.
* Scripts never get the server's environment (spec 0014). A variable a script process needs goes in `backend/services/script_environment.py` or `playwright.env_passthrough`.
* A test case runs only when a person approved it (spec 0015). A new run path calls `require_approved` from `backend/services/approval_service.py`, when it queues and again when it starts. `is_frozen` is not an approval.
* A run also needs a script. After `require_approved`, a new run path calls `require_script` (a 409 `SCRIPT_REQUIRED`) or filters with `has_script`, both from `approval_service.py`, before anything is queued. A script of only spaces or newlines counts as none.
* The runner receives project credentials through environment variables. If a generated script needs a URL, it must use the project value or an explicitly supplied runtime value.
* PostgreSQL uses a scoped SQLAlchemy session. A failed query or write must be followed by rollback and session removal before another repository operation.
* Each API request uses one database session (spec 0022, see `backend/database/AGENTS.md`). A streaming route finishes its checks, copies the plain values the stream needs (ids, email, role) out of ORM objects, and calls `end_request_session()` before it returns the `StreamingResponse`, so an open stream holds no connection. `test_request_session.py` fails when a streaming route in `main.py` skips it.
* Avoid editing generated artifacts, local databases, vault data, or cached files unless the task specifically targets them.
* Chat routes depend on `require_chat_enabled`. Chat settings live under `chat:` in `default_config.yaml`, and `CHAT_*` env vars override them. Unset `CHAT_LLM_*` values fall back to the `analysis` LLM role.
* LLM roles are `generation`, `analysis`, `chat`, and `retrieval` (`backend/config/settings.py`).
* `PUT /api/v1/settings` rewrites the whole `backend/config/override.yaml`. A malformed file there is ignored silently, so check it first when a saved setting has no effect.
* Sign in, sign up, and sessions belong to Better Auth in the Next.js app (spec 0027). FastAPI has no login route. `BETTER_AUTH_SECRET` (same value in `.env` and `frontend/.env.local`) signs the session cookie and has no default; startup fails when it is shorter than 32 characters.
* A user signs in only when `approval_status` is `approved` and `is_active` is true. Sign up requests are decided only through `UserApprovalService` (approve sets the role, reject deletes the user). A Superadmin role needs a Superadmin caller.
* Better Auth matches a credential row by `auth_accounts.account_id == users.id` as the database returns it: 32 hex characters on SQLite, a dashed UUID on PostgreSQL. Write passwords only with `auth_service.set_credential_password`, never into `users.password_hash` (unused).
* `VAULT_ENCRYPTION_KEY` (a Fernet key, `.env` only) encrypts the vault and has no default. Startup fails when it is missing, not a Fernet key, or the old key from git history (`crypto.vault_key`). `python -m backend.scripts.rekey_vault` moves an old vault to it.
* `get_current_user` accepts a Bearer session token or the `better-auth.session_token` cookie (`__Secure-` prefixed on https), checks its HMAC signature, and reads `auth_sessions` joined to `users`. Writes that use the cookie must be same origin. FastAPI has no CORS middleware since the cutover; do not add one, because cookie reads are safe only while no other origin can read the API.
* An empty `WORKSPACE_WEBHOOK_SECRET` or `JIRA_WEBHOOK_SECRET` closes the routes that need it with 503. A missing secret never opens a route.
* A read that names a record by ID checks the record belongs to the project and answers 404 when it doesn't, the same as a missing record (spec 0020). A route without `{project_id}` resolves the project from the record (`_project_of_execution`, `_project_of_test_case`) and calls `authorize_project`. Lists and totals filter with `accessible_project_ids`.
* An auth dependency that checks the login in its own body (like `workspace_or_project_permission`) reads `project_id` raw from `request.path_params` or `request.query_params` after that check. A typed `project_id: UUID` parameter there lets FastAPI answer 422 before the login is checked, so an anonymous caller skips the 401 (spec 0020, AC-1). The route keeps its own typed `project_id`.
* Type IDs in a request body as `UUID` in the Pydantic model, never `str` parsed with `UUID()` in the route, so a malformed ID answers 422 instead of 500. A service that finds a referenced record missing raises `LookupError` before it writes anything, and the route answers 404.
* A fixed path under `/projects/{project_id}/testcases/` (`script-heals`, `golden-dataset-comparison`) must be registered in `main.py` before the `/testcases/{test_case_id}` routes. Otherwise the path is read as a test case ID and answers 422.
* Token usage is limited to the caller's projects only inside `token_usage_filters`. A new `/token-usage` read depends on it; `test_read_route_access.py` fails otherwise.

## Context files

* [../frontend/AGENTS.md](../frontend/AGENTS.md): Next.js and Playwright execution workspace conventions

_Drafted by /audit from the repo, worth a quick human pass. Edit freely: once a line stops matching this draft, later runs treat it as curated and will flag rather than overwrite it._
