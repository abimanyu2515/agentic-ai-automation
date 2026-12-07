# Review, fix/audit-older-sqlite-schema, 2026-12-06

**Reviewed by**: Sonnet 5.5 (author on a different model)
**Scope**: 17 files, branch vs main (includes uncommitted working tree changes)
**Verdict**: Changes requested

## Summary
The branch holds two pieces of work. The committed part (spec 0019) adds a startup step that brings an older SQLite fallback file up to the model, with a backup, one transaction, SQLite itself deciding what is addable, and a baseline lint test. It is careful and well tested. The uncommitted part makes LangSmith's shared client mask everything it sends, which closes a real leak of the raw WorkflowState. The approach is right and I confirmed in the installed langsmith 0.14.4 that the anonymizer runs on inputs, outputs, metadata and error, in the calling thread, for create_run and update_run, and that LangChainTracer, `@traceable` and RunTree all go through `get_cached_client()`. The headline issue is that the install fails open: if it cannot be set up, tracing stays on with the raw state.

I ran `test_llm_guardrails.py`, `test_sqlite_schema_sync.py` and `test_project_user_assignment.py`: 121 passed.

## Major
### 🟠 Masked client install fails open, `backend/services/langsmith_tracer.py:54-60`
**Problem**: `install_masked_client` catches every exception and only logs a warning. Tracing env vars were already set to true just before it in `workflow.py:106-125`, so on failure LangGraph keeps tracing the whole graph and each node with the raw state, through a default unmasked client. `requirements.txt` pins `langsmith>=0.1.0`, but `langsmith.configure(client=...)` and the `anonymizer` argument only exist in newer releases, so an older install hits exactly this path. The neighbouring `_masked_traceable` has the same fail open shape (falls back to an unmasked `traceable` on `TypeError`).
**Why it matters**: This is the same personal data and vault value leak the change is meant to close, and it would happen silently, with one warning line, on any machine with an older langsmith.
**Suggested fix**: When setup fails, turn tracing off (set `LANGSMITH_TRACING` and `LANGCHAIN_TRACING_V2` to false, or call `langsmith.configure(enabled=False)` where available) and log an error. Raise the langsmith floor in `requirements.txt` to a release that has both features. Apply the same fail closed rule to `_masked_traceable`.

### 🟠 Masking only installed when settings enable tracing, `backend/graph/workflow.py:107-125`
**Problem**: The install sits inside `if settings.langsmith.tracing_enabled`. If tracing is turned on only through the process environment that LangChain reads directly (`LANGCHAIN_TRACING_V2=true`) while the settings value is false, nothing installs the masked client, and LangGraph traces unmasked. Settings read `LANGSMITH_TRACING` but not `LANGCHAIN_TRACING_V2`.
**Why it matters**: The guardrail depends on two switches agreeing. Anyone with the older variable set bypasses it.
**Suggested fix**: Install the masked client unconditionally once langsmith is importable (it is harmless when tracing is off), or also disable tracing when the settings say off.

## Minor
### 🟡 Masking cost on the node's critical path, `backend/services/langsmith_tracer.py:33-43`
**Problem**: Each run triggers the anonymizer up to four times (inputs, outputs, metadata, error), in the same thread that runs the node. Each call builds a new `PromptGuard`, reads settings, checks the vault and project cache, then walks every string of the full WorkflowState with the email, IBAN and phone regexes. LangSmith also does its own JSON round trip first. For a state carrying page content or generated scripts this repeats per node, twice per node.
**Why it matters**: Added latency per workflow stage when tracing is on. I did not measure it, so the size is unknown.
**Suggested fix**: Measure with a realistic state. If it is noticeable, share one guard across the inputs/outputs of a run, or skip the walk for metadata that holds only ids and counts.

### 🟡 Project secrets only masked when the project context is present, `backend/services/langsmith_tracer.py:33` and `backend/services/llm_guardrails.py:169-176`
**Problem**: `PromptGuard()` reads `project_id` from the `llm_context` contextvar. The anonymizer runs in the caller thread, so inside a request or graph node it normally sees the context. Where a run is created outside that context (the graph level run created before an agent sets its own context, a plain thread, a scheduled job), vault username and password are not masked, only pattern based data (email, phone, IBAN).
**Why it matters**: Vault values in state could reach LangSmith for those runs. The new test uses no project and so cannot show this.
**Suggested fix**: Add a test with a project that has vault credentials, run through the graph, and assert the values never reach the recording session. If the graph level run lacks the context, set it where the workflow starts (WorkflowService).

### 🟡 Metadata gets the same text masking, `backend/services/langsmith_tracer.py:33`
**Problem**: The anonymizer runs on `extra.metadata` too, so ids or numeric strings that look like phone numbers (for example thread or run values) can be rewritten, and counts under `llm_guard` pass through a second masking pass.
**Why it matters**: Can corrupt trace correlation data in LangSmith. Low chance, not verified against real metadata.
**Suggested fix**: Add a test that LangGraph metadata (run ids, thread ids, `llm_guard` counts) comes out unchanged, or restrict masking of metadata to string values under known free text keys.

### 🟡 Documentation not updated, `backend/services/AGENTS.md:24`
**Problem**: No doc mentions `masked_client`, `anonymize_for_trace` or `install_masked_client`. The services note still says only that new `@traceable` spans use `mask_for_trace`, and the rule that every LangSmith SDK import stays in `langsmith_tracer.py` is now stretched further (`workflow.py` still imports `traceable`, now also triggers the install). Spec 0016's AC-4 text and the project rule "update docs when execution behavior changes" apply.
**Suggested fix**: Add one line to `backend/services/AGENTS.md` (every LangSmith run is masked by the shared client; any code that builds its own `Client` must use `masked_client`) and a note under spec 0016.

### 🟡 Backups pile up, `backend/database/sqlite_schema_sync.py:98-113`
**Problem**: Each startup that changes the schema writes a new `local_fallback.db.bak-<stamp>` and nothing removes old ones. The spec lists cleanup as deferred, so this is known.
**Suggested fix**: Fine for now; keep the deferred item visible.

### 🟡 Import time side effect and tests that reach the real LangSmith, `backend/graph/workflow.py:106-125`
**Problem**: Importing `workflow.py` sets the tracing env vars and now creates a Client with a background thread and replaces the global client. Reloads create a new client each time. This is the cause of the reported "pytest sends traces to real LangSmith" observation: with tracing on in `.env`, every test run that imports the workflow uploads traces.
**Suggested fix**: In `backend/tests/conftest.py`, force `LANGSMITH_TRACING=false` (save and restore by hand, as the tests guide requires) so tests never upload. Longer term, move the setup into an explicit function called from app startup.

## Nits
- ⚪ `docs/scope/scope.md` (Deferred section), the three new bullets are followed by a blank line and then more bullets of the same list, which splits it.
- ⚪ `backend/services/langsmith_tracer.py:33-43`, the docstring on `anonymize_for_trace` is long for a function this small; the fallback reasoning could be one line.
- ⚪ `backend/database/sqlite_schema_sync.py:243`, `_check_addable` runs twice at startup (once in `prepare_sqlite_fallback`, once in `sync_sqlite_schema`); harmless but redundant scratch databases.

## Strengths
- The langsmith fix goes to the right place: one shared client that every upload path uses, instead of patching each span. The regression test drives a real LangGraph run through a recording session and checks the bodies that would be sent, so it tests behavior, not mocks.
- The anonymizer fallback keeps every key and replaces values, so a masking failure sends nothing readable and does not break the upload.
- The schema sync is conservative and well reasoned: check before any change, backup, one `BEGIN IMMEDIATE` transaction, SQLite itself decides what is addable, safe handling of races between processes and of unique indexes over bad rows, and a baseline lint test that fails when a new model column would break the fallback.
- `log_audit` now selects only the id, which fixes the lost audit entry on an older table, with a regression test on a real old schema.

## Test coverage
Strong for the schema sync (644 lines covering columns, indexes, rollback, backup, races, baseline) and for the audit fix. For the langsmith change the tests cover the end to end graph path, the error masking, the fallback and the shared client installation. Gaps: no test for the install failure path (the fail open case above), no test with a project that has vault credentials through the graph, no test that metadata survives unchanged, and no test that tracing is off during the normal pytest run.
