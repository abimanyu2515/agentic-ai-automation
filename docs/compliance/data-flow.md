# Data flow

Where data enters the system, where it is stored, and which outside services receive it. The services and their code are listed in [providers.md](providers.md); how long each store keeps data is in [retention.md](retention.md). `backend/tests/test_compliance_docs.py` fails when an outside service in `providers.md` is not named here. The shape of the diagram is checked by a person.

## Diagram

```mermaid
flowchart LR
    users["Users<br>(QA engineers, leads, admins)"]
    jira_in["Jira stories and issues"]
    uploads["Uploaded requirements,<br>knowledge files, and golden case files"]

    subgraph server["Organisation's server"]
        api["FastAPI backend<br>and single page app"]
        guard["LLM guardrails<br>(spec 0016: mask before sending)"]
        workspace["Next.js workspace<br>and Playwright runner"]
        store[("JSON store or PostgreSQL<br>vault (encrypted)<br>artifacts and screenshots")]
    end

    subgraph outside["Outside services"]
        llm["LLM providers<br>OpenAI, Anthropic, Groq,<br>Google Gemini, NVIDIA NIM"]
        ollama["Ollama<br>(local or self hosted)"]
        langsmith["LangSmith<br>(when tracing is on)"]
        ragflow["RAGFlow"]
        jira_out["Jira"]
        smtp["SMTP email"]
        resend["Resend<br>(sign in emails)"]
        oauth["Google, GitHub<br>(when configured)"]
        tinyfish["TinyFish<br>(per project, off by default)"]
        supabase[("Supabase database<br>(when configured)")]
        supabase_files[("Supabase Storage<br>(when configured)")]
        target["Project target applications"]
        selenium_manager["Selenium Manager<br>(chromedriver download)"]
        packages["Maven Central, NuGet<br>(Selenium Java and C# packages)"]
    end

    users -- "requirements, chat, edits, approvals" --> api
    users -- "sign up, sign in" --> workspace
    workspace <-- "sign in with Google or GitHub" --> oauth
    workspace -- "confirm and reset links, sign up requests" --> resend
    api -- "approve or reject decisions" --> resend
    jira_in -- "stories, issues" --> api
    uploads --> api
    api <--> store
    api <-- "all database records, encrypted connection" --> supabase
    api <-- "run files, encrypted connection" --> supabase_files
    api -- "every prompt" --> guard
    guard -- "masked prompts, screenshots" --> llm
    guard -- "masked prompts, screenshots" --> ollama
    guard -- "masked traces" --> langsmith
    api -- "knowledge files, search queries" --> ragflow
    api -- "bug reports, stories, comments, attachments" --> jira_out
    api -- "weekly healing digest" --> smtp
    api -- "public page addresses" --> tinyfish
    tinyfish -- "public page content" --> api
    api -- "reads pages (safe test projects)" --> target
    api <-- "run requests, status, credentials for a run" --> workspace
    workspace -- "browser traffic, vault credentials, test data" --> target
    api -- "Selenium runs: browser traffic, vault credentials, test data" --> target
    api -- "chromedriver download request (no project data)" --> selenium_manager
    api -- "package download requests (no project data)" --> packages
```

## Data categories per hop

"Masked" means spec 0016 replaces email addresses, phone numbers, card numbers, IBANs, public IP addresses, and the project's vault username and password with placeholders before the data leaves the server. Person names, postal addresses, and other free text are not masked. Test domain emails, emails on allowed domains, private IP addresses, and the project's own target host stay readable, and a deployment can turn masking off; the exact list is in [providers.md](providers.md).

| From → to | Data categories | Personal data possible | Masked |
|---|---|---|---|
| Users → backend | Account details (name, email, role), requirements, chat messages, edits, approvals | Yes: user accounts; any personal data users type into requirements or chat | Not applicable (stays on the server) |
| Jira → backend | Stories, issues, comments, reporter and assignee names; the summary and description of test issues a JQL query finds, for a golden case import (spec 0023) | Yes | Not applicable |
| Backend → store | Everything above, plus generated scenarios, test cases, golden test cases and their scores, scripts, results, screenshots, token usage, audit log, AI provenance | Yes | No; credentials are encrypted in the vault with the key in `VAULT_ENCRYPTION_KEY`, which stays in `.env` and never leaves the server |
| Backend ↔ Supabase database (only when `DATABASE_URL` points at it) | Every database record of the row above, plus account names, emails, and password hashes. Not the vault or the content of run files | Yes | No; the connection is encrypted |
| Backend ↔ Supabase Storage (only when `STORAGE_PROVIDER` is `supabase`) | Screenshots, videos, traces, and reports of test runs, visual captures and diffs, and accessibility element screenshots, for 7 days, and active visual baselines for as long as they are in use, in a private bucket. Browsers never get its address or key: the backend reads the file and passes it on | Yes, whatever the tested pages show | No; the connection is encrypted |
| Backend → LLM providers (OpenAI, Anthropic, Groq, Google Gemini, NVIDIA NIM) | Prompts from requirements, stories, scenarios, test cases, golden test cases (judged against test cases, spec 0023), the text of uploaded PDF and DOCX golden case files and of Jira test issues (golden case extraction, spec 0023), page text (including the names, dropdown options, and field rules of the project's own pages, read for test data and recording, spec 0025), test data, quality refinement of generated scenarios, test cases, scripts, and bug drafts (judge prompts with the generated item, refine prompts with the item, its gaps, and the project's recent reviewer feedback: decisions, reasons, and edited fields, spec 0028), error logs of failed runs (graph, UI, and batch runs, the last two through the background failure analysis queue of spec 0024), the failing script and the page at failure for script repair (for Selenium runs, the elements in `failure-page.json`: labels, roles, and locators, never input values, redacted like a harvest, spec 0029 AC-7 amendment), chat; screenshots for visual triage | Yes, in free text and screenshots | Yes for text while masking is on (with the exceptions above); screenshots are not masked |
| Backend → Ollama | Same as the other LLM providers | Yes | Yes for text |
| Backend → LangSmith | Masked prompts and answers, agent span inputs and outputs, model names, token counts | Names and free text only | Yes |
| Backend → RAGFlow | Uploaded knowledge files and requirement text as uploaded; search queries (including the failure analysis search for UI and batch failures, spec 0024) | Yes, whatever the files contain | No |
| Backend → Jira | Bug reports and stories written by agents, comments, screenshots as attachments, reviewer name, assignee email; one failure analysis comment per analysed run with the category and confidence only, never the root cause or page text (spec 0024) | Yes | No |
| Backend → SMTP email | Recipient email addresses, project and test case names, healing summaries | Yes: recipient addresses | No |
| Users → Next.js app (Better Auth, spec 0027) | Name, email, and password at sign up; email and password at sign in. Passwords are stored only as scrypt hashes | Yes | Not applicable (stays on the server) |
| Next.js app ↔ Google, GitHub | The OAuth sign in exchange; they return name, email, picture, and an access token | Yes | No |
| Next.js app and backend → Resend | Recipient email and name, one time confirm and reset links, the name and email of a sign up request (to Admins and Superadmins), and the approve or reject decision | Yes | No |
| Backend → TinyFish (only when a project editor switched TinyFetch on, and a key is set) | Addresses of the project's public pages, without query string, fragment, or user information (spec 0025). Never credentials, test data, or requirement text | Only if a page's path holds it | No; a page whose address is not allowed is not sent |
| TinyFish → backend | The public content of those pages: headings, link text, list items, dropdown options, and field rules are kept in memory for 1 hour. Field values are dropped | Yes, whatever the public pages show | Not applicable; masked before it reaches an LLM provider |
| Backend ↔ workspace | Run requests, execution status, settings, credentials for one run (loopback only) | Yes: test account credentials | No; never leaves the server |
| Workspace → project target applications | Browser traffic, vault credentials typed into login forms, test data in scripts | Yes: test account credentials and test data | No |
| Backend → project target applications (Selenium runs, spec 0029) | The same browser traffic, from a Chrome that the backend's Selenium runner starts | Yes: test account credentials and test data | No |
| Backend → Selenium Manager (only when no matching chromedriver is cached) | A download request for the chromedriver of the installed Chrome version. No project, test, or personal data | No | Not applicable |
| Backend → Maven Central and NuGet (only when a package is not yet cached on the server, spec 0029) | Download requests for the Selenium, JUnit, NUnit, and Roslyn packages that the platform's own Java and C# project files name. No project, test, or personal data | No | Not applicable |
