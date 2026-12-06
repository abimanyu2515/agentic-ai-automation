# 0018. Compliance documents: risk class, system, data flow, providers, and retention, kept true by a test

**Date**: 2026-12-06
**Status**: Implemented

## Summary

You get a `docs/compliance/` folder a reviewer can check against the EU AI Act: a risk classification a named person signs off, a system description, a data flow, a list of outside services that receive data, and a retention table that names its gaps. A pytest file reads those markdown tables and fails when the code changes under them (a new outbound client, a new LLM provider, a changed retention limit, a new workflow agent). Runtime code barely changes: one new constant for the defect cache lifetime and one stray debug script removed; the rest is documents and one test.

## Requirements

**User stories**:
- As a compliance reviewer, I want one folder that says what the system is, its risk class, where data goes, which outside services get it, and how long it is kept, so I can check it against the EU AI Act without reading code.
- As a developer, I want a test that fails when my change makes those documents untrue, so they do not rot.
- As the accountable owner, I want the risk class to carry my name, role, date, and decision, so it is clear a person, not a tool, made the call.

**Acceptance criteria**:
- **AC-1**: `docs/compliance/README.md` lists the five documents, says what each is for, and says the drift test keeps them true.
- **AC-2**: `docs/compliance/risk-classification.md` proposes **limited risk** (Article 50 transparency duties only), names the organisation as **provider and deployer**, names the outside model vendors as general purpose AI providers upstream, explains why no Annex III high risk area applies, and points to spec 0017 for the Article 50 work. It ends with a sign off table (name, role, date, decision) that a person fills in by hand.
- **AC-3**: `docs/compliance/system-description.md` says what the system does, who uses it, where people stay in control (approval gates from spec 0015), what guardrails apply (specs 0014, 0016), and holds an **Agents** table with one row per workflow graph node.
- **AC-4**: `docs/compliance/data-flow.md` holds a Mermaid flowchart from users and project data through the backend to every outside service, and a table of data categories per hop that says what spec 0016 masks before an LLM call or trace. Every non `internal` Service in the Providers table is named somewhere in `data-flow.md` (the test checks the name appears; the diagram's shape is reviewed by a person).
- **AC-5**: `docs/compliance/providers.md` holds a **Providers** table (service, kind, data sent, code location) covering every outside service, including every LLM provider the code accepts (marked cloud or local), LangSmith, RAGFlow, Jira, SMTP email, and the project target applications, plus `internal` rows for files that only call the app's own backend or workspace. Every path cited in a Code location exists.
- **AC-6**: `docs/compliance/retention.md` holds a **Retention** table (data, limit, source) with one row per named limit in code or settings, and a **Gaps** table listing every store with no deletion (each with a suggested limit). A Retention row with Limit `kept until deleted` has Source `none` and a Gaps row with the exact same Data text, and every Gaps row has such a Retention row. Whether every store is listed is checked by review, not by the test.
- **AC-7**: The drift test fails when a Python file under `backend/` imports a network client (`httpx`, `requests`, `aiohttp`, `smtplib`, `urllib.request`, `litellm`, `langsmith`, `openai`, `anthropic`, `jira`) anywhere in the file, including inside functions, and no Providers row lists that file in its code location. Excluded: `backend/tests/`, `backend/e2e/`, `.venv`, `node_modules`, `__pycache__`.
- **AC-8**: The drift test fails when a TypeScript file under `backend/playwrightt/` (excluding `node_modules`, `.next`, `artifacts`) calls `fetch(` or uses `axios` and no Providers row (including `internal` rows) lists that file.
- **AC-9**: The drift test fails when an LLM provider key in `_PROVIDER_PREFIXES` (`backend/services/llm.py`) has no Providers row, or a Providers row of kind `llm` or `llm-local` names a provider the code does not accept.
- **AC-10**: The drift test fails when a Retention row's limit differs from the value of the setting or constant it names, or names a source that does not exist. `external` and `none` rows skip the number check.
- **AC-11**: The drift test fails when the Agents table and the nodes of the compiled workflow graph differ (a node missing from the table, or a row with no node).
- **AC-12**: Each failure message names the item and the file to edit, for example `backend/services/foo.py imports httpx but no row in docs/compliance/providers.md lists it`. There is one test per document so a failure points at one file.
- **AC-13**: The drift test needs no network, no LLM, no database, and no browser, and runs inside `pytest -q`.

## Decision

**Chosen option**: Option 2: markdown tables as the single source, parsed by a pytest drift test.

The documents are plain markdown in `docs/compliance/`; tables that the test reads use fixed headers; `backend/tests/test_compliance_docs.py` derives the truth from code and settings and compares.

## Rationale

Reasoning and options: see [rationale.md](rationale.md).

## Feature design

**Data model sketch**: no database change. The "data" is five markdown tables with fixed headers the test parses. A table is found by the first markdown table after a `## <Heading>` line; the header row must match exactly.

| Document | Heading | Columns (exact) |
|---|---|---|
| `providers.md` | `## Providers` | `Service` · `Kind` · `Data sent` · `Code location` |
| `retention.md` | `## Retention` | `Data` · `Limit` · `Source` |
| `retention.md` | `## Gaps` | `Data` · `Where it lives` · `Suggested limit` |
| `system-description.md` | `## Agents` | `Node` · `What it does` · `Uses an LLM` |
| `risk-classification.md` | `## Sign off` | `Name` · `Role` · `Date` · `Decision` |

Column rules:
- `Kind` is one of `llm`, `llm-local`, `tracing`, `knowledge`, `issue-tracker`, `email`, `target-app`, `internal`. `internal` means the file only calls this app's own backend or the Next.js workspace (loopback or same origin); it is listed so the scan is satisfied, and it is left out of the data flow check. An `llm` or `llm-local` row's `Service` cell starts with the provider key in backticks, for example `` `gemini` Google Gemini ``.
- `Code location` holds one or more repo relative paths, each in backticks, separated by `<br>` or commas. The parser takes every backticked token as a path. A path ending in `/` covers every file under it. Paths compare as forward slash strings (`Path.as_posix()`), so the test behaves the same on Windows. Every cited path must exist.
- `Source` holds exactly one of: `` `config:<dotted.path>` `` (a key in `backend/config/default_config.yaml`), `` `<module.path>:<CONSTANT>` `` (a module level constant), `external` (kept by an outside provider), or `none` (no deletion; the row must also be in Gaps).
- `Limit` holds a number and a unit (`90 days`, `7 days`, `200 runs per project`, `3600 seconds`), `set by the provider` (with `external`), or `kept until deleted` (with `none`). The test takes the first number in the cell (regex `\d+(\.\d+)?`) and compares it to the source value as a float, in the unit the source itself uses; the unit word is for the reader.
- Table parsing: strip leading and trailing pipes, split on unescaped `|`, trim cells.

**Starting content** (what `/develop` writes; the test will catch anything missed):
- LLM providers from `_PROVIDER_PREFIXES`: `openai`, `anthropic`, `groq`, `gemini`, `nvidia` (cloud, kind `llm`), `ollama` (kind `llm-local`). Code location `backend/services/llm.py`.
- LangSmith (`tracing`, `backend/services/langsmith_tracer.py`, plus `backend/services/llm.py`, `backend/graph/workflow.py`, and `backend/agents/knowledge_retrieval_agent.py`, which import it inside functions), RAGFlow (`knowledge`, `backend/services/retrieval/ragflow.py`), Jira (`issue-tracker`, `backend/services/jira_service.py`; files that only call `jira_service` need no row), SMTP (`email`, `backend/services/email_service.py`).
- Project target applications (`target-app`): the scans cannot find these, because Playwright reaches the app under test with `page.goto`, not `fetch`. Cite by hand `backend/services/playwright_runner.py` and the workspace execution engine under `backend/playwrightt/` (the file that launches runs); the test only checks the paths exist.
- `internal` rows: `backend/services/report_service.py` (calls the local Next.js workspace) and the `backend/playwrightt/` files whose `fetch` calls go only to the backend or same origin routes (the scan lists them; expect the execution engine, the backend auth helper, `app/api/status/route.ts`, the page files, and the browser viewer).
- Delete `backend/_debug_test_case.py` (a stray debug script that imports litellm) rather than listing it.
- Retention rows at least: chat history `config:chat.retention_days` (90 days), refresh tokens `backend.services.auth_service:REFRESH_TOKEN_EXPIRE_DAYS` (7 days), access tokens `backend.services.auth_service:ACCESS_TOKEN_EXPIRE_MINUTES` (15 minutes), healing runs `backend.models.healing_run:HEALING_RUNS_KEEP` (200 runs per project), script heals `backend.models.script_heal:SCRIPT_HEAL_DECIDED_KEEP` (10 decided per test case), agent activity idle runs `backend.services.agent_activity:IDLE_RUN_TTL_SECONDS` (3600 seconds), object repository scan status `config:object_repository.scan_status_ttl_seconds` (3600 seconds), RAG delete resweep `config:rag.delete_resweep_minutes` (30 minutes), accessibility and visual stale scans `config:accessibility.scan_stale_after_seconds` and `config:visual.scan_stale_after_seconds` (900 seconds each), defect cache `backend.services.defect_cache:DEFECT_CACHE_TTL_SECONDS` (300 seconds; a new constant, see below).
- Code change: in `backend/services/defect_cache.py` add the module constant `DEFECT_CACHE_TTL_SECONDS = 300` and use it as the default of `default_ttl_seconds`. Behaviour is unchanged.
- Outside retention (LLM vendors, LangSmith, Jira) is written as a row whose Limit is `set by the provider` and whose Source is `external`.
- Gaps at least (each also a Retention row with `kept until deleted` and `none`): executions and their results, run artifacts and screenshots (`backend/playwrightt/artifacts/`, visual baselines), token usage records, approval records, AI provenance fields, uploaded knowledge files (`data/projects`), requirements and test cases.
- Agents rows: the 19 static nodes added in `backend/graph/workflow.py` (`supervisor_agent` through `self_healing_agent`) and the 4 retrieval nodes from `STAGE_NODES` in `backend/agents/knowledge_retrieval_agent.py` (`retrieval_requirements`, `retrieval_scenarios`, `retrieval_test_cases`, `retrieval_analysis`). The `Uses an LLM` column is for the reader; the test does not check it.

**State transitions**: none.

**API surface**: none. No route, no UI. The only interface is the test.

| Test | Reads | Fails when |
|---|---|---|
| `test_providers_cover_network_clients` | Python imports under `backend/` (AST, every node), TS files under `backend/playwrightt/`, every cited path | a file is not covered, or a cited path does not exist (AC-5, AC-7, AC-8) |
| `test_providers_cover_llm_providers` | `backend.services.llm._PROVIDER_PREFIXES` | a key has no row, or a row names an unknown key (AC-9) |
| `test_data_flow_names_every_provider` | `data-flow.md` text | a non `internal` Service name is absent (AC-4) |
| `test_retention_matches_code` | `default_config.yaml` raw YAML, module constants, Gaps table | a limit differs, a source is missing, or Retention `none` rows and Gaps rows do not match one to one (AC-6, AC-10) |
| `test_agents_match_workflow_graph` | node names of the compiled graph built with test doubles | sets differ (AC-11) |
| `test_compliance_documents_exist` | the five files and their tables | a file or a required table header is missing (AC-1 to AC-6) |

Failure messages (AC-12), one line per problem, all problems in one assertion:
- `<file> imports <module> but no row in docs/compliance/providers.md lists it`
- `<file> calls fetch/axios but no row in docs/compliance/providers.md lists it`
- `docs/compliance/providers.md cites <path>, which does not exist`
- `LLM provider '<key>' in backend/services/llm.py has no row in docs/compliance/providers.md` (and the reverse: `... names provider '<key>', which backend/services/llm.py does not accept`)
- `docs/compliance/data-flow.md does not mention provider '<service>'`
- `docs/compliance/retention.md row '<data>' says <n> but <source> is <value>` and `... source <source> does not exist`
- `docs/compliance/retention.md: '<data>' is kept until deleted but missing from Gaps` (and the reverse)
- `workflow node '<name>' has no row in docs/compliance/system-description.md` (and the reverse)
- `docs/compliance/<file> has no '## <Heading>' table with columns <columns>`

**Value sourcing**:
| Action | Value | Source |
|---|---|---|
| Provider scan | files that make outbound calls | `ast.walk` over every node of each `backend/**/*.py` file (so imports inside functions and `try` blocks count), excluding the paths in AC-7; plus a text scan for `fetch(` and `axios` in `backend/playwrightt/**/*.{ts,tsx}` |
| Provider scan | does an import match | `import a.b` and `from a.b import c` match when the dotted name equals a listed module or starts with it plus a dot; `from urllib import request` matches `urllib.request`; `urllib.parse` never matches |
| Provider scan | which network modules count | a fixed tuple in the test (AC-7 list); adding a new client library means adding it there. Dynamic imports (`importlib.import_module`, `__import__`) are not seen |
| LLM check | accepted providers | keys of `_PROVIDER_PREFIXES` in `backend/services/llm.py` |
| Retention check | value for `config:*` | `yaml.safe_load` of `backend/config/default_config.yaml`, walked by the dotted path. The test never imports `get_settings()`, because `backend/config/settings.py` loads `.env` on import and merges env vars and `override.yaml`; a per machine value must not change the result |
| Retention check | value for a constant | `importlib.import_module(module)`, then `getattr`. Every module named here imports without a network, LLM, or database connection |
| Agents check | graph nodes | `build_graph(...)` from `backend/graph/workflow.py` with the stub agents and `stub_llm_service` fixture used by `backend/tests/test_graph.py`, then the node names from `compiled.get_graph().nodes`, minus `__start__` and `__end__` |
| Sign off | name, role, date, decision | filled by a person by hand; the test only checks the table exists, `/check verify` checks it is filled |

**Key invariants**:
- The markdown is the single source of truth; there is no second YAML copy.
- Every file that imports a network client is covered by exactly the Providers table, never by an allow list hidden in the test.
- The test reads `default_config.yaml` and module constants, never the developer's `.env` or `override.yaml`.
- Retention rows with Source `none` and Gaps rows match one to one by exact Data text.

**Security model**: documents only; they must name services and setting keys, never secret values, hostnames of private systems, or real personal data. Compliance scope: EU AI Act (Article 6 and Annex III for the class, Article 50 for transparency) and GDPR (personal data in prompts, Jira text, user accounts, target app credentials). No audit log change; approvals already record who approved (spec 0015).

**Configuration required**: none.

**Critical test scenarios**:
- Happy path: all five documents exist and `pytest -q backend/tests/test_compliance_docs.py` passes on the current code, verifies **AC-1** to **AC-11**, **AC-13**
- Failure case: add `import httpx` to a scratch file under `backend/services/`, the provider test fails naming that file and `providers.md`; change `chat.retention_days` to 30 in a temporary copy of the YAML the test reads, the retention test fails naming `retention.md`; a `from urllib.parse import urlparse` file is not flagged, verifies **AC-7**, **AC-10**, **AC-12**
- Failure case: a Providers row for a provider `foo` not in `_PROVIDER_PREFIXES` fails; an extra graph node with no Agents row fails, verifies **AC-9**, **AC-11**
- Auth/permission: not applicable (no route).

## Build plan

Tracer Bullet here means one document carried all the way through its test before the next, so the parser and failure messages are proven on the smallest case first.

1. Write `backend/tests/test_compliance_docs.py` with the shared table parser (heading → first table → rows as dicts, exact header check, path cell splitter) and `test_compliance_documents_exist`. Write `docs/compliance/providers.md` and `test_providers_cover_llm_providers`, satisfies **AC-5**, **AC-9**, **AC-12**, **AC-13**
2. Delete `backend/_debug_test_case.py`. Add `test_providers_cover_network_clients` (Python AST scan, then the TS scan, then the path exists check). Run it, add a Providers row (outside service or `internal`) or code location for every file it reports, add the hand cited `target-app` row, and fill the Data sent column from what each call sends, satisfies **AC-5**, **AC-7**, **AC-8**, **AC-12**
3. Add `DEFECT_CACHE_TTL_SECONDS` to `backend/services/defect_cache.py`. Write `docs/compliance/retention.md` (Retention and Gaps) and `test_retention_matches_code`, reading the raw YAML and constants, satisfies **AC-6**, **AC-10**, **AC-12**
4. Write `docs/compliance/system-description.md` with the Agents table and `test_agents_match_workflow_graph`, satisfies **AC-3**, **AC-11**, **AC-12**
5. Write `docs/compliance/data-flow.md` (Mermaid flowchart and data category table, consistent with providers.md and spec 0016 masking) and `test_data_flow_names_every_provider`, satisfies **AC-4**, **AC-12**
6. Write `docs/compliance/risk-classification.md` with the limited risk reasoning, the provider and deployer role, and an empty Sign off table, then `docs/compliance/README.md`, satisfies **AC-1**, **AC-2**
7. Prove each failure path once by hand (temporary import, temporary settings change, temporary extra row) and run `pytest -q` green, satisfies **AC-7** to **AC-12**

## Consequences

**Positive**:
- A reviewer gets the whole picture in one folder, and it stays true because a change that breaks it fails CI.
- A new outbound client can no longer slip in unnoticed; adding it forces a line saying what data it sends.

**Negative / tradeoffs**:
- Every new network importer, LLM provider, retention constant, or workflow node now needs a docs edit in the same change. That is the point, but it adds friction.
- The scan only knows the client libraries in its tuple; a brand new library (for example `boto3`) or a dynamic import passes until someone adds it. Target application access (`page.goto`) is cited by hand, not discovered.
- The retention check reads the shipped defaults, so a deployment that overrides a limit in `.env` is not checked; the document describes defaults.
- Markdown table parsing is strict: a reformatted header breaks the test with a "table not found" message.
- The gaps stay gaps. Executions, artifacts, and token usage keep growing until a later step adds deletion.

**Neutral**:
- The risk class is a proposal until a person fills the Sign off table; the test does not enforce the signature.
- `/sync` should add a rule to root `AGENTS.md`: change `docs/compliance/` with any outbound service, retention, or workflow node change.

## Follow-up

- [ ] A person fills the Sign off table in `docs/compliance/risk-classification.md`.
- [ ] Each Gaps row becomes a deferred scope item: retention for executions, artifacts, token usage, and uploaded knowledge files.
- [ ] Region and contract (DPA) status per provider was left out on purpose; add the columns when legal can supply them.
- [ ] Machine readable marking of exported files (deferred from spec 0017) is not part of this step.

## References

**Project sources**:
- Root `AGENTS.md` (repository, vault, and settings rules), `backend/tests/test_route_audit.py` (the pattern of a test that fails when code drifts from a rule)
- Specs 0014 (script containment), 0015 (approval enforcement), 0016 (LLM guardrails), 0017 (AI transparency)
- `backend/services/llm.py` `_PROVIDER_PREFIXES`, `backend/config/default_config.yaml`

**Practices & standards**:
- EU AI Act: Article 6 and Annex III (high risk classification), Article 50 (transparency), Article 53 (general purpose AI model providers)
- GDPR Article 30 style record of processing (what data, where, how long)
- Docs as code: documentation checked by tests in the same change
