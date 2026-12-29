# Backend tests

## Overview

This area contains pytest coverage for API routes, workflow agents, repositories, and execution behavior. Tests should remain independent from live language model providers and browser processes.

## Key files

| File | Owns |
|---|---|
| `backend/tests/conftest.py` | Shared LLM and Playwright test doubles |
| `backend/tests/test_api.py` | API and project configuration behavior |
| `backend/tests/test_project_configuration_snapshot.py` | JSON execution snapshot persistence |
| `backend/tests/test_graph.py` | Workflow graph routing and injection |
| `backend/tests/test_project_creation_target_url.py` | Target URL validation, readiness, and conflict behavior |
| `backend/tests/test_self_healing.py` | Locator healing decisions, reruns, stores, routes, and PostgreSQL parity |
| `backend/tests/test_script_repair.py` | RCA driven script repairs, data driven scripts, validation gates, reruns, and tester decisions |
| `backend/tests/test_data_driven_script.py` | Dataset row masking and the edit checks of script repair |
| `backend/tests/test_golden_repository.py` | One golden store contract run against the in memory, JSON, and SQL (throwaway SQLite) stores |

## Conventions

* `conftest.py` turns script trials off (spec 0025). A test of trials passes `ScriptTrialService(enabled=True)` with a fake runner.
* `conftest.py` also turns quality refinement off (spec 0028), because `StubLLMService` raises on the judge's response model. A test of refinement passes `QualityRefinementService(enabled=True)`.

* Use `StubLLMService` for structured agent responses and generated Playwright code.
* Use `FakePlaywrightRunner` for execution tests that do not need a real browser.
* New project API payloads must include a framework and target URL.
* Include explicit project context in agent and execution fixtures.
* Test JSON and PostgreSQL behavior separately when persistence or transaction handling is changed.
* Keep credentials out of snapshots, logs, fixtures, and generated artifacts.
* Tests never use the local data stores: `conftest.py` points the SQLite fallback, every JSON store, and the vault at a temporary folder. Add a new JSON store's path constant to its list, and read the constant when the store is created, not as a default argument. The report copy that `report_service` writes for the Next.js app goes to the same temporary folder.
* Tests never reach Supabase (spec 0026, AC-20). `conftest.py` ignores `DATABASE_URL` from `.env` and uses SQLite, or `TEST_DATABASE_URL` when it names a local PostgreSQL. A Supabase `TEST_DATABASE_URL` stops the run. Without it the PostgreSQL tests skip, so a green default run does not cover them.
* Swap the retriever with `set_retriever(InMemoryRetriever())` in knowledge tests.
* Deselect the Chromium-launching, real-wait suites with `pytest -q -m "not slow"` (`slow` marker in `pytest.ini`).

## Gotchas

* A successful unit test does not prove queue recovery or live PostgreSQL behavior.
* The shared scenario fixture requires `path_type` because the scenario schema validates it.
* `test_object_harvest_browser.py` launches Chromium and skips when no browser is installed, so a green run without a browser does not cover harvesting.
* `test_page_extractor.py` and the recording tests in `test_vanished_messages.py` launch Chromium too, the second against a local site with real waits (about 90 seconds), and skip the same way.
* Autouse fixtures in `conftest.py` must save and restore values by hand, never through `monkeypatch`. Its late undo can bring back a value another fixture already restored.

_Drafted by /audit from the repo, worth a quick human pass. Edit freely: once a line stops matching it, later runs treat it as curated and will flag rather than overwrite it._
