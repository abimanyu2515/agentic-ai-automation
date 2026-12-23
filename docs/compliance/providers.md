# Outside services that receive data

Every service outside this application that receives data from it, what data goes there, and the code that sends it. `backend/tests/test_compliance_docs.py` fails when a file that makes outbound calls is not listed here, when an LLM provider the code accepts has no row, or when a cited path does not exist.

Which LLM provider a deployment uses is a setting (`llm:` in `backend/config/default_config.yaml`, overridden per role in `.env`). Only the configured providers receive data; the table lists every provider the code accepts.

Before any LLM call, `backend/services/llm_guardrails.py` (spec 0016) replaces email addresses, phone numbers, card numbers, IBANs, public IP addresses, and the project's vault username and password with placeholders. Person names, postal addresses, and other free text are not masked. LangSmith receives the same masked text.

Some values stay readable on purpose, so tests and pages still make sense to the model:

- email addresses on `example.com`, `example.org`, `example.net`, and the reserved test domains (`.test`, `.example`, `.invalid`, `.localhost`);
- email addresses on any domain listed in `guardrails.allowed_email_domains` (empty by default; `LLM_PII_ALLOWED_EMAIL_DOMAINS` overrides it);
- private and other non public IP addresses, and the host of the project's own target URL.

Quality refinement (spec 0028) adds judge calls on the `analysis` role and refine calls on the generating agent's role, to the same providers. They carry the generated item and the project's recent reviewer feedback, masked like every other prompt. No new provider is added.

Masking is on by default (`guardrails.pii_masking`). A deployment can turn it off with `LLM_PII_MASKING`; then all of the values above reach the provider and LangSmith as written. The removal of invisible characters and the prompt size limit still apply.

## Providers

| Service | Kind | Data sent | Code location |
|---|---|---|---|
| `openai` OpenAI | llm | Prompts built from requirements, Jira stories, scenarios, test cases, page text, test data, error logs, and chat messages, after masking; screenshots for visual triage (not masked) | `backend/services/llm.py` |
| `anthropic` Anthropic | llm | Same as OpenAI | `backend/services/llm.py` |
| `groq` Groq | llm | Same as OpenAI | `backend/services/llm.py` |
| `gemini` Google Gemini | llm | Same as OpenAI | `backend/services/llm.py` |
| `nvidia` NVIDIA NIM | llm | Same as OpenAI | `backend/services/llm.py` |
| `ollama` Ollama | llm-local | Same as OpenAI; runs on a host the organisation controls, so data does not leave it unless that host is remote | `backend/services/llm.py` |
| LangSmith | tracing | When tracing is on: masked prompts and answers, agent span inputs and outputs, model names, token counts, masking counts | `backend/services/langsmith_tracer.py`<br>`backend/services/llm.py`<br>`backend/graph/workflow.py`<br>`backend/agents/knowledge_retrieval_agent.py` |
| RAGFlow | knowledge | Uploaded project knowledge files and requirement text, as uploaded (not masked); search queries built from requirements | `backend/services/retrieval/ragflow.py` |
| Jira | issue-tracker | Bug reports and stories written by agents (title, description, steps, failure analysis, screenshots as attachments), comments, status changes, the reviewer's name and email when assigning; reads stories and issues back | `backend/services/jira_service.py` |
| TinyFish | page-reader | Only for a project whose editor switched TinyFetch on, and only when a key is set on the server: the addresses of the project's public pages, at most 5 per call, never with a query string, fragment, or user information, and never for a host with a private address. TinyFish then reads the public content of those pages. No credentials, test data, or requirement text are sent | `backend/services/tinyfetch_client.py` |
| SMTP email | email | Weekly self healing digest: recipient email addresses, project and test case names, healed locators and run summaries | `backend/services/email_service.py` |
| Resend | email | Sign in emails (spec 0027): the address and name of the person, with a one time link to confirm the address or reset the password; the name and email of a new sign up request, to every approved Admin and Superadmin; the approve or reject decision to the applicant | `frontend/lib/auth/email.ts`<br>`backend/services/email_service.py` |
| Google | identity | Only when `GOOGLE_CLIENT_ID` is set and a person chooses Continue with Google: the sign in request and its callback. Google returns the person's name, email, and picture, and an access token kept in `auth_accounts` | `frontend/lib/auth/server.ts` |
| GitHub | identity | Only when `GITHUB_CLIENT_ID` is set and a person chooses Continue with GitHub: the sign in request and its callback. GitHub returns the person's name, email, and picture, and an access token kept in `auth_accounts` | `frontend/lib/auth/server.ts` |
| Supabase database | hosting | When `DATABASE_URL` points at Supabase: everything the app stores in its database, including staff names, email addresses, password hashes (scrypt), sign in sessions, OAuth tokens, and one time email link tokens (spec 0027), requirements, test cases, and run results. FastAPI and the Next.js app (Better Auth) both connect, encrypted. Project credentials stay in the local vault | `backend/database/db.py`<br>`frontend/lib/auth/database.ts` |
| Supabase Storage | hosting | When `STORAGE_PROVIDER` is `supabase`: the screenshots, videos, traces, and reports of test runs, and the visual and accessibility images, in a private bucket. They show what the tested application showed, unmasked (a trace also holds its network traffic), and are deleted after `storage.retention_days`, except active visual baselines, which stay until they are replaced or the project is deleted | `backend/services/file_storage.py` |
| Selenium Manager | driver-download | Only when a Selenium script runs (spec 0029) and no matching chromedriver is cached on the server: a plain download request for the driver of the installed Chrome version, from Google's Chrome for Testing site. It sends no project, test, or personal data, only the server's IP address and the Chrome version | `backend/services/selenium_runners/harness/python/conftest.py`<br>`frontend/lib/selenium/mocha-harness.js`<br>`backend/services/selenium_runners/harness/java/harness/SeleniumHarness.java`<br>`backend/services/selenium_runners/harness/csharp/SeleniumTest.cs` |
| Maven Central | package-download | Only the first time a Selenium Java script runs on a server, or after the platform's Java harness changes (spec 0029): Maven downloads the Selenium and JUnit jars named in the platform's `pom.xml` into the server's local Maven repository. A plain download request; no project, test, or personal data, only the server's IP address | `backend/services/selenium_runners/java_runner.py`<br>`backend/services/selenium_runners/harness/java/pom.xml` |
| NuGet | package-download | Only when a NuGet package the platform's C# project files name is not yet in the server's package cache (spec 0029): the first build of the C# safety check (Roslyn) and the first Selenium C# run on a server. A plain download request; no project, test, or personal data, only the server's IP address. .NET telemetry is switched off for these builds (`DOTNET_CLI_TELEMETRY_OPTOUT`) | `backend/services/selenium_runners/csharp_runner.py`<br>`backend/services/selenium_runners/harness/csharp/SeleniumScript.csproj`<br>`backend/services/selenium_safety/csharp_rules.py`<br>`backend/services/selenium_safety/csharp/CSharpSafety.csproj` |
| Project target applications | target-app | Browser traffic of test runs to each project's target URL, including the project's vault credentials typed into login forms and the test data in scripts. Selenium scripts (spec 0029) send the same traffic from Chrome | `backend/services/playwright_runner.py`<br>`backend/services/selenium_runners/python_runner.py`<br>`backend/services/selenium_runners/javascript_runner.py`<br>`backend/services/selenium_runners/java_runner.py`<br>`backend/services/selenium_runners/csharp_runner.py`<br>`backend/scripts/benchmark_script_generation.py`<br>`frontend/lib/playwright/execution-engine.ts` |
| Backend and workspace (loopback) | internal | Calls between this backend and its Next.js app only, or from the app's pages to its own origin: execution status, run screenshots, settings, approval checks, credentials for a run | `backend/services/report_service.py`<br>`frontend/lib/playwright/execution-engine.ts`<br>`frontend/lib/server/backend.ts`<br>`frontend/lib/server/run-guard.ts`<br>`frontend/lib/server/run-files.ts`<br>`frontend/lib/api/client.ts`<br>`frontend/app/api/status/route.ts`<br>`frontend/app/api/backend-status/route.ts`<br>`frontend/components/executions/report-page.tsx`<br>`frontend/components/shell/backend-banner.tsx` |

## Not listed

- The user's browser talking to this application's own API.
- The PostgreSQL database, when configured and run by the organisation itself. A Supabase database is in the table above. Its contents are covered in [retention.md](retention.md).
- The model price map `litellm` downloads from GitHub (`raw.githubusercontent.com`) when it is imported. This is a plain GET that sends no project or personal data, only the server's IP address. If the download fails, litellm uses the copy bundled with it. Setting `LITELLM_LOCAL_MODEL_COST_MAP=True` stops the download.
