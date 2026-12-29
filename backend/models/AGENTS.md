# Models

## Overview

This area owns the Pydantic domain models and the `WorkflowState` contract that flows through every LangGraph node. Each model owns its own slice of state and holds its own validation. Routes read domain objects from the repository and map them to response schemas; agents read and update only their owned fields of `WorkflowState`.

## Key files

| File | Owns |
|---|---|
| `backend/models/state.py` | `WorkflowState`, the central agent contract; each agent reads what it needs and writes only its owned fields |
| `backend/models/project.py` | `Project`: target URL, framework, credentials, accessibility and visual settings |
| `backend/models/requirement.py` | `Requirement` |
| `backend/models/scenario.py` | `Scenario` |
| `backend/models/test_case.py` | `TestCase`: status versus evaluation status separation, script validation status |
| `backend/models/execution_result.py` | `ExecutionResult`: per test case run history |
| `backend/models/execution_report.py` | `ExecutionReport` |
| `backend/models/accessibility.py` | `AccessibilityReport`, `A11yGateModeSetting`, `A11yBlockSeveritySetting` |
| `backend/models/visual.py` | `VisualReport`, `VisualGateModeSetting`, `MAX_MASK_SELECTORS` |
| `backend/models/golden.py` | Golden dataset cases |
| `backend/models/healing_run.py` | Saved self healing runs |
| `backend/models/script_heal.py` | Script healing records |
| `backend/models/object_repository.py` | Object repository elements |
| `backend/models/chat.py` | Chat threads and messages |
| `backend/models/bug_report.py` | Bug reports |
| `backend/models/knowledge.py` | Knowledge entries |
| `backend/models/release.py` | Releases |
| `backend/models/token_usage.py` | Token usage records |
| `backend/models/document.py` | Documents |
| `backend/models/batch_context.py` | Batch context |
| `backend/models/test_cycle.py` | Test cycles |
| `backend/models/professional_report.py` | Professional reports |
| `backend/models/operation.py` | Operations |
| `backend/models/common.py` | Shared enums like `Priority` |
| `backend/models/ai_provenance.py` | `AIProvenance`: model/role/prompts/edited_by per field (spec 0017) |
| `backend/models/quality.py` | `QualityReport`, `GenerationFeedback`, refinement stop reasons (spec 0028) |
| `backend/models/run_file.py` | `RunFile` kinds/status/expiry for run artifacts (spec 0026) |

## Conventions

* Domain objects live in `backend/models/`; route response models live in `backend/schemas/` (see `backend/AGENTS.md`).
* Each model is a pydantic `BaseModel`.
* `status` is execution outcome (did it pass when actually run); `evaluation_status` is quality approval (was it good enough to proceed). Keep them separate - conflating them makes it impossible to represent an evaluation-approved but never executed test case, or a rejected test case that never reaches execution.
* `execution_results` is a separate list on `WorkflowState`, matched by `test_case_id`, not a field on `TestCase`. A test case can run more than once, so its history is a list of independent events, not a single overwritable field.
* Selection is tracked as a list of ids, not by flipping `Scenario.approved` or `TestCase.evaluation_status` in place. That keeps "what's selected" answerable by looking at state alone.
* IDs are `UUID` typed in Pydantic models, never `str` parsed with `UUID()` in routes, so a malformed ID answers 422 instead of 500.
* `ai_provenance` carries per part attribution: `content` on scenarios, `steps`, `test_data` and `script` on test cases, `analysis` on executions, `draft` on bug reports, `new_script` and `old_script` on script heals (spec 0017).
* `WorkflowState.add_log` timestamps every log entry.

## Gotchas

* `Project.target_password_enc` holds an encrypted credential reference, never a plaintext password. Never persist passwords.
* A new column on an existing table must be nullable, have a constant `server_default`, or have a constant Python `default`. Otherwise `backend/tests/test_sqlite_schema_sync.py` fails and startup on an older SQLite file stops with `SchemaSyncError`.
* `Project.is_deleted` soft deletes a project. Deleting a project calls `release_deleted_project`, which removes its memberships and marks the SQL `projects` row deleted.
* A uniqueness rule on an existing table is a named unique `Index` in `__table_args__`, not a `UniqueConstraint`, so the SQLite sync can add it to an older file.
